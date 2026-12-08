const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {installFixture,installDeals,html}=require('./deal_source_picker_fixture.cjs');
function layoutFixture(){
 const f=window.taskFlowFixture,base=window.fetch;
 f.profile.member.role='manager';
 f.profile.integrations=[{provider:'kommo_manual',status:'not_connected'}];
 let stages=[{stage_id:'a',name:'First stage'},{stage_id:'b',name:'Second stage'}];
 const changes=window.stageChanges=[];
 const ok=x=>new Response(JSON.stringify({success:true,...x}),{headers:{'Content-Type':'application/json'}});
 window.fetch=(url,opt={})=>{
  const u=new URL(url,location.origin);
  if(u.pathname.endsWith('/deal-view-preferences'))return Promise.resolve(ok({source:'native',mode:'kanban',pipeline:'all',hidden_native_stages:[]}));
  if(u.pathname==='/api/platform/crm/native/deals')return Promise.resolve(ok(u.searchParams.has('options')?{workflows:stages.map(s=>({pipeline_id:'own',pipeline_name:'Internal',stage_id:s.stage_id,stage_name:s.name,can_manage_columns:false,can_edit_stage_layout:true}))}:{deals:[],next_offset:null}));
  if(u.pathname==='/api/platform/crm/deals')return Promise.resolve(ok({deals:[],total:0}));
  if(u.pathname==='/api/platform/crm/board-columns'&&opt.method==='POST'){
   const c=JSON.parse(opt.body);changes.push(c);
   if(c.action==='edit_stage')stages=stages.map(s=>s.stage_id===c.stage_id?{...s,name:c.name}:s);
   else if(c.action==='move_stage'){const from=stages.findIndex(s=>s.stage_id===c.stage_id);const moved=stages.splice(from,1)[0];const i=stages.findIndex(s=>s.stage_id===c.anchor_id);stages.splice(i+(c.position==='after'?1:0),0,moved);}
   return Promise.resolve(ok({pipeline:{pipeline_id:'own',name:'Internal',can_manage_columns:false,stages:stages.map(s=>({...s,can_edit_stage_layout:true}))}}));
  }
  return base(url,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:940}});page.setDefaultTimeout(9000);
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+layoutFixture.toString()+')();');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html()}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=en');
  await page.getByRole('button',{name:'Columns',exact:true}).click();
  const outer=page.getByRole('dialog',{name:'Columns',exact:true});
  assert.equal(await outer.locator('[draggable=true]').count(),0);
  assert.equal(await outer.getByRole('button',{name:'Stage settings',exact:true}).count(),0);
  await outer.getByRole('button',{name:'Pipeline settings',exact:true}).click();
  const dialog=page.getByRole('dialog',{name:'Pipeline settings',exact:true});
  const stage=id=>dialog.locator('[data-pipeline-stage-row][data-stage-settings-id="'+id+'"]');
  assert.equal(await dialog.getByRole('button',{name:'Stage settings',exact:true}).count(),0);
  assert.equal(await dialog.getByRole('textbox',{name:'Pipeline name',exact:true}).count(),0);
  assert.equal(await dialog.getByRole('button',{name:'Delete stage',exact:true}).count(),0);
  await stage('a').getByRole('textbox',{name:'Stage name: First stage',exact:true}).fill('Renamed stage');
  assert.deepEqual(await page.evaluate(()=>stageChanges),[]);
  await stage('a').getByRole('button',{name:'Save',exact:true}).click();
  await stage('a').getByRole('textbox',{name:'Stage name: Renamed stage',exact:true}).waitFor();
  await stage('b').getByRole('button',{name:'Drag stage',exact:true}).dragTo(stage('a'),{targetPosition:{x:4,y:3}});
  await page.waitForFunction(()=>stageChanges.length===2);
  assert.deepEqual(await page.evaluate(()=>stageChanges),[
   {source:'native',pipeline_id:'own',action:'edit_stage',stage_id:'a',name:'Renamed stage'},
   {source:'native',pipeline_id:'own',action:'move_stage',stage_id:'b',anchor_id:'a',position:'before'}
  ]);
  assert.equal(await dialog.locator('[data-pipeline-stage-row]').first().getAttribute('data-stage-settings-id'),'b');
  console.log('PASS employee can rename and physically drag stages without color or removal controls');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
