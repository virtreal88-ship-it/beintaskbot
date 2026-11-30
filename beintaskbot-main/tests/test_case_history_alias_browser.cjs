/* Actual app renderer, synthetic authorized route bindings, real Chromium. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {docs,assets,appHtml,installNotificationCaseFixture}=require('./notification_case_targets_fixture.cjs');
function installAliasFixture(mode){
 const f=window.notificationCaseFixture,base=window.fetch;
 f.historyCalls=[];f.casePages=[];f.historyMode=mode;
 window.fetch=async(input,options={})=>{
  const url=new URL(String(input),location);
  if(url.pathname.endsWith('/dialogs/history')){f.historyCalls.push(String(url));throw Error('Unbounded history must never be requested');}
  const response=await base(input,options);
  if(!url.pathname.startsWith('/api/platform/ai/support-tickets/')||!response.ok)return response;
  const data=await response.json();if(!data.result?.ticket)return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
  const before=url.searchParams.get('before');
  f.casePages.push({path:url.pathname,before,period:url.searchParams.get('card_history'),compact:url.searchParams.get('compact_card')});
  if(before&&mode==='rejected')return new Response(JSON.stringify({success:false,error:'Case history access revoked'}),{status:403,headers:{'Content-Type':'application/json'}});
  const end=before?Number(before.slice(5)):70,start=Math.max(0,end-15);
  data.result.messages=Array.from({length:end-start},(_,index)=>{
    const i=start+index;
    return {id:'case-'+i,direction:'incoming',author_name:'Customer',body:'Accepted-interval message '+i,
      message_type:'text',happened_at:new Date(Date.UTC(2026,10,2,10,0,i)).toISOString()};
  });
  data.result.next_before=start?'case-'+start:null;
  data.result.history_context={boundary_status:'accepted_interval',accepted_at:'2026-11-02T09:00:00Z',created_at:'2026-11-02T12:00:00Z',fallback:null};
  if(mode==='unknown'){
    data.result.messages=[];
    data.result.next_before=null;
    data.result.history_context.boundary_status='boundary_unknown';
    data.result.history_context.accepted_at=null;
  }
  return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
 };
}
(async()=>{
 const server=http.createServer((req,res)=>{const u=new URL(req.url,'http://test');if(u.pathname.startsWith('/assets/')){const name=path.basename(u.pathname);if(!assets.includes(name)){res.writeHead(404);res.end();return;}res.setHeader('content-type','text/javascript');res.end(fs.readFileSync(path.join(docs,name)));return;}res.setHeader('content-type','text/html');res.end(appHtml());});
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':fs.existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe')?'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe':undefined)});
 async function mount(mode){
  const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage(),errors=[];
  await context.addInitScript(installNotificationCaseFixture);await context.addInitScript(installAliasFixture,mode);page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
  const query=new URLSearchParams({view:'support',lang:'ru',support_ticket_id:'a0000000-0000-4000-8000-00000000b301',support_ticket_tab:'activity'});
  await page.goto(origin+'/app?'+query);
  await page.locator('#supportTab-history[aria-selected=true]').waitFor();
  if(mode==='unknown')await page.locator('#supportDialogueNotice').filter({hasText:'Не удалось подтвердить время принятия.'}).waitFor();
  else await page.locator('#supportHistory [data-message-id=case-69]').waitFor();
  return {context,page,errors};
 }
 try{
  for(const mode of ['accepted','unknown','rejected']){const {context,page,errors}=await mount(mode);try{
   assert.equal(await page.locator('#supportHistory [data-message-id=case-69]').count(),mode==='unknown'?0:1);
   assert.equal(await page.locator('#supportDialogueHistory,#supportDialogueRefresh').count(),0,'retired full-dialogue history controls are absent');
   assert.equal(await page.locator('#supportPanel-history textarea:not(#supportDescription,#supportNextSteps)').count(),0,'case history has no reply composer');
   assert.equal(await page.locator('#supportDescription').isEditable(),false);
   assert.equal(await page.locator('#supportNextSteps').isVisible(),false);
   if(mode==='unknown'){
     assert.equal(await page.locator('#supportEarlier').isVisible(),false);
     assert.equal(await page.evaluate(()=>notificationCaseFixture.casePages.length),1);
     assert.deepEqual(errors,[]);
     continue;
   }
   const scroll=page.locator('#supportHistoryScroll'),messages=page.locator('#supportHistory [data-message-id]');
   const initial=await scroll.evaluate(node=>({top:node.scrollTop,max:node.scrollHeight-node.clientHeight}));
   assert(initial.top===0&&initial.max>24,'case opens at the latest messages');
   assert.equal(await messages.count(),15);
   const reachEarlier=()=>scroll.evaluate(node=>{
     node.scrollTop=-(node.scrollHeight-node.clientHeight);
     const top=node.getBoundingClientRect().top;
     const anchor=[...node.querySelectorAll('[data-message-id]')].find(n=>n.getBoundingClientRect().bottom>top);
     return {id:anchor.dataset.messageId,offset:anchor.getBoundingClientRect().top-top};
   });
   if(mode==='rejected'){
     await reachEarlier();
     await page.locator('#supportDialogueNotice').filter({hasText:'Case history access revoked'}).waitFor();
     assert.equal(await messages.count(),15,'denied pagination keeps the existing page');
   }else{
     for(const count of [30,45,60,70]){
       const anchor=await reachEarlier();
       await page.waitForFunction(count=>document.querySelectorAll('#supportHistory [data-message-id]').length===count,count);
       const offset=await scroll.evaluate((node,id)=>node.querySelector('[data-message-id="'+id+'"]').getBoundingClientRect().top-node.getBoundingClientRect().top,anchor.id);
       assert(Math.abs(offset-anchor.offset)<=1,'prepending history keeps the reading position');
     }
     assert.deepEqual(await messages.evaluateAll(nodes=>nodes.map(node=>node.dataset.messageId)),
       Array.from({length:70},(_,index)=>'case-'+index),'all accepted messages stay in order without duplicates');
     assert.equal(await page.locator('#supportEarlier').isVisible(),false);
     assert.equal(await page.locator('#supportTab-developer').count(),0,'the removed developer tab is not available from case history');
     await page.locator('#supportTab-history').click();
     assert.equal(await messages.count(),70);
   }
   const pages=await page.evaluate(()=>notificationCaseFixture.casePages);
   assert.deepEqual(pages.map(page=>page.before),mode==='rejected'?[null,'case-55']:[null,'case-55','case-40','case-25','case-10']);
   assert(pages.every(page=>page.period==='1'&&page.compact==='1'&&page.path===pages[0].path),'every page stays on the same case');
   assert.equal(await page.evaluate(()=>notificationCaseFixture.historyCalls.length),0,'alias expansion cannot escape the case snapshot');assert.deepEqual(errors,[]);
  }finally{await context.close();}}
  console.log('PASS bounded case history: exact-case cursor, explicit unknown boundary, denied pagination, no live refresh');
 }finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
