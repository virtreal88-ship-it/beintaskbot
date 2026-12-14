/* Simulated DOM/network: no writes to actual customers or Telegram. */
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const dom=new JSDOM(`<button data-view="hot_orders"></button><main id="view-hot_orders">${
  ['Count','Create','Refresh','Notice','List','Prev','Next','Page'].map(name=>`<button id="hotOrder${name}"></button>`).join('')
}</main>`,{url:'https://crm.example/app',runScripts:'outside-only'});
const {window}=dom,{document}=window,$=id=>document.getElementById(id);
const nav=document.querySelector('[data-view="hot_orders"]'), form=()=>document.querySelector('#hotOrderEdit');
const input=name=>form().elements.namedItem(name), save=()=>document.querySelector('[data-crm-header-save]');
const submit=()=>form().onsubmit({preventDefault(){}});
const requests=[],posts=[];
function me(tenant='company-a',enabled=true) {return {success:true,member:{tenant_id:tenant,telegram_id:20,role:'owner',active:true,permissions:['hot_orders']},capabilities:{modules:{hot_orders:enabled},hot_orders:{can_create:enabled,can_claim:false,services:[{id:'repair',name:'Təmir'}]}}};}
const row=(tenant,client='Client')=>({id:'aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa',tenant_id:tenant,client_name:client,responsible_id:'20',responsible_name:'Assigned employee',description:'<script>unsafe</script>',service_id:'repair',service_name:'Təmir',status:'open',created_at:'2026-10-08T12:00:00Z',actions:{claim:false,cancel:true,release:false,delete:true}});
const reply=(body,status=200)=>({ok:status===200,status,json:async()=>body});
let current=me(),postFails=true,deferred=null,uuid=0,removed=false,confirmed=true;
async function fetch(url,options={}) {
  requests.push(url);
  if(url.endsWith('/me'))return reply(current);
  if(options.body) {const body=JSON.parse(options.body);posts.push(body);if(body.action==='delete'){removed=true;return reply({success:true,order:{id:body.order_id,deleted:true}});}return reply(postFails ? {success:false,error:'Network problem'} : {success:true,order:row(current.member.tenant_id)},postFails ? 503 : 200);}
  if(new URL(url,window.location.href).searchParams.get('relation')==='detail')return reply({
    success:true,order:row(current.member.tenant_id),editable:true,has_deal:false
  });
  if(deferred) {const wait=deferred;deferred=null;return wait;}
  return reply({success:true,orders:removed?[]:[row(current.member.tenant_id,'<Client>')],total:removed?0:75,open_count:removed?0:61});
}
window.tenantI18n={language:'ru'};window.fetch=fetch;window.confirm=()=>confirmed;
for(const script of ['tenant-hot-order-card.js','tenant-hot-orders.js']){
  window.eval(fs.readFileSync(path.join(__dirname,'../docs',script),'utf8'));
}
const apply=detail=>document.dispatchEvent(new window.CustomEvent('tenant-profile',{detail}));
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await flush();assert.equal($('hotOrderCreate').hidden,false);
  nav.click();await flush();
  assert.equal($('hotOrderList').querySelector('.hot-order-title').textContent,'<Client>');
  assert.ok(!$('hotOrderList').textContent.includes('unsafe'));
  assert.equal(nav.querySelector('.hot-order-nav-count').textContent,'61');
  assert.equal($('hotOrderList').querySelector('.hot-actions:last-child .hot-assignee').textContent,'Ответственный · Assigned employee');
  assert.ok(!$('hotOrderList').innerHTML.includes('data-hot-action="claim"'));
  assert.equal($('hotOrderNext').disabled,false);await $('hotOrderNext').onclick();
  assert.equal(new URL(requests.at(-1),window.location.href).searchParams.get('offset'),'50');
  $('hotOrderCreate').click();input('description').value='Printer repair';
  assert.equal(document.querySelector('#hotOrderModal'),null);
  await submit();
  assert.equal(posts.length,1);assert.equal(window.sessionStorage.length,1);assert.equal(input('description').disabled,true);
  assert.deepEqual(posts[0].customer,{});assert.equal(posts[0].client_name,'');
  assert.equal(save().textContent,'Проверить сохранение');
  assert.equal(posts[0].expected_tenant_id,'company-a');assert.equal(posts[0].expected_user_id,20);
  $('hotOrderCard').querySelector('[data-crm-header-close]').click();$('hotOrderCreate').click();
  assert.equal(input('description').value,'Printer repair');
  postFails=false;await submit();
  assert.deepEqual(posts[0],posts[1]);assert.equal(window.sessionStorage.length,0);assert.equal($('hotOrderCard'),null);
  let resolveOld;deferred=new Promise(resolve=>resolveOld=resolve);
  const oldLoad=$('hotOrderRefresh').onclick();await flush();
  current=me('company-b');$('view-hot_orders').classList.add('active');apply(current);await flush();
  resolveOld(reply({success:true,orders:[row('company-a','OLD SECRET')],total:999}));await oldLoad;
  assert.ok(!$('hotOrderList').innerHTML.includes('OLD SECRET'));assert.equal($('hotOrderCount').textContent,'75 sifariş');
  assert.equal($('hotOrderList').querySelector('[data-hot-action=delete],[data-hot-action=cancel]'),null);
  $('hotOrderList').querySelector('.hot-order-title').click();await flush();
  assert.equal(input('description').value,'<script>unsafe</script>');
  const removal=[...$('hotOrderCard').querySelectorAll('details button')].find(item=>item.textContent==='Удалить');
  assert.ok(removal);
  confirmed=false;removal.click();await flush();assert.equal(posts.length,2);
  confirmed=true;removal.click();removal.click();await flush();
  assert.equal(posts.length,3);assert.equal(posts.at(-1).action,'delete');assert.equal(posts.at(-1).expected_tenant_id,'company-b');
  assert.equal(nav.querySelector('.hot-order-nav-count').hidden,true);
  assert.equal($('hotOrderCount').textContent,'0 sifariş');assert.ok(!$('hotOrderList').innerHTML.includes('data-hot-action="delete"'));
  apply(me('company-b',false));
  assert.equal($('hotOrderCreate').hidden,true);assert.equal($('hotOrderList').innerHTML,'');
  const unconfigured=me('company-c');
  unconfigured.capabilities.hot_orders.services=[{id:'old',name:'Inactive',active:false}];
  apply(unconfigured);$('hotOrderCreate').click();
  assert.equal(input('service_id').disabled,true);
  assert.match(input('service_id').textContent,/Нет активных услуг/);
  assert.equal(save().disabled,true);
  assert.match(form().textContent,/Добавьте активную услугу/);
  assert.equal(form().querySelector('a').textContent,'Открыть настройки компании');
  await submit();assert.equal(posts.length,3,'Empty catalog must never dispatch a create request');
  apply({...unconfigured,member:{...unconfigured.member,role:'admin'}});$('hotOrderCreate').click();
  assert.equal(form().querySelector('a'),null);
  assert.match(form().textContent,/Попросите владельца/);
  apply(me('company-c'));$('hotOrderCreate').click();
  assert.equal(input('service_id').disabled,false);
  assert.equal(save().disabled,false);
  assert.doesNotMatch(form().textContent,/Нет активных услуг/);
  await flush();
  const app=fs.readFileSync(path.join(__dirname,'../docs/tenant-app.html'),'utf8');
  assert.match(app,/state\.view=\[[^\]]*'hot_orders'/);assert.ok(app.includes('/assets/tenant-hot-orders.js'));
  console.log('PASS: tenant hot-order UI escapes text, follows server actions, paginates, retries exact requests and rejects old-company responses.');
})().finally(()=>dom.window.close()).catch(error=>{console.error(error);process.exitCode=1;});
