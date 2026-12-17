"""Real PostgreSQL and synthetic loopback gateway / provider; no remote calls."""
import asyncio
import secrets
import time
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestServer
from cryptography.fernet import Fernet
from psycopg.types.json import Jsonb
import pytest

from test_tenant_mobile_a01_login import OWNER, worker
import tenant_instagram_api as api
import tenant_instagram_notices as pwa
from tenant_mobile_a01_login import Denied, configured
import tenant_mobile_a01_push_binding as binding
import tenant_mobile_a01_push_instagram as ig
from tenant_mobile_a01_sources import _open


def test_native_ig_same_pwa_recipients_exact_preview_open_and_revocation(worker,monkeypatch):
    from tenant_crm_notice_schema import ensure_schema
    from tenant_instagram_work import provision_schema
    _app,connect,tenant,_=worker
    source,browser,installation,foreign_installation=(str(uuid4()) for _ in range(4))
    native,device_token=(secrets.token_urlsafe(32) for _ in range(2))
    generation='a'*32
    thread,peer='synthetic-thread','123457'
    now=time.time_ns()//1000
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(binding.ENABLED_ENV,'true')
    monkeypatch.setenv(binding.KEY_ENV,Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('BEINONE_A01_PUSH_INSTAGRAM','true')
    monkeypatch.setattr('tenant_mobile_a01_push_runtime.usable',lambda:True)
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_TENANT_ID',tenant)
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',source)
    scope=configured()
    with connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            provision_schema(cur)
            pwa.provision(cur)
            binding.migrate(cur)
            ig.migrate(cur)
        conn.execute("""INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at)
                     VALUES(%s,%s,%s,now()+interval '1 hour')""",(browser,tenant,OWNER))
        conn.execute("""INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at)
                     VALUES(%s,%s,now()+interval '30 minutes')""",(scope.digest('session',native),browser))
        conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
                     VALUES(%s,'members',%s)""",(tenant,Jsonb({str(OWNER):{'notifications':{'incoming_message':{'push':True}}}})))
    secret=binding.bind(connect,scope,native,installation,device_token)['preview_token']
    with connect() as conn,conn.cursor() as cur:
        base=(generation,20,now)
        pwa._ingest(cur,tenant,source,('',0,0),dict(zip(('generation','after','since'),base),events=[]))
        events=[{'mid':f'in-{i}','thread':thread,'peer':peer,'ts':now+i,'seen':now+i} for i in (1,2)]
        next_page=dict(zip(('generation','after','since'),(generation,22,now)),events=events)
        pwa._ingest(cur,tenant,source,base,next_page)
        pwa._ingest(cur,tenant,source,base,next_page)
        cur.execute("SELECT message,handle FROM saas_a01_push_ig_notices")
        ids={x['message']:x['handle'] for x in cur.fetchall()}
        assert set(ids)=={'in-1','in-2'}
    sent=[]
    def transport(registration,payload):
        assert registration==device_token
        assert set(payload['data'])=={'notice','native_preview'} and 'collapse_key' not in payload['android']
        sent.append(payload['data']['notice'])
        return 'accepted'

    state={'peer':peer,'read':set()}
    async def exercise():
        gateway=web.Application()
        async def response(request):
            assert request.headers['X-Fixture-Actor']==str(OWNER)
            q=request.query
            if set(q)=={'read_scope'}:
                return web.json_response({'thread':q['read_scope'],'peer':state['peer'],'generation':generation})
            mid=q['notice_message']
            assert q['notice_thread']==thread and q['notice_peer']==peer and q['notice_generation']==generation
            if mid in state['read']:
                raise web.HTTPNotFound()
            return web.json_response({'source':'instagram','thread':thread,'mid':mid,
                'generation':generation,'peer':state['peer'],'sender':'Fixture User','text':'Fixture text '+mid,
                'kind':'text','ts':now+int(mid[-1])})
        gateway.router.add_get('/fixture',response)
        async with TestServer(gateway) as server:
            monkeypatch.setattr(api,'target',lambda p,_:(str(server.make_url('/fixture')),{'X-Fixture-Actor':str(p['telegram_id'])}))
            assert await ig.send_once(connect,scope,transport)
            assert await ig.send_once(connect,scope,transport)
            assert not await ig.send_once(connect,scope,transport)
            assert sorted(sent)==sorted(ids.values())
            p=await ig.resolve(connect,scope,secret,installation,ids['in-1'],preview=True)
            b=await ig.resolve(connect,scope,secret,installation,ids['in-2'],preview=True)
            assert (p['source'],p['group'],p['text'])==('instagram',b['group'],'Fixture text in-1')
            assert b['text']=='Fixture text in-2'
            target=await ig.resolve(connect,scope,native,installation,ids['in-2'])
            assert target['source']=='instagram'
            assert _open(scope,native,'instagram','dialog',target['dialog_id'])[:2]==[source,thread]
            with pytest.raises(Denied):
                await ig.resolve(connect,scope,secret,foreign_installation,ids['in-2'],preview=True)
            state['read'].add('in-1')
            with pytest.raises(Denied):
                await ig.resolve(connect,scope,secret,installation,ids['in-1'],preview=True)
            assert (await ig.resolve(connect,scope,secret,installation,ids['in-2'],preview=True))['text']=='Fixture text in-2'
            state['peer']='rebound'
            with pytest.raises(Denied):
                await ig.resolve(connect,scope,secret,installation,ids['in-2'],preview=True)
            with pytest.raises(Denied):
                await ig.resolve(connect,scope,native,installation,ids['in-2'])
            state['peer']=peer
            with connect() as conn:
                conn.execute("UPDATE saas_tenant_workflow_policies SET value='{}'::jsonb WHERE tenant_id=%s AND policy_key='members'",(tenant,))
            with pytest.raises(Denied):
                await ig.resolve(connect,scope,secret,installation,ids['in-2'],preview=True)
    asyncio.run(exercise())
