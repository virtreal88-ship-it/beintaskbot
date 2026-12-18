/* Company panel for the exact authorized dialogue route. */
(()=>{
  'use strict';
  const endpoint='/api/platform/operator/dialog-company';
  const zernioEndpoint='/api/platform/integrations/tiktok/zernio/dialogs/company';
  const dealEndpoint='/api/platform/operator/deal-company';
  const orderEndpoint='/api/platform/operator/order-company';
  const taskEndpoint='/api/platform/operator/task-company';
  const labels={
    ru:{label:'Компания',unknown:'Компания не выбрана',unavailable:'Недоступна',loading:'Загрузка…',search:'Найти компанию',restricted:'Нет доступа к выбору компании',remove:'Снять связь',confirm:'Снять привязку компании с этого диалога?',error:'Не удалось получить или изменить компанию.'},
    az:{label:'Şirkət',unknown:'Şirkət seçilməyib',unavailable:'Əlçatan deyil',loading:'Yüklənir…',search:'Şirkət axtar',restricted:'Şirkət seçmək üçün icazə yoxdur',remove:'Əlaqəni sil',confirm:'Bu dialoqun şirkətlə əlaqəsini silmək istəyirsiniz?',error:'Şirkət məlumatını almaq və ya dəyişmək mümkün olmadı.'},
    en:{label:'Company',unknown:'No company selected',unavailable:'Unavailable',loading:'Loading…',search:'Find a company',restricted:'Company selection requires access',remove:'Remove company link',confirm:'Remove the company link from this dialogue?',error:'Could not get or change the company.'}
  };
  const operatorLabels={
    ru:{empty:'Аккаунты Operator не найдены.',error:'Не удалось найти аккаунты Operator.',bindError:'Не удалось привязать аккаунт Operator.',},
    az:{empty:'Operator hesabı tapılmadı.',error:'Operator hesablarını tapmaq mümkün olmadı.',bindError:'Operator hesabını bağlamaq mümkün olmadı.',},
    en:{empty:'No Operator accounts found.',error:'Could not find Operator accounts.',bindError:'Could not link the Operator account.',}
  };
  const linkLabels={
    ru:{label:'Ссылка для клиента',copy:'Скопировать ссылку',copied:'Ссылка скопирована',error:'Не удалось получить ссылку. Повторите попытку.',copyError:'Браузер не скопировал ссылку. Повторите попытку.',unsupported:'Копирование недоступно в этом браузере.',notFound:'Ссылка пока не создана.'},
    az:{label:'Müştəri linki',copy:'Linki kopyala',copied:'Link kopyalandı',error:'Linki almaq mümkün olmadı. Yenidən cəhd edin.',copyError:'Brauzer linki kopyalamadı. Yenidən cəhd edin.',unsupported:'Bu brauzerdə kopyalama əlçatan deyil.',notFound:'Link hələ yaradılmayıb.'},
    en:{label:'Customer link',copy:'Copy link',copied:'Link copied',error:'Could not retrieve the link. Try again.',copyError:'The browser could not copy the link. Try again.',unsupported:'Copying is unavailable in this browser.',notFound:'The link has not been created yet.'}
  };
  const profileLabels={
    ru:{partner:'Партнёр',phone:'Регистрационный номер',balance:'Баланс компании',unavailable:'Данные Operator недоступны',empty:'Нет данных',denied:'Нет доступа к данным компании',error:'Ошибка запроса к Operator'},
    az:{partner:'Tərəfdaş',phone:'Qeydiyyat nömrəsi',balance:'Şirkət balansı',unavailable:'Operator məlumatları əlçatan deyil',empty:'Məlumat yoxdur',denied:'Şirkət məlumatlarına giriş icazəsi yoxdur',error:'Operator sorğusu uğursuz oldu'},
    en:{partner:'Partner',phone:'Registration number',balance:'Company balance',unavailable:'Operator details are unavailable',empty:'No data',denied:'Access to company details denied',error:'Operator request failed'}
  };
  const profileText=key=>(profileLabels[window.tenantI18n?.language]||profileLabels.az)[key];
  const linkProblems={
    ru:{unconfirmed:'Выдача ссылки пока не подтверждена. Повторный клик проверит сохранение.',not_found:'Operator не вернул существующую ссылку.',not_connected:'Operator не подключён.',not_linked:'У компании нет подтверждённой привязки к аккаунту Operator.',rejected:'Operator отклонил запрос ссылки.',denied:'У вас нет доступа к ссылке этой компании.'},
    az:{unconfirmed:'Linkin verilməsi hələ təsdiqlənməyib. Yenidən klikləyərək yoxlayın.',not_found:'Operator mövcud linki qaytarmadı.',not_connected:'Operator qoşulmayıb.',not_linked:'Şirkət təsdiqlənmiş Operator hesabı ilə əlaqələndirilməyib.',rejected:'Operator link sorğusunu rədd etdi.',denied:'Bu şirkətin linkinə giriş icazəniz yoxdur.'},
    en:{unconfirmed:'Link issuance is unconfirmed. Click again to check the saved result.',not_found:'Operator did not return an existing link.',not_connected:'Operator is disconnected.',not_linked:'This company has no verified Operator account link.',rejected:'Operator rejected the link request.',denied:'You do not have access to this company’s link.'}
  };
  const linkProblem=key=>(linkProblems[window.tenantI18n?.language]||linkProblems.az)[key];
  const linkText=key=>(linkLabels[window.tenantI18n?.language]||linkLabels.az)[key];
  const t=key=>(labels[window.tenantI18n?.language]||labels.az)[key];
  const copy=key=>(operatorLabels[window.tenantI18n?.language]||operatorLabels.az)[key];
  const node=(tag,txt)=>{const e=document.createElement(tag);if(txt!=null)e.textContent=txt;return e;};
  const updateText=(element,value)=>{if(element.textContent!==value)element.textContent=value;};
  const button=(txt,fn)=>{const b=node('button',txt);b.type='button';b.onclick=fn;return b;};
  let state=null,embeddedState=null,taskState=null;
  const headerHosts=new WeakMap();
  const current=s=>(s.task?s===taskState&&s.section.isConnected:s.embedded?s===embeddedState:s===state&&s.section.isConnected)&&s.isCurrent();
  const companyName=binding=>binding?.company_id&&typeof binding.company_name==='string'?binding.company_name:'';
  const panelOpen=s=>s.selectionOnly||s.embedded||s.task||s.section.closest('dialog')?.open===true;
  const companyContext=(s,company)=>({expected_company_id:company,...(s.multi?{company_set:true}:{}),...(s.caseRead?{case_id:s.caseId}:{})});
  function paintHeaderLabel(el,name){
    if(!el?.isConnected)return;
    updateText(el,name);if(el.hidden!==!name)el.hidden=!name;
    if(name)el.title=name;else el.removeAttribute('title');
  }
  function paintHeader(s){
    const {nameHost,partnerHost}=headerHosts.get(s.section);
    const active=current(s);
    paintHeaderLabel(nameHost,active?(s.binding===undefined&&!s.multi?s.initialCompanyName:companyName(s.binding)):'');
    paintHeaderLabel(partnerHost,active?s.partnerName||'':'');
  }
  const desktopPartner=s=>headerHosts.get(s.section).partnerHost?.isConnected&&
    !window.matchMedia?.('(max-width:900px)')?.matches;
  function paintPartner(s,name){
    s.partnerName=name;
    updateText(s.partnerValue,name);
    s.partnerRow.hidden=!name;
    paintHeader(s);
  }
  function clear(old=state){
    if(!old)return;
    if(old===state)state=null;
    else if(old===embeddedState)embeddedState=null;
    else if(old===taskState)taskState=null;
    else return;
    closeCaseProgress(old);cancelCaseRead(old.cases);
    paintHeader(old);old.tabs.remove();clearPublicLink(old);clearProfile(old);old.read?.abort();old.cancelSearch?.();old.onCrmClear?.();old.section.remove();old.onClear?.();
  }
  async function request(path,member,fields,post=false,signal){
    const data={...fields,expected_tenant_id:String(member.tenant_id),expected_user_id:String(member.telegram_id)};
    const result=await fetch(path+(post?'':'?'+new URLSearchParams(data)),{
      cache:'no-store',credentials:'same-origin',signal,method:post?'POST':'GET',
      ...(post?{headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})
    });
    const payload=await result.json();
    if(!result.ok||payload?.success!==true){
      const safeMessage=typeof payload?.error==='string'
        ?payload.error.replace(/[\x00-\x1f\x7f]+/g,' ').replace(/\s+/g,' ').trim().slice(0,240):'';
      const error=new Error(safeMessage||t('error'));error.status=result.status;throw error;
    }
    return payload;
  }
  const profileCurrent=(s,company)=>!!company&&current(s)&&!s.writing&&s.binding?.company_id===company;
  const linkCurrent=(s,company)=>profileCurrent(s,company)&&panelOpen(s);
  function clearPublicLink(s){
    if(!s.linkBox)return;
    s.linkRequest?.abort();s.linkRequest=null;s.linkLookupRequest?.abort();s.linkLookupRequest=null;
    s.linkCompany=null;s.linkLoadedCompany=null;s.linkUrl='';
    s.linkBox.hidden=true;s.linkCopy.disabled=false;s.linkStatus.textContent='';
    if(s.linkAnchor){s.linkAnchor.hidden=true;s.linkAnchor.removeAttribute('href');s.linkAnchor.textContent='';}
  }
  function syncPublicLink(s,force=false){
    if(!s.bindingEnabled||s.selectionOnly||s.task||s.order)return;
    if(s.caseRead){clearPublicLink(s);return;}
    const company=s.binding?.company_id;
    if(force||s.linkCompany!==company||!company||!linkCurrent(s,company))clearPublicLink(s);
    if(!company||!linkCurrent(s,company))return;
    s.linkCompany=company;s.linkBox.hidden=false;
    s.linkCopy.hidden=s.binding?.linked_on_source===false;
    if(s.deal)s.linkCopy.disabled=!s.linkUrl;
    if(s.linkLoadedCompany!==company&&!s.linkLookupRequest)void loadExistingPublicLink(s,company);
  }
  async function loadExistingPublicLink(s,company){
    const read=new AbortController();s.linkLookupRequest=read;
    const active=()=>s.linkLookupRequest===read&&linkCurrent(s,company);
    try{
      const {public_link:link}=await request(s.endpoint+'/public-link',s.member,
        {...s.route,...companyContext(s,company)},true,read.signal);
      if(!active())return;
      if(link?.state==='available'&&typeof link.url==='string'&&/^https:\/\/1000\.az\/[A-Za-z0-9_-]{6}$/.test(link.url)){
        s.linkUrl=link.url;s.linkAnchor.href=link.url;s.linkAnchor.textContent=link.url;s.linkAnchor.hidden=false;s.linkStatus.textContent='';
      }else if(link?.state==='not_found'){
        s.linkStatus.textContent=linkText('notFound');
      }else if(link?.state&&linkProblem(link.state)){
        s.linkStatus.textContent=linkProblem(link.state);
      }else{
        s.linkStatus.textContent=linkText('error');
      }
    }catch(error){if(active())s.linkStatus.textContent=[401,403,424].includes(error.status)?linkProblem(error.status===424?'rejected':'denied'):linkText('error');}
    finally{if(s.linkLookupRequest===read){s.linkLookupRequest=null;s.linkLoadedCompany=company;if(s.deal)s.linkCopy.disabled=!s.linkUrl;}}
  }
  const sectionNames={
    ru:['Главная','Задачи','Модули','Платежи','CRM'],
    az:['Əsas','Tapşırıqlar','Modullar','Ödənişlər','CRM'],
    en:['Main','Tasks','Modules','Payments','CRM']
  };
  const caseLabels={
    ru:{heading:'Активные обращения',empty:'Активных обращений нет.',error:'Не удалось загрузить обращения.',denied:'Нет доступа к обращениям этого диалога.'},
    az:{heading:'Aktiv müraciətlər',empty:'Aktiv müraciət yoxdur.',error:'Müraciətləri yükləmək mümkün olmadı.',denied:'Bu dialoqun müraciətlərinə giriş icazəsi yoxdur.'},
    en:{heading:'Active cases',empty:'No active cases.',error:'Could not load cases.',denied:'You do not have access to cases in this dialogue.'}
  };
  const caseText=key=>(caseLabels[window.tenantI18n?.language]||caseLabels.az)[key];
  const progressLabels={
    ru:{heading:'Что сделано',now:'Сейчас',empty:'Подтверждённых действий пока нет.',created:'Обращение создано',taken:'Взял(а) в работу',in_progress:'Переведено в работу',new:'Ожидает сотрудника',waiting:'Ожидает сотрудника',working:'В работе',resolved:'Решено',developer_sent:'Отправка разработчику подтверждена',waiting_developer:'Ждём ответа разработчика',developer_replied:'Разработчик ответил'},
    az:{heading:'Nə edilib',now:'İndi',empty:'Hələ təsdiqlənmiş addım yoxdur.',created:'Müraciət yaradıldı',taken:'İcraya götürdü',in_progress:'İcraya keçirildi',new:'Əməkdaş gözlənilir',waiting:'Əməkdaş gözlənilir',working:'İcradadır',resolved:'Həll edilib',developer_sent:'Proqramçıya göndəriş təsdiqləndi',waiting_developer:'Proqramçının cavabı gözlənilir',developer_replied:'Proqramçı cavab verdi'},
    en:{heading:'What’s been done',now:'Now',empty:'No confirmed activity yet.',created:'Case created',taken:'Took the case',in_progress:'Moved to in progress',new:'Waiting for an operator',waiting:'Waiting for an operator',working:'In progress',resolved:'Resolved',developer_sent:'Developer send confirmed',waiting_developer:'Waiting for the developer',developer_replied:'Developer replied'}
  };
  function closeCaseProgress(s,restoreFocus=false){
    const item=s?.cases;
    if(!item?.progress)return;
    const {read,button,region,listeners}=item.progress;item.progress=null;
    read?.abort();listeners.abort();button.setAttribute('aria-expanded','false');
    if(region.matches('[popover]'))region.hidePopover();
    region.remove();
    if(restoreFocus&&button.isConnected)button.focus({preventScroll:true});
  }
  function positionCaseProgress(progress){
    const {button,region}=progress;
    if(!button.isConnected||!region.isConnected)return;
    const gap=8,anchor=button.getBoundingClientRect(),root=document.documentElement;
    const w=root.clientWidth,h=root.clientHeight,popup=region.getBoundingClientRect();
    const beside=anchor.left-gap-popup.width>=gap||anchor.right+gap+popup.width<=w-gap;
    const rawX=beside?(anchor.left-gap-popup.width>=gap?anchor.left-gap-popup.width:anchor.right+gap):anchor.left;
    const rawY=beside?anchor.top:(anchor.bottom+gap+popup.height<=h-gap||anchor.top-gap-popup.height<gap?
      anchor.bottom+gap:anchor.top-gap-popup.height);
    region.style.left=Math.max(gap,Math.min(rawX,w-popup.width-gap))+'px';
    region.style.top=Math.max(gap,Math.min(rawY,h-popup.height-gap))+'px';
  }
  function openCaseProgress(s,anchor,id){
    const item=s.cases,wasOpen=item.progress?.button===anchor;
    closeCaseProgress(s);
    if(wasOpen||!canRefreshCases(s))return;
    const copy=progressLabels[window.tenantI18n?.language]||progressLabels.az;
    const closeLabel={ru:'Закрыть',az:'Bağla',en:'Close'}[window.tenantI18n?.language]||'Bağla';
    const region=node('section'),header=node('header'),heading=node('strong',copy.heading),body=node('div',t('loading'));
    const dismiss=button('×',()=>closeCaseProgress(s,true));
    const listeners=new AbortController(),{signal}=listeners;
    region.dataset.caseProgress='';region.setAttribute('role','dialog');region.setAttribute('aria-label',copy.heading);
    body.setAttribute('role','status');dismiss.setAttribute('aria-label',closeLabel);
    header.append(heading,dismiss);region.append(header,body);
    if(typeof region.showPopover==='function')region.setAttribute('popover','manual');
    (s.section.closest('dialog')||s.section).append(region);
    if(region.matches('[popover]'))region.showPopover();
    anchor.setAttribute('aria-expanded','true');
    const progress={id,read:null,button:anchor,region,body,loaded:false,listeners};
    item.progress=progress;
    const position=()=>positionCaseProgress(progress);
    position();
    dismiss.focus({preventScroll:true});
    window.addEventListener('resize',position,{signal});
    // Capture scrolls from the right panel and other scrolling ancestors without polling.
    window.addEventListener('scroll',position,{capture:true,passive:true,signal});
    document.addEventListener('pointerdown',event=>{
      if(!region.contains(event.target)&&!progress.button.contains(event.target))closeCaseProgress(s);
    },{capture:true,signal});
    // Handle Escape before the parent panel's document-level handler.
    window.addEventListener('keydown',event=>{
      if(event.key!=='Escape'||event.defaultPrevented)return;
      event.preventDefault();event.stopPropagation();closeCaseProgress(s,true);
    },{capture:true,signal});
    void refreshCaseProgress(s);
  }
  async function refreshCaseProgress(s){
    const item=s.cases,progress=item.progress;
    if(!progress||progress.read||!canRefreshCases(s))return;
    const {id,region,body}=progress,read=new AbortController();
    const copy=progressLabels[window.tenantI18n?.language]||progressLabels.az;
    const active=()=>current(s)&&panelOpen(s)&&s.activeTab==='main'&&item.progress===progress&&region.isConnected;
    progress.read=read;
    const {channel_id,conversation_id,lead_id}=s.route;
    const base=(window.TENANT_AI_AGENTS_CONFIG?.endpoint||'/api/platform/ai/')+'support-tickets/';
    try{
      const {result}=await request(base+encodeURIComponent(id),s.member,{dialog_progress:1,channel_id,conversation_id,lead_id},false,read.signal);
      if(!active())return;
      if(!Array.isArray(result?.events))throw Error();
      const list=node('ol');
      for(const event of result.events){
        if(!Object.hasOwn(copy,event.kind)||!event.at)continue;
        const date=new Date(event.at);
        if(!Number.isFinite(date.getTime()))continue;
        const lang={ru:'ru-RU',az:'az-AZ',en:'en-GB'}[window.tenantI18n?.language]||'az-AZ';
        const time=node('time',new Intl.DateTimeFormat(lang,{hour:'2-digit',minute:'2-digit'}).format(date));
        time.dateTime=event.at;time.title=window.tenantI18n.date?.(event.at)||date.toLocaleString(lang);
        const entry=node('li');
        entry.append(time,document.createTextNode(' · '+[event.actor,copy[event.kind]].filter(Boolean).join(' · ')));list.append(entry);
      }
      const status=result.status==='in_progress'?'working':result.status;
      body.replaceChildren(list.childElementCount?list:node('p',copy.empty));
      if(Object.hasOwn(copy,status))body.append(node('strong',copy.now+': '+copy[status]));
      progress.loaded=true;positionCaseProgress(progress);
    }catch(error){
      const denied=[401,403,404,409].includes(error.status);
      if(active()&&(denied||!progress.loaded)){
        body.textContent=caseText(denied?'denied':'error');
        progress.loaded=false;positionCaseProgress(progress);
      }
    }finally{
      if(progress.read===read)progress.read=null;
    }
  }
  function attachTabs(s){
    const header=!s.task&&s.section.closest('dialog')?.querySelector('.operator-client-panel-header');
    const host=header||(s.embedded||s.selectionOnly||s.task?s.section:null);
    if(host&&s.tabs.parentElement!==host){if(header)host.append(s.tabs);else host.prepend(s.tabs);}
  }
  function mountOperatorTabs(s){
    const tabs=s.selectionOnly?[['main',null],...(s.crmEnabled?[['crm',null]]:[])]:[['main',null],['tasks','company_tasks'],['modules','company_modules'],['history','company_history'],
      ...(s.crmEnabled?[['crm',null]]:[])];
    s.tabs=node('div');s.tabs.className='operator-company-tabs';s.tabs.setAttribute('role','tablist');
    s.panels=tabs.map(([id,action])=>{
      const panel=node('div');panel.id=(s.task?'taskCompanyView-':'operatorCompanyView-')+id;panel.setAttribute('role','tabpanel');
      const tab=button('',()=>selectTab(s,id));tab.id=(s.task?'taskCompanyTab-':'operatorCompanyTab-')+id;tab.setAttribute('role','tab');
      tab.setAttribute('aria-controls',panel.id);panel.setAttribute('aria-labelledby',tab.id);
      let body=null,toolbar=null;
      if(action||id==='crm'){
        panel.tabIndex=0;
        if(action&&(id==='tasks'||id==='history')){toolbar=node('div');toolbar.dataset.companyActions='';panel.append(toolbar);}
        body=node('div');body.dataset.companySectionBody='';panel.append(body);
      }
      s.tabs.append(tab);s.section.append(panel);
      return {id,action,panel,body,toolbar,tab,read:null};
    });
    s.main=s.panels[0].panel;
    s.labelTabs=()=>{
      const lang=window.tenantI18n?.language||'az',names=[...(sectionNames[lang]||sectionNames.az)];
      s.tabs.setAttribute('aria-label',t('label'));
      s.panels.forEach((item,i)=>{
        updateText(item.tab,item.id==='crm'?'CRM':names[i]);
        if(s.activeTab===item.id)item.refreshLocale?.();
      });
      if(s.cases){
        updateText(s.cases.heading,caseText('heading'));
        if(s.cases.started)paintCases(s);
      }
      for(const trigger of s.section.querySelectorAll('[data-company-action]')){
        updateText(trigger,(actionLabels[lang]||actionLabels.az)[trigger.dataset.companyAction==='task'?0:1]);
      }
    };
    s.tabs.onkeydown=event=>{
      const index=s.panels.findIndex(item=>item.tab===event.target);
      if(index<0||!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();
      const next=event.key==='Home'?0:event.key==='End'?s.panels.length-1:(index+(event.key==='ArrowRight'?1:-1)+s.panels.length)%s.panels.length;
      selectTab(s,s.panels[next].id);s.panels[next].tab.focus();
    };
    attachTabs(s);s.labelTabs();selectTab(s,'main');
  }
  function selectTab(s,id){
    const changed=s.activeTab!==id;
    if(changed&&s.closeAction)s.closeAction(false);
    s.activeTab=id;
    for(const item of s.panels){
      const selected=item.id===id;
      item.tab.setAttribute('aria-selected',String(selected));item.tab.tabIndex=selected?0:-1;
      item.panel.hidden=!selected;
      if(!selected&&item.read){item.read.abort();item.read=null;}
    }
    if(id!=='main'){closeCaseProgress(s);cancelCaseRead(s.cases);}
    if(changed&&id==='crm')s.onCrmOpen?.(s.panels.find(item=>item.id==='crm')?.body);
    else if(changed&&id==='main')void refreshCases(s);
    else if(changed)void loadTab(s,s.panels.find(item=>item.id===id));
  }
  function mountCases(s){
    const section=node('section'),heading=node('h3',caseText('heading')),body=node('div');
    section.dataset.dialogActiveCases='';
    heading.id='operatorActiveCasesHeading';
    section.setAttribute('aria-labelledby',heading.id);
    section.append(heading,body);s.main.append(section);
    s.cases={heading,body,read:null,dirty:true,started:false,tickets:null,message:null,signature:null};
    void refreshCases(s);
  }
  function cancelCaseRead(item){
    if(!item?.read)return;
    item.read.abort();
    item.read=null;
    item.dirty=true;
    item.body.removeAttribute('aria-busy');
  }
  function paintCases(s){
    const item=s.cases;
    const signature=JSON.stringify([window.tenantI18n?.language,item.message,item.tickets]);
    if(item.signature===signature)return;
    item.signature=signature;
    if(!item.tickets?.some(ticket=>ticket.id===item.progress?.id))closeCaseProgress(s);
    if(!item.tickets?.length){
      const message=item.message==='loading'?t('loading'):caseText(item.message||'empty');
      item.body.replaceChildren(node('p',message));
      return;
    }
    const list=node('ul');list.className='operator-company-section-list';
    for(const ticket of item.tickets){
      const row=node('li'),info=node('div'),ref='#'+ticket.id.slice(0,8).toUpperCase();
      const title=ticket.title?.trim();
      const link=button(title||ref,()=>openCaseProgress(s,link,ticket.id));
      link.className='operator-case-progress-toggle';link.setAttribute('aria-expanded','false');link.setAttribute('aria-haspopup','dialog');
      const meta=[title?ref:'',ticket.responsible_name].filter(Boolean).join(' \u00b7 ');
      info.append(link);if(meta)info.append(node('small',meta));
      const status=node('span',window.tenantI18n.t(ticket.status));
      status.className='operator-company-badge';status.dataset.tone=statusTone(status.textContent);
      row.append(info,status);
      if(item.progress?.id===ticket.id){
        item.progress.button=link;
        link.setAttribute('aria-expanded','true');
      }
      list.append(row);
    }
    item.body.replaceChildren(list);
    if(item.progress)positionCaseProgress(item.progress);
  }
  const canRefreshCases=s=>current(s)&&s.section.isConnected&&panelOpen(s)&&s.activeTab==='main'&&!document.hidden;
  async function refreshCases(s=state,force=false){
    const item=s?.cases;
    if(!item||item.read||(!force&&!item.dirty)||!canRefreshCases(s))return;
    const selectedProgress=item.progress;
    const read=new AbortController();item.read=read;item.dirty=false;
    const active=()=>item.read===read&&canRefreshCases(s);
    if(!item.started){
      item.started=true;
      item.message='loading';
      item.body.setAttribute('aria-busy','true');
      paintCases(s);
    }
    const {channel_id,conversation_id,lead_id}=s.route;
    const supportPath=(window.TENANT_AI_AGENTS_CONFIG?.endpoint||'/api/platform/ai/')+'support-tickets';
    try{
      const {result}=await request(supportPath,s.member,{dialog_cases:1,channel_id,conversation_id,lead_id},false,read.signal);
      if(!active()||item.dirty)return;
      if(!Array.isArray(result?.tickets))throw Error();
      item.tickets=result.tickets.filter(ticket=>/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(ticket?.id||''))
        .map(({id,title,status,responsible_name})=>({id,title,status,responsible_name}));
      item.message=null;
      paintCases(s);
      if(selectedProgress&&item.progress===selectedProgress)void refreshCaseProgress(s);
    }catch(error){
      if(active()){
        if([401,403,404,409].includes(error.status)){
          item.tickets=null;item.message='denied';item.dirty=false;
          paintCases(s);
        }else if(!item.tickets){
          item.message='error';paintCases(s);
        }
      }
    }finally{
      if(item.read===read){
        item.read=null;item.body.removeAttribute('aria-busy');
        if(item.dirty)void refreshCases(s);
      }
    }
  }
  function statusTone(status){
    const key=status.trim().toLowerCase().replace(/[-_]+/g,' ');
    if(['done','completed','resolved','closed','approved','готово','решено','завершено','bağlanıb','tamamlanıb','həll olunub'].includes(key))return 'success';
    if(['in progress','in work','testing','in review','в работе','тестирование','проверка','icrada','işdə','testdə'].includes(key))return 'progress';
    if(['blocked','failed','canceled','cancelled','rejected','заблокировано','отменено','отклонено','ləğv edilib','bloklanıb','rədd edilib'].includes(key))return 'danger';
    if(['new','open','todo','to do','pending','новая','новый','открыта','ожидает','yeni','açıq','gözləyir'].includes(key))return 'pending';
    return 'neutral';
  }
  const pageLabels={
    ru:['Страницы платежей','Предыдущая страница','Следующая страница','Страница'],
    az:['Ödəniş səhifələri','Əvvəlki səhifə','Növbəti səhifə','Səhifə'],
    en:['Payment history pages','Previous page','Next page','Page']
  };
  const PAYMENT_PAGE_SIZE=20;
  const paymentLabels={
    ru:{title:'История операций',hint:'Операции по балансу компании',type:'Тип',amount:'Сумма',credit:'Кредит',expense:'Ежедневный расход'},
    az:{title:'Əməliyyat tarixçəsi',hint:'Şirkət balansı üzrə əməliyyatlar',type:'Növ',amount:'Məbləğ',credit:'Kredit',expense:'günlük xərc'},
    en:{title:'Transaction history',hint:'Company balance transactions',type:'Type',amount:'Amount',credit:'Credit',expense:'Daily expense'}
  };
  const localeFor=lang=>({ru:'ru-RU',az:'az-AZ',en:'en-US'}[lang]||'az-AZ');
  const paymentKinds=new Map([['credit','credit'],['kredit','credit'],['кредит','credit'],
    ['daily charge','expense'],['daily expense','expense'],['günlük xərc','expense'],['gündəlik xərc','expense'],['ежедневный расход','expense']]);
  const paymentKind=value=>paymentKinds.get(value.trim().toLowerCase().replace(/[\s_-]+/g,' '))||'';
  const supportedCurrencies=typeof Intl.supportedValuesOf==='function'
    ?new Set(Intl.supportedValuesOf('currency')):null;
  function paymentAmount(raw,currency,locale){
    const match=/^([+-]?)(\d{1,15})(?:\.(\d{1,8}))?(?:\s+([A-Z]{3}))?$/.exec(raw.trim());
    // Do not add a displayed unit to an opaque or conflicting amount.
    if(!match)return {text:raw,positive:false};
    const [,sign,integer,fraction='',attached]=match;
    if((currency&&attached&&currency!==attached)||(integer.replace(/^0+/,'').length+fraction.length>15))
      return {text:raw,positive:false};
    const code=currency||attached;
    if(code&&(!/^[A-Z]{3}$/.test(code)||(supportedCurrencies&&!supportedCurrencies.has(code))))
      return {text:raw,positive:false};
    const number=Number(sign+integer+(fraction?'.'+fraction:''));
    const options={minimumFractionDigits:fraction.length,maximumFractionDigits:fraction.length,
      ...(sign==='+'?{signDisplay:'always'}:{}),...(code?{style:'currency',currency:code,currencyDisplay:'code'}:{})};
    try{return {text:new Intl.NumberFormat(locale,options).format(number),positive:number>0};}
    catch{return {text:raw,positive:false};}
  }
  function paymentDate(raw,locale){
    const shape=/^(\d{4}-\d{2}-\d{2})(?:[T ](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,9})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?$/.exec(raw);
    const date=shape&&new Date(shape[1]+'T00:00:00Z');
    if(!date||Number.isNaN(date.getTime())||date.toISOString().slice(0,10)!==shape[1])return node('small',raw);
    // Use the provider's calendar date; never guess or shift its time zone.
    const time=node('time',new Intl.DateTimeFormat(locale,{dateStyle:'medium',timeZone:'UTC'}).format(date));
    time.dateTime=shape[1];time.title=raw;
    return time;
  }
  function paymentIcon(kind){
    const icon=document.createElementNS('http://www.w3.org/2000/svg','svg');
    icon.setAttribute('viewBox','0 0 16 16');icon.setAttribute('aria-hidden','true');
    const path=document.createElementNS(icon.namespaceURI,'path');
    path.setAttribute('d',kind==='credit'?'M8 13V3m-4 4 4-4 4 4':'M8 3v10m-4-4 4 4 4-4');
    path.setAttribute('fill','none');path.setAttribute('stroke','currentColor');path.setAttribute('stroke-width','1.5');
    path.setAttribute('stroke-linecap','round');path.setAttribute('stroke-linejoin','round');
    icon.append(path);return icon;
  }
  function renderPaymentHistory(item,rows,initialPage=0){
    const lang=window.tenantI18n?.language,copy=paymentLabels[lang]||paymentLabels.az,labels=pageLabels[lang]||pageLabels.az;
    const locale=localeFor(lang),history=node('section'),header=node('div'),title=node('h3',copy.title),hint=node('p',copy.hint);
    history.className='operator-company-payment-history';header.className='operator-company-payment-intro';header.append(title,hint);
    const table=node('table'),thead=node('thead'),row=node('tr'),tbody=node('tbody');
    table.setAttribute('aria-label',copy.title);
    for(const name of [copy.type,copy.amount]){const field=node('th',name);field.scope='col';row.append(field);}
    thead.append(row);table.append(thead,tbody);history.append(header,table);item.body.replaceChildren(history);
    const pages=Math.ceil(rows.length/PAYMENT_PAGE_SIZE);
    let page=Math.min(initialPage,pages-1);
    item.refreshLocale=()=>{if(window.tenantI18n?.language!==lang)renderPaymentHistory(item,rows,page);};
    function drawRows(){
      tbody.replaceChildren();
      for(const [date,raw,type,currency] of rows.slice(page*PAYMENT_PAGE_SIZE,(page+1)*PAYMENT_PAGE_SIZE)){
        const row=node('tr'),details=node('td'),kind=paymentKind(type),label=node('span');
        label.className='operator-company-payment-kind';label.dataset.kind=kind||'unknown';
        if(kind)label.append(paymentIcon(kind));
        label.append(node('span',kind?copy[kind]:type));
        details.append(label,paymentDate(date,locale));
        const value=paymentAmount(raw,currency,locale),amount=node('td',value.text);
        amount.className='operator-company-section-amount';
        if(kind==='credit'&&value.positive)amount.dataset.positiveCredit='';
        row.append(details,amount);tbody.append(row);
      }
    }
    if(pages<=1){drawRows();return;}
    // Operator gives a verified snapshot, not a cursor. Pages only slice those rows.
    const nav=node('nav'),indicator=node('span');
    nav.className='operator-company-pagination';nav.setAttribute('aria-label',labels[0]);indicator.setAttribute('role','status');
    const prev=button('‹',()=>draw(page-1,prev)),next=button('›',()=>draw(page+1,next));
    prev.setAttribute('aria-label',labels[1]);next.setAttribute('aria-label',labels[2]);
    function draw(index,trigger){
      if(index<0||index>=pages||!nav.isConnected)return;
      page=index;drawRows();
      indicator.textContent=labels[3]+' '+(index+1)+' / '+pages;
      prev.disabled=index===0;next.disabled=index===pages-1;
      if(trigger?.disabled)(trigger===prev?next:prev).focus({preventScroll:true});
    }
    nav.append(prev,indicator,next);history.append(nav);draw(page);
  }
  function renderSection(item,rows){
    const fields=item.id==='modules'?1:3;
    if(rows.some(row=>!Array.isArray(row)||(row.length!==fields&&(item.id!=='history'||row.length!==4))||
         row.some(field=>typeof field!=='string')))throw Error();
    if(item.id==='history'){renderPaymentHistory(item,rows);return;}
    const list=node('ul');list.className='operator-company-section-list';
    for(const row of rows){
      const card=node('li');card.className='operator-company-section-'+item.id;
      if(item.id==='tasks'){
        const info=node('div');info.append(node('strong',row[1]),node('small',row[0]));
        const badge=node('span',row[2]);badge.className='operator-company-badge';badge.dataset.tone=statusTone(row[2]);
        card.append(info,badge);
      }else{
        const badge=node('span',row[0]);badge.className='operator-company-badge';badge.dataset.tone='neutral';card.append(badge);
      }
      list.append(card);
    }
    item.body.replaceChildren(list);
  }
  async function loadTab(s,item){
    item.read?.abort();item.read=null;item.refreshLocale=null;
    const company=s.binding?.company_id,body=item.body;
    if(!company||!linkCurrent(s,company)){body.textContent=s.multi?companyPickerText(s.companySet?.companies.length?'choose':'unknown'):t(company?'unavailable':'unknown');return;}
    const read=new AbortController();item.read=read;
    const active=()=>item.read===read&&s.activeTab===item.id&&linkCurrent(s,company);
    body.textContent=t('loading');body.setAttribute('aria-busy','true');
    try{
      const {company_section:section}=await request(s.endpoint,s.member,
        {...s.route,action:item.action,...companyContext(s,company)},true,read.signal);
      if(!active())return;
      if(section?.state!=='available'){
        body.textContent=['not_connected','not_linked'].includes(section?.state)?linkProblem(section.state):profileText('error');return;
      }
      if(!Array.isArray(section.rows))throw Error();
      if(section.rows.length)renderSection(item,section.rows);else body.textContent=profileText('empty');
    }catch(error){if(active())body.textContent=profileText([401,403,424].includes(error.status)?'denied':'error');}
    finally{if(item.read===read){item.read=null;body.removeAttribute('aria-busy');}}
  }
  function resetCompanySections(s){
    s.closeAction?.(false);
    s.actionPermissions=null;s.actionBinding=null;
    for(const item of s.panels.slice(1)){
      if(!item.action)continue;
      item.read?.abort();item.read=null;item.refreshLocale=null;item.body.replaceChildren();
      item.body.removeAttribute('aria-busy');item.toolbar?.replaceChildren();
    }
    if(!s.multi&&s.activeTab!=='crm')selectTab(s,'main');
  }
  function clearProfile(s,keepPartner=false){
    resetCompanySections(s);
    if(!s.bindingEnabled||s.selectionOnly)return;
    s.profileRequest?.abort();s.profileRequest=null;s.profileCompany=null;s.profileEpoch=(s.profileEpoch||0)+1;
    s.refreshProfileOnOpen=false;
    s.profileBox.hidden=true;if(s.task)s.profileBox.removeAttribute('aria-busy');s.profileStatus.textContent='';if(s.refreshStatus)s.refreshStatus.textContent='';syncProfileRefreshButton(s);
    s.registrationPhone.textContent=s.balance.textContent='—';
    if(!keepPartner)paintPartner(s,'');
  }
  function syncProfileRefreshButton(s){
    if(!s.profileRefresh)return;
    const company=s.binding?.company_id;
    s.profileRefresh.hidden=!company;
    s.profileRefresh.setAttribute('aria-disabled',String(!linkCurrent(s,company)||!!s.profileRequest));
    s.profileRefresh.toggleAttribute('data-refreshing',!!s.profileRequest);
  }
  async function refreshCompanyDetails(s){
    const company=s.binding?.company_id,revision=s.binding?.revision,tab=s.activeTab;
    if(!linkCurrent(s,company)||s.profileRequest||s.closeAction)return;
    s.refreshStatus.textContent='';
    const updated=await syncProfile(s,true);
    if(!updated||!linkCurrent(s,company)||s.binding?.revision!==revision||s.activeTab!==tab)return;
    const item=s.panels.find(panel=>panel.id===tab);
    if(item?.action)void loadTab(s,item);
  }
  function syncProfile(s,manual=false){
    if(!s.bindingEnabled||s.selectionOnly)return;
    const company=s.binding?.company_id;
    const panelOpen=linkCurrent(s,company);
    if(!profileCurrent(s,company)||(!panelOpen&&(s.multi||!desktopPartner(s)))){clearProfile(s);return;}
    const sameCompany=s.profileCompany===company;
    if(sameCompany&&(!panelOpen||s.profileRequest||(!manual&&!s.refreshProfileOnOpen)))return;
    if(!sameCompany||!manual)clearProfile(s,sameCompany);
    s.profileCompany=company;s.profileBox.hidden=false;
    const read=new AbortController();s.profileRequest=read;syncProfileRefreshButton(s);
    if(s.task){
      s.profileBox.setAttribute('aria-busy','true');
      const spinner=node('i');spinner.className='spinner';spinner.setAttribute('aria-hidden','true');
      s.profileStatus.replaceChildren(spinner,document.createTextNode(t('loading')));
    }
    const active=()=>s.profileRequest===read&&(manual?linkCurrent(s,company):profileCurrent(s,company));
    return request(s.endpoint,s.member,{...s.route,action:'company_profile',...companyContext(s,company)},true,read.signal)
      .then(({company_profile:profile})=>{
        if(!active())return;
        if(profile?.state!=='available'){
          if(!manual||['not_connected','not_linked','not_found'].includes(profile?.state)){
            paintPartner(s,'');s.registrationPhone.textContent=s.balance.textContent='—';
            resetCompanySections(s);
          }
          s.profileStatus.textContent=['not_connected','not_linked'].includes(profile?.state)
            ?linkProblem(profile.state):profileText(profile?.state==='not_found'?'empty':'error');
          if(manual&&s.activeTab!=='main')s.refreshStatus.textContent=s.profileStatus.textContent;
          return;
        }
        s.profileStatus.textContent='';
        paintPartner(s,typeof profile.partner_name==='string'?profile.partner_name.trim():'');
        if(s.closeAction&&(s.actionBinding!==profile.action_binding||
          ['task','credit'].some(kind=>s.actionPermissions?.[kind]!==profile.actions?.[kind])))s.closeAction(false);
        if(!s.closeAction)mountActions(s,company,profile.actions,profile.task_options,profile.action_binding);
        s.registrationPhone.textContent=s.balance.textContent=profileText('empty');
        if(typeof profile.registration_phone==='string')s.registrationPhone.textContent=profile.registration_phone;
        if(Number.isFinite(profile.balance))s.balance.textContent=new Intl.NumberFormat(
          window.tenantI18n?.language||'az',{style:'currency',currency:'AZN'}).format(profile.balance);
        return true;
      },error=>{
        if(!active())return;
        const denied=[401,403].includes(error.status);
        if(!manual||denied||[404,409].includes(error.status)){
          paintPartner(s,'');s.registrationPhone.textContent=s.balance.textContent='—';
          resetCompanySections(s);
        }
        s.profileStatus.textContent=profileText(denied?'denied':'error');
        if(manual&&s.activeTab!=='main')s.refreshStatus.textContent=s.profileStatus.textContent;
      })
      .finally(()=>{if(s.profileRequest===read){s.profileRequest=null;if(s.task)s.profileBox.removeAttribute('aria-busy');syncProfileRefreshButton(s);}});
  }
  const actionLabels={
    ru:['Создать задачу','Начислить кредит','Название','Описание','Проект','Приоритет','Высокий','Обычный','Низкий','Сумма (AZN)','Причина','Подтвердить','Готово','Operator отклонил операцию','Результат не подтверждён. Проверьте историю в Operator перед повтором.','Компания или подключение изменились. Откройте панель заново.'],
    az:['Tapşırıq yarat','Kredit əlavə et','Başlıq','Təsvir','Layihə','Prioritet','Yüksək','Normal','Aşağı','Məbləğ (AZN)','Səbəb','Təsdiqlə','Tamamlandı','Operator əməliyyatı rədd etdi','Nəticə təsdiqlənməyib. Təkrarlamadan əvvəl Operator tarixçəsinə baxın.','Şirkət və ya bağlantı dəyişib. Paneli yenidən açın.'],
    en:['Create task','Add credit','Title','Description','Project','Priority','High','Normal','Low','Amount (AZN)','Reason','Confirm','Completed','Operator rejected the operation','Outcome unconfirmed. Check Operator history before retrying.','The company or connection changed. Reopen the panel.']
  };
  const modalLabels={
    ru:{newTask:'Новая задача',account:'Аккаунт',cancel:'Отмена',back:'Назад',save:'Сохранить'},
    az:{newTask:'Yeni Tapşırıq',account:'Hesab',cancel:'Ləğv et',back:'Geri',save:'Yadda saxla'},
    en:{newTask:'New task',account:'Account',cancel:'Cancel',back:'Back',save:'Save'}
  };
  const unsettledActions=new Map();
  const actionContract=options=>options&&typeof options.account==='string'&&options.account.trim()&&
    Array.isArray(options.projects)&&options.projects.length&&options.projects.every(x=>typeof x==='string'&&x)&&
    Array.isArray(options.priorities)&&options.priorities.length&&options.priorities.every(x=>[2,3,4].includes(x));
  function mountActions(s,company,permissions,taskOptions,binding){
    s.actionPermissions=permissions;s.actionBinding=binding;
    s.taskOptions=taskOptions;
    for(const [kind,id,index] of [['task','tasks',0],['credit','history',1]]){
      const item=s.panels.find(panel=>panel.id===id),host=item.toolbar;
      host.replaceChildren();
      if(permissions?.[kind]!==true||typeof binding!=='string'||!(/^[0-9a-f]{64}$/).test(binding)||
        (kind==='task'&&!actionContract(taskOptions)))continue;
      const trigger=button((actionLabels[window.tenantI18n?.language]||actionLabels.az)[index],
        ()=>openAction(s,company,kind,item,trigger));
      trigger.dataset.companyAction=kind;
      trigger.className='primary';trigger.setAttribute('aria-haspopup','dialog');host.append(trigger);
    }
  }
  function openAction(s,company,kind,item,trigger){
    if(s.closeAction||s.activeTab!==item.id||!linkCurrent(s,company)||s.actionPermissions?.[kind]!==true)return;
    const lang=window.tenantI18n?.language||'az',labels=actionLabels[lang]||actionLabels.az,
      copy=modalLabels[lang]||modalLabels.az,task=kind==='task',options=s.taskOptions,binding=s.actionBinding;
    if(task&&!actionContract(options))return;
    const actionKey=JSON.stringify([s.key,company,kind,binding]);
    const dialog=node('dialog'),header=node('header'),title=node('h2',task?copy.newTask:labels[1]),form=node('form'),
      controls={},status=node('p'),footer=node('footer');
    dialog.dataset.companyActionModal=kind;dialog.className='operator-company-action-modal';
    dialog.setAttribute('aria-labelledby','operatorCompanyActionTitle');dialog.setAttribute('aria-modal','true');
    title.id='operatorCompanyActionTitle';status.setAttribute('role','status');
    const back=button('‹',()=>close());back.className='outline operator-company-action-back';back.setAttribute('aria-label',copy.back);
    header.append(back,title);dialog.append(header,form);
    const field=(parent,key,label,tag,choices)=>{
      const row=node('label',label),input=node(tag);
      if(key)input.required=true;
      if(choices)for(const [value,caption] of choices){const o=node('option',caption);o.value=value;input.append(o);}
      row.append(input);parent.append(row);
      if(key)controls[key]=input;
      return input;
    };
    const companyLabel=node('p',companyName(s.binding));companyLabel.className='operator-company-action-context';form.append(companyLabel);
    if(s.multi&&s.companySet?.can_manage===true&&s.companySet.companies.length>1){
      const chooser=node('label'),label=node('span',companyPickerText('active')),select=node('select');
      label.id='operatorActionCompanyLabel';select.setAttribute('aria-labelledby',label.id);
      fillActiveSelect(select,s);
      select.dataset.actionCompanySelect='';
      select.onchange=()=>{
        const choice=select.value;
        select.value=company;
        void chooseCompany(s,choice);
      };
      chooser.append(label,select);form.append(chooser);
    }
    if(task){
      field(form,'title',labels[2],'input').maxLength=240;
      const row=node('div');row.className='operator-company-action-grid';form.append(row);
      const account=field(row,null,copy.account,'input');account.readOnly=true;account.value=options.account;
      field(row,'priority',labels[5],'select',options.priorities.map(x=>[x,labels[x+4]])).value=String(options.priorities.includes(3)?3:options.priorities[0]);
      field(row,'project',labels[4],'select',[['','—'],...options.projects.map(x=>[x,x])]);
      field(form,'description',labels[3],'textarea').maxLength=8000;
    }else{
      const amount=field(form,'amount',labels[9],'input');
      amount.type='number';amount.min='0.01';amount.step='0.01';amount.max='999999999.99';
      field(form,'info',labels[10],'input').maxLength=500;
    }
    const cancel=button(copy.cancel,()=>close());cancel.className='outline';
    const submit=node('button',task?copy.save:labels[11]);submit.type='submit';submit.className='primary';
    footer.append(cancel,submit);form.append(status,footer);
    const live=()=>s.closeAction===close&&dialog.isConnected&&s.activeTab===item.id&&linkCurrent(s,company)&&s.actionBinding===binding&&s.actionPermissions?.[kind]===true;
    const disable=value=>{for(const el of [...Object.values(controls),submit])el.disabled=value;};
    const formValues=()=>JSON.stringify(Object.values(controls).map(input=>input.value));
    let initialValues=formValues();
    s.confirmActionSwitch=()=>formValues()===initialValues||window.confirm(companyPickerText('discard'));
    function close(restore=true){
      if(s.closeAction!==close)return;
      s.closeAction=null;s.settleAction=null;s.confirmActionSwitch=null;
      if(typeof dialog.close==='function'&&dialog.open)dialog.close();
      dialog.remove();
      if(restore&&trigger.isConnected&&!item.panel.hidden&&linkCurrent(s,company))trigger.focus({preventScroll:true});
    }
    // A transfer/source change or a permission rebind discards the modal;
    // a pending or unconfirmed write can never be restarted by reopening it.
    const existing=unsettledActions.get(actionKey);
    if(existing){disable(true);status.textContent=existing==='unconfirmed'?labels[14]:t('loading');}
    dialog.addEventListener('cancel',event=>{event.preventDefault();close();});
    dialog.addEventListener('click',event=>{if(event.target===dialog)close();});
    dialog.addEventListener('keydown',event=>{
      if(event.key==='Escape'){event.preventDefault();close();return;}
      if(event.key!=='Tab')return;
      const controls=[...dialog.querySelectorAll('button,input,select,textarea')].filter(el=>!el.disabled&&!el.readOnly);
      if(event.shiftKey&&document.activeElement===controls[0]){event.preventDefault();controls.at(-1)?.focus();}
      else if(!event.shiftKey&&document.activeElement===controls.at(-1)){event.preventDefault();controls[0]?.focus();}
    });
    const revision=s.binding?.revision;
    form.onsubmit=async event=>{
      event.preventDefault();
      if(submit.disabled||unsettledActions.has(actionKey)||!live()||!form.reportValidity())return;
      const fields=Object.fromEntries(Object.entries(controls).map(([k,v])=>[k,v.value.trim()]));
      if(task)fields.priority=Number(fields.priority);
      if(!task&&!window.confirm(labels[1]+' · '+companyName(s.binding)+' · '+fields.amount+' AZN?'))return;
      if(!live())return;
      const requestId=crypto.randomUUID();
      unsettledActions.set(actionKey,'pending');disable(true);status.textContent=t('loading');
      let result;
      try{
        result=(await request(s.endpoint+'/action',s.member,{...s.route,...companyContext(s,company),
          expected_binding:binding,kind,fields,request_id:requestId},true)).state;
      }catch(error){result=error.status===409?'stale':[400,403,404].includes(error.status)?'denied':'unconfirmed';}
      if(['done','denied','stale'].includes(result))unsettledActions.delete(actionKey);
      else unsettledActions.set(actionKey,'unconfirmed');
      // A newly opened modal for this same exact route/company/kind may be
      // waiting on our write; never update the old disconnected surface.
      state?.settleAction?.(actionKey,result);embeddedState?.settleAction?.(actionKey,result);
    };
    s.settleAction=(key,result)=>{
      if(key!==actionKey||!live())return;
      const confirmed=result==='done'||result==='denied';
      status.textContent=labels[result==='done'?12:result==='denied'?13:result==='stale'?15:14];
      if(s.multi&&result==='stale'){
        close(false);
        s.status.textContent=labels[15];
        refresh(s,true);
      }
      if(!confirmed)return;
      disable(false);
      if(result==='done'){
        for(const el of Object.values(controls))if(el.tagName!=='SELECT')el.value='';
        initialValues=formValues();
        void loadTab(s,item);
        const loadedRevision=s.profileEpoch;
        if(!task)void request(s.endpoint,s.member,{...s.route,...companyContext(s,company),action:'company_profile'},true)
          .then(({company_profile:p})=>{if(linkCurrent(s,company)&&s.binding?.revision===revision
            &&s.profileEpoch===loadedRevision&&Number.isFinite(p.balance))
            s.balance.textContent=new Intl.NumberFormat(lang,{style:'currency',currency:'AZN'}).format(p.balance);}).catch(()=>{});
      }
    };
    s.closeAction=close;document.body.append(dialog);
    if(typeof dialog.showModal==='function')dialog.showModal();else dialog.setAttribute('open','');
    const first=(task?controls.title:controls.amount);(first.disabled?back:first).focus({preventScroll:true});
  }
  function mountProfile(s){
    s.profileBox=node('div');s.profileBox.dataset.companyProfile='';s.profileBox.hidden=true;
    s.profileStatus=node('p');s.profileStatus.setAttribute('role','status');
    const field=(key)=>{
      const row=node('div'),label=node('small',profileText(key)),value=node('span','—');
      row.append(label,value);s.profileBox.append(row);return {row,label,value};
    };
    const partner=field('partner'),phone=field('phone'),balance=field('balance');
    partner.row.dataset.companyPartner='';partner.row.hidden=true;partner.value.textContent='';
    s.partnerRow=partner.row;s.partnerValue=partner.value;
    s.registrationPhone=phone.value;s.balance=balance.value;
    s.labelProfile=()=>{partner.label.textContent=profileText('partner');phone.label.textContent=profileText('phone');balance.label.textContent=profileText('balance');};
    s.profileBox.append(s.profileStatus);s.main.append(s.profileBox);
  }
  function writePendingClipboard(pending){
    if(typeof window.ClipboardItem!=='function'||typeof navigator.clipboard?.write!=='function')return null;
    const blob=pending.then(url=>new Blob([url],{type:'text/plain'}));
    // Also handle rejection when ClipboardItem/write throws before consuming it.
    void blob.catch(()=>{});
    return navigator.clipboard.write([new window.ClipboardItem({'text/plain':blob})]);
  }
  async function copyPublicLink(s){
    const company=s.binding?.company_id;
    if(!company||!linkCurrent(s,company)||s.linkCopy.disabled)return;
    if(typeof navigator.clipboard?.writeText!=='function'&&
      (typeof window.ClipboardItem!=='function'||typeof navigator.clipboard?.write!=='function')){
      s.linkStatus.textContent=linkText('unsupported');return;
    }
    const read=new AbortController();s.linkRequest=read;s.linkCopy.disabled=true;s.linkStatus.textContent='';
    const active=()=>s.linkRequest===read&&linkCurrent(s,company);
    let received=false;
    const pending=request(s.endpoint+'/public-link',s.member,
      {...s.route,action:'copy_customer_link',...companyContext(s,company)},true,read.signal).then(({public_link:link})=>{
        if(!active())throw Error('stale');
        if(['unconfirmed','not_found','not_connected','not_linked'].includes(link?.state))
          throw Object.assign(Error('unavailable'),{status:404,linkState:link.state});
        if(link?.state!=='available'||typeof link.url!=='string'||!/^https:\/\/1000\.az\/[A-Za-z0-9_-]{6}$/.test(link.url))
          throw Error('unconfirmed');
        received=true;
        s.linkUrl=link.url;s.linkAnchor.href=link.url;s.linkAnchor.textContent=link.url;s.linkAnchor.hidden=false;
        return link.url;
      });
    // Call write in the original gesture. Safari requires this even when the
    // item data itself cannot exist until the verified Operator reply arrives.
    let gestureWrite=null;
    try{gestureWrite=writePendingClipboard(pending);}catch{}
    const wrote=gestureWrite?.then(()=>true,()=>false);
    try{
      const url=await pending;
      if(!active())return;
      const copied=await wrote;
      if(!active())return;
      if(!copied)await navigator.clipboard.writeText(url);
      if(active())s.linkStatus.textContent=linkText('copied');
    }catch(error){
      if(!active())return;
      const problem=error.linkState||(error.status===424?'rejected':error.status===403?'denied':null);
      s.linkStatus.textContent=linkProblem(problem)||linkText(received?'copyError':'error');
    }finally{
      if(s.linkRequest===read){s.linkRequest=null;if(linkCurrent(s,company))s.linkCopy.disabled=false;}
    }
  }
  function mountPublicLink(s){
    s.linkBox=node('div');s.linkBox.dataset.companyPublicLink='';s.linkBox.hidden=true;
    s.linkAnchor=node('a');s.linkAnchor.className='operator-company-public-url';s.linkAnchor.target='_blank';s.linkAnchor.rel='noopener noreferrer';s.linkAnchor.hidden=true;
    s.linkLabel=node('span',linkText('label'));s.linkStatus=node('p');s.linkStatus.setAttribute('role','status');
    s.linkCopy=button('',()=>void copyPublicLink(s));s.linkCopy.className='operator-company-copy-icon';
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('width','17');svg.setAttribute('height','17');
    svg.setAttribute('fill','none');svg.setAttribute('stroke','currentColor');svg.setAttribute('stroke-width','1.7');
    svg.setAttribute('aria-hidden','true');
    const rect=document.createElementNS(svg.namespaceURI,'rect'),path=document.createElementNS(svg.namespaceURI,'path');
    for(const [key,value] of Object.entries({x:8,y:8,width:12,height:12,rx:2}))rect.setAttribute(key,value);
    path.setAttribute('d','M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2');
    svg.append(rect,path);s.linkCopy.append(svg);labelPublicLink(s);
    s.linkBox.append(s.linkLabel,s.linkAnchor,s.linkCopy,s.linkStatus);
    s.panels.find(item=>item.id==='tasks').panel.prepend(s.linkBox);
  }
  function labelPublicLink(s){
    if(!s.linkLabel)return;
    s.linkLabel.textContent=linkText('label');s.linkCopy.title=linkText('copy');
    s.linkCopy.setAttribute('aria-label',linkText('copy'));
  }
  function paint(s,binding){
    if(!current(s))return;
    const same=s.binding?.company_id===binding?.company_id;
    s.binding=s.embedded&&binding&&!binding.company_id?{...binding,can_manage:false}:binding;
    if(same)paintHeader(s);else paintPartner(s,'');
    const name=companyName(binding);
    if(s.task)s.section.removeAttribute('aria-busy');
    s.value.textContent=name||t(binding?'unknown':'unavailable');
    s.value.hidden=s.embedded&&Boolean(binding?.company_id);
    s.value.title=s.value.textContent;
    if(!same||binding?.can_manage!==true||!s.editing)s.reset();
    s.sync();syncPublicLink(s);syncProfile(s);
  }
  function refresh(s=state,keepStatus=false){
    if(!s?.bindingEnabled||!current(s)||s.read||s.writing)return;
    if(s.multi)return panelOpen(s)?refreshCompanySet(s,keepStatus):undefined;
    const read=new AbortController();s.read=read;
    void request(s.endpoint,s.member,s.route,false,read.signal)
      .then(payload=>{if(s.read===read)paint(s,payload.binding);},error=>{
        if(s.read===read&&(!s.binding||[401,403,404,409].includes(error.status)))paint(s,null);
      }).finally(()=>{if(s.read===read)s.read=null;});
  }
  async function changeBinding(s,fields){
    if(!current(s)||s.writing||s.binding?.can_manage!==true||
        (fields.operator_account&&s.binding.can_search_operator!==true))return;
    const expected_company_id=s.binding.company_id||null;
    let recheck=false;
    s.writing=true;clearPublicLink(s);clearProfile(s);s.read?.abort();s.read=null;s.cancelSearch();s.sync();
    s.status.textContent=t('loading');
    try{
      const selection={...s.route,...fields,expected_company_id};
      const {binding}=await request(s.endpoint,s.member,selection,true);
      if(!current(s))return;
      if(!binding||(fields.company_id===null?binding.company_id:!binding.company_id))throw Error(t('error'));
      s.reset();s.status.textContent='';paint(s,binding);
      if(current(s))void s.onChanged?.(binding);
    }catch(error){
      if(current(s)){
        recheck=[401,403,404,409].includes(error.status);
        if(recheck&&expected_company_id)s.reset();
        s.status.textContent=error.message&&error.message!==t('error')?error.message:(fields.operator_account?copy('bindError'):t('error'));
      }
    }finally{
      s.writing=false;
      if(current(s)){s.sync();if(recheck)refresh(s);else{syncPublicLink(s);syncProfile(s);}}
    }
  }
  function mountEditor(s){
    const panel=node('div'),label=node('label',t('label')),field=node('span'),input=node('input'),results=node('div');
    panel.id='operatorDialogueCompanyPicker';
    panel.setAttribute('role','search');panel.setAttribute('aria-labelledby','operatorDialogueCompanySearchLabel');
    panel.setAttribute('data-form-type','other');label.id='operatorDialogueCompanySearchLabel';
    label.htmlFor=input.id='operatorDialogueCompanySearch';field.className='operator-company-link-row';
    input.type='search';input.maxLength=180;input.autocomplete='off';input.readOnly=true;
    input.setAttribute('data-search-input','');input.setAttribute('data-lpignore','true');input.setAttribute('data-1p-ignore','true');
    input.setAttribute('data-bwignore','true');input.setAttribute('data-form-type','other');
    input.setAttribute('autocapitalize','none');input.setAttribute('autocorrect','off');input.spellcheck=false;
    let editingValue='';
    const restoreTypedValue=()=>{if(input.value!==editingValue)input.value=editingValue;};
    const primeInput=()=>{
      if(!active()||(!s.embedded&&!s.section.closest('dialog')?.open)||s.writing||s.binding?.can_manage!==true)return;
      restoreTypedValue();input.readOnly=false;
    };
    // Like other app searches, remain read-only while idle. This control owns
    // readOnly because it must additionally enforce exact-route write access.
    input.addEventListener('pointerdown',primeInput);
    input.addEventListener('focus',primeInput);
    input.addEventListener('blur',()=>{input.readOnly=true;restoreTypedValue();});
    input.addEventListener('change',restoreTypedValue);
    input.addEventListener('animationstart',event=>{if(event.animationName==='operatorCompanyAutofill')restoreTypedValue();});
    const unlink=button('×',()=>{
      if(!active()||s.writing||s.binding?.can_manage!==true)return;
      input.focus({preventScroll:true});primeInput();editingValue=input.value='';schedule();
    });
    unlink.className='operator-company-unlink';unlink.title=t('remove');unlink.setAttribute('aria-label',t('remove'));
    unlink.onpointerdown=event=>event.preventDefault();
    field.append(input,unlink);panel.append(label,field);
    results.className='operator-dialog-company-results';
    const operatorRows=node('div'),operatorStatus=node('p');
    operatorRows.dataset.operatorAccountResults='';
    operatorStatus.setAttribute('role','status');
    results.append(operatorRows,operatorStatus);
    const suggestions=node('div');suggestions.className='operator-company-suggestions';suggestions.hidden=true;
    suggestions.id='operatorDialogueCompanySuggestions';suggestions.append(results);panel.append(suggestions);
    panel.addEventListener('focusout',event=>{
      if(panel.contains(event.relatedTarget)||!active()||s.writing||!s.editing)return;
      const confirmText=s.task?({ru:'Снять привязку компании с этой задачи?',az:'Tapşırığın şirkətlə əlaqəsini silmək istəyirsiniz?',en:'Remove the company link from this task?'}[window.tenantI18n?.language]||'Tapşırığın şirkətlə əlaqəsini silmək istəyirsiniz?'):s.deal?({ru:'Снять привязку компании с этой сделки?',az:'Sövdələşmənin şirkətlə əlaqəsini silmək istəyirsiniz?',en:'Remove the company link from this deal?'}[window.tenantI18n?.language]||'Sövdələşmənin şirkətlə əlaqəsini silmək istəyirsiniz?'):t('confirm');
      if(!input.value.trim()&&s.binding?.company_id&&s.binding.can_unlink!==false&&window.confirm(confirmText)){
        void changeBinding(s,{company_id:null});
      }else{s.reset();s.sync();}
    });
    s.main.append(panel);
    let serial=0,timer=null,search=null,composing=false;
    const active=()=>current(s)&&panel.isConnected;
    s.cancelSearch=()=>{serial++;clearTimeout(timer);timer=null;search?.abort();search=null;};
    const clearResults=()=>{
      s.cancelSearch();operatorRows.replaceChildren();
      operatorStatus.textContent='';
    };
    s.reset=()=>{
      clearResults();suggestions.hidden=true;
      s.editing=false;editingValue=input.value=companyName(s.binding);
    };
    s.sync=()=>{
      const allowed=s.binding?.can_manage===true;
      input.readOnly=!allowed||s.writing||document.activeElement!==input;
      const hint=allowed?'search':s.binding===undefined?'loading':s.binding?'restricted':'unavailable';
      input.placeholder=t(hint);
      input.title=allowed?'':input.placeholder;
      unlink.hidden=!allowed||s.binding.can_unlink===false||!s.binding.company_id||!input.value;
      unlink.disabled=s.writing;
      for(const result of results.querySelectorAll('button'))result.disabled=s.writing;
    };
    function render(rows,items){
      rows.replaceChildren();
      for(const [label,fields] of items){
        const result=button('',()=>{if(active()&&result.isConnected)void changeBinding(s,fields);});
        result.onpointerdown=event=>event.preventDefault();
        result.append(node('strong',label));
        rows.append(result);
      }
    }
    async function find(term,seq){
      if(!active()||seq!==serial||s.writing)return;
      const query=term.slice(0,120);
      search=new AbortController();const {signal}=search;
      if(s.binding?.can_search_operator!==true){operatorStatus.textContent=t('restricted');return;}
      operatorStatus.textContent=t('loading');
      try{
        const payload=await request(s.endpoint,s.member,{...s.route,operator_search:query},true,signal);
        if(!active()||seq!==serial)return;
        if(!Array.isArray(payload.accounts))throw Error('invalid account list');
        const accounts=[...new Set(payload.accounts
          .map(row=>row?.account).filter(value=>typeof value==='string'&&value.trim()&&value.length<=120))].slice(0,5);
        render(operatorRows,accounts.map(account=>[account.startsWith('@')?account:'@'+account,
          {operator_account:account,selection_search:query}]));
        operatorStatus.textContent=accounts.length?'':copy('empty');
      }catch(error){if(active()&&seq===serial)operatorStatus.textContent=[401,403,424].includes(error.status)?profileText('denied'):copy('error');}
    }
    function schedule(){
      if(!active()||s.writing||input.readOnly)return;
      clearResults();s.status.textContent='';
      const query=input.value.trim();
      s.editing=true;
      suggestions.hidden=[...query].length<2||composing||!s.editing;
      s.sync();
      if(!suggestions.hidden){
        const seq=serial;
        timer=setTimeout(()=>void find(query,seq),300);
      }
    }
    input.oninput=event=>{
      // Autofill/replacement events are not company searches. Keep the last
      // manually edited value; do not send injected text to either endpoint.
      const typed=event.inputType||'';
      if(input.readOnly||document.activeElement!==input||
         !(/^(?:insert(?:Text|CompositionText|FromPaste|FromDrop)|delete[A-Za-z]+|history(?:Undo|Redo))$/.test(typed))){
        restoreTypedValue();return;
      }
      editingValue=input.value;schedule();
    };
    input.oncompositionstart=()=>{if(!input.readOnly){composing=true;schedule();}};
    input.oncompositionend=()=>{if(!input.readOnly&&composing){composing=false;editingValue=input.value;schedule();}};
    input.onkeydown=event=>{
      if(event.key==='ArrowDown'&&results.querySelector('button')){
        event.preventDefault();results.querySelector('button').focus();
      }else if(event.key==='Enter')event.preventDefault();
    };
    s.sync();
  }
  const companyPickerLabels={
    ru:{companies:'Компании',active:'Активная компания',choose:'Выберите активную компанию',
      search:'Поиск компаний',add:'Добавить компанию',empty:'Компании не найдены.',hint:'Введите минимум два символа.',
      unknown:'Компании ещё не привязаны.',remove:'Отвязать компанию',retry:'Повторить',
      discard:'При смене компании несохранённые данные формы будут сброшены. Продолжить?',
      changed:'Связь с активной компанией изменилась. Форма закрыта.'},
    az:{companies:'Şirkətlər',active:'Aktiv şirkət',choose:'Aktiv şirkəti seçin',
      search:'Şirkət axtarışı',add:'Şirkət əlavə et',empty:'Şirkət tapılmadı.',hint:'Ən azı iki simvol yazın.',
      unknown:'Hələ şirkət bağlanmayıb.',remove:'Şirkətin əlaqəsini sil',retry:'Təkrar et',
      discard:'Şirkəti dəyişəndə formadakı saxlanılmamış məlumatlar itəcək. Davam edilsin?',
      changed:'Aktiv şirkətin əlaqəsi dəyişdi. Forma bağlandı.'},
    en:{companies:'Companies',active:'Active company',choose:'Select the active company',
      search:'Search companies',add:'Add company',empty:'No companies found.',hint:'Enter at least two characters.',
      unknown:'No companies linked yet.',remove:'Unlink company',retry:'Retry',
      discard:'Switching companies will discard the unsaved form. Continue?',
      changed:'The active company link changed. The form was closed.'}
  };
  const companyPickerText=key=>(companyPickerLabels[window.tenantI18n?.language]||companyPickerLabels.az)[key];

  function fillActiveSelect(select,s){
    const placeholder=node('option',companyPickerText('choose'));placeholder.value='';placeholder.disabled=true;
    const companies=s.companySet?.companies||[];
    select.replaceChildren(placeholder);
    for(const company of companies){
      const option=node('option',company.name);option.value=company.id;select.append(option);
    }
    select.value=s.companySet?.active_company_id||'';
    select.disabled=s.writing||companies.length<=1;
  }

  function paintCompanySet(s,data){
    if(!current(s)||!panelOpen(s))return;
    if(!Array.isArray(data?.companies))throw Error(t('error'));
    const picked=data.companies.find(company=>company.id===data.active_company_id);
    const changed=s.binding===undefined||s.binding?.company_id!==picked?.id||s.binding?.revision!==picked?.revision;
    const changedWithForm=changed&&s.closeAction;
    s.companySet=data;
    s.binding=picked?{company_id:picked.id,company_name:picked.name,revision:picked.revision,
      linked_on_source:picked.linked_on_source}:null;
    if(changed){
      clearPublicLink(s);clearProfile(s);
      if(changedWithForm)s.status.textContent=companyPickerText('changed');
    }
    const name=companyName(s.binding);
    s.value.hidden=false;
    updateText(s.value,name||companyPickerText(data.companies.length?'choose':'unknown'));
    paintHeader(s);s.sync();syncProfile(s);syncPublicLink(s);
    const item=s.panels.find(panel=>panel.id===s.activeTab);
    if(item.action&&(changed||!picked||!item.body.firstChild))void loadTab(s,item);
  }

  function setError(s,error){
    s.status.textContent=error.message||t('error');
    const retryButton=button(companyPickerText('retry'),()=>refresh(s));
    retryButton.className='outline';s.status.append(' ',retryButton);
  }

  async function refreshCompanySet(s,keepStatus){
    const read=new AbortController();s.read=read;
    const live=()=>s.read===read&&current(s)&&panelOpen(s);
    if(!s.companySet)s.status.textContent=t('loading');
    try{
      let data, normalError;
      try{({company_set:data}=await request(s.endpoint,s.member,{...s.route,company_set:1},false,read.signal));}
      catch(error){normalError=error;if(!s.caseId||![403,404].includes(error.status))throw error;}
      let caseRead=false;
      if(s.caseId&&(!data||data.can_manage!==true)){
        try{({company_set:data}=await request(s.endpoint,s.member,{...s.route,company_set:1,case_id:s.caseId},false,read.signal));caseRead=true;}
        catch(error){if(!data)throw normalError||error;}
      }
      if(!live())return;
      s.caseRead=caseRead;
      if(!keepStatus)s.status.textContent='';
      paintCompanySet(s,data);
      return {route:s.route,name:companyName(s.binding)};
    }catch(error){
      if(!live())return;
      if([401,403,404].includes(error.status)){
        paintCompanySet(s,{companies:[],can_manage:false});
        s.value.hidden=true;
      }else if(!s.companySet)s.value.hidden=true;
      setError(s,error);
      return false;
    }finally{if(s.read===read)s.read=null;}
  }

  async function changeCompanySet(s,fields,{membership=false,afterSave}={}){
    if(!current(s)||!panelOpen(s)||s.writing||(membership&&s.companySet?.can_manage!==true))return;
    const panelEpoch=s.panelEpoch;
    const live=()=>current(s)&&panelOpen(s)&&s.panelEpoch===panelEpoch;
    s.read?.abort();s.read=null;s.writing=true;s.cancelSearch();
    clearPublicLink(s);clearProfile(s);s.sync();s.status.textContent=t('loading');
    let recheck=false,completed=false;
    try{
      const {company_set:data}=await request(s.endpoint,s.member,{...s.route,company_set:true,...fields},true);
      if(!Array.isArray(data?.companies))throw Error(t('error'));
      const active=data.companies.find(company=>company.id===data.active_company_id);
      s.onCompanySetChanged?.(active?.name||'');
      if(!live())return;
      s.writing=false;s.status.textContent='';s.reset();paintCompanySet(s,data);
      afterSave?.();
      completed=true;
    }catch(error){
      if(live()){
        setError(s,error);
        recheck=[401,403,404,409].includes(error.status);
      }
    }finally{
      s.writing=false;
      if(current(s)){
        s.sync();
        const queued=s.queuedCompanyChoice;
        s.queuedCompanyChoice=null;
        if(completed&&live()&&queued&&s.companySet?.can_manage===true&&
          s.companySet.companies.some(company=>company.id===queued.company)){
          void chooseCompany(s,queued.company,queued.afterSave);
          return;
        }
        if(recheck||!live())refresh(s,recheck);
        else if(s.binding?.company_id&&!s.profileCompany){
          syncProfile(s);syncPublicLink(s);
          const item=s.panels.find(panel=>panel.id===s.activeTab);
          if(item.action)void loadTab(s,item);
        }
      }
    }
  }

  function chooseCompany(s,company,afterSave){
    if(!company||(!s.caseRead&&s.companySet?.can_manage!==true)||s.confirmActionSwitch?.()===false)return;
    if(s.caseRead){paintCompanySet(s,{...s.companySet,active_company_id:company});afterSave?.();return;}
    if(s.writing){s.queuedCompanyChoice={company,afterSave};return;}
    return changeCompanySet(s,{action:'select_company',company_id:company},{afterSave});
  }

  function mountCompanySet(s){
    const panel=node('div'),label=node('span'),field=node('div'),chips=node('div');
    const list=node('div'),search=node('textarea'),results=node('div'),notice=node('p');
    panel.dataset.companySetPicker='';panel.className='operator-company-set-picker';
    field.className='operator-company-set-field';chips.className='operator-company-set-chips';
    label.id='operatorCompanySetLabel';panel.setAttribute('aria-labelledby',label.id);panel.setAttribute('role','group');
    list.id='operatorCompanySetSearch';search.setAttribute('aria-controls',list.id);
    field.append(chips,search);
    // Chrome treats the username-like input as a credential target even with
    // autocomplete=off. This is a one-line search textarea, not a login field.
    search.setAttribute('role','searchbox');search.setAttribute('aria-multiline','false');
    search.rows=1;search.wrap='off';search.autocomplete='off';search.maxLength=120;search.spellcheck=false;
    search.setAttribute('inputmode','search');search.setAttribute('enterkeyhint','search');
    search.setAttribute('autocapitalize','none');search.setAttribute('autocorrect','off');
    search.setAttribute('data-bwignore','true');
    search.setAttribute('data-lpignore','true');search.setAttribute('data-1p-ignore','true');
    search.setAttribute('data-form-type','other');notice.setAttribute('role','status');
    list.className='operator-company-set-options';list.append(results,notice);
    const heading=node('div');heading.className='operator-company-set-heading';heading.append(label);
    const refresh=button('',()=>void refreshCompanyDetails(s));refresh.className='operator-company-profile-refresh';
    refresh.innerHTML='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 4v5h-5M4 20v-5h5M5 10a7 7 0 0 1 12-4l3 3M4 15l3 3a7 7 0 0 0 12-4"/></svg>';
    s.profileRefresh=refresh;s.refreshStatus=node('p');s.refreshStatus.className='operator-company-link-status';s.refreshStatus.setAttribute('role','status');
    heading.append(refresh);
    panel.append(heading,field,list,s.refreshStatus);s.section.insertBefore(panel,s.main);panel.after(s.status);

    let timer=null,searchRequest=null,typedValue='';
    const restoreTypedValue=()=>{if(search.value!==typedValue)search.value=typedValue;};
    const valid=()=>current(s)&&panelOpen(s);
    s.cancelSearch=()=>{clearTimeout(timer);timer=null;searchRequest?.abort();searchRequest=null;};
    function closeSearch(){
      list.hidden=true;s.cancelSearch();typedValue=search.value='';results.replaceChildren();notice.textContent='';
    }
    panel.addEventListener('keydown',event=>{
      if(event.key==='Escape'&&!list.hidden){event.stopPropagation();event.preventDefault();search.focus();closeSearch();}
      if(event.target===search&&event.key==='Enter')event.preventDefault();
      if(event.target===search&&event.key==='ArrowDown'&&results.firstElementChild){event.preventDefault();results.firstElementChild.focus();}
    });
    panel.addEventListener('focusout',event=>{
      if(event.relatedTarget&&!panel.contains(event.relatedTarget))closeSearch();
    });
    s.reset=closeSearch;
    s.labelPicker=()=>{
      label.textContent=companyPickerText('companies');
      const refreshLabel={ru:'Обновить данные компании',az:'Şirkət məlumatlarını yenilə',en:'Refresh company data'}[window.tenantI18n?.language]||'Şirkət məlumatlarını yenilə';
      refresh.setAttribute('aria-label',refreshLabel);refresh.title=refreshLabel;
      search.placeholder=companyPickerText('add');
      search.setAttribute('aria-label',companyPickerText('search'));s.sync();
    };
    s.sync=()=>{
      syncProfileRefreshButton(s);
      const editing=s.companySet?.can_manage===true&&!s.writing;
      search.disabled=!editing;
      if(!editing&&!list.hidden&&!s.writing)closeSearch();
      // Mount runs during history refreshes as well as user navigation.
      // A confirmed unchanged company set must retain the actual controls.
      const signature=JSON.stringify([window.tenantI18n?.language,editing,s.caseRead,s.companySet?.can_manage,
        s.companySet?.active_company_id,(s.companySet?.companies||[]).map(company=>[company.id,company.name,company.revision,company.linked_on_source])]);
      if(s.chipSignature===signature)return;
      s.chipSignature=signature;
      const focusedCompany=document.activeElement?.dataset.companyChoice;
      let focusAfterSync;
      chips.replaceChildren();
      for(const company of s.companySet?.companies||[]){
        const active=company.id===s.companySet.active_company_id;
        const chip=node('span'),name=button(company.name,()=>{
          void chooseCompany(s,company.id,()=>chips.querySelector('[aria-pressed=true]')?.focus());
        });
        chip.toggleAttribute('data-active',active);name.setAttribute('aria-pressed',String(active));
        name.className='operator-company-set-name';name.disabled=s.companySet?.can_manage!==true&&!s.caseRead;
        name.dataset.companyChoice=company.id;
        if(company.id===focusedCompany&&!name.disabled)focusAfterSync=name;
        chip.className='operator-company-set-chip';chip.append(name);
        if(s.companySet.can_manage&&company.linked_on_source!==false){
          const remove=button('×',()=>{
            if(company.id===s.binding?.company_id&&s.confirmActionSwitch?.()===false)return;
            void changeCompanySet(s,{action:'remove_company',company_id:company.id,revision:company.revision},
              {membership:true,afterSave:()=>search.focus()});
          });
          remove.disabled=!editing;remove.setAttribute('aria-label',companyPickerText('remove')+' '+company.name);
          chip.append(remove);
        }
        chips.append(chip);
      }
      focusAfterSync?.focus({preventScroll:true});
    };
    async function find(term){
      const read=new AbortController();searchRequest=read;
      const searchIsCurrent=()=>searchRequest===read&&valid()&&!list.hidden&&!s.writing;
      const external=s.companySet.can_search_operator;
      try{
        const fields=external?{operator_search:term}:{action:'search_companies',search:term};
        const found=await request(s.endpoint,s.member,{...s.route,company_set:true,...fields},true,read.signal);
        if(!searchIsCurrent())return;
        const matches=external?(found.accounts||[]).filter(row=>!s.companySet.companies.some(c=>c.id===row.id)).map(row=>({
          name:row.account,fields:{operator_account:row.account,selection_search:term}
        })):(found.companies||[]).filter(row=>!s.companySet.companies.some(c=>c.id===row.id)).map(row=>({
          name:row.name,fields:{action:'add_crm_company',company_id:row.id}
        }));
        for(const match of matches)results.append(button(match.name,()=>{
          void changeCompanySet(s,match.fields,{membership:true,afterSave:()=>search.focus()});
        }));
        notice.textContent=matches.length?'':companyPickerText('empty');
      }catch(error){if(searchIsCurrent())notice.textContent=error.message||t('error');}
      finally{if(searchRequest===read)searchRequest=null;}
    }
    function schedule(){
      s.cancelSearch();results.replaceChildren();notice.textContent='';
      const term=typedValue.trim();
      if(!valid()||s.writing||!s.companySet?.can_manage)return;
      list.hidden=false;
      if([...term].length<2){notice.textContent=companyPickerText('hint');return;}
      notice.textContent=t('loading');timer=setTimeout(()=>void find(term),300);
    }
    search.addEventListener('focus',()=>{restoreTypedValue();schedule();});
    search.addEventListener('blur',restoreTypedValue);
    search.addEventListener('beforeinput',event=>{
      if(['insertReplacementText','insertLineBreak','insertParagraph'].includes(event.inputType)){event.preventDefault();restoreTypedValue();return;}
      if(!event.isComposing)restoreTypedValue();
    });
    search.addEventListener('compositionstart',restoreTypedValue);
    const acceptSearch=event=>{
      if(event.isComposing)return;
      if(!event.isTrusted||event.inputType==='insertReplacementText'||document.activeElement!==search||!valid()){
        restoreTypedValue();return;
      }
      typedValue=search.value.replace(/[\r\n]+/g,' ').slice(0,120);restoreTypedValue();schedule();
    };
    search.addEventListener('input',acceptSearch);
    search.addEventListener('compositionend',acceptSearch);
    closeSearch();s.labelPicker();
  }

  function mount({host,nameHost,partnerHost,route,member,isCurrent,onChanged,deal=false,onClear,caseId=null,
      embedded=false,visible=true,crmEnabled=false,casesEnabled=false,bindingEnabled=true,multiCompany=false,
      selectionOnly=false,zernio=false,task=false,order=false,onCrmOpen,onCrmClear,onCompanySetChanged}){
    const existing=task?taskState:embedded?embeddedState:state;
    const validRoute=order?route?.order_id:task?['native','kommo'].includes(route?.source)&&route.task_id:deal?['native','kommo'].includes(route?.source)&&route.deal_id
      :route?.provider&&route.lead_id&&typeof route.conversation_id==='string'&&typeof route.channel_id==='string'
        &&(route.provider!=='connect'||route.channel_id&&route.conversation_id);
    if(!host?.isConnected||!validRoute||zernio&&(!selectionOnly||deal||route.provider!=='tiktok')
        ||!member?.tenant_id||member?.telegram_id==null||!isCurrent()){if(existing)clear(existing);return;}
    const exact=order?{order_id:String(route.order_id)}:task?{source:route.source,task_id:String(route.task_id)}:deal?{source:route.source,deal_id:String(route.deal_id)}:{provider:String(route.provider),lead_id:String(route.lead_id),
      channel_id:route.channel_id,conversation_id:route.conversation_id};
    const multi=multiCompany&&bindingEnabled&&!deal;
    const key=JSON.stringify([String(member.tenant_id),String(member.telegram_id),exact,embedded,crmEnabled,casesEnabled,bindingEnabled,multi,caseId,selectionOnly,zernio]);
    const snapshot=bindingEnabled&&!multi?route.company_binding:undefined;
    const lifecycle=JSON.stringify([route.lifecycle?.state,route.lifecycle?.operator_id]);
    if(existing?.key===key){
      const s=existing;
      s.isCurrent=isCurrent;s.onChanged=onChanged;s.onCompanySetChanged=onCompanySetChanged;s.onCrmOpen=onCrmOpen;s.onCrmClear=onCrmClear;s.member=member;
      if(visible&&s.section.parentElement!==host)host.append(s.section);
      headerHosts.set(s.section,{nameHost,partnerHost});
      attachTabs(s);if(s.bindingEnabled){labelPublicLink(s);s.labelProfile?.();}s.labelTabs();
      if(s.lifecycle!==lifecycle){s.lifecycle=lifecycle;clearProfile(s);if(s.multi)refresh(s);}
      if(snapshot!==undefined&&snapshot!==s.snapshot&&!s.writing){
        s.snapshot=snapshot;s.read?.abort();s.read=null;paint(s,snapshot);
      }else{paintHeader(s);if(s.bindingEnabled){s.sync();syncProfile(s);}}
      return s.handle;
    }
    if(existing)clear(existing);
    const section=node('div'),value=node('span',t(bindingEnabled?'loading':'unavailable')),status=node('p');
    headerHosts.set(section,{nameHost,partnerHost});
    section.dataset.operatorDialogCompany='';
    value.dataset.companyValue='';value.setAttribute('role','status');value.setAttribute('aria-live','polite');
    status.className='operator-company-link-status';status.setAttribute('role','status');
    const initialCompanyName=String(route.dialog_company_name||'').trim();
    const s={section,value,status,member,isCurrent,onChanged,onClear,deal,task,order,embedded,crmEnabled,casesEnabled,bindingEnabled,multi,selectionOnly,
      onCrmOpen,onCrmClear,onCompanySetChanged,endpoint:order?orderEndpoint:task?taskEndpoint:zernio?zernioEndpoint:deal?dealEndpoint:endpoint,
      route:exact,key,snapshot,lifecycle,caseId,caseRead:false,initialCompanyName,read:null,panelEpoch:0};
    if(task){
      taskState=s;
      s.handle={destroy:()=>clear(s)};
      section.classList.add('operator-task-company');
      section.setAttribute('aria-busy','true');
      const busy=node('i');busy.className='spinner';busy.setAttribute('aria-hidden','true');
      value.prepend(busy);
    }else if(embedded){
      embeddedState=s;
      s.handle={
        setVisible(next){
          if(!current(s))return;
          if(next){if(!section.isConnected)host.append(section);}
          else if(section.isConnected){s.reset?.();s.closeAction?.(false);section.remove();}
        },
        refreshActiveCompany:()=>refreshActiveCompany(s,true),
        clear:()=>clear(s)
      };
    }else state=s;
    if(visible)host.append(section);
    mountOperatorTabs(s);s.main.append(value,status);
    if(bindingEnabled){
      if(multi)mountCompanySet(s);else mountEditor(s);
      if(!selectionOnly){mountProfile(s);if(!task&&!order)mountPublicLink(s);}
    }
    if(casesEnabled)mountCases(s);
    paintHeader(s);
    if(bindingEnabled){if(snapshot!==undefined)paint(s,snapshot);else refresh(s);}
    return s.handle;
  }
  function attachDeal({host,source,id,member,isCurrent,order=false,onChanged}){
    const card=host?.closest('.modal');
    if(!card||!host.isConnected||!member?.tenant_id||member.telegram_id==null)return;
    const lang=window.tenantI18n?.language;
    const title=({ru:'Компания Operator',en:'Operator company',az:'Operator şirkəti'}[lang]||'Operator şirkəti');
    const closeText=({ru:'Закрыть',en:'Close',az:'Bağla'}[lang]||'Bağla');
    const route=order?{order_id:String(id)}:{source,deal_id:String(id)};
    const trigger=button(title,open);
    trigger.className='outline';trigger.dataset[order?'orderOperatorCompany':'dealOperatorCompany']='';
    trigger.setAttribute('aria-haspopup','dialog');
    host.append(trigger);
    let panel=null;
    const showName=binding=>{const name=companyName(binding);trigger.textContent=name?title+' · '+name:title;};
    const read=new AbortController();
    const closePanel=()=>{
      if(!panel)return;
      const closing=panel;panel=null;
      if(closing.open)closing.close();
      closing.remove();
      if(isCurrent())trigger.focus();
    };
    const watch=new MutationObserver(()=>{
      if(host.isConnected&&isCurrent())return;
      watch.disconnect();read.abort();
      if(panel?.contains(state?.section))clear();else closePanel();
    });
    watch.observe(card,{attributes:true,attributeFilter:['class','data-revision','data-type'],childList:true,subtree:true});
    void request(order?orderEndpoint:dealEndpoint,member,route,false,read.signal).then(({binding})=>{
      if(!read.signal.aborted&&isCurrent())showName(binding);
    }).catch(()=>{});
    function open(){
      if(panel||!isCurrent())return;
      read.abort();
      panel=node('dialog');panel.className='operator-deal-company-panel';
      panel.setAttribute('aria-label',title);
      const header=node('header');header.className='operator-client-panel-header';
      const close=button('×',()=>panel.close());close.setAttribute('aria-label',closeText);close.autofocus=true;
      const content=node('div');content.className='operator-deal-company-body';
      header.append(close);panel.append(header,content);card.querySelector('.modal-card').append(panel);
      const active=panel;
      active.addEventListener('close',()=>{if(active.contains(state?.section))clear();else if(panel===active)closePanel();});
      active.showModal();
      mount({host:content,route,member,isCurrent:()=>active.open&&isCurrent(),deal:!order,order,onClear:closePanel,onChanged:binding=>{showName(binding);onChanged?.(binding);}});
    }
    return {destroy(){
      read.abort();watch.disconnect();
      if(panel?.contains(state?.section))clear();else closePanel();
      trigger.remove();
    }};
  }
  const style=node('style');
  style.textContent=`
    .operator-task-company [aria-busy=true] .spinner,.operator-task-company[aria-busy=true] .spinner{display:inline-block;margin-inline-end:6px}
    .operator-deal-company-panel{position:fixed;box-sizing:border-box;inset:0;width:min(540px,calc(100% - 24px));max-width:none;max-height:min(760px,calc(100dvh - 24px));padding:0;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);overflow:auto;overscroll-behavior:contain}
    .operator-deal-company-panel::backdrop{background:#0006}
    .operator-deal-company-panel>.operator-client-panel-header{position:sticky;top:0;z-index:2;display:flex;align-items:center;background:var(--card);border-bottom:1px solid var(--line)}
    .operator-deal-company-panel>.operator-client-panel-header>button{order:1;min-width:40px;min-height:40px;padding:0;background:none;color:var(--ink);border:0;font-size:20px}
    .operator-deal-company-body{padding:12px 14px;min-width:0;overflow-wrap:anywhere}
    [data-operator-dialog-company]{min-width:0;color:var(--ink)}
    #operatorCompanyView-main:not([hidden]){display:grid;gap:7px;min-width:0}
    [data-dialog-active-cases]{min-width:0;border-top:1px solid var(--line);margin-top:6px;padding-top:10px}
    [data-dialog-active-cases] h3{margin:0 0 8px;font-size:14px}
    [data-dialog-active-cases] p{margin:0;color:var(--muted);font-size:13px}

    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) [role=tabpanel][hidden]{display:none!important}
    dialog:is(#operatorCompanyPanel,.operator-deal-company-panel) > .operator-client-panel-header{min-width:0;gap:6px;padding-block:4px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-tabs{display:flex;align-items:center;flex:1 1 0;gap:2px;min-width:0;overflow-x:auto;scrollbar-width:none;overscroll-behavior-inline:contain}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-tabs::-webkit-scrollbar{display:none}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-tabs button{flex:none;border:0;border-radius:0;min-height:32px;padding:0 5px;background:transparent;font-size:13px;white-space:nowrap;overflow-wrap:normal}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-tabs button[aria-selected=true]{color:var(--brand);box-shadow:inset 0 -2px var(--brand)}
    dialog:is(#operatorCompanyPanel,.operator-deal-company-panel)>.operator-client-panel-header{box-sizing:border-box;height:60px;min-height:60px;padding:0 8px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-tabs{height:100%;align-items:stretch}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-tabs button{height:100%;min-height:0}
    #taskFlowCard .operator-task-company .operator-company-tabs{gap:8px;min-height:44px;flex:1 1 auto}
    #taskFlowCard .operator-task-company .operator-company-tabs button{height:auto;min-height:44px;padding:0 12px;font-size:15px;font-weight:500}
    @media(max-width:639px){#taskFlowCard .operator-task-company .operator-company-tabs button{padding-inline:10px;font-size:14px}}

    @media(max-width:900px){dialog:is(#operatorCompanyPanel,.operator-deal-company-panel)>.operator-client-panel-header{height:56px;min-height:56px;padding:0 4px}}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-section-list{display:grid;gap:6px;list-style:none;padding:0;margin:0}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-section-list li{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,auto);align-items:start;gap:8px;padding:8px;border:1px solid var(--line);border-radius:8px;background:var(--card);font-size:14px;line-height:1.35;overflow-wrap:anywhere}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-section-list li>div{min-width:0;display:grid;gap:3px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-section-list small{color:var(--muted);font-size:12px;line-height:1.35}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-badge{justify-self:start;border-radius:6px;padding:3px 6px;font-size:12px;line-height:1.35;background:var(--paper);color:var(--ink);border:1px solid var(--line)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-badge[data-tone=success]{color:#114d30;background:#dcf5e6;border-color:#a5d7ba}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-badge[data-tone=progress]{color:#234680;background:#e5edff;border-color:#b6c9f0}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-badge[data-tone=danger]{color:#7b282e;background:#fce5e5;border-color:#e5b4b8}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-badge[data-tone=pending]{color:#644713;background:#fff0d0;border-color:#e8cca0}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) [data-company-actions]{display:flex;justify-content:flex-start;margin-block-end:8px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-pagination{display:flex;align-items:center;justify-content:center;gap:8px;padding-block-start:10px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-pagination button{min-width:40px}
    .operator-company-action-modal{position:fixed;inset:0;margin:auto;height:fit-content;box-sizing:border-box;max-width:calc(100vw - 24px);max-height:calc(100dvh - 24px);width:min(700px,100%);padding:0;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:14px;box-shadow:0 18px 56px #0005;overflow:auto;overscroll-behavior:contain}
    .operator-company-action-modal[data-company-action-modal=credit]{width:min(400px,100%)}
    .operator-company-action-modal::backdrop{background:#071d1688}
    .operator-company-action-modal header,.operator-company-action-modal footer{display:flex;align-items:center;gap:10px}
    .operator-company-action-modal header{padding:12px 16px;border-block-end:1px solid var(--line)}
    .operator-company-action-modal h2{margin:0;font-size:1.08rem}
    .operator-company-action-modal form{display:grid;gap:12px;padding:16px}
    .operator-company-action-modal footer{justify-content:flex-end}
    .operator-company-action-modal button{min-height:40px}
    .operator-company-action-modal .operator-company-action-back{min-width:40px}
    .operator-company-action-modal label{display:grid;gap:4px;font-size:.86rem;min-width:0}
    .operator-company-action-modal :is(input,select,textarea){box-sizing:border-box;width:100%;min-width:0;min-height:40px;margin:0;padding:10px 12px;border:1px solid var(--line);border-color:color-mix(in srgb,var(--line) 55%,var(--muted) 45%);border-radius:9px;background:var(--card);color:var(--ink);font:inherit;line-height:1.4}
    .operator-company-action-modal :is(input,select,textarea):focus{border-color:var(--brand);outline:1px solid transparent;outline-offset:2px;box-shadow:none}
    @media(forced-colors:active){.operator-company-action-modal :is(input,select,textarea):focus{outline-color:Highlight}}
    .operator-company-action-modal textarea{min-height:150px;resize:vertical}
    .operator-company-action-modal input[readonly]{background:var(--paper);color:var(--muted)}
    .operator-company-action-modal .operator-company-action-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,.7fr) minmax(0,1fr);gap:10px}
    .operator-company-action-modal p{margin:0;overflow-wrap:anywhere}
    .operator-company-action-modal [role=status]:empty{display:none}
    /* Match the native CRM Tasks card while keeping the credit dialog unchanged. */
    dialog.operator-company-action-modal[data-company-action-modal=task]{width:min(600px,calc(100vw - 24px));border-radius:18px;box-shadow:0 24px 80px #00170d55}
    .operator-company-action-modal[data-company-action-modal=task] h2{font-size:20px}
    .operator-company-action-modal[data-company-action-modal=task] form{gap:16px;padding:18px 22px 22px}
    .operator-company-action-modal[data-company-action-modal=task] label{gap:7px;font-size:14px}
    .operator-company-action-modal[data-company-action-modal=task] :is(input,select,textarea){min-height:44px;padding:11px 12px}
    .operator-company-action-modal[data-company-action-modal=task] input[readonly]{background:var(--paper);color:var(--muted)}
    .operator-company-action-modal[data-company-action-modal=task] textarea{min-height:150px}
    .operator-company-action-modal[data-company-action-modal=task] footer{gap:9px;margin-top:2px;padding-top:14px;border-top:1px solid var(--line)}
    .operator-company-action-modal[data-company-action-modal=task] footer button{min-height:44px}
    @media(max-width:639px){
      .operator-company-action-modal[data-company-action-modal=task] form{padding:16px}
      .operator-company-action-modal[data-company-action-modal=task] :is(input,select,textarea){font-size:16px}
      .operator-company-action-modal[data-company-action-modal=task] footer{display:grid;grid-template-columns:minmax(0,1fr);justify-content:stretch}
      .operator-company-action-modal[data-company-action-modal=task] footer button{width:100%}
    }
    @media(max-width:600px){.operator-company-action-modal .operator-company-action-grid{grid-template-columns:minmax(0,1fr)}.operator-company-action-modal input,.operator-company-action-modal select,.operator-company-action-modal textarea{font-size:16px}}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history{min-width:0;overflow:hidden;border:1px solid var(--line);border-radius:9px;background:var(--card);font-size:13px;--payment-credit:#14543b;--payment-credit-bg:#e3f6ec;--payment-expense:#7c2932;--payment-expense-bg:#fcebed}
    html[data-app-theme=dark] :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history{--payment-credit:#87d9af;--payment-credit-bg:#203d31;--payment-expense:#ffadb5;--payment-expense-bg:#4b282f}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-intro{padding:9px 10px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-intro h3{margin:0;font-size:14px;line-height:1.3}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-intro p{margin:3px 0 0;color:var(--muted);font-size:12px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history table{box-sizing:border-box;width:100%;table-layout:fixed;border-collapse:collapse;margin:0}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history :is(th,td){padding:7px 8px;text-align:start;border-block-start:1px solid var(--line);background:transparent;overflow-wrap:anywhere;vertical-align:middle;line-height:1.35}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history th{color:var(--muted);font-weight:600;background:var(--paper)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history :is(th,td):last-child{text-align:end;width:43%}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-kind{box-sizing:border-box;display:inline-flex;align-items:center;gap:3px;max-width:100%;padding:2px 5px;border-radius:999px;background:var(--paper);color:var(--ink);font-size:12px;font-weight:600}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-kind>span{min-width:0;overflow-wrap:anywhere}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-kind svg{width:12px;height:12px;flex:none}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-kind[data-kind=credit]{color:var(--payment-credit);background:var(--payment-credit-bg)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-kind[data-kind=expense]{color:var(--payment-expense);background:var(--payment-expense-bg)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history :is(time,small){display:block;margin-block-start:3px;color:var(--muted);font-size:12px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-section-amount{text-align:end;font-weight:600;font-variant-numeric:tabular-nums}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-section-amount[data-positive-credit]{color:var(--payment-credit)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-payment-history .operator-company-pagination{padding:8px;border-block-start:1px solid var(--line)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) [role=tabpanel]>p{overflow-wrap:anywhere}
    #operatorDialogueCompanyPicker [hidden]{display:none!important}
    #operatorDialogueCompanyPicker{display:grid;gap:5px;min-width:0}
    #operatorDialogueCompanyPicker .operator-company-suggestions{display:grid;gap:6px;min-width:0;padding:4px;border:1px solid var(--line);border-radius:8px;background:var(--card)}
    #operatorDialogueCompanyPicker [role=status]{margin:0;color:var(--muted);font-size:.75rem}
    #operatorDialogueCompanyPicker [role=status]:empty,#operatorDialogueCompanyPicker .operator-dialog-company-results>div:empty{display:none}
    #operatorDialogueCompanyPicker .operator-dialog-company-results{display:grid;gap:4px;max-height:clamp(112px,35dvh,205px);overflow:auto;overscroll-behavior:auto}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) #operatorDialogueCompanyPicker .operator-dialog-company-results button{display:block;width:100%;min-height:36px;text-align:start;border:0;color:inherit;background:var(--card)}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) #operatorDialogueCompanyPicker .operator-dialog-company-results button:hover{background:var(--paper)}
    .operator-company-set-picker,.operator-company-set-options{display:grid;gap:6px;min-width:0}
    .operator-company-set-picker{margin-block:0 8px}
    .operator-company-set-heading{display:flex;align-items:center;justify-content:space-between;gap:6px;min-height:28px}
    [data-company-set-picker] .operator-company-profile-refresh{display:grid;place-items:center;min-width:28px;width:28px;min-height:28px;height:28px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--muted)}
    [data-company-set-picker] .operator-company-profile-refresh[hidden]{display:none}
    [data-company-set-picker] .operator-company-profile-refresh[aria-disabled=true]{opacity:.6;cursor:default}
    [data-company-set-picker] .operator-company-profile-refresh[aria-disabled=false]:hover{background:var(--paper);color:var(--ink)}
    [data-company-set-picker] .operator-company-profile-refresh[data-refreshing] svg{animation:operatorCompanyRefresh .8s linear infinite}
    @keyframes operatorCompanyRefresh{to{transform:rotate(360deg)}}
    @media(prefers-reduced-motion:reduce){[data-company-set-picker] .operator-company-profile-refresh[data-refreshing] svg{animation:none}}
    .operator-company-set-field,.operator-company-set-options{box-sizing:border-box;border:1px solid var(--line);border-radius:12px;background:var(--paper,var(--card))}
    .operator-company-set-field{display:flex;align-items:center;flex-wrap:wrap;gap:6px;padding:6px 8px}
    .operator-company-set-field:focus-within{border-color:var(--brand);outline:1px solid var(--brand)}
    .operator-company-set-chips{display:contents}
    .operator-company-set-options[hidden]{display:none!important}
    .operator-company-set-chip{display:inline-flex;align-items:center;max-width:100%;border:1px solid var(--line);border-radius:8px;color:var(--muted);background:var(--card)}
    .operator-company-set-chip[data-active]{border-color:var(--brand);color:var(--ink);background:color-mix(in srgb,var(--brand) 24%,var(--card))}
    :is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-chip button{min-height:32px;padding:2px 7px;border:0;box-shadow:none;background:transparent;color:inherit}
    :is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-chip button[aria-pressed=true]{font-weight:650}
    :is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-name{min-width:0;overflow-wrap:anywhere;text-align:start}
    :is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-chip button:not(.operator-company-set-name){flex:none;min-width:30px}
    :is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-field textarea[role=searchbox]{flex:1 1 120px;width:0;min-width:0;min-height:32px;height:32px;margin:0;padding:0 3px;border:0;outline:0;box-shadow:none;background:transparent;resize:none;white-space:nowrap;overflow:hidden;font:inherit;line-height:32px}
    @media(max-width:900px){:is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-chip button,:is(#operatorCompanyPanel,#supportCompanyHost,.operator-task-company) .operator-company-set-field textarea[role=searchbox]{min-height:40px;height:40px;line-height:40px}}
    .operator-company-set-options{padding:6px}
    .operator-company-set-options:has(>div:empty){background:transparent;border:0;padding:0 3px}
    .operator-company-set-options>p{margin:0;color:var(--muted);font-size:.8rem}
    .operator-company-set-options>div:not(:empty){display:grid;gap:4px;max-height:190px;overflow:auto}
    .operator-company-set-options>p:empty{display:none!important}
    .operator-company-set-options button{text-align:start}
    .operator-company-link-row{position:relative;display:block;min-width:0}
    [data-operator-dialog-company] [data-company-value]{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) #operatorDialogueCompanySearch{padding-inline-end:32px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) #operatorDialogueCompanySearch::-webkit-search-cancel-button{display:none}
    @keyframes operatorCompanyAutofill{from{opacity:1}to{opacity:1}}
    #operatorDialogueCompanySearch:autofill{animation:operatorCompanyAutofill .01s}
    #operatorDialogueCompanySearch:-webkit-autofill{animation:operatorCompanyAutofill .01s}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-unlink{display:inline-grid;position:absolute;inset-inline-end:3px;top:50%;transform:translateY(-50%);place-items:center;width:26px;min-height:26px;padding:0;border:0;background:transparent;color:var(--muted);font-size:18px}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-unlink[hidden],.operator-company-link-status:empty{display:none}
    .operator-company-link-status{margin:0;color:var(--muted);font-size:.75rem}
    [data-company-profile]>div{display:grid;gap:3px;padding:7px 0;border-block-start:1px solid var(--line)}
    [data-company-profile]>[data-company-partner][hidden]{display:none}
    @media(min-width:901px){[data-company-profile]>[data-company-partner]:not(.operator-deal-company-panel [data-company-partner]){display:none}}
    [data-company-profile] small,[data-company-profile]>p{color:var(--muted);font-size:12px;line-height:1.35}
    [data-company-profile]>p{margin:0}
    [data-company-profile][hidden],[data-company-profile]>p:empty,[data-company-actions]:empty{display:none!important}
    .operator-case-progress-toggle{width:fit-content;min-width:0;max-width:100%;padding:0;border:0;background:none;color:var(--brand);text-align:start;overflow-wrap:anywhere;white-space:normal}
    [data-case-progress]{box-sizing:border-box;position:fixed;inset:auto;z-index:40;margin:0;width:min(320px,calc(100vw - 16px));max-height:calc(100dvh - 16px);overflow:auto;overscroll-behavior:contain;padding:12px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);box-shadow:0 8px 26px #0003;overflow-wrap:anywhere}
    [data-case-progress]>header{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:5px}
    [data-case-progress]>header>button{display:grid;place-items:center;width:28px;height:28px;padding:0;border:0;background:none;color:var(--muted);font-size:20px;line-height:1}
    [data-case-progress] ol{list-style:none;margin:5px 0;padding:0}
    [data-case-progress] ol>li{padding:2px 0}
    [data-case-progress] time{color:var(--muted)}
    [data-company-public-link]{display:grid;grid-template-columns:minmax(0,1fr) 36px;align-items:center;gap:4px 8px;border-block-start:1px solid var(--line);padding-block-start:8px}
    [data-company-public-link][hidden],[data-company-public-link] button[hidden],
    [data-company-public-link] p:empty{display:none!important}
    [data-company-public-link] p{grid-column:1/-1;margin:0;color:var(--muted);font-size:12px;line-height:1.35}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-public-url{grid-column:1;min-width:0;overflow:hidden;color:var(--brand);font-size:13px;line-height:1.35;text-overflow:ellipsis;white-space:nowrap}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-public-url[hidden]{display:none!important}
    :is(#operatorCompanyPanel,.operator-deal-company-panel,#supportCompanyHost,.operator-task-company) .operator-company-copy-icon{grid-column:2;display:grid;place-items:center;width:36px;min-width:36px;height:36px;min-height:36px;padding:0}
  `;document.head.append(style);
  for(const event of ['tenant-auth-invalid','tenant-auth-pending'])document.addEventListener(event,()=>{
    clear();if(embeddedState)clear(embeddedState);if(taskState)clear(taskState);
  });
  for(const event of ['tenant-chat-open','tenant-chat-close'])document.addEventListener(event,()=>{if(!state?.deal)clear();});
  document.addEventListener('tenant-profile',event=>{
    const next=event.detail?.member,caps=event.detail?.capabilities;
    for(const s of [state,embeddedState,taskState].filter(Boolean)){
      if((s.bindingEnabled&&!s.task&&!s.order&&caps?.[s.deal?'deal_operator_company':'dialog_company_binding']!==true)||
          (s.multi&&caps?.dialog_company_set!==true)||
          (s.casesEnabled&&(caps?.support?.view??caps?.modules?.support)!==true)||!next?.active||
          String(next.tenant_id)!==String(s.member.tenant_id)||String(next.telegram_id)!==String(s.member.telegram_id))clear(s);
    }
  });
  document.addEventListener('tenant-view',event=>{
    if(state?.deal||event.detail?.view!=='dialogs')clear();
    if(embeddedState&&event.detail?.view!=='support')clear(embeddedState);
    if(taskState&&event.detail?.view!=='tasks')clear(taskState);
  });
  document.addEventListener('tenant-language',()=>{
    for(const s of [state,embeddedState,taskState].filter(Boolean)){
      s.labelTabs();
      if(s.bindingEnabled){s.labelProfile?.();labelPublicLink(s);s.labelPicker?.();}
    }
  });
  document.addEventListener('tenant-dialog-reauthorized',()=>{
    void refreshCases(state,true);
    if(!state?.deal&&state?.snapshot===undefined)refresh();
  });
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden)cancelCaseRead(state?.cases);
    else if(!window.tenantRequestCoordinator)void refreshCases(state,true);
  });
  window.addEventListener('focus',()=>{if(!window.tenantRequestCoordinator)void refreshCases(state,true);});
  document.addEventListener('tenant-support-changed',()=>{
    if(!state?.cases)return;
    state.cases.dirty=true;
    void refreshCases();
  });
  function refreshActiveCompany(s,force=false){
    if(!s?.multi||!current(s)||!panelOpen(s))return;
    if(s.writing)return false;
    if(force&&s.read){s.read.abort();s.read=null;}
    return refresh(s);
  }
  window.tenantTaskCompanyTab={mount(host,{source,row,scope,isCurrent,onSaved}){
    if(!host?.isConnected||!isCurrent()||!['native','kommo'].includes(source))return;
    return mount({host,task:true,route:{source,task_id:row.id},
      member:{tenant_id:scope.expected_tenant_id,telegram_id:scope.expected_user_id},isCurrent,onChanged:onSaved});
  }};
  window.tenantDialogueCompany={mount,attachDeal,clear,refresh,closePicker(){state?.reset?.();state?.sync?.();},
    refreshActiveCompany(force=false){return refreshActiveCompany(state,force);},
    refreshPublicLink(force=false){void refreshCases();if(state?.bindingEnabled){if(state.multi){refresh(state);return;}syncPublicLink(state,force);syncProfile(state);}},
    hidePublicLink(){
      if(state?.cases){closeCaseProgress(state);state.cases.dirty=true;cancelCaseRead(state.cases);}
      if(!state?.bindingEnabled)return;
      clearPublicLink(state);
      if(state.multi){
        state.panelEpoch++;state.read?.abort();state.read=null;state.companySet=null;state.binding=undefined;state.status.textContent='';
        state.reset();state.sync();clearProfile(state);
      }else if(desktopPartner(state)){
        resetCompanySections(state);
        state.refreshProfileOnOpen=!state.profileRequest;
      }else clearProfile(state);
    }
  };
})();
