"""Cold starts must not serialize unrelated dialog sources (synthetic routes only)."""
import asyncio
import json
import os
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import async_playwright
from tenant_dialog_integrity_browser import BOOT, ROOT

ORIGIN = "https://crm.example"
IG = "/api/platform/integrations/instagram/dialogs"
TT = "/api/platform/integrations/tiktok/zernio/dialogs"
IG_SOURCE = "00000000-0000-0000-0000-000000000301"
TT_SOURCE = "00000000-0000-0000-0000-000000000302"
REVISION = "a" * 64
PROFILE_CAPABILITIES = {"modules":{"dialogs":True},"instagram_inbox":IG_SOURCE,
                        "tiktok_zernio_read":{"source_id":TT_SOURCE,"dialogs":True}}


@pytest.mark.parametrize("allow_social", [True, False])
def test_cold_start_parallel_dialog_sources(allow_social):
    async def run():
        gates={key:asyncio.Event() for key in ("whatsapp","instagram_tail")}
        seen={key:asyncio.Event() for key in gates}
        access={"ig":True}
        touched=[]
        docs=ROOT/"docs"
        async with async_playwright() as playwright:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            browser=await playwright.chromium.launch(executable_path=executable,args=["--no-sandbox"])
            page=await browser.new_page()
            page.set_default_timeout(7000)

            async def app_route(route):
                u=urlsplit(route.request.url)
                path=u.path
                q=parse_qs(u.query)
                if path=="/app":
                    html=re.sub(r"<script\b[^>]*>[\s\S]*?</script>","",(docs/"tenant-app.html").read_text(encoding="utf-8"))
                    inject=("profile.member.role='owner';profile.capabilities="+json.dumps(PROFILE_CAPABILITIES)
                            +";window.tenantProfileSnapshot=profile")
                    cfg=BOOT.replace("window.tenantProfileSnapshot=profile",inject)
                    cfg=cfg.replace("window.fetch=async(target,options={})=>{",
                        "const network=window.fetch.bind(window);window.fetch=async(target,options={})=>{"
                        "if(String(target).includes('/integrations/')||String(target).includes('/dialogs/preferences')"
                        "||new URL(target,location.href).pathname==='/api/platform/ai/dialogs')return network(target,options);")
                    return await route.fulfill(content_type="text/html",body=html.replace("</body>","<script>"+cfg+"</script></body>"))
                if path=="/api/platform/ai/dialogs/preferences":
                    return await route.fulfill(json={"success":True,"result":{
                        "channel":"" if allow_social else "connect:*","lifecycle":"all"}})
                if path=="/api/platform/ai/dialogs":
                    seen["whatsapp"].set()
                    await gates["whatsapp"].wait()
                    return await route.fulfill(json={"success":True,"result":{
                        "dialogs":[{"provider":"connect","lead_id":9,"channel_id":"wa","conversation_id":"C1",
                                    "customer_name":"WA ready","last_message_at":"2026-12-06T10:00:00Z"}],
                        "channels":[{"id":"connect:wa","name":"WhatsApp"}],"agents":[],"unread_count":0,"total_count":1,
                        "next_offset":None}})
                if path==IG:
                    touched.append("instagram")
                    if "queue_revision" in q:
                        # Watch must not return a tight success loop in this fixture.
                        return await route.fulfill(status=503)
                    if q.get("offset")==["100"]:
                        seen["instagram_tail"].set()
                        await gates["instagram_tail"].wait()
                        if not access["ig"]:
                            return await route.fulfill(status=403,json={"error":"access_revoked"})
                        return await route.fulfill(json={"dialogs":[],"next_offset":None})
                    row={"id":"ig1","title":"IG first page","updated":1796560000000000,
                         "work":{"source_revision":REVISION,"state":"waiting","revision":1}}
                    return await route.fulfill(json={"dialogs":[row],"next_offset":100})
                if path==TT:
                    touched.append("tiktok")
                    row={"thread":"tt1","journal_source_revision":REVISION,
                         "peer":{"verified":True,"display_name":"TT ready","username":"synthetic"},
                         "last_message_at":"2026-12-06T11:00:00Z"}
                    return await route.fulfill(json={"dialogs":[row],"next_before":None})
                return await route.abort()

            await page.route("**/*",app_route)
            await page.goto(ORIGIN+"/app?view=dialogs&lang=ru")
            for script in ("tenant-operator-i18n.js","tenant-instagram-dialogs.js",
                           "tenant-zernio-trial.js","tenant-operator-dialogs.js"):
                await page.add_script_tag(path=docs/script)
            await asyncio.wait_for(seen["whatsapp"].wait(),4)
            root=page.locator("#operatorRows")
            if allow_social:
                await asyncio.wait_for(seen["instagram_tail"].wait(),4)
                ig=root.get_by_text("IG first page",exact=True)
                tt=root.get_by_text("TT ready",exact=True)
                await ig.wait_for()
                await tt.wait_for()
                await page.evaluate("""()=>{
                    window.originalIG=document.querySelector('[data-instagram-dialog-rows] button');
                    window.originalTT=document.querySelector('[data-zernio-trial-rows] button');
                }""")
            else:
                assert touched==[]
            gates["whatsapp"].set()
            await root.get_by_text("WA ready",exact=True).wait_for()
            if allow_social:
                assert await page.evaluate("""()=>window.originalIG===document.querySelector('[data-instagram-dialog-rows] button')
                    &&window.originalTT===document.querySelector('[data-zernio-trial-rows] button')
                    &&Number(window.originalTT.style.order)<Number(document.querySelector('[data-open-operator]').style.order)""")
                access["ig"]=False
                gates["instagram_tail"].set()
                await ig.wait_for(state="detached")
                assert await tt.is_visible()
            else:
                assert touched==[]
            await browser.close()
    asyncio.run(run())
