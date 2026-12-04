import asyncio
from uuid import uuid4
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
import tenant_instagram_attachments as files
from test_instagram_work import A,GENERATION,PEER,PROFILE,SOURCE,THREAD,change,database,db,work,workspace


def test_media_routes_check_real_permissions_and_dispatch_once(workspace,db,monkeypatch):
    profile={**PROFILE,'role':'owner','active':True}
    revision=work.source_revision(SOURCE,GENERATION,PEER)
    requests=[]
    async def run():
        async def remote(request):
            if request.method=='GET' and request.path=='/dialogs':
                return web.json_response({**workspace['dialog'],'thread':THREAD})
            if request.path=='/attachment' and request.method=='GET' and 'receipt' not in request.query:
                return web.Response(body=b'data',content_type='audio/mp4')
            requests.append((request.method,request.path,dict(request.query),await request.read()))
            return web.json_response({'state':'accepted','provider_id':'mocked-id'})
        private=web.Application()
        private.router.add_route('*','/{route}',remote)
        async with TestServer(private) as gateway:
            monkeypatch.setattr(files,'target',lambda *_:(str(gateway.make_url('/dialogs')),{}))
            app=web.Application()
            app.router.add_route('*','/file',files.handler(lambda _:profile,'https://crm.test'))
            app.router.add_post('/action',files.handler(lambda _:profile,'https://crm.test',actions=True))
            async with TestClient(TestServer(app)) as client:
                who={'expected_tenant_id':A,'expected_user_id':'11'}
                route={'thread':THREAD,'source_revision':revision}
                request_id=str(uuid4())
                params={**route,**who,'name':'test.png','revision':'0','request':request_id}
                headers={'Origin':'https://crm.test','Content-Type':'image/png'}
                async def upload():
                    return await client.post('/file',params=params,data=b'only-a-fixture',headers=headers)
                assert (await upload()).status==409 and not requests
                change(profile,workspace,'accept',0)
                params['revision']='1'
                assert (await upload()).status==200
                assert requests[0][2]['generation']==GENERATION and requests[0][2]['peer']==PEER
                assert requests[0][3]==b'only-a-fixture'
                response=await client.get('/file',params={**who,**route,'message':'m1','key':'a'*32})
                assert response.status==200 and await response.read()==b'data'
                action={**route,'revision':1,'request':str(uuid4()),'action':'mark_seen'}
                response=await client.post('/action',params=who,json=action,headers={'Origin':'https://crm.test'})
                assert response.status==200 and requests[-1][1]=='/dialogs'
                change(profile,workspace,'close',1)
                assert (await upload()).status==409 and len(requests)==2
                db.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=11',(A,))
                db.commit()
                for extra in ({'message':'m1','key':'a'*32},{'receipt':request_id}):
                    assert (await client.get('/file',params={**who,**route,**extra})).status==404
                assert len(requests)==2
    asyncio.run(run())
