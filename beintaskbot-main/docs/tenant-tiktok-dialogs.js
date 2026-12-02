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
    const response = await fetch(endpoint+'?'+query, {method:data?'POST':'GET', cache:'no-store', credentials:'same-origin',
      signal, keepalive, ...(data?{headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})});
    if (!response.ok) throw Object.assign(Error('TikTok · '+response.status), {status:response.status});
    return response.json();
  }
  let context, chat, timer, loading=false;
  const host = node('div');
  host.dataset.tiktokDialogs='';
  const style=node('style',`
    #operatorRows:has([data-tiktok-dialogs] button)>.operator-conversation-placeholder{display:none}
    [data-tiktok-chat] .operator-chat-history{display:flex;flex-direction:column;gap:8px}
    [data-tiktok-chat] .operator-chat-history>.operator-message{flex:none}
    [data-tiktok-chat] [data-tiktok-pending]{display:contents}
    [data-tiktok-chat] .operator-composer .operator-accept-action{margin:0}
    [data-tiktok-chat] .operator-composer-actions{justify-content:space-between}
    [data-tiktok-chat] .operator-composer-actions button[data-tiktok-send]{margin-left:auto}
    [data-tiktok-chat] .operator-error:empty,[data-tiktok-chat] [data-tiktok-entry]:empty{display:none}
    [data-tiktok-chat] [data-tiktok-command-status]{max-height:5.5rem;overflow:auto}
    [data-tiktok-new-marker]{text-align:center;color:var(--brand);font-size:.82rem}
    [data-tiktok-company]{flex:0 0 clamp(230px,31%,420px);border-inline-start:1px solid var(--line);padding:10px;overflow:auto}
    [data-tiktok-company] summary{cursor:pointer}
    @media(max-width:900px){
      [data-tiktok-chat] .operator-dialog-body{flex-direction:column-reverse}
      [data-tiktok-company]{flex:0 0 auto;max-height:45%;border-inline-start:0;border-bottom:1px solid var(--line)}
    }
  `);
  document.head.append(style);
  const statuses = {posting:'Отправляется', queued:'В очереди', sending:'Отправляется',
    submitted:'Передано в TikTok', accepted:'Отправлено', unknown:'Результат неизвестен',
    cancelled:'Не отправлено', missing:'Команда не зарегистрирована'};
  const otherStatuses={
    az:{posting:'Göndərilir',queued:'Növbədə',sending:'Göndərilir',submitted:'TikTok-a ötürüldü',accepted:'Göndərildi',unknown:'Nəticə naməlumdur',cancelled:'Göndərilmədi',missing:'Sorğu qeydə alınmayıb'},
    en:{posting:'Sending',queued:'Queued',sending:'Sending',submitted:'Submitted to TikTok',accepted:'Sent',unknown:'Outcome unknown',cancelled:'Not sent',missing:'Request not registered'}
  };
  const statusText=key=>(otherStatuses[window.tenantI18n?.language]||statuses)[key]||statuses.unknown;
  const chatCopy={
    ru:{back:'Назад к диалогам',new:'Новые сообщения',unread:'непрочитанных',write:'Сообщение клиенту',send:'Отправить',company:'Компания',retry:'Повторить'},
    az:{back:'Dialoqlara qayıt',new:'Yeni mesajlar',unread:'oxunmamış',write:'Müştəriyə mesaj',send:'Göndər',company:'Şirkət',retry:'Yenidən cəhd et'},
    en:{back:'Back to dialogues',new:'New messages',unread:'unread',write:'Message to customer',send:'Send',company:'Company',retry:'Retry'}
  };
  const workCopy = {
    ru:{waiting:'Ожидает',accepted:'В работе',closed:'Завершён',dismissed:'Не требует ответа',accept:'Принять диалог',start:'Начать диалог',close:'Завершить',dismiss:'Не требует ответа',changed:'Состояние диалога изменилось. Обновите историю.'},
    az:{waiting:'Gözləyir',accepted:'İşdədir',closed:'Tamamlanıb',dismissed:'Cavab tələb etmir',accept:'Dialoqu qəbul et',start:'Dialoqa başla',close:'Tamamla',dismiss:'Cavab tələb etmir',changed:'Dialoqun vəziyyəti dəyişdi. Tarixçəni yeniləyin.'},
    en:{waiting:'Waiting',accepted:'In progress',closed:'Completed',dismissed:'No reply needed',accept:'Accept dialogue',start:'Start dialogue',close:'Complete',dismiss:'No reply needed',changed:'Conversation changed. Refresh its history.'}
  };
  const words=()=>workCopy[window.tenantI18n?.language]||workCopy.ru;
  const labels=()=>chatCopy[window.tenantI18n?.language]||chatCopy.ru;
  const chatApi=(ctx,params,data,signal)=>api(ctx.member,ctx.source?{...params,inbox:'1'}:params,data,signal);
  function visibleRow(row) {
    if(!(row.title+' '+row.thread).toLowerCase().includes(context.search))return false;
    if(!context.source)return true;
    const completed=['closed','dismissed'].includes(row.state);
    return (!context.own || row.operator===String(context.member.telegram_id)) &&
      (context.queue==='completed'?completed:context.queue==='active'?!completed:true);
  }
  function workControls(view,row,readOnly) {
    if(!context?.source)return;
    if(view.workState?.revision>row.revision)return;
    const key=JSON.stringify([row.revision,row.state,row.operator,readOnly,!!view.transitioning]);
    if(view.workKey===key)return;
    view.workKey=key;
    view.workState=row;
    view.lifecycle.textContent=words()[row.state]||'';
    view.entry.replaceChildren();view.work.replaceChildren();
    const actions=readOnly?[]:row.state==='accepted'?
      (row.operator===String(context.member.telegram_id)?['close']:[]):row.state==='waiting'?['accept','dismiss']:['start'];
    for(const action of actions) {
      const entry=action==='accept'||action==='start';
      const button=node('button',words()[action],entry?'primary':'outline'); button.type='button';
      button.dataset.tiktokWork=action;
      button.disabled=!!view.transitioning;
      button.onclick=async()=>{
        if(view.transitioning||chat!==view)return;
        view.transitioning=true;workControls(view,row,readOnly);
        try {
          const value=await chatApi(context,{work:'1'},{thread:view.id,action,revision:row.revision},view.abort.signal);
          if(chat===view){
            if(action==='close'||action==='dismiss')updateComposer(view,false);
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
      chat.abort.abort();
    }
    chat = null;
  }
  function reset() {
    clearTimeout(timer);
    context?.abort.abort();
    const opened = !!chat;
    context=null; loading=false; close(); host.replaceChildren(); host.remove();
    if (opened) window.tenantOperator?.closeDialog(false,true,true);
  }
  function draw() {
    host.replaceChildren();
    if (!context) return;
    for (const row of context.rows.filter(visibleRow)) {
      const button=node('button','','operator-row');
      button.type='button'; button.setAttribute('role','option');
      button.setAttribute('aria-selected',String(chat?.id===row.thread));
      button.dataset.unread=String((row.unread||0)>0);
      button.append(node('span','TT','operator-row-avatar'));
      const body=node('span','','operator-row-body');
      body.append(node('b',row.title||row.thread,'operator-row-title'),node('small',row.preview?'TikTok · '+row.preview:'TikTok','operator-row-sub'));
      const meta=node('span','','operator-row-meta'),indicators=node('span','','operator-row-indicators');
      if(context.source&&row.state){
        const state=node('span',words()[row.state],'operator-lifecycle-badge');
        state.dataset.lifecycleState=row.state;indicators.append(state);
      }
      if(row.unread){
        const count=node('span',row.unread>99?'99+':String(row.unread),'operator-unread-count');
        count.setAttribute('aria-label',row.unread+' '+labels().unread);indicators.append(count);
      }
      meta.append(indicators);
      button.append(body,meta); button.onclick=()=>open(row); host.append(button);
    }
    if (context.error) host.append(node('small',context.error));
  }
  function updateUnreadCount(){
    window.tenantOperator?.setTikTokUnread?.(context?.rows.reduce((total,row)=>total+(row.unread||0),0)||0);
  }
  const atBottom=log=>log.scrollTop+log.clientHeight>=log.scrollHeight-20;
  async function markVisibleRead(view) {
    if(!view.isCurrent()||view.reading||document.hidden||!document.hasFocus()||!atBottom(view.log))return;
    const last=view.messages.findLast(row=>row.new_incoming&&row.sequence>view.readThrough);
    if(!last)return;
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
  function renderMessage(row) {
    const bubble=node('article','','operator-message');
    bubble.dataset.messageId=row.message;
    bubble.dataset.direction=row.outgoing?'outgoing':'incoming';
    bubble.append(node('div',row.body,'operator-message-body'),node('small','@'+row.sender,'operator-message-meta'));
    if(row.outgoing)bubble.append(node('small',statusText('accepted'),'operator-message-meta'));
    return bubble;
  }
  async function refreshHistory(view, older=false) {
    if (view.busy) return;
    view.busy=true;
    try {
      const params={thread:view.id,limit:'50'};
      if (older) params.before=view.messages[0].sequence;
      if (older && view.awaitingEarlier)params.check_earlier='1';
      if (!older && view.messages.length) params.after=view.messages.at(-1).sequence;
      const result=await chatApi(context,params,null,view.abort.signal);
      if (view!==chat) return;
      if(result.work){
        workControls(view,result.work,result.read_only);
        if(result.work.revision===view.workState.revision){
          view.canReplyKnown=result.can_reply===true||view.canReplyKnown;
          updateComposer(view,result.can_reply===true);
        }
      }
      view.readThrough=Math.max(view.readThrough,result.read_through||0);
      const latest=result.messages;
      if (older || !view.messages.length) view.earlier.hidden=latest.length<50 && !result.earlier_available;
      if(older)view.awaitingEarlier=result.earlier_pending===true;
      const seen=new Set(view.messages.map(row=>row.message));
      const fresh=latest.filter(row=>!seen.has(row.message));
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
      const log=view.log, height=log.scrollHeight, follow=atBottom(log);
      if (older) { view.messages.unshift(...fresh);log.prepend(fragment);log.scrollTop+=log.scrollHeight-height; }
      else {
        view.messages.push(...fresh);log.insertBefore(fragment,view.pendingHost);
        if(follow)log.scrollTop=log.scrollHeight;
        else if(newIncoming.length)view.jump.hidden=false;
        reconcileCommands(view);
        void markVisibleRead(view);
      }
      view.error.textContent='';
      if(older && view.awaitingEarlier)view.error.textContent='Запрошена более ранняя история TikTok.';
      else if(older && !latest.length && result.earlier_available)view.error.textContent='Более ранняя история пока недоступна.';
    } catch(e) { if(view===chat)view.error.textContent='Не удалось загрузить историю TikTok. '+e.message; }
    finally {view.busy=false;}
  }
  function pendingKey(view) {
    return JSON.stringify(['tiktok-command',context.member.tenant_id,context.member.telegram_id,view.id]);
  }
  function saveCommands(view){
    if(!view.isCurrent())return;
    try{sessionStorage.setItem(pendingKey(view),JSON.stringify(view.commands.slice(-40).map(({posting,...command})=>command)));}catch{}
  }
  function updateComposer(view,allowed){
    view.allowed=allowed;
    view.input.disabled=!allowed;
    view.send.disabled=!allowed||!view.input.value.trim();
  }
  function reconcileCommands(view){
    const known=new Set(view.messages.map(row=>row.message));
    view.commands=view.commands.filter(command=>!command.receipt||!known.has(command.receipt));
    saveCommands(view);
    view.pendingHost.replaceChildren();
    view.commandStatus.replaceChildren();
    for(const command of view.commands){
      const uncertain=['unknown','cancelled','missing'].includes(command.status);
      const olderSubmission=command.status==='submitted'&&(!command.lastSubmittedAt||Date.now()-command.lastSubmittedAt>15000);
      const target=uncertain||olderSubmission?view.commandStatus:view.pendingHost;
      const bubble=node(uncertain||olderSubmission?'div':'article');
      if(target===view.pendingHost){
        bubble.className='operator-message';
        bubble.dataset.direction='outgoing';
      }
      bubble.dataset.tiktokCommand=command.id;
      bubble.append(node('div',command.text,'operator-message-body'));
      const meta=node('small',statusText(command.status),'operator-message-meta');
      meta.setAttribute('role','status');
      bubble.append(meta);
      if(command.status==='missing'&&view.allowed){
        const retry=node('button',labels().retry,'outline');retry.type='button';
        retry.onclick=()=>queueCommand(view,command);
        bubble.append(retry);
      }
      target.append(bubble);
    }
  }
  async function receipt(view) {
    const checks=view.commands.filter(c=>!c.posting&&!['accepted','cancelled','missing','unknown'].includes(c.status)
      && !(c.status==='submitted'&&c.lastSubmittedAt&&Date.now()-c.lastSubmittedAt>60000));
    for(const command of checks){
      if(!view.isCurrent())return;
      try {
        const result=await chatApi(context,{request:command.id},null,view.abort.signal);
        if(command.posting)continue;
        if(result.status==='submitted'&&command.status!=='submitted')command.lastSubmittedAt=Date.now();
        command.status=result.status;
        command.receipt=result.receipt;
      }catch(e){
        if(e.status===404&&!command.posting)command.status='missing';
      }
    }
    if(view.isCurrent()&&checks.length)reconcileCommands(view);
  }
  function queueCommand(view,command) {
    if(!view.isCurrent()||command.posting)return;
    command.status='posting';command.posting=true;
    reconcileCommands(view);
    const ctx=context;
    view.submissions=view.submissions.then(async()=>{
      try {
        // The command already belongs to this workspace, even if the operator
        // navigated away. Its server authorization is still checked at enqueue.
        if(ctx!==context||ctx.abort.signal.aborted)return;
        const result=await chatApi(ctx,{}, {thread:view.id,request:command.id,text:command.text},ctx.abort.signal);
        command.status=result.status;
      }catch(e){
        if([400,403,404,409,503].includes(e.status))command.status='cancelled';
      }finally{
        command.posting=false;
        if(view.isCurrent())reconcileCommands(view);
      }
    });
  }
  function send(view) {
    const text=view.input.value.trim();
    if(!view.isCurrent()||!view.allowed||!text)return;
    const command={id:crypto.randomUUID(),text,status:'posting'};
    view.commands.push(command);
    view.input.value='';
    try{sessionStorage.removeItem(pendingKey(view)+'-draft');}catch{}
    updateComposer(view,view.allowed);
    queueCommand(view,command);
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
  function open(row) {
    if(chat?.id===row.thread){void markVisibleRead(chat);return;}
    window.tenantOperator.closeDialog(false,true);
    if(!context)return;
    const view=chat={id:row.thread,messages:[],readThrough:0,commands:[],submissions:Promise.resolve(),abort:new AbortController()};
    view.isCurrent=()=>chat===view&&!view.abort.signal.aborted;
    byId('operatorWorkspace').dataset.selected='true';byId('operatorDialogs').dataset.conversationOpen='true';
    const back=node('button','‹','operator-back-to-list');back.type='button';back.dataset.operatorBack='';
    back.setAttribute('aria-label',labels().back);back.title=labels().back;
    const header=byId('operatorConversationHeader');
    const title=node('div','','operator-conversation-head-copy'), identity=node('div','','operator-dialog-head');
    const name=node('strong',row.title||row.thread,'operator-dialog-title operator-dialog-title-text');
    const subtitle=node('div','','operator-dialog-head-secondary'),companyName=node('span');
    view.lifecycle=node('small','','operator-agent-label');
    subtitle.append(node('span','TikTok','operator-channel-label'),view.lifecycle,companyName);
    identity.append(name,subtitle);title.append(identity);
    header.replaceChildren(back,node('span','TT','operator-row-avatar'),title);
    const body=node('section','','operator-chat-main'), shell=node('section','','operator-dialog-shell');
    shell.dataset.tiktokChat='';
    const layout=node('div','','operator-dialog-body'), scroll=node('div','','operator-chat-scrollarea');
    const tools=node('div','','operator-history-tools');
    view.earlier=node('button','Загрузить раньше','outline');view.earlier.hidden=true;
    view.earlier.onclick=()=>refreshHistory(view,true);
    view.log=node('div','','operator-chat-history');view.log.setAttribute('role','log');
    view.log.setAttribute('aria-live','off');
    view.pendingHost=node('div');view.pendingHost.dataset.tiktokPending='';view.log.append(view.pendingHost);
    view.jump=node('button',labels().new+' ↓','outline');view.jump.type='button';view.jump.hidden=true;
    view.jump.onclick=()=>{view.log.scrollTop=view.log.scrollHeight;view.jump.hidden=true;void markVisibleRead(view);};
    view.log.onscroll=()=>{if(atBottom(view.log)){view.jump.hidden=true;void markVisibleRead(view);}};
    tools.append(view.earlier);scroll.append(tools,view.log,view.jump);
    view.error=node('p','','operator-error');view.error.setAttribute('role','alert');
    view.commandStatus=node('div','','operator-error');
    view.commandStatus.dataset.tiktokCommandStatus='';
    const form=node('form','','operator-composer');
    view.entry=node('div','','operator-accept-action');view.entry.dataset.tiktokEntry='';
    view.input=node('textarea');view.input.rows=1;view.input.maxLength=6000;view.input.placeholder=labels().write;
    view.input.setAttribute('aria-label',labels().write);
    view.input.oninput=()=>{
      try{sessionStorage.setItem(pendingKey(view)+'-draft',view.input.value);}catch{}
      updateComposer(view,view.allowed);
    };
    view.input.onkeydown=event=>{
      if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&!window.matchMedia?.('(max-width:900px)').matches){
        event.preventDefault();send(view);
      }
    };
    view.send=node('button','↑','primary');view.send.type='submit';view.send.dataset.tiktokSend='';
    view.send.setAttribute('aria-label',labels().send);view.send.title=labels().send;
    try{
      const saved=JSON.parse(sessionStorage.getItem(pendingKey(view)));
      if(Array.isArray(saved))view.commands=saved;
      else if(saved?.id)view.commands=[{...saved,status:'posting'}];
      view.input.value=sessionStorage.getItem(pendingKey(view)+'-draft')||'';
    }catch{}
    const actions=node('div','','operator-composer-actions');
    view.work=node('div','','operator-active-lifecycle-actions');
    actions.append(view.work,view.send);
    form.onsubmit=event=>{event.preventDefault();send(view);};form.append(view.entry,view.input,actions);
    view.canReplyKnown=row.can_reply===true;
    updateComposer(view,view.canReplyKnown);
    if(context.source){
      const phoneLabels=({ru:['Показать телефон','Телефон не указан','Телефон пока недоступен. Повторите позже.'],az:['Telefonu göstər','Telefon göstərilməyib','Telefon hazırda əlçatan deyil. Yenidən cəhd edin.'],en:['Show phone','No phone provided','Phone unavailable. Try again later.']})[window.tenantI18n?.language]||['Показать телефон','Телефон не указан','Телефон пока недоступен. Повторите позже.'];
      const show=node('button',phoneLabels[0],'outline');show.type='button';
      const phone=node('span');phone.setAttribute('role','status');
      const actions=node('div','','operator-actions');
      show.onclick=async()=>{
        show.disabled=true;
        actions.replaceChildren();phone.textContent='…';
        try{
          const result=await chatApi(context,{phone:'1'},{thread:view.id},view.abort.signal);
          if(chat===view){
            phone.textContent=result.available?result.phone:phoneLabels[1];
            if(result.available&&result.can_save_contact)contactOptions(view,row,result.phone,actions);
          }
        }catch{if(chat===view)phone.textContent=phoneLabels[2];}
        finally{if(chat===view)show.disabled=false;}
      };
      title.append(actions);header.append(show,phone);

      const panel=node('details');panel.dataset.tiktokCompany='';panel.open=!window.matchMedia?.('(max-width:900px)').matches;
      view.companyHost=node('div');
      panel.append(node('summary',labels().company),view.companyHost);layout.append(body,panel);
    }
    if(context.source&&window.tenantTaskFlow){
      const flow=window.tenantTaskFlow;
      const source={kind:'dialog',provider:'tiktok',channel_id:context.source,conversation_id:view.id};
      const related=node('div','','operator-actions');
      const current=view.isCurrent;
      const loadTasks=async()=>{
        if(!current())return;
        try{
          const result=await flow.readLinkedTasks(source);
          if(!current())return;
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
            if(await flow.createFromDialog(current,source,loadTasks)===false&&current())view.error.textContent=flow.labels().unavailable;
          }catch{if(current())view.error.textContent=flow.labels().unavailable;}
          finally{if(current())create.disabled=false;}
        };
        header.append(create);
      }
      body.append(related);void loadTasks();
    }
    workControls(view,row,context.readOnly);
    body.append(scroll,view.error,view.commandStatus,form);
    if(!layout.contains(body))layout.append(body);
    shell.append(layout);
    byId('operatorConversationContent').replaceChildren(shell);
    if(view.companyHost)window.tenantDialogueCompany?.mount({
      host:view.companyHost,nameHost:companyName,route:{provider:'tiktok',lead_id:'0',channel_id:context.source,conversation_id:row.thread},
      member:context.member,isCurrent:view.isCurrent,multiCompany:true,selectionOnly:true
    });
    reconcileCommands(view);
    draw();void refreshHistory(view);void receipt(view);
  }
  async function poll() {
    const ctx=context;
    if(!ctx || loading)return;
    if (!document.hidden && byId('view-dialogs')?.classList.contains('active')) {
      loading=true;
      try {
        const state=await chatApi(ctx,ctx.source?{workspace:'1'}:{account:'1'},null,ctx.abort.signal);
        const rows=[];
        if(['connected','sync_error','resuming'].includes(state.state)){
          let page;
          do {
            page=await chatApi(ctx,{limit:'100',...(rows.length?{after:rows.at(-1).thread}:{})},null,ctx.abort.signal);
            ctx.readOnly=page.read_only===true;rows.push(...page.dialogs);
          } while(page.dialogs.length===100);
        }
        if(ctx!==context)return;
        rows.sort((a,b)=>Number(!!b.unread)-Number(!!a.unread)||(a.inbox_rank??Infinity)-(b.inbox_rank??Infinity));
        const previous=new Map(ctx.rows.map(row=>[row.thread,row.last_incoming_id]));
        if(ctx.hasSnapshot)for(const row of rows){
          if(row.last_incoming_id&&previous.get(row.thread)!==row.last_incoming_id)
            window.tenantOperator?.soundTikTokIncoming?.(ctx.source,row.thread,row.last_incoming_id);
        }
        ctx.hasSnapshot=true;
        ctx.rows=rows;ctx.error=state.state==='sync_error'?'TikTok · часть истории пока недоступна':'';
        if(chat) {
          const current=rows.find(row=>row.thread===chat.id);
          if(!current) window.tenantOperator.closeDialog(false,true);
          else if(!chat.transitioning&&(!chat.workState||current.revision>=chat.workState.revision)){
            workControls(chat,current,ctx.readOnly);
            chat.canReplyKnown=current.can_reply===true||chat.canReplyKnown;
            updateComposer(chat,current.can_reply===true);
          }
        }
        draw();updateUnreadCount();
      } catch(e) {if(ctx===context){
        if([401,403,404].includes(e.status)){reset();return;}
        ctx.error='Список TikTok временно недоступен';draw();
      }}
      finally {if(ctx===context)loading=false;}
      if(ctx===context && chat) {const view=chat;await receipt(view);if(view===chat)await refreshHistory(view);
        if(view===chat && view.awaitingEarlier)await refreshHistory(view,true);}
    }
    if(ctx===context){clearTimeout(timer);timer=setTimeout(poll,5000);}
  }
  function mount(member, allowed, search, source=null, queue="all", own=false) {
    if(!allowed || !member || !byId('view-dialogs')?.classList.contains('active')) {if(context)reset();return;}
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source]);
    if(context?.key!==key){reset();context={key,member,source,queue,own,rows:[],search:'',abort:new AbortController()};void poll();}
    context.queue=queue;context.own=own;context.search=search.toLowerCase();byId('operatorRows')?.append(host);draw();
  }
  for(const name of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(name,()=>{reset();updateUnreadCount();});
  document.addEventListener('tenant-view',e=>{if(e.detail?.view!=='dialogs')reset();});
  window.tenantTikTokDialogs={api,mount,close,reset};
})();
