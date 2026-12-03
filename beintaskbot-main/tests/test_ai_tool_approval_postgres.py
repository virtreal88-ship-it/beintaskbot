"""Racing approvals and revocation on separate, disposable PostgreSQL connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
from psycopg.rows import dict_row
import pytest

import tenant_ai_crm_tool_runtime as runtime
from tenant_linear_policy import TenantLinearError
from test_ai_scoped_documents_postgres import wait_blocked, worker_pid
from test_ai_tool_grant_revalidation import pending_task
from test_connect_channel_multiprocess import database
from test_internal_ai_tools import A, PROFILE, workspace
from test_tenant_support_inbox import db


@pytest.fixture
def approvals(workspace,monkeypatch):
    operation=pending_task(workspace)

    def connect():
        connection=psycopg.connect(workspace.dsn,row_factory=dict_row)
        connection.execute("SET statement_timeout='8s'")
        return connection

    monkeypatch.setattr(runtime,'_connect',connect)
    return operation,connect


def test_two_simultaneous_approvals_produce_one_task_and_one_receipt(approvals,monkeypatch):
    operation,connect=approvals
    barrier=Barrier(2)
    source_lock=runtime.lock_source

    def enter(cur,tenant,route):
        barrier.wait(6)
        source_lock(cur,tenant,route)

    monkeypatch.setattr(runtime,'lock_source',enter)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts=[pool.submit(runtime.resolve,PROFILE,operation,{'decision':'approve'}) for _ in range(2)]
        first,second=[attempt.result(timeout=12) for attempt in attempts]
    assert first==second
    assert first['state']=='applied'
    with connect() as conn:
        tasks=conn.execute('SELECT id::text AS id FROM saas_crm_native_tasks WHERE tenant_id=%s',(A,)).fetchall()
        assert tasks==[{'id':first['result']['task_id']}]
        receipts=conn.execute('SELECT state,result FROM saas_ai_tool_operations WHERE tenant_id=%s',(A,)).fetchall()
        assert receipts==[first]


def test_access_revoked_before_admission_blocks_write_and_records_denial(approvals,monkeypatch):
    operation,connect=approvals
    event,pids,ready=worker_pid()
    source_lock=runtime.lock_source

    def enter(cur,tenant,route):
        ready(cur.connection.info.backend_pid)
        source_lock(cur,tenant,route)

    monkeypatch.setattr(runtime,'lock_source',enter)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect() as revocation:
            revocation.execute("UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11",(A,))
            attempt=pool.submit(runtime.resolve,PROFILE,operation,{'decision':'approve'})
            assert event.wait(4)
            wait_blocked(connect,pids[0],revocation.info.backend_pid)
        with pytest.raises(TenantLinearError) as error:
            attempt.result(timeout=12)
        assert error.value.status==403
    with connect() as conn:
        assert conn.execute('SELECT id FROM saas_crm_native_tasks WHERE tenant_id=%s',(A,)).fetchall()==[]
        receipt=conn.execute('SELECT state,result FROM saas_ai_tool_operations WHERE id=%s',(operation,)).fetchone()
        assert receipt=={'state':'cancelled','result':{'reason':'permission_or_context_changed'}}
