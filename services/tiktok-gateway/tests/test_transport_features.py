import asyncio
import base64
from contextlib import closing
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import AsyncMock
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from comments import command_status, finish, inbox, queue_reply, save, seen, verified_rows
from journal import Conflict, Journal
from outgoing_media import accepts,decode
from test_gateway import Store, row
from transport_api import transport_endpoint


class TransportTests(Store,unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.seed()
        self.journal.bind_peer(*self.scope,"thread","peer")
        self.gen=self.journal.thread_proof(*self.scope,"thread")["generation"]
        self.runtime=type("Runtime",(),{"state":"connected","dispatch_access":AsyncMock(return_value=True)})()
        self.scheduler=type("Scheduler",(),{"prioritize_send":lambda self,scope:None})()
        token="synthetic-local-token"*3
        handler=transport_endpoint(self.journal,self.scope,token,self.runtime,self.scheduler,True)
        app=web.Application()
        app.router.add_route("*","/v1/transport",handler)
        self.client=TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.headers={"Authorization":"Bearer "+token,"X-Tenant-Id":self.scope[0],"X-Account-Id":self.scope[1]}

    async def get(self,params,**options):
        res=await self.client.get("/v1/transport",headers=options.get("headers",self.headers),params=params)
        return res.status,await res.json()

    def incoming(self):
        self.journal.page(*self.scope,"thread",[row(12),row(13)],previous="12")

    def payload(self):
        return dict(request=str(uuid4()),thread="thread",text="Unique reply",generation=self.gen,
                    incoming_message_id="13",agent_id="agent",policy_revision="p1")

    async def enqueue(self,data):
        return (await self.client.post("/v1/transport",headers=self.headers,json=data)).status

    async def test_changes_no_history_replay_resume_and_generation_fence(self):
        code,base=await self.get({"changes":"1"})
        self.assertEqual((code,base["events"]),(200,[]))
        self.incoming()
        for cursor in (base["next_cursor"],base["next_cursor"]):
            code,next_page=await self.get({"changes":"1","cursor":cursor})
            self.assertEqual([v["reference"] for v in next_page["events"]],["13"])
        self.assertEqual((await self.get({"thread":"thread","generation":self.gen}))[1]["messages"][-1]["message"],"13")
        self.assertEqual((await self.get({"changes":"1"},headers={**self.headers,"X-TikTok-Operator":"1"}))[0],403)
        self.journal.disconnect(*self.scope)
        self.journal.enable(*self.scope)
        self.assertEqual((await self.get({"changes":"1","cursor":cursor})),(409,{"error":"resync_required"}))
        self.assertEqual((await self.get({"thread":"thread","generation":self.gen}))[0],404)

    async def test_unknown_attachment_survives_refresh_with_neutral_ai_metadata(self):
        self.journal.page(*self.scope,"thread",[row(12),{**row(13,"[Audio]"),"kind":"audio"}],previous="12")
        reopened=Journal(self.journal.path)
        reopened.page(*self.scope,"thread",[{**row(13,"Unavailable in web"),"kind":"unsupported"}],previous="13")
        for _ in range(2):
            code,result=await self.get({"thread":"thread","generation":self.gen})
            self.assertEqual(code,200)
            item,=[r for r in result["messages"] if r["message"]=="13"]
            self.assertEqual((item["media_kind"],item["media_ready"]),("unsupported",0))

    async def test_idempotent_ai_human_claim_and_later_incoming(self):
        self.incoming()
        data=self.payload()
        self.assertEqual(await self.enqueue(data),202)
        self.assertEqual(await self.enqueue(data),202)
        self.assertEqual(await self.enqueue({**data,"text":"Changed"}),409)
        self.assertEqual(await self.enqueue({**data,"request":str(uuid4())}),409)
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.assertEqual(job["agent_id"],"agent")
        self.journal.transition(*self.scope,"thread","7","accept",0)
        self.assertFalse(self.journal.can_dispatch_ai(job))
        self.assertEqual(self.journal.command(*self.scope,data["request"])["status"],"cancelled")
        self.journal.queue(*self.scope,str(uuid4()),"thread","Human reply",operator="7")
        self.assertEqual(await self.enqueue({**data,"request":str(uuid4())}),409)

    async def test_ai_superseded_by_incoming_and_ambiguous_restart(self):
        self.incoming()
        data=self.payload()
        self.assertEqual(await self.enqueue(data),202)
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.journal.page(*self.scope,"thread",[row(13),row(14)],previous="13")
        self.assertFalse(self.journal.can_dispatch_ai(job))
        self.journal.cancel_before_dispatch(job)
        data.update(request=str(uuid4()),incoming_message_id="14")
        self.assertEqual(await self.enqueue(data),202)
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.assertTrue(self.journal.can_dispatch_ai(job))
        self.assertFalse(self.journal.can_dispatch_ai(job))
        self.journal.recover(self.scope)
        self.assertEqual(self.journal.command(*self.scope,data["request"])["status"],"unknown")
        self.journal.transition(*self.scope,"thread","7","accept",0)
        with self.assertRaises(Conflict):
            self.journal.queue(*self.scope,str(uuid4()),"thread","Human reply",operator="7")

    async def test_send_readiness_agrees_across_history_list_and_file_admission(self):
        from private_api import application
        self.journal.transition(*self.scope,"thread","7","accept",0)
        token="synthetic-local-token"*3
        headers={**self.headers,"X-TikTok-Operator":"7"}
        self.runtime.state="login_required"
        self.runtime.stop=AsyncMock()
        self.runtime.peer="peer"
        delivered=[]
        async def transport(job):
            if job["kind"]=="send":delivered.append(job["request"])
        async with TestClient(TestServer(application(self.journal,*self.scope,token,runtime=self.runtime,
                                                    transport=transport,send_enabled=True))) as api:
            async def projection(expected):
                for query in ({"snapshot":"1"},{},{"thread":"thread","limit":"50"},{"thread":"thread","after":"12"}):
                    resp=await api.get("/v1/dialogs",params=query,headers=headers)
                    self.assertEqual(resp.status,200)
                    data=await resp.json()
                    record=data["dialogs"][0] if "dialogs" in data else data
                    self.assertEqual(record["can_reply"],expected)
                    if query:self.assertEqual(data["send_unavailable_reason"],None if expected else "login_required")
            await projection(False)
            photo={"mime":"image/png","data":base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode()}
            attempts=[dict(thread="thread",request=str(uuid4()),text="Hello"),
                      dict(thread="thread",request=str(uuid4()),text="[Photo]",attachment=photo)]
            for data in attempts:
                response=await api.post("/v1/dialogs",headers=headers,json=data)
                self.assertEqual((response.status,await response.json()),(503,{"error":"login_required"}))
                status=await api.get("/v1/dialogs",headers=headers,params={"request":data["request"]})
                self.assertEqual((status.status,await status.json()),(404,{"error":"command_not_found"}))
            self.assertEqual(delivered,[])
            self.runtime.state="connected"
            await projection(True)
            for data in attempts:
                response=await api.post("/v1/dialogs",headers=headers,json=data)
                self.assertEqual(response.status,202)
            async with asyncio.timeout(4):
                while len(delivered)<2:await asyncio.sleep(.02)
            self.runtime.state="login_required"
            # Reading the same admitted command after expiry must not create another job.
            self.assertEqual((await api.post("/v1/dialogs",headers=headers,json=attempts[0])).status,202)
            self.assertEqual(delivered,[d["request"] for d in attempts])

    async def test_deny_ai_without_policy_even_for_known_route(self):
        self.incoming()
        self.runtime.dispatch_access=AsyncMock(return_value=False)
        data=self.payload()
        self.assertEqual(await self.enqueue(data),403)
        with self.assertRaises(LookupError):self.journal.command(*self.scope,data["request"])

    def test_media_retry_same_bytes_and_cleanup_after_submit(self):
        self.journal.transition(*self.scope,"thread","7","accept",0)
        data={"mime":"image/png","data":base64.b64encode(b"\x89PNG\r\n\x1a\nfixture").decode()}
        key=str(uuid4())
        for _ in range(2):
            self.assertEqual(self.journal.queue(*self.scope,key,"thread","[Photo]",operator="7",attachment=data),"queued")
        different={**data,"data":base64.b64encode(b"\x89PNG\r\n\x1a\nother").decode()}
        with self.assertRaises(Conflict):self.journal.queue(*self.scope,key,"thread","[Photo]",operator="7",attachment=different)
        with self.assertRaises(ValueError):decode({**data,"mime":"video/mp4"})
        self.assertTrue(accepts("image/*,.jpeg","image/png"))
        self.assertFalse(accepts("image/*","audio/mpeg"))
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.journal.submitted(job)
        with closing(self.journal.connection()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outgoing_files").fetchone()[0],0)
        self.assertEqual(self.journal.command(*self.scope,key)["status"],"submitted")

    def test_private_ai_comment_read_does_not_cross_video_ignore_reply_or_send(self):
        from comments import ai_candidate
        video="123456"
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[])
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[
            {"id":"13","uid":"42","author":"peer","text":"Test","posted":int(time.time()+1)},
            {"id":"14","uid":"87","author":"owner","text":"self","posted":int(time.time()+1)}])
        row=ai_candidate(self.journal,self.scope,video,"13")
        self.assertEqual(row["generation"],self.gen)
        self.assertIsNotNone(row["arrival"])
        self.assertFalse(row["pending_or_done"])
        self.assertNotIn("author",row)
        for target in (("99","13"),(video,"14")):
            with self.assertRaises(LookupError):
                ai_candidate(self.journal,self.scope,*target)
        with self.assertRaises(LookupError):
            ai_candidate(self.journal,(str(uuid4()),self.scope[1]),video,"13")
        with closing(self.journal.connection()) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM comment_outbox").fetchone()[0],0)
        data=dict(request=str(uuid4()),generation=self.gen,video=video,comment="13",text="Test reply")
        self.assertEqual(queue_reply(self.journal,self.scope,"7",data),"queued")
        self.assertTrue(ai_candidate(self.journal,self.scope,video,"13")["pending_or_done"])

    def test_comment_auto_reply_collides_on_exact_target_and_staff_wins_until_armed(self):
        import hashlib,json
        from comments import ai_candidate,arm_ai_reply,command_status,finish,queue_ai_reply
        video="123456"
        item={"id":"13","uid":"42","author":"peer","text":"Test","posted":int(time.time()+1)}
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[])
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[item])
        c=ai_candidate(self.journal,self.scope,video,"13")
        revision=hashlib.sha256(json.dumps(["tiktok",self.gen,video,"13",c["posted"],c["arrival"],c["body"]],
            ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        data=dict(request=str(uuid4()),generation=self.gen,video=video,comment="13",text="AI reply",revision=revision)
        self.assertEqual(queue_ai_reply(self.journal,self.scope,"7",data),"queued")
        self.assertEqual(queue_ai_reply(self.journal,self.scope,"7",data),"queued")
        with self.assertRaises(Conflict):
            queue_ai_reply(self.journal,self.scope,"7",{**data,"request":str(uuid4()),"text":"Different AI text"})
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.assertFalse(arm_ai_reply(self.journal,self.scope,job,{**item,"uid":"53"}))
        staff={k:v for k,v in data.items() if k!="revision"}
        staff.update(request=str(uuid4()),text="Human reply")
        self.assertEqual(queue_reply(self.journal,self.scope,"10",staff),"queued")
        self.assertFalse(arm_ai_reply(self.journal,self.scope,job,item))
        self.assertEqual(command_status(self.journal,self.scope,"7",data["request"])["status"],"cancelled")
        human=self.journal.claim(set(),time.time(),scope=self.scope)
        with self.assertRaises(Conflict):
            queue_ai_reply(self.journal,self.scope,"7",{**data,"request":str(uuid4())})
        finish(self.journal,human,"cancelled")
        data["request"]=str(uuid4())
        self.assertEqual(queue_ai_reply(self.journal,self.scope,"7",data),"queued")
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.assertTrue(arm_ai_reply(self.journal,self.scope,job,item))
        self.assertFalse(arm_ai_reply(self.journal,self.scope,job,item))
        with self.assertRaises(Conflict):
            queue_reply(self.journal,self.scope,"10",{**staff,"request":str(uuid4())})
        finish(self.journal,job,"unknown")
        with self.assertRaises(Conflict):
            queue_ai_reply(self.journal,self.scope,"7",{**data,"request":str(uuid4())})
        self.assertEqual(queue_ai_reply(self.journal,self.scope,"7",data),"unknown")

    def test_comment_feed_is_bounded_and_contains_only_current_fresh_refs(self):
        from comments import ai_feed
        now=int(time.time())
        video="123456"
        def item(index,posted,owner=False):
            return {"id":str(index),"uid":"87" if owner else "42","author":"owner" if owner else "peer",
                    "text":"Private for classifier","posted":posted}
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[item(100,now-1)])
        with self.journal.transaction() as db:
            db.execute("UPDATE comment_watermarks SET started=? WHERE (tenant,account,generation)=(?,?,?)",
                (now-120,*self.scope,self.gen))
        save(self.journal,self.scope,self.gen,"owner",video,"Video",
             [item(101,now-95),item(102,now-3,owner=True),item(103,now+20)]+
             [item(n,now-3) for n in range(200,228)])
        first=ai_feed(self.journal,self.scope,self.gen,0,now-10)
        second=ai_feed(self.journal,self.scope,self.gen,first["through"],now-10)
        assert first["more"] and len(first["events"])==25 and not second["more"]
        combined=first["events"]+second["events"]
        assert [event["comment"] for event in combined]==[str(n) for n in range(200,228)]
        assert all(set(event)=={"seq","publication","comment","posted"} for event in combined)
        with self.assertRaises(Conflict):
            ai_feed(self.journal,self.scope,"a"*32,0,now-10)

    def test_comment_capability_needs_enabled_transport_and_current_receipt(self):
        from comments import ai_capability
        with closing(self.journal.connection()) as db,db:
            db.execute("""INSERT INTO comment_outbox(tenant,account,generation,request,operator,video,comment,body,status,receipt,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                       (*self.scope,"old",str(uuid4()),"7","123","13","Test","accepted","55",time.time()))
        self.assertFalse(ai_capability(self.journal,self.scope,can_read=True,can_reply=True)["comments_reply"])
        with closing(self.journal.connection()) as db,db:
            db.execute("UPDATE comment_outbox SET generation=?",(self.gen,))
        self.assertTrue(ai_capability(self.journal,self.scope,can_read=True,can_reply=True)["comments_reply"])
        self.assertFalse(ai_capability(self.journal,self.scope,can_read=True,can_reply=False)["comments_reply"])
        self.assertFalse(ai_capability(self.journal,self.scope,can_read=False,can_reply=True)["comments_reply"])

    def test_comment_identity_counter_and_scoped_reply(self):
        video="123456"
        native={"cid":"13","aweme_id":video,"text":"Test","create_time":int(time.time()+1),
                "user":{"unique_id":"peer","uid":"42"}}
        visible=[["/@peer","Test"]]
        self.assertEqual(verified_rows(video,visible,[native,{**native,"cid":"14"}]),[])
        self.assertEqual(verified_rows(video,visible*2,[native]),[])
        rows=verified_rows(video,visible,[native])
        self.assertEqual(rows[0]["id"],"13")
        self.journal.page(*self.scope,"thread",[{**row(12),"sender_uid":"42"}],previous="12")
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[])
        for _ in range(2):save(self.journal,self.scope,self.gen,"owner",video,"Video",rows)
        first=inbox(self.journal,self.scope,"7")
        self.assertEqual((len(first["comments"]),first["unread"]),(1,1))
        self.assertEqual(first["comments"][0]["thread"],"thread")
        seen(self.journal,self.scope,"7",self.gen,first["head"])
        self.assertEqual(inbox(self.journal,self.scope,"8")["unread"],1)
        data=dict(request=str(uuid4()),generation=self.gen,video=video,comment="13",text="Test reply")
        self.assertEqual(queue_reply(self.journal,self.scope,"7",data),"queued")
        self.assertEqual(queue_reply(self.journal,self.scope,"7",data),"queued")
        with self.assertRaises(Conflict):queue_reply(self.journal,self.scope,"7",{**data,"request":str(uuid4())})
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        self.assertEqual(job["kind"],"comment_reply")
        self.journal.recover(self.scope)
        self.assertEqual(command_status(self.journal,self.scope,"7",data["request"])["status"],"unknown")
        with self.assertRaises(LookupError):command_status(self.journal,self.scope,"8",data["request"])
