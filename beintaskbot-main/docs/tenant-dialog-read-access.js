/* Read proof is memory-only. IndexedDB stores scoped snapshots, never authority. */
(() => {
  const endpoint='/api/platform/dialogs/read-access',renewAt=7000,hard=15000;
  const proofs=new Map(),legacyRoutes=new Set(),disabled=new Set();
  let current=null;
  const profile=()=>window.tenantProfileSnapshot;
  const providerKey=(member,provider)=>JSON.stringify([String(member?.tenant_id),String(member?.telegram_id),provider]);
  function enabled(provider){
    return !disabled.has(providerKey(profile()?.member,provider))
      && profile()?.capabilities?.dialog_read_access_providers?.includes(provider)===true
      &&!!window.tenantDialogOnlineCache;
  }
  const normalize=route=>({provider:route.provider,channel_id:String(route.channel_id||''),
    conversation_id:String(route.conversation_id||''),lead_id:Number(route.lead_id)});
  const keyFor=(member,route)=>JSON.stringify([String(member.tenant_id),String(member.telegram_id),normalize(route)]);
  function eligible(member,route){return !!member&&enabled(route.provider)&&!legacyRoutes.has(keyFor(member,route));}
  function preferLegacy(member,route){
    legacyRoutes.add(keyFor(member,route));
    while(legacyRoutes.size>64)legacyRoutes.delete(legacyRoutes.values().next().value);
  }
  function start(member,route,callbacks={}){
    const cache=window.tenantDialogOnlineCache;
    route=normalize(route);
    if(!eligible(member,route))return null;
    const key=keyFor(member,route),cacheKey='independent-history-v1:'+key;
    if(current?.key===key)return current;
    current?.close();
    let proof=proofs.get(key),flight=null,closed=false,retry=0,renew,expiry,state='pending';
    let requester=null;
    const clear=()=>{clearTimeout(renew);clearTimeout(expiry);};
    const valid=()=>!closed&&current===view&&!!proof&&cache.remaining(proof.check)>0;
    const remaining=()=>valid()?cache.remaining(proof.check):0;
    const forget=()=>{proofs.delete(key);proof=null;};
    const terminal=(reason)=>{
      clear();forget();state=reason;view.close();
      callbacks.onLost?.(reason);
      if(reason==='denied')cache.revoke(); // Existing profile-scoped purge and cross-tab signal.
      return reason;
    };
    const expire=()=>{
      if(closed||valid()||state!=='allowed')return;
      state='expired';
      callbacks.onLost?.('expired');
    };
    function schedule(){
      clear();
      const left=remaining();
      if(left>0)expiry=setTimeout(expire,Math.ceil(left));
      const delay=left>0?Math.max(0,left-(hard-renewAt)):Math.min(4500,1000*(1+retry));
      renew=setTimeout(()=>void request(),delay);
    }
    function request(){
      if(closed)return Promise.resolve(state);
      if(flight)return flight;
      if(document.hidden||navigator.onLine===false||!enabled(route.provider)){
        if(!enabled(route.provider))return Promise.resolve(terminal('legacy'));
        return Promise.resolve(state);
      }
      const check=cache.startCheck();
      requester=new AbortController();
      const timeout=setTimeout(()=>requester?.abort(),6000);
      flight=(async()=>{
        try{
          const response=await fetch(endpoint,{method:'POST',credentials:'same-origin',cache:'no-store',priority:'high',
            signal:requester.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({
              route,expected_tenant_id:String(member.tenant_id),expected_user_id:String(member.telegram_id)})});
          const data=await response.json();
          if(closed)return state;
          if(response.status===409&&['disabled','legacy_route'].includes(data?.error)){
            if(data.error==='disabled'){
              disabled.add(providerKey(member,route.provider));
              while(disabled.size>16)disabled.delete(disabled.values().next().value);
            }else preferLegacy(member,route);
            return terminal('legacy');
          }
          if([401,403,404,409].includes(response.status))return terminal('denied');
          if(!response.ok||data?.read_window_ms!==hard||!/^[a-f0-9]{64}$/.test(data?.scope||'')||document.hidden||!check.owner||!cache.remaining(check)){
            retry++;expire();return state;
          }
          if(proof&&proof.scope!==data.scope)return terminal('denied');
          const wasVisible=valid();
          proof={scope:data.scope,check,routeRevision:/^[a-f0-9]{64}$/.test(data.route_revision||'')?data.route_revision:null};state='allowed';retry=0;proofs.set(key,proof);
          while(proofs.size>24)proofs.delete(proofs.keys().next().value);
          if(!wasVisible)queueMicrotask(()=>{if(valid())callbacks.onGrant?.();});
          return state;
        }catch{if(!closed){retry++;expire();}return state;}
        finally{
          clearTimeout(timeout);flight=null;requester=null;
          if(!closed){
            if(retry&&valid()){
              clear();
              const left=remaining();
              expiry=setTimeout(expire,Math.ceil(left));
              renew=setTimeout(()=>void request(),Math.min(4500,1000*(1+retry)));
            }else schedule();
          }
        }
      })();
      return flight;
    }
    const view={key,route,
      allows:scope=>valid()&&(!scope||scope===proof.scope),
      routeRevision:()=>valid()?proof.routeRevision:null,
      state:()=>state,
      resume(){if(valid())schedule();else if(state==='allowed')expire();else void request();},
      ready:()=>valid()?Promise.resolve('allowed'):retry&&!flight?Promise.resolve(state):request(),
      cachedNow(){
        if(document.hidden||!valid())return;
        const hit=cache.peek('page',cacheKey,member.tenant_id,member.telegram_id);
        if(hit?.meta?.proof===proof.scope&&hit.rows?.independent_read_scope===proof.scope)
          return structuredClone(hit.rows);
      },
      async cached(){
        const memory=view.cachedNow();
        if(memory)return memory;
        if(document.hidden||!valid())return;
        const grantScope=proof.scope;
        const hit=cache.peek('page',cacheKey,member.tenant_id,member.telegram_id)||
          await cache.lookup('page',cacheKey,member.tenant_id,member.telegram_id);
        if(!view.allows(grantScope)||hit?.meta?.proof!==grantScope)return;
        const value=await cache.read(hit);
        if(view.allows(grantScope)&&value?.independent_read_scope===grantScope)return value;
      },
      async save(value){
        if(!value?.independent_read_scope||!view.allows(value.independent_read_scope))return;
        const hit=cache.peek('page',cacheKey,member.tenant_id,member.telegram_id)||
          await cache.lookup('page',cacheKey,member.tenant_id,member.telegram_id);
        if(!view.allows(value.independent_read_scope))return;
        const raw=JSON.stringify(value);
        if(raw.length<=65536)await cache.write(hit,value.independent_read_scope,JSON.parse(raw),raw.length*2+256);
      },
      close(){
        if(closed)return;closed=true;clear();requester?.abort();
        if(current===view)current=null;
      }
    };
    current=view;
    if(valid()){state='allowed';schedule();}
    else{proof=null;void request();}
    return view;
  }
  window.tenantDialogReadAccess={enabled,eligible,preferLegacy,start};
  document.addEventListener('tenant-dialog-read-window-ended',event=>{
    proofs.clear();
    const view=current;view?.close();
  });
  document.addEventListener('tenant-auth-invalid',()=>{proofs.clear();legacyRoutes.clear();disabled.clear();current?.close();});
})();
