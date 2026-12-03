"""Simultaneous read-renewal requests against disposable PostgreSQL connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import psycopg
from psycopg.rows import dict_row

import tenant_ai_crm_tool_runtime as runtime
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import db
from test_internal_ai_tools import A,AGENT,PROFILE,ROUTE,workspace
from test_ai_crm_tools_sources import proposals
from test_ai_tool_approved_documents import setup_approval


def test_simultaneous_renewal_requests_reserve_one_pending_approval(workspace):
    trigger=setup_approval(workspace)
    original,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,original['id'],{'decision':'approve'})
    workspace.execute("UPDATE saas_crm_native_tasks SET text='Changed after approval' WHERE tenant_id=%s",(A,))
    workspace.commit()
    barrier=Barrier(2)
    def reserve():
        with psycopg.connect(workspace.dsn,row_factory=dict_row) as conn, conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='8s'")
            metadata={}
            barrier.wait(6)
            assert runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,
                     metadata=metadata,strict_stale=True) is None
            return metadata['renewal']['id']
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts=[pool.submit(reserve) for _ in range(2)]
        first,second=[attempt.result(timeout=12) for attempt in attempts]
    assert first==second and first!=original['id']
    rows=workspace.execute("SELECT id::text AS id FROM saas_ai_tool_operations WHERE tool_id='crm.documents' AND state='pending'")
    assert rows==[{'id':first}]


def test_two_different_drafts_cannot_share_one_confirmation(workspace):
    from uuid import uuid4
    trigger=setup_approval(workspace)
    original,=proposals(workspace,ROUTE,'m1',trigger)
    runtime.resolve(PROFILE,original['id'],{'decision':'approve'})
    barrier=Barrier(2)
    requests=[str(uuid4()),str(uuid4())]
    def claim(request):
        with psycopg.connect(workspace.dsn,row_factory=dict_row) as conn, conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='8s'")
            meta={}
            documents=runtime.automatic_documents(cur,A,11,AGENT,ROUTE,'m1',None,metadata=meta)
            assert documents and meta['approved_operation']==original['id']
            barrier.wait(6)
            renewal=runtime.claim_document_approval(cur,A,11,AGENT,ROUTE,None,documents,original['id'],request)
            return request,renewal
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts=[pool.submit(claim,request) for request in requests]
        results=[attempt.result(timeout=12) for attempt in attempts]
    assert sum(renewal is None for _,renewal in results)==1
    pending=[renewal for _,renewal in results if renewal]
    assert len(pending)==1 and pending[0]['tool_id']=='crm.documents'
    state=workspace.execute('SELECT context FROM saas_ai_tool_operations WHERE id=%s',(original['id'],))[0]
    assert state['context']['consumed_by_request'] in requests
