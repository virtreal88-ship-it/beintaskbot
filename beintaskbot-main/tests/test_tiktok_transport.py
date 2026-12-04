"""The shipped owner card and operator list drive the production transport with TikTok traffic intercepted."""
import asyncio
import json
import logging
import os
import re
import sys
import tempfile
import time
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, unused_port
from playwright.async_api import async_playwright

from tenant_dialog_integrity_browser import BOOT
from tenant_tiktok_api import handler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent / "services/tiktok-gateway"))
from browser_slot import open_browser
from journal import Journal
from profiles import ProfileVault
from private_api import application
from railway_runtime import INBOX, PASSWORD_LOGIN, PairingPostponed, RailwayBrowser, configured_application, inbox_identity

INBOX_HTML = """<a data-e2e="nav-profile" href="/@owner">Owner</a>
<button data-e2e="dm-new-conversation-item" aria-selected="true" data-conv-id="peer-id"><i data-e2e="dm-new-conversation-nickname">Pilot Peer</i></button>
<section role="log" data-e2e="dm-new-message-list"></section>
<div role="textbox" contenteditable="true"></div><button aria-label="Send" onclick="submitMessage()">Send</button>
<script>
const log=document.querySelector('section');
function append(id,sender,body){
  const row=document.createElement('div');row.dataset.e2e='dm-new-chat-item';
  const link=document.createElement('a');link.href='/@'+sender;
  const span=document.createElement('span');span.dataset.e2e='dm-new-message-text';span.textContent=body;
  const marker=document.createElement('i');marker.id='more-action-icon-msg-'+id;
  row.append(link,span,marker);log.append(row);
}
append(51,'peer','Same');append(52,'peer','Same');
async function submitMessage(){
  const editor=document.querySelector('[contenteditable]');
  const body=editor.innerText;
  const result=await fetch('/fixture-delivery',{method:'POST',body});
  editor.textContent='';
  append((await result.json()).id,'owner',body);
}
</script>"""

SUITE_MENU = """<div class="tiktok-sdk-menu-wrapper"><div class="tiktok-sdk-icon-wrap avatar">
<div class="tiktok-sdk-tiktok-header-avatar" style="width:40px;height:40px">Avatar</div>
<div class="header-setting-wrap" hidden><a class="option profile" href="https://www.tiktok.com/@owner">Смотреть профиль</a></div>
</div></div><a id="web_message_tab" class="active">Messages</a><a id="web_comment_tab">Comments</a>
<script>document.querySelector('.tiktok-sdk-tiktok-header-avatar').addEventListener('click',()=>{
  document.querySelector('.header-setting-wrap').hidden=false;
});</script>"""


async def open_tiktok_card(page, origin):
    await page.goto(origin + "/app?view=integrations")
    await page.evaluate("""() => {
        window.tenantI18n={language:'ru'};
        window.tenantViewDemand={watch:e=>{if(e.view==='integrations')e.activate()},
            integrationCard:()=>null,rememberIntegrationCard(){},clearIntegrationSecrets(){}};
    }""")
    for asset in ("tenant-tiktok-dialogs.js", "tenant-chakra-ui.js"):
        await page.add_script_tag(path=str(ROOT / "docs" / asset), type="module" if "chakra" in asset else "text/javascript")
    await page.locator(".chakra-card__root").filter(has_text="Переписка в разделе").get_by_role("button").click()


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_only_when_click_was_never_attempted(self):
        from unittest.mock import Mock
        runtime=object.__new__(RailwayBrowser)
        runtime.journal=Mock()
        for attempted in (False,True):
            job={"kind":"send"}
            async def broken(command):
                if attempted:
                    command["_click_attempted"]=True
                raise TimeoutError()
            runtime._run=broken
            with self.assertRaises(TimeoutError):
                await runtime.run(job)
            if attempted:
                runtime.journal.cancel_before_dispatch.assert_not_called()
            else:
                runtime.journal.cancel_before_dispatch.assert_called_once_with(job)
            runtime.journal.reset_mock()

    async def test_service_entrypoint_installs_fresh_worker_grant_check(self):
        import base64
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(TIKTOK_PILOT_TENANT_ID=str(uuid4()),TIKTOK_PILOT_ACCOUNT_ID=str(uuid4()),
                     TIKTOK_GATEWAY_JOURNAL=str(Path(tmp)/'j'),TIKTOK_GATEWAY_TOKEN='x'*48,
                     TIKTOK_SCRATCH=str(Path(tmp)/'scratch'),TIKTOK_AUTOMATION_APPROVED='1',
                     TIKTOK_PROFILE_KEY=base64.b64encode(os.urandom(32)).decode(),
                     TIKTOK_TEST_PEER='peer',TIKTOK_PILOT_HANDLE='owner')
            with patch('railway_runtime.RailwayBrowser',autospec=True) as browser:
                configured_application(env)
            self.assertTrue(callable(browser.call_args.kwargs['dispatch_access']))

    async def test_catalog_visible_without_private_pilot_access(self):
        origin = "http://crm.test"
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="chrome")
            try:
                for role, capability in (("employee", False), ("admin", False), ("owner", False), ("employee", True)):
                    with self.subTest(role=role, capability=capability):
                        page = await browser.new_page()
                        private_requests = []
                        profile = {"member": {"role": role, "active": True, "tenant_id": str(uuid4()), "telegram_id": 77},
                                   "capabilities": {"tiktok_gateway": capability},
                                   "integrations": [{"provider": "local", "management_actions": {"view": True}}]}

                        async def surface(route):
                            url = route.request.url
                            if url == origin + "/app?view=integrations":
                                return await route.fulfill(content_type="text/html", body='<div class="active" id="view-integrations"><div id="chakra-integrations-root"></div></div>')
                            if url == origin + "/api/platform/me":
                                return await route.fulfill(json={"success": True, **profile})
                            if "/integrations/tiktok/" in url:
                                private_requests.append(url)
                            await route.abort()

                        await page.route("**/*", surface)
                        try:
                            await open_tiktok_card(page, origin)
                            dialog = page.get_by_role("dialog")
                            await dialog.get_by_text("Подключение TikTok доступно", exact=False).wait_for()
                            self.assertEqual(await dialog.locator("[data-tiktok-connection], img[alt*=QR]").count(), 0)
                            self.assertEqual(private_requests, [])
                        finally:
                            await page.close()
            finally:
                await browser.close()

    async def test_owner_card_offers_server_login_without_qr(self):
        origin = "https://crm.test"
        profile = {"member":{"role":"owner","active":True,"tenant_id":str(uuid4()),"telegram_id":77},
                   "capabilities":{"tiktok_gateway":True},
                   "integrations":[{"provider":"local","management_actions":{"view":True}}]}
        state = {"state":"login_required","server_sign_in":True}

        async def surface(route):
            url = route.request.url
            if url == origin + "/app?view=integrations":
                return await route.fulfill(content_type="text/html",body='<div id="view-integrations" class="active"><div id="chakra-integrations-root"></div></div>')
            if url == origin + "/api/platform/me":
                return await route.fulfill(json={"success":True,**profile})
            if url.startswith(origin + "/api/platform/integrations/tiktok/dialogs?"):
                if route.request.method == "POST" and route.request.post_data_json == {"action":"connect"}:
                    state.update(state="confirming",owner_window=True,window_remaining_ms=60_000,
                                 last_pairing={"site_event":"server_sign_in"})
                if route.request.method == "POST" and route.request.post_data_json == {"action":"window"}:
                    return await route.fulfill(json={"window_key":"test-only"})
                return await route.fulfill(json=state)
            return await route.abort()

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="chrome")
            try:
                page = await browser.new_page(viewport={"width":390,"height":844})
                await page.route("**/*",surface)
                await open_tiktok_card(page,origin)
                dialog = page.get_by_role("dialog")
                await dialog.get_by_role("button",name="Войти в серверном браузере").click(timeout=10_000)
                await dialog.get_by_role("button",name="Открыть окно входа").click(timeout=10_000)
                await dialog.get_by_role("link",name="Открыть серверный браузер TikTok").wait_for(timeout=10_000)
                self.assertEqual(await dialog.locator('img[alt*="QR"]').count(),0)
                state.update(state="connected",owner_window=False)
                await dialog.get_by_text("Аккаунт подключён.",exact=False).wait_for(timeout=10_000)
            finally:
                await browser.close()

    async def test_disabled_entrypoint_and_account_mutations(self):
        async with TestClient(TestServer(configured_application({}))) as idle:
            self.assertEqual((await idle.get('/healthz')).status,200)
            self.assertEqual((await idle.get('/v1/dialogs')).status,404)
        with tempfile.TemporaryDirectory() as tmp:
            scope = str(uuid4()),str(uuid4())
            env = dict(TIKTOK_PILOT_TENANT_ID=scope[0],TIKTOK_PILOT_ACCOUNT_ID=scope[1],
                       TIKTOK_GATEWAY_JOURNAL=str(Path(tmp)/"j"),TIKTOK_GATEWAY_TOKEN="x"*32)
            headers={"Authorization":"Bearer "+"x"*32,"X-Tenant-Id":scope[0],"X-Account-Id":scope[1]}
            with patch("railway_runtime.RailwayBrowser",side_effect=AssertionError("Browser started while disabled")):
                async with TestClient(TestServer(configured_application(env))) as gateway:
                    self.assertEqual(await (await gateway.get('/v1/dialogs?account=1',headers=headers)).json(),{"state":"disabled"})
                    self.assertEqual((await gateway.post('/v1/dialogs?account=1',json={"action":"connect"},headers=headers)).status,503)
                    self.assertEqual((await gateway.get('/v1/dialogs?manual=1',headers=headers)).status,400)

    async def test_browser_start_failure_is_distinct_from_login(self):
        @asynccontextmanager
        async def unavailable(*args):
            raise PermissionError("Chromium sandbox unavailable")
            yield

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = str(uuid4()), str(uuid4())
            vault = ProfileVault(root/"vault",root/"scratch",os.urandom(32))
            runtime = RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer",browser=unavailable)
            runtime.connect(str(uuid4()))
            await runtime.pairing
            self.assertEqual(runtime.status()["state"],"browser_unavailable")
            self.assertFalse(vault.exists(*scope))

    async def test_saved_inbox_retries_browser_on_next_sync_only(self):
        from unittest.mock import Mock
        calls=[]
        @asynccontextmanager
        async def occupied():
            calls.append(1)
            raise BlockingIOError()
            yield
        scope=str(uuid4()),str(uuid4())
        with tempfile.TemporaryDirectory() as tmp:
            vault=Mock()
            vault.exists.return_value=True
            runtime=RailwayBrowser(Journal(Path(tmp)/'journal'),scope,vault,'owner','peer')
            runtime.state='browser_unavailable'
            with patch.object(runtime,'page',occupied):
                with self.assertRaises(BlockingIOError):
                    await runtime.run({'kind':'sync'})
                runtime.state='login_required'
                await runtime.run({'kind':'sync'})
            self.assertEqual(calls,[1])

    async def test_abandoned_card_times_out_without_another_tab_extending_it(self):
        entered=asyncio.Event()
        @asynccontextmanager
        async def blocked(*args):
            entered.set()
            await asyncio.Event().wait()
            yield
        with tempfile.TemporaryDirectory() as tmp, patch("railway_runtime.CARD_LEASE_SECONDS",.15):
            root=Path(tmp)
            scope=str(uuid4()),str(uuid4())
            vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32))
            runtime=RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer")
            card, foreign=str(uuid4()),str(uuid4())
            with patch.object(runtime,"page",blocked):
                runtime.connect(card)
                await asyncio.wait_for(entered.wait(),2)
                self.assertEqual(runtime.touch(foreign)["state"],"pairing_elsewhere")
                await asyncio.wait_for(asyncio.gather(runtime.pairing,return_exceptions=True),2)
            self.assertIsNone(runtime.card)
            self.assertEqual(runtime.state,"disconnected")
            self.assertEqual(runtime.status()["last_pairing"]["end"],"heartbeat_expired")
            self.assertFalse(vault.exists(*scope))

    async def test_postponed_pairing_is_bounded_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            scope=str(uuid4()),str(uuid4())
            journal=Journal(root/"db")
            journal.configure(*scope,60)
            vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32))
            runtime=RailwayBrowser(journal,scope,vault,"owner","peer")
            attempts=[]

            async def postpone():
                attempts.append(time.time())
                pause=.12 if len(attempts)==1 else 600
                runtime.postpone_pairing("scan_try_later", time.time()+pause)
                raise PairingPostponed()

            with patch.object(runtime,"authenticate",postpone):
                card=str(uuid4())
                runtime.connect(card)
                await asyncio.sleep(.2)
                runtime.touch(str(uuid4()))
                await asyncio.sleep(0)
                self.assertEqual(len(attempts),1)
                runtime.touch(card)
                await asyncio.wait_for(runtime.pairing,3)
            self.assertEqual(len(attempts),2)
            self.assertGreaterEqual(attempts[1]-attempts[0],.12)
            self.assertEqual(runtime.state,"login_required")
            self.assertIsNone(runtime.card)
            self.assertFalse(runtime.status()["retry_scheduled"])
            await runtime.disconnect()
            restored=RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer")
            status=restored.connect(str(uuid4()))
            self.assertEqual(status["retry_reason"],"scan_try_later")
            self.assertGreater(status["retry_remaining_ms"],590000)
            self.assertIsNone(restored.pairing)
            self.assertEqual(journal.pairing_pause(str(uuid4()),scope[1]),(None,0))

    async def test_close_and_hard_limits_never_retry(self):
        for reason in ("scan_try_later","rate_limited","http_denied","issue_try_later"):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                scope=str(uuid4()),str(uuid4())
                journal=Journal(root/"db")
                journal.configure(*scope,60)
                vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32))
                runtime=RailwayBrowser(journal,scope,vault,"owner","peer")
                attempts=[]

                async def postpone():
                    attempts.append(1)
                    runtime.postpone_pairing(reason,time.time()+.12)
                    raise PairingPostponed()

                card=str(uuid4())
                with patch.object(runtime,"authenticate",postpone):
                    runtime.connect(card)
                    await asyncio.sleep(0)
                    if reason=="scan_try_later":
                        self.assertTrue(runtime.status(card)["retry_scheduled"])
                        await runtime.close_card(card)
                    await asyncio.sleep(.2)
                self.assertTrue(runtime.pairing.done())
                self.assertIsNone(runtime.card)
                self.assertEqual(len(attempts),1)

    async def test_visible_native_verification_stops_login_before_profile_is_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            scope=str(uuid4()),str(uuid4())
            journal=Journal(root/"db")
            journal.configure(*scope,60)
            vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32))
            visits=[]

            @asynccontextmanager
            async def fixture_browser(chromium,vault,tenant,account):
                async with open_browser(chromium,vault,tenant,account,channel="chrome") as ctx:
                    async def verification(route):
                        if route.request.url=="https://www.tiktok.com/login/qrcode":
                            visits.append(route.request.url)
                            return await route.fulfill(content_type="text/html",
                                body='<div data-e2e="captcha" hidden></div><input autocomplete="one-time-code">')
                        return await route.abort()
                    await ctx.route("**/*",verification)
                    yield ctx

            runtime=RailwayBrowser(journal,scope,vault,"owner","peer",browser=fixture_browser)
            runtime.connect(str(uuid4()))
            await asyncio.wait_for(runtime.pairing,25)
            self.assertEqual(len(visits),1)
            self.assertEqual(runtime.state,"login_required")
            self.assertEqual(runtime.status()["last_pairing"]["site_event"],"verification_required")
            self.assertIsNone(runtime.card)
            self.assertFalse(vault.exists(*scope))

    async def test_server_sign_in_without_qr_preserves_verified_session_across_restart(self):
        from journal import Conflict
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = str(uuid4()), str(uuid4())
            journal = Journal(root/"db")
            journal.configure(*scope,60)
            vault = ProfileVault(root/"vault",root/"scratch",os.urandom(32),cookies_only=True)
            pages = []
            login_pages = []
            profile_reads = []

            @asynccontextmanager
            async def display():
                yield {}, "test-only"

            @asynccontextmanager
            async def fixture(chromium,vault,tenant,account,**kwargs):
                async with open_browser(chromium,vault,tenant,account,channel="chrome") as ctx:
                    async def site(route):
                        if route.request.url == PASSWORD_LOGIN:
                            login_pages.append(route.request.url)
                            await route.fulfill(content_type="text/html",body="""<input autocomplete="one-time-code" hidden>
                                <button onclick="document.cookie='pilot=ok;Path=/;Max-Age=900';location.href='/business-suite/messages'">Continue</button>""")
                        elif "/login/" in route.request.url or "/passport/" in route.request.url:
                            login_pages.append(route.request.url)
                            await route.abort()
                        elif route.request.url.endswith("/business-suite/messages"):
                            await route.fulfill(content_type="text/html",body='<header><button>Avatar</button></header>'
                                                '<h2>Messages</h2><label>Unread only</label>'
                                                + ('<div data-e2e="dm-new-empty-inbox">Empty</div>' if profile_reads else ''))
                        elif route.request.url=="https://www.tiktok.com/@owner":
                            profile_reads.append(1)
                            own_session = "pilot=ok" in ((await route.request.all_headers()).get("cookie") or "")
                            html = '<h1 data-e2e="user-title">owner</h1>'
                            if own_session:
                                html += '<button data-e2e="edit-profile-entrance">Edit profile</button>'
                            await route.fulfill(content_type="text/html",body=html)
                        else:
                            await route.abort()
                    await ctx.route("**/*",site)
                    pages.append(ctx.pages[0])
                    yield ctx

            runtime = RailwayBrowser(journal,scope,vault,"owner","peer",browser=fixture,desktop=display)
            card = str(uuid4())
            runtime.connect(card)
            try:
                async with asyncio.timeout(20):
                    while not runtime.touch(card).get("owner_window"):
                        await asyncio.sleep(.1)
                self.assertTrue(runtime.status(card)["owner_window"])
                self.assertTrue(runtime.status(card)["server_sign_in"])
                self.assertIsNone(runtime.status(card)["qr"])
                self.assertEqual(runtime.last_pairing["site_event"],"server_sign_in")
                with self.assertRaises(Conflict):
                    runtime.window_access(str(uuid4()))
                self.assertNotIn("window_key",runtime.touch(card))
                self.assertEqual(runtime.window_access(card)["window_key"],"test-only")
                initial_ms=runtime.touch(card)["window_remaining_ms"]
                await asyncio.sleep(2.1)
                self.assertFalse(runtime.pairing.done())
                self.assertEqual(runtime.window_access(card)["window_key"],"test-only")
                self.assertLess(runtime.touch(card)["window_remaining_ms"],initial_ms-1500)
                await pages[0].locator("input").evaluate("el=>el.hidden=false")
                async with asyncio.timeout(5):
                    while runtime.last_pairing["site_event"]!="verification_required":
                        await asyncio.sleep(.1)
                self.assertFalse(vault.exists(*scope))
                await pages[0].get_by_role("button",name="Continue").click()
                await asyncio.wait_for(runtime.pairing,15)
                self.assertEqual(runtime.state,"connected")
                self.assertEqual(login_pages,[PASSWORD_LOGIN])
                self.assertTrue(pages[0].is_closed())
                with self.assertRaises(Conflict):
                    runtime.window_access(card)
                async with async_playwright() as api, open_browser(api.chromium,vault,*scope,channel="chrome") as ctx:
                    self.assertTrue(any(v["name"]=="pilot" for v in await ctx.cookies("https://www.tiktok.com")))
                    with vault._scope(*scope)[0].open("rb") as saved:
                        self.assertNotIn(b'pilot=ok',saved.read())
                restored = RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer",browser=fixture,desktop=display)
                try:
                    self.assertEqual(restored.state,"resuming")
                    await restored.run({"kind":"sync"})
                    self.assertEqual(restored.state,"connected")
                    self.assertEqual(len(profile_reads),2)
                    self.assertEqual(login_pages,[PASSWORD_LOGIN])
                finally:
                    await restored.stop()
            finally:
                await runtime.stop()

    @patch("railway_runtime.OWNER_PROOF_RECHECK_SECONDS", .1)
    async def test_pairing_rechecks_the_same_inbox_when_its_account_menu_loads_late(self):
        @asynccontextmanager
        async def display():
            yield {}, "test-only"

        for account_name, expected in (("owner", "connected"), ("other", "login_required")):
            with self.subTest(account_name=account_name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                scope = str(uuid4()), str(uuid4())
                vault = ProfileVault(root/"vault",root/"scratch",os.urandom(32))
                pages, login_requests = [], []

                @asynccontextmanager
                async def fixture(chromium, vault, tenant, account, **kwargs):
                    async with open_browser(chromium,vault,tenant,account,channel="chrome") as ctx:
                        async def site(route):
                            if route.request.url == PASSWORD_LOGIN:
                                login_requests.append(1)
                                return await route.fulfill(content_type="text/html",
                                    body="<script>location.replace('/business-suite/messages')</script>")
                            if route.request.url == INBOX:
                                return await route.fulfill(content_type="text/html",
                                    body=SUITE_MENU.replace('href="https://www.tiktok.com/@owner"', 'href="#"'))
                            await route.abort()
                        await ctx.route("**/*",site)
                        pages.append(ctx.pages[0])
                        yield ctx

                runtime = RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer",browser=fixture,desktop=display)
                card = str(uuid4())
                runtime.journal.configure(*scope,60)
                runtime.connect(card)
                try:
                    async with asyncio.timeout(15):
                        while runtime.touch(card)["last_pairing"]["site_event"] != "inbox_owner_unverified":
                            await asyncio.sleep(.1)
                    self.assertEqual(runtime.state,"confirming")
                    self.assertFalse(vault.exists(*scope))
                    await pages[0].locator(".header-setting-wrap a.option.profile").evaluate(
                        "(link, name) => link.href='/@'+name",account_name)
                    await asyncio.wait_for(runtime.pairing,10)
                    self.assertEqual(runtime.state,expected)
                    self.assertEqual(vault.exists(*scope),expected == "connected")
                    self.assertEqual(login_requests,[1])
                finally:
                    await runtime.stop()

    async def test_avatar_inbox_does_not_authorize_public_or_foreign_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            scope=str(uuid4()),str(uuid4())
            vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32),cookies_only=True)
            for name,control in (("owner",'<button>Follow</button>'),
                                 ("other",'<button data-e2e="edit-profile-entrance">Edit profile</button>')):
                with self.subTest(name=name):
                    reads=[]
                    @asynccontextmanager
                    async def fixture(chromium,vault,tenant,account):
                        async with open_browser(chromium,vault,tenant,account,channel="chrome") as ctx:
                            async def site(route):
                                url=route.request.url
                                if url.endswith("/login/qrcode"):
                                    return await route.fulfill(content_type="text/html",
                                        body="<script>location.replace('/business-suite/messages')</script>")
                                if url.endswith("/business-suite/messages"):
                                    html='<header><button>Avatar</button></header><div data-e2e="dm-new-empty-inbox">Empty</div>'
                                elif url=="https://www.tiktok.com/@owner":
                                    html=f'<h1 data-e2e="user-title">{name}</h1>{control}'
                                    reads.append(1)
                                else:
                                    return await route.abort()
                                return await route.fulfill(content_type="text/html",body=html)
                            await ctx.route("**/*",site)
                            yield ctx
                    runtime=RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer",browser=fixture)
                    runtime.connect(str(uuid4()))
                    await asyncio.wait_for(runtime.pairing,20)
                    self.assertEqual(reads,[1])
                    self.assertEqual(runtime.state,"login_required")
                    self.assertEqual(runtime.last_pairing["site_event"],"inbox_owner_unverified")
                    self.assertFalse(vault.exists(*scope))

    @patch("railway_runtime.OWNER_LOGIN_SECONDS", .6)
    async def test_owner_window_grant_does_not_extend_login_deadline(self):
        from journal import Conflict
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            scope=str(uuid4()),str(uuid4())
            vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32))
            runtime=RailwayBrowser(Journal(root/"db"),scope,vault,"owner","peer")
            started=asyncio.Event()
            async def open_unverified_page():
                runtime.window_key, runtime.window_ready = "fixture", True
                started.set()
                await asyncio.Event().wait()
            card=str(uuid4())
            with patch.object(runtime,"authenticate",open_unverified_page):
                runtime.connect(card)
                await started.wait()
                deadline=runtime.login_deadline
                for _ in range(3):
                    runtime.window_access(card)
                    self.assertEqual(runtime.login_deadline,deadline)
                    await asyncio.sleep(.08)
                await asyncio.wait_for(runtime.pairing,2)
            self.assertEqual(runtime.state,"login_required")
            self.assertEqual(runtime.last_pairing["site_event"],"owner_window_expired")
            self.assertNotIn("owner_window",runtime.touch(card))
            with self.assertRaises(Conflict):
                runtime.window_access(card)
            self.assertFalse(vault.exists(*scope))

    @patch("railway_runtime.POST_SCAN_HANDOFF_SECONDS", .6)
    async def test_phone_confirmation_alone_does_not_connect_or_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = str(uuid4()),str(uuid4())
            journal = Journal(root/"db")
            journal.configure(*scope,60)
            vault = ProfileVault(root/"vault",root/"scratch",os.urandom(32),cookies_only=True)
            checks = []
            @asynccontextmanager
            async def display():
                yield {}, "fixture"
            @asynccontextmanager
            async def fixture(chromium,vault,tenant,account,**kwargs):
                async with open_browser(chromium,vault,tenant,account,channel="chrome") as ctx:
                    async def site(route):
                        url = route.request.url
                        if url.endswith("/login/qrcode"):
                            return await route.fulfill(content_type="text/html",body="""<script>(async()=>{
                                for(const name of ['get_qrcode','check_qrconnect','check_qrconnect'])
                                  await (await fetch('/passport/web/'+name+'/')).json();
                            })()</script>""")
                        if url.endswith("/get_qrcode/"):
                            return await route.fulfill(json={"data":{"expire_time":int(time.time())+60}})
                        if url.endswith("/check_qrconnect/"):
                            checks.append(1)
                            return await route.fulfill(json={"data":{"status":"scanned"}} if len(checks)==1 else
                                                       {"message":"error","data":{"error_code":4242}})
                        await route.abort()
                    await ctx.route("**/*",site)
                    yield ctx
            runtime = RailwayBrowser(journal,scope,vault,"owner","peer",browser=fixture,desktop=display)
            runtime.connect(str(uuid4()))
            await asyncio.wait_for(runtime.pairing,20)
            self.assertEqual(runtime.state,"login_required")
            self.assertEqual(runtime.last_pairing["site_event"],"post_scan_unconfirmed")
            self.assertEqual(runtime.last_pairing["qr_phase"],"check")
            self.assertEqual(len(checks),2)
            self.assertFalse(vault.exists(*scope))

    async def test_phone_reveal_is_bound_to_current_peer(self):
        from railway_runtime import visible_phone
        from journal import Conflict
        async with async_playwright() as playwright:
            browser=await playwright.chromium.launch(channel="chrome")
            try:
                page=await browser.new_page()
                await page.set_content("""<div data-e2e="dm-new-conversation-item" data-conv-id="thread" aria-selected="true"></div>
                    <div class="contact-card-container"><a href="/@peer">Peer</a><div data-testid="basic-info-index-abc-phone">
                    <span><b id="value">**********</b><i data-testid="phone-index-abc" style="display:inline-block;width:30px;height:30px"
                    onclick="valueNode.textContent=valueNode.textContent.startsWith('*')?'+12025550123':'**********'"></i></span></div></div>
                    <script>const valueNode=document.querySelector('#value')</script>""")
                self.assertEqual(await visible_phone(page,page,"thread","peer"),{"available":True,"phone":"+12025550123"})
                self.assertEqual(await page.locator("#value").inner_text(),"**********")
                with self.assertRaises(Conflict):
                    await visible_phone(page,page,"thread","different")
            finally:
                await browser.close()

    async def test_native_business_menu_is_the_only_account_link_used(self):
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(channel="chrome")
            try:
                page = await browser.new_page()
                for links, expected in (
                    ('<a class="option profile" href="/@foreign">Profile</a>', "foreign"),
                    ('<a class="option profile" href="https://example.invalid/@owner">Profile</a>', None),
                    ('<a class="option profile" href="/@owner">A</a><a class="option profile" href="/@other">B</a>', None),
                ):
                    with self.subTest(links=links):
                        html = re.sub(r'<a class="option profile".*?</a>', links, SUITE_MENU)
                        html += '<a class="option profile" href="/@owner">Outside the account menu</a>'
                        async def site(route):
                            if route.request.url == INBOX:
                                return await route.fulfill(content_type="text/html", body=html)
                            return await route.abort()
                        await page.route("**/*", site)
                        await page.goto(INBOX)
                        self.assertEqual(await inbox_identity(page,"owner"),expected)
                        self.assertEqual(page.url,INBOX)
                        await page.unroute("**/*", site)
            finally:
                await browser.close()

    @patch("tenant_tiktok_ai_draft.availability", return_value={"available":False,"reason":"ai_agent_required"})
    @patch("tenant_tiktok_api._employee_names", return_value={31:"Previous operator",33:"Test operator"})
    @patch("qr_login.DEFAULT_QR_PAUSE_SECONDS", 7)
    async def test_shipped_dialogs_to_browser_and_recipient(self, _employee_names, _ai_availability):
        tenant, account = str(uuid4()), str(uuid4())
        token="fixture-token-"*4
        received=[]
        scan=asyncio.Event()
        confirmed=asyncio.Event()
        issued=[]
        docs=ROOT/"docs"
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            journal=Journal(root/"journal")
            journal.configure(tenant,account,60)
            vault=ProfileVault(root/"vault",root/"scratch",os.urandom(32))

            @asynccontextmanager
            async def fixture_browser(chromium,vault,tenant,account):
                async with open_browser(chromium,vault,tenant,account,channel="chrome") as ctx:
                    async def intercept(route):
                        path=route.request.url
                        if path=="https://www.tiktok.com/business-suite/messages":
                            html=SUITE_MENU+INBOX_HTML[INBOX_HTML.index("<button"):]
                            html=html.replace("append(51,", "append(50,'peer','050 123 45 67');append(51,", 1)
                            # An open account menu can consume the first click on the composer.
                            html += """<script>document.addEventListener('click',e=>{
                              const menu=document.querySelector('.header-setting-wrap');
                              if(!menu.hidden && e.target.closest('[contenteditable],button[aria-label="Send"]')){
                                menu.hidden=true;e.preventDefault();e.stopImmediatePropagation();
                              }
                            },true)</script>"""
                            # A keyboard submission can create a local bubble with no
                            # message ID. In this layout the native button commits it.
                            html += """<script>
                              const rich=document.querySelector('[contenteditable]');
                              rich.classList.add('public-DraftEditor-content');
                              rich.addEventListener('keydown',event=>{
                                if(event.key==='Enter' && !event.shiftKey){
                                  event.preventDefault();
                                  const bubble=document.createElement('div');
                                  bubble.dataset.e2e='dm-new-chat-item';
                                  const body=document.createElement('span');
                                  body.dataset.e2e='dm-new-message-text';
                                  body.textContent=rich.innerText;
                                  bubble.append(body);
                                  document.querySelector('[data-e2e="dm-new-message-list"]').append(bubble);
                                  rich.textContent='';
                                }
                              });
                              document.querySelector('button[aria-label="Send"]').onclick=submitMessage;
                            </script>"""
                            for number,body in enumerate(received,53):
                                html += '<script>append('+str(number)+',"owner",'+json.dumps(body)+')</script>'
                            html += "<script>if(!localStorage.ok)location.replace('/login/qrcode')</script>"
                            return await route.fulfill(content_type="text/html",body=html)
                        if path=="https://www.tiktok.com/login/qrcode":
                            return await route.fulfill(content_type="text/html",body="""<div data-e2e="qr-code"><canvas></canvas></div>
                              <script>fetch('/passport/web/get_qrcode/').then(r=>r.json()).then(({data})=>{
                                const c=document.querySelector('canvas').getContext('2d');
                                c.fillRect(0,0,data.number*12,40);
                              });setInterval(async()=>{await fetch('/passport/web/check_qrconnect/');
                              if((await (await fetch('/fixture-scan')).json()).confirmed){
                                localStorage.ok=1;location.replace('/business-suite/messages');}},350)</script>""")
                        if path=="https://www.tiktok.com/passport/web/get_qrcode/":
                            issued.append(time.time())
                            ttl=8 if len(issued)==2 else 90
                            return await route.fulfill(json={"data":{"expire_time":int(time.time())+ttl,"number":len(issued)}})
                        if path=="https://www.tiktok.com/fixture-scan":
                            return await route.fulfill(json={"confirmed":confirmed.is_set()})
                        if path=="https://www.tiktok.com/passport/web/check_qrconnect/":
                            if len(issued)==1:
                                return await route.fulfill(json={"message":"error","data":{"error_code":7}})
                            return await route.fulfill(json={"data":{"status":"scanned" if scan.is_set() else "new"}})
                        if path=="https://www.tiktok.com/fixture-delivery" and route.request.method=="POST":
                            received.append(route.request.post_data)
                            return await route.fulfill(json={"id":52+len(received)})
                        await route.abort()
                    await ctx.route("**/*",intercept)
                    yield ctx

            runtime=RailwayBrowser(journal,(tenant,account),vault,"owner","peer",browser=fixture_browser)
            service=application(journal,tenant,account,token,runtime=runtime,transport=runtime.run,send_enabled=True)
            async with TestClient(TestServer(service)) as gateway:
                port=unused_port()
                origin="http://127.0.0.1:"+str(port)
                profile={"member":{"role":"owner","tenant_id":tenant,"telegram_id":33,"display_name":"Test operator","active":True,"permissions":["dialogs"]},
                         "capabilities":{"tiktok_gateway":True,"modules":{"dialogs":True}},
                         "integrations":[{"provider":"local","management_actions":{"view":True}}]}
                settings={"TIKTOK_PILOT_ENABLED":"1","TIKTOK_PILOT_TENANT_ID":tenant,"TIKTOK_PILOT_ACCOUNT_ID":account,
                          "TIKTOK_GATEWAY_URL":str(gateway.make_url("/")),"TIKTOK_GATEWAY_TOKEN":token}
                app=web.Application()
                endpoint=handler(lambda request,owner_only:profile["member"],origin,logging.getLogger("test"))
                app.router.add_route("*","/api/platform/integrations/tiktok/dialogs",endpoint)
                company=str(uuid4())
                linked_company=None

                async def company_endpoint(request):
                    nonlocal linked_company
                    data=dict(request.query) if request.method=="GET" else await request.json()
                    assert data["provider"]=="tiktok" and data["lead_id"]=="0"
                    assert data["channel_id"]==account and data["conversation_id"]=="peer-id"
                    if data.get("action")=="search_companies":
                        return web.json_response({"success":True,"companies":[{"id":company,"name":"Test company"}]})
                    if data.get("action")=="add_crm_company":
                        linked_company=data["company_id"]
                    return web.json_response({"success":True,"company_set":{
                        "companies":[{"id":company,"name":"Test company","revision":"1"}] if linked_company else [],
                        "active_company_id":linked_company,"can_manage":True,"can_search_operator":False}})

                app.router.add_route("*","/api/platform/operator/dialog-company",company_endpoint)
                with patch.dict(os.environ,settings):
                    async with TestClient(TestServer(app,port=port)), async_playwright() as playwright:
                        browser=await playwright.chromium.launch(channel="chrome")
                        page=await browser.new_page()
                        async def crm_surface(route):
                            url=route.request.url
                            if url.startswith(origin+"/api/platform/integrations/tiktok/dialogs?") or url.startswith(origin+"/api/platform/operator/dialog-company"):
                                return await route.continue_()
                            if url==origin+"/api/platform/me":
                                return await route.fulfill(json={"success":True,**profile})
                            if url==origin+"/app?view=integrations":
                                return await route.fulfill(content_type="text/html",body='<div id="view-integrations" class="active"><div id="chakra-integrations-root"></div></div>')
                            if url==origin+"/app?view=dialogs":
                                html=re.sub(r'<script\b[^>]*>[\s\S]*?</script>','',(docs/'tenant-app.html').read_text('utf8'))
                                boot="document.documentElement.lang='ru';"+BOOT.replace("window.tenantProfileSnapshot=profile","Object.assign(profile,"+json.dumps(profile)+");window.tenantProfileSnapshot=profile")
                                boot=boot.replace("window.fetch=async(target,options={})=>{","const original=window.fetch.bind(window);window.fetch=async(target,options={})=>{if(/\\/(?:integrations\\/tiktok\\/dialogs|operator\\/dialog-company)/.test(String(target)))return original(target,options);")
                                return await route.fulfill(content_type="text/html",body=html.replace('</body>','<script>'+boot+'</script></body>'))
                            return await route.abort()
                        await page.route("**/*",crm_surface)
                        try:
                            await open_tiktok_card(page, origin)
                            await page.get_by_role("button",name="Подключить аккаунт TikTok").click()
                            await page.get_by_text("TikTok выдал QR, но попросил отложить проверку сканирования.").wait_for()
                            await page.get_by_role("timer").filter(has_text="повторит вход один раз").wait_for()
                            owner_card=runtime.card
                            self.assertEqual(len(issued),1)
                            self.assertFalse(runtime.slot.locked())
                            self.assertFalse(vault.exists(tenant,account))
                            self.assertEqual(await page.get_by_alt_text("QR-код входа в TikTok").count(),0)
                            self.assertEqual(runtime.connect(str(uuid4()))["state"],"pairing_elsewhere")
                            await page.get_by_alt_text("QR-код входа в TikTok").wait_for(timeout=45000)
                            self.assertEqual(runtime.card,owner_card)
                            await page.get_by_role("timer").wait_for()
                            first_qr=await page.get_by_alt_text("QR-код входа в TikTok").get_attribute("src")
                            other=str(uuid4())
                            self.assertEqual(runtime.connect(other)["state"],"pairing_elsewhere")
                            self.assertNotIn("qr",runtime.touch(other))
                            await runtime.close_card(other)
                            self.assertEqual(runtime.card,owner_card)
                            await page.wait_for_function("""prev=>{const q=document.querySelector('[data-tiktok-connection] img');
                                return q && q.src!==prev}""",arg=first_qr,timeout=20000)
                            self.assertEqual(len(issued),3)
                            self.assertEqual(runtime.card,owner_card)
                            await page.get_by_role("button",name="Закрыть",exact=True).click()
                            async with asyncio.timeout(8):
                                while runtime.card is not None:
                                    await asyncio.sleep(.1)
                            self.assertEqual(runtime.state,"disconnected")
                            self.assertEqual(runtime.status()["last_pairing"],
                                             {"site_event":"issued","scan_reported":False,"end":"card_closed"})
                            self.assertFalse(vault.exists(tenant,account))
                            await page.locator(".chakra-card__root").filter(has_text="Переписка в разделе").get_by_role("button").click()
                            await page.get_by_role("button",name="Подключить аккаунт TikTok").click()
                            await page.get_by_role("timer").wait_for()
                            scan.set()
                            await page.get_by_text("QR-код отсканирован.",exact=False).wait_for()
                            self.assertEqual(await page.get_by_alt_text("QR-код входа в TikTok").count(),0)
                            confirmed.set()
                            await page.get_by_text("Аккаунт подключён.",exact=False).wait_for()
                            self.assertTrue(runtime.status()["last_pairing"]["scan_reported"])
                            self.assertEqual(await page.get_by_alt_text("QR-код входа в TikTok").count(),0)
                            await page.goto(origin+"/app?view=dialogs")
                            for script in ("tenant-operator-i18n.js","tenant-dialog-company.js","tenant-tiktok-comments.js","tenant-tiktok-dialogs.js","tenant-operator-dialogs.js"):
                                await page.add_script_tag(path=str(docs/script))
                            row = page.locator("[data-tiktok-dialogs] button").filter(has_text="Pilot Peer").filter(has_text="Same")
                            await row.click(timeout=45000)
                            await page.locator('.operator-message').filter(has_text='Same').nth(1).wait_for()
                            self.assertEqual(await page.locator('.operator-message[data-direction="incoming"]').evaluate_all("els=>els.map(e=>e.dataset.messageId)"), ["50", "51", "52"])
                            await page.locator("[data-tiktok-chat] .operator-composer textarea").fill("One CRM reply")
                            await page.locator("[data-tiktok-send]").click()
                            await page.locator('.operator-message[data-message-id="53"]').filter(has_text="One CRM reply").wait_for(timeout=45000)
                            self.assertEqual(received,["One CRM reply"])
                            self.assertEqual(len(journal.history(tenant,account,"peer-id")),4)
                            self.assertTrue(vault.exists(tenant,account))
                            self.assertEqual(RailwayBrowser(journal,(tenant,account),vault,"owner","peer").state,"resuming")
                            from tenant_tiktok_source import policy_key, source_access
                            profile["member"].update(role="operator",workflow={"policies":{policy_key(account):{"employee_ids":[33]}}})
                            profile["capabilities"]["tiktok_inbox"]=account
                            runtime.peer="different-pilot-peer"
                            async def verify(job):
                                return job["operator"]=="33" and source_access(profile["member"],"update")
                            runtime.dispatch_access=verify
                            await page.reload()
                            for script in ("tenant-operator-i18n.js","tenant-dialog-company.js","tenant-tiktok-comments.js","tenant-tiktok-dialogs.js","tenant-operator-dialogs.js"):
                                await page.add_script_tag(path=str(docs/script))
                            await page.locator("[data-tiktok-dialogs] button").filter(has_text="Pilot Peer").click(timeout=30000)
                            menu=page.locator("#operatorMoreActions")
                            await menu.locator("summary").click()
                            await menu.get_by_role("button",name="Показать телефон").click()
                            await menu.get_by_text("+994501234567 · из переписки",exact=True).wait_for()
                            await menu.locator("summary").click()
                            self.assertNotIn("confirmed_phone",journal.thread_proof(tenant,account,"peer-id"))
                            await page.locator("#operatorSourceOverflow summary").click()
                            await page.locator("#operatorSourceMenu").get_by_role("button",name="Комментарии TikTok").click()
                            comment_dialog=page.get_by_role("dialog").filter(has=page.locator('input[type="url"]'))
                            await comment_dialog.wait_for()
                            await comment_dialog.press("Escape")
                            panel=page.locator("[data-tiktok-company]")
                            toggle=page.locator('#operatorCompanyPanelOpen')
                            self.assertFalse(await panel.is_visible())
                            await toggle.click()
                            await panel.get_by_role("tab",name="CRM").click()
                            await panel.get_by_role("tab").first.click()
                            await panel.get_by_role("searchbox").press_sequentially("Test company")
                            await panel.get_by_role("button",name="Test company",exact=True).click()
                            await panel.locator("[data-company-choice][aria-pressed=true]").filter(has_text="Test company").wait_for()
                            timeline=await page.locator('[data-tiktok-chat] .operator-chat-history').element_handle()
                            await panel.locator('#operatorCompanyPanelClose').click()
                            self.assertFalse(await panel.is_visible())
                            self.assertTrue(await timeline.evaluate("element=>element.isConnected"))
                            await page.locator('[data-tiktok-work="accept"]').click()
                            editor=page.locator("[data-tiktok-chat] .operator-composer textarea")
                            await editor.fill("Synthetic staff reply",timeout=20000)
                            await page.locator("[data-tiktok-send]").click()
                            await page.locator("[data-tiktok-command]").filter(has_text="Synthetic staff reply").wait_for()
                            self.assertTrue(await editor.is_enabled())
                            self.assertEqual(await editor.input_value(),"")
                            await editor.fill("Second staff reply")
                            await page.locator("[data-tiktok-send]").click()
                            await page.locator(".operator-message[data-message-id='54']").wait_for(timeout=45000)
                            await page.locator(".operator-message[data-message-id='55']").wait_for(timeout=45000)
                            self.assertEqual(await page.locator("[data-tiktok-chat]").get_by_text("Synthetic staff reply",exact=True).count(),1)
                            self.assertEqual(await page.locator("[data-tiktok-chat]").get_by_text("Second staff reply",exact=True).count(),1)
                            self.assertEqual(await page.get_by_role("button",name="Закрыть",exact=True).count(),0)
                            close=page.locator('.operator-composer [data-tiktok-work="close"]')
                            await close.click()
                            try:
                                await page.locator('[data-operator-timeline-event]').filter(has_text='Диалог завершён · Test operator').wait_for(timeout=12000)
                            except Exception:
                                events=await page.locator('[data-operator-timeline-event]').all_text_contents()
                                errors=await page.locator('[data-tiktok-chat] .operator-error').all_text_contents()
                                work=journal.work_events(tenant,account,'peer-id')
                                self.fail(f'Timeline not rendered. Events={events!r} errors={errors!r} journal={work!r}')
                            await page.locator('[data-tiktok-work="start"]').wait_for(timeout=15000)
                            self.assertTrue(await page.locator(".operator-message[data-message-id='55']").is_visible())
                            self.assertEqual(journal.work_state(tenant,account,"peer-id")["state"],"closed")
                            self.assertEqual(received,["One CRM reply","Synthetic staff reply","Second staff reply"])
                            journal.page(tenant,account,"peer-id",[
                                {"id":"55","sender":"owner","outgoing":True,"text":"Second staff reply"},
                                {"id":"56","sender":"peer","outgoing":False,"text":"New incoming after completion",
                                 "stamp":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())}],previous="55")
                            await page.locator("[data-tiktok-new-marker]").wait_for(timeout=15000)
                            await page.locator(".operator-message[data-message-id='56']").wait_for()
                            await page.locator('[data-tiktok-work="accept"]').wait_for(timeout=15000)
                            # Restore an older submitted command for which no native echo exists.
                            await page.evaluate("""tenant=>{
                                const key=JSON.stringify(['tiktok-command',tenant,33,'peer-id']);
                                // Restore enough unresolved attempts to fill the viewport before history arrives.
                                const commands=Array.from({length:18},(_,i)=>({id:crypto.randomUUID(),
                                    status:'submitted',text:i===0?'Still waiting for native echo':'Older attempt '+i,after:55,
                                    queuedAt:Date.now()-60000+i,checkedAt:Date.now()}));
                                sessionStorage.setItem(key,JSON.stringify(commands));
                            }""",tenant)
                            await page.reload()
                            for script in ("tenant-operator-i18n.js","tenant-dialog-company.js","tenant-tiktok-comments.js","tenant-tiktok-dialogs.js","tenant-operator-dialogs.js"):
                                await page.add_script_tag(path=str(docs/script))
                            await page.locator("[data-tiktok-dialogs] button").filter(has_text="Pilot Peer").click()
                            self.assertFalse(await panel.is_visible())
                            await toggle.click()
                            await panel.locator("[data-company-choice][aria-pressed=true]").filter(has_text="Test company").wait_for()
                            await panel.locator('#operatorCompanyPanelClose').click()
                            await page.wait_for_function("""() => {
                                const log=document.querySelector('[data-tiktok-chat] [role=log]');
                                const item=log?.querySelector('[data-message-id="56"]');
                                if(!item||log.scrollHeight<=log.clientHeight)return false;
                                const box=log.getBoundingClientRect(),rect=item.getBoundingClientRect();
                                return rect.top>=box.top-1 && rect.bottom<=box.bottom+1;
                            }""",timeout=7000)
                            pending=page.locator('article[data-tiktok-command]').filter(has_text="Still waiting for native echo")
                            await pending.wait_for()
                            self.assertEqual(await pending.get_by_role("status").inner_text(),"Отправка не подтверждена TikTok")
                            await page.wait_for_function("""() => {
                                const old=[...document.querySelectorAll('article[data-tiktok-command]')].find(e=>e.textContent.includes('Still waiting for native echo'));
                                const newest=document.querySelector('[data-message-id="56"]');
                                return old&&newest&&!!(old.compareDocumentPosition(newest)&Node.DOCUMENT_POSITION_FOLLOWING);
                            }""")
                            await page.locator('[data-operator-timeline-event]').filter(has_text='Диалог открыт повторно').wait_for()
                            await page.locator('[data-tiktok-work=accept]').click()
                            await page.set_viewport_size({'width':390,'height':844})
                            await page.wait_for_function("""() => {
                                const button=document.querySelector('[data-tiktok-work=close]');
                                const box=button?.getBoundingClientRect();
                                return box?.width>=40 && box.left>=0 && box.right<=innerWidth
                                    && button.getAttribute('aria-label')==='Завершить диалог';
                            }""",timeout=10000)
                            self.assertEqual(await pending.count(),1)
                            self.assertTrue(await pending.get_by_role("status").is_visible())
                            for width in (1280,390):
                                await page.set_viewport_size({"width":width,"height":844})
                                self.assertTrue(await page.locator('[data-tiktok-chat] .operator-chat-main').evaluate("""main=>{
                                    const log=main.querySelector('[role=log]');
                                    const scrolling=[main,...main.querySelectorAll('*')].filter(el=>
                                        el.clientHeight>0 && el.scrollHeight>el.clientHeight+1 &&
                                        /^(auto|scroll|overlay)$/.test(getComputedStyle(el).overflowY));
                                    const statuses=[...main.querySelectorAll('[data-tiktok-command] [role=status]')];
                                    return scrolling.length===1 && scrolling[0]===log && statuses.length>0 &&
                                        statuses.every(el=>log.contains(el)&&el.closest('article.operator-message')&&
                                           !el.closest('details:not([open])')) && !main.querySelector('[data-tiktok-command-status]');
                                }"""),f"Expected only the message history to scroll at {width}px")
                            await page.locator('[data-tiktok-chat] [role=log]').evaluate("el=>el.scrollTop=el.scrollHeight")
                            journal.page(tenant,account,"peer-id",[
                                {"id":"56","sender":"peer","outgoing":False,"text":"New incoming after completion"},
                                {"id":"57","sender":"peer","outgoing":False,"text":"Live incoming with older pending commands",
                                 "stamp":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())}],previous="56")
                            await page.wait_for_function("""() => {
                                const log=document.querySelector('[data-tiktok-chat] [role=log]');
                                const rows=log?.querySelectorAll('[data-message-id="57"]');
                                if(rows?.length!==1)return false;
                                const item=rows[0].getBoundingClientRect(), box=log.getBoundingClientRect();
                                return item.top>=box.top-1 && item.bottom<=box.bottom+1;
                            }""",timeout=18000)
                            await toggle.click()
                            self.assertTrue(await panel.evaluate("element=>element.matches(':modal')"))
                            await panel.locator('#operatorCompanyPanelClose').click()
                            self.assertTrue(await pending.is_visible())
                            sent_before=list(received)
                            runtime.state="login_required"
                            await page.locator('[data-tiktok-connection-notice]').filter(has_text='Аккаунт подключён').wait_for(timeout=18000)
                            self.assertTrue(await page.locator('[data-tiktok-chat] textarea').first.is_disabled())
                            traffic=[]
                            def requests(req):
                                if '/integrations/tiktok/dialogs?' in req.url:traffic.append(req.url.split('?',1)[1])
                            page.on('request',requests)
                            try:
                                await page.wait_for_timeout(16500)
                                self.assertTrue(any('snapshot=1' in url for url in traffic))
                                self.assertFalse(any('request=' in url or 'thread=peer-id' in url for url in traffic))
                                self.assertTrue(await page.locator('[data-tiktok-send]').is_disabled())
                                runtime.state="connected"
                                await page.wait_for_function("""()=>!document.querySelector('[data-tiktok-chat] textarea').disabled &&
                                     document.querySelector('[data-tiktok-connection-notice]').hidden""",timeout=20000)
                                self.assertEqual(received,sent_before)
                            finally:
                                page.remove_listener('request',requests)
                        finally:
                            scan.set()
                            await browser.close()
