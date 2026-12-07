const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');
// Theme switches animate some inherited colors. Poll the exact final color before
// asserting, rather than sampling an intermediate transition frame.
async function assertSettledColor(locator, expected, message) {
  const element = await locator.elementHandle();
  await locator.page().waitForFunction(
    ({element, expected}) => getComputedStyle(element).color === expected,
    {element, expected},
    {timeout: 5000}
  );
  assert.equal(await locator.evaluate(el => getComputedStyle(el).color), expected, message);
}
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{for(const width of [320,390,1440]){const page=await browser.newPage({viewport:{width,height:900},timezoneId:'Asia/Baku'});const errors=[];page.on('pageerror',error=>errors.push(error.stack||error.message));const shell=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
// Give production browser storage APIs a real origin, without contacting a tenant.
await page.route('**/*',route=>route.request().url()==='https://fixture.test/app'?route.fulfill({contentType:'text/html',body:shell}):route.abort());await page.goto('https://fixture.test/app');
await page.evaluate(()=>{
  document.documentElement.lang='ru';
  localStorage.setItem('tenant-app-theme','light');
  document.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.id==='view-tasks'));
  document.getElementById('nativeTasksList').closest('.panel').hidden=true;
  document.getElementById('tasksList').closest('.panel').hidden=false;
  document.getElementById('nativeTaskViewControls').hidden=true;
  document.getElementById('kommoTaskViewControls').hidden=false;
  document.getElementById('taskFeedSource').value='kommo';
  document.getElementById('aiDashboard')?.remove();
  window.tenantViewDemand={watch(){}};
  window.tenantI18n={language:'ru',t:key=>key};
});
await page.addStyleTag({content:fs.readFileSync('ui/src/app-theme.css','utf8')});await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});await page.waitForFunction(()=>typeof window.tenantChakraCRM?.renderTasks==='function').catch(error=>{throw new Error('Task fixture boot failed: '+errors.join('; ')+'; '+error.message);});assert.deepEqual(errors,[],'task bundle initializes without browser errors');await page.evaluate(()=>{window.tenantChakraCRM.renderTasks([{id:'1',text:'Исходное описание задачи',display_title:'Cavab gözlənilir',task_type_name:'Cavab gözlənilir',deal_title:'Vusal Market',contact_name:'Vusal Market',phone:'+994000000000',deal_readable:true,responsible_name:'Hüseyn',due_at:new Date().toISOString(),status:'open'},{id:'2',text:'Проверить настройку',due_at:'2026-01-01T12:00:00Z',status:'open'}],{source:'kommo',complete:true,labels:{open:'Открыта',completed:'Завершена',due:'Срок',complete:'Завершить'},onOpen:id=>{window.openedTask=id},canOpenContact:row=>row.deal_readable===true,onOpenContact:id=>{window.openedContact=id}})});await page.locator('[data-task-card]').first().waitFor();assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));const compact=page.locator('[data-task-card]').filter({has:page.locator('[data-task-open-surface="1"]')});
assert.equal(await compact.getByRole('button',{name:'Завершить',exact:true}).count(),0);
assert.equal(await compact.getByText('Открыта',{exact:true}).count(),0);
const source=compact.locator('[data-task-source-label]');
assert.equal(await source.innerText(),'Kommo');
assert.equal(await source.evaluate(node=>getComputedStyle(node).position),'absolute');
const cardSurface=compact.locator('[data-task-open-surface="1"]');
const [surfaceBox,badgeBox]=await Promise.all([cardSurface.boundingBox(),source.boundingBox()]);
assert.ok(surfaceBox.y+surfaceBox.height-(badgeBox.y+badgeBox.height)<24&&surfaceBox.x+surfaceBox.width-(badgeBox.x+badgeBox.width)<24);
const bodyBox=await cardSurface.locator('[data-task-description]').boundingBox();
assert.ok(bodyBox.y+bodyBox.height<=badgeBox.y,'source badge must not overlap the description');
const client=page.locator('[data-task-contact-open="1"]');assert.equal(await client.evaluate(el=>getComputedStyle(el).textDecorationLine),'none');assert.equal(await page.locator('[data-task-open-surface="1"] [data-task-description]').innerText(),'Исходное описание задачи');const description=page.locator('[data-task-open-surface="1"] [data-task-description]');assert.equal(await description.evaluate(el=>getComputedStyle(el).fontWeight),'400');await assertSettledColor(description,'rgb(24, 24, 27)','task description uses light theme ink');await page.evaluate(()=>document.documentElement.dataset.appTheme='dark');await assertSettledColor(description,'rgb(250, 250, 250)','task description follows dark theme ink');await page.evaluate(()=>document.documentElement.dataset.appTheme='light');await assertSettledColor(description,'rgb(24, 24, 27)','task description restores light theme ink');assert.equal(await client.innerText(),'Vusal Market · +994000000000');assert.equal((await page.locator('[data-task-card]').filter({has:client}).innerText()).split('Vusal Market').length-1,1);const titleBox=await page.locator('[data-task-flow-open="1"]').boundingBox();const clientBox=await client.boundingBox();assert(clientBox.y>=titleBox.y+titleBox.height-1,'client link must be on its own line below task');await assertSettledColor(client.locator('span'),'rgb(2, 132, 199)','client text must be blue, not task ink');await client.focus();await page.keyboard.press('Enter');assert.equal(await page.evaluate(()=>window.openedContact),'1');assert.equal(await page.evaluate(()=>!!window.openedTask),false);const clientTarget=await client.evaluate(el=>({height:el.getBoundingClientRect().height,minHeight:getComputedStyle(el).minHeight,padding:getComputedStyle(el).padding}));assert(clientTarget.height>=44,'client touch target must remain at least 44px in the shipped shell: '+JSON.stringify({width,...clientTarget}));assert.equal(await page.locator('[data-task-flow-open="1"]').innerText(),'Cavab gözlənilir');await page.locator('[data-task-flow-open="1"]').click();assert.equal(await page.evaluate(()=>window.openedTask),'1');assert.equal(await page.evaluate(()=>window.openedContact),'1');await page.getByRole('button',{name:'Таблица',exact:true}).click();assert.equal(await page.locator('[data-task-kanban]').count(),0);assert.ok(await page.getByRole('button',{name:'Завершить',exact:true}).count()>0);await page.getByRole('button',{name:'Канбан',exact:true}).click();await page.locator('[data-task-card]').first().waitFor();fs.mkdirSync('tests/artifacts/settings-layout',{recursive:true});await page.screenshot({path:'tests/artifacts/settings-layout/tasks-kanban-'+width+'.png',fullPage:true});assert.deepEqual(errors,[],'task interactions have no browser errors');await page.evaluate(()=>window.tenantChakraCRM.renderTasks([{id:'native-1',source:'native',text:'Описание внутренней задачи',due_at:new Date().toISOString(),status:'open'}],{source:'native',target:'tasksList',labels:{open:'Открыта',due:'Срок',text:'Задача'},onOpen:id=>{window.openedTask=id}}));
const native=page.locator('[data-task-open-surface="native-1"]');
const nativeDescription=native.locator('[data-task-description]');
await nativeDescription.waitFor();
assert.equal(await nativeDescription.innerText(),'Описание внутренней задачи');
assert.equal(await native.locator('[data-task-title]').count(),0);
assert.equal((await native.innerText()).split('Описание внутренней задачи').length-1,1);
await native.getByRole('button',{name:'Описание внутренней задачи',exact:true}).click();
assert.equal(await page.evaluate(()=>window.openedTask),'native-1');
await page.close();}console.log('PASS mobile/desktop bounded overflow, aligned task descriptions, and view switch');}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
