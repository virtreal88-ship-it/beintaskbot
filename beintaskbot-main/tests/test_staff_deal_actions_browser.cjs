const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
function staffFixture(writable,moveAllowed){
 const profile=taskFlowFixture.profile,base=window.fetch;profile.member.role='operator';
 profile.integrations=[{provider:'kommo',status:'disconnected'}];
 profile.capabilities.actions.deals={view:true,update:writable,delete:false};
 const proof='a'.repeat(64), placement={pipeline_id:'native-1',stage_id:'new',pipeline_name:'Internal',stage_name:'Incoming'};
 const people={revision:proof,can_link_contact:false,can_assign_responsible:true,responsible_id:null};
 const row={kommo_lead_id:7,name:'Staff deal',pipeline_id:10,status_id:11,pipeline_name:'Saved Kommo',stage_name:'Saved'};
 window.staffDealWrites=[];
 const response=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
 window.fetch=async(input,request={})=>{
  const u=new URL(input,location.origin);
  if(u.pathname==='/api/platform/crm/deal-view-preferences')return response({source:'all',mode:'table',pipeline:'all',hidden_native_stages:[]});
  if(u.pathname==='/api/platform/crm/deal-board-preferences')return response({catalog:[],move_stage_sources:[],move_stage_targets:[]});
  if(u.pathname==='/api/platform/crm/native/deals'){
   if(u.searchParams.has('options'))return response({workflows:[{...placement,color:'#125499',can_place_kommo:moveAllowed,can_manage_columns:false}],members:[{telegram_id:77,display_name:'Staff'}]});
   return response({deals:[],next_offset:null});
  }
  if(u.pathname==='/api/platform/crm/deals')return response({deals:[row],total:1});
  if(u.pathname==='/api/platform/crm/deal'){
   window.tenantTaskFlow={capture:()=>({}),current:()=>true,identity:()=>({expected_tenant_id:profile.member.tenant_id,expected_user_id:profile.member.telegram_id}),sourceActions:()=>({view:true}),api:window.fetch,read:async()=>({sources:[]})};
   return response({deal:{...row,...(writable?{native_placement_revision:proof,offline_people:people}:{})}});
  }
  if(u.pathname==='/api/platform/crm/deals/native-placement'){staffDealWrites.push(JSON.parse(request.body));return response({lead_id:'7',native_placement_revision:proof,native_placement:placement});}
  if(u.pathname==='/api/platform/crm/deals/customer'){staffDealWrites.push(JSON.parse(request.body));return response({offline_people:{...people,responsible_id:'77'}});}
  return base(input,request);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
 for(const [writable,moveAllowed] of [[true,true],[true,false],[false,false]]){
  const page=await browser.newPage({viewport:{width:1440,height:900}});page.setDefaultTimeout(8000);
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+staffFixture.toString()+')('+writable+','+moveAllowed+');');
  const script=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8').replace(/<\/script/gi,'<\\/script');
  const shell=html().replace('</body>',()=>'<script>'+script+'</script></body>');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  await page.getByText('Staff deal',{exact:true}).click();
  const modal=page.locator('#dealModal');
  await modal.getByRole('heading',{name:'Staff deal',exact:true}).waitFor();
  const menu=modal.getByRole('button',{name:'Действия',exact:true});
  assert.equal(await menu.count(),0,'retained toolbar has no menu when delete is not granted');
  assert.equal(await modal.getByRole('button',{name:'Редактировать',exact:true}).count(),0);
  assert.equal(await modal.getByRole('button',{name:'Изменить этап',exact:true}).count(),0);
  assert.equal(await modal.getByRole('button',{name:'Удалить',exact:true}).count(),0);
  const stage=modal.getByRole('button',{name:'Этап сделки',exact:true});
  if(writable){
   const editor=modal.locator('[data-deal-edit-action]');
   await editor.waitFor();
   await editor.focus();
   await page.waitForFunction(()=>document.activeElement?.matches('[data-deal-edit-action]'));
   if(moveAllowed){
    await stage.click();
    await modal.getByRole('option',{name:'Incoming',exact:true}).click();
    const success=page.locator('#crmSaveSuccess');
    await success.waitFor();
    assert.equal(await success.innerText(),'Успешно сохранено в Beintaskbot.');
    assert.equal(await modal.getByText('Этап сохранён внутри CRM.',{exact:true}).count(),0);
    assert.equal((await page.evaluate(()=>staffDealWrites))[0].stage_id,'new');
   }else{
    assert(await stage.isDisabled());
    assert.equal(await page.evaluate(()=>staffDealWrites.length),0);
   }
  }else{
   assert(await stage.isDisabled());
   assert.equal(await page.evaluate(()=>staffDealWrites.length),0);
  }
  await page.close();
 }
 console.log('PASS: retained staff uses inline edit and stage, never gains delete; read-only has no menu');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
