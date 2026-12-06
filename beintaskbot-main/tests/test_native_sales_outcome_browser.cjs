const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const fixture=()=>{
 const f=window.taskFlowFixture,base=window.fetch;
 const outcome=window.salesOutcomeFixture={sales:true,complete:true,allowed:['demo','no_answer','contacted','callback','interested','declined'],saved:null,writes:[],hold:false,fail:null};
 const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
 const scenario='10000000-0000-4000-8000-000000000001',sequence='10000000-0000-4000-8000-000000000002',operation='10000000-0000-4000-8000-000000000003';
 const decorate=(row,linked=false)=>({
  ...row,
  ...(outcome.instagramOrigin?{responsible_id:11}:{}),
  ...(outcome.tiktok?{responsible_id:11,ordinary_dialog_read:false,sales_follow_up_tiktok:outcome.tiktok==='proven',
    related_dialog:{provider:'tiktok',channel_id:f.A,conversation_id:'exact-tiktok-thread'}}:{}),
  ...(outcome.follow?{responsible_id:11,ordinary_dialog_read:true,
    related_dialog:{provider:outcome.widget?'operator_widget':'connect',channel_id:f.A,conversation_id:'synthetic-thread',lead_id:41}}:{}),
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
  if(url.pathname==='/api/platform/ai/dialogs/follow-ups'){
   const cmd=JSON.parse(options.body);(outcome.followWrites??=[]).push(cmd);
   if(cmd.action==='start_sales')outcome.sequence={id:sequence,state:'active'};
   return json({success:true,result:{scenarios:[{id:scenario,version:2,name:'Synthetic callback'}],
     sales_sequence:outcome.sequence&&{...outcome.sequence,...(outcome.approve?{approval_id:operation,approval_text:'Synthetic task'}:{})}}});
  }
  if(url.pathname==='/api/platform/ai/tool-operations/'+operation){
   const cmd=JSON.parse(options.body);(outcome.followWrites??=[]).push(cmd);
   return json({success:true,result:{state:'applied',result:{task_id:'10000000-0000-4000-8000-000000000004'}}});
  }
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
   const action=page.locator('[data-task-card-state]'),close=page.locator('#taskFlowCard [data-task-card-close]');
   const open=()=>page.evaluate(()=>window.tenantTaskFlow.open('native',window.taskFlowFixture.task,{push:false}));
   const linked=()=>page.evaluate(()=>window.tenantTaskFlow.openLinkedTask(window.taskFlowFixture.task,{type:'deal',id:window.taskFlowFixture.deal}));
   const state=params=>page.evaluate(params=>Object.assign(window.salesOutcomeFixture,params),params);
   const writes=()=>page.evaluate(()=>window.salesOutcomeFixture.writes);
   assert(await open());await choose.waitFor();
   assert.deepEqual(await choose.locator('option').evaluateAll(items=>items.map(row=>row.value)),['','demo','no_answer','contacted','callback','interested','declined']);
   assert.equal(await choose.inputValue(),'');
   await choose.selectOption('demo');await note.fill('Synthetic callback note');
   await state({hold:true});await action.evaluate(button=>{button.click();button.click();});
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
   await state({saved:'no_answer',follow:true});assert(await open());
   const follow=page.locator('[data-task-sales-follow-up-open]'),slot=page.locator('[data-task-sales-follow-up]');
   await follow.click();await slot.locator('select').selectOption('10000000-0000-4000-8000-000000000001');
   await slot.locator('button').evaluate(b=>{b.click();b.click();});
   await slot.getByText(/Сообщение клиенту не отправлено/).waitFor();
   const followWrites=await page.evaluate(()=>window.salesOutcomeFixture.followWrites);
   assert.deepEqual(followWrites.map(x=>x.action),['list_sales','start_sales']);
   assert.equal(followWrites[1].scenario_version,2);assert.equal(followWrites[1].provider,'connect');
   assert.equal(followWrites[1].task_id,await page.evaluate(()=>window.taskFlowFixture.task));
   await close.click();assert(await open());await follow.click();
   await slot.getByText(/Сообщение клиенту не отправлено/).waitFor();assert.equal(await slot.locator('button').count(),0);
   await state({approve:true});await follow.click();await slot.getByText(/Synthetic task/).waitFor();
   await slot.locator('button').evaluate(b=>{b.click();b.click();});
   await slot.getByText(/Задача повторного контакта создана/).waitFor();
   assert.equal(await page.evaluate(()=>window.salesOutcomeFixture.followWrites.filter(x=>x.decision==='approve').length),1);
   await close.click();
   await state({saved:'callback',follow:false,instagramOrigin:true,sequence:null,approve:false});
   await page.evaluate(()=>{
     window.tenantInstagramCrm={origins:async(_host,kind,id,isCurrent,_open,onUnique)=>{
       if(window.salesOutcomeFixture.instagramOrigin&&kind==='task'&&id===window.taskFlowFixture.task&&isCurrent())
         onUnique({provider:'instagram',channel_id:window.taskFlowFixture.A,
           conversation_id:'exact-ig-thread',source_revision:'b'.repeat(64)});
     }};
   });
   assert(await open());await follow.click();await slot.locator('select').selectOption('10000000-0000-4000-8000-000000000001');
   await slot.locator('button').click();
   await slot.getByText(/Сообщение клиенту не отправлено/).waitFor();
   const igCommand=await page.evaluate(()=>window.salesOutcomeFixture.followWrites.at(-1));
   assert.equal(igCommand.provider,'instagram');assert.equal(igCommand.source_revision,'b'.repeat(64));
   assert.equal(igCommand.lead_id,0);
   await close.click();
   await state({saved:'callback',follow:true,widget:true,instagramOrigin:false,sequence:null,approve:false});
   assert(await open());await follow.click();await slot.locator('select').selectOption('10000000-0000-4000-8000-000000000001');
   await slot.locator('button').click();await slot.getByText(/Сообщение клиенту не отправлено/).waitFor();
   const widgetCommand=await page.evaluate(()=>window.salesOutcomeFixture.followWrites.at(-1));
   assert.equal(widgetCommand.provider,'operator_widget');assert.equal(widgetCommand.lead_id,41);
   assert.equal(widgetCommand.source_revision,undefined,'current widget source proof is server-owned');
   await close.click();
   await state({saved:'callback',follow:false,widget:false,tiktok:'legacy',instagramOrigin:false,sequence:null});
   assert(await open());assert.equal(await follow.count(),0,'legacy TikTok task has no origin proof');
   await close.click();await state({tiktok:'proven'});assert(await open());
   await follow.click();await slot.locator('select').selectOption('10000000-0000-4000-8000-000000000001');
   await slot.locator('button').click();await slot.getByText(/Сообщение клиенту не отправлено/).waitFor();
   const tiktokCommand=await page.evaluate(()=>window.salesOutcomeFixture.followWrites.at(-1));
   assert.equal(tiktokCommand.provider,'tiktok');assert.equal(tiktokCommand.lead_id,0);
   assert.equal(tiktokCommand.source_revision,undefined,'current TikTok source proof is server-owned');
   await close.click();await state({saved:'demo',follow:false,widget:false,tiktok:false,instagramOrigin:false});
   assert(await linked());await display.waitFor();assert.equal(await action.count(),0);assert.equal(await choose.count(),0);await close.click();
   assert(await open());await action.click();await choose.waitFor();
   assert.equal(await choose.inputValue(),'','reopen does not preselect an old outcome');
   const reopened=(await writes()).at(-1);assert.equal(reopened.action,'reopen');assert.equal(reopened.sales_outcome,undefined);
   await choose.selectOption('contacted');await state({fail:409});await action.click();
   await page.locator('#taskFlowCardNotice.show').waitFor();
   assert.equal(await choose.inputValue(),'contacted');assert.match(await display.textContent(),/демонстрации/);
   await close.click();
   await state({fail:null,complete:false,saved:'deal_linked',relatedDeal:false});
   assert(await open());await display.waitFor();assert.match(await display.textContent(),/Сделка привязана/);
   assert.equal(await choose.count(),0);assert.equal(await page.locator('[data-task-open-deal]').count(),0,'showing outcome does not confer deal access');await close.click();
   await state({complete:true,saved:null,allowed:['contacted','invalid','contacted','deal_linked'],relatedDeal:true});
   assert(await open());await choose.waitFor();
   assert.deepEqual(await choose.locator('option').evaluateAll(items=>items.map(row=>row.value)),['','contacted','deal_linked']);
   assert.equal(await page.locator('[data-task-open-deal]').count(),1,'existing linked viewer remains available');
   await action.click();await choose.waitFor({state:'detached'});
   const optional=(await writes()).at(-1);assert.equal(optional.action,'complete');assert.equal(optional.sales_outcome,undefined);await close.click();
   await state({sales:false});
   await page.evaluate(()=>{window.taskFlowFixture.native[0].status='open';});
   assert(await open());await note.waitFor();assert.equal(await choose.count(),0);assert.equal(await display.count(),0);
   await note.fill('Ordinary task note');await action.click();
   await note.waitFor({state:'detached'});
   const ordinary=(await writes()).at(-1);assert.equal(ordinary.sales_outcome,undefined);assert.equal(ordinary.resolution,'Ordinary task note');await close.click();
   await state({sales:true,saved:null,dropResult:true,allowed:['demo']});
   await page.evaluate(()=>{window.taskFlowFixture.native[0].status='open';});
   assert(await open());await choose.selectOption('demo');await action.click();
   await page.locator('#taskFlowCardNotice.show').waitFor();assert.equal(await display.count(),0,'no success UI if the API does not confirm stored outcome');
   await close.click();
   const fixtureDeal=await page.evaluate(()=>window.taskFlowFixture.deal);
   await state({dropResult:false,update:true,relatedDeal:false,choices:[
     {id:fixtureDeal,title:'Existing deal'},
     {id:'4963c546-9842-4a98-bfb4-aec428bd18cd',title:'Another deal'}]});
   await page.evaluate(()=>{window.taskFlowFixture.native[0].status='open';});
   assert(await open());
   const chooseDeal=page.locator('[data-task-sales-deals-open]'),salesDeal=page.locator('[data-task-sales-deals]');
   await note.fill('Keep this while loading deals');
   await chooseDeal.click();
   await salesDeal.locator('select').waitFor();
   assert.equal(await salesDeal.locator('select').locator('option').count(),3);
   assert.equal(await note.inputValue(),'Keep this while loading deals');
   assert(await salesDeal.locator('button').isDisabled());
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
