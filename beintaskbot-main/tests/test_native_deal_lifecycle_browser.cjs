const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const html=fs.readFileSync('docs/tenant-app.html','utf8');
const section=html.slice(html.indexOf('  function mountNativeDealLifecycle('),html.indexOf('  async function mountNativeDealSources('));
assert.match(section,/mountNativeDealLifecycle/);
const nativeCard=html.slice(html.indexOf('  function renderNativeDealCard('),html.indexOf('  function dealOpenError('));
assert.match(nativeCard,/mountNativeDealInline/, 'keep the top customer editor');
assert.doesNotMatch(nativeCard,/data-deal-unlink-contact|tenantCrmSyncHistory\.mount/, 'do not mount duplicate contact or technical history in the deal card');

const sourceLinks=html.slice(html.indexOf('  async function mountNativeDealSources('),html.indexOf('  async function mountNativeDealEvidence('));
const evidence=html.slice(html.indexOf('  async function mountNativeDealEvidence('),html.indexOf('  function renderNativeDealCard('));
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
     if(!earlier)await new Promise(done=>window.finishFirstRead=done);
     return {events:[{id:earlier?'second':'first',kind:earlier?'created':'stage_changed',at:'2026-12-05T08:00:00Z'},
       {kind:'untrusted_text',title:'Do not display'}],next_before:earlier?null:next};
    };
    const mount=new Function('state','api',code+';return mountNativeDealLifecycle;')(state,api);
    mount(document.querySelector('main'),'deal-uuid',()=>window.scope);
   },section);
   await page.waitForFunction(()=>window.finishFirstRead);
   assert.equal(await page.locator('[data-deal-lifecycle]').isVisible(),false,'headings are not visible while data is pending');
   await page.evaluate(()=>window.finishFirstRead());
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
   await page.evaluate(code=>{
    const state={me:{tenant_id:'fixture-company',telegram_id:11}};
    window.opened=[];window.scope=true;
    window.tenantAppNavigate=(view)=>opened.push(view);
    window.tenantInstagramCrm={openChannel:async route=>{opened.push(route.provider);return true;}};
    window.tenantOperator={openDialog:async route=>opened.push(route.provider)};
    const api=async()=>{
     const route={channel_id:'canonical-source',conversation_id:'private-thread'};
     return {routes:[
       {...route,provider:'instagram'},{...route,provider:'tiktok'},
       {...route,provider:'operator_widget'},{...route,provider:'connect'},{...route,provider:'connect'},
       {...route,provider:'unsupported'}], limited:false,incomplete:false};
    };
    const fn=new Function('state','api','$',code+';return mountNativeDealSources;')(state,api,id=>document.getElementById(id));
    return fn(document.querySelector('main'),'deal',()=>window.scope,document.querySelector('main'));
   },sourceLinks);
   const links=page.locator('[data-deal-history-sources]');
   assert.deepEqual(await links.locator('button').allTextContents(),['Instagram','TikTok','Виджет сайта','WhatsApp']);
   assert.doesNotMatch(await links.textContent(),/private-thread|unsupported/);
   await links.getByRole('button',{name:'TikTok'}).click();
   assert.deepEqual(await page.evaluate(()=>opened),['dialogs','tiktok']);
   await page.evaluate(()=>window.scope=false);
   await links.getByRole('button',{name:'Instagram'}).click();
   assert.deepEqual(await page.evaluate(()=>opened),['dialogs','tiktok']);
   await page.evaluate(code=>{
    const state={me:{tenant_id:'fixture-company',telegram_id:11}};
    window.opened=[];window.scope=true;
    window.tenantTaskFlow={openLinkedTask:async(id,source)=>opened.push([id,source])};
    window.tenantSupportInbox={openLinked:async id=>opened.push(['case',id])};
    const id='92641cae-cb75-46f8-8959-149d96d30d5a',at='2026-12-05T08:00:00Z';
    const api=async()=>({events:['task_completed','case_opened','ai_deal_stage'].map(kind=>({id,at,kind})),limited:false});
    const fn=new Function('state','api',code+';return mountNativeDealEvidence;')(state,api);
    return fn(document.querySelector('main'),'deal',()=>window.scope,document.querySelector('main'));
   },evidence);
   const events=page.locator('[data-deal-history-evidence]');
   assert.match(await events.textContent(),/Задача выполнена.*Обращение создано.*ИИ сменил этап/);
   await events.getByRole('button',{name:/Задача выполнена/}).click();
   await events.getByRole('button',{name:/Обращение создано/}).click();
   assert.deepEqual(await page.evaluate(()=>opened),[
    ['92641cae-cb75-46f8-8959-149d96d30d5a',{kind:'deal',id:'deal'}],
    ['case','92641cae-cb75-46f8-8959-149d96d30d5a']]);
   await page.evaluate(code=>{
    const state={me:{tenant_id:'fixture-company',telegram_id:11}};
    const id='92641cae-cb75-46f8-8959-149d96d30d5a',at='2026-12-05T08:00:00Z';
    const api=async()=>({events:['task_created','case_opened','ai_deal_stage'].map(kind=>({id,at,kind}))});
    const mount=new Function('state','api',code+';return mountNativeDealEvidence;')(state,api);
    window.unifiedEntries=[];
    return mount(document.querySelector('main'),'deal',()=>true,document.querySelector('main'),
      {entry:(event,when)=>window.unifiedEntries.push([event.textContent,when])});
   },evidence);
   assert.deepEqual((await page.evaluate(()=>unifiedEntries)).map(([text])=>text.split(' · ')[0]),['ИИ сменил этап']);
   await page.close();
  }
  console.log('PASS native deal lifecycle view 390 and 1440');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
