const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const html=fs.readFileSync('docs/tenant-app.html','utf8');
const chrome=process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||
 (process.platform==='win32'?'C:/Program Files/Google/Chrome/Application/chrome.exe':'/usr/bin/chromium');
(async()=>{
 const browser=await chromium.launch({executablePath:chrome,args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:850}});
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'')}):r.abort());
  await page.goto('https://fixture.test/app?view=dialogs');
  await page.evaluate(()=>{
   document.body.innerHTML=`
    <main id="view-dialogs">
     <div id="operatorWorkspace"><aside id="list" class="operator-list-pane"><form id="search"><input placeholder="Search"><button id="filter">Filter</button></form><button class="operator-row" aria-selected="true">Selected</button></aside></div><div id="header">Header</div>
     <section id="operator" class="operator-chat-main"><div id="scrollarea" class="operator-chat-scrollarea">
      <div class="operator-history-tools"><button type="button" id="operatorEarlier" class="outline">Previous messages</button><button id="other" class="outline">Other</button></div>
      <div class="operator-chat-history">Recent message</div>
     </div><div id="start" class="operator-accept-action"><button class="primary" id="accept">Start</button></div><div id="replyTabs" class="dialog-source-tabs"><button aria-pressed="true">WhatsApp</button><button aria-pressed="false">Comment</button></div><form id="composer" class="operator-composer"><textarea id="chatText" placeholder="Message">Unsent draft</textarea></form></section>
    </main>
    <div class="deal-card-layout"><div id="deal" class="deal-linked-dialog-main">
     <div class="deal-linked-dialog-tools"><button type="button" class="outline deal-history-earlier">Previous messages</button></div>
     <div class="deal-linked-dialog-body"><div class="operator-chat-history deal-linked-transcript deal-archive-transcript">Recent message</div></div>
    </div></div>
    <div class="task-dialog-layout"><div id="task" class="task-linked-dialog-content">
      <div class="task-chat-tools"><button type="button" class="outline task-history-earlier">Previous messages</button></div>
      <div class="task-chat-transcript">Recent message</div>
    </div></div>`;
   document.querySelector('#view-dialogs').classList.add('active');
   // Simulate the previous component rules, including the archive's original wallpaper.
   const previous=document.createElement('style');previous.textContent=`
     .operator-accept-action,.dialog-source-tabs{background:white}.operator-accept-action button{background:#156d94;color:white}.dialog-source-tabs button[aria-pressed=true]{border-bottom:2px solid #156d94}.operator-list-pane{background:white}.operator-composer{background:var(--card);border:1px solid var(--line);border-radius:16px}.operator-composer textarea{background:transparent;color:var(--ink);border:0;padding:5px 7px}.operator-composer textarea:focus{outline:1px solid var(--brand)}.operator-row[aria-selected=true]{background:rgb(217,253,211)}
     .operator-history-tools,.task-chat-tools,.deal-linked-dialog-tools{background:white;border-bottom:1px solid #ddd;box-shadow:0 1px 0 white}
     .deal-card-layout .deal-linked-dialog-body .operator-chat-history,.deal-linked-dialog-body .deal-archive-transcript,
     .task-dialog-layout .task-chat-transcript{background:#eee}
   `;document.head.append(previous);
   document.querySelector('#operatorEarlier').onclick=()=>document.querySelector('#operator .operator-chat-history').textContent='Older message loaded';
  });
  for(const theme of ['light','dark']){
   await page.evaluate(theme=>document.documentElement.dataset.appTheme=theme,theme);
   const surface=await page.locator('#operator').evaluate(e=>[getComputedStyle(e).backgroundColor,getComputedStyle(e).backgroundImage]);
   assert.match(surface[1],/radial-gradient/);
   for(const id of ['operator','deal','task']){
    assert.deepEqual(await page.locator('#'+id).evaluate(e=>[getComputedStyle(e).backgroundColor,getComputedStyle(e).backgroundImage]),surface);
    for(const e of await page.locator('#'+id+' :is(.operator-history-tools,.operator-chat-history,.deal-linked-dialog-tools,.task-chat-tools,.task-chat-transcript)').all()){
     assert.equal(await e.evaluate(n=>getComputedStyle(n).backgroundColor),'rgba(0, 0, 0, 0)');
     assert.equal(await e.evaluate(n=>getComputedStyle(n).backgroundImage),'none');
    }
    const button=page.locator('#'+id).getByRole('button',{name:'Previous messages'});
    assert.equal(await button.evaluate(n=>getComputedStyle(n).textDecorationLine),'underline');
    assert.equal(await button.evaluate(n=>getComputedStyle(n).color),theme==='dark'?'rgb(139, 201, 255)':'rgb(20, 95, 148)');
   }
   const list=await page.locator('#list').evaluate(n=>{
    const ref=document.createElement('div');ref.style.background='color-mix(in srgb,#5c82a8 5%,var(--card))';n.append(ref);
    const expected=getComputedStyle(ref).backgroundColor;ref.remove();
    return [getComputedStyle(n).backgroundColor,getComputedStyle(n).backgroundImage,expected];
   });
   assert.equal(list[0],list[2]);assert.equal(list[1],'none');assert.notEqual(list[0],surface[0]);
   assert.equal(await page.locator('.operator-row').evaluate(n=>getComputedStyle(n).backgroundColor),'rgb(217, 253, 211)');
   assert.equal(await page.locator('#scrollarea').evaluate(n=>getComputedStyle(n).backgroundColor),'rgba(0, 0, 0, 0)');
   const input=page.locator('#chatText');
   await page.locator('#list button').first().focus();
   const composerSnapshot=()=>input.evaluate(n=>{
    const read=(node,pseudo)=>{const s=getComputedStyle(node,pseudo);return ['backgroundColor','backgroundImage','color','border','outline','boxShadow','padding','borderRadius'].map(k=>s[k]);};
    const snapshot=()=>[read(n),read(n,'::placeholder'),read(n.parentElement)];
    const style=document.getElementById('conversation-wallpaper');
    const after=snapshot();
    style.sheet.disabled=true;
    try{return [after,snapshot()];}finally{style.sheet.disabled=false;}
   });
   let [actual,baseline]=await composerSnapshot();
   assert.deepEqual(actual,baseline,'unfocused field and composer remain unchanged');
   await input.focus();
   [actual,baseline]=await composerSnapshot();
   assert.deepEqual(actual,baseline,'focused field and composer remain unchanged');
   assert.equal(await input.inputValue(),'Unsent draft');
   for(const id of ['start','replyTabs']){
    const strip=await page.locator('#'+id).evaluate(n=>[getComputedStyle(n).backgroundColor,getComputedStyle(n).backgroundImage]);
    assert.deepEqual(strip,['rgba(0, 0, 0, 0)','none'],id+' shows the continuous parent wallpaper');
   }
   assert.equal(await page.locator('#accept').evaluate(n=>getComputedStyle(n).backgroundColor),'rgb(21, 109, 148)');
   assert.equal(await page.locator('#replyTabs button[aria-pressed=true]').evaluate(n=>getComputedStyle(n).borderBottomWidth),'2px');
   for(const id of ['search','filter','header','composer','other'])assert.equal(await page.locator('#'+id).evaluate(e=>getComputedStyle(e).backgroundImage),'none');
  }
  await page.locator('#operatorEarlier').press('Enter');
  await page.getByText('Older message loaded',{exact:true}).waitFor();
  await page.close();
 }
 console.log('PASS conversation wallpaper and keyboard history link, desktop/mobile, light/dark');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
