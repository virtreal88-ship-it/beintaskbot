const fs=require('node:fs'),assert=require('node:assert/strict'),{JSDOM}=require('jsdom');
const tick=()=>new Promise(r=>setTimeout(r,10));
const debounce=()=>new Promise(r=>setTimeout(r,450));
const read=p=>fs.readFileSync(p,'utf8');
(async()=>{
  const dom=new JSDOM(read('docs/tenant-app.html'),{url:'https://crm.test/app?view=dialogs',runScripts:'outside-only'});
  const w=dom.window,d=w.document,$=s=>d.querySelector(s);
  $('#view-dialogs').classList.add('active');
  const profile={member:{tenant_id:'tenant',telegram_id:33,role:'owner',active:true},capabilities:{modules:{dialogs:true}},integrations:[]};
  const group=(lead,ch)=>({provider:'connect',lead_id:lead,channel_id:ch,channel_name:ch,channel_active:true,
    conversation_id:'same-group@g.us',customer_kind:'group',customer_name:'Synthetic group',state:'human',can_send:false});
  const a=group(41,'a'),b=group(42,'b');
  const kommo={...a,provider:'kommo',lead_id:43,channel_id:'k',conversation_id:'provider-peer',customer_kind:'contact'};
  const kommoWithoutJob={...kommo,lead_id:44,channel_id:'',conversation_id:''};
  const operatorCandidate={...kommoWithoutJob,lead_id:45};
  const freshCandidate={...kommoWithoutJob,lead_id:46};
  const all=[a,b,kommo,kommoWithoutJob,operatorCandidate,freshCandidate];
  const named=(name,manage=false)=>({company_id:name,company_name:name,can_manage:manage,can_search_operator:manage});
  const bindings=new Map([[41,named('Company A',true)],[42,named('Company B')],[43,named('Company K',true)],[44,named('Company without job',true)],[45,{company_id:null,can_manage:true}],[46,{company_id:null,can_manage:true}]]);
  const calls=[];let savedPanelOpen=false,releaseTab,delayTab=false,delayRead=false,delaySearch=false,releaseRead,releaseSearch,holdOperator=false,releaseOperator,failedOperator=false,confirmations=0,confirmUnlink=true,inlineSnapshot=false;
  w.tenantProfileSnapshot=profile;w.matchMedia=()=>({matches:false,addListener(){},removeListener(){}});w.alert=()=>{};w.confirm=()=>{confirmations++;return confirmUnlink;};
  w.fetch=async(url,opt={})=>{
    const u=new URL(String(url),w.location.origin),body=opt.body?JSON.parse(opt.body):null;
    assert.equal(u.origin,w.location.origin,'no external Operator requests');
    calls.push({path:u.pathname,query:u.searchParams,body});let result;
    if(u.pathname==='/api/platform/me')return{ok:true,json:async()=>profile};
    if(u.pathname.endsWith('/dialogs/company-panel/preferences')){
      if(body){assert.deepEqual([body.expected_tenant_id,body.expected_user_id],['tenant',33]);savedPanelOpen=body.open;}
      else assert.deepEqual([opt.headers['X-Tenant-Id'],opt.headers['X-User-Id']],['tenant','33']);
      return{ok:true,json:async()=>({success:true,result:{open:savedPanelOpen}})};
    }
    if(u.pathname==='/api/platform/operator/dialog-company'){
      const q=body||Object.fromEntries(u.searchParams),route=all.find(r=>String(r.lead_id)===q.lead_id);
      assert.deepEqual([q.provider,q.channel_id,q.conversation_id],[route.provider,route.channel_id,route.conversation_id]);
      assert.deepEqual([q.expected_tenant_id,q.expected_user_id],['tenant','33']);
      if(['company_tasks','company_modules','company_history'].includes(q.action)){
        assert.equal(q.expected_company_id,bindings.get(route.lead_id).company_id);
        if(delayTab)await new Promise(resolve=>{releaseTab=resolve;});
        return{ok:true,json:async()=>({success:true,company_section:{state:'available',rows:[{company_tasks:['BUG-1',q.action+' for '+q.expected_company_id,'In progress'],company_modules:[q.action+' for '+q.expected_company_id],company_history:['2026-11-03','0.00 AZN',q.action+' for '+q.expected_company_id]}[q.action]]}})};
      }
      if(q.action==='company_profile'){
        assert.equal(q.expected_company_id,bindings.get(route.lead_id).company_id);
        const company_profile=q.expected_company_id==='uniset-binding'
          ?{state:'available',partner_name:'Rasim'}:{state:'not_linked'};
        return{ok:true,json:async()=>({success:true,company_profile})};
      }
      if(body&&'operator_search' in q){
        if(delaySearch)await new Promise(resolve=>{releaseSearch=resolve;});
        if(holdOperator)await new Promise(resolve=>{releaseOperator=resolve;});
        return{ok:true,json:async()=>({success:true,accounts:[{account:'acct_001',name:'Not contracted',phone:'Not contracted phone'},{account:'@acct_002'}]})};
      }
      if(body&&'operator_account' in q){
        assert.equal('operator_search' in q,false);assert.equal('company_id' in q,false);
        assert.equal(q.operator_account,'acct_001');
        if(failedOperator)return{ok:false,status:409,json:async()=>({success:false})};
        if(route===freshCandidate){
          assert.equal(q.expected_company_id,null);
          assert.equal(q.selection_search,'acct');
          bindings.set(route.lead_id,{...named('UniSet',true),company_id:'uniset-binding',operator_account:'acct_001'});
          return{ok:true,json:async()=>({success:true,binding:bindings.get(route.lead_id)})};
        }
        bindings.set(route.lead_id,{...named('Bound Operator company',true),can_search_operator:true});
      }else if(body){bindings.set(route.lead_id,q.company_id?named('Bound Operator company',true):{company_id:null,can_manage:true,can_search_operator:bindings.get(route.lead_id)?.can_search_operator});}
      if(delayRead&&route===a)await new Promise(resolve=>{releaseRead=resolve;});
      return{ok:true,json:async()=>({success:true,binding:bindings.get(route.lead_id)})};
    }
    if(u.pathname.endsWith('/dialogs/history')){
      const route=all.find(r=>String(r.lead_id)===u.searchParams.get('lead_id'));
      result={dialog:inlineSnapshot?{...route,company_binding:bindings.get(route.lead_id)}:route,messages:[],next_before:null};
    }else if(u.pathname.endsWith('/dialogs'))result={dialogs:[{...a,group_sources:[a,b]},kommo,kommoWithoutJob,operatorCandidate],channels:[],agents:[],next_offset:null};
    else if(u.pathname.endsWith('/dialogs/preferences'))result={};
    else if(u.pathname.endsWith('/dialogs/read'))result={updated:true};
    else throw Error('Unexpected request '+u.pathname);
    return{ok:true,status:200,json:async()=>({success:true,result})};
  };
  w.eval(read('docs/tenant-operator-i18n.js'));w.eval(read('docs/tenant-dialog-company.js'));w.eval(read('docs/tenant-operator-dialogs.js'));
  w.tenantI18n.setLanguage('en');
  const announce=()=>d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));
  const value=()=> $('[data-company-value]')?.textContent;
  const section=()=> $('[data-operator-dialog-company]');
  const search=()=>$('#operatorDialogueCompanySearch');
  const openPanel=()=>{if(!$('#operatorCompanyPanel').open)$('#operatorCompanyPanelOpen').click();};
  const openSearch=()=>{openPanel();search().focus();search().click();};
  const type=value=>{const input=search();input.focus();input.value=value;input.dispatchEvent(new w.InputEvent('input',{inputType:'insertText'}));};
  const unbind=async()=>{openPanel();section().querySelector('.operator-company-unlink').click();search().blur();await tick();await tick();};
  const localReads=()=>calls.filter(c=>c.body?.company_search);
  const localWrites=()=>calls.filter(c=>c.body?.company_id);
  const source=async ix=>{const picker=$('#operatorComposerSourceSelect');picker.value=String(ix);picker.dispatchEvent(new w.Event('change'));await tick();await tick();};
  announce();await w.tenantOperator.refresh();await w.tenantOperator.openDialog(kommo);await tick();
  assert($('#operatorCompanyTab-crm'),'owner CRM access is distinct from Company-binding access');
  assert(!$('#operatorDialogueCompanySearch')&&!calls.some(c=>c.path.endsWith('/dialog-company')),
    'no Company capability means no Company editor or binding read');
  assert(!calls.some(c=>c.path.endsWith('/crm-relations')),'opening a dialogue does not load CRM relations');
  profile.capabilities={...profile.capabilities,dialog_company_binding:true};announce();await w.tenantOperator.refresh();
  await w.tenantOperator.openDialog(kommo);await tick();
  assert.equal(value(),'Company K',JSON.stringify({current:w.tenantOperator.currentDialog,
    visible:$('#view-dialogs')?.className,viewCalls:calls.map(c=>c.path).slice(-12)}));
  assert.equal($('#operatorConversationName'),null,'Kommo company access never creates a display-name form');
  openPanel();
  assert.equal(search().value,'Company K','linked company is in the same input');
  assert(search().readOnly,'idle picker is not an autofill target');
  const readsBeforeAutofill=localReads().length;
  search().value='synthetic-saved-login';search().dispatchEvent(new w.Event('input'));
  assert.equal(search().value,'Company K','autofill does not overwrite the linked company');
  search().focus();search().value='synthetic-saved-login';
  search().dispatchEvent(new w.InputEvent('input',{inputType:'insertReplacementText'}));
  await debounce();
  assert.equal(search().value,'Company K','focused field rejects automatic replacements');
  assert.equal(localReads().length,readsBeforeAutofill,'browser-injected text is never searched');
  search().blur();

  const tabs=()=>[...$('#operatorCompanyPanel .operator-client-panel-header').querySelectorAll('[role=tab]')];
  for(const [lang,labels] of Object.entries({en:['Main','Tasks','Modules','Payments','CRM'],ru:['Главная','Задачи','Модули','Платежи','CRM'],az:['Əsas','Tapşırıqlar','Modullar','Ödənişlər','CRM']})){
    w.tenantI18n.setLanguage(lang);
    assert.deepEqual(tabs().map(x=>x.textContent),labels);
  }
  w.tenantI18n.setLanguage('en');await tick();
  assert($('#operatorCompanyPanelClose'),'the mobile-only close control exists inside the panel');
  for(const [i,key,action] of [[1,'tasks','company_tasks'],[2,'modules','company_modules'],[3,'history','company_history']]){
    tabs()[i].click();await tick();
    assert.equal(tabs()[i].getAttribute('aria-selected'),'true');
    assert($('#operatorCompanyView-main').hidden);
    const section=$('#operatorCompanyView-'+key);
    assert(section.textContent.includes(action+' for Company K'));
    if(key==='tasks')assert.equal(section.querySelector('.operator-company-badge').dataset.tone,'progress');
    if(key==='modules')assert.equal(section.querySelector('.operator-company-badge').dataset.tone,'neutral');
    if(key==='history')assert.equal(section.querySelector('.operator-company-section-amount').textContent,new Intl.NumberFormat('en-US',{style:'currency',currency:'AZN',currencyDisplay:'code',minimumFractionDigits:2,maximumFractionDigits:2}).format(0));
  }
  tabs()[3].dispatchEvent(new w.KeyboardEvent('keydown',{key:'Home',bubbles:true}));
  assert(!$('#operatorCompanyView-main').hidden);
  assert.equal(d.activeElement.id,'operatorCompanyTab-main');
  await tick();assert.equal(savedPanelOpen,false,'desktop opens the details panel automatically without saving a manual preference');
  $('#operatorCompanyPanelOpen').click();await tick();
  assert.equal(savedPanelOpen,false);assert($('#operatorCompanyPanel').open,'the desktop details panel remains open');
  $('#operatorCompanyPanelOpen').click();await tick();
  delayTab=true;tabs()[1].click();await tick();
  assert.equal(typeof releaseTab,'function');
  await w.tenantOperator.openDialog(kommoWithoutJob);await tick();
  delayTab=false;releaseTab();await tick();
  assert($('#operatorCompanyPanel').open,'desktop details stay visible in the next dialogue');
  assert.equal(tabs()[0].getAttribute('aria-selected'),'true');
  assert(!section().textContent.includes('for Company K'),'company-specific section data never crosses dialogues');
  await w.tenantOperator.openDialog(kommo);await tick();

  assert.equal(section().querySelector('.operator-company-unlink').textContent,'×');
  section().querySelector('.operator-company-unlink').click();
  assert.equal(search().value,'');
  assert.equal(confirmations,0,'clicking clear is only a draft change');
  assert.equal(value(),'Company K','the header and persisted link stay while editing');
  confirmUnlink=false;search().blur();assert.equal(confirmations,1);
  assert.equal(search().value,'Company K','declining unlink restores the input');
  confirmUnlink=true;
  section().querySelector('.operator-company-unlink').click();
  openSearch();
  assert.equal(localReads().length,0,'focus on empty input makes no lookup');
  type('bind');
  let panel=$('#operatorDialogueCompanyPicker');assert.equal(panel.closest('dialog').id,'operatorCompanyPanel');
  const pickAccount=()=>[...panel.querySelectorAll('[data-operator-account-results] button')];
  await debounce();
  assert.deepEqual(pickAccount().map(b=>b.textContent),['@acct_001','@acct_002']);
  assert.equal(panel.querySelectorAll('select,button.primary,form').length,0);
  assert.equal(section().querySelectorAll(':scope > button').length,0,'company search is directly visible');
  assert.equal(localWrites().length,0,'search is read-only');
  pickAccount()[0].click();await tick();await tick();
  assert.equal(value(),'Bound Operator company');assert.equal(section().querySelector('b'),null);assert.equal(search().value,'Bound Operator company');assert.equal(confirmations,1,'selecting a replacement does not ask for unlink confirmation');assert.equal(calls.find(c=>c.body?.operator_account).body.expected_company_id,'Company K');
  await w.tenantOperator.openDialog(kommoWithoutJob);await tick();
  assert.equal(value(),'Company without job','exact empty Kommo fields still mount');
  const emptyRead=calls.filter(c=>c.path.endsWith('/dialog-company')&&!c.body).at(-1);
  assert.equal(emptyRead.query.get('conversation_id'),'');assert.equal(emptyRead.query.get('channel_id'),'');
  await unbind();
  const readsBeforeEmpty=localReads().length;
  search().value='synthetic-browser-prefill';search().dispatchEvent(new w.Event('input'));
  assert.equal(search().value,'','unlinked picker stays empty after autofill');
  await debounce();assert.equal(localReads().length,readsBeforeEmpty);
  openSearch();panel=$('#operatorDialogueCompanyPicker');
  const bindingReads=()=>calls.filter(c=>c.path.endsWith('/dialog-company')&&!c.body).length;
  const oldHost=section().parentElement,readCount=bindingReads();
  type('Unsubmitted search');
  w.tenantI18n.setLanguage('ru');await tick();
  assert.notEqual(section().parentElement,oldHost,'full header rerender occurred');
  assert.equal($('#operatorDialogueCompanyPicker'),panel,'same-route redraw preserves the open picker');
  assert.equal(panel.querySelector('input').value,'Unsubmitted search');
  assert.equal(bindingReads(),readCount,'no duplicate binding read while picker stays open; a manually typed query may debounce independently');
  w.tenantI18n.setLanguage('en');await tick();
  await w.tenantOperator.openDialog(a);await tick();assert.equal(value(),'Company A');assert($('#operatorClientCard'),'existing Connect roster/name card retained');
  await unbind();delaySearch=true;openSearch();type('bind');panel=$('#operatorDialogueCompanyPicker');await debounce();assert(releaseSearch);
  await source(1);assert.equal(value(),'Company B');assert(search().readOnly);
  delaySearch=false;releaseSearch();await tick();assert(search().readOnly&&!$('#operatorDialogueCompanySuggestions:not([hidden])'),'late search cannot repaint another group source');
  assert(search().readOnly,'read-only member cannot edit the company');
  assert.equal(search().placeholder,'Company selection requires access');
  delayRead=true;await source(0);assert(releaseRead);
  await source(1);assert.equal(value(),'Company B');releaseRead();await tick();
  assert.equal(value(),'Company B','late source A binding never bleeds into source B');
  bindings.set(41,{company_id:null,company_name:'Forbidden company name',can_manage:false});
  delayRead=false;await source(0);
  assert.equal(value(),'No company selected');
  assert(!section().outerHTML.includes('Forbidden company name'),'masked company name is absent from text, title and data attributes');
  assert(search().readOnly);
  assert.equal(localWrites().length,0);
  await w.tenantOperator.openDialog(operatorCandidate);await tick();
  const previous=calls.length;
  const searchCalls=()=>calls.slice(previous).filter(c=>c.body?.operator_search);
  const writes=()=>calls.slice(previous).filter(c=>c.body?.operator_account);
  openSearch();
  const pop=()=>$('#operatorDialogueCompanySuggestions:not([hidden])');
  const remote=()=>pop()?.querySelector('[data-operator-account-results] button');
  assert(search()&&!pop(),'empty CRM picker has no suggestions');
  type('acct');await debounce();assert.equal(searchCalls().length,0);
  await w.tenantOperator.openDialog(b);await tick();
  bindings.set(45,{company_id:null,can_manage:true,can_search_operator:true});
  await w.tenantOperator.openDialog(operatorCandidate);await tick();
  openSearch();
  assert(!pop()&&d.activeElement===search());
  assert.equal(searchCalls().length,0,'empty input does not query Operator');
  bindings.set(45,{company_id:null,can_manage:true});
  d.dispatchEvent(new w.Event('tenant-dialog-reauthorized'));await tick();
  assert(!pop()&&search(),'reauthorization hides results when the Operator capability disappears');
  bindings.set(45,{company_id:null,can_manage:true,can_search_operator:true});
  d.dispatchEvent(new w.Event('tenant-dialog-reauthorized'));await tick();
  openSearch();
  type('l');await debounce();assert.equal(searchCalls().length,0);
  type('lo');await debounce();assert.equal(searchCalls().length,1);assert.equal(searchCalls()[0].body.operator_search,'lo');assert(!pop().textContent.includes('4 characters'));
  type('acct');type(' acct_ ');await debounce();
  assert.equal(searchCalls().length,2);assert.equal(searchCalls()[1].body.operator_search,'acct_');
  assert.equal(searchCalls()[0].body.conversation_id,'');assert.equal(searchCalls()[0].body.channel_id,'');
  assert.deepEqual([...pop().querySelectorAll('[data-operator-account-results] strong')].map(n=>n.textContent),['@acct_001','@acct_002']);
  assert.equal(localReads().length,0,'picker searches only Operator');
  assert(!pop().textContent.includes('Not contracted'));
  search().dispatchEvent(new w.KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
  assert.equal(writes().length,0,'typing, incoming results and Enter without a choice never bind');
  holdOperator=true;type('stale');await debounce();assert(releaseOperator);
  await w.tenantOperator.openDialog(b);await tick();assert(!pop());
  releaseOperator();holdOperator=false;await tick();assert(!pop(),'late search cannot repaint a superseded route');
  await w.tenantOperator.openDialog(operatorCandidate);await tick();
  openSearch();type('acct');await debounce();
  const pick=remote();failedOperator=true;pick.click();pick.click();
  await tick();await tick();
  assert.equal(writes().length,1);assert.equal(writes()[0].body.lead_id,'45');
  assert.match(section().querySelector('.operator-company-link-status').textContent,/Could not link/);
  assert.equal(value(),'No company selected');
  failedOperator=false;remote().click();await tick();await tick();
  assert.equal(writes().length,2,'a failed click can be retried without duplicate in-flight writes');
  assert.equal(value(),'Bound Operator company');assert.equal(search().value,'Bound Operator company');assert(!pop());
  assert.equal(section().querySelector('.operator-company-unlink').hidden,false);
  await unbind();assert(search()&&!pop(),'unbinding returns an empty search field');
  await w.tenantOperator.openDialog(b);await tick();
  inlineSnapshot=true;
  const priorReads=calls.filter(c=>!c.body&&c.path.endsWith('/dialog-company')).length;
  await w.tenantOperator.openDialog(freshCandidate);await tick();
  assert(search().readOnly,'authorized search stays autofill-safe until focused');
  openSearch();assert(!search().readOnly,'authorized history makes inline editing available on focus');
  assert.equal(search().placeholder,'Find a company');
  assert.equal(calls.filter(c=>!c.body&&c.path.endsWith('/dialog-company')).length,priorReads,'no follow-up company GET for an authorized snapshot');
  bindings.set(46,{company_id:null,can_manage:true,can_search_operator:true});
  await w.tenantOperator.openDialog(freshCandidate);await tick();
  assert($('#operatorDialogPartnerName').hidden);
  openSearch();type('acct');await debounce();
  w.confirm=()=>{throw Error('Operator selection must not open a confirmation');};
  remote().click();await tick();await tick();
  assert.equal(value(),'UniSet');
  assert.equal($('#operatorDialogPartnerName').textContent,'Rasim','partner comes from the profile of the newly bound company');
  assert(!$('#operatorDialogPartnerName').hidden);
  assert.equal(calls.filter(c=>c.body?.lead_id==='46'&&c.body?.operator_account).length,1);
  w.confirm=()=>true;
  await unbind();
  assert($('#operatorDialogPartnerName').hidden&&$('#operatorDialogPartnerName').textContent==='','unlink clears the partner immediately');
  assert(!calls.some(c=>c.path.includes('/send')));
  d.dispatchEvent(new w.CustomEvent('tenant-auth-pending'));assert(!section(),'auth transition immediately clears company');
  w.close();console.log('PASS: Company field and Operator chooser, exact Kommo/group routes, debounce, explicit bind, fallback, stale guards');
})().catch(err=>{console.error(err);process.exitCode=1;});
