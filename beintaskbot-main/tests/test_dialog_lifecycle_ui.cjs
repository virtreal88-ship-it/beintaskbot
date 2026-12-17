const fs=require('node:fs'),assert=require('node:assert/strict');
const {JSDOM}=require(process.env.SUPPORT_CASES_JSDOM||'jsdom');
const read=p=>fs.readFileSync(p,'utf8'),tick=()=>new Promise(r=>setTimeout(r,0));
(async()=>{
 await verifyInternalComment();await verifyInternalComment(false);await verifyImmediateListState(false);await verifyImmediateListState(true);await verifyOwnerOverview();await verifySidebarTransfer();await verifySidebarTransfer('admin');await verifySidebarTransfer('owner');
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://example.test/app?view=dialogs',runScripts:'outside-only'}),w=dom.window,d=w.document;
 const profile={member:{tenant_id:'tenant',telegram_id:33,role:'owner',active:true},capabilities:{modules:{dialogs:true,support:true}}};
 let route={provider:'connect',lead_id:41,channel_id:'channel',conversation_id:'client',agent_id:'agent',agent_name:'Agent',state:'human',can_send:false,send_block_reason:'dialog_accept_required',controls_allowed:true,available_actions:['resume'],lifecycle_enabled:true,lifecycle:{id:'episode',state:'waiting',revision:1,can_accept:true,last_inbound_id:'latest-inbound'}};
 const rhetoricalEvent={id:'rhetorical-event',kind:'no_reply',at:'2026-01-01T00:30:00Z'};
 const startedEvent={id:'started-event',kind:'start',at:'2026-01-01T01:00:00Z',employee_name:'Alina'};
 let rhetoricalHistoryPause,startHistoryPause;
 let failed=false,hold=false,release,denyHistory=false,denyCase=false;let caseResult={case_state:'completed',case_id:'draft'};const calls=[];
 w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});w.alert=()=>{};
 w.fetch=async(url,options={})=>{url=String(url);const body=options.body?JSON.parse(options.body):null;calls.push({url,body});let result;
  if(url.endsWith('dialogs_lifecycle')){
   if(body.action==='case'&&denyCase)return{ok:false,status:404,json:async()=>({success:false,error:'Ownership changed'})};
   if(hold)await new Promise(r=>release=r);
   if(failed)throw Error('Network interrupted');
   if(body.action==='accept'){route={...route,send_block_reason:'',can_send:true,lifecycle:{id:'episode',state:'accepted',operator_id:33,accepted_by_name:'Operator & <b>Example</b>',revision:2,can_accept:false,can_takeover:false,can_start:false,can_dismiss:false,can_submit_case:false,no_reply_needed:false,can_close:true,can_transfer:true,last_inbound_id:'latest-inbound',transfer_targets:[{employee_id:44,name:'Hüseyn'}]},missed_call_pending:false};}
   if(body.action==='start'){route={...route,archive_read_only:false,can_send:true,lifecycle:{id:'new-episode',state:'accepted',operator_id:33,revision:8,can_close:true,can_transfer:true}};}
   if(body.action==='close'){route={...route,can_send:false,lifecycle:{...route.lifecycle,state:'closed',revision:3,can_close:false,can_transfer:false,can_submit_case:true}};}
   if(body.action==='dismiss'){route={...route,lifecycle:{...route.lifecycle,revision:5,no_reply_needed:true,can_dismiss:false}};}
   const operatorEvent={dismiss:rhetoricalEvent,start:startedEvent}[body.action];
   result={lifecycle:route.lifecycle,controls:{lifecycle:route.lifecycle,can_send:route.can_send},...(body.action==='case'?caseResult:{}),...(operatorEvent?{operator_event:operatorEvent}:{})};
  }else if(url.includes('/dialogs/history')){if(rhetoricalHistoryPause)await rhetoricalHistoryPause;if(startHistoryPause)await startHistoryPause;if(denyHistory)return{ok:false,status:404,json:async()=>({success:false,error:'Unavailable'})};result={dialog:{...route},messages:[{id:'message',body:'Private customer message',direction:'incoming'}],next_before:null,
   ...(route.lifecycle.no_reply_needed?{operator_events:[rhetoricalEvent]}:route.lifecycle.id==='new-episode'?{operator_events:[startedEvent]}:{})};}
  else if(url.includes('/dialogs?'))result={dialogs:[],channels:[],agents:[],attention_count:0,next_offset:null};
  else if(url.includes('/api/platform/me'))return{ok:true,json:async()=>profile};
  else if(url.includes('/dialogs/read'))result={updated:true};
  else throw Error('Unexpected request '+url);
  return{ok:true,status:200,json:async()=>({success:true,result})};
 };
 w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-operator-dialogs.js'));await tick();await tick();
 await w.tenantOperator.openDialog(route);await tick();
 assert.equal(d.querySelector('#operatorSendReason').textContent,'','the accept action stays visible without an extra instruction above the composer');
 assert(d.querySelector('#operatorAcceptAction [data-operator-lifecycle=accept]'));assert(d.querySelector('#operatorAcceptAction').nextElementSibling.classList.contains('operator-composer'),'accept action is directly above composer, outside scrolling history');assert(!d.querySelector('.operator-chat-scrollarea #operatorAcceptAction'));assert(!d.querySelector('[data-operator-complete]'));assert(!d.querySelector('[data-operator-create-ticket]'));assert(!d.querySelector('[data-operator-action=resume]'));assert(d.querySelector('#sendChat').disabled);assert(d.querySelector('#operatorTraining').hidden);
 assert(d.querySelector('[data-client-accepted-by]').hidden,'waiting routes do not display an inferred name');
 failed=true;d.querySelector('[data-operator-lifecycle=accept]').click();await tick();const first=calls.find(c=>c.body?.action==='accept').body;assert.equal(first.expected_revision,1);assert.equal(first.expected_tenant_id,'tenant');assert.equal(first.expected_user_id,33);
 failed=false;hold=true;d.querySelector('[data-operator-lifecycle=accept]').click();d.querySelector('[data-operator-lifecycle=accept]').click();await tick();assert.equal(calls.filter(c=>c.body?.action==='accept').length,2);assert.equal(calls.filter(c=>c.body?.action==='accept')[1].body.request_id,first.request_id,'retry retains exact receipt');hold=false;release();await tick();await tick();assert(!d.querySelector('[data-operator-lifecycle=accept]'));assert.equal(d.querySelector('[data-operator-lifecycle=close]').parentElement.nextElementSibling.id,'operatorAIReply');assert(!d.querySelector('#sendChat').disabled);
 const acceptedBy=d.querySelector('#operatorClientCard [data-client-accepted-by]');
 assert.equal(acceptedBy.querySelector('small').textContent,'Dialoqu qəbul edən');
 assert.equal(acceptedBy.querySelector('span').textContent,'Operator & <b>Example</b>');
 assert(!acceptedBy.querySelector('b'),'names are rendered as text');
 assert(!d.querySelector('#operatorConversationHeader').textContent.includes('Operator &'));
 const composerBeforeNameChange=d.querySelector('#chatText');
 const {accepted_by_name, ...previousLife}=route.lifecycle;
 route={...route,lifecycle:previousLife};
 await w.tenantOperator.openDialog(route);
 assert.equal(d.querySelector('#chatText'),composerBeforeNameChange,'name-only refresh keeps the editor intact');
 assert(d.querySelector('[data-client-accepted-by]').hidden,'clearing the name hides the same row');
 assert.equal(acceptedBy.querySelector('span').textContent,'','clearing the name removes old text');
 assert(d.querySelector('#operatorSidebarTransfer [data-operator-lifecycle=transfer]'));assert(!d.querySelector('#operatorMoreActions [data-operator-lifecycle=transfer]'));assert(!d.querySelector('#operatorLifecycleModal'));
 d.querySelector('[data-operator-lifecycle=close]').click();await tick();await tick();assert(d.querySelector('[data-operator-lifecycle=case]'));assert(!d.querySelector('[data-operator-lifecycle=accept]'));assert(!d.querySelector('[data-operator-lifecycle=close]'));assert(d.querySelector('#sendChat').disabled);assert.equal(calls.filter(c=>c.body?.action==='case').length,0,'close never creates a case');assert(!calls.some(c=>c.url.includes('support-tickets/complete')||c.url.includes('knowledge-candidates')));
 d.querySelector('[data-operator-lifecycle=case]').click();await tick();assert.equal(calls.filter(c=>c.body?.action==='case').length,1);
 route={...route,can_send:false,lifecycle:{state:'waiting',revision:4,can_accept:true,last_inbound_id:'latest-inbound',completed_episodes:[{id:'old-completed',accepted_at:'2026-01-01T00:00:00Z',closed_at:'2026-01-01T00:01:00Z',case_id:null},{id:'already-sent',accepted_at:'2025-01-01T00:00:00Z',closed_at:'2025-01-01T00:01:00Z',case_id:'saved'}]}};
 caseResult={case_state:'not_suitable',case_id:null,suitability:{suitable:false,reason:'Only a greeting; no reusable knowledge'}};await w.tenantOperator.openDialog(route);d.querySelector('[data-operator-lifecycle=case]').click();await tick();assert.equal(calls.filter(c=>c.body?.action==='case').length,1,'opening historical case selector never submits');
 let episodeModal=d.querySelector('#operatorLifecycleModal'),episodeSelect=episodeModal.querySelector('[data-episode-select]');assert(episodeModal.querySelector('[type=submit]').disabled);assert(episodeSelect.querySelector('[value="already-sent"]').disabled);episodeSelect.value='old-completed';episodeSelect.dispatchEvent(new w.Event('change'));episodeModal.querySelector('form').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await tick();await tick();assert.equal(calls.filter(c=>c.body?.action==='case').at(-1).body.episode_id,'old-completed');assert.equal(calls.filter(c=>c.body?.action==='case').at(-1).body.expected_revision,4);assert.match(d.querySelector('#operatorChatError').textContent,/Only a greeting/);
 denyCase=true;d.querySelector('[data-operator-lifecycle=case]').click();episodeModal=d.querySelector('#operatorLifecycleModal');episodeSelect=episodeModal.querySelector('select');episodeSelect.value='old-completed';episodeSelect.dispatchEvent(new w.Event('change'));episodeModal.querySelector('form').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));await tick();await tick();assert(!d.querySelector('#chatRows'),'stale ownership blocks historical submission and clears chat');assert(!d.querySelector('#operatorLifecycleModal'));denyCase=false;
 d.querySelector('#operatorLifecycle').value='active';
 route={...route,can_send:false,lifecycle:{state:'waiting',revision:4,can_accept:true,last_inbound_id:'latest-inbound',can_dismiss:true}};
 await w.tenantOperator.openDialog(route);assert(!d.querySelector('[data-operator-lifecycle=dismiss]'),'waiting never shows rhetorical even if an older server advertises it');
 route={...route,can_send:true,lifecycle:{state:'accepted',revision:4,operator_id:33,can_close:true,last_inbound_id:'latest-inbound',can_dismiss:true}};
 await w.tenantOperator.openDialog(route);const rhetorical=d.querySelector('[data-operator-lifecycle=dismiss]');
 assert.equal(rhetorical.getAttribute('aria-label'),'Ritorik sual');assert(rhetorical.querySelector('svg'));assert.equal(rhetorical.nextElementSibling.dataset.operatorLifecycle,'close');
 let resumeRhetoricalHistory;
 rhetoricalHistoryPause=new Promise(resolve=>{resumeRhetoricalHistory=resolve;});
 rhetorical.click();await tick();await tick();assert.equal(calls.find(c=>c.body?.action==='dismiss').body.message_id,'latest-inbound');
 const renderedRhetorical=()=>d.querySelectorAll('#chatRows [data-operator-timeline-event="rhetorical-event"]');
 assert.equal(renderedRhetorical().length,1,'the POST receipt renders the event before history refresh returns');
 assert.equal(renderedRhetorical()[0].firstElementChild.textContent,'Cavab ritorikdir');
 rhetoricalHistoryPause=null;resumeRhetoricalHistory();await tick();await tick();
 assert.equal(renderedRhetorical().length,1,'history refresh reconciles the same audit ID');
 assert(d.querySelector('#chatRows'),'rhetorical mark retains the active conversation');assert(d.querySelector('[data-operator-lifecycle=dismiss]').disabled);assert.equal(d.querySelector('[data-operator-lifecycle=dismiss]').getAttribute('aria-pressed'),'true');
 assert(d.querySelector('[data-operator-lifecycle=close]'),'rhetorical mark keeps explicit completion');assert(!d.querySelector('#sendChat').disabled);
 assert.equal(calls.filter(c=>c.body?.action==='case').length,3);
 assert.equal(calls.find(c=>c.body?.action==='dismiss').body.individual_no_reply,true);
 route={...route,lifecycle:{state:'waiting',revision:5,can_accept:true,last_inbound_id:null}};await w.tenantOperator.openDialog(route);assert(d.querySelector('[data-operator-lifecycle=accept]'),'owner can explicitly accept a waiting dialogue without an incoming message');
 route={...route,archive_read_only:true,can_send:false,lifecycle:{state:'closed',revision:7,operator_id:22,can_start:true}};
 let archiveAcknowledged=0;w.tenantSharedReminders={markRows(){},mountCard(){},dialogOpened(){archiveAcknowledged++;}};
 const beforeArchive=calls.filter(c=>c.url.includes('/dialogs/read')).length;
 await w.tenantOperator.openDialog(route,false,'',{userOpened:true});
 assert(d.querySelector('#chatRows').textContent.includes('Private customer message'));
 assert(!d.querySelector('#operatorConversationNameInput'),'archive readers cannot edit the display name');
 assert(!d.querySelector('[data-operator-lifecycle=transfer]'));
 assert(d.querySelector('#sendChat').disabled);
 assert.equal(archiveAcknowledged,0,'opening read-only history must not acknowledge another operator’s reminder');
 assert.equal(calls.filter(c=>c.url.includes('/dialogs/read')).length,beforeArchive);
 const start=d.querySelector('[data-operator-lifecycle=start]');
 assert(start,'closed dialog has a start action');
 assert.equal(start.textContent,'Dialoqa başla','start action is localized');
 assert.equal(d.querySelector('#operatorAcceptAction').nextElementSibling.classList.contains('operator-composer'),true);
 let resumeStartHistory;
 startHistoryPause=new Promise(resolve=>{resumeStartHistory=resolve;});
 start.click();await tick();await tick();
 assert.equal(calls.find(c=>c.body?.action==='start').body.expected_revision,7);
 const renderedStart=()=>d.querySelectorAll('#chatRows [data-operator-timeline-event="started-event"]');
 assert.equal(renderedStart().length,1,'the start receipt renders the system event before history refresh returns');
 assert.equal(renderedStart()[0].firstElementChild.textContent,'Alina · Dialoq başladıldı');
 assert(d.querySelector('#sendChat').disabled,'archive remains read-only while fresh permissions are loading');
 startHistoryPause=null;resumeStartHistory();await tick();await tick();
 assert.equal(renderedStart().length,1,'history refresh reconciles the same start audit ID');
 assert(!d.querySelector('[data-operator-lifecycle=start]'));
 assert(!d.querySelector('#sendChat').disabled);
 assert(!calls.some(c=>c.url.includes('/send')),'starting a dialog sends no customer message');
 await w.tenantOperator.openDialog(route);denyHistory=true;await w.tenantOperator.openDialog(route);assert(!d.querySelector('#chatRows'),'access rejection clears rendered history');assert(!d.querySelector('#chatText'));assert(!d.querySelector('[data-operator-lifecycle]'));
 dom.window.close();console.log('dialog lifecycle UI passed');
})().catch(error=>{console.error(error);process.exitCode=1;});

async function verifyOwnerOverview(){
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://example.test/app?view=dialogs',runScripts:'outside-only'}),w=dom.window,d=w.document;
 const profile={member:{tenant_id:'tenant',telegram_id:33,role:'owner',active:true},capabilities:{modules:{dialogs:true,support:true},tiktok_zernio_read:{dialogs:true,source_id:"zernio-source"}}};
 const observer={provider:'connect',lead_id:77,channel_id:'a',conversation_id:'other',customer_name:'Other',customer_kind:'contact',
  lifecycle_enabled:true,archive_read_only:true,owner_overview_read_only:true,can_send:false,can_use_copilot:false,
  lifecycle:{state:'accepted',revision:1,operator_id:22,current_operator_name:'<Current operator>',accepted_by_name:'Original operator'}};
 const takeoverEvent={id:'takeover-event',kind:'takeover',at:'2026-01-01T02:00:00Z',employee_name:'Алина'};
 let viewRoute=observer,takeoverHistoryPause,takeoverRequest;
 const calls=[];let acks=0;
 w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});
 w.tenantSharedReminders={markRows(){},dialogOpened(){acks++;}};
 w.fetch=async(value,opt={})=>{
   const url=new URL(String(value),w.location.origin);calls.push({url,method:opt.method||'GET',body:opt.body?JSON.parse(opt.body):null});
   const success=result=>({ok:true,status:200,json:async()=>({success:true,result})});
   if(url.pathname.endsWith('/dialogs/preferences'))return success({lifecycle:'all'});
   if(url.pathname.endsWith('/dialogs')){
     const isOverview=url.searchParams.get('owner_overview')==='1';
     return success({dialogs:isOverview?[viewRoute]:[],agents:[],channels:[{id:'connect:a',name:'A'}],next_offset:null});
   }
   if(url.pathname.endsWith('/dialogs_lifecycle')){
     takeoverRequest=JSON.parse(opt.body);
     assert.equal(takeoverRequest.action,'takeover');
     viewRoute={...observer,archive_read_only:false,owner_overview_read_only:false,can_send:true,
       lifecycle:{state:'accepted',revision:2,operator_id:33,can_close:true,current_operator_name:'New operator'}};
     return success({lifecycle:viewRoute.lifecycle,operator_event:takeoverEvent});
   }
   if(url.pathname.endsWith('/dialogs/history')){
     if(takeoverHistoryPause)await takeoverHistoryPause;
     if(viewRoute===observer)assert.equal(url.searchParams.get('owner_overview'),'1');
     assert.equal(url.searchParams.get('expected_user_id'),'33');
     return success({dialog:viewRoute,messages:[{id:'message',direction:'incoming',body:'Visible to owner only'}],next_before:null,
       ...(viewRoute===observer?{}:{operator_events:[takeoverEvent]})});
   }
   if(url.pathname.endsWith('/dialogs/read'))return success({updated:true});
   if(url.pathname.endsWith('/me'))return {ok:true,json:async()=>profile};
   throw Error('Unexpected request '+url);
 };
 w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-operator-dialogs.js'));
 const tiktokMounts=[],instagramMounts=[];
 profile.capabilities.instagram_inbox='instagram-source';
 profile.capabilities.operator_widget=true;
 const instagramQueues=[];
 w.tenantInstagramDialogs={mount:(_member,source,_search,queue,_own,_notice,age)=>{instagramMounts.push({source,age});instagramQueues.push(queue);},close:()=>{}};
 w.tenantZernioTrial={mount:(_member,source,_search,options)=>tiktokMounts.push({source,options}),hasActiveChat:()=>false};
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));
 await w.tenantOperator.refresh();
 const lifecycle=d.querySelector('#operatorLifecycle');
 const companyAge=d.querySelector('#operatorCompanyAge');
 assert.equal(d.querySelectorAll('#operatorAdvanced select').length,5);
 assert.deepEqual([...companyAge.options].map(option=>option.value),['all','new','old']);
 assert.equal(companyAge.value,'all');
 assert(!companyAge.disabled,'company filter is available with All sources');
 assert(d.querySelector('#operatorCompanyAgeHint').hidden);
 assert.deepEqual([...lifecycle.options].map(option=>option.value),['all','new','active','completed']);
 const channel=d.querySelector('#operatorChannel');
 assert.equal(channel.closest('#operatorAdvanced'),d.querySelector('#operatorAdvanced'),'channel is available inside advanced filters');
 assert.deepEqual([...channel.options].map(option=>option.value),['','connect:a']);
 channel.value='connect:a';channel.onchange();await tick();await tick();
 assert.equal(channel.value,'connect:a');
 assert(calls.some(call=>call.url.pathname.endsWith('/dialogs/preferences')&&call.body?.channel==='connect:a'),'selection is saved on the server');
 const list=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert.equal(list.get('lifecycle'),'all');assert(!list.has('lifecycle_state'));assert.equal(list.get('channel'),'connect:a');
 assert(!companyAge.disabled,'WhatsApp channel enables the company filter');
 assert(d.querySelector('#operatorCompanyAgeHint').hidden);
 assert(!list.has('company_age'),'All does not send an extra filter');
 companyAge.value='new';companyAge.onchange();await tick();await tick();
 assert.equal(calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.get('company_age'),'new');
 assert(calls.some(c=>c.url.pathname.endsWith('/dialogs/preferences')&&c.body?.company_age==='new'));
 companyAge.value='old';companyAge.onchange();await tick();await tick();
 assert.equal(calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.get('company_age'),'old');
 channel.value='';channel.onchange();await tick();await tick();
 assert(!companyAge.disabled,'clearing the channel keeps the age filter active');
 const allSources=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert(!allSources.has('sources'));assert.equal(allSources.get('company_age'),'old');
 Object.defineProperty(d,'hidden',{configurable:true,value:false});
 d.querySelector('#view-dialogs').classList.add('active');
 const setSource=(name)=>{const node=d.querySelector('[data-source-filter="'+name+'"]');node.checked=true;node.dispatchEvent(new w.Event('change',{bubbles:true}));};
 setSource('connect');await tick();await tick();
 setSource('tiktok');await tick();await tick();
 assert(!companyAge.disabled,'WhatsApp and TikTok together accept the server filter');
 assert.equal(calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.get('company_age'),'old');
 assert.deepEqual({source:tiktokMounts.at(-1).source,age:tiktokMounts.at(-1).options.companyAge},{source:'zernio-source',age:'old'});
 setSource('instagram');await tick();await tick();
 assert(!companyAge.disabled,'WhatsApp, TikTok and Instagram can be combined');
 assert.equal(calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.get('company_age'),'old');
 assert.deepEqual(instagramMounts.at(-1),{source:'instagram-source',age:'old'});
 setSource('');await tick();await tick();
 companyAge.value='new';companyAge.onchange();await tick();await tick();
 const allNew=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert(!allNew.has('sources'));assert.equal(allNew.get('company_age'),'new');
 assert.equal(tiktokMounts.at(-1).options.companyAge,'new');
 assert.equal(instagramMounts.at(-1).age,'new');
 lifecycle.value='new';lifecycle.onchange();await tick();await tick();
 const newDialogs=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert.equal(newDialogs.get('company_age'),'new');assert.equal(newDialogs.get('lifecycle'),'new');
 assert.equal(tiktokMounts.at(-1).options.queue,'new');assert.equal(instagramQueues.at(-1),'new');
 assert(calls.some(c=>c.url.pathname.endsWith('/dialogs/preferences')&&c.body?.lifecycle==='new'));
 lifecycle.value='all';lifecycle.onchange();await tick();await tick();
 companyAge.value='old';companyAge.onchange();await tick();await tick();
 setSource('operator_widget');await tick();await tick();
 assert(!companyAge.disabled,'the company age filter works for the website chat source');
 let websiteRequest=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert.equal(websiteRequest.get('sources'),'operator_widget');
 assert.equal(websiteRequest.get('company_age'),'old');
 companyAge.value='new';companyAge.onchange();await tick();await tick();
 websiteRequest=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert.equal(websiteRequest.get('company_age'),'new');
 companyAge.value='all';companyAge.onchange();await tick();await tick();
 assert(!calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.has('company_age'));
 setSource('');await tick();await tick();
 d.querySelector('#view-dialogs').classList.remove('active');
 delete d.hidden;
 delete w.tenantZernioTrial;delete w.tenantInstagramDialogs;
 companyAge.value='all';channel.value='connect:a';channel.onchange();await tick();await tick();
 d.querySelector('#operatorFiltersToggle').click();await tick();
 const mine=d.querySelector('#operatorColleague');
 assert.deepEqual([...mine.options].map(option=>option.value),['','own-work']);
 assert.equal(mine.options[1].textContent,'Administrator');
 mine.value='own-work';mine.onchange();await tick();await tick();
 const mineQuery=calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams;
 assert.equal(mineQuery.get('own_work'),'1');assert.equal(mineQuery.get('channel'),'connect:a');
 assert(!mineQuery.has('observed_operator_id'));assert(!mineQuery.has('paired_history'));
 assert.equal(d.querySelector('#operatorCompleteAll'),null);assert.equal(d.querySelector('#operatorMarkAllRead'),null);
 mine.value='';mine.onchange();await tick();await tick();
 d.querySelector('[data-open-operator]').click();await tick();await tick();
 assert(d.querySelector('#chatRows').textContent.includes('Visible to owner only'));
 assert(d.querySelector('#sendChat').disabled);
 assert.equal(d.querySelector('#operatorCompanyPanel [data-client-current-operator] span').textContent,'<Current operator>');
 assert.equal(d.querySelector('#operatorClientCard [data-client-accepted-by] span').textContent,'Original operator');
 assert(!d.querySelector('#operatorCompanyPanel [data-client-current-operator]').hidden);
 assert(!d.querySelector('[data-operator-lifecycle]')&&!d.querySelector('#operatorConversationNameInput'));
 assert.equal(acks,0);assert(!calls.some(c=>c.url.pathname.endsWith('/dialogs/read')));
 lifecycle.value='active';lifecycle.dispatchEvent(new w.Event('change'));await tick();
 assert(!d.querySelector('#chatRows'),'leaving All hides the observational chat');
 assert(!calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.has('owner_overview'));
 lifecycle.value='all';lifecycle.dispatchEvent(new w.Event('change'));await tick();
 w.tenantI18n.setLanguage('ru');
 observer.lifecycle.can_takeover=true;
 await w.tenantOperator.openDialog(observer);
 const take=d.querySelector('[data-operator-lifecycle=takeover]');
 assert.equal(take?.textContent,'Забрать себе');
 let resumeTakeoverHistory;
 takeoverHistoryPause=new Promise(resolve=>{resumeTakeoverHistory=resolve;});
 take.click();await tick();await tick();
 assert.equal(takeoverRequest.expected_revision,1);
 const renderedTakeover=()=>d.querySelectorAll('#chatRows [data-operator-timeline-event="takeover-event"]');
 assert.equal(renderedTakeover().length,1,'the receipt renders the takeover before history returns');
 assert.equal(renderedTakeover()[0].firstElementChild.textContent,'Алина · Диалог взят в работу');
 assert(d.querySelector('#sendChat').disabled,'the overview stays read-only until fresh access is loaded');
 takeoverHistoryPause=null;resumeTakeoverHistory();await tick();await tick();
 assert.equal(renderedTakeover().length,1,'history reconciles the same takeover audit event');
 assert(!d.querySelector('[data-operator-lifecycle=takeover]'));
 assert.equal(d.querySelector('#operatorCompanyPanel [data-client-current-operator] span').textContent,'New operator');
 assert(!d.querySelector('#sendChat').disabled);
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:{...profile,member:{...profile.member,role:'operator'}}}));
 await tick();
 assert.equal(d.querySelectorAll('#operatorAdvanced select').length,5);
 assert.equal(d.querySelector('#operatorChannel').closest('#operatorAdvanced'),d.querySelector('#operatorAdvanced'),'operator keeps access to the channel filter');
 assert(!calls.filter(c=>c.url.pathname.endsWith('/dialogs')).at(-1).url.searchParams.has('owner_overview'));
 dom.window.close();
}

async function verifyImmediateListState(grouped){
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://example.test/app?view=dialogs',runScripts:'outside-only'}),w=dom.window,d=w.document;
 const profile={member:{tenant_id:'tenant',telegram_id:33,role:'owner',active:true},capabilities:{modules:{dialogs:true}}};
 const base={provider:'connect',lead_id:41,channel_id:'a',channel_name:'A',conversation_id:'client',customer_kind:grouped?'group':'contact',customer_name:'Synthetic',can_send:false,lifecycle_enabled:true};
 let state={state:'waiting',revision:1,can_accept:true,last_inbound_id:'in-1'},listState={...state},historyReads=0,fail=false;
 const sibling={...base,channel_id:'b',channel_name:'B',lead_id:42,lifecycle:{state:'closed',revision:8}};
 w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});w.alert=()=>{};
 w.fetch=async(url,opt={})=>{url=String(url);let result;
  if(url.endsWith('dialogs_lifecycle')){if(fail)throw Error('Synthetic failure');const action=JSON.parse(opt.body).action;state=action==='accept'?{state:'accepted',revision:2,operator_id:33,can_close:true}:{state:'closed',revision:3,operator_id:33};result={lifecycle:state};}
  else if(url.includes('/dialogs/history')){historyReads++;result={dialog:{...base,lifecycle:{...state}},messages:[],next_before:null};}
  else if(url.includes('/dialogs?'))result={dialogs:[{...base,lifecycle:{...listState},unread_count:7,...(grouped?{group_sources:[{...base,lifecycle:{...listState}},sibling]}:{})}],channels:[],agents:[],total_count:1};
  else if(url.includes('/api/platform/me'))return{ok:true,json:async()=>profile};
  else if(url.includes('/dialogs/read'))result={updated:true};else throw Error(url);
  return{ok:true,status:200,json:async()=>({success:true,result})};
 };
 w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-operator-dialogs.js'));
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));await w.tenantOperator.refresh();await w.tenantOperator.openDialog({...base,lifecycle:state});
 const badge=()=>d.querySelector('.operator-row-indicators [data-lifecycle-state]');
 assert.equal(badge().dataset.lifecycleState,'waiting');fail=true;d.querySelector('[data-operator-lifecycle=accept]').click();await tick();await tick();assert.equal(badge().dataset.lifecycleState,'waiting','failed action must not show accepted');
 fail=false;const priorReads=historyReads;d.querySelector('[data-operator-lifecycle=accept]').click();await tick();await tick();assert.equal(badge().dataset.lifecycleState,'accepted','receipt updates badge before history or list refresh');assert.equal(d.querySelector('.operator-unread-count').textContent,'7');
 assert.equal(historyReads,priorReads,'accept does not reload history');await w.tenantOperator.refresh();assert.equal(badge().dataset.lifecycleState,'accepted','older list snapshot cannot restore New');
 if(!grouped){
 const filter=d.querySelector('#operatorLifecycle');
 listState={...state};filter.value='active';filter.dispatchEvent(new w.Event('change'));await w.tenantOperator.refresh();
 assert.equal(badge(),null,'In work does not repeat the Accepted badge');
 assert.equal(d.querySelector('.operator-unread-count').textContent,'7');
 assert.equal(w.getComputedStyle(d.querySelector('.operator-unread-count')).backgroundColor,'rgb(185, 28, 28)','unread counter stays red in the active list');
 filter.value='all';filter.dispatchEvent(new w.Event('change'));await w.tenantOperator.refresh();
 assert.equal(badge().dataset.lifecycleState,'accepted','All retains the Accepted badge');
 assert.equal(w.getComputedStyle(d.querySelector('.operator-unread-count')).backgroundColor,'rgb(185, 28, 28)','unread counter stays red in All');
 }
 d.querySelector('[data-operator-lifecycle=close]').click();await tick();await tick();assert.equal(badge().dataset.lifecycleState,'closed');assert.equal(d.querySelector('.operator-unread-count').textContent,'7');
 state={state:'waiting',revision:4,can_accept:true,last_inbound_id:'in-2'};listState={...state};await w.tenantOperator.refresh();assert.equal(badge().dataset.lifecycleState,'waiting','new inbound after completion restores New');assert.equal(d.querySelector('.operator-unread-count').textContent,'7');if(grouped){sibling.lifecycle={state:'waiting',revision:9};state={state:'accepted',revision:5};listState={...state};await w.tenantOperator.refresh();assert.equal(badge().dataset.lifecycleState,'waiting','accepting one source never accepts another waiting source');}dom.window.close();
}


async function verifyCompanyCompletion(){
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://example.test/app?view=dialogs',runScripts:'outside-only'}),w=dom.window,d=w.document;
 d.getElementById('view-dialogs').classList.add('active');
 const profile={member:{tenant_id:'tenant',telegram_id:33,role:'operator',active:true},capabilities:{modules:{dialogs:true}}};
 let route={provider:'connect',lead_id:41,channel_id:'a',conversation_id:'client',customer_kind:'contact',customer_name:'Synthetic client',can_send:true,lifecycle_enabled:true,
  lifecycle:{id:'episode',state:'accepted',operator_id:33,revision:1,can_close:true,company_completion:{status:'missing',can_choose:true}}};
 const waiting={...route,lead_id:42,conversation_id:'waiting',lifecycle:{state:'waiting',revision:1,can_dismiss:false,has_inbound:true,last_inbound_id:'other-inbound',bulk_company_gate:'no_reply_separate'}};
 const calls=[];let allowClose=false,prelinked=false,failClose=null;
 w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});w.alert=()=>{};
 w.confirm=()=>{throw Error('company and waiting exclusions must not reach bulk confirmation');};
 w.fetch=async(url,opt={})=>{
   url=String(url);const body=opt.body?JSON.parse(opt.body):null;calls.push({url,body});
   if(url.includes('/api/platform/me'))return{ok:true,json:async()=>profile};
   let result;
   if(url.includes('/dialogs/history'))result={dialog:route,messages:[{id:'m',body:'Synthetic history',direction:'incoming'}],next_before:null};
   else if(url.includes('/dialogs?'))result={dialogs:[{...route,lifecycle:{...route.lifecycle,bulk_company_gate:prelinked?'prelinked_unverified':'choose'}},waiting],channels:[],agents:[],next_offset:null,completion_preview:true};
   else if(url.endsWith('/dialogs_lifecycle')){
     if(prelinked&&body.action==='close'&&!body.company_id)return {ok:false,status:422,json:async()=>({success:false,error:'Unverified identity'})};
     if(!allowClose||body.action!=='close')throw Error('unexpected mutation');
     if(failClose)return {ok:false,status:422,json:async()=>({success:false,error:failClose})};
     route={...route,can_send:false,lifecycle:{id:'episode',state:'closed',operator_id:33,revision:2,can_close:false}};
     result={lifecycle:route.lifecycle};
   }else if(url.includes('/dialogs/read'))result={updated:true};else throw Error('Unexpected '+url);
   return{ok:true,status:200,json:async()=>({success:true,result})};
 };
 w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-operator-dialogs.js'));w.tenantI18n.setLanguage('en');
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));
 await w.tenantOperator.refresh();await w.tenantOperator.openDialog(route);await tick();
 assert.equal(d.querySelector('#sendChat').disabled,false,'unlinked active conversation can still reply');
 d.querySelector('#operatorCompleteAll').click();await tick();await tick();
 assert.match(d.querySelector('#operatorBulkCompletionStatus').textContent,/Left open for company verification: 1/);
 assert.match(d.querySelector('#operatorBulkCompletionStatus').textContent,/Not yet accepted: 1/);
 assert(!calls.some(c=>c.body?.action),'bulk does not mutate either excluded route');
 prelinked=true;
 w.confirm=prompt=>{assert.match(prompt,/up to 1 accepted dialogues/);assert.match(prompt,/verify each link and dialogue address/);return true;};
 d.querySelector('#operatorCompleteAll').click();await tick();await tick();
 assert.deepEqual(calls.filter(c=>c.body?.action).map(c=>c.body.action),['close']);
 assert.match(d.querySelector('#operatorBulkCompletionStatus').textContent,/Left open for company verification: 1/);
 assert.match(d.querySelector('#chatRows').textContent,/Synthetic history/);
 prelinked=false;calls.length=0;
 const historyCount=()=>calls.filter(c=>c.url.includes('/dialogs/history')).length;
 const closeButton=()=>d.querySelector('[data-operator-lifecycle=close]');
 const initialReads=historyCount();
 allowClose=true;failClose='Synthetic server rejection';
 closeButton().click();closeButton().click();await tick();
 assert.equal(calls.filter(c=>c.body?.action==='close').length,1);
 assert.equal(historyCount(),initialReads);
 assert.equal(d.querySelector('#operatorChatError').textContent,failClose);
 assert.equal(d.querySelector('#sendChat').disabled,false,'failed close keeps the chat active');
 failClose=null;closeButton().click();await tick();
 const [first,retry]=calls.filter(c=>c.body?.action==='close').map(c=>c.body);
 assert.deepEqual(first,retry,'close reuses the same receipt after an error');
 assert.equal(retry.company_choice,'unchanged');
 assert.equal(retry.expected_revision,1);assert.equal(retry.channel_id,'a');
 assert(!('company_id' in retry));
 assert.equal(historyCount(),initialReads);
 assert.equal(d.querySelector('#sendChat').disabled,true);
 assert(!closeButton());assert(!d.querySelector('#operatorLifecycleModal'));
 assert.match(d.querySelector('#chatRows').textContent,/Synthetic history/);
 assert(!calls.some(c=>c.url.includes('/send')||c.url.includes('/crm/native/companies')));
 dom.window.close();
}


async function verifySidebarTransfer(role='operator'){
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://example.test/app?view=dialogs',runScripts:'outside-only'}),w=dom.window,d=w.document;
 const profile={member:{tenant_id:'tenant',telegram_id:33,role,active:true},capabilities:{modules:{dialogs:true}}};
 const own={provider:'connect',lead_id:41,channel_id:'exact-source',conversation_id:'client',can_send:true,lifecycle_enabled:true,
  lifecycle:{state:'accepted',operator_id:33,revision:3,can_transfer:true}};
 const passive={...own,channel_id:'passive',lead_id:42,archive_read_only:true};
 const privileged=role==='admin'||role==='owner';
 const recipientName=privileged?'Away employee':'Online operator';
 let mode='empty',failed=false,release,candidateReads=0;const requests=[];
 w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:true,addListener(){},removeListener(){}});w.alert=()=>{};
 w.confirm=()=>{throw Error('transfer must not ask for a second confirmation');};
 w.fetch=async(url,opt={})=>{
   const path=new URL(url,w.location.origin),body=opt.body?JSON.parse(opt.body):null;
   const ok=result=>({ok:true,status:200,json:async()=>({success:true,result})});
   if(path.pathname.endsWith('/dialogs/history')){
     assert.equal(opt.headers['X-Dialog-Defer-Transfer-Targets'],'1');
     return ok({dialog:path.searchParams.get('channel_id')==='passive'?passive:own,
       messages:[{id:'handoff-private-message',direction:'incoming',body:'Private conversation'}]});
   }
   if(path.pathname.endsWith('/dialogs/transfer-candidates')){
     candidateReads++;
     assert.equal(path.searchParams.get('channel_id'),'exact-source');assert.equal(path.searchParams.get('expected_revision'),'3');
     assert.equal(path.searchParams.get('expected_user_id'),'33');
     if(mode==='delay')await new Promise(r=>release=r);
     return ok({allow_offline:privileged,targets:mode==='empty'?[]:[{employee_id:33,name:'Self'},{employee_id:44,name:recipientName}]});
   }
   if(path.pathname.endsWith('/dialogs_lifecycle')){
     requests.push(body);
     if(failed)return{ok:false,status:403,json:async()=>({success:false})};
     return ok({lifecycle:{...own.lifecycle,revision:4,operator_id:44},
       operator_event:{id:'confirmed-transfer',kind:'transfer',at:'2026-01-02T12:00:00Z',employee_name:recipientName}});
   }
   if(path.pathname.endsWith('/dialogs/company-panel/preferences'))return ok({open:body?.open||false});
   if(path.pathname.endsWith('/dialogs'))return ok({dialogs:[],channels:[],agents:[]});
   return ok({});
 };
 w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-operator-dialogs.js'));
 w.tenantI18n.setLanguage('en');
 d.querySelector('#view-dialogs').classList.add('active');
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));await w.tenantOperator.refresh();
 await w.tenantOperator.openDialog(own);
 d.querySelector('#operatorCompanyPanelOpen').click();
 assert(d.querySelector('#operatorCompanyPanel').open);
 const mobilePanel=d.querySelector('#operatorCompanyPanel'),workspace=d.querySelector('#operatorWorkspace');
 assert.equal(mobilePanel.parentElement.id,'operatorDialogs','sheet is not clipped by the animated chat');
 assert(!mobilePanel.inert&&workspace.inert,'the panel stays interactive while the workspace is inert');
 assert.equal(d.activeElement.id,'operatorCompanyPanelClose','mobile close receives focus when opened');
 d.querySelector('#operatorCompanyPanelClose').click();
 assert(!mobilePanel.open&&!workspace.inert,'closing the sheet re-enables the conversation');
 assert.equal(d.activeElement.id,'operatorCompanyPanelOpen','focus returns to the original trigger');
 d.querySelector('#operatorCompanyPanelOpen').click();
 assert.equal(candidateReads,0,'opening the dialog or side panel never fetches transfer candidates');
 const menu=d.querySelector('#operatorSidebarTransfer details');menu.open=true;
 await tick();await tick();
 assert.equal(candidateReads,1);
 assert.match(menu.textContent,privileged?/No employees have access to this source/:/No eligible employees online/);
 const refresh=()=>{menu.open=false;return tick().then(()=>{menu.open=true;return tick();}).then(tick);};
 mode='online';await refresh();
 assert.deepEqual([...menu.querySelectorAll('[data-transfer-targets] button')].map(b=>b.textContent),[recipientName]);
 assert(!d.querySelector('#operatorLifecycleModal'));
 failed=true;menu.querySelector('[data-transfer-targets] button').click();await tick();
 assert.match(menu.querySelector('[role=status]').textContent,/status changed/);
 assert(!menu.querySelector('[data-transfer-retry]').hidden);
 assert(d.querySelector('#chatRows'),'rejected recipient does not close sender’s chat');
 mode='delay';menu.querySelector('[data-transfer-retry]').click();await tick();
 await w.tenantOperator.openDialog(passive);
 mode='online';release();await tick();
 assert(!d.querySelector('#operatorSidebarTransfer'),'archive route cannot use a late candidate response');
 await w.tenantOperator.openDialog(own);await tick();await tick();
 assert(!d.querySelector('#operatorCompanyPanel').open,'mobile still opens with the sidebar closed on another chat');
 d.querySelector('#operatorCompanyPanelOpen').click();
 const next=d.querySelector('#operatorSidebarTransfer details');next.open=true;await tick();await tick();
 failed=false;const target=next.querySelector('[data-transfer-targets] button');target.click();target.click();await tick();await tick();
 assert.equal(requests.length,2,'one POST per confirmed choice, even with rapid repeated click');
 assert.equal(requests[1].online_only,privileged?undefined:true);
 assert.equal(requests[1].allow_offline,privileged?true:undefined);
 assert.equal(requests[1].target_employee_id,44);assert.equal(requests[1].expected_revision,3);
 assert.equal(requests[1].channel_id,'exact-source');assert(!d.querySelector('#operatorLifecycleModal'));
 const confirmation=d.querySelector('#chatRows [data-operator-timeline-event="confirmed-transfer"]');
 assert.equal(confirmation?.firstElementChild.textContent,recipientName+' · Dialog transferred');
 assert(!d.querySelector('#chatRows [data-message-id]'),'the outgoing history is no longer visible');
 assert(!d.querySelector('#sendChat'),'the transferred chat no longer has a composer');
 d.querySelector('#operatorConversationHeader [data-operator-back]').click();
 assert(!d.querySelector('#operatorTransferConfirmation'));
 assert.equal(d.querySelector('#operatorDialogs').dataset.conversationOpen,'false');
 dom.window.close();
}

async function verifyInternalComment(widgetAccess=true){
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://example.test/app?view=dialogs',runScripts:'outside-only'}),w=dom.window,d=w.document;
 const profile={member:{tenant_id:'tenant',telegram_id:33,role:widgetAccess?'owner':'operator',active:true},capabilities:{modules:{dialogs:true},operator_widget:widgetAccess}};
 let route={provider:'connect',lead_id:41,channel_id:'a',conversation_id:'994500000000@s.whatsapp.net',can_send:true,lifecycle_enabled:true,
  can_add_internal_comment:true,lifecycle:{id:'episode',state:'accepted',operator_id:33,revision:1,can_close:true}};
 const receipts=[],posts=[];let fail=true;
 w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});
 w.fetch=async(value,opt={})=>{
  const url=new URL(String(value),w.location.origin);
  const ok=result=>({ok:true,status:200,json:async()=>({success:true,result})});
  if(url.pathname.endsWith('/me'))return{ok:true,json:async()=>profile};
  if(url.pathname.endsWith('/dialogs'))return ok({dialogs:[],channels:[],agents:[]});
  if(url.pathname.endsWith('/dialogs/history')){
   assert.equal(url.searchParams.get('internal_comments'),'1');
   return ok({dialog:route,messages:[],internal_comments:receipts,next_before:null});
  }
  if(opt.method==='POST')posts.push({path:url.pathname,...JSON.parse(opt.body)});
  if(url.pathname.endsWith('/dialogs/internal-comments')){
   const request=posts.at(-1);
   if(!receipts.length)receipts.push({id:request.request_id,employee_name:'Alina',at:'2026-01-01T12:00:00Z',note:request.note});
   if(fail)throw Error('Synthetic connection interrupted after commit');
   return ok({comment:receipts[0]});
  }
  return ok({});
 };
 w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-dialog-source-tabs.js'));w.eval(read('docs/tenant-operator-dialogs.js'));
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));await tick();
 await w.tenantOperator.openDialog(route);
 assert.equal(d.querySelector('#operatorMenuExtra [data-operator-internal-comment]'),null);
 assert.equal(d.querySelectorAll('.dialog-source-tabs button').length,3,'WhatsApp tabs must not require website widget permission');
 const commentTab=d.querySelector('.dialog-source-tabs button:last-child');
 assert(!commentTab.disabled);commentTab.click();
 const modal=d.querySelector('.dialog-note-form');
 const note='<script>staff only</script>';
 const field=modal.querySelector('textarea');field.value=note;field.dispatchEvent(new w.Event('input'));
 const submit=()=>modal.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
 submit();await tick();assert.match(modal.querySelector('[role=status]').textContent,/interrupted/);
 fail=false;submit();await tick();await tick();
 const events=()=>d.querySelectorAll('#chatRows .operator-internal-comment');
 assert.equal(events().length,1);
 const row=events()[0],body=row.querySelector('[data-internal-comment-body]');
 assert.equal(body.textContent,note);
 assert(row.classList.contains('operator-timeline-event'));
 assert.equal(row.firstElementChild.tagName,'SPAN','the author remains a normal timeline label');
 assert.equal(row.lastElementChild.tagName,'TIME');
 assert.equal(w.getComputedStyle(row).borderInlineStartWidth,'');
 assert.equal(w.getComputedStyle(body).whiteSpace,'pre-wrap');
 assert.equal(w.getComputedStyle(body).fontSize,'13px');
 assert.equal(events()[0].querySelector('script'),null);
 assert.match(events()[0].firstElementChild.textContent,/Alina/);
 assert.equal(events()[0].querySelector('time').dateTime,receipts[0].at);
 assert.equal(posts[0].request_id,posts[1].request_id);
 assert(posts.every(post=>post.path.endsWith('/dialogs/internal-comments')));
 assert.equal(d.querySelector('#chatRows [data-message-id]'),null);
 await w.tenantOperator.openDialog(route);assert.equal(events().length,1);
 route={...route,archive_read_only:true,can_add_internal_comment:false};
 await w.tenantOperator.openDialog(route);assert(!d.querySelector('[data-operator-internal-comment]'));assert.equal(events().length,1);
 assert.notEqual(d.querySelector('.dialog-source-tabs button:last-child')?.disabled,false,'archived history cannot add notes');
 w.close();
}
