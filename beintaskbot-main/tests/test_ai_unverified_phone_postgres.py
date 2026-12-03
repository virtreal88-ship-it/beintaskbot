"""Concurrent approvals of an unverified phone note on disposable PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import psycopg
from psycopg.rows import dict_row

import tenant_ai_crm_tool_runtime as runtime
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db
from test_internal_ai_tools import A,PROFILE,ROUTE,workspace
from test_ai_crm_tools_sources import proposals
from test_ai_unverified_phone import init


def test_concurrent_phone_approvals_write_one_private_note(workspace,monkeypatch):
    trigger=init(workspace,'Мой номер: +994 50 123 45 67')
    op,=proposals(workspace,ROUTE,'m1',trigger)
    def connect():
        conn=psycopg.connect(workspace.dsn,row_factory=dict_row)
        conn.execute("SET statement_timeout='8s'")
        return conn
    monkeypatch.setattr(runtime,'_connect',connect)
    barrier=Barrier(2)
    source_lock=runtime.lock_source
    def enter(cur,tenant,route):
        barrier.wait(6)
        source_lock(cur,tenant,route)
    monkeypatch.setattr(runtime,'lock_source',enter)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts=[pool.submit(runtime.resolve,PROFILE,op['id'],{'decision':'approve'}) for _ in range(2)]
        first,second=[attempt.result(timeout=12) for attempt in attempts]
    assert first==second and first['state']=='applied'
    with connect() as conn:
        rows=conn.execute('SELECT id::text AS id,note FROM saas_dialog_internal_comments WHERE tenant_id=%s',(A,)).fetchall()
        assert rows==[{'id':first['result']['comment_id'],
                       'note':'Номер со слов клиента (не подтверждён): +994501234567'}]
        receipt=conn.execute('SELECT arguments,context FROM saas_ai_tool_operations WHERE id=%s',(op['id'],)).fetchone()
        assert receipt['arguments']=={'phone_mask':'+••••••••4567'}
        assert '+994501234567' not in str(receipt)
        assert not conn.execute("SELECT id FROM saas_crm_native_contacts WHERE phone<>''").fetchall()
