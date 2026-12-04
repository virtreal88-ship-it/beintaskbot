import asyncio
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import tenant_instagram_api as api


def test_account_checks_before_private_request(monkeypatch):
    monkeypatch.setenv('INSTAGRAM_TENANT_ID','tenant-a')
    profile = {'tenant_id':'tenant-a','telegram_id':7,'active':True,'role':'owner'}
    async def run():
        app = web.Application()
        app.router.add_route('*','/account',api.handler(lambda req, owner_only:profile,'https://crm.example'))
        async with TestClient(TestServer(app)) as client:
            url = '/account?expected_tenant_id=tenant-a&expected_user_id=7'
            assert (await client.post(url, json={'action':'login'})).status == 403
            assert (await client.get(url.replace('=7','=2'))).status == 409
            for patch_ in ({'active':False},{'role':'admin'},{'tenant_id':'tenant-b'},{'tenant_status':'disabled'}):
                with patch.dict(profile,patch_):
                    assert (await client.get(url)).status == 404
    asyncio.run(run())
