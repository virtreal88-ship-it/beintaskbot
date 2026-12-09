const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const html=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const browserPath=process.env.CHROMIUM_EXECUTABLE_PATH;
(async()=>{
 const browser=await chromium.launch({executablePath:browserPath,headless:true});
 try{for(const width of [360,1440]){
  const page=await browser.newPage({viewport:{width,height:750},timezoneId:'Asia/Baku'});
  await page.clock.setFixedTime(new Date('2026-12-09T09:00:00+04:00'));
  await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html}):route.abort());
  await page.goto('https://fixture.test/app?view=dialogs');
  for(const f of ['tenant-operator-i18n.js','tenant-operator-dialogs.js'])
   await page.addScriptTag({path:path.resolve('docs',f)});
  await page.evaluate(()=>{
   tenantI18n.setLanguage('az');
   const area=document.createElement('section');area.id='date-fixture';
   area.style.cssText='position:fixed;z-index:9999;inset:0 auto auto 0;width:min(100vw,460px);background:white';
   area.innerHTML='<div class="operator-history-tools"><button id="operatorEarlier" type="button">Əvvəlki mesajlar</button></div><div id="date-history" style="height:150px;overflow:auto"></div>';
   document.body.append(area);
   const history=area.lastElementChild;
   for(const date of [7,8,9])for(let i=0;i<8;i++){
    const row=document.createElement('article');row.style.height='34px';
    row.dataset.messageAt='2026-12-0'+date+'T08:00:00+04:00';
    row.textContent='Message '+date+'-'+i;
    history.append(row);
   }
   tenantOperator.syncMessageDays(history);
   history.scrollTop=history.scrollHeight;
   area.querySelector('button').onclick=()=>{window.earlierWasClicked=true;};
  });
  const stamp=page.locator('#date-fixture .operator-history-date');
  const at=label=>page.waitForFunction(txt=>document.querySelector('#date-fixture .operator-history-date')?.textContent===txt,label);
  await at('Bu gün');
  const pos=await stamp.evaluate(n=>[getComputedStyle(n).fontWeight,n.getBoundingClientRect().x+n.offsetWidth/2,n.parentElement.clientWidth/2]);
  assert.equal(pos[0],'400');assert(Math.abs(pos[1]-pos[2])<1);
  await page.locator('#date-history').evaluate(n=>{n.querySelectorAll('article')[8].scrollIntoView({block:'start'});});
  await at('Dünən');
  await page.locator('#date-history').evaluate(n=>{n.scrollTop=0;});
  await at('07.12.2026');
  await page.locator('#operatorEarlier').press('Enter');assert.equal(await page.evaluate(()=>window.earlierWasClicked),true);
  await page.locator('#date-history').evaluate(n=>{n.scrollTop=n.scrollHeight;});
  await at('Bu gün');
  await page.locator('#date-history').evaluate(n=>{n.replaceChildren();tenantOperator.syncMessageDays(n);});
  await stamp.waitFor({state:'hidden'});
  await page.close();
 }
 console.log('PASS centered regular-weight date (today, yesterday, older, return, empty) and history button at 360/1440');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
