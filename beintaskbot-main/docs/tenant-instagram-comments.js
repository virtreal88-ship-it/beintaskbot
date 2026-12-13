/* Public comments on owned media use separate controls from Direct and private CRM notes. */
(()=>{
  const copy={
    ru:['Комментарии Instagram','Закрыть','Обновить','Показать ещё','Открыть публикацию','Открыть диалог','Ответить публично','Ответить в Direct','Опубликовать ответ','Отправить личный ответ','Скрыть','Показать','Удалить','Удалить этот комментарий из Instagram?','Комментариев пока нет.','Действие подтверждено Instagram.','Instagram отклонил действие.','Результат неизвестен. Обновите список перед дальнейшими действиями.','Для комментариев требуется разрешение Meta.','Временно недоступно','Скрытый комментарий','Ответ на комментарий','Отмена'],
    az:['Instagram şərhləri','Bağla','Yenilə','Daha çox','Paylaşımı aç','Dialoqu aç','Açıq cavab ver','Direct-də cavab ver','Cavabı paylaş','Şəxsi cavabı göndər','Gizlət','Göstər','Sil','Bu şərh Instagram-dan silinsin?','Hələ şərh yoxdur.','Instagram əməliyyatı təsdiqlədi.','Instagram əməliyyatı rədd etdi.','Nəticə məlum deyil. Davam etməzdən əvvəl siyahını yeniləyin.','Şərhlər üçün Meta icazəsi tələb olunur.','Müvəqqəti əlçatan deyil','Gizli şərh','Şərhə cavab','Ləğv et'],
    en:['Instagram comments','Close','Refresh','Load more','Open post','Open conversation','Reply publicly','Reply in Direct','Publish reply','Send private reply','Hide','Unhide','Delete','Delete this comment from Instagram?','No comments yet.','Instagram confirmed the action.','Instagram rejected the action.','Outcome unknown. Refresh the list before continuing.','Meta permission is required for comments.','Temporarily unavailable','Hidden comment','Comment reply','Cancel']
  };
  const words=()=>copy[window.tenantI18n?.language]||copy.az;
  const el=(tag,text,cls)=>{const node=document.createElement(tag);node.textContent=text||'';if(cls)node.className=cls;return node;};
  const button=(label,action)=>{const node=el('button',label,'outline');node.type='button';node.onclick=action;return node;};
  const title=()=>words()[0];
  const publicationUrl=value=>typeof value==='string'&&/^https:\/\/(?:www\.)?instagram\.com\/(?:p|reel|tv)\/[\w-]+\/?$/.test(value)?value:'';
  function open(member,signal,panel){
    if(signal.aborted)return;
    const t=words(),box=el('dialog','','operator-new-chat-dialog'),heading=el('h2',t[0]),body=el('div','',panel?'operator-chat-history':''),status=el('p');
    box.setAttribute('aria-label',t[0]);status.setAttribute('role','status');
    const ctrl=new AbortController();let generation,next,head,version=0,loading=false;
    let closed=false;
    const current=()=>!closed&&!signal.aborted&&!ctrl.signal.aborted&&(panel?panel.detail.isConnected:box.open);
    const dispose=()=>{closed=true;ctrl.abort();signal.removeEventListener('abort',close);box.remove();};
    const close=()=>{if(panel)dispose();else box.close();};
    box.onclose=dispose;
    signal.addEventListener('abort',close,{once:true});
    async function request(params,data){
      const query=new URLSearchParams({expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id,...params});
      const cache=!data&&window.tenantDialogOnlineCache;
      const key=JSON.stringify(['instagram-comments',query.toString()]);
      const hit=cache&&await cache.lookup('page',key,member.tenant_id,member.telegram_id);
      const get=tag=>fetch('/api/platform/integrations/instagram/comments?'+query,{method:data?'POST':'GET',
        cache:'no-store',credentials:'same-origin',signal:ctrl.signal,
        headers:data?{'Content-Type':'application/json'}:tag?{'If-None-Match':tag}:{},
        ...(data?{body:JSON.stringify(data)}:{})});
      let res=await get(hit?.meta?.proof);
      if(res.status===304){
        const saved=hit&&res.headers.get('ETag')===hit.meta.proof&&await cache.read(hit);
        if(saved)return saved;
        res=await get();
      }
      if(!res.ok){
        if([401,403,404].includes(res.status)){if(panel){publications.clear();status.textContent=t[19];more.hidden=mark.hidden=true;}close();}
        throw Error(t[19]);
      }
      const result=await res.json(),tag=res.headers.get('ETag');
      if(hit&&tag&&!ctrl.signal.aborted)void cache.write(hit,tag,structuredClone(result),new Blob([JSON.stringify(result)]).size);
      return result;
    }
    function card(row,page){
      const article=el('article','','operator-comment-entry'),controls=el('div','','operator-comment-actions');
      if(row.own===true)article.dataset.commentOwn='true';
      const form=el('form','','operator-composer operator-comment-composer'),note=el('small','','operator-comment-note');
      const username=row.username?'@'+row.username:'Instagram';
      const avatar=el('span',row.username?.slice(0,1).toUpperCase()||'I','operator-row-avatar');avatar.setAttribute('aria-hidden','true');
      const content=el('div','','operator-comment-content'),bubble=el('div','','operator-comment-bubble');
      note.setAttribute('role','status');
      bubble.append(el('strong',username),el('p',row.body));
      const when=row.created?new Date(row.created*1000).toLocaleString():'';
      if(when)bubble.append(el('time',when));
      const flags=[row.parent?t[21]:'',row.hidden?t[20]:''].filter(Boolean).join(' · ');
      if(flags)bubble.append(el('small',flags,'operator-comment-meta'));
      article.append(avatar,content);content.append(bubble);
      if(publicationUrl(row.permalink)){
        const link=el('a',t[4]);link.href=row.permalink;link.target='_blank';link.rel='noopener noreferrer';controls.append(link);
      }
      if(row.route){
        const open=async clientPanel=>{
          if(!current())return;
          if(panel)panel.openChat();else close();
          await window.tenantInstagramDialogs?.openRoute(row.route,{clientPanel});
        };
        const customer=({ru:'Открыть клиента',az:'Müştərini aç',en:'Open customer'})[window.tenantI18n?.language]||'Müştərini aç';
        controls.append(button(t[5],()=>open(false)),button(customer,()=>open(true)));
      }
      const epoch=version,active=()=>current()&&article.isConnected&&epoch===version;
      const responses=el('div','','operator-comment-replies');responses.hidden=true;
      if(!row.parent){
        const replyIds=new Set();
        const show=button(({ru:'Ответы на комментарий',az:'Şərhə cavablar',en:'View replies'})[window.tenantI18n?.language]||'Şərhə cavablar',()=>loadReplies(false));
        async function loadReplies(quiet){
          if(!active()||show.disabled)return;show.disabled=true;
          const cursor=quiet?lastPage:show.dataset.cursor;
          try{
            const data=await request({parent:row.id,...(cursor&&{after:cursor})});
            if(!active()||data.generation!==generation)return;
            responses.hidden=false;
            lastPage=cursor;
            openReplies.set(row.id,()=>article.isConnected?loadReplies(true):true);
            for(const reply of data.items){
              if(replyIds.has(reply.id))continue;
              replyIds.add(reply.id);responses.querySelector('[data-empty-replies]')?.remove();responses.append(card(reply,data));
            }
            if(!data.items.length&&!responses.childElementCount){const empty=el('small',t[14]);empty.dataset.emptyReplies='';responses.append(empty);}
            if(data.next_reply){show.dataset.cursor=data.next_reply;show.textContent=t[3];}
            show.hidden=!data.next_reply;
            return true;
          }catch{if(active())note.textContent=t[19];return false;}
          finally{show.disabled=false;}
        }
        let lastPage;
        controls.append(show);
      }
      let busy=false;
      const requestKey=action=>JSON.stringify(['ig-comment',member.tenant_id,member.telegram_id,generation,row.id,action]);
      const checks=el('div');
      function pendingChecks(){
        checks.replaceChildren();
        for(const action of ['public_reply','private_reply','hide','unhide','delete']){
          const key=requestKey(action),pending=JSON.parse(sessionStorage.getItem(key)||'null')||
            (row.pending_checks?.[action]&&{id:row.pending_checks[action]});
          if(!pending)continue;
          const captions={public_reply:t[6],private_reply:t[7],hide:t[10],unhide:t[11],delete:t[12]};
          const label=({ru:'Проверить результат',az:'Nəticəni yoxla',en:'Check outcome'})[window.tenantI18n?.language]||'Nəticəni yoxla';
          const check=button(label+' · '+captions[action],async()=>{
            if(busy||!active())return;
            check.disabled=true;busy=true;
            try{
              const result=await request({},{action:'reconcile',target_action:action,id:row.id,generation,request:pending.id});
              if(!active())return;
              if(['accepted','rejected','private_reply_unavailable'].includes(result.state)){
                sessionStorage.removeItem(key);if(row.pending_checks)delete row.pending_checks[action];
                note.textContent=result.state==='accepted'?t[15]:t[16];pendingChecks();
              }else{
                const similar=({ru:'Найдены похожие сообщения',az:'Oxşar mesajlar tapılıb',en:'Matching messages found'})[window.tenantI18n?.language]||'Oxşar mesajlar tapılıb';
                note.textContent=t[17]+(result.matching_messages?' '+similar+' ('+result.matching_messages+')':'');
              }
            }catch{if(active())note.textContent=t[19];}finally{check.disabled=false;busy=false;}
          });checks.append(check);
        }
      }
      async function submit(action,text){
        if(busy||!active())return;
        busy=true;const buttons=[...article.querySelectorAll('button,textarea'),...form.querySelectorAll('button,textarea')].filter((node,index,all)=>all.indexOf(node)===index);
        buttons.forEach(node=>node.disabled=true);
        const key=requestKey(action);
        try{
          const prior=JSON.parse(sessionStorage.getItem(key)||'null');
          const signature=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text||'')))).join(',');
          if(prior&&prior.signature!==signature){note.textContent=t[17];return;}
          const requestId=prior?.id||crypto.randomUUID();
          sessionStorage.setItem(key,JSON.stringify({id:requestId,signature}));
          const result=await request({},{request:requestId,generation,id:row.id,action,...(text&&{text})});
          if(['accepted','rejected','private_reply_unavailable'].includes(result.state))sessionStorage.removeItem(key);
          if(!active())return;
          note.textContent=result.state==='accepted'?t[15]:['rejected','private_reply_unavailable'].includes(result.state)?t[16]:t[17];
          if(result.state==='accepted'){
            if(action==='delete'){if(panel?.footer?.firstElementChild===form)panel.footer.replaceChildren();article.replaceChildren(note);return;}
            await load();if(current())status.textContent=t[15];
          }
        }catch{if(active())note.textContent=t[17];}
        finally{busy=false;if(active()){buttons.forEach(node=>node.disabled=false);pendingChecks();}}
      }
      const menuActions=[],drafts=new Map();
      const moveToReply=(action,label,send)=>{
        if(!active()||busy)return;
        const edit=el('textarea');edit.rows=panel?1:2;edit.placeholder=label;edit.setAttribute('aria-label',label);
        const actions=el('div','','operator-composer-actions'),publish=el('button',panel?'↑':send,'operator-comment-send');
        edit.value=drafts.get(action)||'';
        publish.type='submit';publish.disabled=!edit.value.trim();
        edit.oninput=()=>{drafts.set(action,edit.value);publish.disabled=!edit.value.trim();};
        const cancel=button(t[22],()=>{
          if(panel?.footer?.firstElementChild===form)panel.footer.replaceChildren();
          else form.remove();
        });
        form.onsubmit=event=>{event.preventDefault();if(edit.value.trim())void submit(action,edit.value.trim());};
        const target=el('strong',username+' · '+label,'operator-comment-target');
        if(panel){
          publish.classList.add('primary');publish.setAttribute('aria-label',send);publish.title=send;
          const context=el('div','','operator-comment-context');
          const quote=el('div','','operator-comment-quote');
          quote.append(target,el('div',String(row.body||'').slice(0,240),'operator-comment-quote'));
          context.append(quote,cancel);
          const field=el('div','','operator-comment-field');
          field.append(edit,publish);
          form.replaceChildren(context,field);
        }else{
          actions.append(cancel,publish);
          form.replaceChildren(target,edit,actions);
        }
        if(panel?.footer)panel.footer.replaceChildren(form);else content.append(form);
        edit.focus();
      };
      function reply(action,label,send){
        const actionFn=()=>moveToReply(action,label,send);
        menuActions.push([label,actionFn]);
        return button(label,actionFn);
      }
      function moderation(label,action){
        if(panel)menuActions.push([label,action]);
        else controls.append(button(label,action));
      }
      if(page.can_reply){
        controls.append(reply('public_reply',t[6],t[8]));
        if(row.private_available && (row.kind==='LIVE'||row.created>0 && Date.now()/1000-row.created<7*86400)){
          controls.append(reply('private_reply',t[7],t[9]));
        }
        moderation(row.hidden?t[11]:t[10],()=>submit(row.hidden?'unhide':'hide'));
      }
      if(page.can_delete)moderation(t[12],()=>{
        if(window.confirm(t[13]))void submit('delete');
      });
      if(panel&&menuActions.length){
        const label=({ru:'Действия с комментарием',az:'Şərh əməliyyatları',en:'Comment actions'})[window.tenantI18n?.language]||'Comment actions';
        const details=el('details','','operator-more-actions operator-comment-menu'),summary=el('summary','⋯');
        summary.setAttribute('aria-label',label);summary.title=label;
        const items=el('div','','operator-action-menu');
        for(const [caption,run] of menuActions)items.append(button(caption,()=>{details.open=false;if(active()&&!busy)run();}));
        details.append(summary,items);controls.append(details);
        window.tenantOperator?.bindPublicCommentMenu?.(bubble,details,ctrl.signal);
        if(page.can_reply)window.tenantOperator?.bindPublicCommentReply?.(bubble,()=>moveToReply('public_reply',t[6],t[8]),details);
      }
      pendingChecks();content.append(controls,note,checks,responses);return article;
    }
    let activePage;
    const loadedIds=new Set(),openReplies=new Map();
    const publications=panel&&window.tenantCommentPublications({panel,body,ownerJournal:member?.role==='owner',
      identify:row=>({id:row.media,title:row.caption,caption:row.caption,url:publicationUrl(row.permalink)}),
      render:row=>card(row,activePage)
    });
    async function load(append=false,quiet=false){
      if(loading||!current())return;
      loading=true;more.disabled=true;
      try{
        const page=await request(append&&next?{before:next}:{});
        if(!current())return;
        if(append&&generation!==page.generation){publications?.clear();body.replaceChildren();next=null;status.textContent=t[19];return;}
        const retain=quiet&&generation===page.generation;
        if(quiet&&!['pending','ok'].includes(page.sync_status)){status.textContent=page.sync_status==='permission_required'?t[18]:t[19];return false;}
        if(!append&&!retain){publications?.clear();panel?.footer?.replaceChildren();body.replaceChildren();loadedIds.clear();openReplies.clear();version++;}
        generation=page.generation;
        if(!retain||!loadedIds.size)next=page.next;
        head=page.summary?.head;mark.hidden=!page.summary?.unread;
        if(page.summary)window.tenantOperator?.setInstagramCommentUnread?.(page.summary);
        activePage=page;
        const fresh=page.items.filter(row=>{
          if(loadedIds.has(row.id))return false;
          loadedIds.add(row.id);return true;
        });
        if(publications)publications.update(fresh,{append:append||retain,metadataRows:retain?page.items:[]});
        else for(const row of fresh)body.append(card(row,page));
        more.hidden=!next;status.textContent=page.sync_status==='permission_required'?t[18]:
          !['pending','ok'].includes(page.sync_status)?t[19]:page.items.length||append?'':t[14];
        return ['pending','ok'].includes(page.sync_status);
      }catch{if(current())status.textContent=t[19];return false;}
      finally{loading=false;more.disabled=false;}
    }
    const more=button(t[3],()=>load(true));more.hidden=true;
    const mark=button(({ru:'Отметить все прочитанными',az:'Hamısını oxunmuş kimi qeyd et',en:'Mark all as read'})[window.tenantI18n?.language]||'Hamısını oxunmuş kimi qeyd et',async()=>{
      if(!current()||!head)return;
      mark.disabled=true;
      try{
        const through=head,result=await request({},{action:'mark_read',generation,through});
        if(current()&&result.state==='read'){
          head=result.summary.head;mark.hidden=!result.summary.unread;
          window.tenantOperator?.setInstagramCommentUnread?.(result.summary,through);
        }
      }catch{if(current())status.textContent=t[19];}finally{mark.disabled=false;}
    });mark.hidden=true;
    if(panel){panel.list.append(mark,status,more);panel.detail.append(body);}
    else{box.append(heading,button(t[1],close),mark,status,body,more);document.body.append(box);box.showModal();}
    const refresh=window.tenantCommentRefresh?.(ctrl.signal,async()=>{
      const result=await load(false,true);
      if(result===false)return false;
      const replies=await Promise.all([...openReplies.values()].map(loadReplies=>loadReplies()));
      return !replies.includes(false);
    });
    if(refresh)status.after(refresh.retry);
    else void load();
  }
  window.tenantInstagramComments={open,title};
})();
