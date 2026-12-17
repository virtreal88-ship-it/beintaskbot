/* Completion/review UI. Durable commands; server settles the reward atomically. */
(() => {
  const $=id=>document.getElementById(id),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let profile,capabilities={},scope='',generation=0,busy=false,loading=false,rows=[],total=0,payload=null,selected=null;
  const nav=document.querySelector('[data-view="approvals"]');
  const modal=document.createElement('div');modal.id='hotCompletionModal';modal.className='modal';
  modal.innerHTML='<form class="modal-card" id="hotCompletionForm"><div class="modal-head"><h2 id="hotCompletionTitle"></h2><button type="button" class="close" id="hotCompletionClose">×</button></div><p id="hotCompletionResult" style="white-space:pre-wrap;overflow-wrap:anywhere"></p><label id="hotCompletionLabel"><span id="hotCompletionPrompt">Nəticə</span><textarea id="hotCompletionText" maxlength="8000"></textarea></label><fieldset id="hotInstallationFields" hidden><label for="hotInstallationAmount" id="hotInstallationAmountLabel"></label><input id="hotInstallationAmount" inputmode="decimal" maxlength="12"><label for="hotInstallationManager" id="hotInstallationManagerLabel"></label><select id="hotInstallationManager"></select><p id="hotInstallationRewardBreakdown" class="sub" aria-live="polite" hidden></p></fieldset><div class="notice" role="status" id="hotCompletionNotice"></div><div class="hot-footer"><button type="submit" class="primary" id="hotCompletionSubmit">Təsdiq et</button><button type="button" class="outline" id="hotCompletionCancel">Bağla</button></div></form>';
  document.body.append(modal);
  const style=document.createElement('style');style.textContent='#hotCompletionModal{z-index:270}#hotCompletionModal .modal-card{max-height:calc(100dvh - 24px);overflow:auto;padding-bottom:max(24px,env(safe-area-inset-bottom))}#hotCompletionModal textarea{display:block;width:100%;min-height:100px;resize:none;font:inherit;padding:12px;border:1px solid var(--line);border-radius:10px}#hotCompletionModal .hot-footer{position:sticky;bottom:-24px;background:var(--card);padding:16px 0;display:flex;gap:10px}#hotInstallationFields[hidden]{display:none!important}#hotInstallationFields{border:0;padding:0;margin:10px 0}#hotCompletionModal .spinner{display:inline-block}#hotApprovalList{margin-top:16px}';document.head.append(style);
  const completionLabels={
    ru:{complete:'Работа выполнена',approve:'Подтвердить завершение',reject:'Вернуть на доработку',
      result:'Итог работы',reason:'Причина',confirm:'Подтвердить',close:'Закрыть',required:'Укажите итог работы или причину.',reward:'Начисление исполнителю'},
    az:{complete:'Sifarişi tamamla',approve:'Tamamlanmanı təsdiq et',reject:'Düzəlişə qaytar',
      result:'Nəticə',reason:'Səbəb',confirm:'Təsdiq et',close:'Bağla',required:'Nəticə və ya səbəb yazın.',reward:'İcraçının balansına yazılacaq'},
    en:{complete:'Complete order',approve:'Approve completion',reject:'Return for revision',
      result:'Work summary',reason:'Reason',confirm:'Confirm',close:'Close',required:'Enter a work summary or reason.',reward:'Executor credit'}
  };
  const labels=()=>completionLabels[window.tenantI18n?.language]||completionLabels.az;
  const installationLabels={
    ru:{complete:'Работа выполнена',approve:'Подтвердить установку',reject:'Вернуть установку на доработку',amount:'Сумма мастера, ₼',
      manager:'Проектный менеджер',choose:'Выбери проектного менеджера',missing:'Укажи сумму мастера и проектного менеджера.',
      hint:'Ставка и доставка зафиксируются. Заказ перейдёт проектному менеджеру. Мастеру начислится вознаграждение после финального подтверждения заказа.'},
    az:{complete:'Quraşdırmanı təhvil ver',approve:'Quraşdırmanı təsdiq et',reject:'Quraşdırmanı düzəlişə qaytar',amount:'Ustanın haqqı, AZN',
      manager:'Layihə meneceri',choose:'Layihə menecerini seçin',missing:'Ustanın haqqını və layihə menecerini göstərin.',
      hint:'Ustanın haqqı və çatdırılma tarifi qeydə alınır. Sifariş layihə menecerinə keçir. Məbləğ yekun təsdiqdən sonra hesaba yazılır.'},
    en:{complete:'Submit installation',approve:'Approve installation',reject:'Return installation for revision',amount:'Installer amount, AZN',
      manager:'Project manager',choose:'Select a project manager',missing:'Enter the installer amount and choose a project manager.',
      hint:'The rate and delivery reward are recorded. The order goes to the project manager. The installer is credited after final approval.'}
  };
  const installLabels=()=>installationLabels[window.tenantI18n?.language]||installationLabels.az;
  const stageApproval=(row,action,command=null)=>action==='approve'&&
    (row.installation_stage==='installation'||Object.hasOwn(command||{},'installation_amount'));
  const formatMoney=value=>String(value??'').trim().replace(',','.');
  const validMoney=value=>/^\d{1,9}(?:\.\d{1,2})?$/.test(value);
  let managerLoading=false;
  const reviewErrors={
    hot_order_owner_review_only:{ru:'Подтвердить выполнение может только владелец компании.',az:'Tamamlanmanı yalnız şirkət sahibi təsdiqləyə bilər.',en:'Only the company owner can review this order.'},
    hot_order_owner_self_review_forbidden:{ru:'Нельзя согласовать собственный заказ.',az:'Öz sifarişinizi təsdiqləyə bilməzsiniz.',en:'You cannot review your own order.'},
    hot_order_owner_review_unavailable:{ru:'Согласование владельцем сейчас недоступно. Заказ остаётся в работе.',az:'Şirkət sahibinin təsdiqi hazırda mümkün deyil. Sifariş icrada qalır.',en:'Owner approval is unavailable. The order remains in progress.'}
  };

  const key=()=>`crm-hot-completion:${profile.tenant_id}:${profile.telegram_id}`;
  const notice=(id,text)=>{$(id).textContent=text||'';$(id).classList.toggle('show',!!text);};
  const canReview=()=>capabilities.modules?.hot_orders&&capabilities.actions?.hot_orders?.update===true&&capabilities.hot_orders?.can_review!==false;
  async function api(url,data) {
    const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...(data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})});
    const body=await response.json();if(!response.ok||!body.success){const error=Error(reviewErrors[body.code]?.[window.tenantI18n?.language]||body.error||'Sorğu alınmadı.');error.status=response.status;throw error;}return body;
  }
  const pricing=()=>window.tenantHotOrderReward;
  function reviewReward(row) {
    const base=row.installation_stage!=null?row.installation_amount:row.reward_amount;
    const totals=pricing();
    return totals?.contract(row)?totals.line(base,row.delivery_reward_amount,row.total_reward_amount,row.installation_stage!=null):
      labels().reward+': '+(base??'—')+' AZN';
  }
  function render() {
    $('hotApprovalList').innerHTML=rows.map(row=>`<article class="hot-card"><h2>${esc(row.client_name)}</h2><p>${esc(row.service_name)}</p><p class="badge">${esc(reviewReward(row))}</p><p class="hot-text">${esc(row.description)}</p><h3>Nəticə</h3><p class="hot-text">${esc(row.result_text)}</p><div class="hot-actions">${row.actions?.approve?`<button class="primary" data-review="approve" data-id="${esc(row.id)}">${esc(row.installation_stage==='installation'?installLabels().approve:labels().confirm)}</button>`:''}${row.actions?.reject?`<button class="outline" data-review="reject" data-id="${esc(row.id)}">Düzəlişə qaytar</button>`:''}</div></article>`).join('')||'<div class="empty">Təsdiq gözləyən sifariş yoxdur.</div>';
    $('hotApprovalMore').hidden=rows.length>=total;
  }
  async function load(append=false) {
    if(!canReview()||loading||busy)return;const version=generation;loading=true;$('hotApprovalRefresh').disabled=true;notice('hotApprovalNotice','');
    try {const body=await api(`/api/platform/hot-orders?approvals=1&limit=50&offset=${append?rows.length:0}&${new URLSearchParams({expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id})}`);if(version!==generation)return;
      rows=append?rows.concat(body.orders||[]):body.orders||[];total=body.total||0;render();
    }catch(error){if(version===generation)notice('hotApprovalNotice',error.message);}
    finally{if(version===generation){loading=false;$('hotApprovalRefresh').disabled=false;}}
  }
  function resize(){const field=$('hotCompletionText');field.style.height='auto';field.style.height=field.scrollHeight+'px';}
  function open(row,action){
    if(busy||!row?.actions?.[action]||(action!=='complete'&&!canReview()))return;selected={row,action};payload=null;
    try{payload=JSON.parse(sessionStorage.getItem(key())||'null');}catch{}
    if(payload&&(payload.order_id!==row.id||payload.action!==action)){notice('hotApprovalNotice','Əvvəlki əməliyyatı tamamlayın.');return;}
    const c=labels(),install=installLabels(),selectedNow=selected,version=generation;
    const installing=stageApproval(row,action,payload);
    $('hotCompletionTitle').textContent=(installing||row.installation_stage==='installation'?install:c)[action];
    const installation=$('hotInstallationFields'),amount=$('hotInstallationAmount'),manager=$('hotInstallationManager');
    installation.hidden=!installing;installation.disabled=!installing||!!payload;
    amount.value=String(payload?.installation_amount??row.installation_amount??'');
    const breakdown=$('hotInstallationRewardBreakdown');
    const renderAmount=()=>{
      const helper=pricing(), visible=installing&&helper?.contract(row);
      breakdown.hidden=!visible;
      breakdown.textContent=visible?helper.line(amount.value,row.delivery_reward_amount,helper.sum(amount.value,row.delivery_reward_amount),true):'';
    };
    amount.oninput=renderAmount;renderAmount();
    amount.required=installing;manager.required=installing;
    $('hotInstallationAmountLabel').textContent=install.amount;$('hotInstallationManagerLabel').textContent=install.manager;
    managerLoading=installing&&!payload;
    manager.innerHTML=installing?(payload?`<option value="${esc(payload.project_manager_id)}">${esc(payload.project_manager_id)}</option>`:
      `<option value="">${esc(install.choose)}</option>`):'';
    if(payload?.project_manager_id)manager.value=String(payload.project_manager_id);
    $('hotCompletionSubmit').disabled=managerLoading;
    if(managerLoading){
      const query=new URLSearchParams({relation:'installation_assignees',order_id:row.id,expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id});
      void api('/api/platform/hot-orders?'+query).then(data=>{
        if(version!==generation||selected!==selectedNow)return;
        manager.innerHTML=`<option value="">${esc(install.choose)}</option>`+(data.assignees||[]).map(person=>
          `<option value="${esc(person.id)}">${esc(person.label||person.id)}</option>`).join('');
        manager.value='';managerLoading=!(data.assignees||[]).length;
        if(managerLoading)notice('hotCompletionNotice',install.choose);
      }).catch(error=>{if(version===generation&&selected===selectedNow)notice('hotCompletionNotice',error.message);})
        .finally(()=>{if(version===generation&&selected===selectedNow)$('hotCompletionSubmit').disabled=managerLoading;});
    }
    $('hotCompletionPrompt').textContent=action==='reject'?c.reason:c.result;
    $('hotCompletionSubmit').textContent=c.confirm;$('hotCompletionCancel').textContent=c.close;
    $('hotCompletionResult').textContent=(row.result_text||'')+(installing?'\n'+install.hint:action==='approve'&&(row.installation_stage!=='project'||row.installation_settled===false&&pricing()?.contract(row)) ? '\n'+reviewReward(row) : '');$('hotCompletionLabel').hidden=action==='approve';
    const field=$('hotCompletionText');field.value=payload?.result_text||payload?.reason||'';field.required=action!=='approve';field.disabled=!!payload;
    notice('hotCompletionNotice',payload?'Əvvəlki sorğunu yenidən yoxlayın.':'');modal.classList.add('show');resize();
  }
  function close(){if(!busy)modal.classList.remove('show');}
  $('hotCompletionForm').onsubmit=async event=>{
    event.preventDefault();if(busy||!selected||!profile||managerLoading)return;
    if(!payload){const text=$('hotCompletionText').value.trim();if(selected.action!=='approve'&&!text){notice('hotCompletionNotice',labels().required);return;}
      let installation={};
      if(stageApproval(selected.row,selected.action)){
        const amount=formatMoney($('hotInstallationAmount').value),manager=$('hotInstallationManager').value;
        if(!validMoney(amount)||!manager){notice('hotCompletionNotice',installLabels().missing);return;}
        installation={installation_amount:amount,project_manager_id:manager};
      }
      payload={action:selected.action,order_id:selected.row.id,request_id:crypto.randomUUID(),expected_updated_at:selected.row.updated_at,
        expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id,[selected.action==='complete'?'result_text':'reason']:text,...installation};}
    const savedKey=key(),version=generation,command=payload;
    try{sessionStorage.setItem(savedKey,JSON.stringify(command));}catch{notice('hotCompletionNotice','Brauzer yaddaşını aktiv edin.');return;}
    busy=true;$('hotInstallationFields').disabled=true;$('hotCompletionSubmit').disabled=true;$('hotCompletionText').disabled=true;$('hotCompletionSubmit').innerHTML='<i class="spinner"></i>Gözləyin…';
    try{await api('/api/platform/hot-orders',command);sessionStorage.removeItem(savedKey);if(version!==generation)return;
      payload=null;busy=false;close();document.dispatchEvent(new CustomEvent('tenant-hot-order-changed'));await load();
    }catch(error){if(version!==generation)return;notice('hotCompletionNotice',error.message);if(error.status&&error.status<500){sessionStorage.removeItem(savedKey);payload=null;$('hotCompletionText').disabled=false;$('hotInstallationFields').disabled=!stageApproval(selected.row,selected.action);}}
    finally{if(version===generation){busy=false;$('hotCompletionSubmit').disabled=false;$('hotCompletionSubmit').textContent=payload?'Eyni sorğunu yoxla':labels().confirm;}}
  };
  function tab(hot){$('systemApprovalsHost').hidden=hot;$('hotApprovalsHost').hidden=!hot;if(hot)load();}
  $('systemApprovalTab').onclick=()=>tab(false);$('hotApprovalTab').onclick=()=>tab(true);
  $('hotApprovalRefresh').onclick=()=>load();$('hotApprovalMore').onclick=()=>load(true);
  $('hotApprovalList').onclick=event=>{const button=event.target.closest('[data-review]');if(button)open(rows.find(row=>row.id===button.dataset.id),button.dataset.review);};
  $('hotCompletionClose').onclick=close;$('hotCompletionCancel').onclick=close;$('hotCompletionText').oninput=resize;
  nav.addEventListener('click',()=>{if(!nav.hidden)tab(canReview());});
  document.addEventListener('tenant-hot-order-command',event=>open(event.detail.row,event.detail.action));
  function apply(data){const next=JSON.stringify([data.member,data.capabilities]),changed=next!==scope;
    if(next!==scope){scope=next;generation++;busy=loading=false;rows=[];total=0;payload=selected=null;managerLoading=false;$('hotInstallationFields').hidden=true;$('hotInstallationAmount').value='';$('hotInstallationManager').innerHTML='';modal.classList.remove('show');$('hotApprovalList').innerHTML='';$('hotCompletionResult').textContent='';$('hotCompletionText').value='';notice('hotApprovalNotice','');notice('hotCompletionNotice','');$('hotCompletionSubmit').disabled=false;$('hotApprovalRefresh').disabled=false;}
    profile=data.member;capabilities=data.capabilities||{};nav.hidden=!['owner','admin'].includes(profile.role)||!(capabilities.modules?.tasks||canReview()||capabilities.modules?.deals);nav.style.display=nav.hidden?'none':'';
    $('hotApprovalTab').hidden=!canReview();$('systemApprovalTab').hidden=!(capabilities.modules?.tasks||capabilities.modules?.deals);
    if(changed&&capabilities.modules?.hot_orders){
      try{const saved=JSON.parse(sessionStorage.getItem(key())||'null');
        if(saved&&['complete','approve','reject'].includes(saved.action)&&String(saved.expected_tenant_id)===String(profile.tenant_id)&&String(saved.expected_user_id)===String(profile.telegram_id)&&
          (saved.action==='complete'||canReview()))open({id:saved.order_id,updated_at:saved.expected_updated_at,actions:{[saved.action]:true}},saved.action);
      }catch{}
    }
    if(new URLSearchParams(window.location?.search||'').get('view')==='approvals'&&!nav.hidden&&!nav.classList.contains('active'))nav.click();
  }
  document.addEventListener('tenant-profile',event=>apply(event.detail));
  const initial=generation;api('/api/platform/me').then(data=>{if(initial===generation)apply(data);}).catch(()=>{});
})();
