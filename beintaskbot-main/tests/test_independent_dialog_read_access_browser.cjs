/* Real Chromium, synthetic CRM APIs, virtual browser time for deterministic delays. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs'),tenant='00000000-0000-4000-8000-000000000101';
const channel='00000000-0000-4000-8000-000000000201',scope='a'.repeat(64);
const globalWa={provider:'connect',channel_id:channel,conversation_id:'994100000778@s.whatsapp.net',lead_id:102,
  customer_name:'Synthetic WA',channel_name:'WhatsApp',customer_kind:'contact',state:'human',can_send:true,
  controls_allowed:true,lifecycle_enabled:true,lifecycle:{revision:1,state:'accepted',operator_id:33,can_close:true}};
const thread='synthetic-tiktok-thread',work={state:'accepted',operator:'33',revision:1};
const tt={thread,title:'Synthetic TikTok',can_reply:true,state:'accepted',crm_operator:'33'};
const delay=(ms)=>new Promise(resolve=>setTimeout(resolve,ms));
function hold(){let seen,release;const waiting=new Promise(resolve=>seen=resolve),held=new Promise(resolve=>release=resolve);return{waiting,release,block:async()=>{seen();await held;}};}
async function observed(promise,label){let timer;try{return await Promise.race([promise,new Promise((_,reject)=>timer=setTimeout(()=>reject(Error(label)),8000))]);}finally{clearTimeout(timer);}}
async function scenario(browser,kind,{mobileResume=false}={}){
 const ownerGroup=kind==='connect-owner-group',group=ownerGroup||kind==='connect-group',provider=group?'connect':kind;
 const wa=group?{...globalWa,conversation_id:'1234567890-123456@g.us',customer_kind:'group',customer_name:'Synthetic group'}:globalWa;
 const wa2={...wa,conversation_id:'994100000779@s.whatsapp.net',lead_id:103,customer_name:'Explicit link fixture'},secondScope='c'.repeat(64);
 const viewport={width:mobileResume?390:Number(process.env.DIALOG_TEST_WIDTH)||1280,height:780};
 const page=await browser.newPage({viewport,...(process.env.DIALOG_TEST_VIDEO?{recordVideo:{dir:process.env.DIALOG_TEST_VIDEO,size:viewport}}:{})}),tik=provider==='tiktok',ig=provider==='instagram';
 const oldTikRevision='d'.repeat(64),newTikRevision='e'.repeat(64),newTikScope='f'.repeat(64);
 const igThread='instagram-synthetic',igWork={state:'accepted',operator:'33',revision:1,source_revision:'b'.repeat(64)};
 const editor=tik?'[data-tiktok-chat] .operator-composer textarea':ig?'#operatorConversationContent .operator-composer textarea':'#chatText',log=tik?'[data-tiktok-chat] [data-message-id]':ig?'#operatorConversationContent .operator-chat-history [data-message-id]':'#chatRows [data-message-id]';
 const earlier=tik?page.getByRole('button',{name:'Загрузить раньше',exact:true}):ig?page.locator('#operatorConversationContent .operator-history-tools button').first():page.locator('#operatorEarlier');
 const row=(id)=>page.locator(log+'[data-message-id="m'+id+'"]');
 const wrongExplicitRequests=[];
 let head=50,historyGate=null,accessGate=null,denied=false,checks=0,checkFlight=0,maxFlight=0,revision=1,delivery='sent',operatorEvent=false,offlineProfile=false,changedIgRevision=false,changedTikRevision=false;
 const errors=[];page.on('pageerror',error=>errors.push(error.message));
 const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:ownerGroup?'owner':ig?'employee':'operator',active:true,permissions:['dialogs']},
   capabilities:{modules:{dialogs:true},dialog_read_access_providers:[provider],...(group?{dialog_read_access_groups:true}:{}),...(tik?{tiktok_inbox:channel}:ig?{instagram_inbox:channel}:{})}};
 // Mark the explicit-navigation document, not the whole test. The old
 // document may have a valid renewal already in flight while navigation starts.
 // Strictly require the new exact route for all requests from the new document.
 if(mobileResume&&!ig&&!tik)await page.addInitScript(previousRoute=>{
   const explicit=new URLSearchParams(location.search).get('open_dialog')==='1';
   if(!explicit)return;
   // Reproduce saved work arriving after profile handlers, before the explicit
   // route's scheduled opener. Old-work restoration must never win this race.
   document.addEventListener('tenant-profile',()=>queueMicrotask(()=>{
     document.dispatchEvent(new CustomEvent('tenant-app-first-view',{detail:{
       mobileWork:{view:'dialogs',dialog:{route:previousRoute}}
     }}));
   }),{once:true});
   const original=window.fetch;
   window.fetch=function(input,init){
     const href=typeof input==='string'?input:input?.url;
     if(!href?.includes('/dialogs/read-access')&&!href?.includes('/dialogs/history'))return original.call(this,input,init);
     const headers=new Headers(init?.headers||input?.headers);
     headers.set('X-Synthetic-Explicit-Navigation','1');
     return original.call(this,input,{...init,headers});
   };
 },wa);
 await page.clock.install();
 await page.route('**/*',async route=>{
   const job=route.request(),{pathname:name,searchParams:q}=new URL(job.url());
   const reply=(json,status=200)=>route.fulfill({json,status}).catch(()=>{});
   if(name==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
   if(name.startsWith('/assets/')){const file=path.join(docs,path.basename(name));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
   if(name==='/api/platform/me')return offlineProfile?reply({error:'temporary'},503):reply(profile);
   if(name.endsWith('/dialogs/read-access')){
     const data=job.postDataJSON(),target=data.route.lead_id===wa2.lead_id?wa2:wa;assert.deepEqual(data.route,tik?{provider,channel_id:channel,conversation_id:thread,lead_id:0}:ig?{provider,channel_id:channel,conversation_id:igThread,lead_id:0}:
       {provider,channel_id:channel,conversation_id:target.conversation_id,lead_id:target.lead_id});
     if(job.headers()['x-synthetic-explicit-navigation']==='1'&&target!==wa2)wrongExplicitRequests.push('proof:'+target.lead_id);
     checks++;checkFlight++;maxFlight=Math.max(maxFlight,checkFlight);
     try{
       const gate=accessGate;
       if(gate){await gate.block();if(!gate.allow)return reply({error:'access_unavailable'},503);}
       if(denied)return reply({error:'dialog_unavailable'},403);
       return reply({scope:tik&&changedTikRevision?newTikScope:target===wa2?secondScope:scope,read_window_ms:15000,
         ...(tik&&{route_revision:changedTikRevision?newTikRevision:oldTikRevision})});
     }finally{checkFlight--;}
   }
   if(name.endsWith('/dialogs/updates')){
     if(q.get('revision')===String(revision))await delay(80);
     return reply({success:true,result:{revision:String(revision),selected_changed:true,selected_latest:false}});
   }
   const ttAPI=name==='/api/platform/integrations/tiktok/dialogs';
   if(ttAPI&&q.has('ai'))return reply({available:false});
   if(ttAPI&&job.method()==='POST')return reply({status:'ok'});
   const igAPI=name==='/api/platform/integrations/instagram/dialogs';
   if(igAPI&&job.method()==='POST')return reply({state:'read'});
   if(igAPI&&!q.has('thread'))return reply({dialogs:[{id:igThread,title:'Synthetic Instagram',updated:1790000000000000,
     work:changedIgRevision?{...igWork,source_revision:'c'.repeat(64)}:igWork,can_reply:true,can_comment:true,unread:0,incoming_at:0}]});
   if(igAPI||ttAPI&&q.has('thread')||name.endsWith('/dialogs/history')){
     if(ownerGroup)assert.equal(q.get('owner_overview'),'1','ordinary owner groups must exercise the All queue history path');
     const snapshotTikScope=changedTikRevision?newTikScope:scope;
     const alternate=!tik&&!ig&&q.get('lead_id')===String(wa2.lead_id),actual=alternate?wa2:wa;
     if(job.headers()['x-synthetic-explicit-navigation']==='1'&&actual!==wa2)wrongExplicitRequests.push('history:'+actual.lead_id);
     const snapshot=alternate?150:head,end=q.has('before')?Number(q.get('before').replace(/^m/,''))-1:snapshot;
     const limit=tik||ig?Number(q.get('limit')):q.get('compact_history')==='1'?10:50;
     const start=Math.max(1,end-limit+1,Number(q.get('after')||0)+1);
     const messages=Array.from({length:Math.max(0,end-start+1)},(_,k)=>{const i=k+start;return tik?
       {message:'m'+i,sequence:i,sender:'Synthetic',outgoing:false,body:'Synthetic text '+i,sent_at:1790000000+i,new_incoming:true}:
       {id:'m'+i,provider_message_id:'fixture-provider-'+i,ts:(1790000000+i)*1000000,direction:i===50&&!ig?'outgoing':'incoming',body:'Synthetic text '+i,
        message_type:'text',created_at:new Date(1790000000000+i*1000).toISOString(),
        ...(i===50&&!ig?{source:'connect',external_id:'connect:synthetic-outgoing',delivery_state:delivery}:{})};});
     const gate=historyGate;
     if(gate?.once)historyGate=null;
     if(gate)await gate.block();
     if(ig)return reply({dialog:{last_incoming:'m'+snapshot},work:igWork,can_reply:true,can_comment:true,can_message_action:true,messages,more:start>1,independent_read_scope:scope});
     if(tik)return reply({title:tt.title,work,can_reply:true,messages,operator_events:[],commands:[],earlier_available:start>1,independent_read_scope:snapshotTikScope});
     return reply({success:true,result:{dialog:{...actual},messages,next_before:start>1?'m'+start:null,independent_read_scope:alternate?secondScope:scope,
       ...(operatorEvent?{operator_events:[{id:'synthetic-event',kind:'accept',at:'2026-09-21T14:14:10.500Z',employee_name:'Synthetic operator'}],operator_events_revision:revision}:{})}});
   }
   if(ttAPI)return reply({dialogs:[tt],commands:[]});
   if(name.endsWith('/dialogs'))return reply({success:true,result:{dialogs:tik||ig?[]:[{...wa,last_message_id:'m'+head,last_message_preview:'Synthetic text '+head}],channels:[],agents:[],next_offset:null,message_revision:String(revision)}});
   if(name.endsWith('/preferences'))return reply({success:true,result:{open:false}});
   return reply({success:true,result:{}});
 });
 const open=()=>tik?page.locator('[data-tiktok-dialogs] button[data-thread-key]').click():ig?page.locator('[data-thread-key*=instagram]').click():
   page.evaluate(route=>void window.tenantOperator.openDialog(route,true),wa);
 const advance=async ms=>{for(let t=0;t<ms;t+=1000){await page.clock.runFor(Math.min(ms-t,1000));await delay(55);}};
 const waitText=id=>row(id).waitFor({timeout:7000});
 try{
   await page.goto('https://crm.test/app?view=dialogs');
   if(ig){await page.waitForFunction(()=>window.tenantOperator&&window.tenantProfileSnapshot); await page.evaluate(({profile,channel})=>window.tenantInstagramDialogs.mount(profile.member,channel,'','all',false,channel),{profile,channel});}
   if(!tik&&!ig)await page.getByText(wa.customer_name,{exact:true}).first().waitFor();
   const pending=hold();pending.allow=true;accessGate=pending;
   await open();await observed(pending.waiting,'expected a first independent access check');
   await advance(2000);assert.equal(await row(50).count(),0,'a ready history response cannot paint before authorization');
   accessGate=null;pending.release();await waitText(50);
   assert.equal(checks,1,'opens use the independent access endpoint');
   await page.waitForFunction(()=>new Promise(resolve=>{
     const db=indexedDB.open('beintaskbot-dialogs-online-v1');
     db.onerror=()=>resolve(false);
     db.onsuccess=()=>{
       const tx=db.result.transaction('keys'),keys=tx.objectStore('keys').getAllKeys();
       keys.onsuccess=()=>resolve(keys.result.some(id=>String(id).includes('independent-history-v1')));
       tx.oncomplete=()=>db.result.close();
     };
   }));
   if(mobileResume&&tik){
     const draft='Synthetic TikTok mobile draft';
     await earlier.click();await waitText(38);
     await page.locator(editor).fill(draft);
     const anchor=await page.evaluate(()=>{
       const chat=document.querySelector('[data-tiktok-chat] .operator-chat-history'),row=chat.querySelector('[data-message-id="m38"]');
       chat.scrollTop+=row.getBoundingClientRect().top-chat.getBoundingClientRect().top-10;
       chat.dispatchEvent(new Event('scroll'));
       return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
     });
     const stored=()=>page.evaluate(async tenant=>(await window.tenantDialogOnlineCache?.readWork(tenant,33))?.dialog,tenant);
     for(let i=0;i<30&&(await stored())?.draft!==draft;i++)await advance(250);
     assert.equal((await stored())?.draft,draft);
     assert.equal((await stored())?.route.source_revision,oldTikRevision);
     await page.evaluate(()=>sessionStorage.clear());
     const proof=hold();proof.allow=true;accessGate=proof;
     await page.goto('https://crm.test/app');
     await observed(proof.waiting,'TikTok mobile resume must request a new exact proof');
     assert.equal(await row(50).count(),0);
     assert.equal(await page.locator(editor).count(),0);
     accessGate=null;proof.release();
     await waitText(38);
     await page.waitForFunction(({editor,draft})=>document.querySelector(editor)?.value===draft,{editor,draft});
     const offset=await page.evaluate(()=>{
       const chat=document.querySelector('[data-tiktok-chat] .operator-chat-history'),row=chat.querySelector('[data-message-id="m38"]');
       return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
     });
     assert.ok(Math.abs(offset-anchor)<3,`TikTok position: ${offset} vs ${anchor}`);
     await page.context().setOffline(true);
     await page.waitForFunction(()=>navigator.onLine===false);
     assert.equal(await row(50).count(),0,'offline may not show TikTok transcript');
     assert.equal((await stored())?.draft,draft);
     await page.context().setOffline(false);
     await page.waitForFunction(()=>navigator.onLine===true);
     await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
     await advance(3500);await waitText(50);
     assert.equal(await page.locator(editor).inputValue(),draft);
     await page.evaluate(()=>sessionStorage.clear());
     const beforeExplicit=checks;
     await page.goto('https://crm.test/app?view=dialogs');
     await page.locator('[data-tiktok-dialogs] button[data-thread-key]').waitFor();
     assert.equal(checks,beforeExplicit,'explicit entry must win over TikTok saved route');
     assert.equal(await row(50).count(),0);
     const slow=hold();slow.once=true;historyGate=slow;
     const rotated=hold();rotated.allow=true;accessGate=rotated;
     await page.goto('https://crm.test/app');
     await observed(slow.waiting,'old TikTok history in flight');
     await observed(rotated.waiting,'new TikTok check in flight');
     changedTikRevision=true;
     accessGate=null;rotated.release();
     await advance(500);
     slow.release();
     await advance(2500);
     assert.equal(await row(50).count(),0,'changed provider generation must not paint an in-flight response');
     assert.equal(await page.locator(editor).count(),0,'changed provider generation must not expose old draft');
     assert.equal(errors.length,0,errors.join('\n'));
     console.log('PASS 390px TikTok resume: exact fresh proof, draft, anchor, offline/reconnect, changed generation with late history');
     return;
   }
   if(mobileResume&&ig){
     const draft='Synthetic Instagram mobile draft';
     await earlier.click();await waitText(39);
     const menu=row(39).locator('[data-instagram-actions]');
     await menu.locator('summary').click();
     await menu.locator('[role=menuitem]').first().click();
     await page.locator('[data-instagram-quote]:visible').waitFor();
     await page.locator(editor).fill(draft);
     const anchor=await page.evaluate(()=>{
       const chat=document.querySelector('#operatorConversationContent .operator-chat-history'),row=chat.querySelector('[data-message-id="m38"]');
       chat.scrollTop+=row.getBoundingClientRect().top-chat.getBoundingClientRect().top-10;
       chat.dispatchEvent(new Event('scroll'));
       return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
     });
     const stored=()=>page.evaluate(async tenant=>(await window.tenantDialogOnlineCache?.readWork(tenant,33))?.dialog,tenant);
     for(let i=0;i<30&&(await stored())?.draft!==draft;i++)await advance(250);
     assert.equal((await stored())?.draft,draft);
     assert.equal((await stored())?.route.source_revision,igWork.source_revision);
     assert.equal((await stored())?.quote,'m39');
     await page.evaluate(()=>sessionStorage.clear());
     const igProof=hold();accessGate=igProof;
     await page.goto('https://crm.test/app');
     await observed(igProof.waiting,'Instagram mobile resume did not request fresh exact access');
     assert.equal(await row(50).count(),0,'no Instagram history before fresh access');
     accessGate=null;igProof.release();
     await advance(3500);await waitText(50);
     assert.ok(checks>=3,'temporary proof failure must retry before restoring');
     await page.waitForFunction(({editor,draft})=>document.querySelector(editor)?.value===draft,{editor,draft});
     await waitText(38);
     await page.locator('[data-instagram-quote]:visible').getByText('Synthetic text 39').waitFor();
     const offset=await page.evaluate(()=>{
       const chat=document.querySelector('#operatorConversationContent .operator-chat-history'),row=chat.querySelector('[data-message-id="m38"]');
       return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
     });
     assert.ok(Math.abs(offset-anchor)<3,`Instagram position: ${offset} vs ${anchor}`);
     denied=true;
     await page.evaluate(()=>sessionStorage.clear());
     await page.goto('https://crm.test/app');
     await advance(2000);
     assert.equal(await row(50).count(),0,'revoked Instagram track concealed transcript');
     assert.equal(await page.locator(editor).count(),0,'revoked Instagram track concealed the draft');

     // Save only synthetic working metadata to test a stale revision independently.
     denied=false;changedIgRevision=true;
     await page.evaluate(async({tenant,channel,igThread,igWork,draft})=>{
       await window.tenantDialogOnlineCache.saveWork(tenant,33,{view:'dialogs',dialog:{route:{
         provider:'instagram',channel_id:channel,conversation_id:igThread,lead_id:0,source_revision:igWork.source_revision
       },draft}});
       sessionStorage.clear();
     },{tenant,channel,igThread,igWork,draft});
     const before=checks;
     await page.goto('https://crm.test/app');await advance(2000);
     assert.equal(checks,before,'stale Instagram revision must not start an automatic open');
     assert.equal(await row(50).count(),0);
     assert.equal(errors.length,0,errors.join('\n'));
     console.log('PASS 390px Instagram resume: exact fresh proof, scoped draft, revoked access, changed source revision');
     return;
   }
   if(mobileResume){
     assert.equal(provider,'connect');
     const draft='Synthetic mobile draft';
     await page.waitForFunction(()=>document.querySelector('[data-operator-dialog]')?.dataset.cacheProvisional!=='true');
     await earlier.click();await waitText(38);
     const quote=row(39);
     await quote.dispatchEvent('contextmenu',{clientX:150,clientY:250});
     await page.locator('[data-reply-context-action=reply]').first().click();
     assert.equal(await page.locator('#operatorReplyQuote').getAttribute('data-quote-message-id'),'m39');
     await page.locator(editor).fill(draft);
     const anchor=await page.evaluate(()=>{
       const chat=document.querySelector('#chatRows'),row=chat.querySelector('[data-message-id="m38"]');
       chat.scrollTop+=row.getBoundingClientRect().top-chat.getBoundingClientRect().top-10;
       chat.dispatchEvent(new Event('scroll'));
       return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
     });
     const persisted=()=>page.evaluate(async tenant=>(await window.tenantDialogOnlineCache?.readWork(tenant,33))?.dialog?.draft,tenant);
     for(let i=0;i<30&&await persisted()!==draft;i++)await advance(250);
     assert.equal(await persisted(),draft);
     await page.evaluate(()=>sessionStorage.clear());
     const coldAccess=hold();coldAccess.allow=true;accessGate=coldAccess;
     await page.goto('https://crm.test/app');
     await observed(coldAccess.waiting,'cold restart must request independent read access');
     assert.equal(await row(50).count(),0,'cached protected data cannot paint before a new authorization');
     accessGate=null;coldAccess.release();
     await waitText(50);
     await waitText(38);
     assert.equal(await page.locator(editor).inputValue(),draft);
     assert.equal(await row(39).count(),1);
     assert.equal(await page.locator('#operatorReplyQuote').getAttribute('data-quote-message-id'),'m39');
     const restoredOffset=await page.evaluate(()=>{
       const chat=document.querySelector('#chatRows'),row=chat.querySelector('[data-message-id="m38"]');
       return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
     });
     assert.ok(Math.abs(restoredOffset-anchor)<3,`restored reading point: ${restoredOffset} vs ${anchor}`);
     assert.equal(checks,2,'cold restart requested exactly one distinct proof');

     await page.evaluate(()=>{
       window.fixtureDocumentMarker=42;
       window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}));
     });
     assert.equal(await row(50).count(),0,'pagehide invalidates and conceals protected content');
     const restoreAccess=hold();restoreAccess.allow=true;accessGate=restoreAccess;
     await page.evaluate(()=>{
       window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}));
       window.dispatchEvent(new Event('focus'));
     });
     await observed(restoreAccess.waiting,'restored page must request fresh access');
     assert.equal(await row(50).count(),0);
     accessGate=null;restoreAccess.release();
     await waitText(50);
     assert.equal(await page.evaluate(()=>window.fixtureDocumentMarker),42,'mobile BFCache restore did not reload the document');
     assert.equal(await page.locator(editor).inputValue(),draft);
     assert.equal(checks,3,'page restore and focus share one new proof');
     offlineProfile=true;
     await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
     await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true})));
     await advance(1000);
     assert.equal(await row(50).count(),0,'temporary offline profile never exposes history');
     offlineProfile=false;
     await page.evaluate(()=>window.dispatchEvent(new Event('online')));
     await advance(1500);await waitText(50);
     assert.equal(await page.locator(editor).inputValue(),draft,'temporary profile failure did not erase draft');

     await page.context().setOffline(true);
     await page.waitForFunction(()=>navigator.onLine===false);
     await page.waitForFunction(selector=>!document.querySelector(selector),log);
     assert.equal(await persisted(),draft,'offline preserves the same employee work without exposing history');
     await page.context().setOffline(false);
     await page.waitForFunction(()=>navigator.onLine===true);
     await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
     await advance(1500);await waitText(50);
     assert.equal(await page.locator(editor).inputValue(),draft);

     await page.evaluate(()=>sessionStorage.clear());
     await page.goto('https://crm.test/app?'+new URLSearchParams({view:'dialogs',open_dialog:'1',provider:'connect',
       channel_id:channel,conversation_id:wa2.conversation_id,lead_id:String(wa2.lead_id)}));
     await waitText(150);
     assert.equal(await row(50).count(),0,'explicit link beats last saved dialogue');
     assert.notEqual(await page.locator(editor).inputValue(),draft,'old draft stays on the old route');

     denied=true;
     await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
     await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true})));
     await advance(8000);
     assert.equal(await page.locator(log).count(),0,'revoked access conceals transcript');
     // After denial the currently selected route is cleared. The last durable
     // write can still be the previous chat; a same-document restore may not
     // request that old route even though the startup URL was already consumed.
     await page.evaluate(previousRoute=>{
       window.tenantDialogOnlineCache.readWork=async()=>({view:'dialogs',dialog:{route:previousRoute}});
       document.dispatchEvent(new Event('tenant-mobile-page-restored'));
     },wa);
     await advance(2000);
     assert.deepEqual(wrongExplicitRequests,[],'absolute link must not fetch the previously saved dialog');
     assert.equal(errors.length,0,errors.join('\n'));
     console.log('PASS 390px reload, quoting, earlier pages, visible anchor, explicit link, transient failure and revoked access');
     return;
   }
   if(provider==='connect'&&!group){
     await page.evaluate(route=>void window.tenantOperator.openDialog(route,true),wa2);
     await waitText(150);
     assert.equal(await row(50).count(),0,'only the selected route may paint');
     await page.waitForFunction(()=>new Promise(resolve=>{
       const db=indexedDB.open('beintaskbot-dialogs-online-v1');
       db.onerror=()=>resolve(false);
       db.onsuccess=()=>{
         const tx=db.result.transaction('keys'),keys=tx.objectStore('keys').getAllKeys();
         keys.onsuccess=()=>resolve(keys.result.filter(id=>String(id).includes('independent-history-v1')).length===2);
         tx.oncomplete=()=>db.result.close();
       };
     }));
   }else await page.evaluate(()=>window.tenantOperator.closeDialog(false,true));
   const warm=hold();historyGate=warm;
   if(!tik&&!ig){
     const painted=await page.evaluate(route=>{
       void window.tenantOperator.openDialog(route,true);
       const pane=document.querySelector('#operatorConversationContent');
       return {loading:!!pane.querySelector('.operator-dialog-loading-history,.operator-dialog-skeleton-label'),
         newest:!!pane.querySelector('#chatRows [data-message-id="m50"]')};
     },wa);
     assert.deepEqual(painted,{loading:false,newest:true},
       'on a repeated open with an exact live proof and warm history, show that history before the first await');
   }else await open();
   await observed(warm.waiting,'expected background history during warm open');
   await waitText(50);
   assert.equal(await row(40).count(),0,'warm open shows the latest ten messages, not older pages or raw history');
   assert.equal(checks,provider==='connect'&&!group?2:1,'a still-valid exact read confirmation is reused');
   if(!tik&&!ig){
     await page.locator('[data-cache-provisional="true"]').waitFor();
     if(process.env.DIALOG_TEST_VIDEO){
       await page.locator(editor).pressSequentially('Draft before server history',{delay:55});
       await delay(300);
     }else await page.locator(editor).fill('Draft before server history');
     await page.evaluate(()=>{
       const shell=document.querySelector('[data-operator-dialog]'),editor=document.querySelector('#chatText'),
         list=document.querySelector('#chatRows');
       list.scrollTop=80;
       const anchor=[...list.children].find(row=>row.dataset.messageId&&row.getBoundingClientRect().bottom>list.getBoundingClientRect().top+1);
       if(list.scrollHeight-list.clientHeight-list.scrollTop<32)throw Error('Fixture must be reading above the bottom');
       editor.focus({preventScroll:true});editor.setSelectionRange(6,12,'backward');
       window.warmNodes={shell,editor,list,anchor,tail:list.querySelector('[data-message-id="m50"]'),
         offset:anchor.getBoundingClientRect().top-list.getBoundingClientRect().top,removals:0};
       const nodes=window.warmNodes;
       nodes.observer=new MutationObserver(records=>{
         for(const record of records)for(const node of record.removedNodes){
           if([shell,editor,list,anchor,nodes.tail].some(retained=>node===retained||node.contains(retained)))nodes.removals++;
         }
       });
       nodes.observer.observe(shell.parentNode,{childList:true,subtree:true});
     });
     assert.equal(await page.locator('#sendChat').isDisabled(),true,'cache never authorizes a send');
   }
   historyGate=null;warm.release();
   if(!tik&&!ig){
     await page.locator('#operatorSendReason').waitFor({state:'attached'});
     await page.waitForFunction(()=>document.querySelector('[data-operator-dialog]')?.dataset.cacheProvisional!=='true');
     const warmResult=await page.evaluate(()=>{
       const n=window.warmNodes;n.observer.disconnect();
       return {
         nodes:n.shell===document.querySelector('[data-operator-dialog]')&&n.editor===document.querySelector('#chatText')
           &&n.list===document.querySelector('#chatRows')&&n.anchor===n.list.querySelector('[data-message-id="'+n.anchor.dataset.messageId+'"]')
           &&n.tail===n.list.querySelector('[data-message-id="m50"]'),
         caret:[n.editor.selectionStart,n.editor.selectionEnd,n.editor.selectionDirection],
         focused:n.editor===document.activeElement,draft:n.editor.value,
         offset:Math.abs(n.anchor.getBoundingClientRect().top-n.list.getBoundingClientRect().top-n.offset),
         removals:n.removals,
         messages:[...n.list.querySelectorAll(':scope > article[data-message-id]')].map(row=>[row.dataset.messageId,row.firstElementChild.textContent])
       };
     });
     assert.deepEqual(warmResult.messages,Array.from({length:10},(_,k)=>['m'+(41+k),'Synthetic text '+(41+k)]));
     assert.ok(warmResult.nodes&&warmResult.removals===0,'warm promotion replaced or detached existing nodes');
     assert.equal(warmResult.draft,'Draft before server history');assert.equal(warmResult.focused,true);
     assert.deepEqual(warmResult.caret,[6,12,'backward']);
     assert.ok(warmResult.offset<2,'warm promotion moved reading anchor: '+warmResult.offset);
     assert.equal(await page.locator('#sendChat').isDisabled(),false,'fresh permissions initialize the live composer');
     console.log(kind+' cache → server, unchanged DOM nodes, content/order, draft, focus, selection and scroll at '+viewport.width+'px');
   }
   await earlier.click();await waitText(40);
   await page.locator(editor).fill('synthetic draft');
   await page.evaluate(({editor,log})=>{
     const input=document.querySelector(editor),anchor=document.querySelector(log+'[data-message-id="m40"]');
     let scroller=anchor.parentElement;while(scroller.parentElement&&scroller.scrollHeight<=scroller.clientHeight)scroller=scroller.parentElement;
     scroller.scrollTop+=anchor.getBoundingClientRect().top-scroller.getBoundingClientRect().top-24;
     input.focus({preventScroll:true});input.setSelectionRange(5,5);
     window.beforeSplit={input,anchor,scroller,shell:document.querySelector('[data-operator-dialog]'),
       tail:document.querySelector(log+'[data-message-id="m50"]'),offset:anchor.getBoundingClientRect().top-scroller.getBoundingClientRect().top};
   },{editor,log});
   const stable=async()=>assert.deepEqual(await page.evaluate(({editor})=>{
     const {input,anchor,scroller,offset}=window.beforeSplit;
     return [input===document.querySelector(editor),input===document.activeElement,input.value,input.selectionStart,
       anchor.isConnected,Math.abs(anchor.getBoundingClientRect().top-scroller.getBoundingClientRect().top-offset)<2];
   },{editor}),[true,true,'synthetic draft',5,true,true]);
   for(const ms of [5000,8000,15000,30000]){
     const before=checks;head++;revision++;
     const held=hold();historyGate=held;
     // Wake the existing stream/poll timers, then hold history for the specified interval.
     await advance(5500);await observed(held.waiting,provider+' did not start history');
     await advance(ms);await stable();assert.equal(await row(head).count(),0);
     if(ms>=15000)assert.ok(checks>before,'authorization renewed while history was held');
     historyGate=null;held.release();await waitText(head);assert.equal(await row(head).count(),1);await stable();
     console.log(kind+' '+ms+' ms history: composer, focus, cursor, scroll, prior page and one new row retained');
   }
   if(!tik&&!ig){
     delivery='read';operatorEvent=true;revision++;
     await advance(6500);
     await page.locator('[data-operator-timeline-event="synthetic-event"]').waitFor();
     await row(50).locator('[data-delivery-state="read"]').waitFor();
     await stable();
     const preserved=await page.evaluate(()=>{
       const {shell,tail,scroller}=window.beforeSplit;
       return {same:shell===document.querySelector('[data-operator-dialog]')&&tail===scroller.querySelector('[data-message-id="m50"]'),
         rows:[...scroller.querySelectorAll(':scope > article[data-message-id]')].map(row=>[row.dataset.messageId,row.firstElementChild.textContent])};
     });
     assert.equal(preserved.same,true);
     assert.deepEqual(preserved.rows,Array.from({length:24},(_,k)=>['m'+(31+k),'Synthetic text '+(31+k)]));
     assert.equal(await page.locator('[data-operator-timeline-event="synthetic-event"]').count(),1);
     console.log(kind+' retained exact older IDs/content/order, patched delivery and added one operator event');
   }
   assert.equal(maxFlight,1,'one access check in flight for the exact route before timeout');
   const delayed=hold(),stale=hold();accessGate=delayed;stale.once=true;historyGate=stale;
   head++;revision++;await advance(16500);
   await observed(delayed.waiting,'expected delayed access check');
   await observed(stale.waiting,'expected stale history in flight');
   assert.equal(await row(50).count(),0,'expired proof hides old transcript despite pending history');
   accessGate=null;delayed.release();
   await advance(6500);await waitText(50);
   stale.release();
   const revoked=hold();historyGate=revoked;head++;revision++;await advance(5500);
   await observed(revoked.waiting,'expected history in flight before revocation');
   denied=true;await advance(10000);
   await page.waitForFunction(selector=>!document.querySelector(selector),log);
   historyGate=null;revoked.release();await advance(2000);
   assert.equal(await row(50).count(),0,'a stale success cannot resurrect revoked transcript');
   assert.equal(errors.length,0,errors.join('\n'));
   console.log(kind+' delayed check, hard expiry, recovery, dedup and revocation verified');
 }finally{historyGate?.release();accessGate?.release();await page.close();}
}
(async()=>{const browser=await chromium.launch({args:['--no-sandbox'],...(process.env.PLAYWRIGHT_CHROME_PATH?{executablePath:process.env.PLAYWRIGHT_CHROME_PATH}:{})});try{
 if(process.env.DIALOG_TEST_MOBILE_RESUME!=='1'){
   for(const provider of (process.env.DIALOG_TEST_PROVIDER?[process.env.DIALOG_TEST_PROVIDER]:['connect','connect-group','connect-owner-group','instagram']))await scenario(browser,provider);
 }
 if(process.env.DIALOG_TEST_MOBILE_RESUME==='1'||!process.env.DIALOG_TEST_PROVIDER)
   for(const provider of (process.env.DIALOG_TEST_PROVIDER?[process.env.DIALOG_TEST_PROVIDER]:['connect','instagram']))
     await scenario(browser,provider,{mobileResume:true});
}finally{await browser.close();}})().catch(error=>{console.error(error);process.exitCode=1;});
