const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const {webcrypto}=require('node:crypto');
const script=fs.readFileSync(require('node:path').join(__dirname,'../docs/tenant-deal-bulk.js'),'utf8');
const tenant='10000000-0000-4000-8000-000000000001',id='20000000-0000-4000-8000-000000000001';
const taskId='30000000-0000-4000-8000-000000000001',stamp='2026-12-08T13:00:00Z',rev='a'.repeat(64);
const native={id,actions:{update:true,archive:true}}, kommo={kommo_lead_id:17,native_placement:{pipeline_id:'p',stage_id:'before'}};
const reply=(body,status=200)=>new Response(JSON.stringify({success:status===200,...body}),{status});
function fixture(fetch,opts={}){
  const events=new Map(), storage=new Map(), calls=[];
  const window={tenantProfileSnapshot:{member:{tenant_id:tenant,telegram_id:16,active:true,role:'owner'},integrations:opts.connected?[{provider:'kommo',status:'connected'}]:[],capabilities:{actions:{deals:{update:true,delete:true},tasks:{create:true}}}},
    sessionStorage:{getItem:key=>storage.get(key),setItem:(key,val)=>storage.set(key,val),removeItem:key=>storage.delete(key)}};
  vm.runInNewContext(script,{window,document:{addEventListener:(key,cb)=>events.set(key,cb)},URLSearchParams,AbortSignal,crypto:webcrypto,Date:opts.clock||Date,
    fetch:async(path,opt)=>{const url=new URL(path,'https://fixture.test');assert.equal(url.searchParams.get('expected_tenant_id'),tenant);assert.equal(url.searchParams.get('expected_user_id'),'16');
      const body=opt.body?JSON.parse(opt.body):null;calls.push([url.pathname,opt.method,body]);return fetch(url,opt.method,body);}});
  return {api:window.tenantDealBulk,window,calls,events,storage};
}
const catalog=(bulk=false)=>reply({bulk_local_mutations:bulk,workflows:[{pipeline_id:'p',stage_id:'after',pipeline_name:'Sales',stage_name:'After',color:'#EAEAEA'}],
  members:[{telegram_id:62,display_name:'Employee'}]});
test('detects missing native safe actions and does not run full-form writes',async()=>{
  const f=fixture(()=>catalog());
  const a=await f.api.options('stage',[native,kommo]);
  assert.equal(a.supported,1);assert.equal(a.reason,'native_bulk_server_unavailable');
  const result=await f.api.apply('stage',[native],{pipeline_id:'p',stage_id:'after'});
  assert.equal(result.failed[0].key,'native|'+id);
  assert.equal(f.calls.some(([,method])=>method!=='GET'),false);
});
test('native assignee and stage are CAS local-only and never patch other fields',async()=>{
  let action;
  const f=fixture((url,method,body)=>{
    if(url.searchParams.get('options'))return catalog(true);
    if(method==='GET')return reply({deal:{...native,pipeline_id:'p',stage_id:'before',responsible_id:16,updated_at:stamp}});
    assert.equal(body.action,action);assert.equal(body.local_only,true);assert.equal(body.expected_updated_at,stamp);
    if(action==='set_responsible'){
      assert.deepEqual(Object.keys(body).sort(),['action','expected_updated_at','local_only','responsible_id']);
      return reply({deal:{id,responsible_id:62,updated_at:stamp}});
    }
    return reply({deal:{id,pipeline_id:'p',stage_id:'after',updated_at:stamp}});
  });
  action='set_responsible';
  assert.equal((await f.api.apply('assignee',[native],{id:'62'})).confirmed[0],'native|'+id);
  action='move_stage';
  assert.equal((await f.api.apply('stage',[native],{pipeline_id:'p',stage_id:'after'})).confirmed[0],'native|'+id);
});
test('disconnected Kommo assignment, stage and archive require verified receipt',async()=>{
  const other={...kommo,kommo_lead_id:18};let action;
  const f=fixture((url,method,body)=>{
    if(url.searchParams.get('options'))return catalog();
    if(method==='GET')return reply({deal:{...kommo,kommo_lead_id:Number(url.searchParams.get('lead_id')),offline_people:{responsible_id:16,revision:rev,can_link_contact:false},
      native_placement_revision:rev,kommo_archive_revision:rev}});
    if(action==='assignee'){
      assert.equal(method,'PUT');assert.equal(body.expected_people_revision,rev);
      return reply({offline_people:{responsible_id:62,revision:rev}});
    }
    if(action==='stage'){
      assert.equal(body.revision,rev);return reply({lead_id:17,native_placement_revision:rev,native_placement:{pipeline_id:'p',stage_id:'after'}});
    }
    assert.equal(body.revision,rev);
    return reply({archived:true,lead_id:17});
  });
  action='assignee';assert.equal((await f.api.apply('assignee',[kommo],{id:'62'})).confirmed[0],'kommo|17');
  action='stage';assert.equal((await f.api.apply('stage',[kommo],{pipeline_id:'p',stage_id:'after'})).confirmed[0],'kommo|17');
  action='delete';const result=await f.api.apply('delete',[kommo,other],{});
  assert.equal(result.confirmed[0],'kommo|17');assert.equal(result.uncertain[0].key,'kommo|18');assert.equal(f.calls.filter(row=>row[1]==='POST').length,3);
});
test('blocks connected matches and native per-row denied delete without requests',async()=>{
  const f=fixture(()=>{throw Error('should not request');},{connected:true});
  const denied={...native,actions:{archive:false}};
  const r=await f.api.apply('delete',[denied,kommo],{});
  assert.equal(r.failed.length,2);assert.equal(f.calls.length,0);
});
test('task is idempotency-keyed and unknown write cannot be retried from bulk UI',async()=>{
  let calls=0;
  const f=fixture((_url,method,body)=>{
    calls++;assert.equal(method,'POST');assert.match(body.request_id,/^[a-f0-9-]{36}$/);assert.equal(body.from_deal.id,id);
    if(calls===1)throw Error('transport timeout');
    return reply({task:{id:taskId,text:body.text,due_at:body.due_at,priority:'normal',created_by:16},linked_deal:body.from_deal});
  });
  const fields={text:'Fixture',due_at:stamp};
  assert.equal((await f.api.apply('task',[native],fields)).uncertain[0].reason,'unconfirmed_write');
  assert.equal((await f.api.apply('task',[native],fields)).uncertain[0].reason,'task_previous_unconfirmed');
  assert.equal(calls,1);
  f.storage.clear();
  assert.equal((await f.api.apply('task',[native],fields)).confirmed[0],'native|'+id);
  assert.equal(f.storage.size,0);
});
test('rejects duplicate, malformed and oversized selections; stops on session change',async()=>{
  const f=fixture((url,method)=>{
    if(method==='GET')return reply({deal:{...native,updated_at:stamp}});
    f.events.get('tenant-auth-invalid')();
    return reply({archived:true});
  });
  await assert.rejects(f.api.apply('delete',[native,native],{}),/invalid_selection/);
  await assert.rejects(f.api.apply('delete',[{}],{}),/invalid_selection/);
  await assert.rejects(f.api.apply('delete',Array(101).fill(native),{}),/invalid_selection/);
  const r=await f.api.apply('delete',[native,kommo],{});
  assert.equal(r.uncertain.length,1);assert.equal(r.failed[0].reason,'scope_changed');assert.equal(f.calls.length,2);
});

test('pending OAuth does not block CRM-only actions for the disconnected Kommo account',async()=>{
  const f=fixture(()=>catalog());
  f.window.tenantProfileSnapshot.integrations=[{provider:'kommo',status:'awaiting_oauth'},{provider:'kommo_manual',status:'not_connected'}];
  for(const action of ['stage','assignee','task','delete']){const result=await f.api.options(action,[kommo]);assert.equal(result.supported,1);assert.equal(result.eligibleKeys[0],'kommo|17');}
  f.window.tenantProfileSnapshot.integrations[0].status='connected';
  for(const action of ['stage','assignee','task','delete']){const result=await f.api.options(action,[kommo]);assert.equal(result.supported,0);assert.equal(result.reason,'kommo_not_offline');}
  assert.equal(f.calls.some(([,method])=>method!=='GET'),false);
});

test('bulk stage reads back lost receipts and does not retry stale writes',async()=>{
  const writes=new Map();
  const f=fixture((url,method,body)=>{
    if(url.searchParams.has('options'))return catalog();
    if(method==='GET'){
      const lead_id=Number(url.searchParams.get('lead_id')),matched=lead_id===17&&writes.has(lead_id);
      return reply({deal:{kommo_lead_id:lead_id,native_placement_revision:rev,native_placement:{pipeline_id:'p',stage_id:matched?'after':'before'}}});
    }
    const lead_id=Number(body.lead_id); writes.set(lead_id,(writes.get(lead_id)||0)+1);
    if(lead_id===17)throw Error('lost receipt');
    if(lead_id===18)return reply({error:'native_placement_changed'},409);
    throw Error('unconfirmed plus no exact target');
  });
  const result=await f.api.apply('stage',[kommo,{...kommo,kommo_lead_id:18},{...kommo,kommo_lead_id:19}],{pipeline_id:'p',stage_id:'after'});
  assert.equal(result.confirmed[0],'kommo|17');assert.equal(result.failed[0].key,'kommo|18');assert.equal(result.uncertain[0].key,'kommo|19');
  assert.deepEqual([...writes.values()],[1,1,1]);
});

test('503 retries once only after verifying the same revision; same stage is not a move',async()=>{
 let writes=0;const f=fixture((url,method,body)=>{
  if(url.searchParams.has('options'))return catalog();
  if(method==='GET'){const lead=Number(url.searchParams.get('lead_id'));return reply({deal:{kommo_lead_id:lead,native_placement_revision:rev,native_placement:{pipeline_id:'p',stage_id:lead===18?'after':'before'}}});}
  assert.equal(body.revision,rev);writes++;
  return writes===1?reply({error:'busy'},503):reply({lead_id:17,native_placement_revision:rev,native_placement:{pipeline_id:'p',stage_id:'after'}});
 });
 const r=await f.api.apply('stage',[kommo,{...kommo,kommo_lead_id:18}],{pipeline_id:'p',stage_id:'after'});
 assert.equal(writes,2);assert.equal(r.confirmed[0],'kommo|17');assert.equal(r.already[0],'kommo|18');assert.equal(r.failed.length+r.uncertain.length,0);
});

test('stage launches remaining rows before five minutes; other bulk actions stop at two',async()=>{
  for(const [action,at,expected] of [['stage',120000,true],['stage',299999,true],['stage',300000,false],['delete',120000,false]]){
    let now=0, writes=0;
    const f=fixture((url,method,body)=>{
      if(url.searchParams.get('options'))return catalog();
      const lead=Number(url.searchParams.get('lead_id'));
      if(method==='GET')return reply({deal:{kommo_lead_id:lead,native_placement_revision:rev,kommo_archive_revision:rev}});
      writes++;
      return action==='stage'?reply({lead_id:body.lead_id,native_placement_revision:rev,native_placement:{pipeline_id:'p',stage_id:'after'}}):reply({lead_id:body.lead_id,archived:true});
    },{clock:class extends Date {static now(){return now;}}});
    const result=await f.api.apply(action,[kommo,{...kommo,kommo_lead_id:18}],{pipeline_id:'p',stage_id:'after'},{onProgress:n=>{if(n===1)now=at;}});
    assert.equal(writes,expected?2:1);
    assert.equal(result.confirmed.length,writes);
    assert.equal(result.failed[0]?.reason,expected?undefined:'not_started_time_limit');
  }
});
