const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_PATH || '../.support-test-deps/node_modules/playwright');

(async()=>{
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||chromium.executablePath()});
  try {
    const context = await browser.newContext();
    const crm = await context.newPage();
    await crm.goto(process.env.PDF_TEST_ORIGIN);
    await crm.evaluate(({tenant,thread,revision})=>{
      const log=document.querySelector('main'),form=document.querySelector('form');
      const view={route:{conversation_id:thread,source_revision:revision},abort:new AbortController(),log,
        input:form.querySelector('input'),notice:document.querySelector('p'),panelButton:{disabled:false}};
      // The authenticated PDF must never become a reusable CRM-origin blob URL.
      URL.createObjectURL = ()=>{throw Error('Unexpected PDF blob URL');};
      const api=window.tenantInstagramMedia.mount({view,member:{tenant_id:tenant,telegram_id:'11'},form,isCurrent:()=>true});
      const message=document.createElement('article');
      message.innerHTML='<footer class="operator-message-meta"><span data-message-footer-actions></span></footer>';log.append(message);
      api.render(message,{id:'m1',direction:'incoming',attachments:[{kind:'file',name:'Sample',
        key:'a'.repeat(32),available:true}]});
      window.closeDialogFixture=()=>{api.dispose();view.abort.abort();log.replaceChildren();};
    },{tenant:process.env.PDF_TEST_TENANT,thread:process.env.PDF_TEST_THREAD,revision:process.env.PDF_TEST_REVISION});
    const link=crm.locator('a[target="_blank"]');
    const url=await link.getAttribute('href');
    assert.equal(await link.getAttribute('rel'),'noopener noreferrer');
    const [pdf,response]=await Promise.all([context.waitForEvent('page'),context.waitForEvent('response',
      r=>r.request().isNavigationRequest()&&new URL(r.url()).searchParams.get('preview')==='1'),link.click()]);
    assert.equal(response.status(),200);
    const href=new URL(url,crm.url());
    // Chromium rewrites CSP in its native PDF document. Check the wire headers separately.
    const headers=(await context.request.get(href.href)).headers();
    assert.equal(headers['content-type'],'application/pdf');
    assert.equal(headers['content-disposition'],'inline');
    assert.equal(headers['cache-control'],'no-store');
    assert.equal(headers['x-frame-options'],'DENY');
    assert.match(headers['content-security-policy'],/(?:^|;)\s*sandbox(?:;|$)/);
    assert.equal(await pdf.evaluate(()=>window.opener===null),true);
    // The privileged Chrome PDF viewer must actually parse and display one page.
    const deadline=Date.now()+10000;
    let rendered=false;
    while(!rendered&&Date.now()<deadline){
      const frame=pdf.frames().find(f=>f.url().startsWith('chrome-extension:'));
      if(frame) rendered=await frame.evaluate(()=>document.querySelector('pdf-viewer')?.shadowRoot
        ?.querySelector('#toolbar')?.docLength===1).catch(()=>false);
      if(!rendered) await new Promise(r=>setTimeout(r,100));
    }
    assert(rendered,'Chromium did not render the PDF page');
    for(const [changes,status] of [[{message:'html'},415],[{preview:'2'},400],[{download:'1'},400],[{source_revision:'0'.repeat(64)},409]]){
      const altered=new URL(href);for(const [key,value] of Object.entries(changes))altered.searchParams.set(key,value);
      assert.equal((await context.request.get(altered.href)).status(),status);
    }
    const download=new URL(href);download.searchParams.delete('preview');download.searchParams.set('download','1');
    assert.equal((await context.request.get(download.href)).headers()['content-disposition'],'attachment');
    await crm.evaluate(()=>window.closeDialogFixture());
    assert.equal(await crm.locator('a[href*="preview="]').count(),0);
    await context.request.post(new URL('/fixture/revoke',crm.url()).href);
    const denied=await pdf.reload({waitUntil:'domcontentloaded'});
    assert.equal(denied.status(),404);
    assert.equal(denied.headers()['content-type'].split(';')[0],'application/json');
    assert.equal((await context.request.get(href.href)).status(),404);
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
