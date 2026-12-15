const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {mount,native,external,actions,tenant,contactA,contactB,company,settle,until,directoryReads,writes,type,search,selectSource,formInput,reauthorize,controllerOnly}=require('./contacts_directory_fixture.cjs');
const list=b=>b.d.getElementById('customersList'),count=b=>b.d.getElementById('customerCount').textContent,modal=b=>b.d.getElementById('nativeEntityCard');
const findDeal=async b=>{
 const dealReads=()=>b.f.calls.filter(call=>call.method==='GET'&&call.path==='/api/platform/crm/native/deals').length;
 const before=dealReads();
 await until(()=>modal(b)?.querySelector('[data-contact-tab=deals]:enabled'));
 const tab=modal(b).querySelector('[data-contact-tab=deals]');
 if(!tab.classList.contains('active'))tab.click();
 await until(()=>modal(b)?.querySelector('[data-contact-deal-search]'));
 assert.equal(dealReads(),before,'opening the related deals tab never reads the general deal list');
 modal(b).querySelector('[data-contact-deal-search]').dispatchEvent(new b.w.Event('submit',{bubbles:true,cancelable:true}));
 await until(()=>modal(b)?.querySelector('[data-contact-link-deal]'));
 assert.equal(dealReads(),before+1,'explicit search reads one bounded deal page');
};
const selectOperator=async (b, name)=>{
 const input=b.d.querySelector('#contactCompanyPicker input[type=search]');
 input.value=name;input.dispatchEvent(new b.w.Event('input',{bubbles:true}));
 await until(()=>[...b.d.querySelectorAll('#contactCompanyPicker button')].some(button=>button.textContent===name));
 [...b.d.querySelectorAll('#contactCompanyPicker button')].find(button=>button.textContent===name).click();
};
const submit=b=>b.d.getElementById('nativeContactForm').dispatchEvent(new b.w.Event('submit',{bubbles:true,cancelable:true}));
(async()=>{
 {
  const client={...native(contactA,'Synthetic new customer'),new_companies:[{id:company,name:'Synthetic new company',expires_on:'2099-01-01'}]};
  const b=await mount({nativeRows:[client]});
  try{
   b.w.tenantCompanyPriorityBadge=items=>items?.length?'<span data-new-company-badge>New</span>':'';
   b.d.querySelector('[data-contact-open]').click();
   await until(()=>modal(b)?.querySelector('[data-new-company-badge]'));
   assert.equal(modal(b).querySelector('[data-new-company-badge]').textContent,'New');
   modal(b).querySelector('[data-contact-tab=dialogs]').click();
   await settle();
   assert.equal(modal(b).querySelectorAll('[data-new-company-badge]').length,1);
  }finally{b.close()}
 }
 for(const mayCreate of [true,false]){
  const b=await mount({view:'tasks'});
  try{
   b.f.actions.create=mayCreate;
   const parent=b.d.createElement('form'),field=b.d.createElement('input');
   field.value='+994 (50) 111-22-33'; parent.append(field);b.d.body.append(parent);
   let submitted=0,saved=null,context=true;
   parent.onsubmit=e=>{e.preventDefault();submitted++;};
   const options={isCurrent:()=>context,onSaved:c=>{saved=c}};
   b.w.tenantContactsDirectory.mountCreatePicker(field,options);
   b.w.tenantContactsDirectory.mountCreatePicker(field,options);
   await settle();
   const plus=field.parentElement.querySelector('[data-crm-contact-create]');
   assert.equal(plus.type,'button');assert.equal(plus.textContent,'+');
   assert(plus.getAttribute('aria-label'));assert.equal(parent.querySelectorAll('[data-crm-contact-create]').length,1);
   assert.equal(plus.hidden,!mayCreate);
   plus.click();
   if(mayCreate){
    await until(()=>b.d.getElementById('nativeContactModal').classList.contains('show')&&!b.d.getElementById('nativeContactName').disabled);
    assert.equal(b.d.getElementById('nativeContactPhone').value,'+994501112233');
    formInput(b,'nativeContactName','New fixture customer');submit(b);
    await until(()=>Boolean(saved));
    assert.equal(saved.display_name,'New fixture customer');assert.equal(writes(b).length,1);
   }else{assert(!b.d.getElementById('nativeContactModal').classList.contains('show'));assert.equal(writes(b).length,0);}
   assert.equal(submitted,0,'plus never submits the surrounding form');
  }finally{b.close()}
 }
 console.log('PASS inline customer plus gates on create rights, prefills the phone and never submits its surrounding form');
 {
  const b=await mount({view:'deals'});try{
   const form=b.d.createElement('form'),heading=b.d.createElement('h2'),outside=b.d.createElement('div');
   b.d.body.append(heading,form,outside);const id=contactA;let links=0,release;
   const editor=b.w.tenantKommoDealCard.mountFields(form,{title:'Deal',contact_id:null,company_id:null,pipeline_id:'1',stage_id:'2',labels:{}},heading);
   b.w.tenantKommoDealCard.mountDealLinks(editor,{identity:{},current:()=>true,initial:{contact_id:null},
     api:async()=>new Promise(resolve=>{release=()=>resolve({data:[{id,display_name:'Available',phone:'+994501234567'}]});}),
     saveLink:async()=>links++});
   const host=form.querySelector('[data-deal-entity-link="customer"]'),search=host.querySelector('input');
   search.click();await until(()=>Boolean(release));
   outside.dispatchEvent(new b.w.Event('pointerdown',{bubbles:true}));release();await settle();
   assert.equal(search.getAttribute('aria-expanded'),'false','late response cannot reopen after an outside click');
   release=null;search.click();await until(()=>Boolean(release));release();await until(()=>search.getAttribute('aria-expanded')==='true');
   outside.dispatchEvent(new b.w.Event('pointerdown',{bubbles:true}));
   assert.equal(search.getAttribute('aria-expanded'),'false');
   search.value='Missing';search.dispatchEvent(new b.w.Event('input'));await settle();
   const clear=host.querySelector('[data-crm-contact-clear]');
   assert.equal(clear.type,'button');assert(!clear.hidden);clear.click();
   assert.equal(search.value,'');assert(clear.hidden);assert.equal(search.getAttribute('aria-expanded'),'false');
   assert(host.querySelector('[data-crm-contact-create]'));assert.equal(links,0,'outside and clear never change the association');
  }finally{b.close();}
 }
 {
  const b=await mount({view:'deals'});try{
   const card=b.d.getElementById('dealModal');
   card.classList.add('show');card.setAttribute('data-task-deal-overlay','');
   const form=b.d.createElement('form'),field=b.d.createElement('input');form.append(field);card.append(form);
   let closedSearch=0;
   b.w.tenantContactsDirectory.mountCreatePicker(field,{isCurrent:()=>card.classList.contains('show'),beforeOpen:()=>closedSearch++});
   const plus=field.parentElement.querySelector('[data-crm-contact-create]');
   await until(()=>!plus.hidden);field.focus();field.click();assert.equal(plus.hidden,false);
   const creator=b.d.getElementById('nativeContactModal');
   creator.style.display='none';
   plus.click();assert.equal(plus.hidden,false);assert.equal(plus.disabled,false);plus.click();
   b.d.dispatchEvent(new b.w.CustomEvent('tenant-view',{detail:'deals'}));
   assert.notEqual(creator.style.display,'none','the customer overlay must stay visible while editing a deal');
   await until(()=>creator.classList.contains('show')&&!b.d.getElementById('nativeContactName').disabled);
   assert(creator.hasAttribute('data-deal-link-editor'));
   assert(creator.hasAttribute('data-contact-return-to-origin'));
   assert(card.classList.contains('show'));
   assert.equal(closedSearch,1);
   creator.classList.remove('show');
   field.focus();
   const down=new b.w.MouseEvent('mousedown',{bubbles:true,cancelable:true,button:0});
   plus.dispatchEvent(down);assert(down.defaultPrevented,'focus stays inside the deal picker until click');
   plus.click();
   await until(()=>creator.classList.contains('show')&&!b.d.getElementById('nativeContactName').disabled);
   assert.equal(closedSearch,2);assert(card.classList.contains('show'));
   assert.equal(writes(b).length,0);
  }finally{b.close();}
 }
 console.log('PASS deal customer popup closes on outside click and clear does not modify any CRM record');

 {
  const b=await mount({view:'tasks'});
  try{
   let saved;
   assert(await b.w.tenantContactsDirectory.openNative(contactA,{push:false,isCurrent:()=>true,editOnOpen:true,onEdited:row=>saved=row}));
   assert.equal(b.d.getElementById('nativeContactPhone').disabled,false);
   const phone='+994506789010';formInput(b,'nativeContactPhone',phone);submit(b);await until(()=>saved?.phone===phone);
   assert.equal(saved.id,contactA);assert.equal(writes(b).length,1);
   assert.equal(writes(b)[0].path,'/api/platform/crm/native/contacts/'+contactA);
   assert.equal(writes(b)[0].body.action,'update');
   assert.equal(Object.hasOwn(writes(b)[0].body,'require_empty_phone'),false);
   await settle();
  }finally{b.close()}
  const c=await mount({view:'tasks',recordActions:{update:false}});
  try{
   assert(await c.w.tenantContactsDirectory.openNative(contactA,{push:false,isCurrent:()=>true,editOnOpen:true}));
   assert(modal(c).classList.contains('show'));assert(!c.d.getElementById('nativeContactModal').classList.contains('show'));
   assert.equal(writes(c).length,0);
   await settle();
  }finally{c.close()}
 }
 console.log('PASS linked contact opens editable only with permission and saves the exact existing contact');
 {
  const b=await mount({view:'dialogs'});
  try {
    const phone='+12025550123', current=()=>true;
    const input=b.d.getElementById('nativeContactPhone');
    const offer={phone,name:'Synthetic TikTok',isCurrent:current};
    assert(await b.w.tenantContactsDirectory.offerPhone(offer));
    assert.equal(input.value,phone);
    assert.equal(writes(b).length,0);
    b.w.tenantContactsDirectory.closeInline(current);
    assert.equal(input.value,'');
    assert.equal(writes(b).length,0);
    assert(await b.w.tenantContactsDirectory.offerPhone(offer));
    submit(b);
    await until(()=>writes(b).length===1);
    assert.equal(writes(b)[0].body.phone,phone);
    assert.equal(writes(b)[0].body.name,'Synthetic TikTok');
    await until(()=>b.d.getElementById('nativeContactForm').dataset.dirty==='false');
    assert(b.d.getElementById('nativeContactModal').classList.contains('show'),'saving keeps the contact editor open');
    b.w.tenantContactsDirectory.closeInline(current);
    assert(!b.d.getElementById('nativeContactModal').classList.contains('show'));
  } finally {b.close()}
 }
 {const b=await mount();try{const row=b.d.querySelector('[data-contact-key]'),focused=row.querySelector('button');focused.focus();b.f.holdDirectory=true;const pending=b.w.tenantContactsDirectory.refresh(undefined,true);await until(()=>b.f.pendingDirectory.length===1);assert(row.isConnected,'slow refresh keeps row mounted');assert.equal(b.d.activeElement,focused);assert.equal(b.d.getElementById('contactsPagination').hidden,false,'background refresh keeps pagination');b.f.holdDirectory=false;b.f.pendingDirectory.splice(0).forEach(resolve=>resolve());await pending;assert.equal(b.d.querySelector('[data-contact-key]'),row,'unchanged snapshot retains row');b.f.directoryFailure={status:503,code:'unavailable'};await b.w.tenantContactsDirectory.refresh(undefined,true);assert(row.isConnected,'network failure retains authorized snapshot');b.f.directoryFailure={status:403,code:'denied'};await b.w.tenantContactsDirectory.refresh(undefined,true);assert(!row.isConnected,'denial clears old snapshot');}finally{b.close()}}
 console.log('PASS retained contact rows during slow/background reads and failures, purge on denial');
 {
  const b=await mount();try{await until(()=>list(b).textContent.includes('PRIVATE CONTACT A'));assert.equal(b.d.getElementById('nativeContactsList'),null);assert.equal(b.d.querySelectorAll('#view-customers > .top > .crm-toolbar-actions > button').length,2,'the actual sync asset must not append a third forced-refresh button to contacts');assert.equal(b.d.getElementById('nativeContactSearch'),null);assert.equal(b.d.querySelectorAll('#view-customers input[type=search]').length,1);assert.match(count(b),/BeinOne contacts.*2/);assert.equal(directoryReads(b).length,1);await search(b,'CONTACT B');assert.match(list(b).textContent,/PRIVATE CONTACT B/);assert.doesNotMatch(list(b).textContent,/PRIVATE CONTACT A/);assert.match(count(b),/Found: 1/);const request=new URL(directoryReads(b).at(-1).url,'https://fixture.test');assert.equal(request.searchParams.get('search'),'CONTACT B');assert.equal(request.searchParams.get('expected_tenant_id'),tenant);assert.equal(request.searchParams.get('expected_user_id'),'11');const before=b.f.calls.length;b.d.getElementById('customersRefresh').click();await settle();assert(b.f.calls.slice(before).some(call=>call.url.includes('listing=1')));assert.equal(b.f.calls.slice(before).some(call=>call.url.includes('refresh=1')),false);assert.equal(writes(b).length,0);assert.deepEqual(b.errors,[]);}finally{b.close()}
  const hidden=await mount({view:'profile'});try{assert.equal(directoryReads(hidden).length,0,'hidden contacts do not add a directory load');assert.equal(writes(hidden).length,0)}finally{hidden.close()}
 }
 console.log('PASS CRM01 one list/search/counter, exact server selection, readonly refresh and no hidden directory loads');
 {
  const b=await mount();try{await selectSource(b,'kommo');const preference=b.f.calls.filter(call=>call.method==='POST'&&call.body?.action==='set_source_preference');assert.equal(preference.length,1);assert.equal(preference[0].path,'/api/platform/crm/native/contacts');assert.equal(preference[0].body.source,'kommo');assert.equal(new URL(preference[0].url,'https://fixture.test').searchParams.get('expected_user_id'),'11');assert.match(count(b),/Saved Kommo entries.*1/);assert.match(b.d.getElementById('contactsStatus').textContent,/disconnected.*saved history/);assert.equal(b.d.getElementById('nativeContactCreate').hidden,true);const key=external().key;assert.equal(b.d.querySelector('[data-contact-open]').dataset.contactOpen,key);b.d.querySelector('[data-contact-open]').click();await settle();assert.match(modal(b).textContent,/Saved Kommo contact/);assert.match(modal(b).textContent,/read only/);assert.equal(modal(b).querySelector('[data-native-card-edit]').hidden,true);assert.equal(modal(b).querySelector('[data-native-card-archive]').hidden,true);assert(directoryReads(b).some(call=>new URL(call.url,'https://fixture.test').searchParams.get('row_key')===key));assert.equal(new URL(b.w.location.href).searchParams.get('contacts_entry'),key);assert.equal(writes(b).length,0);assert.equal(b.f.calls.some(call=>call.url.includes('refresh=1')),false);}finally{b.close()}
  const old=await mount({query:'&deal_id=9007199254740993777&support_ticket_id=keep-other-context'});try{await until(()=>modal(old)?.textContent.includes('Saved lead context'));assert.match(modal(old).textContent,/no contact is created or merged/);assert.match(modal(old).textContent,/No external CRM is queried/);assert(directoryReads(old).some(call=>new URL(call.url,'https://fixture.test').searchParams.get('legacy_deal_id')==='9007199254740993777'));assert.equal(directoryReads(old).some(call=>new URL(call.url,'https://fixture.test').searchParams.get('row_key')==='legacy-deal:9007199254740993777'),false,'old bridge lookup mode is never replaced with a directory-key guess');assert.equal(new URL(old.w.location.href).searchParams.get('support_ticket_id'),'keep-other-context');assert.equal(writes(old).length,0)}finally{old.close()}
  const historicalId='00000000-0000-0000-0000-00000000a029',historical=await mount({query:'&contact_id='+historicalId,nativeRows:[native(historicalId,'Imported historical UUID')]});try{await until(()=>modal(historical)?.textContent.includes('Imported historical UUID'));assert.equal(modal(historical).dataset.id,historicalId);assert.equal(writes(historical).length,0)}finally{historical.close()}
 }
 console.log('PASS CRM01 opaque source-qualified Kommo IDs, disconnected authorized history, readonly cached card and exact legacy deal bridge without provider refresh');
 {
  const b=await mount();try{await search(b,'no-such-person');assert.match(list(b).textContent,/No matches/);assert.match(count(b),/Found: 0/);b.f.directoryFailure={status:503,code:'contacts_unavailable'};b.d.getElementById('customersRefresh').click();await settle();assert.match(b.d.getElementById('customersNotice').textContent,/Could not refresh contacts/);assert.match(count(b),/Found: 0/);assert.match(list(b).textContent,/No matches/);assert.doesNotMatch(list(b).textContent,/No contacts yet/);b.f.directoryFailure=null;b.f.nativeRows=[];await search(b,'');assert.match(list(b).textContent,/No contacts yet/);b.f.directoryReplies.push({data:{success:true,data:[],total:53,source_total:53,limit:50,offset:50,next_offset:null,source:'native',sources:b.f.sources,state:'ready',actions}});b.d.getElementById('customersRefresh').click();await settle();assert.match(count(b),/Found: 53/);assert.match(list(b).textContent,/no entries on this page/);assert.doesNotMatch(list(b).textContent,/No contacts yet|No matches/);b.d.getElementById('contactsFirstPage').click();await settle();assert.equal(new URL(directoryReads(b).at(-1).url,'https://fixture.test').searchParams.get('offset'),'0');assert.equal(writes(b).length,0);}finally{b.close()}
 }
 console.log('PASS CRM01 loading/empty/no matches/error and out-of-range page remain distinct; count keeps the server total');
 {
  const b=await mount();try{b.f.directoryFailure={source:'native',status:403,code:'contacts_forbidden'};b.d.getElementById('customersRefresh').click();await settle();assert.equal(b.d.getElementById('contactsSourceControl').hidden,false,'source-specific denial still offers an explicit source choice');assert.match(b.d.getElementById('customersNotice').textContent,/permissions/);assert.equal(count(b),'—');await selectSource(b,'kommo');assert.match(list(b).textContent,/Saved Kommo contact/);assert.equal(new URL(directoryReads(b).at(-1).url,'https://fixture.test').searchParams.get('source'),'kommo');assert.equal(writes(b).length,0);}finally{b.close()}
 }
 console.log('PASS CRM01 source-specific denial preserves an explicit server-authorized alternate-source read path');
 {
  const b=await mount();try{b.f.holdNextDirectory=true;type(b,'CONTACT A');await new Promise(resolve=>setTimeout(resolve,210));await until(()=>b.f.pendingDirectory.length===1);const old=b.f.pendingDirectory.shift();await search(b,'CONTACT B');old();await settle();assert.match(list(b).textContent,/PRIVATE CONTACT B/);assert.doesNotMatch(list(b).textContent,/PRIVATE CONTACT A/);assert.match(count(b),/Found: 1/);
   b.f.bodyHoldNext=true;b.d.getElementById('customersRefresh').click();await until(()=>b.f.pendingBodies.length===1);const body=b.f.pendingBodies.shift();await reauthorize(b,f=>{f.profile.member.workflow={pipelines:[{pipeline_id:'new-scope',stages:[]}]};f.nativeRows=[native(contactB,'NEW WORKFLOW CONTACT B')];});body();await settle();assert.doesNotMatch(list(b).textContent,/PRIVATE CONTACT A/);assert.match(list(b).textContent,/NEW WORKFLOW CONTACT/);assert.equal(writes(b).length,0);
  }finally{b.close()}
 }
 console.log('PASS CRM01 query ordering and body-consumption fences include workflow-only scope changes');
 {
  const b=await mount({role:'admin',permissions:['customers','deals','employees:manage']});try{b.f.companyFailure=403;b.f.dealFailure=403;b.d.querySelector('[data-contact-open]').click();await until(()=>modal(b)?.querySelector('#nativeContactEmail')?.value==='contact@example.test');assert.match(modal(b).textContent,/PRIVATE CONTACT A/);modal(b).querySelector('[data-contact-tab=deals]').click();await until(()=>modal(b).textContent.includes('main details remain available'));assert.equal(modal(b).querySelector('#nativeContactEmail').value,'contact@example.test');
   b.f.profile.capabilities.modules.customers=false;b.f.profile.capabilities.modules.deals=false;b.f.profile.member.permissions=['employees:manage'];b.f.directoryFailure={status:403,code:'contacts_forbidden'};b.f.holdMe=true;const pending=b.w.tenantRequestCoordinator.revalidateProfile();await settle();assert.equal(modal(b).classList.contains('show'),false);assert.equal(b.d.getElementById('nativeEntityBody').textContent,'');assert.equal(list(b).textContent,'');b.f.holdMe=false;b.f.pendingMe.shift()();await pending;await settle();assert.equal(b.d.getElementById('nativeEntityBody').textContent,'');assert.equal(writes(b).length,0);
  }finally{b.close()}
 }
 console.log('PASS CRM01 primary card survives related 403; auth pending clears contact-owned private DOM');
 {
  const b=await mount();try{
   b.d.querySelector('[data-contact-open]').click();
   await until(()=>modal(b)?.querySelector('#nativeContactName')?.disabled===false);
   assert(modal(b).classList.contains('show'),'the opened card is already the editor');
   assert(!b.d.getElementById('nativeContactModal').classList.contains('show'),'no second edit modal');
   assert.equal(b.d.querySelectorAll('.crm-modal.show').length,1);
   assert.equal(b.d.getElementById('nativeContactId').value,contactA);
   const before=directoryReads(b).length;
   b.w.tenantAppNavigate('profile',true);await settle();
   assert(!modal(b).classList.contains('show'));
   b.w.tenantAppNavigate('customers',true);
   await until(()=>modal(b).querySelector('#nativeContactName')?.disabled===false);
   assert.equal(b.d.getElementById('nativeContactName').value,'PRIVATE CONTACT A');
   assert(b.f.calls.filter(call=>call.method==='GET'&&call.path.endsWith('/contacts/'+contactA)).length>before,'returning to a hidden card rechecks the exact record');
   assert.equal(writes(b).length,0);
  }finally{b.close()}

  const c=await mount();try{c.f.holdDetails=true;c.d.querySelector('[data-contact-edit]').click();await until(()=>c.f.pendingDetails.length===1);assert.equal(c.d.getElementById('nativeContactName').disabled,true);assert.equal(c.d.getElementById('nativeContactPhone').disabled,true);assert.equal(c.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled,true);c.f.holdDetails=false;c.f.pendingDetails.shift()();await until(()=>!c.d.getElementById('nativeContactName').disabled);assert.equal(c.d.getElementById('nativeContactName').value,'PRIVATE CONTACT A');assert.equal(writes(c).length,0);}finally{c.close()}
 }
 {
  const b=await mount();
  try{
   b.d.querySelector('[data-contact-open]').click();
   await until(()=>modal(b)?.querySelector('#nativeContactName')?.disabled===false);
   const host=modal(b),field=formInput(b,'nativeContactName','Updated in the open contact card');
   submit(b);await until(()=>host.querySelector('#nativeEntityTitle')?.textContent===field.value);
   assert.equal(writes(b).length,1);
   assert.equal(writes(b)[0].path,'/api/platform/crm/native/contacts/'+contactA);
   assert(host.classList.contains('show'));assert.equal(host.querySelector('#nativeContactName'),field);
   assert.equal(field.readOnly,false);
   assert(!b.d.getElementById('nativeContactModal').classList.contains('show'));
  }finally{b.close()}
 }
 console.log('PASS CRM01 one editor overlay, cancel restores card, route return reopens fresh card, and initial record loading cannot overwrite an editable draft');
 {
  const b=await mount();try{b.d.querySelector('[data-contact-edit]').click();await until(()=>!b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled);assert.equal(b.d.getElementById('nativeContactId').value,contactA);assert.equal(b.d.getElementById('nativeContactName').value,'PRIVATE CONTACT A');modal(b).querySelector('[data-contact-close]').click();await settle();assert.equal(writes(b).length,0);b.d.getElementById('nativeContactCreate').click();await until(()=>!b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled);const id=b.d.getElementById('nativeContactId').value;assert.equal(id,'10000000-0000-4000-8000-000000000701');formInput(b,'nativeContactName','New local contact');formInput(b,'nativeContactPhone','+994509999999');b.f.writeFailure={status:400,code:'invalid_contact'};submit(b);await settle();assert.equal(b.d.getElementById('nativeContactName').value,'New local contact');assert.equal(b.d.getElementById('nativeContactId').value,id);assert.match(b.d.getElementById('nativeContactModalError').textContent,/input has been retained/);
  formInput(b,'nativeContactPhone','050 999 99 99');b.f.writeFailure={status:409,code:'duplicate_contact_phone'};
  submit(b);await settle();
  assert.equal(b.d.getElementById('nativeContactPhone').value,'050 999 99 99');
  assert.equal(b.d.getElementById('nativeContactPhone').readOnly,false);
  assert.match(b.d.getElementById('nativeContactModalError').textContent,/already uses this number/);
  assert(writes(b).every(call=>call.path==='/api/platform/crm/native/contacts'),'no company write on duplicate');
  b.f.writeFailure=null;submit(b);await settle();assert(modal(b).classList.contains('show'));const payloads=writes(b).filter(call=>call.path==='/api/platform/crm/native/contacts').map(call=>call.body);assert.equal(payloads.length,3);assert(payloads.every(payload=>payload.id===id));assert.match(list(b).textContent,/New local contact/);assert.equal(b.d.getElementById('nativeContactName').value,'New local contact');modal(b).querySelector('[data-contact-close]').click();assert.equal(b.d.getElementById('nativeContactName').value,'');assert.equal(new URL(writes(b)[0].url,'https://fixture.test').searchParams.get('expected_tenant_id'),tenant);}finally{b.close()}
 }
 console.log('PASS CRM01 existing native form/API, stable creation UUID and immutable tenant intent; errors retain input, verified save updates the selected list');
 for(const raw of ['{','{}','null','false','[]','{"success":false}','{"success":true,"data":{"id":"wrong-target"}}']){
  const b=await mount();try{b.d.getElementById('nativeContactCreate').click();await until(()=>!b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled);formInput(b,'nativeContactName','  Saved despite lost response  ');formInput(b,'nativeContactPhone','  +994 50 123 45 67  ');formInput(b,'nativeContactEmail','  saved@example.test  ');b.f.writeRaw=raw;submit(b);await until(()=>b.d.getElementById('contactsCheckSave'));assert.equal(b.d.getElementById('nativeContactName').value,'  Saved despite lost response  ');assert.equal(b.d.getElementById('nativeContactName').readOnly,true);assert.equal(b.d.getElementById('nativeContactCompany').disabled,true);assert.equal(writes(b).length,1);assert.equal(b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled,true);submit(b);await settle();assert.equal(writes(b).length,1);const command=writes(b)[0].body;assert.equal(command.name,'Saved despite lost response');assert.equal(command.phone,'+994 50 123 45 67');assert.equal(command.email,'saved@example.test');b.d.getElementById('contactsCheckSave').click();await settle();assert(modal(b).classList.contains('show'));assert.match(list(b).textContent,/Saved despite lost response/);assert.equal(writes(b).length,1,'explicit authoritative readback confirms the same stable UUID without repeating creation');assert.deepEqual(b.errors,[]);}finally{b.close()}
 }
 console.log('PASS CRM01 ambiguous creation readback uses existing trim-only normalization and stable UUID; confirmation never creates a duplicate');
 {
  const a=await mount({recordActions:{update:true,archive:false,assign:false}});
  try{
   a.f.actions.assign=false;a.f.actions.archive=false;
   const callsBefore=a.f.calls.length;
   a.d.querySelector('[data-contact-edit]').click();
   await until(()=>a.d.querySelector('#contactCompanyPicker input'));
   assert(!a.f.calls.slice(callsBefore).some(call=>call.path==='/api/platform/crm/native/companies'));
   await selectOperator(a,'Fixture company');
   await until(()=>a.f.nativeRows[0].company_id===company);
   assert.deepEqual(writes(a).at(-1).body,{action:'attach_company',company_id:company});
  }finally{a.close()}
  const deal='10000000-0000-4000-8000-000000000801',c=await mount({dealRows:[{id:deal,title:'Existing deal',pipeline_id:'pipeline-existing',stage_id:'stage-existing',contact_id:null,description:'Preserved description'}]});try{c.d.querySelector('[data-contact-open]').click();await findDeal(c);modal(c).querySelector('[data-contact-deal-select]').value=deal;modal(c).querySelector('[data-contact-link-deal]').click();await until(()=>c.f.dealRows[0].contact_id===contactA);await settle();assert.equal(writes(c).length,1);assert.deepEqual(writes(c)[0].body,{action:'link_deal',deal_id:deal});assert.equal(c.f.dealRows[0].pipeline_id,'pipeline-existing');assert.equal(c.f.dealRows[0].description,'Preserved description');assert.equal(new URL(writes(c)[0].url,'https://fixture.test').searchParams.get('expected_tenant_id'),tenant);await until(()=>modal(c)?.querySelector('[data-contact-unlink-deal]'));modal(c).querySelector('[data-contact-unlink-deal]').click();await until(()=>c.f.dealRows[0].contact_id===null);await settle();assert.equal(writes(c).length,2);assert.equal(writes(c).every(call=>call.path==='/api/platform/crm/native/contacts/'+contactA),true,'relations update this contact card only and never create a contact');}finally{c.close()}
 }
 {
  const deal='10000000-0000-4000-8000-000000000809', b=await mount({dealRows:[{id:deal,title:'Visible read-only deal',contact_id:null}],recordActions:{update:true,archive:false}});try{b.f.actions.update_deals=false;b.f.actions.archive=false;b.d.querySelector('[data-contact-open]').click();await findDeal(b);modal(b).querySelector('[data-contact-deal-select]').value=deal;modal(b).querySelector('[data-contact-link-deal]').click();await until(()=>b.f.dealRows[0].contact_id===contactA);assert.equal(writes(b)[0].path,'/api/platform/crm/native/contacts/'+contactA);assert.equal(b.f.calls.some(call=>call.method==='GET'&&call.path==='/api/platform/crm/native/deals/'+deal),false,'relation does not read target deal contents');await until(()=>modal(b)?.querySelector('[data-contact-unlink-deal]'));modal(b).querySelector('[data-contact-unlink-deal]').click();await until(()=>b.f.dealRows[0].contact_id===null);await settle();}finally{b.close()}
  const denied=await mount({recordActions:{update:false},dealRows:[{id:deal,title:'Visible deal',contact_id:null}]});try{denied.d.querySelector('[data-contact-open]').click();await until(()=>modal(denied)?.querySelector('[data-contact-panel=deals]'));await settle();assert.equal(modal(denied).querySelector('[data-contact-link-deal]'),null,'global U does not override denied record U');assert.equal(writes(denied).length,0);}finally{denied.close()}
 }
 console.log('PASS CRM01 company choices honor contact U without assign/delete; existing authorized deal attach/detach preserves fields and exact scoped endpoints');
 {
  for(const entry of ['open','edit']){
   const hidden=await mount({nativeRows:[{...native(),company_id:company}],recordActions:{update:true,archive:false,assign:false}});
   try{
    hidden.f.companyFailure=403;hidden.f.actions.archive=false;hidden.f.actions.assign=false;
    hidden.d.querySelector('[data-contact-'+entry+']').click();
    await until(()=>hidden.d.querySelector('#contactCompanyPicker .crm-relation-row button'));
    const input=hidden.d.querySelector('#contactCompanyPicker input');input.value='Fixture';
    input.dispatchEvent(new hidden.w.Event('input',{bubbles:true}));
    await until(()=>hidden.d.querySelector('#contactCompanyPicker [role=status]').textContent==='forbidden');
    hidden.d.querySelector('#contactCompanyPicker .crm-relation-row button').click();
    await until(()=>hidden.f.nativeRows[0].company_id===null);
    await until(()=>!hidden.d.querySelector('#contactCompanyPicker .crm-relation-row button'));
    assert.deepEqual(writes(hidden).at(-1).body,{action:'detach_company',company_id:company});
   }finally{hidden.close()}
  }
  const denied=await mount({nativeRows:[{...native(),company_id:company}],recordActions:{update:false,archive:true,assign:true}});try{denied.d.querySelector('[data-contact-open]').click();await until(()=>modal(denied)?.querySelector('[data-contact-panel=companies]'));await settle();assert.equal(modal(denied).querySelector('[data-contact-link-company]'),null);assert.equal(modal(denied).querySelector('[data-contact-unlink-company]'),null);assert.equal(writes(denied).length,0)}finally{denied.close()}
 }
 console.log('PASS CRM01 contact company link/unlink uses only record U; denied company R keeps exact existing unlink without exposing targets; D cannot override denied U');
 {
  const deal='10000000-0000-4000-8000-000000000891';
  const denied=await mount({scopedRelations:false,nativeRows:[{...native(),company_id:company}],recordActions:{update:true,archive:false,assign:false,update_deals:false},dealRows:[{id:deal,title:'Legacy deal',contact_id:contactA}]});try{denied.d.querySelector('[data-contact-open]').click();await until(()=>modal(denied)?.querySelector('[data-contact-panel=companies]'));await settle();for(const selector of ['[data-contact-link-company]','[data-contact-unlink-company]','[data-contact-link-deal]','[data-contact-unlink-deal]'])assert.equal(modal(denied).querySelector(selector),null,'gate off contact U cannot bypass legacy authority '+selector);assert.equal(writes(denied).length,0)}finally{denied.close()}
  const legacy=await mount({scopedRelations:false,dealRows:[{id:deal,title:'Legacy deal',pipeline_id:'p',stage_id:'s',description:'Keep',contact_id:null}]});try{legacy.d.querySelector('[data-contact-open]').click();await findDeal(legacy);modal(legacy).querySelector('[data-contact-deal-select]').value=deal;modal(legacy).querySelector('[data-contact-link-deal]').click();await until(()=>legacy.f.dealRows[0].contact_id===contactA);await settle();assert.equal(writes(legacy)[0].path,'/api/platform/crm/native/deals/'+deal);assert.equal(writes(legacy)[0].body.description,'Keep');assert(legacy.f.calls.some(call=>call.method==='GET'&&call.path==='/api/platform/crm/native/deals/'+deal));assert.equal(writes(legacy).length,1)}finally{legacy.close()}
  const unlink=await mount({scopedRelations:false,nativeRows:[{...native(),company_id:company}],recordActions:{update:false,archive:true,assign:false}});
  try{unlink.d.querySelector('[data-contact-open]').click();await until(()=>unlink.d.querySelector('#contactCompanyPicker'));
   assert.equal(unlink.d.querySelector('#contactCompanyPicker .crm-relation-row button'),null);
   assert.equal(writes(unlink).length,0);
  }finally{unlink.close()}
  const blocked=await mount({dealRows:[{id:deal,title:'Cannot sync relation',contact_id:null}]});try{blocked.f.writeFailure={status:409,code:'scoped_relation_sync_not_configured',target:'contacts'};blocked.d.querySelector('[data-contact-open]').click();await findDeal(blocked);modal(blocked).querySelector('[data-contact-deal-select]').value=deal;modal(blocked).querySelector('[data-contact-link-deal]').click();await until(()=>modal(blocked).textContent.includes('Link not changed: safe synchronization'));assert.equal(blocked.f.dealRows[0].contact_id,null);assert.equal(writes(blocked).length,1)}finally{blocked.close()}
 }
 console.log('PASS CRM01 gate off retains legacy company/deal routes and guards; contact U cannot bypass old permissions; active outbound blocks scoped links without claiming saved/synced');
 for(const outcome of ['revoked','update-only','unavailable']){
  const b=await mount({role:'admin',permissions:['customers','deals','employees:manage']});try{
   b.d.querySelector('[data-contact-edit]').click();await until(()=>!b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled);formInput(b,'nativeContactName','Preserved rejected-write draft');const before=b.f.calls.filter(call=>call.path==='/api/platform/me').length;
   b.f.writeFailure={status:403,code:'forbidden',target:'contacts'};
   if(outcome==='revoked'){b.f.profile.member.permissions=['employees:manage'];b.f.profile.capabilities.modules.customers=false;b.f.directoryFailure={source:'native',status:403,code:'contacts_forbidden'}}
   else{b.f.profile.member.permissions=['customers:view','customers:create','employees:manage'];b.f.actions.update=false;b.f.actions.archive=false;b.f.actions.assign=false;if(outcome==='unavailable')b.f.meFailure=503}
   submit(b);await settle();assert(b.f.calls.filter(call=>call.path==='/api/platform/me').length>before,'native write denial requires a fresh uncached profile proof');assert.equal(writes(b).length,1);
   if(outcome==='revoked'){assert.equal(modal(b).classList.contains('show'),false);assert.equal(b.d.getElementById('nativeContactName').value,'');assert.doesNotMatch(list(b).textContent,/PRIVATE CONTACT/)}
   if(outcome==='update-only'){assert.equal(modal(b).style.display,'');assert.equal(b.d.getElementById('nativeContactName').value,'Preserved rejected-write draft');assert.equal(b.d.getElementById('nativeContactName').readOnly,true);assert.equal(b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled,true);submit(b);await settle();assert.equal(writes(b).length,1)}
   if(outcome==='unavailable'){assert.equal(modal(b).style.display,'none');assert.equal(modal(b).hasAttribute('inert'),true);assert.equal(b.d.getElementById('contactsAccessRetry').hidden,false);assert.equal(b.d.getElementById('nativeContactName').value,'Preserved rejected-write draft');submit(b);await settle();assert.equal(writes(b).length,1);b.f.meFailure=null;b.d.getElementById('contactsAccessRetry').click();await settle();assert.equal(modal(b).style.display,'');assert.equal(b.d.getElementById('nativeContactName').value,'Preserved rejected-write draft');assert.equal(b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled,true)}
   assert.deepEqual(b.errors,[]);
  }finally{b.close()}
 }
 {
  const b=await mount({role:'admin',permissions:['customers','deals','employees:manage']});try{b.d.querySelector('[data-contact-edit]').click();await until(()=>!b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled);formInput(b,'nativeContactName','Old rejected operation');b.f.writeFailure={status:403,code:'forbidden'};b.f.holdWrite=true;submit(b);await until(()=>b.f.pendingWrites.length===1);const release=b.f.pendingWrites.shift();b.f.holdWrite=false;b.f.writeFailure=null;modal(b).querySelector('[data-contact-close]').click();b.d.getElementById('nativeContactCreate').click();await until(()=>!b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled);const field=formInput(b,'nativeContactName','Newer same-company draft');field.focus();b.f.profile.member.permissions=['customers:view','customers:create','employees:manage'];b.f.actions.update=false;release();await settle();assert.equal(b.d.getElementById('nativeContactName').value,'Newer same-company draft');assert.equal(b.d.getElementById('nativeContactName').readOnly,false);assert.equal(b.d.getElementById('nativeContactForm').querySelector('[type=submit]').disabled,false);assert.equal(modal(b).style.display,'');assert.equal(b.d.activeElement,field);assert.equal(writes(b).length,1);assert.deepEqual(b.errors,[]);}finally{b.close()}
 }
 console.log('PASS CRM01 native-write 403 fresh proof: full view revoke clears private data, update-only denial preserves readonly draft, uncertainty conceals with retry, and old denial cannot disable a newer authorized draft');
 {
  const tenantB='10000000-0000-4000-8000-000000000102';
  const exactReads=calls=>calls.filter(call=>call.method==='GET'&&(call.path.startsWith('/api/platform/crm/native/contacts/')||new URL(call.url,'https://fixture.test').searchParams.has('row_key')||new URL(call.url,'https://fixture.test').searchParams.has('legacy_deal_id')));
  for(const selectedSource of ['native','kommo']){
   const b=await mount({query:'&support_ticket_id=unrelated-case&notification_id=unrelated-notice'});try{
    if(selectedSource==='kommo')await selectSource(b,'kommo');b.d.querySelector('[data-contact-open]').click();await until(()=>modal(b)?.textContent.includes(selectedSource==='native'?'PRIVATE CONTACT A':'Saved Kommo contact'));
    const selectedURL=b.w.location.href,selectedState=JSON.parse(JSON.stringify(b.w.history.state));assert.equal(new URL(selectedURL).searchParams.get('contacts_tenant'),tenant);assert.equal(selectedState.contactsTenant,tenant);
    const countBefore=b.f.calls.length;
    await reauthorize(b,f=>{f.profile.member.tenant_id=tenantB;f.nativeRows=[native(contactB,'PRIVATE CONTACT TENANT B')];f.kommoRows=[{...external(),display_name:'PRIVATE SAME-KEY TENANT B'}]});
    const after=new URL(b.w.location.href);for(const key of ['contact_id','contacts_entry','deal_id','contacts_tenant','contacts_search','contacts_offset'])assert.equal(after.searchParams.has(key),false,'identity change clears only the old contact selection '+key);assert.equal(after.searchParams.get('support_ticket_id'),'unrelated-case');assert.equal(after.searchParams.get('notification_id'),'unrelated-notice');assert.equal(exactReads(b.f.calls.slice(countBefore)).length,0,'the old target must not be looked up again under B');assert.equal(modal(b).classList.contains('show'),false);assert.equal(b.d.getElementById('nativeEntityBody').textContent,'');
    const historyCount=b.f.calls.length;b.w.history.pushState(selectedState,'',selectedURL);b.w.dispatchEvent(new b.w.PopStateEvent('popstate'));await settle();assert.equal(b.d.getElementById('customersNotice').dataset.contactBindingError,'true');assert.equal(b.f.calls.slice(historyCount).filter(call=>call.url.includes('listing=1')).length,0,'bound A history is denied before directory canonicalization or lookup');assert.equal(new URL(b.w.location.href).searchParams.get('contacts_tenant'),tenant);assert.equal(b.f.profile.member.tenant_id,tenantB);
    const withoutURLBinding=new URL(selectedURL);withoutURLBinding.searchParams.delete('contacts_tenant');b.w.history.pushState(selectedState,'',withoutURLBinding);b.w.dispatchEvent(new b.w.PopStateEvent('popstate'));await settle();assert.equal(b.d.getElementById('customersNotice').dataset.contactBindingError,'true');assert.equal(b.f.calls.slice(historyCount).filter(call=>call.url.includes('listing=1')).length,0,'new selection history retains its tenant intent even if its URL binding is removed');
   }finally{b.close()}
  }
  const boundQuery='&contacts_source=kommo&contacts_entry='+encodeURIComponent(external().key)+'&contacts_tenant='+tenant;
  for(const suffix of [boundQuery,'&contacts_entry='+encodeURIComponent(external().key)+'&contacts_tenant=','&contacts_entry='+encodeURIComponent(external().key)+'&contacts_tenant=not-a-uuid','&contacts_entry='+encodeURIComponent(external().key)+'&contacts_tenant='+tenantB+'&contacts_tenant='+tenant]){
   const b=await mount({tenantId:tenantB,query:suffix});try{assert.equal(b.d.getElementById('customersNotice').dataset.contactBindingError,'true');assert.equal(directoryReads(b).length,0,'a mismatched, empty, malformed or duplicate binding never reads B');assert.equal(b.d.getElementById('nativeEntityBody')?.textContent||'','');assert.equal(writes(b).length,0);assert.equal(b.f.profile.member.tenant_id,tenantB);assert.deepEqual(b.errors,[]);if(suffix===boundQuery){b.d.getElementById('contactsBindingReset').click();await settle();assert.equal(new URL(b.w.location.href).searchParams.has('contacts_entry'),false);assert.equal(new URL(b.w.location.href).searchParams.has('contacts_tenant'),false);assert.equal(exactReads(b.f.calls).length,0,'explicitly closing a foreign link opens only the current list');assert.equal(b.f.profile.member.tenant_id,tenantB)}}finally{b.close()}
  }
  const positive=await mount({query:boundQuery});try{await until(()=>modal(positive)?.textContent.includes('Saved Kommo contact'));assert.equal(new URL(positive.w.location.href).searchParams.get('contacts_tenant'),tenant);assert.equal(writes(positive).length,0)}finally{positive.close()}
  const legacy=await mount({tenantId:tenantB,query:'&deal_id=9007199254740993777'});try{await until(()=>modal(legacy)?.textContent.includes('Saved lead context'));const lookup=exactReads(legacy.f.calls).find(call=>new URL(call.url,'https://fixture.test').searchParams.has('legacy_deal_id'));assert.equal(new URL(lookup.url,'https://fixture.test').searchParams.get('expected_tenant_id'),tenantB);assert.equal(new URL(legacy.w.location.href).searchParams.has('contacts_tenant'),false,'old unqualified legacy links retain current-company semantics')}finally{legacy.close()}
  const background=await mount({query:'&deal_id=9007199254740993777&contacts_tenant='+tenant});try{await until(()=>modal(background)?.textContent.includes('Saved lead context'));background.w.tenantAppNavigate('profile',true);await settle();await reauthorize(background,f=>{f.profile.member.tenant_id=tenantB});assert.equal(new URL(background.w.location.href).searchParams.has('deal_id'),false,'contact-owned bound legacy target is also cleared when switching from Profile');assert.equal(new URL(background.w.location.href).searchParams.has('contacts_tenant'),false)}finally{background.close()}
  const unrelated=await mount({view:'deals',query:'&deal_id=17&notification_id=unrelated&contacts_tenant='+tenant});try{await reauthorize(unrelated,f=>{f.profile.member.tenant_id=tenantB});assert.equal(new URL(unrelated.w.location.href).searchParams.get('deal_id'),'17');assert.equal(new URL(unrelated.w.location.href).searchParams.get('notification_id'),'unrelated');assert.equal(directoryReads(unrelated).length,0)}finally{unrelated.close()}
 }
 console.log('PASS CRM01 selected-object intent: new native/Kommo URLs and history are tenant-bound; A→B collisions cannot rebind, foreign/malformed/history links deny before reads, unrelated routes and old legacy semantics remain intact');
 {
  const b=await controllerOnly({success:true,member:{tenant_id:tenant,telegram_id:11,role:'owner',active:true,permissions:{'not-a-grant':false}},capabilities:{modules:{customers:true}}});try{assert.equal(b.calls.length,1);assert.match(b.d.getElementById('customersList').textContent,/No contacts yet/);assert.match(b.d.getElementById('customerCount').textContent,/Found: 0/);assert.deepEqual(b.errors,[]);}finally{b.close()}
 }
 console.log('PASS CRM01 isolated controller tolerates a non-list legacy permission value without inferring grants or waiving global module errors');
 {
  const base={success:true,member:{tenant_id:tenant,telegram_id:11,role:'owner',active:true,permissions:[]},capabilities:{modules:{customers:true}}};
  for(const integrations of [{},[],null,[null,'unrelated',42,{provider:'waba',status:'connected'}],{waba:{status:'connected'}},{kommo:{status:'connected',account_id:'100',metadata:{account_id:'100'}}}]){
   const b=await controllerOnly({...base,integrations});try{assert.equal(b.calls.length,1);assert.match(b.d.getElementById('customersList').textContent,/No contacts yet/);assert.deepEqual(b.errors,[])}finally{b.close()}
  }
  for(const shape of ['array','provider-map']){
   const metadata=(account,status)=>shape==='array'?[null,{provider:'kommo',status,account_id:account,metadata:{account_id:account}}]:{kommo:{status,account_id:account,metadata:{account_id:account}},waba:{status:'connected'}};
   const b=await controllerOnly({...base,integrations:metadata('100','connected')},{source:'kommo',rows:[{...external(),display_name:'OLD ACCOUNT CACHE'}]});try{
    for(const [account,status,name]of [['200','connected','CURRENT ACCOUNT CACHE'],['200','disconnected','CURRENT DISCONNECTED CACHE']]){
     b.f.holdNextBody=true;b.d.getElementById('customersRefresh').click();await until(()=>b.f.pendingBodies.length===1);const release=b.f.pendingBodies.shift(),before=b.calls.length;
     b.f.rows=[{...external(),key:'kommo:'+account+':501',account_id:account,contact_id:'501',display_name:name}];b.d.dispatchEvent(new b.w.CustomEvent('tenant-profile',{detail:{...base,integrations:metadata(account,status)}}));await settle();
     assert.equal(b.calls.length,before+1,'changed '+shape+' account/connection metadata requires a fresh scoped listing');assert.match(b.d.getElementById('customersList').textContent,new RegExp(name));release();await settle();assert.match(b.d.getElementById('customersList').textContent,new RegExp(name));assert.doesNotMatch(b.d.getElementById('customersList').textContent,/OLD ACCOUNT CACHE/);if(status==='disconnected')assert.doesNotMatch(b.d.getElementById('customersList').textContent,/CURRENT ACCOUNT CACHE/);
    }
    assert.deepEqual(b.errors,[]);
   }finally{b.close()}
  }
 }
 console.log('PASS CRM01 integration shapes: array/map/empty profiles are safe and Kommo account/connection changes discard delayed old listing bodies');
 for(const language of ['ru','az','en']){const b=await mount({language});try{assert.equal(b.d.getElementById('contactsTitle').textContent,{ru:'Контакты',az:'Əlaqələr',en:'Contacts'}[language]);b.d.querySelector('[data-contact-open]').click();await until(()=>modal(b)?.textContent.includes('PRIVATE CONTACT A'));assert.match(modal(b).textContent,/PRIVATE CONTACT A/);assert.equal(writes(b).length,0);assert.deepEqual(b.errors,[])}finally{b.close()}}
 console.log('PASS CRM01 RU/AZ/EN contact service labels preserve customer content');
})().catch(error=>{console.error(error.stack||error);process.exitCode=1});

async function testTikTokSecondPage(){
 const b=await mount();
 try{
  const shell=b.d.createElement('section'),panel=b.d.createElement('div');
  shell.append(panel);b.d.body.append(shell);
  b.w.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-deal-dialogue.js'),'utf8'));
  b.w.tenantOperator={hasRight:()=>true};
  const cursor={revision:'test-revision',at:'2026-12-05T12:10:00Z',id:'thread-100'};
  const route=id=>({provider:'tiktok',lead_id:0,channel_id:'test-source',conversation_id:'thread-'+id,
                    customer_name:'TikTok '+id,channel_name:'TikTok'});
  const calls=[];
  const dialogue=b.w.tenantDealDialogue.mount({panel,chat:b.d.createElement('div'),modal:shell,
   member:{tenant_id:tenant,telegram_id:11},current:()=>true,openExternal:()=>{},
   loadRelated:async(_signal,before)=>{
    calls.push(before);
    return before?{dialogs:[route(100),route(101),route(102)],next_page:null}:
     {dialogs:Array.from({length:100},(_,index)=>route(index+1)),next_page:cursor};
   }});
  await until(()=>panel.querySelectorAll('.deal-dialogue-choice').length===100);
  assert.equal(calls.length,1);
  panel.querySelector('[data-related-next-page]').click();
  await until(()=>panel.querySelectorAll('.deal-dialogue-choice').length===102);
  assert.deepEqual(calls[1],cursor);
  assert.equal(panel.querySelector('[data-related-next-page]'),null);
  dialogue.dispose();
 }finally{b.close()}
}
testTikTokSecondPage().catch(error=>{console.error(error);process.exitCode=1});
