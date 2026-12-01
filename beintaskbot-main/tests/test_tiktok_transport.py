"""The shipped owner card and operator list drive the production transport with TikTok traffic intercepted."""
import asyncio
import json
import logging
import os
import re
import sys
import tempfile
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
from railway_runtime import RailwayBrowser, configured_application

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
  const body=document.querySelector('[contenteditable]').innerText;
  const result=await fetch('/fixture-delivery',{method:'POST',body});
  append((await result.json()).id,'owner',body);
}
</script>"""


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
            runtime.connect()
            await runtime.pairing
            self.assertEqual(runtime.status()["state"],"browser_unavailable")
            self.assertFalse(vault.exists(*scope))

    async def test_shipped_dialogs_to_browser_and_recipient(self):
        tenant, account = str(uuid4()), str(uuid4())
        token="fixture-token-"*4
        received=[]
        scan=asyncio.Event()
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
                            html=INBOX_HTML
                            for number,body in enumerate(received,53):
                                html += '<script>append('+str(number)+',"owner",'+json.dumps(body)+')</script>'
                            html += "<script>if(!localStorage.ok)location.replace('/login/qrcode')</script>"
                            return await route.fulfill(content_type="text/html",body=html)
                        if path=="https://www.tiktok.com/login/qrcode":
                            return await route.fulfill(content_type="text/html",body="""<div data-e2e="qr-code"><canvas></canvas></div>
                              <script>fetch('/fixture-scan').then(()=>{localStorage.ok=1;location.replace('/business-suite/messages')})</script>""")
                        if path=="https://www.tiktok.com/fixture-scan":
                            await scan.wait()
                            return await route.fulfill(body="ok")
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
                profile={"member":{"role":"owner","tenant_id":tenant,"telegram_id":33,"active":True,"permissions":["dialogs"]},
                         "capabilities":{"tiktok_gateway":True,"modules":{"dialogs":True}},
                         "integrations":[{"provider":"local","management_actions":{"view":True}}]}
                settings={"TIKTOK_PILOT_ENABLED":"1","TIKTOK_PILOT_TENANT_ID":tenant,"TIKTOK_PILOT_ACCOUNT_ID":account,
                          "TIKTOK_GATEWAY_URL":str(gateway.make_url("/")),"TIKTOK_GATEWAY_TOKEN":token}
                app=web.Application()
                endpoint=handler(lambda request,owner_only:profile["member"],origin,logging.getLogger("test"))
                app.router.add_route("*","/api/platform/integrations/tiktok/dialogs",endpoint)
                with patch.dict(os.environ,settings):
                    async with TestClient(TestServer(app,port=port)), async_playwright() as playwright:
                        browser=await playwright.chromium.launch(channel="chrome")
                        page=await browser.new_page()
                        async def crm_surface(route):
                            url=route.request.url
                            if url.startswith(origin+"/api/platform/integrations/tiktok/dialogs?"):
                                return await route.continue_()
                            if url==origin+"/api/platform/me":
                                return await route.fulfill(json={"success":True,**profile})
                            if url==origin+"/app?view=integrations":
                                return await route.fulfill(content_type="text/html",body='<div id="view-integrations" class="active"><div id="chakra-integrations-root"></div></div>')
                            if url==origin+"/app?view=dialogs":
                                html=re.sub(r'<script\b[^>]*>[\s\S]*?</script>','',(docs/'tenant-app.html').read_text('utf8'))
                                boot=BOOT.replace("window.tenantProfileSnapshot=profile","Object.assign(profile,"+json.dumps(profile)+");window.tenantProfileSnapshot=profile")
                                boot=boot.replace("window.fetch=async(target,options={})=>{","const original=window.fetch.bind(window);window.fetch=async(target,options={})=>{if(String(target).includes('/integrations/tiktok/dialogs?'))return original(target,options);")
                                return await route.fulfill(content_type="text/html",body=html.replace('</body>','<script>'+boot+'</script></body>'))
                            return await route.abort()
                        await page.route("**/*",crm_surface)
                        try:
                            await open_tiktok_card(page, origin)
                            await page.get_by_role("button",name="Подключить аккаунт TikTok").click()
                            await page.get_by_alt_text("QR-код входа в TikTok").wait_for()
                            scan.set()
                            await page.get_by_text("Аккаунт подключён.",exact=False).wait_for()
                            await page.goto(origin+"/app?view=dialogs")
                            for script in ("tenant-operator-i18n.js","tenant-tiktok-dialogs.js","tenant-operator-dialogs.js"):
                                await page.add_script_tag(path=str(docs/script))
                            await page.locator("[data-tiktok-dialogs] button").filter(has_text="Pilot Peer").click(timeout=45000)
                            await page.locator('.operator-message').filter(has_text='Same').nth(1).wait_for()
                            await page.get_by_placeholder("Ответ в TikTok").fill("One CRM reply")
                            await page.get_by_role("button",name="Отправить",exact=True).click()
                            await page.locator('.operator-message[data-direction=outgoing]').filter(has_text="One CRM reply").wait_for(timeout=45000)
                            self.assertEqual(received,["One CRM reply"])
                            self.assertEqual(len(journal.history(tenant,account,"peer-id")),3)
                            self.assertTrue(vault.exists(tenant,account))
                            self.assertEqual(RailwayBrowser(journal,(tenant,account),vault,"owner","peer").state,"resuming")
                        finally:
                            scan.set()
                            await browser.close()
