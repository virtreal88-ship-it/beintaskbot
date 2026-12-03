const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined)});
 try{
  for(const [width,lang] of [[1366,'ru'],[390,'ru'],[390,'az'],[390,'en']]){
   const page=await browser.newPage({viewport:{width,height:844}});
   await page.setContent(`<html lang="${lang}"><div id="aiToolsTabLabel"></div><div id="aiTools"></div><div id="anchor"></div></html>`);
   await page.addScriptTag({path:'docs/tenant-ai-tools.js'});
   await page.evaluate(()=>tenantAITools.open({id:'synthetic',role:'primary'},async()=>({available:true,catalog:[{id:'customer.save_phone',available:true,modes:['denied','approval','automatic']}],grants:{'customer.save_phone':'denied'},version:0})));
   const picker=page.locator('[data-ai-tool="customer.save_phone"]');await picker.waitFor();
   assert.equal(await picker.inputValue(),'denied');
   assert.deepEqual(await picker.locator('option').evaluateAll(rows=>rows.map(x=>x.value)),['denied','approval','automatic']);
   const setup=async outcome=>page.evaluate(outcome=>{
    window.calls=0;
    tenantAITools.showOperations(document.getElementById('anchor'),[{id:'synthetic-phone',tool_id:'customer.save_phone',text:'Synthetic +994700000001'}],async()=>{
     calls++;
     if(outcome==='applied')return {state:'applied',result:{comment_id:'00000000-0000-0000-0000-000000000301'}};
     if(outcome==='missing_receipt')return {state:'applied',result:{}};
     throw Object.assign(Error(outcome),{status:outcome==='forbidden'?403:outcome==='not_found'?404:409});
    },()=>true);
   },outcome);
   await setup('applied');
   assert.equal((await page.locator('body').innerText()).includes('+994700000001'),false);
   assert.equal(await page.locator('#operatorAIToolOperations input').count(),0);
   assert.equal(await page.evaluate(()=>calls),0);
   await page.locator('#operatorAIToolOperations button').first().click();
   const success=await page.locator('#operatorAIToolOperations [role=status]').innerText();
   assert.equal(await page.locator('#operatorAIToolOperations button').count(),0);
   for(const error of ['ai_tool_phone_unavailable','ai_tool_context_changed','forbidden','not_found','missing_receipt']){
    await setup(error);
    await page.locator('#operatorAIToolOperations button').first().click();
    assert.notEqual(await page.locator('#operatorAIToolOperations [role=status]').innerText(),success);
    if(error!=='missing_receipt')assert(await page.locator('#operatorAIToolOperations button').first().isDisabled());
    assert.equal((await page.locator('body').innerText()).includes('+994700000001'),false);
    assert.equal(await page.evaluate(()=>calls),1);
   }
   await page.evaluate(()=>tenantAITools.showOperations(document.getElementById('anchor'),[],async()=>{throw Error('must not execute')},()=>true));
   assert.equal(await page.locator('#operatorAIToolOperations').count(),0,'no proposal means no partial UI action');
   console.log('PASS unverified-phone UI',width,lang);
   await page.close();
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
