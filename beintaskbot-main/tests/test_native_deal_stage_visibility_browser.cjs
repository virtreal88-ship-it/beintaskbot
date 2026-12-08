const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {installFixture,installDeals,html}=require('./deal_source_picker_fixture.cjs');
function stageFixture(){
  const base=window.fetch;
  const key='fixture-native-stage-visibility';
  const customer={id:'20000000-0000-4000-8000-000000000201',display_name:'Fixture Customer',phone:'0505054455'};
  taskFlowFixture.profile.capabilities.actions.customers={view:true};
  window.fixtureDealPosts=[];
  const id='10000000-0000-4000-8000-000000000101';
  const deal={id,title:'Native Alpha',pipeline_id:'1',stage_id:'10',stage_name:'Working',pipeline_name:'Native pipeline',actions:{view:true,update:true},updated_at:'2026-12-01T08:00:00Z'};
  const workflows=['10','11','12','13','14'].map((stage_id,i)=>({pipeline_id:'1',pipeline_name:'Native pipeline',stage_id,stage_name:['Working','Hidden stage','Keep visible','Mirrored hidden stage','Неразобранное'][i]}));
  window.fetch=(url,opt={})=>{
    const u=new URL(url,location.href), reply=value=>Promise.resolve(new Response(JSON.stringify({success:true,...value}),{headers:{'Content-Type':'application/json'}}));
    if(u.pathname==='/api/platform/crm/deal-board-preferences')
      return reply({catalog:[{pipeline_id:25,name:' Native pipeline ',stages:[{stage_id:63,name:'Mirrored hidden stage'}]}],hidden_stage_keys:['25:63']});
    if(u.pathname==='/api/platform/crm/deal-view-preferences'){
      const saved=JSON.parse(sessionStorage.getItem(key)||'[]');
      if(opt.method==='POST'){const body=JSON.parse(opt.body);if(body.hidden_native_stages)sessionStorage.setItem(key,JSON.stringify(body.hidden_native_stages));}
      return reply({source:'native',mode:'kanban',hidden_native_stages:JSON.parse(sessionStorage.getItem(key)||JSON.stringify(saved))});
    }
    if(u.pathname==='/api/platform/crm/native/deals'){
      if(u.searchParams.has('options'))return reply({workflows,contacts:[],members:[]});
      if(u.searchParams.has('contact_search'))return reply({contacts:[customer]});
      if(opt.method==='POST'){
        if(window.rejectFixtureSave)return Promise.resolve(new Response(JSON.stringify({success:false,error:'scoped_relation_sync_not_configured'}),{status:409,headers:{'Content-Type':'application/json'}}));
        const body=JSON.parse(opt.body);fixtureDealPosts.push(body);return reply({deal:{...deal,...body,title:body.title,sync:{mode:'scoped_scalar',state:body.contact_id?'needs_verification':'unchanged',local_saved:true}}});
      }
      return reply({deals:[deal,{...deal,id:'10000000-0000-4000-8000-000000000102',stage_id:'14',stage_name:'Неразобранное',title:'Inbox fixture'}]});
    }
    if(u.pathname==='/api/platform/crm/native/deals/'+id)return reply({deal});
    return base(url,opt);
  };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+stageFixture.toString()+')()');
  const dealController=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8')+'\n'+fs.readFileSync('docs/tenant-crm-save-receipt.js','utf8');
  const shell=html().replace('</body>',()=>'<script>'+dealController.replace(/<\/script/gi,'<\\/script')+'</script></body>');
  await page.route('https://fixture.test/**',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=en');
  const visibleColumn=page.getByRole('heading',{name:'Hidden stage',exact:true});
  await visibleColumn.waitFor();
  assert.equal(await page.getByRole('heading',{name:'Неразобранное',exact:true}).count(),0);
  assert.equal(await page.getByText('Inbox fixture',{exact:true}).count(),0);
  await page.getByRole('button',{name:'Columns',exact:true}).click();
  const settings=page.getByRole('dialog',{name:'Columns',exact:true});
  const check=settings.getByRole('checkbox',{name:'Hidden stage',exact:true});
  await settings.getByText('Hidden stage',{exact:true}).click();
  assert.equal(await check.isChecked(),false);
  await settings.getByRole('button',{name:'Save',exact:true}).click();
  await settings.waitFor({state:'hidden',timeout:2500}).catch(async e=>{console.log(await settings.innerText(),await page.evaluate(()=>[sessionStorage.getItem('fixture-native-stage-visibility'),window.taskFlowFixture.calls.filter(x=>x.path.includes('deal-view-preferences'))]));throw e;});
  await visibleColumn.waitFor({state:'hidden'});
  await page.reload();
  await page.getByText('Native Alpha',{exact:true}).filter({visible:true}).first().click();
  const card=page.locator('#nativeEntityCard');
  await card.locator('.deal-stage-menu-group button').last().waitFor({state:'attached'});
  assert.deepEqual(await card.locator('.deal-stage-menu-group button').allTextContents(),['Working✓','Keep visible✓','Неразобранное✓']);
  assert.equal(await visibleColumn.count(),0);
  await card.getByRole('button',{name:'Close',exact:true}).first().click();
  await page.locator('#nativeDealCreate').click();
  const stage=page.locator('#nativeDealStageCombined');
  await stage.locator('option').last().waitFor({state:'attached'});
  assert.deepEqual(await stage.locator('option').allTextContents(),['Working','Keep visible']);
  assert.equal(await stage.inputValue(),JSON.stringify(['1','10']));
  const create=page.locator('#nativeDealModal');
  const stagePicker=create.getByRole('button',{name:'Pipeline and stage'});
  await stagePicker.click();
  await create.getByRole('option',{name:/Keep visible/}).click();
  assert.equal(await stage.inputValue(),JSON.stringify(['1','12']));
  const form=create.locator('#nativeDealForm');
  await form.evaluate(node=>node.requestSubmit());
  await page.waitForFunction(()=>fixtureDealPosts.length===1);
  assert.equal(await page.evaluate(()=>fixtureDealPosts[0].contact_id),null);
  assert.match(await page.evaluate(()=>fixtureDealPosts[0].title),/^Deal № [0-9]{6}$/);
  assert.equal(await page.evaluate(()=>fixtureDealPosts[0].stage_id),'12');
  assert.equal(await create.locator('#nativeDealSyncReceipt').isVisible(),false);
  await create.getByRole('button',{name:'Close',exact:true}).first().click();
  await page.locator('#nativeDealCreate').click();
  await stagePicker.click();
  await create.getByRole('option',{name:/Keep visible/}).click();
  const field=create.locator('#nativeDealContactLookup input');
  await field.fill('Fixture');
  await create.getByRole('button',{name:/Fixture Customer/}).click();
  await create.locator('[data-native-deal-selected-person] .deal-person-avatar').waitFor();
  assert.equal(await create.locator('[data-native-deal-selected-person] [data-deal-client-phone]').innerText(),'0505054455');
  assert.equal(await create.getByRole('button',{name:'Detach',exact:true}).isVisible(),true);
  await create.locator('#nativeDealTitle').fill('Custom deal title');
  const panel=create.locator('.deal-info-panel');
  const before=await panel.boundingBox();
  await page.evaluate(()=>window.rejectFixtureSave=true);
  await form.evaluate(node=>node.requestSubmit());
  const warning=create.locator('#nativeDealModalError');
  await warning.waitFor();
  assert.equal(await warning.evaluate(node=>getComputedStyle(node).position),'fixed');
  assert.equal(await warning.innerText(),'Deal not saved: the server rejected the customer link.');
  assert.equal(await page.locator('#crmSaveSuccess').isVisible(),false);
  const after=await panel.boundingBox();
  assert.deepEqual(after,before);
  assert.equal(await page.evaluate(()=>fixtureDealPosts.length),1);
  await page.evaluate(()=>window.rejectFixtureSave=false);
  await form.evaluate(node=>node.requestSubmit());
  await page.waitForFunction(()=>fixtureDealPosts.length===2);
  const submitted=await page.evaluate(()=>fixtureDealPosts[1]);
  assert.equal(submitted.contact_id,'20000000-0000-4000-8000-000000000201');
  assert.equal(submitted.stage_id,'12');
  assert.equal(submitted.title,'Custom deal title');
  const success=page.locator('#crmSaveSuccess');
  await success.waitFor();
  assert.equal(await success.innerText(),'Successfully saved in Beintaskbot.');
  assert.equal(await warning.isVisible(),false);
  const receipt=create.locator('#nativeDealSyncReceipt');
  await receipt.waitFor();
  const [ok,info]=await Promise.all([success.boundingBox(),receipt.boundingBox()]);
  assert.ok(info.y>=ok.y+ok.height,'The sync alert must be below the save confirmation');
  await page.close();
  console.log('PASS native stage visibility saved, restored, and applied to board, edit picker, and create picker');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
