const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const docs=path.resolve(__dirname,'../docs');
const app=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8');
const start=app.indexOf('  let saveAlertTimer,saveAudio');
const end=app.indexOf('  const words=()=>({ru:',start);
assert(start>=0&&end>start);
const helper=app.slice(start,end);
const css=app.match(/#crmSaveSuccess\{[^}]+\}/)[0];
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
 try{
  for(const w of [390,1440]){
   const page=await browser.newPage({viewport:{width:w,height:800}});
   await page.setContent('<style>'+css+'</style><button id=save>Save</button><p class=notice id=receipt></p>');
   await page.evaluate(()=>{
    window.starts=0;window.tenantI18n={language:'az'};
    window.AudioContext=class {constructor(){this.state='running';this.currentTime=0;this.destination={};}
      createOscillator(){return {frequency:{setValueAtTime(){}},connect(){},disconnect(){},start(){window.starts++;},stop(){}};}
      createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}
    };
   });
   await page.addScriptTag({content:helper});
   await page.addScriptTag({path:path.join(docs,'tenant-crm-save-receipt.js')});
   await page.evaluate(()=>{
    document.getElementById('save').onclick=()=>{
     window.tenantCrmSaveReceipt.show('receipt',{mode:'scoped_scalar',local_saved:true,state:'local_only'});
     window.tenantCrmSaveFeedback.saved();
     window.tenantCrmSaveFeedback.saved();
    };
   });
   assert.equal(await page.locator('#crmSaveSuccess').count(),0);
   await page.locator('#save').click();
   const status=page.locator('#crmSaveSuccess');
   assert.equal(await status.count(),1);
   assert.equal(await status.textContent(),'uğurla beintaskbot da saxlanıldı.');
   assert.equal(await status.evaluate(n=>getComputedStyle(n).borderTopColor),'rgb(17, 134, 91)');
   assert.equal(await page.locator('#receipt').textContent(),'');
   assert.equal(await page.evaluate(()=>window.starts),1);
   await page.evaluate(()=>window.tenantCrmSaveReceipt.show('receipt',{mode:'scoped_scalar',local_saved:true,state:'pending'}));
   assert.match(await page.locator('#receipt').textContent(),/təsdiqlənməyib/);
   assert.equal(await page.evaluate(()=>window.starts),1,'pending external sync is not another sound');
   await page.evaluate(()=>document.dispatchEvent(new Event('tenant-auth-invalid')));
   assert.equal(await status.isVisible(),false);
   assert.equal(await page.locator('#receipt').textContent(),'');
   await page.close();

   const actual=await browser.newPage({viewport:{width:w,height:800}});
   actual.setDefaultTimeout(10000);
   await actual.addInitScript(`(${installFixture.toString()})({empty:true});`);
   await actual.addInitScript(denied=>{
    window.sounds=0;window.AudioContext=class {
     constructor(){this.state='running';this.currentTime=0;this.destination={};}
     createOscillator(){return {frequency:{setValueAtTime(){}},connect(){},disconnect(){},start(){window.sounds++;},stop(){}};}
     createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){},disconnect(){}};}
    };
    const arm=()=>{
     if(!window.taskFlowFixture){document.addEventListener('DOMContentLoaded',arm,{once:true});return;}
     const fixtureFetch=window.fetch;
     window.fetch=async(url,opts={})=>{
      const u=new URL(String(url),location.href);
      if(u.pathname==='/api/platform/crm/native/tasks'&&opts.method==='POST'){
       await new Promise(resolve=>window.finish=resolve);
       if(denied)return new Response('{"success":false,"error":"denied"}',{status:400,headers:{'Content-Type':'application/json'}});
      }
      return fixtureFetch(url,opts);
     };
    };arm();
   },w===390);
   await actual.route('**/*',route=>route.request().isNavigationRequest()?
    route.fulfill({contentType:'text/html',body:appHtml()}):route.abort());
   await actual.goto('https://fixture.test/app?view=tasks&lang=az');
   await actual.locator('#nativeTaskCreate').click();
   await actual.locator('#nativeTaskText').fill('Synthetic save confirmation');
   await actual.locator('#nativeTaskResponsible').selectOption('22');
   await actual.locator('#nativeTaskResponsible').dispatchEvent('change');
   await actual.locator('#nativeTaskDue').fill('2031-01-01T10:00');
   await actual.locator(':is(#nativeTaskModal [data-crm-header-save],#nativeTaskSave):visible').click();
   await actual.waitForFunction(()=>typeof window.finish==='function');
   assert.equal(await actual.locator('#crmSaveSuccess').count(),0,'no toast for an in-flight actual save');
   assert.equal(await actual.evaluate(()=>window.sounds),0,'no chime before an actual save receipt');
   await actual.evaluate(()=>window.finish());
   if(w===390){
    await actual.locator('#nativeTaskModalError.show').waitFor();
    assert.equal(await actual.locator('#crmSaveSuccess').count(),0,'denied actual save never looks successful');
    assert.equal(await actual.evaluate(()=>window.sounds),0);
   }else{
    await actual.locator('#crmSaveSuccess').waitFor();
    assert.equal(await actual.locator('#crmSaveSuccess').textContent(),'uğurla beintaskbot da saxlanıldı.');
    assert.equal(await actual.locator('#taskSavedNotice').isVisible(),false);
    assert.equal(await actual.evaluate(()=>window.sounds),1,'one chime for the real controller after confirmed save');
   }
   await actual.close();
  }
  console.log('PASS single green save feedback and chime, sync notices, and confirmed vs denied actual CRM save at 390/1440');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
