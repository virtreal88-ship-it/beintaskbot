import asyncio
from unittest.mock import Mock
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
import tenant_whatsapp_integration as store
import tenant_whatsapp_source_control as control
from tenant_whatsapp_integration_api import handler


def test_origin_identity_and_exact_mutation_schema(monkeypatch):
    begin=Mock(return_value={'channel_id':'synthetic'});inventory=Mock(return_value={'channels':[]})
    rename=Mock(return_value={'id':'synthetic','name':'Team'})
    monkeypatch.setattr(store,'begin',begin);monkeypatch.setattr(store,'inventory',inventory)
    monkeypatch.setattr(store,'rename_channel',rename)
    profile={'tenant_id':'tenant-a','telegram_id':11}
    async def run():
        app=web.Application();app.router.add_route('*','/whatsapp',handler(lambda _:profile,'https://app.invalid',Mock()))
        async with TestClient(TestServer(app)) as client:
            url='/whatsapp?expected_tenant_id=tenant-a&expected_user_id=11'
            assert (await client.get(url)).status==200
            assert (await client.get(url.replace('tenant-a','tenant-b'))).status==409
            data={'action':'begin','phone':'994100000777','name':'Synthetic'}
            assert (await client.post(url,json=data,headers={'Origin':'https://foreign.invalid'})).status==403
            assert (await client.post(url,json={**data,'fresh':True},headers={'Origin':'https://app.invalid'})).status==400
            begin.assert_not_called()
            assert (await client.post(url,json=data,headers={'Origin':'https://app.invalid'})).status==200
            begin.assert_called_once_with(profile,data['phone'],data['name'])
            data={'action':'rename','source':'synthetic','name':'Team'}
            headers={'Origin':'https://app.invalid'}
            assert (await client.post(url,json=data,headers={'Origin':'https://foreign.invalid'})).status==403
            assert (await client.post(url.replace('tenant-a','tenant-b'),json=data,headers=headers)).status==409
            assert (await client.post(url,json={**data,'phone':'994100000777'},headers=headers)).status==400
            rename.assert_not_called()
            response=await client.post(url,json=data,headers=headers)
            assert response.status==200
            assert (await response.json())['result']=={'id':'synthetic','name':'Team'}
            rename.assert_called_once_with(profile,'synthetic','Team')
    asyncio.run(run())


def test_disconnect_controls_keep_origin_and_identity_guards(monkeypatch):
    stop=Mock(return_value={'stopped':['source']});resume=Mock(return_value={'state':'pairing'})
    monkeypatch.setattr(control,'disconnect',stop);monkeypatch.setattr(control,'resume',resume)
    profile={'tenant_id':'tenant-a','telegram_id':11}
    async def run():
        app=web.Application();app.router.add_post('/whatsapp',handler(lambda _:profile,'https://app.invalid',Mock()))
        async with TestClient(TestServer(app)) as client:
            url='/whatsapp?expected_tenant_id=tenant-a&expected_user_id=11'
            headers={'Origin':'https://app.invalid'}
            for data in ({'action':'disconnect','sources':['source']},{'action':'disconnect_all','sources':['source']},{'action':'resume','source':'source'}):
                assert (await client.post(url,json=data,headers={'Origin':'https://foreign.invalid'})).status==403
                assert (await client.post(url.replace('tenant-a','tenant-b'),json=data,headers=headers)).status==409
            stop.assert_not_called();resume.assert_not_called()
            assert (await client.post(url,json={'action':'disconnect','sources':['a','b']},headers=headers)).status==400
            for action in ('disconnect','disconnect_all'):
                assert (await client.post(url,json={'action':action,'sources':['source']},headers=headers)).status==200
                stop.assert_called_with(profile,['source'],all_sources=action=='disconnect_all')
            assert (await client.post(url,json={'action':'resume','source':'source'},headers=headers)).status==200
            resume.assert_called_once_with(profile,'source')
    asyncio.run(run())


def test_continue_and_remove_are_scoped_mutations(monkeypatch):
    continuation=Mock(return_value={'state':'pairing'})
    remove=Mock(return_value={'removed':'source'})
    monkeypatch.setattr(store,'continue_pairing',continuation)
    monkeypatch.setattr(control,'remove',remove)
    profile={'tenant_id':'tenant-a','telegram_id':11}

    async def run():
        app=web.Application();app.router.add_post('/whatsapp',handler(lambda _:profile,'https://app.invalid',Mock()))
        async with TestClient(TestServer(app)) as client:
            url='/whatsapp?expected_tenant_id=tenant-a&expected_user_id=11'
            headers={'Origin':'https://app.invalid'}
            for action,operation in (('continue',continuation),('remove',remove)):
                data={'action':action,'source':'source'}
                assert (await client.post(url,json=data,headers={'Origin':'https://foreign.invalid'})).status==403
                assert (await client.post(url.replace('tenant-a','tenant-b'),json=data,headers=headers)).status==409
                assert (await client.post(url.replace('=11','=22'),json=data,headers=headers)).status==409
                assert (await client.post(url,json={**data,'phone':'994100000777'},headers=headers)).status==400
                operation.assert_not_called()
                assert (await client.post(url,json=data,headers=headers)).status==200
                operation.assert_called_once_with(profile,'source')
    asyncio.run(run())
