/* Instagram supplies source evidence to the shared CRM document and creation forms. */
(()=>{
  'use strict';
  const c=(ru,az,en)=>({ru,az,en}[window.tenantI18n?.language]||az);
  const el=(tag,text='')=>{const node=document.createElement(tag);node.textContent=text;return node;};
  const button=(text,fn)=>{const node=el('button',text);node.type='button';node.className='outline';node.onclick=fn;return node;};
  const input=(container,label,value='')=>{
    const wrap=el('label',label),field=el('input');field.value=value;wrap.append(field);container.append(wrap);return field;
  };
  const failed=()=>c('Не удалось выполнить действие. Обновите данные и проверьте доступ.',
    'Əməliyyat alınmadı. Məlumatları yeniləyin və icazəni yoxlayın.','Action unavailable. Refresh and check access.');
  const kinds=()=>({contact:c('Контакт','Əlaqə','Contact'),company:c('Компания','Şirkət','Company'),deal:c('Сделка','Sövdələşmə','Deal')});
  const memberNow=()=>window.tenantProfileSnapshot?.member||window.tenantOperator?.member;
  async function openChannel(route,member,navigation={}){
    const select=document.getElementById('operatorChannel'),target=route.provider+':'+route.channel_id;
    if(select?.value&&select.value!==target){
      if(![...select.options].some(option=>option.value===target))return false;
      select.value=target;select.dispatchEvent(new Event('change',{bubbles:true}));
    }
    await window.tenantOperator?.refresh?.();
    const current=memberNow();
    if(!current||member.tenant_id!==current.tenant_id||String(member.telegram_id)!==String(current.telegram_id)
        ||navigation.entry&&history.state?.operatorDocumentNavigation!==navigation.entry)return false;
    if(navigation.entry)return await window.tenantOperator?.openDialog({...route,nativeInstagram:true},false,'',{replaceHistoryEntry:true})===true;
    const adapter=route.provider==='instagram'?window.tenantInstagramDialogs:null;
    return !!await adapter?.openRoute(route);
  }
  async function pendingRequest(key,fields){
    const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(fields)));
    const digest=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
    const prior=JSON.parse(sessionStorage.getItem(key)||'null');
    if(prior&&prior.digest!==digest)throw Error('pending_request');
    if(prior)return prior.id;
    const id=crypto.randomUUID();sessionStorage.setItem(key,JSON.stringify({id,digest}));return id;
  }
  function mount({host,route,member,row,isCurrent,signal,scrollToMessage}){
    const identity={provider:'instagram',channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:0};
    const controls=el('section'),phoneHost=el('section'),records=el('section'),notice=el('p');
    notice.setAttribute('role','status');host.replaceChildren(phoneHost,controls,records,notice);
    const active=()=>!signal?.aborted&&isCurrent()&&records.isConnected;
    let epoch=0,phone,revision,refreshDocs,companyPicker;
    async function run(trigger,operation){
      if(!active()||trigger.disabled)return;
      trigger.disabled=true;notice.textContent='';
      try{await operation();}
      catch{if(active())notice.textContent=failed();}
      finally{if(active()&&trigger.isConnected)trigger.disabled=false;}
    }
    const action=(title,callback)=>button(title,e=>void run(e.currentTarget,callback));
    function drawPhone(data,request,canManage){
      phone=data.phone;phoneHost.replaceChildren(el('h3',c('Телефон','Telefon','Phone')));
      const origin=phone.origin==='staff'?c('Указан сотрудником','Əməkdaş daxil edib','Entered by staff'):
        c('Из переписки','Yazışmadan','From the conversation');
      const showMessage=id=>action(c('Исходное сообщение','Mənbə mesaj','Source message'),async()=>{
        if(!await scrollToMessage?.(id))throw Error('unavailable');
      });
      if(phone.phone){
        phoneHost.append(el('strong',phone.phone),el('small',origin),action(c('Копировать','Kopyala','Copy'),async()=>{
          await navigator.clipboard.writeText(phone.phone);
        }));
        if(phone.source_message)phoneHost.append(showMessage(phone.source_message));
      }
      async function save(number,message){
        const result=await request({action:'set_phone',expected_route_revision:revision,
          fields:{previous_revision:phone.revision,phone:number,...(message?{source_message:message}:{})}});
        if(active()&&result.route_revision===revision)drawPhone(result,request,canManage);
      }
      if(canManage){
        const field=input(phoneHost,c('Номер телефона','Telefon nömrəsi','Phone number'),phone.phone);
        field.type='tel';field.maxLength=35;
        phoneHost.append(action(c('Сохранить номер','Nömrəni saxla','Save phone'),()=>save(field.value.trim())));
      }
      for(const other of data.candidates||[]){
        if(other.phone===phone.phone)continue;
        const section=el('div');section.append(el('span',other.phone),showMessage(other.message_id));
        if(canManage)section.append(action(c('Использовать номер','Nömrəni seç','Use number'),()=>save(other.phone,other.message_id)));
        phoneHost.append(section);
      }
    }
    function showManagement(data,request,reload){
      companyPicker=null;controls.replaceChildren();
      if(!data.can_manage)return;
      if(data.suggested_deals?.length){
        controls.append(el('h3',c('Сделки клиента','Müştərinin sövdələşmələri','Customer deals')));
        for(const deal of data.suggested_deals){
          controls.append(action(deal.label+' · #'+deal.id.slice(-8),async()=>{
            await request({action:'link',kind:'deal',id:deal.id,expected_route_revision:revision});
            if(active())reload();
          }));
        }
      }
      const choose=el('select'),options=kinds();
      choose.setAttribute('aria-label',c('Тип записи','Qeyd növü','Record type'));
      for(const [kind,label] of Object.entries(options)){const option=el('option',label);option.value=kind;choose.append(option);}
      controls.append(el('h3',c('Связать запись','Qeydi əlaqələndir','Link a record')),choose);
      const query=input(controls,c('Имя, название или телефон','Ad və ya telefon','Name, title or phone'));
      query.maxLength=100;
      const matches=el('section'),createBox=el('section');let searchEpoch=0;
      const search=action(c('Найти','Axtar','Search'),async()=>{
        const searchId=++searchEpoch,kind=choose.value;
        matches.replaceChildren();
        const res=await request({action:'search',kind,fields:{query:query.value.trim()},expected_route_revision:revision});
        if(!active()||!matches.isConnected||searchId!==searchEpoch||res.route_revision!==revision)return;
        if(!res.items.length)matches.append(el('small',c('Совпадений нет','Uyğun qeyd tapılmadı','No matches')));
        for(const item of res.items){
          matches.append(action(item.label+' · #'+item.id.slice(-8),async()=>{
            await request({action:'link',kind,id:item.id,expected_route_revision:revision});if(active())reload();
          }));
        }
      });
      controls.append(search,matches,createBox);
      function changeKind(){
        searchEpoch++;matches.replaceChildren();createBox.replaceChildren();
        const kind=choose.value;
        if(!['contact','company'].includes(kind)||!data.create_kinds?.includes(kind))return;
        const form=el('details'),summary=el('summary',c('Создать и привязать','Yarat və əlaqələndir','Create and link'));
        form.append(summary);
        const name=input(form,c('Имя или название','Ad','Name'));name.maxLength=180;
        const phoneCheck=el('input');phoneCheck.type='checkbox';
        const offeredPhone=phone?.phone;
        if(kind==='contact'&&offeredPhone){
          const label=el('label',offeredPhone);label.prepend(phoneCheck);form.append(label);
        }
        form.append(action(c('Создать','Yarat','Create'),async()=>{
          if(!name.value.trim()){name.focus();return;}
          const fields={name:name.value.trim()};
          if(kind==='contact'&&phoneCheck.checked&&offeredPhone)fields.dialog_phone=offeredPhone;
          const key=JSON.stringify(['external-document',member.tenant_id,member.telegram_id,identity,revision,kind]);
          const id=await pendingRequest(key,fields);
          let result;
          try{result=await request({action:'create',kind,fields,request_id:id,expected_route_revision:revision});}
          catch(error){if(/^(400|403|404|409|422)$/.test(error.message))sessionStorage.removeItem(key);throw error;}
          if(result.kind!==kind||!result.id)throw Error('unconfirmed');
          sessionStorage.removeItem(key);if(active())reload();
        }));
        createBox.append(form);
      }
      choose.onchange=changeKind;query.oninput=()=>{searchEpoch++;matches.replaceChildren();};changeKind();
      companyPicker=()=>{choose.value='company';changeKind();query.focus({preventScroll:true});};
    }
    function ready(data,request,reload){
      const ticket=++epoch;revision=data.route_revision;refreshDocs=reload;
      controls.replaceChildren();phoneHost.replaceChildren();
      void request({action:'phone',expected_route_revision:revision}).then(info=>{
        if(active()&&epoch===ticket&&info.route_revision===revision){
          drawPhone(info,request,data.can_manage);showManagement(data,request,reload);
        }
      }).catch(()=>{if(active()&&epoch===ticket){phoneHost.textContent=failed();showManagement(data,request,reload);}});
    }
    function chooseCompany(restore, label){
      if(!active()||!companyPicker)return null;
      const back=button(label,restore);back.dataset.manualCaseCompanyBack='';host.insertBefore(back,controls);
      companyPicker();return ()=>back.remove();
    }
    const binding=window.tenantDialogCrm.mountDocuments({host:records,route:identity,expectedRevision:route.source_revision,member,isCurrent:active,title:row.title,chooseCompany,
      onReady:ready,onTask:rev=>window.tenantTaskFlow?.createFromDialog(active,
        {kind:'dialog',provider:'instagram',channel_id:identity.channel_id,conversation_id:identity.conversation_id,source_revision:rev},
        ()=>{if(active())refreshDocs?.();}),
      onEntry:(section,item,data,request,reload)=>{
        if(item.kind==='contact'){
          const channels=el('div');
          section.append(action(c('Диалоги контакта','Əlaqənin dialoqları','Contact conversations'),async()=>{
            const result=await request({action:'related_channels',kind:'contact',id:item.id,expected_route_revision:data.route_revision});
            if(!active()||!channels.isConnected||result.route_revision!==data.route_revision)return;
            channels.replaceChildren();
            if(!result.routes.length)channels.append(el('small',c('Нет доступных диалогов','Mövcud dialoq yoxdur','No available conversations')));
            for(const other of result.routes){
              const label={connect:'WhatsApp',kommo:'Kommo',tiktok:'TikTok'}[other.provider];
              if(!label)continue;
              channels.append(action(label+' · '+other.conversation_id,async()=>{
                if(other.provider==='tiktok'){
                  if(!await openChannel(other,member))throw Error('unavailable');
                }else await window.tenantOperator.openDialog(other);
              }));
            }
          }),channels);
        }
        if(data.can_manage&&['company','contact','deal'].includes(item.kind)){
          section.append(action(c('Снять связь','Əlaqəni sil','Unlink')+' · '+(item.title||item.name||item.display_name),async()=>{
            await request({action:'unlink',kind:item.kind,id:item.id,expected_route_revision:data.route_revision});
            if(active())reload();
          }));
        }
      }});
    signal?.addEventListener('abort',()=>binding.abort(),{once:true});return binding;
  }
  async function origins(host,kind,id,isCurrent,onOpen){
    const member=memberNow();
    if(!member?.tenant_id||!member?.telegram_id||!host||!window.tenantProfileSnapshot?.capabilities?.instagram_inbox)return;
    const marker=el('span');host.append(marker);
    const valid=()=>marker.isConnected&&isCurrent()&&member.tenant_id===memberNow()?.tenant_id&&String(member.telegram_id)===String(memberNow()?.telegram_id);
    try{
      const response=await fetch('/api/platform/dialog-documents',{method:'POST',credentials:'same-origin',cache:'no-store',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'instagram_origins',kind,id,
          expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})});
      if(!response.ok||!valid())return;
      const result=await response.json();if(!valid())return;
      for(const route of result.result?.routes||[]){
        const open=button(c('Диалог Instagram','Instagram dialoqu','Instagram conversation'),async()=>{
          if(!valid())return;
          if(['deal','company'].includes(kind)&&/^[0-9a-f-]{36}$/i.test(id)){
            history.replaceState({...history.state,taskOrigin:{type:kind,id,tenant:member.tenant_id,actor:String(member.telegram_id)}},'');
          }
          if(!window.tenantAppNavigate?.('dialogs',true))return;
          if(kind!=='ticket')onOpen?.();
          const entry=crypto.randomUUID();history.replaceState({...history.state,operatorDocumentNavigation:entry},'');
          if(!await openChannel(route,member,{entry})&&history.state?.operatorDocumentNavigation===entry){
            const notice=document.getElementById('operatorNotice');if(notice)notice.textContent=failed();
          }
        });marker.append(open);
      }
    }catch{/* Optional links do not prevent a native card from opening. */}
  }
  window.tenantInstagramCrm={mount,origins,openChannel};
})();
