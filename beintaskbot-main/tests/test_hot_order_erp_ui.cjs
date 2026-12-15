const assert=require('node:assert/strict');
const fs=require('node:fs');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const dom=new JSDOM('<section id="view-hot_orders" class="active"><header class="top"></header></section>',
  {runScripts:'outside-only',url:'https://crm.example/app'});
const {window}=dom,{document}=window;
const fields={expected_tenant_id:'tenant-1',expected_user_id:'11'};
const member={tenant_id:fields.expected_tenant_id,telegram_id:fields.expected_user_id,active:true,role:'owner'};
window.tenantI18n={language:'ru'};window.tenantProfileSnapshot={member};
let confirmation=true;window.confirm=()=>confirmation;
const orderId='11111111-1111-4111-8111-111111111111';
const order={id:orderId,status:'open',description:'Synthetic',updated_at:'v1',actions:{}};
let erp={configured:false,requires_warehouse:true,version:0,status:'local',can_edit:true,can_export:false,lines:[]};
let disconnected=false, sendAttempts=0, resolveLater=null;
const calls=[],mutations=[];
const products=[
  {id:'priced',name:'Товар с ценой',price:'9.50',stock_available:'0',active:true},
  {id:'needs-detail',name:'Товар филиала',price:null,stock_available:null,active:true},
  {id:'inactive',name:'Недоступный товар',price:'2.30',active:false}
];
const response=(body,status=200)=>({ok:status<400,status,json:async()=>({success:status<400,...body})});
window.fetch=async(url,options={})=>{
  const u=new URL(url,window.location.href);
  assert.equal(u.pathname,'/api/platform/hot-orders');
  const params=u.searchParams, relation=params.get('relation');
  const data=options.body&&JSON.parse(options.body);
  const identity=data||Object.fromEntries(params);
  for(const [k,v] of Object.entries(fields))assert.equal(identity[k],v);
  calls.push({relation,params:Object.fromEntries(params),action:data?.action});
  if(data){
    assert.equal(data.order_id,orderId);
    mutations.push(data);
    if(data.action==='save_erp_lines'){
      assert.equal(data.expected_version,0);
      assert.deepEqual(data.lines,[{product_id:'needs-detail',product_name:'Товар филиала',quantity:'2.5',price:'4.99'}]);
      assert.equal(data.customer_id,'partner-1');assert.equal(data.customer_name,'ERP клиент');
      assert.equal(data.stock_id,'stock-1');assert.equal(data.stock_name,'ERP склад');
      erp={...erp,version:1,can_export:true,customer_id:data.customer_id,customer_name:data.customer_name,stock_id:data.stock_id,stock_name:data.stock_name,lines:data.lines};
      return response({order:erp});
    }
    assert.equal(data.action,'export_erp_draft');
    assert.equal(data.expected_version,1);
    assert.deepEqual(Object.keys(data).sort(),[...Object.keys(fields),'action','expected_version','order_id'].sort());
    if(++sendAttempts===1){
      erp={...erp,status:'unknown',can_edit:false};throw new TypeError('Synthetic connection interrupted');
    }
    erp={...erp,status:'exported',can_export:false,external_id:'external-1',external_number:'SO-TEST-1'};
    return response({order:erp});
  }
  if(relation==='erp_order'){
    assert.equal(params.get('order_id'),orderId);
    if(disconnected)return response({code:'erp_not_connected',error:'Unavailable'},409);
    return response({erp_order:erp});
  }
  if(relation==='erp_catalog'){
    if(params.has('order_id'))assert.equal(params.get('stock_id'),'stock-1');
    if(resolveLater)return new Promise(resolve=>{resolveLater=()=>resolve(response({products,has_next:false}));});
    return response(params.get('page')==='2'?{products:[{id:'fourth',name:'Товар со второй страницы',price:'3.10'}],has_next:false}:{products,has_next:true});
  }
  if(relation==='erp_product'){
    assert.equal(params.get('product_id'),'needs-detail');
    assert.equal(params.get('stock_id'),'stock-1');
    return response({product:{id:'needs-detail',name:'Товар филиала',price:'4.99',active:true}});
  }
  if(relation==='erp_partners'||relation==='erp_stocks'){
    assert.equal(params.get('order_id'),orderId);
    assert.equal(params.get('page'),'1');
    return response(relation==='erp_partners'?{partners:[{id:'partner-1',name:'ERP клиент'}]}:{stocks:[{id:'stock-2',name:'ERP склад',branch_name:'Первый филиал'},{id:'stock-1',name:'ERP склад',branch_name:'Второй филиал'}]});
  }
  if(relation==='assignees')return response({assignees:[]});
  assert.equal(relation,'detail');
  return response({order,editable:true,has_deal:false});
};
window.eval(fs.readFileSync(require.resolve('../docs/tenant-hot-order-card.js'),'utf8'));
const flush=()=>new Promise(resolve=>setImmediate(resolve));
const control=(label)=>[...document.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===label||b.textContent===label);
function press(label){const el=control(label);assert.ok(el,label);el.click();return el;}
const erpUi=()=>document.querySelector('.order-erp-products');
function edit(label,value){
  const input=[...document.querySelectorAll('input')].find(el=>el.getAttribute('aria-label')===label);
  assert.ok(input,label);input.value=value;input.dispatchEvent(new window.Event('input',{bubbles:true}));
}
(async()=>{
  await window.tenantHotOrderCard.open(orderId,{fields,member,current:()=>true,changed:()=>{}});
  assert.equal(calls.some(x=>x.relation?.startsWith('erp_')),false,'ordinary order opens without ERP calls');
  disconnected=true;
  press('Товары');await flush();
  assert.match(erpUi().textContent,/Подключите BeinSystems ERP/);
  assert.equal(erpUi().querySelector('a').getAttribute('href'),'/app?view=integrations');
  assert(!calls.some(x=>['erp_catalog','erp_partners','erp_stocks'].includes(x.relation)));
  disconnected=false;erp.configured=true;
  press('Повторить');await flush();
  assert.match(erpUi().textContent,/Выберите склад, чтобы показать цены/);
  assert(!calls.some(x=>x.relation==='erp_catalog'));
  press('Выбрать · Склад ERP');await flush();
  assert(control('ERP склад · Первый филиал'));
  press('ERP склад · Второй филиал');await flush();
  assert.match(erpUi().textContent,/Свободный остаток: 0/);
  assert.doesNotMatch(erpUi().textContent,/Свободный остаток: null/);
  assert(control('Добавить · Недоступный товар').disabled);
  assert(!calls.some(x=>x.relation==='erp_product'));
  press('Ещё');await flush();assert.match(erpUi().textContent,/со второй страницы/);
  press('Добавить · Товар филиала');await flush();
  assert(calls.some(x=>x.relation==='erp_product'),'missing branch price resolves only on user selection');
  edit('Количество · Товар филиала','0');assert(control('Сохранить позиции').disabled);
  edit('Количество · Товар филиала','2,5');
  press('Выбрать · Клиент ERP');await flush();press('ERP клиент');
  press('Данные заказа');press('Товары');
  assert.equal(document.querySelector('[aria-label="Количество · Товар филиала"]').value,'2,5');
  assert(control('Передать в ERP').disabled);
  confirmation=false;press('Закрыть');assert(erpUi(),'dirty lines are not silently discarded');
  press('Сохранить позиции');await flush();
  assert.match(erpUi().textContent,/Позиции сохранены/);
  press('Передать в ERP');await flush();assert.equal(sendAttempts,0,'requires explicit confirmation');
  confirmation=true;press('Передать в ERP');await flush();
  assert.match(erpUi().textContent,/ERP ещё не подтвердил результат/);
  press('Проверить отправку');await flush();
  assert.match(erpUi().textContent,/Черновик ERP: SO-TEST-1/);
  assert(erpUi().querySelector('[aria-label="Количество · Товар филиала"]').disabled);
  assert.equal(sendAttempts,2);
  assert.deepEqual(mutations[1],mutations[2],'the retry sends precisely the original local export command');
  press('Закрыть');
  erp={...erp,status:'unknown',connection_matches:false};
  await window.tenantHotOrderCard.open(orderId,{fields,member,current:()=>true,changed:()=>{}});
  press('Товары');await flush();
  assert.match(erpUi().textContent,/Сверьте черновик в прежней ERP/);
  assert(control('Проверить отправку').hidden,'an uncertain export cannot switch ERP connections');
  press('Закрыть');
  erp={...erp,status:'rejected',can_edit:true};
  await window.tenantHotOrderCard.open(orderId,{fields,member,current:()=>true,changed:()=>{}});
  press('Товары');await flush();
  assert.match(erpUi().textContent,/Выберите товар, контрагента и склад заново/);
  assert.equal(erpUi().querySelector('[aria-label="Количество · Товар филиала"]'),null,'new connection must not reuse order lines');
  assert(control('Сохранить позиции').disabled);
  press('Закрыть');press('Каталог BeinSystems ERP');await flush();
  assert.match(erpUi().textContent,/Товар с ценой/);
  assert(!erpUi().querySelector('[aria-label^="Добавить"]'));
  assert.equal(mutations.length,3,'standalone catalogue is read-only');
  press('Закрыть');
  resolveLater=true;press('Каталог BeinSystems ERP');
  document.dispatchEvent(new window.CustomEvent('tenant-auth-invalid'));
  resolveLater();await flush();assert.equal(erpUi(),null,'old session cannot repaint a response after logout');
  assert(!control('Каталог BeinSystems ERP'),'logout removes the old catalogue launcher');
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>dom.window.close());
