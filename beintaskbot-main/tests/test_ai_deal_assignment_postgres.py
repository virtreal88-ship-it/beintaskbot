"""Deal assignment is serialized with employee deactivation on PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import psycopg
from psycopg.rows import dict_row
import pytest

import tenant_ai_crm_tool_runtime as runtime
from tenant_linear_policy import TenantLinearError
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db
from test_internal_ai_tools import A,PROFILE,ROUTE,workspace
from test_ai_crm_tools_sources import proposals
from test_ai_deal_assignment import setup
from test_ai_scoped_documents_postgres import wait_blocked,worker_pid


@pytest.fixture
def assignment(workspace,monkeypatch):
    trigger=setup(workspace)
    create,assign=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,create['id'],{'decision':'approve'})
    def connect():
        connection=psycopg.connect(workspace.dsn,row_factory=dict_row)
        connection.execute("SET statement_timeout='8s'")
        return connection
    monkeypatch.setattr(runtime,'_connect',connect)
    return assign,connect


def test_two_assignment_approvals_share_one_receipt(assignment,monkeypatch):
    assign,connect=assignment
    barrier=Barrier(2)
    original=runtime.lock_source
    def enter(cur,tenant,route):
        barrier.wait(6)
        original(cur,tenant,route)
    monkeypatch.setattr(runtime,'lock_source',enter)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts=[pool.submit(runtime.resolve,PROFILE,assign['id'],{'decision':'approve'}) for _ in range(2)]
        first,second=[attempt.result(timeout=12) for attempt in attempts]
    assert first==second and first['state']=='applied'
    with connect() as conn:
        assert conn.execute('SELECT responsible_id FROM saas_crm_native_deals WHERE tenant_id=%s',(A,)).fetchall()==[{'responsible_id':33}]
        assert conn.execute('SELECT state FROM saas_ai_tool_operations WHERE id=%s',(assign['id'],)).fetchone()=={'state':'applied'}


def test_employee_deactivated_before_assignment_is_not_assigned(assignment,monkeypatch):
    assign,connect=assignment
    event,pids,ready=worker_pid()
    original=runtime.lock_source
    def enter(cur,tenant,route):
        ready(cur.connection.info.backend_pid)
        original(cur,tenant,route)
    monkeypatch.setattr(runtime,'lock_source',enter)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with connect() as revoke:
            revoke.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=33',(A,))
            attempt=pool.submit(runtime.resolve,PROFILE,assign['id'],{'decision':'approve'})
            assert event.wait(4)
            wait_blocked(connect,pids[0],revoke.info.backend_pid)
        with pytest.raises(TenantLinearError):
            attempt.result(timeout=12)
    with connect() as conn:
        assert conn.execute('SELECT responsible_id FROM saas_crm_native_deals WHERE tenant_id=%s',(A,)).fetchall()==[{'responsible_id':11}]
