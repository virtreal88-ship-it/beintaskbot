"""Existing deal selections under isolated real PostgreSQL locking."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import psycopg
import pytest
from psycopg.rows import dict_row
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db
from test_internal_ai_tools import workspace,PROFILE,runtime
from test_ai_existing_deal_selection import setup,selection


@pytest.mark.parametrize('scoped',[True,False])
def test_concurrent_confirmations_apply_one_assignment(workspace,monkeypatch,scoped):
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true' if scoped else 'false')
    deal,trigger=setup(workspace)
    op,choices=selection(workspace,trigger)
    data={'decision':'approve','deal_id':deal,'selection_token':choices['selection_token']}
    def connect():
        connection=psycopg.connect(workspace.dsn,row_factory=dict_row)
        connection.execute("SET statement_timeout='8s'")
        return connection
    monkeypatch.setattr(runtime,'_connect',connect)
    barrier=Barrier(2)
    def approve():
        barrier.wait(5)
        return runtime.resolve(PROFILE,op['id'],data)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(approve) for _ in range(2)]
        first,second=[future.result(timeout=12) for future in futures]
    assert first==second and first['state']=='applied' and first['result']['deal_id']==deal
    with connect() as conn:
        assert conn.execute('SELECT responsible_id FROM saas_crm_native_deals WHERE id=%s',(deal,)).fetchone()=={'responsible_id':33}
        assert conn.execute('SELECT count(*) AS n FROM saas_ai_tool_operations WHERE id=%s AND state=\'applied\'',(op['id'],)).fetchone()=={'n':1}


@pytest.mark.parametrize('scoped',[True,False])
def test_two_different_approvals_recheck_card_revision(workspace,monkeypatch,scoped):
    from test_internal_ai_tools import A,AGENT,ROUTE
    from test_ai_crm_tools_sources import seed_trigger
    from tenant_linear_policy import TenantLinearError
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true' if scoped else 'false')
    deal,first=setup(workspace)
    second=seed_trigger(workspace,['crm_assign_deal'],native_responsible_id=33,crm_deal_target='existing')
    workspace.commit()
    with workspace.cursor() as cur:
        plan=runtime.prepare(cur,A,11,AGENT,ROUTE,'m1')
        ops=runtime.propose(cur,A,11,{'id':AGENT,'version':1},plan,{first,second})
    workspace.commit()
    assert len(ops)==2
    choices=[runtime.resolve(PROFILE,op['id'],{'decision':'list_deals'}) for op in ops]
    def connect():
        connection=psycopg.connect(workspace.dsn,row_factory=dict_row)
        connection.execute("SET statement_timeout='8s'")
        return connection
    monkeypatch.setattr(runtime,'_connect',connect)
    barrier=Barrier(2)
    def approve(index):
        barrier.wait(5)
        try:
            return runtime.resolve(PROFILE,ops[index]['id'],{'decision':'approve','deal_id':deal,
                'selection_token':choices[index]['selection_token']})['state']
        except TenantLinearError as error:
            return str(error)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(approve,index) for index in range(2)]
        results=[future.result(timeout=12) for future in futures]
    assert sorted(results)==['ai_tool_deal_selection_changed','applied']


def test_manual_edit_before_confirmation_invalidates_selection(workspace,monkeypatch):
    import tenant_crm_writer_fence as fence
    from tenant_linear_policy import TenantLinearError
    from test_ai_scoped_documents_postgres import wait_blocked,worker_pid
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    deal,trigger=setup(workspace)
    op,choices=selection(workspace,trigger)
    def connect():
        connection=psycopg.connect(workspace.dsn,row_factory=dict_row)
        connection.execute("SET statement_timeout='8s'")
        return connection
    monkeypatch.setattr(runtime,'_connect',connect)
    event,pids,ready=worker_pid()
    original=fence.lock_card
    def entering(cur,tenant,entity,ident):
        ready(cur.connection.info.backend_pid)
        return original(cur,tenant,entity,ident)
    monkeypatch.setattr(fence,'lock_card',entering)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect() as editor:
            editor.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(fence.card_key(PROFILE['tenant_id'],'deal',deal),))
            editor.execute("UPDATE saas_crm_native_deals SET title='Manual edit',updated_at=clock_timestamp() WHERE id=%s",(deal,))
            future=pool.submit(runtime.resolve,PROFILE,op['id'],{'decision':'approve','deal_id':deal,
                'selection_token':choices['selection_token']})
            assert event.wait(4)
            wait_blocked(connect,pids[0],editor.info.backend_pid)
        with pytest.raises(TenantLinearError,match='ai_tool_deal_selection_changed'):
            future.result(timeout=12)
    with connect() as conn:
        assert conn.execute('SELECT title,responsible_id FROM saas_crm_native_deals WHERE id=%s',(deal,)).fetchone()=={'title':'Manual edit','responsible_id':11}
