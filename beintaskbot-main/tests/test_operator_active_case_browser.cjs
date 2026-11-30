/* Actual operator UI with only local synthetic API responses. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict'),{chromium}=require('../.support-test-deps/node_modules/playwright');
const {installOperatorCaseFixture}=require('./operator_case_ui_fixture.cjs'),{installActiveCaseFixture}=require('./operator_active_case_fixture.cjs');
(async()=>{const html=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,''),server=http.createServer((req,res)=>{res.setHeader('content-type','text/html');res.end(html);});await new Promise(r=>server.listen(0,'127.0.0.1',r));let browser;try{browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});const origin='http://127.0.0.1:'+server.address().port;
 for(const {width,ai} of [{width:390,ai:true},{width:1280,ai:false}]){
 const page=await browser.newPage({viewport:{width,height:844}});try{
 await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
 await page.goto(origin+'/app?view=dialogs');await page.evaluate(installOperatorCaseFixture,{});await page.evaluate(installActiveCaseFixture);
 await page.evaluate(mode=>{
   tenantProfileSnapshot.member.role='manager';
   tenantProfileSnapshot.capabilities.chat_ai=false;
   tenantProfileSnapshot.capabilities.support_case_ai=mode;
 },ai);
 for(const file of ['tenant-operator-i18n.js','tenant-operator-dialogs.js'])await page.addScriptTag({path:path.resolve('docs',file)});
 await page.evaluate(async()=>{tenantI18n.setLanguage('en');await tenantOperator.openDialog(caseUI.route);});
 const create=page.locator('[data-operator-create-ticket]');
 await create.waitFor();
 assert.equal(await page.locator('[data-operator-complete]').count(),0);
 const beforeOpen=await page.evaluate(()=>caseUI.calls.length);
 await create.click();
 const modal=page.locator('#operatorCreateCaseModal');
 await modal.waitFor();
 assert.deepEqual(await page.evaluate(count=>caseUI.calls.slice(count).map(call=>call.path),beforeOpen),[],
   'a verified open dialogue needs no API request to display the form');
 assert.equal(await modal.locator('[role=dialog]').evaluate(n=>n.scrollWidth<=n.clientWidth+1),true);
 const caseTitle=modal.getByLabel('Case title'),question=modal.getByLabel('Case description'),employeeRequest=modal.getByLabel('What the employee needs to do');
 const priority=modal.locator('#operatorCreateCasePriority');
 assert.equal(await priority.inputValue(),'normal');
 await priority.selectOption('urgent');
 await caseTitle.fill('Printer problem');
 await question.fill('Synthetic case description');
 await employeeRequest.fill('   ');
 await modal.locator('[type=submit]').click();
 assert.equal(await page.evaluate(()=>caseUI.calls.filter(c=>c.method==='POST'&&c.path.endsWith('/support-tickets')).length),0);
 await employeeRequest.fill('Check the printer');
 assert.equal(await modal.locator('[type=submit]').textContent(),'Create ticket');
 assert.equal(await modal.getByRole('button').count(),2);
 await modal.locator('[type=submit]').click();
 await modal.waitFor({state:'detached'});
 const state=await page.evaluate(()=>({posts:caseUI.calls.filter(c=>c.method==='POST'&&c.path.includes('/support-tickets')),lifecycle:caseUI.route.lifecycle,calls:caseUI.calls}));
 assert.deepEqual(state.posts.map(call=>call.path),['/api/platform/ai/support-tickets']);
 const payload=state.posts.at(-1).body;
 assert.equal(payload.episode_id,'episode-a');
 assert.equal(payload.expected_revision,7);
 assert.equal(payload.priority,'urgent');
 assert.equal(payload.description,'Synthetic case description');
 assert.equal(payload.employee_request,'Check the printer');
 assert.equal(state.lifecycle.state,'accepted');
 await create.click();
 await caseTitle.fill('Second device problem');
 await question.fill('Another issue');
 await employeeRequest.fill('Check a second device');
 await modal.locator('[type=submit]').click();
 await modal.waitFor({state:'detached'});
 const receipts=await page.evaluate(()=>caseUI.calls.filter(c=>c.method==='POST'&&c.path.endsWith('/support-tickets')).map(c=>c.body.request_id));
 assert.equal(receipts.length,2);
 assert.notEqual(receipts[0],receipts[1]);
 assert.equal(state.calls.some(c=>c.path.endsWith('/dialogs_lifecycle')||c.path.endsWith('/chat/send')||c.path.includes('dialog-consultations')),false);
 await page.evaluate(async()=>{caseUI.route={...caseUI.route,can_send:false,lifecycle:{...caseUI.route.lifecycle,state:'waiting'}};await tenantOperator.openDialog(caseUI.route);});assert.equal(await create.count(),0);
 }finally{await page.close();}}
 console.log('PASS accepted dialogue creates case without completing lifecycle at 390/1280');
 }finally{if(browser)await browser.close();await new Promise(r=>server.close(r));}})().catch(e=>{console.error(e);process.exitCode=1;});
