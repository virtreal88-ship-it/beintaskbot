const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const read=name=>fs.readFileSync(path.join(__dirname,'../docs',name),'utf8');
const settle=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 const dealTemplate=read('tenant-app.html').split('async function openDeal(id,')[1].split('const profileCopy=')[0];
 assert(!dealTemplate.includes('<div class="meta">'),'Info does not repeat client, phone, stage or internal ID');
 assert(!dealTemplate.includes('data-duplicate-search'),'duplicate search removed');
 const dom=new JSDOM(read('tenant-app.html'),{url:'https://fixture.test/app?view=deals&lang=ru',runScripts:'outside-only'}),w=dom.window,d=w.document,calls=[],errors=[];
 try{
 w.addEventListener('error',e=>errors.push(e.error));w.alert=()=>{};w.confirm=()=>false;
 const profile={success:true,member:{tenant_id:'fixture',telegram_id:11,role:'manager',active:true,permissions:['deals','support','dialogs']},capabilities:{modules:{deals:true,support:true,dialogs:true}}};
 w.fetch=async(url,options={})=>{calls.push({url:String(url),method:options.method||'GET'});return {ok:true,json:async()=>String(url).includes('/me')?profile:{success:true,result:{tickets:[],members:[],channels:[],unresolved_count:0},items:[]}};};
 for(const name of ['tenant-operator-i18n.js','tenant-kommo-deal-card.js','tenant-deal-completion.js','tenant-support-inbox.js'])w.eval(read(name));
 d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));
 const host=d.getElementById('modalContent');
 function open(withInfo=true){
 d.getElementById('dealModal').classList.add('show');host.innerHTML='<div class="meta">Deal fields</div><div class="chat-placeholder"><div id="chatRows"></div><div><textarea id="chatText"></textarea></div></div>';
 if(!withInfo)d.querySelectorAll('[data-deal-header-extra]').forEach(node=>{if(!node.classList.contains('deal-chat-identity'))node.remove();});
 if(withInfo)w.tenantKommoDealCard.mount({host,deal:{kommo_lead_id:7,contact_name:'Client',phone:'+994000'},api:async()=>({notes:[]}),isCurrent:()=>true});
 d.dispatchEvent(new w.CustomEvent('tenant-chat-open',{detail:{lead_id:7,channel_id:'channel',conversation_id:'conversation'}}));
 }
 open();await settle();
 const info=d.getElementById('dealInfoPanel'),support=host.querySelector('[data-feed-mode=case]'),complete=[...host.querySelectorAll('button')].find(b=>b.textContent==='Sövdələşməni tamamla'),chat=d.querySelector('[data-deal-pane=dialog]'),data=d.querySelector('[data-deal-pane=data]');
 assert.equal(complete,undefined);assert(support&&!support.hidden);assert.equal(support.textContent,'Обращение');assert.equal(d.getElementById('supportCreateFromChat'),null);assert.equal(info.hidden,true);assert.equal(host.querySelector(':scope > button'),null);
 support.click();
 assert.equal(support.getAttribute('aria-pressed'),'true');
 assert.equal(support.closest('form').querySelector('textarea').getAttribute('aria-label'),'Описание обращения');
 const input=d.getElementById('chatText');input.value='Unsent draft';data.click();assert.equal(info.hidden,false);assert.equal(d.querySelector('.deal-linked-dialog').hidden,true);
 chat.click();assert.equal(info.hidden,true);assert.equal(input.value,'Unsent draft');assert.equal(d.querySelector('.deal-linked-dialog').hidden,false);assert.equal(calls.filter(c=>c.method!=='GET').length,0,'choosing tabs or opening composer never writes');
 open();assert.equal(host.querySelectorAll('[data-feed-mode=case]').length,1,'reopening does not duplicate the composer');assert.equal(support.isConnected,false);
 open(false);assert.equal(host.querySelector('[data-feed-mode=case]'),null,'no orphan composer without deal layout');
 profile.capabilities={actions:{support:{create:false}},modules:{}};d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));open();const denied=host.querySelector('[data-feed-mode=case]');assert(denied && (denied.hidden || denied.closest('form').hidden));assert.equal([...host.querySelectorAll('button')].some(b=>b.textContent==='Sövdələşməni tamamla'),false,'existing capability gates preserved');
 assert.deepEqual(errors,[]);console.log('PASS deal info and case composer: exact current layout, draft, no writes and capability gates');
 }finally{w.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
