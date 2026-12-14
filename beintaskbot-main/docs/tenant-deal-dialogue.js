/* The deal owns selection and visibility. The operator pane owns the conversation. */
(() => {
  function mount({panel,chat,modal,source,id,member,api,current,legacyChat,openLegacyChat,selectDialog,crmContact,loadRelated,readDirectHistory,openExternal}){
    const c=({
      ru:{title:'Диалоги',loading:'Загружаем диалог…',empty:'К сделке не привязан доступный диалог.',error:'Не удалось загрузить диалог.',retry:'Повторить',choose:'Выберите диалог',back:'К выбору диалога',direct:'Напрямую',contact:'По контакту',company:'По компании',relationshipError:'Часть связей CRM временно недоступна.',responsible:'Ответственный'},
      az:{title:'Dialoqlar',loading:'Dialoq yüklənir…',empty:'Sövdələşməyə əlçatan dialoq bağlanmayıb.',error:'Dialoqu yükləmək mümkün olmadı.',retry:'Təkrar et',choose:'Dialoq seçin',back:'Dialoq seçiminə qayıt',direct:'Birbaşa',contact:'Əlaqəyə görə',company:'Şirkətə görə',relationshipError:'CRM əlaqələrinin bir qismi müvəqqəti əlçatan deyil.',responsible:'Məsul şəxs'},
      en:{title:'Conversations',loading:'Loading conversation…',empty:'There is no accessible conversation linked to this lead.',error:'Could not load conversation.',retry:'Retry',choose:'Choose a conversation',back:'Choose another conversation',direct:'Direct',contact:'By contact',company:'By company',relationshipError:'Some CRM relationships are temporarily unavailable.',responsible:'Responsible'}
    })[window.tenantI18n?.language||'az'];
    if(loadRelated)c.empty=({ru:'Нет доступных диалогов заказа.',az:'Sifarişə bağlı əlçatan dialoq yoxdur.',en:'No conversations available for this order.'})[window.tenantI18n?.language||'az'];
    const linkedCopy=({
      ru:{full:'Более ранние сообщения',scoped:'К переписке по сделке',earlier:'Более ранние сообщения',empty:'В сделке пока нет сообщений этого чата.'},
      az:{full:'Əvvəlki mesajlar',scoped:'Sövdələşmənin yazışmasına qayıt',earlier:'Əvvəlki mesajlar',empty:'Bu sövdələşmədə hələ mesaj yoxdur.'},
      en:{full:'Earlier messages',scoped:'Back to lead messages',earlier:'Earlier messages',empty:'This lead has no messages from this conversation yet.'}
    })[window.tenantI18n?.language||'az'];
    const whatsappCopy=({
      ru:{loading:'Ищем WhatsApp-диалог…',empty:'По этому номеру пока нет доступного WhatsApp-диалога.',
        attach:'Привязать WhatsApp',error:'Не удалось проверить WhatsApp-диалог. Повторите поиск.',close:'Закрыть поиск'},
      az:{loading:'WhatsApp dialoqu axtarılır…',empty:'Bu nömrə üçün əlçatan WhatsApp dialoqu hələ yoxdur.',
        attach:'WhatsApp dialoqunu bağla',error:'WhatsApp dialoqu yoxlanmadı. Yenidən axtarın.',close:'Axtarışı bağla'},
      en:{loading:'Finding the WhatsApp chat…',empty:'There is no accessible WhatsApp chat for this number yet.',
        attach:'Link WhatsApp chat',error:'Could not verify the WhatsApp chat. Search again.',close:'Close search'}
    })[window.tenantI18n?.language||'az'];
    const sourceCopy=({
      ru:{label:'Источник WhatsApp для автопривязки',automatic:'Любой при единственном совпадении',unavailable:'Выбранный источник недоступен',
        locked:'Переписка уже привязана',pending:'Проверяем выбранный источник…',notLinked:'Подходящий чат на выбранном источнике пока не привязан.',
        error:'Не удалось сохранить источник. Обновите карточку сделки.'},
      az:{label:'Avtomatik bağlama üçün WhatsApp mənbəyi',automatic:'Yalnız bir uyğunluq olduqda istənilən mənbə',unavailable:'Seçilmiş mənbə əlçatan deyil',
        locked:'Yazışma artıq bağlanıb',pending:'Seçilmiş mənbə yoxlanılır…',notLinked:'Seçilmiş mənbədə uyğun dialoq hələ bağlanmayıb.',
        error:'Mənbə saxlanmadı. Sövdələşmə kartını yeniləyin.'},
      en:{label:'WhatsApp source for automatic linking',automatic:'Any source with a single match',unavailable:'Selected source is unavailable',
        locked:'A conversation is already linked',pending:'Checking the selected source…',notLinked:'No matching chat has been linked on this source yet.',
        error:'Could not save the source. Refresh the deal.'}
    })[window.tenantI18n?.language||'az'];
    const tools=document.createElement('div'),body=document.createElement('div'),sourceControl=document.createElement('div');
    const layout=document.createElement('div'),sidebar=document.createElement('div'),
      heading=document.createElement('h3'),choices=document.createElement('div'),main=document.createElement('div'),
      linkedHeader=document.createElement('header');
    layout.className='deal-linked-dialog-layout';
    sidebar.className='deal-linked-dialog-sidebar';
    sidebar.setAttribute('role','complementary');
    sidebar.setAttribute('aria-label',c.title);
    sidebar.hidden=true;
    heading.textContent=c.title;
    choices.className='deal-linked-dialog-choices';
    const headingRow=document.createElement('div');
    headingRow.className='deal-dialogues-heading';
    const newCopy=({ru:'Начать новый чат',az:'Yeni çat başlat',en:'Start a new chat'})[window.tenantI18n?.language]||'Yeni çat başlat';
    let composePhone='',offlineReadOnly=source==='kommo';
    const compose=button('+',()=>{
      if(!visible()||compose.disabled||offlineReadOnly)return;
      const phone=composePhone;
      void window.tenantDialogNewChat?.openForDeal({dealSource:source,dealId:String(id),phone,
        isCurrent:()=>visible()&&composePhone===phone,onOpened:openComposed});
    });
    compose.className='deal-dialogue-new';compose.title=newCopy;
    compose.setAttribute('aria-label',newCopy);compose.setAttribute('aria-haspopup','dialog');
    compose.hidden=true;
    headingRow.append(heading,compose);sidebar.append(headingRow,choices);
    main.className='deal-linked-dialog-main';
    linkedHeader.className='deal-linked-chat-header';
    linkedHeader.hidden=true;
    sourceControl.className='deal-whatsapp-source';
    sourceControl.hidden=true;
    tools.className='deal-linked-dialog-tools';
    body.className='deal-linked-dialog-body';
    const back=button(c.title,()=>{
      const previous=selection;
      choose();
      if(previous)routeButtons.get(routeKey(previous))?.focus();
    });
    back.className='deal-linked-dialog-back outline';
    back.setAttribute('aria-label',c.back);
    back.hidden=true;
    main.append(back,linkedHeader,tools,body);
    layout.append(sidebar,main);
    panel.append(sourceControl,layout);
    // The legacy and embedded composers share historical element IDs.
    // Keep the inactive legacy nodes off-document rather than merely hidden.
    chat.remove();
    let legacyMounted=false;
    let active=false,disposed=false,request,conversation,routes,selection,historyRequest;
    let relationshipError=false;
    let phoneRequest,autoLinkRequest,sourceRequest,autoSettings,canFindWhatsApp=false;
    const snapshots=new Map();
    const routeButtons=new Map();
    const legacy=legacyChat?{...legacyChat,provider:'kommo',lead_id:String(id),legacy:true}:null;
    const routeKey=route=>JSON.stringify([route.legacy?'legacy_kommo':route.provider,String(route.lead_id),route.channel_id,route.conversation_id,route.deal_link_id||'']);
    const relationLabel=route=>route.relation==='company'?c.company:route.relation==='contact'?c.contact:route.relation==='direct'?c.direct:'';
    const visible=()=>active&&!disposed&&current()&&panel.isConnected&&!panel.hidden;
    function button(label,callback){
      const node=document.createElement('button');
      node.type='button';node.className='outline';node.textContent=label;node.onclick=callback;
      return node;
    }
    const cleanName=value=>typeof value==='string'?value.trim().replace(/\s+/g,' '):'';
    const sameName=(a,b)=>!!a&&!!b&&a.normalize('NFKC').toLowerCase()===b.normalize('NFKC').toLowerCase();
    const canonicalPhone=value=>{
      const text=typeof value==='string'?value.trim():'';
      if(!/^\+?[0-9 ().-]+$/.test(text))return '';
      const digits=text.replace(/\D/g,'');
      // Keep the same canonical AZ national forms accepted by the CRM.
      if(!text.startsWith('+')&&/^0?[1-9][0-9]{8}$/.test(digits))return '994'+digits.slice(-9);
      return /^[1-9]\d{6,14}$/.test(digits)?digits:'';
    };
    function exactConnectPhone(route){
      const idMatch=String(route.conversation_id||'').match(/^([1-9]\d{6,14})@(?:s\.whatsapp\.net|c\.us)$/);
      const isDirectId=idMatch||/^[1-9]\d{5,22}@lid$/.test(String(route.conversation_id||''));
      if(!isDirectId||route.customer_kind==='group'||route.conversation_kind==='group'||
          route.identity_conflict||route.contact_identity_conflict)return '';
      // A stored Deal/Connect link returns canonical identity, not a contact label.
      const proof=route.canonical_phone??(route.deal_link_id?route.customer_phone:null);
      const verified=typeof proof==='string'&&/^\+?[1-9]\d{6,14}$/.test(proof)?proof.replace(/^\+/,''):'';
      if(proof&&(!verified||idMatch&&idMatch[1]!==verified))return '';
      return verified||idMatch?.[1]||'';
    }
    function routeName(route){
      if(route.provider!=='connect')return route.customer_name||route.channel_name||c.title;
      const channel=cleanName(route.channel_name);
      const known=[route.manual_display_name,route.customer_name].map(cleanName).find(name=>
        name&&!sameName(name,channel)&&!/^[+0-9(). -]+$/.test(name)&&!/@(?:s\.whatsapp\.net|c\.us|g\.us|lid)$/i.test(name)&&
        !['whatsapp','whatsapp contact','контакт whatsapp','whatsapp kontaktı'].includes(name.toLowerCase()));
      if(known)return known;
      const phone=exactConnectPhone(route);
      if(phone){
        const attached=crmContact?.();
        const name=cleanName(attached?.name??attached?.display_name);
        if(name&&canonicalPhone(attached?.phone)===phone)return name;
        return '+'+phone;
      }
      return 'WhatsApp';
    }
    const routeChannel=route=>cleanName(route.channel_name)||(route.provider==='connect'?'WhatsApp':route.provider==='kommo'?'Kommo':'');
    function routeMeta(route,name){
      const connect=route.provider==='connect';
      const phone=connect?exactConnectPhone(route):cleanName(route.customer_phone);
      return [connect&&phone?'+'+phone:phone,cleanName(route.assignee_name)]
        .filter((part,index,all)=>part&&!sameName(part,name)&&!sameName(part,routeChannel(route))&&all.indexOf(part)===index).join(' · ');
    }
    function routeIdentity(route){
      const name=routeName(route), avatar=document.createElement('span'), content=document.createElement('span'),
        title=document.createElement('strong'),meta=document.createElement('small');
      avatar.className='deal-dialogue-avatar';
      avatar.setAttribute('aria-hidden','true');
      avatar.textContent=Array.from(name.trim())[0]?.toLocaleUpperCase()||'?';
      content.className='deal-dialogue-identity';
      title.textContent=name;
      content.append(title);
      const channel=routeChannel(route);
      if(channel){meta.dataset.dealDialogueChannel='';meta.textContent=channel;content.append(meta);}
      const details=routeMeta(route,name);
      if(details){
        const secondary=document.createElement('small');secondary.textContent=details;content.append(secondary);
      }
      return {avatar,content};
    }
    function headerSource(route){
      const provider=({connect:'WhatsApp',kommo:'Kommo',tiktok:'TikTok',instagram:'Instagram',operator_widget:'Operator'})[route?.provider]||'';
      const channel=cleanName(route?.channel_name);
      return loadRelated&&channel&&!sameName(channel,provider)?[provider,channel].filter(Boolean).join(' · '):provider;
    }
    function showHeader(route){
      const {avatar,content}=routeIdentity(route);
      const channel=content.querySelector('[data-deal-dialogue-channel]');
      if(channel)channel.remove();
      const label=headerSource(route);
      if(label){
        const source=document.createElement('small');
        source.dataset.dealDialogueChannel='';
        source.textContent=label;
        content.append(source);
      }
      linkedHeader.replaceChildren(avatar,content);
      linkedHeader.hidden=false;
    }
    let verifiedDirect=null;
    const verifyDirect=!!legacy&&(legacy.savedKommo||!!readDirectHistory);
    const mergeLegacy=items=>{
      const direct=verifyDirect?verifiedDirect:legacy;
      return direct&&!items.some(route=>route.provider==='kommo'&&String(route.lead_id)===String(id))?[direct,...items]:items;
    };
    function updateSelection(route){
      const previous=selection;
      selection=route;
      if(previous!==route){
        const support=route?.provider==='connect'&&route.channel_id&&route.conversation_id
          ?{provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id}:null;
        if(!loadRelated)document.dispatchEvent(new CustomEvent('tenant-deal-support-route',{detail:{host:modal,source:support,picker:selectDialog,current:()=>current()&&selection===route&&panel.isConnected}}));
      }
      const selected=route?routeKey(route):null;
      panel.dataset.dialogSelected=String(Boolean(route));
      back.hidden=!route||!routeButtons.size;
      for(const [key,choice] of routeButtons)choice.setAttribute('aria-pressed',String(key===selected));
    }
    let nextRelatedPage=null, relatedPageRequest=null;
    async function moreRelated(button){
      if(!visible()||!nextRelatedPage||relatedPageRequest)return;
      const controller=new AbortController();
      relatedPageRequest=controller;button.disabled=true;
      try{
        const data=await loadRelated(controller.signal,nextRelatedPage);
        if(!visible()||controller.signal.aborted)return;
        const known=new Set((routes||[]).map(routeKey));
        for(const route of data.dialogs||[]){
          const key=routeKey(route);
          if(!known.has(key)){known.add(key);routes.push(route);}
        }
        nextRelatedPage=data.next_page||null;
        renderChoices();
      }catch{
        if(visible()&&!controller.signal.aborted)button.textContent=c.retry;
      }finally{
        if(relatedPageRequest===controller)relatedPageRequest=null;
        button.disabled=false;
      }
    }
    function renderChoices(){
      routeButtons.clear();
      choices.replaceChildren();
      compose.hidden=!!loadRelated||offlineReadOnly||!window.tenantDialogNewChat?.openForDeal||!member||!window.tenantOperator?.hasRight?.('dialogs');
      sidebar.hidden=!routes?.length&&compose.hidden;
      for(const route of routes||[]){
        const key=routeKey(route);
        const item=button('',()=>{if(!selection||routeKey(selection)!==key)void show(route);});
        item.className='deal-dialogue-choice';
        const {avatar,content}=routeIdentity(route);
        const detail=[relationLabel(route)].filter(Boolean);
        if(detail.length){
          const subtitle=document.createElement('small');
          subtitle.textContent=detail.join(' · ');
          content.append(subtitle);
        }
        item.append(avatar,content);
        routeButtons.set(key,item);
        choices.append(item);
      }
      panel.dataset.hasDialogues=String(!sidebar.hidden);
      updateSelection(selection);
      if(routes?.length&&nextRelatedPage&&loadRelated){
        const title=({ru:'Загрузить ещё диалоги',az:'Daha çox dialoq yüklə',en:'Load more conversations'})[window.tenantI18n?.language]||'Load more conversations';
        const more=button(title,()=>void moreRelated(more));
        more.dataset.relatedNextPage='';
        choices.append(more);
      }
    }
    function relationshipNotice(){
      if(!relationshipError)return null;
      const note=document.createElement('span');note.setAttribute('role','status');note.textContent=c.relationshipError;return note;
    }
    function appendResponsible(route){
      const value=route?.assignee_name||'';
      if(!value)return;
      const note=document.createElement('span');note.className='deal-dialog-assignee';note.textContent=c.responsible+': '+value;tools.append(note);
    }
    function message(text,retry){
      const status=document.createElement('span');
      status.setAttribute('role','status');
      status.textContent=text;
      tools.replaceChildren(status);
      if(retry)tools.append(button(c.retry,retry));
      const notice=relationshipNotice();if(notice)tools.append(notice);
    }
    function stopConversation(keep=true){
      historyRequest?.abort();
      historyRequest=null;
      phoneRequest?.abort();
      phoneRequest=null;
      autoLinkRequest?.abort();
      autoLinkRequest=null;
      if(conversation){
        const snapshot=conversation.release();
        if(keep&&snapshot&&selection)snapshots.set(routeKey(selection),snapshot);
        conversation=null;
      }
      chat.remove();
      linkedHeader.hidden=true;
      linkedHeader.replaceChildren();
      body.replaceChildren();
    }
    async function findWhatsApp(route,messageId){
      if(!visible()||selection!==route)return;
      phoneRequest?.abort();
      const controller=new AbortController();
      phoneRequest=controller;
      const currentPhone=()=>visible()&&selection===route&&!controller.signal.aborted;
      const status=document.createElement('span');
      status.setAttribute('role','status');
      status.textContent=whatsappCopy.loading;
      const dismiss=button(whatsappCopy.close,()=>{
        controller.abort();
        phoneRequest=null;
        tools.replaceChildren();
        appendResponsible(route);const notice=relationshipNotice();if(notice)tools.append(notice);
      });
      tools.replaceChildren(status,dismiss);
      const query=new URLSearchParams({deal_id:id,message_id:messageId,
        expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
      try{
        const payload=await api('/api/platform/ai/dialogs/deal-phone-candidates?'+query,{signal:controller.signal});
        if(!currentPhone())return;
        const candidates=payload.result?.candidates||[];
        status.textContent=candidates.length?'':whatsappCopy.empty;
        const actions=candidates.map(candidate=>button(
          [whatsappCopy.attach,candidate.channel_name].filter(Boolean).join(' · '),async()=>{
            if(!currentPhone())return;
            for(const action of actions)action.disabled=true;
            dismiss.disabled=true;
            try{
              const result=await api('/api/platform/ai/dialogs/deal-link',{
                method:'POST',signal:controller.signal,body:JSON.stringify({
                  channel_id:candidate.channel_id,conversation_id:candidate.conversation_id,
                  lead_id:Number(candidate.lead_id),context_id:candidate.context_id,
                  deal_source:source,deal_id:String(id),suggested:false,phone_message_id:messageId,
                  expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id
                })
              });
              if(!currentPhone())return;
              if(!result.result?.link_id)throw Error(whatsappCopy.error);
              stopConversation();
              updateSelection(null);
              routes=null;
              void resolve(result.result.link_id);
            }catch(error){
              if(!currentPhone())return;
              status.textContent=whatsappCopy.error;
              for(const action of actions)action.disabled=false;
              dismiss.disabled=false;
            }
          }));
        tools.append(...actions);
      }catch(error){
        if(currentPhone())status.textContent=whatsappCopy.error;
      }
    }
    function renderSource(note=''){
      sourceControl.replaceChildren();
      sourceControl.hidden=!autoSettings||(!autoSettings.sources.length&&!autoSettings.unavailable);
      if(sourceControl.hidden)return;
      const label=document.createElement('label');
      label.textContent=sourceCopy.label+' ';
      const select=document.createElement('select'),status=document.createElement('span');
      status.setAttribute('role','status');
      const option=(value,text)=>{const item=document.createElement('option');item.value=value;item.textContent=text;select.append(item);};
      if(autoSettings.unavailable)option('unavailable',sourceCopy.unavailable);
      option('',sourceCopy.automatic);
      for(const candidate of autoSettings.sources){
        option(candidate.id,[candidate.name||'WhatsApp',candidate.phone_suffix?'…'+candidate.phone_suffix:''].filter(Boolean).join(' · '));
      }
      const before=autoSettings.unavailable?'unavailable':autoSettings.channel_id||'';
      select.value=before;
      select.disabled=autoSettings.locked||Boolean(sourceRequest);
      status.textContent=autoSettings.locked?sourceCopy.locked:note;
      label.append(select);sourceControl.append(label,status);
      select.onchange=async()=>{
        if(!visible()||sourceRequest||autoSettings.locked||select.value==='unavailable'){
          select.value=before;return;
        }
        if(phoneRequest){
          phoneRequest.abort();
          phoneRequest=null;
          tools.replaceChildren();
          appendResponsible(selection);const notice=relationshipNotice();if(notice)tools.append(notice);
        }
        autoLinkRequest?.abort();
        autoLinkRequest=null;
        const channel=select.value||null,controller=new AbortController();
        sourceRequest=controller;
        select.disabled=true;
        status.textContent=sourceCopy.pending;
        try{
          const {result}=await api('/api/platform/ai/dialogs/deal-link',{
            method:'POST',signal:controller.signal,body:JSON.stringify({deal_id:String(id),auto_source:true,
              channel_id:channel,expected_revision:autoSettings.revision,
              expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})
          });
          if(!visible()||controller.signal.aborted)return;
          autoSettings={...autoSettings,channel_id:result.channel_id,revision:result.revision,unavailable:false};
          sourceRequest=null;
          if(selection?.provider==='kommo'&&!routes.some(item=>item.deal_link_id)){
            const checking=renderSource(sourceCopy.pending);
            const linked=await attemptAutoLink(selection);
            if(visible()&&sourceControl.contains(checking)&&!linked)checking.textContent=channel?sourceCopy.notLinked:'';
          }else renderSource();
        }catch{
          if(visible()&&!controller.signal.aborted){
            select.value=before;
            status.textContent=sourceCopy.error;
          }
        }finally{
          if(sourceRequest===controller)sourceRequest=null;
          if(visible()&&sourceControl.contains(select))select.disabled=autoSettings.locked;
        }
      };
      return status;
    }
    async function attemptAutoLink(route){
      if(!visible()||selection!==route||phoneRequest||autoLinkRequest||sourceRequest)return false;
      const controller=new AbortController();
      autoLinkRequest=controller;
      const currentLink=()=>visible()&&selection===route&&!controller.signal.aborted;
      try{
        const payload=await api('/api/platform/ai/dialogs/deal-link',{
          method:'POST',signal:controller.signal,body:JSON.stringify({
            deal_id:String(id),auto_phone:true,
            expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id
          })
        });
        const linkId=payload.result?.link_id;
        if(!currentLink()||!linkId)return;
        const query=new URLSearchParams({source,deal_id:id,
          expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
        const refreshed=await api('/api/platform/ai/dialogs/for-deal?'+query,{signal:controller.signal});
        if(!currentLink())return;
        const next=refreshed.result?.dialogs||[];
        const linked=next.find(item=>item.deal_link_id===linkId);
        if(!linked)return;
        routes=mergeLegacy(next);
        renderChoices();
        autoSettings=refreshed.result?.auto_whatsapp||(autoSettings&&{...autoSettings,locked:true});
        renderSource();
        return true;
      }catch{
        // A failed or ambiguous automatic attempt leaves the chat and manual action available.
      }finally{
        if(autoLinkRequest===controller)autoLinkRequest=null;
      }
    }
    function choose(){
      stopConversation();
      updateSelection(null);
      message(c.choose);
      tools.firstElementChild.dataset.chooseDialogue='';
    }
    async function showLinked(route){
      const controller=new AbortController();
      historyRequest=controller;
      const currentHistory=()=>visible()&&selection===route&&!controller.signal.aborted;
      const transcript=document.createElement('div');
      transcript.className='operator-chat-history deal-linked-transcript';
      transcript.setAttribute('aria-label','WhatsApp');
      showHeader(route);
      const messages=[];
      let cursor=null,loading=false;
      async function load(before=null){
        if(loading)return;
        loading=true;
        const query=new URLSearchParams({source,deal_id:id,link_id:route.deal_link_id,
          expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
        if(before)query.set('before',before);
        const base=route.offline_composed_history?'/api/platform/ai/dialogs/new':'/api/platform/ai/dialogs/deal-history';
        if(route.offline_composed_history){
          query.delete('source');query.delete('link_id');query.set('deal_source','kommo');query.set('history','1');
          for(const key of ['channel_id','conversation_id','lead_id'])query.set(key,route[key]);
          if(route.deal_customer_history_key)query.set('deal_customer_history_key',route.deal_customer_history_key);
        }
        try{
          const reply=await api(base+'?'+query,{signal:controller.signal});
          if(!currentHistory())return;
          const page=reply.result;
          if(route.offline_composed_history?
              !page?.dialog?.offline_composed_history||routeKey(page.dialog)!==routeKey(route)||
                page.dialog.deal_customer_history_key!==route.deal_customer_history_key:
              page?.dialog?.deal_link_id!==route.deal_link_id)throw Error(c.error);
          if(routeKey(page.dialog)===routeKey(route)){
            const refreshed={...route,...page.dialog};
            const name=cleanName(page.dialog.customer_name);
            if(!name||sameName(name,cleanName(refreshed.channel_name)))refreshed.customer_name=route.customer_name;
            showHeader(refreshed);
          }
          cursor=page.next_before;
          const height=transcript.scrollHeight,top=transcript.scrollTop;
          messages.unshift(...(page.messages||[]));
          transcript.innerHTML=window.tenantOperator.messageMarkup(messages,route,{readOnly:true});
          if(!messages.length)transcript.textContent=linkedCopy.empty;
          if(!transcript.isConnected)body.append(transcript);
          window.tenantOperator.bindHistoryMessages(transcript,messages,currentHistory);
          document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
          transcript.scrollTop=before?top+transcript.scrollHeight-height:transcript.scrollHeight;
          tools.replaceChildren();
          const notice=relationshipNotice();if(notice)tools.append(notice);
          if(cursor||!route.offline_read_only){
            const earlier=cursor?button(linkedCopy.earlier,()=>load(cursor)):button(linkedCopy.full,()=>show(route,true));
            earlier.classList.add('deal-history-earlier');tools.append(earlier);
          }
          window.tenantOperator?.updateVisibleHistoryDay?.(transcript,tools);
        }catch(error){
          if(!currentHistory())return;
          if([401,403,404,409].includes(error.status)){
            stopConversation(false);
            updateSelection(null);
            routes=null;
            renderChoices();
            message(c.empty,resolve);
          }else message(c.error,()=>load(before));
        }finally{loading=false;}
      }
      message(c.loading);appendResponsible(route);
      await load();
    }
    async function readSavedKommo(signal,cursor='',key=''){
      const query=new URLSearchParams({lead_id:String(id),limit:'40',retained_archive:'1',
        expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
      if(cursor){query.set('cursor',cursor);query.set('archive_key',key);}
      const result=readDirectHistory?await readDirectHistory(signal,cursor,key):
        await api('/api/platform/crm/chat/history?'+query,{signal});
      if(result?.source!=='cache'||!Array.isArray(result.messages))throw Error(c.error);
      if(result.messages.length&&(!readDirectHistory||result.archive_key||result.archive_channel)&&
          (!/^[a-f0-9]{64}$/.test(result.archive_key||'')||
          typeof result.archive_channel!=='string'||!result.archive_channel.trim()||
          /^connect(?::|$)/i.test(result.archive_channel.trim())))throw Error(c.error);
      return result;
    }
    async function showSavedKommo(route){
      const controller=new AbortController();
      historyRequest=controller;
      const still=()=>visible()&&selection===route&&!controller.signal.aborted;
      const transcript=document.createElement('div');transcript.className='operator-chat-history deal-linked-transcript deal-archive-transcript';
      transcript.setAttribute('role','log');
      transcript.setAttribute('aria-label','Kommo');
      const seen=new Set();
      showHeader(route);
      async function page(cursor=''){
        try{
          const initial=!cursor&&route.firstPage;
          delete route.firstPage;
          const result=initial||await readSavedKommo(controller.signal,cursor,route.archiveKey);
          if(!still())return;
          if(!result.messages.length&&!seen.size){message(c.empty);return;}
          if(result.archive_key!==route.archiveKey||result.archive_channel!==route.archiveChannel){message(c.empty);return;}
          const fresh=document.createDocumentFragment();
          for(const m of result.messages){
            if((route.archiveChannel&&m?.channel!==route.archiveChannel)||!['incoming','outgoing'].includes(m?.direction)||
               !m.external_id||seen.has(String(m.external_id)))continue;
            seen.add(String(m.external_id));
            const row=document.createElement('article'),signature=document.createElement('span'),
              text=document.createElement('p'),footer=document.createElement('footer');
            row.className='deal-archive-bubble';row.dataset.direction=m.direction;
            const stamp=m.happened_at||m.created_at,when=new Date(stamp||''),lang=window.tenantI18n?.language||'az';
            const copy=({ru:{customer:'Клиент',employee:'Сотрудник',attachment:'Вложение'},
              az:{customer:'Müştəri',employee:'Əməkdaş',attachment:'Əlavə'},
              en:{customer:'Customer',employee:'Staff',attachment:'Attachment'}})[lang]||{customer:'Müştəri',employee:'Əməkdaş',attachment:'Əlavə'};
            signature.textContent=cleanName(m.author_name)||(m.direction==='incoming'?cleanName(route.customer_name)||copy.customer:copy.employee);
            footer.append(signature);
            if(Number.isFinite(+when)){
              row.dataset.messageAt=when.toISOString();
              row.dataset.day=[when.getFullYear(),when.getMonth()+1,when.getDate()].join('-');
              row.dataset.dayLabel=when.toLocaleDateString(lang,{day:'numeric',month:'long',year:'numeric'});
              const time=document.createElement('time');
              time.dateTime=when.toISOString();
              time.textContent=when.toLocaleTimeString(lang,{hour:'2-digit',minute:'2-digit'});
              footer.append(time);
            }
            text.textContent=m.body||(m.media_url?copy.attachment:'');
            row.append(text,footer);fresh.append(row);
          }
          const prev=transcript.scrollHeight,top=transcript.scrollTop;
          transcript.prepend(fresh);
          transcript.querySelectorAll('.deal-archive-day').forEach(node=>node.remove());
          let priorDay='';
          for(const row of transcript.querySelectorAll('.deal-archive-bubble')){
            if(row.dataset.day&&row.dataset.day!==priorDay){
              const day=document.createElement('div');
              day.className='deal-archive-day';day.textContent=row.dataset.dayLabel;row.before(day);
            }
            priorDay=row.dataset.day||priorDay;
          }
          if(!transcript.isConnected)body.replaceChildren(transcript);
          transcript.scrollTop=cursor?top+transcript.scrollHeight-prev:transcript.scrollHeight;
          tools.replaceChildren();
          const status=document.createElement('small');status.className='deal-archive-status';status.textContent=({ru:'Сохранённая история • только чтение',
            az:'Saxlanmış tarixçə • yalnız oxumaq',en:'Saved history • read only'}[window.tenantI18n?.language]||'Saved history');
          tools.append(status);
          if(typeof result.next_cursor==='string'&&result.next_cursor&&result.next_cursor!==cursor){
            const earlier=button(linkedCopy.earlier,()=>{earlier.disabled=true;void page(result.next_cursor);});
            earlier.classList.add('deal-history-earlier');tools.append(earlier);
          }
          if(!seen.size)transcript.textContent=c.empty;
          else if(transcript.firstChild?.nodeType===3)transcript.removeChild(transcript.firstChild);
          window.tenantOperator?.updateVisibleHistoryDay?.(transcript,tools);
        }catch(error){
          if(!still())return;
          if([401,403,404,409].includes(error.status)){ transcript.replaceChildren();message(c.empty); }
          else message(c.error,()=>page(cursor));
        }
      }
      message(c.loading);
      await page();
    }
    async function show(route,full=false,draft=""){
      if(!visible())return;
      if(openExternal&&['instagram','tiktok'].includes(route.provider)){
        stopConversation(false);
        showHeader(route);
        updateSelection(route);
        message('');
        const open=button(c.title,()=>openExternal(route));
        body.append(open);
        return;
      }
      if(!visible())return;
      stopConversation();
      updateSelection(route);
      if(route.savedKommo||route.cachedKommo){await showSavedKommo(route);return;}
      if(route.legacy){
        showHeader(route);tools.replaceChildren();
        body.append(chat);
        if(legacyMounted)chat.dispatchEvent(new CustomEvent('deal-chat-resume'));
        else{legacyMounted=true;openLegacyChat?.();}
        return;
      }
      if(route.offline_composed_history||route.deal_link_id&&(!full||route.offline_read_only)){void showLinked(route);return;}
      tools.replaceChildren();
      appendResponsible(route);const notice=relationshipNotice();if(notice)tools.append(notice);
      if(route.deal_link_id)tools.append(button(linkedCopy.scoped,()=>show(route)));
      const cached=snapshots.get(routeKey(route));
      conversation=window.tenantOperator?.mountConversation(body,cached?.dialog||route,{
        snapshot:cached,headerSource,
        onPhoneLookup:canFindWhatsApp&&route.provider==='kommo'?messageId=>findWhatsApp(route,messageId):null,
        onAccessLost:error=>{
          snapshots.delete(routeKey(route));
          stopConversation(false);
          routes=null;
          updateSelection(null);
          renderChoices();
          if(visible())message(error.status===409?c.error:c.empty,resolve);
        }
      });
      if(!conversation){stopConversation(false);message(c.empty);return;}
      const opening=conversation;
      const opened=await opening.open();
      if(opened&&visible()&&conversation===opening&&draft){
        const input=body.querySelector('#chatText');
        if(input&&!input.disabled&&!input.readOnly&&!input.value.trim()){
          input.value=draft;input.dispatchEvent(new Event('input',{bubbles:true}));return true;
        }
      }
      if(!opened&&visible()&&conversation===opening){
        tools.append(button(c.retry,()=>{stopConversation(false);void show(route,full);}));
      }else if(opened&&conversation===opening&&route.provider==='kommo'
          &&canFindWhatsApp&&!routes.some(item=>item.deal_link_id)){
        void attemptAutoLink(route);
      }
    }
    async function openComposed(route,draft=''){
      if(!visible()||route?.provider!=='connect'||!route.channel_id||!route.conversation_id||!route.lead_id)return false;
      const key=routeKey(route);
      const existing=routes?.find(item=>routeKey(item)===key);
      const exact=existing||{...route,relation:'direct'};
      if(!existing){routes=[...(routes||[]),exact];renderChoices();}
      return await show(exact,true,draft)===true;
    }
    async function resolve(preferredLink=null){
      if(!visible()||request)return;
      const mayList=!!member&&window.tenantOperator?.hasRight?.('dialogs');
      if(!mayList&&(!verifyDirect||!member)){
        if(legacy&&!verifyDirect){routes=[legacy];renderChoices();void show(legacy);}else message(c.empty);
        return;
      }
      const controller=new AbortController();
      request=controller;
      verifiedDirect=null;
      relationshipError=false;
      if(source==='kommo')offlineReadOnly=true;
      routes=null;
      renderChoices();
      message(c.loading);
      const query=new URLSearchParams({source,deal_id:id,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
      const timeout=setTimeout(()=>{
        if(request!==controller)return;
        controller.abort();
        request=null;
        if(visible())message(c.error,resolve);
      },10000);
      try{
        const [linked,archive]=await Promise.allSettled([
          mayList?(loadRelated?loadRelated(controller.signal).then(result=>({result})):api('/api/platform/ai/dialogs/for-deal?'+query,{signal:controller.signal})):Promise.resolve(null),
          verifyDirect?readSavedKommo(controller.signal):Promise.resolve(null)
        ]);
        if(!visible()||controller.signal.aborted)return;
        const related=linked.status==='fulfilled'?linked.value?.result:null;
        const hint=archive.status==='fulfilled'?archive.value:null;
        // A generic dialogs 403 does not override independent deal-read access.
        // Never fall back past a stale or invalid authenticated context.
        const authLost=linked.status==='rejected'&&[401,409].includes(linked.reason?.status);
        if(!authLost&&hint?.messages?.length){
          verifiedDirect={...legacy,cachedKommo:!!readDirectHistory,archiveChannel:hint.archive_channel,archiveKey:hint.archive_key,firstPage:hint};
        }
        const phone=related?.compose_phone;
        composePhone=typeof phone==='string'&&/^\+[1-9]\d{5,14}$/.test(phone)?phone:'';
        offlineReadOnly=legacy?.savedKommo===true||related?.offline_read_only===true;
        nextRelatedPage=related?.next_page||null;
        routes=offlineReadOnly&&!verifiedDirect?(related?.dialogs||[]):mergeLegacy(related?.dialogs||[]);
        renderChoices();
        relationshipError=!!Object.keys(related?.source_errors||{}).length;
        canFindWhatsApp=!loadRelated&&related?.can_find_whatsapp===true;
        autoSettings=related?.auto_whatsapp;
        renderSource();
        const selected=(typeof preferredLink==='string'&&routes.find(route=>route.deal_link_id===preferredLink))||
          routes.find(item=>item.provider==='kommo'&&String(item.lead_id)===String(id))||routes[0];
        if(selected){
          if(verifiedDirect&&selected!==verifiedDirect)delete verifiedDirect.firstPage;
          void show(selected);
        }else if(relationshipError||[linked,archive].some(result=>result.status==='rejected'&&
                 ![401,403,404,409].includes(result.reason?.status)))message(c.error,resolve);
        else message(c.empty);
      }catch{
        if(visible()&&!controller.signal.aborted)message(c.error,resolve);
      }finally{
        clearTimeout(timeout);
        if(request===controller)request=null;
      }
    }
    function hide(){
      relatedPageRequest?.abort();
      relatedPageRequest=null;
      active=false;
      if(sourceRequest){
        sourceRequest.abort();sourceRequest=null;routes=null;updateSelection(null);renderChoices();
      }
      request?.abort();
      request=null;
      stopConversation();
    }
    function dispose(){
      if(disposed)return;
      disposed=true;
      hide();
      snapshots.clear();
      observer.disconnect();
      panel.removeEventListener('deal-pane-changed',changePane);modal.removeEventListener('deal-dialogues-refresh',refreshRelations);
    }
    function changePane(event){
      if(event.detail.selected==='dialog'){
        active=true;
        if(relationshipError)void resolve();
        else if(selection)void show(selection);
        else if(routes?.length)choose();
        else void resolve();
      }else{
        if(active)hide();

      }
    }
    function refreshRelations(){
      if(!current()||disposed)return;
      request?.abort();request=null;stopConversation(false);snapshots.clear();composePhone="";
      routes=null;updateSelection(null);renderChoices();
      if(visible())void resolve();
    }
    modal.addEventListener('deal-dialogues-refresh',refreshRelations);
    const observer=new MutationObserver(()=>{if(!panel.isConnected||!current()&&modal.dataset.dealTaskCover!=='true')dispose();});
    observer.observe(modal,{attributes:true,attributeFilter:['class','data-revision','data-type'],subtree:true,childList:true});
    panel.addEventListener('deal-pane-changed',changePane);
    if(!loadRelated)document.dispatchEvent(new CustomEvent('tenant-deal-support-route',{detail:{host:modal,picker:selectDialog,current}}));
    if(!panel.hidden){active=true;void resolve();}
    return {dispose};
  }
  const archiveStyle=document.createElement('style');
  archiveStyle.textContent=`
    .deal-linked-dialog-body .deal-archive-transcript{
      box-sizing:border-box;display:block;padding:12px 16px;
      background-color:color-mix(in srgb,#6a98bf 13%,var(--card,#fff));
      background-image:radial-gradient(circle at 2px 2px,color-mix(in srgb,#6a98bf 24%,transparent) 1px,transparent 1.2px);
      background-size:20px 20px;
    }
    .deal-archive-transcript .deal-archive-bubble{
      box-sizing:border-box;width:max-content;max-width:min(82%,580px);min-width:106px;
      margin:5px 0;padding:7px 11px 6px;border:1px solid color-mix(in srgb,#7d9fbe 30%,var(--line,#dae1e7));
      border-radius:12px 12px 12px 4px;background:var(--card,#fff);color:var(--ink,#182738);
    }
    .deal-archive-transcript .deal-archive-bubble[data-direction=outgoing]{
      margin-inline-start:auto;border-radius:12px 12px 4px 12px;
      background:color-mix(in srgb,#448de5 19%,var(--card,#fff));
    }
    .deal-archive-bubble p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.4}
    .deal-archive-bubble footer{
      display:flex;justify-content:space-between;align-items:baseline;gap:4px 10px;
      margin-top:3px;padding:0;border:0;background:transparent;color:var(--muted,#526475);font-size:11px;line-height:1.3;
    }
    .deal-archive-bubble footer span{min-width:0;overflow-wrap:anywhere}
    .deal-archive-bubble footer time{flex:none;font-variant-numeric:tabular-nums}
    .deal-archive-day{
      display:block;width:fit-content;max-width:100%;margin:12px auto 8px;padding:3px 9px;
      border:1px solid var(--line,#dae1e7);border-radius:14px;background:var(--card,#fff);
      color:var(--muted,#526475);font-size:11px;text-align:center;
    }
    .deal-archive-day:first-child{margin-top:0}
    .deal-linked-dialog-tools:has(>.deal-archive-status){padding:5px 12px;gap:3px 12px}
    .deal-archive-status{color:var(--muted,#526475);font-size:11px}
    @media(max-width:700px){
      .deal-linked-dialog-body .deal-archive-transcript{padding:8px 10px}
      .deal-archive-transcript .deal-archive-bubble{max-width:88%}
    }
  `;
  document.head.append(archiveStyle);
  window.tenantDealDialogue={mount};
})();
