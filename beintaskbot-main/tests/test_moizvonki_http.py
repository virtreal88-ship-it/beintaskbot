import json
import logging
import os
import time
from unittest import TestCase, mock
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from tenant_moizvonki_api import routes
from tenant_moizvonki_crm import pilot
from tenant_moizvonki_provider import ProviderAccessError, callback_digest


class HttpTests(AioHTTPTestCase):
    async def get_application(self):
        self.tenant, self.channel, self.call = [str(uuid4()) for _ in range(3)]
        self.credential = 'synthetic_only_callback_entirely_fake'
        env = mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_PILOT':json.dumps({
            'tenant':self.tenant,'connection':str(uuid4()),'account':'123',
            'digest':callback_digest(self.credential),'username':'test',
            'api_url':'https://fixture.moizvonki.ru/api/v1','recording_hosts':['audio.example.org']})})
        env.start(); self.addCleanup(env.stop)
        self.fetch=mock.AsyncMock(return_value=('audio/mpeg',b'audio-test-data'))
        self.auth=mock.Mock(return_value='db:123')
        self.ingest=mock.Mock()
        app = web.Application()
        with mock.patch('tenant_moizvonki_api.RecordingCache',side_effect=self._cache):
            for method,path,handler in routes(lambda req:{'tenant_id':self.tenant, 'telegram_id':1}
                   if req.headers.get('X-Local-Login')=='yes' else None,logging.getLogger(__name__)):
                app.router.add_route(method,path,handler)
        return app

    def _cache(self):
        from tenant_moizvonki_media import RecordingCache
        return RecordingCache(fetch=self.fetch)

    async def test_webhook_rejects_unauthenticated_before_store_and_limits_body(self):
        url='/api/platform/integrations/moizvonki/webhook'
        with mock.patch('tenant_moizvonki_api.ingest_webhook',self.ingest):
            r=await self.client.post(url,json={})
            self.assertEqual(r.status,403)
            self.ingest.assert_not_called()
            headers={'X-BeinOne-Moizvonki-Token':self.credential}
            r=await self.client.post(url,json={'data':'x'*32768},headers=headers)
            self.assertEqual(r.status,413)
            self.ingest.assert_not_called()
            r=await self.client.post(url,json={'fixture':True},headers=headers)
            self.assertEqual(r.status,200)
            self.ingest.assert_called_once_with(pilot(),self.credential,b'{"fixture": true}')

    async def test_play_only_on_request_cached_range_and_revocation(self):
        url=f'/api/platform/moizvonki/calls/{self.call}/audio'
        q={'channel_id':self.channel,'lead_id':'34','conversation_id':'test@s.whatsapp.net',
           'expected_tenant_id':self.tenant,'expected_user_id':'1'}
        headers={'X-Local-Login':'yes'}
        self.fetch.assert_not_awaited()
        with mock.patch('tenant_moizvonki_api.playback_authority',self.auth):
            r=await self.client.get(url,params=q)
            self.assertEqual(r.status,404)
            self.fetch.assert_not_awaited()
            r=await self.client.get(url,params=q,headers=headers)
            self.assertEqual((r.status,await r.read()),(200,b'audio-test-data'))
            etag=r.headers['ETag']
            r=await self.client.get(url,params=q,headers={**headers,'If-None-Match':etag})
            self.assertEqual((r.status,await r.read()),(304,b''))
            r=await self.client.get(url,params=q,headers={**headers,'Range':'bytes=0-3'})
            self.assertEqual((r.status,await r.read()),(206,b'audi'))
            self.fetch.assert_awaited_once()
            self.auth.side_effect=ProviderAccessError('not_available')
            r=await self.client.get(url,params=q,headers={**headers,'If-None-Match':etag})
            self.assertEqual(r.status,404)
            self.fetch.assert_awaited_once()

    async def test_unconfigured_webhook_is_inactive(self):
        with mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_PILOT':''}):
            r=await self.client.post('/api/platform/integrations/moizvonki/webhook',json={})
            self.assertEqual(r.status,404)

    async def test_direct_requires_authoritative_fields_and_never_uses_hook_audio(self):
        endpoint='/api/platform/integrations/moizvonki/direct-finish'
        t=int(time.time())
        row={'event_type':4,'db_call_id':222,'direction':1,'client_number':'+994501234567',
             'start_time':t-12,'end_time':t,'duration':12,'answered':1}
        hook={'webhook':{'account_id':'123','user_id':'8','action':'call.finish'},
              'event':{**row,'recording':'https://untrusted.example/recording'}}
        check=mock.AsyncMock()
        stored=mock.Mock()
        with mock.patch('tenant_moizvonki_api.provider_action',check),mock.patch('tenant_moizvonki_api.ingest_confirmed',stored):
            r=await self.client.post(endpoint,params={'proof':self.credential},json=hook)
            self.assertEqual(r.status,404)
            with mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_DIRECT':'1'}):
                r=await self.client.post(endpoint,params={'proof':'invalid'},json=hook)
                self.assertEqual(r.status,403)
                check.assert_not_awaited()
                check.return_value={'results':[{**row,'user_id':8,'client_number':'+994501234568'}]}
                r=await self.client.post(endpoint,params={'proof':self.credential},json=hook)
                self.assertEqual(r.status,409)
                stored.assert_not_called()
                check.return_value={'results':[{**row,'user_id':8}]}
                r=await self.client.post(endpoint,params={'proof':self.credential},json=hook)
                self.assertEqual(r.status,200)
                self.assertFalse(stored.call_args.args[1].recording_available)
                self.assertEqual(check.call_args.args[1]['from_id'],222)

    async def test_unset_provider_id_is_direct_rest_only(self):
        raw=json.loads(os.environ['BEINONE_MOIZVONKI_PILOT'])
        del raw['account']
        del raw['username']
        t=int(time.time())
        row={'event_type':4,'db_call_id':222,'direction':1,'client_number':'+994501234567',
             'start_time':t-12,'end_time':t,'duration':12,'answered':1}
        hook={'webhook':{'account_id':'123','user_id':'8','action':'call.finish'},'event':row}
        with mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_PILOT':json.dumps(raw),
                'BEINONE_MOIZVONKI_API_USER':'admin@example.org','BEINONE_MOIZVONKI_DIRECT':'1'}), \
                mock.patch('tenant_moizvonki_api.provider_action',mock.AsyncMock(return_value={
                    'results':[{**row,'user_id':8}]})) as provider, \
                mock.patch('tenant_moizvonki_api.ingest_confirmed') as stored, \
                mock.patch('tenant_moizvonki_api.ingest_webhook') as relayed:
            r=await self.client.post('/api/platform/integrations/moizvonki/webhook',
                json=hook,headers={'X-BeinOne-Moizvonki-Token':self.credential})
            self.assertEqual(r.status,404)
            relayed.assert_not_called()
            r=await self.client.post('/api/platform/integrations/moizvonki/direct-finish',
                params={'proof':self.credential},json=hook)
            self.assertEqual(r.status,200)
            self.assertEqual(provider.await_args.args[0].username,'admin@example.org')
            stored.assert_called_once()


class IntegrationCardTests(TestCase):
    def test_integration_card_visible_only_to_configured_workspace_owner(self):
        from types import SimpleNamespace
        from tenant_moizvonki_crm import integration_card_available

        configured = SimpleNamespace(tenant="workspace-a")
        with mock.patch("tenant_moizvonki_crm.pilot", return_value=configured) as read:
            assert not integration_card_available({"role": "operator", "tenant_id": "workspace-a"})
            read.assert_not_called()
            assert integration_card_available({"role": "owner", "tenant_id": "workspace-a"})
            assert not integration_card_available({"role": "owner", "tenant_id": "workspace-b"})
        with mock.patch("tenant_moizvonki_crm.pilot", return_value=None):
            assert not integration_card_available({"role": "owner", "tenant_id": "workspace-a"})
