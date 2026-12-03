"""Exact read proof shares normal authorization without projecting a chat."""
import asyncio
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_dialog_read_access as access
import tenant_operator_dialogs as dialogs
import tenant_platform_core as platform
from tenant_linear_policy import TenantLinearError
from test_dialog_contact_display_name_pglite import EMPLOYEE, JID, scoped
from test_tenant_support_inbox import A, CA, CB, database, db

ORIGIN = 'https://crm.example.test'
ROUTE = dict(provider='connect', channel_id=CA, conversation_id=JID, lead_id=251)
PROFILE = dict(EMPLOYEE, active=True)


def enable(monkeypatch):
    monkeypatch.setenv('DIALOG_READ_ACCESS_TENANTS', A)
    monkeypatch.setenv('DIALOG_READ_ACCESS_PROVIDERS', 'connect,tiktok')


def test_current_employee_authorization_matches_history_but_does_not_project_it(scoped, monkeypatch):
    enable(monkeypatch)
    monkeypatch.setattr(platform, '_connect', lambda: scoped)
    scope = access.connect_confirmation(PROFILE, ROUTE)
    assert len(scope) == 64
    result = dialogs.history(PROFILE, 'connect', 251, CA, JID)
    assert result['independent_read_scope'] == scope
    monkeypatch.setattr(dialogs, 'history', lambda *a, **k: pytest.fail('proof must not call history'))
    for other in (dict(ROUTE, lead_id=252), dict(ROUTE, channel_id=CB, lead_id=252)):
        with pytest.raises(TenantLinearError) as denied:
            access.connect_confirmation(PROFILE, other)
        assert denied.value.status in (403, 404)
    scoped.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=33", (A,))
    scoped.commit()
    with pytest.raises(TenantLinearError) as revoked:
        access.connect_confirmation(PROFILE, ROUTE)
    assert revoked.value.status in (403, 404)


def test_endpoint_origin_session_route_and_flags(monkeypatch):
    class Inline:
        async def run(self, fn, *args):
            return fn(*args)
    monkeypatch.setattr(access, 'dialog_access_io', Inline())
    checked = []
    monkeypatch.setattr(access, 'connect_confirmation', lambda profile, route: checked.append(route) or access.scope_key(A, route))

    async def exercise():
        def member(request):
            return PROFILE if request.headers.get('Cookie') else None
        app = web.Application()
        app.router.add_post('/proof', access.handler(member, ORIGIN, None))
        data = dict(route=ROUTE, expected_user_id='33', expected_tenant_id=A)
        headers = {'Origin': ORIGIN, 'Cookie': 'session=test'}
        async with TestClient(TestServer(app)) as client:
            for changed, sent, status in [
                (data, {'Origin': 'https://foreign.test', 'Cookie': 'session=test'}, 403),
                (data, {'Origin': ORIGIN}, 401),
                (dict(data, route=dict(ROUTE, lead_id=True)), headers, 400),
                (dict(data, expected_user_id='35'), headers, 409),
                (data, headers, 409),
            ]:
                response = await client.post('/proof', json=changed, headers=sent)
                assert response.status == status
                assert response.headers['Cache-Control'] == 'private, no-store'
            assert checked == []
            enable(monkeypatch)
            response = await client.post('/proof', json=data, headers=headers)
            assert response.status == 200
            assert await response.json() == {'scope': access.scope_key(A, ROUTE), 'read_window_ms': 15000}
            assert checked == [ROUTE]
    monkeypatch.delenv('DIALOG_READ_ACCESS_TENANTS', raising=False)
    asyncio.run(exercise())


def test_tiktok_proof_is_generation_specific(monkeypatch):
    import tenant_external_dialog_route as remote
    route = dict(ROUTE, provider='tiktok', lead_id=0)
    verify = AsyncMock(side_effect=[{'source_revision':'old'}, {'source_revision':'new'}])
    monkeypatch.setattr(remote, 'verify', verify)

    async def exercise():
        assert await access.tiktok_confirmation(PROFILE, route) != await access.tiktok_confirmation(PROFILE, route)
    asyncio.run(exercise())
    assert all(call.kwargs == {'timeout':1.5} for call in verify.await_args_list)
