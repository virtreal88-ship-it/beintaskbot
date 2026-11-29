/* Tenant ledger UI. Explicit administrator commands, never real bank transfers. */
(() => {
  const $=id=>document.getElementById(id),nav=document.querySelector('[data-view="finance"]');
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let profile,capabilities={},financeCaps=null,scope='',epoch=0,loading=false,memberLoading=false,busy=false,offset=0,total=0,rows=[],members=[],member=0,active=true,pending=null,action='credit',source=null,lastRead=null;
  const modal=document.createElement('div');modal.id='financeModal';modal.className='modal';
  modal.innerHTML='<form class="modal-card" id="financeForm"><div class="modal-head"><h2 id="financeTitle"></h2><button class="close" type="button" id="financeClose">×</button></div><p id="financeTarget"></p><label id="financeAmountLabel">Məbləğ (AZN)<input id="financeAmount" inputmode="decimal" placeholder="100.00" maxlength="32"></label><label>Səbəb<textarea id="financeNote" maxlength="2000" required></textarea></label><p class="sub">Yalnız proqramdakı balans dəyişir. Bank köçürməsi edilmir.</p><div id="financeFormNotice" class="notice" role="status"></div><div class="finance-footer"><button type="submit" class="primary" id="financeSubmit">Təsdiq et</button><button type="button" class="outline" id="financeCancel">Bağla</button></div></form>';
  document.body.append(modal);
  const style=document.createElement('style');style.textContent='#view-finance .top{flex-wrap:wrap}#financeMember{max-width:240px;padding:9px;border:1px solid var(--line);border-radius:9px}#financeModal{z-index:50}#financeModal .modal-card{max-height:calc(100dvh - 24px);overflow:auto;padding-bottom:max(24px,env(safe-area-inset-bottom))}#financeModal label{display:grid;gap:8px;margin:14px 0}#financeModal input,#financeModal textarea{font:inherit;width:100%;padding:12px;border:1px solid var(--line);border-radius:10px}#financeModal textarea{resize:none;min-height:90px}#financeModal .finance-footer{position:sticky;bottom:-24px;padding:16px 0;background:white;display:flex;gap:10px}#financeModal .spinner{display:inline-block}';document.head.append(style);
  const key=()=>`crm-finance:${profile.tenant_id}:${profile.telegram_id}`;
  const readable=()=>typeof capabilities.pages?.finance==='boolean'?capabilities.pages.finance:!!capabilities.modules?.finance;
  const privileged=()=>['owner','admin'].includes(profile?.role)&&(typeof financeCaps?.can_write==='boolean'?financeCaps.can_write:!!capabilities.modules?.finance);
  const selectable=()=>typeof financeCaps?.can_select_members==='boolean'?financeCaps.can_select_members:privileged();
  function acceptCaps(body){const next={...financeCaps};for(const key of ['can_write','can_select_members','can_view_all'])if(typeof body[key]==='boolean')next[key]=body[key];if(body.read_scope)next.read_scope=body.read_scope;financeCaps=next;}
  const notice=(id,text)=>{$(id).textContent=text||'';$(id).classList.toggle('show',!!text);};
  async function api(url,data){const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...(data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})});const body=await response.json();if(!response.ok||!body.success){const error=Error(body.error||'Sorğu alınmadı.');error.status=response.status;throw error;}return body;}
  function buttons(){
    for(const id of ['financeCredit','financeDebit']){$(id).hidden=!privileged()||!active;$(id).disabled=loading||busy||memberLoading;}
    $('financePrev').disabled=loading||busy||offset===0;$('financeNext').disabled=loading||busy||offset+50>=total;
    $('financeMember').disabled=loading||busy||memberLoading;$('financeMember').hidden=!selectable();$('financeRefresh').disabled=loading||busy;
  }
  function render(){
    const labels={credit:'Mədaxil',debit:'Məxaric',reverse:'Əks əməliyyat'};
    $('financeEntries').innerHTML=rows.map(row=>`<article class="hot-card"><header><h2>${esc(row.amount)} AZN</h2><span class="badge">${esc(labels[row.kind])}</span></header><p class="hot-text">${esc(row.note)}</p><div class="sub">${esc(row.created_at?.replace('T',' ').slice(0,19))} UTC · ${esc(row.actor_name||'Administrator')}</div>${row.reverses_id?`<div class="sub">Əvvəlki əməliyyat: ${esc(row.reverses_id)}</div>`:''}${privileged()&&row.kind!=='reverse'?`<button class="outline" data-finance-reverse="${esc(row.id)}" style="margin-top:10px">Geri al</button>`:''}</article>`).join('')||'<div class="empty">Əməliyyat yoxdur.</div>';
    $('financePage').textContent=total?`${offset+1}–${Math.min(offset+rows.length,total)} / ${total}`:'0';buttons();
  }
  function memberOptions(hasMore=false){
    $('financeMember').innerHTML=members.map(row=>`<option value="${esc(row.telegram_id)}">${esc(row.display_name)}${row.active?'':' (deaktiv)'}</option>`).join('')+(hasMore?'<option value="__more__">Daha çox əməkdaş…</option>':'');
    $('financeMember').value=String(member);
  }
  async function loadMembers(append=false){
    if(!readable()||!selectable()||memberLoading)return;const version=epoch;memberLoading=true;buttons();
    try{const body=await api(`/api/platform/finance?members=1&limit=100${append?'&offset='+members.length:''}`);if(version!==epoch)return;
      acceptCaps(body);members=append?[...members,...(body.members||[])]:body.members||[];
      if(!members.some(row=>String(row.telegram_id)===String(member)))member=Number(members[0]?.telegram_id||0);
      memberOptions(body.has_more===true);
    }catch(error){if(version===epoch){members=[];memberOptions();notice('financeNotice',error.message);}}
    finally{if(version===epoch){memberLoading=false;buttons();}}
  }
  async function load(target=0){
    if(!readable()||!member||loading||busy)return;const version=epoch,selected=member;loading=true;buttons();notice('financeNotice','');
    const same=lastRead?.member===selected&&lastRead.target===target;
    if(!same){lastRead=null;rows=[];total=0;$('financeEntries').innerHTML='';$('financeBalance').textContent='Balans: —';}
    try{const body=await api(`/api/platform/finance?member_id=${encodeURIComponent(selected)}&limit=50&offset=${target}`);if(version!==epoch||selected!==member)return;
      acceptCaps(body);rows=body.entries||[];total=body.total||0;offset=target;active=body.active;lastRead={member:selected,target,at:Date.now()};$('financeBalance').textContent=`${body.display_name}: ${body.balance} ${body.currency}`;render();
      if(selectable()&&!members.length)await loadMembers();
    }catch(error){if(version===epoch){financeCaps={...financeCaps,can_write:false};if(!same||[401,403,404,409].includes(error.status)){lastRead=null;rows=[];total=0;$('financeBalance').textContent='Balans: —';}if(error.status===403||error.status===404){members=[];memberOptions();if(error.status===403)financeCaps.can_select_members=false;else await loadMembers();}render();notice('financeNotice',error.message);}}
    finally{if(version===epoch){loading=false;buttons();}}
  }
  function lock(on){$('financeAmount').disabled=on;$('financeNote').disabled=on;$('financeSubmit').disabled=busy;}
  function resize(){const field=$('financeNote');field.style.height='auto';field.style.height=field.scrollHeight+'px';}
  function open(nextAction='credit',entry=null){
    if(!privileged()||busy||loading||memberLoading)return;pending=null;try{pending=JSON.parse(sessionStorage.getItem(key())||'null');}catch{}
    if(pending){action=pending.action;source=pending.entry_id||null;}else{action=nextAction;source=entry?.id||null;}
    $('financeTitle').textContent={credit:'Mədaxil',debit:'Məxaric',reverse:'Əməliyyatı geri al'}[action];
    $('financeTarget').textContent=members.find(row=>String(row.telegram_id)===String(pending?.member_id||member))?.display_name||profile.display_name||'Əməkdaş';
    $('financeAmountLabel').hidden=action==='reverse';$('financeAmount').required=action!=='reverse';$('financeAmount').value=pending?.amount||'';$('financeNote').value=pending?.note||'';
    notice('financeFormNotice',pending?'Əvvəlki sorğunun nəticəsini eyni ID ilə yoxlayın.':'');lock(!!pending);modal.classList.add('show');resize();
  }
  function close(){if(!busy)modal.classList.remove('show');}
  $('financeForm').onsubmit=async event=>{
    event.preventDefault();if(busy||!privileged())return;
    if(!pending){const note=$('financeNote').value.trim(),amount=$('financeAmount').value.trim();if(!note||(action!=='reverse'&&!amount)){notice('financeFormNotice','Məbləğ və səbəb lazımdır.');return;}
      pending={action,member_id:member,request_id:crypto.randomUUID(),expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id,note,...(action==='reverse'?{entry_id:source}:{amount})};}
    const savedKey=key(),version=epoch,data=pending;
    try{sessionStorage.setItem(savedKey,JSON.stringify(data));}catch{notice('financeFormNotice','Brauzer yaddaşını aktiv edin.');return;}
    busy=true;lock(true);$('financeSubmit').innerHTML='<i class="spinner"></i>Gözləyin…';buttons();
    try{await api('/api/platform/finance',data);sessionStorage.removeItem(savedKey);if(version!==epoch)return;
      pending=null;busy=false;close();await load();
    }catch(error){if(version!==epoch)return;if(error.status===403)financeCaps={...financeCaps,can_write:false};notice('financeFormNotice',error.message);if(error.status&&error.status<500){sessionStorage.removeItem(savedKey);pending=null;lock(false);}}
    finally{if(version===epoch){busy=false;lock(!!pending);$('financeSubmit').textContent=pending?'Eyni sorğunu yoxla':'Təsdiq et';buttons();}}
  };
  async function apply(data){const next=JSON.stringify([data.member?.tenant_id,data.member?.telegram_id,data.member?.role,data.member?.active,data.member?.department_id,data.member?.permissions,data.capabilities?.finance,data.capabilities?.pages?.finance,data.capabilities?.modules?.finance,data.role_permissions]);if(next===scope)return;scope=next;epoch++;const version=epoch;
    profile=data.member;capabilities=data.capabilities||{};financeCaps=capabilities.finance||null;busy=loading=memberLoading=false;rows=[];members=[];member=profile?.telegram_id;total=offset=0;lastRead=null;pending=null;active=true;modal.classList.remove('show');
    $('financeEntries').innerHTML='';$('financeMember').innerHTML='';$('financeBalance').textContent='Balans: —';$('financeNote').value='';$('financeAmount').value='';$('financeTarget').textContent='';notice('financeNotice','');notice('financeFormNotice','');buttons();
    $('financeMember').hidden=!selectable();if(!readable())return;
    if(selectable()){await loadMembers();if(version!==epoch)return;
      if(privileged()){try{const saved=JSON.parse(sessionStorage.getItem(key())||'null');if(saved&&String(saved.expected_tenant_id)===String(profile.tenant_id)&&String(saved.expected_user_id)===String(profile.telegram_id)&&['credit','debit','reverse'].includes(saved.action))open();}catch{}}
    }
    if(version===epoch&&$('view-finance').classList.contains('active'))revisit();
  }
  $('financeCredit').onclick=()=>open('credit');$('financeDebit').onclick=()=>open('debit');$('financeRefresh').onclick=()=>load();$('financePrev').onclick=()=>load(Math.max(0,offset-50));$('financeNext').onclick=()=>load(offset+50);
  $('financeMember').onchange=async()=>{if(loading||busy||memberLoading)return;if($('financeMember').value==='__more__'){await loadMembers(true);return;}member=Number($('financeMember').value);await load();};$('financeEntries').onclick=event=>{const button=event.target.closest('[data-finance-reverse]');if(button)open('reverse',rows.find(row=>row.id===button.dataset.financeReverse));};
  $('financeClose').onclick=close;$('financeCancel').onclick=close;$('financeNote').oninput=resize;const revisit=()=>{if(lastRead?.member!==member||!lastRead||Date.now()-lastRead.at>=30000)return load(offset);};
  nav.addEventListener('click',revisit);
  document.addEventListener('tenant-view',event=>{if(event.detail?.view==='finance')revisit();});
  for(const event of ['tenant-auth-pending','tenant-auth-invalid'])document.addEventListener(event,()=>{void apply({member:null,capabilities:{}});});
  document.addEventListener('tenant-profile',event=>apply(event.detail));const initial=epoch;api('/api/platform/me').then(data=>{if(initial===epoch)apply(data);}).catch(()=>{});
})();
