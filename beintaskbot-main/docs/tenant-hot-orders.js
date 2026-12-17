/* Tenant-only queue. Rewards are server-side ledger entries, never bank payouts. */
(() => {
  const $=id=>document.getElementById(id), view=$('view-hot_orders');
  const nav=document.querySelector('[data-view="hot_orders"]');
  const esc=value=>String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let profile, capabilities={}, scope='', epoch=0, offset=0, total=0, openCount=0, loading=false, busy=false, rows=[], lastRead=0;
  const PAGE=50, orderStatus={
    az:{open:'Açıq',claimed:'İcradadır',cancelled:'Ləğv edilib',submitted:'Təsdiq gözləyir',completed:'Tamamlanıb'},
    ru:{open:'Открыт',claimed:'В работе',cancelled:'Отменён',submitted:'На согласовании',completed:'Завершён'},
    en:{open:'Open',claimed:'In progress',cancelled:'Cancelled',submitted:'Pending approval',completed:'Completed'}
  };
  const filterStatuses=['active','all','open','claimed','submitted','completed','cancelled'];
  const filterDefaults=()=>({status:'active',mine:false});
  let filters=filterDefaults(), filtersAvailable=false, prefReady=false, prefRead=null, prefWrites=Promise.resolve(), listGeneration=0, denied=false;
  const filterBar=document.createElement('div'), filterStatus=document.createElement('select'), filterMine=document.createElement('button');
  filterBar.className='hot-buttons hot-order-filters';filterBar.hidden=true;
  filterStatus.id='hotOrderFilterStatus';filterMine.id='hotOrderFilterMine';filterMine.type='button';filterMine.className='outline';
  filterBar.append(filterStatus,filterMine);$('hotOrderNotice').before(filterBar);
  function drawFilters(){
    const lang=window.tenantI18n?.language;
    const [label,active,all,mine]=({ru:['Статус заказа','Активные','Все','Мои'],az:['Sifariş statusu','Aktiv','Hamısı','Mənim'],en:['Order status','Active','All','Mine']})[lang]||['Sifariş statusu','Aktiv','Hamısı','Mənim'];
    filterBar.hidden=!filtersAvailable||!!focusedOrder;filterStatus.setAttribute('aria-label',label);
    filterStatus.replaceChildren(...filterStatuses.map(value=>new Option(value==='active'?active:value==='all'?all:statusLabel(value),value)));
    filterStatus.value=filters.status;filterMine.textContent=mine;filterMine.setAttribute('aria-pressed',String(filters.mine));
  }
  function hideFilters(){
    filtersAvailable=false;filters=filterDefaults();drawFilters();
  }
  async function readFilters(){
    if(prefReady)return;
    if(prefRead)return prefRead;
    const version=epoch;
    prefRead=(async()=>{
      try{
        const {preferences}=await relation({relation:'preferences'});
        if(version!==epoch)return;
        if(filterStatuses.includes(preferences?.status)&&typeof preferences.mine==='boolean'){
          filters={status:preferences.status,mine:preferences.mine};filtersAvailable=true;
        }
      }catch(error){
        if(version!==epoch)return;
        if([401,403,409].includes(error.status))throw error;
      }
      if(version===epoch){prefReady=true;drawFilters();}
    })();
    try{await prefRead;}finally{if(version===epoch)prefRead=null;}
  }
  function chooseFilter(change){
    if(!filtersAvailable||focusedOrder||busy||denied)return;
    const version=epoch;
    filters={...filters,...change};drawFilters();
    // Replace the running list generation, not the explicit preference writes.
    listGeneration++;loading=false;rows=[];offset=total=lastRead=0;render();
    void load(0);
    const context=contextFields();
    prefWrites=prefWrites.then(async()=>{
      if(version!==epoch||!filtersAvailable)return;
      try{await api('/api/platform/hot-orders',{...context,action:'save_preferences',...change});}
      catch(error){
        if(version!==epoch)return;
        if([401,403,409].includes(error.status)){
          denied=true;listGeneration++;loading=false;hideFilters();rows=[];openCount=offset=total=lastRead=0;render();
          $('hotOrderRefresh').disabled=false;$('hotOrderRefresh').classList.remove('loading');
        }
        notice('hotOrderNotice',error.message);
      }
    });
  }
  filterStatus.onchange=()=>{if(filterStatuses.includes(filterStatus.value))chooseFilter({status:filterStatus.value});};
  filterMine.onclick=()=>chooseFilter({mine:!filters.mine});
  const statusLabel=status=>(orderStatus[window.tenantI18n?.language]||orderStatus.az)[status]||status;
  let linkOpened=false;
  let focusedOrder='', navigationPending=false;
  const dealLabels={
    ru:{create:'Создать заказ',createCompact:'+ Заказ',link:'Привязать существующий заказ',query:'Найти по клиенту или номеру заказа',bind:'Связать',
      order:'Открыть заказ',deal:'Открыть сделку',all:'Все заказы',pending:'Сначала завершите предыдущую отправку заказа',choose:'Выберите заказ',search:'Найти'},
    az:{create:'Sifariş yarat',createCompact:'+ Sifariş',link:'Mövcud sifarişi bağla',query:'Müştəri və ya sifariş nömrəsi ilə axtar',bind:'Bağla',
      order:'Sifarişi aç',deal:'Sövdələşməni aç',all:'Bütün sifarişlər',pending:'Əvvəlki sifariş göndərişini tamamlayın',choose:'Sifarişi seçin',search:'Axtar'},
    en:{create:'Create order',createCompact:'+ Order',link:'Link an existing order',query:'Find by customer or order number',bind:'Link',
      order:'Open order',deal:'Open deal',all:'All orders',pending:'Resolve the previous order submission first',choose:'Select an order',search:'Search'}
  };
  const dealCopy=()=>dealLabels[window.tenantI18n?.language]||dealLabels.az;
  function contextFields() {
    return {expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id};
  }
  function relation(fields) {
    return api('/api/platform/hot-orders?'+new URLSearchParams({...contextFields(),...fields}));
  }
  const serviceCopy=()=>({
    ru:{empty:'Нет активных услуг',owner:'Добавьте активную услугу в настройках компании, чтобы создать заказ.',staff:'Попросите владельца компании добавить активную услугу для заказов.',settings:'Открыть настройки компании'},
    az:{empty:'Aktiv xidmət yoxdur',owner:'Sifariş yaratmaq üçün şirkət ayarlarında aktiv xidmət əlavə edin.',staff:'Şirkət sahibindən sifarişlər üçün aktiv xidmət əlavə etməsini xahiş edin.',settings:'Şirkət ayarlarını aç'},
    en:{empty:'No active services',owner:'Add an active service in company settings to create an order.',staff:'Ask the company owner to add an active order service.',settings:'Open company settings'}
  })[window.tenantI18n?.language || 'az'];
  const services=()=> (capabilities.hot_orders?.services || []).filter(service=>service.active!==false);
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
  style.textContent=`#view-hot_orders .top{flex-wrap:wrap}.hot-buttons,.hot-pages,.hot-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.hot-list{display:grid;gap:14px}.hot-card{padding:16px;background:#fff;border:1px solid var(--line);border-radius:15px;min-width:0}.hot-card header{display:flex;gap:10px;justify-content:space-between;align-items:start}.hot-card h2{font-size:18px;margin:0;overflow-wrap:anywhere}.hot-text{white-space:pre-wrap;overflow-wrap:anywhere;margin:12px 0}.hot-details{display:grid;gap:5px;color:var(--muted);font-size:13px;overflow-wrap:anywhere}.hot-pages{justify-content:center;margin-top:16px}.hot-actions{margin-top:14px}.hot-urgent{color:var(--danger);background:#fff1ef}.hot-actions .spinner{display:inline-block}`;
  document.head.append(style);
  style.textContent+=`
    #view-hot_orders .hot-list{gap:10px}
    #view-hot_orders .hot-order-filters{margin-block:0 10px}
    #view-hot_orders .hot-order-filters[hidden]{display:none}
    #view-hot_orders #hotOrderFilterStatus{
      appearance:none;align-self:stretch;box-sizing:border-box;min-block-size:40px;
      inline-size:min(100%,12rem);max-inline-size:100%;margin:0;
      padding:0.5rem 2.05rem 0.5rem 0.75rem;border:1px solid var(--app-line,var(--line));
      border-radius:12px;color:var(--app-ink,var(--ink));background-color:var(--app-surface,var(--card));
      background-image:linear-gradient(45deg,transparent 50%,currentColor 50%),
        linear-gradient(135deg,currentColor 50%,transparent 50%);
      background-position:calc(100% - 16px) 52%,calc(100% - 11px) 52%;
      background-repeat:no-repeat;background-size:5px 5px;font:inherit;cursor:pointer}
    #view-hot_orders #hotOrderFilterStatus:hover{border-color:var(--brand)}
    #view-hot_orders #hotOrderFilterStatus:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
    @media(forced-colors:active){
      #view-hot_orders #hotOrderFilterStatus{appearance:auto;background-image:none;padding-inline-end:0.75rem}
    }
    #view-hot_orders .hot-order-filters button[aria-pressed=true]{border-color:var(--brand);color:var(--brand-deep);background:color-mix(in srgb,var(--brand) 12%,var(--card))}
    #view-hot_orders .hot-card{
  display:grid;gap:10px;padding:14px 16px;background:var(--app-surface,var(--card));
  border:1px solid var(--app-line,var(--line));border-radius:12px;color:var(--app-ink,var(--ink))}
#view-hot_orders .hot-card>header{align-items:center}
#view-hot_orders .hot-card .hot-text{margin:0}
#view-hot_orders .hot-order-service-row{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
#view-hot_orders .hot-order-service{
  color:var(--app-accent,var(--brand-deep));background:color-mix(in srgb,var(--brand) 12%,var(--card));
  border:1px solid color-mix(in srgb,var(--brand) 22%,var(--line))}
#view-hot_orders .hot-order-footer{
  margin:0;padding-top:9px;border-top:1px solid var(--app-line,var(--line));gap:6px 12px}
#view-hot_orders .hot-order-footer button{min-height:36px;padding:6px 11px}
@media(max-width:600px){
  #view-hot_orders .hot-card{padding:12px;gap:8px}
  #view-hot_orders .hot-order-footer .hot-assignee{max-width:100%}
}
    #view-hot_orders [data-order-open-surface]{cursor:pointer}
    #view-hot_orders [data-order-open-surface]:hover{background:var(--paper)}
    #view-hot_orders .hot-order-heading{display:flex;flex:1 1 auto;flex-wrap:wrap;align-items:center;gap:4px 8px;min-width:0}
    #view-hot_orders .hot-order-heading h2{min-width:0;max-width:100%}
    #view-hot_orders .hot-order-heading [data-new-company-badge]{margin-inline-start:0;max-width:100%;white-space:normal;overflow-wrap:anywhere}
    #view-hot_orders .hot-card header>[data-order-status]{flex:none;margin-inline-start:auto}
    #view-hot_orders .hot-order-title{padding:0;border:0;background:none;box-shadow:none;color:var(--ink);
      font:inherit;font-weight:700;text-align:start;overflow-wrap:anywhere}
    #view-hot_orders .hot-order-title:hover{color:var(--brand-deep)}
    #view-hot_orders .hot-order-title:focus-visible{outline:2px solid var(--brand);outline-offset:4px}
    #view-hot_orders .hot-details{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:end;gap:4px 12px}
    #view-hot_orders .hot-order-details-meta{display:flex;align-items:center;flex-wrap:wrap;gap:4px 16px;min-width:0}
    #view-hot_orders .hot-details>[data-order-deadline]{justify-self:end;max-width:min(42vw,100%);white-space:normal}
    #view-hot_orders .hot-actions{margin-top:8px}
    .hot-order-nav-count[hidden]{display:none!important}
    .hot-order-nav-count{margin-inline-start:auto}
    html[data-app-theme=dark] #view-hot_orders .badge{color-scheme:dark}
    #view-hot_orders :is([data-order-status],[data-order-deadline]){--order-tone:var(--brand-deep);color:var(--order-tone);background:color-mix(in srgb,var(--order-tone) 14%,var(--card))}
    #view-hot_orders [data-order-status="claimed"],#view-hot_orders [data-order-deadline="upcoming"]{--order-tone:light-dark(#005da0,#87cbff)}
    #view-hot_orders [data-order-status="submitted"]{--order-tone:light-dark(#805300,#f6c66c)}
    #view-hot_orders [data-order-deadline="today"]{--order-tone:light-dark(#176134,#89dea4)}
    #view-hot_orders [data-order-deadline="overdue"]{--order-tone:light-dark(#9e2532,#ff9ca7)}
    #view-hot_orders [data-order-status="completed"]{--order-tone:light-dark(#176134,#89dea4)}
    #view-hot_orders [data-order-status="cancelled"]{--order-tone:var(--danger)}
    #view-hot_orders [data-order-status="open"]{--order-tone:light-dark(#7c5100,#ffcd70)}
    #view-hot_orders .hot-assignee{margin-inline-start:auto;text-align:end;color:var(--muted);font-size:13px;overflow-wrap:anywhere}
  `;
  style.textContent+=`
    .deal-order-tools{position:relative;display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:5px}
    .deal-order-tools>button{border:0;background:transparent;box-shadow:none;color:var(--brand);padding:5px 8px}
    .deal-order-tools>button:hover{text-decoration:underline}
    .deal-order-links:not(:has(button)):not(:has(p:not(:empty))){display:none}
    .deal-order-links{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-block:8px}
    .deal-order-picker{position:absolute;z-index:4;inset:100% 0 auto auto;display:grid;gap:7px;
      width:min(320px,calc(100vw - 40px));padding:10px;background:var(--card);border:1px solid var(--line);border-radius:9px}
    .deal-order-picker select{max-width:100%}
    .deal-order-create{white-space:nowrap!important}
    @media(max-width:899px){
      .deal-card-tabbar{flex-wrap:wrap;gap:0;padding:0}
      .deal-card-tabs{box-sizing:border-box;flex:1 0 100%;width:100%;padding:0;gap:0}
      .deal-card-tabs button{flex:1 1 0;width:0;max-width:none;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .deal-card-tab-actions{box-sizing:border-box;flex:1 0 100%;width:100%;justify-content:flex-end;padding:0 8px 4px}
      .deal-order-tools{width:100%;justify-content:flex-end;gap:2px}
      .deal-order-tools>button{font-size:12px;padding:4px 8px}
      .deal-order-tools>.deal-order-link{display:none}
      .deal-order-tools>.deal-order-create{font-size:0;min-height:32px;padding:4px 10px}
      .deal-order-tools>.deal-order-create::after{content:attr(data-compact-label);font-size:14px}
    }
  `;
  const navCount=document.createElement('b');
  navCount.className='badge hot-order-nav-count';navCount.hidden=true;
  nav.append(navCount);
  function pages() {
    navCount.textContent=String(openCount);
    navCount.hidden=!capabilities.modules?.hot_orders||!openCount;
    $('hotOrderPrev').disabled=loading || busy || offset===0;
    $('hotOrderNext').disabled=loading || busy || offset+PAGE>=total;
    $('hotOrderPage').textContent=total ? `${offset+1}–${Math.min(offset+rows.length,total)} / ${total}` : '0';
    $('hotOrderCount').textContent=(window.tenantI18n?.language==="en" ? `${total} ${total===1?"order":"orders"}` : `${total} sifariş`);
  }
  function date(value) {const d=new Date(value);return Number.isNaN(d.getTime()) ? '—' : d.toLocaleString('az-AZ',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});}
  function deadline(row){
    if(!row.due_date||['completed','cancelled'].includes(row.status))return '';
    const language=window.tenantI18n?.language||'az';
    const timeZone=profile?.timezone||'Asia/Baku';
    const dateOptions={year:'numeric',month:'2-digit',day:'2-digit'};
    let today;
    try{today=new Intl.DateTimeFormat('sv-SE',{...dateOptions,timeZone}).format(new Date());}
    catch{today=new Intl.DateTimeFormat('sv-SE',{...dateOptions,timeZone:'Asia/Baku'}).format(new Date());}
    const days=Math.round((Date.parse(row.due_date)-Date.parse(today))/86400000);
    if(!Number.isFinite(days))return '';
    const count=Math.abs(days);
    const day=({one:'день',few:'дня',many:'дней',other:'дня'})[new Intl.PluralRules('ru').select(count)];
    const label=({
      ru:days===0?'Сегодня':days>0?`До исполнения: ${count} ${day}`:`Просрочено на ${count} ${day}`,
      az:days===0?'Bu gün':days>0?`İcraya ${count} gün qalıb`:`${count} gün gecikib`,
      en:days===0?'Today':days>0?`Due in ${count} days`:`${count} days overdue`
    })[language];
    return label?{label,state:days===0?'today':days<0?'overdue':'upcoming'}:null;
  }
  function render() {
    const rowCopy={
      ru:{responsible:'Ответственный',unassigned:'Не назначен',delivery:'Доставка',created:'Создан',result:'Результат',reason:'Причина возврата',
        claim:'Взять в работу',release:'Вернуть',complete:'Выполнено',approve:'Подтвердить',reject:'Вернуть на доработку'},
      az:{responsible:'Məsul şəxs',unassigned:'Təyin edilməyib',delivery:'Çatdırılma',created:'Yaradılıb',result:'Nəticə',reason:'Düzəliş səbəbi',
        claim:'Qəbul et',release:'Geri qaytar',complete:'Tamamla',approve:'Təsdiq et',reject:'Düzəlişə qaytar'},
      en:{responsible:'Responsible',unassigned:'Unassigned',delivery:'Delivery',created:'Created',result:'Result',reason:'Reason for return',
        claim:'Take into work',release:'Return',complete:'Complete',approve:'Approve',reject:'Return for revision'}
    };
    const copy=rowCopy[window.tenantI18n?.language]||rowCopy.az;
    const responsible=row=>row.responsible_name||row.responsible_id||row.claimed_by||copy.unassigned;
    const action=(row,type,label)=>row.actions?.[type] ? `<button class="${type==='claim'?'primary':'outline'}" data-hot-action="${type}" data-hot-id="${esc(row.id)}" ${busy ? 'disabled' : ''}>${label}</button>` : '';
    const reward=row=>window.tenantHotOrderCard?'':`<span class="badge">Xidmət haqqı: ${esc(row.reward_amount || '0.00')} AZN${row.reward_entry_id ? ' · Balansa yazılıb' : ''}</span>`;
    $('hotOrderList').innerHTML=rows.map(row=>{const due=deadline(row);return `<article class="hot-card"><header><div class="hot-order-heading"><h2>${esc(row.client_name)}</h2>${window.tenantCompanyPriorityBadge?.(row.new_companies)||''}</div><span class="badge" data-order-status="${esc(row.status)}">${esc(statusLabel(row.status))}</span></header><div class="hot-order-service-row"><span class="badge hot-order-service">${esc(row.service_name || row.service_id)}</span>${reward(row)}</div>${row.result_text?`<p class="hot-text"><strong>${copy.result}:</strong> ${esc(row.result_text)}</p>`:''}${row.review_reason?`<p class="hot-text"><strong>${copy.reason}:</strong> ${esc(row.review_reason)}</p>`:''}<div class="hot-details"><div class="hot-order-details-meta">${row.address ? `<span>${copy.delivery}: ${esc(row.address)}</span>` : ''}<span data-order-created>${copy.created}: ${esc(date(row.created_at))}</span></div>${due?`<span class="badge" data-order-deadline="${due.state}">${esc(due.label)}</span>`:''}</div><div class="hot-actions hot-order-footer">${action(row,'claim',copy.claim)}${action(row,'release',copy.release)}${action(row,'complete',copy.complete)}${action(row,'approve',copy.approve)}${action(row,'reject',copy.reject)}<span class="hot-assignee">${copy.responsible} · ${esc(responsible(row))}</span></div></article>`;}).join('') || '<div class="panel empty">Sifariş yoxdur.</div>';
    rows.forEach((row,index)=>{
      const card=$('hotOrderList').children?.[index];
      const orderUI=window.tenantHotOrderCard;
      if(card && orderUI) {
        const heading=card.querySelector('h2');
        const title=dealButton(row.client_name,()=>openCard(row.id));
        title.className='hot-order-title';heading.replaceChildren(title);
        card.dataset.orderOpenSurface='';
        card.onclick=event=>{if(!event.target.closest('button,a,input,select,textarea')&&!window.getSelection()?.toString())void openCard(row.id);};
        if(row.price!==undefined)card.querySelector('.hot-order-details-meta').prepend(orderUI.priceLine(row.price));
      }
    });
    if(focusedOrder) $('hotOrderList').prepend(dealButton(dealCopy().all,()=>showOrder('')));
    pages();
  }
  async function load(target=0,{background=false}={}) {
    if(!capabilities.modules?.hot_orders || denied || loading || busy) return;
    const version=epoch,generation=++listGeneration;const current=()=>version===epoch&&generation===listGeneration;loading=true;if(!background){$('hotOrderRefresh').disabled=true;$('hotOrderRefresh').classList.add('loading');pages();notice('hotOrderNotice','');}
    try {
      const selected=focusedOrder;
      if(!selected)await readFilters();
      if(!current())return;
      const filterQuery=filtersAvailable&&!selected?{status:filters.status,mine:filters.mine?'1':'0'}:{};
      const result=await api(`/api/platform/hot-orders?limit=${PAGE}&offset=${target}`+
        '&'+new URLSearchParams({...contextFields(),...filterQuery,...(selected?{order_id:selected}:{})}));
      if(!current()) return;
      if(selected!==focusedOrder) return;
      const changed=JSON.stringify(rows)!==JSON.stringify(result.orders||[])||total!==(result.total||0)||offset!==target;
      openCount=result.open_count||0;
      rows=result.orders || [];total=result.total || 0;offset=target;lastRead=Date.now();
      if(offset>0 && rows.length===0) {loading=false;await load(Math.max(0,Math.floor(Math.max(0,total-1)/PAGE)*PAGE));return;}
      if(!background||changed){
        const ancestors=[];
        for(let element=$('hotOrderList');element;element=element.parentElement)ancestors.push([element,element.scrollTop]);
        render();
        if(background)for(const [element,top] of ancestors)element.scrollTop=top;
      }
    } catch(error) {if(current()){
      if([401,403,409].includes(error.status)){denied=true;hideFilters();rows=[];openCount=total=offset=lastRead=0;render();}
      notice('hotOrderNotice',error.message);
    }}
    finally {if(current()) {loading=false;$('hotOrderRefresh').disabled=false;$('hotOrderRefresh').classList.remove('loading');pages();if(navigationPending){navigationPending=false;void load(0);}}}
  }
  function showOrder(id) {
    focusedOrder=id;drawFilters();
    lastRead=0;
    if(loading || busy) navigationPending=true;
    nav.click();
    if(!loading && !busy) void load(0);
    if(id && window.tenantHotOrderCard) void openCard(id);
  }
  function openCard(id) {
    const version=epoch;
    return window.tenantHotOrderCard.open(id,{
      fields:contextFields(),member:profile,capabilities,current:()=>version===epoch, changed:()=>{
        lastRead=0;
        if(capabilities.modules?.hot_orders)void load(offset,{background:!view.classList.contains('active')});
      }
    });
  }
  function open(fromDeal=null) {
    const context=fromDeal?.ref ? fromDeal : null;
    if(busy||!capabilities.hot_orders?.can_create)return;
    let pending;
    const savedKey=key(profile),version=epoch;
    try {pending=JSON.parse(sessionStorage.getItem(savedKey) || 'null');} catch {}
    if(context&&pending&&(pending.deal?.source!==context.ref.source||pending.deal?.id!==context.ref.id)){
      context.status.textContent=dealCopy().pending;return;
    }
    const copy=serviceCopy();
    const initial=pending?{
      order:{status:'open',...pending},deal:pending.deal,
      contact:pending.customer?.contact_id?{id:pending.customer.contact_id,label:pending.client_name}:null,
      company:pending.customer?.company_id?{id:pending.customer.company_id,label:pending.client_name}:null
    }:{order:{status:'open',price:context?.price},deal:context?.ref,
       contact:context?.contact,company:context?.company};
    return window.tenantHotOrderCard?.open(null,{
      fields:contextFields(),member:profile,capabilities,current:()=>epoch===version,changed:()=>{
        context?.refresh();lastRead=0;
        if(view.classList.contains('active'))void load(0);
      },
      creation:{initial,pending,fromDeal:!!context,services:services(),closeDeal:context?.closeCard,
        serviceHelp:{empty:copy.empty,hint:profile.role==='owner'?copy.owner:copy.staff,
          settings:profile.role==='owner'?copy.settings:''},
        async submit(payload){
          try {sessionStorage.setItem(savedKey,JSON.stringify(payload));}
          catch {throw Object.assign(Error('Sorğunu təhlükəsiz saxlamaq alınmadı. Brauzer yaddaşını aktiv edin.'),{status:400});}
          busy=true;
          try {
            const result=await api('/api/platform/hot-orders',payload);
            sessionStorage.removeItem(savedKey);return result;
          }catch(error){
            if(error.status&&error.status<500)sessionStorage.removeItem(savedKey);
            throw error;
          }finally{if(version===epoch)busy=false;}
        }
      }
    });
  }
  $('hotOrderList').onclick=async event=>{
    const button=event.target.closest('[data-hot-action]');if(!button || busy || loading) return;
    const action=button.dataset.hotAction;
    if(['complete','approve','reject'].includes(action)){document.dispatchEvent(new CustomEvent('tenant-hot-order-command',{detail:{action,row:rows.find(row=>row.id===button.dataset.hotId)}}));return;}
    if(!['claim','release'].includes(action)||action==='release'&&!confirm('Sifariş geri qaytarılsın?'))return;
    const version=epoch;busy=true;const text=button.textContent;button.disabled=true;button.innerHTML='<i class="spinner"></i>Gözləyin…';pages();
    try {
      await api('/api/platform/hot-orders',{action,order_id:button.dataset.hotId,...contextFields()});
      if(version!==epoch) return;busy=false;await load(offset);
    } catch(error) {if(version===epoch) notice('hotOrderNotice',error.message+' Siyahını yeniləyin.');}
    finally {if(version===epoch) {busy=false;button.disabled=false;button.textContent=text;pages();}}
  };
  function apply(data) {
    const nextScope=JSON.stringify([data.member.tenant_id,data.member.telegram_id,data.member.role,data.member.active,data.member.permissions,data.capabilities?.modules?.hot_orders,data.capabilities?.hot_orders]);
    if(nextScope!==scope) {
      scope=nextScope;epoch++;listGeneration++;denied=false;prefReady=false;prefRead=null;prefWrites=Promise.resolve();hideFilters();rows=[];openCount=offset=total=lastRead=0;loading=busy=false;focusedOrder='';navigationPending=false;
      $('hotOrderList').innerHTML='';$('hotOrderRefresh').disabled=false;$('hotOrderRefresh').classList.remove('loading');notice('hotOrderNotice','');
    }
    profile=data.member;capabilities=data.capabilities || {};
    $('hotOrderCreate').hidden=!capabilities.modules?.hot_orders || !capabilities.hot_orders?.can_create;
    $('hotOrderCreate').style.display=$('hotOrderCreate').hidden ? 'none' : '';pages();
    if(!linkOpened && capabilities.modules?.hot_orders && new URLSearchParams(window.location?.search || '').get('view')==='hot_orders') {linkOpened=true;nav.click();}
    if(!lastRead&&capabilities.modules?.hot_orders)void load(0,{background:!view.classList.contains('active')});
  }
  $('hotOrderCreate').onclick=()=>open();
  // Backdrop clicks never discard a draft. Close only through explicit buttons.
  $('hotOrderRefresh').onclick=()=>load(0);$('hotOrderPrev').onclick=()=>load(Math.max(0,offset-PAGE));$('hotOrderNext').onclick=()=>load(offset+PAGE);
  const revisit=()=>{if(!lastRead||Date.now()-lastRead>=30000)return load(offset);};
  nav.addEventListener('click',revisit);
  document.addEventListener('tenant-view',event=>{if(event.detail?.view==='hot_orders')revisit();});
  for(const event of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(event,()=>apply({member:{},capabilities:{}}));
  document.addEventListener('tenant-profile',event=>apply(event.detail));
  document.addEventListener('tenant-crm-reauthorized',()=>{if(!capabilities.modules?.hot_orders)return;if(denied){denied=false;prefReady=false;}void load(offset,{background:true});});
  document.addEventListener('tenant-hot-order-changed',()=>{lastRead=0;if(view.classList.contains('active'))void load(offset);});
  document.addEventListener('tenant-language',()=>{drawFilters();if(rows.length)render();});
  function dealButton(label,run) {
    const button=document.createElement('button');
    button.type='button';button.className='outline';button.textContent=label;button.onclick=run;
    return button;
  }
  window.tenantHotOrders={openCard};
  window.tenantOrderDealLinks={mount(container,ref,deal,current,closeCard){
    if(!profile?.tenant_id || !capabilities.modules?.hot_orders || !container) return;
    const actionHost=container.querySelector('[data-deal-tab-actions]');
    if(!actionHost)return;
    const version=epoch, copy=dealCopy(), root=document.createElement('section');
    const tools=document.createElement('div'),items=document.createElement('div'),status=document.createElement('p');
    tools.className='deal-order-tools';status.setAttribute('role','status');root.className='deal-order-links';
    root.append(items,status);(container.querySelector('.deal-feed-actions')||container).prepend(root);actionHost.append(tools);
    const valid=()=>version===epoch && tools.isConnected && current();
    const fields={relation:'deal',source:ref.source,deal_id:ref.id};
    let revision=0;
    async function refresh(){
      const request=++revision;
      try {
        const result=await relation(fields);
        if(!valid() || request!==revision)return;
        items.replaceChildren();tools.replaceChildren();status.textContent='';
        for(const order of result.orders) {
          const label=[copy.order,order.id.slice(0,8),order.client_name,statusLabel(order.status)].filter(Boolean).join(' · ');
          items.append(dealButton(label,()=>{if(closeCard()!==false)showOrder(order.id);}));
        }
        if(result.can_create){
          const create=dealButton(copy.create,()=>open({ref:{...ref,label:deal.title||deal.name},status,refresh,closeCard,
            contact:result.contact,company:result.company,price:result.budget}));
          create.classList.add('deal-order-create');create.dataset.compactLabel=copy.createCompact;
          create.setAttribute('aria-label',copy.create);tools.append(create);
        }
        if(result.can_link){
          const link=dealButton(copy.link,()=>{
            const openPanel=tools.querySelector('.deal-order-picker');
            if(openPanel){openPanel.remove();link.setAttribute('aria-expanded','false');}
            else picker(link);
          });
          link.classList.add('deal-order-link');
          link.setAttribute('aria-expanded','false');tools.append(link);
        }
      } catch(error) {if(valid() && request===revision)status.textContent=error.message;}
    }
    function picker(trigger){
      const panel=document.createElement('div'), input=document.createElement('input'), select=document.createElement('select');
      panel.className='deal-order-picker';
      panel.onkeydown=event=>{if(event.key==='Escape'){event.stopPropagation();panel.remove();trigger.setAttribute('aria-expanded','false');trigger.focus();}};
      input.type='search';input.maxLength=120;input.placeholder=copy.query;input.setAttribute('aria-label',copy.query);
      select.setAttribute('aria-label',copy.choose);
      let sequence=0, submitting=false;
      const save=dealButton(copy.bind,async()=>{
        if(!valid() || submitting || !select.value)return;
        submitting=true;save.disabled=true;search.disabled=true;select.disabled=true;
        try {
          await api('/api/platform/hot-orders',{...contextFields(),action:'link_deal',order_id:select.value,deal:ref});
          if(valid())await refresh();
        } catch(error) {if(valid())status.textContent=error.message;}
        finally {submitting=false;search.disabled=false;select.disabled=false;save.disabled=!select.value;}
      });
      const search=dealButton(copy.search,async()=>{
        const request=++sequence;save.disabled=true;select.replaceChildren();
        try {
          const result=await relation({...fields,search:input.value});
          if(!valid() || !panel.isConnected || request!==sequence)return;
          select.append(new Option(copy.choose,''));
          for(const item of result.candidates)select.append(new Option(
            [item.id.slice(0,8),item.client_name,item.created_at.slice(0,10),statusLabel(item.status),
             item.description.slice(0,80)].join(' · '),item.id));
        } catch(error) {if(valid() && panel.isConnected && request===sequence)status.textContent=error.message;}
      });
      select.onchange=()=>{save.disabled=!select.value;};save.disabled=true;
      panel.append(input,search,select,save);tools.append(panel);trigger.setAttribute('aria-expanded','true');input.focus();search.click();
    }
    void refresh();
  }};
  const initialEpoch=epoch;api('/api/platform/me').then(data=>{if(epoch===initialEpoch) apply(data);}).catch(()=>{});
})();
