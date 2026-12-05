import asyncio
import json
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from test_tenant_support_inbox import A, B, CA, CB, PROFILE, database, db
import tenant_dialog_ai_journal as journal
from tenant_linear_policy import TenantLinearError

OWNER={**PROFILE,'role':'owner','active':True}
CONNECT=dict(provider='connect',channel_id=CA,conversation_id='client',lead_id=41)
TIKTOK=dict(provider='tiktok',channel_id=CA,conversation_id='fixture-thread',lead_id=0)


def test_connect_only_exact_current_owner_route_and_redacted_audit(db,monkeypatch):
    from tenant_ai_dialog_activity import record
    import tenant_platform_core
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    with db.cursor() as cur:
        record(cur,A,'connect',CA,'client','ai_agent_handoff',actor=11)
        record(cur,B,'connect',CA,'client','ai_agent_paused',actor=22)
        record(cur,A,'connect',CB,'client','ai_agent_paused',actor=11)
        record(cur,A,'connect',CA,'other','ai_agent_paused',actor=11)
        record(cur,A,'connect',CA,'client','ai_agent_paused',actor=11)
        cur.execute("""UPDATE saas_tenant_audit_events SET created_at='2001-01-01Z'
            WHERE action='ai_agent_paused'""")
    db.commit()
    result=journal.read(OWNER,CONNECT,'')
    assert result['coverage']=='recorded'
    assert [{k for k in e} for e in result['entries']]==[{'kind','at'}]
    assert [e['kind'] for e in result['entries']]==['ai_agent_handoff']
    for changes in [{'lead_id':99},{'conversation_id':'other'},{'channel_id':CB}]:
        with pytest.raises(TenantLinearError):
            journal.read(OWNER,{**CONNECT,**changes},'')
    db.execute("UPDATE saas_tenant_members SET role='admin' WHERE tenant_id=%s AND telegram_id=11",(A,))
    db.commit()
    with pytest.raises(TenantLinearError):
        journal.read(OWNER,CONNECT,'')


def test_only_generation_bound_kommo_queue_rows_can_be_read(db):
    from types import SimpleNamespace
    from tenant_ai_agents_schema import ensure_schema
    ensure_schema(db)
    # Exact SQL test with disposable ledger fixtures; no connector/provider call.
    with db.cursor() as cur:
        route={**CONNECT,'provider':'kommo','channel_id':'instagram','conversation_id':'other-chat'}
        cur.execute("""CREATE TEMP TABLE saas_ai_agent_jobs(tenant_id uuid,provider text,channel_id text,
            conversation_id text,lead_id bigint,event_fingerprint text,state text,error_code text,updated_at timestamptz)""")
        cur.execute("""CREATE TEMP TABLE saas_tenant_webhook_events(tenant_id uuid,provider text,
              fingerprint text,payload jsonb,received_at timestamptz)""")
        for i,(extra,tenant) in enumerate([
                ({},A), ({'journal_generation':'kommo:old'},A),
                ({'journal_generation':'kommo:new','journal_account':'other.kommo.com'},A),
                ({'journal_generation':'kommo:new'},B), ({'journal_generation':'kommo:new'},A)]):
            data=dict(journal_account='bound.kommo.com',channel='instagram',lead_id=41,chat_id='other-chat',message_text='private')
            data.update(extra)
            cur.execute("INSERT INTO saas_tenant_webhook_events VALUES (%s,'kommo',%s,%s::jsonb,now())",
                        (tenant,str(i),json.dumps(data)))
            cur.execute("INSERT INTO saas_ai_agent_jobs VALUES (%s,'kommo','instagram','other-chat',41,%s,'skipped',%s,now())",
                        (tenant,str(i),'secret internal reason'))
        result=journal._attempts(cur,A,route,SimpleNamespace(account_id='bound.kommo.com',connection_generation='kommo:new'))
        assert len(result)==1 and result[0]['reason']=='other'
        assert set(result[0])=={'kind','status','reason','time_kind','at'}
        cur.execute("DROP TABLE pg_temp.saas_ai_agent_jobs,pg_temp.saas_tenant_webhook_events")


def test_tiktok_and_widget_activity_require_fresh_source(monkeypatch,db):
    import tenant_platform_core
    import tenant_external_dialog_route
    import tenant_operator_widget_queue
    import tenant_beinsystems_operator_access
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    monkeypatch.setattr(tenant_external_dialog_route,'require_source',lambda profile,route:None)
    revision='a'*64
    remote={**TIKTOK,'source_revision':revision}
    assert journal.read(OWNER,TIKTOK,revision,remote)=={'coverage':'actions','entries':[]}
    with pytest.raises(TenantLinearError):
        journal.read(OWNER,TIKTOK,'b'*64,remote)
    with pytest.raises(TenantLinearError):
        journal.read(OWNER,TIKTOK,revision,{**remote,'conversation_id':'stale'})
    widget={**CONNECT,'provider':'operator_widget'}
    monkeypatch.setattr(tenant_operator_widget_queue,'authorized',
                        lambda *a:({'revision':revision},11,type('P',(),{'profile':OWNER})()))
    monkeypatch.setattr(tenant_beinsystems_operator_access,'widget_allowed',lambda *a:True)
    with pytest.raises(TenantLinearError):
        journal.read(OWNER,widget,'b'*64)


def test_http_gates_origin_membership_identity_and_tiktok_revalidation(monkeypatch):
    import tenant_external_dialog_route
    profile=dict(OWNER); calls=[]
    async def verify(member,route,timeout):
        calls.append('proof')
        profile.update(role='employee')
        return {**route,'source_revision':'a'*64}
    monkeypatch.setattr(tenant_external_dialog_route,'verify',verify)
    monkeypatch.setattr(journal,'read',lambda *_:pytest.fail('must not read the ledger'))
    origin='https://fixture.test'
    app=web.Application()
    app.router.add_post('/journal',journal.handler(lambda request:dict(profile),origin,None))
    async def run():
        data=dict(route=TIKTOK,source_revision='a'*64,expected_tenant_id=A,expected_user_id=11)
        async with TestClient(TestServer(app)) as client:
            assert (await client.post('/journal',json=data)).status==403
            headers={'Origin':origin}
            assert (await client.post('/journal',json={**data,'expected_tenant_id':B},headers=headers)).status==409
            assert not calls
            assert (await client.post('/journal',json=data,headers=headers)).status==404
            assert calls==['proof']
            assert (await client.post('/journal',json=data,headers=headers)).status==404
            assert calls==['proof']
    asyncio.run(run())
