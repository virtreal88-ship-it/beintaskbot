const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');const fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{for(const width of [390,1440]){const page=await browser.newPage({viewport:{width,height:900},timezoneId:'Asia/Baku'});await page.setContent('<html lang="ru"><body><div id="tasksList"></div></body></html>');await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});await page.evaluate(()=>{window.tenantI18n={language:'ru'};window.moves=[];window.tenantChakraCRM.renderTasks([{id:'1',text:'Test task',contact_name:'Client',phone:'+994000000000',due_at:new Date().toISOString(),status:'open'}],{source:'native',canMove:()=>true,onOpen:()=>{},onMove:async(...args)=>window.moves.push(args)});});await page.locator('[data-task-card]').waitFor();
if(width===1440)await page.locator('[data-task-card]').dragTo(page.locator('[data-task-column="tomorrow"]'));else await page.getByRole('combobox',{name:'Перенести срок'}).selectOption('tomorrow');
const popup=page.getByRole('dialog',{name:'Перенести срок'});await popup.locator('input[type="datetime-local"]').waitFor();
let box=await popup.boundingBox();assert(Math.abs(box.x+box.width/2-width/2)<2);assert(Math.abs(box.y+box.height/2-450)<2);assert(box.width<=420);
assert.equal(await page.evaluate(()=>moves.length),0);
await page.keyboard.press('Escape');await popup.waitFor({state:'detached'});assert.equal(await page.evaluate(()=>moves.length),0);
if(width===1440)await page.locator('[data-task-card]').dragTo(page.locator('[data-task-column="tomorrow"]'));else await page.getByRole('combobox',{name:'Перенести срок'}).selectOption('tomorrow');
await popup.waitFor();await page.getByRole('button',{name:'Сохранить',exact:true}).click();await page.waitForFunction(()=>moves.length===1);assert.equal(await page.evaluate(()=>moves[0][0]),'1');assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));await page.close();}const app=fs.readFileSync('docs/tenant-app.html','utf8');
const style=app.match(/<style>[^<]*Fit the four regular task columns[^<]*<\/style>/)?.[0];
assert.ok(style,'the app must provide the four-column layout');
for(const width of [1024,1280,1440]){
 const page=await browser.newPage({viewport:{width,height:900}});
 await page.setContent('<html lang="ru"><head>'+style+'</head><body><main style="margin-left:316px"><section id="view-tasks"><div id="tasksList"></div></section></main></body></html>');
 await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});
 await page.evaluate(()=>{window.tenantI18n={language:'ru'};window.tenantChakraCRM.renderTasks([{id:'1',text:'W'.repeat(240),due_at:new Date().toISOString(),status:'open'}],{source:'native',onOpen:()=>{}});});
 const board=page.locator('[data-task-kanban]');
 await board.waitFor();
 assert.equal(await board.locator('> [data-task-column]').count(),4);
 assert.ok(await board.evaluate(node=>node.scrollWidth<=node.clientWidth+1));
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.close();
}
console.log('PASS desktop drag, mobile keyboard-equivalent, exact date review before save, four desktop columns without overflow');}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
