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

   await actual.evaluate(()=>{
    const demo=document.createElement('section');demo.hidden=true;demo.id='actionToneFixture';
    demo.innerHTML='<button id="toneSave"><span>İcazələri saxla</span></button><button id="toneClose">Bağla</button>'+
     '<button id="toneSend">Göndər</button><button class="danger" id="toneDanger">Закрыть</button>'+
     '<button id="toneIcon" aria-label="Close">×</button><button id="toneDialog" data-operator-lifecycle="close">Close</button>'+
     '<div data-task-sales-deals><button id="toneLink">Bağla</button></div>'+
     '<div data-scope="card" data-part="root"><h3 data-part="title">Aktiv sessiyalar</h3><button id="toneSession">Bağla</button></div>';
    document.body.append(demo);
   });
   await actual.waitForFunction(()=>document.querySelector('#toneSave').dataset.crmActionTone==='save');
   assert.equal(await actual.locator('#toneClose').getAttribute('data-crm-action-tone'),'close');
   for(const id of ['toneSend','toneDanger','toneIcon','toneDialog','toneLink','toneSession'])
    assert.equal(await actual.locator('#'+id).getAttribute('data-crm-action-tone'),null,id);
   await actual.evaluate(()=>{
    document.querySelector('#toneSave span').firstChild.nodeValue='Saving…';
    document.querySelector('#toneClose').firstChild.nodeValue='Создать';
   });
   await actual.waitForFunction(()=>!document.querySelector('#toneClose').hasAttribute('data-crm-action-tone'));
   assert.equal(await actual.locator('#toneSave').getAttribute('data-crm-action-tone'),'save');
   const actionColors=await actual.evaluate(()=>{
    const oldTheme=document.documentElement.dataset.appTheme;
    const pair=()=>['toneSave','toneClose'].map(id=>{const css=getComputedStyle(document.getElementById(id));return [css.backgroundColor,css.borderTopColor,css.color];});
    document.querySelector('#toneClose').textContent='Close';
    return new Promise(resolve=>requestAnimationFrame(()=>{
     document.documentElement.dataset.appTheme='light';const light=pair();
     document.documentElement.dataset.appTheme='dark';const dark=pair();
     if(oldTheme===undefined)delete document.documentElement.dataset.appTheme;else document.documentElement.dataset.appTheme=oldTheme;
     resolve({light,dark});
    }));
   });
   for(const colors of [actionColors.light,actionColors.dark]){
    assert.equal(colors[0][0],colors[0][1],'Save has a solid matching fill and border');
    assert.equal(colors[0][0],colors[1][2],'Close text shares the Save accent');
    assert.equal(colors[0][2],colors[1][0],'Close fill shares the Save foreground');
   }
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
