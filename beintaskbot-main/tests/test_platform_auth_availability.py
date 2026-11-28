import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from tenant_auth_api import AuthApiContext, handlers
from tenant_browser_session import COOKIE_NAME
from worker_crm_capacity import CapacityUnavailable
from worker_platform_auth_alerts import PlatformAuthWitness, install_witness

ORIGIN = "https://crm.pro.az"
SECRET_EMAIL = "private@example.test"
SECRET_PASSWORD = "synthetic-password"
TENANT_A = "tenant-secret-a"
TENANT_B = "tenant-secret-b"


class Request:
    def __init__(self, body=None, *, method="POST", origin=ORIGIN, cookies=None):
        self.body = body
        self.method = method
        self.headers = {"Origin": origin, "Content-Type": "application/json"}
        self.cookies = cookies or {}
        self.query_string = ""
        self.remote = "127.0.0.1"

    async def json(self):
        return self.body


class PlatformError(Exception):
    pass


class PlatformAuthAvailabilityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.sender = Mock(return_value=True)
        self.logger = Mock()
        self.witness = PlatformAuthWitness(
            token="test-token-never-used",
            recipient_id=123,
            origin=ORIGIN,
            cookie_name=COOKIE_NAME,
            logger=self.logger,
            sender=self.sender,
        )
        install_witness(self.witness)
        self.email_auth = SimpleNamespace(login=Mock())
        self.context = AuthApiContext(
            member=Mock(return_value={"tenant_id": TENANT_A, "telegram_id": 7, "role": "owner"}),
            telegram_identity=Mock(return_value=7),
            issue_session=lambda tenant_id, actor_id, **_kwargs: "synthetic-session",
            tenants_for_user=Mock(return_value=[{"id": TENANT_A, "name": "A"}]),
            create_tenant=Mock(return_value={"id": TENANT_A, "name": "A"}),
            list_integrations=Mock(return_value=[]),
            list_members=Mock(return_value=[]),
            capabilities=Mock(return_value={}),
            disable_browser_push=Mock(),
            role_permissions={},
            platform_error=PlatformError,
            origin=ORIGIN,
            cookie_name=COOKIE_NAME,
            cookie_ttl=3600,
            base_dir=self.temp.name,
            logger=self.logger,
            email_auth=self.email_auth,
        )
        self.api = handlers(self.context)

    def tearDown(self):
        install_witness(None)
        self.temp.cleanup()

    async def test_real_login_and_me_handlers_alert_dedupe_and_same_route_recovery(self):
        # Two bounded-pool failures plus an unexpected server exception on the
        # actual wrapped login handler produce one global incident, with no DB
        # call added by the witness.
        async def capacity_failure(*_args, **_kwargs):
            raise CapacityUnavailable()

        request_data = {"email": SECRET_EMAIL, "password": SECRET_PASSWORD}
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=capacity_failure)):
            first = await self.api["email_login"](Request(request_data))
            second = await self.api["email_login"](Request(request_data))
        self.assertEqual([first.status, second.status], [503, 503])

        async def server_failure(*_args, **_kwargs):
            raise RuntimeError("synthetic private backend detail")

        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=server_failure)):
            with self.assertRaisesRegex(RuntimeError, "synthetic private backend detail"):
                await self.api["email_login"](Request(request_data))

        # A fourth failure in the same incident is deduplicated.
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=capacity_failure)):
            fourth = await self.api["email_login"](Request(request_data))
        self.assertEqual(fourth.status, 503)
        self.witness.drain_pending_for_test()
        self.sender.assert_called_once()
        alert = self.sender.call_args.args[0]
        self.assertIn("не менее 3 серверных отказов", alert)
        self.assertIn("https://crm.pro.az/login", alert)
        for private_value in (SECRET_EMAIL, SECRET_PASSWORD, TENANT_A, TENANT_B,
                              "synthetic private backend detail", "synthetic-session"):
            self.assertNotIn(private_value, alert)

        # Anonymous /me and non-browser login requests are excluded, even if
        # the handler returns a capacity 503.
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=capacity_failure)):
            anonymous_me = await self.api["me"](Request(method="GET", cookies={}))
            external_login = await self.api["email_login"](
                Request(request_data, origin="https://untrusted.example"))
        self.assertEqual(anonymous_me.status, 503)
        self.assertEqual(external_login.status, 503)

        # /health and /me's anonymous 401 are not proof of login recovery.
        self.witness.observe_response("health", Request(method="GET"), 200)
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(return_value=None)):
            unauthorized_me = await self.api["me"](
                Request(method="GET", cookies={COOKIE_NAME: "expired-synthetic-cookie"}))
        self.assertEqual(unauthorized_me.status, 401)
        self.witness.drain_pending_for_test()
        self.sender.assert_called_once()

        # A real successful response on the failed login action confirms
        # recovery; no session, customer, or credential value is retained.
        async def successful_run(fn, *_args, **_kwargs):
            if fn is self.email_auth.login:
                return {"tenant_id": TENANT_A, "actor_id": 7, "_credential_fingerprint": "a" * 64}
            if fn is self.context.tenants_for_user:
                return [{"id": TENANT_A, "name": "A"}]
            if fn is self.context.issue_session:
                return "synthetic-session"
            raise AssertionError("unexpected synthetic function")

        async def chooser_run(fn, *_args, **_kwargs):
            if fn is self.email_auth.login:
                return {"tenant_id": TENANT_A, "actor_id": 7, "_credential_fingerprint": "a" * 64}
            if fn is self.context.tenants_for_user:
                return [{"id": TENANT_A, "name": "A"}, {"id": TENANT_B, "name": "B"}]
            raise AssertionError("unexpected chooser function")

        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=chooser_run)):
            chooser = await self.api["email_login"](Request(request_data))
        self.assertEqual(chooser.status, 200)
        self.assertTrue(json.loads(chooser.text)["select_company"])
        self.witness.drain_pending_for_test()
        self.sender.assert_called_once()  # chooser did not issue a session cookie

        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=successful_run)):
            recovered = await self.api["email_login"](Request(request_data))
        self.assertEqual(recovered.status, 200)
        self.assertIn(COOKIE_NAME, recovered.cookies)
        self.witness.drain_pending_for_test()
        self.assertEqual(self.sender.call_count, 2)
        self.assertIn("Восстановление входа в CRM", self.sender.call_args.args[0])

        # Expected bad credentials (401) and tenant authorization (403) do not
        # start a second incident.
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(return_value=None)):
            bad_password = await self.api["email_login"](Request(request_data))
        self.assertEqual(bad_password.status, 401)
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=[
            {"tenant_id": TENANT_A, "actor_id": 7, "_credential_fingerprint": "a" * 64}, [{"id": TENANT_A, "name": "A"}]
        ])):
            forbidden = await self.api["email_login"](
                Request({**request_data, "tenant_id": TENANT_B}))
        self.assertEqual(forbidden.status, 403)
        self.witness.drain_pending_for_test()
        self.assertEqual(self.sender.call_count, 2)


    async def test_authenticated_me_failure_and_route_specific_recovery(self):
        async def capacity_failure(*_args, **_kwargs):
            raise CapacityUnavailable()

        cookies = {COOKIE_NAME: "synthetic-session-cookie"}
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=capacity_failure)):
            responses = [await self.api["me"](Request(method="GET", cookies=cookies))
                         for _ in range(3)]
        self.assertEqual([response.status for response in responses], [503, 503, 503])
        self.witness.drain_pending_for_test()
        self.sender.assert_called_once()
        self.assertIn("Сбой входа/сессии CRM", self.sender.call_args.args[0])

        profile = {"tenant_id": TENANT_A, "telegram_id": 7, "role": "employee", "active": False, "tenant_status": "inactive"}
        async def successful_me(fn, *_args, **_kwargs):
            if fn is self.context.member:
                return profile
            if fn is self.context.list_integrations:
                return []
            if fn is self.context.tenants_for_user:
                return []
            if fn is self.context.list_members:
                return []
            if fn is self.context.capabilities:
                return {}
            raise AssertionError("unexpected synthetic function")

        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=successful_me)):
            recovered = await self.api["me"](Request(method="GET", cookies=cookies))
        self.assertEqual(recovered.status, 200)
        self.witness.drain_pending_for_test()
        self.assertEqual(self.sender.call_count, 2)
        self.assertIn("Восстановление входа в CRM", self.sender.call_args.args[0])
        self.assertNotIn(TENANT_A, self.sender.call_args.args[0])


    async def test_failed_telegram_alert_does_not_emit_recovery(self):
        self.witness.sender = Mock(return_value=False)

        async def capacity_failure(*_args, **_kwargs):
            raise CapacityUnavailable()

        request_data = {"email": SECRET_EMAIL, "password": SECRET_PASSWORD}
        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=capacity_failure)):
            for _ in range(3):
                response = await self.api["email_login"](Request(request_data))
                self.assertEqual(response.status, 503)
        self.witness.drain_pending_for_test()
        self.witness.sender.assert_called_once()

        async def successful_run(fn, *_args, **_kwargs):
            if fn is self.email_auth.login:
                return {"tenant_id": TENANT_A, "actor_id": 7, "_credential_fingerprint": "a" * 64}
            if fn is self.context.tenants_for_user:
                return [{"id": TENANT_A, "name": "A"}]
            if fn is self.context.issue_session:
                return "synthetic-session"
            raise AssertionError("unexpected synthetic function")

        with patch("tenant_auth_api.session_io.run", new=AsyncMock(side_effect=successful_run)):
            response = await self.api["email_login"](Request(request_data))
        self.assertEqual(response.status, 200)
        self.assertIn(COOKIE_NAME, response.cookies)
        self.witness.drain_pending_for_test()
        self.witness.sender.assert_called_once()

    def test_telegram_http_200_without_api_ack_is_delivery_failure(self):
        response = SimpleNamespace(status_code=200, json=lambda: {"ok": False})
        witness = PlatformAuthWitness(
            token="synthetic-token",
            recipient_id=123,
            origin=ORIGIN,
            cookie_name=COOKIE_NAME,
            logger=Mock(),
        )
        with patch("worker_platform_auth_alerts.requests.post", return_value=response) as post:
            self.assertFalse(witness._send(False, __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc)))
        post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
