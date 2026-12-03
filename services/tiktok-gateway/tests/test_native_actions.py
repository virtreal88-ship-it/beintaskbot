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
        save(self.journal,self.scope,self.gen,"owner",video,"Video",[dict(id="778",uid="4",author="peer",text="Test body",posted=comment["create_time"])])
        data=dict(request=str(uuid4()),video=video,comment="778",text="Public test",generation=self.gen)
        queue_reply(self.journal,self.scope,"7",data)
        job=self.journal.claim(set(),time.time(),scope=self.scope)
        with patch("railway_runtime.inbox_identity",AsyncMock(return_value="owner")):
            await publish(self.runtime,self.page,job)
        self.assertEqual(published,["Public test"])
        self.assertEqual(command_status(self.journal,self.scope,"7",data["request"]),{"status":"accepted","receipt":"789"})

    async def test_photo_native_filechooser_and_exact_echo(self):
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
          <script>file.onchange=()=>document.querySelector('output').textContent=file.files[0].type</script>"""))
        await self.page.goto("https://www.tiktok.com/business-suite/messages")
        def sync(*args,**kwargs):
            if self.journal.checkpoint(*self.scope,"thread")=="12":
                self.journal.page(*self.scope,"thread",[row(12),{**row(13,"[Photo]","owner"),"kind":"image"}],previous="12")
        async def capture(*args):
            self.journal.save_media(*self.scope,"thread","13","image/png",png)
        with patch("outgoing_media.sync_open_thread",AsyncMock(side_effect=sync)),patch("outgoing_media.capture_media",capture):
            receipt=await upload(self.runtime,self.page,self.page,job,"12","peer")
        self.journal.complete_send(job,receipt)
        self.assertEqual(await self.page.locator("output").inner_text(),"image/png")
        self.assertEqual(self.journal.command(*self.scope,request),{"status":"accepted","receipt":"13"})
