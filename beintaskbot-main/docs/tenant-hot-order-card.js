/* Order cards use the CRM directories and the authorized deal-dialog list. */
(() => {
  const copy=()=>({
    ru:{order:'Заказ',create:'Новый заказ',retry:'Проверить сохранение',main:'Данные заказа',contact:'Клиент',company:'Компания',deal:'Сделка',dialog:'Диалог',complete:'Выполнено',
      price:'Цена заказа',reward:'Вознаграждение',description:'Описание',responsible:'Ответственный',unassigned:'Не назначен',chooseService:'Выбрать услугу',products:'Товары',due:'Дата исполнения',claim:'Взять в работу',claimUnavailable:'Для принятия заказа нужны право на услугу и доступ к назначению.',cancelOrder:'Отменить заказ',deleteOrder:'Удалить',deleteConfirm:'Удалить заказ из списка? История и начисления сохранятся.',openDeal:'Открыть сделку',commands:'Действия заказа',productsPending:'Товары пока недоступны.',
      normal:'Обычный',urgent:'Срочный',phone:'Телефон',address:'Адрес',service:'Услуга',status:'Статус',
      open:'Открыт',claimed:'В работе',submitted:'На согласовании',completed:'Завершён',cancelled:'Отменён',
      search:'Найти',attach:'Прикрепить',remove:'Убрать',none:'Нет связанной записи',noDialogs:'Нет доступных диалогов',
      choose:'Выберите запись',required:'Прикрепите клиента или компанию из CRM.',
      save:'Сохранить',cancel:'Отмена',close:'Закрыть',loading:'Загрузка…',error:'Не удалось получить данные.'},
    az:{order:'Sifariş',create:'Yeni sifariş',retry:'Eyni sorğunu yoxla',main:'Sifariş məlumatları',contact:'Müştəri',company:'Şirkət',deal:'Sövdələşmə',dialog:'Dialoq',complete:'Tamamlandı',
      price:'Sifarişin qiyməti',reward:'Mükafat',description:'Təsvir',responsible:'Məsul şəxs',unassigned:'Təyin edilməyib',chooseService:'Xidmət seçin',products:'Məhsullar',due:'İcra tarixi',claim:'İşə götür',claimUnavailable:'Sifarişi qəbul etmək üçün xidmət və təyinat üzrə icazəniz olmalıdır.',cancelOrder:'Sifarişi ləğv et',deleteOrder:'Sil',deleteConfirm:'Sifariş siyahıdan silinsin? Tarixçə və hesablanmış məbləğlər saxlanacaq.',openDeal:'Sövdələşməni aç',commands:'Sifariş əməliyyatları',productsPending:'Məhsullar hələ əlçatan deyil.',
      normal:'Normal',urgent:'Təcili',phone:'Telefon',address:'Ünvan',service:'Xidmət',status:'Status',
      open:'Açıq',claimed:'İcradadır',submitted:'Təsdiq gözləyir',completed:'Tamamlanıb',cancelled:'Ləğv edilib',
      search:'Axtar',attach:'Bağla',remove:'Ayır',none:'Bağlı qeyd yoxdur',noDialogs:'Əlçatan dialoq yoxdur',
      choose:'Qeyd seçin',required:'CRM-dən müştəri və ya şirkət seçin.',
      save:'Saxla',cancel:'Ləğv et',close:'Bağla',loading:'Yüklənir…',error:'Məlumat alınmadı.'},
    en:{order:'Order',create:'New order',retry:'Check previous save',main:'Order details',contact:'Customer',company:'Company',deal:'Deal',dialog:'Conversation',complete:'Complete',
      price:'Order price',reward:'Reward',description:'Description',responsible:'Responsible',unassigned:'Unassigned',chooseService:'Select a service',products:'Products',due:'Due date',claim:'Take in progress',claimUnavailable:'Taking this order requires permission for the service and assignment.',cancelOrder:'Cancel order',deleteOrder:'Delete',deleteConfirm:'Delete the order from the list? History and recorded credits will be kept.',openDeal:'Open deal',commands:'Order actions',productsPending:'Products are not available yet.',
      normal:'Normal',urgent:'Urgent',phone:'Phone',address:'Address',service:'Service',status:'Status',
      open:'Open',claimed:'In progress',submitted:'Pending approval',completed:'Completed',cancelled:'Cancelled',
      search:'Find',attach:'Link',remove:'Remove',none:'No linked record',noDialogs:'No accessible conversations',
      choose:'Select a record',required:'Link a CRM contact or company.',save:'Save',
      cancel:'Cancel',close:'Close',loading:'Loading…',error:'Unable to load data.'}
  })[window.tenantI18n?.language || 'az'];
  const node=(tag,text,className)=>{
    const item=document.createElement(tag);
    if(text!==undefined)item.textContent=text;
    if(className)item.className=className;
    return item;
  };
  const button=(title,click,kind='outline')=>{
    const item=node('button',title,kind);item.type='button';item.onclick=click;return item;
  };
  const amount=value=>value==null||value===''?'—':value+' AZN';
  const field=(name,content)=>{
    const box=node('div',undefined,'task-detail-field');box.append(node('b',name),content);return box;
  };
  const contextURL=(url,fields,query={})=>url+'?'+new URLSearchParams({...fields,...query});
  async function request(url,data,options={}) {
    const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...options,...(data?{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})});
    const body=await response.json();
    if(!response.ok||!body.success)throw Object.assign(Error(body.error||copy().error),{status:response.status});
    return body;
  }
  const dealRoute=row=>row.source==='kommo'?
    window.tenantContactsBridge?.openLegacyDeal(row.id):window.tenantContactsBridge?.openEntity('deal',row.id);
  const crmRoute=(kind,row)=>kind==='deal'?dealRoute(row):window.tenantContactsBridge?.openEntity(kind,row.id);
  async function choices(kind, fields, search){
    const get=path=>request(contextURL(path,fields,{search,limit:'30'}));
    if(kind==='contact')return (await get('/api/platform/crm/native/contacts')).data.map(
      row=>({id:row.id,label:row.display_name,detail:row.phone,phone:row.phone}));
    const outcomes=await Promise.allSettled([get('/api/platform/crm/native/deals'),get('/api/platform/crm/deals')]);
    if(outcomes.every(item=>item.status==='rejected'))throw outcomes[0].reason;
    return outcomes.flatMap((item,index)=>item.status==='fulfilled'?(item.value.deals||[]).map(row=>({
      id:String(index?row.kommo_lead_id:row.id),source:index?'kommo':'native',
      label:row.title||row.name,detail:index?'Kommo':'BeinOne'
    })):[]);
  }
  function createFields({fields,current,initial={},locked=false,dealLocked=false,onRelated,onChange=()=>{}}) {
    const c=copy(),root=node('div',undefined,'task-detail-fields'), selection={...initial}, changed=new Set();
    const editors={};
    let frozen=locked;
    const price=node('input');
    price.name='order_price';price.inputMode='decimal';price.maxLength=15;price.placeholder='0.00';
    price.value=initial.price??'';price.disabled=frozen;price.setAttribute('aria-label',c.price+' (AZN)');
    const priceLabel=node('label',undefined,'task-detail-field');
    priceLabel.append(node('b',c.price+' (AZN)'),price);
    root.append(priceLabel);
    for(const kind of ['contact','deal']){
      const area=node('div',undefined,'order-relation'), label=c[kind];
      let sequence=0;
      function render(){
        ++sequence;area.replaceChildren();
        const row=selection[kind];
        if(row) {
          const title=row.label||(kind==='deal'?c.deal+' · '+row.id.slice(0,8):label);
          area.append(onRelated?button(title,()=>onRelated(kind,row),'order-link'):node('span',title));
          if(!frozen&&!(kind==='deal'&&dealLocked))area.append(button(c.remove,()=>{
            selection[kind]=null;changed.add(kind);render();onChange();
          },'order-link'));
        } else if(!frozen&&!(kind==='deal'&&dealLocked)){
          area.append(button(c.attach+' · '+label,showPicker));
        } else area.append(node('span',c.none,'sub'));
      }
      function showPicker(){
        const input=node('input'), select=node('select'), notice=node('p',undefined,'sub');
        input.type='search';input.maxLength=120;input.placeholder=c.search+' · '+label;
        select.setAttribute('aria-label',c.choose+' · '+label);
        notice.setAttribute('role','status');
        let options=[];
        const choose=button(c.attach,()=>{
          if(!current()||!select.value)return;
          selection[kind]=options[Number(select.value)-1];changed.add(kind);render();
          onChange();
          if(kind==='deal'){
            const attached=selection.deal;
            void request(contextURL('/api/platform/hot-orders',fields,{
              relation:'deal',source:attached.source,deal_id:attached.id
            })).then(result=>{
              if(!current()||selection.deal!==attached||frozen)return;
              if(!price.value)price.value=result.budget??'';
              for(const key of ['contact','company'])if(result[key]&&!selection[key]&&!changed.has(key)){
                selection[key]=result[key];changed.add(key);editors[key]?.();
              }
              onChange();
            }).catch(()=>{});
          }
        });
        choose.disabled=true;
        const find=button(c.search,async()=>{
          const token=++sequence;choose.disabled=true;select.replaceChildren();notice.textContent=c.loading;
          try {
            options=await choices(kind,fields,input.value.trim());
            if(!current()||token!==sequence||!area.contains(select))return;
            select.append(new Option(c.choose,''));
            options.forEach((row,i)=>select.append(new Option(
              [row.label,row.detail,row.id.slice(0,8)].filter(Boolean).join(' · '),String(i+1))));
            notice.textContent=options.length?'':c.none;
          } catch(error) {if(current()&&token===sequence)notice.textContent=error.message;}
        });
        input.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();find.click();}};
        select.onchange=()=>{choose.disabled=!select.value;};
        area.replaceChildren(input,find,select,choose,button(c.cancel,render),notice);input.focus();
      }
      render();editors[kind]=render;root.append(field(label,area));
    }
    return {root,priceLabel,selected:kind=>selection[kind],setLocked(value){
      frozen=value;price.disabled=value;Object.values(editors).forEach(render=>render());
    },read(){
      const customer={};
      for(const kind of ['contact','company'])if(selection[kind])customer[kind+'_id']=selection[kind].id;
      const deal=selection.deal;
      return {price:price.value.trim().replace(',','.'),customer,
        customerChanged:changed.has('contact')||changed.has('company'),
        deal:deal?{source:deal.source,id:deal.id}:null,dealChanged:changed.has('deal'),
        label:selection.contact?.label||selection.company?.label||''};
    }};
  }
  let modal, lifetime, epoch=0, saving=false, identity='', operatorCompany;
  const profileScope=data=>JSON.stringify([data.member?.tenant_id,data.member?.telegram_id,data.member?.active,data.member?.role,data.member?.permissions,data.role_permissions,data.capabilities?.hot_orders,data.capabilities?.modules?.hot_orders]);
  const style=node('style',`
    #hotOrderCard{z-index:45}
    #hotOrderCard[data-from-deal]{z-index:260}
    #hotOrderCard .crm-modal-card{overflow:hidden}
    #hotOrderCard .modal-head{align-items:center;flex:none}
    #hotOrderCard .task-card-heading{display:flex;align-items:center;gap:9px;min-width:0;flex-wrap:wrap}
    #hotOrderCard .order-panel{min-height:0;overflow-x:hidden;overflow-y:auto;scrollbar-width:thin}
    #hotOrderCard .order-status select{appearance:none}
    #hotOrderCard .order-status select:disabled{opacity:1}
    #hotOrderCard .order-status{background:none;border:1px solid var(--line)}
    #hotOrderCard .order-status:has(select:enabled)::after{content:'⌄';margin-inline-start:4px;pointer-events:none}
    html[data-app-theme=dark] #hotOrderCard :is(.deal-linked-dialog-sidebar,.deal-linked-dialog-main,.deal-linked-dialog-body,.deal-archive-transcript,.operator-chat-history){
      background-color:var(--card);color:var(--ink)
    }
    html[data-app-theme=dark] #hotOrderCard .deal-linked-dialog-sidebar{background-image:none}
    #hotOrderCard .order-panel:not([data-order-dialog-pane]){scrollbar-width:none}
    #hotOrderCard .order-panel[hidden],#hotOrderCard .notice:empty{display:none}
    #hotOrderCard form{margin:0}
    #hotOrderCard .task-detail-fields{grid-template-columns:repeat(2,minmax(0,1fr));gap:9px 14px}
    #hotOrderCard .order-command-menu{position:relative}
    #hotOrderCard .order-command-menu>summary{cursor:pointer;padding:8px;list-style:none}
    #hotOrderCard .order-command-menu>div{position:absolute;z-index:4;inset-inline-end:0;min-width:max-content;
      display:grid;gap:4px;padding:8px;border:1px solid var(--line);border-radius:8px;background:var(--card)}
    #hotOrderCard [data-order-dialog-pane]:not([hidden]){display:flex;flex:1;flex-direction:column;overflow:hidden}
    #hotOrderCard .task-card-heading h2{margin:0}
    #hotOrderCard .order-tabbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;flex:none;
      margin-bottom:16px;border-bottom:1px solid var(--line)}
    #hotOrderCard #hotOrderTabs:not([hidden]){flex:1 1 auto;min-width:0;margin:0;border-bottom:0}
    #hotOrderCard .order-reward{margin-inline-start:auto;padding-inline:6px;font-size:.875rem;text-align:end;white-space:nowrap}
    #hotOrderCard .task-detail-field input{box-sizing:border-box;width:100%;min-width:0;height:40px}
    #hotOrderCard .task-detail-completion-native>[data-order-claim]::before{content:none}
    #hotOrderCard .task-detail-field,#hotOrderCard .task-detail-description{display:block;margin:0}
    #hotOrderCard .task-detail-description{margin-top:12px}
    #hotOrderCard .task-detail-field b,#hotOrderCard .task-detail-description b{margin-bottom:5px}
    #hotOrderCard .task-detail-field :is(div,input,select){min-height:40px;padding:9px 10px}
    #hotOrderCard .task-detail-field input:disabled{background:var(--paper);opacity:1}
    #hotOrderCard .task-detail-description textarea{display:block;min-height:62px;height:auto;resize:vertical;field-sizing:content;max-height:none}
    #hotOrderCard .order-relation{display:flex;align-items:center;justify-content:space-between;gap:5px;flex-wrap:wrap}
    #hotOrderCard .order-relation:has(select){display:grid}
    #hotOrderCard .order-link{margin:0;padding:0;min-height:20px;border:0;background:none;box-shadow:none;
      color:var(--app-accent,#007fbd);font:inherit;text-decoration:underline;text-align:start;overflow-wrap:anywhere}
    #hotOrderCard .order-relation button:not(.order-link){min-height:20px;padding:0 4px}
    @media(max-width:560px){
      #hotOrderCard .crm-modal-card{padding:14px}
      #hotOrderCard .task-detail-fields{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}
      #hotOrderCard .order-relation>button:not(.order-link){width:100%;min-height:42px;white-space:normal;overflow-wrap:normal;word-break:normal}
      #hotOrderCard .task-detail-field :is(div,input,select){padding:6px;min-height:34px}
      #hotOrderCard .task-detail-description textarea{min-height:60px}
      #hotOrderCard .task-detail-field b,#hotOrderCard .task-detail-description b{font-size:12px}
    }
    @media(max-width:639px){
      #hotOrderCard #hotOrderTabs:not([hidden]){display:grid;grid-template-columns:repeat(3,minmax(0,1fr));overflow:visible}
      #hotOrderCard #hotOrderTabs button{box-sizing:border-box;width:100%;min-width:0;min-height:44px;padding:6px 8px;
        white-space:normal;overflow-wrap:normal;word-break:normal;text-align:center}
    }
  `);
  document.head.append(style);
  function close(){
    if(saving)return;
    epoch++;lifetime?.abort();operatorCompany?.destroy();operatorCompany=null;modal?.remove();modal=null;
  }
  async function open(id,options){
    if(saving)return;
    close();
    const version=epoch,c=copy(),fields=options.fields,creation=options.creation;
    identity=profileScope(window.tenantProfileSnapshot||{member:options.member,capabilities:options.capabilities});
    const alive=()=>version===epoch && options.current();
    modal=node('div',undefined,'modal crm-modal task-flow-modal show');
    modal.id='hotOrderCard';
    if(creation?.fromDeal)modal.dataset.fromDeal='';
    lifetime=new AbortController();
    const shell=node('section',undefined,'modal-card crm-modal-card'), head=node('div',undefined,'modal-head');
    shell.setAttribute('role','dialog');shell.setAttribute('aria-modal','true');
    const title=creation?c.create:c.order+' #'+id.slice(0,8);
    shell.setAttribute('aria-label',title);
    const heading=node('div',undefined,'task-card-heading'), actions=node('div',undefined,'crm-header-actions');
    const save=button(c.save,null,'primary'),dismiss=button(c.close,close);
    save.type='submit';save.setAttribute('form','hotOrderEdit');save.dataset.crmHeaderSave='';save.hidden=true;
    dismiss.dataset.crmHeaderClose='';
    const statusSelect=node('select'),menu=node('details',undefined,'order-command-menu'),menuItems=node('div');
    const summary=node('summary','⋯');summary.setAttribute('aria-label',c.commands);
    menu.append(summary,menuItems);menu.hidden=true;
    statusSelect.setAttribute('aria-label',c.status);statusSelect.disabled=true;
    const stateBadge=node('span',undefined,'order-status');
    stateBadge.classList.add('task-priority-badge');
    stateBadge.append(statusSelect);
    heading.append(node('h2',title),stateBadge);actions.append(menu,save,dismiss);head.append(heading,actions);
    const tabs=node('div',undefined,'task-detail-tabs'), main=node('div',undefined,'order-panel'),
      panel=node('div',undefined,'order-panel'),products=node('div',c.productsPending,'order-panel'), status=node('p',c.loading,'notice show');
    main.tabIndex=0;
    panel.dataset.orderDialogPane='';panel.classList.add('deal-linked-dialog');products.hidden=true;products.setAttribute('role','tabpanel');
    tabs.id='hotOrderTabs';tabs.setAttribute('role','tablist');main.setAttribute('role','tabpanel');
    panel.setAttribute('role','tabpanel');panel.hidden=true;status.setAttribute('role','status');
    const tabbar=node('div',undefined,'order-tabbar'),reward=node('span',undefined,'order-reward');
    tabbar.append(tabs,reward);
    shell.append(head,tabbar,status,main,panel,products);modal.append(shell);document.body.append(modal);
    modal.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.target.closest('dialog[open]')){event.preventDefault();close();}});
    let detail, relations, page='main', pending=creation?.pending, dialogue, isDirty=()=>false, readVersion=0;
    lifetime.signal.addEventListener('abort',()=>dialogue?.dispose(),{once:true});
    const endpoint='/api/platform/hot-orders';
    function related(kind,row){
      if(kind==='contact')return window.tenantContactsDirectory?.openNative(row.id,{push:false,isCurrent:alive});
      close();return crmRoute(kind,row);
    }
    async function loadDialogs(signal){
      const deal=detail.deal;
      const reads=[];
      const query={signal};
      if(deal)reads.push(request(contextURL('/api/platform/ai/dialogs/for-deal',fields,
        {source:deal.source,deal_id:deal.id}),null,query).then(payload=>payload.result||{}));
      if(id&&(detail.contact||detail.company))reads.push(request(contextURL(endpoint,fields,
        {relation:'customer_dialogs',order_id:id}),null,query).then(payload=>({dialogs:payload.dialogs})));
      const results=await Promise.allSettled(reads);
      const sessionError=results.find(result=>result.status==='rejected'&&[401,409].includes(result.reason?.status));
      if(sessionError)throw sessionError.reason;
      if(results.length&&results.every(result=>result.status==='rejected'))throw results[0].reason;
      const routes=new Map();
      for(const result of results)if(result.status==='fulfilled')for(const row of result.value.dialogs||[]){
        // Kommo history can be identified by lead ID even without a conversation ID.
        const key=JSON.stringify([row.provider,String(row.channel_id??''),String(row.conversation_id??''),String(row.lead_id??0)]);
        if(!routes.has(key))routes.set(key,row);
      }
      return {dialogs:[...routes.values()],offline_read_only:results.some(result=>result.value?.offline_read_only===true),source_errors:Object.assign({},...results.map(result=>result.status==='fulfilled'?result.value.source_errors:{order:true}))};
    }
    function renderTabs(){
      main.hidden=page!=='main';panel.hidden=page!=='dialog';products.hidden=page!=='products';
      tabs.replaceChildren();
      const keys=['main','dialog','products'];
      const selectTab=key=>{
        if(saving)return;
        page=key;renderTabs();document.getElementById('hot-order-tab-'+key)?.focus();
      };
      for(const [index,key] of keys.entries()){
        const tab=button(c[key],()=>selectTab(key));
        tab.id='hot-order-tab-'+key;tab.setAttribute('role','tab');tab.setAttribute('aria-selected',String(page===key));
        tab.tabIndex=page===key?0:-1;
        tab.onkeydown=event=>{
          const next={ArrowLeft:(index+keys.length-1)%keys.length,ArrowRight:(index+1)%keys.length,Home:0,End:keys.length-1};
          if(Object.hasOwn(next,event.key)){event.preventDefault();selectTab(keys[next[event.key]]);}
        };
        tabs.append(tab);
      }
      const active={main,dialog:panel,products}[page];
      active.setAttribute('aria-labelledby','hot-order-tab-'+page);
      if(!dialogue&&page==='dialog'){
        const kommo=detail.deal?.source==='kommo';
        const legacyChat=kommo?{channel_name:'Kommo',relation:'direct',customer_name:detail.contact?.label||detail.order.client_name}:null;
        const readDirectHistory=kommo?(signal,cursor,archiveKey)=>request(contextURL(endpoint,fields,{
          relation:'kommo_history',order_id:id,deal_id:detail.deal.id,...(cursor?{cursor,archive_key:archiveKey||''}:{})
        }),null,{signal}):null;
        dialogue=window.tenantDealDialogue?.mount({panel,chat:node('div'),modal,source:detail.deal?.source,
          id:detail.deal?.id,member:options.member,current:alive,api:(url,opts)=>request(url,null,opts),loadRelated:loadDialogs,
          legacyChat,readDirectHistory,crmContact:()=>detail.contact&&{
            name:detail.contact.label,phone:detail.order.phone
          }});
        if(!dialogue)panel.replaceChildren(node('p',c.noDialogs));
      }else panel.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:page}}));
    }
    async function doAction(action,order,syncActions){
      if(!alive()||saving||!order.actions?.[action])return;
      if(action!=='claim'&&!confirm(action==='delete'?c.deleteConfirm:c.cancelOrder+'?'))return;
      saving=true;menu.open=false;syncActions();
      try{
        const result=await request(endpoint,{...fields,action,order_id:id});
        if(!alive())return;
        const applied=action==='delete'?result.order?.deleted:result.order?.status===(action==='claim'?'claimed':'cancelled');
        if(!applied||result.order.id!==id)throw Error(c.error);
        options.changed();
        saving=false;
        if(action==='delete')close();
        else await load();
      }catch(error){if(alive())status.textContent=error.message;}
      finally{if(alive()){saving=false;syncActions();}}
    }
    function renderEditor(order){
      heading.querySelector('[data-new-company-badge]')?.remove();
      heading.insertAdjacentHTML('beforeend', window.tenantCompanyPriorityBadge?.(order.new_companies)||'');
      const editable=detail.editable,form=node('form');
      form.id='hotOrderEdit';
      const state=order.status||'open';
      statusSelect.replaceChildren(new Option(c[state]||state,''));
      if(!creation&&order.actions?.cancel)statusSelect.append(new Option(c.cancelled,'cancel'));
      statusSelect.onchange=()=>syncActions();
      reward.hidden=creation&&order.reward_amount==null;
      const rewardAmount=new Intl.NumberFormat(window.tenantI18n?.language||'az',{maximumFractionDigits:2});
      reward.textContent=c.reward+' '+rewardAmount.format(Number(order.reward_amount||0))+' ₼';
      save.disabled=true;
      relations=createFields({fields,current:alive,initial:{...detail,price:order.price??detail.deal?.budget},
        locked:!editable||!!pending,dealLocked:detail.has_deal,onRelated:related,onChange:()=>syncActions()});
      if(!creation&&!detail.contact&&order.client_name&&order.client_name!==`Sifariş #${id.slice(0,8)}`)
        relations.root.firstElementChild?.append(node('small',order.client_name,'sub'));
      const values={};
      const phone=node('input');phone.type='tel';phone.readOnly=true;phone.setAttribute('aria-label',c.phone);
      const inputField=(key,maxLength,multiline=false)=>{
        const label=node('label',undefined,multiline?'task-detail-description':'task-detail-field');
        const input=node(multiline?'textarea':'input');
        if(key==='due_date')input.type='date';
        input.name=key;input.value=order[key]||'';input.readOnly=!editable;input.required=multiline;input.maxLength=maxLength;
        input.disabled=!!pending;
        label.append(node('b',key==='due_date'?c.due:c[key]),input);values[key]=input;return label;
      };
      let service;
      let noService=false;
      if(creation){
        const select=node('select');select.name='service_id';select.required=true;values.service_id=select;
        const services=creation.services;
        noService=!services.length&&!pending;
        if(!services.length)select.append(new Option(creation.serviceHelp.empty,''));
        if(services.length>1)select.append(new Option(c.chooseService,''));
        for(const option of services)select.append(new Option(option.name,option.id));
        if(pending&&!services.some(option=>option.id===order.service_id))select.append(new Option(order.service_id,order.service_id));
        if(order.service_id)select.value=order.service_id;
        select.disabled=noService||!!pending;
        select.setAttribute('form',form.id);
        select.onchange=()=>syncActions();
        service=node('label',undefined,'task-detail-field');service.append(node('b',c.chooseService),select);
        service.hidden=services.length===1;
      }
      products.replaceChildren(node('p',c.productsPending));
      if(service)products.prepend(service);
      if(creation?.services.length>1)form.append(button(c.chooseService,()=>{page='products';renderTabs();service.querySelector('select').focus();}));
      const companyHost=node('div',undefined,'order-relation');
      const [,contactField,dealField]=relations.root.children;
      const companyField=field(c.company,creation?node('span',detail.company?.label||c.none):companyHost);
      const assignee=node('select');
      const currentAssignee=String(order.responsible_id||'');
      const canAssign=editable&&state==='open'&&!pending;
      assignee.setAttribute('aria-label',c.responsible);
      assignee.replaceChildren(new Option(c.unassigned,''));assignee.disabled=true;
      if(currentAssignee)assignee.append(new Option(order.responsible_name||currentAssignee,currentAssignee));
      assignee.value=currentAssignee;
      if(canAssign){
        assignee.name='responsible_id';values.responsible_id=assignee;
        void request(contextURL(endpoint,fields,{relation:'assignees',...(id?{order_id:id}:{})})).then(result=>{
          if(!alive()||!form.isConnected||saving||pending||!Array.isArray(result.assignees))return;
          for(const employee of result.assignees)if(String(employee.id)!==currentAssignee)
            assignee.append(new Option(employee.label||employee.id,String(employee.id)));
          assignee.disabled=false;
        }).catch(error=>{if(alive()&&form.isConnected)status.textContent=error.message;});
      }
      relations.root.replaceChildren(contactField,companyField,field(c.phone,phone),field(c.responsible,assignee),
        dealField,inputField('address',500),relations.priceLabel,inputField('due_date',10));
      menuItems.replaceChildren();
      if(detail.deal)menuItems.append(button(c.openDeal,()=>related('deal',detail.deal)));
      for(const [action,label] of [['delete',c.deleteOrder]])if(order.actions?.[action])
        menuItems.append(button(label,()=>{if(!isDirty())void doAction(action,order,syncActions);}));
      menu.hidden=!menuItems.childElementCount;
      form.append(relations.root,inputField('description',8000,true));
      if(noService){
        const help=node('p',creation.serviceHelp.hint,'sub');
        if(creation.serviceHelp.settings){
          const link=node('a',creation.serviceHelp.settings);link.href='/app?view=profile#workflowPanel';link.target='_blank';link.rel='noopener';
          link.onclick=event=>{
            if(typeof window.tenantOpenSettingsSection!=='function')return;
            event.preventDefault();if(creation.closeDeal?.()===false)return;
            close();window.tenantOpenSettingsSection('workflow');
          };
          help.append(' ',link);
        }
        form.append(help);
      }
      if(order.result_text)form.append(node('p',order.result_text,'hot-text'));
      let completion,claim;
      if(!creation&&['open','claimed','completed'].includes(state)){
        const group=node('div',undefined,'task-detail-completion task-detail-completion-native');
        if(state==='open'){
          claim=button(c.claim,()=>{if(!isDirty())void doAction('claim',order,syncActions);});
          claim.dataset.orderClaim='';
          if(!order.actions?.claim)claim.title=c.claimUnavailable;
          group.append(claim);
        }else{
          completion=button(c.complete,()=>document.dispatchEvent(new CustomEvent('tenant-hot-order-command',{
            detail:{action:'complete',row:order}
          })));
          group.append(completion);
        }
        form.append(group);
      }
      operatorCompany?.destroy();operatorCompany=null;
      main.replaceChildren(form);
      if(!creation&&options.member)operatorCompany=window.tenantDialogueCompany?.attachDeal({host:companyHost,id,member:options.member,
        order:true,isCurrent:()=>alive()&&form.isConnected});
      const readValues=()=>Object.fromEntries(Object.entries(values).map(([key,input])=>[key,input.value]));
      const snapshot=()=>JSON.stringify([relations.read(),readValues()]);
      const initial=snapshot();
      isDirty=()=>snapshot()!==initial||!!pending||!!statusSelect.value;
      function syncActions(){
        if(!form.isConnected)return;
        const dirty=snapshot()!==initial;
        const cancelling=statusSelect.value==='cancel';
        const customer=relations.selected('contact');
        phone.value=customer?.phone??(customer&&customer.id===detail.contact?.id?order.phone||'':'');
        statusSelect.disabled=(!cancelling&&dirty)||!!pending||saving||statusSelect.options.length<2;
        for(const item of menuItems.querySelectorAll('button'))item.disabled=isDirty()||saving;
        save.hidden=!editable&&!cancelling;
        save.formNoValidate=cancelling;
        save.disabled=saving||(cancelling?dirty||!!pending:
          !editable||noService||creation&&!values.service_id.value||(!creation&&!dirty&&!pending));
        save.textContent=pending&&creation?c.retry:c.save;
        dismiss.disabled=saving;
        if(claim)claim.disabled=!order.actions?.claim||isDirty()||saving;
        if(completion)completion.disabled=!order.actions?.complete||isDirty()||saving;
      }
      form.oninput=syncActions;form.onchange=syncActions;syncActions();
      form.onsubmit=async event=>{
        event.preventDefault();if(!alive()||save.disabled)return;
        if(statusSelect.value==='cancel'){await doAction('cancel',order,syncActions);return;}
        if(!editable)return;
        if(!pending){
          const refs=relations.read();
          if(!creation&&refs.customerChanged&&!Object.keys(refs.customer).length){status.textContent=c.required;return;}
          const input=readValues();
          if(!creation&&input.responsible_id===currentAssignee)delete input.responsible_id;
          const common={...fields,request_id:crypto.randomUUID(),...input};
          if(creation){
            pending={...common,action:'create',client_name:refs.label.slice(0,120),customer:refs.customer};
            if(refs.price)pending.price=refs.price;
            if(refs.deal)pending.deal=refs.deal;
          }else{
            pending={...common,action:'update',order_id:id,expected_updated_at:order.updated_at,price:refs.price};
            if(refs.customerChanged)pending.customer=refs.customer;
            if(refs.dealChanged&&refs.deal)pending.deal=refs.deal;
          }
        }
        saving=true;syncActions();save.setAttribute('aria-busy','true');relations.setLocked(true);
        Object.values(values).forEach(input=>input.disabled=true);
        let saved=false;
        try {
          await (creation?creation.submit(pending):request(endpoint,pending));saved=true;pending=null;
          if(alive())options.changed();
        } catch(error) {
          if(alive())status.textContent=error.message;
          if(error.status && error.status<500)pending=null;
        } finally {
          saving=false;save.removeAttribute('aria-busy');
          if(alive()){
            if(saved){dismiss.disabled=false;if(creation)close();else await load();}
            else{
              relations.setLocked(!!pending);Object.values(values).forEach(input=>input.disabled=!!pending);syncActions();
            }
          }
        }
      };
    }
    async function load({background=false}={}){
      const serial=++readVersion;
      try {
        const next=await request(contextURL(endpoint,fields,{relation:'detail',order_id:id}));
        if(alive()&&serial===readVersion&&(!background||!saving&&!isDirty()&&JSON.stringify(next)!==JSON.stringify(detail))){
          if(background&&page==='dialog')return;
          const scroll=main.scrollTop;
          detail=next;status.textContent='';renderEditor(detail.order);main.scrollTop=scroll;
          dialogue?.dispose();dialogue=null;panel.replaceChildren();renderTabs();
        }
      } catch(error){if(alive()&&serial===readVersion){if([401,403,404].includes(error.status))close();else status.textContent=error.message;}}
    }
    if(creation){
      detail={...creation.initial,editable:true,has_deal:!!creation.fromDeal};
      status.textContent='';renderEditor(detail.order);renderTabs();
    }else{
      document.addEventListener('tenant-hot-order-changed',()=>{if(alive()&&!saving)void load({background:true});},{signal:lifetime.signal});
      document.addEventListener('tenant-crm-reauthorized',()=>{if(alive()&&!saving)void load({background:true});},{signal:lifetime.signal});
      await load();
    }
  }
  for(const event of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(event,()=>{
    saving=false;close();
  });
  document.addEventListener('tenant-profile',event=>{if(modal&&profileScope(event.detail)!==identity){saving=false;close();}});
  window.tenantHotOrderCard={createFields,open,priceLine:value=>node('span',copy().price+' · '+amount(value))};
})();
