const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const native='f3f50296-96c2-4f4a-b9d3-39c7752d979c',kommo='78788011',task='9007199254740993';
(async()=>{
 const browser=await chromium.launch({headless:true});
 try {
  for(const source of ['native','kommo']){
   const context=await browser.newContext(),page=await context.newPage();
   await page.addInitScript(installFixture,{});
   await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:appHtml()}):route.abort());
   await page.goto('https://fixture.test/app?view=tasks&lang=ru');
   await page.waitForFunction(()=>window.tenantTaskFlow?.ready());
   const id=await page.evaluate(({source,task,native,kommo})=>{
    const fixture=window.taskFlowFixture, row=source==='native'?fixture.native[0]:fixture.kommo.find(r=>r.id===task);
    const deals=[{source:'native',id:native,name:'Внутренняя сделка'},{source:'kommo',id:kommo,name:'Сделка Kommo'}];
    row.task_deal_binding={link:deals[1],linked:true,editable:true,revision:'before'};
    for(let id=42;id<47;id++)deals.push({source:'kommo',id:String(id),name:'Another deal '+id});
    let calls=0;
    window.tenantDealCreate={canCreate:()=>true,open:opts=>{window.syntheticCreate=opts;}};
    const original=window.fetch;
    window.fetch=async (url,opt={})=>{
      if(!String(url).includes('/tasks/deal-binding?'))return original(url,opt);
      const query=new URL(url,'https://fixture.test').searchParams;
      if(query.get('source')!==source||query.get('task_id')!==row.id||!query.get('expected_user_id'))throw Error('wrong scope');
      if(opt.method==='GET')return Response.json({success:true,items:deals});
      const msg=JSON.parse(opt.body);
      if(msg.revision!==row.task_deal_binding.revision)return Response.json({success:false},{status:409});
      calls++;
      if(msg.new_deal){
        const link={source:'native',id:msg.new_deal.id,name:msg.new_deal.title};
        row.task_deal_binding={link,linked:true,editable:true,revision:String(calls)};
        window.dealBindingWrites=calls;
        return Response.json({success:true,deal:{id:link.id,title:link.name},binding:row.task_deal_binding});
      }
      const link=msg.deal&&deals.find(d=>d.id===msg.deal.id&&d.source===msg.deal.source);
      row.task_deal_binding={link,linked:!!link,editable:true,revision:String(calls)};
      window.dealBindingWrites=calls;
      return Response.json({success:true,binding:row.task_deal_binding});
    };
    return row.id;
   },{source,task,native,kommo});
   await page.evaluate(({source,id})=>window.tenantTaskFlow.open(source,id),{source,id});
   const field=page.locator('[data-task-deal-binding]');
   const link=field.getByRole('link',{name:'#78788011',exact:true});
   await link.waitFor();
   const detach=field.getByRole('button',{name:'Открепить'});
   const bounds=await Promise.all([link.boundingBox(),detach.boundingBox()]);
   assert(bounds[0].x+bounds[0].width<=bounds[1].x && bounds[0].width>bounds[1].width);
   await page.evaluate(()=>{window.tenantContactsBridge={openLegacyDeal:id=>{window.openedDeal=id}};});
   await link.click();
   assert.equal(await page.evaluate(()=>window.openedDeal),'78788011');
   assert.equal(await detach.evaluate(button=>getComputedStyle(button).backgroundColor),'rgba(0, 0, 0, 0)');
   assert.equal(await detach.evaluate(button=>getComputedStyle(button).borderRightWidth),'0px');
   await detach.click();
   const search=field.getByRole('searchbox');
   assert.deepEqual(await search.evaluate(input=>{
     const css=getComputedStyle(input.parentElement),outer=getComputedStyle(input.closest('[data-task-deal-binding]'));
     return [css.paddingTop,css.borderTopWidth,css.backgroundColor,outer.backgroundColor,input.closest('[data-task-deal-binding]').tagName];
   }),['0px','0px','rgba(0, 0, 0, 0)','rgba(0, 0, 0, 0)','SECTION']);
   if(source==='native'){
    await page.evaluate(()=>window.scrollTo(0,0));
    const priority=page.locator('[data-native-card-priority]');
    const a=await search.boundingBox(),b=await priority.boundingBox();
    assert(Math.abs(a.y-b.y)<=1,JSON.stringify({a,b}));
    assert(Math.abs(a.height-b.height)<=1,JSON.stringify({a,b}));
   }
   await search.fill('Коммо');
   const matches=field.locator('.task-deal-results');
   await matches.getByRole('button',{name:'Сделка Kommo'}).waitFor();
   await page.locator('#taskFlowCardTitle').click();
   await matches.waitFor({state:'hidden'});
   await search.click();
   await matches.getByRole('button',{name:'Сделка Kommo'}).waitFor();
   await field.getByRole('button',{name:'Очистить поиск сделки'}).click();
   assert.equal(await search.inputValue(),'');
   assert.equal(await field.getByRole('button',{name:'Очистить поиск сделки'}).isVisible(),false);
   await page.waitForFunction(()=>document.querySelectorAll('[data-task-deal-binding] .task-deal-results button').length===5);
   assert.equal(await matches.evaluate(el=>getComputedStyle(el).position),'absolute');
   await field.getByRole('searchbox').fill('Внутренняя');
   await field.getByRole('button',{name:'Внутренняя сделка'}).click();
   await field.getByRole('link',{name:'#F3F50296',exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>window.dealBindingWrites),2);
   await page.evaluate(({source,id})=>window.tenantTaskFlow.open(source,id,{push:false}),{source,id});
   await field.getByRole('link',{name:'#F3F50296',exact:true}).waitFor();
   assert.equal(await page.locator('#taskFlowCard.show').isVisible(),true);
   assert.equal(await field.getByRole('button',{name:'Создать сделку'}).count(),0);
   await field.getByRole('button',{name:'Открепить'}).click();
   await field.getByRole('searchbox').click();
   await field.locator('.task-deal-results button').first().waitFor();
   assert.equal(await field.locator('.task-deal-results').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
   await field.getByRole('button',{name:'Создать сделку'}).click();
   await page.evaluate(async id=>{
     const opts=window.syntheticCreate;
     if(!opts?.taskBindingOrigin)throw Error('not from task');
     await opts.createRelated('deal',id,{title:'New from task',pipeline_id:'p',stage_id:'s',description:'',responsible_id:null});
     opts.onSaved();
   },'a3f50296-96c2-4f4a-b9d3-39c7752d979c');
   await field.getByRole('link',{name:'#A3F50296',exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>window.dealBindingWrites),4);
   await context.close();
   console.log('PASS '+source+' task: detach, search, attach, stable card and restore');
  }
 }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1});
