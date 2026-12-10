const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
function detached(){
 const f=taskFlowFixture;
 f.flags[1].complete=false;f.flags[1].local_completion=true;
 f.profile.integrations=[];
 f.kommo.splice(0,1,{...f.kommo[0],id:'301',kommo_task_id:'301',kommo_lead_id:'410071',
   deal_readable:true,offline_edit_revision:'b'.repeat(64),offline_completion_revision:'a'.repeat(64)});
 f.kommo.push({...f.kommo[0],id:'302',kommo_task_id:'302',offline_completion_revision:undefined});
 const base=fetch;
 window.fetch=async(input,options={})=>{
  const route=new URL(input,location.href);
  if(route.pathname==='/api/platform/crm/tasks/deal-binding'&&route.searchParams.get('linked_deal_stage')==='1'){
   const id=route.searchParams.get('task_id');
   return new Response(JSON.stringify({success:true,deal_stage:id==='301'?{
    deal_source:'kommo',deal_id:'410071',pipeline_id:'local',stage_id:'one',stage_name:'Incoming',
    updated_at:'d'.repeat(64),can_move:f.kommo[0].status==='open',
    stages:[{stage_id:'one',name:'Incoming'},{stage_id:'two',name:'Qualified'}]
   }:null}));
  }
  if(route.pathname!=='/api/platform/crm/tasks/complete')return base(input,options);
  const body=JSON.parse(options.body);
  f.completion={query:route.search,body};
  if(body.task_id!==301||body.retained_revision!=='a'.repeat(64))return new Response(JSON.stringify({success:false,error:'task_forbidden'}),{status:403});
  Object.assign(f.kommo[0],{status:'completed',completed:true,offline_edit_revision:undefined,offline_completion_revision:undefined});
  const stage=body.linked_deal_stage;
  return new Response(JSON.stringify({success:true,completed:true,task_id:301,local_only:true,
    ...(stage?{deal_stage_change:{deal_id:stage.deal_id,pipeline_id:stage.pipeline_id,stage_id:stage.stage_id}}:{})}));
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const [width,height] of [[390,620],[1024,600],[1366,720],[1440,900]]){
  const page=await browser.newPage({viewport:{width,height}});page.setDefaultTimeout(9000);
  await page.addInitScript('('+installFixture.toString()+')({manager:true,taskSource:"kommo"});('+detached.toString()+')()');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:appHtml()}):r.abort());
  await page.goto('https://fixture.test/app?view=tasks&lang=ru');
  await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('kommo').view);
  await page.evaluate(()=>{
   const button=document.createElement('button');document.body.append(button);
   window.fromDeal=id=>window.tenantTaskFlow.openFromDeal('kommo',id,{current:()=>true,button,dealSource:'kommo',dealId:'410071'});
   return fromDeal('302');
  });
  assert.equal(await page.locator('#taskFlowCard [data-task-complete]').count(),0);
  await page.evaluate(()=>fromDeal('301'));
  const stage=page.locator('[data-task-linked-deal-stage] select');
  await stage.waitFor();assert.equal(await stage.inputValue(),'one');
  const finish=page.locator('#taskFlowCard [data-task-complete]');
  const visibleAtOpen=()=>finish.evaluate(button=>{
   const r=button.getBoundingClientRect(),body=document.getElementById('taskFlowCardBody'),b=body.getBoundingClientRect();
   const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
   return r.top>=b.top&&r.bottom<=Math.min(innerHeight,b.bottom)+1&&button.contains(hit);
  });
  assert.equal(await visibleAtOpen(),true,'completion must be fully visible and clickable without scrolling at '+width+'x'+height);
  if(height<810){
   const editor=page.locator('#kommoTaskText');
   await editor.evaluate(e=>e.style.height='350px');
   assert.equal(await visibleAtOpen(),true,'growing the description must not hide the completion action');
   await editor.evaluate(e=>e.style.removeProperty('height'));
  }
  await finish.click();
  const completionStage=page.locator('#completeDealStage select');
  await completionStage.waitFor();assert.equal(await completionStage.inputValue(),'one');
  await completionStage.selectOption('two');
  assert.equal(await page.evaluate(()=>taskFlowFixture.completion??null),null);
  await page.locator('#completeCancel').click();
  await finish.waitFor();
  await finish.click();
  assert.equal(await completionStage.inputValue(),'one','cancel leaves the stage unchanged');
  await completionStage.selectOption('two');
  await page.locator('#completeText').fill('Only local CRM');
  await page.locator('#completeSubmit').click();
  await page.locator('#taskFlowCard.show').waitFor();
  await page.waitForFunction(()=>taskFlowFixture.kommo[0].status==='completed'&&!document.querySelector('#taskFlowCard [data-task-complete]'));
  const captured=await page.evaluate(()=>taskFlowFixture.completion);
  assert.match(captured.query,/expected_user_id=11/);
  assert.equal(captured.body.result_text,'Only local CRM');
  assert.deepEqual(captured.body.linked_deal_stage,{deal_source:'kommo',deal_id:'410071',
    pipeline_id:'local',stage_id:'two',expected_updated_at:'d'.repeat(64)});
  await page.close();
 }console.log('PASS detached manager completion uses per-task proof and local-only receipt, with no legacy grant');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
