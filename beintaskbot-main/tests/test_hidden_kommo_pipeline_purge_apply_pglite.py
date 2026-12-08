"""Exact purge transaction synthetic SQL test; never calls production or Kommo."""
from contextlib import contextmanager

import pytest
from psycopg.sql import Composable
from test_retained_kommo_chat_scope_pglite import A, board, chat, database, db, seed, source
from tenant_board_columns import migrate as catalog_migrate
from tenant_kommo_local_state import migrate as state_migrate
from tenant_task_customer import migrate as customer_migrate
from tenant_task_purge_marker import marker as task_marker, migrate as task_migrate
from tenant_lead_purge_marker import migrate as lead_migrate

import tenant_hidden_kommo_pipeline_purge as purge

KEY='synthetic-private-key-for-isolated-tests-only'
EXACT=(1,2,1)


class Result:
    def __init__(self,rows): self.rows=rows
    def fetchone(self): return self.rows[0] if self.rows else None
    def fetchall(self): return self.rows


class Adapter:
    def __init__(self,board): self.board=board
    def execute(self,statement,params=()):
        return Result(self.board.execute(
            statement.as_string() if isinstance(statement,Composable) else statement,params))
    @contextmanager
    def cursor(self):
        with self.board.cursor() as cur:
            class Wrapped:
                def execute(self,s,p=()): return cur.execute(s,p)
                def fetchone(self): return cur.fetchone()
                def fetchall(self): return cur.fetchall()
                def executemany(self,s,p): return cur.executemany(
                    s.as_string() if isinstance(s,Composable) else s,p)
            yield Wrapped()


@pytest.fixture
def cohort(chat,monkeypatch):
    board,account,_=chat
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_TENANT',A)
    for task in (90,91):
        seed(board,'tasks',{'id':task,'entity_id':78,'updated_at':100,'is_completed':task==90})
    board.execute("UPDATE saas_crm_tasks SET kommo_lead_id=78,completed=(kommo_task_id=90) WHERE tenant_id=%s::uuid",(A,))
    with board.cursor() as cur:
        catalog_migrate(cur); state_migrate(cur); customer_migrate(cur); task_migrate(cur); lead_migrate(cur)
    board.execute("""INSERT INTO saas_crm_kommo_board_catalog(tenant_id,account_id,original_catalog)
        VALUES (%s::uuid,%s,'{"20":{"name":"Sövdələşmələr"}}')""",(A,account))
    board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,active)
        VALUES(%s::uuid,'20','Sövdələşmələr',false)""",(A,))
    board.commit()
    return board,(A,11,account,'20','Sövdələşmələr',EXACT)


def test_receipt_verified_overlap_and_same_message_rows(cohort):
    board,args=cohort
    conn=Adapter(board)
    prepared=purge.prepare(conn,*args,key=KEY)
    receipt=prepared['receipt']
    assert not prepared['blockers']
    assert prepared['message_count']==1 and len(prepared['histories'])==1
    before=conn.execute("SELECT * FROM saas_crm_messages WHERE kommo_lead_id=78").fetchall()
    board.execute("DELETE FROM saas_crm_tasks WHERE kommo_task_id=90")
    board.execute("DELETE FROM saas_crm_board_provenance WHERE resource='tasks' AND external_id=90")
    with pytest.raises(ValueError,match='receipt_overlap_unverified'):
        purge.prepare(conn,*args,receipt=receipt,key=KEY)
    board.execute("INSERT INTO saas_crm_task_purge_markers VALUES(%s::uuid,%s,%s)",(A,*task_marker(A,args[2],90)))
    preview=purge.prepare(conn,*args,receipt=receipt,key=KEY)
    assert preview['overlap']==1
    outcome=purge.apply(conn,*args,prior=preview['fingerprint'],receipt=receipt,key=KEY,
                       expected_histories=1,expected_messages=1)
    assert outcome['status']=='purged' and outcome['task_count']==1
    assert before==conn.execute("SELECT * FROM saas_crm_messages WHERE kommo_lead_id=78").fetchall()
    assert not conn.execute("SELECT * FROM saas_crm_deals WHERE kommo_lead_id=78").fetchall()
    assert not conn.execute("SELECT * FROM saas_crm_tasks WHERE kommo_lead_id=78").fetchall()
    assert conn.execute("SELECT count(*) n FROM saas_crm_retained_kommo_chat_scope").fetchone()['n']==1


def test_rejects_stale_preview_before_mutating(cohort):
    board,args=cohort
    conn=Adapter(board)
    prepared=purge.prepare(conn,*args,key=KEY)
    with pytest.raises(ValueError,match='preview_changed'):
        purge.apply(conn,*args,prior='0'*64,receipt=prepared['receipt'],key=KEY,
                    expected_histories=1,expected_messages=1)
    assert conn.execute("SELECT count(*) n FROM saas_crm_deals WHERE kommo_lead_id=78").fetchone()['n']==1
    assert conn.execute("SELECT count(*) n FROM saas_crm_retained_kommo_chat_scope").fetchone()['n']==0


def test_integrated_completed_then_pipeline_requires_private_receipt(cohort,monkeypatch,tmp_path):
    import json
    from tenant_task_flow import TaskFlowError
    import tenant_completed_task_purge as completed
    board,args=cohort
    conn=Adapter(board)
    monkeypatch.setattr(purge,'EXPECTED_PIPELINE',EXACT)
    monkeypatch.setattr(completed,'EXPECTED_NATIVE',1)
    monkeypatch.setattr(completed,'EXPECTED_KOMMO',2)
    monkeypatch.setattr(completed,'EXPECTED_HIDDEN',1)
    monkeypatch.setattr(completed,'_connect',lambda:board)
    monkeypatch.setenv('CRM_COMPLETED_TASK_PURGE_TENANT',A)
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_PIPELINE_ID','20')
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_KEY',KEY)
    monkeypatch.delenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_FILE',raising=False)
    native_id=board.execute("""INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,status)
        VALUES(%s::uuid,gen_random_uuid(),'Synthetic completed',11,'completed') RETURNING id::text""",(A,))[0]['id']
    route=board.execute("""INSERT INTO saas_external_dialog_routes
        (tenant_id,id,provider,account_id,thread_id,peer_id,source_revision)
        VALUES(%s::uuid,gen_random_uuid(),'tiktok',gen_random_uuid(),'thread','peer','source')
        RETURNING id::text""",(A,))[0]['id']
    board.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
        VALUES(%s::uuid,%s::uuid,'task',%s::uuid,11)""",(A,route,native_id))
    seed(board,'tasks',{'id':92,'entity_id':79,'updated_at':100,'is_completed':True})
    board.execute("UPDATE saas_crm_tasks SET completed=true,kommo_lead_id=79 WHERE kommo_task_id=92")
    board.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,deleted_at) VALUES(%s::uuid,79,now())",(A,))
    board.commit()
    owner={'tenant_id':A,'telegram_id':11,'role':'owner','active':True}
    task_preview=completed.preview(owner)
    assert task_preview['fingerprint'], task_preview
    before=purge.prepare(conn,*args,key=KEY)
    receipt=before['receipt']
    with pytest.raises(ValueError,match='completed_purge_must_run_first'):
        purge.apply(conn,*args,prior=before['fingerprint'],receipt=receipt,key=KEY,
                    expected_histories=1,expected_messages=1)
    board.rollback()
    with pytest.raises(TaskFlowError,match='task_purge_pipeline_receipt_required'):
        completed.execute(owner,task_preview['fingerprint'])
    assert board.execute("SELECT count(*) n FROM saas_crm_tasks WHERE tenant_id=%s::uuid",(A,))[0]['n']==3
    # Tampering with the receipt cannot cross the interlock.
    path=tmp_path/'private.json'
    monkeypatch.setenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_FILE',str(path))
    path.write_text(json.dumps({**receipt,'mac':'0'*64}),encoding='utf-8')
    path.chmod(0o600)
    with pytest.raises(TaskFlowError,match='task_purge_pipeline_receipt_required'):
        completed.execute(owner,task_preview['fingerprint'])
    path.write_text(json.dumps(receipt),encoding='utf-8')
    assert completed.execute(owner,task_preview['fingerprint'])['purged']==3
    after=purge.prepare(conn,*args,receipt=receipt,key=KEY)
    assert after['overlap']==1
    result=purge.apply(conn,*args,prior=after['fingerprint'],receipt=receipt,key=KEY,
                       expected_histories=1,expected_messages=1)
    assert result['status']=='purged' and result['task_count']==1
    assert board.execute("SELECT count(*) n FROM saas_crm_deals WHERE kommo_lead_id=79")[0]['n']==1
    assert board.execute("SELECT count(*) n FROM saas_crm_messages WHERE kommo_lead_id=78")[0]['n']==1
