/* Bounded visible photo/audio/video reads and explicit downloads. No provider URLs in the DOM. */
(() => {
  let member, lead, epoch=0, profileRevision=0;
  const active=new Set(), urls=new Set(), previews=new Map(), retryUntil=new Map(), pendingKeys=new Map();
  const AUDIO_INTENT_KEY='tenant.audio-reload-intent.v1',AUDIO_INTENT_TTL=3600000;
  let profilePolicy='',freshProfile=false,rememberSequence=0;
  const hash=async value=>[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value)))].map(byte=>byte.toString(16).padStart(2,'0')).join('');
  const forgetAudioIntent=()=>{try{sessionStorage.removeItem(AUDIO_INTENT_KEY);}catch{}};
  function audioIntent(){try{const value=JSON.parse(sessionStorage.getItem(AUDIO_INTENT_KEY)||'null');if(!value)return null;if(Object.keys(value).some(key=>!['v','owner','scope','source','version','expires_at','blocked','retry_until'].includes(key))||value.v!==1||!['owner','scope','source','version'].every(key=>/^[a-f0-9]{64}$/.test(value[key]||''))||!Number.isFinite(value.expires_at)||value.expires_at<=Date.now()||value.expires_at>Date.now()+AUDIO_INTENT_TTL||typeof value.blocked!=='boolean'||!Number.isFinite(value.retry_until)||value.retry_until<0){forgetAudioIntent();return null;}return value;}catch{forgetAudioIntent();return null;}}
  function writeAudioIntent(value){try{sessionStorage.setItem(AUDIO_INTENT_KEY,JSON.stringify(value));}catch{}}
  const policy=data=>JSON.stringify([identity(data?.member),data?.member?.role,data?.member?.active,data?.member?.permissions,data?.role_permissions,data?.capabilities?.modules?.dialogs]);
  async function audioBinding(host){
    if(!freshProfile||!member||member.active===false||!['audio','voice','voice_message','ptt'].includes(host.dataset.mediaKind)||!host.closest?.('#chatRows')||!/^[a-f0-9]{64}$/.test(host.dataset.mediaVersion||''))return null;
    const shell=host.closest?.('[data-dialog-key]');if(!shell)return null;
    const proof=profilePolicy,who=identity(member),current=epoch,version=host.dataset.mediaVersion;
    const [owner,scope,source]=await Promise.all([hash(proof),hash(shell.dataset.dialogKey),hash(String(host.dataset.chatAttachment||''))]);
    if(!freshProfile||proof!==profilePolicy||who!==identity(member)||current!==epoch||!host.isConnected||version!==host.dataset.mediaVersion)return null;
    return {owner,scope,source,version};
  }
  async function rememberAudio(host){if(!['audio','voice','voice_message','ptt'].includes(host.dataset.mediaKind))return;const sequence=++rememberSequence;try{await profileFetch;const binding=await audioBinding(host);if(sequence===rememberSequence&&binding&&host.dataset.mediaPreviewState==='loaded'&&host.querySelector('audio')?.getAttribute('src')&&!host.querySelector('audio')?.error)writeAudioIntent({v:1,...binding,expires_at:Date.now()+AUDIO_INTENT_TTL,blocked:false,retry_until:0});}catch{}}
  function blockAudioIntent(binding,status,retry=0){const value=audioIntent();if(!value||!binding||!['owner','scope','source','version'].every(key=>value[key]===binding[key]))return;if([403,404,410].includes(status)){forgetAudioIntent();return;}writeAudioIntent({...value,blocked:true,retry_until:Math.max(value.retry_until,retry)});}
  async function failAudio(host,binding,status,retry=0){if(!['audio','voice','voice_message','ptt'].includes(host.dataset.mediaKind))return;try{if(!binding)await profileFetch;blockAudioIntent(binding||await audioBinding(host),status,retry);}catch{}}
  async function restoreAudioCooldown(host){
    // Legacy selected-audio hints may carry a failed outcome/cooldown. They no
    // longer start an independent GET: visible audio uses the photo queue/lock.
    if(!freshProfile||!audioIntent())return true;
    try{const binding=await audioBinding(host),value=audioIntent();if(!binding||!value)return true;
      if(value.owner!==binding.owner){forgetAudioIntent();return true;}
      if(value.scope!==binding.scope||value.source!==binding.source)return true;
      if(value.version!==binding.version){forgetAudioIntent();return true;}
      if(value.retry_until>Date.now()){
        rememberRetry(host,host.querySelector('[data-media-open]'),value.retry_until);
        host.dataset.mediaPreviewState='rate_limited';
        const status=host.querySelector('[data-media-load-status]');if(status)status.textContent=text('mediaRetryAfter','Try again in {seconds} seconds.').replace('{seconds}',String(Math.ceil((value.retry_until-Date.now())/1000)));
        updateMediaMenu(host);return false;
      }
    }catch{}return true;
  }
  // One visible video can load while the photo/audio queue stays available.
  const automaticKinds=new Set(['image','audio','voice','voice_message','ptt','video','document']);
  let photoQueue=[],photoObserver,photoQueued=new WeakSet(),photoProbed=new WeakSet();
  let photoWake=null;
  const photoPending=new WeakSet(),photoAttempts=new Map(),photoCooldown=new Map();
  const automaticReads=new Set();
  const isVideo=host=>host?.dataset.mediaKind==='video';
  const transferOnlyKinds=new Set(['audio','voice','voice_message','ptt','video']);
  const transferOnly=host=>host?.dataset.connectMedia==='true'&&transferOnlyKinds.has(host.dataset.mediaKind);
  const transferLabel=()=>text('loading','Yüklənir…');
  const queueKind=host=>isVideo(host)?'video':'photos';
  const cooldownKey=host=>String(member?.tenant_id||'')+'|'+queueKind(host);
  const cooldownLeft=host=>(photoCooldown.get(cooldownKey(host))||0)-Date.now();
  const photoSource=host=>[identity(member),host.dataset.channelId,host.dataset.conversationId,host.dataset.attachmentLeadId,host.dataset.chatAttachment,host.dataset.mediaVersion,host.dataset.mediaKind].join('|');
  const playing=preview=>['AUDIO','VIDEO'].includes(preview.media?.tagName)&&preview.media.paused===false&&!preview.media.ended;
  const evictionCandidate=()=>[...previews].find(([,preview])=>!playing(preview)&&!photoVisible(preview.host))||[...previews].find(([,preview])=>!playing(preview));
  const previewRoom=()=>previews.size<3||!!evictionCandidate();
  function linkedMediaHistory(host){
    return host.closest?.('.deal-linked-transcript')||
      (host.dataset.linkedTaskId?host.closest?.('.task-chat-transcript'):null);
  }
  function photoVisible(host){
    const linked=linkedMediaHistory(host);
    const scope=host.closest?.('#chatRows,[data-support-dialog-history]')||linked;
    if(document.hidden||!freshProfile||!member||!host.isConnected||!scope||host.closest('[data-cache-provisional="true"]')||
      !host.closest('#view-dialogs.active,.deal-linked-dialog:not([hidden]),#supportDetail:not([hidden]),.task-linked-dialog-content:not([hidden])')&&!(linked&&host.closest('.task-dialog-layout:not([hidden])')))return false;
    if(document.getElementById('operatorCopilotBackdrop')?.hidden===false)return false;
    const rect=host.getBoundingClientRect(),chat=scope.getBoundingClientRect();
    return rect.width>0&&rect.height>0&&rect.bottom>Math.max(0,chat.top)&&rect.top<Math.min(innerHeight,chat.bottom)&&rect.right>0&&rect.left<innerWidth;
  }
  function photoBackpressure(host,response){
    if(response.status!==429||host?.dataset.connectMedia!=='true')return;
    const scope=cooldownKey(host);photoCooldown.set(scope,Math.max(photoCooldown.get(scope)||0,Date.now()+retryDelay(response)*1000));
  }
  function enqueuePhoto(host){
    photoQueue=photoQueue.filter(item=>photoVisible(item.host));
    if(!photoVisible(host)||photoProbed.has(host)||photoPending.has(host)||photoQueue.some(item=>item.host===host)||photoQueue.length>=24||host.querySelector('[data-media-preview]'))return;
    if(['retryable','rate_limited','unavailable','forbidden','too_large','invalid','terminal'].includes(host.dataset.mediaPreviewState))return;
    photoQueue.push({host,load:host._photoCacheLoad,source:photoSource(host),revision:epoch});pumpPhotoCache();
  }
  function stopHiddenPhotos(){
    for(const controller of active)if(controller.photoHost&&!photoVisible(controller.photoHost)){photoProbed.delete(controller.photoHost);controller.photoStopped=true;controller.abort();}
  }
  function pumpPhotoCache(){
    photoQueue=photoQueue.filter(item=>item.revision===epoch&&photoVisible(item.host)&&item.source===photoSource(item.host));
    clearTimeout(photoWake);photoWake=null;
    if(!photoQueue.length||document.hidden||!freshProfile)return;
    const waits=photoQueue.map(item=>cooldownLeft(item.host)).filter(wait=>wait>0);
    if(waits.length)photoWake=setTimeout(pumpPhotoCache,Math.min(3600000,Math.min(...waits)+1));
    while(member&&previewRoom()){const index=photoQueue.findIndex(item=>!automaticReads.has(queueKind(item.host))&&cooldownLeft(item.host)<=0&&canStartMedia(item.host));if(index<0)return;
      const {host,load,source,revision}=photoQueue.splice(index,1)[0];if(host.querySelector('[data-media-preview]'))continue;
      const kind=queueKind(host);
      automaticReads.add(kind);photoPending.add(host);photoProbed.add(host);
      const same=()=>revision===epoch&&source===photoSource(host)&&photoVisible(host);
      const acquire=async()=>{
        if(!same()||cooldownLeft(host)>0){photoProbed.delete(host);return;}
        if(!await restoreAudioCooldown(host)||!same())return;
        if(await load(false,false,null,true)!=='cache_miss'||!same()||linkedMediaHistory(host)||photoAttempts.get(source)===revision)return;
        photoAttempts.set(source,revision);while(photoAttempts.size>200)photoAttempts.delete(photoAttempts.keys().next().value);
        const outcome=await load(false,false,null,false,true);
        if(outcome==='left_view'&&photoAttempts.get(source)===revision)photoAttempts.delete(source);
      };
      // Serialize automatic acquisitions across same-origin tabs where supported.
      // Server admission/singleflight still enforces the shared bound without Web Locks.
      const work=window.navigator?.locks?.request?window.navigator.locks.request('tenant-visible-'+kind+'.'+String(member.tenant_id),acquire):acquire();
      void work.catch(()=>{}).finally(()=>{automaticReads.delete(kind);photoPending.delete(host);if(host.dataset.previewResidentWait==='true'){delete host.dataset.previewResidentWait;photoProbed.delete(host);}
        scheduleRecovery(host,source,revision);
        if(revision===epoch&&!photoProbed.has(host))enqueuePhoto(host);
        pumpPhotoCache();});
    }
  }
  // Recover visible cards through the normal admission queue. Keep the retry
  // budget per card and reject callbacks from a previous dialog or profile.
  const recoveryTimers=new Map();
  const recoveryCounts=new WeakMap();
  function scheduleRecovery(host,source,revision){
    const state=host.dataset.mediaPreviewState;
    if(!['retryable','rate_limited'].includes(state)||revision!==epoch||!host.isConnected||recoveryTimers.has(host))return;
    const count=recoveryCounts.get(host)||0;
    if(count>=3)return;
    recoveryCounts.set(host,count+1);
    const delay=Math.max(1500*2**count,cooldownLeft(host),retryAt(host,null)-Date.now());
    recoveryTimers.set(host,setTimeout(()=>{
      recoveryTimers.delete(host);
      if(revision!==epoch||source!==photoSource(host)||!host.isConnected||host.dataset.mediaPreviewState!==state)return;
      if(photoAttempts.get(source)===revision)photoAttempts.delete(source);
      delete host.dataset.mediaPreviewState;
      photoProbed.delete(host);
      enqueuePhoto(host);
    },delay+1));
  }
  function queuePhotoCache(host,load){
    if(!member||!automaticKinds.has(host.dataset.mediaKind)||host.dataset.connectMedia!=='true'||!(host.closest?.('#chatRows,[data-support-dialog-history]')||linkedMediaHistory(host))||!/^[a-f0-9]{64}$/.test(host.dataset.mediaVersion||''))return;
    host._photoCacheLoad=load;
    if(photoQueued.has(host)){enqueuePhoto(host);pumpPhotoCache();return;}photoQueued.add(host);
    if(window.IntersectionObserver){if(!photoObserver)photoObserver=new IntersectionObserver(entries=>{for(const entry of entries){if(entry.isIntersecting)enqueuePhoto(entry.target);else photoProbed.delete(entry.target);}stopHiddenPhotos();},{threshold:.01});photoObserver.observe(host);}
    else enqueuePhoto(host);
  }
  const MAX_PREVIEW_BYTES=100*1024*1024;
  const VIDEO_HEADER_TIMEOUT=170000,VIDEO_IDLE_TIMEOUT=45000,VIDEO_BODY_TIMEOUT=15*60*1000;
  const text=(key,fallback)=>globalThis.window?.tenantI18n?.t(key)||fallback;
  const retryDelay=response=>Math.max(1,Math.min(3600,parseInt(response.headers.get('Retry-After')||'60',10)||60));
  const mediaFailureState=status=>status===429?'rate_limited':status===404||status===410?'unavailable':status===403?'forbidden':status===413?'too_large':status===415?'invalid':[408,500,502,503,504].includes(status)?'retryable':'terminal';
  const retryKey=(host,fallback='')=>[identity(member),host?.dataset.channelId||'',host?.dataset.conversationId||'',host?.dataset.chatAttachment||fallback].join(':');
  const retryAt=(host,button,fallback='')=>Math.max(Number(host?.dataset.mediaRetryAt||0),Number(button?.dataset.retryAt||0),Number(retryUntil.get(retryKey(host,fallback))||0));
  const rememberRetry=(host,button,until,fallback='')=>{retryUntil.set(retryKey(host,fallback),until);if(host)host.dataset.mediaRetryAt=String(until);if(button)button.dataset.retryAt=String(until);};
  const canStartMedia=host=>active.size<3&&(isVideo(host)
    ?![...active].some(controller=>controller.video)
    :host?.dataset.connectMedia!=='true'||[...active].filter(controller=>controller.connectMedia&&!controller.video).length<2);
  const busyText=()=>text('mediaBusy','Other attachments are loading. Try again when they finish.');
  function paintVideoRetry(host,button){
    if(host?.dataset.mediaKind!=='video'||!button)return;
    const linked=linkedMediaHistory(host);
    if(!linked&&!host.closest('#chatRows,[data-support-dialog-history]'))return;
    const passive=!!linked||!!host.closest('[data-owner-overview-read-only]');
    const loaded=!!host.querySelector('[data-media-preview]');
    const busy=button.getAttribute('aria-busy')==='true';
    const state=host.dataset.mediaPreviewState;
    const failed=['retryable','rate_limited','invalid','terminal','too_large','unavailable','forbidden'].includes(state);
    button.hidden=loaded||busy||!passive&&!failed;
    button.disabled=busy||['too_large','unavailable','forbidden'].includes(state);
    const openVideo={ru:'Открыть видео',az:'Videonu aç',en:'Open video'}[window.tenantI18n?.language]||'Open video';
    button.textContent=failed?text('retryAttachment','Retry loading'):openVideo;
  }
  function updateMediaMenu(host){
    if(!host)return;
    const load=host.querySelector('[data-media-menu-load]'),primary=host.querySelector('[data-media-open]'),download=host.querySelector('[data-media-download]');
    const state=host.dataset.mediaPreviewState,busy=primary?.getAttribute('aria-busy')==='true';
    const autoUnavailable=state==='unavailable'&&host.dataset.photoAutoFailed==='true';
    const blocked=['unavailable','forbidden','too_large','invalid','terminal'].includes(state)&&!autoUnavailable;
    // Read-only history has preview and download buttons without a load menu.
    if(primary)primary.disabled=busy||blocked;
    if(download)download.disabled=download.getAttribute('aria-busy')==='true'||blocked;
    if(load){
      load.hidden=!!host.querySelector('[data-media-preview]');
      load.disabled=busy||blocked;
      load.textContent=['retryable','rate_limited'].includes(state)||autoUnavailable?text('retryAttachment','Retry loading'):text('loadAttachment','Load file');
    }
    paintNativeAudioCard(host,primary,load);
    paintVideoRetry(host,primary);
  }
  function paintNativeAudioCard(host,primary,menuLoad){
    if(host?.dataset.nativeAudio!=='true')return;
    const audio=host.querySelector('.operator-native-audio'),busy=primary?.getAttribute('aria-busy')==='true';
    const loaded=!!audio?.getAttribute('src')&&audio?.dataset.mediaPreview==='audio';
    const showTransfer=busy&&(!transferOnly(host)||primary.dataset.mediaTransfer==='true');
    const blocked=['unavailable','forbidden','too_large','invalid','terminal'].includes(host.dataset.mediaPreviewState)&&!(host.dataset.mediaPreviewState==='unavailable'&&host.dataset.photoAutoFailed==='true');
    if(audio){audio.hidden=false;audio.tabIndex=loaded?0:-1;const controls=audio.closest('.operator-audio-controls');if(controls){controls.inert=!loaded;controls.setAttribute('aria-disabled',String(!loaded));}}
    if(primary){primary.hidden=host.closest('[data-support-dialog-history],.deal-linked-transcript')?loaded:true;primary.disabled=busy||blocked;primary.textContent=showTransfer?text('loading','Loading…'):['retryable','rate_limited'].includes(host.dataset.mediaPreviewState)||host.dataset.mediaPreviewState==='unavailable'&&host.dataset.photoAutoFailed==='true'?text('retryAttachment','Retry loading'):text('loadAttachment','Load file');}
    if(menuLoad)menuLoad.disabled=busy||blocked;
    const status=host.querySelector('[data-media-load-status]'),language=window.tenantI18n?.language||'en';
    const idle=({ru:'Аудио не загружено',az:'Səs yüklənməyib',en:'Audio not loaded'})[language]||'Audio not loaded';
    if(status&&['Файл загружен','Səs yükləndi','Audio loaded'].includes(status.textContent.trim()))status.textContent=loaded?'':idle;
    host.dataset.audioState=showTransfer?'loading':loaded?'loaded':host.dataset.mediaPreviewState||'unloaded';
  }
  const identity=m=>m?.tenant_id+':'+m?.telegram_id;
  const formatSize=value=>{const bytes=Number(value);if(!Number.isFinite(bytes)||bytes<0)return '';if(bytes<1024)return `${bytes} B`;if(bytes<1024*1024)return `${Math.round(bytes/1024)} KB`;return `${(bytes/(1024*1024)).toFixed(1)} MB`;};
  const duration=value=>{const seconds=Number(value);if(!Number.isFinite(seconds)||seconds<0)return '';const whole=Math.round(seconds);return `${Math.floor(whole/60)}:${String(whole%60).padStart(2,'0')}`;};
  const dispositionName=header=>{const encoded=String(header||'').match(/filename\*=UTF-8''([^;]+)/i);if(encoded){try{return decodeURIComponent(encoded[1].trim().replace(/^"|"$/g,''));}catch(_error){}}return String(header||'').match(/filename="?([^";]+)"?/i)?.[1]?.trim()||'';};
  // Explicit downloads can also hit the private browser cache. Observe the
  // network body only for WhatsApp recordings; authorization and disk reads
  // never trigger their visible transfer status.
  async function transferBlob(response,onBytes){
    if(!response.body?.getReader)return response.blob();
    const reader=response.body.getReader(),chunks=[];
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      if(value.length&&!chunks.some(chunk=>chunk.length))onBytes();
      chunks.push(value);
    }
    return new Blob(chunks,{type:response.headers.get('Content-Type')||''});
  }
  async function downloadAttachment(button,url,status){
    if(button.disabled||!member||!url)return;
    const host=button.closest('[data-chat-attachment]'),statusNode=status||host?.querySelector('[role="status"]'),key=button.dataset.mediaDownload||url,attachmentKey=host?.dataset.chatAttachment||key;
    const retry=retryAt(host,button,attachmentKey);if(retry>Date.now()){if(statusNode)statusNode.textContent=text('mediaRetryAfter','Try again in {seconds} seconds.').replace('{seconds}',String(Math.ceil((retry-Date.now())/1000)));return;}
    if(!canStartMedia(host)){if(statusNode)statusNode.textContent=busyText();return;}
    const current=epoch,who=identity(member),controller=new AbortController(),quiet=transferOnly(host);
    controller.connectMedia=host?.dataset.connectMedia==='true';controller.video=isVideo(host);active.add(controller);button.disabled=true;button.setAttribute('aria-busy','true');if(statusNode)statusNode.textContent=quiet?'':transferLabel();
    try{
      const disk=window.tenantDialogOnlineCache;
      const options={credentials:'same-origin',cache:'no-store',signal:controller.signal};
      if(disk&&/^[a-f0-9]{64}$/.test(host?.dataset.mediaVersion||'')){
        const target=new URL(url,location.origin);
        if(target.origin===location.origin&&target.pathname==='/api/platform/crm/chat/attachment'){
          target.searchParams.set('expected_media_version',host.dataset.mediaVersion);url=target.toString();
        }
      }
      const {response,hit,stored}=disk?await disk.fetchMedia(url,options,member.tenant_id,member.telegram_id):{response:await fetch(url,options)};
      if(!stored&&!response.ok){photoBackpressure(host,response);const data=await response.json().catch(()=>({}));if(response.status===429){const seconds=retryDelay(response),until=Date.now()+seconds*1000;rememberRetry(host,button,until,attachmentKey);if(host){host.dataset.mediaPreviewState='rate_limited';updateMediaMenu(host);}throw Error(text('mediaRetryAfter','Try again in {seconds} seconds.').replace('{seconds}',String(seconds)));}if(host){host.dataset.mediaPreviewState=mediaFailureState(response.status);updateMediaMenu(host);}throw Error(response.status===403?text('mediaForbidden','You do not have access to this file.'):response.status===404||response.status===410?text('mediaUnavailable','File is unavailable or expired.'):response.status===413?text('mediaLarge','File is too large.'):response.status===415?text('mediaInvalid','File format is not supported.'):data.error||text('mediaFailed','File could not be downloaded.'));}
      const valid=()=>current===epoch&&who===identity(member)&&button.isConnected&&!controller.signal.aborted;
      const blob=stored?.blob||await (quiet?transferBlob(response,()=>{
        if(statusNode&&valid())statusNode.textContent=transferLabel();
      }):response.blob());
      if(!valid())return;
      if(quiet&&statusNode)statusNode.textContent='';
      if(!blob.size||blob.size>MAX_PREVIEW_BYTES)throw Error(text('mediaLarge','File is too large.'));
      const filename=stored?.filename||dispositionName(response.headers.get('Content-Disposition'))||'attachment';
      if(hit&&!stored&&response.status===200&&response.headers.get('ETag'))await disk.write(hit,response.headers.get('ETag'),{blob,filename},blob.size);
      if(current!==epoch||who!==identity(member)||!button.isConnected||controller.signal.aborted)return;
      const objectUrl=URL.createObjectURL(blob),link=document.createElement('a');link.href=objectUrl;link.download=filename;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(objectUrl),60000);if(statusNode)statusNode.textContent='';retryUntil.delete(retryKey(host,attachmentKey));delete button.dataset.retryAt;if(host){delete host.dataset.mediaRetryAt;delete host.dataset.mediaPreviewState;updateMediaMenu(host);}
    }catch(error){if(current===epoch&&who===identity(member)&&button.isConnected){if(host&&!['rate_limited','unavailable','forbidden','too_large','invalid','terminal'].includes(host.dataset.mediaPreviewState)){host.dataset.mediaPreviewState='retryable';updateMediaMenu(host);}if(statusNode)statusNode.textContent=error.message||text('mediaFailed','File could not be downloaded.');}}
    finally{active.delete(controller);pumpPhotoCache();if(button.isConnected){button.setAttribute('aria-busy','false');if(host)updateMediaMenu(host);else button.disabled=false;}}
  }
  if(globalThis.window)window.tenantDownloadAttachment=downloadAttachment;
  function audioPlayer(url,seconds){
    const wrap=document.createElement('div'),audio=document.createElement('audio'),play=document.createElement('button'),range=document.createElement('input'),clock=document.createElement('span');
    wrap.className='operator-media-audio';if(wrap.dataset)wrap.dataset.mediaPreview='audio';audio.preload='none';audio.src=url;play.type='button';play.className='outline';play.textContent='▶';play.setAttribute('aria-label',text('playMedia','Play'));
    range.type='range';range.min='0';range.max='1000';range.value='0';range.setAttribute('aria-label',text('mediaProgress','Progress'));clock.className='operator-audio-duration';clock.textContent=duration(seconds)||'—';
    const sync=()=>{play.textContent=audio.paused?'▶':'❚❚';play.setAttribute('aria-label',text(audio.paused?'playMedia':'pauseMedia',audio.paused?'Play':'Pause'));};
    play.onclick=async()=>{try{if(audio.paused)await audio.play();else audio.pause();}catch(_error){const status=wrap.parentElement?.querySelector('[role="status"]');if(status)status.textContent=text('mediaInvalid','Media cannot be played.');}sync();};
    audio.addEventListener?.('play',sync);audio.addEventListener?.('pause',sync);
    audio.addEventListener?.('timeupdate',()=>{if(Number.isFinite(audio.duration)&&audio.duration>0){range.value=String(Math.round(audio.currentTime/audio.duration*1000));clock.textContent=`${duration(audio.currentTime)} / ${duration(audio.duration)}`;}});
    audio.addEventListener?.('ended',()=>{sync();range.value='0';});range.oninput=()=>{if(Number.isFinite(audio.duration)&&audio.duration>0)audio.currentTime=Number(range.value)/1000*audio.duration;};
    wrap.append(play,range,clock,audio);return {node:wrap,media:audio};
  }
  let photoViewer=null;
  if(globalThis.window)window.tenantAttachmentViewer={audioPlayer,openPhotoViewer};
  function closePhotoViewer(fromNavigation=false){
    const viewer=photoViewer;if(!viewer)return;if(!fromNavigation&&history.state?.operatorPhotoViewer===viewer.token){history.back();return;}photoViewer=null;
    window.removeEventListener('popstate',viewer.pop);document.removeEventListener('keydown',viewer.key,true);
    viewer.dialog.remove();if(viewer.origin.isConnected)viewer.origin.focus();
  }
  function openPhotoViewer(origin){
    closePhotoViewer(true);
    const dialog=document.createElement('div'),stage=document.createElement('div'),image=document.createElement('img'),close=document.createElement('button');
    const lang=window.tenantI18n?.language||'ru',labels={ru:['Закрыть фото','Увеличить фото','Уменьшить фото'],az:['Şəkli bağla','Şəkli böyüt','Şəkli kiçilt'],en:['Close photo','Zoom in','Zoom out']}[lang]||['Close photo','Zoom in','Zoom out'];
    dialog.className='operator-photo-viewer';dialog.setAttribute('role','dialog');dialog.setAttribute('aria-modal','true');dialog.setAttribute('aria-label',text('photo','Chat photo'));
    stage.className='operator-photo-stage';image.className='operator-photo-image';image.src=origin.src;image.alt=origin.alt;image.tabIndex=0;image.setAttribute('role','button');image.setAttribute('aria-label',labels[1]);
    close.type='button';close.className='operator-photo-close';close.textContent='×';close.setAttribute('aria-label',labels[0]);
    stage.append(image);dialog.append(stage,close);document.body.append(dialog);
    let zoomed=false,drag=null,suppress=false;
    const toggle=()=>{if(suppress){suppress=false;return;}if(!zoomed){const rect=image.getBoundingClientRect();image.style.width=`${Math.max(1,rect.width)*2}px`;image.style.height=`${Math.max(1,rect.height)*2}px`;stage.classList.add('is-zoomed');zoomed=true;stage.scrollLeft=(stage.scrollWidth-stage.clientWidth)/2;stage.scrollTop=(stage.scrollHeight-stage.clientHeight)/2;}else{image.style.width='';image.style.height='';stage.classList.remove('is-zoomed');zoomed=false;stage.scrollLeft=stage.scrollTop=0;}image.setAttribute('aria-label',labels[zoomed?2:1]);};
    image.addEventListener('click',toggle);image.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();toggle();}});
    stage.addEventListener('pointerdown',event=>{if(!zoomed||event.target!==image||event.pointerType==='touch'||event.button!==0)return;drag={x:event.clientX,y:event.clientY,left:stage.scrollLeft,top:stage.scrollTop,moved:false};image.setPointerCapture?.(event.pointerId);});
    stage.addEventListener('pointermove',event=>{if(!drag)return;const dx=event.clientX-drag.x,dy=event.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>5)drag.moved=true;if(drag.moved){stage.scrollLeft=drag.left-dx;stage.scrollTop=drag.top-dy;event.preventDefault();}});
    const finish=()=>{if(drag?.moved){suppress=true;setTimeout(()=>{suppress=false;},0);}drag=null;};stage.addEventListener('pointerup',finish);stage.addEventListener('pointercancel',finish);
    const token=String(Date.now())+Math.random();const pop=()=>closePhotoViewer(true),key=event=>{if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();closePhotoViewer();}else if(event.key==='Tab'){event.preventDefault();event.stopImmediatePropagation();(document.activeElement===close?image:close).focus();}};
    photoViewer={dialog,origin,token,pop,key};history.pushState({...history.state,operatorPhotoViewer:token},'',location.href);window.addEventListener('popstate',pop);document.addEventListener('keydown',key,true);
    close.onclick=()=>closePhotoViewer();stage.onclick=event=>{if(event.target===stage)closePhotoViewer();};close.focus();
  }
  const viewerStyle=document.createElement('style');viewerStyle.textContent=`.operator-photo-viewer{position:fixed;inset:0;z-index:25000;background:#000e;display:flex;align-items:stretch;justify-content:stretch;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}.operator-photo-stage{width:100%;height:100%;overflow:auto;display:flex;align-items:center;justify-content:center;touch-action:pan-x pan-y pinch-zoom;overscroll-behavior:contain}.operator-photo-stage.is-zoomed{display:block;cursor:grab}.operator-photo-stage.is-zoomed:active{cursor:grabbing}.operator-photo-image{display:block;max-width:100%;max-height:100%;object-fit:contain;cursor:zoom-in}.operator-photo-stage.is-zoomed .operator-photo-image{max-width:none;max-height:none;margin:auto;cursor:zoom-out}.operator-photo-image:focus-visible,.operator-photo-close:focus-visible{outline:3px solid white;outline-offset:3px}.operator-photo-close{position:absolute;right:max(8px,env(safe-area-inset-right));top:max(8px,env(safe-area-inset-top));width:44px;height:44px;border:0;border-radius:50%;background:#222c;color:white;font-size:28px;line-height:1}`;document.head?.append(viewerStyle);
  const stop=media=>{if(media&&['AUDIO','VIDEO'].includes(media.tagName))media.pause?.();};
  function clear(dropCache=false,keepMountedAudio=false){
    clearTimeout(photoWake);photoWake=null;
    for(const timer of recoveryTimers.values())clearTimeout(timer);
    recoveryTimers.clear();
    photoQueue=[];photoObserver?.disconnect();photoObserver=undefined;photoQueued=new WeakSet();photoProbed=new WeakSet();
    if(dropCache===true){photoAttempts.clear();photoCooldown.clear();}
    if(photoViewer){if(history.state?.operatorPhotoViewer===photoViewer.token){const state={...history.state};delete state.operatorPhotoViewer;history.replaceState(state,'',location.href);}closePhotoViewer(true);}
    epoch++;
    active.forEach(controller=>{if(dropCache===true||!controller.audioReload){controller.abort();active.delete(controller);}});pendingKeys.forEach((controller,key)=>{if(dropCache===true||!controller.audioReload)pendingKeys.delete(key);});
    // A harmless repaint of the existing dialogue does not close an already
    // mounted player. No Blob is retained when its node is replaced or the
    // conversation, permissions, identity, or source version changes.
    const mounted=new Set();
    if(keepMountedAudio&&!dropCache)for(const [url,preview] of previews){
      if(preview.node.classList?.contains('operator-native-audio')&&preview.host.closest?.('#chatRows')&&
         /^[a-f0-9]{64}$/.test(preview.host.dataset.mediaVersion||'')&&preview.currentAsset?.()){
        mounted.add(preview.host);preview.bindMediaError?.();continue;
      }
      stop(preview.media);previews.delete(url);
    }
    for(const url of urls)if(!mounted.size||!previews.has(url)){URL.revokeObjectURL(url);urls.delete(url);}
    if(!mounted.size){previews.forEach(preview=>stop(preview.media));previews.clear();}
    document.querySelectorAll('[data-native-audio] audio').forEach(audio=>{if(mounted.has(audio.closest('[data-chat-attachment]')))return;audio.pause?.();audio.removeAttribute?.('src');audio.load?.();delete audio.dataset.mediaPreview;});
    if(dropCache===true)retryUntil.clear();
    document.querySelectorAll('[data-chat-attachment]').forEach(host=>{
      if(mounted.has(host))return;
      host.querySelectorAll('[data-media-preview]:not(.operator-native-audio),img:not([data-media-thumbnail]),audio:not(.operator-native-audio),video,a').forEach(node=>node.remove());
      const button=host.querySelectorAll('button[data-media-open]')[0]||host.querySelector('button');if(button){button.hidden=false;button.disabled=false;}delete host.dataset.mediaPreviewState;updateMediaMenu(host);
    });
  }
  const viewLead=host=>{const caseHistory=host.closest?.('[data-support-dialog-history]');if(caseHistory)return caseHistory.dataset.leadId;if(lead)return lead;const route=window.tenantOperator?.currentDialog,shell=host.closest?.('#chatRows')?.closest('[data-dialog-key]');return route&&shell?.dataset.dialogKey===[route.provider||'connect',route.channel_id||'',route.conversation_id||'',route.lead_id||''].join(':')?route.lead_id:undefined;};
  function bind(){
    // Same-dialog renders retain stable media hosts. Retire only removed assets.
    for(const [url,preview] of previews){if(!preview.host.isConnected){stop(preview.media);URL.revokeObjectURL(url);urls.delete(url);previews.delete(url);}}

    document.querySelectorAll('[data-media-download]').forEach(button=>{if(button.closest('[data-cache-provisional="true"]'))return;button.onclick=()=>downloadAttachment(button,button.dataset.mediaDownload,button.closest('.operator-media-card')?.querySelector('[data-media-load-status]')||button.closest('.operator-media-card')?.querySelector('[role="status"]'));});
    const historyAttachments=document.querySelectorAll('#chatRows [data-chat-attachment], [data-learning-chat] [data-chat-attachment], [data-support-dialog-history] [data-chat-attachment], .task-chat-transcript [data-linked-task-id][data-chat-attachment]');
    const linkedAttachments=document.querySelectorAll('.deal-linked-transcript [data-chat-attachment]');
    new Set([...historyAttachments,...linkedAttachments]).forEach(host=>{
      if(host.closest('[data-cache-provisional="true"]'))return;
      const button=host.querySelectorAll('button[data-media-open]')[0]||host.querySelector('button'),status=host.querySelector('[data-media-load-status]')||host.querySelector('[role="status"]');
      if(!button)return;
      const menuLoad=host.querySelector('[data-media-menu-load]');if(menuLoad&&!menuLoad.dataset.bound){menuLoad.dataset.bound='true';menuLoad.onclick=()=>{menuLoad.closest('details')?.removeAttribute('open');button.click();};}
      updateMediaMenu(host);
      if(host.querySelector('[data-media-preview]'))return;
      if(host.querySelector('.operator-native-audio')&&!status.textContent)status.textContent=({ru:'Аудио не загружено',az:'Səs yüklənməyib',en:'Audio not loaded'}[window.tenantI18n?.language]||'Audio is not loaded in this tab');
      const ticket=host.dataset.mediaKind==='document'&&host.closest?.('[data-support-dialog-history]')?.dataset.supportTicketId;
      const linkedTask=host.closest?.('.task-chat-transcript')&&host.dataset.linkedTaskId;
      const mediaQuery=()=>new URLSearchParams({lead_id:host.dataset.attachmentLeadId||viewLead(host),message_id:host.dataset.chatAttachment,...(linkedTask?{linked_task_id:linkedTask}:{}),...(ticket?{support_ticket_id:ticket}:{}),...(host.closest?.('[data-owner-overview-read-only]')?{owner_overview:'1'}:{}),expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id,...(host.dataset.channelId&&host.dataset.conversationId?{channel_id:host.dataset.channelId,conversation_id:host.dataset.conversationId}:{}),...(/^[a-f0-9]{64}$/.test(host.dataset.mediaVersion||'')?{expected_media_version:host.dataset.mediaVersion}:{})});
      const previewKey=()=>mediaQuery().toString()+'|'+String(host.dataset.mediaVersion||'');
      const load=async(cachedOnly=false,automatic=false,intentBinding=null,serverCacheOnly=false,photoAuto=false)=>{
        if(button.disabled||!member||!(viewLead(host)||host.dataset.attachmentLeadId))return;
        const passive=!!linkedTask||!!host.closest?.('[data-owner-overview-read-only]');
        if(passive&&cachedOnly)return;
        const requestKey=previewKey();if(pendingKeys.has(requestKey)){status.textContent=busyText();return;}
        const retry=retryAt(host,button,host.dataset.chatAttachment||'');
        if(retry>Date.now()){
          const seconds=Math.ceil((retry-Date.now())/1000);
          status.textContent=' '+text('mediaRetryAfter','Try again in {seconds} seconds.').replace('{seconds}',String(seconds));
          return;
        }
        if(!cachedOnly&&!canStartMedia(host)){status.textContent=busyText();return;}
        if(!previewRoom()){host.dataset.previewResidentWait='true';status.textContent=busyText();return 'resident_busy';}
        const current=epoch,who=identity(member),selected=viewLead(host)||host.dataset.attachmentLeadId,controller=new AbortController();
        controller.taskHistory=linkedTask?host.closest('.task-chat-transcript'):null;
        controller.audioReload=automatic;controller.connectMedia=host.dataset.connectMedia==='true';controller.video=isVideo(host);if(!cachedOnly){active.add(controller);pendingKeys.set(requestKey,controller);}button.disabled=true;button.setAttribute('aria-busy','true');if(menuLoad)menuLoad.disabled=true;
        const quiet=transferOnly(host);
        status.textContent=quiet?'':' '+transferLabel();updateMediaMenu(host);
        if(serverCacheOnly||photoAuto)controller.photoHost=host;
        if(host.dataset.mediaPreviewState==='retryable')delete host.dataset.mediaPreviewState;
        const initialSource=photoSource(host);
        const valid=()=>current===epoch&&who===identity(member)&&selected===(viewLead(host)||host.dataset.attachmentLeadId)&&host.isConnected&&initialSource===photoSource(host);
        const proof=profilePolicy,sourceVersion=host.dataset.mediaVersion,sourceDialog=host.closest?.('[data-dialog-key]')?.dataset.dialogKey;
        const canRetain=()=>automatic&&freshProfile&&proof===profilePolicy&&who===identity(member)&&selected===(viewLead(host)||host.dataset.attachmentLeadId)&&[...document.querySelectorAll('#chatRows [data-chat-attachment]')].some(next=>next.dataset.chatAttachment===host.dataset.chatAttachment&&next.dataset.mediaVersion===sourceVersion&&next.dataset.channelId===host.dataset.channelId&&next.dataset.conversationId===host.dataset.conversationId&&next.closest('[data-dialog-key]')?.dataset.dialogKey===sourceDialog);
        let timer=setTimeout(()=>controller.abort(),controller.video?VIDEO_HEADER_TIMEOUT:70000);
        let lastProgress,bodyDeadline;
        function checkVideoProgress(){
          const now=Date.now(),left=Math.min(bodyDeadline-now,lastProgress+VIDEO_IDLE_TIMEOUT-now);
          if(left<=0)controller.abort();else timer=setTimeout(checkVideoProgress,left);
        }
        let blobUrl;
        try{
          const query=mediaQuery();
          const disk=query.has('expected_media_version')&&query.has('channel_id')&&window.tenantDialogOnlineCache;
          if(serverCacheOnly)query.set('cache_only','1');
          if(photoAuto)query.set('auto_preview','1');
          let hit;
          if(!valid()&&!canRetain())return;
          // If durable storage is unavailable, fetch normally: no unvalidated
          // in-tab Blob may be reopened after the source access was revoked.
          let blob,servedFilename=host.dataset.mediaFilename||'',mediaTag;
          {
            const url='/api/platform/crm/chat/attachment?'+query;
            const options={credentials:'same-origin',cache:'no-store',signal:controller.signal,...(controller.video&&(photoAuto||serverCacheOnly)?{priority:'low'}:{})};
            const validated=disk?await disk.fetchMedia(url,options,member.tenant_id,member.telegram_id):{response:await fetch(url,options)};
            const {response,stored}=validated;
            hit=validated.hit;
            if(stored){blob=stored.blob;servedFilename=stored.filename||servedFilename;}
            if(!valid()&&!canRetain())return;
            if(!blob){
            if(serverCacheOnly&&response.status===204){if(valid()){host.dataset.mediaPreviewState='unloaded';status.textContent='';}return 'cache_miss';}
            if(controller.photoStopped){await response.body?.cancel();return 'left_view';}
            if(!response.ok){if(photoAuto&&[404,410].includes(response.status))host.dataset.photoAutoFailed='true';photoBackpressure(host,response);const data=await response.json().catch(()=>({}));const key=data.code==='media_duration_limit'?'mediaDuration':({404:'mediaUnavailable',410:'mediaUnavailable',413:'mediaLarge',415:'mediaInvalid',429:'mediaBusy'}[response.status]||'mediaFailed');await failAudio(host,intentBinding,response.status,response.status===429?Date.now()+retryDelay(response)*1000:0);if(response.status===429){const seconds=retryDelay(response),until=Date.now()+seconds*1000;rememberRetry(host,button,until,host.dataset.chatAttachment||'');host.dataset.mediaPreviewState='rate_limited';updateMediaMenu(host);throw Error(text('mediaRetryAfter','Try again in {seconds} seconds.').replace('{seconds}',String(seconds)));}host.dataset.mediaPreviewState=mediaFailureState(response.status);updateMediaMenu(host);throw Error(response.status===403?text('mediaForbidden','You do not have access to this file.'):response.status===404||response.status===410?text(key,'File is unavailable or expired.'):response.status===413?text(key,'File is too large.'):response.status===415?text(key,'File format is not supported.'):data.error||text('mediaFailed','File could not be downloaded.'));}
            servedFilename=dispositionName(response.headers.get('Content-Disposition'))||servedFilename;const declaredSize=Number(response.headers.get('Content-Length'));
            if(declaredSize>MAX_PREVIEW_BYTES){await response.body?.cancel();throw Error(text('mediaLarge','File is too large.'));}
            if(controller.video){clearTimeout(timer);lastProgress=Date.now();bodyDeadline=lastProgress+VIDEO_BODY_TIMEOUT;checkVideoProgress();}
            const chunks=[],reader=response.body.getReader(),total=declaredSize;
            let size=0,percent=-1;
            while(true){
              const {done,value}=await reader.read();if(done)break;
              if(controller.photoStopped||!valid()&&!canRetain()){await reader.cancel();return controller.photoStopped?'left_view':undefined;}
              size+=value.length;
              if(size>MAX_PREVIEW_BYTES){await reader.cancel();throw Error('Fayl çox böyükdür.');}
              chunks.push(value);
              if(controller.video&&value.length)lastProgress=Date.now();
              if(quiet&&value.length&&button.dataset.mediaTransfer!=='true'){
                button.dataset.mediaTransfer='true';updateMediaMenu(host);
              }
              const loaded=total>0?Math.min(100,Math.round(size/total*100)):0;
              if((!quiet||value.length)&&loaded!==percent){
                percent=loaded;
                status.textContent=quiet?' '+transferLabel()+(total>0?' '+percent+'%':''):
                  total>0?' Yüklənir: '+percent+'%':' Yüklənir…';
              }
            }
            if(quiet){delete button.dataset.mediaTransfer;status.textContent='';updateMediaMenu(host);}
            const contentType=response.headers.get('Content-Type')||'application/octet-stream';
            if(controller.photoStopped)return 'left_view';
            blob=new Blob(chunks,{type:contentType});if(!valid()&&!canRetain())return;
            mediaTag=response.status===200?response.headers.get('ETag'):null;
            }
          }
          if(!valid())return;
          if(!blob.size||blob.size>MAX_PREVIEW_BYTES){host.dataset.mediaPreviewState='too_large';updateMediaMenu(host);throw Error('Fayl ölçüsü düzgün deyil.');}
          if(!previewRoom()){host.dataset.previewResidentWait='true';status.textContent=busyText();return 'resident_busy';}
          const type=blob.type.split(';')[0],expected=String(host.dataset.mediaKind||'').toLowerCase();if(expected==='image'&&!type.startsWith('image/')){host.dataset.mediaPreviewState='invalid';updateMediaMenu(host);throw Error(text('mediaInvalid','Fayl açıla bilmədi.'));}if(['audio','voice','voice_message','ptt'].includes(expected)&&!type.startsWith('audio/')&&type!=='application/ogg'){host.dataset.mediaPreviewState='invalid';updateMediaMenu(host);throw Error(text('mediaInvalid','Fayl açıla bilmədi.'));}if(expected==='video'&&!type.startsWith('video/')){host.dataset.mediaPreviewState='invalid';updateMediaMenu(host);throw Error(text('mediaInvalid','Fayl açıla bilmədi.'));}let node,media;
          if(hit&&mediaTag)await disk.write(hit,mediaTag,{blob,filename:servedFilename},blob.size);
          if(!valid()||controller.signal.aborted||controller.photoStopped)return;
          if(!previewRoom()){host.dataset.previewResidentWait='true';status.textContent=busyText();return 'resident_busy';}
          blobUrl=URL.createObjectURL(blob);urls.add(blobUrl);
          if(['image/jpeg','image/png','image/webp','image/gif'].includes(type)){
            node=document.createElement('img');if(node.dataset)node.dataset.mediaPreview='image';node.className='operator-media-preview';node.alt=text('photo','Chat photo');node.title=text('openOriginal','Open original');node.tabIndex=0;node.setAttribute?.('role','button');node.onclick=()=>openPhotoViewer(node);node.onkeydown=event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();openPhotoViewer(node);}};media=node;
          }else if(type.startsWith('audio/')||type==='application/ogg'){
            const nativeAudio=host.querySelector('.operator-native-audio');
            if(nativeAudio){node=media=nativeAudio;node.dataset.mediaPreview='audio';node.src=blobUrl;node.load?.();}
            else ({node,media}=audioPlayer(blobUrl,host.dataset.mediaDuration));
          }else if(['video/mp4','video/webm'].includes(type)){
            node=document.createElement('video');if(node.dataset)node.dataset.mediaPreview='video';node.className='operator-media-video';node.controls=true;node.playsInline=true;node.controlsList='nodownload';node.preload='metadata';media=node;
          }else{
            node=document.createElement('a');if(node.dataset)node.dataset.mediaPreview='file';node.href=blobUrl;node.target='_blank';node.rel='noopener';node.download=servedFilename||'attachment';
            node.textContent=host.querySelector('[data-media-title]')?text('downloadAttachment','Download attachment'):servedFilename||text('downloadAttachment','Download attachment');
          }
          const title=host.querySelector('[data-media-title]');
          if(title&&window.tenantOperator?.attachmentLabel&&!host.querySelector('.operator-audio-duration')){
            title.textContent=window.tenantOperator.attachmentLabel({message_type:expected,media_filename:host.dataset.mediaFilename,external_id:host.dataset.chatAttachment},servedFilename,type);
          }
          const loadedMeta=host.querySelector('[data-media-meta]');
          if(loadedMeta)loadedMeta.textContent=title?formatSize(blob.size):[servedFilename,type==='application/pdf'?'PDF':'',formatSize(blob.size)].filter(Boolean).join(' · ');
          const currentAsset=()=>proof===profilePolicy&&who===identity(member)&&
            selected===(viewLead(host)||host.dataset.attachmentLeadId)&&host.isConnected&&host.contains(node)&&
            initialSource===photoSource(host)&&previews.get(blobUrl)?.node===node;
          const bindMediaError=()=>{
            const onerror=()=>{
              if(media.onerror!==onerror||!currentAsset())return;
              previews.delete(blobUrl);void failAudio(host,intentBinding,415);stop(media);
              if(node.classList?.contains('operator-native-audio')){node.removeAttribute('src');node.load?.();delete node.dataset.mediaPreview;}else node.remove();
              host.dataset.mediaPreviewState='invalid';button.hidden=!!host.querySelector('.operator-native-audio');
              status.textContent=' '+text('mediaInvalid','Fayl açıla bilmədi. Yenidən yoxlayın.');updateMediaMenu(host);
              URL.revokeObjectURL(blobUrl);urls.delete(blobUrl);
            };
            media.onerror=onerror;
          };
          if(node.tagName!=='A'){
            bindMediaError();
            if(media.tagName!=='AUDIO')media.src=blobUrl;
          }
          // Three resident previews, preferring idle/offscreen eviction. Never
          // interrupt user playback to make room for a background acquisition.
          if(previews.size>=3){const [oldUrl,old]=evictionCandidate();stop(old.media);if(old.node.classList?.contains('operator-native-audio')){old.node.removeAttribute('src');old.node.load?.();delete old.node.dataset.mediaPreview;old.button.hidden=true;delete old.host.dataset.mediaPreviewState;updateMediaMenu(old.host);}else{old.node.remove();old.button.hidden=false;delete old.host.dataset.mediaPreviewState;updateMediaMenu(old.host);}URL.revokeObjectURL(oldUrl);urls.delete(oldUrl);previews.delete(oldUrl);}
          previews.set(blobUrl,{node,button,media,host,currentAsset,bindMediaError});
          if(!node.closest?.('.operator-audio-controls')){if(host.insertBefore)host.insertBefore(node,button);else host.append(node);}button.hidden=true;status.textContent='';
          delete host.dataset.mediaRetryAt;retryUntil.delete(retryKey(host,host.dataset.chatAttachment||''));host.dataset.mediaPreviewState='loaded';updateMediaMenu(host);if(!cachedOnly&&!automatic&&!photoAuto&&!serverCacheOnly)void rememberAudio(host);
          if(['AUDIO','VIDEO'].includes(media?.tagName)){media.addEventListener('pause',pumpPhotoCache);media.addEventListener('ended',pumpPhotoCache);}
        }catch(error){if(blobUrl){URL.revokeObjectURL(blobUrl);urls.delete(blobUrl);}if(valid()){if(controller.photoStopped){host.dataset.mediaPreviewState='unloaded';status.textContent='';return 'left_view';}if(automatic)blockAudioIntent(intentBinding,0);if(!host.dataset.mediaPreviewState||['loaded','unloaded'].includes(host.dataset.mediaPreviewState))host.dataset.mediaPreviewState='retryable';status.textContent=controller.signal.aborted?' '+text('mediaTimeout','Yükləmə vaxtı bitdi. Yenidən yoxlayın.'):' '+error.message;updateMediaMenu(host);}}
        finally{clearTimeout(timer);active.delete(controller);if(pendingKeys.get(requestKey)===controller)pendingKeys.delete(requestKey);delete button.dataset.mediaTransfer;button.setAttribute('aria-busy','false');if(menuLoad)menuLoad.disabled=false;updateMediaMenu(host);pumpPhotoCache();}
      };
      button.onclick=()=>load();
      queuePhotoCache(host,load);
    });
  }
  document.addEventListener('tenant-profile',event=>{const nextPolicy=policy(event.detail),changed=!!profilePolicy&&profilePolicy!==nextPolicy;if(profilePolicy!==nextPolicy)profileRevision++;if(changed){freshProfile=false;forgetAudioIntent();clear(true);}member=event.detail.member;profilePolicy=nextPolicy;if(!member){freshProfile=false;forgetAudioIntent();}else if(changed)refreshAudioProfile();bind();});
  document.addEventListener('tenant-chat-open',event=>{clear();lead=event.detail.lead_id;});
  document.addEventListener('tenant-chat-history-reset',event=>clear(event.detail?.dropCache===true,true));
  document.addEventListener('tenant-chat-close',clear);
  // Operator history only needs preview binding; legacy loaded events carry a different contract.
  document.addEventListener('tenant-chat-attachments-ready',bind);
  document.addEventListener('tenant-task-history-closed',event=>{
    const history=event.detail?.history;
    if(!history)return;
    for(const controller of active)if(controller.taskHistory===history)controller.abort();
    for(const [url,preview] of previews)if(history.contains(preview.host)){
      stop(preview.media);URL.revokeObjectURL(url);urls.delete(url);previews.delete(url);
    }
  });
  document.addEventListener('tenant-chat-loaded',bind);
  document.addEventListener('tenant-chat-history-added',bind);
  document.getElementById('closeModal')?.addEventListener('click',clear);
  document.getElementById('dealModal')?.addEventListener('click',event=>{if(event.target.id==='dealModal')clear();});
  document.addEventListener('visibilitychange',()=>{stopHiddenPhotos();if(!document.hidden){photoProbed=new WeakSet();bind();}});
  window.addEventListener?.('online',()=>{if(!freshProfile)refreshAudioProfile();else bind();});
  if(window.MutationObserver)new MutationObserver(records=>{
    if(!records.some(record=>['operatorCopilotBackdrop','view-dialogs'].includes(record.target.id)))return;
    stopHiddenPhotos();document.querySelectorAll('#chatRows [data-chat-attachment]').forEach(host=>{if(host._photoCacheLoad)enqueuePhoto(host);});pumpPhotoCache();
  }).observe(document.body,{subtree:true,attributes:true,attributeFilter:['hidden','class']});
  let profileFetch;
  function refreshAudioProfile(){
    const revision=profileRevision,expected=profilePolicy;
    const flight=fetch('/api/platform/me',{credentials:'same-origin',cache:'no-store'}).then(response=>response.ok?response.json():null).then(data=>{
      if(revision!==profileRevision&&expected)return;
      if(data?.member){const nextPolicy=policy(data);if(!member&&revision===profileRevision){member=data.member;profilePolicy=nextPolicy;}if(profilePolicy===nextPolicy&&member?.active!==false){freshProfile=true;bind();}}else if(revision===profileRevision)forgetAudioIntent();
    }).catch(()=>{});
    profileFetch=flight;return flight;
  }
  refreshAudioProfile();
})();
