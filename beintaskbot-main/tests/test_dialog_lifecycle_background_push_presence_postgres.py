"""Use only signed synthetic CRM sessions and a disposable localhost database."""
import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from logging import getLogger
from types import SimpleNamespace
from unittest.mock import Mock
import uuid

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet
from psycopg.types.json import Jsonb
import pytest

import tenant_account_store as accounts
from tenant_auth_api import AuthApiContext, handlers
import tenant_browser_notice
from tenant_browser_session import COOKIE_NAME, TTL_SECONDS, TenantBrowserSession
import tenant_connect_transport as transport
import tenant_crm_notice_outbox as outbox
import tenant_dialog_presence as presence
from tenant_employee_work_status_api import handler as work_status
import tenant_member_store as members
from tenant_platform_core import TenantPlatformError
import tenant_push
from tenant_push_api import browser_notice_handler
from tenant_push_binding import BINDING_COOKIE, audience_key
from tenant_push_payload import payload_for
from tenant_policy import ROLE_PERMISSIONS
from test_connect_channel_multiprocess import database
from test_tenant_support_inbox import A, B, CA, db
from test_company_employees_navigation_postgres import staff

ORIGIN = "https://synthetic-background-push.test"
LOG = getLogger(__name__)
NOTICE = "/api/platform/push/notice"
WORK = "/api/platform/ai/profile/availability"
LOGIN = "/api/platform/auth/email/login"
LOGOUT = "/api/platform/logout"
SYNTHETIC_SECRET = "local test webhook"
USER = 32


def _auth(staff, email_auth=None):
    session = staff["session"]
    return handlers(AuthApiContext(
        member=session.profile, telegram_identity=Mock(return_value=None), issue_session=session.issue,
        tenants_for_user=members.tenants_for_user, create_tenant=members.create_tenant,
        list_integrations=Mock(return_value=[]), list_members=members.list_members,
        capabilities=Mock(return_value={}), disable_browser_push=tenant_push.disable_browser_device,
        role_permissions=ROLE_PERMISSIONS, platform_error=TenantPlatformError, origin=ORIGIN,
        cookie_name=COOKIE_NAME, cookie_ttl=TTL_SECONDS, base_dir=".", logger=LOG,
        email_auth=email_auth, signed_session=session.signed_source, logout_browser=accounts.logout_browser,
        push_binding=session.push_binding))


def _headers(cookie=None, device=None, binding=None):
    values = {"Origin": ORIGIN}
    cookies = {COOKIE_NAME: cookie, "tenant_push_device": device, BINDING_COOKIE: binding}
    values["Cookie"] = "; ".join(f"{name}={value}" for name, value in cookies.items() if value)
    return values


def _work(staff, tenant=A, actor=USER):
    return presence.get_status(members.member(tenant, actor), profile_only=True)["status"]


def _binding(conn, device, actor, tenant=A):
    conn.execute("""INSERT INTO saas_push_devices(endpoint_hash,owner_telegram_id,subscription)
        VALUES(%s,%s,%s)""", (device, actor, b"synthetic closed provider boundary"))
    conn.execute("""INSERT INTO saas_member_push_devices(tenant_id,telegram_id,endpoint_hash)
        VALUES(%s,%s,%s)""", (tenant, actor, device))


@pytest.mark.asyncio
async def test_logout_commits_offline_and_fences_delayed_write_then_email_login_restores(staff, monkeypatch):
    session = staff["session"]
    monkeypatch.setenv(presence.STATUS_ENABLED_ENV, "true")
    fingerprint = "a" * 64
    with staff["factory"]() as conn, conn.cursor() as cur:
        presence.provision_status_schema(cur)
        _binding(conn, "a"*64, USER)
        _binding(conn, "b"*64, USER)
    monkeypatch.setattr(accounts, "_lock_verified_credential", lambda cur, actor, proof: (
        None if (actor, proof) == (USER, fingerprint) else pytest.fail("wrong synthetic credential proof")))
    email = SimpleNamespace(login=Mock(return_value={
        "tenant_id": A, "actor_id": USER, "_credential_fingerprint": fingerprint}))
    api = _auth(staff, email)
    first, owner = session.issue(A, USER), session.issue(A, 11)
    observer = web.Application()
    observer.router.add_post(LOGOUT, api["logout"])
    observer.router.add_post(LOGIN, api["email_login"])
    # Model a request that already got its current member profile, then was
    # delayed until the logout transaction committed.
    checked = asyncio.Event()
    release = asyncio.Event()
    from tenant_employee_work_status_api import session_io
    original_run = session_io.run
    profile_reader = session.profile

    async def delayed_run(operation, *args, **kwargs):
        if operation is profile_reader:
            result = await original_run(operation, *args, **kwargs)
            checked.set()
            await release.wait()
            return result
        return await original_run(operation, *args, **kwargs)

    monkeypatch.setattr(session_io, "run", delayed_run)
    observer.router.add_post(WORK, work_status(profile_reader, ORIGIN, LOG, signed_session=session.signed_source))
    async with TestClient(TestServer(observer)) as http:
        request = asyncio.create_task(http.post(WORK, headers=_headers(first),
            json={"expected_tenant_id": A, "expected_user_id": str(USER), "status":"online"}))
        await asyncio.wait_for(checked.wait(), 5)
        response = await http.post(LOGOUT, headers=_headers(first, "a"*64), json={})
        assert response.status == 200
        assert session.profile(SimpleNamespace(cookies={COOKIE_NAME: owner}))["telegram_id"] == 11
        assert _work(staff) == "offline"
        with staff["factory"]() as conn:
            assert conn.execute("""SELECT endpoint_hash,active FROM saas_member_push_devices
                WHERE telegram_id=%s ORDER BY endpoint_hash""", (USER,)).fetchall() == [
                {"endpoint_hash":"a"*64,"active":False}, {"endpoint_hash":"b"*64,"active":True}]
        release.set()
        assert (await request).status == 403
        assert _work(staff) == "offline"

        response = await http.post(LOGIN, headers={"Origin": ORIGIN},
                                   json={"email":"fixture@example.test","password":"synthetic-only"})
        assert response.status == 200
        assert response.cookies[COOKIE_NAME].value != first
        assert _work(staff) == "online"
        # Closing a browser tab does not run a server status effect.
        new_cookie = response.cookies[COOKIE_NAME].value
        assert session.profile(SimpleNamespace(cookies={COOKIE_NAME:new_cookie}))
    assert _work(staff) == "online"


@pytest.mark.asyncio
async def test_successful_account_switch_detaches_only_old_browser_even_after_login_timeout(staff, monkeypatch):
    session = staff["session"]
    device, other = "7"*64, "8"*64
    first = session.issue(A, USER)
    source = session.signed_source(SimpleNamespace(cookies={COOKIE_NAME: first}))
    binding = session.issue_push_binding(source, device)
    with staff["factory"]() as conn:
        _binding(conn, device, USER)
        _binding(conn, other, USER)
        conn.execute("UPDATE saas_tenant_browser_sessions SET expires_at=now() WHERE id=%s", (source["session_id"],))
    monkeypatch.setattr(accounts, "_lock_verified_credential", lambda *args: None)
    email = SimpleNamespace(login=Mock(return_value={"tenant_id": A, "actor_id": 41,
                                                    "_credential_fingerprint": "a"*64}))
    app = web.Application()
    app.router.add_post(LOGIN, _auth(staff, email)["email_login"])
    async with TestClient(TestServer(app)) as http:
        response = await http.post(LOGIN, headers=_headers(device=device,binding=binding),
                                   json={"email":"account2@example.test","password":"synthetic-only"})
        assert response.status == 200
        assert response.headers["X-CRM-Push-Reset"] == "1"
        assert response.cookies[BINDING_COOKIE].value == ""
        assert response.cookies["tenant_push_device"].value == ""
        current = response.cookies[COOKIE_NAME].value
        assert session.profile(SimpleNamespace(cookies={COOKIE_NAME:current}))["telegram_id"] == 41
    with staff["factory"]() as conn:
        rows = conn.execute("""SELECT endpoint_hash,active FROM saas_member_push_devices
            WHERE endpoint_hash=ANY(%s) ORDER BY endpoint_hash""", ([device, other],)).fetchall()
    assert rows == [{"endpoint_hash":device,"active":False}, {"endpoint_hash":other,"active":True}]

@pytest.mark.asyncio
async def test_saved_incoming_selects_only_current_workers_and_resolves_push_and_fallback(staff, monkeypatch):
    session = staff["session"]
    for module in (transport, outbox, tenant_browser_notice):
        monkeypatch.setattr(module, "_connect", staff["factory"])
    from tenant_crm_notice_store import incoming_route
    from tenant_crm_notice_schema import ensure_schema
    key = Fernet.generate_key()
    monkeypatch.setenv("TENANT_ENCRYPTION_KEY", key.decode())
    monkeypatch.setenv("AI_AGENTS_ENABLED", "false")
    monkeypatch.setenv("BEINTASKBOT_UNIFIED_WHATSAPP_PROJECTION", "0")
    from tenant_platform_core import _fernet
    secret = _fernet().encrypt(json.dumps({"api_key":"test only","webhook_secret":SYNTHETIC_SECRET}).encode())
    with staff["factory"]() as conn:
        ensure_schema(conn)
        conn.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets)
            VALUES(%s,'connect','connected',%s)""", (A, secret))
        conn.execute("UPDATE saas_tenant_members SET permissions=%s WHERE tenant_id=%s AND telegram_id=%s",
                     (Jsonb(["dialogs"]), A, USER))
        conn.execute("UPDATE saas_tenant_members SET permissions=%s WHERE tenant_id=%s AND telegram_id=33",
                     (Jsonb(["dialogs:view"]), A))
        prefs = {str(actor): {"notifications":{"incoming_message":{"push":True}}} for actor in (USER,33,42)}
        for tenant in (A,B):
            conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
                VALUES(%s,'members',%s,11)""", (tenant, Jsonb(prefs)))
        _binding(conn, "d"*64, USER)
        _binding(conn, "e"*64, 33)
        _binding(conn, "f"*64, 42, B)
    async def ingest(age=0):
        event_id = str(uuid.uuid4())
        ext = str(uuid.uuid4())
        event = {"id":event_id,"type":"message.inbound.received",
                 "occurred_at":(datetime.now(timezone.utc)-timedelta(seconds=age)).isoformat(),
                 "data":{"id":ext,"channelId":CA,"conversationId":"client","type":"text",
                         "fromMe":False,"text":"private fixture text +999000000"}}
        raw = json.dumps(event).encode()
        signature = "sha256=" + hmac.new(SYNTHETIC_SECRET.encode(), raw, hashlib.sha256).hexdigest()
        assert await asyncio.to_thread(transport.ingest, raw, signature, event)
        return raw, signature, event, "connect:"+ext

    _, _, _, old = await ingest(3600)
    raw, signature, event, external = await ingest()
    await asyncio.to_thread(transport.ingest, raw, signature, event)
    with staff["factory"]() as conn:
        saved = conn.execute("SELECT id FROM saas_crm_messages WHERE tenant_id=%s AND external_id=%s",
                             (A, external)).fetchone()
        assert saved
        assert conn.execute("SELECT count(*) AS n FROM saas_crm_notice_events WHERE source_key=%s",
                            (old,)).fetchone()["n"] == 0
        recipients = conn.execute("SELECT recipient_id,channel FROM saas_crm_notice_deliveries").fetchall()
        assert recipients == [{"recipient_id":USER,"channel":"push"}]
    item = outbox.claim("push")
    assert item["send"] and item["notification_id"] == str(saved["id"])
    assert outbox.dispatch_guarded(item, lambda: True) is True
    payload = payload_for("incoming_message", notification_id=item["notification_id"])
    assert "private fixture" not in str(payload) and "+999" not in str(payload)

    cookie, foreign = session.issue(A, USER), session.issue(B, 42)
    app = web.Application()
    app.router.add_post(NOTICE, browser_notice_handler(session.profile, ORIGIN, LOG,
                                                     signed_session=session.signed_source,
                                                     push_binding=session.push_binding))
    async with TestClient(TestServer(app)) as http:
        proof = {"message_id":item["notification_id"],"audience":audience_key(A,USER,"d"*64)}
        sid = session.signed_source(SimpleNamespace(cookies={COOKIE_NAME: cookie}))
        binding = session.issue_push_binding(sid, "d"*64)
        current = _headers(cookie, "d"*64, binding)
        background = _headers(device="d"*64, binding=binding)
        fallback = {"message_id":item["notification_id"],"scope":A+":"+str(USER)}
        for header, payload in ((current, proof), (background, proof), (_headers(cookie), fallback)):
            response = await http.post(NOTICE, headers=header, json=payload)
            assert (await response.json())["notice"] == {"scope": fallback["scope"]}
        response = await http.post(NOTICE, headers=current, json={**fallback, "click": True})
        route = (await response.json())["notice"]["url"]
        assert "/app?view=dialogs&open_dialog=1&provider=connect" in route
        assert "private fixture" not in route
        assert (await (await http.post(NOTICE,headers=background,json={**fallback,"click":True})).json())["notice"] is None
        assert (await (await http.post(NOTICE,headers=_headers(foreign,"f"*64),json=proof)).json())["notice"] is None
        outbox.finish(item,"expired")
        assert (await (await http.post(NOTICE,headers=background,json=proof)).json())["notice"] is None
        assert (await (await http.post(NOTICE,headers=_headers(cookie),json=fallback)).json())["notice"]
        accounts.logout_browser(source_session=session.signed_source(SimpleNamespace(
            cookies={COOKIE_NAME:cookie})), device_id="d"*64)
        assert (await (await http.post(NOTICE,headers=current,json={**fallback,"click":True})).json())["notice"] is None
