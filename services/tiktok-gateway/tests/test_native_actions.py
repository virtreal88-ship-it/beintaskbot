import asyncio
import base64
import os
import sys
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from playwright.async_api import async_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from comments import NativeComments,command_status,publish,queue_reply,save
from journal import Conflict
from outgoing_media import upload
from test_gateway import Store,row


class NativeActions(Store,unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.api=await async_playwright().start()
        self.addAsyncCleanup(self.api.stop)
        self.browser=await self.api.chromium.launch(channel=os.getenv("TIKTOK_TEST_BROWSER","chrome"))
        self.addAsyncCleanup(self.browser.close)
        ctx=await self.browser.new_context()
        self.page=await ctx.new_page()
        self.runtime=SimpleNamespace(owner="owner",scope=self.scope,journal=self.journal,dispatch_access=AsyncMock(return_value=True))
        self.seed()
        self.journal.bind_peer(*self.scope,"thread","peer")
        self.gen=self.journal.thread_proof(*self.scope,"thread")["generation"]

    async def test_only_nested_public_reply_can_submit_and_correlate(self):
        await self.check_public_reply()

    async def test_automatic_comment_needs_separate_live_lease_and_exact_click(self):
        await self.check_public_reply(automatic=True)

    async def test_revoked_comment_lease_cannot_click(self):
        await self.check_public_reply(automatic=True,revoked=True)

    async def check_public_reply(self,*,automatic=False,revoked=False):
        video="12345"
        comment={"cid":"778","aweme_id":video,"text":"Test body","create_time":int(time.time()),"user":{"unique_id":"peer","uid":"4"}}
        published=[]
        async def route(r):
            path=r.request.url
            if path.endswith("/api/comment/list/"):
                return await r.fulfill(json={"comments":[comment]})
            if path.endswith("/api/comment/publish/") and r.request.method=="POST":
                published.append(r.request.post_data)
                return await r.fulfill(json={"status_code":0,"comment":{**comment,"text":"Public test","cid":"789",
                    "reply_id":"778","user":{"unique_id":"owner","uid":"5"}}})
            if path.endswith("/video/"+video):
                html="""<div contenteditable="true" role="textbox"></div><button data-e2e="comment-post">Top-level post</button>
                  <div class="DivCommentObjectWrapper"><div class="DivCommentItemWrapper">
                  <div data-e2e="comment-username-1"><a href="/@peer">Peer</a></div>
                  <span data-e2e="comment-level-1">Test body</span><button data-e2e="comment-reply-1" onclick="reply.hidden=false">Reply</button></div>
                  <div id="reply" hidden><div data-e2e="comment-reply-input"><div id="draft" contenteditable="true" role="textbox"></div></div>
                  <button data-e2e="comment-reply-post" onclick="fetch('/api/comment/publish/',{method:'POST',body:draft.innerText})">Post reply</button></div>
                  </div><script>fetch('/api/comment/list/')</script>"""
                return await r.fulfill(body=html,content_type="text/html")
            return await r.abort()
        await self.page.context.route("**/*",route)
        if automatic:
            save(self.journal,self.scope,self.gen,"owner",video,"Video",[])
            with self.journal.transaction() as db:
                db.execute("UPDATE comment_watermarks SET started=? WHERE (tenant,account,generation)=(?,?,?)",
                           (time.time()-5,*self.scope,self.gen))
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[dict(id="778",uid="4",author="peer",text="Test body",posted=comment["create_time"])])
        data=dict(request=str(uuid4()),video=video,comment="778",text="Public test",generation=self.gen)
        if automatic:
            import hashlib,json
            from comments import ai_candidate,queue_ai_reply
            c=ai_candidate(self.journal,self.scope,video,"778")
            exact=["tiktok",self.gen,video,"778",c["posted"],c["arrival"],c["body"]]
            data["revision"]=hashlib.sha256(json.dumps(exact,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
            queue_ai_reply(self.journal,self.scope,"7",data)
            self.runtime.comment_ai_dispatch_access=AsyncMock(return_value=not revoked)
        else:
            queue_reply(self.journal,self.scope,"7",data)
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        with patch("railway_runtime.inbox_identity",AsyncMock(return_value="owner")):
            if revoked:
                from journal import Conflict
                with self.assertRaises(Conflict):
                    await publish(self.runtime,self.page,job)
            else:
                await publish(self.runtime,self.page,job)
        self.assertEqual(published,[] if revoked else ["Public test"])
        self.assertEqual(command_status(self.journal,self.scope,"7",data["request"]),
                         {"status":"cancelled","receipt":None} if revoked else {"status":"accepted","receipt":"789"})
        if automatic:
            self.runtime.comment_ai_dispatch_access.assert_awaited_once()

    async def test_delayed_comment_panel_on_selected_suite_video(self):
        video="54321"
        data={"cid":"110","aweme_id":video,"text":"Visible comment","create_time":int(time.time()),
              "user":{"unique_id":"peer","uid":"4"}}
        visited=[]
        async def route(r):
            from urllib.parse import urlsplit
            path=urlsplit(r.request.url).path
            visited.append(path)
            if path=="/business-suite/comments":
                return await r.fulfill(content_type="text/html",body="""
                    <div data-testid="video-list-index-x-1111">First video</div>
                    <div data-testid="video-list-index-x-54321">Selected video</div>""")
            if path=="/@owner/video/"+video:
                return await r.fulfill(content_type="text/html",body="""
                    <button hidden data-e2e="comment-icon">Comments</button>
                    <div id="list" hidden class="DivCommentItemWrapper">
                      <div data-e2e="comment-username-1"><a href="/@peer">Peer</a></div>
                      <span data-e2e="comment-level-1">Visible comment</span></div>
                    <script>const button=document.querySelector('button');
                    setTimeout(()=>button.hidden=false,350);
                    button.onclick=async()=>{await fetch('/api/comment/list/?aweme_id=54321');list.hidden=false}</script>""")
            if path=="/api/comment/list/":
                return await r.fulfill(json={"status_code":0,"comments":[data]})
            return await r.abort()
        await self.page.context.route("**/*",route)
        reader=NativeComments(self.page)
        self.addAsyncCleanup(reader.close)
        _,selected=await reader.open("owner",index=1)
        self.assertEqual((selected,reader.title,[r["id"] for r in reader.rows]),(video,"Selected video",["110"]))
        self.assertNotIn("/@owner/video/1111",visited)

    async def test_scroll_collects_verified_comments_from_second_panel_page(self):
        video="54321"
        native=[{"cid":str(i),"aweme_id":video,"text":f"Body {i}","create_time":int(time.time()),
                 "user":{"unique_id":"peer","uid":"4"}} for i in (110,111)]
        async def route(req):
            if "/api/comment/list/" in req.request.url:
                return await req.fulfill(json={"status_code":0,"comments":native})
            await req.fulfill(content_type="text/html",body="""
                <div id="box" style="height:60px;overflow-y:auto"><div class="DivCommentItemWrapper" style="height:120px">
                <span data-e2e="comment-username-1"><a href="/@peer">Peer</a></span>
                <span data-e2e="comment-level-1">Body 110</span></div></div>
                <script>fetch('/api/comment/list/?aweme_id=54321');
                box.onscroll=()=>{if(box.children.length===1){const r=box.firstElementChild.cloneNode(true);
                r.querySelector('[data-e2e=comment-level-1]').textContent='Body 111';box.append(r)}}</script>""")
        await self.page.context.route("**/*",route)
        reader=NativeComments(self.page)
        self.addAsyncCleanup(reader.close)
        await reader.open("owner",target=video,find_comment="111")
        self.assertEqual([item["id"] for item in reader.rows],["110","111"])

    async def test_comment_refresh_preempted_by_send_keeps_exact_target(self):
        import asyncio
        from comments import scan
        self.runtime.requested_video="333"
        with patch.object(NativeComments,"open",AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):
                await scan(self.runtime,self.page)
        self.assertEqual(self.runtime.requested_video,"333")
        self.assertEqual(self.runtime.comments_due,0)

    async def test_empty_result_is_confirmed_for_exact_video(self):
        async def route(r):
            if "/api/comment/list/" in r.request.url:
                return await r.fulfill(json={"status_code":0,"comments":[],"total":0,"has_more":0})
            return await r.fulfill(content_type="text/html",body="""
                <button data-e2e="comment-icon" onclick="fetch('/api/comment/list/?aweme_id=333')">Comments</button>""")
        await self.page.context.route("**/*",route)
        reader=NativeComments(self.page)
        self.addAsyncCleanup(reader.close)
        _,video=await reader.open("owner",target="333")
        self.assertEqual((video,reader.rows,reader.empty_videos),("333",[],{"333"}))

    async def photo_job(self, onchange):
        """Exercise the shipped picker and journal without contacting TikTok."""
        png=b"\x89PNG\r\n\x1a\nfixture"
        file={"mime":"image/png","data":base64.b64encode(png).decode()}
        request=str(uuid4())
        self.journal.transition(*self.scope,"thread","7","accept",0)
        self.journal.queue(*self.scope,request,"thread","[Photo]",operator="7",attachment=file)
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        await self.page.route("**/*",lambda route:route.fulfill(content_type="text/html",body="""
          <div data-e2e="dm-new-conversation-item" aria-selected="true" data-conv-id="thread"></div>
          <div data-e2e="dm-new-media-btn"><label for="file">Attach</label></div><input id="file" type="file" accept="image/*">
          <div data-e2e="dm-new-select-media-modal"></div><output></output>
          <script>file.onchange=()=>{document.querySelector('output').textContent=file.files[0].type;ON_CHANGE}</script>""".replace("ON_CHANGE",onchange)))
        await self.page.goto("https://www.tiktok.com/business-suite/messages")
        return png,request,job

    async def test_photo_native_filechooser_and_exact_echo(self):
        png,request,job=await self.photo_job("""
            setTimeout(()=>{
              const button=document.createElement('button');
              button.type='button';button.textContent='Send';
              button.onclick=()=>window.confirms=(window.confirms||0)+1;
              document.querySelector('[data-e2e="dm-new-select-media-modal"]').append(button);
            },250)
        """)
        history_reads=0
        def sync(*args,**kwargs):
            nonlocal history_reads
            history_reads+=1
            self.assertEqual(self.journal.command(*self.scope,request)["status"],"submitted")
            if history_reads==1:
                from web_history import PendingMessageIdentity
                raise PendingMessageIdentity("Uploading photo has no permanent ID")
            if self.journal.checkpoint(*self.scope,"thread")=="12":
                self.journal.page(*self.scope,"thread",[row(12),{**row(13,"[Photo]","owner"),"kind":"image"}],previous="12")
        async def capture(*args):
            self.journal.save_media(*self.scope,"thread","13","image/png",png)
        with patch("outgoing_media.sync_open_thread",AsyncMock(side_effect=sync)),patch("outgoing_media.capture_media",capture):
            receipt=await upload(self.runtime,self.page,self.page,job,"12","peer")
        self.journal.complete_send(job,receipt)
        self.assertEqual(await self.page.locator("output").inner_text(),"image/png")
        self.assertEqual(await self.page.evaluate("window.confirms"),1)
        self.assertEqual(history_reads,2)
        self.assertEqual(self.journal.command(*self.scope,request),{"status":"accepted","receipt":"13"})

    async def test_preview_reencoded_photo_and_mp4_have_one_exact_echo(self):
        picture=await self.page.evaluate("""()=>{
            const canvas=document.createElement('canvas');canvas.width=canvas.height=16;
            const ctx=canvas.getContext('2d');ctx.fillStyle='red';ctx.fillRect(0,0,16,16);
            return ['image/png','image/webp'].map(m=>canvas.toDataURL(m).split(',')[1]);
        }""")
        png,webp=map(base64.b64decode,picture)
        mp4=(Path(__file__).parent/'fixtures'/'red-16px.mp4').read_bytes()
        for mime,kind,label,sample in (("image/png","image","[Photo]",png),("video/mp4","video","[Video]",mp4)):
            with self.subTest(kind=kind):
                # Use a new thread so that a previous image cannot serve as a receipt.
                thread="thread-"+kind
                self.journal.page(*self.scope,thread,[row(12)],previous=None)
                self.journal.bind_peer(*self.scope,thread,"peer")
                self.journal.transition(*self.scope,thread,"7","accept",0)
                request=str(uuid4())
                self.journal.queue(*self.scope,request,thread,label,operator="7",attachment={
                    "mime":mime,"data":base64.b64encode(sample).decode()})
                job=self.journal.claim(set(),time.time(),scope=self.scope)
                # The site's own preview exposes the exact bytes later rendered by TikTok.
                rendered=webp if kind=="image" else sample
                result_mime="image/webp" if kind=="image" else mime
                tag="img" if kind=="image" else "video"
                await self.page.route("**/business-suite/messages", lambda r:r.fulfill(content_type="text/html",body=f"""
                    <div data-e2e="dm-new-conversation-item" aria-selected="true" data-conv-id="{thread}"></div>
                    <div data-e2e="dm-new-media-btn"><label for="f">Attach</label></div>
                    <section role="log" data-e2e="dm-new-message-list"><div data-e2e="dm-new-chat-item">
                    <a href="/@peer">Peer</a><i id="more-action-icon-msg-12"></i><span data-e2e="dm-new-message-text">same incoming text</span></div></section>
                    <input type="file" id="f" accept="image/png,video/mp4"><div role="dialog" hidden>
                    <{tag}></{tag}><button data-e2e="dm-new-send-media-btn">Send</button></div>
                    <script>const modal=document.querySelector('[role=dialog]');
                    f.onchange=()=>{{modal.hidden=false;modal.querySelector('{tag}').src=URL.createObjectURL(
                    new Blob([Uint8Array.from(atob('{base64.b64encode(rendered).decode()}'), c=>c.charCodeAt(0))],{{type:'{result_mime}'}}))}};
                    modal.querySelector('button').onclick=()=>{{
                        const item=document.createElement('div');item.dataset.e2e='dm-new-chat-item';
                        item.innerHTML='<a href="/@owner">Owner</a><i id="more-action-icon-msg-13"></i><div data-e2e="dm-new-image-card"></div>';
                        item.lastChild.append(modal.querySelector('{tag}').cloneNode());
                        document.querySelector('[role=log]').append(item);
                        modal.hidden=true;window.sent=(window.sent||0)+1;
                    }};</script>"""))
                await self.page.goto("https://www.tiktok.com/business-suite/messages")
                receipt=await upload(self.runtime,self.page,self.page,job,"12","peer")
                self.assertEqual(self.journal.media(*self.scope,thread,"13"),(result_mime,rendered))
                self.journal.complete_send(job,receipt)
                self.assertEqual(await self.page.evaluate("window.sent"),1)
                self.assertEqual(self.journal.command(*self.scope,request),{"status":"accepted","receipt":"13"})
                await self.page.unroute("**/business-suite/messages")

    async def test_unmarked_native_preview_with_icon_only_send(self):
        _,request,job=await self.photo_job("""
            const dialog=document.createElement('div');
            dialog.setAttribute('role','dialog');
            dialog.innerHTML='<img alt="preview"><button data-e2e="dm-new-send-media-btn"><svg></svg></button>';
            dialog.querySelector('button').onclick=()=>{window.confirms=(window.confirms||0)+1;dialog.remove()};
            document.body.append(dialog);
        """)
        await self.page.evaluate("""()=>{const button=document.createElement('button');
            button.dataset.e2e='dm-new-send-media-btn';button.textContent='Send';
            button.onclick=()=>window.otherClicked=true;document.body.append(button)}""")
        with patch("outgoing_media.sync_open_thread",AsyncMock(side_effect=TimeoutError)):
            result=await upload(self.runtime,self.page,self.page,job,"12","peer")
        self.journal.complete_send(job,result)
        self.assertEqual(await self.page.evaluate("window.confirms"),1)
        self.assertFalse(await self.page.evaluate("!!window.otherClicked"))
        self.assertEqual(self.journal.command(*self.scope,request)["status"],"submitted")

    async def test_preexisting_media_preview_does_not_submit_or_replace_file(self):
        _,_,job=await self.photo_job("")
        await self.page.evaluate("""()=>{const d=document.createElement('div');d.setAttribute('role','dialog');
            d.innerHTML='<button data-e2e="dm-new-send-media-btn">Send</button>';
            d.querySelector('button').onclick=()=>window.clicked=true;document.body.append(d)}""")
        with self.assertRaises(Conflict):
            await upload(self.runtime,self.page,self.page,job,"12","peer")
        self.assertFalse(job.get("_click_attempted"))
        self.assertFalse(await self.page.evaluate("!!window.clicked"))
        self.assertEqual(await self.page.locator('output').inner_text(),"")

    async def test_file_selected_without_confirmation_or_echo_remains_unknown(self):
        _,request,job=await self.photo_job("")
        with patch("outgoing_media.sync_open_thread",AsyncMock(side_effect=TimeoutError)):
            receipt=await upload(self.runtime,self.page,self.page,job,"12","peer")
        self.assertIsNone(receipt)
        self.assertTrue(job["_click_attempted"])
        self.assertEqual(self.journal.command(*self.scope,request)["status"],"sending")
        self.journal.complete_send(job,receipt)
        self.assertEqual(self.journal.command(*self.scope,request)["status"],"unknown")
        self.assertNotEqual((self.journal.claim(set(),time.time(),scope=self.scope) or {}).get("kind"),"send")
