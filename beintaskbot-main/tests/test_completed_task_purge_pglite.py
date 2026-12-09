"""Physical purge and observed/unbound reimport via isolated PostgreSQL/WASM."""
from contextlib import nullcontext
from uuid import uuid4
import pytest
from test_kommo_board_provenance_postgres import A,B,STAMP,board,cache,database,db,seed,source
from tenant_crm_import_provenance import observe_page
from tenant_crm_relation_identity import current_binding
from tenant_crm_repository import CRMRepository
from tenant_crm_sync_store import SyncPageStore, connection_id
import tenant_crm_sync_schema as sync_schema
import tenant_completed_task_purge as purge
import tenant_task_purge_marker as markers
from tenant_task_deal_binding import migrate as migrate_deal_links
from tenant_kommo_local_state import migrate as migrate_local
from tenant_task_flow import TaskFlowError

NATIVE_DONE="10000000-0000-4000-8000-000000000777"
NATIVE_OPEN="10000000-0000-4000-8000-000000000778"
EXTERNAL_ROUTE="10000000-0000-4000-8000-000000000779"
EXTERNAL_OTHER="10000000-0000-4000-8000-000000000780"



def owner(tenant=A,actor=11):
    return {"tenant_id":tenant,"telegram_id":actor,"role":"owner","active":True}


@pytest.fixture
def fixture(board, monkeypatch):
    monkeypatch.setenv("CRM_COMPLETED_TASK_PURGE_TENANT",A)
    # Standalone component tests deliberately isolate the receipt interlock.
    # The integrated fixture proves it against the actual global apply path.
    import tenant_hidden_kommo_pipeline_purge as pipeline
    monkeypatch.setattr(pipeline,"require_before_completed_purge",lambda *_:None)
    monkeypatch.setattr(purge,"EXPECTED_NATIVE",1)
    monkeypatch.setattr(purge,"EXPECTED_KOMMO",2)
    monkeypatch.setattr(purge,"EXPECTED_HIDDEN",1)
    monkeypatch.setattr(purge,"_connect",lambda:board)
    monkeypatch.setattr(sync_schema,"_ensure_schema",lambda _:None)
    monkeypatch.setattr(sync_schema,"_ready",False)
    sync_schema.ensure_sync_schema(board)
    with board.cursor() as cur:
        markers.migrate(cur);migrate_local(cur);migrate_deal_links(cur)
    raw,obs=seed(board,"tasks",{"id":41,"is_completed":True,"updated_at":100})
    seed(board,"tasks",{"id":42,"is_completed":True,"updated_at":100})
    seed(board,"tasks",{"id":43,"is_completed":False,"updated_at":100})
    board.execute("UPDATE saas_crm_tasks SET completed=true WHERE tenant_id=%s AND kommo_task_id IN (41,42)",(A,))
    board.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,deleted_at) VALUES(%s,89,now())",(A,))
    board.execute("UPDATE saas_crm_tasks SET kommo_lead_id=89 WHERE kommo_task_id=42")
    board.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,status)
      VALUES(%s,%s,'Synthetic done',11,'completed'),(%s,%s,'Synthetic open',11,'open')""",(A,NATIVE_DONE,A,NATIVE_OPEN))
    board.execute("""INSERT INTO saas_external_dialog_routes
      (tenant_id,id,provider,account_id,thread_id,peer_id,source_revision)
      VALUES(%s,%s,'tiktok',%s,'thread-fixture','peer-fixture','route-fixture')""",(A,EXTERNAL_ROUTE,str(uuid4())))
    board.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
      VALUES(%s,%s,'task',%s,11),(%s,%s,'deal',%s,11)""",(A,EXTERNAL_ROUTE,NATIVE_DONE,A,EXTERNAL_ROUTE,EXTERNAL_OTHER))
    board.execute("""INSERT INTO saas_external_dialog_phones(tenant_id,route_id,phone,origin)
      VALUES(%s,%s,'+994500001122','staff')""",(A,EXTERNAL_ROUTE))
    board.execute("""INSERT INTO saas_crm_task_deal_bindings
        (tenant_id,task_source,task_ref,task_account,task_generation,revision,deal_source,deal_ref,changed_by)
      VALUES(%s,'kommo','41',%s,%s,%s,'kommo','89',11)""",(A,obs.binding.account_id,obs.binding.connection_generation,str(uuid4())))
    board.execute("""INSERT INTO saas_crm_messages
      (tenant_id,id,kommo_lead_id,external_id,direction,body,happened_at)
      VALUES(%s,%s,89,'fixture-only','incoming','Unrelated synthetic message',now())""",(A,str(uuid4())))
    board.commit()
    return board,obs


def sync(db, account, *, new_generation=False):
    if new_generation:
        db.execute("UPDATE saas_tenant_integrations SET connected_at=connected_at+interval '1 day',account_domain=%s WHERE tenant_id=%s",(account,A))
    integration=db.execute("SELECT provider,account_domain,connected_at FROM saas_tenant_integrations WHERE tenant_id=%s",(A,))[0]
    with db.cursor() as cur: ident=connection_id(cur,A)
    run=str(uuid4())
    db.execute("""INSERT INTO saas_crm_sync_jobs(tenant_id,resource,run_id,connection_id,status)
        VALUES(%s,'tasks',%s,%s,'running') ON CONFLICT(tenant_id,resource)
        DO UPDATE SET run_id=EXCLUDED.run_id,connection_id=EXCLUDED.connection_id,status='running'""",(A,run,ident))
    db.commit()
    raw={"id":41,"is_completed":False,"updated_at":300,"text":"Unrelated different account"}
    observed=observe_page(A,"tasks",integration,{"_embedded":{"tasks":[raw]}}).observation
    SyncPageStore(db,{"tenant_id":A,"resource":"tasks","run_id":run,"connection_id":ident}).save_page(
      [{"kommo_task_id":41,"text":raw["text"],"completed":False,"raw":raw}],done=False,observation=observed)


def test_exact_physical_delete_and_reimport_paths(fixture):
    db,obs=fixture
    plan=purge.preview(owner())
    assert (plan["native"],plan["kommo"],plan["hidden"],plan["unverified"])==(1,2,1,0)
    messages=db.execute("SELECT id::text,body FROM saas_crm_messages ORDER BY id");db.commit()
    result=purge.execute(owner(),plan["fingerprint"])
    assert result["purged"]==3 and result["local_only"]
    assert db.execute("SELECT id::text FROM saas_crm_native_tasks")==[{"id":NATIVE_OPEN}]
    assert db.execute("SELECT kommo_task_id FROM saas_crm_tasks")==[{"kommo_task_id":43}]
    assert db.execute("SELECT external_id FROM saas_crm_board_provenance WHERE resource='tasks'")==[{"external_id":43}]
    assert db.execute("SELECT count(*) AS n FROM saas_crm_task_deal_bindings")[0]["n"]==0
    assert db.execute("SELECT count(*) AS n FROM saas_crm_deals")[0]["n"]==1
    assert db.execute("SELECT id::text,body FROM saas_crm_messages ORDER BY id")==messages
    assert db.execute("SELECT id::text FROM saas_external_dialog_routes")==[{"id":EXTERNAL_ROUTE}]
    assert db.execute("SELECT route_id::text FROM saas_external_dialog_phones")==[{"route_id":EXTERNAL_ROUTE}]
    assert db.execute("SELECT kind,id::text FROM saas_external_dialog_documents")==[{"kind":"deal","id":EXTERNAL_OTHER}]
    assert db.execute("SELECT count(*) AS n FROM saas_crm_task_purge_markers")[0]["n"]==2
    db.commit()
    repo=CRMRepository(lambda:nullcontext(db),lambda _:None)
    assert repo.upsert_tasks(tenant_id=A,tasks=[{"kommo_task_id":41,"text":"Unbound duplicate"}])==0
    sync(db,obs.binding.account_id,new_generation=True)
    assert repo.get_task(tenant_id=A,kommo_task_id=41) is None
    sync(db,"different.kommo.com",new_generation=True)
    assert repo.get_task(tenant_id=A,kommo_task_id=41)["text"]=="Unrelated different account"


def test_expected_scope_owner_digest_and_commands_fail_closed(fixture):
    db,_=fixture
    opening=purge.preview(owner())
    with pytest.raises(TaskFlowError,match="task_purge_unavailable"):
        purge.preview(owner(B))
    db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,71,'admin','Synthetic admin')",(A,))
    db.commit()
    with pytest.raises(TaskFlowError,match="task_forbidden"):
        purge.preview(owner(actor=71))
    db.execute("""INSERT INTO saas_task_commands(tenant_id,actor_id,request_id,fingerprint,state)
      VALUES(%s,11,%s,'fixture','{"step":"waiting_approval","completion_input":{"task_id":"41"}}')""",(A,str(uuid4())))
    db.commit()
    assert purge.preview(owner())["blockers"]=={"commands":1}
    with pytest.raises(TaskFlowError,match="task_purge_scope_changed"):
        purge.execute(owner(),opening["fingerprint"])
    db.execute("DELETE FROM saas_task_commands WHERE tenant_id=%s",(A,));db.commit()
    cache(db,"tasks",{"id":41,"is_completed":True,"updated_at":204});db.commit()
    assert purge.preview(owner())["unverified"]==1
    with pytest.raises(TaskFlowError,match="task_purge_scope_changed"):
        purge.execute(owner(),opening["fingerprint"])
    assert db.execute("SELECT count(*) AS n FROM saas_crm_task_purge_markers")[0]["n"]==0
    assert db.execute("SELECT count(*) AS n FROM saas_crm_tasks")[0]["n"]==3

def test_existing_hidden_edge_and_request_block_without_removing_the_route(fixture):
    db,_=fixture
    opening=purge.preview(owner())
    db.execute("""INSERT INTO saas_external_document_edges(tenant_id,route_id,left_kind,left_id,right_kind,right_id)
      VALUES(%s,%s,'deal',%s,'task',%s)""",(A,EXTERNAL_ROUTE,EXTERNAL_OTHER,NATIVE_DONE))
    db.commit()
    assert purge.preview(owner())["blockers"]=={"external_right_edges":1}
    with pytest.raises(TaskFlowError,match="task_purge_scope_changed"):
        purge.execute(owner(),opening["fingerprint"])
    assert db.execute("SELECT count(*) AS n FROM saas_external_dialog_documents")[0]["n"]==2
    db.execute("DELETE FROM saas_external_document_edges WHERE tenant_id=%s",(A,))
    db.execute("""INSERT INTO saas_external_document_requests
      (tenant_id,actor_id,request_id,route_id,input_hash,kind,document_id) VALUES(%s,11,%s,%s,'fixture-hash','task',%s)""",
      (A,str(uuid4()),EXTERNAL_ROUTE,NATIVE_DONE))
    db.commit()
    assert purge.preview(owner())["blockers"]=={"external_document_requests":1}
    assert db.execute("SELECT count(*) AS n FROM saas_external_dialog_routes")[0]["n"]==1


def test_unknown_external_attachment_cascade_blocks(fixture):
    db,_=fixture
    db.execute("""CREATE TABLE fixture_task_attachment (
      tenant_id UUID,route_id UUID,kind TEXT,id UUID,
      FOREIGN KEY (tenant_id,route_id,kind,id)
       REFERENCES saas_external_dialog_documents(tenant_id,route_id,kind,id) ON DELETE CASCADE)""")
    db.commit()
    try:
        result=purge.preview(owner())
        assert result["fingerprint"] is None and result["blockers"]=={"unexpected_external_document_refs":1}
    finally:
        db.execute("DROP TABLE fixture_task_attachment")
        db.commit()



def test_exactly_two_native_links_on_one_route_are_removed(fixture,monkeypatch):
    db,_=fixture
    other_done="10000000-0000-4000-8000-000000000781"
    monkeypatch.setattr(purge,"EXPECTED_NATIVE",2)
    db.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,status)
      VALUES(%s,%s,'Second synthetic done',11,'completed')""",(A,other_done))
    db.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
      VALUES(%s,%s,'task',%s,11)""",(A,EXTERNAL_ROUTE,other_done))
    db.commit()
    first=purge.preview(owner())
    assert first["native"]==2 and first["fingerprint"], first
    assert purge.execute(owner(),first["fingerprint"])["native"]==2
    assert db.execute("SELECT id::text FROM saas_external_dialog_routes")==[{"id":EXTERNAL_ROUTE}]
    assert db.execute("SELECT kind,id::text FROM saas_external_dialog_documents")==[{"kind":"deal","id":EXTERNAL_OTHER}]

def test_disconnected_verified_same_account_purges_with_fresh_confirmation(fixture):
    db,obs=fixture
    connected=purge.preview(owner())
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    offline=purge.preview(owner())
    assert offline["fingerprint"] and offline["fingerprint"]!=connected["fingerprint"]
    with pytest.raises(TaskFlowError,match="task_purge_scope_changed"):
        purge.execute(owner(),connected["fingerprint"])
    assert purge.execute(owner(),offline["fingerprint"])["purged"]==3
    with db.cursor() as cur:
        assert markers.skip_ids(cur,A,[41],obs.binding)=={41}
    assert db.execute("SELECT kommo_task_id FROM saas_crm_tasks")==[{"kommo_task_id":43}]


def test_disconnected_multiple_accounts_and_conflicting_hint_are_refused(fixture):
    db,obs=fixture
    db.execute("UPDATE saas_tenant_integrations SET account_domain='different.kommo.com',status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    first=purge.preview(owner())
    assert first["fingerprint"] is None and first["blockers"]=={"unverified_account_lineage":1}
    db.execute("UPDATE saas_tenant_integrations SET account_domain=%s WHERE tenant_id=%s",(obs.binding.account_id,A))
    db.execute("UPDATE saas_crm_board_provenance SET account_id='different.kommo.com' WHERE tenant_id=%s AND resource='tasks' AND external_id=42",(A,))
    db.commit()
    second=purge.preview(owner())
    assert second["fingerprint"] is None and second["blockers"]=={"unverified_account_lineage":1}
    assert db.execute("SELECT count(*) AS n FROM saas_crm_task_purge_markers")[0]["n"]==0


def test_disconnected_with_removed_integration_row_uses_only_exact_historical_evidence(fixture):
    db,_=fixture
    db.execute("DELETE FROM saas_tenant_integrations WHERE tenant_id=%s AND provider IN ('kommo','kommo_manual')",(A,))
    db.commit()
    plan=purge.preview(owner())
    assert plan["fingerprint"] and plan["unverified"]==0
    assert purge.execute(owner(),plan["fingerprint"])["purged"]==3


def test_post_pipeline_purge_proves_prior_batch_and_preserves_native_deal(fixture, monkeypatch):
    import json
    import tenant_hidden_kommo_pipeline_purge as pipeline

    db,_=fixture
    monkeypatch.setenv("CRM_COMPLETED_TASK_PURGE_POST_PIPELINE","1")
    monkeypatch.setenv("CRM_HIDDEN_PIPELINE_PURGE_PIPELINE_ID","999")
    monkeypatch.setattr(pipeline,"EXPECTED_PIPELINE",(3,3,2))
    monkeypatch.setattr(purge,"EXPECTED_KOMMO",3)
    assert purge.preview(owner())["blockers"]=={"pipeline_purge_not_verified":1}
    audit={"deal_count":3,"task_count":3,"open_task_count":2,
           "deleted_messages":pipeline.EXPECTED_EXACT_MESSAGES,
           "operator_read_cursors":pipeline.EXPECTED_EXACT_READ_CURSORS}
    db.execute('''INSERT INTO saas_tenant_audit_events
      (tenant_id,id,actor_telegram_id,action,entity_type,entity_id,payload)
      VALUES(%s,%s,11,'kommo_hidden_pipeline_purged_in_crm','purge_batch','test',%s::jsonb)''',
      (A,str(uuid4()),json.dumps(audit)))
    deal=str(uuid4())
    db.execute('''INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s,'test-purge')''',(A,))
    db.execute('''INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
      VALUES(%s,'test-purge','open','Open')''',(A,))
    db.execute('''INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id)
      VALUES(%s,%s,'Preserve native deal','test-purge','open')''',(A,deal))
    db.execute('UPDATE saas_crm_native_tasks SET deal_id=%s WHERE tenant_id=%s AND id=%s',(deal,A,NATIVE_DONE))
    db.execute('''INSERT INTO saas_crm_task_deal_bindings
        (tenant_id,task_source,task_ref,task_account,task_generation,revision,
         deal_source,deal_ref,deal_account,deal_generation,changed_by)
      VALUES(%s,'native',%s,'','',%s,'native',%s,'','',11)''',(A,NATIVE_DONE,str(uuid4()),deal))
    db.commit()
    messages=db.execute("SELECT id::text,body FROM saas_crm_messages ORDER BY id")
    db.commit()
    opening=purge.preview(owner())
    assert opening["fingerprint"] and opening["native"]==1 and opening["kommo"]==2
    db.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,pipeline_id) VALUES(%s,900,999)",(A,))
    db.commit()
    assert purge.preview(owner())["blockers"]=={"pipeline_purge_not_verified":1}
    db.execute("DELETE FROM saas_crm_deals WHERE tenant_id=%s AND kommo_lead_id=900",(A,))
    db.execute("UPDATE saas_crm_task_deal_bindings SET deal_account='foreign' WHERE tenant_id=%s AND task_source='native'",(A,))
    db.commit()
    assert purge.preview(owner())["blockers"]=={"native_deal_bindings":1}
    with pytest.raises(TaskFlowError,match="task_purge_scope_changed"):
        purge.execute(owner(),opening["fingerprint"])
    assert db.execute("SELECT count(*) AS n FROM saas_crm_native_tasks")[0]["n"]==2
    db.execute("UPDATE saas_crm_task_deal_bindings SET deal_account='' WHERE tenant_id=%s AND task_source='native'",(A,))
    db.commit()
    with monkeypatch.context() as bad:
        bad.setattr(markers,"skip_ids",lambda *_:set())
        with pytest.raises(TaskFlowError,match="task_purge_postflight_failed"):
            purge.execute(owner(),opening["fingerprint"])
    assert purge.preview(owner())["fingerprint"]==opening["fingerprint"]
    assert purge.execute(owner(),opening["fingerprint"])["purged"]==3
    assert db.execute("SELECT id::text FROM saas_crm_native_deals WHERE tenant_id=%s",(A,))==[{"id":deal}]
    assert db.execute("SELECT id::text FROM saas_crm_native_tasks WHERE tenant_id=%s",(A,))==[{"id":NATIVE_OPEN}]
    assert db.execute("SELECT id::text,body FROM saas_crm_messages ORDER BY id")==messages
    assert db.execute("SELECT count(*) AS n FROM saas_crm_task_deal_bindings")[0]["n"]==0
