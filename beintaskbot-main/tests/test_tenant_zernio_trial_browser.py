"""Synthetic real browser exercise; all requests are intercepted locally."""
import asyncio
import json
import os
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import async_playwright

from tenant_dialog_integrity_browser import BOOT, ROOT

TENANT="00000000-0000-0000-0000-000000000065"
SOURCE="00000000-0000-0000-0000-0000000000c9"
GATEWAY="/api/platform/integrations/tiktok/dialogs"
TRIAL="/api/platform/integrations/tiktok/zernio/"
ORIGIN="https://crm.example"
REV="a"*64
PROFILE={"member":{"tenant_id":TENANT,"telegram_id":11,"role":"owner","permissions":["dialogs"],"active":True},
         "capabilities":{"modules":{"dialogs":True},"tiktok_gateway":True,"tiktok_inbox":SOURCE,
             "tiktok_zernio_read":{"source_id":SOURCE,"dialogs":True,"comments":True}}}


@pytest.mark.parametrize("width",[1366,390])
def test_owner_reads_both_existing_panes_and_never_polls_old_gateway(width):
    async def browser_test():
        docs=ROOT/"docs"
        observed=[]
        art=asyncio.Event()
        async with async_playwright() as tools:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            options={"executable_path":executable} if executable else {}
            browser=await tools.chromium.launch(**options,args=["--no-sandbox"])
            page=await browser.new_page(viewport={"width":width,"height":850})
            page.set_default_timeout(8000)

            async def route_(route):
                req=route.request
                url=urlsplit(req.url)
                path=url.path
                if url.netloc!="crm.example":
                    return await route.abort()
                if path=="/app":
                    html=re.sub(r"<script\b[^>]*>[\s\S]*?</script>","",(docs/"tenant-app.html").read_text())
                    cfg=BOOT.replace("window.tenantProfileSnapshot=profile","Object.assign(profile,"+json.dumps(PROFILE)+");window.tenantProfileSnapshot=profile")
                    cfg=cfg.replace("window.fetch=async(target,options={})=>{","const original=window.fetch.bind(window);window.fetch=async(target,options={})=>{if(String(target).startsWith('/api/platform/integrations/tiktok/'))return original(target,options);")
                    return await route.fulfill(content_type="text/html",body=html.replace("</body>","<script>"+cfg+"</script></body>"))
                if path==GATEWAY:
                    observed.append(("legacy",req.method,{}))
                    return await route.fulfill(status=500)
                if path.startswith(TRIAL):
                    q={k:v[0] for k,v in parse_qs(url.query).items()}
                    observed.append((path,req.method,q))
                    if path.endswith("/dialogs"):
                        if "thread" not in q:
                            return await route.fulfill(json={"dialogs":[{"thread":"Thread A","journal_source_revision":REV,
                                "last_message_at":"2026-12-05T13:00:00Z"}],"next_before":None})
                        await art.wait()
                        return await route.fulfill(json={"thread":"Thread A","journal_source_revision":REV,
                            "messages":[{"message":"m1","body":"Synthetic DM <img src=x>","sent_at":"2026-12-05T13:00:00Z","attachments":[]}],
                            "read_only":True,"next_before":None})
                    if "post" not in q:
                        return await route.fulfill(json={"posts":[{"video":"Synthetic post","source_revision":REV}],"next_before":None})
                    comments=[{"comment":"reply","text":"Synthetic threaded reply"}] if q.get("parent") else [
                        {"comment":"root","text":"Synthetic top-level comment"}]
                    return await route.fulfill(json={"comments":comments,"next_after":None})
                return await route.abort()

            await page.route("**/*",route_)
            await page.goto(ORIGIN+"/app?view=dialogs&lang=ru")
            for script in ("tenant-operator-i18n.js","tenant-dialog-company.js","tenant-tiktok-comments.js",
                           "tenant-tiktok-dialogs.js","tenant-zernio-trial.js","tenant-operator-dialogs.js"):
                await page.add_script_tag(path=str(docs/script))
            await page.get_by_role("button",name="Thread A",exact=False).click()
            assert not await page.locator("#operatorConversationContent textarea").count()
            art.set()
            await page.get_by_text("Synthetic DM <img src=x>",exact=True).wait_for()
            assert not await page.locator("#operatorConversationContent img[src=x]").count()
            if width < 900:
                await page.get_by_role("button",name="Назад к диалогам").click()
            await page.locator("#operatorInboxModes").get_by_role("button",name="Комментарии").click()
            await page.get_by_role("button",name="Synthetic post").click()
            await page.get_by_text("Synthetic top-level comment").wait_for()
            await page.get_by_role("button",name="Ответы").first.click()
            await page.get_by_text("Synthetic threaded reply").wait_for()
            await page.evaluate("document.dispatchEvent(new Event('tenant-auth-invalid'))")
            assert not await page.get_by_text("Synthetic top-level comment").count()
            assert not await page.get_by_text("Thread A").count()
            assert [e for e in observed if e[0]=="legacy"] == []
            assert {e[0] for e in observed}=={TRIAL+"dialogs",TRIAL+"comments"}
            assert all(method=="GET" and query["channel_id"]==SOURCE and query["expected_tenant_id"]==TENANT
                and query["expected_user_id"]=="11" for _,method,query in observed)
            await browser.close()

    asyncio.run(browser_test())
