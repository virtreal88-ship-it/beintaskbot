(() => {
  'use strict';
  const root=document.getElementById('operatorDialogs');
  if(!root)return;
  const copy={
    ru:{newChat:'Новый чат',title:'Новое сообщение',source:'WhatsApp-источник',phone:'Номер клиента',phoneHint:'Международный формат, например +994501234567',text:'Сообщение',textHint:'Напишите сообщение клиенту',send:'Отправить',check:'Проверить результат',cancel:'Отмена',loading:'Загружаю источники…',sending:'Отправляю…',openExisting:'Чат с этим номером уже есть в выбранном источнике. Открою его и оставлю текст в поле ввода.',sent:'Сообщение отправлено.',noSource:'Нет доступных WhatsApp-источников с правом отправки.',unknown:'Статус отправки неизвестен. Не создавайте новый запрос. Повторная проверка использует тот же запрос и не отправляет сообщение повторно.',error:'Не удалось отправить сообщение.',close:'Закрыть окно'},
    az:{newChat:'Yeni çat',title:'Yeni mesaj',source:'WhatsApp mənbəyi',phone:'Müştərinin nömrəsi',phoneHint:'Beynəlxalq format, məsələn +994501234567',text:'Mesaj',textHint:'Müştəriyə mesaj yazın',send:'Göndər',check:'Nəticəni yoxla',cancel:'Ləğv et',loading:'Mənbələr yüklənir…',sending:'Göndərilir…',openExisting:'Seçilmiş mənbədə bu nömrə ilə çat artıq var. Çatı açıb mətni yazı sahəsində saxlayacağam.',sent:'Mesaj göndərildi.',noSource:'Göndərmə hüququ olan WhatsApp mənbəyi yoxdur.',unknown:'Göndərmə statusu məlum deyil. Yeni sorğu yaratmayın. Təkrar yoxlama eyni sorğudan istifadə edir və mesajı yenidən göndərmir.',error:'Mesaj göndərilmədi.',close:'Pəncərəni bağla'},
    en:{newChat:'New chat',title:'New message',source:'WhatsApp source',phone:'Customer number',phoneHint:'International format, for example +994501234567',text:'Message',textHint:'Write a message to the customer',send:'Send',check:'Check result',cancel:'Cancel',loading:'Loading sources…',sending:'Sending…',openExisting:'A chat with this number already exists on the selected source. Opening it and keeping the text in the composer.',sent:'Message sent.',noSource:'No WhatsApp source with send permission is available.',unknown:'Send status is unknown. Do not create a new request. Checking again uses the same request and does not send another message.',error:'Could not send the message.',close:'Close dialog'}
  };
  const language=()=>copy[window.tenantI18n?.language]||copy.az;
  const identity=()=>window.tenantOperator?.member;
  const keyFor=member=>`tenant-new-chat:${member?.tenant_id||''}:${member?.telegram_id||''}`;
  let sources=[],dealContext=false,loadedAt=0,sourceOwner=null,sourceLoad=null,dialog=null,formState=null;
  const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const style=document.createElement('style');
  style.textContent=`
    #operatorDialogs .operator-filters > #operatorNewChat {
      grid-area:1/1;align-self:start;justify-self:end;position:relative;isolation:isolate;
      display:grid;place-items:center;box-sizing:border-box;
      width:44px;min-width:44px;height:44px;min-height:44px;margin:0;padding:0;
      border:0;border-radius:8px;background:transparent;color:var(--brand);
      font-size:25px;font-weight:400;line-height:1;
    }
    #operatorDialogs #operatorNewChat[hidden] {display:none!important}
    #operatorDialogs .operator-filters:has(> #operatorNewChat:not([hidden])) #operatorSearch {padding-inline-end:48px}
    #operatorDialogs .operator-filters:has(> #operatorNewChat:not([hidden])):has(#operatorSearchClear:not([hidden])) #operatorSearch {padding-inline-end:88px}
    #operatorDialogs .operator-search:has(+ #operatorNewChat:not([hidden])) #operatorSearchClear:not([hidden]) {right:48px}
    #operatorDialogs #operatorNewChat::before {
      content:"";position:absolute;inset:6px;z-index:-1;border-radius:7px;pointer-events:none;
    }
    #operatorDialogs #operatorNewChat:is(:hover,:focus-visible):enabled {background:transparent;box-shadow:none}
    #operatorDialogs #operatorNewChat:is(:hover,:focus-visible):enabled::before {background:var(--paper)}
    #operatorDialogs #operatorNewChat:focus-visible {outline:2px solid var(--brand);outline-offset:-6px}
    .operator-new-chat-dialog {
      position:fixed;inset:0;margin:auto;
      width:min(520px,calc(100vw - 24px));height:fit-content;max-height:90dvh;overflow:auto;box-sizing:border-box;border:1px solid var(--line);border-radius:14px;padding:0;background:var(--card);color:var(--ink);box-shadow:0 24px 80px #0005
    }
    .operator-new-chat-dialog::backdrop{background:#071d1688}.operator-new-chat-dialog header{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 16px;border-bottom:1px solid var(--line)}.operator-new-chat-dialog h2{margin:0;font-size:18px}.operator-new-chat-dialog form{display:grid;gap:10px;padding:14px 16px}.operator-new-chat-dialog label{display:grid;gap:4px;color:var(--muted);font-size:13px}.operator-new-chat-dialog input,.operator-new-chat-dialog select,.operator-new-chat-dialog textarea{box-sizing:border-box;width:100%;min-width:0;border:1px solid var(--line);border-radius:8px;padding:9px 10px;background:var(--card);color:var(--ink);font:inherit}.operator-new-chat-dialog textarea{min-height:110px;resize:vertical}.operator-new-chat-dialog small{color:var(--muted)}.operator-new-chat-dialog [role=status]{min-height:1em;margin:0;color:var(--muted);overflow-wrap:anywhere}.operator-new-chat-dialog .operator-new-chat-actions{display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap}.operator-new-chat-dialog button{min-height:40px}@media(max-width:440px){.operator-new-chat-dialog{width:calc(100vw - 16px)}.operator-new-chat-dialog header,.operator-new-chat-dialog form{padding-inline:12px}.operator-new-chat-dialog .operator-new-chat-actions button{flex:1;min-height:44px}}`;
  document.head.append(style);

  async function api(method='GET',payload){
    const member=identity();if(!member)throw Error(language().error);
    const query=new URLSearchParams({expected_tenant_id:String(member.tenant_id),expected_user_id:String(member.telegram_id)});
    const response=await fetch('/api/platform/ai/dialogs/new?'+query,{method,credentials:'same-origin',cache:'no-store',headers:method==='POST'?{'Content-Type':'application/json'}:undefined,body:method==='POST'?JSON.stringify({...payload,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id}):undefined});
    let result;try{result=await response.json()}catch{throw Error(language().error)}
    if(!response.ok||result.success!==true)throw Object.assign(Error(result.error||language().error),{status:response.status,keep_request:result.keep_request===true});
    return result.result;
  }

  async function loadSources(force=false){
    const owner=keyFor(identity());
    if(sourceOwner!==owner){sources=[];dealContext=false;loadedAt=0;sourceLoad=null;sourceOwner=owner;}
    if(sourceLoad)return sourceLoad;
    if(!force&&Date.now()-loadedAt<30000)return sources;
    const request=api().then(result=>{
      if(sourceOwner!==owner||keyFor(identity())!==owner)return [];
      loadedAt=Date.now();dealContext=result.deal_context===true;
      sources=Array.isArray(result.sources)?result.sources:[];
      return sources;
    });
    sourceLoad=request;
    try{return await request;}finally{if(sourceLoad===request)sourceLoad=null;}
  }

  function ensureDialog(){
    if(dialog?.isConnected)return dialog;
    dialog=document.createElement('dialog');dialog.className='operator-new-chat-dialog';dialog.setAttribute('aria-labelledby','operatorNewChatTitle');
    dialog.innerHTML=`<header><h2 id="operatorNewChatTitle"></h2><button type="button" class="outline" data-new-chat-close></button></header><form><label><span data-label="source"></span><select required data-field="source"></select></label><label><span data-label="phone"></span><input data-field="phone" type="tel" inputmode="tel" autocomplete="tel" maxlength="16" required></label><small data-phone-hint></small><label><span data-label="text"></span><textarea data-field="text" maxlength="8000" required></textarea></label><p role="status" aria-live="polite"></p><div class="operator-new-chat-actions"><button type="button" class="outline" data-new-chat-cancel></button><button type="submit" class="primary" data-new-chat-send></button></div></form>`;
    document.body.append(dialog);
    const close=()=>{if(formState?.submitting)return;dialog.close?.();dialog.removeAttribute('open');formState=null;};
    dialog.querySelector('[data-new-chat-close]').onclick=close;
    dialog.querySelector('[data-new-chat-cancel]').onclick=close;
    dialog.addEventListener('cancel',event=>{event.preventDefault();});
    dialog.querySelector('form').onsubmit=submit;
    dialog.addEventListener('input',event=>{
      if(!formState||formState.submitted)return;
      formState.requestId=crypto.randomUUID();
      const member=identity();if(member)try{sessionStorage.setItem(formState.key,JSON.stringify({channel_id:dialog.querySelector('[data-field=source]').value,phone:dialog.querySelector('[data-field=phone]').value,text:dialog.querySelector('[data-field=text]').value,request_id:formState.requestId,submitted:formState.submitted===true}));}catch{}
    });
    return dialog;
  }

  function localize(node){
    const c=language();node.querySelector('#operatorNewChatTitle').textContent=c.title;
    node.querySelector('[data-new-chat-close]').textContent='×';node.querySelector('[data-new-chat-close]').setAttribute('aria-label',c.close);
    node.querySelector('[data-new-chat-cancel]').textContent=c.cancel;node.querySelector('[data-new-chat-send]').textContent=c.send;
    for(const field of ['source','phone','text'])node.querySelector(`[data-label=${field}]`).textContent=c[field];
    node.querySelector('[data-phone-hint]').textContent=c.phoneHint;
    node.querySelector('[data-field=phone]').placeholder='+994501234567';node.querySelector('[data-field=text]').placeholder=c.textHint;
  }

  async function open(context=null){
    if(formState?.submitting||dialog?.open)return;
    const owner=keyFor(identity());
    const c=language(),button=document.getElementById('operatorNewChat');if(button)button.disabled=true;
    try{
      const permitted=await loadSources(true);
      if(keyFor(identity())!==owner||context&&!context.isCurrent())return;
      const serverMessage=({ru:'Привязка нового чата к сделке пока не включена на сервере.',az:'Serverdə sövdələşməyə yeni çat bağlama hələ aktiv deyil.',en:'The server does not yet accept chats linked to a deal.'})[window.tenantI18n?.language||'az'];
      const noPhone=({ru:'Привяжите к сделке клиента с действующим номером телефона.',az:'Sövdələşməyə telefon nömrəsi olan müştəri bağlayın.',en:'Link a customer with a valid phone number to this deal.'})[window.tenantI18n?.language||'az'];
      if(context?.taskSource==='kommo'&&!dealContext)throw Error(serverMessage);
      const blocked=context?.dealId?(!dealContext?serverMessage:!context.phone?noPhone:''):'';
      if(dialog?.open)return;
      const allowedChannels=Array.isArray(context?.channelIds)?new Set(context.channelIds.map(String)):null;
      const available=context?permitted.filter(source=>(!context.ticketId||source.owned_by_me===true)&&(!context.channelId||source.channel_id===context.channelId)&&(!allowedChannels||allowedChannels.has(String(source.channel_id)))):permitted;
      if(!available.length&&!blocked)throw Error(c.noSource);
      const node=ensureDialog();localize(node);const select=node.querySelector('[data-field=source]');
      select.replaceChildren(...available.map(source=>{const option=document.createElement('option');option.value=source.channel_id;option.textContent=source.name||'WhatsApp';return option;}));
      const key=context?owner+(context.ticketId?':case:'+context.ticketId:context.dealId?':deal:'+context.dealSource+':'+context.dealId:(context.taskSource==='kommo'?':kommo-task:':':task:')+context.taskId)+':'+context.phone:owner;
      let saved=null;try{saved=JSON.parse(sessionStorage.getItem(key)||'null')}catch{}
      const eligible=saved&&saved.request_id&&(!context||context.phone===saved.phone)&&available.some(source=>source.channel_id===saved.channel_id);
      if(context&&saved?.submitted&&!eligible)throw Error(c.unknown);
      formState={key,owner,context,blocked,requestId:eligible?saved.request_id:crypto.randomUUID(),submitted:eligible&&saved.submitted===true,submitting:false};
      node.querySelector('form').reset();
      const phone=node.querySelector('[data-field=phone]');phone.readOnly=Boolean(context);
      if(context){phone.value=context.phone;const preferred=[context.channelId,context.preferredChannelId].find(id=>id&&available.some(source=>source.channel_id===id));select.value=preferred||available[0]?.channel_id||"";}
      if(eligible){select.value=saved.channel_id;node.querySelector('[data-field=phone]').value=saved.phone||'';node.querySelector('[data-field=text]').value=saved.text||'';}
      for(const field of node.querySelectorAll('[data-field]'))field.disabled=formState.submitted===true||Boolean(context?.channelId)&&field.dataset.field==='source';
      node.querySelector('[role=status]').textContent=blocked||(formState.submitted?c.unknown:'');node.querySelector('[data-new-chat-send]').disabled=Boolean(blocked);node.querySelector('[data-new-chat-send]').textContent=formState.submitted?c.check:c.send;
      if(typeof node.showModal==='function')node.showModal();else node.setAttribute('open','');
      node.querySelector('[data-field=phone]').focus();
    }catch(error){window.alert(error.message||c.error);}
    finally{if(button)button.disabled=false;}
  }

  async function submit(event){
    event.preventDefault();if(!formState||formState.blocked||formState.submitting||formState.owner!==keyFor(identity())
      ||formState.context&&!formState.context.isCurrent())return;
    const node=dialog,c=language(),button=node.querySelector('[data-new-chat-send]'),status=node.querySelector('[role=status]'),member=identity();
    const flow=formState,context=flow.context;
    const payload={channel_id:node.querySelector('[data-field=source]').value,phone:node.querySelector('[data-field=phone]').value.trim(),text:node.querySelector('[data-field=text]').value,request_id:formState.requestId,...(context?.ticketId?{case_ticket_id:context.ticketId}:context?.taskId?{task_id:context.taskId,...(context.taskSource==='kommo'?{task_source:'kommo'}:{})}:context?.dealId?{deal_source:context.dealSource,deal_id:context.dealId}:{})};
    if(!payload.channel_id||!/^\+[1-9]\d{5,14}$/.test(payload.phone)||!payload.text.trim()||context&&(payload.phone!==context.phone||context.channelId&&payload.channel_id!==context.channelId||Array.isArray(context.channelIds)&&!context.channelIds.includes(payload.channel_id))){status.textContent=c.error;return;}
    formState.submitting=true;formState.submitted=true;button.disabled=true;button.textContent=c.sending;status.textContent='';
    for(const field of node.querySelectorAll('[data-field]'))field.disabled=true;
    try{
      sessionStorage.setItem(flow.key,JSON.stringify({...payload,submitted:true}));
      const result=await api('POST',payload);
      if(formState!==flow||flow.owner!==keyFor(identity()))return;
      if(result.existing){
        status.textContent=c.openExisting;
        if(context)try{sessionStorage.setItem(flow.key,JSON.stringify({...payload,submitted:false}));}catch{}
        else try{sessionStorage.removeItem(flow.key);}catch{}
        node.close?.();node.removeAttribute('open');formState=null;
        if(context){
          if(context.isCurrent()&&await context.onOpened(result.route,payload.text))
            try{sessionStorage.removeItem(flow.key);}catch{}
        }else await window.tenantOperator?.openDialog?.({...result.route,compose_draft:payload.text});
        return;
      }
      if(result.state==='accepted'){
        status.textContent=c.sent;try{sessionStorage.removeItem(flow.key);}catch{}
        const route=result.route;node.close?.();node.removeAttribute('open');formState=null;
        if(context){if(context.isCurrent())await context.onOpened(route);}
        else {await window.tenantOperator?.refresh?.();await window.tenantOperator?.openDialog?.(route);}
        return;
      }
      if(result.state==='unknown')status.textContent=c.unknown;else status.textContent=c.error;
      if(member)try{sessionStorage.setItem(flow.key,JSON.stringify({...payload,submitted:true}));}catch{}
    }catch(error){
      if(formState!==flow||flow.owner!==keyFor(identity()))return;
      status.textContent=error.keep_request?c.unknown:(error.status===503?c.unknown:error.message||c.error);
      const uncertain=error.keep_request===true||!error.status||error.status>=500;
      if(uncertain)status.textContent=c.unknown;
      formState.submitted=uncertain;
      if(!uncertain){formState.requestId=crypto.randomUUID();for(const field of node.querySelectorAll('[data-field]'))field.disabled=Boolean(context)&&field.dataset.field==='source';}
      if(member)try{sessionStorage.setItem(flow.key,JSON.stringify({...payload,request_id:formState.requestId,submitted:uncertain}));}catch{}
    }finally{
      if(dialog?.isConnected&&formState===flow){formState.submitting=false;button.disabled=false;button.textContent=formState.submitted?c.check:c.send;}
    }
  }

  function localizeButton(button){
    const label=language().newChat;
    button.title=label;
    button.setAttribute('aria-label',label);
  }

  async function install(){
    const search=root.querySelector('.operator-filters > .operator-search');
    if(!search||!identity()||!window.tenantOperator?.hasRight?.('dialogs'))return;
    let button=document.getElementById('operatorNewChat');
    if(!button){
      button=document.createElement('button');
      button.type='button';
      button.id='operatorNewChat';
      button.hidden=true;
      button.textContent='+';
      button.setAttribute('aria-haspopup','dialog');
      button.onclick=()=>void open();
      search.after(button);
    }
    localizeButton(button);
    try{const available=await loadSources();button.hidden=!available.length;}catch{button.hidden=true;}
  }

  const observer=new MutationObserver(()=>{void install();});
  observer.observe(root,{childList:true,subtree:true});
  document.addEventListener('tenant-profile',()=>{if(formState&&formState.owner!==keyFor(identity())){dialog?.close();formState=null;}void install();});
  document.addEventListener('tenant-language',()=>{const button=document.getElementById('operatorNewChat');if(button)localizeButton(button);if(dialog?.isConnected)localize(dialog);});
  window.tenantDialogNewChat={
    async sourcesForTask(){
      if(!window.tenantOperator?.hasRight?.('dialogs'))return [];
      return loadSources();
    },
    openForTask(context){
      const valid=context?.taskSource==='kommo'?/^[1-9][0-9]{0,18}$/.test(context.taskId||''):
        /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(context?.taskId||'');
      if(!valid||
         !/^\+[1-9]\d{5,14}$/.test(context.phone||'')||!context.isCurrent?.()||
         !window.tenantOperator?.hasRight?.('dialogs'))return false;
      return open(context);
    },
    openForDeal(context){
      const validId=context?.dealSource==='native'
        ?/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(context.dealId||'')
        :context?.dealSource==='kommo'&&/^[1-9][0-9]{0,18}$/.test(context.dealId||'');
      if(!validId||context.phone&&!/^\+[1-9]\d{5,14}$/.test(context.phone)||!context.isCurrent?.()
          ||!window.tenantOperator?.hasRight?.('dialogs'))return false;
      return open(context);
    },
    async sourcesForCase(){
      return (await loadSources()).filter(source=>source.owned_by_me===true);
    },
    openForCase(context){
      if(!context?.ticketId||(context.channelId!==undefined&&!context.channelId)||Array.isArray(context.channelIds)&&!context.channelIds.length||!/^\+[1-9]\d{5,14}$/.test(context.phone||'')||!context.isCurrent?.())return;
      return open(context);
    }
  };
  void install();
})();
