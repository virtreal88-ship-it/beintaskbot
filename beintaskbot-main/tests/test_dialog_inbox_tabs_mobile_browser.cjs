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
  for(const width of [360,390,900,901,1024,1440]){
   const page=await browser.newPage({viewport:{width,height:800}});
   page.setDefaultTimeout(8000);
   await page.clock.install();
   let revision=0, offline=false;
   const title='TikTok fixture '+ 'long caption '.repeat(35)+'End of the publication';
   const permalink='https://www.tiktok.com/@fixture/video/12345';
   await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    if(request.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
    if(!url.hostname.endsWith('.example'))return route.abort();
    const ok=result=>route.fulfill({json:{success:true,result}});
    if(url.pathname.endsWith('/me'))return route.fulfill({json:{member:{
      tenant_id:'tenant',telegram_id:33,role:'owner',active:true
    },capabilities:{modules:{dialogs:true},instagram_inbox:'fixture',tiktok_zernio_read:{source_id:'00000000-0000-0000-0000-000000000123',comments:true}}}});
    if(url.pathname.endsWith('/tiktok/zernio/comments')){
      if(offline)return route.fulfill({status:503});
      if(url.searchParams.has('post'))return route.fulfill({json:{comments:[
        {comment:'one',username:'fixture',text:'TikTok one',public_reply_revision:'b'.repeat(64)},
        ...(revision?[{comment:'two',username:'fixture',text:'TikTok two',public_reply_revision:'c'.repeat(64)}]:[])
      ],read_only:false}});
      return route.fulfill({json:{posts:[{video:'12345',title,permalink,source_revision:'a'.repeat(64)}],next_before:null}});
    }
    if(url.pathname.endsWith('/instagram/comments')){
      if(offline)return route.fulfill({status:503});
      return route.fulfill({json:{generation:'a'.repeat(32),sync_status:'ok',summary:{head:9,unread:2},can_reply:true,items:[
        {id:'11',media:'99',caption:'Instagram fixture',permalink:'https://www.instagram.com/p/fixture/',body:'Instagram one'},
        ...(revision>1?[{id:'12',media:'99',caption:'Instagram fixture',body:'Instagram two'}]:[])
      ]}});
    }
    if(url.pathname.endsWith('/dialogs/new'))return ok({sources:[{id:'fixture-whatsapp',label:'Fixture WhatsApp'}]});
    if(url.pathname.endsWith('/dialogs/preferences'))return ok({channel:'',agent:'',state:'',lifecycle:'all'});
    if(url.pathname.endsWith('/integrations/instagram/dialogs'))return route.fulfill({json:url.searchParams.has('queue_revision')?{revision:'a'.repeat(64)}:{dialogs:[],next_offset:null}});
    if(url.pathname.endsWith('/dialogs'))return ok({dialogs:[],agents:[],channels:[],total_count:url.searchParams.get('unread_only')==='1'?17:457,unread_results_count:17,unread_count:0,next_offset:null});
    return ok({});
   });
   await page.goto('https://dialog-test.example/app?view=dialogs');
   await page.evaluate(()=>{
     const view=document.querySelector('#view-dialogs');
     view.classList.add('active');view.style.display='block';
     document.querySelectorAll('aside').forEach(node=>node.style.display='none');
     document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';
   });
   for(const name of ['tenant-operator-i18n','tenant-comment-publications','tenant-instagram-comments','tenant-instagram-dialogs','tenant-zernio-trial','tenant-operator-dialogs','tenant-dialog-new-chat'])
     await page.addScriptTag({path:path.join(root,'docs/'+name+'.js')});
   const modes=page.locator('#operatorInboxModes button[data-inbox-tab]');
   const chats=modes.nth(0),unread=modes.nth(1),tiktok=modes.nth(2),comments=modes.nth(3);
   await comments.waitFor();
   await unread.locator('[data-unread-results-count]').waitFor();
   assert.deepEqual(await modes.allTextContents(),['Çatlar','Oxunmamış17','TikTok şərhləri','Instagram şərhləri']);
   assert.equal(await unread.getAttribute('aria-pressed'),'false');
   assert.equal(await unread.getAttribute('aria-label'),'Oxunmamış · 17');
   assert.equal(await chats.getAttribute('aria-pressed'),'true');
   {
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
     assert.equal(await page.locator('#operatorInboxModes').evaluate(bar=>getComputedStyle(bar).scrollbarWidth),'none');
     assert.equal(await page.locator('#operatorInboxModes').evaluate(bar=>getComputedStyle(bar).overflowX),'auto');
   }
   if(width===360){
     const bar=page.locator('#operatorInboxModes');
     await bar.evaluate(el=>el.style.maxWidth='190px');
     assert(await bar.evaluate(el=>el.scrollWidth>el.clientWidth));
     await chats.focus();await chats.press('End');
     assert.equal(await page.locator(':focus').getAttribute('data-inbox-tab'),'instagram');
     await page.waitForFunction(()=>document.querySelector('#operatorInboxModes').scrollLeft>0);
     await bar.evaluate(el=>el.style.removeProperty('max-width'));
   }
   const filter=page.locator('#operatorFiltersToggle');
   assert.equal(await filter.evaluate(button=>getComputedStyle(button).borderRadius),'8px');
   await filter.click();await page.locator('#operatorAdvanced').waitFor();
   assert.equal(await filter.getAttribute('aria-expanded'),'true');
   await filter.click();assert.equal(await filter.getAttribute('aria-expanded'),'false');
   await chats.focus();await chats.press('ArrowRight');
   assert.equal(await page.locator(':focus').getAttribute('data-inbox-tab'),'unread');
   await unread.press('Enter');
   await page.waitForFunction(()=>document.querySelector('[data-unread-results-count]')?.textContent==='17');
   assert.equal(await page.locator('#operatorResultsCount').isVisible(),false);
   assert.match(await unread.getAttribute('aria-label'),/ · 17$/);
   assert.equal(await unread.locator('[data-unread-results-count]').isVisible(),true);
   assert.equal(await unread.getAttribute('aria-pressed'),'true');
   await unread.press('ArrowRight');await tiktok.press('Enter');
   assert.equal(await tiktok.getAttribute('aria-pressed'),'true');
   assert.equal(await unread.locator('[data-unread-results-count]').count(),0);
   await page.locator('section[data-comment-provider="tiktok"]').waitFor();
   const search=page.locator('#operatorSearch'),publication=page.getByRole('button',{name:/TikTok fixture/});
   await search.waitFor();
   await filter.waitFor();
   await publication.waitFor();
   await search.fill('no matching title');
   await publication.waitFor({state:'hidden'});
   await search.fill('tiktok fixture');
   await publication.waitFor();
   assert.equal(await page.locator('section[data-comment-provider="instagram"]').count(),0);
   assert.equal(await tiktok.locator('.operator-comment-unread').count(),0);
   if(width===390||width===1440){
     await publication.click();
     const detail=page.locator('#operatorPublicationConversation');
     await detail.getByText('TikTok one',{exact:true}).waitFor();
     const tiktokLink=detail.locator('[data-publication-caption] a');
     await tiktokLink.waitFor({state:'hidden'});
     const captionToggle=detail.locator('.operator-publication-caption-trigger:visible');
     assert.equal((await captionToggle.textContent()).trim(),title);
     assert(await captionToggle.evaluate(button=>button.scrollWidth>button.clientWidth
       &&getComputedStyle(button).textOverflow==='ellipsis'&&getComputedStyle(button).whiteSpace==='nowrap'));
     await captionToggle.click();
     await tiktokLink.waitFor();
     await captionToggle.click();
     assert(await detail.locator('.operator-comment-reply-inline button:visible').first().isEnabled());
     assert.equal(await tiktokLink.textContent(),title);
     assert.equal(await tiktokLink.getAttribute('href'),permalink);
     const placeholder=detail.locator('.operator-comment-idle textarea');
     await placeholder.waitFor();
     assert(await placeholder.isDisabled());
     const history=detail.locator('.operator-chat-history');
     await history.evaluate(el=>{el.style.overflowY='scroll';el.firstElementChild.style.height='1200px';el.scrollTop=60;});
     await detail.locator('.operator-comment-bubble').filter({hasText:'TikTok one'}).click();
     await detail.locator('.operator-comment-quote-parent').getByText('TikTok one',{exact:true}).waitFor();
     const draft=detail.locator('.operator-publication-footer textarea');
     assert(!await placeholder.isVisible());
     await draft.fill('TikTok draft');
     const scroll=await history.evaluate(el=>el.scrollTop);
     assert(scroll>0);
     revision=1;
     await page.clock.fastForward(5*60*1000);
     await detail.getByText('TikTok two',{exact:true}).waitFor();
     assert.equal(await draft.inputValue(),'TikTok draft');
     assert.equal(await history.evaluate(el=>el.scrollTop),scroll);
     await detail.locator('.operator-comment-bubble').filter({hasText:'TikTok two'}).press('Enter');
     assert.equal(await draft.inputValue(),'');
     await detail.locator('.operator-comment-bubble').filter({hasText:'TikTok one'}).press('Enter');
     assert.equal(await draft.inputValue(),'TikTok draft');
     assert.equal(await detail.locator('.operator-comment-bubble').getByText('TikTok one',{exact:true}).count(),1);
     offline=width>900;
     await page.clock.fastForward(5*60*1000);
     if(width<900)offline=false;
     if(width>900){
       const retry=page.getByRole('button',{name:'Təkrar yoxla',exact:true});
       await retry.waitFor();
       offline=false; await retry.click();
       await retry.waitFor({state:'hidden'});
       assert.equal(await draft.inputValue(),'TikTok draft');
     }else await page.locator('[data-publications-back]').click();
   }
   await page.evaluate(()=>window.tenantOperator.setInstagramCommentUnread({head:9,unread:2}));
   assert.equal(await comments.locator('.operator-comment-unread').textContent(),'2');
   await comments.click();
   await page.locator('section[data-comment-provider="instagram"]').waitFor();
   await search.waitFor();
   await filter.waitFor();
   assert.equal(await page.locator('section[data-comment-provider="tiktok"]').count(),0);
   await page.evaluate(()=>window.tenantOperator.setInstagramCommentUnread({head:0,unread:0},9));
   assert.equal(await comments.locator('.operator-comment-unread').count(),0);
   await page.evaluate(()=>window.tenantOperator.setInstagramCommentUnread({head:9,unread:2}));
   assert.equal(await comments.locator('.operator-comment-unread').count(),0,'stale poll must not restore read total');
   assert.equal(await comments.getAttribute('aria-pressed'),'true');
   assert.equal(await chats.getAttribute('aria-pressed'),'false');
   if(width===390||width===1440){
     const post=page.getByRole('button',{name:/Instagram fixture/});
     await search.fill('Instagram fixture');await post.click();
     const detail=page.locator('#operatorPublicationConversation');
     await detail.getByText('Instagram one',{exact:true}).waitFor();
     const instagramLink=detail.locator('[data-publication-caption] a');
     await instagramLink.waitFor({state:'hidden'});
     assert.equal(await instagramLink.getAttribute('href'),'https://www.instagram.com/p/fixture/');
     await detail.locator('.operator-comment-bubble').filter({hasText:'Instagram one'}).click();
     const draft=detail.locator('textarea:visible');
     await draft.fill('Instagram draft');
     revision=2;
     await page.clock.fastForward(5*60*1000);
     await detail.getByText('Instagram two',{exact:true}).waitFor();
     assert.equal(await detail.locator('.operator-comment-bubble').getByText('Instagram one',{exact:true}).count(),1);
     assert.equal(await draft.inputValue(),'Instagram draft');
     await detail.locator('.operator-comment-bubble').filter({hasText:'Instagram two'}).press('Enter');
     assert.equal(await draft.inputValue(),'');
     await detail.locator('.operator-comment-bubble').filter({hasText:'Instagram one'}).press('Enter');
     assert.equal(await draft.inputValue(),'Instagram draft');
     if(width<900)await page.locator('[data-publications-back]').click();
   }
   {
     assert.equal((await modeStyle(comments)).bg,'rgb(217, 253, 211)');
     assert.notEqual((await modeStyle(chats)).bg,'rgb(217, 253, 211)');
   }
   await chats.focus();
   await chats.press('Enter');
   assert.equal(await chats.getAttribute('aria-pressed'),'true');
   assert.equal(await search.inputValue(),'');
   await page.close();
  }
  console.log('PASS dialogue list toolbar and tab styling at mobile and desktop widths, filter and keyboard switching');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
