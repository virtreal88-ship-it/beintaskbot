const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const source=fs.readFileSync(path.join(__dirname,'../docs/tenant-support-inbox.js'),'utf8');
const ticket={id:'ticket-1',assigned_developer_channel_id:'old-channel',assigned_developer_conversation_id:'old-developer',assigned_developer_name:'Historical developer <img src=x>',contact_name:'<img src=x onerror=alert(1)>',channel_name:'Night WhatsApp',channel_id:'client-channel',conversation_id:'client',lead_id:41,description:'Нет связи',summary:'Проверить линию',summary_state:'completed',status:'waiting',source:'ai_handoff',reason:'Не помогла перезагрузка',created_at:'2026-10-16T00:00:00Z',last_message_at:'2026-10-16T01:00:00Z'};
const profile={tenant_id:'company-a',telegram_id:11,role:'owner'};
const cardQuery='?expected_tenant_id=company-a&expected_user_id=11&case_activity=1';
const members=[{telegram_id:11,display_name:'Support'}];
const response=value=>({ok:true,json:async()=>({success:true,result:value})});
const settle=async()=>{for(let i=0;i<8;i++)await new Promise(resolve=>setImmediate(resolve));};
function openDealRoute(dom){
 const d=dom.window.document,host=d.createElement('section');
 host.innerHTML='<div data-deal-tab-actions></div>';d.body.append(host);
 d.dispatchEvent(new dom.window.CustomEvent('tenant-deal-support-route',{detail:{
  host,current:()=>host.isConnected,source:{provider:'connect',lead_id:41}
 }}));
}
function setup(fetch,url='https://crm.test/app',rights=true,realOperator=false){
 const markup=realOperator?fs.readFileSync(path.join(__dirname,'../docs/tenant-app.html'),'utf8'):'<section id="view-support"><div id="operatorSupport"></div></section><div id="modalContent"></div>';
 const dom=new JSDOM(markup,{url,runScripts:'outside-only'});
 dom.window.HTMLElement.prototype.scrollIntoView=function(){};
 dom.window.fetch=fetch;dom.window.tenantOperator={hasRight:typeof rights==='function'?rights:()=>rights};dom.window.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-operator-i18n.js'),'utf8'));if(realOperator){dom.window.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});dom.window.tenantProfileSnapshot={member:profile,capabilities:{modules:{support:realOperator!=='lazy-denied',dialogs:true}}};if(realOperator==='lazy'||realOperator==='lazy-denied'){delete dom.window.tenantOperator;const append=dom.window.document.head.appendChild.bind(dom.window.document.head);dom.window.document.head.appendChild=node=>{append(node);if(node.tagName==='SCRIPT'&&node.getAttribute('src')==='/assets/tenant-operator-dialogs.js'){dom.window.__operatorAssetLoads=(dom.window.__operatorAssetLoads||0)+1;dom.window.__resolveOperatorAsset=()=>{dom.window.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-operator-dialogs.js'),'utf8'));node.dispatchEvent(new dom.window.Event('load'));};}return node;};}else dom.window.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-operator-dialogs.js'),'utf8'));}dom.window.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-support-consultations.js'),'utf8'));dom.window.eval(source);return dom;
}
(async()=>{
 const calls=[];
 const dom=setup(async(url,init={})=>{
   calls.push({url,init});
   if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};
   if(url==='/api/platform/ai/dialog-consultations/destinations')return response({destinations:[{channel_id:'developer-channel',conversation_id:'synthetic-dev@g.us',customer_name:'Synthetic Developer'}]});
   if(url.startsWith('/api/platform/ai/dialogs/history?'))return response({dialog:{provider:'connect',lead_id:41,channel_id:'client-channel',conversation_id:'client'},messages:[],next_before:null});
   if(url.startsWith('/api/platform/ai/dialogs?'))return response({dialogs:[],channels:[],agents:[],next_offset:null});
   if(url.startsWith('/api/platform/ai/support-tickets?'))return response({tickets:[ticket],members,attention_count:2,sla_policy:{urgent:1,high:4,normal:24,low:72},next_offset:null});
   if(url.endsWith('/recommendations'))return response({read_only:true,knowledge:[{title:'Network support <img src=x>',excerpt:'<script>alert(1)</script>',source_ref:{chunk_no:3}}],similar_cases:[],evidence_coverage:{complete:1,partial:0,unavailable:0,unprocessed:0}});
   if(url.startsWith('/api/platform/ai/support-tickets/')&&url.includes('case_activity=1')){
     const focused=url.includes('&message_id=');
     return response({ticket,activity:{available:true,events:[{id:'synthetic-take',kind:'taken',at:'2026-10-16T01:00:00Z',actor_name:'Support'}],omitted:false},messages:[],next_before:null,
       ...(focused?{focus_message:{id:'93f466f9-767b-4f02-8005-1842cbdbef27',external_id:'connect:synthetic',message_type:'image',media_evidence_context:'<img src=x onerror=alert(1)>'}}:{})});
   }
   const body=init.body?JSON.parse(init.body):{};
   if(url==='/api/platform/ai/support-tickets/description')return response({description:body.description,next_steps:'Check'});if(url==='/api/platform/ai/support-tickets'&&init.method==='POST')return response({ticket:{id:body.request_id,tenant_id:body.expected_tenant_id,create_request_id:body.request_id,lead_id:body.lead_id,channel_id:body.channel_id,conversation_id:body.conversation_id,assigned_developer_channel_id:body.assigned_developer_channel_id,assigned_developer_conversation_id:body.assigned_developer_conversation_id}});
   if(init.method==='PATCH'){
     if(body.action==='take')Object.assign(ticket,{assigned_to:profile.telegram_id,status:'in_progress'});
     else Object.assign(ticket,body);
   }
   return response({ticket,expert_results:[{id:'internal-expert',expert_name:'Expert <img src=x>',model:'approved',status:'completed',result:{cause:'Требуется проверка линии',evidence:['API не подключён'],confidence:'low',safe_actions:['Уточнить код ошибки'],additional_information:'Версия приложения',requires_human:true,ticket_summary:'Проблема не подтверждена'}}],messages:[{id:'message-1',direction:'incoming',body:'Не работает интернет',message_type:'text'}],next_before:null});
 },'https://crm.test/app',true,true);
 await settle();const doc=dom.window.document;
 assert.match(doc.querySelector('#supportRows').textContent,/Нет связи/);
 assert.equal(doc.querySelector('#supportRows img'),null,'client names must be escaped');
 assert.match(doc.querySelector('#supportAttention').textContent,/2/);assert.equal(doc.querySelector('#supportSlaSettings').hidden,false);
 doc.querySelector('#supportAttention').click();await settle();assert.ok(calls.some(x=>x.url.includes('status=attention')),'owner attention filter uses the server queue');assert.equal(doc.querySelector('#supportAttention').getAttribute('aria-pressed'),'true');
 const slaForm=doc.querySelector('#supportSlaSettings form');for(const [level,value] of Object.entries({urgent:1,high:4,normal:24,low:72}))slaForm.querySelector(`[data-sla-hours="${level}"]`).value=String(value);slaForm.dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await settle();assert.ok(calls.some(x=>x.url==='/api/platform/ai/support-sla-policy'&&x.init.method==='PUT'),'owner can set response targets explicitly');
 doc.querySelector('[data-support-id]').click();await settle();
 assert.equal(doc.querySelector('#supportHistory'),null,'the case overview no longer contains the acceptance-to-case dialogue');
 assert.match(doc.querySelector('#supportPanel-overview').textContent,/Нет связи/);
 assert.match(doc.querySelector('#supportPanel-overview').textContent,/Fəaliyyət tarixçəsi/);
 assert.equal(doc.querySelector('#supportPanel-overview').textContent.includes('Не работает интернет'),false,'messages stay in the linked conversation only');
 assert.equal(doc.querySelector('#supportDeveloperAssignee'),null);assert.equal(doc.querySelector('[data-legacy-developer]'),null);assert(doc.querySelector('#supportEditAssignee'));delete ticket.assigned_developer_channel_id;delete ticket.assigned_developer_conversation_id;delete ticket.assigned_developer_name;
 const writes=calls.filter(x=>x.init.method&&x.init.method!=='GET');assert.equal(writes.length,1,'only the explicit SLA settings submission writes');assert.equal(writes[0].url,'/api/platform/ai/support-sla-policy');
 assert.equal(doc.querySelectorAll('#supportTab-developer').length,0,'the developer tab is removed');
 assert.equal(doc.querySelector('#consultRecipient'),null,'recipient selection opens only when requested');
 assert.equal(doc.querySelector('#publicCaseShare'),null,'no duplicate primary public-link form');
 assert.equal(doc.querySelector('[data-consult-answer]'),null,'manual developer answer is not an unexplained initial field');
 assert.equal(doc.querySelector('#supportRecommendations'),null);assert.equal(doc.querySelector('#supportCaseContext'),null);assert.equal(doc.querySelector('#supportCaseMaterials'),null);assert.equal(doc.querySelector('#supportSummary'),null);assert.equal(calls.some(call=>call.url.startsWith('/api/platform/ai/dialogs/history')),false,'case history never loads unrestricted dialogue history');
 assert.equal(doc.querySelector('#supportOpenChat'),null);
 const status=doc.querySelector('#supportCaseData #supportCaseStatus');
 assert.equal(status.dataset.status,'waiting');assert.equal(doc.querySelector('#supportEditStatus'),null);
 doc.querySelector('#supportEditAssignee').value='11';doc.querySelector('#supportSave').click();await settle();
 const assignedCall=calls.filter(x=>x.init.method==='PATCH').at(-1);
 assert.equal(JSON.parse(assignedCall.init.body).assigned_to,'11');
 assert.equal('status' in JSON.parse(assignedCall.init.body),false);
 assert.equal(status.dataset.status,'waiting','assigning must not imply taking the case');
 assert.equal(doc.querySelector('#supportTake').hidden,false,'assignee can explicitly take the case');
 doc.querySelector('#supportCaseActions #supportTake').click();await settle();
 const take=calls.find(x=>x.init.method==='PATCH'&&JSON.parse(x.init.body).action==='take');const data=JSON.parse(take.init.body);
 assert.equal(data.action,'take');assert.equal(data.expected_tenant_id,'company-a');
 assert.match(doc.querySelector('#supportEmployeeRequest p').textContent,/^(Не указано|Göstərilməyib|Unspecified)$/);
 assert.equal(status.dataset.status,'in_progress');assert.equal(doc.querySelector('#supportTake').hidden,true);
 assert.equal(doc.querySelector('#supportEditAssignee').value,'11');
 doc.querySelector('#supportDescription').value='Edited description';doc.querySelector('#supportSave').click();await settle();const saved=calls.filter(x=>x.init.method==='PATCH').at(-1);assert.equal(JSON.parse(saved.init.body).description,'Edited description');assert.equal('risk_assessment' in JSON.parse(saved.init.body),false,'hidden AI data is never overwritten');ticket.description='Нет связи';
 doc.querySelector('#supportStatus').value='waiting';doc.querySelector('#supportStatus').dispatchEvent(new dom.window.Event('change'));await settle();
 assert.ok(calls.some(x=>x.url.includes('status=waiting')));
 openDealRoute(dom);
 doc.querySelector('#supportCreateFromChat').click();await settle();
 assert.equal(calls.some(x=>x.url==='/api/platform/ai/support-tickets'&&x.init.method==='POST'),false,'manual create first requires a developer choice');
 const createPicker=doc.querySelector('#operatorCreateCaseModal');assert.ok(createPicker&&!createPicker.hidden);assert.equal(createPicker.querySelector('select')?.id,'operatorCreateCasePriority');assert.equal(createPicker.querySelector('[role=dialog]').getAttribute('aria-modal'),'true');
 createPicker.querySelector('[name=title]').value='Synthetic case title';createPicker.querySelector('textarea').value='Synthetic case description';createPicker.querySelector('[name=employee_request]').value='Verify the issue';createPicker.querySelector('form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}));await settle();assert.equal(doc.querySelector('#operatorCreateCaseModal'),null,'only exact confirmed case identity closes the modal');
 const creation=calls.find(x=>x.url==='/api/platform/ai/support-tickets'&&x.init.method==='POST'),created=JSON.parse(creation.init.body);assert.equal(created.lead_id,41);assert.equal(created.channel_id,'client-channel');assert.equal(created.conversation_id,'client');assert.equal(created.expected_tenant_id,'company-a');assert.equal(created.expected_user_id,11);assert.ok(created.request_id);assert.equal(created.assigned_developer_channel_id,undefined);assert.equal(created.assigned_developer_conversation_id,undefined);assert.equal(created.developer_confirmed,undefined);
 assert.ok(!calls.some(x=>/handoff|resume|pause/.test(x.url)),'queue must not change AI state');
 dom.window.close();
 // A legacy chat can demand the real shared asset when no operator module exists yet.
 const lazyCalls=[];
 const lazy=setup(async(url,init={})=>{const body=init.body?JSON.parse(init.body):{};lazyCalls.push({url,init,body});if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};if(url.startsWith('/api/platform/ai/dialogs/history?'))return response({dialog:{provider:'connect',lead_id:41,channel_id:'legacy-channel',conversation_id:'legacy-client'},messages:[],next_before:null});if(url.startsWith('/api/platform/ai/dialogs?'))return response({dialogs:[],channels:[],agents:[],next_offset:null});if(url==='/api/platform/ai/dialog-consultations/destinations')return response({destinations:[{channel_id:'developer-channel',conversation_id:'developer',customer_name:'Verified Developer'}]});if(url==='/api/platform/ai/support-tickets/description')return response({description:body.description,next_steps:'Check'});if(url==='/api/platform/ai/support-tickets'&&init.method==='POST')return response({ticket:{id:body.request_id,tenant_id:body.expected_tenant_id,create_request_id:body.request_id,lead_id:body.lead_id,channel_id:body.channel_id,conversation_id:body.conversation_id,assigned_developer_channel_id:body.assigned_developer_channel_id,assigned_developer_conversation_id:body.assigned_developer_conversation_id}});return response({tickets:[],members,next_offset:null});},'https://crm.test/app',true,'lazy');
 await settle();const lazyDoc=lazy.window.document;assert.equal(lazy.window.tenantOperator,undefined,'operator module really starts absent');openDealRoute(lazy);const lazyButton=lazyDoc.querySelector('#supportCreateFromChat');assert(lazyButton);lazyButton.click();lazyButton.click();await settle();assert.equal(lazy.window.__operatorAssetLoads,1,'asset loading is deduplicated while pending');assert.equal(lazyButton.disabled,true);assert.equal(lazyCalls.some(call=>call.init.method==='POST'),false,'loading the real module does not create or dispatch');lazy.window.__resolveOperatorAsset();await settle();assert.equal(typeof lazy.window.tenantOperator.openManualCaseCreate,'function');const lazyModal=lazyDoc.querySelector('#operatorCreateCaseModal');assert(lazyModal,'real asset loaded on demand opens the shared confirmation modal');const lazyForm=lazyModal.querySelector('form');assert.equal(lazyModal.querySelector('select')?.id,'operatorCreateCasePriority');lazyForm.elements.title.value='Synthetic case title';lazyForm.querySelector('textarea').value='Synthetic case description';lazyForm.elements.employee_request.value='Verify the issue';lazyForm.dispatchEvent(new lazy.window.Event('submit',{cancelable:true}));await settle();const lazyPosts=lazyCalls.filter(call=>call.url==='/api/platform/ai/support-tickets'&&call.init.method==='POST');assert.equal(lazyPosts.length,1);assert.equal(lazyPosts[0].body.title,'Synthetic case title');assert.equal(lazyPosts[0].body.channel_id,'legacy-channel');assert.equal(lazyPosts[0].body.conversation_id,'legacy-client');assert.equal(lazyPosts[0].body.assigned_developer_conversation_id,undefined);assert.equal(lazyPosts[0].body.developer_confirmed,undefined);assert.equal(lazyPosts[0].body.expected_tenant_id,'company-a');assert.equal(lazyPosts[0].body.expected_user_id,11);assert(lazyPosts[0].body.request_id);assert.equal(lazyDoc.querySelector('#operatorCreateCaseModal'),null,'exact identity readback completes the actual shared form');assert.equal(lazyCalls.some(call=>/chat\/send|handoff|pause|resume/.test(call.url)),false);lazy.window.close();
 const absentDeniedCalls=[];const absentDenied=setup(async(url,init={})=>{absentDeniedCalls.push({url,init});return response({tickets:[],members,next_offset:null});},'https://crm.test/app',true,'lazy-denied');await settle();assert.equal(absentDenied.window.tenantOperator,undefined);absentDenied.window.document.dispatchEvent(new absentDenied.window.CustomEvent('tenant-chat-open',{detail:{lead_id:41}}));assert.equal(absentDenied.window.document.querySelector('#supportCreateFromChat'),null,'absent operator plus denied capability never exposes Create');assert.equal(absentDenied.window.__operatorAssetLoads,undefined,'denied capability never loads operator assets');assert.equal(absentDeniedCalls.length,0,'missing or denied support authority does not probe the queue');absentDenied.window.close();
 // A delayed response for company A must never be rendered after switching to company B.
 let release;let company='a';
 const stale=setup(async(url)=>{
   if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};
   if(company==='a')return new Promise(resolve=>{release=()=>resolve(response({tickets:[ticket],members,next_offset:null}));});
   return response({tickets:[],members:[],next_offset:null});
 });
 await settle();company='b';
 stale.window.document.dispatchEvent(new stale.window.CustomEvent('tenant-profile',{detail:{member:{tenant_id:'company-b',telegram_id:22,role:'owner'}}}));await settle();
 release();await settle();assert.ok(!stale.window.document.querySelector('#supportRows').textContent.includes('Нет связи'));assert.equal(stale.window.document.querySelector('#supportDetail').hidden,true);
 stale.window.close();
 // An authenticated recipient can open one exact ticket without a shared
 // actor-specific attachment URL or a list search.
 const id='a20d59f3-821b-4fcf-a37e-528252d126b5',deepCalls=[];
 const deep=setup(async(url,init={})=>{
   deepCalls.push({url,init});
   if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};
   if(url.startsWith('/api/platform/ai/internal-consultations'))return response({consultations:[]});
   if(url==='/api/platform/ai/support-tickets/'+id+cardQuery)return response({ticket:{...ticket,id},messages:[],expert_results:[],next_before:null});
   return response({tickets:[],members,next_offset:null});
 },'https://crm.test/app?view=support&support_ticket_id='+id);
 await settle();
 assert.equal(deepCalls.filter(x=>x.url==='/api/platform/ai/support-tickets/'+id+cardQuery).length,1);
 assert.match(deep.window.document.querySelector('#supportDetail').textContent,/Нет связи/);
 assert.equal(deepCalls.filter(x=>x.init.method&&x.init.method!=='GET').length,0);
 deep.window.close();
 const messageId='93f466f9-767b-4f02-8005-1842cbdbef27',focusCalls=[];
 const focused=setup(async(url,init={})=>{
   focusCalls.push({url,init});
   if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};
   if(url.startsWith('/api/platform/ai/internal-consultations'))return response({consultations:[]});
   if(url==='/api/platform/ai/support-tickets/'+id+cardQuery+'&message_id='+messageId)
     return response({ticket:{...ticket,id,channel_id:'channel-a'},messages:[],expert_results:[],focus_message:{id:messageId,external_id:'connect:synthetic',message_type:'image',media_evidence_context:'<img src=x onerror=alert(1)>'},next_before:null});
   return response({tickets:[],members,next_offset:null});
 },'https://crm.test/app?view=support&support_ticket_id='+id+'&support_ticket_message_id='+messageId);
 let attachmentUrl='';focused.window.tenantDownloadAttachment=(_button,url)=>{attachmentUrl=url;};
 await settle();focused.window.document.querySelector('[data-focused-attachment] button').click();
 assert.equal(focused.window.document.querySelector('[data-focused-attachment] img'),null);
 assert.match(focused.window.document.querySelector('[data-focused-attachment] details').textContent,/img src/);
 assert.match(focused.window.document.querySelector('[data-focused-attachment] details').textContent,/Текущая версия файла не проверялась/);
 assert.match(attachmentUrl,/expected_user_id=11/);assert.match(attachmentUrl,/message_id=connect%3Asynthetic/);
 assert.equal(focusCalls.filter(x=>x.init.method&&x.init.method!=='GET').length,0);focused.window.close();
 const noDialogs=setup(async(url)=>{
   if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};
   if(url.startsWith('/api/platform/ai/internal-consultations'))return response({consultations:[]});
   if(url.startsWith('/api/platform/ai/support-tickets/'+id+cardQuery+'&message_id='))return response({ticket:{...ticket,id,channel_id:'channel-a'},messages:[],expert_results:[],focus_message:{id:messageId,external_id:'connect:synthetic',message_type:'image'},next_before:null});
   return response({tickets:[],members,next_offset:null});
 },'https://crm.test/app?view=support&support_ticket_id='+id+'&support_ticket_message_id='+messageId,permission=>permission==='support');
 await settle();assert.equal(noDialogs.window.document.querySelector('[data-focused-attachment] button'),null);noDialogs.window.close();
 const deniedCalls=[];
 const denied=setup(async(url)=>{deniedCalls.push(url);return {ok:true,json:async()=>({member:profile})};},'https://crm.test/app?view=support&support_ticket_id='+id,false);
 await settle();assert.ok(!deniedCalls.some(url=>url.includes('/support-tickets')));denied.window.close();
 const retiredCalls=[];
 const retired=setup(async(url,init={})=>{
   retiredCalls.push({url,init});
   if(url==='/api/platform/me')return {ok:true,json:async()=>({member:profile})};
   if(url.startsWith('/api/platform/ai/internal-consultations'))return response({consultations:[]});
   if(url.split('?')[0]==='/api/platform/ai/support-tickets/ticket-1')
     return response({ticket:{...ticket,channel_name:'TikTok',channel_id:'stale-channel',lead_id:21,
       conversation_id:'stale-thread',dialog_unavailable:true},messages:[],next_before:null,external_source:true});
   return response({tickets:[ticket],members,next_offset:null});
 },'https://crm.test/app?view=support&support_ticket_id=ticket-1');
 await settle();
 const retiredDoc=retired.window.document;
 retiredDoc.querySelector('[data-support-id]').click();await settle();
 retired.window.tenantOperator.mountConversation=()=>assert.fail('retired TikTok must not open a stale route');
 retiredDoc.querySelector('#supportTab-dialog').click();await settle();
 assert.match(retiredDoc.querySelector('#supportLinkedNotice').textContent,/Связанный диалог недоступен/);
 assert.equal(retiredDoc.querySelector('#supportCaseNewMessage'),null);
 assert.equal(retiredCalls.some(call=>call.url.includes('linked_dialogues=1')),false);
 assert.equal(retiredCalls.some(call=>call.init.method==='POST'),false);
 retiredDoc.querySelector('#supportTab-overview').click();
 assert.match(retiredDoc.querySelector('#supportDetail').textContent,/Нет связи/);
 retired.window.close();
 const oldMediaId='afdf2239-babc-44cc-a703-3d1df394e099',historyCalls=[],attachCalls=[];
 const linkedRoute={provider:'connect',lead_id:41,channel_id:'channel-a',conversation_id:'client',original:true};
 let originalRestricted=false,persistedRoute=null;
 const picker=setup(async(url,init={})=>{
   const body=init.body?JSON.parse(init.body):{};historyCalls.push({url,init,body});
   if(url==='/api/platform/me')return{ok:true,json:async()=>({member:profile})};
   if(url.startsWith('/api/platform/ai/internal-consultations'))return response({consultations:[]});
   if(url.includes('linked_dialogues=1'))return response({dialogs:originalRestricted?(persistedRoute?[persistedRoute]:[]):[linkedRoute],verified_phone:'+994500000042',case_history_only:originalRestricted});
   if(url.split('?')[0]==='/api/platform/ai/support-tickets/ticket-1')return response({ticket:{...ticket,channel_id:'channel-a'},messages:[{id:'case-text',direction:'incoming',body:'Ticket message',message_type:'text'}],attached_media:[],expert_results:[],next_before:null});
   if(url.startsWith('/api/platform/ai/support-tickets/ticket-1/messages')&&init.method!=='POST')return response(url.includes('before=')?{messages:[{id:oldMediaId,external_id:'connect:old-photo',message_type:'image',direction:'incoming',created_at:'2026-09-01T00:00:00Z'}],next_before:null}:{messages:Array.from({length:50},(_,i)=>({id:`00000000-0000-4000-8000-${String(i+1).padStart(12,'0')}`,message_type:'image',direction:'incoming'})),next_before:'history-49'});
   if(url==='/api/platform/ai/support-tickets/ticket-1/messages'&&init.method==='POST'){attachCalls.push({url,init,body});return response({ticket_id:'ticket-1',attached_message_ids:[oldMediaId],attached_count:1});}
   if(url==='/api/platform/support-cases/ticket-1/public-shares')return response([]);
   return response({tickets:[ticket],members,next_offset:null});
 },'https://crm.test/app?view=support&support_ticket_id=ticket-1');
 let downloaded='';picker.window.tenantDownloadAttachment=(_button,url)=>{downloaded=url;};await settle();const pickerDoc=picker.window.document;
 pickerDoc.querySelector('[data-support-id]').click();await settle();
 assert.equal(pickerDoc.querySelector('#supportDetail').getAttribute('role'),'dialog');assert.equal(pickerDoc.querySelector('#supportDetail').getAttribute('aria-modal'),'true');assert.equal(pickerDoc.querySelector('#supportDetail').parentElement,pickerDoc.body);assert.ok(pickerDoc.querySelector('#supportRows'),'modal retains filtered list');assert.equal(pickerDoc.querySelector('#supportExistingMedia'),null);assert.equal(pickerDoc.querySelector('#caseMediaLoad'),null);assert.equal(historyCalls.some(call=>call.url.endsWith('/messages')),false,'no removed material API is called');
 const {window:pw}=picker;let opened=null;
 Object.assign(pw.tenantOperator,{
   openManualCaseCreate(){assert.fail('the case plus must never open a case creation form');},
   mountConversation(){return {open:async()=>true,release(){}};}
 });
 pw.tenantDialogNewChat={
   sourcesForCase:async()=>[{channel_id:'personal-source'}],
   openForCase:context=>{opened=context;}
 };
 pickerDoc.querySelector('#supportTab-dialog').click();await settle();
 const plus=pickerDoc.querySelector('#supportCaseNewMessage');
 assert.ok(plus,'eligible case offers a new message');
 assert.equal(plus.textContent,'+');
 assert.equal(plus.getAttribute('aria-haspopup'),'dialog');
 assert.equal(pickerDoc.querySelector('#supportLinkedSources .support-linked-create-case'),null);
 assert.equal(opened,null);
 plus.click();
 assert.equal(opened.ticketId,'ticket-1');
 assert.equal(opened.phone,'+994500000042');
 assert.equal(opened.channelId,'personal-source');
 assert.equal(historyCalls.some(call=>call.init.method==='POST'),false,'opening never writes');
 pickerDoc.querySelector('#supportTab-overview').click();
 pw.tenantDialogNewChat.sourcesForCase=async()=>[];
 pickerDoc.querySelector('#supportTab-dialog').click();await settle();
 const disabledPlus=pickerDoc.querySelector('#supportCaseNewMessage');
 assert.ok(disabledPlus?.disabled,'no eligible source leaves the plus visible but disabled');
 assert.match(disabledPlus.title,/WhatsApp/);
 pickerDoc.querySelector('#supportTab-overview').click();
 originalRestricted=true;
 let mounted=null;
 pw.tenantOperator.mountConversation=(_host,route)=>{mounted=route;return {open:async()=>true,release(){}};};
 pw.tenantDialogNewChat.sourcesForCase=async()=>[{channel_id:'personal-source'}];
 pickerDoc.querySelector('#supportTab-dialog').click();await settle();
 assert.equal(mounted,null,'the restricted source is never opened in the live dialog');
 assert.match(pickerDoc.querySelector('.support-case-read-history').textContent,/Ticket message/);
 assert.equal(pickerDoc.querySelector('#supportLinkedDialog #chatText'),null);
 pickerDoc.querySelector('#supportCaseNewMessage').click();
 assert.equal(opened.channelId,'personal-source');
 persistedRoute={...linkedRoute,channel_id:'personal-source',lead_id:42,original:false,case_linked:true};
 await opened.onOpened(persistedRoute);
 assert.equal(mounted.channel_id,'personal-source');
 assert.equal(pickerDoc.querySelector('.support-case-read-history'),null);
 pickerDoc.querySelector('#supportTab-overview').click();
 pickerDoc.querySelector('#supportTab-dialog').click();await settle();
 const personal=persistedRoute.channel_name||'WhatsApp';
 const personalButton=Array.from(pickerDoc.querySelectorAll('.support-linked-source')).find(row=>row.getAttribute('aria-label')===personal);
 assert.ok(personalButton,'linked personal route is available again after reopening');
 personalButton.click();await settle();
 assert.equal(mounted.channel_id,'personal-source');
 picker.window.close();
 console.log('PASS: queue, identity, deep links, no duplicate composer and removed manual material picker.');
})().catch(error=>{console.error(error);process.exitCode=1;});
