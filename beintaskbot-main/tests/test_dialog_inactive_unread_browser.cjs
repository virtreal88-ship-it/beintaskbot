const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const root=path.join(__dirname,'..'), pageHtml=fs.readFileSync(path.join(root,'docs/tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const digest='a'.repeat(64), source='00000000-0000-0000-0000-000000000123';
(async()=>{
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,headless:true});
try{
  const page=await browser.newPage({viewport:{width:390,height:800}});
  page.setDefaultTimeout(8000);
  await page.clock.install();
  const account={tenant_id:'scope-one',telegram_id:33,role:'owner',active:true};
  let igFail=false,ttFail=false,release,held=null,blockSearch=false,ttUnread=4;const reads=[],writes=[],providerReads=[];
  const capabilities={modules:{dialogs:true},instagram_inbox:'fixture-instagram',tiktok_zernio_read:{source_id:source,dialogs:true}};
  const wait=new Promise(r=>release=r);
  const ig=(id,title,unread)=>({id,title,unread,updated:Date.now()*1000,work:{source_revision:digest,state:'waiting'}});
  const tt=(thread,display_name,unread_count)=>({thread,peer:{verified:true,display_name},unread_count,journal_source_revision:digest,last_message_at:'2026-12-17T16:00:00Z'});
  await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url()),q=url.searchParams;
    if(request.isNavigationRequest())return route.fulfill({contentType:'text/html',body:pageHtml});
    if(request.method()!=='GET')writes.push(url.pathname);
    const json=value=>route.fulfill({json:value}),ok=result=>json({success:true,result});
    if(url.pathname.endsWith('/me'))return json({member:account,capabilities});
    if(url.pathname.endsWith('/preferences'))return ok({lifecycle:'all'});
    if(url.pathname.includes('/instagram/dialogs')){
      if(q.has('queue_revision'))return json({revision:digest});
      providerReads.push('instagram');
      if(igFail)return route.fulfill({status:403,json:{}});
      return json({dialogs:[ig('ig1','Match Instagram',2),ig('ig2','Other Instagram',9),ig('ig3','Match read',0)],next_offset:null});
    }
    if(url.pathname.includes('/tiktok/zernio/dialogs')){
      providerReads.push('tiktok');
      if(ttFail)return route.fulfill({status:403,json:{}});
      const unread=q.has('unread_only');
      return json({dialogs:[tt('tt1','Match TikTok',ttUnread),tt('tt2','Other TikTok',5),...(!unread?[tt('tt3','Match read',0)]:[])],next_before:'next'});
    }
    if(url.pathname.endsWith('/dialogs')){
      if(q.has('colleague_options')){
        assert.equal(q.has('include_unread_count'),false);
        return ok({operators:[]});
      }
      assert.equal(q.get('include_unread_count'),'1');
      assert(q.get('expected_tenant_id'));
      assert(q.get('expected_user_id'));
      reads.push([q.get('search'),q.has('unread_only')]);
      if(blockSearch&&q.get('search')==='absent'){held=true;await wait;}
      const sources=(q.get('sources')||'').split(',').filter(Boolean);
      const count=account.tenant_id==='scope-two'||sources.length&&!sources.includes('connect')||q.get('search')==='absent'?0:q.get('search')==='Match'?2:4;
      return ok({dialogs:[],agents:[],channels:[],unread_results_count:count,unread_count:99,total_count:q.has('unread_only')?count:510,next_offset:null});
    }
    return ok({});
  });
  await page.goto('https://dialog-test.example/app?view=dialogs');
  await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');});
  for(const name of ['tenant-operator-i18n','tenant-instagram-dialogs','tenant-zernio-trial','tenant-operator-dialogs'])await page.addScriptTag({path:path.join(root,'docs/'+name+'.js')});
  const unread=page.locator('[data-inbox-tab=unread]'),badge=unread.locator('[data-unread-results-count]'),search=page.locator('#operatorSearch');
  const count=value=>page.waitForFunction(value=>document.querySelector('[data-unread-results-count]')?.textContent===value,value);
  await count('8+'); // 4 native cards + 2 IG + 2 visible TT; not global unread 99.
  assert.equal(await unread.getAttribute('aria-pressed'),'false');
  assert.equal(await page.locator('#operatorResultsCount').isVisible(),true);
  assert.match(await page.locator('#operatorResultsCount').innerText(),/Tapıldı: 516\+/);
  assert(!reads.some(([,active])=>active),'no speculative unread list call');
  await search.fill('Match'); await count('4+'); // filter uses real IG/TT matching card predicates
  await unread.click(); await count('4+');assert.equal(await unread.getAttribute('aria-pressed'),'true');
  assert.equal(await page.locator('#operatorResultsCount').isVisible(),false);
  await page.locator('[data-inbox-tab=chats]').click();await count('4+');
  const beforeFocus=[reads.length,providerReads.length];
  await unread.focus();
  assert.deepEqual([reads.length,providerReads.length],beforeFocus,'inactive focus does not fetch');
  const sourceChoice=async checked=>{
    await page.locator('#operatorFiltersToggle').click();
    await page.locator('#operatorSourceTrigger').click();
    for(const [key,value] of checked)await page.locator('[data-source-filter="'+key+'"]').setChecked(value);
    await page.locator('#operatorFiltersToggle').click();
  };
  await sourceChoice([['tiktok',true]]); await count('1+');
  assert.equal(await unread.getAttribute('aria-pressed'),'false');
  await sourceChoice([['instagram',true],['tiktok',false]]);await count('1');
  await sourceChoice([['tiktok',true],['instagram',false]]); await count('1+');
  ttUnread=0;
  await page.clock.fastForward(60_000);
  await page.waitForFunction(()=>!document.querySelector('[data-unread-results-count]'));
  ttUnread=4;
  await page.clock.fastForward(60_000);
  await count('1+');
  await sourceChoice([['',true]]);await count('4+');
  igFail=true;ttFail=true;blockSearch=true;await search.fill('absent');
  assert.equal(await badge.count(),0,'input removes old count before the debounced request');
  await page.waitForFunction(()=>!document.querySelector('[data-unread-results-count]'));
  assert.equal(await badge.count(),0,'old filter results must disappear during transition');
  release();
  await page.waitForTimeout(1100);
  assert.equal(await badge.count(),0,'zero partial/unavailable must not appear exact');
  assert.equal(writes.filter(p=>!p.endsWith('/preferences')).length,0,'badge must not mutate or mark dialogue read');
  assert(held,'test reached the held new scope');
  const switched={...account,tenant_id:'scope-two',telegram_id:44};
  Object.assign(account,switched);
  await page.evaluate(({member,capabilities})=>{
    document.dispatchEvent(new Event('tenant-auth-pending'));
    document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{member,capabilities}}));
  },{member:switched,capabilities:{modules:{dialogs:true}}});
  await count('0'); // legitimate exact zero for the newly authorized native-only scope
  assert.equal(await unread.getAttribute('aria-pressed'),'false');

  console.log('PASS inactive/active scoped aggregate, honest TikTok +, filtered Instagram, stale and unknown suppression, no extra read/write');
}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
