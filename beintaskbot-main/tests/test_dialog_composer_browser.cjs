const {revealAccountControl,selectAppLanguage}=require('./account_controls_browser.cjs');
/* Unchanged application HTML and real assets; every API/provider request mocked. */
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const root=path.join(__dirname,'..');
const tenant='00000000-0000-0000-0000-000000000101',channel='00000000-0000-0000-0000-000000000201';
const dialog={provider:'connect',lead_id:41,channel_id:channel,conversation_id:'994501234567@s.whatsapp.net',customer_kind:'contact',customer_name:'Customer',channel_name:'WhatsApp',display_state:'human',state:'human',ai_availability:'stopped',available_actions:[],can_send:true,controls_allowed:true,agent_status:'manual',agent_mode:'manual',agent_id:'00000000-0000-0000-0000-000000000301',agent_name:'Assigned Helper'};
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'worker',permissions:['dialogs'],active:true},capabilities:{modules:{dialogs:true}}};
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':chromium.executablePath()),args:['--no-sandbox']});
 try{
  for(const [width,height,language] of [[320,760,'ru'],[320,760,'az'],[360,800,'ru'],[360,800,'az'],[390,844,'ru'],[390,844,'az'],[430,900,'ru'],[430,900,'az'],[1280,900,'ru'],[1280,900,'az'],[390,844,'en'],[1280,900,'en']]){
   const page=await browser.newPage({viewport:{width,height}}),errors=[],calls=[];let attachmentPosts=0,mediaRequests=0,mediaStatus=503,mediaGate=null,releaseMedia=null;
   const testsEnter=language==='ru'&&(width===390||width===1280);
   const testsReview=language==='en';
   if(process.env.DIALOG_TEST_REVIEW_ONLY==='1'&&!testsReview){await page.close();continue;}
   const independent=testsReview&&width===1280,readScope='d'.repeat(64);
   const reviewCalls=()=>calls.filter(call=>call.path.endsWith('/dialogs/copilot'));
   let newIncoming=0,releaseReview=null,reviewGate=null;
   const activeDialog=testsReview?{...dialog,agent_mode:'review',agent_status:'review',reason:'operator_accepted',
     lifecycle_enabled:true,lifecycle:{id:'00000000-0000-4000-8000-000000000401',revision:1,
       state:'accepted',operator_id:33,can_close:true}}:dialog;
   if(independent)Object.assign(activeDialog,{state:'paused',reason:'operator_manual_control',can_resume_dialog_ai:true});
   let finishSend,accepted=false;
   const sendGate=new Promise(resolve=>{finishSend=resolve;});
   const sendCalls=()=>calls.filter(call=>call.path==='/api/platform/crm/chat/send'&&call.method==='POST');
   // Hold visibility delivery so this suite exercises the explicit menu fallback.
   await page.addInitScript(()=>{window.IntersectionObserver=class{observe(){}unobserve(){}disconnect(){}};});
   page.on('pageerror',error=>errors.push(error.message));page.on('dialog',dialog=>{if(!independent||dialog.type()!=='confirm')assert.fail('Unexpected native dialog');return dialog.accept();});
   // Production stores question templates in this tenant/employee scoped key.
   await page.addInitScript(({tenant})=>localStorage.setItem(`tenant.operator.copilot-question-templates.${tenant}:33`,JSON.stringify(Array.from({length:12},(_,i)=>({id:'template-'+i,name:'Saved question '+i,prompt:'Saved question'})))),{tenant});
   await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),name=url.pathname;calls.push({path:name,method:request.method(),body:request.postData()});
    if(name==='/app')return route.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(root,'docs/tenant-app.html'),'utf8')});
    if(name.startsWith('/assets/')){const file=path.join(root,'docs',path.basename(name));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
    if(name.endsWith('/crm/chat/attachment')){mediaRequests++;if(mediaGate)await mediaGate;if(mediaStatus!==200)return route.fulfill({status:mediaStatus,headers:{'Retry-After':'60'},json:{error:'Synthetic temporary file failure'}});const bytes=Buffer.alloc(44+32000);bytes.write('RIFF');bytes.writeUInt32LE(bytes.length-8,4);bytes.write('WAVEfmt ',8);bytes.writeUInt32LE(16,16);bytes.writeUInt16LE(1,20);bytes.writeUInt16LE(1,22);bytes.writeUInt32LE(8000,24);bytes.writeUInt32LE(16000,28);bytes.writeUInt16LE(2,32);bytes.writeUInt16LE(16,34);bytes.write('data',36);bytes.writeUInt32LE(32000,40);return route.fulfill({contentType:'audio/wav',body:bytes});}
    if(name==='/api/platform/me')return route.fulfill({json:independent?{...profile,capabilities:{...profile.capabilities,dialog_read_access_providers:['connect']}}:profile});
    if(independent&&name.endsWith('/dialogs/read-access'))return route.fulfill({json:{scope:readScope,read_window_ms:15000}});
    if(name==='/api/platform/crm/chat/send'&&request.method()==='POST'){
     if(testsEnter)await sendGate;
     accepted=true;
     return route.fulfill({json:{success:true,state:'accepted',message_id:'confirmed-reply'}});
    }
    if(independent&&name.endsWith('/resume')&&request.method()==='POST'){
     Object.assign(activeDialog,{state:'active',display_state:'active',reason:'',can_resume_dialog_ai:false});
     return route.fulfill({json:{success:true,result:{state:'active'}}});
    }
    if(testsReview&&name.endsWith('/dialogs/copilot')){
     assert.equal(request.postDataJSON().review,true);
     const observed=newIncoming;
     if(reviewGate)await reviewGate;
     return route.fulfill({json:{success:true,result:{available:true,text:observed?'AI suggestion '+observed:'AI suggestion',source_message_id:observed?'follow-up-'+observed:'after'}}});
    }
    if(name.endsWith('/crm/chat/media-capability'))return route.fulfill({json:{success:true,enabled:width===1280&&language==='ru'}});
    if(name.endsWith('/crm/chat/send-media')){
     attachmentPosts++;
     assert.match(request.postData(),/filename="screen.png"/);
     assert.match(request.postData(),/"lead_id":41/);
     return route.fulfill({json:{success:true,provider_accepted:true,delivery_state:'sent'}});
    }
    if(name.endsWith('/crm/chat/voice-capability'))return route.fulfill({json:{success:true,enabled:true,recovery_enabled:true}});
    let result={};
    if(name.endsWith('/dialogs/history'))result={dialog:activeDialog,messages:[{id:'voice-row',external_id:'voice-1',source:'connect',source_lead_id:41,source_channel_id:channel,source_conversation_id:dialog.conversation_id,direction:'incoming',message_type:'audio',body:'',media_version:'a'.repeat(64),duration_seconds:2,media_size_bytes:0,analysis_state:'failed',happened_at:'2026-10-21T10:00:00Z'},{id:'after-voice',external_id:'after',direction:'incoming',message_type:'text',body:'Message below the voice',happened_at:'2026-10-21T10:01:00Z'}],next_before:null};
    else if(name.endsWith('/dialogs')){
     // The cheap queue does not evaluate the exact-route Resume action.
     const {can_resume_dialog_ai,...listDialog}=activeDialog;
     result={dialogs:[{...listDialog,last_message_id:'m1',last_message_direction:'incoming',last_message_text:'Customer question',last_message_at:'2026-10-21T10:00:00Z'}],channels:[{id:'connect:'+channel,name:'WhatsApp'}],agents:[],next_offset:null};
    }
    else if(name.endsWith('/developer-marker'))result={enabled:false};
    else if(name.endsWith('/replies'))result={replies:[],consultations:[]};
    if(name.endsWith('/dialogs/history')&&accepted)result.messages.push({id:'sent-row',external_id:'connect:confirmed-reply',direction:'outgoing',message_type:'text',body:'First line\nSecond line',happened_at:'2026-10-21T10:02:00Z'});
    if(independent&&name.endsWith('/dialogs/history'))result.independent_read_scope=readScope;
    if(testsReview&&name.endsWith('/dialogs/history'))for(let i=1;i<=newIncoming;i++)result.messages.push({
      id:'incoming-'+i,external_id:'follow-up-'+i,direction:'incoming',message_type:'text',body:'Follow-up '+i,happened_at:'2026-10-21T10:0'+(i+2)+':00Z'});
    if(testsReview&&newIncoming&&name.endsWith('/dialogs'))result.dialogs[0].last_message_id='incoming-'+newIncoming;
    return route.fulfill({json:{success:true,result}});
   });
   try{
    await page.goto('https://crm.test/app?view=dialogs');await selectAppLanguage(page,language);
    await page.locator('.operator-row').first().click();
    const primary=page.locator('#operatorComposerPrimary'),ai=page.locator('#operatorAIActionMenu'),input=page.locator('#chatText');
    await primary.waitFor();assert.equal(await page.locator('#sendChat').isVisible(),false);
    if(testsReview){
      assert.match(await page.locator('.operator-row-status').first().textContent(),/Semi-automatic/);
      if(independent){
        await page.locator('#operatorMoreActions summary').click();
        const resume=page.getByRole('menuitem',{name:'Resume AI drafts'});
        const bg=()=>page.evaluate(()=>window.tenantOperator.refresh(false,false,{messageChangeOnly:true}));
        await resume.waitFor();
        await bg();
        assert.equal(await resume.isVisible(),true);
        // Exercise the exact history returned by the incremental polling path,
        // first revoking Resume, then restoring it on the same dialog.
        await input.fill('Preserved WhatsApp draft');
        await input.evaluate(el=>el.setSelectionRange(4,10));
        await page.evaluate(()=>{
          window.resumeRetainedNodes={input:document.querySelector('#chatText'),
            shell:document.querySelector('[data-operator-dialog]'),history:document.querySelector('#chatRows'),
            message:document.querySelector('[data-message-id="after-voice"]')};
        });
        const retainedResume=async()=>assert.deepEqual(await page.evaluate(()=>{
          const {input,shell,history,message}=window.resumeRetainedNodes;
          return [input===document.querySelector('#chatText'),shell.isConnected,history.isConnected,message.isConnected,
            document.activeElement===input,input.selectionStart,input.selectionEnd];
        }),[true,true,true,true,true,4,10],'Resume availability must update its own control without remounting the chat');
        Object.assign(activeDialog,{can_resume_dialog_ai:false});
        newIncoming=1;
        await bg();
        await page.locator('[data-message-id="incoming-1"]').waitFor();
        await resume.waitFor({state:'detached'});
        assert.equal(await input.inputValue(),'Preserved WhatsApp draft');
        await retainedResume();
        Object.assign(activeDialog,{can_resume_dialog_ai:true});
        newIncoming=2;
        await bg();
        await page.locator('[data-message-id="incoming-2"]').waitFor();
        await retainedResume();
        if(!await resume.isVisible())await page.locator('#operatorMoreActions summary').click();
        await resume.waitFor();
        assert.equal(await input.inputValue(),'Preserved WhatsApp draft');
        await input.fill('');
        newIncoming=0;
        await page.evaluate(()=>window.tenantOperator.refresh(false,false));
        if(!await resume.isVisible())await page.locator('#operatorMoreActions summary').click();
        await resume.waitFor();
        assert.equal(reviewCalls().length,0);
        await resume.click();
      }
      await page.waitForFunction(()=>document.querySelector('#chatText')?.value==='AI suggestion');
      assert.equal(sendCalls().length,0);
      assert.equal(reviewCalls().length,1);
      await input.fill('Agent approved this edit');
      await primary.click();
      await page.waitForFunction(()=>document.querySelector('#chatRows [data-message-id="sent-row"]'));
      assert.equal(sendCalls().length,1);
      assert.equal(JSON.parse(sendCalls()[0].body).text,'Agent approved this edit');
      await input.evaluate(element=>{window.reviewComposer=element;window.reviewFirstRow=document.querySelector('[data-message-id="after-voice"]');});
      newIncoming=1;
      await page.evaluate(()=>window.tenantOperator.refresh(false,true));
      await page.locator('[data-message-id="incoming-1"]').waitFor();
      await page.waitForFunction(()=>document.querySelector('#chatText')?.value==='AI suggestion 1',{},{timeout:3500});
      assert.equal(reviewCalls().length,2);
      assert.equal(sendCalls().length,1);
      assert(await input.evaluate(element=>element===window.reviewComposer&&window.reviewFirstRow===document.querySelector('[data-message-id="after-voice"]')));
      await input.fill('Employee is typing');await input.focus();await input.evaluate(element=>element.setSelectionRange(2,7));
      newIncoming=2;
      await page.evaluate(()=>window.tenantOperator.refresh(false,true));
      await page.locator('[data-message-id="incoming-2"]').waitFor();
      assert.equal(await input.inputValue(),'Employee is typing');
      assert(await input.evaluate(element=>element===window.reviewComposer&&document.activeElement===element&&element.selectionStart===2&&element.selectionEnd===7));
      assert.equal(reviewCalls().length,2);
      assert.equal(sendCalls().length,1);
      await input.fill('');
      reviewGate=new Promise(resolve=>{releaseReview=resolve;});
      newIncoming=3;
      await Promise.all([page.waitForRequest(request=>request.url().endsWith('/dialogs/copilot')),
        page.evaluate(()=>window.tenantOperator.refresh(false,true))]);
      await input.fill('Employee typed while draft was pending');
      const completedReview=page.waitForResponse(response=>response.url().endsWith('/dialogs/copilot'));
      releaseReview();reviewGate=null;
      await (await completedReview).finished();
      await page.evaluate(()=>window.tenantOperator.refresh(false,true));
      assert.equal(await input.inputValue(),'Employee typed while draft was pending');
      assert.equal(reviewCalls().length,3);
      assert.equal(sendCalls().length,1);
      assert.deepEqual(errors,[]);
      console.log('PASS review suggestions on new inbound: same editor, no auto-send or employee draft overwrite at '+width+'px');
      continue;
    }
    const fieldStyle=()=>input.evaluate(el=>{
      const css=getComputedStyle(el);return [css.borderTopWidth,css.backgroundColor,css.boxShadow];
    });
    assert.deepEqual(await fieldStyle(),['0px','rgba(0, 0, 0, 0)','none'],'idle field has no inner border');
    await input.focus();
    assert.deepEqual(await fieldStyle(),['0px','rgba(0, 0, 0, 0)','none'],'focus keeps the same field style');
    if(width===390&&language==='ru'){
      await page.evaluate(()=>document.documentElement.dataset.appTheme='dark');
      await input.blur();
      assert.deepEqual(await fieldStyle(),['0px','rgba(0, 0, 0, 0)','none'],'dark theme idle field has no inner border');
      await input.focus();
      assert.deepEqual(await fieldStyle(),['0px','rgba(0, 0, 0, 0)','none'],'dark theme focus keeps the same field style');
      await page.evaluate(()=>delete document.documentElement.dataset.appTheme);
    }
    await input.fill('Draft');assert.equal(await primary.getAttribute('data-action'),'send');
    assert.equal(await primary.getAttribute('data-icon'),'send');
    const rect=await primary.boundingBox();assert(rect.width>=44&&rect.height>=44);
    await ai.click();const menu=page.locator('#operatorAIActionChoices');assert.equal(await menu.isVisible(),true);assert.equal(await menu.locator('button').count(),3);
    const box=await menu.boundingBox();assert(box.x>=0&&box.x+box.width<=width+1);await page.keyboard.press('Escape');assert.equal(await menu.isVisible(),false);
    await ai.click();await menu.locator('#operatorCopilotToggle').click();assert.equal(await menu.isVisible(),false);assert.equal(await page.locator('#operatorCopilot').isVisible(),true);await page.locator('#operatorCopilotClose').click();await page.waitForFunction(()=>document.activeElement?.id==='operatorAIActionMenu');
    assert.equal(await input.inputValue(),'Draft');await input.fill('');assert.equal(await primary.getAttribute('data-action'),'voice');
    assert.equal(await primary.getAttribute('data-icon'),'voice');
    await page.locator('.operator-voice-mic').waitFor({state:'attached'});
    await page.locator('.operator-customer-voice').waitFor({state:'hidden'});
    const composerBox=await page.locator('.operator-composer').boundingBox(),buttonBox=await primary.boundingBox();
    assert(composerBox.y+composerBox.height-buttonBox.y-buttonBox.height<=7,'idle voice controls leave no blank footer');
    if(process.env.COMPOSER_SCREENSHOT_DIR&&width===1280&&language==='ru'){
      fs.mkdirSync(process.env.COMPOSER_SCREENSHOT_DIR,{recursive:true});
      await input.blur();
      await page.locator('.operator-composer').screenshot({path:path.join(process.env.COMPOSER_SCREENSHOT_DIR,'composer-idle.png')});
      await input.fill('Тестовый черновик');
      await page.locator('.operator-composer').screenshot({path:path.join(process.env.COMPOSER_SCREENSHOT_DIR,'composer-send.png')});
    }
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    if(testsEnter){
      await input.fill('');await input.press('Enter');assert.equal(sendCalls().length,0,'an empty Enter never records or sends');
      await input.fill('First line');await input.press('End');await input.press('Shift+Enter');await page.keyboard.insertText('Second line');
      assert.equal(await input.inputValue(),'First line\nSecond line');
      await input.evaluate(node=>node.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',isComposing:true,bubbles:true,cancelable:true})));
      assert.equal(sendCalls().length,0,'IME confirmation does not send');
      await Promise.all([page.waitForRequest(request=>new URL(request.url()).pathname==='/api/platform/crm/chat/send'&&request.method()==='POST'),input.press('Enter')]);
      assert.equal(await input.inputValue(),'','Enter clears the input before the send API responds');
      const pending=page.locator('#chatRows [data-pending-text-send]');
      assert(await pending.isVisible(),'the reply is visible during its first send');
      assert.match(await pending.innerText(),/First line\s+Second line\s+Отправляется/);
      await input.press('Enter');
      assert.equal(sendCalls().length,1,'a second Enter while sending cannot submit twice');
      assert.equal(JSON.parse(sendCalls()[0].body).text,'First line\nSecond line');
      finishSend();
      await page.locator('#chatRows [data-message-id="sent-row"]').waitFor();
      assert.equal(await pending.count(),0,'the exact saved reply replaces the preview');
    }
    if(width===1280&&language==='ru'){
      await page.waitForFunction(()=>document.querySelector('#operatorMediaAdd')?.disabled===false);
      assert.equal(await input.evaluate(el=>{
        const clipboardData=new DataTransfer();
        const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2ioAAAAASUVORK5CYII=';
        clipboardData.items.add(new File([Uint8Array.from(atob(png),x=>x.charCodeAt(0))],'screen.png',{type:'image/png'}));
        return !el.dispatchEvent(new ClipboardEvent('paste',{clipboardData,bubbles:true,cancelable:true}));
      }),true);
      await page.waitForFunction(()=>document.querySelector('.operator-customer-media strong')?.textContent==='screen.png');
      assert.equal(attachmentPosts,0);
      await Promise.all([page.waitForRequest(request=>new URL(request.url()).pathname.endsWith('/chat/send-media')),page.locator('#operatorMediaPreviewSend').click()]);
      await page.waitForFunction(()=>document.querySelector('.operator-customer-media').hidden);
      assert.equal(attachmentPosts,1);
    }
    assert.deepEqual(errors,[]);assert.equal(sendCalls().length,Number(testsEnter));
    console.log('PASS compact composer '+width+' '+language);
   }finally{finishSend();await page.close();}
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
