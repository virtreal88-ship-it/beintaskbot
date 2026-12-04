const assert=require('node:assert/strict');const fs=require('node:fs');const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const script=fs.readFileSync(require('node:path').join(__dirname,'../docs/tenant-dialog-source-members.js'),'utf8');
const source={source_id:'00000000-0000-0000-0000-000000000201',name:'Support',active:true,employee_ids:[34],revision:0};
const tick=()=>new Promise(r=>setTimeout(r,0));
function env(){const dom=new JSDOM('<section id="mount"></section>',{url:'https://app.test',runScripts:'outside-only'});const w=dom.window;w.tenantI18n={language:'en'};w.eval(script);return {dom,w,host:w.document.querySelector('section')}}
function open(e,isCurrent=()=>true){e.w.document.dispatchEvent(new e.w.CustomEvent('tenant-member-card-open',{detail:{member:{telegram_id:33},profile:{role:'owner',tenant_id:'a',telegram_id:11},container:e.host,isCurrent}}))}
(async()=>{
 const e=env();let result={sources:[source],preflight:{ready:true}},posts=[],resolvePost;
 e.w.fetch=async(url,opt)=>{if(opt.method==='POST'){posts.push(JSON.parse(opt.body));await new Promise(r=>resolvePost=r);result={sources:[{...source,employee_ids:[33,34],revision:1}],preflight:{ready:true}};}return {ok:true,json:async()=>({success:true,result})}};
 open(e);await tick();e.host.querySelector('.staff-source-toggle').click();e.host.querySelector('input').click();e.host.querySelector('.staff-source-save').click();e.host.querySelector('.staff-source-save').click();await tick();assert.equal(posts.length,1,'repeated click is single flight');assert.deepEqual(posts[0].employee_ids,[34,33]);assert.equal(posts[0].expected_revision,0);assert.equal(posts[0].expected_tenant_id,'a');assert.equal(posts[0].expected_user_id,'11');resolvePost();await tick();await tick();assert.match(e.host.textContent,/assignments saved/);e.dom.window.close();
 const stale=env();let finish,current=true;stale.w.fetch=()=>new Promise(r=>finish=r);open(stale,()=>current);current=false;stale.host.textContent='new company';finish({ok:true,json:async()=>({success:true,result})});await tick();assert.equal(stale.host.textContent,'new company','late response cannot populate a changed card');stale.dom.window.close();
 const denied=env();denied.w.fetch=async()=>({ok:false,json:async()=>({success:false,error:'Source assignments changed. Refresh.'})});open(denied);await tick();assert.match(denied.host.textContent,/Refresh/);assert.equal(denied.host.querySelector('button').disabled,true);denied.dom.window.close();
 for(const kommo of [false,true]){
  const advisory=env();let posts=0;
  advisory.w.fetch=async(_url,opt)=>{if(opt.method==='POST')posts++;return {ok:true,json:async()=>({success:true,result:{sources:[{...source,employee_ids:[]}],preflight:{ready:false,unassigned_sources:[source],kommo_source_mapping_required:kommo}}})}};
  open(advisory);await tick();
  assert.match(advisory.host.textContent,/WhatsApp number alone does not grant access/);
  assert.match(advisory.host.textContent,kommo?/Kommo sources are hidden/:/restrictions can be saved/);
  assert.equal(advisory.host.querySelector('input').checked,false);
  assert.equal(posts,0,'rendering never assigns sources automatically');advisory.dom.window.close();
 }
 const picker=env();const pickerPosts=[];
 const off={...source,source_id:'inactive',name:'Old …5103',active:false,employee_ids:[33,34]};
 const removed={...source,source_id:'retired',name:'Removed',removed:true,employee_ids:[33]};
 const other={...source,source_id:'other',name:'WhatsApp main',employee_ids:[33]};
 let catalog=[source,off,removed,other];
 picker.w.fetch=async(_,opt)=>{
  if(opt.method==='POST'){
   const data=JSON.parse(opt.body);pickerPosts.push(data);
   catalog=catalog.map(s=>s.source_id===data.source_id?{...s,employee_ids:data.employee_ids,revision:s.revision+1}:s);
  }
  return {ok:true,json:async()=>({success:true,result:{sources:catalog,preflight:{unassigned_sources:[off,removed]}}})};
 };
 open(picker);await tick();
 const toggle=picker.host.querySelector('.staff-source-toggle'),options=picker.host.querySelector('.staff-source-options');
 assert.equal(toggle.getAttribute('aria-expanded'),'false');assert.equal(options.hidden,true);
 assert.equal(picker.host.querySelector('.staff-source-chip>span').textContent,'WhatsApp main');
 assert.doesNotMatch(picker.host.textContent,/Old|Removed|restrictions can be saved/);
 toggle.click();
 assert.equal(options.hidden,false);assert.equal(toggle.getAttribute('aria-controls'),options.id);
 assert.deepEqual([...options.querySelectorAll('input')].map(x=>x.dataset.source),[source.source_id,other.source_id]);
 options.querySelector('input').click();
 assert.equal(picker.host.querySelectorAll('.staff-source-chip').length,2);
 picker.host.querySelector('.staff-source-chip:last-child button').click();
 assert.equal(options.querySelector('[data-source="other"]').checked,false);
 options.querySelector('input').dispatchEvent(new picker.w.KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 assert.equal(options.hidden,true);
 picker.host.querySelector('.staff-source-save').click();await tick();await tick();
 assert.deepEqual(pickerPosts.map(x=>x.source_id),[source.source_id,other.source_id]);
 assert.deepEqual(catalog.find(s=>s.source_id===off.source_id).employee_ids,[33,34]);
 assert.deepEqual(catalog.find(s=>s.source_id===removed.source_id).employee_ids,[33]);
 picker.dom.window.close();
 const instagram=env(),requests=[];
 let instagramRow={...source,provider:'instagram',name:'Instagram',assigned_direct_replies:true,employee_ids:[],revision:7};
 instagram.w.fetch=async(_,options)=>{
  if(options.method==='POST'){
   const data=JSON.parse(options.body);requests.push(data);
   instagramRow={...instagramRow,employee_ids:data.employee_ids,revision:8};
  }
  return {ok:true,json:async()=>({success:true,result:{sources:[instagramRow]}})};
 };
 open(instagram);await tick();
 instagram.host.querySelector('.staff-source-toggle').click();
 instagram.host.querySelector('input').click();
 instagram.host.querySelector('.staff-source-save').click();await tick();await tick();
 assert.equal(requests.length,1);
 assert.deepEqual(requests[0],{source_id:source.source_id,employee_ids:[33],expected_revision:7,provider:'instagram',
   expected_tenant_id:'a',expected_user_id:'11'});
 assert.equal(instagram.host.querySelector('.staff-source-chip>span').textContent,'Instagram');
 instagram.dom.window.close();
 console.log('PASS: source assignments retain other employees, bind identity/version, prevent repeat sends and discard stale card responses.');
})().catch(e=>{console.error(e);process.exitCode=1});
