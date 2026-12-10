/* Tenant-only queue. Rewards are server-side ledger entries, never bank payouts. */
(() => {
  const $=id=>document.getElementById(id), view=$('view-hot_orders');
  const nav=document.querySelector('[data-view="hot_orders"]');
  const esc=value=>String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let profile, capabilities={}, scope='', epoch=0, offset=0, total=0, loading=false, busy=false, rows=[], pending=null, lastRead=0;
  const PAGE=50, labels={open:'Açıq',claimed:'Qəbul edilib',cancelled:'Ləğv edilib',submitted:'Təsdiq gözləyir',completed:'Tamamlanıb'};
  const deletionCopy=()=>({
    ru:{label:'Удалить',confirm:'Удалить заказ из списка? История заказа и начисления сохранятся.',error:'Не удалось подтвердить удаление заказа.'},
    az:{label:'Sil',confirm:'Sifariş siyahıdan silinsin? Sifariş tarixçəsi və hesablanmış məbləğlər saxlanacaq.',error:'Sifarişin silinməsi təsdiqlənmədi.'},
    en:{label:'Delete',confirm:'Delete this order from the list? Order history and recorded payments will be kept.',error:'Order deletion could not be confirmed.'}
  }[window.tenantI18n?.language||'az']);
  let linkOpened=false;
  let dealContext=null, focusedOrder='', navigationPending=false, attachments=null;
  const dealCopy=()=>({
    ru:['Заказы','Создать заказ','Привязать существующий заказ','Найти по клиенту или номеру заказа','Связать','Открыть заказ','Открыть сделку','Все заказы','Связанных заказов пока нет','Сначала завершите предыдущую отправку заказа','Выберите заказ','Найти'],
    az:['Sifarişlər','Sifariş yarat','Mövcud sifarişi bağla','Müştəri və ya sifariş nömrəsi ilə axtar','Bağla','Sifarişi aç','Sövdələşməni aç','Bütün sifarişlər','Bağlı sifariş yoxdur','Əvvəlki sifariş göndərişini tamamlayın','Sifarişi seçin','Axtar'],
    en:['Orders','Create order','Link an existing order','Find by customer or order number','Link','Open order','Open deal','All orders','No linked orders yet','Resolve the previous order submission first','Select an order','Search']
  })[window.tenantI18n?.language] || ['Orders','Create order','Link an existing order','Find by customer or order number','Link','Open order','Open deal','All orders','No linked orders yet','Resolve the previous order submission first','Select an order','Search'];
  function contextFields() {
    return {expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id};
  }
  function relation(fields) {
    return api('/api/platform/hot-orders?'+new URLSearchParams({...contextFields(),...fields}));
  }
  const serviceCopy=()=>({
    ru:{label:'Услуга',empty:'Нет активных услуг',owner:'Добавьте активную услугу в настройках компании, чтобы создать заказ.',staff:'Попросите владельца компании добавить активную услугу для заказов.',settings:'Открыть настройки компании'},
    az:{label:'Xidmət',empty:'Aktiv xidmət yoxdur',owner:'Sifariş yaratmaq üçün şirkət ayarlarında aktiv xidmət əlavə edin.',staff:'Şirkət sahibindən sifarişlər üçün aktiv xidmət əlavə etməsini xahiş edin.',settings:'Şirkət ayarlarını aç'},
    en:{label:'Service',empty:'No active services',owner:'Add an active service in company settings to create an order.',staff:'Ask the company owner to add an active order service.',settings:'Open company settings'}
  })[window.tenantI18n?.language || 'az'];
  const services=()=> (capabilities.hot_orders?.services || []).filter(service=>service.active!==false);
  const missingService=()=>!pending && services().length===0;
  const key=person=>`crm-hot-order:${person.tenant_id}:${person.telegram_id}`;
  const notice=(id,text)=>{$(id).textContent=text || '';$(id).classList.toggle('show',!!text);};
  async function api(url,data) {
    const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...(data ?
      {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {})});
    const body=await response.json();
    if(!response.ok || !body.success) {const error=new Error(body.error || 'Sorğu alınmadı.');error.status=response.status;throw error;}
    return body;
  }
  const style=document.createElement('style');
  style.textContent=`#view-hot_orders .top{flex-wrap:wrap}.hot-buttons,.hot-pages,.hot-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.hot-list{display:grid;gap:14px}.hot-card{padding:16px;background:#fff;border:1px solid var(--line);border-radius:15px;min-width:0}.hot-card header{display:flex;gap:10px;justify-content:space-between;align-items:start}.hot-card h2{font-size:18px;margin:0;overflow-wrap:anywhere}.hot-text{white-space:pre-wrap;overflow-wrap:anywhere;margin:12px 0}.hot-details{display:grid;gap:5px;color:var(--muted);font-size:13px;overflow-wrap:anywhere}.hot-pages{justify-content:center;margin-top:16px}.hot-actions{margin-top:14px}.hot-urgent{color:var(--danger);background:#fff1ef}#hotOrderModal{z-index:30}#hotOrderModal .modal-card{max-height:calc(100dvh - 32px);overflow:auto;padding-bottom:max(22px,env(safe-area-inset-bottom))}#hotOrderModal label{display:grid;gap:6px;margin:12px 0}#hotOrderModal input,#hotOrderModal select,#hotOrderModal textarea{width:100%;font:inherit;border:1px solid var(--line);border-radius:9px;padding:10px}#hotOrderModal textarea{resize:none;min-height:100px}#hotOrderModal .hot-footer{position:sticky;bottom:-22px;background:#fff;display:flex;gap:10px;padding:14px 0}#hotOrderModal .spinner,.hot-actions .spinner{display:inline-block}`;
  document.head.append(style);
  style.textContent+=`
    #view-hot_orders .hot-list{gap:0}
    #view-hot_orders .hot-card{background:var(--card);border:0;border-bottom:1px solid var(--line);border-radius:0}
    #view-hot_orders [data-order-open-surface]{cursor:pointer}
    #view-hot_orders [data-order-open-surface]:hover{background:var(--paper)}
    #view-hot_orders .hot-order-title{padding:0;border:0;background:none;box-shadow:none;color:var(--ink);
      font:inherit;font-weight:700;text-align:start;overflow-wrap:anywhere}
    #view-hot_orders .hot-order-title:hover{color:var(--brand-deep)}
    #view-hot_orders .hot-order-title:focus-visible{outline:2px solid var(--brand);outline-offset:4px}
    #view-hot_orders .hot-details{display:flex;flex-wrap:wrap;gap:8px 16px}
    #view-hot_orders .hot-actions{margin-top:8px}
  `;
  style.textContent+='#hotOrderModal[data-from-deal]{z-index:260}.deal-order-links{margin-block:12px}.deal-order-links button{margin:4px}.deal-order-links select{max-width:100%}';
  const modal=document.createElement('div');modal.id='hotOrderModal';modal.className='modal';
  modal.innerHTML=`<form class="modal-card" id="hotOrderForm"><div class="modal-head"><h2>Yeni isti sifariş</h2><button class="close" type="button" id="hotOrderClose" aria-label="Bağla">×</button></div><label><span id="hotServiceLabel">Xidmət</span><select id="hotService" aria-describedby="hotServiceHelp" required></select></label><div id="hotServiceHelp" hidden><p id="hotServiceHint"></p><a id="hotServiceSettings" href="/app?view=profile#workflowPanel" target="_blank" rel="noopener"></a></div><label>Müştəri<input id="hotClient" maxlength="120" required></label><label>Telefon<input id="hotPhone" maxlength="80" type="tel"></label><label>Ünvan<input id="hotAddress" maxlength="500"></label><label>Prioritet<select id="hotPriority"><option value="normal">Normal</option><option value="urgent">Təcili</option></select></label><label>Sifariş<textarea id="hotDescription" maxlength="8000" required></textarea></label><div class="notice" role="status" id="hotCreateNotice"></div><div class="hot-footer"><button class="primary" id="hotSubmit" type="submit">Yarat</button><button class="outline" id="hotCancel" type="button">Bağla</button></div></form>`;
  document.body.append(modal);
  $('hotServiceSettings').onclick=event=>{
    if(typeof window.tenantOpenSettingsSection!=='function')return;
    event.preventDefault();
    if(dealContext?.closeCard()===false)return;
    close();
    window.tenantOpenSettingsSection('workflow');
  };
  function resize() {const field=$('hotDescription');field.style.height='auto';field.style.height=field.scrollHeight+'px';}
  function lock(on) {
    ['hotClient','hotPhone','hotAddress','hotPriority','hotDescription'].forEach(id=>$(id).disabled=on);
    $('hotService').disabled=on || missingService();
    $('hotSubmit').disabled=busy || missingService();
    attachments?.setLocked(on);
  }
  function pages() {
    $('hotOrderPrev').disabled=loading || busy || offset===0;
    $('hotOrderNext').disabled=loading || busy || offset+PAGE>=total;
    $('hotOrderPage').textContent=total ? `${offset+1}–${Math.min(offset+rows.length,total)} / ${total}` : '0';
    $('hotOrderCount').textContent=`${total} sifariş`;
  }
  function date(value) {const d=new Date(value);return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('az-AZ',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});}
  function render() {
    const action=(row,type,label)=>row.actions?.[type] ? `<button class="outline ${['cancel','delete'].includes(type) ? 'danger' : ''}" data-hot-action="${type}" data-hot-id="${esc(row.id)}" ${busy ? 'disabled' : ''}>${label}</button>` : '';
    const reward=row=>window.tenantHotOrderCard?'':`<span class="badge">Xidmət haqqı: ${esc(row.reward_amount || '0.00')} AZN${row.reward_entry_id ? ' · Balansa yazılıb' : ''}</span>`;
    $('hotOrderList').innerHTML=rows.map(row=>`<article class="hot-card"><header><h2>${esc(row.client_name)}</h2><span class="badge">${esc(labels[row.status] || row.status)}</span></header><div class="hot-actions"><span class="badge">${esc(row.service_name || row.service_id)}</span>${reward(row)}${row.priority==='urgent' ? '<span class="badge hot-urgent">Təcili</span>' : ''}</div><p class="hot-text">${esc(row.description)}</p>${row.result_text?`<p class="hot-text"><strong>Nəticə:</strong> ${esc(row.result_text)}</p>`:''}${row.review_reason?`<p class="hot-text"><strong>Düzəliş səbəbi:</strong> ${esc(row.review_reason)}</p>`:''}<div class="hot-details">${row.phone ? `<span>Telefon: ${esc(row.phone)}</span>` : ''}${row.address ? `<span>Ünvan: ${esc(row.address)}</span>` : ''}<span>Yaradılıb: ${esc(date(row.created_at))}</span>${row.claimed_by ? `<span>İcraçı: ${String(row.claimed_by)===String(profile.telegram_id) ? 'Mən' : 'Əməkdaş #'+esc(row.claimed_by)}</span>` : ''}</div><div class="hot-actions">${action(row,'claim','Qəbul et')}${action(row,'release','Geri qaytar')}${action(row,'cancel','Ləğv et')}${action(row,'complete','Tamamla')}${action(row,'approve','Təsdiq et')}${action(row,'reject','Düzəlişə qaytar')}${action(row,'delete',deletionCopy().label)}</div></article>`).join('') || '<div class="panel empty">Sifariş yoxdur.</div>';
    rows.forEach((row,index)=>{
      const card=$('hotOrderList').children?.[index];
      const orderUI=window.tenantHotOrderCard;
      if(card && orderUI) {
        const heading=card.querySelector('h2');
        const title=dealButton(row.client_name,()=>openCard(row.id));
        title.className='hot-order-title';heading.replaceChildren(title);
        card.dataset.orderOpenSurface='';
        card.onclick=event=>{if(!event.target.closest('button,a,input,select,textarea')&&!window.getSelection()?.toString())void openCard(row.id);};
        if(row.price!==undefined)card.querySelector('.hot-details').prepend(orderUI.priceLine(row.price));
      }
      if(!row.has_deal) return;
      const button=dealButton(dealCopy()[6],async()=>{
        const version=epoch;
        try {
          const result=await relation({relation:'order',order_id:row.id});
          if(version!==epoch || !button.isConnected || !result.deal) return;
          const bridge=window.tenantContactsBridge;
          if(result.deal.source==='native') await bridge.openEntity('deal',result.deal.id);
          else if(result.deal.source==='kommo') await bridge.openLegacyDeal(result.deal.id);
        } catch(error) {if(version===epoch && button.isConnected)notice('hotOrderNotice',error.message);}
      });
      card.append(button);
    });
    if(focusedOrder) $('hotOrderList').prepend(dealButton(dealCopy()[7],()=>showOrder('')));
    pages();
  }
  async function load(target=0) {
    if(!capabilities.modules?.hot_orders || loading || busy) return;
    const version=epoch;loading=true;$('hotOrderRefresh').disabled=true;$('hotOrderRefresh').classList.add('loading');pages();notice('hotOrderNotice','');
    try {
      const selected=focusedOrder;
      const result=await api(`/api/platform/hot-orders?limit=${PAGE}&offset=${target}`+
        (selected?'&'+new URLSearchParams({...contextFields(),order_id:selected}):''));
      if(version!==epoch) return;
      if(selected!==focusedOrder) return;
      rows=result.orders || [];total=result.total || 0;offset=target;lastRead=Date.now();
      if(offset>0 && rows.length===0) {loading=false;await load(Math.max(0,Math.floor(Math.max(0,total-1)/PAGE)*PAGE));return;}
      render();
    } catch(error) {if(version===epoch){
      if([401,403,409].includes(error.status)){rows=[];total=offset=lastRead=0;render();}
      notice('hotOrderNotice',error.message);
    }}
    finally {if(version===epoch) {loading=false;$('hotOrderRefresh').disabled=false;$('hotOrderRefresh').classList.remove('loading');pages();if(navigationPending){navigationPending=false;void load(0);}}}
  }
  function showOrder(id) {
    focusedOrder=id;
    lastRead=0;
    if(loading || busy) navigationPending=true;
    nav.click();
    if(!loading && !busy) void load(0);
    if(id && window.tenantHotOrderCard) void openCard(id);
  }
  function openCard(id) {
    const version=epoch;
    return window.tenantHotOrderCard.open(id,{
      fields:contextFields(),current:()=>version===epoch, changed:()=>{
        lastRead=0;
        if(view.classList.contains('active'))void load(offset);
      }
    });
  }
  function close() {if(!busy) modal.classList.remove('show');}
  function open(fromDeal=null) {
    const context=fromDeal?.ref ? fromDeal : null;
    if(busy || !capabilities.hot_orders?.can_create) return;
    if(modal.classList.contains('show')) return;
    $('hotOrderForm').reset();pending=null;
    try {pending=JSON.parse(sessionStorage.getItem(key(profile)) || 'null');} catch {}
    if(context && pending && (pending.deal?.source!==context.ref.source || pending.deal?.id!==context.ref.id)){
      context.status.textContent=dealCopy()[9];return;
    }
    dealContext=context;
    if(context)modal.dataset.fromDeal='';
    else delete modal.dataset.fromDeal;
    const copy=serviceCopy();
    const activeServices=services();
    $('hotServiceLabel').textContent=copy.label;
    $('hotServiceHelp').hidden=!missingService();
    $('hotServiceHint').textContent=profile.role==='owner' ? copy.owner : copy.staff;
    $('hotServiceSettings').hidden=profile.role!=='owner';
    $('hotServiceSettings').textContent=copy.settings;
    $('hotService').innerHTML=activeServices.map(service=>`<option value="${esc(service.id)}">${esc(service.name)}</option>`).join('');
    if(missingService()) $('hotService').innerHTML=`<option value="">${esc(copy.empty)}</option>`;
    if(pending) {
      if(!activeServices.some(service=>service.id===pending.service_id)) $('hotService').insertAdjacentHTML('beforeend',`<option value="${esc(pending.service_id)}">Əvvəlki xidmət</option>`);
      for(const [id,field] of Object.entries({hotService:'service_id',hotClient:'client_name',hotPhone:'phone',hotAddress:'address',hotDescription:'description',hotPriority:'priority'})) $(id).value=pending[field];
    } else if(context) {
      $('hotClient').value=context.client.slice(0,120);
      $('hotPhone').value=context.phone.slice(0,80);
    }
    attachments?.root.remove();
    const viewIdentity=epoch;
    attachments=window.tenantHotOrderCard?.createFields({
      fields:contextFields(),current:()=>modal.classList.contains('show') && viewIdentity===epoch,
      initial:pending ? {deal:pending.deal,price:pending.price,
        contact:pending.customer?.contact_id?{id:pending.customer.contact_id,label:pending.client_name}:null,
        company:pending.customer?.company_id?{id:pending.customer.company_id,label:pending.client_name}:null} :
        {deal:context?.ref,contact:context?.contact,company:context?.company,price:context?.price},
      locked:!!pending,dealLocked:!!context
    });
    if(attachments){
      const client=$('hotClient');
      client.required=false;
      client.closest('label').hidden=true;
      client.closest('label').after(attachments.root);
    }
    lock(!!pending);$('hotSubmit').textContent=pending ? 'Eyni sorğunu yoxla' : 'Yarat';notice('hotCreateNotice',pending ? 'Əvvəlki sorğunun nəticəsini yoxlayın. Yeni sifariş yaratmayın.' : '');modal.classList.add('show');resize();
  }
  $('hotOrderForm').onsubmit=async event=>{
    event.preventDefault();if(busy || !capabilities.hot_orders?.can_create || missingService()) return;
    if(!pending) {
      pending={request_id:crypto.randomUUID(),action:'create',expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id,
        service_id:$('hotService').value,client_name:$('hotClient').value.trim(),phone:$('hotPhone').value.trim(),address:$('hotAddress').value.trim(),description:$('hotDescription').value.trim(),priority:$('hotPriority').value};
      if(dealContext) pending.deal=dealContext.ref;
      if(attachments) {
        const values=attachments.read();
        if(!Object.keys(values.customer).length&&!values.deal) {pending=null;notice('hotCreateNotice',attachments.requiredMessage);return;}
        pending.client_name=values.label;
        pending.customer=values.customer;
        if(values.price)pending.price=values.price;
        if(values.deal)pending.deal=values.deal;
      }
      if(!pending.service_id || (!pending.client_name && !attachments) || !pending.description) {pending=null;notice('hotCreateNotice','Müştəri, xidmət və mətn sahələrini doldurun.');return;}
    }
    const version=epoch, savedKey=key(profile), payload=pending;
    try {sessionStorage.setItem(savedKey,JSON.stringify(payload));} catch {notice('hotCreateNotice','Sorğunu təhlükəsiz saxlamaq alınmadı. Brauzer yaddaşını aktiv edin.');return;}
    busy=true;lock(true);$('hotSubmit').innerHTML='<i class="spinner"></i>Yaradılır…';
    try {
      await api('/api/platform/hot-orders',payload);sessionStorage.removeItem(savedKey);
      if(version!==epoch) return;
      const context=dealContext;
      pending=null;busy=false;close();dealContext=null;
      context?.refresh();
      if(view.classList.contains('active'))await load(0);
    } catch(error) {
      if(version!==epoch) return;
      notice('hotCreateNotice',error.message);
      if(error.status && error.status<500) {sessionStorage.removeItem(savedKey);pending=null;lock(false);}
    } finally {if(version===epoch) {busy=false;lock(!!pending);$('hotSubmit').textContent=pending ? 'Eyni sorğunu yoxla' : 'Yarat';}}
  };
  $('hotOrderList').onclick=async event=>{
    const button=event.target.closest('[data-hot-action]');if(!button || busy || loading) return;
    const action=button.dataset.hotAction;
    if(['complete','approve','reject'].includes(action)){document.dispatchEvent(new CustomEvent('tenant-hot-order-command',{detail:{action,row:rows.find(row=>row.id===button.dataset.hotId)}}));return;}
    if(action!=='claim' && !confirm(action==='delete' ? deletionCopy().confirm : action==='cancel' ? 'Sifariş ləğv edilsin?' : 'Sifariş geri qaytarılsın?')) return;
    const version=epoch;busy=true;const text=button.textContent;button.disabled=true;button.innerHTML='<i class="spinner"></i>Gözləyin…';pages();
    try {
      const result=await api('/api/platform/hot-orders',{action,order_id:button.dataset.hotId,expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id});
      if(action==='delete'&&(!result.order?.deleted||result.order.id!==button.dataset.hotId))throw Error(deletionCopy().error);
      if(version!==epoch) return;busy=false;await load(offset);
    } catch(error) {if(version===epoch) notice('hotOrderNotice',error.message+' Siyahını yeniləyin.');}
    finally {if(version===epoch) {busy=false;button.disabled=false;button.textContent=text;pages();}}
  };
  function apply(data) {
    const nextScope=JSON.stringify([data.member.tenant_id,data.member.telegram_id,data.member.role,data.member.active,data.member.permissions,data.capabilities?.modules?.hot_orders,data.capabilities?.hot_orders]);
    if(nextScope!==scope) {
      scope=nextScope;epoch++;rows=[];offset=total=lastRead=0;loading=busy=false;pending=null;dealContext=null;focusedOrder='';navigationPending=false;modal.classList.remove('show');
      $('hotOrderForm').reset();$('hotService').innerHTML='';lock(false);notice('hotCreateNotice','');
      $('hotOrderList').innerHTML='';$('hotOrderRefresh').disabled=false;$('hotOrderRefresh').classList.remove('loading');notice('hotOrderNotice','');
    }
    profile=data.member;capabilities=data.capabilities || {};
    $('hotOrderCreate').hidden=!capabilities.modules?.hot_orders || !capabilities.hot_orders?.can_create;
    $('hotOrderCreate').style.display=$('hotOrderCreate').hidden ? 'none' : '';pages();
    if(!linkOpened && capabilities.modules?.hot_orders && new URLSearchParams(window.location?.search || '').get('view')==='hot_orders') {linkOpened=true;nav.click();}
    if(view.classList.contains('active'))revisit();
  }
  $('hotOrderCreate').onclick=open;$('hotOrderClose').onclick=close;$('hotCancel').onclick=close;$('hotDescription').oninput=resize;
  // Backdrop clicks never discard a draft. Close only through explicit buttons.
  $('hotOrderRefresh').onclick=()=>load(0);$('hotOrderPrev').onclick=()=>load(Math.max(0,offset-PAGE));$('hotOrderNext').onclick=()=>load(offset+PAGE);
  const revisit=()=>{if(!lastRead||Date.now()-lastRead>=30000)return load(offset);};
  nav.addEventListener('click',revisit);
  document.addEventListener('tenant-view',event=>{if(event.detail?.view==='hot_orders')revisit();});
  for(const event of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(event,()=>apply({member:{},capabilities:{}}));
  document.addEventListener('tenant-profile',event=>apply(event.detail));
  document.addEventListener('tenant-hot-order-changed',()=>{lastRead=0;if(view.classList.contains('active'))void load(offset);});
  document.addEventListener('tenant-language',()=>{if(rows.length)render();});
  function dealButton(label,run) {
    const button=document.createElement('button');
    button.type='button';button.className='outline';button.textContent=label;button.onclick=run;
    return button;
  }
  window.tenantOrderDealLinks={mount(container,ref,deal,current,closeCard){
    if(!profile?.tenant_id || !capabilities.modules?.hot_orders || !container) return;
    const version=epoch, copy=dealCopy(), root=document.createElement('section');
    const heading=document.createElement('h3'), items=document.createElement('div'), status=document.createElement('p');
    heading.textContent=copy[0];status.setAttribute('role','status');root.className='deal-order-links';
    root.append(heading,items,status);container.prepend(root);
    const valid=()=>version===epoch && root.isConnected && current();
    const fields={relation:'deal',source:ref.source,deal_id:ref.id};
    let revision=0;
    async function refresh(){
      const request=++revision;
      try {
        const result=await relation(fields);
        if(!valid() || request!==revision)return;
        items.replaceChildren();status.textContent='';
        for(const order of result.orders) {
          const label=[copy[5],order.id.slice(0,8),order.client_name,labels[order.status]||order.status].join(' · ');
          items.append(dealButton(label,()=>{if(closeCard()!==false)showOrder(order.id);}));
        }
        if(!result.orders.length)items.append(document.createTextNode(copy[8]));
        if(result.can_create)items.append(dealButton(copy[1],()=>open({ref,status,refresh,closeCard,
          contact:result.contact,company:result.company,price:result.budget,
          client:String(deal.client_name||deal.client_name_override||deal.contact_name||deal.title||deal.name||''),
          phone:String(deal.client_phone_override||deal.contact_phone||deal.dialog_phone||deal.phone||'')})));
        if(result.can_link)items.append(dealButton(copy[2],()=>picker()));
      } catch(error) {if(valid() && request===revision)status.textContent=error.message;}
    }
    function picker(){
      const panel=document.createElement('div'), input=document.createElement('input'), select=document.createElement('select');
      input.type='search';input.maxLength=120;input.placeholder=copy[3];input.setAttribute('aria-label',copy[3]);
      select.setAttribute('aria-label',copy[10]);
      let sequence=0, submitting=false;
      const save=dealButton(copy[4],async()=>{
        if(!valid() || submitting || !select.value)return;
        submitting=true;save.disabled=true;search.disabled=true;select.disabled=true;
        try {
          await api('/api/platform/hot-orders',{...contextFields(),action:'link_deal',order_id:select.value,deal:ref});
          if(valid())await refresh();
        } catch(error) {if(valid())status.textContent=error.message;}
        finally {submitting=false;search.disabled=false;select.disabled=false;save.disabled=!select.value;}
      });
      const search=dealButton(copy[11],async()=>{
        const request=++sequence;save.disabled=true;select.replaceChildren();
        try {
          const result=await relation({...fields,search:input.value});
          if(!valid() || !panel.isConnected || request!==sequence)return;
          select.append(new Option(copy[10],''));
          for(const item of result.candidates)select.append(new Option(
            [item.id.slice(0,8),item.client_name,item.created_at.slice(0,10),labels[item.status]||item.status,
             item.description.slice(0,80)].join(' · '),item.id));
        } catch(error) {if(valid() && panel.isConnected && request===sequence)status.textContent=error.message;}
      });
      select.onchange=()=>{save.disabled=!select.value;};save.disabled=true;
      panel.append(input,search,select,save);items.replaceChildren(panel);search.click();
    }
    void refresh();
  }};
  const initialEpoch=epoch;api('/api/platform/me').then(data=>{if(epoch===initialEpoch) apply(data);}).catch(()=>{});
})();
