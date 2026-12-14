const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('docs/tenant-chat-attachments.js','utf8');
assert.match(source,/function audioPlayer/, 'voice notes must use the compact lazy audio player');
assert.match(source,/preload='metadata'/, 'video metadata must not be eagerly downloaded');
assert.match(source,/data-media-preview/, 'decoded previews must be removable when tenant or dialog changes');
assert.match(source,/expected_tenant_id:member\.tenant_id/, 'each media request must stay tenant scoped');
function control(properties){
  const attributes=new Map();
  return {...properties,setAttribute(name,value){attributes.set(name,String(value));},getAttribute(name){return attributes.get(name)??null;}};
}
function fixture({provisional=false,automaticPhoto=false,linked=false,task=false,kind="image"}={}){
  const events={},calls=[],revoked=[],hosts=[],controls=new Map();let response,downloadClicks=0;
  const attachmentSelector='#chatRows [data-chat-attachment], [data-learning-chat] [data-chat-attachment], [data-support-dialog-history] [data-chat-attachment], .task-chat-transcript [data-linked-task-id][data-chat-attachment]';
  const rect=()=>({top:10,bottom:110,left:0,right:300,width:300,height:100});
  const shell={dataset:{dialogKey:'connect:channel:conversation:7'},getBoundingClientRect:rect};
  const ancestor=selector=>selector==='[data-cache-provisional="true"]'?(provisional?shell:null):[...(linked?['.deal-linked-transcript']:[]),...(task?['.task-chat-transcript','.task-dialog-layout:not([hidden])']:[]),...(!linked&&!task?['#chatRows','#chatRows,[data-support-dialog-history]']:[]),'[data-dialog-key]','#view-dialogs.active,.deal-linked-dialog:not([hidden]),#supportDetail:not([hidden]),.task-linked-dialog-content:not([hidden])'].includes(selector)?shell:null;
  shell.closest=ancestor;
  const makeHost=id=>{
    const button=control({disabled:false,hidden:false,dataset:{},isConnected:true,click(){return this.onclick?.();},closest:selector=>host.closest(selector)});
    const menuLoad={dataset:{},disabled:false,hidden:false,textContent:'Load file',closest:selector=>selector==='details'?{removeAttribute(){}}:host.closest(selector)};const downloadButton=control({disabled:false,dataset:{mediaDownload:'/api/platform/crm/chat/attachment?download=1'},isConnected:true,click(){return this.onclick?.();},closest:selector=>host.closest(selector)});
    const status={textContent:''};
    const host={dataset:{chatAttachment:id,connectMedia:'true',attachmentLeadId:'1002',channelId:'channel',conversationId:'conversation',...(task?{linkedTaskId:'aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa'}:{}),...(automaticPhoto?{mediaKind:kind,mediaVersion:'a'.repeat(64)}:{})},isConnected:true,children:[],getBoundingClientRect:rect,
      closest:selector=>['[data-chat-attachment]','.operator-media-card'].includes(selector)?host:ancestor(selector),
      querySelector:selector=>selector==='button' || selector==='button[data-media-open]' || selector==='[data-media-open]'?button:selector==='[role="status"]'||selector==='[data-media-load-status]'?status:selector==='[data-media-menu-load]'?menuLoad:selector==='[data-media-download]'?downloadButton:selector==='[data-media-preview]'?host.children.find(node=>node.dataset?.mediaPreview&&!node.removed)||null:null,
      querySelectorAll:selector=>selector==='button[data-media-open]'?[button]:[],append(node){this.children.push(node);},insertBefore(node){this.children.push(node);},
    };
    menuLoad.onclick=null;hosts.push(host);controls.set(host,{downloadButton});return {host,button,status,menuLoad,downloadButton};
  };
  const primary=makeHost('message-id'),{host,button,status,menuLoad,downloadButton}=primary;
  const nodes={closeModal:{addEventListener(name,fn){events['close:'+name]=fn;}},dealModal:{addEventListener(name,fn){events['modal:'+name]=fn;}}};
  class LocalURL extends URL{}LocalURL.createObjectURL=()=> 'blob:local';LocalURL.revokeObjectURL=url=>revoked.push(url);
  const env={Set,URL:LocalURL,URLSearchParams,Blob,AbortController,setTimeout,clearTimeout,innerWidth:390,innerHeight:780,
    document:{hidden:false,addEventListener:(name,fn)=>events[name]=fn,getElementById:id=>nodes[id],
      querySelectorAll:selector=>{const live=hosts.filter(host=>host.isConnected);return selector==='[data-media-download]'?live.map(host=>controls.get(host).downloadButton):(selector===(linked?'.deal-linked-transcript [data-chat-attachment]':attachmentSelector)||['[data-chat-attachment]','#chatRows [data-chat-attachment]'].includes(selector))?live:[];},createElement:tag=>({tagName:tag.toUpperCase(),dataset:{},remove(){this.removed=true;},click(){downloadClicks++;}})},
    window:{addEventListener:(name,fn)=>events['window:'+name]=fn,tenantI18n:{t:key=>key==='mediaRetryAfter'?'Try again in {seconds} seconds.':key==='mediaBusy'?'Other attachments are loading. Try again when they finish.':''}},
    fetch:async(url,options)=>{if(url==='/api/platform/me')return {ok:true,json:async()=>({member:{tenant_id:'company',telegram_id:20}})};calls.push({url,options});return response();}};
  vm.runInNewContext(source,env);
  events['tenant-profile']({detail:{member:{tenant_id:'company',telegram_id:20}}});
  events['tenant-chat-open']({detail:{lead_id:7}});events['tenant-chat-loaded']({detail:{}});
  const good=()=>({ok:true,headers:{get:name=>name==='Content-Type'?'image/png':'3'},body:{getReader:()=>{
    let once=false;return {read:async()=>once?{done:true}:(once=true,{done:false,value:new Uint8Array([1,2,3])}),cancel:async()=>{}};}}});
  response=async()=>good();
  return {events,calls,revoked,host,button,status,menuLoad,downloadButton,hosts,makeHost,downloadClicks:()=>downloadClicks,window:env.window,setProvisional:value=>provisional=value,setResponse:fn=>response=fn,good};
}
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  for(const surface of [{linked:true},{task:true}]){
    for(const kind of ['image','audio','video']){
      const cache=fixture({...surface,automaticPhoto:true,kind});
      cache.setResponse(async()=>({ok:true,status:204,headers:{get:()=>null}}));
      await flush();await flush();
      assert.equal(cache.calls.length,1,kind+' probes the cache without an upstream fetch');
      const query=new URL(cache.calls[0].url,'https://fixture.test').searchParams;
      assert.equal(query.get('cache_only'),'1');
      assert.equal(query.get('channel_id'),'channel');
      assert.equal(query.get('conversation_id'),'conversation');
      assert.equal(query.has('linked_task_id'),!!surface.task);
    }
  }
  const linked=fixture({linked:true});
  await linked.button.onclick();
  assert.equal(linked.host.children[0].tagName,'IMG','linked deal transcript binds the existing media loader');
  assert.match(linked.calls[0].url,/lead_id=1002.*channel_id=channel.*conversation_id=conversation/);
  let f=fixture();f.host.dataset.attachmentLeadId='1002';assert.equal(f.calls.length,0);await f.button.onclick();
  assert.equal(f.calls.length,1);assert.equal(f.calls[0].options.credentials,'same-origin');assert.equal(f.calls[0].options.cache,'no-store');assert.ok(f.calls[0].url.includes('message_id=message-id'));assert.ok(f.calls[0].url.includes('lead_id=1002'));
  assert.ok(!f.calls[0].url.includes('drive-'));assert.equal(f.host.children[0].tagName,'IMG');
  assert.equal(f.button.hidden,true);assert.equal(f.button.getAttribute('aria-busy'),'false');assert.equal(f.status.textContent,'');
  f.events['close:click']();assert.deepEqual(f.revoked,['blob:local']);
  f=fixture();
  const passiveHost=selector=>selector==='[data-owner-overview-read-only]'?{}:null;
  f.host.closest=passiveHost;
  await f.button.onclick();
  assert.equal(f.calls.length,1);assert.match(f.calls[0].url,/owner_overview=1/);
  f.host.isConnected=false;
  const reopened=f.makeHost('message-id');reopened.host.closest=passiveHost;
  f.events['tenant-chat-loaded']({detail:{}});
  f.setResponse(async()=>({ok:false,status:404,headers:{get:()=>null},json:async()=>({error:'access removed'})}));
  await reopened.button.onclick();
  assert.equal(f.calls.length,2,'passive previews must never reuse a blob instead of reauthorizing');
  assert.equal(reopened.host.children.length,0);
  f=fixture();f.setResponse(async()=>({ok:false,status:503,headers:{get:()=>null},json:async()=>({error:'Fayl yüklənmədi.'})}));
  await f.button.onclick();assert.ok(f.status.textContent.includes('Fayl yüklənmədi'));assert.equal(f.button.disabled,false);
  f=fixture();let resolve;f.setResponse(()=>new Promise(r=>resolve=r));
  const pending=f.button.onclick();await flush();f.events['tenant-chat-loaded']({detail:{}});
  assert.equal(f.button.getAttribute('aria-busy'),'true');assert.equal(f.button.disabled,true);assert.equal(f.menuLoad.disabled,true);
  await f.button.onclick();assert.equal(f.calls.length,1,'rebinding an in-flight card must preserve singleflight');
  f.events['tenant-chat-open']({detail:{lead_id:8}});resolve(f.good());await pending;
  assert.equal(f.host.children.length,0);assert.equal(f.calls[0].options.signal.aborted,true);
  f=fixture();f.setResponse(()=>new Promise(r=>resolve=r));const switched=f.button.onclick();await flush();
  f.events['tenant-profile']({detail:{member:{tenant_id:'other',telegram_id:21}}});resolve(f.good());await switched;
  assert.equal(f.host.children.length,0);
  f=fixture();f.setResponse(async()=>({ok:false,status:429,headers:{get:()=> '60'},json:async()=>({})}));await f.button.onclick();assert.equal(f.calls.length,1);assert.match(f.status.textContent,/60/);assert.equal(f.menuLoad.textContent,'Retry loading');assert.equal(f.menuLoad.disabled,false);await f.window?.tenantDownloadAttachment?.(f.downloadButton,f.downloadButton.dataset.mediaDownload,f.status);assert.equal(f.calls.length,1,'download shares the same per-attachment Retry-After cooldown');
  for(const statusCode of [403,404,410,413,415]){f=fixture();f.setResponse(async()=>({ok:false,status:statusCode,headers:{get:()=>null},json:async()=>({error:'not available'})}));await f.button.onclick();assert.equal(f.button.disabled,true,`${statusCode} blocks futile retry from the card`);assert.equal(f.menuLoad.disabled,true,`${statusCode} disables retry in the menu`);f=fixture();f.setResponse(async()=>({ok:false,status:statusCode,headers:{get:()=>null},json:async()=>({error:'not available'})}));await f.window.tenantDownloadAttachment(f.downloadButton,f.downloadButton.dataset.mediaDownload,f.status);assert.equal(f.downloadButton.disabled,true,`${statusCode} keeps futile download retry disabled after request completion`);}
  f=fixture();f.setResponse(async()=>({ok:false,status:503,headers:{get:()=>null},json:async()=>({error:'temporarily unavailable'})}));await f.button.onclick();assert.equal(f.menuLoad.disabled,false,'503 leaves a manual retry available');assert.equal(f.menuLoad.textContent,'Retry loading');
  f=fixture();let release=[];f.setResponse(()=>new Promise(resolve=>release.push(resolve)));const second=f.makeHost('second'),third=f.makeHost('third');f.events['tenant-chat-loaded']({detail:{}});const one=f.button.onclick(),two=second.button.onclick();await flush();assert.equal(f.calls.length,2);await third.button.onclick();assert.equal(f.calls.length,2,'third Connect request is held at the safe concurrency cap');assert.match(third.status.textContent,/Other attachments/);release.forEach(resolve=>resolve(f.good()));await Promise.all([one,two]);
  f=fixture({provisional:true,automaticPhoto:true});await flush();
  for(const event of ['tenant-profile','window:online','visibilitychange']){
    f.events[event]({detail:{member:{tenant_id:'company',telegram_id:20}}});await flush();
    assert.equal(f.button.onclick,undefined,`${event} must not bind provisional media`);
    assert.equal(f.downloadButton.onclick,undefined,`${event} must not bind provisional downloads`);
    assert.equal(f.host._photoCacheLoad,undefined,`${event} must not queue provisional photos`);
    assert.equal(f.calls.length,0,`${event} must not acquire provisional media`);
  }
  await f.button.click();await f.downloadButton.click();assert.equal(f.calls.length,0);assert.equal(f.downloadClicks(),0);
  f.setProvisional(false);f.events['tenant-chat-loaded']({detail:{}});await flush();
  assert.equal(typeof f.button.onclick,'function');assert.equal(typeof f.downloadButton.onclick,'function');
  assert.equal(f.calls.length,1,'fresh media binds and acquires once after provisional state is removed');
  assert.match(f.calls[0].url,/cache_only=1/);assert.equal(f.host.children[0].tagName,'IMG');
  f.events['visibilitychange']();await flush();assert.equal(f.calls.length,1,'rebinding the loaded photo must not duplicate acquisition');
  f.setResponse(async()=>({ok:false,status:404,headers:{get:()=>null},json:async()=>({error:'access removed'})}));await f.downloadButton.click();
  assert.equal(f.calls.length,2);assert.match(f.calls[1].url,/download=1/);assert.equal(f.downloadButton.disabled,true);
  console.log('PASS: explicit media load, Connect concurrency cap, shared 429 cooldown, identity binding, double click, error, close, stale response and provisional media protection.');
})().catch(error=>{console.error(error);process.exitCode=1;});
