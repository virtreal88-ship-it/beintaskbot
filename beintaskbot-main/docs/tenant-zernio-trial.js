/* Scoped owner pilot in the existing CRM panes. Never falls back to the Gateway. */
(() => {
  const id = name => document.getElementById(name);
  const prefix = '/api/platform/integrations/tiktok/zernio/';
  const labels = {
    ru: ['Назад к диалогам','Обновить','Загрузить ещё','TikTok: только просмотр','Здесь показаны только полученные сообщения и комментарии.','Пока нет данных.','Данные недоступны.','Ответы','Вложение недоступно'],
    az: ['Dialoqlara qayıt','Yenilə','Daha çox göstər','TikTok: yalnız baxış','Burada yalnız alınmış mesajlar və şərhlər göstərilir.','Hələ məlumat yoxdur.','Məlumat əlçatan deyil.','Cavablar','Qoşma əlçatan deyil'],
    en: ['Back to dialogues','Refresh','Load more','TikTok: read only','Only received messages and comments appear here.','Nothing received yet.','Data unavailable.','Replies','Attachment unavailable'],
  };
  const words = () => labels[window.tenantI18n?.language] || labels.ru;
  function el(tag, value = '', cls = '') {
    const result = document.createElement(tag);
    result.textContent = value;
    if (cls) result.className = cls;
    return result;
  }
  function button(value, click, css = 'outline') {
    const result = el('button', value, css);
    result.type = 'button'; result.onclick = click;
    return result;
  }
  function date(value) {
    const stamp = new Date(value);
    return Number.isFinite(+stamp) && value ? stamp.toLocaleString() : '';
  }
  function valid(member, source) {
    return member?.role === 'owner' && member.active !== false && member.tenant_id
      && /^\d{1,19}$/.test(String(member.telegram_id || ''))
      && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(source || '');
  }
  async function get(context, kind, values, signal = context.abort.signal) {
    const query = new URLSearchParams({expected_tenant_id:context.member.tenant_id,
      expected_user_id:context.member.telegram_id,channel_id:context.source});
    for (const [key,value] of Object.entries(values)) {
      if (value != null) query.set(key, typeof value === 'object' ? JSON.stringify(value) : value);
    }
    const response = await fetch(prefix + kind + '?' + query,
      {method:'GET',credentials:'same-origin',cache:'no-store',signal,redirect:'error'});
    if (!response.ok) throw Object.assign(new Error('Zernio pilot read unavailable'),{status:response.status});
    return response.json();
  }
  const host = el('div');
  host.dataset.tiktokDialogs = '';
  host.dataset.zernioTrialRows = '';
  let state, chat;
  function close() {
    if (!chat) return;
    chat.abort.abort();
    clearTimeout(chat.refresh);
    clearTimeout(chat.expiry);
    chat = null;
  }
  function reset() {
    const opened = chat;
    close();
    state?.abort.abort(); state = null;
    host.replaceChildren(); host.remove();
    if (opened && id('operatorConversationContent')?.contains(opened.shell))
      window.tenantOperator?.closeDialog(false,true,true);
  }
  const still = ctx => state === ctx && !ctx.abort.signal.aborted;
  function item(label, clicked, extra = '') {
    const row = button('', clicked, 'operator-row');
    row.append(el('span', label), el('small', extra));
    return row;
  }
  function draw(ctx) {
    if (!still(ctx)) return;
    ctx.elements ||= {hint:el('small'),status:el('p'),rows:new Map(),
      refresh:button('',()=>list(ctx,null)),more:button('',()=>{if(ctx.next)void list(ctx,ctx.next);})};
    const {hint,status,rows,refresh,more}=ctx.elements;
    const set=(node,value)=>{if(node.textContent!==value)node.textContent=value;};
    set(hint,words()[3]); set(refresh,words()[1]); set(more,words()[2]);
    const visible=[...ctx.rows.values()].filter(row=>(row.title||row.thread).toLowerCase().includes(ctx.search));
    const needed=[hint];
    if(ctx.failed || !visible.length&&!ctx.loading){
      set(status,words()[ctx.failed?6:5]); needed.push(status);
    }
    for(const {thread} of visible){
      const row=ctx.rows.get(thread);
      let link=rows.get(thread);
      if(!link){
        link=item('',()=>{const current=ctx.rows.get(thread);if(current)open(ctx,current);});
        rows.set(thread,link);
      }
      set(link.firstElementChild,row.title||thread); set(link.lastElementChild,date(row.last_message_at));
      const stamp=row.last_message_at||'';
      if(link.dataset.listMessageAt!==stamp)link.dataset.listMessageAt=stamp;
      needed.push(link);
    }
    for(const thread of rows.keys())if(!ctx.rows.has(thread))rows.delete(thread);
    needed.push(refresh); if(ctx.next)needed.push(more);
    const keep=new Set(needed);
    for(const node of [...host.childNodes])if(!keep.has(node))node.remove();
    let slot=host.firstChild;
    for(const node of needed){
      if(node===slot)slot=slot.nextSibling;
      else host.insertBefore(node,slot);
    }
  }
  async function list(ctx, before) {
    if (!still(ctx) || ctx.loading) return;
    ctx.loading = true;
    try {
      const page = await get(ctx, 'dialogs', {before,limit:25});
      if (!still(ctx)) return;
      if (!before) ctx.rows.clear();
      for (const row of page.dialogs) {
        if (typeof row.thread === 'string' && /^[a-f0-9]{64}$/.test(row.journal_source_revision))
          ctx.rows.set(row.thread, row);
      }
      ctx.next=page.next_before;
      ctx.failed=false;
    } catch (err) {
      if (!still(ctx)) return;
      ctx.failed=true; ctx.rows.clear(); ctx.next=null;
      if ([401,403,404,409].includes(err.status) && chat) window.tenantOperator?.closeDialog(false,true,true);
    } finally { ctx.loading=false; draw(ctx); }
  }
  function open(ctx, row) {
    if (!still(ctx) || chat?.row.thread === row.thread) return;
    window.tenantOperator.closeDialog(false,true,true);
    if (!still(ctx)) return;
    const header = id('operatorConversationHeader'), content = id('operatorConversationContent');
    if (!header || !content || !id('operatorWorkspace') || !id('operatorDialogs')) return;
    const back=button('‹',event=>{event.stopPropagation();window.tenantOperator.closeDialog(false,true,true);},'operator-back-to-list');
    back.title=back.ariaLabel=words()[0]; back.dataset.operatorBack='';
    window.tenantOperator.renderHistoryHeader(header,{provider:'tiktok',channel_name:'TikTok'},
      {name:row.title||row.thread,phone:''});
    header.prepend(back);
    const shell=el('section','','operator-dialog-shell'), body=el('div','','operator-dialog-body');
    const scroll=el('div','','operator-chat-scrollarea'), log=el('div','','operator-chat-history');
    log.setAttribute('role','log'); log.setAttribute('aria-live','off');
    const status=el('p',words()[4],'operator-conversation-placeholder');
    const earlier=button(words()[2],()=>readHistory(view,'before'));
    earlier.hidden=true;
    const refresh=button(words()[1],()=>readHistory(view,'latest'));
    scroll.append(earlier,log); body.append(scroll); shell.append(status,refresh,body); content.replaceChildren(shell);
    id('operatorWorkspace').dataset.selected='true'; id('operatorDialogs').dataset.conversationOpen='true';
    const view=chat={ctx,row,shell,log,scroll,status,earlier,abort:new AbortController(),nodes:new Map()};
    void readHistory(view,'latest');
  }
  function hideHistory(view) {
    view.log.replaceChildren(); view.nodes.clear(); view.checked=false; view.next=null; view.tail=null; view.earlier.hidden=true;
    view.status.textContent=words()[6];
  }
  async function readHistory(view, direction) {
    if (chat!==view || view.pending || document.hidden) return;
    view.pending=true;
    clearTimeout(view.refresh);
    const older=direction==='before'?view.next:null;
    const after=direction==='after'?view.tail:null;
    try {
      const started=Date.now();
      const page=await get(view.ctx,'dialogs',{thread:view.row.thread,expected_revision:view.row.journal_source_revision,before:older,after,limit:25},
        view.abort.signal);
      if (chat!==view || !still(view.ctx)) return;
      if (Date.now()-started>=15000 || page.thread!==view.row.thread
          || page.journal_source_revision!==view.row.journal_source_revision || page.read_only!==true) {
        hideHistory(view); return;
      }
      const prevHeight=view.scroll.scrollHeight, prevTop=view.scroll.scrollTop;
      const pinned=prevHeight-prevTop-view.scroll.clientHeight<24;
      const replaced=view.nodes.size===0;
      const added=document.createDocumentFragment();
      for(const message of page.messages){
        if(view.nodes.has(message.message))continue;
        const line=el('div','','operator-message');
        line.dataset.direction=message.outgoing===1?'outgoing':'incoming';
        const copy=el('div','','operator-message-bubble');
        copy.append(el('div',message.body || ''));
        if(message.attachments?.length)copy.append(el('small',words()[8]));
        copy.append(el('time',date(message.sent_at))); line.append(copy);
        view.nodes.set(message.message,line); added.append(line);
      }
      if(older){view.log.prepend(added);view.scroll.scrollTop=prevTop+view.scroll.scrollHeight-prevHeight;}
      else {view.log.append(added);if(pinned || !prevHeight)view.scroll.scrollTop=view.scroll.scrollHeight;}
      if(older || !view.checked || replaced){view.next=page.next_before;view.checked=true;}
      if(!older&&page.next_after)view.tail=page.next_after;
      view.moreAfter=page.more_after===true;
      view.burst=view.moreAfter?(view.burst||0)+1:0;
      view.earlier.hidden=!view.next;
      view.status.textContent=words()[4];
      clearTimeout(view.expiry);
      view.grantedUntil=started+15000;
      view.expiry=setTimeout(()=>hideHistory(view),Math.max(1,view.grantedUntil-Date.now()));
    } catch(err){
      if(chat===view && [401,403,404,409].includes(err.status))hideHistory(view);
    } finally {
      view.pending=false;
      if(chat===view && !view.abort.signal.aborted)view.refresh=setTimeout(()=>readHistory(view,view.tail?'after':'latest'),view.moreAfter&&view.burst<3?100:10000);
    }
  }
  function mount(member,source,search) {
    if(!valid(member,source) || !id('view-dialogs')?.classList.contains('active')){if(state)reset();return;}
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source]);
    if(state?.key!==key){reset();state={member,source,key,rows:new Map(),abort:new AbortController()};}
    state.search=String(search||'').toLowerCase();
    if(host.parentElement!==id('operatorRows'))id('operatorRows')?.append(host);
    if(!state.started){state.started=true;void list(state,null);} else draw(state);
  }
  function mountComments(member,source,signal,panel) {
    if(!valid(member,source) || signal.aborted)return;
    const ctx={member,source,abort:new AbortController()};
    signal.addEventListener('abort',()=>ctx.abort.abort(),{once:true});
    const scope=ctx.abort.signal;
    const posts=el('div'), active=el('div');
    let selected=null, version=0, loading=false;
    const postPage=async before=>{
      if(loading||scope.aborted)return; loading=true;
      try{
        const page=await get(ctx,'comments',{before,limit:25});
        if(scope.aborted)return;
        posts.querySelector('[data-zernio-more]')?.remove();
        if(!before)posts.replaceChildren();
        for(const row of page.posts){
          const entry=item(row.video,()=>{posts.querySelectorAll('[aria-pressed]').forEach(b=>b.setAttribute('aria-pressed',String(b===entry)));
            selected=row;version++;active.replaceChildren();
            panel.select({focus:true}); void branch(row,active,null,null,version);
          },date(row.observed_at));
          entry.setAttribute('aria-pressed','false'); posts.append(entry);
        }
        if(!posts.children.length)posts.append(el('p',words()[5]));
        if(page.next_before){const more=button(words()[2],()=>postPage(page.next_before));more.dataset.zernioMore='';posts.append(more);}
      }catch{if(!scope.aborted){posts.replaceChildren(el('p',words()[6]));active.replaceChildren();}}finally{loading=false;}
    };
    const branch=async (row,target,parent,after,stamp)=>{
      if(scope.aborted||selected!==row||stamp!==version)return;
      try{
        const page=await get(ctx,'comments',{post:row.video,expected_source_revision:row.source_revision,parent,after,limit:10});
        if(scope.aborted||selected!==row||stamp!==version)return;
        target.querySelector(':scope > [data-zernio-more]')?.remove();
        if(!after)target.replaceChildren();
        for(const comment of page.comments){
          const line=el('div','','operator-message'), copy=el('div','','operator-message-bubble');
          const children=el('div'); children.hidden=true;
          let loaded=false;
          copy.append(el('div',comment.text || ''),el('time',date(comment.created_at)),
            button(words()[7],()=>{children.hidden=!children.hidden;if(!loaded&&!children.hidden){loaded=true;void branch(row,children,comment.comment,null,stamp);}}),children);
          line.append(copy); target.append(line);
        }
        if(!target.children.length)target.append(el('p',words()[5]));
        if(page.next_after){const more=button(words()[2],()=>branch(row,target,parent,page.next_after,stamp));more.dataset.zernioMore='';target.append(more);}
      }catch{if(!scope.aborted&&selected===row&&stamp===version)active.replaceChildren(el('p',words()[6]));}
    };
    panel.list.append(el('small',words()[3]),button(words()[1],()=>postPage(null)),posts);
    panel.detail.append(el('p',words()[4]),active);
    for(const event of ['tenant-auth-pending','tenant-auth-invalid'])
      document.addEventListener(event,()=>{ctx.abort.abort();posts.replaceChildren();active.replaceChildren();},{signal:scope});
    void postPage(null);
  }
  for(const event of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(event,reset);
  document.addEventListener('tenant-view', e=>{if(e.detail?.view!=='dialogs')reset();});
  document.addEventListener('visibilitychange',()=>{
    if(!chat)return;
    if(!document.hidden){
      if(Date.now()>=(chat.grantedUntil||0))hideHistory(chat);
      void readHistory(chat,chat.tail?'after':'latest');
    }
  });
  window.tenantZernioTrial={mount,mountComments,close,reset,hasActiveChat:()=>!!chat};
})();
