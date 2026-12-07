const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {installFixture,installDeals,html}=require('./deal_source_picker_fixture.cjs');
function stageFixture(){
  const base=window.fetch;
  const key='fixture-native-stage-visibility';
  const id='10000000-0000-4000-8000-000000000101';
  const deal={id,title:'Native Alpha',pipeline_id:'1',stage_id:'10',stage_name:'Working',pipeline_name:'Native pipeline',actions:{view:true,update:true},updated_at:'2026-12-01T08:00:00Z'};
  const workflows=['10','11','12'].map((stage_id,i)=>({pipeline_id:'1',pipeline_name:'Native pipeline',stage_id,stage_name:['Working','Hidden stage','Keep visible'][i]}));
  window.fetch=(url,opt={})=>{
    const u=new URL(url,location.href), reply=value=>Promise.resolve(new Response(JSON.stringify({success:true,...value}),{headers:{'Content-Type':'application/json'}}));
    if(u.pathname==='/api/platform/crm/deal-view-preferences'){
      const saved=JSON.parse(sessionStorage.getItem(key)||'[]');
      if(opt.method==='POST'){const body=JSON.parse(opt.body);if(body.hidden_native_stages)sessionStorage.setItem(key,JSON.stringify(body.hidden_native_stages));}
      return reply({source:'native',mode:'kanban',hidden_native_stages:JSON.parse(sessionStorage.getItem(key)||JSON.stringify(saved))});
    }
    if(u.pathname==='/api/platform/crm/native/deals')return u.searchParams.has('options')?reply({workflows,contacts:[],members:[]}):reply({deals:[deal]});
    if(u.pathname==='/api/platform/crm/native/deals/'+id)return reply({deal});
    return base(url,opt);
  };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+stageFixture.toString()+')()');
  const dealController=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8');
  const shell=html().replace('</body>',()=>'<script>'+dealController.replace(/<\/script/gi,'<\\/script')+'</script></body>');
  await page.route('https://fixture.test/**',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=en');
  const visibleColumn=page.getByRole('heading',{name:'Hidden stage',exact:true});
  await visibleColumn.waitFor();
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
  assert.deepEqual(await card.locator('.deal-stage-menu-group button').allTextContents(),['Working✓','Keep visible✓']);
  assert.equal(await visibleColumn.count(),0);
  await page.close();
  console.log('PASS native stage visibility saved, restored, and applied to board and deal picker');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
