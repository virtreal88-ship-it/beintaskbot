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
  const style=node('style','#operatorRows:has([data-tiktok-dialogs] button)>.operator-conversation-placeholder{display:none}');
  document.head.append(style);
  const statuses = {queued:'В очереди', sending:'Отправляется', submitted:'Передано в веб-клиент TikTok',
    accepted:'Исходящее подтверждено TikTok', unknown:'TikTok не подтвердил отправку. Проверьте историю. Автоповтор выключен.', cancelled:'Отправка отменена до подтверждения. Текст сохранён в поле ответа.'};
  const workCopy = {
    ru:{waiting:'Ожидает',accepted:'В работе',closed:'Завершён',dismissed:'Не требует ответа',accept:'Принять',close:'Завершить',dismiss:'Не требует ответа',changed:'Состояние диалога изменилось. Обновите историю.'},
    az:{waiting:'Gözləyir',accepted:'İşdədir',closed:'Tamamlanıb',dismissed:'Cavab tələb etmir',accept:'Qəbul et',close:'Tamamla',dismiss:'Cavab tələb etmir',changed:'Dialoqun vəziyyəti dəyişdi. Tarixçəni yeniləyin.'},
    en:{waiting:'Waiting',accepted:'In progress',closed:'Completed',dismissed:'No reply needed',accept:'Accept',close:'Complete',dismiss:'No reply needed',changed:'Conversation changed. Refresh its history.'}
  };
  const words=()=>workCopy[window.tenantI18n?.language]||workCopy.ru;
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
    view.work.replaceChildren(node('small',words()[row.state]||''));
    const actions=readOnly?[]:row.state==='accepted'?
      (row.operator===String(context.member.telegram_id)?['close']:[]):row.state==='waiting'?['accept','dismiss']:['accept'];
    for(const action of actions) {
      const button=node('button',words()[action],'outline'); button.type='button';
      button.dataset.tiktokWork=action;
      button.disabled=!!view.transitioning;
      button.onclick=async()=>{
        if(view.transitioning||chat!==view)return;
        view.transitioning=true;for(const b of view.work.querySelectorAll('button'))b.disabled=true;
        try {
          const value=await chatApi(context,{work:'1'},{thread:view.id,action,revision:row.revision},view.abort.signal);
          if(chat===view){Object.assign(row,value);workControls(view,row,readOnly);}
        }catch(e){if(chat===view)view.error.textContent=e.status===409?words().changed:e.message;}
        finally{view.transitioning=false;if(chat===view)void poll();}
      };
      view.work.append(button);
    }
  }
  function close() {
    if (chat) {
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
      button.append(node('span','TT','operator-row-avatar'));
      const body=node('span','','operator-row-body');
      body.append(node('b',row.title||row.thread,'operator-row-title'),node('small',row.preview?'TikTok · '+row.preview:'TikTok','operator-row-sub'));
      if(context.source&&row.state)body.append(node('small',words()[row.state],'operator-row-status'));
      button.append(body); button.onclick=()=>open(row); host.append(button);
    }
    if (context.error) host.append(node('small',context.error));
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
      if(result.work)workControls(view,result.work,result.read_only);
      const latest=result.messages;
      if (older || !view.messages.length) view.earlier.hidden=latest.length<50 && !result.earlier_available;
      if(older)view.awaitingEarlier=result.earlier_pending===true;
      const seen=new Set(view.messages.map(row=>row.message));
      const fresh=latest.filter(row=>!seen.has(row.message));
      const fragment=document.createDocumentFragment();
      for (const row of fresh) {
        const bubble=node('article',row.body,'operator-message');
        bubble.dataset.messageId=row.message;
        bubble.dataset.direction=row.outgoing?'outgoing':'incoming';
        bubble.append(node('small','@'+row.sender)); fragment.append(bubble);
      }
      const log=view.log, height=log.scrollHeight, atEnd=log.scrollTop+log.clientHeight>=height-20;
      if (older) { view.messages.unshift(...fresh);log.prepend(fragment);log.scrollTop+=log.scrollHeight-height; }
      else { view.messages.push(...fresh);log.append(fragment);if(atEnd)log.scrollTop=log.scrollHeight; }
      view.error.textContent='';
      if(older && view.awaitingEarlier)view.error.textContent='Запрошена более ранняя история TikTok.';
      else if(older && !latest.length && result.earlier_available)view.error.textContent='Более ранняя история пока недоступна.';
    } catch(e) { if(view===chat)view.error.textContent='Не удалось загрузить историю TikTok. '+e.message; }
    finally {view.busy=false;}
  }
  function pendingKey(view) {
    return JSON.stringify(['tiktok-command',context.member.tenant_id,context.member.telegram_id,view.id]);
  }
  async function receipt(view) {
    const command=view.pending;
    if (!command || view.posting) return;
    try {
      const result=await chatApi(context,{request:command.id},null,view.abort.signal);
      if(chat!==view || command!==view.pending)return;
      view.status.textContent=statuses[result.status]||result.status;
      if (['accepted','submitted','cancelled','unknown'].includes(result.status)) {
        sessionStorage.removeItem(pendingKey(view));view.pending=null;
        if(result.status==='accepted'||result.status==='submitted')view.input.value='';
      }
      view.send.disabled=!view.allowed || !!view.pending;
      view.input.disabled=!!view.pending;
    } catch(e) {
      if(chat===view && e.status===404) {
        view.status.textContent='Запрос ещё не зарегистрирован. Можно повторить с тем же ID.';
        view.send.disabled=!view.allowed;
      }
    }
  }
  async function send(view) {
    if(view!==chat || !view.allowed || view.posting || !view.input.value.trim()) return;
    view.posting=true;view.send.disabled=true;view.input.disabled=true;
    try {
      view.pending ||= {id:crypto.randomUUID(),text:view.input.value};
      sessionStorage.setItem(pendingKey(view),JSON.stringify(view.pending));
      const result=await chatApi(context,{}, {thread:view.id,request:view.pending.id,text:view.pending.text},view.abort.signal);
      if(chat===view)view.status.textContent=statuses[result.status]||result.status;
    } catch(e) {
      if(chat===view) {
        view.status.textContent='Не удалось передать команду. '+e.message;
        if ([400,403,404,409].includes(e.status)) {
          sessionStorage.removeItem(pendingKey(view));view.pending=null;view.input.disabled=false;
        }
        view.send.disabled=!view.allowed;
      }
    } finally { view.posting=false; }
    if (chat===view) await receipt(view);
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
    window.tenantOperator.closeDialog(false,true);
    if(!context)return;
    const view=chat={id:row.thread,messages:[],allowed:row.can_reply===true,abort:new AbortController()};
    view.isCurrent=()=>chat===view&&!view.abort.signal.aborted;
    byId('operatorWorkspace').dataset.selected='true';byId('operatorDialogs').dataset.conversationOpen='true';
    const back=node('button','Закрыть','outline');back.type='button';back.onclick=()=>window.tenantOperator.closeDialog(false,true);
    const header=byId('operatorConversationHeader');
    header.replaceChildren(node('strong',(row.title||row.thread)+' · TikTok'),back);
    const body=node('section','','operator-chat-main'), shell=node('div','','operator-dialog-body');
    view.earlier=node('button','Загрузить раньше','outline');view.earlier.hidden=true;
    view.earlier.onclick=()=>refreshHistory(view,true);
    view.log=node('div','','operator-chat-history');view.log.setAttribute('role','log');
    view.status=node('small');view.status.setAttribute('role','status');
    view.error=node('small');view.error.setAttribute('role','alert');
    const form=node('form','','operator-composer');
    view.input=node('textarea');view.input.maxLength=6000;view.input.placeholder='Ответ в TikTok';
    view.send=node('button','Отправить','primary');view.send.type='submit';view.send.disabled=!view.allowed;
    try {view.pending=JSON.parse(sessionStorage.getItem(pendingKey(view)));}catch{}
    if(view.pending){view.input.value=view.pending.text;view.input.disabled=true;view.send.disabled=true;}
    form.onsubmit=event=>{event.preventDefault();void send(view);};form.append(view.input,view.send);
    if (!view.allowed) {view.input.disabled=true;view.status.textContent='Отправка доступна только тестовому собеседнику.';}
    if(context.source){
      const labels=({ru:['Показать телефон','Телефон не указан','Телефон пока недоступен. Повторите позже.'],az:['Telefonu göstər','Telefon göstərilməyib','Telefon hazırda əlçatan deyil. Yenidən cəhd edin.'],en:['Show phone','No phone provided','Phone unavailable. Try again later.']})[window.tenantI18n?.language]||['Показать телефон','Телефон не указан','Телефон пока недоступен. Повторите позже.'];
      const show=node('button',labels[0],'outline');show.type='button';
      const phone=node('span');phone.setAttribute('role','status');
      const actions=node('div','','operator-actions');
      show.onclick=async()=>{
        show.disabled=true;
        actions.replaceChildren();phone.textContent='…';
        try{
          const result=await chatApi(context,{phone:'1'},{thread:view.id},view.abort.signal);
          if(chat===view){
            phone.textContent=result.available?result.phone:labels[1];
            if(result.available&&result.can_save_contact)contactOptions(view,row,result.phone,actions);
          }
        }catch{if(chat===view)phone.textContent=labels[2];}
        finally{if(chat===view)show.disabled=false;}
      };
      header.append(show,phone,actions);
    }
    view.work=node('div','','operator-actions');
    if(context.source&&window.tenantTaskFlow){
      const flow=window.tenantTaskFlow;
      const source={kind:'dialog',provider:'tiktok',channel_id:context.source,conversation_id:view.id};
      const related=node('div','','operator-actions');
      const current=()=>chat===view&&!view.abort.signal.aborted;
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
    if(context.source&&!view.allowed)view.status.textContent='';
    body.append(view.work,view.earlier,view.log,view.error,view.status,form);shell.append(body);
    byId('operatorConversationContent').replaceChildren(shell);draw();void refreshHistory(view);void receipt(view);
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
        rows.sort((a,b)=>(a.inbox_rank??Infinity)-(b.inbox_rank??Infinity));
        ctx.rows=rows;ctx.error=state.state==='sync_error'?'TikTok · часть истории пока недоступна':'';
        if(chat) {
          const current=rows.find(row=>row.thread===chat.id);
          if(!current) window.tenantOperator.closeDialog(false,true);
          else if(chat.allowed!==current.can_reply) {
            chat.allowed=current.can_reply===true;
            chat.input.disabled=!chat.allowed||!!chat.pending;
            chat.send.disabled=!chat.allowed||!!chat.pending;
            if(!chat.pending)chat.status.textContent=chat.allowed?'':'Отправка недоступна.';
          }
        }
        draw();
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
  for(const name of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(name,reset);
  document.addEventListener('tenant-view',e=>{if(e.detail?.view!=='dialogs')reset();});
  window.tenantTikTokDialogs={api,mount,close,reset};
})();
