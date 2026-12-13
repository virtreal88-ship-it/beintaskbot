/* Actual Chromium + streaming localhost HTTP. No providers or production data. */
const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs');
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const grantMs=15000,profile={success:true,member:{tenant_id:'synthetic-tenant',telegram_id:11,role:'owner',active:true,permissions:['dialogs']},capabilities:{modules:{dialogs:true}}};
const routes=Object.fromEntries(['A','B','C','D'].map((id,index)=>[id,{provider:'connect',lead_id:index+1,
  channel_id:'synthetic-source',conversation_id:id,customer_name:'Synthetic '+id,customer_kind:'contact',
  state:'human',can_send:true,controls_allowed:true,available_actions:[]}]));
const pageContent=id=>({success:true,result:{dialog:routes[id],messages:Array.from({length:10},(_,i)=>({
  id:id+'-'+i,external_id:'connect:'+id+'-'+i,source:'connect',direction:'outgoing',message_type:'text',
  body:'Synthetic conversation '+id+' '+i+' '+('test message '.repeat(28)),created_at:'2026-12-13T08:00:00Z'
})),next_before:id==='B'?'older-marker':null},cache_page:{field:'messages',hashes:Array.from({length:10},(_,i)=>id+'-hash-'+i),context:id+'-context',reuse_context:false,read_window_ms:grantMs}});
const gates=new Map(),requests=[];
function gate(key,status=200){
 let resolveStarted,resolveClosed;
 const item={status,started:new Promise(resolve=>{resolveStarted=resolve;}),closed:new Promise(resolve=>{resolveClosed=resolve;}),
   arrived:resolveStarted,finish:resolveClosed,sentFull:false,complete:null};
 gates.set(key,item);
 return item;
}
const json=(res,payload,status=200)=>{res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(payload));};
const server=http.createServer((req,res)=>{
 const url=new URL(req.url,'http://localhost'),resource=url.pathname;
 if(resource==='/app'){res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});return res.end(html);}
 if(resource==='/api/platform/me')return json(res,profile);
 if(resource==='/api/platform/ai/dialogs/history'||resource==='/api/platform/crm/chat/attachment'){
  const id=resource.endsWith('/attachment')?'attachment':url.searchParams.get('conversation_id');
  const key=id+(url.searchParams.has('before')?':before':'');
  requests.push({key,tenant:req.headers['x-tenant-id'],cache:req.headers['x-dialog-cache']});
  const item=gates.get(key);
  if(!item)return id==='attachment'?json(res,{success:true,attachment:true}):json(res,pageContent(id));
  const payload=item.status===403?{success:false,error:'Synthetic scope denial',scope_verified:true}:
    id==='attachment'?{success:true,attachment:true}:pageContent(id);
  const body=JSON.stringify(payload),cut=body.indexOf(':')+1;
  res.writeHead(item.status,{'Content-Type':'application/json','Cache-Control':'no-store'});
  res.write(body.slice(0,cut));
  res.on('close',()=>item.finish(!res.writableEnded));
  item.complete=()=>{if(!res.destroyed){item.sentFull=true;res.end(body.slice(cut));}};
  item.arrived();return;
 }
 if(resource==='/api/platform/ai/dialogs')return json(res,{success:true,result:{dialogs:Object.values(routes),channels:[],agents:[]}});
 return json(res,{success:true,result:{}});
});
async function before(promise,label){
 let timer;
 try{return await Promise.race([promise,new Promise((_r,reject)=>timer=setTimeout(()=>reject(Error(label)),4000))]);}
 finally{clearTimeout(timer);}
}
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  gates.clear();requests.length=0;
  const context=await browser.newContext({viewport:{width,height:895}}),page=await context.newPage(),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.goto('http://127.0.0.1:'+server.address().port+'/app');
  await page.evaluate(({profile,routes,grantMs})=>{
   document.querySelector('#view-dialogs').classList.add('active');
   window.tenantProfileSnapshot=profile;window.fixtureRoutes=routes;window.fixtureErrors=[];window.grants=[];
   document.addEventListener('tenant-operator-error',e=>fixtureErrors.push(e.detail.message));
   const leases=new Map();
   window.tenantDialogOnlineCache={peek:()=>({meta:null}),lookup:async()=>null,
    startCheck:()=>({owner:'synthetic',start:performance.now(),wall:Date.now()}),
    permission:key=>leases.get(key),remaining:lease=>lease?Math.max(0,grantMs-(performance.now()-lease.start)):0,
    grant(key,check){const receipt={...check,key};grants.push(receipt);leases.set(key,receipt);return receipt;},
    revoke:()=>leases.clear(),write:async()=>{},observeSources:async()=>{},saveWork:async()=>{},readWork:async()=>null};
  },{profile,routes,grantMs});
  for(const name of ['tenant-operator-i18n.js','tenant-request-coordinator.js','tenant-operator-dialogs.js'])await page.addScriptTag({path:path.join(docs,name)});
  const old=gate('A',403),oldHeaders=page.waitForResponse(res=>res.url().includes('conversation_id=A'));
  await page.evaluate(()=>{window.first=tenantOperator.openDialog(fixtureRoutes.A,true,'',{suppressRead:true});});
  await before(old.started,'A request never started');await oldHeaders;
  const b=gate('B');
  await page.evaluate(()=>{window.second=tenantOperator.openDialog(fixtureRoutes.B,true,'',{suppressRead:true});});
  await before(b.started,'B request never started');
  await page.evaluate(()=>{window.sameRoute=tenantOperator.openDialog(fixtureRoutes.B,true,'',{suppressRead:true});});
  assert.equal(await before(old.closed,'obsolete A response did not disconnect before its body finished'),true);
  assert(!old.sentFull,'old HTTP response was not allowed to complete');
  await page.waitForTimeout(50);
  assert.equal(requests.filter(request=>request.key==='B').length,1,'identical B reads share exactly the selected lifetime');
  b.complete();assert.equal(await page.evaluate(()=>sameRoute),true);
  await page.locator('#chatRows').getByText(/Synthetic conversation B 0/).first().waitFor();
  assert.equal(await page.evaluate(()=>first),false);assert.equal(await page.evaluate(()=>second),false);
  assert.equal(await page.evaluate(()=>grants.length),1,'one shared response grants one authorized receipt');
  assert.equal(await page.evaluate(()=>tenantOperator.member.tenant_id),profile.member.tenant_id,'aborted denial cannot invalidate B identity');
  assert.deepEqual(await page.evaluate(()=>fixtureErrors),[]);
  assert.equal(requests.find(request=>request.key==='B').tenant,profile.member.tenant_id);
  assert.equal(requests.find(request=>request.key==='B').cache,'1');

  await page.locator('#chatText').fill('Synthetic unsent draft '+width);
  const refresh=gate('B');
  await page.evaluate(()=>{window.sameChatRefresh=tenantOperator.openDialog(fixtureRoutes.B,true,'',{suppressRead:true});});
  await before(refresh.started,'selected B refresh did not start');refresh.complete();
  assert.equal(await page.evaluate(()=>sameChatRefresh),true);
  assert.equal(await page.locator('#chatText').inputValue(),'Synthetic unsent draft '+width);
  assert.equal(await page.locator('#chatRows').getByText(/Synthetic conversation B 0/).count(),1);

  const earlier=gate('B:before'),attachment=gate('attachment');
  await page.evaluate(()=>{
   document.querySelector('#operatorEarlier').onclick();
   window.attachment=fetch('/api/platform/crm/chat/attachment?synthetic=1').then(r=>r.json());
  });
  await before(earlier.started,'earlier page did not start');await before(attachment.started,'attachment did not start');
  await page.evaluate(()=>tenantOperator.closeDialog(false,true));
  assert.equal(await before(earlier.closed,'closing B did not cancel its obsolete history page'),true);
  attachment.complete();assert.equal(await page.evaluate(async()=> (await window.attachment).attachment),true,'separate attachment request was left alone');
  assert.deepEqual(await page.evaluate(()=>fixtureErrors),[]);
  assert.deepEqual(errors,[]);
  await context.close();
  console.log('PASS '+width+': partial A and older B aborted at HTTP, one B request/receipt, no stale denial, draft and attachment intact');
 }}finally{await browser.close();server.close();}
})().catch(error=>{console.error(error);process.exitCode=1;server.close();});
