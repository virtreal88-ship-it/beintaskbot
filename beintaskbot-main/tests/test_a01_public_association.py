import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from tenant_mobile_a01_login import CERTIFICATE, ORIGIN, PACKAGE, PREFIX, register


def test_public_association_and_disabled_login(monkeypatch):
    monkeypatch.delenv('BEINONE_A01_LOGIN_ENABLED', raising=False)
    monkeypatch.delenv('BEINONE_A01_ADDITIONAL_CERTIFICATE_SHA256', raising=False)
    app = web.Application()
    register(app, origin=ORIGIN, connect=None, browser_source=None)

    async def get(path):
        request = make_mocked_request('GET', path, app=app)
        route = await app.router.resolve(request)
        return await route.handler(request)

    association = asyncio.run(get('/.well-known/assetlinks.json'))
    assert association.status == 200
    target = json.loads(association.text)[0]['target']
    assert target['package_name'] == PACKAGE
    assert target['sha256_cert_fingerprints'] == [CERTIFICATE]

    login = asyncio.run(get(PREFIX + '/authorize?challenge=synthetic'))
    assert login.status == 503
    assert login.content_type == 'text/html'
    assert 'synthetic' not in login.text
    assert login.headers['Cache-Control'] == 'no-store'
    assert asyncio.run(get(PREFIX + '/dialogs')).status == 404
