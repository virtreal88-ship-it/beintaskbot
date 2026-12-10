/* Order cards use the CRM directories and the authorized deal-dialog list. */
(() => {
  const copy=()=>({
    ru:{order:'Заказ',main:'Основное',contact:'Клиент',company:'Компания',deal:'Сделка',dialog:'Диалоги',
      price:'Цена заказа',reward:'Вознаграждение исполнителя',description:'Описание',priority:'Приоритет',
      normal:'Обычный',urgent:'Срочный',phone:'Телефон',address:'Адрес',service:'Услуга',status:'Статус',
      open:'Открыт',claimed:'В работе',submitted:'На согласовании',completed:'Завершён',cancelled:'Отменён',
      search:'Найти',attach:'Прикрепить',remove:'Убрать',none:'Нет связанной записи',noDialogs:'Нет доступных диалогов',
      choose:'Выберите запись',required:'Прикрепите клиента или компанию из CRM.',edit:'Редактировать',
      save:'Сохранить',cancel:'Отмена',close:'Закрыть',loading:'Загрузка…',error:'Не удалось получить данные.'},
    az:{order:'Sifariş',main:'Əsas',contact:'Müştəri',company:'Şirkət',deal:'Sövdələşmə',dialog:'Dialoqlar',
      price:'Sifarişin qiyməti',reward:'İcraçının mükafatı',description:'Təsvir',priority:'Prioritet',
      normal:'Normal',urgent:'Təcili',phone:'Telefon',address:'Ünvan',service:'Xidmət',status:'Status',
      open:'Açıq',claimed:'İcradadır',submitted:'Təsdiq gözləyir',completed:'Tamamlanıb',cancelled:'Ləğv edilib',
      search:'Axtar',attach:'Bağla',remove:'Ayır',none:'Bağlı qeyd yoxdur',noDialogs:'Əlçatan dialoq yoxdur',
      choose:'Qeyd seçin',required:'CRM-dən müştəri və ya şirkət seçin.',edit:'Redaktə et',
      save:'Saxla',cancel:'Ləğv et',close:'Bağla',loading:'Yüklənir…',error:'Məlumat alınmadı.'},
    en:{order:'Order',main:'Overview',contact:'Customer',company:'Company',deal:'Deal',dialog:'Conversations',
      price:'Order price',reward:'Executor reward',description:'Description',priority:'Priority',
      normal:'Normal',urgent:'Urgent',phone:'Phone',address:'Address',service:'Service',status:'Status',
      open:'Open',claimed:'In progress',submitted:'Pending approval',completed:'Completed',cancelled:'Cancelled',
      search:'Find',attach:'Link',remove:'Remove',none:'No linked record',noDialogs:'No accessible conversations',
      choose:'Select a record',required:'Link a CRM contact or company.',edit:'Edit',save:'Save',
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
  async function request(url,data) {
    const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...(data?{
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
      row=>({id:row.id,label:row.display_name,detail:row.phone}));
    if(kind==='company')return (await get('/api/platform/crm/native/companies')).companies.map(
      row=>({id:row.id,label:row.name,detail:row.phone}));
    const outcomes=await Promise.allSettled([get('/api/platform/crm/native/deals'),get('/api/platform/crm/deals')]);
    if(outcomes.every(item=>item.status==='rejected'))throw outcomes[0].reason;
    return outcomes.flatMap((item,index)=>item.status==='fulfilled'?(item.value.deals||[]).map(row=>({
      id:String(index?row.kommo_lead_id:row.id),source:index?'kommo':'native',
      label:row.title||row.name,detail:index?'Kommo':'BeinOne'
    })):[]);
  }
  function createFields({fields,current,initial={},locked=false,dealLocked=false,onRelated}) {
    const c=copy(),root=node('div',undefined,'task-detail-fields'), selection={...initial}, changed=new Set();
    const editors=[];
    let frozen=locked;
    const price=node('input');
    price.name='order_price';price.inputMode='decimal';price.maxLength=12;price.placeholder='0.00';
    price.value=initial.price??'';price.disabled=frozen;price.setAttribute('aria-label',c.price+' (AZN)');
    const priceLabel=node('label',undefined,'task-detail-field');
    priceLabel.append(node('b',c.price+' (AZN)'),price);
    root.append(priceLabel);
    for(const kind of ['contact','company','deal']){
      const area=node('div'), label=c[kind];
      let sequence=0;
      function render(){
        ++sequence;area.replaceChildren();
        const row=selection[kind];
        if(row) {
          const title=row.label||(kind==='deal'?c.deal+' · '+row.id.slice(0,8):label);
          area.append(onRelated?button(title,()=>onRelated(kind,row)):node('span',title,'badge'));
          if(!frozen&&!(kind==='deal'&&dealLocked))area.append(button(c.remove,()=>{
            selection[kind]=null;changed.add(kind);render();
          }));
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
          if(kind==='deal'&&!price.value){
            const attached=selection.deal;
            void request(contextURL('/api/platform/hot-orders',fields,{
              relation:'deal',source:attached.source,deal_id:attached.id
            })).then(result=>{
              if(current()&&selection.deal===attached&&!price.value&&!frozen)price.value=result.budget??'';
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
      render();editors.push(render);root.append(field(label,area));
    }
    return {root,requiredMessage:c.required,setLocked(value){
      frozen=value;price.disabled=value;editors.forEach(render=>render());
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
  let modal, epoch=0, saving=false;
  const style=node('style',`
    #hotOrderCard{z-index:45}
    #hotOrderCard .crm-modal-card{max-height:90dvh;overflow:auto}
    #hotOrderForm label[hidden]{display:none}
    #hotOrderCard .task-detail-fields,#hotOrderForm>.task-detail-fields{
      display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px;
    }
    :is(#hotOrderCard,#hotOrderForm) .task-detail-field{display:grid;gap:5px;min-width:0;overflow-wrap:anywhere}
    :is(#hotOrderCard,#hotOrderForm) .task-detail-field :is(select,input){max-width:100%;min-width:0}
    :is(#hotOrderCard,#hotOrderForm) .task-detail-field button{margin:3px}
  `);
  document.head.append(style);
  function close(){
    if(saving)return;
    epoch++;modal?.remove();modal=null;
  }
  async function open(id,options){
    if(saving)return;
    close();
    const version=epoch,c=copy(),fields=options.fields;
    const alive=()=>version===epoch && options.current();
    modal=node('div',undefined,'modal crm-modal task-flow-modal show');
    modal.id='hotOrderCard';
    const shell=node('section',undefined,'modal-card crm-modal-card'), head=node('div',undefined,'modal-head');
    shell.setAttribute('role','dialog');shell.setAttribute('aria-modal','true');
    shell.setAttribute('aria-label',c.order);
    head.append(node('h2',c.order+' #'+id.slice(0,8)),button(c.close,close));
    const tabs=node('div',undefined,'task-detail-tabs'), panel=node('div'), status=node('p',c.loading,'notice show');
    tabs.setAttribute('role','tablist');panel.setAttribute('role','tabpanel');status.setAttribute('role','status');
    shell.append(head,tabs,status,panel);modal.append(shell);document.body.append(modal);
    modal.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();close();}});
    let detail, page='main', pageVersion=0, edit=false, pending;
    const endpoint='/api/platform/hot-orders';
    function related(kind,row){close();return crmRoute(kind,row);}
    function record(kind){
      const row=detail[kind];
      return row ? button(row.label,()=>related(kind,row)) : node('span',c.none,'sub');
    }
    async function loadDialogs(serial){
      const deal=detail.deal;
      const reads=[];
      if(deal)reads.push(request(contextURL('/api/platform/ai/dialogs/for-deal',fields,
        {source:deal.source,deal_id:deal.id})).then(payload=>payload.result?.dialogs||[]));
      if(detail.contact||detail.company)reads.push(request(contextURL(endpoint,fields,
        {relation:'customer_dialogs',order_id:id})).then(payload=>payload.dialogs||[]));
      const results=await Promise.allSettled(reads);
      if(!alive()||pageVersion!==serial)return;
      const routes=new Map();
      for(const result of results)if(result.status==='fulfilled')for(const row of result.value){
        if(row.conversation_id&&row.channel_id)
          routes.set(JSON.stringify([row.provider,row.channel_id,row.conversation_id]),row);
      }
      const error=results.find(result=>result.status==='rejected');
      panel.replaceChildren();
      for(const row of routes.values()) {
        const label=[row.customer_name,row.channel_name].filter(Boolean).join(' · ')||row.provider;
        panel.append(button(label,()=>{
          close();
          window.tenantAppNavigate?.('dialogs',true);
          return window.tenantOperator?.openDialog(row,false,'',{replaceHistoryEntry:true});
        }));
      }
      if(error)panel.append(node('p',error.reason.message));
      else if(!routes.size)panel.append(node('p',c.noDialogs));
    }
    function render(){
      const serial=++pageVersion,o=detail.order;
      tabs.replaceChildren();panel.replaceChildren();status.textContent='';
      for(const key of ['main','deal','dialog','company']){
        const tab=button(c[key],()=>{if(edit||saving)return;page=key;render();});
        tab.setAttribute('role','tab');tab.setAttribute('aria-selected',String(page===key));tab.disabled=edit;tabs.append(tab);
      }
      if(page==='dialog'){panel.append(node('p',c.loading));void loadDialogs(serial);return;}
      if(page!=='main'){panel.append(record(page));return;}
      if(edit){renderEditor(o);return;}
      const values=node('div',undefined,'task-detail-fields');
      for(const [label,value] of [[c.status,c[o.status]||o.status],[c.service,o.service_name],
        [c.price,amount(o.price)],[c.reward,amount(o.reward_amount)],[c.phone,o.phone],[c.address,o.address],[c.priority,c[o.priority]]])
        values.append(field(label,node('span',value||'—')));
      for(const kind of ['contact','company','deal'])values.append(field(c[kind],
        kind==='contact'&&!detail.contact?node('span',o.client_name||c.none):record(kind)));
      const description=node('p',o.description,'hot-text');
      panel.append(values,field(c.description,description));
      if(o.result_text)panel.append(node('p',o.result_text,'hot-text'));
      if(detail.editable)panel.append(button(c.edit,()=>{edit=true;render();}));
    }
    function renderEditor(order){
      const form=node('form'), buttons=node('div',undefined,'crm-modal-actions');
      const relations=createFields({fields,current:alive,initial:{...detail,price:order.price??detail.deal?.budget},dealLocked:detail.has_deal});
      form.append(relations.root);
      const values={};
      for(const key of ['phone','address','description','priority']){
        const label=node('label',undefined,'task-detail-field');
        const input=node(key==='description'?'textarea':key==='priority'?'select':'input');
        if(key==='priority')for(const name of ['normal','urgent'])input.append(new Option(c[name],name));
        input.value=order[key]||'';input.required=key==='description';
        if(key==='description')input.maxLength=8000;
        if(key==='phone')input.maxLength=80;
        if(key==='address')input.maxLength=500;
        label.append(node('b',c[key]),input);form.append(label);values[key]=input;
      }
      const save=button(c.save,null,'primary');save.type='submit';
      const cancel=button(c.cancel,()=>{edit=false;pending=null;render();});
      buttons.append(cancel,save);form.append(buttons);panel.append(form);
      form.onsubmit=async event=>{
        event.preventDefault();if(!alive()||saving)return;
        if(!pending){
          const refs=relations.read();
          if(refs.customerChanged&&!Object.keys(refs.customer).length){status.textContent=c.required;return;}
          pending={...fields,action:'update',order_id:id,request_id:crypto.randomUUID(),
            expected_updated_at:order.updated_at,price:refs.price,
            ...Object.fromEntries(Object.entries(values).map(([key,input])=>[key,input.value]))};
          if(refs.customerChanged)pending.customer=refs.customer;
          if(refs.dealChanged&&refs.deal)pending.deal=refs.deal;
        }
        saving=true;save.disabled=cancel.disabled=true;relations.setLocked(true);
        Object.values(values).forEach(input=>input.disabled=true);
        let saved=false;
        try {
          await request(endpoint,pending);saved=true;pending=null;edit=false;
          options.changed();await load();
        } catch(error) {
          if(alive())status.textContent=error.message;
          if(error.status && error.status<500)pending=null;
        } finally {
          saving=false;
          if(alive()&&!saved){save.disabled=cancel.disabled=false;relations.setLocked(!!pending);
            Object.values(values).forEach(input=>input.disabled=!!pending);}
        }
      };
    }
    async function load(){
      try {
        const next=await request(contextURL(endpoint,fields,{relation:'detail',order_id:id}));
        if(alive()){detail=next;render();}
      } catch(error){if(alive())status.textContent=error.message;}
    }
    await load();
  }
  for(const event of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(event,()=>{
    saving=false;close();
  });
  document.addEventListener('tenant-profile',()=>{if(modal){saving=false;close();}});
  window.tenantHotOrderCard={createFields,open,priceLine:value=>node('span',copy().price+' · '+amount(value))};
})();
