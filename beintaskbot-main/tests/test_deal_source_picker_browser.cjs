const {chromium}=require('../.support-test-deps/node_modules/playwright');const fs=require('node:fs'),assert=require('node:assert/strict');const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{for(const width of [320,390,1080,1440])for(const colorScheme of ['light','dark']){const context=await browser.newContext({viewport:{width,height:950},colorScheme}),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));await page.addInitScript(installFixture,{});await page.addInitScript(installDeals,{saved:'native'});await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html()}):route.abort());await page.goto('https://fixture.test/app?view=deals&lang=ru');await page.waitForFunction(()=>dealFeedSource.value==='native'&&!dealFeedSource.disabled&&dealCount.textContent.includes('1'));
assert.equal(await page.locator('.deal-source-panel:visible').count(),1);await page.locator('#dealViewControls [data-deal-view-controls]').waitFor();assert.equal(await page.getByRole('button',{name:'Столбцы',exact:true}).count(),1);await page.selectOption('#dealFeedSource','kommo');await page.waitForFunction(()=>!dealFeedSource.disabled&&dealCount.textContent.includes('2 / 5'));await page.locator('#dealViewControls [data-deal-view-controls]').waitFor();
const boxes=await Promise.all(['#dealFeedSource','#dealSearch','#dealViewControls'].map(s=>page.locator(s).boundingBox()));
assert.equal(boxes[0].height,44);assert.equal(boxes[1].height,44);
if(width>=700){assert(Math.abs(boxes[0].y-boxes[1].y)<1);assert(Math.abs(boxes[0].y-boxes[2].y)<1);}
for(const name of ['Таблица','Kanban']){const button=page.getByRole('button',{name,exact:true});assert.equal((await button.innerText()).trim(),'');assert.equal(await button.locator('svg').count(),1);assert.equal(await button.getAttribute('title'),name);const box=await button.boundingBox();assert(box.width>=44&&box.height>=44);await button.click();assert.equal(await button.getAttribute('aria-pressed'),'true');}

const columnButton=page.getByRole('button',{name:'Столбцы',exact:true});assert.equal((await columnButton.innerText()).trim(),'');assert.equal(await columnButton.locator('svg').count(),1);await columnButton.click();await page.getByRole('button',{name:'Отмена',exact:true}).click();
await page.fill('#dealSearch','Alpha');await page.waitForFunction(()=>dealCount.textContent.includes('1 / 5'));assert.equal(await page.locator('.deal-source-panel:visible').count(),1);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.equal(await page.locator('[data-crm-sync-status]:visible').count(),0);
const counter=await page.locator('#dealCount').evaluate(n=>{const css=getComputedStyle(n);return [css.backgroundColor,css.borderTopWidth,css.paddingTop];});
assert.deepEqual(counter,['rgba(0, 0, 0, 0)','0px','0px']);
await page.evaluate(()=>{dealSourceFixture.job='running';tenantCrmSyncWatch()});await page.locator('[data-crm-sync-status="leads"]:visible').waitFor();await page.evaluate(()=>{dealSourceFixture.job='failed';tenantCrmSyncWatch()});await page.waitForFunction(()=>document.querySelector('[data-crm-sync-status="leads"]').dataset.failed==='true');await page.evaluate(()=>{dealSourceFixture.job='done';tenantCrmSyncWatch()});await page.waitForFunction(()=>document.querySelector('[data-crm-sync-status="leads"]').hidden);
fs.mkdirSync('tests/artifacts/deal-source',{recursive:true});await page.screenshot({path:`tests/artifacts/deal-source/${width}-${colorScheme}.png`,fullPage:true});assert.deepEqual(errors,[]);await context.close();}
for(const width of [390,1280]){
  const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(installFixture,{});
  await page.addInitScript(installDeals,{saved:'kommo',mode:'table',persist:true});
  await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html()}):route.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  const table=page.getByRole('button',{name:'Таблица',exact:true}),board=page.getByRole('button',{name:'Kanban',exact:true});
  await page.waitForFunction(()=>!dealFeedSource.disabled&&dealFeedSource.value==='kommo');
  await table.waitFor();
  assert.equal(await table.getAttribute('aria-pressed'),'true');
  await page.selectOption('#dealFeedSource','all');
  await page.waitForFunction(()=>!dealFeedSource.disabled&&dealFeedSource.value==='all'&&dealCount.textContent.includes('3 / 6'));
  assert.equal(await page.locator('#dealsList table').count(),1);
  assert.equal(await page.locator('#dealsList tr[data-deal-source="kommo"]').count(),2);
  assert.equal(await page.locator('#dealsList tr[data-deal-source="native"]').count(),1);
  assert.equal(await page.locator('[data-deal-view-controls]').count(),1);
  assert.deepEqual(await page.evaluate(()=>dealSourceFixture.posts),[{source:'all'}]);
  await board.click();
  await page.waitForFunction(()=>!dealFeedSource.disabled&&document.querySelector('[aria-label="Kanban"]')?.getAttribute('aria-pressed')==='true');
  assert.equal(await page.locator('#dealsList table').count(),0);
  assert.equal(await page.locator('#dealsList [data-horizontal-scroll]').count(),1);
  assert.equal(await page.locator('[data-kommo-stage-key="1:10"] [data-deal-source="kommo"]').count(),2);
  assert.equal(await page.locator('[data-native-pipeline="1"][data-native-stage="10"] [data-deal-source="native"]').count(),1);
  assert.deepEqual(await page.evaluate(()=>dealSourceFixture.posts),[{source:'all'},{mode:'kanban'}]);
  await page.reload();
  await page.waitForFunction(()=>!dealFeedSource.disabled&&dealFeedSource.value==='all'&&dealCount.textContent.includes('3 / 6'));
  assert.equal(await page.locator('[data-deal-view-controls]').count(),1);
  await page.evaluate(async()=>{window.tenantRequestCoordinator.reset();await window.tenantReloadProfile();});
  assert.equal(await page.locator('.deal-source-panel:visible').count(),1);
  assert.equal(await board.getAttribute('aria-pressed'),'true');
  await table.click();
  await page.waitForFunction(()=>!dealFeedSource.disabled&&!!document.querySelector('#dealsList table'));
  await board.click();
  await page.waitForFunction(()=>!dealFeedSource.disabled&&!!document.querySelector('#dealsList [data-horizontal-scroll]')&&!document.querySelector('#dealsList table'));
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  assert.deepEqual(errors,[]);
  await context.close();
}
for(const denied of ['native','kommo']){
  const context=await browser.newContext(),page=await context.newPage();
  await page.addInitScript(installFixture,{});
  await page.addInitScript(installDeals,{[denied+'Allowed']:false});
  await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html()}):route.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  await page.waitForFunction(denied=>!dealFeedSource.disabled&&dealFeedSource.value==='all'&&dealFeedSource.querySelector('option[value="'+denied+'"]').disabled,denied);
  await page.locator('[data-deal-source="'+(denied==='native'?'kommo':'native')+'"]').first().waitFor();
  assert.equal(await page.locator('[data-deal-source="'+denied+'"]').count(),0);
  assert.equal(await page.evaluate(denied=>dealSourceFixture.reads.includes('/api/platform/crm/'+(denied==='native'?'native/deals':'deals')),denied),false);
  await context.close();
}
{
  const context=await browser.newContext(),page=await context.newPage();
  await page.addInitScript(installFixture,{});
  await page.addInitScript(installDeals,{sameStage:true});
  await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html()}):route.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  const column=page.locator('#dealsList [data-combined-deal-stage]');
  await column.locator('[data-deal-source="native"]').waitFor();
  assert.equal(await column.count(),1);
  assert.equal(await column.locator('[data-deal-source="native"]').count(),1);
  assert.equal(await column.locator('[data-deal-source="kommo"]').count(),2);
  const stagesButton=page.getByRole('button',{name:'Столбцы',exact:true});
  const row=page.getByRole('dialog',{name:'Столбцы',exact:true}).locator('[data-pipeline-settings-id="1"] [data-stage-settings-id="10"]');
  const stage=row.getByRole('checkbox',{name:'New',exact:true});
  const save=page.getByRole('dialog').getByRole('button',{name:'Сохранить',exact:true});
  const headers=page.locator('#dealsList [data-deal-stage-header]');
  assert.equal(await headers.count(),1);
  await stagesButton.click();
  const settings=page.getByRole('dialog',{name:'Столбцы',exact:true});
  assert.equal(await settings.locator('[data-pipeline-settings-id]').count(),1);
  assert.equal(await settings.getByRole('checkbox',{name:/^new$/i}).count(),1);
  assert.equal(await row.locator('[draggable=true]').count(),0);
  assert.equal(await row.getByRole('button',{name:'Настроить этап',exact:true}).count(),0);
  await row.getByText('New',{exact:true}).click();
  await save.click();
  await stage.waitFor({state:'hidden'});
  assert.deepEqual(await page.evaluate(()=>[dealSourceFixture.hidden,dealSourceFixture.nativeHidden]),[['1:10'],[JSON.stringify(['1','10'])]]);
  assert.equal(await headers.count(),0);
  await page.reload();
  await stagesButton.click();
  assert.equal(await stage.isChecked(),false);
  assert.equal(await headers.count(),0);
  await row.getByText('New',{exact:true}).click();
  await save.click();
  await column.locator('[data-deal-source="native"]').waitFor();
  await page.selectOption('#dealFeedSource','native');
  await page.locator('#dealsList [data-native-pipeline="1"] [data-deal-source="native"]').waitFor();
  assert.equal(await page.locator('#dealsList [data-combined-deal-stage]').count(),0);
  await context.close();
}
console.log('PASS shared Deals workspace: All, scoped sources and pipelines, server-saved source/mode, Kanban and table in mobile and desktop');}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
