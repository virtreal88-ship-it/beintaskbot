/* Instagram Direct adapter for the operator list, message renderer and composer. */
(() => {
  const byId = id => document.getElementById(id);
  const el = (tag, cls) => { const node=document.createElement(tag); if(cls)node.className=cls; return node; };
  const host=el('div'); host.style.display='contents';
  const copy = {
    ru:['Запрос на переписку','Сообщение','Отправить','Результат отправки неизвестен','Чат временно недоступен','Предыдущие сообщения','Назад','Ответ доступен в течение 24 часов после сообщения клиента.','Meta отклонила отправку.'],
    az:['Mesaj sorğusu','Mesaj','Göndər','Göndərmə nəticəsi məlum deyil','Dialoq müvəqqəti əlçatan deyil','Əvvəlki mesajlar','Geri','Müştərinin mesajından sonra 24 saat ərzində cavab verə bilərsiniz.','Meta mesajı qəbul etmədi.'],
    en:['Message request','Message','Send','Send outcome unknown','Chat temporarily unavailable','Earlier messages','Back','Reply within 24 hours of the customer’s message.','Meta rejected this message.'],
  };
  const labels=()=>copy[window.tenantI18n?.language]||copy.az;
  let context, selected;
  async function request(ctx, params, data, signal) {
    const query=new URLSearchParams({...params,expected_tenant_id:ctx.member.tenant_id,expected_user_id:ctx.member.telegram_id});
    const cache=!data && window.tenantDialogOnlineCache;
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
    if(!res.ok)throw Object.assign(Error(labels()[4]),{status:res.status});
    const result=await res.json(), proof=res.headers.get('ETag');
    if(hit&&proof&&!signal.aborted)void cache.write(hit,proof,structuredClone(result),new Blob([JSON.stringify(result)]).size);
    return result;
  }
  function close(){
    if(!selected)return;
    selected.abort.abort();
    selected.emoji?.dispose();
    selected=null;
  }
  function reset(){
    const wasOpen=!!selected;
    close();
    if(context){context.abort.abort();clearTimeout(context.timer);}
    context=null;
    host.replaceChildren();host.remove();
    window.tenantOperator?.setInstagramUnread?.(0);
    if(wasOpen)window.tenantOperator?.closeDialog(false,true,true);
  }
  function draw(ctx){
    if(context!==ctx)return;
    const op=window.tenantOperator, frag=document.createDocumentFragment();
    for(const row of ctx.rows){
      if(ctx.search && ![row.title,row.username].some(v=>v?.toLowerCase().includes(ctx.search)))continue;
      const button=el('button','operator-row');button.type='button';button.setAttribute('role','option');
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
      button.innerHTML=op.dialogRowContent({name:row.title,identityText:row.username?'@'+row.username:'Instagram',
        timeText:op.formatDialogListTime(at),avatar:avatar.innerHTML,lifecycle:'',unread:row.unread,
        sourceLabel:row.pending?labels()[0]:'Instagram',preview:row.preview});
      button.onclick=()=>open(ctx,row);frag.append(button);
    }
    host.replaceChildren(frag);
    const parent=byId('operatorRows');
    if(host.parentNode!==parent)parent.append(host);
    if(host.childElementCount){
      const placeholder=parent.querySelector(':scope > .operator-conversation-placeholder');
      if(placeholder)placeholder.hidden=true;
      [...parent.querySelectorAll('button.operator-row')].sort((a,b)=>(Date.parse(b.dataset.listMessageAt)||0)-(Date.parse(a.dataset.listMessageAt)||0))
        .forEach((node,index)=>node.style.order=index);
    }
  }
  async function refresh(view, earlier=false){
    if(selected!==view||view.loading)return;
    view.loading=true;
    try{
      const ctx=context, first=view.messages[0];
      const page=await request(ctx,{thread:view.row.id,limit:'50',...(earlier&&first&&{before:first.id})},null,view.abort.signal);
      if(selected!==view)return;
      const previousHeight=view.log.scrollHeight, atEnd=view.log.scrollHeight-view.log.clientHeight-view.log.scrollTop<30;
      const merged=new Map(view.messages.map(m=>[m.id,m]));
      for(const message of page.messages)merged.set(message.id,message);
      view.messages=[...merged.values()].sort((a,b)=>a.ts-b.ts||a.id.localeCompare(b.id));
      view.canReply=page.can_reply===true;
      view.input.disabled=!view.canReply;view.send.disabled=!view.canReply||view.sending;
      if(earlier || !first)view.older.hidden=page.more!==true || !view.messages.length;
      const items=view.messages.map(m=>({id:m.id,provider_message_id:m.id,author_name:m.direction==='outgoing'?'Instagram':view.row.title,
        author_type:m.direction==='outgoing'?'operator':'customer',direction:m.direction,message_type:'text',
        body:m.body||'['+m.kind+']',happened_at:new Date(m.ts/1000).toISOString()}));
      view.log.innerHTML=window.tenantOperator.messageMarkup(items,view.route,{readOnly:true});
      if(earlier)view.log.scrollTop+=view.log.scrollHeight-previousHeight;
      else if(atEnd||!first)view.log.scrollTop=view.log.scrollHeight;
      if(!earlier&&document.hasFocus()&&!document.hidden&&view.log.scrollHeight-view.log.clientHeight-view.log.scrollTop<30){
        const through=view.messages.at(-1)?.id;
        if(through&&through!==view.through){
          await request(ctx,{read:'1'},{thread:view.row.id,read_through:through},view.abort.signal);
          view.through=through;
        }
      }
    }catch(error){
      if(selected!==view)return;
      if([403,404,409].includes(error.status)){reset();return;}
      view.notice.textContent=labels()[4];
    }finally{view.loading=false;}
  }
  function open(ctx,row){
    if(context!==ctx||selected?.row.id===row.id)return;
    const op=window.tenantOperator;
    op.closeDialog(false,true,true);
    const route={provider:'instagram',channel_name:'Instagram',channel_id:ctx.source,conversation_id:row.id,lead_id:0};
    const view=selected={row,route,abort:new AbortController(),messages:[],sending:false};
    byId('operatorWorkspace').dataset.selected='true';byId('operatorDialogs').dataset.conversationOpen='true';
    const header=byId('operatorConversationHeader');
    op.renderHistoryHeader(header,route,{name:row.title,phone:row.username?'@'+row.username:''});
    const back=el('button','operator-back-to-list');back.type='button';back.textContent='‹';back.setAttribute('aria-label',labels()[6]);
    back.onclick=()=>op.closeDialog(false,true);header.prepend(back);
    const shell=el('section','operator-dialog-shell'),layout=el('div','operator-dialog-body');
    const main=el('section','operator-chat-main'),scroll=el('div','operator-chat-scrollarea');
    const tools=el('div','operator-history-tools'),form=el('form','operator-composer');
    view.log=el('div','operator-chat-history');view.log.setAttribute('role','log');
    view.older=el('button','outline');view.older.type='button';view.older.hidden=true;view.older.textContent=labels()[5];
    view.older.onclick=()=>refresh(view,true);tools.append(view.older);
    form.innerHTML=op.composerContents({messageLabel:labels()[1],sendLabel:labels()[2],nativeTools:false});
    view.input=form.querySelector('textarea');view.send=form.querySelector('[type="submit"]');
    view.input.disabled=true;view.send.disabled=true;view.notice=el('small');view.notice.setAttribute('role','status');
    view.input.maxLength=1000;window.tenantDialogComposer?.setSendIcon?.(view.send);
    view.emoji=window.tenantDialogComposer?.mountEmoji(view.input,form.querySelector('.operator-composer-actions'),'instagramComposer',view.send);
    const pendingKey=JSON.stringify(['instagram-pending',ctx.key,row.id]);
    form.onsubmit=async event=>{
      event.preventDefault();
      if(!view.canReply||view.sending||!view.input.value.trim())return;
      const text=view.input.value;
      if(new TextEncoder().encode(text).length>1000){view.notice.textContent='Instagram · 1000 bytes';return;}
      view.sending=true;view.send.disabled=true;view.input.readOnly=true;
      try{
        const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text));
        const fingerprint=Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
        const previous=JSON.parse(sessionStorage.getItem(pendingKey)||'null');
        const requestId=previous?.fingerprint===fingerprint?previous.id:crypto.randomUUID();
        sessionStorage.setItem(pendingKey,JSON.stringify({id:requestId,fingerprint}));
        const result=await request(ctx,{}, {request:requestId,thread:row.id,text},view.abort.signal);
        if(selected!==view)return;
        if(result.state==='accepted'&&result.provider_id){
          sessionStorage.removeItem(pendingKey);view.input.value='';view.notice.textContent='';void refresh(view);
        }else if(['outside_window','rejected'].includes(result.state)){
          sessionStorage.removeItem(pendingKey);
          view.notice.textContent=labels()[result.state==='outside_window'?7:8];
        }else view.notice.textContent=labels()[3];
      }catch{if(selected===view)view.notice.textContent=labels()[3];}
      finally{view.sending=false;view.send.disabled=!view.canReply;view.input.readOnly=false;}
    };
    scroll.append(tools,view.log);main.append(scroll,form,view.notice);layout.append(main);shell.append(layout);
    byId('operatorConversationContent').replaceChildren(shell);draw(ctx);void refresh(view);
  }
  async function poll(ctx){
    try{
      if(document.hidden)return;
      const rows=[];
      for(let offset=0;;offset+=100){
        const page=await request(ctx,{limit:'100',offset:String(offset)},null,ctx.abort.signal);
        if(context!==ctx)return;
        rows.push(...page.dialogs);
        if(page.dialogs.length<100)break;
      }
      if(ctx.loaded){
        const previous=new Map(ctx.rows.map(r=>[r.id,r.incoming_at]));
        for(const row of rows){
          if(row.unread && row.last_incoming && row.incoming_at>(previous.get(row.id)??ctx.initialTime)){
            window.tenantOperator.soundInstagramIncoming(ctx.source,row.id,row.last_incoming);
          }
        }
      }
      window.tenantOperator.setInstagramUnread(rows.reduce((sum,r)=>sum+r.unread,0));
      ctx.loaded=true;ctx.rows=rows;draw(ctx);if(selected)await refresh(selected);
    }catch(error){
      if(context!==ctx)return;
      if([403,404,409].includes(error.status)){ctx.rows=[];draw(ctx);if(selected)window.tenantOperator.closeDialog(false,true,true);}
    }finally{if(context===ctx)ctx.timer=setTimeout(()=>poll(ctx),10000);}
  }
  function mount(member,source,search){
    if(!source||!member){if(context)reset();return;}
    const key=JSON.stringify([member.tenant_id,member.telegram_id,source]);
    if(context?.key!==key){
      reset();context={key,source,member,rows:[],abort:new AbortController(),search:'',initialTime:Date.now()*1000};void poll(context);
    }
    context.search=search.toLowerCase();draw(context);
  }
  document.addEventListener('tenant-view',event=>{if(event.detail?.view!=='dialogs')reset();});
  for(const name of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(name,reset);
  window.tenantInstagramDialogs={mount,reset,close};
})();
