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
THREAD="opaque-thread-not-a-participant-name"
UNKNOWN="opaque-unknown-trial-thread"
PEER={"verified":True,"display_name":"Verified synthetic participant","username":"synthetic_peer"}
PROFILE={"member":{"tenant_id":TENANT,"telegram_id":11,"role":"owner","permissions":["dialogs"],"active":True},
         "capabilities":{"modules":{"dialogs":True},"tiktok_gateway":True,"tiktok_inbox":SOURCE,
             "tiktok_zernio_read":{"source_id":SOURCE,"dialogs":True,"comments":True}}}


@pytest.mark.parametrize("width",[1366,390])
@pytest.mark.parametrize("actions",[False, True, "conflict"])
def test_owner_reads_both_existing_panes_and_never_polls_old_gateway(width,actions):
    browser_instances=[]
    async def browser_test():
        docs=ROOT/"docs"
        observed=[]
        commands=[]
        work={"state":"waiting","operator":None,"revision":1}
        work_actions=["accept"]
        work_events=[]
        notes=[]
        document_actions=[]
        delayed_notes={"on":False}
        notes_waiting=asyncio.Event()
        release_notes=asyncio.Event()
        newly_arrived=[]
        art=asyncio.Event()
        preview=""
        unread={}
        async with async_playwright() as tools:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            options={"executable_path":executable} if executable else {}
            browser=await tools.chromium.launch(**options,args=["--no-sandbox"])
            browser_instances.append(browser)
            page=await browser.new_page(viewport={"width":width,"height":850},is_mobile=width<900,has_touch=width<900,
                                        timezone_id="Asia/Baku")
            page.on("pageerror",lambda error:print("TIKTOK_BROWSER_ERROR",str(error)))
            page.set_default_timeout(8000)
            if actions:
                await page.clock.install()

            async def route_(route):
                req=route.request
                url=urlsplit(req.url)
                path=url.path
                if url.netloc!="crm.example":
                    return await route.abort()
                if path=="/app":
                    html=re.sub(r"<script\b[^>]*>[\s\S]*?</script>","",(docs/"tenant-app.html").read_text())
                    cfg=BOOT.replace("window.tenantProfileSnapshot=profile","Object.assign(profile,"+json.dumps(PROFILE)+");window.tenantProfileSnapshot=profile")
                    cfg=cfg.replace("window.fetch=async(target,options={})=>{","const original=window.fetch.bind(window);window.fetch=async(target,options={})=>{if(String(target).startsWith('/api/platform/integrations/tiktok/')||String(target)==='/api/platform/dialog-documents')return original(target,options);const u=new URL(target,location.href);if((u.pathname==='/api/platform/dialogs'||u.pathname==='/api/platform/ai/dialogs')&&u.searchParams.get('sources')==='tiktok')return {ok:true,json:async()=>({success:true,result:{dialogs:[],channels:[],agents:[],unread_count:0,total_count:0,next_offset:null}})};")
                    return await route.fulfill(content_type="text/html",body=html.replace("</body>","<script>"+cfg+"</script></body>"))
                if path==GATEWAY:
                    observed.append(("legacy",req.method,{}))
                    return await route.fulfill(status=500)
                if path=="/api/platform/dialog-documents":
                    payload=req.post_data_json
                    document_actions.append(payload)
                    assert payload["route"]["provider"]=="tiktok"
                    assert payload["route"]["conversation_id"]==THREAD
                    if payload["action"]=="zernio_notes" and work["state"]=="accepted" and delayed_notes["on"]:
                        notes_waiting.set()
                        await release_notes.wait()
                    if payload["action"]=="zernio_comment":
                        notes.append({"id":"note-1","note":payload["fields"]["note"],
                                      "at":"2026-12-05T13:00:03Z","employee_name":"Operator"})
                    return await route.fulfill(json={"success":True,"result":{"route_revision":REV,
                        "can_comment":True,"notes":notes,"system_events":[]}})
                if path.startswith(TRIAL):
                    q={k:v[0] for k,v in parse_qs(url.query).items()}
                    observed.append((path,req.method,q))
                    if path.endswith("/dialogs/work"):
                        payload=req.post_data_json
                        commands.append(payload)
                        assert payload["expected_work_revision"]==work["revision"]
                        should_accept=payload["action"]=="accept"
                        work.update(state="accepted" if should_accept else "closed",operator="11",revision=work["revision"]+1)
                        work_actions[:]=["close"] if should_accept else []
                        if actions=="conflict":
                            return await route.fulfill(status=409,json={"error":"work_revision_changed"})
                        work_events.append({"id":"work-"+payload["action"],
                            "kind":"dialog_accept" if should_accept else "dialog_close",
                            "at":"2026-12-05T13:00:02Z","employee_name":"Operator"})
                        return await route.fulfill(json={"work":work,"work_actions":work_actions,"can_reply":False})
                    if path.endswith("/dialogs"):
                        if "thread" not in q:
                            if q.get("queue")=="completed" or (q.get("queue")=="new" and work["state"]!="waiting"):
                                return await route.fulfill(json={"dialogs":[],"next_before":None})
                            return await route.fulfill(json={"dialogs":[{"thread":THREAD,"journal_source_revision":REV,
                                "title":THREAD,"peer":PEER,"last_message_at":"2026-12-05T13:00:00Z",
                                "preview":preview,**unread,
                                "new_companies":[{"id":"new-company-status","name":"","expires_on":"2099-01-01"}],
                                **({"work_state":work["state"]} if actions else {})},
                                {"thread":UNKNOWN,"journal_source_revision":"b"*64,
                                 "title":UNKNOWN,"peer":{"verified":False,"display_name":UNKNOWN,"username":"fake_handle"},
                                 "last_message_at":"2026-12-05T12:00:00Z"}],"next_before":None})
                        await art.wait()
                        return await route.fulfill(json={"thread":THREAD,"journal_source_revision":REV,"peer":PEER,
                            "messages":[{"message":"m1","body":"Synthetic DM <img src=x>","sent_at":"2026-12-05T13:00:00Z",
                                         "sender":"opaque-private-sender-id","attachments":[]},
                                        {"message":"m2","body":"Observed response","sent_at":"2026-12-05T13:00:01Z",
                                         "outgoing":1,"delivery_state":"read","quoted_id":"m1","attachments":[{"kind":"image"}]},
                                        {"message":"m-follow-up","body":"Synthetic repeat","sent_at":"2026-12-05T13:00:01Z",
                                         "outgoing":1,"author_type":"ai","automation_kind":"repeat_contact"},*newly_arrived],
                            "read_only":True,"next_before":None,
                            "operator_events":work_events,
                            "ai_activity_events":[{"id":"ai-task-1","kind":"ai_task_created","at":"2026-12-05T13:00:01Z"},
                                {"id":"ai-handoff-1","kind":"ai_dialog_transferred",
                                 "at":"2026-12-05T18:47:00Z","trigger_name":"Цена",
                                 "reason":"trigger_reply_sent_then_handoff"}],
                            **({"work":work,"work_actions":work_actions} if actions else {})})
                    if "post" not in q:
                        return await route.fulfill(json={"posts":[{"video":"1234","title":"Synthetic post","source_revision":REV}],"next_before":None})
                    comments=[{"comment":"reply","text":"Synthetic threaded reply"}] if q.get("parent") else [
                        {"comment":"root","text":"Synthetic top-level comment"}]
                    return await route.fulfill(json={"comments":comments,"next_after":None})
                return await route.abort()

            await page.route("**/*",route_)
            await page.goto(ORIGIN+"/app?view=dialogs&lang=ru")
            for script in ("tenant-operator-i18n.js","tenant-dialog-company.js",
                           "tenant-zernio-trial.js","tenant-operator-dialogs.js"):
                await page.add_script_tag(path=str(docs/script))
            # Mock only the common shell badge formatter in this stripped HTML fixture.
            await page.evaluate("""() => { window.tenantCompanyPriorityBadge=items=>
              items?.[0]?.id==='new-company-status'
              ? '<span class="badge" data-new-company-badge>Новая компания</span>' : '';
            }""")
            # This fixture tests the inbox, not the mobile navigation overlay.
            await page.wait_for_function("""()=>{const e=document.querySelector('[data-source-filter="tiktok"]');return e&&!e.matches(':disabled');}""")
            await page.locator('[data-source-filter="tiktok"]').evaluate("""el=>{
                el.checked=true;el.dispatchEvent(new Event('change',{bubbles:true}));
            }""")
            await page.evaluate("window.tenantOperator.refresh(false,false,{listOnly:true})")
            row=page.get_by_role("button",name=PEER["display_name"],exact=False)
            await row.wait_for()
            assert await row.get_by_text("Новая компания",exact=True).is_visible()
            assert not await page.get_by_role("button",name="Собеседник TikTok",exact=False).get_by_text("Новая компания").count()
            assert not await page.locator("#operatorRows").get_by_role("button",name="Обновить",exact=True).count()
            await page.get_by_role("button",name="Собеседник TikTok",exact=False).wait_for()
            assert not await page.get_by_text(THREAD,exact=True).count()
            assert not await page.get_by_text(UNKNOWN,exact=True).count()
            assert not await page.get_by_text("Отправка в TikTok недоступна",exact=True).is_visible()
            assert (await page.locator("#operatorResultsCount").text_content()).endswith("2")
            assert await row.get_by_text("Новый",exact=True).is_visible() is bool(actions)
            assert not await page.get_by_role("button",name="Собеседник TikTok",exact=False).locator(
                "[data-zernio-list-status]").is_visible()
            await row.evaluate("""el=>{
              window.oldTrialRow=el;window.oldTrialHost=el.parentElement;
              window.trialDetached=false;
              new MutationObserver(events=>{
                if(events.some(e=>[...e.removedNodes].some(n=>n===el||n===window.oldTrialHost)))
                  window.trialDetached=true;
              }).observe(document.querySelector('#operatorRows'),{childList:true,subtree:true});
            }""")
            if actions=="conflict":
                # A background refresh signals the new incoming even when the
                # visible latest timestamp belongs to another message.
                await page.evaluate("""() => {
                  window.notices=[];window.chimes=0;
                  window.Notification=class {
                    static permission='granted';
                    constructor(title){notices.push(title);}
                  };
                  window.AudioContext=class {
                    state='running';currentTime=1;destination={};
                    async resume(){}
                    createOscillator(){return {frequency:{},connect(){},start(){window.chimes++;},stop(){}};}
                    createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}};}
                  };
                }""")
                # Sound requires a user gesture in the browser.
                await page.locator('#operatorSearch').click()
                unread.update(unread_count=2,unread_message_id='fresh-incoming',
                              unread_message_at=await page.evaluate("new Date().toISOString()"))
                await page.evaluate("""() => {
                  Object.defineProperty(document,'hidden',{configurable:true,value:true});
                  document.dispatchEvent(new Event('visibilitychange'));
                }""")
                await page.clock.fast_forward(11000)
                await row.locator('[data-zernio-unread]').get_by_text("2",exact=True).wait_for()
                await page.wait_for_function("notices.length===1&&chimes===2")
                assert await page.evaluate("notices[0]")=="Новое сообщение в TikTok"
                preview="Resumed preview"
                await page.evaluate("""() => {
                  delete document.hidden;
                  document.dispatchEvent(new Event('visibilitychange'));
                }""")
                assert not await row.get_by_text("Resumed preview").count()
                async with page.expect_response(lambda res:
                    res.url.startswith(ORIGIN+TRIAL+"dialogs?") and "thread=" not in res.url):
                    preview="Fresh preview"
                    await page.clock.fast_forward(11000)
                await row.get_by_text("Fresh preview").wait_for()
                assert await row.evaluate("el=>el===window.oldTrialRow&&!window.trialDetached")
                assert await page.evaluate("notices.length===1&&chimes===2")
            box=await row.bounding_box()
            await page.mouse.move(box["x"]+box["width"]/2,box["y"]+box["height"]/2)
            await page.mouse.down()
            await page.evaluate("window.tenantOperator.refresh(false,false,{listOnly:true})")
            assert await row.evaluate("el=>el===window.oldTrialRow&&el.parentElement===window.oldTrialHost&&!window.trialDetached")
            await page.mouse.up()
            shell=page.locator("#operatorConversationContent .operator-dialog-shell")
            await shell.wait_for()
            await shell.evaluate("el=>window.oldTrialShell=el")
            # An already open shell must survive the same native refresh, even
            # before the dedicated detail query returns.
            await page.evaluate("window.tenantOperator.refresh(false,false,{listOnly:true})")
            assert await shell.evaluate("el=>el===window.oldTrialShell")
            assert not await page.locator("#operatorConversationContent [data-zernio-reply] textarea").count()
            art.set()
            await page.get_by_text("Synthetic DM <img src=x>",exact=True).first.wait_for()
            inbox=page.locator("#operatorConversationContent")
            assert await inbox.locator('article.operator-message[data-direction="incoming"]').count()==1
            assert await inbox.locator('article.operator-message[data-direction="outgoing"]').count()==2
            assert await inbox.locator('article.operator-message [data-copy-message]').count()==3
            assert await inbox.locator('[data-message-id="m-follow-up"] .operator-message-origin').inner_text()=="ИИ · Повторный контакт"
            assert await inbox.locator('[data-message-id="m2"] .operator-message-origin').inner_text()=="Оператор"
            assert await inbox.locator('[data-quote-jump="m1"]').count()==1
            assert await inbox.locator('[data-message-day]').count()==1
            assert not await inbox.locator('.operator-history-date:visible').count()
            assert not await inbox.locator('[data-delivery-state], [data-reply-message], [data-media-open], [data-zernio-reply] textarea').count()
            assert not await inbox.get_by_text("opaque-private-sender-id").count()
            assert await page.locator('#operatorConversationHeader a').get_attribute('href')=="https://www.tiktok.com/@synthetic_peer"
            assert await inbox.get_by_text('Вложение недоступно').count()==1
            if actions:
                await inbox.get_by_text("AI создал задачу",exact=True).wait_for()
                handoff=inbox.locator('[data-timeline-event="ai-handoff-1"]')
                assert await handoff.text_content()=="AI передал диалог · Цена · Передано после ответа AI · 05.12.2026, 22:47"
                assert await handoff.locator("time").get_attribute("datetime")=="2026-12-05T18:47:00Z"
                assert await handoff.evaluate("node=>node.scrollWidth<=node.clientWidth+1")
            assert await page.get_by_role("link",name="Открыть профиль в TikTok").is_visible()
            focus=await page.evaluate("""()=>{
              const root=document.querySelector('#operatorConversationContent .operator-dialog-shell');
              const holder=document.createElement('div');holder.className='operator-composer';
              const field=document.createElement('div');field.className='operator-social-direct-field';
              const input=document.createElement('textarea');field.append(input);holder.append(field);root.append(holder);input.focus();
              const sidebar=document.querySelector('#operatorCompanyPanel');
              return {border:getComputedStyle(input).borderWidth,outline:getComputedStyle(input).outlineStyle,
                fieldBorder:getComputedStyle(field).borderWidth,
                titleBorder:getComputedStyle(sidebar.querySelector('.operator-client-panel-header h2')).borderWidth,
                summaryBorder:getComputedStyle(sidebar.querySelector('[data-zernio-company] summary')).borderWidth,
                actionsGap:getComputedStyle(sidebar.querySelector('[data-zernio-create-actions]')).gap};
            }""")
            assert focus["border"]=="0px" and focus["outline"]=="none" and focus["fieldBorder"]=="0px",focus
            assert focus["titleBorder"]=="0px" and focus["summaryBorder"]=="0px" and focus["actionsGap"]=="8px",focus
            notice=inbox.get_by_text("Отправка в TikTok недоступна",exact=True)
            refresh=inbox.get_by_role("button",name="Обновить")
            assert await notice.is_visible() and not await refresh.count()
            bounds=await notice.evaluate('''node=>{
                const {left,right,width,height}=node.getBoundingClientRect();
                return {left,right,width,height,viewport:innerWidth,scroll:node.scrollWidth,client:node.clientWidth};
            }''')
            assert bounds['width']>0 and bounds['height']>0, bounds
            assert bounds['left']>=0 and bounds['right']<=bounds['viewport']+1, bounds
            assert bounds['scroll']<=bounds['client']+1, bounds
            assert await shell.evaluate("el=>el===window.oldTrialShell")
            assert not await page.locator("#operatorConversationContent img[src=x]").count()
            if actions:
                accept=inbox.get_by_role("button",name="Принять диалог")
                await accept.wait_for()
                assert await inbox.locator("[data-zernio-detail-status]").inner_text()=="Новый"
                if actions is True and width>900:
                    async with page.expect_response(lambda res:
                        res.url.startswith(ORIGIN+TRIAL+"dialogs?") and "queue=new" in res.url):
                        await page.evaluate("""()=>{const filter=document.querySelector('#operatorLifecycle');
                            filter.value='new';filter.dispatchEvent(new Event('change'));}""")
                    queue_row=page.locator('[data-zernio-list-row]').filter(has_text=PEER["display_name"])
                    await queue_row.wait_for()
                await accept.click()
                if actions is True and width>900:
                    await queue_row.wait_for(state="hidden")
                    await page.evaluate("""()=>{const filter=document.querySelector('#operatorLifecycle');
                        filter.value='all';filter.dispatchEvent(new Event('change'));}""")
                finish=inbox.get_by_role("button",name="Завершить диалог")
                await finish.wait_for()
                if actions is True:
                    await page.wait_for_timeout(300)
                    assert document_actions, f"internal notes were not requested: {observed}"
                    assert not await inbox.locator(".zernio-internal-comment textarea").is_visible()
                    await inbox.get_by_role("button",name="Комментарий",exact=True).click()
                    await inbox.locator(".zernio-internal-comment textarea").wait_for(state="visible")
                    composer=inbox.locator(".zernio-internal-comment")
                    editor=composer.locator("textarea")
                    await editor.fill("Internal synthetic note")
                    await editor.focus()
                    await editor.evaluate("""el=>{
                      el.setSelectionRange(4,8);
                      const chat=document.querySelector('[data-zernio-direct] [role=log]');
                      window.stableTikTokFirst=chat.querySelector('article');
                      window.stableTikTokEvent=chat.querySelector('[data-timeline-event]');
                      window.stableTikTokEditor=el;
                      window.tiktokLogChanges=[];
                      const mode=new MutationObserver(events=>tiktokLogChanges.push(...events));
                      mode.observe(chat,{childList:true});
                    }""")
                    delayed_notes["on"]=True
                    await page.clock.fast_forward(10100)
                    await asyncio.wait_for(notes_waiting.wait(),8)
                    async def focused_note():
                        return await editor.evaluate("""el=>({
                          stable:el===window.stableTikTokEditor&&el===document.activeElement
                            &&el.getClientRects().length>0,
                          value:el.value,start:el.selectionStart,end:el.selectionEnd
                        })""")
                    expected_editor={"stable":True,"value":"Internal synthetic note","start":4,"end":8}
                    assert await focused_note()==expected_editor
                    assert await page.evaluate("tiktokLogChanges.length")==0
                    delayed_notes["on"]=False
                    async with page.expect_response(lambda res:res.url.endswith('/dialog-documents')
                        and res.request.post_data_json['action']=='zernio_notes'):
                        release_notes.set()
                    await page.wait_for_timeout(120)
                    assert await focused_note()==expected_editor
                    assert await page.evaluate("tiktokLogChanges.length")==0

                    newly_arrived.append({"message":"m3","body":"New synthetic DM",
                                          "sent_at":"2026-12-05T13:00:04Z","attachments":[]})
                    await page.clock.fast_forward(10100)
                    await inbox.get_by_text("New synthetic DM",exact=True).wait_for()
                    assert await focused_note()==expected_editor
                    assert await page.evaluate("""()=>{
                      const chat=document.querySelector('[data-zernio-direct] [role=log]');
                      return stableTikTokFirst===chat.querySelector('article')&&stableTikTokEvent.isConnected
                        &&!tiktokLogChanges.some(e=>[...e.removedNodes].includes(stableTikTokFirst)
                          ||[...e.removedNodes].includes(stableTikTokEvent));
                    }""")
                    await composer.get_by_role("button",name="Добавить",exact=True).click()
                    await inbox.get_by_text("Internal synthetic note",exact=True).wait_for()
                    assert await inbox.locator(".zernio-system-event").get_by_text("Operator · Внутренний комментарий",exact=True).count()==1
                    assert document_actions[0]["action"]=="zernio_notes"
                    assert [item["action"] for item in document_actions].count("zernio_comment")==1
                    await inbox.get_by_role("button",name="TikTok",exact=True).click()
                    assert not await editor.is_visible()
                assert await inbox.locator("[data-zernio-detail-status]").inner_text()=="В работе"
                if actions=="conflict":
                    await inbox.get_by_text("Диалог принят",exact=True).wait_for()
                    assert len(commands)==1
                    assert not await inbox.get_by_text("Не удалось обновить состояние диалога.",exact=True).is_visible()
                if actions is True and width>900:
                    async with page.expect_response(lambda res:
                        res.url.startswith(ORIGIN+TRIAL+"dialogs?") and "queue=active" in res.url):
                        await page.evaluate("""()=>{const filter=document.querySelector('#operatorLifecycle');
                            filter.value='active';filter.dispatchEvent(new Event('change'));}""")
                    await row.get_by_text("В работе",exact=True).wait_for()
                    await page.evaluate("""()=>{const filter=document.querySelector('#operatorLifecycle');
                        filter.value='all';filter.dispatchEvent(new Event('change'));}""")
                await finish.click()
                await inbox.locator("[data-zernio-detail-status][data-lifecycle-state=closed]").wait_for()
                assert not await finish.is_visible()
                assert await inbox.locator("[data-zernio-detail-status]").inner_text()=="Завершён"
                assert not await inbox.get_by_text("Не удалось обновить состояние диалога.",exact=True).is_visible()
                assert await shell.evaluate("el=>el===window.oldTrialShell")
                assert not await inbox.locator(".zernio-internal-comment textarea").is_visible()
                if actions is True:
                    await inbox.get_by_role("button",name="Комментарий",exact=True).click()
                    await inbox.locator(".zernio-internal-comment textarea").fill("Closed dialog note")
                    await inbox.locator(".zernio-internal-comment").get_by_role("button",name="Добавить").click()
                    await inbox.get_by_text("Closed dialog note",exact=True).wait_for()
            else:
                assert not await inbox.locator("[data-zernio-work]").is_visible()
            if width < 900:
                before=await page.evaluate("history.length")
                state=await page.evaluate("history.state.operatorDialog")
                assert state["zernio"] and state["source_revision"]==REV
                await page.evaluate("route=>window.tenantOperator.openDialog(route)",
                    {**state,"conversation_id":UNKNOWN,"source_revision":"b"*64})
                assert await page.evaluate("history.length")==before
                assert await page.evaluate("history.state.operatorDialog.conversation_id")==UNKNOWN
                await page.evaluate("route=>window.tenantOperator.openDialog(route)",state)
                assert await page.evaluate("history.length")==before
                await page.go_back()
                await shell.wait_for(state="hidden")
                assert await page.locator("#operatorChannel").input_value()==""
                assert await page.locator('[data-source-filter="tiktok"]').is_checked()
                await page.go_forward()
                await shell.wait_for()
                await page.get_by_text("Synthetic DM <img src=x>",exact=True).first.wait_for()
                assert await page.evaluate("history.length")==before
                await page.get_by_role("button",name="Назад к диалогам").click()
                await shell.wait_for(state="hidden")
            await page.evaluate("document.querySelectorAll('aside details[open]').forEach(node=>node.open=false)")
            tabs = page.locator("#operatorInboxModes button[data-inbox-tab]:visible")
            async def assert_tab_style(active):
                await tabs.nth(1).wait_for()
                states = await tabs.evaluate_all("""tabs => tabs.map(tab => {
                    const style = getComputedStyle(tab);
                    return [tab.dataset.inboxTab, tab.getAttribute('aria-pressed'),
                            style.backgroundColor, style.borderBottomColor, style.color, style.borderRadius, tab.offsetHeight];
                })""")
                assert [state[0] for state in states] == ["chats", "unread", "tiktok"]
                for name, pressed, background, border, color, radius, height in states:
                    assert pressed == str(name == active).lower()
                    assert radius == "999px"
                    assert border != color  # not the former colored underline
                    assert height >= 34
                assert states[0][2] != states[2][2], "active mode must be visibly distinct"
            await assert_tab_style("chats")
            await page.locator("#operatorInboxModes").get_by_role("button",name="Комментарии TikTok",exact=True).click()
            await assert_tab_style("tiktok")
            await page.get_by_role("button",name="Synthetic post TikTok").click()
            await page.get_by_text("Synthetic top-level comment").wait_for()
            if width < 900:
                assert await page.evaluate("history.state.operatorPublication.provider")=="tiktok"
                await page.go_back()
                await page.get_by_role("button",name="Synthetic post TikTok").wait_for()
                assert not await page.get_by_text("Synthetic top-level comment").is_visible()
                assert await page.locator('[data-inbox-tab="tiktok"]').get_attribute("aria-pressed")=="true"
                await page.go_forward()
                await page.get_by_text("Synthetic top-level comment").wait_for()
            await page.get_by_role("button",name="Ответы").first.click()
            await page.get_by_text("Synthetic threaded reply").wait_for()
            await page.evaluate("document.dispatchEvent(new Event('tenant-auth-invalid'))")
            assert not await page.get_by_text("Synthetic top-level comment").count()
            assert not await page.get_by_text(PEER["display_name"]).count()
            if actions=="conflict":
                n=len(observed)
                await page.clock.fast_forward(11000)
                assert not [x for x in observed[n:] if x[0]==TRIAL+"dialogs"]
            assert [e for e in observed if e[0]=="legacy"] == []
            expected={TRIAL+"dialogs",TRIAL+"comments"}|({TRIAL+"dialogs/work"} if actions else set())
            assert {e[0] for e in observed}==expected
            assert len([q for path,_,q in observed if path==TRIAL+"dialogs"
                        and q.get("thread")==THREAD and q.get("expected_revision")==REV]) >= 1
            assert all(method=="GET" and query["channel_id"]==SOURCE and query["expected_tenant_id"]==TENANT
                and query["expected_user_id"]=="11" for path,method,query in observed if path!=TRIAL+"dialogs/work")
            if actions:
                base={"expected_tenant_id":TENANT,"expected_user_id":"11","channel_id":SOURCE,
                      "thread":THREAD,"expected_source_revision":REV}
                assert commands==[{**base,"action":"accept","expected_work_revision":1},
                                  {**base,"action":"close","expected_work_revision":2}]
            else:
                assert commands==[]
    async def run_with_cleanup():
        try:await browser_test()
        finally:await asyncio.gather(*(browser.close() for browser in browser_instances),return_exceptions=True)
    asyncio.run(run_with_cleanup())


@pytest.mark.parametrize("width",[1366,390])
@pytest.mark.parametrize("offer",[False,True,"pilot","pilot-timeout","reply","reply-timeout","reply-stale","contact","company","draft","draft-requests","draft-tokens","draft-budget","draft-unknown","draft-503","draft-history","review","image","read-no-reply-proof"])
def test_staff_work_hints_and_revocation(width,offer):
    async def browser_test():
        docs=ROOT/"docs"
        seen=[]
        revoked=False
        writes=[]
        claimed=False
        sends=[]
        contacts=[]
        phone=None
        pilot=offer in ("pilot","pilot-timeout")
        is_draft=isinstance(offer,str) and offer.startswith("draft")
        reply=is_draft or offer in ("reply","reply-timeout","reply-stale","review","image")
        review_state={"action":"enable","revision":0,"eligible":False}
        review_posts=[]
        reviewed=asyncio.Event()
        work_revision=2
        closed=False
        unread_count=2;read_marks=[]
        ai_calls=[]
        draft_gate=asyncio.Event()
        reply_gate=asyncio.Event()
        hold_history=False
        history_started=asyncio.Event()
        history_release=asyncio.Event()
        pilot_payload={"request_id":"00000000-0000-0000-0000-000000001111",
                       "text":"BEIN TEST: CRM TikTok reply","work_revision":2}
        profile={
            "member":{"tenant_id":TENANT,"telegram_id":31,"role":"operator","permissions":[],"active":True},
            "capabilities":{"pages":{"dialogs":True},"modules":{"dialogs":False},"tiktok_inbox":SOURCE,
                "tiktok_zernio_read":{"source_id":SOURCE,"dialogs":True,"comments":False,"staff_read":True}},
        }
        async with async_playwright() as tools:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            browser=await tools.chromium.launch(**({"executable_path":executable} if executable else {}),
                                                args=["--no-sandbox"])
            page=await browser.new_page(viewport={"width":width,"height":850})
            page.set_default_timeout(8000)
            await page.clock.install()

            async def respond(route):
                nonlocal claimed,phone,work_revision,closed,unread_count
                req=route.request
                url=urlsplit(req.url)
                if url.netloc!="crm.example":
                    return await route.abort()
                if url.path=="/app":
                    html=re.sub(r"<script\b[^>]*>[\s\S]*?</script>","",(docs/"tenant-app.html").read_text())
                    boot=BOOT.replace("window.tenantProfileSnapshot=profile",
                        "Object.assign(profile,"+json.dumps(profile)+");window.tenantProfileSnapshot=profile")
                    boot=boot.replace("window.fetch=async(target,options={})=>{",
                        "const original=window.fetch.bind(window);window.fetch=async(target,options={})=>{"
                        "if(String(target).startsWith('/api/platform/integrations/tiktok/'))"
                        "return original(target,options);")
                    return await route.fulfill(content_type="text/html",body=html.replace("</body>","<script>"+boot+"</script></body>"))
                paths=url.path
                if paths==GATEWAY or paths.startswith(TRIAL):
                    query={k:v[0] for k,v in parse_qs(url.query).items()}
                    seen.append((req.method,paths,query))
                    if paths==TRIAL+'dialogs/read':
                        data=req.post_data_json
                        assert data['message_id']=='fresh' and data['thread']==THREAD and data['channel_id']==SOURCE
                        read_marks.append(data);unread_count=0
                        return await route.fulfill(json={'message_id':'fresh','unread_count':0})
                    if paths==TRIAL+"dialogs/work" and offer and not revoked:
                        assert req.method=="POST"
                        writes.append(req.post_data_json)
                        if req.post_data_json['action']=='close':
                            closed=True;work_revision+=1
                            return await route.fulfill(json={'staff_work':True,'can_reply':False,
                                'work':{'state':'closed','revision':work_revision},'work_actions':[]})

                        claimed=True
                        return await route.fulfill(json={"staff_work":True,"can_reply":False,
                            "work":{"state":"accepted","revision":2},"work_actions":["close"]})
                    if paths==TRIAL+"dialogs/send" and pilot and claimed and not revoked:
                        assert req.method=="POST"
                        sends.append(req.post_data_json)
                        if offer=="pilot-timeout":
                            return await route.abort()
                        return await route.fulfill(json={"state":"accepted","request_id":pilot_payload["request_id"]})
                    if paths==TRIAL+"dialogs/review" and offer=="review" and claimed and not revoked:
                        data=req.post_data_json
                        assert data["expected_review_revision"]==review_state["revision"]
                        assert "text" not in data and data["expected_work_revision"]==2
                        action=data["action"]
                        review_posts.append(action)
                        if action=="draft":
                            assert data["inbound_id"]=="review-inbound"
                            reviewed.set()
                            await draft_gate.wait()
                            return await route.fulfill(json={"revision":1,"inbound_id":"review-inbound","text":"AI fixture draft"})
                        review_state.update(action="resume" if action=="pause" else "pause",
                                            revision=review_state["revision"]+1,eligible=False)
                        return await route.fulfill(json={"revision":review_state["revision"],"active":action!="pause"})
                    if paths==TRIAL+"dialogs/draft" and is_draft and claimed and not revoked:
                        assert req.method=="POST"
                        data=req.post_data_json
                        assert "text" not in data and data["expected_work_revision"]==2
                        ai_calls.append(data)
                        limits={"draft-requests":"ai_daily_requests_limit","draft-tokens":"ai_daily_tokens_limit",
                                "draft-budget":"ai_spend_budget_exhausted","draft-unknown":"private unknown detail"}
                        if offer in limits:
                            return await route.fulfill(status=429,json={"error":limits[offer]})
                        if offer in {"draft-503","draft-history"}:
                            return await route.fulfill(status=503,json={"error":
                                "draft_not_confirmed" if offer=="draft-503" else "draft_history_unavailable"})
                        if len(ai_calls)==2:
                            await draft_gate.wait()
                        return await route.fulfill(json={"request_id":data["request_id"],"text":"Черновик ИИ"})
                    if paths==TRIAL+"dialogs/reply" and reply and claimed and not revoked:
                        assert req.method=="POST"
                        if offer=="image":
                            assert req.headers['content-type'].startswith('multipart/form-data;')
                            body=req.post_data_buffer
                            match=re.search(rb'\{"expected_tenant_id":.+?\}',body)
                            data=json.loads(match.group())
                            assert 'text' not in data and b'name="file"; filename="fixture.png"' in body
                            assert b'Content-Type: image/png' in body and b'Synthetic PNG' in body
                        else:
                            data=req.post_data_json
                        sends.append(data)
                        if offer=="reply-timeout":
                            return await route.abort()
                        if offer=="reply-stale" and len(sends)==1:
                            work_revision=3
                            return await route.fulfill(json={"state":"not_sent","request_id":data["request_id"]})
                        if offer=="reply":
                            await reply_gate.wait()
                        return await route.fulfill(json={"state":"accepted","request_id":data["request_id"],
                                                         "provider_message_id":"exact-outgoing"})
                    if paths==TRIAL+"dialogs/contact" and offer=="contact" and claimed and not revoked:
                        assert req.method=="POST"
                        data=req.post_data_json;contacts.append(data);phone=data["phone"]
                        return await route.fulfill(json={"contact":{"phone":phone,"revision":1,"can_edit":True,"origin":"staff_recorded"}})
                    if paths==TRIAL+"dialogs/company" and offer=="company" and claimed and not revoked:
                        assert req.method=="GET"
                        assert query["provider"]=="tiktok" and query["conversation_id"]==THREAD
                        return await route.fulfill(json={"success":True,"company_set":{"companies":[],"can_manage":True}})
                    if paths!=TRIAL+"dialogs/staff":
                        return await route.fulfill(status=500)
                    if revoked:
                        return await route.fulfill(status=404)
                    payload={"thread":THREAD,"journal_source_revision":REV,"work_state":"closed" if closed else "accepted" if claimed or not offer else "waiting",
                             "read_only":True,"can_reply":False,"shadow":True,"unread_count":unread_count,"read_tracking":True}
                    if "thread" in query:
                        if hold_history:
                            history_started.set()
                            await history_release.wait()
                        return await route.fulfill(json={**payload,"next_before":None,"messages":[
                            {"message":"fresh","body":"Read-only staff detail","sent_at":"2026-12-05T13:00:00Z",
                             "outgoing":0,"attachments":[]},
                            *([{"message":"exact-outgoing","body":"Пример ответа","sent_at":"2026-12-05T13:01:00Z",
                                "outgoing":1,"attachments":[]}] if offer=="reply" and sends and reply_gate.is_set() else [])],
                            # Hints alone cannot open staff mutation UI.
                            **({"staff_work":True} if offer else {}),
                            **({"zernio_company":True} if offer=="company" else {}),
                            **({"staff_send_test":pilot_payload} if pilot and claimed else {}),
                            **({"contact":{"phone":phone,"revision":int(bool(phone)),"can_edit":claimed}}
                                if offer=="contact" else {}),
                            **({"can_reply":True} if offer=="read-no-reply-proof" else {}),
                            **({"can_reply":True,"manual_reply":{"version":1,"work_revision":work_revision,"draft":is_draft,"image":offer=="image",
                                **({"review":review_state} if offer=="review" else {})}} if reply and claimed and not closed else {}),
                            "work":{"state":"closed" if closed else "accepted" if claimed or not offer else "waiting",
                                    "revision":work_revision if claimed or not offer else 1},
                            "work_actions":[] if closed else ["close" if claimed or not offer else "accept"]})
                    return await route.fulfill(json={"shadow":True,"next_before":None,"dialogs":[
                        {**payload,"last_message_at":"2026-12-05T13:00:00Z","preview":"Scoped staff preview"}]})
                return await route.abort()

            await page.route("**/*",respond)
            await page.goto(ORIGIN+"/app?view=dialogs&lang=ru")
            if offer=='reply':
                await page.evaluate("""()=>{
                  const base=window.fetch;window.nativeListWaiters=[];
                  window.fetch=async(target,options={})=>{
                    const url=new URL(target,location.href);
                    const native=['/api/platform/ai/dialogs','/api/platform/dialogs'].includes(url.pathname);
                    if(native&&window.holdNativeList)await new Promise(resolve=>nativeListWaiters.push(resolve));
                    const response=await base(target,options);
                    if(response instanceof Response)return response;
                    const data=await response.json();
                    if(native&&data.result?.dialogs)data.cache_page={field:'dialogs',online_only:true,
                      hashes:data.result.dialogs.map(()=>('a'.repeat(64))),context:'synthetic-native-context'};
                    return new Response(JSON.stringify(data),{status:response.status||200,headers:{'Content-Type':'application/json'}});
                  };
                }""")
                for script in ('tenant-dialog-online-cache.js','tenant-request-coordinator.js'):
                    await page.add_script_tag(path=str(docs/script))
            for script in ("tenant-operator-i18n.js","tenant-dialog-company.js",
                           "tenant-zernio-trial.js","tenant-operator-dialogs.js"):
                await page.add_script_tag(path=str(docs/script))
            # This fixture tests the inbox, not the mobile navigation overlay.
            await page.wait_for_function("""()=>{const e=document.querySelector('[data-source-filter="tiktok"]');return e&&!e.matches(':disabled');}""")
            await page.locator('[data-source-filter="tiktok"]').evaluate("""el=>{
                el.checked=true;el.dispatchEvent(new Event('change',{bubbles:true}));
            }""")
            await page.evaluate("window.tenantOperator.refresh(false,false,{listOnly:true})")
            row=page.get_by_role("button",name=re.compile("Scoped staff preview"))
            await row.wait_for()
            assert await row.locator("[data-zernio-unread]").inner_text()=="2"
            row=page.locator("[data-zernio-list-row]")
            assert await page.locator("[data-zernio-list-row]").count()==1
            await row.evaluate("el=>window.savedTikTokRow=el")

            await page.locator("#operatorRows").evaluate("""(parent,source)=>{
              const mixed=document.createElement('button');
              mixed.className='operator-row';
              mixed.dataset.listMessageAt='2026-12-05T12:00:00Z';
              mixed.id='synthetic-older-native';
              parent.prepend(mixed);
              const ctx=window.tenantOperator.member;
              window.tenantZernioTrial.mount(ctx,source,
                                              '',{staff:true});
            }""",SOURCE)
            assert await row.evaluate("""el=>el.getBoundingClientRect().top<
                  document.querySelector('#synthetic-older-native').getBoundingClientRect().top""")
            await row.click()
            inbox=page.locator("#operatorConversationContent")
            await inbox.get_by_text("Read-only staff detail").wait_for()
            assert not await inbox.locator("[data-zernio-test-send]").is_visible()
            if offer:
                accept=inbox.get_by_role("button",name="Принять диалог")
                await accept.wait_for()
                assert await accept.evaluate("el=>getComputedStyle(el.parentElement).backgroundColor")=="rgba(0, 0, 0, 0)"
                await accept.click()
                await inbox.get_by_role("button",name="Завершить диалог").wait_for()
                assert writes==[{"expected_tenant_id":TENANT,"expected_user_id":"31","channel_id":SOURCE,
                    "thread":THREAD,"expected_source_revision":REV,"expected_work_revision":1,"action":"accept"}]
            await inbox.get_by_text("В работе",exact=True).wait_for()
            await row.locator("[data-zernio-unread]").wait_for(state="hidden")
            assert read_marks
            assert await row.get_attribute('aria-pressed')=='true'
            assert await row.evaluate("el=>getComputedStyle(el).backgroundColor!=='rgba(0, 0, 0, 0)'")
            if offer=='reply':
                active_tab=inbox.locator('.operator-compose-modes button[aria-pressed=true]')
                assert await active_tab.evaluate("el=>{const css=getComputedStyle(el);return css.backgroundColor==='rgba(0, 0, 0, 0)'&&css.borderBottomColor===css.color;}")
                assert await inbox.locator('.operator-composer').evaluate("el=>getComputedStyle(el).backgroundColor!=='rgba(0, 0, 0, 0)'")
                list_reads=lambda:len([entry for entry in seen if entry[1]==TRIAL+'dialogs/staff' and 'thread' not in entry[2]])
                before_return=list_reads()
                history_reads=lambda:len([entry for entry in seen if entry[1]==TRIAL+'dialogs/staff' and 'thread' in entry[2]])
                before_history=history_reads()
                scroll=inbox.locator('[data-zernio-direct] .operator-chat-scrollarea')
                scroll_top=await scroll.evaluate('''el=>{
                  el.style.height='40px';el.style.minHeight='0';el.style.maxHeight='40px';
                  el.querySelector('[role=log]').style.minHeight='180px';
                  el.scrollTop=35;
                  window.savedTikTokMessage=el.querySelector('article[data-message-id]');
                  return el.scrollTop;
                }''')
                assert scroll_top>0
                await page.evaluate('window.holdNativeList=true')
                await page.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))")
                await page.clock.fast_forward(1000)
                await page.evaluate("delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))")
                await page.wait_for_timeout(100)
                assert list_reads()==before_return,'return with a valid grant must not request the TikTok list'
                assert history_reads()==before_history,'return with a valid grant must not request the TikTok history'
                assert await scroll.evaluate('el=>el.scrollTop')==scroll_top
                assert await scroll.evaluate("el=>el.querySelector('article[data-message-id]')===window.savedTikTokMessage")
                await scroll.evaluate('''el=>{
                  el.style.height='';el.style.minHeight='';el.style.maxHeight='';
                  el.querySelector('[role=log]').style.minHeight='';
                }''')
                assert await page.evaluate('window.nativeListWaiters.length===0')
                assert not await page.locator('#operatorRows').evaluate("el=>el.hasAttribute('data-native-list-concealed')")
                if width>900:
                    await row.wait_for(state='visible')
                    assert not await page.locator('#operatorSearchLoading').is_visible()
                    assert not await page.locator('#operatorRows').evaluate('el=>el.hidden||el.inert')
                await page.evaluate("window.holdNativeList=false;nativeListWaiters.splice(0).forEach(resolve=>resolve())")
                assert await row.evaluate('el=>el===window.savedTikTokRow')
                await page.evaluate("""()=>{
                  const base=window.fetch;window.staffListWaiters=[];window.holdStaffList=true;
                  window.fetch=async(target,options)=>{
                    const url=new URL(target,location.href);
                    if(window.holdStaffList&&url.pathname.endsWith('/dialogs/staff')&&!url.searchParams.has('thread'))
                      await new Promise(resolve=>staffListWaiters.push(resolve));
                    return base(target,options);
                  };
                  Object.defineProperty(document,'hidden',{configurable:true,value:true});
                  document.dispatchEvent(new Event('visibilitychange'));
                }""")
                await page.clock.fast_forward(16000)
                assert await row.evaluate('el=>el===window.savedTikTokRow&&el.isConnected')
                assert await row.evaluate("el=>el.parentElement.inert&&getComputedStyle(el.parentElement).visibility==='hidden'"),'expired staff previews must stay concealed'
                await page.evaluate("""()=>{
                  window.holdStaffList=false;staffListWaiters.splice(0).forEach(resolve=>resolve());
                  delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));
                }""")
                if width>900:await page.wait_for_function("!document.querySelector('[data-zernio-trial-rows]').inert")
                assert await row.evaluate('el=>el===window.savedTikTokRow')
                assert await row.get_attribute('aria-pressed')=='true'


            assert await inbox.locator(".zernio-direct-notice").is_visible() == (not reply)
            if reply:
                if offer == 'reply' and os.environ.get('ZERNIO_SCREENSHOT_DIR'):
                    await inbox.screenshot(path=os.path.join(os.environ['ZERNIO_SCREENSHOT_DIR'], f'zernio-{width}.png'))
                assert await inbox.locator('[data-zernio-reply] .operator-active-lifecycle-actions [data-zernio-work]').count() == 1
                assert await inbox.locator('[data-zernio-reply]').evaluate("""form => {
                  const text = form.querySelector('textarea').getBoundingClientRect();
                  const actions = form.querySelector('.operator-composer-actions').getBoundingClientRect();
                  return text.bottom <= actions.top + 1;
                }""")
            if offer=='reply':
                composer=inbox.locator('[data-zernio-reply] textarea')
                await composer.click()
                assert await composer.evaluate("el=>{const s=getComputedStyle(el);return s.borderTopWidth==='0px'&&s.outlineStyle==='none'&&s.boxShadow==='none'}")
                short=await composer.evaluate('el=>el.getBoundingClientRect().height')
                await composer.fill('Uzun sətir üçün nümunə mətn. '*8)
                assert await composer.evaluate('(el,h)=>el.getBoundingClientRect().height>h',short)
                assert await composer.evaluate('el=>el.scrollHeight<=el.clientHeight+2')
                await composer.fill('\n'.join(['Synthetic line']*40))
                assert await composer.evaluate("el=>getComputedStyle(el).overflowY==='auto'&&el.clientHeight<=240")
                await composer.fill('')
                assert await composer.evaluate('(el,h)=>el.getBoundingClientRect().height<=h+1',short)
            if not reply:
                assert not await inbox.locator("textarea:visible,[data-reply-message]:visible").count()
            assert await inbox.get_by_role("button",name="Завершить диалог").is_visible() == bool(offer)
            if pilot:
                send_button=inbox.get_by_role("button",name="Отправить тестовый ответ")
                await send_button.click()
                verdict="TikTok подтвердил отправку" if offer=="pilot" else "Отправка не подтверждена. Не отправляйте повторно."
                await inbox.get_by_text(verdict).wait_for()
                assert len(sends)==1
                assert sends[0]=={"expected_tenant_id":TENANT,"expected_user_id":"31","channel_id":SOURCE,
                    "thread":THREAD,"expected_source_revision":REV,"expected_work_revision":2,
                    "request_id":pilot_payload["request_id"],"text":pilot_payload["text"]}
                assert not await send_button.is_visible()
            elif offer=="review":
                composer=inbox.locator("[data-zernio-reply] textarea")
                control=inbox.locator("[data-zernio-ai-review]")
                await control.click()
                await inbox.get_by_role("button",name="Приостановить ИИ-черновики").wait_for()
                assert review_posts==["enable"]
                review_state.update(eligible=True,inbound_id="review-inbound")
                await page.clock.fast_forward(10000)
                await asyncio.wait_for(reviewed.wait(),8)
                draft_gate.set()
                await page.wait_for_function("document.querySelector('[data-zernio-reply] textarea').value==='AI fixture draft'")
                await control.click()
                await inbox.get_by_role("button",name="Возобновить ИИ",exact=True).wait_for()
                await control.click()
                await inbox.get_by_role("button",name="Приостановить ИИ-черновики").wait_for()
                assert review_posts==["enable","draft","pause","resume"]
                assert not sends and await composer.input_value()=="AI fixture draft"
            elif is_draft and offer!="draft":
                ai_button=inbox.locator("[data-external-draft]")
                composer=inbox.locator("[data-zernio-reply] textarea")
                labels={"draft-requests":"Исчерпан дневной лимит запросов к ИИ.",
                        "draft-tokens":"Исчерпан дневной лимит токенов ИИ.",
                        "draft-budget":"Исчерпан бюджет компании на ИИ.",
                        "draft-unknown":"Не удалось подготовить черновик ИИ.",
                        "draft-503":"ИИ не подтвердил результат. Можно ответить вручную.",
                        "draft-history":"Не удалось загрузить историю TikTok для черновика."}
                await ai_button.click()
                await inbox.get_by_text(labels[offer],exact=True).wait_for()
                assert await ai_button.is_disabled() == (offer not in {"draft-unknown","draft-history"})
                assert not await composer.input_value() and len(ai_calls)==1 and not sends
                await composer.fill("Ручной ответ")
                assert not await inbox.locator("[data-zernio-reply] button[type=submit]").is_disabled()
            elif offer=="draft":
                composer=inbox.locator("[data-zernio-reply] textarea")
                ai_button=inbox.locator("[data-external-draft]")
                await ai_button.click()
                await page.wait_for_function("document.querySelector('[data-zernio-reply] textarea').value==='Черновик ИИ'")
                assert not sends and len(ai_calls)==1
                assert await ai_button.is_disabled()
                await composer.fill("")
                await ai_button.click()
                await composer.fill("Свой ответ")
                draft_gate.set()
                await page.wait_for_function("!document.querySelector('[data-external-draft]').hasAttribute('aria-busy')")
                assert await composer.input_value()=="Свой ответ" and len(ai_calls)==2 and not sends
            elif offer=="image":
                picker=inbox.locator('[data-zernio-reply] input[type=file]')
                submit=inbox.locator('[data-zernio-reply] button[type=submit]')
                await picker.set_input_files({"name":"fixture.png","mimeType":"image/png","buffer":b"Synthetic PNG"})
                await inbox.get_by_text("fixture.png",exact=True).wait_for()
                assert not sends
                await submit.click()
                await inbox.get_by_text("Ответ принят TikTok").wait_for()
                assert len(sends)==1 and sends[0]["thread"]==THREAD
                assert not await inbox.get_by_text("fixture.png",exact=True).is_visible()
            elif offer=="reply-stale":
                composer=inbox.locator("[data-zernio-reply] textarea")
                submit=inbox.locator("[data-zernio-reply] button[type=submit]")
                await composer.fill("Пример ответа")
                async with page.expect_response(lambda r:r.request.method=="GET" and r.url.startswith(ORIGIN+TRIAL+"dialogs/staff?") and "thread=" in r.url) as history:
                    await submit.click()
                    await inbox.get_by_text("Ответ не отправлен.",exact=True).wait_for()
                assert (await (await history.value).json())["manual_reply"]["work_revision"]==3
                assert len(sends)==1 and await composer.input_value()=="Пример ответа"
                await submit.click()
                await inbox.get_by_text("Ответ принят TikTok").wait_for()
                assert len(sends)==2 and sends[0]["expected_work_revision"]==2 and sends[1]["expected_work_revision"]==3
                assert sends[0]["request_id"]!=sends[1]["request_id"] and sends[1]["text"]=="Пример ответа"
            elif reply:
                await inbox.locator("[data-zernio-reply] textarea").fill("Пример ответа")
                reply_button=inbox.locator("[data-zernio-reply] button[type=submit]")
                if offer=="reply":
                    await page.evaluate("""()=>{
                      window.stableComposer=document.querySelector('[data-zernio-reply] textarea');
                      window.stableFinish=document.querySelector('[data-zernio-reply] [data-zernio-work]');
                      stableComposer.focus();stableComposer.setSelectionRange(2,5);
                    }""")
                    hold_history=True
                    await page.clock.fast_forward(10100)
                    await asyncio.wait_for(history_started.wait(),5)
                    assert await reply_button.is_enabled()
                    assert await inbox.get_by_role("button",name="Завершить диалог").is_enabled()
                    assert await page.evaluate("""()=>stableComposer===document.activeElement&&
                      stableComposer.selectionStart===2&&stableComposer.selectionEnd===5&&stableFinish.isConnected""")
                    await reply_button.click()
                    assert not sends
                    hold_history=False
                    history_release.set()
                else:
                    await reply_button.click()
                if offer=="reply":
                    local=inbox.locator("[data-zernio-local-reply]")
                    await local.get_by_text("Отправляется…").wait_for()
                    assert await local.get_by_text("Пример ответа",exact=True).count()==1
                    reply_gate.set()
                    await local.wait_for(state="detached")
                    assert await inbox.get_by_text("Пример ответа",exact=True).count()==1
                verdict="Ответ принят TikTok" if offer=="reply" else "Отправка не подтверждена. Повтор пока недоступен."
                await inbox.get_by_text(verdict).wait_for()
                assert len(sends)==1
                assert {k:v for k,v in sends[0].items() if k!="request_id"}=={
                    "expected_tenant_id":TENANT,"expected_user_id":"31","channel_id":SOURCE,
                    "thread":THREAD,"expected_source_revision":REV,"expected_work_revision":2,"text":"Пример ответа"}
                assert await reply_button.is_disabled()
                assert await inbox.locator("[data-zernio-reply] textarea").input_value()==("" if offer=="reply" else "Пример ответа")

                if offer=='reply':
                    await inbox.get_by_role('button',name='Завершить диалог',exact=True).click()
                    await inbox.get_by_text('Диалог завершён',exact=True).wait_for()
                    assert await inbox.get_by_text('Пример ответа',exact=True).count()==1
                    await page.evaluate('window.tenantOperator.closeDialog()')
                    await row.wait_for(state='visible')
                    assert await row.get_attribute('aria-pressed')=='false'
                    unread_count=3
                    await page.clock.fast_forward(11000)
                    await row.locator('[data-zernio-unread]').get_by_text('3',exact=True).wait_for()
                    await row.click()
                    await inbox.get_by_text('Пример ответа',exact=True).wait_for()
                    assert await inbox.get_by_text('Пример ответа',exact=True).count()==1
                    assert len(sends)==1
            elif offer=="contact":
                await page.locator("#operatorConversationHeader button").filter(has=page.locator(".operator-header-avatar")).click()
                await inbox.locator("[data-zernio-contact] input").fill("+12025550149")
                await inbox.locator("[data-zernio-contact] button[type=submit]").click()
                await inbox.get_by_text("Номер сохранён",exact=True).wait_for()
                assert contacts==[{"expected_tenant_id":TENANT,"expected_user_id":"31","channel_id":SOURCE,
                    "thread":THREAD,"expected_source_revision":REV,"expected_work_revision":2,
                    "expected_contact_revision":0,"phone":"+12025550149"}]
                assert not sends
            elif offer=="company":
                async with page.expect_response(lambda r:r.url.startswith(ORIGIN+TRIAL+"dialogs/company?") and r.status==200):
                    await page.locator("#operatorCompanyPanelOpen").click()
                assert await inbox.locator("[data-zernio-company] [data-operator-dialog-company]").is_visible()
            else:
                assert not sends
            assert not await inbox.get_by_role("button",name="Принять диалог").is_visible()
            assert not await page.get_by_text(THREAD,exact=True).count()
            revoked=True
            assert not await inbox.get_by_role("button",name="Обновить",exact=True).count()
            await page.clock.fast_forward(11000)
            await inbox.get_by_text("Read-only staff detail").wait_for(state="hidden")
            await row.wait_for(state="hidden")
            assert seen and all(method=="GET" and resource==TRIAL+"dialogs/staff"
                and q["expected_tenant_id"]==TENANT and q["expected_user_id"]=="31" and q["channel_id"]==SOURCE
                and ("thread" not in q or q["expected_revision"]==REV) for method,resource,q in seen if resource not in {TRIAL+"dialogs/read",TRIAL+"dialogs/work",TRIAL+"dialogs/send",TRIAL+"dialogs/reply",TRIAL+"dialogs/draft",TRIAL+"dialogs/review",TRIAL+"dialogs/contact",TRIAL+"dialogs/company"})
            assert len(writes)==(2 if offer=="reply" else int(bool(offer)))
            await browser.close()
    asyncio.run(browser_test())


def test_owner_filtered_tiktok_pagination_survives_background_refresh():
    async def browser_test():
        async with async_playwright() as tools:
            executable=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
            browser=await tools.chromium.launch(**({"executable_path":executable} if executable else {}),
                                                args=["--no-sandbox"])
            try:
                page=await browser.new_page()
                await page.clock.install()
                calls=[]
                denied=False
                row={"thread":THREAD,"journal_source_revision":REV,"peer":PEER,
                     "last_message_at":"2026-12-05T13:00:00Z"}
                async def intercept(route):
                    url=urlsplit(route.request.url)
                    if url.path=="/app":
                        return await route.fulfill(content_type="text/html",body=
                            '<section id="view-dialogs" class="active"><div id="operatorRows"></div></section>')
                    if url.path!=TRIAL+"dialogs":
                        return await route.abort()
                    q={k:v[0] for k,v in parse_qs(url.query).items()}
                    calls.append((q.get("company_age"),q.get("before")))
                    if denied:
                        return await route.fulfill(status=403,json={"error":"source_unavailable"})
                    if not q.get("company_age"):
                        return await route.fulfill(json={"dialogs":[],"next_before":None})
                    # The server scanned 100 authorized nonmatches on page one.
                    if q.get("before")=="after-hundred":
                        return await route.fulfill(json={"dialogs":[row],"next_before":"later-page"})
                    return await route.fulfill(json={"dialogs":[],"next_before":"after-hundred"})
                await page.route("**/*",intercept)
                await page.goto(ORIGIN+"/app")
                await page.evaluate("""() => {
                    window.tenantI18n={language:'ru'};
                    window.tenantOperator={
                      dialogRowContent:()=>'<span class="operator-row-indicators"></span><span class="operator-row-title"></span>',
                      formatDialogListTime:()=>'',
                    };
                }""")
                await page.add_script_tag(path=str(ROOT/"docs"/"tenant-zernio-trial.js"))
                await page.evaluate("""({member,source}) => tenantZernioTrial.mount(member,source,'',{companyAge:'new'})""",
                                    {"member":PROFILE["member"],"source":SOURCE})
                more=page.get_by_role("button",name="Загрузить ещё",exact=True)
                await more.click()
                match=page.get_by_role("button",name=PEER["display_name"],exact=True)
                await match.wait_for()
                calls.clear()
                async with page.expect_response(lambda res: urlsplit(res.url).path==TRIAL+"dialogs"
                                                and not parse_qs(urlsplit(res.url).query).get("company_age")) as idle:
                    await page.clock.fast_forward(11000)
                await (await idle.value).finished()
                assert calls==[(None,None)]
                assert await match.is_visible() and await more.is_visible()
                # Refresh is explicit and returns to the first filtered page.
                await page.get_by_role("button",name="Обновить TikTok",exact=True).click()
                await match.wait_for(state="hidden")
                assert calls.count(("new",None))==1
                await more.click()
                await match.wait_for()
                denied=True
                await page.clock.fast_forward(11000)
                await match.wait_for(state="hidden")
                assert not await more.is_visible()
            finally:
                await browser.close()
    asyncio.run(browser_test())
