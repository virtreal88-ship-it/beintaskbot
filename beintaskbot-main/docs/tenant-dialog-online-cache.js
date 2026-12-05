/* Online-only cache. The caller must validate a page manifest or media ETag
   with the authorized endpoint before reading any cached content. */
(() => {
  if (!window.indexedDB) return;
  const budget = 256 * 1024 * 1024, maxEntries = 384;
  let opened, active = null, activation = Promise.resolve();
  // Only manifests and small text pages stay in memory. Media always uses
  // the disk transaction and the per-request, server-issued validator.
  const recent=new Map();
  const manifests=new Map();
  const grants=new Map();
  let viewEpoch=0;
  const online=()=>navigator.onLine!==false&&!document.hidden;
  const revokeViews=reason=>{
    viewEpoch++;grants.clear();
    document.dispatchEvent(new CustomEvent('tenant-dialog-read-window-ended',{detail:{reason}}));
  };
  const notices=typeof BroadcastChannel==='function'?new BroadcastChannel('beintaskbot-dialog-cache-invalidated'):null;
  if(notices)notices.onmessage=event=>{
    const previous=active;
    recent.clear();manifests.clear();active=null;revokeViews('revoked');
    if(online()&&previous&&(event.data?.logout||
        event.data?.tenant===previous.tenant&&event.data?.user===previous.user))
      void window.tenantRequestCoordinator?.revalidateProfile().catch(()=>{});
  };
  const stores = ['keys', 'values', 'session'];
  function open() {
    if (!opened) opened = new Promise((resolve, reject) => {
      const request = indexedDB.open('beintaskbot-dialogs-online-v1', 1);
      request.onblocked = () => {opened=null;reject(new Error('Dialog storage is busy'));};
      request.onupgradeneeded = () => {
        for (const name of stores) request.result.createObjectStore(name);
      };
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => { db.close(); opened = null; };
        resolve(db);
      };
      request.onerror = () => { opened = null; reject(request.error); };
    });
    return opened;
  }
  const completed = tx => new Promise((resolve, reject) => {
    tx.oncomplete = resolve;
    tx.onabort = tx.onerror = () => reject(tx.error);
  });
  function activate(profile, force = false) {
    const member = profile?.member;
    const identity = member?.active && member.tenant_id && member.telegram_id
      ? JSON.stringify([member.tenant_id, member.telegram_id, member.role, member.department_id,
          member.permissions, profile.role_permissions, profile.capabilities]) : '';
    const owner = identity ? {identity, tenant:String(member.tenant_id), user:String(member.telegram_id)} : null;
    if(!force&&active?.identity===identity&&active.generation)return;
    if(active)revokeViews(force?'revoked':'profile');
    recent.clear();manifests.clear();
    active = owner;
    activation = activation.catch(()=>{}).then(async () => {
      const db = await open(), tx = db.transaction(stores, 'readwrite'), done = completed(tx);
      const session = tx.objectStore('session'), req = session.get('current');
      let notify=false;
      req.onsuccess = () => {
        const previous = req.result;
        notify=!!previous&&(force||previous.identity!==identity);
        if (!force && owner && previous?.identity === owner.identity) {
          owner.generation = previous.generation;
          const index=tx.objectStore('keys').getAll();
          index.onsuccess=()=>{
            if(active!==owner)return;
            for(const meta of index.result){
              const [tenant,user,kind]=JSON.parse(meta.id);
              if(tenant===owner.tenant&&user===owner.user&&kind==='page'&&Date.now()-meta.time<1800000)
                manifests.set(meta.id,{owner,id:meta.id,generation:owner.generation,kind,meta});
            }
          };
          return;
        }
        tx.objectStore('keys').clear();
        tx.objectStore('values').clear();
        session.delete('sources');
        session.delete('resume-v1');
        if (owner) {
          owner.generation = crypto.randomUUID();
          session.put({identity, generation:owner.generation}, 'current');
        } else session.delete('current');
      };
      await done;
      if(notify)notices?.postMessage(owner?{tenant:owner.tenant,user:owner.user}:{logout:true});
    }).catch(()=>{});
  }
  let lastProfile;
  document.addEventListener('tenant-profile', event => {
    lastProfile = event.detail;
    activate(lastProfile);
  });
  document.addEventListener('tenant-auth-invalid', event => {
    lastProfile = null;
    if (event.detail?.pagehide) { active = null;recent.clear();manifests.clear();grants.clear(); }
    else activate(null, true);
  });
  if(window.tenantProfileSnapshot){lastProfile=window.tenantProfileSnapshot;activate(lastProfile);}
  document.addEventListener('tenant-dialog-reauthorized',()=>{if(!active&&window.tenantProfileSnapshot)activate(window.tenantProfileSnapshot);});
  function revoke() { activate(lastProfile, true); }
  function suspend(reason){revokeViews(reason);}
  window.addEventListener('offline',()=>suspend('offline'));
  document.addEventListener('visibilitychange',()=>{if(document.hidden)suspend('hidden');});
  document.addEventListener('tenant-auth-pending',()=>suspend('profile'));
  function startCheck(){
    return {owner:active,epoch:viewEpoch,start:performance.now(),wall:Date.now()};
  }
  function remaining(grant){
    if(!grant||grant.owner!==active||grant.epoch!==viewEpoch||!online()||grant.key&&grants.get(grant.key)!==grant)return 0;
    const elapsed=Math.max(performance.now()-grant.start,Date.now()-grant.wall);
    return Math.max(0,15000-elapsed);
  }
  function grant(key,check,windowMs){
    if(windowMs!==15000||!check.owner||!remaining(check))return null;
    const previous=grants.get(key);
    if(previous?.start>check.start)return null;
    if(previous?.start===check.start&&previous.wall===check.wall&&remaining(previous))return previous;
    const entry={...check,key};
    grants.delete(key);grants.set(key,entry);
    if(grants.size>24)grants.delete(grants.keys().next().value);
    return entry;
  }
  function permission(key){
    const entry=grants.get(key);
    if(remaining(entry))return entry;
    grants.delete(key);return null;
  }
  async function observeSources(hit, channels) {
    if(!hit||!Array.isArray(channels))return;
    const ids=JSON.stringify(channels.map(channel=>String(channel.id)).sort());
    if(hit.owner.sources===ids)return;
    const changed=await scoped(hit.owner,'readwrite',(tx,set)=>{
      const session=tx.objectStore('session'), request=session.get('sources');
      request.onsuccess=()=>{
        if(request.result!==undefined&&request.result!==ids){
          tx.objectStore('keys').clear();
          tx.objectStore('values').clear();
          recent.clear();manifests.clear();
          session.delete('resume-v1');
          revokeViews('sources');
          hit.owner.generation=crypto.randomUUID();
          session.put({identity:hit.owner.identity,generation:hit.owner.generation},'current');
          set(true);
        }
        hit.owner.sources=ids;session.put(ids,'sources');
      };
    }).catch(()=>{});
    if(changed)notices?.postMessage({tenant:hit.owner.tenant,user:hit.owner.user});
  }
  // A generation check inside the same transaction fences writes from old tabs
  // and reads started before a sign-out, account switch or permissions change.
  async function scoped(owner, mode, action, generation=owner?.generation) {
    if (!owner || owner !== active || !owner.generation) return;
    const db = await open();
    if (owner !== active) return;
    const tx = db.transaction(stores, mode), done = completed(tx);
    const session = tx.objectStore('session').get('current');
    let result;
    session.onsuccess = () => {
      if (owner === active && generation===owner.generation && session.result?.generation === generation)
        action(tx, value => { result = value; });
    };
    await done;
    if (owner === active) return result;
  }
  // Work state is not a read lease. This record never contains an access
  // proof, provider response, message body or credentials (the draft is
  // text the employee has typed, not a copy taken from a transcript).
  const workLife=7*86400000;
  const workOwner=(tenant,user)=>active?.tenant===String(tenant)&&active?.user===String(user)?active:null;
  const workViews=new Set(['dialogs','support','tasks','customers','companies','deals','hot_orders',
    'employees','finance','profile','integrations','ai-agents']);
  const workProviders=new Set(['connect','kommo','tiktok','instagram','operator_widget']);
  const identifier=(value,max=512)=>typeof value==='string'&&value.length>0&&value.length<=max&&!/[\u0000-\u001f\u007f]/.test(value);
  const workOffset=value=>Number.isFinite(value)&&Math.abs(value)<=10_000_000?value:0;
  function cleanWork(work){
    if(!work||Object.getPrototypeOf(work)!==Object.prototype)return null;
    const result={};
    if(workViews.has(work.view))result.view=work.view;
    if(Number.isFinite(work.listScroll))result.listScroll=Math.max(0,workOffset(work.listScroll));
    if(work.dialog===null)result.dialog=null;
    else if(work.dialog){
      const d=work.dialog,r=d.route;
      if(!r||!workProviders.has(r.provider)||!identifier(r.channel_id)||!identifier(r.conversation_id)
          ||!Number.isSafeInteger(r.lead_id)||r.lead_id<0)return null;
      result.dialog={route:{provider:r.provider,channel_id:r.channel_id,conversation_id:r.conversation_id,lead_id:r.lead_id}};
      if(identifier(r.source_revision,128))result.dialog.route.source_revision=r.source_revision;
      if(typeof d.draft==='string')result.dialog.draft=d.draft.slice(0,6000);
      if(identifier(d.quote,512))result.dialog.quote=d.quote;
      if(d.position&&identifier(d.position.id,512)){
        result.dialog.position={id:d.position.id,offset:workOffset(d.position.offset),
          atBottom:false,loadedCount:Math.min(1000,Math.max(1,Number(d.position.loadedCount)||1))};
        if(identifier(d.position.oldestId,512))result.dialog.position.oldestId=d.position.oldestId;
      }else if(d.position?.atBottom===true)result.dialog.position={atBottom:true};
    }
    return result;
  }
  async function readWork(tenant,user){
    const owner=workOwner(tenant,user);if(!owner)return null;
    await activation;
    try{return await scoped(owner,'readonly',(tx,set)=>{
      const req=tx.objectStore('session').get('resume-v1');
      req.onsuccess=()=>{const state=req.result;if(state&&Date.now()>=state.at&&Date.now()-state.at<workLife)set(cleanWork(state.work));};
    })||null;}catch{return null;}
  }
  async function saveWork(tenant,user,work){
    const owner=workOwner(tenant,user);if(!owner)return;
    const changes=work===null?null:cleanWork(work);
    if(work!==null&&!changes)return;
    await activation;
    try{await scoped(owner,'readwrite',tx=>{
      const session=tx.objectStore('session');
      if(changes===null){session.delete('resume-v1');return;}
      const req=session.get('resume-v1');
      req.onsuccess=()=>{
        const previous=req.result,now=Date.now();
        const compatible=previous&&now>=previous.at&&now-previous.at<workLife;
        session.put({at:now,work:{...(compatible?cleanWork(previous.work):null),...changes}},'resume-v1');
      };
    });}catch{}
  }
  function peek(kind,key,tenant,user) {
    const owner=active;
    if(!owner||owner.tenant!==String(tenant)||owner.user!==String(user))return;
    const id=JSON.stringify([owner.tenant,owner.user,kind,key]),warm=recent.get(id)||manifests.get(id);
    if(warm&&warm.owner===owner&&warm.generation===owner.generation&&Date.now()-warm.meta.time<1800000)return warm;
  }
  async function lookup(kind, key, tenant, user) {
    const owner = active;
    if (!owner || owner.tenant !== String(tenant) || owner.user !== String(user)) return null;
    const id = JSON.stringify([owner.tenant, owner.user, kind, key]);
    await activation;
    try {
      return await scoped(owner, 'readonly', (tx, set) => {
        const req = tx.objectStore('keys').get(id);
        req.onsuccess = () => {
          const meta=req.result;
          set({owner,id,generation:owner.generation,kind,meta:kind==='page'&&Date.now()-meta?.time>=1800000?null:meta});
        };
      }) || null;
    } catch { return null; }
  }
  async function read(hit) {
    if (!hit?.meta || hit.owner!==active || hit.generation!==hit.owner.generation) return;
    if(hit.rows)return structuredClone(hit.rows);
    try {
      return await scoped(hit.owner, 'readonly', (tx, set) => {
        const req = tx.objectStore('values').get(hit.id);
        req.onsuccess = () => {
          if (req.result?.version === hit.meta.version) set(req.result.value);
        };
      },hit.generation);
    } catch { /* Eviction falls back to the regular online read. */ }
  }
  async function write(hit, proof, value, bytes) {
    if (!hit || hit.owner!==active || hit.generation!==hit.owner.generation || bytes <= 0 || bytes > budget) return;
    try {
      await scoped(hit.owner, 'readwrite', tx => {
        const keys = tx.objectStore('keys'), values = tx.objectStore('values'), req = keys.getAll();
        req.onsuccess = () => {
          const rows = req.result.filter(row => row.id !== hit.id).sort((a,b)=>b.time-a.time);
          let size = bytes;
          for (const [index,row] of rows.entries()) {
            if (index + 1 >= maxEntries || size + row.bytes > budget) {
              keys.delete(row.id); values.delete(row.id);recent.delete(row.id);manifests.delete(row.id);
            } else size += row.bytes;
          }
          const version = crypto.randomUUID(),meta={id:hit.id, proof, version, bytes, time:Date.now()};
          keys.put(meta, hit.id);
          values.put({version, value}, hit.id);
          if(hit.kind==='page')manifests.set(hit.id,{owner:hit.owner,id:hit.id,generation:hit.generation,kind:hit.kind,meta});
          if(hit.kind==='page'&&bytes<=65536){
            recent.delete(hit.id);recent.set(hit.id,{...hit,meta,rows:value});
            if(recent.size>32)recent.delete(recent.keys().next().value);
          }
        };
      },hit.generation);
    } catch { /* Includes a full disk or private-mode quota. */ }
  }
  async function fetchMedia(url,options,tenant,user){
    const target=new URL(url,location.origin),key=new URLSearchParams(target.search);
    const eligible=target.origin===location.origin&&target.pathname==='/api/platform/crm/chat/attachment'&&
      key.get('expected_tenant_id')===String(tenant)&&key.get('expected_user_id')===String(user)&&
      key.has('channel_id')&&key.has('conversation_id')&&/^[a-f0-9]{64}$/.test(key.get('expected_media_version')||'');
    for(const flag of ['cache_only','auto_preview','download'])key.delete(flag);
    key.sort();
    const hit=eligible?await lookup('media',key.toString(),tenant,user):null;
    const request=tag=>fetch(url,{...options,...(tag?{headers:{...options.headers,'If-None-Match':tag}}:{})});
    let response=await request(hit?.meta?.proof);
    if(response.status===304){
      const stored=response.headers.get('ETag')===hit?.meta?.proof&&await read(hit);
      if(stored?.blob?.size)return {response,stored,hit};
      response=await request();
    }
    if(hit&&[401,403].includes(response.status))revoke();
    else if(hit?.meta&&[404,410].includes(response.status)){
      // The attachment can expire independently of access to its conversation.
      await scoped(hit.owner,'readwrite',tx=>{
        const keys=tx.objectStore('keys'),current=keys.get(hit.id);
        current.onsuccess=()=>{
          if(current.result?.version!==hit.meta.version)return;
          keys.delete(hit.id);tx.objectStore('values').delete(hit.id);
        };
      },hit.generation).catch(()=>{});
    }
    return {response,hit};
  }
  window.tenantDialogOnlineCache = {lookup, peek, read, write, fetchMedia, revoke, observeSources,
    startCheck, grant, permission, remaining, readWork, saveWork, flushed:()=>activation};
})();
