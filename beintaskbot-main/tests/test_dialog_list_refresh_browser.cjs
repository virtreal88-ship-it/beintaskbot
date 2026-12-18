/* Real dialog renderer, synthetic read-only APIs; no production/customer traffic. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs');
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const tenant='00000000-0000-4000-8000-000000000101',channel='00000000-0000-4000-8000-000000000201';
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true,permissions:['dialogs']},
  capabilities:{modules:{dialogs:true},dialog_company_binding:true}};
const direct={provider:'connect',channel_id:channel,channel_name:'WhatsApp',lead_id:41,
  conversation_id:'994100000777@s.whatsapp.net',customer_kind:'contact',customer_name:'Synthetic customer',
  state:'human',can_send:false,available_actions:[],avatar_status:'unavailable',last_message_at:'2026-12-09T08:00:00Z'};
const group={...direct,lead_id:42,conversation_id:'120363400000777@g.us',customer_kind:'group',customer_name:'Synthetic group'};
(async()=>{
  const browser=await chromium.launch({args:['--no-sandbox'],...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{})});
  try{for(const width of [390,1440]){
    const page=await browser.newPage({viewport:{width,height:900}});
    page.setDefaultTimeout(7000);
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    let mode='fail-once',secondSource=false,reads=0,nextOffset=null,freshCustomer='',pagedRestore=false,reorder=false;
    let pendingOlder=false,holdOlder=false,olderStarted,releaseOlder;const offsets=[];
    const olderRows=Array.from({length:28},(_,index)=>({...direct,lead_id:100+index,
      conversation_id:`synthetic-${index}@s.whatsapp.net`,customer_name:`Synthetic older ${index}`}));
    await page.route('**/*',async route=>{
      const request=route.request(),url=new URL(request.url());
      if(url.pathname==='/app')return route.fulfill({contentType:'text/html',body:html});
      if(!url.pathname.startsWith('/api/platform/'))return route.abort();
      if(url.pathname==='/api/platform/me')return route.fulfill({json:profile});
      let result={};
      if(url.pathname.endsWith('/dialogs')){
        reads++;offsets.push(Number(url.searchParams.get('offset'))||0);
        if(mode==='fail-once'){mode='complete';return route.abort('failed');}
        if(mode==='fail')return route.abort('failed');
        if(mode==='service')return route.fulfill({status:503,json:{success:false,error:'Synthetic service unavailable'}});
        const filtered=Boolean(url.searchParams.get('search'));
        const partial=mode==='partial';
        const freshDirect={...direct,customer_name:freshCustomer||direct.customer_name};
        const offset=offsets.at(-1),size=Number(url.searchParams.get('page_size')),pageRows=[group,freshDirect,...olderRows].slice(offset,offset+size);
        const groupsPending=partial||pendingOlder&&offset>0;
        if(holdOlder&&offset>0){holdOlder=false;await new Promise(resolve=>{releaseOlder=resolve;olderStarted();});}
        result={dialogs:filtered||partial?[freshDirect]:pagedRestore?pageRows:reorder?[{...freshDirect,last_message_at:'2026-12-09T08:01:00Z'},group]:[group,freshDirect],channels:[{id:'connect:'+channel,name:'WhatsApp'},...(secondSource?[{id:'operator_widget:fixture',name:'Website chat'}]:[])],agents:[],
          total_count:filtered?1:partial?463:464,next_offset:filtered||partial?null:pagedRestore?(offset+size<30?offset+size:null):nextOffset,...(groupsPending?{groups_pending:true}:{})};
        return route.fulfill({json:{success:true,result,cache_page:{field:'dialogs',
          hashes:result.dialogs.map(row=>crypto.createHash('sha256').update(JSON.stringify(row)).digest('hex')),
          context:'synthetic-list',reuse_context:false,online_only:true}}});
      }
      return route.fulfill({json:{success:true,result}});
    });
    await page.goto('https://fixture.test/app?view=dialogs');
    await page.evaluate(profile=>{
      document.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.id==='view-dialogs'));
      window.tenantProfileSnapshot=profile;
    },profile);
    for(const file of ['tenant-search-inputs.js','tenant-operator-i18n.js','tenant-request-coordinator.js','tenant-dialog-online-cache.js','tenant-operator-dialogs.js'])
      await page.addScriptTag({path:file==='tenant-operator-dialogs.js'&&process.env.DIALOG_LIST_SCRIPT||path.join(docs,file)});
    const list=page.locator('#operatorRows'),count=page.locator('#operatorResultsCount'),notice=page.locator('#operatorNotice');
    const rows=list.locator(':scope > [data-open-operator]');
    // A first-read transport failure retries promptly, rather than remaining blank for 30 seconds.
    await page.waitForFunction(()=>document.querySelector('#operatorRows')?.getAttribute('aria-busy')==='false');
    assert.equal(await rows.count(),0);
    assert.equal(await count.isVisible(),false,'no stale total is shown without an authorized snapshot');
    await rows.nth(1).waitFor({timeout:4500});
    assert.doesNotMatch(await notice.textContent(),/Failed to fetch/);
    assert.equal(reads,2,'one failed initial read is retried once');
    assert.match(await count.textContent(),/464/);assert.equal(await count.isVisible(),true);
    assert.equal(await notice.textContent(),'');
    await page.evaluate(()=>{
      window.originalCards=[...document.querySelectorAll('#operatorRows > [data-open-operator]')];
      window.originalAvatars=originalCards.map(card=>card.querySelector('.operator-row-avatar'));
      window.originalTitles=originalCards.map(card=>card.querySelector('.operator-row-title'));
    });
    reorder=true;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert(await page.evaluate(()=>{
      const cards=[...document.querySelectorAll('#operatorRows > [data-open-operator]')];
      return cards[0]===originalCards[1]&&cards[1]===originalCards[0]&&originalCards.every((card,index)=>
        card.querySelector('.operator-row-avatar')===originalAvatars[index]&&card.querySelector('.operator-row-title')===originalTitles[index]);
    }),'one new timestamp reorders existing cards without rebuilding their contents');
    reorder=false;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    await page.evaluate(()=>window.savedListNodes=[...document.querySelectorAll('#operatorRows > [data-open-operator]')]);
    const retained=()=>page.evaluate(()=>window.savedListNodes.every(node=>node.isConnected)&&
      window.savedListNodes.every((node,index)=>node===document.querySelectorAll('#operatorRows > [data-open-operator]')[index]));
    // Busy group authorization is partial data. The same query keeps its complete snapshot/count.
    mode='partial';const beforePartial=reads;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert(await retained(),'a temporarily omitted group is not removed and reinserted');
    assert.equal(await rows.count(),2);assert.match(await count.textContent(),/464/);
    mode='complete';
    await page.waitForFunction(()=>document.querySelector('#operatorNotice').textContent==='',{timeout:4500});
    assert.equal(reads,beforePartial+2,'partial group data triggers one existing bounded retry');
    assert(await retained());
    // A transient failure keeps a visible authorized snapshot, with bounded retries.
    mode='service';const beforeFailure=reads;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert(await retained());assert.equal(await rows.count(),2);assert.match(await count.textContent(),/464/);
    await page.waitForTimeout(3500);
    assert.equal(reads,beforeFailure+3,'a failing read gets at most two immediate retries');
    assert(await retained());
    mode='complete';nextOffset=20;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert.equal(await page.locator('#operatorMore').isVisible(),true);
    // Hidden/offline content is retained in memory only. It cannot reappear until a successful list read.
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-dialog-read-window-ended',{detail:{reason:'offline'}})));
    assert(await retained(),'suspension does not destroy the row nodes');
    assert.equal(await list.isVisible(),false);assert.equal(await count.isVisible(),false);
    assert.equal(await list.evaluate(node=>node.inert),true);
    assert.equal(await page.locator('#operatorMore').isVisible(),false);
    mode='fail-once';
    await page.evaluate(()=>window.tenantOperator.refresh(true,false,{listOnly:true}));
    assert.equal(offsets.at(-1),0,'a later page cannot reauthorize the concealed head');
    assert.equal(await list.isVisible(),false);
    await rows.nth(1).waitFor({timeout:4500});
    assert(await retained());assert.equal(offsets.at(-1),0);
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-dialog-read-window-ended',{detail:{reason:'offline'}})));
    nextOffset=null;
    mode='fail-once';
    await page.evaluate(()=>document.dispatchEvent(new Event('tenant-dialog-reauthorized')));
    await page.waitForFunction(()=>document.querySelector('#operatorRows').getAttribute('aria-busy')==='false');
    assert.equal(await list.isVisible(),false,'a failed refresh does not disclose concealed rows');
    assert.equal(await count.isVisible(),false,'the 464 total is concealed with its rows');
    await rows.nth(1).waitFor({timeout:4500});
    assert(await retained(),'fresh authorization reuses the same row nodes');
    assert.equal(await list.evaluate(node=>node.inert),false);assert.match(await count.textContent(),/464/);
    // Offline suspension conceals rows until the server verifies them again.
    // A fresh partial response authorizes its direct row, never the old group.
    await page.evaluate(()=>{
      window.concealedGroupNode=document.querySelector('#operatorRows > [data-open-operator]');
      Object.defineProperty(document,'hidden',{configurable:true,get:()=>window.listTestHidden===true});
      window.listTestHidden=true;window.dispatchEvent(new Event('offline'));
    });
    assert.equal(await list.isVisible(),false);
    freshCustomer=`Fresh authorized direct ${width}`;mode='partial';const beforeResume=reads;
    await Promise.all([
      page.waitForResponse(response=>new URL(response.url()).pathname==='/api/platform/ai/dialogs'),
      page.evaluate(()=>{window.listTestHidden=false;document.dispatchEvent(new Event('visibilitychange'));})
    ]);
    await page.waitForFunction(()=>document.querySelector('#operatorRows').getAttribute('aria-busy')==='false');
    assert.equal(await list.isVisible(),true,'fresh authorized direct rows appear without waiting for pending groups');
    assert.equal(await list.evaluate(node=>node.inert),false);
    assert.equal(await rows.count(),1);assert.match(await list.textContent(),new RegExp(freshCustomer));
    assert.doesNotMatch(await list.textContent(),/Synthetic group/,'a concealed group is not reauthorized by a partial response');
    assert.match(await count.textContent(),/463/,'the fresh response replaces the concealed total');
    assert.equal(await page.evaluate(()=>concealedGroupNode.isConnected),false,'the old unverified group is removed before revealing the partial list');
    mode='complete';await rows.nth(1).waitFor({timeout:4500});
    assert.equal(reads,beforeResume+2,'one complete retry restores the group');
    assert.match(await list.textContent(),/Synthetic group/);
    assert.match(await list.textContent(),new RegExp(freshCustomer));
    // Publishing the partial head must not lose the requested old page depth.
    pagedRestore=true;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert.equal(await rows.count(),20,'initial loading does not restore pages the user has not requested');
    await page.evaluate(()=>window.tenantOperator.refresh(true,false,{listOnly:true}));
    assert.equal(await rows.count(),30);
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-dialog-read-window-ended',{detail:{reason:'offline'}})));
    mode='partial';const beforePagedResume=reads;
    await page.evaluate(()=>window.tenantOperator.refresh(true,false,{listOnly:true}));
    assert.equal(offsets.at(-1),0);assert.equal(reads,beforePagedResume+1,'show the authorized partial head before reading old pages');
    assert.equal(await list.isVisible(),true);assert.equal(await rows.count(),1);
    assert.doesNotMatch(await list.textContent(),/Synthetic group|Synthetic older/);
    mode='complete';await page.waitForFunction(()=>document.querySelectorAll('#operatorRows > [data-open-operator]').length===30);
    assert.deepEqual(offsets.slice(-2),[0,20],'the complete retry restores the prior depth from freshly authorized pages');
    assert.equal(reads,beforePagedResume+3);assert.match(await list.textContent(),/Synthetic older 27/);
    // A complete head is also shown before a slow or incomplete older page.
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-dialog-read-window-ended',{detail:{reason:'offline'}})));
    pendingOlder=true;holdOlder=true;
    const heldOlder=new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(new Error('The requested older page was not restored')),7000);
      olderStarted=()=>{clearTimeout(timeout);resolve();};
    });
    const beforeDeferredRestore=reads;
    await page.evaluate(()=>{window.deferredListRead=window.tenantOperator.refresh(true,false,{listOnly:true});});
    await heldOlder;
    assert.equal(await list.isVisible(),true,'a complete fresh head never waits for the old depth');
    assert.equal(await rows.count(),20);assert.doesNotMatch(await list.textContent(),/Synthetic older 27/);
    releaseOlder();
    await page.evaluate(()=>window.deferredListRead);
    await page.waitForFunction(()=>document.querySelector('#operatorRows').getAttribute('aria-busy')==='false');
    assert.equal(await list.isVisible(),true);assert.equal(await rows.count(),20,'an incomplete older page leaves the fresh head visible');
    pendingOlder=false;
    await page.waitForFunction(()=>document.querySelectorAll('#operatorRows > [data-open-operator]').length===30);
    assert.deepEqual(offsets.slice(-5),[0,0,20,0,20]);
    assert.equal(reads,beforeDeferredRestore+5,'only the already requested depth is restored after the held page');
    pagedRestore=false;
    // A failed new filter cannot keep showing rows/count from the old query.
    mode='fail-once';
    await page.locator('#operatorSearch').click();
    await Promise.all([
      page.waitForRequest(request=>new URL(request.url()).searchParams.get('search')==='New filter'),
      page.locator('#operatorSearch').fill('New filter')
    ]);
    await page.waitForFunction(()=>document.querySelector('#operatorRows').getAttribute('aria-busy')==='false');
    assert.equal(await list.isVisible(),false);assert.equal(await count.isVisible(),false);
    await rows.first().waitFor({timeout:4500});
    assert.equal(await rows.count(),1);assert.doesNotMatch(await list.textContent(),/Synthetic group/);
    // A previous complete snapshot may not cross a filter boundary even on a partial response.
    mode='partial';
    await page.locator('#operatorSearch').fill('Different query');
    await page.waitForFunction(()=>document.querySelectorAll('#operatorRows > [data-open-operator]').length===1);
    assert.doesNotMatch(await list.textContent(),/Synthetic group/);
    assert.match(await count.textContent(),/1/);
    mode='complete';
    await page.waitForFunction(()=>document.querySelector('#operatorNotice').textContent==='',{timeout:4500});
    const sourceIcon=rows.first().locator('svg[aria-label="WhatsApp"]');
    assert.equal(await sourceIcon.count(),1);
    assert.equal(await sourceIcon.isVisible(),false,'one available source needs no icon');
    secondSource=true;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert.equal(await sourceIcon.isVisible(),true,'a second available source shows the row source even under an active search');
    secondSource=false;
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    assert.equal(await sourceIcon.isVisible(),false,'removing the second source hides the icon');
    const beforeTabReturn=reads;
    const rowBeforeTabReturn=await rows.first().elementHandle();
    await page.evaluate(()=>{
      window.listTestHidden=true;document.dispatchEvent(new Event('visibilitychange'));
      window.listTestHidden=false;document.dispatchEvent(new Event('visibilitychange'));
      document.dispatchEvent(new Event('tenant-dialog-reauthorized'));
    });
    assert.equal(await list.isVisible(),true,'search results remain visible during a normal tab return');
    assert.equal(await page.locator('#operatorSearchLoading').isVisible(),false);
    assert.equal(await rows.first().evaluate((row,prior)=>row===prior,rowBeforeTabReturn),true);
    assert.equal(reads,beforeTabReturn,'unchanged search does not request the list again');
    // A scheduled transport retry cannot restore data after the actor loses dialog access.
    mode='fail';
    await page.evaluate(()=>window.tenantOperator.refresh(false,false,{listOnly:true}));
    const beforeRevocation=reads;
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{
      member:{...window.tenantProfileSnapshot.member,telegram_id:44},capabilities:{modules:{dialogs:false}}
    }})));
    assert.equal(await rows.count(),0);assert.equal(await count.isVisible(),false);
    await page.waitForTimeout(1400);
    assert.equal(reads,beforeRevocation,'revocation cancels the old actor retry');
    assert.deepEqual(errors,[]);
    await page.close();
  }
  console.log('PASS: list transport recovery, stable visible groups, fresh concealed partial rows, restored page depth, filter/actor isolation; mobile/desktop');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
