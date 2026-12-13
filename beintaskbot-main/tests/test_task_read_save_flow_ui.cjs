process.env.TZ='Asia/Baku';
const assert=require('node:assert/strict');
const {JSDOM,VirtualConsole}=require(process.env.SUPPORT_CASES_JSDOM||'../.support-test-deps/node_modules/jsdom');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const settle=async()=>{for(let i=0;i<12;i++)await new Promise(resolve=>setTimeout(resolve,0));};
async function mount(config={},url='https://fixture.test/app?view=tasks&lang=ru'){
 const errors=[],console=new VirtualConsole();console.on('jsdomError',error=>errors.push(error.message));
 const dom=new JSDOM(appHtml(),{url,runScripts:'dangerously',pretendToBeVisual:true,virtualConsole:console,beforeParse(window){window.Response=Response;window.Headers=Headers;window.Request=Request;window.matchMedia=()=>({matches:false,addEventListener(){}});window.eval('('+installFixture.toString()+')('+JSON.stringify(config)+')');}});await settle();return{w:dom.window,d:dom.window.document,f:dom.window.taskFlowFixture,errors};
}
const el=(b,id)=>b.d.getElementById(id),posts=b=>b.f.calls.filter(row=>row.method==='POST'&&!row.path.endsWith('/task-view-preferences'));
async function create(b,source){
 const select=el(b,'taskFeedSource');
 if(select.value!==source){
  select.value=source;select.dispatchEvent(new b.w.Event('change'));await settle();
 }
 assert.equal(select.value,source);
 el(b,'nativeTaskCreate').click();await settle();
 assert.equal(el(b,'taskSourceModal'),null);
 assert(el(b,source==='native'?'nativeTaskModal':'tenantTaskModal').classList.contains('show'));
 if(source==='native')el(b,'nativeTaskDue').value='2031-01-01T10:00';
}
async function refreshProfile(b,change){change(b.f);b.w.tenantRequestCoordinator.reset();await b.w.tenantReloadProfile();await settle();}
const tests=[];function test(name,fn){tests.push([name,fn]);}
test('Unlinked task shows the deal picker, persists selection, and shows it again after detaching',async()=>{
 const b=await mount();try{
  const row=b.f.native[0], selector='[data-task-deal-search]';
  delete row.deal_id;delete row.deal_title;
  await b.w.tenantTaskFlow.open('native',row.id);await settle();
  assert.equal(b.d.querySelector(selector).disabled,true,'older server cannot confirm a link');
  row.task_deal_binding={editable:true,linked:false,link:null,revision:'verified'};
  await b.w.tenantTaskFlow.open('native',row.id);await settle();
  const search=b.d.querySelector(selector);
  assert(search&&!search.disabled);search.value='Sales';search.focus();
  for(let i=0;i<50&&!b.d.querySelector('.task-deal-results button');i++)await new Promise(r=>setTimeout(r,10));
  b.d.querySelector('.task-deal-results button').click();await settle();
  assert.equal(row.task_deal_binding.link.id,b.f.deal);
  await b.w.tenantTaskFlow.open('native',row.id);await settle();
  assert(b.d.querySelector('.task-deal-binding a'));
  b.d.querySelector('.task-deal-detach').click();await settle();
  assert.equal(row.task_deal_binding.linked,false);
  assert.equal(b.d.querySelector(selector).disabled,false);
 }finally{b.w.close();}
});
test('All sources keeps both authorized feeds and does not become a task identity',async()=>{
 const b=await mount({taskSource:'all'});try{
  assert.equal(el(b,'taskFeedSource').value,'all');
  assert.equal(el(b,'nativeTasksList').closest('.task-source-panel').hidden,true);
  assert.equal(el(b,'tasksList').closest('.task-source-panel').hidden,true);
  assert.equal(el(b,'allTasksList').closest('.task-source-panel').hidden,false);
  assert.match(el(b,'allTasksList').textContent,/PRIVATE task A/);
  assert.match(el(b,'allTasksList').textContent,/Saved external task/);
  assert.equal(el(b,'allTasksList').querySelectorAll('[data-task-flow-open]').length,2);
  await b.w.tenantTaskFlow.open('kommo','9007199254740993');
  assert.equal(new URL(b.w.location.href).searchParams.get('task_source'),'kommo');
  assert.equal(el(b,'taskFeedSource').value,'all');
  el(b,'taskFlowCard').querySelector('[data-task-card-close]').click();
  const start=b.f.calls.length;
  el(b,'taskStatus').value='completed';el(b,'taskStatus').dispatchEvent(new b.w.Event('change'));
  for(let i=0;i<80&&b.f.calls.slice(start).filter(call=>call.url.includes('status=completed')).length<2;i++)await new Promise(r=>setTimeout(r,10));
  const reads=b.f.calls.slice(start).map(c=>new URL(c.url,'https://fixture.test')).filter(u=>u.searchParams.get('status')==='completed');
  assert.deepEqual([...new Set(reads.map(u=>u.searchParams.get('source')))].sort(),['kommo','native']);
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('task tabs mount only on demand and dispose immediately on switch or close',async()=>{
 const b=await mount();try{
  const calls=[];
  function fake(key){return {mount(host,opts){
   calls.push('mount:'+key);assert(opts.isCurrent());
   const spinner=b.d.createElement('i');spinner.className='spinner';host.append(spinner);
   return {[key==='company'?'destroy':'release'](){assert(!opts.isCurrent());calls.push('release:'+key);}};
  }};}
  b.w.tenantTaskDialogTab=fake('dialog');b.w.tenantTaskCompanyTab=fake('company');
  await b.w.tenantTaskFlow.open('native',b.f.task);
  assert.deepEqual(calls,[]);assert(!el(b,'taskFlowCardBody').hidden);
  el(b,'task-detail-tab-dialog').click();assert(el(b,'taskFlowCardBody').hidden);
  assert(el(b,'taskAlternatePanel').querySelector('.spinner'));assert.deepEqual(calls,['mount:dialog']);
  el(b,'task-detail-tab-company').click();assert.deepEqual(calls,['mount:dialog','release:dialog','mount:company']);
  el(b,'taskFlowCard').querySelector('[data-task-card-close]').click();
  assert.deepEqual(calls,['mount:dialog','release:dialog','mount:company','release:company']);
  assert(el(b,'taskAlternatePanel').hidden);
 }finally{b.w.close();}
});
test('customer name and phone share one read-only field that opens only an exact linked contact',async()=>{
 const b=await mount();try{
  const row=b.f.native[0], id='00000000-0000-4000-8000-000000000851';
  Object.assign(row,{customer_name:'Linked customer',customer_phone:'+994501234567',customer_revision:'rev-1',can_edit_customer:true});
  const calls=[];
  b.w.tenantContactsDirectory={openNative:(ref,options)=>calls.push([ref,options.editOnOpen,options.returnToOrigin,options.isCurrent()])};
  await b.w.tenantTaskFlow.open('native',b.f.task);
  const group=()=>el(b,'taskFlowCardBody').querySelector('[data-task-customer]');
  assert.equal(group().querySelector('[data-task-contact-search]').value,'+994501234567');
  assert.equal(group().querySelector('a'),null,'do not guess a contact from a phone');
  row.related_contact={id,name:'Linked customer',ordinary_read:true};
  await b.w.tenantTaskFlow.open('native',b.f.task,{push:false});
  assert.equal(group().querySelectorAll('input,textarea').length,0);
  assert.equal(el(b,'taskFlowCardActions').querySelector('[data-task-open-contact]'),null);
  const link=group().querySelector('[data-task-customer-link]');
  assert.equal(link.textContent,'Linked customer · +994501234567');
  link.click();assert.deepEqual(calls,[[id,true,true,true]]);
  assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);
  assert.equal(posts(b).length,0);
 }finally{b.w.close();}
});
test('task contact unlinks without deleting the customer and searching attaches only the selected exact record',async()=>{
 const b=await mount();try{
  const row=b.f.native[0],previous='00000000-0000-4000-8000-000000000851', next='00000000-0000-4000-8000-000000000852';
  const customer={id:next,display_name:'Replacement',phone:'+994509000200'};
  Object.assign(row,{related_contact:{id:previous,name:'Old contact'},customer_name:'Old contact',customer_phone:'+994509000100'});
  const original=b.w.fetch,sent=[];
  b.w.fetch=(path,options={})=>{
   const url=new URL(String(path),b.w.location.href),body=options.body&&JSON.parse(options.body);
   if(url.searchParams.has('customer_search')){
    assert.equal(url.searchParams.get('task_id'),b.f.task);
    return Promise.resolve(new Response(JSON.stringify({success:true,customers:[customer]})));
   }
   if(body?.action==='set_contact'){
    sent.push(body);
    // The actual native task endpoint requires the current identity in the JSON
    // body, not just the query string, before a link can be changed.
    if(body.expected_tenant_id!==b.f.A||body.expected_user_id!=='11')
      return Promise.resolve(new Response(JSON.stringify({success:false,error:'task_context_changed'}),{status:409}));
    const contact=body.contact_id===null?null:customer;
    const updated_at='2026-11-03T01:0'+sent.length+':00+00:00';
    Object.assign(row,{updated_at,contact_id:contact?.id??null,
      related_contact:contact?{id:contact.id,name:contact.display_name,ordinary_read:true}:null,
      customer_name:contact?.display_name||'',customer_phone:contact?.phone||''});
    return Promise.resolve(new Response(JSON.stringify({success:true,task_id:b.f.task,updated_at,contact})));
   }
   return original(path,options);
  };
  await b.w.tenantTaskFlow.open('native',b.f.task);
  const originalVersion=row.updated_at, url=b.w.location.href;
  const profileReads=()=>b.f.calls.filter(c=>c.path==='/api/platform/me').length;
  const beforeProfileReads=profileReads();
  b.d.querySelector('[data-task-contact-detach]').click();await settle();
  assert.equal(sent[0].contact_id,null);assert.equal(sent[0].expected_updated_at,originalVersion);
  assert.deepEqual([sent[0].expected_tenant_id,sent[0].expected_user_id],[b.f.A,'11']);
  const field=b.d.querySelector('[data-task-contact-search]');assert.ok(field);assert.equal(field.value,'');
  assert.equal(b.d.querySelector('[data-task-customer-link]'),null);
  field.value='509000200';field.dispatchEvent(new b.w.Event('input'));
  await new Promise(resolve=>setTimeout(resolve,320));await settle();
  b.d.querySelector('[data-task-contact-matches] button').click();await settle();
  assert.equal(sent[1].contact_id,next);assert.equal(sent[1].expected_updated_at,'2026-11-03T01:01:00+00:00');
  assert.match(b.d.querySelector('[data-task-customer-link]').textContent,/Replacement.*994509000200/);
  assert.equal(b.d.querySelector('[data-task-contact-search]'),null);
  assert.deepEqual([sent[1].expected_tenant_id,sent[1].expected_user_id],[b.f.A,'11']);
  assert.equal(sent.length,2);
  assert.equal(el(b,'crmSaveSuccess').textContent,'Успешно сохранено в BeinOne.');
  assert.doesNotMatch(el(b,'taskFlowCardNotice').textContent,/Текущий статус/);
  assert.equal(profileReads(),beforeProfileReads,'no profile reload on successful link or detach');
  assert.equal(b.w.location.href,url,'task stays open at the same URL');
  el(b,'taskFlowCard').querySelector('[data-task-card-close]').click();
  await b.w.tenantTaskFlow.open('native',b.f.task,{push:false});
  assert.match(b.d.querySelector('[data-task-customer-link]').textContent,/Replacement.*994509000200/);
  assert.equal(posts(b).length,0,'no other records are written');
 }finally{b.w.close();}
});
test('Kommo task chooses and unlinks only a locally saved customer without navigating',async()=>{
 const b=await mount({taskSource:'kommo'});try{
  const row=b.f.kommo[0],rev='a'.repeat(64),cid='00000000-0000-4000-8000-000000000852';
  const customer={id:cid,display_name:'Local replacement',phone:'+994509000200'};
  Object.assign(row,{customer_name:'Old cached customer',customer_phone:'+994509000100',customer_revision:rev,can_link_customer:true});
  const original=b.w.fetch,updates=[];
  b.w.fetch=(path,options={})=>{
   const url=new URL(String(path),b.w.location.href);
   if(url.pathname!=='/api/platform/crm/tasks/customer')return original(path,options);
   assert.equal(url.searchParams.get('expected_tenant_id'),b.f.A);
   assert.equal(url.searchParams.get('expected_user_id'),'11');
   if(options.method==='GET'){
    assert.equal(url.searchParams.get('task_id'),row.id);assert.equal(url.searchParams.get('source'),'kommo');
    return Promise.resolve(new Response(JSON.stringify({success:true,customers:[customer]})));
   }
   assert.equal(options.method,'PUT');
   const write=JSON.parse(options.body);updates.push(write);
   assert.equal(write.action,'set_contact');assert.equal(write.source,'kommo');assert.equal(write.task_id,row.id);
   assert.equal(write.expected_customer_revision,row.customer_revision);
   const contact=write.contact_id===cid?customer:null;
   const next={contact_id:contact?.id??null,customer_revision:(contact?'b':'c').repeat(64),
     customer_name:contact?.display_name||'',customer_phone:contact?.phone||'',
     related_contact:contact?{id:cid,name:customer.display_name,ordinary_read:true}:null,can_link_customer:true};
   Object.assign(row,next);
   return Promise.resolve(new Response(JSON.stringify({success:true,task:{id:row.id,...next}})));
  };
  await b.w.tenantTaskFlow.open('kommo',row.id);const url=b.w.location.href;
  const input=b.d.querySelector('[data-task-contact-search]');input.value='509000200';input.dispatchEvent(new b.w.Event('input'));
  await new Promise(resolve=>setTimeout(resolve,320));await settle();
  b.d.querySelector('[data-task-contact-matches] button').click();await settle();
  assert.equal(updates[0].contact_id,cid);assert.match(b.d.querySelector('[data-task-customer-link]').textContent,/Local replacement/);
  b.d.querySelector('[data-task-contact-detach]').click();await settle();
  assert.equal(updates[1].contact_id,null);assert.equal(updates.length,2);assert.equal(b.w.location.href,url);
  assert.equal(b.d.querySelector('[data-task-contact-search]').value,'');
  assert.equal(el(b,'crmSaveSuccess').textContent,'Успешно сохранено в BeinOne.');
  assert.equal(posts(b).length,0,'no Kommo endpoint is written');
  row.can_link_customer=false;await b.w.tenantTaskFlow.open('kommo',row.id,{push:false});
  assert.equal(b.d.querySelector('[data-task-contact-search]'),null);
 }finally{b.w.close();}
});
test('native card edits fields directly, no second editor, and verifies the saved version',async()=>{
 const b=await mount();try{
  await b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  const get=attr=>b.d.querySelector('[data-native-card-'+attr+']');
  assert.equal(b.d.querySelector('[data-task-card-edit]'),null);
  assert.equal(el(b,'nativeTaskModal').classList.contains('show'),false);
  assert.equal(get('assignee').disabled,false);
  const area=b.d.querySelector('#taskFlowCardBody [data-task-description]');
  assert.equal(area.readOnly,false);assert.equal(area.value,'PRIVATE task A');
  area.value='Edited without a second window';area.dispatchEvent(new b.w.Event('input'));
  get('due').value='2031-01-02T10:15';get('due').dispatchEvent(new b.w.Event('input'));
  get('priority').value='urgent';get('priority').dispatchEvent(new b.w.Event('change'));
  get('assignee').value='11';get('assignee').dispatchEvent(new b.w.Event('change'));
  get('save').click();await settle();
  assert.equal(posts(b).length,1);const sent=posts(b)[0].body;
  assert.equal(sent.action,'update');assert.equal(sent.priority,'urgent');assert.equal(sent.responsible_id,'11');
  assert.equal(sent.expected_updated_at,'2026-11-03T00:00:00+00:00');
  assert.equal(sent.text,'Edited without a second window');assert.equal(sent.due_at,'2031-01-02T06:15:00.000Z');
  assert.equal(get('save').disabled,true);assert.equal(el(b,'taskFlowCardTitle').textContent,'Задача');assert.match(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,/Edited without/);
  assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);
  await b.w.tenantTaskFlow.open('native',b.f.task,{push:false});await settle();
  assert.equal(get('priority').value,'urgent');assert.equal(get('due').value,'2031-01-02T10:15');
 }finally{b.w.close();}
});
test('dialog task opens the full native card in place only after a current ordinary read',async()=>{
 const b=await mount();try{
  const flow=b.w.tenantTaskFlow,location=b.w.location.href;
  const doc={kind:'task',id:b.f.task,text:'Related projection',status:'open'};
  const show=(data,ctrl)=>flow.showContextTask(data,()=>!ctrl.signal.aborted,ctrl.signal);
  const modal=()=>el(b,'taskFlowCard');
  let ctrl=new b.w.AbortController(),start=b.f.calls.length;
  await show(doc,ctrl);
  assert.equal(b.f.calls.length,start);
  assert.match(modal().textContent,/Related projection/);
  ctrl.abort();
  ctrl=new b.w.AbortController();
  await show({...doc,native_card_available:true},ctrl);
  assert.match(modal().textContent,/PRIVATE task A/);
  assert.equal(b.w.location.href,location);
  assert(!modal().querySelector('[data-task-open-ordinary]'));
  ctrl.abort();
  ctrl=new b.w.AbortController();
  b.f.hold=url=>url.searchParams.get('task_id')===b.f.task;
  const pending=show({...doc,native_card_available:true},ctrl);
  await settle();assert.equal(b.f.pending.length,1);
  ctrl.abort();b.f.pending.shift()();await pending;
  assert.equal(modal().classList.contains('show'),false);
  assert.equal(posts(b).length,0);
 }finally{b.w.close();}
});
test('integration refresh timestamps retain task nodes, source, filters and open card; binding changes conceal',async()=>{
 const b=await mount();try{
  await refreshProfile(b,f=>{f.profile.integrations=[{provider:'kommo',status:'connected',account_domain:'fixture',connected_at:'2026-01-01',updated_at:'first',metadata:{account_id:'one'}}];});
  el(b,'taskSearch').value='PRIVATE';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));
  for(let i=0;i<200&&!b.f.calls.some(c=>c.url.includes('search=PRIVATE'));i++)await new Promise(r=>setTimeout(r,10));
  await settle();
  await b.w.tenantTaskFlow.open('native',b.f.task);
  const node=el(b,'nativeTasksList').firstChild,card=el(b,'taskFlowCardBody').firstChild,count=b.f.calls.filter(c=>c.url.includes('flow=1')).length,source=el(b,'taskFeedSource').value;
  await refreshProfile(b,f=>{f.profile.integrations[0].updated_at='later';});
  assert.equal(el(b,'nativeTasksList').firstChild,node);assert.equal(el(b,'taskFlowCardBody').firstChild,card);
  assert.equal(el(b,'taskSearch').value,'PRIVATE');assert.equal(el(b,'taskFeedSource').value,source);
  assert.equal(b.f.calls.filter(c=>c.url.includes('flow=1')).length,count,'timestamp-only profile never reloads task sources');
  b.f.profile.integrations[0].connected_at='new-generation';b.w.document.dispatchEvent(new b.w.CustomEvent('tenant-profile',{detail:JSON.parse(JSON.stringify(b.f.profile))}));
  assert.equal(node.isConnected,false);assert.equal(card.isConnected,false,'connection change conceals old card synchronously');
  await settle();assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('ordinary background reload keeps existing filtered nodes mounted until response',async()=>{
 const b=await mount();try{
  el(b,'taskSearch').value='PRIVATE';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));
  const node=el(b,'nativeTasksList').firstChild;b.f.hold=url=>url.searchParams.get('flow')==='1'&&url.searchParams.get('source')==='native';
  const refresh=b.w.tenantTaskFlow.refreshSource('native');await settle();assert.equal(el(b,'nativeTasksList').firstChild,node);
  assert.equal(b.f.pending.length,1);b.f.pending.shift()();await refresh;assert.equal(el(b,'taskSearch').value,'PRIVATE');assert.match(el(b,'nativeTasksList').textContent,/PRIVATE task A/);assert.equal(posts(b).length,0);
 }finally{b.w.close();}
});
test('native cache-refresh event reads only native tasks and rejects foreign actor or tenant',async()=>{
 const b=await mount({nativeOnly:true});try{
  b.f.native[0].text='Fresh cache-only native task';let start=b.f.calls.length;
  const emit=detail=>b.d.dispatchEvent(new b.w.CustomEvent('tenant-crm-cache-refresh',{detail}));
  emit({resource:'tasks',tenant_id:b.f.A,expected_user_id:'11'});await settle();
  assert.match(el(b,'nativeTasksList').textContent,/Fresh cache-only native task/);
  const reads=b.f.calls.slice(start);assert.equal(reads.length,1);const url=new URL(reads[0].url,'https://fixture.test');assert.equal(url.pathname,'/api/platform/crm/tasks');assert.equal(url.searchParams.get('source'),'native');assert.equal(url.searchParams.get('flow'),'1');assert.equal(url.searchParams.has('refresh'),false);
  start=b.f.calls.length;emit({resource:'tasks',tenant_id:b.f.A,expected_user_id:'22'});emit({resource:'tasks',tenant_id:b.f.B,expected_user_id:'11'});await settle();assert.equal(b.f.calls.length,start);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('verified isolated reviewer can read both task sources; unsigned synthetic IDs remain blocked',async()=>{
 for(const config of [{reviewerActor:-1234567890,verifiedReviewer:true},{reviewerActor:-1234567890},{reviewerActor:0,verifiedReviewer:true},{reviewerActor:-1234567890,verifiedReviewer:true,manager:true}]){
  const b=await mount(config);try{
   const valid=config.verifiedReviewer===true&&config.reviewerActor<0&&!config.manager;
   assert.equal(b.w.tenantTaskFlow.ready(),valid);
   const reads=b.f.calls.filter(row=>row.url.includes('flow=1'));
   if(valid){assert(reads.length>=2,'both bounded sources load');for(const read of reads)assert.equal(new URL(read.url,'https://fixture.test').searchParams.get('expected_user_id'),String(config.reviewerActor));
    assert.equal(el(b,'nativeTaskCount').textContent,'Задач: 1 / 1');assert.equal(el(b,'kommoTaskCount').textContent,'Задач: 1 / 1');
    await b.w.tenantTaskFlow.open('kommo','9007199254740993');await settle();assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Saved external task');
    await create(b,'native');assert.equal(el(b,'nativeTaskResponsible').querySelector('option[value=\"'+config.reviewerActor+'\"]').textContent,'Marketplace reviewer');
    await refreshProfile(b,f=>{delete f.profile.capabilities.moderation_reviewer;});assert.equal(b.w.tenantTaskFlow.ready(),false,'revocation clears readiness');
   }else assert.equal(reads.length,0,'no task read from invalid synthetic identity');
   assert.equal(posts(b).length,0,'read-only navigation sends no writes');assert.deepEqual(b.errors,[]);
  }finally{b.w.close();}
 }
});
test('pending reviewer commands reject foreign assignees, changed contexts and revoked verification',async()=>{
 const b=await mount({empty:true,reviewerActor:-1234567890,verifiedReviewer:true});try{
  const flow=b.w.tenantTaskFlow,command={request_id:'00000000-0000-0000-0000-000000000999',deal_id:b.f.deal,text:'Held reviewer intent',responsible_id:-1234567890,due_at:null};
  flow.savePending('native',command);assert(flow.pending('native'));
  flow.savePending('native',{...command,responsible_id:-1234567891});assert.equal(flow.pending('native'),null);
  flow.savePending('native',command);await refreshProfile(b,f=>{delete f.profile.capabilities.moderation_reviewer;});assert.equal(flow.pending('native'),null);
  await refreshProfile(b,f=>{f.profile.capabilities.moderation_reviewer=true;f.profile.member.active=false;});assert.equal(flow.pending('native'),null);
  await refreshProfile(b,f=>{f.profile.member.active=true;f.profile.member.role='manager';});assert.equal(flow.pending('native'),null);
  await refreshProfile(b,f=>{f.profile.member.role='owner';f.profile.member.telegram_id=-1234567891;});assert.equal(flow.pending('native'),null);
  await refreshProfile(b,f=>{f.profile.member.telegram_id=-1234567890;f.profile.member.tenant_id=f.B;});assert.equal(flow.pending('native'),null);
  assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('reviewer assignment options cannot substitute another synthetic actor',async()=>{
 const b=await mount({reviewerActor:-1234567890,verifiedReviewer:true,reviewerOptionActor:-1234567891});try{
  await create(b,'native');assert.equal(el(b,'nativeTaskSave').disabled,true);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('native task create and edit show read-only client context without changing its write source',async()=>{
 const created=await mount({empty:true});try{await created.w.tenantTaskFlow.createForNativeDeal({id:created.f.deal,title:'Sales deal'},()=>true);await settle();assert.equal(el(created,'nativeTaskDeal').type,'hidden');assert.equal(el(created,'nativeTaskDealContext').hidden,false);assert.equal(el(created,'nativeTaskDealLink').textContent,'#'+created.f.deal);assert.equal(el(created,'nativeTaskCustomerValue').textContent,'Client A · +994501234567');assert.equal(el(created,'nativeTaskCustomerPhone').value,'+994501234567');assert.equal(el(created,'nativeTaskCustomerPhone').parentElement.hidden,true);assert.equal(el(created,'nativeTaskCustomerPhone').readOnly,false);el(created,'nativeTaskText').value='New task';el(created,'nativeTaskDue').value='2031-01-01T10:00';el(created,'nativeTaskResponsible').value='22';el(created,'nativeTaskResponsible').dispatchEvent(new created.w.Event('change'));el(created,'nativeTaskForm').requestSubmit();await settle();const write=posts(created).at(-1);assert.equal(write.path,'/api/platform/crm/native/tasks');assert.equal(write.body.text,'New task');assert.equal(write.body.deal_id,created.f.deal);assert.equal(Object.hasOwn(write.body,'contact_name'),false);assert.equal(Object.hasOwn(write.body,'contact_phone'),false);assert.deepEqual(created.errors,[]);}finally{created.w.close();}
 const edited=await mount();try{await edited.w.tenantTaskFlow.open('native',edited.f.task);await settle();await edited.w.tenantTaskFlow.edit(edited.f.task);await settle();assert.equal(el(edited,'nativeTaskCustomerValue').textContent,'Client A · +994501234567');assert.equal(el(edited,'nativeTaskCustomerPhone').value,'+994501234567');assert.equal(el(edited,'nativeTaskText').value,'PRIVATE task A');assert.equal(el(edited,'nativeTaskAuthor'),null);assert.equal(posts(edited).length,0);assert.deepEqual(edited.errors,[]);}finally{edited.w.close();}
});
test('standalone native task submits without a deal and keeps the reason and priority',async()=>{
 const b=await mount({empty:true,standalone:true});try{
  await create(b,'native');assert.equal(el(b,'nativeTaskDeal').value,'');
  assert.equal(el(b,'nativeTaskAuthor'),null);
  assert.equal(el(b,'nativeTaskDeal').type,'hidden');assert.equal(el(b,'nativeTaskDealContext').hidden,true);
  el(b,'nativeTaskText').value='Standalone follow-up';
  assert.deepEqual([...el(b,'nativeTaskForm').querySelectorAll('[required]')].map(node=>node.id),['nativeTaskResponsible','nativeTaskDue','nativeTaskText']);
  el(b,'nativeTaskDue').value='';assert.equal(el(b,'nativeTaskDue').validity.valueMissing,true);el(b,'nativeTaskDue').value='2031-01-01T10:00';
  for(const [id,value] of [['nativeTaskCustomerPhone','+994509123456']]){const input=el(b,id);assert.equal(input.readOnly,false);input.value=value;input.dispatchEvent(new b.w.Event('input',{bubbles:true}));}
  await b.w.tenantTaskBridge.refreshOptions();
  assert.equal(el(b,'nativeTaskCustomer').querySelectorAll('input').length,1);assert.equal(el(b,'nativeTaskCustomerPhone').value,'+994509123456');
  el(b,'nativeTaskPriority').value='high';el(b,'nativeTaskReason').value='Requested by the customer';
  el(b,'nativeTaskResponsible').value='22';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));
  el(b,'nativeTaskForm').requestSubmit();await settle();
  assert.equal(posts(b).length,1);assert.equal(posts(b)[0].body.deal_id,null);
  assert.equal(Object.hasOwn(posts(b)[0].body,'customer_name'),false);assert.equal(Object.hasOwn(posts(b)[0].body,'customer_phone'),false);assert.equal(Object.hasOwn(posts(b)[0].body,'customer_contact_id'),false);
  assert.equal(Object.hasOwn(posts(b)[0].body,'created_by'),false);assert.equal(posts(b)[0].body.priority,'high');assert.equal(posts(b)[0].body.creation_reason,'Requested by the customer');
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('related deal opens above the task card and the deal can reopen the task',async()=>{
 const b=await mount();try{
  b.f.native[0].related_deal_id=b.f.deal;
  await b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  let opened;
  b.w.tenantTaskBridge.restoreOrigin=(type,id,options)=>{
    assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);assert.equal(options.fromTask,true);
    opened={type,id};
  };
  b.d.querySelector('[data-task-open-deal]').click();
  assert.deepEqual(opened,{type:'deal',id:b.f.deal});
  await b.w.tenantTaskFlow.openFromLink('native',b.f.task);await settle();
  assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('direct deal and reverse task links can be read without edit rights',async()=>{
 const b=await mount();try{
  Object.assign(b.f.native[0],{related_deal_id:b.f.deal,ordinary_deal_read:false});
  await b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  b.d.querySelector('[data-task-open-deal]').click();await settle();
  assert.equal(el(b,'taskFlowCardTitle').textContent,'Scoped Deal');
  assert.match(el(b,'taskFlowCardBody').textContent,/Только просмотр.*One exact record/);
  assert.equal(el(b,'taskFlowCardActions').querySelector('[data-task-card-edit]'),null);
  await b.w.tenantTaskFlow.openLinkedTask(b.f.task,{kind:'deal',id:b.f.deal});await settle();
  assert.equal(el(b,'taskFlowCardTitle').textContent,'Задача');assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Scoped Task');
  assert.equal(el(b,'taskFlowCardActions').querySelector('[data-task-open-ordinary]'),null);
  assert.equal(el(b,'taskFlowCardActions').querySelector('[data-task-card-state]'),null);
  assert.equal(posts(b).length,0);
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('normal bootstrap and reload read two bounded sources; one explicit creation entry',async()=>{
 const b=await mount();try{assert.deepEqual(b.errors,[]);assert.equal(b.d.querySelectorAll('#view-tasks .crm-toolbar-actions .primary').length,1);assert.equal(el(b,'nativeTaskCount').textContent,'Задач: 1 / 1');assert.match(el(b,'nativeTaskCount').title,/1.*1.*загруженных/);assert.equal(el(b,'kommoTaskCount').textContent,'Задач: 1 / 1');assert.match(el(b,'kommoTaskCount').title,/1.*1.*загруженных/);assert.equal(el(b,'kommoTaskCount').getAttribute('aria-label'),el(b,'kommoTaskCount').title);assert(el(b,'kommoTaskCount').classList.contains('task-source-count'));assert.equal(b.f.calls.some(row=>/refresh=|full=/.test(row.url)),false);el(b,'tasksRefresh').click();await settle();for(const call of b.f.calls.filter(row=>row.url.includes('flow=1'))){const url=new URL(call.url,'https://fixture.test');assert.equal(url.searchParams.get('expected_tenant_id'),b.f.A);assert.equal(url.searchParams.get('expected_user_id'),'11');}assert.equal(posts(b).length,0);el(b,'nativeTaskCreate').click();await settle();assert.equal(el(b,'taskSourceModal'),null);assert.equal(el(b,'nativeTaskModal').classList.contains('show'),true);assert.equal(el(b,'tenantTaskModal').classList.contains('show'),false);}finally{b.w.close();}
});
test('bounded task count stays compact and preserves its accessible explanation',async()=>{
 const b=await mount({hasMore:true});try{const count=el(b,'kommoTaskCount');assert.equal(count.textContent,'Задач: 1 / 1 +');assert.match(count.title,/Есть ещё задачи/);assert.equal(count.getAttribute('aria-label'),count.title);el(b,'taskSearch').value='missing';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));assert.equal(count.textContent,'Задач: 0 / 1 +');}finally{b.w.close();}
});
test('a read-only selected source cannot fall through to a writable source',async()=>{
 const b=await mount({taskSource:'kommo'});try{
  b.f.flags.find(row=>row.source==='kommo').create=false;
  await b.w.tenantTaskFlow.refreshSource('kommo',{force:true});
  assert.equal(el(b,'taskFeedSource').value,'kommo');
  assert.equal(el(b,'nativeTaskCreate').disabled,true);
  b.w.tenantTaskFlow.openCreateForActiveSource();
  assert.equal(b.d.querySelector('#nativeTaskModal.show, #tenantTaskModal.show'),null);
  await create(b,'native');
  assert.equal(posts(b).length,0);
 }finally{b.w.close();}
});
test('the customer display on the fallback list opens the enclosing task, not a contact card',async()=>{
 const b=await mount();try{
 const calls=[],contact='00000000-0000-4000-8000-000000000851';b.w.tenantContactsDirectory={openNative:(id,options)=>calls.push([id,options.isCurrent()])};
 b.f.native[0]={...b.f.native[0],contact_card_id:contact,contact_name:'Client',phone:'+994000000000',deal_readable:true,company_name:'Example company'};
 await b.w.tenantTaskFlow.refreshSource('native');
 assert.equal(b.d.querySelector('#nativeTasksList [data-task-contact-open]'),null);
 const customer=b.d.querySelector('#nativeTasksList [data-task-client]');
 assert.equal(customer.querySelector('[data-card-client-name]').textContent,'Client');
 assert.equal(customer.querySelector('[data-card-client-phone]').textContent,'+994000000000');customer.click();await settle();
 assert.deepEqual(calls,[]);assert(b.d.querySelector('#taskFlowCard.show'));
 assert.equal(b.d.querySelector('#nativeTasksList [data-task-company-name]').textContent,'Example company');
 assert.match(el(b,'nativeTasksList').textContent,/Client/);assert.equal(posts(b).length,0);
 }finally{b.w.close();}
});
test('Kommo display title is readable and searchable without rewriting task text',async()=>{
 const b=await mount();try{
 b.f.kommo[0]={...b.f.kommo[0],text:'',display_title:'Cavab gözlənilir',task_type_name:'Cavab gözlənilir'};
 await b.w.tenantTaskFlow.refreshSource('kommo');
 const button=b.d.querySelector('#tasksList [data-task-flow-open]');assert.equal(button.textContent,'Cavab gözlənilir');button.click();await settle();
 assert.equal(el(b,'taskFlowCardTitle').textContent,'Задача');assert.equal(b.f.kommo[0].text,'');
 el(b,'taskSearch').value='Cavab';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));assert.match(el(b,'tasksList').textContent,/Cavab gözlənilir/);assert.equal(posts(b).length,0);
 }finally{b.w.close();}
});
test('loaded-window filtering, true empty, no matches and stale failure are different',async()=>{
 const b=await mount();try{el(b,'taskSearch').value='missing';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));assert.match(el(b,'nativeTasksList').textContent,/совпадений нет/);assert.match(el(b,'nativeTaskCount').textContent,/0.*1/);el(b,'taskSearch').value='';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));b.f.readErrors.native=true;await b.w.tenantTaskFlow.refreshSource('native');assert.match(el(b,'nativeTasksNotice').textContent,/ранее загруженный/);assert.match(el(b,'nativeTasksList').textContent,/PRIVATE task A/);b.f.readErrors.native=false;b.f.native=[];await b.w.tenantTaskFlow.refreshSource('native');assert.match(el(b,'nativeTasksList').textContent,/задач нет/);assert.equal(posts(b).length,0);}finally{b.w.close();}
});
test('native save validates and opens returned task ID, status and company-bound route',async()=>{
 const b=await mount({empty:true});try{await create(b,'native');el(b,'nativeTaskText').value='  Confirm exact task  ';el(b,'nativeTaskResponsible').value='22';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));el(b,'nativeTaskDue').value='2031-01-01T10:00';el(b,'nativeTaskForm').requestSubmit();el(b,'nativeTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(posts(b)[0].body.deal_id,null);assert.notEqual(posts(b)[0].body.request_id,b.f.task);assert.equal(el(b,'taskSavedNotice').hidden,true);assert.equal(el(b,'taskSavedNotice').textContent,'');assert.equal(el(b,'crmSaveSuccess').textContent,'Успешно сохранено в BeinOne.');assert.equal(el(b,'nativeTaskModal').classList.contains('show'),false);assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Confirm exact task');const url=new URL(b.w.location.href);assert.equal(url.searchParams.get('task_id'),b.f.task);assert.equal(url.searchParams.get('task_tenant'),b.f.A);assert.equal(b.w.history.state.taskTenant,b.f.A);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('ambiguous native create persists exact command across full reload; Check is GET only',async()=>{
 let b=await mount({empty:true}),snapshot;try{await create(b,'native');el(b,'nativeTaskText').value='Exact unknown';el(b,'nativeTaskResponsible').value='22';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));b.f.rawWrite='{}';el(b,'nativeTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(el(b,'nativeTaskText').readOnly,true);assert.equal(el(b,'nativeTaskSave').disabled,true);const storage=Object.fromEntries(Object.keys(b.w.sessionStorage).map(key=>[key,b.w.sessionStorage.getItem(key)]));snapshot={empty:true,storage,native:JSON.parse(JSON.stringify(b.f.native)),commands:JSON.parse(JSON.stringify(b.f.commands))};assert.equal(Object.keys(storage).filter(key=>key.startsWith('task-flow:')).length,1);}finally{b.w.close();}
 b=await mount(snapshot);try{await create(b,'native');const request=el(b,'nativeTaskRequest').value;assert.match(request,/^[a-f\d-]{36}$/);assert.equal(el(b,'nativeTaskText').value,'Exact unknown');assert.equal(el(b,'nativeTaskText').readOnly,true);assert.equal(posts(b).length,0);el(b,'nativeTaskCheckSave').click();await settle();assert.equal(posts(b).length,0);assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Exact unknown');assert.equal(new URL(b.w.location.href).searchParams.get('task_id'),b.f.task);assert.notEqual(request,b.f.task);assert.equal(Object.keys(b.w.sessionStorage).filter(key=>key.startsWith('task-flow:')||key.startsWith('crm-task:')).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('verified reviewer ambiguous self-assigned create survives reload; checking never duplicates writes',async()=>{
 let b=await mount({empty:true,reviewerActor:-1234567890,verifiedReviewer:true}),snapshot;try{await create(b,'native');el(b,'nativeTaskText').value='Exact unknown';el(b,'nativeTaskResponsible').value='-1234567890';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));b.f.rawWrite='{}';el(b,'nativeTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(String(posts(b)[0].body.responsible_id),'-1234567890');assert.equal(posts(b)[0].body.expected_user_id,'-1234567890');assert.equal(el(b,'nativeTaskText').readOnly,true);assert.equal(el(b,'nativeTaskSave').disabled,true);const storage=Object.fromEntries(Object.keys(b.w.sessionStorage).map(key=>[key,b.w.sessionStorage.getItem(key)]));snapshot={empty:true,reviewerActor:-1234567890,verifiedReviewer:true,storage,native:JSON.parse(JSON.stringify(b.f.native)),commands:JSON.parse(JSON.stringify(b.f.commands))};assert.equal(Object.keys(storage).filter(key=>key.startsWith('task-flow:')).length,1);}finally{b.w.close();}
 b=await mount(snapshot);try{await create(b,'native');const request=el(b,'nativeTaskRequest').value;assert.match(request,/^[a-f\d-]{36}$/);assert.equal(el(b,'nativeTaskText').value,'Exact unknown');assert.equal(el(b,'nativeTaskText').readOnly,true);assert.equal(posts(b).length,0);el(b,'nativeTaskCheckSave').click();await settle();assert.equal(posts(b).length,0);assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Exact unknown');assert.equal(new URL(b.w.location.href).searchParams.get('task_id'),b.f.task);assert.notEqual(request,b.f.task);assert.equal(Object.keys(b.w.sessionStorage).filter(key=>key.startsWith('task-flow:')||key.startsWith('crm-task:')).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('external routes explain keep deal, new personal deal, and standalone; approval is not creation',async()=>{
 const b=await mount({empty:true});try{await create(b,'kommo');assert.match(el(b,'taskRouteHint').textContent,/новая сделка/);el(b,'taskLead').value='7';el(b,'taskLead').dispatchEvent(new b.w.Event('change'));assert.match(el(b,'taskRouteHint').textContent,/этап.*сохранятся/);el(b,'taskLead').value='';el(b,'taskExecutor').value='22';el(b,'taskExecutor').dispatchEvent(new b.w.Event('change'));assert.match(el(b,'taskRouteHint').textContent,/отдельная задача/);el(b,'taskBody').value='Needs approval';el(b,'taskDue').value='2031-01-01T10:00';b.f.externalState='approval_pending';el(b,'tenantTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.match(el(b,'taskSavedNotice').textContent,/ожидает согласования.*ещё не создана/);assert.equal(new URL(b.w.location.href).searchParams.has('task_id'),false);assert.equal(b.d.querySelector('#taskFlowCard.show'),null);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('external malformed success holds fields and checks original receipt without another POST',async()=>{
 const b=await mount({empty:true});try{await create(b,'kommo');el(b,'taskBody').value='Unknown external';el(b,'taskDue').value='2031-01-01T10:00';b.f.rawWrite='null';el(b,'tenantTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(el(b,'taskBody').disabled,true);const first=JSON.stringify(posts(b)[0].body);el(b,'taskSubmit').click();await settle();assert.equal(posts(b).length,1);assert.equal(JSON.stringify(posts(b)[0].body),first);assert.equal(Object.keys(b.w.sessionStorage).filter(key=>key.startsWith('task-flow:')||key.startsWith('crm-task:')).length,0);assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Unknown external');assert.equal(new URL(b.w.location.href).searchParams.get('task_source'),'kommo');assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('exact task route reload, leave and return preserve source, ID and filters',async()=>{
 const b=await mount();try{el(b,'taskSearch').value='PRIVATE';el(b,'taskSearch').dispatchEvent(new b.w.Event('input'));b.d.querySelector('[data-task-flow-open="'+b.f.task+'"]').click();await settle();const url=b.w.location.href;b.w.tenantAppNavigate('profile',true);await settle();assert.equal(el(b,'taskFlowCard').classList.contains('show'),false);b.w.tenantAppNavigate('tasks',true);await settle();assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'PRIVATE task A');assert.equal(el(b,'taskSearch').value,'PRIVATE');assert.equal(posts(b).length,0);const fresh=await mount({},url);try{assert.equal(el(fresh,'taskFlowCardBody').querySelector('[data-task-description]').value,'PRIVATE task A');assert.equal(el(fresh,'taskSearch').value,'PRIVATE');}finally{fresh.w.close();}}finally{b.w.close();}
});
test('tenant-bound copied/history links fail before lookup and live identity changes clear selection',async()=>{
 const b=await mount();try{b.d.querySelector('[data-task-flow-open="'+b.f.task+'"]').click();await settle();const bound=b.w.location.href;await refreshProfile(b,f=>{f.profile.member.tenant_id=f.B;f.native=[{...f.native[0],text:'PRIVATE B'}];});assert.equal(new URL(b.w.location.href).searchParams.has('task_id'),false);assert.doesNotMatch(el(b,'taskFlowCard').textContent,/PRIVATE task A/);const before=b.f.calls.length;b.w.history.pushState({taskTenant:b.f.A},'',bound);b.w.dispatchEvent(new b.w.PopStateEvent('popstate'));await settle();assert.equal(el(b,'tasksFlowNotice').dataset.taskBindingError,'true');assert.equal(b.f.calls.slice(before).some(call=>new URL(call.url,'https://fixture.test').searchParams.has('task_id')),false);assert.equal(posts(b).length,0);}finally{b.w.close();}
});
test('workflow-only scope change discards an already received old exact body',async()=>{
 const b=await mount();try{b.f.hold=url=>url.searchParams.has('task_id');const opening=b.w.tenantTaskFlow.open('native',b.f.task);await settle();assert.equal(b.f.pending.length,1);await refreshProfile(b,f=>{f.profile.member.workflow={pipeline_scope:[{pipeline_id:99,status_ids:[100]}]};f.native=[];});b.f.pending.shift()();await opening;await settle();assert.doesNotMatch(el(b,'taskFlowCard').textContent,/PRIVATE task A/);assert.doesNotMatch(el(b,'nativeTasksList').textContent,/PRIVATE task A/);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('CAS conflict retains draft and needs explicit current-version review',async()=>{
 const b=await mount();try{await b.w.tenantTaskFlow.open('native',b.f.task);await b.w.tenantTaskFlow.edit(b.f.task);await settle();el(b,'nativeTaskText').value='Employee draft';b.f.native[0].updated_at='2026-11-03T02:00:00+00:00';b.f.native[0].text='Other editor text';el(b,'nativeTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(posts(b)[0].body.expected_updated_at,'2026-11-03T00:00:00+00:00');assert.equal(el(b,'nativeTaskText').value,'Employee draft');assert.equal(el(b,'nativeTaskSave').disabled,true);assert.match(el(b,'nativeTaskModalError').textContent,/изменилась/);el(b,'nativeTaskReloadCurrent').click();await settle();assert.equal(el(b,'nativeTaskText').value,'Other editor text');assert.equal(posts(b).length,1);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('not-confirmed creates allow only an explicit exact original replay, for both sources',async()=>{
 for(const [source,reviewer] of [['native',false],['kommo',false],['native',true]]){const b=await mount({empty:true,...(reviewer?{reviewerActor:-1234567890,verifiedReviewer:true}:{})});try{await create(b,source);if(source==='native'){el(b,'nativeTaskText').value='Never arrived';el(b,'nativeTaskResponsible').value=reviewer?'-1234567890':'22';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));}else{el(b,'taskBody').value='Never arrived';el(b,'taskDue').value='2031-01-01T10:00';}b.f.dropNextWrite=true;el(b,source==='native'?'nativeTaskForm':'tenantTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);const body=JSON.stringify(posts(b)[0].body);el(b,source==='native'?'nativeTaskCheckSave':'taskSubmit').click();await settle();assert.equal(posts(b).length,1);const replay=el(b,source==='native'?'nativeTaskReplayOriginal':'taskReplayOriginal');assert.equal(replay.hidden,false);assert.equal(source==='native'?el(b,'nativeTaskText').readOnly:el(b,'taskBody').disabled,true);replay.click();await settle();assert.equal(posts(b).length,2);assert.equal(JSON.stringify(posts(b)[1].body),body);assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'Never arrived');assert.deepEqual(b.errors,[]);}finally{b.w.close();}}
});
test('provider-unknown receipt never offers replay; malformed created receipt never clears pending',async()=>{
 for(const malformed of [false,true]){const b=await mount({empty:true});try{await create(b,'kommo');el(b,'taskBody').value='Held original';el(b,'taskDue').value='2031-01-01T10:00';if(malformed)b.f.transformWrite=data=>({...data,command:{...data.command,task_id:null,task:null,cache_state:'unavailable'}});else b.f.externalState='unknown';el(b,'tenantTaskForm').requestSubmit();await settle();assert.equal(el(b,'tenantTaskModal').classList.contains('show'),true);assert.equal(el(b,'taskBody').disabled,true);assert.equal(el(b,'taskReplayOriginal').hidden,true);assert.equal(Object.keys(b.w.sessionStorage).filter(key=>key.startsWith('crm-task:')).length,1);assert.equal(new URL(b.w.location.href).searchParams.has('task_id'),false);assert.equal(posts(b).length,1);}finally{b.w.close();}}
});
test('native due and creator mismatch in positive receipt retain exact unknown intent',async()=>{
 for(const field of ['due_at','created_by']){const b=await mount({empty:true});try{await create(b,'native');el(b,'nativeTaskText').value='Receipt intent';el(b,'nativeTaskResponsible').value='22';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));el(b,'nativeTaskDue').value='2031-01-01T10:00';b.f.transformWrite=data=>({...data,task:{...data.task,[field]:field==='due_at'?'2031-02-02T00:00:00Z':999}});el(b,'nativeTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(el(b,'nativeTaskModal').classList.contains('show'),true);assert.equal(el(b,'nativeTaskText').readOnly,true);assert.equal(el(b,'nativeTaskSave').disabled,true);assert.equal(el(b,'nativeTaskCheckSave').hidden,false);assert.match(el(b,'nativeTaskModalError').textContent,/не подтверждён/);assert.equal(new URL(b.w.location.href).searchParams.has('task_id'),false);}finally{b.w.close();}}
});
test('authoritative write denial proves current view, clearing revoked data or preserving an allowed draft',async()=>{
 for(const keepView of [false,true]){const b=await mount();try{await b.w.tenantTaskFlow.open('native',b.f.task);await b.w.tenantTaskFlow.edit(b.f.task);await settle();el(b,'nativeTaskText').value='Private current employee draft';b.f.flags.find(row=>row.source==='native').view=keepView;b.f.flags.find(row=>row.source==='native').update=false;b.f.saveStatus={status:403,code:'forbidden'};const before=b.f.calls.filter(row=>row.path==='/api/platform/me').length;el(b,'nativeTaskForm').requestSubmit();await settle();assert.ok(b.f.calls.filter(row=>row.path==='/api/platform/me').length>before,'fresh profile proof is required after current native write403');assert.equal(posts(b).length,1);assert.equal(el(b,'nativeTaskSave').disabled,true);if(keepView){assert.equal(el(b,'nativeTaskModal').classList.contains('show'),true);assert.equal(el(b,'nativeTaskText').value,'Private current employee draft');assert.equal(el(b,'nativeTaskText').readOnly,true);}else{assert.equal(el(b,'nativeTaskModal').classList.contains('show'),false);assert.equal(el(b,'nativeTaskText').value,'');assert.doesNotMatch(el(b,'taskFlowCard').textContent,/PRIVATE task A/);assert.doesNotMatch(el(b,'nativeTasksList').textContent,/PRIVATE task A/);}assert.deepEqual(b.errors,[]);}finally{b.w.close();}}
});
test('created but cache-unavailable keeps exact bound task identity through reload without another write',async()=>{
 const b=await mount({empty:true});let url;try{await create(b,'kommo');el(b,'taskBody').value='Confirmed external';el(b,'taskDue').value='2031-01-01T10:00';b.f.transformWrite=data=>{b.f.kommo=[];return {...data,command:{...data.command,task:null,cache_state:'unavailable'}};};el(b,'tenantTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.match(el(b,'taskSavedNotice').textContent,/Создание подтверждено/);url=b.w.location.href;assert.equal(new URL(url).searchParams.get('task_id'),'9');assert.equal(new URL(url).searchParams.get('task_source'),'kommo');assert.equal(new URL(url).searchParams.get('task_tenant'),b.f.A);assert.equal(el(b,'taskFlowCardTitle').textContent,'Задача больше недоступна или не найдена.');}finally{b.w.close();}const fresh=await mount({empty:true},url);try{assert.equal(posts(fresh).length,0);assert.equal(new URL(fresh.w.location.href).searchParams.get('task_id'),'9');assert.equal(el(fresh,'taskFlowCardTitle').textContent,'Задача больше недоступна или не найдена.');}finally{fresh.w.close();}
});
test('real error-only context409 performs fresh identity proof and clears the old form',async()=>{
 const b=await mount({empty:true});try{await create(b,'native');el(b,'nativeTaskText').value='PRIVATE former company draft';el(b,'nativeTaskResponsible').value='22';el(b,'nativeTaskResponsible').dispatchEvent(new b.w.Event('change'));b.f.profile.member.tenant_id=b.f.B;el(b,'nativeTaskForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(b.f.native.length,0);assert.equal(el(b,'nativeTaskModal').classList.contains('show'),false);assert.equal(el(b,'nativeTaskText').value,'');assert.ok(b.f.calls.filter(row=>row.path==='/api/platform/me').length>=2);assert.equal(new URL(b.w.location.href).searchParams.has('task_id'),false);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('native state uses returned exact status and version; external large ID stays opaque and cannot round into completion',async()=>{
 const b=await mount();try{await b.w.tenantTaskFlow.open('native',b.f.task);assert.equal(el(b,'nativeTaskResolution'),null);b.d.querySelector('[data-task-card-state]').click();assert.ok(el(b,'nativeTaskResolution').closest('#nativeTaskCompletionDialog[open]'));assert.equal(posts(b).length,0);b.d.querySelector('[data-native-complete-confirm]').click();await settle();assert.equal(posts(b).length,1);assert.equal(posts(b)[0].body.action,'complete');assert.equal(posts(b)[0].body.expected_updated_at,'2026-11-03T00:00:00+00:00');assert.equal(el(b,'taskFlowCard').querySelector('[data-task-status]').dataset.taskStatus,'completed');el(b,'taskFlowCard').querySelector('[data-task-card-close]').click();b.d.querySelector('[data-task-flow-open="9007199254740993"]').click();await settle();assert.equal(new URL(b.w.location.href).searchParams.get('task_id'),'9007199254740993');assert.equal(el(b,'taskFlowCard').querySelector('[data-task-complete]'),null);assert.match(el(b,'taskFlowCardActions').textContent,/идентификатора недоступно/);assert.equal(posts(b).length,1);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('explicit granular-native route reads native only while coarse menu and external actions stay denied',async()=>{
 const b=await mount({nativeOnly:true});try{assert.equal(b.f.profile.capabilities.modules.tasks,false);assert.equal(b.d.querySelector('.nav [data-view="tasks"]').hidden,true);assert.equal(el(b,'view-tasks').classList.contains('active'),true);assert.match(el(b,'nativeTasksList').textContent,/PRIVATE task A/);assert.match(el(b,'tasksNotice').textContent,/недоступны/);assert.equal(el(b,'taskFeedSource').querySelector('[value="kommo"]').disabled,true);await create(b,'native');assert.equal(el(b,'nativeTaskModal').classList.contains('show'),true);assert.equal(el(b,'nativeTaskResponsible').options.length,3);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('task-card completion has one visible overlay, localized fields, exact receipt and guarded cancel restoration',async()=>{
 const config={empty:true,kommo:[{source:'kommo',id:'9',text:'External completion target',status:'open',completed:false}]},b=await mount(config);try{await b.w.tenantTaskFlow.open('kommo','9');b.d.querySelector('#taskFlowCard [data-task-complete]').click();assert.equal(el(b,'taskFlowCard').classList.contains('show'),false);assert.equal(el(b,'tenantCompleteModal').classList.contains('show'),true);assert.match(el(b,'tenantCompleteModal').querySelector('h2').textContent,/Завершить задачу/);el(b,'completeCancel').click();await settle();assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);b.d.querySelector('#taskFlowCard [data-task-complete]').click();el(b,'completeText').value='Exact result';b.f.completeReceipt={task_id:10,completed:true};el(b,'completeForm').requestSubmit();await settle();assert.equal(posts(b).length,1);assert.equal(el(b,'tenantCompleteModal').classList.contains('show'),true);assert.equal(el(b,'completeText').disabled,true);assert.equal(Object.keys(b.w.sessionStorage).filter(key=>key.startsWith('crm-task-complete:')).length,1);el(b,'completeCancel').click();await settle();assert.equal(el(b,'taskFlowCard').classList.contains('show'),true);assert.equal(el(b,'taskFlowCard').querySelector('[data-task-status]').dataset.taskStatus,'open');assert.equal(posts(b).length,1);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('completion cancel cannot restore an old card above a newer route or another view',async()=>{
 const b=await mount({kommo:[{source:'kommo',id:'9',text:'External origin',status:'open',completed:false}]});try{await b.w.tenantTaskFlow.open('kommo','9');b.d.querySelector('#taskFlowCard [data-task-complete]').click();await b.w.tenantTaskFlow.open('native',b.f.task);el(b,'completeCancel').click();await settle();assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'PRIVATE task A');assert.equal(new URL(b.w.location.href).searchParams.get('task_source'),'native');b.w.tenantAppNavigate('profile',true);await settle();assert.equal(el(b,'tenantCompleteModal').classList.contains('show'),false);assert.equal(el(b,'taskFlowCard').classList.contains('show'),false);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('per-object workflow revoke clears the open manager editor even when source view and update remain true',async()=>{
 const b=await mount({manager:true});try{await b.w.tenantTaskFlow.open('native',b.f.task);await b.w.tenantTaskFlow.edit(b.f.task);await settle();assert.equal(el(b,'nativeTaskText').value,'PRIVATE task A');await refreshProfile(b,f=>{f.profile.member.workflow={pipeline_scope:[{pipeline_id:99,status_ids:[100]}]};f.optionsError={status:404,error:'task_unavailable'};f.native=[];});assert.equal(b.w.tenantTaskFlow.sourceActions('native').view,true);assert.equal(b.w.tenantTaskFlow.sourceActions('native').update,true);assert.equal(el(b,'nativeTaskModal').classList.contains('show'),false);assert.equal(el(b,'nativeTaskText').value,'');assert.doesNotMatch(el(b,'taskFlowCard').textContent,/PRIVATE task A/);assert.doesNotMatch(el(b,'nativeTasksList').textContent,/PRIVATE task A/);assert.match(el(b,'tasksFlowNotice').textContent,/недоступна/);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('options404 with allowed exact view preserves a readonly draft and retries only on explicit eligibility check',async()=>{
 const b=await mount({manager:true});try{await b.w.tenantTaskFlow.open('native',b.f.task);await b.w.tenantTaskFlow.edit(b.f.task);await settle();el(b,'nativeTaskText').value='Preserved manager draft';await refreshProfile(b,f=>{f.profile.member.workflow={review_revision:2};f.optionsError={status:404,error:'task_unavailable'};});assert.equal(el(b,'nativeTaskModal').classList.contains('show'),true);assert.equal(el(b,'nativeTaskModal').style.visibility,'');assert.equal(el(b,'nativeTaskText').value,'Preserved manager draft');assert.equal(el(b,'nativeTaskText').readOnly,true);assert.equal(el(b,'nativeTaskSave').disabled,true);assert.equal(el(b,'nativeTaskOptionsRetry').hidden,false);assert.ok(b.f.calls.filter(row=>row.url.includes('options=1')).length<8,'a positive view proof must not cause an options404 retry loop');b.f.optionsError=null;el(b,'nativeTaskOptionsRetry').click();await settle();assert.equal(el(b,'nativeTaskText').value,'Preserved manager draft');assert.equal(el(b,'nativeTaskText').readOnly,false);assert.equal(el(b,'nativeTaskSave').disabled,false);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('uncertain exact editor proof stays concealed with a reachable outside retry, then restores the same draft',async()=>{
 const b=await mount({manager:true});try{await b.w.tenantTaskFlow.open('native',b.f.task);await b.w.tenantTaskFlow.edit(b.f.task);await settle();el(b,'nativeTaskText').value='Keep through unavailable proof';await refreshProfile(b,f=>{f.profile.member.workflow={review_revision:3};f.readErrors.native=true;});assert.equal(el(b,'nativeTaskModal').classList.contains('show'),true);assert.equal(el(b,'nativeTaskModal').style.visibility,'hidden');assert.equal(el(b,'nativeTaskText').value,'Keep through unavailable proof');assert.equal(el(b,'nativeTaskSave').disabled,true);const retry=b.d.querySelector('#tasksFlowNotice [data-task-editor-retry]');assert.ok(retry);assert.equal(retry.closest('#nativeTaskModal'),null);b.f.readErrors.native=false;retry.click();await settle();assert.equal(el(b,'nativeTaskModal').style.visibility,'');assert.equal(el(b,'nativeTaskText').value,'Keep through unavailable proof');assert.equal(el(b,'nativeTaskSave').disabled,false);assert.equal(posts(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('Delete archives only the displayed native task after confirmation',async()=>{
 const b=await mount();try{
  const initial=b.f.native[0];
  initial.capabilities={view:true,update:true,complete:true,reopen:true,delete:true};
  await b.w.tenantTaskFlow.open('native',b.f.task);
  const remove=b.d.querySelector('[data-task-card-archive]');
  assert.equal(remove.textContent,'Удалить');
  b.w.confirm=()=>{throw new Error('browser confirmation is blocked');};
  const choose=b.d.querySelector.bind(b.d);
  remove.click();await settle();
  assert.ok(choose('#crmRecordRemoval [data-crm-removal-cancel]'));
  assert.equal(posts(b).length,0);
  choose('[data-crm-removal-cancel]').click();await settle();
  assert.equal(posts(b).length,0);
  remove.click();await settle();
  choose('[data-crm-removal-confirm]').click();await settle();
  assert.equal(posts(b).length,1);
  assert.ok(new URL(posts(b)[0].url,'https://fixture.test').pathname.endsWith('/'+b.f.task));
  assert.equal(posts(b)[0].body.action,'archive');
  assert.equal(posts(b)[0].body.expected_updated_at,initial.updated_at);
  assert.equal(posts(b)[0].body.expected_tenant_id,b.f.A);
  assert.equal(b.f.native.length,0);
  assert.equal(el(b,'taskFlowCard').classList.contains('show'),false);
 }finally{b.w.close();}
});
test('local completion keeps a large external task ID exact and uses the CRM receipt',async()=>{
 const b=await mount();try{
  const id=b.f.kommo[0].id;
  b.f.flags.find(row=>row.source==='kommo').local_completion=true;
  await b.w.tenantTaskFlow.refresh();
  await b.w.tenantTaskFlow.open('kommo',id);await settle();
  assert.equal(b.d.querySelector('#taskFlowCardBody [data-task-complete]').dataset.taskComplete,id);
  b.d.querySelector('#taskFlowCardBody [data-task-complete]').click();
  assert.equal(el(b,'completeForm').dataset.taskId,id);
  el(b,'completeText').value='Recorded locally';
  b.f.completeReceipt={task_id:id,completed:true,local_only:true};
  el(b,'completeForm').requestSubmit();await settle();
  const writes=posts(b).filter(call=>call.path.endsWith('/tasks/complete'));
  assert.equal(writes.length,1);assert.equal(writes[0].body.task_id,id);
  assert.equal(b.f.kommo[0].status,'completed');
  assert.equal(el(b,'tenantCompleteModal').classList.contains('show'),false);
  assert.match(el(b,'taskSavedNotice').textContent,/только в CRM/);
 }finally{b.w.close();}
});
test('complete and reopen read one authorized row even when it leaves the filtered list',async()=>{
 const b=await mount({pageSize:2});try{
  await b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  const reads=()=>b.f.calls.filter(c=>c.method==='GET'&&c.path==='/api/platform/crm/tasks'&&c.url.includes('source=native'));
  const verify=async(status,makeChange)=>{
   const before=reads().length;
   makeChange();await settle();
   const update=reads().slice(before);
   assert.equal(update.length,1,'only a single combined detail + membership read');const q=new URL(update[0].url,b.w.location.href).searchParams;
   assert.equal(q.get('task_id'),b.f.task);assert.equal(q.get('filter_match'),'1');assert.equal(q.get('match_status'),'open');
   assert.equal(el(b,'taskFlowCard').querySelector('[data-task-status]').dataset.taskStatus,status);
   assert.equal(Boolean(el(b,'nativeTasksList').querySelector('[data-task-flow-open="'+b.f.task+'"]')),status==='open');
  };
  b.d.querySelector('[data-task-card-state]').click();
  await verify('completed',()=>b.d.querySelector('[data-native-complete-confirm]').click());
  await verify('open',()=>b.d.querySelector('[data-task-card-state]').click());
  assert.equal(posts(b).length,2);assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('completion removes the exact filtered row without skipping the next page',async()=>{
 const b=await mount({pageSize:1});try{
  const second='10000000-0000-4000-8000-000000000195';
  b.f.native.push({...b.f.native[0],id:second,text:'Second task waits on next page'});
  await b.w.tenantTaskFlow.refreshSource('native',{force:true});await settle();
  assert.equal(el(b,'nativeTasksList').querySelector('[data-task-flow-open]').dataset.taskFlowOpen,b.f.task);
  await b.w.tenantTaskFlow.open('native',b.f.task);b.d.querySelector('[data-task-card-state]').click();
  b.d.querySelector('[data-native-complete-confirm]').click();await settle();
  assert.equal(el(b,'nativeTasksList').querySelector('[data-task-flow-open]'),null);
  assert.equal(el(b,'nativeTasksMore').hidden,false);
  await b.w.tenantTaskFlow.refreshSource('native',{append:true});await settle();
  assert.equal(el(b,'nativeTasksList').querySelector('[data-task-flow-open]').dataset.taskFlowOpen,second);
  assert.equal(el(b,'nativeTasksMore').hidden,true);
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('switching and closing task cards aborts the obsolete read without repaint',async()=>{
 const b=await mount();try{
  b.f.hold=url=>url.searchParams.get('task_id')===b.f.task;
  const stale=b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  const old=b.f.lastDetailSignal;assert(old&&!old.aborted);
  await b.w.tenantTaskFlow.open('kommo','9007199254740993');assert(old.aborted);
  b.f.pending.shift()();assert.equal(await stale,false);
  assert.match(el(b,'taskFlowCardBody').textContent,/Saved external task/);
  b.f.hold=url=>url.searchParams.get('task_id')===b.f.task;
  const closed=b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  const closing=b.f.lastDetailSignal;b.d.querySelector('[data-task-card-close]').click();assert(closing.aborted);
  b.f.pending.shift()();assert.equal(await closed,false);
  assert(!el(b,'taskFlowCard').classList.contains('show'));
  b.f.hold=url=>url.searchParams.has('linked_from');
  const linked=b.w.tenantTaskFlow.openLinkedTask(b.f.task,{kind:'deal',id:b.f.deal});await settle();
  const linkedSignal=b.f.lastDetailSignal;assert(linkedSignal&&!linkedSignal.aborted);
  await b.w.tenantTaskFlow.open('native',b.f.task);assert(linkedSignal.aborted);
  b.f.pending.shift()();assert.equal(await linked,false);
  assert.equal(el(b,'taskFlowCardBody').querySelector('[data-task-description]').value,'PRIVATE task A');
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('completion conflict makes no post-confirmation read and retains the resolution',async()=>{
 const b=await mount();try{
  await b.w.tenantTaskFlow.open('native',b.f.task);await settle();
  b.d.querySelector('[data-task-card-state]').click();
  el(b,'nativeTaskResolution').value='Keep this draft';
  el(b,'nativeTaskResolution').dispatchEvent(new b.w.Event('input'));
  const before=b.f.calls.filter(call=>call.method==='GET'&&call.path==='/api/platform/crm/tasks').length;
  b.f.saveStatus={status:409,code:'task_conflict'};
  b.d.querySelector('[data-native-complete-confirm]').click();await settle();
  assert.equal(b.f.calls.filter(call=>call.method==='GET'&&call.path==='/api/platform/crm/tasks').length,before);
  assert.equal(el(b,'nativeTaskResolution').value,'Keep this draft');
  assert.match(el(b,'taskFlowCardNotice').textContent,/измен/i);
  assert.deepEqual(b.errors,[]);
 }finally{b.w.close();}
});
test('assigned native task exposes completion only, never edit, reopen or archive',async()=>{
 const b=await mount();try{b.f.native[0].capabilities={view:true,update:false,complete:true,reopen:false,delete:false};await b.w.tenantTaskFlow.open('native',b.f.task);assert.equal(b.d.querySelector('[data-task-card-edit]'),null);assert.equal(b.d.querySelector('[data-task-card-archive]'),null);assert.ok(b.d.querySelector('[data-task-card-state]'));assert.equal(el(b,'nativeTaskResolution'),null);b.d.querySelector('[data-task-card-state]').click();assert.ok(el(b,'nativeTaskResolution').closest('#nativeTaskCompletionDialog[open]'));assert.equal(posts(b).length,0);b.d.querySelector('[data-native-complete-confirm]').click();await settle();assert.equal(posts(b).length,1);assert.equal(posts(b)[0].body.action,'complete');assert.equal(b.d.querySelector('[data-task-card-state]'),null);assert.equal(b.d.querySelector('[data-task-card-edit]'),null);assert.equal(b.d.querySelector('[data-task-card-archive]'),null);assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
test('assigned-only employee can navigate to and complete native task when general read is none',async()=>{
 const b=await mount();try{await refreshProfile(b,f=>{f.profile.member.role='worker';f.profile.member.permissions=[];f.profile.capabilities.modules.tasks=false;f.profile.capabilities.pages={tasks:true,profile:true};Object.assign(f.flags[0],{view:true,create:false,update:false,complete:true,archive:false});Object.assign(f.flags[1],{view:false,create:false,update:false,complete:false,archive:false,sync:false});f.native[0].capabilities={view:true,update:false,complete:true,reopen:false,delete:false};});assert.equal(b.d.querySelector('.nav [data-view="tasks"]').hidden,false);await b.w.tenantTaskFlow.refresh();assert.match(el(b,'nativeTasksList').textContent,/PRIVATE task A/);await b.w.tenantTaskFlow.open('native',b.f.task);assert.equal(b.d.querySelector('[data-task-card-edit]'),null);assert.equal(b.d.querySelector('[data-task-card-archive]'),null);assert.equal(el(b,'nativeTaskResolution'),null);b.d.querySelector('[data-task-card-state]').click();assert.ok(el(b,'nativeTaskResolution').closest('#nativeTaskCompletionDialog[open]'));assert.equal(posts(b).length,0);b.d.querySelector('[data-native-complete-confirm]').click();await settle();assert.equal(posts(b).length,1);assert.equal(posts(b)[0].body.action,'complete');assert.deepEqual(b.errors,[]);}finally{b.w.close();}
});
(async()=>{for(const [name,fn] of tests){await fn();console.log('PASS: '+name);}console.log('PASS: '+tests.length+' task read/save UI groups.');})().catch(error=>{console.error(error);process.exitCode=1;});
