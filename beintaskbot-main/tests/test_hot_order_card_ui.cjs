const assert=require('node:assert/strict');
const fs=require('node:fs');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');

const dom=new JSDOM('<main></main>',{runScripts:'outside-only',url:'https://crm.example/app'});
const {window}=dom, {document}=window;
const apiPath='/api/platform/hot-orders';
const deal={source:'native',id:'deal-id',label:'Deal',budget:'56.70'};
const customer={id:'contact-id',label:'Client',phone:'+994501234567'};
const company={id:'company-id',label:'Company'};
const original={id:'order-id',updated_at:'v1',price:'20.00',reward_amount:'2.00',description:'Before',priority:'normal',status:'open',actions:{complete:true,claim:true}};
let order={...original}, kommo=false, historyDenied=false, duplicateKommo=false, matchContactPhone=false;
const member={tenant_id:'company',telegram_id:'staff'};
const options={fields:{expected_tenant_id:'company',expected_user_id:'staff'},member,current:()=>true,changed:()=>{}};
const submitted=[], navigation=[];
window.tenantDealDialogue={mount({loadRelated}){void loadRelated().then(result=>navigation.push(...result.dialogs.map(row=>row.conversation_id)));return {dispose(){}};}};
window.tenantI18n={language:'ru'};
window.confirm=()=>true;
window.tenantAppNavigate=view=>navigation.push(view);
window.tenantOperator={openDialog:route=>navigation.push(route.conversation_id)};
window.fetch=async(url,opts={})=>{
  const path=new URL(url,window.location.href);
  let payload={};
  if(path.pathname===apiPath && opts.body){
    const command=JSON.parse(opts.body);submitted.push(command);
    order={...order,...command,updated_at:'v2',...(command.action==='claim'?{status:'claimed',actions:{complete:true,cancel:true}}:{}),
      ...(command.action==='cancel'?{status:'cancelled',actions:{}}:{})};
    payload={order};
  } else if(path.searchParams.get('relation')==='kommo_history'){
    assert.equal(path.searchParams.get('order_id'),order.id);
    assert.equal(path.searchParams.get('deal_id'),'1234');
    assert.equal(path.searchParams.get('expected_tenant_id'),member.tenant_id);
    if(historyDenied)return {ok:false,status:403,json:async()=>({success:false})};
    payload={source:'cache',archive_key:'a'.repeat(64),archive_channel:'Old Kommo',
      messages:[{channel:'Old Kommo',direction:'incoming',external_id:'archive-message',body:'Saved Kommo history'}]};
  } else if(path.searchParams.get('relation')==='customer_dialogs'&&kommo){
    payload={dialogs:[{provider:'connect',lead_id:42,channel_id:'channel',conversation_id:'12025550123@s.whatsapp.net',customer_name:'WhatsApp client'}]};
  } else if(path.searchParams.get('relation')==='assignees'){
    payload={assignees:[{id:'17',label:'Executor'}]};
  } else if(path.pathname===apiPath) {
    payload={order:matchContactPhone?{...order,phone:'+12025550123'}:order,deal:kommo?{source:'kommo',id:'1234',label:'Kommo deal'}:deal,
      contact:customer,company,editable:order.status==='open',has_deal:true};
  } else if(path.pathname.endsWith('/for-deal')){
    assert.equal(path.searchParams.get('deal_id'),kommo?'1234':deal.id);
    const chat={provider:'connect',lead_id:42,channel_id:'channel',conversation_id:kommo?'12025550123@s.whatsapp.net':'chat',
      channel_name:'Support channel',customer_name:kommo?'12025550123':'WhatsApp client'};
    payload={result:{offline_read_only:kommo,dialogs:[chat,...(!kommo||duplicateKommo?
      [{provider:'kommo',lead_id:kommo?'1234':'3',channel_id:'',conversation_id:''}]:[])]}};
  }
  return {ok:true,json:async()=>({success:true,...payload})};
};
window.eval(fs.readFileSync(require.resolve('../docs/tenant-hot-order-card.js'),'utf8'));
const click=text=>{
  const button=[...document.querySelectorAll('button')].find(b=>b.textContent===text);
  assert.ok(button,text);button.click();return button;
};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  const card=window.tenantHotOrderCard;
  const create=card.createFields({fields:{},current:()=>true,initial:{deal,price:deal.budget,contact:customer,company}});
  assert.equal(create.read().price,'56.70');
  assert.deepEqual({...create.read().customer},{contact_id:customer.id,company_id:company.id});
  const cardStyles=[...document.querySelectorAll('style')].map(style=>style.textContent).join('\n');
  assert.match(cardStyles,/@media\(max-width:560px\)[\s\S]*grid-template-columns:repeat\(2,minmax\(0,1fr\)\);gap:7px/);
  assert.match(cardStyles,/\.order-relation>button:not\(\.order-link\)\{width:100%;min-height:42px/);
  assert.match(cardStyles,/@media\(max-width:639px\)[\s\S]*#hotOrderCard #hotOrderTabs:not\(\[hidden\]\)\{display:grid;grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/);
  await card.open(order.id,options);
  assert.deepEqual([...document.querySelectorAll('[role=tab]')].map(b=>b.textContent),['Данные заказа','Диалог','Товары']);
  assert.equal(document.querySelector('[aria-label=Приоритет]'),null);
  const state=()=>document.querySelector('.task-card-heading select');
  assert.deepEqual([...state().options].map(o=>o.textContent),['Открыт']);
  assert.equal(document.querySelector('[data-order-claim]').disabled,false);
  assert.equal(document.querySelector('[name=due_date]').labels[0].textContent,'Дата исполнения');
  await flush();
  const price=document.querySelector('[name=order_price]');
  assert.equal(price.value,'20.00');
  assert.equal(document.querySelector('.order-tabbar .order-reward').textContent,'Вознаграждение 2 ₼');
  assert.ok(document.querySelector('[data-crm-header-save]').disabled);
  assert.ok(!document.getElementById('hotOrderCard').textContent.includes('Редактировать'));
  price.value='35,90';price.dispatchEvent(new window.Event('input',{bubbles:true}));
  click('Товары');click('Данные заказа');
  const phone=document.querySelector('input[type=tel]');
  assert.equal(phone.value,customer.phone);assert.equal(phone.readOnly,true);
  assert.equal(phone.closest('.task-detail-field'),document.querySelector('.task-detail-fields').children[2]);
  assert.equal(document.querySelector('[name=service_id]'),null);
  document.querySelector('[name=due_date]').value='2026-12-31';
  document.querySelector('[name=responsible_id]').value='17';
  document.dispatchEvent(new window.Event('tenant-crm-reauthorized'));await flush();
  assert.equal(document.querySelector('[name=due_date]').value,'2026-12-31');
  assert.equal(document.querySelector('[name=order_price]').value,'35,90');
  document.querySelector('#hotOrderCard form').dispatchEvent(new window.Event('submit',{cancelable:true}));
  await flush();
  assert.equal(submitted[0].price,'35.90');assert.equal(submitted[0].due_date,'2026-12-31');
  assert.equal('phone' in submitted[0],false);assert.equal('priority' in submitted[0],false);
  assert.equal(submitted[0].responsible_id,'17');
  click('Взять в работу');await flush();
  assert.equal(submitted[1].action,'claim');
  assert.deepEqual([...state().options].map(o=>o.textContent),['В работе','Отменён']);
  assert.equal(document.querySelector('[data-order-claim]'),null);
  assert.equal(submitted[0].expected_updated_at,original.updated_at);
  assert.ok(!('customer' in submitted[0]));
  let completed;
  document.addEventListener('tenant-hot-order-command',event=>{completed=event.detail;});
  click('Выполнено');assert.equal(completed.action,'complete');assert.equal(completed.row.id,order.id);
  click('Диалог');await flush();
  assert.deepEqual(navigation,['chat','']);
  click('Данные заказа');
  state().value='cancel';state().dispatchEvent(new window.Event('change'));await flush();
  assert.equal(submitted.length,2,'Status selection does not write before Save');
  const save=document.querySelector('[data-crm-header-save]');
  assert.equal(save.hidden,false);
  assert.equal(save.disabled,false);
  document.querySelector('#hotOrderEdit').dispatchEvent(new window.Event('submit',{cancelable:true}));await flush();
  assert.equal(submitted.at(-1).action,'cancel');
  assert.equal(state().options[0].textContent,'Отменён');

  kommo=true;
  let opened;
  window.tenantOperator={hasRight:()=>true,mountConversation(body,route){
    opened=route;body.textContent='WhatsApp history';return {open:async()=>true,dispose(){}};
  }};
  window.eval(fs.readFileSync(require.resolve('../docs/tenant-deal-dialogue.js'),'utf8'));
  const cards=()=>[...document.querySelectorAll('.deal-linked-dialog-choices button')];
  async function reopen(){
    await card.open(order.id,options);click('Диалог');await flush();
  }
  await reopen();
  assert.equal(cards().length,2,'One exact Kommo chat and one WhatsApp route');
  assert.match(document.querySelector('[data-order-dialog-pane]').textContent,/Saved Kommo history/);
  assert.equal(document.querySelector('[data-order-dialog-pane] textarea'),null);
  cards().find(item=>item.textContent.includes('Support channel')).click();await flush();
  assert.equal(opened.conversation_id,'12025550123@s.whatsapp.net');
  assert.equal(cards().find(item=>item.textContent.includes('Support channel')).querySelector('strong').textContent,'+12025550123');
  matchContactPhone=true;
  await reopen();
  const contactRoute=cards().find(item=>item.textContent.includes('Support channel'));
  assert.equal(contactRoute.querySelector('strong').textContent,customer.label);
  assert.match(contactRoute.textContent,/Support channel.*\+12025550123/);

  historyDenied=true;
  await reopen();
  assert.equal(cards().length,1);
  assert.doesNotMatch(document.querySelector('[data-order-dialog-pane]').textContent,/Saved Kommo history/);

  historyDenied=false;duplicateKommo=true;
  await reopen();
  assert.equal(cards().length,2,'A projected exact Kommo route suppresses the fallback');
})().finally(()=>dom.window.close()).catch(error=>{console.error(error);process.exitCode=1;});
