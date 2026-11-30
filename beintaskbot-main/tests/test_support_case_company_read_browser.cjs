/* Synthetic responses: exercise the case-only, read-only fallback. */
const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE || '../.support-test-deps/node_modules/playwright');
const base='https://case-company.test', endpoint='/api/platform/operator/dialog-company';
const companies=[{id:'a',name:'Alpha',revision:'1'},{id:'b',name:'Beta',revision:'2'}];

async function check(browser,width){
  const page=await browser.newPage({viewport:{width,height:800}}), calls=[];
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(req.isNavigationRequest())return route.fulfill({contentType:'text/html',body:'<html><body><main id="host"></main></body></html>'});
    if(url.pathname!==endpoint)return route.fulfill({status:403,json:{success:false}});
    const data=req.method()==='POST'?req.postDataJSON():Object.fromEntries(url.searchParams);
    calls.push({method:req.method(),data});
    if(req.method()==='GET'&&!data.case_id)return route.fulfill({status:403,json:{success:false}});
    if(req.method()==='GET')return route.fulfill({json:{success:true,company_set:{companies,active_company_id:'a',can_manage:false,case_read_only:true}}});
    assert.equal(data.case_id,'case-1');
    if(data.action==='company_profile')return route.fulfill({json:{success:true,company_profile:{state:'available',balance:data.expected_company_id==='a'?11:22,actions:{task:false,credit:false}}}});
    return route.fulfill({json:{success:true,company_section:{state:'available',rows:[]}}});
  });
  await page.goto(base+'/app');
  await page.evaluate(()=>{window.tenantI18n={language:'en'};});
  await page.addScriptTag({path:path.resolve(__dirname,'../docs/tenant-dialog-company.js')});
  await page.evaluate(()=>window.tenantDialogueCompany.mount({host:document.querySelector('#host'),
    route:{provider:'connect',lead_id:41,channel_id:'source',conversation_id:'123@s.whatsapp.net'},
    member:{tenant_id:'tenant',telegram_id:7},caseId:'case-1',embedded:true,visible:true,
    bindingEnabled:true,multiCompany:true,isCurrent:()=>true}));
  const host=page.locator('#host');
  await host.getByRole('button',{name:'Alpha',exact:true}).waitFor();
  await host.getByText(/11/).waitFor();
  await host.getByRole('button',{name:'Beta',exact:true}).click();
  await host.getByText(/22/).waitFor();
  assert.equal(calls.filter(c=>c.method==='POST'&&c.data.action==='select_company').length,0);
  assert.equal(calls.filter(c=>c.method==='POST'&&c.data.action==='company_profile').length,2);
  assert.equal(await host.getByRole('button',{name:/Unlink company/}).count(),0);
  await page.close();
}
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||undefined});
  try{for(const width of [390,1440])await check(browser,width);console.log('PASS case company read-only fallback desktop/mobile');}
  finally{await browser.close();}})().catch(error=>{console.error(error);process.exitCode=1;});
