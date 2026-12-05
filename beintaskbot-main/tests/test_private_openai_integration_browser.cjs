const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const [role,flag,width] of [['owner',undefined,1366],['admin',false,390],['owner','true',390],['owner',true,1366]]){
   const page=await browser.newPage({viewport:{width,height:900}});
   page.setDefaultTimeout(8000);
   page.on('pageerror',error=>console.error('BROWSER',error.message));
   const tenant='00000000-0000-0000-0000-000000000101';
   let me={success:true,member:{tenant_id:tenant,telegram_id:11,role,active:true},capabilities:{modules:{ai_agents:true}},integrations:[
     {provider:'chat_ai',status:'configured'},{provider:'news_ai',status:'configured'},{provider:'linear',status:'connected'}
   ],...(flag!==undefined?{platform_provider_admin:flag}:{})};
   const calls=[];
   const period={period_start:'2026-12-01T00:00:00Z',period_end:'2027-01-01T00:00:00Z'};
   const report=flag===undefined?{...period,functions:[
     {function:'automatic_replies',actual_microusd:1234567,models:[{model:'gpt-6-luna',actual_microusd:1234567}]},
     {function:'copilot',actual_microusd:400,models:[{model:'gpt-6.2-sol',actual_microusd:400}]},
     {function:'forged',actual_microusd:1,models:[{model:'forged',actual_microusd:1}]},
     {function:'transcription',actual_microusd:949,models:[{model:'wrong-total',actual_microusd:1}]},
   ],models:[
     {model:'gpt-6-luna',actual_microusd:1234567},{model:'gpt-6.2-sol',actual_microusd:400},
     {model:'skip-bad-cost',actual_microusd:-1},{model:'skip-string-money',actual_microusd:'2500000'},
     {model:'<script>hidden</script>',actual_microusd:1},{model:'gpt-6-luna',actual_microusd:2000000}
   ]}:flag===false?{...period,models:[]}:flag==='true'?{...period,period_end:'bad date',models:[]}:undefined;

   await page.route('https://fixture.test/**',route=>{
    const {pathname,searchParams}=new URL(route.request().url());
    if(pathname==='/integrations-fixture')return route.fulfill({contentType:'text/html',body:'<section id="view-integrations" class="active"><div id="chakra-integrations-root"></div></section><div id="view-settings"></div>'});
    if(pathname==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html'),contentType:'text/html'});
    if(pathname.startsWith('/assets/')){
     const file=path.join(docs,path.basename(pathname));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    calls.push({pathname,method:route.request().method()});
    if(pathname==='/api/platform/me')return route.fulfill({json:me});
    if(pathname==='/api/platform/chat/ai/settings'||pathname==='/api/platform/news/ai')
     return route.fulfill({json:{success:true,configured:true,enabled:true,updated_at:'fixture'}});
    if(pathname==='/api/platform/ai/entitlements'){
     assert.equal(searchParams.get('expected_tenant_id'),tenant);
     assert.equal(searchParams.get('expected_user_id'),'11');
     return route.fulfill({json:{success:true,company_spend_limit:{cap_microusd:2000000,remaining_microusd:1000000},service_available:true,models:[],spend_by_model:report}});
    }
    let result={};
    if(pathname.endsWith('/agents'))result=[{id:'agent-1',name:'Synthetic agent',model:'test-model',mode:'manual',scopes:[]}];
    if(pathname.endsWith('/agents/options'))result={pipelines:[],stages:[],models:['test-model'],channels:[]};
    if(pathname.endsWith('/agents/settings'))result={enabled:true};
    if(pathname.endsWith('/dialog-consultations/destinations'))result={destinations:[]};
    if(pathname.endsWith('/integrations/beinsystems')||pathname.endsWith('/integrations/beinsystems-operator'))return route.fulfill({json:{success:true,integration:{status:'not_connected'}}});
    return route.fulfill({json:{success:true,result}});
   });
   await page.goto('https://fixture.test/integrations-fixture');
   await page.evaluate(me=>{
    window.tenantProfileSnapshot=me;
    window.tenantI18n={language:'en',t:key=>key};
   },me);
   for(const file of ['tenant-view-demand.js','tenant-shared-integration-settings.js','tenant-chat-ai-settings.js','tenant-news-ai-settings.js'])
     await page.addScriptTag({path:path.join(docs,file)});
   await page.addScriptTag({path:path.join(docs,'tenant-chakra-ui.js'),type:'module'});
   const root=page.locator('#chakra-integrations-root'),card=root.getByText('OpenAI',{exact:true});
   try{await root.getByText('Linear',{exact:true}).waitFor();}catch(error){console.error('INTEGRATIONS',await root.textContent());throw error;}
   if(flag===true){
    await card.waitFor();
    await card.locator('xpath=ancestor::div[contains(@class,"chakra-card__root")]').locator('button').first().click();
    const tab=page.getByRole('tab',{name:/Settings|Ayarlar|Настройки/});
    await tab.click();
    await page.locator('#tcAiKey').waitFor();
    await page.locator('#tnAiKey').waitFor();
    assert(calls.some(call=>call.pathname==='/api/platform/chat/ai/settings'));
    assert(calls.some(call=>call.pathname==='/api/platform/news/ai'));
    await page.locator('#tcAiKey').fill('synthetic-unsaved-input');
    me={...me,platform_provider_admin:false};
    await page.evaluate(me=>{window.tenantProfileSnapshot=me;document.dispatchEvent(new CustomEvent('tenant-profile',{detail:me}));},me);
    await page.locator('#tcAiKey').waitFor({state:'detached'});
    await card.waitFor({state:'detached'});
   }
   assert.equal(await card.count(),0);
   const checks=()=>calls.filter(call=>call.pathname.startsWith('/api/platform/chat/ai/')||call.pathname==='/api/platform/news/ai').length;
   const previous=checks();
   if(flag!==true)assert.equal(previous,0);
   await page.evaluate(()=>{
    document.dispatchEvent(new CustomEvent('tenant-integration-panel',{detail:{provider:'openai',hostId:'chakra-integrations-root',open:true}}));
   });
   assert.equal(await page.locator('#tcAiKey,#tnAiKey').count(),0);
   assert.equal(checks(),previous,'forged panel event cannot fetch credentials after denial');
   await page.goto('https://fixture.test/app?view=ai_agents&lang=en');
   await page.locator('#aiCompanyBudgetReadout').waitFor();
   assert.match(await page.locator('#aiCompanyBudgetReadout').textContent(),/2[.,]00/);
   const usage=page.locator('#aiCompanyModelSpend');
   if(flag===undefined){
    await usage.waitFor();
    const rows=usage.locator('#aiCompanyModelSpendRows li');
    assert.equal(await rows.count(),2,'only unique, valid spend rows are displayed');
    assert.match(await rows.nth(0).textContent(),/gpt-6-luna.*1[.,]234567/);
    assert.match(await rows.nth(1).textContent(),/gpt-6[.]2-sol.*0[.,]0004/);
    assert.match(await usage.locator('#aiCompanyModelSpendPeriod').textContent(),/2026.*2027/);
    assert.equal(await usage.locator('input,button,select').count(),0,'model spend never offers per-model controls');
    assert(!await usage.locator('#aiCompanyModelSpendEmpty').isVisible());
    const byFunction=usage.locator('#aiCompanyFunctionSpend');
    assert.equal(await byFunction.locator('li').count(),2);
    assert.match(await byFunction.textContent(),/Auto-replies.*gpt-6-luna.*Operator Copilot.*gpt-6[.]2-sol/);
    assert.doesNotMatch(await byFunction.textContent(),/forged|wrong-total/);
    assert.match(await byFunction.textContent(),/Not an OpenAI invoice/);
   }else if(flag===false){
    await usage.locator('#aiCompanyModelSpendEmpty').waitFor();
    assert.equal(await usage.locator('li').count(),0);
   }else{
    assert(!await usage.isVisible(),'absent or invalid report does not invent model spend');
   }

   await page.locator('[data-edit-agent="agent-1"]').click();
   await page.locator('#aiAgentEditorPage').waitFor();
   await page.locator('#aiAgentModel').waitFor({state:'attached'});
   assert.equal(await page.locator('#aiAgentModel').inputValue(),'test-model');
   assert.equal(checks(),previous,'budget and model editor use the safe APIs only');
   assert.equal(calls.filter(call=>call.method!=='GET'&&(call.pathname.startsWith('/api/platform/chat/ai/')||call.pathname==='/api/platform/news/ai')).length,0);
   console.log('PASS private OpenAI integration',role,JSON.stringify(flag),width);
   await page.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
