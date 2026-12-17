/* Order cards use the CRM directories and the authorized deal-dialog list. */
(() => {
  const copy=()=>({
    ru:{order:'Заказ',create:'Новый заказ',retry:'Проверить сохранение',main:'Данные заказа',contact:'Клиент',company:'Компания',deal:'Сделка',dialog:'Диалог',complete:'Выполнено',
      price:'Цена заказа',reward:'Вознаграждение',description:'Описание',responsible:'Ответственный',unassigned:'Не назначен',chooseService:'Выбрать услугу',products:'Товары',due:'Дата исполнения',claim:'Взять в работу',claimUnavailable:'Для принятия заказа нужны право на услугу и доступ к назначению.',cancelOrder:'Отменить заказ',reopenConfirm:'Вернуть заказ в работу?',deleteOrder:'Удалить',deleteConfirm:'Удалить заказ из списка? История и начисления сохранятся.',openDeal:'Открыть сделку',commands:'Действия заказа',
      normal:'Обычный',urgent:'Срочный',phone:'Телефон',location:'Доставка',locationNone:'Не выбрана',address:'Улица, дом',service:'Услуга',status:'Статус',
      open:'Открыт',claimed:'В работе',submitted:'На согласовании',completed:'Завершён',cancelled:'Отменён',
      search:'Найти',attach:'Прикрепить',remove:'Убрать',none:'Нет связанной записи',noDialogs:'Нет доступных диалогов',
      choose:'Выберите запись',required:'Прикрепите клиента или компанию из CRM.',
      save:'Сохранить',cancel:'Отмена',close:'Закрыть',loading:'Загрузка…',error:'Не удалось получить данные.'},
    az:{order:'Sifariş',create:'Yeni sifariş',retry:'Eyni sorğunu yoxla',main:'Sifariş məlumatları',contact:'Müştəri',company:'Şirkət',deal:'Sövdələşmə',dialog:'Dialoq',complete:'Tamamlandı',
      price:'Sifarişin qiyməti',reward:'Mükafat',description:'Təsvir',responsible:'Məsul şəxs',unassigned:'Təyin edilməyib',chooseService:'Xidmət seçin',products:'Məhsullar',due:'İcra tarixi',claim:'İşə götür',claimUnavailable:'Sifarişi qəbul etmək üçün xidmət və təyinat üzrə icazəniz olmalıdır.',cancelOrder:'Sifarişi ləğv et',reopenConfirm:'Sifariş yenidən icraya qaytarılsın?',deleteOrder:'Sil',deleteConfirm:'Sifariş siyahıdan silinsin? Tarixçə və hesablanmış məbləğlər saxlanacaq.',openDeal:'Sövdələşməni aç',commands:'Sifariş əməliyyatları',
      normal:'Normal',urgent:'Təcili',phone:'Telefon',location:'Çatdırılma',locationNone:'Seçilməyib',address:'Küçə, ev',service:'Xidmət',status:'Status',
      open:'Açıq',claimed:'İcradadır',submitted:'Təsdiq gözləyir',completed:'Tamamlanıb',cancelled:'Ləğv edilib',
      search:'Axtar',attach:'Bağla',remove:'Ayır',none:'Bağlı qeyd yoxdur',noDialogs:'Əlçatan dialoq yoxdur',
      choose:'Qeyd seçin',required:'CRM-dən müştəri və ya şirkət seçin.',
      save:'Saxla',cancel:'Ləğv et',close:'Bağla',loading:'Yüklənir…',error:'Məlumat alınmadı.'},
    en:{order:'Order',create:'New order',retry:'Check previous save',main:'Order details',contact:'Customer',company:'Company',deal:'Deal',dialog:'Conversation',complete:'Complete',
      price:'Order price',reward:'Reward',description:'Description',responsible:'Responsible',unassigned:'Unassigned',chooseService:'Select a service',products:'Products',due:'Due date',claim:'Take in progress',claimUnavailable:'Taking this order requires permission for the service and assignment.',cancelOrder:'Cancel order',reopenConfirm:'Return this order to in progress?',deleteOrder:'Delete',deleteConfirm:'Delete the order from the list? History and recorded credits will be kept.',openDeal:'Open deal',commands:'Order actions',
      normal:'Normal',urgent:'Urgent',phone:'Phone',location:'Delivery',locationNone:'Not selected',address:'Street and building',service:'Service',status:'Status',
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
    if(!response.ok||!body.success)throw Object.assign(Error(body.error||copy().error),{status:response.status,code:body.code});
    return body;
  }
  const erpCopy=()=>({
    ru:{title:'Каталог BeinSystems ERP',retryExpired:'Ответ ERP не подтверждён. Проверьте, появился ли черновик в ERP, прежде чем отправлять заново.',first:'Сначала сохраните заказ в BeinOne.',select:'Выбрать',more:'Ещё',empty:'Ничего не найдено.',goods:'Поиск по каталогу',find:'Найти',again:'Повторить',qty:'Количество',price:'Цена',inStock:'Свободный остаток',remove:'Убрать',add:'Добавить',partner:'Клиент ERP',stock:'Склад ERP',position:'Позиции заказа',none:'Пока нет позиций.',save:'Сохранить позиции',export:'Передать в ERP',retry:'Проверить отправку',required:'Выберите контрагента и склад, добавьте товары и укажите количество больше нуля.',saveFirst:'Сначала сохраните позиции.',draft:'В ERP создаётся только черновик: без резервирования и проводок.',confirm:'Создать черновик этого заказа в BeinSystems ERP без резерва и проводок?',unavailable:'Каталог и заказ ERP сейчас недоступны.',disconnected:'Подключите BeinSystems ERP в разделе «Интеграции».',integration:'Интеграции',readOnly:'Изменение позиций недоступно.',loaded:'Черновик ERP:',unknown:'ERP ещё не подтвердил результат. «Проверить отправку» повторит тот же запрос, не создавая второй заказ.',rejected:'ERP отклонил запрос.',sending:'Проверяем результат отправки…',saved:'Позиции сохранены.',notPriced:'Нет цены или товар недоступен.',qtyInvalid:'Введите положительное количество.',discard:'В заказе есть несохранённые позиции. Закрыть без сохранения?',changed:'Подключение ERP изменилось. Выберите товар, контрагента и склад заново.',checkOld:'Подключение ERP изменилось, а результат отправки не подтверждён. Сверьте черновик в прежней ERP: повторная отправка в другую систему отключена.'},
    az:{title:'BeinSystems ERP kataloqu',retryExpired:'ERP cavabı təsdiqlənməyib. Yenidən göndərməzdən əvvəl ERP-də qaralamanı yoxlayın.',first:'Əvvəlcə sifarişi BeinOne-da saxlayın.',select:'Seç',more:'Daha çox',empty:'Heç nə tapılmadı.',goods:'Kataloqda axtarış',find:'Axtar',again:'Yenidən yoxla',qty:'Miqdar',price:'Qiymət',inStock:'Sərbəst qalıq',remove:'Sil',add:'Əlavə et',partner:'ERP müştərisi',stock:'ERP anbarı',position:'Sifariş mövqeləri',none:'Hələ mövqe yoxdur.',save:'Mövqeləri saxla',export:'ERP-yə ötür',retry:'Göndərişi yoxla',required:'Tərəf-müqabili, anbar və məhsulları seçin. Miqdar sıfırdan böyük olmalıdır.',saveFirst:'Əvvəlcə mövqeləri saxlayın.',draft:'ERP-də yalnız qaralama yaranır: rezerv və mühasibat qeydi yoxdur.',confirm:'Bu sifarişin qaralamasını rezerv və mühasibat qeydi olmadan BeinSystems ERP-də yaradaq?',unavailable:'ERP kataloqu və sifariş hazırda əlçatan deyil.',disconnected:'«İnteqrasiyalar» bölməsində BeinSystems ERP-ni qoşun.',integration:'İnteqrasiyalar',readOnly:'Mövqeləri dəyişmək mümkün deyil.',loaded:'ERP qaralaması:',unknown:'ERP nəticəni hələ təsdiqləməyib. «Göndərişi yoxla» eyni sorğunu ikinci sifariş yaratmadan təkrarlayır.',rejected:'ERP sorğunu rədd etdi.',sending:'Göndərişin nəticəsi yoxlanılır…',saved:'Mövqelər saxlanıldı.',notPriced:'Qiymət yoxdur və ya məhsul əlçatan deyil.',qtyInvalid:'Müsbət miqdar daxil edin.',discard:'Sifarişdə saxlanılmamış mövqelər var. Saxlamadan bağlansın?',changed:'ERP bağlantısı dəyişib. Məhsulu, tərəf-müqabili və anbarı yenidən seçin.',checkOld:'ERP bağlantısı dəyişib, göndərişin nəticəsi təsdiqlənməyib. Qaralamanı əvvəlki ERP-də yoxlayın: başqa sistemə təkrar göndəriş bağlıdır.'},
    en:{title:'BeinSystems ERP catalogue',retryExpired:'The ERP reply was not confirmed. Check ERP for the draft before sending again.',first:'Save the order in BeinOne first.',select:'Select',more:'More',empty:'No matches.',goods:'Search the catalogue',find:'Search',again:'Try again',qty:'Quantity',price:'Price',inStock:'Available stock',remove:'Remove',add:'Add',partner:'ERP customer',stock:'ERP stock',position:'Order items',none:'No items yet.',save:'Save items',export:'Send to ERP',retry:'Check the export',required:'Select a customer and stock, add items and enter a positive quantity.',saveFirst:'Save the items first.',draft:'Only an ERP draft is created: no stock reservation or postings.',confirm:'Create a draft in BeinSystems ERP without reserving stock or making postings?',unavailable:'The ERP catalogue and order are unavailable.',disconnected:'Connect BeinSystems ERP in Integrations first.',integration:'Integrations',readOnly:'Items cannot be edited.',loaded:'ERP draft:',unknown:'ERP has not confirmed the result. Checking the export repeats the same request without creating a second order.',rejected:'ERP rejected the request.',sending:'Checking the export…',saved:'Items saved.',notPriced:'No price or unavailable.',qtyInvalid:'Enter a positive quantity.',discard:'The order has unsaved items. Close without saving?',changed:'The ERP connection changed. Select the products, customer and stock again.',checkOld:'The ERP connection changed, but delivery was not confirmed. Check the draft in the original ERP: sending to a different connection is disabled.'}
  })[window.tenantI18n?.language||'az'];
  function mountErpProducts({root,id,fields,endpoint,alive,signal,editable,otherBusy,orderChanged,catalogOnly=false}) {
    const c=erpCopy(), stockCopy=({ru:['Выберите склад, чтобы показать цены его филиала.','Смена склада очистит позиции: цены могут отличаться. Сменить склад?'],az:['Filialın qiymətlərini görmək üçün anbarı seçin.','Anbar dəyişdikdə qiymətlər fərqli ola bilər. Mövqeləri silib anbarı dəyişək?'],en:['Select a warehouse to see its branch prices.','Changing warehouses clears items because prices may differ. Change the warehouse?']})[window.tenantI18n?.language]||['Anbarı seçin.','Anbarı dəyişək?'];
    const get=(relation,args={},opts={signal})=>request(contextURL(endpoint,fields,{relation,...args}),null,opts);
    let loaded=false, loading=false, busy=false, dirty=false, state=null, lines=[], selection={}, rememberedNames=new Map();
    const heading=node('h3',c.title), status=node('p',undefined,'sub'), catalog=node('div'), items=node('div'), targets=node('div'), footer=node('div');
    const form=node('form');form.setAttribute('role','search');
    const search=node('input');search.type='search';search.maxLength=120;search.placeholder=c.goods;search.setAttribute('aria-label',c.goods);
    const execute=button(c.find,null);execute.type='submit';form.append(search,execute);
    const save=button(c.save,()=>void command('save_erp_lines'),'primary'), send=button(c.export,()=>void command('export_erp_draft'));
    const hint=node('p',c.draft,'sub');
    status.setAttribute('role','status');footer.append(save,send);
    root.className='order-erp-products';
    if(!id&&!catalogOnly){root.replaceChildren(heading,node('p',c.first,'sub'));return {show(){},isBusy:()=>false,isDirty:()=>false};}
    const canEdit=()=>!catalogOnly&&editable()&&!busy&&state?.can_edit!==false&&state?.status==='local';
    const validPrice=value=>value!==null&&value!==undefined&&/^\d+(?:\.\d+)?$/.test(String(value));
    const qtyWire=value=>String(value).trim().replace(',','.');
    const validQty=value=>/^\d+(?:\.\d+)?$/.test(qtyWire(value))&&Number.isFinite(Number(qtyWire(value)))&&Number(qtyWire(value))>0;
    const linesValid=()=>lines.length>0&&lines.every(item=>validQty(item.quantity)&&validPrice(item.price));
    const complete=()=>selection.customer_id&&selection.stock_id&&linesValid();
    const notice=(text)=>{status.textContent=text||'';};
    function sync(){
      const inUse=busy||otherBusy();
      save.hidden=!canEdit()&&!busy;save.disabled=inUse||!dirty||!complete();
      send.hidden=!state||!editable()||state.connection_matches===false||state.can_export===false&&state.status==='local'||!['local','unknown','sending'].includes(state.status);
      send.textContent=['unknown','sending'].includes(state?.status)?c.retry:c.export;
      send.disabled=inUse||dirty||state?.status==='local'&&!complete()||state?.status==='unknown'&&state?.can_export===false;
      send.title=dirty?c.saveFirst:!complete()?c.required:'';
      root.querySelectorAll('[data-erp-edit]').forEach(control=>{control.disabled=!canEdit()||inUse||control.dataset.erpEdit==='unavailable'||control.dataset.erpEdit==='busy';});
    }
    function renderLines(){
      items.replaceChildren(node('h4',c.position));
      if(!lines.length)items.append(node('p',c.none,'sub'));
      for(const item of lines){
        const row=node('div',undefined,'order-erp-row'), name=item.product_name||item.name||rememberedNames.get(item.product_id)||item.product_id;
        const qty=node('input');qty.inputMode='decimal';qty.maxLength=24;qty.value=item.quantity;
        qty.setAttribute('aria-label',c.qty+' · '+name);qty.dataset.erpEdit='';
        qty.oninput=()=>{item.quantity=qty.value;dirty=true;qty.setCustomValidity(validQty(qty.value)?'':c.qtyInvalid);sync();};
        const remove=button(c.remove,()=>{if(!canEdit()||otherBusy())return;lines=lines.filter(q=>q!==item);dirty=true;renderLines();sync();});
        remove.dataset.erpEdit='';
        row.append(node('b',name),field(c.qty,qty),node('span',c.price+': '+item.price),remove);items.append(row);
      }
    }
    let catalogVersion=0, catalogSearch='', catalogPage=1, catalogRows=[], catalogMore=false, catalogAbort;
    signal.addEventListener('abort',()=>catalogAbort?.abort(),{once:true});
    function paintCatalogue(){
      catalog.replaceChildren();
      for(const product of catalogRows){
        const row=node('div',undefined,'order-erp-row');
        const details=[product.sku,product.barcode,product.unit_name,validPrice(product.price)?c.price+': '+product.price:c.notPriced,
          product.stock_available==null?'':c.inStock+': '+product.stock_available].filter(Boolean).join(' · ');
        const add=button(c.add,async()=>{
          if(!canEdit()||otherBusy()||add.disabled||lines.some(item=>item.product_id===product.id))return;
          const available=p=>p?.active!==false&&p?.is_available!==false&&p?.available!==false;
          let selected=product;
          if(!validPrice(selected.price)){
            add.dataset.erpEdit='busy';sync();
            try {
              selected=(await get('erp_product',{order_id:id,product_id:product.id,...(selection.stock_id?{stock_id:selection.stock_id}:{})})).product;
              if(!selected||selected.id!==product.id||!available(selected)||!validPrice(selected.price)){
                if(alive()&&add.isConnected)notice(c.notPriced);
                return;
              }
            }catch(error){if(alive()&&add.isConnected)notice(errorText(error));return;}
            finally{if(alive()&&add.isConnected){add.dataset.erpEdit='';sync();}}
          }
          if(!alive()||!add.isConnected||!canEdit()||otherBusy()||lines.some(item=>item.product_id===selected.id))return;
          const name=selected.name||product.name;
          rememberedNames.set(product.id,name);
          lines.push({product_id:product.id,product_name:name,quantity:'1',price:String(selected.price)});
          dirty=true;renderLines();sync();
        });
        add.dataset.erpEdit=product.active===false||product.is_available===false||product.available===false?'unavailable':'';
        add.setAttribute('aria-label',c.add+' · '+product.name);
        row.append(node('b',product.name),node('span',details,'sub'));
        if(!catalogOnly)row.append(add);
        catalog.append(row);
      }
      if(!catalogRows.length)catalog.append(node('p',c.empty,'sub'));
      if(catalogMore)catalog.append(button(c.more,()=>void fetchCatalogue(false)));
      sync();
    }
    async function fetchCatalogue(reset=true){
      if(reset){catalogSearch=search.value.trim();catalogPage=1;catalogRows=[];catalogMore=false;}
      const version=++catalogVersion, page=reset?1:catalogPage+1;
      if(!catalogOnly&&state?.requires_warehouse&&!selection.stock_id){
        catalogAbort?.abort();execute.disabled=true;catalog.replaceChildren(node('p',stockCopy[0],'sub'));return;
      }
      if(reset)catalog.replaceChildren();
      catalogAbort?.abort();catalogAbort=new AbortController();
      const controller=catalogAbort;execute.disabled=true;catalog.querySelector('button:not([data-erp-edit])')?.setAttribute('disabled','');
      try {
        const result=await get('erp_catalog',{q:catalogSearch,page,...(id?{order_id:id}:{}),...(selection.stock_id?{stock_id:selection.stock_id}:{})},{signal:controller.signal});
        if(!alive()||controller.signal.aborted||version!==catalogVersion)return;
        const found=Array.isArray(result.products)?result.products:[];
        catalogRows=[...new Map([...catalogRows,...found].filter(x=>x?.id&&x.name).map(row=>[row.id,row])).values()];
        catalogPage=page;catalogMore=result.has_next===true;paintCatalogue();
      } catch(error){
        if(!alive()||controller.signal.aborted||version!==catalogVersion)return;
        if(reset)catalog.replaceChildren();
        catalog.append(node('p',errorText(error),'sub'),button(c.again,()=>void fetchCatalogue(reset)));
      } finally{if(alive()&&version===catalogVersion)execute.disabled=false;}
    }
    form.onsubmit=event=>{event.preventDefault();void fetchCatalogue();};
    function renderTarget(key,relation,plural,title){
      const area=node('div'), selected=node('span',selection[key+'_name']||selection[key.replace(/_id$/,'_name')]||selection[key]||'—');
      const pick=button(c.select,()=>{if(!canEdit()||otherBusy())return;pick.hidden=true;editor.hidden=false;input.focus();void lookup();});
      pick.dataset.erpEdit='';pick.setAttribute('aria-label',c.select+' · '+title);
      const editor=node('form'), input=node('input'), lookupButton=button(c.find,null), list=node('div'), result=node('p',undefined,'sub');
      let seq=0, page=1, q='', rows=[];
      editor.hidden=true;input.type='search';input.maxLength=120;input.setAttribute('aria-label',title);
      lookupButton.type='submit';editor.append(input,lookupButton,result,list);
      editor.onsubmit=event=>{event.preventDefault();void lookup();};
      async function lookup(reset=true){
        if(!canEdit()||otherBusy())return;
        if(reset){q=input.value.trim();rows=[];page=1;}
        const read=++seq, next=reset?1:page+1;result.textContent='';lookupButton.disabled=true;
        list.replaceChildren();
        try {
          const response=await get(relation,{order_id:id,q,page:next});
          if(!alive()||!editor.isConnected||seq!==read||!canEdit())return;
          page=next;
          rows=[...new Map([...rows,...(Array.isArray(response[plural])?response[plural]:[])].filter(row=>row?.id&&row.name).map(row=>[row.id,row])).values()];
          for(const row of rows){
            const label=key==='stock_id'&&row.branch_name?row.name+' · '+row.branch_name:row.name;
            list.append(button(label,()=>{
              if(!canEdit()||otherBusy())return;
              const stockChanged=key==='stock_id'&&selection.stock_id!==row.id&&state?.requires_warehouse;
              if(stockChanged&&lines.length&&!window.confirm(stockCopy[1]))return;
              selection[key]=row.id;selection[key.replace(/_id$/,'_name')]=row.name;
              selected.textContent=label;editor.hidden=true;pick.hidden=false;dirty=true;
              if(stockChanged){lines=[];renderLines();void fetchCatalogue();}
              sync();pick.focus();
            }));
          }
          if(!rows.length)result.textContent=c.empty;
          if(response.has_next===true)list.append(button(c.more,()=>void lookup(false)));
        } catch(error){
          if(alive()&&editor.isConnected&&seq===read)result.textContent=errorText(error);
        } finally{if(alive()&&editor.isConnected&&seq===read)lookupButton.disabled=false;}
      }
      area.append(node('b',title),selected,pick,editor);return area;
    }
    const connectLink=()=>{const link=node('a',c.integration);link.href='/app?view=integrations';return link;};
    function errorText(error){
      if(['erp_not_connected','erp_not_configured','ERP_NOT_CONNECTED'].includes(error?.code))return c.disconnected;
      if(error?.code==='erp_retry_expired')return copy().retryExpired;
      if(error?.code==='erp_connection_changed')return state?.status==='unknown'?c.checkOld:c.changed;
      return error?.message||c.unavailable;
    }
    function paintState(value,{keepCatalogue=false,announcement=''}={}){
      const mismatch=value.connection_matches===false;
      const reselect=mismatch&&['local','rejected'].includes(value.status)&&value.can_edit!==false;
      state=reselect?{...value,status:'local',can_export:false}:value;
      selection=reselect?{}:{...value};
      lines=reselect?[]:(Array.isArray(value.lines)?value.lines:[]).map(row=>({...row}));
      dirty=false;
      targets.replaceChildren(renderTarget('customer_id','erp_partners','partners',c.partner),
        renderTarget('stock_id','erp_stocks','stocks',c.stock));
      renderLines();
      if(!keepCatalogue)root.replaceChildren(heading,status,targets,items,form,catalog,hint,footer);
      const messages={exported:c.loaded+' '+(value.external_number||value.external_id||''),unknown:c.unknown,sending:c.sending,rejected:c.rejected};
      notice(reselect?c.changed:mismatch&&['unknown','sending'].includes(value.status)?c.checkOld:
        value.retry_expired===true?c.retryExpired:
        messages[value.status]||announcement||(!editable()?c.readOnly:''));
      sync();
    }
    async function show(){
      if(loaded||loading||!alive())return;
      if(catalogOnly){loaded=true;root.replaceChildren(heading,form,catalog);await fetchCatalogue();return;}
      loading=true;root.replaceChildren(heading,status);notice(copy().loading);
      try {
        const value=(await get('erp_order',{order_id:id})).erp_order;
        if(!alive())return;
        if(!value||value.connected===false||value.configured===false){
          notice(value?c.disconnected:c.unavailable);root.append(connectLink(),button(c.again,()=>void show()));return;
        }
        paintState({...value,status:value.status||'local'});loaded=true;
        void fetchCatalogue();
      } catch(error){
        if(alive()){notice(errorText(error));root.append(connectLink(),button(c.again,()=>void show()));}
      } finally{loading=false;}
    }
    async function command(action){
      const exporting=action==='export_erp_draft';
      if(busy||otherBusy()||!alive()||(exporting?send.disabled:save.disabled))return;
      if(exporting&&state.status==='local'&&!window.confirm(c.confirm))return;
      if(exporting&&state.status==='sending'){
        busy=true;sync();
        try{
          const latest=(await get('erp_order',{order_id:id})).erp_order;
          if(alive()&&latest)paintState({...state,...latest},{keepCatalogue:true});
        }catch(error){if(alive())notice(errorText(error));}
        finally{busy=false;if(alive())sync();}
        return;
      }
      const data={...fields,order_id:id,action,expected_version:Number.isInteger(state.version)?state.version:0};
      if(!exporting)Object.assign(data,{customer_id:selection.customer_id,stock_id:selection.stock_id,
        customer_name:selection.customer_name||'',stock_name:selection.stock_name||'',
        lines:lines.map(row=>({product_id:row.product_id,product_name:row.product_name||row.name||'',
          quantity:qtyWire(row.quantity),price:String(row.price)}))});
      busy=true;sync();notice(exporting?c.sending:copy().loading);
      try {
        const response=await request(endpoint,data,{signal});
        if(!alive())return;
        const order=response.order?.erp_order||response.order;
        if(!order)throw Error(c.unavailable);
        paintState({...state,...order,status:order.status||'local'},{keepCatalogue:true,announcement:exporting?'':c.saved});
        orderChanged?.();
      } catch(error){
        if(!alive())return;
        // Delivery may have happened despite a transport failure. Re-read the
        // durable receipt, never switch back to a fresh external create.
        if(exporting){
          try {
            const latest=(await get('erp_order',{order_id:id})).erp_order;
            if(!alive())return;
            if(latest)paintState({...state,...latest},{keepCatalogue:true,announcement:errorText(error)});
            else notice(errorText(error));
          } catch {
            if(!alive())return;
            state={...state,status:'unknown'};notice(c.unknown);
          }
        }else notice(errorText(error));
      } finally{busy=false;if(alive())sync();}
    }
    return {show,isDirty:()=>dirty,isBusy:()=>busy,sync};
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
  const compensationCopy=()=>({
    ru:{person:'Сотрудник',mode:'Способ расчёта',fixed:'Сумма, ₼',percent:'Процент от цены заказа',add:'Добавить сотрудника',remove:'Убрать',saved:'Вознаграждение сохранено.',empty:'Индивидуальное вознаграждение не задано.',default:'Если задать свой список, он заменит автоматическое вознаграждение для этого заказа. Начисление только после финального подтверждения.',readonly:'Здесь показаны сохранённые данные. Проведённые начисления нельзя изменить.',invalid:'Выберите разных сотрудников и укажите корректные суммы или проценты.',reload:'Обновить данные',changed:'Данные изменились. Обновите вкладку и проверьте суммы перед сохранением.',discard:'Закрыть без сохранения вознаграждения?',reset:'Вернуть автоматическое правило для этого заказа? Существующие начисления не изменятся.',saveOrder:'Сначала сохраните изменения на вкладке «Данные заказа».',retry:'Загрузить снова',amount:'Расчётная сумма',recorded:'Начислено',own:'Ваше вознаграждение'},
    az:{person:'Əməkdaş',mode:'Hesablama qaydası',fixed:'Məbləğ, ₼',percent:'Sifariş qiymətinin faizi',add:'Əməkdaş əlavə et',remove:'Sil',saved:'Mükafat saxlanıldı.',empty:'Fərdi mükafat təyin edilməyib.',default:'Fərdi siyahı bu sifarişin avtomatik mükafatını əvəz edir. Məbləğ yalnız yekun təsdiqdən sonra hesablanır.',readonly:'Saxlanmış məlumatlar göstərilir. Hesablanmış məbləğlər dəyişdirilə bilməz.',invalid:'Fərqli əməkdaşlar seçin və düzgün məbləğ və ya faiz daxil edin.',reload:'Məlumatı yenilə',changed:'Məlumat dəyişib. Saxlamazdan əvvəl bölməni yeniləyib məbləğləri yoxlayın.',discard:'Mükafatı saxlamadan bağlansın?',reset:'Bu sifariş üçün avtomatik qayda bərpa edilsin? Hesablanmış məbləğlər dəyişməyəcək.',saveOrder:'Əvvəlcə «Sifariş məlumatları» bölməsində dəyişiklikləri saxlayın.',retry:'Yenidən yüklə',amount:'Hesablanan məbləğ',recorded:'Hesablanıb',own:'Sizin mükafatınız'},
    en:{person:'Employee',mode:'Calculation',fixed:'Amount, ₼',percent:'Percentage of order price',add:'Add employee',remove:'Remove',saved:'Compensation saved.',empty:'No individual compensation is set.',default:'An individual list replaces automatic compensation for this order. Credits are recorded only at final approval.',readonly:'Saved data is shown. Recorded credits cannot be edited.',invalid:'Select distinct employees and enter valid amounts or percentages.',reload:'Refresh data',changed:'The order has changed. Refresh this tab and check the amounts before saving.',discard:'Close without saving compensation?',reset:'Restore the default rule for this order? Recorded credits will not change.',saveOrder:'Save your changes in “Order details” first.',retry:'Load again',amount:'Calculated amount',recorded:'Credited',own:'Your compensation'}
  })[window.tenantI18n?.language||'az'];
  function mountCompensation({root,read,write,allowed,dirtyOrder,alive,onSaved}){
    const t=compensationCopy();
    const c=copy(), form=node('form'), rows=node('div',undefined,'order-compensation-rows'), description=node('p',undefined,'sub'), feedback=node('p',undefined,'notice show');
    const add=button(t.add,()=>{draft.push({employee_id:'',mode:'fixed',value:''});renderRows();rows.lastElementChild?.querySelector('select')?.focus();});
    const submit=button(c.save,null,'primary'), reload=button(t.reload,()=>{if(!isDirty()||window.confirm(t.discard))void load();});
    let data=null,draft=[],start='',busy=false,conflict=false;
    const wire=()=>draft.map(({employee_id,mode,value})=>({employee_id:String(employee_id),mode,value:String(value).trim().replace(',','.')}));
    const isDirty=()=>!!data&&JSON.stringify(wire())!==start;
    const block=()=>busy||conflict||data?.editable!==true;
    feedback.setAttribute('role','status');submit.type='submit';
    form.className='order-compensation-form';
    form.append(description,rows,node('div',undefined,'order-compensation-actions'));
    form.lastElementChild.append(add,submit);
    root.append(feedback,form,reload);
    const validRows=()=>{const seen=new Set(), available=new Set(data?.employees?.map(x=>String(x.id))||[]);
      return wire().every(({employee_id,mode,value})=>{
        if(!available.has(employee_id)||seen.has(employee_id)||!/^\d{1,9}(?:\.\d{1,2})?$/.test(value)||
           Number(value)<=0||(mode==='percent'&&Number(value)>100))return false;
        seen.add(employee_id);return true;
      });
    };
    function sync(){
      form.hidden=!data;
      add.hidden=data?.editable!==true;submit.hidden=add.hidden;
      add.disabled=block()||draft.length>=Math.min(20,data?.employees?.length||0);
      submit.disabled=block()||!isDirty()||!validRows();reload.hidden=!!data&&!conflict;
      reload.disabled=busy;
      rows.querySelectorAll('input,select,button').forEach(el=>{el.disabled=block();});
    }
    function renderRows(){
      rows.replaceChildren();
      description.textContent=(data?.editable===true?t.default:t.readonly)+(draft.length?'':' '+t.empty);
      for(const [index,row] of draft.entries()){
        const line=node('div',undefined,'order-compensation-row');
        const who=node('select'), mode=node('select'), value=node('input'), computed=node('span',undefined,'sub');
        who.setAttribute('aria-label',t.person);mode.setAttribute('aria-label',t.mode);
        value.inputMode='decimal';value.maxLength=12;value.value=String(row.value??'');
        who.append(new Option(c.choose,''));for(const person of data.employees||[])who.append(new Option(person.name,String(person.id)));
        if(row.employee_id&&!Array.from(who.options).some(option=>option.value===row.employee_id))who.append(new Option(row.employee_name||row.employee_id,row.employee_id));
        who.value=row.employee_id;mode.append(new Option(t.fixed,'fixed'),new Option(t.percent,'percent'));mode.value=row.mode;
        who.onchange=()=>{row.employee_id=who.value;update();};
        mode.onchange=()=>{row.mode=mode.value;value.setAttribute('aria-label',mode.value==='percent'?t.percent:t.fixed);update();};
        value.oninput=()=>{row.value=value.value;update();};
        function update(){computed.hidden=true;sync();}
        value.setAttribute('aria-label',row.mode==='percent'?t.percent:t.fixed);
        const remove=button(t.remove,()=>{draft.splice(index,1);renderRows();add.focus();});remove.hidden=data.editable!==true;
        line.append(field(t.person,who),field(t.mode,mode),field(row.mode==='percent'?'%':t.fixed,value),remove,computed);
        computed.hidden=row.amount==null;computed.textContent=row.amount==null?'':(data.recorded?t.recorded:t.amount)+': '+amount(row.amount);
        rows.append(line);
      }
      sync();
    }
    function adopt(next){
      if(!next||typeof next.revision!=='string'||!Array.isArray(next.entries)||!Array.isArray(next.employees))throw Error(c.error);
      data=next;draft=next.entries.map(row=>({...row,employee_id:String(row.employee_id)}));start=JSON.stringify(wire());conflict=false;renderRows();
    }
    async function load(){
      if(busy||!alive()||!allowed())return;
      busy=true;feedback.textContent=c.loading;sync();
      try{const result=await read();if(alive()&&allowed()){adopt(result.compensation);feedback.textContent='';}}
      catch(error){if(alive()){feedback.textContent=error.message||c.error;reload.textContent=t.retry;reload.hidden=false;if(data)conflict=true;}}
      finally{busy=false;if(alive())sync();}
    }
    form.onsubmit=async event=>{
      event.preventDefault();
      if(!alive()||!allowed()||block()||!isDirty())return;
      if(dirtyOrder()){feedback.textContent=t.saveOrder;return;}
      if(!validRows()){feedback.textContent=t.invalid;return;}
      if(!draft.length&&data.explicit&&!window.confirm(t.reset))return;
      busy=true;feedback.textContent=c.loading;sync();
      try{const result=await write(data.revision,wire());
        if(alive()&&allowed()){adopt(result.compensation);feedback.textContent=t.saved;onSaved();}}
      catch(error){if(alive()){conflict=error.status===409||error.status===403;
        if(error.status===403)purge();
        feedback.textContent=error.status===409?t.changed:error.message||c.error;}}
      finally{busy=false;if(alive())sync();}
    };
    function purge(){data=null;draft=[];start='';conflict=false;rows.replaceChildren();description.textContent='';feedback.textContent='';sync();}
    sync();
    return {show:()=>{if(!data)void load();},purge,isDirty,isBusy:()=>busy,discard:t.discard};
  }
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
    #hotOrderCard .order-compensation-form[hidden]{display:none}
    #hotOrderCard .order-compensation-row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr)) auto;gap:8px;align-items:end;padding:8px 0;border-bottom:1px solid var(--line)}
    #hotOrderCard .order-compensation-row .sub{grid-column:1/-1}
    #hotOrderCard .order-compensation-row select{width:100%;min-width:0}
    #hotOrderCard .order-compensation-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
    @media(max-width:560px){#hotOrderCard .order-compensation-row{grid-template-columns:repeat(2,minmax(0,1fr))}}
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
    #hotOrderCard .order-erp-products{display:grid;gap:12px;max-width:100%}
    #hotOrderCard .order-erp-products :is(h3,h4,p){margin-block:0 6px}
    #hotOrderCard .order-erp-products form{display:flex;flex-wrap:wrap;gap:6px}
    #hotOrderCard .order-erp-products form[hidden]{display:none}
    #hotOrderCard .order-erp-products form input{width:min(100%,20rem)}
    #hotOrderCard .order-erp-products button{margin:2px 4px;min-height:40px;white-space:normal}
    #hotOrderCard .order-erp-row{display:grid;grid-template-columns:minmax(9rem,1fr) minmax(6rem,1fr) auto;align-items:center;gap:8px;
      padding:8px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
    #hotOrderCard .order-erp-row input{width:100%;box-sizing:border-box}
    @media(max-width:639px){
      #hotOrderCard .order-erp-row{grid-template-columns:minmax(0,1fr) auto}
      #hotOrderCard .order-erp-row b{grid-column:1/-1}
      #hotOrderCard #hotOrderTabs:not([hidden]){display:grid;grid-template-columns:repeat(3,minmax(0,1fr));overflow:visible}
      #hotOrderCard #hotOrderTabs button{box-sizing:border-box;width:100%;min-width:0;min-height:44px;padding:6px 8px;
        white-space:normal;overflow-wrap:normal;word-break:normal;text-align:center}
    }
  `);
  document.head.append(style);
  function close(force=false){
    if(force!==true&&(saving||modal?.erpProducts?.isBusy()||modal?.compensation?.isBusy()))return;
    epoch++;lifetime?.abort();operatorCompany?.destroy();operatorCompany=null;modal?.remove();modal=null;
  }
  async function open(id,options){
    if(saving||modal?.erpProducts?.isBusy()||modal?.compensation?.isBusy())return;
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
    const save=button(c.save,null,'primary'),dismiss=button(c.close,()=>requestClose());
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
      panel=node('div',undefined,'order-panel'),products=node('div',undefined,'order-panel'),compensationPane=node('section',undefined,'order-panel'), status=node('p',c.loading,'notice show');
    main.tabIndex=0;
    panel.dataset.orderDialogPane='';panel.classList.add('deal-linked-dialog');products.hidden=true;products.setAttribute('role','tabpanel');
    const erpHost=node('section');
    tabs.id='hotOrderTabs';tabs.setAttribute('role','tablist');main.setAttribute('role','tabpanel');
    panel.setAttribute('role','tabpanel');panel.hidden=true;status.setAttribute('role','status');
    const tabbar=node('div',undefined,'order-tabbar'),reward=node('span',undefined,'order-reward');
    tabbar.append(tabs,reward);
    compensationPane.hidden=true;compensationPane.setAttribute('role','tabpanel');
    shell.append(head,tabbar,status,main,panel,products,compensationPane);modal.append(shell);document.body.append(modal);
    function requestClose(){
      if(erpProducts.isDirty()&&!window.confirm(erpCopy().discard))return;
      if(compensation.isDirty()&&!window.confirm(compensation.discard))return;
      close();
    }
    modal.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.target.closest('dialog[open]')){event.preventDefault();requestClose();}});
    let detail, relations, page='main', pending=creation?.pending, dialogue, isDirty=()=>false, readVersion=0;
    lifetime.signal.addEventListener('abort',()=>dialogue?.dispose(),{once:true});
    const endpoint='/api/platform/hot-orders';
    const erpProducts=modal.erpProducts=mountErpProducts({root:erpHost,id,fields,endpoint,alive,signal:lifetime.signal,
      editable:()=>!!detail?.editable&&detail?.order?.status!=='cancelled',otherBusy:()=>saving||isDirty(),
      orderChanged:()=>options.changed()});
    const compensation=modal.compensation=mountCompensation({root:compensationPane,
      allowed:()=>!!id&&!creation&&detail?.can_manage_compensation===true,
      dirtyOrder:()=>isDirty(),alive,onSaved:()=>{options.changed();void load();},
      read:()=>request(contextURL(endpoint,fields,{relation:'compensation',order_id:id}),null,{signal:lifetime.signal}),
      write:(revision,entries)=>request(endpoint,{...fields,action:'save_compensation',order_id:id,expected_revision:revision,entries},{signal:lifetime.signal})});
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
      const showCompensation=!!id&&!creation&&detail?.can_manage_compensation===true;
      if(!showCompensation){compensation.purge();if(page==='compensation')page='main';}
      main.hidden=page!=='main';panel.hidden=page!=='dialog';products.hidden=page!=='products';compensationPane.hidden=page!=='compensation';
      if(save.form)save.hidden=page==='compensation'||save.form.dataset.orderSaveVisible!=='true';
      menu.hidden=page==='compensation'||menuItems.children.length===0;
      statusSelect.disabled=page==='compensation'||statusSelect.dataset.orderStatusDisabled==='true';
      tabs.replaceChildren();
      const keys=['main','dialog','products',...(showCompensation?['compensation']:[])];
      const selectTab=key=>{
        if(saving||erpProducts.isBusy()||compensation.isBusy())return;
        if(page==='compensation'&&key!==page&&compensation.isDirty()){
          if(!window.confirm(compensation.discard))return;
          compensation.purge();
        }
        page=key;renderTabs();document.getElementById('hot-order-tab-'+key)?.focus();
      };
      for(const [index,key] of keys.entries()){
        const tab=button(key==='compensation'?c.reward:c[key],()=>selectTab(key));
        tab.id='hot-order-tab-'+key;tab.setAttribute('role','tab');tab.setAttribute('aria-selected',String(page===key));
        tab.tabIndex=page===key?0:-1;
        tab.onkeydown=event=>{
          const next={ArrowLeft:(index+keys.length-1)%keys.length,ArrowRight:(index+1)%keys.length,Home:0,End:keys.length-1};
          if(Object.hasOwn(next,event.key)){event.preventDefault();selectTab(keys[next[event.key]]);}
        };
        tabs.append(tab);
      }
      const active={main,dialog:panel,products,compensation:compensationPane}[page];
      active.setAttribute('aria-labelledby','hot-order-tab-'+page);
      if(page==='products')void erpProducts.show();
      if(page==='compensation')compensation.show();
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
      if(!alive()||saving||compensation.isBusy()||compensation.isDirty()||!order.actions?.[action])return;
      if(action!=='claim'&&!confirm(action==='delete'?c.deleteConfirm:action==='reopen'?c.reopenConfirm:c.cancelOrder+'?'))return;
      saving=true;menu.open=false;syncActions();
      let resynced=false;
      try{
        const result=await request(endpoint,{...fields,action,order_id:id,...(action==='reopen'?{expected_updated_at:order.updated_at}:{})});
        if(!alive())return;
        const applied=action==='delete'?result.order?.deleted:result.order?.status===(['claim','reopen'].includes(action)?'claimed':'cancelled');
        if(!applied||result.order.id!==id)throw Error(c.error);
        options.changed();
        saving=false;
        if(action==='delete')close();
        else {await load();resynced=true;}
      }catch(error){if(alive())status.textContent=error.message;}
      finally{if(alive()){saving=false;if(!resynced)syncActions();}}
    }
    function renderEditor(order){
      heading.querySelector('[data-new-company-badge]')?.remove();
      heading.insertAdjacentHTML('beforeend', window.tenantCompanyPriorityBadge?.(order.new_companies)||'');
      const editable=detail.editable,form=node('form');
      form.id='hotOrderEdit';
      const state=order.status||'open';
      statusSelect.replaceChildren(new Option(c[state]||state,''));
      if(!creation&&order.actions?.cancel)statusSelect.append(new Option(c.cancelled,'cancel'));
      if(!creation&&order.actions?.reopen)statusSelect.append(new Option(c.claimed,'reopen'));
      statusSelect.onchange=()=>syncActions();
      const installerView=order.installation_stage!=null;
      const amount=installerView?order.installation_amount:order.reward_amount;
      const ownAmount=order.own_compensation_amount;
      reward.hidden=amount==null&&ownAmount==null;
      const stageLabels=({
        ru:{installation:'Установка',project:'Ведение проекта',result:'Результат установки',rate:'Сумма мастера'},
        az:{installation:'Quraşdırma',project:'Layihənin idarə edilməsi',result:'Quraşdırmanın nəticəsi',rate:'Ustanın haqqı'},
        en:{installation:'Installation',project:'Project work',result:'Installation outcome',rate:'Installer amount'}
      })[window.tenantI18n?.language||'az'];
      const rewardAmount=new Intl.NumberFormat(window.tenantI18n?.language||'az',{maximumFractionDigits:2});
      const pricing=window.tenantHotOrderReward;
      const savedReward=pricing?.contract(order);
      const paidInstallation=order.installation_stage==='project';
      if(ownAmount!=null){
        reward.textContent=compensationCopy().own+': '+(pricing?.money(ownAmount)||ownAmount+' AZN');
      }else if(savedReward&&order.total_reward_amount!=null&&(!installerView||amount!=null)){
        reward.hidden=false;
        reward.textContent=pricing.copy().total+': '+pricing.money(order.total_reward_amount);
      }else reward.textContent=(installerView?stageLabels?.rate||c.reward:c.reward)+' '+rewardAmount.format(Number(amount||0))+' ₼';
      const rewardDetails=node('p',undefined,'sub');
      rewardDetails.dataset.orderRewardBreakdown='';
      rewardDetails.setAttribute('aria-live','polite');
      rewardDetails.hidden=true;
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
      if(!erpHost.parentElement)products.replaceChildren(erpHost);
      products.querySelector('[data-order-service]')?.remove();
      if(service){service.dataset.orderService='';products.prepend(service);}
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
      const locations=options.capabilities?.hot_orders?.locations;
      const currentLocation=order.location?.id||order.location_id||'';
      const location=node('select');
      location.name='location_id';location.setAttribute('aria-label',c.location);
      location.append(new Option(c.locationNone,''));
      for(const option of (Array.isArray(locations)?locations:[]))
        location.append(new Option(option.id===currentLocation&&order.location?.name?order.location.name:option.name,option.id));
      if(currentLocation&&!Array.from(location.options).some(option=>option.value===currentLocation))
        location.append(new Option(order.location?.name||currentLocation,currentLocation));
      location.value=currentLocation;
      location.disabled=!editable||!!pending||!Array.isArray(locations)||(!locations.length&&!currentLocation);
      if(editable&&Array.isArray(locations)&&(locations.length||currentLocation))values.location_id=location;
      relations.root.replaceChildren(contactField,companyField,field(c.phone,phone),field(c.responsible,assignee),
        dealField,field(c.location,location),relations.priceLabel,inputField('due_date',10));
      menuItems.replaceChildren();
      if(detail.deal)menuItems.append(button(c.openDeal,()=>related('deal',detail.deal)));
      for(const [action,label] of [['delete',c.deleteOrder]])if(order.actions?.[action])
        menuItems.append(button(label,()=>{if(!isDirty())void doAction(action,order,syncActions);}));
      menu.hidden=!menuItems.childElementCount;
      form.append(relations.root,rewardDetails,inputField('description',8000,true));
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
      if(installerView&&stageLabels){
        const project=node('div',undefined,'hot-text');
        project.dataset.orderInstallationStage=order.installation_stage;
        project.append(node('b',stageLabels[order.installation_stage]));
        if(order.installation_result)project.append(node('p',stageLabels.result+': '+order.installation_result,'hot-text'));
        form.append(project);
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
          const stageText=order.installation_stage==='project'
            ? ({ru:'На финальное подтверждение',az:'Yekun təsdiqə göndər',en:'Submit for final approval'})[window.tenantI18n?.language||'az']
            : c.complete;
          completion=button(stageText||c.complete,()=>document.dispatchEvent(new CustomEvent('tenant-hot-order-command',{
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
        const cancelling=['cancel','reopen'].includes(statusSelect.value);
        const customer=relations.selected('contact');
        phone.value=customer?.phone??(customer&&customer.id===detail.contact?.id?order.phone||'':'');
        if(pricing){
          const option=(Array.isArray(locations)?locations:[]).find(item=>item.id===location.value);
          const previewFee=option?.delivery_reward_amount;
          const selectedService=creation?.services.find(item=>item.id===values.service_id?.value);
          const previewInstallation=selectedService?.installation_rates!=null;
          const previewBase=creation?(previewInstallation?selectedService.installation_rates[location.value]:selectedService?.reward_amount):amount;
          let breakdown='';
          if(ownAmount!=null){
            breakdown='';
          }else if(creation&&previewFee!=null){
            breakdown=pricing.line(previewBase,previewFee,pricing.sum(previewBase,previewFee),previewInstallation);
          }else if(savedReward&&location.value!==currentLocation&&!paidInstallation){
            breakdown=previewFee==null?pricing.copy().draft:
              installerView?pricing.line(null,previewFee,null,true):pricing.line(amount,previewFee,pricing.sum(amount,previewFee));
          }else if(savedReward){
            breakdown=pricing.line(amount,order.delivery_reward_amount,installerView&&amount==null?null:order.total_reward_amount,installerView);
          }
          rewardDetails.textContent=breakdown;
          rewardDetails.hidden=!breakdown;
        }
        statusSelect.dataset.orderStatusDisabled=String((!cancelling&&dirty)||!!pending||saving||statusSelect.options.length<2);
        statusSelect.disabled=page==='compensation'||statusSelect.dataset.orderStatusDisabled==='true';
        for(const item of menuItems.querySelectorAll('button'))item.disabled=isDirty()||saving;
        form.dataset.orderSaveVisible=String(editable||cancelling);
        save.hidden=page==='compensation'||form.dataset.orderSaveVisible!=='true';
        save.formNoValidate=cancelling;
        save.disabled=saving||(cancelling?dirty||!!pending:
          !editable||noService||creation&&!values.service_id.value||(!creation&&!dirty&&!pending));
        save.textContent=pending&&creation?c.retry:c.save;
        dismiss.disabled=saving;
        if(claim)claim.disabled=!order.actions?.claim||isDirty()||saving;
        if(completion)completion.disabled=!order.actions?.complete||isDirty()||saving;
        erpProducts.sync?.();
      }
      form.oninput=syncActions;form.onchange=syncActions;syncActions();
      form.onsubmit=async event=>{
        event.preventDefault();if(!alive()||save.disabled)return;
        if(['cancel','reopen'].includes(statusSelect.value)){await doAction(statusSelect.value,order,syncActions);return;}
        if(!editable)return;
        if(!pending){
          const refs=relations.read();
          if(!creation&&refs.customerChanged&&!Object.keys(refs.customer).length){status.textContent=c.required;return;}
          const input=readValues();
          if(!creation&&input.responsible_id===currentAssignee)delete input.responsible_id;
          if((creation&&!input.location_id)||(!creation&&input.location_id===currentLocation))delete input.location_id;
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
        if(alive()&&serial===readVersion&&(!background||!saving&&!isDirty()&&!erpProducts.isBusy()&&!compensation.isBusy()&&JSON.stringify(next)!==JSON.stringify(detail))){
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
    saving=false;close(true);updateCatalogLauncher(null);
  });
  document.addEventListener('tenant-profile',event=>{if(modal&&profileScope(event.detail)!==identity){saving=false;close(true);}updateCatalogLauncher(event.detail);});
  function updateCatalogLauncher(data){
    const top=document.querySelector('#view-hot_orders > .top');
    if(!top)return;
    let launch=top.querySelector('[data-erp-catalog-launch]');
    const member=data?.member;
    if(!member?.tenant_id||!member.telegram_id||member.active===false){launch?.remove();return;}
    if(!launch){launch=button('',openCatalog);launch.dataset.erpCatalogLaunch='';top.append(launch);}
    launch.textContent=erpCopy().title;
  }
  function openCatalog(){
    const data=window.tenantProfileSnapshot, member=data?.member;
    if(!member?.tenant_id||!member.telegram_id||member.active===false||saving||modal?.erpProducts?.isBusy())return;
    close();
    identity=profileScope(data);
    const version=epoch, fields={expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id};
    const alive=()=>version===epoch&&profileScope(window.tenantProfileSnapshot||{})===identity;
    modal=node('div',undefined,'modal crm-modal task-flow-modal show');modal.id='hotOrderCard';lifetime=new AbortController();
    const shell=node('section',undefined,'modal-card crm-modal-card'),head=node('div',undefined,'modal-head'),host=node('section');
    shell.setAttribute('role','dialog');shell.setAttribute('aria-modal','true');shell.setAttribute('aria-label',erpCopy().title);
    const dismiss=button(copy().close,close);
    head.append(dismiss);shell.append(head,host);modal.append(shell);document.body.append(modal);
    modal.onkeydown=event=>{if(event.key==='Escape'){event.preventDefault();close();}};
    document.addEventListener('tenant-view',event=>{if(alive()&&event.detail?.view!=='hot_orders')close(true);},{signal:lifetime.signal});
    const catalogue=modal.erpProducts=mountErpProducts({root:host,fields,endpoint:'/api/platform/hot-orders',alive,signal:lifetime.signal,
      editable:()=>false,otherBusy:()=>false,catalogOnly:true});
    void catalogue.show();dismiss.focus();
  }
  updateCatalogLauncher(window.tenantProfileSnapshot);
  document.addEventListener('tenant-language-change',()=>updateCatalogLauncher(window.tenantProfileSnapshot));
  window.tenantHotOrderCard={createFields,open,priceLine:value=>node('span',copy().price+' · '+amount(value))};
})();
