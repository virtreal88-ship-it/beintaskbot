const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const initial=()=>{
  const f=window.taskFlowFixture,base=window.fetch;
  const metadata={
    product:'Native inventory <img onerror=alert(1)>',business_type:'Retail',contact_request:'callback',
    phone:'+994501230987',phone_state:'customer_supplied'
  };
  const route={provider:'instagram',channel_id:'test-source',conversation_id:'test-dialog'};
  window.salesFixture={metadata,route,context:false,linkedAllowed:true};
  window.fetch=async(input,options)=>{
    const res=await base(input,options),url=new URL(input,location.href);
    const {metadata,route,context,linkedAllowed}=window.salesFixture;
    if(!res.ok)return res;
    if(url.searchParams.get('linked_kind')==='dialog')return new Response(JSON.stringify(linkedAllowed?
      {success:true,document:{kind:'dialog',messages:[{body:'Allowed source context'}]}}:
      {success:false,error:'Forbidden'}),{status:linkedAllowed?200:403,headers:{'Content-Type':'application/json'}});
    const scoped=url.searchParams.has('linked_from')&&url.pathname.endsWith('/'+f.task);
    if(!scoped&&!(url.searchParams.get('source')==='native'&&url.searchParams.get('task_id')===f.task))return res;
    const data=await res.json();
    data.task={...data.task,...(metadata?{sales_handoff:metadata}:{}),...(context?{related_dialog:route,ordinary_dialog_read:false}:{})};
    return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
  };
};
(async()=>{
  const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE_PATH?{executablePath:process.env.CHROMIUM_EXECUTABLE_PATH}:{}),args:['--no-sandbox']});
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:900}});
      await page.addInitScript({content:'('+installFixture.toString()+')({});('+initial.toString()+')();'});
      await page.route('https://fixture.test/app**',r=>r.fulfill({contentType:'text/html',body:appHtml()}));
      await page.goto('https://fixture.test/app?view=tasks&lang=ru');
      await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('native').view);
      const section=page.locator('[data-task-sales-handoff]'),phone=section.locator('[data-task-sales-phone]'),close=page.locator('#taskFlowCard :is([data-crm-header-close],[data-task-card-close]):visible');
      const open=()=>page.evaluate(()=>window.tenantTaskFlow.open('native',window.taskFlowFixture.task,{push:false}));
      assert(!await section.count(),'list does not render sales detail fields');
      assert(await open());await section.waitFor();
      assert.match(await section.textContent(),/Retail/);
      assert.equal(await section.locator('img').count(),0,'detail treats customer text as plain text');
      assert.equal(await phone.locator('a').getAttribute('href'),'tel:+994501230987');
      assert.match(await phone.textContent(),/не подтверждён/);
      assert.equal(await page.locator('[data-task-open-dialog]').count(),0,'no source control without an authorized route');
      await close.click();
      await page.evaluate(()=>Object.assign(window.salesFixture,{context:true,metadata:{contact_request:'demo',phone:'+994501230987',phone_state:'missing'}}));
      assert(await page.evaluate(()=>window.tenantTaskFlow.openLinkedTask(window.taskFlowFixture.task,{type:'deal',id:window.taskFlowFixture.deal})));
      await section.waitFor();
      assert.match(await phone.textContent(),/Номер не указан/);
      assert.doesNotMatch(await phone.textContent(),/994/);
      assert.equal(await phone.locator('a').count(),0,'missing provenance cannot create a phone link even with inconsistent payload');
      await page.locator('[data-task-open-dialog]').click();
      await page.getByText('Allowed source context').waitFor();
      assert(await page.evaluate(()=>window.taskFlowFixture.calls.some(call=>call.url.includes('linked_kind=dialog'))));
      await close.click();
      await page.evaluate(()=>Object.assign(window.salesFixture,{context:false,metadata:{contact_request:'consultation',phone:'+994501230987',phone_state:'confirmed'}}));
      assert(await open());await section.waitFor();assert.match(await phone.textContent(),/Подтверждённый номер/);
      const box=await section.boundingBox();assert(box.x>=0&&box.x+box.width<=width+1);
      await close.click();
      await page.evaluate(()=>window.salesFixture.metadata=null);
      assert(await open());assert.equal(await section.count(),0,'ordinary and technical task details are unchanged without sales metadata');
      assert.equal(await page.evaluate(()=>window.taskFlowFixture.calls.filter(call=>call.method!=='GET'&&!call.url.includes('task-view-preferences')).length),0);
      await page.close();
    }
    console.log('PASS native task sales provenance: desktop/mobile, standard and linked detail, no link for missing phone, preserve scoped source link, old task compatibility');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
