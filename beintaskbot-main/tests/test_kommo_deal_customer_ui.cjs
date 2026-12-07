/* Local Kommo customer editor: editable opens, viewer denied, stale save fenced. */
const {JSDOM,VirtualConsole}=require('jsdom');
const fs=require('node:fs'),assert=require('node:assert/strict');
const vc=new VirtualConsole();vc.on('jsdomError',e=>{if(!String(e.type).includes('css'))throw e;});
const dom=new JSDOM('<body><div id="dealModal" class="modal show"><div class="modal-card"><div class="modal-head"><h2 id="modalTitle"></h2><button class="close">x</button></div><div id="modalContent"><div class="chat-placeholder"></div></div></div></div></body>',{url:'https://fixture.test/app',runScripts:'outside-only',pretendToBeVisual:true,virtualConsole:vc});
const w=dom.window,d=w.document,host=d.getElementById('modalContent'),tick=()=>new Promise(r=>setTimeout(r,30));
w.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
w.tenantI18n={language:'en'};
w.tenantTaskFlow={capture:()=>({}),identity:()=>({expected_tenant_id:'synthetic-company',expected_user_id:'7'}),sourceActions:()=>({view:false})};
w.eval(fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8'));
const active=()=>true;
const base={kommo_lead_id:'42',name:'Synthetic deal',contact_name:'Provider name',contact_phone:'+994501234567',customer_revision:'a'.repeat(64)};
const calls=[];
let finish;
const api=(path,opt)=>{
  if(!path.includes('/deals/customer?'))return Promise.resolve({catalog:[]});
  calls.push({path,method:opt.method,body:JSON.parse(opt.body)});
  return new Promise(resolve=>{finish=resolve;});
};
(async()=>{
  w.tenantKommoDealCard.mount({host,deal:{...base,can_edit_customer:false},api,isCurrent:active,editCustomer:true});
  assert.equal(d.querySelector('[data-deal-customer-form]'),null);
  assert.equal(d.querySelector('[data-deal-customer-edit]'),null);
  assert(d.body.textContent.includes('Provider name'));
  w.tenantKommoDealCard.mount({host,deal:{...base,can_edit_customer:true},api,isCurrent:active,editCustomer:true});
  let form=d.querySelector('[data-deal-customer-form]');
  let [name,phone]=form.querySelectorAll('input');
  assert.equal(d.activeElement,name);
  assert.equal(d.querySelector('[data-deal-pane=data]').getAttribute('aria-selected'),'true');
  name.value='CRM <literal>';phone.value='+994509999999';
  form.dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
  assert.equal(calls.length,1);
  assert.equal(calls[0].method,'PUT');
  assert(calls[0].path.includes('expected_tenant_id=synthetic-company&expected_user_id=7'));
  assert.deepEqual(calls[0].body,{lead_id:'42',contact_name:'CRM <literal>',contact_phone:'+994509999999',expected_customer_revision:'a'.repeat(64)});
  finish({customer:{contact_name:'CRM <literal>',contact_phone:'+994509999999',customer_revision:'b'.repeat(64),customer_local_fields:['name','phone']}});
  await tick();
  assert(d.body.textContent.includes('CRM <literal>'));
  assert(d.body.textContent.includes('+994509999999'));
  d.querySelector('[data-deal-customer-edit]').click();
  d.querySelector('[data-deal-customer-form]').dispatchEvent(new w.Event('submit',{bubbles:true,cancelable:true}));
  assert.equal(calls[1].body.expected_customer_revision,'b'.repeat(64));
  w.tenantKommoDealCard.mount({host,deal:{...base,can_edit_customer:false},api,isCurrent:active});
  finish({customer:{contact_name:'Late prior card',contact_phone:'',customer_revision:'c'.repeat(64),customer_local_fields:[]}});
  await tick();
  assert(!d.body.textContent.includes('Late prior card'));
  console.log('PASS Kommo deal customer editor, session intent and stale response');
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>dom.window.close());

