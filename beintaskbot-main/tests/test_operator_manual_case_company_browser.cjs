const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {installOperatorCaseFixture}=require('./operator_case_ui_fixture.cjs'),{installActiveCaseFixture}=require('./operator_active_case_fixture.cjs');
const docs=path.resolve(__dirname,'../docs');
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const installCompanyGate=()=>{
 const original=window.fetch;
 const state=window.appealCompany={writes:[],attempts:[],confirmed:null};
 const selected={id:'3dc35b94-b98f-47ec-9a88-47807d69a481',name:'Company Alpha',revision:'1'.repeat(64)};
 const other={id:'77728e7c-33c8-4034-b8d5-c27385932cbe',name:'Company Beta',revision:'2'.repeat(64)};
 const response=(status,body)=>({ok:status<400,status,json:async()=>body});
 window.tenantProfileSnapshot.capabilities.dialog_company_binding=true;
 window.tenantProfileSnapshot.capabilities.dialog_company_set=true;
 window.fetch=async(url,options={})=>{
  const route=new URL(url,location.href),post=options.method==='POST';
  if(route.pathname==='/api/platform/operator/dialog-company'){
   const proof=post?JSON.parse(options.body):Object.fromEntries(route.searchParams);
   if(post&&proof.action==='select_company'){
    state.writes.push(proof);
    if(proof.channel_id!==caseUI.route.channel_id||proof.conversation_id!==caseUI.route.conversation_id||
       String(proof.lead_id)!==String(caseUI.route.lead_id)||proof.company_id!==selected.id)return response(409,{success:false});
    state.confirmed=selected.id;
   }
   return response(200,{success:true,company_set:{companies:[selected,other],active_company_id:state.confirmed,can_manage:true,can_search_operator:true}});
  }
  if(route.pathname==='/api/platform/ai/support-tickets'&&post){
   state.attempts.push(JSON.parse(options.body));
   if(!state.confirmed)return response(409,{success:false,error:'Missing company from server',error_code:'support_dialog_company_required',scope_verified:true});
   if(state.uncertain===1){state.uncertain=2;return response(200,{success:true,result:{readable:true}});}
   if(state.uncertain===2){state.uncertain=3;return response(409,{success:false,error:'Synthetic conflict on check',scope_verified:true});}

  }
  return original(url,options);
 };
};
(async()=>{
 const server=http.createServer((req,res)=>{res.setHeader('content-type','text/html');res.end(html);});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;
 try{
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
  const origin='http://127.0.0.1:'+server.address().port;
  for(const width of [390,1440]){
   const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();
   try{
    await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
    await page.goto(origin+'/app?view=dialogs');await page.evaluate(installOperatorCaseFixture,{});
    await page.evaluate(installActiveCaseFixture);await page.evaluate(installCompanyGate);
    for(const file of ['tenant-operator-i18n.js','tenant-dialog-company.js','tenant-operator-dialogs.js'])await page.addScriptTag({path:path.join(docs,file)});
    await page.evaluate(async()=>{tenantI18n.setLanguage('en');await tenantOperator.openDialog(caseUI.route);});
    const launch=page.locator('[data-operator-create-ticket]'),modal=page.locator('#operatorCreateCaseModal');
    const fill=async()=>{
      await modal.locator('[name=title]').fill('Printer problem');
      await modal.locator('[name=description]').fill('Synthetic original description');
      await modal.locator('[name=employee_request]').fill('Check printer with the customer');
      await modal.locator('select').selectOption('urgent');
    };
    await launch.click();await fill();
    await modal.locator('[type=submit]').click();
    await modal.getByText('Choose a company in this dialogue first. Your changes are kept.').waitFor();
    assert.equal(await page.evaluate(()=>appealCompany.attempts.length),1);
    await modal.getByRole('button',{name:'Choose company',exact:true}).click();
    await modal.waitFor({state:'hidden'});
    const company=page.locator('#operatorCompanyPanel');
    await company.getByRole('button',{name:'Return to case',exact:true}).waitFor();
    await company.getByText('Company Alpha',{exact:true}).click();
    await page.waitForFunction(()=>appealCompany.writes.length===1&&Boolean(appealCompany.confirmed));
    await company.getByRole('button',{name:'Return to case',exact:true}).click();
    await modal.waitFor();
    assert.equal(await modal.locator('[name=title]').inputValue(),'Printer problem');
    assert.equal(await modal.locator('[name=description]').inputValue(),'Synthetic original description');
    assert.equal(await modal.locator('[name=employee_request]').inputValue(),'Check printer with the customer');
    assert.equal(await modal.locator('select').inputValue(),'urgent');
    assert.equal(await page.evaluate(()=>appealCompany.attempts.length),1,'no implicit save when choosing or returning');
    await modal.locator('[type=submit]').click();
    await modal.waitFor({state:'detached'});
    const saved=await page.evaluate(()=>appealCompany.attempts);
    assert.equal(saved.length,2);
    assert.notEqual(saved[0].request_id,saved[1].request_id,'explicit server refusal starts a fresh attempt');
    assert.deepEqual({...saved[1],request_id:saved[0].request_id},saved[0]);
    assert.equal(await page.evaluate(()=>caseUI.calls.some(c=>c.path.endsWith('/chat/send'))),false);
    await launch.click();await fill();
    await page.evaluate(()=>{appealCompany.uncertain=1;});
    await modal.locator('[type=submit]').click();
    await modal.getByRole('status').filter({hasText:/unconfirmed/}).waitFor();
    await page.keyboard.press('Escape');await modal.waitFor({state:'detached'});
    assert.equal(await page.evaluate(()=>appealCompany.attempts.length),3);
    await launch.click();
    await modal.getByRole('status').filter({hasText:/unconfirmed/}).waitFor();
    assert.equal(await modal.locator('[name=title]').inputValue(),'Printer problem');
    await modal.locator('[type=submit]').click();
    await modal.getByRole('status').filter({hasText:/Synthetic conflict/}).waitFor();
    assert.equal(await modal.locator('[name=title]').isDisabled(),true);
    await modal.locator('[type=submit]').click();
    await modal.waitFor({state:'detached'});
    const attempts=await page.evaluate(()=>appealCompany.attempts.slice(-3));
    assert.equal(attempts.length,3);
    assert.deepEqual(attempts[0],attempts[1]);assert.deepEqual(attempts[1],attempts[2]);
    await launch.click();await fill();
    await page.evaluate(()=>document.dispatchEvent(new Event('tenant-auth-pending')));
    await modal.waitFor({state:'detached'});
   }finally{await context.close();}
  }
  {
   const context=await browser.newContext({viewport:{width:390,height:920}}),page=await context.newPage();
   try{
    await page.route('**/*',r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
    await page.goto(origin+'/app?view=dialogs');await page.evaluate(installOperatorCaseFixture,{});
    for(const file of ['tenant-operator-i18n.js','tenant-operator-dialogs.js','tenant-dialogue-crm-panel.js','tenant-instagram-crm.js'])
      await page.addScriptTag({path:path.join(docs,file)});
    await page.evaluate(()=>{
     tenantI18n.setLanguage('en');
     const host=document.createElement('section');host.id='fixtureExternalDialog';document.body.prepend(host);
     const profile=tenantProfileSnapshot.member,source={provider:'instagram',channel_id:'ig-source',conversation_id:'ig-thread',source_revision:'a'.repeat(64)};
     const original=window.fetch,state=window.fixtureExternal={calls:[],linked:false};
     const answer=(status,value)=>({ok:status===200,status,json:async()=>value});
     window.fetch=async(url,options={})=>{
      if(new URL(url,location.href).pathname!=='/api/platform/dialog-documents')return original(url,options);
      const command=JSON.parse(options.body);state.calls.push(command);
      if(command.expected_route_revision!==source.source_revision||command.route.conversation_id!==source.conversation_id||
         command.route.channel_id!==source.channel_id||command.expected_tenant_id!==profile.tenant_id||
         command.expected_user_id!==profile.telegram_id)return answer(404,{error:'wrong route'});
      const proof={route_revision:source.source_revision};
      if(command.action==='list')return answer(200,{result:{...proof,documents:{companies:[],deals:[],tasks:[],contacts:[],tickets:[]},create_kinds:['ticket'],can_manage:true}});
      if(command.action==='phone')return answer(200,{result:{...proof,phone:{},candidates:[]}});
      if(command.action==='search'&&command.kind==='company')return answer(200,{result:{...proof,items:[{id:'company-verified',label:'Verified company'}]}});
      if(command.action==='link'&&command.kind==='company'&&command.id==='company-verified'){
        state.linked=true;return answer(200,{result:{...proof,linked:true}});
      }
      if(command.action==='create'&&command.kind==='ticket')return state.linked?
        answer(200,{result:{...proof,kind:'ticket',id:'synthetic-ticket'}}):answer(409,{error_code:'support_dialog_company_required'});
      return answer(404,{error:'Unexpected synthetic command'});
     };
     tenantInstagramCrm.mount({host,route:source,member:profile,row:{title:'IG customer'},isCurrent:()=>true});
    });
    const host=page.locator('#fixtureExternalDialog'),modal=page.locator('#operatorCreateCaseModal');
    await host.getByRole('button',{name:'Create case',exact:true}).click();
    await modal.locator('[name=title]').fill('External title');
    await modal.locator('[name=description]').fill('External description');
    await modal.locator('[name=employee_request]').fill('External request');
    await modal.locator('[type=submit]').click();
    await modal.getByRole('button',{name:'Choose company',exact:true}).click();
    assert.equal(await host.getByRole('combobox',{name:'Record type'}).inputValue(),'company');
    await host.getByRole('textbox',{name:'Name, title or phone'}).fill('Verified');
    await host.getByRole('button',{name:'Search',exact:true}).click();
    await host.getByRole('button',{name:/Verified company/}).click();
    await page.waitForFunction(()=>fixtureExternal.linked);
    await host.getByRole('button',{name:'Return to case',exact:true}).click();
    assert.equal(await modal.locator('[name=description]').inputValue(),'External description');
    await modal.locator('[type=submit]').click();
    await modal.waitFor({state:'detached'});
    const calls=await page.evaluate(()=>fixtureExternal.calls);
    assert.equal(calls.filter(x=>x.action==='link').length,1);
    assert.equal(calls.filter(x=>x.action==='create'&&x.kind==='ticket').length,2);
   }finally{await context.close();}
  }
  console.log('PASS actual PWA active company, preserved manual appeal, explicit save and auth purge at 390/1440');
 }finally{await browser?.close();await new Promise(r=>server.close(r));}
})().catch(error=>{console.error(error);process.exitCode=1;});
