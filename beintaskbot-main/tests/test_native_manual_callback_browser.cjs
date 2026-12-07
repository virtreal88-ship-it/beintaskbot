const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const channel='00000000-0000-0000-0000-000000000501';
const getOrigin=provider=>({kind:'dialog',provider,channel_id:channel,conversation_id:'source-thread',...(provider==='instagram'?{source_revision:'a'.repeat(64)}:['connect','operator_widget','kommo'].includes(provider)?{lead_id:401}:{})});
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:900}});
   const issues=[];page.on('pageerror',error=>issues.push(error.message));
   await page.addInitScript({content:'('+installFixture.toString()+')({standalone:true});'});
   await page.route('https://fixture.test/app**',r=>r.fulfill({contentType:'text/html',body:appHtml()}));
   await page.goto('https://fixture.test/app?view=tasks&lang=ru');
   await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('native').create);
   const modal=page.locator('#nativeTaskModal'),open=options=>page.evaluate(options=>window.tenantTaskBridge.openCreate(options),options);
   const field=modal.locator('#nativeTaskSalesCallbackField'),toggle=modal.locator('#nativeTaskSalesCallback');
   const product=modal.locator('#nativeTaskSalesProduct'),business=modal.locator('#nativeTaskSalesBusiness'),request=modal.locator('#nativeTaskSalesRequest');
   const close=modal.locator(':is([data-crm-header-close], button.close[data-crm-close]):visible');
   const writes=()=>page.evaluate(()=>window.taskFlowFixture.calls.filter(call=>call.method==='POST'&&call.path==='/api/platform/crm/native/tasks').map(call=>call.body));
   async function waitForOptions(){await modal.waitFor();await page.waitForFunction(()=>!document.getElementById('nativeTaskResponsible').disabled);}
   async function prepare(text){await waitForOptions();await modal.locator('#nativeTaskResponsible').selectOption('22');await modal.locator('#nativeTaskText').fill(text);await modal.locator('#nativeTaskDue').fill('2031-01-01T10:30');}
   async function clear(){
    if(await modal.isVisible())await close.click();
    const discard=page.locator('#tenantUnsavedDialog [data-unsaved-action=discard]');
    if(await discard.isVisible())await discard.click();
    const card=page.locator('#taskFlowCard.show :is([data-crm-header-close],[data-task-card-close]):visible');
    if(await card.count())await card.click();
   }
   for(const origin of [null,{kind:'case',id:'support-case'},getOrigin('kommo'),{...getOrigin('connect'),conversation_id:''},{...getOrigin('instagram'),source_revision:''}]){
    assert(await open({origin}));await waitForOptions();assert(!await field.isVisible());await clear();
   }
   for(const provider of ['connect','operator_widget','instagram','tiktok']){
    const origin=getOrigin(provider);
    assert(await open({origin}));await waitForOptions();assert(await field.isVisible());
    assert(!await toggle.isChecked());assert(!await product.isVisible());await clear();
   }
   const deal=await page.evaluate(()=>window.taskFlowFixture.deal);
   assert(await open({origin:getOrigin('connect'),deal:{id:deal,title:'Deal fixture'}}));
   await waitForOptions();assert(!await field.isVisible());await clear();
   const connect=getOrigin('connect');
   assert(await open({origin:connect}));await prepare('Ordinary dialog task');
   await modal.locator(':is([data-crm-header-save],#nativeTaskSave):visible').click();await modal.waitFor({state:'hidden'});
   let posted=await writes();assert.equal(posted.length,1);assert.equal(posted[0].sales_callback,undefined);
   await clear();
   const source=getOrigin('instagram');
   assert(await open({origin:source}));await prepare('Customer requests a demo');
   await toggle.check();
   assert.equal(await request.inputValue(),'callback');
   await product.fill('  Retail CRM  ');await business.fill('Retail');
   await request.selectOption('demo');
   await page.evaluate(()=>window.taskFlowFixture.dropNextWrite=true);
   await modal.locator(':is([data-crm-header-save],#nativeTaskSave):visible').click();
   await modal.locator('#nativeTaskCheckSave:not([hidden])').waitFor();
   posted=await writes();assert.equal(posted.length,2);
   assert.deepEqual(posted[1].sales_callback,{product:'Retail CRM',business_type:'Retail',contact_request:'demo'});
   assert.deepEqual(posted[1].origin,source);
   assert.equal(posted[1].deal_id,null);
   assert(!Object.keys(posted[1].sales_callback).some(key=>key.includes('phone')));
   await clear();
   assert(await open({origin:source}));await modal.waitFor();await modal.locator('#nativeTaskCheckSave:not([hidden])').waitFor();
   assert(await toggle.isChecked());assert(await toggle.isDisabled());
   assert.equal(await request.inputValue(),'demo');assert.equal(await product.inputValue(),'Retail CRM');
   assert.equal((await writes()).length,2,'reopen after unknown response cannot replay automatically');
   await modal.locator('#nativeTaskCheckSave').click();
   await modal.locator('#nativeTaskReplayOriginal:not([hidden])').waitFor();
   await modal.locator('#nativeTaskReplayOriginal').click();
   await modal.waitFor({state:'hidden'});
   posted=await writes();assert.equal(posted.length,3);
   assert.deepEqual(posted[2],posted[1],'replay preserves the entire scoped callback command and ID');
   assert.deepEqual(issues,[]);
   console.log('PASS manual sales task dialog',width);
   await page.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
