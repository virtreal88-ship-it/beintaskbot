const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {installFixture}=require('./task_read_save_flow_fixture.cjs');
const artifacts=path.join(__dirname,'../output/support-workspace');fs.mkdirSync(artifacts,{recursive:true});
const read=file=>fs.readFileSync(path.join(__dirname,'..',file),'utf8');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||'/usr/bin/chromium',headless:true});
 try{for(const width of [1440,390,320]){
  const context=await browser.newContext({viewport:{width,height:900}});await context.tracing.start({screenshots:true,snapshots:true});
  const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(installFixture,{manager:false});
  await page.addInitScript(()=>{
   taskFlowFixture.profile.capabilities.modules.support=true;taskFlowFixture.profile.capabilities.modules.dialogs=true;
   const original=fetch;window.testSupport={calls:[],writes:[],allowed:true,readOnly:false,
     unassignedOffset:5,held:new Set(),pending:new Map(),aborted:[],finished:[],failures:new Map(),
     heldJournals:new Set(),journalPending:new Map(),journalAborted:[],journalFailures:new Map()};
   window.tenantOperator={hasRight:()=>testSupport.allowed,messageMarkup:items=>items.map(m=>'<p>'+m.body+'</p>').join('')};
   const tickets=[
    {id:'00000001-0000-4000-8000-000000000001',contact_name:'Учебная компания',description:'Касса не печатает чек после замены принтера. Проверить подключение и настройки.',status:'waiting',priority:'urgent',dialog_companies:[{name:'Fixture & <Company>',active:true},{name:'Fixture-Company-With-A-Very-Long-Unbroken-Registration-Name',active:false}],channel_id:'channel-a',channel_name:'Техническая поддержка',conversation_id:'conversation-a',lead_id:41,assigned_to:null,assignee_name:'',source:'ai_handoff',last_message_at:'2026-11-17T08:15:00Z',ai_state:'human',summary_state:'unavailable',suggestions:'',next_steps:'Проверить кабель и тестовую печать',risk_assessment:''},
    {id:'00000002-0000-4000-8000-000000000002',contact_name:'Учебный магазин',description:'Уточнить порядок продолжения инвентаризации на следующий день.',status:'in_progress',priority:'high',channel_id:'channel-a',channel_name:'Техническая поддержка',conversation_id:'conversation-b',lead_id:42,assigned_to:11,assignee_name:'Сотрудник поддержки',source:'manual',last_message_at:'2026-11-17T07:42:00Z',ai_state:'active',agent_id:'synthetic-agent',summary_state:'unavailable'},
    {id:'00000003-0000-4000-8000-000000000003',contact_name:'Учебный клиент',description:'Вопрос по настройке доступа нового кассира.',status:'new',priority:'normal',channel_id:'channel-a',channel_name:'Техническая поддержка',conversation_id:'conversation-c',lead_id:43,last_message_at:'2026-11-17T07:30:00Z',ai_state:'human',summary_state:'unavailable'}
   ];
   const ok=result=>new Response(JSON.stringify({success:true,result}),{headers:{'Content-Type':'application/json'}});
   const activity=ticket=>({available:true,events:[{id:'fixture-taken-'+ticket.id,kind:'taken',at:'2026-11-17T08:00:00Z',actor_name:'Сотрудник поддержки'}],omitted:false});
   function assertScope(u){
    if(u.searchParams.get('expected_tenant_id')!==String(taskFlowFixture.profile.member.tenant_id)||
       u.searchParams.get('expected_user_id')!==String(taskFlowFixture.profile.member.telegram_id))
      throw Error('Missing exact expected journal identity');
   }
   window.fetch=async(url,options={})=>{
    const u=new URL(String(url),location.href),method=options.method||'GET';
    if(!u.pathname.startsWith('/api/platform/ai/'))return original(url,options);
    testSupport.calls.push({path:u.pathname,query:u.search,method});
    if(method!=='GET'&&u.pathname.startsWith('/api/platform/ai/support-tickets/'))testSupport.writes.push({path:u.pathname,method,body:JSON.parse(options.body||'{}')});
    if(u.pathname==='/api/platform/ai/support-tickets')return ok({tickets:u.searchParams.get('search')==='absent'?[]:tickets,members:[{telegram_id:11,display_name:'Сотрудник поддержки'}],channels:[{id:'channel-a',name:'Техническая поддержка'}],next_offset:null,unresolved_count:13,unassigned_count:testSupport.unassignedOffset+tickets.filter(ticket=>ticket.assigned_to==null&&ticket.status!=='resolved').length,attention_count:1,sla_policy:testSupport.readOnly?null:{urgent:1,high:4,normal:24,low:72}});
    if(u.pathname.endsWith('/developer'))return ok({available:false});
    if(u.pathname.startsWith('/api/platform/ai/support-tickets/')){
     const ticket=tickets.find(t=>t.id===u.pathname.split('/').at(-1));
     if(!ticket)throw Error('Unexpected ticket route');
     if(method==='GET'&&u.searchParams.get('activity_only')==='1'){
      assertScope(u);
      if(testSupport.heldJournals.has(ticket.id)){
       options.signal?.addEventListener('abort',()=>testSupport.journalAborted.push(ticket.id),{once:true});
       await new Promise(resolve=>testSupport.journalPending.set(ticket.id,resolve));
      }
      const failure=testSupport.journalFailures.get(ticket.id);
      if(failure)return new Response(JSON.stringify({success:false,error:failure.message}),{status:failure.status});
      return ok({ticket_id:ticket.id,activity:activity(ticket)});
     }
     if(method==='GET'){
      const failure=testSupport.failures.get(ticket.id);
      if(failure)return new Response(JSON.stringify({success:false,error:failure.message}),{status:failure.status});
      if(testSupport.held.has(ticket.id)){
       options.signal?.addEventListener('abort',()=>testSupport.aborted.push(ticket.id),{once:true});
       await new Promise(resolve=>testSupport.pending.set(ticket.id,resolve));
       testSupport.finished.push(ticket.id);
      }
     }
     if(method==='PATCH'){
      const fields=JSON.parse(options.body);
      Object.assign(ticket,fields.action==='take'?{status:'in_progress',assigned_to:fields.expected_user_id}:fields);
     }
     if(u.searchParams.get('case_activity')==='1')return ok({ticket,capabilities:{update:!testSupport.readOnly},
       ...(u.searchParams.get('defer_case_activity')==='1'?{activity_deferred:true}:{activity:activity(ticket)}),
       messages:[],next_before:null});
     return ok({ticket,capabilities:{update:!testSupport.readOnly},messages:[],next_before:null});
    }
    if(u.pathname==='/api/platform/ai/dialogs/history'){const ticket=tickets.find(t=>String(t.lead_id)===u.searchParams.get('lead_id'));return ok({dialog:{provider:'connect',lead_id:ticket.lead_id,channel_id:ticket.channel_id,conversation_id:ticket.conversation_id},messages:[{id:'message-1',body:'Учебное сообщение клиента'}],next_before:null});}
    if(u.pathname==='/api/platform/ai/dialogs')return ok({dialogs:[],channels:[],agents:[],next_offset:null});
    if(u.pathname.endsWith('/destinations'))return ok({destinations:[]});
    if(u.pathname.endsWith('/replies'))return ok({consultations:[],replies:[]});
    if(u.pathname.includes('/public-shares'))return ok([]);
    return ok({});
   };
  });
  const assets=['tenant-operator-i18n.js','tenant-request-coordinator.js','tenant-view-demand.js','tenant-support-consultations.js','tenant-operator-dialogs.js','tenant-support-inbox.js'];
  let html=read('docs/tenant-app.html').replace(/<script\b[^>]*src="([^"]+)"[^>]*><\/script>/gi,(tag,url)=>assets.includes(path.basename(url))?'<script>'+read('docs/'+path.basename(url)).replace(/<\/script/gi,'<\\/script')+'</script>':'');
  html=html.replace('</body>',()=>'<script>'+read('docs/tenant-chakra-ui.js').replace(/<\/script/gi,'<\\/script')+'</script></body>');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
  await page.goto('https://fixture.test/app?view=support&lang=ru');await page.locator('[data-support-id]').first().waitFor();
  const ownerBadge=page.locator('#supportUnassignedCount'), originalBadge=page.locator('#supportUnresolvedCount');
  const supportNav=page.locator('button[data-view=support]');
  const bothBadges=page.locator('#supportNavCounts');
  const realTheme=await page.addStyleTag({content:read('ui/src/app-theme.css')});
  assert.equal(await ownerBadge.textContent({timeout:2500}),'7','use the server total, not displayed rows');
  assert.equal(await originalBadge.textContent(),'13','existing blue total remains independent');
  assert.equal(await ownerBadge.getAttribute('aria-label'),'Без ответственного: 7');
  await supportNav.scrollIntoViewIfNeeded();
  const badgeBounds=()=>bothBadges.evaluate(node=>{
    const rect=element=>{const b=element.getBoundingClientRect();return [b.left,b.top,b.right,b.bottom];};
    return {parent:rect(node.parentElement),blue:rect(node.firstElementChild),orange:rect(node.lastElementChild),
      blueColor:getComputedStyle(node.firstElementChild).color,orangeColor:getComputedStyle(node.lastElementChild).color};
  });
  for(const collapsed of (width>1023?[false,true]:[false])){
    await page.locator('body').evaluate((body,value)=>body.dataset.sidebar=value?'collapsed':'expanded',collapsed);
    const {parent,blue,orange,blueColor,orangeColor}=await badgeBounds();
    assert(blue[0]>=parent[0]&&orange[2]<=parent[2]+1&&blue[2]<=orange[0],JSON.stringify({width,collapsed,parent,blue,orange}));
    assert.notEqual(blueColor,orangeColor);
  }
  await page.locator('body').evaluate(body=>body.dataset.sidebar='expanded');
  await realTheme.evaluate(style=>style.remove());
  assert.equal(await page.locator('.support-row').count(),3);assert.equal(await page.locator('#supportAdvanced').isVisible(),false);
  assert.equal(await page.locator('#supportRows').getByText('Обычный',{exact:true}).count(),0);
  const list=page.locator('#supportRows'),urgent=list.locator('.support-row').first();
  const listStatus=urgent.locator('.support-status');
  assert.equal(await list.getByText('Ждёт сотрудника',{exact:true}).count(),2);
  assert.equal(await list.getByText('Взято в работу',{exact:true}).count(),1);
  assert.equal(await urgent.locator('[data-priority=urgent]').innerText(),'Срочный');
  assert.equal(await list.locator('.support-row[data-urgent]').count(),1);
  assert.equal(await urgent.getAttribute('data-urgent'),'');
  const rowStyles=await list.locator('.support-row').evaluateAll(rows=>rows.map(row=>{
    const style=getComputedStyle(row);return {background:style.backgroundColor,shadow:style.boxShadow};
  }));
  assert.notEqual(rowStyles[0].background,rowStyles[1].background);
  assert.notEqual(rowStyles[0].shadow,'none');
  assert.equal(rowStyles[1].shadow,'none','high priority remains visually distinct from urgent');
  assert.equal(rowStyles[1].background,rowStyles[2].background);
  assert(await listStatus.isVisible());
  const companyCell=urgent.locator('.support-company-cell'),chips=companyCell.locator('.support-company-chip');
  assert.equal(await chips.count(),2);
  assert.equal(await chips.first().locator('[data-user-content]').innerText(),'Fixture & <Company>');
  assert.equal(await chips.first().getAttribute('data-active'),'');
  assert.equal(await chips.last().getAttribute('data-active'),null);
  assert.notEqual(await chips.first().evaluate(n=>getComputedStyle(n).backgroundColor),
                  await chips.last().evaluate(n=>getComputedStyle(n).backgroundColor));
  assert(await companyCell.evaluate(n=>n.scrollWidth<=n.clientWidth+1),'long company names wrap');
  const companyBounds=await companyCell.boundingBox(),caseBounds=await urgent.locator('.support-case-cell').boundingBox();
  const heading=page.locator('.support-table-head [data-i18n=supportCompanies]');
  if(width>600){
    assert.equal(await heading.innerText(),'Компании');
    assert(companyBounds.x>=caseBounds.x+caseBounds.width,'companies occupy a separate desktop column');
    assert(Math.abs(companyBounds.x-(await heading.boundingBox()).x)<2);
  }else{
    assert.equal(await companyCell.locator('.support-cell-label').innerText(),'Компании');
    assert(companyBounds.y>=caseBounds.y+caseBounds.height,'mobile companies have a separate block');
    assert.equal(await list.locator('.support-company-cell').nth(1).isVisible(),false);
  }
  assert(await page.locator('#supportSearch').evaluate(n=>!!n.form&&!Array.from(n.form.elements).some(e=>e.type==='password')));
  const screenshot=label=>page.screenshot({path:path.join(artifacts,`${width}-${label}.png`)});
  await screenshot('queue');
  assert(await page.locator('#supportInbox').evaluate(n=>n.scrollWidth<=n.clientWidth+1),'queue fits viewport');
  await page.locator('#supportSlaSettings>summary').click();
  assert(await page.locator('#supportSlaSettings form').evaluate(n=>{const r=n.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.bottom<=innerHeight;}),'settings fit viewport');
  await page.locator('#supportSlaSettings>summary').click();
  const before=await page.evaluate(()=>testSupport.calls.length);await page.locator('#supportFiltersToggle').click();await page.locator('#supportAdvanced').waitFor();assert.equal(await page.evaluate(()=>testSupport.calls.length),before,'expanding filters is local');
  await page.locator('#supportChannel').selectOption('channel-a');await page.waitForFunction(()=>testSupport.calls.some(c=>c.query.includes('channel_id=channel-a')));
  await page.locator('#supportFiltersToggle').click();assert.match(await page.locator('#supportFiltersToggle').textContent(),/1/,'collapsed filters retain their active count');
  await page.locator('#supportMine').click();await page.waitForFunction(()=>document.getElementById('supportMine').getAttribute('aria-pressed')==='true');
  await page.locator('#supportSearch').focus();await page.locator('#supportSearch').fill('absent');await page.locator('#supportSearch').press('Enter');await page.locator('.support-empty').waitFor();assert.equal(new URL(page.url()).searchParams.get('view'),'support');assert.equal(await ownerBadge.textContent(),'7');
  await page.locator('#supportSearch').focus();await page.locator('#supportSearch').fill('');await page.locator('[data-support-id]').first().waitFor();
  const firstId=await page.locator('[data-support-id]').first().getAttribute('data-support-id');
  await page.evaluate(id=>testSupport.heldJournals.add(id),firstId);
  await page.locator('[data-support-id]').first().click();await page.locator('#supportTicketTitle').waitFor();
  await page.waitForFunction(id=>testSupport.journalPending.has(id),firstId);
  assert.match(await page.locator('#supportDescription').inputValue(),/Касса не печатает/);
  assert.equal(await page.locator('#supportCaseStatus').textContent(),'Ждёт сотрудника');
  assert.equal(await page.locator('#supportEditAssignee').inputValue(),'');
  assert.equal(await page.locator('#supportActionLog .support-action-item').count(),0);
  const initialPaths=await page.evaluate(id=>testSupport.calls.filter(c=>c.path.endsWith('/'+id)).map(c=>c.query),firstId);
  assert(initialPaths[0].includes('defer_case_activity=1')&&initialPaths[1].includes('activity_only=1'));
  assert(initialPaths.every(q=>!q.includes('card_history=1')));
  await page.locator('#supportEditDescription').click();
  await page.locator('#supportDescription').fill('Draft before the journal');
  await page.locator('#supportDescription').evaluate(n=>{window.firstPaintEditor=n;n.setSelectionRange(4,4);});
  await page.evaluate(id=>{testSupport.heldJournals.delete(id);testSupport.journalPending.get(id)();},firstId);
  await page.locator('#supportActionLog .support-action-item').waitFor();
  assert(await page.locator('#supportDescription').evaluate(n=>n===window.firstPaintEditor&&document.activeElement===n&&n.selectionStart===4));
  assert.equal(await page.locator('#supportDescription').inputValue(),'Draft before the journal');
  await page.locator('#supportCloseDescription').click();
  assert.equal(await page.locator('#supportHistory').count(),0,'the case overview contains no accepted-to-case message transcript');
  assert.equal(await page.getByText('После замены принтера чек не печатается.',{exact:true}).count(),0,'customer chat messages remain in the linked dialogue');
  await page.locator('#supportActionLog').waitFor({state:'visible'});
  assert.equal(await page.locator('#supportActionLog').getByText('Сотрудник поддержки').count(),1);
  await screenshot('overview');assert.equal(await page.locator('#supportTakeover').count(),0);
  if(await page.locator('#supportTab-details').isVisible())await page.locator('#supportTab-details').click();
  const status=page.locator('#supportCaseData .support-data-block dl dd#supportCaseStatus');
  const actions=page.locator('#supportCaseData #supportCaseActions'),take=actions.locator('#supportTake'),resolve=actions.locator('#supportResolve');
  assert.equal(await status.innerText(),'Ждёт сотрудника');
  assert.equal(await listStatus.textContent(),await status.textContent());
  assert.equal(await status.locator('..').locator('dt').innerText(),'Статус');
  assert(await take.isVisible());assert(await resolve.isVisible());assert.equal(await page.locator('#supportSummaryText').count(),0);
  if(width>600)await page.locator('#supportTab-dialog').click();
  const detailsBox=await page.locator('#supportPanel-details').boundingBox(),dialogBox=await page.locator('#supportPanel-dialog').boundingBox();
  if(width>600){assert(dialogBox&&detailsBox.x+detailsBox.width<=dialogBox.x,'data and conversation appear side by side');}
  else{assert.equal(dialogBox,null,'mobile shows one panel at a time');const modalBox=await page.locator('#supportDetailContent').boundingBox();assert(modalBox.height>=899,'mobile card fills viewport');}
  assert(await page.locator('#supportDetailContent').evaluate(n=>n.scrollWidth<=n.clientWidth+1),'card fits viewport');
  await page.locator('#supportTab-overview').click();
  assert.equal(await take.isVisible(),width>=900,'the actions follow the visibility of the left panel');
  assert.equal(await page.locator('#supportHeaderMenu #supportEditDescription').count(),0);
  assert.equal(await page.locator('#supportDescription').getAttribute('readonly'),'');
  await page.locator('#supportCaseActivity').getByRole('button',{name:'Редактировать описание',exact:true}).click();
  assert.equal(await page.locator('#supportDescription').evaluate(node=>document.activeElement===node&&!node.readOnly),true);
  assert.equal(await page.locator('dialog[open]').count(),0);
  await page.locator('#supportDescription').fill('Unsaved case description');
  await page.locator('#supportCloseDescription').click();
  assert.equal(await page.locator('#supportTab-developer').count(),0,'the removed developer tab is not available in the case workspace');
  await page.locator('#supportTab-overview').click();
  assert.equal(await page.locator('#supportDescription').inputValue(),'Unsaved case description');
  await screenshot('card');if(await page.locator('#supportTab-details').isVisible())await page.locator('#supportTab-details').click();assert.equal(await page.locator('#supportCaseContext').count(),0);assert.equal(await page.locator('#supportCaseMaterials').count(),0);
  await take.click();
  await page.locator('#supportCaseStatus[data-status=in_progress]').waitFor();
  assert.equal(await status.innerText(),'Взято в работу');assert.equal(await take.isVisible(),false);
  await page.waitForFunction(()=>document.querySelector('#supportUnassignedCount')?.textContent==='6');
  await resolve.click();
  await page.locator('#supportCaseStatus[data-status=resolved]').waitFor();
  assert.equal(await status.innerText(),'Решено');assert.equal(await actions.isVisible(),false);
  assert.equal(await page.locator('#supportDescription').inputValue(),'Unsaved case description');
  assert.deepEqual(await page.evaluate(()=>testSupport.writes.map(({body})=>body.action||body.status)),['take','resolved']);
  await page.locator('#supportClose').click();await page.locator('#supportDetail').waitFor({state:'hidden'});
  assert(await page.locator('[data-support-id]').first().evaluate(n=>n===document.activeElement));
  // Removed AI diagnostics are not mounted even for a historically active AI.
  await page.locator('[data-support-id]').nth(1).click();await page.locator('#supportTicketTitle').waitFor();assert.equal(await page.locator('.support-card-header .support-ai-state[role="status"]').count(),0);await page.locator('#supportClose').click();
  await page.evaluate(()=>testSupport.readOnly=true);await page.locator('[data-support-id]').first().click();await page.locator('#supportTicketTitle').waitFor();
  if(await page.locator('#supportTab-details').isVisible())await page.locator('#supportTab-details').click();
  assert.equal(await status.innerText(),'Решено');assert(await page.locator('#supportSave').isDisabled());
  assert.equal(await take.isVisible(),false);assert.equal(await resolve.isVisible(),false);
  if(width===1440){
    await page.locator('#supportClose').click();
    const rows=page.locator('[data-support-id]');
    const ids=await rows.evaluateAll(nodes=>nodes.map(node=>node.dataset.supportId));
    await page.evaluate(ids=>{testSupport.held=new Set(ids)},ids);
    await rows.nth(0).click();
    await page.waitForFunction(id=>testSupport.pending.has(id),ids[0]);
    for(let index=1;index<ids.length;index++){
      await page.evaluate(index=>document.querySelectorAll('[data-support-id]')[index].click(),index);
      await page.waitForFunction(id=>testSupport.pending.has(id),ids[index]);
    }
    assert.match(await page.locator('.support-card-header h2').textContent(),/#00000003/);
    assert.equal(await page.locator('.support-opening .support-status').innerText(),'Ждёт сотрудника');
    assert.equal(await page.locator('#supportDescription,#supportTake,#supportResolve,#supportSave').count(),0);
    await page.evaluate(ids=>{testSupport.held.clear();testSupport.pending.get(ids[2])()},ids);
    await page.locator('#supportTicketTitle').waitFor();
    const description=await page.locator('#supportDescription').inputValue();
    assert.match(description,/нового кассира/);
    await page.evaluate(ids=>{for(const id of ids.slice(0,2))testSupport.pending.get(id)()},ids);
    await page.waitForFunction(()=>testSupport.finished.length===3);
    assert.deepEqual(await page.evaluate(()=>testSupport.aborted),ids.slice(0,2));
    assert.equal(await page.locator('#supportDescription').inputValue(),description);
    assert(await page.locator('#supportSave').isDisabled());
    await page.locator('#supportClose').click();
    await page.waitForFunction(()=>!new URL(location.href).searchParams.has('support_ticket_id'));

    await page.evaluate(id=>testSupport.failures.set(id,{status:403,message:'Нет доступа к обращению.'}),ids[0]);
    await rows.first().click();
    await page.locator('#supportDetailNotice').filter({hasText:'Нет доступа к обращению.'}).waitFor();
    assert.equal(await page.locator('#supportDescription,#supportTake,#supportResolve,#supportSave,.support-opening .support-status').count(),0);
    await page.evaluate(id=>testSupport.failures.delete(id),ids[0]);
    await page.locator('#supportRetry').click();
    await page.locator('#supportTicketTitle').waitFor();
    assert(await page.locator('#supportSave').isDisabled());

    // A late journal cannot recolor another card or revive one after closing.
    await page.locator('#supportClose').click();
    await page.evaluate(ids=>{testSupport.heldJournals.add(ids[0]);testSupport.heldJournals.add(ids[1]);},ids);
    await rows.first().click();await page.waitForFunction(id=>testSupport.journalPending.has(id),ids[0]);
    await page.evaluate(()=>document.querySelectorAll('[data-support-id]')[1].click());
    await page.waitForFunction(id=>testSupport.journalPending.has(id),ids[1]);
    await page.evaluate(id=>{testSupport.heldJournals.delete(id);testSupport.journalPending.get(id)();},ids[0]);
    assert.equal(await page.locator('#supportActionLog .support-action-item').count(),0);
    assert.match(await page.locator('#supportDescription').inputValue(),/инвентаризации/);
    await page.locator('#supportClose').click();
    await page.evaluate(id=>{testSupport.heldJournals.delete(id);testSupport.journalPending.get(id)();},ids[1]);
    assert.deepEqual(await page.evaluate(()=>testSupport.journalAborted),ids.slice(0,2));
    assert.equal(await page.locator('#supportDetail').isVisible(),false);

    // A transient journal error leaves the card and editor available, while
    // an authorization failure invalidates the previously displayed card.
    await page.evaluate(id=>testSupport.journalFailures.set(id,{status:503,message:'Busy journal'}),ids[0]);
    await rows.first().click();await page.locator('#supportTicketTitle').waitFor();
    await page.locator('#supportActionLog').filter({hasText:'Журнал действий временно недоступен'}).waitFor();
    assert(await page.locator('#supportDescription').isVisible());
    await page.locator('#supportClose').click();
    await page.evaluate(id=>testSupport.journalFailures.set(id,{status:403,message:'Доступ к журналу отозван.'}),ids[0]);
    await rows.first().click();await page.locator('#supportDetailNotice').filter({hasText:'Доступ к журналу отозван.'}).waitFor();
    assert.equal(await page.locator('#supportDescription,#supportSave,.support-opening .support-status').count(),0);
    await page.evaluate(id=>testSupport.journalFailures.delete(id),ids[0]);
    await page.locator('#supportRetry').click();await page.locator('#supportTicketTitle').waitFor();

    // The close button starts a history traversal. Selecting again while it
    // is pending must keep the new case and its URL.
    await page.evaluate(()=>{
      document.querySelector('#supportClose').click();
      document.querySelectorAll('[data-support-id]')[1].click();
    });
    await page.waitForFunction(id=>new URL(location.href).searchParams.get('support_ticket_id')===id&&
      document.querySelector('#supportTicketTitle')?.title===id&&!document.querySelector('#supportDetail').hidden,ids[1]);
  }
  await page.evaluate(()=>{testSupport.unassignedOffset=-1;document.querySelector('#supportRefresh').click();});
  await page.waitForFunction(()=>!document.querySelector('#supportUnassignedCount'));
  assert.equal(await originalBadge.textContent(),'13','zero unassigned does not hide the blue total');
  await page.evaluate(()=>{testSupport.unassignedOffset=5;document.querySelector('#supportRefresh').click();});
  await page.waitForFunction(()=>document.querySelector('#supportUnassignedCount')?.textContent==='6');
  // The rights rollout hides the whole page without weakening the badge guard.
  const readsBeforeHide=await page.evaluate(()=>{
    const profile=taskFlowFixture.profile;
    document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{...profile,
      capabilities:{...profile.capabilities,hidden_module_pages:['support']}}}));
    return testSupport.calls.filter(call=>call.path.endsWith('/support-tickets')&&call.method==='GET').length;
  });
  assert.equal(await ownerBadge.count(),0);assert.equal(await bothBadges.count(),0);
  await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-support-changed')));
  assert.equal(await page.evaluate(()=>testSupport.calls.filter(call=>call.path.endsWith('/support-tickets')&&call.method==='GET').length),readsBeforeHide);
  // Even a spurious server field must never be shown to another role.
  await page.evaluate(()=>{const viewer=taskFlowFixture.profile;viewer.member.role='admin';
    document.dispatchEvent(new CustomEvent('tenant-profile',{detail:viewer}));});
  await page.waitForFunction(()=>document.querySelector('#supportUnresolvedCount').textContent==='13');
  assert.equal(await ownerBadge.count(),0);assert.equal(await bothBadges.count(),0);
  // Permission loss removes list, modal, and previously shown counts.
  await page.evaluate(()=>{testSupport.allowed=false;document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{...taskFlowFixture.profile,capabilities:{modules:{support:false}},member:{...taskFlowFixture.profile.member,active:false}}}));});
  assert.equal(await page.locator('.support-row').count(),0);assert.equal(await page.locator('#supportDetail').isVisible(),false);assert.equal(await page.locator('#supportCount').textContent(),'');
  assert.equal(await page.evaluate(()=>testSupport.writes.length),2,'UI exploration and denial never trigger sends/AI/extra writes');assert.deepEqual(errors,[]);
  await context.tracing.stop({path:path.join(artifacts,`${width}.zip`)});await context.close();
 }
 console.log('PASS: built app support queue/card at 1440/390/320, filters, Enter, draft, actions, read-only and permission revocation.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
