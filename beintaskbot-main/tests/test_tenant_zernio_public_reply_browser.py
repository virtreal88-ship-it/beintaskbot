"""Use the production comments pane with only synthetic responses."""
import asyncio
import os
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright
from tenant_dialog_integrity_browser import ROOT
from test_tenant_zernio_trial_browser import ORIGIN,PROFILE,REV,SOURCE,TRIAL
from test_tenant_zernio_trial_browser import test_staff_work_hints_and_revocation


@pytest.mark.parametrize("width,outcome",[(1366,"confirmed"),(390,"unknown"),(390,"disabled")])
def test_manual_reply_is_explicit_targeted_and_never_auto_retried(width,outcome):
    async def run():
        posts=[]
        loaded=[]
        async with async_playwright() as driver:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            browser=await driver.chromium.launch(executable_path=executable,args=["--no-sandbox"])
            page=await browser.new_page(viewport={"width":width,"height":720})
            page.set_default_timeout(7500)

            async def route(r):
                req=r.request
                url=urlsplit(req.url)
                if url.path=="/":
                    return await r.fulfill(content_type="text/html",body='<div id="list"></div><div id="detail"><div id="footer"></div></div>')
                if url.path==TRIAL+"comments/reply":
                    assert req.method=="POST"
                    body=req.post_data_json
                    posts.append(body)
                    assert body["post"]=="1234" and body["comment"]=="2345"
                    assert body["expected_source_revision"]==REV and body["text"]=="Synthetic reply"
                    return await r.fulfill(json={"request_id":body["request_id"],"state":outcome})
                if url.path==TRIAL+"comments" and "parent=" in url.query:
                    loaded.append(url.query)
                    return await r.fulfill(json={"comments":[{"comment":"4567","text":"Confirmed reply visible"}]})
                if url.path==TRIAL+"comments" and "post=" in url.query:
                    return await r.fulfill(json={"read_only":outcome=="disabled","comments":[
                       {"comment":"2345","text":"Synthetic parent","public_reply_revision":REV},
                       {"comment":"3456","text":"No action for this row"}]})
                if url.path==TRIAL+"comments":
                    return await r.fulfill(json={"posts":[{"video":"1234","title":"Synthetic post","source_revision":REV}]})
                return await r.abort()

            await page.route("**/*",route)
            await page.goto(ORIGIN+"/")
            await page.add_script_tag(path=ROOT/"docs/tenant-zernio-trial.js")
            await page.evaluate("""([member,source])=>tenantZernioTrial.mountComments(member,source,
                new AbortController().signal,{
                  list:document.querySelector('#list'),detail:document.querySelector('#detail'),
                  footer:document.querySelector('#footer'),select(){}
                })""",[PROFILE["member"],SOURCE])
            await page.get_by_role("button",name="Synthetic post").click()
            assert not await page.get_by_text("1234",exact=True).count()
            await page.get_by_text("Synthetic parent").wait_for()
            start=page.get_by_role("button",name="Ответить публично")
            if outcome=="disabled":
                assert not await start.count()
            else:
                assert await start.count()==1
                await start.click()
                await page.locator("#footer").get_by_role("textbox",name="Публичный ответ в TikTok").fill("Synthetic reply")
                assert not posts
                submit=page.get_by_role("button",name="Опубликовать ответ")
                await submit.click()
                if outcome=="confirmed":
                    await page.get_by_text("TikTok принял ответ.").wait_for()
                    await page.get_by_text("Confirmed reply visible").wait_for()
                    assert len(loaded)==1
                else:
                    await page.get_by_text("Отправка не подтверждена.",exact=False).wait_for()
                    assert await submit.is_disabled()
                assert len(posts)==1
            await browser.close()
    asyncio.run(run())


@pytest.mark.parametrize("width,staff",[(1366,False),(390,False),(1366,True),(390,True)])
def test_comment_tabs_keep_publications_and_composers_separate(width,staff):
    import json
    import re
    from tenant_dialog_integrity_browser import BOOT

    async def run():
        docs=ROOT/"docs"
        profile={**PROFILE,"capabilities":{**PROFILE["capabilities"],"instagram_inbox":SOURCE}}
        if staff:
            profile["member"]={**profile["member"],"role":"operator","telegram_id":31}
            profile["capabilities"]["tiktok_zernio_read"]={"source_id":SOURCE,"comments":True,"dialogs":False}
        observed=[]
        instagram="/api/platform/integrations/instagram/comments"
        async with async_playwright() as tools:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            browser=await tools.chromium.launch(executable_path=executable,args=["--no-sandbox"])
            page=await browser.new_page(viewport={"width":width,"height":850})
            page.set_default_timeout(8000)

            async def route(r):
                url=urlsplit(r.request.url)
                if url.path=="/app":
                    html=re.sub(r"<script\b[^>]*>[\s\S]*?</script>","",(docs/"tenant-app.html").read_text(encoding="utf8"))
                    cfg=BOOT+"document.querySelectorAll('aside details[open]').forEach(node=>node.open=false);"
                    cfg=cfg.replace("window.tenantProfileSnapshot=profile",
                        "Object.assign(profile,"+json.dumps(profile)+");window.tenantProfileSnapshot=profile")
                    cfg=cfg.replace("window.fetch=async(target,options={})=>{",
                        "const fetchNative=window.fetch.bind(window);window.fetch=async(target,options={})=>{"
                        "if(String(target).includes('/comments'))return fetchNative(target,options);")
                    return await r.fulfill(content_type="text/html",body=html.replace("</body>","<script>"+cfg+"</script></body>"))
                if url.path==instagram:
                    assert r.request.method=="GET"
                    observed.append("instagram")
                    return await r.fulfill(json={"items":[{"media":"987654","id":"11","caption":"Instagram spring",
                        "username":"spring_ig","body":"Instagram reader <img src=x>","created":1796619000}],
                        "generation":"test","sync_status":"ok","can_reply":True})
                if url.path==TRIAL+"comments":
                    assert r.request.method=="GET"
                    observed.append("tiktok")
                    payload=({"posts":[{"video":"1234","title":"TikTok winter","source_revision":REV},
                                       {"video":"5678","source_revision":REV}]}
                             if "post=" not in url.query else
                             {"read_only":False,"comments":[{"comment":"2345","text":"TikTok reader",
                                "public_reply_revision":REV}]})
                    return await r.fulfill(json=payload)
                return await r.abort()

            await page.route("**/*",route)
            await page.goto(ORIGIN+"/app?view=dialogs&lang=ru")
            for script in ("tenant-operator-i18n.js","tenant-comment-publications.js",
                           "tenant-instagram-comments.js","tenant-zernio-trial.js","tenant-operator-dialogs.js"):
                await page.add_script_tag(path=docs/script)
            modes=page.locator("#operatorInboxModes")
            assert await modes.get_by_role("button").all_text_contents()==["Чаты","Непрочитанные","Комментарии TikTok","Комментарии Instagram"]
            await modes.get_by_role("button",name="Комментарии TikTok",exact=True).click()
            posts=page.locator("#operatorCommentPublications")
            video=posts.get_by_role("button",name="TikTok winter TikTok")
            await video.wait_for()
            assert await video.evaluate("(e)=>Math.abs(e.clientWidth-e.closest('#operatorCommentPublications').clientWidth)<=2")
            await posts.get_by_role("button",name="Без названия TikTok").wait_for()
            assert not await posts.get_by_text("1234",exact=True).count()
            post=posts.get_by_role("button",name="Instagram spring Instagram")
            assert not await post.count()
            assert await page.locator("#operatorFiltersToggle").is_visible()
            assert await page.locator("#operatorSearch").is_visible()
            assert not await page.locator("#operatorListScroll").is_visible()
            assert await video.locator(".operator-publication-platform").inner_text()=="TikTok"
            await video.click()
            detail=page.locator("#operatorPublicationConversation")
            bubble=detail.get_by_text("TikTok reader",exact=True)
            await bubble.wait_for()
            if width<900:
                await bubble.dispatch_event("pointerdown",{"pointerType":"touch","isPrimary":True,"pointerId":7,"clientX":140,"clientY":160})
                await detail.locator(".operator-comment-actions-popup[open]").wait_for()
                await bubble.dispatch_event("pointerup",{"pointerType":"touch","isPrimary":True,"pointerId":7})
            else:
                await bubble.click(button="right")
            await detail.get_by_role("button",name="Ответить публично",exact=True).click()
            assert await detail.locator(".operator-publication-footer textarea").is_visible()
            assert await detail.locator(".operator-publication-footer [type=submit]").is_visible()
            assert await detail.locator("[data-publication-caption]").text_content()=="TikTok winter"
            await detail.locator(".operator-publication-footer").get_by_role("textbox").fill("Not sent")
            if width<900:
                await detail.get_by_role("button",name="К публикациям").click()
            await modes.get_by_role("button",name="Комментарии Instagram",exact=True).click()
            await post.wait_for()
            assert await post.locator(".operator-publication-platform").inner_text()=="Instagram"
            assert not await posts.get_by_text("TikTok winter",exact=True).count()
            await post.click()
            assert await detail.locator(".operator-publication-provider:visible").get_by_text("TikTok reader",exact=True).count()==0
            await detail.get_by_text("@spring_ig",exact=True).wait_for()
            await detail.get_by_text("Instagram reader <img src=x>",exact=True).wait_for()
            assert await detail.locator(".operator-publication-provider:visible [data-publication-caption]").text_content()=="Instagram spring"
            assert not await detail.locator("img[src=x]").count()
            await detail.get_by_role("button",name="Ответить публично").click()
            footer=detail.locator(".operator-publication-provider:visible .operator-publication-footer")
            assert await footer.get_by_role("textbox").input_value()==""
            assert await footer.get_by_role("button",name="Опубликовать ответ").is_disabled()
            await footer.get_by_role("textbox").fill("Draft for Instagram")
            assert await footer.get_by_role("button",name="Опубликовать ответ").is_enabled()
            if width<900:
                await detail.get_by_role("button",name="К публикациям").click()
            await modes.get_by_role("button",name="Чаты",exact=True).click()
            assert not await detail.is_visible()
            assert await page.locator("#operatorFiltersToggle").is_visible()
            assert "instagram" in observed and "tiktok" in observed
            await browser.close()
    asyncio.run(run())


# Reuse the isolated desktop/mobile Chromium job for the Direct task entrypoint.
from test_tenant_zernio_task_browser import test_exact_task_origin_is_offered_only_for_accepted_reader  # noqa: E402,F401
