const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const root=path.join(__dirname,'..'),read=file=>fs.readFileSync(path.join(root,file),'utf8');
const settle=async()=>{for(let i=0;i<20;i++)await new Promise(r=>setImmediate(r));};
const tenant='00000000-0000-0000-0000-000000000101',channel='00000000-0000-0000-0000-000000000201';
const route={provider:'connect',lead_id:41,channel_id:channel,conversation_id:'direct@s.whatsapp.net',customer_kind:'contact',customer_name:'Test customer',display_state:'human',state:'human',ai_availability:'stopped',available_actions:[],can_send:false};
const messages=[1,2,3].map(n=>({id:`message-${n}`,source:'connect',external_id:`external-${n}`,direction:n===3?'incoming':'outgoing',message_type:'text',body:`Message ${n}`,author_type:n===3?'customer':'operator',author_name:n===3?'Customer':'Operator',happened_at:`2026-10-21T10:0${n}:00Z`}));
let readThrough=new Map(),unreadValue=1,soundCalls=0;const latest=()=>({success:true,result:{unread_count:readThrough.get(route.conversation_id)===messages.at(-1).id?0:unreadValue,dialogs:[{...route,unread_count:readThrough.get(route.conversation_id)===messages.at(-1).id?0:unreadValue,last_message_id:messages.at(-1).id,last_message_direction:messages.at(-1).direction,last_message_type:'text',last_message_text:messages.at(-1).body,last_message_at:messages.at(-1).happened_at}],channels:[],agents:[],attention_count:0,next_offset:null}});
(async()=>{
 for(const config of [
  {name:'scoped read-only',pages:{dialogs:true},module:false,allowed:true},
  {name:'explicit page denial',pages:{dialogs:false},module:true,allowed:false},
  {name:'inactive member',pages:{dialogs:true},module:false,active:false,allowed:false},
  {name:'legacy allowed',module:true,allowed:true},
  {name:'legacy denied',module:false,allowed:false},
 ]){
  const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://crm.test/app/dialogs',runScripts:'outside-only'}),w=dom.window,calls=[];
  w.setTimeout=()=>1;w.clearTimeout=()=>{};
  const profile={member:{tenant_id:tenant,telegram_id:33,role:'worker',permissions:['dialogs'],active:config.active!==false},capabilities:{modules:{dialogs:config.module},...(config.pages?{pages:config.pages}:{})}};
  w.tenantProfileSnapshot=profile;
  w.fetch=async(url,options={})=>{const value=String(url);calls.push({url:value,method:options.method||'GET'});let result;
   if(value.includes('/api/platform/me'))return {ok:true,json:async()=>profile};
   if(value.includes('/dialogs/history'))result={dialog:{...route},messages:messages.map(m=>({...m})),next_before:null};
   else if(value.includes('/dialogs/read'))result={updated:true};
   else if(value.includes('/dialogs?'))result=latest().result;
   else throw Error('Unexpected request '+value);
   return {ok:true,json:async()=>({success:true,result})};
  };
  for(const file of ['docs/tenant-operator-i18n.js','docs/tenant-operator-dialogs.js'])w.eval(read(file));
  await settle();await w.tenantOperator.refresh();await settle();
  assert.equal(w.tenantOperator.hasRight('dialogs'),config.allowed,config.name);
  if(config.allowed){
   assert.equal(w.document.querySelectorAll('[data-open-operator]').length,1,config.name+' loads assigned response');
   await w.tenantOperator.openDialog(route);await settle();
   assert.match(w.document.getElementById('chatRows').textContent,/Message 1/);
   assert.equal(w.document.getElementById('sendChat').disabled,true);
   assert.equal(w.document.getElementById('chatText').disabled,true);
   const before=calls.length;w.document.getElementById('sendChat').click();await settle();assert.equal(calls.length,before,'read-only cannot send');
  }else{
   assert.equal(calls.filter(c=>c.url.includes('/dialogs?')).length,0,config.name+' never fetches list');
   assert.equal(w.document.querySelector('[data-open-operator]'),null);
  }
  w.close();
 }
 const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://crm.test/app/dialogs',runScripts:'outside-only'}),w=dom.window,calls=[],timers=new Map();let timerId=0;Object.defineProperty(w.document,'hidden',{configurable:true,value:false});
 w.setTimeout=(fn,delay=0)=>{const id=++timerId;timers.set(id,{fn,delay});return id;};w.clearTimeout=id=>timers.delete(id);
 const member={tenant_id:tenant,telegram_id:33,role:'worker',permissions:['dialogs'],active:true},profile={member,capabilities:{modules:{dialogs:true},dialog_company_binding:true}};w.tenantProfileSnapshot=profile;w.AudioContext=class{constructor(){this.state='suspended';this.currentTime=1;soundCalls++;}resume(){this.state='running';return Promise.resolve();}createOscillator(){return{type:'',frequency:{value:0},connect(){},start(){soundCalls++;},stop(){}};}createGain(){return{gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}};}};
 let historyName=route.customer_name,historyRouteOverride={},readCursorOverride,messageRevision='revision-3',companyRevision='0',companyName='Original company',holdList,historyUnavailable=false;
 w.fetch=async (url,options={})=>{
  const value=String(url);calls.push(value);
  if(value.includes('/dialogs/updates?')){
   const query=new URL(value,'https://crm.test').searchParams;
   return{ok:true,json:async()=>({success:true,result:{revision:messageRevision,company_revision:companyRevision,selected_latest:query.get('conversation_id')===route.conversation_id}})};
  }
  if(value.includes('/dialogs/read')){const body=JSON.parse(options.body||'{}');readThrough.set(body.conversation_id,body.message_id);return{ok:true,json:async()=>({success:true,result:{updated:true}})}}
  if(value.includes('/dialogs/history')){
   if(historyUnavailable)return{ok:false,status:503,json:async()=>({success:false,error:'Диалоги временно недоступны.'})};
   return{ok:true,json:async()=>({success:true,result:{dialog:{...route,...historyRouteOverride,customer_name:historyName,last_message_id:messages.at(-1).id},messages:messages.map(m=>({...m})),next_before:null,...(readCursorOverride?{read_through_message_id:readCursorOverride}:{})}})};
  }
  if(value.includes('/dialogs?')){
   const batch=latest().result;
   batch.dialogs[0].dialog_company_name=companyName;
   await holdList;
   return{ok:true,json:async()=>({success:true,result:{...batch,message_revision:messageRevision,company_revision:companyRevision}})};
  }
  if(value.includes('/api/platform/me'))return{ok:true,json:async()=>profile};
  throw Error('Unexpected request '+value);
 };
 for(const file of ['docs/tenant-operator-i18n.js','docs/tenant-operator-dialogs.js'])w.eval(read(file));
 await settle();await w.tenantOperator.refresh();await settle();
 const view=w.document.getElementById('view-dialogs');view.classList.add('active');w.document.dispatchEvent(new w.CustomEvent('tenant-view',{detail:{view:'dialogs'}}));await settle();
 const tickMessageWatch=async()=>{const entry=[...timers.entries()].find(([,timer])=>timer.fn.name==='checkMessageUpdates');assert.ok(entry,'visible dialogs have one message revision watcher');timers.delete(entry[0]);await entry[1].fn();};
 const startupListReads=calls.filter(url=>url.includes('/dialogs?')).length;
 await tickMessageWatch();
 const watchUrl=new URL(calls.find(url=>url.includes('/dialogs/updates?')),'https://crm.test');
 assert.equal(watchUrl.searchParams.get('revision'),'revision-3','the first update wait uses the list snapshot revision');
 assert.equal(watchUrl.searchParams.get('company_revision'),'0','company changes are included in the existing wait');
 assert.equal(calls.filter(url=>url.includes('/dialogs?')).length,startupListReads,'starting the watch does not reload the list');
 assert.ok([...timers.values()].some(timer=>timer.delay===30000),'visible dialogs view schedules a refresh every 30 seconds');
 const firstTimer=[...timers.entries()].find(([,timer])=>timer.delay===30000);timers.delete(firstTimer[0]);await firstTimer[1].fn();await settle();assert.ok([...timers.values()].some(timer=>timer.delay===30000),'subsequent refresh remains at 30 seconds');
 await w.tenantOperator.openDialog(route);await settle();w.dispatchEvent(new w.Event('pointerdown'));await settle();
 const chat=w.document.getElementById('chatRows'),composer=w.document.getElementById('chatText'),copilot=w.document.getElementById('operatorCopilot');
 Object.defineProperty(chat,'scrollHeight',{configurable:true,get:()=>chat.querySelectorAll('.operator-message').length*100});Object.defineProperty(chat,'clientHeight',{configurable:true,value:100});chat.scrollTop=45;
 composer.value='Draft stays';copilot.hidden=false;w.document.getElementById('operatorCopilotPrompt').value='Internal copilot prompt';
 const d=w.document,title=d.getElementById('operatorDialogTitleText'),oldAuthor=chat.querySelector('[data-message-id="message-3"] [data-direct-message-author]');
 const beforeCompany=calls.length;
 let panelRefreshed=false;
 w.tenantDialogueCompany={async refreshActiveCompany(force){panelRefreshed=force;return{route,name:companyName};}};
 companyName='Selected by a colleague';companyRevision='company-revision-1';
 const originalRow=d.querySelector('[data-open-operator]');
 let releaseCompanyList;
 holdList=new Promise(resolve=>{releaseCompanyList=resolve;});
 const companyUpdate=tickMessageWatch();
 await settle();
 assert.equal(d.querySelector('.operator-row-company').textContent,companyName,'the open row uses the panel result before the full list returns');
 assert.equal(d.querySelector('[data-open-operator]'),originalRow,'patching the label preserves the row');
 holdList=null;releaseCompanyList();
 await companyUpdate;await settle();
 assert.equal(d.querySelector('.operator-row-company').textContent,companyName);
 assert.equal(panelRefreshed,true,'the same notification refreshes the open panel');
 assert.equal(calls.slice(beforeCompany).filter(url=>url.includes('/dialogs?')).length,1);
 assert.ok(!calls.slice(beforeCompany).some(url=>url.includes('/dialogs/history')||url.includes('/dialogs/read')));
 assert.equal(composer.value,'Draft stays');
 const afterCompany=calls.length;
 await tickMessageWatch();await settle();
 assert.ok(!calls.slice(afterCompany).some(url=>url.includes('/dialogs?')),'the handled company revision does not refresh again');

 let releaseCompanyPanel;
 w.tenantDialogueCompany.refreshActiveCompany=()=>new Promise(resolve=>{releaseCompanyPanel=resolve;});
 companyName='Newer list choice';companyRevision='company-revision-2';
 const racingCompanyUpdate=tickMessageWatch();
 await settle();
 assert.equal(d.querySelector('.operator-row-company').textContent,companyName);
 releaseCompanyPanel({route,name:'Older panel choice'});
 await racingCompanyUpdate;await settle();
 assert.equal(d.querySelector('.operator-row-company').textContent,companyName,'a late panel result cannot overwrite the list response');
 delete w.tenantDialogueCompany;
 const warning=()=>d.getElementById('operatorHistoryRefreshError');
 const existingRows=[...chat.children];
 historyUnavailable=true;
 await w.tenantOperator.openDialog(route,true,'',{suppressRead:true});
 assert.equal(warning()?.textContent,'Диалоги временно недоступны.');
 assert.deepEqual([...chat.children],existingRows,'temporary failure keeps the loaded transcript');
 d.getElementById('operatorChatError').textContent='A separate action failure';
 historyUnavailable=false;
 const recoveryReads=calls.filter(url=>url.includes('/dialogs/history')).length;
 await w.tenantOperator.refresh();await settle();
 assert.equal(calls.filter(url=>url.includes('/dialogs/history')).length,recoveryReads+1,'a failed history read is retried even when the list is unchanged');
 assert.equal(warning(),null,'successful history read without new messages clears the warning');
 assert.equal(d.getElementById('operatorChatError').textContent,'A separate action failure');
 assert.deepEqual([...chat.children],existingRows);
 assert.equal(composer.value,'Draft stays');
 d.getElementById('operatorChatError').textContent='';
 assert.equal(oldAuthor.textContent,'Customer');const beforeNames=calls.length,article=oldAuthor.closest('article');
 route.customer_name='List projection hint';historyName='New <verified> customer';messages[2].author_name=historyName;
 await w.tenantOperator.refresh();await settle();
 assert.equal(d.getElementById('operatorDialogTitleText'),title,'name-only refresh does not rebuild the header');
 assert.equal(title.textContent,historyName,'history response is authoritative, not the hint');
 assert.equal(title.querySelector('verified'),null,'author and header are inserted as plain text');
 assert.equal(oldAuthor.textContent,historyName);assert.equal(oldAuthor.closest('article'),article);
 assert.equal(chat.scrollTop,45);assert.equal(composer.value,'Draft stays');assert.equal(copilot.hidden,false);
 assert.equal(w.document.getElementById('operatorCopilotPrompt').value,'Internal copilot prompt');
 assert.equal(calls.slice(beforeNames).filter(url=>url.includes('/dialogs/history')).length,1);
 assert.ok(calls.slice(beforeNames).every(url=>!url.includes('/dialogs/read')&&!url.includes('/reminders')));
 route.customer_name='Mismatch triggers only a history read';historyRouteOverride={conversation_id:'different@lid'};
 historyName='Different route name';messages[2].author_name='Unrelated author';
 await w.tenantOperator.refresh();await settle();
 assert.equal(title.textContent,'New <verified> customer');assert.equal(oldAuthor.textContent,'New <verified> customer');
 historyRouteOverride={};route.customer_name=title.textContent;
 messages[2].author_name='';historyName='12345678901@lid';
 // Model a real browser scroll event queued by patchDialogPage's viewport
 // restoration while a fresh history cursor is otherwise eligible at bottom.
 const priorReadCalls=calls.filter(url=>url.includes('/dialogs/read')).length;
 let simulatedTop=chat.scrollHeight;readCursorOverride='fresh-read-cursor';
 Object.defineProperty(chat,'scrollTop',{configurable:true,get:()=>simulatedTop,set:top=>{simulatedTop=top;w.queueMicrotask(()=>chat.dispatchEvent(new w.Event('scroll')));}});
 await w.tenantOperator.openDialog(route,true,'',{suppressRead:true});await settle();
 assert.equal(calls.filter(url=>url.includes('/dialogs/read')).length,priorReadCalls,'suppressRead fences synthetic viewport scroll during history refresh');
 delete chat.scrollTop;chat.scrollTop=45;readCursorOverride=undefined;
 assert.equal(d.getElementById('operatorDialogTitleText'),title,'same-route refresh patches the header');
 assert.equal(title.textContent,w.tenantI18n.t('whatsappContact'));
 assert.equal(oldAuthor.textContent,w.tenantI18n.t('customer'));assert.equal(oldAuthor.closest('article'),article);
 assert.equal(chat.scrollTop,45);assert.equal(composer.value,'Draft stays');
 route.customer_name=historyName;
 messages.push({id:'duplicate-delivery',external_id:'external-3',direction:'incoming',message_type:'text',body:'Message 3 duplicate webhook',author_type:'customer',author_name:'Customer',happened_at:'2026-10-21T10:03:00Z'});
 messages.push({id:'message-4',source:'connect',external_id:'external-4',direction:'incoming',message_type:'text',body:'New customer question',author_type:'customer',author_name:'Customer',happened_at:'2026-10-21T10:04:00Z'});
 historyName=route.customer_name='Current customer';messages[2].author_name=historyName;
 const beforeHistory=calls.filter(url=>url.includes('/dialogs/history')).length;
 let releaseList;
 holdList=new Promise(resolve=>{releaseList=resolve;});
 messageRevision='revision-4';const refreshInFlight=tickMessageWatch();await settle();
 assert.ok(chat.querySelector('[data-message-id="message-4"]'),'history updates while the list request is still pending');
 releaseList();holdList=undefined;await refreshInFlight;await settle();
 assert.equal(calls.filter(url=>url.includes('/dialogs/history')).length,beforeHistory+1,'a changed latest message fetches the existing history API');
 assert.equal(title.textContent,historyName);assert.equal(oldAuthor.textContent,historyName);
 assert.equal(chat.querySelectorAll('.operator-message').length,4,'new history is appended once and duplicate external deliveries are ignored');
 assert.equal(composer.value,'Draft stays');assert.equal(w.document.getElementById('operatorCopilot'),copilot);assert.equal(copilot.hidden,false);assert.equal(w.document.getElementById('operatorCopilotPrompt').value,'Internal copilot prompt');
 assert.equal(chat.scrollTop,45,'appending below the reader preserves the same viewport offset');assert.equal(w.document.getElementById('operatorNewMessages').hidden,false);
 await w.tenantOperator.refresh();await settle();assert.equal(calls.filter(url=>url.includes('/dialogs/history')).length,beforeHistory+1,'unchanged latest message does not refetch chat history');
 chat.scrollTo=({top})=>{chat.scrollTop=top;chat.dispatchEvent(new w.Event('scroll'));};w.document.getElementById('operatorNewMessages').click();await settle();assert.equal(readThrough.get(route.conversation_id),'message-4','jump to newest marks the displayed snapshot read after the scroll reaches the bottom');
 chat.scrollTop=0;messages.push({id:'message-5',external_id:'external-5',direction:'incoming',message_type:'text',body:'Later question',author_type:'customer',happened_at:'2026-10-21T10:05:00Z'});await w.tenantOperator.refresh();await settle();assert.equal(readThrough.get(route.conversation_id),'message-4','new messages arriving while scrolled away remain unread');
 const newRow={...route,conversation_id:'other@s.whatsapp.net',lead_id:42,customer_name:'Other',last_message_id:'other-1',last_message_direction:'incoming',last_message_type:'text',last_message_text:'New elsewhere',last_message_at:new Date(Date.now()+60000).toISOString()};
 w.fetch=async (url,options={})=>{const value=String(url);calls.push(value);if(value.includes('/dialogs/read')){const body=JSON.parse(options.body||'{}');readThrough.set(body.conversation_id,body.message_id);return{ok:true,json:async()=>({success:true,result:{updated:true}})}};if(value.includes('/dialogs/history')){const query=new URL(value,'https://crm.test').searchParams,isOther=query.get('conversation_id')===newRow.conversation_id;return{ok:true,json:async()=>({success:true,result:{dialog:isOther?newRow:{...route,last_message_id:messages.at(-1).id},messages:isOther?[{id:'other-1',external_id:'other-1',direction:'incoming',message_type:'text',body:'New elsewhere',author_type:'customer'}]:[...messages],next_before:null}})};}if(value.includes('/dialogs?'))return{ok:true,json:async()=>({success:true,result:{...latest().result,unread_count:(readThrough.get(route.conversation_id)===messages.at(-1).id?0:unreadValue)+(readThrough.get(newRow.conversation_id)===newRow.last_message_id?0:unreadValue),dialogs:[latest().result.dialogs[0],{...newRow,unread_count:readThrough.get(newRow.conversation_id)===newRow.last_message_id?0:unreadValue}]}})};throw Error('Unexpected request '+value);};
 await w.tenantOperator.refresh();await settle();assert.equal(w.document.querySelectorAll('.operator-new-message-indicator').length,0,'the duplicate blue dot is removed');assert.equal(w.document.querySelector('.operator-unread-count')?.textContent,'1','incoming message displays a numeric unread count');assert.ok(soundCalls>=2,'a new incoming message plays a short sound after user interaction unlocks audio');unreadValue=101;await w.tenantOperator.refresh();await settle();assert.equal(w.document.querySelector('.operator-unread-count')?.textContent,'99+','per-dialog counts cap visually at 99+');assert.equal(w.document.getElementById('dialogsAttentionCount').textContent,'99+','sidebar aggregates all unread messages and caps at 99+');unreadValue=1;
 await w.tenantOperator.openDialog(newRow);await settle();assert.equal(w.document.querySelectorAll('.operator-row[data-open-operator="1"] .operator-unread-count').length,0,'opening the visible dialogue marks its messages read on the server');assert.equal(w.document.querySelectorAll('.operator-row[data-open-operator="0"] .operator-unread-count').length,1,'another unread dialogue remains unread');
 const beforeOtherTab=calls.filter(url=>url.includes('/dialogs?')).length;
 w.dispatchEvent(new w.StorageEvent('storage',{key:'tenant.operator.read.'+tenant+':33',newValue:'changed'}));await settle();
 assert.equal(calls.filter(url=>url.includes('/dialogs?')).length,beforeOtherTab+1,'a read receipt from another tab refreshes the current tenant unread projection');
 w.dispatchEvent(new w.StorageEvent('storage',{key:'tenant.operator.read.other-tenant:33',newValue:'changed'}));await settle();
 assert.equal(calls.filter(url=>url.includes('/dialogs?')).length,beforeOtherTab+1,'a foreign tenant read receipt is ignored');
 view.classList.remove('active');w.document.dispatchEvent(new w.CustomEvent('tenant-view',{detail:{view:'home'}}));assert.ok([...timers.values()].some(timer=>timer.delay===30000),'app-level timer keeps observing incoming messages outside the dialogs view');
 assert.ok(![...timers.values()].some(timer=>timer.fn.name==='checkMessageUpdates'),'leaving Dialogs stops fast updates');
 assert.ok(calls.filter(url=>url.includes('/dialogs?')).every(url=>url.includes('search=')&&url.includes('channel=')&&url.includes('agent=')&&url.includes('state=')),'refresh reuses current filter parameters');
 assert.ok(calls.every(url=>!url.includes('/conversations/')&&!url.includes('/copilot')),'refresh issues no mutations or AI requests');
 console.log('PASS: app-level low-frequency refresh, selected-chat incremental append, numeric unread count, server read marker, scroll/draft/Copilot preservation, request deduplication, existing API only.');dom.window.close();
})().catch(error=>{console.error(error);process.exitCode=1;});
