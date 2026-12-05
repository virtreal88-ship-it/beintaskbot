"""Native lifecycle and archive hydration use synthetic SQLite + PostgreSQL/WASM only."""
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"tests"))
from test_tiktok_archive_import import ACCOUNT,TENANT,loader,postgres,source,take
from test_tenant_tiktok_archive_read import MappingCursor

from tenant_linear_policy import TenantLinearError
from tenant_tiktok_native_work import authorize_human_send,hydrate_thread,migrate,pin_final_snapshot,read,transition

INCARNATION="00000000-0000-4000-8000-000000000301"
RECEIPT="00000000-0000-4000-8000-000000000401"
PROVIDER_ACCOUNT="zernio-fixture-account"
ROUTE=(TENANT,ACCOUNT,INCARNATION,"thread")
OWNER={"tenant_id":TENANT,"telegram_id":11}


class Cursor(MappingCursor):
    def execute(self,sql,values=()):
        return self.connection.execute(sql,values)


@pytest.fixture
def fixture(postgres,source,tmp_path,monkeypatch):
    monkeypatch.setenv("TIKTOK_PILOT_ENABLED","1")
    monkeypatch.setenv("TIKTOK_PILOT_TENANT_ID",TENANT)
    monkeypatch.setenv("TIKTOK_PILOT_ACCOUNT_ID",ACCOUNT)
    monkeypatch.setenv("TIKTOK_STAFF_ENABLED","1")
    staff={11:{"role":"owner","active":True,"tenant_status":"active"},
           22:{"role":"owner","active":True,"tenant_status":"active"}}
    monkeypatch.setattr("tenant_scoped_access_store.read_access_profile",
        lambda cur,tenant,actor,lock:staff.get(actor) if tenant==TENANT else None)
    source.transition(TENANT,ACCOUNT,"thread","11","accept",0)
    source.transition(TENANT,ACCOUNT,"thread","11","transfer",1,target="22")
    archive=take(source,tmp_path,"legacy")
    digest=loader.snapshot.verify(archive)["sha256"]
    assert loader.import_snapshot(postgres,archive,TENANT,ACCOUNT,1,0)=="complete"
    cur=Cursor(postgres)
    cur.execute("""CREATE TABLE saas_zernio_tiktok_bindings(
        tenant_id uuid,source_id uuid,incarnation uuid,account_id text,state text)""")
    cur.execute("""CREATE TABLE saas_zernio_tiktok_send_routes(
        tenant_id uuid,source_id uuid,incarnation uuid,conversation_id text,
        provider_conversation_id text,identity_receipt uuid)""")
    migrate(cur)
    postgres.commit()
    return cur,digest,staff


def activate(cur,digest):
    pin_final_snapshot(cur,TENANT,ACCOUNT,1,digest,RECEIPT,
                       verify_cutover=lambda *args:args[1:]==(TENANT,ACCOUNT,1,digest,RECEIPT))
    cur.execute("INSERT INTO saas_zernio_tiktok_bindings VALUES(%s,%s,%s,%s,'active')",
                (TENANT,ACCOUNT,INCARNATION,PROVIDER_ACCOUNT))
    cur.execute("INSERT INTO saas_zernio_tiktok_send_routes VALUES(%s,%s,%s,%s,'remote-thread',%s)",(*ROUTE,RECEIPT))


def test_archive_hydration_is_exact_read_safe_and_never_rewinds(fixture):
    cur,digest,_=fixture
    with pytest.raises(TenantLinearError,match="archive_snapshot_unverified"):
        hydrate_thread(cur,TENANT,ACCOUNT,"thread")
    with pytest.raises(TenantLinearError,match="archive_snapshot_unverified"):
        pin_final_snapshot(cur,TENANT,ACCOUNT,1,digest,RECEIPT,verify_cutover=lambda *args:False)
    activate(cur,digest)
    saved=hydrate_thread(cur,TENANT,ACCOUNT,"thread")
    assert saved.response()=={"state":"accepted","operator":"22","revision":2}
    assert read(cur,OWNER,*ROUTE)==saved.response()
    with pytest.raises(TenantLinearError,match="tiktok_work_not_assigned"):
        transition(cur,OWNER,*ROUTE,"close",2)
    assigned={**OWNER,"telegram_id":22}
    assert transition(cur,assigned,*ROUTE,"close",2)=={"state":"closed","operator":"22","revision":3}
    with pytest.raises(TenantLinearError,match="tiktok_work_changed"):
        transition(cur,assigned,*ROUTE,"start",2)
    assert transition(cur,OWNER,*ROUTE,"start",3)=={"state":"accepted","operator":"11","revision":4}
    assert hydrate_thread(cur,TENANT,ACCOUNT,"thread").revision==4
    cur.execute("""SELECT revision,state,operator_id,performed_by,imported
      FROM saas_tiktok_native_dialog_work_events ORDER BY revision""")
    events=cur.fetchall()
    assert [(r["revision"],r["state"],r["operator_id"],r["performed_by"],r["imported"]) for r in events]==[
        (1,"accepted",11,None,True),(2,"accepted",22,None,True),
        (3,"closed",22,22,False),(4,"accepted",11,11,False)]


def test_missing_exact_mapping_and_changed_acl_or_work_fence_sender(fixture):
    cur,digest,staff=fixture
    activate(cur,digest)
    hydrate_thread(cur,TENANT,ACCOUNT,"thread")
    command=SimpleNamespace(tenant=TENANT,source=ACCOUNT,incarnation=INCARNATION,account=PROVIDER_ACCOUNT,
        conversation="thread",provider_conversation="remote-thread",actor=22,work_revision=2,
        agent_ref=None,agent_version=None)
    assert authorize_human_send(cur,command,{})
    for patch in (dict(provider_conversation="foreign"),dict(work_revision=1),dict(actor=11),dict(incarnation=ACCOUNT),
                  dict(agent_ref=RECEIPT,agent_version=1)):
        assert not authorize_human_send(cur,SimpleNamespace(**(vars(command)|patch)),{})
    staff[22]["active"]=False
    assert not authorize_human_send(cur,command,{})
    with pytest.raises(TenantLinearError,match="tiktok_work_unavailable"):
        transition(cur,{**OWNER,"telegram_id":22},*ROUTE,"close",2)
    staff[22]["active"]=True
    cur.execute("UPDATE saas_zernio_tiktok_bindings SET state='stopped'")
    assert not authorize_human_send(cur,command,{})
    with pytest.raises(TenantLinearError,match="mapping_unavailable"):
        read(cur,OWNER,*ROUTE)
