/* Page-local request sharing. Nothing is persisted across authentication/navigation. */
(()=>{
  const nativeFetch=window.fetch.bind(window),pending=new Map();
  const readStarts=new WeakMap();
  let historyReads=new WeakMap(),readRevision=0;
  let generation=0,scope='',profileResponse=null,profileUntil=0,profileKey='';
  const fingerprint=data=>JSON.stringify([data?.member?.tenant_id,data?.member?.telegram_id,data?.member?.role,data?.member?.active,data?.member?.department_id,data?.member?.permissions,data?.capabilities,data?.role_permissions]);
  function clearReads(){readRevision++;pending.clear();historyReads=new WeakMap();profileResponse=null;profileUntil=0;}
  function reset(){generation++;clearReads();}
  let authPending=false;
  document.addEventListener('tenant-profile',event=>{const next=fingerprint(event.detail);if(scope&&next!==scope)reset();scope=next;authPending=false;});
  function invalidateAuth(){reset();scope='';window.tenantProfileSnapshot=null;document.dispatchEvent(new CustomEvent('tenant-auth-invalid'));}
  let mobilePageFrozen=false;
  window.addEventListener('pagehide',event=>{
    mobilePageFrozen=event.persisted===true&&window.matchMedia?.('(max-width:900px)').matches===true
      &&visibleDialogs()&&window.tenantOperator?.currentDialog?.provider==='connect';
    reset();scope='';window.tenantProfileSnapshot=null;
    // Existing handlers still remove every protected snapshot and read proof.
    document.dispatchEvent(new CustomEvent('tenant-auth-invalid',{detail:{pagehide:true}}));
  });
  window.addEventListener('pageshow',event=>{
    if(!event.persisted)return;
    if(mobilePageFrozen)void verifyOnReturn().catch(()=>{});
    else location.reload();
  });
  // Guard body consumption too: a response can arrive before logout while json()
  // is still pending. Each consumer gets its own response body and epoch check.
  function scopedResponse(response,version){
    const clone=response.clone.bind(response);
    response.clone=()=>scopedResponse(clone(),version);
    for(const method of ['json','text','blob','arrayBuffer','formData']){
      const read=response[method].bind(response);
      response[method]=async()=>{const value=await read();if(version!==generation)throw new Error('Request scope changed');return value;};
    }
    return response;
  }
  let revalidation=null;
  function pendingAuth(){authPending=true;document.dispatchEvent(new CustomEvent('tenant-auth-pending'));}
  function isTenantAuthFailure(response,url){
    return (response.status===401&&response.headers?.get('X-Tenant-Auth-Source')!=='operator')||
      (url.pathname==='/api/platform/me'&&response.status===403);
  }
  function revalidateProfile(){
    if(revalidation)return revalidation;
    pendingAuth();reset();
    revalidation=(async()=>{try{
      if(window.tenantReloadProfile)return await window.tenantReloadProfile();
      const response=await window.fetch('/api/platform/me',{credentials:'same-origin'}),data=await response.json();
      if(!response.ok||!data?.success||!data.member)throw new Error('Authentication required');
      window.tenantProfileSnapshot=data;document.dispatchEvent(new CustomEvent('tenant-profile',{detail:data}));return data;
    }catch(error){invalidateAuth();throw error;}finally{revalidation=null;}})();
    return revalidation;
  }
  let dialogRevalidation=null,lastFocusCheck=null;
  const visibleDialogs=()=>document.getElementById?.('view-dialogs')?.classList.contains('active');
  const visibleCrmList=()=>['deals','tasks','customers','companies','support','hot_orders'].some(view=>document.getElementById?.('view-'+view)?.classList.contains('active'));
  const visibleProfile=()=>document.getElementById?.('view-profile')?.classList.contains('active');
  // A routine focus check still reads fresh authorization without tearing
  // down the open profile editor before an actual scope change is known.
  const canKeepView=()=>!authPending&&(visibleCrmList()||visibleProfile()||visibleDialogs()&&!window.tenantOperator?.resolvingCaseLink)&&window.tenantProfileSnapshot?.member?.active===true;
  function verifyOnReturn(){
    if(revalidation)return revalidation;
    const resumedPage=mobilePageFrozen;
    if(!resumedPage&&!canKeepView())return revalidateProfile();
    if(dialogRevalidation)return dialogRevalidation;
    if(resumedPage&&(document.hidden||navigator.onLine===false))return Promise.resolve();
    if(lastFocusCheck?.generation===generation&&Date.now()-lastFocusCheck.at<500)return Promise.resolve();
    let version=generation;
    const keepCrmList=visibleCrmList(),keepDialogs=visibleDialogs();
    let transientFailure=false;
    // This read must be fresh, independent of the startup profile cache, and
    // must not publish if logout or a foreground reauthorization won the race.
    dialogRevalidation=(async()=>{
      try{
        // A transport failure cannot establish a logout or a change of rights.
        transientFailure=resumedPage||keepCrmList||keepDialogs;
        const response=await nativeFetch('/api/platform/me',{credentials:'same-origin',cache:'no-store',
          signal:window.AbortSignal?.timeout?.(8000)});
        transientFailure=(resumedPage||keepCrmList||keepDialogs)&&(response.status>=500||response.status===429||response.status===408);
        const data=await response.json();
        if(version!==generation)return;
        if(!response.ok||data?.success!==true||data.member?.active!==true)throw new Error('Authentication required');
        const previous=window.tenantProfileSnapshot;
        if(fingerprint(previous)!==fingerprint(data)){pendingAuth();reset();version=generation;}
        else clearReads();
        if(JSON.stringify(previous)!==JSON.stringify(data)){
          if(window.tenantApplyProfile)window.tenantApplyProfile(data);
          else{
            window.tenantProfileSnapshot=data;
            document.dispatchEvent(new CustomEvent('tenant-profile',{detail:data}));
          }
        }
        if(resumedPage){mobilePageFrozen=false;document.dispatchEvent(new Event('tenant-mobile-page-restored'));}
        if(keepCrmList&&visibleCrmList()&&!document.hidden)
          document.dispatchEvent(new CustomEvent('tenant-crm-reauthorized'));
        if(visibleDialogs()&&!document.hidden)document.dispatchEvent(new CustomEvent('tenant-dialog-reauthorized'));
        lastFocusCheck={at:Date.now(),generation};
      }catch(error){
        if(version===generation){
          if(!transientFailure){mobilePageFrozen=false;invalidateAuth();}
          else if(visibleCrmList())document.dispatchEvent(new CustomEvent('tenant-crm-refresh-failed'));
          else if(visibleDialogs())document.dispatchEvent(new CustomEvent('tenant-dialog-refresh-failed'));
        }
        throw error;
      }
      finally{dialogRevalidation=null;}
    })();
    return dialogRevalidation;
  }
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden){lastFocusCheck=null;if(!canKeepView())pendingAuth();}
    else void verifyOnReturn().catch(()=>{});
  });
  window.addEventListener('focus',()=>{if(!document.hidden)void verifyOnReturn().catch(()=>{});});
  window.addEventListener('online',()=>{if(mobilePageFrozen)void verifyOnReturn().catch(()=>{});});
  window.tenantRequestCoordinator={reset,invalidateAuth,revalidateProfile,readRevision:()=>readRevision,readStart:response=>readStarts.get(response)};
  window.fetch=function(input,options={}){
    const url=new URL(typeof input==='string'?input:input?.url||String(input),location.href);
    const method=String(options.method||input?.method||'GET').toUpperCase();
    if(url.origin!==location.origin||!url.pathname.startsWith('/api/platform/'))return nativeFetch(input,options);
    // This same-origin POST is only a read confirmation. It must not
    // invalidate unrelated history/list flights or extend another session.
    if(method==='POST'&&url.pathname==='/api/platform/dialogs/read-access'){
      const version=generation;
      return nativeFetch(input,options).then(response=>{
        if(version!==generation)throw new Error('Request scope changed');
        if(isTenantAuthFailure(response,url)){invalidateAuth();return response;}
        return scopedResponse(response,version);
      });
    }
    if(method!=='GET'){
      const changesAccount=['/api/platform/logout','/api/platform/workspace/switch'].includes(url.pathname);
      const key=(()=>{
        if(method!=='POST')return null;
        if(url.pathname==='/api/platform/workflow')return 'workflow';
        if(url.pathname==='/api/platform/notification-preferences')return 'notifications';
        if(url.pathname!=='/api/platform/companies/manage')return null;
        try{
          const data=JSON.parse(options.body||'{}');
          return data.action==='summary_language'?'companies:summary':
            data.action==='rename'&&data.tenant_id?'companies:'+data.tenant_id:null;
        }catch{return null;}
      })();
      const scopedWrite=key&&window.tenantProfileSettingsWrite?.(key),writeVersion=generation;
      if(changesAccount)invalidateAuth();else clearReads();
      return nativeFetch(input,options).then(async response=>{
        clearReads();if(isTenantAuthFailure(response,url))invalidateAuth();
        if(scopedWrite&&response.ok&&writeVersion===generation){
          const result=await response.clone().json().catch(()=>null);
          if(writeVersion===generation&&result?.success===true)scopedWrite();
        }
        if(changesAccount)await window.tenantDialogOnlineCache?.flushed();
        return response;
      });
    }
    // Cancelable transcript reads may share only inside the exact same
    // operator-route lifetime. Other signals remain independent.
    const dialogHistory=options.dialogHistoryRead===true&&options.signal&&
      url.pathname==='/api/platform/ai/dialogs/history';
    const headers=new Headers(options.headers||input?.headers||{});
    if(headers.get('content-type')==='application/json')headers.delete('content-type');
    const share=typeof input==='string'&&(!options.signal||dialogHistory)&&!headers.has('authorization')&&options.credentials!=='omit'&&(
      url.pathname==='/api/platform/me'||(/^\/api\/platform\/crm\/(deals|sync)$/.test(url.pathname)&&!url.searchParams.has('refresh')&&!url.searchParams.has('full'))||/^\/api\/platform\/ai\/(dialogs|agents)(\/|$)/.test(url.pathname)||/^\/api\/platform\/crm\/native\/(tasks|deals|contacts|companies)$/.test(url.pathname));
    if(!share)return nativeFetch(input,options).then(response=>{
      if(dialogHistory&&options.signal.aborted)throw options.signal.reason;
      if(isTenantAuthFailure(response,url))invalidateAuth();
      return response;
    });
    const isProfile=url.pathname==='/api/platform/me',key=JSON.stringify([url.href,options.credentials||'same-origin',[...headers.entries()].sort(),options.mode||'cors',options.redirect||'follow',options.integrity||'',options.referrer||'',options.referrerPolicy||'']);
    if(isProfile&&profileResponse&&profileKey===key&&Date.now()<profileUntil)return Promise.resolve(scopedResponse(profileResponse.clone(),generation));
    let pool=pending;
    if(dialogHistory){
      if(options.signal.aborted)return Promise.reject(options.signal.reason);
      pool=historyReads.get(options.signal);
      if(!pool){pool=new Map();historyReads.set(options.signal,pool);}
    }
    let request=pool.get(key);
    const pendingStart=readStarts.get(request);
    if(pendingStart&&Math.max(performance.now()-pendingStart.start,Date.now()-pendingStart.wall)>=15000)request=null;
    if(!request){
      const version=generation;
      const readStart=headers.get('x-dialog-cache')==='1'&&url.pathname.endsWith('/dialogs/history')
        ?{start:performance.now(),wall:Date.now()}:null;
      request=nativeFetch(input,{...options,cache:'no-store'}).then(async response=>{
        if(dialogHistory&&options.signal.aborted)throw options.signal.reason;
        if(version!==generation)throw new Error('Request scope changed');
        if(isTenantAuthFailure(response,url)){invalidateAuth();return response;}
        // Only the short bootstrap burst reuses a completed profile; later visits reauthorize.
        if(isProfile&&response.ok){
          const data=await response.clone().json().catch(()=>null);
          if(version!==generation)throw new Error('Request scope changed');
          if(data?.success&&data?.member&&pending.get(key)===request){profileResponse=response.clone();profileKey=key;profileUntil=Date.now()+1000;}
        }
        return response;
      }).finally(()=>{if(pool.get(key)===request)pool.delete(key);});
      pool.set(key,request);
      if(readStart)readStarts.set(request,readStart);
    }
    const version=generation;
    return request.then(response=>{
      if(dialogHistory&&options.signal.aborted)throw options.signal.reason;
      if(version!==generation)throw new Error('Request scope changed');
      const copy=scopedResponse(response.clone(),version);
      if(readStarts.has(request))readStarts.set(copy,readStarts.get(request));
      return copy;
    });
  };
})();
