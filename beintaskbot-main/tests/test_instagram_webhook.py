import asyncio
import hashlib
import hmac
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
import tenant_instagram_webhook as hooks


def test_meta_challenge_and_signature_before_private_gateway(monkeypatch):
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_TENANT_ID','tenant')
    monkeypatch.setenv('INSTAGRAM_WEBHOOK_VERIFY_TOKEN','v'*32)
    monkeypatch.setenv('INSTAGRAM_APP_SECRET','s'*32)
    received=[]
    async def run():
        async def record(request):
            received.append(await request.read())
            return web.json_response({'received':True})
        private=web.Application()
        private.router.add_post('/events',record)
        async with TestServer(private) as gateway:
            monkeypatch.setattr(hooks,'target',lambda *_:(str(gateway.make_url('/events')),{}))
            app=web.Application()
            app.router.add_route('*','/webhook',hooks.webhook)
            async with TestClient(TestServer(app)) as client:
                query={'hub.mode':'subscribe','hub.verify_token':'v'*32,'hub.challenge':'2391'}
                assert await (await client.get('/webhook',params=query)).text()=='2391'
                assert (await client.get('/webhook',params={**query,'hub.verify_token':'incorrect'})).status==403
                raw=b'{"object":"instagram","entry":[]}'
                sig=hmac.new(b's'*32,raw,hashlib.sha256).hexdigest()
                heads={'Content-Type':'application/json','X-Hub-Signature-256':'sha256='+sig}
                assert (await client.post('/webhook',data=raw+b' ',headers=heads)).status==403
                assert not received
                assert (await client.post('/webhook',data=raw,headers=heads)).status==200
                assert received==[raw]
    asyncio.run(run())
