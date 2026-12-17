// Synthetic full PWA, current board + detail and canonical CAS response.
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {installFixture,installDeals,html}=require('./deal_source_picker_fixture.cjs');
function terminalFixture(exact=false, mirror=false, finalsOnly=false, onDemand=false){
 const base=window.fetch;
 const closure={
   working:{stage_name:'Working'},namesake:{stage_name:'Успешная сделка'},
   failure:{stage_name:'Generic Lost Name',system_final:true,outcome:'lost',can_rename_stage:false,name_customized:false},
   success:{stage_name:'Generic Won Name',system_final:true,outcome:'won',can_rename_stage:true,can_color_stage:true,name_customized:false},
 };
 if(exact){closure.working.stage_name='Yeni';closure.namesake.stage_name='Danışıqlar';closure.discussion={stage_name:'Müzakirə'};}
 const workflows=Object.entries(closure).map(([stage_id,stage])=>({pipeline_id:'1',pipeline_name:'Fixture pipeline',
   stage_id,color:stage_id==='working'?(exact?'#72c5ec':'#455566'):stage_id==='success'?'#45a775':stage_id==='failure'?'#d86771':null,can_manage_columns:true,can_edit_stage_layout:!stage.system_final,...stage}));
 if(mirror)workflows.push({pipeline_id:'2',pipeline_name:'Other pipeline',stage_id:'other',stage_name:'Other stage'});
 if(finalsOnly)workflows.splice(0,workflows.length,...workflows.filter(row=>row.system_final));
 const make=(n,title,stage)=>({id:'10000000-0000-4000-8000-00000000010'+n,title,pipeline_id:'1',pipeline_name:'Fixture pipeline',
   stage_id:stage,stage_name:closure[stage].stage_name,closure_outcome:closure[stage].outcome||null,
   closed_at:closure[stage].outcome?'2026-12-01T10:00:00Z':null,updated_at:'2026-12-01T10:00:00Z',
   actions:{view:true,update:true},description:'Existing text'});
 const state=window.terminalFixture={rows:[make(1,'Active Alpha','working'),make(2,'Won Beta','success'),
    make(3,'Lost Gamma','failure'),make(4,'Ordinary namesake','namesake')],workflows,requests:[],moves:[],renames:[],colors:[],authorizedReads:[],hold:false,release:null,denyColor:false,holdOptions:false,releaseOptions:null};
 taskFlowFixture.profile.capabilities.actions.customers={view:true};
 if(onDemand){
   taskFlowFixture.profile.member.role='operator';
   taskFlowFixture.profile.capabilities.actions.deals={view:true,update:false};
   for(const flow of workflows){flow.can_manage_columns=false;flow.can_edit_stage_layout=false;flow.can_rename_stage=false;flow.can_color_stage=false;}
   state.rows.push({...make(5,'Foreign pipeline leak','working'),pipeline_id:'2'});
 }
 window.fetch=async(input,init={})=>{
   const url=new URL(input,location.href),prefix='/api/platform/crm/native/deals';
   const ok=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
   const outcome=url.searchParams.get('outcome');
   if(onDemand&&url.pathname==='/api/platform/crm/deal-view-preferences'&&init.method!=='POST'){
     return ok({source:'native',mode:'kanban',pipeline:'native|1',stage_key:'',hidden_native_stages:['["1","namesake"]']});
   }
   if(mirror&&url.pathname==='/api/platform/crm/deal-view-preferences'){
     const update=JSON.parse(init.body||'{}');
     state.pipeline=update.pipeline||state.pipeline||'native|2';
     return ok({source:'native',mode:'table',pipeline:state.pipeline,stage_key:'',hidden_native_stages:[]});
   }
   if(url.pathname==='/api/platform/crm/board-columns'){
     const edit=JSON.parse(init.body||'{}');
     if(Object.hasOwn(edit,'color')){
       state.colors.push(edit);
       if(state.denyColor||edit.action!=='edit_stage'||edit.pipeline_id!=='1'||edit.source!=='native'||
          !['working','success'].includes(edit.stage_id)||Object.keys(edit).sort().join(',')!=='action,color,pipeline_id,source,stage_id')
         return new Response('{}',{status:403});
       const target=workflows.find(w=>w.stage_id===edit.stage_id);target.color=edit.color;
       // A permitted mutation reply is deliberately narrower than /options.
       // The legacy frontend previously removed omitted final stages here.
       return ok({pipeline:{pipeline_id:'1',name:'Fixture pipeline',can_manage_columns:true,stages:
         workflows.filter(w=>w.stage_id==='working').map(w=>({...w,name:w.stage_name}))}});
     }
     state.renames.push(edit);
     if(edit.action!=='edit_stage'||edit.source!=='native'||edit.pipeline_id!=='1'||edit.stage_id!=='success'||
       Object.keys(edit).sort().join(',')!=='action,name,pipeline_id,source,stage_id')return new Response('{}',{status:409});
     closure.success.stage_name=edit.name;closure.success.name_customized=true;
     Object.assign(workflows.find(w=>w.stage_id==='success'),closure.success);
     return ok({pipeline:{pipeline_id:'1',name:'Fixture pipeline',can_manage_columns:true,stages:workflows.map(w=>({...w,name:w.stage_name}))}});
   }
   if(url.pathname===prefix){
     if(url.searchParams.has('options')){
       if(state.holdOptions){state.holdOptions=false;await new Promise(resolve=>{state.releaseOptions=resolve;});}
       return ok({workflows,contacts:[],members:[],can_create_native_pipeline:true});
     }
     const pipeline=url.searchParams.get('pipeline_id'), offset=url.searchParams.get('offset');
     state.requests.push({...onDemand?{pipeline,actor:url.searchParams.get('expected_user_id')}:null,outcome,offset});
     const delayed=state.hold&&outcome==='won';
     if(delayed){state.hold=false;await new Promise(resolve=>{state.release=resolve;});}
     const matching=state.rows.filter(row=>(!pipeline||row.pipeline_id===pipeline)
       &&(!outcome||outcome==='all'||(outcome==='open'?row.closure_outcome==null:row.closure_outcome===outcome)));
     if(delayed&&onDemand)return ok({deals:[{...matching[0],title:'Stale won response'}],next_offset:null});
     if(onDemand&&outcome==='all')return ok(offset?{deals:matching.slice(2),next_offset:null}:{deals:matching.slice(0,2),next_offset:2});
     return ok({deals:matching,next_offset:null});
   }
   if(url.pathname.startsWith(prefix+'/')){
     const row=state.rows.find(item=>item.id===url.pathname.slice(prefix.length+1));
     if(!row)return ok({deal:null});
     if(init.method==='POST'){
       const data=JSON.parse(init.body);
       state.moves.push({id:row.id,...data});
       if(![undefined,'move_stage'].includes(data.action)||row.updated_at!==data.expected_updated_at||!closure[data.stage_id]||
          !url.searchParams.has('expected_tenant_id')||!url.searchParams.has('expected_user_id'))
         return new Response('{}',{status:409,headers:{'Content-Type':'application/json'}});
       const next=closure[data.stage_id];
       Object.assign(row,{stage_id:data.stage_id,stage_name:next.stage_name,closure_outcome:next.outcome||null,
         closed_at:next.outcome?'2026-12-01T10:01:00Z':null,updated_at:'2026-12-01T10:01:00Z'});
       return ok({deal:row});
     }
     state.authorizedReads.push({id:row.id,outcome,board:url.searchParams.has('board_row')});
     return ok({deal:outcome&&outcome!=='all'&&(outcome==='open'?row.closure_outcome!=null:row.closure_outcome!==outcome)?null:row});
   }
   return base(input,init);
 };
}
function sameNamePipelineFixture(){
  const original=window.fetch;
  window.fetch=async(input,init={})=>{
    const url=new URL(input,location.href);
    const result=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
    if(url.pathname==='/api/platform/crm/deal-board-preferences')return result({catalog:[
      {pipeline_id:'1',name:'Rufat',can_manage_columns:true,stages:[{stage_id:'10',name:'Legacy stage'}]}],
      hidden_stage_keys:[],move_stage_targets:[],move_stage_sources:[]});
    if(url.pathname==='/api/platform/crm/native/deals'&&url.searchParams.get('options')==='1')return result({
      workflows:[
        {pipeline_id:'1',pipeline_name:'Rufat',stage_id:'10',stage_name:'Native stage',can_manage_columns:true},
        {pipeline_id:'1',pipeline_name:'Rufat',stage_id:'native-final',stage_name:'Won',system_final:true,outcome:'won',can_manage_columns:true}],
      contacts:[],members:[],can_create_native_pipeline:true});
    return original(input,init);
  };
}
async function checkExactSharedPicker(browser,shell){
 const page=await browser.newPage({viewport:{width:1150,height:930}});
 try{
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({saved:"native"});('+terminalFixture.toString()+')(true)');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=az');
  const modal=page.locator('#nativeDealModal');
  await page.waitForFunction(()=>typeof window.tenantDealCreate?.open==='function');
  await page.evaluate(()=>window.tenantDealCreate.open());
  await modal.waitFor();
  const trigger=modal.locator('.deal-stage-combined-trigger');
  await trigger.click();
  const visible=modal.locator('.deal-stage-menu-group [role=option]');
  const labels=(await visible.allTextContents()).map(x=>x.replace('✓','').trim());
  assert.deepEqual(labels.slice(0,3),['Yeni','Danışıqlar','Müzakirə']);
  if(process.env.BASELINE_CARD_STAGE==='1'){
   assert.equal(labels.length,3);
   if(process.env.CARD_STAGE_SCREENSHOT)await modal.locator('.modal-card').screenshot({path:process.env.CARD_STAGE_SCREENSHOT});
   console.log('BASELINE: exact shared picker has only Yeni, Danışıqlar, Müzakirə');
   return;
  }
  assert.equal(labels.length,5);
  assert.deepEqual((await visible.evaluateAll(options=>options.map(el=>JSON.parse(el.value)[1]))).slice(-2),['success','failure']);
  assert.equal(await visible.first().getAttribute('aria-selected'),'true');
  assert.equal(await visible.locator('.deal-stage-dot').count(),5);
  if(process.env.CARD_STAGE_SCREENSHOT)await modal.locator('.modal-card').screenshot({path:process.env.CARD_STAGE_SCREENSHOT});
  await visible.last().click();
  assert.equal(await modal.locator('#nativeDealStage').inputValue(),'failure');
  assert.equal(await page.evaluate(()=>terminalFixture.moves.length),0,'selection on new form does not write');
  const empty=await browser.newPage({viewport:{width:1150,height:930}});
  try{
   await empty.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({saved:"native"});('+terminalFixture.toString()+')(true,false,true)');
   await empty.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
   await empty.goto('https://fixture.test/app?view=deals&lang=az');
   await empty.waitForFunction(()=>typeof window.tenantDealCreate?.open==='function');
   await empty.evaluate(()=>window.tenantDealCreate.open());
   const form=empty.locator('#nativeDealModal');
   await form.locator('.deal-stage-combined-trigger').click();
   const endings=form.locator('.deal-stage-menu-group [role=option]');
   assert.equal(await endings.count(),2);
   assert.equal(await form.locator('#nativeDealStage').inputValue(),'');
   assert.equal(await form.locator('#nativeDealStageCombined').inputValue(),'');
   assert.ok(await form.locator('button[type=submit]').isDisabled());
   await endings.first().click();
   assert.equal(await form.locator('#nativeDealStage').inputValue(),'success');
   assert.ok(await form.locator('button[type=submit]').isEnabled());
  }finally{await empty.close();}

 }finally{await page.close();}
}
async function checkMirroredCard(browser,shell){
 const page=await browser.newPage({viewport:{width:1150,height:930}});
 try{
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({saved:"native"});('+terminalFixture.toString()+')(true,true)');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  const picker=page.getByRole('combobox',{name:'Воронка',exact:true});
  await picker.locator('option[value="native|2"]').waitFor({state:'attached'});
  await page.waitForFunction(()=>document.querySelector('#dealPipelineControls select')?.value==='native|2');
  await page.evaluate(()=>{const link=document.createElement('button');link.dataset.nativeOpen='deal:'+terminalFixture.rows[0].id;document.body.append(link);link.click();link.remove();});
  const card=page.locator('#nativeEntityCard');
  await card.waitFor();
  await card.getByText('Данные',{exact:true}).first().click();
  await card.locator('.deal-stage-combined-trigger').click();
  const stageGroups=card.locator('.deal-stage-menu-group');
  const actual=stageGroups.filter({hasText:'Fixture pipeline'}).locator('[role=option]');
  assert.deepEqual((await actual.evaluateAll(nodes=>nodes.map(n=>JSON.parse(n.value)[1]))),
    ['success','failure']);
  assert.equal(await picker.inputValue(),'native|2','card stage scope does not change board filter');
  if(process.env.MIRROR_CARD_SCREENSHOT)await card.locator('.crm-modal-card').screenshot({path:process.env.MIRROR_CARD_SCREENSHOT});
  await actual.last().click();
  await page.waitForFunction(()=>terminalFixture.moves.length===1&&terminalFixture.rows[0].closure_outcome==='lost');
  const move=await page.evaluate(()=>terminalFixture.moves[0]);
  assert.equal(move.expected_updated_at,'2026-12-01T10:00:00Z');
  assert.equal(move.stage_id,'failure');
  assert.equal(await picker.inputValue(),'native|2');
  console.log('PASS native card deep link under mismatched board pipeline and exact CAS');
 }finally{await page.close();}
}
async function checkOnDemand(browser,shell,width){
  const page=await browser.newPage({viewport:{width,height:920}});
  try{
    await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({saved:"native",kommoAllowed:false});('+terminalFixture.toString()+')(false,true,false,true)');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const filter=page.getByRole('combobox',{name:'Статус BeinOne',exact:true}),board=page.locator('[data-deal-kanban]');
    const card=name=>board.getByText(name,{exact:true});
    await card('Active Alpha').waitFor();
    assert.equal(await filter.inputValue(),'open');
    assert.equal(await board.locator('[data-native-stage="success"],[data-native-stage="failure"],[data-native-stage="namesake"]').count(),0);
    assert.equal(await filter.locator('option[value=all]').textContent(),'Активные и закрытые');
    await page.evaluate(()=>terminalFixture.hold=true);
    await filter.selectOption('won');
    await page.waitForFunction(()=>terminalFixture.release);
    await filter.selectOption('all');
    try{await card('Won Beta').waitFor({timeout:6000});}catch(error){
      console.error(await page.evaluate(()=>({requests:terminalFixture.requests,columns:[...document.querySelectorAll('[data-native-stage]')].map(x=>x.dataset.nativeStage),
        warning:document.querySelector('#dealsNotice')?.textContent,selected:document.querySelector('#nativeDealOutcome')?.value})));
      throw error;
    }
    await card('Active Alpha').waitFor();
    const first=await page.evaluate(()=>terminalFixture.requests.findLast(x=>x.outcome==='all'&&x.offset==null));
    assert.equal(first.pipeline,'1');assert.ok(first.actor);
    assert.deepEqual(await board.locator('[data-native-stage]').evaluateAll(nodes=>nodes.map(n=>n.dataset.nativeStage)),['working','success','failure']);
    await page.evaluate(()=>{terminalFixture.release();window.dispatchEvent(new Event('scroll'));});
    await page.keyboard.press('End');
    await card('Lost Gamma').waitFor();
    assert.equal(await card('Ordinary namesake').count(),0);
    assert.equal(await card('Foreign pipeline leak').count(),0);
    assert.equal(await card('Stale won response').count(),0);
    assert.equal(await page.evaluate(()=>terminalFixture.requests.some(x=>x.outcome==='all'&&x.offset==='2'&&x.pipeline==='1')),true);
    assert.equal(await page.evaluate(()=>dealSourceFixture.posts.length),0,'local outcome selection never updates preferences');
    assert.equal(await page.evaluate(()=>terminalFixture.colors.length+terminalFixture.moves.length+terminalFixture.renames.length),0);
    await filter.selectOption('lost');
    await card('Lost Gamma').waitFor();
    assert.equal(await board.locator('[data-native-stage="success"],[data-native-stage="working"]').count(),0);
    await filter.selectOption('open');
    await card('Active Alpha').waitFor();
    assert.equal(await board.locator('[data-native-stage="success"],[data-native-stage="failure"]').count(),0);
    assert.equal(await page.evaluate(()=>terminalFixture.requests.at(-1).pipeline),'1');
    await page.reload();await card('Active Alpha').waitFor();
    assert.equal(await filter.inputValue(),'open','reload resets personal on-demand selection to the default');
  }finally{await page.close();}
}

async function checkSameNamePipelines(browser,shell){
  const page=await browser.newPage({viewport:{width:390,height:920}});
  try{
    await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({saved:"all"});('+sameNamePipelineFixture.toString()+')()');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const picker=page.getByRole('combobox',{name:'Воронка',exact:true});
    await picker.locator('option[value="native|1"]').waitFor({state:'attached'});
    assert.equal(await picker.locator('option[value="native|1"]').textContent(),'Rufat · BeinOne');
    assert.equal(await picker.locator('option[value="kommo|1"]').textContent(),'Rufat · Kommo');
    await page.getByRole('button',{name:'Столбцы',exact:true}).click();
    const settings=page.getByRole('dialog',{name:'Столбцы',exact:true});
    await settings.getByRole('button',{name:'Настроить воронку · BeinOne',exact:true}).click();
    const native=page.getByRole('dialog',{name:'Настроить воронку · BeinOne',exact:true});
    await native.locator('[data-stage-settings-id="native-final"]').waitFor();
    assert.equal(await native.getByText('Legacy stage',{exact:true}).count(),0);
    await native.getByRole('button',{name:'Закрыть',exact:true}).click();
    await settings.getByRole('button',{name:'Настроить воронку · Kommo',exact:true}).click();
    const old=page.getByRole('dialog',{name:'Настроить воронку · Kommo',exact:true});
    await old.getByRole('textbox',{name:'Название этапа: Legacy stage',exact:true}).waitFor();
    assert.equal(await old.locator('[data-stage-settings-id="native-final"]').count(),0);
  }finally{await page.close();}
  console.log('PASS same-name Rufat: separate exact BeinOne and Kommo pipeline settings');
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 const shell=html(['tenant-kommo-deal-card.js','tenant-crm-save-receipt.js']);
 try {
  if(process.env.OUTCOMES_ONLY==='1'){
    for(const width of [390,1440])await checkOnDemand(browser,shell,width);
    console.log('PASS native active and closed employee view at 390/1440');
    return;
  }
  for(const width of [390,1280]){
   const page=await browser.newPage({viewport:{width,height:920}});
   try{
    await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({saved:"native",kommoAllowed:false});('+terminalFixture.toString()+')()');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const filter=page.getByRole('combobox',{name:'Статус BeinOne',exact:true}),board=page.locator('[data-deal-kanban]');
    const card=page.locator('#nativeEntityCard');
    const named=(test)=>board.getByText(test,{exact:true});
    await filter.waitFor();assert.equal(await filter.inputValue(),'open');
    await named('Active Alpha').waitFor();await named('Ordinary namesake').waitFor();
    assert.equal(await board.locator('[data-native-stage="success"],[data-native-stage="failure"]').count(),0);
    assert.equal(await board.locator('[data-native-stage="namesake"]').count(),1);
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    await page.getByRole('button',{name:'Столбцы',exact:true}).click();
    const columnSettings=page.getByRole('dialog',{name:'Столбцы',exact:true});
    await columnSettings.getByRole('button',{name:'Настроить воронку',exact:true}).click();
    const pipelineSettings=page.getByRole('dialog',{name:'Настроить воронку',exact:true});
    await pipelineSettings.locator('[data-stage-settings-id="working"]').getByRole('button',{name:'Настроить этап'}).click();
    const stageSettings=page.getByRole('dialog',{name:'Настроить этап',exact:true});
    const ordinaryColor=stageSettings.getByLabel('Цвет колонки',{exact:true});
    await ordinaryColor.fill('#223344');
    await page.evaluate(()=>terminalFixture.holdOptions=true);
    await ordinaryColor.locator('xpath=ancestor::form').getByRole('button',{name:'Сохранить'}).click();
    await stageSettings.waitFor({state:'hidden'});
    const pipelineFinals=pipelineSettings.locator('[data-stage-settings-id="success"],[data-stage-settings-id="failure"]');
    assert.equal(await pipelineFinals.count(),2,'ordinary color response must not remove system stages');
    await page.waitForFunction(()=>typeof terminalFixture.releaseOptions==='function');
    await page.evaluate(()=>{terminalFixture.releaseOptions();terminalFixture.releaseOptions=null;});
    assert.deepEqual(await page.evaluate(()=>terminalFixture.colors[0]),{source:'native',pipeline_id:'1',action:'edit_stage',stage_id:'working',color:'#223344'});
    await pipelineSettings.getByRole('button',{name:'Закрыть',exact:true}).click();
    const finalRows=columnSettings.locator('[data-system-final-stage]');
    assert.equal(await finalRows.count(),2);
    assert.equal(await finalRows.locator('input,[draggable=true]').count(),0);
    assert.equal(await finalRows.locator('[data-stage-color-dot]').count(),2);
    assert.match(await finalRows.first().innerText(),/Успешная сделка/);
    assert.equal(await finalRows.last().getByRole('button',{name:'Настроить этап',exact:true}).count(),0);
    if(process.env.FINAL_STAGE_SCREENSHOTS)await columnSettings.screenshot({path:path.join(process.env.FINAL_STAGE_SCREENSHOTS,'stages-'+width+'.png')});
    await finalRows.first().getByRole('button',{name:'Настроить этап',exact:true}).click();
    const protectedEditor=page.getByRole('dialog',{name:'Настроить этап',exact:true});
    await protectedEditor.getByRole('textbox',{name:'Название этапа',exact:true}).waitFor();
    assert.equal(await protectedEditor.getByRole('button',{name:'Удалить этап'}).count(),0);
    if(process.env.FINAL_STAGE_SCREENSHOTS)await protectedEditor.screenshot({path:path.join(process.env.FINAL_STAGE_SCREENSHOTS,'stage-editor-'+width+'.png')});
    const finalInput=protectedEditor.getByLabel('Цвет колонки',{exact:true});
    await protectedEditor.getByLabel('Цвет по умолчанию').uncheck();
    await finalInput.fill('#321a45');
    await page.evaluate(()=>terminalFixture.denyColor=true);
    await protectedEditor.getByRole('button',{name:'Сохранить',exact:true}).click();
    await protectedEditor.getByRole('alert').waitFor();
    await page.evaluate(()=>{terminalFixture.denyColor=false;terminalFixture.holdOptions=true;});
    await protectedEditor.getByRole('button',{name:'Сохранить',exact:true}).click();
    await page.waitForFunction(()=>typeof terminalFixture.releaseOptions==='function');
    await protectedEditor.waitFor({state:'hidden'});
    assert.equal(await finalRows.count(),2);
    await page.evaluate(()=>{terminalFixture.releaseOptions();terminalFixture.releaseOptions=null;});
    assert.deepEqual(await page.evaluate(()=>terminalFixture.colors[2]),{source:'native',pipeline_id:'1',action:'edit_stage',stage_id:'success',color:'#321a45'});
    await page.keyboard.press('Escape');await columnSettings.waitFor({state:'hidden'});
    await filter.selectOption('won');await named('Won Beta').waitFor();assert.equal(await named('Active Alpha').count(),0);
    assert.equal(await board.locator('[data-native-stage="success"]').count(),1);
    assert.equal(await board.locator('[data-native-stage="working"],[data-native-stage="failure"]').count(),0);
    assert.equal(await board.getByRole('heading',{name:'Успешная сделка',exact:true}).count(),1);
    await named('Won Beta').click();
    await card.locator('.deal-stage-menu-group button').last().waitFor({state:'attached'});
    assert.deepEqual((await card.locator('.deal-stage-menu-group button').allTextContents()).slice(-2),['Успешная сделка✓','Закрыто — отменилось✓']);
    assert.equal(await card.locator('.deal-stage-picker-anchor .deal-stage-combined-value').first().textContent().then(t=>t.includes('Успешная сделка')),true);
    await card.getByRole('button',{name:'Закрыть',exact:true}).first().click();
    await page.evaluate(()=>{const launch=document.createElement('button');launch.dataset.nativeEdit='deal:'+terminalFixture.rows[1].id;document.body.append(launch);launch.click();launch.remove();});
    const legacy=page.locator('#nativeDealModal');
    await legacy.waitFor();
    assert.deepEqual((await legacy.locator('#nativeDealStageCombined option').allTextContents()).slice(-2),['Успешная сделка','Закрыто — отменилось']);
    await legacy.locator('.deal-stage-combined-trigger').click();
    await legacy.getByRole('option',{name:/Закрыто — отменилось/}).click();
    await legacy.locator('form').evaluate(form=>form.requestSubmit());
    await page.waitForFunction(()=>terminalFixture.moves.length===1&&terminalFixture.rows[1].closure_outcome==='lost');
    const scalar=await page.evaluate(()=>terminalFixture.moves[0]);
    assert.equal(scalar.id,'10000000-0000-4000-8000-000000000102');
    assert.equal(scalar.action,undefined);assert.equal(scalar.expected_updated_at,'2026-12-01T10:00:00Z');
    await legacy.getByRole('button',{name:'Закрыть',exact:true}).first().click();
    await filter.selectOption('lost');await named('Lost Gamma').waitFor();
    assert.equal(await board.getByRole('heading',{name:'Закрыто — отменилось',exact:true}).count(),1);
    await page.evaluate(()=>terminalFixture.hold=true);
    await filter.selectOption('won');await page.waitForFunction(()=>terminalFixture.release);
    await filter.selectOption('open');await named('Active Alpha').waitFor();
    await page.evaluate(()=>terminalFixture.release());
    assert.equal(await named('Won Beta').count(),0);
    await page.getByRole('button',{name:'Столбцы',exact:true}).click();
    const settings=page.getByRole('dialog',{name:'Столбцы',exact:true});
    const finals=settings.locator('[data-system-final-stage]');
    await finals.first().waitFor();assert.equal(await finals.count(),2);
    assert.equal(await finals.locator('[draggable=true]').count(),0);
    assert.match(await finals.last().innerText(),/Закрыто — отменилось/);
    assert.equal(await finals.locator('input').count(),0);
    assert.equal(await settings.getByRole('checkbox',{name:'Успешная сделка',exact:true}).count(),1);
    await finals.first().getByRole('button',{name:'Настроить этап',exact:true}).click();
    const renameSettings=page.getByRole('dialog',{name:'Настроить этап',exact:true});
    const rename=renameSettings.getByRole('textbox',{name:'Название этапа',exact:true});
    assert.equal(await rename.inputValue(),'Успешная сделка');
    await rename.fill('Сделка подписана');
    await renameSettings.getByLabel('Цвет колонки',{exact:true}).fill('#654321');
    await renameSettings.getByRole('button',{name:'Сохранить',exact:true}).click();
    await page.waitForFunction(()=>terminalFixture.renames.length===1&&terminalFixture.colors.length===4);
    await renameSettings.waitFor({state:'hidden'});
    await finals.first().getByText('Сделка подписана',{exact:true}).waitFor();
    assert.deepEqual(await page.evaluate(()=>terminalFixture.renames[0]),{source:'native',pipeline_id:'1',action:'edit_stage',stage_id:'success',name:'Сделка подписана'});
    assert.deepEqual(await page.evaluate(()=>terminalFixture.colors[3]),{source:'native',pipeline_id:'1',action:'edit_stage',stage_id:'success',color:'#654321'});
    await page.keyboard.press('Escape');await settings.waitFor({state:'hidden'});
    await filter.selectOption('won');
    await board.getByRole('heading',{name:'Сделка подписана',exact:true}).waitFor();
    await filter.selectOption('open');await named('Active Alpha').waitFor();
    assert.equal(await board.locator('[data-native-stage="success"]').count(),0);
    await named('Active Alpha').click();
    await card.getByText('Данные',{exact:true}).first().click();
    const stagePicker=card.locator('.deal-stage-combined-trigger');
    await stagePicker.waitFor({timeout:8000}).catch(async error=>{console.error(await card.innerText(),await page.evaluate(()=>terminalFixture.authorizedReads));throw error;});
    await stagePicker.click();
    await card.getByRole('option',{name:/Закрыто — отменилось/}).click();
    await page.waitForFunction(()=>terminalFixture.moves.length===2);
    await named('Active Alpha').waitFor({state:'hidden'});
    assert.equal(await page.evaluate(()=>terminalFixture.moves[1].id), '10000000-0000-4000-8000-000000000101');
    assert.equal(await page.evaluate(()=>terminalFixture.moves[1].stage_id),'failure');
    await page.waitForFunction(()=>document.querySelector('#nativeEntityCard .deal-stage-combined-value')?.textContent==='Закрыто — отменилось');
    await card.getByRole('button',{name:'Закрыть',exact:true}).first().click();
    await filter.selectOption('lost');await named('Active Alpha').waitFor();await named('Lost Gamma').waitFor();
    assert.equal(await page.evaluate(()=>terminalFixture.moves.length),2);
    assert.ok((await page.evaluate(()=>terminalFixture.requests)).every(request=>['open','won','lost'].includes(request.outcome)));
    assert.deepEqual(await page.evaluate(()=>[
      tenantNativeDealOutcome.stageLabel({system_final:true,outcome:'won',stage_name:'Stored default',name_customized:false},'en'),
      tenantNativeDealOutcome.stageLabel({system_final:true,outcome:'won',stage_name:'Сделка подписана',name_customized:true},'en'),
    ]),['Won deal','Сделка подписана']);
    await page.evaluate(()=>{const launch=document.createElement('button');launch.dataset.nativeEdit='deal:'+terminalFixture.rows[0].id;document.body.append(launch);launch.click();launch.remove();});
    await legacy.waitFor();
    await legacy.locator('.deal-stage-combined-trigger').click();
    await legacy.getByRole('option',{name:/Сделка подписана/}).click();
    await page.evaluate(()=>{terminalFixture.rows[0].updated_at='2026-12-01T10:02:00Z';});
    await legacy.locator('form').evaluate(form=>form.requestSubmit());
    await page.waitForFunction(()=>terminalFixture.moves.length===3&&document.getElementById('nativeDealModalError').textContent.trim());
    assert.equal(await page.evaluate(()=>terminalFixture.moves[2].expected_updated_at),'2026-12-01T10:01:00Z');
    assert.equal(await page.evaluate(()=>terminalFixture.rows[0].closure_outcome),'lost');
   }finally{await page.close();}
  }
  await checkExactSharedPicker(browser,shell);
  if(process.env.BASELINE_CARD_STAGE!=='1')await checkMirroredCard(browser,shell);
  await checkSameNamePipelines(browser,shell);
  for(const width of [390,1440])await checkOnDemand(browser,shell,width);
  console.log("PASS personal Active and closed option at 390/1440 with exact paged native scope");
  console.log('PASS 390/1280 real PWA native outcomes, ordinary/authorized final color, partial/rejected saves, exact rename and both contextual edits');
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exit(1);});
