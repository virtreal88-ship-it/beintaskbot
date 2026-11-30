/* Scripted navigation in the real support controller; no real HTTP calls or writes. */
const assert=require('node:assert/strict'),fs=require('node:fs');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const wait=async()=>{for(let i=0;i<10;i++)await new Promise(resolve=>setImmediate(resolve));};
const ticket={id:'10000000-0000-4000-8000-000000000001',description:'Authorized case',contact_name:'Fixture',
  status:'waiting',priority:'normal',lead_id:42,channel_id:'channel',conversation_id:'user'};
const profile={member:{tenant_id:'company-a',telegram_id:11,role:'owner',active:true},capabilities:{modules:{support:true}},
 developer_directory:{revision:'dir',recipients:[{recipient_key:'developer',customer_name:'Developer'}]}};
const response=(result,status=200)=>({status,ok:status===200,json:async()=>status===200?{success:true,result}:{success:false,error:'Unavailable'}});
(async()=>{
  const dom=new JSDOM('<section id="view-support" class="active"><div id="operatorSupport"></div></section>',{url:'https://fixture.test/app?view=support',runScripts:'outside-only'});
 try{
  const w=dom.window,d=w.document,counts={list:0,card:0,activity:0,developer:0,writes:0},originalDate=w.Date.now;
  let offset=0,hold=null;
  w.Date.now=()=>originalDate()+offset;
  w.tenantProfileSnapshot=profile;w.tenantOperator={hasRight:()=>true};
  w.matchMedia=()=>({matches:false});w.HTMLElement.prototype.scrollIntoView=function(){};
  w.fetch=async(input,init={})=>{
   if(init.method&&init.method!=='GET')counts.writes++;
   const url=new URL(input,w.location.href);
   if(url.pathname.endsWith('/developer')){
     if(url.searchParams.has('watch'))return new Promise(()=>{});
     counts.developer++;assert.equal(url.searchParams.get('recipient_key'),'developer');
     return response({destinations:[{recipient_key:'developer',channel_id:'channel',channel_name:'WhatsApp',conversation_id:'developer'}]});
   }
   if(url.pathname.endsWith('/public-link'))return response({});
    if(url.pathname.endsWith('/'+ticket.id)){if(url.searchParams.get('case_activity')==='1'){counts.activity++;return response({ticket,activity:{available:true,events:[],omitted:false},messages:[],attached_media:[],next_before:null,
       developer_workspace:{available:true,revision:'0',directory_revision:'dir',can_start:true}});}counts.card++;return response({ticket,messages:[],attached_media:[],next_before:null,
       developer_workspace:{available:true,revision:'0',directory_revision:'dir',can_start:true}});}
   if(url.pathname.endsWith('/support-tickets')){
     counts.list++;
     if(hold)return new Promise(f=>hold.resolve=f);
     return response({tickets:[ticket],members:[],channels:[],next_offset:null});
   }
   return response({},404);
  };
  for(const name of ['tenant-operator-i18n','tenant-support-inbox'])w.eval(fs.readFileSync('docs/'+name+'.js','utf8'));
  await wait();
  const row=d.querySelector('[data-support-id]');
  assert(row);assert.equal(counts.list,1);
  const move=view=>{d.getElementById('view-support').classList.toggle('active',view==='support');d.dispatchEvent(new w.CustomEvent('tenant-view',{detail:{view}}));};
  const profileEvent=data=>d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:data}));
  move('tasks');move('support');profileEvent({...profile,capabilities:{...profile.capabilities,notification_events:true}});
  await wait();
  assert.equal(counts.list,1,'ordinary return and cosmetic profile changes do not issue GETs');
  assert.equal(row,d.querySelector('[data-support-id]'),'retains the authorized queue node');
  row.click();await wait();
  const tab=name=>d.querySelector('#supportTab-'+name).click();
  assert.equal(d.querySelector('#supportTab-history'),null,'the obsolete history tab is gone');
  tab('developer');await wait();assert.equal(counts.developer,0);
  assert.equal(d.querySelector('#supportDeveloperNew'),null);
  assert.equal(d.querySelector('#supportDeveloperComposer').hidden,false);
  const choice=d.querySelector('#supportDeveloperTarget');
  assert.equal(choice.options[1].textContent,'Developer');
  assert.equal(counts.developer,0,'opening the recipient picker uses workspace data');
  choice.value='developer';choice.dispatchEvent(new w.Event('change'));await wait();
  assert.equal(counts.developer,1,'recipient selection checks precisely once');
  assert.equal(d.querySelector('#supportDeveloperSource').value,'channel');
  const developer=d.querySelector('#supportPanel-developer');
  const input=d.querySelector('#supportDeveloperText');
  input.value='Draft stays here';
  tab('overview');tab('details');tab('developer');tab('overview');tab('developer');
  await wait();
  assert.equal(counts.card,0,'the case overview does not fetch the old full history payload');assert.equal(counts.activity,2,'returning to the case refreshes only its action log');assert.equal(counts.developer,1,'switching tabs does not revalidate the recipient');
  assert.equal(input,d.querySelector('#supportDeveloperText'));assert.equal(input.value,'Draft stays here');
  assert.equal(developer,d.querySelector('#supportPanel-developer'));
  offset+=31000;tab('overview');tab('developer');await wait();assert.equal(counts.activity,3,'later return refreshes the case action log');assert.equal(counts.developer,1,'returning later does not revalidate the recipient');
  assert.equal(input,d.querySelector('#supportDeveloperText'));assert.equal(input.value,'Draft stays here');
  hold={};d.querySelector('#supportRefresh').click();await wait();
  assert.equal(row,d.querySelector('[data-support-id]'),'explicit slow refresh preserves the queue');
  const stale=hold;hold=null;
  const denial={...profile,member:{...profile.member,active:false}};
  profileEvent(denial);
  stale.resolve(response({tickets:[ticket],members:[],channels:[],next_offset:null}));
  await wait();
  assert(!d.querySelector('[data-support-id]'));assert(!d.querySelector('#supportDeveloperText'));assert.equal(counts.writes,0);
  console.log('PASS support return: no repeat requests, same rows and draft, background refresh, permission change fences late data');
 }finally{dom.window.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
