const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const tenantApp=fs.readFileSync('docs/tenant-app.html','utf8');
const nativeMarkup=tenantApp.match(/ensureNativeEntityCard\(\)\{.*?modal.innerHTML='([^']+)'/s)[1];
const shell=tenantApp.replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'');
const source=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [320,390,1440]){
   const page=await browser.newPage({viewport:{width,height:910},reducedMotion:'reduce'});
   page.setDefaultTimeout(6000);
   const errors=[];page.on('pageerror',error=>errors.push(error.message));
   await page.setContent(shell);
   await page.addStyleTag({content:fs.readFileSync('ui/src/app-theme.css','utf8')});
   await page.evaluate(()=>{
    window.tenantI18n={language:'ru'};document.body.dataset.appUi='kwid';
    window.recentWrites=[];window.recentReads=[];
    const identity={expected_tenant_id:'fixture',expected_user_id:77};
    window.tenantProfileSnapshot={integrations:[{provider:'kommo',status:'disconnected'}]};
    window.contact={id:'10000000-0000-4000-8000-000000000101',display_name:'Тестовый клиент',phone:'+994500000000',company_name:'CRM Company'};
    window.meta={description:'Описание сделки',budget:200,created_at:'2026-12-08T10:00:00Z',responsible_name:'Сотрудник',created_by_name:'Автор'};
    window.stages=[
     {pipeline_id:'native',pipeline_name:'Отдел',stage_id:'first',stage_name:'В работе',color:'#AA7733'},
     {pipeline_id:'native',pipeline_name:'Отдел',stage_id:'next',stage_name:'Готово',color:'#335599'}];
    window.fakeAPI=async(raw,opts={})=>{
     recentReads.push(raw);
     if(raw.includes('/native/contacts/'))return {data:contact};
     if(raw.includes('/native/deals?options'))return {members:[{telegram_id:77,display_name:'Сотрудник'}]};
     if(raw.includes('/deals/customer?')&&opts.method==='PUT'){
      const payload=JSON.parse(opts.body);recentWrites.push(payload);
      return {offline_people:{revision:'b'.repeat(64),contact:null,can_link_contact:true,responsible_id:'77'}};
     }
     return {notes:[]};
    };
    window.tenantTaskFlow={identity:()=>identity,capture:()=>identity,current:()=>true,sourceActions:()=>({view:false}),api:fakeAPI};
   });
   await page.addScriptTag({content:source});
   const native=page.locator('#nativeDealInfoPanel'),retained=page.locator('#dealInfoPanel');
   await page.evaluate(markup=>{
    const modal=document.createElement('div');modal.id='nativeEntityCard';modal.className='modal crm-modal show';modal.dataset.type='deal';modal.innerHTML=markup;document.body.append(modal);
    const host=document.querySelector('#nativeEntityBody'),general=document.createElement('section'),form=document.createElement('form');
    form.className='kommo-customer-editor';general.append(form);
    const card=tenantKommoDealCard,view=card.layout({host,deal:{title:'Native'},sections:[{key:'general',node:general}],isCurrent:()=>true});
    view.companyHost.hidden=true;
    const initial={...meta,title:'Native',pipeline_id:'native',stage_id:'first',contact_id:contact.id,responsible_id:'77',labels:{responsible_id:'Сотрудник'}};
    const editor=card.mountFields(form,initial,document.querySelector('#nativeEntityTitle'));
    editor.fill({pipelines:[{id:'native',name:'Отдел',stages:stages.map(s=>[s.stage_id,s.stage_name,s.color])}],members:[['77','Сотрудник']]});
    card.mountDealLinks(editor,{api:fakeAPI,identity:tenantTaskFlow.identity(),current:()=>true,initial,initialContact:contact});
   },nativeMarkup);
   if(width<900)await page.locator('#nativeEntityCard [data-deal-pane=data]').click();
   await native.locator('.deal-company-bottom output').filter({hasText:'CRM Company'}).waitFor();
   const geometry=panel=>panel.evaluate(n=>{
    const selectors=['.deal-entity-link[data-deal-entity-link=customer]','.deal-info-metadata','.deal-stage-combined','.deal-info-metadata [name=responsible_id]','[data-deal-created-at]','.deal-info-description-row textarea','.deal-budget-block','.deal-company-bottom output'];
    return selectors.map(selector=>{
     const el=n.querySelector(selector),bounds=el.getBoundingClientRect(),style=getComputedStyle(el);
     return {x:Math.round(bounds.x-n.getBoundingClientRect().x),y:Math.round(bounds.y-n.getBoundingClientRect().y),
      width:Math.round(bounds.width),height:Math.round(bounds.height),bg:style.backgroundColor,radius:style.borderRadius};
    });
   });
   const nativeGeometry=await geometry(native);
   await page.evaluate(()=>document.getElementById('nativeEntityCard').classList.remove('show'));
   await page.evaluate(()=>{
    const modal=document.getElementById('dealModal');modal.classList.add('show');
    const host=document.getElementById('modalContent');
    window.openRetained=editable=>tenantKommoDealCard.mount({
     host,deal:{...meta,name:'Saved old deal',kommo_lead_id:41,native_placement:stages[0],native_placement_revision:'a'.repeat(64),offline_people:editable?{revision:'c'.repeat(64),can_link_contact:true,can_assign_responsible:true,contact,responsible_id:'77'}:null,linked_contact_preview:contact,linked_contact_id:contact.id},
     isCurrent:()=>true,api:fakeAPI,retained:true,retainedStages:async()=>stages,
     offlinePlacement:editable?{read:async()=>stages,move:async(row,target)=>{
      recentWrites.push({placement:target.stage_id});
      await new Promise(resolve=>{window.releaseStageMove=resolve;});
      return {native_placement:target,native_placement_revision:'d'.repeat(64)};
     }}:null
    });
    openRetained(true);
   });
   if(width<900)await page.locator('#dealModal [data-deal-pane=data]').click();
   await retained.locator('.deal-company-bottom output').filter({hasText:'CRM Company'}).waitFor();
   assert.equal(await retained.locator('h3').first().textContent(),'Данные');
   const retainedGeometry=await geometry(retained);
   for(const i of [1,2,5,6,7]){
    assert.deepEqual([retainedGeometry[i].width,retainedGeometry[i].radius,retainedGeometry[i].bg],[nativeGeometry[i].width,nativeGeometry[i].radius,nativeGeometry[i].bg],JSON.stringify({width,i,retainedGeometry,nativeGeometry}));
    assert.ok(Math.abs(retainedGeometry[i].x-nativeGeometry[i].x)<=1,JSON.stringify({width,i,retainedGeometry,nativeGeometry}));
   }
   assert.deepEqual([...retainedGeometry].map(p=>p.y),[...retainedGeometry].map(p=>p.y).sort((a,b)=>a-b),'responsible/date/description/budget/company order');
   const stageAction=page.locator('#dealModal [data-deal-stage-action]');
   assert.equal(await stageAction.count(),1);
   assert.equal(await retained.locator('[data-retained-stage] [data-deal-stage-action]').count(),1);
   assert.equal(await page.locator('#dealModal .modal-head [data-deal-stage-action], #dealInfoPanel > .deal-stage-bar').count(),0);
   await stageAction.waitFor();
   const target=await stageAction.boundingBox();
   assert(target&&target.height>=44);
   assert.equal(await retained.locator('.deal-stage-position>span').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(170, 119, 51)');
   if(width<900){
    await page.locator('#dealModal [data-deal-pane=feed]').click();
    assert.equal(await stageAction.isVisible(),false);
    await page.locator('#dealModal [data-deal-pane=data]').click();
   }
   assert.equal(await retained.getByText('В работе',{exact:true}).count(),1);
   assert.equal(await retained.locator('.deal-stage-position>span').evaluate(el=>el.style.width),'50%');
   assert.equal(await retained.locator('.deal-info-description-row textarea').getAttribute('readonly'),'');
   assert.equal(await retained.locator('.deal-budget-block input').count(),0);
   await stageAction.focus();
   await stageAction.press('ArrowDown');
   const stageOptions=page.locator('#retainedDealStageOptions');
   await stageOptions.waitFor();
   const menuBounds=await stageOptions.boundingBox();
   assert(menuBounds&&menuBounds.x>=0&&menuBounds.x+menuBounds.width<=width+1);
   const panelBounds=await retained.boundingBox();
   assert(menuBounds.x>=panelBounds.x&&menuBounds.x+menuBounds.width<=panelBounds.x+panelBounds.width+1);
   assert(menuBounds.y>=0&&menuBounds.y+menuBounds.height<=910);
   assert.equal(await stageOptions.locator('[aria-selected=true]').evaluate(el=>el===document.activeElement),true);
   await page.keyboard.press('Escape');
   assert.equal(await stageOptions.isVisible(),false);
   assert.equal(await stageAction.evaluate(el=>el===document.activeElement),true);
   await stageAction.click();
   await page.keyboard.press('ArrowDown');
   await page.keyboard.press('Enter');
   await retained.locator('[data-deal-stage-spinner]').waitFor();
   assert.equal(await stageAction.getAttribute('aria-busy'),'true');
   assert.equal(await stageAction.isDisabled(),true);
   await page.evaluate(()=>releaseStageMove());
   await page.waitForFunction(()=>document.querySelector('#dealModal [data-deal-stage-action]').getAttribute('aria-busy')===null);
   assert.equal(await stageAction.evaluate(el=>el===document.activeElement),true);
   assert.equal(await retained.locator('.deal-stage-position>span').evaluate(el=>el.style.width),'100%');
   assert.equal(await retained.locator('.deal-stage-position>span').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(51, 85, 153)');
   await retained.getByRole('button',{name:'Открепить'}).click();
   await retained.getByRole('searchbox',{name:'Имя или номер клиента'}).waitFor();
   assert.deepEqual(await page.evaluate(()=>recentWrites.map(x=>x.placement||x.offline_person)),['next',{field:'contact_id',id:null}]);
   assert.equal(await page.evaluate(()=>recentReads.some(path=>path.includes('/deal-board-preferences'))),false);
   await page.evaluate(()=>openRetained(false));
   if(width<900)await page.locator('#dealModal [data-deal-pane=data]').click();
   assert.equal(await stageAction.isDisabled(),true);
   assert.equal(await retained.locator('select[name=responsible_id]').isDisabled(),true);
   assert.equal(await retained.getByRole('button',{name:'Открепить'}).count(),0);
   assert.equal(await retained.evaluate(n=>n.scrollWidth<=n.clientWidth+1),true);
   assert.deepEqual(errors,[]);
   await page.close();
  }
  console.log('PASS native/retained deal Data parity at mobile and desktop; existing stage/contact controls and read-only gating');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
