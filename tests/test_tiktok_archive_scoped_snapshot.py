import importlib.util
from pathlib import Path
import sqlite3
from uuid import UUID

import pytest

from test_tiktok_archive_snapshot import gateway
from test_tiktok_archive_import import ACCOUNT, TENANT, loader, postgres, source

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("archive_scoped", ROOT / "scripts/tiktok-archive-scoped-snapshot.py")
scoped = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scoped)

A, B, CHAT_ACCOUNT = (str(UUID(int=i)) for i in (11, 12, 13))
RETAIN = "2100-01-01T00:00:00Z"
A_BYTES = b"Scoped attachment: retained only in approved scope"
B_BYTES = b"Private bytes in unrelated tenant must never be copied"
CONTROL_BYTES = "Legacy browser session control must not be exported"


def test_shared_account_scopes_wal_sequences_and_media(gateway, tmp_path):
    path = tmp_path / "scoped-snapshot"
    with sqlite3.connect(gateway) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA wal_autocheckpoint=0")
        db.executemany("INSERT INTO accounts VALUES(?,?,1,10,0)", [(A, CHAT_ACCOUNT), (B, CHAT_ACCOUNT)])
        for tenant, sequence, payload in ((A, 17, A_BYTES), (B, 90, B_BYTES)):
            db.execute("INSERT INTO threads VALUES(?,?,?,?)",(tenant, CHAT_ACCOUNT, "t", "title"))
            db.execute("""INSERT INTO messages(sequence,tenant,account,thread,message,sender,outgoing,body,position)
                          VALUES(?,?,?,'t','m','sender',0,?,?)""",
                       (sequence, tenant, CHAT_ACCOUNT, payload.decode(), sequence))
            db.execute("""INSERT INTO message_media(tenant,account,thread,message,kind,mime,content)
                          VALUES(?,?,'t','m','audio','audio/ogg',?)""",(tenant, CHAT_ACCOUNT, payload))
            db.execute("""INSERT INTO transport_events(seq,tenant,account,generation,thread,kind,reference)
                          VALUES(?,?,?,'g','t','incoming','m')""", (sequence + 1, tenant, CHAT_ACCOUNT))
        db.execute("INSERT INTO qr_pauses VALUES(?,?,?,0)", (A, CHAT_ACCOUNT, CONTROL_BYTES))
        db.commit()
        assert Path(str(gateway) + "-wal").stat().st_size > 0
        db.execute("UPDATE messages SET body='UNCOMMITTED_SENTINEL' WHERE tenant=?", (A,))
        saved = scoped.capture(gateway, path, A, CHAT_ACCOUNT, RETAIN)
        assert saved == scoped.verify(path, A, CHAT_ACCOUNT)
        with pytest.raises(ValueError, match="approved scope"):
            scoped.verify(path, B, CHAT_ACCOUNT)
    output = path/scoped.snapshot.DB_NAME
    raw = output.read_bytes()
    assert A_BYTES in raw
    assert B_BYTES not in raw and CONTROL_BYTES.encode() not in raw
    assert b"UNCOMMITTED_SENTINEL" not in raw
    assert B.encode() not in raw
    with sqlite3.connect(output) as db:
        assert db.execute("SELECT sequence, body FROM messages").fetchall() == [(17, A_BYTES.decode())]
        assert db.execute("SELECT seq FROM transport_events").fetchall() == [(18,)]
        assert db.execute("SELECT name,seq FROM sqlite_sequence ORDER BY name").fetchall() == [
            ("messages",17), ("transport_events",18)]
        assert db.execute("SELECT content FROM message_media").fetchone() == (A_BYTES,)
        assert db.execute("SELECT count(*) FROM sqlite_schema WHERE type='trigger'").fetchone() == (0,)
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='qr_pauses'").fetchone()
    assert scoped.snapshot.verify(path) == saved  # Previous importer verifies this format.


def test_missing_account_and_unexpected_schema_fail_closed(gateway, tmp_path):
    path = tmp_path / "result"
    with pytest.raises(ValueError, match="matching legacy account"):
        scoped.capture(gateway, path, A, CHAT_ACCOUNT, RETAIN)
    assert not path.exists()
    with sqlite3.connect(gateway) as db:
        db.execute("INSERT INTO accounts VALUES(?,?,1,10,0)", (A,CHAT_ACCOUNT))
        db.execute("CREATE TABLE unexpected(browser_cookie BLOB)")
    with pytest.raises(ValueError, match="Unexpected or missing"):
        scoped.capture(gateway, path, A, CHAT_ACCOUNT, RETAIN)
    assert not path.exists()
    with sqlite3.connect(gateway) as db:
        db.execute("DROP TABLE unexpected")
        db.execute("ALTER TABLE accounts ADD COLUMN unsupported BLOB")
    with pytest.raises(ValueError, match="Unsupported Gateway columns"):
        scoped.capture(gateway, path, A, CHAT_ACCOUNT, RETAIN)
    assert not (path / "manifest.json").exists()


def test_existing_loader_imports_scoped_archive(postgres, source, tmp_path):
    path = tmp_path / "scoped-for-loader"
    scoped.capture(source.path, path, TENANT, ACCOUNT, RETAIN)
    assert loader.import_snapshot(postgres, path, TENANT, ACCOUNT, 1, 0) == "complete"
    postgres.execute("SELECT message_id FROM tiktok_legacy_archive.current_messages")
    assert postgres.fetchone() == ("9",)
    postgres.execute("SELECT payload FROM tiktok_legacy_archive.current_media")
    assert postgres.fetchone() == ({"__bytes": b"OggS synthetic".hex()},)
    postgres.rollback()


def test_hosted_loader_rejects_unscoped_manifest_before_database_access(source,tmp_path,monkeypatch):
    import psycopg
    import sys
    unsafe=tmp_path/"raw-backup"
    scoped.snapshot.capture(source.path,unsafe,RETAIN)
    monkeypatch.setattr(sys,"argv",["import","--archive",str(unsafe),"--tenant",TENANT,
                                  "--account",ACCOUNT,"--ordinal","1","--predecessor","0"])
    monkeypatch.setenv("TIKTOK_ARCHIVE_DATABASE_URL","synthetic-not-connected")
    def must_not_connect(*args,**kwargs):
        pytest.fail("unscoped archive must be rejected before database access")
    monkeypatch.setattr(psycopg,"connect",must_not_connect)
    assert loader.main()==1
