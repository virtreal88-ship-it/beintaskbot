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
            return self.profile if not owner_only or self.profile['role']=='owner' else None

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

    async def test_activity_proof_piggybacks_on_staff_history_is_private_and_never_sends(self):
        from tenant_tiktok_source import policy_key
        self.journal.bind_peer(*self.scope,"peer","peer-identity")
        self.profile.update(role="operator",active=True,permissions=["dialogs"],
            workflow={"policies":{policy_key(self.scope[1]):{"employee_ids":[100]}}})
        evt={"kind":"ai_task_created","id":"ai-tool:"+str(uuid4()),"at":"2030-01-01T00:00:00Z"}
        with patch("tenant_tiktok_api._activity_timeline",return_value={"ai_activity_events":[evt]}) as projection:
            response=await self.crm.get(self.path,params={**self.query,"inbox":"1","thread":"peer"})
            self.assertEqual(response.status,200)
            projected=await response.json()
            self.assertEqual([row["body"] for row in projected["messages"]],["hello"])
            self.assertEqual(projected["ai_activity_events"],[evt])
            self.assertNotIn("read_proof",projected)
            self.assertNotIn("independent_read_scope",projected)
            profile,route,revision=projection.call_args.args
            self.assertEqual(profile['telegram_id'],100)
            self.assertEqual(route['channel_id'],self.scope[1])
            self.assertRegex(revision,r"^[0-9a-f]{64}$")
            self.assertEqual(route['conversation_id'],"peer")
            self.profile["workflow"]["policies"][policy_key(self.scope[1])]["employee_ids"]=[]
            response=await self.crm.get(self.path,params={**self.query,"inbox":"1","thread":"peer"})
            self.assertEqual(response.status,404)
            projection.assert_called_once()
        self.assertEqual(self.dispatches,[])

    async def test_activity_store_failure_preserves_history_but_acl_denial_does_not(self):
        from psycopg import OperationalError
        from tenant_linear_policy import TenantLinearError
        from tenant_platform_core import TenantPlatformError
        from tenant_tiktok_source import policy_key
        from worker_crm_capacity import CapacityUnavailable
        self.journal.bind_peer(*self.scope,"peer","peer-identity")
        self.profile.update(role="operator",active=True,permissions=["dialogs"],
            workflow={"policies":{policy_key(self.scope[1]):{"employee_ids":[100]}}})
        params={**self.query,"inbox":"1","thread":"peer"}
        for failure in (TenantPlatformError("store unavailable"), OperationalError("connection lost"),
                        CapacityUnavailable()):
            with self.subTest(failure=type(failure).__name__), \
                 patch("tenant_tiktok_api._activity_timeline",side_effect=failure):
                response=await self.crm.get(self.path,params=params)
                self.assertEqual(response.status,200)
                history=await response.json()
                self.assertEqual([row["body"] for row in history["messages"]],["hello"])
                self.assertNotIn("ai_activity_events",history)
                self.assertNotIn("read_proof",history)
        with patch("tenant_tiktok_api._activity_timeline",side_effect=TenantLinearError("denied",403)):
            response=await self.crm.get(self.path,params=params)
            self.assertEqual(response.status,403)
            self.assertNotIn("messages",await response.json())
        self.assertEqual(self.dispatches,[])

    async def test_native_task_reads_only_the_exact_tiktok_thread(self):
        from tenant_tiktok_api import prove_thread, read_linked_task_thread
        from tenant_linear_policy import TenantLinearError
        profile={**self.profile,"active":True}
        origin={"kind":"dialog","provider":"tiktok","channel_id":self.scope[1],"conversation_id":"peer"}
        self.assertEqual(await prove_thread(profile,origin),(self.scope[1],"peer"))
        with self.assertRaises(TenantLinearError):
            await prove_thread(profile,{**origin,"channel_id":str(uuid4())})
        transfer={**profile,"role":"worker","permissions":["tasks"]}
        task=str(uuid4())
        with patch("tenant_native_task_links.tiktok_target",return_value=(self.scope[1],"peer")) as proof:
            value=await read_linked_task_thread(transfer,task)
            self.assertEqual([message["body"] for message in value["messages"]],["hello"])
            self.assertEqual(proof.call_count,2)
        with patch("tenant_native_task_links.tiktok_target",side_effect=TenantLinearError("denied",404)):
            with self.assertRaises(TenantLinearError):
                await read_linked_task_thread(transfer,task)
        self.assertEqual(self.dispatches,[])

    async def test_tiktok_ai_draft_needs_authorized_source_and_exact_server_history(self):
        params={**self.query,"inbox":"1","ai":"1"}
        payload={"thread":"peer","request":str(uuid4())}
        with patch("tenant_tiktok_ai_draft.availability",return_value={"available":False,"reason":"ai_agent_required"}), \
             patch("tenant_tiktok_api.read_exact_thread") as history:
            response=await self.crm.post(self.path,params=params,headers={"Origin":self.origin},json=payload)
            self.assertEqual((response.status,await response.json()),(403,{"error":"ai_agent_required"}))
            history.assert_not_called()
        with patch("tenant_tiktok_ai_draft.availability",return_value={"available":True}), \
             patch("tenant_tiktok_ai_draft.generate_draft",return_value={"text":"Synthetic draft"}) as draft:
            response=await self.crm.post(self.path,params=params,headers={"Origin":self.origin},json=payload)
            self.assertEqual((response.status,await response.json()),(200,{"text":"Synthetic draft"}))
            profile,source,thread,request,history=draft.call_args.args
            self.assertEqual((profile["telegram_id"],source,thread,request),(100,self.scope[1],"peer",payload["request"]))
            self.assertEqual([row["body"] for row in history["messages"]],["hello"])
        review={"thread":"peer","review":True}
        with patch("tenant_tiktok_ai_draft.availability",return_value={"available":True}), \
             patch("tenant_tiktok_api.read_exact_thread") as history:
            response=await self.crm.post(self.path,params=params,headers={"Origin":self.origin},json=review)
            self.assertEqual((response.status,await response.json()),(200,{"available":False}))
            history.assert_not_called()
        with patch("tenant_tiktok_ai_draft.availability",return_value={"available":True,"review":True}), \
             patch("tenant_tiktok_ai_draft.generate_draft",return_value={"available":True,"text":"Review draft","source_message_id":"11"}) as draft:
            response=await self.crm.post(self.path,params=params,headers={"Origin":self.origin},json=review)
            self.assertEqual((response.status,await response.json()),
                             (200,{"available":True,"text":"Review draft","source_message_id":"11"}))
            self.assertEqual(draft.call_args.kwargs,{"review":True})
            self.assertIsNone(draft.call_args.args[3])
            self.assertEqual(draft.call_args.args[4]["messages"][0]["message"],"11")
        self.assertEqual(self.dispatches,[])

    async def test_assigned_staff_cannot_manage_login_or_act_as_another_operator(self):
        from tenant_tiktok_source import policy_key
        key=policy_key(self.scope[1])
        self.profile.update(role="operator",active=True,permissions=["dialogs"],workflow={"policies":{key:{"employee_ids":[]}}})
        inbox={**self.query,"inbox":"1"}
        self.assertEqual((await self.crm.get(self.path,params=inbox)).status,404)
        self.profile["workflow"]["policies"][key]["employee_ids"]=[100]
        listed=await self.crm.get(self.path,params=inbox)
        self.assertEqual(listed.status,200)
        self.assertEqual(len((await listed.json())["dialogs"]),2)
        self.assertEqual((await self.crm.get(self.path,params={**inbox,"account":"1"})).status,400)
        res=await self.crm.post(self.path,params={**inbox,"work":"1"},headers={"Origin":self.origin,"X-TikTok-Operator":"77"},
                   json={"action":"accept","thread":"peer","revision":0})
        self.assertEqual(await res.json(),{"state":"accepted","operator":"100","revision":1})
        self.profile["workflow"]["policies"][key]["employee_ids"]=[]
        self.assertEqual((await self.crm.get(self.path,params={**inbox,"thread":"peer"})).status,404)

    async def test_gateway_rechecks_employee_rights_at_dispatch(self):
        import hmac
        import json
        import time
        from tenant_tiktok_source import policy_key
        key=policy_key(self.scope[1])
        profile={**self.profile,"role":"operator","permissions":["dialogs"],"active":True,
                 "workflow":{"policies":{key:{"employee_ids":[100]}}}}
        data=json.dumps({"tenant":self.scope[0],"account":self.scope[1],"actor":"100",
                         "request":str(uuid4()),"time":int(time.time())}).encode()
        headers={"Content-Type":"application/json",
                 "X-TikTok-Proof":hmac.digest(self.token.encode(),b"tiktok-dispatch-v1:"+data,"sha256").hex()}
        path=self.path+"?dispatch_access=1"
        with patch("tenant_member_store.member",return_value=profile) as read:
            self.assertEqual((await self.crm.post(path,data=data,headers={**headers,"X-TikTok-Proof":"bad"})).status,403)
            read.assert_not_called()
            self.assertEqual((await self.crm.post(path,data=data,headers=headers)).status,204)
            profile["workflow"]["policies"][key]["employee_ids"]=[]
            self.assertEqual((await self.crm.post(path,data=data,headers=headers)).status,403)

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
