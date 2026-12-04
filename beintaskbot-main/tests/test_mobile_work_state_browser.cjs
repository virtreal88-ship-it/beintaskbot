/* Work position survives a document restart, not an account boundary. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const source=fs.readFileSync(path.resolve(__dirname,'../docs/tenant-dialog-online-cache.js'),'utf8');
const tenant='00000000-0000-4000-8000-000000000101';
const channel='00000000-0000-4000-8000-000000000201';
const route={provider:'connect',channel_id:channel,conversation_id:'test@s.whatsapp.net',lead_id:41};
const work={view:'dialogs',listScroll:284,dialog:{route,draft:'Synthetic draft',quote:'saved-msg',
  position:{id:'reading-msg',oldestId:'older-msg',offset:-14,loadedCount:20,atBottom:false}}};
const setOwner=(page,user)=>page.evaluate(async({tenant,user})=>{
  document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{member:{tenant_id:tenant,telegram_id:user,
    active:true,role:'employee',permissions:['dialogs']}}}));
  await tenantDialogOnlineCache.flushed();
},{tenant,user});
(async()=>{const browser=await chromium.launch({args:['--no-sandbox']});try{
  const page=await browser.newPage({viewport:{width:390,height:780}});
  await page.route('**/*',r=>r.fulfill({contentType:'text/html',body:'<!doctype html><script>'+source.replace(/<\/script/gi,'<\\/script')+'</script>'}));
  const read=user=>page.evaluate(({tenant,user})=>tenantDialogOnlineCache.readWork(tenant,user),{tenant,user});
  await page.goto('https://resume.fixture/app');await setOwner(page,33);
  await page.evaluate(async({tenant,work})=>{
    await tenantDialogOnlineCache.saveWork(tenant,33,{...work,permission:'fake',dialog:{...work.dialog,
      transcript:['should never be stored'],proof:'fake',route:{...work.dialog.route,password:'irrelevant'}}});
  },{tenant,work});
  assert.deepEqual(await read(33),work,'only whitelisted work state can be stored');
  assert.equal(await read(34),null,'wrong identity cannot read another employee work');
  await page.evaluate(async tenant=>{
    await tenantDialogOnlineCache.saveWork(tenant,33,{listScroll:285});
    document.dispatchEvent(new CustomEvent('tenant-auth-invalid',{detail:{pagehide:true}}));
  },tenant);
  assert.equal(await read(33),null,'a suspended unauthenticated document cannot read old work');
  await page.reload();await setOwner(page,33);
  assert.deepEqual(await read(33),{...work,listScroll:285});
  await setOwner(page,34);assert.equal(await read(34),null);
  await setOwner(page,33);assert.equal(await read(33),null,'identity switch purges saved material');
  await page.evaluate(async({tenant,work})=>{
    await tenantDialogOnlineCache.saveWork(tenant,33,work);
    document.dispatchEvent(new CustomEvent('tenant-auth-invalid'));
    await tenantDialogOnlineCache.flushed();
  },{tenant,work});
  await setOwner(page,33);assert.equal(await read(33),null,'confirmed session invalidation purges the record');
  console.log('PASS scoped mobile work state: restart, account boundary, logout, no access proof or transcript');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
