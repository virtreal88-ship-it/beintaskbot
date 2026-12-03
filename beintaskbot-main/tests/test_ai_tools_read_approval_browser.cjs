const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined)});
 try{
  for(const [width,lang] of [[1366,'ru'],[390,'ru'],[390,'az'],[390,'en']]){
   const page=await browser.newPage({viewport:{width,height:844}});
   await page.setContent(`<html lang="${lang}"><div id="aiToolsTabLabel"></div><div id="aiTools"></div><div id="anchor"></div></html>`);
   await page.addScriptTag({path:'docs/tenant-ai-tools.js'});
   for(const grant of ['denied','approval']){
    await page.evaluate(grant=>{
     tenantAITools.close();window.saved=null;
     tenantAITools.open({id:'synthetic',role:'primary'},async(path,method,data)=>{
      if(method==='PATCH')window.saved=data;
      return {available:true,version:1,catalog:['crm.documents','task.create'].map(id=>({id,available:true,modes:['denied','approval','automatic']})),
       grants:method==='PATCH'?data.grants:{'crm.documents':grant,'task.create':'denied'}};
     });
    },grant);
    const read=page.locator('[data-ai-tool="crm.documents"]');
    await read.waitFor();
    assert.deepEqual(await read.locator('option:not(:disabled)').evaluateAll(rows=>rows.map(x=>x.value)),['denied','approval','automatic']);
    assert.equal(await read.inputValue(),grant);
    assert.equal(await read.locator('option[value=approval]:disabled').count(),0);
    await page.locator('[data-ai-tool="task.create"]').selectOption('approval');
    await page.locator('#aiTools>button').first().click();
    assert.equal(await page.evaluate(()=>saved.grants['crm.documents']),grant,'saving another grant never silently enables automatic reads');
   }
   await page.evaluate(()=>{
    window.decisions=[];
    tenantAITools.showOperations(document.getElementById('anchor'),[{id:'synthetic-read',tool_id:'crm.documents',text:'Read internal records'}],async(_,__,data)=>{
     decisions.push(data.decision);return {state:'applied',result:{documents:[{text:'PRIVATE DOCUMENT'}]}};
    },()=>true);
   });
   assert.equal(await page.locator('#operatorAIToolOperations button').count(),2);
   assert.equal(await page.getByText('PRIVATE DOCUMENT').count(),0);
   const changed=await page.evaluate(()=>tenantAITools.draftError({code:'ai_tool_read_approval_changed'}));
   assert(changed.length>0);
   assert.equal(await page.evaluate(()=>tenantAITools.draftError(Error('unrelated'))),'');
   assert.deepEqual(await page.evaluate(()=>decisions),[],'displaying a stale-consent error does not dispatch another action');
   await page.locator('#operatorAIToolOperations button').first().click();
   assert.deepEqual(await page.evaluate(()=>decisions),['approve']);
   assert.equal(await page.locator('#operatorAIToolOperations button').count(),0);
   const notices={ru:'Повторно запросите черновик AI',az:'AI qaralamasını yenidən sorğulayın',en:'Request a new AI draft'};
   assert((await page.locator('#operatorAIToolOperations').innerText()).includes(notices[lang]));
   assert.equal(await page.getByText('PRIVATE DOCUMENT').count(),0);
   await page.evaluate(()=>{
    const input=document.createElement('textarea');input.id='composer';input.value='Existing staff draft';document.body.append(input);
    window.renewCalls=[];
    const result={available:true,approval_required:true,source_message_id:'synthetic-incoming',tool_operations:[{id:'renewed-read',tool_id:'crm.documents',text:''}]};
    const request=async(path,method,data)=>{renewCalls.push(data.decision);return {state:'applied',result:{document_count:2}}};
    const anchor=document.getElementById('anchor');
    tenantAITools.showReadApprovalRequired(anchor,result,request,()=>true);
    tenantAITools.showReadApprovalRequired(anchor,result,request,()=>true);
   });
   assert.equal(await page.locator('#composer').inputValue(),'Existing staff draft');
   assert.equal(await page.locator('#operatorAIToolOperations').count(),1);
   assert.deepEqual(await page.evaluate(()=>renewCalls),[],'renewal response never approves or dispatches a model request itself');
   await page.locator('#operatorAIToolOperations button').first().click();
   assert.deepEqual(await page.evaluate(()=>renewCalls),['approve']);
   assert.equal(await page.locator('#composer').inputValue(),'Existing staff draft');
   await page.evaluate(()=>{
    window.staleCalls=0;
    tenantAITools.showOperations(document.getElementById('anchor'),[{id:'stale-read',tool_id:'crm.documents',text:''}],async()=>{
     staleCalls++;throw Object.assign(Error('ai_tool_read_approval_changed'),{status:409});
    },()=>true);
   });
   await page.locator('#operatorAIToolOperations button').first().click();
   assert(await page.locator('#operatorAIToolOperations button').first().isDisabled());
   const expected=await page.evaluate(()=>tenantAITools.draftError(Error('ai_tool_read_approval_changed')));
   assert.equal(await page.locator('#operatorAIToolOperations [role=status]').innerText(),expected);
   assert.equal(await page.evaluate(()=>staleCalls),1);
   assert.equal(await page.locator('#composer').inputValue(),'Existing staff draft');
   console.log('PASS read approval hint without internal-document disclosure',width,lang);
   await page.close();
  }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
