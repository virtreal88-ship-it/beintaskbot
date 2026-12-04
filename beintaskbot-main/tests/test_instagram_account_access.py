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


def test_inbox_grants_cannot_be_used_for_another_source_or_for_sending(monkeypatch):
    import tenant_instagram_source as source
    from uuid import uuid4
    source_id=str(uuid4())
    monkeypatch.setenv('INSTAGRAM_TENANT_ID','tenant-a')
    monkeypatch.setenv('INSTAGRAM_INBOX_ENABLED','1')
    monkeypatch.setenv('INSTAGRAM_SOURCE_ID',source_id)
    monkeypatch.setenv('INSTAGRAM_GATEWAY_TOKEN','g'*40)
    profile={'role':'employee','active':True,'telegram_id':7,'tenant_id':'tenant-a',
             'permissions':['dialogs:view'],'workflow':{'policies':{'instagram_dialog_source_'+source_id:{'employee_ids':[7]}}}}
    assert source.allowed(profile)
    assert not source.allowed(profile,'update')
    assert not source.allowed({**profile,'telegram_id':8})
    assert not source.allowed({**profile,'tenant_id':'tenant-b'})
    assert not source.allowed({**profile,'active':False})
    async def run():
        app=web.Application()
        app.router.add_route('*','/inbox',api.inbox_handler(lambda req:profile,'https://crm.example'))
        async with TestClient(TestServer(app)) as client:
            url='/inbox?expected_tenant_id=tenant-a&expected_user_id=7'
            assert (await client.post(url,json={'request':str(uuid4()),'thread':'1','text':'sample'})).status==404
            assert (await client.post(url+'&read=1',headers={'Origin':'https://crm.example'},
                                      json={'request':str(uuid4()),'thread':'1','text':'sample'})).status==400
    asyncio.run(run())
