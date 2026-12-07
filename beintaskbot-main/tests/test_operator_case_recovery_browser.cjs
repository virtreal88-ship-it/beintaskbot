/* Real current operator UI; only API/provider boundaries use local fixtures. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),http=require('node:http');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {installOperatorCaseFixture}=require('./operator_case_ui_fixture.cjs');
const docs=path.join(__dirname,'..','docs'),app=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8');
const supportOpen=app.split('\n').find(line=>line.includes("document.addEventListener('tenant-support-open',event=>"));
const server=http.createServer((req,res)=>{const filename=req.url.startsWith('/assets/')?path.join(docs,path.basename(req.url.split('?')[0])):null;if(filename&&fs.existsSync(filename)){res.writeHead(200,{'content-type':filename.endsWith('.css')?'text/css':'text/javascript'});res.end(fs.readFileSync(filename));return;}res.writeHead(200,{'content-type':'text/html'});res.end(app.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,''));});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));let browser;
 try{
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});const origin='http://127.0.0.1:'+server.address().port;
  async function setup(width,lazyOperator=false){const context=await browser.newContext({viewport:{width,height:844}}),page=await context.newPage();await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());await page.goto(origin+'/app?view=dialogs');await page.evaluate(installOperatorCaseFixture,{});await page.addScriptTag({path:path.join(docs,'tenant-operator-i18n.js')});await page.evaluate(()=>window.tenantI18n.setLanguage('ru'));for(const file of ['tenant-chat-send.js',...(!lazyOperator?['tenant-operator-dialogs.js']:[]),'tenant-support-consultations.js',...(lazyOperator?['tenant-support-inbox.js']:[])])await page.addScriptTag({path:path.join(docs,file)});await page.evaluate(supportOpen);if(!lazyOperator)await page.waitForSelector('[data-open-operator]');return{context,page};}
  {
   const {context,page}=await setup(390,true);
   try{
    await page.addScriptTag({path:path.join(docs,'tenant-kommo-deal-card.js')});
    assert.equal(await page.evaluate(()=>typeof window.tenantOperator),'undefined');
    await page.evaluate(()=>{
     document.dispatchEvent(new CustomEvent('tenant-profile',{detail:tenantProfileSnapshot}));
     const original=window.fetch;
     window.fetch=async(url,options={})=>{
      const route=new URL(String(url),location);
      if(route.pathname.endsWith('/support-tickets')&&options.method==='POST'){
       const body=JSON.parse(options.body);caseUI.calls.push({path:route.pathname,method:'POST',body});
       const id='e8ccb4e9-e358-4785-ae2e-6d841c330d95',ref=body.from_deal;
       return {ok:true,status:200,json:async()=>({success:true,result:{readable:true,ticket:{id,title:'Synthetic case',description:body.description},create_receipt:{request_id:body.request_id,tenant_id:'ui-tenant',actor_id:'11',deal_source:ref.source,deal_id:ref.id}}})};
      }
      return original(url,options);
     };
     document.getElementById('dealModal').classList.add('show');
     const host=document.getElementById('modalContent');
     host.innerHTML='<div class="chat-placeholder"><div id="chatRows"></div><div><textarea id="chatText"></textarea></div></div>';
     tenantKommoDealCard.mount({host,deal:{kommo_lead_id:41,contact_name:'Synthetic client'},api:async()=>({notes:[]}),isCurrent:()=>true});
    });
    const compose=page.locator('#dealModal .deal-feed-compose');
    await compose.locator('[data-feed-mode=case]').click();
    assert.equal(await page.evaluate(()=>caseUI.calls.filter(c=>c.method==='POST'&&c.path.endsWith('/support-tickets')).length),0);
    await compose.getByRole('textbox',{name:'Описание обращения'}).fill('Synthetic case description');
    await compose.getByRole('button',{name:'Подтвердить',exact:true}).click();
    await page.locator('[data-deal-case-id]').getByText('Synthetic case description',{exact:true}).waitFor();
    const posts=await page.evaluate(()=>caseUI.calls.filter(c=>c.method==='POST'&&c.path.endsWith('/support-tickets')));
    assert.equal(posts.length,1);
    assert.deepEqual(posts[0].body.from_deal,{source:'kommo',id:'41'});
    assert.equal(posts[0].body.description,'Synthetic case description');
    assert.equal(posts[0].body.conversation_id,undefined);
    assert.equal(await page.evaluate(()=>caseUI.calls.some(c=>c.path.endsWith('/chat/send'))),false);
   }finally{await context.close();}
  }
  for(const width of [320,390,1024]){
   const {context,page}=await setup(width);
   try{
    await page.evaluate(()=>window.tenantOperator.openDialog(window.caseUI.route));await page.locator('[data-operator-create-ticket]').click();let modal=page.locator('#operatorCreateCaseModal');await modal.waitFor();assert.equal(await modal.locator('select#operatorCreateCasePriority').count(),1);assert.equal(await page.evaluate(()=>caseUI.calls.filter(c=>c.method==='POST'&&c.path.endsWith('/support-tickets')).length),0);await page.evaluate(()=>caseUI.createOutcome='lost');if(await modal.locator('[name=description]').isEditable()){if(await modal.locator('[name=title]').isEditable())await modal.locator('[name=title]').fill('Synthetic case title');await modal.locator('[name=description]').fill('Synthetic case description');await modal.locator('[name=employee_request]').fill('Verify the issue');}await modal.locator('[type=submit]').click();await modal.getByText(/Response lost/).waitFor();assert.equal(await modal.locator('select#operatorCreateCasePriority').count(),1);const payload=await page.evaluate(()=>caseUI.calls.find(c=>c.path.endsWith('/support-tickets')&&c.method==='POST').body);await page.keyboard.press('Escape');await modal.waitFor({state:'detached'});await page.locator('[data-operator-create-ticket]').click();await modal.waitFor();assert.equal(await modal.locator('select#operatorCreateCasePriority').count(),1);await modal.locator('[type=button]:visible').last().focus();await page.keyboard.press('Tab');assert.equal(await modal.locator('[type=submit]').evaluate(node=>node===document.activeElement),true,'keyboard focus wraps within the create card');await page.evaluate(()=>caseUI.createOutcome='ok');if(await modal.locator('[name=description]').isEditable()){if(await modal.locator('[name=title]').isEditable())await modal.locator('[name=title]').fill('Synthetic case title');await modal.locator('[name=description]').fill('Synthetic case description');await modal.locator('[name=employee_request]').fill('Verify the issue');}await modal.locator('[type=submit]').click();await modal.waitFor({state:'detached'});const posts=await page.evaluate(()=>caseUI.calls.filter(c=>c.path.endsWith('/support-tickets')&&c.method==='POST'));assert.equal(posts.length,2);assert.deepEqual(posts[1].body,payload);assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);
   }finally{await context.close();}
  }
  for(const cached of [false,true]){
   const {context,page}=await setup(390);
   try{
    if(cached)await page.evaluate(async()=>{await tenantOperator.openDialog(caseUI.route);tenantOperator.closeDialog(false,true);caseUI.holdHistory=true;});
    await page.evaluate(()=>{const host=document.createElement('div');host.id='privateCase';document.body.append(host);window.tenantCaseConsultations.mount({host,ticket:{id:'case-with-reply',status:'new',lead_id:41,channel_id:'client-channel',conversation_id:'client-conversation',agent_id:'agent'},member:tenantProfileSnapshot.member,getMessages:()=>[],isCurrent:()=>true});});
    await page.locator('#privateCase').getByRole('button',{name:'Проверить черновик и отправить вручную',exact:true}).click();await page.waitForFunction(()=>document.querySelector('#chatText')?.value==='Private developer follow-up draft');
    if(cached){await page.waitForFunction(()=>typeof caseUI.releaseHistory==='function');await page.evaluate(()=>{caseUI.holdHistory=false;caseUI.releaseHistory();});await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');}
    assert.equal(await page.evaluate(()=>caseUI.calls.some(c=>c.path.endsWith('/chat/send'))),false);await page.evaluate(()=>{tenantOperator.closeDialog(false,true);const state={view:'dialogs',operatorDialog:caseUI.route,operatorDialogOwner:tenantProfileSnapshot.member.tenant_id+':'+tenantProfileSnapshot.member.telegram_id};history.replaceState(state,'');dispatchEvent(new PopStateEvent('popstate',{state}));});await page.waitForFunction(()=>document.querySelector('#chatText')?.value==='Private developer follow-up draft');await page.waitForFunction(()=>Number(getComputedStyle(document.querySelector('#operatorConversationPane')).opacity)>.99);await page.screenshot({path:path.join(require('node:os').tmpdir(),'operator-private-case-draft-'+(cached?'cached':'server')+'.png')});
    await page.evaluate(()=>caseUI.holdSend=true);await page.locator('#sendChat').evaluate(node=>{node.click();node.click();});await page.waitForFunction(()=>caseUI.calls.filter(c=>c.path.endsWith('/chat/send')).length===1);await page.evaluate(()=>{caseUI.holdSend=false;caseUI.releaseSend();});await page.waitForFunction(()=>document.querySelector('#chatText')?.value==='');assert.equal(await page.evaluate(()=>caseUI.calls.filter(c=>c.path.endsWith('/chat/send')).length),1);
   }finally{await context.close();}
  }
  console.log('PASS Chromium: 320/390/1024px actual Create recovery; actual case Review draft -> cached/server/history composer -> one explicit normal Send');
 }finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
