const {chromium}=require('../.support-test-deps/node_modules/playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{
for(const width of [320,390,768,1440])for(const theme of ['light','dark']){
const page=await browser.newPage({viewport:{width,height:900},colorScheme:theme});
const shell=fs.readFileSync('docs/tenant-app.html','utf8');
await page.setContent('<html lang="en" data-app-theme="'+theme+'"><head>'+[...shell.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map(m=>m[0]).join('')+'</head><body><div id="dealsList"></div><div id="nativeDealsList"></div><section id="view-tasks"><div class="panel task-source-panel"><div id="tasksList"></div></div></section></body></html>');
await page.evaluate(()=>{window.tenantViewDemand={watch(){}};window.fetch=async()=>({ok:true,json:async()=>({success:true,catalog:[{pipeline_id:1,name:'Sales',stages:[{stage_id:1,name:'New',color:'#22c55e'},{stage_id:2,name:'Working'},{stage_id:3,name:'Very long stage name '.repeat(12)}]}],hidden_stage_keys:[]})});});
await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});
await page.addStyleTag({content:fs.readFileSync('ui/src/app-theme.css','utf8')});
await page.evaluate(()=>{document.body.dataset.appUi='kwid';});
await page.evaluate(()=>tenantChakraCRM.renderDeals('dealsList',[{kommo_lead_id:1,pipeline_id:1,status_id:1,name:'One'},{kommo_lead_id:2,pipeline_id:1,status_id:2,name:'Two'},{kommo_lead_id:3,pipeline_id:1,status_id:3,name:'Three'}],false,()=>{}));
await page.locator('[data-kommo-stage-key="1:3"] [data-deal-stage-header]').waitFor();
await page.evaluate(()=>{tenantChakraCRM.renderTasks([{id:'task',text:'Task',status:'pending',due_at:'2020-01-01T00:00:00Z'}],{source:'native'});});
await page.locator('[data-task-stage-header]').first().waitFor();
assert.equal(await page.locator('.task-source-panel').evaluate(n=>getComputedStyle(n).backgroundColor),await page.locator('#dealsList').evaluate(n=>getComputedStyle(n).backgroundColor),'task outer background matches deals');
const taskHeight=(await page.locator('[data-task-stage-header]').first().boundingBox()).height;
const dealHeight=(await page.locator('[data-deal-stage-header]').first().boundingBox()).height;
assert(Math.abs(taskHeight-dealHeight)<=1,`task header ${taskHeight} should match deals ${dealHeight}`);
const geometry=await page.evaluate(()=>{
  const task=document.querySelector('[data-task-stage-header]'),deal=document.querySelector('[data-deal-stage-header]');
  const values=node=>{const css=getComputedStyle(node),col=getComputedStyle(node.parentElement);return {display:css.display,align:css.alignItems,justify:css.justifyContent,gap:css.gap,paddingBottom:css.paddingBottom,marginBottom:css.marginBottom,borderBottom:css.borderBottomWidth,columnPadding:col.padding,columnWidth:col.width,columnBackground:col.backgroundColor,columnRadius:col.borderRadius};};
  const typography=node=>{const css=getComputedStyle(node);return {fontSize:css.fontSize,fontWeight:css.fontWeight,lineHeight:css.lineHeight,margin:css.margin,color:css.color}};
  const heading=task.querySelector('h2,h3'),count=task.querySelector('[data-task-stage-count]');
  const h=heading.getBoundingClientRect(),b=count.getBoundingClientRect();
  return {taskType:typography(heading),dealType:typography(deal.querySelector('h2,h3')),taskLabel:typography(task.querySelector('p')),dealLabel:typography(deal.querySelector('p')),task:values(task),deal:values(deal),countRight:b.left>=h.right,headingLeft:h.left===task.getBoundingClientRect().left,count:count.textContent};
});
assert.deepEqual(geometry.taskType,geometry.dealType);assert.deepEqual(geometry.taskLabel,geometry.dealLabel);
assert.equal(await page.locator('[data-task-card] [data-task-description]').first().evaluate(n=>getComputedStyle(n).fontWeight),'400');
const {columnWidth:taskColumnWidth,...taskGeometry}=geometry.task;
const {columnWidth:dealColumnWidth,...dealGeometry}=geometry.deal;
assert.deepEqual(taskGeometry,dealGeometry,'task columns share deal header spacing and surface');
const taskBoard=await page.locator('[data-task-kanban]').evaluate(node=>({
  fits:node.scrollWidth<=node.clientWidth+1,columns:node.querySelectorAll(':scope > [data-task-column]').length
}));
if(width>=701&&taskBoard.columns<=4)assert(taskBoard.fits,'up to four desktop task columns fit without horizontal scroll');
else assert.equal(taskColumnWidth,dealColumnWidth,'swipe columns retain the shared lane width');
assert(geometry.countRight,'count sits to the right, not a second centred row');
assert(geometry.headingLeft,'task title aligns with left edge like deal title');
assert.equal(geometry.count,'1');
const colors=await page.locator('[data-deal-stage-header]').evaluateAll(nodes=>nodes.map(n=>getComputedStyle(n).borderBottomColor));
assert.equal(colors[0],'rgb(34, 197, 94)');assert.equal(new Set(colors).size,3);
for(const column of await page.locator('[data-kommo-stage-key]').all()){
const header=column.locator('[data-deal-stage-header]');
assert((await header.locator('h2,h3').textContent()).trim(),'stage still labels its column');
assert.equal(await column.locator('[data-deal-stage-badge]').count(),0,'no duplicate on a read-only card');
}
assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
await page.evaluate(()=>{
  const host=document.createElement('div');host.id='editableDeal';document.body.append(host);
  window.fetch=async()=>({ok:true,json:async()=>({success:true,catalog:[{pipeline_id:1,name:'Sales',stages:[{stage_id:1,name:'New',color:'#22c55e'},{stage_id:2,name:'Working'}]}],hidden_stage_keys:[],move_context:{tenant_id:'a',user_id:1},move_stage_sources:[{pipeline_id:1,stage_id:1}],move_stage_targets:[{pipeline_id:1,stage_id:1},{pipeline_id:1,stage_id:2}]})});
  tenantChakraCRM.renderDeals('editableDeal',[{kommo_lead_id:4,pipeline_id:1,status_id:1,name:'Editable client',source_revision:'a'.repeat(64),raw:{updated_at:1000}}],false,()=>{});
});
const editable=page.locator('#editableDeal [data-deal-stage-control]');await editable.waitFor();
assert.equal(await page.locator('#editableDeal [data-deal-stage-badge]').count(),0);
const compact=page.locator('#editableDeal [data-compact-stage-pill]');
assert.equal(await compact.evaluate(n=>getComputedStyle(n).borderRadius),'9999px');
assert.equal(await compact.evaluate(n=>getComputedStyle(n).backgroundColor),'rgb(224, 247, 232)');
assert.equal((await compact.boundingBox()).height,28,'visual pill remains compact');
assert.equal((await editable.boundingBox()).height,44,'transparent native select retains touch target');
assert((await compact.boundingBox()).width<150,'pill width follows current name, not longest option');
await editable.focus();assert.equal(await compact.evaluate(n=>getComputedStyle(n).outlineStyle),'solid');
assert.equal(await page.locator('#editableDeal').getByRole('button',{name:'Move deal'}).count(),0,'no second drag-handle row after policy loads');
assert(await editable.evaluate(n=>n.getBoundingClientRect().right<=innerWidth));
assert((await editable.boundingBox()).y>(await page.locator('#editableDeal').getByText('Editable client',{exact:true}).first().boundingBox()).y);
await page.evaluate(()=>tenantChakraCRM.renderNativeDeals([{id:'n',title:'Native',pipeline_id:'p',stage_id:'a'}],{tenantId:'a',userId:1,workflows:[{pipeline_id:'p',stage_id:'a',stage_name:'Open'},{pipeline_id:'p',stage_id:'b',stage_name:'Closed'}]}));
await page.locator('#nativeDealsList [data-deal-stage-header]').first().waitFor();
assert.equal(await page.locator('[data-native-deal-card] [data-deal-stage-badge]').count(),0);
await page.locator('#nativeDealsList').getByRole('button',{name:'Table',exact:true}).click();
assert.equal(await page.locator('[data-native-deal-card] [data-deal-stage-badge]').textContent(),'Open');
await page.locator('#nativeDealsList').getByRole('button',{name:'Kanban',exact:true}).click();
assert.equal(new Set(await page.locator('#nativeDealsList [data-deal-stage-header]').evaluateAll(nodes=>nodes.map(n=>getComputedStyle(n).borderBottomColor))).size,2);
await page.evaluate(()=>tenantChakraCRM.renderNativeDeals([{id:'n',title:'Native',pipeline_id:'p',stage_id:'a',updated_at:'2026-11-14',actions:{update:true}}],{tenantId:'a',userId:1,canUpdate:true,workflows:[{pipeline_id:'p',stage_id:'a',stage_name:'Open'},{pipeline_id:'p',stage_id:'b',stage_name:'Closed'}]}));
await page.locator('[data-native-deal-card] [data-deal-stage-control]').waitFor();
assert.equal(await page.locator('[data-native-deal-card] [data-deal-stage-badge]').count(),0);
const control=page.locator('[data-native-deal-card] [data-deal-stage-control]');
assert.equal(await control.evaluate(n=>getComputedStyle(n).borderRadius),'9999px');
assert((await control.boundingBox()).height>=44);
assert(await control.evaluate(n=>n.getBoundingClientRect().right<=innerWidth));
fs.mkdirSync('tests/artifacts/deal-stage-style',{recursive:true});await page.screenshot({path:`tests/artifacts/deal-stage-style/${width}-${theme}.png`,fullPage:true});await page.close();
}console.log('PASS stage underline, no redundant card badges, long labels, native/Kommo, 320/390/1440');}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
