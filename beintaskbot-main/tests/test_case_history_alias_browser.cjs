/* Legacy case tab aliases open the action overview, not a conversation transcript. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {docs,assets,appHtml,installNotificationCaseFixture}=require('./notification_case_targets_fixture.cjs');
function installAliasFixture(){
 const f=window.notificationCaseFixture,base=window.fetch;
 f.caseActivityRequests=[];f.legacyHistoryCalls=[];
 window.fetch=async(input,options={})=>{
  const url=new URL(String(input),location);
  if(url.pathname.endsWith('/dialogs/history')){f.legacyHistoryCalls.push(String(url));throw Error('Overview must not request a dialogue transcript');}
  const response=await base(input,options);
  if(!url.pathname.startsWith('/api/platform/ai/support-tickets/')||!response.ok)return response;
  const data=await response.json();
  if(!data.result?.ticket)return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
  f.caseActivityRequests.push({url:url.pathname+url.search,caseActivity:url.searchParams.get('case_activity'),cardHistory:url.searchParams.get('card_history')});
  data.result.messages=[];data.result.next_before=null;
  data.result.activity={available:true,events:[{id:'synthetic-action',kind:'taken',at:'2026-11-02T12:00:00Z',actor_name:'Synthetic owner'}],omitted:false};
  return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
 };
}
(async()=>{
 const server=http.createServer((req,res)=>{const u=new URL(req.url,'http://test');if(u.pathname.startsWith('/assets/')){const name=path.basename(u.pathname);if(!assets.includes(name)){res.writeHead(404);res.end();return;}res.setHeader('content-type','text/javascript');res.end(fs.readFileSync(path.join(docs,name)));return;}res.setHeader('content-type','text/html');res.end(appHtml());});
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
 const executable=process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':fs.existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe')?'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe':undefined);
 const browser=await chromium.launch({headless:true,executablePath:executable});
 try{
  for(const alias of ['activity','history']){
   const context=await browser.newContext({viewport:{width:390,height:900}}),page=await context.newPage(),errors=[];
   await context.addInitScript(installNotificationCaseFixture);await context.addInitScript(installAliasFixture);page.on('pageerror',error=>errors.push(error.message));
   await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
   const query=new URLSearchParams({view:'support',lang:'ru',support_ticket_id:'a0000000-0000-4000-8000-00000000b301',support_ticket_tab:alias});
   await page.goto(origin+'/app?'+query);
   await page.locator('#supportTab-overview[aria-selected=true]').waitFor();
   await page.locator('#supportActionLog .support-action-item').waitFor();
   assert.match(await page.locator('#supportActionLog').innerText(),/Взял обращение в работу/);
   assert.match(await page.locator('#supportActionLog').innerText(),/Synthetic owner/);
   assert.equal(await page.locator('#supportHistory').count(),0,'legacy aliases do not restore the retired transcript');
   assert.equal(await page.locator('#supportTab-history,#supportTab-activity').count(),0,'the removed tab is not exposed');
   assert.equal(await page.evaluate(()=>new URL(location.href).searchParams.get('support_ticket_tab')),'overview','the legacy URL is normalized for future navigation');
   const requests=await page.evaluate(()=>notificationCaseFixture.caseActivityRequests);
   assert(requests.length>=1&&requests.every(item=>item.caseActivity==='1'&&!item.cardHistory),'the overview uses only the action-log projection');
   assert.equal(await page.evaluate(()=>notificationCaseFixture.legacyHistoryCalls.length),0);
   assert.deepEqual(errors,[]);
   await context.close();
  }
  console.log('PASS legacy case tab aliases: activity/history routes normalize to the action overview without fetching a transcript');
 }finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
