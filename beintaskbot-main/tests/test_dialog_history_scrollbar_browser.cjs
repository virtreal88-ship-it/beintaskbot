
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const html=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:850}});
   await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
   await page.goto('https://fixture.test/app?view=dialogs');
   await page.evaluate(()=>{
    document.body.innerHTML='<main id="view-dialogs" class="active"><div class="operator-chat-main"><div id="log" class="operator-chat-history" style="width:180px;height:110px;overflow:auto" tabindex="0"><p style="height:600px">Synthetic history</p></div><textarea id="composer">Draft</textarea></div><div id="dialogList" style="width:100px;height:90px;overflow:auto"><p style="height:200px">Contacts</p></div></main><div class="operator-chat-main"><div id="other" class="operator-chat-history" style="overflow:auto"></div></div>';
   });
   const log=page.locator('#log');
   assert.equal(await log.evaluate(e=>getComputedStyle(e).scrollbarWidth),'none');
   assert.equal(await log.evaluate(e=>getComputedStyle(e,'::-webkit-scrollbar').display),'none');
   assert.equal(await log.evaluate(e=>getComputedStyle(e).overflowY),'auto');
   await log.hover();await page.mouse.wheel(0,200);
   await page.waitForFunction(()=>document.querySelector('#log').scrollTop>0);
   await log.press('Home');
   await page.waitForFunction(()=>document.querySelector('#log').scrollTop===0);
   for(const id of ['composer','dialogList','other'])assert.notEqual(await page.locator('#'+id).evaluate(e=>getComputedStyle(e).scrollbarWidth),'none');
   await page.close();
  }
  console.log('PASS chat scrollbar is invisible and mouse/keyboard scrolling works on both layouts');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
