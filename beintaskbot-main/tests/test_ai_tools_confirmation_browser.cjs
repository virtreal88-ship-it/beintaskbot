const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined)});
 try{
  for(const width of [1366,390]){
   const page=await browser.newPage({viewport:{width,height:844}});
   await page.setContent('<html lang="ru"><div id="anchor"></div></html>');
   await page.addScriptTag({path:'docs/tenant-ai-tools.js'});
   const setup=async()=>page.evaluate(()=>{
    document.body.innerHTML='<div id="anchor"></div>';
    window.calls=0;window.isCurrent=true;
    tenantAITools.showOperations(document.getElementById('anchor'),[{id:'synthetic',tool_id:'task.create',text:'Synthetic'}],()=>{
     window.calls++;return new Promise((resolve,reject)=>{window.finish=resolve;window.fail=reject});
    },()=>window.isCurrent);
   });
   await setup();
   await page.evaluate(()=>{const b=document.querySelector('button');b.click();b.click()});
   assert.equal(await page.evaluate(()=>calls),1);
   await page.evaluate(()=>finish({state:'pending'}));
   await page.getByText('Задачу не удалось создать. Обновите диалог и проверьте права.',{exact:true}).waitFor();
   assert.equal(await page.getByText('Задача создана',{exact:true}).count(),0);
   assert.equal(await page.getByText('Отменено',{exact:true}).count(),0);
   await setup();
   await page.getByRole('button',{name:'Создать задачу',exact:true}).click();
   await page.evaluate(()=>finish({state:'cancelled'}));
   await page.getByText('Отменено',{exact:true}).waitFor();
   assert.equal(await page.getByText('Задача создана',{exact:true}).count(),0);
   await setup();
   await page.getByRole('button',{name:'Создать задачу',exact:true}).click();
   await page.evaluate(()=>fail(Object.assign(Error('ai_tool_operation_unavailable'),{status:404})));
   await page.getByText('Действие недоступно или устарело. Обновите диалог и проверьте права.',{exact:true}).waitFor();
   assert(await page.getByRole('button',{name:'Создать задачу',exact:true}).isDisabled());
   await setup();
   await page.evaluate(()=>tenantAITools.dialogChanged(document.getElementById('anchor')));
   assert(await page.getByRole('button',{name:'Создать задачу',exact:true}).isDisabled());
   assert.equal(await page.evaluate(()=>calls),0);
   await setup();
   await page.getByRole('button',{name:'Создать задачу',exact:true}).click();
   await page.evaluate(()=>{window.isCurrent=false;finish({state:'applied',result:{task_id:'private'}})});
   assert.equal(await page.getByText('Задача создана',{exact:true}).count(),0);
   for(const receipt of [{}, {deal_id:'invalid'}, {deal_id:'00000000-0000-0000-0000-000000000001'}]){
    await page.evaluate(receipt=>{
     document.body.innerHTML='<div id="anchor"></div>';
     tenantAITools.showOperations(document.getElementById('anchor'),[{id:'assign',tool_id:'deal.assign',text:''}],async()=>({state:'applied',result:receipt}),()=>true);
    },receipt);
    await page.getByRole('button',{name:'Подтвердить действие',exact:true}).click();
    if(receipt.deal_id?.startsWith('00000000'))await page.getByText('Выполнено',{exact:true}).waitFor();
    else {await page.waitForTimeout(30);assert.equal(await page.getByText('Выполнено',{exact:true}).count(),0);}
   }
   await page.close();console.log('PASS approval guards',width);
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
