"""Real desktop/mobile Chromium, synthetic employee card and network only."""
import asyncio
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
ORIGIN="https://roster.example"
TENANT="00000000-0000-4000-8000-000000000065"
SOURCE="00000000-0000-4000-8000-0000000000c9"
BINDING="a"*64
LEGACY="/api/platform/ai/dialogs/sources"
ROSTER="/api/platform/integrations/tiktok/zernio/dialogs/roster"


@pytest.mark.parametrize("width",[1366,390])
def test_owner_assigns_only_exact_current_tiktok_and_revoked_target_is_denied(width):
    async def exercise():
        saved=[32]
        revision=7
        available=True
        requests=[]
        base={"expected_tenant_id":TENANT,"expected_user_id":"11","source_id":SOURCE}
        legacy_sources=[
            {"name":"WhatsApp fixture","provider":"connect","source_id":"whatsapp-fixture","employee_ids":[31],
             "revision":3,"active":True},
            {"name":"Instagram fixture","provider":"instagram","source_id":"instagram-fixture","employee_ids":[],
             "revision":4,"active":True},
            {"name":"Old TikTok fixture","provider":"tiktok","source_id":SOURCE,"employee_ids":[31],
             "revision":9,"active":True},
        ]
        async with async_playwright() as tools:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            opts={"executable_path":executable} if executable else {}
            browser=await tools.chromium.launch(**opts,args=["--no-sandbox"])
            page=await browser.new_page(viewport={"width":width,"height":850})
            page.set_default_timeout(7000)

            async def respond(route):
                nonlocal revision,saved
                request=route.request
                url=urlsplit(request.url)
                if url.netloc!="roster.example":
                    return await route.abort()
                if url.path=="/app":
                    return await route.fulfill(content_type="text/html",body="""<!doctype html>
                       <meta name="viewport" content="width=device-width,initial-scale=1">
                       <main class="staff-panel"><section class="staff-section" id="scope"></section></main>""")
                requests.append((request.method,url.path,request.post_data_json if request.method=="POST" else None))
                if url.path==LEGACY:
                    assert request.method=="GET"
                    assert request.headers.get("x-tenant-id")==TENANT and request.headers.get("x-user-id")=="11"
                    return await route.fulfill(json={"success":True,"result":{"sources":legacy_sources}})
                if url.path!=ROSTER:
                    return await route.fulfill(status=404)
                if request.method=="GET":
                    assert {k:v[0] for k,v in parse_qs(url.query).items()}==base
                    if not available:
                        return await route.fulfill(status=404,json={"error":"unavailable"})
                if request.method=="POST":
                    cmd=request.post_data_json
                    assert cmd=={**base,"expected_binding_revision":BINDING,"expected_revision":revision,
                                 "employee_ids":cmd["employee_ids"]}
                    if 35 in cmd["employee_ids"]:
                        return await route.fulfill(status=403,json={"error":"employee_unavailable"})
                    saved=sorted(cmd["employee_ids"])
                    revision+=1
                return await route.fulfill(json={"source":{"source_id":SOURCE,"provider":"tiktok","active":True,
                   "employee_ids":saved,"revision":revision,"binding_revision":BINDING}})

            await page.route("**/*",respond)
            await page.goto(ORIGIN+"/app")
            await page.add_style_tag(path=ROOT/"docs"/"tenant-members-ui.css")
            await page.add_script_tag(path=ROOT/"docs"/"tenant-dialog-source-members.js")
            await page.evaluate("""() => {
                window.tenantI18n={language:'en'};
                window.openRoster=(tenant,source,actor,role,edited,capability)=>{
                  const container=document.querySelector('#scope');
                  const epoch=window.widgetEpoch=(window.widgetEpoch||0)+1;
                  container.replaceChildren();
                  document.dispatchEvent(new CustomEvent('tenant-member-card-open',{detail:{
                    member:{telegram_id:edited},profile:{role,tenant_id:tenant,telegram_id:actor,active:true},
                    zernioRoster:capability?{source_id:source}:null,container,isCurrent:()=>window.widgetEpoch===epoch,
                  }}));
                };
            }""")
            async def open_card(edited,role="owner",capability=True):
                await page.evaluate("args=>window.openRoster(...args)",[TENANT,SOURCE,11,role,edited,capability])

            scope=page.locator("#scope")
            choose=scope.get_by_role("button",name="Choose sources")
            save=scope.get_by_role("button",name="Save sources")
            tiktok=scope.get_by_role("checkbox",name="TikTok (Zernio)",exact=True)

            await open_card(31)
            await choose.click()
            assert not await scope.get_by_text("Old TikTok fixture",exact=True).count()
            assert await scope.get_by_role("checkbox",name="WhatsApp fixture").is_checked()
            assert not await scope.get_by_role("checkbox",name="Instagram fixture").is_checked()
            assert not await tiktok.is_checked()
            await tiktok.check()
            await save.click()
            await scope.get_by_text("Source assignments saved.",exact=True).wait_for()
            assert saved==[31,32] and revision==8
            assert [data for method,url,data in requests if method=="POST"]==[
                {**base,"employee_ids":[32,31],"expected_revision":7,"expected_binding_revision":BINDING}]

            await open_card(35)
            await choose.click()
            await tiktok.check()
            await save.click()
            await scope.get_by_text("The employee cannot view dialogues or their access was revoked.",exact=True).wait_for()
            assert saved==[31,32] and revision==8
            assert all(path==ROSTER for method,path,_ in requests if method=="POST")

            available=False
            await open_card(31)
            await scope.get_by_text("TikTok (Zernio) access settings are unavailable.",exact=True).wait_for()
            await choose.click()
            assert not await tiktok.count()
            assert not await scope.get_by_text("Old TikTok fixture",exact=True).count()
            assert await scope.get_by_role("checkbox",name="WhatsApp fixture").is_checked()

            request_count=len(requests)
            await open_card(31,role="admin")
            assert not await choose.count() and not await save.count()
            assert len(requests)==request_count

            # When the feature is off, preserve the legacy widget's contract.
            await open_card(31,capability=False)
            await choose.click()
            assert await scope.get_by_role("checkbox",name="Old TikTok fixture").is_checked()
            assert not await tiktok.count()
            assert requests[request_count:]==[("GET",LEGACY,None)]
            await browser.close()
    asyncio.run(exercise())
