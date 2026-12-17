/* The existing support queue in its own workspace section; no duplicate inbox or data. */
(()=>{
  const $=id=>document?.getElementById(id),i18n=window.tenantI18n,t=key=>i18n.t(key);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const statuses=['new','waiting','in_progress','resolved'];
  const workspaceText=key=>({
    ru:{activeCompany:'Активная компания',additional:'Дополнительно',mine:'Мои',attention:'Внимание',case:'Обращение',shown:'Показано',search:'Поиск обращений',context:'Сведения и AI-анализ',more:'Ещё',work:'Работа с обращением',settings:'Настройки сроков',empty:'Обращений по этим условиям нет',info:'Инфо'},
    az:{activeCompany:'Aktiv şirkət',additional:'Əlavə',mine:'Mənim',attention:'Diqqət',case:'Müraciət',shown:'Göstərilir',search:'Müraciət axtar',context:'Məlumat və AI təhlili',more:'Digər',work:'Müraciətlə iş',settings:'Müddət ayarları',empty:'Bu şərtlərə uyğun müraciət yoxdur',info:'Məlumat'},
    en:{activeCompany:'Active company',additional:'Additional details',mine:'Mine',attention:'Attention',case:'Ticket',shown:'Showing',search:'Search tickets',context:'Details and AI analysis',more:'More',work:'Ticket actions',settings:'Response targets',empty:'No tickets match these filters',info:'Info'}
  }[i18n.language]||{})[key]||key;
  function syncQueueToolbar(){
    const button=$('supportFiltersToggle');if(!button)return;
    const count=Number($('supportStatus').value!=='unresolved')+Number(!!$('supportAssignee').value)+Number(!!$('supportChannel').value);
    button.textContent=t('filters')+(count?' · '+count:'');
    $('supportQueueLabel').textContent=$('supportStatus').selectedOptions[0]?.textContent||t('unresolved');
  }
  function installWorkspaceStyle(){
    $('supportWorkspaceStyle')?.remove();const style=document.createElement('style');style.id='supportWorkspaceStyle';style.textContent=`
      #supportInbox .top{display:flex;flex-wrap:wrap;margin-bottom:20px;align-items:center}#supportInbox .top>div:first-child{flex:1;min-width:0}
      #supportInbox .support-count-line{display:flex;gap:10px;align-items:center;margin-top:8px;color:var(--muted);font-size:13px}
      #supportInbox .support-count-line .crm-count-badge{margin:0}
      .nav [data-view="support"] #supportNavCounts{display:inline-flex;align-items:center;flex:none;gap:4px;margin-inline-start:auto;padding:0;border:0;background:none;color:inherit}
      .nav [data-view="support"] #supportNavCounts>.badge{position:static;inset:auto;transform:none;margin:0;min-width:0;white-space:nowrap}
      .nav [data-view="support"] #supportUnassignedCount{background:var(--app-warning-bg,#ffedd5);color:var(--app-warning-ink,#9a3412);box-shadow:inset 0 0 0 1px var(--app-warning-line,#fdba74)}
      body[data-app-ui="kwid"][data-sidebar="collapsed"] .nav [data-view="support"]:has(>#supportNavCounts){display:grid;grid-template-rows:22px 10px;align-content:center;justify-items:center;gap:0;padding:2px 4px}
      body[data-app-ui="kwid"][data-sidebar="collapsed"] .nav [data-view="support"] #supportNavCounts{margin:0;gap:2px}
      body[data-app-ui="kwid"][data-sidebar="collapsed"] .nav [data-view="support"] #supportNavCounts>.badge{height:10px;padding:0 3px;font-size:8px;line-height:10px}
      @media(max-width:1023px){
        body[data-app-ui="kwid"] .shell>aside .nav [data-view="support"]:has(>#supportNavCounts){display:flex;padding:4px 2px}
        body[data-app-ui="kwid"] .shell>aside .nav [data-view="support"] #supportNavCounts{position:absolute;inset:2px 3px auto auto;gap:2px;margin:0}
        body[data-app-ui="kwid"] .shell>aside .nav [data-view="support"] #supportNavCounts>.badge{position:static;inset:auto;height:12px;max-width:27px;overflow:hidden;text-overflow:ellipsis;padding:0 3px;font-size:9px;line-height:12px}
      }

      #supportInbox .support-queue{padding:0;background:transparent;border:0}
      #supportInbox .support-filters{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:0 0 16px}
      #supportInbox .support-search{flex:1 1 260px;max-width:540px}
      #supportInbox .support-search input{height:42px;border-radius:9px;font:inherit}
      #supportInbox .support-visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
      #supportInbox .support-quick-filters{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
      #supportInbox .support-quick-filters button,#supportInbox .support-filter-toggle{min-height:40px;padding:8px 12px;font-size:13px;background:var(--card);border:1px solid var(--line);border-radius:9px;color:var(--ink)}
      #supportInbox .support-quick-filters [aria-pressed=true],#supportInbox #supportFiltersToggle[aria-expanded=true]{color:var(--brand);border-color:var(--brand);background:color-mix(in srgb,var(--brand) 6%,var(--card))}
      #supportInbox .support-filter-toggle{display:block}
      #supportInbox #supportAdvanced{display:none}
      #supportInbox #supportAdvanced[data-open=true]{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;flex-basis:100%;padding:14px;border:1px solid var(--line);border-radius:10px;background:var(--card);box-sizing:border-box}
      #supportInbox #supportAdvanced label{font-size:12px;color:var(--muted)}
      #supportInbox #supportNotice:empty{display:none}
      #supportInbox .support-table-head,#supportInbox .support-row{display:grid;grid-template-columns:minmax(0,2.3fr) minmax(0,1.45fr) minmax(0,1.15fr) minmax(0,1.1fr) minmax(0,1fr);gap:16px;padding:14px 18px;align-items:center}
      #supportInbox .support-table-head{border:1px solid var(--line);border-radius:12px 12px 0 0;background:var(--paper);font-size:12px;font-weight:600;color:var(--muted)}
      #supportInbox #supportRows{border:1px solid var(--line);border-top:0;border-radius:0 0 12px 12px;background:var(--card);overflow:hidden}
      #supportInbox .support-row{border-bottom:1px solid var(--line);cursor:pointer;transition:background .12s}
      #supportInbox .support-row:last-child{border-bottom:0}
      #supportInbox .support-row:hover{background:color-mix(in srgb,var(--brand) 3%,var(--card))}
      #supportInbox .support-row[data-urgent]{background:color-mix(in srgb,var(--danger) 7%,var(--card));box-shadow:inset 3px 0 var(--danger)}
      #supportInbox .support-row[data-urgent]:hover{background:color-mix(in srgb,var(--danger) 12%,var(--card))}
      #supportInbox .support-row>div{min-width:0}
      #supportInbox .support-case-link{display:block;max-width:100%;padding:0;border:0;background:none;color:var(--ink);font:inherit;font-weight:650;text-align:left;white-space:normal;overflow-wrap:anywhere}
      #supportInbox .support-customer-phone{display:block;color:var(--muted);margin-top:2px}
      #supportInbox .support-company-list{display:flex;flex-wrap:wrap;gap:4px;list-style:none;margin:0;padding:0}
      #supportInbox .support-company-chip{min-width:0;max-width:100%;padding:3px 7px;border:1px solid var(--line);border-radius:6px;background:var(--paper);color:var(--ink);font-size:12px;line-height:1.35;overflow-wrap:anywhere}
      #supportInbox .support-company-chip[data-active]{border-color:var(--brand);background:color-mix(in srgb,var(--brand) 15%,var(--card));font-weight:650}
      #supportInbox .support-company-empty{color:var(--muted)}
      #supportInbox .support-case-link:hover{color:var(--brand)}
      #supportInbox .support-case-link:focus-visible{outline:2px solid var(--brand);outline-offset:4px;border-radius:3px}
      #supportInbox .support-case-title{display:block;margin-top:4px;overflow-wrap:anywhere}
      #supportInbox .support-excerpt{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;margin:5px 0;color:var(--muted);font-size:13px;line-height:1.45}
      #supportInbox .support-source{font-size:11px;line-height:1.4}
      :is(#supportInbox,.support-opening) .support-status{display:inline-flex;align-items:center;max-width:100%;padding:4px 9px;border-radius:6px;background:var(--paper);font-size:12px;line-height:1.4;font-weight:600}
      :is(#supportInbox,.support-opening) .support-status[data-status=waiting]{background:var(--app-warning-bg,#fff7e6);color:var(--app-warning-ink,#996300)}
      :is(#supportInbox,.support-opening) .support-status[data-status=in_progress]{background:color-mix(in srgb,var(--brand) 10%,var(--card));color:var(--brand)}
      :is(#supportInbox,.support-opening) .support-status[data-status=resolved]{background:#e8f5ee;color:#236641}
      #supportInbox .support-priority,#supportInbox .support-due{font-size:11px;margin-top:5px}
      #supportInbox .support-priority[data-priority=urgent]{color:var(--danger,#b42318);font-weight:650}
      #supportInbox .support-owner-cell,#supportInbox .support-date-cell{font-size:12px;line-height:1.5}
      #supportInbox .support-date-cell{color:var(--muted)}
      #supportInbox .support-cell-label{display:none}
      #supportInbox .support-company-cell>.support-cell-label{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);display:block;white-space:nowrap}
      #supportInbox .support-empty{padding:40px 20px;text-align:center;color:var(--muted)}
      #supportInbox #supportMore{margin-top:14px}
      #supportInbox #supportSlaSettings{position:relative}
      #supportInbox #supportSlaSettings>summary{list-style:none;display:grid;place-items:center;cursor:pointer;width:40px;height:40px;border:1px solid var(--line);border-radius:9px;background:var(--card);font-size:18px}
      #supportInbox #supportSlaSettings>summary::-webkit-details-marker{display:none}
      #supportInbox .support-sla-explanation{grid-column:1/-1;margin:0 0 6px;font-size:12px;color:var(--muted);line-height:1.5}
      #supportInbox #supportSlaSettings .support-sla-form{position:absolute;right:0;top:44px;z-index:8;width:min(360px,calc(100vw - 48px));box-sizing:border-box;padding:16px;border:1px solid var(--line);border-radius:12px;background:var(--card);box-shadow:0 12px 32px rgb(0 0 0 / 12%);grid-template-columns:1fr 1fr}
      #supportDetail{padding:0}
      #supportDetail .support-card-header h2{font-size:19px;font-weight:650}
      #supportDetail .support-heading{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin:0}
      #supportDetail .support-header-actions{display:flex;flex-wrap:wrap;justify-content:flex-end;align-items:center;gap:8px;max-width:100%;margin-inline-start:auto}
      #supportDetail .support-header-actions>button,#supportDetail .support-header-menu>summary{box-sizing:border-box;min-height:44px;padding:0 12px;border-radius:10px;line-height:1.25;white-space:nowrap}
      #supportDetail .support-header-actions>button:focus-visible,#supportDetail .support-header-menu>summary:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}
      #supportDetail .support-header-menu{position:relative}
      #supportDetail .support-header-menu>summary{display:grid;place-items:center;cursor:pointer;list-style:none;width:44px;padding:0}
      #supportDetail .support-header-menu summary::-webkit-details-marker{display:none}
      #supportDetail .support-header-menu-items{position:absolute;z-index:3;inset-inline-end:0;top:100%;display:grid;gap:4px;padding:6px;white-space:nowrap;background:var(--card);border:1px solid var(--line);border-radius:8px}
      #supportDetail .support-header-menu-items>button{min-height:38px;padding:6px 10px}
      #supportDetail #supportDelete{color:var(--danger)}
      #supportCaseActions{display:flex;flex-wrap:wrap;gap:8px;margin-block:12px 0}
      #supportCaseActions[hidden]{display:none}
      #supportCaseActions button{min-height:44px}
      #supportCaseBody{display:flex;flex:1 1 auto;flex-direction:column;min-width:0;min-height:0;width:100%}
      #supportDetail .support-case-navigation{display:flex;gap:6px;align-items:center;border-bottom:1px solid var(--line);padding-inline:8px}
      #supportDetail .support-case-tabs{flex:1;min-width:0;border-bottom:0}
      #supportDetail .support-case-navigation-actions{display:flex;align-items:center;justify-content:flex-end;gap:6px;margin-inline-start:auto;flex-wrap:wrap}
      #supportDetail .support-case-navigation-actions:not(:has(>button:not([hidden]))){display:none}
      #supportDetail .support-case-navigation-actions button{min-height:38px;white-space:nowrap}
      #supportDetail .support-card-live-dialog .support-case-main{grid-column:2/-1;grid-row:1}
      #supportDetail .support-card-live-dialog .support-company-divider{display:none}
      body:has(#supportDetail:not([hidden])) :is(#dealModal,#nativeDealModal,#nativeTaskModal,#nativeContactModal,#nativeEntityCard:is([data-type=deal],[data-type=contact])).show{z-index:10001}
      @media(max-width:600px){
        #supportDetail .support-card-header>.support-heading{grid-template-columns:minmax(0,1fr)}
        #supportDetail .support-case-navigation{flex-wrap:wrap}
        #supportDetail .support-case-navigation>.support-case-tabs{flex:1 0 100%;display:flex;flex-wrap:wrap;padding-inline:0}
        #supportDetail .support-case-navigation-actions{padding-block-end:4px}
      }
      #supportDetail .support-edit label{font-size:13px;color:var(--muted)}
      #supportDetail .support-edit textarea{color:var(--ink);font:inherit;font-size:14px;line-height:1.5;resize:vertical}
      #supportDetail .support-modal-card{width:100%;height:100dvh;max-height:100dvh;box-sizing:border-box;padding:0;border-radius:0;box-shadow:none;display:flex;flex-direction:column;overflow:hidden}
      #supportDetail .support-card-header{position:relative;top:0;z-index:4;flex:none;padding:max(12px,env(safe-area-inset-top)) 18px 10px;background:var(--card);border-bottom:1px solid var(--line)}
      #supportDetail .support-card-header:has(#supportHeaderMenu[open]){z-index:8}
      #supportDetail .support-case-tabs{display:flex;position:static;flex:none;min-width:0;gap:4px;padding:0 18px;border-bottom:1px solid var(--line)}
      #supportDetail .support-case-tabs button{min-height:42px;padding:4px 12px;border:0;border-radius:0;font:inherit}
      #supportDetail .support-case-tabs [aria-selected=true]{background:transparent;color:var(--brand);box-shadow:inset 0 -2px var(--brand);font-weight:600}
      #supportCaseBody>#supportDetailNotice{flex:none;margin:0 18px}
      #supportDetail .support-card-columns{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,25%) minmax(0,calc(75% - var(--support-company-width,20%))) minmax(0,var(--support-company-width,20%));gap:0;padding:12px;background:var(--app-surface,var(--paper))}
      #supportDetail :is(.support-case-data,.support-case-main,.support-case-company){min-width:0;min-height:0;margin:0;border:1px solid var(--line);border-radius:12px;background:var(--card)}
      #supportDetail .support-case-data{margin-inline-end:8px}
      #supportDetail .support-company-divider{cursor:col-resize;touch-action:none;position:relative;grid-column:3;grid-row:1;width:8px;transform:translateX(-50%);z-index:1;outline-offset:-1px}
      #supportDetail .support-company-divider::before{content:'';position:absolute;inset:0 3px;background:var(--line)}
      #supportDetail .support-company-divider:hover::before,#supportDetail .support-company-divider:focus-visible::before{background:var(--brand)}
      #supportCompanyHost [data-company-value]{position:static;width:auto;height:auto;overflow:visible;clip-path:none;white-space:normal;overflow-wrap:anywhere}#supportDetail .support-case-company{grid-column:3;grid-row:1;overflow:auto;padding:12px;overscroll-behavior:contain}
      #supportDetail #supportCompanyHost .operator-company-tabs{height:auto;flex-wrap:wrap;align-items:center;margin-block-end:8px}
      #supportDetail #supportCompanyHost .operator-company-tabs button{height:auto;min-height:32px}
      #supportDetail .support-case-company h3,#supportDetail .support-activity h3{font-size:15px;margin:0 0 10px}
      #supportCompanyHost [data-company-public-link]>span{display:none}
      #supportPublicLink{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;border-block:1px solid var(--line);padding-block:8px}
      #supportPublicLink a{color:var(--ink);text-decoration:none}
      #supportPublicLink a:hover{text-decoration:underline}
      #supportLinkStatus{flex-basis:100%;margin:0;color:var(--muted);font-size:13px}
      #supportLinkStatus:empty{display:none}
      #supportDetail #supportLinkCopy{display:grid;place-items:center;width:44px;height:44px;padding:0;margin-left:auto}
      #supportDetail #supportLinkCreate{padding:0;border:0;background:none;color:var(--brand);font:inherit;cursor:pointer}
      #supportDetail #supportLinkCreate:hover{text-decoration:underline}
      #supportDetail textarea.support-case-text{display:block;width:100%;min-height:88px;box-sizing:border-box;font:inherit;resize:vertical}
      #supportDetail textarea.support-case-text[readonly]{resize:none}
      #supportDetail #supportHistory [data-user-content]{overflow-wrap:anywhere}
      #supportDetail .support-case-data{padding:16px;overflow:auto;overscroll-behavior:contain}
      #supportDetail .support-case-data h3{margin:0 0 10px;font-size:16px}
      #supportDetail #supportCaseStatus{font-weight:600}
      #supportDetail #supportCaseStatus[data-status=waiting]{color:var(--app-warning-ink,color-mix(in srgb,#b68021 65%,var(--ink)))}
      #supportDetail #supportCaseStatus[data-status=in_progress]{color:var(--brand)}
      #supportDetail #supportCaseStatus[data-status=resolved]{color:var(--app-success-ink,color-mix(in srgb,#248455 65%,var(--ink)))}
      #supportDetail .support-data-block{margin:0 0 18px}
      #supportDetail .support-data-block dl{margin:0;padding:4px 12px;border:1px solid var(--line);border-radius:10px;background:var(--app-raised,var(--paper))}
      #supportDetail .support-data-block dl>div{display:grid;grid-template-columns:minmax(88px,.7fr) minmax(0,1fr);gap:10px;align-items:center;padding:9px 0;overflow-wrap:anywhere}
      #supportDetail .support-data-block dl>div+div{border-top:1px solid var(--line)}
      #supportDetail .support-data-block dt{color:var(--muted);font-size:13px}
      #supportDetail .support-data-block dd{margin:0;min-width:0}
      #supportDetail .support-data-block select{margin:0;max-width:100%;font:inherit}
      #supportDetail #supportCaseEdit>summary{padding:8px 0;color:var(--brand);cursor:pointer}
      #supportDetail #supportCaseEdit .support-edit{margin-top:8px}
      #supportDetail .support-case-main,#supportDetail .support-case-main>[data-support-panel]{display:flex;flex-direction:column;flex:1;min-width:0;min-height:0;overflow:hidden;padding:0}
      #supportDetail .support-case-main>#supportPanel-overview{overflow-y:auto;overscroll-behavior:contain}
      .support-chat-marker{font-size:12px;text-align:center;color:var(--muted)}
      #supportCaseClient{margin-bottom:16px}
      #supportCaseClient .operator-dialog-head-identity{display:grid;grid-template-columns:minmax(0,1fr);gap:4px;width:100%}
      #supportCaseClient .operator-header-meta{grid-column:1/-1}
      #supportCaseClient .operator-dialog-title{min-width:0}
      #supportCaseClient .operator-dialog-title-text{display:block;white-space:normal;overflow-wrap:anywhere}
      #supportCaseActivity{margin-top:12px;padding:6px 12px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
      #supportCaseActivity .support-description-heading{display:flex;align-items:center;justify-content:space-between;gap:8px}
      #supportCaseActivity .support-description-heading h3{margin:0}
      #supportOriginalDescription{margin:0}
      #supportEditDescription{display:grid;place-items:center;flex:none;width:44px;min-height:44px;padding:0;border:0;border-radius:8px;background:transparent;color:var(--ink)}
      #supportEditDescription:hover{background:var(--paper)}
      #supportEditDescription[hidden]{display:none}
      #supportCaseActivity .support-review-actions{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px}
      #supportCaseActivity [hidden]{display:none}
      #supportCaseActivity #supportNextStepsField,#supportEmployeeRequest{margin-block:8px}
      #supportEmployeeRequest h4{margin:0;font-size:14px}
      #supportEmployeeRequest p{margin:4px 0 0}
      #supportCaseActivity #supportFormatStatus:empty{display:none}
      #supportActionLog{margin:0;padding:4px 2px 8px}
      #supportActionLog h3{margin:0 0 12px;font-size:16px}
      #supportActionLog .support-action-timeline{position:relative;display:grid;gap:0;margin:0;padding:0;list-style:none}
      #supportActionLog .support-action-timeline:before{position:absolute;inset-block:12px 16px;inset-inline-start:14px;width:2px;background:var(--line);content:""}
      #supportActionLog .support-action-item{position:relative;display:grid;grid-template-columns:30px minmax(0,1fr);gap:10px;min-width:0;padding:0 0 16px}
      #supportActionLog .support-action-icon{z-index:1;display:grid;place-items:center;width:28px;height:28px;border:1px solid var(--line);border-radius:50%;background:var(--card);color:var(--brand);font-size:13px;font-weight:700}
      #supportActionLog .support-action-content{display:grid;gap:3px;min-width:0;padding-top:2px}
      #supportActionLog .support-action-line{display:flex;align-items:baseline;justify-content:space-between;gap:10px;min-width:0;flex-wrap:wrap}
      #supportActionLog .support-action-label{font-weight:600;overflow-wrap:anywhere}
      #supportActionLog .support-action-time{flex:none;color:var(--muted);font-size:12px}
      #supportActionLog .support-action-actor,#supportActionLog .support-action-detail{color:var(--muted);font-size:13px;overflow-wrap:anywhere}
      #supportActionLog .support-action-empty{margin:0;padding:12px;border-radius:10px;background:var(--app-raised,var(--paper));color:var(--muted)}
      #supportCaseActivity #supportOriginalDescriptionBlock{margin-block-start:8px;color:var(--muted)}
      #supportInbox{contain-intrinsic-block-size:auto 640px}
      #supportInbox[inert]{content-visibility:hidden}
      #supportDetail .support-opening{padding:16px 18px}
      #supportDetail .support-case-scroll{display:flex;flex-direction:column-reverse;flex:0 1 auto;min-height:0;padding:10px 16px;overflow:auto;overflow-anchor:none;overscroll-behavior:contain;background:var(--app-raised,var(--paper))}
      #supportDetail .support-case-history-content{flex:none;min-width:0}
      #supportDetail .support-case-scroll .support-visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
      #supportDetail .support-case-compose{flex:none;padding:8px 12px max(8px,env(safe-area-inset-bottom));border-top:1px solid var(--line)}
      #supportDetail .support-case-compose .operator-composer{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px;align-items:end;margin:0;padding:0}
      #supportDetail .support-case-compose .operator-composer[hidden]{display:none}
      #supportDetail .support-case-compose textarea{margin:0;min-height:44px;max-height:min(160px,20dvh);font:inherit;resize:vertical}
      #supportDetail .support-case-compose button{min-height:44px}
      #supportDetail .support-case-compose [role=status]{margin:0 0 6px}
      #supportDetail .support-case-compose [role=status]:empty{display:none}
      #supportDetail .support-linked-tools{display:flex;justify-content:flex-end;gap:8px;padding:8px 12px;border-bottom:1px solid var(--line)}
      #supportDetail .support-linked-tools:not(:has(button:not([hidden]))),#supportDialogueNotice:empty,#supportLinkedNotice:empty{display:none}
      #supportDetail .support-linked-dialog{display:flex;flex:1;min-height:0;min-width:0;overflow:hidden}
      #supportDetail .support-linked-dialog #operatorConversationPane{flex:1;min-height:0;min-width:0;border:0;border-radius:0}
      #supportDetail .support-linked-dialog [data-operator-back]{display:none!important}
      .support-linked-layout{display:grid;grid-template-columns:minmax(250px,20fr) minmax(0,80fr);grid-template-rows:minmax(0,1fr);min-width:0;min-height:0;flex:1}
      .support-linked-layout:has(.support-linked-sources[hidden]){grid-template-columns:minmax(0,1fr)}
      .support-linked-sources[hidden]{display:none}
      .support-linked-sources{display:flex;flex-direction:column;align-items:stretch;overflow:auto;background:var(--card);border-inline-end:1px solid var(--line)}
      .support-linked-sources-header{display:flex;flex:none;align-items:center;justify-content:space-between;gap:6px;min-height:44px;padding-inline:12px 4px;border-bottom:1px solid var(--line)}
      .support-linked-sources-title{margin:0;font-size:14px;font-weight:650}
      .support-linked-source{position:relative;display:grid;grid-template-columns:34px minmax(0,1fr);align-items:center;gap:9px;width:calc(100% - 16px);padding:9px 10px;margin:6px 8px;border:1px solid transparent;border-radius:11px;background:transparent;color:var(--ink);text-align:start;cursor:pointer}
      .support-linked-source:hover{background:var(--paper)}
      .support-linked-source[aria-pressed=true]{background:color-mix(in srgb,var(--brand) 24%,var(--card));border-color:color-mix(in srgb,var(--brand) 70%,var(--line));box-shadow:none}
      .support-linked-source-avatar{display:grid;place-items:center;width:32px;height:32px;border-radius:50%;background:color-mix(in srgb,var(--brand) 12%,var(--card));color:var(--brand);font-weight:700}
      .support-linked-source-body{display:grid;gap:2px;min-width:0}
      .support-linked-source-title,.support-linked-source-sub,.support-linked-source-preview{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      .support-linked-source-title{font-size:13px;font-weight:650}
      .support-linked-source-sub,.support-linked-source-preview{font-size:11px;color:var(--muted)}
      #supportDetail #supportCaseNewMessage{display:grid;place-items:center;flex:none;box-sizing:border-box;width:44px;min-width:44px;height:44px;min-height:44px;margin:0;padding:0;border:0;border-radius:8px;background:transparent;color:var(--brand);font-size:25px;font-weight:400;line-height:1}
      #supportDetail #supportCaseNewMessage:is(:hover,:focus-visible){background:var(--paper)}
      #supportDetail #supportCaseNewMessage:disabled{color:var(--muted);cursor:not-allowed}
      #supportDetail #supportCaseNewMessage:focus-visible{outline:2px solid var(--brand);outline-offset:-3px}
      @media(max-width:900px){.support-linked-layout{display:flex;flex-direction:column}.support-linked-sources{flex:none;flex-direction:row;align-items:center;border-inline-end:0;border-bottom:1px solid var(--line)}.support-linked-sources-header{border-bottom:0}.support-linked-source{flex:none;width:auto;max-width:180px}}
      .support-case-read-history{display:flex;flex-direction:column;gap:8px;flex:1;min-height:0;overflow:auto;padding:12px}
      .support-case-read-history article{border-radius:10px;background:var(--paper);padding:8px 10px;overflow-wrap:anywhere}
      .support-case-read-history article p{margin:4px 0;white-space:pre-wrap}
      .support-case-read-history article small{color:var(--muted)}
      #supportDetail #supportLinkedDialog .operator-composer #chatText{background:transparent!important}
      #supportLinkedDialog #operatorCompanyPanelOpen{display:grid;place-items:center;flex:none;width:44px;min-width:44px;height:44px;min-height:44px;padding:0}
      #supportLinkedDialog #operatorCompanyPanelOpen[hidden]{display:none}
      @media(min-width:901px){#supportLinkedDialog #operatorCompanyPanelOpen{display:none}}
      #supportHistory,#supportCaseReplies{display:flex;flex-direction:column;gap:8px;padding:12px 0}
      #supportCaseReplies{padding-top:0}
      #supportDetail .support-case-scroll .support-message{align-self:flex-start;max-width:min(90%,580px);min-width:0;box-sizing:border-box;margin:0;border:1px solid var(--line);border-radius:11px;background:var(--app-raised,var(--paper));overflow-wrap:anywhere;padding:9px 12px}
      #supportDetail .support-case-scroll .support-message[data-direction=outgoing]{align-self:flex-end;margin:0;background:var(--app-raised,var(--paper))}
      #supportDetail .support-case-scroll .support-message small{font-size:11px;margin-top:5px}
      #supportDetail .support-case-scroll .support-message-meta{display:flex;align-items:baseline;flex-wrap:wrap;gap:3px 10px;color:var(--muted);font-size:12px;margin-bottom:4px}
      #supportDetail .support-case-scroll .support-message-meta strong{color:var(--ink)}
      #supportDetail .support-case-scroll [data-message-body]{white-space:pre-wrap}
      #supportDetail [data-support-panel][hidden],#supportDetail .support-case-main[hidden],#supportDetail .support-case-tabs [hidden]{display:none!important}
      @media(max-width:899px){
        #supportDetail{top:var(--support-visual-top,0px);bottom:auto;height:var(--support-visual-height,100dvh);padding:0}
        #supportDetail .support-modal-card{height:100%;max-height:100%;border-radius:0}
        #supportDetail .support-card-header{padding:max(8px,env(safe-area-inset-top)) 12px 8px}
        #supportDetail .support-card-columns{display:flex;flex-direction:column;gap:0;padding:0}
        #supportDetail :is(.support-case-data,.support-case-main,.support-case-company){flex:1;border:0;border-radius:0;margin:0}
        #supportDetail .support-company-divider{display:none}
        #supportDetail .support-case-data{padding:12px}
        #supportDetail .support-case-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));padding:0 8px;gap:0}
        #supportDetail .support-case-tabs button{min-width:0;min-height:34px;padding:4px;font-size:13px;overflow-wrap:anywhere}
        #supportDetail .support-case-scroll{padding-inline:12px}
        #supportDetail .support-case-compose textarea{font-size:16px}
      }
      @media(max-width:1000px){#supportInbox .support-table-head,#supportInbox .support-row{grid-template-columns:minmax(0,2fr) minmax(0,1.4fr) minmax(0,1fr) minmax(0,1fr);gap:12px}#supportInbox .support-table-head>span:last-child{display:none}#supportInbox .support-date-cell{grid-column:1/-1;font-size:11px}#supportDetail .support-work-fields{grid-template-columns:repeat(2,minmax(0,1fr))}}
      @media(max-width:600px){
        #supportInbox .top{gap:8px}#supportInbox #supportRefresh{width:40px;min-height:40px;padding:0;font-size:0}#supportInbox #supportRefresh:before{content:'↻';font-size:22px}#supportInbox .support-count-line{font-size:12px;flex-wrap:wrap}
        #supportInbox .support-search{flex-basis:100%;max-width:none}#supportInbox .support-quick-filters{flex:1}#supportInbox .support-quick-filters button{padding:8px;font-size:12px}
        #supportInbox #supportAdvanced[data-open=true]{grid-template-columns:1fr}#supportInbox #supportSlaSettings .support-sla-form{position:fixed;left:16px;right:16px;top:144px;width:auto;z-index:30}
        #supportInbox .support-table-head{display:none}#supportInbox #supportRows{border-top:1px solid var(--line);border-radius:12px}
        #supportInbox .support-row{grid-template-columns:minmax(0,1fr) auto;gap:10px;padding:16px}
        #supportInbox .support-case-cell,#supportInbox .support-company-cell{grid-column:1/-1}
        #supportInbox .support-company-cell:has(.support-company-empty){display:none}
        #supportInbox .support-company-cell>.support-cell-label{position:static;width:auto;height:auto;clip-path:none;display:block;margin-bottom:5px;color:var(--muted);font-size:11px}
        #supportInbox .support-date-cell{grid-row:auto}
        #supportInbox .support-state-cell{grid-column:1}#supportInbox .support-owner-cell{grid-column:2;text-align:right;max-width:145px}
        #supportInbox .support-date-cell{grid-column:1/-1}#supportInbox .support-date-cell .support-cell-label{display:inline;margin-right:5px}
        #supportDetail .support-primary-actions{gap:6px}#supportDetail .support-primary-actions button{min-height:44px;padding:8px;font-size:12px}
      }`;document.head.append(style);
  }
  const caseTabs=new Map();
  const mediaTitle=kind=>t(({image:'photo',audio:'voiceMessage',voice:'voiceMessage',video:'video',document:'file',text:'caseTextMessage'})[kind]||'attachment');
  const endpoint=(window.TENANT_AI_AGENTS_CONFIG?.endpoint||'/api/platform/ai/')+'support-tickets';
  let member=null,epoch=0,listRevision=0,detailRevision=0,members=[],channels=[],selected=null,nextOffset=null,rows=[],timer,directTicketKey='',returnFocus=null,modalOpen=false,returningToQueue=false,pendingQueueRoute=null,bodyOverflow='',drafts=new Map(),detailData=null;
  const identity=person=>person?String(person.tenant_id)+':'+String(person.telegram_id):'';
  let accessCapabilities={},detailRequest=null;
  let companyAuthPending=false;
  let supportAuthPending=false,listSnapshot=null,listFlight=null,listDirty=false,lastListMarkup='';
  const visible=()=>$('view-support')?.classList.contains('active')===true;
  const allowed=()=>!supportAuthPending&&!!member&&member.active!==false&&
    !accessCapabilities.hidden_module_pages?.includes('support')&&
    (window.tenantOperator?.hasRight('support')??(accessCapabilities.modules?.support===true));
  const listFreshFor=30000;
  const stableScope=value=>Array.isArray(value)?value.map(stableScope):value&&typeof value==='object'?
    Object.fromEntries(Object.keys(value).sort().map(key=>[key,stableScope(value[key])])):value;
  const supportScope=data=>JSON.stringify(stableScope([identity(data?.member),data?.member?.role,data?.member?.active,
    data?.member?.department_id,data?.member?.workflow,[...(data?.member?.permissions||[])].sort(),
    Object.fromEntries(Object.entries(data?.capabilities||{}).filter(([key])=>!['deal_board','notification_events'].includes(key))),
    data?.role_permissions]));
  let lastSupportScope='';
  let manualCaseUILoad=null;
  function ensureManualCaseUI(){
    if(window.tenantOperator?.openManualCaseCreate)return Promise.resolve(window.tenantOperator);
    if(manualCaseUILoad)return manualCaseUILoad;
    manualCaseUILoad=new Promise((resolve,reject)=>{const script=document.createElement('script');script.src='/assets/tenant-operator-dialogs.js';script.async=true;script.dataset.supportManualCaseLoader='true';const fail=()=>{script.remove();manualCaseUILoad=null;reject(Error(t('error')));};script.onerror=fail;script.onload=()=>{if(window.tenantOperator?.openManualCaseCreate)resolve(window.tenantOperator);else fail();};document.head.appendChild(script);});return manualCaseUILoad;
  }
  function notice(text){const node=(modalOpen?$('supportDetailNotice'):null)||$('supportNotice');if(node)node.textContent=text||'';}
  const actionLogText=key=>({
    ru:{title:'История действий',empty:'Подтверждённых действий после взятия обращения пока нет.',unavailable:'Журнал действий временно недоступен.',omitted:'Показаны последние действия.',staff:'Сотрудник',taken:'Взял обращение в работу',message:'Написал клиенту',task:'Создал задачу',developerStarted:'Начал разговор с разработчиком',developerEnded:'Завершил разговор с разработчиком',resolved:'Отметил обращение решённым',updated:'Обновил обращение',status:'статус',assigned_to:'ответственного',priority:'приоритет',description:'описание проблемы',next_steps:'что требуется сотруднику',employee_request:'запрос сотрудника',status_new:'Новое',status_waiting:'Ждёт сотрудника',status_in_progress:'Взято в работу',status_resolved:'Решено',message_text:'Текстовое сообщение',message_voice:'Голосовое сообщение',message_photo:'Фото',message_video:'Видео',message_file:'Файл'},
    az:{title:'Fəaliyyət tarixçəsi',empty:'Müraciət götürüldükdən sonra təsdiqlənmiş fəaliyyət qeydə alınmayıb.',unavailable:'Fəaliyyət jurnalı müvəqqəti əlçatan deyil.',omitted:'Son fəaliyyətlər göstərilir.',staff:'Əməkdaş',taken:'Müraciəti işə götürdü',message:'Müştəriyə yazdı',task:'Tapşırıq yaratdı',developerStarted:'Tərtibatçı ilə söhbətə başladı',developerEnded:'Tərtibatçı ilə söhbəti bitirdi',resolved:'Müraciəti həll edilmiş kimi qeyd etdi',updated:'Müraciəti yenilədi',status:'statusu',assigned_to:'məsul şəxsi',priority:'prioriteti',description:'problem təsvirini',next_steps:'əməkdaş üçün tapşırığı',employee_request:'əməkdaşın sorğusunu',status_new:'Yeni',status_waiting:'Əməkdaş gözləyir',status_in_progress:'İşlənir',status_resolved:'Həll olunub',message_text:'Mətn mesajı',message_voice:'Səsli mesaj',message_photo:'Foto',message_video:'Video',message_file:'Fayl'},
    en:{title:'Activity history',empty:'No confirmed actions have been recorded since the case was taken.',unavailable:'The activity log is temporarily unavailable.',omitted:'Showing the latest actions.',staff:'Staff member',taken:'Took the case',message:'Messaged the customer',task:'Created a task',developerStarted:'Started a developer conversation',developerEnded:'Ended a developer conversation',resolved:'Marked the case resolved',updated:'Updated the case',status:'status',assigned_to:'assignee',priority:'priority',description:'problem description',next_steps:'required action',employee_request:'employee request',status_new:'New',status_waiting:'Waiting for staff',status_in_progress:'In progress',status_resolved:'Resolved',message_text:'Text message',message_voice:'Voice message',message_photo:'Photo',message_video:'Video',message_file:'File'}
  }[i18n.language]||{})[key]||key;
  function actionLabel(item){
    if(item.kind==='taken')return actionLogText('taken');
    if(item.kind==='message_sent')return actionLogText('message')+' · '+actionLogText('message_'+(item.message_kind||'text'));
    if(item.kind==='task_created')return actionLogText('task');
    if(item.kind==='developer_started')return actionLogText('developerStarted');
    if(item.kind==='developer_ended')return actionLogText('developerEnded');
    if(item.kind==='resolved')return actionLogText('resolved');
    if(item.kind==='updated'){
      const fields=(item.fields||[]).map(field=>field==='status'&&item.status
        ?actionLogText('status')+' «'+actionLogText('status_'+item.status)+'»'
        :actionLogText(field));
      return actionLogText('updated')+(fields.length?' · '+fields.join(', '):'');
    }
    return actionLogText('updated');
  }
  function renderCaseActionLog(activity){
    const host=$('supportActionLog');if(!host)return;
    const title=document.createElement('h3');title.textContent=actionLogText('title');host.replaceChildren(title);
    const empty=document.createElement('p');empty.className='support-action-empty';
    if(!activity?.available){
      empty.textContent=activity?.loading?t('loading'):actionLogText('unavailable');
      if(activity?.loading)empty.setAttribute('role','status');
      host.append(empty);return;
    }
    const items=Array.isArray(activity.events)?activity.events:[];
    if(!items.length){empty.textContent=actionLogText('empty');host.append(empty);return;}
    if(activity.omitted){empty.textContent=actionLogText('omitted');host.append(empty);}
    const list=document.createElement('ol');list.className='support-action-timeline';list.setAttribute('aria-label',actionLogText('title'));
    for(const item of items){
      const row=document.createElement('li');row.className='support-action-item';
      const icon=document.createElement('span');icon.className='support-action-icon';icon.setAttribute('aria-hidden','true');
      icon.textContent=item.kind==='taken'||item.kind==='resolved'||item.kind==='developer_ended'?'✓':item.kind==='message_sent'?'↗':item.kind==='task_created'?'▣':'•';
      const content=document.createElement('div');content.className='support-action-content';
      const line=document.createElement('div');line.className='support-action-line';
      const label=document.createElement('span');label.className='support-action-label';label.textContent=actionLabel(item);
      const time=document.createElement('time');time.className='support-action-time';time.dateTime=String(item.at||'');time.textContent=item.at?i18n.date(item.at):'';
      line.append(label,time);content.append(line);
      const actor=document.createElement('small');actor.className='support-action-actor';actor.textContent=item.actor_name||actionLogText('staff');content.append(actor);
      row.append(icon,content);list.append(row);
    }
    host.append(list);
  }
  async function loadCaseTasks(state){
    const host=$('supportLinkedTasks'),flow=window.tenantTaskFlow;
    if(!host||!flow||!activeTicket(state))return;
    const source={kind:'case',id:String(state.ticket.id)};
    try{
      const result=await flow.readLinkedTasks(source);
      if(!host.isConnected||!activeTicket(state))return;
      host.replaceChildren();
      flow.renderRelated(host,result.tasks,source);
    }catch{}
  }
  async function refreshCaseActivity(state,{restart=false}={}){
    if(!activeTicket(state))return;
    if(state.activityFlight&&!restart)return state.activityFlight;
    state.activityRequest?.abort();
    const request=new AbortController(),ticketId=state.ticket.id,query=caseActivityQuery('activity_only');
    state.activityRequest=request;
    const current=()=>activeTicket(state)&&state.activityRequest===request&&!request.signal.aborted;
    const flight=api('/'+encodeURIComponent(ticketId)+'?'+query,'GET',undefined,request.signal).then(result=>{
      if(!current())return;
      if(String(result.ticket_id??result.ticket?.id)!==String(ticketId))throw Error(t('error'));
      renderCaseActionLog(result.activity);
    }).catch(error=>{
      if(!current())return;
      if([401,403,404,409].includes(error.status)){
        // An access loss discovered after the primary paint must remove the
        // previously authorized card rather than leave it visible.
        disposeDetail();
        renderOpeningCard(null,error.message||t('error'),()=>open(ticketId));
        return;
      }
      renderCaseActionLog(null);
    }).finally(()=>{
      if(state.activityRequest===request){state.activityFlight=null;state.activityRequest=null;}
    });
    state.activityFlight=flight;return flight;
  }
  const tabText=key=>({
    ru:{overview:'Обращение',history:'Обращение',details:'Данные',activity:'Лента',dialog:'Диалог',company:'Компания',tabs:'Обращение',noAcceptedHistory:'Не удалось подтвердить время принятия. История обращения недоступна.',noDialog:'Связанный диалог недоступен.'},
    az:{overview:'Müraciət',history:'Müraciət',details:'Məlumat',activity:'Lent',dialog:'Dialoq',company:'Şirkət',tabs:'Müraciət',noAcceptedHistory:'Qəbul vaxtı təsdiqlənməyib. Müraciətin yazışması əlçatan deyil.',noDialog:'Əlaqəli dialoq əlçatan deyil.'},
    en:{overview:'Case',history:'Case',details:'Data',activity:'Activity',dialog:'Dialogue',company:'Company',tabs:'Case',noAcceptedHistory:'The acceptance time could not be verified. The case history is unavailable.',noDialog:'The linked conversation is unavailable.'}
  }[i18n.language]||{})[key]||key;
  const cardText=key=>({
    ru:{creator:'Создал',createdAt:'Дата создания',description:'Описание обращения',employeeRequest:'Что требуется сделать сотруднику',original:'Исходное описание',unknown:'Не указано',missingDescription:'Введите описание обращения.',copy:'Копировать ссылку',copied:'Ссылка скопирована.',createLink:'Создать ссылку',noLink:'Активной ссылки нет.',expired:'Срок ссылки истёк.',linkConfirm:'Создать на 7 дней публичную ссылку с данными обращения и перепиской от принятия диалога до создания обращения? По ссылке будут видны имя клиента и подтверждённый номер.',noCompany:'Компания недоступна или не привязана.',resize:'Изменить ширину панели компании',priority:'Приоритет',urgent:'Срочный',high:'Высокий',normal:'Обычный',low:'Низкий'},
    az:{creator:'Yaradan',createdAt:'Yaradılma tarixi',description:'Müraciətin təsviri',employeeRequest:'Əməkdaşdan nə tələb olunur',original:'İlkin təsvir',unknown:'Göstərilməyib',missingDescription:'Müraciətin təsvirini yazın.',copy:'Keçidi kopyala',copied:'Keçid kopyalandı.',createLink:'Keçid yarat',noLink:'Aktiv keçid yoxdur.',expired:'Keçidin müddəti bitib.',linkConfirm:'Müraciətin məlumatları və dialoqun qəbulundan müraciətin yaradılmasına qədərki yazışma üçün 7 günlük açıq keçid yaradılsın? Keçiddə müştərinin adı və təsdiqlənmiş nömrəsi görünəcək.',noCompany:'Şirkət əlçatan deyil və ya bağlanmayıb.',resize:'Şirkət panelinin enini dəyiş',priority:'Prioritet',urgent:'Təcili',high:'Yüksək',normal:'Adi',low:'Aşağı'},
    en:{creator:'Created by',createdAt:'Created at',description:'Case description',employeeRequest:'What the employee needs to do',original:'Original description',unknown:'Unspecified',missingDescription:'Enter a case description.',copy:'Copy link',copied:'Link copied.',createLink:'Create link',noLink:'No active link.',expired:'The link has expired.',linkConfirm:'Create a 7-day public link with case details and messages between accepting the dialogue and creating the case? The link will show the customer name and verified phone.',noCompany:'The company is unavailable or unlinked.',resize:'Resize the company panel',priority:'Priority',urgent:'Urgent',high:'High',normal:'Normal',low:'Low'}
  }[i18n.language]||{})[key]||key;
  const deleteCopy=key=>({
    ru:{button:'Удалить',confirm:'Удалить это обращение? Переписка WhatsApp сохранится, а ссылки на обращение станут недоступны.',done:'Обращение удалено.'},
    az:{button:'Sil',confirm:'Bu müraciət silinsin? WhatsApp yazışması saxlanacaq, müraciətin keçidləri isə əlçatan olmayacaq.',done:'Müraciət silindi.'},
    en:{button:'Delete',confirm:'Delete this request? WhatsApp history will be kept and request links will stop working.',done:'Request deleted.'}
  }[i18n.language]||{})[key]||'';
  const caseDescriptionLabel=()=>({ru:'Описание проблемы',az:'Problem təsviri',en:'Problem description'}[i18n.language]||'Problem description');
  const formatCopy=key=>({
    ru:{button:'Обработка ИИ',working:'ИИ обрабатывает описание…',review:'Проверьте результат и нажмите «Сохранить».',changed:'Текст изменился во время обработки. Запустите ИИ ещё раз.'},
    az:{button:'AI ilə hazırla',working:'AI təsviri hazırlayır…',review:'Nəticəni yoxlayın və «Yadda saxla» düyməsini basın.',changed:'Emal zamanı mətn dəyişdi. AI-ni yenidən başladın.'},
    en:{button:'Format with AI',working:'AI is formatting the description…',review:'Review the result and select Save.',changed:'The text changed during formatting. Run AI again.'}
  }[i18n.language]||{})[key]||'';
  const casePanes=['overview','dialog','details','company'];
  const editDescriptionText=()=>({ru:'Редактировать описание',az:'Təsviri redaktə et',en:'Edit description'}[i18n.language]||'Edit description');
  const desktopCase=()=>window.matchMedia?.('(min-width: 900px)').matches??window.innerWidth>=900;
  const scrollPanel=name=>$('supportPanel-'+(name==='history'||name==='activity'?'overview':name));
  const caseRoute=ticket=>ticket.external_dialog||({provider:'connect',lead_id:ticket.lead_id,channel_id:ticket.channel_id,conversation_id:ticket.conversation_id});
  const canOpenCaseDialog=ticket=>{
    if(ticket.dialog_unavailable===true)return false;
    const route=caseRoute(ticket);
    return Boolean(route.lead_id&&route.channel_id&&route.conversation_id&&window.tenantOperator?.hasRight('dialogs'));
  };
  const ticketPath=(ticket,suffix='')=>'/'+encodeURIComponent(ticket.id)+suffix;
  const scopedParams=()=>new URLSearchParams({expected_tenant_id:String(member?.tenant_id||''),expected_user_id:String(member?.telegram_id||'')});
  const activeTicket=state=>Boolean(state)&&state===detailData&&modalOpen&&selected===state.ticket.id&&allowed();
  function mountCaseCompany(state){
    if(companyAuthPending||!activeTicket(state))return;
    const desktop=desktopCase(),visible=desktop?(state.activeTab!=='dialog'||state.companyRecoveredAfterAuth===true):state.activeTab==='company';
    // The parent tab hides the panel on mobile. Keep it mounted while hidden, then
    // reconcile it through mount() when shown so a stale embedded handle is repaired.
    if(!desktop&&!visible){state.companyPanel?.setVisible(true);return;}
    if(desktop&&!visible){state.companyPanel?.setVisible(false);return;}
    const host=$('supportCompanyHost');
    if(!host)return;
    if(desktop&&state.companyRecoveredAfterAuth===true&&state.companyPanel&&state.companyHost===host){
      state.companyPanel.setVisible(true);
      return;
    }
    state.companyHost=host;
    const bindingEnabled=accessCapabilities.dialog_company_binding===true;
    const crmEnabled=Boolean(window.tenantDialogCrm)&&(bindingEnabled||['customers','deals','tasks'].some(right=>window.tenantOperator?.hasRight(right)));
    if(!canOpenCaseDialog(state.ticket)){host.textContent=tabText('noDialog');return;}
    if((!bindingEnabled&&!crmEnabled)||!window.tenantDialogueCompany){
      host.textContent=cardText('noCompany');return;
    }
    const route=caseRoute(state.ticket),current=()=>activeTicket(state)&&host.isConnected;
    const crmApi=(path,method,data)=>apiAt(endpoint.replace(/support-tickets$/,''),
      path.startsWith('dialogs/crm-relations?')?path+'&case_id='+encodeURIComponent(state.ticket.id):path,method,data);
    let crmMount=null;
    state.companyPanel=window.tenantDialogueCompany.mount({host,route,member,caseId:state.ticket.id,embedded:true,visible:true,bindingEnabled,crmEnabled,
      onClear:()=>{state.companyPanel=null;},
      multiCompany:accessCapabilities.dialog_company_set===true,isCurrent:current,
      onCrmOpen:crmHost=>{
        if(!crmEnabled||!current()||!crmHost?.isConnected)return;
        const canCreate=()=>state.ticket.support_update_allowed===true&&canOpenCaseDialog(state.ticket);
        const actionCurrent=()=>current()&&!companyAuthPending&&!crmHost.closest('[hidden]')&&canCreate();
        const actions=[
          {id:'supportCrmCreateDeal',section:'deals',label:()=>window.tenantDealCreate?.label(),
            allowed:()=>canCreate()&&window.tenantDealCreate?.canCreate()===true,
            open:()=>window.tenantDealCreate.open({title:displayName(state.ticket),
              dialogPhone:/@g\.us$/i.test(route.conversation_id)?'':verifiedCasePhone(state.ticket)})},
          {id:'supportCrmCreateTask',section:'tasks',label:()=>window.tenantTaskBridge?.label?.(),
            allowed:()=>canCreate()&&window.tenantTaskBridge?.canCreate?.()===true&&typeof window.tenantTaskFlow?.createFromDialog==='function',
            open:(isCurrent,reload)=>window.tenantTaskFlow.createFromDialog(isCurrent,{kind:'case',id:state.ticket.id},reload)}
        ];
        crmMount??=window.tenantDialogCrm.mount({host:crmHost,route,member,api:crmApi,actions,actionCurrent,
          isCurrent:()=>current()&&crmHost.isConnected,
          onOpenConversation:target=>{
            if(!window.tenantAppNavigate?.('dialogs',true))return;
            window.tenantOperator?.openDialog(target,false,'',{replaceHistoryEntry:true});
          }});
        crmMount?.load();
      },
      onCrmClear:()=>{crmMount?.dispose();crmMount=null;},
      onChanged:binding=>{if(current()&&crmMount)window.tenantDialogCrm?.companyChanged(binding);}
    });
  }
  function installCompanyDivider(columns,node){
    const setWidth=value=>{
      const width=Math.round(Math.min(40,Math.max(16,value)));
      columns.style.setProperty('--support-company-width',width+'%');node.setAttribute('aria-valuenow',width);
    };
    node.onpointerdown=event=>{if(event.button!==0)return;event.preventDefault();node.setPointerCapture(event.pointerId);};
    node.onpointermove=event=>{if(!node.hasPointerCapture(event.pointerId))return;
      const rect=columns.getBoundingClientRect();
      setWidth((rect.right-event.clientX)/rect.width*100);
    };
    node.onkeydown=event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      event.preventDefault();const width=Number(node.getAttribute('aria-valuenow'));
      setWidth(({ArrowLeft:width+2,ArrowRight:width-2,Home:20,End:40})[event.key]);
    };
  }
  const caseSourcesText=key=>({
    ru:{sources:'Диалоги',original:'Из обращения',write:'Новое сообщение',caseRead:'Переписка по обращению · только просмотр',emptyCaseRead:'В обращении нет сохранённых сообщений.',earlier:'Более ранние сообщения',noPhone:'Нет подтверждённого номера клиента.',noChannel:'Нет доступного личного WhatsApp-источника для отправки.',noSource:'Источник пока недоступен.'},
    az:{sources:'Dialoqlar',original:'Müraciətdən',write:'Yeni mesaj',caseRead:'Müraciət yazışması · yalnız baxış',emptyCaseRead:'Bu müraciətdə saxlanmış mesaj yoxdur.',earlier:'Əvvəlki mesajlar',noPhone:'Müştərinin təsdiqlənmiş nömrəsi yoxdur.',noChannel:'Mesaj göndərmək üçün əlçatan şəxsi WhatsApp mənbəyi yoxdur.',noSource:'Mənbə hələ əlçatan deyil.'},
    en:{sources:'Dialogues',original:'From the case',write:'New message',caseRead:'Case conversation · read only',emptyCaseRead:'No messages were saved in this case.',earlier:'Earlier messages',noPhone:'No verified customer phone number.',noChannel:'No personal WhatsApp source is available for sending.',noSource:'The source is not available yet.'}
  }[i18n.language]||{})[key]||'';
  const linkedRouteKey=route=>JSON.stringify([route.provider,String(route.channel_id),String(route.lead_id),route.conversation_id]);
  function releaseCaseDialog(state=detailData){
    const visit=state?.dialogVisit;
    if(!visit)return;
    state.dialogVisit=null;
    visit.abort.abort();visit.session?.release();visit.caseHistory?.remove();
    $('supportLinkedSources')?.replaceChildren();$('supportCaseNewMessage')?.remove();
  }
  async function showCaseDialog(state){
    const host=$('supportLinkedDialog'),message=$('supportLinkedNotice'),sidebar=$('supportLinkedSources');
    if(!activeTicket(state)||state.activeTab!=='dialog'||state.dialogVisit)return;
    const routeAvailable=canOpenCaseDialog(state.ticket);
    const visit={session:null,abort:new AbortController(),sequence:0,rows:[],phone:''};
    state.dialogVisit=visit;
    const current=()=>activeTicket(state)&&state.activeTab==='dialog'&&state.dialogVisit===visit&&host.isConnected;
    const original=caseRoute(state.ticket);
    const tabs=new Map();
    let operator;
    function renderSources(){
      if(!sidebar||!current())return;
      sidebar.replaceChildren();$('supportCaseNewMessage')?.remove();tabs.clear();sidebar.hidden=!visit.hasSourceList;
      // An already-linked source is still available for the next message.
      // The server opens the existing thread instead of creating a duplicate.
      const newChatSources=visit.ownSources||[];
      const button=document.createElement('button');button.type='button';button.id='supportCaseNewMessage';
      button.textContent='+';button.setAttribute('aria-label',caseSourcesText('write'));
      button.setAttribute('aria-haspopup','dialog');
      button.disabled=!visit.phone||!newChatSources.length;
      button.title=routeAvailable?caseSourcesText(button.disabled?(!visit.phone?'noPhone':'noChannel'):'write'):tabText('noDialog');
      if(button.disabled)button.setAttribute('aria-description',button.title);
      $('supportCaseNavigationActions')?.append(button);
      if(!button.disabled){
        button.onclick=()=>void window.tenantDialogNewChat.openForCase({
          ticketId:String(state.ticket.id),phone:visit.phone,
          ...(newChatSources.length===1?{channelId:newChatSources[0].channel_id}:{channelIds:newChatSources.map(source=>source.channel_id)}),
          preferredChannelId:newChatSources.some(source=>String(source.channel_id)===String(original.channel_id))?original.channel_id:newChatSources[0].channel_id,
          isCurrent:current,onOpened:async(route,draft)=>{
            if(!current())return;
            const linked=visit.rows.find(row=>linkedRouteKey(row)===linkedRouteKey(route));
            if(linked)linked.case_linked=true;else visit.rows.push({...route,case_linked:true});
            renderSources();await choose(route);
            if(!draft||!current()||visit.selected!==linkedRouteKey(route))return false;
            const field=host.querySelector('#chatText');
            if(!field||field.disabled||field.readOnly||field.value.trim())return false;
            field.value=draft;field.dispatchEvent(new Event('input',{bubbles:true}));return true;
          }
        });
      }
      if(!visit.hasSourceList)return;
      const header=document.createElement('div');header.className='support-linked-sources-header';sidebar.append(header);
      const label=document.createElement('h3');label.className='support-linked-sources-title';label.textContent=caseSourcesText('sources');header.append(label);
      for(const route of visit.rows){
        const row=document.createElement('button');row.type='button';row.className='support-linked-source';
        const key=linkedRouteKey(route);
        const name=route.customer_name||state.ticket.contact_name||state.ticket.customer_display_name||visit.phone||route.conversation_id;
        const source=route.channel_name||'WhatsApp';
        const subtitle=[source,visit.phone].filter(Boolean).join(' · ');
        row.setAttribute('aria-label',source);
        row.innerHTML=`<span class="support-linked-source-avatar" aria-hidden="true">${esc(String(name).slice(0,1).toLocaleUpperCase())}</span><span class="support-linked-source-body"><span class="support-linked-source-title" data-user-content>${esc(name)}</span><span class="support-linked-source-sub" data-user-content>${esc(subtitle)}</span>${route.original?`<span class="support-linked-source-preview">${esc(caseSourcesText('original'))}</span>`:''}</span>`;
        row.setAttribute('aria-pressed',String(key===visit.selected));
        row.onclick=()=>void choose(route);tabs.set(key,row);sidebar.append(row);
      }
    }
    async function choose(route){
      if(!current()||!operator)return;
      const seq=++visit.sequence;
      visit.session?.release();visit.session=null;visit.caseHistory?.remove();visit.caseHistory=null;
      visit.selected=linkedRouteKey(route);
      for(const [key,row] of tabs)row.setAttribute('aria-pressed',String(key===visit.selected));
      const selected=()=>current()&&seq===visit.sequence;
      const unavailable=()=>{
        if(!selected())return;
        visit.session?.release();visit.session=null;
        message.textContent=tabText('noDialog');
      };
      message.textContent=t('loading');
      if(route.caseHistoryOnly){
        const history=document.createElement('div');history.className='support-case-read-history';
        history.setAttribute('aria-label',caseSourcesText('caseRead'));visit.caseHistory=history;host.append(history);
        const earlier=document.createElement('button');earlier.type='button';earlier.className='outline';
        earlier.textContent=caseSourcesText('earlier');earlier.hidden=true;history.append(earlier);
        let before='';
        async function readCaseHistory(){
          const params=scopedParams();params.set('assignee_history','1');
          if(before)params.set('before',before);
          earlier.disabled=true;
          try{
            const page=await apiAt(endpoint,ticketPath(state.ticket)+'?'+params,'GET',undefined,visit.abort.signal);
            if(!selected())return;
            const messages=Array.isArray(page?.messages)?page.messages:[];
            const fragment=document.createDocumentFragment();
            for(const item of messages){
              const article=document.createElement('article'),label=document.createElement('small'),body=document.createElement('p');
              const date=item.happened_at||item.created_at;
              label.textContent=[item.author_name,date?new Date(date).toLocaleString():null].filter(Boolean).join(' · ');
              body.textContent=item.body||t(item.message_type)||'';
              article.append(label,body);fragment.append(article);
            }
            earlier.after(fragment);before=page?.next_before||'';earlier.hidden=!before;
            message.textContent=messages.length||history.querySelector('article')?caseSourcesText('caseRead'):caseSourcesText('emptyCaseRead');
          }catch{if(selected()){history.replaceChildren();message.textContent=tabText('noDialog');}}
          finally{if(selected())earlier.disabled=false;}
        }
        earlier.onclick=()=>void readCaseHistory();
        await readCaseHistory();return;
      }
      try{
        const session=operator.mountConversation?.(host,route,{supportCase:true,onAccessLost:unavailable});
        visit.session=session;
        if(!session||!await session.open()){unavailable();return;}
        if(selected())message.textContent='';
      }catch{unavailable();}
    }
    if(!routeAvailable){
      if(state.ticket.dialog_unavailable===true){
        sidebar?.replaceChildren();if(sidebar)sidebar.hidden=true;$('supportCaseNewMessage')?.remove();
      }else renderSources();
      message.textContent=tabText('noDialog');return;
    }
    message.textContent=t('loading');
    try{
      if(state.ticket.external_dialog?.provider==='operator_widget'){
        operator=await ensureManualCaseUI();
        if(!current())return;
        visit.rows=[original];
        renderSources();
        await choose(original);
        return;
      }
      const params=scopedParams();params.set('linked_dialogues','1');
      const pending=apiAt(endpoint,ticketPath(state.ticket)+'?'+params,'GET',undefined,visit.abort.signal).catch(()=>null);
      operator=await ensureManualCaseUI();
      const linked=await pending;
      if(!current())return;
      const rows=linked?.dialogs;
      visit.rows=Array.isArray(rows)?rows.filter(row=>row?.provider==='connect'&&row.channel_id&&row.lead_id&&row.conversation_id):[];
      visit.hasSourceList=linked?.case_history_only===true||visit.rows.length>0;
      if(linked?.case_history_only===true||!visit.rows.length)visit.rows.unshift({...original,original:true,
        caseHistoryOnly:linked?.case_history_only===true,channel_name:state.ticket.channel_name});
      visit.phone=/^\+[1-9]\d{5,14}$/.test(linked?.verified_phone||'')?linked.verified_phone:'';
      renderSources();
      if(visit.phone&&window.tenantDialogNewChat?.sourcesForCase){
        void window.tenantDialogNewChat.sourcesForCase().then(owned=>{
          if(current()){visit.ownSources=owned;renderSources();}
        }).catch(()=>{});
      }
      await choose(visit.rows.find(row=>row.original)||visit.rows[0]);
    }catch{
      if(!current())return;
      releaseCaseDialog(state);message.textContent=tabText('noDialog');
    }
  }
  function afterCasePaint(task){
    if(document.hidden||!window.requestAnimationFrame){setTimeout(task,0);return;}
    window.requestAnimationFrame(()=>setTimeout(task,0));
  }
  function syncCasePanels(){
    if(!detailData||!modalOpen)return;
    const desktop=desktopCase();
    if(desktop&&['details','company'].includes(detailData.activeTab))detailData.activeTab='overview';
    const active=detailData.activeTab;
    const host=$('supportDetailContent'),tabs=host.querySelector('.support-case-tabs');
    if(!tabs)return;
    const navigation=tabs.parentElement,tabHost=desktop?host.querySelector('.support-case-main'):$('supportCaseBody');
    if(navigation.parentNode!==tabHost){if(desktop)tabHost.prepend(navigation);else host.querySelector('.support-card-header').after(navigation);}
    host.querySelector('.support-case-main').hidden=['details','company'].includes(active);
    host.querySelector('.support-card-columns').classList.toggle('support-card-live-dialog',desktop&&active==='dialog');
    const format=$('supportFormatDescription');
    if(format)format.hidden=active!=='overview';
    for(const name of casePanes){
      const panel=$('supportPanel-'+name),tab=$('supportTab-'+name),dataRegion=desktop&&['details','company'].includes(name);
      panel.hidden=(!dataRegion&&name!==active)||(name==='company'&&active==='dialog'&&detailData.companyRecoveredAfterAuth!==true);
      panel.setAttribute('role',dataRegion?'region':'tabpanel');
      panel.setAttribute('aria-labelledby',dataRegion?(name==='company'?'supportCompanyHeading':'supportDataHeading'):tab.id);
      tab.hidden=dataRegion;tab.setAttribute('aria-selected',String(name===active));tab.tabIndex=name===active?0:-1;
      if(panel.hidden)panel.querySelectorAll('audio,video').forEach(media=>media.pause?.());
    }
    const state=detailData;
    if(state.panelEffectsPending)return;
    state.panelEffectsPending=true;
    afterCasePaint(()=>{
      state.panelEffectsPending=false;
      if(!activeTicket(state))return;
      mountCaseCompany(state);
      if(state.activeTab==='overview')document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
      if(!state.publicLinkLoaded){
        state.publicLinkLoaded=true;
        void loadPublicLink(state);
      }
    });
  }
  function selectCaseTab(name,{focus=false,persist=true,clearReply=false}={}){
    if(name==='history'||name==='activity')name='overview';
    if(!detailData||!casePanes.includes(name))return;
    const previous=detailData.activeTab;
    if(previous&&previous!==name)detailData.tabScroll[previous]=scrollPanel(previous)?.scrollTop||0;
    detailData.activeTab=name;
    if(previous==='dialog'&&name!=='dialog')releaseCaseDialog(detailData);
    syncCasePanels();
    if(focus)$('supportTab-'+name)?.focus({preventScroll:true});
    const activePanel=scrollPanel(name);
    const savedTop=detailData.tabScroll[name];
    if(activePanel&&previous!==name&&savedTop!==undefined)activePanel.scrollTop=savedTop;
    caseTabs.set(identity(member)+':'+selected,name);
    if(persist&&new URLSearchParams(location.search).get('support_ticket_id')===selected){const url=new URL(location.href);url.searchParams.set('support_ticket_tab',name);history.replaceState(history.state,'',url.pathname+url.search+url.hash);}
    if(name==='dialog')void showCaseDialog(detailData);
    if(name==='overview'&&previous&&previous!=='overview'){
      void refreshCaseActivity(detailData);
      void loadCaseTasks(detailData);
    }
  }
  function renderCaseClient(ticket){
    const host=$('supportCaseClient'),operator=window.tenantOperator;
    const route={...caseRoute(ticket),customer_kind:/@g\.us$/i.test(ticket.conversation_id||'')?'group':'contact'};
    const name=displayName(ticket),phone=verifiedCasePhone(ticket);
    if(operator?.renderHistoryHeader)
      operator.renderHistoryHeader(host,route,{name,phone,showAvatar:canOpenCaseDialog(ticket)});
    else host.innerHTML='<div class="operator-dialog-head-identity"><strong data-user-content>'+esc(name)+'</strong><span class="operator-header-meta" data-user-content>'+esc(phone)+'</span></div>';
    if(notificationUuid(ticket.related_customer?.id)&&notificationUuid(member?.tenant_id)){
      const link=document.createElement('a');link.dataset.supportCustomerCard='';
      link.textContent=customerCaseWords().openCustomer;
      link.href='/app?'+new URLSearchParams({view:'customers',contact_id:ticket.related_customer.id,contacts_tenant:member.tenant_id});
      host.append(link);
    }
  }
  function installCaseTabs(ticket){
    const host=$('supportCaseBody'),tabs=document.createElement('div');tabs.className='support-case-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',tabText('tabs'));
    const panels={};
    for(const name of casePanes){
      const tab=document.createElement('button'),panel=document.createElement('section');
      tab.type='button';tab.id='supportTab-'+name;tab.dataset.supportTab=name;tab.setAttribute('role','tab');tab.setAttribute('aria-controls','supportPanel-'+name);
      tab.textContent=tabText(name);tab.onclick=()=>selectCaseTab(name,{clearReply:true});tabs.append(tab);
      panel.id='supportPanel-'+name;panel.dataset.supportPanel=name;panel.tabIndex=0;panel.hidden=name==='overview';panels[name]=panel;
    }
    const summary=$('supportCaseActivity'),format=$('supportFormatDescription');
    panels.details.className='support-case-data';panels.details.append($('supportCaseData'));
    panels.company.className='support-case-company';
    panels.company.innerHTML=`<h3 id="supportCompanyHeading">${esc(tabText('company'))}</h3><div id="supportCompanyHost"></div>`;
    const columns=document.createElement('div'),main=document.createElement('div'),divider=document.createElement('div');
    columns.className='support-card-columns';main.className='support-case-main';divider.className='support-company-divider';
    divider.tabIndex=0;divider.setAttribute('role','separator');divider.setAttribute('aria-orientation','vertical');
    divider.setAttribute('aria-label',cardText('resize'));divider.setAttribute('aria-valuemin','16');divider.setAttribute('aria-valuemax','40');divider.setAttribute('aria-valuenow','20');
    columns.append(panels.details,main,divider,panels.company);host.append(columns);installCompanyDivider(columns,divider);
    const navigation=document.createElement('div'),actions=document.createElement('div');
    navigation.className='support-case-navigation';
    actions.id='supportCaseNavigationActions';actions.className='support-case-navigation-actions';
    if(format)actions.append(format);
    navigation.append(tabs,actions);
    main.append(navigation,panels.overview,panels.dialog);
    panels.dialog.innerHTML='<p id="supportLinkedNotice" role="status" aria-live="polite"></p><div class="support-linked-layout"><aside id="supportLinkedSources" class="support-linked-sources" hidden></aside><div id="supportLinkedDialog" class="support-linked-dialog"></div></div>';
    panels.overview.className='support-case-overview';
    const overviewTitle=document.createElement('h3');overviewTitle.id='supportCaseOverviewTitle';overviewTitle.className='support-case-overview-title';overviewTitle.hidden=true;
    const focusedAttachment=document.createElement('div');focusedAttachment.id='supportCaseFocusedAttachment';
    panels.overview.append(overviewTitle,summary,focusedAttachment,$('supportLinkedTasks'),$('supportActionLog'));
    renderCaseClient(ticket);
    tabs.onkeydown=event=>{
      const names=desktopCase()?casePanes.filter(name=>!['details','company'].includes(name)):casePanes;
      const index=names.indexOf(event.target.dataset.supportTab);if(index<0)return;
      const next={Home:0,End:names.length-1,ArrowRight:(index+1)%names.length,ArrowLeft:(index+names.length-1)%names.length}[event.key];
      if(next!==undefined){event.preventDefault();selectCaseTab(names[next],{focus:true,clearReply:true});}
    };
  }
  function caseActivityQuery(mode){
    const query=scopedParams();
    query.set('case_activity','1');
    query.set(mode,'1');
    return query;
  }
  async function apiAt(base,path='',method='GET',data,signal){
    const current=member,version=epoch;
    const response=await fetch(base+path,{method,signal,credentials:'same-origin',cache:'no-store',headers:data?{'Content-Type':'application/json'}:{},...(data?{body:JSON.stringify({...data,expected_tenant_id:current?.tenant_id,expected_user_id:current?.telegram_id})}:{})});
    const payload=await response.json();
    if(!document?.body||version!==epoch||identity(current)!==identity(member))throw new Error(t('companyChanged'));
    if(!response.ok||!payload.success){const error=new Error(payload.error||t('error'));error.status=response.status;throw error;}
    return payload.result;
  }
  const api=(path='',method='GET',data,signal)=>apiAt(endpoint,path,method,data,signal);
  const slaEndpoint=endpoint.replace(/support-tickets$/,'support-sla-policy');
  const preferenceEndpoint=endpoint.replace(/support-tickets$/,'support-preferences');
  let supportPreferenceLoaded=false,supportPreferenceFlight=null,supportPreferenceSave=Promise.resolve();
  async function loadSupportPreference(){
    if(supportPreferenceLoaded)return;
    if(supportPreferenceFlight)return supportPreferenceFlight;
    const version=epoch;
    $('supportMine').disabled=true;$('supportAssignee').disabled=true;
    supportPreferenceFlight=(async()=>{try{
      const saved=await apiAt(preferenceEndpoint);
      if(version===epoch){$('supportAssignee').value=saved.mine?'me':'';filterOptions();}
    }catch(error){if(version===epoch)notice(error.message);}finally{if(version===epoch){supportPreferenceLoaded=true;supportPreferenceFlight=null;$('supportMine').disabled=false;$('supportAssignee').disabled=false;}}})();
    return supportPreferenceFlight;
  }
  function saveSupportPreference(){
    const version=epoch,mine=$('supportAssignee').value==='me';
    supportPreferenceSave=supportPreferenceSave.catch(()=>{}).then(async()=>{if(version!==epoch)return;try{await apiAt(preferenceEndpoint,'','POST',{mine});}catch(error){if(version===epoch)notice(error.message);}});
  }

  function installSlaControls(panel){
    const actions=panel.querySelector('.support-actions'),status=$('supportStatus'),filters=$('supportRows');if(!actions||!status||!filters)return;
    if(!status.querySelector('option[value="attention"]')){const option=document.createElement('option');option.value='attention';option.textContent=t('attentionQueue');status.append(option);}
    const attention=document.createElement('button');attention.type='button';attention.className='outline';attention.id='supportAttention';updateAttentionButton();attention.setAttribute('aria-pressed','false');attention.onclick=()=>{status.value=status.value==='attention'?'unresolved':'attention';load();};actions.insertBefore(attention,$('supportRefresh'));
    const settings=document.createElement('details');settings.id='supportSlaSettings';settings.hidden=true;const summary=document.createElement('summary');summary.textContent=t('slaConfigure');const help=document.createElement('p');help.textContent=t('slaHelp');const form=document.createElement('form');form.className='support-sla-form';
    for(const level of ['urgent','high','normal','low']){const label=document.createElement('label'),title=document.createElement('span'),input=document.createElement('input');title.textContent=priorityText(level);input.type='number';input.min='1';input.max='720';input.step='1';input.required=true;input.dataset.slaHours=level;label.append(title,input);form.append(label);}
    const submit=document.createElement('button'),result=document.createElement('p');submit.type='submit';submit.className='primary';submit.textContent=t('slaSave');result.setAttribute('role','status');result.setAttribute('aria-live','polite');form.append(submit,result);form.onsubmit=async event=>{event.preventDefault();if(submit.disabled)return;const response_hours={};for(const level of ['urgent','high','normal','low'])response_hours[level]=Number(form.querySelector(`[data-sla-hours="${level}"]`).value);if(Object.values(response_hours).some(value=>!Number.isInteger(value)||value<1||value>720)){result.textContent=t('error');return;}submit.disabled=true;try{await apiAt(slaEndpoint,'','PUT',{response_hours});result.textContent=t('slaSaved');await load();}catch(error){result.textContent=error.message||t('error');}finally{submit.disabled=false;}};settings.append(summary,help,form);filters.before(settings);
    const style=document.createElement('style');style.textContent='#supportInbox .support-sla-form{display:grid;grid-template-columns:repeat(4,minmax(90px,1fr));gap:10px;align-items:end;margin:10px 0}#supportInbox .support-sla-form label{margin:0}@media(max-width:600px){#supportInbox .support-sla-form{grid-template-columns:1fr 1fr}}#supportDetail .support-recommendation-results article{padding:10px;margin:8px 0;border:1px solid var(--line);border-radius:10px;background:var(--paper)}#supportDetail .support-recommendation-results a{color:var(--brand);font-weight:700}';panel.append(style);
  }
  function install(){
    const page=$('operatorSupport');if(!page||$('supportInbox'))return;
    const panel=document.createElement('article');panel.id='supportInbox';
    panel.innerHTML=`<header class="top"><div><h1 data-i18n="support">${t('support')}</h1><div class="support-count-line"><span id="supportCount" class="crm-count-badge"></span><span id="supportQueueLabel"></span></div></div><div class="support-actions"><button type="button" class="outline" id="supportMine" aria-pressed="false">${t('mine')}</button><button type="button" class="refresh" id="supportRefresh">${t('refresh')}</button></div></header><section class="support-queue"><form id="supportSearchForm" autocomplete="off"></form><div class="support-filters"><label class="support-search"><span class="support-visually-hidden">${t('searchTickets')}</span><input type="search" id="supportSearch" form="supportSearchForm" name="support_query" autocomplete="off" placeholder="${workspaceText('search')}"></label><div id="supportQuickFilters" class="support-quick-filters"></div><button type="button" class="outline support-filter-toggle" id="supportFiltersToggle" aria-expanded="false" aria-controls="supportAdvanced">${t('filters')}</button><div class="support-advanced" id="supportAdvanced"><label><span>${t('status')}</span><select id="supportStatus"><option value="unresolved">${t('unresolved')}</option>${statuses.map(key=>`<option value="${key}">${t(key)}</option>`).join('')}<option value="all">${t('allTickets')}</option></select></label><label><span>${t('assignee')}</span><select id="supportAssignee"></select></label><label><span>${t('channel')}</span><select id="supportChannel"></select></label></div></div><p id="supportNotice" role="status" aria-live="polite"></p><div class="support-table-head" aria-hidden="true"><span>${workspaceText('case')}</span><span data-i18n="supportCompanies">${t('supportCompanies')}</span><span>${t('status')}</span><span>${t('assignee')}</span><span>${t('lastMessage')}</span></div><div id="supportRows"></div><button type="button" id="supportMore" class="outline" hidden>${t('more')}</button><div id="supportDetail" role="dialog" aria-modal="true" aria-labelledby="supportTicketTitle" hidden><div id="supportDetailContent" class="support-modal-card" tabindex="-1"></div></div></section>`;
    page.appendChild(panel);installSlaControls(panel);
    $('supportQuickFilters').append($('supportMine'),$('supportAttention'));$('supportMine').textContent=workspaceText('mine');$('supportMine').title=t('mine');$('supportMine').setAttribute('aria-label',t('mine'));$('supportRefresh').title=t('refresh');$('supportRefresh').setAttribute('aria-label',t('refresh'));
    const settings=$('supportSlaSettings'),settingsLabel=settings.querySelector('summary');settingsLabel.textContent='⚙';settingsLabel.title=workspaceText('settings');settingsLabel.setAttribute('aria-label',workspaceText('settings'));const settingsHelp=settings.querySelector('p');settingsHelp.className='support-sla-explanation';settings.querySelector('form').prepend(settingsHelp);panel.querySelector('.top .support-actions').prepend(settings);
    $('supportSearchForm').onsubmit=event=>event.preventDefault();
    document.body.appendChild($('supportDetail'));syncSupportViewport();
    $('supportDetailContent').addEventListener('click',event=>{const button=event.target.closest?.('[data-ticket-media-open]');if(button&&$('supportDetailContent').contains(button))void openTicketMedia(button);});
    const detailContent=$('supportDetailContent'),rememberDraft=()=>{if(modalOpen&&selected)saveDraft(selected);};detailContent.addEventListener('input',rememberDraft);detailContent.addEventListener('change',rememberDraft);
    const style=document.createElement('style');style.textContent=`#supportInbox h1{margin:0}#supportInbox .panel{background:var(--card);color:var(--ink)}#supportInbox .support-heading,#supportInbox .support-actions{display:flex;gap:10px;justify-content:space-between;align-items:center;flex-wrap:wrap}#supportInbox .support-filters{display:grid;grid-template-columns:minmax(190px,2fr) repeat(3,minmax(120px,1fr));gap:12px;margin:0 0 18px}#supportInbox .support-filters label{min-width:0;margin:0}#supportInbox input,#supportInbox select,#supportInbox textarea,#supportDetail input,#supportDetail select,#supportDetail textarea{background:var(--card);color:var(--ink);width:100%;box-sizing:border-box;border:1px solid var(--line);border-radius:10px;padding:10px}#supportInbox .support-row{display:grid;grid-template-columns:minmax(150px,1.1fr) minmax(170px,1.5fr) minmax(145px,1fr);gap:16px;padding:17px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}#supportInbox small{display:block;color:var(--muted)}#supportDetail{position:fixed;inset:0;z-index:10000;display:flex;align-items:center;justify-content:center;padding:24px;background:rgb(0 0 0 / 58%);box-sizing:border-box}#supportDetail[hidden]{display:none}#supportDetail .support-modal-card{width:min(1120px,100%);max-height:min(92dvh,980px);overflow:auto;overscroll-behavior:contain;background:var(--card);color:var(--ink);border-radius:18px;padding:24px;box-shadow:0 24px 80px rgb(0 0 0 / 35%)}#supportDetail h2{margin:4px 0}#supportDetail small{display:block;color:var(--muted)}#supportDetail .support-heading,#supportDetail .support-actions{display:flex;gap:10px;justify-content:space-between;align-items:center;flex-wrap:wrap}#supportDetailContent>.support-heading{position:sticky;top:-24px;z-index:5;padding:8px 0;background:var(--card);border-bottom:1px solid var(--line)}#supportDetail .support-meta b{display:block}#supportDetail p,#supportHistory{white-space:pre-wrap;overflow-wrap:anywhere}#supportDetail .support-message{padding:11px;margin:8px 0;border-radius:10px;background:var(--paper);border:1px solid var(--line)}#supportDetail .support-message[data-direction=outgoing]{margin-left:10%;background:color-mix(in srgb,var(--brand) 10%,var(--card))}#supportDetail .support-media-preview{display:grid;gap:8px;margin-top:8px}#supportDetail .support-media-preview img,#supportDetail .support-media-preview video{max-width:min(680px,100%);max-height:55vh;object-fit:contain;background:#111;border-radius:8px}#supportDetail .support-media-preview audio{max-width:100%}#supportDetail .support-photo{cursor:zoom-in}#supportDetail .support-photo.is-zoomed{max-width:100%;max-height:none;width:auto;height:auto;cursor:zoom-out}#supportDetail .support-edit{display:grid;gap:12px;margin:16px 0}#supportDetail .support-meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:16px 0}#supportDetail .support-ai-state{padding:12px;border-radius:10px;background:var(--app-warning-bg,var(--paper));color:var(--app-warning-ink,var(--ink));margin:14px 0}#supportDetail .support-actions button:disabled{opacity:.5;cursor:not-allowed}#supportMine[aria-pressed=true]{border-color:var(--brand);background:var(--paper)}#supportInbox .support-link{font:inherit;color:var(--brand);background:transparent;padding:0;margin-top:5px;text-align:left}@media(max-width:850px){#supportInbox .support-filters{grid-template-columns:1fr 1fr}#supportInbox .support-search{grid-column:1/-1}}@media(max-width:600px){#supportInbox .support-row{grid-template-columns:1fr}#supportInbox .support-filters{grid-template-columns:1fr}#supportInbox .support-search{grid-column:auto}#supportDetail{padding:0}#supportDetail .support-modal-card{width:100%;height:100dvh;max-height:none;border-radius:0;padding:16px;box-sizing:border-box}#supportDetailContent>.support-heading{top:-16px}#supportDetail .support-meta{grid-template-columns:1fr}#supportDetail .support-actions{justify-content:flex-start}#supportDetail .support-actions button{flex:1;white-space:normal}}`;
    style.textContent+=`#supportInbox .support-filter-toggle{display:none}#supportInbox .support-advanced{display:contents}@media(max-width:600px){#supportInbox .support-filter-toggle{display:block}#supportInbox .support-advanced{display:none}#supportInbox .support-advanced[data-open=true]{display:grid;grid-template-columns:1fr;gap:12px;grid-column:1/-1}}`+`#supportDetailContent>.support-heading{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 12px;align-items:center}#supportDetailContent>.support-heading>div{min-width:0;overflow-wrap:anywhere}#supportDetailContent>.support-heading>#supportClose{grid-column:2;grid-row:1;min-height:44px;align-self:start}#supportDetail button:focus-visible,#supportDetail select:focus-visible{outline:2px solid var(--brand);outline-offset:2px}@media(max-width:600px){#supportDetail{top:var(--support-visual-top,0px);bottom:auto;height:var(--support-visual-height,100dvh)}#supportDetail .support-modal-card{height:100%;max-height:100%;padding-bottom:max(16px,env(safe-area-inset-bottom))}}#supportDetail .support-case-tabs{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:4px;position:sticky;top:0;z-index:6;background:var(--card);padding:8px 0;border-bottom:1px solid var(--line)}#supportDetail .support-case-tabs button{min-width:0;min-height:48px;padding:8px 6px;white-space:normal;overflow-wrap:anywhere;font-size:13px;line-height:1.25;background:transparent;color:var(--muted);border:1px solid transparent;border-radius:9px}#supportDetail .support-case-tabs [aria-selected=true]{background:var(--paper);color:var(--brand);border-color:var(--line);font-weight:700}#supportDetail [data-support-panel]{min-width:0;padding-top:12px}#supportDetail [data-support-panel][hidden]{display:none!important}#supportDetailContent>.support-heading{position:static}#supportDetailNotice:empty{display:none}#supportDetail .support-history-actions{display:flex;gap:8px;flex-wrap:wrap}#supportDetail .support-history-actions button{min-height:44px;white-space:normal}#supportDialogueHistory{min-width:0;min-height:180px}#supportDialogueHistory .operator-message{box-sizing:border-box}#supportDetail #supportCaseMaterials{margin-top:24px;border-top:1px solid var(--line);padding-top:16px}#supportDetail #supportCaseMaterials>summary{cursor:pointer;font-weight:650;min-height:32px}#supportDetail .support-case-consultations{margin:0;padding:0;border:0}#supportDetail .support-case-consultations button{white-space:normal;overflow-wrap:anywhere;max-width:100%}#supportDetail .support-case-consultations .support-edit select{min-width:0}#supportDetail [data-support-dialog-history] [data-media-open][hidden]{display:none}#supportDetail .support-case-tabs button:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}#supportDetail .support-card-header{position:sticky;top:-24px;z-index:6;background:var(--card);padding:8px 0 0}#supportDetail .support-card-header>.support-heading{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 12px;position:static}#supportDetail .support-card-header .support-heading>div{min-width:0;overflow-wrap:anywhere}#supportDetail .support-card-header #supportClose{grid-column:2;grid-row:1;align-self:start;min-height:44px}#supportDetail .support-card-header h2{font-size:18px;line-height:1.3}#supportDetail .support-card-header .support-case-tabs{position:static}@media(max-width:600px){#supportDetail .support-card-header{top:-16px}}#supportDetail [data-support-dialog-history] [data-native-audio=true]>button[data-media-open]:not([hidden]){display:block!important}#supportDetail .support-modal-card{height:min(92dvh,980px);box-sizing:border-box}@media(max-width:600px){#supportDetail .support-modal-card{height:100%}}@media(max-width:600px){#supportDetail .support-case-tabs{grid-template-columns:repeat(2,minmax(0,1fr))}#supportDetail .support-case-tabs button{font-size:12px;padding:8px 3px;word-break:normal;overflow-wrap:normal}}`;$('supportInboxBaseStyle')?.remove();style.id='supportInboxBaseStyle';document.head.appendChild(style);
    installWorkspaceStyle();
    $('supportFiltersToggle').onclick=()=>{const expanded=$('supportFiltersToggle').getAttribute('aria-expanded')!=='true';$('supportFiltersToggle').setAttribute('aria-expanded',String(expanded));$('supportAdvanced').dataset.open=String(expanded);};
    $('supportRefresh').onclick=()=>load();$('supportStatus').onchange=()=>load();$('supportAssignee').onchange=()=>{saveSupportPreference();load();};$('supportChannel').onchange=()=>load();$('supportMore').onclick=()=>load(true);
    $('supportSearch').oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>load(),250);};
    $('supportMine').onclick=()=>{$('supportAssignee').value=$('supportAssignee').value==='me'?'':'me';saveSupportPreference();load();};
    filterOptions();
  }
  function assigneeOptions(value,name=''){
    const hasCurrent=value!=null&&members.some(m=>String(m.telegram_id)===String(value));
    const current=value!=null&&!hasCurrent?`<option value="${esc(value)}" selected>${esc(name||value)}</option>`:'';
    return `<option value="">${t('unassigned')}</option>`+current+members.map(m=>`<option value="${esc(m.telegram_id)}" ${String(value)===String(m.telegram_id)?'selected':''}>${esc(m.display_name||m.telegram_id)}</option>`).join('');
  }
  function filterOptions(){
    const assignee=$('supportAssignee'),value=assignee.value;assignee.innerHTML=`<option value="">${t('allEmployees')}</option><option value="me">${t('mine')}</option><option value="unassigned">${t('unassigned')}</option>`+members.map(m=>`<option value="${esc(m.telegram_id)}">${esc(m.display_name||m.telegram_id)}</option>`).join('');assignee.value=value;
    const channel=$('supportChannel'),old=channel.value;channel.innerHTML=`<option value="">${t('allChannels')}</option>`+channels.map(row=>`<option value="${esc(row.id)}">${esc(row.name||row.id)}</option>`).join('');channel.value=old;
    $('supportMine').setAttribute('aria-pressed',String(assignee.value==='me'));syncQueueToolbar();
  }
  function badge(count){const node=$('supportUnresolvedCount');if(node){node.textContent=String(count);node.hidden=count===0;node.setAttribute('aria-label',t('unresolved')+': '+count);}}
  function unassignedBadge(count){
    const original=$('supportUnresolvedCount');
    if(!original)return;
    let group=$('supportNavCounts');
    if(member?.role!=='owner'||!allowed()||!Number.isSafeInteger(count)||count<=0){
      if(group){group.before(original);group.remove();}
      return;
    }
    if(!group){
      group=document.createElement('span');group.id='supportNavCounts';group.className='badge';
      const unassigned=document.createElement('b');unassigned.id='supportUnassignedCount';unassigned.className='badge';
      unassigned.setAttribute('role','img');
      original.before(group);group.append(original,unassigned);
    }
    const node=$('supportUnassignedCount'), label=t('unassigned')+': '+count;
    node.textContent=String(count);node.title=label;node.setAttribute('aria-label',label);
  }
  const safeIdentityName=value=>{const name=String(value||'').trim();return /@(?:s\.whatsapp\.net|g\.us|lid)$/i.test(name)?'':name;};
  const verifiedCasePhone=ticket=>{const value=String(ticket.customer_verified_phone||'').trim();return /^\+?[0-9 ()-]+$/.test(value)&&value.replace(/\D/g,'').length>=7&&value.replace(/\D/g,'').length<=15?value:'';};
  function displayName(ticket){return safeIdentityName(ticket.contact_name)||t('customer');}
  const caseDisplayStatus=ticket=>{
    if(ticket.status==='resolved')return 'resolved';
    return ticket.status==='in_progress'?'in_progress':'waiting';
  };
  const caseQueueLabel=(ticket,status)=>ticket.completion_outcome==='test_stopped'
    ?t('testStoppedUnresolved'):caseStatusText(status);
  const priorityText=value=>t(({low:'priorityLow',normal:'priorityNormal',high:'priorityHigh',urgent:'priorityUrgent'})[value]||'priorityNormal');
  let activeAttentionCount=0;
  function updateAttentionButton(){const button=$('supportAttention');if(button){button.textContent=workspaceText('attention')+(activeAttentionCount?` · ${activeAttentionCount}`:'');button.title=t('attentionQueue');button.setAttribute('aria-label',t('attentionQueue')+(activeAttentionCount?' · '+activeAttentionCount:''));button.setAttribute('aria-pressed',String($('supportStatus')?.value==='attention'));}}
  function renderSlaSettings(policy){
    const host=$('supportSlaSettings');if(!host)return;const permitted=policy&&typeof policy==='object'&&!Array.isArray(policy);host.hidden=!permitted;if(!permitted)return;
    for(const level of ['urgent','high','normal','low']){const input=host.querySelector(`[data-sla-hours="${level}"]`);if(input&&document.activeElement!==input)input.value=Number.isInteger(policy[level])?String(policy[level]):'';}
  }
  function load(append=false,{visit=false}={}){
    if(!allowed()||(visit&&!visible()))return;
    install();
    if(!supportPreferenceLoaded){const version=epoch;return loadSupportPreference().then(()=>{if(version===epoch)return load(append,{visit});});}
    const params=new URLSearchParams({status:$('supportStatus').value,assignee:$('supportAssignee').value,search:$('supportSearch').value,channel_id:$('supportChannel').value});
    const key=params.toString();
    if(append&&(!listSnapshot||listSnapshot.key!==key||nextOffset==null))return;
    if(!append&&visit&&!listDirty&&listSnapshot?.key===key&&
       (listSnapshot.paged||Date.now()-listSnapshot.at<listFreshFor))return;
    params.set('offset',String(append?nextOffset:0));
    const requestKey=params.toString();
    if(listFlight?.key===requestKey)return listFlight.promise;
    const revision=++listRevision,version=epoch;
    const flight={key:requestKey};
    listFlight=flight;
    const current=()=>version===epoch&&revision===listRevision&&allowed();
    flight.promise=(async()=>{try{const result=await api('?'+params);if(!current())return;
      listSnapshot={key,at:Date.now(),paged:append};listDirty=false;
      members=result.members;channels=result.channels||[];rows=append?rows.concat(result.tickets):result.tickets;nextOffset=result.next_offset;activeAttentionCount=Number(result.attention_count)||0;badge(result.unresolved_count||0);unassignedBadge(result.unassigned_count);updateAttentionButton();renderSlaSettings(result.sla_policy);filterOptions();
      const focusedTicket=$('supportRows').contains(document.activeElement)?document.activeElement.closest('[data-support-id]')?.dataset.supportId:null;
      $('supportCount').textContent=workspaceText('shown')+': '+rows.length+(nextOffset!==null?'+':'');
      const markup=rows.map(ticket=>{
        const status=caseDisplayStatus(ticket);
        const label=caseQueueLabel(ticket,status);
        const companies=ticket.dialog_companies||(ticket.dialog_company_name?[{name:ticket.dialog_company_name,active:true}]:[]);
        return `<article class="support-row"${ticket.priority==='urgent'?' data-urgent':''}>
          <div class="support-case-cell"><button type="button" class="support-case-link" data-support-id="${esc(ticket.id)}" title="#${esc(ticket.id.slice(0,8).toUpperCase())}" aria-label="${esc(t('open')+': '+displayName(ticket))}" data-user-content>${esc(displayName(ticket))}</button>${window.tenantCompanyPriorityBadge?.(ticket.new_companies)||''}${verifiedCasePhone(ticket)?`<small class="support-customer-phone" data-user-content>${esc(verifiedCasePhone(ticket))}</small>`:''}${ticket.title?`<strong class="support-case-title" data-user-content>${esc(ticket.title)}</strong>`:''}<p class="support-excerpt" data-user-content>${esc(ticket.description)}</p><small class="support-source" data-user-content>${esc(ticket.channel_name||ticket.channel_id)}${ticket.source==='ai_handoff'?' · '+t('human'):''}</small></div>
          <div class="support-company-cell"><span class="support-cell-label">${t('supportCompanies')}</span>
            ${companies.length?`<ul class="support-company-list" role="list">${companies.map(company=>`<li class="support-company-chip"${company.active?' data-active':''}><span data-user-content>${esc(company.name)}</span>${company.active?`<span class="support-visually-hidden"> · ${workspaceText('activeCompany')}</span>`:''}</li>`).join('')}</ul>`:'<span class="support-company-empty">—</span>'}
          </div>
          <div class="support-state-cell"><span class="support-status" data-status="${status}">${esc(label)}</span>${['high','urgent'].includes(ticket.priority)?`<small class="support-priority" data-priority="${esc(ticket.priority)}">${priorityText(ticket.priority)}</small>`:''}${ticket.response_due_at_effective?`<small class="support-due">${t('responseDue')}: ${esc(i18n.date(ticket.response_due_at_effective))}</small>`:''}</div>
          <div class="support-owner-cell"><span class="support-cell-label">${t('assignee')}</span><span data-user-content>${esc(ticket.assignee_name||t('unassigned'))}</span></div>
          <div class="support-date-cell"><span class="support-cell-label">${t('lastMessage')}</span><span>${esc(i18n.date(ticket.last_message_at))}</span></div>
        </article>`;
      }).join('')||`<div class="support-empty">${workspaceText('empty')}</div>`;
      if(markup===lastListMarkup&&$('supportRows').childElementCount){$('supportMore').hidden=nextOffset===null;if(!modalOpen)notice('');return;}
      lastListMarkup=markup;$('supportRows').innerHTML=markup;
      $('supportMore').hidden=nextOffset===null;$('supportRows').querySelectorAll('[data-support-id]').forEach(button=>button.onclick=()=>open(button.dataset.supportId,{pushRoute:true}));$('supportRows').querySelectorAll('.support-row').forEach(row=>row.onclick=event=>{if(event.target.closest('button,a,input,select')||window.getSelection?.()?.toString())return;row.querySelector('[data-support-id]')?.click();});if(focusedTicket&&!modalOpen)[...$('supportRows').querySelectorAll('[data-support-id]')].find(button=>button.dataset.supportId===focusedTicket)?.focus({preventScroll:true});if(!modalOpen)notice('');
    }catch(error){if(current()){
      if([401,403,409].includes(error.status)){
        listSnapshot=null;lastListMarkup='';listDirty=true;rows=[];members=[];channels=[];nextOffset=null;
        $('supportRows').replaceChildren();$('supportCount').textContent='';$('supportMore').hidden=true;badge(0);unassignedBadge(0);filterOptions();
      }
      notice(error.message);
    }}finally{if(listFlight===flight)listFlight=null;}})();
    return flight.promise;
  }
  function renderCaseStatus(ticket){
    const resolved=ticket.status==='resolved',assigned=ticket.assigned_to!=null;
    const status=caseDisplayStatus(ticket);
    const label=$('supportCaseStatus'),take=$('supportTake'),resolve=$('supportResolve');
    label.dataset.status=status;
    label.textContent=caseStatusText(status);
    take.hidden=!ticket.support_update_allowed||resolved||ticket.status==='in_progress'||(assigned&&String(ticket.assigned_to)!==String(member?.telegram_id));
    resolve.hidden=!ticket.support_update_allowed||resolved;
    $('supportCaseActions').hidden=take.hidden&&resolve.hidden;
    $('supportEditDescription').hidden=!ticket.support_update_allowed;
  }
  const caseStatusText=key=>i18n.language==='ru'
    ?({waiting:'Ждёт сотрудника',in_progress:'Взято в работу',resolved:'Решено'})[key]:t(key);
  function setDescriptionEditing(state,enable,{focus=false}={}){
    const editing=enable&&state.ticket.support_update_allowed,field=$('supportDescription');
    field.readOnly=!editing;
    $('supportNextStepsField').hidden=!editing;
    $('supportDescriptionControls').hidden=!editing;
    $('supportEditDescription').setAttribute('aria-pressed',String(editing));
    if(!editing)$('supportFormatStatus').textContent='';
    if(editing&&focus){
      field.focus();
      field.setSelectionRange(field.value.length,field.value.length);
    }
  }
  function updateOriginalDescription(ticket){
    const original=ticket.original_description||'';
    $('supportOriginalDescription').textContent=original;
    $('supportOriginalDescriptionBlock').hidden=!original||original===ticket.description;
  }
  function renderDetail(result,initialTab){
    const ticket=result.ticket;ticket.support_update_allowed=result.capabilities?.update!==false;
    detailData={
      ticket,
      tabScroll:{},activeTab:null
    };
    const state=detailData,template=document.createElement('template');
    const currentPriority=ticket.priority||'normal';
    const priorityChoices=['urgent','high','normal'];
    const canFormat=result.capabilities?.update!==false&&accessCapabilities.support_case_ai===true
      &&ticket.lead_id&&ticket.channel_id&&ticket.conversation_id;
    if(currentPriority==='low')priorityChoices.push('low');
    template.innerHTML=`<div class="support-header-actions">
        ${result.capabilities?.delete===true?`<details class="support-header-menu" id="supportHeaderMenu">
          <summary aria-label="${esc(t('moreActions'))}">⋯</summary>
          <div class="support-header-menu-items">
            <button type="button" class="outline" id="supportDelete">${deleteCopy('button')}</button>
          </div>
        </details>`:''}
        <button type="button" class="primary" id="supportSave">${t('save')}</button>
        <button type="button" class="outline" id="supportClose">${t('close')}</button>
      </div>
    <p id="supportDetailNotice" role="alert" aria-live="polite"></p>
    <div id="supportCaseData">
      <h3 id="supportDataHeading">${tabText('details')}</h3>
      <section id="supportCaseClient"></section>
      <section class="support-data-block"><h3>${workspaceText('case')}</h3><dl>
        <div><dt>${t('status')}</dt><dd id="supportCaseStatus" role="status"></dd></div>
        ${ticket.channel_name?`<div><dt>${t('channel')}</dt><dd data-user-content>${esc(ticket.channel_name)}</dd></div>`:''}
        <div><dt>${t('assignee')}</dt><dd><select id="supportEditAssignee" aria-label="${esc(t('assignee'))}">${assigneeOptions(ticket.assigned_to,ticket.assignee_name)}</select></dd></div>
        <div><dt>${cardText('creator')}</dt><dd id="supportCreator" data-user-content>${esc(ticket.creator_name||cardText('unknown'))}</dd></div>
        <div><dt>${cardText('createdAt')}</dt><dd id="supportCreatedAt">${esc(i18n.date(ticket.created_at))}</dd></div>
        <div><dt><label for="supportPriority">${cardText('priority')}</label></dt><dd><select id="supportPriority">${priorityChoices.map(key=>`<option value="${key}" ${key===currentPriority?'selected':''}>${cardText(key)}</option>`).join('')}</select></dd></div>
      </dl></section>
      <div class="support-data-block" id="supportPublicLink"></div>
      <div id="supportCaseActions" hidden>
        <button type="button" class="outline" id="supportTake" hidden>${t('take')}</button>
        <button type="button" class="outline" id="supportResolve" hidden>${t('resolve')}</button>
      </div>
    </div>
    <section id="supportCaseActivity" class="support-activity">
      <div class="support-description-heading">
        <h3><label for="supportDescription">${caseDescriptionLabel()}</label></h3>
        <button type="button" id="supportEditDescription" title="${esc(editDescriptionText())}" aria-label="${esc(editDescriptionText())}" aria-pressed="false" hidden>
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m16 3 5 5M4 15l12-12a2.1 2.1 0 0 1 3 0l2 2a2.1 2.1 0 0 1 0 3L9 20l-6 1 1-6Z"/></svg>
        </button>
      </div>
      <textarea class="support-case-text" id="supportDescription" maxlength="4000" rows="3" required readonly>${esc(ticket.description)}</textarea>
      <section id="supportEmployeeRequest">
        <h4>${cardText('employeeRequest')}</h4>
        <p data-user-content>${esc(ticket.employee_request?.trim()||cardText('unknown'))}</p>
      </section>
      <label id="supportNextStepsField" hidden>${t('nextSteps')}<textarea class="support-case-text" id="supportNextSteps" maxlength="4000" rows="3">${esc(ticket.next_steps)}</textarea></label>
      <p id="supportFormatStatus" class="sub" role="status"></p>
      <div class="support-review-actions" id="supportDescriptionControls" hidden>
        <button type="button" class="primary" id="supportSaveReview">${t('save')}</button>
        <button type="button" class="outline" id="supportCloseDescription">${t('close')}</button>
      </div>
      <details id="supportOriginalDescriptionBlock" hidden><summary>${cardText('original')}</summary><p id="supportOriginalDescription" data-user-content></p></details>
    </section>
    ${canFormat?'<button type="button" class="outline" id="supportFormatDescription">'+formatCopy('button')+'</button>':''}
    <div id="supportLinkedTasks"></div><section id="supportActionLog" class="support-action-log"></section>
    `;
    const title=$('supportCaseBody').querySelector('.support-heading h2');
    const label=String(ticket.title||'').trim()||workspaceText('case')+' #'+ticket.id.slice(0,8).toUpperCase();
    if(title.textContent!==label)title.textContent=label;
    title.id='supportTicketTitle';
    title.title=ticket.id;
    $('supportClose').replaceWith(template.content.querySelector('.support-header-actions'));
    $('supportOpening').replaceWith(template.content);
    installCaseTabs(ticket);
    renderCaseActionLog(result.activity_deferred===true?{loading:true}:result.activity);
    afterCasePaint(()=>{
      if(!activeTicket(state))return;
      void loadCaseTasks(state);
      if(result.activity_deferred===true)void refreshCaseActivity(state);
    });
    if(ticket.channel_name==='Instagram')void window.tenantInstagramCrm?.origins($('supportCaseOverviewTitle')?.parentElement,'ticket',ticket.id,()=>activeTicket(state),closeTicketModal);
    const overviewTitle=$('supportCaseOverviewTitle'),storedTitle=String(ticket.title||'').trim();
    const companyPriority=window.tenantCompanyPriorityBadge?.(ticket.new_companies)||'';
    if(storedTitle||companyPriority){
      overviewTitle.textContent=storedTitle;
      overviewTitle.insertAdjacentHTML('beforeend',companyPriority);
      overviewTitle.hidden=false;
    }
    updateOriginalDescription(ticket);
    if(result.history_context?.boundary_status==='boundary_unknown')$('supportDialogueNotice').textContent=tabText('noAcceptedHistory');
    $('supportClose').onclick=()=>closeTicketModal();
    $('supportDescription').oninput=event=>event.target.setCustomValidity('');
    $('supportEditDescription').onclick=()=>setDescriptionEditing(state,true,{focus:true});
    $('supportCloseDescription').onclick=()=>{
      setDescriptionEditing(state,false);
      $('supportEditDescription').focus({preventScroll:true});
    };
    $('supportSaveReview').onclick=()=> $('supportSave').click();
    const format=$('supportFormatDescription');
    if(format)format.onclick=()=>formatCaseDescription(state,format);
    $('supportSave').onclick=()=>{
      const field=$('supportDescription'),description=field.value.trim();
      const data={},assigned=$('supportEditAssignee').value,nextSteps=$('supportNextSteps').value;
      if(assigned!==String(ticket.assigned_to??''))data.assigned_to=assigned||null;
      if(nextSteps!==(ticket.next_steps||''))data.next_steps=nextSteps;
      if(description!==String(ticket.description||'').trim()){
        if(!description){selectCaseTab('overview');setDescriptionEditing(state,true,{focus:true});field.setCustomValidity(cardText('missingDescription'));field.reportValidity();return;}
        data.description=description;
      }
      if(Object.keys(data).length)return mutate(ticket.id,data,true);
      setDescriptionEditing(state,false);
    };
    $('supportTake').onclick=()=>void mutate(ticket.id,{action:'take'});
    $('supportResolve').onclick=()=>void mutate(ticket.id,{status:'resolved'});
    $('supportPriority').onchange=event=>void mutate(ticket.id,{priority:event.target.value});
    renderCaseStatus(ticket);
    const remove=$('supportDelete');if(remove)remove.onclick=()=>removeTicket(ticket.id,remove);
    const menu=$('supportHeaderMenu');if(menu)menu.onkeydown=event=>{
      if(event.key!=='Escape'||!event.currentTarget.open)return;
      event.stopPropagation();event.preventDefault();
      event.currentTarget.open=false;event.currentTarget.querySelector('summary').focus();
    };
    if(result.capabilities?.update===false)
      for(const id of ['supportSave','supportDescription','supportNextSteps','supportEditAssignee','supportPriority'])$(id).disabled=true;
    const requested=initialTab||new URLSearchParams(location.search).get('support_ticket_tab')||caseTabs.get(identity(member)+':'+ticket.id)||'overview';
    selectCaseTab(requested==='history'||requested==='activity'||casePanes.includes(requested)?requested:'overview');
  }

  async function formatCaseDescription(state,button){
    if(!activeTicket(state)||button.disabled||state.saving)return;
    const description=$('supportDescription'),steps=$('supportNextSteps'),status=$('supportFormatStatus');
    const draft=description.value,previousSteps=steps.value;
    setDescriptionEditing(state,true,{focus:true});
    if(!draft.trim()){
      description.setCustomValidity(cardText('missingDescription'));
      description.reportValidity();
      return;
    }
    button.disabled=true;status.textContent=formatCopy('working');
    try{
      const formatted=await api(ticketPath(state.ticket,'/description'),'POST',{
        request_id:crypto.randomUUID(),description:draft.trim()
      });
      if(!activeTicket(state))return;
      if(description.value!==draft||steps.value!==previousSteps||state.saving){
        status.textContent=formatCopy('changed');
        return;
      }
      if(!formatted?.description?.trim()||!formatted?.next_steps?.trim())throw Error(t('error'));
      description.value=formatted.description;
      description.setCustomValidity('');
      if(!previousSteps.trim())steps.value=formatted.next_steps;
      status.textContent=formatCopy('review');
    }catch(error){if(activeTicket(state))status.textContent=error.message||t('error');}
    finally{if(activeTicket(state))button.disabled=false;}
  }

  function disposeDetail(){
    detailRequest?.abort();
    detailRequest=null;
    const state=detailData;
    detailData=null;
    if(!state)return;
    state.historyRequest?.abort();
    state.activityRequest?.abort();
    clearTimeout(state.linkTimer);
    releaseCaseDialog(state);
    state.companyPanel?.clear();
  }

  async function loadPublicLink(state){
    const host=$('supportPublicLink');
    if(!host||!activeTicket(state))return;
    const current=()=>activeTicket(state)&&host.isConnected;
    const manageable=member?.role==='owner'&&canOpenCaseDialog(state.ticket);
    const path=ticketPath(state.ticket,'/developer-link');
    const label=({ru:'Ссылка для разработчика',az:'Tərtibatçı üçün keçid',en:'Link for the developer'})[i18n.language]||'Link for the developer';
    function paint(link,message=''){
      if(!current())return;
      clearTimeout(state.linkTimer);
      const until=Date.parse(link?.expires_at);
      const url=link&&/^\/public\/case\/[A-Za-z0-9_-]{32,100}$/.test(link.path)&&until>Date.now()?new URL(link.path,location.origin):null;
      host.innerHTML=`
        ${url?`<a target="_blank" rel="noopener noreferrer" href="${esc(url.href)}">${esc(label)}</a>`:`<span>${esc(label)}</span>`}
        ${manageable&&!url&&!message?`<button type="button" id="supportLinkCreate">${cardText('createLink')}</button>`:''}
        <button type="button" class="outline" id="supportLinkCopy" aria-label="${esc(cardText('copy'))}" title="${esc(cardText('copy'))}" ${url?'':'disabled'}>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="3"/><path d="M16 8V7a3 3 0 0 0-3-3H7a3 3 0 0 0-3 3v6a3 3 0 0 0 3 3h1"/></svg>
        </button>
        <p role="status" id="supportLinkStatus">${esc(message||(!url&&link?cardText('expired'):''))}</p>`;
      if(url){
        $('supportLinkCopy').onclick=async()=>{
          if(!current()||Date.now()>=until){paint(link);return;}
          try{await navigator.clipboard.writeText(url.href);if(current()&&$('supportLinkStatus'))$('supportLinkStatus').textContent=cardText('copied');}
          catch{if(current()&&$('supportLinkStatus'))$('supportLinkStatus').textContent=t('error');}
        };
        state.linkTimer=setTimeout(()=>paint(link),until-Date.now());return;
      }
      const create=$('supportLinkCreate');
      if(create)create.onclick=async event=>{
        if(!window.confirm(cardText('linkConfirm')))return;
        const button=event.currentTarget;button.disabled=true;
        try{const result=await api(path,'POST',{});if(current())paint(result.link);}
        catch(error){if(current()){$('supportLinkStatus').textContent=error.message;button.disabled=false;}}
      };
    }
    if(!manageable){paint(null,t('noAccess'));return;}
    paint(null,t('loading'));
    try{const result=await api(path+'?'+scopedParams());if(current())paint(result.link);}
    catch(error){if(current())paint(null,error.status===403?t('noAccess'):error.message);}
  }

  function renderFocusedAttachment(result){
    const item=result.focus_message,ticket=result.ticket,host=$('supportCaseFocusedAttachment');if(!item||!host)return;
    const section=document.createElement('section'),label=document.createElement('p');section.dataset.focusedAttachment='true';
    label.textContent=t('attachment')+' · '+String(item.message_type||'');section.append(label);
    const status=document.createElement('small');status.setAttribute('role','status');
    if(item.media_evidence_context){const details=document.createElement('details'),summary=document.createElement('summary'),hint=document.createElement('small'),text=document.createElement('p');summary.textContent=t('savedMediaEvidence');hint.textContent=t('currentBytesNotChecked');text.textContent=item.media_evidence_context;text.setAttribute('data-user-content','');details.append(summary,hint,text);section.append(details);}
    if(window.tenantOperator?.hasRight('dialogs')&&item.external_id&&ticket.lead_id){
      const button=document.createElement('button');button.type='button';button.className='outline';button.textContent=t('downloadAttachment');
      button.onclick=()=>{if(!window.tenantDownloadAttachment){status.textContent=t('error');return;}
        const query=new URLSearchParams({lead_id:String(ticket.lead_id),message_id:String(item.external_id),channel_id:String(ticket.channel_id),conversation_id:String(ticket.conversation_id),expected_tenant_id:String(member.tenant_id),expected_user_id:String(member.telegram_id),download:'1'});
        void window.tenantDownloadAttachment(button,'/api/platform/crm/chat/attachment?'+query,status);
      };section.append(button);
    }else status.textContent=t('error');
    section.append(status);
    section.tabIndex=-1;
    host.replaceChildren(section);
    section.focus({preventScroll:true});
    section.scrollIntoView?.({block:'nearest'});
  }
  const caseNotificationCopy={
    ru:{source:'Событие уведомления',ai_handoff:'Требуется ответ сотрудника',ai_consultation:'Требуется консультация разработчика',customer_requested_manager:'Клиент попросил сотрудника.',customer_dissatisfied:'Клиент выразил недовольство.',unsupported_evidence:'Для ответа недостаточно проверенных подтверждений. Сотруднику нужно проверить обращение.',unknown:'Не удалось завершить действие. Откройте обращение для проверки.',original:'Исходный текст',technical:'Технические подробности',unavailable:'Связанное обращение или событие недоступно. Возможно, ссылка устарела или доступ изменился.',forbidden:'Нет доступа к этому обращению. Проверьте текущие права.',changed:'Связь уведомления с обращением изменилась. Обновите уведомления и откройте его ещё раз.',failure:'Не удалось загрузить обращение и исходное событие. Попробуйте ещё раз.'},
    az:{source:'Bildiriş hadisəsi',ai_handoff:'Əməkdaşın cavabı tələb olunur',ai_consultation:'Tərtibatçı məsləhəti tələb olunur',customer_requested_manager:'Müştəri əməkdaş istədi.',customer_dissatisfied:'Müştəri narazılıq bildirdi.',unsupported_evidence:'Cavab üçün yoxlanmış təsdiqlər kifayət deyil. Əməkdaş müraciəti yoxlamalıdır.',unknown:'Əməliyyatı tamamlamaq olmadı. Yoxlamaq üçün müraciəti açın.',original:'İlkin mətn',technical:'Texniki təfərrüatlar',unavailable:'Əlaqəli müraciət və ya hadisə əlçatan deyil. Link köhnəlmiş və ya giriş dəyişmiş ola bilər.',forbidden:'Bu müraciətə giriş yoxdur. Cari hüquqları yoxlayın.',changed:'Bildirişin müraciətlə əlaqəsi dəyişib. Bildirişləri yeniləyin və yenidən açın.',failure:'Müraciəti və ilkin hadisəni yükləmək olmadı. Yenidən cəhd edin.'},
    en:{source:'Notification event',ai_handoff:'An employee needs to reply',ai_consultation:'A developer consultation is needed',customer_requested_manager:'The customer asked for an employee.',customer_dissatisfied:'The customer expressed dissatisfaction.',unsupported_evidence:'There is not enough verified evidence for an answer. An employee needs to review the case.',unknown:'Could not complete the action. Open the case to review it.',original:'Original text',technical:'Technical details',unavailable:'The linked case or event is unavailable. The link may be outdated or access may have changed.',forbidden:'You do not have access to this case. Check your current permissions.',changed:'The notification’s case link has changed. Refresh notifications and open it again.',failure:'Could not load the case and its source event. Please try again.'}
  };
  const caseNotificationText=key=>(caseNotificationCopy[i18n.language]||caseNotificationCopy.en)[key];
  const notificationUuid=value=>/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(value||''));
  function caseNotificationReason(code){for(const known of ['customer_requested_manager','customer_dissatisfied','unsupported_evidence'])if([known,'ai_no_answer_handoff:'+known,'ai_developer_consultation:'+known].includes(code))return caseNotificationText(known);return caseNotificationText('unknown')}
  const caseNotificationError=error=>caseNotificationText(error?.status===403?'forbidden':error?.status===409?'changed':error?.status===404||error?.message==='notification_context_invalid'?'unavailable':'failure');
  function validNotificationContext(context,ticketId,notificationId){return context&&context.notification_id===notificationId&&context.case_id===ticketId&&['ai_handoff','ai_consultation'].includes(context.event_kind)&&typeof context.event_key==='string'&&context.event_key.length>0&&context.event_key.length<=1000&&typeof context.reason_code==='string'&&typeof context.title==='string'&&typeof context.body==='string'&&typeof context.created_at==='string'&&Number.isFinite(Date.parse(context.created_at))}
  function renderNotificationContext(context){
    const card=document.createElement('section');card.id='supportNotificationContext';card.tabIndex=-1;card.className='support-message';card.setAttribute('aria-label',caseNotificationText('source'));card.dataset.notificationId=context.notification_id;
    const heading=document.createElement('h3'),time=document.createElement('small'),reason=document.createElement('p');heading.textContent=caseNotificationText(context.event_kind);time.textContent=i18n.date(context.created_at);reason.textContent=caseNotificationReason(context.reason_code);card.append(heading,time,reason);if(context.event_kind==='ai_consultation'){const body=document.createElement('p');body.dataset.notificationBody='';body.setAttribute('data-user-content','');body.textContent=context.body;card.append(body)}
    const original=document.createElement('details'),originalLabel=document.createElement('summary');originalLabel.textContent=caseNotificationText('original');original.append(originalLabel);for(const value of [context.title,context.body]){const text=document.createElement('p');text.textContent=value;text.setAttribute('data-user-content','');original.append(text)}card.append(original);
    const technical=document.createElement('details'),label=document.createElement('summary'),code=document.createElement('p');label.textContent=caseNotificationText('technical');code.textContent=context.reason_code;technical.append(label,code);card.append(technical);
    const host=$('supportCaseFocusedAttachment');if(!host)return null;host.replaceChildren(card);return card;
  }
  function ticketUrl(id='',focus='',notificationId=''){const url=new URL(location.href);if(id){if(url.searchParams.get('support_ticket_id')!==id){url.searchParams.delete('support_ticket_tab');url.searchParams.delete('consultation_reply_id');}url.searchParams.set('view','support');url.searchParams.set('support_ticket_id',id);if(focus)url.searchParams.set('support_ticket_message_id',focus);else url.searchParams.delete('support_ticket_message_id');if(notificationId){url.searchParams.set('notification_id',notificationId);url.searchParams.delete('consultation_reply_id')}else url.searchParams.delete('notification_id');}else{url.searchParams.delete('support_ticket_id');url.searchParams.delete('support_ticket_tab');url.searchParams.delete('consultation_reply_id');url.searchParams.delete('support_ticket_message_id');url.searchParams.delete('notification_id');}return url;}
  function writeTicketRoute(id,focus='',replace=false,notificationId=''){const url=ticketUrl(id,focus,notificationId),state={...history.state,...(id?{view:'support'}:{}),supportTicketModal:!!id,supportTicketId:id||null,supportNotificationId:notificationId||null};history[replace?'replaceState':'pushState'](state,'',url.pathname+url.search+url.hash);}
  function showTicketModal(){const modal=$('supportDetail');if(!modal)return;if(!modalOpen){returnFocus=document.activeElement;bodyOverflow=document.body.style.overflow;document.body.style.overflow='hidden';$('supportInbox')?.setAttribute('inert','');modalOpen=true;}modal.hidden=false;}
  const editableFields={supportDescription:'description',supportNextSteps:'next_steps',
    supportEditAssignee:'assigned_to'};
  function saveDraft(id){
    if(!id||detailData?.ticket?.id!==id)return;
    const values={};
    for(const [key,field] of Object.entries(editableFields)){
      const node=$(key),saved=detailData.ticket[field]??(field==='priority'?'normal':'');
      if(node&&String(node.value)!==String(saved))values[key]=node.value;
    }
    if(Object.keys(values).length)drafts.set(id,values);else drafts.delete(id);
  }
  function restoreDraft(id){
    for(const [key,value] of Object.entries(drafts.get(id)||{})){const node=$(key);if(node)node.value=value;}
  }
  function closeTicketModal(fromHistory=false){
    if(!modalOpen)return;
    const closedId=selected,returnBell=returnFocus?.id==='dialogConsultationBell'?returnFocus:null;
    saveDraft(closedId);
    disposeDetail();
    detailRevision++;
    selected=null;
    modalOpen=false;
    pendingQueueRoute=null;
    document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
    const modal=$('supportDetail');
    if(modal)modal.hidden=true;
    document.body.style.overflow=bodyOverflow;
    $('supportInbox')?.removeAttribute('inert');
    if(!fromHistory&&!returningToQueue){
      if(history.state?.supportTicketModal){
        if(returnBell){
          const version=epoch,revision=detailRevision,frame=window.requestAnimationFrame||function(callback){setTimeout(callback,0)};
          window.addEventListener('popstate',()=>frame(()=>frame(()=>{
            // Mobile navigation reparents the top bar. Retry only when that move lost focus.
            if(version!==epoch||revision!==detailRevision||modalOpen||document.activeElement!==document.body||!returnBell.isConnected||!returnBell.getClientRects().length)return;
            returnBell.focus({preventScroll:true});
          })),{once:true});
        }
        returningToQueue=true;
        history.back();
      }else writeTicketRoute('','',true);
    }
    const fallback=[...document.querySelectorAll('[data-support-id]')].find(node=>node.dataset.supportId===closedId);
    if(returnFocus?.isConnected&&returnFocus!==document.body){
      const target=returnFocus.closest?.('.app-user-menu[hidden]')?document.querySelector('.app-avatar-button'):returnFocus;
      target?.focus();
    }else fallback?.focus();
    returnFocus=null;
  }
  function trapTicketFocus(event){
    if(!modalOpen)return;
    if(document.querySelector('#dealModal.show,#nativeDealModal.show,#nativeTaskModal.show,#nativeContactModal.show,#nativeEntityCard:is([data-type="deal"],[data-type="contact"]).show'))return;
    if(event.key==='Escape'){
      if(event.defaultPrevented)return;
      event.preventDefault();
      if(detailData?.activeTab==='dialog')selectCaseTab('overview',{focus:true});
      else if($('supportDescription')?.readOnly===false&&$('supportCaseActivity')?.contains(document.activeElement))
        $('supportCloseDescription').click();
      else closeTicketModal();
      return;
    }
    if(event.key!=='Tab')return;
    const container=$('supportDetailContent'),nodes=[...container.querySelectorAll('button,a[href],input,select,textarea,summary,[tabindex]')].filter(node=>{
      if(node.tabIndex<0||node.matches(':disabled')||node.closest('[hidden],[inert]'))return false;
      // A closed details keeps only its first summary (and that summary's controls) in the tab order.
      for(let parent=node.parentElement;parent&&parent!==container;parent=parent.parentElement){
        if(parent.tagName==='DETAILS'&&!parent.open&&![...parent.children].find(child=>child.tagName==='SUMMARY')?.contains(node))return false;
      }
      return node.checkVisibility?.({visibilityProperty:true})!==false;
    });
    if(!nodes.length){event.preventDefault();container.focus();return;}
    const first=nodes[0],last=nodes[nodes.length-1];
    if(!container.contains(document.activeElement)){
      event.preventDefault();
      (event.shiftKey?last:first).focus();
      return;
    }
    if(event.shiftKey&&(document.activeElement===first||document.activeElement===container)){event.preventDefault();last.focus();}
    else if(!event.shiftKey&&(document.activeElement===last||document.activeElement===container)){event.preventDefault();first.focus();}
  }
  const openCaseRetryText=()=>({ru:'Повторить',az:'Yenidən cəhd et',en:'Retry'}[i18n.language]||'Retry');
  function renderOpeningCard(preview,error='',retry=null){
    const host=$('supportDetailContent'),status=preview?caseDisplayStatus(preview):'';
    host.innerHTML=`<div id="supportCaseBody"><header class="support-card-header"><div class="support-heading">
      <h2>${preview?esc(workspaceText('case')+' #'+preview.id.slice(0,8).toUpperCase()):esc(workspaceText('case'))}</h2>
      <button type="button" class="outline" id="supportClose">${esc(t('close'))}</button>
    </div></header><section class="support-opening" id="supportOpening" aria-busy="${!error}">
      ${preview?`<span class="support-status" data-status="${status}">${esc(caseQueueLabel(preview,status))}</span>`: ''}
      <p id="supportDetailNotice" role="${error?'alert':'status'}" tabindex="-1">${esc(error||t('loading'))}</p>
      ${retry?`<button type="button" class="outline" id="supportRetry">${esc(openCaseRetryText())}</button>`:''}
    </section></div>`;
    $('supportClose').onclick=()=>closeTicketModal();
    if(retry)$('supportRetry').onclick=retry;
  }
  async function open(id,{focus='',pushRoute=false,notificationId=''}={}){
    if(!allowed())return false;
    if(selected)saveDraft(selected);
    disposeDetail();
    const request=new AbortController(),revision=++detailRevision,version=epoch;
    detailRequest=request;
    const switching=modalOpen;
    selected=id;
    const preview=rows.find(ticket=>ticket.id===id);
    renderOpeningCard(preview);
    showTicketModal();
    if(pushRoute){
      if(returningToQueue)pendingQueueRoute={id,focus};
      else writeTicketRoute(id,focus,switching);
      directTicketKey=epoch+':'+id+':'+focus;
    }
    const current=()=>version===epoch&&revision===detailRevision&&selected===id&&modalOpen&&!request.signal.aborted;
    const query=caseActivityQuery('defer_case_activity');
    if(focus)query.set('message_id',focus);
    if(notificationId)query.set('notification_id',notificationId);
    try{
      const result=await api('/'+encodeURIComponent(id)+'?'+query,'GET',undefined,request.signal);
      if(!current())return false;
      if(String(result.ticket?.id).toLowerCase()!==String(id).toLowerCase())throw new Error(t('error'));
      if(notificationId&&!validNotificationContext(result.notification_context,id,notificationId))throw new Error('notification_context_invalid');
      if(Array.isArray(result.members)){members=result.members;filterOptions();}
      renderDetail(result,notificationId||result.focus_message?'history':undefined);
      if(detailData.ticket.support_update_allowed)restoreDraft(id);
      if(result.focus_message)renderFocusedAttachment(result);
      else if(notificationId){
        detailData.notificationContext=result.notification_context;
        renderNotificationContext(result.notification_context).focus({preventScroll:true});
      }else{
        const state=detailData;
        afterCasePaint(()=>{
          if(activeTicket(state)&&document.activeElement===document.body)$('supportClose')?.focus({preventScroll:true});
        });
      }
      return true;
    }catch(error){
      if(!current())return false;
      disposeDetail();
      const reason=notificationId?caseNotificationError(error):error.message||t('error');
      const retry=()=>notificationId?openCaseNotification({ticketId:id,notificationId}):open(id,{focus});
      renderOpeningCard([401,403,404].includes(error.status)?null:preview,reason,retry);
      const message=$('supportDetailNotice');
      message.focus({preventScroll:true});
      if(notificationId){
        const details=document.createElement('details'),label=document.createElement('summary'),code=document.createElement('p');
        label.textContent=caseNotificationText('technical');code.textContent=error.message;details.append(label,code);message.after(details);
      }
      return false;
    }finally{
      if(detailRequest===request)detailRequest=null;
    }
  }
  async function showSavedConsultationReply(state,replyId){
    const query=new URLSearchParams({case_id:state.ticket.id});
    const consultationApi=(path,method,data)=>apiAt(endpoint.replace(/support-tickets$/,'dialog-consultations'),path,method,data);
    const data=await consultationApi('/replies?'+query);
    const reply=(data.replies||[]).find(item=>item.id===replyId);
    if(!reply||!activeTicket(state)||state.activeTab!=='overview')return false;
    const article=document.createElement('article');article.className='support-message';article.tabIndex=-1;
    article.dataset.consultationReply=replyId;
    const author=document.createElement('strong'),message=document.createElement('p');
    const presentation=window.tenantConsultationPresentation;
    author.textContent=reply.author||tabText('history');message.textContent=presentation?.body(reply)??reply.body??'';
    article.append(author,message);
    const original=presentation?.original?.(reply);if(original)article.append(original);
    const control=state.ticket.support_update_allowed&&window.tenantCaseConsultations?.replyHandledControl?.(reply,consultationApi,{
      current:()=>activeTicket(state)&&state.activeTab==='overview',failed:error=>notice(error.message||t('error'))
    });
    if(control)article.append(control);
    state.consultationReplyArticles||=new Map();state.consultationReplyArticles.set(replyId,article);
    const host=$('supportCaseFocusedAttachment');if(!host)return false;
    host.replaceChildren(article);article.focus();article.scrollIntoView?.({block:'center'});return true;
  }
  async function openNotification({ticketId,replyId}={}){
    if(!member||!allowed()||typeof ticketId!=='string'||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(ticketId)||typeof replyId!=='string'||!replyId||replyId.length>200)return false;
    ticketId=ticketId.toLowerCase();const version=epoch,owner=identity(member);install();if(!$('supportDetailContent'))return false;
    directTicketKey=epoch+':'+ticketId+':';writeTicketRoute(ticketId,'',new URLSearchParams(location.search).get('support_ticket_id')===ticketId);
    window.tenantAppNavigate?.('support',false);
    if(version!==epoch||owner!==identity(member)||!allowed()||!await open(ticketId))return false;
    selectCaseTab('overview',{persist:false});
    const replyUrl=new URL(location.href);replyUrl.searchParams.set('consultation_reply_id',replyId);history.replaceState(history.state,'',replyUrl.pathname+replyUrl.search+replyUrl.hash);
    const revision=detailRevision;
    const current=()=>version===epoch&&owner===identity(member)&&revision===detailRevision&&modalOpen&&selected===ticketId&&detailData?.activeTab==='overview'&&allowed();
    try{
      const shown=await showSavedConsultationReply(detailData,replyId);if(!current())return false;if(shown)return true;
      if(!$('supportDetailNotice')?.textContent)notice(({ru:'Ответ недоступен в этом обращении.',az:'Cavab bu müraciətdə əlçatan deyil.',en:'The reply is unavailable in this case.'}[i18n.language]||'The reply is unavailable in this case.'));
    }catch(error){if(current())notice(error.message||t('error'));}return false;
  }
  async function openCaseNotification({ticketId,notificationId}={}){
    if(!member||!allowed()||typeof ticketId!=='string'||!notificationUuid(ticketId)||typeof notificationId!=='string'||!notificationUuid(notificationId))return false;
    ticketId=ticketId.toLowerCase();notificationId=notificationId.toLowerCase();const version=epoch,owner=identity(member);install();if(!$('supportDetailContent'))return false;
    directTicketKey=epoch+':'+ticketId+':notification:'+notificationId;writeTicketRoute(ticketId,'',new URLSearchParams(location.search).get('support_ticket_id')===ticketId&&new URLSearchParams(location.search).get('notification_id')===notificationId,notificationId);
    window.tenantAppNavigate?.('support',false);if(version!==epoch||owner!==identity(member)||!allowed())return false;
    if(!await open(ticketId,{notificationId}))return false;
    const revision=detailRevision,context=detailData?.notificationContext,card=$('supportNotificationContext');
    const current=()=>version===epoch&&owner===identity(member)&&revision===detailRevision&&modalOpen&&selected===ticketId&&allowed()&&$('view-support')?.classList.contains('active')&&new URLSearchParams(location.search).get('support_ticket_id')===ticketId&&new URLSearchParams(location.search).get('notification_id')===notificationId&&card?.isConnected&&card.dataset.notificationId===notificationId&&!$('supportDetail').hidden;
    if(!returnFocus?.isConnected||returnFocus===document.body||returnFocus?.closest?.('#dialogConsultationMenu'))returnFocus=$('dialogConsultationBell')||returnFocus;
    await new Promise(resolve=>(window.requestAnimationFrame||function(callback){setTimeout(callback,0)})(resolve));if(!current())return false;
    card.focus({preventScroll:true});card.scrollIntoView?.({block:'center'});if(!current()||document.activeElement!==card)return false;
    return Object.freeze({notification_id:context.notification_id,case_id:context.case_id,event_key:context.event_key});
  }
  const customerCaseDrafts=new Map();
  const customerCaseWords=()=>({
    ru:{title:'Создать обращение',customer:'Клиент',company:'Компания',choose:'Выберите компанию',noCompany:'Сначала привяжите компанию в карточке клиента.',required:'Заполните обязательные поля.',subject:'Заголовок обращения',description:'Описание обращения',request:'Что требуется сотруднику',priority:'Приоритет',normal:'Обычный',high:'Высокий',urgent:'Срочный',close:'Закрыть',retry:'Проверить сохранение',uncertain:'Сохранение не подтверждено. Проверьте тот же запрос.',openCustomer:'Открыть карточку клиента'},
    az:{title:'Müraciət yarat',customer:'Müştəri',company:'Şirkət',choose:'Şirkəti seçin',noCompany:'Əvvəlcə müştəri kartında şirkəti əlaqələndirin.',required:'Məcburi sahələri doldurun.',subject:'Müraciətin başlığı',description:'Müraciətin təsviri',request:'Əməkdaşdan nə tələb olunur',priority:'Prioritet',normal:'Adi',high:'Yüksək',urgent:'Təcili',close:'Bağla',retry:'Saxlanmanı yoxla',uncertain:'Saxlanma təsdiqlənmədi. Eyni sorğunu yoxlayın.',openCustomer:'Müştəri kartını aç'},
    en:{title:'Create case',customer:'Customer',company:'Company',choose:'Choose a company',noCompany:'Link a company in the customer card first.',required:'Complete the required fields.',subject:'Case title',description:'Case description',request:'What the employee needs to do',priority:'Priority',normal:'Normal',high:'High',urgent:'Urgent',close:'Close',retry:'Check save',uncertain:'The save is unconfirmed. Check the same request.',openCustomer:'Open customer card'}
  }[i18n.language]||{});
  const canCreateCustomer=()=>!supportAuthPending&&member?.active===true&&
    (accessCapabilities.actions?.support?.create??accessCapabilities.support?.create??(member.role==='owner'||member.permissions?.includes('support')))===true;
  function openCustomerComposer(customer,guard,onSaved){
    if(!canCreateCustomer()||!guard()||!notificationUuid(customer?.id)||$('contactCaseComposer'))return false;
    const user=member,version=epoch,scope=identity(user),valid=()=>version===epoch&&scope===identity(member)&&guard()&&canCreateCustomer();
    const contactId=customer.id.toLowerCase(),key='customer-case:'+scope+':'+contactId,opener=document.activeElement,w=customerCaseWords();
    const related=new Map((Array.isArray(customer.companies)?customer.companies:[]).filter(row=>notificationUuid(row?.id))
      .map(row=>[row.id.toLowerCase(),String(row.name||w.company)]));
    if(notificationUuid(customer.company_id)&&!related.has(customer.company_id.toLowerCase()))
      related.set(customer.company_id.toLowerCase(),String(customer.company_name||w.company));
    let pending=null;
    try{
      const saved=JSON.parse(sessionStorage.getItem(key)||'null');
      if(saved&&notificationUuid(saved.request_id)&&saved.from_customer?.id===contactId&&notificationUuid(saved.from_customer?.company_id)&&
         ['title','description','employee_request'].every(field=>typeof saved[field]==='string')&&['normal','high','urgent'].includes(saved.priority))pending=saved;
    }catch{}
    const modal=document.createElement('dialog');modal.id='contactCaseComposer';
    modal.setAttribute('aria-labelledby','contactCaseComposerTitle');
    modal.style.cssText='box-sizing:border-box;width:min(600px,calc(100vw - 24px));max-width:100%;max-height:calc(100dvh - 24px);padding:20px;border:1px solid var(--line);border-radius:14px;background:var(--card);color:var(--ink);overflow:auto';
    const title=document.createElement('h2');title.id='contactCaseComposerTitle';title.textContent=w.title;
    const context=document.createElement('p');context.textContent=w.customer+': '+customer.display_name;
    const form=document.createElement('form');form.className='crm-modal-form';
    const fields={};
    function field(name,node,caption){
      const label=document.createElement('label');label.style.cssText='display:grid;gap:5px;margin-block:8px;min-width:0';
      label.textContent=caption;node.name=name;node.style.cssText='box-sizing:border-box;width:100%;min-width:0';
      label.append(node);form.append(label);fields[name]=node;return node;
    }
    const company=field('company',document.createElement('select'),w.company);company.required=true;
    company.append(new Option(w.choose,''));
    for(const [id,name] of related)company.append(new Option(name,id));
    const subject=field('title',document.createElement('input'),w.subject);subject.required=true;subject.maxLength=160;
    const description=field('description',document.createElement('textarea'),w.description);description.required=true;description.maxLength=1000;description.rows=3;
    const request=field('employee_request',document.createElement('textarea'),w.request);request.required=true;request.maxLength=1000;request.rows=2;
    const priority=field('priority',document.createElement('select'),w.priority);
    for(const value of ['normal','high','urgent'])priority.append(new Option(w[value],value));
    const status=document.createElement('p');status.setAttribute('role','status');
    const actions=document.createElement('div'),submit=document.createElement('button'),close=document.createElement('button');
    actions.className='crm-modal-actions';submit.type='submit';submit.className='primary';close.type='button';close.className='outline';close.textContent=w.close;
    actions.append(submit,close);form.append(status,actions);modal.append(title,context,form);document.body.append(modal);
    let posting=false;
    const input=()=>({company:company.value,title:subject.value,description:description.value,employee_request:request.value,priority:priority.value});
    const restore=pending?{...pending,company:pending.from_customer.company_id}:customerCaseDrafts.get(key);
    if(restore)for(const [field,node] of Object.entries(fields))node.value=restore[field]||node.value;
    function paint(){
      for(const node of Object.values(fields))node.disabled=!!pending;
      submit.textContent=pending?w.retry:w.title;
      submit.disabled=posting||(!pending&&!related.size);close.disabled=posting;
      if(pending)status.textContent=w.uncertain;
      else if(!related.size)status.textContent=w.noCompany;
    }
    const scopeEvents=['tenant-profile','tenant-auth-pending','tenant-auth-invalid','tenant-view'];
    const scopeChanged=()=>queueMicrotask(()=>{if(!valid())dispose(false);});
    function dispose(remember){
      if(remember&&valid()&&!pending)customerCaseDrafts.set(key,input());
      for(const type of scopeEvents)document.removeEventListener(type,scopeChanged);
      modal.close();modal.remove();
      if(valid()&&opener?.isConnected)opener.focus();
    }
    for(const type of scopeEvents)document.addEventListener(type,scopeChanged);
    close.onclick=()=>dispose(true);modal.oncancel=event=>{event.preventDefault();if(!posting)dispose(true);};
    modal.onkeydown=event=>event.stopPropagation();
    form.onsubmit=async event=>{
      event.preventDefault();if(posting||!valid())return;
      if(!pending){
        if(!related.has(company.value))return;
        const contents=input();
        if(!['title','description','employee_request'].every(field=>contents[field].trim())){
          status.textContent=w.required;return;
        }
        const command={from_customer:{id:contactId,company_id:company.value},request_id:crypto.randomUUID(),
          title:contents.title.trim(),description:contents.description.trim(),employee_request:contents.employee_request.trim(),priority:contents.priority};
        try{sessionStorage.setItem(key,JSON.stringify(command));}catch{status.textContent=t('error');return;}
        pending=command;
      }
      const command=pending;
      posting=true;paint();status.textContent=t('loading');
      try{
        const {unknown,...payload}=command;
        const result=await api('','POST',payload,window.AbortSignal?.timeout?.(20000));
        const receipt=result?.create_receipt,ticket=result?.ticket,companyId=command.from_customer.company_id;
        if(receipt?.request_id!==command.request_id||receipt.tenant_id!==String(user.tenant_id)||receipt.actor_id!==String(user.telegram_id)||
           receipt.customer_contact_id!==contactId||receipt.customer_company_id!==companyId||typeof result.readable!=='boolean'||
           result.readable&&(!notificationUuid(ticket?.id)||ticket.customer_contact_id!==contactId||ticket.customer_company_id!==companyId))throw Error(w.uncertain);
        sessionStorage.removeItem(key);customerCaseDrafts.delete(key);
        if(!valid())return;
        dispose(false);onSaved?.(result.readable?ticket:{});document.dispatchEvent(new CustomEvent('tenant-support-changed'));
      }catch(error){
        if(!valid())return;
        if([400,403,404,413,415,422].includes(error.status)&&!command.unknown){
          sessionStorage.removeItem(key);pending=null;status.textContent=error.message||t('error');
        }else{
          command.unknown=true;try{sessionStorage.setItem(key,JSON.stringify(command));}catch{}
        }
      }finally{
        posting=false;if(valid()&&modal.isConnected)paint();
      }
    };
    paint();modal.showModal();(pending?submit:company).focus();
    return true;
  }
  window.tenantSupportInbox={openNotification,openCaseNotification,mountDealComposer,canCreateCustomer,openCustomerComposer,openLinked:async id=>{
    if(!allowed()||!notificationUuid(id))return false;
    window.tenantAppNavigate?.('support',false);install();
    return open(id,{pushRoute:true});
  }};
  function openDirectTicket(){
    if(!member||!allowed())return;
    const query=new URLSearchParams(location.search),id=(query.get('support_ticket_id')||'').toLowerCase(),focus=query.get('support_ticket_message_id')||'',notificationId=(query.get('notification_id')||'').toLowerCase();
    if(query.get('view')!=='support'||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id))return;
    if(focus&&!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(focus))return;
    const key=notificationId?epoch+':'+id+':notification:'+notificationId:epoch+':'+id+':'+focus;if(directTicketKey===key)return;if(notificationId&&!notificationUuid(notificationId)){directTicketKey=key;install();notice(caseNotificationText('unavailable'));return;}
    install();if(!$('supportDetail'))return;
    directTicketKey=key;void open(id,{focus,notificationId});
  }
  async function mutate(id,data,save=false){
    if(!detailData||selected!==id||detailData.saving||!detailData.ticket.support_update_allowed)return;
    const state=detailData;state.saving=true;notice('');
    const controls=['supportSave','supportSaveReview','supportTake','supportResolve','supportPriority'].map($);
    controls.forEach(button=>button.disabled=true);
    try{
      const result=await api('/'+encodeURIComponent(id),'PATCH',data);
      if(!activeTicket(state))return;
      if(result.readable===false){closeTicketModal();await load();return;}
      if(!result.ticket||result.ticket.id!==state.ticket.id)throw Error(t('error'));
      const assignee=$('supportEditAssignee');
      const syncAssignee=data.action==='take'||'assigned_to' in data||assignee.value===String(state.ticket.assigned_to??'');
      Object.assign(state.ticket,result.ticket);
      if(typeof result.capabilities?.update==='boolean')state.ticket.support_update_allowed=result.capabilities.update;
       if(syncAssignee)assignee.innerHTML=assigneeOptions(state.ticket.assigned_to,state.ticket.assignee_name);
      renderCaseStatus(state.ticket);
      if(save||!state.ticket.support_update_allowed)setDescriptionEditing(state,false);
      if(save){updateOriginalDescription(state.ticket);saveDraft(id);}
      void refreshCaseActivity(state,{restart:true});
      void loadCaseTasks(state);
      markQueueChanged();
    }catch(error){
      if(activeTicket(state)){
        $('supportPriority').value=state.ticket.priority||'normal';
        notice(error.message||t('error'));
      }
    }finally{
      if(activeTicket(state)){
        state.saving=false;
        controls.forEach(button=>button.disabled=!state.ticket.support_update_allowed);
      }
    }
  }
  async function removeTicket(id,button){
    if(selected!==id||button.disabled||!window.confirm(deleteCopy('confirm')))return;
    const state=detailData,version=epoch;
    const current=()=>state===detailData&&version===epoch&&selected===id;
    button.disabled=true;
    try{
      await api('/'+encodeURIComponent(id),'DELETE',{});
      if(!current()){if(version===epoch)void load();return;}
      closeTicketModal();
      drafts.delete(id);
      caseTabs.delete(identity(member)+':'+id);
      rows=rows.filter(ticket=>ticket.id!==id);
      $('supportRows')?.querySelector(`[data-support-id="${id}"]`)?.closest('.support-row')?.remove();
      await load();
      if(version===epoch&&!modalOpen)notice(deleteCopy('done'));
    }catch(error){if(current()){notice(error.message);button.disabled=false;}}
  }
  function mountDealComposer(view,ref,guard,{offline=false}={}){
    // Deal-origin cases are CRM records, not operator replies. Dialog rights
    // and matching customer phone numbers cannot substitute for authorization.
    const user=member,scope=identity(user),version=epoch;
    const permittedCreate=()=>!supportAuthPending&&!!member&&member.active!==false&&
      (accessCapabilities.actions?.support?.create??(member.role==='owner'||member.permissions?.includes('support')))===true;
    const valid=()=>version===epoch&&identity(member)===scope&&guard()&&view.feedComposer.form.isConnected;
    if(!user||!view?.feedComposer||!['kommo','native'].includes(ref.source))return;
    const copy=({
      ru:['Обращение','Описание обращения','Проверить сохранение','Обращение создано','Результат не подтверждён. Можно повторно проверить тот же запрос.'],
      az:['Müraciət','Müraciətin təsviri','Yaddaşı yoxla','Müraciət yaradıldı','Nəticə təsdiqlənmədi. Eyni sorğunu yenidən yoxlaya bilərsiniz.'],
      en:['Case','Case description','Check save','Case created','The save is unconfirmed. You can check the same request again.']
    })[i18n.language]||['Case','Case description','Check save','Case created','The save is unconfirmed.'];
    const key='deal-case:'+scope+':'+ref.source+':'+ref.id+(offline?':offline':'');
    let pending=null;
    try{const saved=JSON.parse(sessionStorage.getItem(key));if(notificationUuid(saved?.id)&&typeof saved?.text==='string'&&saved.text.length<=1000)pending=saved;}catch{}
    const inserted=new Set(),scopeMatches=proof=>proof?.tenant_id===String(user.tenant_id)&&
      proof?.actor_id===String(user.telegram_id)&&proof?.deal_source===ref.source&&proof?.deal_id===ref.id;
    const words=({
      ru:{open:'Открыть обращение',creator:'Создал',unknown:'Не указан',remove:'Удалить обращение',confirm:'Удалить это обращение из CRM? Сделка останется.'},
      az:{open:'Müraciəti aç',creator:'Yaradan',unknown:'Göstərilməyib',remove:'Müraciəti sil',confirm:'Bu müraciət CRM-dən silinsin? Sövdələşmə saxlanacaq.'},
      en:{open:'Open case',creator:'Created by',unknown:'Not available',remove:'Delete case',confirm:'Delete this case from the CRM? The lead will be kept.'}
    })[i18n.language]||{open:'Open case',creator:'Created by',unknown:'Not available',remove:'Delete case',confirm:'Delete this case from the CRM? The deal will be kept.'};
    const paint=ticket=>{
      if(!valid()||!notificationUuid(ticket?.id)||inserted.has(ticket.id))return;
      const row=document.createElement('article'),header=document.createElement('header'),label=document.createElement('a');
      const meta=document.createElement('small'),description=document.createElement('p'),status=document.createElement('span');
      row.className='kommo-related-card deal-feed-case';row.dataset.dealCaseId=ticket.id;
      label.textContent=ticket.title||words.open;label.title=words.open;
      label.href='/app?'+new URLSearchParams({view:'support',support_ticket_id:ticket.id});
      const eventLabel=({ru:'Обращение создано',az:'Müraciət yaradıldı',en:'Case created'})[i18n.language]||'Case created';
      meta.textContent=[eventLabel,ticket.creator_name||words.unknown,ticket.created_at?i18n.date(ticket.created_at):''].filter(Boolean).join(' · ');
      header.append(meta);
      description.textContent=ticket.description||'—';
      status.setAttribute('role','status');status.className='deal-feed-case-status';
      if(ticket.can_delete===true&&member.role==='owner'){
        const menu=document.createElement('details'),trigger=document.createElement('summary'),remove=document.createElement('button');
        menu.className='deal-feed-case-menu';trigger.textContent='⋯';trigger.setAttribute('aria-label',words.remove);
        remove.type='button';remove.className='outline';remove.textContent=words.remove;
        remove.onclick=async()=>{
          if(!valid()||!row.isConnected||remove.disabled||!window.confirm(words.confirm))return;
          remove.disabled=true;status.textContent='';
          try{
            const result=await api('/'+encodeURIComponent(ticket.id),'DELETE',{});
            if(!valid()||!row.isConnected)return;
            if(result?.deleted!==true||result.id!==ticket.id)throw Error(t('error'));
            inserted.delete(ticket.id);row.replaceChildren(document.createTextNode(deleteCopy('done')));
            row.className='deal-feed-system';row.removeAttribute('data-deal-case-id');
          }catch(error){if(valid()&&row.isConnected)status.textContent=error.message||t('error');}
          finally{if(valid()&&row.isConnected)remove.disabled=false;}
        };
        menu.append(trigger,remove);header.append(menu);
      }
      row.append(header,label,description,status);inserted.add(ticket.id);
      view.entry(row,ticket.created_at);
    };
    const mountCreate=(revision='')=>view.feedComposer.register('case',{
      title:copy[0],hint:copy[1],canSubmit:()=>!!pending,pendingText:()=>pending?.text,
      label:()=>pending?copy[2]:null,
      async submit(value){
        if(!valid()||!permittedCreate())throw Error(t('noAccess'));
        // Keep uncertain requests bound to the generation that was visible when submitted.
        if(offline&&pending&&pending.offline_revision!==revision)throw Error(copy[4]);
        if(!pending){pending={id:crypto.randomUUID(),text:value,...(offline?{offline_revision:revision}:{})};sessionStorage.setItem(key,JSON.stringify(pending));}
        const command=pending;
        try{
          const result=await api('','POST',{from_deal:ref,description:command.text,request_id:command.id,...(offline?{offline_revision:revision}:{})});
          const receipt=result?.create_receipt;
          if(receipt?.request_id!==command.id||!scopeMatches(receipt)||typeof result.readable!=='boolean'||
             result.readable&&!notificationUuid(result.ticket?.id))throw Error(copy[4]);
          sessionStorage.removeItem(key);pending=null;
          if(!valid())return;
          if(result.readable)paint(result.ticket);
          return {clear:true,message:copy[3]};
        }catch(error){
          if([400,403,404,422].includes(error.status)&&!pending?.unknown){sessionStorage.removeItem(key);pending=null;throw error;}
          command.unknown=true;try{sessionStorage.setItem(key,JSON.stringify(command));}catch{}
          throw Error(error.status===409?error.message:copy[4]);
        }
      }
    });
    if(permittedCreate()){
      if(offline){
        const params=scopedParams();params.set('deal_case_create','1');params.set('deal_source',ref.source);params.set('deal_id',ref.id);
        void api('?'+params).then(result=>{
          if(valid()&&permittedCreate()&&scopeMatches(result?.deal_scope)&&(/^[a-f0-9]{64}$/).test(result.offline_revision||''))mountCreate(result.offline_revision);
        }).catch(()=>{});
      }else mountCreate();
    }
    if(allowed()){
      const params=scopedParams();params.set('deal_cases','1');params.set('deal_source',ref.source);params.set('deal_id',ref.id);
      if(offline)params.set('offline','1');
      void api('?'+params).then(data=>{if(valid()&&scopeMatches(data?.deal_scope)&&Array.isArray(data.tickets))data.tickets.forEach(paint);}).catch(()=>{});
    }
  }
  function clearSupport(){customerCaseDrafts.clear();epoch++;supportPreferenceLoaded=false;supportPreferenceFlight=null;supportPreferenceSave=Promise.resolve();listRevision++;detailRevision++;listSnapshot=null;listFlight=null;listDirty=false;lastListMarkup='';directTicketKey='';pendingQueueRoute=null;selected=null;disposeDetail();drafts.clear();caseTabs.clear();rows=[];members=[];channels=[];nextOffset=null;
    if($('supportRows')){
      $('supportRows').replaceChildren();$('supportCount').textContent='';$('supportMore').hidden=true;
      activeAttentionCount=0;$('supportStatus').value='unresolved';$('supportSearch').value='';
      $('supportAssignee').value='';$('supportChannel').value='';filterOptions();updateAttentionButton();renderSlaSettings(null);
    }
    if($('supportDetail')){$('supportDetail').hidden=true;$('supportDetailContent')?.replaceChildren();if(modalOpen)document.body.style.overflow=bodyOverflow;modalOpen=false;$('supportInbox')?.removeAttribute('inert');returnFocus=null;}badge(0);unassignedBadge(0);notice('');
  }
  function curtain(on){
    supportAuthPending=on;
    for(const node of [$('view-support'),$('supportDetail')].filter(Boolean)){node.style.visibility=on?'hidden':'';node.toggleAttribute('inert',on);}
  }
  function profileChanged(data){
    const next=supportScope(data),changed=next!==lastSupportScope;
    accessCapabilities=data?.capabilities||{};member=data?.member||null;
    if(changed||member?.active===false)clearSupport();
    lastSupportScope=next;curtain(false);
    if(allowed()){void load(false,{visit:!changed});if(visible()||changed)openDirectTicket();}
  }
  const syncSupportViewport=()=>{const host=$('supportDetail');if(!host)return;host.style.setProperty('--support-visual-top',(window.visualViewport?.offsetTop||0)+'px');host.style.setProperty('--support-visual-height',(window.visualViewport?.height||window.innerHeight)+'px');syncCasePanels();};window.addEventListener('resize',syncSupportViewport);window.visualViewport?.addEventListener('resize',syncSupportViewport);window.visualViewport?.addEventListener('scroll',syncSupportViewport);
  document.addEventListener('keydown',trapTicketFocus);
  window.addEventListener('popstate',()=>{
    if(returningToQueue){
      returningToQueue=false;
      const route=pendingQueueRoute;
      pendingQueueRoute=null;
      if(modalOpen&&route?.id===selected){
        writeTicketRoute(route.id,route.focus,history.state?.supportTicketModal===true);
        return;
      }
    }
    const query=new URLSearchParams(location.search),id=query.get('support_ticket_id');
    if(id===selected&&modalOpen&&document.querySelector('.operator-photo-viewer'))return;
    if(id&&query.get('view')==='support'){directTicketKey='';openDirectTicket();}
    else if(modalOpen)closeTicketModal(true);
  });
  document.addEventListener('tenant-auth-pending',()=>{
    companyAuthPending=true;if(detailData)detailData.companyRecoveredAfterAuth=false;listDirty=true;listRevision++;listFlight=null;curtain(true);unassignedBadge(0);
  });
  document.addEventListener('tenant-auth-invalid',()=>{companyAuthPending=true;lastSupportScope='';member=null;accessCapabilities={};clearSupport();curtain(true);});
  document.addEventListener('tenant-profile',event=>{
    profileChanged(event.detail);
    if(companyAuthPending&&detailData&&desktopCase()&&detailData.activeTab==='dialog')detailData.companyRecoveredAfterAuth=true;
    companyAuthPending=false;
    syncCasePanels();
    mountCaseCompany(detailData);
  });
  document.addEventListener('tenant-view',event=>{if(event.detail.view==='support'){void load(false,{visit:true});openDirectTicket();}else if(modalOpen){closeTicketModal(true);if(new URLSearchParams(location.search).has('support_ticket_id'))writeTicketRoute('','',true);}});
  function markQueueChanged({refreshOwner=false}={}){
    listDirty=true;listRevision++;listFlight=null;
    if(visible()||(refreshOwner&&member?.role==='owner'))void load();
  }
  document.addEventListener('tenant-support-changed',()=>markQueueChanged({refreshOwner:true}));
  document.addEventListener('tenant-dialog-state',event=>{
    markQueueChanged();
    const ticket=detailData?.ticket,route=event.detail?.route;
    // Only a committed change to this case's exact linked conversation can
    // affect the card's authority. An unrelated dialogue must not remount it.
    if(ticket&&route&&String(ticket.lead_id)===String(route.lead_id)&&
       ticket.channel_id===route.channel_id&&ticket.conversation_id===route.conversation_id&&
       detailData.activeTab!=='dialog')void open(ticket.id);
  });
  document.addEventListener('tenant-operator-error',event=>notice(event.detail.message));
  document.addEventListener('tenant-language',()=>{if(!$('supportInbox'))return;const status=$('supportStatus').value,assignee=$('supportAssignee').value,channel=$('supportChannel').value,search=$('supportSearch').value,id=selected,opener=returnFocus;saveDraft(id);disposeDetail();modalOpen=false;document.body.style.overflow=bodyOverflow;$('supportInbox')?.removeAttribute('inert');$('supportDetail')?.remove();$('supportInbox').remove();install();$('supportStatus').value=status;$('supportAssignee').value=assignee;$('supportChannel').value=channel;$('supportSearch').value=search;load();if(id){const notificationId=new URLSearchParams(location.search).get('notification_id')?.toLowerCase();open(id,{notificationId});}if(opener?.isConnected)returnFocus=opener;});
  if(window.tenantProfileSnapshot)profileChanged(window.tenantProfileSnapshot);else fetch(window.TENANT_AI_AGENTS_CONFIG?.profileUrl||'/api/platform/me',{credentials:'same-origin',cache:'no-store'}).then(r=>r.ok?r.json():null).then(data=>{if(!member&&data?.member)profileChanged(data);}).catch(()=>{});
})();
