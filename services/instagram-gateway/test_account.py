import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet, InvalidToken
from graph import Graph, GraphError

from account import Source
from gateway import Provider, create_app


@pytest.fixture
def source(tmp_path):
    return Source(tmp_path/'session.sqlite', Fernet.generate_key(), 'company', 'source')


def test_encrypted_reopen_scope_and_account_pin(tmp_path):
    path, key = tmp_path/'source.sqlite', Fernet.generate_key()
    source = Source(path, key, 'tenant', 'source')
    settings = {'graph_token':'private-session-fixture'}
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


def test_meta_authorization_pins_identity_and_requires_messaging_access(source):
    provider = Provider(source, True)
    client = Mock()
    provider.client = Mock(return_value=client)
    data = {'username':'@owner','access_token':'opaque-meta-fixture' * 3}
    client.identity.return_value = {'user_id':'42', 'id':'34', 'username':'other'}
    assert provider.authenticate(data)['state'] == 'different_account'
    assert source.restore() is None
    source.transition('disconnected')
    client.identity.return_value['username'] = 'owner'
    client.conversations.side_effect = GraphError(403, 10)
    assert provider.authenticate(data)['state'] == 'permission_required'
    assert source.restore() is None
    client.conversations.side_effect = None
    assert provider.authenticate(data)['state'] == 'connected'
    assert source.restore()[1]['scoped_id'] == '34'
    assert data['access_token'].encode() not in source.path.read_bytes()


def test_graph_uses_signed_in_account_and_official_api(monkeypatch):
    from unittest.mock import patch
    from graph import Graph
    with patch('graph.http.client.HTTPSConnection') as connect:
        response = connect.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"data":[{"user_id":"42","username":"owner"}]}'
        assert Graph('fixture').identity()['user_id'] == '42'
        assert connect.call_args.args == ('graph.instagram.com',)
        method, path = connect.return_value.request.call_args.args
        assert method == 'GET' and path.startswith('/v27.0/me?')
        assert 'fixture' not in path
        response.status = 302
        response.read.return_value = b''
        with pytest.raises(GraphError):
            Graph('fixture').reply('7', 'hello')
        assert connect.return_value.request.call_count == 2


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
            resp = await client.post('/v1/account', headers=headers, json={'action':'connect','access_token':'x','username':'owner'})
            assert await resp.json() == {'state':'disabled'}
            provider.client.assert_not_called()
    asyncio.run(run())
