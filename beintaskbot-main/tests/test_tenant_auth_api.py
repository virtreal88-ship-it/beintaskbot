import json
from dataclasses import replace
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from tenant_auth_api import AuthApiContext, handlers, telegram_display_name


class PlatformError(Exception):
    pass


class Request:
    def __init__(self, body=None, *, origin="https://crm.pro.az", cookies=None, query_string=""):
        self.body = body
        self.headers = {"Origin": origin} if origin is not None else {}
        self.cookies = cookies or {}
        self.query_string = query_string
        self.remote = "127.0.0.1"

    async def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


def payload(response):
    return json.loads(response.body)


class TenantAuthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.profile = {"tenant_id": "company-a", "telegram_id": 7, "role": "owner", "workflow": {"private": True}}
        self.member = Mock(return_value=self.profile)
        self.identity = Mock(return_value=7)
        self.tenants = Mock(return_value=[{"id": "company-a", "name": "Acme", "role": "owner", "status": "active"}])
        self.create = Mock(return_value={"id": "company-new", "name": "New", "status": "onboarding"})
        self.integrations = Mock(return_value=[{"provider": "kommo"}])
        self.members = Mock(return_value=[{"telegram_id": 7}])
        self.cleanup = Mock()
        self.log = Mock()
        self.temp = tempfile.TemporaryDirectory()
        self.context = AuthApiContext(
            member=self.member, telegram_identity=self.identity,
            issue_session=lambda tenant_id, chat_id, **_kwargs: f"{tenant_id}:{chat_id}",
            tenants_for_user=self.tenants, create_tenant=self.create,
            list_integrations=self.integrations, list_members=self.members,
            capabilities=lambda profile: {"role": profile["role"]},
            disable_browser_push=self.cleanup, role_permissions={"owner": ["all"]},
            platform_error=PlatformError, origin="https://crm.pro.az",
            cookie_name="tenant_session", cookie_ttl=3600,
            base_dir=self.temp.name, logger=self.log,
        )
        self.api = handlers(self.context)

    def tearDown(self):
        self.temp.cleanup()

    async def test_confirmation_page_does_not_cache_or_forward_token_url(self):
        Path(self.temp.name, 'auth-confirm.html').write_text('confirmation', encoding='utf-8')
        response = self.api['confirm_page'](Request())
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')

    async def test_register_reuses_draft_and_preserves_cookie_contract(self):
        self.tenants.return_value = [{"id": "draft", "name": "Draft", "role": "owner", "status": "onboarding"}]
        response = await self.api["register"](Request({"telegram": {"first_name": "Rüfət"}}))
        self.assertEqual(response.status, 200)
        self.create.assert_not_called()
        self.assertEqual(payload(response)["tenant"]["id"], "draft")
        cookie = response.cookies["tenant_session"]
        self.assertEqual(cookie.value, "draft:7")
        self.assertEqual(cookie["max-age"], "3600")
        self.assertEqual(cookie["secure"], True)
        self.assertEqual(cookie["httponly"], True)
        self.assertEqual(cookie["samesite"], "Lax")

    async def test_register_creates_tenant_and_rejects_unverified_identity(self):
        self.tenants.return_value = []
        response = await self.api["register"](Request({"company_name": "A", "telegram": {"first_name": "Nizami", "last_name": "Qasımov"}}))
        self.assertEqual(response.status, 200)
        self.create.assert_called_once_with(name="A", industry="", owner_telegram_id=7, owner_name="Nizami Qasımov")
        self.identity.return_value = None
        response = await self.api["register"](Request({"telegram": {}}))
        self.assertEqual(response.status, 401)

    async def test_register_does_not_leak_unexpected_storage_error(self):
        self.tenants.side_effect = RuntimeError("database-password")
        response = await self.api["register"](Request({"telegram": {}}))
        self.assertEqual(response.status, 500)
        self.assertNotIn("database-password", response.text)
        self.log.exception.assert_called_once()

    async def test_login_selects_company_and_checks_requested_membership(self):
        self.tenants.return_value = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]
        response = await self.api["login"](Request({"telegram": {}}))
        self.assertTrue(payload(response)["select_company"])
        self.assertNotIn("tenant_session", response.cookies)
        response = await self.api["login"](Request({"telegram": {}, "tenant_id": "missing"}))
        self.assertEqual(response.status, 403)
        response = await self.api["login"](Request({"telegram": {}, "tenant_id": "b"}))
        self.assertEqual(payload(response)["redirect"], "/setup")

    async def test_login_active_and_onboarding_destinations(self):
        response = await self.api["login"](Request({"telegram": {}}))
        self.assertEqual(payload(response)["redirect"], "/app")
        self.tenants.return_value[0]["status"] = "onboarding"
        response = await self.api["login"](Request({"telegram": {}}))
        self.assertEqual(payload(response)["redirect"], "/setup")

    async def test_existing_email_user_accepts_invite_during_login(self):
        email_auth = SimpleNamespace(login=Mock(return_value={"actor_id": 123, "tenant_id": "company-a",
                                                            "_credential_fingerprint": "a" * 64}))
        accept_invite = Mock(return_value={"tenant_id": "company-b", "tenant_name": "Other"})
        account = Mock(return_value={"email": "person@example.com", "display_name": "Person"})
        companies = Mock(side_effect=[
            [{"id": "company-a", "name": "A"}],
            [{"id": "company-b", "name": "B"}],
        ])
        record_login = Mock()
        context = replace(self.context, email_auth=email_auth, accept_email_invite=accept_invite,
                          account_profile=account, tenants_for_user=companies, record_login=record_login)
        api = handlers(context)
        response = await api["email_login"](Request({"email": "person@example.com", "password": "valid", "invite_token": "once"}))
        self.assertEqual(response.status, 200)
        self.assertTrue(payload(response)["invite_accepted"])
        self.assertIn("company-b:123", response.cookies["tenant_session"].value)
        accept_invite.assert_called_once_with(token="once", actor_id=123, email="person@example.com", display_name="Person",
                                             credential_fingerprint="a" * 64)
        record_login.assert_called_once_with(tenant_id="company-b", actor_id=123)

    async def test_direct_employee_login_requires_password_rotation_then_can_change_it(self):
        email_auth = SimpleNamespace(login=Mock(return_value={"actor_id": 123, "tenant_id": "company-a", "force_password_change": True,
                                                            "_credential_fingerprint": "a" * 64}),
                                     change_password=Mock(return_value={"changed": True}))
        source = {'actor_id': 7, 'tenant_id': 'company-a', 'session_id': 'synthetic-source'}
        api = handlers(replace(self.context, email_auth=email_auth, source_session=lambda _request: source))
        response = await api['email_login'](Request({'email':'developer','password':'temporary-password'}))
        self.assertEqual(payload(response)['redirect'], '/auth/password/change')
        self.assertTrue(payload(response)['password_change_required'])
        self.assertIn('company-a:123', response.cookies['tenant_session'].value)
        response = await api['password_change'](Request({'password':'a-safe-replacement-password'}))
        self.assertEqual(response.status, 200)
        email_auth.change_password.assert_called_once_with(tenant_id='company-a',actor_id=7,
            password='a-safe-replacement-password',source_session=source)

    async def test_password_login_binds_session_to_private_credential_fingerprint(self):
        fingerprint = 'b' * 64
        email_auth = SimpleNamespace(login=Mock(return_value={
            'actor_id': 123, 'tenant_id': 'company-a', '_credential_fingerprint': fingerprint}))
        issue = Mock(return_value='synthetic-cookie')
        api = handlers(replace(self.context, email_auth=email_auth, issue_session=issue))
        response = await api['email_login'](Request({'email': 'employee@isolated.example', 'password': 'synthetic-password'}))
        self.assertEqual(response.status, 200)
        issue.assert_called_once_with('company-a', 123, credential_fingerprint=fingerprint)
        self.assertNotIn(fingerprint, response.text)
        self.assertNotIn('_credential_fingerprint', response.text)

    async def test_password_login_does_not_fall_back_when_credential_proof_is_missing(self):
        email_auth = SimpleNamespace(login=Mock(return_value={'actor_id': 123, 'tenant_id': 'company-a'}))
        issue = Mock()
        api = handlers(replace(self.context, email_auth=email_auth, issue_session=issue))
        response = await api['email_login'](Request({'email': 'employee@isolated.example', 'password': 'synthetic-password'}))
        self.assertEqual(response.status, 400)
        self.assertNotIn('tenant_session', response.cookies)
        issue.assert_not_called()

    async def test_confirmation_and_email_link_bind_new_sessions_without_exposing_proof(self):
        for handler_name, method in (('email_confirm', 'complete_confirmation'), ('email_link_confirm', 'complete_email_link')):
            with self.subTest(handler_name=handler_name):
                fingerprint = 'c' * 64
                email_auth = SimpleNamespace(**{method: Mock(return_value={
                    'actor_id': 123, 'tenant_id': 'company-a', '_credential_fingerprint': fingerprint})})
                issue = Mock(return_value='synthetic-cookie')
                api = handlers(replace(self.context, email_auth=email_auth, issue_session=issue))
                response = await api[handler_name](Request({'token': 'synthetic-token', 'password': 'synthetic-password'}))
                self.assertEqual(response.status, 200)
                issue.assert_called_once_with('company-a', 123, credential_fingerprint=fingerprint)
                self.assertNotIn(fingerprint, response.text)

    async def test_workspace_switch_passes_source_proof_and_does_not_revoke_outside_transaction(self):
        source = {'actor_id': 7, 'tenant_id': 'company-a', 'session_id': 'synthetic-source'}
        issue, revoke = Mock(return_value='synthetic-cookie'), Mock()
        api = handlers(replace(self.context, issue_session=issue, revoke_session=revoke,
                               source_session=lambda _request: source))
        response = await api['switch_workspace'](Request({'tenant_id': 'company-a'}))
        self.assertEqual(response.status, 200)
        issue.assert_called_once_with('company-a', 7, source_session=source, revoke_source=True)
        revoke.assert_not_called()

    async def test_workspace_switch_requires_protected_source_and_rejects_racing_revocation(self):
        issue = Mock(return_value='synthetic-cookie')
        api = handlers(replace(self.context, issue_session=issue))
        response = await api['switch_workspace'](Request({'tenant_id': 'company-a'}))
        self.assertEqual(response.status, 401)
        issue.assert_not_called()
        issue.side_effect = PlatformError('Source session revoked')
        api = handlers(replace(self.context, issue_session=issue,
            source_session=lambda _request: {'actor_id': 7, 'tenant_id': 'company-a', 'session_id': 'source'}))
        response = await api['switch_workspace'](Request({'tenant_id': 'company-a'}))
        self.assertEqual(response.status, 401)
        self.assertNotIn('tenant_session', response.cookies)

    async def test_password_change_requires_same_origin_and_session(self):
        email_auth = SimpleNamespace(change_password=Mock())
        api = handlers(replace(self.context, email_auth=email_auth))
        self.assertEqual((await api['password_change'](Request({'password':'a-safe-replacement-password'},origin='https://elsewhere'))).status,403)
        self.member.return_value=None
        self.assertEqual((await api['password_change'](Request({'password':'a-safe-replacement-password'}))).status,401)
        email_auth.change_password.assert_not_called()

    async def test_password_change_requires_server_source_proof_even_with_a_profile(self):
        email_auth = SimpleNamespace(change_password=Mock())
        api = handlers(replace(self.context, email_auth=email_auth))
        response = await api['password_change'](Request({'password': 'synthetic-new-password',
            'source_session': {'actor_id': 7, 'tenant_id': 'company-a', 'session_id': 'client-forgery'}}))
        self.assertEqual(response.status, 401)
        email_auth.change_password.assert_not_called()

    async def test_password_change_ignores_client_identity_and_source_and_does_not_echo_password(self):
        password = 'synthetic-private-new-password'
        source = {'actor_id': 7, 'tenant_id': 'company-a', 'session_id': 'signed-source'}
        email_auth = SimpleNamespace(change_password=Mock(return_value={'changed': True}))
        api = handlers(replace(self.context, email_auth=email_auth, source_session=lambda _request: source))
        response = await api['password_change'](Request({'password': password,
            'actor_id': 999, 'tenant_id': 'other-company', 'source_session': {'session_id': 'forged'}}))
        self.assertEqual(response.status, 200)
        email_auth.change_password.assert_called_once_with(tenant_id='company-a', actor_id=7,
                                                          password=password, source_session=source)
        self.assertNotIn(password, response.text)
        self.assertNotIn('signed-source', response.text)
        self.log.exception.assert_not_called()

    async def test_password_change_reports_source_revoked_during_request_without_cookie(self):
        source = {'actor_id': 7, 'tenant_id': 'company-a', 'session_id': 'signed-source'}
        email_auth = SimpleNamespace(change_password=Mock(side_effect=PlatformError('Session expired')))
        api = handlers(replace(self.context, email_auth=email_auth, source_session=lambda _request: source))
        response = await api['password_change'](Request({'password': 'synthetic-new-password'}))
        self.assertEqual(response.status, 400)
        self.assertFalse(payload(response)['success'])
        self.assertNotIn('tenant_session', response.cookies)
        self.assertNotIn('synthetic-new-password', response.text)

    async def test_login_denies_unknown_user_and_reports_platform_outage(self):
        self.tenants.return_value = []
        response = await self.api["login"](Request({"telegram": {}}))
        self.assertEqual(response.status, 403)
        self.tenants.side_effect = PlatformError("PostgreSQL müvəqqəti əlçatan deyil.")
        response = await self.api["login"](Request({"telegram": {}}))
        self.assertEqual(response.status, 503)

    async def test_me_hides_workflow_and_lists_members_only_for_owner(self):
        response = await self.api["me"](Request())
        data = payload(response)
        self.assertNotIn("workflow", data["member"])
        self.assertEqual(data["capabilities"], {"role": "owner"})
        self.assertEqual(data["members"], [{"telegram_id": 7}])
        self.profile["role"] = "worker"
        response = await self.api["me"](Request())
        self.assertEqual(payload(response)["members"], [])

    async def test_me_advertises_zernio_roster_only_for_owner_behind_flag(self):
        import os
        from unittest.mock import patch
        from tenant_zernio_roster_api import ENABLED

        roster={"source_id":"00000000-0000-4000-8000-000000000201"}
        with patch("tenant_zernio_roster_api.configured_capability",return_value=roster) as cap:
            with patch.dict(os.environ,{ENABLED:"0"}):
                self.assertNotIn("tiktok_zernio_roster",payload(await self.api["me"](Request()))["capabilities"])
                cap.assert_not_called()
            with patch.dict(os.environ,{ENABLED:"1"}):
                body=payload(await self.api["me"](Request()))
                self.assertEqual(body["capabilities"]["tiktok_zernio_roster"],roster)
                cap.assert_called_once_with(self.profile)
                cap.reset_mock()
                self.profile["role"]="admin"
                self.assertNotIn("tiktok_zernio_roster",payload(await self.api["me"](Request()))["capabilities"])
                cap.assert_not_called()

    async def test_me_fails_closed_only_for_templates_when_readiness_probe_fails(self):
        def unavailable(_profile):
            raise RuntimeError("synthetic schema probe failure")
        api = handlers(replace(self.context, dialog_reply_templates_ready=unavailable))
        response = await api["me"](Request())
        self.assertEqual(response.status, 200)
        self.assertFalse(payload(response)["capabilities"]["dialog_reply_templates"])
        self.assertEqual(payload(response)["members"], [{"telegram_id": 7}])

    async def test_me_uses_employee_manage_capability_not_hardcoded_roles(self):
        self.profile["role"] = "manager"
        context = replace(self.context, capabilities=lambda _profile: {"can_manage_employees": True})
        api = handlers(context)
        response = await api["me"](Request())
        self.assertEqual(payload(response)["members"], [{"telegram_id": 7}])
        self.members.assert_called_with(tenant_id="company-a", owner_id=7)

    async def test_logout_requires_origin_and_cleans_only_tenant_cookies(self):
        response = await self.api["logout"](Request(origin=None, cookies={"tenant_push_device": "device"}))
        self.assertEqual(response.status, 403)
        self.cleanup.assert_not_called()
        response = await self.api["logout"](Request(cookies={"tenant_push_device": "device"}))
        self.cleanup.assert_called_once_with(self.profile, "device")
        self.assertIn("tenant_session", response.cookies)
        self.assertIn("tenant_push_device", response.cookies)
        self.assertNotIn("web_session", response.cookies)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    async def test_logout_cleanup_failure_does_not_destroy_session(self):
        self.cleanup.side_effect = RuntimeError("secret")
        response = await self.api["logout"](Request(cookies={"tenant_push_device": "device"}))
        self.assertEqual(response.status, 503)
        self.assertNotIn("tenant_session", response.cookies)
        self.assertNotIn("secret", response.text)

    async def test_auth_pages_use_fixed_files_and_no_cache(self):
        docs = Path(self.temp.name) / "docs"
        docs.mkdir()
        (docs / "onboarding.html").write_text("onboarding", encoding="utf-8")
        response = self.api["onboarding_page"](Request())
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-cache, max-age=0, must-revalidate")
        response = self.api["app_page"](Request())
        self.assertEqual(response.status, 404)

    async def test_unauthenticated_connect_sso_redirects_to_product_login_and_preserves_request(self):
        self.api = handlers(replace(self.context,sso=object()))
        self.member.return_value = None
        handler = self.api["sso_authorize"]
        with self.assertRaises(Exception) as raised:
            await handler(Request(query_string="client_id=beintaskbot-connect&state=abc123"))
        self.assertEqual(raised.exception.status, 302)
        self.assertEqual(raised.exception.location,
                         "/connector/login?next=%2Fapi%2Fplatform%2Fsso%2Fauthorize%3Fclient_id%3Dbeintaskbot-connect%26state%3Dabc123")

    def test_display_name_is_bounded_and_has_fallback(self):
        self.assertEqual(telegram_display_name({}), "İstifadəçi")
        self.assertEqual(telegram_display_name({"first_name": " A ", "last_name": " B "}), "A B")
        self.assertEqual(len(telegram_display_name({"first_name": "x" * 200})), 120)

    def test_bot_routes_use_extracted_handlers_only(self):
        source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8-sig")
        self.assertIn('tenant_auth_handlers(AuthApiContext(', source)
        for route, handler in (("/api/platform/register", "register"), ("/api/platform/login", "login"),
                               ("/api/platform/logout", "logout"), ("/api/platform/me", "me"),
                               ("/connector/", "connector_page"),
                               ("/connector/login", "auth_page"),
                               ("/app", "app_page")):
            self.assertTrue(any(f'"{route}", auth_api[{quote}{handler}{quote}]' in source for quote in ('"', "'")))
        for legacy in ("handle_platform_register", "handle_platform_login", "handle_platform_logout",
                       "handle_platform_me", "serve_platform_onboarding", "redirect_platform_app"):
            self.assertNotIn(f"def {legacy}", source)


if __name__ == "__main__":
    unittest.main()
