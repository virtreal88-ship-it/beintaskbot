"""Exercise the CRM handler and private gateway over separate local HTTP sockets."""
import asyncio
import logging
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import asynccontextmanager
from functools import partial
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, unused_port

from tenant_tiktok_api import handler

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "tiktok-gateway"))
from journal import Journal, SendReceipt
from private_api import application
from web_history import BrowserPilotTransport


class OwnerPilotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.scope = str(uuid4()), str(uuid4())
        self.profile = {"role": "owner", "tenant_id": self.scope[0], "telegram_id": 100}
        journal = self.journal = Journal(Path(directory.name) / "data.db")
        journal.configure(*self.scope, 300)
        journal.observe_threads(*self.scope, [("peer", "Test peer"), ("other", "Other")])
        self.initial = dict(id="11", text="hello", sender="peer", outgoing=False)
        journal.page(*self.scope, "peer", [self.initial], previous=None)
        self.dispatches = []
        self.finished = asyncio.Event()
        self.with_receipt = True

        async def test_transport(job):
            if job["kind"] == "send":
                self.dispatches.append(job["request"])
                prior = journal.history(*self.scope, "peer")[-1]
                prev = dict(id=prior["message"], text=prior["body"], sender=prior["sender"], outgoing=bool(prior["outgoing"]))
                message = str(int(prev["id"]) + 1)
                journal.page(*self.scope, "peer", [prev, dict(id=message, text=job["body"], sender="test_owner",
                             outgoing=True)], previous=prev["id"])
                self.finished.set()
                if self.with_receipt:
                    return SendReceipt(*self.scope, job["thread"], job["request"], message)

        self.token = "t" * 48
        self.gateway = TestClient(TestServer(application(journal, *self.scope, self.token,
                                          test_thread="peer", transport=test_transport, send_enabled=True)))
        await self.gateway.start_server()
        self.addAsyncCleanup(self.gateway.close)
        self.settings = {"TIKTOK_PILOT_ENABLED": "1", "TIKTOK_PILOT_TENANT_ID": self.scope[0],
                         "TIKTOK_PILOT_ACCOUNT_ID": self.scope[1], "TIKTOK_GATEWAY_TOKEN": self.token,
                         "TIKTOK_GATEWAY_URL": str(self.gateway.make_url("/"))}
        self.enterContext(patch.dict(os.environ, self.settings))

        def member(request, *, owner_only):
            self.assertTrue(owner_only)
            return self.profile if self.profile["role"] == "owner" else None

        port = unused_port()
        self.origin = f"http://127.0.0.1:{port}"
        app = web.Application()
        self.path = "/api/platform/integrations/tiktok/dialogs"
        endpoint = handler(member, self.origin, logging.getLogger("pilot-test"))
        app.router.add_get(self.path, endpoint)
        app.router.add_post(self.path, endpoint)
        self.crm = TestClient(TestServer(app,port=port))
        await self.crm.start_server()
        self.addAsyncCleanup(self.crm.close)
        self.query = {"expected_tenant_id": self.scope[0], "expected_user_id": "100"}

    async def post(self, command):
        return await self.crm.post(self.path, params=self.query, headers={"Origin":self.origin}, json=command)

    async def test_owner_conversation_and_idempotent_receipt(self):
        res = await self.crm.get(self.path, params=self.query)
        self.assertEqual(res.status, 200)
        self.assertEqual([d["thread"] for d in (await res.json())["dialogs"]], ["other","peer"])
        command = {"thread":"peer", "request":str(uuid4()), "text":"test outbound"}
        for res in await asyncio.gather(self.post(command), self.post(command)):
            self.assertEqual(res.status, 202)
        await asyncio.wait_for(self.finished.wait(), 5)
        res = await self.crm.get(self.path, params={**self.query, "request":command["request"]})
        self.assertEqual(await res.json(), {"receipt":"12", "status":"accepted"})
        res = await self.crm.get(self.path, params={**self.query, "thread":"peer"})
        self.assertEqual([r["body"] for r in (await res.json())["messages"]], ["hello","test outbound"])
        self.assertEqual(self.dispatches, [command["request"]])

    async def test_ambiguous_result_and_retry(self):
        self.with_receipt = False
        command = {"thread":"peer", "request":str(uuid4()), "text":"ambiguous"}
        self.assertEqual((await self.post(command)).status, 202)
        await asyncio.wait_for(self.finished.wait(), 5)
        self.assertEqual(await (await self.post(command)).json(), {"status":"unknown"})
        self.assertEqual((await self.post({**command,"request":str(uuid4())})).status, 409)
        self.assertEqual(self.dispatches, [command["request"]])

    async def test_access_other_tenant_csrf_recipient_and_disabled_flag(self):
        command = {"thread":"other", "request":str(uuid4()), "text":"test"}
        self.assertEqual((await self.post(command)).status, 403)
        self.assertEqual((await self.crm.post(self.path, params=self.query, json=command)).status, 403)
        self.assertEqual((await self.gateway.get("/v1/dialogs")).status, 403)
        self.assertEqual((await self.crm.get(self.path, params={**self.query,"expected_user_id":"101"})).status, 409)
        for role, tenant in (("employee",self.scope[0]), ("admin",self.scope[0]), ("owner",str(uuid4()))):
            self.profile.update(role=role, tenant_id=tenant)
            self.assertEqual((await self.crm.get(self.path, params=self.query)).status, 404)
            self.assertEqual((await self.post(command)).status, 404)
        self.profile.update(role="owner", tenant_id=self.scope[0])
        with patch.dict(os.environ, {"TIKTOK_PILOT_ENABLED":"0"}):
            self.assertEqual((await self.crm.get(self.path, params=self.query)).status, 404)
        self.assertEqual(self.dispatches, [])

    async def test_manual_owner_actions_replay_and_conflict(self):
        params = {**self.query,"manual":"1"}
        async def post(**values):
            return await self.crm.post(self.path,params=params,headers={"Origin":self.origin},json=values)

        self.assertEqual((await post(action="link",handle="@Pilot")).status,200)
        self.assertEqual((await post(action="link",handle="different")).status,409)
        entry = {"sender":"peer","date":"2026-02-01 12:00:01","body":"same","occurrence":1}
        for added in (2,0):
            value = await (await post(action="import",peer="peer",rows=[entry,{**entry,"occurrence":2}])).json()
            self.assertEqual(value["added"],added)
        thread = value["thread"]
        draft = dict(thread=thread,id=str(uuid4()),version=0,body="reply",action="draft")
        self.assertEqual((await post(**draft)).status,200)
        self.assertEqual((await post(**{**draft,"version":1,"body":"amended"})).status,200)
        end = dict(thread=thread,id=draft["id"],version=1,action="sent")
        self.assertEqual((await post(**end)).status,409)
        for _ in range(2):
            self.assertEqual((await post(**{**end,"version":2})).status,200)
        self.assertEqual((await post(**{**draft,"body":"edited afterwards","version":3})).status,409)
        self.assertEqual((await post(action="import",peer="peer",rows=[{**entry,"sender":"someone-else"}])).status,400)
        history = await (await self.crm.get(self.path,params={**params,"thread":thread})).json()
        self.assertEqual([(x["body"],x["kind"]) for x in history["entries"]],
                         [("same","imported"),("same","imported"),("amended","sent")])
        self.profile["role"]="admin"
        self.assertEqual((await post(**end)).status,404)
        self.assertEqual(self.dispatches,[])

    async def test_shipped_manual_card(self):
        from playwright.async_api import async_playwright

        # Serve the production component on the CRM origin, with real CRM and gateway handlers.
        # TikTok navigation remains a normal link and is never followed by the test.
        async with TestClient(TestServer(application(self.journal,*self.scope,self.token,
                              expected_handle="pilot_owner"))) as server, self._use_gateway(server), async_playwright() as api:
            browser = await api.chromium.launch(channel="chrome")
            page = await browser.new_page()
            origin = str(self.crm.make_url("/")).rstrip("/")
            async def route(req):
                url=req.request.url
                if url == origin+"/app":
                    return await req.fulfill(content_type="text/html",body='<div id="view-integrations" class="active"><div id="chakra-integrations-root"></div></div>')
                if url == origin+"/api/platform/me":
                    return await req.fulfill(json={"success":True,"member":dict(self.profile,active=True),"capabilities":{"tiktok_manual":True},
                                                   "integrations":[{"provider":"local","management_actions":{"view":True}}]})
                if url.startswith(origin+self.path+"?"):
                    return await req.continue_()
                self.fail("Unexpected request outside the manual CRM surface: "+urlsplit(url).path)
            await page.route("**/*", route)
            async def open_card():
                await page.goto(origin+"/app")
                await page.evaluate("""() => {
                    window.tenantI18n={language:'ru'};
                    window.tenantViewDemand={watch:e=>{if(e.view==='integrations')e.activate()},
                      integrationCard:()=>null,rememberIntegrationCard(){},clearIntegrationSecrets(){}};
                }""")
                await page.add_script_tag(path=str(Path(__file__).resolve().parents[1]/"docs/tenant-chakra-ui.js"),type="module")
                await page.locator(".chakra-card__root").filter(has_text="История и ответы с ручной отправкой").get_by_role("button").click()
            try:
                await open_card()
                await page.get_by_role("button",name="Я вошёл в этот аккаунт").click()
                await page.get_by_text("Добавить диалог или загрузить историю",exact=True).click()
                archive={"Direct Messages":{"Chat History":{"ChatHistory":{"Chat History with beta:":[
                    {"Date":"2026-01-01 10:01:00","From":"beta","Content":"original"}]}}}}
                await page.locator('input[type=file]').set_input_files({"name":"messages.json","mimeType":"application/json",
                    "buffer":json.dumps(archive).encode()})
                await page.get_by_role("button",name="Загрузить выбранную переписку").click()
                await page.get_by_text("original",exact=True).wait_for()
                await page.get_by_label("Текст ответа").fill("Prepared by owner")
                await page.get_by_role("button",name="Сохранить черновик").click()
                await page.get_by_text("После проверки переписки в TikTok отметьте результат.").wait_for()
                self.assertEqual(await page.get_by_role("link",name="Открыть сообщения в TikTok").first.get_attribute("href"),
                                 "https://www.tiktok.com/business-suite/messages")
                await open_card()
                await page.get_by_label("Сохранённые диалоги").select_option("manual:@beta")
                await page.get_by_role("button",name="Я проверил: отправлено").click()
                await page.get_by_text("Результат ручной отправки сохранён.",exact=True).wait_for()
                await open_card()
                await page.get_by_label("Сохранённые диалоги").select_option("manual:@beta")
                await page.get_by_text("Отправлено · проверено владельцем",exact=False).wait_for()
                self.assertEqual(self.dispatches,[])
            finally:
                await browser.close()

    async def test_crm_through_browser_worker(self):
        from playwright.async_api import async_playwright

        async with async_playwright() as api:
            chrome = await api.chromium.launch(channel="chrome")
            try:
                page = await chrome.new_page()
                await page.context.set_offline(True)
                await page.set_content("""<button aria-selected="true" data-conv-id="pilot"
                    data-e2e="dm-new-conversation-item"><span data-e2e="dm-new-conversation-nickname">Peer</span></button>
                    <div role="log" data-e2e="dm-new-message-list"></div><input><button id="send">Send</button>
                    <script>
                    function append(id, author, text) {
                      const row=document.createElement('div');row.dataset.e2e='dm-new-chat-item';
                      const link=document.createElement('a');link.href='/@'+author;
                      const body=document.createElement('span');body.dataset.e2e='dm-new-message-text';
                      body.textContent=text;const button=document.createElement('button');
                      button.id='more-action-icon-msg-'+id;row.append(link,body,button);
                      document.querySelector('[role=log]').append(row);
                    }
                    append(101,'peer','same');append(102,'peer','same');
                    document.getElementById('send').onclick=()=>append(103,'owner',document.querySelector('input').value);
                    </script>""")
                @asynccontextmanager
                async def inbox(tenant, account):
                    self.assertEqual((tenant, account), self.scope)
                    yield page, "owner"

                async def acknowledged_send(frame, job):
                    await frame.locator("input").fill(job["body"])
                    await frame.get_by_role("button", name="Send").click()
                    # Acknowledgement from this controlled transport's invocation.
                    # The production TikTok web client has not demonstrated this capability.
                    return SendReceipt(*self.scope, "pilot", job["request"], "103")

                transport = BrowserPilotTransport(inbox, "owner", "pilot", "peer", send_with_receipt=acknowledged_send)
                with tempfile.TemporaryDirectory() as folder:
                    journal = Journal(Path(folder)/"isolated.db")
                    journal.configure(*self.scope, 300)
                    server = TestClient(TestServer(application(journal, *self.scope, self.token, test_thread="pilot",
                            transport=partial(transport.run, journal), send_enabled=True)))
                    async with server, self._use_gateway(server):
                        async with asyncio.timeout(10):
                            while not journal.checkpoint(*self.scope, "pilot"):
                                await asyncio.sleep(0.05)
                        res = await self.crm.get(self.path, params=self.query)
                        self.assertEqual((await res.json())["dialogs"], [{"thread":"pilot","title":"Peer"}])
                        command = {"thread":"pilot","request":str(uuid4()),"text":"answer"}
                        for _ in range(2):
                            self.assertEqual((await self.post(command)).status, 202)
                        async with asyncio.timeout(10):
                            while journal.command(*self.scope, command["request"])["status"] != "accepted":
                                await asyncio.sleep(0.05)
                        res = await self.crm.get(self.path, params={**self.query,"thread":"pilot"})
                        self.assertEqual([r["body"] for r in (await res.json())["messages"]], ["same","same","answer"])
                        self.assertEqual(await page.locator('[data-e2e="dm-new-chat-item"]').count(), 3)
            finally:
                await chrome.close()

    @asynccontextmanager
    async def _use_gateway(self, server):
        with patch.dict(os.environ, {"TIKTOK_GATEWAY_URL":str(server.make_url("/"))}):
            yield
