const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs'),source='00000000-0000-0000-0000-000000000101',tenant='00000000-0000-0000-0000-000000000102';
const route={provider:'instagram',channel_id:source,conversation_id:'300',source_revision:'exact-source-generation'};
const refresh=page=>page.evaluate(identity=>window.tenantInstagramDialogs.openRoute(identity),route);
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||chromium.executablePath()});
  try{
    for(const [width,lang] of [[1280,'ru'],[390,'az'],[390,'en']]){
      const page=await browser.newPage({viewport:{width,height:850}});
      const errors=[];page.on('pageerror',error=>errors.push(error.message));
      const work={state:'accepted',operator:'123',revision:3,source_revision:route.source_revision,last_incoming:'mid1',available_actions:[]};
      const messages=Array.from({length:22},(_,i)=>({id:'old'+i,kind:'text',body:'Earlier synthetic message '+i,
        direction:i%2?'outgoing':'incoming',ts:1799999980000000+i*500000}));
      messages.push({id:'mid1',kind:'text',body:'Need help',direction:'incoming',ts:1800000000000000});
      const agents=[{id:'00000000-0000-0000-0000-000000000113',name:'Manual',mode:'manual'},{id:'00000000-0000-0000-0000-000000000114',name:'Reviewer',mode:'review'}];
      const ai={available:true,review:false,crm_tools:true,agent_name:'Manual',assignment:{agents,revision:0,current_agent_id:agents[0].id}};
      const scenario={id:'follow',name:'Call customer',condition:'Call requested',version:2};
      const calls=[],staffNotes=[],sends=[],follow=[],decisions=[],activity=[];
      let response='draft',canReply=true,resume,markHeld,historyCount=0,active=false;
      await page.route('**/*',async request=>{
        const req=request.request(),url=new URL(req.url()),p=url.pathname,q=url.searchParams;
        const reply=(json,status=200)=>request.fulfill({json,status});
        if(p==='/app')return request.fulfill({path:path.join(docs,'tenant-app.html')});
        if(p.startsWith('/assets/')){
          const file=path.join(docs,path.basename(p));
          return fs.existsSync(file)?request.fulfill({path:file}):reply({},404);
        }
        if(p==='/api/platform/me')return reply({success:true,member:{tenant_id:tenant,telegram_id:123,role:'employee',active:true},
          capabilities:{instagram_inbox:source,modules:{dialogs:true}}});
        if(p.endsWith('/instagram/dialogs')){
          assert.equal(q.get('expected_tenant_id'),tenant);assert.equal(q.get('expected_user_id'),'123');
          if(req.method()==='GET'&&!q.has('thread'))return reply({dialogs:[{id:'300',title:'Test customer',username:'customer',updated:messages.at(-1).ts,work,can_reply:canReply,can_comment:canReply}]});
          if(req.method()==='GET'){
            assert.equal(q.get('source_revision'),route.source_revision);historyCount++;
            return reply({messages,work,ai,ai_activity_events:activity,account_username:'company',can_reply:canReply,can_comment:canReply});
          }
          if(q.has('read'))return reply({state:'read'});
          const mode=q.get('ai'),data=req.postDataJSON();
          if(!mode){(q.has('comment')?staffNotes:sends).push(data);return reply({state:'accepted',provider_id:'unexpected'});}
          assert.equal(data.revision,work.revision);assert.equal(data.thread,route.conversation_id);
          assert.equal(data.source_revision,route.source_revision);assert.equal(data.source_message_id,work.last_incoming);
          assert.match(data.request,/^[0-9a-f-]{36}$/);calls.push(mode);
          if(mode==='assign'){
            assert.equal(data.assignment_revision,ai.assignment.revision);assert.equal(data.agent_id,agents[1].id);
            ai.assignment.current_agent_id=agents[1].id;ai.assignment.revision++;ai.agent_name='Reviewer';ai.review=true;
            return reply({state:'applied',assignment_revision:ai.assignment.revision});
          }
          if(response==='price')return reply({error:'ai_spend_price_unknown'},409);
          if(response==='budget')return reply({error:'ai_spend_budget_exhausted'},429);
          if(response==='wait')await new Promise(resolve=>{resume=resolve;markHeld();});
          if(response==='approval')return reply({approval_required:true,source_message_id:data.source_message_id,tool_operations:[{id:'r',tool_id:'crm.documents',text:'Read'}]});
          return reply({available:true,source_message_id:data.source_message_id,text:'AI proposal',tool_operations:[{id:'t',tool_id:'task.create',text:'Call customer'}]});
        }
        if(p.startsWith('/api/platform/ai/tool-operations/')){
          const data=req.postDataJSON();assert.equal(data.expected_user_id,123);decisions.push([p.split('/').at(-1),data.decision]);
          return reply({success:true,result:{state:'applied',result:{private_document:'PRIVATE_DOCUMENT_SENTINEL'}}});
        }
        if(p==='/api/platform/ai/dialogs/follow-ups'){
          const data=req.postDataJSON();assert.equal(data.provider,'instagram');assert.equal(data.channel_id,source);assert.equal(data.conversation_id,'300');
          assert.equal(data.lead_id,0);assert.equal(data.source_revision,route.source_revision);follow.push(data.action);
          if(data.action==='start'){assert.equal(data.revision,work.revision);assert.equal(data.source_message_id,messages.at(-1).id);active=true;}
          else {assert.equal(data.revision,undefined);if(data.action==='cancel')active=false;}
          return reply({success:true,result:{scenarios:[scenario],sequences:active?[{id:'seq',name:'Sequence',state:'active'}]:[]}});
        }
        return reply({success:true,result:p.endsWith('/dialogs')?{dialogs:[],channels:[],agents:[],next_offset:null}:{}});
      });
      await page.goto('https://crm.test/app?view=dialogs&site_lang='+lang);
      await page.locator('[data-thread-key*="instagram"]').click();
      const draft=page.locator('[data-ig-draft]'),text=page.locator('#operatorConversationContent .operator-composer textarea');
      await draft.waitFor();await text.fill('Staff draft');
      await draft.click();await page.locator('#operatorAIToolOperations').getByText(/Call customer/).waitFor();
      assert.equal(await text.inputValue(),'Staff draft');assert.deepEqual(decisions,[]);
      await page.locator('#operatorAIToolOperations button').first().click();
      assert.deepEqual(decisions,[['t','approve']]);
      const editorBefore=await text.elementHandle();
      const messageBefore=await page.locator('[data-message-id="mid1"]').elementHandle();
      const created={id:'ai-tool:7d61bf5e-5fa2-4bf2-9d51-415df0635138',kind:'ai_task_created',
        at:new Date(messages[0].ts/1000+1000).toISOString(),note:'PRIVATE_AUDIT_BODY'};
      const stopped={id:'ai-transition:ea69ec1d-682c-44e0-a9ba-7408e98a211e',kind:'ai_agent_paused',
        at:new Date(messages[0].ts/1000+2000).toISOString()};
      await text.focus();
      await editorBefore.evaluate(node=>node.setSelectionRange(2,6));
      const anchor=await page.locator('[data-message-id="old7"]').elementHandle();
      const anchorOffset=await anchor.evaluate(node=>{
        const log=node.closest('[role="log"]');
        log.scrollTop+=node.getBoundingClientRect().top-log.getBoundingClientRect().top+3;
        return node.getBoundingClientRect().top-log.getBoundingClientRect().top;
      });
      activity.push(created,created,stopped);
      // Trigger the regular inbox poll without reopening the dialog or
      // changing the message list, work revision or incoming cursor.
      await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
      const recorded=page.locator('[data-operator-timeline-event^="ai-"]');
      await recorded.last().waitFor();
      const labels={ru:['ИИ создал задачу','ИИ приостановлен в этом диалоге'],
        az:['Süni intellekt tapşırıq yaratdı','Bu dialoqda süni intellekt dayandırıldı'],
        en:['AI created a task','AI paused in this dialog']}[lang];
      assert.equal(await recorded.count(),2);
      for(let i=0;i<labels.length;i++)assert.equal(await recorded.nth(i).locator('span').textContent(),labels[i]);
      assert(!((await recorded.first().innerText()).includes(created.note)));
      assert(await editorBefore.evaluate(node=>node===document.querySelector('#operatorConversationContent .operator-composer textarea')));
      assert(await messageBefore.evaluate(node=>node===document.querySelector('[data-message-id="mid1"]')));
      assert.equal(await text.inputValue(),'Staff draft');
      assert(await editorBefore.evaluate(node=>document.activeElement===node&&node.selectionStart===2&&node.selectionEnd===6));
      assert(await anchor.evaluate((node,top)=>{
        const log=node.closest('[role="log"]');
        return !!log&&Math.abs(node.getBoundingClientRect().top-log.getBoundingClientRect().top-top)<2;
      },anchorOffset));

      await page.locator('[data-ig-follow]').click();
      const live=page.locator('#operatorLiveFollowUps');await live.getByRole('combobox').selectOption('follow');
      await live.getByRole('button',{name:/Запустить|Başlat|^Start$/}).click();
      await live.getByRole('button',{name:/Остановить|Ardıcıllığı dayandır|Cancel sequence|Dayandır/}).click();
      await page.waitForFunction(()=>!document.querySelector('#operatorLiveFollowUps')?.textContent.includes('Sequence'));
      assert.deepEqual(follow,['list','start','cancel']);
      response='approval';await draft.click();await page.locator('#operatorAIToolOperations button').first().click();
      assert.deepEqual(decisions.at(-1),['r','approve']);assert.equal(await text.inputValue(),'Staff draft');
      assert(!(await page.locator('#operatorConversationContent').innerText()).includes('PRIVATE_DOCUMENT_SENTINEL'));
      await page.locator('#operatorMoreActions summary').click();const save=page.locator('[data-ig-agent-save]');
      await save.locator('..').getByRole('combobox').selectOption(agents[1].id);await save.click();
      await page.waitForFunction(()=>Array.from(document.querySelectorAll('.operator-agent-label')).some(n=>n.textContent.includes('Reviewer')));
      assert.deepEqual(calls,['reply','reply','assign']);
      await page.locator('#operatorMoreActions summary').click();
      await text.fill('');response='draft';
      const incoming=id=>{messages.push({id,kind:'text',body:'New customer question',direction:'incoming',ts:messages.at(-1).ts+10});work.last_incoming=id;};
      incoming('mid2');await refresh(page);
      await page.waitForFunction(()=>document.querySelector('#operatorConversationContent .operator-composer textarea').value==='AI proposal');
      await refresh(page);assert.equal(calls.filter(v=>v==='review').length,1);
      await text.fill('Keep this');response='wait';
      // Wait until the mock server has received and validated the exact old
      // turn, not just until Chromium emits its outgoing request.
      const held=new Promise(resolve=>{markHeld=resolve;});await draft.click();await held;
      incoming('mid3');await refresh(page);resume();
      await page.waitForFunction(()=>!document.querySelector('[data-ig-draft]').disabled);
      assert.equal(await text.inputValue(),'Keep this');assert.equal(await page.locator('#operatorAIToolOperations').count(),0);
      response='price';await draft.click();
      await page.getByText(/Для этой модели не настроена стоимость|Bu modelin qiyməti təyin edilməyib|This model has no configured price/).waitFor();
      assert.equal(await text.inputValue(),'Keep this');
      response='budget';await draft.click();
      await page.getByText(/Лимит расходов на ИИ исчерпан|AI büdcə limiti bitib|The AI spending limit has been reached/).waitFor();
      assert.equal(await text.inputValue(),'Keep this');
      canReply=false;await refresh(page);assert(await draft.isDisabled());assert(await page.locator('[data-ig-follow]').isHidden());
      await page.evaluate(()=>window.tenantOperator.closeDialog(false,true,true));
      await page.locator('[data-thread-key*="instagram"]').click();
      await recorded.last().waitFor();
      assert.equal(await recorded.count(),2);
      assert(historyCount>=4);assert.deepEqual(sends,[]);assert.deepEqual(staffNotes,[]);assert.deepEqual(errors,[]);
      await page.close();
    }
    console.log('PASS Instagram AI drafts, approval, assignment, stale responses and Follow-ups in RU/AZ/EN');
    for(const [width,lang] of [[1280,'ru'],[390,'az'],[390,'en']]){
      const page=await browser.newPage({viewport:{width,height:850}});
      const errors=[],reads=[];page.on('pageerror',error=>errors.push(error.message));
      await page.route('**/*',async request=>{
        if(request.request().isNavigationRequest())return request.fulfill({
          contentType:'text/html',body:'<div id="fixture"></div>'});
        const url=new URL(request.request().url());reads.push(url);
        assert.equal(url.searchParams.get('thread'),route.conversation_id);
        assert.equal(url.searchParams.get('source_revision'),route.source_revision);
        assert.equal(url.searchParams.get('expected_user_id'),'123');
        return request.fulfill({json:{entries:[
          {kind:'ai_agent_handoff',at:'2026-12-05T12:12:10Z'},
          {kind:'attempt',status:'skipped',reason:'settings_changed',at:'2026-12-05T12:10:00Z'},
          {kind:'attempt',status:'unknown',reason:'<script>PRIVATE</script>',at:'2026-12-05T12:02:00Z'}
        ]}});
      });
      await page.goto('https://crm.test/app');
      await page.addScriptTag({path:path.join(docs,'tenant-instagram-ai.js')});
      await page.evaluate(({route,lang,tenant})=>{
        window.tenantI18n={language:lang};
        const secondary=document.querySelector('#fixture');
        secondary.innerHTML='<details id="operatorMoreActions"><summary>⋯</summary><div role="menu" class="operator-action-menu"></div></details>';
        const view={route,abort:new AbortController(),updateMenu(){}};
        window.tenantInstagramAI.mount({view,secondary,member:{tenant_id:tenant,telegram_id:123,role:'employee'},isCurrent:()=>true});
        if(secondary.querySelector('[data-instagram-ai-journal]'))throw Error('unexpected employee button');
        window.tenantInstagramAI.mount({view,secondary,member:{tenant_id:tenant,telegram_id:123,role:'owner'},isCurrent:()=>true});
        window.abortFixture=()=>view.abort.abort();
      },{route,lang,tenant});
      await page.locator('#operatorMoreActions summary').click();
      await page.locator('[data-instagram-ai-journal]').click();
      const modal=page.locator('[data-instagram-journal-panel]');
      await modal.getByText(/Настройки изменились|Parametrlər dəyişdi|Settings changed/).waitFor();
      assert.equal(await modal.locator('time').count(),3);
      assert(!(await modal.innerText()).includes('PRIVATE'));
      assert.equal(reads.length,1);
      await page.keyboard.press('Escape');
      await modal.waitFor({state:'detached'});
      assert.equal(await page.locator('#operatorMoreActions summary').evaluate(e=>e===document.activeElement),true);
      await page.locator('#operatorMoreActions summary').click();await page.locator('[data-instagram-ai-journal]').click();
      await page.evaluate(()=>window.abortFixture());
      await modal.waitFor({state:'detached'});
      assert.deepEqual(errors,[]);
      await page.close();
    }
    console.log('PASS Instagram owner AI journal read, redaction, responsive dialog and focus');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
