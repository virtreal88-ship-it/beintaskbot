const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
function extra(){
 const base=window.fetch, state=window.pipelineFixture={writes:[],preferred:sessionStorage.getItem('fixture-pipeline')||'all'};
 window.fetch=async(url,opt={})=>{
  const u=new URL(url,location.href),p=u.pathname;
  const reply=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
  const created=JSON.parse(sessionStorage.getItem('fixture-pipeline-created')||'null');
  if(p==='/api/platform/crm/board-columns'){
   const payload=JSON.parse(opt.body);
   state.writes.push(payload);
   sessionStorage.setItem('fixture-pipeline-created',JSON.stringify(payload));
   return reply({pipeline:{pipeline_id:payload.pipeline_id}});
  }
  if(p==='/api/platform/crm/deal-view-preferences'){
   const patch=opt.body?JSON.parse(opt.body):{};
   if(patch.pipeline){state.preferred=patch.pipeline;sessionStorage.setItem('fixture-pipeline',patch.pipeline);}
   return reply({...await (await base(url,opt)).json(),pipeline:state.preferred});
  }
  if(p==='/api/platform/crm/native/deals'&&u.searchParams.has('options')&&created){
    const data=await (await base(url,opt)).json();
    return reply({...data,workflows:[...data.workflows,{pipeline_id:created.pipeline_id,pipeline_name:created.name,stage_id:'first',stage_name:created.initial_stage,can_manage_columns:true}]});
  }
  return base(url,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:900}});
   await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+extra.toString()+')()');
   await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html()}):r.abort());
   await page.goto('https://fixture.test/app?view=deals&lang=ru');
   const picker=page.getByRole('combobox',{name:'Воронка',exact:true});
   await picker.locator('option[value="native|1"]').waitFor({state:'attached'});
   await picker.selectOption('native|1');
   await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.value==='native|1');
   assert.equal(await page.locator('#dealsList [data-deal-source="kommo"]').count(),0);
   await page.reload();
   await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.value==='native|1');
   await page.getByRole('button',{name:'Создать воронку',exact:true}).click();
   const dialog=page.getByRole('dialog',{name:'Создать воронку',exact:true});
   await dialog.getByLabel('Название воронки').fill('Sales CRM');
   await dialog.getByLabel('Первый этап').fill('Intake CRM');
   await dialog.getByRole('button',{name:'Создать',exact:true}).click();
   const selected=await page.waitForFunction(()=>pipelineFixture.preferred.startsWith('native|native-'));
   assert.equal(await selected.jsonValue(),true);
   const writes=await page.evaluate(()=>pipelineFixture.writes);
   assert.equal(writes.length,1);
   assert.equal(writes[0].initial_stage,'Intake CRM');
   await picker.locator('option:checked').getByText('Sales CRM').waitFor({state:'attached'});
   await page.reload();
   await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.selectedOptions[0]?.textContent==='Sales CRM');
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await page.evaluate(async()=>{
    taskFlowFixture.profile.integrations=[{provider:'kommo',status:'awaiting_oauth'}];
    tenantRequestCoordinator.reset();
    await tenantReloadProfile();
   });
   await page.waitForFunction(()=>document.querySelector('#dealFeedSource option[value="kommo"]').hidden);
   assert.equal(await picker.locator('option[value^="kommo|"]').count(),0);
   assert.equal(await page.locator('#dealsList [data-deal-source="kommo"]').count(),0);
   assert.equal(await picker.locator('option:checked').textContent(),'Sales CRM');
   await page.close();
  }
  console.log('PASS: select, persist, create pipeline with first stage, and restore on desktop and mobile');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
