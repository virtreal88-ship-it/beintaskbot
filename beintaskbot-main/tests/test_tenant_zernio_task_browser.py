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
@pytest.mark.parametrize('role',['owner','operator'])
def test_exact_task_origin_is_offered_only_for_accepted_reader(width,role):
    async def exercise():
        docs=ROOT/'docs'
        seen=[]
        linked={"tasks":[],"deals":[]}
        deal_id='00000000-0000-0000-0000-000000000088'
        accepted=True
        profile=json.loads(json.dumps(PROFILE))
        profile['member']['role']=role
        trial=TRIAL
        if role=='operator':
            profile['capabilities'].update(pages={'dialogs':True},tiktok_inbox=SOURCE)
            profile['capabilities']['tiktok_zernio_read']['staff_read']=True
            trial+='/staff'
        async with async_playwright() as playwright:
            executable=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE')
            options={'executable_path':executable} if executable else {}
            browser=await playwright.chromium.launch(**options,args=['--no-sandbox'])
            page=await browser.new_page(viewport={'width':width,'height':850})
            page.set_default_timeout(8000)
            async def mock(route):
                request=route.request
                url=urlsplit(request.url)
                if url.path=='/api/platform/dialog-documents':
                    payload=request.post_data_json
                    assert payload['route']=={'provider':'tiktok','channel_id':SOURCE,'conversation_id':THREAD,'lead_id':0}
                    assert payload['expected_tenant_id']==TENANT and payload['expected_user_id']=='11'
                    assert payload['expected_route_revision']==REV
                    if payload['action']=='zernio_create_deal':
                        assert payload['fields']=={'title':'Synthetic TikTok deal','pipeline_id':'p','stage_id':'s'}
                        linked['deals']=[{'id':deal_id,'title':'Synthetic TikTok deal'}]
                        return await route.fulfill(json={'success':True,'result':{'id':deal_id}})
                    if payload['action']=='zernio_notes':
                        return await route.fulfill(json={'success':True,'result':{'notes':[],'route_revision':REV}})
                    assert payload['action']=='zernio_list'
                    linked['tasks']=([{'id':'synthetic-task','title':'Synthetic linked task'}]
                                     if await page.evaluate('window.taskCalls.length') else [])
                    return await route.fulfill(json={'success':True,'result':{'documents':linked,'route_revision':REV}})
                if request.method!='GET':
                    seen.append(request.method)
                    return await route.abort()
                if url.path=='/app':
                    html=re.sub(r'<script\b[^>]*>[\s\S]*?</script>','',(docs/'tenant-app.html').read_text())
                    cfg=BOOT.replace('window.tenantProfileSnapshot=profile',
                        'Object.assign(profile,'+json.dumps(profile)+');window.tenantProfileSnapshot=profile')
                    cfg=cfg.replace('window.fetch=async(target,options={})=>{',
                        "const orig=window.fetch.bind(window);window.fetch=async(target,options={})=>{"
                        "if(String(target).startsWith('/api/platform/integrations/tiktok/')||String(target)==='/api/platform/dialog-documents')return orig(target,options);")
                    return await route.fulfill(content_type='text/html',body=html.replace('</body>','<script>'+cfg+'</script></body>'))
                if url.netloc!='crm.example' or url.path!=trial:
                    return await route.abort()
                args=parse_qs(url.query)
                if 'thread' not in args:
                    return await route.fulfill(json={'shadow':role=='operator','dialogs':[{'thread':THREAD,'journal_source_revision':REV,
                        'peer':{'verified':True,'display_name':'Synthetic task client'},
                        'preview':'Synthetic task client','last_message_at':'2026-12-05T13:00:00Z'}],'next_before':None})
                if args['thread']!=[THREAD] or args.get('expected_revision')!=[REV]:
                    return await route.fulfill(status=404,json={'error':'dialog_unavailable'})
                return await route.fulfill(json={'shadow':role=='operator','thread':THREAD,'journal_source_revision':REV,
                    'messages':[{'message':'m1','body':'Synthetic proof','sent_at':'2026-12-05T13:00:00Z',
                                 'outgoing':0,'attachments':[]}],'read_only':True,'can_reply':False,
                    'work':{'state':'accepted' if accepted else 'waiting','operator':'11' if accepted else None,'revision':2},
                    'staff_work':True,'work_actions':['close'] if accepted else ['accept']})

            await page.route('**/*',mock)
            await page.goto(ORIGIN+'/app?view=dialogs&lang=ru')
            await page.evaluate("""()=>{
              window.taskCalls=[];
              window.tenantDealCreate={canCreate:()=>true,label:()=>'Создать сделку',
                open:async({dialogPhone,createRelated,onSaved})=>{
                  if(dialogPhone!=='')throw Error('Unexpected customer phone');
                  const saved=await createRelated('deal',crypto.randomUUID(),
                    {title:'Synthetic TikTok deal',pipeline_id:'p',stage_id:'s'});
                  onSaved(saved.id);
                }};
              window.tenantTaskBridge={canCreate:()=>true,label:()=>'Создать задачу'};
              window.tenantTaskFlow={createFromDialog:async(current,origin,done)=>{
                window.taskCalls.push({current:current(),origin});done();return true;
              }};
            }""")
            for script in ('tenant-operator-i18n.js','tenant-zernio-trial.js','tenant-operator-dialogs.js'):
                await page.add_script_tag(path=str(docs/script))
            if role=='operator':
                picker=page.locator('[data-source-filter="tiktok"]')
                await picker.evaluate("el=>{el.checked=true;el.dispatchEvent(new Event('change',{bubbles:true}));}")
                await page.evaluate("window.tenantOperator.refresh(false,false,{listOnly:true})")
            node=page.get_by_role('button',name='Synthetic task client',exact=False)
            await node.click()
            action=page.locator('[data-zernio-task-create]')
            await page.locator('#operatorCompanyPanelOpen').click()
            await action.click()
            assert await page.evaluate('window.taskCalls')==[{'current':True,'origin':{'kind':'dialog','provider':'tiktok',
                'channel_id':SOURCE,'conversation_id':THREAD,'source_revision':REV}}]
            await page.get_by_text('Задача создана.',exact=True).wait_for()
            await page.locator('[data-zernio-documents]').get_by_text('Synthetic linked task').wait_for()
            await page.locator('[data-zernio-deal-create]').click()
            await page.locator('[data-zernio-documents]').get_by_text('Synthetic TikTok deal').wait_for()
            await page.evaluate('window.tenantOperator.closeDialog(false,true,true)')
            accepted=False
            route={'provider':'tiktok','channel_id':SOURCE,'conversation_id':THREAD,'source_revision':REV,'zernio':True}
            assert await page.evaluate('route=>window.tenantOperator.openDialog(route)',route)
            await page.get_by_text('Synthetic proof',exact=True).wait_for()
            assert not await action.is_visible()
            assert not seen
            await browser.close()
    asyncio.run(exercise())
