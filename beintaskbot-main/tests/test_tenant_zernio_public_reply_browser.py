"""Use the production comments pane with only synthetic responses."""
import asyncio
import os
from urllib.parse import urlsplit

import pytest
from playwright.async_api import async_playwright
from tenant_dialog_integrity_browser import ROOT
from test_tenant_zernio_trial_browser import ORIGIN,PROFILE,REV,SOURCE,TRIAL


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
                    return await r.fulfill(content_type="text/html",body='<div id="list"></div><div id="detail"></div>')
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
                    return await r.fulfill(json={"posts":[{"video":"1234","source_revision":REV}]})
                return await r.abort()

            await page.route("**/*",route)
            await page.goto(ORIGIN+"/")
            await page.add_script_tag(path=ROOT/"docs/tenant-zernio-trial.js")
            await page.evaluate("""([member,source])=>tenantZernioTrial.mountComments(member,source,
                new AbortController().signal,{
                  list:document.querySelector('#list'),detail:document.querySelector('#detail'),select(){}
                })""",[PROFILE["member"],SOURCE])
            await page.get_by_role("button",name="1234").click()
            await page.get_by_text("Synthetic parent").wait_for()
            start=page.get_by_role("button",name="Ответить публично")
            if outcome=="disabled":
                assert not await start.count()
            else:
                assert await start.count()==1
                await start.click()
                await page.get_by_role("textbox",name="Публичный ответ в TikTok").fill("Synthetic reply")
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
