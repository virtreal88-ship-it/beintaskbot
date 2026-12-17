const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');

function funnelScope(granted){
 const f=window.taskFlowFixture;
 f.profile.member.role='manager';
 const original=window.fetch;
 const state=window.funnelScopeFixture={writes:[],chosen:sessionStorage.getItem('scope-pipeline')||'all'};
 const row=(pipeline_id,pipeline_name,stage_id,stage_name,editable)=>({pipeline_id,pipeline_name,stage_id,stage_name,
   can_manage_columns:false,can_edit_native_pipeline:editable,can_edit_stage_layout:editable,can_place_kommo:editable});
 const stages=[row('1','Sales','10','New',granted),row('1','Sales','11','Native qualified',granted),
   row('2','Other','20','Outside',false),
   {...row('2','Other','other-lost','Other Lost',false),system_final:true,outcome:'lost'},
   {...row('2','Other','other-won','Other Won',false),system_final:true,outcome:'won'}];
 const own={id:'10000000-0000-4000-8000-000000000105',title:'Own deal outside catalog',pipeline_id:'9',stage_id:'90',stage_name:'Own stage'};
 const native={id:'10000000-0000-4000-8000-000000000101',title:'Native scoped',pipeline_id:'1',stage_id:'10',stage_name:'New',
   pipeline_name:'Sales',actions:{view:true,update:true},updated_at:'2026-12-08T10:01:00Z'};
 const other={id:'10000000-0000-4000-8000-000000000102',title:'Other native',pipeline_id:'2',stage_id:'20',stage_name:'Outside',
   pipeline_name:'Other',actions:{view:true,update:true},updated_at:'2026-12-08T10:01:00Z'};
 const leads=[
   {kommo_lead_id:1,pipeline_id:1,status_id:10,name:'Unplaced legacy',pipeline_name:'Sales',stage_name:'New'},
   {kommo_lead_id:2,pipeline_id:1,status_id:10,name:'Moved legacy',pipeline_name:'Sales',stage_name:'New',
    native_placement:{pipeline_id:'1',stage_id:'11',pipeline_name:'Sales',stage_name:'Native qualified'}}];
 const result=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
 window.fetch=async(url,options={})=>{
   const query=new URL(url,location.href),p=query.pathname,body=options.body?JSON.parse(options.body):null;
   if(p==='/api/platform/crm/deal-view-preferences'){
     if(body?.pipeline){state.chosen=body.pipeline;sessionStorage.setItem('scope-pipeline',state.chosen);}
     return result({...await (await original(url,options)).json(),pipeline:state.chosen,stage_key:''});
   }
   if(p==='/api/platform/crm/native/deals'){
     if(query.searchParams.has('options'))return result({workflows:stages,can_create_native_pipeline:granted,members:[]});
     return result({deals:[native,other,own]});
   }
   if(p==='/api/platform/crm/native/deals/'+native.id)return result({deal:native});
   if(p==='/api/platform/crm/native/deals/'+other.id)return result({deal:other});
   if(p==='/api/platform/crm/deals')return result({deals:leads,total:leads.length});
   if(p==='/api/platform/crm/deal-board-preferences')return result({catalog:[{pipeline_id:1,name:'Sales',stages:[
      {stage_id:10,name:'New'},{stage_id:12,name:'Legacy only'}]}],hidden_stage_keys:[]});
   if(p==='/api/platform/crm/board-columns'){state.writes.push(body);return result({pipeline:{pipeline_id:body.pipeline_id,name:body.name,stages:[]}});}
   return original(url,options);
 };
}

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const [width,granted] of [[390,true],[1440,false]]){
   const page=await browser.newPage({viewport:{width,height:900}});
   await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+funnelScope.toString()+')('+granted+')');
   await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',
    body:html(['tenant-kommo-deal-card.js','tenant-task-flow.js','tenant-deal-dialogue.js'])}):r.abort());
   await page.goto('https://fixture.test/app?view=deals&lang=ru');
   const picker=page.getByRole('combobox',{name:'Воронка',exact:true}), list=page.locator('#dealsList');
   await list.getByText('Own deal outside catalog',{exact:true}).waitFor();
   assert.equal(await picker.locator('option[value="native|1"],option[value="kommo|1"]').count(),2,'matching names do not merge selector values');
   assert.equal(await picker.locator('option[value="native|9"]').count(),0,'one own deal is not a workflow grant');
   assert.equal(await page.getByRole('button',{name:'Создать воронку',exact:true}).count(),Number(granted));
   await picker.selectOption('native|1');
   await page.waitForFunction(()=>funnelScopeFixture.chosen==='native|1'&&!document.querySelector('#dealsList [data-kommo-stage-key]'));
   await list.getByText('Moved legacy',{exact:true}).waitFor();
   assert.equal(await list.getByText('Unplaced legacy',{exact:true}).count(),0);
   assert.equal(await list.getByText('Outside',{exact:true}).count(),0);
   assert.equal(await list.getByText('Own deal outside catalog',{exact:true}).count(),0);
   const settings=page.getByRole('dialog',{name:'Столбцы',exact:true});
   await page.getByRole('button',{name:'Столбцы',exact:true}).click();
   assert.equal(await settings.locator('[data-pipeline-settings-id]').count(),1);
   assert.equal(await settings.getByText('Legacy only',{exact:true}).count(),0);
   assert.equal(await settings.getByText('Native qualified',{exact:true}).count(),1);
   const edit=settings.getByRole('button',{name:'Настроить воронку',exact:true});
   assert.equal(await edit.count(),Number(granted));
   if(granted){
    await edit.click();
    const layout=page.getByRole('dialog',{name:'Настроить воронку',exact:true});
    await layout.getByRole('button',{name:'+ Добавить этап',exact:true}).waitFor();
    await layout.getByRole('button',{name:'Настроить этап',exact:true}).first().click();
    const stageSettings=page.getByRole('dialog',{name:'Настроить этап',exact:true});
    await stageSettings.getByLabel('Цвет колонки').waitFor();
    assert.equal(await stageSettings.getByRole('button',{name:'Удалить этап',exact:true}).count(),0);
    await page.keyboard.press('Escape');
    await stageSettings.waitFor({state:'hidden'});
    await page.keyboard.press('Escape');
    await layout.waitFor({state:'hidden'});
   }
   await page.keyboard.press('Escape');
   await settings.waitFor({state:'hidden'});
   await page.getByRole('button',{name:'Таблица',exact:true}).click();
   await list.locator('tr[data-deal-source=kommo]').getByText('Moved legacy',{exact:true}).waitFor();
   assert.equal(await list.getByText('Unplaced legacy',{exact:true}).count(),0);
   const openDirect=id=>page.evaluate(id=>{
     const link=document.createElement('button');
     link.dataset.nativeOpen='deal:'+id;document.body.append(link);link.click();link.remove();
   },id);
   await openDirect('10000000-0000-4000-8000-000000000101');
   const card=page.locator('#nativeEntityCard');
   const trigger=card.getByRole('button',{name:'Воронка и этап',exact:true});
   await card.locator('.deal-stage-combined-value').waitFor({state:'attached'});
   if(!(await trigger.isVisible()))await card.getByRole('tab',{name:'Данные',exact:true}).click();
   await trigger.click();
   assert.equal(await card.getByRole('option',{name:'Native qualified',exact:true}).count(),1);
   assert.equal(await card.getByRole('option',{name:'Outside',exact:true}).count(),0);
   await page.keyboard.press('Escape');
   await openDirect('10000000-0000-4000-8000-000000000102');
   await card.locator('.deal-stage-combined-value').waitFor({state:'attached'});
   if(!(await trigger.isVisible()))await card.getByRole('tab',{name:'Данные',exact:true}).click();
   assert.match(await card.locator('.deal-stage-combined-value').innerText(),/Outside/u,'direct card displays its real current stage');
   await trigger.click();
   assert.equal(await card.getByRole('option',{name:'Outside',exact:true}).count(),0,'no ordinary out-of-funnel target on directly opened deal');
   assert.deepEqual((await card.locator('.deal-stage-menu-group button').allTextContents()).slice(-2),['Успешная сделка✓','Закрыто — отменилось✓'],'direct deal still exposes its own authorized typed finals');
   await page.evaluate(()=>{
     sessionStorage.removeItem('crm:open-deal-card:v1');
     sessionStorage.setItem('scope-pipeline','native|missing');
   });
   await page.reload();
   await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.value==='native|missing');
   assert.equal(await list.locator('[data-deal-source]').count(),0,'invalid explicit funnel must not fall through to all');
   await page.close();
  }
 }finally{await browser.close();}
 console.log('PASS: exact accessible pipeline across board, list, stage settings and card; staff capabilities; retained placement and invalid/restore');
})().catch(error=>{console.error(error);process.exitCode=1});
