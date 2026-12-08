const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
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
   assert.equal(await status.textContent(),'Uğurla Beintaskbot-da saxlanıldı.');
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
  }
  console.log('PASS one green local save alert and one chime while preserving separate sync warning at 390/1440');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
