/* Lazy CRM relationships inside the existing operator company side panel. */
(()=>{
  'use strict';
  const copy={
    ru:{company:'Компания',crm:'CRM',deals:'Сделки',tasks:'Задачи',contacts:'Контакты',dialogs:'Диалоги компании',
      loading:'Загружаем связанные записи…',retry:'Повторить',error:'Не удалось загрузить связанные записи.',empty:'Записей нет.',actionError:'Не удалось открыть форму. Проверьте доступ и повторите.',
      link:'Привязка',phone:'Контакт клиента',phoneHint:'Введите полный номер с кодом страны.',find:'Найти контакт',
      create:'Создать контакт и привязать',name:'Имя контакта',choose:'Выбрать контакт',companyChoice:'Связать контакт с компанией',companySelected:'Компания выбрана для контакта.',noBinding:'Привяжите контакт или компанию, чтобы увидеть связанные записи.',
      direct:'Связано напрямую',contact:'По контакту',companyRelation:'По компании',companyConflict:'Номер связан с несколькими компаниями. Выберите существующий контакт для проверки связи.',
      contactConflict:'По номеру найдено несколько контактов. Выберите правильный контакт.',source:'Источник',stage:'Этап',owner:'Ответственный',status:'Статус',due:'Срок',channel:'Канал',
      saveError:'Не удалось сохранить привязку. Проверьте права и связь компании.',saved:'Контакт привязан.',denied:'Источник не ответил или доступ ограничен.'},
    az:{company:'Şirkət',crm:'CRM',deals:'Sövdələşmələr',tasks:'Tapşırıqlar',contacts:'Əlaqələr',dialogs:'Şirkət dialoqları',
      loading:'Əlaqəli qeydlər yüklənir…',retry:'Yenidən yoxla',error:'Əlaqəli qeydləri yükləmək olmadı.',empty:'Qeyd yoxdur.',actionError:'Formanı açmaq olmadı. Girişi yoxlayıb yenidən cəhd edin.',
      link:'Bağlantı',phone:'Müştərinin əlaqəsi',phoneHint:'Ölkə kodu ilə tam nömrəni daxil edin.',find:'Əlaqə axtar',
      create:'Əlaqə yarat və bağla',name:'Əlaqənin adı',choose:'Əlaqəni seç',companyChoice:'Əlaqəni şirkətlə bağla',companySelected:'Şirkət əlaqə üçün seçildi.',noBinding:'Əlaqəli qeydləri görmək üçün əlaqəni və ya şirkəti bağlayın.',
      direct:'Birbaşa bağlıdır',contact:'Əlaqəyə görə',companyRelation:'Şirkətə görə',companyConflict:'Nömrə bir neçə şirkətlə bağlıdır. Əlaqəni yoxlamaq üçün mövcud şəxsi seçin.',
      contactConflict:'Nömrə üzrə bir neçə əlaqə tapıldı. Doğru əlaqəni seçin.',source:'Mənbə',stage:'Mərhələ',owner:'Məsul şəxs',status:'Status',due:'Son tarix',channel:'Kanal',
      saveError:'Bağlantını saxlamaq olmadı. İcazələri və şirkət əlaqəsini yoxlayın.',saved:'Əlaqə bağlandı.',denied:'Mənbə cavab vermədi və ya giriş məhduddur.'},
    en:{company:'Company',crm:'CRM',deals:'Deals',tasks:'Tasks',contacts:'Contacts',dialogs:'Company conversations',
      loading:'Loading related records…',retry:'Retry',error:'Could not load related records.',empty:'No records found.',actionError:'Could not open the form. Check access and try again.',
      link:'Relationship',phone:'Customer contact',phoneHint:'Enter the full number with country code.',find:'Find contact',
      create:'Create and link contact',name:'Contact name',choose:'Choose contact',companyChoice:'Link contact to company',companySelected:'Company selected for this contact.',noBinding:'Link a contact or company to see related records.',
      direct:'Directly linked',contact:'By contact',companyRelation:'By company',companyConflict:'This number maps to multiple companies. Choose an existing contact to review the link.',
      contactConflict:'Several contacts match this number. Choose the correct contact.',source:'Source',stage:'Stage',owner:'Responsible',status:'Status',due:'Due',channel:'Channel',
      saveError:'Could not save the link. Check permissions and the company relationship.',saved:'Contact linked.',denied:'The source did not respond or access is restricted.'}
  };
  const sourceLabel=value=>!value||String(value).toLowerCase()==='beintaskbot'?'BeinOne':String(value);
  const lang=()=>window.tenantI18n?.language||'az';
  const text=key=>(copy[lang()]||copy.az)[key]||key;
  const node=(tag,value)=>{const el=document.createElement(tag);if(value!=null)el.textContent=value;return el;};
  const button=(value,fn)=>{const el=node('button',value);el.type='button';el.onclick=fn;return el;};
  let active=null;
  function routeFields(route){return {provider:String(route.provider),lead_id:String(route.lead_id),channel_id:String(route.channel_id),conversation_id:String(route.conversation_id)};}
  function current(s){return active===s&&!s.disposed&&s.host?.isConnected&&s.isCurrent();}
  function safePhone(value){return typeof value==='string'&&/^\+?[0-9 ().-]{7,40}$/.test(value.trim());}
  function exactRouteSearch(s,phone){
    const query=new URLSearchParams({...routeFields(s.route),expected_tenant_id:String(s.member.tenant_id),expected_user_id:String(s.member.telegram_id),lookup_phone:phone});
    return s.api('dialogs/crm-relations?'+query);
  }
  function openDeal(s,deal){
    if(!current(s))return;
    if(deal.source==='Kommo')window.tenantContactsBridge?.openLegacyDeal?.(Number(deal.id));
    else window.tenantContactsBridge?.openEntity?.('deal',deal.id);
  }
  function openContact(s,contact){
    if(current(s))void window.tenantContactsDirectory?.openNative(contact.id,{push:false,isCurrent:s.actionCurrent});
  }
  function openTask(s,task){
    if(!current(s))return;
    if(task.linked_ref)void window.tenantTaskFlow?.openLinkedTask(task.id,task.linked_ref);
    else window.tenantContactsBridge?.openEntity?.('task',task.id);
  }
  function openConversation(s,dialog){
    if(!current(s))return;
    const route={provider:dialog.provider,lead_id:dialog.lead_id,
      channel_id:dialog.channel_id,conversation_id:dialog.conversation_id};
    if(s.onOpenConversation)s.onOpenConversation(route);
    else window.tenantOperator?.openDialog?.(route);
  }
  function contactSection(s,data){
    const section=node('section'),heading=node('h3',text('contacts'));section.append(heading);
    const contacts=data.contacts||[];
    for(const contact of contacts){
      const item=button('',()=>openContact(s,contact));item.className='operator-dialog-crm-card operator-dialog-crm-open';
      const head=node('div');head.className='operator-dialog-crm-card-head';head.append(node('strong',contact.display_name||'—'));
      if(contact.phone)head.append(node('span',contact.phone));item.append(head);
      item.append(node('small',text('source')+': '+sourceLabel(contact.source)));
      if(contact.company_name)item.append(node('small',text('company')+': '+contact.company_name));
      if(data.contact_binding&&contact.selected)item.append(node('small',text('link')));
      section.append(item);
    }
    if(data.contact_error)section.append(node('p',data.contact_error));
    if(data.contact_can_edit&&!data.contact_binding){
      const companyCandidates=data.company_candidates||[];
      if(companyCandidates.length){
        const choices=node('div');choices.className='operator-dialog-crm-company-choices';
        choices.append(node('small',text('companyChoice')));
        for(const company of companyCandidates){
          const choice=button(company.name,()=>{s.selectedCompanyId=company.id;for(const item of choices.querySelectorAll('button'))item.setAttribute('aria-pressed',String(item===choice));const note=s.host.querySelector('[data-crm-contact-form] [role=status]');if(note)note.textContent=text('companySelected');});
          choice.setAttribute('aria-pressed',String(s.selectedCompanyId===company.id));choices.append(choice);
        }
        section.append(choices);
      }
      const form=node('form');form.className='operator-dialog-crm-contact-form';
      const phone=node('input');phone.type='tel';phone.autocomplete='tel';phone.value=data.phone||'';phone.placeholder=text('phoneHint');phone.setAttribute('aria-label',text('phone'));
      const find=button(text('find'),async()=>{
        if(!safePhone(phone.value)){status.textContent=text('phoneHint');return;}
        status.textContent=text('loading');find.disabled=true;
        try{const next=await exactRouteSearch(s,phone.value.trim());if(!current(s))return;
          s.selectedCompanyId='';s.data=next;status.textContent='';render(s);
          if(!next.matching_contacts?.length){const name=node('input');name.maxLength=180;name.placeholder=text('name');name.setAttribute('aria-label',text('name'));name.dataset.newContactName='';const create=button(text('create'),()=>save(s,{phone:phone.value.trim(),name:name.value,...(s.selectedCompanyId?{company_id:s.selectedCompanyId}:{})}));
            const target=s.host.querySelector('[data-crm-contact-actions]');target?.replaceChildren(name,create);}
        }catch{if(current(s))status.textContent=text('error');}finally{if(current(s))find.disabled=false;}
      });
      const status=node('p');status.setAttribute('role','status');const actions=node('div');actions.dataset.crmContactActions='';
      form.dataset.crmContactForm='';form.append(node('label',text('phone')),phone,find,status,actions);form.onsubmit=event=>event.preventDefault();section.append(form);
      if(data.contact_conflict)section.append(node('p',text('contactConflict')));
      if(data.company_conflict)section.append(node('p',text('companyConflict')));
      for(const contact of data.matching_contacts||[]){
        const choose=button(text('choose')+': '+contact.display_name,()=>save(s,{phone:contact.phone,contact_id:contact.id,...(s.selectedCompanyId?{company_id:s.selectedCompanyId}:{})}));
        choose.className='operator-dialog-crm-contact-choice';section.append(choose);
      }
    }
    return section;
  }
  async function save(s,fields){
    const status=s.host.querySelector('[data-crm-contact-form] [role=status]');
    const data={...routeFields(s.route),...fields};
    try{await s.api('dialogs/crm-contact','POST',data);if(!current(s))return;status&&(status.textContent=text('saved'));await load(s,true);}
    catch(error){if(current(s)&&status)status.textContent=error.message||text('saveError');}
  }
  function listSection(s,key,records,render,empty=true){
    const section=node('section');section.append(node('h3',text(key)));
    for(const {action,group} of s.actions)if(action.section===key)section.append(group);
    for(const item of records||[])section.append(render(item));
    if(empty&&!(records||[]).length)section.append(node('p',text('empty')));
    return section;
  }
  function syncActions(s){
    for(const {control,action,group} of s.actions){
      control.hidden=!action.allowed();
      if(action.section)group.hidden=control.hidden;
    }
    s.toolbar.hidden=s.actions.every(({control,action})=>action.section||control.hidden);
  }
  function render(s){
    if(!current(s))return;
    const data=s.data||{},results=s.results;results.replaceChildren();
    if(data.source_errors&&Object.keys(data.source_errors).length){
      const errors=node('div');errors.className='operator-dialog-crm-errors';errors.setAttribute('role','status');
      for(const [source,message] of Object.entries(data.source_errors))errors.append(node('p',sourceLabel(source)+': '+String(message).replace(/\bBeintaskbot\b/gi,'BeinOne')));results.append(errors);
    }
    if(data.company_conflict)results.append(node('p',text('companyConflict')));
    results.append(contactSection(s,data));
    results.append(listSection(s,'deals',data.deals,(deal)=>{
      const item=button('',()=>openDeal(s,deal));item.className='operator-dialog-crm-card operator-dialog-crm-open';
      const title=node('strong',deal.title||'—');item.append(title);
      item.append(node('small',[(deal.stage||deal.stage_name)?text('stage')+': '+(deal.stage||deal.stage_name):'',deal.responsible_name||deal.responsible?text('owner')+': '+(deal.responsible_name||deal.responsible):'',sourceLabel(deal.source),text(deal.relation==='company'?'companyRelation':'contact')].filter(Boolean).join(' · ')));
      return item;
    }));
    results.append(listSection(s,'tasks',data.tasks,(task)=>{
      const item=button('',()=>openTask(s,task));item.className='operator-dialog-crm-card operator-dialog-crm-open';item.append(node('strong',task.title||task.text||'—'));
      const due=task.due_at?new Date(task.due_at).toLocaleString():'';
      item.append(node('small',[text('status')+': '+(task.status||''),due?text('due')+': '+due:'',task.responsible_name?text('owner')+': '+task.responsible_name:'',sourceLabel(task.source)].filter(Boolean).join(' · ')));
      return item;
    }));
    if(data.dialogs?.length)results.append(listSection(s,'dialogs',data.dialogs,(dialog)=>{
      const item=button('',()=>openConversation(s,dialog));item.className='operator-dialog-crm-card operator-dialog-crm-open';
      item.append(node('strong',dialog.customer_name||dialog.conversation_id));
      const relation=dialog.relation==='contact'?text('contact'):dialog.relation==='direct'?text('direct'):text('companyRelation');
      item.append(node('small',[text('channel')+': '+(dialog.channel_name||dialog.provider),dialog.customer_phone||'',dialog.assignee_name?text('owner')+': '+dialog.assignee_name:'',relation].filter(Boolean).join(' · ')));return item;
    },false));
    if(!data.contacts?.length&&!data.deals?.length&&!data.tasks?.length&&!data.dialogs?.length&&!data.phone&&!data.company?.id)
      results.append(node('p',text('noBinding')));
    syncActions(s);
  }
  async function load(s,retry=false){
    if(!current(s))return;
    if(s.loading){if(retry)s.reloadPending=true;return;}
    if(s.loaded&&!retry){render(s);return;}
    s.loading=true;s.results.replaceChildren(node('p',text('loading')));
    const query=new URLSearchParams({...routeFields(s.route),expected_tenant_id:String(s.member.tenant_id),expected_user_id:String(s.member.telegram_id)});
    try{
      const ref={kind:'dialog',...routeFields(s.route)};
      const [records,direct]=await Promise.all([
        s.api('dialogs/crm-relations?'+query),
        window.tenantTaskFlow?.readLinkedTasks?.(ref)?.catch(()=>null)
      ]);
      if(!current(s))return;
      const tasks=new Map((records?.tasks||[]).map(task=>[task.id,task]));
      for(const task of direct?.tasks||[])tasks.set(task.id,{...task,linked_ref:ref});
      s.data={...records,tasks:[...tasks.values()]};s.loaded=true;render(s);
    }
    catch{if(!current(s))return;const line=node('p',text('error'));line.setAttribute('role','status');s.results.replaceChildren(line,button(text('retry'),()=>{s.loaded=false;void load(s,true);}));}
    finally{if(current(s)){s.loading=false;if(s.reloadPending){s.reloadPending=false;void load(s,true);}}}
  }
  function mount({host,route,member,api,isCurrent,onOpenConversation,actions=[],actionCurrent=isCurrent}){
    clear();if(!host?.isConnected||!route||!member||!isCurrent())return;
    const toolbar=node('div'),results=node('div'),status=node('p');
    toolbar.className='operator-dialog-crm-actions';
    results.className='operator-dialog-crm-results';
    status.setAttribute('role','status');
    const s={host,toolbar,results,route,member,api,isCurrent,actionCurrent,onOpenConversation,actions:[],
      disposed:false,data:null,loaded:false,loading:false};active=s;
    for(const action of actions){
      const group=action.section?node('div'):toolbar,feedback=action.section?node('p'):status;
      const canOpen=()=>current(s)&&control.isConnected&&actionCurrent()&&action.allowed();
      let opening=false;
      const control=button(action.label(),async()=>{
        if(opening||!canOpen())return;
        feedback.textContent='';
        opening=true;
        control.setAttribute('aria-busy','true');
        try{if(await action.open(canOpen,()=>{if(current(s))void load(s,true);})===false&&canOpen())feedback.textContent=text('actionError');}
        catch{if(canOpen())feedback.textContent=text('actionError');}
        finally{opening=false;control.removeAttribute('aria-busy');}
      });
      control.id=action.id;
      control.className='outline';
      group.append(control);
      if(action.section){
        group.className=toolbar.className;
        feedback.setAttribute('role','status');
        group.append(feedback);
      }
      s.actions.push({control,action,group});
    }
    toolbar.append(status);
    syncActions(s);
    host.replaceChildren(toolbar,results);
    return {load:()=>load(s),dispose:()=>{if(active===s)clear();}};
  }
  function clear(){
    if(!active)return;
    active.disposed=true;
    window.tenantContactsDirectory?.closeInline?.(active.actionCurrent);
    active=null;
  }
  document.addEventListener('tenant-profile',()=>{if(active&&current(active))syncActions(active);});
  function companyChanged(binding){
    const s=active;if(!s||!current(s)||!s.loaded||!s.data?.contact_binding)return;
    // Saving the company link is explicit and conditional; an existing contact
    // company is never replaced on this notification.
    const contact=s.data.contacts?.find(item=>item.selected);if(!contact)return;
    void s.api('dialogs/crm-contact','POST',{...routeFields(s.route),contact_id:contact.id,phone:contact.phone,
      company_id:binding?.company_id||''}).then(()=>load(s,true)).catch(error=>{
        if(!current(s))return;
        let note=s.host.querySelector('[data-crm-company-link-error]');
        if(!note){note=node('p');note.dataset.crmCompanyLinkError='';note.setAttribute('role','status');s.host.prepend(note);}
        note.textContent=error.message||text('saveError');
      });
  }
  const style=node('style');style.textContent=`
    .operator-dialog-panel-tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin:-2px 0 4px;position:sticky;top:-12px;background:var(--card);z-index:1}
    .operator-dialog-panel-tabs button{flex:1;border:0;border-radius:0;background:transparent;min-height:38px}
    .operator-dialog-panel-tabs button[aria-selected=true]{color:var(--brand);box-shadow:inset 0 -2px var(--brand)}
    .operator-dialog-crm,.operator-dialog-crm-results{display:grid;gap:12px;min-width:0}
    .operator-dialog-crm-actions:not([hidden]){display:flex;flex-wrap:wrap;gap:6px}
    .operator-dialog-crm-actions button{min-height:36px;max-width:100%;white-space:normal}
    .operator-dialog-crm-actions [role=status]{flex-basis:100%;margin:0}
    .operator-dialog-crm-actions [role=status]:empty{display:none}
    body:has(#operatorCompanyPanel[open]) :is(#nativeTaskModal,#nativeContactModal,#nativeEntityCard[data-type=contact]){z-index:150}
    .operator-dialog-crm-results>section{display:grid;gap:8px;min-width:0}
    .operator-dialog-crm-results h3{margin:0 0 2px;font-size:14px}
    .operator-dialog-crm-results p{margin:0}
    [data-crm-contact-actions]:not(:empty){display:grid;gap:8px}
    .operator-dialog-crm-card{display:grid;gap:4px;box-sizing:border-box;width:100%;min-width:0;text-align:start;padding:9px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font:inherit;overflow-wrap:anywhere}
    .operator-dialog-crm-card-head{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}
    .operator-dialog-crm-card small{color:var(--muted);font-size:12px;line-height:1.4}
    .operator-dialog-crm-open{cursor:pointer}.operator-dialog-crm-open:hover{border-color:var(--brand)}
    .operator-dialog-crm-contact-form{display:grid;gap:7px;padding:8px;border:1px solid var(--line);border-radius:8px}
    .operator-dialog-crm-contact-form label{display:block}
    .operator-dialog-crm-contact-form input{box-sizing:border-box;width:100%;min-height:38px;padding:7px 9px}
    .operator-dialog-crm-contact-choice{justify-self:start;min-height:32px}.operator-dialog-crm-company-choices{display:grid;gap:6px;padding:8px;border:1px solid var(--line);border-radius:8px}.operator-dialog-crm-company-choices button{justify-self:start}.operator-dialog-crm-company-choices button[aria-pressed=true]{border-color:var(--brand);color:var(--brand)}
    .operator-dialog-crm-errors{padding:7px 10px;border-inline-start:3px solid var(--danger,#b44)}
  `;document.head.append(style);
  function mountDocuments({host,route,member,isCurrent,onTask,title,onReady,onEntry,expectedRevision,chooseCompany}){
    const ctrl=new AbortController();
    const active=()=>isCurrent()&&host.isConnected&&!ctrl.signal.aborted;
    const local=(ru,az,en)=>({ru,az,en}[window.tenantI18n?.language]||ru);
    async function request(fields){
      const r=await fetch('/api/platform/dialog-documents',{method:'POST',credentials:'same-origin',cache:'no-store',
        signal:ctrl.signal,headers:{'Content-Type':'application/json'},body:JSON.stringify({
          expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id,route,
          ...(expectedRevision&&{expected_route_revision:expectedRevision}),...fields})});
      if(!r.ok){
        const body=await r.json().catch(()=>null),error=Error(String(r.status));
        error.status=r.status;error.errorCode=body?.error_code||body?.error;
        throw error;
      }
      const value=await r.json();return value.result||value;
    }
    const kindLabels={deals:text('deals'),tasks:text('tasks'),tickets:local('Обращения','Müraciətlər','Cases'),
      contacts:text('contacts'),companies:local('Компании','Şirkətlər','Companies')};
    const singular={deals:'deal',tasks:'task',tickets:'ticket',contacts:'contact',companies:'company'};
    function caption(item){return item.title||item.text||item.display_name||item.name||item.id;}
    host.classList.add('operator-dialog-crm-results');
    const groups=new Map();
    function addCreate(section,key,revision,kinds){
      if(kinds&&!kinds.includes(singular[key]))return;
      const create=async(kind,request_id,fields)=>{
        if(!active()||!revision)throw Error(text('actionError'));
        const result=await request({action:'create',kind,request_id,fields,expected_route_revision:revision});
        if(result.kind!==kind||!result.id)throw Error(text('error'));
        return result;
      };
      const refresh=()=>{if(active())void load();};
      let trigger;
      if(key==='deals'&&window.tenantDealCreate?.canCreate()){
        trigger=button(window.tenantDealCreate.label(),()=>window.tenantDealCreate.open({title,dialogPhone:'',createRelated:create,onSaved:refresh}));
      }else if(key==='tasks'&&onTask&&window.tenantTaskBridge?.canCreate()){
        trigger=button(window.tenantTaskBridge.label(),()=>onTask(revision));
      }else if(key==='tickets'&&window.tenantOperator?.canCreateSupport?.()){
        trigger=button(local('Создать обращение','Müraciət yarat','Create case'),()=>window.tenantOperator.openManualCaseCreate(route,trigger,active,{revision,create,refresh,chooseCompany}));
      }
      if(trigger){trigger.className='outline';section.append(trigger);}
    }
    async function load(offset=0){
      if(!active())return;
      if(!offset){groups.clear();host.replaceChildren(node('p',text('loading')));}
      else host.querySelector('[data-document-more]')?.remove();
      try{
        const data=await request({action:'list',offset,limit:25});
        if(!active())return;
        if(!data.documents)throw Error('invalid');
        if(!offset){host.replaceChildren();onReady?.(data,request,()=>load());}
        for(const [key,label] of Object.entries(kindLabels)){
          let section=groups.get(key);
          if(!section){section=node('section');section.append(node('h3',label));addCreate(section,key,data.route_revision,data.create_kinds);host.append(section);groups.set(key,section);}
          if(data.documents[key]?.length)section.querySelector('[data-document-empty]')?.remove();
          for(const item of data.documents[key]||[]){
            const details=node('div');
            const card=button(caption(item),async()=>{
              details.replaceChildren(node('p',text('loading')));
              try{
                const res=await request({action:'read',kind:singular[key],id:item.id});
                if(!active()||!details.isConnected)return;
                const doc=res.document;
                if(doc?.id!==item.id)throw Error('invalid');
                if(doc.kind==='task'&&window.tenantTaskFlow?.showContextTask){
                  details.replaceChildren();
                  window.tenantTaskFlow.showContextTask(doc,active,ctrl.signal);
                  return;
                }
                if(doc.native_card_available){
                  if(doc.kind==='ticket'&&window.tenantSupportInbox?.openLinked){await window.tenantSupportInbox.openLinked(doc.id);return;}
                  if(doc.kind==='contact'&&window.tenantContactsDirectory?.openNative){await window.tenantContactsDirectory.openNative(doc.id,{push:false,isCurrent:active});return;}
                  if(['deal','company'].includes(doc.kind)&&window.tenantContactsBridge?.openEntity){window.tenantContactsBridge.openEntity(doc.kind,doc.id);return;}
                }
                details.replaceChildren(node('strong',caption(doc)));
                for(const value of [doc.description,doc.status,doc.phone,doc.email,doc.next_steps]){
                  if(typeof value==='string'&&value)details.append(node('p',value));
                }
              }catch{if(active())details.textContent=text('error');}
            });
            card.className='operator-dialog-crm-card operator-dialog-crm-open';section.append(card,details);
            onEntry?.(section,item,data,request,()=>load());
          }
          if(!section.querySelector('.operator-dialog-crm-card,[data-document-empty]')){const empty=node('p',text('empty'));empty.dataset.documentEmpty='';section.append(empty);}
        }
        for(const chat of offset?[]:data.whatsapp||[]){
          if(chat.provider==='connect'&&chat.relation==='verified_phone'){
            const link=button('WhatsApp · '+(chat.title||chat.conversation_id),()=>window.tenantOperator?.openDialog(chat));
            link.className='operator-dialog-crm-card operator-dialog-crm-open';host.append(link);
          }
        }
        if(Number.isSafeInteger(data.next_offset)&&data.next_offset>offset){
          const more=button(local('Загрузить ещё','Daha çox','Load more'),()=>load(data.next_offset));
          more.dataset.documentMore='';host.append(more);
        }
      }catch{if(active()){const retry=button(text('retry'),()=>load(offset));retry.dataset.documentMore='';
        if(!offset)host.replaceChildren(node('p',text('error')));host.append(retry);}}
    }
    void load();
    return ctrl;
  }
  window.tenantDialogCrm={mount,mountDocuments,clear,companyChanged};
})();
