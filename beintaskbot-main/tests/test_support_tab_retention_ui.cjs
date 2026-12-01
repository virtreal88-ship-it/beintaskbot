/* Scripted navigation in the real support controller; no real HTTP calls or writes. */
const assert=require('node:assert/strict'),fs=require('node:fs');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const wait=async()=>{for(let i=0;i<10;i++)await new Promise(resolve=>setImmediate(resolve));};
const ticket={id:'10000000-0000-4000-8000-000000000001',title:'Authorized case',description:'Case description',contact_name:'Fixture',
  status:'waiting',priority:'normal',lead_id:42,channel_id:'channel',conversation_id:'user'};
const profile={member:{tenant_id:'company-a',telegram_id:11,role:'owner',active:true},capabilities:{modules:{support:true}}};
const response=(result,status=200)=>({status,ok:status===200,json:async()=>status===200?{success:true,result}:{success:false,error:'Unavailable'}});
(async()=>{
  const dom=new JSDOM('<section id="view-support" class="active"><div id="operatorSupport"></div></section>',{url:'https://fixture.test/app?view=support',runScripts:'outside-only'});
 try{
  const w=dom.window,d=w.document,counts={list:0,card:0,activity:0,developerRoute:0,writes:0};
  let hold=null, savedMine=false;
  w.tenantProfileSnapshot=profile;w.tenantOperator={hasRight:()=>true};
  w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=function(){};
  w.fetch=async(input,init={})=>{
   if(init.method&&init.method!=='GET')counts.writes++;
   const url=new URL(input,w.location.href);
   if(url.pathname.endsWith('/support-preferences')){if(init.method==='POST')savedMine=JSON.parse(init.body).mine;return response({mine:savedMine});}
   if(url.pathname.endsWith('/developer')){counts.developerRoute++;return response({},404);}
   if(url.pathname.endsWith('/public-link'))return response({});
   if(url.pathname.endsWith('/'+ticket.id)){if(url.searchParams.get('case_activity')==='1'){counts.activity++;return response({ticket,activity:{available:true,events:[],omitted:false},messages:[],attached_media:[],next_before:null});}counts.card++;return response({ticket,messages:[],attached_media:[],next_before:null});}
   if(url.pathname.endsWith('/support-tickets')){
     counts.list++;
     if(hold)return new Promise(resolve=>hold.resolve=resolve);
     return response({tickets:[ticket],members:[],channels:[],next_offset:null});
   }
   return response({},404);
  };
  for(const name of ['tenant-operator-i18n','tenant-support-inbox'])w.eval(fs.readFileSync('docs/'+name+'.js','utf8'));
  await wait();
  let row=d.querySelector('[data-support-id]');assert(row);assert.equal(counts.list,1);
  d.querySelector('#supportMine').click();await wait();assert.equal(savedMine,true);
  profileEventForReset();await wait();assert.equal(d.querySelector('#supportAssignee').value,'me');
  function profileEventForReset(){d.dispatchEvent(new w.CustomEvent('tenant-auth-invalid'));d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));}
  row=d.querySelector('[data-support-id]');counts.list=1;counts.writes=0;
  const move=view=>{d.getElementById('view-support').classList.toggle('active',view==='support');d.dispatchEvent(new w.CustomEvent('tenant-view',{detail:{view}}));};
  const profileEvent=data=>d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:data}));
  move('tasks');move('support');profileEvent({...profile,capabilities:{...profile.capabilities,notification_events:true}});
  await wait();assert.equal(counts.list,1,'ordinary return and cosmetic profile changes do not issue GETs');
  assert.equal(row,d.querySelector('[data-support-id]'),'retains the authorized queue node');
  row.click();await wait();
  const tabs=[...d.querySelectorAll('[role=tab][data-support-tab]')].map(tab=>tab.dataset.supportTab);
  assert.deepEqual(tabs,['overview','dialog','details','company']);assert.equal(d.querySelector('#supportTab-developer'),null);
  assert.equal(d.querySelector('[id^="supportDeveloper"]'),null);assert.equal(d.querySelector('#supportPanel-developer'),null);
  assert.equal(counts.developerRoute,0,'removed developer tab issues no request');
  d.querySelector('#supportTab-details').click();d.querySelector('#supportTab-overview').click();await wait();
  assert.equal(counts.card,0);assert.equal(counts.activity,2);assert.equal(counts.developerRoute,0,'switching remaining tabs uses only the case activity projection');
  hold={};d.querySelector('#supportRefresh').click();await wait();
  assert.equal(row,d.querySelector('[data-support-id]'),'explicit slow refresh preserves the queue');
  const stale=hold;hold=null;
  profileEvent({...profile,member:{...profile.member,active:false}});
  stale.resolve(response({tickets:[ticket],members:[],channels:[],next_offset:null}));await wait();
  assert(!d.querySelector('[data-support-id]'));assert.equal(counts.writes,0);
  console.log('PASS support case navigation: two user tabs, no developer workspace/API, retained queue and auth fencing');
 }finally{dom.window.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
