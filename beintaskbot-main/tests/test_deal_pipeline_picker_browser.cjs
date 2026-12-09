const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
function extra(){
 if(sessionStorage.getItem('fixture-empty-catalog'))taskFlowFixture.profile.integrations=[{provider:'kommo',status:'not_connected'}];
 const base=window.fetch, state=window.pipelineFixture={writes:[],preferred:sessionStorage.getItem('fixture-pipeline')||'all'};
 window.fetch=async(url,opt={})=>{
  const u=new URL(url,location.href),p=u.pathname;
  const reply=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
  const created=JSON.parse(sessionStorage.getItem('fixture-pipeline-created')||'null');
  if(p==='/api/platform/crm/board-columns'){
   const payload=JSON.parse(opt.body);
   state.writes.push(payload);
   const stages=created?.stages||[];
   let next=created;
   if(payload.action==='create_pipeline')next={...payload,stages:[{stage_id:'first',name:payload.initial_stage}]};
   if(payload.action==='rename_pipeline')next={...created,name:payload.name};
   if(payload.action==='create_stage')next={...created,stages:[...stages,{stage_id:payload.stage_id,name:payload.name}]};
   if(payload.action==='edit_stage')next={...created,stages:stages.map(stage=>stage.stage_id===payload.stage_id?{...stage,...payload}:stage)};
   sessionStorage.setItem('fixture-pipeline-created',JSON.stringify(next));
   return reply({pipeline:{pipeline_id:next.pipeline_id,name:next.name,stages:next.stages,can_manage_columns:true}});
  }
  if(p==='/api/platform/crm/deal-view-preferences'){
   const patch=opt.body?JSON.parse(opt.body):{};
   if(patch.pipeline){state.preferred=patch.pipeline;sessionStorage.setItem('fixture-pipeline',patch.pipeline);}
   return reply({...await (await base(url,opt)).json(),pipeline:state.preferred});
  }
  if(p==='/api/platform/crm/native/deals'&&u.searchParams.has('options')&&sessionStorage.getItem('fixture-empty-catalog')){
    return reply({...await (await base(url,opt)).json(),workflows:[]});
  }
  if(p==='/api/platform/crm/native/deals'&&u.searchParams.has('options')&&created){
    const data=await (await base(url,opt)).json();
    return reply({...data,workflows:[...data.workflows,...created.stages.map(stage=>({pipeline_id:created.pipeline_id,pipeline_name:created.name,stage_id:stage.stage_id,stage_name:stage.name,color:stage.color,can_manage_columns:true}))]});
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
   if(width===390)await page.evaluate(()=>document.documentElement.dataset.appTheme='dark');
   const picker=page.getByRole('combobox',{name:'Воронка',exact:true});
   await picker.locator('option[value="native|1"]').waitFor({state:'attached'});
   assert.equal(await picker.locator('option[value="all"]').count(),1);
   assert.equal(await page.locator('#dealFeedSource option[value="all"]').count(),1);
   await picker.selectOption('native|1');
   await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.value==='native|1');
   await page.waitForFunction(()=>pipelineFixture.preferred==='native|1'&&!document.querySelector('#dealsList [data-deal-source="kommo"]'));
   const columnButton=page.getByRole('button',{name:'Столбцы',exact:true});
   const columns=page.getByRole('dialog',{name:'Столбцы',exact:true});
   const groups=columns.locator('[data-pipeline-settings-id]');
   await columnButton.click();
   await groups.first().waitFor();
   assert.equal(await groups.count(),1,'column settings follow the selected funnel');
   assert.equal(await columns.getByText('Kommo pipeline',{exact:true}).count(),0);
   assert.equal(await columns.getByText('Native pipeline',{exact:true}).count(),1);
   assert.equal(await columns.getByRole('button',{name:'Показать все',exact:true}).count(),0);
   assert.equal(await columns.getByRole('button',{name:'Сохранить',exact:true}).count(),1);
   assert.equal(await columns.getByRole('button',{name:'Отмена',exact:true}).count(),1);
   assert.equal(await columns.locator('[draggable=true]').count(),0);
   const row=groups.first().locator('[data-stage-settings-row]').first();
   assert(await row.evaluate(node=>node.querySelector('[data-stage-color-dot]').getBoundingClientRect().x>
     node.querySelector('label').getBoundingClientRect().x));
   await page.keyboard.press('Escape');
   await columns.waitFor({state:'hidden'});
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
   await page.waitForFunction(()=>document.querySelector('#dealFeedSource option[value="kommo"]').textContent.includes('без синхронизации'));
   await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.selectedOptions[0]?.textContent==='Sales CRM');
   assert.equal(await picker.locator('option[value^="kommo|"]').count(),0);
   assert.equal(await picker.locator('option:checked').textContent(),'Sales CRM');
   await picker.selectOption('all');
   const cards=page.locator('[data-deal-kanban] [data-deal-source="kommo"]');
   await cards.first().waitFor();
   assert.equal(await cards.count(),2);
   assert.equal(await page.locator('[data-deal-kanban]').count(),1);
   await page.getByRole('button',{name:'Таблица',exact:true}).click();
   await page.locator('tr[data-deal-source="kommo"]').first().waitFor();
   assert.equal(await page.locator('tr[data-deal-source="kommo"]').count(),2);
   await page.getByRole('button',{name:'Kanban',exact:true}).click();
   await cards.first().waitFor();
   const sync=await page.evaluate(async()=>{
    const previous=window.fetch, requests=[];
    window.fetch=(input,options)=>{requests.push(new URL(input,location.href));return previous(input,options);};
    document.getElementById('dealsRefresh').click();
    await new Promise(resolve=>setTimeout(resolve,100));
    return requests.some(r=>r.pathname==='/api/platform/crm/deals'&&r.searchParams.has('refresh'));
   });
   assert.equal(sync,false);
   await page.getByRole('button',{name:'Столбцы',exact:true}).click();
   assert.equal(await groups.count(),2,'All lists each available internal funnel once while disconnected');
   assert.equal(await columns.getByRole('button',{name:'Показать все',exact:true}).count(),0);
   assert.equal(await columns.getByText('Kommo pipeline',{exact:true}).count(),0);
   await page.locator('[data-pipeline-settings-id^="native-"]').getByRole('button',{name:'Настроить воронку',exact:true}).click();
   const settings=page.getByRole('dialog',{name:'Настроить воронку',exact:true});
   assert(await settings.evaluate(node=>{const box=node.getBoundingClientRect();return box.left>=0&&box.right<=innerWidth;}));
   await settings.getByRole('button',{name:'+ Добавить этап',exact:true}).click();
   await settings.getByLabel('Название этапа',{exact:true}).fill('Negotiate');
   await settings.locator('form').last().getByRole('button',{name:'Сохранить',exact:true}).click();
   await page.waitForFunction(()=>pipelineFixture.writes.some(w=>w.action==='create_stage'&&w.name==='Negotiate'));

   await page.evaluate(()=>sessionStorage.setItem('fixture-empty-catalog','1'));
   await page.reload();
   await page.locator('[data-offline-kommo-deals]').waitFor();
   await page.getByRole('button',{name:'Столбцы',exact:true}).click();
   await page.getByText('Нет активных внутренних воронок.',{exact:false}).waitFor();
   await page.close();
  }
  console.log('PASS: select, persist, create pipeline with first stage, and restore on desktop and mobile');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
