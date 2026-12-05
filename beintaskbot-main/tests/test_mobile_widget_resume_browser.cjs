/* Widget auto-resume reuses only current exact full history, never an admission preview. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs'),tenant='00000000-0000-4000-8000-000000000101';
const channel='00000000-0000-4000-8000-000000000201',oldRevision='a'.repeat(64),newRevision='b'.repeat(64);
const row={provider:'operator_widget',channel_id:channel,conversation_id:'widget-fixture',lead_id:106,
  channel_name:'Site',customer_name:'Synthetic widget',customer_kind:'contact',can_send:true,
  lifecycle_enabled:true,lifecycle:{revision:1,state:'accepted',operator_id:33,can_close:true},widget_revision:oldRevision};
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'employee',active:true,permissions:['dialogs']},
  capabilities:{modules:{dialogs:true},operator_widget:true}};
function gate(){let seen,release;return {seen:new Promise(r=>seen=r),wait:new Promise(r=>release=r),observe:()=>seen(),release:()=>release()};}
(async()=>{const browser=await chromium.launch({args:['--no-sandbox'],...(process.env.PLAYWRIGHT_CHROME_PATH?{executablePath:process.env.PLAYWRIGHT_CHROME_PATH}:{})});try{
  const page=await browser.newPage({viewport:{width:390,height:780}});
  let mode='full',historyGate=null,hits=0,explicitHits=0;const training=[];
  await page.addInitScript(()=>{
    const query=new URLSearchParams(location.search);
    if(query.get('view')!=='dialogs'||query.get('site_lang')!=='ru')return;
    const original=window.fetch;
    window.fetch=function(input,init){
      const href=typeof input==='string'?input:input?.url;
      if(!href?.includes('/dialogs/history'))return original.call(this,input,init);
      const headers=new Headers(init?.headers||input?.headers);headers.set('X-Synthetic-Explicit-Widget-Page','1');
      return original.call(this,input,{...init,headers});
    };
  });
  const editor='#chatText',log='#chatRows [data-message-id]',errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url()),q=url.searchParams;
    if(url.pathname==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
    if(url.pathname.startsWith('/assets/')){
      const file=path.join(docs,path.basename(url.pathname));
      return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    const reply=(json,status=200)=>route.fulfill({json,status}).catch(()=>{});
    if(url.pathname==='/api/platform/me')return reply(profile);
    if(url.pathname.endsWith('/dialogs/history')){
      assert.equal(q.get('provider'),row.provider);
      assert.equal(q.get('channel_id'),channel);
      assert.equal(q.get('lead_id'),String(row.lead_id));
      assert.equal(q.get('conversation_id'),row.conversation_id);
      hits++;if(req.headers()['x-synthetic-explicit-widget-page']==='1')explicitHits++;
      if(historyGate){const pending=historyGate;historyGate=null;pending.observe();await pending.wait;}
      if(mode==='denied')return reply({error:'Dialog unavailable'},403);
      const preview=mode==='preview'||mode==='older-preview'&&q.has('before');
      const end=q.has('before')?Number(q.get('before'))-1:70;
      const start=preview?end:Math.max(1,end-49);
      const messages=Array.from({length:end-start+1},(_,k)=>({
        id:String(start+k),body:'Fixture widget text '+(start+k),message_type:'text',direction:'incoming',
        created_at:new Date(1800000000000+(start+k)*1000).toISOString(),
      }));
      return reply({success:true,result:{dialog:{...row,widget_revision:mode==='rotated'?newRevision:oldRevision,
        widget_history_scope:preview?'admission_preview':'full',can_send:!preview},
        messages,next_before:!preview&&start>1?String(start):null}});
    }
    if(req.method()==='POST'&&url.pathname.endsWith('/operator-episode-submit')){
      const cmd=req.postDataJSON();training.push(cmd);
      return reply({success:true,result:training.length===1?
        {request:{status:'waiting_for_history'},candidate_count:0}:
        {request:{execution_status:'completed'},candidate_count:1,agent_name:'Synthetic site agent'}});
    }
    if(req.method()==='POST'&&url.pathname.endsWith('/chat/send'))throw Error('Mobile recovery must never send a message');
    if(url.pathname.endsWith('/dialogs'))return reply({success:true,result:{dialogs:[row],channels:[],agents:[],next_offset:null}});
    if(url.pathname.endsWith('/dialogs/preferences'))return reply({success:true,result:{lifecycle:'all'}});
    return reply({success:true,result:{}});
  });
  const waitId=id=>page.locator(log+'[data-message-id="'+id+'"]').waitFor();
  const work=()=>page.evaluate(async tenant=>(await window.tenantDialogOnlineCache?.readWork(tenant,33))?.dialog,tenant);
  await page.goto('https://widget.fixture/app?view=dialogs');
  await page.getByRole('option',{name:/Synthetic widget/}).click();
  await waitId(70);
  await page.locator('#operatorMoreActions summary').click();
  await page.locator('#operatorTrainingMenuAction').click();
  const trainingDialog=page.locator('#operatorEpisodeLearning');
  await trainingDialog.locator('[role=status]').filter({hasText:/истори|history|tarix/i}).waitFor();
  await trainingDialog.locator('button').first().click();
  await trainingDialog.getByText(/Synthetic site agent/).waitFor();
  assert.equal(training.length,2);
  assert.deepEqual(training[0],training[1]);
  assert.equal(training[0].lead_id,106);
  assert.equal(training[0].provider,'operator_widget');
  assert(!('source_revision' in training[0]));
  await trainingDialog.locator('button').last().click();
  await page.locator('#operatorEarlier').click();await waitId(10);
  await page.locator(editor).fill('Saved widget draft');
  const offset=await page.evaluate(()=>{
    const chat=document.querySelector('#chatRows'),row=chat.querySelector('[data-message-id="14"]');
    chat.scrollTop+=row.getBoundingClientRect().top-chat.getBoundingClientRect().top-10;
    chat.dispatchEvent(new Event('scroll'));
    return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
  });
  for(let i=0;i<30&&(await work())?.draft!=='Saved widget draft';i++)await new Promise(r=>setTimeout(r,100));
  const saved=await work();
  assert.equal(saved?.draft,'Saved widget draft');assert.equal(saved.route.source_revision,oldRevision);
  await page.evaluate(()=>sessionStorage.clear());
  const pending=gate();historyGate=pending;
  await page.goto('https://widget.fixture/app');
  await Promise.race([pending.seen,new Promise((_,reject)=>setTimeout(()=>reject(Error('Widget must reauthorize through exact history')),5000))]);
  assert.equal(await page.locator(log).count(),0);
  assert.equal(await page.locator(editor).count(),0,'no saved widget draft until live full view');
  pending.release();
  await waitId(14);
  assert.equal(await page.locator(editor).inputValue(),'Saved widget draft');
  const recovered=await page.evaluate(()=>{
    const chat=document.querySelector('#chatRows'),row=chat.querySelector('[data-message-id="14"]');
    return row.getBoundingClientRect().top-chat.getBoundingClientRect().top;
  });
  assert.ok(Math.abs(offset-recovered)<3,`widget reading offset ${recovered} vs ${offset}`);
  await page.context().setOffline(true);
  await page.waitForFunction(()=>navigator.onLine===false&&!document.querySelector('#chatRows [data-message-id]'));
  assert.equal((await work())?.draft,'Saved widget draft');
  await page.context().setOffline(false);
  await page.waitForFunction(()=>navigator.onLine===true);
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
  await waitId(70);
  assert.equal(await page.locator(editor).inputValue(),'Saved widget draft');
  await page.goto('https://widget.fixture/app?view=dialogs&site_lang=ru');
  await page.getByRole('option',{name:/Synthetic widget/}).waitFor();
  assert.equal(explicitHits,0);
  assert.equal(await page.locator(log).count(),0,'explicit view beats saved widget route');
  for(const deniedMode of ['preview','rotated','older-preview','denied']){
    await page.evaluate(async({tenant,saved})=>{
      await tenantDialogOnlineCache.saveWork(tenant,33,{view:'dialogs',dialog:saved});
      sessionStorage.clear();
    },{tenant,saved});
    const before=hits;
    mode=deniedMode;await page.goto('https://widget.fixture/app');
    await page.waitForFunction(()=>document.querySelector('#operatorWorkspace')?.dataset.selected==='false');
    for(let i=0;i<30&&hits===before;i++)await new Promise(r=>setTimeout(r,100));
    assert.ok(hits>before);
    await page.waitForFunction(()=>!document.querySelector('#operatorConversationContent #chatText'));
    assert.equal(await page.locator(log).count(),0,deniedMode);
  }
  assert.equal(errors.length,0,errors.join('\n'));
  console.log('PASS widget fresh full restore, older anchor, preview downgrade, rotated revision, denial, offline and explicit priority');
}finally{await browser.close();}})().catch(error=>{console.error(error);process.exitCode=1;});
