/* Called by native PG fixture; every browser request is intercepted. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs');
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const median=values=>[...values].sort((a,b)=>a-b)[Math.floor(values.length/2)];
(async()=>{
  assert(/^http:\/\/127\.0\.0\.1:\d+$/.test(process.env.DIALOG_BENCH_URL||''));
  const browser=await chromium.launch({headless:true,args:['--no-sandbox'],
    ...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{})});
  const samples=[];
  try{for(const actor of [11,33])for(let round=0;round<6;round++)for(const mode of (round%2?['after','before']:['before','after'])){
    const page=await browser.newPage({viewport:{width:390,height:800}});
    let timing,metrics,listCalls=0;const errors=[];
    page.on('pageerror',error=>errors.push(error.message));
    await page.route('**/*',async route=>{
      const url=new URL(route.request().url());
      if(url.pathname==='/app')return route.fulfill({contentType:'text/html',body:html});
      assert.equal(route.request().method(),'GET','fixture forbids writes');
      let result={};
      if(url.pathname.endsWith('/dialogs/preferences'))result={channel:'',agent:'',state:'',lifecycle:'active',sources:[]};
      else if(url.pathname.endsWith('/dialogs')){
        listCalls++;
        assert.equal(url.searchParams.get('page_size'),'20');
        const requestAt=await page.evaluate(()=>performance.now());
        const response=await fetch(process.env.DIALOG_BENCH_URL+`/?mode=${mode}&actor=${actor}`);
        const body=await response.json();metrics=body.fixture_metrics;
        timing={requestAt,responseAt:await page.evaluate(()=>performance.now())};
        return route.fulfill({json:{success:true,result:body.result}});
      }
      return route.fulfill({json:{success:true,result}});
    });
    await page.goto('https://fixture.test/app?view=dialogs&lang=ru');
    for(const file of ['tenant-operator-i18n.js','tenant-view-demand.js','tenant-operator-dialogs.js'])await page.addScriptTag({path:path.join(docs,file)});
    await page.evaluate(({tenant,actor})=>{
      document.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.id==='view-dialogs'));
      window.tenantProfileSnapshot={member:{tenant_id:tenant,telegram_id:actor,role:actor===11?'owner':'operator',active:true,permissions:['dialogs']},capabilities:{modules:{dialogs:true}}};
      const observer=new MutationObserver(()=>{
        if(document.querySelectorAll('#operatorRows > [data-open-operator]').length!==20)return;
        observer.disconnect();
        window.fixtureRowsAt=performance.now();
        requestAnimationFrame(()=>requestAnimationFrame(()=>{window.fixturePaintAt=performance.now();}));
      });
      observer.observe(document.body,{childList:true,subtree:true});
      window.fixtureEntryAt=performance.now();
      document.dispatchEvent(new CustomEvent('tenant-profile',{detail:window.tenantProfileSnapshot}));
    },{tenant:process.env.DIALOG_BENCH_TENANT,actor});
    await page.waitForFunction(()=>window.fixturePaintAt,null,{timeout:15000});
    const paint=await page.evaluate(()=>({at:window.fixturePaintAt,entry:window.fixtureEntryAt,rows:window.fixtureRowsAt}));
    assert.equal(await page.locator('#operatorRows > [data-open-operator]').count(),20);
    assert.equal(listCalls,1);assert.deepEqual(errors,[]);
    samples.push({actor,mode,round,entry_to_first_20_ms:paint.at-paint.entry,
      request_ms:timing.responseAt-timing.requestAt,transport_and_fixture_ms:timing.responseAt-timing.requestAt-metrics.work,
      render_ms:paint.at-timing.responseAt,dom_ms:paint.rows-timing.responseAt,...metrics});
    await page.close();
  }
  const reports=[];
  for(const actor of [11,33])for(const mode of ['before','after']){
    const rows=samples.filter(row=>row.actor===actor&&row.mode===mode&&row.round>0);
    reports.push({actor,mode,samples:rows.length,...Object.fromEntries(Object.keys(rows[0]).filter(key=>!['actor','mode','round'].includes(key)).map(key=>[key,Number(median(rows.map(row=>row[key]||0)).toFixed(2))]))});
  }
  console.log('FIRST_PAINT_NATIVE '+JSON.stringify(reports));
  const output=path.join(__dirname,'artifacts/whatsapp-first-list');fs.mkdirSync(output,{recursive:true});
  fs.writeFileSync(path.join(output,'benchmark.json'),JSON.stringify({reports,samples},null,2));
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
