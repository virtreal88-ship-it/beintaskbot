/* Exact install review and per-city rate editor, against an isolated synthetic server. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs'),full=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8');
const approvals=full.match(/<section class="view" id="view-approvals">.*?<[/]section>/s)[0].replace('class="view"','class="view active"');
const css=Array.from(full.matchAll(/<style\b[^>]*>[\s\S]*?<[/]style>/gi),m=>m[0]).join('');
const html='<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'+css+
  '<button data-view="approvals">Подтверждения</button>'+approvals+'<section id="fixtureSettings"></section>';
const owner={success:true,member:{tenant_id:'test-company',telegram_id:11,role:'owner'},capabilities:{modules:{hot_orders:true},actions:{hot_orders:{update:true}}}};
const row={id:'11111111-1111-4111-8111-111111111111',client_name:'Synthetic install',service_name:'Synthetic setup',
  description:'Test order',result_text:'Installation complete',status:'submitted',updated_at:'2026-12-16T10:20:00+00:00',
  installation_stage:'installation',installation_amount:'100.00',actions:{approve:true,reject:true}};
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:840}});
  try{
   const posts=[];let requests=0,applied=false,phase="installation";
   await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(req.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
    if(url.pathname==='/api/platform/me')return route.fulfill({json:owner});
    if(url.pathname!=='/api/platform/hot-orders')return route.abort();
    if(req.method()==='POST'){
     posts.push(req.postDataJSON());
     if(posts.length===1)return route.fulfill({status:503,json:{success:false,error:'Temporary failure'}});
     applied=true;return route.fulfill({json:{success:true,order:{...row,status:phase==='project'?'completed':'claimed',installation_stage:'project'}}});
    }
    if(url.searchParams.get('relation')==='installation_assignees'){
     requests++;
     assert.equal(url.searchParams.get('order_id'),row.id);
     assert.equal(url.searchParams.get('expected_tenant_id'),'test-company');
     return route.fulfill({json:{success:true,assignees:[{id:'32',label:'Project employee'}]}});
    }
    return route.fulfill({json:{success:true,orders:applied?[]:[phase==='project'?{...row,installation_stage:'project',updated_at:'2026-12-16T12:20:00+00:00'}:row],total:applied?0:1}});
   });
   await page.goto('https://fixture.test/app');
   await page.evaluate(()=>{window.tenantI18n={language:'ru'};});
   for(const name of ['tenant-hot-order-settings.js','tenant-hot-order-completion.js'])
     await page.addScriptTag({content:fs.readFileSync(path.join(docs,name),'utf8')});
   const setup={services:[{id:'install',name:'Install',reward_amount:'27.00'}]};
   await page.evaluate(setup=>{
     const r=document.getElementById('fixtureSettings');
     r.innerHTML=tenantHotOrderSettings.render(setup);tenantHotOrderSettings.install(r);
   },setup);
   const config=page.locator('#fixtureSettings');
   const optIn=config.getByRole('checkbox',{name:'Начислять доставку и работу мастера по новым заказам'});
   assert.equal(await optIn.isChecked(),false);
   await config.getByRole('checkbox',{name:'Работа мастера'}).check();
   await config.locator('[data-hot-location="baku"] [data-delivery-reward]').fill('3,25');
   const policy=await config.evaluate((r,setup)=>tenantHotOrderSettings.read(r,setup),setup);
   assert.deepEqual(policy.services[0].installation_rates,{});
   assert.equal(policy.locations.find(l=>l.id==='baku').delivery_reward_amount,'3.25');
   assert.ok(!Object.hasOwn(policy,'compensation_enabled'),'Saving rates is not opt-in');
   await optIn.check();
   assert.equal((await config.evaluate((r,previous)=>tenantHotOrderSettings.read(r,previous),setup)).compensation_enabled,true);
   assert.ok(!Object.hasOwn(await config.evaluate((r,previous)=>tenantHotOrderSettings.read(r,previous),
     {...setup,compensation_enabled:true}),'compensation_enabled'),'Unchanged flag is never resent by an older editor');
   await optIn.uncheck();
   assert.equal((await config.evaluate((r,previous)=>tenantHotOrderSettings.read(r,previous),{...setup,compensation_enabled:true})).compensation_enabled,false);

   assert.equal(policy.services[0].reward_amount,'27.00','legacy rate is not overwritten');
   assert.equal(await config.locator('[data-legacy-service-reward]').isVisible(),false);
   await config.evaluate(r=>r.remove());
   await page.locator('#hotApprovalTab').click();
   await page.getByRole('button',{name:'Подтвердить установку',exact:true}).click();
   const form=page.locator('#hotCompletionForm'),amount=form.getByLabel('Сумма мастера, ₼');
   const manager=form.getByLabel('Проектный менеджер'),submit=form.locator('#hotCompletionSubmit');
   assert.equal(await amount.inputValue(),'100.00');
   await manager.locator('option[value="32"]').waitFor({state:'attached'});
   assert.equal(requests,1);assert.equal(posts.length,0);
   await amount.fill('115,50');await manager.selectOption('32');await submit.click();
   await form.getByRole('status').getByText('Temporary failure').waitFor();
   assert.equal(await amount.isDisabled(),true);assert.equal(await manager.isDisabled(),true);
   await submit.click();await page.locator('#hotCompletionModal').waitFor({state:'hidden'});
   assert.deepEqual(posts[0],posts[1]);assert.equal(posts[0].installation_amount,'115.50');
   assert.equal(posts[0].project_manager_id,'32');assert.equal(posts[0].expected_updated_at,row.updated_at);
   assert.equal(posts[0].expected_tenant_id,'test-company');
   assert.equal(Object.hasOwn(posts[0],'price'),false);
   phase='project';applied=false;
   await page.locator('#hotApprovalRefresh').click();
   await page.getByRole('button',{name:'Подтвердить',exact:true}).click();
   assert.equal(await amount.isVisible(),false);
   await submit.click();await page.locator('#hotCompletionModal').waitFor({state:'hidden'});
   assert.equal(posts.length,3);
   assert.equal(posts[2].expected_updated_at,'2026-12-16T12:20:00+00:00');
   assert.ok(!Object.hasOwn(posts[2],'installation_amount')&&!Object.hasOwn(posts[2],'project_manager_id'));
   console.log('PASS: delivery configuration, owner rate override, handoff, exact retry and final approval at '+width+'px');
  }finally{await page.close();}
 }}finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
