const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const root=path.join(__dirname,'..');
const html=fs.readFileSync(path.join(root,'docs/tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const modeStyle=mode=>mode.evaluate(button=>{
  const style=getComputedStyle(button);
  return {layout:getComputedStyle(button.parentElement).display,radius:style.borderRadius,
    top:style.borderTopWidth,bottom:style.borderBottomWidth,bg:style.backgroundColor,minHeight:style.minHeight};
});
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,headless:true});
 try{
  for(const width of [360,390,1440]){
   const page=await browser.newPage({viewport:{width,height:800}});
   page.setDefaultTimeout(8000);
   await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    if(request.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
    if(!url.hostname.endsWith('.example'))return route.abort();
    const ok=result=>route.fulfill({json:{success:true,result}});
    if(url.pathname.endsWith('/me'))return route.fulfill({json:{member:{
      tenant_id:'tenant',telegram_id:33,role:'owner',active:true
    },capabilities:{modules:{dialogs:true},instagram_inbox:'fixture'}}});
    if(url.pathname.endsWith('/dialogs/new'))return ok({sources:[{id:'fixture-whatsapp',label:'Fixture WhatsApp'}]});
    if(url.pathname.endsWith('/dialogs/preferences'))return ok({channel:'',agent:'',state:'',lifecycle:'all'});
    if(url.pathname.endsWith('/dialogs'))return ok({dialogs:[],agents:[],channels:[],total_count:457,unread_count:0,next_offset:null});
    return ok({});
   });
   await page.goto('https://dialog-test.example/app?view=dialogs');
   await page.evaluate(()=>{
     const view=document.querySelector('#view-dialogs');
     view.classList.add('active');view.style.display='block';
     document.querySelectorAll('aside').forEach(node=>node.style.display='none');
     document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';
   });
   for(const name of ['tenant-operator-i18n','tenant-comment-publications','tenant-instagram-comments','tenant-operator-dialogs','tenant-dialog-new-chat'])
     await page.addScriptTag({path:path.join(root,'docs/'+name+'.js')});
   const modes=page.locator('#operatorInboxModes button[data-inbox-tab]');
   const chats=modes.nth(0),comments=modes.nth(1);
   await comments.waitFor();
   assert.deepEqual(await modes.allTextContents(),['Çatlar','Şərhlər']);
   assert.equal(await chats.getAttribute('aria-pressed'),'true');
   if(width<=900){
     assert.deepEqual(await modeStyle(chats),{layout:'flex',radius:'999px',
       top:'1px',bottom:'1px',bg:'rgb(217, 253, 211)',minHeight:'36px'});
     await page.evaluate(()=>document.documentElement.dataset.theme='dark');
     assert.equal((await modeStyle(chats)).bg,'rgb(217, 253, 211)');
     await page.locator("#operatorNewChat").waitFor();
     const header=await page.evaluate(()=>{
      const E=id=>document.getElementById(id), C=id=>getComputedStyle(E(id)), B=id=>E(id).getBoundingClientRect();
      const search=B('operatorSearch'),plus=B('operatorNewChat'),filter=B('operatorFiltersToggle'),tabs=B('operatorInboxModes'),count=B('operatorResultsCount');
      return {searchBorder:C('operatorSearch').borderRadius,filterBorder:C('operatorFiltersToggle').borderRadius,filterColor:C('operatorFiltersToggle').borderTopColor,plusColor:C('operatorNewChat').color,plusInside:plus.width>0&&plus.right<=search.right+1&&plus.left>=search.left,filterBeside:filter.left>=search.right+4&&Math.abs(filter.top-search.top)<1,stack:tabs.top>=search.bottom&&count.top>=tabs.bottom,commentsBg:C('operatorInboxModes').backgroundColor};
     });
     assert.deepEqual(header,{searchBorder:'8px',filterBorder:'8px',filterColor:'rgb(56, 189, 248)',plusColor:'rgb(56, 189, 248)',plusInside:true,filterBeside:true,stack:true,commentsBg:'rgba(0, 0, 0, 0)'});
     assert.match(await page.locator('#operatorResultsCount').innerText(),/457/);
     await page.evaluate(()=>delete document.documentElement.dataset.theme);
     assert(await page.locator('#operatorInboxModes').evaluate(bar=>bar.scrollWidth<=bar.clientWidth));
   }else{
     const desktop=await modeStyle(chats);
     assert.deepEqual({layout:desktop.layout,radius:desktop.radius,top:desktop.top,bottom:desktop.bottom,minHeight:desktop.minHeight},
       {layout:'flex',radius:'999px',top:'1px',bottom:'1px',minHeight:'34px'});
     assert.notEqual(desktop.bg,(await modeStyle(comments)).bg);
   }
   const filter=page.locator('#operatorFiltersToggle');
   assert.equal(await filter.evaluate(button=>getComputedStyle(button).borderRadius),width<=900?'8px':'50%');
   await filter.click();await page.locator('#operatorAdvanced').waitFor();
   assert.equal(await filter.getAttribute('aria-expanded'),'true');
   await filter.click();assert.equal(await filter.getAttribute('aria-expanded'),'false');
   await comments.click();
   assert.equal(await comments.getAttribute('aria-pressed'),'true');
   assert.equal(await chats.getAttribute('aria-pressed'),'false');
   if(width<=900){
     assert.equal((await modeStyle(comments)).bg,'rgb(217, 253, 211)');
     assert.notEqual((await modeStyle(chats)).bg,'rgb(217, 253, 211)');
   }
   await chats.focus();
   await chats.press('Enter');
   assert.equal(await chats.getAttribute('aria-pressed'),'true');
   await page.close();
  }
  console.log('PASS compact mobile inbox tabs, dark theme, desktop rounded, and keyboard tab switching');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
