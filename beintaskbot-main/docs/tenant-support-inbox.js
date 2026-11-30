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
      #supportResolveWarning{background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:12px;padding:20px;max-width:min(400px,90vw)}
      #supportResolveWarning::backdrop{background:#0008}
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
      #supportDetail .support-card-columns{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,30%) minmax(0,calc(70% - var(--support-company-width,20%))) minmax(0,var(--support-company-width,20%));gap:0;padding:12px;background:var(--app-surface,var(--paper))}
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
      #supportDetail .support-activity p,#supportDetail .developer-chat-outgoing p{white-space:pre-wrap;overflow-wrap:anywhere}
      #supportDetail .support-developer-form{display:grid;gap:8px;margin:0 0 12px}
      #supportDetail textarea.support-case-text{display:block;width:100%;min-height:88px;box-sizing:border-box;font:inherit;resize:vertical}
      #supportDetail textarea.support-case-text[readonly]{resize:none}
      #supportDetail .support-developer-actions{display:flex;flex-wrap:wrap;align-items:start;gap:8px;justify-content:space-between}
      #supportDetail .support-developer-actions #supportDeveloperSend{margin-inline-start:auto}
      #supportDetail #supportCaseActivity [data-user-content]{overflow-wrap:anywhere}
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
      #supportDetail #supportPanel-developer{padding:12px 16px;gap:8px;overflow:auto}
      #supportDeveloperHistory{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;background:var(--app-raised,var(--paper));border-radius:10px;padding:8px}
      #supportDeveloperPastHistory{flex:none;max-height:35%;overflow:auto;overscroll-behavior:contain;background:var(--app-raised,var(--paper));border-radius:10px}
      #supportDeveloperPastHistory:empty{display:none}
      #supportDeveloperPastHistory details{border-bottom:1px solid var(--line);padding:8px}
      #supportDeveloperPastHistory summary{cursor:pointer}
      #supportDeveloperRoute{display:grid;gap:8px;grid-template-columns:repeat(auto-fit,minmax(min(180px,100%),1fr))}
      #supportDeveloperComposer{flex:none;max-height:55%;overflow:auto}
      #supportDeveloperComposer.operator-composer{position:relative;overflow:visible;margin:0;padding:10px 12px}
      #supportDeveloperComposer.operator-composer textarea.support-case-text{padding:7px;min-height:54px;border:0;background:transparent}
      #supportDeveloperComposer .support-developer-actions{position:relative}
      #supportDeveloperChatRoute{margin:0;color:var(--brand);font-size:13px;overflow-wrap:anywhere}
      #supportDeveloperEnd[hidden],#supportDeveloperChatRoute[hidden],#supportDeveloperAI[hidden],#supportDeveloperEmoji[hidden]{display:none!important}
      #supportDeveloperReply[hidden]{display:none}
      #supportDeveloperReply{display:flex;gap:8px;align-items:center;padding:5px 8px;border-inline-start:2px solid var(--brand)}
      #supportDeveloperReply span{min-width:0;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      #supportDeveloperHistory .support-chat-marker{max-width:none;margin:8px 0}
      #supportDeveloperHistory .support-chat-marker time{margin-inline-start:6px}
      #supportDeveloperHistory .operator-reply-action{position:static;width:36px;min-width:36px;height:36px;min-height:36px;padding:0;opacity:1;clip-path:none;overflow:visible;pointer-events:auto}
      #supportDeveloperHistory .operator-message:has(.operator-reply-action:focus-visible) .operator-message-actions{margin-inline-end:0}
      #supportDeveloperComposer[hidden],#supportDeveloperRoute[hidden]{display:none}
      .support-chat-marker{font-size:12px;text-align:center;color:var(--muted)}
      #supportDeveloperStatus,#supportDeveloperQuoteHint{margin:0}
      #supportCaseClient{margin-bottom:16px}
      #supportCaseClient .operator-dialog-head-identity{display:grid;grid-template-columns:minmax(0,1fr);gap:4px;width:100%}
      #supportCaseClient .operator-header-meta{grid-column:1/-1}
      #supportCaseClient .operator-dialog-title{min-width:0}
      #supportCaseClient .operator-dialog-title-text{display:block;white-space:normal;overflow-wrap:anywhere}
      #supportDetail .support-case-overview{display:grid;gap:16px;min-width:0;padding:12px 0}
      #supportDetail .support-case-overview-title{margin:0;font-size:18px;line-height:1.35}
      #supportCaseActivity{display:grid;gap:10px;margin:0;padding:14px 16px;border:1px solid var(--line);border-radius:12px;background:var(--app-raised,var(--paper))}
      #supportCaseActivity .support-description-heading{display:flex;align-items:center;justify-content:space-between;gap:8px}
      #supportCaseActivity .support-description-heading h3{margin:0}
      #supportCaseActivity textarea[readonly]{min-height:0;padding:0;border:0;border-radius:0;background:transparent;resize:none;line-height:1.5}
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
      #supportInbox{contain-intrinsic-block-size:auto 640px}
      #supportInbox[inert]{content-visibility:hidden}
      #supportDetail .support-opening{padding:16px 18px}
      #supportDetail .support-linked-tools{display:flex;justify-content:flex-end;gap:8px;padding:8px 12px;border-bottom:1px solid var(--line)}
      #supportDetail .support-linked-tools:not(:has(button:not([hidden]))),#supportLinkedNotice:empty{display:none}
      #supportDetail .support-linked-dialog{display:flex;flex:1;min-height:0;min-width:0;overflow:hidden}
      #supportDetail .support-linked-dialog #operatorConversationPane{flex:1;min-height:0;min-width:0;border:0;border-radius:0}
      #supportDetail .support-linked-dialog [data-operator-back]{display:none!important}
      .support-linked-layout{display:grid;grid-template-columns:minmax(270px,25fr) minmax(0,75fr);grid-template-rows:minmax(0,1fr);min-width:0;min-height:0;flex:1}
      .support-linked-layout:has(.support-linked-sources[hidden]){grid-template-columns:minmax(0,1fr)}
      .support-linked-sources[hidden]{display:none}
      .support-linked-sources{display:flex;flex-direction:column;align-items:stretch;overflow:auto;background:var(--card);border-inline-end:1px solid var(--line)}
      .support-linked-sources-title{flex:none;margin:0;padding:10px 12px 7px;border-bottom:1px solid var(--line);font-size:14px;font-weight:650}
      .support-linked-source{position:relative;display:grid;grid-template-columns:34px minmax(0,1fr);align-items:center;gap:9px;width:100%;padding:9px 10px;margin:0;border:0;border-bottom:1px solid var(--line);border-radius:0;background:transparent;color:var(--ink);text-align:start;cursor:pointer}
      .support-linked-source:hover{background:var(--paper)}
      .support-linked-source[aria-pressed=true]{background:color-mix(in srgb,var(--brand) 10%,var(--card));box-shadow:inset 3px 0 var(--brand)}
      .support-linked-source-avatar{display:grid;place-items:center;width:32px;height:32px;border-radius:50%;background:color-mix(in srgb,var(--brand) 12%,var(--card));color:var(--brand);font-weight:700}
      .support-linked-source-body{display:grid;gap:2px;min-width:0}
      .support-linked-source-title,.support-linked-source-sub,.support-linked-source-preview{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
      .support-linked-source-title{font-size:13px;font-weight:650}
      .support-linked-source-sub,.support-linked-source-preview{font-size:11px;color:var(--muted)}
      .support-linked-new{margin:8px 10px;text-align:start}
      @media(max-width:900px){.support-linked-layout{display:flex;flex-direction:column}.support-linked-sources{flex:none;flex-direction:row;align-items:center;border-inline-end:0;border-bottom:1px solid var(--line)}.support-linked-sources button{flex:none;max-width:180px}}
      #supportDetail #supportLinkedDialog .operator-composer #chatText{background:transparent!important}
      #supportLinkedDialog #operatorCompanyPanelOpen{display:grid;place-items:center;flex:none;width:44px;min-width:44px;height:44px;min-height:44px;padding:0}
      #supportLinkedDialog #operatorCompanyPanelOpen[hidden]{display:none}
      @media(min-width:901px){#supportLinkedDialog #operatorCompanyPanelOpen{display:none}}
      #supportCaseReplies{display:flex;flex-direction:column;gap:8px;padding:12px 0}
      #supportCaseReplies{padding-top:0}
      #supportDetail [data-support-panel][hidden],#supportDetail .support-case-main[hidden],#supportDetail .support-case-tabs [hidden]{display:none!important}
      @media(max-width:899px){
        #supportDetail{top:var(--support-visual-top,0px);bottom:auto;height:var(--support-visual-height,100dvh);padding:0}
        #supportDetail .support-modal-card{height:100%;max-height:100%;border-radius:0}
        #supportDetail .support-card-header{padding:max(8px,env(safe-area-inset-top)) 12px 8px}
        #supportDetail .support-card-columns{display:flex;flex-direction:column;gap:0;padding:0}
        #supportDetail :is(.support-case-data,.support-case-main,.support-case-company){flex:1;border:0;border-radius:0;margin:0}
        #supportDetail .support-company-divider{display:none}
        #supportDetail .support-case-data{padding:12px}
        #supportDetail .support-case-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));padding:0 8px;gap:0}
        #supportDetail .support-case-tabs button{min-width:0;min-height:34px;padding:4px;font-size:13px;overflow-wrap:anywhere}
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
  const workspaceRevisionFields=['revision','directory_revision','company_revision','history_access_revision'];
  const mediaTitle=kind=>t(({image:'photo',audio:'voiceMessage',voice:'voiceMessage',video:'video',document:'file',text:'caseTextMessage'})[kind]||'attachment');
  const endpoint=(window.TENANT_AI_AGENTS_CONFIG?.endpoint||'/api/platform/ai/')+'support-tickets';
  let member=null,epoch=0,listRevision=0,detailRevision=0,members=[],channels=[],selected=null,nextOffset=null,rows=[],timer,directTicketKey='',returnFocus=null,modalOpen=false,returningToQueue=false,pendingQueueRoute=null,bodyOverflow='',drafts=new Map(),detailData=null;
  const identity=person=>person?String(person.tenant_id)+':'+String(person.telegram_id):'';
  let accessCapabilities={},detailRequest=null;
  let companyAuthPending=false;
  let supportAuthPending=false,listSnapshot=null,listFlight=null,listDirty=false,lastListMarkup='';
  const visible=()=>$('view-support')?.classList.contains('active')===true;
  const allowed=()=>!supportAuthPending&&!!member&&member.active!==false&&
    (window.tenantOperator?.hasRight('support')??(accessCapabilities.modules?.support===true));
  const listFreshFor=30000;
  const stableScope=value=>Array.isArray(value)?value.map(stableScope):value&&typeof value==='object'?
    Object.fromEntries(Object.keys(value).sort().map(key=>[key,stableScope(value[key])])):value;
  const supportScope=data=>JSON.stringify(stableScope([identity(data?.member),data?.member?.role,data?.member?.active,
    data?.member?.department_id,data?.member?.workflow,[...(data?.member?.permissions||[])].sort(),
    Object.fromEntries(Object.entries(data?.capabilities||{}).filter(([key])=>!['deal_board','notification_events'].includes(key))),
    data?.role_permissions]));
  let lastSupportScope='',developerDirectory=null;
  const developerDrafts=new Map();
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
    if(!activity?.available){empty.textContent=actionLogText('unavailable');host.append(empty);return;}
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
  async function refreshCaseActivity(state){
    if(!activeTicket(state))return;
    if(state.activityFlight)return state.activityFlight;
    const ticketId=state.ticket.id,query=caseActivityQuery();
    const flight=api('/'+encodeURIComponent(ticketId)+'?'+query,'GET').then(result=>{
      if(activeTicket(state)&&String(result.ticket?.id)===String(ticketId))renderCaseActionLog(result.activity);
    }).catch(()=>{}).finally(()=>{if(state.activityFlight===flight)state.activityFlight=null;});
    state.activityFlight=flight;
    return flight;
  }
  const tabText=key=>({
    ru:{overview:'Обращение',details:'Данные',activity:'Лента',developer:'Разработчик',dialog:'Диалог',company:'Компания',tabs:'Обращение',noDialog:'Связанный диалог недоступен.'},
    az:{overview:'Müraciət',details:'Məlumat',activity:'Lent',developer:'Tərtibatçı',dialog:'Dialoq',company:'Şirkət',tabs:'Müraciət',noDialog:'Əlaqəli dialoq əlçatan deyil.'},
    en:{overview:'Case',details:'Data',activity:'Activity',developer:'Developer',dialog:'Dialogue',company:'Company',tabs:'Case',noDialog:'The linked conversation is unavailable.'}
  }[i18n.language]||{})[key]||key;
  const cardText=key=>({
    ru:{creator:'Создал',createdAt:'Дата создания',description:'Описание обращения',employeeRequest:'Что требуется сотруднику',original:'Исходное описание',unknown:'Не указано',missingDescription:'Введите описание обращения.',copy:'Копировать ссылку',copied:'Ссылка скопирована.',createLink:'Создать ссылку',noLink:'Активной ссылки нет.',expired:'Срок ссылки истёк.',linkConfirm:'Создать на 7 дней публичную ссылку с данными обращения и перепиской от принятия диалога до создания обращения? По ссылке будут видны имя клиента и подтверждённый номер.',noCompany:'Компания недоступна или не привязана.',resize:'Изменить ширину панели компании',choose:'Выберите разработчика',notSent:'Не отправлено',sent:'Отправлено',waiting:'Отправка проверяется',noTargets:'Нет доступных чатов разработчиков.',check:'Проверить отправку',noOutgoing:'Отправленных сообщений пока нет.',closed:'Обращение завершено.',readOnly:'Отправка недоступна.',priority:'Приоритет',urgent:'Срочный',high:'Высокий',normal:'Обычный',low:'Низкий'},
    az:{creator:'Yaradan',createdAt:'Yaradılma tarixi',description:'Müraciətin təsviri',employeeRequest:'Əməkdaşdan nə tələb olunur',original:'İlkin təsvir',unknown:'Göstərilməyib',missingDescription:'Müraciətin təsvirini yazın.',copy:'Keçidi kopyala',copied:'Keçid kopyalandı.',createLink:'Keçid yarat',noLink:'Aktiv keçid yoxdur.',expired:'Keçidin müddəti bitib.',linkConfirm:'Müraciətin məlumatları və dialoqun qəbulundan müraciətin yaradılmasına qədərki yazışma üçün 7 günlük açıq keçid yaradılsın? Keçiddə müştərinin adı və təsdiqlənmiş nömrəsi görünəcək.',noCompany:'Şirkət əlçatan deyil və ya bağlanmayıb.',resize:'Şirkət panelinin enini dəyiş',choose:'Tərtibatçı seçin',notSent:'Göndərilmədi',sent:'Göndərildi',waiting:'Göndəriş yoxlanılır',noTargets:'Əlçatan tərtibatçı söhbəti yoxdur.',check:'Göndərişi yoxla',noOutgoing:'Göndərilən mesaj yoxdur.',closed:'Müraciət tamamlanıb.',readOnly:'Göndərmək mümkün deyil.',priority:'Prioritet',urgent:'Təcili',high:'Yüksək',normal:'Adi',low:'Aşağı'},
    en:{creator:'Created by',createdAt:'Created at',description:'Case description',employeeRequest:'What the employee needs to do',original:'Original description',unknown:'Unspecified',missingDescription:'Enter a case description.',copy:'Copy link',copied:'Link copied.',createLink:'Create link',noLink:'No active link.',expired:'The link has expired.',linkConfirm:'Create a 7-day public link with case details and messages between accepting the dialogue and creating the case? The link will show the customer name and verified phone.',noCompany:'The company is unavailable or unlinked.',resize:'Resize the company panel',choose:'Choose a developer',notSent:'Not sent',sent:'Sent',waiting:'Checking delivery',noTargets:'No developer chats are available.',check:'Check delivery',noOutgoing:'No outgoing messages yet.',closed:'The case is closed.',readOnly:'Sending is unavailable.',priority:'Priority',urgent:'Urgent',high:'High',normal:'Normal',low:'Low'}
  }[i18n.language]||{})[key]||key;
  const overviewText=key=>({
    ru:{problem:'Описание проблемы',employeeRequest:'Что требуется сделать сотруднику'},
    az:{problem:'Problemin təsviri',employeeRequest:'Əməkdaş nə etməlidir'},
    en:{problem:'Problem description',employeeRequest:'What the employee needs to do'}
  }[i18n.language]||{})[key]||key;
  const deleteCopy=key=>({
    ru:{button:'Удалить',confirm:'Удалить это обращение? Переписка WhatsApp сохранится, а ссылки на обращение станут недоступны.',done:'Обращение удалено.'},
    az:{button:'Sil',confirm:'Bu müraciət silinsin? WhatsApp yazışması saxlanacaq, müraciətin keçidləri isə əlçatan olmayacaq.',done:'Müraciət silindi.'},
    en:{button:'Delete',confirm:'Delete this request? WhatsApp history will be kept and request links will stop working.',done:'Request deleted.'}
  }[i18n.language]||{})[key]||'';
  const formatCopy=key=>({
    ru:{button:'Обработка ИИ',working:'ИИ обрабатывает описание…',review:'Проверьте результат и нажмите «Сохранить».',changed:'Текст изменился во время обработки. Запустите ИИ ещё раз.'},
    az:{button:'AI ilə hazırla',working:'AI təsviri hazırlayır…',review:'Nəticəni yoxlayın və «Yadda saxla» düyməsini basın.',changed:'Emal zamanı mətn dəyişdi. AI-ni yenidən başladın.'},
    en:{button:'Format with AI',working:'AI is formatting the description…',review:'Review the result and select Save.',changed:'The text changed during formatting. Run AI again.'}
  }[i18n.language]||{})[key]||'';
  const casePanes=['overview','dialog','developer','details','company'];
  const editDescriptionText=()=>({ru:'Редактировать описание',az:'Təsviri redaktə et',en:'Edit description'}[i18n.language]||'Edit description');
  const chatCopy=key=>({
    ru:{started:'Диалог начат',ended:'Диалог завершён',source:'Источник WhatsApp',message:'Сообщение',start:'Начать диалог',end:'Завершить диалог',openFirst:'Сначала завершите диалог с разработчиком',closed:'Начните диалог с разработчиком.',received:'Получено',latest:'К последним',previous:'Завершённый разговор',legacy:'Предыдущие сообщения',quote:'Ответы без цитаты добавляются, когда у этого разработчика на выбранном источнике открыт один разговор.',empty:'Переписка ещё не началась.'},
    az:{started:'Dialoq başlayıb',ended:'Dialoq tamamlanıb',source:'WhatsApp mənbəyi',message:'Mesaj',start:'Dialoqa başla',end:'Dialoqu tamamla',openFirst:'Əvvəlcə tərtibatçı ilə dialoqu tamamlayın',closed:'Tərtibatçı ilə dialoqa başlayın.',received:'Alındı',latest:'Son mesajlar',previous:'Tamamlanmış dialoq',legacy:'Əvvəlki mesajlar',quote:'Seçilmiş mənbədə tərtibatçı ilə bir açıq dialoq varsa, sitatsız cavablar da görünür.',empty:'Yazışma hələ başlamayıb.'},
    en:{started:'Conversation started',ended:'Conversation ended',source:'WhatsApp source',message:'Message',start:'Start dialogue',end:'End dialogue',openFirst:'End the conversation with the developer first',closed:'Start a conversation with the developer.',received:'Received',latest:'Latest messages',previous:'Ended conversation',legacy:'Previous messages',quote:'Replies without a quote appear when there is one open conversation with this developer on the selected source.',empty:'No messages yet.'}
  }[i18n.language]||{})[key]||key;
  const developerAiCopy=key=>({
    ru:{title:'Улучшить черновик с ИИ',working:'ИИ обрабатывает черновик…',ready:'Проверьте черновик перед отправкой.'},
    az:{title:'Qaralamanı AI ilə yaxşılaşdır',working:'AI qaralamanı hazırlayır…',ready:'Göndərməzdən əvvəl qaralamanı yoxlayın.'},
    en:{title:'Polish draft with AI',working:'AI is polishing the draft…',ready:'Review the draft before sending.'}
  }[i18n.language]||{})[key]||key;
  const chatError=error=>error.message==='support_developer_chat_open'?chatCopy('openFirst'):
    error.message==='support_developer_chat_closed'?chatCopy('closed'):
    error.message==='support_developer_quote_unavailable'?({
      ru:'Сообщение для цитаты недоступно. Ваш черновик сохранён.',az:'Sitat üçün mesaj əlçatan deyil. Qaralama saxlanıldı.',
      en:'The quoted message is unavailable. Your draft was kept.'
    })[i18n.language]||t('error'):error.message;
  const desktopCase=()=>window.matchMedia?.('(min-width: 900px)').matches??window.innerWidth>=900;
  const scrollPanel=name=>$('supportPanel-'+name);
  const caseRoute=ticket=>({provider:'connect',lead_id:ticket.lead_id,channel_id:ticket.channel_id,conversation_id:ticket.conversation_id});
  const canOpenCaseDialog=ticket=>Boolean(ticket.lead_id&&ticket.channel_id&&ticket.conversation_id&&window.tenantOperator?.hasRight('dialogs'));
  const ticketPath=(ticket,suffix='')=>'/'+encodeURIComponent(ticket.id)+suffix;
  const scopedParams=()=>new URLSearchParams({expected_tenant_id:String(member?.tenant_id||''),expected_user_id:String(member?.telegram_id||'')});
  const activeTicket=state=>Boolean(state)&&state===detailData&&modalOpen&&selected===state.ticket.id&&allowed();
  function mountCaseCompany(state){
    if(companyAuthPending||!activeTicket(state))return;
    const visible=state.activeTab!=='dialog'&&(desktopCase()||state.activeTab==='company');
    if(state.companyPanel){state.companyPanel.setVisible(visible);return;}
    if(!desktopCase()&&!visible)return;
    const host=$('supportCompanyHost');
    if(!host)return;
    state.companyHost=host;
    const bindingEnabled=accessCapabilities.dialog_company_binding===true;
    const crmEnabled=Boolean(window.tenantDialogCrm)&&(bindingEnabled||['customers','deals','tasks'].some(right=>window.tenantOperator?.hasRight(right)));
    if(!canOpenCaseDialog(state.ticket)){host.textContent=tabText('noDialog');return;}
    if((!bindingEnabled&&!crmEnabled)||!window.tenantDialogueCompany){
      host.textContent=cardText('noCompany');return;
    }
    const route=caseRoute(state.ticket),current=()=>activeTicket(state)&&host.isConnected;
    const crmApi=(path,method,data)=>apiAt(endpoint.replace(/support-tickets$/,''),path,method,data);
    let crmMount=null;
    state.companyPanel=window.tenantDialogueCompany.mount({host,route,member,caseId:state.ticket.id,embedded:true,visible,bindingEnabled,crmEnabled,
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
            open:isCurrent=>window.tenantTaskFlow.createFromDialog(isCurrent)}
        ];
        crmMount??=window.tenantDialogCrm.mount({host:crmHost,route,member,api:crmApi,actions,actionCurrent,
          isCurrent:()=>current()&&crmHost.isConnected,
          onOpenConversation:target=>{
            window.tenantAppNavigate?.('dialogs',false);
            window.tenantOperator?.openDialog(target);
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
    ru:{sources:'Диалоги',original:'Из обращения',write:'Начать новый чат',noSource:'Источник пока недоступен.'},
    az:{sources:'Dialoqlar',original:'Müraciətdən',write:'Yeni çata başla',noSource:'Mənbə hələ əlçatan deyil.'},
    en:{sources:'Dialogues',original:'From the case',write:'Start a new chat',noSource:'The source is not available yet.'}
  }[i18n.language]||{})[key]||'';
  const linkedRouteKey=route=>JSON.stringify([route.provider,String(route.channel_id),String(route.lead_id),route.conversation_id]);
  function releaseCaseDialog(state=detailData){
    const visit=state?.dialogVisit;
    if(!visit)return;
    state.dialogVisit=null;
    visit.abort.abort();visit.session?.release();
    $('supportLinkedSources')?.replaceChildren();
  }
  async function showCaseDialog(state){
    const host=$('supportLinkedDialog'),message=$('supportLinkedNotice'),sidebar=$('supportLinkedSources');
    if(!activeTicket(state)||state.activeTab!=='dialog'||state.dialogVisit)return;
    if(!canOpenCaseDialog(state.ticket)){message.textContent=tabText('noDialog');return;}
    const visit={session:null,abort:new AbortController(),sequence:0,rows:[],phone:''};
    state.dialogVisit=visit;
    const current=()=>activeTicket(state)&&state.activeTab==='dialog'&&state.dialogVisit===visit&&host.isConnected;
    const original=caseRoute(state.ticket);
    const tabs=new Map();
    let operator;
    function renderSources(){
      if(!sidebar||!current())return;
      sidebar.replaceChildren();tabs.clear();sidebar.hidden=!visit.hasSourceList;
      if(!visit.hasSourceList)return;
      const label=document.createElement('h3');label.className='support-linked-sources-title';label.textContent=caseSourcesText('sources');sidebar.append(label);
      if(visit.phone&&visit.ownSources?.length===1&&
          !visit.rows.some(route=>String(route.channel_id)===String(visit.ownSources[0].channel_id))){
        const button=document.createElement('button');button.type='button';button.className='outline support-linked-new';
        button.textContent=caseSourcesText('write');
        button.onclick=()=>void window.tenantDialogNewChat.openForCase({
          ticketId:String(state.ticket.id),phone:visit.phone,channelId:visit.ownSources[0].channel_id,isCurrent:current,onOpened:async(route,draft)=>{
            if(!current())return;
            if(!visit.rows.some(row=>linkedRouteKey(row)===linkedRouteKey(route)))visit.rows.push(route);
            renderSources();await choose(route);
            if(!draft||!current()||visit.selected!==linkedRouteKey(route))return false;
            const field=host.querySelector('#chatText');
            if(!field||field.disabled||field.readOnly||field.value.trim())return false;
            field.value=draft;field.dispatchEvent(new Event('input',{bubbles:true}));return true;
          }
        });
        sidebar.append(button);
      }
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
      visit.session?.release();visit.session=null;
      visit.selected=linkedRouteKey(route);
      for(const [key,row] of tabs)row.setAttribute('aria-pressed',String(key===visit.selected));
      const selected=()=>current()&&seq===visit.sequence;
      const unavailable=()=>{
        if(!selected())return;
        visit.session?.release();visit.session=null;
        message.textContent=tabText('noDialog');
      };
      message.textContent=t('loading');
      try{
        const session=operator.mountConversation?.(host,route,{supportCase:true,onAccessLost:unavailable});
        visit.session=session;
        if(!session||!await session.open()){unavailable();return;}
        if(selected())message.textContent='';
      }catch{unavailable();}
    }
    message.textContent=t('loading');
    try{
      const params=scopedParams();params.set('linked_dialogues','1');
      const pending=apiAt(endpoint,ticketPath(state.ticket)+'?'+params,'GET',undefined,visit.abort.signal).catch(()=>null);
      operator=await ensureManualCaseUI();
      const linked=await pending;
      if(!current())return;
      const rows=linked?.dialogs;visit.hasSourceList=Array.isArray(rows)&&rows.length>0;
      visit.rows=Array.isArray(rows)?rows.filter(row=>row?.provider==='connect'&&row.channel_id&&row.lead_id&&row.conversation_id):[];
      if(!visit.rows.length)visit.rows=[{...original,original:true,channel_name:state.ticket.channel_name}];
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
      panel.hidden=(!dataRegion&&name!==active)||(name==='company'&&active==='dialog');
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
      watchCaseWorkspace(state);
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
    if(persist&&new URLSearchParams(location.search).get('support_ticket_id')===selected){const url=new URL(location.href);url.searchParams.set('support_ticket_tab',name);if(clearReply)url.searchParams.delete('consultation_reply_id');history.replaceState(history.state,'',url.pathname+url.search+url.hash);}
    if(name==='dialog')void showCaseDialog(detailData);
    if(name==='overview'&&previous!==null)void refreshCaseActivity(detailData);
    if(name==='developer')void showDeveloperPanel(detailData);
  }
  function renderCaseClient(ticket){
    const host=$('supportCaseClient'),operator=window.tenantOperator;
    const route={...caseRoute(ticket),customer_kind:/@g\.us$/i.test(ticket.conversation_id||'')?'group':'contact'};
    const name=displayName(ticket),phone=verifiedCasePhone(ticket);
    if(operator?.renderHistoryHeader)
      operator.renderHistoryHeader(host,route,{name,phone,showAvatar:canOpenCaseDialog(ticket)});
    else host.innerHTML='<div class="operator-dialog-head-identity"><strong data-user-content>'+esc(name)+'</strong><span class="operator-header-meta" data-user-content>'+esc(phone)+'</span></div>';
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
    panels.overview.className='support-case-overview';
    const overviewTitle=document.createElement('h3');overviewTitle.id='supportCaseOverviewTitle';overviewTitle.className='support-case-overview-title';overviewTitle.hidden=true;
    const focusedAttachment=document.createElement('div');focusedAttachment.id='supportCaseFocusedAttachment';
    panels.overview.append(overviewTitle,summary,focusedAttachment,$('supportActionLog'));
    const columns=document.createElement('div'),main=document.createElement('div'),divider=document.createElement('div');
    columns.className='support-card-columns';main.className='support-case-main';divider.className='support-company-divider';
    divider.tabIndex=0;divider.setAttribute('role','separator');divider.setAttribute('aria-orientation','vertical');
    divider.setAttribute('aria-label',cardText('resize'));divider.setAttribute('aria-valuemin','16');divider.setAttribute('aria-valuemax','40');divider.setAttribute('aria-valuenow','20');
    columns.append(panels.details,main,divider,panels.company);host.append(columns);installCompanyDivider(columns,divider);
    const navigation=document.createElement('div'),actions=document.createElement('div');
    navigation.className='support-case-navigation';
    actions.className='support-case-navigation-actions';
    if(format)actions.append(format);
    navigation.append(tabs,actions);
    main.append(navigation,panels.overview,panels.dialog,panels.developer);
    panels.developer.innerHTML='<div id="supportDeveloperWorkspace" style="display:contents"></div>';
    panels.dialog.innerHTML='<p id="supportLinkedNotice" role="status" aria-live="polite"></p><div class="support-linked-layout"><aside id="supportLinkedSources" class="support-linked-sources" hidden></aside><div id="supportLinkedDialog" class="support-linked-dialog"></div></div>';
    renderCaseClient(ticket);
    tabs.onkeydown=event=>{
      const names=desktopCase()?casePanes.filter(name=>!['details','company'].includes(name)):casePanes;
      const index=names.indexOf(event.target.dataset.supportTab);if(index<0)return;
      const next={Home:0,End:names.length-1,ArrowRight:(index+1)%names.length,ArrowLeft:(index+names.length-1)%names.length}[event.key];
      if(next!==undefined){event.preventDefault();selectCaseTab(names[next],{focus:true,clearReply:true});}
    };
  }
  function caseActivityQuery(){
    const query=scopedParams();
    query.set('case_activity','1');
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
    const style=document.createElement('style');style.textContent=`#supportInbox h1{margin:0}#supportInbox .panel{background:var(--card);color:var(--ink)}#supportInbox .support-heading,#supportInbox .support-actions{display:flex;gap:10px;justify-content:space-between;align-items:center;flex-wrap:wrap}#supportInbox .support-filters{display:grid;grid-template-columns:minmax(190px,2fr) repeat(3,minmax(120px,1fr));gap:12px;margin:0 0 18px}#supportInbox .support-filters label{min-width:0;margin:0}#supportInbox input,#supportInbox select,#supportInbox textarea,#supportDetail input,#supportDetail select,#supportDetail textarea{background:var(--card);color:var(--ink);width:100%;box-sizing:border-box;border:1px solid var(--line);border-radius:10px;padding:10px}#supportInbox .support-row{display:grid;grid-template-columns:minmax(150px,1.1fr) minmax(170px,1.5fr) minmax(145px,1fr);gap:16px;padding:17px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}#supportInbox small{display:block;color:var(--muted)}#supportDetail{position:fixed;inset:0;z-index:10000;display:flex;align-items:center;justify-content:center;padding:24px;background:rgb(0 0 0 / 58%);box-sizing:border-box}#supportDetail[hidden]{display:none}#supportDetail .support-modal-card{width:min(1120px,100%);max-height:min(92dvh,980px);overflow:auto;overscroll-behavior:contain;background:var(--card);color:var(--ink);border-radius:18px;padding:24px;box-shadow:0 24px 80px rgb(0 0 0 / 35%)}#supportDetail h2{margin:4px 0}#supportDetail small{display:block;color:var(--muted)}#supportDetail .support-heading,#supportDetail .support-actions{display:flex;gap:10px;justify-content:space-between;align-items:center;flex-wrap:wrap}#supportDetailContent>.support-heading{position:sticky;top:-24px;z-index:5;padding:8px 0;background:var(--card);border-bottom:1px solid var(--line)}#supportDetail .support-meta b{display:block}#supportDetail p{white-space:pre-wrap;overflow-wrap:anywhere}#supportDetail .support-message{padding:11px;margin:8px 0;border-radius:10px;background:var(--paper);border:1px solid var(--line)}#supportDetail .support-message[data-direction=outgoing]{margin-left:10%;background:color-mix(in srgb,var(--brand) 10%,var(--card))}#supportDetail .support-media-preview{display:grid;gap:8px;margin-top:8px}#supportDetail .support-media-preview img,#supportDetail .support-media-preview video{max-width:min(680px,100%);max-height:55vh;object-fit:contain;background:#111;border-radius:8px}#supportDetail .support-media-preview audio{max-width:100%}#supportDetail .support-photo{cursor:zoom-in}#supportDetail .support-photo.is-zoomed{max-width:100%;max-height:none;width:auto;height:auto;cursor:zoom-out}#supportDetail .support-edit{display:grid;gap:12px;margin:16px 0}#supportDetail .support-meta{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:16px 0}#supportDetail .support-ai-state{padding:12px;border-radius:10px;background:var(--app-warning-bg,var(--paper));color:var(--app-warning-ink,var(--ink));margin:14px 0}#supportDetail .support-actions button:disabled{opacity:.5;cursor:not-allowed}#supportMine[aria-pressed=true]{border-color:var(--brand);background:var(--paper)}#supportInbox .support-link{font:inherit;color:var(--brand);background:transparent;padding:0;margin-top:5px;text-align:left}@media(max-width:850px){#supportInbox .support-filters{grid-template-columns:1fr 1fr}#supportInbox .support-search{grid-column:1/-1}}@media(max-width:600px){#supportInbox .support-row{grid-template-columns:1fr}#supportInbox .support-filters{grid-template-columns:1fr}#supportInbox .support-search{grid-column:auto}#supportDetail{padding:0}#supportDetail .support-modal-card{width:100%;height:100dvh;max-height:none;border-radius:0;padding:16px;box-sizing:border-box}#supportDetailContent>.support-heading{top:-16px}#supportDetail .support-meta{grid-template-columns:1fr}#supportDetail .support-actions{justify-content:flex-start}#supportDetail .support-actions button{flex:1;white-space:normal}}`;
    style.textContent+=`#supportInbox .support-filter-toggle{display:none}#supportInbox .support-advanced{display:contents}#supportDetail .support-developer-assignee{display:grid;grid-template-columns:1fr;gap:3px;min-width:min(240px,100%);margin:0;font-size:12px;font-weight:650}#supportDetail .support-developer-assignee select{padding:8px 10px}@media(max-width:600px){#supportInbox .support-filter-toggle{display:block}#supportInbox .support-advanced{display:none}#supportInbox .support-advanced[data-open=true]{display:grid;grid-template-columns:1fr;gap:12px;grid-column:1/-1}#supportDetail .support-developer-assignee{flex:1 1 100%}}`+`#supportDetailContent>.support-heading{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 12px;align-items:center}#supportDetailContent>.support-heading>div{min-width:0;overflow-wrap:anywhere}#supportDetailContent>.support-heading>#supportClose{grid-column:2;grid-row:1;min-height:44px;align-self:start}#supportDetail .support-developer-assignee{grid-column:1/-1;grid-row:2;min-width:0;width:100%}#supportDetail .support-developer-assignee select{min-height:44px;font-size:16px}#supportDetail button:focus-visible,#supportDetail select:focus-visible{outline:2px solid var(--brand);outline-offset:2px}@media(max-width:600px){#supportDetail{top:var(--support-visual-top,0px);bottom:auto;height:var(--support-visual-height,100dvh)}#supportDetail .support-modal-card{height:100%;max-height:100%;padding-bottom:max(16px,env(safe-area-inset-bottom))}}#supportDetail .support-case-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px;position:sticky;top:0;z-index:6;background:var(--card);padding:8px 0;border-bottom:1px solid var(--line)}#supportDetail .support-case-tabs button{min-width:0;min-height:48px;padding:8px 6px;white-space:normal;overflow-wrap:anywhere;font-size:13px;line-height:1.25;background:transparent;color:var(--muted);border:1px solid transparent;border-radius:9px}#supportDetail .support-case-tabs [aria-selected=true]{background:var(--paper);color:var(--brand);border-color:var(--line);font-weight:700}#supportDetail [data-support-panel]{min-width:0;padding-top:12px}#supportDetail [data-support-panel][hidden]{display:none!important}#supportDetailContent>.support-heading{position:static}#supportDetailNotice:empty{display:none}#supportDetail .support-history-actions{display:flex;gap:8px;flex-wrap:wrap}#supportDetail .support-history-actions button{min-height:44px;white-space:normal}#supportDialogueHistory{min-width:0;min-height:180px}#supportDialogueHistory .operator-message{box-sizing:border-box}#supportDetail #supportCaseMaterials{margin-top:24px;border-top:1px solid var(--line);padding-top:16px}#supportDetail #supportCaseMaterials>summary{cursor:pointer;font-weight:650;min-height:32px}#supportDetail .support-case-consultations{margin:0;padding:0;border:0}#supportDetail .support-case-consultations button{white-space:normal;overflow-wrap:anywhere;max-width:100%}#supportDetail .support-case-consultations .support-edit select{min-width:0}#supportDetail [data-support-dialog-history] [data-media-open][hidden]{display:none}#supportDetail .support-case-tabs button:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}#supportDetail .support-card-header{position:sticky;top:-24px;z-index:6;background:var(--card);padding:8px 0 0}#supportDetail .support-card-header>.support-heading{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:6px 12px;position:static}#supportDetail .support-card-header .support-heading>div{min-width:0;overflow-wrap:anywhere}#supportDetail .support-card-header #supportClose{grid-column:2;grid-row:1;align-self:start;min-height:44px}#supportDetail .support-card-header h2{font-size:18px;line-height:1.3}#supportDetail .support-card-header .support-case-tabs{position:static}#supportDetail .support-card-header .support-developer-assignee{grid-row:2}@media(max-width:600px){#supportDetail .support-card-header{top:-16px}}#supportDetail [data-support-dialog-history] [data-native-audio=true]>button[data-media-open]:not([hidden]){display:block!important}#supportDetail .support-modal-card{height:min(92dvh,980px);box-sizing:border-box}@media(max-width:600px){#supportDetail .support-modal-card{height:100%}}@media(max-width:600px){#supportDetail .support-case-tabs{grid-template-columns:minmax(0,1fr) minmax(0,1.15fr) max-content}#supportDetail .support-case-tabs button{font-size:12px;padding:8px 3px;word-break:normal;overflow-wrap:normal}#supportDetail .support-case-tabs [data-support-tab=developer]{white-space:nowrap}}`;$('supportInboxBaseStyle')?.remove();style.id='supportInboxBaseStyle';document.head.appendChild(style);
    installWorkspaceStyle();
    $('supportFiltersToggle').onclick=()=>{const expanded=$('supportFiltersToggle').getAttribute('aria-expanded')!=='true';$('supportFiltersToggle').setAttribute('aria-expanded',String(expanded));$('supportAdvanced').dataset.open=String(expanded);};
    $('supportRefresh').onclick=()=>load();$('supportStatus').onchange=()=>load();$('supportAssignee').onchange=()=>load();$('supportChannel').onchange=()=>load();$('supportMore').onclick=()=>load(true);
    $('supportSearch').oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>load(),250);};
    $('supportMine').onclick=()=>{$('supportAssignee').value=$('supportAssignee').value==='me'?'':'me';load();};
    filterOptions();
  }
  function assigneeOptions(value){return `<option value="">${t('unassigned')}</option>`+members.map(m=>`<option value="${esc(m.telegram_id)}" ${String(value)===String(m.telegram_id)?'selected':''}>${esc(m.display_name||m.telegram_id)}</option>`).join('');}
  function filterOptions(){
    const assignee=$('supportAssignee'),value=assignee.value;assignee.innerHTML=`<option value="">${t('allEmployees')}</option><option value="me">${t('mine')}</option><option value="unassigned">${t('unassigned')}</option>`+members.map(m=>`<option value="${esc(m.telegram_id)}">${esc(m.display_name||m.telegram_id)}</option>`).join('');assignee.value=value;
    const channel=$('supportChannel'),old=channel.value;channel.innerHTML=`<option value="">${t('allChannels')}</option>`+channels.map(row=>`<option value="${esc(row.id)}">${esc(row.name||row.id)}</option>`).join('');channel.value=old;
    $('supportMine').setAttribute('aria-pressed',String(assignee.value==='me'));syncQueueToolbar();
  }
  function badge(count){const node=$('supportUnresolvedCount');if(node){node.textContent=String(count);node.hidden=count===0;node.setAttribute('aria-label',t('unresolved')+': '+count);}}
  const safeIdentityName=value=>{const name=String(value||'').trim();return /@(?:s\.whatsapp\.net|g\.us|lid)$/i.test(name)?'':name;};
  const verifiedCasePhone=ticket=>{const value=String(ticket.customer_verified_phone||'').trim();return /^\+?[0-9 ()-]+$/.test(value)&&value.replace(/\D/g,'').length>=7&&value.replace(/\D/g,'').length<=15?value:'';};
  function displayName(ticket){return safeIdentityName(ticket.contact_name)||t('customer');}
  const caseDisplayStatus=ticket=>{
    if(ticket.status==='resolved')return 'resolved';
    return ticket.assigned_to!=null?'in_progress':'waiting';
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
      members=result.members;channels=result.channels||[];rows=append?rows.concat(result.tickets):result.tickets;nextOffset=result.next_offset;activeAttentionCount=Number(result.attention_count)||0;badge(result.unresolved_count||0);updateAttentionButton();renderSlaSettings(result.sla_policy);filterOptions();
      const focusedTicket=$('supportRows').contains(document.activeElement)?document.activeElement.closest('[data-support-id]')?.dataset.supportId:null;
      $('supportCount').textContent=workspaceText('shown')+': '+rows.length+(nextOffset!==null?'+':'');
      const markup=rows.map(ticket=>{
        const status=caseDisplayStatus(ticket);
        const label=caseQueueLabel(ticket,status);
        const companies=ticket.dialog_companies||(ticket.dialog_company_name?[{name:ticket.dialog_company_name,active:true}]:[]);
        return `<article class="support-row"${ticket.priority==='urgent'?' data-urgent':''}>
          <div class="support-case-cell"><button type="button" class="support-case-link" data-support-id="${esc(ticket.id)}" title="#${esc(ticket.id.slice(0,8).toUpperCase())}" aria-label="${esc(t('open')+': '+displayName(ticket))}" data-user-content>${esc(displayName(ticket))}</button>${verifiedCasePhone(ticket)?`<small class="support-customer-phone" data-user-content>${esc(verifiedCasePhone(ticket))}</small>`:''}<p class="support-excerpt" data-user-content>${esc(ticket.description)}</p><small class="support-source" data-user-content>${esc(ticket.channel_name||ticket.channel_id)}${ticket.source==='ai_handoff'?' · '+t('human'):''}</small></div>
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
        $('supportRows').replaceChildren();$('supportCount').textContent='';$('supportMore').hidden=true;badge(0);filterOptions();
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
    take.hidden=!ticket.support_update_allowed||resolved||assigned;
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
  function renderDetail(result,initialTab){
    const ticket=result.ticket;ticket.support_update_allowed=result.capabilities?.update!==false;
    detailData={
      ticket,
      developerWorkspace:result.developer_workspace,
      workspaceRevisions:result.developer_workspace||{company_revision:result.company_revision},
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
        <div><dt>${t('assignee')}</dt><dd><select id="supportEditAssignee" aria-label="${esc(t('assignee'))}">${assigneeOptions(ticket.assigned_to)}</select></dd></div>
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
        <h3><label for="supportDescription">${overviewText('problem')}</label></h3>
        <button type="button" id="supportEditDescription" title="${esc(editDescriptionText())}" aria-label="${esc(editDescriptionText())}" aria-pressed="false" hidden>
          <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m16 3 5 5M4 15l12-12a2.1 2.1 0 0 1 3 0l2 2a2.1 2.1 0 0 1 0 3L9 20l-6 1 1-6Z"/></svg>
        </button>
      </div>
      <textarea class="support-case-text" id="supportDescription" maxlength="4000" rows="3" required readonly>${esc(ticket.description)}</textarea>
      <section id="supportEmployeeRequest">
        <h4>${overviewText('employeeRequest')}</h4>
        <p data-user-content>${esc(ticket.next_steps?.trim()||ticket.employee_request?.trim()||cardText('unknown'))}</p>
      </section>
      <label id="supportNextStepsField" hidden>${t('nextSteps')}<textarea class="support-case-text" id="supportNextSteps" maxlength="4000" rows="3">${esc(ticket.next_steps)}</textarea></label>
      <p id="supportFormatStatus" class="sub" role="status"></p>
      <div class="support-review-actions" id="supportDescriptionControls" hidden>
        <button type="button" class="primary" id="supportSaveReview">${t('save')}</button>
        <button type="button" class="outline" id="supportCloseDescription">${t('close')}</button>
      </div>
    </section>
    ${canFormat?'<button type="button" class="outline" id="supportFormatDescription">'+formatCopy('button')+'</button>':''}
    <section id="supportActionLog" class="support-action-log"></section>
    <dialog id="supportResolveWarning"><p>${chatCopy('openFirst')}</p><form method="dialog"><button class="primary">${t('close')}</button></form></dialog>`;
    const title=$('supportCaseBody').querySelector('.support-heading h2');
    const label=workspaceText('case')+' #'+ticket.id.slice(0,8).toUpperCase();
    if(title.textContent!==label)title.textContent=label;
    title.id='supportTicketTitle';
    title.title=ticket.id;
    $('supportClose').replaceWith(template.content.querySelector('.support-header-actions'));
    $('supportOpening').replaceWith(template.content);
    installCaseTabs(ticket);renderCaseActionLog(result.activity);
    const overviewTitle=$('supportCaseOverviewTitle'),storedTitle=String(ticket.title||'').trim();
    if(storedTitle&&title.textContent!==storedTitle){overviewTitle.textContent=storedTitle;overviewTitle.hidden=false;}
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
    state.developerRequest?.abort();
    state.stopWorkspaceWatch?.();
    clearTimeout(state.linkTimer);
    state.disposeDeveloper?.();
    releaseCaseDialog(state);
    state.companyPanel?.clear();
  }

  const developerPath=(state,suffix='/developer')=>ticketPath(state.ticket,suffix);
  const developerOptions=(items,prompt,label,value)=>'<option value="">'+esc(prompt)+'</option>'+items.map(item=>
    '<option value="'+esc(value(item))+'">'+esc(label(item))+'</option>').join('');
  const developerPayload=target=>({channel_id:target.channel_id,conversation_id:target.conversation_id});
  const developerRecipient=target=>target?.recipient_key||target?.conversation_id||'';
  function renderDeveloperHistory(host,pastHost,deliveries,sessions,chat,isCurrent,onReply){
    const scrollTop=host.scrollTop,pinned=host.scrollHeight-host.clientHeight-scrollTop<70;
    const opened=new Set([...pastHost.querySelectorAll('details[open]')].map(section=>section.dataset.chatSession));
    const grouped=new Map(sessions.map(session=>[session.id,[]]));
    const routes=new Map(sessions.map(session=>[session.id,{...session,provider:'connect'}]));
    for(const item of deliveries){
      const key=item.chat_id||'legacy';
      if(!grouped.has(key))grouped.set(key,[]);
      grouped.get(key).push(item);
    }
    const sessionMap=new Map(sessions.map(session=>[session.id,session]));
    const marker=(label,date,actor)=>date?'<div class="operator-message support-chat-marker" data-direction="system"><strong>'
      +esc(chatCopy(label))+'</strong>'+(actor?' · '+esc(actor):'')+'<time datetime="'+esc(date)+'">'+esc(i18n.date(date))+'</time></div>':'';
    const messages=[],attachments=new Map();
    const render=(key,items)=>{
      const route=routes.get(key);
      const mediaTypes={picture:'image',file:'document',image:'image',audio:'audio',video:'video',document:'document'};
      const rows=items.map(item=>({
        id:item.message_id,body:item.body,direction:item.direction,author_name:item.author_name,
        author_type:item.direction==='outgoing'?'employee':'participant',
        recipient_name:item.direction==='outgoing'?[route?.recipient_name,route?.recipient_phone].filter(Boolean).join(' · '):route?.channel_name,
        created_at:item.created_at,message_type:'text',
        external_id:item.external_id,source:'connect',media_filename:item.attachment_name,
        provider_message_id:item.provider_message_id,quoted_provider_message_id:item.quoted_provider_message_id,
        delivery_state:item.delivery_state
      }));
      messages.push(...rows);
      return rows.map((message,index)=>{
        const item=items[index],attachmentType=mediaTypes[item.media_type];
        const markup=window.tenantOperator?.messageMarkup?.([message],route||null,{readOnly:true,quoteItems:rows,
          canReply:row=>Boolean(onReply&&chat?.id===key&&row.provider_message_id)})||'';
        if(!route?.lead_id||!item.external_id||!attachmentType)return markup;
        attachments.set(String(item.message_id),{route,id:item.external_id});
        return markup+'<p class="support-chat-marker"><button class="outline" type="button" data-developer-attachment="'+esc(item.message_id)+'">'+
          esc(item.attachment_name||mediaTitle(attachmentType))+'</button><span role="status"></span></p>';
      }).join('');
    };
    const past=[...grouped].filter(([id])=>id!==chat?.id).map(([id,items])=>{
      const session=sessionMap.get(id),title=id==='legacy'?chatCopy('legacy'):chatCopy('previous');
      const openedAt=session?.opened_at||items[0]?.chat_opened_at;
      const developer=session?.recipient_name||'';
      return '<details data-chat-session="'+esc(id)+'" '+(opened.has(id)?'open':'')+'><summary>'+esc(title+(developer?' · '+developer:'')+(openedAt?' · '+i18n.date(openedAt):''))
        +'</summary>'+marker('started',openedAt,session?.opener_name)+render(id,items)+marker('ended',session?.closed_at,session?.closer_name)+'</details>';
    }).join('');
    const active=chat&&!chat.restricted?marker('started',chat.opened_at,chat.opener_name)+render(chat.id,grouped.get(chat.id)||[]):'';
    host.innerHTML='<div id="supportDeveloperCurrentHistory">'+active+'</div>';
    pastHost.innerHTML=past;
    for(const section of [...pastHost.querySelectorAll('[data-chat-session]'),...host.querySelectorAll('#supportDeveloperCurrentHistory')])
      window.tenantOperator?.syncMessageDays?.(section);
    const current=()=>isCurrent()&&host.isConnected&&!host.closest('[hidden]');
    window.tenantOperator?.bindHistoryMessages?.(host,messages,current);
    window.tenantOperator?.bindHistoryMessages?.(pastHost,messages,current);
    for(const button of [...host.querySelectorAll('[data-developer-attachment]'),...pastHost.querySelectorAll('[data-developer-attachment]')])button.onclick=()=>{
      if(!current())return;
      const {route,id}=attachments.get(button.dataset.developerAttachment);
      const query=scopedParams();query.set('lead_id',route.lead_id);query.set('channel_id',route.channel_id);
      query.set('conversation_id',route.conversation_id);query.set('message_id',id);
      void window.tenantDownloadAttachment?.(button,'/api/platform/crm/chat/attachment?'+query,button.nextElementSibling);
    };

    if(onReply){
      for(const button of host.querySelectorAll('#supportDeveloperCurrentHistory [data-reply-message]'))
        button.onclick=()=>{
          if(!current())return;
          const message=messages.find(item=>item.id===button.dataset.replyMessage);
          if(message)onReply(message);
        };
    }
    host.scrollTop=pinned?host.scrollHeight:scrollTop;
  }
  function watchCaseWorkspace(state){
    if(!activeTicket(state)||state.stopWorkspaceWatch||(!state.companyPanel&&!state.developerView))return;
    let timer,request;
    const current=()=>activeTicket(state)&&state.stopWorkspaceWatch===stop;
    function stop(){
      clearTimeout(timer);
      request?.abort();
      state.stopWorkspaceWatch=null;
    }
    async function watch(){
      if(!current())return;
      const view=state.developerView;
      if(document.hidden||state.developerRequest||view?.busy()){
        timer=setTimeout(watch,3000);
        return;
      }
      const controller=new AbortController();
      request=controller;
      const ready=()=>current()&&!controller.signal.aborted;
      const known=state.workspaceRevisions;
      let delay=1000;
      try{
        const query=scopedParams();
        query.set('watch','1');
        for(const key of workspaceRevisionFields)if(known[key]!=null)query.set(key,known[key]);
        const chatId=view?.chatId();
        if(chatId)query.set('chat_id',chatId);
        const data=await api(developerPath(state)+'?'+query,'GET',undefined,controller.signal);
        if(!ready())return;
        if(view)await view.update(data,controller.signal);
        if(!ready())return;
        if(data.company_revision!==known.company_revision){
          const refreshed=await state.companyPanel?.refreshActiveCompany();
          if(refreshed===false)return;
        }
        if(!ready())return;
        if(!view&&(data.revision!==known.revision||data.history_access_revision!==known.history_access_revision))
          state.developerWorkspace=null;
        state.workspaceRevisions=data;
      }catch(error){
        if(!ready())return;
        const denied=[401,403,404].includes(error.status);
        if(denied){
          state.developerWorkspace=null;
          state.companyPanel?.clear();
          if(state.companyHost)state.companyHost.textContent=error.message||t('noAccess');
          stop();
        }else delay=10000;
        view?.failed(error,denied);
      }finally{
        if(request===controller)request=null;
        if(current())timer=setTimeout(watch,delay);
      }
    }
    state.stopWorkspaceWatch=stop;
    timer=setTimeout(watch,1000);
  }

  async function showDeveloperPanel(state){
    if(!activeTicket(state)||state.disposeDeveloper||state.developerRequest)return;
    const host=$('supportDeveloperWorkspace'),request=new AbortController();
    const status=document.createElement('p');
    status.setAttribute('role','status');
    status.textContent=t('loading');
    host.replaceChildren(status);
    state.developerRequest=request;
    state.stopWorkspaceWatch?.();
    try{
      const query=scopedParams();
      query.set('workspace','1');
      const workspace=state.developerWorkspace||await api(developerPath(state)+'?'+query,'GET',undefined,request.signal);
      if(!activeTicket(state)||request.signal.aborted)return;
      if(workspace?.available)state.workspaceRevisions=workspace;
      mountDeveloperPanel(state,workspace);
    }catch(error){
      if(!activeTicket(state)||request.signal.aborted)return;
      status.textContent=error.message||t('error');
      const retry=document.createElement('button');
      retry.type='button';retry.className='outline';retry.textContent=openCaseRetryText();
      retry.onclick=()=>void showDeveloperPanel(state);
      host.append(retry);
    }finally{
      state.developerRequest=null;
      if(activeTicket(state))watchCaseWorkspace(state);
    }
  }

  function mountDeveloperPanel(state,workspace){
    if(!activeTicket(state))return;
    const host=$('supportDeveloperWorkspace');
    host.innerHTML=`
      <div class="support-history-actions">
        <button id="supportDeveloperLatest" type="button" class="outline" hidden>${chatCopy('latest')}</button>
        <button id="supportDeveloperEarlier" type="button" class="outline" hidden>${t('earlier')}</button>
      </div>
      <div id="supportDeveloperHistory" class="developer-chat-history" hidden></div>
      <form id="supportDeveloperComposer" class="support-developer-form" hidden>
        <div id="supportDeveloperRoute">
          <label>${tabText('developer')}<select id="supportDeveloperTarget"></select></label>
          <label>${chatCopy('source')}<select id="supportDeveloperSource"></select></label>
        </div>
        <p id="supportDeveloperChatRoute" hidden></p>
        <div id="supportDeveloperReply" hidden><span></span><button type="button" class="outline" aria-label="${t('cancel')}">×</button></div>
        <label><span id="supportDeveloperMessageLabel">${chatCopy('message')}</span><textarea class="support-case-text" id="supportDeveloperText" aria-label="${chatCopy('message')}" maxlength="4000" rows="3"></textarea></label>
        <div class="support-developer-actions">
          <div id="supportDeveloperMedia"></div>
          <button id="supportDeveloperAI" type="button" class="outline" aria-label="${developerAiCopy('title')}" title="${developerAiCopy('title')}" hidden>AI</button>
          <button id="supportDeveloperEnd" type="button" class="outline" hidden>${chatCopy('end')}</button>
          <button id="supportDeveloperSend" type="submit" class="primary" disabled>${t('send')}</button>
        </div>
      </form>
      <div id="supportDeveloperPastHistory"></div>
      <small id="supportDeveloperQuoteHint" hidden>${chatCopy('quote')}</small>
      <p id="supportDeveloperStatus" role="status">${esc(t('loading'))}</p>`;
    const input=$('supportDeveloperText'),select=$('supportDeveloperTarget'),source=$('supportDeveloperSource'),
      send=$('supportDeveloperSend'),end=$('supportDeveloperEnd'),ai=$('supportDeveloperAI'),
      composer=$('supportDeveloperComposer'),routeForm=$('supportDeveloperRoute'),status=$('supportDeveloperStatus'),
      history=$('supportDeveloperHistory'),pastHistory=$('supportDeveloperPastHistory'),earlier=$('supportDeveloperEarlier'),latest=$('supportDeveloperLatest'),
      hint=$('supportDeveloperQuoteHint'),mediaHost=$('supportDeveloperMedia'),
      chatRoute=$('supportDeveloperChatRoute'),messageLabel=$('supportDeveloperMessageLabel'),actions=send.parentElement,
      reply=$('supportDeveloperReply'),clearReply=reply.querySelector('button');
    const emoji=window.tenantDialogComposer?.mountEmoji(input,actions,'supportDeveloperEmoji',send);
    const current=()=>activeTicket(state)&&host.isConnected;
    const canChange=()=>state.ticket.support_update_allowed&&canOpenCaseDialog(state.ticket);
    const canWrite=()=>canChange()&&state.ticket.status!=='resolved';
    const originalDraft=String(state.ticket.original_description||'').slice(0,4000);
    const requestKey=chatId=>'tenant-support-developer:'+JSON.stringify([identity(member),state.ticket.id,chatId||'first']);
    let targets=[],chat=null,attempt=null,quote=null,starting=false,media=null,mediaKey='',mediaBusy=false;
    let busy=false,formatting=false,reading=false,loaded=workspace?.available===true,canStart=false,hasHistory=false;
    let renderedHistory='',readRevision=0,before='',nextBefore='',targetRevision=0,targetLoading=false;
    let sessions=[],deliveries=[],updatedWhileBrowsing=false;
    let revision=workspace?.revision,directoryRevision=developerDirectory?.revision;
    let historyAccessRevision=workspace?.history_access_revision,historyRefreshRequired=false;
    const draftKey=chatId=>requestKey(chatId)+':draft';
    function forgetAttempt(){
      if(attempt)try{sessionStorage.removeItem(requestKey(attempt.chat_id));}catch{}
      attempt=null;
    }
    function restoreAttempt(chatId){
      try{
        const saved=JSON.parse(sessionStorage.getItem(requestKey(chatId))||'null');
        if(saved?.request_id&&(saved.chat_id||null)===(chatId||null)){
          attempt=saved;input.value=saved.text;quote=saved.quote_id?{id:saved.quote_id}:null;
        }else input.value=developerDrafts.get(draftKey(chatId))??(chatId?'':originalDraft);
      }catch{}
    }
    restoreAttempt(null);
    const selection=()=>targets.find(item=>item.channel_id===source.value&&developerRecipient(item)===select.value);
    function pickSources(preferred){
      const choices=targets.filter(item=>developerRecipient(item)===select.value);
      source.innerHTML=developerOptions(choices,chatCopy('source'),item=>item.channel_name||'WhatsApp',item=>item.channel_id);
      source.value=choices.some(item=>item.channel_id===preferred)?preferred:choices.length===1?choices[0].channel_id:'';
    }
    function paintRecipients(){
      const selectedKey=select.value;
      const route=caseRoute(state.ticket),localKey=route.channel_id+':'+route.conversation_id;
      const recipients=(developerDirectory?.recipients||[]).filter(item=>item.recipient_key!==localKey);
      select.innerHTML=developerOptions(recipients,cardText(recipients.length?'choose':'noTargets'),
        item=>item.customer_name,developerRecipient);
      select.value=recipients.some(item=>item.recipient_key===selectedKey)?selectedKey:'';
      if(!select.value){targets=[];targetRevision++;targetLoading=false;pickSources();}
    }
    async function resolveRecipient(){
      const key=select.value,version=++targetRevision;
      targets=[];pickSources();
      targetLoading=!!key;
      status.textContent=key?t('loading'):'';
      repaint();
      if(!key)return;
      try{
        const query=scopedParams();query.set('recipient_key',key);
        const data=await api(developerPath(state)+'?'+query);
        if(!current()||version!==targetRevision)return;
        targets=(data.destinations||[]).filter(target=>developerRecipient(target)===key);
        pickSources();
        status.textContent=targets.length?'':cardText('noTargets');
      }catch(error){if(version===targetRevision){if([401,403,404].includes(error.status))revoke();failed(error);}}
      finally{if(version===targetRevision){targetLoading=false;repaint();}}
    }
    function useChat(active){
      if(chat?.id!==active?.id){
        if(formatting)status.textContent='';
        if(attempt&&!attempt.chat_id&&attempt.request_id===active?.id)forgetAttempt();
        attempt=null;quote=null;input.value='';
        restoreAttempt(active?.id||null);
      }
      chat=active;
    }
    state.disposeDeveloper=()=>{media?.dispose();media=null;emoji?.dispose();};
    function repaint(){
      if(!current())return;
      const canSend=canWrite()&&canStart&&!!chat&&!chat.restricted&&chat.can_send!==false;
      const first=canWrite()&&canStart&&!chat;
      const key=canSend&&chat.consultation_id&&chat.lead_id?chat.id:'';
      if(key!==mediaKey){
        mediaKey=key;media?.dispose();media=null;mediaBusy=false;
        if(key){
          media=window.tenantCaseChatMedia?.mount({host:mediaHost,member,leadId:chat.lead_id,
            consultation:{id:chat.consultation_id,case_id:state.ticket.id,destination_channel:chat.channel_id,
              destination_conversation:chat.conversation_id,case_media_enabled:true},
            isCurrent:()=>current()&&mediaKey===key,onBusy:value=>{mediaBusy=value;repaint();},
            onSent:()=>void refresh(true,'').catch(failed)});
        }
      }
      history.hidden=!hasHistory;
      hint.hidden=!canSend;
      earlier.hidden=!nextBefore;latest.hidden=!before&&!updatedWhileBrowsing;
      earlier.disabled=latest.disabled=busy||reading;
      end.hidden=!chat||!canChange()||!canStart;
      end.disabled=busy||!loaded;
      composer.hidden=!first&&!canSend&&end.hidden;
      composer.classList.toggle('operator-composer',Boolean(chat));
      actions.classList.toggle('operator-composer-actions',Boolean(chat));
      chatRoute.hidden=!chat||chat.restricted;
      chatRoute.textContent=chatRoute.hidden?'':[
        chat.channel_name||'WhatsApp',chat.recipient_name,chat.recipient_phone
      ].filter(Boolean).join(' · ');
      reply.hidden=!canSend||!quote;
      reply.querySelector('span').textContent=quote?[quote.author_name,quote.body].filter(Boolean).join(' · ')||chatCopy('message'):'';
      clearReply.disabled=busy||Boolean(attempt);
      messageLabel.hidden=Boolean(chat);
      input.hidden=Boolean(chat)&&!canSend;
      input.placeholder=chat?chatCopy('message'):'';
      routeForm.hidden=!!chat;
      send.hidden=Boolean(chat)&&!canSend;
      send.disabled=composer.hidden||busy||!loaded||mediaBusy||(!attempt&&(!input.value.trim()||(!chat&&(!selection()||starting))));
      send.textContent=attempt?cardText('check'):t('send');
      input.readOnly=busy||mediaBusy||!!attempt;
      ai.hidden=!canSend||accessCapabilities.support_case_ai!==true;
      ai.disabled=ai.hidden||formatting||input.readOnly||!input.value.trim();
      if(emoji){
        emoji.setDisabled(!canSend||input.readOnly);
        actions.querySelector('#supportDeveloperEmoji').hidden=!canSend;
      }
      select.disabled=!loaded||busy||!!attempt||select.options.length<=1;
      source.disabled=select.disabled||targetLoading||!targets.length;
    }
    function failed(error){if(current())status.textContent=chatError(error);}
    function revoke(){
      loaded=false;canStart=false;targets=[];targetRevision++;targetLoading=false;
      developerDrafts.delete(draftKey(chat?.id));developerDrafts.delete(draftKey(null));
      useChat(null);input.value='';attempt=null;history.replaceChildren();pastHistory.replaceChildren();paintRecipients();
      before='';nextBefore='';hasHistory=false;renderedHistory='';sessions=[];deliveries=[];
      repaint();
    }
    function paintHistory(data,{cursor='',merge=false}={}){
      useChat(data.active_chat||null);
      starting=data.starting_chat===true;canStart=data.can_start===true;
      if(merge&&before){updatedWhileBrowsing=true;repaint();return;}
      const mergeRows=(previous,incoming,key)=>[...new Map([...previous,...incoming].map(item=>[item[key],item])).values()];
      sessions=merge?mergeRows(sessions,data.sessions||[],'id'):(data.sessions||[]);
      deliveries=merge?mergeRows(deliveries,data.deliveries||[],'message_id').sort((a,b)=>
        String(a.created_at).localeCompare(String(b.created_at))||String(a.message_id).localeCompare(String(b.message_id))):(data.deliveries||[]);
      before=cursor;if(!merge){nextBefore=data.next_before||'';updatedWhileBrowsing=false;}
      hasHistory=!!(sessions.length||deliveries.length);
      const replyAllowed=canWrite()&&canStart&&chat&&!chat.restricted&&chat.can_send!==false;
      const signature=JSON.stringify([chat?.id,replyAllowed,sessions,deliveries]);
      if(renderedHistory!==signature){
        renderDeveloperHistory(history,pastHistory,deliveries,sessions,chat,current,replyAllowed?message=>{
          if(!current()||input.readOnly||send.hidden)return;
          quote=message;repaint();input.focus({preventScroll:true});
        }:null);
        renderedHistory=signature;
      }
      loaded=true;repaint();
    }
    async function refresh(force=false,cursor=before,sessionId=''){
      if((reading&&!force)||!current())return;
      const version=++readRevision;
      reading=true;repaint();
      try{
        const query=scopedParams();
        if(cursor)query.set('before',cursor);
        if(sessionId)query.set('chat_id',sessionId);
        const data=await api(developerPath(state)+'?'+query);
        if(current()&&version===readRevision)paintHistory(data,{cursor,merge:!!sessionId});
      }catch(error){
        if(current()&&version===readRevision&&[401,403,404].includes(error.status))revoke();
        throw error;
      }finally{if(version===readRevision){reading=false;repaint();}}
    }
    if(workspace?.available)state.developerView={
      busy:()=>busy,
      chatId:()=>chat?.id,
      failed(error,denied){if(denied)revoke();failed(error);},
      async update(data,signal){
        if(typeof data.can_start==='boolean'){canStart=data.can_start;repaint();}
        const accessChanged=data.history_access_revision!==historyAccessRevision;
        if(!busy&&(data.revision!==revision||accessChanged)){
          const sessionId=data.active_id||chat?.id;
          const lostActive=data.revision==='restricted';
          if(lostActive||historyRefreshRequired||(accessChanged&&hasHistory)){
            historyRefreshRequired=true;
            if(lostActive){
              targets=[];input.value='';attempt=null;quote=null;
              developerDrafts.delete(draftKey(chat?.id));
            }
            sessions=[];deliveries=[];before='';nextBefore='';
            history.replaceChildren();pastHistory.replaceChildren();renderedHistory='';hasHistory=false;
            await refresh(true,'');
            historyRefreshRequired=false;
          }else if(sessionId)await refresh(true,'',sessionId);
          else if(starting)await refresh(true,'');
          else{starting=data.starting_chat===true;repaint();}
          revision=data.revision;historyAccessRevision=data.history_access_revision;
        }
        if(data.directory_revision!==directoryRevision){
          const query=scopedParams();query.set('directory','1');
          const currentDirectory=await apiAt(endpoint,developerPath(state)+'?'+query,'GET',undefined,signal);
          if(!current()||signal.aborted)return;
          developerDirectory=currentDirectory;directoryRevision=currentDirectory.revision;
          targetRevision++;targets=[];targetLoading=false;select.value='';paintRecipients();repaint();
        }
      }
    };
    state.refreshDeveloper=()=>{
      const latest=developerDirectory?.revision;
      if(latest!==directoryRevision){
        directoryRevision=latest;
        select.value='';
      }
      paintRecipients();repaint();
    };
    async function perform(payload,delivery=false){
      if(busy||!current())return;
      busy=true;readRevision++;reading=false;repaint();status.textContent='';
      try{
        const result=await api(developerPath(state),'POST',payload);
        if(!current())return;
        if(delivery){
          if(result.request_id!==payload.request_id)throw Error(t('error'));
          if(result.state==='sent'||result.state==='blocked'){
            if(result.state==='sent'){developerDrafts.delete(draftKey(chat?.id));input.value='';quote=null;}
            forgetAttempt();
          }
          status.textContent=result.state==='sent'?cardText('sent'):
            result.state==='blocked'?result.error||cardText('notSent'):cardText('waiting');
        }else useChat(result.active_chat||null);
        await refresh(true,delivery?'':before);
      }catch(error){
        if(!current())return;
        if(delivery&&([400,403,404].includes(error.status)||['support_developer_chat_closed','support_developer_quote_unavailable'].includes(error.message)))forgetAttempt();
        if(error.message==='support_developer_quote_unavailable')quote=null;
        failed(error);
      }finally{busy=false;repaint();}
    }
    earlier.onclick=()=>void refresh(false,nextBefore).catch(failed);
    latest.onclick=()=>void refresh(false,'').catch(failed);
    input.oninput=()=>{
      const key=draftKey(chat?.id);
      developerDrafts.set(key,input.value);
      repaint();
    };
    input.onkeydown=event=>{
      if(chat&&!send.disabled&&event.key==='Enter'&&!event.shiftKey&&!event.altKey&&!event.ctrlKey
          &&!event.metaKey&&!event.isComposing&&event.keyCode!==229){
        event.preventDefault();composer.requestSubmit(send);
      }
    };
    ai.onclick=async()=>{
      if(!current()||ai.disabled||!chat)return;
      const chatId=chat.id,draft=input.value;
      formatting=true;repaint();status.textContent=developerAiCopy('working');
      try{
        const result=await api(ticketPath(state.ticket,'/description'),'POST',{
          request_id:crypto.randomUUID(),chat_id:chatId,description:draft.trim()
        });
        if(!current()||chat?.id!==chatId)return;
        if(input.value!==draft||input.readOnly){status.textContent=formatCopy('changed');return;}
        if(!result?.text?.trim())throw Error(t('error'));
        input.value=result.text;
        developerDrafts.set(draftKey(chatId),input.value);
        status.textContent=developerAiCopy('ready');
        if(state.activeTab==='developer')input.focus({preventScroll:true});
      }catch(error){if(current()&&chat?.id===chatId)failed(error);}
      finally{formatting=false;repaint();}
    };
    clearReply.onclick=()=>{quote=null;repaint();input.focus({preventScroll:true});};
    select.onchange=()=>void resolveRecipient();source.onchange=repaint;
    end.onclick=()=>{if(chat&&!end.disabled)void perform({action:'end',chat_id:chat.id});};
    composer.onsubmit=event=>{
      event.preventDefault();
      if(!current()||send.disabled)return;
      if(!attempt){
        const target=chat||selection();
        if(!target)return;
        attempt={...developerPayload(target),...(chat?{chat_id:chat.id,...(quote?{quote_id:quote.id}:{})}:{}),text:input.value.trim(),request_id:crypto.randomUUID()};
        try{sessionStorage.setItem(requestKey(attempt.chat_id),JSON.stringify(attempt));}
        catch{attempt=null;status.textContent=t('error');return;}
      }
      void perform(attempt,true);
    };
    paintRecipients();
    if(workspace?.available){paintHistory(workspace);status.textContent=attempt||starting?cardText('waiting'):'';
    }else{
      status.textContent=cardText('readOnly');
      repaint();
    }
  }



  async function showSavedDeveloperReply(state,replyId){
    const query=new URLSearchParams({case_id:state.ticket.id});
    const consultationApi=(path,method,data)=>apiAt(endpoint.replace(/support-tickets$/,'dialog-consultations'),path,method,data);
    const data=await consultationApi('/replies?'+query);
    const reply=(data.replies||[]).find(item=>item.id===replyId);
    if(!reply||!activeTicket(state)||state.activeTab!=='developer')return false;
    const article=document.createElement('article');article.className='support-message';article.tabIndex=-1;
    article.dataset.consultationReply=replyId;
    const author=document.createElement('strong'),message=document.createElement('p');
    const presentation=window.tenantConsultationPresentation;
    author.textContent=reply.author||tabText('developer');message.textContent=presentation?.body(reply)??reply.body??'';
    article.append(author,message);
    const original=presentation?.original?.(reply);if(original)article.append(original);
    const control=state.ticket.support_update_allowed&&window.tenantCaseConsultations?.replyHandledControl?.(reply,consultationApi,{
      current:()=>activeTicket(state)&&state.activeTab==='developer',failed:error=>notice(error.message||t('error'))
    });
    if(control)article.append(control);
    $('supportPanel-developer').append(article);article.focus();article.scrollIntoView?.({block:'center'});return true;
  }

  async function loadPublicLink(state){
    const host=$('supportPublicLink');
    if(!host||!activeTicket(state))return;
    const current=()=>activeTicket(state)&&host.isConnected;
    const manageable=member?.role==='owner'&&canOpenCaseDialog(state.ticket);
    const path=developerPath(state,'/developer-link');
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
    const item=result.focus_message,ticket=result.ticket;if(!item)return;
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
    const host=$('supportCaseFocusedAttachment');if(!host)return;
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
    const technical=document.createElement('details'),label=document.createElement('summary'),code=document.createElement('p');label.textContent=caseNotificationText('technical');code.textContent=context.reason_code;technical.append(label,code);card.append(technical);$('supportDetailNotice').after(card);return card;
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
    if($('supportResolveWarning')?.open||document.querySelector('#dealModal.show,#nativeDealModal.show,#nativeTaskModal.show,#nativeContactModal.show,#nativeEntityCard:is([data-type="deal"],[data-type="contact"]).show'))return;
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
  async function open(id,{focus='',pushRoute=false,notificationId='',replyId=''}={}){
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
    const query=caseActivityQuery();
    if(focus)query.set('message_id',focus);
    if(notificationId)query.set('notification_id',notificationId);
    try{
      const result=await api('/'+encodeURIComponent(id)+'?'+query,'GET',undefined,request.signal);
      if(!current())return false;
      if(String(result.ticket?.id).toLowerCase()!==String(id).toLowerCase())throw new Error(t('error'));
      if(notificationId&&!validNotificationContext(result.notification_context,id,notificationId))throw new Error('notification_context_invalid');
      renderDetail(result,notificationId||result.focus_message?'overview':replyId?'developer':undefined);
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
      const retry=()=>notificationId?openCaseNotification({ticketId:id,notificationId}):
        replyId?openNotification({ticketId:id,replyId}):open(id,{focus});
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
  async function openNotification({ticketId,replyId}={}){
    if(!member||!allowed()||typeof ticketId!=='string'||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(ticketId)||typeof replyId!=='string'||!replyId||replyId.length>200)return false;
    ticketId=ticketId.toLowerCase();const version=epoch,owner=identity(member);install();if(!$('supportDetailContent'))return false;
    directTicketKey=epoch+':'+ticketId+':';writeTicketRoute(ticketId,'',new URLSearchParams(location.search).get('support_ticket_id')===ticketId);
    window.tenantAppNavigate?.('support',false);
    if(version!==epoch||owner!==identity(member)||!allowed())return false;
    if(!await open(ticketId,{replyId}))return false;
    const replyUrl=new URL(location.href);replyUrl.searchParams.set('consultation_reply_id',replyId);history.replaceState(history.state,'',replyUrl.pathname+replyUrl.search+replyUrl.hash);
    const revision=detailRevision;
    const current=()=>version===epoch&&owner===identity(member)&&revision===detailRevision&&modalOpen&&selected===ticketId&&detailData?.activeTab==='developer'&&allowed();
    try{const shown=await showSavedDeveloperReply(detailData,replyId);if(!current())return false;if(shown)return true;
      if(!$('supportDetailNotice')?.textContent)notice(({ru:'Ответ разработчика недоступен в этом обращении.',az:'Tərtibatçı cavabı bu müraciətdə əlçatan deyil.',en:'The developer reply is unavailable in this case.'}[i18n.language]||'The developer reply is unavailable in this case.'));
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
  window.tenantSupportInbox={openNotification,openCaseNotification};
  function openDirectTicket(){
    if(!member||!allowed())return;
    const query=new URLSearchParams(location.search),id=(query.get('support_ticket_id')||'').toLowerCase(),focus=query.get('support_ticket_message_id')||'',notificationId=(query.get('notification_id')||'').toLowerCase();
    if(query.get('view')!=='support'||!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id))return;
    if(focus&&!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(focus))return;
    const key=notificationId?epoch+':'+id+':notification:'+notificationId:epoch+':'+id+':'+focus;if(directTicketKey===key)return;if(notificationId&&!notificationUuid(notificationId)){directTicketKey=key;install();notice(caseNotificationText('unavailable'));return;}
    install();if(!$('supportDetail'))return;
    directTicketKey=key;const replyId=query.get('consultation_reply_id');if(replyId&&!notificationId){void openNotification({ticketId:id,replyId});return;}void open(id,{focus,notificationId});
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
      if(syncAssignee)assignee.innerHTML=assigneeOptions(state.ticket.assigned_to);
      renderCaseStatus(state.ticket);
      if(save||!state.ticket.support_update_allowed)setDescriptionEditing(state,false);
      if(save){
        const description=$('supportDescription'),request=$('supportEmployeeRequest')?.querySelector('p');
        if(description)description.value=state.ticket.description||'';
        if(request)request.textContent=state.ticket.next_steps?.trim()||state.ticket.employee_request?.trim()||cardText('unknown');
        saveDraft(id);
      }
      void refreshCaseActivity(state);
      state.refreshDeveloper?.();
      void load();
    }catch(error){
      if(activeTicket(state)){
        $('supportPriority').value=state.ticket.priority||'normal';
        if(error.message==='support_developer_chat_open')$('supportResolveWarning').showModal();
        else notice(chatError(error));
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
  document.addEventListener('tenant-chat-open',event=>{
    const lead=event.detail.lead_id,version=epoch;if(!member||!allowed())return;
    const host=$('modalContent');if(!host||$('supportCreateFromChat')||event.detail.surface==='operator'||event.detail.surface==='native-deal')return;
    const button=document.createElement('button');button.type='button';button.className='outline';button.id='supportCreateFromChat';
    button.textContent=t('createTicket');button.title=t('createTicket');button.setAttribute('aria-label',t('createTicket'));
    (host.querySelector('.deal-chat-header')||host.querySelector('.deal-card-data-actions')||host).append(button);
    button.onclick=async()=>{if(button.disabled)return;button.disabled=true;try{const operator=await ensureManualCaseUI();if(version!==epoch||!button.isConnected)return;if(!operator.hasRight('support')||!operator.hasRight('dialogs'))throw Error(t('noAccess'));button.disabled=false;await operator.openManualCaseCreate({provider:'connect',lead_id:lead,...(event.detail.channel_id?{channel_id:event.detail.channel_id}:{}),...(event.detail.conversation_id?{conversation_id:event.detail.conversation_id}:{})},button,()=>version===epoch&&button.isConnected);}catch(error){if(version===epoch&&button.isConnected){button.disabled=false;notice(error.message);}}};

  });
  function clearSupport(){epoch++;listRevision++;detailRevision++;listSnapshot=null;listFlight=null;listDirty=false;lastListMarkup='';directTicketKey='';pendingQueueRoute=null;selected=null;disposeDetail();drafts.clear();developerDrafts.clear();developerDirectory=null;caseTabs.clear();rows=[];members=[];channels=[];nextOffset=null;
    if($('supportRows')){
      $('supportRows').replaceChildren();$('supportCount').textContent='';$('supportMore').hidden=true;
      activeAttentionCount=0;$('supportStatus').value='unresolved';$('supportSearch').value='';
      $('supportAssignee').value='';$('supportChannel').value='';filterOptions();updateAttentionButton();renderSlaSettings(null);
    }
    if($('supportDetail')){$('supportDetail').hidden=true;$('supportDetailContent')?.replaceChildren();if(modalOpen)document.body.style.overflow=bodyOverflow;modalOpen=false;$('supportInbox')?.removeAttribute('inert');returnFocus=null;}badge(0);notice('');
  }
  function curtain(on){
    supportAuthPending=on;
    for(const node of [$('view-support'),$('supportDetail')].filter(Boolean)){node.style.visibility=on?'hidden':'';node.toggleAttribute('inert',on);}
  }
  function profileChanged(data){
    const next=supportScope(data),changed=next!==lastSupportScope;
    accessCapabilities=data?.capabilities||{};member=data?.member||null;
    if(changed||member?.active===false)clearSupport();
    lastSupportScope=next;developerDirectory=data?.developer_directory||null;curtain(false);
    if(!changed&&detailData)queueMicrotask(()=>detailData?.refreshDeveloper?.());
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
    companyAuthPending=true;listRevision++;listFlight=null;curtain(true);
    detailData?.stopWorkspaceWatch?.();
  });
  document.addEventListener('tenant-auth-invalid',()=>{companyAuthPending=true;lastSupportScope='';member=null;accessCapabilities={};clearSupport();curtain(true);});
  document.addEventListener('tenant-profile',event=>{
    profileChanged(event.detail);
    companyAuthPending=false;
    mountCaseCompany(detailData);
    if(detailData?.activeTab==='developer')void showDeveloperPanel(detailData);
    watchCaseWorkspace(detailData);
  });
  document.addEventListener('tenant-view',event=>{if(event.detail.view==='support'){void load(false,{visit:true});openDirectTicket();}else if(modalOpen){closeTicketModal(true);if(new URLSearchParams(location.search).has('support_ticket_id'))writeTicketRoute('','',true);}});
  function markQueueChanged(){
    listDirty=true;listRevision++;listFlight=null;
    if(visible())void load();
  }
  document.addEventListener('tenant-support-changed',markQueueChanged);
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
