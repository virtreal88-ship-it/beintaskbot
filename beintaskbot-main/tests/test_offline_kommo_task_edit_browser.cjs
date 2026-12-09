const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
function installOffline(){
 const f=window.taskFlowFixture;f.kommo[0].id='301';f.kommo[0].kommo_lead_id='410071';f.kommo[0].deal_readable=true;f.kommo[0].offline_edit_revision='a'.repeat(64);f.kommo[0].due_at='2032-01-01T11:00:00Z';
 f.kommo.push({...f.kommo[0],id:'302',offline_edit_revision:undefined});
 const base=window.fetch;
 const flow=window.offlineUI={writes:[],provider:[],reject:true};
 window.fetch=async(url,opt={})=>{
  const u=new URL(url,location.href);
  if((opt.method||'GET')==='POST'&&['/api/platform/crm/tasks/update','/api/platform/crm/tasks/reschedule'].includes(u.pathname))flow.provider.push(u.pathname);
  if(u.pathname!=='/api/platform/crm/tasks/offline-edit')return base(url,opt);
  const c=JSON.parse(opt.body);flow.writes.push(c);
  if(u.searchParams.get('expected_tenant_id')!==f.A||u.searchParams.get('expected_user_id')!=='11')
   return new Response(JSON.stringify({success:false,error:'task_context_changed'}),{status:409});
  if(Object.keys(c).sort().join(',')!=='due_at,expected_revision,priority,task_id,text')
   return new Response(JSON.stringify({success:false,error:'board_invalid_request'}),{status:400});
  if(flow.reject)return new Response(JSON.stringify({success:false,error:'board_conflict'}),{status:409});
  Object.assign(f.kommo[0],{offline_edit_revision:'b'.repeat(64),text:c.text,due_at:c.due_at,priority:c.priority});
  return new Response(JSON.stringify({success:true,local_only:true,task:f.kommo[0]}));
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440]){
 const page=await browser.newPage({viewport:{width,height:900},timezoneId:'Asia/Baku'});page.setDefaultTimeout(9000);
 await page.addInitScript('('+installFixture.toString()+')({manager:true,taskSource:"kommo"});('+installOffline.toString()+')()');
 await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:appHtml()}):r.abort());
 await page.goto('https://fixture.test/app?view=tasks&lang=ru');await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('kommo').view);
 await page.evaluate(()=>{
  const button=document.createElement('button');document.body.append(button);
  return window.tenantTaskFlow.openFromDeal('kommo','301',{current:()=>true,button,dealSource:'kommo',dealId:'410071'},{kind:'kommo_deal',id:'410071'});
 });
 assert.equal(await page.locator('#taskFlowCard[data-task-deal-origin]').count(),1);
 const save=page.locator('[data-offline-task-save]'), due=page.locator('#offlineTaskDue'), desc=page.locator('#kommoTaskText'), priority=page.locator('#offlineTaskPriority');
 assert.equal(await save.isDisabled(),true);
 const legacy=page.locator('[data-task-open-deal]');
 assert.equal(await legacy.textContent(),'#410071');
 assert.equal(await page.getByText('Изменения сохраняются только в CRM.',{exact:true}).count(),0,'no technical copy above task fields');
 const layout=await page.locator('.task-detail-fields-offline>.task-detail-field').evaluateAll(fields=>fields.map(field=>({
  label:field.firstElementChild.getBoundingClientRect().top,
  control:field.lastElementChild.getBoundingClientRect().top,
 })));
 assert.equal(layout.length,4);
 if(width>=640)for(const [left,right] of [[layout[0],layout[1]],[layout[2],layout[3]]]){
  assert(Math.abs(left.label-right.label)<=1,JSON.stringify(layout));
  assert(Math.abs(left.control-right.control)<=1,JSON.stringify(layout));
 }
 await due.fill('2034-02-02T10:00');
 await desc.fill('Сохранённое описание');
 await priority.selectOption('high');
 await page.locator('#taskFlowCard [data-crm-header-save]:visible').click();
 await page.getByText('Не удалось подтвердить сохранение.',{exact:false}).waitFor();
 assert.equal(await save.isDisabled(),true);assert.equal(await desc.inputValue(),'Сохранённое описание');
 await page.evaluate(()=>offlineUI.reject=false);
 const refresh=page.getByRole('button',{name:'Загрузить текущую задачу',exact:true});
 assert.equal(await refresh.count(),1);await refresh.click();await page.waitForFunction(()=>!document.querySelector('[data-offline-task-save]').disabled);
 await page.locator('#taskFlowCard [data-crm-header-save]:visible').click();
 await page.waitForFunction(()=>offlineUI.writes.length===2&&document.querySelector('[data-offline-task-save]').getAttribute('aria-busy')==='false');
 assert.equal(await desc.inputValue(),'Сохранённое описание');assert.equal(await due.inputValue(),'2034-02-02T10:00');assert.equal(await priority.inputValue(),'high');
 assert.equal(await page.evaluate(()=>taskFlowFixture.kommo[0].offline_edit_revision),'b'.repeat(64));
 assert.equal(await page.getByText('Не удалось подтвердить сохранение.',{exact:false}).count(),0);
 assert.equal((await page.evaluate(()=>offlineUI.writes))[1].due_at,'2034-02-02T06:00:00.000Z');
 assert.deepEqual(await page.evaluate(()=>offlineUI.provider),[]);
 await page.evaluate(()=>window.tenantTaskFlow.open('kommo','302'));
 assert.equal(await save.count(),0);assert.equal(await desc.getAttribute('readonly'),'');
 await page.close();
 }console.log('PASS offline CRM-only task edit, stale receipt and read-only proof absence at two widths');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
