/* Real Chromium with synthetic same-origin responses; no production or Operator traffic. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || '../.support-test-deps/node_modules/playwright');

const docs = path.resolve(__dirname, '../docs');
const html = fs.readFileSync(path.join(docs, 'tenant-app.html'), 'utf8')
  .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '');
const origin = 'https://dialog-companies.test';
const api = '/api/platform/operator/dialog-company';
const tenant = 'e14ff432-8490-4b12-85cc-5abfa785ce1e';
const akul = {id:'3dc35b94-b98f-47ec-9a88-47807d69a481',name:'Akul',revision:'1'.repeat(64)};
const zoo = {id:'77728e7c-33c8-4034-b8d5-c27385932cbe',name:'Zooplaza',revision:'2'.repeat(64)};
const extra = {id:'6da1fca8-5725-4efc-9bf9-bd6888ed2eb5',name:'Pet Market',revision:'3'.repeat(64)};
const testCase = {id:'f313f81f-5a96-4306-b16f-d61223435690',title:'Active case title',description:'Active case from this dialogue',
  status:'in_progress',responsible_name:'Synthetic employee'};
const secondCase={...testCase,id:'a485b167-4c20-4dee-9ccd-b0cf26d334c0',title:'Second case title',description:'Second independent case'};
const dialogues = ['Primary','Reserve','New'].map((name,i)=>({
  provider:'connect',channel_id:'source-'+i,conversation_id:i===1?'223456789@lid':'12025550123@s.whatsapp.net',
  lead_id:41+i,channel_name:name,customer_name:name+' chat',customer_kind:'contact',can_send:false
}));

async function openApp(browser, width) {
  const context = await browser.newContext({viewport:{width,height:800},hasTouch:width<=900});
  await context.grantPermissions(['clipboard-read','clipboard-write'],{origin});
  const state = {companies:[akul,zoo],activeCompany:akul.id,calls:[],writes:[],held:[],holdAkul:true,caseReads:[],progressReads:[],caseActive:false,paged:false,listOffsets:[]};
  const companyResult = user => {
    const id = state.companies.length===1 ? state.companies[0].id
      : state.companies.some(company=>company.id===state.activeCompany) ? state.activeCompany : null;
    return {companies:state.companies,active_company_id:id,can_manage:user!==33,can_search_operator:user!==33};
  };
  state.keepPrimaryCompanySnapshot = () => { state.primaryCompanySnapshot=companyResult(); };
  async function openPage(user,language='en') {
    const page = await context.newPage();
    await page.route('**/*',async route=>{
      const request = route.request(), url = new URL(request.url());
      if(url.origin!==origin)return route.abort();
      if(request.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
      const ok = json=>route.fulfill({json:{success:true,...json}});
      const result = json=>ok({result:json});
      const stale = ()=>route.fulfill({status:409,json:{success:false}});
      if(url.pathname==='/api/platform/me')return route.fulfill({json:{
        member:{tenant_id:tenant,telegram_id:user,role:'owner',active:true},
        capabilities:{modules:{dialogs:true,support:true},dialog_company_binding:true,dialog_company_set:true}
      }});
      if(url.pathname.endsWith('/dialogs/history')){
        const dialog = dialogues.find(d=>d.channel_id===url.searchParams.get('channel_id'));
        return result({dialog,messages:[],next_before:null});
      }
      if(url.pathname.endsWith('/dialogs')){
        const offset=Number(url.searchParams.get('offset')||0);
        state.listOffsets.push(offset);
        const records=state.paged?(offset===0?dialogues.slice(0,2):dialogues.slice(2)):dialogues;
        const cards=records.map(dialog=>{
          const company=state.companies.find(item=>item.id===companyResult().active_company_id);
          return {...dialog,...(company?{dialog_company_name:company.name}:{})};
        });
        return result({dialogs:cards,channels:[],agents:[],total_count:dialogues.length,
          next_offset:state.paged&&offset===0?2:null});
      }
      if(url.pathname.endsWith('/support-tickets')&&url.searchParams.get('dialog_cases')==='1'){
        const query=Object.fromEntries(url.searchParams),dialog=dialogues.find(d=>d.channel_id===query.channel_id);
        assert.equal(request.method(),'GET');
        assert.equal(query.expected_tenant_id,tenant);
        assert.equal(query.expected_user_id,String(user));
        assert.equal(query.lead_id,String(dialog.lead_id));
        assert.equal(query.conversation_id,dialog.conversation_id);
        state.caseReads.push(query);
        if(state.caseGate)await state.caseGate;
        if(state.caseError)return route.fulfill({status:state.caseError,json:{success:false}});
        return result({tickets:dialog===dialogues[0]&&state.caseActive?[testCase,secondCase]:[]});
      }
      if(url.searchParams.get('dialog_progress')==='1'){
        const id=url.pathname.split('/').at(-1);
        assert.equal(request.method(),'GET');
        assert.equal(url.searchParams.get('expected_tenant_id'),tenant);
        assert.equal(url.searchParams.get('expected_user_id'),String(user));
        for(const key of ['lead_id','conversation_id','channel_id'])
          assert.equal(url.searchParams.get(key),String(dialogues[0][key]));
        state.progressReads.push(id);
        if(id===testCase.id&&state.developerReplied)return result({status:'working',events:[
          {kind:'developer_replied',at:'2026-11-28T11:30:00Z'}]});
        return result(id===testCase.id?{status:'waiting_developer',events:[
          {kind:'taken',actor:'Synthetic employee',at:'2026-11-28T11:12:00Z'},
          {kind:'developer_sent',at:'2026-11-28T11:25:00Z'}]}:{status:'new',events:[
          {kind:'created',at:'2026-11-28T11:00:00Z'}]});
      }
      if(!url.pathname.startsWith(api))return result({});
      const post = request.method()==='POST';
      const data = post?request.postDataJSON():Object.fromEntries(url.searchParams);
      const dialog = dialogues.find(d=>d.channel_id===data.channel_id);
      state.calls.push({path:url.pathname,post,data});
      assert(dialog && String(dialog.lead_id)===String(data.lead_id) && dialog.conversation_id===data.conversation_id);
      assert.equal(data.expected_tenant_id,tenant);
      assert.equal(data.expected_user_id,String(user));
      assert.equal(data.company_set,post?true:'1');
      if(!post)return ok({company_set:(user===11&&state.primaryCompanySnapshot)||companyResult(user)});
      if(data.action==='select_company'){
        if(!state.companies.some(c=>c.id===data.company_id))return stale();
        if(state.holdSelection){await new Promise(resolve=>state.releaseSelection=resolve);state.holdSelection=false;}
        state.activeCompany=data.company_id;
        return ok({company_set:companyResult()});
      }
      if(data.action==='remove_company'){
        const selected=state.companies.find(c=>c.id===data.company_id);
        if(!selected||selected.revision!==data.revision)return stale();
        state.companies=state.companies.filter(c=>c.id!==selected.id);
        if(state.activeCompany===selected.id)state.activeCompany=null;
        return ok({company_set:companyResult()});
      }
      if(data.operator_search==='Pet')return ok({accounts:[{id:extra.id,account:extra.name}]});
      if(data.operator_account===extra.name && data.selection_search==='Pet'){
        state.companies.push(extra);
        return ok({company_set:companyResult()});
      }
      const selected = state.companies.find(c=>c.id===data.expected_company_id);
      if(!selected||companyResult().active_company_id!==selected.id){
        if(user===11&&url.pathname===api+'/action')state.primaryCompanySnapshot=null;
        return stale();
      }
      if(url.pathname===api+'/public-link'){
        return ok({public_link:{state:'available',url:selected===akul?'https://1000.az/Akul01':'https://1000.az/Zoo002'}});
      }
      if(url.pathname===api+'/action'){
        assert.equal(data.expected_binding,selected.revision);
        assert.equal(Object.hasOwn(data,'account'),false);
        assert.equal(Object.hasOwn(data.fields,'account'),false);
        state.writes.push({kind:data.kind,id: data.expected_company_id});
        return ok({state:'done'});
      }
      if(data.action==='company_profile'){
        if(selected===akul&&state.holdAkul){
          await new Promise(release=>state.held.push(release));
          // The switch may already have cancelled this request.
          if(page.isClosed())return;
        }
        if(selected===zoo&&state.holdZoo){
          await new Promise(release=>{state.releaseZoo=release;state.zooReadReady();});
          state.holdZoo=false;
        }
        if(selected===zoo&&state.failZoo)return route.fulfill({status:503,json:{success:false}});
        return ok({company_profile:{state:'available',registration_phone:selected===akul?'+12025550111':'+12025550222',
          balance:selected===akul?11:state.zooBalance??22,actions:{credit:true,task:true},action_binding:selected.revision,
          task_options:{account:selected.name,projects:['Umumi'],priorities:[2,3,4]}}}).catch(()=>{
            assert(selected===akul && !state.holdAkul, 'only the intentionally late profile may be aborted');
          });
      }
      const rows = {
        company_tasks:[['TEST-1',selected.name+' task','Open']],
        company_modules:[[selected.name+' module']],
        company_history:[['2026-11-28',selected.name+' payment','credit']]
      };
      assert(Object.hasOwn(rows,data.action),'unexpected company request: '+JSON.stringify(data));
      return ok({company_section:{state:'available',rows:rows[data.action]}});
    });

    async function load() {
      await page.goto(origin+'/app?view=dialogs');
      await page.evaluate(()=>document.querySelectorAll('.view').forEach(
        element=>element.classList.toggle('active',element.id==='view-dialogs')));
      for(const file of ['tenant-operator-i18n.js','tenant-dialog-company.js','tenant-operator-dialogs.js'])
        await page.addScriptTag({path:path.join(docs,file)});
      await page.evaluate(language=>{
        window.tenantI18n.setLanguage(language);
        return window.tenantOperator.refresh();
      },language);
    }
    await load();
    return {page,load};
  }
  return {openPage,state,context};
}

async function showChat(page, index, {open = true} = {}) {
  const row = page.locator('.operator-row').filter({hasText:dialogues[index].customer_name});
  const back = page.locator('#operatorConversationHeader [data-operator-back]');
  if(!(await row.isVisible()) && await back.isVisible())await back.click();
  await row.click();
  await page.locator('#operatorDialogTitleSlot').getByText(dialogues[index].customer_name).waitFor();
  const panel = page.locator('#operatorCompanyPanel');
  if(open&&!(await panel.isVisible()))await page.locator('#operatorCompanyPanelOpen').click();
  if(open)await panel.waitFor();
  return panel;
}

async function check(browser,width) {
  const {openPage,state,context} = await openApp(browser,width);
  try{
    const {page,load} = await openPage(11);
    const label=(index,tab=page)=>tab.locator('#operatorRows [data-open-operator]')
      .filter({hasText:dialogues[index].customer_name}).locator('.operator-row-company');
    assert.equal(await label(0).textContent(),akul.name);
    assert.equal(await label(1).textContent(),akul.name);
    assert.equal(await label(2).textContent(),akul.name);
    assert.equal(state.calls.length,0,'list makes no requests for company sets or details');
    const panel = await showChat(page,0,{open:false});
    assert.equal(state.calls.length,0,'chat with the panel closed makes no company requests');
    assert.equal(state.caseReads.length,0,'chat with the panel closed makes no case requests');
    await page.locator('#operatorCompanyPanelOpen').click();
    const picker = panel.locator('[data-company-set-picker]');
    const chips = picker.locator('.operator-company-set-name');
    const selected = picker.locator('button[aria-pressed=true]');
    const choose = name => picker.getByRole('button',{name,exact:true}).click();
    await panel.getByRole('button',{name:'Unlink company Zooplaza'}).waitFor();
    assert.deepEqual(await chips.allTextContents(),['Akul','Zooplaza']);
    assert.equal(await selected.textContent(),akul.name);
    assert.equal(await picker.getByLabel('Active company',{exact:true}).count(),0);
    await chips.first().evaluate(button=>{window.stableCompanyChip=button;button.focus();});
    await page.evaluate(()=>window.tenantDialogueCompany.refreshActiveCompany(true));
    assert(await chips.first().evaluate(button=>button===window.stableCompanyChip&&button===document.activeElement),
      'an unchanged company snapshot keeps its original control and focus');
    const {page:viewerPage}=await openPage(33);
    const viewerPanel=await showChat(viewerPage,0);
    const viewerPicker=viewerPanel.locator('[data-company-set-picker]');
    const viewerChoice=viewerPicker.getByRole('button',{name:'Zooplaza',exact:true});
    await viewerChoice.waitFor();
    assert(await viewerChoice.isDisabled(),'view-only users cannot switch the shared company');
    assert.equal(await viewerPicker.locator('[aria-pressed=true]').textContent(),akul.name);
    const beforeViewer=state.calls.filter(call=>call.post&&call.data.action==='select_company').length;
    await viewerChoice.evaluate(button=>button.click());
    assert.equal(state.calls.filter(call=>call.post&&call.data.action==='select_company').length,beforeViewer);
    await viewerPage.close();
    state.caseReads=state.caseReads.filter(query=>query.expected_user_id!=='33');
    state.calls=state.calls.filter(call=>call.data.expected_user_id!=='33');
    const backgrounds=await chips.evaluateAll(buttons=>buttons.map(b=>getComputedStyle(b.parentElement).backgroundColor));
    assert.notEqual(backgrounds[0],backgrounds[1]);
    assert.equal(state.calls.filter(c=>!c.post).length,2,'initial set read plus the explicit unchanged refresh');
    const mainCases=panel.locator('#operatorCompanyView-main > [data-dialog-active-cases]:last-child');
    await mainCases.getByRole('heading',{name:'Active cases',exact:true}).waitFor();
    assert.equal(await panel.getByRole('tab',{name:'Cases',exact:true}).count(),0);
    const caseLink=mainCases.getByRole('button',{name:testCase.title});
    assert.equal(await mainCases.getByText(testCase.description).count(),0);
    await mainCases.getByText('No active cases.').waitFor();
    assert.equal(state.caseReads.length,1,'opening Main requests active cases once');
    state.caseActive=true;
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-support-changed')));
    await caseLink.waitFor();
    await caseLink.locator('..').getByText(/Synthetic employee/).waitFor();
    const retainedLink=await caseLink.elementHandle();
    let releaseCase;
    state.caseGate=new Promise(resolve=>{releaseCase=resolve;});
    const isCaseRead=req=>req.url().includes('dialog_cases=1');
    const returning=page.waitForRequest(isCaseRead),beforeReturn=state.caseReads.length;
    await page.evaluate(()=>{
      document.dispatchEvent(new CustomEvent('tenant-dialog-reauthorized'));
      document.dispatchEvent(new CustomEvent('tenant-dialog-reauthorized'));
    });
    await returning;
    assert.equal(await caseLink.isVisible(),true,'foreground refresh keeps the existing case visible');
    assert.equal(await mainCases.getByText('Loading…',{exact:true}).count(),0);
    const confirmed=page.waitForResponse(response=>isCaseRead(response.request()));
    releaseCase();state.caseGate=null;await confirmed;
    await page.evaluate(()=>new Promise(requestAnimationFrame));
    assert.equal(state.caseReads.length,beforeReturn+1,'foreground refresh shares a pending read');
    assert.equal(await caseLink.evaluate((current,previous)=>current===previous,retainedLink),true,
      'an unchanged response leaves the same case row in the DOM');
    state.caseError=503;
    const unavailable=page.waitForResponse(response=>isCaseRead(response.request())&&response.status()===503);
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-support-changed')));
    await unavailable;
    assert.equal(await caseLink.evaluate((current,previous)=>current===previous,retainedLink),true,'temporary failure keeps the last case list');
    state.caseError=403;
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-support-changed')));
    await mainCases.getByText('You do not have access to cases in this dialogue.').waitFor();
    assert.equal(await caseLink.count(),0,'revoked access discards previously visible case data');
    state.caseError=null;
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-support-changed')));
    await caseLink.waitFor();
    assert.equal(state.progressReads.length,0);
    const originalUrl=page.url();
    await caseLink.scrollIntoViewIfNeeded();
    const beforeProgressHeight=await mainCases.evaluate(el=>el.offsetHeight);
    await caseLink.click();
    const progress=panel.getByRole('dialog',{name:'What’s been done'});
    await progress.getByText('Now: Waiting for the developer',{exact:true}).waitFor();
    assert.equal(await progress.getByText(/Took the case/).count(),1);
    assert.equal(await mainCases.locator('[data-case-progress]').count(),0,'the popup is outside the case list');
    assert.equal(await mainCases.evaluate(el=>el.offsetHeight),beforeProgressHeight,'opening never grows the list');
    const anchor=await caseLink.boundingBox(),popup=await progress.boundingBox(),viewport=page.viewportSize();
    assert(popup.x>=0 && popup.y>=0 && popup.x+popup.width<=viewport.width+1 &&
      popup.y+popup.height<=viewport.height+1,'popup stays inside the viewport');
    const gap=Math.max(popup.x-anchor.x-anchor.width,anchor.x-popup.x-popup.width,
      popup.y-anchor.y-anchor.height,anchor.y-popup.y-popup.height);
    assert(gap<20,'popup opens near its trigger');
    const originalProgress=await progress.elementHandle();
    state.developerReplied=true;
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-dialog-reauthorized')));
    await progress.getByText(/Developer replied/).waitFor();
    assert.equal(await progress.evaluate((current,previous)=>current===previous,originalProgress),true,
      'the current case refreshes on revisit without collapsing');
    await page.keyboard.press('Escape');
    assert.equal(await progress.count(),0);
    await mainCases.getByRole('button',{name:secondCase.title}).click();
    await progress.getByText('Now: Waiting for an operator',{exact:true}).waitFor();
    assert.equal(await progress.getByText(/Took the case/).count(),0);
    assert.deepEqual(state.progressReads,[testCase.id,testCase.id,secondCase.id]);
    assert.equal(page.url(),originalUrl,'dialogue remains open; no full case card is opened');
    await page.keyboard.press('Escape');
    assert.equal(await progress.count(),0,'Escape closes only the popup');
    assert.equal(await panel.getByRole('button',{name:secondCase.title}).evaluate(el=>el===document.activeElement),true);
    assert(await panel.isVisible(),'the underlying dialogue panel remains open');
    await caseLink.click();
    await progress.getByText(/Developer replied/).waitFor();
    await progress.getByRole('button',{name:'Close',exact:true}).click();
    assert.equal(await progress.count(),0,'the close button dismisses the popup');
    await caseLink.click();
    await progress.getByText(/Developer replied/).waitFor();
    await panel.getByRole('tab',{name:'Modules',exact:true}).click();
    assert.equal(await progress.count(),0,'switching tabs closes the popup');
    await mainCases.waitFor({state:'hidden'});
    const readsBeforeReturn=state.caseReads.length;
    state.caseActive=false;
    await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-support-changed')));
    assert.equal(state.caseReads.length,readsBeforeReturn,'an inactive panel tab does not perform a case read');
    await panel.getByRole('tab',{name:'Main',exact:true}).click();
    await mainCases.getByText('No active cases.').waitFor();
    assert.equal(state.caseReads.length,readsBeforeReturn+1,'case changes refresh only when Main is visible again');
    assert.equal(await caseLink.count(),0);
    assert(await panel.locator('[data-company-set-picker]').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    const lateProfile = page.waitForRequest(req=>req.url().endsWith(api)&&req.postDataJSON()?.action==='company_profile'
      &&req.postDataJSON()?.expected_company_id===zoo.id);
    await choose(zoo.name);
    await lateProfile;
    await panel.getByText('+12025550222',{exact:true}).waitFor();
    assert.equal(await label(0).textContent(),zoo.name);
    const customerLink=panel.locator('[data-company-public-link]');
    assert.equal(await panel.locator('#operatorCompanyView-main [data-company-public-link]').count(),0);
    assert.equal(await customerLink.isVisible(),false);
    await panel.getByRole('tab',{name:'Tasks',exact:true}).click();
    const tasks=panel.locator('#operatorCompanyView-tasks');
    await tasks.getByRole('link',{name:'https://1000.az/Zoo002'}).waitFor();
    await tasks.getByText('Zooplaza task',{exact:true}).waitFor();
    await panel.getByRole('button',{name:'Copy link',exact:true}).click();
    await panel.getByText('Link copied',{exact:true}).waitFor();
    assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),'https://1000.az/Zoo002');
    assert(state.calls.some(c=>c.data.action==='copy_customer_link'&&c.data.expected_company_id===zoo.id));
    await panel.getByRole('tab',{name:'Main',exact:true}).click();
    assert.equal(await customerLink.isVisible(),false);
    state.holdAkul=false;
    state.held.splice(0).forEach(release=>release());
    const profile=panel.locator('[data-company-profile]');
    assert.match(await profile.textContent(),/22[.,]00/);
    const refreshData=picker.getByRole('button',{name:'Refresh company data',exact:true});
    await refreshData.waitFor();
    const writesBeforeRefresh=state.writes.length;
    const caseReadsBeforeRefresh=state.caseReads.length;
    const profilesBeforeRefresh=state.calls.filter(c=>c.data.action==='company_profile').length;
    state.holdZoo=true;state.zooBalance=33;
    const manualRead=new Promise(resolve=>state.zooReadReady=resolve);
    await refreshData.click();await manualRead;
    await picker.locator('[data-refreshing]').waitFor();
    await refreshData.evaluate(button=>button.click());
    assert.match(await profile.textContent(),/22[.,]00/,'manual refresh keeps the old amount visible while waiting');
    assert.equal(await selected.textContent(),zoo.name);
    assert.equal(typeof state.releaseZoo,'function');
    state.releaseZoo();
    await profile.getByText(/33[.,]00/).waitFor();
    assert.equal(state.calls.filter(c=>c.data.action==='company_profile').length,profilesBeforeRefresh+1);
    assert.equal(state.calls.filter(c=>c.data.action==='company_profile').at(-1).data.expected_company_id,zoo.id);
    assert.equal(state.writes.length,writesBeforeRefresh);
    assert.equal(state.caseReads.length,caseReadsBeforeRefresh);
    state.failZoo=true;
    await refreshData.click();
    await profile.getByText('Operator request failed',{exact:true}).waitFor();
    assert.match(await profile.textContent(),/33[.,]00/,'transient error does not replace the last balance');
    state.failZoo=false;
    await refreshData.click();
    await profile.getByText('Operator request failed',{exact:true}).waitFor({state:'hidden'});
    assert.equal(await selected.textContent(),zoo.name);
    assert.equal(await panel.getByText('+12025550111',{exact:true}).count(),0);
    await panel.getByRole('tab',{name:'Modules'}).click();
    await panel.getByText('Zooplaza module',{exact:true}).waitFor();
    await panel.getByRole('tab',{name:'Payments'}).click();
    await panel.getByText('Zooplaza payment',{exact:true}).waitFor();
    await panel.getByRole('button',{name:'Add credit',exact:true}).click();
    const credit = page.locator('[data-company-action-modal=credit]');
    const switchInForm = credit.getByLabel('Active company',{exact:true});
    await credit.getByText('Zooplaza',{exact:true}).first().waitFor();
    await credit.getByLabel('Amount (AZN)').fill('1.50');
    page.once('dialog',dialog=>{
      assert.match(dialog.message(),/unsaved/);
      return dialog.dismiss();
    });
    await switchInForm.selectOption(akul.id);
    assert.equal(await credit.getByLabel('Amount (AZN)').inputValue(),'1.50');
    assert.equal(await switchInForm.inputValue(),zoo.id);
    page.once('dialog',dialog=>dialog.accept());
    await switchInForm.selectOption(akul.id);
    await credit.waitFor({state:'detached'});
    await panel.getByText('Akul payment',{exact:true}).waitFor();
    assert.equal(await selected.textContent(),akul.name);

    await choose(zoo.name);
    await panel.getByText('Zooplaza payment',{exact:true}).waitFor();
    await panel.getByRole('button',{name:'Add credit',exact:true}).click();
    await credit.getByLabel('Amount (AZN)').fill('2.50');
    await credit.getByLabel('Reason').fill('Synthetic');
    page.once('dialog',dialog=>dialog.accept());
    await credit.getByRole('button',{name:'Confirm',exact:true}).click();
    await credit.getByText('Completed',{exact:true}).waitFor();
    await credit.getByRole('button',{name:'Cancel',exact:true}).click();
    await panel.getByRole('tab',{name:'Tasks'}).click();
    await panel.getByText('Zooplaza task',{exact:true}).waitFor();
    await panel.getByRole('button',{name:'Create task',exact:true}).click();
    const task = page.locator('[data-company-action-modal=task]');
    await task.locator('.operator-company-action-context').getByText('Zooplaza',{exact:true}).waitFor();
    await task.getByLabel('Title').fill('Synthetic task');
    await task.getByLabel('Project').selectOption('Umumi');
    await task.getByLabel('Description').fill('Only test data');
    await task.getByRole('button',{name:'Save',exact:true}).click();
    await task.getByText('Completed',{exact:true}).waitFor();
    await task.getByRole('button',{name:'Cancel',exact:true}).click();
    assert.deepEqual(state.writes,[{kind:'credit',id:zoo.id},{kind:'task',id:zoo.id}]);

    if(width<=900)await panel.locator('#operatorCompanyPanelClose').click();
    await showChat(page,2);
    await panel.getByRole('button',{name:'Unlink company Zooplaza'}).waitFor();
    assert.equal(await selected.textContent(),zoo.name);
    assert.equal(await label(2).textContent(),zoo.name);
    assert.equal(state.calls.filter(c=>c.post&&['select_company','remove_company'].includes(c.data.action)
      &&c.data.channel_id===dialogues[2].channel_id).length,0);

    const colleague = (await openPage(22)).page;
    assert.equal(await label(0,colleague).textContent(),zoo.name);
    const colleaguePanel = await showChat(colleague,0);
    const colleagueSelect = colleaguePanel.locator('[data-company-set-picker] button[aria-pressed=true]');
    await colleaguePanel.getByText('+12025550222',{exact:true}).waitFor();
    assert.equal(await colleagueSelect.textContent(),zoo.name);
    await colleaguePanel.getByRole('button',{name:akul.name,exact:true}).click();
    await colleaguePanel.getByText('+12025550111',{exact:true}).waitFor();
    await load();
    assert.equal(await label(0).textContent(),akul.name);
    const reloadResponse = page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === api && response.request().method() === 'GET' &&
        url.searchParams.get('company_set') === '1' && url.searchParams.get('channel_id') === dialogues[0].channel_id;
    });
    await showChat(page,0);
    await panel.getByText('+12025550111',{exact:true}).waitFor();
    assert.equal((await reloadResponse).status(),200);
    assert.equal(await selected.textContent(),akul.name,'the latest employee choice survives a page reload');
    await choose(zoo.name);
    await panel.getByText('+12025550222',{exact:true}).waitFor();
    assert.equal(await panel.getByRole('button',{name:'Retry',exact:true}).count(),0);

    const search=picker.locator('.operator-company-set-field').getByRole('searchbox',{name:'Search companies'});
    assert.equal(await picker.getByRole('searchbox').count(),1);
    assert.equal(await picker.locator('#operatorCompanySetSearch input').count(),0);
    assert.equal(await search.evaluate(node=>node.tagName),'TEXTAREA','not a native password-manager candidate');
    await search.focus();
    const hint=picker.getByText('Enter at least two characters.',{exact:true});
    await hint.waitFor();
    const hintStyle=await hint.evaluate(node=>{const css=getComputedStyle(node.parentElement);return [css.backgroundColor,css.borderTopWidth];});
    assert.deepEqual(hintStyle,['rgba(0, 0, 0, 0)','0px'],'empty-search hint has no field styling');
    await search.evaluate(node=>{
      node.value='SYNTHETIC_REPLACEMENT';
      node.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertReplacementText'}));
    });
    assert.equal(await search.inputValue(),'');
    await search.evaluate(node=>{node.blur();node.value='SYNTHETIC_STORED_LOGIN';});
    await search.focus();
    assert.equal(await search.inputValue(),'');
    await page.waitForTimeout(350);
    await search.evaluate(node=>{node.value='SYNTHETIC_FOCUSED_LOGIN';});
    await search.pressSequentially('Pe');
    assert.equal(await search.inputValue(),'Pe');
    await page.waitForTimeout(350);
    assert(!state.calls.some(call=>JSON.stringify(call).includes('SYNTHETIC_')),'neither replacement nor silent refocus submits a saved value');
    state.holdSelection=true;
    await picker.getByRole('button',{name:'Zooplaza',exact:true}).click();
    await picker.getByRole('button',{name:'Akul',exact:true}).click();
    assert.equal(typeof state.releaseSelection,'function');
    state.releaseSelection();
    await page.waitForFunction(id=>document.querySelector('[data-company-choice="'+id+'"]')?.getAttribute('aria-pressed')==='true',akul.id);
    assert.equal(state.activeCompany,akul.id,'a click during a pending save is applied after it');
    await picker.getByRole('button',{name:'Zooplaza',exact:true}).click();
    await page.waitForFunction(id=>document.querySelector('[data-company-choice="'+id+'"]')?.getAttribute('aria-pressed')==='true',zoo.id);
    await search.fill('Pet');
    const result=panel.getByRole('button',{name:'Pet Market',exact:true});
    await result.waitFor();
    await search.press('ArrowDown');
    assert(await result.evaluate(node=>node===document.activeElement));
    await result.press('Escape');
    assert.equal(await result.isVisible(),false);
    assert(await search.evaluate(node=>node===document.activeElement));
    await search.fill('Pet');
    await result.click();
    await panel.getByRole('button',{name:'Unlink company Pet Market'}).waitFor();
    if(width<=900)await panel.locator('#operatorCompanyPanelClose').click();
    await showChat(page,1);
    await panel.getByRole('button',{name:'Unlink company Pet Market'}).waitFor();
    assert.deepEqual(await chips.allTextContents(),['Akul','Zooplaza','Pet Market']);
    await panel.getByRole('button',{name:'Unlink company Pet Market'}).click();
    await panel.getByRole('button',{name:'Unlink company Pet Market'}).waitFor({state:'detached'});

    await panel.getByRole('tab',{name:'Payments'}).click();
    await panel.getByRole('button',{name:'Add credit',exact:true}).click();
    await credit.getByLabel('Amount (AZN)').fill('3.00');
    await credit.getByLabel('Reason').fill('Test removal during entry');
    // Exercise the server rejection even if a background refresh runs before submission.
    state.keepPrimaryCompanySnapshot();
    await colleaguePanel.getByRole('button',{name:'Unlink company Zooplaza'}).click();
    await colleaguePanel.getByRole('button',{name:'Unlink company Zooplaza'}).waitFor({state:'detached'});
    const rejection=page.waitForResponse(response=>response.url().endsWith(api+'/action'));
    page.once('dialog',dialog=>dialog.accept());
    await credit.getByRole('button',{name:'Confirm',exact:true}).click();
    const rejected=await rejection;
    assert.equal(rejected.status(),409);
    assert.equal(rejected.request().postDataJSON().expected_company_id,zoo.id);
    await credit.waitFor({state:'detached'});
    await panel.getByText('The company or connection changed. Reopen the panel.',{exact:true}).waitFor();
    await panel.getByText('Akul payment',{exact:true}).waitFor();
    assert.equal(await selected.textContent(),akul.name);
    assert.deepEqual(await chips.allTextContents(),['Akul']);
    assert.equal(state.writes.length,2,'a removed company receives no write');

    if(width===390){
      for(const [language,label] of [['en','Registration number'],['az','Qeydiyyat nömrəsi'],['ru','Регистрационный номер']]){
        const {page:localizedPage}=await openPage(11,language);
        const localizedPanel=await showChat(localizedPage,0);
        const registrationNumber=localizedPanel.locator('[data-company-profile]').getByText('+12025550111',{exact:true});
        await registrationNumber.waitFor();
        assert.equal(await registrationNumber.evaluate(value=>value.previousElementSibling.textContent),label);
        await localizedPage.close();
      }
    }

    if(width===1440){
      state.paged=true;
      await load();
      await page.locator('#operatorMore').click();
      assert.equal(await label(2).textContent(),akul.name);
      await showChat(page,1);
      const before=state.listOffsets.length;
      await panel.getByRole('button',{name:'Unlink company Akul'}).click();
      await panel.getByRole('button',{name:'Unlink company Akul'}).waitFor({state:'detached'});
      await label(2).waitFor({state:'detached'});
      assert.equal(await page.locator('#operatorRows [data-open-operator]').count(),3);
      assert.deepEqual(state.listOffsets.slice(before),[0,2]);
      assert.equal(await label(0).count()+await label(1).count()+await label(2).count(),0);
    }
    console.log('PASS '+width+'px: saved company after reload without Retry, shared chips, exact credit/task and revocation');
  }finally{
    state.releaseZoo?.();state.holdAkul=false;state.held.splice(0).forEach(release=>release());
    await context.close();
  }
}

(async()=>{
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||undefined});
  try{for(const width of [360,390,1440])await check(browser,width);}
  finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
