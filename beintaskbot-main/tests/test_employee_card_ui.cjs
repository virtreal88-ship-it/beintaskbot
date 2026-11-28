const assert=require('node:assert/strict');
const {mount,serverRow,version,tenant,settle,until,writes,reads,edit,input,create,submit,reauthorize}=require('./employee_card_fixture.cjs');
const shown=b=>b.d.getElementById('staffMemberModal').classList.contains('show');
const error=b=>b.d.getElementById('staffSaveError')?.textContent||'';
const fieldError=(form,key)=>form.querySelector(`[data-field-error="${key}"]`)?.textContent||'';
const label=form=>[...form.querySelectorAll('input[name],select[name]')].map(node=>[node.name,node.closest('label')?.childNodes[0].textContent]);
(async()=>{
 {
  const b=await mount({row:{active:false}});try{
   const form=edit(b),shared=['first_name','last_name','login','email','phone','avatar_url','account_status'];
   assert.equal(form.querySelector('option[value=owner]'),null,'editing another role never offers ownership');
   for(const key of shared){assert.equal(form.elements.namedItem(key).readOnly,true,key);assert.match(form.elements.namedItem(key).closest('label').textContent,/Shared account|global account/i)}
   assert.equal(form.elements.namedItem('phone').value,'+994501234567');assert.match(form.textContent,/\+994507654321/);assert.equal(form.elements.namedItem('active').checked,false);assert.equal(form.elements.namedItem('account_status').value,'Active');assert.match(form.textContent,/not a login|not change login/);assert.equal(form.querySelector('[type=password]'),null);assert.equal(form.querySelector('a[href="/auth/password/change"]'),null);assert.doesNotMatch(form.textContent,/Effective permissions under server policy/);assert.match(form.textContent,/legacy:retained/);
   const editLabels=label(form);b.d.querySelector('[data-staff-close]').click();const fresh=create(b),createLabels=label(fresh);assert.deepEqual(createLabels.filter(([key])=>editLabels.some(([other])=>other===key)).sort(([a],[b])=>a.localeCompare(b)),[...editLabels].sort(([a],[b])=>a.localeCompare(b)),'common fields retain identical names and labels across tab layout');assert.equal(fresh.elements.namedItem('display_name').readOnly,true);assert.equal(fresh.elements.namedItem('display_name').value,'Synthetic Employee');assert.equal(fresh.elements.namedItem('active').disabled,true);assert.equal(writes(b).length,0);assert.deepEqual(b.errors,[]);
  }finally{b.close()}
 }
 console.log('PASS EMP01 actual app: all identity fields, separate account/company status, phone/login/WhatsApp explanations, common create/edit field names and labels and no writes on open');
 {
  const b=await mount();try{
   let form=create(b);b.f.writeResult={status:409,data:{success:false,code:'member_duplicate',error:'Synthetic duplicate',fields:{login:'duplicate',email:'duplicate'}}};submit(b,form);await settle();assert.match(fieldError(form,'login'),/already/);assert.match(fieldError(form,'email'),/already/);assert.equal(form.elements.namedItem('password').value,'Controlled-test-credential-1!');assert.equal(form.elements.namedItem('first_name').value,'Synthetic');assert.equal(form.querySelector('[type=submit]').disabled,false);assert.equal(writes(b)[0].body.action,'provision_member_account');assert.equal(writes(b)[0].body.expected_tenant_id,tenant);assert.equal(writes(b)[0].body.expected_user_id,11);assert.equal('display_name'in writes(b)[0].body,false);assert.equal('avatar_url'in writes(b)[0].body,false);
   b.f.confirmResult=false;b.d.querySelector('[data-staff-cancel]').click();assert.equal(shown(b),true);assert.notEqual(form.elements.namedItem('password').value,'');b.f.confirmResult=true;b.d.querySelector('[data-staff-cancel]').click();assert.equal(shown(b),false);assert.equal(form.elements.namedItem('password').value,'');assert.equal(form.elements.namedItem('confirm_password').value,'');assert.equal(writes(b).length,1);
   form=create(b);b.f.writeResult={status:400,data:{success:false,code:'member_card_invalid',fields:{phone:'invalid'}}};submit(b,form);await settle();assert.match(fieldError(form,'phone'),/Check/);assert.notEqual(form.elements.namedItem('password').value,'');
   b.f.writeResult={status:200,data:{success:true,applied:{telegram_id:55,card_version:'created-version',created:true}}};b.f.afterWriteMembers=[serverRow({telegram_id:55,display_name:'Synthetic Employee',first_name:'Synthetic',last_name:'Employee',login:'synthetic.employee',email:'new@example.test',phone:'+994509999999',whatsapp_numbers:[]})];submit(b,form);await settle();assert.equal(shown(b),false);assert.equal(form.elements.namedItem('password').value,'');assert.equal(form.elements.namedItem('confirm_password').value,'');assert.match(b.d.getElementById('staffSaveStatus').textContent,/Employee created/);const reopened=edit(b,'profile',55);assert.equal(reopened.elements.namedItem('first_name').value,'Synthetic');assert.equal(reopened.elements.namedItem('login').value,'synthetic.employee');assert.equal(reopened.querySelector('[type=password]'),null);
  }finally{b.close()}
 }
 console.log('PASS EMP01 strict creation, per-field duplicate/validation errors retain input and password; explicit cancel/verified success wipe only current secret; reopen uses saved fields');
 {
  const b=await mount({row:{active:false}});try{
   const form=edit(b);input(b,form,'display_name','Local company alias');b.f.afterWriteMembers=[serverRow({active:false,display_name:'Local company alias',card_version:'next-version'})];submit(b,form);await settle();assert.deepEqual(writes(b)[0].body,{action:'update_member_card',expected_tenant_id:tenant,expected_user_id:11,telegram_id:22,expected_version:version,changes:{display_name:'Local company alias'}});assert.equal(b.f.members[0].active,false);const reopened=edit(b);assert.equal(reopened.elements.namedItem('display_name').value,'Local company alias');assert.equal(reopened.elements.namedItem('first_name').value,'Aysel');assert.equal(reopened.elements.namedItem('active').checked,false);
   input(b,reopened,'active',true);submit(b,reopened);await settle();assert.deepEqual(writes(b)[1].body.changes,{active:true});assert.equal(writes(b)[1].body.expected_version,'next-version');
  }finally{b.close()}
  for(const reason of ['self_membership_protected','owner_protected','protected_member']){const b=await mount({row:{editable_fields:['whatsapp_numbers'],read_only_reasons:{display_name:reason,role:reason,permissions:reason,active:reason}}});try{const form=edit(b);assert.equal(form.elements.namedItem('display_name').readOnly,true);assert.equal(form.elements.namedItem('role').disabled,true);assert.equal(form.elements.namedItem('active').disabled,true);assert([...form.querySelectorAll('[data-permission]')].every(input=>input.disabled));assert.match(form.textContent,/own access|owner|protected employee/);submit(b,form);await settle();assert.equal(writes(b).length,0)}finally{b.close()}}
  const own=await mount({role:'owner'});try{own.f.members=[serverRow({telegram_id:11,role:'owner',password_change_available:true,editable_fields:['display_name','whatsapp_numbers'],read_only_reasons:{role:'owner_protected',permissions:'owner_protected',active:'owner_protected'}})];await own.w.tenantReloadProfile();await settle();own.d.querySelector('[data-staff-tab=members]').click();await settle();const form=edit(own,'profile',11);assert.equal(form.elements.namedItem('role').disabled,true);assert.equal(form.elements.namedItem('active').disabled,true);assert.equal(form.querySelector('a[href="/auth/password/change"]').textContent,'Change my password');assert.equal(form.querySelector('[type=password]'),null);assert.equal(writes(own).length,0)}finally{own.close()}
  for(const flag of [false,undefined]){const self=await mount({role:'owner'});try{self.f.members=[serverRow({telegram_id:11,password_change_available:flag})];self.d.querySelector('[data-staff-tab=members]').click();await settle();const form=edit(self,'profile',11);assert.equal(form.querySelector('a[href=\"/auth/password/change\"]'),null,'login/accountstatus alone cannot prove password route availability');assert.match(form.textContent,/not managed exclusively/i);assert.equal(writes(self).length,0)}finally{self.close()}}
  const b2=await mount({row:{card_version:null,editable_fields:['display_name']}});try{const form=edit(b2);assert.equal(form.elements.namedItem('display_name').readOnly,true);submit(b2,form);await settle();assert.equal(writes(b2).length,0)}finally{b2.close()}
 }
 console.log('PASS EMP01 exact opaque version/local-only changes, inactive save stays inactive, explicit status transition and server-owned protected/self/owner restrictions fail closed');

 {
  const b=await mount({role:'owner'});try{
   const form=edit(b),remove=form.querySelector('[data-staff-remove-member]');
   assert.equal(remove.textContent,'Remove from company');
   input(b,form,'display_name','Unsaved employee name');
   let confirmation='',accepted=false;
   b.w.confirm=message=>{confirmation=message;return accepted};
   remove.click();
   assert.match(confirmation,/PRIVATE EMPLOYEE A/);
   assert.match(confirmation,/Unsaved changes to this card will be discarded/);
   assert.equal(writes(b).length,0);
   assert.equal(form.elements.namedItem('display_name').value,'Unsaved employee name');

   accepted=true;
   b.f.holdWrite=true;
   b.f.afterWriteMembers=[serverRow({active:false,card_version:'deactivated-version'})];
   remove.click();
   assert.equal(remove.disabled,true);
   remove.click();
   assert.equal(writes(b).length,1);
   assert.deepEqual(writes(b)[0].body,{
    action:'update_member_card',expected_tenant_id:tenant,expected_user_id:11,
    telegram_id:22,expected_version:version,changes:{active:false}
   });
   b.f.pendingWrites.shift()();
   await until(()=>!shown(b));
   assert.match(b.d.getElementById('staffContent').textContent,/Inactive/);
   const inactive=edit(b);
   assert.equal(inactive.querySelector('[data-staff-remove-member]'),null);
   assert.equal(inactive.elements.namedItem('active').disabled,false);
   assert.deepEqual(b.errors,[]);
  }finally{b.close()}
  for(const row of [{active:false},{editable_fields:['display_name']},{card_version:null}]){
   const b=await mount({row});try{
    assert.equal(edit(b).querySelector('[data-staff-remove-member]'),null);
   }finally{b.close()}
  }
 }
 console.log('PASS employee removal confirms and sends only the versioned company deactivation, prevents repeats, and respects server editability');

 for(const language of ['ru','az','en'])for(const scope of ['hidden','visible']){
  const hidden=scope==='hidden',permissions=hidden?['tasks','finance','legacy:retained']:['support'];
  const b=await mount({language,row:{permissions,explicit_permissions:permissions,editable_fields:hidden?['active','whatsapp_numbers']:['permissions','active','whatsapp_numbers'],read_only_reasons:{display_name:'permission_scope',role:'permission_scope',...(hidden?{permissions:'permission_scope'}:{})}}});try{
   const form=edit(b);assert.equal(form.elements.namedItem('display_name').readOnly,true);assert.equal(form.elements.namedItem('role').disabled,true);assert([...form.querySelectorAll('[data-permission]')].every(input=>input.disabled===hidden));assert.equal(form.elements.namedItem('active').disabled,false,'an explicitly allowed deactivation remains available');assert.match(form.textContent,{ru:/Сохранённые права сотрудника выходят за ваши полномочия/,az:/Əməkdaşın saxlanılan hüquqları sizin səlahiyyətlərinizdən kənardadır/,en:/retained permissions exceed your authority/}[language]);
   if(hidden){assert.match(form.textContent,/finance/);assert.match(form.textContent,/legacy:retained/)}
   submit(b,form);await settle();assert.equal(writes(b).length,0,'readonly alias/role and unchanged permissions cannot invent a write');
   if(hidden)b.d.querySelector('[data-staff-close]').click();
   else{
    const support=form.querySelector('[data-permission][value=support]');assert.equal(support.checked,true);support.checked=false;support.dispatchEvent(new b.w.Event('change',{bubbles:true}));
    b.f.afterWriteMembers=[serverRow({permissions:[],explicit_permissions:[],effective_permissions:[],legacy_permissions:[],card_version:'permission-reduced-version'})];submit(b,form);await settle();
    assert.deepEqual(writes(b)[0].body,{action:'update_member_card',expected_tenant_id:tenant,expected_user_id:11,telegram_id:22,expected_version:version,changes:{permissions:[]}},'explicit visible-right reduction sends no alias, role or active side effect');
    const reopened=edit(b);assert.equal(reopened.querySelector('[data-permission][value=support]').checked,false);assert.equal(reopened.elements.namedItem('display_name').value,'PRIVATE EMPLOYEE A');assert.equal(reopened.elements.namedItem('active').checked,true);b.d.querySelector('[data-staff-close]').click();
   }
   const numbers=edit(b,'numbers');assert.equal(numbers.querySelector('[data-number]').readOnly,false,'separately allowed WhatsApp action remains available');assert.equal(writes(b).length,hidden?0:1);
  }finally{b.close()}
 }
 console.log('PASS EMP01 permission_scope RU/AZ/EN: hidden grants preserve readonly controls; visible grants allow explicit permission-only reduction, with alias/status unchanged and allowed deactivation/WhatsApp retained');
 {
  const b=await mount();try{
   let form=edit(b);const support=form.querySelector('[data-permission][value=support]');support.checked=true;support.dispatchEvent(new b.w.Event('change',{bubbles:true}));submit(b,form);await settle();assert.deepEqual(writes(b)[0].body.changes.permissions,['support','tasks','legacy:retained']);
   form=edit(b,'numbers');form.querySelector('[data-number]').value='+994508888888';b.f.writeResult={status:409,data:{success:false,code:'member_duplicate',fields:{whatsapp_numbers:'duplicate'}}};submit(b,form);await settle();assert.match(fieldError(form,'whatsapp_numbers'),/already/);assert.equal(form.querySelector('[data-number]').value,'+994508888888');assert.equal(b.f.alerts.length,0);assert.deepEqual(writes(b)[1].body.changes,{whatsapp_numbers:[{phone:'+994508888888',recognition_enabled:true}]});assert.equal(writes(b)[1].body.action,'update_member_card');assert.equal(writes(b)[1].body.expected_version,version);assert.equal(writes(b)[1].body.expected_tenant_id,tenant);
  }finally{b.close()}
 }
 console.log('PASS EMP01 explicit and retained permissions survive save; WhatsApp uses the same versioned command, separate purpose and inline collision errors');
 {
  const b=await mount();try{
   let form=edit(b);input(b,form,'display_name','My unsaved alias');b.f.writeResult={status:409,data:{success:false,code:'member_card_conflict',fields:{expected_version:'version_conflict'}}};const oldReads=reads(b).length;submit(b,form);await settle();assert.equal(form.elements.namedItem('display_name').value,'My unsaved alias');assert.equal(form.querySelector('[type=submit]').disabled,true);assert.equal(reads(b).length,oldReads,'conflict never silently refreshes token');submit(b,form);await settle();assert.equal(writes(b).length,1);b.f.confirmResult=false;b.d.getElementById('staffReviewLatest').click();await settle();assert.equal(reads(b).length,oldReads);b.f.confirmResult=true;b.f.readFailure={status:503,code:'Synthetic unavailable'};b.d.getElementById('staffReviewLatest').click();await settle();assert.equal(form.elements.namedItem('display_name').value,'My unsaved alias');assert.match(error(b),/retained/);b.f.readFailure=null;b.f.members=[serverRow({display_name:'Other editor saved',card_version:'new-exact-version'})];b.d.getElementById('staffReviewLatest').click();await settle();form=b.d.getElementById('staffEditForm');assert.equal(form.elements.namedItem('display_name').value,'Other editor saved');assert.equal(writes(b).length,1);input(b,form,'display_name','Reviewed local alias');b.f.writeResult={status:200,data:{success:true,applied:{telegram_id:22,card_version:'after-reviewed-save'}}};submit(b,form);await settle();assert.equal(writes(b)[1].body.expected_version,'new-exact-version');
  }finally{b.close()}
 }
 console.log('PASS EMP01 409 keeps draft and old version, blocks repeat write; explicit fresh read/discard/review is required before a new versioned save');
 for(const status of [503,403]){const b=await mount();try{const form=create(b);b.f.writeResult={status:200,data:{success:true,applied:{telegram_id:55,card_version:'receipt-only-version',created:true}}};b.f.readFailure={status,code:'Synthetic readback denied'};submit(b,form);await settle();assert.equal(writes(b).length,1);assert.equal(form.elements.namedItem('password').value,'');assert.match(b.d.getElementById('staffSaveStatus').textContent,/created|confirmed/);if(shown(b)){assert.equal(form.querySelector('[type=submit]').disabled,true);submit(b,form);await settle();assert.equal(writes(b).length,1)}assert(b.d.getElementById('staffLoadError'));}finally{b.close()}}
 for(const outcome of ['bad-receipt','transport','malformed-json','server-error']){const b=await mount();try{const form=edit(b);input(b,form,'display_name','Uncertain draft');if(outcome==='transport')b.f.transportError=true;else if(outcome==='malformed-json')b.f.writeResult={status:200,raw:'{'};else if(outcome==='server-error')b.f.writeResult={status:500,data:{success:false,error:'Synthetic server failure'}};else b.f.writeResult={status:200,data:{success:true,applied:{telegram_id:99,card_version:'wrong-target'}}};submit(b,form);await settle();assert.match(error(b),/may have completed/);assert.equal(form.querySelector('[type=submit]').disabled,true);assert.equal(form.elements.namedItem('display_name').value,'Uncertain draft');submit(b,form);await settle();assert.equal(writes(b).length,1);}finally{b.close()}}
 console.log('PASS EMP01 applied receipt is distinct from GET failure; lost/mismatched confirmation preserves draft and blocks duplicate write');
 for(const kind of ['profile','numbers','create'])for(const boundary of ['tenant','same-modal']){
  const b=await mount();try{
   const old=kind==='create'?create(b):edit(b,kind);if(kind==='profile')input(b,old,'display_name','Old A alias');if(kind==='numbers')old.querySelector('[data-number]').value='+994507777777';if(kind==='create')b.f.writeResult={status:200,data:{success:true,applied:{telegram_id:55,card_version:'created-version',created:true}}};b.f.holdReadAfterWrite=true;submit(b,old);await until(()=>b.f.pendingMembers.length===1);const release=b.f.pendingMembers.shift();b.f.holdReadAfterWrite=false;
   if(boundary==='tenant')await reauthorize(b,f=>{f.profile.member.tenant_id='10000000-0000-4000-8000-000000000102';f.members=[serverRow({tenant_id:f.profile.member.tenant_id,telegram_id:44,display_name:'PRIVATE TENANT B'})]});else b.d.querySelector('[data-staff-close]').click();
   const fresh=create(b),secret=fresh.elements.namedItem('password'),name=fresh.elements.namedItem('first_name');input(b,fresh,'first_name','New draft untouched');const confirms=b.f.confirmations;name.focus();release();await settle();assert.equal(shown(b),true);assert.equal(fresh.isConnected,true);assert.equal(name.value,'New draft untouched');assert.equal(secret.value,'Controlled-test-credential-1!');assert.equal(fresh.querySelector('[type=submit]').disabled,false);assert.equal(b.f.confirmations,confirms);assert.equal(b.d.activeElement,name);assert.equal(writes(b).length,1);
  }finally{b.close()}
 }
 console.log('PASS EMP01 #473 P1 across profile/WhatsApp/create: old save/readback cannot clear a new tenant or same-company draft, secret, focus or dirty state');
 for(const kind of ['profile','numbers','create']){
  const b=await mount();try{const old=kind==='create'?create(b):edit(b,kind);if(kind==='profile')input(b,old,'display_name','Old saved alias');if(kind==='create')b.f.writeResult={status:200,data:{success:true,applied:{telegram_id:55,card_version:'created-version',created:true}}};b.f.readFailure={status:403,code:'Synthetic old denied read'};b.f.holdReadAfterWrite=true;submit(b,old);await until(()=>b.f.pendingMembers.length===1);const release=b.f.pendingMembers.shift();b.f.holdReadAfterWrite=false;b.d.querySelector('[data-staff-close]').click();const fresh=create(b);input(b,fresh,'first_name','New form retained');const secret=fresh.elements.namedItem('password');secret.focus();const confirmations=b.f.confirmations;release();await settle();assert.equal(shown(b),true,'an old denied read owns only its original modal generation');assert.equal(fresh.isConnected,true);assert.equal(fresh.elements.namedItem('first_name').value,'New form retained');assert.equal(secret.value,'Controlled-test-credential-1!');assert.equal(b.d.activeElement,secret);assert.equal(b.f.confirmations,confirmations);assert.equal(fresh.querySelector('[type=submit]').disabled,false);assert.equal(writes(b).length,1);}finally{b.close()}
 }
 console.log('PASS EMP01 independent-review regression: late post-save GET 403 cannot clear a newer same-company form or its password/focus');
 for(const outcome of ['authorized','revoked','invalid','unavailable']){
  const b=await mount();try{
   const old=edit(b);input(b,old,'display_name','Old saved alias');b.f.readFailure={status:403,code:'Synthetic denied old read'};b.f.holdReadAfterWrite=true;submit(b,old);await until(()=>b.f.pendingMembers.length===1);const release=b.f.pendingMembers.shift();b.f.holdReadAfterWrite=false;b.d.querySelector('[data-staff-close]').click();const fresh=create(b);input(b,fresh,'first_name','Curtained draft');const secret=fresh.elements.namedItem('password');secret.focus();
   const meBefore=b.f.calls.filter(call=>call.path==='/api/platform/me').length;
   if(outcome==='invalid')b.f.meFailure=401;else if(outcome==='unavailable')b.f.meFailure=503;else{b.f.holdMe=true;if(outcome==='revoked')b.f.profile.capabilities.can_manage_employees=false}
   release();await settle();assert.equal(b.d.getElementById('companyEmployeesNav').hidden,true,'a denied read conceals entry until fresh current proof');assert.equal(b.d.getElementById('staffMemberModal').style.display,'none');assert(b.d.getElementById('staffMemberModal').hasAttribute('inert')||outcome==='invalid');assert(b.f.calls.filter(call=>call.path==='/api/platform/me').length>meBefore,'the proof must reach HTTP instead of reusing the coordinator profile cache');
   submit(b,fresh);await settle();assert.equal(writes(b).length,1,'concealed drafts cannot submit');
   if(outcome==='authorized'||outcome==='revoked'){assert.equal(b.f.pendingMe.length,1);assert.equal(fresh.isConnected,true);assert.equal(secret.value,'Controlled-test-credential-1!');b.f.holdMe=false;b.f.pendingMe.shift()();await settle()}
   if(outcome==='authorized'){assert.equal(fresh.isConnected,true);assert.equal(fresh.elements.namedItem('first_name').value,'Curtained draft');assert.equal(secret.value,'Controlled-test-credential-1!');assert.equal(b.d.getElementById('staffMemberModal').style.display,'');assert.equal(b.d.getElementById('staffMemberModal').hasAttribute('inert'),false);assert.equal(b.d.getElementById('companyEmployeesNav').hidden,false);assert.equal(b.d.activeElement,secret)}
   if(outcome==='revoked'||outcome==='invalid'){assert.equal(b.d.getElementById('staffModalBody').textContent,'');assert.equal(secret.value,'');assert.equal(shown(b),false);assert.equal(b.d.getElementById('staffManagement').textContent,'')}
   if(outcome==='unavailable'){assert.equal(fresh.isConnected,true);assert.equal(secret.value,'Controlled-test-credential-1!');assert.equal(b.d.getElementById('staffAccessRetry').hidden,false);assert.match(b.d.getElementById('employeesAccessNotice').textContent,/concealed/);b.f.meFailure=null;b.f.readFailure=null;b.d.getElementById('staffAccessRetry').click();await settle();assert.equal(fresh.isConnected,true);assert.equal(secret.value,'Controlled-test-credential-1!');assert.equal(b.d.getElementById('staffMemberModal').style.display,'');assert.equal(b.d.getElementById('staffAccessRetry').hidden,true)}
   assert.equal(writes(b).length,1);assert.deepEqual(b.errors,[]);
  }finally{b.close()}
 }
 console.log('PASS EMP01 denied old read requires fresh uncached /me: pending conceals/inerts, current authority restores exact draft, revoke/401 clears, uncertainty stays blocked with explicit retry');
 for(const language of ['ru','az','en']){const b=await mount({language});try{const form=edit(b);assert.equal(form.elements.namedItem('first_name').value,'Aysel');assert.equal(form.elements.namedItem('login').value,'aysel.test');assert.match(form.textContent,{ru:/Имя в этой компании/,az:/Bu şirkətdə göstərilən ad/,en:/Name in this company/}[language]);input(b,form,'display_name','Employee typed content');const readCount=reads(b).length;b.w.tenantI18n.setLanguage(language==='en'?'ru':'en');await settle();assert.equal(form.elements.namedItem('display_name').value,'Employee typed content');assert.equal(reads(b).length,readCount);assert.equal(writes(b).length,0);const first=b.d.querySelector('[data-staff-close]'),last=form.querySelector('[type=submit]');last.focus();b.d.dispatchEvent(new b.w.KeyboardEvent('keydown',{key:'Tab',bubbles:true,cancelable:true}));assert.equal(b.d.activeElement,first);first.focus();b.d.dispatchEvent(new b.w.KeyboardEvent('keydown',{key:'Tab',shiftKey:true,bubbles:true,cancelable:true}));assert.equal(b.d.activeElement,last);assert.deepEqual(b.errors,[]);}finally{b.close()}}
 console.log('PASS EMP01 RU/AZ/EN service labels, unchanged employee content on locale change, no implicit writes/reads and modal keyboard focus trap');
})().catch(error=>{console.error(error.stack||error);process.exitCode=1});
