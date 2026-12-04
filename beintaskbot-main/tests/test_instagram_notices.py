"""Persisted arrival -> personal bell/push -> current recipient, without contacting any provider."""
import asyncio
import json
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from test_instagram_work import A,STAFF,OTHER,VIEWER,SOURCE,GENERATION,THREAD,PEER,workspace,db,database,change
from test_tenant_support_inbox import B
from tenant_linear_policy import TenantLinearError
import tenant_crm_notice_outbox as outbox
import tenant_crm_notice_schema as schema
import tenant_instagram_notices as notices
import tenant_notification_center as center
from tenant_push_payload import payload_for


@pytest.fixture
def arrivals(workspace,db,monkeypatch):
    for module in (notices,center,outbox):monkeypatch.setattr(module,'_connect',lambda:db)
    schema.ensure_schema(db)
    for actor in (37,38):
        db.execute("""INSERT INTO saas_push_devices(endpoint_hash,owner_telegram_id,subscription) VALUES(%s,%s,'fixture')
            ON CONFLICT(endpoint_hash) DO UPDATE SET owner_telegram_id=excluded.owner_telegram_id""",
                   ('device-'+str(actor),actor))
        db.execute("INSERT INTO saas_member_push_devices(tenant_id,telegram_id,endpoint_hash) VALUES(%s,%s,%s)",
                   (A,actor,'device-'+str(actor)))
    prefs={str(actor):{'notifications':{'incoming_message':{'internal':True,'push':True}}} for actor in (37,38)}
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
        VALUES(%s,'members',%s::jsonb,11) ON CONFLICT(tenant_id,policy_key) DO UPDATE SET value=excluded.value""",
        (A,json.dumps(prefs)))
    start=time.time_ns()//1000
    with db.cursor() as cur:
        notices.provision(cur)
        notices._ingest(cur,A,SOURCE,('',0,0),{'generation':GENERATION,'after':20,'since':start,'events':[]})
        event={'mid':'m1','thread':THREAD,'peer':PEER,'ts':start+1,'seen':start+2}
        page={'generation':GENERATION,'after':21,'since':start,'events':[event]}
        for _ in range(2):notices._ingest(cur,A,SOURCE,(GENERATION,20,start),page)
        notices._ingest(cur,A,SOURCE,(GENERATION,21,start),{**page,'after':22})
    db.commit()
    return workspace


def test_personal_bell_and_push_recheck_ownership_and_never_reveal_message_text(arrivals,db):
    assert len(db.execute("SELECT id FROM saas_crm_notice_events WHERE kind='instagram' AND tenant_id=%s",(A,)))==1
    notice=center.listing(STAFF)
    assert notice['unread_count']==center.listing(OTHER)['unread_count']==1
    assert center.listing(VIEWER)['unread_count']==0
    row=notice['notifications'][0]
    event=row['event_key'].split(':')[1]
    assert row['title']=='Instagram' and row['target_url']=='/app?view=dialogs&instagram_notice='+event
    assert notices.resolve(STAFF,event)['conversation_id']==THREAD
    with pytest.raises(TenantLinearError):notices.resolve(VIEWER,event)
    with pytest.raises(TenantLinearError):notices.resolve({'tenant_id':B,'telegram_id':22},event)
    first=outbox.claim('push');second=outbox.claim('push')
    assert first['send'] and second['send'] and not outbox.claim('push')
    items={item['recipient_id']:item for item in (first,second)}
    rendered=payload_for('incoming_message',items[37]['target_url'],items[37]['notification_context'],event)
    assert rendered['url']==row['target_url'] and rendered['notification_id']==event
    assert THREAD not in json.dumps(rendered) and PEER not in json.dumps(rendered)
    assert payload_for('incoming_message',row['target_url']+'&peer=456')['url']!=row['target_url']+'&peer=456'
    change(STAFF,arrivals,'accept',0)
    sent=[]
    outbox.dispatch_guarded(items[37],lambda:sent.append(37))
    outbox.dispatch_guarded(items[38],lambda:sent.append(38))
    assert sent==[37]
    assert center.listing(OTHER)['unread_count']==0 and center.listing(STAFF)['unread_count']==1
    with pytest.raises(TenantLinearError):notices.resolve(OTHER,event)
    db.execute("UPDATE saas_tenant_workflow_policies SET value='{}' WHERE tenant_id=%s AND policy_key=%s",
               (A,'instagram_dialog_source_'+SOURCE))
    db.commit()
    assert center.listing(STAFF)['unread_count']==0
    with pytest.raises(TenantLinearError):center.mark_read(STAFF,row['id'])
    with pytest.raises(TenantLinearError):notices.resolve(STAFF,event)


def test_push_binding_reassigned_after_claim_and_notice_http_rechecks_meta_peer(arrivals,db,monkeypatch):
    import tenant_instagram_api as api
    import tenant_instagram_inbox as inbox
    from tenant_crm_notice_store import profiles
    with db.cursor() as cur:profile=next(p for p in profiles(cur,A) if p['telegram_id']==37)
    items={item['recipient_id']:item for item in (outbox.claim('push'),outbox.claim('push'))}
    db.execute("UPDATE saas_push_devices SET owner_telegram_id=38 WHERE endpoint_hash='device-37'")
    db.commit()
    assert outbox.dispatch_guarded(items[37],lambda:pytest.fail('should not deliver')) is None
    event=str(items[37]['event_id'])
    async def run():
        proof={'provider':'instagram','thread':THREAD,'generation':GENERATION,'peer':PEER}
        async def gateway(request):
            assert dict(request.query)=={'known':THREAD,'proof':'1'}
            return web.json_response(proof)
        private=web.Application();private.router.add_get('/proof',gateway)
        async with TestServer(private) as server:
            monkeypatch.setattr(inbox,'target',lambda *_:(str(server.make_url('/proof')),{}))
            app=web.Application();app.router.add_route('*','/inbox',api.inbox_handler(lambda request:profile,'https://crm.test'))
            async with TestClient(TestServer(app)) as client:
                base='/inbox?expected_tenant_id='+A+'&expected_user_id=37'
                response=await client.get(base+'&notice='+event)
                assert response.status==200 and (await response.json())['route']['conversation_id']==THREAD
                monkeypatch.setattr(api,'target',lambda *_:(str(server.make_url('/proof')),{}))
                assert await notices.verify_delivery_route(items[38])
                proof['peer']='111'
                assert not await notices.verify_delivery_route(items[38])
                assert (await client.get(base+'&notice='+event)).status==404
                assert (await client.get(base+'&notice_generation=x&notice_after=0&notice_since=0')).status==400
    asyncio.run(run())


def test_periodic_projection_catches_up_without_a_browser_and_retries_before_provider_io(arrivals,db,monkeypatch):
    import tenant_instagram_api as api
    initial=notices._cursor(A,SOURCE)
    observed=[]
    async def run():
        outage=True
        async def gateway(request):
            if 'known' in request.query:
                if outage:raise web.HTTPServiceUnavailable()
                return web.json_response({'provider':'instagram','thread':THREAD,'peer':PEER,'generation':GENERATION})
            assert request.headers['X-Operator-Id']=='0'
            generation,after,since=(request.query[k] for k in ('notice_generation','notice_after','notice_since'))
            assert generation==GENERATION and int(since)==initial[2]
            observed.append(int(after))
            events=[{'mid':'later','thread':THREAD,'peer':PEER,'ts':int(since)+5,'seen':int(since)+6}] if int(after)==22 else []
            return web.json_response({'generation':generation,'after':23,'since':int(since),'events':events})
        app=web.Application();app.router.add_get('/dialogs',gateway)
        async with TestServer(app) as server:
            monkeypatch.setattr(api,'target',lambda p,_:(str(server.make_url('/dialogs')),{'X-Operator-Id':str(p['telegram_id'])}))
            await notices.deliver()
            await notices.deliver()
            assert observed==[22,23] and center.listing(STAFF)['unread_count']==2
            item=outbox.claim('push')
            assert not await notices.verify_delivery_route(item)
            state=db.execute("""SELECT status,updated_at>now() AS delayed FROM saas_crm_notice_deliveries
                WHERE event_id=%s AND recipient_id=%s""",(item['event_id'],item['recipient_id']))[0]
            assert state=={'status':'pending','delayed':True}
            next_item=outbox.claim('push')
            assert outbox.key(next_item)!=outbox.key(item)
            outage=False
            assert await notices.verify_delivery_route(next_item)
    asyncio.run(run())
