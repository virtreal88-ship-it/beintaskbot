(() => {
  const strings={
    ru:['Комментарии TikTok','Закрыть','Публичный ответ','Опубликовать ответ','Ещё','Отметить все прочитанными','Пока нет загруженных комментариев','Повторить','Вложение','Файл не поддерживается или больше 8 МиБ','Открыть диалог','Загрузка…'],
    az:['TikTok şərhləri','Bağla','Açıq cavab','Cavabı paylaş','Daha çox','Hamısını oxunmuş kimi qeyd et','Hələ şərh yüklənməyib','Təkrar yoxla','Fayl','Format dəstəklənmir və ya fayl 8 MiB-dan böyükdür','Dialoqu aç','Yüklənir…'],
    en:['TikTok comments','Close','Public reply','Publish reply','More','Mark all as read','No comments loaded yet','Retry','Attachment','Unsupported format or file exceeds 8 MiB','Open conversation','Loading…']
  };
  const copy=()=>strings[window.tenantI18n?.language]||strings.ru;
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;};
  function open({request,signal,readOnly,openThread,statusText,panel,ownerJournal}){
    if(signal.aborted)return;
    const t=copy(),dialog=el('dialog','','operator-new-chat-dialog');
    dialog.setAttribute('aria-label',t[0]);const title=el('h2',t[0]),done=el('button',t[1],'outline'),body=el('div'),status=el('p');
    const abort=new AbortController();let cursor,generation,head,loading=false;
    const dispose=()=>{abort.abort();signal.removeEventListener('abort',close);dialog.remove();};
    const close=()=>panel?dispose():dialog.close();
    const control=(label,action)=>{const button=el('button',label,'outline');button.type='button';button.onclick=action;return button;};
    done.onclick=close;status.setAttribute('role','status');
    const more=control(t[4],()=>load(true)),mark=control(t[5],async()=>{
      try{await request({comments:'seen'},{generation,through:head},abort.signal);mark.hidden=true;}
      catch(e){if(!abort.signal.aborted)status.textContent=e.message;}
    });
    const lang=window.tenantI18n?.language;
    const labels={ru:['Ссылка на своё видео','Загрузить комментарии','Запрошено обновление','Обновить','Часть комментариев пока недоступна'],
      az:['Videonun keçidi','Şərhləri yüklə','Yeniləmə istənildi','Yenilə','Bəzi şərhlər hələ əlçatan deyil'],
      en:['Link to your video','Load comments','Refresh requested','Refresh','Some comments are temporarily unavailable']}[lang]||['Video URL','Load comments','Refresh requested','Refresh','Some comments are unavailable'];
    const url=el('input');url.type='url';url.placeholder=labels[0];url.setAttribute('aria-label',labels[0]);
    const fetchVideo=control(labels[1],async()=>{
      try{
        const link=new URL(url.value);
        const id=link.pathname.match(/^\/@[\w.-]+\/video\/(\d{1,30})\/?$/)?.[1];
        if(link.protocol!=='https:'||link.hostname!=='www.tiktok.com'||!id)throw Error(labels[0]);
        await request({comments:'refresh'},{video:id},abort.signal);status.textContent=labels[2];
      }catch(e){if(!abort.signal.aborted)status.textContent=e.message;}
    });
    let canWrite=readOnly===false;
    const controls=panel?.list||dialog;
    if(!panel)dialog.append(title,done);
    if(panel||canWrite)controls.append(url,fetchVideo);
    url.hidden=fetchVideo.hidden=!canWrite;
    controls.append(control(labels[3],()=>load(false)),status,more,mark);
    signal.addEventListener('abort',close,{once:true});
    if(panel)panel.detail.append(body);
    else{dialog.append(body);document.body.append(dialog);dialog.onclose=dispose;dialog.showModal();}
    function card(row){
      const item=el('article','','operator-message');
      const video=el('a',row.title||'TikTok');video.href='https://www.tiktok.com/@'+encodeURIComponent(row.owner)+'/video/'+encodeURIComponent(row.video);
      video.target='_blank';video.rel='noopener noreferrer';
      item.append(video,el('p',row.body,'operator-message-body'),el('small','@'+row.author+' · '+new Date(row.posted*1000).toLocaleString()));
      if(row.thread)item.append(control(t[10],()=>{if(panel)panel.openChat();else close();openThread(row.thread);}));
      if(canWrite){
        const edit=el('textarea');edit.maxLength=6000;edit.placeholder=t[2];edit.setAttribute('aria-label',t[2]);
        const note=el('small');note.setAttribute('role','status');
        const form=el('div');form.hidden=true;
        const reveal=control(t[2],()=>{form.hidden=false;edit.focus();reveal.hidden=true;});
        let key;
        const submit=control(t[3],async()=>{
          if(!edit.value.trim())return;
          key??=crypto.randomUUID();submit.disabled=true;edit.disabled=true;
          try{
            const params={generation,video:row.video,comment:row.comment,request:key,text:edit.value.trim()};
            const res=await request({comments:'reply'},params,abort.signal);
            note.textContent=statusText(res.status);
            for(let i=0;i<30&&!abort.signal.aborted;i++){
              await new Promise(ok=>setTimeout(ok,2000));
              if(abort.signal.aborted)return;
              const state=await request({comments:'1',request:key},null,abort.signal);
              note.textContent=statusText(state.status);
              if(!['queued','sending'].includes(state.status))break;
            }
          }catch(e){if(!abort.signal.aborted){note.textContent=e.message;submit.disabled=false;}}
        });
        form.append(edit,submit,note);item.append(reveal,form);
      }
      return item;
    }
    const publications=panel&&window.tenantCommentPublications({panel,body,ownerJournal,identify:row=>({id:row.video,title:row.title}),render:card});
    async function load(append){
      if(loading||abort.signal.aborted)return;
      loading=true;more.disabled=true;mark.hidden=true;status.textContent=t[11];
      try{
        const page=await request({comments:'1',...(append&&cursor?{before:String(cursor)}:{})},null,abort.signal);
        if(abort.signal.aborted)return;
        if(append&&generation!==page.generation){publications?.clear();body.replaceChildren();loading=false;return load(false);}
        const nextCanWrite=readOnly!==true&&page.read_only!==true;
        if(append&&canWrite!==nextCanWrite){
          canWrite=nextCanWrite;publications?.clear();body.replaceChildren();loading=false;return load(false);
        }
        canWrite=nextCanWrite;url.hidden=fetchVideo.hidden=!canWrite;
        generation=page.generation;cursor=page.before;head=page.head;
        if(!append)body.replaceChildren();
        if(publications)publications.update(page.comments,{append});else body.append(...page.comments.map(card));
        status.textContent=page.sync_state==='partial'?labels[4]:body.childElementCount?'':page.sync_state==='available'?t[6]:t[11];
        more.hidden=!cursor;mark.hidden=!page.unread;
      }catch(e){if(!abort.signal.aborted){if(panel&&[401,403,404].includes(e.status)){publications.clear();url.hidden=fetchVideo.hidden=mark.hidden=true;}status.textContent=e.message;more.textContent=t[7];more.hidden=false;}}
      finally{loading=false;more.disabled=false;}
    }
    void load(false);
  }
  window.tenantTikTokComments={open,copy};
})();
