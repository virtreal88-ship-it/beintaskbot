/* Scoped, read-only related content. Actions reuse the tenant task workflow. */
(() => {
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const labels=()=>({ru:{tasks:'Задачи',notes:'Заметки',create:'Создать задачу',emptyTasks:'В загруженной части списка задач этой сделки нет.',emptyNotes:'Заметок нет.',loading:'Загружаем…',error:'Не удалось загрузить. Повторите открытие карточки.',limited:'Показана только загруженная часть списка.',chat:'Переписка'},az:{tasks:'Tapşırıqlar',notes:'Qeydlər',create:'Tapşırıq yarat',emptyTasks:'Yüklənmiş siyahıda bu sövdələşmənin tapşırığı yoxdur.',emptyNotes:'Qeyd yoxdur.',loading:'Yüklənir…',error:'Yükləmək mümkün olmadı. Kartı yenidən açın.',limited:'Siyahının yalnız yüklənmiş hissəsi göstərilir.',chat:'Yazışma'},en:{tasks:'Tasks',notes:'Notes',create:'Create task',emptyTasks:'No tasks for this deal in the loaded list.',emptyNotes:'No notes.',loading:'Loading…',error:'Could not load. Reopen the card to retry.',limited:'Only the loaded part of the list is shown.',chat:'Conversation'}}[window.tenantI18n?.language]||{tasks:'Tapşırıqlar',notes:'Qeydlər',create:'Tapşırıq yarat',emptyTasks:'Tapşırıq yoxdur.',emptyNotes:'Qeyd yoxdur.',loading:'Yüklənir…',error:'Yükləmə xətası',limited:'Yüklənmiş hissə',chat:'Yazışma'});
  const cardCopy={
    ru:{general:'Общее',data:'Данные',chat:'Чат',dialog:'Открыть диалог',noChat:'К сделке не привязан доступный диалог.',company:'Компания',pipeline:'Воронка',responsible:'Ответственный',description:'Описание',customer:'Клиент',deal:'Сделка',stage:'Стадия сделки',close:'Закрыть',contact:'Контакт',history:'История',amount:'Сумма',fields:'Сделка',send:'Отправить',compose:'Сообщение клиенту',customerMessage:'Клиент',operator:'Оператор',file:'Открыть файл',media:'Вложение'},
    az:{general:'Ümumi',data:'Məlumat',chat:'Söhbət',dialog:'Dialoqu aç',noChat:'Sövdələşməyə əlçatan dialoq bağlanmayıb.',company:'Şirkət',pipeline:'Satış xətti',responsible:'Məsul əməkdaş',description:'Təsvir',customer:'Müştəri',deal:'Sövdələşmə',stage:'Sövdələşmə mərhələsi',close:'Bağla',contact:'Əlaqə',history:'Tarixçə',amount:'Məbləğ',fields:'Sövdələşmə',send:'Göndər',compose:'Mesaj yazın',customerMessage:'Müştəri',operator:'Operator',file:'Faylı aç',media:'Qoşma'},
    en:{general:'Overview',data:'Details',chat:'Chat',dialog:'Open conversation',noChat:'There is no accessible conversation linked to this deal.',company:'Company',pipeline:'Pipeline',responsible:'Responsible employee',description:'Description',customer:'Customer',deal:'Deal',stage:'Deal stage',close:'Close',contact:'Contact',history:'History',amount:'Amount',fields:'Deal details',send:'Send',compose:'Message to customer',customerMessage:'Customer',operator:'Operator',file:'Open attachment',media:'Attachment'}
  };
  const copy=()=>cardCopy[window.tenantI18n?.language]||cardCopy.az;
  const detailsCopy=()=>({
    ru:{feed:'Лента',name:'Имя',phone:'Телефон',companyUnavailable:'Название компании недоступно',unassigned:'Не назначен',assigneeUnavailable:'Имя недоступно',emptyFeed:'Событий нет.',incoming:'Входящий звонок',outgoing:'Исходящий звонок',stageChange:'Смена этапа'},
    az:{feed:'Lent',name:'Ad',phone:'Telefon',companyUnavailable:'Şirkətin adı əlçatan deyil',unassigned:'Təyin edilməyib',assigneeUnavailable:'Ad əlçatan deyil',emptyFeed:'Hadisə yoxdur.',incoming:'Gələn zəng',outgoing:'Gedən zəng',stageChange:'Mərhələ dəyişikliyi'},
    en:{feed:'Activity',name:'Name',phone:'Phone',companyUnavailable:'Company name unavailable',unassigned:'Unassigned',assigneeUnavailable:'Name unavailable',emptyFeed:'No activity.',incoming:'Incoming call',outgoing:'Outgoing call',stageChange:'Stage changed'},
  }[window.tenantI18n?.language]||{feed:'Lent',name:'Ad',phone:'Telefon',companyUnavailable:'Şirkətin adı əlçatan deyil',unassigned:'Təyin edilməyib',assigneeUnavailable:'Ad əlçatan deyil',emptyFeed:'Hadisə yoxdur.',incoming:'Gələn zəng',outgoing:'Gedən zəng',stageChange:'Mərhələ dəyişikliyi'});
  const css=document.createElement('style');
  css.textContent=`
    :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal.deal-create-card){padding:0;overflow:hidden}
    :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal.deal-create-card)>.modal-card{position:relative;box-sizing:border-box;width:100%;height:var(--deal-viewport-height,100dvh);max-width:none!important;max-height:100dvh!important;margin:0;padding:0;border:0;border-radius:0!important;box-shadow:none;display:flex;flex-direction:column;overflow:hidden}
    #dealModal.show>.modal-card{animation:deal-slide-in 180ms ease-out}
    @keyframes deal-slide-in{from{transform:translateX(100%)}to{transform:none}}
    @media(prefers-reduced-motion:reduce){#dealModal.show>.modal-card{animation:none}}
    :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal.deal-create-card)>.modal-card>.modal-head{position:static;flex:none;display:flex;align-items:center;gap:10px;padding:9px 18px;margin:0;border-bottom:1px solid var(--line)}
    :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal.deal-create-card) :is(#modalContent,#nativeEntityBody,#nativeDealForm){flex:1;min-height:0;min-width:0;overflow:auto}
    .deal-conversation .deal-chat-identity{flex:1;min-width:0}
    .deal-conversation .deal-chat-identity h2{font-size:17px;margin:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .deal-conversation .modal-head .close{flex:none;min-width:44px;min-height:44px}
    .deal-conversation .deal-stage-bar{position:relative;flex:none;min-width:0;display:grid;gap:3px;margin:0 0 16px}
    .deal-conversation .deal-stage-trigger{display:flex;align-items:center;gap:9px;min-width:0;width:100%;color:var(--ink);font:inherit;background:var(--app-accent-soft,var(--paper));border:1px solid var(--line);border-radius:8px;padding:0 11px;min-height:44px}
    .deal-conversation .deal-stage-trigger:is(select){display:block}
    .deal-stage-trigger:is(button)::after{content:"";flex:none;width:6px;height:6px;border-right:1.5px solid;border-bottom:1.5px solid;transform:rotate(45deg);margin-bottom:3px}
    .deal-stage-trigger-label{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .deal-stage-bar>[role=status]{font-size:12px;color:var(--muted);overflow-wrap:anywhere}
    .deal-stage-bar>[role=status]:empty{display:none}
    .deal-stage-picker{position:absolute;z-index:60;top:100%;left:0;width:min(360px,calc(100vw - 24px));display:flex;align-items:start;padding:4px 0;box-sizing:border-box}
    .deal-stage-sheet{width:100%;max-width:520px;max-height:min(360px,55dvh);overflow:auto;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:14px;box-shadow:0 12px 40px #0003}
    .deal-stage-sheet header{display:flex;align-items:center;gap:10px;padding:14px;border-bottom:1px solid var(--line)}
    .deal-stage-sheet select{flex:1;min-width:0;max-width:100%;font:inherit;color:var(--ink);background:var(--card);border:0;min-height:44px}
    .deal-stage-sheet button{min-height:44px}.deal-stage-choice{display:flex;width:100%;align-items:center;gap:14px;text-align:left;background:none;color:var(--ink);border:0;border-bottom:1px solid var(--line);border-radius:0;font:inherit}
    .deal-stage-dot{height:16px;width:16px;border-radius:50%;flex:none;background:var(--stage-color,var(--brand))}.deal-stage-choice-name{flex:1;min-width:0;overflow-wrap:anywhere}
    #dealModal #modalContent.deal-card-layout,#nativeEntityCard[data-type=deal] #nativeEntityBody.deal-card-layout{display:flex;flex-direction:column;overflow:hidden}
    .deal-card-layout [hidden],.deal-conversation .deal-stage-picker[hidden]{display:none!important}
    .deal-card-tabbar{display:flex;align-items:center;gap:8px;min-width:0;flex:none;border-bottom:1px solid var(--line);padding-inline-end:12px}
    .deal-card-tabs{display:flex;align-items:stretch;gap:4px;padding:0 18px;min-width:0}
    .deal-card-tab-actions{margin-inline-start:auto;display:flex;align-items:center;min-width:0}
    .deal-card-tab-actions button{white-space:normal;min-height:32px}
    .deal-card-tab-actions [data-deal-support-action]{border:0!important;background:transparent;box-shadow:none;color:var(--brand);padding:5px 8px}
    .deal-card-tab-actions [data-deal-support-action]:hover{text-decoration:underline}
    #nativeDealModal.deal-create-card .modal-head{align-items:center;padding:9px 18px}
    #nativeDealModal.deal-create-card #nativeDealForm{display:flex;flex-direction:column}
    #nativeDealModal.deal-create-card .native-deal-fields{display:grid;grid-template-columns:minmax(0,1fr);gap:10px}
    #nativeDealModal.deal-create-card .native-deal-fields>label{display:grid;gap:4px}
    #nativeDealModal.deal-create-card .deal-create-fields-surface{display:grid;gap:10px;padding:12px;border:1px solid var(--line);border-radius:12px;background:var(--app-raised,var(--paper))}
    #nativeDealModal.deal-create-card .deal-create-fields-surface label{margin:0}
    #nativeDealModal.deal-create-card label:has(#nativeDealResponsible){grid-template-columns:minmax(96px,44%) minmax(0,1fr);align-items:center;padding-block:9px;border-block:1px solid var(--line);color:var(--muted)}
    #nativeDealModal.deal-create-card #nativeDealDescription{min-height:62px;height:62px}
    #nativeDealModal.deal-create-card .deal-create-date{display:grid;grid-template-columns:minmax(96px,44%) minmax(0,1fr);align-items:center;color:var(--muted);padding:2px 0 9px;border-bottom:1px solid var(--line)}
    #nativeDealModal.deal-create-card .deal-create-date output{color:var(--ink)}
    #nativeDealCreateCompany h3{font-size:inherit;font-weight:400;margin:0 0 5px}
    #nativeDealModal.deal-create-card .deal-card-main{background-image:radial-gradient(circle,color-mix(in srgb,var(--line) 65%,transparent) 1px,transparent 1.2px);background-size:18px 18px}
    #nativeDealModal.deal-create-card .deal-card-tabbar{background:transparent}
    #nativeDealModal.deal-create-card .native-deal-choice:not([hidden]){min-height:44px;padding:8px 12px}
    @media(max-width:420px){#nativeDealModal.deal-create-card label:has(#nativeDealResponsible){grid-template-columns:minmax(0,1fr)}}
    #nativeDealModal.deal-create-card .native-deal-fields>[hidden]{display:none!important}
    #nativeDealModal.deal-create-card .native-deal-create-title{flex:1;min-width:0;max-width:max(280px,36%);display:grid}
    #nativeDealModalTitle.visually-hidden{position:absolute;inline-size:1px;block-size:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
    #nativeDealModal.deal-create-card .native-deal-create-title .deal-title-input{width:100%;font-size:17px;font-weight:600}
    #nativeDealModal.deal-create-card [data-native-deal-label=createEmpty]{margin:0;padding:14px 16px}
    #nativeDealModal.deal-create-card .crm-modal-actions{margin:0;padding:0}
    #nativeDealModal.deal-create-card[data-crm-header] .crm-modal-actions{display:none}
    @media(max-width:899px){#nativeDealModal.deal-create-card .deal-card-main{display:none}#nativeDealModal.deal-create-card .native-deal-create-title{max-width:100%}}
    .deal-card-tabbar:has([data-deal-support-action])~.deal-linked-dialog [data-operator-create-ticket]{display:none}
    .deal-card-tabs button{border:0;background:none;color:var(--muted);font:inherit;border-radius:0;min-height:42px;max-width:100%;padding:4px 12px;white-space:normal}
    .deal-card-tabs button[aria-selected=true]{color:var(--brand);box-shadow:inset 0 -2px var(--brand);font-weight:600}
    .deal-card-tabs [data-deal-pane=data]{display:none}
    .deal-feed-case{padding:12px 14px}
    .deal-feed-case header{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
    .deal-feed-case-badge{border-radius:999px;padding:3px 8px;background:var(--app-accent-soft,var(--paper));color:var(--brand);font-size:12px;font-weight:650}
    .deal-feed-case a{min-width:0;overflow-wrap:anywhere;color:var(--app-accent,#007fbd);text-decoration:none;font-weight:600}
    .deal-feed-case a:hover{text-decoration:underline}
    .deal-feed-case p{margin:8px 0;color:var(--ink);white-space:pre-wrap;overflow-wrap:anywhere}
    .deal-feed-case small{color:var(--muted)}
    .deal-feed-case-status{display:block;color:var(--danger);font-size:12px}
    .deal-feed-action-entry{position:relative;padding-inline-end:42px}
    .deal-feed-action-entry>[data-related-task]{padding:0;border:0;box-shadow:none;background:transparent;width:100%;text-align:start;color:inherit}
    .deal-feed-menu{position:absolute;inset-inline-end:8px;top:7px;z-index:3}
    .deal-feed-menu[open]{z-index:12}
    .deal-feed-menu summary{list-style:none;cursor:pointer;display:grid;place-items:center;width:30px;height:29px;border-radius:7px;color:var(--muted)}
    .deal-feed-menu summary:hover,.deal-feed-menu[open] summary{background:var(--app-raised,var(--paper))}
    .deal-feed-menu-panel{min-width:176px;padding:4px;background:var(--card);border:1px solid var(--line);border-radius:9px;box-shadow:0 8px 22px #0002;position:absolute;inset-inline-end:0;top:100%;display:grid;gap:1px}
    .deal-feed-menu-panel button{width:100%;min-height:34px;padding:4px 9px;border:0;box-shadow:none;background:transparent;justify-content:flex-start;text-align:start;color:var(--ink);white-space:nowrap;font:inherit;font-size:13px}
    .deal-feed-menu-panel button:hover{background:var(--app-raised,var(--paper))}
    .deal-feed-menu-panel button.danger{color:var(--danger,#b42318)}
    .deal-feed-entry[data-feed-pinned]::before{content:'📌';position:absolute;inset-inline-end:43px;top:8px;font-size:12px}
    .deal-feed-entry[data-feed-linked]{outline:2px solid var(--brand);outline-offset:-2px}
    .deal-feed-case-menu{position:relative;margin-inline-start:auto}
    .deal-feed-case-menu summary{list-style:none;cursor:pointer;min-width:32px;min-height:28px;text-align:center;color:var(--muted)}
    .deal-feed-case-menu button{position:absolute;z-index:6;inset-inline-end:0;top:100%;white-space:nowrap;background:var(--card);color:var(--danger)}
    .deal-feed-case-status:empty{display:none}
    .deal-card-columns{flex:1;min-height:0;display:grid;grid-template-columns:minmax(285px,36%) minmax(0,1fr);padding:12px;gap:10px;background:var(--app-surface,var(--paper))}
    .deal-card-main{display:flex;flex-direction:column;min-height:0;min-width:0;overflow:hidden}
    .deal-card-layout :is(.deal-info-panel,.deal-card-main){margin:0;min-height:0;min-width:0;border:1px solid var(--line);border-radius:12px;background:var(--card);overscroll-behavior:contain}
    .deal-card-layout .deal-info-panel{overflow:auto;padding:16px}
    .deal-fields-grid{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;margin-block:0 14px}
    .deal-fields-grid label{display:grid;gap:5px;min-width:0}
    .deal-info-panel>h3,.deal-info-edit-grid>h3,.deal-info-panel .deal-data-block>h3{font-size:16px;font-weight:500;margin:0 0 10px}
    .deal-person:not(:empty){display:flex;align-items:center;gap:14px;min-width:0;margin:4px 0 14px;text-align:start}
    .deal-person-avatar{display:grid;place-items:center;width:36px;height:36px;flex:none;border-radius:50%;background:var(--app-accent-soft,#dceff8);color:var(--app-accent,#007fbd);font-size:15px;font-weight:700}
    .deal-person-copy{display:grid;gap:3px;min-width:0;overflow-wrap:anywhere}.deal-person-copy>strong{font-size:16px;color:var(--ink);font-weight:650}
    .deal-conversation .deal-detach-link{color:var(--app-accent,#007fbd);background:transparent!important;border:0!important;box-shadow:none!important;font:inherit;min-height:40px}
    .deal-conversation .deal-detach-link:hover:enabled{text-decoration:underline}
    .deal-conversation .deal-detach-link:focus-visible{outline:2px solid currentColor;outline-offset:1px}
    .deal-person-copy [data-deal-client-phone]{font-size:14px}.deal-person-email{margin-block:0 10px;color:var(--muted)}
    .deal-conversation .deal-entity-link-row button.deal-person{background:transparent!important;border:0!important;box-shadow:none!important}
    .deal-entity-link-row .deal-person{margin:0;flex:1;background:none;border:0;box-shadow:none;padding:2px 0}
    .deal-info-edit-grid .deal-entity-link[data-deal-entity-link=customer]:has(.deal-person)>.deal-entity-link-label{display:none}
    .deal-info-edit-grid>h3{margin:9px 0 0}
    .deal-info-metadata{border:1px solid var(--line);border-radius:12px;background:var(--app-raised,var(--paper));padding:4px 12px}
    .deal-info-metadata .deal-stage-picker-anchor{margin:8px 0;min-width:0}
    .deal-retained-data{margin-block-end:4px}
    .deal-retained-data :is(.deal-info-metadata>label,.deal-entity-link [role=status]){margin:0}
    .deal-retained-data .deal-info-metadata-row:has([data-deal-created-by]){padding-block:4px}
    .deal-retained-data .deal-budget-value output{box-sizing:border-box;min-height:34px;padding:4px 0 4px 6px;align-content:center}
    .deal-retained-data .deal-info-description-row textarea{resize:none}
    .deal-retained-data [data-deal-assignee] select{box-sizing:border-box;width:100%;height:36px;min-height:36px;padding-block:6px}
    .deal-retained-data .deal-retained-stage-status{display:block;margin-top:4px;color:var(--muted);font-size:12px;overflow-wrap:anywhere}
    .deal-retained-data .deal-retained-stage-status:empty{display:none}
    .deal-info-metadata-row,.deal-info-metadata label.deal-info-metadata-row{display:grid;grid-template-columns:minmax(82px,.75fr) minmax(0,1fr);gap:10px;align-items:center;padding:10px 0;border-top:1px solid var(--line);color:var(--muted);font-size:13px}
    .deal-info-metadata-row [data-deal-created-at],.deal-info-metadata-row>span:last-child{color:var(--ink);font-size:14px;overflow-wrap:anywhere}
    .deal-info-metadata label.deal-info-description-row{padding:10px 0;border-top:1px solid var(--line)}
    .deal-info-metadata textarea{min-height:84px}
    .deal-info-panel .deal-budget-block,.deal-info-panel .deal-company-bottom{margin-block:4px 12px}
    .deal-info-panel .deal-budget-block{display:grid;grid-template-columns:minmax(80px,.75fr) minmax(0,1fr);align-items:center;gap:10px;padding:4px 0 4px 10px;color:var(--muted)}
    .deal-info-panel .deal-info-metadata>.deal-budget-block{padding-inline-start:0}
    .deal-budget-value{display:flex;align-items:center;gap:4px;min-width:0;color:var(--ink)}
    .deal-budget-value--editable{display:grid;grid-template-columns:minmax(0,1fr) max-content;align-items:center;column-gap:10px;width:min(125px,100%);min-width:0;padding-inline-end:7px;border-bottom:1px solid transparent}
    .deal-budget-value--editable:focus-within{border-bottom-color:var(--deal-input-focus,var(--brand,#2261a4))}
    .deal-budget-value--editable input{box-sizing:border-box;width:100%;min-width:0;min-height:34px;background:transparent;color:var(--ink);font:inherit;text-align:end;font-variant-numeric:tabular-nums}
    .deal-budget-value--editable .deal-budget-currency{pointer-events:none}
    .deal-budget-value output{min-width:5ch;text-align:end;font-variant-numeric:tabular-nums}
    .deal-stage-combined{position:relative;display:grid;gap:3px;min-height:58px;padding:8px 33px 9px 12px;box-sizing:border-box;border:1px solid var(--line);border-radius:8px;background:var(--app-accent-soft,var(--paper));color:var(--ink)}
    .deal-stage-combined-trigger{position:absolute;inset:0;width:100%;padding:0;border:0;background:transparent;color:inherit;border-radius:inherit;cursor:pointer}
    .deal-stage-combined-trigger:disabled{cursor:default}
    .deal-stage-combined-trigger:not(:disabled)::after{content:'';position:absolute;right:19px;top:50%;width:7px;height:7px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:translateY(-75%) rotate(45deg)}
    .deal-stage-combined-trigger:focus{outline:0}
    .deal-stage-combined select[data-deal-stage-selection]{position:absolute;top:0;right:0;width:1px;height:1px;min-height:0;padding:0;opacity:0;pointer-events:none}
    .deal-stage-combined:focus-within{border-color:var(--deal-input-focus,#16477e);box-shadow:inset 0 0 0 .5px var(--deal-input-focus,#16477e)}
    .deal-stage-picker-anchor{position:relative}
    .deal-stage-menu{position:absolute;z-index:4;inset:calc(100% + 5px) 0 auto;max-height:min(42dvh,340px);overflow:auto;border:1px solid var(--line);border-radius:9px;background:var(--card);padding:4px;box-shadow:0 4px 18px #0001}
    .deal-stage-menu[hidden]{display:none!important}
    .deal-stage-menu-group + .deal-stage-menu-group{border-top:1px solid var(--line);margin-top:4px;padding-top:4px}
    .deal-stage-menu-heading{padding:7px 10px 5px;font-size:12px;color:var(--muted);font-weight:650}
    .deal-stage-menu button{display:grid;grid-template-columns:10px minmax(0,1fr) auto;align-items:center;gap:8px;width:100%;min-height:38px;text-align:start;padding:5px 10px;border-radius:6px;color:var(--ink);background:transparent;font:inherit;overflow-wrap:anywhere}
    .deal-stage-menu button:is(:hover,:focus-visible,[aria-selected=true]){background:var(--app-raised,var(--paper))}
    .deal-stage-menu button[aria-selected=true]{font-weight:650}
    #retainedDealStageOptions{inset-inline-start:auto;inset-inline-end:0;width:min(274px,calc(100vw - 32px));box-sizing:border-box}
    [data-retained-stage] #retainedDealStageOptions{width:min(274px,100%)}
    #retainedDealStageOptions button{grid-template-columns:minmax(0,1fr) auto 8px;min-height:34px;padding-block:4px}
    .deal-entity-link-label{display:block;margin-bottom:4px}
    .deal-person:not(:empty){display:flex;align-items:center;gap:14px;min-width:0;margin:4px 0 14px;text-align:start}
    .deal-person-avatar{display:grid;place-items:center;width:36px;height:36px;flex:none;border-radius:50%;background:var(--app-accent-soft,#dceff8);color:var(--app-accent,#007fbd);font-size:15px;font-weight:700}
    .deal-person-copy{display:grid;gap:3px;min-width:0;overflow-wrap:anywhere}.deal-person-copy>strong{font-size:16px;color:var(--ink);font-weight:650}
    .deal-conversation .deal-detach-link{color:var(--app-accent,#007fbd);background:transparent!important;border:0!important;box-shadow:none!important;font:inherit;min-height:40px}
    .deal-conversation .deal-detach-link:hover:enabled{text-decoration:underline}
    .deal-conversation .deal-detach-link:focus-visible{outline:2px solid currentColor;outline-offset:1px}
    .deal-person-copy [data-deal-client-phone]{font-size:14px}.deal-person-email{margin-block:0 10px;color:var(--muted)}
    .deal-conversation .deal-entity-link-row button.deal-person{background:transparent!important;border:0!important;box-shadow:none!important}
    .deal-entity-link-row .deal-person{margin:0;flex:1;background:none;border:0;box-shadow:none;padding:2px 0}
    .deal-entity-link-row{display:flex;position:relative;gap:6px;min-width:0}
    .deal-entity-linked{flex:1;min-width:0;text-align:start;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--app-accent,var(--brand))}
    .deal-entity-linked:not(:disabled):hover{text-decoration:underline}
    .deal-entity-link [role=status]:empty{display:none}
    .deal-entity-link [role=option]{display:block}
    .deal-company-from-contact{display:block;min-height:44px;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--app-raised,var(--paper));color:var(--muted);overflow-wrap:anywhere}
    .deal-entity-link input[type=search]{min-height:44px;flex:1;min-width:0;width:100%;padding:8px;border:1px solid var(--line);border-radius:8px}
    .deal-stage-menu .deal-stage-dot{width:8px;height:8px}
    .deal-stage-menu [aria-selected=false] .deal-stage-menu-mark{visibility:hidden}
    .deal-stage-combined-label{font-size:12px;color:var(--muted);overflow-wrap:anywhere}
    .deal-stage-combined-value{font-weight:650;overflow-wrap:anywhere}
    .deal-stage-position{height:3px;border-radius:3px;background:var(--line);overflow:hidden;margin-top:3px}
    .deal-stage-position>span{display:block;height:100%;background:var(--deal-selected-stage-color,var(--brand))}

    .deal-fields-grid :is(input,select,textarea){width:100%;min-width:0;min-height:44px;padding:9px 12px;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:8px;font:inherit}
    .deal-fields-grid [name=stage_id]{background:var(--app-accent-soft,var(--paper))}
    .deal-conversation .deal-chat-identity h2.deal-editable-heading{min-width:0;flex:1;display:block;overflow:visible;white-space:nowrap}
    :is(#dealModal,#nativeEntityCard) .deal-editable-heading .deal-heading-input{box-sizing:border-box;width:min(100%,var(--deal-title-width,100%));max-width:100%;min-width:0;padding:2px 5px;margin-inline-start:-5px;min-height:32px;font:inherit;font-weight:inherit;line-height:inherit;color:inherit;background:transparent!important;border:1px solid transparent!important;border-radius:8px;text-overflow:ellipsis;box-shadow:none!important;outline:none!important}
    :is(#dealModal,#nativeEntityCard) .deal-editable-heading .deal-heading-input:focus{background:var(--card)!important}
    :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal){
      --deal-input-focus:#16477e
    }
    html[data-app-theme=dark] :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal){
      --deal-input-focus:#38679d
    }
    :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal)
      :is(input:not([type=checkbox],[type=radio],[type=hidden],[data-deal-budget]),select,textarea):focus:not([readonly],[disabled]){
      border-color:var(--deal-input-focus)!important;outline:0!important;
      box-shadow:inset 0 0 0 .5px var(--deal-input-focus)!important
    }
    .deal-fields-grid textarea{min-height:95px;resize:vertical}
    .deal-fields-grid [disabled]{opacity:.65}
    .deal-stage-bar:has(+ section .deal-fields-grid){display:none}
    .deal-info-panel>h3{margin:0 0 12px;font-size:16px}
    .deal-info-panel,.deal-feed-panel,.deal-chat-history{scrollbar-width:thin;touch-action:pan-y;overscroll-behavior:contain}
    :is(.deal-info-panel,.deal-feed-panel,.deal-chat-history)::-webkit-scrollbar{width:6px}
    :is(.deal-info-panel,.deal-feed-panel,.deal-chat-history)::-webkit-scrollbar-thumb{background:var(--muted);border-radius:8px;min-height:40px}
    .deal-operator-company-entry:has(> :not(h3)){margin-bottom:18px}
    .deal-operator-company-entry:not(:has(> :not(h3))){display:none}
    .deal-operator-company-entry>h3{margin-bottom:9px}
    :is(#dealInfoPanel,#nativeDealInfoPanel) .deal-operator-company-entry>button{box-sizing:border-box;width:100%;min-height:44px;text-align:start;white-space:normal;overflow-wrap:anywhere}
    .deal-card-layout .chat-placeholder{display:flex;flex:1;min-height:0;min-width:0;flex-direction:column;overflow:hidden;padding:0;margin:0;border:0;border-radius:0}
    .deal-feed-panel{display:flex;flex-direction:column;flex:1;min-height:0;overflow:hidden}
    :is(.deal-card-layout,#taskFlowCard,#nativeTaskModal){--deal-paper-background:#f5f5f5}
    html[data-app-theme=dark] :is(.deal-card-layout,#taskFlowCard,#nativeTaskModal){--deal-paper-background:var(--card)}
    .deal-card-tabbar,.deal-feed-panel,.deal-linked-dialog,
    :is(#taskFlowCard,#nativeTaskModal)>.crm-modal-card,
    #taskFlowCard :is(#taskDetailTabs,.task-dialog-sources,.task-linked-dialog-content,
      .task-linked-dialog-content :is(.operator-chat-history,.operator-conversation-header,.operator-chat-main,.operator-accept-action,.dialog-source-tabs,.operator-dialog-shell.operator-dialog-loading)),
    .deal-linked-dialog-body :is(.deal-chat-history,.operator-chat-history,.operator-conversation-header,.operator-dialog-head,.deal-linked-transcript,
      .operator-chat-main,.operator-accept-action,.dialog-source-tabs,.dialog-note-form,.deal-chat-compose,.operator-dialog-shell.operator-dialog-loading){
      background-color:var(--deal-paper-background,#f5f5f5);
      background-image:radial-gradient(circle at 7px 7px,color-mix(in srgb,var(--muted) 16%,transparent) 1px,transparent 1.3px),
        radial-gradient(circle at 19px 19px,color-mix(in srgb,var(--muted) 10%,transparent) 1px,transparent 1.3px);
      background-size:26px 26px;
    }
    :is(#taskFlowCard,#nativeTaskModal).crm-modal>.crm-modal-card{
      background-color:var(--deal-paper-background,#f5f5f5)!important;
      background-image:radial-gradient(circle at 7px 7px,color-mix(in srgb,var(--muted) 16%,transparent) 1px,transparent 1.3px),
        radial-gradient(circle at 19px 19px,color-mix(in srgb,var(--muted) 10%,transparent) 1px,transparent 1.3px)!important;
      background-size:26px 26px!important;
    }
    :is(#taskFlowCard,#nativeTaskModal).crm-modal>.crm-modal-card :is(.modal-head,#taskDetailTabs,#taskFlowCardBody,#taskFlowCardActions,#taskAlternatePanel,#nativeTaskForm){
      background:transparent!important;
    }
    .deal-linked-dialog-body .operator-conversation-header .operator-dialog-head{background:transparent}
    .deal-linked-dialog-body .operator-dialog-loading .operator-dialog-skeleton-line{background:color-mix(in srgb,var(--muted) 12%,var(--deal-paper-background,#f5f5f5))}
    .deal-feed-scroll{min-height:0;flex:1;overflow:auto;overscroll-behavior:contain;padding:12px 16px}
    .deal-feed-compose{flex:none;margin:0 12px 12px;display:grid;gap:6px}
    .deal-feed-compose-input{display:grid;gap:8px;padding:10px 12px;border:1px solid var(--line);background:var(--card);border-radius:16px}
    .deal-feed-compose-due{margin-inline-end:auto;display:flex;align-items:center;gap:6px;flex-wrap:wrap;color:var(--muted);font-size:.88rem;max-width:100%}
    .deal-feed-compose-due[hidden]{display:none}
    .deal-feed-compose-due input{max-width:100%}
    .deal-feed-compose[hidden]{display:none}
    .deal-feed-compose-nav{display:flex;gap:12px}
    .deal-feed-compose-nav button{font:inherit;padding:4px 2px;color:var(--muted);border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent}
    .deal-feed-compose-nav [aria-pressed=true]{color:var(--ink);border-bottom-color:currentColor}
    .deal-conversation .deal-feed-compose-input textarea:is(:hover,:focus,:focus-visible),.deal-conversation .deal-chat-compose textarea:is(:hover,:focus,:focus-visible){border:0!important;outline:0!important;box-shadow:none!important}
    .deal-conversation .deal-feed-compose-input textarea,.deal-conversation .deal-chat-compose textarea{border:0!important;outline:0!important;box-shadow:none!important;resize:none}
    .deal-feed-compose-input:has(textarea:focus){border-color:var(--deal-input-focus,#16477e)}
    .deal-feed-note-open{display:block;text-align:start;width:100%;font:inherit;white-space:pre-wrap;color:inherit;background:none;border:0;padding:0}
    .deal-feed-note-edit{display:grid;gap:8px}
    .deal-feed-note-edit textarea{width:100%;min-height:80px;box-sizing:border-box}
    .deal-feed-note-edit [role=status]:empty{display:none}
    .deal-feed-compose textarea{box-sizing:border-box;display:block;width:100%;min-height:56px;resize:vertical;border:0;background:transparent;color:var(--ink);font:inherit;padding:6px}
    .deal-feed-compose-footer{display:flex;gap:8px;justify-content:flex-end;align-items:center;flex-wrap:wrap}
    .deal-feed-compose-footer [role=status]:empty{display:none}
    [data-deal-timeline]>.deal-feed-entry:not(.deal-feed-system){width:min(85%,100%);margin-inline-start:auto;border-radius:16px}
    [data-deal-timeline]>.deal-feed-system{width:100%;text-align:center;border:0;background:transparent;padding-block:3px}
    .deal-feed-system small{margin:0}
    .deal-feed-panel :is([data-related-tasks],[data-related-notes]):empty,.deal-feed-actions>section:empty{display:none}
    .deal-feed-panel:has([aria-busy=true]) [data-deal-timeline]>.deal-card-empty{display:none}
    .deal-feed-actions{display:flex;justify-content:flex-end;align-items:flex-start;flex-wrap:wrap;gap:8px}
    .deal-feed-actions>section{flex:0 1 auto;min-width:0}.deal-feed-actions header:empty{display:none}
    .deal-feed-entry{display:block;margin:8px 0}
    [data-related-task]:has(.deal-task-description){display:block;max-width:100%;white-space:normal;text-align:start}
    .deal-task-description{display:block;white-space:pre-wrap;overflow-wrap:anywhere}
    .deal-chat-header{display:none;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:10px;padding:11px 16px;min-width:0;border-bottom:1px solid var(--line);flex:none}
    .deal-chat-header:has(button:not([hidden])){display:flex}
    .deal-chat-header h3,.deal-data-block h3,.kommo-deal-section h3{margin:0;font-size:15px;font-weight:600;color:var(--ink)}
    .deal-chat-header button{white-space:normal}
    .deal-card-layout .deal-chat-history{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;padding:10px 16px}
    .deal-chat-history #chatRows{max-height:none;overflow:visible;margin:0}
    .deal-linked-dialog{display:flex;flex:1;min-height:0;min-width:0;flex-direction:column;overflow:hidden}
    .deal-linked-dialog-layout{display:grid;grid-template-columns:minmax(0,1fr);flex:1;min-height:0;min-width:0}
    .deal-linked-dialog[data-has-dialogues=true] .deal-linked-dialog-layout{grid-template-columns:clamp(155px,28%,280px) minmax(0,1fr)}
    .deal-linked-dialog-sidebar{display:flex;min-height:0;min-width:0;flex-direction:column;border-inline-end:1px solid var(--line)}
    .deal-linked-dialog-sidebar[hidden]{display:none}
    .deal-dialogues-heading h3{margin:0;padding:8px 4px;font-size:15px;font-weight:650}
    .deal-dialogues-heading{display:flex;flex:none;align-items:center;justify-content:space-between;gap:4px;padding-inline:8px}
    .deal-dialogues-heading .deal-dialogue-new{display:grid;place-items:center;width:40px;min-width:40px;min-height:40px;padding:0;border:0;background:transparent;box-shadow:none;color:var(--brand);font-size:24px}
    .deal-dialogues-heading .deal-dialogue-new[hidden]{display:none}
    .deal-dialogues-heading .deal-dialogue-new:hover{background:var(--app-raised,var(--paper))}
    .deal-linked-dialog-choices{min-height:0;overflow:auto;overscroll-behavior:contain;scrollbar-width:thin;padding:3px 8px 8px}
    .deal-dialogue-choice,.deal-linked-chat-header{display:flex;align-items:flex-start;gap:9px;text-align:start;min-width:0}
    .deal-dialogue-choice{width:100%;min-height:52px;padding:9px 7px;margin:0 0 3px;border:1px solid transparent;border-radius:9px;background:transparent;color:var(--ink);font:inherit}
    .deal-dialogue-choice:hover{background:var(--card)}
    .deal-dialogue-choice[aria-pressed=true]{border-color:color-mix(in srgb,var(--brand) 30%,var(--line));background:var(--app-accent-soft,color-mix(in srgb,var(--brand) 12%,var(--card)))}
    .deal-dialogue-choice:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}
    .deal-dialogue-avatar{display:grid;place-items:center;flex:none;width:30px;height:30px;border-radius:50%;background:var(--app-accent-soft,color-mix(in srgb,var(--brand) 13%,var(--card)));color:var(--brand);font-size:13px;font-weight:700}
    .deal-dialogue-identity{display:grid;gap:3px;min-width:0;overflow-wrap:anywhere}
    .deal-dialogue-identity strong{font-size:14px;line-height:1.25}
    .deal-dialogue-identity small{color:var(--muted);font-size:12px;line-height:1.3}
    .deal-linked-dialog-main{display:flex;flex:1;flex-direction:column;min-width:0;min-height:0;overflow:hidden}
    .deal-linked-chat-header{flex:none;align-items:center;padding:10px 12px;border-bottom:1px solid var(--line)}
    .deal-linked-chat-header[hidden],.deal-linked-dialog-back{display:none}
    .deal-linked-dialog-tools{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:0 8px}
    .deal-linked-dialog-tools:empty{display:none}
    .deal-linked-dialog-tools .deal-history-earlier,.deal-linked-dialog-body .operator-chat-scrollarea .operator-history-tools :is(#operatorEarlier,#operatorColleagueEarlier){background:transparent;border:0;box-shadow:none;color:var(--accent,#0088c6);font-size:.875rem;font-weight:600;margin:0;padding:2px 2px;min-height:28px}
    .deal-linked-dialog-body .operator-chat-scrollarea .operator-history-tools{padding:0 8px;border-bottom:0;box-shadow:none;background:transparent}
    .deal-linked-dialog:has(.deal-history-earlier) .deal-linked-transcript,
    .deal-linked-dialog-body .operator-chat-scrollarea .operator-history-tools:has(:is(#operatorEarlier,#operatorColleagueEarlier):not([hidden])) + .operator-chat-history{padding-block-start:4px}
    .deal-linked-dialog:has(.deal-history-earlier) .deal-linked-transcript > :first-child,
    .deal-linked-dialog-body .operator-chat-scrollarea .operator-history-tools:has(:is(#operatorEarlier,#operatorColleagueEarlier):not([hidden])) + .operator-chat-history > :first-child{margin-block-start:0}
    @media(pointer:fine){
      .deal-linked-dialog-tools .deal-history-earlier,
      .deal-linked-dialog-body #operatorConversationPane .operator-chat-scrollarea :is(#operatorEarlier,#operatorColleagueEarlier){min-height:24px;margin-block:0;padding-block:0;line-height:1.2}
      .deal-linked-dialog-body #operatorConversationPane .operator-history-tools #operatorCompanyPanelOpen{width:28px;min-width:28px;height:24px;min-height:24px;margin-block:0;padding:0;background:transparent}
      .deal-linked-dialog-body .operator-chat-scrollarea .operator-history-tools:not(:has(> :not([hidden]))){display:none}
    }
    .deal-linked-dialog-tools .deal-history-earlier:hover{text-decoration:underline}
    .deal-linked-transcript .operator-msg{max-width:84%;margin-block:7px}
    .deal-linked-dialog-tools [data-choose-dialogue]{color:var(--muted)}
    .deal-whatsapp-source:not([hidden]){display:flex;align-items:center;gap:6px 12px;flex-wrap:wrap;padding:6px 12px;border-bottom:1px solid var(--line);font-size:.85rem}
    .deal-whatsapp-source label{display:flex;align-items:center;gap:6px;flex-wrap:wrap;max-width:100%}
    .deal-whatsapp-source select{max-width:100%;min-height:34px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font:inherit}
    .deal-whatsapp-source [role=status]{color:var(--muted)}
    .deal-whatsapp-source [role=status]:empty{display:none}
    .deal-linked-dialog-body{display:flex;flex:1;min-height:0;min-width:0;overflow:hidden}
    .deal-linked-dialog-body .deal-linked-transcript{flex:1;padding:2px 12px 12px;overflow:auto}
    .deal-linked-dialog-body #operatorConversationPane{display:flex;flex:1;min-height:0;min-width:0;border:0;border-radius:0}
    .deal-linked-dialog-body [data-operator-back]{display:none!important}
    /* Shared deal dialogue surface: applies to normal and retained cards only. */
    .deal-card-layout .deal-linked-dialog{
      --deal-dialog-pane:color-mix(in srgb,#5c82a8 5%,var(--card));
      --deal-dialog-log:color-mix(in srgb,#6a98bf 13%,var(--card));
      --deal-dialog-dot:color-mix(in srgb,#6a98bf 24%,transparent);
      --deal-dialog-selected:color-mix(in srgb,#448de5 11%,var(--card));
      --deal-dialog-border:color-mix(in srgb,#448de5 42%,var(--line));
      --deal-dialog-out:color-mix(in srgb,#448de5 19%,var(--card));
      background:var(--card)
    }
    .deal-card-layout .deal-linked-dialog-sidebar{background:var(--deal-dialog-pane)}
    .deal-card-layout .deal-dialogues-heading{border-bottom:1px solid var(--line);padding-inline:12px}
    .deal-card-layout .deal-linked-dialog-choices{padding:8px}
    .deal-card-layout .deal-dialogue-choice{align-items:center;border-radius:12px;padding:9px 10px;gap:10px}
    .deal-card-layout .deal-dialogue-choice[aria-pressed=true]{
      background:var(--deal-dialog-selected);border-color:var(--deal-dialog-border);box-shadow:inset 3px 0 var(--brand)
    }
    .deal-card-layout .deal-dialogue-choice [data-deal-dialogue-channel]::before{
      content:'';display:inline-block;width:6px;height:6px;vertical-align:1px;margin-inline-end:6px;
      border-radius:50%;background:var(--brand)
    }
    .deal-card-layout .deal-linked-chat-header,
    .deal-card-layout .deal-linked-dialog-body :is(.operator-conversation-header,.operator-dialog-head){background:var(--card)}
    .deal-card-layout .deal-linked-chat-header .deal-dialogue-avatar{width:39px;height:39px;font-size:16px}
    .deal-card-layout .deal-linked-chat-header .deal-dialogue-identity{
      flex:1;grid-template-columns:minmax(0,1fr) minmax(0,max-content);align-items:center
    }
    .deal-card-layout .deal-linked-chat-header .deal-dialogue-identity>:not([data-deal-dialogue-channel]){grid-column:1}
    .deal-card-layout .deal-linked-chat-header [data-deal-dialogue-channel],
    .deal-card-layout .deal-linked-dialog-body .operator-client-source{
      padding:5px 9px;border-radius:20px;background:color-mix(in srgb,#886ed2 14%,var(--card));
      color:color-mix(in srgb,#886ed2 70%,var(--ink));font-weight:650
    }
    .deal-card-layout .deal-linked-chat-header [data-deal-dialogue-channel]{
      grid-column:2;grid-row:1 / span 2;max-width:min(28vw,150px);overflow-wrap:anywhere
    }
    .deal-card-layout .deal-linked-dialog-body :is(.deal-chat-history,.deal-linked-transcript,.operator-chat-history){
      background-color:var(--deal-dialog-log);
      background-image:radial-gradient(circle at 2px 2px,var(--deal-dialog-dot) 1px,transparent 1.2px);
      background-size:20px 20px;
    }
    .deal-card-layout .deal-linked-dialog-body :is(.deal-message,.operator-message)[data-direction=incoming]{
      background:var(--card);border-color:var(--deal-dialog-border);border-radius:13px 13px 13px 4px
    }
    .deal-card-layout .deal-linked-dialog-body :is(.deal-message,.operator-message)[data-direction=outgoing]{
      background:var(--deal-dialog-out);border-color:var(--deal-dialog-border);border-radius:13px 13px 4px 13px
    }

    .deal-linked-dialog-body .operator-chat-history{scrollbar-width:thin;touch-action:pan-y}
    .deal-linked-dialog-body .operator-chat-history::-webkit-scrollbar{width:6px}
    .deal-linked-dialog-body .operator-chat-history::-webkit-scrollbar-thumb{min-height:40px;border-radius:8px;background:var(--muted)}
    @supports selector(::-webkit-scrollbar-thumb){
      :is(.deal-info-panel,.deal-feed-panel,.deal-chat-history,.deal-linked-dialog-body .operator-chat-history){scrollbar-width:auto}
    }
    .deal-card-layout .deal-chat-compose{flex:0 1 auto;min-height:0;max-height:60%;overflow:auto;overscroll-behavior:contain;padding:8px 12px max(8px,env(safe-area-inset-bottom));border-top:1px solid var(--line)}
    .deal-card-layout .deal-chat-compose .operator-composer{display:grid;grid-template-columns:minmax(0,1fr);gap:8px;align-items:end;margin:0;padding:10px 12px;border:1px solid var(--line);border-radius:16px;background:var(--card)}
    .deal-card-layout .deal-chat-compose .operator-composer-actions{display:flex;align-items:center;justify-content:flex-end;gap:6px;flex-wrap:wrap}
    .deal-card-layout .deal-chat-compose textarea{width:100%;margin:0;padding:9px 6px;border:0;background:transparent;color:var(--ink);font:inherit;resize:none;max-height:min(160px,20dvh);overflow-y:auto!important;min-height:44px;min-width:0;box-sizing:border-box}
    .deal-card-layout #tcAiResult{min-width:0;overflow-wrap:anywhere}
    .deal-card-layout :is(.deal-card-empty,.deal-card-status){margin:0;padding:10px 0;color:var(--muted)}
    .deal-data-block+.deal-data-block{margin-top:18px}
    .deal-data-block dl{background:var(--app-raised,var(--paper));border:1px solid var(--line);border-radius:10px;margin:9px 0 0;padding:4px 12px}
    .deal-data-block dl div{display:grid;grid-template-columns:minmax(92px,.7fr) minmax(0,1fr);align-items:start;gap:10px;padding:9px 0;overflow-wrap:anywhere}
    .deal-data-block dl div+div{border-top:1px solid var(--line)}
    .deal-data-block dt{color:var(--muted);font-size:13px}.deal-data-block dd{margin:0;white-space:pre-wrap}
    .deal-card-data-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:15px}
    .deal-card-data-actions:empty{display:none}
    .kommo-customer-editor{display:grid;gap:8px}
    .kommo-customer-editor label{display:grid;gap:3px}
    .kommo-customer-editor input{max-width:100%;min-height:38px}
    .kommo-customer-editor [role=status]:empty{display:none}
    .deal-info-panel>details{margin-top:12px;overflow-wrap:anywhere}
    .deal-info-panel>details>summary{padding:8px 0;color:var(--brand);cursor:pointer}
    #nativeEntityCard.deal-conversation[data-type=deal] .crm-modal-actions{flex:none;margin:0;padding:8px 12px;border-top:1px solid var(--line)}
    #nativeEntityCard.deal-conversation[data-type=deal] .crm-modal-actions :is([hidden],[data-native-card-close]){display:none!important}
    #nativeEntityCard.deal-conversation[data-type=deal] .crm-modal-actions:not(:has(button:not([hidden],[data-native-card-close]))){display:none}
    #nativeEntityCard.deal-conversation[data-type=deal] [data-native-card-status][hidden]{display:none!important}
    .kommo-deal-section{min-width:0}.kommo-deal-section header{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}
    .kommo-related-card{display:block;box-sizing:border-box;width:100%;text-align:left;padding:12px;margin-top:9px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font:inherit;overflow-wrap:anywhere;white-space:pre-wrap}
    .kommo-related-card small{display:block;color:var(--muted);margin-bottom:5px;font-size:12px}
    .deal-card-layout .deal-message{display:flex;margin:9px 0}.deal-card-layout .deal-message[data-direction=outgoing]{justify-content:flex-end}
    .deal-card-layout .deal-message>div{box-sizing:border-box;min-width:0;max-width:min(90%,580px);background:var(--app-raised,var(--paper));border:1px solid var(--line);border-radius:11px;padding:9px 12px;overflow-wrap:anywhere}
    .deal-card-layout .deal-message[data-direction=outgoing]>div{background:var(--app-accent-soft,color-mix(in srgb,var(--brand) 9%,var(--card)))!important}
    .deal-message-meta{display:flex;flex-wrap:wrap;align-items:baseline;gap:3px 10px;font-size:12px;color:var(--muted);margin-bottom:4px}.deal-message-meta strong{color:var(--ink)}
    .deal-message [data-chat-body]{white-space:pre-wrap}.deal-message [data-chat-attachment] button{margin-top:6px}
    .deal-conversation .deal-support-caption{display:none}
    @media(min-width:900px){.deal-conversation .deal-support-caption{display:inline}}
    @media(max-width:899px){
      :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal.deal-create-card).deal-conversation>.modal-card{align-self:start;top:var(--deal-viewport-top,0px)}
      .deal-card-tabs{padding:0 8px}.deal-card-tabs button{box-sizing:border-box;flex:1;min-width:0;min-height:38px;font-size:13px;padding-inline:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      .deal-card-tabs [data-deal-pane=data]{display:block}
      .deal-card-columns{display:flex;flex-direction:column;padding:0;gap:0}
      .deal-card-layout :is(.deal-info-panel,.deal-card-main){flex:1;min-height:0;border:0;border-radius:0}
      .deal-info-panel>h3{display:none}
      .deal-card-layout .deal-info-panel{padding:12px}.deal-chat-header,.deal-card-layout .deal-chat-history{padding-inline:12px}
      .deal-linked-dialog-layout{display:flex;flex-direction:column}
      .deal-linked-dialog-sidebar{flex:1;border-inline-end:0}
      .deal-linked-dialog[data-dialog-selected=true] .deal-linked-dialog-sidebar{display:none}
      .deal-linked-dialog-back:not([hidden]){display:block;flex:none;align-self:flex-start;min-height:36px;margin:7px 12px 3px}
      .deal-linked-dialog-back::before{content:'‹';margin-inline-end:7px}
      .deal-linked-dialog[data-has-dialogues=true][data-dialog-selected=false] .deal-linked-dialog-main{flex:none}
      .deal-linked-dialog[data-has-dialogues=true][data-dialog-selected=false] .deal-linked-dialog-tools:has(>[data-choose-dialogue]:only-child){display:none}
      .deal-linked-dialog-tools [data-choose-dialogue]{display:none}
      #nativeEntityCard.deal-conversation[data-type=deal]:not(:has([data-deal-pane=data][aria-selected=true])) .crm-modal-actions{display:none}
      .deal-card-layout .deal-chat-compose textarea{font-size:16px}
      :is(#dealModal,#nativeEntityCard[data-type=deal],#nativeDealModal.deal-create-card)>.modal-card>.modal-head{gap:6px;padding:6px 8px}
      .deal-conversation .deal-stage-bar{max-width:40%;margin:0}
      .deal-stage-picker{position:fixed;left:12px;right:12px;width:auto}.deal-conversation .deal-stage-trigger{font-size:12px;padding-inline:7px}
      .deal-conversation .deal-chat-identity h2{font-size:15px;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;white-space:normal;overflow-wrap:anywhere}
    }

  `;
  document.head.append(css);
  const date=value=>{const d=new Date(typeof value==='number'?value*1000:value);return value&&!Number.isNaN(d.getTime())?d.toLocaleString():'';};
  const epoch=value=>Number.isFinite(value)?value*1000:Date.parse(value);
  const chosenStages=board=>{
    const hidden=new Set(board?.hidden_stage_keys||[]);
    return stage=>!hidden.has(String(stage.pipeline_id)+':'+String(stage.stage_id));
  };
  function activity(label,text,when){
    const node=document.createElement('article');node.className='kommo-related-card';
    const meta=document.createElement('small');meta.textContent=[label,date(when)].filter(Boolean).join(' · ');
    node.append(meta);
    if(text)node.append(document.createTextNode(text));
    return node;
  }
  const creationLabel=()=>({ru:'Дата создания',en:'Created at',az:'Yaradılma tarixi'})[window.tenantI18n?.language]||'Yaradılma tarixi';
  function budgetSaveError(code){
    const messages={
      ru:['На подключённом сервере сохранение бюджета ещё недоступно. Введённая сумма осталась в форме.','Сервер не подтвердил сохранение бюджета. Введённая сумма осталась в форме.'],
      en:['This server does not support saving the budget yet. The amount remains in the form.','The server did not confirm that the budget was saved. The amount remains in the form.'],
      az:['Bu serverdə büdcəni saxlamaq hələ mümkün deyil. Daxil etdiyiniz məbləğ formadadır.','Server büdcənin saxlanmasını təsdiqləmədi. Daxil etdiyiniz məbləğ formadadır.'],
    };
    const words=messages[window.tenantI18n?.language]||messages.az;
    return code==='budget_save_unavailable'?words[0]:code==='invalid_budget_receipt'?words[1]:'';
  }
  const budgetLabel=()=>({ru:'Бюджет',en:'Budget',az:'Büdcə'})[window.tenantI18n?.language]||'Büdcə';
  const creatorLabel=()=>({ru:'Создал',en:'Created by',az:'Yaradan'})[window.tenantI18n?.language]||'Yaradan';
  function creationDate(deal){
    const input=deal.created_at??deal.raw?.created_at;
    const timestamp=typeof input==='number'||typeof input==='string'&&/^[0-9]{1,13}$/.test(input)?Number(input):null;
    const time=timestamp!==null?new Date(timestamp<1e12?timestamp*1000:timestamp):new Date(input||'');
    if(!Number.isFinite(time.getTime()))return '';
    return new Intl.DateTimeFormat(({ru:'ru-RU',en:'en-GB',az:'az-AZ'})[window.tenantI18n?.language]||'az-AZ',
      {day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(time);
  }
  function personMarkup(name,phone){
    if(!name&&!phone)return '';
    const mark=[...String(name||'').trim()][0]?.toLocaleUpperCase()||'•';
    return '<span class="deal-person-avatar" aria-hidden="true">'+esc(mark)+'</span>'+
      '<span class="deal-person-copy"><strong data-deal-client-name>'+esc(name||copy().customer)+'</strong>'+
      (phone?'<span data-deal-client-phone>'+esc(phone)+'</span>':'')+'</span>';
  }
  function taskFeedDescription(task){
    const strip=value=>String(value??'').replace(/\n?\[CRM:[a-f0-9]{32}\]/gi,'').trim();
    if(typeof task.description==='string')return strip(task.description);
    return [task.text,task.task_text,task.raw?.text,task.raw?.description].filter(value=>typeof value==='string').map(strip).find(value=>value&&!/^tapşırıq$/iu.test(value))||'';
  }
  const taskFeedCreator=task=>[task.created_by_name,task.creator_name].find(name=>typeof name==='string'&&name.trim())?.trim()||'';
  function taskFeedActivity(task){
    const lang=window.tenantI18n?.language||'az';
    const words=({ru:['Задача создана','Срок','Описание не указано'],az:['Tapşırıq yaradıldı','Son tarix','Təsvir göstərilməyib'],en:['Task created','Due','No description']})[lang]||['Task created','Due','No description'];
    const description=taskFeedDescription(task);
    const due=date(task.due_at);
    const label=[words[0],taskFeedCreator(task)].filter(Boolean).join(' · ');
    const node=activity(label);
    if(due){
      const dueNode=document.createElement('span');
      dueNode.textContent=due;
      if(task.status==='open'&&task.completed!==true&&Date.parse(task.due_at)<Date.now()){
        dueNode.dataset.taskOverdue='';
        dueNode.style.color='var(--app-danger,var(--danger,#b42318))';
      }
      node.firstElementChild.append(' · '+words[1]+': ',dueNode);
    }
    if(description){
      const body=document.createElement('span');
      body.className='deal-task-description';body.textContent=description;node.append(body);
    }
    return node;
  }
  function retainedOverview(deal,c=copy()){
    const l=detailsCopy(),people=deal.offline_people;
    const contact=people?.contact||deal.linked_contact_preview;
    const name=contact?.display_name||contact?.name||deal.client_name_override||deal.contact_name;
    const phone=contact?.phone||(deal.client_phone_override??(deal.customer_local_fields?.includes('phone')?deal.contact_phone:deal.dialog_phone||(deal.contact_phone??deal.phone)));
    const assignee=deal.responsible_name||(deal.responsible_id?l.assigneeUnavailable:l.unassigned);
    const person=personMarkup(name,phone);
    const empty=({ru:'Клиент не привязан',en:'No linked customer',az:'Müştəri bağlanmayıb'})[window.tenantI18n?.language]||'Müştəri bağlanmayıb';
    return `<div class="deal-fields-grid deal-info-edit-grid deal-retained-data">
      <div data-deal-customer-read class="deal-entity-link" data-deal-entity-link="customer">
        <div class="deal-entity-link-row">${person?`<div class="deal-person">${person}</div>`:`<span class="sub">${esc(empty)}</span>`}</div>
      </div>
      <div class="deal-info-metadata">
        <div class="deal-stage-picker-anchor" data-retained-stage></div>
        <div class="deal-info-metadata-row"><span>${esc(c.responsible)}</span><span data-deal-assignee><select aria-label="${esc(c.responsible)}" name="responsible_id" disabled><option>${esc(assignee)}</option></select></span></div>
        ${deal.created_by_name?`<div class="deal-info-metadata-row"><span>${esc(creatorLabel())}</span><span data-deal-created-by>${esc(deal.created_by_name)}</span></div>`:''}
        <div class="deal-info-metadata-row"><span>${esc(creationLabel())}</span><span data-deal-created-at>${esc(creationDate(deal)||'—')}</span></div>
        <label class="deal-info-description-row">${esc(c.description)}<textarea readonly>${esc(deal.description||'')}</textarea></label>
        <div class="deal-budget-block"><span>${esc(budgetLabel())}</span><span class="deal-budget-value deal-budget-value--editable"><output data-deal-budget>${esc(deal.budget??deal.price??deal.amount??0)}</output><span class="deal-budget-currency" aria-hidden="true">₼</span></span></div>
      </div>
    </div><div class="deal-card-data-actions"></div>`;
  }
  function overview(deal,c=copy()){
    const l=detailsCopy();
    const block=(title,values,attribute='')=>{
      const fields=values.filter(([,value])=>value!==undefined&&value!==null&&value!=='');
      return fields.length?`<section class="deal-data-block" ${attribute}>${title?`<h3>${esc(title)}</h3>`:''}<dl>${fields.map(([label,value,track])=>`<div><dt>${esc(label)}</dt><dd ${track||''}>${esc(value)}</dd></div>`).join('')}</dl></section>`:'';
    };
    const company=deal.company_name||(deal.company_linked||deal.company_id?l.companyUnavailable:'');
    const assignee=deal.responsible_name||(deal.responsible_id?l.assigneeUnavailable:l.unassigned);
    const extra=(deal.detail_fields||[]).filter(({label})=>!['ttad_id','ttad_name','utm_campaign'].includes(String(label||'').trim().toLowerCase())).map(({label,value})=>[label,value]);
    const phone=deal.client_phone_override??(deal.customer_local_fields?.includes('phone')?deal.contact_phone:deal.dialog_phone||(deal.contact_phone??deal.phone));
    return block(c.company,[[c.company,company]],'data-deal-company-block')+
      '<div data-deal-customer-read><div class="deal-person">'+personMarkup(deal.client_name_override??deal.contact_name,phone)+'</div>'+
      (deal.contact_email?'<p class="deal-person-email">'+esc(deal.contact_email)+'</p>':'')+'</div>'+
      block(null,[[c.pipeline,deal.pipeline_name||'—','data-deal-pipeline'],
      [c.responsible,assignee,'data-deal-assignee'],[creatorLabel(),deal.created_by_name,'data-deal-created-by'],
      [creationLabel(),creationDate(deal)||'—','data-deal-created-at'],
      [c.description,deal.description,'data-deal-description-summary'],...extra],'data-deal-metadata-read')+
      '<section class="deal-budget-block" data-deal-budget-read><span>'+esc(budgetLabel())+'</span><span class="deal-budget-value"><output data-deal-budget>'+esc(deal.budget??deal.price??deal.amount??0)+'</output><span>₼</span></span></section>'+
      '<div class="deal-card-data-actions"></div>';
  }
  function layout({host,deal,sections,chat,stage,isCurrent,actions=[]}){
    const modal=host.closest('.modal'),head=modal.querySelector('.modal-head'),title=head.querySelector('h2'),closeButton=head.querySelector('.close'),c=copy();
    head.prepend(title);
    head.querySelectorAll('[data-deal-header-extra]').forEach(node=>node.remove());
    modal.classList.add('deal-conversation');
    title.textContent=deal.name||deal.title||c.deal;
    modal.querySelector('.modal-card').setAttribute('role','dialog');
    modal.querySelector('.modal-card').setAttribute('aria-modal','true');
    modal.querySelector('.modal-card').setAttribute('aria-labelledby',title.id);
    const identity=document.createElement('div');identity.className='deal-chat-identity';identity.dataset.dealHeaderExtra='';
    title.before(identity);identity.append(title);
    closeButton.setAttribute('aria-label',c.close);
    if(stage)stage.dataset.dealHeaderExtra='';
    const locale=detailsCopy(),tabs=document.createElement('div');tabs.className='deal-card-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',c.deal);
    const tabbar=document.createElement('div'),tabActions=document.createElement('div');
    tabbar.className='deal-card-tabbar';tabActions.className='deal-card-tab-actions';tabActions.dataset.dealTabActions='';
    tabbar.append(tabs,tabActions);
    const info=document.createElement('section');info.id=host.id==='modalContent'?'dealInfoPanel':'nativeDealInfoPanel';info.className='deal-info-panel';
    const infoTitle=document.createElement('h3');infoTitle.textContent=c.data;info.append(infoTitle);
    const companyHost=document.createElement('section');companyHost.className='deal-operator-company-entry deal-data-block';
    const companyTitle=document.createElement('h3');companyTitle.textContent=c.company;companyHost.append(companyTitle);
    const companyBlock=sections[0].node.querySelector('[data-deal-company-block]');
    if(companyBlock){companyBlock.querySelector('h3')?.remove();companyHost.append(companyBlock);}
    const columns=document.createElement('div');columns.className='deal-card-columns';
    const main=document.createElement('div');main.className='deal-card-main';
    if(!chat)chat=document.createElement('div');
    chat.id=host.id+'Conversation';
    chat.classList.add('chat-placeholder');
    const chatHeader=document.createElement('header');chatHeader.className='deal-chat-header';
    const history=document.createElement('div');history.className='deal-chat-history';
    const composer=document.createElement('div');composer.className='deal-chat-compose';composer.hidden=true;
    const rows=chat.querySelector('#chatRows');
    if(rows){history.append(rows);
      const field=chat.querySelector('#chatText');
      if(field)for(const [name,value] of [['border','0'],['outline','0'],['box-shadow','none'],['background','transparent']])field.style.setProperty(name,value,'important');
      composer.hidden=!chat.children.length;composer.append(...chat.children);}
    else{const status=document.createElement('p');status.className='deal-card-empty';status.textContent=c.noChat;history.append(status);}
    chat.replaceChildren(chatHeader,history,composer);
    const feed=document.createElement('section');feed.id=host.id+'Activity';feed.className='deal-feed-panel';
    const feedActions=document.createElement('div');feedActions.className='deal-feed-actions';
    const timeline=document.createElement('div');timeline.dataset.dealTimeline='';
    const empty=document.createElement('p');empty.className='deal-card-empty';empty.textContent=locale.emptyFeed;timeline.append(empty);
    const scroll=document.createElement('div');scroll.className='deal-feed-scroll';scroll.append(feedActions,timeline);
    const feedComposer=createFeedComposer(isCurrent);feed.append(scroll,feedComposer.form);
    for(const section of sections){
      section.node.dataset.dealPanel=section.key;
      if(section.key==='general'){info.append(section.node,companyHost);continue;}
      if(section.data){
        const menu=document.createElement('details'),summary=document.createElement('summary');
        summary.textContent=section.label;summary.dataset.dealTab=section.key;
        summary.onclick=()=>{if(!menu.open&&isCurrent())section.load?.();};
        menu.append(summary,section.node);info.append(menu);continue;
      }
      feedActions.append(section.node);
    }
    columns.append(info,main);
    const dialog=document.createElement('section');
    dialog.id=host.id+'LinkedDialog';dialog.className='deal-linked-dialog';
    const dialogueName=({ru:'Диалог',az:'Dialoq',en:'Dialogue'})[window.tenantI18n?.language]||'Dialoq';
    const parking=document.createElement('div');parking.hidden=true;parking.append(chat);
    main.append(parking,feed,dialog);
    host.classList.add('deal-card-layout');host.replaceChildren(columns);
    chatHeader.append(...actions);
    const panels={data:info,feed,dialog},names={data:c.data,feed:locale.feed,dialog:dialogueName};
    const mobileOrder=['data','feed','dialog'],desktopOrder=['feed','dialog'];
    const buttons=Object.fromEntries(mobileOrder.map(key=>{
      const button=document.createElement('button');button.type='button';button.textContent=names[key];button.title=names[key];button.dataset.dealPane=key;
      button.dataset.dealTab=key;button.id=host.id+'Tab'+key;button.setAttribute('role','tab');button.setAttribute('aria-controls',panels[key].id);
      button.onclick=()=>select(key);tabs.append(button);return [key,button];
    }));
    const media=window.matchMedia?.('(min-width:900px)');
    let selected='feed',feedStarted=false;
    function display(){
      const desktop=media?.matches===true;
      if(desktop&&selected==='data')selected='feed';
      info.hidden=!desktop&&selected!=='data';feed.hidden=selected!=='feed';dialog.hidden=selected!=='dialog';
      for(const key of mobileOrder){
        buttons[key].setAttribute('aria-selected',String(key===selected));buttons[key].tabIndex=key===selected?0:-1;
        panels[key].setAttribute('role',key==='data'&&desktop?'region':'tabpanel');
        panels[key].setAttribute('aria-labelledby',key==='data'&&desktop?infoTitle.id:buttons[key].id);
      }
      const tabHost=desktop?main:host;
      if(tabbar.parentNode!==tabHost)tabHost.prepend(tabbar);
      const stageHost=desktop?info:head;
      if(stage&&stage.parentNode!==stageHost)stageHost.insertBefore(stage,desktop?(info.querySelector('[data-deal-panel=general]')||companyHost):closeButton);
    }
    function select(key){
      if(!isCurrent())return;
      if(key===selected)return;
      const previous=selected;
      selected=key;display();
      dialog.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:key,previous}}));
      if(key==='feed')startFeed();
    }
    function startFeed(){
      if(feedStarted||!isCurrent()||!host.contains(feed))return;
      feedStarted=true;
      for(const section of sections)if(!section.data)section.load?.();
    }
    Promise.resolve().then(()=>{if(window.document?.body?.isConnected&&selected==='feed')startFeed();});
    tabs.onkeydown=event=>{
      const order=media?.matches?desktopOrder:mobileOrder,index=order.indexOf(selected);
      const next={ArrowLeft:(index+order.length-1)%order.length,ArrowRight:(index+1)%order.length,Home:0,End:order.length-1}[event.key];
      if(next===undefined)return;event.preventDefault();select(order[next]);buttons[order[next]].focus();
    };
    infoTitle.id=info.id+'Title';
    const viewport=window.visualViewport,modalCard=modal.querySelector('.modal-card');
    const size=()=>{
      if(!media?.matches&&viewport?.scale===1){
        modalCard.style.setProperty('--deal-viewport-height',viewport.height+'px');
        modalCard.style.setProperty('--deal-viewport-top',viewport.offsetTop+'px');
      }else{
        modalCard.style.removeProperty('--deal-viewport-height');
        modalCard.style.removeProperty('--deal-viewport-top');
      }
    };
    const syncTitleWidth=()=>{
      if(!media?.matches){identity.style.removeProperty('--deal-title-width');return;}
      const width=info.getBoundingClientRect().width;
      if(width>0)identity.style.setProperty('--deal-title-width',width+'px');
    };
    const titleWidthObserver=typeof ResizeObserver==='function'?new ResizeObserver(syncTitleWidth):null;
    titleWidthObserver?.observe(info);
    const resize=()=>{display();size();syncTitleWidth();};
    media?.addEventListener?.('change',resize);viewport?.addEventListener('resize',size);viewport?.addEventListener('scroll',size);
    const observer=new MutationObserver(()=>{
      if(host.contains(columns))return;
      observer.disconnect();titleWidthObserver?.disconnect();media?.removeEventListener?.('change',resize);viewport?.removeEventListener('resize',size);viewport?.removeEventListener('scroll',size);
      if(!host.querySelector('.deal-card-columns')){
        modalCard.style.removeProperty('--deal-viewport-height');modalCard.style.removeProperty('--deal-viewport-top');
      }
      if(!host.querySelector('.deal-card-tabs'))host.classList.remove('deal-card-layout');
      if(modal.id==='nativeEntityCard'&&modal.dataset.type!=='deal'){
        if(identity.contains(title))head.prepend(title);
        identity.remove();stage?.remove();modal.classList.remove('deal-conversation');
      }
    });
    observer.observe(host,{childList:true});
    resize();
    const feedSource=modal.id==='dealModal'?'kommo':'native',feedDealId=String(deal.kommo_lead_id??deal.id??'');
    const feedIdentity=window.tenantTaskFlow?.identity?.()||{};
    const pinKey=feedIdentity.expected_tenant_id&&feedIdentity.expected_user_id&&feedDealId?
      ['crm:deal-feed-pins',feedIdentity.expected_tenant_id,feedIdentity.expected_user_id,feedSource,feedDealId].join(':'):'';
    let pinned=new Set();
    try{const saved=pinKey&&JSON.parse(localStorage.getItem(pinKey)||'[]');if(Array.isArray(saved))pinned=new Set(saved.filter(x=>typeof x==='string').slice(0,100));}catch{}
    const requestedFeed=(()=>{try{const q=new URL(location.href).searchParams;return q.get('feed_tenant')===feedIdentity.expected_tenant_id&&q.get('feed_deal')===feedDealId&&q.get('feed_source')===feedSource?q.get('feed_entry'):null;}catch{return null;}})();
    const feedNotice=document.createElement('span');feedNotice.setAttribute('role','status');feedActions.append(feedNotice);
    function feedMenu(row,key,{edit,remove}={}){
      const words=({ru:['Действия','Изменить','Закрепить','Открепить','Копировать ссылку','Удалить','Ссылка скопирована','Не удалось выполнить действие'],
        en:['Actions','Edit','Pin','Unpin','Copy link','Delete','Link copied','Action failed'],
        az:['Əməliyyatlar','Dəyişdir','Bərkit','Ayır','Linki kopyala','Sil','Link kopyalandı','Əməliyyat alınmadı']})[window.tenantI18n?.language]||
        ['Əməliyyatlar','Dəyişdir','Bərkit','Ayır','Linki kopyala','Sil','Link kopyalandı','Əməliyyat alınmadı'];
      row.dataset.feedItem=key;row.classList.add('deal-feed-action-entry');
      const popup=document.createElement('details'),trigger=document.createElement('summary'),panel=document.createElement('div');
      popup.className='deal-feed-menu';trigger.textContent='⋯';trigger.setAttribute('aria-label',words[0]);panel.className='deal-feed-menu-panel';
      popup.append(trigger,panel);row.append(popup);
      const option=(label,icon,run,destructive=false)=>{
        if(!run)return null;
        const b=document.createElement('button');b.type='button';b.className=destructive?'danger':'';
        const glyph=document.createElement('span');glyph.textContent=icon;glyph.setAttribute('aria-hidden','true');b.append(glyph,'  ',label);
        b.onclick=async()=>{popup.open=false;if(!isCurrent())return;feedNotice.textContent='';try{await run();}catch{if(isCurrent())feedNotice.textContent=words[7];}};
        panel.append(b);return b;
      };
      option(words[1],'✎',edit);
      let pin;
      const sync=()=>{const on=pinned.has(key);row.toggleAttribute('data-feed-pinned',on);if(pin)pin.lastChild.textContent='  '+words[on?3:2];};
      pin=option(words[2],'♧',pinKey?()=>{
        const next=new Set(pinned);if(next.has(key))next.delete(key);else{if(next.size>=100)next.delete(next.values().next().value);next.add(key);}
        localStorage.setItem(pinKey,JSON.stringify([...next]));pinned=next;sync();place(row);
      }:null);
      option(words[4],'↗',pinKey?async()=>{
        const url=new URL(location.pathname,location.origin);
        url.search=new URLSearchParams({view:'deals',lang:window.tenantI18n?.language||'az',feed_tenant:feedIdentity.expected_tenant_id,feed_source:feedSource,feed_deal:feedDealId,feed_entry:key});
        await navigator.clipboard.writeText(url.href);feedNotice.textContent=words[6];
      }:null);
      option(words[5],'♜',remove,true);
      popup.onkeydown=e=>{if(e.key==='Escape'&&popup.open){e.stopPropagation();e.preventDefault();popup.open=false;trigger.focus();}};
      popup.name='deal-feed-actions-'+host.id;sync();
      return popup;
    }
    function place(node){
      const score=n=>pinned.has(n.dataset.feedItem)?0:1;
      const before=Array.from(timeline.children).find(other=>other!==empty&&other!==node&&
        (score(other)>score(node)||score(other)===score(node)&&Number(other.dataset.dealWhen)>Number(node.dataset.dealWhen)));
      timeline.insertBefore(node,before||null);return before;
    }
    const pendingTaskDetails=[],currentTaskFeedRows=new WeakMap();
    let taskDetailsActive=0,taskDetailsRequested=0;
    function loadTaskDetails(){
      const flow=window.tenantTaskFlow;
      while(taskDetailsActive<2&&pendingTaskDetails.length&&isCurrent()){
        const {button,item}=pendingTaskDetails.shift(),source=item.source||'native',scope=flow.capture();
        taskDetailsActive++;
        void (async()=>{
          try{
            const result=await flow.read(source,{task_id:String(item.id)},scope);
            const task=result?.task;
            if(!button.isConnected||!isCurrent()||!flow.current(scope)||result.source!==source||
                result.sources?.find(access=>access.source===source)?.view!==true||String(task?.id)!==String(item.id))return;
            if(currentTaskFeedRows.get(button)===item)updateTaskEntry(button,task);
          }catch{
            // Access failure is not evidence that the task has no description.
          }finally{taskDetailsActive--;loadTaskDetails();}
        })();
      }
    }
    function updateTaskEntry(button,task){
      const previous=currentTaskFeedRows.get(button);
      if(!previous||!button.isConnected||!isCurrent()||String(task.id)!==String(previous.id)||task.source&&task.source!==previous.source)return;
      const updated={...previous,...task,source:previous.source,created_by_name:taskFeedCreator(task)||taskFeedCreator(previous),description:typeof task.description==='string'?taskFeedDescription(task):taskFeedDescription(task)||taskFeedDescription(previous)};
      currentTaskFeedRows.set(button,updated);
      button.replaceChildren(...taskFeedActivity(updated).childNodes);
    }
    function taskEntry(button,item,when,edit,remove){
      item={...item,source:item.source||'native'};
      currentTaskFeedRows.set(button,item);
      button.addEventListener('tenant-confirmed-deal-task',event=>updateTaskEntry(button,event.detail));
      const row=document.createElement('article');row.className='kommo-related-card';row.append(button);
      feedMenu(row,'task:'+(item.source||'native')+':'+item.id,{edit,remove});entry(row,when);
      const flow=window.tenantTaskFlow;
      if(!taskFeedDescription(item)||!taskFeedCreator(item)){
        if(flow?.read&&flow.capture&&flow.current&&taskDetailsRequested<20){
          taskDetailsRequested++;
          pendingTaskDetails.push({button,item});
          loadTaskDetails();
        }
      }
    }
    function entry(node,when){
      node.classList.add('deal-feed-entry');
      node.dataset.dealWhen=String(epoch(when)||0);
      const nearEnd=scroll.scrollHeight-scroll.scrollTop-scroll.clientHeight<56;
      const before=place(node);empty.hidden=true;
      if(requestedFeed&&node.dataset.feedItem===requestedFeed){node.dataset.feedLinked="";select("feed");requestAnimationFrame(()=>node.isConnected&&node.scrollIntoView?.({block:"nearest"}));}
      if(nearEnd&&!feed.hidden&&!before)scroll.scrollTop=scroll.scrollHeight;
    }
    const eventsSeen=new Set(), noteRows=new Map(), noteCreation=new Map(), localNoteTimes=new Map(), legacyNoteEvents=new Map();
    function reconcileLegacyNoteHeadings(){
      // Older responses omit note_id. Only match a single local note and a
      // single creation event in the same second within this exact deal.
      const bySecond=value=>{const time=epoch(value);return Number.isFinite(time)?Math.floor(time/1000):null;};
      for(const [eventId,event] of legacyNoteEvents){
        const second=bySecond(event.when);
        if(second===null||[...legacyNoteEvents.values()].filter(item=>bySecond(item.when)===second).length!==1)continue;
        const candidates=[...localNoteTimes].filter(([,when])=>bySecond(when)===second);
        if(candidates.length!==1)continue;
        const [id]=candidates[0],row=noteRows.get(id);
        if(!row||noteCreation.has(id))continue;
        row.firstChild.replaceChildren(...Array.from(event.meta.childNodes,node=>node.cloneNode(true)));
        event.row.remove();
        noteCreation.set(id,event);
        noteCreation.delete(eventId);
      }
    }
    function events(rows=[]){
      if(!isCurrent())return;
      const eventLang=window.tenantI18n?.language||'az';
      const names=({ru:{note_created:'Примечание добавлено',note_edited:'Примечание изменено',note_deleted:'Примечание удалено',stage_changed:'Этап изменён',created:'Сделка создана',responsible_changed:'Ответственный изменён',task_created:'Задача создана',responsible:'Ответственный'},
        en:{note_created:'Note added',note_edited:'Note edited',note_deleted:'Note deleted',stage_changed:'Stage changed',created:'Deal created',responsible_changed:'Assignee changed',task_created:'Task created',responsible:'Assignee'},
        az:{note_created:'Qeyd əlavə edildi',note_edited:'Qeyd dəyişdirildi',note_deleted:'Qeyd silindi',stage_changed:'Mərhələ dəyişdirildi',created:'Sövdələşmə yaradıldı',responsible_changed:'Məsul şəxs dəyişdirildi',task_created:'Tapşırıq yaradıldı',responsible:'Məsul şəxs'}})[eventLang];
      for(const event of rows){
        const label=names?.[event.kind];
        if(!label||!event.id||eventsSeen.has(event.id))continue;
        eventsSeen.add(event.id);
        const row=document.createElement('div');row.className='kommo-related-card deal-feed-system';row.dataset.dealEvent=event.kind;
        const meta=document.createElement('small'),time=document.createElement('time');
        const transition=event.kind==='stage_changed'&&typeof event.stage_from==='string'&&event.stage_from&&typeof event.stage_to==='string'&&event.stage_to
          ?event.stage_from+' → '+event.stage_to:'';
        meta.textContent=[label,transition,event.actor,event.responsible?names.responsible+': '+event.responsible:''].filter(Boolean).join(' · ');
        if(event.created_at&&epoch(event.created_at)){
          time.dateTime=new Date(epoch(event.created_at)).toISOString();
          time.textContent=date(event.created_at);meta.append(' · ',time);
        }
        row.append(meta);
        if(event.kind==='note_created'){
          const noteId=String(event.note_id||event.id),saved=noteRows.get(noteId);
          const creation={row,meta,when:event.created_at};
          noteCreation.set(noteId,creation);
          if(!event.note_id)legacyNoteEvents.set(noteId,creation);
          if(saved){saved.firstChild.replaceChildren(...Array.from(meta.childNodes,node=>node.cloneNode(true)));continue;}
        }
        entry(row,event.created_at);
      }
    }

    function note(item,mutate,{local=false,allowRemove=true}={}){
      if(!item?.id||noteRows.has(String(item.id)))return;
      const words=({ru:{note:'Примечание',save:'Подтвердить',remove:'Удалить',cancel:'Отмена',confirm:'Удалить это примечание из CRM?',failed:'Примечание не изменено. Обновите ленту и проверьте результат.'},
        en:{note:'Note',save:'Confirm',remove:'Delete',cancel:'Cancel',confirm:'Remove this note from CRM?',failed:'Could not confirm the change. Refresh the feed and check.'},
        az:{note:'Qeyd',save:'Təsdiqlə',remove:'Sil',cancel:'Ləğv et',confirm:'Qeyd CRM-dən silinsin?',failed:'Dəyişiklik təsdiqlənmədi. Lenti yeniləyin.'}})[window.tenantI18n?.language];
      const copy=words||{note:'Qeyd',save:'Təsdiqlə',remove:'Sil',cancel:'Ləğv et',confirm:'Qeyd silinsin?',failed:'Dəyişiklik təsdiqlənmədi'};
      const row=activity(copy.note,'',item.created_at);row.classList.add('kommo-note-card');row.dataset.noteId=item.id;
      const meta=row.firstChild,noteId=String(item.id);let value=item;
      const creation=noteCreation.get(noteId);
      if(creation){meta.replaceChildren(...Array.from(creation.meta.childNodes,node=>node.cloneNode(true)));creation.row.remove();}
      function reset(focus=false){
        const editable=value.editable===true&&value.revision&&mutate;
        const summary=document.createElement(editable?'button':'span');
        summary.textContent=value.text;
        if(editable){summary.type='button';summary.className='deal-feed-note-open';summary.onclick=()=>edit();}
        const menu=row.querySelector(":scope>.deal-feed-menu");row.replaceChildren(meta,summary);if(menu)row.append(menu);if(focus)summary.focus();
      }
      function edit(removeImmediately=false){
        if(!isCurrent())return;
        const form=document.createElement('form');form.className='deal-feed-note-edit';
        const field=document.createElement('textarea');field.value=value.text;field.required=true;field.maxLength=10000;field.setAttribute('aria-label',copy.note);
        const bar=document.createElement('div');bar.className='deal-feed-compose-footer';
        const status=document.createElement('span');status.setAttribute('role','status');
        const mk=(label,type)=>{const b=document.createElement('button');b.type=type;b.textContent=label;b.className=type==='submit'?'primary':'outline';return b;};
        const save=mk(copy.save,'submit'),remove=mk(copy.remove,'button'),cancel=mk(copy.cancel,'button');
        cancel.onclick=()=>reset(true);remove.dataset.feedNoteRemove="";remove.onclick=()=>{if(allowRemove&&confirm(copy.confirm))void change(true);};
        form.onsubmit=event=>{event.preventDefault();if(field.value.trim())void change(false);};
        bar.append(status,cancel);if(allowRemove)bar.append(remove);bar.append(save);form.append(field,bar);const menu=row.querySelector(":scope>.deal-feed-menu");row.replaceChildren(meta,form);if(menu)row.append(menu);field.focus();
        let busy=false;
        if(removeImmediately===true){if(confirm(copy.confirm))void change(true);else reset(true);}
        async function change(deleting){
          if(busy||!isCurrent())return;
          const text=field.value.trim();
          busy=true;[field,save,remove,cancel].forEach(el=>el.disabled=true);
          try{
            const result=await mutate({action:deleting?'delete_note':'edit_note',id:value.id,revision:value.revision,...(deleting?{}:{text})});
            if(!isCurrent())return;
            if(deleting&&result.deleted===value.id){noteRows.delete(noteId);localNoteTimes.delete(noteId);row.remove();const original=noteCreation.get(noteId);if(original)entry(original.row,original.when);empty.hidden=timeline.children.length>1;}
            else if(!deleting&&result.note?.id===value.id&&result.note.text===text&&result.note.revision){value=result.note;reset(true);}
            else throw Error('invalid_note_receipt');
            if(!deleting)window.tenantCrmSaveFeedback?.saved();
          }catch{if(isCurrent())status.textContent=copy.failed;}
          finally{busy=false;[field,save,remove,cancel].forEach(el=>el.disabled=false);}
        }
      }
      reset();
      feedMenu(row,'note:'+noteId,{edit:value.editable===true&&value.revision&&mutate?edit:undefined,
        remove:allowRemove&&value.editable===true&&value.revision&&mutate?()=>edit(true):undefined});
      noteRows.set(noteId,row);if(local)localNoteTimes.set(noteId,item.created_at);entry(row,item.created_at);
    }
    const calls=new Map();
    function chatCalls(messages,reset){
      if(reset){for(const node of calls.values())node.remove();calls.clear();}
      for(const message of messages){
        if(!message.external_id||!['call','call_in','call_out','call_missed','call_rejected','call_observed'].includes(message.message_type)||calls.has(message.external_id))continue;
        const label=message.direction==='outgoing'||message.message_type==='call_out'?locale.outgoing:locale.incoming;
        const node=activity(label,message.body,message.happened_at);
        calls.set(message.external_id,node);entry(node,message.happened_at);
      }
      empty.hidden=timeline.children.length>1;
    }
    return {dialog,chat,history,composer,entry,note,events,reconcileLegacyNoteHeadings,chatCalls,companyHost,feedComposer,select,taskEntry};
  }
  function createFeedComposer(current){
    const lang=window.tenantI18n?.language;
    const c=({ru:{task:'Задача',note:'Примечание',taskHint:'Описание задачи',noteHint:'Текст примечания',due:'Срок',save:'Подтвердить'},az:{task:'Tapşırıq',note:'Qeyd',taskHint:'Tapşırığın təsviri',noteHint:'Qeydin mətni',due:'Son tarix',save:'Təsdiqlə'},en:{task:'Task',note:'Note',taskHint:'Task description',noteHint:'Note text',due:'Due',save:'Confirm'}})[lang]||{task:'Tapşırıq',note:'Qeyd',taskHint:'Tapşırığın təsviri',noteHint:'Qeydin mətni',due:'Son tarix',save:'Təsdiqlə'};
    const form=document.createElement('form'),nav=document.createElement('div'),footer=document.createElement('div'),status=document.createElement('span'),input=document.createElement('textarea'),submit=document.createElement('button');
    form.className='deal-feed-compose';nav.className='deal-feed-compose-nav';footer.className='deal-feed-compose-footer';
    for(const [name,value] of [['border','0'],['outline','0'],['box-shadow','none'],['background','transparent']])input.style.setProperty(name,value,'important');
    status.setAttribute('role','status');input.rows=2;input.required=true;submit.type='submit';submit.className='primary';
    const box=document.createElement('div'),dueLabel=document.createElement('label'),due=document.createElement('input');
    box.className='deal-feed-compose-input';
    dueLabel.className='deal-feed-compose-due';dueLabel.append(c.due,due);due.type='datetime-local';
    footer.append(dueLabel,status,submit);box.append(input,footer);form.append(nav,box);
    const handlers={},drafts={},messages={},controls={};
    let mode,busy=false,chosen=false;
    const local=value=>{const d=new Date(value);return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);};
    function validInput(){return !!handlers[mode]?.canSubmit?.()||!!input.value.trim()&&(mode!=='task'||!!due.value);}
    function render(){
      form.hidden=!mode;
      if(!mode)return;
      for(const key of ['note','task','case']){
        controls[key].hidden=!handlers[key];controls[key].disabled=busy;
        controls[key].setAttribute('aria-pressed',String(mode===key));
      }
      const handler=handlers[mode],hint=handler.hint||c[mode+'Hint'];
      if(!busy)input.value=handler.pendingText?.()??drafts[mode]??'';
      input.placeholder=hint;input.setAttribute('aria-label',hint);input.maxLength=mode==='case'?1000:mode==='task'?3500:10000;
      input.disabled=busy||!!handler.pendingText?.();dueLabel.hidden=mode!=='task';
      const pendingDue=handler.pendingDue?.();
      if(!busy&&mode==='task')due.value=pendingDue?local(pendingDue):drafts.due||'';
      due.disabled=busy||mode!=='task'||!!pendingDue;
      due.required=mode==='task';
      submit.disabled=busy||!validInput();
      submit.textContent=c.save;
      if(busy)submit.dataset.saving='true';else delete submit.dataset.saving;
      status.textContent=messages[mode]||'';
    }
    for(const key of ['note','task','case']){
      const button=document.createElement('button');button.type='button';button.textContent=c[key]||'';button.dataset.feedMode=key;
      button.onclick=()=>{if(!busy&&handlers[key]){chosen=true;mode=key;render();if(!input.disabled)input.focus();}};
      controls[key]=button;nav.append(button);
    }
    input.oninput=()=>{chosen=true;drafts[mode]=input.value;submit.disabled=!validInput();};
    due.oninput=()=>{chosen=true;drafts.due=due.value;submit.disabled=!validInput();};
    form.onsubmit=async event=>{
      event.preventDefault();if(busy||!mode||!current())return;
      const key=mode,value=input.value.trim();
      if(!validInput())return;
      const deadline=due.value;
      busy=true;messages[key]='';render();
      try{
        const result=await handlers[key].submit(value,deadline);
        if(result?.clear){drafts[key]='';if(key==='task')drafts.due='';}
        messages[key]=result?.message||'';
      }catch(error){messages[key]=error.message;}
      finally{busy=false;if(form.isConnected)render();}
    };
    render();
    return {form,register(key,handler){handlers[key]=handler;if(handler.title)controls[key].textContent=handler.title;if(!mode||key==='note'&&!chosen&&!busy)mode=key;render();}};
  }
  let activeContactPopup,activeStagePopup;
  document.addEventListener('pointerdown',event=>{
    const stage=activeStagePopup;
    if(stage&&(!stage.anchor.isConnected||!stage.anchor.contains(event.target)))stage.close();
    const popup=activeContactPopup;
    if(!popup)return;
    if(!popup.row.isConnected){activeContactPopup=null;return;}
    if(!popup.row.contains(event.target))popup.close();
  },true);
  function mountDealLinks(editor,{api,identity,current,initial,initialContact=null,saveLink,mayLink={},open,changed,companyAfter=null}){
    const c=copy(),locale=window.tenantI18n?.language;
    const text=({ru:{customer:'Клиент',detach:'Открепить',clientSearch:'Имя или номер клиента',companySearch:'Найти компанию',empty:'Ничего не найдено',unavailable:'Карточка недоступна',failed:'Связь не сохранена',create:'Создать клиента'},en:{customer:'Customer',detach:'Unlink',clientSearch:'Customer name or phone',companySearch:'Find company',empty:'No results',unavailable:'Record unavailable',failed:'Link was not saved',create:'Create customer'},az:{customer:'Müştəri',detach:'Ayır',clientSearch:'Müştərinin adı və ya nömrəsi',companySearch:'Şirkət axtar',empty:'Nəticə tapılmadı',unavailable:'Kart əlçatan deyil',failed:'Əlaqə saxlanılmadı',create:'Müştəri yarat'}})[locale]||{customer:c.customer,detach:'Ayır',clientSearch:'Müştəri axtar',companySearch:'Şirkət axtar',empty:'Nəticə tapılmadı',unavailable:'Kart əlçatan deyil',failed:'Əlaqə saxlanılmadı',create:'Müştəri yarat'};
    const root=params=>new URLSearchParams({...Object.fromEntries(new URLSearchParams(identity)),...params});
    const ignoredCompany=editor.fields.company_id;
    const companyHost=document.createElement('div'),companyLabel=document.createElement('span'),companyOutput=document.createElement('output');
    companyHost.className='deal-entity-link';companyHost.dataset.dealEntityLink='company';
    companyLabel.className='deal-entity-link-label';companyLabel.textContent=c.company;companyLabel.id=editor.fields.title.getAttribute('form')+'CompanyLabel';
    companyOutput.className='deal-company-from-contact';companyOutput.setAttribute('aria-labelledby',companyLabel.id);
    companyOutput.setAttribute('aria-disabled','true');
    const noCompany=({ru:'Не указана',en:'Not set',az:'Təyin edilməyib'})[locale]||'Təyin edilməyib';
    companyOutput.textContent=noCompany;
    ignoredCompany.replaceChildren(new Option('',String(initial.company_id||'')));ignoredCompany.hidden=true;
    ignoredCompany.parentElement.replaceWith(companyHost);companyHost.append(companyLabel,companyOutput,ignoredCompany);
    const metadata=companyAfter||editor.fields.description.closest('.deal-info-metadata');
    if(metadata){
      companyHost.classList.add('deal-company-bottom');
      metadata.after(companyHost);
    }
    for(const key of ['contact_id']){
      const customer=true,kind='customer',label=text.customer;
      const field=editor.fields[key],host=document.createElement('div');
      host.className='deal-entity-link';host.dataset.dealEntityLink=kind;
      field.parentElement.replaceWith(host);
      field.hidden=true;field.tabIndex=-1;
      let ref=String(initial[key]||''),record=null,serial=0,busy=false,timer;
      let snapshot=ref&&String(initialContact?.id)===ref?initialContact:null;
      const setValue=id=>{field.replaceChildren(new Option('',id));field.value=id;};
      const endpoint='/api/platform/crm/native/'+(customer?'contacts':'companies');
      const editAllowed=()=>mayLink[kind]!==false;
      async function load(){
        const id=ref,generation=++serial;
        if(String(record?.id)!==id)record=null;
        if(String(snapshot?.id)!==id)snapshot=null;
        companyOutput.textContent=record?.company_name||snapshot?.company_name||noCompany;render();
        if(!id)return;
        try{
          const result=await api(endpoint+'/'+encodeURIComponent(id)+'?'+root());
          if(!current()||generation!==serial||id!==ref)return;
          const row=customer?result.data:result.company;
          record=String(row?.id)===id?row:null;snapshot=null;
          companyOutput.textContent=record?.company_name||noCompany;render();
        }catch(error){
          if(current()&&generation===serial&&id===ref&&[403,404,409].includes(error?.status)){
            record=null;snapshot=null;companyOutput.textContent=noCompany;render();
          }
        }
      }
      async function link(id){
        if(busy||!current()||!editAllowed()||String(id||'')===ref)return false;
        if(activeContactPopup&&host.contains(activeContactPopup.row))activeContactPopup.close();
        busy=true;clearTimeout(timer);render();
        try{
          await saveLink(key,id||null,ref||null);
          if(!current())return false;
          ref=String(id||'');setValue(ref);changed?.(key,ref||null);
          window.tenantCrmSaveFeedback?.saved();return true;
        }catch{if(current()){const error=host.querySelector('[role=status]');if(error)error.textContent=text.failed;}return false;}
        finally{busy=false;if(current()){const error=host.querySelector('[role=status]')?.textContent;
          void load();if(error)host.querySelector('[role=status]').textContent=error;}}
      }
      function render(){
        const caption=document.createElement('span');caption.textContent=label;caption.className='deal-entity-link-label';
        const row=document.createElement('div'),status=document.createElement('span');row.className='deal-entity-link-row';status.setAttribute('role','status');
        host.replaceChildren(caption,row,status,field);
        if(ref){
          const button=document.createElement('button');button.type='button';button.className='outline deal-entity-linked';
          const contact=record||snapshot;
          if(contact){button.classList.add('deal-person');button.innerHTML=personMarkup(contact.display_name||contact.name,contact.phone);}
          else button.textContent=text.unavailable;
          button.disabled=!record||busy;
          button.onclick=()=>open?.(kind,ref,()=>void load(),record);
          row.append(button);
          if(editAllowed()){
            const detach=document.createElement('button');detach.type='button';detach.className='deal-detach-link';detach.textContent=text.detach;detach.disabled=busy;
            detach.onclick=()=>void link(null);row.append(detach);
          }
          return;
        }
        const search=document.createElement('input'),menu=document.createElement('div');search.type='search';search.placeholder=customer?text.clientSearch:text.companySearch;
        search.setAttribute('aria-label',search.placeholder);search.setAttribute('aria-expanded','false');search.disabled=busy||!editAllowed();
        const tools=document.createElement('span');tools.className='crm-contact-picker-input';
        const clear=document.createElement('button');clear.type='button';clear.dataset.crmContactClear='';
        clear.textContent='×';clear.hidden=true;
        const clearLabel=({ru:'Очистить поиск',az:'Axtarışı təmizlə',en:'Clear search'})[locale]||'Axtarışı təmizlə';
        clear.setAttribute('aria-label',clearLabel);clear.title=clearLabel;tools.append(search,clear);
        menu.className='deal-stage-menu';menu.hidden=true;menu.setAttribute('role','listbox');row.append(tools,menu);
        if(customer)window.tenantContactsDirectory?.mountCreatePicker?.(search,{
          beforeOpen:()=>{status.textContent='';popup.close();},
          onUnavailable:message=>{status.textContent=message;},
          isCurrent:()=>current()&&editAllowed(),
          onSaved:contact=>{if(current()&&contact?.id)void link(contact.id);}
        });
        const popup={row,close:()=>{
          ++serial;clearTimeout(timer);menu.hidden=true;search.setAttribute('aria-expanded','false');
          if(activeContactPopup===popup)activeContactPopup=null;
        }};
        let suppressFocus=false;
        clear.onclick=event=>{
          event.preventDefault();event.stopPropagation();
          if(!current()||search.disabled)return;
          search.value='';clear.hidden=true;status.textContent='';popup.close();
          suppressFocus=true;try{search.focus();}finally{suppressFocus=false;}
        };
        const lookup=()=>{
          if(suppressFocus||!current()||search.disabled)return;
          if(activeContactPopup&&activeContactPopup!==popup)activeContactPopup.close();
          activeContactPopup=popup;
          clearTimeout(timer);const value=search.value.trim(),generation=++serial;
          clear.hidden=!search.value;menu.hidden=true;search.setAttribute('aria-expanded','false');if(value.length===1)return;
          timer=setTimeout(async()=>{
            try{
              const query=root({search:value,...(customer?{listing:'1',source:'native',limit:'12'}:{})});
              const result=await api(endpoint+'?'+query);
              if(!current()||generation!==serial||!search.isConnected)return;
              const rows=(customer?result.data:result.companies)||[];menu.replaceChildren();
              for(const item of rows.slice(0,12)){
                if(!/^[a-f0-9-]{36}$/i.test(String(item.id||'')))continue;
                const option=document.createElement('button');option.type='button';option.setAttribute('role','option');
                option.textContent=[item.display_name||item.name,customer?item.phone:''].filter(Boolean).join(' · ');
                option.onclick=()=>void link(item.id);menu.append(option);
              }
              if(customer&&!menu.children.length&&result.actions?.create===true&&/^\+[1-9][0-9]{6,14}$/.test(value)&&window.tenantContactsDirectory?.createFromTask){
                const create=document.createElement('button');create.type='button';create.textContent=text.create;
                create.onclick=()=>{menu.hidden=true;void window.tenantContactsDirectory.createFromTask({phone:value,dealOrigin:true,returnToOrigin:true,isCurrent:current,onSaved:record=>void link(record.id)});};
                menu.append(create);
              }
              if(!menu.children.length){const hint=document.createElement('div');hint.className='deal-stage-menu-heading';hint.textContent=text.empty;menu.append(hint);}
              menu.hidden=false;search.setAttribute('aria-expanded','true');
            }catch{if(current()&&generation===serial)status.textContent=text.unavailable;}
          },value?180:0);
        };
        search.addEventListener('input',lookup);search.addEventListener('focus',lookup);
        search.addEventListener('click',()=>{if(!activeContactPopup)lookup();});
        row.addEventListener('keydown',event=>{
          if(event.key==='Escape'&&activeContactPopup===popup){event.preventDefault();event.stopPropagation();popup.close();}
          if(event.target===search&&event.key==='ArrowDown'&&!menu.hidden){event.preventDefault();menu.querySelector('button')?.focus();}
        });
        row.addEventListener('focusout',event=>{if(event.relatedTarget&&!row.contains(event.relatedTarget))popup.close();});
      }
      setValue(ref);void load();
    }
  }

  function mountFields(form, initial, heading){
    const c=copy(),l=detailsCopy(),locale=window.tenantI18n?.language;
    const title=({ru:'Название',en:'Title',az:'Sövdələşmənin adı'})[locale]||'Sövdələşmənin adı';
    const stage=({ru:'Этап',en:'Stage',az:'Mərhələ'})[locale]||'Mərhələ';
    const empty=({ru:'Не выбрано',en:'Not selected',az:'Seçilməyib'})[locale]||'Seçilməyib';
    const ownKeys=['title','pipeline_id','stage_id','contact_id','company_id','responsible_id','description'];
    const grid=document.createElement('div');grid.className='deal-fields-grid';
    const fields={};
    for(const [key,label,tag] of [['stage_id',stage,'select'],['title',title,'input'],['pipeline_id',c.pipeline,'select'],['contact_id',c.contact,'select'],['company_id',c.company,'select'],['responsible_id',c.responsible,'select'],['description',c.description,'textarea']]){
      const wrapper=document.createElement('label'),field=document.createElement(tag);
      field.name=key;field.dataset.dealEditField=key;
      if(tag==='select'){
        const value=String(initial[key]??'');
        field.add(new Option(initial.labels?.[key]||empty,value));field.disabled=true;
      }else{field.value=initial[key]||'';field.maxLength=key==='title'?240:12000;field.required=(key==='title');}
      wrapper.append(label,field);grid.append(wrapper);fields[key]=field;
    }
    form.prepend(grid);
    if(heading){
      grid.classList.add('deal-info-edit-grid');
      const metadata=document.createElement('div'),dateRow=document.createElement('div');
      metadata.className='deal-info-metadata';
      dateRow.className='deal-info-metadata-row';
      const dateLabel=document.createElement('span'),dateValue=document.createElement('span');
      dateLabel.textContent=creationLabel();dateValue.dataset.dealCreatedAt='';dateValue.textContent=creationDate(initial)||'—';
      dateRow.append(dateLabel,dateValue);
      const budgetHost=document.createElement('div'),budgetCaption=document.createElement('span'),budget=document.createElement('input');
      const group=document.createElement('span'),currency=document.createElement('span');
      budgetHost.className='deal-budget-block';budgetCaption.textContent=budgetLabel();
      budget.type='text';budget.inputMode='decimal';budget.maxLength=15;budget.required=true;
      budget.pattern='[0-9]{1,12}([.,][0-9]{1,2})?';budget.name='budget';budget.dataset.dealBudget='';budget.setAttribute('aria-label',budgetLabel());
      for(const [property,value] of [['border','0'],['border-radius','0'],['background','transparent'],['outline','0'],['box-shadow','none'],['padding','4px 0 4px 6px']])budget.style.setProperty(property,value,'important');
      budget.value=String(initial.budget??0);currency.textContent='₼';currency.setAttribute('aria-hidden','true');
      group.className='deal-budget-value deal-budget-value--editable';currency.className='deal-budget-currency';group.append(budget,currency);budgetHost.append(budgetCaption,group);
      fields.budget=budget;ownKeys.push('budget');
      const responsible=fields.responsible_id.parentElement;responsible.classList.add('deal-info-metadata-row');
      const description=fields.description.parentElement;description.classList.add('deal-info-description-row');
      grid.append(metadata);metadata.append(responsible);
      if(initial.created_by_name){
        const creator=document.createElement('div'),label=document.createElement('span'),value=document.createElement('span');
        creator.className='deal-info-metadata-row';label.textContent=creatorLabel();value.textContent=initial.created_by_name;
        creator.append(label,value);metadata.append(creator);
      }
      metadata.append(dateRow,description,budgetHost);
    }
    // Reuse one editor control: the title remains part of the same form even
    // though its input lives in the existing card heading.
    if(heading){
      const field=fields.title,wrapper=field.parentElement;
      const modal=heading.closest('[role=dialog],.modal-card')?.parentElement;
      form.id=modal?.id==='nativeEntityCard'?'nativeDealInlineForm':'kommoDealInlineForm';
      field.setAttribute('form',form.id);field.setAttribute('aria-label',title);field.className='deal-heading-input';
      heading.classList.add('deal-editable-heading');heading.setAttribute('aria-label',field.value);heading.replaceChildren(field);wrapper.remove();
      field.addEventListener('input',()=>{heading.setAttribute('aria-label',field.value);form.dispatchEvent(new Event('input'));});
    }
    const pair=(pipeline,stage)=>JSON.stringify([String(pipeline??''),String(stage??'')]);
    const composite=document.createElement('div');composite.className='deal-stage-combined';
    const pipelineLabel=document.createElement('span'),stageLabel=document.createElement('span'),progress=document.createElement('span'),fillProgress=document.createElement('span'),chooser=document.createElement('select');
    pipelineLabel.className='deal-stage-combined-label';stageLabel.className='deal-stage-combined-value';
    progress.className='deal-stage-position';progress.setAttribute('aria-hidden','true');progress.append(fillProgress);
    chooser.dataset.dealStageSelection='';chooser.setAttribute('aria-label',({ru:'Воронка и этап',en:'Pipeline and stage',az:'Satış xətti və mərhələ'})[locale]||'Satış xətti və mərhələ');
    chooser.disabled=true;composite.append(pipelineLabel,stageLabel,progress,chooser);
    const stageWrapper=fields.stage_id.parentElement,pipelineWrapper=fields.pipeline_id.parentElement;
    const picker=document.createElement('div'),trigger=document.createElement('button'),menu=document.createElement('div');
    picker.className='deal-stage-picker-anchor';trigger.type='button';trigger.className='deal-stage-combined-trigger';trigger.disabled=true;
    const pickerLabel=chooser.getAttribute('aria-label');
    trigger.setAttribute('aria-label',pickerLabel);trigger.setAttribute('aria-haspopup','listbox');trigger.setAttribute('aria-expanded','false');
    chooser.setAttribute('aria-hidden','true');chooser.tabIndex=-1;
    menu.id=heading?.id==='nativeEntityTitle'?'nativeDealStageOptions':'kommoDealStageOptions';
    menu.className='deal-stage-menu';menu.hidden=true;menu.setAttribute('role','listbox');menu.setAttribute('aria-label',pickerLabel);
    trigger.setAttribute('aria-controls',menu.id);
    composite.append(trigger);picker.append(composite,menu);stageWrapper.replaceWith(picker);
    grid.querySelector('.deal-info-metadata')?.prepend(picker);
    // Keep the two explicit identifiers in the submission without exposing
    // separate controls or guessing one identifier from a matching label.
    const pipelineId=document.createElement('input'),stageId=document.createElement('input');
    pipelineId.type=stageId.type='hidden';pipelineId.value=String(initial.pipeline_id??'');stageId.value=String(initial.stage_id??'');
    fields.pipeline_id=pipelineId;fields.stage_id=stageId;
    pipelineWrapper.replaceWith(pipelineId,stageId);
    let knownPipelines=[];
    const displayColor=(value,index)=>{
      const configured=String(value||'').trim();
      return /^#[a-f0-9]{6}$/i.test(configured)?configured:window.tenantChakraCRM?.stageStyle?.('',index)?.color;
    };
    const labels=()=>{
      const group=knownPipelines.find(p=>String(p.id)===pipelineId.value),choices=group?.stages||[],position=choices.findIndex(s=>String(s[0])===stageId.value);
      pipelineLabel.textContent=group?.name||initial.labels?.pipeline_id||c.pipeline;
      stageLabel.textContent=choices[position]?.[1]||initial.labels?.stage_id||stage;
      progress.hidden=position<0;fillProgress.style.width=position<0?'0%':((position+1)*100/choices.length)+'%';
      const chosen=choices[position],color=displayColor(chosen?.[2],chosen?.[3]??position);
      if(color&&/^#[a-f0-9]{6}$/i.test(color))composite.style.setProperty('--deal-selected-stage-color',color);
      else composite.style.removeProperty('--deal-selected-stage-color');

    };
    chooser.add(new Option(initial.labels?.stage_id||stage,pair(pipelineId.value,stageId.value)));
    chooser.onchange=()=>{
      const option=chooser.selectedOptions[0];
      if(!option?.dataset.pipeline||!option.dataset.stage)return;
      pipelineId.value=option.dataset.pipeline;stageId.value=option.dataset.stage;labels();
      menu.querySelectorAll('[role=option]').forEach(node=>node.setAttribute('aria-selected',String(node.value===chooser.value)));
    };
    labels();
    const closePicker=(focus=false)=>{
      menu.hidden=true;trigger.setAttribute('aria-expanded','false');
      if(activeStagePopup===popup)activeStagePopup=null;
      if(focus)trigger.focus();
    };
    const popup={anchor:picker,close:closePicker};
    const openPicker=()=>{
      if(trigger.disabled)return;
      if(activeStagePopup&&activeStagePopup!==popup)activeStagePopup.close();
      activeStagePopup=popup;
      menu.hidden=false;trigger.setAttribute('aria-expanded','true');
      (menu.querySelector('[aria-selected=true]')||menu.querySelector('[role=option]'))?.focus();
    };
    trigger.onclick=()=>menu.hidden?openPicker():closePicker(true);
    trigger.onkeydown=event=>{if(event.key==='ArrowDown'){event.preventDefault();openPicker();}};
    menu.onkeydown=event=>{
      const options=[...menu.querySelectorAll('[role=option]')],position=options.indexOf(document.activeElement);
      if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closePicker(true);return;}
      const move={ArrowDown:Math.min(position+1,options.length-1),ArrowUp:Math.max(position-1,0),Home:0,End:options.length-1}[event.key];
      if(move!==undefined){event.preventDefault();options[move]?.focus();}
    };
    picker.addEventListener('focusout',event=>{if(event.relatedTarget&&!picker.contains(event.relatedTarget))closePicker();});
    function applyStage(pipeline,nextStage){
      pipelineId.value=String(pipeline);stageId.value=String(nextStage);
      chooser.value=pair(pipelineId.value,stageId.value);
      labels();
      menu.querySelectorAll('[role=option]').forEach(node=>node.setAttribute('aria-selected',String(node.value===chooser.value)));
    }
    const mergeAfterStage=(...nodes)=>picker.after(...nodes);

    const addOptions=(field,items,selected,allowed,fallback,allowEmpty=true)=>{
      if(!Array.isArray(items)||!allowed)return;
      const candidate=String(selected??'');
      field.replaceChildren();
      if(allowEmpty)field.add(new Option(fallback||empty,''));
      for(const [value,label] of items)field.add(new Option(label,String(value)));
      if(candidate&&!Array.from(field.options).some(option=>option.value===candidate))
        field.add(new Option(initial.labels?.[field.name]||empty,candidate));
      field.value=candidate;
      field.disabled=!items.length&&!candidate;
    };
    const fill=({pipelines,contacts,companies,members,allowCompany=true}={})=>{
      if(Array.isArray(pipelines)&&pipelines.length){
        knownPipelines=pipelines;
        const initialPair=pair(pipelineId.value,stageId.value);
        chooser.replaceChildren();menu.replaceChildren();
        for(const row of pipelines){
          const group=document.createElement('optgroup');group.label=row.name;
          const section=document.createElement('div'),heading=document.createElement('div');
          section.className='deal-stage-menu-group';section.setAttribute('role','group');section.setAttribute('aria-label',row.name);
          heading.className='deal-stage-menu-heading';heading.textContent=row.name;section.append(heading);
          for(const [id,name,color,index] of row.stages){
            const value=pair(row.id,id),option=new Option(name,value);
            option.dataset.pipeline=String(row.id);option.dataset.stage=String(id);group.append(option);
            const item=document.createElement('button'),dot=document.createElement('span'),caption=document.createElement('span'),mark=document.createElement('span');
            item.type='button';item.value=value;item.setAttribute('role','option');item.setAttribute('aria-selected',String(value===initialPair));
            dot.className='deal-stage-dot';const stageColor=displayColor(color,index);
            if(stageColor)dot.style.setProperty('--stage-color',stageColor);
            caption.textContent=name;mark.setAttribute('aria-hidden','true');mark.className='deal-stage-menu-mark';mark.textContent='✓';
            item.append(dot,caption,mark);section.append(item);
            item.onclick=()=>{chooser.value=value;chooser.dispatchEvent(new Event('change',{bubbles:true}));closePicker(true);};
          }
          if(group.children.length){chooser.append(group);menu.append(section);}
        }
        if(!Array.from(chooser.options).some(o=>o.value===initialPair)){
          const option=new Option(initial.labels?.stage_id||stage,initialPair);option.disabled=true;chooser.prepend(option);
        }
        chooser.value=initialPair;
        chooser.disabled=!Array.from(chooser.options).some(o=>!o.disabled&&o.value!==initialPair);
        trigger.disabled=chooser.disabled;
        labels();
      }
      addOptions(fields.contact_id,contacts,fields.contact_id.value,true);
      addOptions(fields.company_id,companies,fields.company_id.value,allowCompany);
      addOptions(fields.responsible_id,members,fields.responsible_id.value,true,initial.labels?.responsible_id||l.unassigned);
    };
    return {fields,fill,mergeAfterStage,chooser,trigger,applyStage,read:()=>Object.fromEntries(ownKeys.map(key=>[key,['contact_id','company_id','responsible_id'].includes(key)?(fields[key].value||null):fields[key].value]))};
  }

  function showReadOnlyCompany({host,contactId,identity,api,current,inline=false}){
    if(!host)return;
    host.replaceChildren();
    const label=document.createElement(inline?'span':'h3'),value=document.createElement('output');
    if(inline){host.classList.add('deal-entity-link');label.className='deal-entity-link-label';}
    label.textContent=copy().company;value.className='deal-company-from-contact';value.setAttribute('aria-disabled','true');
    value.textContent=({ru:'Не указана',en:'Not set',az:'Təyin edilməyib'})[window.tenantI18n?.language]||'Təyin edilməyib';
    host.append(label,value);
    if(!contactId||!identity)return;
    void api('/api/platform/crm/native/contacts/'+encodeURIComponent(contactId)+'?'+new URLSearchParams(identity)).then(response=>{
      if(current()&&host.contains(value)&&String(response.data?.id)===String(contactId)&&response.data.company_name)
        value.textContent=response.data.company_name;
    }).catch(()=>{});
  }

  function hideEditableSummary(general){
    const budget=general.querySelector('[data-deal-budget-read]');if(budget)budget.hidden=true;
    for(const key of ['pipeline','assignee','description-summary','created-at','created-by']){
      const row=general.querySelector('[data-deal-metadata-read] [data-deal-'+key+']')?.parentElement;if(row)row.hidden=true;
      const block=row?.closest('.deal-data-block');
      if(block&&!block.querySelector('dl > div:not([hidden])'))block.hidden=true;
    }
  }
  function setStageSaving(control,status,busy){
    status.querySelector('[data-deal-stage-spinner]')?.remove();
    if(!busy){control.removeAttribute('aria-busy');return;}
    control.setAttribute('aria-busy','true');
    const pending=document.createElement('span'),spinner=document.createElement('i');
    pending.dataset.dealStageSpinner='';
    spinner.className='crm-deal-spinner';spinner.setAttribute('aria-hidden','true');
    const label=({ru:'Сохраняем этап…',en:'Saving stage…',az:'Mərhələ saxlanılır…'})[window.tenantI18n?.language]||'Mərhələ saxlanılır…';
    pending.append(spinner,label);status.replaceChildren(pending);
  }
  function bindStageAutosave(editor,{button,status,current,baseline,commit,changed,failed,form}){
    editor.trigger.dataset.dealStageAction='';
    editor.fields.title.dataset.dealEditAction='';
    editor.chooser.addEventListener('change',async()=>{
      const clean=baseline(),{stage_id:stage,pipeline_id:pipeline}=editor.read();
      if(stage===clean.stage_id&&pipeline===clean.pipeline_id)return;
      if(!current()||button.disabled){editor.applyStage(clean.pipeline_id,clean.stage_id);return;}
      button.disabled=editor.trigger.disabled=editor.chooser.disabled=true;
      form.dataset.stageSaving='true';setStageSaving(editor.trigger,status,true);
      try{
        const result=await commit(pipeline,stage,clean);
        if(!current())return;
        if(String(result?.pipeline_id)!==String(pipeline)||String(result?.stage_id)!==String(stage))throw Error('invalid_stage_receipt');
        changed({pipeline_id:pipeline,stage_id:stage},result);
        window.tenantCrmSaveFeedback?.saved();
      }catch(error){
        if(!current())return;
        editor.applyStage(clean.pipeline_id,clean.stage_id);
        status.textContent=failed(error);
      }finally{
        setStageSaving(editor.trigger,status,false);
        if(form.isConnected){
          delete form.dataset.stageSaving;
          button.disabled=editor.trigger.disabled=editor.chooser.disabled=false;
        }
      }
    });
  }
  function customerEditor({general,deal,api,current,view,identity,readyPipeline,allowsPipeline}){
    if(deal.can_edit_customer!==true||!identity?.expected_tenant_id||!identity?.expected_user_id||
       !/^[a-f0-9]{64}$/.test(deal.customer_revision||'')||!deal.form_details)return;
    const host=general.querySelector('[data-deal-customer-read]'),locale=window.tenantI18n?.language;
    const words=({ru:{save:'Сохранить',error:'Не удалось сохранить сделку.',conflict:'Сделка уже изменилась. Откройте её заново.'},en:{save:'Save',error:'Could not save deal.',conflict:'The deal changed. Reopen it.'},az:{save:'Saxla',error:'Sövdələşmə saxlanılmadı.',conflict:'Sövdələşməni yenidən açın.'}})[locale]||{save:'Saxla',error:'Saxlanılmadı.',conflict:'Sövdələşməni yenidən açın.'};
    const form=document.createElement('form'),save=document.createElement('button'),status=document.createElement('p');
    form.className='kommo-customer-editor';form.dataset.dealCustomerForm='';form.dataset.dirty='false';
    save.type='submit';save.className='primary';save.textContent=words.save;save.dataset.crmKommoSave='';
    status.setAttribute('role','status');form.append(save,status);host.replaceChildren(form);
    const initial={...deal.form_details,budget:deal.form_details?.budget??deal.budget??deal.price??deal.amount,created_at:deal.created_at??deal.raw?.created_at,created_by_name:deal.created_by_name,labels:{pipeline_id:deal.pipeline_name,stage_id:deal.stage_name,responsible_id:deal.responsible_name||(deal.responsible_id?'#'+deal.responsible_id:'')}};
    const editor=mountFields(form,initial,document.getElementById('modalTitle'));hideEditableSummary(general);
    const parent=host.closest('#dealModal');const stage=parent?.querySelector('.deal-stage-bar');if(stage)stage.hidden=true;if(view.companyHost)view.companyHost.hidden=true;
    const stillCurrent=()=>current()&&host.contains(form);
    let clean=editor.read(),busy=false,linkBusy=false;
    const dirty=()=>{form.dataset.dirty=String(JSON.stringify(editor.read())!==JSON.stringify(clean));};
    form.addEventListener('input',dirty);form.addEventListener('change',dirty);
    const write=async fields=>{
      const result=await api('/api/platform/crm/deals/customer?'+new URLSearchParams(identity),{method:'PUT',body:JSON.stringify({
        lead_id:String(deal.kommo_lead_id),contact_name:deal.contact_name||'',contact_phone:deal.contact_phone||'',
        expected_customer_revision:deal.customer_revision,...fields})});
      if(!result.customer?.form_details||!result.customer?.customer_revision)throw Error('invalid_deal_receipt');
      Object.assign(deal,result.customer);return {...result.customer.form_details,feed_events:result.customer.feed_events};
    };
    bindStageAutosave(editor,{button:save,status,current:stillCurrent,baseline:()=>clean,form,
      commit:async(pipeline_id,stage_id,baseline)=>{
        if(!allowsPipeline(pipeline_id))throw Error('invalid_pipeline');
        const {budget,...fields}=baseline;
        return write({fields:{...fields,pipeline_id,stage_id}});
      },changed:(stage,receipt)=>{
        clean={...clean,...stage};dirty();
        if(Array.isArray(receipt.feed_events))view.events(receipt.feed_events);
        else parent?.dispatchEvent(new Event('deal-feed-refresh'));
        document.dispatchEvent(new CustomEvent('tenant-kommo-deal-contact-changed',{detail:{identity,leadId:deal.kommo_lead_id}}));
      },failed:error=>error.status===409?words.conflict:words.error});
    mountDealLinks(editor,{api,identity,current:stillCurrent,initial,initialContact:deal.linked_contact_preview,open:(...args)=>window.tenantDealLinkCards?.open(...args),
      saveLink:async(key,id)=>{
        if(busy||linkBusy||!stillCurrent())throw Error('save_in_progress');
        linkBusy=true;save.disabled=true;
        try{const updated=await write({relation:{field:key,id}});if(String(updated[key]||'')!==String(id||''))throw Error('invalid_relation_receipt');}
        finally{linkBusy=false;if(stillCurrent())save.disabled=false;}
      },changed:(field,id)=>{clean[field]=id;dirty();host.closest('.modal')?.dispatchEvent(new Event('deal-dialogues-refresh'));document.dispatchEvent(new CustomEvent('tenant-kommo-deal-contact-changed',{detail:{identity,leadId:deal.kommo_lead_id}}));}});
    void Promise.allSettled([api('/api/platform/crm/deal-board-preferences'),api('/api/platform/crm/native/deals?options=1'),readyPipeline?.()]).then(([board,native])=>{
      if(!stillCurrent())return;
      const chosen=chosenStages(board.value);
      const choices=(board.value?.move_stage_targets||[]).filter(t=>allowsPipeline(t.pipeline_id)&&chosen(t)),sources=board.value?.move_stage_sources||[];
      const permitted=sources.some(x=>String(x.pipeline_id)===String(initial.pipeline_id)&&String(x.stage_id)===String(initial.stage_id));
      const stageHints=({ru:['Не удалось проверить доступные этапы.','Этот этап нельзя менять с текущими правами.','Для этой сделки нет другого доступного этапа.'],
        en:['Could not check available stages.','Your current permissions do not allow changing this stage.','There is no other available stage for this deal.'],
        az:['Mövcud mərhələləri yoxlamaq mümkün olmadı.','Cari icazələrlə bu mərhələni dəyişmək olmur.','Bu sövdələşmə üçün başqa mərhələ yoxdur.']})[locale]||
        ['Could not check available stages.','Changing the stage is not permitted.','No other stage is available.'];
      const pipelines=permitted?(board.value?.catalog||[]).map(row=>({id:String(row.pipeline_id),name:row.name,stages:(row.stages||[]).map((stage,index)=>[stage.stage_id,stage.name,stage.color,index]).filter(stage=>choices.some(opt=>String(opt.pipeline_id)===String(row.pipeline_id)&&String(opt.stage_id)===String(stage[0])))})).filter(row=>row.stages.length):[];
      editor.fill({pipelines,members:native.value?.members?.map(row=>[row.telegram_id,row.display_name])});
      if(editor.trigger.disabled){
        const hint=document.createElement('span');hint.className='sub';hint.dataset.dealStageUnavailable='';
        hint.textContent=stageHints[board.status!=='fulfilled'?0:permitted?2:1];
        editor.trigger.title=hint.textContent;editor.trigger.parentElement.after(hint);
      }
    });
    form.onsubmit=async event=>{
      event.preventDefault();if(busy||linkBusy||save.disabled||!stillCurrent())return;busy=true;
      const fields=editor.read(),locked=[...Object.values(editor.fields),editor.chooser,editor.trigger].filter(input=>!input.disabled);
      locked.forEach(input=>input.disabled=true);save.disabled=true;save.dataset.saving='true';let saved=false;
      try{
        const budgetChanged=fields.budget!==clean.budget;
        if(budgetChanged&&!Object.prototype.hasOwnProperty.call(deal.form_details||{},'budget'))throw Error('budget_save_unavailable');
        if(!budgetChanged)delete fields.budget;
        const receipt=await write({fields});if(!stillCurrent())return;
        if(budgetChanged&&(receipt.budget==null||Number(receipt.budget)!==Number(fields.budget.replace(",","."))))throw Error("invalid_budget_receipt");
        editor.fields.title.value=receipt.title;if(receipt.budget!==undefined)editor.fields.budget.value=receipt.budget;deal.name=receipt.title;clean=editor.read();dirty();host.closest('.modal')?.dispatchEvent(new Event('deal-feed-refresh'));
        status.textContent='';saved=true;window.tenantCrmSaveFeedback?.saved();
        document.dispatchEvent(new CustomEvent('tenant-kommo-deal-contact-changed',{detail:{identity,leadId:deal.kommo_lead_id}}));
      }catch(error){if(stillCurrent())status.textContent=budgetSaveError(error.message)||(error.status===409?words.conflict:words.error);}
      finally{busy=false;if(stillCurrent()){delete save.dataset.saving;locked.forEach(input=>input.disabled=false);save.disabled=false;form.dispatchEvent(new CustomEvent('crm-customer-settled',{detail:{saved}}));}}
    };
  }
  function offlinePeopleEditor({general,deal,api,current,identity,view,retained=false}){
    let people=deal.offline_people,busy=false;
    if(!/^[a-f0-9]{64}$/.test(people?.revision||'')||!identity?.expected_tenant_id||!identity?.expected_user_id)return;
    const language=window.tenantI18n?.language;
    const words=({ru:['Не назначен','Не удалось сменить ответственного.','Не удалось загрузить сотрудников.'],
      en:['Unassigned','Could not change the assignee.','Could not load employees.'],
      az:['Təyin edilməyib','Məsul əməkdaş dəyişdirilmədi.','Əməkdaşlar yüklənmədi.']})[language]||
      ['Unassigned','Could not change the assignee.','Could not load employees.'];
    // Linking a CRM contact to a retained deal must not open assignment
    // controls that were previously limited to deals placed on our stages.
    const responsible=people.can_assign_responsible===true?general.querySelector('[data-deal-assignee]'):null,
      select=document.createElement('select'),status=document.createElement('span');
    select.setAttribute('aria-label',copy().responsible);select.name='responsible_id';select.disabled=true;select.dataset.dealEditAction='';
    status.setAttribute('role','status');
    responsible?.replaceChildren(select,status);
    let membersReady=false;
    const write=async(field,id)=>{
      if(busy||!current())throw Error('save_in_progress');
      busy=true;select.disabled=true;
      try{
        const {offline_people:next}=await api('/api/platform/crm/deals/customer?'+new URLSearchParams(identity),{method:'PUT',body:JSON.stringify({
          lead_id:String(deal.kommo_lead_id),expected_people_revision:people.revision,offline_person:{field,id}
        })});
        const saved=field==='contact_id'?next?.contact?.id:next?.responsible_id;
        if(!/^[a-f0-9]{64}$/.test(next?.revision||'')||String(saved||'')!==String(id||''))throw Error('invalid_deal_receipt');
        if(current()){
          people=deal.offline_people=next;status.textContent='';
          document.dispatchEvent(new CustomEvent('tenant-kommo-deal-contact-changed',{detail:{identity,leadId:deal.kommo_lead_id}}));
        }
      }finally{busy=false;if(current())select.disabled=!membersReady;}
    };
    const selected=()=>String(people.responsible_id||'');
    select.append(new Option(deal.responsible_name||words[0],''));
    if(selected())select.append(new Option('#'+selected(),selected()));
    select.value=selected();
    if(responsible)void api('/api/platform/crm/native/deals?options=1').then(result=>{
      if(!current()||!Array.isArray(result.members))return;
      select.replaceChildren(new Option(deal.responsible_name||words[0],''));
      for(const member of result.members)select.append(new Option(member.display_name,String(member.telegram_id)));
      if(selected()&&!Array.from(select.options).some(option=>option.value===selected()))select.append(new Option('#'+selected(),selected()));
      select.value=selected();membersReady=true;select.disabled=busy;
    }).catch(()=>{if(current())status.textContent=words[2];});
    select.onchange=async()=>{
      if(select.value===selected())return;
      try{await write('responsible_id',select.value||null);if(current())window.tenantCrmSaveFeedback?.saved();}
      catch{if(current()){select.value=selected();status.textContent=words[1];}}
    };
    if(!people.can_link_contact&&(!retained||!people.contact?.id))return false;
    const host=general.querySelector('[data-deal-customer-read]'),body=document.createElement('div');
    const fields={title:document.createElement('input'),contact_id:document.createElement('select'),
      company_id:document.createElement('select'),description:document.createElement('textarea')};
    fields.title.setAttribute('form','kommoOfflinePeople');
    for(const input of Object.values(fields)){
      const row=document.createElement('div');row.append(input);body.append(row);
      if(input===fields.title||input===fields.description)row.hidden=true;
    }
    host.replaceChildren(body);
    if(retained){host.classList.remove('deal-entity-link');delete host.dataset.dealEntityLink;}
    if(view.companyHost)view.companyHost.hidden=true;
    const company=general.querySelector('[data-deal-company-block]');if(company)company.hidden=true;
    mountDealLinks({fields},{api,identity,current,initial:{contact_id:people.contact?.id},initialContact:people.contact,
      mayLink:retained?{customer:people.can_link_contact===true}:{},
      companyAfter:retained?general.querySelector('.deal-info-metadata'):null,
      open:(...args)=>window.tenantDealLinkCards?.open(...args),saveLink:write,
      changed:()=>host.closest('.modal')?.dispatchEvent(new Event('deal-dialogues-refresh'))});
    return true;
  }
  function primeFeed({source,id,api,tenant,actor,signal,offline=false}){
    // Start the deal-scoped reads alongside the deal detail request. Nothing
    // from these responses is rendered before the detail read authorizes the card.
    const flow=window.tenantTaskFlow,scope=flow?.capture?.(),key=String(id);
    if(!tenant||!actor||!key)return null;
    const start=run=>{
      const result=Promise.resolve().then(()=>signal?.aborted?null:run());
      void result.catch(()=>{});
      return result;
    };
    const reads={source,key,matches:(kind,dealId)=>kind===source&&String(dealId)===key&&!signal?.aborted&&
      (!scope||flow?.current?.(scope)===true)};
    if(source==='native'){
      const query=new URLSearchParams({expected_tenant_id:tenant,expected_user_id:actor,notes:'1'});
      if(api)reads.notes=start(()=>api('/api/platform/crm/native/deals/'+encodeURIComponent(key)+'?'+query,{signal}));
    }else if(source==='kommo'&&scope&&!offline){
      if(flow?.api){
        reads.notes=start(()=>flow.api('/api/platform/crm/deal/notes?local=1&lead_id='+encodeURIComponent(key),{scope,signal}));
        reads.legacyNotes=start(()=>flow.api('/api/platform/crm/deal/notes?include_events=1&lead_id='+encodeURIComponent(key),{scope,signal}));
      }
    }
    return reads;
  }
  function mount({host,deal,api=window.tenantTaskFlow?.api,isCurrent,editCustomer=false,primed=null,offlinePlacement=null,retained=false,retainedStages=null,readyPipeline,allowsPipeline=()=>true}){
    const c=labels(),words=copy(),locale=detailsCopy(),general=document.createElement('section'),tasksPanel=document.createElement('section'),notesPanel=document.createElement('section');
    general.innerHTML=retained?retainedOverview(deal,words):overview(deal,words);
    tasksPanel.className=notesPanel.className='kommo-deal-section';
    tasksPanel.innerHTML=`<div data-related-tasks role="status" aria-busy="true">${esc(c.loading)}</div>`;
    notesPanel.innerHTML=`<header></header><div data-related-notes role="status" aria-busy="true">${esc(c.loading)}</div>`;
    const chat=host.querySelector('.chat-placeholder'),modal=host.closest('#dealModal');
    modal.querySelectorAll('.deal-stage-picker').forEach(node=>node.remove());
    const current=()=>general.isConnected&&isCurrent()&&modal.classList.contains('show');
    const flow=window.tenantTaskFlow,scope=flow?.capture();
    const sections=[{key:'general',label:words.general,node:general}];
    if(flow?.sourceActions?.('kommo')?.view!==false||window.tenantTaskBridge?.canCreate?.())sections.push({key:'tasks',label:c.tasks,node:tasksPanel,load:loadTasks});
    sections.push({key:'notes',label:c.notes,node:notesPanel,load:loadNotes});
    // Reuse the board's policy catalog and immutable, receipt-verified move command.

    const stageBar=retained?general.querySelector('[data-retained-stage]'):document.createElement('div');
    if(!retained)stageBar.className='deal-stage-bar';
    const stageLabel=({ru:'Этап сделки',az:'Sövdələşmə mərhələsi',en:'Deal stage'}[window.tenantI18n?.language]||'Deal stage');
    const trigger=document.createElement('button'),feedback=document.createElement('span');
    trigger.type='button';trigger.className='deal-stage-trigger';trigger.dataset.dealStageAction='';trigger.setAttribute('aria-label',stageLabel);trigger.setAttribute('aria-haspopup','listbox');trigger.setAttribute('aria-expanded','false');trigger.disabled=true;
    const triggerLabel=document.createElement('span');triggerLabel.className='deal-stage-trigger-label';triggerLabel.textContent=deal.stage_name||stageLabel;trigger.title=triggerLabel.textContent;trigger.replaceChildren(triggerLabel);
    feedback.setAttribute('role','status');stageBar.append(trigger,feedback);
    let retainedStage=null;
    if(retained){
      const composite=document.createElement('div');
      const pipeline=document.createElement('span'),position=document.createElement('span'),fill=document.createElement('span');
      composite.className='deal-stage-combined';pipeline.className='deal-stage-combined-label';pipeline.dataset.dealPipeline='';
      trigger.className='deal-stage-combined-trigger';
      triggerLabel.className='deal-stage-combined-value';
      pipeline.id='retainedDealStagePipeline';triggerLabel.id='retainedDealStageValue';
      trigger.setAttribute('aria-describedby',pipeline.id+' '+triggerLabel.id);
      feedback.className='deal-retained-stage-status';
      position.className='deal-stage-position';position.setAttribute('aria-hidden','true');position.append(fill);
      composite.append(pipeline,triggerLabel,position,trigger);
      stageBar.prepend(composite);
      retainedStage={composite,pipeline,position,fill};
    }
    const view=layout({host,deal,sections,chat,stage:retained?null:stageBar,isCurrent});
    view.companyHost.classList.toggle('deal-company-bottom',retained);
    if(retained){
      const extra=(deal.detail_fields||[]).filter(({label,value})=>value!=null&&value!==''&&!['ttad_id','ttad_name','utm_campaign'].includes(String(label||'').trim().toLowerCase()));
      if(extra.length){
        const details=document.createElement('details');
        details.className='deal-data-block';
        const summary=document.createElement('summary');
        summary.textContent=({ru:'Дополнительно',en:'Additional details',az:'Əlavə məlumat'})[window.tenantI18n?.language]||'Əlavə məlumat';
        const list=document.createElement('dl');
        for(const {label,value} of extra){
          const row=document.createElement('div'),term=document.createElement('dt'),data=document.createElement('dd');
          term.textContent=label;data.textContent=value;row.append(term,data);list.append(row);
        }
        details.append(summary,list);view.companyHost.after(details);
      }
    }
    if(Array.isArray(deal.feed_events))view.events(deal.feed_events);
    const integrations=window.tenantProfileSnapshot?.integrations;
    const offline=Array.isArray(integrations)&&!integrations.some(row=>['kommo','kommo_manual'].includes(row.provider)&&row.status==='connected');
    if(offline&&(deal.native_placement||offlinePlacement))stageBar.dataset.retainedDealControls='';
    window.tenantSupportInbox?.mountDealComposer?.(view,{source:'kommo',id:String(deal.kommo_lead_id)},isCurrent,{offline});
    if(!retained)customerEditor({general,deal,api,current,view,autoOpen:editCustomer,identity:flow?.identity?.(),readyPipeline,allowsPipeline});
    const peopleLinks=deal.offline_people&&offlinePeopleEditor({general,deal,api,current,identity:flow?.identity?.(),view,retained});
    if(!peopleLinks&&!general.querySelector('[data-deal-customer-form]'))showReadOnlyCompany({
      host:view.companyHost,contactId:deal.offline_people?.contact?.id||deal.form_details?.contact_id||deal.linked_contact_id,
      identity:flow?.identity?.(),api,current,inline:retained});
    if(!retained&&!deal.offline_people&&deal.responsible_id&&flow?.api&&scope)void flow.api('/api/platform/crm/deal?details=1&lead_id='+encodeURIComponent(deal.kommo_lead_id),{scope}).then(result=>{
      if(!current()||!flow.current(scope)||!result.details?.responsible_name)return;
      general.querySelector('[data-deal-assignee]').textContent=result.details.responsible_name;
      const selector=general.querySelector('[data-deal-customer-form] select[name=responsible_id]'),placeholder=[...(selector?.options||[])].find(option=>option.value==='');
      if(placeholder)placeholder.textContent=result.details.responsible_name;
    }).catch(()=>{});
    const picker=document.createElement('div');picker.className='deal-stage-picker';picker.hidden=true;
    const sheet=document.createElement('section');sheet.className='deal-stage-sheet';sheet.setAttribute('role','listbox');sheet.setAttribute('aria-label',stageLabel);
    const pickerHead=document.createElement('header'),pipelineSelect=document.createElement('select'),dismiss=document.createElement('button'),choices=document.createElement('div');
    pipelineSelect.setAttribute('aria-label',({ru:'Сменить воронку',az:'Satış xəttini dəyiş',en:'Change pipeline'}[window.tenantI18n?.language]||'Change pipeline'));pipelineSelect.dataset.dealPipelinePicker='';
    dismiss.type='button';dismiss.textContent='×';dismiss.setAttribute('aria-label',({ru:'Закрыть',az:'Bağla',en:'Close'}[window.tenantI18n?.language]||'Close'));
    pickerHead.append(pipelineSelect,dismiss);sheet.append(pickerHead,choices);picker.append(sheet);if(!retained&&!offlinePlacement)stageBar.append(picker);
    const closePicker=(focus=false)=>{
      picker.hidden=true;trigger.setAttribute('aria-expanded','false');
      if(activeStagePopup===popup)activeStagePopup=null;
      if(focus&&current())trigger.focus();
    };
    const popup={anchor:stageBar,close:closePicker};
    const openPicker=()=>{
      if(activeStagePopup&&activeStagePopup!==popup)activeStagePopup.close();
      activeStagePopup=popup;
      picker.hidden=false;trigger.setAttribute('aria-expanded','true');
      (pipelineSelect.disabled?dismiss:pipelineSelect).focus();
    };
    dismiss.onclick=()=>closePicker(true);picker.onclick=e=>{if(e.target===picker)closePicker(true);};
    picker.onkeydown=e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();closePicker(true);}else if(e.key==='Tab'){const nodes=[...sheet.querySelectorAll('button,select')].filter(n=>!n.disabled);if(!nodes.length)return;const first=nodes[0],last=nodes[nodes.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus();}}};
    let stageRow={...deal},busy=false,stageCatalog=[];
    const patchDealStage = row => {
      for(const key of ['pipeline_id','pipeline_name','status_id','stage_name','source_revision','source_updated_at','raw','local_only'])
        if(Object.hasOwn(row,key))deal[key]=row[key];
    };
    if(retained||offlinePlacement){
      const paintRetained=(row,options=[])=>{
        if(!retainedStage)return;
        const selected=row.native_placement;
        const stages=options.filter(item=>String(item.pipeline_id)===String(selected?.pipeline_id));
        const index=stages.findIndex(stage=>String(stage.stage_id)===String(selected?.stage_id));
        retainedStage.pipeline.textContent=selected?.pipeline_name||row.pipeline_name||'—';
        triggerLabel.textContent=selected?.stage_name||row.stage_name||'—';
        trigger.title=triggerLabel.textContent;
        retainedStage.position.hidden=index<0;
        retainedStage.fill.style.width=index<0?'0%':((index+1)*100/stages.length)+'%';
        const color=stages[index]?.color||selected?.stage_color;
        retainedStage.composite.style.setProperty('--deal-selected-stage-color',/^#[a-f0-9]{6}$/i.test(color||'')?color:'');
      };
      let displayStages=[];
      const l=({
        ru:{empty:'Нет доступных внутренних этапов.',unverified:'Источник сделки не подтверждён.',saved:'Этап сохранён внутри CRM.',failed:'Не удалось подтвердить перенос. Откройте карточку снова.'},
        az:{empty:'Daxili mərhələ əlçatan deyil.',unverified:'Sövdələşmənin mənbəyi təsdiqlənməyib.',saved:'Mərhələ CRM-də saxlanıldı.',failed:'Köçürmə təsdiqlənmədi. Kartı yenidən açın.'},
        en:{empty:'No internal stages are available.',unverified:'The source of this deal is unverified.',saved:'Stage saved inside CRM.',failed:'Could not confirm the move. Reopen the deal.'},
      })[window.tenantI18n?.language]||{empty:'No internal stages are available.',unverified:'The source of this deal is unverified.',saved:'Stage saved inside CRM.',failed:'Could not confirm the move. Reopen the deal.'};
      const canMove=/^[0-9a-f]{64}$/.test(stageRow.native_placement_revision||'')&&!stageRow.native_placement_unverified;
      let halted=false;
      const paint=()=>{
        if(retainedStage){paintRetained(stageRow,displayStages);return;}
        const selected=stageRow.native_placement;
        triggerLabel.textContent=selected?.stage_name||stageRow.stage_name||stageLabel;
        trigger.title=triggerLabel.textContent;
        if(selected){
          const field=general.querySelector('[data-deal-pipeline]');
          if(field)field.textContent=selected.pipeline_name||'—';
          trigger.style.backgroundColor=/^#[a-f0-9]{6}$/i.test(selected.stage_color||'')?selected.stage_color:'';
          trigger.style.color=trigger.style.backgroundColor?
            ((parseInt(selected.stage_color.slice(1,3),16)*299+parseInt(selected.stage_color.slice(3,5),16)*587+parseInt(selected.stage_color.slice(5,7),16)*114)<140000?'#fff':'#111'):'';
        }
      };
      paint();
      if(retainedStages&&stageRow.native_placement)void retainedStages().then(rows=>{
        if(current()&&Array.isArray(rows)&&rows.length){displayStages=rows;paint();}
      }).catch(()=>{});
      if(offlinePlacement&&!canMove)feedback.textContent=l.unverified;
      else if(offlinePlacement)void offlinePlacement.read().then(rows=>{
        if(!current())return;
        if(!displayStages.length){displayStages=rows;paint();}
        if(!rows.length){feedback.textContent=l.empty;return;}
        const menu=document.createElement('div');
        menu.id='retainedDealStageOptions';menu.className='deal-stage-menu';menu.hidden=true;
        menu.setAttribute('role','listbox');menu.setAttribute('aria-label',stageLabel);
        trigger.setAttribute('aria-controls',menu.id);stageBar.append(menu);
        const byPipeline=new Map();
        for(const row of rows){
          const id=String(row.pipeline_id);
          if(!byPipeline.has(id))byPipeline.set(id,[]);
          const group=byPipeline.get(id);
          if(!group.some(item=>String(item.stage_id)===String(row.stage_id)))group.push(row);
        }
        const selected=row=>String(stageRow.native_placement?.pipeline_id)===String(row.pipeline_id)&&
          String(stageRow.native_placement?.stage_id)===String(row.stage_id);
        const hasTarget=()=>[...byPipeline.values()].some(group=>group.some(row=>!selected(row)));
        const close=(focus=false)=>{
          menu.hidden=true;trigger.setAttribute('aria-expanded','false');
          if(activeStagePopup===retainedPopup)activeStagePopup=null;
          if(focus&&current()&&!trigger.disabled)trigger.focus();
        };
        const retainedPopup={anchor:stageBar,close};
        const choose=async row=>{
          if(busy||halted||!current()||menu.hidden)return;
          if(selected(row)){close(true);return;}
          busy=true;trigger.disabled=true;close();setStageSaving(trigger,feedback,true);
          try{
            const result=await offlinePlacement.move(stageRow,row);
            if(!current())return;
            stageRow={...stageRow,native_placement:result.native_placement,native_placement_revision:result.native_placement_revision};
            paint();feedback.textContent=window.tenantCrmSaveFeedback?.saved?'':l.saved;
            if(result.feed_event)view.events([result.feed_event]);
          }catch{halted=true;if(current())feedback.textContent=l.failed;}
          finally{busy=false;setStageSaving(trigger,feedback,false);if(current()){trigger.disabled=halted||!hasTarget();if(!trigger.disabled)trigger.focus();}}
        };
        const open=()=>{
          if(trigger.disabled||!current()||!menu.hidden)return;
          if(activeStagePopup&&activeStagePopup!==retainedPopup)activeStagePopup.close();
          activeStagePopup=retainedPopup;menu.replaceChildren();
          for(const [id,group] of byPipeline){
            const section=document.createElement('div'),heading=document.createElement('div');
            const label=group[0].pipeline_name||id;
            section.className='deal-stage-menu-group';section.setAttribute('role','group');section.setAttribute('aria-label',label);
            heading.className='deal-stage-menu-heading';heading.textContent=label;section.append(heading);
            for(const [index,row] of group.entries()){
              const option=document.createElement('button'),caption=document.createElement('span'),mark=document.createElement('span'),dot=document.createElement('span');
              option.type='button';option.setAttribute('role','option');option.setAttribute('aria-selected',String(selected(row)));
              option.dataset.pipelineId=id;option.dataset.stageId=String(row.stage_id);
              caption.textContent=row.stage_name||String(row.stage_id);
              mark.className='deal-stage-menu-mark';mark.textContent='✓';mark.setAttribute('aria-hidden','true');
              dot.className='deal-stage-dot';dot.setAttribute('aria-hidden','true');
              const color=/^#[a-f0-9]{6}$/i.test(row.color||'')?row.color:window.tenantChakraCRM?.stageStyle?.('',index)?.color;
              if(/^#[a-f0-9]{6}$/i.test(color||''))dot.style.setProperty('--stage-color',color);
              option.append(caption,mark,dot);option.onclick=()=>void choose(row);section.append(option);
            }
            menu.append(section);
          }
          menu.hidden=false;trigger.setAttribute('aria-expanded','true');
          menu.style.translate='';
          const bounds=menu.getBoundingClientRect(),gutter=8;
          const offset=Math.max(gutter-bounds.left,Math.min(0,innerWidth-gutter-bounds.right));
          if(offset)menu.style.translate=offset+'px';
          (menu.querySelector('[aria-selected=true]')||menu.querySelector('[role=option]'))?.focus();
        };
        trigger.disabled=!hasTarget();
        trigger.onclick=()=>menu.hidden?open():close(true);
        trigger.onkeydown=event=>{if(event.key==='ArrowDown'&&menu.hidden){event.preventDefault();open();}};
        menu.onkeydown=event=>{
          const options=[...menu.querySelectorAll('[role=option]')],position=options.indexOf(document.activeElement);
          if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close(true);return;}
          const next={ArrowDown:Math.min(position+1,options.length-1),ArrowUp:Math.max(position-1,0),Home:0,End:options.length-1}[event.key];
          if(next!==undefined){event.preventDefault();options[next]?.focus();}
        };
        stageBar.addEventListener('focusout',event=>{if(event.relatedTarget&&!stageBar.contains(event.relatedTarget))close();});
      }).catch(()=>{if(current())feedback.textContent=l.failed;});
    } else void Promise.all([api('/api/platform/crm/deal-board-preferences'),readyPipeline?.()]).then(([policy])=>{
      if(!current())return;
      const sources=policy.move_stage_sources||[],isChosen=chosenStages(policy),baseTargets=(policy.move_stage_targets||[]).filter(isChosen);
      stageCatalog=policy.catalog||[];
      const catalogFor=id=>policy.catalog?.find(p=>String(p.pipeline_id)===String(id));
      const permitted=()=>sources.some(t=>String(t.pipeline_id)===String(stageRow.pipeline_id)&&String(t.stage_id)===String(stageRow.status_id));
      const targetsFor=id=>{
        if(!allowsPipeline(id))return [];
        // Completing in another pipeline would bypass the approval workflow.
        // First choose a regular stage there, then use its successful stage.
        const same=String(id)===String(stageRow.pipeline_id);
        const targets=baseTargets.filter(t=>String(t.pipeline_id)===String(id)&&(same||Number(t.stage_id)!==142));
        if(same&&policy.move_stage_completion_requires_approval)for(const t of sources){if(String(t.pipeline_id)===String(id)&&Number(t.stage_id)===142&&isChosen(t)&&!targets.some(a=>Number(a.stage_id)===142))targets.push(t);}
        return targets;
      };
      const render=()=>{
        const catalog=catalogFor(stageRow.pipeline_id);
        const field=general.querySelector('[data-deal-pipeline]');
        if(field)field.textContent=catalog?.name||stageRow.pipeline_name||'—';
        triggerLabel.textContent=stageRow.stage_name||stageLabel;trigger.title=triggerLabel.textContent;
        const stageColor=catalog?.stages?.find(item=>String(item.stage_id)===String(stageRow.status_id))?.color;
        trigger.style.backgroundColor=/^#[a-fA-F0-9]{6}$/.test(stageColor||'')?stageColor:'';
        trigger.style.color=trigger.style.backgroundColor?
          ((parseInt(stageColor.slice(1,3),16)*299+parseInt(stageColor.slice(3,5),16)*587+parseInt(stageColor.slice(5,7),16)*114)<140000?'#fff':'#111'):'';
        trigger.disabled=busy||!permitted()||!policy.move_context||!window.tenantKommoStageMove?.canIdentify(stageRow)||!(policy.catalog||[]).some(p=>targetsFor(p.pipeline_id).length);
        pipelineSelect.replaceChildren();
        for(const p of policy.catalog||[]){if(targetsFor(p.pipeline_id).length)pipelineSelect.add(new Option(p.name||String(p.pipeline_id),String(p.pipeline_id)));}
        if([...pipelineSelect.options].some(item=>item.value===String(stageRow.pipeline_id)))pipelineSelect.value=String(stageRow.pipeline_id);pipelineSelect.disabled=busy||pipelineSelect.options.length<2;
        renderChoices();
      };
      const renderChoices=()=>{
        choices.replaceChildren();const targetPipeline=pipelineSelect.value,catalog=catalogFor(targetPipeline),targets=targetsFor(targetPipeline);
        for(const item of catalog?.stages||[]){
          const selected=String(targetPipeline)===String(stageRow.pipeline_id)&&String(item.stage_id)===String(stageRow.status_id);
          if(!selected&&!targets.some(t=>String(t.stage_id)===String(item.stage_id)))continue;
          const button=document.createElement('button');button.type='button';button.className='deal-stage-choice';button.dataset.stageId=String(item.stage_id);button.dataset.pipelineId=targetPipeline;button.setAttribute('aria-pressed',String(selected));
          const dot=document.createElement('span'),name=document.createElement('span'),check=document.createElement('span');dot.className='deal-stage-dot';if(/^#[a-fA-F0-9]{6}$/.test(item.color||''))dot.style.setProperty('--stage-color',item.color);name.className='deal-stage-choice-name';name.textContent=item.name||String(item.stage_id);check.textContent=selected?'✓':'';button.append(dot,name,check);button.disabled=busy||!permitted()||selected;
          button.onclick=()=>void choose(targetPipeline,String(item.stage_id));choices.append(button);
        }
      };
      pipelineSelect.onchange=renderChoices;
      trigger.onclick=()=>{if(trigger.disabled||!current())return;if(!picker.hidden){closePicker(true);return;}render();if(window.matchMedia?.('(max-width:899px)').matches)picker.style.top=trigger.getBoundingClientRect().bottom+'px';else picker.style.top='';openPicker();};
      const choose=async(targetPipeline,target)=>{
        if(busy||!current()||!permitted()||!targetsFor(targetPipeline).some(t=>String(t.stage_id)===target))return;
        if(target===String(stageRow.status_id)&&targetPipeline===String(stageRow.pipeline_id))return;
        busy=true;trigger.disabled=true;feedback.textContent='';closePicker();
        if(target!=='142')setStageSaving(trigger,feedback,true);
        const catalog=catalogFor(targetPipeline);
        try{
          if(target==='142'){
            if(targetPipeline!==String(stageRow.pipeline_id)||!window.tenantDealCompletion)throw Error('Completion unavailable');
            const result=await window.tenantDealCompletion.request(stageRow.kommo_lead_id,policy.move_context);
            if(!current()||result.cancelled)return;
            if(result.approval_pending){feedback.textContent='Təsdiq gözləyir';return;}
            if(result.completed){stageRow={...stageRow,source_revision:null,status_id:142,stage_name:catalog?.stages?.find(t=>Number(t.stage_id)===142)?.name||'Uğurla tamamlandı'};patchDealStage(stageRow);document.dispatchEvent(new CustomEvent('tenant-kommo-stage-confirmed',{detail:{context:policy.move_context,row:stageRow}}));return;}
            throw Error('Completion unavailable');
          }
          const updated=await window.tenantKommoStageMove.move(stageRow,target,policy.move_context,targetPipeline);
          if(!current())return;
          stageRow={...updated,pipeline_name:catalog?.name||stageRow.pipeline_name,stage_name:catalog?.stages?.find(t=>String(t.stage_id)===target)?.name||stageRow.stage_name};
          patchDealStage(stageRow);modal.dispatchEvent(new Event('deal-feed-refresh'));

        }catch(error){if(current())feedback.textContent=error.message||'Stage update failed';}
        finally{busy=false;setStageSaving(trigger,feedback,false);if(current()){render();if(!trigger.disabled&&(picker.contains(document.activeElement)||document.activeElement===document.body))trigger.focus();}}
      };
      render();
    }).catch(()=>{if(current())trigger.disabled=true;});

    if(!primed?.matches?.('kommo',deal.kommo_lead_id))primed=null;
    let tasksStarted=false,notesStarted=false;
    const feedLifecycle=new AbortController();
    const feedObserver=new MutationObserver(()=>{if(!host.contains(general)){feedLifecycle.abort();feedObserver.disconnect();}});
    feedObserver.observe(host,{subtree:true,childList:true});
    function loadTasks(){
    if(tasksStarted||!current())return;tasksStarted=true;
    const tasks=tasksPanel.querySelector('[data-related-tasks]');
    const ref={kind:'kommo_deal',id:String(deal.kommo_lead_id)},ids=new Set();
    const add=item=>{
      if(ids.has(item.id)||!current())return;ids.add(item.id);
      const when=item.created_at||item.due_at;
      const button=document.createElement('button');button.type='button';button.className='kommo-related-card';button.dataset.relatedTask=item.id;
      button.append(...taskFeedActivity(item).childNodes);
      const origin={current,button,dealSource:'kommo',dealId:ref.id};
      button.onclick=()=>{if(current())void flow.openFromDeal(item.source||'native',item.id,origin,ref);};
      view.taskEntry(button,item,when,button.onclick,item.capabilities?.delete===true?()=>flow.archiveFromDeal(item.id,origin):undefined);
    };
    if(flow?.feedTask){
      const offlineRevision=offline?deal.feed_task_create_revision:'';
      const createAvailable=!offline||/^[a-f0-9]{64}$/.test(offlineRevision||'');
      const handler=flow.feedTask({source:'kommo',id:ref.id},add,current,{offlineRevision});
      if(handler.canSubmit()||createAvailable&&window.tenantTaskBridge?.canCreate?.())view.feedComposer.register('task',handler);
      if(createAvailable)void flow.read('native',{},scope).then(result=>{
        if(current()&&result.sources?.find(item=>item.source==='native')?.create===true)view.feedComposer.register('task',handler);
      }).catch(()=>{});
      if(Array.isArray(deal.feed_tasks?.linked))deal.feed_tasks.linked.forEach(add);
      else void flow.readLinkedTasks(ref).then(result=>{for(const item of result?.tasks||[])add(item);}).catch(()=>{});
    }
    const renderKommoTasks=(items,more)=>{
      if(!current()||!flow.current(scope))return;
      const rows=items.filter(item=>String(item.feed_deal_id??item.kommo_lead_id)===ref.id);
      tasks.replaceChildren();
      if(more)tasks.insertAdjacentHTML('beforeend',`<p class="sub">${esc(c.limited)}</p>`);
      for(const item of rows){
        const when=item.created_at||item.due_at;
        const button=document.createElement('button');button.type='button';button.className='kommo-related-card';button.dataset.relatedTask=item.id;
        button.append(...taskFeedActivity(item).childNodes);
        button.onclick=()=>{if(current())void flow.openFromDeal('kommo',item.id,{current,button,dealSource:'kommo',dealId:ref.id});};
        view.taskEntry(button,{...item,source:'kommo'},when,button.onclick);
      }
      tasks.removeAttribute('aria-busy');
    };
    if(!flow){tasks.textContent=c.error;tasks.removeAttribute('aria-busy');}
    else if(Array.isArray(deal.feed_tasks?.kommo))renderKommoTasks(deal.feed_tasks.kommo,deal.feed_tasks.kommo_has_more);
    else if(deal.feed_tasks){tasks.replaceChildren();tasks.removeAttribute('aria-busy');}
    else void flow.read('kommo',{deal_filter:ref.id},scope).then(result=>{
      if(result.source!=='kommo'||!Array.isArray(result.tasks)||result.sources?.find(item=>item.source==='kommo')?.view!==true)throw Error('invalid_tasks');
      renderKommoTasks(result.tasks,result.has_more);
    }).catch(()=>{if(current())tasks.textContent=c.error;}).finally(()=>tasks.removeAttribute('aria-busy'));
    }
    function loadNotes(){
      if(notesStarted||!current())return;notesStarted=true;
      const notes=notesPanel.querySelector('[data-related-notes]');
      if(Array.isArray(deal.feed_saved_notes)){
        notes.textContent=({ru:'Показаны заметки, сохранённые в CRM. Заметки, оставшиеся только в Kommo, недоступны.',
          en:'Showing notes saved in CRM. Notes stored only in Kommo are unavailable.',
          az:'CRM-də saxlanılan qeydlər göstərilir. Yalnız Kommo-da olan qeydlər əlçatan deyil.'})[window.tenantI18n?.language]||'Only saved CRM notes are available.';
        notes.removeAttribute('aria-busy');
        if(!offline){
          for(const item of deal.feed_saved_notes)view.note(item,null,{local:true});
          view.reconcileLegacyNoteHeadings();
        }
      }
      const leadId=String(deal.kommo_lead_id),path='/api/platform/crm/deal/notes?local=1&lead_id='+encodeURIComponent(leadId);
      if(offline){
        const local=path+'&offline=1';
        const saved=Array.isArray(deal.feed_saved_notes)?deal.feed_saved_notes:null;
        const renderSaved=(skip=new Set())=>{
          for(const item of saved||[])if(!skip.has(String(item.id)))view.note(item,null,{local:true});
          view.reconcileLegacyNoteHeadings();
        };
        if(!scope||!flow?.api||!window.tenantKommoDealNoteCreate?.mount){renderSaved();notes.removeAttribute('aria-busy');return;}
        void flow.api(local,{scope}).then(result=>{
          if(!current())return;
          if(!result||!Array.isArray(result.notes)){renderSaved();return;}
          if(!saved)notes.replaceChildren();
          const offline_revision=result.offline_revision;
          const canEdit=result.can_create===true&&/^[a-f0-9]{64}$/.test(offline_revision||'');
          const change=async body=>{
            if(!current()||!['edit_note','delete_note'].includes(body.action))throw Error('deal_changed');
            const receipt=await flow.api(local,{scope,method:'POST',body:{...body,offline_revision}});
            if(current()&&body.action==='delete_note'&&receipt.deleted===body.id){
              document.dispatchEvent(new CustomEvent('tenant-kommo-deal-note-deleted',{detail:{identity:scope,leadId:deal.kommo_lead_id}}));
            }else if(current()&&body.action==='edit_note'&&receipt.note?.id===body.id&&receipt.note.text===body.text&&receipt.note.revision){
              document.dispatchEvent(new CustomEvent('tenant-kommo-deal-note-edited',{detail:{identity:scope,leadId:deal.kommo_lead_id}}));
            }
            return receipt;
          };
          const add=item=>view.note(item,canEdit?change:null,{local:true});
          renderSaved(new Set(result.notes.map(item=>String(item.id))));
          result.notes.forEach(add);
          if(!canEdit)return;
          window.tenantKommoDealNoteCreate?.mount({container:notesPanel,leadId,scope,current,canCreate:true,
            namespace:'kommo-offline',onSaved:add,inline:view.feedComposer,flow:{api:async(url,options)=>{
              if(!current())throw Error('deal_changed');
              const id=options.body?.request_id||new URL(url,location.href).searchParams.get('request_id');
              const receipt=options.method==='POST'?
                await flow.api(local,{scope,method:'POST',body:{action:'add_note',request_id:id,text:options.body.text,offline_revision}}):
                {note:(await flow.api(local,{scope})).notes?.find(item=>item.id===id)};
              return receipt.note?{state:'confirmed',request_id:id,lead_id:leadId,note:receipt.note}:{state:'unknown'};
            }}});
        }).catch(()=>{if(current()){renderSaved();if(!saved)notes.textContent=c.error;}})
          .finally(()=>notes.removeAttribute('aria-busy'));
        return;
      }
      if(Array.isArray(deal.feed_saved_notes))return;
      const refreshEvents=()=>{if(current())void flow.api(path,{scope}).then(result=>{view.events(result.events);view.reconcileLegacyNoteHeadings();}).catch(()=>{});};
      modal.addEventListener('deal-feed-refresh',refreshEvents,{signal:feedLifecycle.signal});
      const change=async body=>{const receipt=await flow.api(path,{scope,method:'POST',body});refreshEvents();return receipt;};
      const addNote=item=>view.note(item,change,{local:true});
      let legacyAvailable=false,localAvailable=false;
      const local=(primed?.notes||flow?.api(path,{scope}))?.then(result=>{
        if(!current())return;
        localAvailable=true;notes.replaceChildren();view.events(result.events);
        for(const item of result.notes||[])addNote(item);
        view.reconcileLegacyNoteHeadings();
        window.tenantKommoDealNoteCreate?.mount({container:notesPanel,leadId,scope,current,canCreate:result.can_create===true,
          namespace:'kommo-local',onSaved:item=>{addNote(item);view.reconcileLegacyNoteHeadings();},inline:view.feedComposer,flow:{api:async(url,options)=>{
            const id=options.body?.request_id||new URL(url,location.href).searchParams.get('request_id');
            const receipt=options.method==='POST'
              ?await change({action:'add_note',request_id:id,text:options.body.text})
              :{note:(await flow.api(path,{scope})).notes?.find(item=>item.id===id)};
            return receipt.note?{state:'confirmed',request_id:id,lead_id:leadId,note:receipt.note}:{state:'unknown'};
          }}});
      });
      const legacy=(primed?.legacyNotes||flow?.api('/api/platform/crm/deal/notes?include_events=1&lead_id='+encodeURIComponent(leadId),{scope}))?.then(result=>{
        if(!current()||!Array.isArray(result.notes))return;
        legacyAvailable=true;notes.replaceChildren();
        result.notes.forEach(item=>view.note(item,change));
        for(const call of result.calls||[]){const row=activity(call.type==='call_in'?locale.incoming:locale.outgoing,'',call.created_at);row.classList.add('deal-feed-system');view.entry(row,call.created_at);}
        for(const event of result.stages||[]){
          const pipeline=stageCatalog.find(p=>String(p.pipeline_id)===event.pipeline_id);
          const stage=pipeline?.stages?.find(s=>String(s.stage_id)===event.stage_id);
          const row=activity([locale.stageChange,stage?.name].filter(Boolean).join(': '),'',event.created_at);row.classList.add('deal-feed-system');view.entry(row,event.created_at);
        }
        if(result.has_more||result.stages_has_more)notes.textContent=c.limited;
        if(result.stages_unavailable)notes.append(document.createTextNode(' '+locale.stageChange+' · '+c.error));
      });
      void Promise.allSettled([local,legacy]).then(()=>{
        if(current()&&!legacyAvailable&&!localAvailable)notes.textContent=c.error;
      }).finally(()=>notes.removeAttribute('aria-busy'));
    }
    return view;
  }
  window.tenantKommoDealCard={personMarkup,budgetSaveError,setStageSaving,bindStageAutosave,taskFeedActivity,primeFeed,mount,layout,overview,copy,activity,mountFields,mountDealLinks,hideEditableSummary,showReadOnlyCompany};
})();
