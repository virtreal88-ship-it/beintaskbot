/* Instagram transports attachments and message actions through the current CRM route. */
(()=>{
  'use strict';
  const files={
    'image/jpeg':'image','image/png':'image','video/mp4':'video','video/ogg':'video','video/x-msvideo':'video','video/quicktime':'video','video/webm':'video',
    'audio/aac':'audio','audio/mp4':'audio','audio/x-m4a':'audio','audio/wav':'audio','audio/x-wav':'audio','application/pdf':'file'
  };
  const accept=Object.keys(files).join(',');
  const recordFormats=['audio/mp4;codecs=mp4a.40.2','audio/mp4','audio/aac'];
  const palette=['❤️','👍','😂','😮','😢','🙏'];
  const style=document.createElement('style');
  style.textContent=`
    [data-ig-attachments] :is(img,video){display:block;max-width:100%;max-height:min(52vh,380px);object-fit:contain}
    [data-ig-attachments] .operator-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
    [data-instagram-actions][open]{flex-basis:100%}
    [data-instagram-actions] .operator-action-menu{position:static;grid-template-columns:repeat(3,minmax(0,1fr));min-width:0;margin-top:4px}
    [data-instagram-actions] .operator-action-menu button{grid-column:1/-1}
    [data-instagram-actions] .operator-action-menu button[data-emoji]{grid-column:auto;text-align:center}
    [data-instagram-quote][hidden],[data-instagram-actions][hidden]{display:none!important}
    [data-instagram-quote]{display:flex;align-items:center;gap:8px}
    [data-instagram-quote] .operator-quote-preview{flex:1;min-width:0}
  `;
  document.head.append(style);
  const copy={
    ru:{attach:'Прикрепить файл',file:'Файл',image:'Фото',video:'Видео',audio:'Аудио',preview:'Открыть вложение',download:'Скачать',unavailable:'Вложение недоступно',limits:'JPEG или PNG до 8 МБ. Видео, аудио или PDF до 25 МБ.',actions:'Действия с сообщением',reply:'Ответить с цитатой',cancel:'Отменить цитату',react:'Реакция',remove:'Снять реакцию',seen:'Отметить прочитанным в Instagram',unknown:'Результат неизвестен. Проверьте статус отправки.',check:'Проверить отправку',failed:'Действие не выполнено.',accepted:'Instagram принял запрос.',record:'Записать голосовое сообщение',stop:'Закончить запись',mic:'Не удалось записать аудио.',deleted:'Сообщение удалено'},
    az:{attach:'Fayl əlavə et',file:'Fayl',image:'Şəkil',video:'Video',audio:'Audio',preview:'Qoşmanı aç',download:'Endir',unavailable:'Qoşma əlçatan deyil',limits:'JPEG və ya PNG 8 MB-dək. Video, audio və ya PDF 25 MB-dək.',actions:'Mesaj əməliyyatları',reply:'Sitatla cavab ver',cancel:'Sitatı ləğv et',react:'Reaksiya',remove:'Reaksiyanı sil',seen:'Instagram-da oxunmuş kimi qeyd et',unknown:'Nəticə məlum deyil. Göndərilməni yoxlayın.',check:'Göndərilməni yoxla',failed:'Əməliyyat yerinə yetirilmədi.',accepted:'Instagram sorğunu qəbul etdi.',record:'Səsli mesaj yaz',stop:'Yazını bitir',mic:'Səs yazmaq mümkün olmadı.',deleted:'Mesaj silinib'},
    en:{attach:'Attach file',file:'File',image:'Photo',video:'Video',audio:'Audio',preview:'Open attachment',download:'Download',unavailable:'Attachment unavailable',limits:'JPEG or PNG up to 8 MB. Video, audio or PDF up to 25 MB.',actions:'Message actions',reply:'Reply with quote',cancel:'Cancel quote',react:'Reaction',remove:'Remove reaction',seen:'Mark as seen on Instagram',unknown:'The result is unknown. Check the send status.',check:'Check send status',failed:'Action failed.',accepted:'Instagram accepted the request.',record:'Record a voice message',stop:'Finish recording',mic:'Could not record audio.',deleted:'Message deleted'}
  };
  const words=()=>copy[window.tenantI18n?.language]||copy.en;
  const transcribeLabel=()=>({ru:'Расшифровать аудио',az:'Səsi mətnə çevir',en:'Transcribe audio'})[window.tenantI18n?.language]||'Transcribe audio';
  const base='/api/platform/integrations/instagram/';
  const create=(tag,cls,text)=>{const item=document.createElement(tag);if(cls)item.className=cls;if(text)item.textContent=text;if(tag==='button')item.type='button';return item;};
  function mount({view,member,form,isCurrent,refresh,onWorkChanged}){
    const route=view.route,signal=view.abort.signal,actions=form.querySelector('.operator-composer-actions');
    const active=()=>isCurrent()&&view.canReply&&!view.changing&&!view.sending;
    const publicComposer=()=>active()&&!document.hidden&&!form.classList.contains('dialog-channel-muted');
    const identity={thread:route.conversation_id,source_revision:route.source_revision,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id};
    const url=(resource,params={})=>base+resource+'?'+new URLSearchParams({...identity,...params});
    const quoteKey=view.draftKey+':quote',pendingKey=view.draftKey+':attachment',actionKey=view.draftKey+':action';
    let quote=null,restored=false,preview=null,uploading=false,recorder=null,recordButton=null;
    let typingTimer,typingOffTimer,typingUntil=0,typingQueue=Promise.resolve();
    const mediaUrls=new Map();
    const quoteBox=create('div','operator-quote'),quoteText=create('span','operator-quote-preview'),clearQuoteButton=create('button','outline','×');
    quoteBox.dataset.instagramQuote='';
    clearQuoteButton.title=words().cancel;clearQuoteButton.setAttribute('aria-label',words().cancel);
    quoteBox.hidden=true;quoteBox.append(quoteText,clearQuoteButton);form.prepend(quoteBox);
    function clearQuote(){quote=null;sessionStorage.removeItem(quoteKey);quoteBox.hidden=true;}
    clearQuoteButton.onclick=()=>{clearQuote();onWorkChanged?.();};
    function updateQuote(){
      if(!view.work)return;
      if(!restored){restored=true;quote=sessionStorage.getItem(quoteKey);}
      const row=view.nodes.get(quote)?.row;
      if(!quote||row?.deleted){clearQuote();return;}
      quoteText.textContent=(row?.body||words()[row?.attachments?.[0]?.kind]||words().reply).slice(0,160);
      quoteBox.hidden=false;
    }
    const picker=create('input');picker.type='file';picker.accept=accept;picker.hidden=true;
    const plus=create('button','outline operator-icon-action','+');
    plus.title=words().attach;plus.setAttribute('aria-label',words().attach);plus.dataset.instagramAttach='';
    const check=create('button','outline',words().check);check.dataset.instagramCheck='';check.hidden=true;
    actions.prepend(plus,picker);view.notice.before(check);
    const notice=text=>{if(isCurrent())view.notice.textContent=text;};
    const objectUrl=(key,blob)=>{release(key);const value=URL.createObjectURL(blob);mediaUrls.set(key,value);return value;};
    function release(key){const previous=mediaUrls.get(key);if(previous){URL.revokeObjectURL(previous);mediaUrls.delete(key);}}
    async function receipt(id){
      const res=await fetch(url('attachment',{receipt:id}),{credentials:'same-origin',cache:'no-store',signal});
      if(!res.ok)throw Error(words().unknown);
      return res.json();
    }
    check.onclick=async()=>{
      const attachment=sessionStorage.getItem(pendingKey);
      const actionId=sessionStorage.getItem(actionKey);
      const id=attachment||actionId||JSON.parse(sessionStorage.getItem(view.textPendingKey)||'null')?.id;
      if(!id||!isCurrent()||check.disabled)return;
      check.disabled=true;
      try{
        const result=await receipt(id);
        if(!isCurrent())return;
        if(result.state==='accepted'&&(result.provider_id||id===actionId)||result.state==='rejected'){
          if(attachment){
            sessionStorage.removeItem(pendingKey);
            if(result.state==='accepted'&&quote===sessionStorage.getItem(pendingKey+':quote'))clearQuote();
            sessionStorage.removeItem(pendingKey+':quote');
          }
          else if(actionId)sessionStorage.removeItem(actionKey);
          else await view.settleTextReceipt(id,result);
          if(!isCurrent())return;
          notice(result.state==='accepted'?words().accepted:words().failed);
          if(result.state==='accepted')await refresh();
        }else notice(words().unknown);
      }catch{notice(words().unknown);}
      finally{check.disabled=false;update();}
    };
    function closePreview(){
      if(!preview)return;
      preview.dialog.close();preview.dialog.remove();
      if(preview.url)URL.revokeObjectURL(preview.url);
      preview=null;
    }
    function stage(file){
      if(!publicComposer()||!view.canSendMedia||uploading||!file||sessionStorage.getItem(pendingKey)||sessionStorage.getItem(view.textPendingKey))return;
      const mime=file.type.split(';')[0].toLowerCase(),kind=files[mime];
      if(!kind||!file.size||file.size>(kind==='image'?8:25)*1024*1024){notice(words().limits);return;}
      const revision=view.work.revision,request=crypto.randomUUID(),replyTo=quote;
      closePreview();notice('');
      preview=window.tenantCustomerMedia.createPreview({blob:file,mime,name:file.name},{close:closePreview,busy:()=>uploading,send:async()=>{
        if(!publicComposer()||!view.canSendMedia||uploading||!preview||view.work.revision!==revision||quote!==replyTo||sessionStorage.getItem(pendingKey)||sessionStorage.getItem(view.textPendingKey))return;
        uploading=true;preview.sendButton.disabled=true;preview.close.disabled=true;update();
        sessionStorage.setItem(pendingKey,request);
        if(replyTo)sessionStorage.setItem(pendingKey+':quote',replyTo);
        else sessionStorage.removeItem(pendingKey+':quote');
        const params={request,revision,name:file.name.slice(0,160),...(replyTo?{reply_to:replyTo}:{})};
        try{
          const res=await fetch(url('attachment',params),{method:'POST',credentials:'same-origin',headers:{'Content-Type':mime},body:file,signal});
          const result=await res.json();
          if(!isCurrent())return;
          if(res.ok&&result.state==='accepted'&&result.provider_id){
            sessionStorage.removeItem(pendingKey);sessionStorage.removeItem(pendingKey+':quote');clearQuote();notice(words().accepted);await refresh();
          }else if(result.state==='rejected'||result.state==='outside_window'||[400,403,404,409,413,415,422].includes(res.status)){
            sessionStorage.removeItem(pendingKey);sessionStorage.removeItem(pendingKey+':quote');notice(result.state==='outside_window'?view.reason.textContent||words().failed:words().failed);
            await refresh();
          }else notice(words().unknown);
        }catch{notice(words().unknown);}
        finally{uploading=false;closePreview();if(isCurrent())update();}
      }});
      preview.revision=revision;preview.dialog.showModal();
    }
    plus.onclick=()=>{if(publicComposer()&&!plus.disabled)picker.click();};
    picker.onchange=()=>{const file=picker.files[0];picker.value='';stage(file);};
    if(window.createTenantVoiceRecorder&&globalThis.MediaRecorder&&recordFormats.some(type=>MediaRecorder.isTypeSupported?.(type))&&navigator.mediaDevices?.getUserMedia){
      recordButton=create('button','outline operator-icon-action');recordButton.setAttribute('data-instagram-record','');actions.append(recordButton);
      recorder=window.createTenantVoiceRecorder({formats:recordFormats,maxBytes:25*1024*1024,onChange(state){
        if(!isCurrent())return;
        if(state.state==='ready'){
          const blob=recorder.recording();
          if(blob)stage(new File([blob],blob.type.startsWith('audio/aac')?'voice.aac':'voice.m4a',{type:blob.type}));
        }else if(state.state==='error')notice(words().mic);
        update();
      }});
      recordButton.onclick=()=>{if(!publicComposer()||!view.canSendMedia)return;if(recorder.snapshot().state==='recording')recorder.stop();else void recorder.start();};
    }
    function update(){
      if(!isCurrent())return;
      const pending=!!(sessionStorage.getItem(pendingKey)||sessionStorage.getItem(view.textPendingKey));
      plus.disabled=!active()||!view.canSendMedia||uploading||pending;
      check.hidden=!(pending||sessionStorage.getItem(actionKey))||uploading||view.sending;
      if(!active()||!view.canSendMedia||preview?.revision!==view.work?.revision){if(!uploading)closePreview();}
      if(recordButton&&recorder){
        const state=recorder.snapshot().state;
        if((!active()||!view.canSendMedia)&&['requesting','recording','stopping'].includes(state))recorder.cancel();
        recordButton.textContent=state==='recording'?'■':'🎙';
        recordButton.title=state==='recording'?words().stop:words().record;
        recordButton.setAttribute('aria-label',recordButton.title);
        recordButton.disabled=!active()||!view.canSendMedia||uploading||pending||state==='requesting'||state==='stopping';
      }
      for(const menu of view.log.querySelectorAll('[data-instagram-actions]')){
        menu.hidden=!active()||!view.canMessageAction;if(menu.hidden)menu.open=false;
      }
      for(const panel of view.log.querySelectorAll('[data-ig-transcription]')){
        if(!view.canTranscribe||panel.dataset.revision!==String(view.work?.revision)){
          panel.dataset.revision=String(view.work?.revision);delete panel.dataset.request;
          panel.querySelector('p').textContent='';panel.querySelector('button').disabled=false;
        }
        panel.hidden=!view.canTranscribe;
      }
    }
    async function action(kind,extra={},silent=false){
      if(!isCurrent()||!active()||!view.canMessageAction||document.hidden)return false;
      if(!silent&&sessionStorage.getItem(actionKey)){notice(words().unknown);return false;}
      const work=view.work,payload={thread:route.conversation_id,source_revision:route.source_revision,revision:work.revision,request:crypto.randomUUID(),action:kind,...extra};
      if(!silent)sessionStorage.setItem(actionKey,payload.request);
      try{
        const params=new URLSearchParams({expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
        const res=await fetch(base+'message-action?'+params,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal});
        const result=await res.json();if(!isCurrent()||view.work?.revision!==work.revision)return false;
        if(!res.ok||result.state!=='accepted'){
          const rejected=result.state==='rejected'||[400,403,404,409,422].includes(res.status);
          if(!silent){if(rejected)sessionStorage.removeItem(actionKey);notice(rejected?words().failed:words().unknown);}
          return false;
        }
        if(!silent){sessionStorage.removeItem(actionKey);notice(words().accepted);void refresh();}
        return true;
      }catch{if(!silent)notice(words().unknown);return false;}
      finally{if(isCurrent()&&!silent)update();}
    }
    view.input.addEventListener('input',event=>{
      if(!event.isTrusted||!publicComposer()||document.activeElement!==view.input)return;
      const revision=view.work.revision;
      const stillTyping=()=>publicComposer()&&view.work?.revision===revision&&document.activeElement===view.input;
      clearTimeout(typingTimer);clearTimeout(typingOffTimer);
      if(Date.now()>typingUntil)typingTimer=setTimeout(()=>{
        if(!stillTyping())return;
        typingUntil=Date.now()+8000;
        typingQueue=typingQueue.then(()=>stillTyping()&&action('typing_on',{},true));
      },250);
      typingOffTimer=setTimeout(()=>{
        if(stillTyping()&&typingUntil){typingQueue=typingQueue.then(()=>stillTyping()&&action('typing_off',{},true));}
        typingUntil=0;
      },3000);
    },{signal});
    function renderAttachment(row,file,index){
      const wrapper=create('section','operator-media-card');
      const title=create('strong','',file.name||words()[file.kind]||words().file);wrapper.append(title);
      if(view.panelButton.disabled||!file.available||!file.key||!['image','video','audio','file'].includes(file.kind)){wrapper.append(create('small','sub',words().unavailable));return wrapper;}
      const params={message:row.id,key:file.key},status=create('small','sub'),controls=create('div','operator-actions');
      const link=create('a','outline',words().download);link.href=url('attachment',{...params,download:'1'});link.download=file.name||'instagram';
      const show=create(file.kind==='file'?'a':'button','outline',words().preview);controls.append(show,link);wrapper.append(controls,status);
      if(file.kind==='file'){
        show.href=url('attachment',{...params,preview:'1'});show.target='_blank';show.rel='noopener noreferrer';
        return wrapper;
      }
      if(file.kind==='audio'){
        const panel=create('div'),button=create('button','outline',transcribeLabel()),output=create('p');
        panel.dataset.igTranscription='';panel.hidden=!view.canTranscribe;
        panel.dataset.revision=String(view.work?.revision);output.setAttribute('role','status');panel.append(button,output);wrapper.append(panel);
        button.onclick=async()=>{
          if(!isCurrent()||!view.canTranscribe||button.disabled||!panel.isConnected)return;
          const revision=view.work.revision,id=panel.dataset.request||crypto.randomUUID();
          panel.dataset.request=id;button.disabled=true;output.textContent='';
          const valid=()=>isCurrent()&&view.canTranscribe&&panel.isConnected&&view.work?.revision===revision&&panel.dataset.request===id;
          try{
            const res=await fetch(url('transcription'),{method:'POST',credentials:'same-origin',signal,headers:{'Content-Type':'application/json'},
              body:JSON.stringify({thread:route.conversation_id,source_revision:route.source_revision,revision,request:id,message:row.id,key:file.key})});
            const result=await res.json();
            if(!valid())return;
            if(!res.ok||result.state!=='ready'||typeof result.transcript!=='string'||!result.transcript.trim()){
              output.textContent=words().unavailable;button.disabled=false;
              if([403,404,409].includes(res.status))void refresh();
              return;
            }
            output.textContent=result.transcript;
          }catch{if(valid()){output.textContent=words().unavailable;button.disabled=false;}}
        };
      }
      const urlKey=JSON.stringify([row.id,file.key,index]);wrapper.dataset.igBlobKey=urlKey;
      show.onclick=async()=>{
        if(!isCurrent()||show.disabled)return;
        show.disabled=true;
        try{
          const res=await fetch(url('attachment',params),{credentials:'same-origin',cache:'no-store',signal});
          if(!res.ok)throw Error();
          const blob=await res.blob();
          if(!isCurrent()||!wrapper.isConnected)return;
          if(files[blob.type.split(';')[0]]!==file.kind)throw Error();
          const src=objectUrl(urlKey,blob);
          if(file.kind==='audio'){wrapper.append(window.tenantAttachmentViewer.audioPlayer(src).node);}
          else{
            const media=create(file.kind==='image'?'img':'video');
            media.src=src;
            if(file.kind==='image'){
              const enlarge=create('button','operator-photo-preview');enlarge.setAttribute('aria-label',words().preview);media.alt=title.textContent;
              enlarge.append(media);enlarge.onclick=()=>window.tenantAttachmentViewer.openPhotoViewer(media);wrapper.append(enlarge);
            }else{media.controls=true;media.playsInline=true;media.preload='metadata';wrapper.append(media);}
          }
          show.hidden=true;
        }catch{if(isCurrent()){status.textContent=words().unavailable;show.disabled=false;}}
      };
      return wrapper;
    }
    function render(node,row,old){
      const footer=node.querySelector('.operator-message-meta'),attachments=Array.isArray(row.attachments)?row.attachments:[];
      const oldFiles=old?.node.querySelector('[data-ig-attachments]');
      if(oldFiles&&!row.deleted&&JSON.stringify(attachments)===JSON.stringify(old.row.attachments)){footer.before(oldFiles);}
      else{
        for(const holder of oldFiles?.querySelectorAll('[data-ig-blob-key]')||[])release(holder.dataset.igBlobKey);
        if(attachments.length&&!row.deleted){
          const holder=create('div');holder.dataset.igAttachments='';
          attachments.forEach((file,index)=>holder.append(renderAttachment(row,file,index)));footer.before(holder);
        }
      }
      if(row.deleted||!['incoming','outgoing'].includes(row.direction))return;
      const menu=create('details','operator-more-actions'),summary=create('summary','operator-icon-button','⋯'),buttons=create('div','operator-action-menu');
      menu.dataset.instagramActions='';summary.setAttribute('aria-label',words().actions);buttons.setAttribute('role','menu');
      menu.append(summary,buttons);footer.querySelector('[data-message-footer-actions]').append(menu);
      function option(label,run){
        const button=create('button','',label);button.setAttribute('role','menuitem');
        button.onclick=async()=>{
          if(!active()||button.disabled)return;
          button.disabled=true;menu.open=false;
          try{await run();}finally{button.disabled=false;}
        };
        buttons.append(button);return button;
      }
      option(words().reply,()=>{quote=row.id;sessionStorage.setItem(quoteKey,quote);updateQuote();onWorkChanged?.();view.input.focus();});
      if(row.direction==='incoming'){
        for(const emoji of palette){const btn=option(emoji,()=>action('react',{message:row.id,reaction:emoji}));btn.dataset.emoji=emoji;btn.setAttribute('aria-label',words().react+' '+emoji);}
        if(row.reactions?.some(r=>r.sender==='operator'))option(words().remove,()=>action('unreact',{message:row.id}));
        option(words().seen,()=>action('mark_seen'));
      }
      menu.hidden=!active()||!view.canMessageAction;
    }
    function dispose(){
      clearTimeout(typingTimer);clearTimeout(typingOffTimer);recorder?.dispose();closePreview();
      for(const key of mediaUrls.keys())release(key);
    }
    update();
    function restoreQuote(id){
      const row=view.nodes.get(id)?.row;
      if(!active()||quote||!row||row.deleted)return;
      quote=id;sessionStorage.setItem(quoteKey,id);updateQuote();onWorkChanged?.();
    }
    return {render,update,updateQuote,restoreQuote,quoteId:()=>quote,hasPendingUpload:()=>uploading||!!sessionStorage.getItem(pendingKey),clearQuote,receipt,dispose};
  }
  window.tenantInstagramMedia={mount};
})();
