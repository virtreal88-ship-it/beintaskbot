"""Archive reads use synthetic TikTok SQLite and isolated PostgreSQL/WASM only."""
from pathlib import Path
import sqlite3
import sys

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tests"))
from test_tiktok_archive_import import ACCOUNT,TENANT,loader,postgres,source,take

from tenant_linear_policy import TenantLinearError
from tenant_tiktok_archive_read import history,media,proof
from tenant_tiktok_native_work import migrate,pin_final_snapshot
from tenant_dialog_read_access import scope_key
from tenant_external_dialog_route import attest

RECEIPT="00000000-0000-4000-8000-000000000401"
ROUTE={"provider":"tiktok","channel_id":ACCOUNT,"conversation_id":"thread","lead_id":0}
PROFILE={"tenant_id":TENANT,"telegram_id":11,"role":"owner"}


class MappingCursor:
    def __init__(self,connection):
        self.connection=connection
    def execute(self,sql,values=()):
        return self.connection.execute(sql,values)
    def fields(self,row):
        return {name:bytes.fromhex(value["__bytes"]) if isinstance(value,dict) and set(value)=={"__bytes"}
                else value for name,value in zip(self.connection.columns,row)}
    def fetchone(self):
        row=self.connection.fetchone()
        return self.fields(row) if row is not None else None
    def fetchall(self):
        return [self.fields(row) for row in self.connection.rows]


@pytest.fixture
def archived(postgres,source,tmp_path,monkeypatch):
    monkeypatch.setenv("TIKTOK_PILOT_ENABLED","1")
    monkeypatch.setenv("TIKTOK_PILOT_TENANT_ID",TENANT)
    monkeypatch.setenv("TIKTOK_PILOT_ACCOUNT_ID",ACCOUNT)
    monkeypatch.setenv("TIKTOK_STAFF_ENABLED","1")
    active={"active":True,"role":"owner","tenant_status":"active"}
    monkeypatch.setattr("tenant_scoped_access_store.read_access_profile",
                        lambda cur,tenant,actor,lock:active if (tenant,actor)==(TENANT,11) else None)
    source.bind_peer(TENANT,ACCOUNT,"thread","customer")
    source.page(TENANT,ACCOUNT,"thread",[
        {"id":"9","text":"A message","kind":"audio","sender":"customer","outgoing":False,"stamp":"2026-11-01T00:00:00Z"},
        {"id":"10","text":"Second historical message","sender":"customer","outgoing":False,"stamp":"2026-11-01T00:00:01Z"}
    ],previous="9")
    source.observe_threads(TENANT,ACCOUNT,[("other","Other thread")])
    source.bind_peer(TENANT,ACCOUNT,"other","another")
    archive=take(source,tmp_path,"archived")
    loader.import_snapshot(postgres,archive,TENANT,ACCOUNT,1,0)
    cur=MappingCursor(postgres)
    migrate(cur)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        proof(cur,PROFILE,ROUTE)
    digest=loader.snapshot.verify(archive)["sha256"]
    pin_final_snapshot(cur,TENANT,ACCOUNT,1,digest,RECEIPT,
                      verify_cutover=lambda *_:True)
    postgres.commit()
    coverage=proof(cur,PROFILE,ROUTE)
    with sqlite3.connect(source.path) as db:
        generation=db.execute("SELECT generation FROM account_generations WHERE tenant=? AND account=?",
            (TENANT,ACCOUNT)).fetchone()[0]
    canonical=attest(ROUTE,{"thread":"thread","peer":"customer","generation":generation})
    assert coverage["source_revision"]==canonical["source_revision"]
    source.page(TENANT,ACCOUNT,"thread",[
        {"id":"10","text":"Second historical message","sender":"customer","outgoing":False,"stamp":"2026-11-01T00:00:01Z"},
        {"id":"11","text":"Only in later import","sender":"customer","outgoing":False,"stamp":"2026-11-01T00:00:02Z"}
    ],previous="10")
    later=take(source,tmp_path,"later")
    loader.import_snapshot(postgres,later,TENANT,ACCOUNT,2,1)
    assert proof(cur,PROFILE,ROUTE)==coverage
    Path(source.path).unlink()  # no fallback: even the synthetic Gateway database no longer exists
    return cur,PROFILE,active


def test_old_message_ids_route_revision_and_archived_bytes(archived):
    cur,profile,_=archived
    route={"provider":"tiktok","channel_id":ACCOUNT,"conversation_id":"thread","lead_id":0}
    saved=proof(cur,profile,route)
    expected,scope=saved["source_revision"],saved["archive_scope"]
    assert len(expected)==64
    assert scope != scope_key(TENANT,route,expected)
    latest=history(cur,profile,route,limit=1,expected_revision=expected,expected_scope=scope)
    assert latest["independent_read_scope"]==scope
    assert latest["messages"][0]["message"]=="10" and latest["earlier_available"]
    assert latest["journal_source_revision"]==expected and latest["read_only"] and not latest["can_reply"]
    earlier=history(cur,profile,route,before=latest["messages"][0]["sequence"],expected_revision=expected)
    assert [m["message"] for m in earlier["messages"]]==["9"]
    assert earlier["messages"][0]["media_ready"] and not earlier["earlier_available"]
    assert media(cur,profile,route,"9",expected_revision=expected)==("audio/ogg",b"OggS synthetic")
    with pytest.raises(TenantLinearError):
        media(cur,profile,{**route,"conversation_id":"other"},"9")
    with pytest.raises(TenantLinearError,match="external_route_changed"):
        history(cur,profile,route,expected_revision="a"*64)
    with pytest.raises(TenantLinearError,match="external_route_changed"):
        media(cur,profile,route,"9",expected_revision=expected,expected_scope=scope_key(TENANT,route,expected))


def test_revocation_wrong_tenant_and_corrupt_media_fail_closed(archived):
    cur,profile,active=archived
    route={"provider":"tiktok","channel_id":ACCOUNT,"conversation_id":"thread","lead_id":0}
    with pytest.raises(TenantLinearError):
        history(cur,{**profile,"tenant_id":ACCOUNT},route)
    with pytest.raises(TenantLinearError):
        proof(cur,profile,{**route,"channel_id":TENANT})
    active["active"]=False  # client profile is still active but server ACL was revoked
    for fn in (lambda:history(cur,profile,route),lambda:media(cur,profile,route,"9")):
        with pytest.raises(TenantLinearError):
            fn()
    active["active"]=True
    cur.connection.execute("UPDATE saas_tiktok_native_archive_cohorts SET archive_digest='wrong'")
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        proof(cur,profile,route)
    cur.connection.rollback()
    cur.connection.execute("UPDATE tiktok_legacy_archive.records SET payload_sha='wrong' WHERE table_name='message_media'")
    with pytest.raises(TenantLinearError,match="archive_media_integrity_failed"):
        media(cur,profile,route,"9")
