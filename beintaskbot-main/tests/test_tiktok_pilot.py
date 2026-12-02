"""Exercise the CRM handler and private gateway over separate local HTTP sockets."""
import asyncio
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import asynccontextmanager
from functools import partial
from unittest.mock import patch
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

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

        self.origin = "https://crm.example"
        app = web.Application()
        self.path = "/api/platform/integrations/tiktok/dialogs"
        endpoint = handler(member, self.origin, logging.getLogger("pilot-test"))
        app.router.add_get(self.path, endpoint)
        app.router.add_post(self.path, endpoint)
        self.crm = TestClient(TestServer(app))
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
                        self.assertEqual((await res.json())["dialogs"], [{"thread":"pilot","title":"Peer","preview":"same"}])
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
