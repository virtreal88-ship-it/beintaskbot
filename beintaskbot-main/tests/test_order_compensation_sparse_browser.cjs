/** Actual work rules controls and header save, isolated HTTP replies only. */
const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const origin='https://orders.fixture.invalid';
const html=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const member={role:'owner',active:true,tenant_id:'tenant-fixture',telegram_id:11};
const workflow={pipelines:[{pipeline_id:'native-opaque-x',name:'Fixture pipeline',active:true,settings:{provider:'beintaskbot'}}],
  stages:[{pipeline_id:'native-opaque-x',stage_id:'opaque-stage',name:'Initial',settings:{}}],policies:[
    {policy_key:'hot_orders',value:{compensation_enabled:false,locations:[{id:'fixture-location',name:'Fixture location',delivery_reward_amount:'12.34'}]}},
  ]};
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:900}});const calls=[];let reject=true;
   await page.route('**/*',route=>{
     const url=new URL(route.request().url());
     if(url.origin!==origin)return route.abort();
     const json=value=>route.fulfill({json:{success:true,...value}});
     if(url.pathname==='/app')return route.fulfill({contentType:'text/html',body:html});
     if(url.pathname==='/api/platform/me')return json({member,capabilities:{modules:{settings:true}}});
     if(url.pathname==='/api/platform/workflow/catalog')return json({pipelines:[]});
     if(url.pathname==='/api/platform/workflow'){
       if(route.request().method()==='GET')return json(workflow);
       const body=route.request().postDataJSON();calls.push(body);
       if(reject)return route.fulfill({status:409,json:{success:false,error:'Fixture receipt refused'}});
       if(!body.order_compensation)return route.fulfill({status:400,json:{success:false,error:'Opaque pipeline invalid'}});
       return json({order_compensation:{tenant_id:member.tenant_id,actor_id:'11',compensation_enabled:body.order_compensation.enabled}});
     }
     return route.fulfill({status:404,body:''});
   });
   await page.goto(origin+'/app?view=profile&profileSection=workflow');
   await page.evaluate(fixture=>{
     window.tenantProfileSnapshot={member:fixture,capabilities:{modules:{settings:true}}};window.tenantCanAccessCompanySettings=()=>true;
     window.tenantI18n={language:'ru'};document.querySelectorAll('.view').forEach(view=>view.classList.toggle('active',view.id==='view-profile'));
   },member);
   for(const file of ['tenant-request-coordinator.js','tenant-view-demand.js','tenant-hot-order-settings.js','tenant-workflow.js','tenant-workspace.js'])
     await page.addScriptTag({content:fs.readFileSync('docs/'+file,'utf8')});
   await page.locator('#nativeCrmNav').evaluate(node=>node.open=false);
   await page.locator('[data-settings-tab=workflow]').click();
   await page.locator('#wfLoad').click();
   await page.locator('[data-wf-tab=rules]').click();
   const ctl=page.locator('[data-hot-compensation-enabled]'),save=page.locator('#profileSectionSave'),loc=page.locator('[data-hot-location-name]');
   await ctl.waitFor();assert.equal(await ctl.isChecked(),false);assert.equal(await save.isEnabled(),false);
   const warning=()=>page.evaluate(()=>{const e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented;});
   await ctl.check();assert.equal(await save.isEnabled(),true);assert.equal(await warning(),true);
   await ctl.uncheck();assert.equal(await save.isEnabled(),false);assert.equal(await warning(),false);
   await ctl.check();await loc.fill('Private unsaved sibling');await save.click();
   await page.waitForFunction(()=>document.getElementById('wfResult').textContent.includes('Остальные правки не отправлены'));
   assert.deepEqual(calls,[]);assert.equal(await loc.inputValue(),'Private unsaved sibling');assert.equal(await warning(),true);
   await loc.fill('Fixture location');await save.click();
   await page.waitForFunction(()=>document.getElementById('wfResult').textContent.includes('Fixture receipt refused'));
   assert.equal(await ctl.isChecked(),true);assert.equal(await warning(),true);
   reject=false;await save.click();await page.waitForFunction(()=>document.getElementById('wfResult').textContent==='Ayarlar saxlanıldı.');
   const sparse={expected_tenant_id:member.tenant_id,expected_user_id:'11',order_compensation:{expected:false,enabled:true}};
   assert.deepEqual(calls,[sparse,sparse]);assert.equal(await loc.inputValue(),'Fixture location');
   assert.equal(await page.locator('[data-delivery-reward]').inputValue(),'12.34');
   assert.equal(await save.isEnabled(),false);assert.equal(await warning(),false);
   await page.close();
   console.log('PASS compensation-only common save '+width);
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
