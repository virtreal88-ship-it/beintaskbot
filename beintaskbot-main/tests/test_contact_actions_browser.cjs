/* Chromium runs the current CRM entry point and both real form controllers. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const support=fs.readFileSync(path.join(__dirname,'../docs/tenant-support-inbox.js'),'utf8');
const html=appHtml({includeContacts:true}).replace('</body>',()=>'<script>'+support.replace(/<\/script/gi,'<\\/script')+'</script></body>');
const client='00000000-0000-0000-0000-000000000540',company='00000000-0000-0000-0000-000000000541',second='00000000-0000-0000-0000-000000000542';
function installCustomerActions({denied,withoutCompany,hiddenPages}){
 const f=window.taskFlowFixture,base=window.fetch;
 const contact='00000000-0000-0000-0000-000000000540';
 const primary='00000000-0000-0000-0000-000000000541',second='00000000-0000-0000-0000-000000000542';
 const ticket='00000000-0000-0000-0000-000000000543';
 const actions={view:true,create:false,update:true,archive:false};
 const row={kind:'native_contact',source:'native',key:'native:'+contact,id:contact,display_name:'Synthetic customer',phone:'+994501234567',
  company_id:withoutCompany?null:primary,company_name:withoutCompany?'':'First company',companies:withoutCompany?[]:[{id:primary,name:'First company'},{id:second,name:'Second company'}],actions};
 Object.assign(f.profile.capabilities.modules,{customers:true,tasks:!denied,support:!denied});
 f.profile.capabilities.actions={customers:{view:true,update:true},tasks:{view:!denied,create:!denied},support:{view:!denied,create:!denied}};
 if(hiddenPages){
  f.profile.member.role='operator';f.profile.member.permissions=['tasks:create','support:create','customers:view'];
  f.profile.capabilities.pages={customers:true,tasks:false,support:false};
  f.profile.capabilities.hidden_module_pages=['tasks','support'];
  f.profile.capabilities.actions.tasks.view=false;f.profile.capabilities.actions.support.view=false;f.flags[0].view=false;
 }
 if(denied)Object.assign(f.flags[0],{create:false});
 f.writes=[];f.gets=[];f.denyAppeal=true;f.unknownAppeal=true;
 const response=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
 const ok=data=>response({success:true,...data});
 window.fetch=async(input,opt={})=>{
  const u=new URL(input,location.href),method=opt.method||'GET',body=opt.body?JSON.parse(opt.body):null;
  if(method!=='GET')f.writes.push({path:u.pathname,body});else f.gets.push({path:u.pathname,query:u.search});
  if(u.pathname==='/api/platform/crm/native/contacts')return ok({data:[row],actions,sources:[{source:'native',view:true}],source:'native',offset:0,limit:40,shown:1,total:1,next_offset:null});
  if(u.pathname==='/api/platform/crm/native/contacts/'+contact)return ok({data:row});
  if(u.pathname==='/api/platform/crm/native/companies')return ok({companies:[]});
  if(u.pathname==='/api/platform/ai/support-tickets'){
   if(method==='GET')return ok({result:{tickets:[],total:0,next_offset:null,members:[],channels:[]}});
   if(f.denyAppeal){f.denyAppeal=false;return response({success:false,error:'Company changed'},422);}
   if(f.unknownAppeal){f.unknownAppeal=false;await new Promise(resolve=>setTimeout(resolve,180));return ok({result:{readable:true}});}
   return ok({result:{readable:!hiddenPages,...!hiddenPages&&{ticket:{id:ticket,customer_contact_id:contact,customer_company_id:second}},
    create_receipt:{request_id:body.request_id,tenant_id:f.A,actor_id:'11',customer_contact_id:contact,customer_company_id:second}}});
  }
  if(u.pathname==='/api/platform/crm/native/tasks'&&u.searchParams.has('customer_create_options')){
   if(denied||u.searchParams.get('customer_create_options')!==contact||u.searchParams.get('expected_tenant_id')!==f.A||u.searchParams.get('expected_user_id')!=='11')
    return response({success:false,error:'task_contact_unavailable'},404);
   return ok({customer_create:{contact_id:contact,tenant_id:f.A,actor_id:'11'},deals:[],members:[{telegram_id:11,display_name:'Employee'}],selected_deal_id:null,assignment:{scope:'self',criterion:'active_tasks_assignment',status:'ready'}});
  }
  if(u.pathname==='/api/platform/crm/native/tasks'&&method==='POST'){
   const res=await base(input,opt),result=await res.json();
   if(result.task){if(hiddenPages)result.task.capabilities={view:false};result.task.contact_id=body.customer_contact_id;f.native[0].contact_id=body.customer_contact_id;}
   return ok(result);
  }
  return base(input,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const [width,denied,withoutCompany,hiddenPages] of [[390,false],[1440,false],[390,true],[390,false,true,true],[390,false,false,true]]){
  const page=await browser.newPage({viewport:{width,height:900},timezoneId:'Asia/Baku'});page.setDefaultTimeout(8000);
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript('('+installFixture.toString()+')({empty:true});('+installCustomerActions.toString()+')('+JSON.stringify({denied,withoutCompany,hiddenPages})+')');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
  await page.goto('https://fixture.test/app?view=customers&lang=ru&contact_id='+client);
  await page.locator('#nativeEntityCard.show #nativeEntityTitle',{hasText:'Synthetic customer'}).waitFor();
  const createTask=page.locator('[data-contact-create-task]'),createAppeal=page.locator('[data-contact-create-appeal]');
  if(denied){
   assert.equal(await createTask.count(),0);assert.equal(await createAppeal.count(),0);
   assert.deepEqual(await page.evaluate(()=>taskFlowFixture.writes),[]);
  }else if(withoutCompany){
   assert.equal(await createTask.isVisible(),true,'action permission is independent of route visibility');
   for(const [locale,name] of [['az','Müraciət yarat'],['en','Create case'],['ru','Создать обращение']]){
    await page.evaluate(locale=>tenantI18n.setLanguage(locale),locale);
    assert.equal(await createAppeal.textContent(),name);
   }
   await createAppeal.click();
   const modal=page.locator('#contactCaseComposer[open]');
   await modal.locator('[name=description]').fill('Keep unsaved text');
   assert.equal(await modal.locator('[type=submit]').isDisabled(),true);
   assert.match(await modal.getByRole('status').textContent(),/привяжите компанию/);
   await page.keyboard.press('Escape');
   assert.equal(await modal.count(),0);
   assert.equal(await page.locator('#nativeEntityCard.show').count(),1);
   await createAppeal.click();
   assert.equal(await modal.locator('[name=description]').inputValue(),'Keep unsaved text');
   assert.deepEqual(await page.evaluate(()=>taskFlowFixture.writes),[]);
  }else{
   await createTask.click();
   await page.locator('#nativeTaskModal.show').waitFor();
   assert.equal(await page.locator('#nativeTaskCustomerValue').textContent(),'Synthetic customer · +994501234567');
   assert.equal(await page.locator('#nativeTaskCustomerDetach').isVisible(),false);
   await page.locator('#nativeTaskText').fill('One task for the selected customer');
   await page.locator('#nativeTaskResponsible').selectOption('11');
   await page.locator(':is(#nativeTaskModal [data-crm-header-save],#nativeTaskSave):visible').click();
   await page.locator('#nativeEntityCard.show [data-contact-creation-host] [role=status]').filter({hasText:'Задача создана'}).waitFor();
   assert.equal(await page.locator('[data-contact-creation-host] a[href*="task_id="]').count(),hiddenPages?0:1);
   const taskWrite=(await page.evaluate(()=>taskFlowFixture.writes)).find(item=>item.path==='/api/platform/crm/native/tasks');
   assert.equal(taskWrite.body.customer_contact_id,client);assert.equal(taskWrite.body.deal_id,null);
   await createAppeal.click();
   const modal=page.locator('#contactCaseComposer[open]');
   await modal.waitFor();
   assert.equal(await modal.locator('[name=company]').inputValue(),'');
   await modal.locator('[name=title]').fill('Case title');
   await modal.locator('[name=description]').fill('Case description');
   await modal.locator('[name=employee_request]').fill('Internal follow-up');
   await modal.locator('[type=submit]').click();
   assert.equal(await page.evaluate(()=>taskFlowFixture.writes.filter(item=>item.path.endsWith('/support-tickets')).length),0);
   await modal.locator('[name=company]').selectOption(company);
   await modal.locator('[type=submit]').click();
   await modal.getByRole('status').filter({hasText:'Company changed'}).waitFor();
   assert.equal(await modal.locator('[name=description]').inputValue(),'Case description');
   await modal.locator('[name=company]').selectOption(second);
   await modal.locator('[type=submit]').click();
   await modal.locator('form').evaluate(form=>form.dispatchEvent(new Event('submit',{cancelable:true})));
   await modal.getByRole('status').filter({hasText:/не подтверждено/}).waitFor();
   assert.equal(await modal.locator('[name=description]').isDisabled(),true);
   await modal.getByRole('button',{name:'Закрыть',exact:true}).click();await modal.waitFor({state:'detached'});
   assert.equal(await page.evaluate(()=>taskFlowFixture.writes.filter(item=>item.path.endsWith('/support-tickets')).length),2);
   await createAppeal.click();
   await modal.getByRole('status').filter({hasText:/не подтверждено/}).waitFor();
   assert.equal(await modal.locator('[name=description]').inputValue(),'Case description');
   await modal.locator('[type=submit]').click();
   await page.locator('#nativeEntityCard.show [data-contact-creation-host] [role=status]').filter({hasText:'Обращение создано'}).waitFor();
   assert.equal(await page.locator('[data-contact-creation-host] a[href*="support_ticket_id="]').count(),hiddenPages?0:1);
   if(hiddenPages){
    const reads=await page.evaluate(()=>taskFlowFixture.gets);
    assert.equal(reads.filter(item=>item.path==='/api/platform/ai/support-tickets'||item.path==='/api/platform/crm/tasks'||item.path.startsWith('/api/platform/crm/native/tasks')&&!item.query.includes('customer_create_options=')).length,0,JSON.stringify(reads));
    assert.equal(reads.filter(item=>item.query.includes('customer_create_options=')).length,1);
   }
   const attempts=await page.evaluate(()=>taskFlowFixture.writes.filter(item=>item.path.endsWith('/support-tickets')));
   assert.equal(attempts.length,3);assert.deepEqual(attempts[0].body.from_customer,{id:client,company_id:company});
   assert.deepEqual(attempts[1].body.from_customer,{id:client,company_id:second});
   assert.deepEqual(attempts[1].body,attempts[2].body,'ambiguous result must replay identical canonical target and request ID');
   assert.equal(await page.evaluate(()=>taskFlowFixture.writes.length),4,'forms must not create contacts or send messages');
  }
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('PASS customer actions from CRM card',width,denied?'permission denial':'linked task and appeal');
 }}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
