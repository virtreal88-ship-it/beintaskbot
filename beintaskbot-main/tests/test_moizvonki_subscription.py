import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase,mock

from scripts.moizvonki_subscription import run
from tenant_moizvonki_provider import callback_digest, ExistingSubscriptionError


class SubscribeTests(IsolatedAsyncioTestCase):
    async def test_register_verified_and_preserves_other_webhooks(self):
        proof='synthetic_only_value_no_real_secret'
        settings=SimpleNamespace(digest=callback_digest(proof))
        other={'call.start':'https://old.example/hook'}
        destination='https://crm.example/api/platform/integrations/moizvonki/direct-finish?proof='+proof
        request=mock.AsyncMock(side_effect=[other,{},dict(other,**{'call.finish':destination})])
        with mock.patch('scripts.moizvonki_subscription.pilot',return_value=settings), \
                mock.patch('scripts.moizvonki_subscription.operator_secret',return_value={'proof':proof}), \
                mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_DIRECT':'1'}):
            self.assertEqual(await run('https://crm.example',True,request),'registration_verified')
        self.assertEqual(request.await_args_list[1].args[1]['hooks'],{'call.finish':destination})

    async def test_occupied_destination_and_disabled_route_not_modified(self):
        proof='synthetic_only_value_no_real_secret'
        settings=SimpleNamespace(digest=callback_digest(proof))
        for reply,error in [({'call.finish':'https://old.example/hook'},ExistingSubscriptionError),({},ValueError)]:
            request=mock.AsyncMock(return_value=reply)
            with mock.patch('scripts.moizvonki_subscription.pilot',return_value=settings), \
                    mock.patch('scripts.moizvonki_subscription.operator_secret',return_value={'proof':proof}), \
                    mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_DIRECT':'0'}):
                with self.assertRaises(error):
                    await run('https://crm.example',True,request)
            request.assert_awaited_once_with(settings,{'action':'webhook.list'})

    async def test_encrypted_envelope_needs_correct_worker_secret(self):
        import json
        import sys
        from cryptography.fernet import Fernet
        from tenant_moizvonki_crm import operator_secret
        k=Fernet(Fernet.generate_key())
        p={'username':'synthetic@example.org','api_key':'fixture','proof':'synthetic_only_value_no_real_secret'}
        ciphertext=k.encrypt(json.dumps(p).encode()).decode()
        with mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_SECRET':ciphertext}), \
                mock.patch.dict(sys.modules,{'tenant_platform_core':SimpleNamespace(_fernet=lambda:k)}):
            self.assertEqual(operator_secret(),p)
        corrupted=Fernet(Fernet.generate_key()).encrypt(json.dumps(p).encode()).decode()
        with mock.patch.dict(os.environ,{'BEINONE_MOIZVONKI_SECRET':corrupted}), \
                mock.patch.dict(sys.modules,{'tenant_platform_core':SimpleNamespace(_fernet=lambda:k)}):
            self.assertIsNone(operator_secret())
