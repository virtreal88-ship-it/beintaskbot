/* Real Chromium and current /app assets; only HTTP payloads are synthetic. No provider or production traffic. */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const {docs,assets,appHtml,installNativeTaskFixture,installNativeCompanyDealFixture}=require('./native_company_deal_fixture.cjs');
async function diagnose(page,error){try{console.error('CRM_BROWSER_FAILURE',JSON.stringify(await page.evaluate(()=>({url:location.href,activeViews:[...document.querySelectorAll('.view.active')].map(n=>n.id),profile:window.tenantProfileSnapshot,create:{hidden:document.querySelector('#nativeDealCreate')?.hidden,display:getComputedStyle(document.querySelector('#nativeDealCreate')).display},section:{className:document.querySelector('#view-deals')?.className,display:getComputedStyle(document.querySelector('#view-deals')).display},recentCalls:window.nativeTaskFixture?.calls.slice(-12)}))))}catch(_){}return error}
const server=http.createServer((req,res)=>{const u=new URL(req.url,'http://fixture.test');if(u.pathname.startsWith('/assets/')){const name=path.basename(u.pathname);if(!assets.includes(name)){res.writeHead(404);return res.end()}res.writeHead(200,{'Content-Type':'text/javascript'});return res.end(fs.readFileSync(path.join(docs,name)))}res.writeHead(200,{'Content-Type':'text/html'});res.end(appHtml())});
(async()=>{await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));let browser;try{
 browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const origin='http://127.0.0.1:'+server.address().port;
 const setup=async(width,config)=>{const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[];await context.addInitScript(installNativeTaskFixture,{});await context.addInitScript(installNativeCompanyDealFixture,config);await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());page.on('pageerror',e=>errors.push(e.message));await page.goto(origin+'/app?view=deals');await page.waitForFunction(()=>window.tenantProfileSnapshot?.member?.tenant_id);const ids=await page.evaluate(()=>nativeTaskFixture.ids);return{context,page,errors,ids}};
 const posts=page=>page.evaluate(()=>nativeTaskFixture.calls.filter(c=>c.method==='POST'));
 const dealData=async page=>{
  const tab=page.locator('[data-deal-pane=data]');
  await tab.waitFor({state:'attached'});
  if(await tab.isVisible()&&await tab.getAttribute('aria-selected')==='false')await tab.click();
  return page.locator('#nativeEntityCard.show .deal-info-panel');
 };
 for(const width of [1280,390]){
  let b=await setup(width,{dealUpdate:true,companyUpdate:false});try{const{page,ids}=b;
   await page.locator('[data-feed-deal="'+ids.deal+'"]').click();
   const data=await dealData(page),company=data.locator('.deal-company-from-contact').filter({visible:true});
   await company.filter({hasText:'Source company'}).waitFor();
   assert.equal(await company.getAttribute('aria-disabled'),'true');
   assert.equal(await data.locator('[data-deal-link-company],[data-deal-unlink-company]').count(),0);
   assert.deepEqual(await posts(page),[]);
   const bounds=await page.locator('#nativeEntityCard .modal-card').boundingBox();
   assert(bounds&&bounds.x>=0&&bounds.x+bounds.width<=width+1,'card fits viewport');
   await page.screenshot({path:'/tmp/crm-source-deal-'+width+'.png'});
   await page.locator('#nativeEntityCard [data-crm-header-close]:visible').click();
   await page.locator('#nativeEntityCard').waitFor({state:'hidden'});
   assert.deepEqual(b.errors,[]);
  }catch(error){throw await diagnose(b.page,error)}finally{await b.context.close()}
  b=await setup(width,{companyUpdate:true,dealUpdate:false});try{const{page,ids}=b;if(await page.locator('#nativeCrmNav').getAttribute('open')===null)await page.locator('#nativeCrmNav > summary').click();await page.locator('.nav [data-view=companies]').click();await page.locator(`[data-native-open="company:${ids.company}"]`).click();await page.locator('[data-company-tab=deals]').click();await page.locator('#companyCardDealSelect').selectOption(ids.otherDeal);await page.locator('[data-company-link=deal]').click();await page.waitForFunction(()=>nativeTaskFixture.deals[1].company_id===nativeTaskFixture.ids.company);assert.deepEqual((await posts(page))[0].body,{action:'link_deal',entity_id:ids.otherDeal});await page.locator('[data-company-tab=deals]').click();await page.locator('[data-company-unlink=deal]').first().click();await page.waitForFunction(()=>nativeTaskFixture.deals[0].company_id===null);assert.equal((await posts(page))[1].body.action,'unlink_deal');await page.screenshot({path:'/tmp/crm-source-company-'+width+'.png'});assert.deepEqual(b.errors,[]);}catch(error){throw await diagnose(b.page,error)}finally{await b.context.close()}
  b=await setup(width,{companyUpdate:true});try{const{page,ids}=b;
   if(await page.locator('#nativeCrmNav').getAttribute('open')===null)await page.locator('#nativeCrmNav > summary').click();
   await page.locator('.nav [data-view=companies]').click();
   const openCompany=async id=>page.locator(`[data-native-open="company:${id}"]`).click();
   await openCompany(ids.company);
   await page.locator('[data-company-operator-account]').filter({hasText:'@test'}).waitFor();
   const companyNumber=page.locator('[data-company-panel=general] [data-i18n=companyRegistrationNumber]');
   assert.equal(await companyNumber.innerText(),'Qeydiyyat nömrəsi');
   assert.match(await page.locator('#companySearch').getAttribute('placeholder'),/qeydiyyat nömrəsi/);
   await page.locator('#nativeEntityCard [data-crm-header-close]:visible').click();
   await page.locator(`#nativeCompaniesList [data-native-edit="company:${ids.company}"]`).click();
   const account=page.locator('#nativeCompanyOperatorAccount');
   await account.waitFor();assert.equal(await account.inputValue(),'@test');
   assert(await page.locator('#nativeCompanyModal').getByLabel('Qeydiyyat nömrəsi',{exact:true}).isVisible());
   assert.equal(await account.isEditable(),false);
   await page.locator('#nativeCompanyName').fill('Local display name');
   await page.locator('#nativeCompanyModal :is([data-crm-header-save],#nativeCompanySave):visible').click();
   await page.locator('#nativeCompanyForm[data-dirty=false]').waitFor();
   assert(await page.locator('#nativeCompanyModal').isVisible(),'company save does not close the editor');
   await page.locator('#nativeCompanyModal [data-crm-header-close]:visible').click();
   await page.locator('#nativeCompanyModal').waitFor({state:'hidden'});
   const writes=await posts(page);assert.equal(writes.length,1);
   assert.equal(writes[0].body.name,'Local display name');assert(!('operator_account' in writes[0].body));
   if(await page.locator('#nativeEntityCard').isVisible())await page.locator('#nativeEntityCard :is([data-crm-header-close],button.close[data-native-card-close]):visible').click();
   await openCompany(ids.company);await page.locator('[data-company-operator-account]').waitFor();
   assert.equal(await page.locator('#nativeEntityTitle').textContent(),'Local display name');
   await page.locator('#nativeEntityCard :is([data-crm-header-close],button.close[data-native-card-close]):visible').click();
   await openCompany(ids.otherCompany);await page.locator('[data-company-panel=general]').waitFor();
   assert.equal(await page.locator('[data-company-operator-account]').count(),0);
   assert.deepEqual(b.errors,[]);
  }catch(error){throw await diagnose(b.page,error)}finally{await b.context.close()}
  b=await setup(width,{dealCreate:true,dealRead:false,dealUpdate:false,companyRead:false,contactRead:true});try{const{page,ids}=b;await page.waitForFunction(()=>document.querySelector('#view-deals').classList.contains('active'));assert.equal(await page.locator('#nativeDealCreate').isVisible(),true);await page.locator('.nav [data-view=profile]').click();assert.equal(await page.locator('#nativeDealCreate').isVisible(),false);if(await page.locator('#nativeCrmNav').getAttribute('open')===null)await page.locator('#nativeCrmNav > summary').click();await page.locator('.nav [data-view=deals]').click();assert.equal(await page.locator('#nativeDealsList').isVisible(),false);await page.locator('#nativeDealCreate').click();const lookup=page.locator('#nativeDealContactLookup');await lookup.locator('input').fill('Readable');
  await lookup.getByRole('button',{name:'Readable contact',exact:true}).click();
  assert.equal(await page.locator('#nativeDealCompany').isDisabled(),true);await page.locator('#nativeDealTitle').fill('Browser creation with readable contact');await page.locator('#nativeDealModal :is([data-crm-header-save],#nativeDealForm [type=submit]):visible').click();await page.waitForFunction(()=>Boolean(document.getElementById('nativeDealId').value));
  assert(await page.locator('#nativeDealModal').isVisible());
  await page.locator('#nativeDealModal [data-crm-header-close]:visible').click();
  const calls=await posts(page);assert.equal(calls.length,1);assert.equal(calls[0].body.contact_id,ids.contact);assert.equal(calls[0].path,'/api/platform/crm/native/deals');assert.equal(await page.evaluate(()=>nativeTaskFixture.calls.some(c=>c.method==='GET'&&c.url==='/api/platform/crm/native/deals')),false);assert.deepEqual(b.errors,[]);}catch(error){throw await diagnose(b.page,error)}finally{await b.context.close()}
  console.log('PASS Chromium '+width+': company-owned relations, read-only deal company, permitted create and save without implicit close');
 }
 const localized=await setup(390,{dealCreate:true});
 try{
   const {page}=localized,modal=page.locator('#nativeDealModal');
   await page.evaluate(async()=>{
     window.tenantI18n.setLanguage('ru');
     await window.tenantDealCreate.open({dialogPhone:'',createRelated:()=>{throw Error('unexpected save')}});
   });
   await modal.getByRole('dialog',{name:'Создать сделку'}).waitFor();
   await modal.locator('#nativeDealCreateStagePicker button[aria-controls=nativeDealCreateStageOptions]').waitFor();
   for(const label of ['Ответственный','Описание'])
     await modal.getByText(label,{exact:true}).waitFor();
   assert.equal(await modal.locator('#nativeDealResponsible option').first().textContent(),'Не назначен');
   await modal.getByRole('button',{name:'Сохранить',exact:true}).waitFor();
   await page.evaluate(()=>window.tenantI18n.setLanguage('en'));
   await modal.getByRole('dialog',{name:'Create deal'}).waitFor();
   await modal.getByRole('button',{name:'Close',exact:true}).click();
   assert.deepEqual(localized.errors,[]);
 }finally{await localized.context.close()}
 const paged=await setup(390,{pagination:true});try{const {page}=paged;
  if(await page.locator('#nativeCrmNav').getAttribute('open')===null)await page.locator('#nativeCrmNav > summary').click();
  await page.locator('.nav [data-view=companies]').click();
  await page.locator('#nativeCompaniesPage').filter({hasText:/^1$/}).waitFor();
  await page.locator('#nativeCompaniesNext').click();
  await page.locator('#nativeCompaniesPage').filter({hasText:/^2$/}).waitFor();
  await page.locator('#nativeCompaniesNext').click();
  await page.locator('#nativeCompaniesPage').filter({hasText:/^3$/}).waitFor();
  await page.getByText('Directory company 120',{exact:true}).waitFor();
  assert.equal(await page.locator('#nativeCompaniesNext').isDisabled(),true);
  await page.locator('#companySearch').fill('Directory company 120');
  await page.waitForFunction(()=>document.querySelector('#nativeCompaniesPage').textContent==='1');
  assert.equal(await page.locator('#nativeCompaniesList .row').count(),1);
  assert.equal(await page.locator('#nativeCompaniesPager').isVisible(),false);
  assert.deepEqual(paged.errors,[]);console.log('PASS Chromium: Companies past 100; search resets to first results page');
 }catch(error){throw await diagnose(paged.page,error)}finally{await paged.context.close()}
 const b=await setup(390,{dealUpdate:true,companyRead:false,contactRead:false});try{
  const{page,ids}=b;await page.locator('[data-feed-deal="'+ids.deal+'"]').click();
  const data=await dealData(page);
  const company=data.locator('.deal-company-from-contact').filter({visible:true});
  await company.waitFor();
  assert.equal(await company.getAttribute('aria-disabled'),'true');
  assert.doesNotMatch(await company.textContent(),/Source company|Available company/);
  assert.equal(await data.locator('[data-deal-link-company],[data-deal-unlink-company]').count(),0);
  assert.equal(await page.evaluate(()=>nativeTaskFixture.calls.some(c=>c.path==='/api/platform/crm/native/companies')),false);
  assert.deepEqual(await posts(page),[]);
  assert.deepEqual(b.errors,[]);
  console.log('PASS Chromium denied directory: no hidden company details or write actions on a deal');
 }catch(error){throw await diagnose(b.page,error)}finally{await b.context.close()}

}finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve))}})().catch(e=>{console.error(e);process.exitCode=1});
