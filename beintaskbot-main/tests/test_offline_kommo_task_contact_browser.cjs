const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
function installContact(){
 const f=window.taskFlowFixture,row=f.kommo[0],base=window.fetch,contact='00000000-0000-0000-0000-000000000542';
 Object.assign(row,{id:'301',source_revision:null,offline_edit_revision:'a'.repeat(64),customer_name:'Original',
  customer_phone:'+994123456',phone:'+994123456',offline_unlink:{contact:'b'.repeat(64)},offline_customer_revision:'c'.repeat(64)});
 f.kommo.push({...row,id:'302',offline_unlink:undefined,offline_customer_revision:undefined});
 const calls=window.contactUI={search:[],writes:[],opened:[],create:0,unexpected:[]};
 window.tenantContactsDirectory={mountCreatePicker(){calls.create++;},openNative(id,params){
  calls.opened.push(id);window.syntheticContactEditor=params;
 }};
 window.fetch=async(url,opt={})=>{
  const u=new URL(url,location.href),method=opt.method||'GET';
  if(u.pathname==='/api/platform/crm/tasks/offline-unlink'){
   calls.writes.push(JSON.parse(opt.body));
   Object.assign(row,{contact_name:'',phone:'',customer_name:'',customer_phone:'',offline_unlink:{},offline_customer_revision:'d'.repeat(64)});
   return new Response(JSON.stringify({success:true,unlinked:'contact',local_only:true,task:row}));
  }
  if(u.pathname==='/api/platform/crm/tasks/customer'){
   if(method==='GET'){
    calls.search.push([u.searchParams.get('customer_search'),u.searchParams.get('retained_revision')]);
    return new Response(JSON.stringify({success:true,customers:[{id:contact,display_name:'Synthetic CRM client',phone:'+994000111'}]}));
   }
   const cmd=JSON.parse(opt.body);calls.writes.push(cmd);
   Object.assign(row,{contact_name:'Synthetic CRM client',phone:'+994000111',customer_name:'Synthetic CRM client',
    customer_phone:'+994000111',related_contact:{id:contact,name:'Synthetic CRM client',ordinary_read:true},
    offline_unlink:{contact:'e'.repeat(64)},offline_customer_revision:'f'.repeat(64)});
   return new Response(JSON.stringify({success:true,task:row}));
  }
  if(method!=='GET'&&u.pathname.startsWith('/api/platform/crm/tasks/'))calls.unexpected.push(u.pathname);
  return base(url,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:900},timezoneId:'Asia/Baku'});page.setDefaultTimeout(9000);
  await page.addInitScript('('+installFixture.toString()+')({manager:true,taskSource:"kommo"});('+installContact.toString()+')()');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:appHtml()}):r.abort());
  await page.goto('https://fixture.test/app?view=tasks&lang=ru');await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('kommo').view);
  await page.evaluate(()=>window.tenantTaskFlow.open('kommo','301'));
  await page.locator('[data-task-contact-detach]').click();
  const picker=page.locator('[data-task-contact-search]');await picker.fill('Synthetic');
  await page.getByRole('button',{name:'Synthetic CRM client · +994000111',exact:true}).click();
  const link=page.locator('[data-task-customer-link]');await link.click();
  await page.evaluate(()=>{
   if(!syntheticContactEditor.isCurrent()||!syntheticContactEditor.returnToOrigin)throw Error('Origin not preserved');
   syntheticContactEditor.onEdited({id:contactUI.opened[0],display_name:'Updated CRM client',phone:'+994000222'});
  });
  assert.match(await link.innerText(),/Updated CRM client · \+994000222/);
  assert.equal(await page.locator('#taskFlowCard.show').count(),1);
  const state=await page.evaluate(()=>contactUI);
  assert.deepEqual(state.search,[['Synthetic','d'.repeat(64)]]);
  assert.equal(state.writes.length,2);assert.equal(state.writes[1].action,'set_retained_contact');
  assert.equal(state.writes[1].expected_customer_revision,'d'.repeat(64));
  assert.equal(state.writes[1].contact_id,state.opened[0]);assert.equal(state.create,0);
  assert.deepEqual(state.unexpected,[]);
  await page.evaluate(()=>window.tenantTaskFlow.open('kommo','302'));
  assert.equal(await picker.count(),0);
  await page.close();
 }console.log('PASS retained task contact discard, picker and editor return on both widths');}
 finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
