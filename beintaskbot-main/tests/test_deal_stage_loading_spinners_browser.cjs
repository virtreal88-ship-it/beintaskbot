
const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');

function choicesFixture(){
 const f=window.taskFlowFixture;f.profile.integrations=[{provider:'kommo',status:'disconnected'}];
 f.profile.capabilities.actions.deals.delete=true;
 window.loadCases={hold:'',fail:false,release:null};
 const base=window.fetch;
 const answer=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}});
 const stages=[
   {pipeline_id:'sales',pipeline_name:'Sales CRM',stage_id:'first',stage_name:'First',color:'#112233',can_place_kommo:true},
   {pipeline_id:'sales',pipeline_name:'Sales CRM',stage_id:'next',stage_name:'Next',color:'#445566',can_place_kommo:true},
   {pipeline_id:'service',pipeline_name:'Service CRM',stage_id:'first',stage_name:'Other intake',color:'#667788',can_place_kommo:true},
 ];
 let placement='first',revision='1'.repeat(64),pipeline='all';
 const row=()=>({kommo_lead_id:1,name:'Fixture stage deal',stage_name:placement==='first'?'First':'Next',pipeline_id:80,status_id:90,
   native_placement:{...stages.find(x=>x.stage_id===placement),stage_color:'#112233'},native_placement_revision:revision,
   kommo_archive_revision:revision});
 window.fetch=async(path,opt={})=>{
   const url=new URL(path,location.origin),p=url.pathname,m=opt.method||'GET',body=opt.body?JSON.parse(opt.body):{};
   const kind=p==='/api/platform/crm/deal-view-preferences'&&m==='POST'?(body.pipeline?'funnel':'source'):
     p==='/api/platform/crm/native/deals'&&url.searchParams.get('pipeline_id')==='sales'?'load':
     p==='/api/platform/crm/deals/native-placement'?'move':'';
   if(kind&&loadCases.hold===kind){
     await new Promise(resolve=>{loadCases.release=()=>{loadCases.release=null;loadCases.hold='';resolve();};});
     if(loadCases.fail){loadCases.fail=false;return answer({success:false,error:'Fixture operation rejected'},409);}
   }
   if(p==='/api/platform/crm/native/deals'&&url.searchParams.has('options'))return answer({success:true,workflows:stages});
   if(p==='/api/platform/crm/native/deals')return answer({success:true,deals:[]});
   if(p==='/api/platform/crm/deal-view-preferences'){
     const data=await (await base(path,opt)).json();if(body.pipeline)pipeline=body.pipeline;
     return answer({...data,pipeline});
   }
   if(p==='/api/platform/crm/deals')return answer({success:true,deals:[row()],total:1});
   if(p==='/api/platform/crm/deal')return answer({success:true,deal:row()});
   if(p==='/api/platform/crm/deals/native-placement'){
     const assertShape=body.revision===revision&&body.lead_id==='1'&&body.pipeline_id==='sales';
     if(!assertShape)return answer({success:false,error:'Invalid move'},403);
     placement=body.stage_id;revision='2'.repeat(64);
     return answer({success:true,lead_id:'1',native_placement:row().native_placement,native_placement_revision:revision});
   }
   return base(path,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:900}});
   page.setDefaultTimeout(8500);
   const doc=html().replace('</body>',()=>'<script>'+fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8').replace(/<\/script/gi,'<\\/script')+'</script></body>');
   await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+choicesFixture.toString()+')()');
   await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:doc}):r.abort());
   await page.goto('https://fixture.test/app?view=deals&lang=ru');
   await page.evaluate(()=>document.documentElement.dataset.appTheme='dark');
   const menu=page.locator('#dealFeedSource'),pending=page.locator('[data-deal-feed-spinner]');
   const set=(kind,fail=false)=>page.evaluate(({kind,fail})=>Object.assign(loadCases,{hold:kind,fail}),{kind,fail});
   const release=async()=>{await page.waitForFunction(()=>!!loadCases.release);await page.evaluate(()=>loadCases.release());};
   await menu.locator('option[value=kommo]:not([disabled])').waitFor({state:'attached'});
   await pending.waitFor({state:'detached'});
   for(const [source,failed] of [['native',true],['all',false]]){
    await set('source',failed);
    await menu.selectOption(source);
    await pending.waitFor();assert.equal(await pending.evaluate(node=>getComputedStyle(node).animationName),'crm-deal-spin');
    await release();await pending.waitFor({state:'detached'});
    if(failed)await page.locator('#dealFeedPreferenceNotice').getByText(/Выбор не сохранён/).waitFor();
   }
   const filter=page.getByRole('combobox',{name:'Воронка',exact:true});
   await set('funnel');await filter.selectOption('native|sales');await pending.waitFor();
   // The same pending indicator must survive the preference response until a
   // read for the new selected funnel actually settles.
   await page.waitForFunction(()=>loadCases.release);
   await page.evaluate(()=>{loadCases.release();loadCases.hold='load';});
   await page.waitForFunction(()=>loadCases.release);
   await pending.waitFor();await release();await pending.waitFor({state:'detached'});
   const target=page.locator('[data-deal-open-surface="1"][data-deal-source="kommo"]');await target.click();
   const card=page.locator('#dealModal'),stage=card.getByRole('button',{name:'Этап сделки',exact:true});
   await card.getByRole('button',{name:'Действия',exact:true}).click();
   assert.deepEqual(await card.locator('.crm-header-menu-panel button:visible').allTextContents(),['Удалить']);
   await card.getByRole('button',{name:'Удалить',exact:true}).press('Escape');
   if(width<900)await card.locator('[data-deal-pane=data]').click();
   const stages=card.getByRole('listbox',{name:'Этап сделки',exact:true});
   const wait=card.locator('[data-deal-stage-spinner]'),choose=label=>stages.getByRole('option',{name:label,exact:true});
   await stage.press('ArrowDown');
   await stages.waitFor();
   assert.deepEqual(await stages.getByRole('group').evaluateAll(nodes=>nodes.map(node=>node.getAttribute('aria-label'))),['Sales CRM'], 'a selected funnel limits the stage options while saving and spinners remain unchanged');
   assert.equal(await choose('First').getAttribute('aria-selected'),'true');
   assert.equal(await card.locator('[data-deal-pipeline-picker]').count(),0);
   const rightDot=await choose('Next').evaluate(node=>{
     const [label,,dot]=node.children;
     return {right:dot.getBoundingClientRect().x>label.getBoundingClientRect().x,color:getComputedStyle(dot).backgroundColor};
   });
   assert.deepEqual(rightDot,{right:true,color:'rgb(68, 85, 102)'});
   assert(await stages.evaluate(node=>{const box=node.getBoundingClientRect();return box.left>=0&&box.right<=innerWidth;}));
   await choose('First').press('Escape');await stages.waitFor({state:'hidden'});
   assert.equal(await stage.getAttribute('aria-expanded'),'false');
   await stage.click();await stages.waitFor();
   await card.getByRole('heading',{name:'Fixture stage deal',exact:true}).click();
   await stages.waitFor({state:'hidden'});
   for(const [label,fail] of [['Next',false],['First',true]]){
    await set('move',fail);
    await stage.click();await choose(label).click();
    await wait.getByText('Сохраняем этап…').waitFor();
    assert.equal(await stage.getAttribute('aria-busy'),'true');
    await release();await wait.waitFor({state:'detached'});
    assert.equal(await stage.getAttribute('aria-busy'),null);
    if(fail)await card.getByText(/Не удалось подтвердить перенос/).waitFor();
    else{
      const success=page.locator('#crmSaveSuccess');
      await success.waitFor();
      assert.equal(await success.innerText(),'Успешно сохранено в Beintaskbot.');
      assert.equal(await card.getByText('Этап сохранён внутри CRM.',{exact:true}).count(),0,
        'the stage must not show a second inline success notice');
    }
   }
   await page.close();console.log('PASS filter/source/save loading, success/failure '+width+'px');
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
