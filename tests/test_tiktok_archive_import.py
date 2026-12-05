"""Synthetic SQLite source and PostgreSQL/WASM import; no external connection."""
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("loader", ROOT / "scripts/tiktok-archive-import.py")
loader = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(loader)
TENANT="00000000-0000-4000-8000-000000000101"
ACCOUNT="00000000-0000-4000-8000-000000000201"


@pytest.fixture
def postgres():
    module=Path(os.environ.get("ARCHIVE_PGLITE_MODULE",ROOT / "beintaskbot-main/.support-test-deps/node_modules/@electric-sql/pglite")).resolve()
    if not module.exists():
        pytest.skip("PGlite test dependency unavailable")
    js= (ROOT / "beintaskbot-main/tests/support_pglite.cjs").read_text().replace(
        "'../.support-test-deps/node_modules/@electric-sql/pglite'",json.dumps(str(module)))
    child=subprocess.Popen(["node","-e",js],text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    class Connection:
        def __init__(self):
            self.rows=[]
            self.rowcount=-1
            self.active=False
        def call(self,sql,values=()):
            count=iter(range(1,len(values)+1))
            sql=re.sub(r"%s",lambda _:f"${next(count)}",sql)
            def serialize(v):
                if isinstance(v,bytes):
                    return {"__bytes":v.hex()}
                if isinstance(v,datetime):
                    return v.isoformat()
                return v
            child.stdin.write(json.dumps({"sql":sql,"params":[serialize(x) for x in values]})+"\n")
            child.stdin.flush()
            result=json.loads(child.stdout.readline())
            if "error" in result:
                raise AssertionError(result)
            self.columns=tuple(result["rows"][0]) if result["rows"] else (); self.rows=[tuple(row.values()) for row in result["rows"]]
            self.rowcount=len(self.rows)
        def execute(self,sql,values=()):
            if not self.active:
                self.call("BEGIN")
                self.active=True
            statements=sql.split(";") if not values else [sql]
            for stmt in filter(str.strip,statements):
                statement=stmt.strip()
                # PGlite line harness does not report affected row counts.
                if statement.startswith("INSERT INTO tiktok_legacy_archive.records"):
                    statement += " RETURNING 1"
                self.call(statement,values)
        def fetchone(self):
            if not self.rows:
                return None
            return self.rows.pop(0)
        def cursor(self):
            return self
        def __enter__(self):
            return self
        def __exit__(self,*args):
            return False
        def commit(self):
            self.call("COMMIT")
            self.active=False
        def rollback(self):
            self.call("ROLLBACK")
            self.active=False
    db=Connection()
    # Normalize PostgreSQL timestamp JSON values to psycopg's datetime type.
    fetch=db.fetchone
    def typed_fetch():
        row=fetch()
        if row and len(row)==4 and isinstance(row[1],str) and row[1].endswith("Z"):
            return (row[0],datetime.fromisoformat(row[1]),*row[2:])
        return row
    db.fetchone=typed_fetch
    yield db
    child.stdin.close()
    child.wait(timeout=10)


@pytest.fixture
def source(tmp_path,monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "services/tiktok-gateway"))
    from journal import Journal
    journal=Journal(tmp_path / "legacy.sqlite")
    journal.configure(TENANT,ACCOUNT,60)
    journal.observe_threads(TENANT,ACCOUNT,[("thread","Synthetic")])
    journal.page(TENANT,ACCOUNT,"thread",[{"id":"9","text":"A message","kind":"audio","sender":"customer","outgoing":False,
        "stamp":"2026-11-01T00:00:00Z"}],previous=None)
    journal.save_media(TENANT,ACCOUNT,"thread","9","audio/ogg",b"OggS synthetic")
    return journal


def take(journal,tmp_path,name):
    output=tmp_path / name
    loader.snapshot.capture(journal.path,output,"2100-01-01T00:00:00+00:00")
    return output


def test_idempotent_checkpoint_and_final_head_preserve_old_ids(postgres,source,tmp_path,monkeypatch):
    first=take(source,tmp_path,"first")
    original=loader.imported_row
    fail=[True]
    def interrupted(cur,scope,table,row):
        if fail[0] and table=="messages":
            raise RuntimeError("synthetic interruption")
        return original(cur,scope,table,row)
    monkeypatch.setattr(loader,"imported_row",interrupted)
    with pytest.raises(RuntimeError):
        loader.import_snapshot(postgres,first,TENANT,ACCOUNT,1,0)
    postgres.execute("SELECT count(*) FROM tiktok_legacy_archive.current_messages")
    assert postgres.fetchone()==(0,)
    postgres.rollback()
    fail[0]=False
    assert loader.import_snapshot(postgres,first,TENANT,ACCOUNT,1,0)=="complete"
    assert loader.import_snapshot(postgres,first,TENANT,ACCOUNT,1,0)=="already complete"
    postgres.execute("SELECT thread_id,message_id FROM tiktok_legacy_archive.current_messages")
    assert postgres.fetchone()==("thread","9")
    postgres.execute("SELECT payload FROM tiktok_legacy_archive.current_media WHERE message_id='9'")
    assert postgres.fetchone()==({"__bytes":b"OggS synthetic".hex()},)
    postgres.rollback()
    source.page(TENANT,ACCOUNT,"thread",[{"id":"9","text":"A message","kind":"audio","sender":"customer","outgoing":False,
        "stamp":"2026-11-01T00:00:00Z"},{"id":"10","text":"Second message","sender":"customer","outgoing":False,
        "stamp":"2026-11-01T00:00:01Z"}],previous="9")
    final=take(source,tmp_path,"final")
    assert loader.import_snapshot(postgres,final,TENANT,ACCOUNT,2,1)=="complete"
    assert loader.import_snapshot(postgres,first,TENANT,ACCOUNT,1,0)=="already complete"
    with pytest.raises(ValueError,match="older"):
        loader.import_snapshot(postgres,first,TENANT,ACCOUNT,3,2)
    postgres.execute("SELECT message_id FROM tiktok_legacy_archive.current_messages ORDER BY position")
    assert postgres.rows==[("9",),("10",)]
    postgres.rollback()


def test_snapshot_rows_are_scoped_and_media_digest_verified(source,tmp_path):
    first=take(source,tmp_path,"digest-valid")
    with sqlite3.connect(loader.snapshot.sqlite_uri(first/loader.snapshot.DB_NAME,immutable=True),uri=True) as db:
        db.row_factory=sqlite3.Row
        rows=list(loader.batches(db,"message_media",TENANT,ACCOUNT))
        assert rows and rows[0][0][0].endswith(',"thread","9"]')
        assert not list(loader.batches(db,"message_media",TENANT,TENANT))
    with sqlite3.connect(source.path) as db:
        db.execute("UPDATE message_media SET content_sha256='invalid'")
    invalid=take(source,tmp_path,"digest-invalid")
    with sqlite3.connect(loader.snapshot.sqlite_uri(invalid/loader.snapshot.DB_NAME,immutable=True),uri=True) as db:
        db.row_factory=sqlite3.Row
        with pytest.raises(ValueError,match="original digest"):
            list(loader.batches(db,"message_media",TENANT,ACCOUNT))
