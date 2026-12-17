"""Real A01 login, exact PWA stores, disposable PostgreSQL and loopback HTTP."""
import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
from html import unescape
import re
from urllib.parse import parse_qs,urlsplit
from uuid import uuid4

from aiohttp import DummyCookieJar
from aiohttp.test_utils import TestClient, TestServer

import tenant_dialog_presence as presence
import tenant_personal_dialog_reminders as personal
import tenant_shared_dialog_reminders as shared
from test_tenant_mobile_a01_login import (
    COOKIE_NAME,EMAIL,OTHER_EMAIL,OWNER,OTHER,PASSWORD,ORIGIN,PREFIX,worker,
)


def test_normal_a01_reminders_remain_current_exact_and_personal(worker,monkeypatch):
    from tenant_ai_agents_schema import ensure_schema as ensure_agents
    from tenant_chat_ai_schema import ensure_schema as ensure_chat_ai
    monkeypatch.setattr('tenant_ai_agents_schema._ready',False)
    monkeypatch.setattr('tenant_chat_ai_schema._ready',False)
    app,connect,tenant,foreign=worker
    channel,foreign_channel=(str(uuid4()) for _ in range(2))
    address='15550000119@s.whatsapp.net'
    episode=uuid4()
    with connect() as conn, conn.cursor() as cur:
        ensure_chat_ai(conn)
        ensure_agents(conn)
        personal.migrate(cur)
        shared.provision_schema(cur)
        presence.provision_status_schema(cur)
        cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status)
            VALUES (%s,'connect','connected')""",(tenant,))
        for company,source in ((tenant,channel),(foreign,foreign_channel)):
            cur.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
                VALUES(%s,%s,'Fixture source','connected')""",(company,source))
        for company,source,lead in ((tenant,channel,42),(foreign,foreign_channel,43)):
            cur.execute("""INSERT INTO saas_connect_conversations
                (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
                VALUES(%s,%s,%s,%s,'Fixture chat')""",(company,source,address,lead))
        cur.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
            VALUES(%s,'active',now(),true,1)""",(tenant,))
        cur.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id)
            VALUES(%s,%s,%s,%s,42,%s,%s)""",(tenant,episode,channel,address,OTHER,OTHER))
        cur.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
            VALUES(%s,%s,%s,%s,'accepted',%s,1)""",(tenant,channel,address,episode,OTHER))
    for name,value in {
        'BEINONE_A01_LOGIN_ENABLED':'true',
        'BEINONE_A01_DIALOG_REMINDERS_ENABLED':'true',
        personal.LEGACY_ENABLE:'1',shared.ENABLE:'1',
        presence.STATUS_ENABLED_ENV:'true',presence.ROUTING_SOURCES_ENV:channel,
        presence.ROUTING_ENV:'true','BEINSYSTEMS_OPERATOR_TENANT_ID':tenant,
    }.items():
        monkeypatch.setenv(name,value)
    base=PREFIX+'/reminders/'
    due=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()
    personal_id,independent_id,shared_id=(str(uuid4()) for _ in range(3))

    async def exercise():
        async with TestClient(TestServer(app,host='127.0.0.1'),cookie_jar=DummyCookieJar()) as client:
            async def login(email,key):
                verifier=key*64
                challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
                login=await client.post('/api/platform/auth/email/login',
                    json={'email':email,'password':PASSWORD,'tenant_id':tenant})
                consent=await client.post(PREFIX+'/authorize',data={'challenge':challenge,'state':key*48},headers={
                    'Origin':ORIGIN,'Cookie':COOKIE_NAME+'='+login.cookies[COOKIE_NAME].value})
                assert consent.status==200,await consent.text()
                callback=urlsplit(unescape(re.search(r'href="([^"]+)"',await consent.text()).group(1)))
                exchange=await client.post(PREFIX+'/exchange',
                    json={'code':parse_qs(callback.query)['code'][0],'verifier':verifier})
                return {'Authorization':'Bearer '+(await exchange.json())['token']}
            auth,owner=await login(OTHER_EMAIL,'Q'),await login(EMAIL,'P')
            async def call(method,path,headers=auth,status=200,**kwargs):
                response=await client.request(method,base+path,headers=headers,**kwargs)
                assert response.status==status,await response.text()
                assert response.headers.get('Cache-Control')=='no-store'
                return await response.json()
            assert await call('GET','capabilities?dialog_id=42')=={
                'personal':True,'shared':True,'shared_create':True}
            assert await call('GET','capabilities',headers=owner)=={
                'personal':True,'shared':False,'shared_create':False}
            await call('GET','capabilities?dialog_id=42',headers=owner,status=404)
            await call('GET','personal',headers={},status=401)
            await call('GET','capabilities?dialog_id=43',status=404)
            await call('GET','capabilities?dialog_id=42&dialog_id=43',status=400)
            create={'action':'create','id':personal_id,'note':'Private exact note','due_at':due,'dialog_id':'42'}
            assert (await call('POST','personal',json=create))['id']==personal_id
            assert (await call('POST','personal',json=create))['id']==personal_id
            await call('POST','personal',json={**create,'note':'changed'},status=409)
            await call('POST','personal',json={**create,'dialog_id':'43'},status=404)
            await call('POST','personal',json={**create,'action':'edit'},status=400)
            independent={k:v for k,v in create.items() if k!='dialog_id'}
            independent['id']=independent_id
            await call('POST','personal',json=independent)
            feed=await call('GET','personal')
            assert feed['total']==2 and feed['due_count']==0
            assert [(r['id'],r['can_open']) for r in feed['reminders'] if r['id']==personal_id]==[(personal_id,True)]
            assert 'channel_id' not in repr(feed)
            assert (await call('GET','personal',headers=owner))['total']==0
            await call('POST','personal',headers=owner,json={'action':'complete','id':personal_id},status=404)
            assert await call('POST','personal',json={'action':'open','id':personal_id})=={'dialog_id':'42'}
            assert (await call('GET','personal'))['total']==2
            await call('POST','personal',json={'action':'open','id':independent_id},status=404)
            with connect() as conn:
                conn.execute('UPDATE saas_connect_channels SET active=false WHERE connect_channel_id=%s',(channel,))
            await call('POST','personal',json={'action':'open','id':personal_id},status=404)
            with connect() as conn:
                conn.execute('UPDATE saas_connect_channels SET active=true WHERE connect_channel_id=%s',(channel,))
            await call('POST','personal',json={'action':'complete','id':personal_id})
            assert (await call('GET','personal'))['total']==1
            await call('POST','shared',json={**create,'id':shared_id,'note':'Shared card note'})
            await call('GET','shared',headers=owner,status=404)
            rows=(await call('GET','shared'))['reminders']
            assert rows[0]['dialog_id']=='42' and 'note' not in rows[0] and not rows[0]['due']
            await call('POST','shared',json={'action':'open','id':shared_id},status=404)
            with connect() as conn:
                conn.execute("UPDATE saas_shared_dialog_reminders SET due_at=now()-interval '1 minute' WHERE id=%s",
                             (shared_id,))
            assert (await call('GET','shared'))['reminders'][0]['due']
            assert (await call('GET','shared'))['reminders'][0]['due'] # no read acknowledgement
            result=await call('POST','shared',json={'action':'open','id':shared_id})
            assert result['note']=='Shared card note' and result['dialog_id']=='42'
            assert (await call('GET','shared'))['reminders']==[]
            logout=await client.delete(PREFIX+'/session',headers=auth)
            assert logout.status in (200,204), await logout.text()
            await call('GET','personal',status=401)
            monkeypatch.setenv('BEINONE_A01_DIALOG_REMINDERS_ENABLED','false')
            await call('GET','personal',headers=owner,status=404)
    asyncio.run(exercise())
