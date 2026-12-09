/* Real application + Chromium; all identities, dialogs and HTTP requests are synthetic. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs');
const baseline=process.env.DIALOG_BASELINE_REF;
if(baseline)assert.match(baseline,/^[a-f0-9]{7,40}$/);
const baselineScript=baseline?require('node:child_process').execFileSync('git',['show',baseline+':beintaskbot-main/docs/tenant-operator-dialogs.js'],{maxBuffer:8000000}):null;
const tenant='00000000-0000-4000-8000-000000000101',channel='00000000-0000-4000-8000-000000000201';
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true,permissions:['dialogs']},capabilities:{modules:{dialogs:true}}};
const initial={provider:'connect',lead_id:41,channel_id:channel,conversation_id:'1234567890-123456@g.us',
  customer_kind:'group',customer_name:'Synthetic support group',channel_name:'WhatsApp',state:'human',
  can_send:true,controls_allowed:true,available_actions:[],
  group_work_revision:'synthetic-episode:1:0:1',lifecycle_enabled:true,
  lifecycle:{id:'00000000-0000-4000-8000-000000000301',revision:1,state:'accepted',operator_id:33,
    last_inbound_id:'m20',has_inbound:true,can_accept:false,can_close:true,can_dismiss:true}};
const messages=Array.from({length:20},(_,i)=>({id:'m'+(i+1),direction:'incoming',message_type:'text',body:'Synthetic message '+(i+1),created_at:new Date(Date.UTC(2026,10,1,0,i)).toISOString()}));
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function gate(){let seen,release;const waiting=new Promise(resolve=>seen=resolve),held=new Promise(resolve=>release=resolve);return{waiting,release,hold:async()=>{seen();await held;}};}
async function observed(promise,label){let timer;try{return await Promise.race([promise,new Promise((_,reject)=>timer=setTimeout(()=>reject(Error(label)),6000))]);}finally{clearTimeout(timer);}}
async function fixture(browser){
  const page=await browser.newPage({viewport:{width:1280,height:840}}),errors=[];
  let nextGate=null,failAll=false,denied=false,historyReads=0,proofReads=0,live={...initial,lifecycle:{...initial.lifecycle}};
  const records=structuredClone(messages),mutations=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.clock.install();
  await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),name=url.pathname;
    const reply=(json,status=200)=>route.fulfill({json,status}).catch(()=>{});
    if(name==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
    if(name.startsWith('/assets/')){
      if(baselineScript&&path.basename(name)==='tenant-operator-dialogs.js')return route.fulfill({contentType:'application/javascript',body:baselineScript});
      const file=path.join(docs,path.basename(name));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    if(name==='/api/platform/me')return reply(profile);
    if(name.endsWith('/dialogs/read-access')){proofReads++;return reply({error:'disabled'},409);}
    if(name.endsWith('/dialogs_lifecycle')&&request.method()==='POST'){
      mutations.push(request.postDataJSON());return reply({success:false,error:'Synthetic action stopped'},503);
    }
    if(name.endsWith('/dialogs/history')){
      if(url.searchParams.get('group_work_revision')==='1')return reply({success:true,result:{revision:live.group_work_revision}});
      historyReads++;
      const rejected=denied,failed=failAll,result={dialog:structuredClone(live),messages:structuredClone(records),next_before:null};
      const held=nextGate;nextGate=null;if(held)await held.hold();
      if(rejected)return reply({success:false,error:'Synthetic access denied',scope_verified:true},403);
      if(failed||held?.fail)return reply({success:false,error:'Synthetic temporary failure'},503);
      const hashes=result.messages.map(item=>crypto.createHash('sha256').update(JSON.stringify(item)).digest('hex').slice(0,32));
      const context=crypto.createHash('sha256').update(JSON.stringify(result.dialog)).digest('hex').slice(0,32);
      return reply({success:true,result,...(request.headers()['x-dialog-cache']==='1'?{cache_page:{field:'messages',hashes,context,reuse_context:false,read_window_ms:15000}}:{})});
    }
    if(name.endsWith('/dialogs'))return reply({success:true,result:{dialogs:[live],channels:[],agents:[],next_offset:null}});
    if(name.endsWith('/company-panel/preferences'))return reply({success:true,result:{open:false}});
    return reply({success:true,result:{}});
  });
  await page.goto('https://crm.test/app?view=dialogs');
  await page.locator('.operator-row').first().waitFor();
  const open=(options={})=>page.evaluate(({route,options})=>window.tenantOperator.openDialog(route,true,'',{keepGroupSource:true,...options}),{route:live,options});
  await open();await page.locator('#chatRows [data-message-id="m20"]').waitFor();
  // Allow the real IndexedDB scope to settle before measuring its first grant.
  await open();
  await page.locator('#chatText').fill('Employee draft');
  await page.locator('#chatText').focus();
  await page.evaluate(()=>{
    const editor=document.querySelector('#chatText');editor.setSelectionRange(3,8);
    window.retained={shell:document.querySelector('[data-operator-dialog]'),editor,history:document.querySelector('#chatRows'),row:document.querySelector('[data-message-id="m20"]'),removed:0};
    const retained=window.retained;
    new MutationObserver(records=>{for(const record of records)for(const removed of record.removedNodes)
      if([retained.shell,retained.editor,retained.history,retained.row].some(node=>removed===node||removed.contains?.(node)))retained.removed++;
    }).observe(document.querySelector('#operatorConversationContent'),{childList:true,subtree:true});
  });
  const advance=async ms=>{
    const until=await page.evaluate(()=>performance.now())+ms;
    for(;;){const remaining=until-await page.evaluate(()=>performance.now());if(remaining<=0)return;await page.clock.runFor(Math.min(250,remaining));await delay(20);}
  };
  const stable=async()=>assert.deepEqual(await page.evaluate(()=>{
    const old=window.retained,editor=document.querySelector('#chatText');return[old.shell===document.querySelector('[data-operator-dialog]'),
      old.editor===editor,old.history===document.querySelector('#chatRows'),old.row.isConnected,old.removed,
      editor?.value,document.activeElement===editor,editor?.selectionStart,editor?.selectionEnd];
  }),[true,true,true,true,0,'Employee draft',true,3,8]);
  return{page,advance,stable,open,errors,mutations,get reads(){return historyReads;},get proofReads(){return proofReads;},
    hold(){const pending=gate();nextGate=pending;return pending;},fail(value){failAll=value;},deny(){denied=true;},live,
    inbound(){const id='m'+(records.length+1);records.push({...records.at(-1),id,body:'New synthetic inbound'});
      live.lifecycle.revision++;live.lifecycle.last_inbound_id=id;live.group_work_revision='synthetic-episode:1:0:'+live.lifecycle.revision;}};
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':chromium.executablePath()),args:['--no-sandbox']});
  try{
    const f=await fixture(browser);
    try{
      await f.advance(6000);
      const held=f.hold();held.fail=true;
      const background=f.open();await observed(held.waiting,'expected occupied renewal slot');
      await f.advance(2500);await f.stable();
      held.release();await background;
      const before=f.reads;
      await f.advance(7500);
      assert.ok(f.reads>before,'a renewal skipped during background history must retry after it settles');
      await f.stable();
      assert.equal(f.proofReads,0,'owner overview stays on its exact legacy authorization path');
      assert.deepEqual(f.errors,[]);
      console.log('PASS busy group refresh + 503 does not abandon renewal or replace the chat');
    }finally{await f.page.close();}
    const superseded=await fixture(browser);
    try{
      const renewal=superseded.hold();
      await superseded.advance(7600);await observed(renewal.waiting,'expected renewal in flight');
      const competing=superseded.hold();competing.fail=true;
      const background=superseded.open({groupWorkRefresh:true});await observed(competing.waiting,'expected separate group refresh');
      const confirmed=superseded.page.waitForResponse(response=>{
        const url=new URL(response.url());return url.pathname.endsWith('/dialogs/history')&&!url.searchParams.has('group_work_revision')&&response.status()===200;
      });
      await superseded.advance(5000);
      renewal.release();await (await confirmed).finished();await superseded.advance(500);
      competing.release();await background;
      superseded.fail(true);
      await superseded.advance(6500);await superseded.stable();
      await superseded.advance(3500);
      assert.equal(await superseded.page.locator('#chatRows [data-message-id]').count(),0,'renewal is measured from its request start, not its delayed callback');
      assert.deepEqual(superseded.errors,[]);
      console.log('PASS superseded identical renewal preserves the chat, with its deadline measured from request start');
    }finally{await superseded.page.close();}
    const newerDenial=await fixture(browser);
    try{
      const renewal=newerDenial.hold();await newerDenial.advance(7600);await observed(renewal.waiting,'expected old renewal before denial');
      newerDenial.deny();await newerDenial.open({groupWorkRefresh:true});
      assert.equal(await newerDenial.page.locator('#chatRows [data-message-id]').count(),0);
      const late=newerDenial.page.waitForResponse(response=>{
        const url=new URL(response.url());return url.pathname.endsWith('/dialogs/history')&&!url.searchParams.has('group_work_revision')&&response.status()===200;
      });
      renewal.release();await (await late).finished();await newerDenial.advance(1000);
      assert.equal(await newerDenial.page.locator('#chatRows [data-message-id]').count(),0,'older successful renewal cannot undo a newer denial');
      assert.deepEqual(newerDenial.errors,[]);
      console.log('PASS a newer denial wins over the older successful renewal response');
    }finally{await newerDenial.page.close();}
    const changed=await fixture(browser);
    try{
      changed.live.can_send=false;changed.live.lifecycle.operator_id=44;
      const renewal=changed.hold();await changed.advance(7600);await observed(renewal.waiting,'expected changed renewal');
      const competing=changed.hold();competing.fail=true;
      const background=changed.open({groupWorkRefresh:true});await observed(competing.waiting,'expected competing projection read');
      const arrived=changed.page.waitForResponse(response=>{
        const url=new URL(response.url());return url.pathname.endsWith('/dialogs/history')&&!url.searchParams.has('group_work_revision')&&response.status()===200;
      });
      renewal.release();await (await arrived).finished();await changed.advance(500);competing.release();await background;
      changed.fail(true);await changed.advance(8000);
      assert.equal(await changed.page.locator('#chatRows [data-message-id]').count(),0,'a different projection cannot renew the old visible transcript');
      assert.deepEqual(changed.errors,[]);
      console.log('PASS superseded changed projection cannot keep the previous transcript authorized');
    }finally{await changed.page.close();}
    const inbound=await fixture(browser);
    try{
      inbound.inbound();await inbound.open();await inbound.page.locator('[data-message-id="m21"]').waitFor();
      await inbound.stable();
      await Promise.all([inbound.page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/dialogs_lifecycle')),
        inbound.page.locator('[data-operator-lifecycle="dismiss"]').click()]);
      assert.equal(inbound.mutations.at(-1)?.expected_revision,2,'mounted actions use the new lifecycle revision');
      assert.equal(inbound.mutations.at(-1)?.message_id,'m21','Dismiss applies to the new inbound, not the captured old ID');
      assert.deepEqual(inbound.errors,[]);
      console.log('PASS group inbound counters patch the same DOM and refresh action revision/message ID');
    }finally{await inbound.page.close();}
    const unavailable=await fixture(browser);
    try{
      unavailable.fail(true);await unavailable.advance(13000);await unavailable.stable();
      await unavailable.advance(2500);
      assert.equal(await unavailable.page.locator('#chatRows [data-message-id]').count(),0,'failures never extend the original 15-second grant');
      assert.equal(await unavailable.page.locator('#chatText').inputValue(),'Employee draft');
      assert.ok(unavailable.reads<=12,'renewal retries are bounded within the grant');
      console.log('PASS unavailable history still hides the transcript at the original hard deadline');
    }finally{await unavailable.page.close();}
    const revoked=await fixture(browser);
    try{
      revoked.deny();await revoked.advance(8000);
      assert.equal(await revoked.page.locator('#chatRows [data-message-id]').count(),0,'explicit access denial removes the transcript immediately');
      console.log('PASS explicit revoked access cannot retain old history');
    }finally{await revoked.page.close();}
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
