const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');

async function checkOfflineCards(browser,mode,width){
 const page=await browser.newPage({viewport:{width,height:900}});
 try {
  await page.setContent('<html lang="az"><body><div id="dealsList"></div></body></html>');
  await page.evaluate(()=>{window.tenantViewDemand={watch(){}};window.opens=[];window.moves=0;});
  await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});
  await page.evaluate(mode=>{
   const placement={pipeline_id:'staff',stage_id:'review',pipeline_name:'Satış',stage_name:'Yoxlama'};
   const rows=[{kommo_lead_id:55,name:'Retained deal',pipeline_id:'10',status_id:'100',native_placement:placement,native_placement_revision:'a'.repeat(64)}];
   tenantChakraCRM.renderDealFeed(rows,(source,id)=>opens.push([source,id]),{
    sources:['kommo','native'],mode,offlineKommo:true,nativeRows:[],nativeWorkflows:[{...placement,can_place_kommo:true}],nativeHiddenStages:[],
    onKommoPlacement:()=>moves++ // simulate server data still supplied during a mixed-asset rollout
   });
  },mode);
  const title=page.getByText('Retained deal',{exact:true});
  await title.waitFor();
  assert.equal(await page.getByRole('combobox',{name:'Daxili mərhələ'}).count(),0,'no extra stage picker on an external card');
  assert.equal(await page.getByRole('button',{name:'CRM daxilində köçür'}).count(),0,'no duplicate move button');
  await title.click();
  assert.deepEqual(await page.evaluate(()=>opens),[['kommo','55']],'the same retained deal still opens');
  assert.equal(await page.evaluate(()=>moves),0);
 }finally{await page.close();}
}
async function checkColumnSettings(browser,source){
 const page=await browser.newPage({viewport:{width:1440,height:900}});
 const native=source==='native';
 try{
  await page.setContent('<html lang="en"><body><div id="dealsList"></div><div id="nativeDealsList"></div></body></html>');
  await page.evaluate(({native})=>{
   window.tenantProfileSnapshot={member:{tenant_id:'workspace',telegram_id:11,role:'owner',active:true}};
   window.tenantViewDemand={watch(){}};
   const base=[{pipeline_id:'10',name:'Original pipeline',can_manage_columns:true,stages:[
     {stage_id:'100',name:'New',color:'#345678'},{stage_id:'101',name:'Review'},{stage_id:'102',name:'Done'}]},
     {pipeline_id:'20',name:'Unrelated pipeline',can_manage_columns:true,stages:[{stage_id:'200',name:'Other'}]}];
   window.writes=[];
   let catalog=structuredClone(base);
   window.fetch=async(url,options={})=>{
    if(options.method==='POST'){
     const payload=JSON.parse(options.body);
     writes.push({url,payload});
     if(!url.startsWith('/api/platform/crm/board-columns?'))throw Error('Unexpected write');
     const idx=catalog.findIndex(p=>p.pipeline_id===payload.pipeline_id);
     let pipeline=catalog[idx];
     if(payload.action==='edit_stage'){
      const stage=pipeline.stages.find(s=>s.stage_id===payload.stage_id);
      if('name' in payload)stage.name=payload.name;
      if('color' in payload){stage.color=payload.color;stage.has_color_override=!!payload.color;}
     }else if(payload.action==='rename_pipeline')pipeline.name=payload.name;
     else if(payload.action==='move_stage'){
      const column=pipeline.stages.splice(pipeline.stages.findIndex(s=>s.stage_id===payload.stage_id),1)[0];
      const index=pipeline.stages.findIndex(s=>s.stage_id===payload.anchor_id);
      pipeline.stages.splice(index+(payload.position==='after'),0,column);
     }else if(payload.action==='reset')pipeline=catalog[idx]=structuredClone(base[idx]);
     pipeline.has_column_overrides=payload.action!=='reset';
     return {ok:true,json:async()=>({success:true,pipeline:structuredClone(pipeline)})};
    }
    return {ok:true,json:async()=>({success:true,catalog:structuredClone(catalog),hidden_stage_keys:[]})};
   };
   window.renderBoard=()=>{
    if(native){
     const workflows=catalog.flatMap(p=>p.stages.map(s=>({pipeline_id:p.pipeline_id,pipeline_name:p.name,stage_id:s.stage_id,
       stage_name:s.name,color:s.color,can_manage_columns:true})));
     tenantChakraCRM.renderDealFeed([],()=>{},{
      sources:['native'],mode:'kanban',nativeRows:[{id:'kept',title:'Same deal',pipeline_id:'10',stage_id:'100'}],
      nativeWorkflows:workflows,nativeHiddenStages:[],onNativeStageVisibility:async()=>true,onNativeColumnsSaved:()=>renderBoard()});
    }else{
     tenantChakraCRM.renderDeals('dealsList',[{kommo_lead_id:55,name:'Same deal',pipeline_id:'10',status_id:'100'}],false,()=>{});
    }
   };
  },{native});
  await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});
  await page.evaluate(()=>renderBoard());
  const column=stage=>page.locator(native?`[data-native-stage="${stage}"]`:`[data-kommo-stage-key="${stage==='200'?'20':'10'}:${stage}"]`);
  assert.equal(await column('100').getByRole('button',{name:'Stage settings'}).count(),0,'stage tools are not on the board');
  await page.getByRole('button',{name:'Columns',exact:true}).click();
  const panel=page.getByRole('dialog',{name:'Columns',exact:true});
  assert.equal(await panel.locator('[draggable=true]').count(),0);
  const pipelineSettings=panel.locator('[data-pipeline-settings-id="10"]').getByRole('button',{name:'Pipeline settings'});
  await pipelineSettings.click();
  const pipelineDialog=page.getByRole('dialog',{name:'Pipeline settings'});
  const settingsRow=stage=>pipelineDialog.locator('[data-pipeline-stage-row][data-stage-settings-id="'+stage+'"]');
  const name=settingsRow('100').getByRole('textbox');
  await name.fill('Renamed column');
  await settingsRow('100').getByRole('button',{name:'Save'}).click();
  await settingsRow('100').getByRole('textbox',{name:'Stage name: Renamed column'}).waitFor();
  const settings=settingsRow('100').getByRole('button',{name:'Stage settings'});
  assert(await settingsRow('100').evaluate(row=>row.querySelector('[data-stage-color-dot]').getBoundingClientRect().x>
    row.querySelector('input').getBoundingClientRect().x));
  await settings.click();
  const dialog=page.getByRole('dialog',{name:'Stage settings'});
  const automatic=dialog.getByLabel('Default color');
  if(await automatic.isChecked())await automatic.uncheck();
  await dialog.getByLabel('Column color',{exact:true}).fill('#112233');
  await dialog.getByLabel('Column color').locator('xpath=ancestor::form').getByRole('button',{name:'Save'}).click();
  await dialog.waitFor({state:'hidden'});
  assert.match(await column('100').locator('[data-deal-stage-header]').innerText(),/Renamed column/);
  assert.equal(await column('100').locator('[data-deal-stage-header]').evaluate(n=>getComputedStyle(n).borderBottomColor),'rgb(17, 34, 51)');
  await pipelineDialog.getByLabel('Pipeline name').fill('Renamed pipeline');
  await pipelineDialog.getByLabel('Pipeline name').locator('xpath=ancestor::form').getByRole('button',{name:'Save'}).click();
  await page.waitForFunction(()=>document.querySelector('[data-pipeline-settings-id="10"]')?.textContent.includes('Renamed pipeline'));
  assert.match(await column('101').locator('[data-deal-stage-header]').innerText(),/Renamed pipeline/);

  const handle=settingsRow('100').getByRole('button',{name:'Drag stage'});
  const transfer=await page.evaluateHandle(()=>new DataTransfer());
  await handle.dispatchEvent('dragstart',{dataTransfer:transfer});
  await settingsRow('101').locator('xpath=self::*[@data-column-drop-target]').waitFor();
  const unrelated=page.locator('[data-stage-settings-row][data-stage-settings-id="200"]');
  assert.equal(await unrelated.getAttribute('data-column-drop-target'),null);
  await unrelated.dispatchEvent('drop',{dataTransfer:transfer});
  assert.equal(await page.evaluate(()=>writes.length),3);
  await handle.dispatchEvent('dragstart',{dataTransfer:transfer});
  const anchor=await settingsRow('101').boundingBox();
  await settingsRow('101').dispatchEvent('drop',{dataTransfer:transfer,clientY:anchor.y+anchor.height-3});
  const stageIds=()=>page.locator(native?'[data-native-stage]':'[data-kommo-stage-key]').evaluateAll(nodes=>
   nodes.map(n=>n.dataset.nativeStage||n.dataset.kommoStageKey.split(':')[1]));
  await page.waitForFunction(({native})=>document.querySelector(native?'[data-native-stage]':'[data-kommo-stage-key]')
   ?.getAttribute(native?'data-native-stage':'data-kommo-stage-key')===(native?'101':'10:101'),{native});
  assert.deepEqual(await stageIds(),['101','100','102','200']);
  assert.match(await column('100').innerText(),/Same deal/);
  assert.equal(await column('101').getByText('Same deal',{exact:true}).count(),0);
  const commands=await page.evaluate(()=>writes);
  assert.equal(commands.length,4);
  assert.deepEqual(commands[3].payload,{source,pipeline_id:'10',action:'move_stage',stage_id:'100',anchor_id:'101',position:'after'});
  assert(commands.every(({url})=>url.includes('/board-columns?expected_tenant_id=workspace&expected_user_id=11')));
  if(!native){
   await pipelineDialog.getByRole('button',{name:'Restore pipeline settings from Kommo'}).click();
   await pipelineDialog.waitFor({state:'hidden'});
   assert.deepEqual(await stageIds(),['100','101','102','200']);
   assert.match(await column('100').innerText(),/Original pipeline/);
  }
 }finally{await page.close();}
}
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{for(const width of [390,1440]){
 const page=await browser.newPage({viewport:{width,height:900}});await page.setContent('<html lang="en"><body><div id="nativeDealsList"></div></body></html>');await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});
 await page.evaluate(()=>{window.calls=[];window.settings={tenantId:'a',userId:7,canUpdate:true,workflows:[{pipeline_id:'p',stage_id:'a',stage_name:'New'},{pipeline_id:'p',stage_id:'b',stage_name:'Done'},{pipeline_id:'q',stage_id:'c',stage_name:'Other'}],onMove:async(row,stage)=>{calls.push({id:row.id,stage});if(window.fail)throw Error('Rejected');return {...row,stage_id:stage,updated_at:'2026-11-15T00:00:00Z'};}};window.row={id:'1',title:'Client deal',pipeline_id:'p',stage_id:'a',updated_at:'2026-11-14T00:00:00Z',actions:{update:true}};tenantChakraCRM.renderNativeDeals([row],settings);});
 const select=page.getByRole('combobox');await select.waitFor();assert.equal(await select.locator('option').count(),2);
 await select.selectOption('b');await page.waitForFunction(()=>calls.length===1);await page.locator('[data-native-stage="b"] [data-native-deal-card]').waitFor();
 await page.evaluate(()=>window.fail=true);await select.selectOption('a');await page.getByRole('alert').waitFor();assert.equal(await select.inputValue(),'b');
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{}})));assert.equal(await page.locator('[data-native-deal-card]').count(),0);await page.close();
 } console.log('PASS native stage board scoped targets, keyboard, rollback and identity clear');
 for(const source of ['native','kommo'])await checkColumnSettings(browser,source);
 for(const width of [390,1440])for(const mode of ['kanban','table'])await checkOfflineCards(browser,mode,width);
 console.log('PASS retained deals remain openable with no duplicate placement block in Kanban or list');
 console.log('PASS column names, colors, drag scoping and Kommo reset; no deal mutations');
 }finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
