
const assert=require('node:assert/strict'),fs=require('node:fs');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function main(){
 const dom=new JSDOM(fs.readFileSync('docs/tenant-app.html','utf8'),{url:'https://fixture.test/app',runScripts:'outside-only'}),w=dom.window,d=w.document;
 try{
  d.documentElement.lang='ru';w.tenantI18n={language:'ru'};
  w.eval(fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8'));
  const identity={expected_tenant_id:'fixture',expected_user_id:'11'};
  w.tenantTaskFlow={identity:()=>identity,capture:()=>({}),current:()=>true,read:async()=>({source:'kommo',tasks:[],sources:[]}),api:async()=>({notes:[],events:[]})};
  const contact={id:'10000000-0000-4000-8000-000000000888',display_name:'Known buyer',phone:'+994501000000'};
  let people={revision:'a'.repeat(64),contact:null,can_link_contact:true,can_assign_responsible:true,responsible_id:null},alerts=0,fail=false;
  w.tenantCrmSaveFeedback={saved:()=>alerts++};
  const calls=[];
  const api=async(url,opt={})=>{
   if(opt.method==='PUT'){
    const data=JSON.parse(opt.body);calls.push(data);assert.equal(data.expected_people_revision,people.revision);
    assert.equal(new URL(url,w.location.origin).searchParams.get('expected_user_id'),'11');
    if(fail)throw Error('rejected');
    const {field,id}=data.offline_person;
    people={...people,revision:String.fromCharCode(97+calls.length).repeat(64),...(field==='contact_id'?{contact:id?contact:null}:{responsible_id:id})};
    return {offline_people:people};
   }
   if(url.includes('options=1'))return {members:[{telegram_id:11,display_name:'New assignee'}]};
   if(url.includes('/contacts/'+contact.id))return {data:contact};
   if(url.includes('/contacts?'))return {data:[contact]};
   return {};
  };
  const modal=d.querySelector('#dealModal'),host=d.querySelector('#modalContent');
  function open(){
   modal.classList.add('show');host.innerHTML='<div class="chat-placeholder"><div id="chatRows"></div><textarea id="chatText"></textarea></div>';
   w.tenantKommoDealCard.mount({host,deal:{name:'Fixture',kommo_lead_id:7,pipeline_id:20,status_id:21,responsible_name:'Imported',
      stage_name:'Saved',native_placement_revision:'f'.repeat(64),raw:{updated_at:100},offline_people:people},api,isCurrent:()=>true,
      offlinePlacement:{read:async()=>[],current:()=>true}});
  }
  open();await delay(30);
  let select=host.querySelector('[data-deal-assignee] select');assert.equal(select.disabled,false);
  select.value='11';select.dispatchEvent(new w.Event('change'));await delay(30);
  assert.equal(people.responsible_id,'11');assert.equal(alerts,1);
  let input=host.querySelector('[data-deal-entity-link=customer] input');input.focus();await delay(310);
  let option=host.querySelector('[data-deal-entity-link=customer] button[role=option]');assert.ok(option);option.click();await delay(40);
  assert.equal(people.contact.id,contact.id);assert.equal(alerts,2);
  open();await delay(30);
  assert.equal(host.querySelector('[data-deal-assignee] select').value,'11');
  assert.match(host.querySelector('[data-deal-entity-link=customer] button.deal-entity-linked').textContent,/Known buyer/);
  host.querySelector('[data-deal-entity-link=customer] button.deal-detach-link').click();await delay(30);assert.equal(people.contact,null);
  assert.equal(alerts,3);assert.equal(people.responsible_id,'11');
  select=host.querySelector('[data-deal-assignee] select');fail=true;select.value='';select.dispatchEvent(new w.Event('change'));await delay(30);
  assert.equal(select.value,'11');assert.equal(alerts,3);
  // An unplaced but authorized historical deal exposes only the contact
  // editor. The CRM plus remains wired to the existing permission-aware form.
  fail=false;people={...people,can_assign_responsible:false};
  let formOpened=0;
  w.tenantContactsDirectory={mountCreatePicker:(search,opts)=>{
   const create=d.createElement('button');create.type='button';create.dataset.fixtureCreate='';
   create.onclick=()=>{assert(opts.isCurrent());formOpened++;opts.onSaved(contact);};
   search.parentElement.append(create);
  }};
  open();await delay(30);
  assert.equal(host.querySelector('[data-deal-assignee] select'),null);
  host.querySelector('[data-fixture-create]').click();await delay(30);
  assert.equal(formOpened,1);
  assert.equal(people.contact.id,contact.id);
  console.log('PASS offline placed assignment, unplaced contact-only, CRM create callback, readback, unlink and failure rollback');
 }finally{w.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1});

