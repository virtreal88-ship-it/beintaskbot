"""Real route and SQL simulation, with disposable data and no provider calls."""

import asyncio
import logging
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_ai_follow_up_store as store
from tenant_ai_agents_api import handler
from test_tenant_support_inbox import A, B, AGENT, PROFILE, database, db, seed_job

ORIGIN = 'https://crm.test'
ROUTE = '/agents/{agent_id}/follow-ups'


def uid():
    return str(uuid4())


@pytest.fixture
def sandbox(db, monkeypatch):
    with db.cursor() as cur:
        store.provision_schema(cur)
        store.provision_schema(cur)
    db.commit()
    seed_job(db)
    db.commit()
    monkeypatch.setattr(store,'_connect',lambda:db)
    return db


def sample(*, enabled=False):
    return {'name':'Check in after support','condition':'The client has not replied','enabled':enabled,
            'steps':[{'kind':'fixed_message','delay':15,'unit':'minutes','content':'Can we help further?'},
                     {'kind':'task.create','delay':1,'unit':'hours','content':'Review the waiting request.'}]}


async def request_flow(profile, callback):
    app=web.Application()
    app.router.add_route('GET',ROUTE,handler(lambda _: profile,ORIGIN,logging.getLogger(__name__),'follow_ups'))
    app.router.add_route('POST',ROUTE,handler(lambda _: profile,ORIGIN,logging.getLogger(__name__),'follow_ups'))
    async with TestClient(TestServer(app)) as client:
        async def call(data=None, *, code=200, origin=ORIGIN, actor=None):
            path=f'/agents/{AGENT}/follow-ups'
            if data is None:
                response=await client.get(path)
            else:
                payload={**data,'expected_tenant_id':profile['tenant_id'],'expected_user_id':actor or profile['telegram_id']}
                response=await client.post(path,headers={'Origin':origin},json=payload)
            value=await response.json()
            assert response.status==code,value
            return value.get('result') if code==200 else value['error']
        return await callback(call)


def test_http_save_start_advance_and_cancel_without_deal_or_integration(sandbox):
    before=sandbox.execute('SELECT count(*) AS n FROM saas_crm_messages')[0]
    counts=lambda: [sandbox.execute(f'SELECT count(*) AS n FROM {table}')[0]['n']
                    for table in ('saas_ai_agent_jobs','saas_ai_agent_drafts','saas_support_tickets')]
    production=counts()
    async def flow(call):
        key, simulation = uid(),uid()
        save={'action':'save','id':key,'expected_version':0,'config':sample()}
        assert await call(save,origin='https://other.test',code=403)
        assert await call(save,actor=555,code=409)
        assert (await call(save))['scenarios'][0]['config']['enabled'] is False
        assert len((await call(save))['scenarios'])==1
        start={'action':'start','id':simulation,'scenario_id':key,'expected_version':1,
               'source':'beintaskbot','has_deal':False,'matches':True}
        await call(start)
        assert len((await call(start))['simulations'])==1
        advance={'action':'advance','id':simulation,'request_id':uid(),'expected_version':1,
                 'event':'deal_changed','minutes':15}
        output=await call(advance)
        assert output['simulations'][0]['messages_sent']==1
        assert output['history'][0]['detail']['kind']=='fixed_message'
        assert output['history'][0]['detail']['state']=='simulated'
        assert (await call(advance))==output
        assert await call({**advance,'request_id':uid()},code=409)=='follow_up_changed'
        cancelled=await call({'action':'cancel','id':simulation,'request_id':uid(),'expected_version':2})
        assert cancelled['simulations'][0]['state']=='cancelled'
        assert cancelled['history'][0]['detail']['reason']=='manual_cancel'
        assert await call({**advance,'request_id':uid(),'expected_version':3},code=409)
    asyncio.run(request_flow(PROFILE,flow))
    assert sandbox.execute('SELECT count(*) AS n FROM saas_crm_messages')[0]==before
    assert counts()==production


@pytest.mark.parametrize('source',['whatsapp','tiktok','widget','kommo'])
def test_every_source_uses_same_simulation_and_inbound_stops_it(sandbox,source):
    async def flow(call):
        key, simulation = uid(),uid()
        await call({'action':'save','id':key,'expected_version':0,'config':sample(enabled=True)})
        await call({'action':'start','id':simulation,'scenario_id':key,'expected_version':1,
                    'source':source,'has_deal':False,'matches':True})
        result=await call({'action':'advance','id':simulation,'request_id':uid(),'expected_version':1,
                           'event':'customer_replied','minutes':120})
        assert result['simulations'][0]['state']=='stopped'
        assert result['history'][0]['detail']['reason']=='customer_replied'
        assert result['simulations'][0]['messages_sent']==0
    asyncio.run(request_flow(PROFILE,flow))


def test_follow_up_agent_is_authorized_in_the_current_tenant(sandbox):
    async def flow(call):
        assert await call(code=404)=='follow_up_unavailable'
    asyncio.run(request_flow({'tenant_id':B,'telegram_id':22},flow))

def test_simulated_working_hours_and_task_after_message_limit(sandbox):
    from datetime import datetime, timezone
    from unittest.mock import patch

    class Monday(datetime):
        @classmethod
        def now(cls, zone=None):
            return cls(2026,12,7,4,tzinfo=timezone.utc)

    sandbox.execute("UPDATE saas_ai_agents SET schedule=%s::jsonb WHERE tenant_id=%s AND id=%s",
                    ('{"timezone":"Asia/Baku","days":[0],"start":"10:00","end":"17:00"}',A,AGENT))
    sandbox.commit()
    async def flow(call):
        key, simulation = uid(),uid()
        await call({'action':'save','id':key,'expected_version':0,'config':{**sample(),'message_limit':0,
                    'steps':list(reversed(sample()['steps']))}})
        with patch.object(store,'datetime',Monday):
            await call({'action':'start','id':simulation,'scenario_id':key,'expected_version':1,
                        'source':'widget','has_deal':False,'matches':True})
        command={'action':'advance','id':simulation,'request_id':uid(),'expected_version':1,
                 'event':'none','minutes':60}
        waiting=await call(command)
        assert waiting['history'][0]['detail']['state']=='wait'
        assert waiting['history'][0]['detail']['due_at']=='2026-12-07T06:00:00+00:00'
        task=await call({**command,'request_id':uid(),'expected_version':2})
        assert task['history'][0]['detail']['kind']=='task.create'
        assert task['history'][0]['detail']['state']=='simulated'
        final=await call({**command,'request_id':uid(),'expected_version':3})
        assert final['history'][0]['detail']['reason']=='message_limit'
        assert final['simulations'][0]['state']=='complete'
        assert final['simulations'][0]['messages_sent']==0
    asyncio.run(request_flow(PROFILE,flow))


# The browser test starts this script as a private loopback server. Only the
# production Follow-ups handler is mounted; the application assets are served
# by the browser fixture, and the database is discarded on process exit.
async def browser_server():
    import sys
    from tenant_ai_agents_schema import ensure_schema
    from test_tenant_support_inbox import Database

    db=Database()
    try:
        ensure_schema(db)
        with db.cursor() as cur:
            store.provision_schema(cur)
        db.execute("INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id) VALUES(%s,%s,'Demo','active',11)",(A,A))
        db.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,11,'owner','Demo')",(A,))
        for index in range(4):
            from uuid import UUID
            db.execute("INSERT INTO saas_ai_agents(tenant_id,id,name,created_by,enabled) VALUES(%s,%s,'Support',11,TRUE)",
                       (A,str(UUID(int=301+index))))
        db.commit()
        store._connect=lambda:db
        app=web.Application()
        endpoint=handler(lambda _:PROFILE,ORIGIN,logging.getLogger(__name__),'follow_ups')
        app.router.add_route('GET',ROUTE,endpoint)
        app.router.add_route('POST',ROUTE,endpoint)
        runner=web.AppRunner(app)
        await runner.setup()
        try:
            site=web.TCPSite(runner,'127.0.0.1',0)
            await site.start()
            print(f'FOLLOW_UP_URL=http://127.0.0.1:{runner.addresses[0][1]}',flush=True)
            await asyncio.to_thread(sys.stdin.readline)
        finally:
            await runner.cleanup()
    finally:
        db.process.stdin.close()
        db.process.wait(timeout=10)


if __name__=='__main__':
    asyncio.run(browser_server())

def test_agent_rule_is_scoped_and_instagram_expiry_is_visible(sandbox, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from tenant_ai_follow_up_live import provision
    from tenant_ai_repeat_contact_live import instagram_window_closed
    from test_tenant_support_inbox import CA

    with sandbox.cursor() as cur:
        provision(cur)
    sandbox.commit()
    key=uid()
    config=dict(name='One reminder',condition='Customer did not reply',enabled=True,
        automatic_on_silence=True,steps=[dict(kind='fixed_message',delay=24,unit='hours',content='Salam.')])

    async def flow(call):
        request=dict(action='save',id=key,expected_version=0,config=config)
        assert await call(request,code=409)=='automatic_follow_up_unavailable'
        monkeypatch.setenv('AI_REPEAT_CONTACT_LIVE_ENABLED','1')
        monkeypatch.setenv('AI_REPEAT_CONTACT_TENANT',A)
        saved=await call(request)
        assert saved['scenarios'][0]['config']['automatic_on_silence'] is True
        assert await call({**request,'id':uid()},code=409)=='automatic_follow_up_already_enabled'
        now=datetime.now(timezone.utc)
        incoming=now-timedelta(minutes=5)
        with sandbox.cursor() as cur:
            args=((A,CA,uid()),dict(ts_us=int(incoming.timestamp()*1_000_000),
                         thread='synthetic-instagram',source_revision=uid()),dict(id=AGENT),uid(),now)
            assert instagram_window_closed(cur,*args)
            assert instagram_window_closed(cur,*args) is None
        sandbox.commit()
        status=(await call())['repeat_contact']['results']
        assert [(row['source'],row['state'],row['reason']) for row in status]==[
            ('instagram','stopped','source_window_closed')]
    asyncio.run(request_flow(PROFILE,flow))

def test_builder_uses_same_store_and_provider_window_without_side_effects(sandbox, monkeypatch):
    async def flow(call):
        key,sim=uid(),uid()
        message=dict(kind='fixed_message',content='Synthetic')
        config=dict(schema_version=2,enabled=False,name='Synthetic grouped',message_limit=1,work_hours=None,
            steps=[dict(delay=24,unit='hours',condition='unanswered',
                        actions=[message,dict(kind='dialog.close')])])
        save=dict(action='save',id=key,expected_version=0,config=config)
        await call(save)
        monkeypatch.setenv('AI_REPEAT_CONTACT_LIVE_ENABLED','1')
        monkeypatch.setenv('AI_REPEAT_CONTACT_TENANT',A)
        saved=await call({**save,'expected_version':1,'config':{**config,'enabled':True}})
        assert saved['scenarios'][0]['config']['steps'][0]['actions']==config['steps'][0]['actions']
        await call(dict(action='start',id=sim,scenario_id=key,expected_version=2,
                        source='instagram',has_deal=True,matches=True))
        result=await call(dict(action='advance',id=sim,request_id=uid(),expected_version=1,
                               minutes=1440,event='none'))
        assert result['simulations'][0]['messages_sent']==0
        assert result['history'][0]['detail']['actions']==[
          dict(kind='fixed_message',state='skipped',reason='source_window_closed'),
          dict(kind='dialog.close',state='skipped',reason='source_window_closed')]
    asyncio.run(request_flow(PROFILE,flow))
