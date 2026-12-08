"""Exact purge transaction synthetic SQL test; never calls production or Kommo."""
from contextlib import contextmanager
from pathlib import Path
import sys

import pytest
from psycopg.sql import Composable
from test_retained_kommo_chat_scope_pglite import A, board, chat, database, db, seed, source
from tenant_board_columns import migrate as catalog_migrate
from tenant_kommo_local_state import migrate as state_migrate
from tenant_task_customer import migrate as customer_migrate
from tenant_task_purge_marker import marker as task_marker, migrate as task_migrate
from tenant_lead_purge_marker import migrate as lead_migrate

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
import purge_hidden_kommo_pipeline as purge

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
        seed(board,'tasks',{'id':task,'entity_id':78,'updated_at':100})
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
