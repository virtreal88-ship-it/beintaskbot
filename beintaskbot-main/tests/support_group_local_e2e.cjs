const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
(async()=>{
 const {GROUP_E2E_ORIGIN:origin,GROUP_E2E_CASE:ticket}=process.env;assert.ok(origin&&ticket);
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}}),writes=[];
  page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname.startsWith('/api/'))writes.push(new URL(request.url()).pathname);});
  await page.goto(origin+'/app?view=support');await page.locator('[data-support-id="'+ticket+'"]').click();
  await page.locator('#supportTicketTitle').waitFor();
  assert.equal(await page.locator('#supportTab-developer').count(),0,'the group case has no developer tab');
  assert.equal(await page.locator('[id^=supportDeveloper]').count(),0,'no developer composer or history is mounted');
  assert.equal(await page.locator('#supportTab-overview').count(),1);
  assert.equal(await page.locator('#supportTab-dialog').count(),1);
  assert.equal(writes.length,0,'opening a group case performs no writes or sends');
  await page.locator('#supportTab-overview').click();
  assert.equal(await page.locator('#supportHistory').count(),0,'the overview does not render a WhatsApp transcript');
  await page.locator('#supportActionLog').waitFor({state:'visible'});
  assert.equal(writes.length,0);
  console.log('PASS local group case: action log is available, developer tab is absent, and no writes are sent');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
