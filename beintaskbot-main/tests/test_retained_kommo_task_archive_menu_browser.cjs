
const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');

function archiveFixture({allowed,connected}) {
  const f=window.taskFlowFixture, row=f.kommo[0];
  f.profile.integrations=[{provider:'kommo',status:connected?'connected':'disconnected'}];
  f.profile.capabilities.actions={tasks:{view:true,update:true,delete:allowed}};
  f.native[0].capabilities={view:true,update:true,complete:true,reopen:true,delete:allowed};
  Object.assign(row,{status:'completed',completed:true,...(allowed?{offline_archive_revision:'b'.repeat(64)}:{})});
  f.kommo.push({...row,id:'702',kommo_task_id:'702',offline_archive_revision:undefined});
  window.tenantTaskDialogTab={mount:()=>()=>{}};
  window.archiveWrites=[];
  f.confirmations=0;window.archiveAccepted=false;
  window.confirm=()=>{f.confirmations++;return window.archiveAccepted;};
  const base=window.fetch;
  window.fetch=(path,opt={})=>{
    const url=new URL(path,location.origin);
    if(url.pathname!=='/api/platform/crm/tasks/offline-archive')return base(path,opt);
    const body=JSON.parse(opt.body), actor=url.searchParams.get('expected_user_id');
    archiveWrites.push({body,actor,method:opt.method});
    if(!allowed||connected||opt.method!=='POST'||body.task_id!==row.id||body.expected_revision!==row.offline_archive_revision)
      return Promise.resolve(new Response('{"success":false}',{status:403}));
    f.kommo=f.kommo.filter(task=>task!==row);
    return Promise.resolve(new Response(JSON.stringify({success:true,task_id:row.id,local_only:true,archived:true}),{headers:{'Content-Type':'application/json'}}));
  };
}

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]) {
   for(const variant of [{manager:false,allowed:true},{manager:true,allowed:true},{manager:true,allowed:false},{manager:false,allowed:true,connected:true}]){
    const page=await browser.newPage({viewport:{width,height:900}});page.setDefaultTimeout(7000);
    await page.addInitScript('('+installFixture.toString()+')('+JSON.stringify({manager:variant.manager,taskSource:'kommo'})+');('+archiveFixture.toString()+')('+JSON.stringify(variant)+')');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:appHtml()}):r.abort());
    await page.goto('https://fixture.test/app?view=tasks&lang=ru');
    await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('kommo').view===true);
    const id=await page.evaluate(()=>taskFlowFixture.kommo[0].id);
    assert.equal(await page.evaluate(id=>tenantTaskFlow.open('kommo',id),id),true);
    const card=page.locator('#taskFlowCard'),more=card.getByRole('button',{name:'Действия',exact:true}),
         remove=card.getByRole('button',{name:'Удалить',exact:true});
    if(variant.allowed&&!variant.connected){
     await more.waitFor();
     assert.equal(await card.locator('#taskFlowCardActions [data-task-offline-archive]:visible').count(),0,'single action in header');
     await card.locator('[data-task-detail-tab=dialog]').click();
     await card.locator('[data-task-detail-tab=dialog][aria-selected=true]').waitFor(); assert.notEqual(await card.locator('#taskFlowCardActions').getAttribute('hidden'),null,'dialog hides tab footer');
     await more.click();await remove.click();
     assert.deepEqual(await page.evaluate(()=>[taskFlowFixture.confirmations,archiveWrites.length]),[1,0]);
     await page.evaluate(()=>window.archiveAccepted=true);
     await more.click();await remove.click();await card.waitFor({state:'hidden'});
     assert.deepEqual(await page.evaluate(()=>archiveWrites),[{body:{task_id:id,expected_revision:'b'.repeat(64)},actor:'11',method:'POST'}]);
    }else{
     assert.equal(await card.locator('.crm-header-menu:not([hidden])').count(),0);assert.equal(await remove.count(),0);
    }
    assert.equal(await page.evaluate(()=>tenantTaskFlow.open('kommo','702')),true);
    assert.equal(await card.locator('.crm-header-menu:not([hidden])').count(),0,'an exact capability is not inherited by another task');
    assert.equal(await page.evaluate(()=>tenantTaskFlow.open('native',taskFlowFixture.task)),true);
    assert.equal(await card.locator('.crm-header-menu:not([hidden])').count(),variant.allowed?1:0,'native remains governed by its own per-record delete rights');
    if(variant.allowed){
     await card.locator('[data-task-detail-tab=dialog]').click();
     assert.equal(await card.locator('.crm-header-menu:not([hidden])').count(),0,'native tab behavior unchanged');
    }
    await page.close();
   }
   console.log('PASS retained Kommo task header archive with owner/manager, denied, connected, native unchanged '+width+'px');
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
