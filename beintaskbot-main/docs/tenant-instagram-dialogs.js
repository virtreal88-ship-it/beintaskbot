/* Instagram Direct adapter for the operator list, message renderer and composer. */
(() => {
  const byId = id => document.getElementById(id);
  const el = (tag, cls) => { const node=document.createElement(tag); if(cls)node.className=cls; return node; };
  const host=el('div'); host.style.display='contents';host.dataset.instagramDialogRows='';
  const ageControls=el('div');ageControls.style.order='10001';ageControls.dataset.instagramAgeControls='';
  const ageMore=el('button','outline'),ageRefresh=el('button','outline'),ageNotice=el('p');
  ageMore.type=ageRefresh.type='button';ageNotice.setAttribute('role','status');
  ageMore.dataset.instagramAgeAction='more';ageRefresh.dataset.instagramAgeAction='refresh';
  ageControls.append(ageNotice,ageMore,ageRefresh);
  const copy = {
    ru:['Запрос на переписку','Сообщение','Отправить','Результат отправки неизвестен','Чат временно недоступен','Предыдущие сообщения','Назад','Ответ доступен в течение 24 часов после сообщения клиента.','Meta отклонила отправку.'],
    az:['Mesaj sorğusu','Mesaj','Göndər','Göndərmə nəticəsi məlum deyil','Dialoq müvəqqəti əlçatan deyil','Əvvəlki mesajlar','Geri','Müştərinin mesajından sonra 24 saat ərzində cavab verə bilərsiniz.','Meta mesajı qəbul etmədi.'],
    en:['Message request','Message','Send','Send outcome unknown','Chat temporarily unavailable','Earlier messages','Back','Reply within 24 hours of the customer’s message.','Meta rejected this message.'],
  };
  const labels=()=>copy[window.tenantI18n?.language]||copy.az;
  const ageLabels=()=>({
    ru:['Ещё из Instagram','Обновить Instagram','Подходящих диалогов Instagram пока нет.','Не удалось загрузить отфильтрованный список Instagram.'],
    az:['Daha çox Instagram dialoqu','Instagram-ı yenilə','Uyğun Instagram dialoqu hələ yoxdur.','Instagram siyahısını yükləmək mümkün olmadı.'],
    en:['More Instagram chats','Refresh Instagram','No matching Instagram chats yet.','Could not load the filtered Instagram list.']
  }[window.tenantI18n?.language]||['More Instagram chats','Refresh Instagram','No matching Instagram chats yet.','Could not load the filtered Instagram list.']);
  const workCopy={
    ru:{offline:'Для работы с диалогом включите статус «В сети».',waiting:'Ожидает',accepted:'В работе',closed:'Завершён',account:'Аккаунт Instagram',client:'Клиент',handler:'Ответственный',none:'Не назначен',new:'Новые сообщения',source_readonly:'Только просмотр',accept_required:'Примите диалог, чтобы ответить.',other_operator:'Диалог ведёт другой сотрудник.',closed_reason:'Диалог завершён.',no_recipient:'Meta не подтвердила получателя.',changed:'Диалог изменился. Проверьте его состояние.',empty:'Нет доступных сотрудников',pick:'Выберите сотрудника',too_long:'Текст превышает 1000 байт.'},
    az:{offline:'Dialoqla işləmək üçün statusu «Onlayn» edin.',waiting:'Gözləyir',accepted:'İşdədir',closed:'Tamamlanıb',account:'Instagram hesabı',client:'Müştəri',handler:'Məsul şəxs',none:'Təyin edilməyib',new:'Yeni mesajlar',source_readonly:'Yalnız baxış',accept_required:'Cavab vermək üçün dialoqu qəbul edin.',other_operator:'Dialoqu başqa əməkdaş aparır.',closed_reason:'Dialoq tamamlanıb.',no_recipient:'Meta alıcını təsdiqləməyib.',changed:'Dialoq dəyişdi. Vəziyyətini yoxlayın.',empty:'Uyğun əməkdaş yoxdur',pick:'Əməkdaş seçin',too_long:'Mətn 1000 baytdan çoxdur.'},
    en:{offline:'Set your work status to Online to handle this chat.',waiting:'Waiting',accepted:'In progress',closed:'Completed',account:'Instagram account',client:'Customer',handler:'Responsible employee',none:'Unassigned',new:'New messages',source_readonly:'Read only',accept_required:'Accept the dialogue to reply.',other_operator:'Another employee is handling this dialogue.',closed_reason:'This dialogue is completed.',no_recipient:'Meta has not confirmed the recipient.',changed:'The dialogue changed. Check its current state.',empty:'No eligible employees',pick:'Select an employee',too_long:'The text exceeds 1000 bytes.'}
  };
  const words=()=>workCopy[window.tenantI18n?.language]||workCopy.en;
  const current=view=>selected===view&&!view.abort.signal.aborted;
  const atEnd=log=>log.scrollHeight-log.clientHeight-log.scrollTop<32;
  const changed=()=>document.dispatchEvent(new Event('tenant-instagram-work-changed'));
  function mobileWork(member){
    const view=selected,ctx=context;
    if(!view||!ctx||!current(view)||!view.historyLoaded||view.restoringWork||
        String(ctx.member.tenant_id)!==String(member?.tenant_id)||String(ctx.member.telegram_id)!==String(member?.telegram_id)||
        !view.paintedScope||!view.readAccess?.allows(view.paintedScope)||view.work?.source_revision!==view.route.source_revision)return;
    const log=view.log,top=log.getBoundingClientRect().top;
    const anchor=atEnd(log)?null:[...log.children].find(node=>node.dataset.messageId&&node.getBoundingClientRect().bottom>top);
    return {route:view.route,draft:view.canReply?view.input.value:undefined,quote:view.canReply?view.media?.quoteId():undefined,
      position:anchor?{id:anchor.dataset.messageId,offset:anchor.getBoundingClientRect().top-top,
        oldestId:view.items[0]?.id,loadedCount:view.items.length}:atEnd(log)?{atBottom:true}:undefined};
  }
  let context, selected;
  const readingWork=new Map();
  const noticeQuery=new URLSearchParams(location.search);
  const noticeId=noticeQuery.get('view')==='dialogs'&&noticeQuery.get('instagram_notice');
  let noticeHandled=false;
  async function request(ctx, params, data, signal) {
    const query=new URLSearchParams({...params,expected_tenant_id:ctx.member.tenant_id,expected_user_id:ctx.member.telegram_id});
    const cache=!data && !params.queue_revision && window.tenantDialogOnlineCache;
    const key=JSON.stringify(['instagram',ctx.source,query.toString()]);
    const hit=cache && await cache.lookup('page',key,ctx.member.tenant_id,ctx.member.telegram_id);
    const fetchPage=proof=>fetch('/api/platform/integrations/instagram/dialogs?'+query,{
      credentials:'same-origin',cache:'no-store',method:data?'POST':'GET',signal,
      headers:data?{'Content-Type':'application/json'}:proof?{'If-None-Match':proof}:{},
      ...(data && {body:JSON.stringify(data)}),
    });
    let res=await fetchPage(hit?.meta?.proof);
    if(res.status===304){
      const stored=res.headers.get('ETag')===hit?.meta?.proof && await cache.read(hit);
      if(stored)return stored;
      res=await fetchPage();
    }
    if(!res.ok){
      const payload=await res.json().catch(()=>({}));
      throw Object.assign(Error(labels()[4]),{status:res.status,errorCode:payload.error});
    }
    const result=await res.json(), proof=res.headers.get('ETag');
    if(hit&&proof&&!signal.aborted)void cache.write(hit,proof,structuredClone(result),new Blob([JSON.stringify(result)]).size);
    return result;
  }
  function close(){
    if(!selected)return;
    const snapshot=mobileWork(context?.member);
    if(snapshot?.position){
      if(readingWork.size>=30)readingWork.delete(readingWork.keys().next().value);
      readingWork.set(selected.draftKey,snapshot);
    }
    selected.abort.abort();
    selected.readAccess?.close();
    clearTimeout(selected.historyTimer);
    selected.media?.dispose();
    selected.emoji?.dispose();
    selected.crmPanel?.abort?.();
    selected.panel.remove();
    selected=null;
  }
  function reset(){
    const wasOpen=!!selected;
    close();readingWork.clear();
    if(context){context.abort.abort();context.ageView?.abort.abort();clearTimeout(context.timer);clearTimeout(context.watchRetry);context.resumeWatch?.();}
    context=null;
    ageControls.remove();
    host.replaceChildren();host.remove();
    window.tenantOperator?.setInstagramCommentUnread?.(null);
    window.tenantOperator?.setInstagramListCount?.(0,false);
    window.tenantOperator?.setInstagramUnread?.(0);
    if(wasOpen)window.tenantOperator?.closeDialog(false,true,true);
  }
  function inQueue(ctx,row){
    const state=row.work?.state, operator=row.work?.operator;
    if(ctx.own&&String(operator)!==String(ctx.member.telegram_id))return false;
    if(ctx.queue==='completed')return state==='closed';
    if(ctx.queue==='new')return state==='waiting'&&!operator&&Boolean(row.work?.last_incoming);
    if(ctx.queue==='active'){
      if(state==='closed')return false;
      // Keep other employees' accepted dialogs discoverable via All if the
      // server grants view access, without leaving them in this staff queue.
      if(ctx.member.role!=='owner'&&state==='accepted'&&String(operator)!==String(ctx.member.telegram_id))return false;
    }
    return true;
  }
  function matchesQueueCard(ctx,row){
    return !!row.work?.source_revision&&(!ctx.search||[row.title,row.username].some(v=>v?.toLowerCase().includes(ctx.search)))&&inQueue(ctx,row);
  }
  function unreadProjection(scope){
    const ctx=context;
    if(!ctx||ctx.hideList||ctx.projectionScope!==scope)return null;
    const view=ctx.ageView;
    if(view?(view.failed||view.unreadGeneration!==ctx.projectionGeneration):ctx.unreadGeneration!==ctx.projectionGeneration)return null;
    const rows=view?view.rows.values():ctx.rows;
    return {count:[...rows].filter(row=>Number(row.unread)>0&&matchesQueueCard(ctx,row)).length,
      complete:!view||view.next===null};
  }
  function draw(ctx){
    if(context!==ctx)return;
    const op=window.tenantOperator,visible=new Set();
    const ageView=ctx.ageView;
    for(const row of ageView?ageView.rows.values():ctx.rows){
      if(ctx.hideList||(ctx.unreadOnly&&!(Number(row.unread)>0))||!matchesQueueCard(ctx,row))continue;
      visible.add(row.id);
      const key=JSON.stringify([row,selected?.row.id===row.id,ctx.queue,window.tenantI18n?.language]);
      const cached=ctx.buttons.get(row.id);
      if(cached?.key===key)continue;
      const button=cached?.button||el('button','operator-row');button.type='button';button.setAttribute('role','option');
      button.setAttribute('aria-selected',String(selected?.row.id===row.id));
      button.dataset.threadKey=JSON.stringify(['instagram',ctx.source,row.id]);
      const at=new Date(row.updated/1000).toISOString();button.dataset.listMessageAt=at;
      const avatar=el('span');avatar.textContent=(row.title||'I').slice(0,1);
      if(row.avatar){
        try{
          const url=new URL(row.avatar);
          if(url.protocol==='https:'&&!url.username&&!url.password&&/\.(cdninstagram\.com|fbcdn\.net)$/.test(url.hostname)){
            const image=el('img','operator-row-avatar-image');image.alt='';image.loading='lazy';image.referrerPolicy='no-referrer';image.src=url.href;avatar.append(image);
          }
        }catch{}
      }
      const fresh=button.cloneNode(false);
      fresh.innerHTML=op.dialogRowContent({name:row.title,source:'instagram',identityText:row.username?'@'+row.username:'Instagram',
        timeText:op.formatDialogListTime(at),avatar:avatar.innerHTML,lifecycle:op.cardLifecycleBadge({lifecycle_enabled:!!row.work,lifecycle:row.work}),unread:row.unread,
        sourceLabel:row.pending?labels()[0]:'Instagram',preview:row.preview,needsEmployee:row.needs_employee===true});
      const companyBadge=window.tenantCompanyPriorityBadge?.(row.new_companies)||'';
      if(companyBadge)fresh.insertAdjacentHTML('beforeend',companyBadge);
      if(op.patchDialogRow)op.patchDialogRow(button,fresh);
      else button.replaceChildren(...fresh.childNodes);
      button.onclick=()=>open(ctx,row);ctx.buttons.set(row.id,{key,button});
      if(button.parentNode!==host)host.append(button);
    }
    for(const [id,entry] of ctx.buttons){
      if(!visible.has(id)){entry.button.remove();ctx.buttons.delete(id);}
    }
    const parent=byId('operatorRows');
    if(host.parentNode!==parent)parent.append(host);
    if(!ctx.hideList&&ageView){
      const [more,refresh,empty,failed]=ageLabels();
      ageMore.hidden=ageView.next===null;ageMore.disabled=!!ageView.loading;
      ageRefresh.hidden=!ageView.ready;ageRefresh.disabled=!!ageView.loading;
      ageMore.textContent=more;ageRefresh.textContent=refresh;
      ageMore.onclick=()=>void loadAgePage(ctx,true);
      ageRefresh.onclick=()=>void loadAgePage(ctx,false);
      ageNotice.textContent=ageView.failed?failed:ageView.ready&&!visible.size&&ageView.next===null?empty:'';
      ageNotice.hidden=!ageNotice.textContent;
      if(ageControls.parentNode!==parent)parent.append(ageControls);
    }else ageControls.remove();
    op?.setInstagramListCount?.(visible.size,!ctx.hideList&&(ageView?ageView.next!==null:!ctx.loaded&&visible.size>0));
    op?.sortDialogRows?.();
  }
  function paintPermissions(view){
    view.input.disabled=!view.canReply;
    view.input.readOnly=view.sending;
    view.send.disabled=!view.canReply||view.sending||view.changing;
    view.media?.update();
    view.choices?.update();
    view.tabs?.setCommentAllowed(view.canComment&&!view.changing);
    const reason=view.sendReason;
    view.reason.textContent=view.canReply?'':reason==='outside_window'?labels()[7]:words()[reason==='closed'?'closed_reason':reason]||'';
    view.reason.hidden=!view.reason.textContent;
  }
  function renderWork(view){
    const work=view.work;
    // The work revision may advance on each incoming message. Only the
    // displayed actions and their authorization scope determine the controls.
    const signature=JSON.stringify([work?.source_revision,work?.state,work?.operator,work?.employee_name,
      work?.available_actions,work?.no_reply_marked,view.changing,window.tenantI18n?.language]);
    if(view.workSignature===signature)return;
    view.workSignature=signature;
    const state=words()[work?.state]||'',name=work?.employee_name||'';
    view.lifecycle.textContent=[state,name].filter(Boolean).join(' · ');
    view.handler.textContent=name||words().none;
    view.entry.replaceChildren();view.active.replaceChildren();view.menu.replaceChildren();
    for(const action of work?.available_actions||[]){
      if(!['accept','start','takeover','dismiss','close','transfer','resume_ai'].includes(action))continue;
      const entry=['accept','start','takeover'].includes(action);
      const button=el('button',entry?'primary':'outline');
      button.type='button';
      button.textContent=action==='resume_ai'?({ru:'Возобновить ИИ',az:'AI-ni bərpa et',en:'Resume AI'}[window.tenantI18n?.language]||'AI-ni bərpa et'):window.tenantOperator.lifecycleText(action);
      if(action!=='resume_ai')window.tenantOperator.decorateLifecycleAction(button,action);
      else button.dataset.resumeAi='';
      button.disabled=view.changing;
      if(action==='dismiss'&&work.no_reply_marked){button.disabled=true;button.setAttribute('aria-pressed','true');}
      button.onclick=async()=>{
        const work=view.work;
        if(!current(view)||view.changing||!work?.available_actions?.includes(action))return;
        const ctx=context;
        if(action==='transfer'&&!view.menu.querySelector('select')){
          button.disabled=true;
          try{
            const data=await request(ctx,{thread:view.row.id,transfer_targets:'1',source_revision:work.source_revision},null,view.abort.signal);
            if(!current(view)||!button.isConnected||view.work?.revision!==work.revision)return;
            if(!data.targets?.length){view.notice.textContent=words().empty;return;}
            const select=el('select');select.setAttribute('aria-label',words().pick);select.add(new Option(words().pick,''));
            for(const employee of data.targets)select.add(new Option(employee.name,employee.id));
            button.before(select);select.focus();
          }catch(error){if(current(view))view.notice.textContent=error.message;}
          finally{button.disabled=false;}
          return;
        }
        const target=view.menu.querySelector('select')?.value;
        if(action==='transfer'&&!target)return;
        const payload={action,thread:view.row.id,source_revision:work.source_revision,revision:work.revision,
          ...(action==='transfer'?{target}:{}),...(action==='dismiss'?{message:work.last_incoming}:{})};
        const key=JSON.stringify(payload);
        if(view.attempt?.key!==key)view.attempt={key,request:crypto.randomUUID()};
        view.changing=true;renderWork(view);paintPermissions(view);
        try{
          await request(ctx,{work:'1'},{...payload,request:view.attempt.request},view.abort.signal);
          if(current(view)){view.attempt=null;view.notice.textContent='';}
        }catch(error){if(current(view))view.notice.textContent=error.status===409?words().changed:error.message;}
        finally{
          void poll(ctx,true);
          if(current(view)){
            await refresh(view,false,true);
            if(current(view)){view.changing=false;renderWork(view);paintPermissions(view);}
          }
        }
      };
      (entry?view.entry:action==='transfer'?view.menu:view.active).append(button);
    }
    view.updateMenu();
  }
  function updateTimeline(view,page){
    const log=view.log,follow=atEnd(log);
    const top=log.getBoundingClientRect().top;
    const anchor=follow?null:Array.from(log.children).find(n=>n.dataset.messageId&&n.getBoundingClientRect().bottom>=top);
    const oldTop=anchor?.getBoundingClientRect().top;
    const latest=view.items.at(-1)?.ts||0;
    let different=false;
    const quotes=new Map(view.items.map(item=>[item.id,item]));
    for(const row of page.messages){
      const item={id:row.id,ts:row.ts,provider_message_id:row.id,author_name:row.direction==='outgoing'?'Instagram':view.row.title,
        author_type:row.direction==='outgoing'?'operator':'customer',direction:row.direction,message_type:'text',
        body:row.body||(row.attachments?.length?'':'['+row.kind+']'),happened_at:new Date(row.ts/1000).toISOString(),
        quoted_provider_message_id:row.reply_to||null,message_deleted:row.deleted===true,message_edited:row.edited===true,
        delivery_state:row.direction==='outgoing'&&Number.isFinite(row.seen_at)&&row.seen_at>0?'read':null,
        own_reaction:row.reactions?.find(r=>r.sender==='operator')?.emoji,
        peer_reactions:(row.reactions||[]).filter(r=>r.sender==='customer').map(r=>({emoji:r.emoji,count:1}))};
      quotes.set(row.id,item);
    }
    const changed=new Map(page.messages.map(row=>[row.id,row]));
    for(const entry of view.nodes.values()){
      if(entry.row.reply_to&&changed.has(entry.row.reply_to)&&!changed.has(entry.row.id))changed.set(entry.row.id,entry.row);
    }
    for(const row of changed.values()){
      const item=quotes.get(row.id),original=row.reply_to&&quotes.get(row.reply_to);
      const signature=JSON.stringify([row,original?.body,original?.message_deleted]);
      const old=view.nodes.get(row.id);
      if(old?.signature===signature)continue;
      const tpl=document.createElement('template');tpl.innerHTML=window.tenantOperator.messageMarkup([item],view.route,{readOnly:true,quoteItems:original?[original]:[]});
      const node=tpl.content.firstElementChild;
      view.media?.render(node,row,old);
      old?.node.replaceWith(node);
      view.nodes.set(row.id,{signature,node,item,row});different=true;
      if(latest&&row.ts>latest&&!follow&&row.direction==='incoming')view.jump.hidden=false;
    }
    if(different){
      view.items=Array.from(view.nodes.values(),entry=>entry.item).sort((a,b)=>a.ts-b.ts||a.id.localeCompare(b.id));
      let next=null;
      for(let i=view.items.length-1;i>=0;i--){
        const node=view.nodes.get(view.items[i].id).node;
        if(!node.isConnected||next&&!(node.compareDocumentPosition(next)&Node.DOCUMENT_POSITION_FOLLOWING))log.insertBefore(node,next);
        next=node;
      }
      window.tenantOperator.bindHistoryMessages(log,view.items,()=>current(view));
    }
    const events=(page.operator_events||[]).map(event=>({...event,kind:event.action==='dismiss'?'no_reply':event.action}));
    const activity=Array.isArray(page.ai_activity_events)?page.ai_activity_events:view.aiActivity;
    const changes=JSON.stringify([events,page.internal_comments||[],activity||[]]);
    if(different||changes!==view.events){
      window.tenantOperator.placeOperatorEvents(log,{messages:view.items,operator_events:events,
        internal_comments:page.internal_comments||[],ai_activity_events:activity,showOperatorEventActors:true});
      view.aiActivity=activity;
      view.events=changes;
      if(follow)log.scrollTop=log.scrollHeight;
      else if(anchor?.isConnected)log.scrollTop+=anchor.getBoundingClientRect().top-oldTop;
    }
    view.media?.updateQuote();
  }
  function refresh(view,earlier=false,afterMutation=false){
    if(!current(view))return;
    if(view.loading)return earlier||afterMutation?view.loading.then(()=>refresh(view,earlier)):view.loading;
    if(!earlier)view.latestHistoryStarted=performance.now();
    view.loading=loadHistory(view,earlier).finally(()=>{
      view.loading=null;
      if(!earlier&&view.restoringWork&&!view.restoreRunning&&view.historyLoaded&&view.paintedScope&&
          view.readAccess?.allows(view.paintedScope))void restoreWork(view,view.restoringWork);
    });
    return view.loading;
  }
  async function loadHistory(view,earlier){
    try{
      const ctx=context,first=view.items[0],revision=view.route.source_revision;
      const resumeDenial=view.resumeDenial;
      const access=view.readAccess;
      const limit=access&&!earlier&&!first?'10':'50';
      const page=await request(ctx,{thread:view.row.id,limit,source_revision:revision,...(earlier&&first&&{before:first.id})},null,view.abort.signal);
      if(access!==view.readAccess)return;
      if(access){
        const scope=page.independent_read_scope;
        if(!scope||await access.ready()!=='allowed'||!current(view)||access!==view.readAccess||!access.allows(scope))return;
        view.paintedScope=scope;
        if(!earlier)void access.save({independent_read_scope:scope,messages:page.messages.slice(-10),
          more:page.more===true||page.messages.length>10});
      }
      if(!current(view))return;
      if(page.work?.source_revision!==revision){removeStaleView(view);return;}
      if(view.companyPriority){
        const badge=window.tenantCompanyPriorityBadge?.(page.new_companies)||'';
        if(view.companyPriority.dataset.markup!==badge){
          view.companyPriority.innerHTML=badge;view.companyPriority.dataset.markup=badge;
        }
        view.companyPriority.hidden=!badge;
      }
      if(view.work&&page.work.revision<view.work.revision)return;
      view.panelButton.disabled=page.read_only===true;
      if(view.panelButton.disabled&&view.panel.open)view.panel.close();
      // A detail request that started before an explicit queue denial must
      // not restore a now stale resume control.
      const staleResume=view.resumeDenial!==resumeDenial&&
        page.work.available_actions?.includes('resume_ai');
      view.work=staleResume?{...page.work,available_actions:page.work.available_actions.filter(action=>action!=='resume_ai')}:page.work;
      view.canReply=page.can_reply===true;view.canComment=page.can_comment===true;view.sendReason=page.send_block_reason;
      if(!earlier){
        view.canTranscribe=!page.read_only&&page.can_transcribe===true;
        view.canSendTemplates=page.can_send_templates===true;
        view.canSendMedia=page.can_send_media===true;
        view.canMessageAction=page.can_message_action===true;
      }
      const listRow=ctx.rows.find(r=>r.id===view.row.id);
      if(listRow)Object.assign(listRow,{work:view.work,can_reply:page.can_reply,can_comment:page.can_comment,send_block_reason:page.send_block_reason});
      view.account.textContent=page.account_username?'@'+page.account_username:'Instagram';
      view.accountLabel.textContent=page.account_username?'Instagram · @'+page.account_username:'Instagram';
      if(view.fromNotice){
        const title=page.dialog?.title||page.dialog?.username;
        if(title){
          const header=byId('operatorConversationHeader');
          const label=header.querySelector('.operator-dialog-title-text');
          if(label)label.textContent=title;
          view.row.title=title;
          if(page.dialog?.username)view.row.username=page.dialog.username;
          view.customer.textContent=page.dialog?.username?'@'+page.dialog.username:title;
        }
      }
      renderWork(view);paintPermissions(view);
      if(earlier||!first||!view.historyLoaded)view.older.hidden=page.more!==true||!page.messages.length;
      if(!view.draftRestored){view.draftRestored=true;view.input.value=sessionStorage.getItem(view.draftKey)||'';}
      updateTimeline(view,page);view.historyLoaded=true;draw(ctx);changed();
      if(view.notice.textContent===labels()[4])view.notice.textContent='';
      if(!earlier)view.ai?.history(page);
      if(!view.restoringWork&&!page.read_only&&!earlier&&document.hasFocus()&&!document.hidden&&atEnd(view.log)){
        // Use the gateway's inbound cursor, including first-observed ordering
        // for same-second messages. An outgoing message is not a read cursor.
        const through=page.dialog?.last_incoming;
        if(through&&through!==view.through&&view.nodes.has(through)){
          const receipt=await request(ctx,{read:'1'},{thread:view.row.id,read_through:through,source_revision:revision},view.abort.signal);
          if(current(view)&&receipt.state==='read'){view.through=through;void poll(ctx,true);}
        }
      }
      return true;
    }catch(error){
      if(!current(view))return;
      if([401,403,404,409].includes(error.status)){removeStaleView(view);return;}
      if(view.readAccess?.allows()){view.notice.textContent=labels()[4];return;}
      view.canReply=false;view.canComment=false;view.canTranscribe=false;view.work=null;renderWork(view);paintPermissions(view);
      view.ai?.history(null);
      view.notice.textContent=labels()[4];
    }
  }
  function removeStaleView(view){
    if(!current(view))return;
    context.rows=context.rows.filter(row=>row.id!==view.row.id);draw(context);
    window.tenantOperator.closeDialog(false,true,true);
  }
  function open(ctx,row,workState=null,navigation={}){
    if(context!==ctx||!row.work?.source_revision||selected?.row.id===row.id&&selected.route.source_revision===row.work.source_revision)return;
    const op=window.tenantOperator;
    op.closeDialog(false,true,true);
    const route={provider:'instagram',nativeInstagram:true,channel_name:'Instagram',channel_id:ctx.source,conversation_id:row.id,lead_id:0,source_revision:row.work.source_revision};
    if(!navigation.fromHistory)op.rememberDialogHistory?.(route,navigation);
    const view=selected={row,route,fromNotice:navigation.fromNotice===true,abort:new AbortController(),items:[],nodes:new Map(),sending:false,changing:false,restoringWork:workState};
    view.draftKey=JSON.stringify(['instagram-draft',ctx.key,row.id,route.source_revision]);
    if(!workState)view.restoringWork=readingWork.get(view.draftKey)||null;
    byId('operatorWorkspace').dataset.selected='true';byId('operatorDialogs').dataset.conversationOpen='true';
    const header=byId('operatorConversationHeader');
    op.renderHistoryHeader(header,route,{name:row.title,phone:row.username?'@'+row.username:''});
    const back=el('button','operator-back-to-list');back.type='button';back.textContent='‹';back.setAttribute('aria-label',labels()[6]);
    back.onclick=()=>{
      if(window.matchMedia?.('(max-width:900px)').matches)
        void window.tenantDialogOnlineCache?.saveWork(ctx.member.tenant_id,ctx.member.telegram_id,{view:'dialogs',dialog:null});
      op.closeDialog();
    };header.prepend(back);
    const heading=header.querySelector('.operator-conversation-head-copy'),meta=heading.querySelector('[data-header-meta]');
    view.accountLabel=meta.querySelector('.operator-client-source');view.lifecycle=el('small','operator-agent-label');meta.append(view.lifecycle);
    view.companyPriority=el('span');view.companyPriority.hidden=true;
    view.companyPriority.dataset.instagramCompanyPriority='';meta.append(view.companyPriority);
    const secondary=el('div','operator-dialog-head-secondary');secondary.innerHTML=op.headerActionMenu('');heading.append(secondary);
    const menuItems=secondary.querySelector('[role=menu]'),templates=el('div');templates.dataset.dialogTemplateMenu='';
    view.menu=el('div');menuItems.append(view.menu,templates);
    view.updateMenu=()=>{menuItems.parentElement.hidden=!menuItems.querySelector('button:not([hidden])');};
    view.updateMenu();
    const menuObserver=new MutationObserver(view.updateMenu);
    menuObserver.observe(templates,{childList:true,subtree:true,attributes:true,attributeFilter:['hidden']});
    view.abort.signal.addEventListener('abort',()=>menuObserver.disconnect(),{once:true});
    const shell=el('section','operator-dialog-shell'),layout=el('div','operator-dialog-body');
    const main=el('section','operator-chat-main'),scroll=el('div','operator-chat-scrollarea');
    const tools=el('div','operator-history-tools'),form=el('form','operator-composer');
    view.log=el('div','operator-chat-history');view.log.setAttribute('role','log');
    view.log.setAttribute('aria-live','off');
    view.older=el('button','outline');view.older.type='button';view.older.hidden=true;view.older.textContent=labels()[5];
    view.older.onclick=()=>refresh(view,true);tools.append(view.older);
    view.jump=el('button','outline');view.jump.type='button';view.jump.textContent=words().new+' ↓';view.jump.hidden=true;
    view.jump.onclick=()=>{view.log.scrollTop=view.log.scrollHeight;view.jump.hidden=true;void refresh(view);};
    view.log.onscroll=()=>{if(atEnd(view.log))view.jump.hidden=true;changed();};
    view.entry=el('div','operator-accept-action');
    view.panel=el('dialog');view.panel.id='operatorCompanyPanel';view.panel.setAttribute('aria-label',words().client);
    view.panel.innerHTML=op.companyPanelFrame(words().client);view.companyHost=view.panel.querySelector('#operatorClientCompanyHost');
    const panelContent=view.panel.querySelector('.operator-client-panel-content');
    for(const [key,label,value] of [['customer',words().client,row.username?'@'+row.username:row.title],['account',words().account,'Instagram'],['handler',words().handler,'']]){
      const line=el('div','operator-client-panel-row'),caption=el('small'),detail=el('span');
      caption.textContent=label;detail.textContent=value;line.append(caption,detail);panelContent.insertBefore(line,view.companyHost);view[key]=detail;
    }
    op.appendNativeProfile?.(panelContent,'instagram',row.username);
    tools.insertAdjacentHTML('beforeend',op.companyPanelButton(words().client));
    const panelButton=tools.querySelector('#operatorCompanyPanelOpen'),mobile=matchMedia('(max-width:900px)');
    view.panelButton=panelButton;panelButton.disabled=true;
    async function scrollToMessage(id){
      while(current(view)&&view.panel.open&&!view.nodes.has(id)&&!view.older.hidden){
        const anchor=view.items[0]?.id;
        await refresh(view,true);
        if(anchor===view.items[0]?.id)break;
      }
      const node=view.nodes.get(id)?.node;
      if(!current(view)||!view.panel.open||!node)return false;
      view.panel.close();node.scrollIntoView({block:'center'});return true;
    }
    panelButton.onclick=()=>{
      if(view.panel.open){view.panel.close();return;}
      if(mobile.matches){view.panel.showModal();view.leaveLayer=op.registerDialogLayer?.(()=>view.panel.close());}else view.panel.show();
      panelButton.setAttribute('aria-expanded','true');
      view.crmPanel=window.tenantInstagramCrm?.mount({panel:view.panel,host:view.companyHost,route,member:ctx.member,row:view.row,isCurrent:()=>current(view)&&view.panel.open,scrollToMessage,signal:view.abort.signal});
    };
    view.panel.querySelector('#operatorCompanyPanelClose').onclick=()=>view.panel.close();
    view.panel.onclose=()=>{if(current(view))view.leaveLayer?.();view.leaveLayer=null;panelButton.setAttribute('aria-expanded','false');view.crmPanel?.abort?.();view.crmPanel=null;};
    mobile.addEventListener('change',()=>view.panel.close(),{signal:view.abort.signal});
    byId('operatorConversationLayout').append(view.panel);
    form.innerHTML=op.composerContents({messageLabel:labels()[1],sendLabel:labels()[2],nativeTools:false});
    view.input=form.querySelector('textarea');view.send=form.querySelector('[type="submit"]');
    form.dataset.dialogTemplateComposer='';view.input.dataset.dialogTemplateInput='';
    view.active=form.querySelector('.operator-active-lifecycle-actions');
    const aiButton=form.querySelector('[data-external-draft]');
    aiButton.hidden=true;
    view.input.oninput=()=>{if(view.draftRestored){sessionStorage.setItem(view.draftKey,view.input.value);changed();}};
    view.input.disabled=true;view.send.disabled=true;view.notice=el('small');view.notice.setAttribute('role','status');
    view.reason=el('p','sub');view.reason.setAttribute('role','status');view.reason.hidden=true;
    view.input.maxLength=1000;window.tenantDialogComposer?.setSendIcon?.(view.send);
    view.emoji=window.tenantDialogComposer?.mountEmoji(view.input,form.querySelector('.operator-composer-actions'),'instagramComposer',view.send);
    const pendingKey=JSON.stringify(['instagram-pending',ctx.key,row.id,route.source_revision]);
    view.textPendingKey=pendingKey;
    const draftHash=async(text,quote,template)=>{
      const bytes=new TextEncoder().encode(template?JSON.stringify(['template',text,template]):quote?JSON.stringify([quote,text]):text);
      const hash=await crypto.subtle.digest('SHA-256',bytes);
      return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
    };
    view.settleTextReceipt=async(id,receipt)=>{
      const previous=JSON.parse(sessionStorage.getItem(pendingKey)||'null');
      if(!current(view)||previous?.id!==id)return false;
      const accepted=receipt.state==='accepted'&&!!receipt.provider_id;
      if(!accepted&&receipt.state!=='rejected')return false;
      const text=view.input.value,quote=view.media?.quoteId()||null,template=view.choices?.value()||null;
      const selectedTemplate=JSON.stringify(template);
      const fingerprint=await draftHash(text,quote,template);
      if(!current(view)||JSON.parse(sessionStorage.getItem(pendingKey)||'null')?.id!==id)return false;
      sessionStorage.removeItem(pendingKey);
      if(accepted&&previous.fingerprint===fingerprint&&view.input.value===text&&quote===(view.media?.quoteId()||null)
         &&selectedTemplate===JSON.stringify(view.choices?.value()||null)){
        sessionStorage.removeItem(view.draftKey);view.input.value='';view.media?.clearQuote();view.choices?.clear();
      }
      return true;
    };
    form.onsubmit=async event=>{
      event.preventDefault();
      if(!current(view)||!view.canReply||view.changing||view.sending||!view.input.value.trim()||!view.work)return;
      if(view.media?.hasPendingUpload()){view.notice.textContent=labels()[3];return;}
      const text=view.input.value,quote=view.media?.quoteId()||null;
      if(new TextEncoder().encode(text).length>1000){view.notice.textContent=words().too_long;return;}
      let template;
      try{template=view.choices?.validated(text,quote);}catch(error){view.notice.textContent=error.message;return;}
      const revision=view.work.revision;
      view.sending=true;view.send.disabled=true;view.input.readOnly=true;view.choices?.update();
      try{
        const fingerprint=await draftHash(text,quote,template);
        const previous=JSON.parse(sessionStorage.getItem(pendingKey)||'null');
        if(!current(view)||!view.canReply||view.work?.revision!==revision||quote!==(view.media?.quoteId()||null))return;
        if(previous&&view.media){
          const receipt=await view.media.receipt(previous.id);
          if(!current(view)||!view.canReply||view.work?.revision!==revision||quote!==(view.media?.quoteId()||null))return;
          if(await view.settleTextReceipt(previous.id,receipt)){view.notice.textContent=receipt.state==='rejected'?labels()[8]:'';void refresh(view,false,true);}
          else view.notice.textContent=labels()[3];
          return;
        }
        const requestId=previous&&!view.media&&previous.fingerprint===fingerprint?previous.id:crypto.randomUUID();
        sessionStorage.setItem(pendingKey,JSON.stringify({id:requestId,fingerprint}));
        const result=await request(ctx,{}, {request:requestId,thread:row.id,text,revision,source_revision:route.source_revision,...(quote?{reply_to:quote}:{}),...(template?{template}:{})},view.abort.signal);
        if(selected!==view)return;
        if(result.state==='accepted'&&result.provider_id){
          sessionStorage.removeItem(pendingKey);sessionStorage.removeItem(view.draftKey);view.input.value='';view.media?.clearQuote();view.choices?.clear();view.notice.textContent='';void refresh(view,false,true);
        }else if(['outside_window','rejected'].includes(result.state)){
          sessionStorage.removeItem(pendingKey);
          view.notice.textContent=labels()[result.state==='outside_window'?7:8];
        }else view.notice.textContent=labels()[3];
      }catch(error){
        if(current(view)){
          if([400,403,404,409,413,415,422].includes(error.status))sessionStorage.removeItem(pendingKey);
          view.notice.textContent=error.status===409?words().changed:labels()[3];void refresh(view,false,true);
        }
      }finally{view.sending=false;if(current(view))paintPermissions(view);}
    };
    scroll.append(tools,view.log,view.jump);main.append(scroll,view.notice,view.reason,view.entry,form);layout.append(main);shell.append(layout);
    byId('operatorConversationContent').replaceChildren(shell);
    view.tabs=window.tenantDialogSourceTabs({source:'instagram',key:view.draftKey,panel:form,lifecycleActions:view.active,canComment:false,
      save:async({note,request_id})=>{
        if(!current(view)||!view.canComment||!view.work)throw Error(words().source_readonly);
        try{
          await request(ctx,{comment:'1'},{thread:row.id,source_revision:route.source_revision,revision:view.work.revision,request:request_id,note},view.abort.signal);
        }catch(error){if(current(view))void refresh(view,false,true);throw error;}
        if(current(view))await refresh(view,false,true);
      }});
    document.dispatchEvent(new CustomEvent('tenant-dialog-template-composer-ready'));
    view.choices=window.tenantInstagramChoices?.mount({view,form,isCurrent:()=>current(view)});
    view.media=window.tenantInstagramMedia?.mount({view,member:ctx.member,form,isCurrent:()=>current(view),refresh:()=>refresh(view,false,true),onWorkChanged:changed});
    view.ai=window.tenantInstagramAI?.mount({view,form,button:aiButton,secondary,member:ctx.member,
      isCurrent:()=>current(view),post:(mode,data)=>request(ctx,{ai:mode},data,view.abort.signal),refresh:()=>refresh(view,false,true)});
    if(window.tenantDialogReadAccess?.eligible(ctx.member,route)){
      const pane=byId('operatorConversationContent');
      const waiting=el('p','operator-conversation-placeholder');
      waiting.textContent=labels()[4];
      const api=window.tenantDialogReadAccess;
      let focus=null,scrollTop=0;
      const withhold=()=>{
        if(!current(view)||!shell.isConnected)return;
        scrollTop=view.log.scrollTop;
        if(shell.contains(document.activeElement))focus=document.activeElement;
        for(const media of view.log.querySelectorAll('audio,video'))media.pause();
        if(view.panel.open)view.panel.close();
        pane.replaceChildren(waiting);
      };
      const reveal=()=>{
        if(!shell.isConnected){pane.replaceChildren(shell);view.log.scrollTop=scrollTop;
          focus?.focus({preventScroll:true});focus=null;}
      };
      // Restore a local preview only after a fresh, route-scoped proof. Never
      // use cached content as authority to reply, mark read, or load CRM panels.
      async function grant(access){
        if(!current(view)||access!==view.readAccess||!access.allows())return;
        if(view.paintedScope&&!access.allows(view.paintedScope)){removeStaleView(view);return;}
        reveal();
        if(!view.historyLoaded&&!view.items.length){
          const page=await access.cached();
          if(current(view)&&access===view.readAccess&&!view.items.length&&page?.messages?.length&&
              access.allows(page.independent_read_scope)){
            view.paintedScope=page.independent_read_scope;
            view.older.hidden=!page.more;
            updateTimeline(view,page);
          }
        }
        if(current(view)&&access===view.readAccess&&access.allows())void refresh(view);
      }
      function install(){
        if(!current(view))return;
        const access=api.start(ctx.member,route,{
          onGrant(){void grant(access);},
          onLost(reason){
            if(!current(view)||view.readAccess!==access)return;
            withhold();
            if(reason==='legacy'){
              if(view.paintedScope||view.restoringWork){removeStaleView(view);return;}
              view.readAccess=null;reveal();void refresh(view);
            }else if(reason!=='expired')removeStaleView(view);
          }
        });
        view.readAccess=access;
        if(access?.allows())void grant(access);
        else if(!access){reveal();void refresh(view);}
      }
      withhold();install();
      document.addEventListener('tenant-dialog-read-window-ended',event=>{
        if(!current(view)||!view.readAccess)return;
        withhold();
        if(['revoked','sources','profile'].includes(event.detail?.reason))removeStaleView(view);
      },{signal:view.abort.signal});
      document.addEventListener('tenant-dialog-reauthorized',()=>{
        if(current(view)&&view.readAccess&&!view.readAccess.allows())install();
      },{signal:view.abort.signal});
      function tick(){
        if(!current(view)||!view.readAccess)return;
        view.historyTimer=setTimeout(tick,5000);
        if(!document.hidden&&view.readAccess.allows())void refresh(view);
      }
      view.historyTimer=setTimeout(tick,5000);
    }
    draw(ctx);void refresh(view);
  }
  function newAgeView(age){
    return {age,rows:new Map(),abort:new AbortController(),next:null,ready:false,revision:0};
  }
  async function loadAgePage(ctx,append){
    const view=ctx.ageView;
    if(!view||view.loading||context!==ctx||ctx.hideList)return;
    const offset=append?view.next:0;
    if(offset===null)return;
    view.loading=true;view.failed=false;draw(ctx);
    const version=++ctx.ageRevision,unreadGeneration=ctx.projectionGeneration;
    try{
      // A filtered query is initiated only by choosing the filter or by
      // clicking its controls. The ordinary notification/read loop stays intact.
      const page=await request(ctx,{limit:'100',offset:String(offset),company_age:view.age},null,view.abort.signal);
      if(context!==ctx||ctx.ageView!==view||view.abort.signal.aborted)return;
      if(!append)view.rows.clear();
      for(const row of page.dialogs)if(row.work?.source_revision)view.rows.set(row.id,row);
      view.revision=version;view.unreadGeneration=unreadGeneration;
      view.next=Number.isSafeInteger(page.next_offset)&&page.next_offset>offset?page.next_offset:null;
    }catch(error){
      if(context!==ctx||ctx.ageView!==view||view.abort.signal.aborted)return;
      if([401,403,404,409].includes(error.status))invalidateScope(ctx);
      else view.failed=true;
    }finally{
      view.loading=false;
      if(context===ctx&&ctx.ageView===view){view.ready=true;draw(ctx);}
    }
  }
  function invalidateScope(ctx){
    ctx.queueEpoch++;
    if(ctx.ageView){
      ctx.ageView.abort.abort();ctx.ageView=newAgeView(ctx.ageView.age);ctx.ageView.ready=true;
    }
    ctx.rows=[];ctx.unreadGeneration=null;ctx.comments=null;draw(ctx);window.tenantOperator?.setInstagramCommentUnread?.(null);window.tenantOperator.setInstagramUnread(0);
    if(selected)window.tenantOperator.closeDialog(false,true,true);
  }
  function applyQueueSnapshot(ctx,rows,ageRevision,ageProof){
    if(ctx.ageView&&ctx.ageView.revision<=ageRevision&&!ctx.ageView.loading){
      const allowed=new Map(rows.map(row=>[row.id,row]));
      for(const [key,row] of ctx.ageView.rows){
        const fresh=allowed.get(key);
        if(!fresh||fresh.work?.source_revision!==row.work?.source_revision||
           ageProof&&fresh.company_age!==ctx.ageView.age)ctx.ageView.rows.delete(key);
        else ctx.ageView.rows.set(key,fresh);
      }
    }
    const before=new Map(ctx.rows.map(row=>[row.id,row]));
    // A route opened while this list request was in flight may already have a
    // newer lifecycle revision. Never bring back its older accept controls.
    for(const row of rows){
      const old=before.get(row.id);
      if(old?.work?.source_revision===row.work?.source_revision&&old?.work?.revision>row.work?.revision){
        row.work=old.work;row.can_reply=old.can_reply;row.can_comment=old.can_comment;row.send_block_reason=old.send_block_reason;
      }
      if(!ctx.loaded||!row.unread||!row.last_incoming)continue;
      const same=old?.work?.source_revision===row.work?.source_revision;
      const observed=row.incoming_first_seen_us||row.incoming_at||0;
      const previous=same?(old.incoming_first_seen_us||old.incoming_at||0):ctx.initialTime;
      if((!same||old.last_incoming!==row.last_incoming)&&
          (observed>previous||same&&observed===previous&&row.unread>old.unread)){
        window.tenantOperator.soundInstagramIncoming(ctx.source,row.id,row.last_incoming);
      }
    }
    window.tenantOperator.setInstagramUnread(rows.reduce((sum,r)=>sum+(Number(r.unread)||0),0)+(ctx.comments?.unread||0));
    ctx.loaded=true;ctx.rows=rows;draw(ctx);
    if(!selected)return;
    const view=selected, row=rows.find(row=>row.id===view.row.id);
    if(row?.work?.source_revision!==view.route.source_revision){
      // A stale/incomplete list is not an access verdict when the chat is
      // using the separately authorized reader.
      if(!view.readAccess){
        if(!view.fromNotice||row)window.tenantOperator.closeDialog(false,true,true);
        else if(!document.hidden)void refresh(view);
      }
      return;
    }
    if(!view.fromNotice&&!inQueue(ctx,row)){
      window.tenantOperator.closeDialog(false,true,true);return;
    }
    const changed=row.work.revision!==view.work?.revision||row.last_incoming!==before.get(row.id)?.last_incoming;
    if(row.work.revision>=(view.work?.revision??-1)){
      const detailedWork=view.work;
      if(row.work.may_check_resume_ai===false)view.resumeDenial={};
      // Only the full history evaluates resume_ai eligibility. A queue poll
      // cannot retract that detail result simply by omitting the action.
      // Never carry it across a new owner, work revision or denied permission.
      const keepResume=row.work.may_check_resume_ai===true&&
        row.work.source_revision===detailedWork?.source_revision&&row.work.revision===detailedWork.revision&&
        row.work.state===detailedWork.state&&row.work.operator===detailedWork.operator&&
        String(row.work.operator)===String(ctx.member.telegram_id)&&
        detailedWork.available_actions?.includes('resume_ai');
      view.work=keepResume
        ?{...row.work,available_actions:[...new Set([...(row.work.available_actions||[]),'resume_ai'])]}
        :row.work;
      view.canReply=row.can_reply===true;view.canComment=row.can_comment===true;view.sendReason=row.send_block_reason;
      renderWork(view);paintPermissions(view);
    }
    // Confirmed AI tool actions do not necessarily change the inbox row.
    // Reconcile the open chat on the existing visible inbox poll, at most
    // once per 30 seconds for activity-only changes on the independent path.
    const activityDue=view.readAccess?.allows()&&performance.now()-(view.latestHistoryStarted??0)>=30000;
    if(!view.readAccess||changed||activityDue)void refresh(view);
  }
  async function loadQueue(ctx){
    const epoch=ctx.queueEpoch,ageRevision=ctx.ageRevision,ageProof=!!ctx.ageView,unreadGeneration=ctx.projectionGeneration;
    const byThread=new Map();
    let comments=null;
    for(let offset=0;;){
      const page=await request(ctx,{limit:'100',offset:String(offset),...(ageProof?{company_age_proof:'1'}:{})},null,ctx.abort.signal);
      if(context!==ctx||ctx.queueEpoch!==epoch)return;
      for(const row of page.dialogs){
        const previous=byThread.get(row.id);
        if(!previous||row.work?.source_revision!==previous.work?.source_revision||
            row.work?.revision>=previous.work?.revision)byThread.set(row.id,row);
      }
      if(offset===0){
        comments=page.comments_summary||null;
        // A cold queue can show its authorized first page immediately. Leave
        // snapshot readiness, watched revisions and unread/sound untouched
        // until all pages are loaded. Refreshes keep the prior complete list.
        if(!ctx.loaded&&!ctx.rows.length&&Number.isSafeInteger(page.next_offset)&&page.next_offset>0){
          ctx.rows=[...byThread.values()];
          draw(ctx);
        }
      }
      if(!Number.isSafeInteger(page.next_offset)||page.next_offset<=offset)break;
      offset=page.next_offset;
    }
    if(ctx.loaded&&comments?.unread>0&&ctx.comments?.head!==undefined&&comments.head>ctx.comments.head){
      window.tenantOperator.soundInstagramIncoming(ctx.source,'instagram-public-comments',String(comments.head));
    }
    ctx.comments=comments;
    if(comments)window.tenantOperator?.setInstagramCommentUnread?.(comments);
    ctx.unreadGeneration=unreadGeneration;
    applyQueueSnapshot(ctx,[...byThread.values()],ageRevision,ageProof);
  }
  function poll(ctx,force=false){
    if(context!==ctx||document.hidden)return;
    if(ctx.loading){if(force)ctx.again=true;return ctx.loading;}
    clearTimeout(ctx.timer);
    ctx.loading=loadQueue(ctx).catch(error=>{
      if(context!==ctx)return;
      if([401,403,404,409].includes(error.status))invalidateScope(ctx);
      else {ctx.unreadGeneration=null;draw(ctx);}
    }).finally(()=>{
      ctx.loading=null;
      if(context!==ctx)return;
      if(ctx.again){ctx.again=false;void poll(ctx);return;}
      ctx.timer=setTimeout(()=>poll(ctx),10000);
    });
    return ctx.loading;
  }
  async function watch(ctx){
    let known;
    while(context===ctx&&!ctx.abort.signal.aborted){
      try{
        const result=await request(ctx,{queue_revision:'1',...(known?{known_revision:known}:{})},null,ctx.abort.signal);
        if(context!==ctx)return;
        if(!/^[a-f0-9]{64}$/.test(result.revision))throw Error();
        if(result.revision!==known)void poll(ctx,!!known);
        known=result.revision;
      }catch(error){
        if(context!==ctx)return;
        if([401,403,409].includes(error.status)||error.status===404&&error.errorCode==='source_unavailable')invalidateScope(ctx);
        // Fallback also covers older server deploys and a saturated wait pool.
        await new Promise(resolve=>{ctx.watchRetry=setTimeout(resolve,10000);ctx.resumeWatch=resolve;});
      }
    }
  }
  function mount(member,source,search,queue='all',own=false,noticeSource=null,companyAge='all',forBell=false,unreadOnly=false,projectionScope=null,projectionGeneration=null){
    const hideList=!source;
    if(!source&&(forBell||context?.bellPending||(!noticeHandled&&noticeId)||selected?.fromNotice))source=noticeSource;
    if(!source||!member){if(context)reset();return;}
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source]);
    if(context?.key!==key){
      reset();context={key,source,member,queueEpoch:0,ageRevision:0,bellPending:forBell,rows:[],buttons:new Map(),abort:new AbortController(),search:'',initialTime:Date.now()*1000};
    }
    context.projectionScope=projectionScope;context.projectionGeneration=projectionGeneration;
    if(!context.queueStarted&&!forBell&&(!hideList||(!context.bellPending&&!selected?.fromNotice))){
      context.queueStarted=true;context.initialPoll=poll(context);void watch(context);
    }
    context.hideList=hideList;context.search=search.toLowerCase();context.queue=queue;context.own=own;context.unreadOnly=unreadOnly===true;
    const age=!hideList&&['new','old'].includes(companyAge)?companyAge:null;
    if((context.ageView?.age||null)!==age){
      context.ageView?.abort.abort();context.ageView=age?newAgeView(age):null;
      if(age)void loadAgePage(context,false);
    }
    draw(context);
    if(!noticeHandled&&!context.openingNotice&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(noticeId||'')){
      context.openingNotice=true;void openNotice(context,noticeId);
    }
  }
  const noticeUUID=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
  async function openNoticeTarget(ctx,id,stillCurrent,fromHistory=false,canOpen=()=>true){
    if(!noticeUUID.test(id))return false;
    const result=await request(ctx,{notice:id},null,ctx.abort.signal),route=result.route;
    if(context!==ctx||!stillCurrent()||!canOpen()||route?.provider!=='instagram'||route.channel_id!==ctx.source||
       typeof route.conversation_id!=='string'||!route.conversation_id||!/^[0-9a-f]{64}$/.test(route.source_revision||''))return false;
    // A verified receipt can address any page, not just the first ordinary
    // queue page. A placeholder has no peer, message or edit permissions.
    const row=ctx.rows.find(r=>r.id===route.conversation_id&&r.work?.source_revision===route.source_revision)
      ||{id:route.conversation_id,title:'Instagram',work:{source_revision:route.source_revision}};
    const alreadyOpen=selected?.row.id===row.id;
    open(ctx,row,null,{fromHistory,fromNotice:true});
    const view=selected;
    if(!view||view.row.id!==row.id||view.route.source_revision!==route.source_revision)return false;
    view.fromNotice=true;
    if(!view.noticeRecheck&&!ctx.queueStarted){
      let timer;
      const tick=()=>{
        if(!current(view)||context!==ctx||ctx.queueStarted||view.readAccess)return;
        if(!document.hidden)void refresh(view);
        timer=setTimeout(tick,10000);
      };
      view.noticeRecheck=true;timer=setTimeout(tick,10000);
      view.abort.signal.addEventListener('abort',()=>clearTimeout(timer),{once:true});
    }
    const loaded=await refresh(view,false,alreadyOpen);
    return loaded===true&&current(view)&&stillCurrent()&&view.work?.source_revision===route.source_revision;
  }
  async function openBell(member,source,id,stillCurrent,canOpen){
    if(!member||!source||!stillCurrent())return false;
    if(context?.key!==JSON.stringify([member.tenant_id,member.telegram_id,source]))
      mount(member,null,'','all',false,source,'all',true);
    const ctx=context;
    if(!ctx)return false;
    ctx.bellPending=true;
    try{return await openNoticeTarget(ctx,id,stillCurrent,false,canOpen);}
    finally{ctx.bellPending=false;}
  }
  async function openNotice(ctx,id){
    try{
      if(!await openNoticeTarget(ctx,id,()=>context===ctx,true))throw Error();
    }catch{
      const status=byId('operatorNotice');
      if(context===ctx&&status)status.textContent=labels()[4];
    }finally{if(context===ctx)noticeHandled=true;}
  }
  document.addEventListener('visibilitychange',()=>{if(context?.queueStarted&&!document.hidden)void poll(context,true);else if(selected?.fromNotice&&!document.hidden)void refresh(selected);});
  document.addEventListener('tenant-view',event=>{if(event.detail?.view!=='dialogs')reset();});
  for(const name of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(name,reset);
  async function restoreWork(view,work){
    const canRestore=()=>current(view)&&!!view.paintedScope&&view.readAccess?.allows(view.paintedScope)&&
      view.work?.source_revision===work.route.source_revision;
    const pos=work.position;
    let completed=false;
    view.restoreRunning=true;
    try{
      if(!canRestore())return false;
      if(view.canReply&&typeof work.draft==='string'&&sessionStorage.getItem(view.draftKey)===null&&!view.input.value){
        sessionStorage.setItem(view.draftKey,work.draft);view.input.value=work.draft;
      }
      const wants=()=>Boolean(pos?.id&&!view.nodes.has(pos.id)||pos?.oldestId&&!view.nodes.has(pos.oldestId)||view.canReply&&work.quote&&!view.nodes.has(work.quote));
      const max=Math.min(20,Math.ceil((pos?.loadedCount||50)/50)+1);
      for(let i=0;i<max&&canRestore()&&wants()&&!view.older.hidden;i++){
        const first=view.items[0]?.id;await refresh(view,true);
        if(!first||view.items[0]?.id===first)break;
      }
      if(!canRestore())return false;
      const anchor=view.nodes.get(pos?.id)?.node;
      if(anchor)view.log.scrollTop+=anchor.getBoundingClientRect().top-view.log.getBoundingClientRect().top-pos.offset;
      else if(pos?.atBottom===true)view.log.scrollTop=view.log.scrollHeight;
      if(view.canReply&&work.quote)view.media?.restoreQuote(work.quote);
      completed=true;return true;
    }finally{
      view.restoreRunning=false;
      if(current(view)&&completed){view.restoringWork=null;changed();}
    }
  }
  async function openRoute(route,{clientPanel=false,workState=null,stillCurrent=()=>true,fromHistory=false,replaceEntry=false}={}){
    const ctx=context;
    if(!ctx||route?.provider!=='instagram'||ctx.source!==route.channel_id||!route.source_revision)return false;
    if(!ctx.loaded)await ctx.initialPoll;
    if(context!==ctx||!stillCurrent()||workState&&(selected||ctx.hideList||!window.tenantDialogReadAccess?.eligible(ctx.member,route)))return false;
    const row=ctx.rows.find(r=>r.id===route.conversation_id&&r.work?.source_revision===route.source_revision);
    if(!row||workState&&(!inQueue(ctx,row)||ctx.search))return false;
    const alreadyOpen=selected?.row.id===row.id;
    open(ctx,row,workState,{fromHistory,replaceEntry});
    if(!selected)return false;
    // An older background request may still carry stale composer capabilities.
    // Explicitly revisiting an open route resolves after a new authorized read.
    const view=selected;await refresh(view,false,alreadyOpen);
    if(workState)return current(view)&&view.row.id===row.id;
    if(!current(view)||view.work?.source_revision!==route.source_revision||view.row.id!==row.id)return false;
    if(clientPanel&&!view.panel.open)view.panelButton.click();
    return !clientPanel||view.panel.open;
  }
  window.tenantInstagramDialogs={unreadProjection,mount,reset,close,openRoute,openBell,mobileWork,activeRoute:()=>selected?.route||null};
})();
