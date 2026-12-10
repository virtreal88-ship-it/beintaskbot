/* Real list renderer; synthetic read-only pages, no production/customer traffic. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs');
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const tenant='00000000-0000-4000-8000-000000000101',channel='00000000-0000-4000-8000-000000000201';
const profile={member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true,permissions:['dialogs']},
  capabilities:{modules:{dialogs:true},dialog_company_binding:true}};
const savedFilters={channel:'connect:'+channel,agent:'unassigned',state:'manual',lifecycle:'all'};
const dialogs=Array.from({length:35},(_,index)=>({provider:'connect',channel_id:channel,channel_name:'Saved source',
  lead_id:1000+index,conversation_id:`99410000${String(index).padStart(3,'0')}@s.whatsapp.net`,
  customer_kind:'contact',customer_name:`Synthetic customer ${String(index+1).padStart(2,'0')}`,
  state:'human',display_state:'manual',can_send:false,available_actions:[],avatar_status:'unavailable',
  last_message_text:'Synthetic preview retained while another page loads.',last_message_type:'text',
  last_message_at:new Date(Date.UTC(2026,11,9,8,35-index)).toISOString()}));
function deferred(){let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};}
function startedRequest(gate,label){
  let timer;
  return Promise.race([gate.promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error(label+' did not start')),7000);})])
    .finally(()=>clearTimeout(timer));
}
const afterPaint=page=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));

(async()=>{
  const browser=await chromium.launch({args:['--no-sandbox'],...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{})});
  try{for(const width of [390,1440]){
    const page=await browser.newPage({viewport:{width,height:760}});
    page.setDefaultTimeout(7000);
    const errors=[],calls=[],writes=[];
    page.on('pageerror',error=>errors.push(error.message));
    const prefs=deferred(),prefsStarted=deferred();
    const responses=[deferred(),deferred(),deferred()],started=[deferred(),deferred(),deferred()];
    try{
      await page.route('**/*',async route=>{
        const request=route.request(),url=new URL(request.url());
        if(url.pathname==='/app')return route.fulfill({contentType:'text/html',body:html});
        if(!url.pathname.startsWith('/api/platform/'))return route.abort();
        if(request.method()!=='GET'){
          writes.push({method:request.method(),path:url.pathname});
          return route.fulfill({status:403,json:{success:false,error:'Read-only fixture'}});
        }
        let result={};
        if(url.pathname.endsWith('/dialogs/preferences')){
          prefsStarted.resolve();await prefs.promise;result=savedFilters;
        }else if(url.pathname.endsWith('/dialogs')&&!url.searchParams.has('colleague_options')){
          const index=calls.length,query=Object.fromEntries(url.searchParams);
          calls.push(query);started[index]?.resolve();
          if(index<responses.length)await responses[index].promise;
          const offset=Number(query.offset)||0,size=Number(query.page_size)||50;
          result={dialogs:dialogs.slice(offset,offset+size),channels:[{id:'connect:'+channel,name:'Saved source'}],
            agents:[],total_count:dialogs.length,next_offset:offset+size<dialogs.length?offset+size:null};
        }
        return route.fulfill({json:{success:true,result}});
      });
      await page.goto('https://fixture.test/app?view=dialogs&lang=ru');
      await page.evaluate(profile=>{
        document.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.id==='view-dialogs'));
        window.tenantProfileSnapshot=profile;
      },profile);
      // The production shell supplies the mobile #operatorListScroll layout.
      for(const file of ['tenant-search-inputs.js','tenant-operator-i18n.js','tenant-view-demand.js','tenant-chakra-ui.js','tenant-operator-dialogs.js'])
        await page.addScriptTag({path:file==='tenant-operator-dialogs.js'&&process.env.DIALOG_LIST_SCRIPT||path.join(docs,file)});
      const list=page.locator('#operatorRows'),rows=list.locator(':scope > [data-open-operator]');
      const progress=page.locator('#operatorSearchLoading'),notice=page.locator('#operatorNotice');
      const count=page.locator('#operatorResultsCount'),more=page.locator('#operatorMore');
      await startedRequest(prefsStarted,'preferences');
      assert.equal(calls.length,0,'the saved source/filter is restored before the first list request');
      assert.equal(await rows.count(),0);
      assert.equal(await progress.isVisible(),true,'cold preference wait has neutral progress');
      assert.equal((await progress.textContent()).trim(),'Загрузка…');
      assert.equal(await notice.textContent(),'','normal startup must not populate the red error notice');
      assert.equal(await count.isVisible(),false);
      prefs.resolve();await startedRequest(started[0],'first page');
      assert.equal(await progress.isVisible(),true,'progress remains visible while the first filtered page waits');
      assert.equal((await progress.textContent()).trim(),'Загрузка…');
      assert.equal(await notice.textContent(),'');
      assert.equal(await rows.count(),0,'pending response has not disclosed a fabricated list');

      responses[0].resolve();await rows.nth(19).waitFor();await afterPaint(page);
      assert.equal(await rows.count(),20);
      assert.equal(await progress.isVisible(),false);
      assert.equal(await more.isVisible(),true);
      assert.match(await count.textContent(),/35/);
      await page.waitForTimeout(250);
      assert.equal(calls.length,1,'the first page does not automatically load the remaining dialogs');
      await page.evaluate(()=>{window.pagingNodes=[...document.querySelectorAll('#operatorRows > [data-open-operator]')];});
      const stableFirstTwenty=()=>page.evaluate(()=>window.pagingNodes.every((node,index)=>
        node.isConnected&&node===document.querySelectorAll('#operatorRows > [data-open-operator]')[index]));
      const rememberPosition=()=>page.evaluate(()=>{
        const nodes=[...document.querySelectorAll('#operatorRows > [data-open-operator]')];
        const scroller=matchMedia('(max-width:900px)').matches?document.querySelector('#operatorListScroll'):document.querySelector('#operatorRows');
        nodes[4].focus({preventScroll:true});
        window.pagingPosition={focus:nodes[4],scroll:scroller.scrollTop,top:nodes[4].getBoundingClientRect().top};
        return {scroll:scroller.scrollTop,range:scroller.scrollHeight-scroller.clientHeight};
      });
      const checkPosition=async()=>{
        const state=await page.evaluate(()=>{
          const old=window.pagingPosition,scroller=matchMedia('(max-width:900px)').matches?document.querySelector('#operatorListScroll'):document.querySelector('#operatorRows');
          return {focus:document.activeElement===old.focus,scroll:scroller.scrollTop-old.scroll,
            top:old.focus.getBoundingClientRect().top-old.top};
        });
        assert(state.focus,'a focused existing row keeps its node and focus after More completes');
        assert(Math.abs(state.scroll)<=1,`list scroll changed by ${state.scroll}px`);
        assert(Math.abs(state.top)<=1,`existing row anchor changed by ${state.top}px`);
      };

      await list.hover();await page.mouse.wheel(0,200);await afterPaint(page);
      await more.click();await startedRequest(started[1],'second page');await afterPaint(page);
      const firstPosition=await rememberPosition();
      assert(firstPosition.range>0&&firstPosition.scroll>0,
        `the pagination scenario exercises a scrolled list (${width}px: ${JSON.stringify(firstPosition)})`);
      assert.equal(await rows.count(),20);
      assert(await stableFirstTwenty(),'loading More leaves the first twenty cards mounted');
      assert.equal(await progress.isVisible(),false,'appending a page does not show the cold-start progress');
      responses[1].resolve();await rows.nth(29).waitFor();await afterPaint(page);
      assert.equal(await rows.count(),30);
      assert(await stableFirstTwenty(),'More appends ten cards without recreating the first twenty');
      await checkPosition();
      await page.waitForTimeout(250);
      assert.equal(calls.length,2,'the final page still requires another More click');
      assert.equal(await more.isVisible(),true);

      await more.click();await startedRequest(started[2],'third page');await afterPaint(page);await rememberPosition();
      responses[2].resolve();await rows.nth(34).waitFor();await afterPaint(page);
      assert.equal(await rows.count(),35);
      assert(await stableFirstTwenty(),'the final short page also preserves the original ten cards');
      await checkPosition();
      assert.equal(await more.isVisible(),false,'More disappears only when the server has no next offset');
      await page.waitForTimeout(250);
      assert.deepEqual(calls.map(query=>Number(query.offset)),[0,20,30]);
      assert.deepEqual(calls.map(query=>query.page_size),['20','10','10']);
      for(const query of calls){
        for(const [key,value] of Object.entries(savedFilters))assert.equal(query[key],value,`saved ${key} persists on every page`);
      }
      const text=await list.textContent();
      for(let index=1;index<=35;index++)
        assert.equal(text.split(`Synthetic customer ${String(index).padStart(2,'0')}`).length-1,1,'every dialog appears once');
      assert.equal(await notice.textContent(),'');
      assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);
    }finally{
      prefs.resolve();responses.forEach(response=>response.resolve());await page.close();
    }
  }
  console.log('PASS: saved filters, neutral cold progress, 20→30→35 on More, retained DOM/focus/scroll; mobile/desktop');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
