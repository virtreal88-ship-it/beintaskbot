/* The exact order card against synthetic owner/staff and order responses. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const docs=path.join(__dirname,'../docs'),full=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8');
const html='<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'+Array.from(full.matchAll(/<style\b[^>]*>[\s\S]*?<[/]style>/gi),m=>m[0]).join('');
const id='11111111-1111-4111-8111-111111111111',tenant='11111111-1111-4111-8111-111111111112';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440])for(const kind of ['owner','closed','staff']){
  const page=await browser.newPage({viewport:{width,height:880}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  try{
   const isOwner=kind!=='staff',finished=kind==='closed', actor=isOwner?'11':'22';
   const post=[];let reads=0,conflict=false,shouldFail=!finished, revision='r1';
   let entries=finished?[{employee_id:'12',mode:'fixed',value:'9.50',amount:'9.50'}]:[];
   const employees=[{id:'12',name:'Employee A'},{id:'13',name:'Employee B'}];
   const members={tenant_id:tenant,telegram_id:actor,role:isOwner?'owner':'admin'};
   const compensation=()=>({editable:!finished,revision,entries,employees,explicit:entries.length>0,recorded:finished,status:finished?'completed':'open'});
   await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(req.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
    assert.equal(url.pathname,'/api/platform/hot-orders');
    if(req.method()==='POST'){
      const b=req.postDataJSON();post.push(b);
      assert.equal(isOwner,true);assert.equal(finished,false);assert.equal(b.action,'save_compensation');
      assert.equal(b.expected_tenant_id,tenant);assert.equal(b.expected_user_id,actor);assert.equal(b.order_id,id);
      if(conflict){conflict=false;revision='r3';return route.fulfill({status:409,json:{success:false,error:'Conflict'}});}
      assert.equal(b.expected_revision,revision);
      entries=b.entries.map(x=>({...x,amount:x.mode==='percent'?'50.00':x.value}));
      revision='r2';return route.fulfill({json:{success:true,compensation:compensation()}});
    }
    assert.equal(url.searchParams.get('expected_tenant_id'),tenant);assert.equal(url.searchParams.get('expected_user_id'),actor);
    const relation=url.searchParams.get('relation');
    if(relation==='compensation'){
      reads++;assert.equal(isOwner,true);
      if(shouldFail){shouldFail=false;return route.fulfill({status:503,json:{success:false,error:'Temporary failure'}});}
      return route.fulfill({json:{success:true,compensation:compensation()}});
    }
    if(relation==='assignees')return route.fulfill({json:{success:true,assignees:[]}});
    assert.equal(relation,'detail');
    return route.fulfill({json:{success:true,editable:!finished,can_manage_compensation:isOwner,has_deal:false,
      order:{id,status:finished?'completed':'open',price:'1000.00',description:'Synthetic order',actions:{},...(!isOwner&&{own_compensation_amount:'7.50'})}}});
   });
   await page.goto('https://fixture.test/app');
   await page.evaluate(member=>{window.tenantI18n={language:'ru'};window.tenantProfileSnapshot={member};},members);
   await page.addScriptTag({content:fs.readFileSync(path.join(docs,'tenant-hot-order-card.js'),'utf8')});
   await page.evaluate(({id,tenant,actor})=>tenantHotOrderCard.open(id,{fields:{expected_tenant_id:tenant,expected_user_id:actor},member:tenantProfileSnapshot.member,current:()=>true,changed(){} }),{id,tenant,actor});
   const tab=page.getByRole('tab',{name:'Вознаграждение',exact:true});
   assert.equal(await tab.count(),isOwner?1:0);assert.equal(reads,0,'compensation not loaded before opening tab');
   if(!isOwner){await page.getByText('Ваше вознаграждение: 7.50 AZN').waitFor();assert.equal(post.length,0);console.log('PASS owner-only compensation staff '+width);continue;}
   await tab.click();
   const pane=page.getByRole('tabpanel',{name:'Вознаграждение',exact:true});
   if(finished){
     await pane.getByText('Начислено: 9.50 AZN').waitFor();
     assert.equal(await pane.getByRole('button',{name:'Сохранить'}).count(),0);
     assert.equal(await pane.getByRole('combobox',{name:'Сотрудник'}).isDisabled(),true);
     assert.equal(post.length,0);console.log('PASS owner-only compensation closed '+width);continue;
   }
   await pane.getByText('Temporary failure').waitFor();
   await pane.getByRole('button',{name:'Загрузить снова'}).click();
   const add=pane.getByRole('button',{name:'Добавить сотрудника'}),save=pane.getByRole('button',{name:'Сохранить',exact:true});
   await add.click();
   await pane.getByRole('combobox',{name:'Сотрудник',exact:true}).selectOption('12');
   await pane.getByRole('combobox',{name:'Способ расчёта'}).selectOption('percent');
   await pane.getByRole('textbox',{name:'Процент от цены заказа'}).fill('5,00');
   await add.click();
   await pane.getByRole('combobox',{name:'Сотрудник',exact:true}).last().selectOption('12');
   await pane.getByRole('textbox',{name:'Сумма, ₼'}).fill('7.50');
   assert.equal(await save.isDisabled(),true,'duplicate employees cannot be saved');
   await pane.getByRole('combobox',{name:'Сотрудник',exact:true}).last().selectOption('13');
   await save.click();
   await pane.getByText('Вознаграждение сохранено.').waitFor();
   assert.deepEqual(post[0].entries,[{employee_id:'12',mode:'percent',value:'5.00'},{employee_id:'13',mode:'fixed',value:'7.50'}]);
   assert.equal(await pane.getByText('Расчётная сумма: 50.00 AZN').count(),1);
   await pane.getByRole('textbox',{name:'Сумма, ₼'}).fill('8.00');conflict=true;
   await save.click();await pane.getByText(/Данные изменились/).waitFor();
   assert.equal(await pane.getByRole('textbox',{name:'Сумма, ₼'}).inputValue(),'8.00');
   assert.equal(await save.isDisabled(),true);
   page.once('dialog',d=>d.accept());
   await pane.getByRole('button',{name:'Загрузить снова'}).click();
   await pane.getByText('Расчётная сумма: 7.50 AZN').waitFor();
   await page.evaluate(()=>document.dispatchEvent(new Event('tenant-auth-invalid')));
   await page.locator('#hotOrderCard').waitFor({state:'detached'});
   assert.equal(post.length,2);assert.equal(errors.length,0,errors.join('\n'));
  }finally{await page.close();}
  console.log('PASS owner-only compensation '+kind+' '+width);
 }}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
