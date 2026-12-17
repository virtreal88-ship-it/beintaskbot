/* Real Chrome with synthetic tenant/member API responses and no production writes. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {root,docs,installCompanyEmployeesFixture}=require('./company_employees_entry_fixture.cjs');
const assets=['tenant-operator-i18n.js','tenant-crm-save-receipt.js','tenant-crm-sync-history.js','tenant-request-coordinator.js','tenant-view-demand.js','tenant-workspace.js','tenant-members-ui.js','tenant-chakra-ui.js'];
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b([^>]*)src="([^"]+)"[^>]*><\/script>/gi,(tag,attrs,url)=>{const name=path.basename(url);if(!assets.includes(name))return '';const code=fs.readFileSync(path.join(docs,name),'utf8');return '<script>'+code.replace(/<\/script/gi,'<\\/script')+'</script>';}).replace('<link rel="stylesheet" href="/assets/tenant-members-ui.css">','<style>'+fs.readFileSync(path.join(docs,'tenant-members-ui.css'),'utf8')+'</style>');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:900}}),errors=[];page.on('pageerror',error=>errors.push(error.message));
   const owner={role:'owner',settings:true,pages:{profile:true,settings:true,integrations:true,employees:true},modules:{integrations:true}};
   await page.addInitScript('('+installCompanyEmployeesFixture.toString()+')('+JSON.stringify(owner)+');('+function(){
    const base=window.fetch;
    window.fetch=async(input,options)=>{
     const response=await base(input,options);
     if(new URL(input,location.href).pathname!=='/api/platform/members'||(options?.method||'GET')!=='GET')return response;
     const result=await response.json(),row=result.members.find(row=>row.telegram_id===22);
     row.editable_fields.push('work_settings');
     row.work_settings={version:'fixture-work-v1',values:{notifications:{task_assigned:{push:true}}},notifications:[
      {key:'task_assigned',channels:['internal','push','telegram']},
      {key:'task_deadline_due',channels:['internal','push']},
     ]};
     return new Response(JSON.stringify(result),{status:response.status,headers:{'Content-Type':'application/json'}});
    };
   }.toString()+')();');
   await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html}):route.abort());
   await page.goto('https://fixture.local/app?view=settings');await page.locator('#view-profile.active').waitFor();
   await page.waitForFunction(()=>window.companyEmployeesFixture.calls.some(call=>call.path==='/api/platform/me'),null,{timeout:5000}).catch(async error=>{
    const state=await page.evaluate(()=>({fixture:!!window.companyEmployeesFixture,calls:window.companyEmployeesFixture?.calls,profile:document.querySelector('#view-profile')?.className,errors:window.__testErrors||[]}));
    throw new Error(error.message+' '+JSON.stringify(state));
   });
   assert.equal(new URL(page.url()).searchParams.get('view'),'profile');
   assert.equal(await page.locator('#settingsFamilyNav').isVisible(),false);
   assert.equal(await page.locator('[data-settings-page=settings]').count(),0);
   if(width===390){assert.equal(await page.locator('.app-mobile-menu').isVisible(),false);assert.equal(await page.locator('.nav [data-view=settings]').isVisible(),false);}
   await page.locator('.app-avatar-button').click();
   const menu=page.locator('#appUserMenu');
   assert.deepEqual(await menu.locator('[data-app-open]').evaluateAll(items=>items.map(x=>x.dataset.appOpen)),['profile','settings','integrations']);
   await menu.locator('[data-app-open=integrations]').click();
   await page.locator('#view-integrations.active').waitFor();
   assert.equal(await page.locator('[data-settings-page=integrations]').count(),0);
   await page.locator('.app-avatar-button').click();
   await menu.locator('[data-app-open=settings]').click();
   await page.locator('#view-employees.active').waitFor();
   assert.equal(new URL(page.url()).searchParams.get('view'),'employees');
   await page.locator('[data-staff-edit="22"]').click();
   await page.locator('[data-staff-pane-tab=notifications]').click();
   const matrix=page.locator('[data-staff-pane=notifications] table');
   await matrix.waitFor();
   assert.equal(await matrix.locator('th[scope=col]').count(),4);
   assert.equal(await matrix.locator('th[scope=row]').count(),2);
   assert.equal(await matrix.locator('tbody input').count(),5);
   assert.equal(await matrix.locator('[data-work-event=task_assigned][data-work-channel=push]').isChecked(),true);
   assert.equal(await matrix.getByText('—',{exact:true}).count(),1);
   assert(await matrix.evaluate(table=>table.getBoundingClientRect().right<=innerWidth+1),'employee notification table does not overflow');
   assert.equal(await page.evaluate(()=>companyEmployeesFixture.calls.some(call=>call.method!=='GET')),false,'opening the employee matrix must not write');
   if(process.env.BEIN_PREVIEW_UI_SCREENSHOT_DIR){
    fs.mkdirSync(process.env.BEIN_PREVIEW_UI_SCREENSHOT_DIR,{recursive:true});
    await page.locator('#staffMemberModal').screenshot({path:path.join(process.env.BEIN_PREVIEW_UI_SCREENSHOT_DIR,'notifications-'+width+'.png')});
   }
   assert.deepEqual(errors,[]);await page.close();console.log('PASS Settings family without General tab: '+width);
  }
  const restricted=await browser.newPage();
  await restricted.addInitScript(installCompanyEmployeesFixture,{role:'admin',settings:false,canManage:false,canViewEmployees:true,
   pages:{profile:true,settings:false,integrations:false,employees:true},modules:{integrations:false},capabilities:{hidden_module_pages:['integrations']}});
  await restricted.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html}):route.abort());
  await restricted.goto('https://fixture.local/app?view=settings');
  await restricted.locator('#view-profile.active').waitFor();
  await restricted.locator('.app-avatar-button').click();
  assert.equal(await restricted.locator('#appUserMenu [data-app-open=integrations]').isVisible(),false);
  assert.equal(await restricted.evaluate(()=>window.tenantAppNavigate('integrations',true)),false);
  assert.equal(await restricted.locator('#appUserMenu [data-app-open=settings]').isVisible(),true);
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
