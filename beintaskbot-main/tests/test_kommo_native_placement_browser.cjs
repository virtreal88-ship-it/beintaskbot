const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
function placementFixture(){
  taskFlowFixture.profile.integrations=[{provider:'kommo',status:'disconnected'}];
  const fetchBase=window.fetch;
  const rev='1'.repeat(64), next='2'.repeat(64), storedKey='fixture-kommo-placement';
  window.placementWrites=[];
  window.placementOpens=[];
  const result=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
  window.fetch=async(url,opts={})=>{
    const u=new URL(url,location.href),p=u.pathname;
    if(p==='/api/platform/crm/deals/native-placement'){
      const command=JSON.parse(opts.body);
      placementWrites.push({command,actor:u.searchParams.get('expected_user_id')});
      const placement={pipeline_id:'1',stage_id:'10',pipeline_name:'Native pipeline',stage_name:'Native stage',stage_color:null};
      sessionStorage.setItem(storedKey,JSON.stringify(placement));
      return result({lead_id:command.lead_id,native_placement_revision:next,native_placement:placement});
    }
    if(p==='/api/platform/crm/deal'){
      placementOpens.push(u.searchParams.get('lead_id'));
      return result({deal:{kommo_lead_id:1,name:'Kommo Alpha',native_placement:JSON.parse(sessionStorage.getItem(storedKey))}});
    }
    const response=await fetchBase(url,opts);
    if(p==='/api/platform/crm/deal-view-preferences'){
      const data=await response.json(), patch=opts.body?JSON.parse(opts.body):{};
      if(patch.pipeline)sessionStorage.setItem('fixture-placement-pipeline',patch.pipeline);
      return result({...data,pipeline:sessionStorage.getItem('fixture-placement-pipeline')||'all'});
    }
    if(p==='/api/platform/crm/deals'){
      const data=await response.json(),placement=JSON.parse(sessionStorage.getItem(storedKey));
      return result({...data,deals:data.deals.map(row=>String(row.kommo_lead_id)==='1'?{
        ...row,native_placement_revision:placement?next:rev,...(placement?{native_placement:placement}:{})
      }:{...row,native_placement_unverified:true})});
    }
    if(p==='/api/platform/crm/native/deals'&&u.searchParams.has('options')){
      const data=await response.json();
      return result({...data,workflows:data.workflows.map(row=>({...row,can_manage_columns:true}))});
    }
    return response;
  };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
   for(const width of [390,1440]){
    const page=await browser.newPage({viewport:{width,height:900}});
    await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+placementFixture.toString()+')()');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html()}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const cols=page.locator('[data-native-pipeline="1"][data-native-stage="10"]');
    const target=cols.locator('[data-deal-source="kommo"][data-deal-open-surface="1"]');
    const first=page.locator('[data-deal-source="kommo"][data-deal-open-surface="1"]');
    await first.getByRole('combobox',{name:'Внутренний этап',exact:true}).selectOption(JSON.stringify(['1','10']));
    await first.getByRole('button',{name:'Перенести внутри CRM',exact:true}).click();
    await target.waitFor();
    assert.equal(await first.count(),1);
    assert.equal(await page.locator('[data-kommo-stage-key] [data-deal-open-surface="1"]').count(),0);
    assert.equal((await page.evaluate(()=>placementWrites))[0].command.lead_id,'1');
    assert.equal((await page.evaluate(()=>placementWrites))[0].command.revision,'1'.repeat(64));
    await page.getByText('Перенос недоступен: источник этой сделки не подтверждён.').waitFor();
    await page.reload();
    await target.waitFor();
    await page.getByRole('combobox',{name:'Воронка',exact:true}).selectOption('native|1');
    await target.waitFor();
    await page.waitForFunction(()=>document.querySelectorAll('[data-deal-source="kommo"]').length===1);
    await page.getByRole('button',{name:'Таблица',exact:true}).click();
    const tableRow=page.locator('tr[data-deal-source="kommo"][data-deal-open-surface="1"]');
    await tableRow.getByText('Native stage',{exact:true}).waitFor();
    await tableRow.getByText('Kommo Alpha',{exact:true}).click();
    await page.waitForFunction(()=>placementOpens.includes('1'));
    await page.close();
   }
   console.log('PASS: local move preserves one original card, pipeline filter, reload, original route and unverified status');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
