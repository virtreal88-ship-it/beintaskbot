/* Task Dialogue: exact, current routes only; avoid loading on card creation. */
(() => {
  'use strict';
  const labels = {
    ru:{newChat:'Начать новый чат',loading:'Загружаем диалог…',unavailable:'К задаче не привязан доступный диалог.',error:'Не удалось загрузить диалог.',retry:'Повторить',earlier:'Более ранние сообщения',readOnly:'Переписка доступна только для просмотра.',empty:'В этой переписке пока нет сообщений.',open:'Открыть полный диалог',attachment:'Открыть вложение',media:'Вложение',sources:'Диалоги',newMessage:'Новое сообщение',original:'Из задачи',caseSource:'Из обращения',choose:'Выберите связанный диалог.',participant:'Собеседник TikTok',account:'Аккаунт TikTok'},
    az:{newChat:'Yeni çat başlat',loading:'Dialoq yüklənir…',unavailable:'Tapşırığa əlçatan dialoq bağlanmayıb.',error:'Dialoqu yükləmək mümkün olmadı.',retry:'Təkrar et',earlier:'Əvvəlki mesajlar',readOnly:'Yazışma yalnız baxış üçün əlçatandır.',empty:'Hələ mesaj yoxdur.',open:'Tam dialoqu aç',attachment:'Qoşmanı aç',media:'Qoşma',sources:'Dialoqlar',newMessage:'Yeni mesaj',original:'Tapşırıqdan',caseSource:'Müraciətdən',choose:'Əlaqəli dialoqu seçin.',participant:'TikTok həmsöhbəti',account:'TikTok hesabı'},
    en:{newChat:'Start a new chat',loading:'Loading conversation…',unavailable:'No accessible conversation is linked to this task.',error:'Could not load the conversation.',retry:'Retry',earlier:'Earlier messages',readOnly:'This conversation is read-only.',empty:'There are no messages yet.',open:'Open full conversation',attachment:'Open attachment',media:'Attachment',sources:'Conversations',newMessage:'New message',original:'From the task',caseSource:'From the case',choose:'Choose a linked conversation.',participant:'TikTok participant',account:'TikTok account'},
  };
  const words=()=>labels[window.tenantI18n?.language]||labels.az;
  const uuid=value=>typeof value==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(value);
  const id=value=>/^[1-9][0-9]{0,18}$/.test(String(value??''));
  const exactRoute=r=>!!(r&&['connect','kommo','operator_widget','tiktok','instagram'].includes(r.provider)
    &&typeof r.channel_id==='string'&&typeof r.conversation_id==='string'
    &&((r.provider==='kommo'&&/^[a-f0-9]{64}$/.test(r.task_deal_cache_key||''))||(r.channel_id&&r.conversation_id))
    &&(id(r.lead_id)||['tiktok','instagram'].includes(r.provider)));
  const routeKey=r=>JSON.stringify([r.provider,String(r.lead_id??''),r.channel_id,r.conversation_id,r.source_revision||'',r.deal_link_id||'']);
  function node(tag,cls,copy=''){
    const item=document.createElement(tag);if(cls)item.className=cls;if(copy)item.textContent=copy;return item;
  }
  function button(copy,fn){
    const item=node('button','outline',copy);item.type='button';item.onclick=fn;return item;
  }
  const panes=new WeakMap();
  function mount(host,{source,row,scope,isCurrent=()=>true,openFull,member}={}){
    panes.get(host)?.release();
    let released=false,request=null,session=null,resolveSerial=0,selectionSerial=0,observer=null,clearAccess=()=>{};
    const alive=()=>!released&&host.isConnected&&isCurrent();
    const c=words();
    const notice=node('div','task-dialog-notice');notice.setAttribute('role','status');notice.setAttribute('aria-live','polite');
    const choices=node('div','support-linked-sources task-dialog-sources');choices.setAttribute('role','complementary');choices.setAttribute('aria-label',c.sources);choices.hidden=true;
    const conversation=node('div','support-linked-dialog task-linked-dialog-content');
    const layout=node('div','support-linked-layout task-dialog-layout');layout.append(choices,conversation);
    host.replaceChildren(notice,layout);
    let phone=String(row?.contact_card_phone||'').replace(/[\s().-]/g,'');
    const newChat=window.tenantDialogNewChat;
    const canCompose=()=>alive()&&(source==='native'&&uuid(row?.id)||source==='kommo'&&id(row?.id))&&uuid(row?.contact_card_id)&&/^\+[1-9]\d{5,14}$/.test(phone)&&!!newChat?.openForTask;
    const compose=button('+',()=>void newChat.openForTask({taskId:row.id,taskSource:source,phone,isCurrent:()=>canCompose()&&canSend,onOpened:openComposed}));
    compose.className='task-dialog-new-message';compose.title=c.newChat;compose.setAttribute('aria-label',c.newChat);compose.setAttribute('aria-haspopup','dialog');
    let canSend=false,knownEntries=[];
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
      const history=conversation.querySelector('.task-chat-transcript');
      conversation.replaceChildren();
      if(history)document.dispatchEvent(new CustomEvent('tenant-task-history-closed',{detail:{history}}));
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
    const offlineComposedHistory=route=>async(before,signal)=>{
      const inherited=!!route.task_deal_history_key;
      const scope=route.offline_composed_history&&!inherited?{deal_source:'kommo',deal_id:deal}:{task_source:'kommo',task_id:row.id};
      if(inherited)scope.task_deal_history_key=route.task_deal_history_key;
      const {result:page}=await get('/api/platform/ai/dialogs/new',
        {...scope,history:'1',channel_id:route.channel_id,conversation_id:route.conversation_id,
          lead_id:route.lead_id,...(before?{before}:{})},signal);
      const key=route.offline_composed_history&&!inherited?'offline_composed_history':'offline_task_history';
      if(!page?.dialog?.[key]||routeKey(page.dialog)!==routeKey(route)
          ||page.dialog.task_deal_history_key!==route.task_deal_history_key)throw new Error('invalid_task_dialog');
      return page;
    };
    const kommoDealCache=route=>async(cursor,signal)=>{
      const {result:page}=await get('/api/platform/ai/dialogs/new',
        {task_source:'kommo',task_id:row.id,task_deal_cache:'1',
          task_deal_cache_key:route.task_deal_cache_key,...(cursor?{cursor}:{})},signal);
      if(!page?.dialog||routeKey(page.dialog)!==routeKey(route)
          ||page.dialog.task_deal_cache_key!==route.task_deal_cache_key)throw new Error('invalid_task_dialog');
      return {messages:page.messages,next_before:page.next_cursor};
    };
    const clientHistory=route=>async(before,signal)=>{
      const {result:page}=await get('/api/platform/ai/dialogs/new',
        {task_source:source,task_id:row.id,history:'1',channel_id:route.channel_id,
          conversation_id:route.conversation_id,lead_id:route.lead_id,
          task_client_history_key:route.task_client_history_key,...(before?{before}:{})},signal);
      if(!page?.dialog||routeKey(page.dialog)!==routeKey(route)
          ||page.dialog.task_client_history_key!==route.task_client_history_key)throw new Error('invalid_task_dialog');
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
    const channelName=route=>route?.channel_name||
      ({connect:'WhatsApp',tiktok:'TikTok',instagram:'Instagram',kommo:'Kommo',operator_widget:'Operator'}[route?.provider])||'';
    const isTaskRoute=route=>!route||directKey===routeKey(route);
    const clean=value=>typeof value==='string'?value.trim():'';
    const number=value=>{
      const text=clean(value),digits=text.replace(/\D/g,'');
      if(!/^\+?[0-9() .-]+$/.test(text))return '';
      if(!text.startsWith('+')&&/^0?[1-9][0-9]{8}$/.test(digits))return '994'+digits.slice(-9);
      return /^[1-9][0-9]{6,14}$/.test(digits)?digits:'';
    };
    const taskPhone=()=>number(row?.contact_card_phone||row?.customer_phone||row?.phone);
    const routePhone=route=>number(route?.customer_phone||route?.phone||route?.canonical_phone)||
      (route?.provider==='connect'&&clean(route.conversation_id).match(/^([1-9][0-9]{6,14})@(?:s\.whatsapp\.net|c\.us)$/)?.[1])||'';
    const customerLabel=({ru:'Клиент',az:'Müştəri',en:'Customer'})[window.tenantI18n?.language]||'Müştəri';
    const isGroup=route=>route?.customer_kind==='group'||route?.conversation_kind==='group'||clean(route?.conversation_id).endsWith('@g.us');
    const sameContact=route=>{
      if(isGroup(route)||route?.identity_conflict||route?.contact_identity_conflict)return false;
      const exactPhone=routePhone(route),attached=taskPhone();
      if(exactPhone&&attached)return exactPhone===attached;
      return isTaskRoute(route)||Boolean(route?.task_deal_cache_key&&row?.deal_readable===true&&
        id(row?.kommo_lead_id)&&String(row.kommo_lead_id)===String(route.lead_id));
    };
    const customerName=(route,existing='')=>{
      const nonName=[channelName(route),route?.provider,'WhatsApp','WhatsApp contact','Контакт WhatsApp','WhatsApp kontaktı','Kommo','Operator','TikTok','Instagram']
        .map(name=>clean(name).toLocaleLowerCase()).filter(Boolean);
      const person=[route?.manual_display_name,route?.customer_name,existing,sameContact(route)?row?.customer_name||row?.contact_name:'']
        .map(clean).find(name=>name&&!nonName.includes(name.toLocaleLowerCase())&&!number(name)&&!/@(?:s\.whatsapp\.net|c\.us|g\.us|lid)$/i.test(name));
      const digits=isGroup(route)?'':routePhone(route)||(sameContact(route)?taskPhone():'');
      return person||(digits?'+'+digits:customerLabel);
    };
    const customerPhone=route=>isGroup(route)?'':route?.customer_phone||route?.phone||
      (sameContact(route)?row?.contact_card_phone||row?.customer_phone||row?.phone:'')||'';
    const avatar=(name,cls)=>{const icon=node('span',cls,[...String(name).trim()][0]?.toLocaleUpperCase()||'•');icon.setAttribute('aria-hidden','true');return icon;};
    const headerSource=route=>({connect:'WhatsApp',kommo:'Kommo',tiktok:'TikTok',instagram:'Instagram',operator_widget:'Operator'})[route?.provider]||'';
    const sourceTone=route=>route?.provider==='kommo'?'archive':route?.provider==='connect'?'whatsapp':'other';
    const archiveCopy=({ru:'Архив',az:'Arxiv',en:'Archive'})[window.tenantI18n?.language]||'Arxiv';
    const sourceLabel=(route,readOnly=false)=>[channelName(route),readOnly&&route?.provider==='kommo'?archiveCopy:''].filter(Boolean).join(' · ');
    function transcriptHeader(route){
      const title=customerName(route),name=node('strong','',title),heading=node('header','task-chat-header');
      const text=node('div','task-chat-person');
      text.append(name);
      const phoneLabel=customerPhone(route);
      if(phoneLabel&&phoneLabel!==title)text.append(node('small','',phoneLabel));
      heading.append(avatar(title,'support-linked-source-avatar'),text);
      const label=headerSource(route);
      if(label)heading.append(node('span','task-chat-source-badge',label));
      return heading;
    }
    function bubble(item,attachmentRoute){
      const article=node('article','operator-message task-chat-message');
      article.dataset.direction=item.direction==='outgoing'?'outgoing':'incoming';
      const stamp=item.at||item.happened_at||item.created_at;
      const title=node('footer','task-chat-message-meta');
      const when=new Date(stamp||'');
      if(Number.isFinite(+when)){
        article.dataset.messageAt=when.toISOString();
        article.dataset.taskDay=[when.getFullYear(),when.getMonth()+1,when.getDate()].join('-');
        article.dataset.taskDayLabel=when.toLocaleDateString(window.tenantI18n?.language||undefined,{day:'numeric',month:'long'});
      }
      title.append(node('small','',item.author_name||''),node('time','',Number.isFinite(+when)?when.toLocaleTimeString(window.tenantI18n?.language||undefined,{hour:'2-digit',minute:'2-digit'}):''));
      const text=node('p','task-chat-message-body',item.body||item.message_type||'');article.append(text);
      if(attachmentRoute&&typeof item.attachment_url==='string'&&item.attachment_url.startsWith('/api/platform/crm/chat/attachment?')){
        const url=new URL(item.attachment_url,window.location.origin),query=url.searchParams;
        const messageId=query.get('message_id'),kind=({photo:'image',file:'document',ptt:'voice',voice_message:'voice'})[item.message_type]||item.message_type;
        if(['image','audio','voice','video','document'].includes(kind)&&messageId&&query.get('linked_task_id')===String(row.id)&&
            query.get('lead_id')===String(attachmentRoute.lead_id)&&query.get('channel_id')===attachmentRoute.channel_id&&
            query.get('conversation_id')===attachmentRoute.conversation_id&&query.get('expected_tenant_id')===scope.expected_tenant_id&&
            query.get('expected_user_id')===String(scope.expected_user_id)){
          const card=node('div','operator-media-card');
          Object.assign(card.dataset,{chatAttachment:messageId,attachmentLeadId:query.get('lead_id'),channelId:query.get('channel_id'),
            conversationId:query.get('conversation_id'),linkedTaskId:String(row.id),mediaKind:kind,connectMedia:String(attachmentRoute.provider==='connect'),
            mediaVersion:attachmentRoute.provider==='connect'&&(query.get('expected_media_version')||'')||''});
          const load=node('button','outline',c.attachment);load.type='button';load.dataset.mediaOpen='';
          const status=node('span','');status.dataset.mediaLoadStatus='';status.setAttribute('role','status');
          card.append(load,status);article.append(card);
        }
      }
      article.append(title);
      return article;
    }
    function transcript(readPage,selected,{route=null,attachments=false,retry,openGuard=null,allowOpen=true}={}){
      const controller=new AbortController();
      request=controller;
      const toolbar=node('div','operator-history-tools task-chat-tools');
      const log=node('div','support-case-read-history task-chat-transcript');
      log.setAttribute('role','log');
      const earlier=button(c.earlier,()=>void load(cursor));earlier.classList.add('task-history-earlier');earlier.hidden=true;
      toolbar.append(earlier);
      if(allowOpen&&route&&openFull)toolbar.append(button(c.open,()=>{if(selected())void openFull(route);}));
      const footer=node('div','task-chat-read-only',c.readOnly);footer.hidden=true;
      conversation.replaceChildren(transcriptHeader(route),toolbar,log,footer);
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
            more.append(bubble(message,attachments?route:null));
          }
          if(before)log.prepend(more);else log.append(more);
          log.querySelectorAll('.task-chat-day').forEach(divider=>divider.remove());
          let prior='';
          for(const message of log.querySelectorAll('article[data-task-day]')){
            if(message.dataset.taskDay===prior)continue;
            prior=message.dataset.taskDay;
            message.before(node('div','task-chat-day',message.dataset.taskDayLabel));
          }
          if(attachments)document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
          cursor=typeof page.next_before==='string'&&page.next_before&&page.next_before!==before?page.next_before:null;
          earlier.hidden=!cursor;
          if(!log.children.length){const empty=node('p','sub',c.empty);empty.dataset.taskDialogEmpty='';log.append(empty);}
          log.scrollTop=before?top+log.scrollHeight-height:log.scrollHeight;
          window.tenantOperator?.updateVisibleHistoryDay?.(log,toolbar);
          footer.hidden=false;setNotice();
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
      conversation.dataset.taskSourceTone=sourceTone(route);
      const retry=()=>select(entry);
      if(entry.kind==='case-history'){transcript(caseHistory,active,{retry});return;}
      if(entry.kind==='task-history'){transcript(taskHistory(route),active,{route,retry,attachments:true,allowOpen:false});return;}
      if(route.task_deal_cache_key){transcript(kommoDealCache(route),active,{route,retry,allowOpen:false});return;}
      if(route.task_deal_history_key){transcript(offlineComposedHistory(route),active,{route,retry,allowOpen:false});return;}
      if(entry.kind==='deal-history'){transcript(dealHistory(route),active,{route,retry,allowOpen:!route.offline_read_only});return;}
      if(route.offline_task_history||route.offline_composed_history){transcript(offlineComposedHistory(route),active,{route,retry,allowOpen:false});return;}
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
        if(route.task_client_history_key){
          transcript(clientHistory(route),active,{route,retry,allowOpen:false});
          return;
        }
        if(entry.taskFallback){transcript(taskHistory(route),active,{route,retry,attachments:true,allowOpen:false});return;}
        if(openFull&&!error&&route.provider==='tiktok'){
          conversation.append(button(c.open,()=>{if(active())void openFull(route);}));
          setNotice('');return;
        }
        setNotice(error&&![401,403,404,409].includes(error.status)?c.error:c.unavailable,false,error?retry:null);
      }
      try{
        // The same operator pane used in support cases. It owns all
        // permissions, composer behaviour, message loading and access revocation.
        embedded=window.tenantOperator?.mountConversation?.(conversation,route,{
          supportCase:!route.task_client_history_key,hideCompanyPanel:true,
          onAccessLost:unavailable,headerName:customerName,headerSource
        });
        session=embedded||null;
        if(!embedded){unavailable();return;}
        return Promise.resolve(embedded.open()).then(opened=>{
          if(!active()||session!==embedded)return;
          if(opened){
            setNotice();
            const input=conversation.querySelector('#chatText');
            if(entry.draft&&input&&!input.disabled&&!input.readOnly&&!input.value.trim()){
              input.value=entry.draft;entry.draft='';input.dispatchEvent(new Event('input',{bubbles:true}));return true;
            }
          }else unavailable();
        }).catch(error=>{if(session===embedded)unavailable(error);});
      }catch(error){unavailable(error);}
    }
    const direct=exactRoute(row?.related_dialog)?row.related_dialog:null;
    const directKey=direct?routeKey(direct):null;
    function render(entries,preferred=null){
      if(!alive())return;
      const found=new Map();
      const physical=route=>route&&JSON.stringify([route.provider,route.channel_id,route.conversation_id,String(route.lead_id)]);
      const exact=new Set(entries.filter(entry=>!entry.route?.task_client_history_key).map(entry=>physical(entry.route)).filter(Boolean));
      for(const entry of entries){
        if(entry.route?.task_client_history_key&&exact.has(physical(entry.route)))continue;
        if(!found.has(entry.key))found.set(entry.key,entry);
      }
      const all=[...found.values()];
      knownEntries=all;
      choices.replaceChildren();choices.hidden=!all.length&&!canSend;
      const title=node('div','support-linked-sources-header');
      title.append(node('h3','support-linked-sources-title',c.sources));
      if(canSend)title.append(compose);
      choices.append(title);
      const list=node('div','task-dialog-source-list');choices.append(list);
      for(const entry of all){
        const {route}=entry,label=customerName(route),sub=[sourceLabel(route,entry.kind!=='operator'||route?.offline_read_only===true),customerPhone(route)].filter(Boolean).join(' · ');
        const item=button('',()=>{if(item.getAttribute('aria-pressed')!=='true')select(entry);});item.className='support-linked-source';item.dataset.routeKey=entry.key;item.dataset.taskSourceTone=sourceTone(route);
        const body=node('span','support-linked-source-body');
        body.append(node('span','support-linked-source-title',label),node('span','support-linked-source-sub',sub));
        const byClient=({ru:'По клиенту',az:'Müştəriyə görə',en:'By customer'}[window.tenantI18n?.language]||'Müştəriyə görə');
        const origin=route?.task_client_history_key?byClient:route?.original||route?.case_linked||entry.kind==='case-history'?c.caseSource:entry.key===directKey?c.original:'';
        if(origin)body.append(node('span','support-linked-source-preview',origin));
        item.append(avatar(label,'support-linked-source-avatar'),body);
        item.setAttribute('aria-pressed','false');list.append(item);
      }
      if(preferred||all.length===1||all.length&&direct)return select(preferred||all[0]);
      else setNotice(all.length?c.choose:c.unavailable);
    }
    async function openComposed(route,draft=''){
      if(!canCompose()||route?.provider!=='connect'||!exactRoute(route))return false;
      const key=routeKey(route),entry={key,route,kind:'operator',draft};
      return await render([...knownEntries.filter(value=>value.key!==key),entry],entry)===true;
    }
    async function resolve(){
      if(!alive())return;
      const token=++resolveSerial;selectionSerial++;cancel();setNotice(c.loading,true);
      const controller=new AbortController();request=controller;
      const relevant=()=>alive()&&resolveSerial===token&&!controller.signal.aborted;
      const entries=[];
        const integrations=window.tenantProfileSnapshot?.integrations;
        const kommoOffline=Array.isArray(integrations)&&!integrations.some(item=>
          ['kommo','kommo_manual'].includes(item.provider)&&item.status==='connected');
      const retained=kommoOffline||Boolean(row?.offline_edit_revision||row?.offline_customer_revision||row?.offline_unlink);
      let exactSourceFailed=false;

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
        if(!entries.length&&readableDeal&&!(source==='kommo'&&retained)){
          const {result}=await get('/api/platform/ai/dialogs/for-deal',{source,deal_id:deal},controller.signal);
          if(!relevant())return;
          if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
            entries.push({key:routeKey(route),kind:route.deal_link_id?'deal-history':'operator',route});
        }
        if(source==='native'&&uuid(row?.id)&&uuid(row?.related_contact?.id||row?.contact_card_id)){
          try{
            const {result}=await get(linkedTaskUrl(),{linked_dialogues:'1'},controller.signal);
            if(!relevant())return;
            if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
              entries.push({key:routeKey(route),kind:'operator',route});
          }catch(error){
            if(!relevant())return;
            if(!entries.length&&![401,403,404,409].includes(error.status))throw error;
          }
        }
        if(source==='native'&&uuid(row?.id)&&uuid(row.related_contact?.id||row.contact_card_id)){
          try{
            const {result}=await get('/api/platform/ai/dialogs/new',{task_source:'native',task_id:row.id},controller.signal);
            if(!relevant())return;
            if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
              if(route.task_client_history_key)entries.push({key:routeKey(route),kind:'client-history',route});
          }catch(error){
            if(!relevant())return;
            if(!entries.length&&![400,401,403,404,409].includes(error.status))throw error;
          }
        }
        if(source==='kommo'&&id(row?.id)&&(uuid(row.contact_card_id)||retained)){
          try{
            const {result}=await get('/api/platform/ai/dialogs/new',{task_source:'kommo',task_id:row.id,...retained&&{client_dialogues:'1'}},controller.signal);
            if(!relevant())return;
            if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
              entries.push({key:routeKey(route),kind:'operator',route});
            phone=String(result?.compose_phone||'');
            if(canCompose())void enableCompose();
          }catch(error){
            if(!relevant())return;
            if(!entries.length&&![400,401,403,404,409].includes(error.status)){
              if(!retained)throw error;
              exactSourceFailed=true; // The separate exact-deal cache can still be readable.
            }
          }
        }
        if(source==='kommo'&&id(row?.id)&&retained){
          try{
            const {result}=await get('/api/platform/ai/dialogs/new',
              {task_source:'kommo',task_id:row.id,task_deal_cache:'1'},controller.signal);
            if(!relevant())return;
            if(Array.isArray(result?.dialogs))for(const route of result.dialogs.filter(exactRoute))
              if(route.task_deal_cache_key)entries.push({key:routeKey(route),kind:'kommo-cache',route});
          }catch(error){
            if(!relevant())return;
            if(!entries.length&&![400,401,403,404,409].includes(error.status))throw error;
          }
        }
        if(relevant()){
          const priority=entry=>entry.route?.offline_task_history&&!entry.route.task_deal_history_key?0
            :entry.route?.task_deal_cache_key?1:entry.route?.task_client_history_key?3:2;
          if(source==='kommo'&&retained)entries.sort((left,right)=>priority(left)-priority(right));
          const direct=source==='kommo'&&retained?entries.find(entry=>priority(entry)===0):null;
          const cached=entries.find(entry=>entry.route?.task_deal_cache_key);
          const exactBeforeClient=entries.some(entry=>entry.route?.task_client_history_key)
            ?entries.find(entry=>entry.route&&!entry.route.task_client_history_key):null;
          if(!entries.length&&exactSourceFailed)setNotice(c.error,false,resolve);
          else render(entries,direct||cached||exactBeforeClient);
        }
      }catch(error){
        if(!relevant())return;
        if(entries.length)render(entries);
        else if([401,403,404,409].includes(error.status))setNotice(c.unavailable);
        else setNotice(c.error,false,resolve);
      }
    }
    void resolve();
    function enableCompose(){return Promise.resolve(newChat.sourcesForTask()).then(sources=>{
      if(!canCompose()||!sources?.length)return;
      canSend=true;choices.hidden=false;
      let title=choices.querySelector('.support-linked-sources-header');
      if(!title){title=node('div','support-linked-sources-header');title.append(node('h3','support-linked-sources-title',c.sources));choices.prepend(title);}
      title.append(compose);
    }).catch(()=>{});}
    if(source==='native'&&canCompose())void enableCompose();
    return handle;
  }
  const style=node('style');
  style.textContent=`
    #taskFlowCard[data-task-dialog-active] .crm-modal-card{padding:0;overflow:hidden}
    #taskFlowCard[data-task-dialog-active] .modal-head{flex:none;padding:8px 16px}
    #taskFlowCard[data-task-dialog-active] #taskDetailTabs{flex:none;margin:0;padding-inline:12px}
    #taskFlowCard[data-task-dialog-active] #taskAlternatePanel{min-height:0;flex:1;display:flex;flex-direction:column}
    .task-dialog-notice{display:flex;align-items:center;gap:8px;min-height:40px;padding:8px 14px;flex:none}
    .task-dialog-notice:empty{display:none}
    .task-dialog-notice .task-dialog-spinner{display:inline-block;width:16px;height:16px;border:2px solid var(--line);border-top-color:var(--brand);border-radius:50%;animation:task-dialog-spin .8s linear infinite}
    @keyframes task-dialog-spin{to{transform:rotate(360deg)}}
    .task-dialog-layout{display:grid;grid-template-columns:minmax(210px,29%) minmax(0,1fr);grid-template-rows:minmax(0,1fr);min-height:0;min-width:0;flex:1}
    .task-dialog-layout:has(.task-dialog-sources[hidden]){grid-template-columns:minmax(0,1fr)}
    .task-dialog-layout .task-dialog-sources{display:flex;flex-direction:column;min-width:0;min-height:0;background:var(--app-raised,var(--paper));border-inline-end:1px solid var(--line);overflow:auto}
    .task-dialog-layout .task-dialog-sources[hidden]{display:none}
    .task-dialog-source-list{display:flex;flex-direction:column;gap:4px;padding:8px 10px;min-width:0}
    .task-dialog-layout .support-linked-source{margin:0;width:100%;text-align:start;display:grid;grid-template-columns:40px minmax(0,1fr);align-items:center;gap:12px;padding:12px;min-height:66px;background:transparent;border:1px solid transparent;border-radius:13px;box-shadow:none;color:var(--ink)}
    .task-dialog-layout .support-linked-source[aria-pressed=true]{background:color-mix(in srgb,var(--brand) 24%,var(--card));border-color:color-mix(in srgb,var(--brand) 70%,var(--line))}
    .task-dialog-layout .support-linked-source-avatar{display:grid;place-items:center;border-radius:50%;background:color-mix(in srgb,var(--brand) 13%,var(--card));color:var(--brand);font-weight:700;width:40px;height:40px}
    .task-dialog-layout .support-linked-source-body{display:grid;gap:4px;min-width:0}
    .task-dialog-layout .support-linked-source-title,.task-dialog-layout .support-linked-source-sub,.task-dialog-layout .support-linked-source-preview{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .task-dialog-layout .support-linked-source-title{font-size:14px;font-weight:700}
    .task-dialog-layout .support-linked-source-sub,.task-dialog-layout .support-linked-source-preview{color:var(--muted);font-size:12px}
    .task-dialog-layout .support-linked-sources-header{padding:8px 15px;min-height:54px;display:flex;align-items:center;justify-content:space-between;gap:6px;border-bottom:1px solid var(--line)}
    .task-dialog-layout button.task-dialog-new-message{width:44px;min-width:44px;height:44px;min-height:44px;padding:0;color:var(--brand);border:0;background:none;box-shadow:none;font-size:26px;font-weight:400}
    .task-dialog-layout button.task-dialog-new-message{margin-inline-start:auto}
    .task-dialog-layout button.task-dialog-new-message:hover{background:var(--card)}
    .task-dialog-layout .support-linked-sources-title{margin:0;font-size:15px;font-weight:700}
    .task-linked-dialog-content{display:flex;flex-direction:column;min-width:0;min-height:0;overflow:hidden;background:var(--card)}
    .task-linked-dialog-content #operatorConversationPane{width:100%;flex:1;min-height:0;min-width:0;border:0;border-radius:0}
    .task-linked-dialog-content [data-operator-back]{display:none!important}
    #taskFlowCard .task-linked-dialog-content #operatorConversationHeader:has(>[role=status]){
      min-height:42px;padding-block:4px;
    }
    #taskFlowCard .task-linked-dialog-content #operatorConversationHeader:has(>[role=status]) .operator-conversation-head-copy{
      min-width:0;background:transparent;
    }
    #taskFlowCard .task-linked-dialog-content #operatorConversationHeader:has(>[role=status]) .operator-dialog-head{
      min-height:0;gap:2px;padding-block:4px!important;background:transparent!important;border-bottom:0;
    }
    #taskFlowCard .task-linked-dialog-content #operatorConversationHeader:has(>[role=status]) .operator-dialog-head-row{min-height:20px}
    .task-linked-dialog-content .operator-composer,
    .task-linked-dialog-content .operator-composer:focus-within,
    .task-linked-dialog-content .operator-composer textarea#chatText,
    .task-linked-dialog-content .operator-composer textarea#chatText:is(:focus,:focus-visible){border-color:transparent!important;box-shadow:none!important;outline:none!important}
    .task-linked-dialog-content .operator-composer:has(textarea#chatText:focus){border-color:var(--app-accent,#1378bf)!important}
    .task-chat-header{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid var(--line)}
    .task-chat-header .support-linked-source-avatar{width:48px;height:48px;flex:none;font-size:18px}
    .task-chat-person{display:grid;gap:3px;min-width:0;overflow-wrap:anywhere;font-size:17px}
    .task-chat-person small,.task-chat-message-meta,.task-chat-read-only{font-size:12px;color:var(--muted)}
    .task-chat-tools{display:flex;flex-wrap:wrap;gap:6px;padding-inline:12px}
    .task-chat-tools:not(:has(button:not([hidden]),.operator-history-date:not([hidden]))){display:none}
    .task-chat-transcript{display:flex;flex-direction:column;gap:12px;flex:1;min-height:0;overflow:auto;padding:12px}
    .task-chat-transcript .task-chat-message{width:fit-content;max-width:85%;padding:12px 14px;border:1px solid var(--line);border-radius:14px;background:var(--app-raised,var(--paper))}
    .task-chat-transcript .task-chat-message[data-direction=outgoing]{align-self:flex-end;background:color-mix(in srgb,var(--brand) 11%,var(--card))}
    .task-chat-transcript .task-chat-message[data-direction=incoming]{align-self:flex-start}
    .task-chat-message-body{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
    .task-chat-message-meta{display:flex;justify-content:space-between;gap:12px;margin-top:10px}
    .task-chat-message-meta time{flex:none}
    .task-chat-read-only:not([hidden]){padding:12px 16px;border-top:1px solid var(--line)}
    .task-dialog-layout{
      --task-pane:color-mix(in srgb,#5c82a8 5%,var(--card));
      --task-log:color-mix(in srgb,#6a98bf 13%,var(--card));
      --task-log-dot:color-mix(in srgb,#6a98bf 24%,transparent);
      --task-active:color-mix(in srgb,#448de5 11%,var(--card));
      --task-active-edge:color-mix(in srgb,#448de5 51%,var(--line));
      --task-out:color-mix(in srgb,#448de5 19%,var(--card));
      --task-bubble-border:color-mix(in srgb,#7d9fbe 30%,var(--line));
      --task-source-accent:var(--brand);
    }
    .task-dialog-layout [data-task-source-tone=archive]{--task-source-accent:#886ed2}
    .task-dialog-layout [data-task-source-tone=whatsapp]{--task-source-accent:#349574}
    #taskFlowCard[data-task-dialog-active] .crm-modal-card,
    #taskFlowCard[data-task-dialog-active] :is(.modal-head,#taskDetailTabs){background:var(--card);background-image:none}
    .task-dialog-layout .task-dialog-sources{background:var(--task-pane)}
    .task-dialog-layout .support-linked-sources-header{min-height:47px}
    .task-dialog-layout .support-linked-source[aria-pressed=true]{
      background:var(--task-active);border-color:var(--task-active-edge);
      box-shadow:inset 3px 0 var(--brand)
    }
    .task-dialog-layout .support-linked-source-avatar{
      background:color-mix(in srgb,var(--task-source-accent) 17%,var(--card));
      color:color-mix(in srgb,var(--task-source-accent) 76%,var(--ink))
    }
    .task-dialog-layout .support-linked-source-sub::before{
      content:'';display:inline-block;width:6px;height:6px;margin-inline-end:6px;
      border-radius:50%;vertical-align:1px;background:var(--task-source-accent)
    }
    .task-dialog-layout .task-chat-header,
    .task-dialog-layout .task-linked-dialog-content #operatorConversationHeader{
      background:var(--card);background-image:none
    }
    .task-dialog-layout .task-chat-header .support-linked-source-avatar{width:39px;height:39px;font-size:16px}
    .task-chat-source-badge,.task-dialog-layout .operator-client-source{
      margin-inline-start:auto;max-width:44%;padding:5px 9px;border-radius:20px;
      color:color-mix(in srgb,var(--task-source-accent) 70%,var(--ink));
      background:color-mix(in srgb,var(--task-source-accent) 14%,var(--card));
      font-size:12px;font-weight:650;white-space:normal;overflow-wrap:anywhere
    }
    .task-dialog-layout :is(.task-chat-transcript,#chatRows.operator-chat-history){
      background-color:var(--task-log);
      background-image:radial-gradient(circle at 2px 2px,var(--task-log-dot) 1px,transparent 1.2px);
      background-size:20px 20px;
    }
    .task-chat-day{
      align-self:center;border:1px solid var(--line);border-radius:16px;padding:3px 9px;
      background:var(--card);color:var(--muted);font-size:11px
    }
    .task-dialog-layout :is(.task-chat-transcript,#chatRows) .operator-message[data-direction=incoming]{
      background:var(--card);border-color:var(--task-bubble-border);
      border-radius:13px 13px 13px 4px
    }
    .task-dialog-layout :is(.task-chat-transcript,#chatRows) .operator-message[data-direction=outgoing]{
      background:var(--task-out);border-color:var(--task-bubble-border);
      border-radius:13px 13px 4px 13px
    }
    .task-chat-read-only:not([hidden]){background:var(--task-pane)}
    @media(max-width:700px){
      .task-dialog-layout{display:flex;flex-direction:column}
      .task-dialog-layout .task-dialog-sources{flex:none;overflow:hidden;border-inline-end:0;border-bottom:1px solid var(--line)}
      .task-dialog-layout .support-linked-sources-header{padding:6px 12px}
      .task-dialog-source-list{flex-direction:row;overflow:auto;padding:5px 8px}
      .task-dialog-layout .support-linked-source{width:auto;flex:0 0 auto;max-width:min(220px,70vw);min-height:50px;padding:6px 8px;grid-template-columns:32px minmax(0,1fr)}
      .task-dialog-source-list .support-linked-source-avatar{width:32px;height:32px}
      .task-linked-dialog-content{flex:1}
      .task-chat-transcript .task-chat-message{max-width:92%}
    }
  `;
  document.head.append(style);
  window.tenantTaskDialogTab={mount};
})();

