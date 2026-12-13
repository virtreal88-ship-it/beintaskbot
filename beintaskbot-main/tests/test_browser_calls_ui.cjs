/* Real Chromium, Web Locks, getUserMedia-shaped synthetic stream and WebRTC offer.
 * Signaling replies mocked: this is NOT evidence of a live WhatsApp conversation. */
const assert=require('node:assert/strict'),http=require('node:http'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs'),managed=process.env.CALL_TEST_MEDIA==='websocket';
const scripts=['tenant-microphone-lease.js','tenant-browser-calls.js'];
const html=`<!doctype html><meta charset="utf-8"><style>body{font:15px/1.45 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}</style><div style="display:flex;justify-content:flex-end"><span id="operatorBrowserCallHost"></span><button id="more">⋯</button></div>
<input aria-label="Черновик другого клиента"><button id="backgroundAction" onclick="window.backgroundClicks=(window.backgroundClicks||0)+1">Другой диалог</button><script>window.tenantOperator={member:{tenant_id:'tenant',telegram_id:11},currentDialog:{channel_id:'source',conversation_id:'994102135103@s.whatsapp.net',lead_id:41,browser_call_available:true,customer_name:'Nizaməddin Qasımov'},openDialog:async()=>{window.refreshes=(window.refreshes||0)+1}};
window.streams=[];window.contexts=[];navigator.mediaDevices.getUserMedia=async()=>{if(window.holdMic)await new Promise(r=>window.resumeMic=r);const ctx=new AudioContext(),osc=ctx.createOscillator(),dest=ctx.createMediaStreamDestination();osc.frequency.value=310;osc.connect(dest);osc.start();window.streams.push(dest.stream);window.contexts.push(ctx);return dest.stream;};</script>
${scripts.map(s=>`<script src="/assets/${s}"></script>`).join('')}`;
async function main(){
 const server=http.createServer((req,res)=>{const file=(req.url||'').split('?')[0].replace('/assets/','');if([...scripts,'browser-call-audio.js'].includes(file)){res.setHeader('content-type','application/javascript');return res.end(fs.readFileSync(path.join(docs,file)));}res.setHeader('content-type','text/html;charset=utf-8');res.end(html);});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const origin=`http://127.0.0.1:${server.address().port}`;
 const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE_PATH?{executablePath:process.env.CHROMIUM_EXECUTABLE_PATH}:{})});const context=await browser.newContext();await context.addInitScript(()=>{window.ringStarts=0;window.ringStops=0;window.ringbackStarts=0;window.ringbackLive=0;const make=AudioContext.prototype.createOscillator;AudioContext.prototype.createOscillator=function(){const node=make.call(this),start=node.start.bind(node),stop=node.stop.bind(node),disconnect=node.disconnect.bind(node);let ringback=false;node.disconnect=(...args)=>{if(ringback){ringback=false;window.ringbackLive--;}return disconnect(...args);};node.start=(...args)=>{if(node.frequency.value===660)window.ringStarts++;if(node.frequency.value===440&&node.type==="sine"){ringback=true;window.ringbackStarts++;window.ringbackLive++;}return start(...args);};node.stop=(...args)=>{if(node.frequency.value===660)window.ringStops++;return stop(...args);};return node;};});
 let paused=false,busyReads=0,busyReplies=0,calls=[],posts=[],dropStart=false,deny=false,failAccept=false,failEnd=false,frames=0,holdConnection=false,holdAnswer=true,delayEnd=false,resumeEndReply;
 if(managed)await context.routeWebSocket('**/api/platform/browser-calls/*/audio?*',ws=>ws.onMessage(data=>{assert(Buffer.isBuffer(data)&&data.length<=6400&&data.length%2===0);frames++;ws.send(data);}));
 await context.route('**/api/platform/browser-calls?*',async r=>{const req=r.request(),url=new URL(req.url());if(deny)return r.fulfill({status:403,json:{error:'access revoked'}});
   if(req.method()==='GET'&&busyReads>0){busyReads--;busyReplies++;return r.fulfill({status:managed?503:429,json:{error:'temporary capacity',code:'call_service_busy'}});}
   if(req.method()==='GET')return r.fulfill({json:{result:{enabled:true,online:true,admission_paused:paused,test_number:'994123456789',sources:[{channel_id:'source',number:'994123456789',online:true,media:managed?'websocket':'webrtc',permanent:managed,max_seconds:managed?900:120,retention_hours:managed?720:24}],calls:calls.map(c=>({...c,audio_ready:managed&&c.claimed&&!holdConnection,request_matches:url.searchParams.get('request_id')===c.nonce}))}}});
   const d=req.postDataJSON();posts.push(d);
   if(d.op==='accept'&&failAccept)return r.fulfill({status:409,json:{error:'Приём новых диалогов приостановлен.'}});
   if(d.op==='end'&&failEnd)return r.fulfill({status:503,json:{error:'Temporary end failure'}});
   if(d.op==='start'||d.op==='accept'){if(managed){assert.equal(d.media,'websocket');assert.equal(d.sdp_offer,'');}else assert(d.sdp_offer.startsWith('v=0'));const c={...d,id:d.call_id||'call-'+posts.length,nonce:d.request_id,direction:d.op==='start'?'outbound':'inbound',state:holdConnection?'starting':holdAnswer&&d.op==='start'?'ringing':'connected',owned:true,claimed:true,recording_state:'pending'};calls=[c];if(dropStart)return r.abort('failed');return r.fulfill({json:{result:c}});}
   if(d.op==='end'){const c=calls.find(c=>c.id===d.call_id||c.nonce===d.request_id);if(c)c.state='ended';if(delayEnd){delayEnd=false;await new Promise(resolve=>resumeEndReply=resolve);}return r.fulfill({json:{result:c||{state:'not_started'}}});}
   if(d.op==='diagnostics')return r.fulfill({json:{result:{saved:true}}});
   if(d.op==='reject'){calls=calls.map(c=>({...c,state:'ended'}));return r.fulfill({json:{result:calls[0]}});}
   throw Error('Unexpected action');
 });
 try{
  const foreground=await context.newPage(),background=await context.newPage();
  await foreground.addInitScript(()=>Object.defineProperty(document,'hidden',{get:()=>false}));
  await background.addInitScript(()=>Object.defineProperty(document,'hidden',{get:()=>true}));
  let backgroundReads=0;
  background.on('request',request=>{if(request.method()==='GET'&&request.url().includes('/browser-calls?'))backgroundReads++;});
  await foreground.goto(origin);await background.goto(origin);
  await foreground.waitForResponse(r=>r.url().includes('/browser-calls?'));
  const beforeIdle=backgroundReads;
  for(let i=0;i<3;i++)await foreground.waitForResponse(r=>r.url().includes('/browser-calls?'));
  assert(backgroundReads-beforeIdle<=1,'idle background tab reuses visible heartbeat');
  const incoming=id=>({id,channel_id:'source',conversation_id:'994102135103@s.whatsapp.net',lead_id:41,state:'incoming',direction:'inbound',claimed:false});
  calls=[incoming('wake-visible')];
  await Promise.all([foreground,background].map(tab=>tab.getByRole('button',{name:'Принять',exact:true}).waitFor({timeout:8000})));
  calls=[];await background.locator('dialog').waitFor({state:'detached'});
  await foreground.close();calls=[incoming('wake-after-close')];
  await background.getByRole('button',{name:'Принять',exact:true}).waitFor({timeout:8000});
  assert.equal(posts.length,0,'incoming notices must not accept or start calls');
  await background.close();calls=[];
  const p=await context.newPage();await p.goto(origin);await p.waitForResponse(r=>r.url().includes('/browser-calls?')).catch(()=>{});
  const phone=p.getByRole('button',{name:'Звонок WhatsApp',exact:true});await phone.waitFor();
  const positions=await p.evaluate(()=>[document.querySelector('#operatorBrowserCallHost').getBoundingClientRect().right,document.querySelector('#more').getBoundingClientRect().left]);assert(positions[0]<=positions[1]);
  await phone.click();assert(await p.getByText('+994102135103',{exact:true}).isVisible());assert(await p.getByRole('button',{name:'Позвонить',exact:true}).isEnabled());assert.equal(await p.getByRole('checkbox').count(),0);assert.equal(posts.length,0,'opening the panel must not start recording or dial');
  assert(!(await p.locator('dialog').innerText()).includes('994123456789'),'source number must not impersonate the customer');
  await p.getByRole('button',{name:'Закрыть звонок'}).click();await p.evaluate(()=>tenantOperator.currentDialog.conversation_id='123456789@lid');await phone.click();assert(await p.locator('.browser-call-phone').isHidden(),'opaque LID must not appear as a phone');await p.getByRole('button',{name:'Закрыть звонок'}).click();await p.evaluate(()=>tenantOperator.currentDialog.conversation_id='994102135103@s.whatsapp.net');await phone.click();
  const dragHandle=p.locator('.browser-call-header'),original=await p.locator('dialog').boundingBox(),grip=await dragHandle.boundingBox();
  await p.mouse.move(grip.x+grip.width/2,grip.y+20);await p.mouse.down();await p.mouse.move(grip.x+grip.width/2+110,grip.y+110,{steps:5});await p.mouse.up();
  const moved=await p.locator('dialog').boundingBox();assert(moved.x>=original.x+100&&moved.y>=original.y+80,'dragging moves the open call panel');
  assert.equal(posts.length,0,'dragging never places a call');
  await p.getByRole('button',{name:'Переместить окно звонка'}).press('ArrowLeft');
  assert(Math.abs((await p.locator('dialog').boundingBox()).x-moved.x+16)<1,'keyboard can move the panel');
  await p.evaluate(()=>{const b=document.querySelector('.accept');b.click();b.click();});
  await p.getByText('Вызов…',{exact:true}).waitFor();await p.waitForFunction(()=>window.ringbackStarts>0);
  holdAnswer=false;calls[0].state='starting';await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await p.getByText('Подключение…',{exact:true}).waitFor();assert.equal(await p.evaluate(()=>window.ringbackLive),0,'remote answer stops tones before media connects');
  await p.waitForTimeout(350);const ringbackStarts=await p.evaluate(()=>window.ringbackStarts);
  calls[0].state='connected';await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await p.getByText('Разговор',{exact:true}).waitFor();assert.equal(await p.evaluate(()=>window.ringbackStarts),ringbackStarts);assert.equal(posts.filter(x=>x.op==='start').length,1);if(managed){for(let i=0;i<40&&!frames;i++)await p.waitForTimeout(100);assert(frames>0,'managed PCM must actually reach the WebSocket mock');}
  if(managed){
    // A real AudioWorklet runs while the document's JS is blocked. Match the
    // unchanged relay's byte budget; a queued backlog used to close the call.
    const captured=await p.evaluate(async()=>{
      const sent=[],original=WebSocket.prototype.send;
      WebSocket.prototype.send=function(data){sent.push({at:performance.now(),bytes:data.byteLength});return original.call(this,data);};
      try{const until=performance.now()+3200;while(performance.now()<until){};await new Promise(resolve=>setTimeout(resolve,1200));return sent;}
      finally{WebSocket.prototype.send=original;}
    });
    assert(captured.length>20,'capture resumes after the stall');
    for(const frame of captured){const bytes=captured.filter(x=>x.at>=frame.at&&x.at<frame.at+1000).reduce((n,x)=>n+x.bytes,0);assert(bytes<=65536,'main-thread stall must not flush an over-limit PCM burst: '+bytes);}
    assert.equal(calls[0].state,'connected');
  }
  if(managed){
    for(let attempt=0;attempt<30&&!posts.some(cmd=>cmd.op==='diagnostics');attempt++)await p.waitForTimeout(500);
    const report=posts.find(cmd=>cmd.op==='diagnostics');
    assert(report&&report.diagnostics.version===1&&report.diagnostics.seq>0);
    assert(report.diagnostics.capture_dropped_samples>0,'capture stall is retained as numeric evidence');
    assert(!JSON.stringify(report.diagnostics).includes('pcm'),'diagnostics contain counters only');
  }
  assert.equal(await p.locator('dialog').evaluate(e=>e.matches(':modal')),false,'call panel must not block the workspace');
  const beforeBusyEnds=posts.filter(x=>x.op==='end').length;
  busyReads=1;await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await p.getByText('Сервер занят. Проверяем состояние звонка…',{exact:true}).waitFor();
  assert.equal(posts.filter(x=>x.op==='end').length,beforeBusyEnds,'one temporary capacity response must not hang up');
  assert.equal(calls[0].state,'connected');assert(await p.evaluate(()=>streams.some(s=>s.getTracks().some(t=>t.readyState==='live'))));
  await p.getByText('Сервер занят. Проверяем состояние звонка…',{exact:true}).waitFor({state:'hidden',timeout:10000});assert.equal(busyReplies,1);
  const duration=p.getByRole('timer',{name:'Длительность разговора'});await duration.waitFor();await p.waitForFunction(()=>/^00:[0-5][0-9]$/.test(document.querySelector('[role=timer]').textContent)&&document.querySelector('[role=timer]').textContent!=='00:00');
  const clockBefore=await duration.innerText();await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.waitForTimeout(300);assert((await duration.innerText())>=clockBefore,'status refresh must not reset duration');
  await p.getByLabel('Черновик другого клиента').fill('Несохранённый ответ');await p.getByRole('button',{name:'Другой диалог',exact:true}).click();assert.equal(await p.evaluate(()=>window.backgroundClicks),1);assert.equal(calls[0].state,'connected');
  const nameBox=await p.locator('.browser-call-panel h2').boundingBox(),sourceBox=await p.locator('.browser-call-phone').boundingBox(),stateBox=await p.locator('.browser-call-state').boundingBox();assert(sourceBox.y>=nameBox.y+nameBox.height&&sourceBox.y+sourceBox.height<=stateBox.y,'customer phone is directly below contact name');assert(!/минут|хранится|записывается|24 часа|30 дней/.test(await p.locator('dialog').innerText()),'staff panel omits policy footer');
  assert(await p.getByRole('heading',{name:'Nizaməddin Qasımov'}).isVisible());assert.equal(await p.locator('.browser-call-avatar').innerText(),'NQ');
  await p.getByRole('button',{name:'Выключить микрофон',exact:true}).click();assert(await p.evaluate(()=>streams[0].getAudioTracks().every(t=>!t.enabled)));assert.equal(await p.getByRole('button',{name:'Включить микрофон',exact:true}).getAttribute('aria-pressed'),'true');await p.getByRole('button',{name:'Включить микрофон',exact:true}).click();assert(await p.evaluate(()=>streams[0].getAudioTracks().every(t=>t.enabled)));
  if(process.env.CALL_TEST_SCREENSHOT_DIR&&managed){fs.mkdirSync(process.env.CALL_TEST_SCREENSHOT_DIR,{recursive:true});await p.screenshot({animations:'disabled',path:path.join(process.env.CALL_TEST_SCREENSHOT_DIR,'call-desktop.png')});}
  await p.setViewportSize({width:390,height:844});await p.waitForFunction(()=>{const card=document.querySelector('.browser-call-panel').getBoundingClientRect();return innerWidth===390&&card.left>=0&&card.top>=0&&card.right<=390&&card.bottom<=844;});for(const label of ['Выключить микрофон','Завершить']){const box=await p.getByRole('button',{name:label,exact:true}).boundingBox();assert(box&&box.width>=44&&box.height>=44);}
  if(process.env.CALL_TEST_SCREENSHOT_DIR&&managed)await p.screenshot({animations:'disabled',path:path.join(process.env.CALL_TEST_SCREENSHOT_DIR,'call-mobile.png')});
  await p.addStyleTag({content:'html[data-app-theme=dark]{--ink:#eceef1;--muted:#a1a5ad;--line:#30343a;--paper:#0b0c0e;--brand:#39b99a;--brand-deep:#55d0ae;--danger:#ff8d84;--card:#191b1e;color-scheme:dark}'});await p.evaluate(()=>document.documentElement.dataset.appTheme='dark');assert.equal(await p.locator('dialog').evaluate(el=>getComputedStyle(el).color),'rgb(236, 238, 241)');if(process.env.CALL_TEST_SCREENSHOT_DIR&&managed)await p.screenshot({animations:'disabled',path:path.join(process.env.CALL_TEST_SCREENSHOT_DIR,'call-mobile-dark.png')});await p.evaluate(()=>delete document.documentElement.dataset.appTheme);await p.setViewportSize({width:1280,height:720});
  delayEnd=true;await p.getByRole('button',{name:'Закрыть звонок'}).click();await p.locator('dialog').waitFor({state:'detached'});assert(await p.evaluate(()=>streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))));assert.equal(typeof resumeEndReply,'function','status confirms end while old X request is still pending');
  await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.waitForTimeout(300);await phone.click();
  await p.evaluate(()=>window.holdMic=true);await p.getByRole('button',{name:'Позвонить',exact:true}).click();await p.waitForFunction(()=>!!window.resumeMic);resumeEndReply();await p.waitForTimeout(300);assert(await p.getByText('Подключаем микрофон…',{exact:true}).isVisible(),'late X acknowledgement cannot hide the new call');await p.getByRole('button',{name:'Закрыть звонок'}).click();await p.evaluate(()=>{window.holdMic=false;resumeMic();});await p.waitForTimeout(300);assert.equal(posts.filter(x=>x.op==='start').length,1,'cancel during microphone permission must not dial');
  dropStart=true;await phone.click();await p.getByRole('button',{name:'Позвонить',exact:true}).click();await p.waitForFunction(()=>streams.length===3&&streams[2].getTracks().every(t=>t.readyState==='ended'));await p.getByText('Звонок завершён',{exact:true}).waitFor();assert.equal(calls[0].state,'ended','lost start response must cancel by request nonce');
  await p.getByRole('button',{name:'Закрыть звонок'}).click();dropStart=false;calls=[{id:'incoming-test',channel_id:'source',conversation_id:'994102135103@s.whatsapp.net',lead_id:41,state:'incoming',direction:'inbound',claimed:false}];await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.getByRole('button',{name:'Отклонить',exact:true}).waitFor();assert.equal(posts.filter(x=>x.op==='accept').length,0,'never auto-answer');await p.getByRole('button',{name:'Отклонить',exact:true}).click();
  failAccept=true;failEnd=true;calls=[{id:'incoming-denied',channel_id:'source',conversation_id:'994102135103@s.whatsapp.net',lead_id:41,state:'incoming',direction:'inbound',claimed:false}];await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.getByRole('button',{name:'Принять',exact:true}).waitFor();await p.getByRole('button',{name:'Принять',exact:true}).click();
  await p.getByText('Приём новых диалогов приостановлен.',{exact:false}).waitFor();await p.getByText('Завершение пока не подтверждено.',{exact:false}).waitFor();assert(await p.evaluate(()=>streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))));
  calls[0].state='ended';await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.getByText('Звонок завершён',{exact:true}).waitFor();assert.equal(await p.getByText('Завершение пока не подтверждено.',{exact:false}).count(),0,'confirmed end clears only the stale closure warning');assert(await p.getByText('Приём новых диалогов приостановлен.',{exact:true}).isVisible(),'original admission failure stays visible');await p.getByRole('button',{name:'Закрыть звонок'}).click();await p.locator('dialog').waitFor({state:'detached'});failAccept=false;failEnd=false;
  calls=[{id:'incoming-lid',channel_id:'source',conversation_id:'111111111111111@lid',phone:'994100000777',display_name:'Synthetic Caller',lead_id:42,state:'incoming',direction:'inbound',claimed:false}];await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.getByRole('button',{name:'Принять',exact:true}).waitFor();assert.equal(await p.locator('.browser-call-phone').innerText(),'+994100000777','first incoming panel uses verified phone even for LID');assert.equal(await p.locator('dialog h2').innerText(),'Synthetic Caller');calls[0].display_name='Confirmed Caller';await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.getByRole('heading',{name:'Confirmed Caller',exact:true}).waitFor();calls[0].phone='';calls[0].display_name='';await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.waitForTimeout(300);assert.equal(await p.locator('.browser-call-phone').innerText(),'+994100000777');assert.equal(await p.locator('dialog h2').innerText(),'Confirmed Caller','partial command/status reply must not erase already confirmed labels');await p.getByRole('button',{name:'Отклонить',exact:true}).click();await p.locator('dialog').waitFor({state:'detached'});
  // A tab that once lost access can receive offers again after a fresh
  // authorized poll. An open CRM dialog must not cover the caller or controls.
  deny=true;
  const forbidden=p.waitForResponse(r=>r.url().includes('/browser-calls?')&&r.status()===403);
  await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await forbidden;
  deny=false;
  await p.evaluate(()=>{
    const editor=document.createElement('dialog');
    editor.id='crm-editor';
    document.body.append(editor);
    editor.showModal();
  });
  calls=[{id:'over-editor',channel_id:'source',conversation_id:'994102135103@s.whatsapp.net',lead_id:41,state:'incoming',direction:'inbound',claimed:false}];
  await p.evaluate(()=>{
    document.dispatchEvent(new Event('tenant-auth-invalid'));
    window.tenantProfileSnapshot={member:{...tenantOperator.member,active:true},call_work_hours:{known:true,schedule:null}};
    document.dispatchEvent(new Event('tenant-dialog-reauthorized'));
  });
  const panel=p.locator('.browser-call-panel');
  await panel.getByRole('heading',{name:'Nizaməddin Qasımov'}).waitFor();
  assert.equal(await panel.locator('.browser-call-phone').innerText(),'+994102135103');
  await panel.getByRole('button',{name:'Отклонить',exact:true}).click({timeout:4000});
  await panel.waitFor({state:'detached'});
  await p.evaluate(()=>document.getElementById('crm-editor').remove());
  calls=[{id:'incoming-next',channel_id:'source',conversation_id:'994102135103@s.whatsapp.net',lead_id:41,state:'incoming',direction:'inbound',claimed:false}];await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.getByRole('button',{name:'Принять',exact:true}).waitFor();assert.equal(await p.locator('.browser-call-phone').innerText(),'+994102135103');const incomingBox=await p.locator('dialog').boundingBox();assert(incomingBox.height<300,'incoming card stays compact');assert(incomingBox.x<30&&incomingBox.y<100,'call card is top left');await p.waitForFunction(()=>window.ringStarts>0);assert(await p.evaluate(()=>window.ringStops>=window.ringStarts),'each ringtone has a bounded stop');assert.equal(await p.locator('dialog').evaluate(e=>e.matches(':modal')),false);await p.getByLabel('Черновик другого клиента').fill('Продолжаю переписку');
  assert.equal(await duration.isVisible(),false,'ringing time is not conversation duration');
  if(process.env.CALL_TEST_SCREENSHOT_DIR&&managed)await p.locator('.browser-call-panel').screenshot({animations:'disabled',path:path.join(process.env.CALL_TEST_SCREENSHOT_DIR,'call-incoming-compact.png')});
  const other=await context.newPage();await other.goto(origin);await other.getByRole('button',{name:'Принять',exact:true}).waitFor();
  const colleague=await browser.newContext();
  await colleague.route(origin+'/',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:html.replace('telegram_id:11','telegram_id:34')}));
  await colleague.route('**/api/platform/browser-calls?*',route=>{
    const request=route.request(),params=new URL(request.url()).searchParams;
    assert.equal(request.method(),'GET');
    assert.equal(params.get('expected_user_id'),'34');
    assert.equal(params.get('expected_tenant_id'),'tenant');
    return route.fulfill({json:{result:{enabled:true,online:true,
      sources:[{channel_id:'source',online:true}],
      calls:calls.filter(c=>c.state==='incoming'&&!c.claimed)}}});
  });
  const colleaguePage=await colleague.newPage();
  await colleaguePage.goto(origin);
  const colleagueOffer=colleaguePage.getByRole('button',{name:'Принять',exact:true});
  await colleagueOffer.waitFor();
  assert.equal(await colleaguePage.locator('.browser-call-phone').innerText(),await p.locator('.browser-call-phone').innerText());
  await p.getByRole('button',{name:'Принять',exact:true}).click();
  await p.getByText('Разговор',{exact:true}).waitFor();
  assert.equal(await duration.innerText(),'00:00','new conversation has its own timer');
  await colleagueOffer.waitFor({state:'detached',timeout:6000});
  assert.equal(await colleaguePage.evaluate(()=>streams.length),0);
  await colleague.close();
  paused=true;await p.evaluate(()=>document.dispatchEvent(new Event('tenant-calls-updated')));
  await phone.waitFor({state:'detached'});
  assert(await p.getByRole('button',{name:'Завершить',exact:true}).isEnabled(),'company pause preserves active controls');
  assert(await p.evaluate(()=>streams.some(s=>s.getTracks().some(t=>t.readyState==='live'))),'company pause leaves established media alone');
  paused=false;await p.evaluate(()=>document.dispatchEvent(new Event('tenant-calls-updated')));await phone.waitFor();
  assert((await p.locator('dialog').boundingBox()).height<240,'accepted card stays compact');assert.equal(await p.getByLabel('Черновик другого клиента').inputValue(),'Продолжаю переписку');
  const finished=calls[0];finished.state='ended';await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.locator('dialog').waitFor({state:'detached'});assert(await p.evaluate(()=>streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))),'remote end closes panel and releases microphone');
  await other.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await other.locator('dialog').waitFor({state:'detached'});assert.equal(await other.evaluate(()=>streams.length),0,'second tab must neither claim microphone nor keep a claimed incoming modal');await other.close();holdConnection=true;await phone.click();await p.getByRole('button',{name:'Позвонить',exact:true}).click();await p.getByText('Подключение…',{exact:true}).waitFor();
  const refreshes=await p.evaluate(()=>window.refreshes||0);finished.recording_id='late-recording';finished.recording_state='ready';calls.push(finished);await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.waitForFunction(n=>(window.refreshes||0)===n+1,refreshes);assert(await p.getByText('Подключение…',{exact:true}).isVisible(),'old completion cannot close the next call');await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.waitForTimeout(300);assert.equal(await p.evaluate(()=>window.refreshes||0),refreshes+1,'late recording refreshes once after auto-close');
  await p.getByText('Звонок завершён',{exact:true}).waitFor({timeout:30000});assert.equal(calls[0].state,'ended','stalled audio readiness must send fenced end');assert(await p.getByText('Не удалось подтвердить подключение звука.',{exact:false}).isVisible());holdConnection=false;await p.getByRole('button',{name:'Закрыть звонок'}).click();await phone.click();await p.getByRole('button',{name:'Позвонить',exact:true}).click();await p.getByText('Разговор',{exact:true}).waitFor();
  const beforeBusyStop=posts.filter(x=>x.op==='end').length;busyReads=20;await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await p.waitForFunction(()=>streams.every(s=>s.getTracks().every(t=>t.readyState==='ended')),{},{timeout:14000});
  assert(posts.filter(x=>x.op==='end').length>beforeBusyStop,'persistent capacity errors must still stop audio and request fenced end');busyReads=0;
  deny=true;await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await p.locator('dialog').waitFor({state:'detached'});assert(await p.evaluate(()=>streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))));
  await p.setViewportSize({width:390,height:844});const rect=await phone.boundingBox();assert(rect&&rect.x>=0&&rect.x+rect.width<=390);
  const refreshBeforeIdentity=await p.evaluate(()=>window.refreshes||0);for(const c of calls){c.recording_id='after-revocation';c.recording_state='ready';}deny=false;
  let otherTenantRequests=0;
  const countOtherTenant=request=>{if(request.url().includes('expected_tenant_id=other-tenant'))otherTenantRequests++;};
  p.on('request',countOtherTenant);
  await p.evaluate(()=>{tenantOperator.member={tenant_id:'other-tenant',telegram_id:12};document.dispatchEvent(new Event('tenant-profile'));});
  await p.waitForTimeout(250);assert.equal(otherTenantRequests,0,'stale profile must not authorize call polling for a different company');
  const scopedResponse=p.waitForResponse(r=>r.url().includes('expected_tenant_id=other-tenant'));
  await p.evaluate(()=>{window.tenantProfileSnapshot={member:{...tenantOperator.member,active:true},call_work_hours:{known:true,schedule:null}};document.dispatchEvent(new Event('tenant-profile'));});
  await scopedResponse;p.off('request',countOtherTenant);assert.equal(await p.evaluate(()=>window.refreshes||0),refreshBeforeIdentity,'revocation and company change discard pending recording refreshes');
  holdAnswer=true;
  const priorTones=await p.evaluate(()=>window.ringbackStarts);
  await phone.click();await p.getByRole('button',{name:'Позвонить',exact:true}).click();
  await p.waitForFunction(n=>window.ringbackStarts>n,priorTones);
  await p.getByRole('button',{name:'Завершить',exact:true}).click();
  await p.locator('.browser-call-panel').waitFor({state:'detached'});
  assert.equal(await p.evaluate(()=>window.ringbackLive),0,'canceling a ringing call stops all scheduled tones');
  const prefs=await context.newPage(), channel='00000000-0000-0000-0000-000000000001';
  const fixture=origin+'/call-preferences-fixture';
  await prefs.route(fixture,route=>route.fulfill({contentType:'text/html',body:'<!doctype html><button data-connect-calls="'+channel+'">Calls settings</button><script>window.tenantProfileSnapshot={member:{tenant_id:"tenant",telegram_id:11,role:"owner"}};window.tenantI18n={language:"en"}</script>'}));
  let companyEnabled=true,settingsWrites=0;
  await prefs.route('**/api/platform/browser-calls/preferences?*',r=>{
    const q=new URL(r.request().url()).searchParams;
    assert.equal(q.get('expected_tenant_id'),'tenant');assert.equal(q.get('expected_user_id'),'11');
    if(r.request().method()==='POST'){
      const value=r.request().postDataJSON();
      assert.deepEqual(value,{enabled:!companyEnabled});companyEnabled=value.enabled;settingsWrites++;
    }
    return r.fulfill({json:{result:{enabled:companyEnabled}}});
  });
  await prefs.route('**/api/platform/call-sources/'+channel+'?*',r=>{
    assert.equal(r.request().method(),'GET','the company switch never provisions/disconnects the source');
    return r.fulfill({json:{result:{state:'ready',phone:'994123456789',unified:true}}});
  });
  await prefs.goto(fixture);
  await prefs.addScriptTag({content:fs.readFileSync(path.join(docs,'tenant-call-sources.js'),'utf8')});
  await prefs.getByRole('button',{name:'Calls settings'}).click();
  await prefs.getByText('Calls are on',{exact:true}).waitFor();
  const pauseSwitch=prefs.getByRole('checkbox',{name:'Company-wide WhatsApp calls'});
  await pauseSwitch.uncheck();await prefs.getByText('Calls are off',{exact:true}).waitFor();
  await prefs.getByRole('button',{name:'Закрыть настройки звонков'}).click();
  await prefs.getByRole('button',{name:'Calls settings'}).click();
  await prefs.getByText('Calls are off',{exact:true}).waitFor();
  assert.equal(await pauseSwitch.isChecked(),false);
  await pauseSwitch.check();await prefs.getByText('Calls are on',{exact:true}).waitFor();
  assert.equal(settingsWrites,2);await prefs.close();
  console.log('PASS '+(managed?'WebSocket PCM':'WebRTC')+' browser call controls: customer phone placement, compact panel, one start, X, delayed microphone, unknown start, incoming reject/accept, confirmed auto-close, delayed recording and next-call isolation, admission errors, revocation, mobile');
 }finally{await browser.close();await new Promise(r=>server.close(r));}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
