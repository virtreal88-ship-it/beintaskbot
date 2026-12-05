const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const html=fs.readFileSync('docs/tenant-app.html','utf8');
const section=html.slice(html.indexOf('  function mountNativeDealLifecycle('),html.indexOf('  function renderNativeDealCard('));
assert.match(section,/mountNativeDealLifecycle/);
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:800}});
   await page.setContent('<main id="fixture"></main>');
   await page.evaluate(code=>{
    const state={me:{tenant_id:'fixture-company',telegram_id:11}};
    window.tenantI18n={language:'ru'};window.reads=[];window.scope=true;
    const next='92641cae-cb75-46f8-8959-149d96d30d5a';
    const api=async raw=>{
     reads.push(raw);
     const path=new URL(raw,'https://fixture.test');
     const earlier=path.searchParams.has('before');
     if(earlier&&window.delay)await new Promise(done=>window.finishRead=done);
     return {events:[{id:earlier?'second':'first',kind:earlier?'created':'stage_changed',at:'2026-12-05T08:00:00Z'},
       {kind:'untrusted_text',title:'Do not display'}],next_before:earlier?null:next};
    };
    const mount=new Function('state','api',code+';return mountNativeDealLifecycle;')(state,api);
    mount(document.querySelector('main'),'deal-uuid',()=>window.scope);
   },section);
   const list=page.locator('[data-deal-lifecycle] li');
   await list.first().waitFor();
   assert.equal(await list.count(),1);
   assert.match(await list.first().textContent(),/Этап изменён/);
   const bounds=await page.locator('[data-deal-lifecycle]').boundingBox();
   assert(bounds.x>=0&&bounds.x+bounds.width<=width+1);
   const queries=await page.evaluate(()=>reads);
   assert.match(queries[0],/\/deal-uuid\?lifecycle=1&expected_tenant_id=fixture-company&expected_user_id=11/);
   await page.evaluate(()=>window.delay=true);
   await page.getByRole('button',{name:'Ранее'}).click();
   await page.waitForFunction(()=>window.finishRead);
   await page.evaluate(()=>{window.scope=false;window.finishRead();});
   await page.waitForFunction(()=>!document.querySelector('button').disabled);
   assert.equal(await list.count(),1,'discard response after permission/context change');
   await page.close();
  }
  console.log('PASS native deal lifecycle view 390 and 1440');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
