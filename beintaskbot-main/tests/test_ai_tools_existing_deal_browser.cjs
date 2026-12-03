const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const ids=['00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000002'];
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined)});
 try{
  for(const [width,lang] of [[1366,'ru'],[390,'ru'],[320,'az'],[390,'en']]){
   const page=await browser.newPage({viewport:{width,height:844}});
   await page.setContent(`<html lang="${lang}"><div id="anchor"></div></html>`);
   await page.addScriptTag({path:'docs/tenant-ai-tools.js'});
   async function setup(kind,count=2,failure=0,deferred=false){
    await page.evaluate(({kind,count,failure,deferred,ids})=>{
     document.body.innerHTML='<div id="anchor"></div>';window.calls=[];window.current=true;
     const operation={id:'op',tool_id:'deal.assign',text:'Synthetic assignment',requires_deal_selection:true};
     const sequence={id:'seq',name:'Synthetic follow-up',state:'active',operation_state:'pending',operation_mode:'approval',operation_id:'op',...operation};
     const request=async(path,method,data)=>{
      calls.push({path,data});
      if(path==='dialogs/follow-ups')return {scenarios:[],sequences:[sequence]};
      if(data.decision==='list_deals'){
       if(deferred===true)await new Promise(resolve=>window.finishList=resolve);
       if(failure<0)throw Object.assign(Error('denied'),{status:-failure});
       return {state:'selection_required',deals:ids.slice(0,count).map((id,i)=>({id,title:i?'Second <img src=x> deal':'First synthetic deal'})),selection_token:'opaque-synthetic-token'};
      }
      if(deferred==='approve')await new Promise(resolve=>window.finishApprove=resolve);
      if(failure===999)return {state:'applied',result:{deal_id:ids[0]}};
      if(failure>0)throw Object.assign(Error('stale'),{status:failure});
      return {state:'applied',result:{deal_id:data.deal_id}};
     };
     const anchor=document.getElementById('anchor');
     if(kind==='proposal')tenantAITools.showOperations(anchor,[operation],request,()=>current);
     else tenantAITools.showFollowUps(anchor,{provider:'tiktok',channel_id:'synthetic',conversation_id:'thread',lead_id:0},request,()=>current);
    },{kind,count,failure,deferred,ids});
    await page.waitForFunction(kind=>kind==='proposal'||document.querySelectorAll('#operatorLiveFollowUps button').length>2,kind);
   }
   const host=kind=>page.locator(kind==='proposal'?'#operatorAIToolOperations':'#operatorLiveFollowUps');
   const approve=kind=>host(kind).locator('button').last();
   // Locate choice via its accessible label, independent of locale.
   const choiceButton=kind=>host(kind).locator('button').filter({hasText:/Выберите существующую|Mövcud sövdələşməni|Select an existing/});
   for(const kind of ['proposal','follow-up']){
    for(const count of [0,1,2]){
     await setup(kind,count);
     const initialApprovals=()=>page.evaluate(()=>calls.filter(x=>x.data.decision==='approve').length);
     assert.equal(await initialApprovals(),0);
     await choiceButton(kind).click();
     const select=host(kind).locator('select').last();await select.waitFor();
     assert.equal(await select.inputValue(),'','never preselect even the only deal');
     const confirm=host(kind).getByRole('button',{name:/Подтвердить действие|Əməliyyatı təsdiqlə|Approve action/});
     assert(await confirm.isDisabled());
     if(!count){assert(await select.isDisabled());continue;}
     await select.selectOption(String(count));
     const named=host(kind).getByRole('button',{name:/First synthetic deal|Second <img src=x> deal/});
     assert.equal(await initialApprovals(),0,'selection never executes the operation');
     assert.equal(await page.locator('img').count(),0,'titles are text, not markup');
     assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
     await named.click();
     await page.waitForFunction(()=>calls.some(x=>x.data.decision==='approve'));
     const payload=await page.evaluate(()=>calls.find(x=>x.data.decision==='approve').data);
     assert.equal(payload.deal_id,ids[count-1]);assert.equal(payload.selection_token,'opaque-synthetic-token');
    }
    for(const failure of [-403,-404,403,404,409,999]){
     await setup(kind,2,failure);await choiceButton(kind).click();
     if(failure>0){const select=host(kind).locator('select').last();await select.selectOption('2');await host(kind).getByRole('button',{name:/Second <img src=x> deal/}).click();}
     await page.waitForTimeout(30);
     assert.equal(await host(kind).getByText(/^(Выполнено|Tamamlandı|Completed)$/).count(),0);
     assert.equal(await host(kind).locator('select:enabled').count(),0,'stale or forbidden selection is disabled');
    }
    await setup(kind,2);await choiceButton(kind).click();
    await host(kind).locator('select').last().selectOption('2');
    await page.evaluate(()=>tenantAITools.dialogChanged(document.getElementById('anchor')));
    assert.equal(await host(kind).locator('select:enabled').count(),0);
    assert.equal(await page.evaluate(()=>calls.filter(x=>x.data.decision==='approve').length),0,'new incoming clears authority to approve the selected deal');

    await setup(kind,2,0,'approve');await choiceButton(kind).click();
    await host(kind).locator('select').last().selectOption('2');
    await host(kind).getByRole('button',{name:/Second <img src=x> deal/}).click();
    await page.evaluate(()=>tenantAITools.dialogChanged(document.getElementById('anchor')));
    await page.evaluate(()=>finishApprove());await page.waitForTimeout(30);
    assert.equal(await host(kind).getByText(/^(Выполнено|Tamamlandı|Completed)$/).count(),0,'late success must not replace stale-context notice');
    await setup(kind,2,0,true);await choiceButton(kind).click();
    await page.evaluate(()=>tenantAITools.dialogChanged(document.getElementById('anchor')));
    await page.evaluate(()=>finishList());await page.waitForTimeout(30);
    assert.equal(await host(kind).locator('select:enabled').count(),0,'late list never restores a stale choice');
    assert.equal(await page.evaluate(()=>calls.filter(x=>x.data.decision==='approve').length),0);
   }
   await page.close();console.log(`PASS existing deal choice ${width}px ${lang}: multiple/single/empty, explicit confirmation, access, stale context`);
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
