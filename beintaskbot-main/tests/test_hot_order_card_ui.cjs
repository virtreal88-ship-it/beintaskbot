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
let order={...original};
const submitted=[], navigation=[];
window.tenantDealDialogue={mount({loadRelated}){void loadRelated().then(result=>navigation.push(...result.dialogs.map(row=>row.conversation_id)));return {dispose(){}};}};
window.tenantI18n={language:'ru'};
window.tenantAppNavigate=view=>navigation.push(view);
window.tenantOperator={openDialog:route=>navigation.push(route.conversation_id)};
window.fetch=async(url,opts={})=>{
  const path=new URL(url,window.location.href);
  let payload={};
  if(path.pathname===apiPath && opts.body){
    const command=JSON.parse(opts.body);submitted.push(command);
    order={...order,...command,updated_at:'v2',...(command.action==='claim'?{status:'claimed',actions:{complete:true,cancel:true}}:{})};
  } else if(path.searchParams.get('relation')==='assignees'){
    payload={assignees:[{id:'17',label:'Executor'}]};
  } else if(path.pathname===apiPath) {
    payload={order,deal,contact:customer,company,editable:true,has_deal:true};
  } else if(path.pathname.endsWith('/for-deal')){
    assert.equal(path.searchParams.get('deal_id'),deal.id);
    payload={result:{dialogs:[{provider:'connect',channel_id:'channel',conversation_id:'chat',customer_name:'Chat'},{provider:'kommo',lead_id:'3',channel_id:'',conversation_id:''}]}};
  }
  return {ok:true,json:async()=>({success:true,...payload})};
};
window.eval(fs.readFileSync(require.resolve('../docs/tenant-hot-order-card.js'),'utf8'));
const click=text=>{
  const button=[...document.querySelectorAll('button')].find(b=>b.textContent===text);
  assert.ok(button,text);button.click();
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
  await card.open(order.id,{fields:{expected_tenant_id:'company',expected_user_id:'staff'},current:()=>true,changed:()=>{}});
  assert.deepEqual([...document.querySelectorAll('[role=tab]')].map(b=>b.textContent),['Данные заказа','Диалог','Товары']);
  assert.equal(document.querySelector('[aria-label=Приоритет]'),null);
  const state=()=>document.querySelector('.task-card-heading select');
  assert.deepEqual([...state().options].map(o=>o.textContent),['Открыт','Взять в работу']);
  await flush();
  const price=document.querySelector('[name=order_price]');
  assert.equal(price.value,'20.00');
  assert.match(document.getElementById('hotOrderCard').textContent,/Вознаграждение исполнителя2.00 AZN/);
  assert.ok(document.querySelector('[data-crm-header-save]').disabled);
  assert.ok(!document.getElementById('hotOrderCard').textContent.includes('Редактировать'));
  price.value='35,90';price.dispatchEvent(new window.Event('input',{bubbles:true}));
  click('Товары');click('Данные заказа');
  const phone=document.querySelector('input[type=tel]');
  assert.equal(phone.value,customer.phone);assert.equal(phone.readOnly,true);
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
  state().value='claim';state().dispatchEvent(new window.Event('change'));await flush();
  assert.equal(submitted[1].action,'claim');
  assert.deepEqual([...state().options].map(o=>o.textContent),['В работе','Отменить заказ']);
  assert.equal(submitted[0].expected_updated_at,original.updated_at);
  assert.ok(!('customer' in submitted[0]));
  let completed;
  document.addEventListener('tenant-hot-order-command',event=>{completed=event.detail;});
  click('Выполнено');assert.equal(completed.action,'complete');assert.equal(completed.row.id,order.id);
  click('Диалог');await flush();
  assert.deepEqual(navigation,['chat','']);
})().finally(()=>dom.window.close()).catch(error=>{console.error(error);process.exitCode=1;});
