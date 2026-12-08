const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {installFixture,installDeals,html}=require('./deal_source_picker_fixture.cjs');
function installBulkFixture(){
 const state=window.bulkFixture={stage:sessionStorage.getItem('bulk-fixture-stage')||'',writes:[],posts:[],listReads:0};
 const base=window.fetch;
 const rows=JSON.parse(sessionStorage.getItem('bulk-fixture-rows')||'null')||['A','B'].map((letter,index)=>({id:'10000000-0000-4000-8000-00000000010'+index,title:'Native '+letter,
  pipeline_id:'own',stage_id:'before',updated_at:'2031-01-01T12:00:00Z',actions:{update:true,archive:true}}));
 const workflows=['before','after'].map(key=>({pipeline_id:'own',pipeline_name:'Board',stage_id:key,stage_name:key==='before'?'Before':'After'}));
 window.taskFlowFixture.profile.member.role='owner';
 const ok=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
 window.fetch=async(url,opt={})=>{
   const u=new URL(url,location.origin),method=opt.method||'GET',data=opt.body?JSON.parse(opt.body):null;
   if(u.pathname==='/api/platform/crm/deal-view-preferences'){
    if(method==='POST'){state.posts.push(data);if('stage_key' in data){state.stage=data.stage_key;sessionStorage.setItem('bulk-fixture-stage',state.stage);}}
    return ok({source:'native',mode:'table',pipeline:'all',stage_key:state.stage,hidden_native_stages:[]});
   }
   if(u.pathname==='/api/platform/crm/native/deals'){
    if(u.searchParams.get('options')==='1')return ok({workflows,bulk_local_mutations:true});
    state.listReads++;
    if(state.hold&&state.listReads===state.hold) {
      const stale=rows.map(row=>({...row}));
      await new Promise(resolve=>state.release=resolve);
      return ok({deals:stale,next_offset:null});
    }
    return ok({deals:rows,next_offset:null});
   }
   if(u.pathname.startsWith('/api/platform/crm/native/deals/')){
    const id=u.pathname.split('/').at(-1), index=rows.findIndex(item=>item.id===id);
    const row=rows[index];
    if(method==='GET')return ok({deal:row});
    state.writes.push(data);
    if(data.action==='archive'){
     rows.splice(index,1);sessionStorage.setItem('bulk-fixture-rows',JSON.stringify(rows));
     if(state.holdWrite)await new Promise(resolve=>state.finishWrite=resolve);
     return ok({archived:true});
    }
    Object.assign(row,{stage_id:data.stage_id,updated_at:'2031-01-01T12:01:00Z'});sessionStorage.setItem('bulk-fixture-rows',JSON.stringify(rows));return ok({deal:row});
   }
   if(method!=='GET'&&u.pathname.includes('kommo'))throw Error('Provider write attempted');
   return base(url,opt);
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:900}});page.setDefaultTimeout(10000);
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({kommoAllowed:false});('+installBulkFixture.toString()+')();');
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html()}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=en');
  const stage=page.locator('#dealQuickStage'),key=name=>JSON.stringify(['native','own',name]);
  await stage.selectOption(key('before'));
  await page.waitForFunction(()=>bulkFixture.stage==='["native","own","before"]');
  const card=name=>page.getByRole('checkbox',{name:'Select deal: Native '+name,exact:true});
  await card('A').check();
  await page.getByRole('button',{name:'Change stage',exact:true}).click();
  const dialog=page.locator('[data-bulk-action-modal]');
  await dialog.getByRole('button',{name:'Choose an option'}).click();
  await dialog.getByRole('option',{name:'After',exact:true}).click();
  await page.evaluate(()=>{bulkFixture.hold=bulkFixture.listReads+1;document.getElementById('dealsRefresh').click();});
  await page.waitForFunction(()=>typeof bulkFixture.release==='function');
  await dialog.getByRole('button',{name:'Apply',exact:true}).click();
  await dialog.getByText('Completed: 1 · Failed: 0 · Unconfirmed: 0').waitFor();
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await card('A').waitFor({state:'detached'});
  await page.evaluate(()=>bulkFixture.release());
  await page.waitForFunction(()=>document.getElementById('dealCount').textContent.startsWith('1'));
  assert.equal(await card('A').count(),0,'late old list must not override CRM receipt');
  assert.equal(await card('B').count(),1);
  await page.waitForFunction(()=>document.getElementById('dealCount').textContent.startsWith('1'));
  assert.equal(await stage.inputValue(),key('before'));
  await card('B').check();
  await page.locator('[data-deal-bulk-toolbar]').getByRole('button',{name:'Delete',exact:true}).click();
  await dialog.getByRole('button',{name:'Delete',exact:true}).click();
  await dialog.getByText('Completed: 1 · Failed: 0 · Unconfirmed: 0').waitFor();
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await card('B').waitFor({state:'detached'});
  await page.waitForFunction(()=>document.getElementById('dealCount').textContent.startsWith('0'));
  assert.equal(await stage.inputValue(),key('before'));
  await stage.selectOption(key('after'));
  await card('A').waitFor();
  const rows=await page.evaluate(()=>bulkFixture.writes);
  assert.deepEqual(rows.map(row=>row.action),['move_stage','archive']);
  assert.equal(rows[0].local_only,true);
  await page.reload();
  await card('A').waitFor();
  assert.equal(await stage.inputValue(),key('after'));
  await card('A').check();
  await page.locator('[data-deal-bulk-toolbar]').getByRole('button',{name:'Delete',exact:true}).click();
  await page.evaluate(()=>bulkFixture.holdWrite=true);
  await dialog.getByRole('button',{name:'Delete',exact:true}).click();
  await page.waitForFunction(()=>typeof bulkFixture.finishWrite==='function');
  await page.evaluate(()=>{window.tenantAppNavigate('tasks',false);bulkFixture.finishWrite();});
  await page.waitForFunction(()=>document.getElementById('view-tasks').classList.contains('active'));
  await page.evaluate(()=>window.tenantAppNavigate('deals',false));
  await card('A').waitFor({state:'detached'});
  await page.waitForFunction(()=>document.getElementById('dealCount').textContent.startsWith('0'));
  await page.close();
 }console.log('PASS mass CRM move/archive refresh latest rows/count and server stage preference, 390/1440');}
 finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
