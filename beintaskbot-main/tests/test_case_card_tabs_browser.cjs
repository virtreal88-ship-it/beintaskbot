/* Actual app and shared dialogue renderer, synthetic API boundary, real Chromium. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {docs,assets,appHtml,installNotificationCaseFixture}=require('./notification_case_targets_fixture.cjs');
function installCaseTabsFixture(){
 const f=window.notificationCaseFixture,base=window.fetch;
 f.pendingHistory=[];f.holdHistory=false;f.removals=[];
 f.material={id:'20000000-0000-4000-8000-000000000601',external_id:'connect:material',
   source:'connect',author_type:'customer',author_name:'Aysel',direction:'incoming',
   body:'Printer is offline. Can you help?',message_type:'text',happened_at:'2026-11-02T10:00:00Z'};
 const response=(result,status=200)=>new Response(JSON.stringify(status<400?{success:true,result}:{success:false,error:result}),{status,headers:{'Content-Type':'application/json'}});
 window.fetch=async(input,options={})=>{
  const url=new URL(String(input),location),p=url.pathname,body=options.body?JSON.parse(options.body):null;
  if(p.startsWith('/api/platform/ai/support-tickets/')&&options.method==='DELETE'){
   const id=p.split('/').at(-1);
   if(f.profile.member.role!=='owner'||body?.expected_tenant_id!==f.tenant||body?.expected_user_id!==11)return response('Denied',403);
   f.removals.push(id);
   f.tickets=f.tickets.filter(row=>row.id!==id);
   return response({id,deleted:true});
  }
  const result=await base(input,options);
  if(p.startsWith('/api/platform/ai/support-tickets/')&&result.ok){const data=await result.json();if(data.result?.ticket){data.result.capabilities={delete:f.profile.member.role==='owner'};data.result.messages=url.searchParams.has('before')?[{...f.material,id:'oldest',body:'Oldest accepted-interval message'}]:[f.material];data.result.next_before=url.searchParams.has('before')?null:'case-cursor';data.result.history_context={boundary_status:'accepted_interval',accepted_at:'2026-11-02T09:00:00Z',created_at:'2026-11-02T12:00:00Z'};data.result.scope={message_count:data.result.messages.length,media_count:data.result.messages.filter(row=>row.message_type!=='text').length,has_earlier_source:true};}if(f.holdHistory&&url.searchParams.has('before')){f.holdHistory=false;return new Promise(resolve=>f.pendingHistory.push(()=>resolve(response(data.result))))}return new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});}
  return result;
 };
}
(async()=>{
 const server=http.createServer((req,res)=>{const u=new URL(req.url,'http://test');if(u.pathname.startsWith('/assets/')){const name=path.basename(u.pathname);if(![...assets,'tenant-chat-attachments.js'].includes(name)){res.writeHead(404);res.end();return;}res.setHeader('content-type','text/javascript');res.end(fs.readFileSync(path.join(docs,name)));return;}res.setHeader('content-type','text/html');res.end(appHtml().replace('</body>','<script src="/assets/tenant-chat-attachments.js"></script></body>'));});
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':fs.existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe')?'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe':undefined)});
 async function mount(width,query=''){
  const context=await browser.newContext({viewport:{width,height:900},colorScheme:'dark'}),page=await context.newPage(),errors=[];
  await context.addInitScript(installNotificationCaseFixture);await context.addInitScript(installCaseTabsFixture);page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());await page.goto(origin+'/app?view=support&lang=ru'+query);await page.locator('[data-support-id]').first().waitFor();return {context,page,errors};
 }
 try{
  for(const width of [390,1280]){
   const {context,page,errors}=await mount(width);
   try{
    const id=await page.locator('[data-support-id]').first().getAttribute('data-support-id');
    const row=page.locator('[data-support-id="'+id+'"]');
    await row.click();await page.locator('.support-header-menu summary').click();
    const remove=page.getByRole('button',{name:'Удалить',exact:true});
    await page.evaluate(()=>{window.confirm=()=>false;});
    await remove.click();assert.equal(await page.evaluate(()=>notificationCaseFixture.removals.length),0);
    await page.evaluate(()=>{window.confirm=()=>true;});
    await remove.evaluate(button=>{button.click();button.click();});
    await page.locator('#supportDetail').waitFor({state:'hidden'});
    await row.waitFor({state:'detached'});
    assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.removals),[id]);
    assert.deepEqual(errors,[]);
    console.log('PASS owner deletes a case with confirmation at '+width+'px');
   }finally{await context.close();}
  }
  const stale=await mount(390);try{const {page}=stale;await page.locator('[data-support-id]').first().click();await page.locator('#supportTab-history').click();await page.locator('#supportHistory').waitFor();const initial=await page.locator('#supportHistory').innerHTML();await page.evaluate(()=>notificationCaseFixture.holdHistory=true);await page.locator('#supportEarlier').click();await page.waitForFunction(()=>notificationCaseFixture.pendingHistory.length===1);await page.keyboard.press('Escape');await page.locator('#supportDetail').waitFor({state:'hidden'});await page.evaluate(()=>notificationCaseFixture.pendingHistory.shift()());assert.equal(await page.locator('#supportDetail').isVisible(),false,'late case pagination cannot revive closed modal');assert.equal(await page.locator('#supportHistory').innerHTML(),initial,'late page does not mutate retained hidden history');assert.deepEqual(stale.errors,[]);}finally{await stale.context.close();}
 }finally{await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
