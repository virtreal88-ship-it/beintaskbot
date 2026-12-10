/* Simulated DOM/network: no writes to actual customers or Telegram. */
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict'),path=require('node:path');
const elements=new Map(),events={};
class Element {
  constructor(id='') {this.id=id;this.value='';this.style={};this.disabled=false;this.hidden=false;this.scrollHeight=160;this.dataset={};this.listeners={};const names=new Set();this.classList={add:n=>names.add(n),remove:n=>names.delete(n),contains:n=>names.has(n),toggle:(n,on)=>on ? names.add(n) : names.delete(n)};if(id)elements.set(id,this);}
  set innerHTML(html) {this.html=html;for(const match of html.matchAll(/id="([^"]+)"/g))if(!elements.has(match[1]))new Element(match[1]);if(this.id==='hotService')this.value=(html.match(/<option value="([^"]+)"/) || [,''])[1];}
  get innerHTML() {return this.html || '';}
  append(...items) {for(const item of items)if(item.id)elements.set(item.id,item);}
  addEventListener(type,listener) {this.listeners[type]=listener;}
  reset() {for(const id of ['hotClient','hotPhone','hotAddress','hotDescription'])elements.get(id).value='';elements.get('hotPriority').value='normal';}
  click() {return this.onclick?.();}
}
const ids=['view-hot_orders','hotOrderCount','hotOrderCreate','hotOrderRefresh','hotOrderNotice','hotOrderList','hotOrderPrev','hotOrderNext','hotOrderPage'];
ids.forEach(id=>new Element(id));const nav=new Element();
const document={getElementById:id=>elements.get(id),querySelector:()=>nav,head:new Element(),body:new Element(),createElement:()=>new Element(),addEventListener:(event,listener)=>events[event]=listener};
const $=id=>elements.get(id),session=new Map(),requests=[],posts=[];
function me(tenant='company-a',enabled=true) {return {success:true,member:{tenant_id:tenant,telegram_id:20,role:'owner',active:true,permissions:['hot_orders']},capabilities:{modules:{hot_orders:enabled},hot_orders:{can_create:enabled,can_claim:false,services:[{id:'repair',name:'Təmir'}]}}};}
const row=(tenant,client='Client')=>({id:'aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa',tenant_id:tenant,client_name:client,description:'<script>unsafe</script>',service_id:'repair',service_name:'Təmir',status:'open',created_at:'2026-10-08T12:00:00Z',actions:{claim:false,cancel:true,release:false,delete:true}});
const reply=(body,status=200)=>({ok:status===200,status,json:async()=>body});
let current=me(),postFails=true,deferred=null,uuid=0,removed=false,confirmed=true;
async function fetch(url,options={}) {
  requests.push(url);
  if(url.endsWith('/me'))return reply(current);
  if(options.body) {const body=JSON.parse(options.body);posts.push(body);if(body.action==='delete'){removed=true;return reply({success:true,order:{id:body.order_id,deleted:true}});}return reply(postFails ? {success:false,error:'Network problem'} : {success:true,order:row(current.member.tenant_id)},postFails ? 503 : 200);}
  if(deferred) {const wait=deferred;deferred=null;return wait;}
  return reply({success:true,orders:removed?[]:[row(current.member.tenant_id,'<Client>')],total:removed?0:75});
}
const context={window:{tenantI18n:{language:'ru'}},document,fetch,Date,JSON,URLSearchParams,confirm:()=>confirmed,crypto:{randomUUID:()=>`bbbbbbbb-bbbb-4bbb-bbbb-${String(++uuid).padStart(12,'0')}`},sessionStorage:{getItem:key=>session.get(key)||null,setItem:(key,value)=>session.set(key,value),removeItem:key=>session.delete(key)}};
const source=fs.readFileSync(path.join(__dirname,'../docs/tenant-hot-orders.js'),'utf8');vm.runInNewContext(source,context);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await flush();assert.equal($('hotOrderCreate').hidden,false);
  await nav.listeners.click();
  assert.ok($('hotOrderList').innerHTML.includes('&lt;Client&gt;'));
  assert.ok($('hotOrderList').innerHTML.includes('&lt;script&gt;unsafe&lt;/script&gt;'));
  assert.ok(!$('hotOrderList').innerHTML.includes('data-hot-action="claim"'));
  assert.equal($('hotOrderNext').disabled,false);await $('hotOrderNext').click();
  assert.ok(requests.at(-1).endsWith('offset=50'));
  await $('hotOrderCreate').click();$('hotClient').value='Client';$('hotDescription').value='Printer repair';
  await $('hotOrderForm').onsubmit({preventDefault(){}});
  assert.equal(posts.length,1);assert.equal(session.size,1);assert.equal($('hotDescription').disabled,true);
  assert.equal($('hotSubmit').textContent,'Eyni sorğunu yoxla');
  assert.equal(posts[0].expected_tenant_id,'company-a');assert.equal(posts[0].expected_user_id,20);
  postFails=false;await $('hotOrderForm').onsubmit({preventDefault(){}});
  assert.deepEqual(posts[0],posts[1]);assert.equal(session.size,0);assert.equal($('hotOrderModal').classList.contains('show'),false);
  assert.equal($('hotOrderModal').onclick,undefined,'Backdrop cannot discard the form');
  let resolveOld;deferred=new Promise(resolve=>resolveOld=resolve);
  const oldLoad=$('hotOrderRefresh').click();await flush();
  current=me('company-b');$('view-hot_orders').classList.add('active');events['tenant-profile']({detail:current});await flush();
  resolveOld(reply({success:true,orders:[row('company-a','OLD SECRET')],total:999}));await oldLoad;
  assert.ok(!$('hotOrderList').innerHTML.includes('OLD SECRET'));assert.equal($('hotOrderCount').textContent,'75 sifariş');
  assert.match($('hotOrderList').innerHTML,/data-hot-action="delete"[^>]*>Удалить</);
  const removal=new Element();removal.dataset={hotAction:'delete',hotId:row('company-b').id};
  const gesture={target:{closest:()=>removal}};
  confirmed=false;await $('hotOrderList').onclick(gesture);assert.equal(posts.length,2);
  confirmed=true;await Promise.all([$('hotOrderList').onclick(gesture),$('hotOrderList').onclick(gesture)]);
  assert.equal(posts.length,3);assert.equal(posts.at(-1).action,'delete');assert.equal(posts.at(-1).expected_tenant_id,'company-b');
  assert.equal($('hotOrderCount').textContent,'0 sifariş');assert.ok(!$('hotOrderList').innerHTML.includes('data-hot-action="delete"'));
  events['tenant-profile']({detail:me('company-b',false)});
  assert.equal($('hotOrderCreate').hidden,true);assert.equal($('hotOrderList').innerHTML,'');
  const unconfigured=me('company-c');
  unconfigured.capabilities.hot_orders.services=[{id:'old',name:'Inactive',active:false}];
  events['tenant-profile']({detail:unconfigured});
  await $('hotOrderCreate').click();
  assert.equal($('hotService').disabled,true);
  assert.match($('hotService').innerHTML,/Нет активных услуг/);
  assert.equal($('hotSubmit').disabled,true);
  assert.equal($('hotServiceHelp').hidden,false);
  assert.equal($('hotServiceSettings').hidden,false);
  await $('hotOrderForm').onsubmit({preventDefault(){}});
  assert.equal(posts.length,3,'Empty catalog must never dispatch a create request');
  events['tenant-profile']({detail:{...unconfigured,member:{...unconfigured.member,role:'admin'}}});
  await $('hotOrderCreate').click();
  assert.equal($('hotServiceSettings').hidden,true);
  assert.match($('hotServiceHint').textContent,/Попросите владельца/);
  events['tenant-profile']({detail:me('company-c')});
  await $('hotOrderCreate').click();
  assert.equal($('hotService').disabled,false);
  assert.equal($('hotSubmit').disabled,false);
  assert.equal($('hotServiceHelp').hidden,true);
  assert.ok(source.includes('max-height:calc(100dvh - 32px)'));assert.ok(source.includes('position:sticky;bottom:-22px'));
  const app=fs.readFileSync(path.join(__dirname,'../docs/tenant-app.html'),'utf8');
  assert.match(app,/state\.view=\[[^\]]*'hot_orders'/);assert.ok(app.includes('/assets/tenant-hot-orders.js'));
  console.log('PASS: tenant hot-order UI escapes text, follows server actions, paginates, retries exact requests and rejects old-company responses.');
})().catch(error=>{console.error(error);process.exitCode=1;});
