/* Scoped Zernio pilot in the existing CRM panes. Never falls back to the Gateway. */
(() => {
  const id = name => document.getElementById(name);
  const prefix = '/api/platform/integrations/tiktok/zernio/';
  const labels = {
    ru: ['Назад к диалогам','Обновить','Загрузить ещё','TikTok: только просмотр','Здесь показаны только полученные сообщения и комментарии.','Пока нет данных.','Данные недоступны.','Ответы','Вложение недоступно','Собеседник TikTok','С аккаунта TikTok','Неподдерживаемое сообщение'],
    az: ['Dialoqlara qayıt','Yenilə','Daha çox göstər','TikTok: yalnız baxış','Burada yalnız alınmış mesajlar və şərhlər göstərilir.','Hələ məlumat yoxdur.','Məlumat əlçatan deyil.','Cavablar','Qoşma əlçatan deyil','TikTok həmsöhbəti','TikTok hesabından','Dəstəklənməyən mesaj'],
    en: ['Back to dialogues','Refresh','Load more','TikTok: read only','Only received messages and comments appear here.','Nothing received yet.','Data unavailable.','Replies','Attachment unavailable','TikTok participant','From the TikTok account','Unsupported message'],
  };
  const workLabels = {
    ru: ['Принять диалог','Завершить диалог','Диалог принят','Диалог завершён','Не удалось обновить состояние диалога.','Статус изменился. Проверяем…','Статус диалога обновлён.'],
    az: ['Dialoqu qəbul et','Dialoqu bitir','Dialoq qəbul edildi','Dialoq bitirildi','Dialoqun vəziyyətini yeniləmək mümkün olmadı.','Vəziyyət dəyişib. Yoxlanılır…','Dialoqun vəziyyəti yeniləndi.'],
    en: ['Accept dialogue','Close dialogue','Dialogue accepted','Dialogue closed','Could not update the dialogue status.','The status changed. Checking…','Dialogue status refreshed.'],
  };
  const pilotLabels = {
    ru:['Отправить тестовый ответ','TikTok подтвердил отправку','Отправка не подтверждена. Не отправляйте повторно.'],
    az:['Sınaq cavabını göndər','TikTok göndərişi təsdiqlədi','Göndəriş təsdiqlənməyib. Təkrar göndərməyin.'],
    en:['Send test reply','TikTok accepted the reply','Send not confirmed. Do not resend.'],
  };
  const contactLabels={
    ru:['Номер телефона','Сохранить','Номер сохранён','Не удалось сохранить номер. Обнови данные.'],
    az:['Telefon nömrəsi','Saxla','Nömrə saxlanıldı','Nömrə saxlanılmadı. Məlumatı yeniləyin.'],
    en:['Phone number','Save','Number saved','Could not save the number. Refresh the dialogue.'],
  };
  const contactWords=()=>contactLabels[window.tenantI18n?.language]||contactLabels.ru;
  const internalCommentWords=()=>({
    ru:['Внутренний комментарий','Добавить','Комментарий добавлен','Не удалось добавить комментарий.'],
    az:['Daxili şərh','Əlavə et','Şərh əlavə edildi','Şərhi əlavə etmək mümkün olmadı.'],
    en:['Internal comment','Add','Comment added','Could not add the comment.'],
  }[window.tenantI18n?.language]||['Internal comment','Add','Comment added','Could not add the comment.']);
  const replyLabels={
    ru:['Ответ принят TikTok','Отправка не подтверждена. Повтор пока недоступен.','Ответ не отправлен.'],
    az:['Cavabı TikTok qəbul etdi','Göndəriş təsdiqlənmədi. Təkrar göndərmək hələ mümkün deyil.','Cavab göndərilmədi.'],
    en:['TikTok accepted the reply','Send not confirmed. Resending is unavailable.','Reply was not sent.'],
  };
  const replyWords=()=>replyLabels[window.tenantI18n?.language]||replyLabels.ru;
  const imageLabels={
    ru:['Прикрепить фото','Убрать фото','Выбери одно фото JPG или PNG до 3 МБ.'],
    az:['Şəkil əlavə et','Şəkli sil','3 MB-a qədər bir JPG və ya PNG şəkli seçin.'],
    en:['Attach photo','Remove photo','Choose one JPG or PNG image up to 3 MB.'],
  };
  const imageWords=()=>imageLabels[window.tenantI18n?.language]||imageLabels.ru;
  const pilotWords=()=>pilotLabels[window.tenantI18n?.language]||pilotLabels.ru;
  const directWords = {
    ru:['Отправка в TikTok недоступна','Новый','В работе','Завершён','Не требует ответа'],
    az:['TikTok bu dialoqdan göndərməyə icazə vermədi','Yeni','İcradadır','Tamamlanıb','Cavab tələb etmir'],
    en:['TikTok sending is unavailable for this conversation','New','In progress','Closed','No reply needed'],
  };
  const directStyle=document.createElement('style');
  directStyle.textContent=`
    [data-zernio-trial-rows]>p,[data-zernio-trial-rows]>button:not(.operator-row){order:10000}
    [data-zernio-direct] #operatorCompanyPanel[open]{position:fixed;inset:0 0 0 auto;margin:0;width:min(420px,100vw);height:100dvh;max-height:100dvh;border-left:1px solid var(--line);border-radius:0;z-index:1100;box-shadow:-8px 0 30px #0003}
    [data-zernio-direct] #operatorCompanyPanel::backdrop{background:#13223455}
    [data-zernio-direct] .operator-history-tools{flex-wrap:wrap;min-width:0;padding:4px 10px}
    [data-zernio-direct] .zernio-direct-notice{flex:1 1 100%;min-width:0;white-space:normal;overflow-wrap:anywhere;margin:0}
    [data-zernio-direct] .zernio-direct-notice[hidden]{display:none}
    [data-zernio-direct] .operator-composer .operator-social-direct-field{display:grid;grid-template-columns:minmax(0,1fr);border:0;padding:0;background:transparent}
    [data-zernio-direct] .operator-composer .operator-social-direct-field textarea{min-width:0;resize:none;background:transparent;color:var(--ink);border:0;outline:0;box-shadow:none}
    [data-zernio-direct] .operator-composer .operator-social-direct-field textarea:focus,
    [data-zernio-direct] .operator-composer .operator-social-direct-field textarea:focus-visible{border:0!important;outline:0!important;box-shadow:none!important}
    [data-zernio-direct] #operatorCompanyPanel .operator-client-panel-header h2,
    [data-zernio-direct] #operatorCompanyPanel [data-zernio-company] summary{border:0!important;outline:0!important;box-shadow:none!important;background:transparent}
    [data-zernio-direct] #operatorCompanyPanel [data-zernio-create-actions]{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
    [data-zernio-direct] #operatorCompanyPanel [data-zernio-create-actions] button{margin:0}
    [data-zernio-direct] .zernio-internal-comment{display:flex;align-items:flex-end;gap:7px;padding:6px 10px;border-top:1px solid var(--line);background:var(--card)}
    [data-zernio-direct] [data-zernio-compose-footer] .operator-accept-action,
    [data-zernio-direct] [data-zernio-compose-footer] .operator-accept-action>button:not(.primary){
      background:transparent;box-shadow:none
    }
    [data-zernio-direct] .zernio-internal-comment[hidden]{display:none}
    [data-zernio-direct] .operator-compose-modes{display:flex;gap:6px;padding:4px 10px}
    [data-zernio-direct] [data-zernio-compose-footer] .operator-compose-modes>button{
      background:transparent;box-shadow:none;border:0;border-radius:0;border-bottom:2px solid transparent;
      color:var(--muted);padding:4px 2px;min-height:36px
    }
    [data-zernio-direct] [data-zernio-compose-footer] .operator-compose-modes>button[aria-pressed=true]{
      color:var(--brand);border-bottom-color:currentColor
    }
    [data-zernio-direct] .zernio-internal-comment textarea{flex:1;min-width:0;min-height:34px;max-height:96px;resize:vertical;border:0!important;outline:0!important;box-shadow:none!important;background:transparent}
    [data-zernio-direct] .zernio-internal-comment [role=status]{margin:0;font-size:12px;color:var(--muted)}
    [data-zernio-direct] .zernio-system-event{align-self:center;max-width:92%;margin:5px auto;padding:3px 9px;border-radius:8px;background:color-mix(in srgb,var(--paper) 82%,transparent);color:var(--muted);font-size:12px;text-align:center;overflow-wrap:anywhere}
    [data-zernio-direct] .zernio-system-event [data-internal-comment-body]{display:block;margin-top:3px;color:var(--ink);white-space:pre-wrap;overflow-wrap:anywhere;text-align:start}
    [data-zernio-direct] .operator-composer-actions{display:flex;align-items:center;gap:6px;flex-wrap:nowrap;width:100%}
    [data-zernio-direct] .operator-composer-actions button{flex:none}
    [data-zernio-direct] .operator-composer-actions [data-external-draft]{margin-left:auto}
    [data-zernio-direct] .operator-composer-actions:not(:has([data-external-draft]:not([hidden]))) button[type=submit]{margin-left:auto}
    [data-zernio-direct] .operator-active-lifecycle-actions [data-zernio-work]{border:0;background:transparent;color:var(--ink);box-shadow:none}
    [data-zernio-direct] [data-zernio-compose-footer]{flex:0 0 auto;min-width:0;width:100%;max-width:100%;box-sizing:border-box}
    [data-zernio-direct] [data-zernio-compose-footer]>[role=status]{margin:0;padding:4px 10px;width:100%;max-width:100%;box-sizing:border-box;white-space:normal;overflow-wrap:anywhere}
    [data-zernio-direct] [data-zernio-compose-footer]>[role=status][hidden]{display:none}
    @media(max-width:900px){
      [data-zernio-direct] .operator-history-tools button{min-height:44px;max-width:100%;white-space:normal}
    }
  `;
  document.head.append(directStyle);
  const profileLabels = {
    ru:'Открыть профиль в TikTok', az:'TikTok profilini aç', en:'Open TikTok profile',
  };
  const direct = () => directWords[window.tenantI18n?.language] || directWords.ru;
  const listInterval=10000;
  const resumeLabel=()=>({ru:"Начать разговор",az:"Söhbətə başla",en:"Start conversation"})[window.tenantI18n?.language]||"Начать разговор";
  const workWords = () => workLabels[window.tenantI18n?.language] || workLabels.ru;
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
  function verifiedPeer(value) {
    if(value?.verified!==true)return null;
    const raw=typeof value.display_name==='string'?value.display_name.trim():'';
    const display=raw&&raw.length<=100&&!/[\u0000-\u001f\u007f]/.test(raw)?raw:'';
    const username=typeof value.username==='string'?value.username.replace(/^@/,''):'';
    const handle=/^[A-Za-z0-9_][A-Za-z0-9._]{0,63}$/.test(username)?username:'';
    return display||handle?{display,handle}:null;
  }
  const participantName=peer=>peer?.display||(peer?.handle?'@'+peer.handle:words()[9]);
  const setText=(node,value)=>{if(node&&node.textContent!==value)node.textContent=value;};
  function paintWorkBadge(node,state) {
    const index=['waiting','accepted','closed','dismissed'].indexOf(state);
    if(node.hidden!==(index<0))node.hidden=index<0;
    const display=index<0?'none':'';
    if(node.style.display!==display)node.style.display=display;
    if(index<0)delete node.dataset.lifecycleState;
    else if(node.dataset.lifecycleState!==state)node.dataset.lifecycleState=state;
    setText(node,index<0?'':direct()[index+1]);
  }
  function valid(member, source, staff=false) {
    return (staff?member?.active===true&&member.role!=='owner':member?.role==='owner'&&member.active!==false)
      && member.tenant_id
      && /^\d{1,19}$/.test(String(member.telegram_id || ''))
      && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(source || '');
  }
  async function get(context, kind, values, signal = context.abort.signal) {
    const query = new URLSearchParams({expected_tenant_id:context.member.tenant_id,
      expected_user_id:context.member.telegram_id,channel_id:context.source});
    for (const [key,value] of Object.entries(values)) {
      if (value != null) query.set(key, typeof value === 'object' ? JSON.stringify(value) : value);
    }
    const path=context.staff&&kind==='dialogs'?'dialogs/staff':kind;
    const response = await fetch(prefix + path + '?' + query,
      {method:'GET',credentials:'same-origin',cache:'no-store',signal,redirect:'error'});
    if (!response.ok) throw Object.assign(new Error('Zernio pilot read unavailable'),{status:response.status});
    return response.json();
  }
  const host = el('div');
  host.dataset.tiktokDialogs = '';
  host.dataset.zernioTrialRows = '';
  let state, chat;
  const drafts=new Map(), readingPositions=new Map(), unconfirmed=new Set();
  function close(revalidate=true) {
    if (!chat) return;
    const ctx=chat.ctx,box=chat.scroll;
    if(chat.checked&&chat.grantedUntil>Date.now()&&box.scrollHeight-box.clientHeight-box.scrollTop>=24){
      const top=box.getBoundingClientRect().top;
      const anchor=[...chat.nodes].find(([,node])=>node.getBoundingClientRect().bottom>top);
      if(anchor){
        readingPositions.delete(chat.draftKey);
        readingPositions.set(chat.draftKey,{id:anchor[0],offset:anchor[1].getBoundingClientRect().top-top});
        if(readingPositions.size>50)readingPositions.delete(readingPositions.keys().next().value);
      }
    }else if(chat.checked)readingPositions.delete(chat.draftKey);
    chat.companyHandle?.clear();
    chat.abort.abort();
    clearTimeout(chat.refresh);
    clearTimeout(chat.expiry);
    chat = null;
    draw(ctx);
    if(revalidate&&still(ctx)&&ctx.staff&&Date.now()>=(ctx.listGrantedUntil||0)&&!document.hidden&&!ctx.loading)
      void list(ctx,null);
  }
  function reset() {
    const opened = chat;
    drafts.clear();unconfirmed.clear();
    close(false);readingPositions.clear();
    if(state){
      clearTimeout(state.listTimer);
      clearTimeout(state.listExpiry);
      state.listRequest?.abort();
      state.abort.abort(); state=null;
    }
    host.replaceChildren(); host.remove();
    window.tenantOperator?.setZernioListCount?.(0,false);
    window.tenantOperator?.setTikTokUnread?.(0);
    if (opened && id('operatorConversationContent')?.contains(opened.shell))
      window.tenantOperator?.closeDialog(false,true,true);
  }
  const still = ctx => state === ctx && !ctx.abort.signal.aborted;
  function item(label, clicked, extra = '') {
    const row = button('', clicked, 'operator-row');
    row.append(el('span', label), el('small', extra));
    return row;
  }
  function paintCompanyPriority(host, data) {
    const html=window.tenantCompanyPriorityBadge?.(data?.new_companies)||'';
    if(host.dataset.companyPriorityMarkup!==html){
      host.innerHTML=html;
      host.dataset.companyPriorityMarkup=html;
    }
    host.hidden=!html;
  }
  function matchesQueueCard(ctx,row){
    const peer=verifiedPeer(row.peer);
    return [participantName(peer),peer?.handle,'TikTok'].filter(Boolean).join(' ').toLowerCase().includes(ctx.search);
  }
  function unreadProjection(scope){
    const ctx=state;
    if(!ctx||ctx.projectionScope!==scope||!ctx.countRows||ctx.failed
        ||ctx.staff&&Date.now()>=(ctx.listGrantedUntil||0))return null;
    return {count:[...ctx.countRows.values()].filter(row=>Number(row.unread_count)>0&&matchesQueueCard(ctx,row)).length,
      complete:ctx.countComplete===true};
  }
  function draw(ctx) {
    if (!still(ctx)) return;
    ctx.elements ||= {status:el('p'),rows:new Map(),
      more:button('',()=>{if(ctx.next)void list(ctx,ctx.next);}),
      refresh:button('',()=>void list(ctx,null))};
    const {status,rows,more,refresh}=ctx.elements;
    const expired=ctx.staff&&ctx.rows.size>0&&!ctx.failed&&Date.now()>=(ctx.listGrantedUntil||0);
    // Keep layout, nodes and scroll while reauthorizing; expired previews are
    // concealed and inert, never treated as a new access grant.
    host.style.visibility=expired?'hidden':'';host.inert=expired;
    if(expired)host.setAttribute('aria-hidden','true');else host.removeAttribute('aria-hidden');

    setText(more,words()[2]);
    const visible=[...ctx.rows.values()].filter(row=>{
      if(ctx.unreadOnly&&!(Number(row.unread_count)>0))return false;
      return matchesQueueCard(ctx,row);
    });
    const needed=[];
    if(ctx.failed || !visible.length&&!ctx.loading){
      const anotherPage=ctx.companyAge&&ctx.next&&!ctx.failed
        ?({ru:'В этой части списка нет совпадений.',az:'Siyahının bu hissəsində uyğun dialoq yoxdur.',en:'No matches on this page.'}[window.tenantI18n?.language]||'No matches on this page.')
        :null;
      setText(status,anotherPage||words()[ctx.failed?6:5]); needed.push(status);
    }
    for(const {thread} of visible){
      const row=ctx.rows.get(thread),peer=verifiedPeer(row.peer);
      let link=rows.get(thread);
      if(!link){
        link=button('',()=>{const current=ctx.rows.get(thread);if(current)open(ctx,current);},'operator-row');
        // Seed all dynamic text slots once; later list refreshes update text
        // in place so a pointer over a row never loses its target.
        link.innerHTML=window.tenantOperator.dialogRowContent({
          name:'',source:'tiktok',identityText:'',timeText:'—',avatar:'T',lifecycle:'',preview:'—'
        });
        const badge=el('span','','operator-lifecycle-badge');
        badge.dataset.zernioListStatus='';
        const unread=el('span','','operator-unread-count');unread.dataset.zernioUnread='';unread.hidden=true;
        link.querySelector('.operator-row-indicators').append(unread);

        link.querySelector('.operator-row-indicators').append(badge);
        const companyPriority=el('span');
        companyPriority.dataset.zernioCompanyPriority='';
        companyPriority.style.gridColumn='1 / -1';
        companyPriority.hidden=true;
        link.append(companyPriority);
        rows.set(thread,link);
      }
      setText(link.querySelector('.operator-row-title'),participantName(peer));
      setText(link.querySelector('.operator-row-sub'),peer?.handle?'@'+peer.handle+' · TikTok':'TikTok');
      setText(link.querySelector('.operator-row-time'),window.tenantOperator.formatDialogListTime(row.last_message_at));
      setText(link.querySelector('.operator-row-preview'),typeof row.preview==='string'?row.preview.trim().slice(0,160):'');
      paintWorkBadge(link.querySelector('[data-zernio-list-status]'),row.work_state);
      paintCompanyPriority(link.querySelector('[data-zernio-company-priority]'),row);
      const unread=link.querySelector('[data-zernio-unread]'),count=Math.max(0,Number(row.unread_count)||0);
      unread.hidden=!count;setText(unread,count>99?'99+':String(count));
      unread.setAttribute('aria-label',count+' '+({ru:'непрочитанных',az:'oxunmamış',en:'unread'}[window.tenantI18n?.language]||'unread'));

      link.dataset.zernioListRow='';
      const stamp=row.last_message_at||'';
      if(link.dataset.listMessageAt!==stamp)link.dataset.listMessageAt=stamp;
      link.setAttribute('aria-pressed',String(chat?.ctx===ctx&&chat.row.thread===thread
        &&chat.row.journal_source_revision===row.journal_source_revision));
      needed.push(link);
    }
    for(const thread of rows.keys())if(!ctx.rows.has(thread))rows.delete(thread);
    if(ctx.next)needed.push(more);
    if(ctx.companyAge&&ctx.paged&&!ctx.staff){
      setText(refresh,({ru:'Обновить TikTok',az:'TikTok-u yenilə',en:'Refresh TikTok'})[window.tenantI18n?.language]||'Refresh TikTok');
      needed.push(refresh);
    }
    const keep=new Set(needed);
    for(const node of [...host.childNodes])if(!keep.has(node))node.remove();
    let slot=host.firstChild;
    for(const node of needed){
      if(node===slot)slot=slot.nextSibling;
      else host.insertBefore(node,slot);
    }
    window.tenantOperator?.sortDialogRows?.();
    window.tenantOperator?.setZernioListCount?.(visible.length,!!ctx.next);
  }
  function scheduleList(ctx,delay=listInterval) {
    clearTimeout(ctx.listTimer);
    if(still(ctx))
      ctx.listTimer=setTimeout(()=>void list(ctx,null,true),delay);
  }
  function expireStaffRows(ctx) {
    if(!ctx.staff||!still(ctx)||Date.now()<(ctx.listGrantedUntil||0))return;
    draw(ctx);
  }
  function publishUnread(ctx) {
    const total=[...(ctx.unread?.values()||[])].reduce((sum,count)=>sum+count,0);
    window.tenantOperator?.setTikTokUnread?.(total);
  }
  function observeUnread(ctx,rows) {
    const observed=ctx.incoming||new Map(), unread=new Map();
    const opened=chat?.ctx===ctx?chat:null;
    for(const row of rows.values()){
      const count=Math.max(0,Number(row.unread_count)||0);
      unread.set(row.thread,count);
      const message=row.unread_message_id;
      if(!count||typeof message!=='string'||!message)continue;
      const previous=observed.get(row.thread);
      const at=Date.parse(row.unread_message_at||'');
      if(ctx.incoming && message!==previous && (previous||at>=ctx.alertsStarted)){
        const viewing=opened?.row.thread===row.thread&&!document.hidden&&document.hasFocus()
          &&opened.checked&&opened.scroll.getClientRects().length
          &&opened.scroll.scrollHeight-opened.scroll.clientHeight-opened.scroll.scrollTop<24;
        window.tenantOperator?.alertTikTokIncoming?.({provider:'tiktok',zernio:true,lead_id:0,
          channel_id:ctx.source,conversation_id:row.thread,source_revision:row.journal_source_revision},message,viewing);
      }
      observed.delete(row.thread);observed.set(row.thread,message);
    }
    while(observed.size>250)observed.delete(observed.keys().next().value);
    ctx.incoming=observed;ctx.unread=unread;publishUnread(ctx);
  }
  const scopedRows=page=>new Map(page.dialogs
    .filter(row=>typeof row.thread==='string'&&/^[a-f0-9]{64}$/.test(row.journal_source_revision))
    .map(row=>[row.thread,row]));
  async function list(ctx,before,background=false) {
    if(!still(ctx)||ctx.loading)return;
    if(background&&!host.parentElement?.getClientRects().length){scheduleList(ctx);return;}
    clearTimeout(ctx.listTimer);
    const request=ctx.listRequest=new AbortController();
    const started=Date.now(), previousProof=ctx.listGrantedUntil||0, queue=ctx.queue, age=ctx.companyAge, unread=ctx.unreadOnly;
    ctx.alertsStarted??=started;
    ctx.loading=true;
    try {
      if(background&&!before&&age&&!unread&&!ctx.staff&&ctx.paged){
        // The owner deliberately scanned beyond the filtered head. Checking
        // ordinary unread/authorization must not discard that page or cursor.
        // Explicit refresh starts a new filtered scan. Staff still follow the
        // original bounded preview lease and cannot retain an old tail.
        const ordinary=await get(ctx,'dialogs',{limit:25},request.signal);
        if(!still(ctx)||request.signal.aborted)return;
        const current=scopedRows(ordinary);
        ctx.countRows=null;ctx.countComplete=false;
        observeUnread(ctx,current);
        for(const [thread,row] of current){
          const visible=ctx.rows.get(thread);
          if(visible&&visible.journal_source_revision!==row.journal_source_revision)ctx.rows.delete(thread);
          if(chat?.ctx===ctx&&chat.row.thread===thread&&chat.row.journal_source_revision!==row.journal_source_revision)
            window.tenantOperator?.closeDialog(false,true,true);
        }
        return;
      }
      const [page,alerts]=await Promise.all([
        get(ctx,'dialogs',{before,limit:25,queue,company_age:age,unread_only:unread?'1':null},request.signal),
        !before&&(queue||age||unread)?get(ctx,'dialogs',{limit:25},request.signal).catch(()=>null):null
      ]);
      if(!still(ctx)||request.signal.aborted)return;
      if(ctx.staff&&(Date.now()-started>=15000||page.shadow!==true)){
        throw Object.assign(new Error('TikTok staff queue proof unavailable'),{status:409});
      }
      const fresh=scopedRows(page);
      const contiguous=!!(before&&ctx.countRows&&ctx.countFromHead&&
        JSON.stringify(ctx.countNext)===JSON.stringify(before)&&(!ctx.staff||previousProof>Date.now()));
      if(contiguous){
        for(const [key,row] of fresh)ctx.countRows.set(key,row);
      }else ctx.countRows=new Map(fresh);
      ctx.countFromHead=!before||contiguous;
      ctx.countNext=page.next_before;
      ctx.countComplete=ctx.countFromHead&&ctx.countNext===null;
      if(!before){
        if(!queue&&!age&&!unread)observeUnread(ctx,fresh);
        else if(alerts&&(!ctx.staff||alerts.shadow===true))observeUnread(ctx,scopedRows(alerts));
      }
      if(before){
        if(!ctx.staff||previousProof>Date.now()){
          for(const [thread,row] of fresh)ctx.rows.set(thread,row);
          ctx.paged=true;
        }else{
          ctx.rows=fresh;
          ctx.paged=false;
        }
      }else{
        // Only the owner can retain a tail beyond head revalidation. An
        // employee no longer entitled to a tail row must not keep its preview.
        if(!age&&!unread&&!ctx.staff&&background&&ctx.paged){
          const limit=ctx.rows.size;
          for(const [thread,row] of ctx.rows){
            if(fresh.size>=limit)break;
            if(!fresh.has(thread))fresh.set(thread,row);
          }
        }else ctx.paged=false;
        ctx.rows=fresh;
      }
      if(before||!ctx.paged)ctx.next=page.next_before;
      if(ctx.staff){
        // A later page cannot extend the lease of the visible older rows.
        ctx.listGrantedUntil=before&&ctx.paged?Math.min(started+15000,previousProof):started+15000;
        clearTimeout(ctx.listExpiry);
        ctx.listExpiry=setTimeout(()=>expireStaffRows(ctx),Math.max(1,ctx.listGrantedUntil-Date.now()));
      }
      ctx.failed=false;
      if(chat?.ctx===ctx){
        const current=fresh.get(chat.row.thread);
        if(current&&current.journal_source_revision!==chat.row.journal_source_revision)
          window.tenantOperator?.closeDialog(false,true,true);
      }
    }catch(err){
      if(!still(ctx)||request.signal.aborted)return;
      ctx.countRows=null;ctx.countComplete=false;
      const denied=[401,403,404,409].includes(err.status);
      if(denied||!ctx.rows.size){
        ctx.failed=true;ctx.rows.clear();ctx.next=null;ctx.paged=false;
      }
      if(denied){
        ctx.unread?.clear();publishUnread(ctx);
        if(chat?.ctx===ctx)window.tenantOperator?.closeDialog(false,true,true);
      }
    }finally{
      if(ctx.listRequest===request)ctx.listRequest=null;
      ctx.loading=false;draw(ctx);
      const renewDelay=ctx.staff&&ctx.listGrantedUntil>Date.now()
        ?Math.max(500,Math.min(listInterval,ctx.listGrantedUntil-Date.now()-7500)):listInterval;
      scheduleList(ctx,ctx.queue===queue&&ctx.companyAge===age&&ctx.unreadOnly===unread?renewDelay:0);
    }
  }
  function openDialogPanel(panel) {
    if(panel.open)return;
    panel.showModal();
    const release=window.tenantOperator.registerDialogLayer?.(()=>panel.close());
    if(release)panel.addEventListener('close',release,{once:true});
  }

  function open(ctx, row, exactRoute=false, navigation={}) {
    if (!still(ctx)) return false;
    if(chat?.ctx===ctx&&chat.row.thread===row.thread&&chat.row.journal_source_revision===row.journal_source_revision)return true;
    // A task link may address a row not on the current list page. It starts
    // with no messages, peer or actions until its exact history GET succeeds.
    if(!exactRoute&&ctx.staff&&Date.now()>=(ctx.listGrantedUntil||0)){expireStaffRows(ctx);return false;}
    window.tenantOperator.closeDialog(false,true,true);
    if (!still(ctx)) return;
    const header = id('operatorConversationHeader'), content = id('operatorConversationContent');
    if (!header || !content || !id('operatorWorkspace') || !id('operatorDialogs')) return;
    const back=button('‹',event=>{event.stopPropagation();window.tenantOperator.closeDialog();},'operator-back-to-list');
    back.title=back.ariaLabel=words()[0]; back.dataset.operatorBack='';
    const route={provider:'tiktok',zernio:true,channel_id:ctx.source,conversation_id:row.thread,channel_name:'TikTok',source_revision:row.journal_source_revision};
    if(!navigation.fromHistory)window.tenantOperator.rememberDialogHistory?.(route,navigation);
    // Reveal the profile in the header only after the independent exact
    // history response, rather than transferring the list's presentation.
    const peer=null;
    window.tenantOperator.renderHistoryHeader(header,route,{name:participantName(peer),phone:''});
    const templateActions=el('div');
    templateActions.innerHTML=window.tenantOperator.headerActionMenu('<div data-dialog-template-menu></div>');
    header.querySelector('.operator-conversation-head-copy').append(templateActions);
    templateActions.hidden=true;
    header.prepend(back);
    const profile=el('a','','operator-client-source'); profile.target='_blank'; profile.rel='noopener noreferrer'; profile.hidden=true;
    header.querySelector('[data-header-meta]')?.append(profile);
    const shell=el('section','','operator-dialog-shell'), body=el('div','','operator-dialog-body');
    shell.dataset.zernioDirect='';
    const main=el('div','','operator-chat-main'), tools=el('div','','operator-history-tools');
    const scroll=el('div','','operator-chat-scrollarea'), log=el('div','','operator-chat-history');
    log.setAttribute('role','log'); log.setAttribute('aria-live','off');
    const status=el('p','','operator-ai-context zernio-direct-notice'); status.setAttribute('role','status'); status.hidden=true;
    const taskButton=button('',()=>void createTask(view));taskButton.hidden=true;taskButton.dataset.zernioTaskCreate='';
    const taskStatus=el('p','','operator-ai-context');taskStatus.hidden=true;taskStatus.setAttribute('role','status');
    const earlier=button(words()[2],()=>readHistory(view,'before'));
    earlier.hidden=true;
    const workBar=el('div','','operator-accept-action'); workBar.hidden=true;
    const workButton=button('',()=>void runWork(view));
    workButton.hidden=true; workButton.dataset.zernioWork='';
    const pilotButton=button(pilotWords()[0],()=>void runPilot(view));
    pilotButton.hidden=true; pilotButton.dataset.zernioTestSend='';
    const workBadge=el('span','','operator-lifecycle-badge');
    workBadge.hidden=true;workBadge.dataset.zernioDetailStatus='';
    const workStatus=el('span','','operator-ai-context');
    workStatus.setAttribute('role','status'); workStatus.hidden=true;
    workBar.append(workButton);
    const companyPriority=el('span');
    companyPriority.dataset.zernioCompanyPriority='';
    companyPriority.hidden=true;
    tools.append(status,workBadge,companyPriority,pilotButton,earlier);
    scroll.append(log);
    const footer=el('div');
    footer.dataset.zernioComposeFooter='';
    footer.append(workBar,workStatus);
    const commentForm=el('form','','zernio-internal-comment');commentForm.hidden=true;
    const commentInput=el('textarea');commentInput.maxLength=2000;commentInput.rows=1;
    commentInput.setAttribute('aria-label',internalCommentWords()[0]);commentInput.placeholder=internalCommentWords()[0];
    const commentButton=el('button',internalCommentWords()[1],'outline');commentButton.type='submit';
    const commentStatus=el('p');commentStatus.setAttribute('role','status');
    commentForm.append(commentInput,commentButton,commentStatus);
    main.append(tools,scroll,footer);
    body.append(main); shell.append(body); content.replaceChildren(shell);
    id('operatorWorkspace').dataset.selected='true'; id('operatorDialogs').dataset.conversationOpen='true';
    const contact=el('dialog','','operator-client-panel zernio-contact');
    contact.id='operatorClientCard';
    const avatar=header.querySelector('.operator-header-avatar');
    const contactButton=button('',()=>{if(view.contactState)openDialogPanel(contact);},'operator-icon-button');
    const contactLabel=contactWords()[0];
    contactButton.title=contactButton.ariaLabel=contactLabel;
    contactButton.disabled=true;
    if(avatar){avatar.replaceWith(contactButton);contactButton.append(avatar);}
    const contactTitle=el('h2',contactLabel);
    const contactClose=button('×',()=>contact.close(),'outline');
    contactClose.ariaLabel=words()[0];
    const contactHeader=el('header','','operator-client-panel-header');
    contactHeader.append(contactTitle,contactClose);
    contact.append(contactHeader);
    contact.setAttribute('aria-label',contactLabel);
    contact.dataset.zernioContact='';
    const company=el('details','','zernio-contact');company.hidden=true;
    company.dataset.zernioCompany='';
    const companyLabel=({ru:'Компания',az:'Şirkət',en:'Company'})[window.tenantI18n?.language]||'Компания';
    const companySummary=el('summary',companyLabel), companyBody=el('div');
    company.append(companySummary,companyBody);
    const panelHost=el('div');
    panelHost.innerHTML=window.tenantOperator.companyPanelButton(companyLabel);
    const panelButton=panelHost.firstElementChild;
    panelButton.hidden=true;
    header.append(panelButton);
    const sidebar=el('dialog','','operator-client-panel');
    sidebar.id='operatorCompanyPanel';
    sidebar.setAttribute('aria-label',companyLabel);
    sidebar.innerHTML=window.tenantOperator.companyPanelFrame(companyLabel);
    sidebar.querySelector('#operatorCompanyPanelClose').onclick=()=>sidebar.close();
    const dealButton=button('',()=>void createDeal(view));
    dealButton.hidden=true;
    dealButton.dataset.zernioDealCreate='';
    const documents=el('div','','operator-client-panel-row');
    documents.dataset.zernioDocuments='';
    const documentStatus=el('p','','operator-ai-context');
    documentStatus.setAttribute('role','status');
    const createActions=el('div','','operator-client-panel-row');createActions.dataset.zernioCreateActions='';
    createActions.append(taskButton,dealButton);
    sidebar.querySelector('#operatorClientCompanyHost').append(company,createActions,taskStatus,documents,documentStatus);
    panelButton.onclick=()=>{
      if(panelButton.hidden||sidebar.open)return;
      openDialogPanel(sidebar);
      panelButton.setAttribute('aria-expanded','true');
      company.open=!company.hidden;
      void refreshDocuments(view);
    };
    sidebar.addEventListener('close',()=>{
      panelButton.setAttribute('aria-expanded','false');
      company.open=false;
    });
    shell.append(contact,sidebar);
    const reply=el('form','','operator-composer'); reply.hidden=true;
    reply.dataset.zernioReply='';
    reply.dataset.dialogTemplateComposer='';
    const modes=el('div','','operator-compose-modes');
    const messageMode=el('button','TikTok','outline');
    const commentMode=el('button',({ru:'Комментарий',az:'Şərh',en:'Comment'})[window.tenantI18n?.language]||'Comment','outline');
    modes.append(messageMode,commentMode);
    commentMode.disabled=true;
    messageMode.setAttribute('aria-pressed','true');
    commentMode.setAttribute('aria-pressed','false');
    const replyPanel=el('div');
    replyPanel.append(reply);
    footer.append(modes,replyPanel);
    const draftKey=JSON.stringify([ctx.key,row.thread,row.journal_source_revision]);
    const view=chat={ctx,row,route,exactRoute,peer,header,profile,shell,log,scroll:log,status,earlier,workBar,workButton,workBadge,workStatus,pilotButton,companyPriority,
      reply,contact,contactButton,sidebar,panelButton,dealButton,documents,documentStatus,company,companyLabel,companySummary,companyBody,taskButton,taskStatus,draftKey,abort:new AbortController(),nodes:new Map(),messages:[],localReplies:new Map()};
    Object.assign(view,{createActions,footer,commentForm,commentInput,commentButton,commentStatus,systemEvents:new Map(),internalComments:new Map(),timelineNodes:new Map()});
    const templateMenu=templateActions.querySelector('[data-dialog-template-menu]');
    const templateObserver=new MutationObserver(()=>{
      templateActions.hidden=!templateMenu.querySelector('button:not([hidden])');
    });
    templateObserver.observe(templateMenu,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden']});
    view.abort.signal.addEventListener('abort',()=>templateObserver.disconnect(),{once:true});
    view.selectComment=(selected)=>{
      view.commentSelected=Boolean(selected&&view.commentAllowed);
      commentMode.disabled=!view.commentAllowed;
      replyPanel.hidden=view.commentSelected;
      commentForm.hidden=!view.commentSelected;
      messageMode.setAttribute('aria-pressed',String(!view.commentSelected));
      commentMode.setAttribute('aria-pressed',String(view.commentSelected));
    };
    messageMode.onclick=()=>view.selectComment(false);
    commentMode.onclick=()=>{view.selectComment(true);commentInput.focus();};
    commentForm.addEventListener('submit',event=>{event.preventDefault();void sendInternalComment(view);});
    company.addEventListener('toggle',()=>{
      if(chat!==view)return;
      if(company.open)paintCompany(view);
      else {view.companyHandle?.clear();view.companyHandle=null;}
    });
    showPeer(view); draw(ctx);
    window.tenantOperator.bindHistoryMessages(log,view.messages,()=>chat===view&&still(ctx));
    log.addEventListener('scroll',()=>void markVisibleRead(view));
    view.firstHistory=readHistory(view,'latest');
    return true;
  }
  function showPeer(view) {
    const name=participantName(view.peer);
    setText(view.header.querySelector('.operator-dialog-title-text'),name);
    setText(view.header.querySelector('.operator-header-avatar'),name.slice(0,1).toLocaleUpperCase());
    const handle=view.peer?.handle;
    view.profile.hidden=!handle;
    if(handle){
      setText(view.profile,'@'+handle);
      view.profile.title=view.profile.ariaLabel=profileLabels[window.tenantI18n?.language]||profileLabels.ru;
      view.profile.href='https://www.tiktok.com/@'+handle;
    }else view.profile.removeAttribute('href');
  }
  function normalizeMessage(message, view) {
    const outgoing=message.outgoing===1;
    const followUp=outgoing&&message.author_type==='ai'&&message.automation_kind==='repeat_contact';
    return {
      id:message.message,provider_message_id:message.message,
      direction:outgoing?'outgoing':'incoming',
      author_type:followUp?'ai':outgoing?'operator':'customer',
      automation_kind:followUp?'repeat_contact':null,
      author_name:outgoing?words()[10]:participantName(view.peer),
      happened_at:message.sent_at,
      body:typeof message.body==='string'?message.body:'',
      message_type:'text',
      _quote:typeof message.quoted_id==='string'?message.quoted_id:null,
      _attachment:Array.isArray(message.attachments)&&message.attachments.length>0
    };
  }
  function renderMessage(view,message) {
    const template=document.createElement('template');
    const body=message.body||(message._attachment?words()[8]:words()[11]);
    const quote=message._quote&&message._quote!==message.id
      &&view.messages.some(other=>other.id===message._quote)?message._quote:null;
    template.innerHTML=window.tenantOperator.messageMarkup(
      [{...message,body,quoted_provider_message_id:quote}],view.route,{readOnly:true,quoteItems:view.messages});
    const item=template.content.firstElementChild;
    if(!message.body)item.querySelector('[data-copy-message]')?.remove();
    if(message.body&&message._attachment){
      const hint=el('small',words()[8],'operator-message-caption');
      item.querySelector('.operator-message-meta').before(hint);
    }
    return item;
  }
  const systemEventLabels={
    ru:{dialog_accept:'Диалог принят',dialog_close:'Диалог завершён',dialog_start:'Диалог возобновлён',dialog_dismiss:'Диалог закрыт',
      ai_task_created:'AI создал задачу',ai_task_assigned:'AI назначил задачу',ai_task_status_changed:'AI изменил статус задачи',
      ai_case_created:'AI создал обращение',ai_case_assigned:'AI назначил обращение',ai_deal_created:'AI создал сделку',
      ai_deal_assigned:'AI назначил сделку',ai_deal_moved:'AI переместил сделку',ai_contact_created:'AI создал контакт',
      ai_company_created:'AI создал компанию',ai_comment_added:'AI добавил внутренний комментарий',ai_phone_saved:'AI сохранил заметку о номере',
      crm_task_created:'Сотрудник создал задачу',crm_deal_created:'Сотрудник создал сделку',
      ai_dialog_transferred:'AI передал диалог'},
    az:{dialog_accept:'Dialoq qəbul edildi',dialog_close:'Dialoq tamamlandı',dialog_start:'Dialoq davam etdirildi',dialog_dismiss:'Dialoq bağlandı',
      ai_task_created:'AI tapşırıq yaratdı',ai_task_assigned:'AI tapşırıq təyin etdi',ai_task_status_changed:'AI tapşırığın statusunu dəyişdi',
      ai_case_created:'AI müraciət yaratdı',ai_case_assigned:'AI müraciət təyin etdi',ai_deal_created:'AI sövdələşmə yaratdı',
      ai_deal_assigned:'AI sövdələşmə təyin etdi',ai_deal_moved:'AI sövdələşməni mərhələyə keçirdi',ai_contact_created:'AI kontakt yaratdı',
      ai_company_created:'AI şirkət yaratdı',ai_comment_added:'AI daxili şərh əlavə etdi',ai_phone_saved:'AI nömrə haqqında qeyd saxladı',
      crm_task_created:'Əməkdaş tapşırıq yaratdı',crm_deal_created:'Əməkdaş sövdələşmə yaratdı',
      ai_dialog_transferred:'AI dialoqu əməkdaşa ötürdü'},
    en:{dialog_accept:'Dialogue accepted',dialog_close:'Dialogue completed',dialog_start:'Dialogue resumed',dialog_dismiss:'Dialogue closed',
      ai_task_created:'AI created a task',ai_task_assigned:'AI assigned a task',ai_task_status_changed:'AI changed task status',
      ai_case_created:'AI created a support case',ai_case_assigned:'AI assigned a support case',ai_deal_created:'AI created a deal',
      ai_deal_assigned:'AI assigned a deal',ai_deal_moved:'AI moved a deal',ai_contact_created:'AI created a contact',
      ai_company_created:'AI created a company',ai_comment_added:'AI added an internal comment',ai_phone_saved:'AI saved a phone note',
      crm_task_created:'Employee created a task',crm_deal_created:'Employee created a deal',
      ai_dialog_transferred:'AI handed off the dialogue'},
  };
  function renderTimelineEvent(item,internal=false) {
    const node=el('div','','zernio-system-event');
    node.dataset.timelineEvent=item.id;
    node.dataset.messageAt=String(item.at||'');
    const language=window.tenantI18n?.language||'ru';
    const labels=systemEventLabels[language]||systemEventLabels.ru;
    const label=internal
      ?({ru:'Внутренний комментарий',az:'Daxili şərh',en:'Internal comment'}[language]||'Internal comment')
      :(labels[item.kind]||'Событие');
    const title=el('span',(item.employee_name?item.employee_name+' · ':'')+label);
    node.append(title);
    if(internal){const body=el('span',item.note,'');body.dataset.internalCommentBody='';node.append(body);}
    if(!internal&&item.kind==='ai_dialog_transferred'&&item.trigger_name){
      const reasons={
        trigger_handoff:['Триггер остановил автоматические ответы','Triqqer avtomatik cavabları dayandırdı','Trigger stopped automatic replies'],
        trigger_reply_sent_then_handoff:['Передано после ответа AI','AI cavabından sonra ötürüldü','Handed off after the AI reply'],
        tiktok_automatic_send_unknown:['Отправка не подтверждена, AI остановлен','Göndəriş təsdiqlənmədi, AI dayandırıldı','Delivery unconfirmed, AI stopped'],
        trigger_handoff_without_reply:['AI не подготовил ответ','AI cavab hazırlamadı','The AI did not produce a reply'],
      };
      const reason=reasons[item.reason]?.[({ru:0,az:1,en:2})[language]??0];
      node.append(' · ',el('span',item.trigger_name+(reason?' · '+reason:'')));
    }
    const time=el('time');time.dateTime=String(item.at||'');
    const parsed=new Date(time.dateTime);
    if(Number.isFinite(parsed.getTime())){
      const locale={ru:'ru-RU',az:'az-AZ',en:'en-GB'}[language]||'ru-RU';
      time.textContent=parsed.toLocaleString(locale,{year:'numeric',month:'2-digit',day:'2-digit',
        hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
      if(!internal)node.append(' · ');
    }
    node.append(time);
    return node;
  }
  function renderTimeline(view) {
    const entries=[];
    const eventKeys=new Set();
    for(const message of view.messages){const node=view.nodes.get(message.id);if(node)entries.push({at:message.happened_at,node,id:message.id});}
    const addEvent=(item,internal)=>{
      const key=(internal?'note:':'event:')+item.id;
      const fingerprint=JSON.stringify([item.at,item.kind,item.employee_name,internal?item.note:null,item.trigger_name,item.reason,window.tenantI18n?.language]);
      let cached=view.timelineNodes.get(key);
      if(cached?.fingerprint!==fingerprint){
        cached={fingerprint,node:renderTimelineEvent(item,internal)};
        view.timelineNodes.set(key,cached);
      }
      eventKeys.add(key);
      entries.push({at:item.at,node:cached.node,id:internal?key:item.id});
    };
    for(const item of view.systemEvents.values())addEvent(item,false);
    for(const item of view.internalComments.values())addEvent(item,true);
    for(const key of view.timelineNodes.keys())if(!eventKeys.has(key))view.timelineNodes.delete(key);
    entries.sort((a,b)=>{const diff=Date.parse(a.at)-Date.parse(b.at);return (Number.isFinite(diff)?diff:0)||String(a.id).localeCompare(String(b.id));});
    const desired=[...entries.map(item=>item.node),...[...view.localReplies.values()].map(item=>item.node)];
    const live=[...view.log.children].filter(node=>!node.hasAttribute('data-message-day'));
    if(desired.length===live.length&&desired.every((node,index)=>node===live[index])){
      window.tenantOperator.syncMessageDays(view.log);
      return;
    }
    const oldTop=view.scroll.scrollTop,oldHeight=view.scroll.scrollHeight;
    const pinned=oldHeight-oldTop-view.scroll.clientHeight<24;
    const keep=new Set(desired);
    const top=view.scroll.getBoundingClientRect().top;
    const anchor=!pinned&&live.find(node=>keep.has(node)&&node.getBoundingClientRect().bottom>top);
    const offset=anchor?anchor.getBoundingClientRect().top:0;
    for(const node of live)if(!keep.has(node))node.remove();
    let cursor=view.log.firstElementChild;
    for(const node of desired){
      while(cursor?.hasAttribute('data-message-day'))cursor=cursor.nextElementSibling;
      if(cursor===node)cursor=cursor.nextElementSibling;
      else view.log.insertBefore(node,cursor);
    }
    window.tenantOperator.syncMessageDays(view.log);
    if(pinned)view.scroll.scrollTop=view.scroll.scrollHeight;
    else if(anchor)view.scroll.scrollTop+=anchor.getBoundingClientRect().top-offset;
  }
  const sendingLabel=()=>({ru:'Отправляется…',az:'Göndərilir…',en:'Sending…'}[window.tenantI18n?.language]||'Sending…');
  function syncLocalReplies(view) {
    for(const [key,item] of view.localReplies){
      if(item.providerId&&view.nodes.has(item.providerId)){
        view.nodes.get(item.providerId).append(item.label);
        item.node.remove();view.localReplies.delete(key);continue;
      }
    }
  }
  function addLocalReply(view,requestId,text,file){
    const item=renderMessage(view,{id:'pending:'+requestId,direction:'outgoing',author_type:'operator',
      author_name:words()[10],happened_at:new Date().toISOString(),body:text||(file?({ru:'Фото',az:'Şəkil',en:'Photo'}[window.tenantI18n?.language]||'Photo'):''),message_type:'text'});
    item.dataset.messageAt=new Date().toISOString();
    item.querySelector('[data-copy-message]')?.remove();
    item.dataset.zernioLocalReply=requestId;
    const label=el('small',sendingLabel(),'operator-message-caption');
    label.setAttribute('role','status');item.append(label);
    const pending={node:item,label,providerId:null};
    view.localReplies.set(requestId,pending);renderTimeline(view);
    view.scroll.scrollTop=view.scroll.scrollHeight;
    return pending;
  }
  function syncWorkPlacement(view) {
    const slot=view.reply.querySelector('.operator-active-lifecycle-actions');
    const inComposer=view.action==='close'&&!view.reply.hidden&&!!slot;
    const host=inComposer?slot:view.workBar;
    if(view.workButton.parentElement!==host)host.append(view.workButton);
    view.workBar.hidden=!view.action||inComposer;
    view.workBar.style.display=view.workBar.hidden?'none':'';
  }
  function showWork(view, data) {
    const work=data?.work, offered=data?.work_actions;
    paintWorkBadge(view.workBadge,Number.isSafeInteger(work?.revision)&&work.revision>0?work.state:
      view.ctx.staff?data?.work_state:null);
    view.work=null; view.action=null;
    if((!view.ctx.staff||data?.staff_work===true)&&work&&Number.isSafeInteger(work.revision)&&work.revision>0&&Array.isArray(offered)){
      const [action]=offered;
      if(offered.length===1&&((action==='accept'&&work.state==='waiting')
                         ||(action==='close'&&work.state==='accepted')
                         ||(action==='start'&&work.state==='closed'))){
        view.work=work; view.action=action;
      }
    }
    const commentRevision=view.work?.revision;
    if(view.commentRevision!==commentRevision){
      view.commentRevision=commentRevision;
      view.notesRequest=null;
      view.commentAllowed=false;
      view.selectComment(false);
    }
    view.workButton.hidden=!view.action;
    view.workButton.classList.toggle('primary',view.action==='start');
        view.workButton.disabled=!!view.mutating;
    if(view.action)setText(view.workButton,view.action==='start'?resumeLabel():workWords()[view.action==='accept'?0:1]);
    syncWorkPlacement(view);
  }

  async function runWork(view) {
        if(view.pending){
            const action=view.action,revision=view.work?.revision;
            await view.historyFlight;
            if(view.action!==action||view.work?.revision!==revision)return;
        }
    if(chat!==view||!still(view.ctx)||view.pending||view.mutating||!view.action
        ||document.hidden||Date.now()>=(view.grantedUntil||0))return;
    const {ctx,action,work}=view;
    const proof=view.grantedUntil;
    const payload={expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
      channel_id:ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,
      expected_work_revision:work.revision,action};
    view.mutating=true; view.workConflict=false; view.workButton.disabled=true; view.workStatus.hidden=true; updateReplyButton(view);
    clearTimeout(view.refresh); view.refresh=null;
    try{
      const res=await fetch(prefix+'dialogs/work',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(!res.ok){
        const failure=res.status===409?await res.json().catch(()=>null):null;
        const stale=['work_revision_changed','work_transition_unavailable'].includes(failure?.error);
        throw Object.assign(new Error('TikTok work action unavailable'),{status:res.status,stale});
      }
      const next=await res.json();
      if(chat!==view||!still(ctx)||document.hidden||Date.now()>=proof)return;
      if(next.can_reply!==false||next.work?.state!==(action==='close'?'closed':'accepted')
          ||next.work?.revision!==work.revision+1){
        throw new Error('Unexpected TikTok work state');
      }
      showWork(view,next); showTaskAction(view,next); showReply(view,null);
      if(ctx.queue==='new'&&ctx.rows.get(view.row.thread)?.journal_source_revision===view.row.journal_source_revision){
        // A confirmed acceptance already invalidates the waiting card, even
        // in an owner-retained page waiting for its next queue refresh.
        ctx.rows.delete(view.row.thread);draw(ctx);
      }
      setText(view.workStatus,workWords()[action==='close'?3:2]); view.workStatus.hidden=false;
    }catch(err){
      if(chat!==view||!still(ctx)||document.hidden||Date.now()>=proof)return;
      if([401,403,404].includes(err.status))hideHistory(view);
      else {
        // Re-read authoritative state. Never retry an ambiguous write.
        showWork(view,null); showTaskAction(view,null);
        view.workConflict=err.stale===true;
        setText(view.workStatus,workWords()[view.workConflict?5:4]); view.workStatus.hidden=false;
      }
    }finally{
      view.mutating=false;
      if(chat===view&&still(ctx)){
        view.workButton.disabled=false;
        void readHistory(view,view.tail?'after':'latest');
        if(!ctx.loading)void list(ctx,null,true);
      }
    }
  }

  function showPilot(view, page) {
    const offer=page?.staff_send_test;
    view.pilot=null;
    if(view.ctx.staff && !view.pilotAttempted && page?.staff_work===true
       && page.work?.state==='accepted' && page.work.revision===offer?.work_revision
       && typeof offer.request_id==='string'
       && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(offer.request_id)
       && offer.text==='BEIN TEST: CRM TikTok reply'){
      view.pilot=offer;
    }
    view.pilotButton.hidden=!view.pilot;
        view.pilotButton.disabled=!!(view.mutating||view.pilotAttempted);
  }

  async function runPilot(view) {
        if(view.pending){
            const requestId=view.pilot?.request_id;
            await view.historyFlight;
            if(view.pilot?.request_id!==requestId)return;
        }
    if(chat!==view||!still(view.ctx)||!view.pilot||view.pending||view.mutating
        ||view.pilotAttempted||document.hidden||Date.now()>=(view.grantedUntil||0))return;
    const {ctx,pilot}=view;
    view.pilotAttempted=true; view.mutating=true; showPilot(view,null);
    clearTimeout(view.refresh); view.refresh=null;
    try{
      const response=await fetch(prefix+'dialogs/send',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
          channel_id:ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,
          expected_work_revision:pilot.work_revision,request_id:pilot.request_id,text:pilot.text})});
      const result=response.ok?await response.json():null;
      if(chat!==view||!still(ctx)||document.hidden)return;
      if([401,403,404].includes(response.status)){hideHistory(view);return;}
      setText(view.workStatus,pilotWords()[result?.request_id===pilot.request_id&&result.state==='accepted'?1:2]);
      view.workStatus.hidden=false;
    }catch{
      if(chat!==view||!still(ctx)||document.hidden)return;
      setText(view.workStatus,pilotWords()[2]); view.workStatus.hidden=false;
    }finally{
      view.mutating=false;
      if(chat===view&&still(ctx))void readHistory(view,view.tail?'after':'latest');
    }
  }

  const replyRevision=page=>page?.can_reply===true&&page?.work?.state==='accepted'
    && page?.manual_reply?.version===1&&Number.isSafeInteger(page.work.revision)&&page.work.revision>0
    && page.manual_reply.work_revision===page.work.revision ? page.work.revision : null;

  function reviewLabel(action){
    return ({ru:{enable:'Включить ИИ-черновики',pause:'Приостановить ИИ-черновики',resume:'Возобновить ИИ'},
      az:{enable:'AI qaralamalarını aktiv et',pause:'AI qaralamalarını dayandır',resume:'AI-ni bərpa et'},
      en:{enable:'Enable AI drafts',pause:'Pause AI drafts',resume:'Resume AI'}}[window.tenantI18n?.language]||{})[action]||'AI drafts';
  }
  function showReview(view, raw){
    view.review=view.replyRevision!==null&&raw&&['enable','pause','resume'].includes(raw.action)
      &&Number.isSafeInteger(raw.revision)&&raw.revision>=0?raw:null;
    if(!view.reviewButton)return;
    view.reviewButton.hidden=!view.review;
    view.reviewButton.disabled=!!view.reviewChanging;
    if(!view.review)return;
    setText(view.reviewButton,reviewLabel(view.review.action));
    if(view.review.eligible===true&&typeof view.review.inbound_id==='string'&&view.review.inbound_id)
      queueMicrotask(()=>void reviewRequest(view,'draft'));
  }
  async function reviewRequest(view,requested){
        if(view.pending){
            const offer=view.review,revision=view.replyRevision;
            await view.historyFlight;
            if(view.replyRevision!==revision||view.review?.revision!==offer?.revision||view.review?.inbound_id!==offer?.inbound_id)return;
        }
    if(chat!==view||!still(view.ctx)||document.hidden||view.reply.hidden||!view.review||
      view.reviewChanging||view.pending||view.mutating||Date.now()>=(view.grantedUntil||0))return;
    const offer=view.review,work=view.replyRevision,action=requested==='draft'?'draft':offer.action;
    const {ctx}=view;
    if(action==='draft'){
      if(unconfirmed.has(view.draftKey)||offer.eligible!==true||view.drafting||view.replyInput.value.trim()||view.replyImage)return;
      const attempt=JSON.stringify([offer.revision,offer.inbound_id]);
      if(view.reviewAttempt===attempt)return;
      view.reviewAttempt=attempt;
      view.drafting=true;
    }else {
      view.reviewChanging=true;
      view.reviewButton.disabled=true;
    }
    const live=()=>chat===view&&still(ctx)&&!document.hidden&&!view.reply.hidden&&view.review&&
      view.review.revision===offer.revision&&view.replyRevision===work&&Date.now()<view.grantedUntil;
    try{
      const response=await fetch(prefix+'dialogs/review',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
          channel_id:ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,
          expected_work_revision:work,expected_review_revision:offer.revision,action,
          inbound_id:action==='draft'?offer.inbound_id:null})});
      if(!live())return;
      if(!response.ok)throw Error('review');
      const result=await response.json();
      if(!live())return;
      if(action==='draft'&&!view.mutating&&!unconfirmed.has(view.draftKey)&&!view.reviewChanging&&view.review.inbound_id===offer.inbound_id&&
         result?.inbound_id===offer.inbound_id&&result.revision===offer.revision&&
         typeof result.text==='string'&&result.text.trim()&&!view.replyInput.value.trim()&&!view.replyImage){
        view.replyInput.value=result.text;
        drafts.set(view.draftKey,result.text);
      }
      if(action!=='draft'){
        if(result?.revision!==offer.revision+1||result.active!==(action!=='pause'))throw Error('review');
        showReview(view,null);
      }
    }catch{
      // Never repeat generation automatically after an uncertain result.
      if(action!=='draft'&&live()){
        setText(view.workStatus,({ru:'Настройка ИИ не подтверждена. Проверяем состояние…',
          az:'AI ayarı təsdiqlənmədi. Vəziyyət yoxlanılır…',en:'AI setting not confirmed. Checking the current state…'})[window.tenantI18n?.language]||'AI setting not confirmed.');
        view.workStatus.hidden=false;
      }
    }
    finally{
      if(action==='draft')view.drafting=false;else view.reviewChanging=false;
      if(chat===view&&still(ctx)){
        if(view.reviewButton)view.reviewButton.disabled=false;
        updateReplyButton(view);
        if(action!=='draft')void readHistory(view,view.tail?'after':'latest');
      }
    }
  }

  function showReply(view, page) {
    view.replyRevision=replyRevision(page);
    view.reply.hidden=view.replyRevision===null;
    syncWorkPlacement(view);
    view.canDraft=view.replyRevision!==null&&page.manual_reply.draft===true;
    view.canImage=view.replyRevision!==null&&page.manual_reply.image===true;
    if(!view.canImage)view.replyImage=null;
    if (view.replyRevision===null) {
      showReview(view,null);
      if(view.replyInput){view.replyInput.value='';view.replyInput.disabled=true;view.replySend.disabled=true;}
      return;
    }
    if(!view.replyInput){
      const draftLabel=({ru:'ИИ-ответ',az:'AI cavabı',en:'AI reply'})[window.tenantI18n?.language]||'AI reply';
      view.reply.innerHTML=window.tenantOperator.composerContents({nativeTools:false,assistantReason:draftLabel});
      view.draftButton=view.reply.querySelector('[data-external-draft]');
      if(view.draftButton)view.draftButton.addEventListener('click',()=>void requestDraft(view));
      view.replyInput=view.reply.querySelector('textarea');
      view.replyInput.dataset.dialogTemplateInput='';
      window.addEventListener('resize',()=>resizeReplyInput(view),{signal:view.abort.signal});
      view.replySend=view.reply.querySelector('[type=submit]');
      window.tenantDialogComposer?.setSendIcon?.(view.replySend);
      const field=el('div','','operator-social-direct-field');
      field.append(view.replyInput,view.reply.querySelector('.operator-composer-actions'));
      view.reply.append(field);
      syncWorkPlacement(view);
      view.imagePicker=document.createElement('input');
      view.imagePicker.type='file';view.imagePicker.accept='image/jpeg,image/png';view.imagePicker.hidden=true;
      view.attachImage=button('＋',()=>view.imagePicker.click());
      view.attachImage.title=imageWords()[0];view.attachImage.setAttribute('aria-label',imageWords()[0]);
      view.removeImage=button(imageWords()[1],()=>{view.replyImage=null;updateReplyButton(view);});
      view.imageName=el('span','','sub');
      view.reviewButton=button('',()=>void reviewRequest(view,'change'));
      view.reviewButton.hidden=true;view.reviewButton.dataset.zernioAiReview='';
      const actions=view.reply.querySelector('.operator-composer-actions');
      actions.prepend(view.imagePicker,view.attachImage);
      view.replySend.before(view.imageName,view.removeImage,view.draftButton);
      view.reply.prepend(view.reviewButton);
      view.imagePicker.addEventListener('change',()=>{
        const file=view.imagePicker.files?.[0];view.imagePicker.value='';
        if(chat!==view||!still(view.ctx)||view.attachImage.disabled||!file)return;
        if(!['image/jpeg','image/png'].includes(file.type)||!file.size||file.size>3000000){
          setText(view.workStatus,imageWords()[2]);view.workStatus.hidden=false;return;
        }
        view.replyImage=file;
        updateReplyButton(view);
      });
      view.replyInput.addEventListener('input',()=>{
        if(chat!==view||!still(view.ctx)||view.reply.hidden)return;
        const value=view.replyInput.value;
        if(value)drafts.set(view.draftKey,value);else drafts.delete(view.draftKey);
        updateReplyButton(view);
      });
      view.reply.addEventListener('submit',event=>{event.preventDefault();void sendReply(view);});
      document.dispatchEvent(new CustomEvent('tenant-dialog-template-composer-ready'));
    }
    if(view.replyInput.disabled||!view.replyInput.value)view.replyInput.value=drafts.get(view.draftKey)||'';
    view.replyInput.disabled=false; updateReplyButton(view);
  }
  function resizeReplyInput(view){
    const input=view.replyInput;
    if(!input||!input.isConnected||view.reply.hidden)return;
    const key=JSON.stringify([input.value,input.clientWidth,window.innerHeight]);
    if(view.replySizeKey===key)return;
    view.replySizeKey=key;
    const minimum=Math.max(44,parseFloat(getComputedStyle(input).minHeight)||0);
    const cap=Math.max(minimum,Math.min(240,window.innerHeight*.3));
    input.style.maxHeight=cap+'px';input.style.height='0px';
    const height=input.scrollHeight;
    input.style.height=Math.min(height,cap)+'px';
    input.style.overflowY=height>cap?'auto':'hidden';
  }
  function updateReplyButton(view) {
    if(!view.replyInput)return;
    resizeReplyInput(view);
    view.replyInput.readOnly=!!(view.mutating||view.replyImage);
    if(view.imagePicker){
      view.attachImage.hidden=!view.canImage;
            view.attachImage.disabled=!view.canImage||view.reply.hidden||!!(view.mutating||view.drafting||view.replyImage
        ||view.replyInput.value.trim()||unconfirmed.has(view.draftKey));
      view.imageName.hidden=view.removeImage.hidden=!view.replyImage;
      view.removeImage.disabled=!!(view.mutating||unconfirmed.has(view.draftKey));
      setText(view.imageName,view.replyImage?.name?.slice(0,80)||'');
    }
    if(view.draftButton){
      const unavailable=({ru:'ИИ-черновик недоступен для этого диалога',az:'Bu dialoq üçün AI qaralaması əlçatan deyil',en:'AI drafting is unavailable for this conversation'})[window.tenantI18n?.language]||'AI drafting is unavailable for this conversation';
      const label=view.draftButton.getAttribute('aria-label');
      view.draftButton.title=view.draftLimit||(view.canDraft?label:unavailable);
            view.draftButton.disabled=!!view.draftLimit||!view.canDraft||!!(view.mutating||view.drafting)||!!(view.replyInput.value.trim()||view.replyImage);
    }
        view.replySend.disabled=!!(view.mutating||view.reply.hidden||!(view.replyInput.value.trim()||view.replyImage)
      ||unconfirmed.has(view.draftKey));
  }
  async function requestDraft(view) {
        if(view.pending){
            const revision=view.replyRevision;
            await view.historyFlight;
            if(view.replyRevision!==revision)return;
        }
    if(chat!==view||!still(view.ctx)||!view.canDraft||view.draftButton.disabled||view.reply.hidden||
      view.drafting||document.hidden||Date.now()>=(view.grantedUntil||0)||!globalThis.crypto?.randomUUID)return;
    const revision=view.replyRevision, {ctx}=view, request_id=crypto.randomUUID();
    const stillAllowed=()=>chat===view&&still(ctx)&&!document.hidden&&!view.reply.hidden&&view.canDraft
      &&view.replyRevision===revision&&Date.now()<view.grantedUntil;
    const brief=({ru:['ИИ готовит черновик…','Не удалось подготовить черновик ИИ.'],
      az:['Süni intellekt qaralama hazırlayır…','Süni intellekt qaralaması hazırlanmadı.'],
      en:['Preparing AI draft…','Could not prepare an AI draft.']})[window.tenantI18n?.language]||
      ['ИИ готовит черновик…','Не удалось подготовить черновик ИИ.'];
    const quota=({
      ru:['Исчерпан дневной лимит запросов к ИИ.','Исчерпан дневной лимит токенов ИИ.','Исчерпан бюджет компании на ИИ.'],
      az:['Süni intellekt üçün gündəlik sorğu limiti bitib.','Süni intellekt üçün gündəlik token limiti bitib.','Şirkətin süni intellekt büdcəsi bitib.'],
      en:['The daily AI request limit has been reached.','The daily AI token limit has been reached.','The company’s AI budget has been reached.']
    })[window.tenantI18n?.language]||['Исчерпан дневной лимит запросов к ИИ.','Исчерпан дневной лимит токенов ИИ.','Исчерпан бюджет компании на ИИ.'];
    const failed=({
      ru:['ИИ не подтвердил результат. Можно ответить вручную.','Не удалось загрузить историю TikTok для черновика.'],
      az:['Süni intellekt nəticəni təsdiqləmədi. Əl ilə cavab verə bilərsiniz.','Qaralama üçün TikTok tarixçəsini yükləmək olmadı.'],
      en:['The AI result was not confirmed. You can reply manually.','Could not load TikTok history for the draft.']
    })[window.tenantI18n?.language]||['ИИ не подтвердил результат. Можно ответить вручную.','Не удалось загрузить историю TikTok для черновика.'];
    const quotaCodes=['ai_daily_requests_limit','ai_daily_tokens_limit','ai_spend_budget_exhausted'];
    const button=view.draftButton, label=button.title;
    view.drafting=true;button.title=brief[0];button.setAttribute('aria-busy','true');updateReplyButton(view);
    try {
      const response=await fetch(prefix+'dialogs/draft',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
          channel_id:ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,
          expected_work_revision:revision,request_id})});
      if(!stillAllowed())return;
      if(response.status===429){
        const blocked=await response.json();
        if(!stillAllowed())return;
        const index=quotaCodes.indexOf(blocked?.error);
        if(index<0)throw new Error('draft');
        view.draftLimit=quota[index];
        setText(view.workStatus,view.draftLimit);view.workStatus.hidden=false;
        return;
      }
      if(response.status===503){
        const unavailable=await response.json();
        if(!stillAllowed())return;
        const reason=unavailable?.error;
        if(reason==='draft_not_confirmed'||reason==='draft_history_unavailable'){
          if(reason==='draft_not_confirmed')view.draftLimit=failed[0];
          setText(view.workStatus,failed[reason==='draft_not_confirmed'?0:1]);view.workStatus.hidden=false;
          return;
        }
      }
      const result=response.ok?await response.json():null;
      if(!stillAllowed()||view.replyInput.value.trim())return;
      if(result?.request_id!==request_id||typeof result.text!=='string'||!result.text.trim())throw new Error('draft');
      view.replyInput.value=result.text;
      drafts.set(view.draftKey,result.text);
    } catch {
      if(stillAllowed()){setText(view.workStatus,brief[1]);view.workStatus.hidden=false;}
    } finally {
      view.drafting=false;button.title=label;button.removeAttribute('aria-busy');
      if(chat===view&&still(ctx))updateReplyButton(view);
    }
  }
  async function sendReply(view) {
        if(view.pending){
            const revision=view.replyRevision,value=view.replyInput?.value,file=view.replyImage;
            await view.historyFlight;
            if(view.replyRevision!==revision||view.replyInput?.value!==value||view.replyImage!==file)return;
        }
    if(chat!==view||!still(view.ctx)||!view.replyRevision||view.reply.hidden||view.pending||view.mutating
      ||unconfirmed.has(view.draftKey)||document.hidden||Date.now()>=(view.grantedUntil||0))return;
    const value=view.replyInput.value, file=view.replyImage;
    if((!file&&!value.trim())||(file&&(!view.canImage||value.trim()))||value.length>6000||!globalThis.crypto?.randomUUID)return;
    const {ctx}=view;
    const requestId=crypto.randomUUID();
    const payload={expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
      channel_id:ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,
      expected_work_revision:view.replyRevision,request_id:requestId};
    let wire={headers:{'Content-Type':'application/json'},body:JSON.stringify({...payload,text:value})};
    if(file){
      const form=new FormData();form.append('intent',JSON.stringify(payload));form.append('file',file);
      wire={body:form};
    }
    view.mutating=true; unconfirmed.add(view.draftKey); updateReplyButton(view); clearTimeout(view.refresh); view.refresh=null;
    let status=1;
    const pending=addLocalReply(view,requestId,value,file);
    try{
      const response=await fetch(prefix+'dialogs/reply',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,...wire});
      const result=response.ok?await response.json():null;
      if([401,403,404].includes(response.status)){if(chat===view)hideHistory(view);return;}
      if(result?.request_id===requestId&&result.state==='accepted'){
        status=0;unconfirmed.delete(view.draftKey);drafts.delete(view.draftKey);view.replyImage=null;
        if(typeof result.provider_message_id==='string'&&result.provider_message_id)pending.providerId=result.provider_message_id;
        if(chat===view)view.replyInput.value='';
      }else if(result?.request_id===requestId&&result.state==='not_sent'){
        status=2;unconfirmed.delete(view.draftKey);
      }
    }catch{/* Preserve draft and do not repeat after an uncertain POST. */}
    finally{
      view.mutating=false;
      setText(pending.label,replyWords()[status]);
      if(chat===view&&still(ctx)&&!document.hidden){
        updateReplyButton(view);
        void readHistory(view,view.tail?'after':'latest');
      }
    }
  }
  function showContact(view,page) {
    const data=page?.contact;
    const valid=Number.isSafeInteger(data?.revision)&&data.revision>=0
      &&(data.phone===null||(typeof data.phone==='string'&&/^\+[1-9][0-9]{5,14}$/.test(data.phone)));
    view.contactButton.disabled=!valid;
    if(!valid&&view.contact.open)view.contact.close();
    if(!valid) {
      view.contactState=null;
      if(view.phoneInput){view.phoneInput.value='';view.phoneStatus.textContent='';}
      return;
    }
    if(!view.phoneInput) {
      const summary=el('div',contactWords()[0]);
      const form=el('form','','operator-client-panel-row');
      const input=el('input'); input.type='tel';input.autocomplete='off';input.maxLength=40;
      input.setAttribute('aria-label',contactWords()[0]);
      const save=el('button',contactWords()[1],'outline');save.type='submit';
      const status=el('span');status.setAttribute('role','status');
      const whatsapp=el('a');
      whatsapp.target='_blank';whatsapp.rel='noopener noreferrer';whatsapp.hidden=true;
      whatsapp.textContent=({ru:'Открыть WhatsApp',az:'WhatsApp aç',en:'Open WhatsApp'})[window.tenantI18n?.language]||'Open WhatsApp';
      form.append(input,save,status);view.contact.append(summary,form,whatsapp);
      view.whatsappLink=whatsapp;
      Object.assign(view,{phoneSummary:summary,phoneInput:input,phoneSave:save,phoneStatus:status});
      form.addEventListener('submit',ev=>{ev.preventDefault();void saveContact(view);});
    }
    const edit=data.can_edit===true&&page.work?.state==='accepted'&&Number.isSafeInteger(page.work.revision);
    if(!view.contactState||document.activeElement!==view.phoneInput||!edit){
      view.phoneInput.value=data.phone||'';
      view.contactState={revision:data.revision,workRevision:edit?page.work.revision:null};
    } else if(view.contactState.workRevision!==page.work.revision){
      view.contactState={revision:view.contactState.revision,workRevision:page.work.revision};
    }
    view.whatsappLink.hidden=!data.phone;
    if(data.phone)view.whatsappLink.href='https://wa.me/'+data.phone.slice(1);
    else view.whatsappLink.removeAttribute('href');
    view.phoneInput.readOnly=!edit||!!view.savingContact;
    view.phoneSave.hidden=!edit;
    view.phoneSave.disabled=!edit||!!view.savingContact;
    setText(view.phoneSummary,contactWords()[0]+(data.phone?' · '+data.phone:''));
  }
  async function saveContact(view) {
    if(chat!==view||!still(view.ctx)||view.savingContact||view.mutating||!view.contact.open
      ||!view.contactState?.workRevision||document.hidden||Date.now()>=(view.grantedUntil||0))return;
    const {ctx,contactState}=view, value=view.phoneInput.value.trim();
    const payload={expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
      channel_id:ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,
      expected_work_revision:contactState.workRevision,expected_contact_revision:contactState.revision,phone:value||null};
    view.savingContact=true;view.phoneSave.disabled=true;view.phoneInput.readOnly=true;
    clearTimeout(view.refresh); view.refresh=null;
    try{
      const response=await fetch(prefix+'dialogs/contact',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      if(chat!==view||!still(ctx)||Date.now()>=(view.grantedUntil||0))return;
      if(!response.ok){
        const payload=await response.json().catch(()=>null);
        if(chat!==view||!still(ctx)||Date.now()>=(view.grantedUntil||0))return;
        if([401,403,404].includes(response.status)&&payload?.error!=='contact_permission_denied')hideHistory(view);
        else{
          const language=window.tenantI18n?.language;
          const reasons={ru:{contact_permission_denied:'Нет права изменять контакт в CRM.',invalid_phone:'Укажи номер в формате +994… или 050…',contact_revision_changed:'Номер уже изменился. Проверь новое значение и попробуй снова.',work_revision_changed:'Состояние диалога изменилось. Открой его заново.'},az:{contact_permission_denied:'CRM-də əlaqəni dəyişmək icazəsi yoxdur.',invalid_phone:'Nömrəni +994… və ya 050… formatında daxil edin.',contact_revision_changed:'Nömrə dəyişib. Yeni məlumatı yoxlayıb yenidən cəhd edin.',work_revision_changed:'Dialoqun vəziyyəti dəyişib. Yenidən açın.'},en:{contact_permission_denied:'You do not have permission to edit the CRM contact.',invalid_phone:'Use an international number or a local Azerbaijani number.',contact_revision_changed:'The number changed. Check the current number and try again.',work_revision_changed:'The conversation changed. Reopen it.'}};
          if(chat===view&&still(ctx))setText(view.phoneStatus,reasons[language]?.[payload?.error]||contactWords()[3]);
        }
        return;
      }
      const result=await response.json();
      if(chat!==view||!still(ctx)||Date.now()>=(view.grantedUntil||0))return;
      view.contactState=null;
      showContact(view,{contact:result.contact,work:{state:'accepted',revision:contactState.workRevision}});
      setText(view.phoneStatus,contactWords()[2]);
    }catch{
      if(chat===view&&view.contact.open)setText(view.phoneStatus,contactWords()[3]);
    }finally{
      view.savingContact=false;
      if(chat===view&&still(ctx))void readHistory(view,view.tail?'after':'latest');
    }
  }
  function paintCompany(view) {
    if(chat!==view||!still(view.ctx)||view.company.hidden||!view.company.open
        ||document.hidden||Date.now()>=(view.grantedUntil||0))return;
    const work=view.companyWork;
    view.companyHandle=window.tenantDialogueCompany?.mount({
      host:view.companyBody, route:{...view.route,lead_id:'0',lifecycle:work},
      member:view.ctx.member, embedded:true, multiCompany:true, selectionOnly:true, zernio:true,
      isCurrent:()=>chat===view&&still(view.ctx)&&!view.company.hidden&&view.company.open
        &&!document.hidden&&Date.now()<(view.grantedUntil||0),
      onCompanySetChanged:name=>{
        if(chat===view&&still(view.ctx)&&!view.company.hidden&&Date.now()<(view.grantedUntil||0))
          setText(view.companySummary,view.companyLabel+(name?' · '+name:''));
      }
    });
  }
  function showCompany(view,page) {
    view.company.hidden=page?.zernio_company!==true;
    view.companyWork=page?.work?.state?{state:page.work.state,operator_id:page.work.revision}:null;
    if(view.company.hidden){
      view.companyHandle?.clear();view.companyHandle=null;view.company.open=false;
      setText(view.companySummary,view.companyLabel);
    }else if(view.company.open)paintCompany(view);
  }
  const taskCopy=()=>({
    ru:['Создать задачу','Не удалось открыть форму задачи. Проверьте доступ.','Задача создана.'],
    az:['Tapşırıq yarat','Tapşırıq forması açılmadı. İcazəni yoxlayın.','Tapşırıq yaradıldı.'],
    en:['Create task','Could not open the task form. Check access.','Task created.']
  }[window.tenantI18n?.language]||['Create task','Could not open the task form. Check access.','Task created.']);
  function showTaskAction(view,page) {
    const rev=view.row.journal_source_revision;
    view.taskOffered=page?.work?.state==='accepted'&&page.work_actions?.includes('close')===true
      &&/^[a-f0-9]{64}$/.test(rev||'')&&window.tenantTaskBridge?.canCreate?.()===true
      &&typeof window.tenantTaskFlow?.createFromDialog==='function';
    view.taskButton.hidden=!view.taskOffered;
    view.dealOffered=page?.work?.state==='accepted'&&page.work_actions?.includes('close')===true
      &&/^[a-f0-9]{64}$/.test(rev||'')&&window.tenantDealCreate?.canCreate?.()===true;
    view.dealButton.hidden=!view.dealOffered;
    setText(view.dealButton,window.tenantDealCreate?.label?.()||'Create deal');
    view.panelButton.hidden=view.company.hidden&&!view.taskOffered&&!view.dealOffered
      &&!(page&&/^[a-f0-9]{64}$/.test(rev||''));
    if(!page){view.documents.replaceChildren();setText(view.documentStatus,'');}
    if(view.panelButton.hidden&&view.sidebar.open)view.sidebar.close();
    view.taskButton.disabled=!!(view.taskOpening||view.mutating);
    setText(view.taskButton,window.tenantTaskBridge?.label?.()||taskCopy()[0]);
    if(!view.taskOffered){view.taskStatus.hidden=true;setText(view.taskStatus,'');}
  }
  const documentsCurrent=view=>chat===view&&still(view.ctx)&&view.shell.isConnected
    &&!document.hidden&&Date.now()<(view.grantedUntil||0);

  async function documentRequest(view,action,extra={}) {
    const route={provider:'tiktok',channel_id:view.ctx.source,
      conversation_id:view.row.thread,lead_id:0};
    const response=await fetch('/api/platform/dialog-documents',{
      method:'POST',credentials:'same-origin',cache:'no-store',signal:view.abort.signal,
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action,route,expected_route_revision:view.row.journal_source_revision,
        expected_tenant_id:view.ctx.member.tenant_id,expected_user_id:String(view.ctx.member.telegram_id),...extra})
    });
    const data=await response.json().catch(()=>null);
    if(!response.ok||data?.success!==true||!data.result)
      throw Object.assign(new Error(data?.error||'document_service_unavailable'),{status:response.status});
    return data.result;
  }

  async function refreshInternalComments(view) {
    if(!documentsCurrent(view)||view.notesRequest||view.commentSending)return;
    const revision=view.commentRevision, request=Symbol();
    view.notesRequest=request;
    const current=()=>documentsCurrent(view)&&view.notesRequest===request&&view.commentRevision===revision;
    try{
      const result=await documentRequest(view,'zernio_notes');
      if(!current()||result.route_revision!==view.row.journal_source_revision)return;
      for(const event of result.system_events||[]){
        if(typeof event?.id==='string'&&typeof event.kind==='string'&&typeof event.at==='string')view.systemEvents.set(event.id,event);
      }
      for(const note of result.notes||[]){
        if(typeof note?.id==='string'&&typeof note.note==='string'&&typeof note.at==='string')
          view.internalComments.set(note.id,note);
      }
      view.commentAllowed=result.can_comment===true;
      if(view.commentAllowed&&!view.commentForm.isConnected)view.footer.append(view.commentForm);
      view.selectComment(view.commentSelected);
      renderTimeline(view);
    }catch(error){
      if(current()&&[401,403,404,409].includes(error.status)){
        view.commentAllowed=false;
        view.selectComment(false);
      }
    }finally{
      if(view.notesRequest===request)view.notesRequest=null;
    }
  }

  async function sendInternalComment(view) {
    const note=view.commentInput.value.trim();
    if(!note||note.length>2000||!view.commentAllowed||!documentsCurrent(view)||view.commentSending)return;
    if(view.commentRequestText!==note){view.commentRequestText=note;view.commentRequestId=crypto.randomUUID();}
    view.notesRequest=null;
    view.commentSending=true;view.commentButton.disabled=true;view.commentStatus.textContent='';
    try{
      const result=await documentRequest(view,'zernio_comment',{
        request_id:view.commentRequestId,fields:{note}
      });
      if(!documentsCurrent(view)||result.route_revision!==view.row.journal_source_revision
          ||!Array.isArray(result.notes))throw new Error('external_route_changed');
      for(const event of result.system_events||[]){
        if(typeof event?.id==='string'&&typeof event.kind==='string'&&typeof event.at==='string')view.systemEvents.set(event.id,event);
      }
      view.internalComments.clear();
      for(const item of result.notes){
        if(typeof item?.id==='string'&&typeof item.note==='string'&&typeof item.at==='string')
          view.internalComments.set(item.id,item);
      }
      view.commentInput.value='';
      view.commentRequestId=null;view.commentRequestText=null;
      view.commentStatus.textContent=internalCommentWords()[2];
      renderTimeline(view);view.scroll.scrollTop=view.scroll.scrollHeight;
    }catch{
      if(chat===view)view.commentStatus.textContent=internalCommentWords()[3];
    }finally{
      view.commentSending=false;
      if(chat===view)view.commentButton.disabled=false;
    }
  }

  async function refreshDocuments(view) {
    if(!documentsCurrent(view)||!view.sidebar.open)return;
    const request=Symbol();
    view.documentsRequest=request;
    const current=()=>documentsCurrent(view)&&view.sidebar.open&&view.documentsRequest===request;
    try{
      const result=await documentRequest(view,'zernio_list');
      if(!current())return;
      if(result.route_revision!==view.row.journal_source_revision)throw new Error('external_route_changed');
      view.documents.replaceChildren();
      for(const kind of ['tasks','deals']){
        for(const record of result.documents?.[kind]||[]){
          const title=record.title||record.text||record.label||record.id;
          view.documents.append(el('span',title));
        }
      }
      setText(view.documentStatus,'');
    }catch{
      if(!current())return;
      view.documents.replaceChildren();
      const labels={ru:'Связанные задачи и сделки недоступны',az:'Əlaqəli tapşırıq və sövdələşmələr əlçatan deyil',en:'Linked tasks and deals are unavailable'};
      setText(view.documentStatus,labels[window.tenantI18n?.language]||labels.en);
    }
  }

  async function createDeal(view) {
    if(!documentsCurrent(view)||!view.dealOffered||view.mutating)return;
    // The shared form opens above the conversation. Close this native modal
    // first so the form is not behind its modal top layer.
    view.sidebar.close();
    await window.tenantDealCreate.open({
      dialogPhone:'',
      createRelated:async(kind,request_id,fields)=>{
        if(kind!=='deal'||!documentsCurrent(view)||!view.dealOffered)throw new Error('external_route_changed');
        const deal=await documentRequest(view,'zernio_create_deal',{request_id,fields});
        return deal;
      },
      onSaved:()=>{
        if(documentsCurrent(view)&&!view.panelButton.hidden)view.panelButton.click();
      }
    });
  }

  async function createTask(view) {
    const live=()=>chat===view&&still(view.ctx)&&view.shell.isConnected&&!document.hidden
      &&view.taskOffered&&!view.mutating&&Date.now()<(view.grantedUntil||0)
      &&window.tenantTaskBridge?.canCreate?.()===true;
    if(!live()||view.taskOpening)return;
    view.taskOpening=view.taskButton.disabled=true;view.taskStatus.hidden=true;
    view.sidebar.close();
    const origin={kind:'dialog',provider:'tiktok',channel_id:view.ctx.source,
      conversation_id:view.row.thread,source_revision:view.row.journal_source_revision};
    try{
      if(!await window.tenantTaskFlow.createFromDialog(live,origin,()=>{
        if(live()){
          setText(view.taskStatus,taskCopy()[2]);view.taskStatus.hidden=false;
          if(!view.sidebar.open)view.panelButton.click();
          else void refreshDocuments(view);
        }
      }))throw new Error('Task form unavailable');
    }catch{
      if(live()){
        setText(view.taskStatus,taskCopy()[1]);view.taskStatus.hidden=false;
        if(!view.sidebar.open)view.panelButton.click();
      }
    }finally{
      view.taskOpening=false;
      if(chat===view)view.taskButton.disabled=!!view.mutating;
    }
  }
  function hideHistory(view) {
    view.grantedUntil=0;
    paintCompanyPriority(view.companyPriority,null);
    view.workConflict=false;
    showWork(view,null); showPilot(view,null); showReply(view,null); showContact(view,null); showCompany(view,null); showTaskAction(view,null);
    setText(view.workStatus,''); view.workStatus.hidden=true;
    view.peer=null; showPeer(view);
    view.log.replaceChildren(); view.nodes.clear(); view.messages.length=0; view.systemEvents.clear();view.internalComments.clear();view.timelineNodes.clear();view.notesRequest=null;
    view.commentAllowed=false;view.selectComment(false);view.checked=false; view.next=null; view.tail=null; view.earlier.hidden=true;
    view.status.textContent=words()[6]; view.status.hidden=false;
  }
  async function markVisibleRead(view) {
    if(chat!==view||!still(view.ctx)||!view.readTracking||document.hidden||!document.hasFocus()||!view.scroll.getClientRects().length||!view.checked||view.moreAfter||
       Date.now()>=(view.grantedUntil||0)||view.scroll.scrollHeight-view.scroll.clientHeight-view.scroll.scrollTop>=24)return;
    const last=[...view.messages].reverse().find(message=>message.direction==='incoming');
    if(!last||view.markedRead===last.id||view.markingRead)return;
    view.markingRead=true;
    try{
      const response=await fetch(prefix+'dialogs/read',{method:'POST',credentials:'same-origin',cache:'no-store',
        redirect:'error',signal:view.abort.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({expected_tenant_id:view.ctx.member.tenant_id,expected_user_id:String(view.ctx.member.telegram_id),
          channel_id:view.ctx.source,thread:view.row.thread,expected_source_revision:view.row.journal_source_revision,message_id:last.id})});
      if(!response.ok)return;
      const result=await response.json();
      if(chat!==view||!still(view.ctx)||document.hidden||result.message_id!==last.id
        ||!Number.isSafeInteger(result.unread_count)||result.unread_count<0)return;
      view.markedRead=last.id;
      const row=view.ctx.rows.get(view.row.thread);
      if(row){row.unread_count=result.unread_count;draw(view.ctx);}
      if(view.ctx.unread?.has(view.row.thread)){
        view.ctx.unread.set(view.row.thread,result.unread_count);publishUnread(view.ctx);
      }
    }catch{/* Keep the badge until a server-confirmed read; never retry a send. */}
    finally{
      view.markingRead=false;
      const latest=[...view.messages].reverse().find(message=>message.direction==='incoming');
      if(view.markedRead===last.id&&latest&&latest.id!==last.id)void markVisibleRead(view);
    }
  }
  function scheduleHistory(view,delay){
    clearTimeout(view.refresh);
    view.refresh=setTimeout(()=>{
      view.refresh=null;
      void readHistory(view,view.tail?'after':'latest');
    },delay);
  }
    function readHistory(view,direction){
        if(chat!==view||view.pending||view.mutating||document.hidden)return;
        view.historyFlight=loadHistory(view,direction);
        return view.historyFlight;
    }
    async function loadHistory(view, direction) {
    if (chat!==view || view.pending || view.mutating || document.hidden) return;
        // A background read is visually silent. User actions wait for its
        // authoritative revision before sending their existing scoped CAS.
        view.pending=true;
    clearTimeout(view.refresh); view.refresh=null;
    const older=direction==='before'?view.next:null;
    const after=direction==='after'?view.tail:null;
    try {
      const started=Date.now();
      const page=await get(view.ctx,'dialogs',{thread:view.row.thread,expected_revision:view.row.journal_source_revision,before:older,after,limit:25},
        view.abort.signal);
      if (chat!==view || !still(view.ctx)) return;
      if (Date.now()-started>=15000 || page.thread!==view.row.thread
          || page.journal_source_revision!==view.row.journal_source_revision || page.read_only!==true
          || !Array.isArray(page.messages)) {
        hideHistory(view); return;
      }
      view.readTracking=page.read_tracking===true;
      for(const event of [...(page.operator_events||[]),...(page.ai_activity_events||[])]){
        if(typeof event?.id==='string'&&typeof event.kind==='string'&&typeof event.at==='string')view.systemEvents.set(event.id,event);
      }
      const replaced=view.nodes.size===0;
      const nextPeer=verifiedPeer(page.peer);
      if(JSON.stringify(nextPeer)!==JSON.stringify(view.peer)){
        view.peer=nextPeer;showPeer(view);
        for(const message of view.messages){
          if(message.direction==='incoming'){
            message.author_name=participantName(view.peer);
            setText(view.nodes.get(message.id)?.querySelector('.operator-message-origin > span[data-user-content]'),message.author_name);
          }
        }
      }
      const fresh=[],known=new Set(view.nodes.keys());
      for(const message of page.messages){
        if(typeof message.message!=='string'||!message.message||known.has(message.message))continue;
        known.add(message.message); fresh.push(normalizeMessage(message,view));
      }
      if(older)view.messages.unshift(...fresh);else view.messages.push(...fresh);
      for(const message of fresh){
        const article=renderMessage(view,message);
        view.nodes.set(message.id,article);
      }
      syncLocalReplies(view);
      // Reveal a jump only once the exact referenced message is loaded.
      // Add only the missing quote node; don't replace existing articles.
      if(fresh.length){
        const arrived=new Set(fresh.map(message=>message.id));
        for(const message of view.messages){
          const article=view.nodes.get(message.id);
          if(message._quote!==message.id&&arrived.has(message._quote)&&!article.querySelector('[data-quote-jump]')){
            const quote=renderMessage(view,message).querySelector('[data-quote-jump]');
            if(quote)article.prepend(quote);
          }
        }
      }
      renderTimeline(view);
      if(!view.checked&&replaced){
        const position=readingPositions.get(view.draftKey),anchor=view.nodes.get(position?.id);
        if(anchor)view.scroll.scrollTop+=anchor.getBoundingClientRect().top-view.scroll.getBoundingClientRect().top-position.offset;
      }
      if(older || !view.checked || replaced){view.next=page.next_before;view.checked=true;}
      if(!older&&page.next_after)view.tail=page.next_after;
      view.moreAfter=page.more_after===true;
      view.burst=view.moreAfter?(view.burst||0)+1:0;
      view.earlier.hidden=!view.next;
      clearTimeout(view.expiry);
      view.grantedUntil=started+15000;
      paintCompanyPriority(view.companyPriority,page);
      showWork(view,page); showPilot(view,page); showReply(view,page); showReview(view,page.manual_reply?.review);
      showContact(view,page); showCompany(view,page); showTaskAction(view,page);
      void refreshInternalComments(view);
      const replyOffered=view.replyRevision!==null;
      setText(view.status,replyOffered?'':direct()[0]);
      view.status.hidden=replyOffered;
      if(view.workConflict){
        view.workConflict=false;
        const current=page.work?.state;
        const workLabel=current==='closed'?3:current==='accepted'?2:6;
        setText(view.workStatus,workWords()[workLabel]); view.workStatus.hidden=false;
      }
      view.expiry=setTimeout(()=>hideHistory(view),Math.max(1,view.grantedUntil-Date.now()));
      void markVisibleRead(view);
      return true;
    } catch(err){
      if(chat===view && [401,403,404,409].includes(err.status)){
        drafts.delete(view.draftKey);
        hideHistory(view);
        if(err.status===404)view.ctx.rows.delete(view.row.thread);
        else view.ctx.rows.clear();
        draw(view.ctx);
      }
    } finally {
      view.pending=false; view.workButton.disabled=!!view.mutating; view.pilotButton.disabled=!!(view.mutating||view.pilotAttempted); updateReplyButton(view);
        if(chat===view&&!view.abort.signal.aborted){
          // Refresh against the current grant's deadline. A slow read must
          // not consume nearly all the time before the next renewal starts.
          const delay=view.grantedUntil>Date.now()
            ?Math.max(500,Math.min(10000,view.grantedUntil-Date.now()-7500)):10000;
          scheduleHistory(view,view.moreAfter&&view.burst<3?100:delay);
        }
    }
  }
  function mount(member,source,search,options={}) {
    const staff=options.staff===true;
    if(!valid(member,source,staff) || !id('view-dialogs')?.classList.contains('active')){
      // An exact task link does not change queue filters or add a list row.
      if(!source&&chat?.exactRoute&&chat.ctx===state&&id('view-dialogs')?.classList.contains('active')
          &&member?.tenant_id===state.member.tenant_id&&member?.telegram_id===state.member.telegram_id&&staff===state.staff){
        host.remove();return;
      }
      if(state)reset();return;
    }
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source,staff]);
    if(state?.key!==key){reset();state={member,source,key,staff,rows:new Map(),abort:new AbortController()};}
    const queue=['new','active','completed'].includes(options.queue)?options.queue:null;
    const age=['new','old'].includes(options.companyAge)?options.companyAge:null;
    const unread=options.unreadOnly===true;
    if(state.queue!==queue||state.companyAge!==age||state.unreadOnly!==unread){
      state.queue=queue;state.companyAge=age;state.unreadOnly=unread;state.rows.clear();state.next=null;state.paged=false;state.failed=false;
      state.listGrantedUntil=0;state.countRows=null;state.countComplete=false;
      state.listRequest?.abort();
      if(state.started&&!state.loading)scheduleList(state,0);
    }
    state.projectionScope=options.projectionScope;state.search=String(search||'').toLowerCase();
    if(host.parentElement!==id('operatorRows'))id('operatorRows')?.append(host);
    if(!state.started){state.started=true;void list(state,null);} else draw(state);
  }
  function openRoute(member,source,route,options={}) {
    const staff=options.staff===true;
    if(!valid(member,source,staff)||route?.provider!=='tiktok'||route.channel_id!==source
        ||typeof route.conversation_id!=='string'||!route.conversation_id
        ||!/^[a-f0-9]{64}$/.test(route.source_revision||'')||!id('view-dialogs')?.classList.contains('active'))return false;
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source,staff]);
    if(state?.key!==key){
      reset();state={member,source,key,staff,rows:new Map(),search:'',abort:new AbortController()};
    }
    return open(state,{thread:route.conversation_id,journal_source_revision:route.source_revision},true,options);
  }
  async function openBell(member,source,route,stillCurrent){
    if(!stillCurrent()||openRoute(member,source,route)!==true)return false;
    const view=chat;
    const loaded=view?.checked&&Date.now()<view.grantedUntil||await view?.firstHistory;
    return loaded===true&&chat===view&&stillCurrent()&&view.row.thread===route.conversation_id
      &&view.row.journal_source_revision===route.source_revision&&Date.now()<view.grantedUntil;
  }
  const publicLabels={
    ru:['Ответить публично','Опубликовать ответ','Отмена','Публичный ответ в TikTok','TikTok принял ответ.','Отправка не подтверждена. Проверьте TikTok и не повторяйте ответ.','Ответ не отправлен. Проверьте доступ и обновите комментарии.','Комментарии TikTok'],
    az:['Açıq cavab ver','Cavabı dərc et','Ləğv et','TikTok-da açıq cavab','TikTok cavabı qəbul etdi.','Göndəriş təsdiqlənməyib. TikTok-u yoxlayın və cavabı təkrarlamayın.','Cavab göndərilmədi. Girişi yoxlayın və şərhləri yeniləyin.','TikTok şərhləri'],
    en:['Reply publicly','Publish reply','Cancel','Public reply on TikTok','TikTok accepted the reply.','Send not confirmed. Check TikTok and do not resend.','No reply sent. Check access and refresh the comments.','TikTok comments'],
  };
  function commentComposer(ctx,row,comment,current,onAccepted,attempts,footer){
    const language=publicLabels[window.tenantI18n?.language]||publicLabels.ru;
    const name=row.video+':'+comment.comment;
    const wrap=el('div'), note=el('p','','operator-comment-note'), form=el('form','','operator-composer operator-comment-composer');
    const input=el('textarea');input.maxLength=1000;input.rows=footer?1:2;
    input.placeholder=language[3];input.setAttribute('aria-label',language[3]);
    note.setAttribute('role','status');
    form.hidden=true;
    const start=button(language[0],()=>{
      if(!current()||attempts.has(name))return;
      if(footer)footer.replaceChildren(form);
      form.hidden=false;input.focus();
    });
    const close=button(language[2],()=>{form.hidden=true;if(footer?.firstElementChild===form)footer.replaceChildren();start.focus();});
    const send=el('button',language[1],'operator-comment-send');send.type='submit';send.disabled=true;
    input.oninput=()=>{send.disabled=!input.value.trim();};
    send.setAttribute('aria-label',language[1]);send.title=language[1];send.textContent='↑';
    window.tenantDialogComposer?.setSendIcon?.(send);
    const context=el('div','','operator-comment-context'),quote=el('div','','operator-comment-quote-parent');
    const displayAuthor=comment.username?'@'+comment.username:'TikTok';
    quote.append(el('strong',language[3]+' · '+displayAuthor,'operator-comment-target'));
    if(comment.text)quote.append(el('span',comment.text,'operator-comment-quote'));
    context.append(quote,close);
    const field=el('div','','operator-comment-field');field.append(input,send);
    form.append(context,field);
    const prior=attempts.get(name);
    if(prior){
      start.hidden=true;
      note.textContent=prior==='confirmed'?language[4]:language[5];
    }
    form.onsubmit=async event=>{
      event.preventDefault();
      if(!current()||attempts.has(name)||send.disabled||!input.value.trim())return;
      const request_id=globalThis.crypto?.randomUUID?.();
      if(!request_id){note.textContent=language[6];return;}
      send.disabled=close.disabled=input.disabled=true;
      attempts.set(name,'pending');
      const payload={expected_tenant_id:ctx.member.tenant_id,expected_user_id:String(ctx.member.telegram_id),
        channel_id:ctx.source,request_id,post:row.video,comment:comment.comment,
        expected_source_revision:comment.public_reply_revision,text:input.value.trim()};
      let state='unknown';
      try{
        const response=await fetch(prefix+'comments/reply',{method:'POST',credentials:'same-origin',
          cache:'no-store',signal:ctx.abort.signal,redirect:'error',
          headers:{'Content-Type':'application/json','Accept':'application/json'},body:JSON.stringify(payload)});
        const result=await response.json();
        if(response.ok&&result.request_id===request_id&&result.state==='confirmed')state='confirmed';
        else if(!response.ok&&[400,403,404,409].includes(response.status)&&
          ['invalid_request','invalid_comment_request','invalid_comment_reply','comments_unavailable',
           'external_route_changed','route_context_changed','public_reply_target_unverified',
           'public_reply_capability_unverified'].includes(result.error))state='not_sent';
      }catch{}
      if(state==='not_sent')attempts.delete(name);else attempts.set(name,state);
      if(!current())return;
      if(state==='confirmed'){
        input.value='';form.hidden=true;start.hidden=true;note.textContent=language[4];
        if(footer?.firstElementChild===form)footer.replaceChildren();
        onAccepted();
      }else if(state==='not_sent'){
        input.disabled=close.disabled=send.disabled=false;note.textContent=language[6];
      }else{start.hidden=true;note.textContent=language[5];}
    };
    wrap.append(start,note);if(!footer)wrap.append(form);
    wrap.replyButton=start;
    return wrap;
  }
  function mountComments(member,source,signal,panel) {
    if(!valid(member,source,member?.role!=='owner') || signal.aborted)return;
    const ctx={member,source,abort:new AbortController()};
    signal.addEventListener('abort',()=>ctx.abort.abort(),{once:true});
    const scope=ctx.abort.signal;
    const posts=el('div'), active=el('div','','operator-chat-history'), attempts=new Map();
    const header=el('header','','operator-publication-head'),heading=el('h3');header.hidden=true;header.append(heading);
    const fallback=({ru:'Без названия',az:'Başlıqsız',en:'Untitled'})[window.tenantI18n?.language]||'Untitled';
    const title=(row)=>String(row.caption||row.title||'').trim()||fallback;
    const publicationUrl=row=>{
      if(!/^[1-9][0-9]{0,24}$/.test(row.video))return '';
      const url=typeof row.permalink==='string'&&row.permalink.match(/^https:\/\/(?:www\.)?tiktok\.com\/@[\w.-]+\/(?:video|photo)\/([0-9]+)\/?$/);
      return url?.[1]===row.video?row.permalink:'https://www.tiktok.com/player/v1/'+row.video;
    };
    let selected=null, version=0, loading=false,restoreKey='';
    const restoreEntries=new Map(), loadedBranches=new Map();
    let publicationsLoaded=false,refresh;
    panel.bindRestore?.(key=>{restoreKey=key;const entry=restoreEntries.get(key);if(entry){restoreKey='';entry(false);}});
    const postPage=async (before,quiet=false)=>{
      if(loading||scope.aborted)return; loading=true;
      try{
        const page=await get(ctx,'comments',{before,limit:25});
        if(scope.aborted)return;
        const retain=quiet&&publicationsLoaded;
        const wasEmpty=!restoreEntries.size;
        if(!retain)posts.querySelector('[data-zernio-more]')?.remove();
        if(!before&&!retain){
          posts.replaceChildren();restoreEntries.clear();selected=null;version++;header.hidden=true;panel.footer?.replaceChildren();
          active.replaceChildren(el('p',words()[4]));
        }
        publicationsLoaded=true;
        for(const row of page.posts){
          const key=JSON.stringify([source,row.video,row.source_revision]);
          if(restoreEntries.has(key))continue;
          posts.querySelector('[data-publications-empty]')?.remove();
          const entry=el('button','','operator-row');entry.type='button';
          entry.append(el('span',title(row),'operator-publication-name'));panel.markPublication?.(entry);
          entry.append(el('span',date(row.observed_at),'operator-publication-date'));
          const select=focus=>{posts.querySelectorAll('[aria-pressed]').forEach(b=>b.setAttribute('aria-pressed',String(b===entry)));
            selected=row;version++;loadedBranches.clear();const caption=title(row);
            if(window.tenantPublicationHeading)window.tenantPublicationHeading(heading,caption,publicationUrl(row));
            else heading.textContent=caption;
            header.hidden=false;
            panel.footer?.replaceChildren();active.replaceChildren();
            panel.select({focus,key}); void branch(row,active,null,null,version);
          };
          entry.onclick=()=>select(true);restoreEntries.set(key,select);
          entry.setAttribute('aria-pressed','false'); posts.insertBefore(entry,posts.querySelector('[data-zernio-more]'));
        }
        if(restoreKey&&restoreEntries.has(restoreKey)){const select=restoreEntries.get(restoreKey);restoreKey='';select(false);}
        if(!posts.children.length){const empty=el('p',words()[5]);empty.dataset.publicationsEmpty='';posts.append(empty);}
        if((!retain||wasEmpty)&&page.next_before){const more=button(words()[2],()=>postPage(page.next_before));more.dataset.zernioMore='';posts.append(more);}
        return true;
      }catch{
        if(!scope.aborted&&!publicationsLoaded)posts.replaceChildren(el('p',words()[6]));
        if(!quiet)refresh?.fail();
        return false;
      }finally{loading=false;}
    };
    const branch=async (row,target,parent,after,stamp,quiet=false)=>{
      if(scope.aborted||selected!==row||stamp!==version)return;
      try{
        const page=await get(ctx,'comments',{post:row.video,expected_source_revision:row.source_revision,parent,after,limit:10});
        if(scope.aborted||selected!==row||stamp!==version)return;
        target.querySelector(':scope > [data-zernio-more]')?.remove();
        if(!after&&!quiet)target.replaceChildren();
        loadedBranches.set(target,{row,parent,after,stamp});
        const existing=new Set([...target.children].map(child=>child.dataset.tiktokComment));
        for(const comment of page.comments){
          if(existing.has(comment.comment))continue;
          target.querySelector(':scope > [data-comments-empty]')?.remove();
          const line=el('article','','operator-comment-entry'), content=el('div','','operator-comment-content');
          line.dataset.tiktokComment=comment.comment;
          if(comment.own===true)line.dataset.commentOwn='true';
          const author=comment.username?'@'+comment.username:'TikTok';
          const avatar=el('span',comment.username?.slice(0,1).toUpperCase()||'T','operator-row-avatar');
          avatar.setAttribute('aria-hidden','true');
          const bubble=el('div','','operator-comment-bubble'), controls=el('div','','operator-comment-actions');
          bubble.append(el('strong',author),el('p',comment.text||''),el('time',date(comment.created_at)));
          if(comment.ad===true){
            const ad={ru:'Реклама',az:'Reklam',en:'Ad'};
            bubble.append(el('small',ad[window.tenantI18n?.language]||ad.en,'operator-comment-meta'));
          }
          const children=el('div','','operator-comment-replies'); children.hidden=true;
          let loaded=false;
          controls.append(button(words()[7],()=>{children.hidden=!children.hidden;
            if(!loaded&&!children.hidden){loaded=true;void branch(row,children,comment.comment,null,stamp);}}));
          if(page.read_only===false&&/^[a-f0-9]{64}$/.test(comment.public_reply_revision||'')){
            const composer=commentComposer(ctx,row,comment,()=>!scope.aborted&&selected===row&&stamp===version&&content.isConnected,
              ()=>{loaded=true;children.hidden=false;void branch(row,children,comment.comment,null,stamp);},attempts,panel.footer);
            if(panel.markPublication){
              const menu=el('details','','operator-comment-actions-popup'),summary=el('summary','⋯');
              const labels={ru:'Действия с комментарием',az:'Şərh əməliyyatları',en:'Comment actions'};
              summary.setAttribute('aria-label',labels[window.tenantI18n?.language]||labels.ru);
              const menuReply=button(publicLabels[window.tenantI18n?.language]?.[0]||publicLabels.ru[0],()=>{
                menu.open=false;composer.replyButton.click();
              });
              composer.classList.add('operator-comment-reply-inline');
              menu.append(summary,menuReply);controls.append(menu,composer);
              window.tenantOperator?.bindPublicCommentMenu?.(bubble,menu,scope);
              window.tenantOperator?.bindPublicCommentReply?.(bubble,()=>composer.replyButton.click(),menu);
            }else controls.append(composer);
          }else if(panel.markPublication){
            const labels={
              ru:['Ответ на архивный комментарий недоступен','Ответ на этот комментарий недоступен'],
              az:['Arxiv şərhinə cavab vermək mümkün deyil','Bu şərhə cavab vermək mümkün deyil'],
              en:['Replies are unavailable for archived comments','Replies are unavailable for this comment'],
            };
            const note=(labels[window.tenantI18n?.language]||labels.en)[comment.historical_only?0:1];
            controls.append(el('small',note,'operator-comment-reply-unavailable'));
            const url=publicationUrl(row);
            if(url){
              const openLabels={ru:'Открыть публикацию в TikTok',az:'Paylaşımı TikTok-da aç',en:'Open post on TikTok'};
              const link=el('a',openLabels[window.tenantI18n?.language]||openLabels.en,'operator-comment-open-original');
              link.href=url;link.target='_blank';link.rel='noopener noreferrer';controls.append(link);
            }
          }
          content.append(bubble,controls,children);line.append(avatar,content);target.append(line);
        }
        if(!target.children.length){const empty=el('p',words()[5]);empty.dataset.commentsEmpty='';target.append(empty);}
        if(page.next_after){const more=button(words()[2],()=>branch(row,target,parent,page.next_after,stamp));more.dataset.zernioMore='';target.append(more);}
        return true;
      }catch{if(!scope.aborted&&selected===row&&stamp===version){
        loadedBranches.set(target,{row,parent,after,stamp});
        if(!quiet&&!target.children.length){const error=el('p',words()[6]);error.dataset.commentsEmpty='';target.append(error);}
        if(!quiet)refresh?.fail();
        return false;
      }}
    };
    active.append(el('p',words()[4]));
    panel.list.append(posts);
    panel.detail.append(header,active);
    for(const event of ['tenant-auth-pending','tenant-auth-invalid'])
      document.addEventListener(event,()=>{ctx.abort.abort();posts.replaceChildren();active.replaceChildren();},{signal:scope});
    refresh=window.tenantCommentRefresh?.(scope,async()=>{
      const results=await Promise.all([postPage(null,true),...[...loadedBranches].filter(([target])=>target.isConnected&&!target.hidden)
        .map(([target,item])=>branch(item.row,target,item.parent,item.after,item.stamp,true))]);
      return !results.includes(false);
    });
    if(refresh)panel.list.prepend(refresh.retry);
    else void postPage(null);
  }
  for(const event of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(event,reset);
  document.addEventListener('tenant-view', e=>{if(e.detail?.view!=='dialogs')reset();});
  window.addEventListener('focus',()=>{if(chat)void markVisibleRead(chat);});
  document.addEventListener('visibilitychange',()=>{
    if(state&&!document.hidden){
      expireStaffRows(state);
      // Keep the regular polling schedule while the staff preview grant is valid.
      if(state.staff&&Date.now()>=(state.listGrantedUntil||0)&&!state.loading)
        void list(state,null,true);
    }
    if(!chat||document.hidden||chat.pending||chat.mutating)return;
    const remaining=(chat.grantedUntil||0)-Date.now();
    if(remaining<=0){
      if(chat.checked)hideHistory(chat);
      void readHistory(chat,'latest');
    }else if(chat.refresh==null){
      // The scheduled poll may have fired while the tab was hidden.
      scheduleHistory(chat,Math.max(0,remaining-5000));
    }
  });
  window.tenantZernioTrial={unreadProjection,mount,mountComments,openRoute,openBell,close,reset,hasActiveChat:()=>!!chat,activeRoute:()=>chat?{provider:'tiktok',zernio:true,channel_id:chat.ctx.source,conversation_id:chat.row.thread,source_revision:chat.row.journal_source_revision}:null};
})();
