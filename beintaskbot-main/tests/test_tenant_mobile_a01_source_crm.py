"""Native source CRM admission and exact source document projection; fixtures only."""
import asyncio
from functools import wraps
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_mobile_a01_source_crm as crm
from tenant_mobile_a01_crm import READ_FLAG
from tenant_mobile_a01_login import Denied, PREFIX
from tenant_mobile_a01_sources import _seal
from tenant_external_dialog_route import attest
from tenant_linear_policy import TenantLinearError
from test_tenant_mobile_a01_login import OWNER, worker  # noqa: F401
from test_tenant_mobile_a01_sources import BEARER, IG_SOURCE, SESSION, SITE_ID, SCOPE, TT_BINDING


def test_opaque_get_source_fences_and_read_only(monkeypatch):
    monkeypatch.delenv(READ_FLAG, raising=False)
    bindings={'instagram':IG_SOURCE,'tiktok':TT_BINDING,'site':SITE_ID}
    raw = dict(provider='instagram',thread='thread-a',peer='201',account_id='801',generation='a'*32)
    proof = attest(dict(provider='instagram',channel_id=IG_SOURCE,conversation_id='thread-a',lead_id=0),raw)
    keys={'instagram':[IG_SOURCE,'thread-a',proof['source_revision']],
          'tiktok':[*TT_BINDING,'thread-b','c'*64], 'site':[SITE_ID,2,'thread-c']}
    service_calls=[]
    revoked=set()
    def context(connect,scope,token,name):
        if name in revoked:
            raise Denied(404)
        return SESSION,bindings[name]
    def project(connect,scope,token,session,name,key,remote):
        assert session == SESSION and key == keys[name]
        assert remote == (proof if name=='instagram' else None)
        service_calls.append(name)
        return {'schema':1,'sections': {}}
    async def remote(session,args):
        assert session == SESSION and args == {'known':'thread-a','proof':'1'}
        return raw
    monkeypatch.setattr(crm,'_context',context)
    monkeypatch.setattr(crm,'_instagram_request',remote)
    monkeypatch.setattr(crm,'project',project)
    def gate(fn):
        @wraps(fn)
        async def handle(request):
            try:
                return await fn(request,SCOPE)
            except (Denied,TenantLinearError) as exc:
                return web.json_response({},status=exc.status)
        return handle
    app=web.Application()
    crm.register_source_crm(app,gate=gate,connect=None)

    async def run():
        async with TestClient(TestServer(app)) as client:
            handles = {src:_seal(SCOPE,BEARER,src,'dialog',key) for src,key in keys.items()}
            path=lambda src,value=None: f'{PREFIX}/sources/{src}/dialogs/{value or handles[src]}/crm'
            headers={'Authorization':'Bearer '+BEARER}
            assert (await client.get(path('site'),headers=headers)).status == 404
            monkeypatch.setenv(READ_FLAG,'true')
            for src in keys:
                res=await client.get(path(src),headers=headers)
                assert res.status == 200
                assert await res.json() == {'schema':1,'sections':{}}
                assert (await client.post(path(src),headers=headers)).status == 405
            assert (await client.get(path('tiktok',handles['site']),headers=headers)).status == 404
            unauthorized={'Authorization':'Bearer '+'X'*43}
            assert (await client.get(path('site'),headers=unauthorized)).status == 404
            assert (await client.get(path('site')+'?lead_id=2',headers=headers)).status == 400
            revoked.add('tiktok')
            assert (await client.get(path('tiktok'),headers=headers)).status == 404
            bindings['instagram']='stale-source'
            assert (await client.get(path('instagram'),headers=headers)).status == 404
            assert service_calls == list(keys)
    asyncio.run(run())


def test_exact_persisted_sources_project_no_cross_tenant_peer_or_old_generation(worker, monkeypatch):
    from tenant_external_dialog_schema import migrate
    from tenant_mobile_a01_login import configured
    import secrets
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv(READ_FLAG,'true')
    _, connect, tenant, foreign = worker
    scope = configured()
    token = secrets.token_urlsafe(32)
    account, current = str(uuid4()), 'a'*64
    docs = [str(uuid4()) for _ in range(4)]
    primary = dict(provider='instagram',channel_id=account,conversation_id='thread',
                   source_revision=current,peer_id='901')
    session = {'tenant_id':tenant,'telegram_id':OWNER}
    with connect() as conn, conn.cursor() as cur:
        migrate(cur)
        sid = str(uuid4())
        cur.execute("INSERT INTO saas_tenant_browser_sessions(id,tenant_id,actor_id,expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')",(sid,tenant,OWNER))
        cur.execute("INSERT INTO saas_a01_mobile_auth(digest,browser_id,expires_at) VALUES(%s,%s,now()+interval '1 hour')",(scope.digest('session',token),sid))
        for i,(workspace,generation,peer) in enumerate([(tenant,current,'901'),(tenant,'b'*64,'901'),
                (tenant,'c'*64,'902'),(foreign,current,'901')]):
            route_id=str(uuid4())
            cur.execute("""INSERT INTO saas_external_dialog_routes(tenant_id,id,provider,account_id,thread_id,peer_id,source_revision)
                           VALUES(%s,%s,'instagram',%s,'thread',%s,%s)""", (workspace,route_id,account,peer,generation))
            cur.execute("""INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
                           VALUES(%s,%s,'company',%s,%s)""", (workspace,route_id,docs[i],OWNER))
            cur.execute("""INSERT INTO saas_crm_native_companies(id,tenant_id,name,responsible_id,access_responsible_id,email)
                           VALUES(%s,%s,%s,%s,%s,'internal@example.invalid')""", (docs[i],workspace,f'Synthetic company {i}',OWNER,OWNER))
        assert crm._rows(cur,session,primary,list(crm.KIND)) == [('company',docs[0])]
        assert crm._rows(cur,session,{**primary,'peer_id':'902'},list(crm.KIND)) == []
        assert crm._rows(cur,session,{**primary,'provider':'tiktok'},list(crm.KIND)) == []
    # Source proof/assignee SQL are tested by existing native source suites;
    # here replace the upstream attestation callback, not the DB read or ACL.
    def admitted(cur,session,key,proof):
        assert key == [account,'thread',current]
        return 'Instagram',crm._rows(cur,session,proof,list(crm.KIND))
    monkeypatch.setattr(crm,'_instagram',admitted)
    result=crm.project(connect,scope,token,session,'instagram',[account,'thread',current],primary)
    assert [r['title'] for r in result['sections']['companies']] == ['Synthetic company 0']
    assert all(raw not in repr(result) for raw in [account,*docs,'901','internal@example.invalid'])
    with connect() as conn, conn.cursor() as cur:
        cur.execute('SELECT count(*) AS count FROM saas_external_dialog_routes')
        assert cur.fetchone()['count'] == 4
