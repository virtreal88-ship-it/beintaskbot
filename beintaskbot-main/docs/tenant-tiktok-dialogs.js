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
    accepted:'Исходящее подтверждено TikTok', unknown:'Результат неизвестен. Автоповтор выключен.', cancelled:'Отменено'};
  function close() {
    if (chat) chat.abort.abort();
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
    for (const row of context.rows.filter(r=>(r.title+' '+r.thread).toLowerCase().includes(context.search))) {
      const button=node('button','','operator-row');
      button.type='button'; button.setAttribute('role','option');
      button.setAttribute('aria-selected',String(chat?.id===row.thread));
      button.append(node('span','TT','operator-row-avatar'));
      const body=node('span','','operator-row-body');
      body.append(node('b',row.title||row.thread,'operator-row-title'),node('small',row.preview?'TikTok · '+row.preview:'TikTok','operator-row-sub'));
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
      else if (view.messages.length) params.after=view.messages.at(-1).sequence;
      const result=await api(context.member,params,null,view.abort.signal);
      if (view!==chat) return;
      const latest=result.messages;
      if (older || !view.messages.length) view.earlier.hidden=latest.length<50;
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
      const result=await api(context.member,{request:command.id},null,view.abort.signal);
      if(chat!==view || command!==view.pending)return;
      view.status.textContent=statuses[result.status]||result.status;
      if (['accepted','submitted','cancelled','unknown'].includes(result.status)) {
        sessionStorage.removeItem(pendingKey(view));view.pending=null;view.input.value='';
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
      const result=await api(context.member,{}, {thread:view.id,request:view.pending.id,text:view.pending.text},view.abort.signal);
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
  function open(row) {
    window.tenantOperator.closeDialog(false,true);
    if(!context)return;
    const view=chat={id:row.thread,messages:[],allowed:row.can_reply===true,abort:new AbortController()};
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
    body.append(view.earlier,view.log,view.error,view.status,form);shell.append(body);
    byId('operatorConversationContent').replaceChildren(shell);draw();void refreshHistory(view);void receipt(view);
  }
  async function poll() {
    const ctx=context;
    if(!ctx || loading)return;
    if (!document.hidden && byId('view-dialogs')?.classList.contains('active')) {
      loading=true;
      try {
        const state=await api(ctx.member,{account:'1'},null,ctx.abort.signal);
        const rows=[];
        if(['connected','sync_error','resuming'].includes(state.state)){
          let page;
          do {
            page=await api(ctx.member,{limit:'100',...(rows.length?{after:rows.at(-1).thread}:{})},null,ctx.abort.signal);
            rows.push(...page.dialogs);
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
      if(ctx===context && chat) {const view=chat;await receipt(view);if(view===chat)await refreshHistory(view);}
    }
    if(ctx===context){clearTimeout(timer);timer=setTimeout(poll,5000);}
  }
  function mount(member, allowed, search) {
    if(!allowed || !member || !byId('view-dialogs')?.classList.contains('active')) {if(context)reset();return;}
    const key=JSON.stringify([member.tenant_id,member.telegram_id]);
    if(context?.key!==key){reset();context={key,member,rows:[],search:'',abort:new AbortController()};void poll();}
    context.search=search.toLowerCase();byId('operatorRows')?.append(host);draw();
  }
  for(const name of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(name,reset);
  document.addEventListener('tenant-view',e=>{if(e.detail?.view!=='dialogs')reset();});
  window.tenantTikTokDialogs={api,mount,close,reset};
})();
