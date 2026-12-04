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
async function scenario(browser,kind){
 const group=kind==='connect-group',provider=group?'connect':kind;
 const wa=group?{...globalWa,conversation_id:'1234567890-123456@g.us',customer_kind:'group',customer_name:'Synthetic group'}:globalWa;
 const page=await browser.newPage({viewport:{width:1280,height:780}}),tik=provider==='tiktok',ig=provider==='instagram';
 const igThread='instagram-synthetic',igWork={state:'accepted',operator:'33',revision:1,source_revision:'b'.repeat(64)};
 const editor=tik?'[data-tiktok-chat] .operator-composer textarea':ig?'#operatorConversationContent .operator-composer textarea':'#chatText',log=tik?'[data-tiktok-chat] [data-message-id]':ig?'#operatorConversationContent .operator-chat-history [data-message-id]':'#chatRows [data-message-id]';
 const earlier=tik?page.getByRole('button',{name:'Загрузить раньше',exact:true}):ig?page.locator('#operatorConversationContent .operator-history-tools button').first():page.locator('#operatorEarlier');
 const row=(id)=>page.locator(log+'[data-message-id="m'+id+'"]');
 let head=50,historyGate=null,accessGate=null,denied=false,checks=0,checkFlight=0,maxFlight=0,revision=1;
 const errors=[];page.on('pageerror',error=>errors.push(error.message));
 const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:ig?'employee':'operator',active:true,permissions:['dialogs']},
   capabilities:{modules:{dialogs:true},dialog_read_access_providers:[provider],...(group?{dialog_read_access_groups:true}:{}),...(tik?{tiktok_inbox:channel}:ig?{instagram_inbox:channel}:{})}};
 await page.clock.install();
 await page.route('**/*',async route=>{
   const job=route.request(),{pathname:name,searchParams:q}=new URL(job.url());
   const reply=(json,status=200)=>route.fulfill({json,status}).catch(()=>{});
   if(name==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
   if(name.startsWith('/assets/')){const file=path.join(docs,path.basename(name));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
   if(name==='/api/platform/me')return reply(profile);
   if(name.endsWith('/dialogs/read-access')){
     const data=job.postDataJSON();assert.deepEqual(data.route,tik?{provider,channel_id:channel,conversation_id:thread,lead_id:0}:ig?{provider,channel_id:channel,conversation_id:igThread,lead_id:0}:
       {provider,channel_id:channel,conversation_id:wa.conversation_id,lead_id:wa.lead_id});
     checks++;checkFlight++;maxFlight=Math.max(maxFlight,checkFlight);
     try{
       const gate=accessGate;
       if(gate){await gate.block();if(!gate.allow)return reply({error:'access_unavailable'},503);}
       if(denied)return reply({error:'dialog_unavailable'},403);
       return reply({scope,read_window_ms:15000});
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
     work:igWork,can_reply:true,can_comment:true,unread:0,incoming_at:0}]});
   if(igAPI||ttAPI&&q.has('thread')||name.endsWith('/dialogs/history')){
     const snapshot=head,end=q.has('before')?Number(q.get('before').replace(/^m/,''))-1:snapshot;
     const limit=tik||ig?Number(q.get('limit')):q.get('compact_history')==='1'?10:50;
     const start=Math.max(1,end-limit+1,Number(q.get('after')||0)+1);
     const messages=Array.from({length:Math.max(0,end-start+1)},(_,k)=>{const i=k+start;return tik?
       {message:'m'+i,sequence:i,sender:'Synthetic',outgoing:false,body:'Synthetic text '+i,sent_at:1790000000+i,new_incoming:true}:
       {id:'m'+i,ts:(1790000000+i)*1000000,direction:'incoming',body:'Synthetic text '+i,message_type:'text',created_at:new Date(1790000000000+i*1000).toISOString()};});
     const gate=historyGate;
     if(gate?.once)historyGate=null;
     if(gate)await gate.block();
     if(ig)return reply({dialog:{last_incoming:'m'+snapshot},work:igWork,can_reply:true,can_comment:true,messages,more:start>1,independent_read_scope:scope});
     if(tik)return reply({title:tt.title,work,can_reply:true,messages,operator_events:[],commands:[],earlier_available:start>1,independent_read_scope:scope});
     return reply({success:true,result:{dialog:{...wa},messages,next_before:start>1?'m'+start:null,independent_read_scope:scope}});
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
   const warm=hold();historyGate=warm;
   await page.evaluate(()=>window.tenantOperator.closeDialog(false,true));
   await open();await observed(warm.waiting,'expected background history during warm open');
   await waitText(50);
   assert.equal(await row(40).count(),0,'warm open shows the latest ten messages, not older pages or raw history');
   assert.equal(checks,1,'a still-valid exact read confirmation is reused');
   historyGate=null;warm.release();
   await earlier.click();await waitText(40);
   await page.locator(editor).fill('synthetic draft');
   await page.evaluate(({editor,log})=>{
     const input=document.querySelector(editor),anchor=document.querySelector(log+'[data-message-id="m40"]');
     let scroller=anchor.parentElement;while(scroller.parentElement&&scroller.scrollHeight<=scroller.clientHeight)scroller=scroller.parentElement;
     scroller.scrollTop+=anchor.getBoundingClientRect().top-scroller.getBoundingClientRect().top-24;
     input.focus({preventScroll:true});input.setSelectionRange(5,5);
     window.beforeSplit={input,anchor,scroller,offset:anchor.getBoundingClientRect().top-scroller.getBoundingClientRect().top};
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
 for(const provider of (process.env.DIALOG_TEST_PROVIDER?[process.env.DIALOG_TEST_PROVIDER]:['connect','connect-group','tiktok','instagram']))await scenario(browser,provider);
}finally{await browser.close();}})().catch(error=>{console.error(error);process.exitCode=1;});
