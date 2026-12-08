const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {installFixture,installDeals,html}=require('./deal_source_picker_fixture.cjs');
function removalFixture(){
  const base=window.fetch,p=taskFlowFixture.profile; p.member.role='owner';
  p.integrations=[{provider:'kommo_manual',status:'not_connected'}];
  let stages=[{stage_id:'keep',name:'Existing stage'},{stage_id:'empty',name:'Empty stage'}];
  const flow=window.stageRemovalFixture={writes:[],reject:true};
  const pipeline=()=>({pipeline_id:'own',name:'Board',can_manage_columns:true,stages});
  const response=(body,status=200)=>new Response(JSON.stringify({success:status===200,...body}),{status,headers:{'Content-Type':'application/json'}});
  window.fetch=(url,opt={})=>{
    const u=new URL(url,location.origin);
    if(u.pathname==='/api/platform/crm/deal-view-preferences')return Promise.resolve(response({source:'native',mode:'kanban',pipeline:'all',hidden_native_stages:[]}));
    if(u.pathname==='/api/platform/crm/native/deals'){
      if(u.searchParams.has('options'))return Promise.resolve(response({workflows:stages.map(s=>({pipeline_id:'own',pipeline_name:'Board',stage_id:s.stage_id,stage_name:s.name,can_manage_columns:true}))}));
      return Promise.resolve(response({deals:[{id:'10000000-0000-4000-8000-000000000101',title:'Existing deal',pipeline_id:'own',stage_id:stages.some(s=>s.stage_id==='empty')?'empty':'keep'}],next_offset:null}));
    }
    if(u.pathname==='/api/platform/crm/deals')return Promise.resolve(response({deals:[],total:0}));
    if(u.pathname==='/api/platform/crm/board-columns'&&opt.method==='POST'){
      const body=JSON.parse(opt.body);if(body.action==='preview_delete_stage'){
        return Promise.resolve(response({pipeline:{...pipeline(),deletion_preview:{stage_id:'empty',target_stage_id:'keep',target_stage_name:'Existing stage',deal_count:2,confirmation_token:'a'.repeat(64)}}}));
      }
      flow.writes.push(body);
      if(flow.reject)return Promise.resolve(response({error:'stage_delete_preview_changed'},409));
      stages=stages.filter(s=>s.stage_id!==body.stage_id);
      return Promise.resolve(response({pipeline:pipeline()}));
    }
    return base(url,opt);
  };
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  try {
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:900}});page.setDefaultTimeout(10000);
      await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+removalFixture.toString()+')();');
      await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html()}):r.abort());
      await page.goto('https://fixture.test/app?view=deals&lang=en');
      await page.getByRole('heading',{name:'Empty stage',exact:true}).waitFor();
      await page.getByRole('button',{name:'Columns',exact:true}).click();
      await page.getByRole('dialog',{name:'Columns',exact:true}).getByRole('button',{name:'Pipeline settings',exact:true}).click();
      const pipeline=page.getByRole('dialog',{name:'Pipeline settings',exact:true});
      const open=id=>pipeline.locator('[data-pipeline-stage-row][data-stage-settings-id="'+id+'"]').getByRole('button',{name:'Stage settings',exact:true}).click();
      await open('empty');
      const dlg=page.getByRole('dialog',{name:'Stage settings',exact:true});
      await dlg.getByRole('button',{name:'Delete stage',exact:true}).click();
      const confirm=page.getByRole('dialog',{name:'Delete stage: Empty stage',exact:true});
      await confirm.getByText('2 deal(s) will move to “Existing stage” in this pipeline. Deals are not deleted.',{exact:true}).waitFor();
      await confirm.getByRole('button',{name:'Cancel',exact:true}).click();
      assert.equal(await page.evaluate(()=>stageRemovalFixture.writes.length),0);
      await dlg.getByRole('button',{name:'Delete stage',exact:true}).click();
      await confirm.getByRole('button',{name:'Move and delete',exact:true}).click();
      await confirm.getByRole('alert').getByText('The deals or the stage order changed. Check again.').waitFor();
      assert.equal(await confirm.getByRole('button',{name:'Move and delete',exact:true}).count(),0);
      await page.evaluate(()=>stageRemovalFixture.reject=false);
      await confirm.getByRole('button',{name:'Check again',exact:true}).click();
      await confirm.getByRole('button',{name:'Move and delete',exact:true}).click();
      await confirm.waitFor({state:'hidden'});
      await page.locator('[data-stage-settings-row][data-stage-settings-id="empty"]').waitFor({state:'detached'});
      assert.deepEqual(await page.evaluate(()=>stageRemovalFixture.writes),Array(2).fill({source:'native',pipeline_id:'own',action:'delete_stage',stage_id:'empty',confirmation_token:'a'.repeat(64),confirm_move:true}));
      await open('keep');
      await dlg.waitFor();
      assert.equal(await dlg.getByRole('button',{name:'Delete stage',exact:true}).count(),0);
      await page.locator('[data-native-stage="keep"]').getByText('Existing deal',{exact:true}).waitFor();
      assert.equal(await page.getByText('Existing deal',{exact:true}).count(),1);
      await page.close();
    }
    console.log('PASS stage deletion cancel, refusal, confirmation, final-stage protection and existing deal');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
