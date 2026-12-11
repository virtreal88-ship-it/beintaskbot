const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { chromium } = require(process.env.PLAYWRIGHT_PATH || '../.support-test-deps/node_modules/playwright');
const { selectAppLanguage } = require('./account_controls_browser.cjs');

const root=path.resolve(__dirname,'..');
const tenant='00000000-0000-0000-0000-000000000101';
const profile={success:true,member:{tenant_id:tenant,telegram_id:11,role:'owner',active:true},capabilities:{modules:{ai_agents:true}}};
const scope=(provider,channel_id,pipeline_id='',stage_id='',instructions='')=>({provider,channel_id,pipeline_id,stage_id,instructions});
const agent={id:'agent-1',name:'Support AI',schedule:{timezone:'Asia/Baku',days:[0,1,2,3,4,5,6],start:'20:00',end:'08:00'},instructions:'Отвечай на вопросы по настройке кассы. Сначала уточни, в каком разделе появилась ошибка.',role:'primary',version:1,enabled:true,mode:'manual',model:'test-model',scopes:[scope('connect','wa-01'),scope('connect','wa-03'),scope('kommo','kommo-01','1','open','Уточни задачу клиента и ожидаемый результат.')]};
const tiktok={...agent,id:'agent-tiktok',name:'TikTok AI',mode:'review',scopes:[scope('tiktok','tiktok')]};
const instagram={...agent,id:'agent-instagram',name:'Instagram AI',mode:'review',scopes:[scope('instagram','ig-source')]};
const options={models:['test-model'],connect_channels:[{id:'wa-01',name:'Support 01 · +994 10 000 01 01'},{id:'wa-03',name:'Support 03 · +994 10 000 01 03'}],external_channels:[{id:'tiktok',provider:'tiktok',name:'TikTok'},{id:'ig-source',provider:'instagram',name:'Instagram'}],
  channels:[{id:'kommo-01',name:'Sales chat'}],
  pipelines:[{pipeline_id:'1',name:'Продажи',provider:'kommo'},{pipeline_id:'native:support',name:'Поддержка',provider:'native_stage'}],
  stages:[{pipeline_id:'1',stage_id:'open',name:'Первичное обращение'},{pipeline_id:'1',stage_id:'review',name:'Уточнение'},
    {pipeline_id:'native:support',stage_id:'start',name:'Новая задача'}]};
const screenshotDir=process.env.AI_EDITOR_SCREENSHOT_DIR;
const baseline=process.env.AI_EDITOR_BASELINE;
const oldAssets=new Map();
const changedDocs=new Set(baseline?execFileSync('git',['diff','--name-only',baseline,'--','.'],{cwd:root,encoding:'utf8'})
  .split(/\r?\n/).filter(name=>name.includes('/docs/')).map(name=>path.basename(name)):[]);
function asset(name,before){
  if(!before||!changedDocs.has(name))return fs.readFileSync(path.join(root,'docs',name));
  if(!oldAssets.has(name))oldAssets.set(name,execFileSync('git',['show',baseline+':beintaskbot-main/docs/'+name],{cwd:root}));
  return oldAssets.get(name);
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':chromium.executablePath()),args:['--no-sandbox']});
  try{
    for(const {width,height,locale,before} of [
      {width:1366,height:1000,locale:'ru'},{width:390,height:844,locale:'ru'},
      {width:390,height:844,locale:'az'},{width:1366,height:1000,locale:'en'},
      ...(screenshotDir&&baseline?[{width:1366,height:1000,locale:'ru',before:true},{width:390,height:844,locale:'ru',before:true}]:[])
    ]){
      const page=await browser.newPage({viewport:{width,height}});
      const errors=[];
      let currentAgent={...agent}, agentPatchCount=0, failAgentSave=true, releaseAgentSave, notifyAgentSave;
      let knowledgeListCount=0, knowledgeDetailCount=0;
      const kbFixtures=[
        {id:'common-source',agent_id:null,title:'Shared instructions',active:true,origin_type:'knowledge_source'},
        {id:'own-source',agent_id:'agent-1',title:'Agent own source',active:true,origin_type:'knowledge_source'},
        {id:'other-source',agent_id:'other',title:'Different agent source',active:true,origin_type:'knowledge_source'}
      ];
      let savedRule=null, triggerWrites=0, toolGrant='denied', readToolGrant='denied', phoneToolGrant='denied', toolVersion=0;
      page.on('pageerror',error=>errors.push(error.stack));
      page.on('dialog',dialog=>dialog.accept());
      await page.route('**/*',async route=>{
        const {pathname}=new URL(route.request().url());
        if(pathname==='/app')return route.fulfill({contentType:'text/html',body:asset('tenant-app.html',before)});
        if(pathname.startsWith('/assets/')){
          const name=path.basename(pathname),file=path.join(root,'docs',name);
          if(!fs.existsSync(file))return route.fulfill({status:404,body:''});
          if(before&&changedDocs.has(name)){
            const contentType=name.endsWith('.css')?'text/css':'application/javascript';
            return route.fulfill({body:asset(name,true),contentType});
          }
          return route.fulfill({path:file});
        }
        if(pathname==='/api/platform/me')return route.fulfill({json:profile});
        if(pathname==='/api/platform/members')return route.fulfill({json:{success:true,members:[
          {telegram_id:33,display_name:'Synthetic manager',active:true},
          {telegram_id:34,display_name:'Synthetic alternate',active:true},
          {telegram_id:35,display_name:'Inactive employee',active:false}
        ]}});
        let result={};
        if(/\/agents\/agent-1\/triggers(?:\/trigger-fixture)?$/.test(pathname)){
          if(['POST','PATCH'].includes(route.request().method())){
            triggerWrites++;savedRule=JSON.parse(route.request().postData());
            result={...savedRule,id:'trigger-fixture',version:1};
          }else{result=savedRule?[{...savedRule,id:'trigger-fixture',version:1}]:[];}
        }
        else if(pathname.endsWith('/agents/agent-1/tools')){
          if(route.request().method()==='PATCH'){
            const body=route.request().postDataJSON();
            assert.equal(body.expected_version,toolVersion);
            assert.equal(body.expected_tenant_id,tenant);
            assert.equal(body.expected_user_id,11);
            toolGrant=body.grants['task.create'];
            readToolGrant=body.grants['crm.documents'];
            phoneToolGrant=body.grants['customer.save_phone'];
            toolVersion++;
          }
          result={available:true,catalog:[{id:'task.create',available:true,modes:['denied','approval','automatic']},
            {id:'crm.documents',available:true,modes:['denied','approval','automatic']},
            {id:'customer.save_phone',available:true,modes:['denied','approval','automatic']},
            {id:'not.connected',available:false,modes:['denied']}],
            grants:{'task.create':toolGrant,'crm.documents':readToolGrant,'customer.save_phone':phoneToolGrant},version:toolVersion};
        }
        else if(pathname.endsWith('/agents/options'))result=options;
        else if(pathname.endsWith('/agents/agent-1')&&route.request().method()==='PATCH'){
          agentPatchCount++;await new Promise(resolve=>{releaseAgentSave=resolve;notifyAgentSave?.();});
          if(failAgentSave)return route.fulfill({status:503,json:{success:false,error:'Synthetic save failed'}});
          currentAgent={...currentAgent,...route.request().postDataJSON(),version:currentAgent.version+1};
          result=currentAgent;
        }
        else if(pathname.endsWith('/agents'))result=[currentAgent,tiktok,instagram];
        else if(pathname.endsWith('/knowledge')){
          const id=new URL(route.request().url()).searchParams.get('id');
          if(id){knowledgeDetailCount++;result={id,content:'Verified plain text <example>.'};}
          else{knowledgeListCount++;result=kbFixtures;}
        }
        else if(pathname.endsWith('/agents/settings'))result={enabled:true};
        else if(pathname.endsWith('/dialogs'))result={dialogs:[],channels:[],agents:[],next_offset:null};
        else if(pathname.endsWith('/support-tickets'))result={tickets:[],channels:[],members:[],next_offset:null};
        else if(pathname.endsWith('/dialog-consultations/destinations'))result={destinations:[]};
        return route.fulfill({json:{success:true,result}});
      });
      await page.goto('https://crm.test/app?view=ai_agents');
      await selectAppLanguage(page,locale);
      if(!before){
        const tiktokCard=page.locator('.ai-company-agent').filter({has:page.locator('[data-edit-agent=agent-tiktok]')});
        await tiktokCard.waitFor({timeout:8000});
        assert.equal(await tiktokCard.locator('small').last().textContent(),'TikTok');
        const igCard=page.locator('.ai-company-agent').filter({has:page.locator('[data-edit-agent=agent-instagram]')});
        assert.equal(await igCard.locator('small').last().textContent(),'Instagram');
      }
      await page.locator('[data-edit-agent=agent-1]').click({timeout:8000});
      const editor=page.locator('#aiAgentEditor');
      await editor.waitFor({timeout:8000});
      if(!before){
        await editor.locator('[data-ai-section-nav=triggers]').click();
        assert.equal(new URL(page.url()).searchParams.get('ai_section'),'triggers');
        await editor.locator('[data-ai-section-nav=follow-ups]').click();
        assert.equal(new URL(page.url()).searchParams.get('ai_agent'),'agent-1');
        await page.reload();
        await page.waitForFunction(()=>document.getElementById('aiAgentEditor').dataset.aiActivePane==='follow-ups');
        await page.goBack();
        await page.waitForFunction(()=>document.getElementById('aiAgentEditor').dataset.aiActivePane==='triggers');
        await page.reload();
        await page.waitForFunction(()=>document.getElementById('aiAgentEditor').dataset.aiActivePane==='triggers');
        await editor.locator('[data-ai-section-nav=basics]').click();
        const replyMode=editor.locator('#aiAgentMode');
        assert(await replyMode.isVisible());
        assert.equal(await replyMode.inputValue(),'manual');
        assert.deepEqual(await replyMode.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value)),['automatic','review','manual']);
        assert.equal(await editor.locator('#aiGenerateManually,#aiReviewBeforeSend,#aiEffectiveAutoSend').count(),0);
        await replyMode.selectOption('automatic');
        assert.equal(await replyMode.inputValue(),'automatic');
        await replyMode.selectOption('review');
        assert.equal(await replyMode.inputValue(),'review');
        const selectedLabel=await replyMode.locator('option:checked').textContent();
        assert.equal(selectedLabel,{ru:'Полуавтоматический',az:'Yarı avtomatik',en:'Semi-automatic'}[locale]);
        assert.match(await editor.locator('#aiAgentModeHelp').textContent(),/принятия|qəbul|accepted/);
        await replyMode.selectOption('manual');
        const picker=page.locator('#aiChannelSelected');
        await picker.locator('.staff-source-chip').first().waitFor({timeout:8000});
        assert.equal(await picker.locator('.staff-source-chip').count(),3);
        await picker.locator('.staff-source-toggle').click();
        const search=picker.locator('input[type=search]');
        await search.fill('TikTok');
        const choices=picker.locator('.staff-source-option:visible');
        assert.equal(await choices.count(),1);
        await choices.first().locator('input').check();
        assert.equal(await picker.locator('.staff-source-chip').count(),4);
        await search.click();await search.fill('Instagram');assert.equal(await choices.count(),1);
        await choices.first().locator('input').check();
        assert.equal(await picker.locator('.staff-source-chip').count(),5);
        await search.press('Escape');
        assert.equal(await search.isVisible(),false);
        const pipeline=editor.locator('[data-pipeline="kommo"]');
        await pipeline.locator('[data-pipeline-instructions] > summary').click();
        await pipeline.locator('[data-stage-rule]:visible > summary').click();
        await pipeline.locator('textarea:visible').fill('Проверь текущий этап сделки.');
        assert.equal(await pipeline.locator('textarea:visible').count(),1);
        assert.equal(await editor.locator('[data-pipeline="native_stage"]').count(),1);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        await editor.locator('[data-ai-section-nav="tools"]').click();
        const tools=editor.locator('#aiTools'), mode=tools.locator('[data-ai-tool="task.create"]');
        await mode.waitFor();
        assert.deepEqual(await mode.locator('option').evaluateAll(items=>items.map(item=>item.value)),['denied','approval','automatic']);
        assert.equal(await mode.inputValue(),'denied');
        await mode.selectOption('approval');
        await tools.locator('[data-ai-tool="crm.documents"]').selectOption('approval');
        await tools.locator('[data-ai-tool="customer.save_phone"]').selectOption('approval');
        await Promise.all([
          page.waitForResponse(response=>response.url().endsWith('/agents/agent-1/tools')&&response.request().method()==='PATCH'),
          tools.locator('button').click()
        ]);
        assert.equal(toolGrant,'approval');
        assert.equal(readToolGrant,'approval');
        assert.equal(phoneToolGrant,'approval');
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'phone disclaimer fits the active Tools pane');
        assert.equal(toolVersion,1);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        await editor.locator('[data-ai-section-nav="triggers"]').click();
        await page.locator('#aiTriggerCreate').click();
        const triggerTheme={};
        for(const theme of ['light','dark']){await page.evaluate(value=>document.documentElement.dataset.appTheme=value,theme);triggerTheme[theme]=await page.locator('.ai-trigger-main-card').evaluate(el=>getComputedStyle(el).backgroundColor);}
        assert.notEqual(triggerTheme.light,triggerTheme.dark,'trigger editor cards follow the active theme');
        for(const selector of ['.ai-trigger-main-card','[data-trigger-section="fields"]','[data-trigger-section="actions"]','[data-trigger-section="advanced"]','.ai-trigger-editor-footer'])assert.equal(await page.locator(selector).count(),1,`Quill-style trigger editor renders ${selector}`);
        await page.locator('[data-trigger-sections-toggle="closed"]').click();
        assert.equal(await page.locator('[data-trigger-section="fields"]').evaluate(el=>el.open),false,'collapse all closes editor sections');
        await page.locator('[data-trigger-sections-toggle="open"]').click();
        assert.equal(await page.locator('[data-trigger-section="fields"]').evaluate(el=>el.open),true,'expand all opens editor sections');
        await page.evaluate(()=>document.documentElement.dataset.appTheme='light');
        assert.equal(await page.locator('#aiTriggerType').inputValue(),'semantic');
        await page.locator('#aiTriggerName').fill('Renewal draft');
        await page.locator('#aiSemanticText').fill('Customer wants to extend the agreement');
        await page.locator('#aiSemanticReply').fill('Offer renewal options');
        await page.locator('.ai-trigger-action-picker > summary').click();
        await page.locator('[name=aiTriggerAction][value=handoff]').check();
        await page.locator('[name=aiTriggerAction][value=call_expert]').check();
        await page.locator('#aiTriggerOrder [data-trigger-index="1"][data-trigger-move="-1"]').click();
        // The CRM executor rejects mixing its actions with legacy handoff/expert actions.
        await page.locator('[name=aiTriggerAction][value=handoff]').uncheck();
        await page.locator('[name=aiTriggerAction][value=call_expert]').uncheck();
        await page.locator('[name=aiTriggerAction][value=crm_create_task]').check();
        await page.locator('[name=aiTriggerAction][value=crm_read_documents]').check();
        await page.locator('[name=aiTriggerAction][value=crm_capture_phone]').check();
        await page.locator('#aiNativeTaskText').fill('Проверить условия продления');
        await page.locator('#aiAddTrigger').click();
        await page.locator('[data-trigger-test=trigger-fixture]').waitFor({timeout:8000});
        assert.equal(savedRule.enabled,false);
        assert.deepEqual(savedRule.actions,['crm_create_task','crm_read_documents','crm_capture_phone']);
        assert(!Object.keys(savedRule.condition).some(key=>/phone/i.test(key)),'phone value is never configured by the rule editor');
        assert.equal(savedRule.condition.semantic.limit,1);
        assert.equal(savedRule.condition.semantic.text,'Customer wants to extend the agreement');
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        await page.locator('[data-trigger-edit=trigger-fixture]').click();
        for(const action of ['crm_create_task','crm_read_documents','crm_capture_phone'])await page.locator('[name=aiTriggerAction][value='+action+']').uncheck();
        for(const action of ['crm_create_deal','crm_assign_deal','crm_move_deal'])await page.locator('[name=aiTriggerAction][value='+action+']').check();
        await page.locator('#aiAddTrigger').click();
        assert.deepEqual(savedRule.actions,['crm_create_task','crm_read_documents','crm_capture_phone'],'missing responsible blocks saving');
        await page.locator('#aiNativeResponsibleId').fill('11');
        await page.locator('#aiTriggerOrder [data-trigger-index="1"][data-trigger-move="-1"]').click();
        await page.locator('#aiAddTrigger').click();
        assert.deepEqual(savedRule.actions,['crm_create_task','crm_read_documents','crm_capture_phone'],'reordering assignment before creation blocks saving');
        await page.locator('#aiTriggerOrder [data-trigger-index="1"][data-trigger-move="-1"]').click();
        await page.locator('#aiAddTrigger').click();
        await page.locator('[data-trigger-test=trigger-fixture]').waitFor();
        assert.deepEqual(savedRule.actions,['crm_create_deal','crm_assign_deal','crm_move_deal']);
        assert.equal(savedRule.condition.native_responsible_id,11);
        await page.locator('[data-trigger-edit=trigger-fixture]').click();
        for(const action of ['crm_create_deal','crm_move_deal'])await page.locator('[name=aiTriggerAction][value='+action+']').uncheck();
        await page.locator('#aiCrmDealTarget').selectOption('existing');
        await page.locator('#aiAddTrigger').click();
        await page.locator('[data-trigger-test=trigger-fixture]').waitFor();
        assert.deepEqual(savedRule.actions,['crm_assign_deal']);
        assert.equal(savedRule.condition.crm_deal_target,'existing');
        assert.equal(savedRule.condition.native_responsible_id,11);
        assert.equal(savedRule.condition.deal_id,undefined,'configuration never preselects a document');

        await page.locator('#aiTriggerCreate').click();
        await page.locator('#aiIntakeIntent').selectOption('manager_request');
        await page.locator('#aiIntakeTemplate').click();
        assert.equal(await page.locator('#aiTriggerEnabled').isChecked(),false);
        assert.equal(await page.locator('[name=aiTriggerAction][value=crm_create_deal]').isVisible(),false);
        await page.locator('#aiIntakeAssignee').selectOption({label:'Synthetic manager'});
        await page.locator('#aiIntakeDueHours').fill('6');
        await page.locator('#aiSemanticText').fill('Custom callback condition');
        await page.locator('#aiAddTrigger').click();
        await page.locator('[data-trigger-edit=trigger-fixture]').click();
        assert.equal(await page.locator('#aiIntakeIntent').inputValue(),'manager_request');
        assert.equal(await page.locator('#aiIntakeAssignee').inputValue(),'33');
        assert.equal(await page.locator('#aiIntakeDueHours').inputValue(),'6');
        assert.equal(savedRule.condition.semantic.text,'Custom callback condition');
        assert.deepEqual(savedRule.actions,['crm_create_task']);
        assert.equal(savedRule.enabled,false);
        assert.equal(savedRule.condition.sales_handoff,undefined,'legacy callback is never opted in by the template');
        const handoff=page.locator('#aiSalesHandoffEnabled'),handoffMode=page.locator('#aiSalesHandoffMode');
        assert.equal(await handoff.isChecked(),false);
        await handoff.check();
        assert.equal(await page.locator('#aiIntakeAssignee').isVisible(),false);
        const manager=id=>page.locator('#aiSalesHandoffPool input[value="'+id+'"]');
        assert.equal(await manager(35).count(),0);
        let previousWrites=triggerWrites;
        await page.locator('#aiAddTrigger').click();
        assert.equal(triggerWrites,previousWrites,'an empty handoff pool does not submit');
        await manager(33).check();
        await manager(34).check();
        await page.locator('#aiAddTrigger').click();
        assert.equal(triggerWrites,previousWrites,'fixed mode cannot silently pick one of two managers');
        await manager(34).uncheck();
        assert.equal(await handoffMode.isVisible(),true,'the settings panel is visible while editing a trigger');
        for(const mode of ['fixed','choose','round_robin','least_load']){
          await handoffMode.selectOption(mode);
          if(mode!=='fixed'&&!await manager(34).isChecked())await manager(34).check();
          const ids=mode==='fixed'?[33]:[33,34];
          await Promise.all([
            page.waitForResponse(response=>response.url().endsWith('/triggers/trigger-fixture')&&response.request().method()==='PATCH'),
            page.locator('#aiAddTrigger').click()
          ]);
          await page.locator('[data-trigger-edit=trigger-fixture]').waitFor({state:'visible'});
          assert.deepEqual(savedRule.actions,['crm_create_task']);
          assert.deepEqual(savedRule.condition.sales_handoff,{mode,manager_ids:ids});
          assert.equal(savedRule.condition.crm_task_due_hours,6);
          assert.equal(savedRule.condition.native_responsible_id,'');
          assert.equal(savedRule.condition.target_stage_id,undefined);
          assert.equal(savedRule.enabled,false);
          await page.locator('[data-trigger-edit=trigger-fixture]').click();
          if(mode==='fixed'){assert.equal(new URL(page.url()).searchParams.get('ai_trigger'),'trigger-fixture');await page.reload();await page.locator('#aiTriggerName').waitFor({state:'visible'});assert.equal(await page.locator('#aiTriggerName').inputValue(),savedRule.name);await page.goBack();await page.locator('[data-trigger-edit=trigger-fixture]').waitFor({state:'visible'});await page.goForward();await page.locator('#aiTriggerName').waitFor({state:'visible'});}
          assert.equal(await handoff.isChecked(),true);
          assert.equal(await handoffMode.inputValue(),mode);
          assert.equal(await manager(33).isChecked(),true);
          assert.equal(await manager(34).isChecked(),mode!=='fixed');
        }
        await page.locator('#aiIntakeIntent').selectOption('qualified_lead');
        assert.equal(await handoff.isChecked(),true,'the opt-in applies to qualified leads as well');
        await page.locator('#aiIntakeDueHours').fill('721');
        previousWrites=triggerWrites;
        await page.locator('#aiAddTrigger').click();
        assert.equal(triggerWrites,previousWrites,'out-of-range deadline does not submit');
        await page.locator('#aiIntakeDueHours').fill('6');
        await page.locator('#aiIntakeIntent').selectOption('technical_issue');
        await page.locator('#aiIntakeTemplate').click();
        assert.deepEqual(await page.locator('#aiTriggerOrder li').count(),2);
        assert.equal(await handoff.isChecked(),false);
        assert.equal(await handoff.isVisible(),false);
        assert.equal(await page.locator('#aiIntakeAssignee').isVisible(),true);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        await page.locator('[data-trigger-return]').click();
        await page.locator('[data-trigger-test=trigger-fixture]').click();
        await page.locator('#testingTriggerTarget').waitFor({timeout:8000});
        assert.equal(await page.locator('#testingVirtualAgent').inputValue(),'agent-1');
      }
      assert.deepEqual(errors,[]);
      if(screenshotDir&&locale==='ru'){
        fs.mkdirSync(screenshotDir,{recursive:true});
        await editor.evaluate(node=>node.scrollIntoView({block:'start'}));
        await page.screenshot({path:path.join(screenshotDir,`ai-editor-${before?'before':'after'}-${width}.png`)});
        if(!before){
          for(const [section,key] of [['#aiKommoScope','pipelines'],['#aiChannelScope','channels']]){
            await page.locator(section).screenshot({path:path.join(screenshotDir,`ai-editor-${key}-${width}.png`)});
          }
        }
      }
      if(!before){
        const nav=pane=>page.locator('[data-ai-section-nav="'+pane+'"]');
        await page.goto('https://crm.test/app?view=ai_agents');
        await selectAppLanguage(page,locale);
        await page.locator('[data-edit-agent="agent-1"]').click();
        await nav('basics').click();
        const editName=page.locator('#aiAgentName'),save=page.locator('#aiSaveAgent');
        await editName.fill('Updated synthetic agent');
        const savedMode=page.locator('#aiAgentMode');
        await savedMode.selectOption('review');
        await nav('schedule').click();
        const shift=day=>page.locator('[data-schedule-day="'+day+'"]');
        const start=day=>shift(day).locator('[name=aiScheduleStart]');
        const end=day=>shift(day).locator('[name=aiScheduleEnd]');
        assert.equal(await start(4).inputValue(),'20:00');
        assert.equal(await end(6).inputValue(),'08:00');
        await start(5).fill('17:00');
        await start(6).fill('17:00');
        assert.match(await page.locator('#aiScheduleStatus').textContent(),/20:00–08:00/);
        assert.match(await page.locator('#aiScheduleStatus').textContent(),/17:00–08:00/);
        assert(await page.locator('#aiScheduleWeek').evaluate(node=>node.scrollWidth<=node.clientWidth+1));
        const expectedSchedule={timezone:'Asia/Baku',windows:[
          {days:[0,1,2,3,4],start:'20:00',end:'08:00'},{days:[5,6],start:'17:00',end:'08:00'}]};
        const checkSaving=async expected=>{
          const dispatched=new Promise(resolve=>{notifyAgentSave=resolve;});
          await save.click();
          await dispatched;
          await page.waitForFunction(()=>document.getElementById('aiSaveAgent').getAttribute('aria-busy')==='true');
          assert.equal(await save.isDisabled(),true);
          assert.equal(await save.evaluate(node=>getComputedStyle(node,'::before').display),'inline-block');
          assert.equal(await page.locator('#aiCancelAgent').isDisabled(),true);
          await save.evaluate(node=>node.onclick()); // Also exercise the handler's own duplicate guard.
          assert.equal(agentPatchCount,expected);
          releaseAgentSave();
          await page.waitForFunction(()=>document.getElementById('aiSaveAgent').getAttribute('aria-busy')==='false');
        };
        await checkSaving(1);
        assert.match(await page.locator('#aiEditorNotice').textContent(),/Synthetic save failed/);
        assert.equal(await editName.inputValue(),'Updated synthetic agent');
        assert.equal(await savedMode.inputValue(),'review');
        failAgentSave=false;
        await checkSaving(2);
        assert.equal(currentAgent.name,'Updated synthetic agent');
        assert.equal(currentAgent.mode,'review');
        assert.deepEqual(currentAgent.schedule,expectedSchedule);
        await nav('basics').click();
        await savedMode.selectOption('automatic');await checkSaving(3);
        assert.equal(currentAgent.mode,'automatic');
        await savedMode.selectOption('manual');await checkSaving(4);
        assert.equal(currentAgent.mode,'manual');
        assert.equal(await page.locator('#aiEditorPageTitle').textContent(),'Updated synthetic agent');
        await page.reload();
        await selectAppLanguage(page,locale);
        await page.waitForFunction(()=>document.getElementById('aiAgentEditor').dataset.aiActivePane==='basics');
        await nav('schedule').click();
        assert.equal(await start(0).inputValue(),'20:00');
        assert.equal(await start(5).inputValue(),'17:00');
        assert.equal(await start(6).inputValue(),'17:00');
        assert.equal(await end(6).inputValue(),'08:00');
        await nav('knowledge').click();
        assert.equal(knowledgeListCount,0,'agent card must not fetch the company catalog');
        const link=page.locator('a[data-knowledge-center-link]');
        assert.equal(await link.getAttribute('href'),'/app?view=knowledge_center&agent_id=agent-1');
        assert.equal(await page.locator('#aiKnowledgeEntry').getAttribute('open'),null);
        await page.locator('#aiKnowledgeEntry summary').click();
        assert(await page.locator('#aiKnowledgeContent').isVisible(),'source upload stays available on demand');
        await link.click();
        const card=page.locator('.kc-card').filter({hasText:'Agent own source'});
        await card.waitFor();
        assert.equal(await page.locator('.kc-card').count(),2);
        assert.equal(knowledgeDetailCount,0);
        await card.locator('[data-kc-source]').click();
        const text=card.locator('[data-kc-source-content]');
        await text.waitFor();
        assert.equal(await text.textContent(),'Verified plain text <example>.');
        assert.equal(knowledgeDetailCount,1);
        assert.deepEqual(errors,[]);
      }
      console.log(`PASS ${before?'before':'after'} ${width}px ${locale}`);
      await page.close();
    }
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
