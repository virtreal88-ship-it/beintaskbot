const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const fixture=()=>{
 const f=window.taskFlowFixture,base=window.fetch;
 const outcome=window.salesOutcomeFixture={sales:true,complete:true,allowed:['demo','no_answer','contacted','callback','interested','declined'],saved:null,writes:[],hold:false,fail:null};
 const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
 const decorate=(row,linked=false)=>({
  ...row,
  ...(outcome.sales?{
    sales_handoff:{product:'CRM',phone_state:'missing'},sales_outcome:outcome.saved,
    // Even a faulty linked read must not expose the ordinary completion picker.
    ...(outcome.complete&&!linked?{sales_outcome_options:outcome.allowed}:{}),
  }:{}),
  ...(outcome.relatedDeal?{related_deal_id:f.deal,ordinary_deal_read:false}:{}),
  capabilities:{view:true,update:outcome.update===true,complete:outcome.complete,reopen:true}
 });
 window.fetch=async(input,options={})=>{
  const url=new URL(input,location.href),method=options.method||'GET',task=f.native[0];
  if(url.pathname.endsWith('/native/tasks/'+f.task)&&url.searchParams.get('sales_deals')==='1'){
   outcome.dealReads=(outcome.dealReads||0)+1;
   return json({success:true,choices:outcome.choices||[],can_create:outcome.canCreate===true,task_version:task.updated_at});
  }
  if(url.pathname.endsWith('/native/tasks/'+f.task)&&method==='POST'){
   const body=JSON.parse(options.body);outcome.writes.push(body);
   if(outcome.hold)await new Promise(resolve=>outcome.release=resolve);
   if(body.expected_updated_at!==task.updated_at||outcome.fail===409)return json({success:false,error:'task_conflict'},409);
   if(outcome.fail===403)return json({success:false,error:'forbidden'},403);
   if(body.action==='link_sales_deal'){
    if(!(outcome.choices||[]).some(row=>row.id===body.deal_id))return json({success:false,error:'deal_unavailable'},404);
    outcome.relatedDeal=true;task.updated_at=new Date(new Date(task.updated_at).getTime()+1000).toISOString();
    return json({success:true,deal_id:body.deal_id,task_version:task.updated_at});
   }
   if(body.action==='complete'){
    if(Object.hasOwn(body,'sales_outcome')&&(!outcome.sales||!outcome.allowed.includes(body.sales_outcome)))return json({success:false,error:'invalid_sales_outcome'},400);
    if(!outcome.dropResult&&body.sales_outcome)outcome.saved=body.sales_outcome;
    task.status='completed';task.resolution=body.resolution??task.resolution;
   }else if(body.action==='reopen')task.status='open';
   task.updated_at=new Date(new Date(task.updated_at).getTime()+1000).toISOString();
   return json({success:true,task:decorate(task)});
  }
  const response=await base(input,options);
  if(!response.ok)return response;
  if(url.pathname==='/api/platform/crm/tasks'&&url.searchParams.get('source')==='native'&&url.searchParams.get('task_id')===f.task){
   const data=await response.json();data.task=decorate(data.task);return json(data);
  }
  if(url.pathname.endsWith('/native/tasks/'+f.task)&&url.searchParams.has('linked_from')){
   return json({success:true,task:{...decorate(task,true),sales_outcome_options:outcome.allowed}});
  }
  return response;
 };
};
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:900}});
   page.setDefaultTimeout(8000);
   await page.addInitScript({content:'('+installFixture.toString()+')({});('+fixture.toString()+')();'});
   await page.route('https://fixture.test/app**',r=>r.fulfill({contentType:'text/html',body:appHtml()}));
   await page.goto('https://fixture.test/app?view=tasks&lang=ru');
   await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('native').view);
   const choose=page.locator('#nativeTaskSalesOutcome'),note=page.locator('#nativeTaskResolution'),display=page.locator('[data-task-sales-outcome-saved]');
   const action=page.locator('[data-task-card-state]'),submit=page.locator('[data-native-complete-confirm]'),cancel=page.locator('[data-task-cancel-complete]'),popup=page.locator('#nativeTaskCompletionDialog'),close=page.locator('#taskFlowCard :is([data-crm-header-close],[data-task-card-close]):visible');
   const open=()=>page.evaluate(()=>window.tenantTaskFlow.open('native',window.taskFlowFixture.task,{push:false}));
   const linked=()=>page.evaluate(()=>window.tenantTaskFlow.openLinkedTask(window.taskFlowFixture.task,{type:'deal',id:window.taskFlowFixture.deal}));
   const state=params=>page.evaluate(params=>Object.assign(window.salesOutcomeFixture,params),params);
   const writes=()=>page.evaluate(()=>window.salesOutcomeFixture.writes);
   assert(await open());assert.equal(await note.count(),0);await action.click();await choose.waitFor();
   const box=await popup.boundingBox(),screen=page.viewportSize();assert(box.width<=420&&Math.abs(box.x+box.width/2-screen.width/2)<2&&Math.abs(box.y+box.height/2-screen.height/2)<2,'completion is a small centered dialog');
   assert.equal(await page.locator('#taskFlowCard #nativeTaskResolution').count(),0);
   await page.keyboard.press('Escape');await popup.waitFor({state:'detached'});assert.equal((await writes()).length,0);await action.click();await choose.waitFor();
   assert.deepEqual(await choose.locator('option').evaluateAll(items=>items.map(row=>row.value)),['','demo','no_answer','contacted','callback','interested','declined']);
   assert.equal(await choose.inputValue(),'');
   await choose.selectOption('demo');await note.fill('Synthetic callback note');
   await state({hold:true});await submit.evaluate(button=>{button.click();button.click();});
   await page.waitForFunction(()=>window.salesOutcomeFixture.writes.length===1&&window.salesOutcomeFixture.release);
   assert(await choose.isDisabled());assert.equal((await writes()).length,1);
   const [completed]=await writes();assert.equal(completed.sales_outcome,'demo');
   assert.equal(completed.action,'complete');assert.equal(completed.resolution,'Synthetic callback note');
   assert.equal(completed.expected_updated_at,'2026-11-03T00:00:00+00:00');
   await page.evaluate(()=>{window.salesOutcomeFixture.hold=false;window.salesOutcomeFixture.release()});
   await display.waitFor();assert.match(await display.textContent(),/демонстрации/);
   assert.equal(await choose.count(),0);
   const measured=await display.boundingBox();assert(measured.x>=0&&measured.x+measured.width<=width+1);
   await close.click();
   assert(await linked());await display.waitFor();assert.equal(await action.count(),0);assert.equal(await choose.count(),0);await close.click();
   assert(await open());await action.click();await note.waitFor({state:'detached'});await action.click();await choose.waitFor();
   assert.equal(await choose.inputValue(),'','reopen does not preselect an old outcome');
   const reopened=(await writes()).at(-1);assert.equal(reopened.action,'reopen');assert.equal(reopened.sales_outcome,undefined);
   await choose.selectOption('contacted');await state({fail:409});await submit.click();
   await page.locator('#taskFlowCardNotice.show').waitFor();
   assert.equal(await choose.inputValue(),'contacted');assert.match(await display.textContent(),/демонстрации/);
   await cancel.click();await close.click();
   await state({fail:null,complete:false,saved:'deal_linked',relatedDeal:false});
   assert(await open());await display.waitFor();assert.match(await display.textContent(),/Сделка привязана/);
   assert.equal(await choose.count(),0);assert.equal(await page.locator('[data-task-open-deal]').count(),0,'showing outcome does not confer deal access');await close.click();
   await state({complete:true,saved:null,allowed:['contacted','invalid','contacted','deal_linked'],relatedDeal:true});
   assert(await open());assert.equal(await note.count(),0);await action.click();await choose.waitFor();
   assert.deepEqual(await choose.locator('option').evaluateAll(items=>items.map(row=>row.value)),['','contacted','deal_linked']);
   assert.equal(await page.locator('[data-task-open-deal]').count(),1,'existing linked viewer remains available');
   await submit.click();await choose.waitFor({state:'detached'});
   const optional=(await writes()).at(-1);assert.equal(optional.action,'complete');assert.equal(optional.sales_outcome,undefined);await close.click();
   await state({sales:false});
   await page.evaluate(()=>{window.taskFlowFixture.native[0].status='open';});
   assert(await open());assert.equal(await note.count(),0);await action.click();await note.waitFor();assert.equal(await choose.count(),0);assert.equal(await display.count(),0);
   await note.fill('Ordinary task note');await submit.click();
   await note.waitFor({state:'detached'});
   const ordinary=(await writes()).at(-1);assert.equal(ordinary.sales_outcome,undefined);assert.equal(ordinary.resolution,'Ordinary task note');await close.click();
   await state({sales:true,saved:null,dropResult:true,allowed:['demo']});
   await page.evaluate(()=>{window.taskFlowFixture.native[0].status='open';});
   assert(await open());await action.click();await choose.selectOption('demo');await submit.click();
   await page.locator('#taskFlowCardNotice.show').waitFor();assert.equal(await display.count(),0,'no success UI if the API does not confirm stored outcome');
   await cancel.click();await close.click();
   const fixtureDeal=await page.evaluate(()=>window.taskFlowFixture.deal);
   await state({dropResult:false,update:true,relatedDeal:false,choices:[
     {id:fixtureDeal,title:'Existing deal'},
     {id:'4963c546-9842-4a98-bfb4-aec428bd18cd',title:'Another deal'}]});
   await page.evaluate(()=>{window.taskFlowFixture.native[0].status='open';});
   assert(await open());
   const chooseDeal=page.locator('[data-task-sales-deals-open]'),salesDeal=page.locator('[data-task-sales-deals]');
   await action.click();await note.fill('Keep this while loading deals');await cancel.click();
   await chooseDeal.click();
   await salesDeal.locator('select').waitFor();
   assert.equal(await salesDeal.locator('select').locator('option').count(),3);
   assert(await salesDeal.locator('button').isDisabled());
   await action.click();assert.equal(await note.inputValue(),'Keep this while loading deals');await cancel.click();
   await salesDeal.locator('select').selectOption(fixtureDeal);
   await salesDeal.locator('button').click();
   await page.locator('[data-task-open-deal]').waitFor();
   assert.equal((await writes()).filter(row=>row.action==='link_sales_deal').length,1);
   assert.equal((await writes()).at(-1).deal_id,fixtureDeal);
   assert.equal(await chooseDeal.count(),0,'no duplicate link action once confirmed');

   console.log('PASS structured sales outcome and existing deal picker',width);
   await page.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
