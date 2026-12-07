const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const filename=path.join(__dirname,'../docs/tenant-instagram-comments.js');
const labels={
  en:['Reply publicly','Publish reply','Reply in Direct','Send private reply','Hide','Delete','View replies','Close'],
  ru:['Ответить публично','Опубликовать ответ','Ответить в Direct','Отправить личный ответ','Скрыть','Удалить','Ответы на комментарий','Закрыть'],
  az:['Açıq cavab ver','Cavabı paylaş','Direct-də cavab ver','Şəxsi cavabı göndər','Gizlət','Sil','Şərhə cavablar','Bağla']
};
async function test(browser,width,lang,embedded=false){
  const page=await browser.newPage({viewport:{width,height:790}});const errors=[],posts=[];let canWrite=true;
  const [pub,sendPub,priv,sendPriv,hide,del,replies,close]=labels[lang];
  const model={id:'101',media:'799',parent:null,username:'customer',body:'Fixture',created:Math.floor(Date.now()/1000),
    caption:'Verified caption',kind:'REELS',permalink:'https://www.instagram.com/reel/fixture/',private_available:true,hidden:false};
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',route=>{
    if(route.request().isNavigationRequest())return route.fulfill({contentType:'text/html',body:'<main><div id="publications"></div><section id="detail"></section><footer id="footer"></footer></main>'});
    const req=route.request(),url=new URL(req.url());assert.match(url.pathname,/\/integrations\/instagram\/comments$/);
    if(req.method()==='POST'){
      const cmd=req.postDataJSON();assert.equal(cmd.id,'101');assert.equal(cmd.generation,'a'.repeat(32));posts.push(cmd);
      if(cmd.action==='private_reply')model.private_available=false;
      return route.fulfill({json:{state:'accepted',receipt:'201'}});
    }
    const items=url.searchParams.has('parent')?[{...model,parent:'101',id:'888',body:'Linked reply'}]:[model];
    return route.fulfill({json:{generation:'a'.repeat(32),items,can_reply:canWrite,can_delete:canWrite,sync_status:'ok'}});
  });
  await page.goto('https://crm.test/app');
  if(embedded)await page.addScriptTag({path:path.join(__dirname,'../docs/tenant-comment-publications.js')});
  await page.addScriptTag({path:filename});
  await page.evaluate(({lang,embedded})=>{window.tenantI18n={language:lang};window.launch=()=>{
    window.controller=new AbortController();
    const panel=embedded?{list:document.querySelector('#publications'),detail:document.querySelector('#detail'),
      footer:document.querySelector('#footer'),select(){}}:undefined;
    window.tenantInstagramComments.open({tenant_id:'fixture',telegram_id:77},window.controller.signal,panel);
  };window.launch();},{lang,embedded});
  const visible=(name)=>page.getByRole('button',{name,exact:true});
  if(embedded){
    await page.locator('.operator-comment-menu summary').click();
    await page.locator('.operator-comment-menu').getByRole('button',{name:pub,exact:true}).click();
    assert.equal(await page.locator('#footer .operator-comment-quote').getByText('Fixture',{exact:true}).count(),1);
    assert.equal(await page.locator('#footer .operator-comment-field').getByRole('textbox',{name:pub}).count(),1);
    assert.equal(await page.locator('#footer .operator-comment-field').getByRole('button',{name:sendPub}).count(),1);
    assert.equal(await visible(sendPub).isDisabled(),true);
  }else await visible(pub).click();
  await page.getByRole('textbox',{name:pub}).fill('Public text');assert.equal(posts.length,0);
  await visible(sendPub).click();await page.getByRole('button',{name:priv,exact:true}).waitFor();
  await visible(priv).click();await page.getByRole('textbox',{name:priv}).fill('Private text');await visible(sendPriv).click();
  await page.waitForFunction(label=>![...document.querySelectorAll('button')].some(node=>node.textContent===label),priv);
  assert.deepEqual(posts.map(x=>[x.action,x.text]),[['public_reply','Public text'],['private_reply','Private text']]);
  assert.notEqual(posts[0].request,posts[1].request);
  await visible(replies).click();await page.getByText('Linked reply',{exact:true}).waitFor();
  if(embedded)await page.evaluate(()=>{window.controller.abort();for(const id of ['publications','detail','footer'])document.getElementById(id).replaceChildren();});
  else await visible(close).click();
  canWrite=false;await page.evaluate(()=>window.launch());await page.getByText('Fixture',{exact:true}).waitFor();
  for(const label of [pub,priv,hide,del])assert.equal(await visible(label).count(),0);
  await page.evaluate(()=>window.controller.abort());assert.equal(await page.getByRole('dialog').count(),0);
  assert.deepEqual(errors,[]);await page.close();console.log('PASS Instagram comments',width,lang,embedded?'embedded':'standalone');
}
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||undefined});
  try{for(const [width,lang] of [[1366,'en'],[390,'ru'],[360,'az']])await test(browser,width,lang);await test(browser,390,'ru',true);}
  finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
