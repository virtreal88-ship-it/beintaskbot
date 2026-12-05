const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const [width,lang,prompt,empty] of [
    [1366,'ru','Выберите менеджера для задачи','Нет доступных менеджеров для назначения.'],
    [390,'az','Tapşırıq üçün menecer seçin','Təyin etmək üçün əlçatan menecer yoxdur.'],
    [390,'en','Choose a manager for this task','No eligible managers are available.']
  ]){
   const page=await browser.newPage({viewport:{width,height:844}});
   await page.setContent('<html lang="'+lang+'"><div id="anchor"></div></html>');
   await page.addScriptTag({path:'docs/tenant-ai-tools.js'});
   const setup=async options=>page.evaluate(options=>{
    document.body.innerHTML='<div id="anchor"></div>';
    window.calls=[];
    tenantAITools.showOperations(document.getElementById('anchor'),[{
      id:'fixture',tool_id:'task.create',text:'Synthetic sales callback',...options
    }],(path,method,body)=>{
      calls.push({path,method,body});return new Promise((resolve,reject)=>{window.finish=resolve;window.fail=reject});
    },()=>true);
   },options);
   const area=page.locator('#operatorAIToolOperations');
   const approve=area.locator('button').first(),cancel=area.locator('button').last();
   const choose=area.locator('[data-ai-sales-manager-choice] select');
   const staff=[{id:33,name:'Manager <img onerror=alert(1)>'},{id:34,name:'Alt manager'},{id:'66',name:'Invalid string ID'},{id:33,name:'Duplicate'}];
   await setup({sales_managers:staff});
   assert(await approve.isDisabled());
   assert.match(await choose.locator('option').first().textContent(),new RegExp(prompt));
   assert.deepEqual(await choose.locator('option').evaluateAll(rows=>rows.map(row=>row.value)),['','33','34']);
   assert.equal(await area.locator('img').count(),0);
   await choose.selectOption('34');assert(!await approve.isDisabled());
   await choose.selectOption('');assert(await approve.isDisabled());
   await choose.selectOption('33');
   await approve.evaluate(button=>{button.click();button.click();});
   assert.deepEqual(await page.evaluate(()=>calls),[{path:'tool-operations/fixture',method:'POST',body:{decision:'approve',sales_manager_id:33}}]);
   assert(await choose.isDisabled());
   await page.evaluate(()=>finish({state:'applied',result:{task_id:'synthetic'}}));
   await choose.waitFor({state:'detached'});
   await setup({sales_managers:[]});
   assert(await area.getByText(empty).isVisible());
   assert(await approve.isDisabled());assert.equal(await choose.count(),0);
   await cancel.click();assert.deepEqual(await page.evaluate(()=>calls[0].body),{decision:'cancel'});
   await page.evaluate(()=>finish({state:'cancelled'}));
   await setup({sales_managers:staff});
   await choose.selectOption('33');
   await approve.click();
   await page.evaluate(()=>fail(Object.assign(new Error('ai_tool_context_changed'),{status:409})));
   await page.waitForFunction(()=>document.querySelector('#operatorAIToolOperations button').disabled);
   assert(await choose.isDisabled());
   await setup({sales_managers:staff});
   await choose.selectOption('33');
   await page.evaluate(()=>tenantAITools.dialogChanged(document.getElementById('anchor')));
   assert(await choose.isDisabled());assert(await approve.isDisabled());assert.equal(await page.evaluate(()=>calls.length),0);
   await setup({});
   assert.equal(await choose.count(),0);
   await approve.click();assert.deepEqual(await page.evaluate(()=>calls[0].body),{decision:'approve'});
   await page.evaluate(()=>finish({state:'cancelled'}));
   console.log('PASS manual sales manager approval',width,lang);
   await page.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
