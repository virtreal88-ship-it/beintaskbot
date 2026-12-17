/* Presentation only. CRM access and workflow decisions remain server-owned. */
(() => {
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function columns(rows, catalog = []) {
    const pipelines = new Map(catalog.map(p => [String(p.pipeline_id), {...p, stages: (p.stages || []).map(s => ({...s, rows: []}))}]));
    for (const row of rows) {
      const pid = String(row.pipeline_id || 0), sid = String(row.status_id || 0);
      if (!pipelines.has(pid)) pipelines.set(pid, {pipeline_id: pid, name: '', stages: []});
      const pipeline = pipelines.get(pid);
      let stage = pipeline.stages.find(s => String(s.stage_id) === sid);
      if (!stage) { stage = {stage_id: sid, name: row.stage_name || 'Mərhələ göstərilməyib', rows: []}; pipeline.stages.push(stage); }
      stage.rows.push(row);
    }
    for (const pipeline of pipelines.values()) for (const stage of pipeline.stages)
      stage.rows.sort((a,b) => (Date.parse(b.source_updated_at || b.synced_at) || 0) - (Date.parse(a.source_updated_at || a.synced_at) || 0));
    return [...pipelines.values()];
  }
  function date(value) {
    if (!value) return '—';
    const d = new Date(value); if (Number.isNaN(d.getTime())) return '—';
    const pad = v => String(v).padStart(2,'0');
    return `${pad(d.getDate())}/${pad(d.getMonth()+1)}/${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  if (typeof module !== 'undefined' && module.exports) { module.exports = {columns, date, escape}; return; }
  const $ = id => document.getElementById(id);
  let catalog = [], mode = 'board', pipelineFilter = '';
  const css = document.createElement('style');
  css.textContent = `
    :root{--paper:#f4f6f8;--line:#e5e9ed;--ink:#172b32;--muted:#73818a}
    aside{background:#132c2c;padding:26px 16px}.brand{font-size:17px;letter-spacing:-.4px}.mark{display:none}.company{margin:8px 12px;color:#9fb5b5}.nav{flex:1;display:flex;flex-direction:column;gap:6px}.nav .settings{margin-top:auto}.nav button{padding:12px;gap:12px;font-size:14px}.nav svg{width:19px;height:19px;flex:none}.nav button.active{background:#25504b}
    main{padding:30px 28px 64px}.top{margin-bottom:22px}.top h1{font-size:27px;letter-spacing:-.7px;font-weight:650}.eyebrow{display:none}.top p{font-size:13px;margin-top:6px}.toolbar{margin:0 0 20px;gap:10px}.refresh,.primary{border-radius:8px;padding:10px 14px;font-size:14px}.table{border-radius:12px}.row{width:100%;background:white;text-align:left}.panel{border-radius:12px;padding:22px}.panel h2{font-weight:650}.panel p{font-size:13px;line-height:1.6}button:focus-visible,a:focus-visible,select:focus-visible{outline:3px solid #7bc7b5;outline-offset:2px}
    .workspace-controls{display:flex;gap:8px;align-items:center}.workspace-controls select{max-width:220px;border:1px solid var(--line);background:white;border-radius:8px;padding:10px;color:var(--ink)}.workspace-modes{display:flex;background:#e9eef0;padding:3px;border-radius:9px}.workspace-modes button{padding:7px 11px;border-radius:7px;background:transparent;color:var(--muted);font-size:13px}.workspace-modes button[aria-pressed=true]{background:white;color:var(--ink);box-shadow:0 1px 3px #20343a15}
    #dealsList.workspace-board{background:none;border:0;overflow:visible}.workspace-pipeline{margin:0 0 28px}.workspace-pipeline h2{font-size:15px;font-weight:650;margin:0 0 12px}.workspace-lanes{display:flex;gap:14px;overflow-x:auto;padding:0 0 12px;overscroll-behavior-x:contain}.workspace-lane{flex:0 0 276px;background:#edf1f3;border:1px solid #e4e9ec;border-radius:12px;padding:10px;min-height:170px}.workspace-lane-header{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:5px 3px 13px;font-size:13px;font-weight:650}.workspace-lane-header span{background:#dce5e7;color:#61747a;border-radius:6px;padding:2px 7px;font-size:12px}.workspace-card{display:block;width:100%;background:white;text-align:left;border:1px solid #e1e7ea;border-radius:10px;padding:15px;margin-bottom:10px;box-shadow:0 2px 4px #20343a04;transition:border-color .15s}.workspace-card:hover{border-color:#8ebbb0}.workspace-card strong{display:block;font-size:14px;overflow-wrap:anywhere;line-height:1.5}.workspace-phone{display:block;font-size:13px;color:#2b7367;margin:4px 0 10px}.workspace-card .sub{white-space:normal;overflow-wrap:anywhere;font-size:12px}.workspace-card-footer{display:flex;justify-content:space-between;gap:8px;margin-top:13px;color:#88969b;font-size:11px}.workspace-empty{padding:28px 8px;text-align:center;color:#88969b;font-size:12px}
    .settings-sections{display:flex;gap:5px;flex-wrap:wrap;border-bottom:1px solid var(--line);margin:0 0 22px;padding-bottom:12px}.settings-sections button{padding:9px 14px;border-radius:8px;background:transparent;color:var(--muted);font-size:14px}.settings-sections button[aria-selected=true]{background:var(--brand-soft,var(--paper));color:var(--brand,var(--ink));font-weight:650}#profile-company-settings [data-settings-section][hidden]{display:none!important}#profile-company-settings>.panel{margin-bottom:16px}#profile-company-settings>.grid{align-items:start}.profile-account-settings,.profile-company-settings,.legacy-settings-panels{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;min-width:0;max-width:100%}.profile-account-settings>*,.profile-company-settings>*,.legacy-settings-panels>*{min-width:0;max-width:100%}.legacy-settings-panels[hidden]{display:none!important}.settings-help{font-size:13px;color:var(--muted);margin:-7px 0 20px}#view-profile>.settings-sections[hidden],#view-profile>.settings-sections button[hidden]{display:none!important}#view-profile>.settings-sections{scroll-margin-top:16px}
    /* Pair the existing cards without reparenting React content or changing panel access. */
    #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden]))>#profile-account-settings:not([hidden]),
    #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden]))>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden]),
    #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden]))>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden])>:has(>[data-profile-active-sessions]){display:contents}
    #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden]))>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden])>:has(>[data-profile-active-sessions])>*{grid-column:1/-1;min-width:0}
    #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden]))>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden])>:has(>[data-profile-active-sessions])>[data-profile-active-sessions],
    #profile-company-settings:has(>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden]) [data-profile-active-sessions])>#profileInterfaceLanguage:not([hidden]):has(>#summaryLanguageSettings:not([hidden])){
      order:5;min-width:0;margin:0;
    }
    #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden])):has(>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden]) [data-profile-active-sessions])>#companyManagement{order:10}
    @media(min-width:981px){
      #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden])):has(>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden]) [data-profile-active-sessions]){
        grid-template-columns:repeat(2,minmax(0,1fr));
      }
      #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden])):has(>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden]) [data-profile-active-sessions])>*{grid-column:1/-1}
      #profile-company-settings:has(>#profileInterfaceLanguage:not([hidden])>#summaryLanguageSettings:not([hidden]))>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden])>:has(>[data-profile-active-sessions])>[data-profile-active-sessions],
      #profile-company-settings:has(>#profile-account-settings:not([hidden])>#chakra-settings-root:not([hidden]) [data-profile-active-sessions])>#profileInterfaceLanguage:not([hidden]):has(>#summaryLanguageSettings:not([hidden])){
        grid-column:auto;align-self:stretch;
      }
    }
    #view-profile .profile-section-save{margin-inline-start:auto;flex:none;align-self:flex-start}#profile-company-settings > #profile-account-settings{margin-block-end:16px}
    #profile-company-settings>#profileInterfaceLanguage{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:stretch;gap:16px;margin:0;width:100%;box-sizing:border-box}
    #profileInterfaceLanguage>.panel{min-width:0;margin:0;padding:16px;border:1px solid var(--line);border-radius:12px;background:var(--card,#fff);box-shadow:none}
    #profileInterfaceLanguage .profile-interface-language-heading{display:grid;align-content:start;gap:10px}
    #profileInterfaceLanguage h2{margin:0;color:var(--ink);font-size:16px;line-height:1.35}
    #profileInterfaceLanguage .app-account-language{padding:0;margin:0;width:100%}
    #profileInterfaceLanguage .app-account-language>span{display:none}
    #profileInterfaceLanguage select{width:100%;min-width:0;box-sizing:border-box;background:var(--card,#fff);color:var(--ink)}
    #profile-company-settings>#profileInterfaceLanguage:not(:has(>.profile-interface-language-heading)),#profile-company-settings>#profileInterfaceLanguage:has(>#summaryLanguageSettings[hidden]),#profile-company-settings>#profileInterfaceLanguage:not(:has(>#summaryLanguageSettings)){grid-template-columns:minmax(0,1fr)}
    #profileInterfaceLanguage:not(:has(>.profile-interface-language-heading,>#summaryLanguageSettings:not([hidden]))){display:none!important}
    #profileInterfaceLanguageControl:empty{display:none} #profileInterfaceLanguageControl{padding:0;margin:0;border:0;box-shadow:none;background:transparent}
    #profileInterfaceLanguageControl>.profile-interface-language-heading{display:grid;gap:4px;padding:0;margin:0;min-width:0;border:0;border-radius:0;box-shadow:none;background:transparent}
    #profileInterfaceLanguageControl h2{font-size:12px;line-height:1.25;font-weight:600;margin:0;color:var(--muted)}
    #profileInterfaceLanguageControl .app-account-language{padding:0;margin:0;min-height:0;border:0;border-radius:0;box-shadow:none;background:transparent}
    #profileInterfaceLanguageControl .app-account-language>span{display:none}
    #profileInterfaceLanguageControl select{width:100%;min-width:76px}
    @media(max-width:760px){#profile-company-settings>#profileInterfaceLanguage{grid-template-columns:minmax(0,1fr);gap:12px}}
    #view-profile .profile-section-save[hidden],#profile-company-settings [data-profile-header-save-source]{display:none!important}
    @media(max-width:760px){#view-profile>.top{flex-wrap:nowrap;gap:10px}#view-profile>.top>div:first-child{min-width:0;flex:1 1 auto}}
    @media(max-width:760px){aside{padding:10px 12px;gap:10px}.brand{font-size:14px}.nav{flex-direction:row;flex:0 1 auto}.nav button{font-size:0;padding:10px}.nav svg{width:20px;height:20px}.nav .settings{margin-top:0}main{padding:22px 16px 84px}.top h1{font-size:23px}.toolbar{gap:10px}.workspace-controls{width:100%;justify-content:space-between}.workspace-controls select{min-width:0;max-width:55%;flex:1}.workspace-lane{flex-basis:calc(100vw - 48px);max-width:340px}.settings-sections{flex-wrap:nowrap;overflow-x:auto}.settings-sections button{white-space:nowrap}.panel{padding:18px}.workspace-card{padding:16px}.top p{display:block}.top a{font-size:12px;padding:8px}.search{min-width:0;flex-basis:100%}}
  `;
  document.head.append(css);
  css.textContent += `.top{justify-content:flex-start}.top>div:first-child{margin-right:auto}#profile-company-settings>.grid>.panel[data-settings-section=integrations]{grid-column:1/-1}@media(max-width:760px){.top{flex-wrap:wrap}.top>div:first-child{flex-basis:100%}}`;
  const paths = {tasks:'M9 5h10v15H5V5h4m0-2h6v4H9zM8 11h8M8 15h5',customers:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8m8-7a4 4 0 0 1 0 8m5 9v-2a4 4 0 0 0-3-4',deals:'M3 4h18v16H3zM9 4v16M15 4v16',settings:'M4 7h16M4 17h16M8 4v6M16 14v6',profile:'M20 21a8 8 0 0 0-16 0M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10',hot_orders:'M13 3c1 6-6 7-6 12a5 5 0 0 0 10 0c0-3-1-4-2-5 0 3-2 3-2 3',approvals:'M5 12l4 4L19 6',finance:'M12 3v18M17 7H9a3 3 0 0 0 0 6h6a3 3 0 0 1 0 6H6'};
  paths.linear='M4 4h16v16H4zM8 8h3v3H8zM14 8h2M8 15h8';
  paths.integrations='M8 3v4m8-4v4M6 7h12v3a6 6 0 0 1-12 0zM12 16v5';
  paths.news='M4 4h16v16H4zM8 8h8M8 12h8M8 16h5';
  function updateIcons() { document.querySelectorAll('.nav [data-view]').forEach(button => {
    const span = button.querySelector('span'), path = paths[button.dataset.view];
    if (span && path) span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg>`;
  }); }
  updateIcons();
  const toolbar = document.querySelector('#view-deals .toolbar');
  toolbar.insertAdjacentHTML('beforeend', `<div class="workspace-controls"><select id="workspacePipeline" aria-label="Vərəq"><option value="">Bütün vərəqlər</option></select><div class="workspace-modes" aria-label="Görünüş"><button type="button" data-workspace-mode="board" aria-pressed="true">Kanban</button><button type="button" data-workspace-mode="list" aria-pressed="false">Siyahı</button></div></div>`);
  function refresh() { document.dispatchEvent(new CustomEvent('tenant-deals-view-change')); }
  $('workspacePipeline').onchange = e => {pipelineFilter = e.target.value;refresh();};
  toolbar.querySelectorAll('[data-workspace-mode]').forEach(button => button.onclick = () => {
    mode = button.dataset.workspaceMode;
    toolbar.querySelectorAll('[data-workspace-mode]').forEach(b => b.setAttribute('aria-pressed', String(b === button)));
    refresh();
  });
  window.tenantDealBoard = {
    render(target, rows, openDeal) {
      target.classList.toggle('workspace-board', mode === 'board');
      const all = columns(rows,catalog);
      const options = all.map(p => `<option value="${escape(p.pipeline_id)}">${escape(p.name || 'Vərəq #'+p.pipeline_id)}</option>`).join('');
      $('workspacePipeline').innerHTML = '<option value="">Bütün vərəqlər</option>'+options;
      if (!all.some(p => String(p.pipeline_id) === pipelineFilter)) pipelineFilter = '';
      $('workspacePipeline').value = pipelineFilter;
      if (mode === 'list') return pipelineFilter ? rows.filter(r => String(r.pipeline_id) === pipelineFilter) : rows;
      target.innerHTML = all.filter(p => !pipelineFilter || String(p.pipeline_id) === pipelineFilter).map(p => `<section class="workspace-pipeline"><h2>${escape(p.name || 'Vərəq #'+p.pipeline_id)}</h2><div class="workspace-lanes">${p.stages.map(s => `<div class="workspace-lane"><div class="workspace-lane-header">${escape(s.name || 'Mərhələ #'+s.stage_id)}<span>${s.rows.length}</span></div>${s.rows.map(r => `<button type="button" class="workspace-card" data-deal="${escape(r.kommo_lead_id)}"><strong>${escape(r.contact_name || r.name || 'Adsız sövdələşmə')}</strong><span class="workspace-phone">${escape(r.phone || 'Telefon göstərilməyib')}</span><div class="sub">${escape(r.name || '')}</div><div class="workspace-card-footer"><span>#${escape(r.kommo_lead_id)}</span><time>${escape(date(r.source_updated_at || r.synced_at))}</time></div></button>`).join('') || '<div class="workspace-empty">Bu mərhələdə sövdələşmə yoxdur</div>'}</div>`).join('')}</div></section>`).join('') || '<div class="empty">Bu filtr üzrə sövdələşmə yoxdur.</div>';
      target.querySelectorAll('[data-deal]').forEach(button => button.onclick = () => openDeal(button.dataset.deal));
      return null;
    }
  };
  // Keep canonical routes and their existing access/demand guards.
  const settingsPages = ['integrations', 'employees'];
  const mainTabs = document.createElement('div');
  mainTabs.className = 'settings-sections settings-main-tabs'; mainTabs.setAttribute('role', 'tablist');
  const settingsEntry = document.createElement('button');
  settingsEntry.id='settingsFamilyNav'; settingsEntry.type='button'; settingsEntry.className='settings'; settingsEntry.setAttribute('aria-hidden','true'); settingsEntry.tabIndex=-1;
  settingsEntry.innerHTML='<span aria-hidden="true">⚙</span><span class="app-nav-label"></span>';
  document.querySelector('.nav [data-view="settings"]')?.after(settingsEntry);
  settingsEntry.onclick=()=>window.tenantOpenSettingsHub?.();
  const mainLabels = {ru:['Интеграции','Сотрудники'],az:['İnteqrasiyalar','Əməkdaşlar'],en:['Integrations','Employees']};
  const settingsTitle = document.createElement('h1'); settingsTitle.className = 'settings-family-title';
  const familyHost = document.createElement('section'); familyHost.className = 'settings-family'; familyHost.hidden = true;
  familyHost.append(settingsTitle, mainTabs);
  const firstView=document.querySelector('main > .view');
  firstView?.parentElement?.insertBefore(familyHost, firstView);
  settingsPages.forEach(view => {
    const button = document.createElement('button'); button.type='button'; button.dataset.settingsPage=view; button.setAttribute('role','tab');
    button.onclick=()=>window.tenantAppNavigate?.(view,true); mainTabs.append(button);
  });
  function showSettingsFamily() {
    const language=window.tenantI18n?.language||document.documentElement.lang,labels=mainLabels[language]||mainLabels.az;
    const active=document.querySelector('.view.active')?.id?.replace('view-','');
    familyHost.hidden=!settingsPages.includes(active);
    settingsTitle.textContent=({ru:'Настройки',az:'Tənzimləmələr',en:'Settings'})[language]||'Tənzimləmələr';
    mainTabs.querySelectorAll('button').forEach((button,index)=>{
      const original=document.querySelector('.nav [data-view="'+button.dataset.settingsPage+'"]');
      button.textContent=labels[index]; button.hidden=!original||original.hidden||original.style.display==='none';
      button.setAttribute('aria-selected',String(active===button.dataset.settingsPage));
    });
    settingsEntry.hidden=![...mainTabs.querySelectorAll('button')].some(button=>!button.hidden);
    settingsEntry.title=settingsTitle.textContent;
    settingsEntry.querySelector('.app-nav-label').textContent=settingsTitle.textContent;
    settingsEntry.classList.toggle('active',settingsPages.includes(active));
  }
  css.textContent += '.nav [data-view="employees"],.nav [data-view="integrations"],.nav [data-view="settings"],#settingsFamilyNav{display:none!important}.settings-family[hidden]{display:none!important}.settings-family-title{margin:0 0 14px}.settings-main-tabs{margin-bottom:20px}.settings-main-tabs button[hidden]{display:none!important}.settings-main-tabs button[aria-selected="true"]{border-bottom:2px solid var(--brand);font-weight:700}#profile-account-settings>#chakra-settings-root{width:100%;min-width:0;max-width:100%}#profile-account-settings>#chakra-settings-root>*{min-width:0;max-width:100%}';
  document.addEventListener('tenant-view',showSettingsFamily);
  document.addEventListener('tenant-profile',()=>queueMicrotask(showSettingsFamily));
  document.addEventListener('tenant-language',showSettingsFamily);
  document.addEventListener('tenant-language-change',showSettingsFamily);
  const familyObserver=new MutationObserver(showSettingsFamily);
  document.querySelectorAll('.nav [data-view="employees"],.nav [data-view="integrations"],.nav [data-view="settings"]').forEach(node=>familyObserver.observe(node,{attributes:true,attributeFilter:['hidden','style']}));
  showSettingsFamily();
  const legacySettings = $('view-settings');
  const profileView = $('view-profile');
  const integrationView = $('view-integrations');
  const employeeView = $('view-employees');
  const profileAccount = document.createElement('section');
  profileAccount.id = 'profile-account-settings';
  profileAccount.className = 'profile-account-settings';
  const settings = document.createElement('section');
  settings.id = 'profile-company-settings';
  settings.className = 'profile-company-settings';
  const integrationLegacy = document.createElement('div');
  integrationLegacy.id = 'legacyIntegrationSettings';
  integrationLegacy.className = 'legacy-settings-panels';
  const employeeLegacy = document.createElement('div');
  employeeLegacy.id = 'legacyEmployeeSettings';
  employeeLegacy.className = 'legacy-settings-panels';
  profileView?.querySelector(':scope > .grid')?.after(profileAccount, settings);
  $('chakra-integrations-root')?.after(integrationLegacy);
  $('employeesManagementHost')?.after(employeeLegacy);
  const oldGrid = legacySettings?.querySelector(':scope > .grid');
  for (const node of [...(legacySettings?.children || [])]) {
    if (node.matches('.top')) continue;
    if (node === oldGrid) {
      for (const panel of [...oldGrid.children]) {
        if (panel.querySelector('#integrationInfo,#connectEntitlement')) integrationLegacy.append(panel);
        else if (panel.querySelector('#inviteName,#accessRequests,#members')) employeeLegacy.append(panel);
        else settings.append(panel);
      }
      continue;
    }
    if (node.id === 'chakra-settings-root') profileAccount.append(node);
    else settings.append(node);
  }
  integrationLegacy.hidden = !integrationLegacy.childElementCount;
  employeeLegacy.hidden = !employeeLegacy.childElementCount;
  let profileLanguageHeading;
  function placeProfileLanguage(){
    let panel=$('profileInterfaceLanguage');
    if(!panel){
      const control=document.querySelector('[data-app-language]');
      const row=control?.closest('.app-account-language');
      if(!row)return;
      panel=document.createElement('article');
      panel.id='profileInterfaceLanguage';panel.hidden=true;
      profileLanguageHeading=document.createElement('section');
      profileLanguageHeading.className='panel profile-interface-language-heading';
      const title=document.createElement('h2');title.id='profileInterfaceLanguageTitle';
      control.setAttribute('aria-labelledby',title.id);profileLanguageHeading.append(title,row);panel.append(profileLanguageHeading);
      const summary=$('summaryLanguageSettings');
      if(summary?.parentElement===settings){summary.before(panel);panel.append(summary);}
      else settings.append(panel);
    }
    const slot=$('profileInterfaceLanguageControl');
    const destination=slot?.closest('#personalProfileCard')?slot:panel;
    if(!profileLanguageHeading||profileLanguageHeading.parentElement===destination)return paintProfileLanguage();
    profileLanguageHeading.classList.toggle('panel',destination===panel); destination.prepend(profileLanguageHeading);
    paintProfileLanguage();
    document.dispatchEvent(new Event('tenant-profile-settings-tab'));
  }
  // The shell creates the personal language switch with its own live listener.
  // Move the entire row rather than creating another setting or saving it to a company.
  function paintProfileLanguage(){
    const title=$('profileInterfaceLanguageTitle');
    const lang=window.tenantI18n?.language||document.documentElement.lang;
    if(title)title.textContent=({ru:'Язык интерфейса',az:'İnterfeys dili',en:'Interface language'})[lang]||'Interface language';
  }
  document.addEventListener('tenant-language',paintProfileLanguage);
  document.addEventListener('tenant-chakra-ready',placeProfileLanguage);
  placeProfileLanguage();
  new MutationObserver(records=>{
    if(records.some(({addedNodes,removedNodes})=>[...addedNodes,...removedNodes].some(node=>
      node.nodeType===1&&(node.id==='profileInterfaceLanguageControl'||node.querySelector('#profileInterfaceLanguageControl')))))
      placeProfileLanguage();
  }).observe(settings,{childList:true,subtree:true});
  const notificationSettingsRoot = $('chakra-notification-settings-root') || document.createElement('div');
  notificationSettingsRoot.id = 'chakra-notification-settings-root';
  if (!notificationSettingsRoot.parentElement) settings.prepend(notificationSettingsRoot);
  else if (!settings.contains(notificationSettingsRoot)) settings.prepend(notificationSettingsRoot);
  const deviceNotifications=$('profileDeviceNotifications');
  if(deviceNotifications)notificationSettingsRoot.before(deviceNotifications);
  const settingsCopy = {
    az:{notifications:['Bildirişlər','Hadisələr üçün kabinet və Web Push bildirişlərini seçin.'],employees:['Əməkdaşlar','Dəvətlər, giriş sorğuları və komandanız.'],integrations:['İnteqrasiyalar','Connect WhatsApp kanallarını və digər şirkət bağlantılarını idarə edin.'],companies:['Şirkətlər','Şirkətlərin adını və girişini idarə edin.'],workflow:['İş qaydaları','Vərəqlər, mərhələlər, əməkdaş hüquqları və təsdiq qaydaları.'],advanced:['Diaqnostika','Sistem vəziyyəti və texniki yoxlamalar.'],title:'Geniş ayarlar',description:'Şirkətin iş axınını və texniki parametrlərini ehtiyac olduqda dəyişin.'},
    ru:{notifications:['Уведомления','Выберите уведомления в кабинете и Web Push для событий.'],employees:['Сотрудники','Приглашения, запросы доступа и команда.'],integrations:['Интеграции','Управляйте Connect WhatsApp и другими подключениями компании.'],companies:['Компании','Управляйте компаниями и доступом.'],workflow:['Правила работы','Воронки, этапы, права сотрудников и подтверждения.'],advanced:['Диагностика','Состояние системы и технические проверки.'],title:'Дополнительные настройки',description:'При необходимости настройте рабочие процессы и технические параметры компании.'},
    en:{notifications:['Notifications','Choose in-app and Web Push notifications for events.'],employees:['Employees','Invitations, access requests and your team.'],integrations:['Integrations','Manage Connect WhatsApp channels and other company connections.'],companies:['Companies','Manage company names and access.'],workflow:['Work rules','Pipelines, stages, employee permissions and approvals.'],advanced:['Diagnostics','System status and technical checks.'],title:'Advanced settings',description:'Adjust company workflows and technical settings when needed.'}
  };
  const groups = ['companies','workflow','notifications','advanced'];
  const settingsLanguage=()=>settingsCopy[window.tenantI18n?.language||document.documentElement.lang]||settingsCopy.az;
  const initialSection=new URL(location.href).searchParams.get('profileSection');
  let desiredSection=groups.includes(initialSection)?initialSection:(location.hash==='#workflowPanel'?'workflow':null);
  let section=desiredSection||'notifications';
  function rememberSection(next){
    desiredSection=next;
    if(!profileView?.classList.contains('active'))return;
    const url=new URL(location.href);
    if(url.searchParams.get('profileSection')===next)return;
    url.searchParams.set('profileSection',next);
    if(next!=='workflow'&&url.hash==='#workflowPanel')url.hash='';
    history.replaceState(history.state,'',url);
  }
  const sections = document.createElement('div'); sections.className = 'settings-sections'; sections.setAttribute('role','tablist');
  sections.innerHTML = groups.map(key => `<button type="button" role="tab" data-settings-tab="${key}"></button>`).join('');
  const help = document.createElement('p'); help.className='settings-help';
  const advancedTitle = document.createElement('div'); advancedTitle.className = 'advanced-settings-title';
  advancedTitle.innerHTML = '<h2></h2><p></p>';
  settings.prepend(advancedTitle,help,profileAccount);
  const profileHeading = profileView?.querySelector(':scope > .top');
  const sectionSave=document.createElement('button');
  sectionSave.id='profileSectionSave';sectionSave.type='button';sectionSave.className='primary profile-section-save';
  sectionSave.hidden=true;
  if (profileHeading){profileHeading.after(sections,settings);profileHeading.append(sectionSave);}
  else settings.prepend(sections);
  const dirtySections=new Map();
  let draftRevision=0,draftScope='',sectionSaving=false;
  const leavingCopy=()=>({
    ru:'Есть несохранённые изменения. Уйти без сохранения?',
    az:'Saxlanılmamış dəyişikliklər var. Saxlamadan çıxmaq istəyirsiniz?',
    en:'There are unsaved changes. Leave without saving?'
  })[window.tenantI18n?.language||document.documentElement.lang]||'Saxlanılmamış dəyişikliklər var. Saxlamadan çıxmaq istəyirsiniz?';
  const hasDraft=group=>[...dirtySections.keys()].some(key=>!group||key===group||key.startsWith(group+':'));
  const beforeLeave=event=>{if(hasDraft()){event.preventDefault();event.returnValue='';}};
  function updateDraftGuard(){
    if(hasDraft())window.addEventListener('beforeunload',beforeLeave);
    else window.removeEventListener('beforeunload',beforeLeave);
    syncSectionSave();
  }
  function markDraft(key,dirty=true){
    if(dirty)dirtySections.set(key,++draftRevision);else dirtySections.delete(key);
    updateDraftGuard();
  }
  const confirmLeaving=group=>!hasDraft(group)||window.confirm(leavingCopy());
  window.tenantCanLeaveProfileSettings=()=>confirmLeaving();
  window.tenantProfileSettingsHasDraft=()=>hasDraft();
  window.tenantProfileSettingsWrite=key=>{
    const scope=draftScope,revision=dirtySections.get(key);
    return ()=>{if(revision!==undefined&&scope===draftScope&&dirtySections.get(key)===revision)markDraft(key,false);};
  };
  function profileScope(){
    const profile=window.tenantProfileSnapshot?.member;
    return JSON.stringify([profile?.tenant_id,profile?.telegram_id,profile?.role,profile?.active]);
  }
  function clearProfileDrafts(){
    dirtySections.clear();draftScope=profileScope();updateDraftGuard();
  }
  draftScope=profileScope();
  document.addEventListener('tenant-profile',()=>{if(profileScope()!==draftScope)clearProfileDrafts();});
  document.addEventListener('tenant-auth-invalid',clearProfileDrafts);
  const isVisibleSave=(button,host)=>!!(button&&host&&!host.hidden&&host.style.display!=='none'&&!button.closest('[hidden]'));
  const saveWords={
    ru:{save:'Сохранить',notifications:'Сохранить уведомления'},az:{save:'Saxla',notifications:'Bildirişləri saxla'},
    en:{save:'Save',notifications:'Save notifications'}
  };
  function currentSave(){
    if(section==='workflow'){
      const host=$('workflowPanel'),button=$('wfSave');
      return {host,button,key:'workflow',allowed:isVisibleSave(button,host)};
    }
    if(section==='notifications'){
      const host=$('chakra-notification-settings-root');
      const known=Object.values(saveWords).map(copy=>copy.notifications);
      const button=[...(host?.querySelectorAll('button')||[])].find(candidate=>known.includes(candidate.textContent.trim()));
      return {host,button,key:'notifications',allowed:isVisibleSave(button,host)};
    }
    if(section==='companies'){
      const company=$('companyManagement');
      const edits=[...(company?.querySelectorAll('[data-company-name]')||[])].filter(input=>input.value.trim()!==input.defaultValue.trim());
      if(company&&!company.hidden&&edits.length){
        const button=edits.length===1?[...company.querySelectorAll('[data-company-rename]')]
          .find(candidate=>candidate.dataset.companyRename===edits[0].dataset.companyName):null;
        return {host:company,button,key:button?'companies:'+button.dataset.companyRename:null,allowed:!!button&&isVisibleSave(button,company),rowAction:true};
      }
      const host=$('summaryLanguageSettings'),button=$('summaryLanguageSave');
      return {host,button,key:'companies:summary',allowed:isVisibleSave(button,host)};
    }
    return {};
  }
  function syncSectionSave(){
    if(!settings.isConnected)return;
    const {host,button,key,allowed,rowAction}=currentSave();
    const language=window.tenantI18n?.language||document.documentElement.lang;
    const label=(saveWords[language]||saveWords.az).save;
    if(sectionSave.textContent!==label)sectionSave.textContent=label;
    for(const source of settings.querySelectorAll('[data-profile-header-save-source]'))
      if(source!==button||!allowed||rowAction||!profileHeading)source.removeAttribute('data-profile-header-save-source');
    if(profileHeading&&allowed&&!rowAction&&!button.hasAttribute('data-profile-header-save-source'))
      button.setAttribute('data-profile-header-save-source','');
    sectionSave.hidden=!profileHeading||!host||host.hidden||host.style.display==='none'||section==='advanced';
    sectionSave.disabled=sectionSaving||!allowed||button.disabled||!dirtySections.has(key);
  }
  sectionSave.onclick=async()=>{
    if(sectionSaving||sectionSave.disabled)return;
    const {button,allowed}=currentSave();
    if(!allowed||button.disabled)return;
    if(button.dataset.companyRename&&typeof button.onclick==='function'){
      sectionSaving=true;sectionSave.disabled=true;
      try{await button.onclick();}finally{sectionSaving=false;syncSectionSave();}
    }else button.click();
  };
  function trackEdit(event){
    const target=event.target;
    if(!event.isTrusted&&!target?.matches?.('input,select,textarea,[role=checkbox]'))return;
    if(target.matches?.('[data-company-name]'))
      markDraft('companies:'+target.dataset.companyName,target.value.trim()!==target.defaultValue.trim());
    else if(target.closest?.('#summaryLanguageSettings'))markDraft('companies:summary');
    else if(target.closest?.('#workflowPanel'))markDraft('workflow');
    else if(target.closest?.('#chakra-notification-settings-root'))markDraft('notifications');
  }
  settings.addEventListener('input',trackEdit);
  settings.addEventListener('change',trackEdit);
  settings.addEventListener('click',event=>{
    const target=event.target;
    if(target.closest?.('#chakra-notification-settings-root [role=checkbox]'))markDraft('notifications');
    if(target.closest?.('#wfAddLocalPipeline,[data-hot-add],[data-hot-add-location],[data-hot-location-remove]'))
      markDraft('workflow');
  },true);
  new MutationObserver(syncSectionSave).observe(settings,{subtree:true,childList:true,attributes:true,attributeFilter:['disabled','hidden','aria-disabled','aria-busy','style']});
  function classify(panel) {
    if (panel === profileAccount || panel.id==='profileInterfaceLanguage') return 'companies';
    if (panel.id === 'staffManagement') return 'employees';
    if (['profileDeviceNotifications','chakra-notification-settings-root','telegramBinding'].includes(panel.id)) return 'notifications';
    if (panel.id === 'chakra-settings-root') return 'profile';
    if (panel.id === 'connectWhatsAppSettings') return 'integrations';
    if (['companyManagement','summaryLanguageSettings'].includes(panel.id)) return 'companies';
    if (['tenantLinearPanel','tcAiPanel','tnAiPanel','tnChannelPanel'].includes(panel.id)) return 'external-integration';
    if (panel.id === 'workflowPanel') return 'workflow';
    if (panel.querySelector('#inviteName,#members,#accessRequests')) return 'employees';
    return 'advanced';
  }
  let shownSection, summaryWasVisible;
  function showSettings() {
    if(!settings.isConnected)return;
    const languageCopy=settingsLanguage();
    sections.querySelectorAll('[data-settings-tab]').forEach(button=>{button.textContent=languageCopy[button.dataset.settingsTab][0];});
    advancedTitle.querySelector('h2').textContent=languageCopy.title;advancedTitle.querySelector('p').textContent=languageCopy.description;
    const panels = [...settings.querySelectorAll(':scope > #profile-account-settings,:scope > #profileInterfaceLanguage,:scope > #chakra-notification-settings-root,:scope > #chakra-settings-root,:scope > #staffManagement,:scope > .panel,:scope > .grid > .panel')].filter(panel => !panel.hasAttribute('data-basic-settings'));
    const staffDenied=panel=>panel.id==='staffManagement'&&panel.dataset.staffAllowed==='false';
    const canManageCompanySettings = window.tenantCanAccessCompanySettings?.() === true;
    const groupedSummary=$('summaryLanguageSettings');
    if(groupedSummary?.closest('#profileInterfaceLanguage')&&groupedSummary.hidden===canManageCompanySettings)
      groupedSummary.hidden=!canManageCompanySettings;
    // Personal profile and sessions are available to employees even when they
    // cannot manage companies. Do not let this exception expose other panels.
    const isCompanyOnly=(panel,category)=>panel!==profileAccount&&panel.id!=='profileInterfaceLanguage'&&['companies','workflow','advanced'].includes(category);
    const settingsPanels = panels.filter(panel => {
      const category = classify(panel);
      const companyOnly = isCompanyOnly(panel,category);
      return category !== 'external-integration' && !staffDenied(panel) && (!companyOnly || canManageCompanySettings);
    });
    const canShow=key=>settingsPanels.some(panel=>classify(panel)===key);
    const available=groups.find(canShow);
    // Keep the requested tab through progressive panel mounting and auth.
    // A denied tab is never rendered, even when named in the URL.
    if(desiredSection&&canShow(desiredSection))section=desiredSection;
    else if(!canShow(section)&&available)section=available;
    panels.forEach(panel => {
      panel.dataset.settingsSection = classify(panel);
      const companyOnly = isCompanyOnly(panel,panel.dataset.settingsSection);
      panel.hidden = staffDenied(panel) || panel.dataset.settingsSection === 'external-integration' ||
        (companyOnly && !canManageCompanySettings) ||
        (panel.dataset.settingsSection !== 'profile' && panel.dataset.settingsSection !== section);
    });
    const profileHost=$('chakra-settings-root');
    if(profileHost)profileHost.hidden=profileAccount.hidden;
    sections.querySelectorAll('button').forEach(button => {
      button.hidden = !settingsPanels.some(panel => panel.dataset.settingsSection === button.dataset.settingsTab);
      button.setAttribute('aria-selected',String(button.dataset.settingsTab === section));
    });
    help.textContent = section==='companies'&&!canManageCompanySettings?'':languageCopy[section]?.[1] || '';
    advancedTitle.hidden = section!=='advanced'||!settingsPanels.length;
    sections.hidden = !settingsPanels.length; help.hidden = !help.textContent;
    syncSectionSave();
    const languagePolicy=$('summaryLanguageSettings');
    const summaryVisible=!!languagePolicy&&!languagePolicy.closest('[hidden]');
    if(shownSection!==section||summaryWasVisible!==summaryVisible){
      shownSection=section;summaryWasVisible=summaryVisible;
      document.dispatchEvent(new Event('tenant-profile-settings-tab'));
    }
  }
  sections.querySelectorAll('button').forEach(button => button.onclick = () => {
    const next=button.dataset.settingsTab;
    if(next===section){rememberSection(next);return;}
    if(!confirmLeaving(section))return;
    section=next;rememberSection(next);showSettings();
  });
  window.tenantOpenSettingsHub = () => {
    const view = settingsPages.find(key => {
      const node = document.querySelector('.nav [data-view="' + key + '"]');
      return node && !node.hidden && node.style.display !== 'none';
    });
    return view ? window.tenantAppNavigate?.(view, true) === true : false;
  };
  window.tenantOpenSettingsSection = target => {
    if (target === 'settings' || target === 'integrations' || target === 'ai' || target === 'employees') {
      if (target === 'settings') return window.tenantOpenSettingsHub?.();
      const view = target === 'ai' ? 'integrations' : target;
      return window.tenantAppNavigate?.(view, true) === true;
    }
    if (groups.includes(target)) {
      if (window.tenantCanAccessCompanySettings?.() !== true && ['companies','workflow','advanced'].includes(target)) return false;
      if(target!==section&&document.getElementById('view-profile')?.classList.contains('active')&&!confirmLeaving(section))return false;
      section = target;
      window.tenantAppNavigate?.('profile', true);
      rememberSection(target);showSettings();
      requestAnimationFrame(() => sections.scrollIntoView({behavior:'smooth',block:'start'}));
      return true;
    }
    return false;
  };
  window.tenantOpenChatAISettings = () => {
    document.querySelector('.nav [data-view="integrations"]')?.click();
    let attempts=0;
    const open=()=>{
      const root=document.getElementById('chakra-integrations-root');
      const title=[...(root?.querySelectorAll('*')||[])].find(node=>node.childElementCount===0&&node.textContent.trim()==='OpenAI');
      let card=title;
      while(card&&card!==root&&!card.querySelector('button'))card=card.parentElement;
      const manage=card&&card!==root?[...card.querySelectorAll('button')].find(button=>!button.disabled):null;
      if(!manage){if(++attempts<40)setTimeout(open,100);return;}
      manage.click();let modalAttempts=0;
      const settingsTab=()=>{
        const dialog=[...document.querySelectorAll('[role="dialog"]')].find(node=>node.textContent.includes('OpenAI'));
        const tab=[...(dialog?.querySelectorAll('[role="tab"]')||[])].find(node=>/^(ayarlar|настройки|settings)$/i.test(node.textContent.trim()));
        if(tab){tab.click();return;}
        if(++modalAttempts<40)setTimeout(settingsTab,100);
      };
      setTimeout(settingsTab,0);
    };
    setTimeout(open,0);
  };
  const observer = new MutationObserver(showSettings);
  observer.observe(settings,{childList:true});
  const profileSettingsGrid=settings.querySelector('.grid');
  if(profileSettingsGrid)observer.observe(profileSettingsGrid,{childList:true});
  document.addEventListener('tenant-profile', e => {catalog=e.detail.capabilities?.deal_board || [];updateIcons();showSettings();refresh();});
  document.addEventListener('tenant-staff-management-ready', showSettings);
  document.addEventListener('tenant-language',showSettings);
  const integrationRepository = document.createElement('div');
  integrationRepository.id = 'integrationSettingsRepository';
  integrationRepository.hidden = true;
  document.body.append(integrationRepository);
  const connectSettings=document.getElementById('connectWhatsAppSettings');
  if(connectSettings)integrationRepository.append(connectSettings);
  const integrationPanels = {
    linear: ['tenantLinearPanel'],
    openai: ['tcAiPanel','tnAiPanel'],
    telegram: ['tnChannelPanel'],
    connect: ['connectWhatsAppSettings'],
  };
  let activeIntegration = '', placementGeneration = 0, placedPanels = [], activeHostId = '';
  function placeIntegrationPanels(provider, hostId) {
    const host = document.getElementById(hostId);
    if (!host) return false;
    const scoped = window.tenantSharedIntegrations?.scoped(window.tenantProfileSnapshot, provider);
    if (scoped && ['connect','beinsystems'].includes(provider)) return true;
    const ids = (scoped && provider === 'openai') ? ['tcAiPanel'] : integrationPanels[provider] || [];
    const panels = ids.map(id => document.getElementById(id)).filter(Boolean);
    if (!panels.length) return false;
    host.replaceChildren(...panels);
    placedPanels = panels;
    panels.forEach(panel => {panel.hidden=false;panel.removeAttribute('data-settings-section');panel.classList.add('integration-modal-panel');});
    activeIntegration = provider; activeHostId = hostId;
    return true;
  }
  function restoreIntegrationPanels() {
    // React may detach the host before its effect cleanup. Keep the actual nodes,
    // but never resurrect panels explicitly removed by an authorization reset.
    placedPanels.filter(panel => panel.parentNode).forEach(panel => {
      panel.classList.remove('integration-modal-panel');panel.hidden=true;integrationRepository.append(panel);
    });
    placedPanels = [];
    activeIntegration = ''; activeHostId = '';
  }
  document.addEventListener('tenant-integration-panel-ready', event => {
    if (activeIntegration && activeIntegration === event.detail?.provider) placeIntegrationPanels(activeIntegration, activeHostId);
  });
  document.addEventListener('tenant-integration-panel', event => {
    const detail = event.detail || {}, current = ++placementGeneration;
    if (!detail.open) { restoreIntegrationPanels(); return; }
    restoreIntegrationPanels();
    let attempts=0;
    const place=()=>{if(current!==placementGeneration||activeIntegration||placeIntegrationPanels(detail.provider,detail.hostId))return;if(++attempts<20)setTimeout(place,50);};
    place();
  });
  showSettings();
})();
