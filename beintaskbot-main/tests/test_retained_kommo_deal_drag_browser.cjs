const {chromium}=require('../.support-test-deps/node_modules/playwright');
const assert=require('node:assert/strict'),fs=require('node:fs');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');

function retainedFixture({selected,canUpdate=true}){
 const f=taskFlowFixture;
 f.profile.member.role='manager';f.profile.integrations=[{provider:'kommo',status:'not_connected'}];
 f.profile.capabilities.actions.deals.update=canUpdate;
 const stage={
  one:{pipeline_id:'sales',pipeline_name:'Sales',stage_id:'new',stage_name:'New',can_place_kommo:true},
  two:{pipeline_id:'sales',pipeline_name:'Sales',stage_id:'review',stage_name:'Review',can_place_kommo:true},
  restricted:{pipeline_id:'sales',pipeline_name:'Sales',stage_id:'private',stage_name:'Private',can_place_kommo:false},
  duplicate:{pipeline_id:'other',pipeline_name:'Other',stage_id:'review',stage_name:'Review',can_place_kommo:true},
 };
 const initial='a'.repeat(64),next='b'.repeat(64);
 let current=stage.one,currentRev=initial;
 const events=[];
 const snapshot=(id,revision)=>({kommo_lead_id:id,name:id===1?'Retained manager deal':'Unverified retained deal',
   pipeline_id:31,status_id:41,native_placement:current,native_placement_revision:revision});
 const base=window.fetch,reply=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
 window.retainedDrag={writes:[],external:[],releases:[],held:false,fail:false};
 window.fetch=async(input,opt={})=>{
   const url=new URL(input,location.href),method=opt.method||'GET',path=url.pathname;
   if(path==='/api/platform/crm/deal-board-preferences')retainedDrag.external.push(path);
   if(path==='/api/platform/crm/deal-view-preferences'&&method==='GET'){
     return reply({success:true,source:'all',mode:'kanban',pipeline:selected?'native|sales':'all',hidden_native_stages:[]});
   }
   if(path==='/api/platform/crm/native/deals'&&url.searchParams.get('options')==='1')
     return reply({success:true,workflows:Object.values(stage)});
   if(path==='/api/platform/crm/native/deals')return reply({success:true,deals:[]});
   if(path==='/api/platform/crm/deals'){
     if(url.searchParams.get('refresh'))retainedDrag.external.push(path+'?refresh');
     return reply({success:true,deals:[snapshot(1,currentRev),snapshot(2,null)],total:2});
   }
   if(path==='/api/platform/crm/deal'&&url.searchParams.get('feed')==='1')
     return reply({success:true,deal:{...snapshot(1,currentRev),stage_name:current.stage_name,feed_events:events}});
   if(path==='/api/platform/crm/deals/native-placement'){
     const cmd=JSON.parse(opt.body);
     retainedDrag.writes.push({cmd,intent:Object.fromEntries(url.searchParams)});
     if(retainedDrag.held)await new Promise(resolve=>retainedDrag.releases.push(resolve));
     if(retainedDrag.fail)return reply({success:false,error:'Fixture move denied'},409);
     if(!canUpdate||cmd.lead_id!=='1'||cmd.pipeline_id!=='sales'||cmd.revision!==currentRev||
       ![stage.one.stage_id,stage.two.stage_id].includes(cmd.stage_id))return reply({success:false,error:'Forbidden target'},403);
     const previous=current;
     current=cmd.stage_id===stage.two.stage_id?stage.two:stage.one;currentRev=next;
     const event={id:'placement-1',kind:'stage_changed',stage_from:previous.stage_name,stage_to:current.stage_name,actor:'Rufat'};
     events.unshift(event);
     return reply({success:true,lead_id:'1',native_placement_revision:next,native_placement:current,feed_event:event});
   }
   if(method!=='GET')retainedDrag.external.push(path);
   return base(input,opt);
 };
}

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||undefined,headless:true});
 try{
   for(const selected of [true,false]){
     const page=await browser.newPage({viewport:{width:1700,height:930}});
     await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+retainedFixture.toString()+')('+JSON.stringify({selected})+')');
     const shell=html().replace('</body>',()=>'<script>'+fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8').replace(/<\/script/gi,'<\\/script')+'</script></body>');
     await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:shell}):route.abort());
     await page.goto('https://fixture.test/app?view=deals&lang=ru');
     const card=page.locator('[data-deal-open-surface="1"][data-deal-source="kommo"]');
     const column=(pipeline,stage)=>page.locator(`[data-native-pipeline="${pipeline}"][data-native-stage="${stage}"]`);
     await card.waitFor();
     assert.equal(await card.getAttribute('draggable'),'true');
     assert.equal(await page.locator('[data-deal-open-surface="2"]').getAttribute('draggable'),'false');
     assert.equal(await card.locator('select').count(),0,'the retained card gets no extra stage selector');
     if(selected)assert.equal(await column('other','review').count(),0);
     else {
       assert.equal(await column('other','review').count(),1);
       await card.dragTo(column('other','review'));
       assert.equal(await page.evaluate(()=>retainedDrag.writes.length),0,'same stage name and ID in another pipeline cannot move');
     }
     await card.dragTo(column('sales','private'));
     assert.equal(await page.evaluate(()=>retainedDrag.writes.length),0,'displayed but ungranted stage cannot move');
     await page.evaluate(()=>{retainedDrag.held=true;});
     await card.dragTo(column('sales','review'));
     await column('sales','review').locator('[data-deal-open-surface="1"] [data-retained-deal-move-spinner]').waitFor();
     const [write]=await page.evaluate(()=>retainedDrag.writes);
     assert.deepEqual(write.cmd,{lead_id:'1',pipeline_id:'sales',stage_id:'review',revision:'a'.repeat(64)});
     assert.equal(write.intent.expected_user_id,'11');
     assert.match(write.intent.expected_tenant_id,/^[0-9a-f-]{36}$/);
     await page.evaluate(()=>{retainedDrag.held=false;retainedDrag.releases.shift()();});
     await page.locator('[data-retained-deal-move-spinner]').waitFor({state:'detached'});
     assert.equal(await column('sales','review').locator('[data-deal-open-surface="1"]').count(),1);
     await page.evaluate(()=>{retainedDrag.fail=true;});
     await card.dragTo(column('sales','new'));
     await page.getByText('Fixture move denied').waitFor();
     assert.equal(await column('sales','review').locator('[data-deal-open-surface="1"]').count(),1);
     assert.equal(await page.evaluate(()=>retainedDrag.writes.length),2,'reject/refresh never replays a write');
     assert.deepEqual(await page.evaluate(()=>retainedDrag.external),[],'no provider board operations in offline Kanban');
     await card.click();
     const deal=page.locator('#dealModal');
     await deal.getByRole('tab',{name:'Лента',exact:true}).click();
     const history=deal.locator('[data-deal-event="stage_changed"]');
     await history.getByText(/New → Review.*Rufat/).waitFor();
     assert.equal(await history.count(),1,'the rejected move neither records nor duplicates history');
     await page.close();
   }
   const denied=await browser.newPage({viewport:{width:1400,height:900}});
   await denied.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+retainedFixture.toString()+')({canUpdate:false})');
   await denied.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html()}):route.abort());
   await denied.goto('https://fixture.test/app?view=deals&lang=ru');
   const forbidden=denied.locator('[data-deal-open-surface="1"]');
   await forbidden.waitFor();assert.equal(await forbidden.getAttribute('draggable'),'false');
   assert.deepEqual(await denied.evaluate(()=>retainedDrag.writes),[]);
   await denied.close();
   console.log('PASS retained deal board uses only scoped CRM placement, selected/All, exact stages, denied/unverified, spinner and rollback');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
