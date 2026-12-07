/* Task Dialogue: exact, current routes only; avoid loading on card creation. */
(() => {
  'use strict';
  const labels = {
    ru:{loading:'Загружаем диалог…',unavailable:'К задаче не привязан доступный диалог.',error:'Не удалось загрузить диалог.',retry:'Повторить',earlier:'Более ранние сообщения',readOnly:'Переписка доступна только для просмотра.',empty:'В этой переписке пока нет сообщений.',open:'Открыть полный диалог',attachment:'Открыть вложение',media:'Вложение',sources:'Связанные диалоги',choose:'Выберите связанный диалог.',participant:'Собеседник TikTok',account:'Аккаунт TikTok'},
    az:{loading:'Dialoq yüklənir…',unavailable:'Tapşırığa əlçatan dialoq bağlanmayıb.',error:'Dialoqu yükləmək mümkün olmadı.',retry:'Təkrar et',earlier:'Əvvəlki mesajlar',readOnly:'Yazışma yalnız baxış üçün əlçatandır.',empty:'Hələ mesaj yoxdur.',open:'Tam dialoqu aç',attachment:'Qoşmanı aç',media:'Qoşma',sources:'Əlaqəli dialoqlar',choose:'Əlaqəli dialoqu seçin.',participant:'TikTok həmsöhbəti',account:'TikTok hesabı'},
    en:{loading:'Loading conversation…',unavailable:'No accessible conversation is linked to this task.',error:'Could not load the conversation.',retry:'Retry',earlier:'Earlier messages',readOnly:'This conversation is read-only.',empty:'There are no messages yet.',open:'Open full conversation',attachment:'Open attachment',media:'Attachment',sources:'Linked conversations',choose:'Choose a linked conversation.',participant:'TikTok participant',account:'TikTok account'},
  };
  const words=()=>labels[window.tenantI18n?.language]||labels.az;
  const uuid=value=>typeof value==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value);
  const id=value=>/^[1-9][0-9]{0,18}$/.test(String(value??''));
  const exactRoute=r=>!!(r&&['connect','kommo','operator_widget','tiktok','instagram'].includes(r.provider)
    &&typeof r.channel_id==='string'&&r.channel_id&&typeof r.conversation_id==='string'&&r.conversation_id
    &&(id(r.lead_id)||['tiktok','instagram'].includes(r.provider)));
  const routeKey=r=>JSON.stringify([r.provider,String(r.lead_id??''),r.channel_id,r.conversation_id,r.source_revision||'',r.deal_link_id||'']);
  function node(tag,cls,copy=''){
    const item=document.createElement(tag);if(cls)item.className=cls;if(copy)item.textContent=copy;return item;
  }
  function button(copy,fn){
    const item=node('button','outline',copy);item.type='button';item.onclick=fn;return item;
  }
  function date(value){
    const stamp=new Date(value||'');return Number.isFinite(+stamp)?stamp.toLocaleString(window.tenantI18n?.language||undefined):'';
  }
  const panes=new WeakMap();
  function mount(host,{source,row,scope,isCurrent=()=>true,openFull,member}={}){
    panes.get(host)?.release();
    let released=false,request=null,session=null,resolveSerial=0,selectionSerial=0,observer=null,clearAccess=()=>{};
    const alive=()=>!released&&host.isConnected&&isCurrent();
    const c=words();
    const notice=node('div','task-dialog-notice');notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');
    const choices=node('div','support-linked-sources');choices.setAttribute('aria-label',c.sources);choices.hidden=true;
    const conversation=node('div','support-linked-dialog task-linked-dialog-content');
    const layout=node('div','support-linked-layout');layout.append(choices,conversation);
    host.replaceChildren(notice,layout);
    function setNotice(copy='',busy=false,action=null){
      if(!alive())return;
      notice.replaceChildren();host.setAttribute('aria-busy',String(busy));
      if(busy){
        const spinner=node('i','spinner task-dialog-spinner');spinner.setAttribute('aria-hidden','true');notice.append(spinner);
      }
      if(copy)notice.append(node('span','',copy));
      if(action)notice.append(button(c.retry,action));
    }
    function cancel(){
      request?.abort();request=null;
      clearAccess();clearAccess=()=>{};
      session?.release();session=null;
      conversation.replaceChildren();
    }
    function release(){
      if(released)return;
      released=true;resolveSerial++;selectionSerial++;observer?.disconnect();
      cancel();if(panes.get(host)?.release===release){panes.delete(host);host.removeAttribute('aria-busy');host.replaceChildren();}
    }
    const handle={release};panes.set(host,handle);
    const modal=host.closest('.modal');
    if(modal&&typeof MutationObserver==='function'){
      observer=new MutationObserver(()=>{if(!alive())release();});
      observer.observe(modal,{subtree:true,childList:true,attributes:true,attributeFilter:['class','hidden']});
    }
    const validScope=()=>uuid(scope?.expected_tenant_id)&&/^[-]?[1-9][0-9]{0,18}$/.test(String(scope?.expected_user_id||''));
    async function get(path,params,signal){
      if(!validScope())throw Object.assign(new Error('scope'),{status:403});
      const query=new URLSearchParams({...params,expected_tenant_id:scope.expected_tenant_id,expected_user_id:scope.expected_user_id});
      const res=await fetch(path+'?'+query,{method:'GET',cache:'no-store',credentials:'same-origin',redirect:'error',signal});
      if(!res.ok)throw Object.assign(new Error('linked_dialog_unavailable'),{status:res.status});
      const data=await res.json();
      if(!data||data.success===false)throw new Error('invalid_dialog_reply');
      return data;
    }
    const linkedTaskUrl=()=>'/api/platform/crm/native/tasks/'+encodeURIComponent(row.id);
    const caseUrl=()=>'/api/platform/ai/support-tickets/'+encodeURIComponent(row.related_case_id);
    const taskHistory=route=>async(before,signal)=>{
      const query={linked_kind:'dialog',...(before?{before}:{})};
      if(route.provider==='tiktok')query.provider='tiktok';
      const {document:page}=await get(linkedTaskUrl(),query,signal);
      if(page?.kind!=='dialog')throw new Error('invalid_task_dialog');
      return page;
    };
    const caseHistory=async(before,signal)=>{
      const {result:page}=await get(caseUrl(),{assignee_history:'1',...(before?{before}:{})},signal);
      return page;
    };
    const deal=source==='native'?row?.deal_id||row?.related_deal_id:row?.kommo_lead_id;
    const readableDeal=row?.deal_readable===true&&(source==='native'?uuid(String(deal||'')):source==='kommo'&&id(deal));
    const dealHistory=route=>async(before,signal)=>{
      const {result:page}=await get('/api/platform/ai/dialogs/deal-history',
        {source,deal_id:deal,link_id:route.deal_link_id,...(before?{before}:{})},signal);
      if(page?.dialog?.deal_link_id!==route.deal_link_id)throw new Error('invalid_deal_dialog');
      return page;
    };
    const zernioHistory=route=>async(before,signal)=>{
      const actor=member||window.tenantOperator?.member;
      if(!uuid(route.channel_id)||!/^([a-f0-9]{64})$/.test(route.source_revision||'')||
          actor?.tenant_id!==scope.expected_tenant_id||String(actor?.telegram_id)!==String(scope.expected_user_id))
        throw Object.assign(new Error('invalid_zernio_scope'),{status:403});
      const started=Date.now();
      const page=await get('/api/platform/integrations/tiktok/zernio/dialogs'+(actor.role==='owner'?'':'/staff'),
        {channel_id:route.channel_id,thread:route.conversation_id,expected_revision:route.source_revision,limit:25,...(before?{before}:{})},signal);
      if(Date.now()-started>=15000||page.thread!==route.conversation_id||page.journal_source_revision!==route.source_revision||page.read_only!==true)
        throw Object.assign(new Error('invalid_zernio_receipt'),{status:409});
      const peer=page.peer?.verified===true?String(page.peer.display_name||page.peer.username||'').slice(0,100):'';
      if(!Array.isArray(page.messages))throw new Error('invalid_zernio_messages');
      return {...page,accessUntil:started+15000,messages:page.messages.map(item=>({id:item.message,direction:item.outgoing===1?'outgoing':'incoming',
        author_name:item.outgoing===1?c.account:peer||c.participant,happened_at:item.sent_at,body:item.body,
        message_type:Array.isArray(item.attachments)&&item.attachments.length?c.media:''}))};
    };
    async function instagramOrigins(signal){
      if(!validScope())throw Object.assign(new Error('scope'),{status:403});
      // The existing document-origin resolver is a read-only action behind
      // POST: it independently reauthorizes the task and each native route.
      const res=await fetch('/api/platform/dialog-documents',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'instagram_origins',
          kind:'task',id:row.id,expected_tenant_id:scope.expected_tenant_id,expected_user_id:scope.expected_user_id})});
      if(!res.ok)throw Object.assign(new Error('instagram_origin_unavailable'),{status:res.status});
      const data=await res.json();
      if(data?.success!==true||!Array.isArray(data.result?.routes))throw new Error('invalid_instagram_routes');
      return data.result.routes.filter(r=>r?.provider==='instagram'&&exactRoute(r)&&
        r.channel_id===window.tenantProfileSnapshot?.capabilities?.instagram_inbox&&/^[a-f0-9]{64}$/.test(r.source_revision||''))
        .map(r=>({...r,nativeInstagram:true}));
    }
    const instagramHistory=(route,access)=>async(before,signal)=>{
      const started=Date.now();
      const page=await get('/api/platform/integrations/instagram/dialogs',{thread:route.conversation_id,
        source_revision:route.source_revision,limit:'50',...(before?{before}:{})},signal);
      if(Date.now()-started>=15000||page.work?.source_revision!==route.source_revision||!Array.isArray(page.messages)
          ||access&&(!page.independent_read_scope||await access.ready()!=='allowed'||!access.allows(page.independent_read_scope)))
        throw Object.assign(new Error('invalid_instagram_receipt'),{status:409});
      return {accessUntil:started+15000,messages:page.messages,
        next_before:page.more===true?String(page.messages[0]?.id||''):null};
    };
    function bubble(item,allowAttachment){
      const article=node('article','operator-message task-chat-message');
      article.dataset.direction=item.direction==='outgoing'?'outgoing':'incoming';
      const title=node('small','',[item.author_name,date(item.at||item.happened_at||item.created_at)].filter(Boolean).join(' · '));
      const text=node('p','task-chat-message-body',item.body||item.message_type||'');article.append(title,text);
      if(allowAttachment&&typeof item.attachment_url==='string'&&item.attachment_url.startsWith('/api/platform/crm/chat/attachment?')){
        const link=node('a','',c.attachment);link.href=item.attachment_url;link.target='_blank';link.rel='noopener noreferrer';article.append(link);
      }
      return article;
    }
    function transcript(readPage,selected,{route=null,attachments=false,retry,openGuard=null}={}){
      const controller=new AbortController();
      request=controller;
      const toolbar=node('div','operator-history-tools task-chat-tools');
      const log=node('div','support-case-read-history task-chat-transcript');
      log.setAttribute('role','log');
      const earlier=button(c.earlier,()=>void load(cursor));earlier.hidden=true;
      toolbar.append(earlier);
      if(route&&openFull)toolbar.append(button(c.open,()=>{if(selected())void openFull(route);}));
      conversation.replaceChildren(toolbar,log);
      const seen=new Set();
      let cursor=null,pending=false,accessUntil=0,accessTimer=0,guard=null;
      const protectedRoute=route?.zernio===true||route?.nativeInstagram===true;
      function expire(){
        if(!selected()||!accessUntil||Date.now()<accessUntil)return;
        conversation.replaceChildren();
        setNotice(c.unavailable,false,retry);
        cancel();
      }
      if(protectedRoute){
        clearAccess=()=>{clearTimeout(accessTimer);guard?.close();document.removeEventListener('visibilitychange',expire);};
        document.addEventListener('visibilitychange',expire);
      }
      function revoke(){
        if(!selected())return;
        cancel();setNotice(c.unavailable,false,retry);
      }
      if(openGuard)guard=openGuard(revoke);
      async function load(before=null){
        if(pending||!selected())return;
        pending=true;earlier.disabled=true;setNotice(c.loading,true);
        try{
          const page=await readPage(before,controller.signal,guard);
          if(!selected()||controller.signal.aborted)return;
          if(!Array.isArray(page?.messages)||page.messages.length>100)throw new Error('invalid_history');
          if(protectedRoute){
            accessUntil=page.accessUntil;
            if(Date.now()>=accessUntil){expire();return;}
            clearTimeout(accessTimer);accessTimer=setTimeout(expire,accessUntil-Date.now());
          }
          const height=log.scrollHeight,top=log.scrollTop;
          const more=document.createDocumentFragment();
          log.querySelector('[data-task-dialog-empty]')?.remove();
          for(const message of page.messages){
            if(!message||typeof message!=='object')continue;
            const key=message.id||message.external_id;
            if(key&&seen.has(key))continue;
            if(key)seen.add(key);
            more.append(bubble(message,attachments));
          }
          if(before)log.prepend(more);else log.append(more);
          cursor=typeof page.next_before==='string'&&page.next_before&&page.next_before!==before?page.next_before:null;
          earlier.hidden=!cursor;
          if(!log.children.length){const empty=node('p','sub',c.empty);empty.dataset.taskDialogEmpty='';log.append(empty);}
          log.scrollTop=before?top+log.scrollHeight-height:log.scrollHeight;
          setNotice(c.readOnly);
        }catch(error){
          if(!selected()||controller.signal.aborted)return;
          const denied=[401,403,404,409].includes(error.status);
          if(denied){cancel();setNotice(c.unavailable);}
          else setNotice(c.error,false,before?()=>void load(before):retry);
        }finally{pending=false;if(selected())earlier.disabled=false;}
      }
      void load();
    }
    function select(entry){
      if(!alive())return;
      const serial=++selectionSerial;cancel();setNotice(c.loading,true);
      const active=()=>alive()&&serial===selectionSerial;
      for(const choice of choices.querySelectorAll('button'))choice.setAttribute('aria-pressed',String(choice.dataset.routeKey===entry.key));
      const {route}=entry;
      const retry=()=>select(entry);
      if(entry.kind==='case-history'){transcript(caseHistory,active,{retry});return;}
      if(entry.kind==='task-history'){transcript(taskHistory(route),active,{retry,attachments:true});return;}
      if(entry.kind==='deal-history'){transcript(dealHistory(route),active,{route,retry});return;}
      if(route.provider==='tiktok'&&route.zernio===true){transcript(zernioHistory(route),active,{route,retry});return;}
      if(route.provider==='instagram'&&route.nativeInstagram===true){
        const actor=member||window.tenantProfileSnapshot?.member||window.tenantOperator?.member;
        const rights=window.tenantDialogReadAccess;
        if(actor?.tenant_id!==scope?.expected_tenant_id||String(actor?.telegram_id)!==String(scope?.expected_user_id)){
          setNotice(c.unavailable);return;
        }
        const openGuard=rights?.eligible(actor,route)?onLost=>rights.start(actor,route,{onLost}):null;
        transcript((before,signal,access)=>instagramHistory(route,access)(before,signal),active,{route,retry,openGuard});
        return;
      }
      let embedded;
      function unavailable(error){
        if(!active())return;
        embedded?.release();if(session===embedded)session=null;
        if(entry.taskFallback){transcript(taskHistory(route),active,{retry,attachments:true});return;}
        if(openFull&&!error&&route.provider==='tiktok'){
          conversation.append(button(c.open,()=>{if(active())void openFull(route);}));
          setNotice('');return;
        }
        setNotice(error&&![401,403,404,409].includes(error.status)?c.error:c.unavailable,false,error?retry:null);
      }
      try{
        // The same operator pane used in support cases. It owns all
        // permissions, composer behaviour, message loading and access revocation.
        embedded=window.tenantOperator?.mountConversation?.(conversation,route,{supportCase:true,onAccessLost:unavailable});
        session=embedded||null;
        if(!embedded){unavailable();return;}
        void Promise.resolve(embedded.open()).then(opened=>{
          if(!active()||session!==embedded)return;
          if(opened)setNotice();else unavailable();
        }).catch(error=>{if(session===embedded)unavailable(error);});
      }catch(error){unavailable(error);}
    }
    const direct=exactRoute(row?.related_dialog)?row.related_dialog:null;
    function render(entries){
      if(!alive())return;
      const found=new Map();
      for(const entry of entries)if(!found.has(entry.key))found.set(entry.key,entry);
      const all=[...found.values()];
      choices.replaceChildren();choices.hidden=all.length<2;
      for(const entry of all){
        const label=entry.route?.customer_name||entry.route?.channel_name||
          ({connect:'WhatsApp',tiktok:'TikTok',instagram:'Instagram',kommo:'Kommo'}[entry.route?.provider])||c.readOnly;
        const item=button(label,()=>select(entry));item.classList.add('support-linked-source');item.dataset.routeKey=entry.key;
        item.setAttribute('aria-pressed','false');choices.append(item);
      }
      if(all.length===1||all.length&&direct)select(all[0]);
      else setNotice(all.length?c.choose:c.unavailable);
    }
    async function resolve(){
      if(!alive())return;
      const token=++resolveSerial;selectionSerial++;cancel();setNotice(c.loading,true);
      const controller=new AbortController();request=controller;
      const relevant=()=>alive()&&resolveSerial===token&&!controller.signal.aborted;
      const entries=[];
      if(source==='native'&&uuid(row?.id)&&direct)entries.push({key:routeKey(direct),route:direct,
        kind:row.ordinary_dialog_read===true?'operator':'task-history',taskFallback:!['operator_widget','tiktok'].includes(direct.provider)});
      const canCase=source==='native'&&row?.ordinary_case_read===true&&uuid(row.related_case_id);
      try{
        if(canCase){
          const {result}=await get(caseUrl(),{linked_dialogues:'1'},controller.signal);
          if(!relevant())return;
          if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
            entries.push({key:routeKey(route),kind:'operator',route});
          if(!entries.length&&result?.case_history_only===true)entries.push({key:'case-history',kind:'case-history'});
        }
        if(!entries.length&&source==='native'&&uuid(row?.id)&&window.tenantProfileSnapshot?.capabilities?.instagram_inbox){
          try{
            const routes=await instagramOrigins(controller.signal);
            if(!relevant())return;
            for(const route of routes)entries.push({key:routeKey(route),route,kind:'operator'});
          }catch(error){
            if(!relevant())return;
            if(!readableDeal&&![401,403,404,409].includes(error.status))throw error;
          }
        }
        if(!entries.length&&readableDeal){
          const {result}=await get('/api/platform/ai/dialogs/for-deal',{source,deal_id:deal},controller.signal);
          if(!relevant())return;
          if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
            entries.push({key:routeKey(route),kind:route.deal_link_id?'deal-history':'operator',route});
        }
        if(relevant())render(entries);
      }catch(error){
        if(!relevant())return;
        if(entries.length)render(entries);
        else if([401,403,404,409].includes(error.status))setNotice(c.unavailable);
        else setNotice(c.error,false,resolve);
      }
    }
    void resolve();
    return handle;
  }
  const style=node('style');
  style.textContent='.task-dialog-notice{display:flex;align-items:center;gap:8px}.task-dialog-notice .task-dialog-spinner{display:inline-block;width:16px;height:16px;border:2px solid var(--line);border-top-color:var(--brand);border-radius:50%;animation:task-dialog-spin .8s linear infinite}@keyframes task-dialog-spin{to{transform:rotate(360deg)}}.task-linked-dialog-content:not(:empty){min-height:min(48dvh,430px)}.task-linked-dialog-content #operatorConversationPane{min-height:min(50dvh,470px);width:100%}.task-chat-tools{flex-wrap:wrap}.task-chat-transcript{max-height:48dvh;overflow:auto}.task-chat-message-body{white-space:pre-wrap;overflow-wrap:anywhere}.task-chat-message[data-direction=outgoing]{margin-inline-start:12%}.task-chat-message[data-direction=incoming]{margin-inline-end:12%}';
  document.head.append(style);
  window.tenantTaskDialogTab={mount};
})();

