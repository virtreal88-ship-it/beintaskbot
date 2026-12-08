
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH});
 try{
  const page=await browser.newPage();
  let commits=0,profileReads=0;
  const member={role:'owner',active:true,tenant_id:'a',telegram_id:11};
  await page.route('https://workflow.fixture/**',async route=>{
   const path=new URL(route.request().url()).pathname, json=x=>route.fulfill({json:{success:true,...x}});
   if(path==='/app')return route.fulfill({contentType:'text/html',body:`<form action="/unexpected"><section id="profile-company-settings"></section></form><script>window.tenantProfileSnapshot={member:${JSON.stringify(member)}};window.tenantHotOrderSettings={render:()=>'',install:()=>{},read:()=>({})};window.prompt=()=> 'CRM funnel';</script><script src="/workflow.js"></script>`});
   if(path==='/workflow.js')return route.fulfill({contentType:'text/javascript; charset=utf-8',body:fs.readFileSync('docs/tenant-workflow.js','utf8')});
   if(path==='/api/platform/me'){profileReads++;return profileReads===1?json({member}):route.fulfill({status:503,json:{success:false}});}
   if(path.endsWith('/catalog'))return json({pipelines:[],warnings:[]});
   if(path==='/api/platform/workflow'&&route.request().method()==='POST'){
    const body=route.request().postDataJSON();commits++;
    assert.equal(body.pipelines.length,1);assert.equal(body.pipelines[0].settings.provider,'beintaskbot');assert.equal(body.stages.length,1);
    return json({pipelines:body.pipelines,stages:body.stages,policies:[]});
   }
   if(path==='/api/platform/workflow')return json({pipelines:[],stages:[],policies:[]});
   return route.abort();
  });
  await page.goto('https://workflow.fixture/app');
  await page.locator('#wfLoad').click();
  await page.locator('#wfAddLocalPipeline').click();
  await page.getByText('CRM funnel',{exact:true}).click();
  await page.locator('#wfSave').click();
  await page.waitForFunction(()=>document.getElementById('wfResult').textContent.startsWith('Ayarlar saxlan'));
  assert.equal(commits,1);
  assert.equal(page.url(),'https://workflow.fixture/app');
  assert.equal(await page.locator('details[open][data-pipeline]').count(),1);
  await page.waitForFunction(()=>document.getElementById('wfSave').disabled===false);
  assert.equal(profileReads,2);
  assert.equal(await page.locator('#wfResult').textContent(),'Ayarlar saxlanıldı.');
  console.log('PASS: workflow save stays on screen and preserves confirmed receipt after profile refresh fails');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
