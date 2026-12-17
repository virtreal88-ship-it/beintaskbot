"""Ordinary native CRM bell with existing PWA visibility and explicit read."""
import asyncio
import secrets
import time
from urllib.parse import urlencode
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from psycopg.types.json import Jsonb

from test_tenant_mobile_a01_login import OTHER, OWNER, worker
from tenant_mobile_a01_login import PREFIX, configured
from tenant_mobile_a01_sources import _open


def test_native_crm_bell_exact_actor_paging_tap_and_explicit_read(worker,monkeypatch):
    app,connect,tenant,foreign=worker
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.delenv('BEINONE_A01_CRM_BELL_ENABLED',raising=False)
    from tenant_ai_agents_schema import ensure_schema as ai_schema
    monkeypatch.setattr("tenant_ai_agents_schema._ready",False)
    from tenant_crm_notice_schema import ensure_schema as crm_schema
    from tenant_instagram_notices import provision,_ingest
    from tenant_instagram_work import provision_schema
    import tenant_instagram_api as instagram_api

    scope=configured()
    wa,ig=(str(uuid4()) for _ in range(2))
    first,second,other_id=(str(uuid4()) for _ in range(3))
    address='15550000128@s.whatsapp.net'
    peer,thread,generation='1234','fixture-instagram-thread','b'*32
    tokens={name:secrets.token_urlsafe(32) for name in ('owner','staff','foreign')}
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',tenant)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',ig)
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    with connect() as conn:
        ai_schema(conn)
        crm_schema(conn)
        with conn.cursor() as cur:
            provision_schema(cur)
            provision(cur)
        conn.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status)
                        VALUES(%s,'connect','connected')""",(tenant,))
        conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
                        VALUES(%s,%s,'Bell fixture source','connected')""",(tenant,wa))
        conn.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,lead_id,display_name)
                        VALUES(%s,%s,%s,5,'Fixture WA')""",(tenant,wa,address))
        for label,company,actor in (('owner',tenant,OWNER),('staff',tenant,OTHER),('foreign',foreign,OWNER)):
            browser=str(uuid4())
            conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
                            VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,company,actor))
            conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
                            VALUES(%s,%s,now()+interval '30 minutes')""",(scope.digest('session',tokens[label]),browser))
        url='/app?'+urlencode({'view':'dialogs','open_dialog':1,'provider':'connect','lead_id':5,'channel_id':wa,'conversation_id':address})
        for key, company, actor, title in ((first,tenant,OWNER,'Own notification 1'),(second,tenant,OWNER,'Own notification 2'),(other_id,foreign,OWNER,'Other company')):
            conn.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,target_url)
                VALUES(%s,%s,%s,%s,%s,%s)""",
                (key,company,actor,'native-fixture:'+key,title,url if company==tenant else '/app'))
        conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                        VALUES(%s,'members',%s)""",(tenant,Jsonb({str(OWNER):{'notifications':{'incoming_message':{'internal':True}}}})))
        since=time.time_ns()//1000
        with conn.cursor() as cur:
            _ingest(cur,tenant,ig,('',0,0),{'generation':generation,'after':10,'since':since,'events':[]})
            _ingest(cur,tenant,ig,(generation,10,since),{'generation':generation,'after':11,'since':since,
                    'events':[{'mid':'fixture-mid','thread':thread,'peer':peer,'ts':since+1,'seen':since+2}]})
        row=conn.execute("SELECT id FROM saas_tenant_notifications WHERE tenant_id=%s AND event_key LIKE 'instagram_incoming:%%'",
                         (tenant,)).fetchone()
        ig_notice=str(row['id'])
    route_state={'peer':peer}
    path=PREFIX+'/notifications'
    async def exercise():
        gateway=web.Application()
        async def get(request):
            assert dict(request.query)=={'read_scope':thread}
            return web.json_response({'thread':thread,'peer':route_state['peer'],'generation':generation})
        gateway.router.add_get('/fixture',get)
        async with TestServer(gateway) as remote:
            monkeypatch.setattr(instagram_api,'target',lambda p,_:(str(remote.make_url('/fixture')),{}))
            async with TestClient(TestServer(app)) as client:
                async def request(method,url,actor,status=200,**opts):
                    headers={'Authorization':'Bearer '+tokens[actor]} if actor else {'Cookie':'crm=fixture'}
                    result=await client.request(method,url,headers=headers,**opts)
                    assert result.status==status, await result.text()
                    return await result.json() if status==200 else None
                await request('GET',path,'owner',404)
                monkeypatch.setenv('BEINONE_A01_CRM_BELL_ENABLED','true')
                await request('GET',path,None,401)
                await request('GET',path+'?limit=1&limit=2','owner',400)
                await request('GET',path+'/'+other_id+'/dialog','owner',404)
                await request('GET',path+'/'+first+'/dialog','staff',404)
                await request('POST',path+'/'+first+'/read','foreign',404)
                await request('POST',path+'/'+first+'/read','owner',400,json={'other':True})
                data=await request('GET',path+'?status=all&limit=1','owner')
                assert data['unread_count']==3 and len(data['notifications'])==1
                assert data['next_before'] and 'target_url' not in data['notifications'][0]
                more=await request('GET',path+'?status=all&limit=2&before='+data['next_before'],'owner')
                assert len(more['notifications'])==2
                assert (await request('GET',path+'/'+first+'/dialog','owner'))=={'source':'whatsapp','id':'5'}
                target=await request('GET',path+'/'+ig_notice+'/dialog','owner')
                assert target['source']=='instagram' and len(target['row_key'])==64
                assert _open(scope,tokens['owner'],'instagram','dialog',target['id'])[:2]==[ig,thread]
                route_state['peer']='different'
                await request('GET',path+'/'+ig_notice+'/dialog','owner',404)
                before=await request('GET',path+'?status=unread','owner')
                assert before['unread_count']==3
                marked=await request('POST',path+'/'+first+'/read','owner')
                assert marked['id']==first and marked['unread_count']==2
                assert (await request('POST',path+'/'+first+'/read','owner'))['unread_count']==2
                after=await request('GET',path+'?status=unread','owner')
                assert {row['id'] for row in after['notifications']}=={second,ig_notice}
    asyncio.run(exercise())


def test_native_tiktok_bell_only_live_current_receipt_for_owner(worker,monkeypatch):
    from types import SimpleNamespace
    from tenant_ai_agents_schema import ensure_schema
    from tenant_new_company_activity_store import TENANT_ENV
    from tenant_new_company_bell import add_tiktok_incoming, migrate as bell_schema
    from tenant_zernio_inbox import migrate as inbox_migrate, prepare_binding, set_active, receive, Delivery, claim
    from tenant_zernio_projection import migrate as projection_migrate, project_lease
    from tenant_zernio_webhook import Receiver
    from test_tenant_zernio_projection import event, ACCOUNT
    import json

    app,connect,tenant,foreign=worker
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_CRM_BELL_ENABLED','true')
    monkeypatch.setenv(TENANT_ENV,tenant)
    monkeypatch.setenv('ZERNIO_TIKTOK_FRESH_READ_ENABLED','1')
    scope=configured()
    source=str(uuid4())
    tokens={name:secrets.token_urlsafe(32) for name in ('owner','staff','foreign')}
    with connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            inbox_migrate(cur)
            projection_migrate(cur)
            bell_schema(cur)
            epoch=prepare_binding(cur,tenant,source,ACCOUNT)
            set_active(cur,tenant,source,epoch,active=True)
            cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
            receiver=Receiver('a'*64,b'b'*64,tenant,source,epoch,ACCOUNT)
            for candidate,value in {'WEBHOOK_ENABLED':'1','WEBHOOK_RECEIVER_ID':receiver.receiver_id,'WEBHOOK_SECRET':'b'*64,
                  'TENANT_ID':tenant,'SOURCE_ID':source,'INCARNATION':epoch,'ACCOUNT_ID':ACCOUNT}.items():
                monkeypatch.setenv('ZERNIO_TIKTOK_'+candidate,value)
            body=event(seq=1,external='external-fixture',native='native-1',thread='native-fixture-thread')
            verify=lambda *_:Delivery(body['id'],ACCOUNT,'tiktok','message.received')
            assert receive(cur,tenant,source,epoch,json.dumps(body).encode(),'synthetic-signature',verify=verify)=='accepted'
            [job]=claim(cur,tenant,source,epoch)
            result=project_lease(cur,tenant,source,epoch,job['event_id'],job['lease_token'])
            assert result.live_observation
            metadata=SimpleNamespace(event_id=job['event_id'],kind='message.received',
                item=SimpleNamespace(direction='incoming',conversation_id='native-fixture-thread',platform_message_id='native-1'))
            add_tiktok_incoming(cur,receiver,metadata,result)
            notice=str(cur.execute("SELECT id FROM saas_tiktok_incoming_bell_receipts").fetchone()['id'])
            for label,company,actor in (('owner',tenant,OWNER),('staff',tenant,OTHER),('foreign',foreign,OWNER)):
                browser=str(uuid4())
                cur.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
                                VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,company,actor))
                cur.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,challenge,expires_at)
                                VALUES(%s,%s,NULL,now()+interval '30 minutes')""",
                            (scope.digest('session',tokens[label]),browser))

    async def run():
        async with TestClient(TestServer(app)) as client:
            path=PREFIX+'/notifications/'+notice+'/dialog'
            async def get(role):
                return await client.get(path,headers={'Authorization':'Bearer '+tokens[role]})
            denied=await get('staff')
            assert denied.status==404,await denied.text()
            denied=await get('foreign')
            assert denied.status==404,await denied.text()
            accepted=await get('owner')
            assert accepted.status==200,await accepted.text()
            route=await accepted.json()
            assert route['source']=='tiktok'
            assert _open(scope,tokens['owner'],'tiktok','dialog',route['id'])[:3]==[source,epoch,'native-fixture-thread']
            with connect() as conn:
                conn.execute("UPDATE saas_zernio_tiktok_bindings SET state='disabled' WHERE tenant_id=%s",(tenant,))
            denied=await get('owner')
            assert denied.status==404,await denied.text()
    asyncio.run(run())
