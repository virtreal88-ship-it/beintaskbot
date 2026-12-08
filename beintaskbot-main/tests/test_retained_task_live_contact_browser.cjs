const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
function installLiveContact(){
 const f=window.taskFlowFixture,rows=f.kommo,base=window.fetch;
 const contact='00000000-0000-0000-0000-000000000540',ordinary={view:true,create:false,update:true,archive:false};
 const client={id:contact,display_name:'Live CRM client',phone:'+994501234567',email:'contact@example.test',
   company_id:null,actions:ordinary};
 Object.assign(rows[0],{id:'301',source_revision:null,offline_edit_revision:'a'.repeat(64),offline_customer_revision:'b'.repeat(64),offline_unlink:{contact:'c'.repeat(64)}});
 rows.push({...rows[0],id:'302'}); // Both inherited and explicit link to one CRM client.
 window.liveContactWrites=[];
 function project(){
  for(const row of rows)Object.assign(row,{related_contact:{id:contact,name:client.display_name,ordinary_read:true},
   contact_card_id:contact,customer_name:client.display_name,customer_phone:client.phone});
 }
 project();
 const ok=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
 window.fetch=async(input,opt={})=>{
  const u=new URL(input,location.href),method=opt.method||'GET';
  if(u.pathname==='/api/platform/crm/native/contacts')return ok({actions:ordinary,data:[client]});
  if(u.pathname==='/api/platform/crm/native/contacts/'+contact){
    if(method==='GET')return ok({data:client});
    const cmd=JSON.parse(opt.body);liveContactWrites.push({method,path:u.pathname,cmd});
    Object.assign(client,{display_name:cmd.name,phone:cmd.phone});project();return ok({data:client});
  }
  if(u.pathname==='/api/platform/crm/native/companies')return ok({companies:[]});
  if(u.pathname==='/api/platform/crm/native/deals')return ok({deals:[]});
  if(method!=='GET'&&u.pathname.startsWith('/api/platform/crm/tasks/'))
   liveContactWrites.push({method,path:u.pathname});
  return base(input,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:900},timezoneId:'Asia/Baku'});page.setDefaultTimeout(9000);
  await page.addInitScript('('+installFixture.toString()+')({manager:true,taskSource:"kommo"});('+installLiveContact.toString()+')()');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:appHtml({includeContacts:true})}):r.abort());
  await page.goto('https://fixture.test/app?view=tasks&lang=ru');
  await page.waitForFunction(()=>window.tenantContactsDirectory&&window.tenantTaskFlow?.sourceActions('kommo').view);
  const modal=page.locator('#nativeContactModal'),link=page.locator('#taskFlowCard [data-task-customer-link]'),seen=[];
  for(const id of ['301','302']){
   await page.evaluate(id=>window.tenantTaskFlow.open('kommo',id),id);
   await link.click();
   await page.locator('#nativeContactModal.show #nativeContactName').waitFor();
   const name=page.locator('#nativeContactName'),phone=page.locator('#nativeContactPhone');
   seen.push(await name.inputValue());
   await name.fill('Edited same client '+id);
   await phone.fill('+9945099900'+(id==='301'?'01':'02'));
   await page.locator('#nativeContactModal [data-crm-header-save]').click();
   const expected='Edited same client '+id+' · +9945099900'+(id==='301'?'01':'02');
   await page.locator('#taskFlowCard [data-task-customer-link]',{hasText:expected}).waitFor();
   assert.equal(await link.innerText(),expected);
   assert.equal(await page.locator('#taskFlowCard.show').count(),1);
   if(await modal.evaluate(el=>el.classList.contains('show'))){
    await page.evaluate(()=>window.tenantContactsDirectory.closeEditor(true));
   }
  }
  assert.deepEqual(seen,['Live CRM client','Edited same client 301']);
  const writes=await page.evaluate(()=>liveContactWrites);
  assert.equal(writes.length,2);
  for(const {method,path,cmd} of writes){assert.equal(method,'POST');assert.equal(path,'/api/platform/crm/native/contacts/00000000-0000-0000-0000-000000000540');assert.equal(cmd.action,'update');}
  await page.close();
 }console.log('PASS actual CRM customer editor refreshes both retained task link forms at 390/1440');}
 finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
