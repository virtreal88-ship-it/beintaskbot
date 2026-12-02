/* Chat composer outside the page shell; durable UUIDs and stale-view guards. */
(()=>{
  const copy=(key,fallback)=>window.tenantI18n?.t(key)||fallback;
  const quoteCopy=state=>({ru:{pending:'Принято в очередь. Доставка ещё не подтверждена.',retrying:'Подготовка отправки. Доставка ещё не подтверждена.',unknown:'Результат требует проверки. Повторная отправка отключена.',failed:'Отправка не подтверждена. Проверьте статус перед новым действием.',sent:'Отправлено',delivered:'Доставлено',read:'Прочитано'},az:{pending:'Növbəyə qəbul edildi. Çatdırılma təsdiqlənməyib.',retrying:'Göndərmə hazırlanır. Çatdırılma təsdiqlənməyib.',unknown:'Nəticə yoxlanmalıdır. Təkrar göndərmə söndürülüb.',failed:'Göndərmə təsdiqlənməyib. Yeni əməliyyatdan əvvəl vəziyyəti yoxlayın.',sent:'Göndərilib',delivered:'Çatdırılıb',read:'Oxunub'},en:{pending:'Queued. Delivery is not confirmed.',retrying:'Preparing send. Delivery is not confirmed.',unknown:'Outcome needs checking. Resend disabled.',failed:'Send not confirmed. Check status before another action.',sent:'Sent',delivered:'Delivered',read:'Read'}}[window.tenantI18n?.language]||{})[state]||'Delivery is not confirmed.';
  const language=()=>['ru','az','en'].includes(window.tenantI18n?.language)?window.tenantI18n.language:'az';
  function groupSendCopy(phase, code){
    const messages={
      ru:{unknown:'Доставка неизвестна. Проверьте статус перед повторной отправкой.',session:'Не отправлено. Выбранный номер WhatsApp недоступен.',membership:'Не отправлено. WhatsApp не подтвердил участие выбранного номера в группе.',check:'Не отправлено. Проверка участия номера в группе временно недоступна.'},
      az:{unknown:'Çatdırılma məlum deyil. Təkrar göndərməzdən əvvəl statusu yoxlayın.',session:'Göndərilmədi. Seçilmiş WhatsApp nömrəsi əlçatan deyil.',membership:'Göndərilmədi. WhatsApp seçilmiş nömrənin qrupda iştirakını təsdiqləmədi.',check:'Göndərilmədi. Nömrənin qrupda iştirakını yoxlamaq müvəqqəti mümkün deyil.'},
      en:{unknown:'Delivery unknown. Check the status before sending again.',session:'Not sent. The selected WhatsApp number is unavailable.',membership:'Not sent. WhatsApp did not confirm that the selected number belongs to the group.',check:'Not sent. The group membership check is temporarily unavailable.'}
    }[language()];
    if(phase==='unknown')return messages.unknown;
    if(phase!=='not_sent')return '';
    return messages[{
      native_group_session_unavailable:'session',
      native_group_membership_unconfirmed:'membership',
      native_group_check_unavailable:'check'
    }[code]||'check'];
  }
  const diagnostic=sent=>{
    const lang=language();
    const reasons={
      quoted_message_unavailable:{ru:'Не удалось однозначно найти исходное сообщение у провайдера. Ответ не отправлялся.',az:'Provayderdə ilkin mesaj dəqiq tapılmadı. Cavab göndərilməyib.',en:'The original message could not be found unambiguously at the provider. The reply was not sent.'},
      quoted_source_scope_conflict:{ru:'Источник цитаты не подтверждён. Ответ не отправлялся.',az:'İstinadın mənbəyi təsdiqlənmədi. Cavab göndərilməyib.',en:'The quoted source was not verified. The reply was not sent.'},
      quoted_source_lookup_unavailable:{ru:'Не удалось проверить источник цитаты. Ответ не отправлялся.',az:'İstinadın mənbəyini yoxlamaq mümkün olmadı. Cavab göndərilməyib.',en:'The quoted source could not be checked. The reply was not sent.'},
      quoted_provider_unavailable:{ru:'Отправка с цитатой недоступна. Ответ не отправлялся.',az:'İstinadla göndərmə əlçatan deyil. Cavab göndərilməyib.',en:'Quoted sending is unavailable. The reply was not sent.'}
    };
    if(sent.delivery_state==='failed'&&sent.retry_safe===true&&!sent.provider_message_id&&reasons[sent.error_code])return reasons[sent.error_code][lang];
    if(sent.delivery_state==='failed'&&sent.provider_message_id)return {ru:'Провайдер сообщил об ошибке доставки. Повторная отправка отключена.',az:'Provayder çatdırılma xətası bildirdi. Təkrar göndərmə söndürülüb.',en:'The provider reported a delivery failure. Resend is disabled.'}[lang];
    return quoteCopy(sent.delivery_state||'unknown');
  };
  let activeReceiptDiagnostics=()=>{},activePrimaryObserver=null,activeSend=null;
  const activeTextSends=new Set();
  const previewCopy={
    ru:{sending:'Отправляется',unknown:'Статус уточняется',accepted:'Принято к отправке',failed:'Ошибка доставки'},
    az:{sending:'Göndərilir',unknown:'Vəziyyəti yoxlanılır',accepted:'Göndərilməyə qəbul edildi',failed:'Çatdırılma xətası'},
    en:{sending:'Sending',unknown:'Status unconfirmed',accepted:'Accepted for sending',failed:'Delivery failed'}
  };
  function paintPreview(timeline,pending,state,emptyText,receipt){
    if(!timeline?.isConnected)return;
    let row=[...timeline.querySelectorAll('[data-pending-text-send]')].find(node=>node.dataset.pendingTextSend===pending.request_id);
    if(!state){
      if(row){
        row.remove();
        if(!timeline.hasChildNodes()&&emptyText)timeline.textContent=emptyText;
      }
      return;
    }
    const scroll=timeline.scrollHeight-timeline.scrollTop-timeline.clientHeight<28;
    if(!row){
      if(emptyText&&timeline.textContent.trim()===emptyText&&!timeline.children.length)timeline.replaceChildren();
      row=document.createElement('article');row.className='operator-message';
      row.dataset.direction='outgoing';row.dataset.pendingTextSend=pending.request_id;
      const body=document.createElement('p');body.className='operator-message-caption';
      body.textContent=pending.text;
      const status=document.createElement('footer');status.className='operator-message-meta operator-delivery-note';
      status.setAttribute('role','status');row.append(body,status);timeline.append(row);
    }
    if(receipt){
      row.dataset.pendingMessageId=receipt.id;
      row.dataset.pendingMessageKey=receipt.key;
    }
    const status=row.lastElementChild;
    status.textContent=previewCopy[language()][state];
    status.dataset.deliveryState=state;
    if(scroll)timeline.scrollTop=timeline.scrollHeight;
  }
  function reconcilePreview(timeline,messages){
    for(const row of timeline?.querySelectorAll('[data-pending-message-id]')||[]){
      if(messages.some(message=>message.direction==='outgoing'&&
        String(message[row.dataset.pendingMessageKey]||'')===row.dataset.pendingMessageId))row.remove();
    }
  }
  function replaceInput(input,value,draftRestored=false){
    input.value=value;
    input.dispatchEvent(new CustomEvent('input',{bubbles:true,detail:{draftRestored}}));
  }
  function bind({api,identity,leadId,me,isCurrent,reload,provider='kommo',channelId='',draftKey='',onAccepted=()=>{},getQuote=()=>null,onPending=()=>{},onDiscard=()=>{},isQuoteCurrent=()=>true,controls,commandContext,timeline,emptyText,onError=error=>alert(error.message)}){
    activeReceiptDiagnostics=()=>{};
    activePrimaryObserver?.disconnect();activePrimaryObserver=null;
    const {button,input,primary}=controls||{button:document.getElementById('sendChat'),input:document.getElementById('chatText'),primary:document.getElementById('tcComposerPrimary')};
    if(primary){
      button.dataset.composerDelegate='true';button.setAttribute('aria-hidden','true');button.tabIndex=-1;
      const refreshPrimary=()=>{const pending=button.textContent.trim()===(window.tenantI18n?.t?.('checkSend')||'Vəziyyəti yoxla'),hasText=!!input.value.trim(),label=pending?copy('checkSend','Vəziyyəti yoxla'):copy('send','Göndər');primary.textContent='↑';primary.title=label;primary.setAttribute('aria-label',label);primary.disabled=button.disabled||input.disabled||(!hasText&&!pending);primary.classList.toggle('loading',button.classList.contains('loading'));return !primary.disabled;};
      primary.onclick=()=>{if(refreshPrimary())button.click();};input.addEventListener('input',refreshPrimary);
      if(window.MutationObserver){const observer=new MutationObserver(()=>{if(!button.isConnected||!primary.isConnected){observer.disconnect();if(activePrimaryObserver===observer)activePrimaryObserver=null;return;}refreshPrimary();});activePrimaryObserver=observer;observer.observe(button,{attributes:true,childList:true,characterData:true,subtree:true});observer.observe(input,{attributes:true,attributeFilter:['disabled']});}
      refreshPrimary();
    }
    const showAccepted=text=>{
      if(!isCurrent()||!input.isConnected)return;
      let status=controls?.status||document.getElementById('tenantChatSendStatus');
      if(!status){status=document.createElement('p');status.id='tenantChatSendStatus';status.className='sub';status.setAttribute('role','status');status.setAttribute('aria-live','polite');input.before(status);}
      status.textContent=text;
    };
    const clearSendStatus=()=>{
      const status=controls?.status||document.getElementById('tenantChatSendStatus');
      if(status&&isCurrent()&&input.isConnected)status.textContent='';
    };
    const key='tenant-chat-send:'+identity+':'+leadId;
    const scope=JSON.stringify([key,provider,String(channelId),draftKey]);
    const sendKey=pending=>scope+':'+pending.request_id;
    const restoredKey=draftKey&&draftKey+':restored-quote-request';
    let restoredQuoteRequest;
    try{restoredQuoteRequest=restoredKey&&sessionStorage.getItem(restoredKey);}catch{}
    function markRestoredQuote(requestId){
      restoredQuoteRequest=requestId;
      if(!restoredKey)return;
      try{
        if(requestId)sessionStorage.setItem(restoredKey,requestId);
        else sessionStorage.removeItem(restoredKey);
      }catch{}
    }
    input.addEventListener('input',event=>{
      if(restoredQuoteRequest&&event.detail?.draftRestored!==true)markRestoredQuote(null);
    });
    const preview=(pending,state,receipt)=>{
      if(isCurrent())paintPreview(timeline,pending,state,emptyText,receipt);
    };
    const updatePreview=(pending,state,receipt)=>{
      if(activeSend?.scope===scope&&activeSend.current())activeSend.preview(pending,state,receipt);
    };
    const messageReceipt=messageId=>provider==='connect'&&messageId?{key:'external_id',id:'connect:'+messageId}:null;
    const scoped=provider==='connect'&&String(me.tenant_id)==='e09a5c24-093f-4141-992d-532052e00c90'&&String(channelId)==='96863d75-d272-4c93-a25e-ffb2b16ecae3';
    const readStatus=(path,requestId)=>api('/api/platform/crm/chat/'+path+'?'+new URLSearchParams({
      lead_id:String(leadId),expected_tenant_id:String(me.tenant_id),expected_user_id:String(me.telegram_id),
      ...(requestId?{request_id:requestId}:{})
    }),{method:'GET'});
    const readReceipt=requestId=>readStatus('quote-receipt',requestId);
    async function checkPending(pending){
      let saved=await readStatus('send-status',pending.request_id);
      if(saved.state==='unavailable'&&isCurrent()){
        saved=await api('/api/platform/crm/chat/send-status/close-unsubmitted',{
          method:'POST',body:JSON.stringify({
            lead_id:leadId,request_id:pending.request_id,
            expected_tenant_id:me.tenant_id,expected_user_id:me.telegram_id
          })
        });
      }
      if(pending.quote_message_id&&provider==='connect'&&['sending','unknown'].includes(saved.state)){
        return readReceipt(pending.request_id);
      }
      return saved;
    }
    function presentPending(pending,started=false){
      let saved;
      try{saved=JSON.parse(sessionStorage.getItem(key)||'null');}catch{}
      if(saved?.request_id!==pending.request_id)return;
      const failure=messageReceipt(saved.failed_message_id);
      const state=activeTextSends.has(sendKey(saved))?'sending':'unknown';
      updatePreview(saved,failure?'failed':state,failure);
      if(!saved.quote_message_id)return;
      onPending(saved,()=>{
        try{
          const current=JSON.parse(sessionStorage.getItem(key)||'null');
          if(current?.request_id===pending.request_id){
            sessionStorage.setItem(key,JSON.stringify({...current,quote_preview_dismissed:true}));
          }
        }catch{}
      },started);
    }
    function forgetPending(requestId){
      try{
        if(JSON.parse(sessionStorage.getItem(key)||'null')?.request_id!==requestId)return false;
        sessionStorage.removeItem(key);
        return true;
      }catch{return false;}
    }
    const checkCopy=state=>({
      ru:{blocked:'Предыдущая попытка завершилась без отправки. Теперь можно отправить ответ.',pending:'Статус предыдущей отправки пока не подтверждён. Черновик сохранён.'},
      az:{blocked:'Əvvəlki cəhddə mesaj göndərilmədi. İndi cavab göndərə bilərsiniz.',pending:'Əvvəlki göndərişin statusu hələ təsdiqlənməyib. Qaralama saxlanıldı.'},
      en:{blocked:'The previous attempt did not send. You can now send a reply.',pending:'The previous send is still unconfirmed. Your draft is saved.'}
    }[language()][state]);
    let receiptOutput;
    const showDiagnostic=sent=>{
      const text=diagnostic(sent);
      if(receiptOutput){const phase=['reserved','unknown','accepted','not_sent','legacy','unavailable'].includes(sent.delivery_phase)?sent.delivery_phase:'unavailable';const code=['quoted_message_unavailable','quoted_source_scope_conflict','quoted_source_lookup_unavailable','quoted_provider_unavailable'].includes(sent.error_code)?sent.error_code:'';receiptOutput.textContent=text+' · '+phase+(code?' · '+code:'')+(/^[0-9a-f-]{36}$/i.test(sent.request_id||'')?' · UUID: '+sent.request_id:'');}
      return text;
    };
    if(scoped){
      const labels={ru:{title:'Диагностика ответа',check:'Проверить статус ответа'},az:{title:'Cavab diaqnostikası',check:'Cavabın statusunu yoxla'},en:{title:'Reply diagnostics',check:'Check reply status'}}[language()];
      const details=document.createElement('details'),summary=document.createElement('summary'),panel=document.createElement('div'),check=document.createElement('button');details.id='quoteReceiptDiagnostic';details.className='operator-quote-receipt-diagnostic';summary.textContent=labels.title;panel.className='operator-quote-receipt-diagnostic-body';panel.style.cssText='display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:8px 0';check.type='button';check.className='outline';check.textContent=labels.check;check.dataset.quoteReceiptCheck='true';receiptOutput=document.createElement('output');receiptOutput.setAttribute('role','status');receiptOutput.style.cssText='overflow-wrap:anywhere;min-width:0';details.append(summary,panel);panel.append(check,receiptOutput);activeReceiptDiagnostics=container=>{if(container&&isCurrent())container.append(details);};
      check.onclick=async()=>{if(check.disabled||!isCurrent())return;check.disabled=true;try{let saved;try{saved=JSON.parse(sessionStorage.getItem(key)||'null');}catch{}const result=await readReceipt(saved?.quote_message_id?saved.request_id:null);if(isCurrent())showDiagnostic(result);}catch(error){if(isCurrent())receiptOutput.textContent=error.message;}finally{check.disabled=false;}};
    }

    const clearSavedDraft=text=>{
      if(draftKey&&sessionStorage.getItem(draftKey)?.trim()===text)sessionStorage.removeItem(draftKey);
    };
    function restoreDraft(pending,unconfirmedQuote=false){
      if(!pending.cleared_draft)return;
      if(activeSend?.scope===scope&&activeSend.current())activeSend.restore(pending,unconfirmedQuote);
      else if(draftKey&&sessionStorage.getItem(draftKey)===''){
        sessionStorage.setItem(draftKey,pending.cleared_draft);
        if(unconfirmedQuote)markRestoredQuote(pending.request_id);
      }
    }
    const suggestionScope=window.tenantDialogQuickReplies?.scope(input);
    const binding={
      scope,
      current:()=>input.isConnected&&isCurrent(),
      preview,
      restore:(pending,unconfirmedQuote)=>{
        if(input.value===''){
          if(unconfirmedQuote)markRestoredQuote(pending.request_id);
          replaceInput(input,pending.cleared_draft,true);
        }
      },
      unlock:()=>{button.disabled=false;button.classList.remove('loading');},
      async accepted(pending,sent){
        const restored=restoredQuoteRequest===pending.request_id;
        if(restored)markRestoredQuote(null);
        if(onAccepted(pending.text)!==true&&(!pending.cleared_draft||restored)){
          clearSavedDraft(pending.text);
          if(input.value.trim()===pending.text){
            replaceInput(input,'');
          }
        }
        button.textContent=copy('send','Göndər');
        if(sent.manual_review)showAccepted('Administrator əvvəlki mesajı təsdiqləyib; təkrar göndərilmədi.');
        else clearSendStatus();
        const receipt=messageReceipt(sent.message_id);
        preview(pending,sent.delivery_state==='failed'?'failed':'accepted',receipt);
        try{
          if(await reload(sent)||!receipt)preview(pending,null);
        }catch(error){
          if(!receipt)preview(pending,null);
          if(isCurrent())onError(error);
        }
      }
    };
    activeSend=binding;
    try{const saved=JSON.parse(sessionStorage.getItem(key)||'null');if(saved){
      const inFlight=activeTextSends.has(sendKey(saved));
      button.textContent=copy('checkSend','Vəziyyəti yoxla');button.disabled=inFlight;
      if(!saved.quote_message_id||isQuoteCurrent(saved))presentPending(saved);
    }}catch(e){button.disabled=true;}
    button.onclick=async()=>{
      if(button.disabled||!isCurrent())return;
      let pending;try{pending=JSON.parse(sessionStorage.getItem(key)||'null');}catch(e){alert('Göndərmə yaddaşı oxunmadı.');return;}
      if(!pending&&button.textContent.trim()===copy('checkSend','Vəziyyəti yoxla')){
        onDiscard();button.textContent=copy('send','Göndər');return;
      }
      const checking=Boolean(pending);
      const text=input.value.trim();if(!pending&&!text)return;
      const quote=getQuote();
      if(pending?.quote_message_id&&!isQuoteCurrent(pending)){alert('Əvvəlki mesaj başqa dialoqa aiddir.');return;}
      if(!pending){pending={...commandContext,lead_id:leadId,text,request_id:crypto.randomUUID(),expected_tenant_id:me.tenant_id,expected_user_id:me.telegram_id,...(quote||{}),...(timeline?{cleared_draft:input.value}:{})};try{sessionStorage.setItem(key,JSON.stringify(pending));}catch(e){alert('Göndərmə yaddaşı əlçatan deyil.');return;}}
      button.disabled=true;button.classList.add('loading');
      if(!checking){
        clearSendStatus();
        activeTextSends.add(sendKey(pending));
        presentPending(pending,true);
        if(pending.cleared_draft)replaceInput(input,'');
      }
      try{
        const {cleared_draft,failed_message_id,...command}=pending;
        const sent=checking?await checkPending(pending):await api('/api/platform/crm/chat/send',{method:'POST',body:JSON.stringify(command)});
        activeTextSends.delete(sendKey(pending));
        if(checking&&sent.state==='blocked'&&sent.quote_protocol!==true){
          updatePreview(pending,null);
          if(forgetPending(pending.request_id)){
            restoreDraft(pending);
            if(isCurrent()){onDiscard();button.textContent=copy('send','Göndər');showAccepted(checkCopy('blocked'));}
          }
          return;
        }
        if(checking&&sent.state!=='accepted'&&sent.quote_protocol!==true){
          showAccepted(checkCopy('pending'));
          return;
        }
        if(sent.quote_protocol===true)showDiagnostic({...sent,request_id:sent.request_id||pending.request_id});
        if(pending.quote_message_id&&sent.quote_protocol===true&&sent.provider_accepted!==true&&sent.manual_review!==true){
          const failure=sent.delivery_state==='failed'&&sent.provider_message_id&&messageReceipt(sent.message_id);
          if(failure){
            const saved=JSON.parse(sessionStorage.getItem(key)||'null');
            if(saved?.request_id===pending.request_id){
              sessionStorage.setItem(key,JSON.stringify({...saved,failed_message_id:sent.message_id}));
            }
          }
          if(sent.delivery_state==='failed'&&sent.retry_safe===true&&!sent.provider_message_id){updatePreview(pending,null);if(forgetPending(pending.request_id)){restoreDraft(pending);if(isCurrent()){onDiscard();button.textContent=copy('send','Göndər');}}}
          else {
            restoreDraft(pending,true);
            if(isCurrent()){presentPending(pending);button.textContent=copy('checkSend','Vəziyyəti yoxla');}
          }
          if(isCurrent()){
            if(!failure&&!pending.failed_message_id)alert(diagnostic(sent));
            await reload(failure?sent:undefined);
          }
          return;
        }
        if(!forgetPending(pending.request_id))return;
        window.tenantDialogQuickReplies?.resetDismissal(suggestionScope);
        // A refresh can replace the composer while this request is in flight.
        // Settle the visible draft only for the same employee and physical dialog.
        if(activeSend?.scope===scope&&activeSend.current())await activeSend.accepted(pending,sent);
        else if(!pending.cleared_draft||restoredKey&&sessionStorage.getItem(restoredKey)===pending.request_id){
          if(pending.cleared_draft)markRestoredQuote(null);
          clearSavedDraft(pending.text);
        }
      }catch(e){
        activeTextSends.delete(sendKey(pending));
        const discard=!checking&&e.keepRequest===false&&(!pending?.quote_message_id||e.deliveryPhase==='not_sent');
        if(discard){updatePreview(pending,null);if(forgetPending(pending.request_id)){restoreDraft(pending);if(isCurrent())onDiscard();}}
        else{
          updatePreview(pending,'unknown');
          if(pending.quote_message_id){
            restoreDraft(pending,true);
            if(isCurrent())presentPending(pending);
          }
        }
        if(isCurrent()){
          button.textContent=discard?copy('send','Göndər'):copy('checkSend','Vəziyyəti yoxla');
          const groupMessage=groupSendCopy(e.deliveryPhase,e.errorCode);
          if(groupMessage)showAccepted(groupMessage);
          else onError(e);
        }
      }
      finally{
        activeTextSends.delete(sendKey(pending));
        button.disabled=false;button.classList.remove('loading');
        if(activeSend!==binding&&activeSend?.scope===scope&&activeSend.current())activeSend.unlock();
      }
    };
    if(provider!=='connect')bindFile({identity,leadId,me,isCurrent,reload,input,button});
  }
  function bindFile({identity,leadId,me,isCurrent,reload,input,button}){
    if(input.closest('.tc-legacy-composer')?.querySelector('.tc-legacy-composer-attachments'))return;
    const key='tenant-chat-file:'+identity+':'+leadId;
    const host=document.createElement('div');host.className='tc-legacy-composer-attachments';host.style.cssText='display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0;min-width:0';
    host.innerHTML='<input type="file" hidden accept="image/jpeg,image/png,image/webp,application/pdf,.exe,application/x-msdownload,audio/mpeg,audio/ogg,video/mp4"><button class="outline" type="button">Fayl seç</button><span role="status" style="overflow-wrap:anywhere;min-width:0"></span><button class="outline" type="button" hidden>Faylı göndər</button>';
    const actions=input.closest('.tc-legacy-composer')?.querySelector('.operator-composer-actions'),primary=actions?.querySelector('#tcComposerPrimary');if(actions)actions.insertBefore(host,primary||null);else input.parentElement.after(host);
    const [picker,choose,status,send]=host.children;let file=null,busy=false;
    try{if(sessionStorage.getItem(key))status.textContent='Əvvəlki faylın nəticəsi yoxlanmalıdır. Eyni faylı seçin.';}catch(e){choose.disabled=true;}
    choose.onclick=()=>picker.click();picker.onchange=()=>{
      file=picker.files?.[0]||null;send.hidden=!file;
      if(file&&file.size>(/\.exe$/i.test(file.name)?100:50)*1024*1024){const limit=/\.exe$/i.test(file.name)?100:50;file=null;picker.value='';send.hidden=true;status.textContent=`Maksimum ${limit} MB.`;return;}
      status.textContent=file?.name||'';
    };
    send.onclick=async()=>{
      if(!file||busy||button.disabled||!isCurrent())return;
      busy=true;button.disabled=true;choose.disabled=true;send.disabled=true;input.disabled=true;status.textContent='Fayl hazırlanır…';
      let pending;
      try{
        const bytes=await file.arrayBuffer();if(!isCurrent())return;
        const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
        if(!isCurrent())return;
        pending=JSON.parse(sessionStorage.getItem(key)||'null');
        if(pending&&(pending.sha256!==hash||pending.name!==file.name||pending.mime!==file.type)){throw new Error('Əvvəlki faylın nəticəsi yoxlanmalıdır. Eyni faylı seçin.');}
        if(pending&&input.value.trim()&&input.value.trim()!==pending.text){throw new Error('Əvvəlki faylın nəticəsi yoxlanmalıdır. Mesaj mətni dəyişdirilmədi.');}
        if(!pending){pending={request_id:crypto.randomUUID(),lead_id:leadId,text:input.value.trim(),expected_tenant_id:me.tenant_id,expected_user_id:me.telegram_id,name:file.name,mime:file.type,sha256:hash};sessionStorage.setItem(key,JSON.stringify(pending));}
        const data=new FormData();data.append('command',JSON.stringify(pending));data.append('file',file);
        status.textContent='Yüklənir və göndərilir…';
        // No automatic retry or abort deadline: an interrupted write may be accepted.
        const response=await fetch('/api/platform/crm/chat/send-file',{method:'POST',credentials:'same-origin',body:data});
        const result=await response.json();
        if(!response.ok||!result.success){if(result.keep_request===false)sessionStorage.removeItem(key);throw new Error(result.error||'Nəticəni yoxlayın.');}
        sessionStorage.removeItem(key);if(!isCurrent())return;
        status.textContent='Kommo faylı qəbul etdi. Tarixçədə çatdırılmanı yoxlayın.';
        if(input.value.trim()===pending.text){input.value='';input.dispatchEvent(new Event('input',{bubbles:true}));}file=null;picker.value='';send.hidden=true;await reload();
      }catch(error){if(isCurrent())status.textContent=error.message;}
      finally{busy=false;button.disabled=false;choose.disabled=false;send.disabled=false;input.disabled=false;}
    };
  }
  window.tenantChatSend={bind,groupSendCopy,paintPreview,reconcilePreview,renderDiagnostics:container=>activeReceiptDiagnostics(container),clearDiagnostics:()=>{activeReceiptDiagnostics=()=>{};}};
})();
