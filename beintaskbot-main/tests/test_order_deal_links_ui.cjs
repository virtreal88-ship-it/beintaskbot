const assert = require('node:assert/strict');
const fs = require('node:fs');
const {JSDOM} = require('../.support-test-deps/node_modules/jsdom');

const dom = new JSDOM(`<button data-view="hot_orders">Orders</button><div id="card"><div data-deal-tab-actions></div></div>
  <main id="view-hot_orders">${['Count','Create','Refresh','Notice','List','Prev','Next','Page']
    .map(key=>`<button id="hotOrder${key}"></button>`).join('')}</main>`,
  {url:'https://crm.example/app',runScripts:'outside-only'});
const {window} = dom;
const {document} = window;
const field = id=>document.getElementById(id);
const tap = text=>{
  const button=[...document.querySelectorAll('button')].find(x=>x.textContent===text);
  assert.ok(button,text);
  button.click();
};
const deal={source:'native',id:'11111111-1111-4111-8111-111111111111'};
const recent={id:'22222222-2222-4222-8222-222222222222',client_name:'Client',status:'open',has_deal:true};
const existing={id:'33333333-3333-4333-8333-333333333333',client_name:'Existing',status:'completed',
  description:'Old',created_at:'2026-12-01T00:00:00Z'};
const sent=[], linked=[], opened=[];
let failed=true;
window.tenantI18n={language:'ru'};
window.tenantContactsBridge={openEntity:(...args)=>opened.push(args)};
window.fetch=async (url,opts={})=>{
  const target=new URL(url,window.location.href);
  const query=target.searchParams;
  const reply=(body,status=200)=>({status,ok:status===200,json:async()=>({success:status===200,...body})});
  if(target.pathname.endsWith('/me'))return reply({member:{tenant_id:'tenant',telegram_id:11,role:'owner'},
    capabilities:{modules:{hot_orders:true},hot_orders:{can_create:true,services:[{id:'repair',name:'Repair'}]}}});
  if(opts.body){
    const data=JSON.parse(opts.body);sent.push(data);
    if(data.action==='link_deal')linked.push(existing);
    else if(failed){failed=false;return reply({error:'Unknown'},503);}
    else if(!linked.includes(recent))linked.push(recent);
    return reply({order:recent});
  }
  if(query.get('relation')==='deal')return reply({orders:linked,candidates:query.has('search')?[existing]:[],
    can_link:true,can_create:true,budget:'70.00',contact:{id:'attached-client',label:'Client',phone:'+12025550147'}});
  if(query.get('relation')==='order')return reply({deal});
  if(query.get('relation')==='detail')return reply({order:recent,deal,has_deal:true});
  if(!query.has('order_id'))return reply({orders:[],total:0});
  assert.equal(query.get('order_id'),recent.id);
  assert.equal(query.get('expected_user_id'),'11');
  return reply({orders:[recent],total:1});
};
for(const script of ['tenant-hot-order-card.js','tenant-hot-orders.js']){
  window.eval(fs.readFileSync(require.resolve('../docs/'+script),'utf8'));
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await flush();
  window.tenantOrderDealLinks.mount(field('card'),deal,{contact_name:'Client',contact_phone:'+12025550146'},
    ()=>true,()=>true);
  await flush();
  const toolbar=field('card').querySelector('[data-deal-tab-actions]');
  assert.deepEqual([...toolbar.querySelectorAll('button')].map(button=>button.textContent),['Создать заказ','Привязать существующий заказ']);
  assert.equal(toolbar.querySelector('.deal-order-create')?.dataset.compactLabel,'+ Заказ');
  assert.equal(toolbar.querySelector('.deal-order-create')?.getAttribute('aria-label'),'Создать заказ');
  assert.ok(toolbar.querySelector('.deal-order-link'));
  const orderStyles=[...window.document.querySelectorAll('style')].map(style=>style.textContent).join('\n');
  assert.match(orderStyles,/@media\(max-width:899px\)[\s\S]*\.deal-card-tabs\{box-sizing:border-box;flex:1 0 100%;width:100%/);
  assert.match(orderStyles,/\.deal-order-tools>\.deal-order-link\{display:none\}/);
  assert.match(orderStyles,/\.deal-order-create::after\{content:attr\(data-compact-label\)/);
  assert.doesNotMatch(field('card').textContent,/Связанных заказов пока нет/);
  assert.equal(field('card').querySelector('h3'),null);
  tap('Создать заказ');
  const card=field('hotOrderCard');
  assert.match(card.textContent,/Client/);
  assert.equal(card.querySelector('input[type=tel]').value,'+12025550147');
  assert.equal(card.querySelector('input[type=tel]').readOnly,true);
  assert.equal(card.querySelector('[name=order_price]').value,'70.00');
  card.querySelector('[name=description]').value='Synthetic order';
  const submit=()=>field('hotOrderEdit').dispatchEvent(new window.Event('submit',{cancelable:true}));
  submit();await flush();submit();await flush();
  assert.deepEqual(sent[0], sent[1]);
  assert.deepEqual(sent[0].deal,deal);
  assert.equal('phone' in sent[0],false);
  assert.deepEqual(sent[0].customer,{contact_id:'attached-client'});
  tap('Привязать существующий заказ');await flush();
  const select=field('card').querySelector('select');
  assert.equal(select.value,'');
  select.value=existing.id;select.dispatchEvent(new window.Event('change'));
  tap('Связать');await flush();
  assert.deepEqual(sent[2],{expected_tenant_id:'tenant',expected_user_id:11,action:'link_deal',
    order_id:existing.id,deal});
  tap('Открыть заказ · 22222222 · Client · Открыт');await flush();
  tap('Открыть сделку');await flush();
  assert.deepEqual(opened,[['deal',deal.id]]);
  dom.window.close();
})().catch(error=>{dom.window.close();console.error(error);process.exitCode=1;});
