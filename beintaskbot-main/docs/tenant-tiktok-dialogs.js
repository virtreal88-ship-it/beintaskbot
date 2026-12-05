/* Owner-scoped TikTok source in the operator's list and conversation pane. */
(() => {
  const byId = id => document.getElementById(id);
  const endpoint = '/api/platform/integrations/tiktok/dialogs';
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  async function api(member, params, data, signal, keepalive = false) {
    const query = new URLSearchParams({...params, expected_tenant_id:member.tenant_id, expected_user_id:member.telegram_id});
    const cache=!data&&params.inbox==='1'&&(params.snapshot==='1'||params.comments==='1'&&!params.request||params.thread&&params.limit&&!params.after&&!params.check_earlier)
      ?window.tenantDialogOnlineCache:null;
    const key=JSON.stringify(['tiktok',context?.source,query.toString()]);
    const hit=cache&&(cache.peek('page',key,member.tenant_id,member.telegram_id)||await cache.lookup('page',key,member.tenant_id,member.telegram_id));
    const request=tag=>fetch(endpoint+'?'+query,{method:data?'POST':'GET',cache:'no-store',credentials:'same-origin',signal,keepalive,
      headers:data?{'Content-Type':'application/json'}:tag?{'If-None-Match':tag}:{},...(data?{body:JSON.stringify(data)}:{})});
    let response=await request(hit?.meta?.proof);
    if(response.status===304){
      const stored=response.headers.get('ETag')===hit?.meta?.proof&&await cache.read(hit);
      if(stored)return stored;
      response=await request();
    }
    if(!response.ok){
      const issue=await response.json().catch(()=>null);
      throw Object.assign(Error('TikTok · '+response.status),{status:response.status,code:issue?.error});
    }
    const payload=await response.json(),tag=hit&&response.headers.get('ETag');
    if(tag&&!signal?.aborted)void cache.write(hit,tag,structuredClone(payload),new Blob([JSON.stringify(payload)]).size);
    return payload;
  }
  let context, chat, timer, loading=false;
  const host = node('div');
  host.dataset.tiktokDialogs='';
  const style=node('style',`
    #operatorRows:has([data-tiktok-dialogs] button)>.operator-conversation-placeholder{display:none}
    #operatorRows:has([data-tiktok-dialogs] .operator-row){display:flex;flex-direction:column}
    #operatorRows:has([data-tiktok-dialogs] .operator-row)>.operator-row,[data-tiktok-dialogs]>.operator-row{flex:none}
    [data-tiktok-dialogs]{display:contents}
    [data-tiktok-chat] [data-tiktok-pending]{display:contents}
    [data-tiktok-chat] .operator-message:has([data-tiktok-command]) [data-tiktok-native-status]{display:none}
    [data-tiktok-chat] .operator-composer .operator-accept-action{margin:0}


    [data-tiktok-chat] .operator-error:empty,[data-tiktok-chat] [data-tiktok-entry]:empty{display:none}
    [data-tiktok-new-marker]{text-align:center;color:var(--brand);font-size:.82rem}
  `);
  document.head.append(style);
  const statuses = {posting:'Отправляется', queued:'В очереди', sending:'Отправляется',
    submitted:'Отправка не подтверждена TikTok', accepted:'Принято TikTok', unknown:'Результат неизвестен',
    cancelled:'Не отправлено', missing:'Команда не зарегистрирована'};
  const otherStatuses={
    az:{posting:'Göndərilir',queued:'Növbədə',sending:'Göndərilir',submitted:'Göndərmə TikTok tərəfindən təsdiqlənməyib',accepted:'TikTok qəbul edib',unknown:'Nəticə naməlumdur',cancelled:'Göndərilmədi',missing:'Sorğu qeydə alınmayıb'},
    en:{posting:'Sending',queued:'Queued',sending:'Sending',submitted:'Send not confirmed by TikTok',accepted:'Accepted by TikTok',unknown:'Outcome unknown',cancelled:'Not sent',missing:'Request not registered'}
  };
  const sendStages={
    ru:{session:'Сессия шлюза',owner:'Проверка аккаунта',history:'Загрузка переписки',assignment:'Назначение диалога',composer:'Поле отправки TikTok',access:'Проверка прав сотрудника',target:'Проверка получателя'},
    az:{session:'Şlüz sessiyası',owner:'Hesabın yoxlanması',history:'Yazışmanın yüklənməsi',assignment:'Dialoqun təyinatı',composer:'TikTok mesaj sahəsi',access:'Əməkdaşın icazəsi',target:'Alıcının yoxlanması'},
    en:{session:'Gateway session',owner:'Account verification',history:'Conversation history',assignment:'Conversation assignment',composer:'TikTok composer',access:'Staff permission check',target:'Recipient check'}
  };
  const statusText=key=>(otherStatuses[window.tenantI18n?.language]||statuses)[key]||statuses.unknown;
  const sendObservations={
    ru:{bubble_without_receipt:'В веб-чате появилась предварительная копия',send_failed:'TikTok показал ошибку отправки',privacy:'TikTok показал ограничение приватности',verification:'TikTok запросил проверку',network:'TikTok показал ошибку соединения'},
    az:{bubble_without_receipt:'Veb çatda mesajın ilkin surəti göründü',send_failed:'TikTok göndərmə xətası göstərdi',privacy:'TikTok məxfilik məhdudiyyəti göstərdi',verification:'TikTok təsdiqləmə tələb etdi',network:'TikTok bağlantı xətası göstərdi'},
    en:{bubble_without_receipt:'A provisional copy appeared in the web inbox',send_failed:'TikTok showed a send error',privacy:'TikTok showed a privacy restriction',verification:'TikTok requested verification',network:'TikTok showed a connection error'}
  };
  const transportCopy={
    ru:{login_required:'Чтобы отправлять сообщения, откройте подключение TikTok в разделе «Интеграции». Оставьте его открытым до сообщения «Аккаунт подключён».',transport_unavailable:'Отправка в TikTok временно недоступна.'},
    az:{login_required:'Mesaj göndərmək üçün «İnteqrasiyalar» bölməsində TikTok bağlantısını açın. Hesabın qoşulduğu təsdiqlənənədək bu pəncərəni açıq saxlayın.',transport_unavailable:'TikTok-a göndərmək müvəqqəti mümkün deyil.'},
    en:{login_required:'Open the TikTok connection in Integrations. Keep it open until the account is confirmed as connected.',transport_unavailable:'Sending to TikTok is temporarily unavailable.'}
  };
  const transportNotice=reason=>(transportCopy[window.tenantI18n?.language]||transportCopy.ru)[reason]||'';
  const chatCopy={
    ru:{back:'Назад к диалогам',new:'Новые сообщения',unread:'непрочитанных',write:'Сообщение клиенту',send:'Отправить',company:'Компания',retry:'Повторить'},
    az:{back:'Dialoqlara qayıt',new:'Yeni mesajlar',unread:'oxunmamış',write:'Müştəriyə mesaj',send:'Göndər',company:'Şirkət',retry:'Yenidən cəhd et'},
    en:{back:'Back to dialogues',new:'New messages',unread:'unread',write:'Message to customer',send:'Send',company:'Company',retry:'Retry'}
  };
  const workCopy = {
    ru:{idle:'',waiting:'Ожидает',accepted:'В работе',closed:'Завершён',dismissed:'Не требует ответа',accept:'Принять диалог',start:'Начать диалог',close:'Завершить диалог',dismiss:'Не требует ответа',changed:'Состояние диалога изменилось. Обновите историю.'},
    az:{idle:'',waiting:'Gözləyir',accepted:'İşdədir',closed:'Tamamlanıb',dismissed:'Cavab tələb etmir',accept:'Dialoqu qəbul et',start:'Dialoqa başla',close:'Tamamla',dismiss:'Cavab tələb etmir',changed:'Dialoqun vəziyyəti dəyişdi. Tarixçəni yeniləyin.'},
    en:{idle:'',waiting:'Waiting',accepted:'In progress',closed:'Completed',dismissed:'No reply needed',accept:'Accept dialogue',start:'Start dialogue',close:'Complete',dismiss:'No reply needed',changed:'Conversation changed. Refresh its history.'}
  };
  const words=()=>workCopy[window.tenantI18n?.language]||workCopy.ru;
  const labels=()=>chatCopy[window.tenantI18n?.language]||chatCopy.ru;
  const chatApi=(ctx,params,data,signal)=>api(ctx.member,ctx.source?{...params,inbox:'1'}:params,data,signal);
  function visibleRow(row) {
    if(![row.title,row.thread,row.confirmed_phone,row.shared_phone,row.dialog_company_name].filter(Boolean).join(' ').toLowerCase().includes(context.search))return false;
    if(!context.source)return true;
    const completed=['closed','dismissed'].includes(row.state);
    return (!context.own || row.operator===String(context.member.telegram_id)) &&
      (context.queue==='completed'?completed:context.queue==='active'?!completed:true);
  }
  function workControls(view,row,readOnly) {
    if(!context?.source)return;
    if(view.workState?.revision>row.revision)return;
    const key=JSON.stringify([row.revision,row.state,row.operator,row.employee_name,readOnly,!!view.transitioning]);
    if(view.workKey===key)return;
    view.workKey=key;
    view.workState=row;
    view.readOnlyWork=readOnly===true;view.updateAgentAssignment?.();
    view.lifecycle.textContent=words()[row.state]||'';
    if(view.handlerName)view.handlerName.textContent=row.employee_name||((row.operator===String(context.member.telegram_id)&&context.member.display_name)||'');
    view.entry.replaceChildren();view.work.replaceChildren();
    const actions=readOnly?[]:row.state==='accepted'?
      (row.operator===String(context.member.telegram_id)?['transfer','close']:[]):['idle','waiting'].includes(row.state)?['accept','dismiss']:['start'];
    for(const action of actions) {
      const entry=action==='accept'||action==='start';
      const button=node('button',words()[action],entry?'primary':'outline'); button.type='button';
      button.dataset.tiktokWork=action;
      if(action==='transfer')button.textContent=({ru:'Передать',az:'Ötür',en:'Transfer'})[window.tenantI18n?.language]||'Передать';
      window.tenantOperator.decorateLifecycleAction(button,action);
      button.disabled=!!view.transitioning;
      button.onclick=async()=>{
        if(view.transitioning||chat!==view)return;
        let target;
        if(action==='transfer'){
          const select=view.work.querySelector('select');
          if(!select){
            button.disabled=true;
            try{
              const result=await chatApi(context,{transfer_targets:'1'},null,view.abort.signal);
              if(!view.isCurrent()||!button.isConnected)return;
              const choices=node('select');
              const prompt=node('option',({ru:'Выберите сотрудника',az:'Əməkdaş seçin',en:'Select employee'})[window.tenantI18n?.language]||'Выберите сотрудника');
              prompt.value='';choices.append(prompt);
              for(const person of result.targets){const option=node('option',person.name);option.value=person.id;choices.append(option);}
              choices.setAttribute('aria-label',prompt.textContent);button.before(choices);choices.focus();
            }catch(e){if(view.isCurrent())view.error.textContent=e.message;}
            finally{button.disabled=false;}
            return;
          }
          if(!select.value)return;
          target=select.value;
        }
        view.transitioning=true;workControls(view,row,readOnly);
        try {
          const value=await chatApi(context,{work:'1'},{thread:view.id,action,revision:row.revision,...(target?{target}:{})},view.abort.signal);
          if(chat===view){
            if(action==='close'||action==='dismiss')updateComposer(view,false);
            else if(action==='transfer')updateComposer(view,false);
            else if(view.canReplyKnown)updateComposer(view,view.canReplyKnown&&!readOnly);
            workControls(view,value,readOnly);
            const item=context.rows.find(item=>item.thread===view.id);
            if(item)Object.assign(item,value,{can_reply:view.allowed});
            draw();
          }
        }catch(e){if(chat===view)view.error.textContent=e.status===409?words().changed:e.message;}
        finally{view.transitioning=false;if(chat===view){workControls(view,view.workState,readOnly);void poll();}}
      };
      (entry?view.entry:view.work).append(button);
    }
  }
  function close() {
    if (chat) {
      if(chat.companyHost?.querySelector('[data-operator-dialog-company]'))window.tenantDialogueCompany?.clear();
      window.tenantContactsDirectory?.closeInline(chat.isCurrent);
      clearTimeout(chat.historyTimer);chat.readAccess?.close();chat.emoji?.dispose();chat.records?.abort();
      chat.panel?.remove();chat.abort.abort();
    }
    chat = null;
  }
  function reset() {
    clearTimeout(timer);
    context?.abort.abort();
    const opened = !!chat;
    context=null; loading=false; close(); host.replaceChildren(); host.remove();
    document.dispatchEvent(new Event('tenant-tiktok-comments-change'));
    if (opened) window.tenantOperator?.closeDialog(false,true,true);
  }
  function avatar(row){
    const holder=node('span',row.title?.slice(0,1)||'TT','operator-row-avatar');
    if(row.avatar_version&&context.source){
      const img=node('img','','operator-row-avatar-image');img.alt='';img.loading='lazy';
      img.src=endpoint+'?'+new URLSearchParams({inbox:'1',avatar:row.thread,expected_tenant_id:context.member.tenant_id,expected_user_id:context.member.telegram_id});
      img.onerror=()=>img.remove();holder.append(img);
    }
    return holder;
  }
  function draw() {
    if (!context) return;
    const stamp=JSON.stringify([context.rows,[...context.companyNames],context.error,context.search,context.own,context.queue,chat?.id,window.tenantI18n?.language]);
    const nativeFirst=host.parentElement?.querySelector('[data-open-operator]');
    if(context.drawStamp===stamp&&nativeFirst===context.nativeFirst)return;
    context.drawStamp=stamp;context.nativeFirst=nativeFirst;
    const existing=new Map([...host.querySelectorAll('[data-thread-key]')].map(el=>[el.dataset.threadKey,el]));
    const rows=context.rows.filter(visibleRow);
    for (const row of rows) {
      const key=JSON.stringify(['tiktok',context.source,row.thread]);
      const version=JSON.stringify([row,context.companyNames.get(row.thread),chat?.id===row.thread,window.tenantI18n?.language]);
      const previous=existing.get(key);
      existing.delete(key);
      if(previous?.dataset.rowVersion===version)continue;
      const button=node('button','','operator-row');
      button.dataset.threadKey=key;button.dataset.rowVersion=version;
      button.type='button'; button.setAttribute('role','option');
      button.setAttribute('aria-selected',String(chat?.id===row.thread));
      button.dataset.unread=String((row.unread||0)>0);
      const name=row.title||row.thread;
      const stamp=row.last_message_at?new Date(row.last_message_at*1000).toISOString():'';
      button.dataset.listMessageAt=stamp;
      const route={lifecycle_enabled:!!context.source,lifecycle:{state:row.state}};
      button.innerHTML=window.tenantOperator.dialogRowContent({
        name, identityText:[row.manual_phone||row.confirmed_phone||row.shared_phone,'TikTok'].filter(Boolean).join(' · '),
        timeText:stamp?window.tenantOperator.formatDialogListTime(stamp):'',avatar:avatar(row).innerHTML,
        lifecycle:window.tenantOperator.cardLifecycleBadge(route),unread:row.unread||0,
        companyName:context.companyNames.get(row.thread)||row.dialog_company_name,preview:row.preview
      });
      button.onclick=()=>open(row); if(previous)previous.replaceWith(button);else host.append(button);
    }
    existing.forEach(el=>el.remove());
    const parent=host.parentElement;
    if(parent){
      const combined=[...parent.querySelectorAll('button.operator-row')];
      const newest=el=>Date.parse(el.dataset.listMessageAt)||0;
      combined.sort((a,b)=>newest(b)-newest(a)||(a.dataset.threadKey||'').localeCompare(b.dataset.threadKey||'')).forEach((el,index)=>{el.style.order=index;});
    }
    host.querySelector('[data-list-error]')?.remove();
    if(context.error){const hint=node('small',context.error);hint.dataset.listError='';host.append(hint);}
  }
  function updateUnreadCount(){
    window.tenantOperator?.setTikTokUnread?.((context?.rows.reduce((total,row)=>total+(row.unread||0),0)||0)+(context?.commentSummary?.unread||0));
  }
  const atBottom=log=>log.scrollTop+log.clientHeight>=log.scrollHeight-20;
  async function markVisibleRead(view) {
    if(!view.isCurrent()||view.reading||document.hidden||!document.hasFocus()||!atBottom(view.log))return;
    const last=view.messages.findLast(row=>row.new_incoming&&row.sequence>view.readThrough);
    if(!last)return;
    const bubble=view.log.querySelector('[data-message-id="'+CSS.escape(last.message)+'"]');
    const rect=bubble?.getBoundingClientRect(),viewport=view.log.getBoundingClientRect();
    if(!rect||rect.bottom<=viewport.top||rect.top>=viewport.bottom)return;
    view.reading=true;
    try {
      const result=await chatApi(context,{read:'1'},{thread:view.id,message:last.message},view.abort.signal);
      if(!view.isCurrent())return;
      view.readThrough=Math.max(view.readThrough,result.through);
      const row=context.rows.find(item=>item.thread===view.id);
      if(row?.last_incoming_id===last.message){
        row.unread=0;row.last_incoming_id=null;
        draw();updateUnreadCount();
      }
    }catch{}finally{view.reading=false;}
  }
  function viewQuote(id){
    chat?.log.querySelector('[data-message-id="'+CSS.escape(id)+'"]')?.scrollIntoView({block:'center'});
  }
  function renderMessage(row) {
    const message={id:row.message,provider_message_id:row.message,external_id:row.message,
      author_name:row.employee_name||'@'+row.sender,author_type:row.outgoing?'operator':'customer',message_type:'text',
      direction:row.outgoing?'outgoing':'incoming',body:row.media_kind==='unsupported'?(
        {ru:'Вложение доступно только в приложении TikTok',az:'Qoşma yalnız TikTok tətbiqində açılır',en:'Attachment available in the TikTok app only'}[window.tenantI18n?.language]||'Вложение доступно только в приложении TikTok'):row.body,
      happened_at:row.sent_at?new Date(row.sent_at*1000).toISOString():null};
    const template=document.createElement('template');
    template.innerHTML=window.tenantOperator.messageMarkup([message],{provider:'tiktok',channel_id:context.source,conversation_id:chat.id},{readOnly:true});
    const bubble=template.content.firstElementChild;
    bubble.dataset.messageId=row.message;
    bubble.dataset.direction=row.outgoing?'outgoing':'incoming';
    if(row.quote){
      const quoted=node(row.quoted_id?'button':'blockquote',row.quote,'operator-quote');
      if(row.quoted_id){quoted.type='button';quoted.onclick=()=>viewQuote(row.quoted_id);}
      bubble.prepend(quoted);
    }
    if(row.media_kind && row.media_kind!=='unsupported'){
      const box=node('div','','operator-media-card');
      const source=node('span',({audio:'🎙',image:'▧',video:'▶',share:'TikTok'})[row.media_kind]);
      box.append(source);
      if(row.share_url){
        const link=node('a','TikTok');link.href=row.share_url;link.target='_blank';link.rel='noopener noreferrer';box.append(link);
      }else if(row.media_ready&&context.source){
        const type=row.media_kind==='image'?'img':row.media_kind;
        const player=node(type);player.controls=true;
        if(type==='img')player.loading='lazy';else player.preload='metadata';
        if(type==='audio')player.className='operator-native-audio';
        player.style.maxWidth='100%';
        const params=new URLSearchParams({inbox:'1',thread:chat.id,media:row.message,expected_tenant_id:context.member.tenant_id,expected_user_id:context.member.telegram_id});
        player.src=endpoint+'?'+params;box.replaceChildren(player);
      }else{
        box.append(node('small',({ru:'Файл пока не загружен',az:'Fayl hələ yüklənməyib',en:'File is not loaded yet'})[window.tenantI18n?.language]||'Файл пока не загружен'));
      }
      bubble.querySelector('footer')?.before(box);
    }
    if(row.outgoing){
      const status=node('small',statusText('accepted'));
      status.dataset.tiktokNativeStatus='';
      bubble.querySelector('[data-message-footer-actions]')?.append(status);
    }
    return bubble;
  }
  async function refreshHistory(view, older=false) {
    if (view.busy) return;
    view.busy=true;
    try {
      const access=view.readAccess;
      const params={thread:view.id,limit:access&&!older&&!view.messages.length?'10':'50'};
      if(access)params.read_scope='1';
      if (older) params.before=view.messages[0].sequence;
      if (older && view.awaitingEarlier)params.check_earlier='1';
      const pendingMedia=view.messages.slice(-50).some(row=>row.media_kind&&!['share','unsupported'].includes(row.media_kind)&&!row.media_ready);
      const checkMedia=pendingMedia&&Date.now()-(view.lastMediaCheck||0)>15000;
      if(checkMedia)view.lastMediaCheck=Date.now();
      if (!older && view.messages.length && !checkMedia) params.after=view.messages.at(-1).sequence;
      const result=await chatApi(context,params,null,view.abort.signal);
      if (view!==chat || access!==view.readAccess) return;
      if(access){
        if(!result.independent_read_scope || await access.ready()!=='allowed' || view!==chat
            || access!==view.readAccess || !access.allows(result.independent_read_scope))return;
        const revision=access.routeRevision();
        if(view.expectedSource&&revision!==view.expectedSource){window.tenantOperator.closeDialog(false,true);return;}
        view.verifiedSource=revision;
      }
      if(Array.isArray(result.commands)){
        const existing=new Map(view.commands.map(c=>[c.id,c]));
        for(const saved of result.commands){
          const local=existing.get(saved.id);
          if(!local)existing.set(saved.id,{...saved,checkedAt:Date.now()});
          else if(!local.posting && local.status!=='accepted')Object.assign(local,saved);
        }
        view.commands=[...existing.values()].sort((a,b)=>(a.queuedAt||0)-(b.queuedAt||0));
      }
      if(result.work){
        workControls(view,result.work,result.read_only);
        if(result.work.revision===view.workState.revision){
          if(result.send_unavailable_reason)context.sendBlocked=result.send_unavailable_reason;
          view.canReplyKnown=result.can_reply===true;
          view.freshSendAllowed=result.can_reply===true;
          updateComposer(view,result.can_reply===true);
        }
      }
      view.readThrough=Math.max(view.readThrough,result.read_through||0);
      const latest=result.messages;
      if (older || !view.historyLoaded) view.earlier.hidden=latest.length<Number(params.limit) && !result.earlier_available;
      view.historyLoaded=true;view.trainingReadOnly=result.read_only===true;view.updateTraining?.();view.updateAgentAssignment?.();
      if(older)view.awaitingEarlier=result.earlier_pending===true;
      const seen=new Set(view.messages.map(row=>row.message));
      for(const row of latest){
        if(!seen.has(row.message))continue;
        const prior=view.messages.find(item=>item.message===row.message);
        if((row.media_ready&&!prior.media_ready)||(row.media_kind&&row.media_kind!==prior.media_kind)){
          Object.assign(prior,row);
          view.log.querySelector('[data-message-id="'+CSS.escape(row.message)+'"]')?.replaceWith(renderMessage(row));
        }
      }
      const fresh=latest.filter(row=>!seen.has(row.message));
      const previousSequence=view.messages.reduce((max,row)=>Math.max(max,Number(row.sequence)||0),0);
      if(!older&&fresh.some(row=>!row.outgoing&&Number(row.sequence)>previousSequence))window.tenantAITools?.dialogChanged(view.aiPreview);
      const newIncoming=older?[]:fresh.filter(row=>row.new_incoming&&row.sequence>view.readThrough);
      if(newIncoming.length&&view.marker&&view.markerThrough<=view.readThrough){
        view.marker.remove();view.marker=null;
      }
      if(newIncoming.length)view.markerThrough=newIncoming.at(-1).sequence;
      const fragment=document.createDocumentFragment();
      for (const row of fresh) {
        const bubble=renderMessage(row);
        if(row===newIncoming[0]&&!view.marker){
          view.marker=node('div',labels().new);
          view.marker.dataset.tiktokNewMarker='';view.marker.setAttribute('role','status');
          fragment.append(view.marker);
        }
        fragment.append(bubble);
      }
      const log=view.log, height=log.scrollHeight;
      // Restored commands may already fill the viewport before the first page of history arrives.
      const follow=!view.messages.length||atBottom(log);
      if (older) { view.messages.unshift(...fresh);log.prepend(fragment); }
      else {
        view.messages.push(...fresh);log.insertBefore(fragment,view.pendingHost);
        if(!follow&&newIncoming.length)view.jump.hidden=false;
      }
      const savedEvents=Array.isArray(result.operator_events)?result.operator_events:view.operatorEvents;
      const aiActivity=Array.isArray(result.ai_activity_events)?result.ai_activity_events:view.aiActivity;
      const eventKey=JSON.stringify([savedEvents||[],aiActivity||[]]);
      if(fresh.length||eventKey!==view.operatorEventKey){
        view.operatorEvents=savedEvents;view.operatorEventKey=eventKey;view.aiActivity=aiActivity;
        const messages=view.messages.map(row=>({id:row.message,happened_at:row.sent_at?new Date(row.sent_at*1000).toISOString():null}));
        window.tenantOperator.placeOperatorEvents(log,{messages,operator_events:savedEvents,ai_activity_events:aiActivity,showOperatorEventActors:true});
      }
      reconcileCommands(view);
      if(!older)view.offerReview?.();
      if(older)log.scrollTop+=log.scrollHeight-height;
      else{
        if(follow)log.scrollTop=log.scrollHeight;
        if(!view.restoringWork)void markVisibleRead(view);
      }
      if(access&&!older&&access.allows(result.independent_read_scope))
        void access.save({independent_read_scope:result.independent_read_scope,messages:view.messages.slice(-10)});
      view.lastHistoryRevision=result.work?.revision;
      view.error.textContent='';
      if(older && view.awaitingEarlier)view.error.textContent='Запрошена более ранняя история TikTok.';
      else if(older && !latest.length && result.earlier_available)view.error.textContent='Более ранняя история пока недоступна.';
    } catch(e) { if(view===chat){
        if([401,403,404].includes(e.status)){window.tenantOperator.closeDialog(false,true);return;}
        view.error.textContent='Не удалось загрузить историю TikTok. '+e.message;
      } }
    finally {
      view.busy=false;
      if(!older&&view.restoringWork&&!view.restoreRunning&&view.historyLoaded&&
          view.readAccess?.routeRevision()===view.expectedSource)void restoreMobilePosition(view,view.restoringWork);
      else if(!older&&view.isCurrent())mobileWorkChanged();
    }
  }
  function pendingKey(view) {
    return JSON.stringify(['tiktok-command',context.member.tenant_id,context.member.telegram_id,view.id]);
  }
  function saveCommands(view){
    if(view.restoringWork&&view.expectedSource)return;
    if(!view.isCurrent())return;
    try{sessionStorage.setItem(pendingKey(view),JSON.stringify(view.commands.slice(-40).map(({posting,...command})=>command)));}catch{}
  }
  function updateComposer(view,allowed){
    allowed=!!allowed&&!context?.sendBlocked&&(!view.restoringWork||view.freshSendAllowed===true);
    if(view.connectionNotice){
      const text=transportNotice(context?.sendBlocked);
      if(view.connectionNotice.textContent!==text)view.connectionNotice.textContent=text;
      if(view.connectionNotice.hidden!==!text)view.connectionNotice.hidden=!text;
    }
    const setDisabled=(el,value)=>{if(el&&el.disabled!==value)el.disabled=value;};
    if(view.emoji&&view.emojiDisabled!==!allowed){
      view.emojiDisabled=!allowed;view.emoji.setDisabled(!allowed);
    }
    view.allowed=allowed;
    setDisabled(view.phoneButton,!allowed);
    setDisabled(view.input,!allowed);
    setDisabled(view.attachButton,!allowed||!!view.input.value.trim());
    setDisabled(view.send,!allowed||(!view.input.value.trim()&&!view.attachment));
    setDisabled(view.ai,!allowed||!view.aiCapability?.available||!!view.aiBusy);
  }
  function reconcileCommands(view){
    const known=new Set(view.messages.map(row=>row.message));
    view.receipts??=new Set();
    for(const command of view.commands)if(command.receipt)view.receipts.add(command.receipt);
    const displayed=new Set(view.receipts);
    view.commands=view.commands.filter(command=>!command.receipt||!known.has(command.receipt));
    saveCommands(view);
    const previous=new Map([...view.log.querySelectorAll('[data-tiktok-command]')].map(el=>[el.dataset.tiktokCommand,el]));
    const byId=new Map(view.messages.map(row=>[row.message,row]));
    const anchors=[...view.log.children].filter(el=>el.dataset.messageId||el.dataset.operatorTimelineEvent).map(el=>{
      const row=byId.get(el.dataset.messageId);
      return {el,sequence:row?.sequence,at:row?.sent_at?row.sent_at*1000:Date.parse(el.querySelector(':scope > time')?.dateTime)};
    });
    const matches=(row,command)=>!command.receipt&&!command.isFile&&!row.media_kind&&command.status!=='cancelled'&&row.outgoing&&row.body===command.text&&
      !displayed.has(row.message)&&(command.after!=null?row.sequence>command.after:
        row.sent_at&&command.queuedAt&&row.sent_at*1000>=command.queuedAt-1000);
    const pendingGroups=new Map();
    for(const command of view.commands){
      // A single plausible echo can host the pending status. Ambiguous copies keep their own rows.
      const candidates=view.messages.filter(row=>matches(row,command));
      const echo=candidates.length===1&&!view.commands.some(other=>other!==command&&matches(candidates[0],other))?candidates[0]:null;
      if(echo)displayed.add(echo.message);
      const queuedAt=command.queuedAt||command.lastSubmittedAt;
      const anchor=anchors.find(item=>Number.isFinite(queuedAt)&&Number.isFinite(item.at)
        ?item.at>queuedAt:command.after!=null&&item.sequence>command.after)?.el;
      const before=anchor?.previousElementSibling===view.marker&&view.marker?view.marker:anchor||view.pendingHost;
      const destination=echo&&view.log.querySelector('[data-message-id="'+CSS.escape(echo.message)+'"]');
      const signature=JSON.stringify([command.status,command.text,command.failureStage,command.rejectedReason,command.observation,view.retryFile?.id===command.id,echo?.message,queuedAt,view.allowed,window.tenantI18n?.language]);
      let bubble=previous.get(command.id);
      previous.delete(command.id);
      if(!destination&&!pendingGroups.has(before))pendingGroups.set(before,[]);
      if(bubble?.dataset.commandVersion===signature){
        if(destination){if(bubble.parentElement!==destination)destination.append(bubble);}
        else pendingGroups.get(before).push(bubble);
        continue;
      }
      bubble?.remove();
      bubble=node(destination?'div':'article');
      bubble.dataset.tiktokCommand=command.id;
      bubble.dataset.commandVersion=signature;
      if(!destination){
        bubble.className='operator-message';
        bubble.dataset.direction='outgoing';
        if(queuedAt&&Number.isFinite(new Date(queuedAt).getTime()))bubble.dataset.messageAt=new Date(queuedAt).toISOString();
        bubble.append(node('div',command.text,'operator-message-body'));
      }
      const stage=command.status==='cancelled'&&(sendStages[window.tenantI18n?.language]||sendStages.ru)[command.failureStage];
      const refused=transportNotice(command.rejectedReason);
      const observed=['submitted','unknown'].includes(command.status)&&
        (sendObservations[window.tenantI18n?.language]||sendObservations.ru)[command.observation];
      const meta=node('small',[statusText(command.status),refused||stage||observed].filter(Boolean).join(' · '),'operator-message-meta');
      meta.setAttribute('role','status');
      bubble.append(meta);
      if(command.status==='missing'&&view.allowed&&(!command.isFile||view.retryFile?.id===command.id)){
        const retry=node('button',labels().retry,'outline');retry.type='button';
        retry.onclick=()=>queueCommand(view,command,command.isFile?view.retryFile?.file:null);
        bubble.append(retry);
      }
      if(command.status==='missing'&&command.isFile&&view.retryFile?.id!==command.id){
        bubble.append(node('small',({ru:'Для новой попытки прикрепите файл заново.',az:'Yenidən cəhd etmək üçün faylı təkrar əlavə edin.',en:'Attach the file again for a new attempt.'})[window.tenantI18n?.language]||'Attach the file again.'));
      }
      if(destination)destination.append(bubble);else pendingGroups.get(before).push(bubble);
    }
    previous.forEach(el=>el.remove());
    for(const [anchor,group] of pendingGroups){
      let before=anchor;
      for(const bubble of group.reverse()){
        let next=bubble.nextElementSibling;
        while(next?.hasAttribute('data-message-day'))next=next.nextElementSibling;
        if(next!==before)before.before(bubble);
        before=bubble;
      }
    }
    window.tenantOperator.syncMessageDays(view.log);
  }
  async function receipt(view) {
    if(context?.sendBlocked)return;
    const head=view.messages.at(-1)?.message;
    const checks=view.commands.filter(c=>!c.posting&&!['accepted','cancelled','missing'].includes(c.status)
      && (!['submitted','unknown'].includes(c.status)||!c.observedHead||c.observedHead!==head||Date.now()-c.queuedAt<60000||Date.now()-c.checkedAt>300000)
      && (!c.checkedAt||Date.now()-c.checkedAt>(['unknown','submitted'].includes(c.status)?15000:2000)));
    checks.sort((a,b)=>(a.checkedAt||0)-(b.checkedAt||0));
    await Promise.all(checks.slice(0,4).map(async command=>{
      if(!view.isCurrent())return;
      command.checkedAt=Date.now();
      try {
        const result=await chatApi(context,{request:command.id},null,view.abort.signal);
        if(command.posting)return;
        command.status=result.status;
        command.observedHead=head;
        command.receipt=result.receipt;
        command.failureStage=result.failure_stage;
        command.observation=result.observation;
      }catch(e){
        if(e.status===404&&e.code==='command_not_found'&&!command.posting)command.status='missing';
      }
    }));
    if(view.isCurrent()&&checks.length)reconcileCommands(view);
  }
  function queueCommand(view,command,file=null) {
    if(!view.isCurrent()||!view.allowed||command.posting||(command.isFile&&!file))return;
    command.status='posting';command.posting=true;delete command.rejectedReason;delete command.observedHead;
    reconcileCommands(view);
    const ctx=context;
    view.submissions=view.submissions.then(async()=>{
      try {
        // The command already belongs to this workspace, even if the operator
        // navigated away. Its server authorization is still checked at enqueue.
        if(ctx!==context||ctx.abort.signal.aborted)return;
        const data={thread:view.id,request:command.id,text:command.text};
        if(file){
          const reader=new FileReader();
          const encoded=await new Promise((resolve,reject)=>{reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});
          data.attachment={mime:file.type,data:encoded};
        }
        const result=await chatApi(ctx,file?{upload:'1'}:{},data,ctx.abort.signal);
        command.status=result.status;
        if(view.retryFile?.id===command.id)view.retryFile=null;
      }catch(e){
        if(e.status===503&&['login_required','transport_unavailable'].includes(e.code)){
          command.status='missing';command.rejectedReason=e.code;
          if(file)view.retryFile={id:command.id,file};
          if(e.code==='login_required'&&view.isCurrent()){ctx.sendBlocked=e.code;updateComposer(view,false);}
        }else command.status=[400,403,404,409,413].includes(e.status)?'cancelled':'unknown';
      }finally{
        command.posting=false;
        if(view.isCurrent())reconcileCommands(view);
      }
    });
  }
  function send(view) {
    const file=view.attachment;
    const text=file?({image:'[Photo]',video:'[Video]',audio:'[Audio]'}[file.type.split('/')[0]]):view.input.value.trim();
    if(!view.isCurrent()||!view.allowed||!text)return;
    const command={id:crypto.randomUUID(),text,status:'posting',after:view.messages.at(-1)?.sequence??null,queuedAt:Date.now()};
    if(file){command.isFile=true;view.attachment=null;view.fileInfo.hidden=true;view.input.readOnly=false;}
    view.commands.push(command);
    view.input.value='';
    try{sessionStorage.removeItem(pendingKey(view)+'-draft');}catch{}
    updateComposer(view,view.allowed);
    queueCommand(view,command,file);
    view.log.scrollTop=view.log.scrollHeight;
    view.input.focus({preventScroll:true});
  }
  function contactOptions(view, row, phone, host) {
    const translations = {
      ru:['Сохранить в контакт','Выбрать контакт по имени','Найти','Создать контакт','Номер уже сохранён','Открыть контакт','Записать в контакт','Совпадений нет','Не удалось открыть контакт. Проверьте права и повторите.'],
      az:['Əlaqədə saxla','Əlaqəni ada görə seç','Axtar','Əlaqə yarat','Nömrə artıq saxlanılıb','Əlaqəni aç','Əlaqəyə əlavə et','Uyğun əlaqə yoxdur','Əlaqə açılmadı. İcazələri yoxlayıb yenidən cəhd edin.'],
      en:['Save to contact','Choose a contact by name','Find','Create contact','Number already saved','Open contact','Add to contact','No matches','Could not open the contact. Check permissions and try again.']
    };
    const copy=translations[window.tenantI18n?.language]||translations.ru;
    const button=(label,action)=>{const el=node('button',label,'outline');el.type='button';el.onclick=action;return el;};
    const choices=node('div'), results=node('div'), search=node('input');
    search.placeholder=copy[1];search.setAttribute('aria-label',copy[1]);
    let generation=0;
    const valid=()=>view.isCurrent()&&host.contains(choices);
    async function offer(id) {
      if(valid()&&!await window.tenantContactsDirectory?.offerPhone({id,phone,name:row.title||'',isCurrent:view.isCurrent})&&valid())
        results.textContent=copy[8];
    }
    async function find(){
      const own=++generation;
      try {
        const data=await chatApi(context,{contacts:'1'},{phone,search:search.value.trim()},view.abort.signal);
        if(!valid()||own!==generation)return;
        results.replaceChildren();
        const exact=data.contacts.filter(item=>item.existing);
        if(exact.length)results.append(node('small',copy[4]));
        for(const item of data.contacts){
          const label=(item.existing?copy[5]:copy[6])+' · '+item.name+' · '+item.id.slice(0,8);
          results.append(button(label,()=>item.existing?window.tenantContactsDirectory?.openNative(item.id,{push:false,isCurrent:view.isCurrent}):offer(item.id)));
        }
        if(!data.contacts.length)results.append(node('small',copy[7]));
        if(!exact.length&&data.can_create)results.append(button(copy[3],()=>offer(null)));
      } catch {if(valid()&&own===generation)results.textContent=copy[8];}
    }
    const save=button(copy[0],()=>{choices.replaceChildren(search,button(copy[2],find),results);void find();});
    search.maxLength=120;search.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();void find();}};
    host.replaceChildren(save,choices);
  }
  const mobileWorkChanged=()=>document.dispatchEvent(new Event('tenant-tiktok-work-changed'));
  function mobileWork(member){
    const ctx=context,view=chat,revision=view?.readAccess?.routeRevision();
    if(!ctx?.source||!view?.isCurrent()||!view.historyLoaded||view.restoringWork||!revision||
        view.verifiedSource!==revision||String(ctx.member.tenant_id)!==String(member?.tenant_id)||
        String(ctx.member.telegram_id)!==String(member?.telegram_id))return;
    const log=view.log,top=log.getBoundingClientRect().top;
    const anchor=atBottom(log)?null:[...log.children].find(node=>node.dataset.messageId&&node.getBoundingClientRect().bottom>top);
    return {route:{provider:'tiktok',channel_id:ctx.source,conversation_id:view.id,lead_id:0,source_revision:revision},
      draft:view.allowed?view.input.value:undefined,
      position:anchor?{id:anchor.dataset.messageId,offset:anchor.getBoundingClientRect().top-top,
        oldestId:view.messages[0]?.message,loadedCount:view.messages.length}:atBottom(log)?{atBottom:true}:undefined};
  }
  async function restoreMobileRoute(work,stillCurrent){
    const ctx=context,route=work?.route;
    if(!ctx?.source||route?.provider!=='tiktok'||route.channel_id!==ctx.source||
        !/^[a-f0-9]{64}$/.test(route.source_revision)||!window.tenantDialogReadAccess?.eligible(ctx.member,route))return;
    await ctx.initialPoll;
    if(context!==ctx||!stillCurrent()||chat||ctx.search)return;
    const row=ctx.rows.find(r=>r.thread===route.conversation_id);
    if(!row||ctx.own&&String(row.crm_operator)!==String(ctx.member.telegram_id)||
        ctx.queue==='completed'&&row.state!=='closed'||ctx.queue==='active'&&row.state==='closed')return;
    // The existing tab ledger has no provider generation. Leave uncertain
    // sends to an explicit revisit rather than replaying or overwriting it.
    try{
      const pending=JSON.parse(sessionStorage.getItem(pendingKey({id:row.thread})));
      if(Array.isArray(pending)?pending.length:pending?.id)return;
    }catch{return;}
    open(row,work);
  }
  async function restoreMobilePosition(view,work){
    const allowed=()=>view.isCurrent()&&view.readAccess?.routeRevision()===work.route.source_revision;
    let completed=false;view.restoreRunning=true;
    try{
      const pos=work.position,seek=id=>view.log.querySelector('[data-message-id="'+CSS.escape(id||'')+'"]');
      if(!allowed())return;
      if(view.allowed&&typeof work.draft==='string'&&!view.input.value){
        view.input.value=work.draft;updateComposer(view,true);
      }
      const wants=()=>pos?.id&&!seek(pos.id)||pos?.oldestId&&!seek(pos.oldestId);
      for(let i=0,max=Math.min(20,Math.ceil((pos?.loadedCount||50)/50)+1);
          i<max&&allowed()&&wants()&&!view.earlier.hidden;i++){
        const first=view.messages[0]?.message;
        await refreshHistory(view,true);
        if(!first||view.messages[0]?.message===first)break;
      }
      if(!allowed())return;
      const anchor=seek(pos?.id);
      if(anchor)view.log.scrollTop+=anchor.getBoundingClientRect().top-view.log.getBoundingClientRect().top-pos.offset;
      else if(pos?.atBottom)view.log.scrollTop=view.log.scrollHeight;
      completed=true;
    }finally{
      view.restoreRunning=false;
      if(completed&&view.isCurrent()){view.restoringWork=null;mobileWorkChanged();}
    }
  }
  function open(row,mobileResume=null) {
    if(chat?.id===row.thread){void markVisibleRead(chat);return;}
    window.tenantOperator.closeDialog(false,true);
    if(!context)return;
    const view=chat={id:row.thread,messages:[],readThrough:0,commands:[],submissions:Promise.resolve(),abort:new AbortController(),expectedSource:mobileResume?.route.source_revision,restoringWork:mobileResume};
    view.isCurrent=()=>chat===view&&!view.abort.signal.aborted;
    byId('operatorWorkspace').dataset.selected='true';byId('operatorDialogs').dataset.conversationOpen='true';
    const back=node('button','‹','operator-back-to-list');back.type='button';back.dataset.operatorBack='';
    back.addEventListener('click',()=>{
      if(window.matchMedia?.('(max-width:900px)').matches)
        void window.tenantDialogOnlineCache?.saveWork(context.member.tenant_id,context.member.telegram_id,{view:'dialogs',dialog:null});
    });
    back.setAttribute('aria-label',labels().back);back.title=labels().back;
    const header=byId('operatorConversationHeader');
    window.tenantOperator.renderHistoryHeader(header,{provider:'tiktok',channel_name:'TikTok'},
      {name:row.title||row.thread,phone:row.manual_phone||row.confirmed_phone||row.shared_phone||''});
    const title=header.querySelector('.operator-conversation-head-copy');
    const subtitle=title.querySelector('[data-header-meta]'),companyName=title.querySelector('[data-header-company]');
    const photo=avatar(row);photo.classList.add('operator-header-avatar');
    const phoneButton=node('button','','operator-row-avatar operator-header-avatar');
    phoneButton.type='button';
    const phoneCopy=({ru:['Номер диалога','Изменить номер диалога'],az:['Dialoqun nömrəsi','Dialoqun nömrəsini dəyiş'],en:['Dialog phone','Edit dialog phone']})[window.tenantI18n?.language]||['Dialog phone','Edit dialog phone'];
    phoneButton.title=phoneCopy[1];phoneButton.setAttribute('aria-label',phoneCopy[1]);
    phoneButton.append(...photo.childNodes);
    phoneButton.disabled=!row.can_reply;
    phoneButton.onclick=async()=>{
      const item=context.rows.find(entry=>entry.thread===view.id);
      if(!view.isCurrent()||!item?.can_reply)return;
      const raw=window.prompt(phoneCopy[0]+' (+…)',item.manual_phone||item.confirmed_phone||item.shared_phone||'');
      if(raw===null)return;
      const phone=raw.replace(/[ ()-]/g,'');
      if(phone&&!/^\+[1-9][0-9]{6,14}$/.test(phone)){view.error.textContent=phoneCopy[0]+': +123456789';return;}
      try{
        const saved=await chatApi(context,{manual_phone:'1'},{thread:view.id,phone,previous:item.manual_phone||''},view.abort.signal);
        if(view.isCurrent()){item.manual_phone=saved.manual_phone;view.phoneSubtitle.textContent=item.manual_phone||item.confirmed_phone||item.shared_phone||'';draw();}
      }catch(err){if(view.isCurrent())view.error.textContent=err.message;}
    };
    view.phoneButton=phoneButton;
    title.querySelector('.operator-header-avatar').replaceWith(phoneButton);
    view.phoneSubtitle=subtitle.querySelector('[data-header-phone]')||node('span','','operator-client-phone');
    if(!view.phoneSubtitle.isConnected)subtitle.prepend(view.phoneSubtitle);
    view.lifecycle=node('small','','operator-agent-label');subtitle.append(view.lifecycle);
    header.prepend(back);
    const secondary=node('div','','operator-dialog-head-secondary');
    if(context.source){
      secondary.innerHTML=window.tenantOperator.headerActionMenu('');
      title.append(secondary);
    }
    const menu=secondary.querySelector('[role="menu"]');
    if(menu&&context.source){
      const ctx=context;
      if(ctx.member.role==='owner'&&typeof window.tenantOperator.openGroupSettings==='function'){
        const label=({ru:'Назначить ИИ-агента',az:'AI agentini təyin et',en:'Assign AI agent'})[window.tenantI18n?.language]||'Assign AI agent';
        const assignment=node('button',label);assignment.type='button';assignment.setAttribute('role','menuitem');
        assignment.dataset.tiktokAgentAssignment='';
        const admitted=()=>view.isCurrent()&&context===ctx&&view.historyLoaded===true&&view.readAccess?.allows()
          &&view.verifiedSource===view.readAccess.routeRevision()&&!view.readOnlyWork&&!view.trainingReadOnly
          &&view.workState?.state==='accepted'&&String(view.workState.operator)===String(ctx.member.telegram_id);
        view.updateAgentAssignment=()=>{assignment.hidden=!admitted();};
        view.updateAgentAssignment();
        assignment.onclick=()=>{
          if(!admitted())return;
          const revision=view.verifiedSource,work=view.workState.revision;
          if(assignment.closest('details'))assignment.closest('details').open=false;
          void window.tenantOperator.openGroupSettings({provider:'tiktok',lead_id:0,channel_id:ctx.source,
            conversation_id:view.id,channel_name:'TikTok',contact_name:row.title||row.thread,source_revision:revision},
            {isCurrent:()=>admitted()&&view.verifiedSource===revision&&view.workState.revision===work});
        };
        menu.append(assignment);
      }
      view.updateTraining=window.tenantOperator.appendEpisodeLearning?.(menu,
        ()=>({provider:'tiktok',channel_id:ctx.source,conversation_id:view.id,lead_id:0,
              source_revision:view.readAccess?.allows()&&view.verifiedSource||undefined}),
        ctx.member,()=>view.isCurrent()&&context===ctx,
        {canSubmit:()=>view.historyLoaded===true&&ctx.readOnly!==true&&view.trainingReadOnly!==true
          &&view.readAccess?.allows()&&view.verifiedSource===view.readAccess.routeRevision()
          &&view.workState?.state==='accepted'&&String(view.workState.operator)===String(ctx.member.telegram_id)});
    }
    const body=node('section','','operator-chat-main'), shell=node('section','','operator-dialog-shell');
    shell.dataset.tiktokChat='';
    const layout=node('div','','operator-dialog-body'), scroll=node('div','','operator-chat-scrollarea');
    const tools=node('div','','operator-history-tools');
    view.earlier=node('button','Загрузить раньше','outline');view.earlier.hidden=true;
    view.earlier.onclick=()=>refreshHistory(view,true);
    view.log=node('div','','operator-chat-history');view.log.setAttribute('role','log');
    view.log.setAttribute('aria-live','off');
    window.tenantOperator.bindHistoryMessages(view.log,view.messages,view.isCurrent);
    view.pendingHost=node('div');view.pendingHost.dataset.tiktokPending='';view.log.append(view.pendingHost);
    view.jump=node('button',labels().new+' ↓','outline');view.jump.type='button';view.jump.hidden=true;
    view.jump.onclick=()=>{view.log.scrollTop=view.log.scrollHeight;view.jump.hidden=true;void markVisibleRead(view);};
    view.log.onscroll=()=>{if(atBottom(view.log)){view.jump.hidden=true;if(!view.restoringWork)void markVisibleRead(view);}mobileWorkChanged();};
    tools.append(view.earlier);scroll.append(tools,view.log,view.jump);
    view.connectionNotice=node('p','','operator-error');view.connectionNotice.hidden=true;view.connectionNotice.dataset.tiktokConnectionNotice='';
    view.error=node('p','','operator-error');view.error.setAttribute('role','alert');
    const form=node('form','','operator-composer');
    view.entry=node('div','','operator-accept-action');view.entry.dataset.tiktokEntry='';
    const aiPreview=node('div');
    view.aiPreview=aiPreview;
    const followTools=window.tenantAITools;
    if(context.source&&followTools){
      const follow=node('button',followTools.followLabel(),'outline');
      follow.type='button';
      follow.onclick=()=>{
        if(!view.isCurrent()||!view.allowed)return;
        followTools.showFollowUps(aiPreview,{provider:'tiktok',channel_id:context.source,conversation_id:view.id,lead_id:0},
          (path,method,data)=>followTools.dialogRequest(context.member,path,method,data,view.abort.signal),
          ()=>view.isCurrent()&&view.allowed);
      };
      secondary.append(follow);
    }
    const reason=({ru:'AI для TikTok',en:'AI for TikTok',az:'TikTok üçün AI'})[window.tenantI18n?.language]||'Для этого источника не назначен AI-помощник.';
    form.innerHTML=window.tenantOperator.composerContents({
      messageLabel:labels().write,sendLabel:labels().send,nativeTools:false,assistantReason:reason
    });
    view.input=form.querySelector('textarea');
    view.input.oninput=()=>{
      try{sessionStorage.setItem(pendingKey(view)+'-draft',view.input.value);}catch{}
      updateComposer(view,view.allowed);mobileWorkChanged();
    };
    view.input.onkeydown=event=>{
      if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&!window.matchMedia?.('(max-width:900px)').matches){
        event.preventDefault();send(view);
      }
    };
    view.ai=form.querySelector('[data-external-draft]');
    const aiCopy={
      ru:{title:'Подготовить черновик AI',ai_agent_required:'Для TikTok нужен включённый агент с моделью и действующим расписанием.',ai_company_not_ready:'Проверьте подключение Chat AI и настройки AI-агентов компании.',ai_permission_required:'У сотрудника нет доступа к AI для этого источника.',ai_draft_unavailable:'Не удалось подготовить черновик AI.'},
      az:{title:'AI qaralaması hazırla',ai_agent_required:'TikTok üçün aktiv AI agenti seçin.',ai_company_not_ready:'Şirkətin Chat AI ayarlarını yoxlayın.',ai_permission_required:'Bu mənbə üçün AI icazəsi yoxdur.',ai_draft_unavailable:'AI qaralaması hazırlanmadı.'},
      en:{title:'Draft with AI',ai_agent_required:'Assign one enabled agent with a model and open schedule to TikTok.',ai_company_not_ready:'Check company Chat AI and agent settings.',ai_permission_required:'AI access is unavailable for this source.',ai_draft_unavailable:'Could not generate an AI draft.'}
    }[window.tenantI18n?.language]||{title:'Draft with AI',ai_draft_unavailable:'Could not generate an AI draft.'};
    if(context.source&&view.ai){
      const showTools=result=>window.tenantAITools?.showOperations(aiPreview,result.tool_operations,
        (path,method,data)=>window.tenantAITools.dialogRequest(context.member,path,method,data,view.abort.signal),
        ()=>view.isCurrent()&&view.allowed,result.intake,()=>{updateComposer(view,false);void poll();});
      chatApi(context,{ai:'1'},null,view.abort.signal).then(capability=>{
        if(!view.isCurrent())return;
        view.aiCapability=capability;
        const label=capability.available?aiCopy.title:aiCopy[capability.reason]||reason;
        view.ai.title=label;view.ai.setAttribute('aria-label',label);
        updateComposer(view,view.allowed);
        view.offerReview?.();
      }).catch(()=>{if(view.isCurrent())view.ai.title=aiCopy.ai_draft_unavailable;});
      view.offerReview=async()=>{
        const source=view.messages.at(-1);
        if(!view.isCurrent()||!view.allowed||view.aiBusy||!view.aiCapability?.review||
           !source?.message||source.outgoing||view.lastReview===source.message||view.attachment||view.input.value.trim())return;
        view.lastReview=source.message;
        view.aiBusy=true;updateComposer(view,view.allowed);
        try{
          const result=await chatApi(context,{ai:'1'},{thread:view.id,review:true},view.abort.signal);
          if(result?.approval_required===true){
            if(view.isCurrent()&&view.allowed&&result.source_message_id===source.message&&view.messages.at(-1)?.message===source.message)
              window.tenantAITools?.showReadApprovalRequired?.(aiPreview,result,
                (path,method,data)=>window.tenantAITools.dialogRequest(context.member,path,method,data,view.abort.signal),()=>view.isCurrent()&&view.allowed);
            return;
          }
          if(view.isCurrent()&&view.allowed&&!view.attachment&&!view.input.value.trim()&&result.available&&result.source_message_id===source.message&&
             view.messages.at(-1)?.message===source.message){
            view.input.value=result.text;view.input.oninput();
            showTools(result);
          }
        }catch(error){
          const issue=window.tenantAITools?.draftError?.(error);
          if(issue&&view.isCurrent())view.error.textContent=issue;
        }finally{view.aiBusy=false;if(view.isCurrent())updateComposer(view,view.allowed);}
      };
      view.ai.onclick=async()=>{
        if(view.ai.disabled||!view.isCurrent())return;
        const before=view.input.value;
        view.aiBusy=true;updateComposer(view,view.allowed);
        try{
          const result=await chatApi(context,{ai:'1'},{thread:view.id,request:crypto.randomUUID()},view.abort.signal);
          if(!view.isCurrent()||!view.allowed)return;
          if(result?.approval_required===true){
            if(result.source_message_id===view.messages.at(-1)?.message)window.tenantAITools?.showReadApprovalRequired?.(aiPreview,result,
              (path,method,data)=>window.tenantAITools.dialogRequest(context.member,path,method,data,view.abort.signal),()=>view.isCurrent()&&view.allowed);
            return;
          }
          showTools(result);
          if(view.input.value!==before||before.trim()){
            const draft=node('p',result.text);
            const use=node('button',labels().write,'outline');use.type='button';
            use.onclick=()=>{if(view.isCurrent()&&view.allowed){view.input.value=result.text;view.input.oninput();view.input.focus();draft.remove();use.remove();}};
            aiPreview.replaceChildren(draft,use);
          }else{
            view.input.value=result.text;view.input.oninput();view.input.focus();
          }
        }catch(error){if(view.isCurrent())view.error.textContent=window.tenantAITools?.draftError?.(error)||aiCopy.ai_draft_unavailable;}
        finally{view.aiBusy=false;if(view.isCurrent())updateComposer(view,view.allowed);}
      };
    }
    view.send=form.querySelector('[type="submit"]');
    view.send.dataset.tiktokSend='';view.send.classList.add('operator-composer-primary');
    if(!mobileResume)try{
      const saved=JSON.parse(sessionStorage.getItem(pendingKey(view)));
      if(Array.isArray(saved))view.commands=saved;
      else if(saved?.id)view.commands=[{...saved,status:'posting'}];
      view.input.value=sessionStorage.getItem(pendingKey(view)+'-draft')||'';
    }catch{}
    const actions=form.querySelector('.operator-composer-actions');
    if(context.upload && window.tenantTikTokComments){
      const copy=window.tenantTikTokComments.copy(),picker=node('input');picker.type='file';picker.hidden=true;
      picker.accept='image/png,image/jpeg,video/mp4';
      const attach=node('button','+','outline operator-icon-action');attach.type='button';attach.title=copy[8];attach.setAttribute('aria-label',copy[8]);
      view.attachButton=attach;attach.onclick=()=>picker.click();
      const info=node('button','','outline');info.type='button';info.hidden=true;view.fileInfo=info;
      info.onclick=()=>{view.attachment=null;info.hidden=true;view.input.readOnly=false;updateComposer(view,view.allowed);};
      picker.onchange=()=>{const file=picker.files[0];picker.value='';if(!file)return;
        if(file.size>8*1024*1024||!file.size||!picker.accept.split(',').includes(file.type)){view.error.textContent=copy[9];return;}
        view.attachment=file;view.input.readOnly=true;info.textContent=file.name+' \u00d7';info.hidden=false;updateComposer(view,view.allowed);
      };
      actions.prepend(attach);form.prepend(picker,info);
    }
    view.work=form.querySelector('.operator-active-lifecycle-actions');
    window.tenantDialogComposer?.setSendIcon?.(view.send);
    view.emoji=window.tenantDialogComposer?.mountEmoji(view.input,actions,'tiktokComposer',view.send,view.ai);
    form.onsubmit=event=>{event.preventDefault();send(view);};
    view.canReplyKnown=row.can_reply===true;
    updateComposer(view,view.canReplyKnown);
    if(context.source){
      const phoneLabels=({
        ru:['Показать телефон','Телефон не указан','Телефон пока недоступен. Повторите позже.','из переписки','указан сотрудником','В переписке указано несколько номеров'],
        az:['Telefonu göstər','Telefon göstərilməyib','Telefon hazırda əlçatan deyil. Yenidən cəhd edin.','yazışmadan','əməkdaş qeyd edib','Yazışmada bir neçə nömrə var'],
        en:['Show phone','No phone provided','Phone unavailable. Try again later.','from the conversation','entered by staff','Several numbers were shared in the conversation']
      })[window.tenantI18n?.language]||['Показать телефон','Телефон не указан','Телефон пока недоступен. Повторите позже.','из переписки','указан сотрудником','В переписке указано несколько номеров'];
      const show=node('button',phoneLabels[0],'outline');show.type='button';
      const phone=node('span');phone.setAttribute('role','status');
      const actions=node('div','','operator-actions');
      show.onclick=async()=>{
        show.disabled=true;
        actions.replaceChildren();phone.textContent='…';
        try{
          const result=await chatApi(context,{phone:'1'},{thread:view.id},view.abort.signal);
          if(chat===view){
            const source={customer_message:phoneLabels[3],staff:phoneLabels[4]}[result.phone_origin];
            phone.textContent=result.available?[result.phone,source].filter(Boolean).join(' · '):
              result.reason==='multiple_shared_numbers'?phoneLabels[5]:phoneLabels[1];
            if(result.available&&result.can_save_contact)contactOptions(view,row,result.phone,actions);
          }
        }catch{if(chat===view)phone.textContent=phoneLabels[2];}
        finally{if(chat===view)show.disabled=false;}
      };
      menu.append(show,phone,actions);

      const panel=node('dialog');view.panel=panel;panel.id='operatorCompanyPanel';panel.dataset.tiktokCompany='';
      panel.setAttribute('aria-label',labels().company);
      panel.innerHTML=window.tenantOperator.companyPanelFrame('');
      view.companyHost=panel.querySelector('#operatorClientCompanyHost');
      view.handlerName=node('span');
      const handler=node('div','','operator-client-panel-row');
      handler.append(node('small',({ru:'Ответственный',az:'Məsul şəxs',en:'Responsible employee'})[window.tenantI18n?.language]||'Ответственный'),view.handlerName);
      panel.querySelector('.operator-client-panel-content').append(handler);
      window.tenantOperator.appendNativeProfile?.(panel.querySelector('.operator-client-panel-content'),'tiktok',row.verified_peer_handle);
      tools.insertAdjacentHTML('beforeend',window.tenantOperator.companyPanelButton(labels().company));
      const trigger=tools.querySelector('#operatorCompanyPanelOpen');
      const mobile=window.matchMedia('(max-width:900px)');
      const toggle=value=>{
        if(value&&!panel.open){
          if(mobile.matches)panel.showModal();else panel.show();
          view.openCompany?.();
        }else if(!value&&panel.open)panel.close();
        trigger.setAttribute('aria-expanded',String(panel.open));
      };
      tools.append(trigger);byId('operatorConversationLayout').append(panel);
      trigger.onclick=()=>toggle(!panel.open);
      panel.querySelector('#operatorCompanyPanelClose').onclick=()=>toggle(false);
      panel.onclose=()=>{
        trigger.setAttribute('aria-expanded','false');
        view.records?.abort();
        if(view.isCurrent()&&!panel.open)window.tenantDialogueCompany?.clear();
      };
      mobile.addEventListener('change',()=>toggle(false),{signal:view.abort.signal});
    }
    if(context.source&&window.tenantTaskFlow){
      const flow=window.tenantTaskFlow;
      const source={kind:'dialog',provider:'tiktok',channel_id:context.source,conversation_id:view.id};
      const related=node('div','','operator-actions');
      const current=view.isCurrent;
      const loadTasks=async()=>{
        if(!current()||!view.panel?.open)return;
        try{
          const result=await flow.readLinkedTasks(source);
          if(!current()||!view.panel?.open)return;
          related.replaceChildren();
          flow.renderRelated(related,result.tasks,source);
        }catch{}
      };
      const bridge=window.tenantTaskBridge;
      if(bridge?.canCreate?.()){
        const create=node('button',bridge.label(),'outline');create.type='button';
        create.onclick=async()=>{
          create.disabled=true;
          try{
            const saved=()=>{
              if(!current())return;
              void loadTasks();
              if(view.documentsHost?.closest('[role="tabpanel"]')?.hidden===false)view.openDocuments(view.documentsHost);
            };
            if(await flow.createFromDialog(current,source,saved)===false&&current())view.error.textContent=flow.labels().unavailable;
          }catch{if(current())view.error.textContent=flow.labels().unavailable;}
          finally{if(current())create.disabled=false;}
        };
        view.createTask=()=>create.click();menu.append(create);
      }
      if(view.panel){
        view.panel.querySelector('.operator-client-panel-content').append(related);
        view.loadLinkedTasks=loadTasks;
      }
    }
    workControls(view,row,context.readOnly);
    body.append(scroll,view.error,view.connectionNotice,aiPreview,view.entry,form);
    if(!layout.contains(body))layout.append(body);
    shell.append(layout);
    byId('operatorConversationContent').replaceChildren(shell);
    const route={provider:'tiktok',lead_id:0,channel_id:context.source,conversation_id:row.thread};
    if(context.source && window.tenantDialogSourceTabs){
      let notesRevision,notesHost;
      const notesRequest=async(data)=>{
        const response=await fetch('/api/platform/dialog-documents',{method:'POST',credentials:'same-origin',
          headers:{'Content-Type':'application/json'},signal:view.abort.signal,
          body:JSON.stringify({...data,route,expected_tenant_id:context.member.tenant_id,expected_user_id:context.member.telegram_id})});
        if(!response.ok||!view.isCurrent())throw Error('TikTok · '+response.status);
        const {result}=await response.json();
        if(!view.isCurrent())return;
        notesRevision=result.route_revision;
        notesHost.replaceChildren(...result.notes.map(note=>{
          const item=node('article','','operator-system-event');
          item.append(node('small',[note.employee_name,new Date(note.at).toLocaleString()].filter(Boolean).join(' · ')),node('p',note.note));
          return item;
        }));
      };
      window.tenantDialogSourceTabs({source:'tiktok',key:JSON.stringify([context.key,row.thread]),panel:form,
        canComment:context.readOnly!==true,
        onCommentOpen:noteForm=>{
          if(!notesHost){notesHost=node('div','','operator-note-history');noteForm.prepend(notesHost);}
          notesHost.textContent='…';
          void notesRequest({action:'notes'}).catch(error=>{if(view.isCurrent())notesHost.textContent=error.message;});
        },
        save:async({note,request_id})=>{
          if(!notesRevision)await notesRequest({action:'notes'});
          await notesRequest({action:'comment',fields:{note},request_id,expected_route_revision:notesRevision});
        }});
    }
    view.openDocuments=host=>{
      view.records?.abort();
      view.documentsHost=host;
      view.records=window.tenantDialogCrm?.mountDocuments({host,route,member:context.member,isCurrent:view.isCurrent,onTask:view.createTask,title:row.title});
    };
    view.openCompany=()=>{
      if(!view.companyHost||!view.panel?.open||!view.isCurrent())return;
      void view.loadLinkedTasks?.();
      window.tenantDialogueCompany?.mount({
        host:view.companyHost,nameHost:companyName,route:{...route,lead_id:'0'},
        member:context.member,isCurrent:()=>view.isCurrent()&&view.panel.open,multiCompany:true,crmEnabled:context.documents===true,
        onCrmOpen:view.openDocuments,
        onCompanySetChanged:name=>{
          if(!view.isCurrent())return;
          context.companyNames.set(view.id,name||'');draw();
        },
        onCrmClear:()=>view.records?.abort()
      });
    };
    reconcileCommands(view);
    if(context.source&&window.tenantDialogReadAccess?.eligible(context.member,route)){
      const wait=node('p',labels().loading||'…','operator-conversation-placeholder');
      const host=byId('operatorConversationContent');
      let suspendedFocus=null,scrollTop=0,loadedCache=false;
      const withhold=()=>{
        if(!view.isCurrent()||!shell.isConnected)return;
        scrollTop=view.log.scrollTop;
        if(shell.contains(document.activeElement))suspendedFocus=document.activeElement;
        for(const item of view.log.querySelectorAll('audio,video'))item.pause();
        if(view.panel?.open)view.panel.close();
        host.replaceChildren(wait);
      };
      const reveal=()=>{
        if(!view.isCurrent()||!view.readAccess?.allows())return;
        if(!shell.isConnected){host.replaceChildren(shell);view.log.scrollTop=scrollTop;
          suspendedFocus?.focus({preventScroll:true});suspendedFocus=null;}
      };
      const install=()=>{
        if(!view.isCurrent())return;
        if(!window.tenantDialogReadAccess.eligible(context.member,route)){
          if(view.expectedSource){window.tenantOperator.closeDialog(false,true);return;}
          view.readAccess=null;host.replaceChildren(shell);void refreshHistory(view);return;
        }
        const access=window.tenantDialogReadAccess.start(context.member,route,{
          onGrant(){if(view.readAccess===access)show(access);},
          onLost(reason){
            if(view.readAccess!==access||!view.isCurrent())return;
            withhold();
            if(reason==='legacy'){
              if(view.expectedSource){window.tenantOperator.closeDialog(false,true);return;}
              view.readAccess=null;host.replaceChildren(shell);void refreshHistory(view);
            }else if(reason!=='expired'){window.tenantOperator.closeDialog(false,true);}
          }
        });
        view.readAccess=access;
        if(access?.allows())show(access);
      };
      async function show(access){
        if(!view.isCurrent()||view.readAccess!==access||!access.allows())return;
        if(view.expectedSource&&access.routeRevision()!==view.expectedSource){window.tenantOperator.closeDialog(false,true);return;}
        reveal();
        if(!loadedCache&&!view.messages.length){
          loadedCache=true;
          const cached=await access.cached();
          if(view.isCurrent()&&view.readAccess===access&&!view.messages.length&&cached?.messages?.length
              &&access.allows(cached.independent_read_scope)){
            view.messages.push(...cached.messages);
            for(const message of cached.messages)view.log.insertBefore(renderMessage(message),view.pendingHost);
            view.log.scrollTop=view.log.scrollHeight;
          }
        }
        if(view.isCurrent()&&view.readAccess===access&&access.allows()){
          void refreshHistory(view);void receipt(view);
        }
      }
      document.addEventListener('tenant-dialog-read-window-ended',event=>{
        if(!view.isCurrent()||!view.readAccess)return;
        withhold();
        if(['revoked','sources','profile'].includes(event.detail?.reason))
          window.tenantOperator.closeDialog(false,true);
      },{signal:view.abort.signal});
      document.addEventListener('tenant-dialog-reauthorized',()=>{
        if(view.isCurrent()&&view.readAccess&&!view.readAccess.allows())install();
      },{signal:view.abort.signal});
      withhold();install();
      // The inbox poll and its snapshot can wait independently of this chat.
      function tickHistory(){
        if(!view.isCurrent()||!view.readAccess)return;
        view.historyTimer=setTimeout(tickHistory,context.sendBlocked?15000:5000);
        if(document.hidden||!view.readAccess.allows())return;
        if(!context.sendBlocked||!view.messages.length||view.lastHistoryRevision!==view.workState?.revision){
          void receipt(view);
          void refreshHistory(view).then(()=>{
            if(view.isCurrent()&&!context.sendBlocked&&view.awaitingEarlier)void refreshHistory(view,true);
          });
        }
      }
      view.historyTimer=setTimeout(tickHistory,5000);
      // The data request is allowed to run in parallel, but it cannot paint
      // before its route generation matches an independently confirmed grant.
      void refreshHistory(view);
    }else if(view.expectedSource)window.tenantOperator.closeDialog(false,true);
    else{void refreshHistory(view);void receipt(view);}
    draw();
  }
  async function poll() {
    const ctx=context;
    if(!ctx || loading)return;
    if (!document.hidden && byId('view-dialogs')?.classList.contains('active')) {
      loading=true;
      try {
        let state;
        if(ctx.source && ctx.snapshot!==false){
          try{state=await chatApi(ctx,{snapshot:'1'},null,ctx.abort.signal);}
          catch(e){if(e.status!==400)throw e;ctx.snapshot=false;}
        }
        if(!state)state=await chatApi(ctx,ctx.source?{workspace:'1'}:{account:'1'},null,ctx.abort.signal);
        const rows=[];
        if(Array.isArray(state.dialogs)||['connected','sync_error','resuming'].includes(state.state)){
          if(Array.isArray(state.dialogs)){
            let page=state;
            while(true){
              ctx.documents=page.related_documents_available===true;ctx.readOnly=page.read_only===true;rows.push(...page.dialogs);
              if(!page.next)break;
              page=await chatApi(ctx,{snapshot:'1',after:page.next},null,ctx.abort.signal);
            }
          }else{
          let page;
          do {
            page=await chatApi(ctx,{limit:'100',...(rows.length?{after:rows.at(-1).thread}:{})},null,ctx.abort.signal);
            ctx.documents=page.related_documents_available===true;ctx.readOnly=page.read_only===true;rows.push(...page.dialogs);
          } while(page.dialogs.length===100);
          }
        }
        if(ctx!==context)return;
        rows.sort((a,b)=>(b.last_message_at||0)-(a.last_message_at||0)||(a.inbox_rank??Infinity)-(b.inbox_rank??Infinity));
        const previous=new Map(ctx.rows.map(row=>[row.thread,row.last_incoming_id]));
        if(ctx.hasSnapshot)for(const row of rows){
          if(row.last_incoming_id&&previous.get(row.thread)!==row.last_incoming_id)
            window.tenantOperator?.soundTikTokIncoming?.(ctx.source,row.thread,row.last_incoming_id);
        }
        if(state.comments_summary){
          const latest=state.comments_summary.newest;
          if(ctx.hasSnapshot&&latest&&latest!==(ctx.commentSummary?.newest||0)&&state.comments_summary.unread>(ctx.commentSummary?.unread||0))
            window.tenantOperator?.soundTikTokIncoming?.(ctx.source,'video-comments',String(latest));
          ctx.commentSummary=state.comments_summary;
        }
        const previousBlock=ctx.sendBlocked;
        ctx.sendBlocked=state.send_unavailable_reason||(state.state==='login_required'?'login_required':null);
        ctx.upload=state.supports_upload===true;
        ctx.hasSnapshot=true;
        ctx.companyNames.clear();ctx.rows=rows;ctx.error=state.state==='sync_error'?'TikTok · часть истории пока недоступна':'';
        if(chat) {
          const current=rows.find(row=>row.thread===chat.id);
          if(!current&&!chat.readAccess) window.tenantOperator.closeDialog(false,true);
          else if(current&&!chat.transitioning&&(!chat.workState||current.revision>=chat.workState.revision)){
            const phone=current.manual_phone||current.confirmed_phone||current.shared_phone||'';
            if(chat.phoneSubtitle.textContent!==phone)chat.phoneSubtitle.textContent=phone;
            workControls(chat,current,ctx.readOnly);
            chat.canReplyKnown=current.can_reply===true;
            updateComposer(chat,current.can_reply===true);
            if(previousBlock!==ctx.sendBlocked)reconcileCommands(chat);
          }
        }
        draw();updateUnreadCount();
      } catch(e) {if(ctx===context){
        if(e.status===401||[403,404].includes(e.status)&&!chat?.readAccess){reset();return;}
        ctx.error='Список TikTok временно недоступен';draw();
      }}
      finally {if(ctx===context)loading=false;}
      if(ctx===context&&chat&&!chat.readAccess){
        const view=chat,rev=view.workState?.revision;
        if(!ctx.sendBlocked||!view.messages.length||view.lastHistoryRevision!==rev){
          await Promise.all([receipt(view),refreshHistory(view)]);
        }
        if(!ctx.sendBlocked&&view===chat&&view.awaitingEarlier)await refreshHistory(view,true);
      }
    }
    if(ctx===context){clearTimeout(timer);timer=setTimeout(poll,ctx.sendBlocked?15000:5000);}
  }
  function mount(member, allowed, search, source=null, queue="all", own=false) {
    if(!allowed || !member || !byId('view-dialogs')?.classList.contains('active')) {if(context)reset();return;}
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source]);
    if(context?.key!==key){reset();context={key,member,source,queue,own,rows:[],companyNames:new Map(),search:'',abort:new AbortController()};context.initialPoll=poll();}
    context.queue=queue;context.own=own;context.search=search.toLowerCase();
    const list=byId('operatorRows');if(list&&host.parentElement!==list)list.append(host);draw();
  }
  for(const name of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(name,()=>{reset();updateUnreadCount();});
  document.addEventListener('tenant-view',e=>{if(e.detail?.view!=='dialogs')reset();});
  async function openRoute(route){
    const ctx=context;
    if(!ctx||route?.provider!=='tiktok'||!ctx.source||ctx.source!==route.channel_id||!route.source_revision)return false;
    await ctx.initialPoll;
    if(ctx!==context)return false;
    const target={provider:'tiktok',channel_id:ctx.source,conversation_id:route.conversation_id,lead_id:0};
    try{
      const response=await fetch('/api/platform/dialog-documents',{method:'POST',credentials:'same-origin',
        cache:'no-store',signal:ctx.abort.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action:'list',limit:1,expected_tenant_id:ctx.member.tenant_id,
          expected_user_id:ctx.member.telegram_id,route:target,expected_route_revision:route.source_revision})});
      if(!response.ok)return false;
      const data=await response.json();
      if(ctx!==context||data.result?.route_revision!==route.source_revision)return false;
      const row=ctx.rows.find(item=>item.thread===route.conversation_id);
      if(!row)return false;
      open(row);return chat?.id===row.thread;
    }catch{return false;}
  }
  function mountComments(member,source,signal,panel){
    const readOnly=source?undefined:member.role!=='owner';
    window.tenantTikTokComments?.open({
      request:(params,data,abort)=>api(member,source?{...params,inbox:'1'}:params,data,abort),
      signal,panel,readOnly,statusText,openThread:id=>{
        const row=context?.rows.find(r=>r.thread===id);if(row)open(row);
      },
    });
  }
  window.tenantTikTokDialogs={api,mount,mountComments,close,reset,openRoute,mobileWork,restoreMobileRoute,hasActiveChat:()=>!!chat};
})();
