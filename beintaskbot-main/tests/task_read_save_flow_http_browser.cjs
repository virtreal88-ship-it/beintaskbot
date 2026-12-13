/* CRM02 actual built /app; cookie APIs and PostgreSQL authority are never mocked. */
const fs=require('node:fs');
const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const origin=process.env.TASK_RUNTIME_ORIGIN,mode=process.env.TASK_RUNTIME_MODE;
const actor=Number(process.env.TASK_RUNTIME_ACTOR),width=Number(process.env.TASK_RUNTIME_WIDTH);
const language=process.env.TASK_RUNTIME_LANGUAGE,tenantA=process.env.TASK_RUNTIME_TENANT_A,tenantB=process.env.TASK_RUNTIME_TENANT_B;
const initialTask=process.env.TASK_RUNTIME_TASK_ID,deal=process.env.TASK_RUNTIME_DEAL_ID;
assert(origin&&mode&&actor&&initialTask,'Isolated task fixture is required');
(async()=>{
 const executablePath=process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined);
 const browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{}),args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width,height:900},timezoneId:'Asia/Baku'});
 const page=await context.newPage();page.setDefaultTimeout(9000);page.setDefaultNavigationTimeout(18000);
 const errors=[],writes=[],taskReads=[],refreshes=[],refreshProofs=[],bundles=[],assets=[];
 // Observe authority at dispatch, not later after tenant/source navigation. Real fetch and APIs stay untouched.
 await page.exposeBinding('__recordTaskRefreshProof',(_source,proof)=>{refreshProofs.push(proof);});
 await page.addInitScript(()=>{
  const originalFetch=window.fetch;window.__taskRefreshProofs=[];
  window.fetch=function(input,init){
   const url=new URL(input instanceof Request?input.url:String(input),location.href);
   if(url.pathname.startsWith('/api/platform/crm/')&&(url.searchParams.has('refresh')||url.searchParams.has('full'))){
    const member=window.tenantProfileSnapshot?.member;
    window.__taskRefreshProofs.push(window.__recordTaskRefreshProof({
     url:url.pathname+url.search,method:init?.method||(input instanceof Request?input.method:'GET'),
     tenant:member?.tenant_id,actor:String(member?.telegram_id),active:member?.active,
     source:document.getElementById('taskFeedSource')?.value,
     visible:!document.hidden&&document.getElementById('view-tasks')?.classList.contains('active'),
     sync:window.tenantTaskFlow?.sourceActions('kommo')?.sync===true
    }));
   }
   return originalFetch.apply(this,arguments);
  };
 });
 await context.route(url=>['http:','https:'].includes(url.protocol)&&url.origin!==origin,route=>route.abort());
 page.on('pageerror',error=>{errors.push(error.stack||error.message);console.error('APP ERROR '+(error.stack||error.message).replaceAll(origin,'<isolated-app>'));});
 page.on('request',request=>{const u=new URL(request.url());if(u.pathname.startsWith('/api/platform/crm/tasks')||u.pathname.startsWith('/api/platform/crm/native/tasks'))taskReads.push(request);if(u.pathname.startsWith('/api/platform/crm/')&&(u.searchParams.has('refresh')||u.searchParams.has('full')))refreshes.push(u.pathname+u.search);if(!['GET','HEAD'].includes(request.method())&&u.pathname!=='/api/platform/crm/task-view-preferences')writes.push({path:u.pathname,query:Object.fromEntries(u.searchParams),body:request.postDataJSON()});});
 page.on('response',response=>{const p=new URL(response.url()).pathname;if(p==='/assets/tenant-chakra-ui.js')bundles.push(response.status());if(p==='/assets/tenant-task-completion.js')assets.push(response.status());});
 page.on('dialog',dialog=>dialog.accept());
 const control=async path=>{const r=await page.request.get(origin+'/test/'+path);assert.equal(r.status(),200,path);return r.json();};
 const shownControl=async selector=>{const target=page.locator(selector);if(!await target.isVisible()){const panel=await target.evaluate(node=>node.closest('.crm-mobile-popover')?.id);if(panel)await page.locator(`button[aria-controls="${panel}"]`).click();}if(await target.evaluate(node=>node.matches('input[type=search]')))await target.focus();return target;};
 const closeToolbar=async()=>{const trigger=page.locator('#view-tasks .crm-mobile-trigger[aria-expanded="true"]');if(await trigger.count())await trigger.first().click();};
 const current=async tenant=>page.waitForFunction(({tenant,actor})=>window.tenantProfileSnapshot?.member?.tenant_id===tenant&&Number(window.tenantProfileSnapshot.member.telegram_id)===actor,{tenant,actor});
 const settled=async()=>{await page.locator('#view-tasks.active').waitFor();await page.waitForFunction(()=>window.tenantTaskFlow?.ready()&&window.tenantTaskFlow.sourceActions('native').view===true&&!document.getElementById('tasksRefresh').disabled&&document.querySelector('#nativeTasksList [data-task-flow-open]'));};
 const closeCard=async()=>{await page.locator('#taskFlowCard.show :is([data-crm-header-close],[data-task-card-close]):visible').click();await page.waitForFunction(()=>!document.getElementById('taskFlowCard').classList.contains('show'));};
 const card=async(title)=>{await page.locator('#taskFlowCard.show [data-task-status]').waitFor();if(title)assert.equal(await page.locator('#taskFlowCardBody [data-task-description]').inputValue(),title);const box=await page.locator('#taskFlowCard.show .modal-card').boundingBox();assert(box&&box.x>=-1&&box.x+box.width<=width+1,'Card fits actual viewport');};
 const openRow=async(source,id)=>{if(await page.locator('#taskFeedSource').inputValue()!==source)await (await shownControl('#taskFeedSource')).selectOption(source);await page.waitForFunction(()=>!document.getElementById('taskFeedSource').disabled);await closeToolbar();await page.locator((source==='native'?'#nativeTasksList':'#tasksList')+' [data-task-flow-open="'+id+'"]').click();await card();};
 const choose=async source=>{
  if(await page.locator('#taskFeedSource').inputValue()!==source)await (await shownControl('#taskFeedSource')).selectOption(source);
  await page.waitForFunction(source=>taskFeedSource.value===source&&!taskFeedSource.disabled,source);
  await closeToolbar();
  await page.locator('#nativeTaskCreate').click();
  await page.locator(source==='native'?'#nativeTaskModal.show':'#tenantTaskModal.show').waitFor();
  assert.equal(await page.locator('#taskSourceModal').count(),0);
 };
 const nativeForm=async()=>{await choose('native');await page.waitForFunction(()=>!document.getElementById('nativeTaskResponsible').disabled);if([11,81,86].includes(actor)){await page.locator('#nativeTaskModal :is([data-crm-header-close],.close):visible').click();await page.evaluate(id=>tenantTaskFlow.createForNativeDeal({id},()=>true),deal);await page.waitForFunction(()=>!document.getElementById('nativeTaskResponsible').disabled&&[...document.getElementById('nativeTaskResponsible').options].some(o=>o.value==='41'));await page.locator('#nativeTaskResponsible').selectOption('41');}else{await page.locator('#nativeTaskResponsible').selectOption(String(actor));}await page.waitForFunction(()=>!document.getElementById('nativeTaskSave').disabled);};
 const submitNative=async(text)=>{await page.locator('#nativeTaskText').fill(text);await page.locator('#nativeTaskDue').fill('2099-11-10T10:30');if([11,81,86].includes(actor))await page.locator('#nativeTaskResponsible').selectOption('41');const response=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/platform/crm/native/tasks');await page.locator(':is(#nativeTaskModal [data-crm-header-save],#nativeTaskSave):visible').click();return response;};
 const waitStatus=async value=>{await page.waitForFunction(expected=>document.querySelector('#taskFlowCard.show [data-task-status]')?.dataset.taskStatus===expected,value);};
 try{
  await control('session?identity=initial');
  await page.goto(origin+'/app?view=tasks&lang='+language);await current(tenantA);if(mode==='states'){await page.waitForFunction(()=>document.getElementById('nativeTasksNotice')?.textContent==='Could not load tasks. Reload the list.'&&document.querySelector('#tasksList [data-task-flow-open]'));}else await settled();
  assert.deepEqual(bundles,[200],'Actual built task renderer loaded');assert.deepEqual(assets,[200],'Actual completion controller loaded');
  assert.equal(await page.locator('#view-tasks #nativeTaskCreate').count(),1);
  assert.equal(await page.locator('#view-tasks #taskSearch').count(),1);
  assert.equal(await page.locator('#view-tasks').evaluate(n=>n.scrollWidth<=n.clientWidth+1),true,'Task view fits viewport');
  if(mode!=='states'){await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-crm-sync-complete',{detail:{tenant_id:window.tenantProfileSnapshot.member.tenant_id,resources:['tasks']}})));await settled();}
  if(mode==='states'){
   assert.equal((await page.locator('#nativeTaskCount').innerText()).trim(),'','Failed source is not shown as zero saved tasks');assert.equal(await page.locator('#nativeTasksList [data-task-flow-open]').count(),0);assert.equal(await page.locator('#tasksList [data-task-flow-open]').count()>0,true);
   await control('source-restore');await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-crm-sync-complete',{detail:{tenant_id:window.tenantProfileSnapshot.member.tenant_id,resources:['tasks']}})));await settled();const count=await page.locator('#nativeTaskCount').innerText();const loaded=await page.locator('#nativeTasksList [data-task-flow-open]').count();assert(loaded>0);
   await control('source-fault');await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-crm-sync-complete',{detail:{tenant_id:window.tenantProfileSnapshot.member.tenant_id,resources:['tasks']}})));await page.waitForFunction(()=>document.getElementById('nativeTasksNotice').textContent==='Reload failed. The previously loaded list is shown.');assert.equal(await page.locator('#nativeTasksList [data-task-flow-open]').count(),loaded);assert.equal(await page.locator('#nativeTaskCount').innerText(),count);
   await control('source-restore');await control('source-empty');const externalReload=page.waitForResponse(r=>{const u=new URL(r.url());return u.pathname==='/api/platform/crm/tasks'&&u.searchParams.get('source')==='kommo'&&!u.searchParams.has('task_id')&&!u.searchParams.has('request_id');});await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-crm-sync-complete',{detail:{tenant_id:window.tenantProfileSnapshot.member.tenant_id,resources:['tasks']}})));const externalPage=await (await externalReload).json();assert.equal(externalPage.success,true);assert(externalPage.tasks.some(task=>task.id==='501'));await page.waitForFunction(()=>document.getElementById('nativeTasksList').textContent.includes('No open tasks.')&&document.querySelector('#tasksList [data-task-flow-open="501"]'));assert.equal(await page.locator('#nativeTasksList [data-task-flow-open]').count(),0);assert((await page.locator('#nativeTaskCount').innerText()).includes('0'));assert.equal(await page.locator('#tasksList [data-task-flow-open]').count()>0,true);assert.equal(writes.length,0);
  }else if(mode==='granular'){
   assert.equal(await page.evaluate(()=>window.tenantProfileSnapshot.capabilities.modules.tasks),false,'Real /me keeps granular-only coarse navigation hidden');
   assert.equal(await page.locator('#nativeTasksList [data-task-flow-open]').count()>0,true);
   assert.equal(await page.evaluate(()=>window.tenantTaskFlow.sourceActions('kommo').view),true);
   assert.equal(await page.evaluate(()=>window.tenantTaskFlow.sourceActions('kommo').create),false);
   assert.equal(await page.evaluate(()=>window.tenantTaskFlow.sourceActions('kommo').complete),false);
   await nativeForm();const saved=await submitNative('Granular-only native saved task');assert.equal(saved.status(),200);await card('Granular-only native saved task');assert.equal(await page.locator('[data-task-card-edit]').count(),0);assert.equal(await page.evaluate(()=>window.tenantProfileSnapshot.capabilities.modules.tasks),false);assert.equal(writes.length,1);
  }else if(mode==='conflict'){
   await openRow('native',initialTask);
   const editor=page.locator('#taskFlowCard.show'), input=editor.locator('[data-task-description]'),save=editor.locator('[data-crm-header-save]');
   await input.fill('PRIVATE stale browser draft');await control('newer');
   const response=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith(initialTask));await save.click();const actual=await response;assert.equal(actual.status(),409);assert.equal((await actual.json()).error,'task_conflict');
   const reload=editor.locator('[data-native-card-reload]:not([hidden])');await reload.waitFor();
   assert.equal(await input.inputValue(),'PRIVATE stale browser draft');assert.equal(await save.isDisabled(),true);
   await reload.click();
   await page.waitForFunction(()=>document.querySelector('#taskFlowCard [data-task-description]')?.value==='Newer server task version');
   assert.equal(writes.length,1,'Conflict review never auto-resubmits');
  }else if(mode==='unknown_committed'||mode==='retry_original'){
   await nativeForm();await control('fault');if(mode==='retry_original'){let blocked=false;await page.route(url=>url.origin===origin&&url.pathname==='/api/platform/crm/native/tasks',route=>{if(!blocked&&route.request().method()==='POST'){blocked=true;return route.abort('failed');}return route.continue();});}const text='Frozen original task '+mode;const requestBefore=writes.length;
   if(mode==='unknown_committed'){const response=await submitNative(text);assert.equal(response.status(),200);assert.deepEqual(await response.json(),{});}else{await page.locator('#nativeTaskText').fill(text);await page.locator('#nativeTaskResponsible').selectOption('41');await page.locator('#nativeTaskDue').fill('2099-11-10T10:30');await page.locator(':is(#nativeTaskModal [data-crm-header-save],#nativeTaskSave):visible').click();}
   try{await page.locator('#nativeTaskCheckSave:not([hidden])').waitFor();}catch(error){console.error('UNKNOWN DIAGNOSTIC '+JSON.stringify({state:await control('state'),writes,modal:await page.locator('#nativeTaskModal').innerText(),card:await page.locator('#taskFlowCard').count()?await page.locator('#taskFlowCard').textContent():null}));throw error;}assert.equal(await page.locator('#nativeTaskText').evaluate(n=>n.readOnly),true);
   const original=writes.at(-1).body;assert(original.request_id);await page.reload();await current(tenantA);await settled();await choose('native');await page.locator('#nativeTaskCheckSave:not([hidden])').waitFor();assert.equal(await page.locator('#nativeTaskText').inputValue(),text);
   const check=page.waitForResponse(r=>r.request().method()==='GET'&&new URL(r.url()).searchParams.get('request_id')===original.request_id);await page.locator('#nativeTaskCheckSave').click();const receipt=(await (await check).json()).command;
   if(mode==='retry_original'){assert.equal(receipt.state,'not_confirmed');const proof=await control('state');assert.equal(proof.processed_posts,0,'Aborted create never reaches actual server/business handler');assert.equal(proof.provider_calls,0);assert.equal(receipt.task_id,null);await page.locator('#nativeTaskReplayOriginal:not([hidden])').waitFor();const saved=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/platform/crm/native/tasks');await page.locator('#nativeTaskReplayOriginal').click();assert.equal((await saved).status(),200);assert.deepEqual(writes.at(-1).body,original,'Only explicit replay sends exact original command');assert.equal(writes.length,requestBefore+2);}else{assert.equal(receipt.state,'created');assert.notEqual(receipt.task_id,original.request_id);assert.equal(writes.length,requestBefore+1);}
   await card(text);assert.equal(new URL(page.url()).searchParams.get('task_tenant'),tenantA);
  }else if(mode==='object_revoke'){
   await openRow('native',initialTask);await page.locator('#taskFlowCard [data-task-description]').fill('PRIVATE OBJECT SCOPED DRAFT');await control('object-revoke');
   const options=await page.request.get(origin+'/api/platform/crm/native/tasks?'+new URLSearchParams({options:'1',task_id:initialTask,expected_tenant_id:tenantA,expected_user_id:String(actor)}));assert.equal(options.status(),404);assert.equal((await options.json()).error,'task_unavailable');const primary=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/platform/crm/tasks'&&new URL(r.url()).searchParams.get('task_id')===initialTask);await page.evaluate(()=>window.tenantRequestCoordinator.revalidateProfile());const denied=await primary;assert.equal(denied.status(),404);assert.equal((await denied.json()).error,'task_not_found');
   await page.waitForFunction(()=>!document.querySelector('#taskFlowCardBody [data-task-description]')&&!document.getElementById('taskFlowCard')?.textContent.includes('PRIVATE OBJECT SCOPED DRAFT'));assert.equal(await page.locator('#nativeTaskRequest').inputValue(),'');assert.equal(writes.length,0);
  }else if(mode==='external_unknown'||mode==='approval_pending'){
   await choose('kommo');await page.waitForFunction(()=>!document.getElementById('taskSubmit').disabled);await page.locator('#taskExecutor').selectOption(String(actor));if(mode==='external_unknown')await page.locator('#taskLead').selectOption('101');await page.locator('#taskBody').fill('Durable external '+mode);await page.locator('#taskDue').fill('2099-11-10T10:30');
   const sent=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/platform/crm/tasks');await page.locator('#taskSubmit').click();const response=await sent;const original=writes.at(-1).body;
   if(mode==='approval_pending'){assert.equal(response.status(),200);const receipt=await response.json();assert.equal(receipt.approval_pending,true);assert.equal(receipt.command.state,'approval_pending');assert.equal(receipt.command.task_id,null);await page.waitForFunction(()=>!document.getElementById('tenantTaskModal').classList.contains('show'));assert((await page.locator('#taskSavedNotice').innerText()).includes('awaiting approval'));assert.equal(await page.locator('#taskFlowCard.show').count(),0);}
   else{assert.equal(response.status(),409);assert.equal((await response.json()).retry_same_request,true);await page.waitForFunction(()=>!document.getElementById('taskSubmit').disabled&&document.getElementById('taskBody').disabled);await page.reload();await current(tenantA);await settled();await choose('kommo');await page.waitForFunction(()=>!document.getElementById('taskSubmit').disabled);assert.equal(await page.locator('#taskBody').inputValue(),original.text);const checked=page.waitForResponse(r=>r.request().method()==='GET'&&new URL(r.url()).searchParams.get('request_id')===original.request_id);await page.locator('#taskSubmit').click();assert.equal((await (await checked).json()).command.state,'unknown');assert.equal(await page.locator('#taskReplayOriginal').isVisible(),false);assert.equal(await page.locator('#taskBody').isDisabled(),true);}
   assert.equal(writes.length,1,'Pending/unknown command never posts again on reload or check');
  }else if(mode==='tenant_late'){
   await openRow('kommo','501');const bound=page.url();assert.equal(new URL(bound).searchParams.get('task_tenant'),tenantA);await closeCard();await control('hold');const start=taskReads.length;
   await page.locator('#tasksList [data-task-flow-open="501"]').click();let state;for(let i=0;i<100;i++){state=await control('state');if(state.pending)break;await new Promise(r=>setTimeout(r,20));}assert(state.pending>0,'Actual authorized JSON body is pending');
   const held=taskReads.slice(start).find(r=>new URL(r.url()).searchParams.get('task_id')==='501');assert(held);const response=await held.response();assert.equal(response.status(),200);
   // Hold the old body through the tenant switch. The browser must now abort it,
   // rather than wait for a successful response that can no longer finish.
   const cancelled=page.waitForEvent('requestfailed',{predicate:r=>r===held,timeout:9000});
   await Promise.all([cancelled,(async()=>{await control('session?identity=company_b');await page.evaluate(()=>window.tenantRequestCoordinator.revalidateProfile());await current(tenantB);await settled();})()]);
   assert.match(held.failure()?.errorText||'',/abort/i);
   await control('release');
   await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
   for(const id of ['taskFlowCardTitle','taskFlowCardBody','taskFlowCardActions','taskFlowCardNotice'])assert.equal((await page.locator('#'+id).textContent()).trim(),'','Old tenant private DOM clears: '+id);
   assert.equal(await page.locator('#taskFlowCard.show').count(),0);await page.goto(bound);await current(tenantB);await page.locator('#tasksFlowNotice[data-task-binding-error=true]').waitFor();assert.equal(await page.locator('#taskFlowCard.show').count(),0);assert.equal(writes.length,0);
  }else{
   await (await shownControl('#taskSearch')).fill('NO MATCH TASK XYZ');await page.waitForFunction(()=>!document.querySelector('#nativeTasksList [data-task-flow-open]')&&!document.querySelector('#tasksList [data-task-flow-open]'));assert((await page.locator('#nativeTaskCount').innerText()).includes('0'));await (await shownControl('#taskSearch')).fill('');await closeToolbar();
   await nativeForm();const text='Actual saved task '+actor;const response=await submitNative(text);assert.equal(response.status(),200);const saved=(await response.json()).task;assert(saved.id&&saved.id!==writes.at(-1).body.request_id);await card(text);await waitStatus('open');
   assert.equal(new URL(page.url()).searchParams.get('task_id'),saved.id);assert.equal(await page.evaluate(()=>history.state.taskTenant),tenantA);
   if(actor===11){await page.locator('[data-task-card-state]').click();await page.locator('#nativeTaskResolution').waitFor();await page.locator('[data-native-complete-confirm]').click();await waitStatus('completed');await page.reload();await current(tenantA);await card(text);await waitStatus('completed');await page.locator('[data-task-card-state]').click();await waitStatus('open');}
   const exact=page.url();await page.evaluate(()=>window.tenantAppNavigate('profile',true));await page.locator('#view-profile.active').waitFor();await page.goBack();await card(text);assert.equal(new URL(page.url()).searchParams.get('task_id'),saved.id);await page.goto(exact);await current(tenantA);await card(text);await closeCard();
   if(actor===81){
    await choose('kommo');await page.waitForFunction(()=>!document.getElementById('taskSubmit').disabled);await page.locator('#taskExecutor').selectOption('81');await page.locator('#taskLead').selectOption('101');await page.locator('#taskBody').fill('External actual created task');await page.locator('#taskDue').fill('2099-11-10T10:30');
    const receipt=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/platform/crm/tasks');await page.locator('#taskSubmit').click();const result=await receipt;assert.equal(result.status(),200);assert.equal((await result.json()).command.state,'created');await card('External actual created task');assert.doesNotMatch(await page.locator('#taskFlowCard [data-task-customer]').innerText(),/Contact client/,'a Kommo task type is not a customer');await closeCard();
    await openRow('kommo','501');await page.locator('#taskFlowCard [data-task-complete]').click();await page.locator('#tenantCompleteModal.show').waitFor();assert.equal(await page.locator('#taskFlowCard.show').count(),0,'Completion suspends underlying card');
    const hit=await page.locator('#completeText').evaluate(n=>{const b=n.getBoundingClientRect();return n.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));});assert.equal(hit,true,'Actual completion textarea receives input');await page.locator('#completeText').fill('Cancel then return to same task');assert.equal(await page.locator('#completeSubmit').innerText(),'Tamamla');await page.locator('#completeCancel').click();await card('A cached task');
    await page.locator('#taskFlowCard [data-task-complete]').click();await page.locator('#completeText').fill('Actual completed result');const completed=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/platform/crm/tasks/complete');await page.locator('#completeSubmit').click();const final=await completed;assert.equal(final.status(),200);assert.equal((await final.json()).completed,true);await card('A cached task');await waitStatus('completed');await page.reload();await current(tenantA);await card('A cached task');await waitStatus('completed');
   }
  }
  await page.evaluate(()=>Promise.all(window.__taskRefreshProofs||[]));
  assert.deepEqual(refreshProofs.map(proof=>proof.url).sort(),[...refreshes].sort(),'Every provider enqueue has dispatch-time authority evidence');
  for(const proof of refreshProofs){
   const url=new URL(proof.url,origin);
   assert.equal(url.pathname,'/api/platform/crm/tasks','Only selected task resource may enqueue');
   assert.equal(proof.method.toUpperCase(),'GET');
   assert.equal(url.searchParams.get('refresh'),'1','Automatic refresh is incremental');
   assert.equal(url.searchParams.has('full'),false,'App never requests full synchronization');
   assert.equal(proof.source,'kommo','Native cache reads never enqueue provider synchronization');
   assert.equal(proof.visible,true,'Only visible selected task view may enqueue');
   assert.equal(proof.active,true);assert.equal(proof.sync,true,'Proven source sync authority is required');
   assert([tenantA,tenantB].includes(proof.tenant));assert.equal(proof.actor,String(actor));
   assert.equal(url.searchParams.get('expected_tenant_id'),proof.tenant,'Enqueue is bound to current tenant at dispatch');
   assert.equal(url.searchParams.get('expected_user_id'),proof.actor,'Enqueue is bound to current actor at dispatch');
  }
  assert.deepEqual(errors,[],'Actual app has no uncaught errors');
  console.log('PASS actual task HTTP/PG/app '+mode+' '+actor+' '+width+' '+language+' writes='+writes.length);
 }finally{await context.close();await browser.close();}
})().catch(error=>{console.error(error.stack||error);process.exitCode=1;});
