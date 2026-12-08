/* CRM-only bulk operations. Every write follows the existing record authorization and has a separate receipt. */
(() => {
  'use strict';
  const limit = 100;
  const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
  const positiveId = /^[1-9][0-9]{0,18}$/;
  const revision = /^[0-9a-f]{64}$/;
  const actions = new Set(['assignee', 'task', 'stage', 'delete']);
  const nativePath = '/api/platform/crm/native/deals';
  let generation = 0;
  let running = false;
  const unconfirmed = new Set();
  for (const event of ['tenant-auth-pending', 'tenant-auth-invalid']) {
    document.addEventListener(event, () => generation++);
  }
  function error(code, uncertain = false) {
    return Object.assign(new Error(code), {uncertain});
  }
  const str = value => String(value ?? '');
  function reference(row) {
    const original = row?._nativeDeal || row;
    if (positiveId.test(str(original?.kommo_lead_id))) return {source:'kommo', id:str(original.kommo_lead_id), row:original};
    if (uuid.test(str(original?.id))) return {source:'native', id:str(original.id), row:original};
    return null;
  }
  const key = row => {
    const r=reference(row);
    return r ? r.source + '|' + r.id : '';
  };
  function context() {
    const profile=window.tenantProfileSnapshot, member=profile?.member, integrations=profile?.integrations;
    if (member?.active !== true || !uuid.test(str(member.tenant_id)) || !positiveId.test(str(member.telegram_id))) return null;
    const offline=Array.isArray(integrations) && !integrations.some(row =>
      ['kommo','kommo_manual'].includes(row.provider) && row.status==='connected');
    return {tenant:str(member.tenant_id), actor:str(member.telegram_id), role:member.role, offline, owner:member.role==='owner',
      capabilities:profile.capabilities, generation};
  }
  function check(ctx, signal) {
    const now=context();
    if (signal?.aborted || !now || now.tenant!==ctx.tenant || now.actor!==ctx.actor ||
        now.role!==ctx.role || now.offline!==ctx.offline || now.generation!==ctx.generation) throw error('scope_changed');
  }
  const identity = ctx => ({expected_tenant_id:ctx.tenant,expected_user_id:ctx.actor});
  function selection(rows) {
    if (!Array.isArray(rows) || !rows.length || rows.length>limit) throw error('invalid_selection');
    const picked=new Map();
    for (const row of rows) {
      const ref=reference(row), id=key(row);
      if (!id || picked.has(id)) throw error('invalid_selection');
      picked.set(id,{...ref,key:id});
    }
    return [...picked.values()];
  }
  async function request(path, ctx, {method='GET', body, params, signal}={}) {
    check(ctx,signal);
    const write=method!=='GET';
    const timeout=AbortSignal.timeout(20000), combined=signal?AbortSignal.any([signal,timeout]):timeout;
    let response, data;
    try {
      response=await fetch(path+'?'+new URLSearchParams({...identity(ctx),...params}),{
        method,credentials:'same-origin',cache:'no-store',signal:combined,
        ...(write?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
      });
      data=await response.json();
    } catch { throw Object.assign(error(write?'unconfirmed_write':'read_failed',write),{status:response?.status}); }
    try {check(ctx,signal);} catch {throw error(write?'unconfirmed_write':'scope_changed',write);}
    if (!response.ok || data?.success!==true) {
      const code=typeof data?.error==='string' && /^[a-z][a-z0-9_]{1,79}$/.test(data.error) ? data.error : 'request_rejected';
      throw Object.assign(error(code,write&&(response.status>=500||response.ok)),{status:response.status});
    }
    return data;
  }
  const heldKey=(ctx,ref)=>[ctx.tenant,ctx.actor,ref.key].join('|');
  function isHeld(row){
    const ctx=context(),id=key(row);
    return Boolean(ctx&&id&&unconfirmed.has(heldKey(ctx,{key:id})));
  }
  function allowed(action, ref, ctx, nativeBulk) {
    if(action!=='task'&&unconfirmed.has(heldKey(ctx,ref)))return false;
    const caps=ctx.capabilities?.actions||{};
    if (action==='task' && caps.tasks?.create!==true && !ctx.owner) return false;
    if (ref.source==='kommo') {
      if (!ctx.offline || !ctx.owner) return false;
      return action!=='assignee'||Boolean(ref.row.native_placement);
    }
    if (action==='task') return true;
    const permission=action==='delete'?'delete':'update', rowPermission=action==='delete'?'archive':'update';
    if (ref.row.actions?.[rowPermission]!==true && (ref.row.actions?.[rowPermission]===false || caps.deals?.[permission]!==true)) return false;
    return action==='delete'||nativeBulk;
  }
  async function choices(action, picks, ctx, signal) {
    if (action!=='stage'&&action!=='assignee') return {list:[],nativeBulk:false};
    const data=await request(nativePath,ctx,{params:{options:'1'},signal});
    let list;
    if (action==='stage') list=(data.workflows||[]).filter(row=>row.pipeline_id && row.stage_id && row.stage_name &&
      !['unsorted','неразобранное'].includes(str(row.stage_name).trim().toLowerCase())).map(row=>({
      id:JSON.stringify([str(row.pipeline_id),str(row.stage_id)]),label:str(row.pipeline_name)+' · '+str(row.stage_name),
      pipeline_id:str(row.pipeline_id),stage_id:str(row.stage_id),pipeline_name:row.pipeline_name,stage_name:row.stage_name,color:row.color||row.stage_color
    }));
    else list=(data.members||[]).filter(row=>positiveId.test(str(row.telegram_id))).map(row=>({id:str(row.telegram_id),label:row.display_name||'#'+row.telegram_id}));
    return {list:[...new Map(list.map(option=>[option.id,option])).values()],nativeBulk:data.bulk_local_mutations===true};
  }
  async function options(action, rows, {signal}={}) {
    const ctx=context();
    if(!ctx||!actions.has(action)) throw error('operation_unavailable');
    const picks=selection(rows), catalog=await choices(action,picks,ctx,signal);
    const eligibleKeys=picks.filter(ref=>allowed(action,ref,ctx,catalog.nativeBulk)).map(ref=>ref.key);
    const reason=((action==='assignee'||action==='stage')&&!catalog.nativeBulk&&picks.some(ref=>ref.source==='native'))?'native_bulk_server_unavailable':
      picks.some(ref=>ref.source==='kommo')&&!ctx.offline?'kommo_not_offline':undefined;
    return {options:catalog.list,supported:eligibleKeys.length,eligibleKeys,reason};
  }
  function argumentsFor(action, fields, catalog) {
    if (action==='stage') {
      const match=catalog.list.find(x=>x.pipeline_id===str(fields?.pipeline_id)&&x.stage_id===str(fields?.stage_id));
      if(!match) throw error('invalid_stage');
      return match;
    }
    if (action==='assignee') {
      const match=catalog.list.find(x=>x.id===str(fields?.id));
      if(!match) throw error('invalid_assignee');
      return match;
    }
    if (action==='task') {
      const text=typeof fields?.text==='string'?fields.text.trim():'';
      const due=new Date(fields?.due_at||'');
      if (!text || text.length>12000 || !Number.isFinite(due.getTime())) throw error('invalid_task_fields');
      return {text,due_at:due.toISOString()};
    }
    return {};
  }
  function taskStorageKey(ctx, ref) {
    return ['crm-bulk-task-v1',ctx.tenant,ctx.actor,ref.source,ref.id].join(':');
  }
  function readPending(storage, key) {
    try { return storage.getItem(key); } catch { throw error('task_recovery_unavailable'); }
  }
  function startPending(storage, key, requestId) {
    try {storage.setItem(key,requestId);} catch {throw error('task_recovery_unavailable');}
  }
  function clearPending(storage,key) {try {storage.removeItem(key);} catch {}}
  async function task(ref, input, ctx, signal) {
    const storage=window.sessionStorage, pending=taskStorageKey(ctx,ref);
    if (readPending(storage,pending)) throw error('task_previous_unconfirmed',true);
    const from_deal={source:ref.source,id:ref.id}, request_id=crypto.randomUUID();
    startPending(storage,pending,request_id);
    try {
      const receipt=await request('/api/platform/crm/native/tasks',ctx,{method:'POST',signal,
        body:{...identity(ctx),from_deal,text:input.text,due_at:input.due_at,request_id}});
      const row=receipt.task;
      if(!uuid.test(str(row?.id)) || str(row.created_by)!==ctx.actor || row.text!==input.text ||
        Date.parse(row.due_at)!==Date.parse(input.due_at) || row.priority!=='normal' ||
        receipt.linked_deal?.source!==ref.source || str(receipt.linked_deal?.id)!==ref.id) throw error('unconfirmed_write',true);
      clearPending(storage,pending);
    } catch (e) {
      if(!e.uncertain) clearPending(storage,pending);
      throw e;
    }
  }
  async function change(action, ref, input, ctx, signal) {
    if (action==='task') return task(ref,input,ctx,signal);
    if (ref.source==='native') {
      const path=nativePath+'/'+encodeURIComponent(ref.id);
      const {deal}=await request(path,ctx,{signal});
      if (str(deal?.id)!==ref.id || deal.actions?.[action==='delete'?'archive':'update']!==true) throw error('operation_unavailable');
      if (action==='delete') {
        const receipt=await request(path,ctx,{method:'POST',signal,body:{action:'archive'}});
        if(receipt.archived!==true) throw error('archive_not_confirmed',true);
      } else {
        if (!deal.updated_at || !Number.isFinite(Date.parse(deal.updated_at))) throw error('stale_deal');
        const stage=action==='stage';
        if (stage ? str(deal.pipeline_id)===input.pipeline_id&&str(deal.stage_id)===input.stage_id : str(deal.responsible_id)===input.id) return 'already';
        const receipt=await request(path,ctx,{method:'POST',signal,body:{action:stage?'move_stage':'set_responsible',
          expected_updated_at:deal.updated_at,local_only:true,...(stage?{pipeline_id:input.pipeline_id,stage_id:input.stage_id}:{responsible_id:input.id})}});
        const saved=receipt.deal;
        if(str(saved?.id)!==ref.id || !saved.updated_at || !Number.isFinite(Date.parse(saved.updated_at)) ||
          (stage ? str(saved.pipeline_id)!==input.pipeline_id || str(saved.stage_id)!==input.stage_id : str(saved.responsible_id)!==input.id))
          throw error('unconfirmed_write',true);
      }
      return;
    }
    const {deal}=await request('/api/platform/crm/deal',ctx,{params:{lead_id:ref.id},signal});
    if(str(deal?.kommo_lead_id)!==ref.id) throw error('operation_unavailable');
    if (action==='delete') {
      if(!revision.test(deal.kommo_archive_revision||'')) throw error('archive_deal_unavailable');
      const receipt=await request('/api/platform/crm/deals/local-archive',ctx,{method:'POST',signal,
        body:{lead_id:ref.id,revision:deal.kommo_archive_revision}});
      if (receipt.archived!==true || str(receipt.lead_id)!==ref.id) throw error('unconfirmed_write',true);
    } else if (action==='stage') {
      if(deal.native_placement_unverified || !revision.test(deal.native_placement_revision||'')) throw error('native_placement_unavailable');
      const exactTarget=p=>str(p?.pipeline_id)===input.pipeline_id&&str(p?.stage_id)===input.stage_id;
      const validRead=d=>str(d?.kommo_lead_id)===ref.id&&!d.native_placement_unverified&&revision.test(d.native_placement_revision||'');
      const read=async()=>{try{return (await request('/api/platform/crm/deal',ctx,{params:{lead_id:ref.id},signal})).deal;}catch{return null;}};
      const send=async()=>{
        const receipt=await request('/api/platform/crm/deals/native-placement',ctx,{method:'POST',signal,body:{lead_id:ref.id,
          revision:deal.native_placement_revision,pipeline_id:input.pipeline_id,stage_id:input.stage_id}});
        if(str(receipt.lead_id)!==ref.id||!revision.test(receipt.native_placement_revision||'')||!exactTarget(receipt.native_placement))throw error('unconfirmed_write',true);
      };
      if(exactTarget(deal.native_placement))return 'already';
      try{await send();}
      catch(e){
        if(!e.uncertain&&e.message!=='native_placement_changed')throw e;
        const before=await read();
        if(validRead(before)&&exactTarget(before.native_placement))return;
        if(e.status!==503||!validRead(before)||before.native_placement_revision!==deal.native_placement_revision)throw e;
        // A single retry with the exact original revision cannot overwrite an intervening edit.
        check(ctx,signal);
        try{await send();}
        catch(retry){
          const after=await read();
          if(validRead(after)&&exactTarget(after.native_placement))return;
          throw retry;
        }
      }
    } else {
      const people=deal.offline_people;
      if(!revision.test(people?.revision||''))
        throw error('responsible_unavailable');
      if(str(people.responsible_id)===input.id) return;
      const {offline_people:saved}=await request('/api/platform/crm/deals/customer',ctx,{method:'PUT',signal,body:{lead_id:ref.id,
        expected_people_revision:people.revision,offline_person:{field:'responsible_id',id:input.id}}});
      if(str(saved?.responsible_id)!==input.id || !revision.test(saved?.revision||'')) throw error('unconfirmed_write',true);
    }
  }
  async function apply(action, rows, fields, {signal,onProgress}={}) {
    const ctx=context();
    if(!ctx||!actions.has(action)||running) throw error('operation_unavailable');
    const picks=selection(rows);
    running=true;
    const duration=action==='stage'?300000:120000,deadline=Date.now()+duration;
    const timer=AbortSignal.timeout(duration);
    const batchSignal=signal?AbortSignal.any([signal,timer]):timer;
    try {
      const catalog=await choices(action,picks,ctx,batchSignal), input=argumentsFor(action,fields,catalog);
      const result={confirmed:[],already:[],failed:[],uncertain:[]};
      for(const ref of picks) {
        try {
          if(timer.aborted||Date.now()>=deadline)throw error('not_started_time_limit');
          check(ctx,batchSignal);
          if (!allowed(action,ref,ctx,catalog.nativeBulk)) throw error('operation_unavailable');
          const outcome=await change(action,ref,input,ctx,batchSignal);
          result[outcome==='already'?'already':'confirmed'].push(ref.key);
        } catch(e) {
          if(e.uncertain)unconfirmed.add(heldKey(ctx,ref));
          const list=e.uncertain?result.uncertain:result.failed;
          list.push({key:ref.key,reason:e.message});
        }
        if(typeof onProgress==='function') {try {onProgress(result.confirmed.length+result.already.length+result.failed.length+result.uncertain.length,picks.length);} catch {}}
      }
      return result;
    } finally { running=false; }
  }
  window.tenantDealBulk=Object.freeze({key,options,apply,limit,isHeld});
})();
