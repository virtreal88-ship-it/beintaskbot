/* Real shipped scripts/bundle with synthetic HTTP only: no accounts, providers or production writes. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {JSDOM,VirtualConsole}=require('jsdom');
const root=path.join(__dirname,'..');
const read=(name,ref)=>ref?execFileSync('git',['show',`${ref}:beintaskbot-main/${name}`],{cwd:root,encoding:'utf8'}):fs.readFileSync(path.join(root,name),'utf8');
const tick=async()=>{for(let i=0;i<12;i++)await new Promise(r=>setImmediate(r));await new Promise(r=>setTimeout(r,70));};
const until=async(predicate,label)=>{const deadline=Date.now()+5000;while(!predicate()){assert.ok(Date.now()<deadline,'Timed out waiting for '+label);await tick();}};
const owner={success:true,platform_provider_admin:true,member:{tenant_id:'tenant-a',telegram_id:11,role:'owner',active:true,permissions:['linear']},capabilities:{modules:{dialogs:true,linear:true,settings:true,integrations:true}},integrations:[],companies:[],members:[],account:{first_name:'Synthetic A'}};
function fixture({view='dialogs',profile=owner,ref,core=false,workspace=false,hold=()=>false,reactDelay=0}={}){
 const errors=[],console=new VirtualConsole();console.on('jsdomError',e=>{if(e.type!=='css parsing')errors.push(e);});
 const dom=new JSDOM(read('docs/tenant-app.html',ref),{url:`https://fixture.test/app?view=${view}`,runScripts:'outside-only',pretendToBeVisual:true,virtualConsole:console});
 const w=dom.window,requests=[];let current=profile,clock=1000;
 w.document.body.dataset.appUi='fixture';w.document.querySelectorAll('.view').forEach(n=>n.classList.toggle('active',n.id==='view-'+view));
 w.Headers=Headers;w.Response=Response;w.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
 w.ResizeObserver=class{observe(){}unobserve(){}disconnect(){}};w.scrollTo=()=>{};w.HTMLElement.prototype.scrollIntoView=()=>{};w.Date.now=()=>clock;
 w.tenantI18n={language:'en',t:k=>k,source:t=>t};w.confirm=()=>false;w.alert=message=>errors.push(new Error(message));
 const result=url=>url==='/api/platform/me'?current:url.includes('/news?')?{tenant_id:current.member.tenant_id,user_id:current.member.telegram_id,news:[{id:'synthetic-news',title:'Synthetic '+current.member.tenant_id,status:'pending',summary:'Fixture',project_name:'Fixture'}]}:url.includes('/integrations/whatsapp?')?{result:{channels:[]}}:url.includes('beinsystems-operator')?{integration:{status:'connected',connected:true,connected_login:'verified@example.test'}}:url.includes('beinsystems')?{integration:{}}:url.includes('linear/settings')?{members:[],settings:{},status:'not_connected'}:url.includes('/companies')?{companies:[]}:url.includes('/news/telegram')?{chat_id:'@synthetic',timezone:'Asia/Baku',start:'09:00',end:'18:00',interval_minutes:30}:{};
 w.fetch=(url,options={})=>new Promise(resolve=>{const request={url:String(url),options,reply:(data=result(String(url)),status=200)=>resolve(new Response(JSON.stringify({success:status<400,...data}),{status,headers:{'Content-Type':'application/json'}}))};requests.push(request);if(!hold(request))request.reply();});
 const run=name=>w.eval(read('docs/'+name,ref));run('tenant-request-coordinator.js');if(!ref)run('tenant-view-demand.js');
 for(const name of ['tenant-linear-rules.js','tenant-shared-integration-settings.js','tenant-linear-settings.js','tenant-news.js','tenant-news-ai-settings.js','tenant-news-telegram-settings.js','tenant-chat-ai-settings.js','tenant-beinsystems-operator-settings.js'])run(name);
 if(workspace)run('tenant-workspace.js');
 if(core)w.eval([...w.document.scripts].find(s=>s.textContent.includes('const savedView=sessionStorage')).textContent);
 if(reactDelay){const nativeTimeout=w.setTimeout.bind(w);w.setTimeout=(callback,delay,...args)=>nativeTimeout(callback,delay===0?reactDelay:delay,...args);}
 run('tenant-chakra-ui.js');
 const emit=(type,detail)=>w.document.dispatchEvent(new w.CustomEvent(type,{detail}));
 const show=view=>{if(core)w.tenantAppNavigate(view,true);else{w.document.querySelectorAll('.view').forEach(n=>n.classList.toggle('active',n.id==='view-'+view));emit('tenant-view',{view});}};
 return {w,requests,errors,emit,show,resumeReact:()=>{reactDelay=0;},advance:ms=>clock+=ms,profile:data=>{current=data;emit('tenant-profile',data);},nonProfile:()=>requests.filter(r=>r.url!=='/api/platform/me'),close:()=>{w.close();assert.deepEqual(errors,[]);}};
}
async function measurement(ref){const b=fixture({ref});try{await tick();await tick();const urls=b.nonProfile().map(r=>r.url);assert.equal(urls.length,ref?12:0);console.log(JSON.stringify({ref:ref||'working-tree',hiddenDataGets:urls.length,urls}));}finally{b.close();}}
async function profileShape(){
 const b=fixture({profile:{...owner,integrations:{}}});try{await tick();assert.equal(b.nonProfile().length,0);assert.equal(b.w.document.getElementById('tnNav').hidden,false);}finally{b.close();}
 console.log('PASS profile compatibility: legacy object-shaped integration summary does not break authorization');
}
async function delayedBootstrap(){
 const b=fixture({core:true,hold:r=>r.url==='/api/platform/me'});try{
  await tick();assert.equal(b.requests.length,1);assert.equal(b.w.document.getElementById('tnNav').hidden,true);
  b.requests[0].reply();await tick();assert.equal(b.w.document.getElementById('tnNav').hidden,false);
  assert.equal(b.nonProfile().length,0,'menu is available immediately after authorization without hidden data dependencies');
  b.w.eval(read('docs/tenant-push.js'));await tick();assert.ok(b.requests.some(r=>r.url.endsWith('/push/devices')),'background Push setup is not gated on Settings');
 }finally{b.close();}
 console.log('PASS delayed /me: one shared authorization request, News menu needs no secondary read; Push remains eager');
}
async function navigation(){
 for(const view of ['news','integrations','settings']){
  const b=fixture({view,core:true,workspace:true});try{
   await tick();await tick();const resolvedView=view==='settings'?'profile':view;assert.ok(b.w.document.getElementById('view-'+resolvedView).classList.contains('active'),`direct ${view} resolves to ${resolvedView}`);
   if(view==='news')assert.match(b.w.document.getElementById('tnRows').textContent,/Synthetic tenant-a/);
   if(view==='integrations')assert.ok(b.requests.some(r=>r.url.endsWith('/integrations/connect')));
   if(view==='settings')assert.ok(!b.requests.some(r=>r.url.endsWith('/integrations/connect/diagnostics')),'legacy Settings URL resolves to Profile without eagerly loading Connect diagnostics');
   const before=b.nonProfile().length;b.show('dialogs');b.w.history.back();await tick();assert.ok(b.w.document.getElementById('view-'+resolvedView).classList.contains('active'),'real back restores view');
   assert.equal(b.nonProfile().length,before,'warm back reuses rendered data');
   b.w.history.forward();await tick();assert.ok(b.w.document.getElementById('view-dialogs').classList.contains('active'),'real forward');
  }finally{b.close();}
 }
 const b=fixture({core:true});try{await tick();assert.equal(b.w.document.getElementById('tnNav').hidden,false,'menu uses existing binding, without reading news');
  b.w.document.getElementById('tnNav').click();await tick();assert.equal(b.w.location.search,'?view=news');assert.match(b.w.document.getElementById('tnRows').textContent,/Synthetic/);
  const count=b.requests.length;b.show('dialogs');b.show('news');await tick();assert.equal(b.requests.length,count,'warm news reuses data');
  b.show('dialogs');b.advance(30001);b.show('news');await tick();assert.equal(b.requests.length,count+2,'expired news visit reloads');
  for(const id of ['tnClose','tnCancel']){b.w.document.getElementById('tnCreate').click();assert.ok(b.w.document.getElementById('tnModal').classList.contains('show'));b.w.document.getElementById(id).click();assert.ok(!b.w.document.getElementById('tnModal').classList.contains('show'));}
  b.w.document.getElementById('tnRefresh').click();await tick();assert.equal(b.requests.length,count+4,'explicit refresh bypasses retention');
  assert.ok(b.requests.every(r=>(r.options.method||'GET')==='GET'));
 }finally{b.close();}
 console.log('PASS direct links, actual back/forward, menu, warm/expired visits, explicit refresh, News Close/Cancel');
}
async function integrations(){
 const b=fixture({workspace:true});try{
  await tick();const host=b.w.document.createElement('div');host.id='fixture-host';b.w.document.body.append(host);
  const open=provider=>b.emit('tenant-integration-panel',{provider,hostId:host.id,open:true});
  open('telegram');await tick();assert.ok(host.querySelector('#tnChannelPanel'));assert.equal(b.nonProfile().length,1);
  b.w.document.getElementById('tnChannelAddress').value='unsaved';b.emit('tenant-integration-panel',{open:false});assert.equal(host.children.length,0);
  open('telegram');await tick();assert.equal(b.nonProfile().length,1);assert.equal(b.w.document.getElementById('tnChannelAddress').value,'unsaved');
  open('openai');await tick();assert.ok(host.querySelector('#tcAiPanel'));assert.ok(host.querySelector('#tnAiPanel'));assert.equal(b.nonProfile().length,3);
  open('linear');await tick();assert.ok(host.querySelector('#tenantLinearPanel'));assert.equal(b.nonProfile().length,3,'Linear catalog remains explicit');
  b.w.document.getElementById('tlLoad').click();await tick();assert.equal(b.nonProfile().length,5,'explicit Linear load reads provider config and scoped employee controls');assert.equal(b.nonProfile().filter(r=>r.url==='/api/platform/members').length,1,'employee controls are read once and only on explicit load');
  b.emit('tenant-integration-panel',{open:false});assert.ok(b.requests.every(r=>(r.options.method||'GET')==='GET'),'opening/closing never saves, probes or sends');
  // Delayed placement cannot run after Close, even when the host appears later.
  b.emit('tenant-integration-panel',{provider:'telegram',hostId:'late-host',open:true});b.emit('tenant-integration-panel',{open:false});
  const late=b.w.document.createElement('div');late.id='late-host';b.w.document.body.append(late);await tick();assert.equal(late.children.length,0);
 }finally{b.close();}
 console.log('PASS legacy integration panels, warm form retention, explicit Linear load, Close/cancelled placement');
}
async function marketplaceModal(){
 const b=fixture({view:'integrations',core:true,workspace:true});try{
  await tick();await tick();
  let card=[...b.w.document.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='OpenAI');
  while(card&&!card.querySelector('button'))card=card.parentElement;
  assert.ok(card);card.querySelector('button').click();await tick();
  const dialog=[...b.w.document.querySelectorAll('[role="dialog"]')].find(n=>n.textContent.includes('OpenAI'));assert.ok(dialog);
  const settings=[...dialog.querySelectorAll('[role="tab"]')].find(n=>n.textContent==='Settings');assert.ok(settings);
  settings.click();await tick();await tick();assert.ok(b.w.document.querySelector('#integrationSettingsHost #tcAiPanel'));
  const before=b.requests.length;
  const close=[...dialog.querySelectorAll('button')].find(n=>n.textContent==='Close');assert.ok(close);close.click();await tick();
  assert.equal(b.w.document.querySelector('#integrationSettingsRepository #tcAiPanel')?.hidden,true);
  assert.equal(b.requests.length,before);
  card.querySelector('button').click();await tick();
  [...b.w.document.querySelectorAll('[role="tab"]')].find(n=>n.textContent==='Settings').click();await tick();
  assert.ok(b.w.document.querySelector('#integrationSettingsHost #tcAiPanel'),'real modal can reopen retained panels');
  b.emit('tenant-auth-invalid');await tick();assert.equal(b.w.document.getElementById('tcAiPanel'),null,'cleanup cannot resurrect an auth-reset panel');
  assert.ok(b.requests.every(r=>(r.options.method||'GET')==='GET'));
 }finally{b.close();}
 console.log('PASS real React marketplace modal: Settings mounts legacy panels, Close restores them without writes');
}
async function marketplaceRemembered(){
 const b=fixture({view:'integrations',core:true,workspace:true});const d=b.w.document;try{
  await until(()=>d.querySelector('#chakra-integrations-root button'),'catalog');
  const title=[...d.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='OpenAI');
  let card=title;while(card&&!card.querySelector('button'))card=card.parentElement;
  const dialog=()=>d.querySelector('#integrationMarketplaceDialog[data-state="open"]');
  const settings=()=>[...(dialog()?.querySelectorAll('[role="tab"]')||[])].find(n=>n.textContent==='Settings');
  const open=async()=>{card.querySelector('button').click();await until(settings,'OpenAI card');settings().click();await until(()=>dialog()?.querySelector('#tcAiKey'),'settings panel');};
  const draft=()=>{const key=dialog().querySelector('#tcAiKey');key.value='synthetic-transient-key';return key;};
  await open();
  const tabKey=draft();
  [...dialog().querySelectorAll('[role="tab"]')].find(n=>n.textContent==='Connection').click();await until(()=>!dialog()?.querySelector('#tcAiKey'),'detached Settings panel');
  assert.equal(tabKey.value,'','switching card tabs does not retain a secret in the repository');
  settings().click();await until(()=>dialog()?.querySelector('#tcAiKey'),'same Settings panel reopened');
  const hiddenKey=draft();let hidden=false;Object.defineProperty(d,'hidden',{configurable:true,get:()=>hidden});
  hidden=true;b.emit('visibilitychange');
  assert.equal(hiddenKey.value,'','hidden browser tab scrubs the credential synchronously');
  assert.ok(d.documentElement.hasAttribute('data-tenant-panels-pending'),'authorization curtain remains in place while away');
  hidden=false;b.emit('visibilitychange');
  await until(()=>!d.documentElement.hasAttribute('data-tenant-panels-pending')&&dialog()?.querySelector('#tcAiKey'),'same card restored after clean reauthorization');
  assert.equal(dialog().querySelector('#tcAiKey').value,'');
  assert.equal(settings().getAttribute('aria-selected'),'true');
  const navKey=draft();b.show('dialogs');await until(()=>!dialog(),'modal closed outside Integrations');
  assert.equal(navKey.value,'','app navigation scrubs the credential');
  b.advance(30001);b.show('integrations');await until(()=>dialog()?.querySelector('#tcAiKey'),'return to same card after view TTL');
  assert.equal(settings().getAttribute('aria-selected'),'true');
  [...dialog().querySelectorAll('button')].find(n=>n.textContent==='Close').click();await until(()=>!dialog(),'explicit Close');
  b.show('dialogs');b.show('integrations');await tick();assert.equal(dialog(),null,'explicit Close forgets selection');
  const currentTitle=[...d.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='OpenAI');
  card=currentTitle;while(card&&!card.querySelector('button'))card=card.parentElement;
  await open();const downgradeKey=draft();
  b.profile({...owner,member:{...owner.member,role:'admin'}});
  await until(()=>!dialog(),'role change forgets the selection');
  assert.equal(downgradeKey.value,'');
  b.profile(owner);await tick();assert.equal(dialog(),null,'a later role restoration does not reopen the old card');
  const nextTitle=[...d.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='OpenAI');
  card=nextTitle;while(card&&!card.querySelector('button'))card=card.parentElement;
  await open();const logoutKey=draft();
  b.emit('tenant-auth-invalid');await until(()=>!dialog(),'logout closes card');
  assert.equal(logoutKey.value,'');b.profile(owner);await tick();assert.equal(dialog(),null,'new authentication never restores the old card');
  assert.ok(b.requests.every(r=>(r.options.method||'GET')==='GET'),'card restoration is read-only');
 }finally{b.close();}
 console.log('PASS marketplace card retention: browser tab, app navigation/TTL, credential clearing, explicit Close, role change, logout');
}
async function tiktokPairingSurvivesProfileRefresh(){
 const profile={...owner,capabilities:{...owner.capabilities,tiktok_gateway:true}};
 const b=fixture({view:'integrations',core:true,workspace:true,profile});
 const d=b.w.document, calls=[];
 let pairing=null;
 b.w.tenantTikTokDialogs={api:async(member,params,body)=>{
  const action=body?.action||'read';
  calls.push({action,card:params.card});
  if(action==='connect')pairing=params.card;
  if(action==='close'&&pairing===params.card)pairing=null;
  return pairing===params.card
   ? {state:'pairing',qr:'dGVzdA==',qr_remaining_ms:55000}
   : {state:pairing?'pairing_elsewhere':'disconnected'};
 }};
 const panel=()=>d.querySelector('[data-tiktok-connection]');
 const closes=()=>calls.filter(call=>call.action==='close');
 async function open(){
  await until(()=>d.querySelector('#chakra-integrations-root button'),'catalog');
  let card=[...d.querySelectorAll('#chakra-integrations-root *')].find(n=>!n.childElementCount&&n.textContent==='TikTok');
  while(card&&!card.querySelector('button'))card=card.parentElement;
  card.querySelector('button').click();
  await until(()=>panel()?.querySelector('button'),'TikTok connect button');
  panel().querySelector('button').click();
  await until(()=>panel()?.querySelector('[role="timer"]'),'active QR');
  return pairing;
 }
 try {
  const first=await open();
  const fresh={...profile,member:{...profile.member,updated_at:'updated'}};
  b.profile(fresh);await tick();
  assert.equal(closes().length,0,'background profile refresh cancelled the QR');
  b.emit('tenant-auth-pending');
  assert.ok(d.documentElement.hasAttribute('data-tenant-panels-pending'));
  b.profile(fresh);await tick();
  assert.equal(closes().length,0,'same-owner reauthorization cancelled the QR');
  assert.ok(panel().querySelector('[role="timer"]'));
  assert.ok(calls.every(call=>call.card===first),'the same card must own the attempt throughout');
  [...d.querySelectorAll('#integrationMarketplaceDialog button')].find(n=>n.textContent==='Close').click();
  await until(()=>closes().length===1,'explicit close cancels the attempt');
  const second=await open();
  assert.notEqual(second,first);
  b.profile({...profile,capabilities:{...profile.capabilities,tiktok_gateway:false}});
  await until(()=>!panel()&&closes().length===2,'revoking access releases the second attempt');
  assert.deepEqual(closes().map(call=>call.card),[first,second]);
 }finally{b.close();}
 console.log('PASS TikTok QR survives refresh and reauthorization, explicit close and permission revocation cancel it');
}
async function operatorCredentialsNeverRetained(){
 const profile={...owner,integrations:[{provider:'beinsystems_operator',status:'connected',updated_at:'old-status'}]};
 let holdAuth=false;
 const b=fixture({view:'integrations',profile,core:true,workspace:true,hold:r=>holdAuth&&r.url==='/api/platform/me'});const d=b.w.document;try{
  await until(()=>d.querySelector('#chakra-integrations-root button'),'Operator catalog');
  let card=[...d.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='BeinSystems Operator');
  while(card&&!card.querySelector('button'))card=card.parentElement;
  card.querySelector('button').click();
  const dialog=()=>d.querySelector('#integrationMarketplaceDialog[data-state="open"]');
  const form=()=>dialog()?.querySelector('[data-operator-auth-form]');
  const draft=()=>{
   const auth=form(),login=auth.querySelector('[data-operator-login]'),password=auth.querySelector('[data-operator-password]'),eye=auth.querySelector('[data-show-password]');
   login.value='synthetic-draft@example.test';password.value='synthetic-draft-password';
   password.dispatchEvent(new b.w.Event('input',{bubbles:true}));
   eye.click();assert.equal(password.type,'text');assert.equal(eye.getAttribute('aria-pressed'),'true');
   return {auth,login,password,eye};
  };
  const assertCleared=({login,password,eye})=>{
   assert.equal(login.value,'');assert.equal(password.value,'');assert.equal(password.type,'password');
   assert.equal(eye.getAttribute('aria-pressed'),'false');assert.equal(eye.getAttribute('aria-label'),'Показать пароль');
   assert.equal(eye.querySelector('[data-eye-slash]').getAttribute('opacity'),'0');
  };
  await until(form,'actual Operator credential panel');
  assert.equal(dialog().querySelector('[data-connected-login]').textContent,'verified@example.test');
  const profileReadCount=()=>b.requests.filter(r=>r.url==='/api/platform/me').length;
  const browserDraft=draft(),before=profileReadCount();holdAuth=true;b.w.dispatchEvent(new b.w.Event('focus'));
  assertCleared(browserDraft);assert.ok(d.documentElement.hasAttribute('data-tenant-panels-pending'));
  await until(()=>profileReadCount()>before,'fresh authentication');
  const refreshed={...profile,integrations:[{...profile.integrations[0],updated_at:'changed-status'}]};
  holdAuth=false;b.requests.filter(r=>r.url==='/api/platform/me').at(-1).reply(refreshed);
  await until(()=>!d.documentElement.hasAttribute('data-tenant-panels-pending')&&form(),'same authorization returned');
  assert.equal(form(),browserDraft.auth,'dirty retained Operator form is not reset just to scrub credentials');
  assertCleared(browserDraft);
  assert.equal(dialog().querySelector('[data-connected-login]').textContent,'verified@example.test','saved identity label unaffected');
  const appDraft=draft();b.show('dialogs');assertCleared(appDraft);
  await until(()=>!dialog(),'left Integrations');
  b.show('integrations');await until(form,'Operator card restored automatically');
  assertCleared({login:form().querySelector('[data-operator-login]'),password:form().querySelector('[data-operator-password]'),eye:form().querySelector('[data-show-password]')});
  const closedDraft=draft();[...dialog().querySelectorAll('button')].find(n=>n.textContent==='Close').click();assertCleared(closedDraft);
  await until(()=>!dialog(),'Operator card explicitly closed');
  assert.deepEqual(b.requests.filter(r=>r.options.method&&r.options.method!=='GET'&&r.url!=='/api/platform/operator/employee-users').map(r=>[r.options.method,r.url]),[],'return does not submit the Operator login; employee directory lookup is read-only');
 }finally{b.close();}
 console.log('PASS revealed Operator login/password scrub on dirty reauthorization, app return and explicit close');
}
async function nativeWhatsAppReturn(){
 let holdAuth=false;
 const b=fixture({view:'integrations',core:true,workspace:true,hold:r=>holdAuth&&r.url==='/api/platform/me'});const d=b.w.document;try{
  await until(()=>d.querySelector('#chakra-integrations-root button'),'WhatsApp catalog');
  let card=[...d.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='Ватсапп');
  while(card&&!card.querySelector('button'))card=card.parentElement;
  card.querySelector('button').click();
  const dialog=()=>d.querySelector('#integrationMarketplaceDialog[data-state="open"]');
  const openPair=()=>[...(dialog()?.querySelectorAll('button')||[])].find(n=>n.textContent==='Подключить номер');
  await until(openPair,'native WhatsApp controls');
  const oldPanel=dialog().querySelector('[data-whatsapp-integration]');openPair().click();
  const phone=()=>dialog()?.querySelector('input[aria-label="Номер WhatsApp"]');
  const name=()=>dialog()?.querySelector('input[aria-label="Название источника"]');
  await until(phone,'native pairing form');
  const fill=(input,value)=>{Object.getOwnPropertyDescriptor(b.w.HTMLInputElement.prototype,'value').set.call(input,value);input.dispatchEvent(new b.w.Event('input',{bubbles:true}));};
  fill(phone(),'+19990000001');fill(name(),'Synthetic unsaved source');
  await until(()=>[...dialog().querySelectorAll('button')].some(n=>n.textContent==='Сгенерировать QR'&&!n.disabled),'dirty native pairing form');
  const profileReadCount=()=>b.requests.filter(r=>r.url==='/api/platform/me').length,before=profileReadCount();
  holdAuth=true;b.w.dispatchEvent(new b.w.Event('focus'));
  assert.ok(d.documentElement.hasAttribute('data-tenant-panels-pending'));
  await until(()=>!phone(),'pending reauthorization hides native pairing draft');
  await until(()=>profileReadCount()>before,'native authorization verification');
  holdAuth=false;b.requests.filter(r=>r.url==='/api/platform/me').at(-1).reply(owner);
  await until(()=>!d.documentElement.hasAttribute('data-tenant-panels-pending')&&openPair(),'same card returns with usable clean controls');
  assert.notEqual(dialog().querySelector('[data-whatsapp-integration]'),oldPanel,'the native provider restarts in the verified scope');
  openPair().click();await until(phone,'new pairing form opened');
  assert.equal(phone().value,'');assert.equal(name().value,'');
  assert.equal(dialog().querySelector('img[alt="QR подключения WhatsApp"]'),null);
  assert.ok(b.requests.every(r=>(r.options.method||'GET')==='GET'),'return never generates or starts pairing');
 }finally{b.close();}
 console.log('PASS native WhatsApp reauthorization restores same card without pairing draft or writes');
}
async function dirtyReauthorization(){
 let holdAuth=false;
 const b=fixture({view:'integrations',core:true,workspace:true,profile:{...owner,integrations:[{provider:'connect',updated_at:'old-status'}]},hold:r=>holdAuth&&r.url==='/api/platform/me'});try{
  await tick();await tick();
  let card=[...b.w.document.querySelectorAll('#chakra-integrations-root *')].find(n=>n.childElementCount===0&&n.textContent==='OpenAI');
  while(card&&!card.querySelector('button'))card=card.parentElement;
  card.querySelector('button').click();await tick();
  const tab=[...b.w.document.querySelectorAll('#integrationMarketplaceDialog [role="tab"]')].find(n=>n.textContent==='Settings');tab.click();await tick();await tick();
  const key=b.w.document.getElementById('tcAiKey');key.value='synthetic-unsaved-key';key.dispatchEvent(new b.w.Event('input',{bubbles:true}));
  const fresh={...owner,member:{...owner.member,display_name:'Changed display label'},integrations:[{provider:'connect',updated_at:'new-status'}],capabilities:{...owner.capabilities,deal_board:[{name:'Renamed pipeline'}]}};
  b.profile(fresh);await tick();assert.equal(b.w.document.getElementById('tcAiKey'),key,'background freshness retains edited node');assert.equal(key.value,'synthetic-unsaved-key');
  holdAuth=true;b.w.dispatchEvent(new b.w.Event('focus'));await tick();
  assert.ok(b.w.document.documentElement.hasAttribute('data-tenant-panels-pending'));
  assert.ok(b.w.document.getElementById('integrationMarketplaceDialog').hasAttribute('inert'));
  const before=b.requests.length;b.w.document.getElementById('tcAiSave').click();await tick();assert.equal(b.requests.length,before,'auth-pending blocks even programmatic DOM click dispatch');
  b.requests.filter(r=>r.url==='/api/platform/me').at(-1).reply(fresh);await tick();await tick();
  assert.equal(b.w.document.getElementById('tcAiKey'),key);assert.equal(key.value,'','reauthorization clears credential but keeps the card');assert.ok(b.w.document.querySelector('#integrationSettingsHost #tnAiPanel'),'clean sibling returns to retained portal');assert.ok(!b.w.document.documentElement.hasAttribute('data-tenant-panels-pending'));
  [...b.w.document.querySelectorAll('#integrationMarketplaceDialog button')].find(n=>n.textContent==='Close').click();await tick();
  b.advance(30001);card.querySelector('button').click();await tick();
  [...b.w.document.querySelectorAll('#integrationMarketplaceDialog [role="tab"]')].find(n=>n.textContent==='Settings').click();await tick();
  assert.equal(b.w.document.getElementById('tcAiKey'),key,'TTL does not discard dirty modal');assert.equal(key.value,'','explicit reopening never restores a credential');
  b.w.dispatchEvent(new b.w.Event('focus'));await tick();b.requests.filter(r=>r.url==='/api/platform/me').at(-1).reply({},401);await tick();
  assert.equal(b.w.document.getElementById('tcAiKey'),null,'failed reauthorization destroys dirty retained state');
 }finally{b.close();}
 const news=fixture({view:'news',core:true});try{
  await tick();news.w.document.getElementById('tnCreate').click();const title=news.w.document.getElementById('tnTitle');title.value='Unsaved news';title.dispatchEvent(new news.w.Event('input',{bubbles:true}));
  news.emit('tenant-auth-pending');assert.ok(news.w.document.getElementById('tnModal').hasAttribute('inert'));
  news.profile({...owner,member:{...owner.member,display_name:'New name'}});await tick();assert.equal(news.w.document.getElementById('tnTitle'),title);assert.equal(title.value,'Unsaved news');
  news.w.document.getElementById('tnCancel').click();const reads=news.requests.length;news.show('dialogs');news.advance(30001);news.show('news');await tick();assert.equal(news.requests.length,reads+2,'cancelled draft does not disable News refresh');
  news.w.document.getElementById('tnCreate').click();
  news.profile({...owner,member:{...owner.member,telegram_id:22}});assert.equal(news.w.document.getElementById('tnTitle'),null,'user change destroys editor');await tick();
 }finally{news.close();}
 const loading=fixture({hold:r=>r.url.endsWith('/news/telegram/settings')});try{
  await tick();loading.emit('tenant-integration-panel',{provider:'telegram',open:true});const old=loading.requests.at(-1);
  loading.emit('tenant-auth-pending');old.reply({chat_id:'OLD PENDING VALUE'});await tick();assert.ok(loading.w.document.documentElement.hasAttribute('data-tenant-panels-pending'));
  loading.profile(owner);await tick();const replacement=loading.requests.at(-1);assert.notEqual(replacement,old,'interrupted clean initial load restarts');replacement.reply({chat_id:'FRESH VALUE'});await tick();assert.equal(loading.w.document.getElementById('tnChannelAddress').value,'FRESH VALUE');
 }finally{loading.close();}
 console.log('PASS dirty forms: background freshness, same-user reauth, portal/News conceal, blocked actions, TTL retention, failed/changed auth reset, initial-load restart');
}
async function isolation(){
 const b=fixture({hold:r=>r.url.includes('/news?')||r.url.endsWith('/news/telegram/settings')});try{
  await tick();b.show('news');await tick();const old=b.requests.find(r=>r.url.includes('/news?'));
  b.emit('tenant-integration-panel',{provider:'telegram',open:true});const channel=b.requests.at(-1);
  const next={...owner,member:{...owner.member,tenant_id:'tenant-b',telegram_id:22}};b.profile(next);await tick();
  old.reply({tenant_id:'tenant-a',user_id:11,news:[{id:'old',title:'OLD TENANT'}]});channel.reply({chat_id:'OLD CHANNEL'});await tick();
  assert.doesNotMatch(b.w.document.body.textContent,/OLD TENANT|OLD CHANNEL/);
  b.emit('tenant-auth-invalid');assert.equal(b.w.document.getElementById('tnRows').textContent.includes('Synthetic'),false);assert.equal(b.w.document.getElementById('tnChannelPanel'),null);
  const count=b.requests.length;b.show('news');b.emit('tenant-integration-panel',{provider:'telegram',open:true});await tick();assert.equal(b.requests.length,count,'logout cannot reactivate retained data');
 }finally{b.close();}
 for(const allowed of [false,true]){
  const worker={...owner,member:{...owner.member,role:'worker'},integrations:[{provider:'linear',status:'not_connected',metadata:{settings:{members:{11:{can_review_news:allowed}}}}}]};
  const b=fixture({profile:worker,core:true});try{await tick();assert.equal(b.w.document.getElementById('tnNav').hidden,false,'Published news is shared with active employees');assert.equal(b.nonProfile().length,0);b.show('news');await tick();assert.match(b.w.document.getElementById('tnRows').textContent,/Synthetic/);assert.equal(b.w.document.getElementById('tnCreate').hidden,!allowed);b.profile({...worker,integrations:[]});await tick();assert.equal(b.w.document.getElementById('tnNav').hidden,false);assert.equal(b.w.document.getElementById('tnCreate').hidden,true);assert.equal(b.w.document.getElementById('tnStatus').hidden,true);assert.equal(b.w.document.querySelector('[data-edit],[data-reject]'),null);assert.ok(b.requests.some(r=>r.url.includes('feed=published')));}finally{b.close();}
 }
  const focus=fixture({view:'integrations',core:true,reactDelay:150});try{await until(()=>focus.nonProfile().length>=5&&focus.w.document.querySelector('#chakra-integrations-root input'),'integration form after asynchronous React commit');const before=focus.nonProfile().length;assert.ok(before>=5);for(const path of ['/api/platform/connect/access','/api/platform/integrations/connect','/api/platform/integrations/connect/diagnostics','/api/platform/linear/settings','/api/platform/chat/ai/settings'])assert.ok(focus.nonProfile().some(r=>r.url===path),'permitted Integrations view loads '+path);const search=focus.w.document.querySelector('#chakra-integrations-root input');focus.resumeReact();search.value='OpenAI';search.dispatchEvent(new focus.w.Event('input',{bubbles:true}));focus.w.dispatchEvent(new focus.w.Event('focus'));await until(()=>focus.nonProfile().length>=before+5,'same-scope integration refresh');assert.equal(focus.nonProfile().length,before+5,'same-scope reauthorization reloads visible integration status');focus.profile({...owner,member:{...owner.member,tenant_id:'tenant-b'},account:{first_name:'Synthetic B'}});await tick();assert.ok(!focus.w.document.body.textContent.includes('Synthetic A'));}finally{focus.close();}
 console.log('PASS tenant/user switch, delayed responses, logout, common news visibility with independent reviewer revocation, same-scope focus');
}
(async()=>{const index=process.argv.indexOf('--baseline-ref');if(index>=0)return measurement(process.argv[index+1]);await tiktokPairingSurvivesProfileRefresh();await measurement();await profileShape();await delayedBootstrap();await navigation();await integrations();await marketplaceModal();await marketplaceRemembered();await operatorCredentialsNeverRetained();await nativeWhatsAppReturn();await dirtyReauthorization();await isolation();})().catch(e=>{console.error(e);process.exitCode=1;});
