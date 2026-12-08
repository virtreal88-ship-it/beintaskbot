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
assert.equal(await compact.locator('[data-task-source-label]').count(),0);
const cardSurface=compact.locator('[data-task-open-surface="1"]');
const client=cardSurface.locator('[data-task-client]'),name=client.locator('[data-card-client-name]'),phone=client.locator('[data-card-client-phone]');
assert.equal(await cardSurface.locator('[data-task-contact-open]').count(),0);
assert.equal(await name.innerText(),'Vusal Market');
assert.equal(await phone.innerText(),'+994000000000');
await assertSettledColor(name,'rgb(24, 24, 27)','task customer uses dark ink');
assert.notEqual(await phone.evaluate(el=>getComputedStyle(el).color),await name.evaluate(el=>getComputedStyle(el).color),'phone is subdued');
const nameBox=await name.boundingBox(),phoneBox=await phone.boundingBox();
assert(phoneBox.y>=nameBox.y+nameBox.height-1&&phoneBox.y-nameBox.y<27,'compact name and phone stack');
const description=cardSurface.locator('[data-task-description]');
assert.equal(await description.innerText(),'Исходное описание задачи');
assert.equal(await description.evaluate(el=>getComputedStyle(el).fontWeight),'400');
await assertSettledColor(description,'rgb(24, 24, 27)','task description uses light theme ink');
await page.evaluate(()=>document.documentElement.dataset.appTheme='dark');
await assertSettledColor(description,'rgb(250, 250, 250)','task description follows dark theme ink');
await page.evaluate(()=>document.documentElement.dataset.appTheme='light');
await client.click();assert.equal(await page.evaluate(()=>window.openedTask),'1');
assert.equal(await page.evaluate(()=>window.openedContact),undefined);
assert.equal(await page.locator('[data-task-flow-open="1"]').innerText(),'Cavab gözlənilir');
await page.getByRole('button',{name:'Таблица',exact:true}).click();
assert.equal(await page.locator('[data-task-kanban]').count(),0);
assert.ok(await page.getByRole('button',{name:'Завершить',exact:true}).count()>0);
await page.evaluate(()=>window.openedTask='');
await page.locator('[data-task-open-surface="1"] [data-card-client-phone]').click();
assert.equal(await page.evaluate(()=>window.openedTask),'1','the same task opens from the phone in List');
await page.getByRole('button',{name:'Канбан',exact:true}).click();await page.locator('[data-task-card]').first().waitFor();fs.mkdirSync('tests/artifacts/settings-layout',{recursive:true});await page.screenshot({path:'tests/artifacts/settings-layout/tasks-kanban-'+width+'.png',fullPage:true});assert.deepEqual(errors,[],'task interactions have no browser errors');await page.evaluate(()=>window.tenantChakraCRM.renderTasks([{id:'native-1',source:'native',text:'Описание внутренней задачи',due_at:new Date().toISOString(),status:'open'}],{source:'native',target:'tasksList',labels:{open:'Открыта',due:'Срок',text:'Задача'},onOpen:id=>{window.openedTask=id}}));
const native=page.locator('[data-task-open-surface="native-1"]');
const nativeDescription=native.locator('[data-task-description]');
await page.evaluate(()=>{
 const fixture=[
  {id:'native-1',source:'native',display_title:'Задача',description:'Описание внутренней задачи',customer_name:'Native customer',customer_phone:'+12345678901',due_at:'2025-01-01T00:00:00Z',status:'open'},
  {id:'closed',source:'native',text:'Closed',due_at:'2025-01-01T00:00:00Z',status:'completed'},
  {id:'future',source:'native',text:'Future',due_at:'2099-01-01T00:00:00Z',status:'open'},
  {id:'empty',source:'native',display_title:'Задача',text:'',status:'open'}
 ];
 tenantChakraCRM.renderTasks(fixture,{source:'native',target:'tasksList',labels:{open:'Открыта',due:'Срок',text:'Задача'},onOpen:id=>{window.openedTask=id},onOpenContact:()=>{window.openedContact='unexpected'}});
});
await native.locator('[data-task-feed-overdue]').waitFor();
assert.equal(await native.locator('[data-task-feed-overdue]').evaluate(el=>getComputedStyle(el).color),'rgb(199, 55, 55)');
assert.equal(await page.locator('[data-task-open-surface="closed"] [data-task-feed-overdue], [data-task-open-surface="future"] [data-task-feed-overdue], [data-task-open-surface="empty"] [data-task-feed-overdue]').count(),0);
assert.equal(await page.locator('[data-task-open-surface="empty"] [data-task-title]').textContent(),'Задача','a task without another description keeps its name');
await native.locator('[data-card-client-name]').click();
assert.equal(await page.evaluate(()=>window.openedTask),'native-1');
assert.equal(await page.evaluate(()=>window.openedContact),undefined);

await nativeDescription.waitFor();
assert.equal(await nativeDescription.innerText(),'Описание внутренней задачи');
assert.equal(await native.locator('[data-task-title]').count(),0);
assert.equal((await native.innerText()).split('Описание внутренней задачи').length-1,1);
await native.getByRole('button',{name:'Описание внутренней задачи',exact:true}).click();
assert.equal(await page.evaluate(()=>window.openedTask),'native-1');
await page.close();}console.log('PASS mobile/desktop bounded overflow, aligned task descriptions, and view switch');}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
