"""Exact task create entrypoint in desktop/mobile TikTok Direct (fully mocked IO)."""
import asyncio
import json
import os
import re
from urllib.parse import parse_qs,urlsplit

import pytest
from playwright.async_api import async_playwright

from tenant_dialog_integrity_browser import BOOT, ROOT

ORIGIN='https://crm.example'
TENANT='00000000-0000-0000-0000-000000000065'
SOURCE='00000000-0000-0000-0000-0000000000c9'
TRIAL='/api/platform/integrations/tiktok/zernio/dialogs'
THREAD='synthetic-task-thread'
REV='a'*64
PROFILE={'member':{'tenant_id':TENANT,'telegram_id':11,'role':'owner','permissions':['dialogs'],'active':True},
         'capabilities':{'modules':{'dialogs':True},'tiktok_zernio_read':{'source_id':SOURCE,'dialogs':True}}}


@pytest.mark.parametrize('width',[390,1366])
def test_exact_task_origin_is_offered_only_for_accepted_reader(width):
    async def exercise():
        docs=ROOT/'docs'
        seen=[]
        accepted=True
        async with async_playwright() as playwright:
            executable=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE')
            options={'executable_path':executable} if executable else {}
            browser=await playwright.chromium.launch(**options,args=['--no-sandbox'])
            page=await browser.new_page(viewport={'width':width,'height':850})
            page.set_default_timeout(8000)
            async def mock(route):
                request=route.request
                url=urlsplit(request.url)
                if request.method!='GET':
                    seen.append(request.method)
                    return await route.abort()
                if url.path=='/app':
                    html=re.sub(r'<script\b[^>]*>[\s\S]*?</script>','',(docs/'tenant-app.html').read_text())
                    cfg=BOOT.replace('window.tenantProfileSnapshot=profile',
                        'Object.assign(profile,'+json.dumps(PROFILE)+');window.tenantProfileSnapshot=profile')
                    cfg=cfg.replace('window.fetch=async(target,options={})=>{',
                        "const orig=window.fetch.bind(window);window.fetch=async(target,options={})=>{"
                        "if(String(target).startsWith('/api/platform/integrations/tiktok/'))return orig(target,options);")
                    return await route.fulfill(content_type='text/html',body=html.replace('</body>','<script>'+cfg+'</script></body>'))
                if url.netloc!='crm.example' or url.path!=TRIAL:
                    return await route.abort()
                args=parse_qs(url.query)
                if 'thread' not in args:
                    return await route.fulfill(json={'dialogs':[{'thread':THREAD,'journal_source_revision':REV,
                        'peer':{'verified':True,'display_name':'Synthetic task client'},
                        'last_message_at':'2026-12-05T13:00:00Z'}],'next_before':None})
                if args['thread']!=[THREAD] or args.get('expected_revision')!=[REV]:
                    return await route.fulfill(status=404,json={'error':'dialog_unavailable'})
                return await route.fulfill(json={'thread':THREAD,'journal_source_revision':REV,
                    'messages':[{'message':'m1','body':'Synthetic proof','sent_at':'2026-12-05T13:00:00Z',
                                 'outgoing':0,'attachments':[]}],'read_only':True,'can_reply':False,
                    'work':{'state':'accepted' if accepted else 'waiting','operator':'11' if accepted else None,'revision':2},
                    'work_actions':['close'] if accepted else ['accept']})

            await page.route('**/*',mock)
            await page.goto(ORIGIN+'/app?view=dialogs&lang=ru')
            await page.evaluate("""()=>{
              window.taskCalls=[];
              window.tenantTaskBridge={canCreate:()=>true,label:()=>'Создать задачу'};
              window.tenantTaskFlow={createFromDialog:async(current,origin,done)=>{
                window.taskCalls.push({current:current(),origin});done();return true;
              }};
            }""")
            for script in ('tenant-operator-i18n.js','tenant-zernio-trial.js','tenant-operator-dialogs.js'):
                await page.add_script_tag(path=str(docs/script))
            node=page.get_by_role('button',name='Synthetic task client',exact=False)
            await node.click()
            action=page.locator('[data-zernio-task-create]')
            await action.click()
            assert await page.evaluate('window.taskCalls')==[{'current':True,'origin':{'kind':'dialog','provider':'tiktok',
                'channel_id':SOURCE,'conversation_id':THREAD,'source_revision':REV}}]
            await page.get_by_text('Задача создана.',exact=True).wait_for()
            await page.evaluate('window.tenantOperator.closeDialog(false,true,true)')
            accepted=False
            route={'provider':'tiktok','channel_id':SOURCE,'conversation_id':THREAD,'source_revision':REV,'zernio':True}
            assert await page.evaluate('route=>window.tenantOperator.openDialog(route)',route)
            await page.get_by_text('Synthetic proof',exact=True).wait_for()
            assert not await action.is_visible()
            assert not seen
            await browser.close()
    asyncio.run(exercise())
