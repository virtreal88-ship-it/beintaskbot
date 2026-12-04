import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet, InvalidToken
from instagrapi import exceptions as ig

from account import Source
from gateway import Provider, create_app


@pytest.fixture
def source(tmp_path):
    return Source(tmp_path/'session.sqlite', Fernet.generate_key(), 'company', 'source')


def test_encrypted_reopen_scope_and_account_pin(tmp_path):
    path, key = tmp_path/'source.sqlite', Fernet.generate_key()
    source = Source(path, key, 'tenant', 'source')
    settings = {'authorization_data':{'sessionid':'private-session-fixture'}}
    source.save(42, 'example', settings)
    assert b'private-session-fixture' not in path.read_bytes()
    assert Source(path, key, 'tenant', 'source').restore() == ('42', settings)
    with pytest.raises(InvalidToken):
        Source(path, Fernet.generate_key(), 'tenant', 'source').restore()
    with pytest.raises(ValueError):
        Source(path, key, 'another-tenant', 'source')
    source.disconnect()
    assert source.restore() is None
    with pytest.raises(ValueError):
        source.save(43, 'another', settings)


def test_login_2fa_and_restriction(source):
    provider = Provider(source, True)
    assert provider.client().with_challenge_flow is False
    client = Mock(user_id='42')
    provider.client = Mock(return_value=client)
    data = {'username':'owner','password':'never-persist-fixture'}
    client.login.side_effect = ig.TwoFactorRequired('test')
    assert provider.authenticate(data)['state'] == 'code_required'
    client.login.side_effect = None
    client.account_info.return_value = SimpleNamespace(pk=42, username='owner')
    client.get_settings.return_value = {'cookies':{'sessionid':'sample'}}
    assert provider.authenticate({**data,'code':'123456'})['state'] == 'connected'
    assert b'never-persist-fixture' not in Path(source.path).read_bytes()
    assert 'never-persist-fixture' not in str(source.restore())
    source.disconnect()
    client.login.side_effect = ig.ClientThrottledError('test')
    assert provider.authenticate(data)['state'] == 'restricted'
    calls = client.login.call_count
    source.disconnect()
    assert provider.authenticate(data)['retry_at'] > time.time()
    assert client.login.call_count == calls


def test_private_scope_and_disabled_transport(source):
    async def run():
        token = 'g'*48
        provider = Provider(source, False)
        provider.client = Mock(side_effect=AssertionError('Provider should be idle'))
        async with TestClient(TestServer(create_app(provider, token, 'tenant', 'source'))) as client:
            headers = {'Authorization':'Bearer '+token,'X-Tenant-Id':'tenant','X-Source-Id':'source'}
            for invalid in ({}, {**headers,'X-Source-Id':'other'}, {**headers,'X-Tenant-Id':'other'}):
                assert (await client.get('/v1/account', headers=invalid)).status == 403
            assert (await client.get('/health')).status == 200
            resp = await client.post('/v1/account', headers=headers, json={'action':'login'})
            assert await resp.json() == {'state':'disabled'}
            provider.client.assert_not_called()
    asyncio.run(run())
