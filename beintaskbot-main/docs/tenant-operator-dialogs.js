/* Operator conversations: a view over existing data. State/send mutations use existing APIs. */
(()=>{
  const $=id=>document?.getElementById(id),i18n=window.tenantI18n,t=key=>i18n.t(key);
  const searchValue=input=>window.tenantSearchInputs?.read(input)??input?.value??'';
  const setSearchLoading=(active,label='searching')=>{const status=$('operatorSearchLoading');if(status){status.hidden=!active;if(status.lastElementChild)status.lastElementChild.textContent=t(label);}$('operatorSearch')?.setAttribute('aria-busy',String(active));};
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const helperStyle=document.createElement('style');helperStyle.textContent=`
    #operatorDealProposal{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:4px 8px}
    #operatorDealProposal select{flex:1 1 180px;width:auto;min-width:0}
    #operatorDealProposal button{max-width:100%;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    #operatorDealProposal span:empty{display:none}
    #operatorCopilot{box-sizing:border-box;display:flex;flex-direction:column;min-width:0;padding:0;overflow:hidden;background:var(--card,#fff);color:var(--ink,#18332c)}#operatorCopilot[hidden]{display:none!important}
    #dialogHelperControls{flex:none;position:relative;padding:12px;border-bottom:1px solid var(--line,#d9e3de);background:var(--card,#fff)}#dialogHelperControls .operator-copilot-header{display:flex;align-items:center;justify-content:space-between;gap:8px;flex:none;position:static;margin:0 0 8px;padding:0;border:0;min-height:44px}#operatorCopilot .operator-copilot-header>div{display:grid;gap:3px;min-width:0}#operatorCopilot .operator-copilot-header strong{font-size:18px}#operatorCopilot .operator-copilot-header small{font-size:12px;color:var(--muted,#64776f);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    #operatorCopilot button,#operatorCopilot select,#operatorCopilot summary{box-sizing:border-box;min-height:44px;font:inherit}#operatorCopilot button{border:1px solid var(--line,#ccdcd3);border-radius:9px;padding:10px 12px;background:var(--card,#fff);color:var(--ink,#18332c);cursor:pointer;white-space:normal;overflow-wrap:normal;line-height:1.25}#operatorCopilot button.primary,#operatorCopilot button[aria-pressed=true]{background:var(--brand-deep,#14523c);border-color:var(--brand-deep,#14523c);color:#fff}#operatorCopilot button:disabled{opacity:.55;cursor:default}#operatorCopilot button:focus-visible,#operatorCopilot select:focus-visible,#operatorCopilot textarea:focus-visible,#operatorCopilot summary:focus-visible{outline:2px solid var(--brand,#22a575);outline-offset:2px}#operatorCopilotClose{width:44px;min-width:44px;padding:0!important;font-size:26px!important}
    #dialogHelperContent{box-sizing:border-box;flex:1;min-height:0;min-width:0;overflow-y:auto;overscroll-behavior:contain;padding:12px;scroll-padding:12px;display:flex;flex-direction:column;gap:12px}#dialogHelperContent[hidden]{display:none!important}#operatorCopilot .operator-copilot-actions{display:flex;flex-wrap:wrap;gap:8px;margin:0;flex:none}#operatorCopilot .operator-copilot-modes button{flex:1 1 90px;padding:8px}#operatorCopilot .operator-copilot-prompt-label{display:block;font-weight:600;font-size:14px;line-height:1.4}#operatorCopilotPrompt{box-sizing:border-box;display:block;flex:none;width:100%;min-width:0;min-height:96px;max-height:30dvh;margin:0;padding:12px;border:1px solid var(--line,#ccdcd3);border-radius:10px;font-size:16px;line-height:1.4;background:var(--paper,#f8faf9);color:inherit;resize:vertical}#operatorCopilotAsk,#operatorCopilotClear{flex:1 1 150px;min-width:0}#operatorCopilotStatus:empty{display:none}#operatorCopilotStatus{margin:0;overflow-wrap:anywhere}#operatorCopilot .operator-copilot-result{flex:none;max-height:none;margin:0;padding:12px;border:1px solid var(--line,#d9e3de);border-radius:10px;white-space:pre-wrap;overflow-wrap:anywhere}#operatorCopilotTemplates{flex:none;border-top:1px solid var(--line,#d9e3de);padding-top:8px}#operatorCopilotTemplates summary{cursor:pointer;padding:10px 0;font-weight:600}#operatorCopilotTemplates input,#operatorCopilotTemplates textarea{box-sizing:border-box;width:100%;max-width:100%;font-size:16px}#operatorCopilotTemplates label{display:grid;gap:6px;margin:10px 0}#dialogConsultationStart{margin:12px}
    @media(max-width:900px){#operatorCopilot{position:fixed;z-index:1201;left:8px;right:8px;top:calc(var(--operator-visual-top,0px) + 8px);bottom:auto;width:auto;height:calc(var(--operator-visual-height,100dvh) - 16px);max-height:calc(var(--operator-visual-height,100dvh) - 16px);margin:0;border:1px solid var(--line,#d9e3de);border-radius:16px;box-shadow:0 16px 48px #0004}#operatorDialogBody[data-copilot-open=true] #operatorCopilotBackdrop{position:fixed;inset:0;z-index:1200;background:#071d1688}#dialogHelperContent{padding-bottom:max(12px,env(safe-area-inset-bottom))}}
  `;document.head.append(helperStyle);
  const toolbarStyle=document.createElement('style');toolbarStyle.textContent=`
    @media(max-width:900px){#operatorDialogs .operator-filters{grid-template-columns:minmax(0,1fr) 44px;align-items:start}#operatorDialogs .operator-search{grid-column:1;grid-row:1;min-width:0}#operatorSearch{box-sizing:border-box;height:44px;min-height:44px;margin:0}#operatorFiltersToggle{box-sizing:border-box;grid-column:2;grid-row:1;align-self:start;display:grid;place-items:center;width:44px;min-width:44px;height:44px;min-height:44px;margin:0;padding:0}}
  `;document.head.append(toolbarStyle);
  const filterStyle=document.createElement('style');filterStyle.textContent=`
    #operatorDialogs .operator-filters{grid-template-columns:minmax(0,1fr) 44px;align-items:start}#operatorDialogs .operator-search{position:relative;display:block;grid-column:1;grid-row:1;min-width:0}#operatorDialogs .operator-search>#operatorSearch{box-sizing:border-box;width:100%;padding-inline-end:42px}#operatorDialogs .operator-search>#operatorSearchClear{position:absolute;z-index:2;top:50%;right:4px;transform:translateY(-50%);display:grid;place-items:center;box-sizing:border-box;width:34px;min-width:34px;height:34px;min-height:34px;margin:0;padding:0;border:0;border-radius:50%;background:transparent;color:var(--muted);font-size:22px;line-height:1}#operatorDialogs .operator-search>#operatorSearchClear[hidden]{display:none!important}#operatorDialogs #operatorFiltersToggle{display:grid;place-items:center;grid-column:2;grid-row:1;width:44px;height:44px;min-width:44px;min-height:44px;padding:0;margin:0}
    #operatorDialogs #operatorAdvanced{position:fixed;z-index:80;display:none;grid-template-columns:minmax(0,1fr);gap:12px;width:min(320px,calc(100vw - 16px));max-width:calc(100vw - 16px);max-height:calc(100dvh - 16px);overflow:auto;overscroll-behavior:contain;box-sizing:border-box;padding:14px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);box-shadow:0 8px 24px #0002}#operatorDialogs #operatorAdvanced[data-open=true]{display:grid}#operatorAdvanced label{display:grid;gap:5px;min-width:0}#operatorAdvanced label[hidden]{display:none}#operatorAdvanced select{width:100%;min-width:0;min-height:44px;margin:0}#operatorFilterSaveStatus{margin:0;font-size:12px;color:var(--muted)}#operatorFilterSaveStatus:empty{display:none}
 #operatorCompanyAgeHint{color:var(--muted);font-size:12px;line-height:1.25}
 @media(max-width:600px){
   #operatorDialogs #operatorAdvanced{width:min(440px,calc(100vw - 16px));grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;padding:10px;scrollbar-width:none}
   #operatorDialogs #operatorAdvanced::-webkit-scrollbar{display:none}
   #operatorAdvanced>#operatorCompanyAgeLabel,#operatorAdvanced>#operatorFilterSaveStatus,
   #operatorAdvanced>#operatorSourcePicker:has(#operatorSourceTrigger[aria-expanded=true]){grid-column:1/-1}
   #operatorAdvanced>label,#operatorAdvanced>#operatorSourcePicker{font-size:13px;gap:3px}
   #operatorAdvanced select,#operatorAdvanced #operatorSourceTrigger{font-size:16px}
 }
 #operatorSourcePicker{display:grid;gap:5px;min-width:0}
 #operatorSourceTrigger{box-sizing:border-box;display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;min-width:0;min-height:44px;padding:0 12px;margin:0;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font:inherit;text-align:start}
 #operatorSourceTrigger>span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 #operatorSourceTrigger svg{flex:none;color:var(--muted)}
 #operatorSourceTrigger[aria-expanded=true] svg{transform:rotate(180deg)}
 #operatorSourceTrigger:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
 #operatorAdvanced #operatorSourceFilter{min-width:0;margin:0;padding:4px;border:1px solid var(--line);border-radius:8px;background:var(--card)}
 #operatorAdvanced #operatorSourceFilter label{display:flex;align-items:center;gap:8px;min-height:44px;padding:0 8px;border-radius:5px;cursor:pointer}
 #operatorAdvanced #operatorSourceFilter label:focus-within,#operatorAdvanced #operatorSourceFilter label:hover{background:var(--paper)}
 #operatorSourceScopeHint{color:var(--muted)}
 #operatorAdvanced #operatorSourceFilter label[hidden]{display:none}
 #operatorAdvanced #operatorSourceFilter input[type=checkbox]{width:16px;height:16px;min-height:0;margin:0;accent-color:var(--brand)}
 #operatorRows:has(:is([data-zernio-trial-rows],[data-instagram-dialog-rows]) button.operator-row) [data-empty-dialog-list]{display:none}#operatorFiltersToggle[data-active=true]{color:var(--brand);border-color:var(--brand)}
  `;document.head.append(filterStyle);
  const searchLoadingStyle=document.createElement('style');searchLoadingStyle.textContent='.operator-row-heading{display:flex;align-items:center;min-width:0}.operator-row-source-icon{display:none;flex:none}#operatorRows[data-multiple-sources] .operator-row-source-icon{display:inline-block;width:14px;height:14px;margin-inline-end:5px;color:var(--muted)}#operatorSearchLoading{display:flex;align-items:center;gap:7px;min-height:18px;margin:2px 2px 6px;color:var(--muted);font-size:11px}#operatorSearchLoading[hidden]{display:none!important}#operatorRows[data-native-list-concealed]>:not([data-zernio-trial-rows]):not([data-instagram-dialog-rows]){visibility:hidden;pointer-events:none}.operator-search-spinner{display:inline-block;width:14px;height:14px;box-sizing:border-box;border:2px solid color-mix(in srgb,var(--brand) 25%,var(--line));border-top-color:var(--brand);border-radius:50%;animation:operator-search-spin .7s linear infinite}@keyframes operator-search-spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.operator-search-spinner{animation:none}}';document.head.append(searchLoadingStyle);
  let filterPopoverCleanup=()=>{},filterPreferencesLoaded=false,filterPreferencesFlight=null,filterSaveQueue=Promise.resolve();
  let embeddedConversation=null;
  const ownerWorkFilter=()=>!embeddedConversation&&member?.role==='owner'?$('operatorColleague')?.value||'':'';
  const colleagueId=()=>embeddedConversation||member?.role==='owner'?'':$('operatorColleague')?.value||'';
  const colleagueText=key=>({ru:{label:'Оператор',self:'Мои диалоги',read:'Только просмотр'},az:{label:'Operator',self:'Dialoqlarım',read:'Yalnız baxış'},en:{label:'Operator',self:'My chats',read:'Read only'}}[i18n.language]||{})[key]||'';
  const ownerWorkLabel=()=>({ru:'Все операторы',az:'Bütün operatorlar',en:'All operators'}[i18n.language]||'All operators');
  const ownerWorkName=()=>String(member?.display_name||'Administrator').trim()||'Administrator';
  let colleagueChoicesFlight=null;
  function changeColleague(){
      const viewing=!!colleagueId();
      for(const id of ['operatorAgent','operatorState'])$(id).disabled=viewing;
      closeDialog(false,true);selectedDialog=null;selectedDialogOwner='';viewReturnDialog=null;viewReturnDialogOwner='';
      forgetDialogList();rows=[];nextOffset=null;lastListAt=0;listFlight=null;listRevision++;updateFilterIndicator();renderRows();void refresh();
  }
  function loadColleagueOptions(){
    const template=$('operatorColleagueTemplate');
    if(!template)return;
    if(member?.role==='owner'){
      if(!$('operatorColleague')){
        template.after(template.content.cloneNode(true));
        const select=$('operatorColleague');
        $('operatorColleagueLabel').firstElementChild.textContent=colleagueText('label');
        select.add(new Option(ownerWorkLabel(),''));
        select.add(new Option(ownerWorkName(),'own-work'));
        select.onchange=changeColleague;
        window.dispatchEvent(new Event('resize'));
      }
    }
    const owner=member?.role==='owner';
    if((!owner&&member?.role!=='operator')||colleagueChoicesFlight)return;
    const version=epoch,params=new URLSearchParams({colleague_options:'1',expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
    const flight=api('dialogs?'+params).then(result=>{
      if(version!==epoch)return;
      const available=result.enabled===true&&!!result.operators?.length;
      let select=$('operatorColleague');
      if(!select&&!available)return;
      if(!select){
        $('operatorColleagueTemplate').after($('operatorColleagueTemplate').content.cloneNode(true));
        select=$('operatorColleague');select.onchange=changeColleague;
        $('operatorColleagueLabel').firstElementChild.textContent=colleagueText('label');
      }
      const chosen=select.value;
      select.replaceChildren(new Option(owner?ownerWorkLabel():colleagueText('self'),''));
      if(owner)select.add(new Option(ownerWorkName(),'own-work'));
      if(available)for(const item of result.operators)select.add(new Option(item.name,item.id));
      select.value=[...select.options].some(option=>option.value===chosen)?chosen:'';
      if(chosen!==select.value)select.onchange();
      if(!owner&&!available)$('operatorColleagueLabel').remove();
      if($('operatorAdvanced').dataset.open==='true')window.dispatchEvent(new Event('resize'));
    }).catch(()=>{}).finally(()=>{if(colleagueChoicesFlight===flight)colleagueChoicesFlight=null;});
    colleagueChoicesFlight=flight;
  }
  const filterIds=['operatorChannel','operatorAgent','operatorState','operatorLifecycle','operatorCompanyAge'],filterKeys=['channel','agent','state','lifecycle','company_age'];
  const filterCopy=key=>({scope:{ru:'Диалоги',az:'Dialoqlar',en:'Conversations'},loadFailed:{ru:'Не удалось загрузить сохранённые фильтры.',az:'Saxlanmış filtrlər yüklənmədi.',en:'Saved filters could not be loaded.'},saving:{ru:'Сохраняем…',az:'Saxlanılır…',en:'Saving…'},saved:{ru:'Сохранено',az:'Saxlanıldı',en:'Saved'},saveFailed:{ru:'Не удалось сохранить фильтры. Выбор действует только сейчас.',az:'Filtrlər saxlanmadı. Seçim yalnız indi tətbiq olunur.',en:'Filters could not be saved. This selection applies only now.'}}[key]?.[i18n.language]||'');
  const dialogueSources=['connect','tiktok','instagram','operator_widget','kommo'];
  let selectedSources=[],listedDialogueSources=new Set();
  const isDialogueChannel=value=>/^connect:[^:*]+$/.test(value);
  const providerOf=value=>String(value).split(':')[0];
  const sourceAllows=source=>!selectedSources.length||selectedSources.includes(source);
  const sourceFilterQuery=()=>selectedSources.length?{sources:selectedSources.join(',')}:{};
  const companyAgeCopy=key=>({label:['Статус компании','Şirkətin statusu','Company status'],
    hint:['Выберите WhatsApp, TikTok, Instagram или «Чат на сайте».','WhatsApp, TikTok, Instagram və ya sayt çatını seçin.','Select WhatsApp, TikTok, Instagram or website chat.'],
    all:['Все','Hamısı','All'],new:['Новые','Yeni','New'],old:['Старые','Köhnə','Old']})[key][
      Math.max(0,['ru','az','en'].indexOf(i18n.language))];
  function effectiveCompanyAge(){
    const channel=$('operatorChannel')?.value||'',node=$('operatorCompanyAge');
    const connectOnly=(channel.startsWith('connect:')&&selectedSources.every(value=>value==='connect'))||
      (!channel&&selectedSources.length===1&&selectedSources[0]==='connect');
    const widgetEnabled=!!capabilities.operator_widget||listedDialogueSources.has('operator_widget');
    const widgetOnly=widgetEnabled&&!channel&&selectedSources.length===1&&selectedSources[0]==='operator_widget';
    const externalAge=!channel&&selectedSources.some(value=>value==='tiktok'||value==='instagram'||value==='operator_widget')&&
      selectedSources.every(value=>value==='connect'||
        value==='tiktok'&&capabilities.tiktok_zernio_read?.dialogs===true||
        value==='instagram'&&!!capabilities.instagram_inbox||
        value==='operator_widget'&&widgetEnabled)&&
      !ownerWorkFilter()&&!$('operatorAgent')?.value&&!$('operatorState')?.value;
    const allSources=!channel&&selectedSources.length===0;
    const enabled=(allSources||connectOnly||externalAge||widgetOnly)&&!colleagueId();
    if(node)node.disabled=!enabled||!!filterPreferencesFlight;
    if($('operatorCompanyAgeHint'))$('operatorCompanyAgeHint').hidden=enabled;
    return enabled&&['new','old'].includes(node?.value)?node.value:'all';
  }

  const filterSnapshot=()=>({...Object.fromEntries(filterIds.map((id,i)=>[filterKeys[i],$(id)?.value||(i>=3?'all':'')])),sources:[...selectedSources]});
  const sourceFilterCopy=()=>({
    ru:['Источники','Все источники','Чат на сайте','Выбранный канал сужает список. Чтобы увидеть эти источники вместе, выберите «Все каналы».'],
    az:['Mənbələr','Bütün mənbələr','Sayt çatı','Seçilmiş kanal siyahını məhdudlaşdırır. Mənbələri birlikdə görmək üçün «Bütün kanallar»ı seçin.'],
    en:['Sources','All sources','Website chat','The selected channel limits the list. Choose All channels to see these sources together.']
  }[i18n.language]||['Sources','All sources','Website chat']);
  function paintSourceFilter(){
    const group=$('operatorSourceFilter');
    if(!group)return;
    const [legend,all,website,scopeHint]=sourceFilterCopy(),names={connect:'WhatsApp',tiktok:'TikTok',instagram:'Instagram',operator_widget:website,kommo:'Kommo'};
    $('operatorSourceLabel').textContent=legend;
    $('operatorSourceSelection').textContent=selectedSources.length?selectedSources.map(source=>names[source]).join(', '):all;
    $('operatorSourceTrigger').disabled=!!filterPreferencesFlight;
    group.querySelector('[data-source-filter=""]+span').textContent=all;
    const channel=$('operatorChannel');
    const known=new Set(listedDialogueSources);
    if(capabilities.tiktok_zernio_read?.dialogs&&capabilities.tiktok_zernio_read.source_id)known.add('tiktok');
    if(capabilities.instagram_inbox)known.add('instagram');
    $('operatorRows')?.toggleAttribute('data-multiple-sources',dialogueSources.filter(source=>known.has(source)).length>1);
    for(const source of dialogueSources){
      const control=group.querySelector('[data-source-filter="'+source+'"]');
      control.nextElementSibling.textContent=names[source];
      control.checked=selectedSources.includes(source);
      control.parentElement.hidden=!known.has(source)&&!control.checked;
    }
    group.querySelector('[data-source-filter=""]').checked=selectedSources.length===0;
    const hint=$('operatorSourceScopeHint');
    hint.hidden=!channel.value||!selectedSources.some(provider=>provider!==channel.value.split(':')[0]);
    hint.textContent=hint.hidden?'':scopeHint;
    group.disabled=!!filterPreferencesFlight;
  }
  function selectDialogueSource(event){
    const input=event.target.closest('input[data-source-filter]');
    if(!input||filterPreferencesFlight)return;
    const source=input.dataset.sourceFilter;
    if(source==='')selectedSources=[];
    else if(dialogueSources.includes(source)){
      const next=new Set(selectedSources);
      if(input.checked)next.add(source);else next.delete(source);
      selectedSources=dialogueSources.filter(item=>next.has(item));
    }
    paintSourceFilter();
    if(!colleagueId())saveFilterPreferences();else updateFilterIndicator();
    // The current page cannot be reused for the new source predicate.
    rows=[];nextOffset=null;nativeListCount=0;nativeUnreadResults=null;lastListKey='';
    paintDialogueListCount();
    renderRows();
    void refresh();
  }
  function updateFilterIndicator(){const values=filterSnapshot();$('operatorFiltersToggle')?.setAttribute('data-active',String(!!(values.channel||values.agent||values.state||values.sources.length||values.lifecycle!=='all'||effectiveCompanyAge()!=='all'||colleagueId()||ownerWorkFilter())));}
  async function loadFilterPreferences(){
    if(filterPreferencesLoaded)return;if(filterPreferencesFlight)return filterPreferencesFlight;
    const version=epoch,controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),8000);filterIds.forEach(id=>{if($(id))$(id).disabled=true;});
    if($('operatorSourceFilter'))$('operatorSourceFilter').disabled=true;
    if($('operatorSourceTrigger'))$('operatorSourceTrigger').disabled=true;
    const flight=(async()=>{try{const saved=(await rawApi(endpoint+'dialogs/preferences',{signal:controller.signal})).result;if(version!==epoch)return;
      const savedChannel=saved?.channel||'',legacySource=!isDialogueChannel(savedChannel)&&savedChannel.includes(':')?providerOf(savedChannel):'';
      selectedSources=Array.isArray(saved?.sources)?dialogueSources.filter(source=>saved.sources.includes(source)):[];
      // Old presets used the channel field for source-only choices.
      if(!selectedSources.length&&dialogueSources.includes(legacySource))selectedSources=[legacySource];
      filterIds.forEach((id,i)=>{const node=$(id),value=i===0?(isDialogueChannel(savedChannel)?savedChannel:''):saved?.[filterKeys[i]]||(i>=3?'all':'');if(!node)return;if(value&&![...node.options].some(option=>option.value===value)&&i<2)node.add(new Option(value,value));node.value=value;});
      filterPreferencesLoaded=true;rememberOwnerOverviewMode();updateFilterIndicator();renderSourceBar();
    }catch(error){if(version===epoch){filterPreferencesLoaded=true;if($('operatorFilterSaveStatus'))$('operatorFilterSaveStatus').textContent=filterCopy('loadFailed');}}
    finally{clearTimeout(timeout);if(version===epoch){filterPreferencesFlight=null;filterIds.forEach(id=>{if($(id))$(id).disabled=false;});renderSourceBar();}}})();filterPreferencesFlight=flight;return flight;
  }
  function saveFilterPreferences(){
    const version=epoch,values=filterSnapshot();updateFilterIndicator();$('operatorFilterSaveStatus').textContent=filterCopy('saving');
    filterSaveQueue=filterSaveQueue.catch(()=>{}).then(async()=>{if(version!==epoch)return;try{await api('dialogs/preferences','POST',values);if(version===epoch&&JSON.stringify(values)===JSON.stringify(filterSnapshot()))$('operatorFilterSaveStatus').textContent=filterCopy('saved');}catch(error){if(version===epoch)$('operatorFilterSaveStatus').textContent=filterCopy('saveFailed');}});
  }
  function bindFilterPopover(){
    filterPopoverCleanup();const trigger=$('operatorFiltersToggle'),panel=$('operatorAdvanced'),listeners=[];
    const listen=(node,event,fn,options)=>{node?.addEventListener(event,fn,options);listeners.push(()=>node?.removeEventListener(event,fn,options));};
    const picker=$('operatorSourcePicker'),sourceTrigger=$('operatorSourceTrigger'),sourceOptions=$('operatorSourceFilter');
    const setSourcesOpen=(open,restore=false)=>{
      if(sourceOptions.hidden===!open)return;
      sourceOptions.hidden=!open;
      sourceTrigger.setAttribute('aria-expanded',String(open));
      if(restore)sourceTrigger.focus({preventScroll:true});
      position();
    };
    const close=(restore=false)=>{panel.dataset.open='false';trigger.setAttribute('aria-expanded','false');setSourcesOpen(false);if(restore)trigger.focus({preventScroll:true});};
    const position=()=>{
      if(panel.dataset.open!=='true')return;
      const v=window.visualViewport,left=v?.offsetLeft||0,top=v?.offsetTop||0,w=v?.width||innerWidth,h=v?.height||innerHeight,rect=trigger.getBoundingClientRect();
      const start=top+8,end=top+h-8,below=Math.max(0,end-Math.max(start,rect.bottom+6)),above=Math.max(0,Math.min(end,rect.top-6)-start);
      panel.style.width=Math.max(1,Math.min(320,w-16))+'px';
      const openAbove=below<panel.scrollHeight+2&&above>below;
      panel.style.maxHeight=Math.max(1,openAbove?above:below)+'px';
      const box=panel.getBoundingClientRect();
      panel.style.left=Math.max(left+8,Math.min(rect.right-box.width,left+w-box.width-8))+'px';
      panel.style.top=(openAbove?Math.min(end,rect.top-6)-box.height:Math.max(start,rect.bottom+6))+'px';
    };
    listen(trigger,'click',()=>{if(panel.dataset.open==='true')return close();panel.dataset.open='true';trigger.setAttribute('aria-expanded','true');position();loadColleagueOptions();});
    listen(trigger,'keydown',event=>{if(event.key==='ArrowDown'){event.preventDefault();panel.dataset.open='true';trigger.setAttribute('aria-expanded','true');position();loadColleagueOptions();($('operatorChannel').disabled?$('operatorAgent'):$('operatorChannel')).focus();}});
    listen(sourceTrigger,'click',()=>setSourcesOpen(sourceOptions.hidden));
    listen(sourceTrigger,'keydown',event=>{if(event.key==='ArrowDown'){event.preventDefault();setSourcesOpen(true);sourceOptions.querySelector('input:not(:disabled)')?.focus();}});
    listen(document,'keydown',event=>{if(panel.dataset.open==='true'&&event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();if(!sourceOptions.hidden)setSourcesOpen(false,true);else close(true);}},true);
    const closeOutside=event=>{
      if(!panel.contains(event.target)&&!trigger.contains(event.target))close();
      else if(!picker.contains(event.target))setSourcesOpen(false);
    };
    listen(document,'pointerdown',closeOutside,true);
    listen(document,'focusin',closeOutside);
    for(const event of ['tenant-view','tenant-profile','tenant-auth-invalid','tenant-auth-pending'])listen(document,event,()=>close());
    listen(document,'tenant-language',()=>{trigger.title=t('filters');trigger.setAttribute('aria-label',t('filters'));$('operatorFilterScopeLabel').textContent=filterCopy('scope');if($('operatorColleague')){$('operatorColleagueLabel').firstElementChild.textContent=colleagueText('label');$('operatorColleague').options[0].textContent=member?.role==='owner'?ownerWorkLabel():colleagueText('self');}paintSourceFilter();position();});
    for(const event of ['resize','scroll']){listen(window,event,position);listen(window.visualViewport,event,position);}filterPopoverCleanup=()=>listeners.forEach(remove=>remove());
  }

  const sourceBarStyle=document.createElement('style');
  sourceBarStyle.textContent=`
    #operatorRows:has(:is([data-zernio-trial-rows],[data-instagram-dialog-rows]) .operator-row){display:flex;flex-direction:column}
    #operatorRows:has(:is([data-zernio-trial-rows],[data-instagram-dialog-rows]) .operator-row)>.operator-conversation-placeholder{display:none}
    #operatorRows:has(:is([data-zernio-trial-rows],[data-instagram-dialog-rows]) .operator-row)>.operator-row,:is([data-zernio-trial-rows],[data-instagram-dialog-rows])>.operator-row{flex:none}
    [data-zernio-trial-rows]{display:contents}
    .operator-source-bar{position:relative;display:flex;flex:none;align-items:center;gap:6px;min-width:0;margin:0 0 8px}
    .operator-source-items{display:flex;flex:1;min-width:0;gap:6px;overflow:hidden}
    .operator-source-items button{min-width:0;padding-inline:6px;font-size:12px}
    .operator-source-items button[aria-pressed=true]{background:var(--paper);font-weight:600}
  `;document.head.append(sourceBarStyle);
  const dialogLoadingStyle=document.createElement('style');dialogLoadingStyle.textContent='.operator-dialog-loading-preview{margin:0 0 10px;padding:10px 12px;border:1px solid var(--line);border-radius:9px;background:var(--paper);animation:operator-dialog-preview-in 140ms ease-out both}.operator-dialog-loading-preview small{color:var(--muted)}.operator-dialog-loading-preview p{margin:4px 0 0;overflow-wrap:anywhere;color:var(--ink)}.operator-dialog-loading .operator-chat-history{animation:operator-dialog-preview-in 140ms ease-out both}.operator-dialog-skeleton-line{position:relative;overflow:hidden}.operator-dialog-skeleton-line::after{content:"";position:absolute;inset:0;background:linear-gradient(100deg,transparent 20%,color-mix(in srgb,var(--ink) 9%,transparent) 48%,transparent 76%);transform:translateX(-100%);animation:operator-dialog-shimmer 1.35s ease-in-out infinite}.operator-dialog-skeleton-line:nth-of-type(2)::after{animation-delay:120ms}.operator-dialog-skeleton-line:nth-of-type(3)::after{animation-delay:240ms}.operator-dialog-refresh-shimmer{height:3px;flex:none;border-radius:3px;background:linear-gradient(90deg,transparent,color-mix(in srgb,var(--ink) 24%,transparent),transparent);background-size:200% 100%;animation:operator-dialog-refresh-sweep 950ms linear infinite}@keyframes operator-dialog-shimmer{to{transform:translateX(100%)}}@keyframes operator-dialog-refresh-sweep{to{background-position:-200% 0}}@keyframes operator-dialog-preview-in{from{opacity:.78;transform:translateY(3px)}to{opacity:1;transform:translateY(0)}}@media(prefers-reduced-motion:reduce){.operator-dialog-loading-preview,.operator-dialog-loading .operator-chat-history,.operator-dialog-skeleton-line::after,.operator-dialog-refresh-shimmer{animation:none!important}}';document.head.append(dialogLoadingStyle);
  const dialogLoadingLayoutStyle=document.createElement('style');dialogLoadingLayoutStyle.textContent='.operator-dialog-shell.operator-dialog-loading.operator-dialog-loading-with-composer{justify-content:flex-start}.operator-dialog-loading-history{display:flex;flex:1;min-height:0;flex-direction:column;justify-content:flex-end;gap:12px;overflow:hidden}.operator-dialog-loading-history .operator-dialog-skeleton-line{flex:none}.operator-dialog-loading .operator-chat-scrollarea{flex:1;min-height:0}.operator-dialog-loading-composer{display:flex;flex:none;flex-direction:column;align-items:stretch;gap:6px;margin-top:auto;padding:10px 12px;border:1px solid var(--line);border-radius:14px;background:var(--card)}.operator-dialog-loading-compose-row{display:flex;align-items:flex-end;gap:10px;width:100%}.operator-dialog-loading-composer textarea{display:block;flex:1;min-width:0;min-height:54px;max-height:100px;resize:none;box-sizing:border-box;padding:8px 4px;border:0;background:transparent;color:var(--ink);font:inherit;opacity:1}.operator-dialog-loading-composer textarea::placeholder{color:var(--muted);opacity:1}.operator-dialog-loading-composer button{width:40px;height:40px;flex:none;border:0;border-radius:50%;background:var(--brand);color:#fff;font-size:22px;opacity:.55}';document.head.append(dialogLoadingLayoutStyle);
  const dialogLoadingComposerPriorityStyle=document.createElement('style');dialogLoadingComposerPriorityStyle.textContent='.operator-dialog-shell.operator-dialog-loading.operator-dialog-loading-with-composer .operator-dialog-loading-composer.operator-composer{display:flex;flex:none;flex-direction:column;align-items:stretch;gap:6px;margin:0;padding:10px 12px;border:1px solid var(--line);border-radius:14px;background:var(--card)}.operator-dialog-shell.operator-dialog-loading .operator-dialog-loading-composer.operator-composer textarea{display:block;flex:1;width:100%;min-width:0;min-height:54px;max-height:100px;resize:none;box-sizing:border-box;padding:8px 4px;border:0;background:transparent;color:var(--ink);font:inherit;opacity:1}.operator-dialog-shell.operator-dialog-loading .operator-dialog-loading-compose-row{display:flex;align-items:flex-end;gap:10px;width:100%}';document.head.append(dialogLoadingComposerPriorityStyle);
  const endpoint=window.TENANT_AI_AGENTS_CONFIG?.endpoint||'/api/platform/ai/';
  const pullRefreshLabel=()=>({ru:'Обновляем список…',az:'Siyahı yenilənir…',en:'Refreshing conversations…'}[i18n.language]||'Refreshing conversations…');
  const composerStyle=document.createElement('style');composerStyle.textContent='.operator-reply-action{display:inline-flex!important;align-items:center;justify-content:center;flex:none;min-width:36px;min-height:36px;border:0;border-radius:8px;background:var(--card);color:var(--ink);font-size:20px;line-height:1;cursor:pointer}.operator-reply-action:focus-visible{outline:2px solid var(--brand);outline-offset:2px}#operatorTrainingMenuAction{display:none!important}@media(max-width:900px){.operator-reply-action{min-width:44px;min-height:44px}#operatorTraining{display:none!important}#operatorTrainingMenuAction{display:grid!important}}.operator-quote,#operatorReplyQuote{display:flex;align-items:center;gap:8px;padding:6px 9px;border-left:3px solid var(--brand);background:var(--paper);font-size:12px;overflow-wrap:anywhere}.operator-quote{width:100%;text-align:left;cursor:pointer}.operator-quote[hidden],#operatorReplyQuote[hidden]{display:none}.operator-composer:focus-within{border-color:var(--brand)}.operator-composer textarea{min-height:38px!important;background:transparent!important;border:0!important;box-shadow:none!important;padding:5px 7px!important}.operator-native-audio{display:block;width:min(320px,100%);max-width:100%}.operator-media-card[data-native-audio=true]{display:grid;grid-template-columns:minmax(0,1fr);gap:5px}.operator-row-avatar{position:relative;overflow:hidden}.operator-row-avatar-image{position:absolute;inset:0;width:100%;height:100%;border-radius:inherit;object-fit:cover;background:var(--card)}.operator-row-avatar-image:not([src]){display:none}.operator-header-avatar{position:relative;display:grid;place-items:center;flex:none;width:34px;height:34px;margin-right:7px;vertical-align:middle;font-weight:600;line-height:1}';document.head.append(composerStyle);
  composerStyle.textContent+=`
    #operatorReplyQuote>span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    #operatorReplyQuote .operator-cancel-reply{flex:none;display:grid;place-items:center;width:32px;height:32px;min-width:32px;min-height:32px;padding:0;border:0;border-radius:7px;background:transparent;color:var(--ink);font-size:22px;line-height:1;cursor:pointer}
    #operatorReplyQuote .operator-cancel-reply:is(:hover,:focus-visible){background:var(--card)}
    @media(max-width:900px){#operatorReplyQuote .operator-cancel-reply{width:44px;height:44px;min-width:44px;min-height:44px}}
  `;
  composerStyle.textContent+=`.operator-active-lifecycle-actions{display:inline-flex;gap:4px;align-items:center;flex:none;white-space:nowrap}.operator-active-lifecycle-actions:empty{display:none}.operator-active-lifecycle-actions button[aria-pressed=true]:disabled{opacity:1;color:var(--ink);background:var(--paper)}.operator-composer-actions .operator-icon-action{display:grid;place-items:center;flex:none;width:40px;min-width:40px;height:40px;min-height:40px;padding:8px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);line-height:1}.operator-composer-actions .operator-icon-action svg{width:21px;height:21px;fill:currentColor}.operator-composer-actions .operator-icon-action:hover{border-color:var(--brand);color:var(--brand)}.operator-composer-actions .operator-icon-action:focus-visible{outline:2px solid var(--brand);outline-offset:2px}@media(max-width:900px){.operator-composer-actions .operator-icon-action{width:44px;min-width:44px;height:44px;min-height:44px}}.operator-voice-wave{display:flex;align-items:center;justify-content:center;gap:2px;width:24px;height:24px}.operator-voice-wave i{display:block;width:3px;height:6px;border-radius:3px;background:currentColor;transform:scaleY(.6)}#operatorCopilotVoiceToggle[data-voice-state=listening]{color:#16885f;border-color:#16885f}#operatorCopilotVoiceToggle[data-voice-state=listening] .operator-voice-wave i{animation:operatorVoiceListen .8s ease-in-out infinite alternate}#operatorCopilotVoiceToggle[data-voice-state=responding]{color:#7357d5;border-color:#7357d5}#operatorCopilotVoiceToggle[data-voice-state=responding] .operator-voice-wave i{animation:operatorVoiceSpeak .52s ease-in-out infinite alternate}#operatorCopilotVoiceToggle[data-voice-state=connecting],#operatorCopilotVoiceToggle[data-voice-state=stopping]{color:var(--brand);border-color:var(--brand)}#operatorCopilotVoiceToggle[data-voice-state=connecting] .operator-voice-wave i,#operatorCopilotVoiceToggle[data-voice-state=stopping] .operator-voice-wave i{animation:operatorVoiceListen .45s ease-in-out infinite alternate}#operatorCopilotVoiceToggle[data-voice-state=muted]{opacity:.62}@keyframes operatorVoiceSpeak{from{transform:scaleY(.55)}to{transform:scaleY(2.5)}}@keyframes operatorVoiceListen{from{transform:scaleY(.65)}to{transform:scaleY(1.45)}}#operatorCopilotVoiceToggle .operator-voice-wave i:nth-child(2),#operatorCopilotVoiceToggle .operator-voice-wave i:nth-child(4){animation-delay:.12s}#operatorCopilotVoiceToggle .operator-voice-wave i:nth-child(3){animation-delay:.24s}@media(prefers-reduced-motion:reduce){#operatorCopilotVoiceToggle .operator-voice-wave i{animation:none!important;transform:none!important}}`;
  composerStyle.textContent+=`.operator-active-lifecycle-actions svg.operator-lifecycle-icon{width:21px;height:21px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}[data-operator-lifecycle=close] .operator-lifecycle-icon{display:none}
    @media(max-width:900px){.operator-active-lifecycle-actions [data-operator-lifecycle=close]{display:grid;place-items:center;width:44px;min-width:44px;height:44px;min-height:44px;padding:8px}.operator-active-lifecycle-actions [data-operator-lifecycle=close] .operator-lifecycle-icon{display:block}.operator-active-lifecycle-actions .operator-lifecycle-label{display:none}}`;
  composerStyle.textContent+=`
    .operator-accept-action:has(>[data-group-return]){padding-block-start:2px}
    #operatorComposerSource.operator-group-composer-source{padding-block-start:0}
    .operator-active-lifecycle-actions [data-operator-lifecycle=leave_group]{white-space:normal}
    @media(max-width:900px){.operator-accept-action>[data-group-return],.operator-active-lifecycle-actions [data-operator-lifecycle=leave_group]{min-height:44px}}
  `;
  composerStyle.textContent+=`#operatorMergedReadRoutes[hidden]{display:none}#operatorMergedReadRoutes{flex:none;min-width:0;padding:4px 10px;border-bottom:1px solid var(--line);font-size:12px}#operatorMergedReadRoutes label{display:flex;align-items:center;flex-wrap:wrap;gap:6px;min-width:0}#operatorMergedReadRoutes select{width:auto;max-width:100%;min-height:36px;font:inherit;background:var(--card);color:var(--ink)}#operatorComposerSource[hidden]{display:none}#operatorComposerSource{grid-column:1/-1;min-width:0;padding:2px 7px;font-size:12px}#operatorComposerSource label{display:flex;align-items:center;gap:5px;min-width:0}#operatorComposerSource select{min-width:0;max-width:100%;width:auto;border:0;background:transparent;color:var(--brand);font:inherit;min-height:28px;padding:2px 4px}.operator-group-sources{display:flex;flex-wrap:wrap;gap:4px;font-size:11px}`;
  composerStyle.textContent+=`.operator-case-draft-review{box-sizing:border-box;flex:none;max-height:35dvh;overflow:auto;padding:12px;background:var(--paper);border:1px solid var(--line);border-radius:10px}.operator-case-draft-review p{white-space:pre-wrap;overflow-wrap:anywhere}.operator-case-draft-review button{min-height:44px}`;
  composerStyle.textContent+=`.operator-message{position:relative}.operator-reply-action{position:absolute;top:10px;right:auto;left:calc(100% + 4px);transform:none;opacity:1;pointer-events:auto}@media (min-width:901px){.operator-message[data-direction=outgoing] .operator-reply-action{left:-44px}.operator-reply-action{opacity:0;pointer-events:auto;transition:opacity .14s ease}.operator-message:hover .operator-reply-action,.operator-message:focus-within .operator-reply-action,.operator-reply-action:hover,.operator-reply-action:focus-visible{opacity:1;pointer-events:auto}}@media(max-width:900px){.operator-message{touch-action:pan-y}.operator-message:has(.operator-media-card){touch-action:auto}.operator-message-meta{padding-right:0}.operator-message .operator-reply-action{position:absolute;top:auto;right:8px;bottom:6px;left:auto;width:1px;height:1px;min-width:1px;min-height:1px;padding:0;transform:none;opacity:0;clip-path:inset(50%);overflow:hidden;pointer-events:none}.operator-message .operator-reply-action:focus-visible{width:44px;height:44px;min-width:44px;min-height:44px;opacity:1;clip-path:none;pointer-events:auto;outline:2px solid var(--brand);outline-offset:2px}}.operator-message[data-swipe-reply-feedback=true]{border-color:var(--brand);transition:border-color .16s ease}@media(prefers-reduced-motion:reduce){.operator-reply-action,.operator-message[data-swipe-reply-feedback=true]{transition:none}}.operator-reply-context-menu{position:fixed;z-index:10050;display:grid;min-width:160px;max-width:min(240px,calc(100vw - 16px));padding:5px;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 28px #0004}.operator-reply-context-menu button{display:block;width:100%;min-height:44px;padding:8px 12px;border:0;border-radius:7px;background:transparent;color:inherit;text-align:left;font:inherit;cursor:pointer}.operator-reply-context-menu button:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}.operator-reply-context-menu [role=status]{padding:4px 10px;font-size:12px}.operator-diagnostic-audio{margin-top:14px;padding-top:10px;border-top:1px solid var(--line)}.operator-diagnostic-audio h3{margin:0 0 8px;font-size:15px}.operator-diagnostic-audio [data-audio-diagnostic]{padding:10px 0;border-bottom:1px solid var(--line)}.operator-diagnostic-audio [data-audio-diagnostic]>summary{cursor:pointer;min-height:44px;padding:10px 0}.operator-diagnostic-audio [data-audio-diagnostic]>div{margin:4px 0;overflow-wrap:anywhere}.operator-quote-receipt-diagnostic{margin-top:14px;padding-top:10px;border-top:1px solid var(--line)}.operator-quote-receipt-diagnostic>summary{cursor:pointer;min-height:44px;padding:10px 0}`;
  composerStyle.textContent+=`.operator-audio-transcription-menu{position:relative;justify-self:start}.operator-audio-transcription-menu>summary{display:grid;place-items:center;width:34px;height:34px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font-size:20px;line-height:1;cursor:pointer;list-style:none}.operator-audio-transcription-menu>summary::-webkit-details-marker{display:none}.operator-audio-transcription-menu>summary:focus-visible{outline:2px solid var(--brand);outline-offset:2px}.operator-audio-transcription-popover{position:absolute;z-index:12;left:0;top:calc(100% + 4px);display:none;width:min(300px,calc(100vw - 32px));max-height:min(50vh,360px);overflow:auto;padding:8px;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:10px;box-shadow:0 8px 24px #0003}.operator-audio-transcription-menu[open] .operator-audio-transcription-popover{display:grid;gap:6px}.operator-audio-transcription-popover [role=status]{font-size:12px;color:var(--muted);overflow-wrap:anywhere}.operator-audio-transcription-popover button{min-height:40px;text-align:left;white-space:normal}.operator-audio-transcription-popover button:disabled{opacity:.6}.operator-audio-transcription-popover .operator-media-menu-actions{display:grid;gap:4px;padding-bottom:6px;border-bottom:1px solid var(--line)}.operator-audio-transcription-popover .operator-media-menu-actions button{width:100%;padding:8px 10px;border:0;border-radius:6px;background:transparent;color:inherit}.operator-audio-transcription-popover .operator-media-menu-actions button:hover,.operator-audio-transcription-popover .operator-media-menu-actions button:focus-visible{background:var(--paper)}.operator-audio-transcription-history{font-size:12px}.operator-audio-transcription-history summary{min-height:36px;padding:7px 0;cursor:pointer;color:var(--brand)}.operator-audio-transcription-history p{white-space:pre-wrap;overflow-wrap:anywhere;margin:5px 0;padding:6px;background:var(--paper);border-radius:6px}.operator-media-card[data-native-audio=true]{grid-template-columns:minmax(0,1fr) auto;align-items:center}.operator-media-card[data-native-audio=true] .operator-native-audio{grid-column:1/-1}.operator-media-card[data-native-audio=true] .operator-media-analysis,.operator-media-card[data-native-audio=true] .operator-media-file-meta{grid-column:1/-1}@media(max-width:900px){.operator-audio-transcription-menu>summary{width:44px;height:44px}.operator-audio-transcription-popover{position:fixed;left:12px;right:12px;top:auto;bottom:calc(12px + env(safe-area-inset-bottom,0px));width:auto;max-height:min(45vh,360px)}}`;
  composerStyle.textContent+=`.operator-media-menu{position:relative;display:inline-flex;flex:none}.operator-media-menu>summary{display:grid;place-items:center;width:36px;height:36px;min-width:36px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font-size:20px;line-height:1;cursor:pointer;list-style:none}.operator-media-menu>summary::-webkit-details-marker{display:none}.operator-media-menu>summary:focus-visible{outline:2px solid var(--brand);outline-offset:2px}.operator-media-menu[open]{z-index:20}.operator-media-menu>div{display:none;position:absolute;z-index:21;right:0;top:calc(100% + 4px);min-width:190px;max-width:calc(100vw - 32px);padding:5px;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:9px;box-shadow:0 8px 24px #0003}.operator-media-menu[open]>div{display:grid;gap:4px}.operator-media-menu button{display:block;width:100%;min-height:44px;padding:8px 10px;border:0;border-radius:6px;background:transparent;color:inherit;text-align:left;white-space:normal}.operator-media-menu button:hover,.operator-media-menu button:focus-visible{background:var(--paper)}.operator-media-menu button:disabled{opacity:.6}`;
  const voiceCardStyle=document.createElement('style');voiceCardStyle.textContent=`
    .operator-message:has([data-native-audio=true]){box-sizing:border-box;width:min(280px,100%);min-width:0}
    .operator-message .operator-media-card[data-native-audio=true]{box-sizing:border-box;display:grid;width:100%;min-width:0;grid-template-columns:minmax(0,1fr);gap:4px;padding:4px 6px;align-items:center}
    [data-native-audio=true] .operator-audio-heading{display:flex;flex-wrap:wrap;align-items:center;gap:4px;min-width:0;font-size:12px;line-height:1.35;overflow-wrap:anywhere}[data-native-audio=true] .operator-audio-duration{white-space:nowrap;color:var(--muted);font-weight:400}
    [data-native-audio=true]>.operator-audio-controls{box-sizing:border-box;width:100%;min-width:0;height:44px}[data-native-audio=true] .operator-native-audio{display:block;box-sizing:border-box;width:100%;height:44px;max-width:100%}[data-native-audio=true]>.operator-audio-controls[aria-disabled=true]{opacity:.55;cursor:default}[data-native-audio=true]>.operator-audio-controls[aria-disabled=true] audio{pointer-events:none}
    [data-native-audio=true]>button[data-media-open]{display:none!important;box-sizing:border-box;justify-self:start;min-height:44px;max-width:100%;margin:0;padding:8px 12px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);font:inherit;font-size:13px;white-space:normal;overflow-wrap:normal;word-break:normal;cursor:pointer}[data-native-audio=true]>button[data-media-open]:disabled{opacity:.65;cursor:default}[data-native-audio=true]>button[data-media-open]:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
    [data-native-audio=true]>[data-media-load-status]{min-width:0;min-height:17px;font-size:12px;line-height:1.4;overflow-wrap:anywhere}
    [data-native-audio=true]>[data-media-load-status]:empty{visibility:hidden}[data-native-audio=true]>.operator-audio-analysis{min-width:0;border-top:1px solid var(--line);padding-top:2px}[data-native-audio=true]>.operator-audio-analysis>summary{display:flex;align-items:center;min-height:36px;cursor:pointer;font-size:12px;color:var(--muted)}[data-native-audio=true] .operator-media-analysis{display:block;white-space:normal;overflow-wrap:anywhere;font-size:12px;line-height:1.4}[data-native-audio=true] [data-media-meta]{max-width:100%;min-width:0;overflow-wrap:anywhere;font-size:11px;color:var(--muted)}[data-native-audio=true] [data-media-meta]:empty{display:none}
    .operator-photo-analysis{border-top:1px solid var(--line);font-size:12px;color:var(--muted)}.operator-photo-analysis>summary{min-height:44px;display:flex;align-items:center;cursor:pointer}
    .operator-message .operator-media-card>button[data-photo-preview]{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:5px;box-sizing:border-box;width:min(260px,100%);min-width:0;min-height:150px;overflow:hidden;padding:12px;background:var(--paper);color:var(--muted);white-space:normal}.operator-media-card [data-photo-preview] [data-media-thumbnail]{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;filter:blur(7px);opacity:.55;transform:scale(1.1);pointer-events:none}.operator-media-card [data-photo-preview]>span,.operator-media-card [data-photo-preview]>small{position:relative;z-index:1;background:var(--card);padding:3px 5px;border-radius:4px;max-width:100%;overflow-wrap:anywhere}.operator-media-card [data-photo-preview] [data-photo-placeholder]{width:48px;height:48px}.operator-media-card[data-media-kind=image]>[data-media-preview=image]{display:block;max-width:100%;height:auto;max-height:320px;object-fit:contain}
    .operator-copy-control{display:inline-flex;align-items:center;gap:3px;max-width:100%;vertical-align:middle}.operator-copy-message{display:inline-grid;place-items:center;min-width:32px;min-height:32px;margin:0 0 0 3px;padding:0;border:0;background:transparent;color:var(--muted);cursor:pointer;vertical-align:middle}.operator-copy-message:focus-visible{outline:2px solid var(--brand);outline-offset:1px}.operator-copy-control [data-copy-status]{font-size:11px;color:var(--muted);overflow-wrap:anywhere}.operator-copy-control [data-copy-status]:empty{display:none}@media(max-width:900px){.operator-copy-message{min-width:44px;min-height:44px}}
    .operator-message .operator-message-meta{display:flex;flex-wrap:wrap;align-items:center;gap:2px 4px;margin-top:2px;min-width:0}.operator-message-origin{display:flex;flex:1 1 130px;flex-wrap:wrap;align-items:center;gap:4px;min-width:0;overflow-wrap:anywhere}.operator-message-sources{flex:1 0 100%;display:grid;min-width:0;gap:2px}.operator-message-source-line{min-width:0;overflow-wrap:anywhere}.operator-message-actions{display:inline-flex;align-items:center;justify-content:flex-end;gap:2px;flex:0 1 auto;max-width:100%;margin-left:auto}.operator-copy-control{min-width:0}.operator-copy-control [data-copy-status]{max-width:150px}.operator-delivery-ticks{display:inline-flex;flex:none;align-items:center;color:#64746f}.operator-delivery-ticks[data-delivery-state=read]{color:#096db3}.operator-delivery-note{font-size:11px;max-width:170px;overflow-wrap:anywhere;color:var(--muted)}.operator-delivery-note[data-delivery-state=failed]{color:var(--danger)}html[data-app-theme=dark] .operator-delivery-ticks{color:#aab8b2}html[data-app-theme=dark] .operator-delivery-ticks[data-delivery-state=read]{color:#73c7ff}.operator-reply-context-menu [role=status]:empty{display:none}@media(max-width:900px){.operator-message:has(.operator-reply-action:focus-visible) .operator-message-actions{margin-right:48px}}
    .operator-message-day{align-self:center;text-align:center;width:fit-content;max-width:100%;margin:8px auto 4px;padding:4px 12px;border:1px solid var(--line);border-radius:16px;color:var(--muted);font-size:12px}
    .operator-message-meta time{white-space:nowrap}.operator-message .operator-message-origin{flex:1 1 auto;font-weight:400}
    .operator-message .operator-message-details>summary{list-style:none;display:grid;place-items:center;min-width:32px;min-height:32px;cursor:pointer;font-size:18px;line-height:1}
    .operator-message-details>summary::-webkit-details-marker{display:none}.operator-message-details>summary:focus-visible{outline:2px solid var(--brand)}
    .operator-message-meta:has(.operator-message-details[open])>.operator-message-actions{flex-wrap:wrap}
    .operator-message-details[open]{order:1;flex:1 0 100%;max-width:100%}
    .operator-message-details[open]>summary{width:32px;margin-inline-start:auto}
    .operator-message-detail-panel{display:grid;gap:4px;max-width:100%;padding:8px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);font-size:12px;overflow-wrap:anywhere;text-align:start}
    .operator-message .operator-quote{display:grid;gap:2px;min-width:0}
    .operator-quote-author{color:var(--brand)}.operator-quote-preview{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
    @media(max-width:900px){.operator-message .operator-message-details>summary{min-width:44px;min-height:44px}}
    .operator-reaction-row{display:flex;justify-content:flex-end;align-items:center;flex-wrap:wrap;min-width:0;gap:3px;margin:0}.operator-message-actions>time,.operator-message-details{flex:none}.operator-reaction-row[hidden]{display:none}
    [data-whatsapp-reaction]:not([hidden]),.operator-peer-reaction{display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border:1px solid var(--line);border-radius:14px;background:var(--card)}
    .operator-reaction-picker{display:grid;grid-template-columns:repeat(3,1fr);gap:2px;border-top:1px solid var(--line)}
    .operator-reaction-picker>span{grid-column:1/-1;padding:5px 10px;font-size:12px;color:var(--muted)}
    .operator-reaction-picker button{text-align:center;font-size:18px}.operator-reaction-picker button[aria-checked=true]{background:var(--line)}
    [data-media-actions][hidden]{display:none!important}.operator-reply-context-menu{box-sizing:border-box;max-width:min(300px,calc(100vw - 16px));max-height:calc(100dvh - 16px);overflow-y:auto;overscroll-behavior:contain}.operator-reply-context-menu [data-context-file]{min-width:0;border-top:1px solid var(--line);padding-top:4px}.operator-reply-context-menu [data-context-file]>strong{display:block;padding:6px 10px;font-size:12px;overflow-wrap:anywhere}.operator-reply-context-menu [data-audio-transcription-menu]{display:grid;gap:4px}.operator-reply-context-menu [data-audio-transcription-actions]{display:grid;gap:4px}.operator-reply-context-menu p{white-space:pre-wrap;overflow-wrap:anywhere}.operator-reply-context-menu button:disabled{opacity:.6;cursor:default}
  `;document.head.append(voiceCardStyle);
  function bindNativeAudioErrors(){document.querySelectorAll('[data-native-audio] audio').forEach(audio=>{if(audio.dataset.errorBound)return;audio.dataset.errorBound='true';audio.addEventListener('error',()=>{if(!audio.isConnected||!audio.getAttribute('src')||!audio.error)return;const status=audio.closest('[data-native-audio]')?.querySelector('[data-media-load-status]');if(status)status.textContent=({ru:'Аудио недоступно. Повторите позже.',az:'Audio əlçatan deyil. Sonra yenidən yoxlayın.',en:'Audio unavailable. Try again later.'}[i18n.language]||'Audio unavailable. Try again later.');});});}
  document.addEventListener('tenant-chat-attachments-ready',bindNativeAudioErrors);
  const operatorListScroller=()=>window.matchMedia?.('(max-width:900px)')?.matches?($('operatorListScroll')||$('operatorRows')):$('operatorRows');
  let member=null,capabilities={},epoch=0,listRevision=0,openRevision=0,diagnosticRevision=0,groupSettingsRevision=0,rows=[],nextOffset=null,currentDialog=null,selectedDialog=null,selectedDialogOwner='',viewReturnDialog=null,viewReturnDialogOwner='',currentPage=null,diagnosticScroll=null,diagnosticFocus=null,timer,listScrollTop=0,autoRefreshTimer=null,autoRefreshBusy=false,pullRefreshBusy=false,pullStartY=null,hasInitialDialogSnapshot=false,lastDialogSnapshotAt=0,pendingChatCleanup=null,announcedChatRouteKey='';
  const dialogPageCache=new Map(),dialogPreviewCache=new Map(),DIALOG_PAGE_CACHE_LIMIT=6,DIALOG_PREVIEW_CACHE_LIMIT=24,DIALOG_PREVIEW_MESSAGES_LIMIT=10,DIALOG_PREVIEW_CACHE_TTL=30*60_000,DIALOG_PREVIEW_ENTRY_LIMIT=128*1024,DIALOG_PREVIEW_CACHE_BYTES_LIMIT=2*1024*1024,deliveryStatusFlights=new Map(),deliveryStatusCompleted=new Set(),deliveryStatusAttempts=new Map();
  let dialogPreviewCacheBytes=0;
  // Keep mounted metadata separate: history reads can mutate displayedPage.dialog before rendering.
  let copilotDeferredPage=null,displayedPage=null,displayedLanguage=null,displayedRouteScope=null,displayedRouteState=null,dialogReadSerial=0,dialogRenderSerial=0,historyUpdateSerial=0;
  const pendingCopilotRequests=new Map();
  const COPILOT_PENDING_PER_DIALOG=20,COPILOT_PENDING_TOTAL=256;
  const latestMessageIds=new Map(),AUTO_REFRESH_MS=30000;
  let listFlight=null,lastListKey='',lastListAt=0,permissionScope='',pendingDialogRoute=null,caseLinkRevision=0,caseLinkPending=false;
  const readMarkers=new Map(),readInFlight=new Set(),readSyncKey=()=>`tenant.operator.read.${identity(member)}`;
  let soundEnabled=true,soundUnlocked=false,soundContext=null;
  const soundPrefKey=()=>`tenant.operator.message-sound.${member?.tenant_id||''}.${member?.telegram_id||''}`;
  const soundCopy=()=>({ru:{on:'Звук новых сообщений: вкл.',off:'Звук новых сообщений: выкл.',unlock:'Нажмите, чтобы разрешить звук'},az:{on:'Yeni mesaj səsi: aktiv',off:'Yeni mesaj səsi: sönülü',unlock:'Səsi aktiv etmək üçün klikləyin'},en:{on:'New message sound: on',off:'New message sound: off',unlock:'Click to enable sound'}}[i18n.language]||{on:'New message sound: on',off:'New message sound: off',unlock:'Click to enable sound'});
  function loadSoundPreference(){try{soundEnabled=localStorage.getItem(soundPrefKey())!=='off';}catch{soundEnabled=true;}updateSoundButton();}
  function updateSoundButton(){const button=$('operatorSoundToggle');if(!button)return;const copy=soundCopy();button.textContent=soundEnabled?(soundUnlocked?copy.on:copy.unlock):copy.off;button.setAttribute('aria-pressed',String(soundEnabled));button.title=button.textContent;}
  const browserNoticeCopy=()=>({ru:{enable:'Подключить браузерные уведомления',enabled:'Push подключён на этом устройстве',denied:'Уведомления запрещены в настройках браузера',unsupported:'Браузер не поддерживает Push',connecting:'Подключаем Push…',checking:'Проверяем подключение Push…',verify:'Не удалось проверить Push. Нажмите, чтобы проверить снова.',connected:'Устройство подключено. Для входящих сообщений уведомление должно быть разрешено в настройках сотрудника.',profile:'Настройка Push недоступна. Откройте профиль → Push-уведомления.'},az:{enable:'Brauzer bildirişlərini qoş',enabled:'Push bu cihazda qoşulub',denied:'Brauzer ayarlarında bildirişlər bloklanıb',unsupported:'Brauzer Push dəstəkləmir',connecting:'Push qoşulur…',checking:'Push bağlantısı yoxlanılır…',verify:'Push yoxlanmadı. Yenidən yoxlamaq üçün klikləyin.',connected:'Cihaz qoşuldu. Daxil olan mesaj bildirişləri əməkdaş ayarlarında aktiv olmalıdır.',profile:'Push ayarı əlçatan deyil. Profil → Push bildirişlərini açın.'},en:{enable:'Connect browser notifications',enabled:'Push connected on this device',denied:'Notifications are blocked in browser settings',unsupported:'This browser does not support Push',connecting:'Connecting Push…',checking:'Checking Push connection…',verify:'Could not verify Push. Click to check again.',connected:'Device connected. Incoming-message notifications must be enabled in employee settings.',profile:'Push setup is unavailable. Open Profile → Push notifications.'}}[i18n.language]||{enable:'Connect browser notifications',enabled:'Push connected on this device',denied:'Notifications are blocked in browser settings',unsupported:'This browser does not support Push',connecting:'Connecting Push…',checking:'Checking Push connection…',verify:'Could not verify Push. Click to check again.',connected:'Device connected. Incoming-message notifications must be enabled in employee settings.',profile:'Push setup is unavailable. Open Profile → Push notifications.'});
  let pushDeviceConnected=window.tenantPushConnected===true;
  const notificationReceipts=new Set();
  const notificationReceiptKey=()=>`tenant.operator.browser-notice-receipts.${identity(member)}`;
  function updateBrowserNoticeButton(){const button=$('operatorNotificationToggle'),status=$('operatorNotificationStatus');if(!button)return;if(typeof window.tenantPushConnected==='boolean')pushDeviceConnected=window.tenantPushConnected;const copy=browserNoticeCopy(),supported=!!window.Notification,permission=supported?Notification.permission:'unsupported',state=window.tenantPushConnectionState;button.textContent=state==='loading'?copy.checking:state==='error'?copy.verify:permission==='granted'&&pushDeviceConnected?copy.enabled:permission==='denied'?copy.denied:permission==='unsupported'?copy.unsupported:copy.enable;button.disabled=permission==='denied'||permission==='unsupported'||state==='loading';button.setAttribute('aria-pressed',String(permission==='granted'&&pushDeviceConnected&&state!=='loading'&&state!=='error'));button.title=button.textContent;if(status&&permission==='default')status.textContent='';}
  window.tenantOperatorUpdateBrowserNotice=updateBrowserNoticeButton;
  async function requestBrowserNoticePermission(){const button=$('operatorNotificationToggle'),status=$('operatorNotificationStatus'),copy=browserNoticeCopy();if(!window.Notification){if(status)status.textContent=copy.unsupported;updateBrowserNoticeButton();return;}if(Notification.permission==='denied'){if(status)status.textContent=copy.denied;updateBrowserNoticeButton();return;}if(button)button.disabled=true;if(status)status.textContent=copy.connecting;try{if(typeof window.tenantPushEnable!=='function'){if(status)status.textContent=copy.profile;return;}const result=await window.tenantPushEnable();pushDeviceConnected=typeof result==='boolean'?result:result?.connected===true;window.tenantPushConnected=pushDeviceConnected;if(status)status.textContent=pushDeviceConnected?copy.connected:(typeof result==='object'&&result?.message)||copy.profile;}catch{if(status)status.textContent=copy.profile;}finally{updateBrowserNoticeButton();if(button&&Notification.permission!=='denied'&&Notification.permission!=='unsupported')button.disabled=false;}}
  function notifyIncomingOnce(row,messageId){const activelyViewing=sameDialog(row,currentDialog)&&!document.hidden&&$('view-dialogs')?.classList.contains('active');if(pushDeviceConnected||window.tenantPushConnected===true||!window.Notification||Notification.permission!=='granted'||!messageId||activelyViewing)return;const owner=identity(member),receipt=String(messageId),key=notificationReceiptKey();if(notificationReceipts.has(receipt))return;notificationReceipts.add(receipt);try{const recent=JSON.parse(localStorage.getItem(key)||'[]');if(recent.includes(receipt))return;localStorage.setItem(key,JSON.stringify([...recent.slice(-99),receipt]));}catch{}if(owner!==identity(member)||!hasRight('dialogs')||activelyViewing)return;const body=String(row.last_message_text||row.last_message_preview||'New customer message').replace(/\s+/g,' ').trim().slice(0,180);try{const notification=new Notification(dialogTitle(row),{body:body||'New customer message',tag:'chat-'+String(row.lead_id||''),renotify:false,silent:true,icon:'/icon-192.png'});notification.onclick=()=>{notification.close?.();try{window.focus();}catch{}window.tenantAppNavigate?.('dialogs',false);if(!sameDialog(row,currentDialog))setTimeout(()=>{if(owner===identity(member)&&hasRight('dialogs'))void openDialog(row,true);},0);};}catch{}}
  async function unlockMessageSound(){if(!soundEnabled)return;try{const Audio=window.AudioContext||window.webkitAudioContext;if(!Audio)return;soundContext=soundContext||new Audio();await soundContext.resume();soundUnlocked=soundContext.state==='running';updateSoundButton();}catch{soundUnlocked=false;updateSoundButton();}}
  let messageSoundUntil=0;
  function playMessageSound(){
    if(!soundEnabled)return;
    if(!soundUnlocked||!soundContext||soundContext.state!=='running'){
      const prompt=$('operatorSoundStatus');if(prompt)prompt.textContent=soundCopy().unlock;
      return;
    }
    const now=soundContext.currentTime;
    if(now<messageSoundUntil)return;
    messageSoundUntil=now+.32; // A burst of incoming messages plays one clear chime.
    try{
      for(const [pitch,delay,duration] of [[950,0,.12],[1270,.105,.19]]){
        const oscillator=soundContext.createOscillator(),gain=soundContext.createGain(),at=now+delay;
        oscillator.type='triangle';oscillator.frequency.value=pitch;
        gain.gain.setValueAtTime(.0001,at);
        gain.gain.exponentialRampToValueAtTime(.145,at+.016);
        gain.gain.exponentialRampToValueAtTime(.0001,at+duration);
        oscillator.connect(gain);gain.connect(soundContext.destination);
        oscillator.onended=()=>{oscillator.disconnect();gain.disconnect();};
        oscillator.start(at);oscillator.stop(at+duration+.01);
      }
    }catch{}
  }
  function soundOnce(row,messageId){
    const owner=identity(member),receipt=dialogKey(row)+':'+messageId,key='tenant.operator.sound-receipts.'+owner;
    const play=()=>{if(owner!==identity(member)||!soundEnabled||!soundUnlocked)return;try{const recent=JSON.parse(localStorage.getItem(key)||'[]');if(recent.includes(receipt))return;localStorage.setItem(key,JSON.stringify([...recent.slice(-99),receipt]));}catch{}playMessageSound();};
    if(navigator.locks?.request)void navigator.locks.request('tenant.operator.sound.'+owner,play).catch(()=>{});else play();
  }
  const identity=m=>m?String(m.tenant_id)+':'+String(m.telegram_id):'';
  const dialogKey=row=>[row?.provider||'connect',row?.channel_id||'',row?.conversation_id||'',row?.lead_id||''].join(':');
  const sameDialog=(a,b)=>!!a&&!!b&&dialogKey(a)===dialogKey(b);
  const dialogListKey=row=>row.group_sources?.length?'connect-group:'+row.conversation_id:dialogKey(row);
  let groupWorkTimer=null,groupWorkRequest=null;
  const groupWorkVisible=()=>!document.hidden&&inDialogsView();
  function stopGroupWorkRefresh(){
    clearTimeout(groupWorkTimer);
    groupWorkTimer=null;
    groupWorkRequest?.abort();
  }
  function canRefreshGroupWork(route){
    // A source archive can still offer Join while another operator leads the group.
    return groupWorkVisible()&&member?.active===true&&route?.group_work_revision&&
      !route.owner_overview_read_only&&!route.search_overview_read_only&&!route.colleague_read_only&&!route.source_message_id;
  }
  function scheduleGroupWorkRefresh(delay=0){
    if(!canRefreshGroupWork(currentDialog)){stopGroupWorkRefresh();return;}
    if(groupWorkRequest||groupWorkTimer!==null)return;
    groupWorkTimer=setTimeout(checkGroupWork,delay);
  }
  async function checkGroupWork(){
    groupWorkTimer=null;
    const route=currentDialog,view=openRevision,version=epoch;
    const current=()=>canRefreshGroupWork(currentDialog)&&version===epoch&&view===openRevision&&sameDialog(route,currentDialog);
    const busy=()=>pendingDialogRoute||lifecycleInFlight.size;
    if(!current()||busy()){scheduleGroupWorkRefresh(300);return;}
    const query=historyQuery(route);
    query.set('group_work_revision','1');
    query.set('known_group_work_revision',route.group_work_revision);
    query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
    const controller=new AbortController(),started=performance.now(),timeout=setTimeout(()=>controller.abort(),15000);
    groupWorkRequest=controller;
    try{
      const {result}=await rawApi(endpoint+'dialogs/history?'+query,{method:'GET',signal:controller.signal},{optionalScopedRead:true});
      if(current()&&!busy()&&typeof result?.revision==='string'&&result.revision!==currentDialog.group_work_revision)
        await openDialog(currentDialog,true,'',{suppressRead:true,groupWorkRefresh:true});
    }catch(error){
      if(current()&&!busy()&&[403,404].includes(error.status))
        await openDialog(currentDialog,true,'',{suppressRead:true,revalidateAccess:true});
    }finally{
      clearTimeout(timeout);
      groupWorkRequest=null;
      scheduleGroupWorkRefresh(controller.signal.aborted?0:Math.max(0,1200-(performance.now()-started)));
    }
  }
  function stopAutoRefresh(){clearTimeout(autoRefreshTimer);autoRefreshTimer=null;}
  function scheduleAutoRefresh(delay=AUTO_REFRESH_MS){
    stopAutoRefresh();
    const backgroundNoticePolling=document.hidden&&window.Notification?.permission==='granted'&&!pushDeviceConnected;
    if((document.hidden&&!backgroundNoticePolling)||!hasRight('dialogs'))return;
    autoRefreshTimer=setTimeout(async()=>{
      if(autoRefreshBusy||listFlight){scheduleAutoRefresh();return;}
      autoRefreshBusy=true;
      void refreshClientSupportCase();
      try{
        // Confirmed histories already renew their own access. Older clients
        // still need the periodic revalidation of the selected conversation.
        await refresh(false,false,{messageChangeOnly:!!activeReadWindow||!!separateFor(currentDialog),keepPages:true});
        if(!document.hidden)window.tenantDialogueCompany?.refreshActiveCompany?.();
      }finally{autoRefreshBusy=false;scheduleAutoRefresh();}
    },delay);
  }
  let messageRevision='',companyRevision='',messageUpdateTimer=null,messageUpdateRequest=null;
  const canWatchMessages=()=>navigator.onLine!==false&&!document.hidden&&inDialogsView()&&!embeddedConversation&&
    member?.active===true&&hasRight('dialogs')&&!colleagueId();
  function stopMessageUpdates(){
    clearTimeout(messageUpdateTimer);messageUpdateTimer=null;
    messageUpdateRequest?.abort();messageUpdateRequest=null;
  }
  function scheduleMessageUpdates(delay=1000){
    if(!canWatchMessages()){stopMessageUpdates();return;}
    if(!messageRevision||messageUpdateTimer!==null||messageUpdateRequest)return;
    messageUpdateTimer=setTimeout(checkMessageUpdates,delay);
  }
  async function checkMessageUpdates(){
    messageUpdateTimer=null;
    if(!canWatchMessages())return;
    const controller=new AbortController(),version=epoch;
    const current=()=>messageUpdateRequest===controller&&version===epoch&&canWatchMessages();
    const deadline=setTimeout(()=>controller.abort(),22000);
    messageUpdateRequest=controller;
    const started=performance.now();
    let retry=1000;
    try{
      const query=new URLSearchParams({revision:messageRevision});
      if(companyRevision)query.set('company_revision',companyRevision);
      const selected=currentDialog?.provider==='connect'&&currentPage?currentDialog:null;
      if(selected){
        query.set('channel_id',selected.channel_id);
        query.set('conversation_id',selected.conversation_id);
        query.set('selected_changes','1');
      }
      const {result}=await rawApi(endpoint+'dialogs/updates?'+query,{signal:controller.signal},{optionalScopedRead:true});
      if(!current()||typeof result?.revision!=='string')return;
      const messagesChanged=result.revision!==messageRevision;
      const companyChanged=typeof result.company_revision==='string'&&result.company_revision!==companyRevision;
      if(messagesChanged||companyChanged||performance.now()-started>=1000)retry=0;
      if(messagesChanged||companyChanged){
        let liveHistory=null;
        if(messagesChanged&&(result.selected_changed??result.selected_latest)&&selected&&sameDialog(selected,currentDialog)&&!pendingDialogRoute){
          const promise=!separateFor(selected)&&(selected.lifecycle_enabled||selected.wecall||historyMergeId(currentPage))
            ?openDialog(selected,true):appendNewMessages(selected);
          liveHistory={route:selected,promise};
        }
        // A list started before the commit can have a stale snapshot.
        if(companyChanged){listFlight=null;lastListAt=0;}
        else await listFlight?.promise;
        if(!current())return;
        const companyOnly=companyChanged&&!messagesChanged;
        const list=refresh(false,false,{messageChangeOnly:true,liveHistory,keepPages:true,listOnly:companyOnly});
        const panel=companyChanged?window.tenantDialogueCompany?.refreshActiveCompany?.(true)?.then(updated=>{
          if(companyOnly&&updated&&current()&&listFlight?.promise===list)updateOpenCompanyLabel(updated);
          return updated;
        }):null;
        const [loaded,panelReady]=await Promise.all([list,panel]);
        if(loaded&&!loaded.groups_pending&&current()){
          messageRevision=result.revision;
          if(companyChanged&&panelReady!==false)companyRevision=result.company_revision;
        }else retry=1000;
      }
    }catch{retry=10000;}
    finally{
      clearTimeout(deadline);
      if(messageUpdateRequest===controller){messageUpdateRequest=null;scheduleMessageUpdates(retry);}
    }
  }
  const helperDrafts=new Map();let helperHistoryClosing=false;
  const contextKey=(kind,route=currentDialog)=>`tenant.operator.${kind}.${member?.tenant_id||''}.${member?.telegram_id||''}.${kind==='route'?'':(route?.provider||'connect')+'.'+(route?.channel_id||'')+'.'+(route?.conversation_id||'')}`;
  const widgetFullHistory=(route,revision)=>route?.provider==='operator_widget'&&route.widget_history_scope==='full'&&
    typeof revision==='string'&&/^[a-f0-9]{64}$/.test(revision)&&route.widget_revision===revision;
  let mobileWorkTimer=0,mobileRestoreFence=null;
  // A notification link wins over older durable work even after its query
  // is consumed or its read proof is revoked. Only actually displayed work
  // can replace that route for an in-document mobile resume.
  function rememberMobileRestoreRoute(route){
    if(mobileRestoreFence)mobileRestoreFence={owner:identity(member),key:dialogKey(route)};
  }
  function storeMobileDialogWork(){
    clearTimeout(mobileWorkTimer);mobileWorkTimer=0;
    const page=displayedPage,route=page?.dialog,chat=$('chatRows'),input=$('chatText'),quote=$('operatorReplyQuote');
    if(!window.matchMedia?.('(max-width:900px)').matches||!member||!inDialogsView()||
        embeddedConversation||!hasRight('dialogs'))return;
    const external=window.tenantInstagramDialogs?.mobileWork?.(member);
    if(external){
      rememberMobileRestoreRoute(external.route);
      void window.tenantDialogOnlineCache?.saveWork(member.tenant_id,member.telegram_id,{
        view:'dialogs',listScroll:operatorListScroller()?.scrollTop||0,dialog:external
      });
      return;
    }
    if(!route||route.provider!=='connect'&&!widgetFullHistory(route,route.widget_revision)||!sameDialog(route,currentDialog)||!chat||!input||
        route.search_overview_read_only||route.owner_overview_read_only||route.archive_read_only||
        route.colleague_read_only||route.case_attachment)return;
    const access=separateFor(route);
    if(access&&!access.allows(page.independent_read_scope))return;
    rememberMobileRestoreRoute(route);
    void window.tenantDialogOnlineCache?.saveWork(member.tenant_id,member.telegram_id,{
      view:'dialogs',listScroll:operatorListScroller()?.scrollTop||0,
      dialog:{route:{provider:route.provider,channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:Number(route.lead_id),
        ...(route.provider==='operator_widget'?{source_revision:route.widget_revision}:{})},
        draft:route.provider==='connect'||route.can_send===true?input.value:undefined,position:dialogReadingPosition(chat,page),
        quote:quote&&!quote.hidden&&quote.dataset.replyPending!=='true'?quote.dataset.quoteMessageId:undefined}
    });
  }
  function queueMobileWorkSave(){
    if(!window.matchMedia?.('(max-width:900px)').matches)return;
    clearTimeout(mobileWorkTimer);mobileWorkTimer=setTimeout(storeMobileDialogWork,120);
  }
  document.addEventListener('tenant-instagram-work-changed',queueMobileWorkSave);
  window.addEventListener('pagehide',storeMobileDialogWork,{capture:true});
  document.addEventListener('visibilitychange',()=>{if(document.hidden)storeMobileDialogWork();},{capture:true});
  function restoreMobileDialogWork(work){
    const dialog=work?.dialog,route=dialog?.route;
    if(work?.view!=='dialogs'||!member||!inDialogsView()||!hasRight('dialogs')||currentDialog||pendingDialogRoute||caseLinkPending||notificationDialogRoute())return;
    if(mobileRestoreFence&&(!route||mobileRestoreFence.owner!==identity(member)||mobileRestoreFence.key!==dialogKey(route)))return;
    if(Number.isFinite(work.listScroll)){listScrollTop=work.listScroll;const target=operatorListScroller();if(target)target.scrollTop=listScrollTop;}
    if(route?.provider==='connect')void openDialog(route,true,'',{keepGroupSource:true,suppressRead:true,
      readingPosition:dialog.position,workState:dialog});
    else if(route?.provider==='operator_widget'&&/^[a-f0-9]{64}$/.test(route.source_revision||''))
      void openDialog(route,true,'',{suppressRead:true,revalidateAccess:true,keepGroupSource:true,
        widgetResume:route.source_revision,readingPosition:dialog.position,workState:dialog});
    else if(route?.source_revision&&
      route.provider==='instagram'&&route.channel_id===capabilities.instagram_inbox){
      const version=epoch,opening=openRevision;
      const stillCurrent=()=>version===epoch&&opening===openRevision&&inDialogsView()&&hasRight('dialogs')&&
        !currentDialog&&!pendingDialogRoute&&!caseLinkPending&&$('operatorWorkspace')?.dataset.selected!=='true';
      if(stillCurrent())void refresh(false,true,{listOnly:true}).then(()=>{
        if(!stillCurrent())return;
        void window.tenantInstagramDialogs?.openRoute(route,{workState:dialog,stillCurrent});
      });
    }
  }
  document.addEventListener('tenant-app-first-view',event=>restoreMobileDialogWork(event.detail?.mobileWork));
  document.addEventListener('tenant-mobile-page-restored',async()=>{
    if(!member||!inDialogsView())return;
    const version=epoch,opening=openRevision;
    const work=await window.tenantDialogOnlineCache?.readWork(member.tenant_id,member.telegram_id);
    if(version===epoch&&opening===openRevision)restoreMobileDialogWork(work);
  });
  const atBottom=node=>!node||node.scrollHeight-node.scrollTop-node.clientHeight<28;
  const afterLayout=callback=>typeof window.requestAnimationFrame==='function'?window.requestAnimationFrame(callback):Promise.resolve().then(callback);
  const canCreateSupport=()=>capabilities.support?.create??hasRight('support');
  // Page admission includes scoped dialog access; a coarse module grant does not.
  // Per-dialog capabilities (including can_send) remain authoritative for actions.
  const hasRight=right=>!!member&&member.active!==false&&(
    right==='dialogs'&&typeof capabilities.pages?.dialogs==='boolean'
      ?capabilities.pages.dialogs
      :(capabilities.modules?.[right]??(member.role==='owner'||(member.permissions||[]).includes(right))));
  function closeCopilotPanel(fromHistory=false){
    const panel=$('operatorCopilot');if(!panel)return;
    panel.querySelector('[data-copilot-voice]')?.endVoice?.();
    panel.hidden=true;panel.removeAttribute('aria-modal');
    if($('operatorCopilotBackdrop'))$('operatorCopilotBackdrop').hidden=true;
    if($('operatorDialogBody'))$('operatorDialogBody').dataset.copilotOpen='false';
    $('operatorCopilotToggle')?.setAttribute('aria-expanded','false');
    if(!fromHistory&&!helperHistoryClosing&&history.state?.operatorHelper===contextKey('helper')){helperHistoryClosing=true;history.back();}
    if($('view-dialogs')?.classList.contains('active'))$('operatorCopilotToggle')?.focus({preventScroll:true});
  }
  function syncMobileViewport(){
    const height=window.visualViewport?.height||window.innerHeight;
    if(height>0)document.documentElement.style.setProperty('--operator-visual-height',`${Math.round(height)}px`);
    document.documentElement.style.setProperty('--operator-visual-top',`${Math.round(window.visualViewport?.offsetTop||0)}px`);
    syncCopilotViewport();
  }
  function syncCopilotViewport(){
    const body=$('operatorDialogBody'),panel=$('operatorCopilot'),backdrop=$('operatorCopilotBackdrop');
    if(body&&panel&&!panel.hidden){const mobile=!!window.matchMedia?.('(max-width: 900px)').matches;body.dataset.copilotOpen=String(mobile);if(backdrop)backdrop.hidden=!mobile;}
  }
  window.visualViewport?.addEventListener('resize',syncMobileViewport,{passive:true});
  window.visualViewport?.addEventListener('scroll',syncMobileViewport,{passive:true});
  window.addEventListener('resize',syncMobileViewport,{passive:true});
  syncMobileViewport();
  const copilotText=key=>({question:{ru:'Вопрос',az:'Sual',en:'Question'},title:{ru:'AI-помощник',az:'AI köməkçi',en:'AI assistant'},voice:{ru:'Голосовой разговор с AI',az:'AI ilə səsli söhbət',en:'Voice conversation with AI'},solution:{ru:'Найти решение',az:'Həll yolu tap',en:'Find solution'},instruction:{ru:'Своя инструкция',az:'AI-yə tapşırıq ver',en:'Custom instruction'},prompt:{ru:'Инструкция для AI (не отправляется клиенту)',az:'AI üçün tapşırıq (müştəriyə göndərilmir)',en:'Instruction for AI (not sent to customer)'},ask:{ru:'Спросить AI',az:'AI-dən soruş',en:'Ask AI'},clear:{ru:'Очистить контекст',az:'Konteksti təmizlə',en:'Clear context'},knowledge:{ru:'Проверенные источники',az:'Təsdiqlənmiş mənbələr',en:'Verified sources'},working:{ru:'AI готовит ответ…',az:'AI cavab hazırlayır…',en:'AI is preparing…'},failed:{ru:'Не удалось получить ответ. Проверьте лимит и настройки Chat AI.',az:'Cavab alınmadı. AI limitini və ayarlarını yoxlayın.',en:'Could not get a response. Check Chat AI settings and limits.'},replace:{ru:'Заменить текущий текст сообщения ответом AI?',az:'Mövcud mesaj mətni AI cavabı ilə əvəz edilsin?',en:'Replace the current message with the AI reply?'},mediaConsent:{ru:'Для этого ответа Copilot может передать OpenAI до 2 последних фото и извлечь текст максимум из 2 последних PDF, TXT или DOCX из текущего диалога (не более 4 файлов). Продолжить?',az:'Bu cavab üçün Copilot cari dialoqdan son 2-yə qədər şəkli OpenAI-a göndərə və son 2 PDF, TXT və ya DOCX faylından mətn çıxara bilər (cəmi ən çox 4 fayl). Davam edilsin?',en:'For this reply, Copilot may send up to 2 recent photos to OpenAI and extract text from up to 2 recent PDF, TXT, or DOCX files in this conversation (4 files maximum). Continue?'},context:{ru:'Учтено',az:'Nəzərə alındı',en:'Used'},messages:{ru:'сообщений',az:'mesaj',en:'messages'},voices:{ru:'транскрипций аудио',az:'audio transkripsiyası',en:'audio transcripts'},images:{ru:'фото',az:'şəkil',en:'photos'},documents:{ru:'документов',az:'sənəd',en:'documents'},skipped:{ru:'Не удалось учесть',az:'Nəzərə alınmadı',en:'Could not include'},contextDetails:{ru:'Подробности',az:'Ətraflı',en:'Details'},contextReason:{ru:'тип — причина',az:'növ — səbəb',en:'type — reason'},skip_confirmation_required:{ru:'не включено без подтверждения',az:'təsdiq olmadan daxil edilmədi',en:'not included without confirmation'},skip_transcription_unavailable:{ru:'нет сохранённой транскрипции',az:'saxlanmış transkripsiya yoxdur',en:'no saved transcription'},skip_video_not_analyzed:{ru:'видео не анализировалось',az:'video təhlil edilməyib',en:'video was not analyzed'},skip_media_unavailable:{ru:'вложение недоступно или неподдерживаемого формата',az:'əlavə əlçatan deyil və ya format dəstəklənmir',en:'attachment unavailable or unsupported'},skip_rate_limited:{ru:'Connect ограничил запросы',az:'Connect sorğuları məhdudlaşdırdı',en:'Connect rate limit'},skip_model_no_vision:{ru:'модель не поддерживает изображения',az:'model şəkilləri dəstəkləmir',en:'model does not support images'},skip_context_limit:{ru:'сообщение вне выбранного контекста',az:'mesaj kontekstdən kənardadır',en:'message outside selected context'},skip_media_count_limit:{ru:'превышен лимит количества файлов',az:'fayl sayı limiti aşılıb',en:'file count limit reached'},skip_image_count_limit:{ru:'превышен лимит изображений',az:'şəkil limiti aşılıb',en:'image limit reached'},skip_document_count_limit:{ru:'превышен лимит документов',az:'sənəd limiti aşılıb',en:'document limit reached'},skip_media_byte_limit:{ru:'превышен лимит размера файлов',az:'fayl ölçüsü limiti aşılıb',en:'file size limit reached'},cleared:{ru:'Внутренний контекст очищен.',az:'Daxili kontekst təmizləndi.',en:'Internal context cleared.'}}[key]?.[i18n.language]||'AI assistant');
  const mediaAdmissionReasons={"ai_spend_media_price_unknown": {"ru": "Не настроен тариф ASR для выбранной модели.", "az": "Seçilmiş model üçün ASR tarifi qurulmayıb.", "en": "The selected model has no configured ASR tariff."}, "ai_spend_budget_exhausted": {"ru": "Исчерпан денежный лимит AI.", "az": "AI pul limiti tükənib.", "en": "The AI spending limit is exhausted."}, "ai_call_limit_exhausted": {"ru": "Исчерпан дневной лимит вызовов AI.", "az": "Gündəlik AI sorğu limiti tükənib.", "en": "The daily AI call limit is exhausted."}, "media_authority_changed": {"ru": "Сообщение, назначение агента или настройки изменились.", "az": "Mesaj, agent təyinatı və ya ayarlar dəyişib.", "en": "The message, agent assignment or settings changed."}, "source_access_denied": {"ru": "Нет доступа к источнику аудио.", "az": "Səs mənbəyinə giriş yoxdur.", "en": "Access to the audio source was denied."}, "media_admission_failed": {"ru": "Вызов ASR не допущен. Проверьте настройки AI.", "az": "ASR sorğusuna icazə verilmədi. AI ayarlarını yoxlayın.", "en": "ASR admission failed. Check AI settings."}};
  const mediaAdmissionReason=code=>mediaAdmissionReasons[code]?.[i18n.language]||'';
  const mediaSkipReason=reason=>mediaAdmissionReason(reason)||copilotText('skip_'+String(reason||'media_unavailable'));
  const copilotTemplateText=key=>({title:{ru:'Шаблоны вопросов',az:'Sual şablonları',en:'Question templates'},create:{ru:'Создать шаблон',az:'Şablon yarat',en:'Create template'},name:{ru:'Название',az:'Ad',en:'Name'},question:{ru:'Текст вопроса',az:'Sualın mətni',en:'Question text'},save:{ru:'Сохранить шаблон',az:'Şablonu saxla',en:'Save template'},cancel:{ru:'Отмена',az:'Ləğv et',en:'Cancel'},edit:{ru:'Изменить',az:'Dəyiş',en:'Edit'},delete:{ru:'Удалить',az:'Sil',en:'Delete'},deleteConfirm:{ru:'Удалить этот шаблон вопроса?',az:'Bu sual şablonu silinsin?',en:'Delete this question template?'},limit:{ru:'Можно сохранить не более 20 шаблонов.',az:'Ən çox 20 şablon saxlamaq olar.',en:'You can save up to 20 templates.'},empty:{ru:'Сохранённых шаблонов пока нет.',az:'Hələ saxlanmış şablon yoxdur.',en:'No saved templates yet.'},saveFailed:{ru:'Не удалось сохранить шаблон в этом браузере.',az:'Şablonu bu brauzerdə saxlamaq mümkün olmadı.',en:'Could not save the template in this browser.'},insertResult:{ru:'Вставить в сообщение',az:'Mesaja əlavə et',en:'Use in message'},staleResult:{ru:'Этот ответ относится к прежнему назначению диалога. Получите новый ответ.',az:'Bu cavab dialoqun əvvəlki təyinatına aiddir. Yeni cavab alın.',en:'This answer belongs to an earlier dialogue assignment. Get a new answer.'},inserted:{ru:'Черновик сообщения обновлён. Ничего не отправлено.',az:'Mesaj qaralaması yeniləndi. Heç nə göndərilmədi.',en:'Message draft updated. Nothing was sent.'}}[key]?.[i18n.language]||'Template');
  const copilotContextSignature=route=>JSON.stringify([dialogKey(route),route?.agent_id||'',route?.agent_mode||'',route?.assignment_revision||'',route?.agent_version||'']);
  async function copilotRequestIdentity(route,logical,current){
    const scope=identity(member)+'|'+dialogKey(route),owner=identity(member);
    const input=JSON.stringify([owner,route.provider||'connect',String(route.lead_id),route.channel_id||'',route.conversation_id||'',logical]);
    const digest=[...new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(input)))].map(byte=>byte.toString(16).padStart(2,'0')).join('');
    if(owner!==identity(member)||!current())throw new Error(t('companyChanged'));
    let bucket=pendingCopilotRequests.get(scope);
    if(bucket?.has(digest))return {scope,digest,id:bucket.get(digest)};
    const total=[...pendingCopilotRequests.values()].reduce((n,values)=>n+values.size,0);
    if((bucket?.size||0)>=COPILOT_PENDING_PER_DIALOG||total>=COPILOT_PENDING_TOTAL)throw new Error(({ru:'Есть незавершённые запросы AI. Проверьте их состояние перед новой операцией.',az:'Tamamlanmamış AI sorğuları var. Yeni əməliyyatdan əvvəl statusu yoxlayın.',en:'There are unresolved AI requests. Check their status before starting another operation.'}[i18n.language]));
    if(!bucket){bucket=new Map();pendingCopilotRequests.set(scope,bucket);}
    const id=crypto.randomUUID();bucket.set(digest,id);return {scope,digest,id};
  }
  function finishCopilotRequest(handle){
    if(!handle)return;
    const bucket=pendingCopilotRequests.get(handle.scope);
    if(bucket?.get(handle.digest)!==handle.id)return;
    bucket.delete(handle.digest);if(!bucket.size)pendingCopilotRequests.delete(handle.scope);
  }

  const copilotTemplateStyle=document.createElement('style');copilotTemplateStyle.textContent='.operator-copilot-templates{display:grid;gap:8px;margin:8px 0}.operator-copilot-template-list{display:grid;gap:6px}.operator-copilot-template-row{display:flex;align-items:center;gap:6px}.operator-copilot-template-row [data-template-use]{flex:1;min-width:0;text-align:left;overflow-wrap:anywhere}.operator-copilot-template-row button{min-height:36px}.operator-copilot-templates label{display:grid;gap:4px}.operator-copilot-templates input,.operator-copilot-templates textarea{width:100%;box-sizing:border-box;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:8px}.operator-copilot-templates textarea{min-height:90px;resize:vertical}@media(max-width:900px){.operator-copilot-template-row button{min-height:44px}.operator-copilot-templates .operator-copilot-actions button{flex:1;min-height:44px}}';document.head.append(copilotTemplateStyle);
  function contextCount(key,value,language){const count=Math.max(0,Number(value)||0);if(language==='ru'){const rest=count%100,last=rest%10;let form;if(key==='messages')form=rest>=11&&rest<=14?'сообщений':last===1?'сообщение':last>=2&&last<=4?'сообщения':'сообщений';else if(key==='voices')form=rest>=11&&rest<=14?'транскрипций аудио':last===1?'транскрипция аудио':last>=2&&last<=4?'транскрипции аудио':'транскрипций аудио';else if(key==='documents')form=rest>=11&&rest<=14?'документов':last===1?'документ':last>=2&&last<=4?'документа':'документов';else form='фото';return `${count} ${form}`;}const forms={az:{messages:'mesaj',voices:'audio transkripsiyası',images:'şəkil',documents:'sənəd'},en:{messages:count===1?'message':'messages',voices:count===1?'audio transcript':'audio transcripts',images:count===1?'photo':'photos',documents:count===1?'document':'documents'}}[language]||{messages:'messages',voices:'audio transcripts',images:'photos',documents:'documents'};return `${count} ${forms[key]}`;}
  function showCopilotContext(usage){const box=$('operatorAIContextUsage');if(!box)return;box.replaceChildren();if(!usage||!Number.isFinite(Number(usage.messages))){box.hidden=true;return;}box.hidden=false;const language=i18n.language||'en';const number=(value)=>Math.max(0,Number(value)||0);const counts=[['messages',usage?.messages],['voices',usage?.voice_transcriptions],['images',usage?.images],['documents',usage?.documents]].filter(([,value])=>number(value)>0);const summary=document.createElement('span');summary.textContent=copilotText('context')+': '+(counts.length?counts.map(([key,value])=>contextCount(key,value,language)).join(' · '):contextCount('messages',0,language));box.append(summary);if(number(usage.saved_visual_observations)){const saved=document.createElement('span');saved.textContent=' · '+number(usage.saved_visual_observations)+' '+({ru:'сохранённых наблюдений фото',az:'saxlanmış şəkil müşahidəsi',en:'saved photo observations'}[language]||'saved photo observations');box.append(saved);}const skipped=Array.isArray(usage?.skipped)?usage.skipped:[];if(skipped.length){const intro=document.createElement('span');intro.textContent=` · ${copilotText('skipped')}: ${skipped.length}`;box.append(intro);const details=document.createElement('details');const summaryNode=document.createElement('summary');summaryNode.textContent=copilotText('contextDetails');const list=document.createElement('ul');for(const item of skipped){const li=document.createElement('li');const kind=({voice:{ru:'голосовое',az:'səs',en:'voice'},image:{ru:'фото',az:'şəkil',en:'photo'},document:{ru:'документ',az:'sənəd',en:'document'},video:{ru:'видео',az:'video',en:'video'}}[item?.kind]?.[language])||item?.kind||'attachment';li.textContent=kind+' — '+mediaSkipReason(item?.reason);list.append(li);}details.append(summaryNode,list);box.append(details);}}
  const replyText=key=>({action:{ru:'Ответить',az:'Cavabla',en:'Reply'},unavailable:{ru:'Ответ недоступен: идентификатор сообщения не сохранён.',az:'Cavab əlçatan deyil: mesajın identifikatoru saxlanılmayıb.',en:'Reply unavailable: the message identifier was not saved.'},copy:{ru:'Копировать текст',az:'Mətni kopyala',en:'Copy text'},copied:{ru:'Текст скопирован',az:'Mətn kopyalandı',en:'Text copied'},copyFailed:{ru:'Не удалось скопировать текст',az:'Mətni kopyalamaq olmadı',en:'Could not copy text'},closeMenu:{ru:'Закрыть меню',az:'Menyunu bağla',en:'Close menu'},preview:{ru:'Ответ на сообщение',az:'Mesaja cavab',en:'Reply to message'},pending:{ru:'Предыдущий ответ ожидает проверки отправки',az:'Əvvəlki cavabın göndərilməsi yoxlanmalıdır',en:'The previous reply needs a send status check'},remove:{ru:'Убрать цитату',az:'Sitatı sil',en:'Remove quote'}}[key]?.[i18n.language]||'Reply');
  const messageCopyText=message=>String(message?.has_transcription?(message.audio_transcript||message.body||''):(isAttachmentMessage(message)?attachmentCaption(message):message?.body||'')).replace(/\[Attachment pending_processing: contents not read\]/gi,'').replace(/\[CRM:[^\]]*\]/gi,'').trim();
  const copyControlMarkup=message=>messageCopyText(message)?`<span class="operator-copy-control"><span data-copy-status role="status" aria-live="polite"></span><button type="button" class="operator-copy-message" data-copy-message="${esc(message.id||message.external_id||'')}" aria-label="${esc(replyText('copy'))}" title="${esc(replyText('copy'))}"><svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg></button></span>`:'';
  const deliveryCopy=state=>({ru:{sent:'Отправлено',delivered:'Доставлено',read:'Прочитано',pending:'Ожидает отправки',retrying:'Отправка готовится',failed:'Ошибка доставки',unknown:'Статус неизвестен'},az:{sent:'Göndərilib',delivered:'Çatdırılıb',read:'Oxunub',pending:'Göndərilmə gözlənilir',retrying:'Göndərmə hazırlanır',failed:'Çatdırılma xətası',unknown:'Status məlum deyil'},en:{sent:'Sent',delivered:'Delivered',read:'Read',pending:'Waiting to send',retrying:'Preparing send',failed:'Delivery failed',unknown:'Status unknown'}}[i18n.language]||{})[state]||state;
  function retainDeliveryEvidence(previous,page){
    if(!previous||!sameDialog(previous.dialog,page.dialog))return;
    const key=m=>m.direction==='outgoing'&&m.source==='connect'&&m.external_id&&m.source_channel_id&&m.source_conversation_id?JSON.stringify([m.id,m.external_id,m.source_channel_id,m.source_conversation_id,m.source_lead_id]):null;
    const known=new Map((previous.messages||[]).map(m=>[key(m),m]));
    const rank={sent:1,delivered:2,read:3};
    for(const message of page.messages||[]){
      const id=key(message),old=id&&known.get(id);if(!old)continue;
      if(old.provider_message_id&&message.provider_message_id&&old.provider_message_id!==message.provider_message_id)continue;
      const before=old.delivery_state,after=message.delivery_state;
      if((['delivered','read'].includes(before)&&(rank[after]||0)<rank[before])||(before==='sent'&&['pending','retrying','unknown',undefined].includes(after))||(before==='failed'&&['pending','retrying','sent',undefined].includes(after)))message.delivery_state=before;
    }
  }
  function deliveryMarkup(message){
    if(message.direction!=='outgoing')return '';
    const state=message.delivery_state;if(!['sent','delivered','read','pending','retrying','failed','unknown'].includes(state))return '';
    const label=deliveryCopy(state);
    if(!['sent','delivered','read'].includes(state))return `<span class="operator-delivery-note" data-delivery-state="${esc(state)}" role="status" title="${esc(label)}">${esc(label)}</span>`;
    const count={sent:1,delivered:2,read:2}[state],width=14+5*(count-1);
    return `<span class="operator-delivery-ticks" data-delivery-state="${state}" role="img" aria-label="${esc(label)}" title="${esc(label)}"><svg aria-hidden="true" width="${width}" height="14" viewBox="0 0 ${20+7*(count-1)} 20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${Array.from({length:count},(_,index)=>'<path d="m2 10 4 4 10-10" transform="translate('+(index*7)+' 0)"/>').join('')}</svg></span>`;
  }
  const completionText=key=>({complete:{ru:'Завершить обращение',az:'Müraciəti tamamla',en:'Complete request'},heading:{ru:'Результат обращения',az:'Müraciətin nəticəsi',en:'Request outcome'},resolved:{ru:'Решено и подтверждено',az:'Həll edildi və təsdiqləndi',en:'Resolved and confirmed'},unknown:{ru:'Рекомендации даны, результат неизвестен',az:'Tövsiyə verildi, nəticə məlum deyil',en:'Advice given, result unknown'},unresolved:{ru:'Не решено',az:'Həll edilməyib',en:'Unresolved'},info:{ru:'Информационная консультация',az:'Məlumat məsləhəti',en:'Informational'},note:{ru:'Комментарий сотрудника (необязательно)',az:'Əməkdaşın qeydi (məcburi deyil)',en:'Employee note (optional)'},propose:{ru:'Предложить добавить опыт в базу знаний',az:'Təcrübəni bilik bazasına əlavə etməyi təklif et',en:'Propose adding this experience to Knowledge'},save:{ru:'Завершить обращение',az:'Müraciəti tamamla',en:'Complete request'},case:{ru:'Создать кейс с AI',az:'AI ilə hal yarat',en:'Create case with AI'},done:{ru:'Обращение завершено. Публикация знания не выполнялась.',az:'Müraciət tamamlandı. Bilik dərc edilmədi.',en:'Request completed. No knowledge was published.'},creating:{ru:'Подготовка кандидата кейса…',az:'Hal namizədi hazırlanır…',en:'Preparing a case candidate…'},caseReady:{ru:'Кандидат открыт в редакторе кейсов для проверки.',az:'Namizəd yoxlama üçün hallar redaktorunda açıldı.',en:'Candidate opened in the case editor for review.'},close:{ru:'Закрыть',az:'Bağla',en:'Close'}}[key]?.[i18n.language]||'');
  function notice(text){const node=$('operatorNotice');if(node&&node.textContent!==(text||''))node.textContent=text||'';}
  const manualCaseCopy=key=>({ru:{intro:'Создать обращение по этому диалогу?',pending:'Предыдущий запрос ещё не подтверждён. Можно проверить тот же запрос.',check:'Проверить сохранённый запрос',mismatch:'Сервер не подтвердил точное обращение. Создание приостановлено; проверьте обращение в CRM.',storage:'Не удалось сохранить запрос в этом браузере. Обращение не создавалось.',cancel:'Закрыть'},az:{intro:'Bu dialoq üzrə müraciət yaradılsın?',pending:'Əvvəlki sorğu hələ təsdiqlənməyib. Eyni sorğunu yoxlamaq olar.',check:'Saxlanmış sorğunu yoxla',mismatch:'Server dəqiq müraciəti təsdiqləmədi. Yaratma dayandırılıb; CRM-də müraciəti yoxlayın.',storage:'Sorğunu bu brauzerdə saxlamaq olmadı. Müraciət yaradılmadı.',cancel:'Bağla'},en:{intro:'Create a case for this conversation?',pending:'The previous request is unconfirmed. Check the same request.',check:'Check saved request',mismatch:'The server did not confirm the exact case. Creation is on hold; check the case in CRM.',storage:'Could not save this request in the browser. No case was created.',cancel:'Close'}}[i18n.language]||{})[key]||key;
  const caseCreationText=key=>({
    ru:{title:'Заголовок обращения',description:'Описание обращения',employeeRequest:'Что требуется сотруднику',savedWithoutAccess:'Обращение создано. У вас нет права просмотра.',priority:'Приоритет',normal:'Обычный',high:'Высокий',urgent:'Срочный'},
    az:{title:'Müraciətin başlığı',description:'Müraciətin təsviri',employeeRequest:'Əməkdaşdan nə tələb olunur',savedWithoutAccess:'Müraciət yaradıldı. Baxış icazəniz yoxdur.',priority:'Prioritet',normal:'Adi',high:'Yüksək',urgent:'Təcili'},
    en:{title:'Case title',description:'Case description',employeeRequest:'What the employee needs to do',savedWithoutAccess:'Case created. You do not have permission to view it.',priority:'Priority',normal:'Normal',high:'High',urgent:'Urgent'}
  }[i18n.language]||{})[key]||key;
  const manualCompanyRequired='support_dialog_company_required';
  const manualCompanyText=key=>({
    ru:{required:'Сначала выберите компанию в этом диалоге. Заполненные поля сохранены.',choose:'Выбрать компанию',back:'Вернуться к обращению'},
    az:{required:'Əvvəlcə bu dialoqda şirkəti seçin. Doldurulmuş sahələr saxlanılıb.',choose:'Şirkəti seç',back:'Müraciətə qayıt'},
    en:{required:'Choose a company in this dialogue first. Your changes are kept.',choose:'Choose company',back:'Return to case'}
  }[i18n.language]||{})[key]||key;
  const manualCaseFlights=new Set();
  const canCreateManualCase=route=>!route?.lifecycle_enabled||(route.can_send===true&&route.lifecycle?.state==='accepted'&&String(route.lifecycle.operator_id)===String(member?.telegram_id)&&typeof route.lifecycle.id==='string'&&!!route.lifecycle.id&&Number.isSafeInteger(route.lifecycle.revision)&&route.lifecycle.revision>=0);
  function manualCaseKey(route){
    const legacy='tenant.operator.manual-case.'+identity(member)+'.'+String(route.lead_id);
    const scoped=legacy+'.'+JSON.stringify([route.provider||'connect',route.channel_id,route.conversation_id,route.lifecycle?.id||null]);
    try{
      if(sessionStorage.getItem(scoped)!==null)return scoped;
      // Recover pre-existing unresolved commands only after the exact payload
      // proof below. New intents never use these lead-only keys.
      const previous=route.lifecycle?.id&&legacy+'.'+JSON.stringify([route.channel_id,route.conversation_id,route.lifecycle.id]);
      for(const key of [previous,legacy]){
        const payload=key&&JSON.parse(sessionStorage.getItem(key)||'null')?.payload;
        if(payload&&payload.channel_id===route.channel_id&&payload.conversation_id===route.conversation_id&&
          (!payload.episode_id||payload.episode_id===route.lifecycle?.id))return key;
      }
    }catch{}
    return scoped;
  }
  function hasPendingManualCase(route){
    try{return sessionStorage.getItem(manualCaseKey(route))!==null;}catch{return false;}
  }
  const canOpenManualCase=route=>canCreateManualCase(route)||hasPendingManualCase(route);
  function openManualCaseCompany(route,same,restore){
    if(!same()||!sameDialog(route,currentDialog)||!inDialogsView())return null;
    const toggle=$('operatorCompanyPanelOpen');
    if(!toggle?.isConnected||toggle.hidden||toggle.disabled)return null;
    if(!$('operatorCompanyPanel')?.open)toggle.click();
    const panel=$('operatorCompanyPanel'),header=panel?.querySelector('.operator-client-panel-header');
    if(!panel?.open||!header)return null;
    const back=document.createElement('button');back.type='button';back.textContent=manualCompanyText('back');
    back.dataset.manualCaseCompanyBack='';header.append(back);
    const close=$('operatorCompanyPanelClose');
    const observer=new MutationObserver(()=>{if(!panel.open||!panel.isConnected)restore();});
    observer.observe(panel,{attributes:true,attributeFilter:['open']});
    back.onclick=()=>{close?.click();restore();};
    $('operatorCompanyTab-main')?.click();
    (panel.querySelector('#operatorDialogueCompanyPicker input:not([hidden])')||back).focus({preventScroll:true});
    return ()=>{observer.disconnect();back.remove();};
  }
  async function openManualCaseCreate(source,button,isCurrent,external=null){
    if(button.disabled||$('operatorCreateCaseModal')||!canCreateSupport()||!hasRight('dialogs')||!canOpenManualCase(source))return;
    button.disabled=true;
    const owner=identity(member),version=epoch,key=external?JSON.stringify(['external-case',owner,source.provider,source.channel_id,source.conversation_id,external.revision]):manualCaseKey(source);
    let invalidated=false,ownedModal=null;
    const same=()=>!invalidated&&version===epoch&&owner===identity(member)&&canCreateSupport()&&hasRight('dialogs')&&isCurrent();
    try{
      let saved;try{saved=JSON.parse(sessionStorage.getItem(key)||'null');}catch{throw Error(manualCaseCopy('mismatch'));}
      let route={...source};
      if(!route.channel_id||!route.conversation_id){const history=await api('dialogs/history?'+new URLSearchParams({provider:'connect',lead_id:source.lead_id}));route=history.dialog||{};}
      if(!same())return;
      if(route.provider&&(external?!['tiktok','instagram'].includes(route.provider):route.provider!=='connect')||!route.channel_id||!route.conversation_id||String(route.lead_id)!==String(source.lead_id))throw Error(manualCaseCopy('mismatch'));
      if(saved&&(!saved.payload||String(saved.payload.expected_tenant_id)!==String(member.tenant_id)||String(saved.payload.expected_user_id)!==String(member.telegram_id)||String(saved.payload.lead_id)!==String(route.lead_id)||saved.payload.channel_id!==route.channel_id||saved.payload.conversation_id!==route.conversation_id))throw Error(manualCaseCopy('mismatch'));
      const modal=ownedModal=document.createElement('div');modal.id='operatorCreateCaseModal';modal.className='operator-complete-modal';
      const card=document.createElement('section');card.className='operator-complete-card';card.setAttribute('role','dialog');card.setAttribute('aria-modal','true');card.setAttribute('aria-labelledby','operatorCreateCaseTitle');
      const title=document.createElement('h2');title.id='operatorCreateCaseTitle';title.textContent=t('createTicket');
      const form=document.createElement('form'),intro=document.createElement('p');intro.textContent=manualCaseCopy('intro');
      const status=document.createElement('p');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
      const caseTitleLabel=document.createElement('label'),caseTitle=document.createElement('input');
      caseTitleLabel.textContent=caseCreationText('title');caseTitle.name='title';caseTitle.required=true;caseTitle.maxLength=160;
      caseTitleLabel.append(caseTitle);
      const descriptionLabel=document.createElement('label'),description=document.createElement('textarea');
      descriptionLabel.textContent=caseCreationText('description');description.required=true;description.maxLength=1000;description.rows=3;
      description.name='description';descriptionLabel.append(description);
      const requestLabel=document.createElement('label'),employeeRequest=document.createElement('textarea');
      requestLabel.textContent=caseCreationText('employeeRequest');
      employeeRequest.name='employee_request';employeeRequest.required=true;employeeRequest.maxLength=1000;employeeRequest.rows=3;
      requestLabel.append(employeeRequest);
      const priorityLabel=document.createElement('label'),priority=document.createElement('select');
      priorityLabel.textContent=caseCreationText('priority');priority.id='operatorCreateCasePriority';
      for(const value of ['normal','high','urgent']){
        const option=document.createElement('option');option.value=value;option.textContent=caseCreationText(value);priority.append(option);
      }
      priorityLabel.append(priority);
      const actions=document.createElement('div'),submit=document.createElement('button'),cancel=document.createElement('button'),chooseCompany=document.createElement('button');
      actions.className='operator-complete-actions';
      submit.type='submit';submit.className='primary';submit.textContent=t('createTicket');
      cancel.type='button';cancel.className='outline';cancel.textContent=manualCaseCopy('cancel');
      chooseCompany.type='button';chooseCompany.className='outline';chooseCompany.hidden=true;
      chooseCompany.textContent=manualCompanyText('choose');
      actions.append(submit,chooseCompany,cancel);form.append(intro,caseTitleLabel,descriptionLabel,requestLabel,priorityLabel,status,actions);
      card.append(title,form);modal.append(card);document.body.append(modal);
      const paintSaved=()=>{
        if(!saved)return;
        if(saved.payload.description){
          caseTitle.value=saved.payload.title||saved.payload.description.slice(0,160);caseTitle.disabled=true;
          description.value=saved.payload.description;description.disabled=true;
          employeeRequest.value=saved.payload.employee_request||saved.payload.next_steps||'';employeeRequest.disabled=true;
          priority.value=saved.payload.priority||'normal';priority.disabled=true;
        }
        submit.textContent=manualCaseCopy('check');submit.disabled=manualCaseFlights.has(key);
        status.textContent=manualCaseCopy('pending');
      };paintSaved();
      let posting=false,companyNeeded=false,companyNavigation=null;
      for(const field of [caseTitle,description,employeeRequest]){
        field.oninput=()=>{field.setCustomValidity('');if(!companyNeeded)status.textContent='';};
      }
      const scopes=['tenant-profile','tenant-auth-invalid','tenant-auth-pending','tenant-chat-render','tenant-chat-close','tenant-view'];
      const leaveCompany=()=>{const stop=companyNavigation;companyNavigation=null;stop?.();};
      const dispose=()=>{leaveCompany();modal.remove();document.removeEventListener('keydown',onKey,true);
        for(const type of scopes)document.removeEventListener(type,onScope);};
      const onScope=event=>{
        if(['tenant-auth-invalid','tenant-auth-pending'].includes(event.type)||event.type==='tenant-view'&&event.detail?.view!=='dialogs')invalidated=true;
        if(!same()){dispose();button.disabled=false;}
      };
      const restore=()=>{
        if(!modal.isConnected||!modal.hidden)return;
        leaveCompany();if(!same()){dispose();return;}
        modal.hidden=false;modal.style.removeProperty('display');modal.inert=false;
        chooseCompany.focus({preventScroll:true});
      };
      chooseCompany.onclick=()=>{
        if(posting||!companyNeeded||!same())return;
        modal.hidden=true;modal.style.display='none';modal.inert=true;
        const stop=external?external.chooseCompany?.(restore,manualCompanyText('back')):openManualCaseCompany(route,same,restore);
        if(typeof stop==='function')companyNavigation=stop;else restore();
      };
      const close=()=>{if(posting)return;dispose();if(same()){button.disabled=false;button.focus();}};cancel.onclick=close;modal.onclick=event=>{if(event.target===modal)close();};
      const onKey=event=>{if(!modal.isConnected||modal.hidden)return;if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();}else if(event.key==='Tab'){const controls=[...card.querySelectorAll('button,input,select,textarea')].filter(node=>!node.disabled&&!node.hidden);if(!controls.length)return;const first=controls[0],last=controls.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}else if(!card.contains(document.activeElement)){event.preventDefault();first.focus();}}};document.addEventListener('keydown',onKey,true);for(const type of scopes)document.addEventListener(type,onScope);
      form.onsubmit=async event=>{
        event.preventDefault();if(posting||manualCaseFlights.has(key)||!same())return;
        if(!saved?.payload.description){
          if(!external&&sameDialog(route,currentDialog)&&route.lifecycle?.id===currentDialog.lifecycle?.id&&
            (currentDialog.lifecycle?.revision??0)>=(route.lifecycle?.revision??0))route={...route,...currentDialog};
          if(!canCreateManualCase(route)){
            status.textContent=({ru:'Диалог изменился. Обращение не отправлено. Черновик сохранён в форме.',az:'Dialoq dəyişib. Müraciət göndərilməyib. Qaralama formadadır.',en:'The conversation changed. The case was not submitted. Your draft is still in the form.'})[i18n.language];
            return;
          }
          for(const [field,label] of [[caseTitle,'title'],[description,'description'],[employeeRequest,'employeeRequest']]){
            if(!field.value.trim()){field.setCustomValidity(caseCreationText(label));field.reportValidity();return;}
          }
          const content={title:caseTitle.value.trim(),description:description.value.trim(),employee_request:employeeRequest.value.trim(),priority:priority.value};
          const base=saved?.payload||{request_id:crypto.randomUUID(),lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id,
            expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id,...(route.lifecycle_enabled?{episode_id:route.lifecycle.id,expected_revision:route.lifecycle.revision}:{})};
          const proposed={...saved,payload:{...base,...content}};
          try{sessionStorage.setItem(key,JSON.stringify(proposed));saved=proposed;}catch{status.textContent=manualCaseCopy('storage');return;}
        }
        companyNeeded=false;chooseCompany.hidden=true;paintSaved();posting=true;manualCaseFlights.add(key);submit.disabled=true;cancel.disabled=true;
        try{
          const payload=saved.payload;
          if(external){
            await external.create('ticket',payload.request_id,{title:payload.title,description:payload.description,
              priority:payload.priority,next_steps:payload.employee_request});
            sessionStorage.removeItem(key);dispose();
            if(same()){document.dispatchEvent(new CustomEvent('tenant-support-changed'));external.refresh();}
            return;
          }
          const {result:created}=await rawApi(endpoint+'support-tickets',{method:'POST',body:JSON.stringify(payload),
            signal:window.AbortSignal?.timeout?.(20000)});
          const ticket=created?.ticket,receipt=created?.create_receipt;
          const writeOnly=created?.readable===false&&receipt?.request_id===payload.request_id
            &&String(receipt.tenant_id)===String(payload.expected_tenant_id)&&String(receipt.actor_id)===String(payload.expected_user_id);
          const readable=created?.readable!==false&&/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(ticket?.id||'')
            &&String(ticket.tenant_id)===String(payload.expected_tenant_id)&&ticket.create_request_id===payload.request_id
            &&String(ticket.lead_id)===String(payload.lead_id)&&ticket.channel_id===payload.channel_id&&ticket.conversation_id===payload.conversation_id;
          if(!writeOnly&&!readable)throw Error(manualCaseCopy('mismatch'));
          sessionStorage.removeItem(key);dispose();
          const shown=owner===identity(member)&&hasRight('dialogs')&&sameDialog(route,currentDialog)&&(same()||inDialogsView());
          if(same()||shown){
            if(shown&&!canCreateManualCase(currentDialog))button.remove();
            else if(button.isConnected){button.disabled=false;button.focus({preventScroll:true});}
            const feedback=shown?$('operatorChatError'):$('supportNotice');
            if(feedback)feedback.textContent=writeOnly?caseCreationText('savedWithoutAccess'):t('ticketSaved');
            const event=created.case_created_event;
            if(readable&&shown&&event?.id==='support-case:'+ticket.id)showLifecycleTimelineEvent(event,'case_created');
          }
          if(owner===identity(member))document.dispatchEvent(new CustomEvent('tenant-support-changed'));
        }catch(error){
          const rejected=!saved?.uncertain&&[400,409,413,415].includes(error.status);
          if(rejected){sessionStorage.removeItem(key);saved=null;}
          else if(saved){
            saved.uncertain=true;
            try{sessionStorage.setItem(key,JSON.stringify(saved));}catch{}
          }
          if(modal.isConnected&&same()){
            companyNeeded=rejected&&error.status===409&&error.errorCode===manualCompanyRequired;
            if(rejected){caseTitle.disabled=false;description.disabled=false;employeeRequest.disabled=false;priority.disabled=false;submit.textContent=t('createTicket');}
            const toggle=$('operatorCompanyPanelOpen');
            chooseCompany.hidden=!(companyNeeded&&(external?typeof external.chooseCompany==='function':sameDialog(route,currentDialog)&&toggle?.isConnected&&!toggle.hidden&&!toggle.disabled));
            status.textContent=companyNeeded?manualCompanyText('required'):rejected?error.message:error.message+' '+manualCaseCopy('pending');
          }
          if(rejected&&!companyNeeded&&!external&&route.lifecycle_enabled&&error.status===409&&same()){
            // Keep editable fields on conflicts; only close after new
            // authority proves this exact episode no longer belongs to us.
            try{
              const query=new URLSearchParams({provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id});
              const {dialog:fresh}=await api('dialogs/history?'+query);
              if(same()&&sameDialog(route,fresh)){
                if(fresh.lifecycle?.id!==route.lifecycle?.id||!canCreateManualCase(fresh)){
                  dispose();button.disabled=false;await openDialog(fresh,true);
                  if(owner===identity(member)&&sameDialog(route,currentDialog)&&$('operatorChatError'))$('operatorChatError').textContent=error.message;
                }else route={...route,...fresh};
              }
            }catch{}
          }
        }finally{posting=false;manualCaseFlights.delete(key);if(modal.isConnected){submit.disabled=false;cancel.disabled=false;if(!card.contains(document.activeElement))cancel.focus();}}
      };
      (saved?cancel:caseTitle).focus();
    }catch(error){if(same()){const status=$('operatorChatError')||$('supportNotice');if(status)status.textContent=error.message;button.disabled=false;}}
    finally{if(!same()){ownedModal?.remove();button.disabled=false;}}
  }

  const lifecycleText=key=>({takeover:{ru:'Забрать себе',az:'Üzərimə götür',en:'Take over'},dismiss:{ru:'Риторический вопрос',az:'Ritorik sual',en:'Rhetorical question'},accept:{ru:'Принять диалог',az:'Dialoqu qəbul et',en:'Accept dialogue'},start:{ru:'Начать диалог',az:'Dialoqa başla',en:'Start dialogue'},close:{ru:'Завершить',az:'Tamamla',en:'Complete'},transfer:{ru:'Передать',az:'Ötür',en:'Transfer'},recipient:{ru:'Сотрудник',az:'Əməkdaş',en:'Employee'},episode:{ru:'Завершённое обращение',az:'Tamamlanmış müraciət',en:'Completed request'},cancel:{ru:'Отмена',az:'Ləğv et',en:'Cancel'},case:{ru:'Отправить в кейсы',az:'Hallara göndər',en:'Send to cases'},casePublished:{ru:'Кейс опубликован для назначенного агента.',az:'Hal təyin edilmiş agent üçün dərc edildi.',en:'Case published for the assigned agent.'},caseDone:{ru:'Черновик кейса создан. Публикации не было.',az:'Halın qaralaması yaradıldı. Dərc edilmədi.',en:'Case draft created. Nothing was published.'},caseBudget:{ru:'AI проверит выбранное обращение. Подтверждённое решение публикуется только для назначенного агента при наличии ваших прав; иначе сохраняется черновик с причиной. Используется действующий AI-бюджет, без дополнительного платного анализа вложений.',az:'AI seçilmiş müraciəti yoxlayacaq. Təsdiqlənmiş həll yalnız hüquqlarınız olduqda təyin edilmiş agent üçün dərc edilir, əks halda səbəbi ilə qaralama saxlanılır. Mövcud AI büdcəsi istifadə olunur; əlavələrə əlavə ödəniş yoxdur.',en:'AI checks only the selected completed request. Proven solutions publish to the assigned agent only with your existing permissions; otherwise a draft explains why. Uses the existing AI budget without additional paid attachment analysis.'},casePending:{ru:'Анализ ещё не завершён. Повторное нажатие проверит тот же запрос, без нового платного запуска.',az:'Təhlil hələ tamamlanmayıb. Təkrar klik eyni sorğunu yoxlayır, yeni ödənişli iş başlatmır.',en:'Analysis is not complete. Clicking again checks the same request without a new paid run.'},caseUnsuitable:{ru:'AI не нашёл материала, пригодного для обучения. Кейс не создан.',az:'AI təlim üçün uyğun material tapmadı. Hal yaradılmadı.',en:'AI found no suitable learning material. No case was created.'},caseFailed:{ru:'Черновик не создан. Новый платный запуск не выполнялся. Проверьте результат анализа в диагностике.',az:'Qaralama yaradılmadı. Yeni ödənişli iş başladılmadı. Təhlilin nəticəsini diaqnostikada yoxlayın.',en:'No draft was created. No new paid run was started. Review the analysis diagnostic.'},unavailable:{ru:'Диалог больше недоступен в вашей очереди.',az:'Dialoq artıq növbənizdə əlçatan deyil.',en:'Dialogue is no longer available in your queue.'},retry:{ru:'Повторить проверку',az:'Yenidən yoxla',en:'Check again'}}[key]?.[i18n.language]||key);
  const lifecycleRequests=new Map(),lifecycleListStates=new Map(),lifecycleInFlight=new Set();
  let groupReplySwitch=null;
  function rememberLifecycleListState(route,state){
    if(!route?.lifecycle_enabled||!state||!Number.isInteger(state.revision))return;
    const key=contextKey('lifecycle-list',route),previous=lifecycleListStates.get(key);
    if(!previous||state.revision>=previous.revision)lifecycleListStates.set(key,{state:state.state,revision:state.revision,id:state.id,operator_id:state.operator_id,no_reply_needed:state.no_reply_needed===true});
  }
  const queueMode=()=>$('operatorLifecycle')?.value||'all';
  const ownerOverviewMode=()=>member?.role==='owner'&&(!!embeddedConversation||queueMode()==='all');
  let ownerOverviewWasActive=false;
  const rememberOwnerOverviewMode=()=>{ownerOverviewWasActive=ownerOverviewMode();};
  function setQueueModes(){const select=$('operatorLifecycle');if(!select)return;const value=select.value||'all';select.innerHTML=['all','new','active','completed'].map(key=>`<option value="${key}">${({all:{ru:'Все диалоги',az:'Bütün dialoqlar',en:'All dialogues'},new:{ru:'Новые',az:'Yeni',en:'New'},active:{ru:'В работе',az:'İşdə',en:'Active'},completed:{ru:'Завершённые',az:'Tamamlanmış',en:'Completed'}})[key][i18n.language]||key}</option>`).join('');select.value=value;select.setAttribute('aria-label',({ru:'Состояние очереди',az:'Növbənin vəziyyəti',en:'Queue state'})[i18n.language]||'Queue state');rememberOwnerOverviewMode();}
  function reconcileLifecycleRows(){
    const reconcile=route=>{
      rememberLifecycleListState(route,route.lifecycle);
      const state=lifecycleListStates.get(contextKey('lifecycle-list',route));
      if(!route.lifecycle_enabled||!state||state.revision<=Number(route.lifecycle?.revision??-1))return route;
      // A successful acceptance/closure receipt can outrun an older list response.
      return {...route,lifecycle:{...route.lifecycle,...state},
        ...(['accepted','closed'].includes(state.state)?{missed_call_pending:false}:{})};
    };
    rows=rows.map(row=>row.group_sources?.length?{...reconcile(row),group_sources:row.group_sources.map(reconcile)}:reconcile(row));
    const mode=queueMode(),matches=route=>{
      if(mode==='all')return true;
      const life=route.lifecycle;
      if(mode==='new')return route.lifecycle_enabled===true&&life?.state==='waiting'&&life.has_inbound===true;
      const completed=['closed','dismissed'].includes(life?.state);
      return mode==='completed'?completed:!completed&&!(route.lifecycle_enabled&&life?.state==='waiting'&&life.has_inbound===false);
    };
    rows=rows.flatMap(row=>{
      if(!row.group_sources?.length)return matches(row)?[row]:[];
      const sources=row.group_sources.filter(matches);if(!sources.length)return [];if(sources.length===row.group_sources.length)return [row];
      // A matching sibling must not keep a completed/outgoing-only route as the card representative.
      const representative=sources.find(source=>sameDialog(source,row))||sources.reduce((latest,source)=>(Date.parse(source.last_message_at)||0)>(Date.parse(latest.last_message_at)||0)?source:latest);
      return [{...row,...representative,group_sources:sources,unread_count:Math.max(...sources.map(source=>Number(source.unread_count)||0))}];
    });
  }
  function updateLifecycleList(route,state,fromHistory=false){
    if(fromHistory){
      const previous=lifecycleListStates.get(contextKey('lifecycle-list',route));
      if(!route.lifecycle_enabled||!state||previous&&previous.revision===state.revision&&previous.state===state.state){
        updateSelectedDialogRows();return;
      }
    }
    rememberLifecycleListState(route,state);reconcileLifecycleRows();renderRows();
  }
  const completeAllCopy=key=>({
    confirmCompany:{ru:'Попытаться завершить до {count} принятых диалогов с указанной компанией? Перед завершением сервер проверит привязку и адрес каждого диалога. Не прошедшие проверку и новые диалоги останутся в очереди.',az:'Şirkət əlaqəsi olan {count} qəbul edilmiş dialoqu tamamlamağa çalışaq? Server hər dialoqun şirkətini və ünvanını yoxlayacaq. Yoxlamadan keçməyən və yeni dialoqlar növbədə qalacaq.',en:'Try to complete up to {count} accepted dialogues with a company link? The server will verify each link and dialogue address before completing it. New dialogues and any that fail verification stay open.'},
    title:{ru:'Отметить все диалоги завершёнными',az:'Bütün dialoqları tamamlanmış işarələ',en:'Mark all dialogues completed'},
    loading:{ru:'Проверяю доступные диалоги…',az:'Əlçatan dialoqlar yoxlanılır…',en:'Checking accessible dialogues…'},
    checking:{ru:'Проверено источников: {count}. Пока ничего не изменено.',az:'Yoxlanılmış mənbələr: {count}. Hələ heç nə dəyişməyib.',en:'Sources checked: {count}. Nothing changed yet.'},
    applying:{ru:'Завершено: {done}. Осталось проверить: {remaining}.',az:'Tamamlandı: {done}. Qalan: {remaining}.',en:'Completed: {done}. Remaining: {remaining}.'},
    confirm:{ru:'Завершить {count} источников диалогов во всей доступной очереди (фильтры не учитываются)? Будут завершены только принятые вами диалоги. Новые диалоги не изменятся. Чужие принятые диалоги не изменятся. Непрочитанные сообщения останутся непрочитанными.',az:'Bütün əlçatan növbədə {count} dialoq mənbəyi tamamlansın (filtrlər nəzərə alınmır)? Yalnız qəbul etdiyiniz dialoqlar tamamlanacaq. Yeni dialoqlar dəyişməyəcək. Başqalarının qəbul etdiyi dialoqlar və oxunmamış sayğaclar dəyişməyəcək.',en:'Complete {count} dialogue sources across your accessible queue (filters ignored)? Only dialogue sources accepted by you will be completed. New items will not change. Items accepted by others and unread counters will not change.'},
    done:{ru:'Завершено: {done}. Пропущено из-за изменений или доступа: {skipped}. Не подтверждено: {unknown}. Не обработано: {remaining}.',az:'Tamamlandı: {done}. Dəyişiklik və ya giriş səbəbindən buraxıldı: {skipped}. Təsdiqlənmədi: {unknown}. İşlənmədi: {remaining}.',en:'Completed: {done}. Skipped after changes or access restrictions: {skipped}. Unconfirmed: {unknown}. Not processed: {remaining}.'},
    interrupted:{ru:'Операция прервана. Сохранено: {done}. Пропущено: {skipped}. Результат не подтверждён: {unknown}. Не обработано: {remaining}. Обновите список перед новой попыткой.',az:'Əməliyyat dayandırıldı. Saxlanıldı: {done}. Buraxıldı: {skipped}. Təsdiqlənmədi: {unknown}. İşlənmədi: {remaining}. Yenidən cəhd etməzdən əvvəl siyahını yeniləyin.',en:'Operation interrupted. Saved: {done}. Skipped: {skipped}. Unconfirmed: {unknown}. Not processed: {remaining}. Refresh the list before trying again.'},
    excluded:{ru:'Не включено в операцию: {excluded} (нет входящего сообщения: {noInbound}; принято другим сотрудником: {otherOwner}; действие недоступно: {unavailable}). Эти диалоги не изменены.',az:'Əməliyyata daxil edilmədi: {excluded} (gələn mesaj yoxdur: {noInbound}; başqa əməkdaş qəbul edib: {otherOwner}; əməliyyat əlçatan deyil: {unavailable}). Bu dialoqlar dəyişdirilmədi.',en:'Not included in this operation: {excluded} (no incoming message: {noInbound}; accepted by another employee: {otherOwner}; action unavailable: {unavailable}). These dialogues were not changed.'},
    empty:{ru:'Нет доступных диалогов для завершения.',az:'Tamamlamaq üçün əlçatan dialoq yoxdur.',en:'No eligible dialogues to complete.'},
    limit:{ru:'Не удалось получить полную очередь. Ничего не изменено.',az:'Tam növbəni əldə etmək mümkün olmadı. Heç nə dəyişmədi.',en:'Could not obtain the complete queue. Nothing changed.'}
  }[key]?.[i18n.language]||key);
  function completeAllNotice(text){const node=$('operatorBulkCompletionStatus');if(node){node.textContent=text||'';node.hidden=!text;}}
  let completeAllBusy=false;
  async function completeAllDialogs(){
    const button=$('operatorCompleteAll');
    if(completeAllBusy||!hasRight('dialogs'))return;
    const owner=identity(member),version=epoch,current=()=>owner===identity(member)&&version===epoch&&hasRight('dialogs');
    completeAllBusy=true;button.disabled=true;
    let done=0,skipped=0,unknown=0,remaining=0,applying=false,companyGate=false;
    const excluded={noInbound:0,otherOwner:0,unavailable:0,company:0,noReply:0};
    let completedView=null;
    const exclusionSummary=()=>completeAllCopy('excluded').replace('{excluded}',String(Object.values(excluded).reduce((a,b)=>a+b,0))).replace('{noInbound}',String(excluded.noInbound)).replace('{otherOwner}',String(excluded.otherOwner)).replace('{unavailable}',String(excluded.unavailable));
    const withExclusions=text=>text+' '+exclusionSummary()+
      (excluded.company?' '+companyCloseText('bulkChoice').replace('{count}',String(excluded.company)):'')+
      (excluded.noReply?' '+companyCloseText('bulkWaiting').replace('{count}',String(excluded.noReply)):'');
    try{
      completeAllNotice(completeAllCopy('loading'));
      // Snapshot every page before asking for confirmation. Never fetch more
      // candidates after approval: new arrivals must not join this operation.
      const routes=new Map(),offsets=new Set();let offset=0;
      while(offset!==null){
        if(!current())return;
        if(offsets.has(offset)||offsets.size>=1000)throw Error(completeAllCopy('limit'));
        offsets.add(offset);
        const page=await api('dialogs?'+new URLSearchParams({offset,completion_preview:1,lifecycle:'active'}));
        if(!current())return;
        if(page.completion_preview!==true)throw Error(completeAllCopy('limit'));
        for(const row of page.dialogs||[])for(const route of row.group_sources?.length?row.group_sources:[row]){
          if(route.provider==='connect'&&route.lifecycle_enabled&&['waiting','accepted'].includes(route.lifecycle?.state))routes.set(dialogKey(route),route);
        }
        completeAllNotice(completeAllCopy('checking').replace('{count}',String(routes.size)));
        offset=page.next_offset??null;
      }
      const candidates=[];
      for(const route of routes.values()){
        if(!current())return;
        // Preparation uses the server's read-only, authorized batch snapshot.
        // Existing mutations still recheck ownership, source grants and tokens.
        const fresh=route,state=fresh?.lifecycle;
        if(!fresh.lifecycle_enabled||!Number.isInteger(state?.revision)){excluded.unavailable++;continue;}
        if(state.bulk_company_gate)companyGate=true;
        if(state.bulk_company_gate==='choose'){excluded.company++;continue;}
        if(state.bulk_company_gate==='no_reply_separate'){excluded.noReply++;continue;}
        if(state.state==='waiting'&&(state.bulk_waiting===true||state.no_reply_needed===true||(!('bulk_waiting' in state)&&state.can_dismiss===true))){excluded.noReply++;continue;}
        const action=state.state==='accepted'&&state.can_close&&String(state.operator_id)===String(member.telegram_id)?'close':null;
        if(!action){
          if(state.state==='waiting'&&state.has_inbound===false)excluded.noInbound++;
          else if(state.state==='accepted'&&String(state.operator_id)!==String(member.telegram_id))excluded.otherOwner++;
          else excluded.unavailable++;
          continue;
        }
        candidates.push({route:fresh,payload:{provider:fresh.provider,channel_id:fresh.channel_id,conversation_id:fresh.conversation_id,lead_id:fresh.lead_id,action,expected_revision:state.revision,request_id:crypto.randomUUID()}});
      }
      if(!current())return;
      if(!candidates.length){completeAllNotice(withExclusions(completeAllCopy('empty')));return;}
      if(!window.confirm(withExclusions(completeAllCopy(companyGate?'confirmCompany':'confirm').replace('{count}',String(candidates.length))))){completeAllNotice('');return;}
      applying=true;remaining=candidates.length;
      for(const {route,payload} of candidates){
        if(!current())return;
        remaining--;
        completeAllNotice(completeAllCopy('applying').replace('{done}',String(done)).replace('{remaining}',String(remaining+1)));
        try{
          // The existing mutation locks and rechecks permissions, revision and
          // inbound ID and writes its own idempotent receipt and audit record.
          const result=await api('dialogs_lifecycle','POST',payload);
          if(!current())return;
          if(!result.lifecycle||result.lifecycle.state!=='closed'||!Number.isInteger(result.lifecycle.revision)||result.lifecycle.revision<=payload.expected_revision){unknown++;break;}
          done++;updateLifecycleList(route,result.lifecycle);
          if(sameDialog(route,currentDialog)&&Number(currentDialog.lifecycle?.revision??-1)<=result.lifecycle.revision){
            if(currentPage){
              currentDialog={...currentDialog,can_send:false,lifecycle:{...currentDialog.lifecycle,...result.lifecycle,can_close:false,can_transfer:false}};
              currentPage.dialog=currentDialog;renderDialog(currentPage,{suppressRead:true});
              completedView={route:currentDialog,revision:openRevision,serial:dialogReadSerial};
            }
          }
        }catch(error){
          if(!current())return;
          if(error.status===422&&route.lifecycle?.bulk_company_gate==='prelinked_unverified')excluded.company++;
          else if([403,404,409].includes(error.status))skipped++;
          else {unknown++;break;} // Network ambiguity: do not blindly retry.
        }
      }
      if(current())completeAllNotice(withExclusions(completeAllCopy(unknown?'interrupted':'done').replace('{done}',String(done)).replace('{skipped}',String(skipped)).replace('{unknown}',String(unknown)).replace('{remaining}',String(remaining))));
    }catch(error){if(current())completeAllNotice(applying?withExclusions(completeAllCopy('interrupted').replace('{done}',String(done)).replace('{skipped}',String(skipped)).replace('{unknown}',String(unknown+1)).replace('{remaining}',String(remaining))):error.message);}
    finally{
      completeAllBusy=false;if(button.isConnected)button.disabled=false;
      if(completedView)void refreshCompletedViewActions(completedView,current);
    }
  }
  async function refreshCompletedViewActions(view,current){
    // The receipt proves the transition, not fresh permissions. Retrieve only
    // the selected route's capability and leave history/scroll/reminders alone.
    const revision=view.route.lifecycle.revision;
    const same=()=>current()&&inDialogsView()&&
      sameDialog(currentDialog,view.route)&&currentPage&&
      view.revision===openRevision&&view.serial===dialogReadSerial&&
      currentDialog.lifecycle?.revision===revision;
    if(!same())return;
    try{
      const fresh=(await api('dialogs/history?'+dialogueHistoryQuery(view.route)))?.dialog;
      if(!same()||!sameDialog(fresh,view.route)||fresh.lifecycle?.revision!==revision||
        fresh.lifecycle?.state!==view.route.lifecycle.state)return;
      const startHost=$('operatorAcceptAction'),primaryHost=$('operatorPrimaryAction');
      if(!startHost||!primaryHost)return;
      const missing=new Set();
      if(fresh.lifecycle.can_start===true&&!startHost.querySelector('[data-operator-lifecycle="start"]'))missing.add('start');
      const transferNew=canSidebarTransfer(fresh)&&!$('operatorSidebarTransfer');
      if(!missing.size&&!transferNew)return;
      Object.assign(currentDialog.lifecycle,{can_start:fresh.lifecycle.can_start,can_transfer:fresh.lifecycle.can_transfer});
      currentPage.dialog=currentDialog;
      if(transferNew)renderDialog(currentPage,{suppressRead:true});
      else renderLifecycleActions(currentDialog,primaryHost,missing);
    }catch{} // Keep actions disabled until the server confirms them.
  }
  let closeLifecycleModal=()=>{};
  function removeLifecycleDialog(route){
    dialogPageCache.delete(pageCacheKey(route));
    forgetDialogPreview(route);
    rows=rows.filter(row=>!sameDialog(row,route));
    if(sameDialog(selectedDialog,route)){selectedDialog=null;selectedDialogOwner='';}
    if(sameDialog(viewReturnDialog,route)){viewReturnDialog=null;viewReturnDialogOwner='';}
    if(sameDialog(currentDialog,route)){
      closeDialog(true,true);
      const state={...history.state};for(const key of ['operatorDialog','operatorDialogOwner','operatorDialogHistoryEntry','operatorHelper'])delete state[key];history.replaceState(state,'');
    }
    helperDrafts.delete(contextKey('helper',route));
    for(const kind of ['draft','incoming-case-draft'])try{sessionStorage.removeItem(contextKey(kind,route));}catch{}
    closeLifecycleModal();
    if($('operatorRows'))renderRows();
  }
  const removalCopy=()=>({
    ru:{label:'Удалить диалог',confirm:'Убрать этот диалог из списка на выбранном канале? Переписка сохранится. Новое сообщение клиента вернёт диалог в список.',done:'Диалог удалён из списка.',failed:'Не удалось подтвердить удаление диалога.'},
    az:{label:'Dialoqu sil',confirm:'Bu dialoq seçilmiş kanalın siyahısından silinsin? Yazışma saxlanılacaq. Müştərinin yeni mesajı dialoqu siyahıya qaytaracaq.',done:'Dialoq siyahıdan silindi.',failed:'Dialoqun silinməsi təsdiqlənmədi.'},
    en:{label:'Delete conversation',confirm:'Remove this conversation from the selected channel’s list? The history will be kept. A new customer message will bring it back.',done:'Conversation removed from the list.',failed:'Conversation removal could not be confirmed.'}
  }[i18n.language]);
  function removalButton(route, menu, same){
    const button=document.createElement('button');
    button.type='button';button.className='danger';button.dataset.operatorRemoveDialog='true';
    button.textContent=removalCopy().label;
    const owner=identity(member);
    let requestId;
    button.onclick=async()=>{
      if(button.disabled||!same()||!window.confirm(removalCopy().confirm))return;
      requestId ||= crypto.randomUUID();
      button.disabled=true;
      const proof={provider:route.provider,channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:route.lead_id};
      try{
        const result=await api('dialogs/remove','POST',{...proof,request_id:requestId,confirmed:true});
        if(!result?.removed||Object.keys(proof).some(key=>String(result[key])!==String(proof[key])))throw Error('invalid_receipt');
        if(owner!==identity(member))return;
        menu.open=false;
        listRevision++;listFlight=null;lastListAt=0;
        removeLifecycleDialog(route);
        await refresh(false,false,{suppressRead:true});
        if(owner===identity(member))notice(removalCopy().done);
      }catch(error){
        if(same())$('operatorChatError').textContent=error.status===403?t('noAccess'):removalCopy().failed;
      }finally{if(button.isConnected)button.disabled=false;}
    };
    return button;
  }
  function showLifecycleTransferReceipt(route,event){
    // Drop the old route and its messages before showing the confirmed handoff.
    removeLifecycleDialog(route);
    if(event?.kind!=='transfer'||!validOperatorEvent(event)||!$('view-dialogs')?.classList.contains('active'))return;
    const header=$('operatorConversationHeader'),content=$('operatorConversationContent');
    if(!header||!content)return;
    header.innerHTML=`<button type="button" class="operator-back-to-list" data-operator-back aria-label="${esc(t('backToList'))}" title="${esc(t('backToList'))}">‹</button><div class="operator-conversation-empty">${esc(t('dialogs'))}</div>`;
    content.innerHTML='<section id="operatorTransferConfirmation" class="operator-dialog-shell"><div id="chatRows" class="operator-chat-history" role="status"></div></section>';
    placeOperatorEvents($('chatRows'),{operator_events:[event]});
    $('operatorWorkspace').dataset.selected='true';
    $('operatorDialogs').dataset.conversationOpen='true';
    header.querySelector('[data-operator-back]').focus();
  }
  function lifecycleUnavailable(error,route){
    if(route?.lifecycle_enabled&&[403,404,409].includes(error.status)){removeLifecycleDialog(route);notice(lifecycleText('unavailable'));return true;}return false;
  }
  function showLifecycleTimelineEvent(event,kind){
    if(!currentPage||!sameDialog(currentPage.dialog,currentDialog)||event?.kind!==kind||!validOperatorEvent(event))return;
    retainOperatorEvents(currentPage,kind==='case_created'?{case_created_events:[event]}:{operator_events:[event]});
    const chat=$('chatRows');
    if(!chat)return;
    const follow=atBottom(chat),top=chat.scrollTop,anchor=follow?null:timelineViewportAnchor(chat);
    placeOperatorEvents(chat,currentPage);
    setTimelineScroll(chat,follow?chat.scrollHeight:timelineScrollTop(top,anchor),true);
  }
  function applyLifecycleReceipt(route,action,result){
    const state=result.lifecycle,controls=result.controls;
    const accepted=action==='accept'||action==='start';
    if(!currentPage||!sameDialog(currentPage.dialog,route)||!state||
       state.revision!==Number(route.lifecycle?.revision)+1||
       String(state.operator_id)!==String(member.telegram_id)||
       state.state!==(accepted?'accepted':'closed'))return;
    showLifecycleTimelineEvent(result.operator_event,action);
    const previous=currentDialog.lifecycle;
    if(Number(previous?.revision)>=state.revision)return;
    const {company_completion,group_restart_episode_id,...prior}=previous||{};
    const lifecycle={...prior,can_accept:false,can_dismiss:false,can_takeover:false,
      can_close:accepted,can_transfer:false,can_start:false,can_submit_case:false,
      no_reply_needed:false,...controls?.lifecycle,...state};
    if(controls?.closed_episode){
      const episode=controls.closed_episode;
      lifecycle.completed_episodes=[episode,...(prior.completed_episodes||[]).filter(old=>old.id!==episode.id)].slice(0,20);
    }
    const canSend=accepted&&controls?.can_send===true&&
      !currentDialog.archive_read_only&&!currentDialog.owner_overview_read_only&&!currentDialog.search_overview_read_only;
    // A pre-transition read of this view must not replace the receipt or
    // remove a dialogue the server has just confirmed is ours.
    dialogReadSerial++;
    pendingDialogRoute=null;
    $('operatorConversationContent')?.setAttribute('aria-busy','false');
    currentDialog={...currentDialog,lifecycle,can_send:canSend,send_block_reason:canSend?'':'dialog_accept_required',missed_call_pending:false};
    if(controls?.group_work_revision){
      delete lifecycle.group_available;
      currentDialog.group_work_revision=controls.group_work_revision;
    }
    selectedDialog=currentDialog;
    currentPage={...currentPage,dialog:currentDialog,scroll_to_latest:false};
    renderDialog(currentPage,{suppressRead:true});
    if(accepted)window.tenantDialogueCompany?.refresh?.();
  }
  function applyGroupParticipationReceipt(route,action,result){
    const controls=result.controls,lifecycle=controls?.lifecycle;
    showLifecycleTimelineEvent(result.operator_event,action);
    if(!currentPage||!sameDialog(currentPage.dialog,route)||!lifecycle?.group_work||
       !Number.isSafeInteger(lifecycle.revision)||lifecycle.revision<=Number(currentDialog.lifecycle?.revision??-1)||
       currentDialog.archive_read_only||currentDialog.owner_overview_read_only||currentDialog.search_overview_read_only)return;
    const canSend=action==='join_group'&&controls.can_send===true;
    currentDialog={...currentDialog,...controls.group_dialog,lifecycle:{...currentDialog.lifecycle,...lifecycle},
      group_work_revision:controls.group_work_revision,can_send:canSend,
      send_block_reason:canSend?'':controls.group_dialog?.send_block_reason||'dialog_accept_required'};
    selectedDialog=currentDialog;
    currentPage={...currentPage,dialog:currentDialog,scroll_to_latest:false};
    renderDialog(currentPage,{suppressRead:true});
  }
  async function lifecycleAction(route,action,button,target,episodeId){
    if(button.disabled||!sameDialog(route,currentDialog))return;
    const groupId=route.lifecycle?.group_work?.id||route.lifecycle?.group_restart_episode_id;
    const version=epoch,view=openRevision,key=contextKey('lifecycle',route)+'.'+version+'.'+route.lifecycle?.revision+'.'+action+'.'+(target||'')+'.'+(episodeId||'');
    if(lifecycleInFlight.has(key))return;
    let payload=lifecycleRequests.get(key);
    if(!payload){payload={provider:route.provider,channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:route.lead_id,action,expected_revision:route.lifecycle?.revision,request_id:crypto.randomUUID(),...(target?{target_employee_id:Number(target)}:{}),...(action==='dismiss'?{message_id:route.lifecycle?.last_inbound_id,individual_no_reply:true}:{}),...(episodeId?{episode_id:episodeId}:{}),...(action==='close'?{company_choice:'unchanged'}:{}),...(groupId?{expected_group_episode_id:groupId}:{})};lifecycleRequests.set(key,payload);}
    lifecycleInFlight.add(key);button.disabled=true;
    const participation=action==='join_group'||action==='leave_group';
    const confirmingGroup=route.lifecycle?.group_available&&['accept','start'].includes(action);
    const originalLabel=button.textContent;
    const pendingLabel=confirmingGroup||participation
      ?groupWorkText(({accept:'accepting',start:'starting',join_group:'joining',leave_group:'leaving'})[action]):null;
    if(pendingLabel){
      button.setAttribute('aria-busy','true');
      button.textContent=pendingLabel;
    }
    try{
      const result=await api('dialogs_lifecycle','POST',payload);
      lifecycleRequests.delete(key);
      if(version!==epoch)return;
      if(participation||['accept','takeover','start','close','dismiss'].includes(action))
        updateLifecycleList(route,(participation&&result.controls?.lifecycle)||result.lifecycle||result.dialog?.lifecycle);
      if(view!==openRevision||!sameDialog(route,currentDialog))return;
      closeLifecycleModal();dialogPageCache.delete(pageCacheKey(route));forgetDialogPreview(route);
      if(result.group_changed){
        if(participation&&result.operator_event){
          applyGroupParticipationReceipt(route,action,result);
          void openDialog(currentDialog,true,'',{suppressRead:true});
          listFlight=null;lastListAt=0;void refresh(false,false,{suppressRead:true});return;
        }
        if(result.controls&&['accept','start'].includes(action))applyLifecycleReceipt(route,action,result);
        if(['leave_group','close'].includes(action)){
          if($('sendChat'))$('sendChat').disabled=true;
          if($('chatText'))$('chatText').disabled=true;
        }
        await openDialog(currentDialog,true,'',{suppressRead:true});
        listFlight=null;lastListAt=0;void refresh(false,false,{suppressRead:true});return;
      }
      // A successful receipt is authoritative even while history is refreshing.
      if(['accept','takeover','start','close'].includes(action))button.remove();
      if(route.provider==='operator_widget'){
        showLifecycleTimelineEvent(result.operator_event,action==='dismiss'?'no_reply':action);
        if(action==='transfer'){closeDialog();void refresh();return;}
        if(action==='close'&&result.lifecycle?.state==='closed'){
          if($('sendChat'))$('sendChat').disabled=true;
          if($('chatText'))$('chatText').disabled=true;
        }
        await openDialog(route,true,'',{suppressRead:true});void refresh();return;
      }
      if(action==='accept'||action==='close'){
        applyLifecycleReceipt(route,action,result);
        return;
      }
      if(action==='start'||action==='takeover')showLifecycleTimelineEvent(result.operator_event,action);
      if(action==='start')window.tenantDialogueCompany?.refresh?.();
      if(action==='transfer'){showLifecycleTransferReceipt(route,result.operator_event);void refresh();return;}
      if(action==='dismiss'){
        if(currentPage&&result.lifecycle?.state==='accepted'&&result.lifecycle?.no_reply_needed===true){
          showLifecycleTimelineEvent(result.operator_event,'no_reply');
          if(Number(currentDialog.lifecycle?.revision??-1)<=result.lifecycle.revision){
            currentDialog={...currentDialog,lifecycle:{...currentDialog.lifecycle,...result.lifecycle,can_dismiss:false}};
            currentPage.dialog=currentDialog;renderDialog(currentPage,{suppressRead:true});
          }
        }
        void refresh(false,false,{revalidateSelected:true,suppressRead:true});return;
      }
      if(action==='case'){await openDialog(route,true);if(version===epoch&&sameDialog(route,currentDialog)&&$('operatorChatError')){const key=result.publication?.state==='published'?'casePublished':result.case_state==='completed'&&result.case_id?'caseDone':result.case_state==='not_suitable'?'caseUnsuitable':['running','unknown'].includes(result.case_state)?'casePending':'caseFailed';$('operatorChatError').textContent=lifecycleText(key)+(result.suitability?.reason?' '+result.suitability.reason:'')+(result.publication?.state==='draft'&&result.publication.reason?' '+result.publication.reason:'');}return;}
      await openDialog({...route,...(result.dialog||{}),lifecycle:result.lifecycle||result.dialog?.lifecycle||route.lifecycle},true);
    }catch(error){
      if(version===epoch&&view===openRevision&&sameDialog(route,currentDialog)){
        if(action==='dismiss'&&error.status===409){
          await openDialog(route,true,'',{suppressRead:true});
          const status=$('operatorChatError');if(status&&sameDialog(route,currentDialog))status.textContent=error.message;
          return;
        }
        if([403,409].includes(error.status)&&(groupId||route.lifecycle?.group_available)){
          closeLifecycleModal();dialogPageCache.delete(pageCacheKey(route));forgetDialogPreview(route);
          await openDialog(route,true,'',{suppressRead:true,revalidateAccess:true});
          if(sameDialog(route,currentDialog)&&$('operatorChatError'))$('operatorChatError').textContent=error.message;
          void refresh(false,false,{suppressRead:true});return;
        }
        const unavailable=lifecycleUnavailable(error,route);
        if(unavailable){if(action==='start')void refresh();}
        else{
          const status=$('operatorLifecycleStatus')||$('operatorChatError');if(status)status.textContent=error.message;
          button.disabled=false;
          if(action==='leave_group'||button.hasAttribute('data-group-close'))return;
          const label=button.querySelector('.operator-lifecycle-label');
          if(label)label.textContent=lifecycleText('retry');
          else if(action!=='dismiss')button.textContent=lifecycleText('retry');}
      }
    }finally{
      lifecycleInFlight.delete(key);button.removeAttribute('aria-busy');
      if(pendingLabel&&version===epoch&&view===openRevision&&sameDialog(route,currentDialog)&&button.isConnected){
        button.disabled=false;
        if(button.textContent===pendingLabel)button.textContent=originalLabel;
      }
    }
  }
  const groupWorkText=key=>({
    ru:{join:'Присоединиться',return:'Вернуться в диалог',leave:'Завершить своё участие',close:'Завершить общий диалог',transfer:'Передать ведение',accepting:'Принимаем…',starting:'Начинаем…',joining:'Подключаем…',leaving:'Завершаем участие…',leader:'Ведущий',participant:'Участник',number:'Номер отправки',offline:'Установите статус «В сети», чтобы ответить.',join_group:'Подключился к диалогу',leave_group:'Завершил участие',transfer_group:'Ведение передано'},
    az:{join:'Qoşul',return:'Dialoqa qayıt',leave:'İştirakımı tamamla',close:'Ümumi dialoqu tamamla',transfer:'Rəhbərliyi ötür',accepting:'Qəbul edilir…',starting:'Başladılır…',joining:'Qoşulur…',leaving:'İştirak tamamlanır…',leader:'Aparıcı',participant:'İştirakçı',number:'Göndərən nömrə',offline:'Cavab vermək üçün «Onlayn» statusunu seçin.',join_group:'Dialoqa qoşuldu',leave_group:'İştirakı tamamladı',transfer_group:'Rəhbərlik ötürüldü'},
    en:{join:'Join',return:'Return to dialogue',leave:'Complete my participation',close:'Complete the group conversation',transfer:'Transfer lead',accepting:'Accepting…',starting:'Starting…',joining:'Joining…',leaving:'Completing participation…',leader:'Lead',participant:'Participant',number:'Sending number',offline:'Go online to reply.',join_group:'Joined the conversation',leave_group:'Completed their participation',transfer_group:'Lead transferred'}
  }[i18n.language]||{})[key];
  function openGroupWorkModal(route){
    closeLifecycleModal();
    const peers=route.lifecycle?.group_work?.colleagues||[];
    if(!peers.length)return;
    const modal=document.createElement('div');modal.id='operatorLifecycleModal';modal.className='operator-complete-modal';
    modal.innerHTML=`<section class="operator-complete-card" role="dialog" aria-modal="true" aria-labelledby="operatorLifecycleTitle">
      <h2 id="operatorLifecycleTitle">${esc(groupWorkText('transfer'))}</h2>
      <select aria-label="${esc(groupWorkText('transfer'))}"></select>
      <p id="operatorLifecycleStatus" role="status"></p>
      <div class="operator-complete-actions">
        <button type="button" class="primary" data-group-transfer>${esc(groupWorkText('transfer'))}</button>
        <button type="button" class="outline" data-cancel>${esc(lifecycleText('cancel'))}</button>
      </div></section>`;
    const select=modal.querySelector('select');
    for(const peer of peers)select.append(new Option(peer.name||clientCardText('staff'),peer.employee_id));
    const events=['tenant-chat-close','tenant-auth-invalid','tenant-profile','tenant-view'];
    const close=()=>{modal.remove();document.removeEventListener('keydown',key,true);for(const name of events)document.removeEventListener(name,close);closeLifecycleModal=()=>{};};
    const key=event=>{if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();}};
    document.addEventListener('keydown',key,true);for(const name of events)document.addEventListener(name,close);
    closeLifecycleModal=close;
    modal.querySelector('[data-cancel]').onclick=close;
    modal.onclick=event=>{if(event.target===modal)close();};
    modal.querySelector('[data-group-transfer]').onclick=event=>void lifecycleAction(route,'transfer_group',event.currentTarget,select.value);
    document.body.append(modal);select.focus();
  }
  const transferSidebarText=key=>({
    ru:{empty:'Нет доступных сотрудников в сети.',loading:'Проверяем, кто в сети…',failed:'Не удалось передать диалог. Проверьте список и попробуйте снова.',stale:'Диалог или статус сотрудника изменился. Обновите список.',sending:'Передаём диалог…',retry:'Обновить список'},
    az:{empty:'Əlçatan onlayn əməkdaş yoxdur.',loading:'Onlayn əməkdaşlar yoxlanılır…',failed:'Dialoqu ötürmək olmadı. Siyahını yoxlayıb yenidən cəhd edin.',stale:'Dialoq və ya əməkdaşın statusu dəyişib. Siyahını yeniləyin.',sending:'Dialoq ötürülür…',retry:'Siyahını yenilə'},
    en:{empty:'No eligible employees online.',loading:'Checking who is online…',failed:'Could not transfer the conversation. Check the list and try again.',stale:'The conversation or employee status changed. Refresh the list.',sending:'Transferring conversation…',retry:'Refresh list'}
  }[i18n.language]||{})[key];
  const transferStaffText=key=>({
    ru:{loading:'Загружаем сотрудников…',empty:'Нет сотрудников с доступом к этому источнику.'},
    az:{loading:'Əməkdaşlar yüklənir…',empty:'Bu mənbəyə giriş icazəsi olan əməkdaş yoxdur.'},
    en:{loading:'Loading employees…',empty:'No employees have access to this source.'}
  }[i18n.language]||{})[key];
  const canSidebarTransfer=route=>['connect','operator_widget'].includes(route?.provider)&&!route.archive_read_only&&!route.owner_overview_read_only&&route.lifecycle?.can_transfer===true;
  const sidebarTransferFlights=new Set();
  function mountSidebarTransfer(host,route,current){
    const menu=host?.querySelector('details');if(!menu||!canSidebarTransfer(route))return ()=>{};
    const results=menu.querySelector('[data-transfer-targets]'),status=menu.querySelector('[role=status]'),retry=menu.querySelector('[data-transfer-retry]');
    const profile=member, owner=identity(profile), revision=route.lifecycle.revision;
    const exact={provider:route.provider,channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:route.lead_id,expected_revision:revision};
    const flightKey=contextKey('sidebar-transfer',route)+'.'+revision;
    const routeCurrent=()=>current()&&host.isConnected&&menu.closest('dialog')?.open&&
      canSidebarTransfer(currentDialog)&&currentDialog.lifecycle.revision===revision;
    let choiceRead=null;
    const cancel=()=>{choiceRead?.abort();choiceRead=null;results.replaceChildren();};
    const eligibleTarget=employee=>employee&&Number.isSafeInteger(employee.employee_id)&&
      employee.employee_id!==Number(profile.telegram_id)&&typeof employee.name==='string'&&employee.name.trim();
    async function load(){
      cancel();retry.hidden=true;
      if(!menu.open||!routeCurrent())return;
      if(sidebarTransferFlights.has(flightKey)){status.textContent=transferSidebarText('sending');return;}
      const read=new AbortController();choiceRead=read;
      const live=()=>choiceRead===read&&menu.open&&routeCurrent();
      status.textContent=['owner','admin'].includes(profile.role)?transferStaffText('loading'):transferSidebarText('loading');
      try{
        const query=new URLSearchParams({...exact,expected_tenant_id:String(profile.tenant_id),expected_user_id:String(profile.telegram_id)});
        const req=await fetch(endpoint+'dialogs/transfer-candidates?'+query,{cache:'no-store',credentials:'same-origin',signal:read.signal});
        const payload=await req.json();
        if(!live())return;
        if(!req.ok||payload?.success!==true||!Array.isArray(payload.result?.targets))throw Object.assign(Error(),{status:req.status});
        const allowOffline=payload.result.allow_offline===true;
        const seen=new Set();
        for(const employee of payload.result.targets){
          if(!eligibleTarget(employee)||seen.has(employee.employee_id))continue;
          seen.add(employee.employee_id);
          const b=document.createElement('button');b.type='button';b.textContent=employee.name;
          b.onclick=()=>void transfer(employee.employee_id,allowOffline);
          results.append(b);
        }
        status.textContent=seen.size?'':allowOffline?transferStaffText('empty'):transferSidebarText('empty');
      }catch(error){if(live()){status.textContent=transferSidebarText([403,404,409].includes(error.status)?'stale':'failed');retry.hidden=false;}}
      finally{if(choiceRead===read)choiceRead=null;}
    }
    async function transfer(target,allowOffline){
      if(!menu.open||!routeCurrent()||sidebarTransferFlights.has(flightKey))return;
      const requestKey=flightKey+'.'+target;
      let request=lifecycleRequests.get(requestKey);
      if(!request){
        request={...exact,action:'transfer',target_employee_id:target,
          ...(allowOffline?{allow_offline:true}:{online_only:true}),request_id:crypto.randomUUID()};
        lifecycleRequests.set(requestKey,request);
      }
      sidebarTransferFlights.add(flightKey);cancel();retry.hidden=true;status.textContent=transferSidebarText('sending');
      try{
        const res=await fetch(endpoint+'dialogs_lifecycle',{method:'POST',cache:'no-store',credentials:'same-origin',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({...request,expected_tenant_id:profile.tenant_id,expected_user_id:profile.telegram_id})});
        const payload=await res.json();
        if(!res.ok||payload?.success!==true)throw Object.assign(Error(),{status:res.status});
        lifecycleRequests.delete(requestKey);
        if(owner!==identity(member)||!hasRight('dialogs'))return;
        if(sameDialog(route,currentDialog)&&currentDialog.lifecycle?.revision===revision){
          showLifecycleTransferReceipt(route,payload.result?.operator_event);
        }
        void refresh();
      }catch(error){
        if([400,403,404,409,422].includes(error.status))lifecycleRequests.delete(requestKey);
        if(menu.open&&routeCurrent()){status.textContent=transferSidebarText([403,404,409].includes(error.status)?'stale':'failed');retry.hidden=false;}
      }finally{sidebarTransferFlights.delete(flightKey);}
    }
    retry.onclick=()=>void load();
    menu.ontoggle=()=>{if(menu.open)void load();else cancel();};
    return ()=>{menu.open=false;cancel();};
  }
  function openLifecycleEpisodeCase(route){
    closeLifecycleModal();
    const modal=document.createElement('div');modal.id='operatorLifecycleModal';modal.className='operator-complete-modal';
    modal.innerHTML=`<section class="operator-complete-card" role="dialog" aria-modal="true" aria-labelledby="operatorLifecycleTitle"><h2 id="operatorLifecycleTitle">${esc(lifecycleText('case'))}</h2><form><label>${esc(lifecycleText('episode'))}<select required data-episode-select><option value=""></option></select></label><p class="sub">${esc(lifecycleText('caseBudget'))}</p><p id="operatorLifecycleStatus" role="status"></p><div class="operator-complete-actions"><button type="submit" class="primary" disabled>${esc(lifecycleText('case'))}</button><button type="button" class="outline" data-cancel>${esc(lifecycleText('cancel'))}</button></div></form></section>`;
    const select=modal.querySelector('select'),submit=modal.querySelector('[type=submit]');
    for(const episode of route.lifecycle.completed_episodes||[]){
      const option=document.createElement('option');option.value=String(episode.id);option.disabled=!!episode.case_id;
      option.textContent=[episode.accepted_at,episode.closed_at].map(value=>i18n.date(value)).join(' → ')+(episode.case_id?' · '+lifecycleText('caseDone'):'');select.append(option);
    }
    const owner=identity(member),events=['tenant-chat-close','tenant-auth-invalid','tenant-profile','tenant-view'];
    const close=()=>{modal.remove();document.removeEventListener('keydown',key,true);for(const name of events)document.removeEventListener(name,close);closeLifecycleModal=()=>{};};
    const key=event=>{if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();}};
    document.addEventListener('keydown',key,true);for(const name of events)document.addEventListener(name,close);closeLifecycleModal=close;
    modal.querySelector('[data-cancel]').onclick=closeLifecycleModal;modal.onclick=event=>{if(event.target===modal)closeLifecycleModal();};
    select.onchange=()=>{submit.disabled=!select.value;};
    modal.querySelector('form').onsubmit=event=>{event.preventDefault();if(owner!==identity(member)||!sameDialog(route,currentDialog)){closeLifecycleModal();return;}const chosen=(route.lifecycle.completed_episodes||[]).find(episode=>String(episode.id)===select.value&&!episode.case_id);if(chosen)void lifecycleAction(route,'case',submit,null,chosen.id);};document.body.append(modal);
  }
  const companyCloseText=key=>({
    bulkChoice:{ru:'Оставлено в работе, нужна проверка компании: {count}.',az:'Şirkət yoxlanmalıdır, işdə qaldı: {count}.',en:'Left open for company verification: {count}.'},
    bulkWaiting:{ru:'Не приняты в работу: {count}.',az:'Hələ qəbul edilməyib: {count}.',en:'Not yet accepted: {count}.'}
  }[key]?.[i18n.language]||key);
  const internalCommentLabel=()=>({ru:'Внутренний комментарий',az:'Daxili şərh',en:'Internal comment'}[i18n.language]||'Internal comment');
  composerStyle.textContent+=`.operator-chat-history .operator-timeline-event.operator-internal-comment{display:grid;grid-template-columns:minmax(0,max-content) auto;align-items:baseline;max-width:min(100%,600px);background:transparent}.operator-internal-comment>span{grid-row:1;grid-column:1}.operator-internal-comment>time{grid-row:1;grid-column:2}.operator-internal-comment>[data-internal-comment-body]{grid-row:2;grid-column:1/-1;justify-self:center;max-width:100%;box-sizing:border-box;margin:0;padding:5px 9px;border-radius:8px;background:var(--paper);color:var(--ink);font-size:13px;font-weight:500;text-align:start;white-space:pre-wrap;overflow-wrap:anywhere}`;
  function showInternalComment(comment){
    retainInternalComments(currentPage,{internal_comments:[comment]});
    const chat=$('chatRows');
    if(chat){
      const follow=atBottom(chat),top=chat.scrollTop,anchor=follow?null:timelineViewportAnchor(chat);
      placeOperatorEvents(chat,currentPage);
      setTimelineScroll(chat,follow?chat.scrollHeight:timelineScrollTop(top,anchor),true);
    }
  }
  function decorateLifecycleAction(button,action){
    button.dataset.operatorLifecycle=action;
  if(action==='dismiss'||action==='close'){
    const label=button.textContent;
    button.setAttribute('aria-label',label);button.title=label;
    const path=action==='dismiss'?'M20 11.5a8 8 0 0 1-8 8 9 9 0 0 1-3-.5l-5 1 1.2-4.2A8 8 0 1 1 20 11.5ZM9.8 9a2.2 2.2 0 0 1 4.4 0c0 1.5-2.2 1.7-2.2 3m0 3h.01':'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Zm-13 0 2.5 2.5L16 9';
    button.innerHTML=`<svg class="operator-lifecycle-icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${path}"/></svg>`;
    if(action==='dismiss')button.classList.add('operator-icon-action');
    else{
      const text=document.createElement('span');text.className='operator-lifecycle-label';text.textContent=label;button.append(text);
    }
  }
  }

  function renderLifecycleActions(route,host,only=null){
    const state=route.lifecycle||{};
    if(!only&&route.provider==='operator_widget'&&['waiting','closed'].includes(state.state)&&
      !state.can_accept&&!state.can_start&&state.action_block_reason){
      const reason=document.createElement('span');
      reason.className='sub';reason.setAttribute('role','status');
      reason.dataset.widgetActionReason='';
      reason.textContent=t(state.action_block_reason);
      $('operatorAcceptAction').append(reason);
    }
    for(const [action,allowed] of [['takeover',state.can_takeover===true],['accept',state.state==='waiting'&&state.can_accept&&(state.last_inbound_id||member?.role==='owner'||(route.provider==='connect'&&route.last_message_type==='call_missed'&&route.last_message_direction==='system'))],['start',['closed','dismissed'].includes(state.state)&&state.can_start],['dismiss',state.state==='accepted'&&(state.can_dismiss||(state.can_close&&state.no_reply_needed))&&queueMode()!=='completed'],['close',state.can_close===true],['case',state.can_submit_case||(state.completed_episodes||[]).some(episode=>!episode.case_id)]]){
      if(!allowed||(only&&!only.has(action)))continue;
      const button=document.createElement('button');
      button.type='button';
      button.className=['accept','start','takeover'].includes(action)?'primary':'outline';
      button.dataset.operatorLifecycle=action;
      if(action==='takeover')button.textContent=({ru:'Забрать себе',az:'Üzərimə götür',en:'Take over'}[i18n.language]||'Take over');
      else if(action==='close'&&state.group_work?.role){
        button.dataset.groupClose='';
        button.textContent=groupWorkText('close');
      }else button.textContent=lifecycleText(action);
      decorateLifecycleAction(button,action);
      if(action==='dismiss'){const marked=state.no_reply_needed===true;button.setAttribute('aria-pressed',String(marked));button.disabled=marked;}
      if(action==='case')button.title=lifecycleText('caseBudget');
      button.onclick=()=>{
        if(action==='case'&&state.completed_episodes?.length)openLifecycleEpisodeCase(route);
        else void lifecycleAction(route,action,button);
      };if(['accept','start','takeover'].includes(action))$('operatorAcceptAction').append(button);else if(action==='close'||action==='dismiss')$('operatorActiveLifecycleActions').append(button);else host.append(button);
    }
  }
  function openCompletion(route){
    const old=$('operatorCompleteModal');old?.remove();let requestId='',analysisId='';
    const modal=document.createElement('div');modal.className='operator-complete-modal';modal.id='operatorCompleteModal';modal.setAttribute('role','presentation');
    const outcomes=[['resolved_confirmed',completionText('resolved')],['recommendations_unknown',completionText('unknown')],['unresolved',completionText('unresolved')],['informational',completionText('info')]];
    modal.innerHTML=`<section class="operator-complete-card" role="dialog" aria-modal="true" aria-labelledby="operatorCompleteTitle"><h2 id="operatorCompleteTitle">${completionText('heading')}</h2><form><label>${completionText('heading')}<select required>${outcomes.map(([value,label])=>`<option value="${value}">${label}</option>`).join('')}</select></label><label>${completionText('note')}<textarea maxlength="1200"></textarea></label><label><input type="checkbox" data-propose> ${completionText('propose')}</label><p role="status"></p><div class="operator-complete-actions"><button class="primary" type="submit">${completionText('save')}</button><button class="outline" type="button" data-close>${completionText('close')}</button><button class="outline" type="button" data-case hidden>${completionText('case')}</button></div></form></section>`;
    document.body.append(modal);const form=modal.querySelector('form'),status=form.querySelector('[role=status]'),save=form.querySelector('[type=submit]'),caseButton=form.querySelector('[data-case]');
    form.querySelector('[data-propose]').disabled=!route.agent_id;form.querySelector('[data-propose]').title=route.agent_id?'':trainingText('noAgent');
    const close=()=>modal.remove();modal.querySelector('[data-close]').onclick=close;modal.onclick=e=>{if(e.target===modal)close();};
    form.onsubmit=async event=>{event.preventDefault();if(save.disabled)return;save.disabled=true;requestId=requestId||crypto.randomUUID();const propose=form.querySelector('[data-propose]').checked;
      try{const result=await api('support-tickets/complete','POST',{request_id:requestId,lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id,outcome:form.querySelector('select').value,note:form.querySelector('textarea').value,propose_knowledge:propose});
        const ticket=result.ticket;if(!ticket?.id)throw new Error('Обращение не подтверждено сервером.');document.dispatchEvent(new CustomEvent('tenant-support-changed'));status.textContent=completionText('done');form.querySelector('select').disabled=true;form.querySelector('textarea').disabled=true;form.querySelector('[data-propose]').disabled=true;save.hidden=true;
        if(propose){caseButton.hidden=false;caseButton.dataset.ticketId=ticket.id;}else modal.querySelector('[data-close]').focus();
      }catch(error){status.textContent=error.message;save.disabled=false;}
    };
    caseButton.onclick=async()=>{if(caseButton.disabled)return;if(!route.agent_id){status.textContent=trainingText('noAgent');return;}caseButton.disabled=true;analysisId=analysisId||crypto.randomUUID();status.textContent=completionText('creating');
      try{const response=await rawApi(endpoint+'knowledge-candidates',{method:'POST',body:JSON.stringify({expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id,request_id:analysisId,provider:'connect',channel_id:route.channel_id,conversation_id:route.conversation_id,history_mode:'channel',ticket_id:caseButton.dataset.ticketId,language:['ru','az','en'].includes(i18n.language)?i18n.language:'az'})});
        const candidates=response.result?.candidates||[];if(!candidates.length)throw new Error('AI не сформировал кандидата. Повторный запрос с новым ID не выполнялся.');
        const candidate=candidates[0];status.textContent=completionText('caseReady');const nav=document.querySelector('.nav [data-view="support_cases"]');if(!nav||nav.hidden)throw new Error('Откройте раздел «Кейсы поддержки», чтобы проверить кандидата.');nav.click();setTimeout(()=>window.tenantKnowledgeCases?.openCard(candidate.id),600);setTimeout(close,900);
      }catch(error){status.textContent=error.message;caseButton.disabled=false;}
    };
  }
  const trainingText=key=>({button:{ru:'На обучение',az:'Təlimə göndər',en:'Send for learning'},noAgent:{ru:'Сначала назначьте агента диалогу',az:'Əvvəlcə dialoqa agent təyin edin',en:'Assign an agent to this conversation first'},noAccess:{ru:'Нет доступа к кейсам',az:'Hallara giriş yoxdur',en:'No access to cases'},title:{ru:'Выберите границы обращения',az:'Müraciətin sərhədlərini seçin',en:'Select the request boundaries'},start:{ru:'Первое сообщение',az:'İlk mesaj',en:'First message'},end:{ru:'Последнее сообщение',az:'Son mesaj',en:'Last message'},submit:{ru:'Отправить на разбор',az:'Baxılmağa göndər',en:'Send for review'},loading:{ru:'Подготовка кейса…',az:'Hal hazırlanır…',en:'Preparing case…'},sent:{ru:'Принято на разбор. Вложения могут требовать отдельного анализа.',az:'Baxılmağa qəbul edildi. Əlavələr ayrıca təhlil tələb edə bilər.',en:'Accepted for review. Attachments may require separate analysis.'},duplicate:{ru:'Это обращение уже отправлено.',az:'Bu müraciət artıq göndərilib.',en:'This request was already submitted.'},retry:{ru:'Повторить после сбоя подготовки',az:'Hazırlıq xətasından sonra yenidən cəhd et',en:'Retry after preparation failure'},retryReady:{ru:'Сбой произошёл до отправки модели. Можно повторить вручную.',az:'Xəta modelə göndərilməzdən əvvəl baş verdi. Əl ilə yenidən cəhd edə bilərsiniz.',en:'Preparation failed before model dispatch. You can retry manually.'},failed:{ru:'Не удалось подготовить кейс.',az:'Hal hazırlana bilmədi.',en:'Could not prepare the case.'},earlier:{ru:'Показаны до 30 последних сообщений. Выберите одно обращение. Длинные тексты анализируются по сокращённым выдержкам, не целиком.',az:'Ən çox 30 son mesaj göstərilir. Bir müraciət seçin. Uzun mətnlər tam deyil, qısaldılmış hissələrlə təhlil olunur.',en:'Up to 30 recent messages are shown. Select one request. Long texts are analyzed as shortened excerpts, not in full.'}}[key]?.[i18n.language]||'');
  const trainingMessageKind=kind=>{const value=String(kind||'').toLowerCase(),labels={ru:{text:'Текст',attachment:'Вложение'},az:{text:'Mətn',attachment:'Qoşma'},en:{text:'Text',attachment:'Attachment'}}[i18n.language]||{text:'Text',attachment:'Attachment'};if(value==='text')return labels.text;const key=value==='image'?'photo':['audio','voice','voice_message','ptt'].includes(value)?'voiceMessage':value==='video'?'video':['document','file'].includes(value)?'file':'';return key?t(key):labels.attachment;};
  const trainingRoleLabel=role=>({customer:t('customer'),operator:t('operator'),employee:t('employee'),participant:t('groupParticipant'),ai:t('aiAgent'),system:t('system')})[String(role||'').toLowerCase()]||t('system');
  const trainingMessageLabel=(item,index)=>{const preview=String(item.text||'').replace(/\[Attachment pending_processing: contents not read\]/g,' ').replace(/\s+/g,' ').trim(),kind=trainingMessageKind(item.message_type||item.media_kind),time=item.happened_at?i18n.date(item.happened_at):({ru:'Время неизвестно',az:'Vaxt məlum deyil',en:'Time unavailable'}[i18n.language]||'Time unavailable'),name=String(item.sender_name||'').trim(),sender=name?[name,trainingRoleLabel(item.role)].join(' · '):trainingRoleLabel(item.role);return [String(index+1)+'. '+sender,time,kind,preview].filter(Boolean).join(' · ');};
  async function openTraining(route,same){
    const old=$('operatorTrainingModal');old?.remove();const modal=document.createElement('div');modal.className='operator-complete-modal';modal.id='operatorTrainingModal';
    modal.innerHTML=`<section class="operator-complete-card" role="dialog" aria-modal="true"><h2>${esc(trainingText('title'))}</h2><p data-agent></p><p>${esc(trainingText('earlier'))}</p><label>${esc(trainingText('start'))}<select data-start></select></label><label>${esc(trainingText('end'))}<select data-end></select></label><p role="status"></p><div class="operator-complete-actions"><button type="button" class="primary" data-submit disabled>${esc(trainingText('submit'))}</button><button type="button" class="outline" data-retry hidden>${esc(trainingText('retry'))}</button><button type="button" class="outline" data-close>${esc(completionText('close'))}</button></div></section>`;
    document.body.append(modal);const status=modal.querySelector('[role=status]'),send=modal.querySelector('[data-submit]');modal.querySelector('[data-close]').onclick=()=>modal.remove();
    const expected={expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id},call=(path,data)=>rawApi(endpoint+'knowledge-candidates/'+path,{method:'POST',body:JSON.stringify({...expected,...data})});
    try{const result=(await call('operator-preview',{channel_id:route.channel_id,conversation_id:route.conversation_id})).result;if(!same()||!modal.isConnected){modal.remove();return;}
      modal.querySelector('[data-agent]').textContent=result.agent.agent_name;const items=result.messages||[],start=modal.querySelector('[data-start]'),end=modal.querySelector('[data-end]');
      for(const select of [start,end]){const option=document.createElement('option');option.value='';option.textContent='—';select.append(option);}items.forEach((item,index)=>{const label=trainingMessageLabel(item,index);for(const select of [start,end]){const option=document.createElement('option');option.value=String(index);option.textContent=label;select.append(option);}});let busy=false,retryId=null;const retry=modal.querySelector('[data-retry]');const checkBounds=()=>{retryId=null;retry.hidden=true;send.disabled=busy||start.value===''||end.value===''||Number(start.value)>Number(end.value)||Number(end.value)-Number(start.value)+1>(result.max_messages||30);};start.onchange=checkBounds;end.onchange=checkBounds;checkBounds();
      const submitAttempt=async(parentId=null)=>{
        if(busy)return;if(!same()||!modal.isConnected){modal.remove();return;}
        const first=Number(start.value),last=Number(end.value);
        if(start.value===''||end.value===''||first>last||last-first+1>(result.max_messages||30)){status.textContent=trainingText('title');return;}
        busy=true;send.disabled=true;retry.disabled=true;start.disabled=true;end.disabled=true;status.textContent=trainingText('loading');
        try{
          const response=(await call('operator-submit',{channel_id:route.channel_id,conversation_id:route.conversation_id,message_ids:items.slice(first,last+1).map(item=>item.id),agent_id:result.agent.agent_id,agent_version:result.agent.agent_version,assignment_revision:result.agent.assignment_revision,...(parentId?{retry_request_id:parentId}:{})})).result;
          if(!same()||!modal.isConnected){modal.remove();return;}
          retryId=response.preflight_retry_available===true&&response.request?.id?response.request.id:null;retry.hidden=!retryId;
          const state=response.request?.execution_status;
          if(retryId)status.textContent=trainingText('retryReady');
          else if(response.already_submitted&&(state==='running'||(state==='completed'&&(response.candidates||[]).length)))status.textContent=trainingText('duplicate');
          else if(state==='completed'&&(response.candidates||[]).length)status.textContent=trainingText('sent');
          else status.textContent=trainingText('failed');
        }catch(error){if(modal.isConnected)status.textContent=error.message||trainingText('failed');}
        finally{busy=false;if(modal.isConnected){send.disabled=false;retry.disabled=false;start.disabled=false;end.disabled=false;}}
      };
      send.onclick=()=>submitAttempt();retry.onclick=()=>retryId?submitAttempt(retryId):undefined;
    }catch(error){if(modal.isConnected)status.textContent=error.message||trainingText('failed');}
  }
  async function rawApi(url,options={}, {optionalScopedRead=false}={}){
    const version=epoch,who=identity(member);
    const isRead=(options.method||'GET')==='GET',headers={};
    if(options.body)headers['Content-Type']='application/json';
    if(isRead){
      headers['X-Tenant-Id']=String(member?.tenant_id||'');
      headers['X-User-Id']=String(member?.telegram_id||'');
      if(url.startsWith(endpoint+'dialogs/history?')){
        const query=new URLSearchParams(url.slice(url.indexOf('?')+1));
        if(query.get('provider')==='connect'&&query.get('compact_history')==='1'&&!query.has('before')&&!query.has('anchor'))
          headers['X-Dialog-Defer-Transfer-Targets']='1';
      }
    }
    const response=await fetch(url,{...options,credentials:'same-origin',cache:'no-store',headers:{...headers,...options.headers}});
    const payload=await response.json();
    if(options.dialogHistoryRead)checkDialogHistorySignal(options.signal);
    if(!document?.body||version!==epoch||who!==identity(member))throw new Error(t('companyChanged'));
    const unverifiedScope=payload.scope_verified!==true;
    if(!optionalScopedRead&&(response.status===401||(unverifiedScope&&(response.status===403||((options.method||'GET')==='GET'&&response.status===409))))){profileChanged({});if(response.status===409)void window.tenantRequestCoordinator?.revalidateProfile().catch(()=>{});}
    if((options.method||'GET')!=='GET'&&!url.endsWith('/dialogs/delivery-statuses')){if(url.endsWith('/dialogs/read')&&listFlight)readRefreshAfterListFlight=true;listFlight=null;lastListAt=0;}
    if(!response.ok||!payload.success){
      const resource=url.startsWith(endpoint)?url.slice(endpoint.length).split('?')[0]:'';
      if([401,403,404].includes(response.status)&&['dialogs','dialogs/history','dialogs/updates'].includes(resource)){
        const requested=resource==='dialogs/history'?Object.fromEntries(new URL(url,location.origin).searchParams):null;
        const deniedOpen=serverWindows&&requested&&sameDialog(requested,currentDialog);
        window.tenantDialogOnlineCache?.revoke();
        if(deniedOpen&&!currentDialog&&$('operatorConversationContent')){
          const status=document.createElement('p');status.id='operatorChatError';status.className='operator-error';
          status.setAttribute('role','status');status.textContent=payload.error||t('noAccess');
          $('operatorConversationContent').replaceChildren(status);
        }
        if(serverWindows&&resource==='dialogs/history'&&inDialogsView()&&!document.hidden&&hasRight('dialogs'))
          void refresh(false,false,{listOnly:true});
      }
      const error=new Error(payload.error||t('error'));
      error.status=response.status;
      error.keepRequest=payload.keep_request!==false;
      error.deliveryPhase=payload.delivery_phase;
      error.errorCode=payload.error_code||payload.code;
      throw error;
    }
    if(payload.cache_page?.read_window_ms){
      const start=window.tenantRequestCoordinator?.readStart?.(response);
      if(start)historyResponseStarts.set(payload,start);
    }
    return payload;
  }
  const historyResponseStarts=new WeakMap();
  const restoredTranscripts=new WeakSet();
  const grantedPages=new WeakMap();
  let intentRead=null,intentTimer,activeHistoryRead=null;
  const checkDialogHistorySignal=signal=>{if(signal?.aborted)throw signal.reason||new DOMException('Dialog history read cancelled','AbortError');};
  const dialogHistoryOptions=signal=>signal?{signal,dialogHistoryRead:true}:{};
  const ordinaryConnectHistory=route=>!embeddedConversation&&route?.provider==='connect'&&
    !route.colleague_read_only&&!route.archive_read_only&&!route.owner_overview_read_only&&
    !route.search_overview_read_only&&!route.case_attachment&&!route.source_message_id&&
    !route.history_pair_id&&!route.history_merge_id&&!isDialogGroup(route);
  function cancelDialogHistoryRead(){
    const prior=activeHistoryRead;activeHistoryRead=null;
    if(prior)prior.controller.abort();
  }
  function selectDialogHistoryRead(route){
    if(!ordinaryConnectHistory(route)){cancelDialogHistoryRead();return null;}
    const key=dialogKey(route),owner=identity(member);
    if(activeHistoryRead?.key!==key||activeHistoryRead.owner!==owner||activeHistoryRead.epoch!==epoch){
      cancelDialogHistoryRead();
      activeHistoryRead={key,owner,epoch,controller:new AbortController(),pages:new Map()};
    }
    return activeHistoryRead.controller.signal;
  }
  function dialogHistorySignal(route){
    if(!ordinaryConnectHistory(route))return null;
    if(activeHistoryRead?.key===dialogKey(route)&&activeHistoryRead.owner===identity(member)&&activeHistoryRead.epoch===epoch)
      return activeHistoryRead.controller.signal;
    return sameDialog(route,currentDialog)&&inDialogsView()?selectDialogHistoryRead(route):null;
  }
  const cancelIntent=()=>{clearTimeout(intentTimer);const prior=intentRead;intentRead=null;prior?.controller?.abort();};
  document.addEventListener('tenant-dialog-read-window-ended',cancelIntent);
  function prepareRecentDialog(event){
    const button=event.target?.closest?.('#operatorRows [data-open-operator]');
    if(!button||button.contains(event.relatedTarget))return;
    clearTimeout(intentTimer);
    const row=rows[Number(button.dataset.openOperator)],cache=window.tenantDialogOnlineCache;
    if(!row||!cache||!serverWindows||!inDialogsView()||document.hidden||navigator.onLine===false||
       sameDialog(row,currentDialog)||isDialogGroup(row)||colleagueId()||row.history_merge_id||
       row.search_overview_read_only||row.case_attachment||row.source_message_id)return;
    if(row.provider==='connect'&&window.tenantDialogReadAccess?.enabled('connect'))return;
    const params=timelineHistoryQuery(row),key=historyPermissionKey(params),path='dialogs/history?'+params;
    if(cache.permission(key)||intentRead?.path===path)return;
    intentTimer=setTimeout(async()=>{
      if(!button.isConnected||!button.matches(':hover,:focus-within')||document.hidden||navigator.onLine===false)return;
      const version=epoch,check=cache.startCheck();
      const hit=cache.peek('page',path,member?.tenant_id,member?.telegram_id)||await cache.lookup('page',path,member?.tenant_id,member?.telegram_id);
      if(!hit?.meta||version!==epoch||!cache.remaining(check)||sameDialog(row,currentDialog)||pendingDialogRoute||intentRead)return;
      const controller=ordinaryConnectHistory(row)?new AbortController():null;
      const pending={path,controller,promise:readOnlinePage(path,cache,false,controller?.signal)};
      intentRead=pending;
      try{
        const page=await pending.promise,receipt=grantedPages.get(page);
        if(receipt&&cache.remaining(receipt))receipt.intentPage=page;
      }catch{}finally{if(intentRead===pending)intentRead=null;}
    },150);
  }
  document.addEventListener('pointerover',prepareRecentDialog,{passive:true});
  document.addEventListener('focusin',prepareRecentDialog);
  const readWindowKey=(path,params)=>path+'?'+params.toString();
  function historyPermissionKey(params){
    const scope=new URLSearchParams(params);
    scope.delete('operator_events_revision');
    return readWindowKey('dialogs/history',scope);
  }
  let activeReadWindow=null,renewReadTimer,expireReadTimer,suspendedRoute=null,restoringGap=null,serverWindows=false;
  function stopReadWindow(){
    clearTimeout(renewReadTimer);clearTimeout(expireReadTimer);activeReadWindow=null;
  }
  let separateRead=null;
  const separateFor=route=>separateRead&&sameDialog(separateRead.route,route)?separateRead:null;
  function showMobileSuspendedRoute(next){
    if(!next||!['connect','operator_widget'].includes(next.provider)||!window.matchMedia?.('(max-width:900px)').matches||!inDialogsView())return;
    const header=$('operatorConversationHeader'),content=$('operatorConversationContent');
    if(!header||!content)return;
    const status=(navigator.onLine===false
      ?{ru:'Нет связи. Место в диалоге сохранено.',az:'Bağlantı yoxdur. Dialoqda yeriniz saxlanılıb.',en:'Offline. Your place in the conversation is saved.'}
      :{ru:'Проверяем доступ к диалогу…',az:'Dialoqa giriş yoxlanılır…',en:'Checking access to the conversation…'})[i18n.language]||t('loading');
    $('operatorWorkspace').dataset.selected='true';$('operatorDialogs').dataset.conversationOpen='true';
    header.innerHTML=`<button type="button" class="operator-back-to-list" data-operator-back aria-label="${esc(t('backToList'))}">‹</button>`;
    content.innerHTML=`<section class="operator-dialog-shell" data-mobile-dialog-suspended><p role="status">${esc(status)}</p></section>`;
  }
  function hideReadWindow(reason,keepSeparate=false){
    if(!activeReadWindow&&!(currentDialog&&(serverWindows||reason==='offline')))return;
    const last=currentDialog;
    const boundary=currentPage?.messages?.at(-1);
    const interrupted=restoringGap?.key===dialogKey(last)?restoringGap:null;
    restoringGap=null;
    stopReadWindow();
    if(!last||embeddedConversation)return;
    // Keep identifiers and geometry only. The transcript itself is withheld
    // until the server independently authorizes the restored pages.
    suspendedRoute=['offline','expired','profile'].includes(reason)&&
      !last.colleague_read_only&&!last.search_overview_read_only?{
      provider:last.provider,channel_id:last.channel_id,lead_id:last.lead_id,conversation_id:last.conversation_id,owner:identity(member),
      readingPosition:dialogReadingPosition($('chatRows'),displayedPage),
      ...(widgetFullHistory(last,last.widget_revision)?{widgetResume:last.widget_revision}:{}),
      lastSeen:interrupted?.id||boundary?.id,lastSeenAt:interrupted?.at||boundary?.happened_at||boundary?.created_at}:null;
    closeDialog(false,true,true,false,keepSeparate);
    document.dispatchEvent(new CustomEvent('tenant-chat-history-reset',{detail:{dropCache:true}}));
    showMobileSuspendedRoute(suspendedRoute);
    if(reason==='expired'&&!keepSeparate&&suspendedRoute&&inDialogsView()&&!document.hidden&&navigator.onLine!==false){
      const {readingPosition,lastSeen,lastSeenAt,owner,widgetResume,...next}=suspendedRoute;suspendedRoute=null;
      void openDialog(next,true,'',{suppressRead:true,keepGroupSource:true,readingPosition,widgetResume,revalidateAccess:!!widgetResume});
    }
  }
  function armReadWindow(route,receipt){
    const cache=window.tenantDialogOnlineCache;
    if(!cache||!receipt||embeddedConversation||!sameDialog(route,currentDialog))return;
    stopReadWindow();activeReadWindow=receipt;
    const left=cache.remaining(receipt);
    if(left<=0){hideReadWindow('expired');return;}
    expireReadTimer=setTimeout(()=>{if(activeReadWindow===receipt)hideReadWindow('expired');},Math.ceil(left));
    // Start one renewal halfway through the existing grant. In production a
    // valid history read can take over six seconds. Waiting until the last
    // 3.5 seconds makes an otherwise healthy open chat expire and reopen.
    // Neither a pending request nor its failure extends the current grant.
    const renew=()=>{
      if(activeReadWindow!==receipt||!sameDialog(route,currentDialog)||document.hidden||!inDialogsView()||navigator.onLine===false)return;
      const remaining=cache.remaining(receipt);
      if(remaining<=0)return; // The original expiry timer remains authoritative.
      if(pendingDialogRoute){
        // A group/message refresh may occupy this slot. It can fail or be
        // superseded, so do not discard the only renewal attempt permanently.
        renewReadTimer=setTimeout(renew,Math.min(250,remaining));
        return;
      }
      void openDialog(currentDialog,true,'',{renewReadWindow:true,suppressRead:true,keepGroupSource:true}).catch(()=>{}).finally(()=>{
        // Only a new authorized receipt rearms the deadline. A failed or
        // superseded read may retry within the current window, one at a time.
        if(activeReadWindow!==receipt)return;
        const remaining=cache.remaining(receipt);
        if(remaining>0)renewReadTimer=setTimeout(renew,Math.min(1000,remaining));
      });
    };
    renewReadTimer=setTimeout(renew,Math.max(0,left-7500));
  }
  document.addEventListener('tenant-dialog-read-window-ended',event=>{
    hideReadWindow(event.detail?.reason);
    const reason=event.detail?.reason;
    if(reason==='revoked'||reason==='sources'){
      suspendedRoute=null;selectedDialog=null;selectedDialogOwner='';viewReturnDialog=null;viewReturnDialogOwner='';
      dialogPageCache.clear();clearDialogPreviewCache();
      document.dispatchEvent(new CustomEvent('tenant-chat-history-reset',{detail:{dropCache:true}}));
    }
    if((serverWindows||['offline','revoked','sources'].includes(reason))&&['revoked','sources','offline','profile'].includes(reason)){
      if(reason!=='sources'){listRevision++;listFlight=null;}
      lastListAt=0;
      if(reason==='offline')concealDialogList();
      else{
        forgetDialogList();rows=[];nextOffset=null;
        $('operatorRows')?.replaceChildren();
      }
      badge(0);
    }
  });
  function resumeSuspended(){
    const next=suspendedRoute;
    if(!next||!inDialogsView()||next.owner!==identity(member)||currentDialog||pendingDialogRoute||document.hidden||navigator.onLine===false||!hasRight('dialogs'))return;
    suspendedRoute=null;
    const {lastSeen,lastSeenAt,owner,readingPosition,widgetResume,...route}=next;
    void openDialog(route,true,'',{suppressRead:true,keepGroupSource:true,readingPosition,widgetResume,revalidateAccess:!!widgetResume}).then(opened=>{
      if(opened&&!widgetResume&&lastSeen&&sameDialog(route,currentDialog))void restoreMissedPages(route,lastSeen,lastSeenAt);
    });
    return true;
  }
  async function restoreMissedPages(route,lastSeen,lastSeenAt){
    const revision=openRevision,cursors=new Set(),cutoff=Date.parse(lastSeenAt);
    const gap={key:dialogKey(route),id:lastSeen,at:lastSeenAt};
    restoringGap=gap;
    try{
      while(restoringGap===gap&&revision===openRevision&&sameDialog(route,currentDialog)&&!document.hidden&&navigator.onLine!==false){
        const page=currentPage,cursor=page?.next_before,records=page?.messages,button=$('operatorEarlier');
        if(!cursor||cursors.has(cursor)||!records?.length||!button?.onclick||button.disabled||
            records.some(message=>String(message.id)===String(lastSeen)))return;
        const oldest=Date.parse(records[0].happened_at||records[0].created_at);
        if(Number.isFinite(cutoff)&&oldest<cutoff||!Number.isFinite(cutoff)&&cursors.size>=10)return;
        // Use the existing authorized pager after painting the current window.
        // If the scope or cursor changes, its normal navigation guard wins.
        cursors.add(cursor);
        await button.onclick();
      }
    }finally{
      if(restoringGap===gap)restoringGap=null;
    }
  }
  document.addEventListener('tenant-auth-invalid',()=>{suspendedRoute=null;separateRead?.close();separateRead=null;stopReadWindow();});
  async function readOnlinePage(path, cache, full=false, signal) {
    checkDialogHistorySignal(signal);
    const version=epoch, who=identity(member);
    if(navigator.onLine===false)throw new Error(t('error'));
    const [resource,query]=path.split('?'), params=new URLSearchParams(query);
    // message_revision asks for extra envelope metadata; rows have the same scope.
    params.delete('message_revision');
    const key=readWindowKey(resource,params);
    const hit=cache.peek('page',key,member?.tenant_id,member?.telegram_id)||
      await cache.lookup('page',key,member?.tenant_id,member?.telegram_id);
    checkDialogHistorySignal(signal);
    if(version!==epoch||who!==identity(member))throw new Error(t('companyChanged'));
    const firstHistoryPage=resource==='dialogs/history'&&params.get('compact_history')==='1'&&
      !params.has('before')&&!params.has('anchor');
    const selectedHistory=firstHistoryPage&&sameDialog(currentDialog,Object.fromEntries(params));
    const requestOptions={...(selectedHistory?{priority:'high'}:{}),...dialogHistoryOptions(signal)};
    if(!hit)return (await rawApi(endpoint+path,requestOptions)).result;
    const proof=full?null:hit.meta?.proof,hashes=proof?.rows||[];
    const ownCheck=cache.startCheck(),check={...ownCheck};
    // Read a small disk baseline concurrently. Only the authorized server
    // manifest below determines which bytes, if any, may enter the view.
    const eagerReadLimit=firstHistoryPage?1024*1024:65536;
    const diskBaseline=proof&&!hit.rows&&hit.meta.bytes<=eagerReadLimit?cache.read(hit):null;
    const payload=await rawApi(endpoint+path,{headers:{'X-Dialog-Cache':'1','X-Dialog-Rows':hashes.join(','),'X-Dialog-Context':proof?.context||''},
      ...requestOptions});
    const issued=historyResponseStarts.get(payload);
    if(issued){check.start=Math.min(check.start,issued.start);check.wall=Math.min(check.wall,issued.wall);}
    const result=payload.result, manifest=payload.cache_page;
    if(!manifest)return result;
    if(resource==='dialogs'&&manifest.online_only===true)serverWindows=true;
    const field=resource==='dialogs'?'dialogs':'messages', records=result[field];
    if(manifest.field!==field||!Array.isArray(records)||records.length!==manifest.hashes.length)
      throw new Error(t('error'));
    const references=records.some(Number.isInteger);
    const prior=references||manifest.reuse_context?await (diskBaseline||cache.read(hit)):null;
    const previous=prior?.[field];
    checkDialogHistorySignal(signal);
    if(version!==epoch||who!==identity(member))throw new Error(t('companyChanged'));
    if(manifest.reuse_context&&(!prior||proof?.context!==manifest.context)||
        references&&(!previous||records.some((row,i)=>Number.isInteger(row)&&(!previous[row]||hashes[row]!==manifest.hashes[i])))){
      // Another tab replaced/evicted this exact baseline during the network request.
      if(full)throw new Error(t('error'));
      return readOnlinePage(path,cache,true,signal);
    }
    if(manifest.reuse_context)Object.assign(result,prior);
    result[field]=records.map(row=>Number.isInteger(row)?previous[row]:row);
    if(field==='messages'&&manifest.read_window_ms===15000&&result.dialog&&!separateFor(Object.fromEntries(params))){
      serverWindows=true;
      const previousReceipt=cache.permission(historyPermissionKey(params));
      const receipt=cache.grant(historyPermissionKey(params),check,manifest.read_window_ms);
      if(!receipt&&!full&&issued&&issued.start<ownCheck.start&&cache.remaining(ownCheck))
        return readOnlinePage(path,cache,true,signal);
      if(!receipt)throw new Error(t('companyChanged'));
      receipt.version=[manifest.context,...manifest.hashes].join(',');
      receipt.dialog=result.dialog;
      grantedPages.set(result,receipt);
      if(previousReceipt?.transcript&&!previousReceipt.transcript.isConnected&&manifest.reuse_context&&
          records.every((row,i)=>row===i)&&records.length===hashes.length){
        receipt.transcript=previousReceipt.transcript;
      }else if(records.length<=10){
        const simple=result.messages.every(message=>message.message_type==='text'&&
          ['incoming','outgoing'].includes(message.direction)&&!message.quote_message_id&&!message.quoted_message&&
          !message.sources?.length&&!message.reactions?.length&&!message.participant_phone);
        const markup=simple?cachedDialogMessageMarkup(result.dialog,result):
          messageMarkup(result.messages,result.dialog,{readOnly:true,canReply:()=>false,quoteItems:result.messages});
        if(markup.length<=65536){
          receipt.transcript=document.createElement('div');
          receipt.transcript.className='operator-chat-history';
          receipt.transcript.id='chatRows';receipt.transcript.inert=true;
          const stack=document.createElement('div'),template=document.createElement('template');
          template.innerHTML=markup;
          stack.append(template.content);
          receipt.transcript.style.display='flex';
          receipt.transcript.style.flexDirection='column-reverse';
          stack.style.flex='none';
          receipt.transcript.append(stack);
        }
      }
    }
    if(field==='messages'&&references)restoredTranscripts.add(result);
    if(resource==='dialogs'&&!params.get('observed_operator_id')&&params.get('offset')==='0'&&!result.groups_pending)
      await cache.observeSources(hit,result.channels);
    if(!hit.meta||manifest.context!==proof?.context||hashes.length!==manifest.hashes.length||hashes.some((hash,i)=>hash!==manifest.hashes[i])){
      const snapshot=JSON.stringify(result);
      void cache.write(hit,{rows:manifest.hashes,context:manifest.context},JSON.parse(snapshot),snapshot.length*2+256);
    }
    return result;
  }
  const requestApi=async(path,method,data,signal)=>{
    checkDialogHistorySignal(signal);
    if(method==='GET'&&intentRead?.path===path){
      const pending=intentRead;
      if(!signal||pending.controller){
        const cancel=()=>pending.controller.abort();
        if(signal){
          signal.addEventListener('abort',cancel,{once:true});
          const release=()=>signal.removeEventListener('abort',cancel);
          void pending.promise.then(release,release);
        }
        return pending.promise;
      }
    }
    if(method==='GET'&&window.tenantDialogOnlineCache&&/^(dialogs|dialogs\/history)\?/.test(path))
      return readOnlinePage(path,window.tenantDialogOnlineCache,false,signal);
    return (await rawApi(endpoint+path,{method,...dialogHistoryOptions(signal),...(data?{body:JSON.stringify({...data,expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id})}:{})})).result;
  };
  const api=async(path,method='GET',data,signal)=>{
    const scope=activeHistoryRead;
    if(method!=='GET'||!signal||scope?.controller.signal!==signal)return requestApi(path,method,data,signal);
    // Existing request sharing ends at headers. Keep this exact authorized
    // route reconstruction shared through body and cache receipt processing.
    // The coordinator version changes on mutations and reauthorization.
    const key=[window.tenantRequestCoordinator?.readRevision?.()||0,path].join('\n');
    let flight=scope.pages.get(key);
    if(!flight){
      flight={result:requestApi(path,method,data,signal),consumers:0};
      scope.pages.set(key,flight);
      const clear=()=>{if(scope.pages.get(key)===flight)scope.pages.delete(key);};
      void flight.result.then(clear,clear);
    }
    flight.consumers+=1;
    const page=await flight.result;
    checkDialogHistorySignal(signal);
    if(flight.consumers===1||!page||typeof page!=='object')return page;
    // Rendering and pagination mutate page rows. Give independent callers
    // their own page data, but preserve the same server-issued permission.
    const copy=JSON.parse(JSON.stringify(page));
    const receipt=grantedPages.get(page);
    if(receipt)grantedPages.set(copy,receipt);
    if(restoredTranscripts.has(page))restoredTranscripts.add(copy);
    return copy;
  };
  const readSelectedHistory=(path,route)=>api(path,'GET',undefined,dialogHistorySignal(route));
  const resetHistoryWindows=new WeakSet();
  async function bridgeHistoryWindow(route,prior,latest,stillCurrent,signal){
    if(!prior?.messages?.length||!latest?.messages?.length||!latest.next_before||!sameDialog(latest.dialog,route)||
        prior.anchor_message_id||latest.anchor_message_id||historyMergeChanged(prior,latest)||
        dialogRenderScope(prior.dialog)!==dialogRenderScope(latest.dialog))return latest;
    const known=new Set(prior.messages.map(row=>String(row.id)));
    const overlaps=page=>page.messages.some(row=>known.has(String(row.id)));
    if(overlaps(latest))return latest;
    const pages=[],cursors=new Set();
    let page=latest;
    // A very old view restarts at the authoritative latest window with its own
    // paging cursor. Never splice two disconnected parts of a conversation.
    while(page.next_before&&!overlaps(page)&&pages.length<10&&stillCurrent()){
      if(cursors.has(page.next_before))break;
      cursors.add(page.next_before);
      const query=timelineHistoryQuery(route);
      query.set('before',page.next_before);
      const older=await api('dialogs/history?'+query,'GET',undefined,signal);
      if(!Array.isArray(older?.messages)||!sameDialog(older.dialog,route)||
          historyMergeChanged(latest,older)||dialogRenderScope(older.dialog)!==dialogRenderScope(latest.dialog))break;
      pages.push(older);page=older;
    }
    if(!overlaps(page)){resetHistoryWindows.add(latest);return latest;}
    const seen=new Set();
    latest.messages=pages.reverse().concat(latest).flatMap(part=>part.messages).filter(row=>{
      const key=String(row.id);if(seen.has(key))return false;seen.add(key);return true;
    });
    latest.next_before=page.next_before;
    for(const older of pages)retainOperatorEvents(latest,older,{older:true});
    return latest;
  }
  async function restoreReadingWindow(route,page,{id,oldestId,loadedCount},stillCurrent,admitted=()=>true){
    const boundary=oldestId||id;
    const contains=part=>part.messages?.some(message=>String(message.id)===boundary);
    if(!boundary||contains(page)||!page.next_before||page.anchor_message_id)return;
    const previous=[],cursors=new Set();
    let part=page;
    // Re-read the older window using the new permissions before a redraw.
    // Do not bring older rows from the previous permission scope into it.
    const maxPages=Math.ceil(loadedCount/50)+1;
    while(part.next_before&&previous.length<maxPages&&!contains(part)&&stillCurrent()){
      const cursor=part.next_before;
      if(cursors.has(cursor))break;
      cursors.add(cursor);
      const query=timelineHistoryQuery(route);
      query.delete('compact_history');
      query.set('before',cursor);
      const older=await readSelectedHistory('dialogs/history?'+query,route);
      if(!stillCurrent()||!admitted(older)||!Array.isArray(older?.messages)||!sameDialog(older.dialog,page.dialog)||
          historyMergeChanged(page,older)||older.dialog.history_pair_id!==page.dialog.history_pair_id||
          older.dialog.archive_read_only!==page.dialog.archive_read_only||
          older.dialog.owner_overview_read_only!==page.dialog.owner_overview_read_only||
          older.dialog.search_overview_read_only!==page.dialog.search_overview_read_only)return;
      previous.unshift(older);
      part=older;
    }
    if(!stillCurrent()||!previous.length)return;
    if(!contains(part)&&!previous.some(segment=>segment.messages.some(message=>String(message.id)===id)))return;
    const boundaryIndex=part.messages.findIndex(message=>String(message.id)===boundary);
    if(boundaryIndex>0)previous[0]={...part,messages:part.messages.slice(boundaryIndex)};
    const seen=new Set();
    page.messages=previous.concat(page).flatMap(segment=>segment.messages).filter(message=>{
      const key=String(message.id);
      if(seen.has(key))return false;
      seen.add(key);
      return true;
    });
    page.next_before=boundaryIndex>0?boundary:part.next_before;
    for(const older of previous)retainOperatorEvents(page,older,{older:true});
    return true;
  }
  async function readDialogHistory(route,page,groupWorkRefresh,optionalGroupSource=false){
    const path='dialogs/history?'+timelineHistoryQuery(route,page,groupWorkRefresh);
    const session=embeddedConversation;
    if(!session&&!optionalGroupSource){
      const view=openRevision,version=epoch,signal=groupWorkRefresh?null:dialogHistorySignal(route);
      const latest=await api(path,'GET',undefined,signal);
      return bridgeHistoryWindow(route,page,latest,()=>view===openRevision&&version===epoch&&sameDialog(route,currentDialog),signal);
    }
    const signal=session?.controller.signal;
    const read=path=>rawApi(endpoint+path,{signal},{optionalScopedRead:true});
    try{return (await read(path)).result;}
    catch(error){
      // Reuse the normal cross-owner search-view gate on the exact linked
      // route. Opening a support case is not a new transcript permission.
      if(error.status!==404||!session?.supportCase||embeddedConversation!==session||signal?.aborted
          ||route.provider!=='connect'||!route.channel_id||!route.lead_id||!route.conversation_id
          ||route.search_overview_read_only||route.case_attachment||route.source_message_id||optionalGroupSource)throw error;
      const preview={...route,search_overview_read_only:true,search_overview_query:route.conversation_id};
      const {result}=await read('dialogs/history?'+timelineHistoryQuery(preview,null,false));
      if(!sameDialog(result?.dialog,route)||result.dialog.search_overview_read_only!==true||result.dialog.can_send!==false)throw error;
      result.dialog.search_overview_query=preview.search_overview_query;
      return result;
    }
  }
  const duplicateCopy=(key)=>({
    ru:{title:'Поиск дублей',phone:'По номеру',name:'По имени',missing:'Диалоги без номера',search:'Найти',query:'Имя или последние 7 цифр номера',close:'Закрыть',open:'Открыть',prev:'Предыдущая',next:'Следующая',count:'{index} из {total}',more:'Ещё',empty:'Диалоги не найдены.',unavailable:'Объединение пока недоступно',noPhone:'Нет подтверждённого номера',noName:'Без имени',failed:'Не удалось выполнить действие. Обновите поиск и попробуйте снова.',busy:'Загрузка…',manual:'Указать номер для отображения',save:'Сохранить'},
    az:{title:'Təkrar dialoqları tap',phone:'Nömrəyə görə',name:'Ada görə',missing:'Nömrəsiz dialoqlar',search:'Axtar',query:'Ad və ya nömrənin son 7 rəqəmi',close:'Bağla',open:'Aç',prev:'Əvvəlki',next:'Növbəti',count:'{index} / {total}',more:'Daha çox',empty:'Dialoq tapılmadı.',unavailable:'Birləşdirmə hələ mümkün deyil',noPhone:'Təsdiqlənmiş nömrə yoxdur',noName:'Adsız',failed:'Əməliyyat baş tutmadı. Axtarışı yeniləyib təkrar yoxlayın.',busy:'Yüklənir…',manual:'Göstəriləcək nömrə',save:'Yadda saxla'},
    en:{title:'Find duplicates',phone:'By phone',name:'By name',missing:'Dialogs without a phone',search:'Search',query:'Name or last 7 digits',close:'Close',open:'Open',prev:'Previous',next:'Next',count:'{index} of {total}',more:'More',empty:'No dialogs found.',unavailable:'Merging is not available yet',noPhone:'No verified phone',noName:'No name',failed:'Could not complete the action. Refresh the search and try again.',busy:'Loading…',manual:'Set display phone',save:'Save'}
  }[i18n.language]||{})[key]||({title:'Find duplicates',close:'Close'}[key]||key);
  const canUseDuplicateSearch=()=>member?.role==='owner'&&hasRight('dialogs');
  const mergeCopy=key=>({
    ru:{start:'Объединить',status:'Статус объединения',running:'Выполняется объединение',done:'Диалоги объединены',steps:'Проценты показывают этапы объединения. Сообщения загрузятся по мере просмотра.',ready:'Сообщения загружаются по мере просмотра.',queue:'Ожидание обработки',cancel:'Отменить объединение',cancelled:'Объединение отменено',blocked:'Эти диалоги нельзя безопасно объединить.',failed:'Не удалось проверить объединение. Откройте статус ещё раз.',empty:'Для этой пары пока нет задания.',processed:'Проверено: {n}',left:'Первый диалог',right:'Второй диалог'},
    az:{start:'Birləşdir',status:'Birləşdirmə vəziyyəti',running:'Birləşdirmə davam edir',done:'Dialoqlar birləşdirildi',steps:'Faiz birləşdirmə mərhələlərini göstərir. Mesajlar baxdıqca yüklənir.',ready:'Mesajlar baxdıqca yüklənir.',queue:'Emal gözlənilir',cancel:'Birləşdirməni ləğv et',cancelled:'Birləşdirmə ləğv edildi',blocked:'Bu dialoqları təhlükəsiz birləşdirmək olmur.',failed:'Birləşdirməni yoxlamaq olmadı. Vəziyyəti yenidən açın.',empty:'Bu cütlük üçün hələ tapşırıq yoxdur.',processed:'Yoxlanılıb: {n}',left:'Birinci dialoq',right:'İkinci dialoq'},
    en:{start:'Merge',status:'Merge status',running:'Merging dialogs',done:'Dialogs merged',steps:'Progress tracks merge steps. Messages load as you view them.',ready:'Messages load as you view them.',queue:'Waiting to be processed',cancel:'Cancel merge',cancelled:'Merge cancelled',blocked:'These dialogs cannot be safely merged.',failed:'Could not check the merge. Open the status again.',empty:'No job exists for this pair yet.',processed:'Checked: {n}',left:'First dialog',right:'Second dialog'}
  }[i18n.language]||{})[key]||key;
  function mergeBlocked(code){
    const messages={
      ru:{display_changed:'Имя или номер изменились. Сравните диалоги заново.',capacity_reached:'Достигнут лимит активных объединений для этого источника.',lifecycle_in_use:'У одного из диалогов есть история работы. Такие диалоги пока не объединяются.',identity_unproven:'Не удалось подтвердить, что это один контакт WhatsApp.',scope_changed:'Доступ или источник изменился. Проверьте диалоги снова.',stale_proof:'Данные подключения изменились. Проверьте диалоги снова.'},
      az:{display_changed:'Ad və ya nömrə dəyişib. Dialoqları yenidən müqayisə edin.',capacity_reached:'Bu mənbə üzrə aktiv birləşdirmə həddinə çatılıb.',lifecycle_in_use:'Dialoqlardan birinin iş tarixçəsi var. Belə dialoqlar hələ birləşdirilmir.',identity_unproven:'Bunun eyni WhatsApp kontaktı olduğu təsdiqlənmədi.',scope_changed:'Giriş və ya mənbə dəyişdi. Dialoqları yenidən yoxlayın.',stale_proof:'Bağlantı məlumatları dəyişdi. Dialoqları yenidən yoxlayın.'},
      en:{display_changed:'The display name or number has changed. Compare the dialogs again.',capacity_reached:'This source has reached the active merge limit.',lifecycle_in_use:'One dialog has workflow history and cannot currently be merged.',identity_unproven:'The two dialogs could not be verified as the same WhatsApp contact.',scope_changed:'Access or the source changed. Check the dialogs again.',stale_proof:'The connection details changed. Check the dialogs again.'}
    };
    return messages[i18n.language]?.[code]||mergeCopy('blocked');
  }
  const canUseHistoryMerge=source=>canUseDuplicateSearch()&&capabilities.dialog_history_merge===true&&
    typeof capabilities.dialog_history_merge_source_id==='string'&&!!capabilities.dialog_history_merge_source_id&&
    (source===undefined||source===capabilities.dialog_history_merge_source_id);
  let mergeDialog=null;
  const mergeRequests=new Map();
  const mergeInProgress=job=>['queued','running','processing'].includes(job?.state);
  const mergeScopeCurrent=state=>state.epoch===epoch&&state.owner===identity(member)&&canUseHistoryMerge(state.source);
  const mergeCurrent=state=>state===mergeDialog&&mergeScopeCurrent(state);
  function closeMergeDialog(){
    const state=mergeDialog;if(!state)return;
    mergeDialog=null;
    clearTimeout(state.timer);
    if(state.node.open&&typeof state.node.close==='function')state.node.close();
    state.node.remove();
    if(duplicateDialog&&canUseHistoryMerge())duplicateDialog.node.querySelector('[data-dupe-merge-status]')?.focus();
  }
  function renderMergeDialog(state){
    if(!mergeCurrent(state))return;
    const {node,job}=state;
    const progress=node.querySelector('progress'),text=node.querySelector('[data-dupe-merge-progress]');
    const done=job?.state==='completed',parsed=job?.processed,total=job?.total;
    const count=Number.isSafeInteger(parsed)&&parsed>=0?parsed:null;
    const known=Number.isSafeInteger(total)&&total>0&&count!==null&&count<=total;
    const percent=done?100:known&&count<total?Math.floor(count*100/total):null;
    node.querySelector('h2').textContent=mergeCopy(done?'done':mergeInProgress(job)||state.loading?'running':'status');
    progress.hidden=!done&&!mergeInProgress(job)&&state.loading!==true;
    const note=node.querySelector('[data-dupe-merge-note]');
    note.hidden=!done&&!mergeInProgress(job);
    note.textContent=done?mergeCopy('ready'):mergeCopy('steps');
    if(percent===null)progress.removeAttribute('value');else progress.value=percent;
    text.textContent=state.error?mergeCopy('failed'):
      !job?(state.loading?duplicateCopy('busy'):mergeCopy('empty')):job.state==='blocked'?mergeBlocked(job.code):
      job.state==='failed'?mergeCopy('failed'):['cancelled','canceled'].includes(job.state)?mergeCopy('cancelled'):
      percent!==null?percent+'%':count!==null&&count>0?mergeCopy('processed').replace('{n}',String(count)):
      job.state==='queued'?mergeCopy('queue'):duplicateCopy('busy');
    const cancel=node.querySelector('[data-dupe-merge-cancel]');
    cancel.hidden=!mergeInProgress(job)||!job.id;
    cancel.disabled=state.loading;
  }
  function scheduleMergePoll(state){
    if(!mergeCurrent(state)||!mergeInProgress(state.job)||!state.job.id)return;
    clearTimeout(state.timer);
    state.timer=setTimeout(()=>{
      if(!mergeCurrent(state))return;
      if(document.hidden){scheduleMergePoll(state);return;}
      void mergeStatusRequest(state,'status',{job_id:state.job.id});
    },2500);
  }
  async function mergeStatusRequest(state,operation,fields){
    if(!mergeCurrent(state)||state.loading)return;
    clearTimeout(state.timer);
    state.loading=true;renderMergeDialog(state);
    try{
      const result=await api('dialogs/history-merges','POST',{operation,...fields});
      if(!mergeCurrent(state))return;
      const job=result&&Object.hasOwn(result,'job')?result.job:result;
      if(job==null&&operation!=='latest')throw Error('Missing job');
      if(job!=null&&(!job.id||!['queued','running','processing','completed','cancelled','canceled','blocked','failed'].includes(job.state)))throw Error('Unknown job state');
      if(state.job&&job&&state.job.id!==job.id)throw Error('Job changed');
      if(job?.state==='completed'&&state.job?.state!=='completed'){
        void refresh(false,false);
        if(duplicateCurrent(state.search))void searchDuplicateDialogs(state.search,state.search.mode);
      }
      state.job=job;
    }catch{
      if(mergeCurrent(state))state.error=true;
    }finally{
      if(mergeCurrent(state)){
        state.loading=false;renderMergeDialog(state);
        if(!state.error)scheduleMergePoll(state);
      }
    }
  }
  const mergeDisplayCopy=()=>({
    ru:{name:'Имя в общей карточке',phone:'Телефон в общей карточке',source:'Диалог',choose:'Выберите вариант',none:'Нет доступного варианта',load:'Загружаем варианты имени и телефона…',failed:'Не удалось проверить варианты.',retry:'Повторить'},
    az:{name:'Ümumi kartdakı ad',phone:'Ümumi kartdakı telefon',source:'Dialoq',choose:'Variant seçin',none:'Variant mövcud deyil',load:'Ad və telefon variantları yüklənir…',failed:'Variantları yoxlamaq mümkün olmadı.',retry:'Yenidən yoxla'},
    en:{name:'Display name on the combined card',phone:'Phone on the combined card',source:'Dialogue',choose:'Choose an option',none:'No option available',load:'Loading name and phone options…',failed:'Could not verify display options.',retry:'Retry'},
  })[i18n.language]||{name:'Display name',phone:'Display phone',source:'Dialogue',choose:'Choose an option',none:'No option available',load:'Loading display options…',failed:'Could not verify display options.',retry:'Retry'};
  const mergeComparePair=(group,panel)=>{
    const picks=[...panel.querySelectorAll('[data-dupe-merge-pick]')];
    const [left,right]=(group.length===2?[0,1]:picks.map(input=>Number(input.value))).map(i=>group[i]);
    if(!left||!right||left.channel_id!==right.channel_id||left.lead_id===right.lead_id||left.conversation_id===right.conversation_id||
       ![left,right].every(row=>row.provider==='connect'&&Number.isSafeInteger(row.lead_id)&&row.lead_id>0&&typeof row.conversation_id==='string'&&!!row.conversation_id)||
       !canUseHistoryMerge(left.channel_id))return null;
    return {left,right,key:JSON.stringify([dialogKey(left),dialogKey(right)].sort())};
  };
  function mergeDisplayOptions(result,pair){
    const field=(rows,key)=>{
      if(!Array.isArray(rows)||rows.length>2)throw Error('Invalid display options');
      const found=new Map();
      for(const item of rows){
        if(![pair.left.lead_id,pair.right.lead_id].includes(item?.lead_id)||typeof item[key]!=='string')throw Error('Out-of-pair display option');
        const label=item[key].trim();
        if(!label||label.length>180||/[\x00-\x1f\x7f]/.test(label)||(key==='display_phone'&&!verifiedDialogPhone({phone:label})))throw Error('Invalid display option');
        if(found.has(item.lead_id))throw Error('Ambiguous display option');
        found.set(item.lead_id,label);
      }
      return [...found].map(([lead_id,label])=>({lead_id,label}));
    };
    if(typeof result?.display_revision!=='string'||!/^[a-f0-9]{64}$/.test(result.display_revision))throw Error('Invalid display revision');
    return {revision:result.display_revision,name:field(result.name_choices,'display_name'),phone:field(result.phone_choices,'display_phone')};
  }
  function wireMergeDisplayChoices(search,group,panel,start,statusButton,busy){
    const slot=panel.querySelector('[data-dupe-display]'),picks=[...panel.querySelectorAll('[data-dupe-merge-pick]')];
    const copy=mergeDisplayCopy();
    let loadGeneration=0;
    const current=(pair,generation)=>duplicateCurrent(search)&&generation===loadGeneration&&slot.isConnected&&mergeComparePair(group,panel)?.key===pair.key;
    const disable=()=>{start.disabled=true;start.onclick=null;slot.replaceChildren();};
    const load=()=>{
      const generation=++loadGeneration;disable();
      const pair=mergeComparePair(group,panel);
      statusButton.disabled=busy||!pair;
      if(busy||!pair)return;
      const previews=search.mergePreviews;
      let preview=previews.get(pair.key);
      if(!preview){
        if(previews.size>=8)previews.delete(previews.keys().next().value);
        preview=api('dialogs/duplicates/preview','POST',{left:duplicateRoute(pair.left),right:duplicateRoute(pair.right)})
          .then(result=>mergeDisplayOptions(result,pair));
        previews.set(pair.key,preview);
      }
      const note=document.createElement('p');note.setAttribute('role','status');note.textContent=copy.load;slot.append(note);
      preview.then(choices=>{
        if(!current(pair,generation))return;
        slot.replaceChildren();
        const fields={};
        for(const key of ['name','phone']){
          const label=document.createElement('label'),select=document.createElement('select');
          const options=choices[key];
          label.textContent=copy[key];select.dataset.dupeDisplayField=key;fields[key]=select;
          select.add(new Option(options.length?copy.choose:copy.none,''));
          for(const [index,option] of options.entries()){
            const source=option.lead_id===pair.left.lead_id?1:2;
            select.add(new Option(option.label+' · '+copy.source+' '+source,String(index)));
          }
          select.disabled=!options.length;label.append(select);slot.append(label);
        }
        function display(){
          const picked={revision:choices.revision};
          for(const key of ['name','phone']){
            const options=choices[key],value=fields[key].value;
            if(!options.length)picked[key+'_lead_id']=null;
            else if(!/^\d+$/.test(value)||!options[Number(value)])return null;
            else picked[key+'_lead_id']=options[Number(value)].lead_id;
          }
          return picked;
        }
        for(const select of Object.values(fields))select.onchange=()=>{start.disabled=!current(pair,generation)||!display();};
        start.onclick=()=>{const selected=display();if(current(pair,generation)&&selected)openMergeDialog(search,group,'create',selected);};
        start.disabled=!display();
      },()=>{
        if(!current(pair,generation))return;
        note.textContent=copy.failed;
        const retry=document.createElement('button');retry.type='button';retry.className='outline';retry.textContent=copy.retry;
        retry.onclick=()=>{if(!current(pair,generation))return;previews.delete(pair.key);load();};
        slot.append(retry);
      });
    };
    for(const select of picks)select.onchange=load;
    load();
  }
  function openMergeDialog(search,group,operation,display=null){
    if(!duplicateCurrent(search)||!canUseHistoryMerge()||mergeDialog||group.length<2)return;
    const panel=search.node.querySelector('[data-dupe-results]');
    const pair=mergeComparePair(group,panel);
    if(!pair||(operation==='create'&&!display))return;
    const {left,right}=pair;
    const [a,b]=[left,right].sort((a,b)=>dialogKey(a).localeCompare(dialogKey(b)));
    const routes={left:duplicateRoute(a),right:duplicateRoute(b)};
    const node=document.createElement('dialog');
    node.id='operatorHistoryMerge';node.setAttribute('aria-labelledby','operatorHistoryMergeTitle');
    node.innerHTML=`<header><h2 id="operatorHistoryMergeTitle"></h2><button type="button" class="outline" data-dupe-merge-close aria-label="${esc(duplicateCopy('close'))}">×</button></header><p role="status" data-dupe-merge-progress></p><p class="sub" data-dupe-merge-note hidden></p><progress max="100" aria-label="${esc(mergeCopy('running'))}"></progress><button type="button" class="outline" data-dupe-merge-cancel hidden>${esc(mergeCopy('cancel'))}</button>`;
    const state={node,search,owner:search.owner,epoch:search.epoch,source:left.channel_id,job:null,loading:false,error:false};
    mergeDialog=state;document.body.append(node);
    const close=node.querySelector('[data-dupe-merge-close]');
    close.onclick=closeMergeDialog;
    node.addEventListener('cancel',event=>{event.preventDefault();closeMergeDialog();});
    node.querySelector('[data-dupe-merge-cancel]').onclick=()=>{if(state.job?.id)void mergeStatusRequest(state,'cancel',{job_id:state.job.id});};
    if(typeof node.showModal==='function')node.showModal();else node.setAttribute('open','');
    close.focus();
    if(operation==='latest'){void mergeStatusRequest(state,'latest',routes);return;}
    const key=JSON.stringify([state.owner,pair.key,display]);
    // Do not create a second job while an earlier click for this pair is still
    // unacknowledged, even if the owner closed and reopened the progress modal.
    const requestId=mergeRequests.get(key)||crypto.randomUUID();
    if(!mergeRequests.has(key)&&mergeRequests.size>=20)mergeRequests.delete(mergeRequests.keys().next().value);
    mergeRequests.set(key,requestId);
    void mergeStatusRequest(state,'create',{...routes,display,request_id:requestId}).finally(()=>{
      if(state.job&&mergeRequests.get(key)===requestId)mergeRequests.delete(key);
    });
  }
  let duplicateDialog=null;
  const duplicateRoute=row=>({provider:'connect',channel_id:row.channel_id,conversation_id:row.conversation_id,lead_id:row.lead_id});
  const duplicateCardName=row=>{const name=dialogTitle(row);return name===t('whatsappContact')?duplicateCopy('noName'):name;};
  function syncDuplicateButton(){
    const button=$('operatorFindDuplicates');
    if(button){button.hidden=!canUseDuplicateSearch();button.textContent=duplicateCopy('title');}
  }
  function closeDuplicateSearch(force=false){
    const state=duplicateDialog;if(!state||state.stage==='saving'&&!force)return;
    closeMergeDialog();
    duplicateDialog=null;
    if(state.node.open&&typeof state.node.close==='function')state.node.close();
    state.node.remove();
    if(!force&&canUseDuplicateSearch())$('operatorSearch')?.focus();
  }
  const duplicateCurrent=state=>state===duplicateDialog&&state.epoch===epoch&&state.owner===identity(member)&&canUseDuplicateSearch();
  function duplicateGroups(state){
    const groups=new Map();
    for(const row of state.results){
      if(!Number.isSafeInteger(row.candidate_group))continue;
      // Defense-in-depth: a server group cannot authorize a cross-source pair.
      const key=JSON.stringify([row.candidate_group,row.channel_id]);
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(row);
    }
    return [...groups.values()].filter(group=>group.length>=2);
  }
  const completedDuplicateRoute=row=>Boolean(row.archive_read_only||['closed','dismissed'].includes(row.lifecycle?.state));
  const duplicateDisplayPhoneEditable=row=>row.display_phone_editable===true&&!completedDuplicateRoute(row)
    &&!row.contact_identity_conflict&&!row.identity_conflict&&!verifiedDialogPhone(row)&&!contactDetails(row)?.phone;
  const duplicateCardDetails=row=>[verifiedDialogPhone(row)||verifiedDialogPhone({phone:row.manual_display_phone}),row.channel_name].filter(Boolean).join(' · ');
  function renderDuplicateResults(state){
    if(!duplicateCurrent(state))return;
    const panel=state.node.querySelector('[data-dupe-results]');
    const groups=duplicateGroups(state),group=groups[state.groupIndex]||[],busy=['searching','saving'].includes(state.stage);
    const status=state.node.querySelector('[data-dupe-status]');
    status.textContent=state.error||((busy)?duplicateCopy('busy'):'');
    state.node.querySelectorAll('[data-dupe-form] input,[data-dupe-form] button').forEach(el=>el.disabled=state.stage==='saving');
    state.node.querySelector('[data-dupe-close]').disabled=state.stage==='saving';
    const visible=state.mode==='missing'?state.results:group;
    const cards=visible.map(row=>{
      const index=state.results.indexOf(row);
      // No internal route identifiers ever enter displayed HTML or attributes.
      return `<div class="operator-dupe-row"><button type="button" class="outline operator-dupe-open" data-dupe-open="${index}"><strong data-user-content>${esc(duplicateCardName(row))}</strong><span data-user-content>${esc(duplicateCardDetails(row))}</span><small>${esc(duplicateCopy('open'))}</small></button>
      ${state.mode==='missing'&&duplicateDisplayPhoneEditable(row)?`<form data-dupe-phone-form="${index}"><input type="tel" maxlength="32" aria-label="${esc(duplicateCopy('manual'))}" placeholder="${esc(duplicateCopy('manual'))}" required ${busy?'disabled':''}><button type="submit" class="outline" ${busy?'disabled':''}>${esc(duplicateCopy('save'))}</button></form>`:''}</div>`;
    }).join('');
    panel.innerHTML=cards?(state.mode==='missing'?cards:`<div class="operator-dupe-pair">${cards}</div>`):((state.searched&&!busy&&!state.error)?`<p>${esc(duplicateCopy('empty'))}</p>`:'');
    if(groups.length&&state.mode!=='missing'){
      const count=duplicateCopy('count').replace('{index}',String(state.groupIndex+1)).replace('{total}',String(groups.length));
      panel.insertAdjacentHTML('afterbegin',`<nav class="operator-dupe-actions"><button type="button" class="outline" data-dupe-prev ${busy||!state.groupIndex?'disabled':''}>← <span>${esc(duplicateCopy('prev'))}</span></button><span aria-live="polite" data-dupe-count>${esc(count)}</span><button type="button" class="outline" data-dupe-next ${busy||state.groupIndex>=groups.length-1?'disabled':''}><span>${esc(duplicateCopy('next'))}</span> →</button></nav>`);
      panel.querySelector('[data-dupe-prev]').onclick=()=>move(-1);
      panel.querySelector('[data-dupe-next]').onclick=()=>move(1);
      function move(increment){
        const next=state.groupIndex+increment;
        if(!duplicateCurrent(state)||busy||next<0||next>=groups.length)return;
        state.error='';state.groupIndex=next;renderDuplicateResults(state);
        panel.querySelector(increment>0?'[data-dupe-next]:not(:disabled)':'[data-dupe-prev]:not(:disabled)')?.focus();
      }
    }
    if(state.mode!=='missing'&&group.length){
      if(!canUseHistoryMerge(group[0]?.channel_id)){
        panel.insertAdjacentHTML('beforeend',`<p data-dupe-merge-unavailable>${esc(duplicateCopy('unavailable'))}</p>`);
      }else{
        const options=group.map((row,index)=>`<option value="${index}">${esc(duplicateCardName(row))}</option>`).join('');
        panel.insertAdjacentHTML('beforeend',`${group.length>2?`<div class="operator-dupe-actions"><label>${esc(mergeCopy('left'))}<select data-dupe-merge-pick>${options}</select></label><label>${esc(mergeCopy('right'))}<select data-dupe-merge-pick>${options}</select></label></div>`:''}<div data-dupe-display></div><div class="operator-dupe-actions"><button type="button" class="primary" data-dupe-merge-start ${busy?'disabled':''}>${esc(mergeCopy('start'))}</button><button type="button" class="outline" data-dupe-merge-status ${busy?'disabled':''}>${esc(mergeCopy('status'))}</button></div>`);
        const selectors=[...panel.querySelectorAll('[data-dupe-merge-pick]')];
        if(selectors.length)selectors[1].value='1';
        const start=panel.querySelector('[data-dupe-merge-start]'),statusButton=panel.querySelector('[data-dupe-merge-status]');
        wireMergeDisplayChoices(state,group,panel,start,statusButton,busy);
        statusButton.onclick=()=>openMergeDialog(state,group,'latest');
      }
    }
    if(state.offset!=null)panel.insertAdjacentHTML('beforeend',`<button type="button" class="outline" data-dupe-more ${busy?'disabled':''}>${esc(duplicateCopy('more'))}</button>`);
    panel.querySelectorAll('[data-dupe-open]').forEach(button=>button.onclick=()=>{
      const row=state.results[Number(button.dataset.dupeOpen)];
      if(!duplicateCurrent(state)||!row||state.stage==='saving')return;
      closeDuplicateSearch();void openDialog(row,false,'',{userOpened:true});
    });
    panel.querySelectorAll('[data-dupe-phone-form]').forEach(form=>form.onsubmit=event=>{
      event.preventDefault();
      const input=form.querySelector('input');
      if(!verifiedDialogPhone({phone:input.value})){
        input.setCustomValidity(duplicateCopy('noPhone'));input.reportValidity();input.oninput=()=>input.setCustomValidity('');return;
      }
      void saveDuplicateDisplayPhone(state,Number(form.dataset.dupePhoneForm),input.value);
    });
    const more=panel.querySelector('[data-dupe-more]');
    if(more)more.onclick=()=>void searchDuplicateDialogs(state,state.mode,true);
  }
  async function searchDuplicateDialogs(state,mode,append=false){
    if(!duplicateCurrent(state)||state.stage==='saving')return;
    const rev=++state.rev;
    state.error='';state.stage='searching';state.searched=true;
    if(!append){state.results=[];state.offset=null;state.groupIndex=0;state.mergePreviews.clear();}
    state.mode=mode;
    renderDuplicateResults(state);
    try{
      const result=await api('dialogs/duplicates','POST',{mode,offset:append?state.offset:0});
      if(!duplicateCurrent(state)||rev!==state.rev)return;
      const incoming=Array.isArray(result?.dialogs)?result.dialogs.filter(row=>row?.provider==='connect'&&row.channel_id&&row.conversation_id&&row.lead_id):[];
      const rowsByKey=new Map(state.results.map(row=>[dialogKey(row),row]));
      for(const row of incoming)rowsByKey.set(dialogKey(row),row);
      state.results=[...rowsByKey.values()];
      state.offset=Number.isSafeInteger(result?.next_offset)?result.next_offset:null;
    }catch{if(duplicateCurrent(state)&&rev===state.rev)state.error=duplicateCopy('failed');}
    if(duplicateCurrent(state)&&rev===state.rev){state.stage='results';renderDuplicateResults(state);}
  }
  async function saveDuplicateDisplayPhone(state,index,value){
    const row=state.results[index],phone=String(value).trim();
    if(!duplicateCurrent(state)||!row||state.stage!=='results'||!verifiedDialogPhone({phone})||!duplicateDisplayPhoneEditable(row))return;
    state.stage='saving';state.error='';renderDuplicateResults(state);
    try{
      const result=await api('dialogs/contact-display-phone','POST',{...duplicateRoute(row),phone});
      if(!duplicateCurrent(state))return;
      const saved=verifiedDialogPhone({phone:result?.display_phone});
      if(!saved)throw new Error('no display phone');
      state.results=state.results.filter(item=>!sameDialog(item,row));
      void refresh(false,false);
    }catch{if(duplicateCurrent(state))state.error=duplicateCopy('failed');}
    if(duplicateCurrent(state)){state.stage='results';renderDuplicateResults(state);}
  }
  function openDuplicateSearch(){
    if(!canUseDuplicateSearch()||duplicateDialog)return;

    const node=document.createElement('dialog');
    node.id='operatorDuplicateSearch';node.setAttribute('aria-labelledby','operatorDuplicateTitle');
    node.innerHTML=`<header><h2 id="operatorDuplicateTitle">${esc(duplicateCopy('title'))}</h2><button type="button" class="outline" data-dupe-close aria-label="${esc(duplicateCopy('close'))}">×</button></header>
      <form data-dupe-form>
        <label><input type="checkbox" data-dupe-mode="phone" checked> ${esc(duplicateCopy('phone'))}</label>
        <label><input type="checkbox" data-dupe-mode="name"> ${esc(duplicateCopy('name'))}</label>
        <button type="submit" class="primary">${esc(duplicateCopy('search'))}</button>
      </form>
      <p role="status" data-dupe-status></p><section data-dupe-results></section>`;
    const state={node,owner:identity(member),epoch,rev:0,mode:'phone',offset:null,results:[],groupIndex:0,mergePreviews:new Map(),stage:'results'};
    duplicateDialog=state;document.body.append(node);
    const form=node.querySelector('form'),phone=form.querySelector('[data-dupe-mode="phone"]'),name=form.querySelector('[data-dupe-mode="name"]');
    form.onsubmit=event=>{event.preventDefault();void searchDuplicateDialogs(state,phone.checked?(name.checked?'both':'phone'):(name.checked?'name':'missing'));};
    node.querySelector('[data-dupe-close]').onclick=()=>closeDuplicateSearch();
    node.addEventListener('cancel',event=>{event.preventDefault();closeDuplicateSearch();});
    if(typeof node.showModal==='function')node.showModal();else node.setAttribute('open','');
    phone.focus();
  }
  function install(){
    const host=$('operatorDialogs');if(!host||$('operatorRows'))return;
    host.innerHTML=`<div class="operator-workspace" id="operatorWorkspace"><section class="operator-list-pane" aria-label="${esc(t('dialogs'))}"><div class="operator-filters"><div class="operator-search"><label class="operator-search-label" for="operatorSearch" data-i18n="search">${t('search')}</label><input type="search" id="operatorSearch" autocomplete="off" data-lpignore="true" data-1p-ignore="true" data-i18n-placeholder="searchShort" placeholder="${esc(t('searchShort'))}" aria-label="${esc(t('search'))}"><button type="button" class="outline" id="operatorSearchClear" aria-label="${esc(t('clearSearch'))}" title="${esc(t('clearSearch'))}" hidden>×</button></div><button type="button" class="outline operator-filter-toggle" id="operatorFiltersToggle" aria-expanded="false" aria-controls="operatorAdvanced" aria-label="${esc(t('filters'))}" title="${esc(t('filters'))}"><svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5h16l-6.5 7.5V19l-3 1v-7.5z"/></svg></button><div class="operator-advanced" id="operatorAdvanced" role="group" aria-label="${esc(t('filters'))}" data-open="false"><label><span data-i18n="channel">${t('channel')}</span><select id="operatorChannel"></select></label><div id="operatorSourcePicker"><span id="operatorSourceLabel"></span><button id="operatorSourceTrigger" type="button" aria-expanded="false" aria-controls="operatorSourceFilter" aria-labelledby="operatorSourceLabel operatorSourceSelection"><span id="operatorSourceSelection"></span><svg aria-hidden="true" width="14" height="14" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="m2.5 4.5 3.5 3.5 3.5-3.5"/></svg></button><fieldset id="operatorSourceFilter" aria-labelledby="operatorSourceLabel" hidden>${['',...dialogueSources].map(source=>'<label><input type="checkbox" data-source-filter="'+source+'"><span></span></label>').join('')}</fieldset><small id="operatorSourceScopeHint" hidden></small></div><label><span data-i18n="agent">${t('agent')}</span><select id="operatorAgent"></select></label><label><span data-i18n="status">${t('status')}</span><select id="operatorState"></select></label><label><span id="operatorFilterScopeLabel">${esc(filterCopy('scope'))}</span><select id="operatorLifecycle"></select></label><template id="operatorColleagueTemplate"><label id="operatorColleagueLabel"><span></span><select id="operatorColleague"></select></label></template><label id="operatorCompanyAgeLabel"><span>${esc(companyAgeCopy('label'))}</span><select id="operatorCompanyAge" disabled aria-describedby="operatorCompanyAgeHint">${['all','new','old'].map(age=>`<option value="${age}">${esc(companyAgeCopy(age))}</option>`).join('')}</select><small id="operatorCompanyAgeHint">${esc(companyAgeCopy('hint'))}</small></label><p id="operatorFilterSaveStatus" role="status" aria-live="polite"></p></div></div><div id="operatorInboxModes" class="operator-source-items" role="group" aria-label="${esc(t('dialogs'))}"></div><div id="operatorCommentPublications" hidden></div><p id="operatorResultsCount" class="operator-results-count" aria-live="polite"></p><p id="operatorSearchLoading" role="status" aria-live="polite" hidden><span class="operator-search-spinner" aria-hidden="true"></span><span>${t('searching')}</span></p><p id="operatorNotice" role="status" aria-live="polite"></p><p id="operatorBulkCompletionStatus" role="status" aria-live="polite" hidden></p><p id="operatorPullStatus" class="operator-pull-status" role="status" aria-live="polite" hidden></p><div id="operatorListScroll"><div id="operatorRows" role="listbox" aria-label="${esc(t('dialogs'))}"></div><button type="button" class="outline" id="operatorMore" hidden>${t('more')}</button></div></section><section class="operator-conversation-pane" id="operatorConversationPane" data-selected="false"><header id="operatorConversationHeader" class="operator-conversation-header"><div class="operator-conversation-empty">${t('chooseDialog')}</div></header><div id="operatorConversationLayout"><div id="operatorConversationContent" class="operator-conversation-content"><div class="operator-conversation-placeholder">${t('chooseDialog')}</div></div></div><section id="operatorPublicationConversation" hidden></section></section></div>`;
    const style=document.createElement('style');style.textContent=`.operator-panel{background:var(--card);color:var(--ink)}.operator-copilot-header{display:none}.operator-filters{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:7px;margin:0 0 7px}.operator-filters label{min-width:0;margin:0}.operator-advanced{grid-column:1/-1;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}.operator-tools-menu{position:relative;align-self:center}.operator-tools-menu summary{display:grid;place-items:center;width:36px;height:36px;border:1px solid var(--line);border-radius:8px;color:var(--ink);background:var(--card);font-size:22px;line-height:1;cursor:pointer;list-style:none}.operator-tools-menu summary::-webkit-details-marker{display:none}.operator-tools-menu[open] summary{border-color:var(--brand)}.operator-tools-menu>button{position:absolute;z-index:5;right:0;top:calc(100% + 4px);width:max-content;max-width:min(260px,80vw);background:var(--card);color:var(--ink);box-shadow:0 8px 24px #0002}.operator-tools-menu>button[hidden]{display:none!important}.operator-tools-menu[open]{z-index:8}.operator-tools-menu[open]>button:not([hidden]){position:relative;inset:auto;display:block;width:100%;max-width:min(260px,80vw);text-align:left}.operator-tools-menu[open] #operatorSoundStatus:not(:empty){position:relative;max-width:min(260px,80vw);padding:4px 8px;background:var(--card);border:1px solid var(--line);border-radius:6px;box-shadow:0 8px 24px #0002}.operator-filters input,.operator-filters select{min-width:0;width:100%;color:var(--ink);background:var(--card)}.operator-row{display:grid;grid-template-columns:minmax(160px,1.4fr) minmax(120px,1fr) minmax(160px,1fr) auto;align-items:center;gap:16px;padding:17px 0;border-bottom:1px solid var(--line)}.operator-row small{display:block;color:var(--muted);overflow-wrap:anywhere}.operator-state{display:inline-flex;border-radius:20px;background:var(--paper);padding:4px 9px;font-size:12px;font-weight:650}.operator-state[data-state=automatic]{color:var(--app-success-ink,#11865b);background:color-mix(in srgb,var(--app-success-ink,#11865b) 10%,var(--card))}.operator-state[data-state=manual],.operator-state.operator-row-company{color:var(--brand);background:color-mix(in srgb,var(--brand) 11%,var(--card))}.operator-state[data-state=needs_assignment],.operator-state[data-state=attention],.operator-state[data-state=human],.operator-state[data-state=paused]{color:var(--app-warning-ink,#8a5a00);background:var(--app-warning-bg,#fff2d9)}.operator-state[data-state=no_agent]{color:var(--muted);background:var(--paper)}.operator-state[data-state=blocked],.operator-state[data-state=error]{color:var(--danger,#b42318);background:color-mix(in srgb,var(--danger,#b42318) 9%,var(--card))}.operator-chat-meta{display:flex;flex-wrap:wrap;gap:14px;padding:14px 0}.operator-chat-meta>div{min-width:100px;overflow-wrap:anywhere}.operator-chat-meta small{display:block;color:var(--muted)}.operator-chat-actions{display:flex;gap:8px;flex-wrap:wrap}.operator-chat-notice{color:var(--app-warning-ink,#8a5a00);background:var(--app-warning-bg,#fff2d9);border-radius:10px;padding:11px;margin:12px 0}.operator-chat-history{max-height:45vh;overflow:auto;overscroll-behavior:contain;padding:8px 0}.operator-message{max-width:88%;margin:10px 0;padding:11px 13px;border:1px solid var(--line);border-radius:12px;background:var(--paper);white-space:pre-wrap;overflow-wrap:anywhere}.operator-message[data-direction=outgoing]{margin-left:auto;background:color-mix(in srgb,var(--brand) 10%,var(--card))}.operator-message[data-direction=system]{max-width:100%;text-align:center;background:transparent;border-style:dashed}.operator-message small{display:block;color:var(--muted);font-size:11px;margin-top:5px}.operator-composer{display:flex;flex-direction:column;gap:8px;margin:12px 0;padding:9px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);min-width:0}.operator-composer textarea{display:block;width:100%;box-sizing:border-box;min-width:0;resize:none;overflow-y:hidden;min-height:54px;max-height:180px;background:transparent;color:var(--ink);padding:7px;border:0;outline:none}.operator-composer-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.operator-composer-actions button{min-height:36px;padding:7px 11px}.operator-composer-actions #sendChat{margin-left:auto}.operator-chat-actions button:disabled{opacity:.55;cursor:not-allowed}.operator-error{color:var(--danger,#b42318);overflow-wrap:anywhere}.operator-results-count{margin:2px 2px 6px;color:var(--muted);font-size:11px}.operator-pull-status{margin:2px;color:var(--muted);font-size:12px}.operator-pull-status[hidden]{display:none!important}.operator-results-count:empty{display:none}#dialogsAttentionCount,#supportUnresolvedCount{margin-left:auto;font-size:11px;flex:none}@media(max-width:850px){.operator-filters{grid-template-columns:1fr 1fr}.operator-search{grid-column:1/-1}.operator-row{grid-template-columns:1fr auto}.operator-row>div:nth-child(2){grid-column:1}.operator-row>button{grid-column:2;grid-row:1/4}.operator-chat-history{max-height:42dvh}}@media(max-width:440px){.operator-filters{grid-template-columns:1fr}.operator-search{grid-column:auto}.operator-composer{flex-direction:column;align-items:stretch}.operator-chat-actions button{flex:1;white-space:normal}.operator-row{gap:10px}.operator-message{max-width:96%}}`;
    style.textContent+=`.operator-filter-toggle{display:none}.operator-display-name{display:flex;flex-wrap:wrap;gap:8px;align-items:end;margin:12px 0}.operator-display-name label{flex:1;min-width:190px}.operator-display-name input{width:100%;box-sizing:border-box;color:var(--ink);background:var(--card)}@media(max-width:600px){.operator-filter-toggle{display:block}.operator-advanced{display:none}.operator-advanced[data-open=true]{display:grid;grid-template-columns:1fr;gap:8px;grid-column:1/-1}}`;
    style.textContent+=`@media(prefers-reduced-motion:no-preference){.operator-message-enter{animation:operator-message-appear 150ms ease-out both}}@keyframes operator-message-appear{from{opacity:.55;transform:translateY(4px)}to{opacity:1;transform:translateY(0)}}@media(prefers-reduced-motion:reduce){.operator-message-enter{animation:none!important}}`;
    document.head.appendChild(style);
    style.textContent+=`.operator-display-name{display:none}.operator-dialog-shell{display:flex;flex:1;min-height:0;flex-direction:column;padding:0 2px}.operator-dialog-head{display:flex;align-items:center;justify-content:space-between;gap:10px;min-width:0}.operator-dialog-head-main{display:flex;align-items:center;gap:8px;min-width:0;flex:1}.operator-dialog-title{display:flex;align-items:center;gap:4px;min-width:0;font-size:18px;font-weight:700}.operator-dialog-title-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.operator-channel-label{color:var(--muted);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.operator-icon-button{border:0;background:transparent;color:var(--muted);padding:4px 6px;line-height:1;font-size:16px;cursor:pointer}.operator-icon-button:hover,.operator-icon-button:focus-visible{color:var(--ink);background:var(--paper);border-radius:7px}.operator-title-edit,.operator-inline-name-edit{display:flex;align-items:center;gap:4px;min-width:0}.operator-title-edit input,.operator-inline-name-edit input{min-width:0;width:min(290px,55vw);color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:7px;padding:5px 7px}.operator-dialog-summary{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 0;border-bottom:1px solid var(--line)}.operator-dialog-summary .operator-summary-item{font-size:12px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:180px}.operator-primary-action{display:flex;gap:8px;flex-wrap:wrap;margin-left:auto;max-width:100%}.operator-more-actions{position:relative}.operator-more-actions summary{list-style:none}.operator-more-actions summary::-webkit-details-marker{display:none}.operator-more-actions[open] .operator-action-menu{display:grid}.operator-action-menu{display:none;position:absolute;right:0;top:calc(100% + 5px);z-index:4;min-width:210px;padding:6px;background:var(--card);border:1px solid var(--line);border-radius:10px;box-shadow:0 9px 24px #0002}.operator-action-menu button{justify-content:flex-start;text-align:left;border:0;background:transparent;color:var(--ink);padding:8px;border-radius:6px}.operator-action-menu button:hover,.operator-action-menu button:focus-visible{background:var(--paper)}.operator-status-explanation{margin:8px 0;font-size:12px;color:var(--app-warning-ink,#8a5a00)}.operator-dialog-details{margin:7px 0;font-size:12px;color:var(--muted)}.operator-dialog-details summary{cursor:pointer}.operator-dialog-details dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:5px 10px;margin:8px 0}.operator-dialog-details dd{margin:0;overflow-wrap:anywhere}.operator-chat-history{flex:1;min-height:220px;max-height:none}.operator-message{padding:10px 12px}.operator-message-meta{position:relative;display:flex;align-items:center;gap:4px;color:var(--muted);font-size:11px;margin-top:6px;white-space:normal}.operator-message-meta time{white-space:nowrap}.operator-participant-name[data-participant-menu]{cursor:pointer}.operator-participant-name[data-participant-menu]:focus-visible{outline:1px solid var(--brand);outline-offset:2px;border-radius:3px}.operator-participant-menu{position:absolute;z-index:3;left:0;bottom:calc(100% + 5px);padding:4px;background:var(--card);border:1px solid var(--line);border-radius:8px;box-shadow:0 7px 18px #0002}.operator-participant-menu button{border:0;background:transparent;color:var(--ink);padding:6px 8px;white-space:nowrap}.operator-media-card{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:7px;padding:7px 8px;background:var(--card);border:1px solid var(--line);border-radius:9px;white-space:normal}.operator-media-card span:first-child{font-size:12px;color:var(--muted)}.operator-message-caption{margin-top:7px}.operator-composer{margin:10px 0 0}.operator-composer textarea{min-height:54px}.operator-audio-duration{font-size:11px;color:var(--muted)}@media(max-width:600px){.operator-dialog-title{font-size:16px}.operator-channel-label{max-width:105px}.operator-dialog-summary{gap:6px}.operator-dialog-summary .operator-summary-item{max-width:128px}.operator-primary-action{margin-left:0}.operator-action-menu{position:fixed;right:14px;max-width:calc(100vw - 28px)}}@media(max-width:440px){.operator-composer-actions{flex-wrap:wrap}.operator-composer-actions button{width:auto;max-width:100%}.operator-composer-actions #sendChat{margin-left:auto}.operator-title-edit input{width:48vw}.operator-dialog-summary .operator-summary-item{max-width:100px}}`;
    style.textContent+=`.operator-assignment-form{padding:12px;border:1px solid var(--line);border-radius:10px}.operator-assignment-form select{display:block;width:100%;max-width:100%;margin-top:6px}.operator-assignment-form p{font-size:12px;overflow-wrap:anywhere}.operator-assignment-form button{margin:4px 6px 0 0}@media(max-width:440px){.operator-assignment-form button{width:100%;margin-right:0}}`;
    style.textContent+=`.operator-media-card{align-items:center}.operator-media-card[data-media-kind=image]{display:grid;justify-items:start}.operator-media-card .operator-media-preview{display:block;max-width:min(190px,70vw);max-height:150px;object-fit:cover;border-radius:7px;cursor:zoom-in}.operator-media-card .operator-media-preview.is-expanded{max-width:100%;max-height:65vh;cursor:zoom-out}.operator-media-card .operator-media-audio{display:flex;align-items:center;gap:7px;width:min(290px,100%)}.operator-media-card .operator-media-audio button{flex:none;min-width:34px;height:34px;border-radius:50%;padding:0}.operator-media-card .operator-media-audio input{min-width:0;flex:1;accent-color:var(--brand)}.operator-media-card .operator-media-video{display:block;max-width:min(310px,100%);max-height:220px;border-radius:7px;background:#000}.operator-media-file-meta{font-size:11px;color:var(--muted)}@media(max-width:440px){.operator-media-card .operator-media-preview{max-width:100%;max-height:132px}.operator-media-card .operator-media-audio{width:100%}}`;
    style.textContent+=`#operatorDiagnosticsModal{position:fixed;inset:0;z-index:18000;display:grid;place-items:center;padding:clamp(12px,3vw,28px)}#operatorDiagnosticsModal[hidden]{display:none!important}.operator-diagnostics-backdrop{position:absolute;inset:0;background:#071d1688;backdrop-filter:blur(3px)}.operator-diagnostics-card{position:relative;z-index:1;width:min(520px,100%);max-height:min(90dvh,720px);display:flex;flex-direction:column;overflow:hidden;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:18px;box-shadow:0 24px 80px #0005}.operator-diagnostics-card>header{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;padding:18px 22px;border-bottom:1px solid var(--line)}.operator-diagnostics-card h2{margin:0;font-size:20px}.operator-diagnostics-card header p{margin:5px 0 0;color:var(--muted);overflow-wrap:anywhere}.operator-diagnostics-body{overflow:auto;padding:16px 22px}#operatorReplyDiagnostics:empty{display:none}.operator-diagnostic-row{display:grid;grid-template-columns:24px minmax(0,1fr);gap:10px;padding:11px 0}.operator-diagnostic-row strong{display:block}.operator-diagnostic-row p{margin:4px 0 0;color:var(--muted);overflow-wrap:anywhere}.operator-diagnostic-icon{display:grid;place-items:center;width:20px;height:20px;border:1px solid var(--line);border-radius:50%;font-weight:800;font-size:12px}.operator-diagnostic-row[data-state=ok] .operator-diagnostic-icon{color:#11733b;border-color:#19a65a}.operator-diagnostic-row[data-state=blocked] .operator-diagnostic-icon{color:#a4231a;border-color:#df5b48}.operator-diagnostic-actions{margin:14px 0 0;padding:16px 0;border-top:1px solid var(--line)}.operator-diagnostic-actions h3{margin:0 0 8px;font-size:15px}.operator-diagnostic-actions p{margin:6px 0}.operator-diagnostic-actions p[data-primary=true]{font-weight:700}.operator-diagnostic-technical{margin-top:14px;padding-top:10px;border-top:1px solid var(--line)}.operator-diagnostic-technical summary{cursor:pointer;min-height:44px;padding:10px 0}.operator-diagnostic-technical-row{padding:10px 0;border-top:1px solid var(--line)}.operator-diagnostic-technical-row h4{margin:0 0 6px;font-size:13px}.operator-diagnostic-technical-row p{margin:0;color:var(--muted);overflow-wrap:anywhere}.operator-diagnostic-technical-row dl{display:grid;grid-template-columns:minmax(100px,auto) 1fr;gap:5px 10px;margin:0;font-size:12px}.operator-diagnostic-technical-row dd{margin:0;overflow-wrap:anywhere}@media(max-width:600px){.operator-diagnostics-card{max-height:94dvh}.operator-diagnostics-card>header,.operator-diagnostics-body{padding:15px 16px}.operator-diagnostics-card h2{font-size:18px}}@media(max-width:390px){#operatorDiagnosticsModal{padding:0}.operator-diagnostics-card{width:100%;height:100dvh;max-height:none;border-radius:0}.operator-diagnostic-technical-row dl{grid-template-columns:1fr}}`;
    style.textContent+=`#operatorGroupSettingsModal{position:fixed;inset:0;z-index:18000;display:grid;place-items:center;padding:clamp(12px,3vw,28px)}#operatorGroupSettingsModal[hidden]{display:none!important}.operator-group-settings-backdrop{position:absolute;inset:0;background:#071d1688;backdrop-filter:blur(3px)}.operator-group-settings-card{position:relative;z-index:1;width:min(760px,100%);max-height:min(90dvh,920px);display:flex;flex-direction:column;overflow:hidden;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:18px;box-shadow:0 24px 80px #0005}.operator-group-settings-card>header{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;padding:16px 18px;border-bottom:1px solid var(--line)}.operator-group-settings-card h2{margin:0;font-size:18px}.operator-group-settings-card header p{margin:5px 0 0;color:var(--muted);overflow-wrap:anywhere}.operator-group-settings-body{overflow:auto;padding:14px 18px}.operator-group-agent{padding:12px 0;border-bottom:1px solid var(--line)}.operator-group-agent:last-child{border-bottom:0}.operator-group-agent h3{margin:0;font-size:16px}.operator-group-agent p{margin:5px 0 0;color:var(--muted);overflow-wrap:anywhere}.operator-group-settings-form{margin-top:12px;padding-top:12px;border-top:1px solid var(--line)}.operator-group-settings-form label{display:block;margin:8px 0}.operator-group-settings-form select,.operator-group-settings-form input{display:block;width:100%;box-sizing:border-box;margin-top:5px;color:var(--ink);background:var(--card)}.operator-group-settings-form input{padding:8px;border:1px solid var(--line);border-radius:8px}.operator-group-settings-form select{min-height:40px}.operator-group-settings-actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}.operator-results-count{margin:2px 2px 6px;color:var(--muted);font-size:11px}.operator-pull-status{margin:2px;color:var(--muted);font-size:12px}.operator-pull-status[hidden]{display:none!important}.operator-results-count:empty{display:none}@media(max-width:600px){.operator-group-settings-card{max-height:94dvh}.operator-group-settings-card>header,.operator-group-settings-body{padding:15px 16px}.operator-group-settings-card h2{font-size:18px}}@media(max-width:390px){#operatorGroupSettingsModal{padding:0}.operator-group-settings-card{width:100%;height:100dvh;max-height:none;border-radius:0}}`;
    style.textContent+=`.operator-copilot{border:1px solid var(--line);border-radius:10px;padding:10px;margin-top:8px;background:var(--paper);color:var(--ink)}.operator-copilot[hidden]{display:none}.operator-copilot-actions{display:flex;flex-wrap:wrap;gap:6px}.operator-copilot textarea{box-sizing:border-box;width:100%;min-height:56px;resize:vertical;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px}.operator-copilot-result{white-space:pre-wrap;overflow-wrap:anywhere;max-height:220px;overflow:auto;padding:8px;background:var(--card);border-radius:8px}.operator-copilot-result[hidden]{display:none}.operator-complete-modal{position:fixed;inset:0;z-index:22000;display:grid;place-items:center;padding:16px;background:#071d1688}.operator-complete-card{width:min(520px,100%);max-height:90dvh;overflow:auto;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:14px;padding:18px;box-shadow:0 24px 80px #0005}.operator-complete-card h2{margin:0 0 12px;font-size:19px}.operator-complete-card label{display:block;margin:10px 0;color:var(--ink)}.operator-complete-card select,.operator-complete-card textarea,.operator-complete-card input[name=title]{box-sizing:border-box;width:100%;margin-top:5px;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:8px;padding:9px}.operator-complete-card textarea{min-height:76px}.operator-complete-actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px}`;
    style.textContent+=`.operator-dialog-head{position:relative;display:flex;flex-direction:column;align-items:stretch;justify-content:center;gap:4px;min-height:0;padding:7px 14px!important;color:var(--ink);background:var(--card);border-bottom:1px solid var(--line)}.operator-dialog-head-row,.operator-dialog-head-secondary{display:flex;align-items:center;gap:8px;min-width:0;min-height:30px}.operator-dialog-head-main{display:flex;align-items:center;gap:8px;min-width:0;flex:1}.operator-dialog-title{font-size:16px;min-width:0}.operator-dialog-title-text,.operator-channel-label,.operator-agent-label,.operator-assignee-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.operator-channel-label{max-width:220px}.operator-agent-label,.operator-assignee-label{max-width:180px}.operator-primary-action{display:flex;align-items:center;gap:6px;flex-wrap:nowrap;margin-left:auto;min-width:0}.operator-primary-action button{min-height:30px;padding:5px 9px;font-size:12px;white-space:nowrap}.operator-more-actions{flex:none}.operator-status-explanation{position:absolute;z-index:6;top:calc(100% - 2px);right:44px;max-width:min(420px,calc(100vw - 56px));margin:0;padding:9px 12px;background:var(--app-warning-bg,var(--card));color:var(--app-warning-ink,#8a5a00);border:1px solid var(--line);border-radius:8px;box-shadow:0 8px 24px #0002;overflow-wrap:anywhere}.operator-status-explanation[hidden]{display:none}.operator-chat-history{flex:1;min-height:0;max-height:none;overflow:auto;overscroll-behavior:contain;padding:8px 10px}.operator-composer{flex:none;margin:8px 8px 10px;padding:8px 10px;gap:4px;background:var(--card);border:1px solid var(--line);border-radius:16px;box-shadow:0 2px 8px #0000000a}.operator-composer textarea{min-height:50px;max-height:160px;padding:7px 8px}.operator-composer-actions{display:flex;align-items:center;gap:4px;flex-wrap:nowrap}.operator-composer-actions button{min-height:34px;padding:6px 9px;border:0!important;background:transparent;color:var(--muted);box-shadow:none!important;font-size:12px}.operator-composer-actions button:hover,.operator-composer-actions button:focus-visible{background:var(--paper);color:var(--ink)}.operator-composer-actions #sendChat{display:inline-flex;align-items:center;justify-content:center;margin-left:auto;width:36px;height:36px;min-width:36px;padding:0;border-radius:50%;background:var(--brand);color:var(--on-brand,#fff);font-size:20px;font-weight:700;line-height:1}.operator-composer-actions #sendChat:disabled{opacity:.5}.operator-error:empty,#operatorAIReplyStatus:empty,#operatorSendReason:empty{display:none}#operatorEarlier,#operatorLatestIncoming{flex:none;align-self:flex-start;margin:3px 10px;padding:3px 6px;border:0;background:transparent;color:var(--brand);font-size:12px}@media(max-width:600px){.operator-dialog-head{padding:6px 10px!important}.operator-dialog-head-row,.operator-dialog-head-secondary{gap:5px}.operator-dialog-head-secondary{flex-wrap:wrap}.operator-agent-label,.operator-assignee-label{max-width:110px}.operator-primary-action{margin-left:auto;flex-wrap:wrap}.operator-composer-actions{flex-wrap:wrap}}@media(max-width:440px){.operator-dialog-title{max-width:48vw}.operator-channel-label{max-width:70px}.operator-primary-action button{font-size:11px;padding:4px 6px}.operator-composer{margin:6px;padding:6px 8px}.operator-composer-actions button{font-size:11px;padding:5px 6px}}`;document.head.appendChild(style);
    const workspaceStyle=document.createElement('style');workspaceStyle.textContent=`#operatorListScroll{display:contents}#view-dialogs{height:calc(100dvh - 104px);min-height:440px;overflow:hidden}#operatorDialogs{height:100%;min-height:0;display:flex;flex-direction:column}.operator-page-top{flex:none;align-items:center;margin:0 0 10px;min-height:42px}.operator-page-top h1{font-size:21px}.operator-page-top p{font-size:12px}.operator-page-top>div:last-child{display:flex;align-items:center;gap:8px}.operator-page-top button{padding:7px 10px;font-size:12px}.operator-workspace{display:grid;grid-template-columns:minmax(270px,25fr) minmax(0,75fr);gap:8px;flex:1;min-height:0;overflow:hidden}.operator-list-pane,.operator-conversation-pane{min-width:0;min-height:0;overflow:hidden;border:1px solid var(--line);border-radius:13px;background:var(--card);color:var(--ink)}.operator-list-pane{display:flex;flex-direction:column;padding:10px}.operator-filters{grid-template-columns:minmax(0,1fr) auto;gap:7px;margin:0 0 7px}.operator-search{grid-column:1}.operator-filters input,.operator-filters select{height:38px;padding:7px 10px;border:1px solid var(--line);border-radius:8px}#operatorDialogs #operatorSearch{height:44px;min-height:44px}.operator-filter-toggle{height:36px;padding:6px 10px}.operator-advanced{grid-column:1/-1;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}.operator-advanced label{display:grid;gap:3px;color:var(--muted);font-size:11px}.operator-advanced select{font-size:12px}.operator-bulk-preview{max-height:160px;overflow:auto;flex:none}.operator-bulk-preview[hidden]{display:none!important}.operator-list-pane>#operatorNotice{flex:none;margin:0;color:var(--danger);font-size:12px}.operator-list-pane>#operatorNotice:empty{display:none}.operator-list-pane #operatorRows{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;overscroll-behavior:contain;scrollbar-gutter:auto}.operator-row{position:relative;display:grid;grid-template-columns:34px minmax(0,1fr);align-items:center;gap:9px;width:100%;padding:9px 7px;margin:0;border:0;border-bottom:1px solid var(--line);border-radius:0;background:transparent;color:var(--ink);text-align:left;cursor:pointer}.operator-row:hover{background:var(--paper)}.operator-row[aria-selected=true],.operator-row[aria-pressed=true]{background:color-mix(in srgb,var(--brand) 10%,var(--card));box-shadow:inset 3px 0 var(--brand)}.operator-row-avatar{display:grid;place-items:center;width:32px;height:32px;border-radius:50%;background:color-mix(in srgb,var(--brand) 12%,var(--card));color:var(--brand);font-weight:700}.operator-row-body{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 9px;min-width:0}.operator-row-copy{display:grid;align-content:start;gap:2px;min-width:0}.operator-row-body>.operator-row-preview{grid-column:1/-1}.operator-row-title,.operator-row-sub,.operator-row-preview{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.operator-row-title{font-size:13px;font-weight:650}.operator-row-sub,.operator-row-preview,.operator-row-time{font-size:11px;color:var(--muted)}.operator-row-meta{display:flex;flex-direction:column;align-items:flex-end;align-self:start;gap:4px;min-width:0;max-width:100%}.operator-row-indicators{display:flex;align-items:center;justify-content:flex-end;gap:5px;flex-wrap:wrap}.operator-row-time{align-self:end;white-space:normal;text-align:right;overflow-wrap:anywhere;max-width:110px}.operator-row-status{grid-column:1/-1;justify-self:start;max-width:100%;font-size:10px;padding:2px 7px}.operator-list-pane #operatorMore{flex:none;align-self:stretch;margin-top:7px}.operator-conversation-pane{display:flex;flex-direction:column;position:relative}.operator-conversation-header{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:60px;flex:none;padding:7px 12px;border-bottom:1px solid var(--line);background:var(--card);color:var(--ink)}.operator-conversation-header .operator-dialog-head-row{flex:1;min-width:0}.operator-conversation-header .operator-dialog-head-secondary{flex:none}.operator-conversation-header .operator-dialog-title{max-width:min(34vw,390px)}.operator-conversation-header .operator-dialog-title-text{max-width:100%}.operator-conversation-header .operator-channel-label{max-width:160px}.operator-conversation-header .operator-state{font-size:10px;padding:3px 7px;white-space:nowrap}.operator-conversation-header .operator-primary-action{margin-left:0}.operator-conversation-header .operator-action-menu{max-height:min(65vh,600px);overflow:auto}.operator-conversation-header .operator-action-menu #operatorPrimaryAction{display:grid;gap:2px;padding-bottom:4px;margin-bottom:4px;border-bottom:1px solid var(--line)}.operator-conversation-header .operator-primary-action button,.operator-conversation-header .operator-action-menu button{width:100%;min-height:34px;padding:7px 9px;color:var(--ink);background:transparent;text-align:left;justify-content:flex-start;border:0}.operator-conversation-header .operator-action-menu .operator-assignment-form{display:block}.operator-conversation-header .operator-status-explanation{position:absolute;right:38px;top:calc(100% + 3px);max-width:min(390px,calc(100% - 24px))}.operator-back-to-list{display:none;flex:none;padding:5px 7px;background:transparent;color:var(--brand);font-size:18px}.operator-conversation-content{display:flex;flex:1;min-height:0;overflow:hidden}.operator-conversation-placeholder{display:grid;place-items:center;width:100%;color:var(--muted);padding:24px;text-align:center}.operator-dialog-shell{display:flex;flex:1;min-height:0;min-width:0;padding:0}.operator-dialog-body{display:flex;flex:1;min-height:0;min-width:0;overflow:hidden}.operator-accept-action{flex:none;display:flex;justify-content:center;padding:6px 10px;border-bottom:1px solid var(--line);background:var(--card)}.operator-accept-action:empty{display:none}.operator-accept-action button{width:100%;min-height:36px;padding:7px 12px}.operator-chat-main{display:flex;flex:1;min-width:0;min-height:0;flex-direction:column}.operator-chat-scrollarea{display:flex;flex:1;min-height:0;flex-direction:column;overflow:hidden}.operator-chat-history{width:100%;min-width:0}.operator-chat-main>#operatorAIReplyStatus,.operator-chat-main>#operatorSendReason{flex:none;padding:0 10px;margin:0}.operator-ai-context{flex:none;margin:0;padding:0 10px 5px;color:var(--muted);font-size:11px;overflow-wrap:anywhere}.operator-ai-context[hidden]{display:none}.operator-ai-context details{display:inline-block;margin-left:7px}.operator-ai-context summary{cursor:pointer;color:var(--brand)}.operator-ai-context ul{margin:5px 0;padding-left:20px}.operator-copilot{width:min(310px,40%);flex:none;min-width:0;height:100%;overflow:auto;margin:0;border:0;border-left:1px solid var(--line);border-radius:0;padding:10px;background:var(--paper)}.operator-copilot[hidden]{display:none!important}.operator-copilot-result{max-height:35vh}.operator-message{max-width:min(88%,720px)}.operator-conversation-pane:has(.operator-dialog-shell) .operator-conversation-empty{display:none}@media(max-width:1050px){.operator-workspace{grid-template-columns:minmax(270px,25fr) minmax(0,75fr);gap:8px}.operator-list-pane{padding:8px}.operator-conversation-header{padding:6px 8px}.operator-conversation-header .operator-agent-label,.operator-conversation-header .operator-assignee-label{max-width:110px}.operator-copilot{width:270px}}@media(max-width:900px){#view-dialogs.active{height:calc(100dvh - 168px);min-height:0}.operator-page-top{margin-bottom:6px}.operator-page-top p{display:none}.operator-workspace{grid-template-columns:minmax(0,1fr);gap:0}.operator-list-pane,.operator-conversation-pane{grid-column:1;grid-row:1;border-radius:11px}.operator-workspace[data-selected=true] .operator-list-pane{display:none}.operator-workspace:not([data-selected=true]) .operator-conversation-pane{display:none}.operator-conversation-pane{height:100%}.operator-back-to-list{display:inline-flex}.operator-conversation-header{min-height:54px}.operator-copilot{width:min(280px,40%)}.operator-row{padding:10px 8px}}@media(max-width:520px){.operator-advanced{grid-template-columns:1fr}.operator-filters{grid-template-columns:minmax(0,1fr) auto}.operator-conversation-header{min-height:58px;padding:5px}.operator-conversation-header .operator-dialog-head-row{flex-wrap:wrap}.operator-conversation-header .operator-dialog-head-main{gap:4px}.operator-conversation-header .operator-dialog-title{max-width:46vw;font-size:14px}.operator-conversation-header .operator-channel-label{max-width:70px;font-size:10px}.operator-conversation-header .operator-dialog-head-secondary{min-width:0}.operator-conversation-header .operator-agent-label,.operator-conversation-header .operator-assignee-label{max-width:76px;font-size:10px}.operator-conversation-header .operator-action-menu{position:fixed;right:10px;top:62px;max-width:calc(100vw - 20px)}.operator-dialog-body{position:relative}.operator-dialog-body:has(.operator-copilot:not([hidden])){flex-direction:column}.operator-dialog-body:has(.operator-copilot:not([hidden])) .operator-copilot{width:100%;height:auto;max-height:38%;border-left:0;border-top:1px solid var(--line)}.operator-composer{margin:6px;padding:6px}.operator-composer-actions{gap:2px}.operator-composer-actions button{padding:5px 6px;font-size:11px}.operator-message{max-width:96%}}`;
    workspaceStyle.textContent+=`@media(max-width:520px){.operator-conversation-head-copy{flex-direction:column;align-items:stretch;gap:2px}.operator-conversation-header .operator-dialog-head-main{flex:1 1 150px;min-width:150px;flex-wrap:wrap}.operator-conversation-header .operator-dialog-title{flex:0 1 auto;max-width:46vw}.operator-conversation-header .operator-client-phone{font-size:10px}}`;workspaceStyle.textContent+=`@media(max-width:600px){.operator-advanced{display:none}.operator-advanced[data-open=true]{display:grid;grid-template-columns:1fr}}.operator-list-pane [hidden]{display:none!important}.operator-conversation-content>[data-operator-dialog]{width:100%}.operator-row:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}.operator-row-preview:empty{display:none}.operator-search-label{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}.operator-conversation-head-copy{display:flex;flex:1;min-width:0;align-items:center;gap:10px}.operator-conversation-header .operator-dialog-head{display:flex;flex:1;min-width:0;flex-direction:column;gap:2px}.operator-conversation-header .operator-dialog-head-row{width:100%;min-height:25px;gap:7px}.operator-conversation-header .operator-dialog-head-main{gap:6px}.operator-conversation-header .operator-client-phone{flex:none;color:var(--muted);font-size:12px;white-space:nowrap}.operator-conversation-header .operator-dialog-head-secondary{min-width:0;gap:7px}.operator-conversation-header .operator-more-actions{flex:none}.operator-conversation-header .operator-more-actions summary{display:grid;place-items:center;width:30px;height:30px;padding:0;border-radius:7px;font-size:20px}.operator-conversation-header .operator-action-menu{display:none;position:absolute;right:0;top:calc(100% + 4px);z-index:10;min-width:220px;padding:7px;border:1px solid var(--line);border-radius:10px;background:var(--card);box-shadow:0 8px 24px #0003}.operator-conversation-header .operator-more-actions[open] .operator-action-menu{display:grid}.operator-conversation-header .operator-action-menu #operatorMenuExtra{display:grid}.operator-conversation-header .operator-primary-action{display:grid;min-width:0}.operator-conversation-header .operator-primary-action button{white-space:normal}.operator-conversation-header .operator-assignment-form{padding:8px}.operator-dialog-body #operatorChatError:not(:empty){flex:none;padding:5px 10px}.operator-chat-main{overflow:hidden}.operator-chat-scrollarea>#operatorEarlier{flex:none}.operator-chat-history{overflow-y:auto;overscroll-behavior:contain;scrollbar-gutter:stable}`;
    workspaceStyle.textContent+=`.operator-lifecycle-badge{align-self:center;flex:none;display:inline-flex;align-items:center;white-space:nowrap;border-radius:999px;padding:3px 8px;font-size:11px;font-weight:600;line-height:1.25;background:var(--panel);color:var(--text);border:1px solid var(--border)}.operator-lifecycle-badge[data-lifecycle-state="waiting"]{background:#be123c;color:#fff;border-color:transparent}.operator-lifecycle-badge[data-lifecycle-state="accepted"]{background:#1d4ed8;color:#fff;border-color:transparent}.operator-lifecycle-badge[data-lifecycle-state="closed"]{color:var(--muted)}.operator-unread-count{align-self:center;flex:none;min-width:22px;height:22px;padding:0 6px;display:inline-flex;align-items:center;justify-content:center;border-radius:999px;background:#b91c1c;color:#fff;font-size:11px;font-weight:700;line-height:1;font-variant-numeric:tabular-nums}.operator-tools-menu #operatorSoundStatus{display:block;max-width:240px;padding:4px 8px;color:var(--muted);font-size:12px}.operator-tools-menu[open] #operatorSoundStatus:empty{display:none}`;
    workspaceStyle.textContent+=`
      #operatorInboxModes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));flex:none;gap:4px;margin:0 0 8px}
      #operatorInboxModes button[data-inbox-tab]{min-width:0;min-height:44px;padding:4px 6px;line-height:1.15;font-size:13px;overflow-wrap:anywhere;border:0;border-bottom:2px solid transparent;border-radius:0;background:transparent;color:var(--muted);box-shadow:none}
      #operatorInboxModes button[data-inbox-tab][aria-pressed=true]{background:transparent;color:var(--brand);border-bottom-color:currentColor;font-weight:700}
      #operatorWorkspace #operatorInboxModes{display:flex;flex-wrap:nowrap;overflow-x:auto;overflow-y:hidden;scrollbar-width:none;overscroll-behavior-x:contain}
      #operatorWorkspace #operatorInboxModes::-webkit-scrollbar{display:none}
      #operatorWorkspace #operatorInboxModes>button{flex:0 0 auto;white-space:nowrap}
      #operatorWorkspace #operatorInboxModes>button[hidden]{display:none!important}
      .operator-comment-unread{display:inline-grid;place-items:center;min-width:18px;min-height:18px;padding-inline:3px;margin-inline-start:5px;border-radius:999px;background:#b42318;color:white;font-size:11px;font-weight:650;font-variant-numeric:tabular-nums}
      #operatorWorkspace[data-inbox-mode=comments] .operator-list-pane>:not(.operator-filters):not(#operatorInboxModes):not(#operatorCommentPublications),
      #operatorWorkspace[data-inbox-mode=comments] #operatorConversationPane>:not(#operatorPublicationConversation){display:none!important}
      #operatorCommentPublications{overflow:auto;min-height:0;min-width:0;width:100%;box-sizing:border-box;flex:1}
      #operatorRows .operator-row > .new-company-badge{grid-column:1/-1;justify-self:stretch;display:block;width:100%;min-width:0;max-width:100%;margin-inline:0;box-sizing:border-box;white-space:normal;overflow-wrap:anywhere;text-align:start}
      #operatorCommentPublications button.operator-row{display:block;width:100%;box-sizing:border-box;text-align:start;margin:0;white-space:normal;overflow-wrap:anywhere}
      #operatorCommentPublications button[data-comment-platform][hidden]{display:none}
      #operatorCommentPublications .operator-publication-name{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;font-size:14px;font-weight:600}
      #operatorCommentPublications .operator-publication-platform{display:inline-block;margin:2px 0;font-size:11px;color:var(--muted);font-weight:600}
      #operatorCommentPublications button[data-comment-selected=true]{background:color-mix(in srgb,var(--brand) 10%,var(--card));box-shadow:inset 3px 0 var(--brand)}
      #operatorCommentPublications .operator-publication-date{display:block;font-size:11px;color:var(--muted)}
      #operatorPublicationConversation:not([hidden]),.operator-publication-provider:not([hidden]),.operator-publication-pane:not([hidden]){display:flex;flex-direction:column;flex:1;min-height:0;min-width:0;overflow:hidden}
      .operator-publication-head{display:flex;flex:none;align-items:flex-start;gap:8px;padding:8px 12px;border-bottom:1px solid var(--line);min-width:0}
      .operator-publication-head h3{flex:1;margin:0;font-size:15px;min-width:0;overflow-wrap:anywhere}
      .operator-publication-pane>.operator-chat-history{box-sizing:border-box;flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;background:var(--paper);padding:12px}
      .operator-publication-pane .operator-comment-entry{margin-block-end:12px}
      .operator-publication-pane .operator-comment-bubble{max-width:min(100%,660px);border:1px solid var(--line);border-radius:4px 14px 14px 14px;background:var(--card)}
      .operator-publication-pane .operator-comment-bubble p{font-size:14px;line-height:1.5}
      .operator-publication-pane .operator-comment-bubble strong{font-size:12px;font-weight:600;color:var(--brand)}
      .operator-publication-pane .operator-comment-bubble time,.operator-publication-pane .operator-comment-meta{display:inline-block;margin-inline-end:8px}
      .operator-publication-pane .operator-comment-entry[data-comment-own=true]>.operator-comment-content{text-align:end}
      .operator-publication-pane .operator-comment-entry[data-comment-own=true]>.operator-row-avatar{order:1}
      .operator-publication-pane .operator-comment-entry[data-comment-own=true]>.operator-comment-content>.operator-comment-bubble{text-align:start;border-radius:14px 4px 14px 14px;background:color-mix(in srgb,var(--brand) 12%,var(--card))}
      .operator-publication-pane .operator-comment-entry[data-comment-own=true]>.operator-comment-content>.operator-comment-actions{justify-content:end}
      .operator-publication-pane .operator-comment-replies{text-align:start}
      .operator-publication-pane:not([data-publication-selected])>.operator-comment-idle,.operator-publication-footer:not(:empty)+.operator-comment-idle{display:none}
      .operator-comment-idle{flex:none;padding:8px 12px;border-top:1px solid var(--line);background:var(--card)}
      .operator-comment-idle textarea{resize:none;color:var(--muted)}
      .operator-comment-idle button:disabled{opacity:.55}
      .operator-comment-entry{display:flex;align-items:flex-start;gap:8px;margin:0 0 14px;min-width:0}
      .operator-comment-entry>.operator-row-avatar{flex:none}
      .operator-comment-content{min-width:0;flex:1}
      .operator-comment-bubble{display:inline-block;max-width:min(100%,660px);box-sizing:border-box;padding:8px 12px;border-radius:4px 14px 14px 14px;background:var(--card);color:var(--ink);overflow-wrap:anywhere}
      .operator-comment-bubble[data-quick-reply]{cursor:pointer}
      .operator-comment-bubble[data-quick-reply]:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
      .operator-comment-bubble p{margin:3px 0;white-space:pre-wrap}
      .operator-comment-bubble :is(strong,time){display:block}
      .operator-comment-bubble time,.operator-comment-meta{font-size:11px;color:var(--muted)}
      .operator-comment-actions{display:flex;gap:4px;flex-wrap:wrap;align-items:center;margin-top:3px}
      .operator-comment-actions button{padding:3px 6px;min-height:26px;font-size:11px}
      .operator-comment-replies{margin:8px 0 0 8px;padding-left:8px;border-left:1px solid var(--line);min-width:0}
      .operator-comment-replies .operator-comment-replies{margin-left:0;padding-left:4px}
      .operator-publication-footer:empty,.operator-comment-note:empty{display:none}
      .operator-publication-footer{flex:none;border-top:1px solid var(--line);background:var(--card)}
      .operator-comment-composer textarea{box-sizing:border-box;width:100%;min-height:38px;max-height:100px;resize:vertical;border:0;background:transparent;color:var(--ink)}
      .operator-comment-field,.operator-social-direct-field{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:end;gap:6px;border:1px solid var(--line);border-radius:17px;padding:4px 6px;background:var(--card);min-width:0}
      .operator-comment-field:focus-within,.operator-social-direct-field:focus-within{border-color:var(--brand)}
      #operatorDialogs :is(.operator-comment-field,.operator-social-direct-field) textarea{min-width:0;box-shadow:none;border:0;background:transparent;margin:0}
      #operatorDialogs :is(.operator-comment-field,.operator-social-direct-field) button[type=submit]{width:36px;height:36px;min-width:36px;padding:0;display:grid;place-items:center;border-radius:50%;background:var(--brand);color:var(--on-brand,#fff)}
      .operator-comment-field button[type=submit] svg,.operator-social-direct-field button[type=submit] svg{width:19px;height:19px}
      .operator-social-direct-field .operator-composer-actions{display:flex;align-items:center;gap:4px;margin:0}
      .operator-comment-context{display:flex;justify-content:space-between;gap:8px;align-items:center}
      .operator-comment-quote{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:var(--muted)}
      .operator-comment-quote-parent{min-width:0;padding-inline-start:7px;border-inline-start:2px solid var(--brand)}
      .operator-publication-head{position:relative;z-index:2}
      .operator-publication-caption-control{display:block;min-width:0}
      #operatorDialogs .operator-publication-caption-trigger{display:block;box-sizing:border-box;width:100%;min-width:0;min-height:34px;margin:0;padding:2px 0;border:0;background:transparent;box-shadow:none;color:var(--ink);text-align:start;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
      #operatorDialogs .operator-publication-caption-trigger:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
      .operator-publication-caption-preview{display:none;position:absolute;inset-inline:8px;top:calc(100% - 8px);max-width:660px;max-height:45dvh;box-sizing:border-box;overflow:auto;overscroll-behavior:contain;padding:12px;border:1px solid var(--line);border-radius:12px;background:var(--card);color:var(--ink);white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.45}
      .operator-publication-caption-trigger[aria-expanded=true]+.operator-publication-caption-preview{display:block}
      @media(hover:hover){
        .operator-publication-caption-control:not([data-caption-dismissed]):hover>.operator-publication-caption-preview{display:block}
      }
      .operator-publication-caption-preview a{color:var(--brand);text-decoration:underline;text-underline-offset:2px}
      .operator-comment-actions-popup{display:inline-block;position:relative}
      .operator-comment-actions-popup[open]+.operator-comment-reply-inline>button,.operator-comment-actions:has(.operator-comment-reply-inline>button[hidden])>.operator-comment-actions-popup{display:none}
      .operator-comment-reply-unavailable,.operator-comment-open-original{align-self:center;font-size:11px}
      .operator-comment-reply-unavailable{color:var(--muted)}
      .operator-comment-actions-popup>summary{min-width:26px;cursor:pointer;padding:3px 6px}
      .operator-comment-composer .operator-comment-send{border-radius:20px;background:var(--brand);color:var(--on-brand,#fff)}
      .operator-comment-composer .operator-comment-send:disabled{opacity:.55}
      .operator-comment-target,.operator-comment-note{display:block;color:var(--muted);font-size:12px;overflow-wrap:anywhere}
      #operatorPublicationConversation [data-publications-back]{display:none}
      #operatorPublicationConversation [hidden]{display:none!important}
      @media(max-width:900px){
        #operatorWorkspace[data-inbox-mode=comments]:not([data-publication-open=true]) .operator-list-pane{display:flex!important}
        #operatorWorkspace[data-inbox-mode=comments]:not([data-publication-open=true]) #operatorConversationPane{display:none!important}
        #operatorWorkspace[data-inbox-mode=comments][data-publication-open=true] .operator-list-pane{display:none!important}
        #operatorWorkspace[data-inbox-mode=comments][data-publication-open=true] #operatorConversationPane{display:flex!important}
        #operatorPublicationConversation [data-publications-back]{display:inline-flex;align-self:flex-start;margin:4px 8px}
        .operator-comment-composer textarea{font-size:16px}
      }`;
    document.head.appendChild(workspaceStyle);
    style.textContent+=`.operator-group-composer-source:not([hidden]){display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;margin:0 2px 4px}.operator-group-composer-source label,.operator-group-composer-source select{max-width:100%;min-width:0}.operator-group-composer-source [data-group-reply-source]{display:flex;align-items:center;gap:8px;flex:1 0 100%}.operator-group-composer-source button{padding:5px 9px;font-size:12px}`;
    const rowStatusStyle=document.createElement('style');rowStatusStyle.textContent='#operatorRows .operator-row :is(.operator-row-status,.operator-row-company){font-weight:400}.operator-row-company,.operator-row-source{display:block;min-width:0;width:fit-content;max-width:100%;box-sizing:border-box;padding:2px 7px;font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.operator-row-context{grid-column:1/-1;display:flex;align-items:center;gap:8px;min-width:0}.operator-row-source{margin-inline-start:auto;padding-inline-end:0;text-align:end;color:var(--brand);font-weight:400}.operator-row-sub:empty,.operator-row-indicators:empty{display:none}.operator-row-context-with-preview .operator-row-preview{flex:1 1 0;min-width:0}.operator-row-context-with-preview .operator-row-source{max-width:55%}.operator-needs-employee{grid-column:1/-1;display:block;width:fit-content;max-width:100%;padding:2px 6px;border-radius:6px;color:var(--text);background:color-mix(in srgb,#eab308 22%,var(--card));font-size:11px;line-height:1.35;white-space:normal}';document.head.append(rowStatusStyle);
    const mobileStyle=document.createElement('style');mobileStyle.textContent=`@media(max-width:900px){#view-dialogs.active{height:calc(var(--operator-visual-height,100dvh) - 104px);min-height:0;padding-bottom:env(safe-area-inset-bottom)}#operatorDialogs[data-conversation-open=true]>.operator-page-top{display:none}.operator-list-pane,.operator-conversation-pane,.operator-conversation-content,.operator-dialog-body,.operator-chat-main{min-height:0}.operator-list-pane #operatorRows,.operator-chat-history{-webkit-overflow-scrolling:touch;overscroll-behavior:contain}.operator-chat-scrollarea{flex:1 1 0;min-height:0}.operator-chat-history{flex:1 1 0;min-height:0;max-height:none;overflow-y:auto}.operator-chat-scrollarea>#operatorEarlier,.operator-chat-scrollarea>#operatorNewMessages{flex:none}.operator-row{min-height:66px}.operator-filters input,.operator-filters select,.operator-composer textarea,.operator-copilot textarea{font-size:16px}.operator-composer{margin-bottom:max(6px,env(safe-area-inset-bottom));}.operator-dialog-body{position:relative}.operator-copilot-backdrop{display:none}.operator-dialog-body[data-copilot-open=true] .operator-copilot-backdrop{display:block;position:absolute;inset:0;z-index:20;border:0;padding:0;background:#071d1688}.operator-copilot-backdrop[hidden]{display:none!important}.operator-dialog-body .operator-copilot{position:absolute;left:8px;right:8px;bottom:calc(var(--operator-composer-height,76px) + env(safe-area-inset-bottom) + 10px);z-index:21;width:auto;height:auto;max-height:min(68%,520px);overflow:auto;margin:0;border:1px solid var(--line);border-radius:16px;background:var(--card);box-shadow:0 16px 42px #0004;padding:12px}.operator-copilot-header{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:36px;padding-bottom:8px;border-bottom:1px solid var(--line);margin-bottom:8px}.operator-copilot-header strong{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.operator-copilot-header button{flex:none;min-width:36px;min-height:36px;font-size:20px}.operator-copilot textarea{width:100%;max-width:100%;min-height:76px;max-height:20dvh;box-sizing:border-box}.operator-copilot-result{max-height:22dvh;overflow:auto}.operator-composer textarea{scroll-margin-bottom:8px}#operatorCopilotBackdrop{touch-action:manipulation}}@media(max-width:440px){.operator-dialog-body .operator-copilot{left:6px;right:6px;padding:10px}.operator-composer-actions button{min-height:40px;touch-action:manipulation}.operator-row{padding:11px 8px}}@media(orientation:landscape) and (max-width:900px){#view-dialogs.active{height:calc(var(--operator-visual-height,100dvh) - 104px)}.operator-dialog-body .operator-copilot{max-height:min(62%,340px)}.operator-composer{margin:3px 4px 4px;padding:4px 6px}#chatText{min-height:34px!important;max-height:64px}.operator-composer-actions button{min-height:32px;padding:4px 7px}#chatSendReview{max-height:48px;overflow:auto;flex:none;margin:4px 4px 0!important;padding:4px 6px!important}#chatSendReview>button{min-height:32px;padding:4px 8px;font-size:11px}}`;
    mobileStyle.textContent+=` .operator-menu-agent{display:none}.operator-composer #chatText,.operator-composer #chatText:focus,.operator-composer #chatText:focus-visible{border:0!important;box-shadow:none!important;outline:none!important}.operator-composer:focus-within{border-color:var(--line)!important;box-shadow:none!important}.operator-composer:has(#chatText:focus-visible){outline:none!important;outline-offset:0!important}.operator-composer #chatText{scrollbar-width:none}.operator-composer #chatText::-webkit-scrollbar{width:0;height:0}.operator-composer #chatText:focus{scrollbar-width:thin}.operator-composer #chatText:focus::-webkit-scrollbar{width:6px;height:6px}@media(max-width:900px){body[data-app-ui=kwid]:has(#view-dialogs.active) main{padding-top:64px!important}#view-dialogs.active{height:calc(var(--operator-visual-height,100dvh) - 64px)}#view-dialogs.active .operator-list-pane{border-radius:0;padding:4px 6px}.operator-filters input,.operator-filter-toggle,.operator-tools-menu summary{min-height:44px}.operator-filter-toggle,.operator-tools-menu summary{min-width:44px}.operator-conversation-header{position:relative;padding-right:50px}.operator-conversation-header .operator-dialog-head-secondary{position:absolute;right:4px;top:4px}.operator-conversation-header .operator-dialog-head-secondary>.operator-agent-label{display:none}.operator-conversation-header .operator-dialog-head-secondary>.operator-assignee-label{display:none}.operator-conversation-header .operator-more-actions summary{width:44px;height:44px}.operator-conversation-header .operator-action-menu{position:absolute;top:calc(100% + 4px);right:0;max-width:calc(100vw - 16px)}.operator-menu-agent{display:grid;gap:3px;padding:8px 9px;border-bottom:1px solid var(--line);overflow-wrap:anywhere}.operator-menu-agent small{color:var(--muted)}}`;
    mobileStyle.textContent+=`.operator-status-compact{display:none}@media(max-width:900px){.operator-conversation-header .operator-dialog-head-row{display:block}.operator-conversation-header .operator-dialog-head-main{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 5px;min-width:0}.operator-conversation-header .operator-dialog-title{grid-column:1/-1;max-width:calc(100% - 100px);min-height:34px}.operator-conversation-header .operator-client-phone{min-width:0;overflow:hidden;text-overflow:ellipsis}.operator-conversation-header .operator-channel-label{min-width:0}.operator-conversation-header .operator-agent-label{max-width:90px;font-size:10px}.operator-conversation-header #operatorCreateTicketHost button{min-height:30px;padding:4px 7px;font-size:11px}.operator-conversation-header .operator-dialog-head-secondary{min-height:0}}`;
    mobileStyle.textContent+=`@media(max-width:900px){body:has(#view-dialogs.active #operatorDialogs[data-conversation-open=true]) .app-topbar{display:none}#view-dialogs.active:has(#operatorDialogs[data-conversation-open=true]){position:fixed;z-index:36;top:var(--operator-visual-top,0px);left:0;width:100%;height:var(--operator-visual-height,100dvh);min-height:0;max-height:none;box-sizing:border-box;margin:0;padding:env(safe-area-inset-top) 0 0;overflow:hidden;background:var(--card)}#view-dialogs.active:has(#operatorDialogs[data-conversation-open=true]) .operator-workspace{width:100%;max-width:none;grid-template-columns:minmax(0,1fr);gap:0}#view-dialogs.active:has(#operatorDialogs[data-conversation-open=true]) .operator-conversation-pane{width:100%;max-width:none;min-width:0;border:0;border-radius:0;box-sizing:border-box}#view-dialogs.active:has(#operatorDialogs[data-conversation-open=true]) .operator-workspace[data-selected=true] .operator-conversation-pane{animation:operator-chat-enter 170ms ease-out both}#view-dialogs.active:has(#operatorDialogs[data-conversation-open=true]) .operator-composer{margin-bottom:max(6px,env(safe-area-inset-bottom))}}@keyframes operator-chat-enter{from{opacity:0;transform:translateX(12px)}to{opacity:1;transform:translateX(0)}}@media(prefers-reduced-motion:reduce){#view-dialogs.active .operator-workspace[data-selected=true] .operator-conversation-pane{animation:none!important}}@media(max-width:900px){body[data-app-ui=kwid] .operator-composer #chatText{background:transparent!important;border:0!important;box-shadow:none!important;outline:none!important;min-height:38px;padding:5px 7px!important}body[data-app-ui=kwid] .operator-composer-actions button{min-height:44px!important}body[data-app-ui=kwid] .operator-composer-actions #sendChat{width:44px;height:44px;min-width:44px}}@media(max-width:600px){.operator-filters{grid-template-columns:minmax(0,1fr) 44px;align-items:center}.operator-search{grid-column:1}.operator-filter-toggle{display:grid;place-items:center;width:44px;min-width:44px;height:44px;min-height:44px;padding:0}.operator-advanced{grid-column:1/-1}}.operator-dialog-loading{display:flex;flex-direction:column;justify-content:flex-end;gap:12px;padding:18px;box-sizing:border-box}.operator-dialog-skeleton-line{display:block;width:min(78%,420px);height:42px;border-radius:12px;background:color-mix(in srgb,var(--muted) 12%,var(--card))}.operator-dialog-skeleton-line:nth-child(even){align-self:flex-end;width:min(64%,350px)}.operator-dialog-skeleton-label{padding:6px;color:var(--muted);font-size:12px}`;
    mobileStyle.textContent+=`.operator-create-ticket-compact{display:inline-flex;align-items:center;justify-content:center;gap:4px;min-height:32px;padding:4px 8px;white-space:nowrap}.operator-create-ticket-compact>span:first-child{font-size:18px;font-weight:700;line-height:1}`;
    mobileStyle.textContent+=`@media(max-width:900px){body:has(#view-dialogs.active #operatorDialogs:not([data-conversation-open=true])) main{padding-left:0!important;padding-right:0!important}body:has(#view-dialogs.active #operatorDialogs:not([data-conversation-open=true])) .operator-list-pane{padding-left:max(6px,env(safe-area-inset-left));padding-right:max(6px,env(safe-area-inset-right))}}`;
    // Keep the mobile conversation header to one toolbar row; details stay in the existing menu/card.
    mobileStyle.textContent+=`@media(max-width:900px){#operatorConversationHeader{padding:4px;gap:2px;min-height:56px}#operatorConversationHeader .operator-back-to-list{width:32px;min-width:32px;min-height:44px;justify-content:center;padding:0}#operatorConversationHeader .operator-conversation-head-copy{flex-direction:row;align-items:center;gap:4px}#operatorConversationHeader .operator-dialog-head-row{width:auto;flex:1;min-width:0}.operator-conversation-header .operator-dialog-head-main{min-width:0;gap:0 4px}#operatorConversationHeader .operator-dialog-title{max-width:100%;min-width:0;min-height:0;font-size:14px;line-height:20px}#operatorConversationHeader .operator-dialog-title-text{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#operatorConversationHeader #operatorClientCardOpen{width:44px;min-width:44px;height:44px;min-height:44px;margin:0 4px 0 0}#operatorConversationHeader .operator-conversation-header .operator-header-avatar{width:30px;height:30px}.operator-conversation-header .operator-client-phone,#operatorConversationHeader .operator-channel-label{font-size:10px;line-height:12px;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#operatorConversationHeader .operator-dialog-head-secondary{position:static;display:flex;flex:none;align-items:center;gap:2px;min-height:44px}#operatorConversationHeader #operatorCreateTicketHost button{width:auto;min-width:44px;height:44px;min-height:44px;padding:0 5px}#operatorConversationHeader .operator-more-actions{position:relative}#operatorConversationHeader .operator-action-menu{max-width:calc(100vw - 16px)}}`;
    document.head.appendChild(mobileStyle);
    const compactCompanyCloseStyle=document.createElement('style');compactCompanyCloseStyle.textContent=`
    `;document.head.append(compactCompanyCloseStyle);
    const missedCallPreviewStyle=document.createElement('style');missedCallPreviewStyle.textContent='.operator-row-preview-missed-pending{color:var(--danger,#b42318)!important;font-weight:600}';document.head.append(missedCallPreviewStyle);
    bindFilterPopover();
    $('operatorInboxModes').addEventListener('keydown',event=>{
      if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;
      const tabs=[...event.currentTarget.querySelectorAll('button:not([hidden]):not(:disabled)')];
      const index=tabs.indexOf(event.target);if(index<0)return;
      const step=event.key==='ArrowLeft'?-1:1;
      const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:(index+step+tabs.length)%tabs.length;
      event.preventDefault();
      tabs[next].focus();
    });
    try{listScrollTop=Number(sessionStorage.getItem(`tenant.operator.list-scroll.${member?.tenant_id||''}.${member?.telegram_id||''}`))||0;}catch{listScrollTop=0;}
    [$('operatorRows'),$('operatorListScroll')].forEach(node=>node.addEventListener('scroll',()=>{listScrollTop=operatorListScroller().scrollTop;try{sessionStorage.setItem(`tenant.operator.list-scroll.${member?.tenant_id||''}.${member?.telegram_id||''}`,String(listScrollTop));}catch{}}));
    $('operatorConversationPane').dataset.selected='false';
    $('operatorConversationHeader').addEventListener('click',event=>{if(event.target.closest('[data-operator-back]'))closeDialog();});
    $('operatorMore').onclick=()=>refresh(true);
    const rowsNode=$('operatorRows');rowsNode.addEventListener('touchstart',event=>{pullStartY=operatorListScroller().scrollTop===0?(event.touches[0]?.clientY??null):null;},{passive:true});rowsNode.addEventListener('touchend',async event=>{const startY=pullStartY,endY=event.changedTouches[0]?.clientY??0;pullStartY=null;if(startY===null||endY-startY<72||operatorListScroller().scrollTop!==0||pullRefreshBusy||autoRefreshBusy)return;pullRefreshBusy=true;rowsNode.dataset.refreshing='true';rowsNode.setAttribute('aria-busy','true');const status=$('operatorPullStatus');if(status){status.textContent=pullRefreshLabel();status.hidden=false;}try{await refresh();}finally{pullRefreshBusy=false;delete rowsNode.dataset.refreshing;rowsNode.removeAttribute('aria-busy');if(status)status.hidden=true;}},{passive:true});
    syncDuplicateButton();
    const dupeStyle=document.createElement('style');
    dupeStyle.textContent=`#operatorDuplicateSearch [data-dupe-display]{display:grid;gap:6px;margin:8px 0}#operatorDuplicateSearch [data-dupe-display]>label{display:grid;gap:4px}#operatorDuplicateSearch [data-dupe-display] select{min-width:0;max-width:100%;margin:0}#operatorDuplicateSearch{width:min(470px,calc(100% - 24px));max-height:85dvh;overflow:auto;box-sizing:border-box;border:1px solid var(--line);border-radius:12px;padding:14px;background:var(--card);color:var(--ink)}#operatorDuplicateSearch::backdrop{background:#071d1677}#operatorDuplicateSearch header,#operatorDuplicateSearch form,.operator-dupe-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}#operatorDuplicateSearch header{justify-content:space-between}#operatorDuplicateSearch h2{font-size:18px;margin:0}#operatorDuplicateSearch form{margin:12px 0 8px}#operatorDuplicateSearch [data-dupe-phone-form] input{flex:1;min-width:135px}#operatorDuplicateSearch .operator-dupe-pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}#operatorDuplicateSearch .operator-dupe-pair>*{min-width:0;overflow-wrap:anywhere}#operatorDuplicateSearch .operator-dupe-row input[type=checkbox]{width:auto}#operatorDuplicateSearch [data-dupe-results]{display:grid;gap:7px}#operatorDuplicateSearch .operator-dupe-row{display:grid;gap:4px;padding:6px;border:1px solid var(--line);border-radius:8px}#operatorDuplicateSearch .operator-dupe-open{display:grid;gap:2px;text-align:start;overflow-wrap:anywhere}#operatorDuplicateSearch .operator-dupe-open span{color:var(--muted);font-size:12px}#operatorDuplicateSearch label select{display:block;max-width:100%}#operatorDuplicateSearch [hidden],#operatorFindDuplicates[hidden]{display:none!important}#operatorHistoryMerge{width:min(360px,calc(100% - 24px));box-sizing:border-box;border:1px solid var(--line);border-radius:12px;padding:14px;background:var(--card);color:var(--ink)}#operatorHistoryMerge::backdrop{background:#071d1677}#operatorHistoryMerge header{display:flex;align-items:center;justify-content:space-between;gap:8px}#operatorHistoryMerge h2{font-size:17px;margin:0}#operatorHistoryMerge p{margin:10px 0 6px;font-variant-numeric:tabular-nums}#operatorHistoryMerge progress{display:block;width:100%;height:5px;margin-bottom:10px;accent-color:var(--brand)}#operatorHistoryMerge [hidden]{display:none!important}`;
    document.head.append(dupeStyle);
    document.addEventListener('tenant-employee-status-changed',()=>{if($('view-dialogs')?.classList.contains('active'))void refresh(false,false,{suppressRead:true});});
    // This is an explicit browser permission only; Web Push enrollment remains in profile settings.
    updateBrowserNoticeButton();
    const unlockFromPage=event=>{if(event.target?.closest?.('#operatorSoundToggle'))return;void unlockMessageSound();};window.addEventListener('pointerdown',unlockFromPage,{once:true,passive:true});window.addEventListener('keydown',unlockFromPage,{once:true});loadSoundPreference();
    filterIds.forEach(id=>$(id).onchange=()=>{
      if(id==='operatorLifecycle'){
        const wasOverview=ownerOverviewWasActive;
        rememberOwnerOverviewMode();
        if(wasOverview&&!ownerOverviewWasActive&&(currentDialog?.owner_overview_read_only||pendingDialogRoute))closeDialog();
      }
      if(!colleagueId())saveFilterPreferences();else updateFilterIndicator();if(id==='operatorChannel')renderSourceBar();refresh();
    });
    $('operatorSourceFilter').addEventListener('change',selectDialogueSource);
    // Search autofill hints and idle protection are shared across the app.
    window.tenantSearchInputs?.protect($('operatorSearch'));
    const searchInput=$('operatorSearch'),searchClear=$('operatorSearchClear');let searchRefreshTimer=null;const writeSearchValue=value=>{if(window.tenantSearchInputs?.write)window.tenantSearchInputs.write(searchInput,value);else searchInput.value=value;};const scheduleSearchRefresh=(immediate=false)=>{searchClear.hidden=!searchInput.value;clearTimeout(searchRefreshTimer);searchRefreshTimer=null;if(inboxMode==='comments'){filterCommentPublications();return;}paintUnreadTabCount();if(immediate){void refresh();return;}searchRefreshTimer=setTimeout(()=>{searchRefreshTimer=null;void refresh();},250);};searchInput.addEventListener('input',()=>scheduleSearchRefresh());searchInput.addEventListener('search',()=>{if(!searchInput.value)writeSearchValue('');scheduleSearchRefresh(true);});searchClear.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();clearTimeout(searchRefreshTimer);searchRefreshTimer=null;writeSearchValue('');setSearchLoading(false);scheduleSearchRefresh(true);searchInput.focus({preventScroll:true});});
    setOptions('operatorChannel',[],'allChannels');setOptions('operatorAgent',[],'allAgents');setStates();setQueueModes();
    renderSourceBar();
  }
  function setStates(){const select=$('operatorState'),value=select.value;select.innerHTML='<option value="">'+t('allStates')+'</option>'+['automatic','review','manual','needs_assignment','attention','no_agent'].map(key=>`<option value="${key}">${t(key==='automatic'?'filterAiAutomatic':key==='review'?'filterAiReview':key==='manual'?'filterAiManual':key==='needs_assignment'?'filterNeedsAssignment':key==='attention'?'filterNeedsReview':'filterNoAgent')}</option>`).join('');select.value=[...select.options].some(option=>option.value===value)?value:'';}
  const bulkText=key=>({preview:{ru:'Предпросмотр массового назначения',az:'Kütləvi təyinatın önizləməsi',en:'Preview bulk assignment'},title:{ru:'Проверка назначений',az:'Təyinatların yoxlanması',en:'Assignment review'},confirm:{ru:'Назначить подходящих агентов',az:'Uyğun agentləri təyin et',en:'Assign eligible agents'},summary:{ru:'Диалогов: {total}; уже назначено: {assigned}; один кандидат: {one}; несколько: {multiple}; нет кандидатов: {none}; группы: {groups}; подходят: {groupEligible}; handoff: {handoff}.',az:'Dialoqlar: {total}; artıq təyin edilib: {assigned}; bir namizəd: {one}; bir neçə: {multiple}; namizəd yoxdur: {none}; qruplar: {groups}; uyğun qruplar: {groupEligible}; handoff: {handoff}.',en:'Dialogues: {total}; already assigned: {assigned}; one candidate: {one}; multiple: {multiple}; none: {none}; groups: {groups}; eligible groups: {groupEligible}; handoffs: {handoff}.'},confirmPrompt:{ru:'Назначить единственного подходящего агента во всех показанных подходящих диалогах и группах? Автоответы останутся выключенными; существующие handoff и состояния сохраняются.',az:'Göstərilən uyğun dialoq və qruplarda yeganə uyğun agent təyin edilsin? Avtomatik cavablar söndürülmüş qalacaq; mövcud handoff və vəziyyətlər saxlanılır.',en:'Assign the only eligible agent to every shown eligible dialogue and group? Automatic replies remain off; existing handoffs and states are preserved.'},done:{ru:'Назначение завершено: {assigned}; пропущено из-за изменений или ошибок: {skipped}.',az:'Təyinat tamamlandı: {assigned}; dəyişiklik və ya xətalara görə buraxıldı: {skipped}.',en:'Assignment complete: {assigned}; skipped due to changes or errors: {skipped}.'}}[key]?.[i18n.language]||'');
  function bulkCopy(key,params={}){let value=bulkText(key);for(const [name,text]of Object.entries(params))value=value.replaceAll('{'+name+'}',String(text));return value;}
  const bulkField=(key)=>({ru:{channel:'Номер WhatsApp / канал',chooseChannel:'Выберите канал',agent:'AI-агент',chooseAgent:'Выберите агента',review:'Проверить подходящие диалоги',missing:'Выберите канал и агента.',noChannels:'Нет активных привязанных WhatsApp-каналов.',warning:'Назначение не включает автоматические ответы. Существующие назначения и handoff не меняются.'},az:{channel:'WhatsApp nömrəsi / kanal',chooseChannel:'Kanal seçin',agent:'AI agent',chooseAgent:'Agent seçin',review:'Uyğun dialoqları yoxla',missing:'Kanal və agent seçin.',noChannels:'Aktiv qoşulmuş WhatsApp kanalı yoxdur.',warning:'Təyinat avtomatik cavabları aktivləşdirmir. Mövcud təyinatlar və handoff dəyişmir.'},en:{channel:'WhatsApp number / channel',chooseChannel:'Choose a channel',agent:'AI agent',chooseAgent:'Choose an agent',review:'Review eligible dialogues',missing:'Select a channel and agent.',noChannels:'No active linked WhatsApp channels.',warning:'Assignment does not enable automatic replies. Existing assignments and handoffs remain unchanged.'}}[i18n.language]||{})[key]||key;
  const bulkResultLine=(channel,agent,total,eligible,assigned,multiple,groups,groupEligible)=>({ru:`Канал: ${channel} · Агент: ${agent} · Диалогов: ${total} · Подходят: ${eligible} · Уже назначены: ${assigned} · Несколько кандидатов: ${multiple} · Группы: ${groups} · Подходят: ${groupEligible}`,az:`Kanal: ${channel} · Agent: ${agent} · Dialoqlar: ${total} · Uyğundur: ${eligible} · Artıq təyin olunub: ${assigned} · Bir neçə namizəd: ${multiple} · Qruplar: ${groups} · Uyğun qruplar: ${groupEligible}`,en:`Channel: ${channel} · Agent: ${agent} · Dialogues: ${total} · Eligible: ${eligible} · Already assigned: ${assigned} · Multiple candidates: ${multiple} · Groups: ${groups} · Eligible groups: ${groupEligible}`}[i18n.language]||'');
  const bulkInventoryLine=s=>({ru:`Инвентаризация: один кандидат ${s.single_candidate_unassigned||0}; несколько ${s.multiple_candidates||0}; нет кандидата ${s.no_candidate||0}; группы без основного агента ${s.group_without_primary_agent||0}; legacy-неоднозначность ${s.legacy_ambiguity||0}; handoff/остановленные ${s.handoff_and_exceptions||0}.`,az:`İnventar: bir namizəd ${s.single_candidate_unassigned||0}; bir neçə ${s.multiple_candidates||0}; namizəd yoxdur ${s.no_candidate||0}; əsas agentsiz qruplar ${s.group_without_primary_agent||0}; legacy qeyri-müəyyənliyi ${s.legacy_ambiguity||0}; handoff/dayandırılmış ${s.handoff_and_exceptions||0}.`,en:`Inventory: one candidate ${s.single_candidate_unassigned||0}; multiple ${s.multiple_candidates||0}; none ${s.no_candidate||0}; groups without a primary agent ${s.group_without_primary_agent||0}; legacy ambiguity ${s.legacy_ambiguity||0}; handoff/stopped ${s.handoff_and_exceptions||0}.`}[i18n.language]||'');
  const bulkReasonLabels={already_assigned:['уже назначен','artıq təyin olunub','already assigned'],multiple_candidates:['несколько подходящих агентов','bir neçə uyğun agent','multiple eligible agents'],no_candidate:['нет подходящего агента','uyğun agent yoxdur','no eligible agent'],legacy_channel_ambiguous:['неоднозначная привязка канала','kanal bağlantısı qeyri-müəyyəndir','channel binding is ambiguous'],handoff:['сохранён handoff','handoff saxlanılıb','handoff preserved'],group_active_state_preserved:['группа уже активна, состояние сохранено','qrup aktivdir, vəziyyət saxlanılıb','group is active; state preserved'],group_messages_not_allowed:['агенту не разрешены группы','agentə qruplar üçün icazə verilməyib','agent is not allowed in groups'],no_connect_scope:['агент не настроен для канала','agent kanal üçün təyin edilməyib','agent is not scoped to this channel'],agent_disabled:['агент выключен','agent deaktivdir','agent is disabled'],connect_admission_blocked:['обязательные проверки Connect не пройдены','Connect yoxlamaları keçilməyib','Connect admission checks did not pass'],selected_agent_not_candidate:['выбранный агент не подходит этому диалогу','seçilmiş agent bu dialoqa uyğun deyil','selected agent does not match this dialogue']};
  const bulkSkippedLine=items=>({ru:'Пропущено: ',az:'Buraxılıb: ',en:'Skipped: '}[i18n.language]||'Skipped: ')+items.map(([reason,count])=>`${bulkReasonLabels[reason]?.[['ru','az','en'].indexOf(i18n.language)]||reason}: ${count}`).join(' · ');
  async function openBulkAssignmentPreview(){
    const button=$('operatorBulkAssignment'),box=$('operatorBulkPreview');if(!button||!box||member?.role!=='owner')return;
    button.disabled=true;box.hidden=false;box.style.cssText='margin:12px 0;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink)';box.textContent=bulkCopy('title')+'…';
    try{
      const [connect,agents]=await Promise.all([
        fetch('/api/platform/integrations/connect',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'channels',api_key:''})}).then(async r=>{const v=await r.json();if(!r.ok||!v.success)throw Error(v.error||'WhatsApp kanalları yüklənmədi.');return v.channels||[];}),
        api('agents').then(value=>Array.isArray(value)?value:value.agents||[])
      ]);
      const channels=connect.filter(c=>c.id&&c.linked&&c.active&&!c.phoneConflict),eligibleAgents=agents.filter(a=>a.enabled!==false&&Array.isArray(a.scopes)&&a.scopes.some(s=>s.provider==='connect'));
      box.replaceChildren();const channelLabel=document.createElement('label');channelLabel.textContent=bulkField('channel');const channel=document.createElement('select');channel.setAttribute('aria-label',bulkField('channel'));channel.append(new Option(bulkField('chooseChannel'),''));channels.forEach(c=>{const id=String(c.id||c.channel_id),phone=String(c.phone||c.phone_number||''),name=String(c.name||'WhatsApp');channel.add(new Option([phone,name,id].filter(Boolean).join(' · '),id));});if(!channels.length)channel.add(new Option(bulkField('noChannels'),''));channelLabel.append(channel);
      const agentLabel=document.createElement('label');agentLabel.textContent=bulkField('agent');const agent=document.createElement('select');agent.setAttribute('aria-label',bulkField('agent'));agent.append(new Option(bulkField('chooseAgent'),''));eligibleAgents.forEach(a=>agent.add(new Option(a.name,String(a.id))));agentLabel.append(agent);box.append(channelLabel,agentLabel);
      channel.onchange=()=>{if(channel.value){const select=$('operatorChannel'),value='connect:'+channel.value;if(![...select.options].some(option=>option.value===value))select.add(new Option(channel.selectedOptions[0]?.textContent||value,value));select.value=value;select.dispatchEvent(new Event('change',{bubbles:true}));}};
      const resultBox=document.createElement('div');resultBox.setAttribute('role','status');box.append(resultBox);
      const showPreview=document.createElement('button');showPreview.type='button';showPreview.className='outline';showPreview.textContent=bulkField('review');box.append(showPreview);
      showPreview.onclick=async()=>{if(!channel.value||!agent.value){resultBox.textContent=bulkField('missing');return;}showPreview.disabled=true;resultBox.textContent='…';try{
        const params=new URLSearchParams({channel_id:channel.value,agent_id:agent.value}),preview=await api('dialogs/agent-assignment-bulk?'+params),s=preview.summary||{};
        resultBox.replaceChildren();const heading=document.createElement('p');heading.textContent=bulkResultLine(channel.selectedOptions[0]?.textContent||channel.value,agent.selectedOptions[0]?.textContent||'',s.total||0,(preview.eligible||[]).length,s.assigned||0,s.multiple_candidates||0,s.group||0,s.group_eligible||0);const inventory=document.createElement('p');inventory.textContent=bulkInventoryLine(s);resultBox.append(heading,inventory);
        const reasons=Object.entries(preview.skipped_reasons||{});if(reasons.length){const p=document.createElement('p');p.textContent=bulkSkippedLine(reasons);resultBox.append(p);}
        const caution=document.createElement('p');caution.textContent=bulkField('warning');resultBox.append(caution);
        if(preview.eligible?.length){const confirm=document.createElement('button');confirm.type='button';confirm.className='primary';confirm.textContent=bulkCopy('confirm');confirm.onclick=async()=>{if(!window.confirm(bulkCopy('confirmPrompt')))return;confirm.disabled=true;try{const result=await api('dialogs/agent-assignment-bulk','POST',{confirmed:true,channel_id:channel.value,agent_id:agent.value,preview_token:preview.preview_token,batch_id:crypto.randomUUID()});resultBox.textContent=bulkCopy('done',{assigned:result.assigned||0,skipped:result.skipped||0});await refresh();}catch(error){resultBox.textContent=error.message;confirm.disabled=false;}};resultBox.append(confirm);}
      }catch(error){resultBox.textContent=error.message;}finally{showPreview.disabled=false;}};
    }catch(error){box.textContent=error.message;}finally{button.disabled=false;}
  }

  document.addEventListener('tenant-view',event=>{if(event.detail?.view!=='dialogs')closeComments();});
  for(const event of ['tenant-profile','tenant-auth-pending','tenant-auth-invalid'])
    document.addEventListener(event,()=>{if(commentsSession)closeComments();publicationSearch='';});
  document.addEventListener('tenant-chat-open',()=>{if(commentsSession)closeComments();});

  let inboxMode='chats',commentsSession=null,unreadTab=false;
  let chatSearch='',publicationSearch='';
  function filterPublication(row,query){
    const title=row.querySelector('.operator-publication-name')?.textContent.toLocaleLowerCase()||'';
    row.hidden=!title.includes(query);
  }
  const publicationQuery=()=>searchValue($('operatorSearch')).trim().toLocaleLowerCase();
  function filterCommentPublications(){
    const query=publicationQuery();
    for(const row of $('operatorCommentPublications').querySelectorAll('button[data-comment-platform]'))filterPublication(row,query);
  }
  const inboxModes=['chats','unread','tiktok','instagram'];
  const unreadTabLabel=()=>({ru:'Непрочитанные',az:'Oxunmamış',en:'Unread'}[i18n.language]||'Unread');
  const unreadQueue=()=>unreadTab&&!colleagueId()&&!embeddedConversation;
  function selectChatTab(mode){
    const changed=unreadTab!==(mode==='unread');
    unreadTab=mode==='unread';
    closeComments();
    if(changed)void refresh();
  }
  const commentSourceAvailable=name=>hasRight('dialogs')&&Boolean(name==='tiktok'
    ?capabilities.tiktok_zernio_read?.comments&&window.tenantZernioTrial
    :capabilities.instagram_inbox&&window.tenantInstagramComments);
  let instagramCommentUnread=0,instagramCommentReadThrough=0;
  function setInstagramCommentUnread(summary,readThrough=0){
    if(!commentSourceAvailable('instagram'))return;
    if(Number.isSafeInteger(readThrough)&&readThrough>0)
      instagramCommentReadThrough=Math.max(instagramCommentReadThrough,readThrough);
    const valid=Number.isSafeInteger(summary?.unread)&&summary.unread>0&&
      Number.isSafeInteger(summary.head)&&summary.head>instagramCommentReadThrough;
    instagramCommentUnread=valid?summary.unread:0;
    renderSourceBar();
  }
  const commentModeLabel=name=>({
    ru:{tiktok:'Комментарии TikTok',instagram:'Комментарии Instagram'},
    az:{tiktok:'TikTok şərhləri',instagram:'Instagram şərhləri'},
    en:{tiktok:'TikTok comments',instagram:'Instagram comments'},
  }[i18n.language]||{})[name]||name;
  const inboxText=()=>({
    ru:['Чаты','Комментарии','Комментарии недоступны','К публикациям'],
    az:['Çatlar','Şərhlər','Şərhlər əlçatan deyil','Paylaşımlara qayıt'],
    en:['Chats','Comments','Comments are unavailable','Back to publications']
  }[i18n.language]||['Chats','Comments','Comments are unavailable','Back to publications']);
  function closeComments(){
    const hadComments=!!commentsSession;
    commentsSession?.abort.abort();commentsSession=null;inboxMode='chats';
    const workspace=$('operatorWorkspace');
    if(workspace)delete workspace.dataset.publicationOpen;
    if(hadComments){$('operatorCommentPublications')?.replaceChildren();$('operatorPublicationConversation')?.replaceChildren();}
    renderSourceBar();
  }
  function openComments(provider,trigger){
    if(!member||embeddedConversation||colleagueId()||!commentSourceAvailable(provider))return;
    if(commentsSession?.provider===provider){
      if($('operatorWorkspace')?.dataset.publicationOpen==='true')commentsSession.hideThread();
      return;
    }
    const list=$('operatorCommentPublications'),pane=$('operatorPublicationConversation'),workspace=$('operatorWorkspace');
    if(!list||!pane||!workspace)return;
    if(nativeDialog()||currentDialog||pendingDialogRoute)closeDialog(false,true,true);
    closeComments();
    const session=commentsSession={abort:new AbortController(),provider:null,panels:new Map()};
    const labels=inboxText(),back=document.createElement('button');
    back.type='button';back.className='outline';back.dataset.publicationsBack='';back.textContent=labels[3];pane.append(back);
    session.hideThread=()=>{
      for(const item of session.panels.values())item.restoreKey='';
      delete workspace.dataset.publicationOpen;
      (list.querySelector('[data-comment-selected=true]')||trigger)?.focus({preventScroll:true});
    };
    back.onclick=()=>{
      if(history.state?.operatorPublicationOwner===identity(member)&&history.state.operatorPublication)history.back();
      else session.hideThread();
    };
    const activate=(item,open=false)=>{
      session.provider=item.provider;
      for(const part of session.panels.values()){
        part.content.hidden=part!==item;
        part.publications.hidden=part!==item;
      }
      for(const row of list.querySelectorAll('button[data-comment-platform]')){
        row.dataset.commentSelected=String(row.dataset.commentPlatform===item.provider&&row.getAttribute('aria-pressed')==='true');
      }
      if(open){workspace.dataset.publicationOpen='true';back.focus({preventScroll:true});}
    };
    session.restoreThread=(name,key)=>{
      const item=session.panels.get(name);if(!item)return;
      item.restoreKey=key;
      if(item.key===key){item.restoreKey='';activate(item,true);}
      else item.show?.(key);
    };
    const adapters=[
      ['tiktok','TikTok',capabilities.tiktok_zernio_read?.comments&&window.tenantZernioTrial&&
        (panel=>window.tenantZernioTrial.mountComments(member,capabilities.tiktok_zernio_read.source_id,session.abort.signal,panel))],
      ['instagram','Instagram',capabilities.instagram_inbox&&window.tenantInstagramComments&&
        (panel=>window.tenantInstagramComments.open(member,session.abort.signal,panel))],
    ];
    for(const [name,label,mount] of adapters){
      if(name!==provider||!mount)continue;
      const publications=document.createElement('section');publications.dataset.commentProvider=name;
      publications.setAttribute('aria-label',label);list.append(publications);
      const content=document.createElement('section');content.className='operator-publication-provider';content.hidden=true;pane.append(content);
      const detail=document.createElement('section');detail.className='operator-publication-pane';content.append(detail);
      const footer=document.createElement('div');footer.className='operator-publication-footer';
      const idle=document.createElement('div');idle.className='operator-comment-idle';
      const field=document.createElement('div');field.className='operator-comment-field';
      const replyLabels=({
        ru:['Выберите комментарий для ответа','Отправить ответ'],
        az:['Cavab vermək üçün şərh seçin','Cavabı göndər'],
        en:['Choose a comment to reply to','Send reply'],
      })[i18n.language]||['Choose a comment to reply to','Send reply'];
      const prompt=document.createElement('textarea'),send=document.createElement('button');
      prompt.rows=1;prompt.disabled=true;prompt.placeholder=replyLabels[0];prompt.setAttribute('aria-label',replyLabels[0]);
      send.type='submit';send.disabled=true;send.textContent='↑';send.setAttribute('aria-label',replyLabels[1]);
      window.tenantDialogComposer?.setSendIcon?.(send);
      field.append(prompt,send);idle.append(field);
      const item={provider:name,content,publications,key:'',restoreKey:'',show:null};session.panels.set(name,item);
      mount({
        list:publications,detail,footer,
        openChat:closeComments,
        markPublication:row=>{
          row.dataset.commentPlatform=name;
          const badge=document.createElement('span');badge.className='operator-publication-platform';badge.textContent=label;
          row.append(badge);
          if(inboxMode==='comments')filterPublication(row,publicationQuery());
        },
        bindRestore:show=>{item.show=show;if(item.restoreKey)show(item.restoreKey);},
        select:({focus=false,key=''}={})=>{
          if(commentsSession!==session||!key)return;
          item.key=String(key);
          detail.dataset.publicationSelected='';
          const restoring=item.restoreKey===item.key;
          const mobile=window.matchMedia('(max-width:900px)').matches;
          if(!focus&&!restoring&&session.provider!==name)return;
          if(restoring)item.restoreKey='';
          activate(item,mobile&&(focus||restoring));
          if(!mobile||!focus||restoring)return;
          const before=history.state||{},owner=identity(member),next={...before,view:'dialogs',operatorPublication:{provider:name,key:item.key},operatorPublicationOwner:owner};
          for(const k of ['operatorDialog','operatorDialogOwner','operatorDialogHistoryEntry','operatorHelper'])delete next[k];
          if((before.operatorPublicationOwner===owner&&before.operatorPublication)||
              (before.operatorDialogOwner===owner&&before.operatorDialogHistoryEntry!==false))history.replaceState(next,'');
          else{
            history.replaceState({...before,operatorPublicationList:name,operatorPublicationListOwner:owner},'');
            history.pushState(next,'');
          }
        },
      });
      detail.append(footer,idle);
    }
    const initial=session.panels.get(provider)||session.panels.values().next().value;
    if(initial)activate(initial);
    else{const empty=document.createElement('p');empty.textContent=labels[2];list.append(empty);}
    inboxMode='comments';renderSourceBar();
  }
  function bindPublicCommentReply(bubble,reply,menu){
    bubble.dataset.quickReply='';
    bubble.tabIndex=0;
    bubble.setAttribute('role','button');
    bubble.addEventListener('click',event=>{
      if(event.defaultPrevented||menu?.open||event.target.closest('button,a,input,textarea')||window.getSelection()?.isCollapsed===false)return;
      reply();
    });
    bubble.addEventListener('keydown',event=>{
      if(event.target!==bubble||!['Enter',' '].includes(event.key))return;
      event.preventDefault();
      reply();
    });
  }
  function bindPublicCommentMenu(bubble,menu,signal){
    const eligible=event=>!menu.hidden&&!event.target.closest('button,a,textarea,input,select,summary');
    let hold=null;
    const cancel=()=>{if(hold){clearTimeout(hold.timer);hold=null;}};
    const open=()=>{if(menu.isConnected&&!signal?.aborted)menu.open=true;};
    const options=signal?{signal}:undefined;
    bubble.addEventListener('contextmenu',event=>{if(eligible(event)){event.preventDefault();cancel();open();}},options);
    bubble.addEventListener('pointerdown',event=>{
      if(event.pointerType!=='touch'||!event.isPrimary||!eligible(event))return;
      cancel();hold={id:event.pointerId,x:event.clientX,y:event.clientY,timer:setTimeout(open,500)};
    },options);
    bubble.addEventListener('pointermove',event=>{
      if(hold?.id===event.pointerId&&Math.hypot(event.clientX-hold.x,event.clientY-hold.y)>10)cancel();
    },options);
    for(const kind of ['pointerup','pointercancel','pointerleave'])bubble.addEventListener(kind,cancel,options);
    signal?.addEventListener('abort',cancel,{once:true});
  }
  function renderSourceBar(){
    effectiveCompanyAge();
    const bar=$('operatorInboxModes'),workspace=$('operatorWorkspace');
    if(!bar||!workspace)return;
    const labels=inboxText();
    if(!bar.children.length)for(const mode of inboxModes){
      const button=document.createElement('button');button.type='button';button.dataset.inboxTab=mode;
      button.onclick=()=>mode==='chats'||mode==='unread'?selectChatTab(mode):openComments(mode,button);bar.append(button);
    }
    for(const [i,mode] of inboxModes.entries()){
      const button=bar.children[i],title=mode==='chats'?labels[0]:mode==='unread'?unreadTabLabel():commentModeLabel(mode);
      const count=mode==='instagram'&&commentSourceAvailable(mode)?instagramCommentUnread:0;
      const accessible=count?title+' · '+count:title;
      if(button.dataset.renderedLabel!==accessible){
        button.dataset.renderedLabel=accessible;button.textContent=title;
        button.setAttribute('aria-label',accessible);
        if(count){
          const unread=document.createElement('span');unread.className='operator-comment-unread';
          unread.textContent=String(count);unread.setAttribute('aria-hidden','true');button.append(unread);
        }
      }
      const chatTab=mode==='chats'||mode==='unread',restricted=!!(embeddedConversation||colleagueId());
      button.setAttribute('aria-pressed',String(chatTab
        ?inboxMode==='chats'&&(mode==='unread'?unreadQueue():!unreadQueue())
        :commentsSession?.provider===mode));
      button.disabled=mode!=='chats'&&restricted;
      button.hidden=mode==='unread'?restricted:!chatTab&&!commentSourceAvailable(mode);
    }
    paintUnreadTabCount();
    if(workspace.dataset.inboxMode&&workspace.dataset.inboxMode!==inboxMode){
      const search=$('operatorSearch');
      if(inboxMode==='comments')chatSearch=search.value;
      else publicationSearch=search.value;
      const value=inboxMode==='comments'?publicationSearch:chatSearch;
      if(window.tenantSearchInputs?.write)window.tenantSearchInputs.write(search,value);
      else search.value=value;
      $('operatorSearchClear').hidden=!value;
      if(inboxMode==='comments')filterCommentPublications();
    }
    workspace.dataset.inboxMode=inboxMode;
    paintSourceFilter();
    for(const id of ['operatorCommentPublications','operatorPublicationConversation'])$(id).hidden=inboxMode==='chats';
  }
  function setOptions(id,items,placeholder){
    const select=$(id),channelFilter=id==='operatorChannel',selected=select.selectedOptions[0]?.textContent;
    const value=channelFilter&&!isDialogueChannel(select.value)?'':select.value;
    const entries=[['',t(placeholder)]];
    if(channelFilter)listedDialogueSources=new Set(items.map(item=>providerOf(item.id)));
    if(id==='operatorAgent')entries.push(['unassigned',t('noAgent')]);
    for(const item of items){
      if(!channelFilter||isDialogueChannel(item.id))entries.push([String(item.id),String(item.name||item.id)]);
    }
    if(value&&!entries.some(([id])=>id===value))entries.push([value,selected||value]);
    if(select.options.length!==entries.length||!entries.every(([id,text],i)=>select.options[i].value===id&&select.options[i].textContent===text)){
      select.replaceChildren(...entries.map(([id,text])=>new Option(text,id)));
      select.value=value;
    }
    if(channelFilter)renderSourceBar();
  }
  let lastUnreadCount=null,readRefreshAfterListFlight=false,tikTokUnread=0,instagramUnread=0;
  let nativeUnreadResults=null,unreadProjectionSuspended=false;
  let nativeListCount=0,zernioListCount=0,zernioListHasMore=false,instagramListCount=0,instagramListHasMore=false;
  let displayedListScope='',displayedListSelection='',completeListScope='',listConcealed=false,listRetryTimer=null,listRestoreDepth=null;
  const listSelection=()=>JSON.stringify([identity(member),filterSnapshot(),searchValue($('operatorSearch')).trim(),ownerWorkFilter(),colleagueId(),ownerOverviewMode(),unreadQueue()]);
  const listFirstPageSize=20,listMorePageSize=10;
  // Page size and offset are transport details, not part of the authorized list scope.
  const listPageKey=(key,offset,size)=>key.replace(/([?&]offset=)[^&]*/,(_,prefix)=>prefix+offset)
    .replace(/([?&]page_size=)[^&]*/,(_,prefix)=>prefix+size);
  const listReadScope=key=>listPageKey(key,0,listFirstPageSize);
  const listReadNotice=retrying=>({
    ru:retrying?'Связь прервалась. Повторяем загрузку диалогов…':'Не удалось обновить диалоги. Повторите попытку.',
    az:retrying?'Bağlantı kəsildi. Dialoqlar yenidən yüklənir…':'Dialoqları yeniləmək alınmadı. Yenidən cəhd edin.',
    en:retrying?'Connection interrupted. Retrying conversations…':'Conversations could not be refreshed. Please try again.'
  }[i18n.language]||'Conversations could not be refreshed. Please try again.');
  const externalListSelector='[data-zernio-trial-rows],[data-instagram-dialog-rows]';
  function visibleExternalList(){
    return [...($('operatorRows')?.querySelectorAll(':is('+externalListSelector+') button.operator-row')||[])]
      .some(row=>row.getClientRects().length&&getComputedStyle(row).visibility==='visible');
  }
  function syncListVisibility(){
    const host=$('operatorRows'),count=$('operatorResultsCount');
    if(host){
      const external=!!host.querySelector(':scope > :is('+externalListSelector+')');
      // Native read-window expiry cannot hide an independently authorized adapter.
      host.hidden=listConcealed&&!external;host.inert=listConcealed&&!external;
      host.toggleAttribute('data-native-list-concealed',listConcealed);
      for(const child of host.children)if(!child.matches(externalListSelector))child.inert=listConcealed;
    }
    if(count)count.hidden=unreadQueue()||listConcealed||!displayedListScope;
    paintUnreadTabCount();
    if(listConcealed&&$('operatorMore'))$('operatorMore').hidden=true;
  }
  function concealDialogList(){
    clearTimeout(listRetryTimer);listRetryTimer=null;listConcealed=true;syncListVisibility();
  }
  function forgetDialogList(){
    clearTimeout(listRetryTimer);listRetryTimer=null;
    displayedListScope='';displayedListSelection='';completeListScope='';listConcealed=false;listRestoreDepth=null;nativeListCount=0;nativeUnreadResults=null;syncListVisibility();
  }
  function dialogueListCount(){
    const count=nativeListCount+(sourceAllows('tiktok')?zernioListCount:0)+(sourceAllows('instagram')?instagramListCount:0);
    const more=(sourceAllows('tiktok')&&zernioListHasMore)||(sourceAllows('instagram')&&instagramListHasMore);
    return String(count)+(more?'+':'');
  }
  function paintUnreadTabCount(){
    const button=$('operatorInboxModes')?.querySelector('[data-inbox-tab="unread"]');
    if(!button)return;
    let counter=button.querySelector('[data-unread-results-count]');
    const scope=listSelection();
    const ready=!unreadProjectionSuspended&&inboxMode==='chats'&&!button.hidden&&!listConcealed&&!!displayedListScope
      &&displayedListSelection===scope;
    let value='';
    if(ready){
      let count=nativeUnreadResults??0,partial=nativeUnreadResults===null;
      const {instagram,zernio}=listSourceOptions();
      for(const [source,adapter] of [[instagram,window.tenantInstagramDialogs],[zernio,window.tenantZernioTrial]]){
        if(!source)continue;
        const proof=adapter?.unreadProjection?.(scope);
        if(proof)count+=proof.count;
        partial||=!proof?.complete;
      }
      if(!partial||count>0)value=String(count)+(partial?'+':'');
    }
    if(!value){
      counter?.remove();
      button.setAttribute('aria-label',unreadTabLabel());
      return;
    }
    if(!counter){
      counter=document.createElement('span');counter.dataset.unreadResultsCount='';
      counter.className='operator-comment-unread';counter.setAttribute('aria-hidden','true');
      button.append(counter);
    }
    if(counter.textContent!==value)counter.textContent=value;
    button.setAttribute('aria-label',unreadTabLabel()+' · '+value);
  }
  function paintDialogueListCount(){
    const label=$('operatorResultsCount');if(!label)return;
    const text=t('dialogResultCount').replace('{count}',dialogueListCount());
    if(label.textContent!==text)label.textContent=text;
    label.hidden=unreadQueue()||listConcealed||!displayedListScope;
    paintUnreadTabCount();
  }
  function setZernioListCount(count,hasMore){
    zernioListCount=count;zernioListHasMore=hasMore;syncListVisibility();if(visibleExternalList())setSearchLoading(false);paintDialogueListCount();
  }
  function setInstagramListCount(count,hasMore){instagramListCount=count;instagramListHasMore=hasMore;paintDialogueListCount();}
  function badge(count){const node=$('dialogsAttentionCount');lastUnreadCount=Number(count)||0;const value=lastUnreadCount+tikTokUnread+instagramUnread;if(node){node.textContent=value>99?'99+':String(value);node.hidden=value===0;node.setAttribute('aria-label',({ru:'Непрочитанные сообщения',az:'Oxunmamış mesajlar',en:'Unread messages'})[i18n.language]||'Unread messages')+': '+value;}}
  function setTikTokUnread(count){tikTokUnread=count;badge(lastUnreadCount);}
  function setInstagramUnread(count){instagramUnread=count;badge(lastUnreadCount);}
  function soundInstagramIncoming(account,thread,message){soundOnce({provider:'instagram',channel_id:account,conversation_id:thread},message);}
  function soundTikTokIncoming(account,thread,message){soundOnce({provider:'tiktok',channel_id:account,conversation_id:thread},message);}
  function alertTikTokIncoming(route,message,viewing){
    const owner=identity(member);
    if(!owner||member.active===false||capabilities.tiktok_zernio_read?.source_id!==route.channel_id)return;
    soundTikTokIncoming(route.channel_id,route.conversation_id,message);
    if(viewing)return;
    const label=({ru:'Новое сообщение в TikTok',az:'TikTok-da yeni mesaj',en:'New TikTok message'})[i18n.language]||'New TikTok message';
    notice(label);
    if(!window.Notification||Notification.permission!=='granted')return;
    const receipt=dialogKey(route)+':'+message,key=notificationReceiptKey();
    const show=()=>{
      if(owner!==identity(member)||notificationReceipts.has(receipt))return;
      try{const recent=JSON.parse(localStorage.getItem(key)||'[]');if(recent.includes(receipt))return;
        localStorage.setItem(key,JSON.stringify([...recent.slice(-99),receipt]));}catch{}
      notificationReceipts.add(receipt);
      try{
        const notification=new Notification(label,{tag:dialogKey(route),
          silent:!soundEnabled||soundContext?.state==='running',icon:'/icon-192.png'});
        notification.onclick=()=>{
          notification.close?.();
          if(owner!==identity(member))return;
          window.focus();
          window.tenantAppNavigate?.('dialogs',false);
          void openDialog(route,true);
        };
      }catch{}
    };
    if(navigator.locks?.request)void navigator.locks.request('tenant.operator.tiktok-notice.'+owner,show).catch(()=>{});
    else show();
  }
  function observeLatestMessages(nextRows){
    const snapshotTime=Date.now();let selectedChanged=false;
    for(const row of nextRows||[]){const key=dialogKey(row),latest=String(row.last_message_id||''),previous=latestMessageIds.get(key),at=Date.parse(row.last_message_at||'');
      const isNew=hasInitialDialogSnapshot&&(previous?!!latest&&latest!==previous:Number.isFinite(at)&&at>lastDialogSnapshotAt);
      if(isNew&&row.last_message_direction==='incoming'){soundOnce(row,latest);notifyIncomingOnce(row,latest);if(sameDialog(row,currentDialog))selectedChanged=true;}
      if(latest)latestMessageIds.set(key,latest);
    }
    const selected=(nextRows||[]).flatMap(row=>row.group_sources||[row]).find(row=>sameDialog(row,currentDialog));
    if(selected?.last_message_id&&String(selected.last_message_id)!==String(currentPage?.dialog?.last_message_id||''))selectedChanged=true;
    if(!hasInitialDialogSnapshot){hasInitialDialogSnapshot=true;lastDialogSnapshotAt=snapshotTime;}return selectedChanged;
  }
  function refresh(append=false,reuse=false,options={}){
    if(embeddedConversation){
      if(document.hidden||!currentDialog||pendingDialogRoute||lifecycleInFlight.size)return Promise.resolve();
      return refreshEmbeddedConversation();
    }
    if(!hasRight('dialogs'))return Promise.resolve();install();
    if(!filterPreferencesLoaded){const version=epoch;if(!displayedListScope||listConcealed)setSearchLoading(true,'loading');return loadFilterPreferences().then(()=>{if(version===epoch&&hasRight('dialogs'))return refresh(append,reuse,options);});}
    if(inDialogsView()&&!document.hidden)syncNativeDialogSources();
    const work=ownerWorkFilter();
    const workOptions=work==='own-work'?{own_work:'1'}:work?{work_operator_id:work}:{paired_history:'1'};
    const search=searchValue($('operatorSearch')).trim();
    const observed=colleagueId(),sources=sourceFilterQuery(),companyAge=effectiveCompanyAge();
    const companyAgeOptions=companyAge==='all'?{}:{company_age:companyAge};
    const pageSize=append?listMorePageSize:listFirstPageSize;
    const key=observed?'dialogs?'+new URLSearchParams({search,channel:$('operatorChannel').value,lifecycle:queueMode(),...sources,
      offset:append?nextOffset||0:0,page_size:pageSize,observed_operator_id:observed,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id}):
      'dialogs?'+new URLSearchParams({search,channel:$('operatorChannel').value,agent:$('operatorAgent').value,state:$('operatorState').value,lifecycle:queueMode(),...sources,...companyAgeOptions,...(unreadQueue()?{unread_only:'1'}:{}),offset:append?nextOffset||0:0,page_size:pageSize,...workOptions,defer_busy_groups:'1',...(!work&&queueMode()==='all'?{mixed_history_card:'1'}:{}),...(ownerOverviewMode()?{owner_overview:'1'}:{}),...(search?{search_overview:'1'}:{}),include_unread_count:'1',expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
    // A later page cannot reauthorize the concealed head (or another filter).
    if(append&&(listConcealed||displayedListScope!==listReadScope(key)))return refresh(false,false,{...options,keepPages:true});
    if(listFlight?.key===key)return listFlight.promise;
    if(reuse&&!append&&!listConcealed&&key===lastListKey&&Date.now()-lastListAt<5000){renderRows(false,true);return Promise.resolve();}
    clearTimeout(listRetryTimer);listRetryTimer=null;
    const scope=listReadScope(key),selection=listSelection();
    if(listRestoreDepth?.scope!==scope)listRestoreDepth=null;
    if(displayedListScope&&displayedListScope!==scope)concealDialogList();
    setSearchLoading((!displayedListScope||listConcealed&&!(options.tabReturn&&displayedListScope===scope))&&!visibleExternalList(),search?'searching':'loading');
    const revision=++listRevision,version=epoch;
    const restoreCount=listRestoreDepth?.count||0;
    const loadedCount=(options.keepPages||restoreCount>0)&&!append&&displayedListScope===scope?Math.max(rows.length,nextOffset||0,restoreCount):0;
    let retryBusyGroups=false,retryTransport=false,retryRestore=false;
    $('operatorRows').setAttribute('aria-busy','true');
    const promise=(async()=>{try{
      const needsRevision=!observed&&!append&&!messageRevision;
      const result=await api(needsRevision?key+'&message_revision=1':key);
      if(version!==epoch||revision!==listRevision||navigator.onLine===false)return;
      if(serverWindows&&document.hidden){
        if(!observed)observeLatestMessages(result.dialogs||[]);
        return;
      }
      const groupsPending=result.groups_pending===true;
      retryBusyGroups=groupsPending&&!options.busyGroupsRetried;
      // Keep a visible authorized snapshot while group checks are incomplete.
      // After suspension, publish only rows authorized by this fresh response;
      // an unchecked old group must not block (or reappear with) those rows.
      if(groupsPending&&!listConcealed&&(append||completeListScope===scope||loadedCount>0)){notice(t('dialogGroupsPending'));return result;}
      // Preserve only the explicitly requested depth, without permission to
      // show old rows. Publish the fresh head before restoring further pages.
      const deferRestore=listConcealed&&loadedCount>0;
      if(deferRestore){
        listRestoreDepth={scope,count:loadedCount};
        retryRestore=!groupsPending&&result.next_offset!=null&&result.next_offset<loadedCount;
      }
      while(!groupsPending&&!deferRestore&&result.next_offset!=null&&result.next_offset<loadedCount){
        const offset=result.next_offset;
        const page=await api(listPageKey(key,offset,listMorePageSize));
        if(version!==epoch||revision!==listRevision)return;
        if(page.groups_pending){retryBusyGroups=!options.busyGroupsRetried;notice(t('dialogGroupsPending'));return page;}
        const combined=result.dialogs.concat(page.dialogs);
        result.dialogs=[...new Map(combined.map(row=>[dialogListKey(row),row])).values()];
        result.next_offset=page.next_offset>offset?page.next_offset:null;
      }
      if(!groupsPending&&!retryRestore)listRestoreDepth=null;
      if(needsRevision&&typeof result.message_revision==='string'){
        messageRevision=result.message_revision;
        companyRevision=typeof result.company_revision==='string'?result.company_revision:'';
        scheduleMessageUpdates();
      }
      if(observed){
          const retainListNodes=displayedListScope===scope;
        rows=(append?rows:[]).concat((result.dialogs||[]).map(row=>({...row,observed_operator_id:observed})));
        nextOffset=result.next_offset;lastListKey=key;lastListAt=Date.now();
        displayedListScope=scope;displayedListSelection=selection;completeListScope=groupsPending?'':scope;listConcealed=false;
        nativeListCount=Number(result.total_count)||0;paintDialogueListCount();
          setOptions('operatorChannel',result.channels,'allChannels');renderRows(false,retainListNodes);notice('');
        if(currentDialog?.colleague_read_only&&!pendingDialogRoute)
          await openColleagueDialog(currentDialog,true);
        return result;
      }
      const retainListNodes=displayedListScope===scope;
      const selectedChanged=observeLatestMessages(result.dialogs);rows=append?[...new Map(rows.concat(result.dialogs).map(row=>[dialogListKey(row),row])).values()]:result.dialogs;nextOffset=result.next_offset;
      displayedListScope=scope;displayedListSelection=selection;completeListScope=groupsPending?'':scope;listConcealed=false;
      reconcileLifecycleRows();lastListKey=key;lastListAt=Date.now();
      if(result.reset_channel===true){$('operatorChannel').value='';updateFilterIndicator();}
      nativeUnreadResults=!groupsPending&&Number.isSafeInteger(result.unread_results_count)&&result.unread_results_count>=0?result.unread_results_count:null;
      nativeListCount=Number(result.total_count)||0;paintDialogueListCount();badge(result.unread_count);setOptions('operatorChannel',result.channels,'allChannels');setOptions('operatorAgent',result.agents,'allAgents');renderRows(groupsPending,retainListNodes||options.messageChangeOnly===true);notice(groupsPending&&rows.length?t('dialogGroupsPending'):'');
      if(options.listOnly)return result;
      const liveHistory=options.liveHistory;
      const historyUpdated=liveHistory&&sameDialog(liveHistory.route,currentDialog)&&await liveHistory.promise;
      if(version!==epoch||revision!==listRevision)return;
      if(liveHistory&&!historyUpdated&&sameDialog(liveHistory.route,currentDialog)&&!pendingDialogRoute)return;
      if(historyUpdated&&sameDialog(liveHistory.route,currentDialog)){
        const listed=(result.dialogs||[]).flatMap(row=>row.group_sources||[row]).find(row=>sameDialog(row,currentDialog));
        if(!listed?.last_message_id||String(listed.last_message_id)===String(currentPage?.dialog?.last_message_id))return result;
      }
      const nameHint=(result.dialogs||[]).find(row=>isDirectConnectDialog(row)&&sameDialog(row,currentDialog));
      const nameOnly=Boolean(!selectedChanged&&!options.revalidateSelected&&nameHint&&currentPage?.dialog&&
        sameDialog(nameHint,currentPage.dialog)&&nameHint.customer_name!==currentPage.dialog.customer_name);
      if(currentDialog&&!pendingDialogRoute&&(!options.messageChangeOnly||selectedChanged||nameOnly)&&
        (currentDialog.lifecycle_enabled||currentDialog.wecall||historyMergeId(currentPage)||options.revalidateSelected)){
        if(separateFor(currentDialog)&&!options.revalidateSelected)
          await appendNewMessages(currentDialog,options.suppressRead===true||nameOnly,nameOnly);
        else await openDialog(currentDialog,true,'',{suppressRead:options.suppressRead===true||nameOnly,revalidateAccess:options.revalidateSelected===true});
      }else if(nameOnly&&!pendingDialogRoute)await appendNewMessages(currentDialog,true,true);
      else if(currentDialog&&!pendingDialogRoute&&(selectedChanged||$('operatorHistoryRefreshError')))
        await appendNewMessages(currentDialog,options.suppressRead===true);
      else if(currentDialog&&!options.suppressRead)void markDialogReadIfVisible(currentPage);
      return result;
    }catch(error){if(version===epoch&&revision===listRevision){
      const transient=error instanceof TypeError||error.status>=500||error.status===408||error.status===429;
      retryTransport=transient&&(options.transportRetries||0)<2;
      notice(transient?listReadNotice(retryTransport):error.message);
    }}
    finally{
      if(version===epoch&&revision===listRevision){
        listFlight=null;$('operatorRows').setAttribute('aria-busy','false');setSearchLoading(false);
        if(retryRestore||retryBusyGroups||retryTransport)listRetryTimer=setTimeout(()=>{
          listRetryTimer=null;
          if(version===epoch&&revision===listRevision&&selection===listSelection()&&inDialogsView()&&!document.hidden&&navigator.onLine!==false)
            void refresh(append,false,{...options,suppressRead:true,messageChangeOnly:true,
              busyGroupsRetried:retryBusyGroups||options.busyGroupsRetried,
              transportRetries:(options.transportRetries||0)+(retryTransport?1:0)});
        },retryRestore?0:retryTransport?1000*(1+(options.transportRetries||0)):1500);
      }
    }})();
    listFlight={key,promise};return promise;
  }
  const audioEvidenceFields=['has_transcription','audio_transcript','analysis_state','analysis_diagnostic','analysis_receipt_diagnostic'];
  function updateVisualEvidence(latest,route,sourceIds=null){
    const chat=$('chatRows');if(!chat||!currentPage||!sameDialog(route,currentDialog)||!sameDialog(latest.dialog,route))return;
    for(const fresh of latest.messages||[]){
      if(fresh.source!=='connect'||!['image','video','document'].includes(fresh.message_type)||(sourceIds&&!sourceIds.has(String(fresh.external_id))))continue;
      const old=(currentPage.messages||[]).find(item=>String(item.id||item.external_id)===String(fresh.id||fresh.external_id)&&String(item.external_id)===String(fresh.external_id)&&String(item.source_channel_id||route.channel_id)===String(fresh.source_channel_id||route.channel_id));
      if(!old)continue;
      // The visible preview belongs to its own bytes; a replacement's receipt
      // cannot certify that preview. Full history reload restores new media.
      old.analysis_state=old.media_version===fresh.media_version?fresh.analysis_state:'not_requested';
      const article=[...chat.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(old.id||old.external_id));
      const label=article?.querySelector('.operator-media-analysis');if(label)label.textContent=mediaAnalysisLabel(old);
    }
    rememberDialogPage(route,currentPage);
  }
  function updateAudioEvidence(latest,route,sourceIds=null){
    const chat=$('chatRows');if(!chat||!currentPage||!sameDialog(route,currentDialog)||!sameDialog(latest.dialog,route))return;
    const top=chat.scrollTop;
    for(const fresh of latest.messages||[]){
      if(fresh.source!=='connect'||!['audio','voice','voice_message','ptt'].includes(String(fresh.message_type||'').toLowerCase())||(sourceIds&&!sourceIds.has(String(fresh.external_id))))continue;
      const old=(currentPage.messages||[]).find(item=>String(item.id||item.external_id)===String(fresh.id||fresh.external_id)&&String(item.external_id)===String(fresh.external_id)&&String(item.source_channel_id||route.channel_id)===String(fresh.source_channel_id||route.channel_id));
      if(!old||audioEvidenceFields.every(key=>JSON.stringify(old[key])===JSON.stringify(fresh[key])))continue;
      const article=[...chat.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(old.id||old.external_id));
      for(const key of audioEvidenceFields){if(Object.prototype.hasOwnProperty.call(fresh,key))old[key]=fresh[key];else delete old[key];}
      if(!article)continue;
      const template=document.createElement('template');template.innerHTML=dialogMessageMarkup([old],route);
      const label=article.querySelector('.operator-media-analysis'),nextLabel=template.content.querySelector('.operator-media-analysis');if(label&&nextLabel)label.textContent=nextLabel.textContent;
      // Keep the native player, quote controls and employee editor in place.
      for(const selector of ['[data-audio-transcript]','[data-audio-diagnostic]']){
        const prior=article.querySelector(selector),next=template.content.querySelector(selector),focused=prior?.contains(document.activeElement),opened=prior?.open;
        if(next){if(opened)next.open=true;if(prior)prior.replaceWith(next);else article.insertBefore(next,article.querySelector('footer'));if(focused)next.querySelector('summary')?.focus({preventScroll:true});}else prior?.remove();
      }
      const footer=article.querySelector('[data-message-footer-actions]');if(footer)footer.innerHTML=deliveryMarkup(old)+copyControlMarkup(old);
    }
    chat.scrollTop=top;rememberDialogPage(route,currentPage);
  }
  function updateDeliveryEvidence(latest,route){
    const chat=$('chatRows');if(!chat||!currentPage||!sameDialog(route,currentDialog)||!sameDialog(latest.dialog,route))return;
    retainDeliveryEvidence(currentPage,latest);
    const top=chat.scrollTop;
    for(const fresh of latest.messages||[]){
      if(fresh.source!=='connect'||fresh.direction!=='outgoing')continue;
      const old=(currentPage.messages||[]).find(item=>item.source===fresh.source&&item.direction==='outgoing'&&String(item.id)===String(fresh.id)&&String(item.external_id)===String(fresh.external_id)&&String(item.source_channel_id||route.channel_id)===String(fresh.source_channel_id||route.channel_id)&&String(item.source_conversation_id||route.conversation_id)===String(fresh.source_conversation_id||route.conversation_id));
      if(!old||old.delivery_state===fresh.delivery_state)continue;
      if(Object.prototype.hasOwnProperty.call(fresh,'delivery_state'))old.delivery_state=fresh.delivery_state;else delete old.delivery_state;
      const article=[...chat.querySelectorAll('article[data-message-id]')].find(node=>node.dataset.messageId===String(old.id));
      const footer=article?.querySelector('[data-message-footer-actions]');if(!footer)continue;
      const prior=footer.querySelector('[data-delivery-state]'),markup=deliveryMarkup(old);
      if(prior){if(markup)prior.outerHTML=markup;else prior.remove();}else if(markup)footer.insertAdjacentHTML('afterbegin',markup);
    }
    chat.scrollTop=top;
  }
  function refreshDeliveryStatuses(page,route){
    if(!page||route?.provider!=='connect'||route.archive_read_only||route.owner_overview_read_only||route.search_overview_read_only||route.colleague_read_only)return;
    const messages=(page.messages||[]).filter(message=>message.source==='connect'&&message.direction==='outgoing'
      &&String(message.source_conversation_id||route.conversation_id)===String(route.conversation_id)
      &&String(message.external_id||'').startsWith('connect:')
      &&/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(String(message.id||'')));
    if(!messages.length)return;
    const requests=messages.map(message=>({id:String(message.id),channel_id:String(message.source_channel_id||route.channel_id),
      conversation_id:String(message.source_conversation_id||route.conversation_id),lead_id:Number(message.source_lead_id||route.lead_id)}));
    const key=dialogKey(route)+':'+requests.map(item=>item.id).sort().join(',');
    if(deliveryStatusCompleted.has(key)||deliveryStatusFlights.has(key)||(deliveryStatusAttempts.get(key)||0)>Date.now()-5000)return;
    deliveryStatusAttempts.set(key,Date.now());while(deliveryStatusAttempts.size>24)deliveryStatusAttempts.delete(deliveryStatusAttempts.keys().next().value);
    const version=epoch;
    const promise=api('dialogs/delivery-statuses','POST',{provider:'connect',channel_id:route.channel_id,
      conversation_id:route.conversation_id,lead_id:route.lead_id,messages:requests}).then(result=>{
      if(version!==epoch||!sameDialog(route,currentDialog)||!currentPage||!sameDialog(route,currentPage.dialog))return;
      const statuses=result.statuses||{},fresh=[];
      for(const item of currentPage.messages||[]){const state=statuses[String(item.id)];if(state)fresh.push({...item,delivery_state:state});}
      updateDeliveryEvidence({dialog:route,messages:fresh},route);
      if(fresh.length){deliveryStatusCompleted.add(key);while(deliveryStatusCompleted.size>24)deliveryStatusCompleted.delete(deliveryStatusCompleted.values().next().value);}
    }).catch(()=>{}).finally(()=>deliveryStatusFlights.delete(key));
    deliveryStatusFlights.set(key,promise);
  }
  function historyRefreshError(message=''){
    let warning=$('operatorHistoryRefreshError');
    if(!message){warning?.remove();return;}
    const anchor=$('operatorChatError');
    if(!anchor)return;
    if(!warning){
      warning=document.createElement('p');
      warning.id='operatorHistoryRefreshError';
      warning.className='operator-error';
      warning.setAttribute('role','status');
      anchor.before(warning);
    }
    warning.textContent=message;
  }
  async function refreshAudioEvidence(route,sourceIds){
    const page=currentPage,chat=$('chatRows'),version=epoch,serial=++historyUpdateSerial;
    try{const latest=await api('dialogs/history?'+(historyMergeId(page)?timelineHistoryQuery(route):dialogueHistoryQuery(route)));if(serial!==historyUpdateSerial||version!==epoch||page!==currentPage||!chat?.isConnected||!sameDialog(route,currentDialog)||!sameDialog(latest.dialog,route))return;if(applyHistoryMergeChange(route,latest))return;updateGroupParticipantPhones(page,latest,chat,route);updateDeliveryEvidence(latest,route);updateAudioEvidence(latest,route,sourceIds);updateVisualEvidence(latest,route,sourceIds);historyRefreshError();}
    catch(error){if(serial===historyUpdateSerial&&version===epoch&&page===currentPage&&sameDialog(route,currentDialog))historyRefreshError(error.message);}
  }
  function reconcileGroupCopies(current, latest, chat, route) {
    const sourceKey=source=>JSON.stringify([source.channel_id,String(source.lead_id),source.external_id]);
    const canonicalBySource=new Map();
    for(const message of latest.messages||[]){
      if(message.sources?.length>1)for(const source of message.sources){
        if(source.channel_id&&source.lead_id&&source.external_id)canonicalBySource.set(sourceKey(source),message);
      }
    }
    if(!canonicalBySource.size)return;
    const messages=current.messages||[], ids=new Set(messages.map(message=>String(message.id)));
    const articles=new Map([...chat.querySelectorAll('.operator-message[data-message-id]')].map(node=>[node.dataset.messageId,node]));
    current.messages=messages.flatMap(message=>{
      const source={channel_id:message.source_channel_id,lead_id:message.source_lead_id,external_id:message.external_id};
      const canonical=canonicalBySource.get(sourceKey(source));
      if(!canonical||String(canonical.id)===String(message.id))return [message];
      const article=articles.get(String(message.id));
      if(ids.has(String(canonical.id))){article?.remove();return [];}
      article?.insertAdjacentHTML('beforebegin',dialogMessageMarkup([canonical],route));
      article?.remove();
      ids.add(String(canonical.id));
      return [canonical];
    });
  }
  function updateGroupParticipantPhones(current, latest, chat, route){
    if(!isGroupMessageRoute(route))return;
    const freshById=new Map((latest.messages||[]).map(message=>[String(message.id),message]));
    const changed=new Map();
    for(const message of current.messages||[]){
      const id=String(message.id),fresh=freshById.get(id);
      if(!fresh||message.participant_phone===fresh.participant_phone||message.external_id!==fresh.external_id||
          quoteChannel(message,route)!==quoteChannel(fresh,route)||quoteConversation(message,route)!==quoteConversation(fresh,route))continue;
      message.participant_phone=fresh.participant_phone;
      message.author_name=fresh.author_name;
      changed.set(id,message);
    }
    if(!changed.size)return;
    for(const article of chat.querySelectorAll('article[data-message-id]')){
      const message=changed.get(article.dataset.messageId),origin=article.querySelector('.operator-message-origin');
      if(!message||!origin)continue;
      const author=origin.firstElementChild,name=compactMessageAuthor(message);
      if(author&&author.textContent!==name)author.textContent=name;
      origin.querySelector('.operator-message-participant-phone')?.remove();
      origin.insertAdjacentHTML('beforeend',groupParticipantPhoneMarkup(message,route));
    }
    for(const quote of chat.querySelectorAll('.operator-quote[data-quote-row]')){
      const message=changed.get(quote.dataset.quoteRow),author=quote.querySelector('.operator-quote-author');
      if(message&&author)author.textContent=quotedAuthor(message,route);
    }
  }
  // Queue rows and lightweight access grants are not AI action authority.
  // Compare only the exact full-history projection that drives the control.
  function resumeActionScope(route){
    const canResume=route?.lifecycle_enabled?route.can_resume_dialog_ai===true:route?.available_actions?.includes('resume');
    return canResume&&route.agent_mode!=='manual'
      ?JSON.stringify([route.agent_mode,route.agent_status==='restricted',!!route.lifecycle_enabled,!!route.controls_allowed])
      :'';
  }
  async function appendNewMessages(route,suppressRead=false,namesOnly=false){
    if(route?.colleague_read_only)return openColleagueDialog(route,true);
    const chat=$('chatRows'),page=currentPage,version=epoch,revision=openRevision,readSerial=dialogReadSerial,serial=++historyUpdateSerial;if(!chat||!page||!sameDialog(route,currentDialog))return;
    try{
      const latest=await readDialogHistory(route,page);
      if(serial!==historyUpdateSerial||version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial||page!==currentPage||!sameDialog(route,currentDialog)||!sameDialog(latest.dialog,route)||!chat.isConnected)return;
      const access=separateFor(route);
      if(access){
        if(!latest.independent_read_scope){
          return openDialog(route,true,'',{legacyAccess:true,suppressRead:true});
        }
        if(!access.allows(latest.independent_read_scope))return false;
        saveSeparatePreview(access,latest);
        if(patchDialogPage(latest,{suppressRead}))return true;
      }
      if(grantedPages.has(latest)){
        const receipt=grantedPages.get(latest);
        armReadWindow(route,receipt);
        if(!window.tenantDialogOnlineCache.remaining(receipt))return;
      }
      if(applyHistoryMergeChange(route,latest))return true;
      // A transcript-only patch otherwise replaces page.dialog but leaves the
      // previous Resume control (and handlers) mounted indefinitely.
      if(route.provider==='connect'&&resumeActionScope(currentDialog)!==resumeActionScope(latest.dialog)){
        verifiedHistoryPages.add(latest);
        return openDialog(currentDialog,true,'',{suppressRead,keepGroupSource:true,verifiedHistoryPage:latest});
      }
      if(resetHistoryWindows.has(latest)){
        currentPage=latest;currentDialog=latest.dialog;
        renderDialog(latest,{suppressRead,replaceMergedHistory:true});return true;
      }
      historyRefreshError();
      if(route.provider==='operator_widget'){
        for(const snapshot of new Set([currentDialog,page.dialog])){
        Object.assign(snapshot,{operator_account:latest.dialog.operator_account,crm_company_id:latest.dialog.crm_company_id,
          dialog_company_name:latest.dialog.dialog_company_name,company_status:latest.dialog.company_status,company_details:latest.dialog.company_details});
        }
        mountDialogCompany(latest.dialog);
      }else if(route.archive_read_only&&member?.role!=='owner'){
        paintArchiveCompany(latest.dialog);
        // Restore must use the same freshly authorized label, not the old list card.
        for(const snapshot of new Set([currentDialog,page.dialog])){
          if(latest.dialog.dialog_company_name) snapshot.dialog_company_name=latest.dialog.dialog_company_name;
          else delete snapshot.dialog_company_name;
        }
      }
      if(namesOnly){
        const follow=atBottom(chat),top=chat.scrollTop,anchor=follow?null:timelineViewportAnchor(chat);
        updateGroupParticipantPhones(page,latest,chat,route);
        patchDirectDialogNames(latest,page,chat);
        let placed=false;
        const activityChanged=retainAiActivity(page,latest);
        if(retainMoizvonki(page,latest)||activityChanged||Array.isArray(latest.shared_reminder_events)||Array.isArray(latest.internal_comments)||Array.isArray(latest.case_created_events)){
          retainInternalComments(page,latest);
          retainSharedReminderEvents(page,latest);
          retainCaseCreatedEvents(page,latest);
          placed=placeOperatorEvents(chat,page);
        }
        setTimelineScroll(chat,follow?(placed?chat.scrollHeight:top):timelineScrollTop(top,anchor),true);
        rememberDialogPage(route,page);
        return true;
      }
      reconcileGroupCopies(page,latest,chat,route);
      updateGroupParticipantPhones(page,latest,chat,route);
      patchDirectDialogNames(latest,page,chat);
      updateDeliveryEvidence(latest,route);
      updateAudioEvidence(latest,route);
      updateVisualEvidence(latest,route);
      const messageKeys=m=>[m.id,m.external_id].filter(Boolean).map(String),seen=new Set((currentPage.messages||[]).flatMap(messageKeys));
      const added=(latest.messages||[]).filter(m=>{const keys=messageKeys(m);if(!keys.length||keys.some(key=>seen.has(key)))return false;keys.forEach(key=>seen.add(key));return true;});
      const activityChanged=retainAiActivity(currentPage,latest);
      retainOperatorEvents(currentPage,latest);
      window.tenantChatSend?.reconcilePreview(chat,latest.messages||[]);
      if(Array.isArray(latest.group_read_targets))currentPage.group_read_targets=latest.group_read_targets;
      else delete currentPage.group_read_targets;
      if(!added.length){const follow=atBottom(chat),top=chat.scrollTop;if(Array.isArray(latest.moizvonki_calls)||Array.isArray(latest.operator_events)||Array.isArray(latest.shared_reminder_events)||Array.isArray(latest.internal_comments)||Array.isArray(latest.case_created_events)||activityChanged){const anchor=follow?null:timelineViewportAnchor(chat),placed=placeOperatorEvents(chat,currentPage);setTimelineScroll(chat,follow?chat.scrollHeight:timelineScrollTop(top,anchor),placed);}if(Object.prototype.hasOwnProperty.call(latest,'read_through_message_id'))currentPage.read_through_message_id=latest.read_through_message_id;else delete currentPage.read_through_message_id;currentPage.dialog=latest.dialog||currentPage.dialog;rememberDialogPage(route,currentPage);if(!suppressRead&&atBottom(chat))void markDialogReadIfVisible(currentPage);return true;}
      const follow=atBottom(chat),oldTop=chat.scrollTop,anchor=follow?null:timelineViewportAnchor(chat);
      const empty=chat.textContent.trim()===t('emptyHistory');if(empty)chat.replaceChildren();
      chat.insertAdjacentHTML('beforeend',dialogMessageMarkup(added,route));
      currentPage.messages=(currentPage.messages||[]).concat(added);const timelinePlaced=placeOperatorEvents(chat,currentPage);currentPage.dialog=latest.dialog||currentPage.dialog;if(Object.prototype.hasOwnProperty.call(latest,'read_through_message_id'))currentPage.read_through_message_id=latest.read_through_message_id;else delete currentPage.read_through_message_id;rememberDialogPage(route,currentPage);
      document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
      if(added.some(message=>message.direction==='incoming'))scheduleExistingDraftReview(currentPage);
      const newArticles=[...chat.querySelectorAll('[data-message-id]')].filter(node=>added.some(message=>String(message.id)===node.dataset.messageId));
      newArticles.forEach(node=>{node.classList.add('operator-message-enter');setTimeout(()=>node.classList.remove('operator-message-enter'),180);});
      if(follow){setTimelineScroll(chat,chat.scrollHeight,timelinePlaced);if(!suppressRead)void markDialogReadIfVisible(currentPage);}
      else {setTimelineScroll(chat,timelineScrollTop(oldTop,anchor),timelinePlaced);const button=$('operatorNewMessages');if(button)button.hidden=false;}
      return true;
    }catch(error){
      if(error.name==='AbortError'||serial!==historyUpdateSerial||version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial||page!==currentPage||!sameDialog(route,currentDialog))return;
      if(lifecycleUnavailable(error,route))return;
      historyRefreshError(error.message);
    }
  }
  async function refreshSentMessage(messageId){
    if(typeof messageId!=='string'||!messageId)return false;
    const route=currentDialog,version=epoch,revision=openRevision,external='connect:'+messageId;
    const selected=()=>version===epoch&&revision===openRevision&&currentPage&&!pendingDialogRoute&&inDialogsView()&&sameDialog(route,currentDialog);
    // Another incremental request may supersede the first read. Try once more
    // while the same dialog remains open and the accepted message is missing.
    for(let attempt=0;attempt<2&&selected()&&!(currentPage.messages||[]).some(message=>message.external_id===external);attempt++){
      await appendNewMessages(route,true);
    }
    return Boolean(selected()&&currentPage.messages?.some(message=>message.external_id===external));
  }
  const usableDialogName=(value,route)=>{
    const name=typeof value==='string'?value.trim():'';
    const lid=route?.provider==='connect'&&String(route.conversation_id).match(/^([1-9][0-9]{5,21})@lid$/);
    if(lid&&/^[+0-9(). -]+$/.test(name)&&name.replace(/\D/g,'')===lid[1])return '';
    return name&&name.length<=256&&!/@(?:s\.whatsapp\.net|c\.us|g\.us|lid)$/i.test(name)?name:'';
  };
  const safeName=row=>usableDialogName(row.customer_name,row);
  const verifiedDialogPhone=row=>{const phone=String(row?.phone||'').trim(),digits=phone.replace(/\D/g,'');return /^\+?[0-9 ()-]+$/.test(phone)&&digits.length>=7&&digits.length<=15?phone:'';};
  // Device contact details are presentation only and never change the route.
  const contactPhoneLookups=new Map();
  const contactPhoneKey=route=>`${epoch}:${contextKey('contact-phone',route)}:${route.lead_id}:${route.contact_source_revision||''}`;
  const contactDetails=route=>{if(route.archive_read_only||route.owner_overview_read_only||route.case_attachment||route.contact_identity_conflict)return null;const cached=contactPhoneLookups.get(contactPhoneKey(route));return cached&&(!cached.done||Date.now()<cached.retryAt)?cached:null;};
  const deviceDisplayPhone=route=>verifiedDialogPhone({phone:route.device_display_phone});
  const displayDialogPhone=route=>verifiedDialogPhone(route)||verifiedDialogPhone({phone:route.verified_split_phone})||deviceDisplayPhone(route)||contactDetails(route)?.phone||(!route.contact_identity_conflict&&!route.identity_conflict?verifiedDialogPhone({phone:route.manual_display_phone}):'');
  const phoneHiddenLabel=()=>({ru:'Скрыт',az:'Gizlidir',en:'Hidden'}[i18n.language]||'Hidden');
  const dialogPhoneLabel=route=>displayDialogPhone(route)||(contactDetails(route)?.phoneHidden?phoneHiddenLabel():'');
  const phoneUnavailable=()=>dialogPhoneLabel(currentDialog);
  const isDialogGroup=route=>route.customer_kind==='group'||route.conversation_kind==='group';
  const hasContactName=route=>{
    const name=safeName(route);
    return Boolean(usableDialogName(route.manual_display_name,route)||(name&&!['whatsapp contact','контакт whatsapp','whatsapp kontaktı'].includes(name.toLowerCase())&&!/^[+0-9(). -]+$/.test(name)));
  };
  const canLookupContact=route=>route?.provider==='connect'&&!isDialogGroup(route)
    &&!route.archive_read_only&&!route.owner_overview_read_only&&!route.case_attachment&&!route.contact_identity_conflict
    &&!((verifiedDialogPhone(route)||deviceDisplayPhone(route))&&hasContactName(route))
    &&/^[1-9][0-9]{5,21}@lid$/.test(route.conversation_id||'');
  const canLookupRowContact=route=>canLookupContact(route)&&/^[a-f0-9]{64}$/.test(route.contact_source_revision||'');
  const inDialogsView=()=>hasRight('dialogs')&&(embeddedConversation
    ?embeddedConversation.host.getClientRects().length>0
    :$('view-dialogs')?.classList.contains('active'));
  function lookupContactDetails(route,fromList=false){
    let entry=contactDetails(route);
    if(entry){if(!fromList)entry.fromList=false;return entry.flight;}
    const key=contactPhoneKey(route),owner=identity(member);
    entry={retryAt:0,done:false,phone:'',name:'',fromList,controller:new AbortController()};
    contactPhoneLookups.delete(key);
    if(contactPhoneLookups.size>=64){
      for(const [old,cached] of contactPhoneLookups)if(cached.done){contactPhoneLookups.delete(old);break;}
    }
    contactPhoneLookups.set(key,entry);
    const query=historyQuery(route);
    if(route.contact_source_revision)query.set('contact_source_revision',route.contact_source_revision);
    entry.flight=rawApi(endpoint+'dialogs/contact-phone?'+query,{signal:entry.controller.signal}, {optionalScopedRead:true}).then(({result})=>{
      if(entry.controller.signal.aborted||key!==contactPhoneKey(route)||owner!==identity(member)||!hasRight('dialogs')||result?.display_only!==true||!['available','hidden'].includes(result.status)||result.provider!=='connect'||!sameDialog(result,route))return;
      if(route.contact_source_revision&&result.contact_source_revision!==route.contact_source_revision)return;
      if(/^\+[1-9][0-9]{6,14}$/.test(result.phone||''))entry.phone=result.phone;
      entry.phoneHidden=result.status==='hidden'&&!entry.phone;
      entry.name=usableDialogName(result.display_name,route);
    }).catch(()=>{}).finally(()=>{
      entry.retryAt=Date.now()+(fromList&&!entry.phone&&!entry.name?120000:30000);
      entry.done=true;
    });
    return entry.flight;
  }
  function abortContactLookup(key,entry){
    if(entry?.done||!entry)return;
    if(contactPhoneLookups.get(key)===entry)contactPhoneLookups.delete(key);
    entry.controller.abort();
  }
  function clearContactLookups(){
    stopRowContacts();
    for(const [key,entry] of contactPhoneLookups)abortContactLookup(key,entry);
    contactPhoneLookups.clear();
  }
  function updateRowContact(route){
    if(!inDialogsView())return;
    const index=rows.findIndex(row=>sameDialog(row,route)&&canLookupContact(row)&&contactPhoneKey(row)===contactPhoneKey(route));
    if(index<0)return;
    const card=$('operatorRows')?.querySelector(`[data-open-operator="${index}"]`);
    const title=card?.querySelector('.operator-row-title'),subtitle=card?.querySelector('.operator-row-sub');
    if(title)title.textContent=visualDialogTitle(rows[index]);
    if(subtitle)subtitle.textContent=dialogRowSubtitle(rows[index]);
  }
  let contactRowObserver;
  const contactRowQueue=new Map(),contactRowActive=new Map(),contactRowStarts=[];
  const rowContactView=()=>!document.hidden&&inDialogsView()
    &&!(window.matchMedia?.('(max-width:900px)')?.matches&&$('operatorDialogs')?.dataset.conversationOpen==='true');
  const rowContactVisible=button=>{
    if(!button.isConnected||!rowContactView()||!button.getClientRects().length)return false;
    const rect=button.getBoundingClientRect();
    if(!(rect.bottom>0&&rect.right>0&&rect.top<window.innerHeight&&rect.left<window.innerWidth))return false;
    // The desktop list scrolls internally; the mobile wrapper can use display:contents.
    // Fall back to the rows container when the wrapper has no own box.
    const scroller=operatorListScroller(),clip=(scroller?.getClientRects().length?scroller:$('operatorRows'))?.getBoundingClientRect();
    return !clip||rect.bottom>clip.top&&rect.right>clip.left&&rect.top<clip.bottom&&rect.left<clip.right;
  };
  function cancelRowContact(button){
    const active=contactRowActive.get(button);
    if(active?.entry?.fromList)abortContactLookup(active.key,active.entry);
  }
  function stopRowContacts(){
    contactRowObserver?.disconnect();
    contactRowObserver=null;
    contactRowQueue.clear();
    for(const button of contactRowActive.keys())cancelRowContact(button);
  }
  function pumpRowContacts(){
    const now=Date.now();
    while(contactRowStarts.length&&now-contactRowStarts[0]>=15000)contactRowStarts.shift();
    while(contactRowActive.size<2&&contactRowQueue.size&&contactRowStarts.length<8){
      const [button,route]=contactRowQueue.entries().next().value;
      contactRowQueue.delete(button);
      if(!rowContactVisible(button)||!sameDialog(rows[Number(button.dataset.openOperator)],route)||contactPhoneKey(rows[Number(button.dataset.openOperator)])!==contactPhoneKey(route)||contactDetails(route))continue;
      const key=contactPhoneKey(route);
      contactRowStarts.push(now);
      const flight=lookupContactDetails(route,true),entry=contactDetails(route);
      contactRowActive.set(button,{key,entry});
      flight.then(()=>{
        if(!entry.controller.signal.aborted&&key===contactPhoneKey(route)&&rowContactVisible(button))updateRowContact(route);
      }).finally(()=>{
        contactRowActive.delete(button);
        pumpRowContacts();
      });
    }
  }
  function hydrateRowContacts(){
    // Preserve an already-started exact-route lookup when opening that conversation.
    const selected=currentDialog&&contactDetails(currentDialog);
    if(selected&&!selected.done)selected.fromList=false;
    stopRowContacts();
    if(!rowContactView()||!('IntersectionObserver' in window))return;
    const observer=new IntersectionObserver(entries=>{
      if(contactRowObserver!==observer)return;
      for(const entry of entries){
        const button=entry.target,row=rows[Number(button.dataset.openOperator)];
        if(entry.isIntersecting&&rowContactVisible(button)&&canLookupRowContact(row)&&!contactDetails(row))contactRowQueue.set(button,row);
        else if(!entry.isIntersecting){contactRowQueue.delete(button);cancelRowContact(button);}
      }
      pumpRowContacts();
    });
    contactRowObserver=observer;
    for(const button of $('operatorRows').querySelectorAll('[data-open-operator]')){
      const row=rows[Number(button.dataset.openOperator)];
      if(canLookupRowContact(row)&&!contactDetails(row))observer.observe(button);
    }
  }
  function hydrateContactDetails(route,head){
    if(!canLookupContact(route))return;
    const key=contactPhoneKey(route),revision=openRevision;
    lookupContactDetails(route).then(()=>{
      if(key!==contactPhoneKey(route)||revision!==openRevision||!inDialogsView()||!sameDialog(route,currentDialog)||!head.isConnected||head!==$('operatorConversationHeader'))return;
      const phone=visualDialogPhone(currentDialog);
      for(const label of [head.querySelector('[data-header-phone]'),$('operatorClientCard')?.querySelector('[data-panel-phone]')])if(label)label.textContent=phone;
      const title=$('operatorDialogTitleText');if(title)title.textContent=conversationHeaderName(currentDialog);
      const manualForm=$('operatorManualDisplayPhone');if(manualForm)manualForm.hidden=!canEditManualPhone(currentDialog);
      const panelName=$('operatorClientCard')?.querySelector('[data-panel-name]');if(panelName)panelName.textContent=visualDialogTitle(currentDialog);
      updateRowContact(route);
    });
  }
  const dialogTitle=row=>{
    const known=safeName(row);
    if(isDialogGroup(row))return known||t('whatsappGroup');
    if(row.provider!=='connect')return known||row.phone||t('whatsappContact');
    return usableDialogName(row.manual_display_name,row)||(hasContactName(row)?known:'')||contactDetails(row)?.name||displayDialogPhone(row)||t('whatsappContact');
  };
  // A combined-card label is presentation only; physical identities and their editors stay exact.
  const hasMergeDisplay=row=>member?.role==='owner'&&row?.provider==='connect'&&!!row.history_merge_id&&!isDialogGroup(row)&&!row.case_attachment;
  const mergeDisplayName=row=>hasMergeDisplay(row)?usableDialogName(row.history_merge_display_name,row):'';
  const mergeDisplayPhone=row=>hasMergeDisplay(row)?verifiedDialogPhone({phone:row.history_merge_display_phone}):'';
  const visualDialogTitle=row=>mergeDisplayName(row)||dialogTitle(row);
  const conversationHeaderName=row=>{
    const name=visualDialogTitle(row),session=embeddedConversation;
    return session?.headerName&&sameDialog(session.route,row)?session.headerName(row,name)||name:name;
  };
  const visualDialogPhone=row=>mergeDisplayPhone(row)||dialogPhoneLabel(row);
  const dialogIdentity=row=>isDialogGroup(row)?(row.group_participant_count?`${row.group_participant_count} · ${t('participants')}`:''):dialogPhoneLabel(row);
  const dialogRowSubtitle=row=>{const identity=mergeDisplayPhone(row)||dialogIdentity(row);return !isDialogGroup(row)&&identity===visualDialogTitle(row)?'':identity;};
  const avatarUrl=row=>'/api/platform/ai/dialogs/avatar?'+new URLSearchParams({provider:row.provider||'connect',lead_id:String(row.lead_id||''),channel_id:String(row.channel_id||''),conversation_id:String(row.conversation_id||'')});
  const avatarAttempts=new Set(),avatarReady=new Map(),avatarRetryAfter=new Map(),avatarQueue=[];let avatarActive=0,avatarObserver;
  const avatarMarkup=row=>{
    if(row.archive_read_only||row.provider!=='connect'||!['','available'].includes(row.avatar_status||''))return '';
    const url=avatarUrl(row),key=identity(member)+':'+url;
    return `<img class="operator-row-avatar-image" ${(avatarReady.get(key)||0)>Date.now()?`src="${esc(url)}"`:`data-avatar-src="${esc(url)}"`} alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">`;
  };
  function hydrateAvatars(){
    const currentImages=url=>[...document.querySelectorAll('[data-avatar-src]')].filter(node=>node.dataset.avatarSrc===url);
    const pump=()=>{
      while(avatarActive<2&&avatarQueue.length){
        const {image,key,url,version}=avatarQueue.shift();
        if(version!==epoch)continue;
        if(!image.isConnected&&!currentImages(url).length){avatarAttempts.delete(key);continue;}
        avatarActive++;
        const probe=new Image(),done=()=>{avatarActive--;pump();};
        probe.onload=()=>{
          if(version===epoch){
            avatarAttempts.delete(key);
            avatarRetryAfter.delete(key);
            avatarReady.set(key,Date.now()+55*60*1000);
            for(const node of currentImages(url)){node.src=url;delete node.dataset.avatarSrc;}
          }
          done();
        };
        probe.onerror=()=>{
          if(version===epoch){
            avatarAttempts.delete(key);
            // Retry on the next list refresh after a brief cooldown. The
            // server keeps its longer cache for confirmed missing photos.
            avatarRetryAfter.set(key,Date.now()+30000);
            for(const node of currentImages(url))node.remove();
          }
          done();
        };
        probe.src=url;
      }
    };
    const enqueue=image=>{
      const url=image.dataset.avatarSrc,key=identity(member)+':'+url;
      if(!url||avatarAttempts.has(key)||(avatarRetryAfter.get(key)||0)>Date.now())return;
      avatarAttempts.add(key);avatarQueue.push({image,key,url,version:epoch});pump();
    };
    const images=[...document.querySelectorAll('[data-avatar-src]')];avatarObserver?.disconnect();
    if(!('IntersectionObserver' in window)){images.slice(0,8).forEach(enqueue);return;}
    avatarObserver=new IntersectionObserver(entries=>{for(const entry of entries)if(entry.isIntersecting){avatarObserver.unobserve(entry.target);const image=entry.target.querySelector('[data-avatar-src]');if(image)enqueue(image);}}, {rootMargin:'40px'});
    images.forEach(image=>avatarObserver.observe(image.parentElement));
  }

  function dialogueHeaderIdentity(route,{name=conversationHeaderName(route),phone=visualDialogPhone(route),interactive=false,showAvatar=false}={}){
    const group=isDialogGroup(route),session=embeddedConversation;
    const channel=session?.headerSource&&sameDialog(session.route,route)?session.headerSource(route):(route.channel_name||'');
    const avatar=`<span class="operator-row-avatar operator-header-avatar" aria-hidden="true">${group?'◉':esc(name.slice(0,1).toLocaleUpperCase())}${showAvatar?avatarMarkup(route):''}</span>`;
    const label=esc(clientCardText('title'));
    const avatarControl=interactive?`<button type="button" id="operatorClientCardOpen" title="${label}" aria-label="${label}" aria-controls="operatorClientCard" aria-expanded="false">${avatar}</button>`:avatar;
    const title=interactive?`<button type="button" id="operatorDialogTitleText" class="operator-dialog-title-text" aria-controls="operatorClientCard" aria-expanded="false" data-user-content>${esc(name)}</button>`:`<span class="operator-dialog-title-text" data-user-content>${esc(name)}</span>`+(window.tenantCompanyPriorityBadge?.(route.new_companies)||'');
    return `<div class="operator-dialog-head-row"><div class="operator-dialog-head-main">
      ${avatarControl}<div class="operator-dialog-head-identity">
        <div ${interactive?'id="operatorDialogTitleSlot"':''} class="operator-dialog-title operator-dialog-title-slot" role="heading" aria-level="2">${title}</div>
        <div class="operator-header-meta" data-header-meta>
          ${!group&&(phone||interactive)?`<span class="operator-client-phone" data-header-phone data-user-content>${esc(phone)}</span>`:''}
          ${!group&&channel&&(phone||interactive)?'<span aria-hidden="true">·</span>':''}
          ${channel?`<span class="operator-client-source" title="${esc(channel)}" data-user-content>${esc(channel)}</span>`:''}
          <span ${interactive?'id="operatorDialogCompanyName"':''} class="operator-dialog-company-name" data-header-company data-user-content hidden></span>
        </div>
      </div>
    </div></div>`;
  }
  function renderHistoryHeader(host,route,identityOptions){
    host.innerHTML=`<div class="operator-conversation-head-copy">${dialogueHeaderIdentity(route,identityOptions)}</div>`;
    hydrateAvatars();
  }

  const sharedMessageCopy=()=>({
    ru:{contact:'Контакт',location:'Геолокация',map:'Открыть на карте'},
    az:{contact:'Kontakt',location:'Məkan',map:'Xəritədə aç'},
    en:{contact:'Contact',location:'Location',map:'Open in Maps'}
  })[i18n.language]||{contact:'Contact',location:'Location',map:'Open in Maps'};
  const dialogPreview=row=>{const kind=String(row.last_message_type||'').toLowerCase();if(kind&&kind!=='text'){if(kind==='contact'||kind==='location')return sharedMessageCopy()[kind];if(kind==='call_missed')return missedCallLabel(false);if(kind==='call_rejected')return rejectedCallLabel(false);if(kind==='call_invalidated')return invalidatedCallLabel(false);if(kind==='call_observed')return observedCallLabel(false);if(kind==='image')return t('photo');if(['audio','voice','ptt','voice_message'].includes(kind))return t('voiceMessage');if(kind==='video')return t('video');return t('file');}return String(row.last_message_preview||row.last_message_text||row.last_message||'').replace(/\s+/g,' ').trim().slice(0,160);};
  function lifecycleBadge(route){
    if(!route?.lifecycle_enabled||(route.lifecycle?.state==='waiting'&&route.lifecycle.has_inbound===false))return '';
    const state=route.lifecycle?.state,labels={waiting:{ru:'Новый',az:'Yeni',en:'New'},accepted:{ru:'Принят',az:'Qəbul edilib',en:'Accepted'},closed:{ru:'Завершён',az:'Tamamlanıb',en:'Completed'},dismissed:{ru:'Не требует ответа',az:'Cavab tələb etmir',en:'No reply needed'}};
    const label=labels[state]?.[i18n.language]||labels[state]?.en;
    return label?`<span class="operator-lifecycle-badge" data-lifecycle-state="${esc(state)}">${esc(label)}</span>`:'';
  }
  // Presentation only: retain all authorized history routes, but never offer a
  // disabled channel as a reply source. Lifecycle actions stay route-scoped.
  const activeGroupSources=row=>(row?.group_sources||[]).filter(source=>source.channel_active!==false);
  function groupOpeningSource(route){
    const source=route?.group_reply_source;
    return route?.provider==='connect'&&source?.provider==='connect'
      &&source.conversation_id===route.conversation_id&&source.channel_id&&source.lead_id
      &&!sameDialog(source,route)?source:null;
  }
  function cardLifecycleBadge(row){
    if(queueMode()!=='all')return '';
    if(row.lifecycle?.group_work?.left)return lifecycleBadge(row);
    if(row.group_active_operators?.length)return lifecycleBadge({lifecycle_enabled:true,lifecycle:{state:'accepted'}});
    if(!row.group_sources?.length)return lifecycleBadge(row);
    const sources=activeGroupSources(row);
    if(row.lifecycle?.group_work?.role)return lifecycleBadge(row);
    const route=['waiting','accepted','closed','dismissed'].map(state=>sources.find(source=>source.lifecycle_enabled&&source.lifecycle?.state===state&&!(state==='waiting'&&source.lifecycle.has_inbound===false))).find(Boolean);
    return lifecycleBadge(route);
  }
  function formatDialogListTime(value,context=messageDayContext()){
    return messageDayLabel(messageDay(value),context);
  }
  function isSelectedMergeCard(row){
    if(!row?.history_merge_id||!currentDialog?.history_merge_id)return false;
    const readRoutes=historyMergeReadRoutes(currentDialog);
    if(readRoutes.length)return ((!!row.history_merge_certificate&&row.history_merge_certificate===currentDialog.history_merge_certificate)||
      row.history_merge_id===historyMergeId(currentPage))&&readRoutes.some(source=>sameDialog(source,row));
    return row.history_merge_id===historyMergeId(currentPage)&&historyMergeActionRoutes(currentDialog).some(source=>sameDialog(source,row));
  }
  function widgetCompany(route){
    if(route?.provider!=='operator_widget'||!route.operator_account)return '';
    return route.crm_company_id ? route.dialog_company_name : clientCardText('company')+' (Operator) · '+route.operator_account;
  }
  function companyLabelMarkup(name){
    return name?`<span class="operator-row-context"><span class="operator-state operator-row-company" title="${esc(name)}" data-user-content>${esc(name)}</span></span>`:'';
  }
  function updateOpenCompanyLabel({route,name}){
    if(!sameDialog(route,currentDialog)||pendingDialogRoute||searchValue($('operatorSearch')).trim())return;
    const owner=member?.role==='owner';
    if(!owner&&capabilities.dialog_company_binding!==true)return;
    const index=rows.findIndex(row=>{
      const sources=row.group_sources||[row];
      // The full list resolves multi-source cards and read-only rows on the server.
      return sources.length===1&&sameDialog(route,sources[0])&&!row.colleague_read_only&&
        (owner||[row,sources[0]].every(source=>!source.archive_read_only&&!source.owner_overview_read_only&&!source.search_overview_read_only));
    });
    if(index<0)return;
    const body=$('operatorRows').querySelector(`[data-open-operator="${index}"] .operator-row-body`);
    if(!body)return;
    rows[index].dialog_company_name=name;
    const existing=body.querySelector('.operator-row-company');
    if(existing){
      if(name){existing.textContent=name;existing.title=name;}
      else existing.parentElement.remove();
    }else if(name)body.querySelector('.operator-row-meta')?.insertAdjacentHTML('afterend',companyLabelMarkup(name));
  }
  const rowPaints=new WeakMap(),rowKeys=new WeakMap();
  const invalidateRowPaints=records=>{
    for(const {target} of records){
      const element=target.nodeType===1?target:target.parentElement;
      const row=element?.closest?.('[data-open-operator]');
      if(row)rowPaints.delete(row);
    }
  };
  const rowPaintObserver=window.MutationObserver?.prototype?.takeRecords?new MutationObserver(invalidateRowPaints):null;
  const dialogSourceIcons={
    connect:'<path d="M20 11a8 8 0 0 1-12 7l-4 1 1-4a8 8 0 1 1 15-4Z"/><path d="m9 8-1 1c0 3 3 6 6 6l1-1-2-2-1 1-2-2 1-1Z"/>',
    tiktok:'<path d="M14 4v12a4 4 0 1 1-4-4m4-8a5 5 0 0 0 6 5"/>',
    instagram:'<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><path d="M17 7h.01"/>',
    operator_widget:'<path d="M4 5h16v11H9l-5 4Z"/><path d="M8 10h8"/>',
    kommo:'<path d="M4 6h16v12H4Z"/><circle cx="9" cy="11" r="2"/><path d="M7 15h4m3-5h3m-3 4h3"/>'
  };
  function dialogSourceIcon(source){
    if(!dialogueSources.includes(source))return '';
    const label=esc({connect:'WhatsApp',tiktok:'TikTok',instagram:'Instagram',operator_widget:sourceFilterCopy()[2],kommo:'Kommo'}[source]);
    return `<svg class="operator-row-source-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" role="img" aria-label="${label}"><title>${label}</title>${dialogSourceIcons[source]}</svg>`;
  }
  function dialogRowContent({name,source,identityText,timeText,avatar,lifecycle,unread,companyName,sourceLabel,preview,pendingMissedCall,needsEmployee=false,extraStatus=''}) {
    const previewMarkup=preview?`<span class="operator-row-preview${pendingMissedCall?' operator-row-preview-missed-pending':''}" data-user-content>${esc(preview)}</span>`:'';
    return `<span class="operator-row-avatar" aria-hidden="true">${avatar}</span>
        <span class="operator-row-body">
          <span class="operator-row-copy"><span class="operator-row-heading">${dialogSourceIcon(source)}<span class="operator-row-title" data-user-content>${esc(name)}</span></span><span class="operator-row-sub" data-user-content>${esc(identityText)}</span></span>
          <span class="operator-row-meta"><span class="operator-row-indicators">${lifecycle}${unread?`<span class="operator-unread-count" aria-label="${unread} ${esc(({ru:'непрочитанных',az:'oxunmamış',en:'unread'})[i18n.language]||'unread')}" title="${unread}">${unread>99?'99+':unread}</span>`:''}</span>${timeText?`<time class="operator-row-time">${esc(timeText)}</time>`:''}</span>
          ${companyLabelMarkup(companyName)}
          ${sourceLabel?`<span class="operator-row-preview">${esc(sourceLabel)}</span>`:''}
          ${previewMarkup}
          ${needsEmployee===true?`<span class="operator-needs-employee" data-needs-employee>${esc(({ru:'Нужен сотрудник',az:'Əməkdaş tələb olunur',en:'Employee needed'})[i18n.language]||'Employee needed')}</span>`:''}
          ${extraStatus}
        </span>`;
  }

  function listSourceOptions(){
    const channel=$('operatorChannel')?.value,work=ownerWorkFilter();
    const common=!embeddedConversation&&!colleagueId()&&!channel&&!$('operatorAgent')?.value&&!$('operatorState')?.value;
    const notice=capabilities.instagram_inbox,zernio=capabilities.tiktok_zernio_read;
    return {work,notice,zernioOptions:zernio,
      instagram:common&&(!work||work==='own-work')&&sourceAllows('instagram')?notice:null,
      zernio:common&&!work&&zernio?.dialogs&&sourceAllows('tiktok')?zernio.source_id:null};
  }
  function syncNativeDialogSources(){
    const {work,notice,instagram,zernio,zernioOptions}=listSourceOptions();
    const search=searchValue($('operatorSearch')).trim(),queue=queueMode(),age=effectiveCompanyAge(),unread=unreadQueue(),scope=listSelection();
    window.tenantInstagramDialogs?.mount(member,instagram,search,queue,work==='own-work',!embeddedConversation&&!colleagueId()&&notice,age,false,unread,scope,epoch);
    window.tenantZernioTrial?.mount(member,zernio,search,{staff:zernioOptions?.staff_read===true,queue,companyAge:age,unreadOnly:unread,projectionScope:scope});
  }

  // Rows contain static markup only. Reconcile their fields in place so a
  // timestamp, badge or sort-position change never reloads an avatar or
  // detaches the control the employee is about to click.
  function patchDialogRow(node,fresh,root=true){
    if(node.isEqualNode(fresh))return;
    if(node.nodeType!==1){if(node.nodeValue!==fresh.nodeValue)node.nodeValue=fresh.nodeValue;return;}
    for(const attr of [...node.attributes])if(!(root&&attr.name==='style')&&!fresh.hasAttribute(attr.name))node.removeAttribute(attr.name);
    for(const attr of fresh.attributes)if(node.getAttribute(attr.name)!==attr.value)node.setAttribute(attr.name,attr.value);
    const key=child=>child.nodeType===1?`${child.localName}:${child.classList[0]||''}`:String(child.nodeType);
    const existing=[...node.childNodes],kept=new Set();
    let cursor=node.firstChild;
    for(const child of [...fresh.childNodes]){
      const match=existing.find(candidate=>!kept.has(candidate)&&key(candidate)===key(child));
      const next=match||child;
      if(match)patchDialogRow(match,child,false);
      if(next===cursor)cursor=cursor.nextSibling;
      else node.insertBefore(next,cursor);
      kept.add(next);
    }
    for(const child of existing)if(!kept.has(child))child.remove();
  }
  function sortDialogRows(){
    const host=$('operatorRows');if(!host)return;
    const cards=[...host.querySelectorAll('button.operator-row[data-list-message-at]')];
    const mixed=cards.some(card=>!card.hasAttribute('data-open-operator'));
    if(!mixed){for(const card of cards)if(card.style.order)card.style.removeProperty('order');return;}
    cards.sort((a,b)=>(Date.parse(b.dataset.listMessageAt)||0)-(Date.parse(a.dataset.listMessageAt)||0))
      .forEach((card,index)=>{if(card.style.order!==String(index))card.style.order=String(index);});
  }
  function renderRows(groupsPending=false,incremental=true){
    syncListVisibility();
    const dayContext=messageDayContext();
    const host=$('operatorRows'),markup=rows.map((row,index)=>{
      const companyName=row.provider==='operator_widget'?widgetCompany(row):
        (member?.role==='owner'||capabilities.dialog_company_binding===true)?row.dialog_company_name:'';
      const name=visualDialogTitle(row),preview=dialogPreview(row);
      const selected=isSelectedMergeCard(row)||sameDialog(currentDialog,row.group_reply_source)
        ||row.verified_split_routes?.some(source=>sameDialog(currentDialog,source))
        ||(row.group_sources||[row]).some(source=>sameDialog(currentDialog,source))
        ||(!window.tenantZernioTrial?.hasActiveChat()&&selectedDialogOwner===identity(member)&&sameDialog(selectedDialog,row));
      const unread=(row.verified_split_routes||[row]).reduce((sum,source)=>sum+Math.max(0,Number(source.unread_count)||0),0);
      const identityText=dialogRowSubtitle(row),timeText=formatDialogListTime(row.last_message_at,dayContext);
      const pendingMissedCall=String(row.last_message_type||'').toLowerCase()==='call_missed'&&(
        row.provider==='connect'&&row.lifecycle_enabled
          ?row.lifecycle?.state!=='accepted'&&row.missed_call_pending===true
          :unread>0);
      const lifecycle=cardLifecycleBadge(row);
      const needsEmployee=row.state==='human'&&
        ['trigger_reply_sent_then_handoff','customer_requested_manager','customer_dissatisfied'].includes(row.reason)&&
        !['closed','dismissed'].includes(row.lifecycle?.state);
      const avatar=(row.customer_kind==='group'?'◉':esc(name.slice(0,1).toLocaleUpperCase()))+(row.colleague_read_only?'':avatarMarkup(row));
      const extraStatus=capabilities.dialog_company_binding===true?'':`<span class="operator-state operator-row-status" data-state="${esc(row.agent_status||row.display_state)}">${esc(agentModeLabel(row))}</span>`;

      return `<button type="button" role="option" class="operator-row" data-list-message-at="${esc(row.last_message_at||'')}" aria-selected="${selected?'true':'false'}" data-open-operator="${index}">
        ${dialogRowContent({name,source:row.provider,identityText,timeText,avatar,lifecycle,unread,companyName,preview,pendingMissedCall,needsEmployee,
          sourceLabel:row.provider==='operator_widget'?row.channel_name:'',extraStatus})}
        ${window.tenantCompanyPriorityBadge?.(row.new_companies)||''}
      </button>`;
    });
    if(rowPaintObserver){invalidateRowPaints(rowPaintObserver.takeRecords());rowPaintObserver.disconnect();}
    const previous=incremental&&rowPaintObserver?[...host.querySelectorAll(':scope > [data-open-operator]')]:[];
    if(markup.length&&previous.length){
      const byKey=new Map(previous.map(node=>[rowKeys.get(node),node])),kept=new Set();
      let cursor=host.firstChild;
      markup.forEach((html,i)=>{
        const key=dialogListKey(rows[i]);
        let node=byKey.get(key);
        const paint=node&&rowPaints.get(node);
        if(!node||paint?.html!==html){
          const template=document.createElement('template');template.innerHTML=html;
          const fresh=template.content.firstElementChild;
            if(node)patchDialogRow(node,fresh);
            else node=fresh;
          rowPaints.set(node,{key,html});
        }
        kept.add(node);
        if(node===cursor)cursor=cursor.nextSibling;
        else host.insertBefore(node,cursor);
      });
      for(const node of previous)if(!kept.has(node))node.remove();
      for(const node of host.querySelectorAll(':scope > .operator-conversation-placeholder'))node.remove();
    }else{
      const nativeMarkup=markup.join('')||`<p class="operator-conversation-placeholder" ${groupsPending?'':'data-empty-dialog-list'}>${t(groupsPending?'dialogGroupsPending':'empty')}</p>`;
      const externalRows=[...host.querySelectorAll(':scope > :is([data-zernio-trial-rows],[data-instagram-dialog-rows])')];
      if(externalRows.length){
        // Preserve live adapter rows; detaching even the same nodes loses an in-flight click.
        for(const node of [...host.childNodes])if(!externalRows.includes(node))node.remove();
        externalRows[0].insertAdjacentHTML('beforebegin',nativeMarkup);
      }else host.innerHTML=nativeMarkup;
    }
    for(const node of host.querySelectorAll(':scope > [data-open-operator]')){
      const i=Number(node.dataset.openOperator);
      rowKeys.set(node,dialogListKey(rows[i]));
      if(!rowPaints.has(node))rowPaints.set(node,{key:dialogListKey(rows[i]),html:markup[i]});
    }
    rowPaintObserver?.observe(host,{subtree:true,childList:true,attributes:true,characterData:true});
    if(inDialogsView()&&!document.hidden)syncNativeDialogSources();
    sortDialogRows();
    syncListVisibility();
    if(!colleagueId()){
      hydrateAvatars();
      hydrateRowContacts();
      window.tenantSharedReminders?.markRows(rows.map(row=>row.group_sources?.length?activeGroupSources(row):[row]));
    }
    renderComposerSourcePicker();$('operatorMore').hidden=listConcealed||nextOffset===null;$('operatorMore').textContent=t('more');operatorListScroller().scrollTop=listScrollTop;
    $('operatorRows').querySelectorAll('[data-open-operator]').forEach(button=>button.onclick=()=>{
      const row=rows[Number(button.dataset.openOperator)];if(!row)return;
      const selectedSplit=row.verified_split_routes?.find(source=>sameDialog(source,currentDialog));
      if(selectedSplit)return void openDialog(selectedSplit,false,'',{userOpened:true});
      const sources=activeGroupSources(row);
      if(isSelectedMergeCard(row))return void openDialog(currentDialog,true,'',{suppressRead:true,revalidateAccess:true});
      const preferCard=ownerOverviewMode()||row.search_overview_read_only||sources.some(source=>source.archive_read_only);
      const ownSource=sources.find(source=>sameDialog(source,row.group_reply_source));
      openDialog(ownSource||(row.lifecycle?.group_work?.role?row:null)||sources.find(source=>sameDialog(source,currentDialog))
        ||(preferCard&&sources.find(source=>sameDialog(source,row)))||sources[0]||row,false,'',{userOpened:true,preferGroupSource:true});
    });
    if(currentDialog)renderHistoryMergeReadPicker();
  }
  function updateSelectedDialogRows(){
    const host=$('operatorRows');if(!host)return;
    host.querySelector('[aria-selected="true"]')?.setAttribute('aria-selected','false');
    const index=rows.findIndex(row=>isSelectedMergeCard(row)||sameDialog(currentDialog,row.group_reply_source)
      ||row.verified_split_routes?.some(source=>sameDialog(currentDialog,source))
      ||(row.group_sources||[row]).some(source=>sameDialog(currentDialog,source))
      ||(!window.tenantZernioTrial?.hasActiveChat()&&selectedDialogOwner===identity(member)&&sameDialog(selectedDialog,row)));
    if(index>=0)host.querySelector(`[data-open-operator="${index}"]`)?.setAttribute('aria-selected','true');
  }
  const historyQuery=route=>new URLSearchParams({provider:route.provider||'connect',lead_id:route.lead_id,channel_id:route.channel_id||'',conversation_id:route.conversation_id||'',...(route.source_message_id?{anchor:route.source_message_id}:{})});
  function dialogueHistoryQuery(route){
    const query=historyQuery(route);
    if(route.search_overview_read_only===true&&!route.case_attachment&&route.provider==='connect'&&member?.tenant_id&&member?.telegram_id){
      query.set('search_overview','1');query.set('search',String(route.search_overview_query||searchValue($('operatorSearch'))).trim());
      query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
    }
    if(ownerOverviewMode()&&!(embeddedConversation?.supportCase&&route.search_overview_read_only)&&!route.case_attachment&&route.provider==='connect'&&route.channel_id&&route.conversation_id&&member?.tenant_id&&member?.telegram_id){
      query.set('owner_overview','1');query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
    }
    return query;
  }
  function timelineHistoryQuery(route,knownPage=null,groupWorkRefresh=false){
    const query=dialogueHistoryQuery(route);
    if(!route.case_attachment&&!route.source_message_id){query.set('compact_history','1');query.set('defer_delivery_status','1');}
    if(groupWorkRefresh)query.set('group_work_refresh','1');
    if(!route.case_attachment&&!route.source_message_id&&member?.tenant_id&&member?.telegram_id){
      query.set('internal_comments','1');
      query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
    }
    if(route.provider==='connect'&&route.channel_id&&route.conversation_id&&!route.source_message_id&&member?.tenant_id&&member?.telegram_id){
      if(!route.case_attachment){
        query.set('paired_history','1');query.set('paired_history_redirect','1');
      }
      if(!route.case_attachment)query.set('shared_reminder_events','1');
      if(!(knownPage?.operatorEventsRetryAt>Date.now())){
        query.set('operator_events','1');
        if(Number.isSafeInteger(knownPage?.operator_events_revision))query.set('operator_events_revision',knownPage.operator_events_revision);
      }
      if(query.has('operator_events')||query.has('shared_reminder_events')){
        query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
      }
    }
    return query;
  }
  const timelineStamp=value=>Date.parse(value||'');
  const validOperatorEvent=event=>typeof event?.id==='string'&&!!event.id&&['accept','start','reopen','transfer','takeover','no_reply','close','join_group','leave_group','transfer_group','case_created'].includes(event.kind)&&typeof event.at==='string'&&Number.isFinite(timelineStamp(event.at));
  const operatorEventOrder=(a,b)=>timelineStamp(a.at)-timelineStamp(b.at)||a.at.localeCompare(b.at)||a.id.localeCompare(b.id);
  const OPERATOR_TIMELINE_LIMIT=180;
  function noteOperatorEventOmission(page,at){
    if(typeof at==='string'&&Number.isFinite(timelineStamp(at))&&
       (!page.operator_events_omitted_at||timelineStamp(at)>timelineStamp(page.operator_events_omitted_at)))page.operator_events_omitted_at=at;
  }
  function boundedOperatorEvents(page,items){
    const ordered=[...new Map(items.filter(validOperatorEvent).map(event=>[event.id,event])).values()].sort(operatorEventOrder);
    if(ordered.length>OPERATOR_TIMELINE_LIMIT)noteOperatorEventOmission(page,ordered[ordered.length-OPERATOR_TIMELINE_LIMIT].at);
    return ordered.slice(-OPERATOR_TIMELINE_LIMIT);
  }
  const SHARED_REMINDER_TIMELINE_LIMIT=100;
  function retainSharedReminderEvents(page,fresh){
    if(!Array.isArray(fresh.shared_reminder_events))return;
    const events=fresh.shared_reminder_events.filter(event=>typeof event?.id==='string'&&!!event.id&&
      typeof event.at==='string'&&Number.isFinite(timelineStamp(event.at))&&typeof event.note==='string'&&!!event.note.trim())
      .map(({id,at,note})=>({id:'shared-reminder:'+id,at,note,kind:'shared_reminder'}));
    const ordered=[...new Map([...(page.sharedReminderTimeline||[]),...events].map(event=>[event.id,event])).values()].sort(operatorEventOrder);
    for(const at of [fresh.shared_reminder_events_omitted_at,ordered.length>SHARED_REMINDER_TIMELINE_LIMIT?ordered[ordered.length-SHARED_REMINDER_TIMELINE_LIMIT].at:null]){
      if(Number.isFinite(timelineStamp(at))&&(!page.sharedReminderOmission||timelineStamp(at)>timelineStamp(page.sharedReminderOmission)))page.sharedReminderOmission=at;
    }
    page.sharedReminderTimeline=ordered.slice(-SHARED_REMINDER_TIMELINE_LIMIT);
  }
  const operatorEventRetry=delay=>Number.isSafeInteger(delay)&&delay>=250&&delay<=30000;
  function retainOperatorEventRetry(page,fresh){
    const delay=fresh.operator_events_retry_after_ms;
    if(operatorEventRetry(delay))page.operatorEventsRetryAt=Math.max(page.operatorEventsRetryAt||0,Date.now()+delay);
  }
  function retainInternalComments(page,fresh){
    if(!Array.isArray(fresh.internal_comments))return;
    noteOperatorEventOmission(page,fresh.internal_comments_omitted_at);
    const updates=fresh.internal_comments.filter(item=>typeof item?.id==='string'&&typeof item.note==='string'&&
      item.note.length>0&&item.note.length<=4000&&typeof item.at==='string'&&Number.isFinite(timelineStamp(item.at)));
    const ordered=[...new Map([...(page.internalCommentTimeline||[]),...updates].map(item=>[item.id,item])).values()].sort(operatorEventOrder);
    if(ordered.length>OPERATOR_TIMELINE_LIMIT)noteOperatorEventOmission(page,ordered[ordered.length-OPERATOR_TIMELINE_LIMIT].at);
    page.internalCommentTimeline=ordered.slice(-OPERATOR_TIMELINE_LIMIT);
  }
  const aiActivityLabels={
    ai_task_created:["ИИ создал задачу", "Süni intellekt tapşırıq yaratdı", "AI created a task"],
    ai_task_assigned:["ИИ назначил задачу", "Süni intellekt tapşırığı təyin etdi", "AI assigned a task"],
    ai_task_status_changed:["ИИ изменил статус задачи", "Süni intellekt tapşırığın statusunu dəyişdi", "AI changed a task status"],
    ai_case_created:["ИИ создал обращение", "Süni intellekt müraciət yaratdı", "AI created a support case"],
    ai_case_assigned:["ИИ назначил обращение", "Süni intellekt müraciəti təyin etdi", "AI assigned a support case"],
    ai_deal_created:["ИИ создал сделку", "Süni intellekt sövdələşmə yaratdı", "AI created a deal"],
    ai_deal_assigned:["ИИ назначил сделку", "Süni intellekt sövdələşməni təyin etdi", "AI assigned a deal"],
    ai_deal_moved:["ИИ изменил этап сделки", "Süni intellekt sövdələşmənin mərhələsini dəyişdi", "AI moved a deal"],
    ai_contact_created:["ИИ создал контакт", "Süni intellekt kontakt yaratdı", "AI created a contact"],
    ai_company_created:["ИИ создал компанию", "Süni intellekt şirkət yaratdı", "AI created a company"],
    ai_comment_added:["ИИ добавил комментарий", "Süni intellekt şərh əlavə etdi", "AI added a comment"],
    ai_phone_saved:["ИИ сохранил номер телефона", "Süni intellekt telefon nömrəsini saxladı", "AI saved a phone number"],
    ai_dialog_transferred:["ИИ передал диалог", "Süni intellekt dialoqu ötürdü", "AI transferred the dialog"],
    ai_agent_paused:["ИИ приостановлен в этом диалоге", "Bu dialoqda süni intellekt dayandırıldı", "AI paused in this dialog"],
    ai_agent_handoff:["ИИ остановился: нужен сотрудник", "Süni intellekt dayandı: əməkdaş tələb olunur", "AI stopped: employee attention needed"],
    ai_agent_resumed:["ИИ снова активен в этом диалоге", "Süni intellekt bu dialoqda yenidən aktivdir", "AI resumed in this dialog"],
  };
  function retainAiActivity(page,fresh){
    if(!Array.isArray(fresh.ai_activity_events))return;
    const valid=fresh.ai_activity_events.filter(item=>typeof item?.id==='string'&&
      /^(?:ai-tool|ai-transition):[0-9a-f-]{36}$/.test(item.id)&&Object.hasOwn(aiActivityLabels,item.kind)&&
      typeof item.at==='string'&&Number.isFinite(timelineStamp(item.at)));
    const next=[...new Map(valid.map(item=>[item.id,{id:item.id,kind:item.kind,at:item.at}])).values()]
      .sort(operatorEventOrder).slice(-40);
    const prior=page.ai_activity_events||[];
    if(prior.length===next.length&&next.every((event,i)=>event.id===prior[i].id&&event.kind===prior[i].kind&&event.at===prior[i].at))return false;
    page.ai_activity_events=next;
    return true;
  }
  function retainMoizvonki(page,fresh,older=false){
    if(!Array.isArray(fresh.moizvonki_calls))return false;
    const rows=fresh.moizvonki_calls.filter(item=>/^[0-9a-f-]{36}$/i.test(item?.id||'')&&
      Number.isFinite(timelineStamp(item.happened_at))&&['incoming','outgoing'].includes(item.moizvonki_call?.direction))
      .map(item=>({id:'moizvonki:'+item.id,callId:item.id,kind:'moizvonki_call',at:item.happened_at,...item.moizvonki_call}));
    const upperPageOldest=timelineStamp(fresh.messages?.[0]?.happened_at||fresh.messages?.[0]?.created_at);
    const prior=page.moizvonkiTimeline||[];
    const keep=older?prior:(rows.length?prior.filter(event=>fresh.next_before&&timelineStamp(event.at)<upperPageOldest):[]);
    page.moizvonkiTimeline=[...new Map([...keep,...rows].map(event=>[event.id,event])).values()]
      .sort(operatorEventOrder).slice(-500);
    return Boolean(prior.length||rows.length);
  }
  function renderMoizvonkiCall(node,event,route){
    const copies={ru:['Входящий звонок','Исходящий звонок','Пропущенный звонок','Запись','Запись недоступна'],
      az:['Daxil olan zəng','Gedən zəng','Cavabsız zəng','Səs yazısı','Səs yazısı əlçatan deyil'],
      en:['Incoming call','Outgoing call','Missed call','Recording','Recording unavailable']};
    const copy=copies[i18n.language]||copies.en;
    const seconds=Number.isInteger(event.duration_seconds)?event.duration_seconds:null;
    node.firstElementChild.textContent=(event.status==='missed'&&event.direction==='incoming'?copy[2]:
      (copy[event.direction==='outgoing'?1:0]+(event.status==='missed'?' · '+({ru:'без ответа',az:'cavab verilmədi',en:'unanswered'}[i18n.language]||'unanswered'):'')))+
      (seconds>0?' · '+Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0'):'')+' · Мои Звонки';
    if(!event.recording_available){node.querySelector('[data-moiz-audio]')?.remove();return;}
    if(node.querySelector('[data-moiz-audio]'))return;
    const box=document.createElement('div'),button=document.createElement('button');
    box.dataset.moizAudio='';button.type='button';button.textContent=copy[3];
    box.append(button);node.insertBefore(box,node.lastElementChild);
    button.addEventListener('click',()=>{
      const q=new URLSearchParams({expected_tenant_id:String(member?.tenant_id||''),
        expected_user_id:String(member?.telegram_id||''),channel_id:route.channel_id,
        lead_id:route.lead_id,conversation_id:route.conversation_id});
      const audio=document.createElement('audio');audio.controls=true;audio.preload='none';
      audio.src='/api/platform/moizvonki/calls/'+encodeURIComponent(event.callId)+'/audio?'+q;
      audio.addEventListener('error',()=>{box.textContent=copy[4];},{once:true});
      box.replaceChildren(audio);void audio.play().catch(()=>{});
    },{once:true});
  }
  function retainOperatorEvents(page,fresh,{older=false}={}){
    retainMoizvonki(page,fresh,older);
    retainAiActivity(page,fresh);
    retainInternalComments(page,fresh);
    retainSharedReminderEvents(page,fresh);
    retainCaseCreatedEvents(page,fresh);
    retainOperatorEventRetry(page,fresh);
    if(Number.isSafeInteger(fresh.operatorEventsRetryAt))page.operatorEventsRetryAt=Math.max(page.operatorEventsRetryAt||0,fresh.operatorEventsRetryAt);
    if(!Array.isArray(fresh.operator_events))return;
    noteOperatorEventOmission(page,fresh.operator_events_omitted_at);
    const updates=fresh.operator_events.filter(validOperatorEvent).map(event=>({id:event.id,kind:event.kind,at:event.at,
      employee_name:typeof event.employee_name==='string'?event.employee_name:''}));
    page.operator_events=boundedOperatorEvents(page,[...(page.operator_events||[]),...updates]);
    // An older response must not suppress a new lifecycle revision in polling.
    if(!older&&Number.isSafeInteger(fresh.operator_events_revision))page.operator_events_revision=fresh.operator_events_revision;
  }
  function retainCaseCreatedEvents(page,fresh){
    if(!Array.isArray(fresh.case_created_events))return;
    noteOperatorEventOmission(page,fresh.case_created_events_omitted_at);
    const cases=fresh.case_created_events.filter(event=>event?.kind==='case_created'&&validOperatorEvent(event));
    page.caseCreatedTimeline=boundedOperatorEvents(page,[...(page.caseCreatedTimeline||[]),...cases]);
  }
  function restoreOperatorEventsWindow(page,known){
    retainOperatorEventRetry(page,page);
    if(!known||Array.isArray(page.operator_events)||!page.dialog?.lifecycle_enabled||page.anchor_message_id)return;
    const oldest=page.next_before?timelineStamp(page.messages?.[0]?.happened_at||page.messages?.[0]?.created_at):-Infinity;
    // Preserve only events that belong to the newly rendered window on a
    // full redraw. The incremental path retains already paged history.
    retainOperatorEvents(page,{operator_events:(known.operator_events||[]).filter(event=>timelineStamp(event.at)>=oldest),
      operator_events_omitted_at:timelineStamp(known.operator_events_omitted_at)>=oldest?known.operator_events_omitted_at:null,
      operator_events_revision:known.operator_events_revision});
    page.operatorEventsRetryAt=Math.max(page.operatorEventsRetryAt||0,known.operatorEventsRetryAt||0);
  }
  function timelineViewportAnchor(chat){
    const top=chat.getBoundingClientRect().top;
    const node=[...chat.children].find(item=>item.dataset.messageId&&item.getBoundingClientRect().bottom>top+1);
    return node?{node,top:node.getBoundingClientRect().top}:null;
  }
  function dialogReadingPosition(chat,page){
    if(!chat||!page?.messages?.length)return null;
    const following=atBottom(chat),anchor=following?null:timelineViewportAnchor(chat);
    if(!anchor&&page.messages.length<=10)return null;
    return {id:anchor?.node.dataset.messageId,offset:anchor?anchor.top-chat.getBoundingClientRect().top:0,
      oldestId:String(page.messages[0].id),loadedCount:page.messages.length,atBottom:following};
  }
  const timelineScrollTop=(saved,anchor)=>saved+(anchor?.node.isConnected?anchor.node.getBoundingClientRect().top-anchor.top:0);
  const timelineScrollMarks=new WeakMap();
  function setTimelineScroll(chat,top,suppressRead){
    chat.scrollTop=top;
    if(!suppressRead)return;
    const mark={top:chat.scrollTop};timelineScrollMarks.set(chat,mark);
    afterLayout(()=>{if(timelineScrollMarks.get(chat)===mark)timelineScrollMarks.delete(chat);});
  }
  function timelineOnlyScroll(chat){
    const mark=timelineScrollMarks.get(chat);
    if(!mark)return false;
    // A single DOM update can queue several scroll events at the same
    // position. Keep suppressing them until layout advances, but allow a
    // user move to another position to clear the guard immediately.
    if(Math.abs(chat.scrollTop-mark.top)<1)return true;
    timelineScrollMarks.delete(chat);
    return false;
  }

  const timelineEventPaints=new WeakMap();
  function placeOperatorEvents(chat,page){
    retainAiActivity(page,page);
    retainMoizvonki(page,page);delete page.moizvonki_calls;
    page.operator_events=boundedOperatorEvents(page,page.operator_events||[]);
    retainCaseCreatedEvents(page,page);
    delete page.case_created_events;delete page.case_created_events_omitted_at;
    if(Array.isArray(page.shared_reminder_events)){
      retainSharedReminderEvents(page,page);
      delete page.shared_reminder_events;
      delete page.shared_reminder_events_omitted_at;
    }
    if(Array.isArray(page.internal_comments)){
      retainInternalComments(page,page);
      delete page.internal_comments;delete page.internal_comments_omitted_at;
    }
    const comments=(page.internalCommentTimeline||[]).map(item=>({...item,id:'internal-comment:'+item.id,kind:'internal_comment'}));
    const events=[...page.operator_events,...(page.ai_activity_events||[]),...(page.caseCreatedTimeline||[]),...(page.sharedReminderTimeline||[]),...(page.moizvonkiTimeline||[]),...comments].sort(operatorEventOrder);
    const omissions=[page.operator_events_omitted_at,page.sharedReminderOmission].map(timelineStamp).filter(Number.isFinite);
    const omission=omissions.length?Math.max(...omissions):NaN;
    if(!events.length&&!Number.isFinite(omission)&&!chat.querySelector('[data-operator-timeline-event]')){syncMessageDays(chat);return false;}
    const messageTimes=new Map((page.messages||[]).map(m=>[String(m.id),timelineStamp(m.happened_at||m.created_at)]));
    const labels={
      ru:{accept:'Диалог принят',start:'Диалог начат',transfer:'Диалог передан',takeover:'Диалог взят в работу',
        acceptUnknown:'Диалог принят сотрудником',startUnknown:'Диалог начат сотрудником',transferUnknown:'Диалог передан сотруднику',takeoverUnknown:'Диалог взят в работу сотрудником'},
      az:{accept:'Dialoq qəbul edildi',start:'Dialoq başladıldı',transfer:'Dialoq ötürüldü',takeover:'Dialoq icraya götürüldü',
        acceptUnknown:'Dialoq əməkdaş tərəfindən qəbul edildi',startUnknown:'Dialoq əməkdaş tərəfindən başladıldı',transferUnknown:'Dialoq əməkdaşa ötürüldü',takeoverUnknown:'Dialoq əməkdaş tərəfindən icraya götürüldü'},
      en:{accept:'Dialog accepted',start:'Dialog started',transfer:'Dialog transferred',takeover:'Dialog taken over',
        acceptUnknown:'Dialog accepted by an employee',startUnknown:'Dialog started by an employee',transferUnknown:'Dialog transferred to an employee',takeoverUnknown:'Dialog taken over by an employee'}
    };
    const text=labels[i18n.language]||labels.en;
    const existing=new Map([...chat.children].filter(node=>node.dataset.operatorTimelineEvent).map(node=>[node.dataset.operatorTimelineEvent,node]));
    const kept=new Set(events.map(event=>event.id));for(const [id,node] of existing)if(!kept.has(id))node.remove();
    let omitted=chat.querySelector('[data-operator-timeline-omissions]');
    if(!Number.isFinite(omission))omitted?.remove();
    const messages=[...chat.children].filter(node=>node.dataset.messageId);
    const pending=chat.querySelector('[data-pending-text-send],[data-tiktok-pending]');
    const placements=[];
    if(!messages.length)for(const child of [...chat.childNodes])if(child.nodeType===3&&child.textContent.trim()===t('emptyHistory'))child.remove();
    for(const event of events){
      const at=timelineStamp(event.at);
      const node=existing.get(event.id)||document.createElement('div');
      if(!node.isConnected){node.className='operator-timeline-event';node.dataset.operatorTimelineEvent=event.id;node.setAttribute('role','note');node.append(document.createElement('span'),document.createElement('time'));}
      const name=typeof event.employee_name==='string'?event.employee_name.trim():'';
      const fingerprint=JSON.stringify([event,i18n.language,page.showOperatorEventActors]);
      if(timelineEventPaints.get(node)!==fingerprint){
      const reminderLabel=({ru:'Напоминание',az:'Xatırlatma',en:'Reminder'})[i18n.language]||'Reminder';
      const statusLabel={
        reopen:{ru:'Диалог открыт повторно',az:'Dialoq yenidən açıldı',en:'Dialog reopened'},
        no_reply:{ru:'Ответ риторический',az:'Cavab ritorikdir',en:'Rhetorical reply'},
        close:{ru:'Диалог завершён',az:'Dialoq tamamlandı',en:'Dialog completed'},
        case_created:{ru:'Создано обращение',az:'Müraciət yaradıldı',en:'Support case created'}
      }[event.kind];
      if(event.kind==='moizvonki_call'){
        renderMoizvonkiCall(node,event,page.dialog);
      }else if(Object.hasOwn(aiActivityLabels,event.kind)){
        node.firstElementChild.textContent=aiActivityLabels[event.kind][({ru:0,az:1,en:2})[i18n.language]??2];
      }else if(event.kind==='internal_comment'){
        node.classList.add('operator-internal-comment');
        node.firstElementChild.textContent=internalCommentLabel()+' · '+(name||clientCardText('staff'));
        let body=node.querySelector('[data-internal-comment-body]');
        if(!body){body=document.createElement('p');body.dataset.internalCommentBody='';node.insertBefore(body,node.lastElementChild);}
        body.textContent=event.note;
      }else node.firstElementChild.textContent=event.kind==='shared_reminder'?reminderLabel+': '+event.note:
        event.kind==='transfer'&&event.target_name?[name,text.transfer,event.target_name].filter(Boolean).join(' · '):
        statusLabel?(statusLabel[i18n.language]||statusLabel.en)+(event.kind==='case_created'&&/^support-case:[0-9a-f-]{36}$/i.test(event.id)?' #'+event.id.slice(13,21).toUpperCase():'')+(page.showOperatorEventActors&&name?' · '+name:''):
        event.kind.endsWith('_group')?[groupWorkText(event.kind),name].filter(Boolean).join(' · '):
        name?[name,text[event.kind]].join(' · '):text[event.kind+'Unknown'];
      node.lastElementChild.dateTime=event.at;node.lastElementChild.title=i18n.date(event.at);node.lastElementChild.textContent=messageClock(event.at);
      timelineEventPaints.set(node,fingerprint);
      }
      existing.set(event.id,node);
      const next=messages.find(message=>messageTimes.get(message.dataset.messageId)>at);
      placements.push([node,next||pending||null]);
    }
    // Work backwards from each message anchor. Already placed nodes, including
    // playing call recordings, must remain attached across history refreshes.
    const anchors=new Map();
    for(let i=placements.length-1;i>=0;i--){
      const [node,target]=placements[i],anchor=anchors.get(target)||target;
      let next=node.nextElementSibling;
      while(next?.hasAttribute('data-message-day')||next?.hasAttribute('data-operator-timeline-omissions'))next=next.nextElementSibling;
      if(node.parentElement!==chat||next!==anchor){if(anchor)anchor.before(node);else chat.append(node);}
      anchors.set(target,node);
    }
    if(Number.isFinite(omission)){
      if(!omitted){omitted=document.createElement('div');omitted.className='operator-timeline-event';omitted.dataset.operatorTimelineOmissions='true';omitted.setAttribute('role','note');}
      omitted.textContent=({ru:'Часть системных событий не показана',az:'Sistem hadisələrinin bir hissəsi göstərilmir',en:'Some system events are not shown'})[i18n.language]||'Some system events are not shown';
      const nextEvent=events.find(event=>timelineStamp(event.at)>=omission);
      const nextMessage=messages.find(message=>messageTimes.get(message.dataset.messageId)>=omission);
      const next=nextEvent&&(!nextMessage||timelineStamp(nextEvent.at)<messageTimes.get(nextMessage.dataset.messageId))?existing.get(nextEvent.id):nextMessage;
      let following=omitted.nextElementSibling;
      while(following?.hasAttribute('data-message-day'))following=following.nextElementSibling;
      if(omitted.parentElement!==chat||following!==(next||null)){if(next)next.before(omitted);else chat.append(omitted);}
    }
    syncMessageDays(chat);
    return true;
  }

  const pageCacheKey=route=>identity(member)+'|'+dialogKey(route);
  const historyMergeId=page=>page?.dialog?.history_merge_id||null;
  const historyMergeChanged=(prior,page)=>!!prior&&sameDialog(prior.dialog,page?.dialog)&&historyMergeId(prior)!==historyMergeId(page);
  function discardHistoryMergeWindow(route,{wipe=false}={}){
    dialogPageCache.delete(pageCacheKey(route));
    forgetDialogPreview(route);
    helperDrafts.delete(contextKey('helper',route));
    copilotDeferredPage=null;
    document.dispatchEvent(new CustomEvent('tenant-chat-history-reset',{detail:{dropCache:true}}));
    historyUpdateSerial++;
    const quote=$('operatorReplyQuote');
    if(quote){quote.hidden=true;quote.replaceChildren();delete quote.dataset.quoteMessageId;delete quote.dataset.quoteChannelId;delete quote.dataset.quoteConversationId;delete quote.dataset.replyPending;}
    if(wipe){displayedPage=null;currentPage=null;dialogRenderSerial++;renderDialogSkeleton(route);}
  }
  function applyHistoryMergeChange(route,page){
    if(!historyMergeChanged(currentPage,page))return false;
    discardHistoryMergeWindow(route);
    currentDialog=page.dialog;selectedDialog=page.dialog;currentPage=page;
    renderDialog(page,{suppressRead:true,replaceMergedHistory:true});
    return true;
  }
  function cloneDialogPage(page){try{const {moizvonki_calls,moizvonkiTimeline,operator_events,operator_events_revision,operator_events_omitted_at,operator_events_retry_after_ms,operatorEventsRetryAt,shared_reminder_events,shared_reminder_events_omitted_at,sharedReminderTimeline,sharedReminderOmission,case_created_events,case_created_events_omitted_at,caseCreatedTimeline,...cacheable}=page;return JSON.parse(JSON.stringify(cacheable));}catch{return null;}}
  function forgetDialogPreviewKey(key){const entry=dialogPreviewCache.get(key);if(!entry)return;dialogPreviewCacheBytes=Math.max(0,dialogPreviewCacheBytes-entry.bytes);dialogPreviewCache.delete(key);}
  function forgetDialogPreview(route){if(route)forgetDialogPreviewKey(pageCacheKey(route));}
  function clearDialogPreviewCache(){dialogPreviewCache.clear();dialogPreviewCacheBytes=0;}
  function rememberDialogPreview(route,page){
    if(!route)return;
    const key=pageCacheKey(route);
    if(historyMergeId(page)||embeddedConversation||route.case_attachment||route.source_message_id||route.history_merge_id||route.archive_read_only||route.owner_overview_read_only||route.search_overview_read_only||route.colleague_read_only||route.channel_active===false||!sameDialog(page?.dialog,route)||Boolean(page?.dialog?.lifecycle_enabled)!==(route.lifecycle_enabled===true)){forgetDialogPreview(route);return;}
    const dialog={provider:page.dialog.provider||route.provider||'connect',channel_id:page.dialog.channel_id||route.channel_id,conversation_id:page.dialog.conversation_id||route.conversation_id,lead_id:page.dialog.lead_id||route.lead_id,lifecycle_enabled:page.dialog.lifecycle_enabled===true};
    if(dialog.lifecycle_enabled&&Number.isSafeInteger(page.dialog.lifecycle?.revision))dialog.lifecycle={revision:page.dialog.lifecycle.revision};
    if(window.tenantDialogOnlineCache){
      // The only remaining consumer of the old preview on this path is scroll restoration.
      forgetDialogPreviewKey(key);
      dialogPreviewCache.set(key,{page:{dialog},storedAt:Date.now(),bytes:0});
      if(dialogPreviewCache.size>DIALOG_PREVIEW_CACHE_LIMIT)forgetDialogPreviewKey(dialogPreviewCache.keys().next().value);
      return;
    }
    const messages=(Array.isArray(page.messages)?page.messages:[]).slice(-DIALOG_PREVIEW_MESSAGES_LIMIT),preview={dialog,messages:[]};
    const omittedPreviewField=/(?:thumbnail|base64|binary|blob|media_bytes|attachment_bytes|analysis_diagnostic|analysis_receipt_diagnostic)/i;
    const sanitizePreviewValue=(value,depth=0)=>{
      if(depth>6)return null;
      if(typeof value==='string')return value.length>16_000?value.slice(0,16_000)+'…':value;
      if(Array.isArray(value))return value.slice(-40).map(item=>sanitizePreviewValue(item,depth+1));
      if(value&&typeof value==='object'){const result={};for(const [name,item] of Object.entries(value)){if(omittedPreviewField.test(name)||Object.keys(result).length>=80)continue;result[name]=sanitizePreviewValue(item,depth+1);}return result;}
      return value;
    };
    for(const message of messages){
      let copy;try{copy=sanitizePreviewValue(JSON.parse(JSON.stringify(message)));}catch{continue;}
      preview.messages.push(copy);
    }
    while(preview.messages.length&&JSON.stringify(preview).length*2>DIALOG_PREVIEW_ENTRY_LIMIT)preview.messages.shift();
    if(!preview.messages.length){forgetDialogPreview(route);return;}
    const bytes=JSON.stringify(preview).length*2;
    if(bytes>DIALOG_PREVIEW_ENTRY_LIMIT){forgetDialogPreview(route);return;}
    forgetDialogPreview(route);dialogPreviewCache.set(key,{page:preview,storedAt:Date.now(),bytes});dialogPreviewCacheBytes+=bytes;
    while(dialogPreviewCache.size>DIALOG_PREVIEW_CACHE_LIMIT||dialogPreviewCacheBytes>DIALOG_PREVIEW_CACHE_BYTES_LIMIT)forgetDialogPreviewKey(dialogPreviewCache.keys().next().value);
  }
  function rememberDialogPage(route,page){if(historyMergeId(page)){dialogPageCache.delete(pageCacheKey(route));forgetDialogPreview(route);return;}rememberDialogPreview(route,page);if(window.tenantDialogOnlineCache)return;const copy=cloneDialogPage(page);if(!copy)return;delete copy.scroll_to_latest;if(copy.dialog)delete copy.dialog.compose_draft;const key=pageCacheKey(route);dialogPageCache.delete(key);dialogPageCache.set(key,{page:copy,storedAt:Date.now()});while(dialogPageCache.size>DIALOG_PAGE_CACHE_LIMIT)dialogPageCache.delete(dialogPageCache.keys().next().value);}
  function cachedDialogPage(route){const key=pageCacheKey(route),entry=dialogPageCache.get(key),page=entry?.page;if(!page||page.dialog?.lifecycle_enabled||!sameDialog(page.dialog,route)){dialogPageCache.delete(key);return null;}dialogPageCache.delete(key);dialogPageCache.set(key,entry);return cloneDialogPage(page);}
  function cachedDialogPreview(route){
    if(!route||embeddedConversation||route.case_attachment||route.source_message_id||route.history_merge_id||route.archive_read_only||route.owner_overview_read_only||route.search_overview_read_only||route.colleague_read_only||route.channel_active===false)return null;
    const key=pageCacheKey(route),entry=dialogPreviewCache.get(key),page=entry?.page,age=Date.now()-Number(entry?.storedAt);
    if(!page||!sameDialog(page.dialog,route)||Boolean(page.dialog.lifecycle_enabled)!==(route.lifecycle_enabled===true)||!Number.isFinite(age)||age<0||age>DIALOG_PREVIEW_CACHE_TTL){forgetDialogPreview(route);return null;}
    if(route.lifecycle_enabled){const rowRevision=route.lifecycle?.revision,pageRevision=page.dialog.lifecycle?.revision;if(!Number.isSafeInteger(rowRevision)||!Number.isSafeInteger(pageRevision)||rowRevision!==pageRevision){forgetDialogPreview(route);return null;}}
    dialogPreviewCache.delete(key);dialogPreviewCache.set(key,entry);
    return page;
  }
  function historyMergeRoutes(route,read=false){
    const offered=route?.[read?'history_merge_read_routes':'history_merge_action_routes'];
    if(member?.active!==true||!hasRight('dialogs')||!route?.history_merge_id||route.provider!=='connect'||route.case_attachment||
      !Array.isArray(offered)||offered.length!==2)return [];
    if(read){
      if(!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(route.history_merge_certificate||'')||
        route.search_overview_read_only||offered.some(item=>!['waiting','accepted','closed','dismissed'].includes(item?.state)||typeof item.read_only!=='boolean'))return [];
    }else if((member.role!=='owner'&&route.lifecycle?.state!=='accepted')||route.owner_overview_read_only||route.search_overview_read_only||route.archive_read_only)return [];
    const sources=offered.map(item=>({
      provider:item?.provider,channel_id:item?.channel_id,conversation_id:item?.conversation_id,lead_id:item?.lead_id,
      ...(read?{state:item.state,read_only:item.read_only}:{}),
    }));
    if(sources.some(item=>item.provider!=='connect'||!route.channel_id||item.channel_id!==route.channel_id||
      typeof item.conversation_id!=='string'||!item.conversation_id||!Number.isSafeInteger(item.lead_id)||item.lead_id<1)||
      sources[0].lead_id===sources[1].lead_id||sources[0].conversation_id===sources[1].conversation_id||
      !sources.some(item=>sameDialog(item,route)))return [];
    return sources;
  }
  const historyMergeActionRoutes=route=>historyMergeRoutes(route);
  const historyMergeReadRoutes=route=>historyMergeRoutes(route,true);
  const mergeRouteCopy=()=>{const copy={
    ru:{label:'Диалог для ответа и действий',read:'Открыть диалог',route:'Диалог',waiting:'Ожидает',accepted:'В работе',closed:'Архив',dismissed:'Архив',readOnly:'Только просмотр',unavailable:'Выбранный диалог недоступен.'},
    az:{label:'Cavab və əməliyyat üçün dialoq',read:'Dialoqu aç',route:'Dialoq',waiting:'Gözləyir',accepted:'İşlənir',closed:'Arxiv',dismissed:'Arxiv',readOnly:'Yalnız baxış',unavailable:'Seçilmiş dialoq əlçatan deyil.'},
    en:{label:'Dialogue for replies and actions',read:'Open dialogue',route:'Dialogue',waiting:'Waiting',accepted:'In progress',closed:'Archive',dismissed:'Archive',readOnly:'Read only',unavailable:'The selected dialogue is unavailable.'},
  };return copy[i18n.language]||copy.en;};
  const verifiedHistoryPages=new WeakSet();
  function renderHistoryMergePicker(slot,route,sources,{read=false}={}){
    const scope=read?'mergeReadScope':'mergeActionScope',field=read?'mergeReadRoute':'mergeActionRoute';
    const projection=read?item=>item?.history_merge_certificate:item=>item?.history_merge_id;
    const authorizedRoutes=read?historyMergeReadRoutes:historyMergeActionRoutes;
    const signature=JSON.stringify([historyMergeId(currentPage),projection(route),dialogKey(route),sources,i18n.language]);
    if(slot.dataset[scope]===signature&&slot.querySelector('select'))return;
    slot.dataset[scope]=signature;
    const copy=mergeRouteCopy(),label=document.createElement('label'),select=document.createElement('select'),status=document.createElement('small');
    label.textContent=read?copy.read:copy.label;
    select.dataset[field]='true';
    status.setAttribute('role','status');
    const selected=sources.findIndex(item=>sameDialog(item,route));
    sources.forEach((item,index)=>{
      const context=read?' · '+copy[item.state]+(item.read_only?' · '+copy.readOnly:''):'';
      const option=new Option(copy.route+' '+(index+1)+context,String(index));option.selected=index===selected;select.add(option);
    });
    select.onchange=async()=>{
      const choice=sources[Number(select.value)],version=epoch,revision=openRevision,readSerial=dialogReadSerial,identityAtStart=identity(member),certificate=projection(route);
      const stillCurrent=()=>version===epoch&&revision===openRevision&&readSerial===dialogReadSerial&&identityAtStart===identity(member)&&
        !pendingDialogRoute&&select.isConnected&&sameDialog(route,currentDialog)&&projection(currentDialog)===certificate&&
        authorizedRoutes(currentDialog).some(item=>sameDialog(item,choice));
      if(!choice||sameDialog(route,choice)||!stillCurrent()){select.value=String(selected);return;}
      select.disabled=true;status.textContent='';
      try{
        const page=await api('dialogs/history?'+timelineHistoryQuery(choice));
        if(!stillCurrent())return;
        const authorized=authorizedRoutes(page?.dialog);
        const floor=lifecycleListStates.get(contextKey('lifecycle-list',choice));
        const freshRevision=page?.dialog?.lifecycle?.revision;
        if(page.combined_dialog||!sameDialog(page.dialog,choice)||projection(page.dialog)!==certificate||
          !authorized.some(item=>sameDialog(item,route))||!authorized.some(item=>sameDialog(item,choice))||
          (floor&&Number.isSafeInteger(freshRevision)&&freshRevision<floor.revision)){
          status.textContent=copy.unavailable;
          void openDialog(route,true,'',{suppressRead:true,revalidateAccess:true,keepExactMergeRoute:read});
          return;
        }
        verifiedHistoryPages.add(page);
        const switched=await openDialog(choice,false,'',{suppressRead:true,verifiedHistoryPage:page,keepExactMergeRoute:read});
        if(switched&&read&&sameDialog(choice,currentDialog)&&projection(currentDialog)===certificate)
          $('operatorMergedReadRoutes')?.querySelector('select')?.focus({preventScroll:true});
      }catch(error){if(stillCurrent()){
        status.textContent=copy.unavailable;
        if([401,403,404,409].includes(error.status))void openDialog(route,true,'',{suppressRead:true,revalidateAccess:true,keepExactMergeRoute:read});
      }}
      finally{if(select.isConnected){select.disabled=false;select.value=String(selected);}}
    };
    label.append(select);slot.replaceChildren(label,status);slot.hidden=false;
  }
  function renderHistoryMergeReadPicker(){
    const slot=$('operatorMergedReadRoutes');if(!slot)return;
    const routes=historyMergeReadRoutes(currentDialog);
    if(routes.length)renderHistoryMergePicker(slot,currentDialog,routes,{read:true});
    else if(renderVerifiedSplitPicker(slot))return;
    else if(!slot.hidden){slot.replaceChildren();slot.hidden=true;delete slot.dataset.mergeReadScope;}
  }
  function renderVerifiedSplitPicker(slot){
    if(!currentDialog||embeddedConversation||currentDialog.case_attachment)return false;
    const card=rows.find(row=>row.verified_split_routes?.some(route=>sameDialog(route,currentDialog)));
    if(!card)return false;
    const copy=mergeRouteCopy(),label=document.createElement('label'),select=document.createElement('select');
    label.textContent=copy.read;
    for(const route of card.verified_split_routes){
      const state=route.lifecycle?.state;
      const description=copy[state]?(' · '+copy[state]):'';
      const option=new Option(copy.route+' '+(select.length+1)+description,String(route.lead_id));
      option.selected=sameDialog(route,currentDialog);
      select.add(option);
    }
    select.onchange=()=>{
      if(!select.isConnected||!rows.includes(card))return;
      const route=card.verified_split_routes.find(item=>String(item.lead_id)===select.value);
      if(route&&!sameDialog(route,currentDialog))void openDialog(route,false,'',{userOpened:true,revalidateAccess:true});
    };
    delete slot.dataset.mergeReadScope;
    label.append(select);slot.replaceChildren(label);slot.hidden=false;
    return true;
  }
  async function switchGroupReplySource(route,target){
    const work=route.lifecycle?.group_work;
    if(!work?.role||!sameDialog(route,currentDialog)||groupReplySwitch?.epoch===epoch)return;
    const pending={epoch,conversation:route.conversation_id};
    groupReplySwitch=pending;
    const key=contextKey('switch-group-source',route)+'.'+target.channel_id+'.'+target.revision+'.'+target.number+'.'+work.id;
    let payload=lifecycleRequests.get(key);
    if(!payload){
      payload={action:'switch_group_source',provider:target.provider,channel_id:target.channel_id,
        conversation_id:route.conversation_id,lead_id:target.lead_id,expected_revision:target.revision,
        expected_group_episode_id:work.id,expected_group_source:route.channel_id,
        expected_group_number:target.number,request_id:crypto.randomUUID()};
      lifecycleRequests.set(key,payload);
    }
    renderComposerSourcePicker();
    try{
      await api('dialogs_lifecycle','POST',payload);
      lifecycleRequests.delete(key);
      if(pending.epoch!==epoch||!sameDialog(route,currentDialog))return;
      dialogPageCache.delete(pageCacheKey(route));forgetDialogPreview(route);
      await openDialog(target,false,'',{userOpened:true,keepGroupSource:true,suppressRead:true});
      listFlight=null;lastListAt=0;void refresh(false,false,{suppressRead:true});
    }catch(error){
      if([400,403,404,409,422].includes(error.status))lifecycleRequests.delete(key);
      if(pending.epoch===epoch&&sameDialog(route,currentDialog)){
        await openDialog(route,true,'',{suppressRead:true,preferGroupSource:true});
        const status=$('operatorChatError');
        if(sameDialog(route,currentDialog)&&status)status.textContent=error.message;
      }
    }finally{
      if(groupReplySwitch===pending){
        groupReplySwitch=null;
        renderComposerSourcePicker();
      }
    }
  }
  function renderComposerSourcePicker(){
    const slot=$('operatorComposerSource');if(!slot)return;
    const entryActions=$('operatorAcceptAction'),activeActions=$('operatorActiveLifecycleActions');
    const composer=slot.closest('.operator-composer');
    const switching=groupReplySwitch?.epoch===epoch&&groupReplySwitch.conversation===currentDialog?.conversation_id;
    if(composer){
      composer.inert=switching;
      if(switching)composer.setAttribute('aria-busy','true');
      else composer.removeAttribute('aria-busy');
    }
    const mergeRoutes=historyMergeReadRoutes(currentDialog).length?[]:historyMergeActionRoutes(currentDialog);
    if(mergeRoutes.length){
      slot._groupPickerSignature=null;
      entryActions.querySelector('[data-group-return]')?.remove();
      activeActions.querySelector('[data-operator-lifecycle="leave_group"]')?.remove();
      renderHistoryMergePicker(slot,currentDialog,mergeRoutes);return;
    }
    delete slot.dataset.mergeActionScope;
    const group=rows.find(row=>row.group_sources?.some(source=>sameDialog(source,currentDialog)));
    const work=currentDialog?.lifecycle?.group_work;
    const joinHost=work?.left?entryActions:slot;
    const alternatives=member?.role==='owner'&&work?.role
      ?(work.reply_sources||[]).filter(source=>!sameDialog(source,currentDialog)):[];
    slot.classList.toggle('operator-group-composer-source',!!work);
    let sources=activeGroupSources(group);
    if(alternatives.length)sources=[currentDialog,...alternatives];
    else if(work){
      sources=work.sources?[...work.sources]:sources.filter(source=>source.lifecycle?.group_work?.id===work.id&&source.lifecycle.group_work.can_join);
      if(work.can_join&&!sources.some(source=>sameDialog(source,currentDialog)))sources.push(currentDialog);
    }
    const currentAvailable=sources.some(source=>sameDialog(source,currentDialog));
    const signature=JSON.stringify([dialogKey(currentDialog),i18n.language,!!alternatives.length,currentAvailable,switching,
      work?.id,work?.role,work?.left,work?.can_join,work?.can_leave,work?.colleagues?.length,
      sources.map(source=>[dialogKey(source),source.channel_name,source.number,source.lifecycle?.group_work?.number])]);
    slot._groupSources=sources;
    if(slot._groupPickerSignature===signature)return;
    slot._groupPickerSignature=signature;
    entryActions.querySelector('[data-group-return]')?.remove();
    activeActions.querySelector('[data-operator-lifecycle="leave_group"]')?.remove();
    slot.replaceChildren();slot.hidden=!sources.length||(sources.length<2&&currentAvailable);
    if(work?.role||work?.can_join){
      slot.hidden=false;
      const actions=work.can_join?['join_group']:[];
      if(work.can_leave)actions.push('leave_group');
      if(work.role==='leader'&&work.colleagues?.length)actions.push('transfer_group');
      for(const action of actions){
        const button=document.createElement('button');button.type='button';button.className=work.can_join?'primary':'outline';
        button.textContent=groupWorkText(action==='join_group'&&work.left?'return':action.replace('_group',''));button.dataset.operatorLifecycle=action;
        button.onclick=()=>action==='transfer_group'?openGroupWorkModal(currentDialog):void lifecycleAction(currentDialog,action,button);
        if(action==='join_group'){
          button.toggleAttribute('data-group-return',Boolean(work.left));
          joinHost.append(button);
        }else if(action==='leave_group')activeActions.append(button);
        else slot.append(button);
      }
      if((work.role&&!alternatives.length)||(sources.length<2&&currentAvailable)){
        slot.hidden=!slot.childElementCount;
        return;
      }
    }
    if(work&&!work.role&&!currentAvailable&&sources.length===1){
      const original=currentDialog, source=sources[0];
      const button=document.createElement('button');button.type='button';button.className='primary';
      button.textContent=[groupWorkText(work.left?'return':'join'),source.number].filter(Boolean).join(' · ');
      button.dataset.groupJoinSource='true';
      button.toggleAttribute('data-group-return',Boolean(work.left));
      button.onclick=async()=>{
        if(!sameDialog(original,currentDialog)||button.disabled)return;
        button.disabled=true;
        const fresh=slot._groupSources.find(candidate=>sameDialog(candidate,source));
        if(!fresh||!await openDialog(fresh,false,'',{keepGroupSource:true})){
          if(button.isConnected)button.disabled=false;
          return;
        }
        const action=$('operatorConversationContent')?.querySelector('[data-operator-lifecycle="join_group"]');
        if(action&&sameDialog(source,currentDialog)&&currentDialog.lifecycle?.group_work?.can_join)
          await lifecycleAction(currentDialog,'join_group',action);
      };
      joinHost.append(button);
      slot.hidden=!slot.childElementCount;
      return;
    }
    if(slot.hidden)return;
    const label=document.createElement('label');
    if(alternatives.length)label.dataset.groupReplySource='true';
    const select=document.createElement('select');select.id='operatorComposerSourceSelect';
    select.setAttribute('aria-label',({ru:'Ответить через',az:'Cavab mənbəyi',en:'Reply via'})[i18n.language]||'Reply via');
    select.disabled=switching;
    if(!currentAvailable){const option=document.createElement('option');option.value='';option.textContent=({ru:'Выберите источник',az:'Mənbə seçin',en:'Choose source'})[i18n.language]||'Choose source';option.disabled=true;option.selected=true;select.append(option);}
    sources.forEach((source,index)=>{const option=document.createElement('option');option.value=String(index);option.textContent=[source.channel_name,source.number||source.lifecycle?.group_work?.number].filter(Boolean).join(' · ');option.selected=sameDialog(source,currentDialog);select.append(option);});
    const original=currentDialog;
    select.onchange=()=>{
      if(!sameDialog(original,currentDialog))return;
      const candidate=slot._groupSources[Number(select.value)];
      if(alternatives.length){
        const target=currentDialog.lifecycle?.group_work?.reply_sources?.find(source=>sameDialog(source,candidate));
        if(target&&!sameDialog(target,currentDialog))void switchGroupReplySource(currentDialog,target);
        else renderComposerSourcePicker();
        return;
      }
      const available=work&&currentDialog.lifecycle?.group_work?.sources;
      const fresh=(available||rows.flatMap(row=>row.group_sources||[row])).find(source=>candidate&&sameDialog(source,candidate));
      if(!fresh||fresh.channel_active===false){slot._groupPickerSignature=null;renderComposerSourcePicker();return;}
      if(sameDialog(fresh,currentDialog))return;
      select.disabled=true;
      void openDialog(fresh,false,'',{userOpened:true,keepGroupSource:true}).finally(()=>{
        if(select.isConnected){select.disabled=false;select.value=String(slot._groupSources.findIndex(source=>sameDialog(source,currentDialog)));}
      });
    };
    label.append(select);slot.append(label);
  }
  function dialogLoadingComposerMarkup(){
    const message=esc(t('message'));
    return `<div class="operator-composer operator-dialog-loading-composer"><div class="operator-dialog-loading-compose-row"><textarea id="chatText" data-operator-composer rows="1" aria-label="${message}" placeholder="${message}"></textarea><button type="button" id="sendChat" aria-label="${esc(t('send'))}" disabled>↑</button></div></div>`;
  }
  function renderLoadingActions(route,content){
    const composer=content.querySelector('.operator-dialog-loading-composer');
    if(!composer||!route.lifecycle_enabled)return;
    const primary=document.createElement('div'),active=document.createElement('div');
    primary.id='operatorAcceptAction';primary.className='operator-accept-action';
    active.id='operatorActiveLifecycleActions';active.className='operator-active-lifecycle-actions';
    composer.before(primary);
    composer.querySelector('.operator-dialog-loading-compose-row').append(active);
    renderLifecycleActions(route,active,new Set(['accept','start','takeover','close','dismiss']));
    content.querySelectorAll('[data-operator-lifecycle]').forEach(button=>{button.disabled=true;});
  }
  function bindDialogLoadingComposer(route){
    const composer=$('chatText');if(!composer)return;
    const key=contextKey('draft',route);
    try{composer.value=route.compose_draft??sessionStorage.getItem(key)??'';}catch{}
    const autosize=()=>{composer.style.height='auto';composer.style.height=Math.min(100,Math.max(54,composer.scrollHeight||54))+'px';composer.style.overflowY=composer.scrollHeight>composer.clientHeight?'auto':'hidden';};
    composer.addEventListener('input',()=>{try{sessionStorage.setItem(key,composer.value);}catch{}autosize();});autosize();
    if(route.provider==='connect'&&route.can_send===true&&hasRight('dialogs')&&!route.archive_read_only&&!route.owner_overview_read_only&&!route.search_overview_read_only&&!route.case_attachment)
      window.tenantDialogQuickReplies?.attach(composer,route,()=>sameDialog(route,currentDialog)&&currentDialog?.can_send===true,()=>{});
  }
  function renderDialogSkeleton(route,receipt=null){
    const header=$('operatorConversationHeader'),content=$('operatorConversationContent');
    const existing=content?.querySelector('[data-operator-dialog]');
    if(existing?.dataset.dialogKey===dialogKey(route)&&existing.dataset.cacheProvisional==='true'&&!existing.classList.contains('operator-dialog-cache-preview')){existing.setAttribute('aria-busy','true');return;}
    const company=route.provider==='operator_widget'?widgetCompany(route):capabilities.dialog_company_binding===true
      && !(route.archive_read_only&&member?.role!=='owner')
      ? (route.company_binding?.company_name||route.dialog_company_name||''):'';
    if(header)header.innerHTML=`<button type="button" class="operator-back-to-list" data-operator-back aria-label="${esc(t('backToList'))}" title="${esc(t('backToList'))}">‹</button><div class="operator-conversation-head-copy"><div class="operator-dialog-head"><div class="operator-dialog-title" role="heading" aria-level="2"><span class="operator-dialog-title-text" data-user-content>${esc(dialogTitle(route))}</span></div>${route.channel_name?`<span class="operator-channel-label" data-user-content>${esc(route.channel_name)}</span>`:''}${company?`<span id="operatorDialogCompanyName" title="${esc(company)}" data-user-content>${esc(company)}</span>`:''}<div class="operator-dialog-head-row"><span class="operator-agent-label" data-user-content>${esc(assignmentLabel(route))}</span></div></div></div><span class="sub" role="status">${esc(t('loading'))}</span>`;
    if(receipt?.transcript&&window.tenantDialogOnlineCache?.remaining(receipt)>0&&content){
      const shell=document.createElement('section');
      shell.className='operator-dialog-shell operator-dialog-loading-with-composer';
      shell.style.contain='layout style';
      shell.dataset.operatorDialog='';shell.dataset.dialogKey=dialogKey(route);shell.dataset.cacheProvisional='true';
      shell.setAttribute('aria-busy','true');
      shell.innerHTML=`<p id="operatorChatError" class="operator-error" role="status"></p>${dialogLoadingComposerMarkup()}`;
      shell.firstElementChild.after(receipt.transcript);
      content.replaceChildren(shell);
      renderLoadingActions(receipt.dialog,content);
      bindDialogCachedComposer(route);
      return;
    }
    if(existing?.classList.contains('operator-dialog-loading')&&existing.querySelector('.operator-dialog-loading-history')){
      existing.dataset.dialogKey=dialogKey(route);
      existing.setAttribute('aria-busy','true');
      const error=existing.querySelector('#operatorChatError');if(error)error.textContent='';
      existing.querySelector('#chatText')?._dialogCacheDraftController?.abort();
      bindDialogCachedComposer(route);
      return;
    }
    if(content){content.innerHTML=`<section data-operator-dialog data-dialog-key="${esc(dialogKey(route))}" data-cache-provisional="true" class="operator-dialog-shell operator-dialog-loading operator-dialog-loading-with-composer" aria-busy="true"><p id="operatorChatError" class="operator-error" role="status" aria-live="polite"></p><div class="operator-dialog-loading-history" aria-hidden="true"><span class="operator-dialog-skeleton-line"></span><span class="operator-dialog-skeleton-line"></span><span class="operator-dialog-skeleton-line"></span><span class="operator-dialog-skeleton-line"></span><span class="operator-dialog-skeleton-line"></span></div><p class="operator-dialog-skeleton-label" role="status" aria-live="polite">${esc(t('loading'))}</p>${dialogLoadingComposerMarkup()}</section>`;bindDialogCachedComposer(route);}
  }
  function cachedDialogMessageMarkup(route,page){
    const messages=(Array.isArray(page?.messages)?page.messages:[]).slice(-DIALOG_PREVIEW_MESSAGES_LIMIT);
    if(!messages.length)return esc(t('emptyHistory'));
    const template=document.createElement('template');
    template.innerHTML=messageMarkup(messages,route,{readOnly:true,canReply:()=>false,quoteItems:messages});
    passiveDialogPreview(template.content);
    return template.innerHTML;
  }
  function passiveDialogPreview(host){
    // A read proof authorizes this transcript, not actions or media requests.
    // Attachment hydration also explicitly skips provisional shells.
    // Standalone read-only views expose downloads inline; a cached dialog
    // keeps them in the same collapsed slot as its eventual live view.
    for(const actions of host.querySelectorAll('[data-media-actions]'))actions.hidden=true;
    for(const media of host.querySelectorAll('audio,video,source,img')){
      if(media.tagName==='IMG'&&/^data:image\//.test(media.getAttribute('src')||''))continue;
      media.removeAttribute('src');media.removeAttribute('srcset');media.removeAttribute('autoplay');
    }
    for(const button of host.querySelectorAll('button,input,select'))button.disabled=true;
  }
  function bindDialogCachedComposer(route){
    const composer=$('chatText');if(!composer)return;
    const key=contextKey('draft',route),controller=new AbortController();
    composer._dialogCacheDraftController=controller;
    composer.dataset.draftStorageKey=key;
    try{composer.value=route.compose_draft??sessionStorage.getItem(key)??'';}catch{}
    const autosize=()=>{composer.style.height='auto';composer.style.height=Math.min(180,Math.max(40,composer.scrollHeight||40))+'px';composer.style.overflowY=composer.scrollHeight>composer.clientHeight?'auto':'hidden';};
    const primary=()=>window.tenantDialogComposer?.paintPreviewPrimary?.(composer.closest('.operator-composer')?.querySelector('[data-dialog-preview-primary]'),Boolean(composer.value.trim()));
    composer.addEventListener('input',()=>{try{sessionStorage.setItem(composer.dataset.draftStorageKey||key,composer.value);}catch{}autosize();primary();},{signal:controller.signal});composer.style.height='40px';restoreCaseDraft(route,composer);if(composer.value)autosize();primary();
  }
  // Only fresh previews can be promoted: they have no live controls or
  // listeners to rebind other than the provisional draft and scroll handlers.
  const promotableDialogPreviews=new WeakSet();
  function patchDialogPreviewNode(node,fresh){
    if(node.id==='chatText')return; // Do not detach or rewrite the live editor.
    if(node.nodeType!==1){if(node.nodeValue!==fresh.nodeValue)node.nodeValue=fresh.nodeValue;return;}
    if(node.isEqualNode(fresh))return;
    const refreshAttributes=(node,fresh)=>{
      for(const {name} of [...node.attributes])if(!fresh.hasAttribute(name))node.removeAttribute(name);
      for(const {name,value} of fresh.attributes)if(node.getAttribute(name)!==value)node.setAttribute(name,value);
    };
    const key=child=>{
      if(child.nodeType!==1)return '';
      if(child.id)return '#'+child.id;
      if(child.matches('article[data-message-id]'))return 'message:'+child.dataset.messageId;
      if(child.hasAttribute('data-message-day'))return 'day:'+child.getAttribute('aria-label');
      const className=[...child.classList].find(name=>name.startsWith('operator-'));
      return className?child.tagName+':'+className:'';
    };
    refreshAttributes(node,fresh);
    const old=[...node.childNodes],byKey=new Map();
    for(const child of old){const id=key(child);if(id){const candidates=byKey.get(id)||[];candidates.push(child);byKey.set(id,candidates);}}
    const selected=new Set(),ordered=[];
    for(const [index,child] of [...fresh.childNodes].entries()){
      const id=key(child),candidate=id?byKey.get(id)?.find(item=>!selected.has(item)):old[index];
      const before=candidate&&!selected.has(candidate)&&candidate.nodeType===child.nodeType&&candidate.nodeName===child.nodeName&&(!id?!key(candidate):true)?candidate:null;
      if(before){patchDialogPreviewNode(before,child);ordered.push(before);selected.add(before);}
      else ordered.push(child);
    }
    for(const child of old)if(!selected.has(child))child.remove();
    let cursor=node.firstChild;
    for(const child of ordered){
      if(child===cursor)cursor=cursor.nextSibling;
      else node.insertBefore(child,cursor);
    }
  }
  function promoteDialogPreview(shell,markup){
    const template=document.createElement('template');template.innerHTML=markup;
    const chat=shell.querySelector('#chatRows');chat._dialogCacheScrollController?.abort();
    delete chat._dialogCacheScrollController;
    promotableDialogPreviews.delete(shell);
    patchDialogPreviewNode(shell,template.content.firstElementChild);
  }
  const hasDialogSourceTabs=route=>!route.case_attachment&&(route.provider==='operator_widget'||route.provider==='connect'&&(
    route.can_add_internal_comment===true||capabilities.operator_widget===true&&(route.wecall||/@(s\.whatsapp\.net|g\.us|lid)$/i.test(route.conversation_id||''))));
  function renderDialogPreviewControls(route,shell){
    // This route comes from the current authorized list. State selects a
    // decorative label only; cached permissions, revisions and handlers are
    // never restored. The full response owns all executable actions.
    const composer=shell.querySelector('.operator-composer');
    shell.querySelector('[data-dialog-preview-tabs]')?.remove();
    if(composer&&hasDialogSourceTabs(route))composer.insertAdjacentHTML('beforebegin',
      window.tenantDialogSourceTabs?.previewMarkup?.({source:route.provider==='operator_widget'?'widget':'whatsapp'})||'');
    for(const id of ['operatorAcceptAction','operatorActiveLifecycleActions'])shell.querySelector('#'+id)?.replaceChildren();
    const state=route.lifecycle_enabled&&route.lifecycle?.state;
    const action=['closed','dismissed'].includes(state)?'start':state==='waiting'?'accept':state==='accepted'?'close':'';
    if(action){
      const button=document.createElement('button');button.type='button';button.disabled=true;
      button.className=action==='close'?'outline':'primary';button.dataset.dialogPreviewLifecycle=action;button.dataset.operatorLifecycle=action;
      button.textContent=lifecycleText(action);decorateLifecycleAction(button,action);
      shell.querySelector(action==='close'?'#operatorActiveLifecycleActions':'#operatorAcceptAction')?.append(button);
    }
    for(const button of shell.querySelectorAll('button,input,select'))button.disabled=true;
  }
  function renderDialogCachedPreview(route,page,{newShell=false,receiptTranscript=null}={}){
    const content=$('operatorConversationContent'),header=$('operatorConversationHeader');
    if(!content)return;
    const key=dialogKey(route),existing=content.querySelector('[data-operator-dialog]');
    if(existing?.dataset.dialogKey===key&&existing.dataset.cacheProvisional==='true'&&existing.classList.contains('operator-dialog-cache-preview')){
      existing.setAttribute('aria-busy','true');historyRefreshError('');
      return;
    }
    if(header){
      header.className='operator-conversation-header';header.dataset.dialogPreviewHeader='true';header.innerHTML=dialogHeadMarkup(route);
      const identity=header.querySelector('.operator-conversation-head-copy');if(identity)identity.inert=true;
      for(const button of header.querySelectorAll('button:not([data-operator-back])'))button.disabled=true;
      hydrateAvatars();
    }
    const cachedHistory=receiptTranscript?'':cachedDialogMessageMarkup(route,page);
    if(!newShell&&existing?.querySelector('#chatRows')){
      existing.dataset.dialogKey=key;existing.dataset.cacheProvisional='true';existing.classList.add('operator-dialog-cache-preview');existing.classList.remove('operator-dialog-loading');existing.setAttribute('aria-busy','true');
      const chat=existing.querySelector('#chatRows');chat.dataset.dialogScrollRestoring='true';chat.innerHTML=cachedHistory;chat.dataset.scrollStorageKey=contextKey('scroll',route);
      if(chat.dataset.dialogScrollBound!=='true'){chat.dataset.dialogScrollBound='true';chat.addEventListener('scroll',()=>{if(chat.dataset.dialogScrollRestoring==='true')return;try{sessionStorage.setItem(chat.dataset.scrollStorageKey||contextKey('scroll',currentDialog),String(chat.scrollTop));}catch{}});}
      const error=existing.querySelector('#operatorChatError');error?.replaceChildren();
      for(const id of ['operatorEarlier','operatorLatestIncoming','operatorNewMessages']){const button=existing.querySelector('#'+id);if(button){button.hidden=true;button.disabled=true;}}
      for(const id of ['operatorAIReplyStatus','operatorSendReason']){const status=existing.querySelector('#'+id);if(status)status.textContent='';}
      existing.querySelector('#operatorAIContextUsage')?.setAttribute('hidden','');existing.querySelector('#operatorAcceptAction')?.replaceChildren();
      const source=existing.querySelector('#operatorComposerSource');if(source){source.hidden=true;source.replaceChildren();}
      const quote=existing.querySelector('#operatorReplyQuote');if(quote){quote.hidden=true;quote.replaceChildren();}
      const composer=existing.querySelector('#chatText');composer?._dialogCacheDraftController?.abort();
      if(composer){const draftKey=contextKey('draft',route);composer.dataset.draftStorageKey=draftKey;try{composer.value=route.compose_draft??sessionStorage.getItem(draftKey)??'';}catch{composer.value=route.compose_draft||'';}composer.style.height='40px';}
      const send=existing.querySelector('#sendChat');if(send){send.disabled=true;send.textContent='↑';}
      existing.querySelector('#operatorActiveLifecycleActions')?.replaceChildren();
      const copilot=existing.querySelector('#operatorCopilot');if(copilot)copilot.hidden=true;
      const backdrop=existing.querySelector('#operatorCopilotBackdrop');if(backdrop)backdrop.hidden=true;
      if(composer?._dialogAutosize){restoreCaseDraft(route,composer);afterLayout(()=>setTimeout(()=>{if(composer.isConnected)composer._dialogAutosize();},0));}else bindDialogCachedComposer(route);
    }else{
      content.innerHTML=dialogShellMarkup({...page,dialog:route},{firstMarkup:cachedHistory,preview:true});
      promotableDialogPreviews.add(content.firstElementChild);
      bindDialogCachedComposer(route);
    }
    const chat=$('chatRows');if(chat){
      if(receiptTranscript){
        // The receipt owns its detached read-only snapshot; the mounted view
        // may gain live controls only after the server confirms this route.
        const snapshot=receiptTranscript.firstElementChild.cloneNode(true);
        passiveDialogPreview(snapshot);
        chat.replaceChildren(...snapshot.childNodes);
      }
      const shell=content.querySelector('[data-operator-dialog]'),scrollKey=contextKey('scroll',route);
      chat.inert=true;passiveDialogPreview(chat);syncMessageDays(chat);
      renderDialogPreviewControls(route,shell);
      chat.dataset.dialogScrollRestoring='true';
      chat.dataset.scrollStorageKey=scrollKey;
      if(promotableDialogPreviews.has(shell)){
        const controller=new AbortController();chat._dialogCacheScrollController=controller;
        chat.addEventListener('scroll',()=>{
          if(chat.dataset.dialogScrollRestoring==='true')return;
          try{sessionStorage.setItem(scrollKey,String(chat.scrollTop));}catch{}
        },{signal:controller.signal});
      }
      try{sessionStorage.removeItem(scrollKey);}catch{}
      chat.scrollTop=chat.scrollHeight;
      const initialTop=chat.scrollTop;
      afterLayout(()=>{
        if(!chat.isConnected||!sameDialog(route,currentDialog)||shell.dataset.cacheProvisional!=='true')return;
        if(Math.abs(chat.scrollTop-initialTop)<1)chat.scrollTop=chat.scrollHeight;
        chat.dataset.dialogScrollRestoring='false';
      });
    }
  }
  function showCachedDialogRefreshError(route,error){
    const content=$('operatorConversationContent'),shell=content?.querySelector('[data-cache-provisional="true"]');
    if(!shell||!sameDialog(route,currentDialog))return;
    const status=Number(error?.status),denied=status===401||status===403||status===404||status===409||status===410||(status>=400&&status<500&&!([408,425,429].includes(status)));
    if(denied){
      dialogPageCache.delete(pageCacheKey(route));forgetDialogPreview(route);
      const message=error?.message||t('noAccess');$('chatText')?._dialogCacheDraftController?.abort();
      content.innerHTML=`<section class="operator-dialog-shell" data-dialog-key="${esc(dialogKey(route))}" role="status"><p class="operator-error">${esc(message)}</p></section>`;
      return;
    }
    let warning=$('operatorHistoryRefreshError');
    if(!warning){warning=document.createElement('div');warning.id='operatorHistoryRefreshError';warning.className='operator-error';warning.setAttribute('role','status');warning.setAttribute('aria-live','polite');shell.querySelector('#operatorChatError')?.before(warning);}
    warning.replaceChildren(document.createTextNode(({ru:'Не удалось обновить диалог. Черновик сохранён. ',az:'Dialoqu yeniləmək mümkün olmadı. Qaralama saxlanıldı. ',en:'Could not refresh the conversation. Your draft is saved. '})[i18n.language]||'Could not refresh the conversation. Your draft is saved. '));
    const retry=document.createElement('button');retry.type='button';retry.className='outline';retry.textContent=({ru:'Повторить',az:'Yenidən yoxla',en:'Retry'})[i18n.language]||'Retry';
    const owner=identity(member);retry.onclick=()=>{if(owner!==identity(member)||!sameDialog(route,currentDialog)||!retry.isConnected)return;void openDialog({...currentDialog},true,'',{keepGroupSource:true});};warning.append(retry);
  }
  function applyReadToDialogRows(targets){
    const key=route=>[route?.provider||'connect',String(route?.channel_id||''),String(route?.conversation_id||''),String(route?.lead_id||'')].join('\u0000');
    const selected=new Set((targets||[]).map(key));let removed=0,changed=false;
    rows=rows.map(row=>{
      if(row.group_sources?.length){
        const unreadSources=row.group_sources.filter(source=>Number(source.unread_count)>0);
        if(!unreadSources.length||unreadSources.some(source=>!selected.has(key(source))))return row;
        removed+=Number(row.unread_count)||0;changed=true;
        return {...row,unread_count:0,group_sources:row.group_sources.map(source=>({...source,unread_count:0}))};
      }
      if(!selected.has(key(row)))return row;
      removed+=Number(row.unread_count)||0;changed=true;
      return {...row,unread_count:0};
    });
    if(changed){if(lastUnreadCount!==null)badge(Math.max(0,lastUnreadCount-removed));renderRows(false,true);}
    return changed;
  }
  async function markDialogReadIfVisible(page=currentPage){
    const route=page?.dialog,chat=$('chatRows'),messages=page?.messages||[],last=messages[messages.length-1],readId=Object.prototype.hasOwnProperty.call(page||{},'read_through_message_id')?page.read_through_message_id:last?.id;
    const groupTargets=page?.group_read_targets;
    if(!route||route.archive_read_only||(embeddedConversation?.supportCase&&route.search_overview_read_only)||!last?.id||!(readId||groupTargets?.length)||displayedPage!==page||!chat?.isConnected||document.hidden||!inDialogsView()||!sameDialog(route,currentDialog))return;
    if(!atBottom(chat))return;
    if(page.anchor_message_id&&String(page.anchor_message_id)!==String(last.id))return;
    const owner=identity(member),generation=epoch,key=owner+':'+generation+':'+dialogKey(route);
    const signature=groupTargets?.length?JSON.stringify(groupTargets.map(item=>item.message_id)):readId;
    if(readMarkers.get(key)===signature||readInFlight.has(key))return;
    readInFlight.add(key);
    try{
      const targets=groupTargets?.length?groupTargets:[{provider:route.provider||'connect',lead_id:route.lead_id,channel_id:route.channel_id||'',conversation_id:route.conversation_id||'',message_id:readId,...(route.search_overview_read_only===true?{search_overview:true,search:route.search_overview_query}:{})}];
      for(const target of targets){
        if(owner!==identity(member)||generation!==epoch||!sameDialog(route,currentDialog))return;
        await api('dialogs/read','POST',target);
      }
      readMarkers.set(key,signature);
      if(owner===identity(member)){const refreshForStaleList=readRefreshAfterListFlight;readRefreshAfterListFlight=false;try{localStorage.setItem(readSyncKey(),String(Date.now())+':'+crypto.randomUUID());}catch{}listRevision++;listFlight=null;lastListAt=0;applyReadToDialogRows(targets);if(refreshForStaleList&&$('view-dialogs')?.classList.contains('active'))void refresh();}
    }
    catch(error){const status=$('operatorChatError');if(status&&owner===identity(member)&&sameDialog(route,currentDialog))status.textContent=error.message;}
    finally{readInFlight.delete(key);if(readMarkers.get(key)===signature&&owner===identity(member)&&sameDialog(route,currentDialog)&&currentPage!==page)void markDialogReadIfVisible(currentPage);}
  }
  function messageAuthor(m){
    // Older display snapshots omitted the type and sometimes the name.
    // Missing metadata does not prove a sender role or a system event.
    if(!m.author_type)return m.author_name||({ru:'Отправитель',az:'Göndərən',en:'Sender'})[i18n.language]||'Sender';
    if(m.author_type==='linked_phone')return 'WhatsApp';
    if(m.author_type==='ai'){
      if(m.direction==='outgoing'&&m.automation_kind==='repeat_contact'){
        return ({ru:'ИИ · Повторный контакт',az:'AI · Təkrar əlaqə',en:'AI · Follow-up'})[i18n.language]||'AI · Follow-up';
      }
      return t('aiAgent');
    }
    if(m.sending_number)return `${m.author_name||t('operator')} · ${m.sending_number}`;
    if(m.author_type==='operator'){
      if(m.author_name==='Unknown sender')return m.author_name;
      if((m.crm_employee_author||m.participant_jid)&&m.author_name&&!['Operator','WhatsApp operator'].includes(m.author_name))return m.author_name;
      return t('operator');
    }
    if(m.author_type==='employee')return `${m.author_name||t('groupParticipant')} · ${t('employee')}`;
    if(m.author_type==='participant')return m.author_name||t('groupParticipant');
    if(m.author_type==='customer')return m.author_name||t('customer');
    return t('system');
  }
  function mediaLabel(m){return m.message_type==='image'?t('photo'):['audio','voice'].includes(m.message_type)?t('voiceMessage'):m.message_type==='video'?t('video'):m.message_type==='document'?t('file'):t('attachment');}
  const attachmentName=m=>String(m.media_filename||m.file_name||'').trim();
  const attachmentStem=name=>name.replace(/\.[a-z0-9]{1,12}$/i,'');
  function technicalAttachmentName(name,id){
    return /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(attachmentStem(name))||
      !!id&&(name===id||attachmentStem(name)===id);
  }
  const isAttachmentMessage=m=>m?.source==='connect'&&m.external_id&&!['text','call_recording','call_missed','call_rejected','call_invalidated','call_observed'].includes(m.message_type);
  function attachmentCaption(m){
    const body=String(m.body||''),text=body.trim();
    return text===attachmentName(m)||technicalAttachmentName(text,m.external_id)?'':body;
  }
  function attachmentLabel(m,servedName='',mime=''){
    const stored=attachmentName(m),name=stored||servedName;
    const declared=attachmentStem(servedName).toLowerCase()==='attachment'?'':servedName;
    const original=[stored,declared].find(value=>value&&!technicalAttachmentName(value,m.external_id));
    if(original)return original;
    const type=String(mime||m.media_mime_type||m.media_content_type||'').toLowerCase();
    const extension=(name||attachmentCaption(m)||String(m.body||'')).match(/\.([a-z0-9]+)$/i)?.[1]?.toLowerCase();
    const key=type==='application/pdf'||extension==='pdf'?'pdf':
      m.message_type==='image'||type.startsWith('image/')?'image':
      m.message_type==='video'||type.startsWith('video/')?'video':
      ['audio','voice','voice_message','ptt'].includes(m.message_type)||type.startsWith('audio/')?'audio':'attachment';
    return ({
      ru:{pdf:'Документ PDF',image:'Изображение',video:'Видео',audio:'Голосовое',attachment:'Вложение'},
      az:{pdf:'PDF sənədi',image:'Şəkil',video:'Video',audio:'Səsli mesaj',attachment:'Qoşma'},
      en:{pdf:'PDF document',image:'Image',video:'Video',audio:'Voice message',attachment:'Attachment'}
    }[i18n.language]||{})[key]||mediaLabel(m);
  }
  const quotedMessagePreview=m=>['contact','location'].includes(m.message_type)?sharedMessageCopy()[m.message_type]:isAttachmentMessage(m)?attachmentCaption(m)||attachmentLabel(m):m.body||mediaLabel(m);

  function sharedMessageMarkup(message){
    const copy=sharedMessageCopy(),kind=message.message_type;
    let content='';
    if(kind==='contact'&&Array.isArray(message.contacts)){
      content=message.contacts.filter(contact=>contact&&typeof contact==='object').map(contact=>{
        const phones=Array.isArray(contact.phones)?contact.phones.filter(phone=>typeof phone==='string'&&/^\+?\d{3,20}$/.test(phone)):[];
        return `<div>${contact.name?`<div data-user-content>${esc(contact.name)}</div>`:''}${phones.map(phone=>`<div><a href="tel:${esc(phone)}">${esc(phone)}</a></div>`).join('')}</div>`;
      }).join('');
    }else if(kind==='location'&&message.location){
      const {latitude,longitude,name,address}=message.location;
      if(Number.isFinite(latitude)&&Number.isFinite(longitude)&&Math.abs(latitude)<=90&&Math.abs(longitude)<=180){
        const point=`${latitude}, ${longitude}`;
        const link='https://www.google.com/maps/search/?api=1&query='+encodeURIComponent(point);
        content=`${name?`<div data-user-content>${esc(name)}</div>`:''}<div data-user-content>${esc(address||point)}</div><a href="${esc(link)}" target="_blank" rel="noopener noreferrer">${esc(copy.map)}</a>`;
      }
    }
    return `<div class="operator-media-card" data-shared-message="${kind}"><strong>${esc(copy[kind])}</strong>${content}</div>`;
  }
  function mediaAnalysisLabel(message){
    const audio=['audio','voice','voice_message','ptt'].includes(String(message.message_type||'').toLowerCase());
    const state=message.has_transcription?'completed':audio&&(!message.analysis_state||['completed','not_requested'].includes(message.analysis_state))?'no_transcript':message.analysis_state||'not_requested';
    const labels={no_transcript:{ru:'Нет сохранённой транскрипции',az:'Saxlanmış transkripsiya yoxdur',en:'No saved transcript'},file_unavailable:{ru:'Файл не загружен',az:'Fayl yüklənməyib',en:'File could not be loaded'},unsupported:{ru:'Формат не поддерживается',az:'Format dəstəklənmir',en:'Unsupported format'},transcription_unavailable:{ru:'Транскрипция недоступна',az:'Transkripsiya əlçatan deyil',en:'Transcription unavailable'},completed:{ru:'Транскрипция сохранена',az:'Transkripsiya saxlanılıb',en:'Transcript saved'},pending:{ru:'Ожидает AI-анализа',az:'AI təhlilini gözləyir',en:'Awaiting AI analysis'},processing:{ru:'AI-анализ выполняется',az:'AI təhlili aparılır',en:'AI analysis in progress'},failed:{ru:'Ошибка AI-анализа',az:'AI təhlili xətası',en:'AI analysis failed'},disabled:{ru:'AI-анализ отключён',az:'AI təhlili söndürülüb',en:'AI analysis disabled'},not_required:{ru:'AI-анализ не требуется',az:'AI təhlili tələb olunmur',en:'AI analysis not required'},not_requested:{ru:'AI-анализ не запускался',az:'AI təhlili başladılmayıb',en:'AI analysis has not been requested'}};
    labels.visual_completed={ru:'Анализ вложения сохранён',az:'Əlavənin təhlili saxlanılıb',en:'Attachment analysis saved'};
    labels.visual_partial={ru:'Сохранён частичный анализ вложения',az:'Əlavənin qismən təhlili saxlanılıb',en:'Partial attachment analysis saved'};
    return (labels[state]||labels.not_requested)[i18n.language];
  }
  function mediaAction(m){return m.message_type==='image'?t('openPhoto'):['audio','voice'].includes(m.message_type)?t('openAudio'):m.message_type==='video'?t('openVideo'):t('viewAttachment');}
  function duration(value){const seconds=Number(value);if(!Number.isFinite(seconds)||seconds<0)return '';const whole=Math.round(seconds);return String(Math.floor(whole/60)).padStart(1,'0')+':'+String(whole%60).padStart(2,'0');}
  function mediaSize(value){const bytes=Number(value);if(!Number.isSafeInteger(bytes)||bytes<=0)return t('mediaSizeUnknown');if(bytes<1024)return `${bytes} B`;if(bytes<1024*1024)return `${Math.round(bytes/1024)} KB`;return `${(bytes/(1024*1024)).toFixed(1)} MB`;}
  function audioDiagnostics(message){
    if(message.source!=='connect'||!['audio','voice','voice_message','ptt'].includes(String(message.message_type||'').toLowerCase()))return '';
    const copy={ru:{title:'Диагностика аудио',empty:'Нет сохранённой причины анализа',status:'Статус',code:'Код',stage:'Этап',at:'Запись',receipt:'Сохранённый анализ',missingReceipt:'Исходная запись анализа не сохранена',proof:'Сбой до AI в этой записи подтверждён',yes:'Да',no:'Не подтверждён'},az:{title:'Səs diaqnostikası',empty:'Təhlilin səbəbi saxlanmayıb',status:'Status',code:'Kod',stage:'Mərhələ',at:'Qeyd',receipt:'Saxlanmış təhlil',missingReceipt:'İlkin təhlil qeydi saxlanmayıb',proof:'Bu qeyddə AI-dən əvvəl xəta təsdiqlənib',yes:'Bəli',no:'Təsdiqlənməyib'},en:{title:'Audio diagnostics',empty:'No saved analysis reason',status:'Status',code:'Code',stage:'Stage',at:'Record',receipt:'Saved analysis receipt',missingReceipt:'No original analysis receipt saved',proof:'Pre-AI failure of this receipt is proven',yes:'Yes',no:'Not proven'}}[i18n.language]||{title:'Audio diagnostics',empty:'No saved analysis reason',status:'Status',code:'Code',stage:'Stage',at:'Record',receipt:'Saved analysis receipt',missingReceipt:'No original analysis receipt saved',proof:'Pre-AI failure of this receipt is proven',yes:'Yes',no:'Not proven'};
    const diagnostic=message.analysis_diagnostic,receipt=message.analysis_receipt_diagnostic;
    const saved=receipt?`<hr><strong>${esc(copy.receipt)}</strong><div>${esc(copy.status)}: ${esc(receipt.status)}</div><div>${esc(copy.code)}: ${esc(receipt.code)}</div><div>${esc(copy.stage)}: ${esc(receipt.stage)}</div><div>${esc(copy.at)}: ${esc(i18n.date(receipt.at))}</div><div>${esc(copy.proof)}: ${esc(receipt.pre_dispatch_proven===true?copy.yes:copy.no)}</div>`:`<div>${esc(copy.missingReceipt)}</div>`;
    return `<details data-audio-diagnostic data-audio-message-id="${esc(message.id||message.external_id||'')}"><summary>${esc(copy.title)} · ${esc(i18n.date(message.happened_at||message.created_at))}</summary><div>ID: <code>${esc(message.external_id||'')}</code></div>${diagnostic?`<div>${esc(copy.status)}: ${esc(diagnostic.status||'unknown')}</div><div>${esc(copy.code)}: ${esc(diagnostic.code||'unknown')}</div>${mediaAdmissionReason(diagnostic.code)?`<div>${esc(mediaAdmissionReason(diagnostic.code))}</div>`:''}<div>${esc(copy.stage)}: ${esc(diagnostic.stage||'unknown')}</div>${diagnostic.at?`<div>${esc(copy.at)}: ${esc(i18n.date(diagnostic.at))}</div>`:''}`:`<div>${esc(copy.empty)}</div>`}${saved}</details>`;
  }
  function attachmentUrl(item,route,download=false){const leadId=item.source_lead_id||route?.lead_id;if(!leadId||!item.external_id)return '';const guard=route?.case_attachment;const query=new URLSearchParams({lead_id:String(leadId),message_id:String(item.external_id),channel_id:String(item.source_channel_id||route?.channel_id||''),conversation_id:String(item.source_conversation_id||route?.conversation_id||''),expected_tenant_id:String(member?.tenant_id||''),expected_user_id:String(member?.telegram_id||''),...(route?.owner_overview_read_only===true?{owner_overview:'1'}:{}),...(route?.observed_operator_id?{observed_operator_id:route.observed_operator_id}:{}),...(route?.search_overview_read_only===true?{search_overview:'1',search:String(route.search_overview_query||searchValue($('operatorSearch'))).trim()}:{}),...(download?{download:'1'}:{}),...(download&&guard&&String(item.id)===guard.message_id?{case_id:guard.case_id,case_message_id:guard.message_id,case_version:String(guard.version)}:{})});return '/api/platform/crm/chat/attachment?'+query;}
  const photoLoadLabel=()=>({ru:'Нажмите, чтобы загрузить фото',az:'Şəkli yükləmək üçün toxunun',en:'Tap to load photo'}[i18n.language]||'Tap to load photo');
  function photoPreviewMarkup(message){const thumbnail=String(message.media_thumbnail||''),safe=thumbnail.length<=24023&&/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/.test(thumbnail);return `${safe?`<img data-media-thumbnail src="${esc(thumbnail)}" alt="">`:`<svg data-photo-placeholder aria-hidden="true" width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8" cy="8" r="2"/><path d="m3 17 6-6 4 4 3-3 5 5"/></svg>`}<span>${esc(t('photo'))}</span><small>${esc(photoLoadLabel())}</small>`;}
  function missedCallLabel(video){return ({ru:video?'Пропущенный видеозвонок':'Пропущенный звонок',az:video?'Buraxılmış videozəng':'Buraxılmış zəng',en:video?'Missed video call':'Missed call'}[i18n.language]||'Missed call');}
  function rejectedCallLabel(video){return ({ru:video?'Отклонённый входящий видеозвонок':'Отклонённый входящий звонок',az:video?'Rədd edilmiş daxil olan videozəng':'Rədd edilmiş daxil olan zəng',en:video?'Rejected incoming video call':'Rejected incoming call'}[i18n.language]||'Rejected incoming call');}
  function observedCallLabel(video){return ({ru:video?'Входящий видеозвонок · результат неизвестен':'Входящий звонок · результат неизвестен',az:video?'Daxil olan videozəng · nəticə məlum deyil':'Daxil olan zəng · nəticə məlum deyil',en:video?'Incoming video call · outcome unknown':'Incoming call · outcome unknown'}[i18n.language]||'Incoming call · outcome unknown');}
  function invalidatedCallLabel(video){return ({ru:video?'Статус видеозвонка уточнён':'Статус звонка уточнён',az:video?'Videozəngin statusu dəqiqləşdirildi':'Zəngin statusu dəqiqləşdirildi',en:video?'Video call status corrected':'Call status corrected'}[i18n.language]||'Call status corrected');}
  function callRecordingCopy(){const labels={
    ru:{inbound:'Входящий звонок WhatsApp',outbound:'Исходящий звонок WhatsApp',unknown:'Звонок WhatsApp',gaps:'Возможны пропуски аудио',expired:'Срок хранения записи истёк',archived:'Привязано владельцем к архивному диалогу',source:'Источник'},
    az:{inbound:'Daxil olan WhatsApp zəngi',outbound:'Gedən WhatsApp zəngi',unknown:'WhatsApp zəngi',gaps:'Səsdə boşluqlar ola bilər',expired:'Yazının saxlanma müddəti bitib',archived:'Sahib tərəfindən arxiv dialoquna bağlanıb',source:'Mənbə'},
    en:{inbound:'Incoming WhatsApp call',outbound:'Outgoing WhatsApp call',unknown:'WhatsApp call',gaps:'Audio may contain gaps',expired:'Recording has expired',archived:'Linked to an archived conversation by the owner',source:'Source'}
  };return labels[i18n.language]||labels.en;}
  const isDirectConnectDialog=route=>route?.provider==='connect'&&route.customer_kind==='contact'&&route.conversation_kind!=='group'&&!/@g[.]us$/i.test(route.conversation_id||'');
  const reactionEmoji=['👍','❤️','😂','😮','😢','🙏'];
  const reactionEndpoint='/api/platform/crm/chat/reaction';
  const reactionCopy=key=>({
    ru:{action:'Реакция',peers:'Реакции собеседников',remove:'Снять реакцию',check:'Проверить реакцию',unknown:'Результат отправки реакции пока неизвестен.',failed:'Реакция недоступна для этого сообщения.'},
    az:{action:'Reaksiya',peers:'Digər iştirakçıların reaksiyaları',remove:'Reaksiyanı sil',check:'Reaksiyanı yoxla',unknown:'Reaksiyanın göndərilmə nəticəsi hələ məlum deyil.',failed:'Bu mesaj üçün reaksiya əlçatan deyil.'},
    en:{action:'Reaction',peers:'Reactions from others',remove:'Remove reaction',check:'Check reaction',unknown:'The reaction is not confirmed yet.',failed:'Reactions are unavailable for this message.'}
  }[i18n.language]||{})[key]||key;
  function reactionMarkup(message){
    const own=message.wa_reaction||message.own_reaction;
    const peers=message.wa_peer_reactions||message.peer_reactions||[];
    if(!message.wa_reaction_available&&!own&&!peers.length)return '';
    return `<span class="operator-reaction-row" data-whatsapp-reactions ${own||peers.length?'':'hidden'}><span data-whatsapp-reaction aria-label="${esc(reactionCopy('action'))}" ${own?'':'hidden'}>${esc(own||'')}</span>${peers.map(({emoji,count})=>`<span class="operator-peer-reaction" title="${esc(reactionCopy('peers'))}">${esc(emoji)}${count>1?` <small>${esc(count)}</small>`:''}</span>`).join('')}</span>`;
  }
  function paintReactions(article,message){
    if(!article)return;
    const row=article.querySelector('[data-whatsapp-reactions]');
    const markup=reactionMarkup(message);
    if(row){row.insertAdjacentHTML('beforebegin',markup);row.remove();}
    else if(markup)article.querySelector('footer > .operator-message-actions')?.insertAdjacentHTML('afterbegin',markup);
  }
  function dialogMessageMarkup(items,route=currentDialog){
    return messageMarkup(items,route,{offerPhoneLookup:Boolean(embeddedConversation?.onPhoneLookup)});
  }
  function groupSourceAttribution(sources){
    if(!Array.isArray(sources)||!sources.length)return '';
    const labels=({ru:{outgoing:'Отправлено через',incoming:'Получено в'},az:{outgoing:'Göndərilən mənbə',incoming:'Qəbul edən mənbələr'},en:{outgoing:'Sent via',incoming:'Received on'}})[i18n.language]||{outgoing:'Sent via',incoming:'Received on'};
    const line=direction=>{
      const names=[...new Set(sources.filter(s=>s?.direction===direction&&typeof s.channel_name==='string'&&s.channel_name.trim()).map(s=>s.channel_name.trim()))];
      return names.length?`<span class="operator-message-source-line" data-group-source="${direction}"><span>${esc(labels[direction])}:</span> <span data-user-content>${esc(names.join(', '))}</span></span>`:'';
    };
    const lines=line('outgoing')+line('incoming');
    return lines?`<span class="operator-message-sources">${lines}</span>`:'';
  }
  const messageLocale=()=>({ru:'ru-RU',az:'az-AZ',en:'en-GB'})[i18n.language]||'en-GB';
  const messageClockFormatters=new Map();
  function formatMessageStamp(value,options,cache){
    if(!value||!Number.isFinite(Date.parse(value)))return '';
    const locale=messageLocale();
    if(!cache.has(locale))cache.set(locale,new Intl.DateTimeFormat(locale,options));
    return cache.get(locale).format(new Date(value));
  }
  const messageClock=value=>formatMessageStamp(value,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'},messageClockFormatters);
  function messageDay(value){
    if(!value)return '';
    const date=value instanceof Date?value:new Date(value);
    if(!Number.isFinite(date.getTime()))return '';
    const pad=number=>String(number).padStart(2,'0');
    return [pad(date.getDate()),pad(date.getMonth()+1),String(date.getFullYear()).padStart(4,'0')].join('.');
  }
  function messageDayContext(now=new Date()){
    const yesterday=new Date(now.getFullYear(),now.getMonth(),now.getDate()-1);
    const [todayLabel,yesterdayLabel]=({ru:['Сегодня','Вчера'],az:['Bu gün','Dünən'],en:['Today','Yesterday']})[i18n.language]||['Today','Yesterday'];
    return {today:messageDay(now),priorDay:messageDay(yesterday),todayLabel,yesterdayLabel};
  }
  const messageDayLabel=(day,context)=>!day?'':day===context.today?context.todayLabel:day===context.priorDay?context.yesterdayLabel:day;
  const visibleHistoryDays=new WeakMap();
  function updateVisibleHistoryDay(history,tools,scroller=history){
    if(!history||!tools||!scroller||!history.isConnected)return;
    let state=visibleHistoryDays.get(history);
    if(!state){
      const label=document.createElement('span');
      label.className='operator-history-date';label.hidden=true;
      const refresh=()=>{
        state.frame=0;
        if(!history.isConnected||!state.label.isConnected)return;
        const rows=state.rows;
        if(!rows.length){state.label.hidden=true;state.label.textContent='';return;}
        const atEnd=state.scroller.scrollHeight-state.scroller.clientHeight-state.scroller.scrollTop<=3;
        let row=rows[rows.length-1];
        if(!state.starting&&!atEnd&&state.scroller.clientHeight){
          const top=state.scroller.getBoundingClientRect().top+state.scroller.clientTop;
          let lo=0,hi=rows.length-1;
          while(lo<hi){
            const mid=(lo+hi)>>1;
            if(rows[mid].getBoundingClientRect().bottom<=top+1)lo=mid+1;else hi=mid;
          }
          row=rows[lo];
        }
        const day=messageDay(row.dataset.messageAt||row.querySelector('.operator-message-meta time[datetime],:scope > time[datetime]')?.dateTime);
        const next=messageDayLabel(day,messageDayContext());
        if(state.label.textContent!==next)state.label.textContent=next;
        if(state.label.title!==day)state.label.title=day;
        state.label.hidden=!day;
        if(state.scroller.clientHeight)state.starting=false;
      };
      state={label,rows:[],frame:0,starting:true,scroller,queue:()=>{if(!state.frame)state.frame=(window.requestAnimationFrame||window.setTimeout)(refresh);}};
      visibleHistoryDays.set(history,state);
      scroller.addEventListener('scroll',state.queue,{passive:true});
    }
    if(state.label.parentElement!==tools)tools.append(state.label);
    state.rows=Array.from(history.children).filter(row=>row.dataset.messageAt||
      row.querySelector('.operator-message-meta time[datetime],:scope > time[datetime]'));
    if(!state.rows.length)state.starting=true;
    state.queue();
  }
  function syncMessageDays(chat){
    let previous='';
    const context=messageDayContext();
    for(const row of [...chat.children]){
      if(row.hasAttribute('data-message-day'))continue;
      const stamp=row.dataset.messageAt||row.querySelector('.operator-message-meta time[datetime],:scope > time[datetime]')?.dateTime;
      const day=messageDay(stamp);
      const prior=row.previousElementSibling;
      const divider=prior?.hasAttribute('data-message-day')?prior:null;
      if(day&&previous!==day){
        const node=divider||document.createElement('div');
        if(!divider){node.className='operator-message-day';node.dataset.messageDay='';node.setAttribute('role','separator');row.before(node);}
        const label=messageDayLabel(day,context);
        if(node.textContent!==label||node.title!==day){node.textContent=label;node.title=day;node.setAttribute('aria-label',day);}
      }else divider?.remove();
      if(day)previous=day;
    }
    // No orphan divider after a removed last message.
    while(chat.lastElementChild?.hasAttribute('data-message-day'))chat.lastElementChild.remove();
    const tools=chat.previousElementSibling;
    if(tools?.matches('.operator-history-tools'))updateVisibleHistoryDay(chat,tools);
  }
  const compactMessageAuthor=m=>m.author_type&&m.sending_number&&!['ai','linked_phone'].includes(m.author_type)?m.author_name||t('operator'):messageAuthor(m);
  const isGroupMessageRoute=route=>route?.customer_kind==='group'||route?.conversation_kind==='group'||/@g[.]us$/i.test(route?.conversation_id||'');
  function groupCustomerPhone(m,route){
    if((m.author_type!=='participant'&&m.author_type!=='customer')||m.direction!=='incoming')return '';
    if(!isGroupMessageRoute(route))return '';
    const phone=m.participant_phone;
    if(typeof phone!=='string'||!/^\+[1-9][0-9]{7,14}$/.test(phone))return '';
    const name=String(m.author_name||'').trim();
    return /^\+?[0-9 ().-]+$/.test(name)&&name.replace(/\D/g,'')===phone.slice(1)?'':phone;
  }
  function groupParticipantPhoneMarkup(m,route){
    const phone=groupCustomerPhone(m,route);
    return phone?`<span class="operator-message-participant-phone" data-user-content>· ${esc(phone)}</span>`:'';
  }
  function quotedAuthor(m,route){
    const phone=groupCustomerPhone(m,route);
    return compactMessageAuthor(m)+(phone?' · '+phone:'');
  }
  function messageFooter(m,route,author,actions=''){
    const stamp=m.happened_at||m.created_at, clock=messageClock(stamp);
    const copy=({ru:{details:'Детали сообщения',date:'Дата и время',sender:'Номер отправки',recipient:'Кому'},
      az:{details:'Mesajın detalları',date:'Tarix və vaxt',sender:'Göndərən nömrə',recipient:'Kimə'},
      en:{details:'Message details',date:'Date and time',sender:'Sending number',recipient:'To'}})[i18n.language]||{details:'Message details',date:'Date and time',sender:'Sending number',recipient:'To'};
    const sources=groupSourceAttribution(m.sources);
    const details=clock||sources||m.sending_number||m.recipient_name?`<details class="operator-message-details"><summary aria-label="${esc(copy.details)}" title="${esc(copy.details)}">⋯</summary><div class="operator-message-detail-panel"><strong>${esc(copy.details)}</strong>${clock?`<span>${esc(copy.date)}: ${esc(i18n.date(stamp))}</span>`:''}${m.sending_number?`<span>${esc(copy.sender)}: ${esc(m.sending_number)}</span>`:''}${m.recipient_name?`<span>${esc(copy.recipient)}: ${esc(m.recipient_name)}</span>`:''}${sources}</div></details>`:'';
    return `<footer class="operator-message-meta"><div class="operator-message-origin">${author}${groupParticipantPhoneMarkup(m,route)}</div><div class="operator-message-actions">${reactionMarkup(m)}${clock?`<time datetime="${esc(new Date(stamp).toISOString())}">${esc(clock)}</time>`:''}${details}<span class="operator-message-actions" data-message-footer-actions>${actions}</span></div></footer>`;
  }
  const quoteChannel=(m,route)=>String(m.source_channel_id||route?.channel_id||'');
  const quoteConversation=(m,route)=>String(m.source_conversation_id||route?.conversation_id||'');
  const quoteRowId=m=>String(m?.id||m?.external_id||'');
  const quoteRowAttributes=(m,route)=>`data-provider-message-id="${esc(m.provider_message_id||'')}" data-quote-source="${esc(quoteChannel(m,route))}" data-quote-conversation="${esc(quoteConversation(m,route))}"`;
  function jumpQuotedMessage(host,jump,options={block:'center'}){
    const {quoteJump,quoteSource,quoteConversation,quoteRow}=jump.dataset;
    if(!quoteJump)return false;
    const targets=[...host.querySelectorAll('[data-provider-message-id]')].filter(node=>
      node.dataset.providerMessageId===quoteJump&&node.dataset.quoteSource===quoteSource
      &&node.dataset.quoteConversation===quoteConversation&&(!quoteRow||node.dataset.messageId===quoteRow));
    if(targets.length!==1)return false;
    targets[0].scrollIntoView?.(options);
    return true;
  }
  function messageMarkup(items,route=currentDialog,{readOnly=false,offerPhoneLookup=false,quoteItems=null,canReply=null}={}){const restricted=route?.owner_overview_read_only===true||route?.search_overview_read_only===true;readOnly=readOnly||restricted;return items.map((m,index)=>{
    if(m.message_type==='call_recording'&&m.call_recording){
      const recording=m.call_recording,query=new URLSearchParams({expected_tenant_id:String(member?.tenant_id||''),expected_user_id:String(member?.telegram_id||'')}),expired=Date.parse(recording.expires_at)<=Date.now();
      const copy=callRecordingCopy(),title=['inbound','outbound'].includes(recording.direction)?copy[recording.direction]:copy.unknown;
      const callTime=messageFooter(m,route,'');
      return `<article class="operator-message operator-message-system" data-message-id="${esc(m.id)}"><strong>${esc(title)}</strong>${expired?`<p>${esc(copy.expired)}</p>`:`<audio data-test-call-audio style="display:block;max-width:100%;margin-top:8px" controls preload="none" src="/api/platform/test-call-recordings/${encodeURIComponent(recording.id)}?${esc(query)}"></audio>${recording.complete?'':`<p>${esc(copy.gaps)}</p>`}`}${recording.archived_owner_binding?`<small>${esc(copy.archived)}${recording.account_number?` · ${esc(copy.source)} +${esc(recording.account_number)}`:''}</small>`:''}${callTime}</article>`;
    }
    const rejected=m.message_type==='call_rejected',invalidated=m.message_type==='call_invalidated',observed=m.message_type==='call_observed';
    const missed=m.message_type==='call_missed'||rejected||invalidated||observed;
    const deleted=m.message_deleted===true;
    const shared=!deleted&&m.source==='connect'&&['contact','location'].includes(m.message_type);
    const media=!deleted&&!shared&&m.source==='connect'&&!missed&&m.message_type!=='text'&&m.external_id;
    const transcript=!deleted&&m.has_transcription&&(m.audio_transcript||m.body)?`<details data-audio-transcript><summary>${t('showTranscript')}</summary><div data-user-content>${esc(m.audio_transcript||m.body)}</div></details>`:'';
    const participantMenu=!readOnly&&!deleted&&m.author_type==='participant'&&m.participant_jid;
    const author=participantMenu?`<span class="operator-participant-name" data-participant-menu="${esc(m.id)}" data-participant-jid="${esc(m.participant_jid)}" role="button" tabindex="0" aria-label="${esc(t('editParticipantName'))}" data-user-content>${esc(compactMessageAuthor(m))}</span>`:`<span data-user-content${isDirectConnectDialog(route)&&m.source==='connect'&&m.direction==='incoming'&&m.author_type==='customer'?' data-direct-message-author':''}>${esc(compactMessageAuthor(m))}</span>`;const reply=!deleted&&!missed&&!restricted&&(!readOnly||canReply?.(m))&&route?.provider==='connect'&&!route.wecall&&m.id&&['incoming','outgoing'].includes(m.direction)?`<button type="button" class="operator-reply-action" data-reply-message="${esc(m.id)}" aria-label="${esc(replyText('action'))}" title="${esc(m.provider_message_id?replyText('action'):replyText('unavailable'))}"><span aria-hidden="true">${m.direction==='outgoing'?'→':'←'}</span></button>`:'';
    const directAudio=media&&['audio','voice','voice_message','ptt'].includes(String(m.message_type||'').toLowerCase());
    const video=media&&m.message_type==='video';
    const fileActuators=media&&!video?`${readOnly?'':`<button type="button" data-media-menu-load>${esc(t('loadAttachment'))}</button>`}<button type="button" data-media-download="${esc(attachmentUrl(m,route,true))}">${esc(t('downloadAttachment'))}</button>`:'';
    const audioActions=directAudio?`<div data-media-actions ${readOnly?'':'hidden'}>${fileActuators}${m.id&&!readOnly?`<div data-audio-transcription-menu data-message-row-id="${esc(m.id)}" data-message-id="${esc(m.external_id)}" hidden><span data-audio-transcription-status role="status" aria-live="polite"></span><div data-audio-transcription-actions></div></div>`:''}</div>`:'';
    const mediaActions=media&&!directAudio&&!video?`<div data-media-actions ${readOnly?'':'hidden'}>${fileActuators}</div>`:'';
    const knownSize=m.media_size_bytes!==undefined&&m.media_size_bytes!==null&&m.media_size_bytes!==''&&Number.isSafeInteger(Number(m.media_size_bytes))&&Number(m.media_size_bytes)>0;
    const mediaMeta=!knownSize?'':mediaSize(m.media_size_bytes);
    const widgetAttachment=route?.provider==='operator_widget'&&m.widget_attachment===true;
    const caption=widgetAttachment?[m.body,({ru:'Вложение',az:'Qoşma',en:'Attachment'})[i18n.language]].filter(Boolean).join(' · '):media?attachmentCaption(m):m.body;
    const label=media?attachmentLabel(m):'';
    const quoteMatches=!deleted&&m.quoted_provider_message_id?(quoteItems||(readOnly?items:currentPage?.messages||items)).filter(item=>
      item.provider_message_id===m.quoted_provider_message_id&&quoteChannel(item,route)===quoteChannel(m,route)
      &&quoteConversation(item,route)===quoteConversation(m,route)):[];
    const original=quoteMatches.length===1?quoteMatches[0]:null;
    const quote=!deleted&&m.quoted_provider_message_id?`<button type="button" class="operator-quote" data-quote-jump="${esc(m.quoted_provider_message_id)}" data-quote-source="${esc(quoteChannel(m,route))}" data-quote-conversation="${esc(quoteConversation(m,route))}" data-quote-row="${esc(quoteRowId(original))}">${original?`<span class="operator-quote-author" data-user-content>${esc(quotedAuthor(original,route))}</span><span class="operator-quote-preview" data-user-content>${esc(String(quotedMessagePreview(original)).slice(0,160))}</span>`:esc(({ru:'Исходное сообщение не загружено',az:'Orijinal mesaj yüklənməyib',en:'Original message is not loaded'}[i18n.language]||'Original message is not loaded'))}</button>`:'';
    const deletedLabel=deleted&&(globalThis.window?.tenantWhatsAppMessageActions?.t('messageDeleted')||({ru:'Сообщение удалено',az:'Mesaj silinib',en:'Message deleted'}[i18n.language]||'Message deleted'));
    const content=deleted?`<div class="operator-message-deleted" data-message-deleted>${esc(deletedLabel)}</div>`:missed?`<div ${observed?'data-observed-call':invalidated?'data-invalidated-call':rejected?'data-rejected-call':'data-missed-call'}>${esc(observed?observedCallLabel(m.call_is_video===true):invalidated?invalidatedCallLabel(m.call_is_video===true):rejected?rejectedCallLabel(m.call_is_video===true):missedCallLabel(m.call_is_video===true))}</div>`:shared?sharedMessageMarkup(m):media?`${caption&&!m.has_transcription?`<div class="operator-message-caption" data-user-content>${esc(caption)}</div>`:''}<div class="operator-media-card" ${directAudio?'data-native-audio="true" data-chat-attachment="'+esc(m.external_id)+'" data-connect-media="true" data-attachment-lead-id="'+esc(m.source_lead_id||'')+'" data-channel-id="'+esc(m.source_channel_id||route.channel_id)+'" data-conversation-id="'+esc(m.source_conversation_id||route.conversation_id)+'" data-media-kind="'+esc(m.message_type)+'"':'data-chat-attachment="'+esc(m.external_id)+'" data-connect-media="true" data-attachment-lead-id="'+esc(m.source_lead_id||'')+'" data-channel-id="'+esc(m.source_channel_id||route.channel_id)+'" data-conversation-id="'+esc(m.source_conversation_id||route.conversation_id)+'" data-media-kind="'+esc(m.message_type)+'"'} data-message-row-id="${esc(m.id||'')}" data-media-filename="${esc(m.media_filename||m.file_name||'')}" data-media-version="${esc(m.media_version||'')}" data-media-duration="${esc(m.duration_seconds||'')}">${directAudio?`<div class="operator-audio-heading"><span data-media-title>${esc(label)}${Number.isFinite(Number(m.duration_seconds))&&Number(m.duration_seconds)>0?` <span class="operator-audio-duration">· ${esc(duration(m.duration_seconds))}</span>`:``}</span><span class="operator-media-file-meta" data-media-meta>${esc(mediaMeta)}</span></div><div class="operator-audio-controls" aria-disabled="true" inert><audio class="operator-native-audio" controls preload="none" tabindex="-1" aria-label="${esc(label)}"></audio></div><button type="button" data-media-open hidden>${esc(t('loadAttachment'))}</button>${audioActions}`:`<span data-media-title>${esc(label)}</span><button type="button" class="outline" data-media-open ${video?'hidden':m.message_type==='image'?`data-photo-preview aria-label="${esc(photoLoadLabel())}"`:``}>${m.message_type==='image'?photoPreviewMarkup(m):esc(mediaAction(m))}</button>${mediaActions}`}<span data-media-load-status role="status" aria-live="polite"></span>${directAudio||m.message_type==='image'?`<details class="${directAudio?'operator-audio-analysis':'operator-photo-analysis'}"><summary>${esc(({ru:'AI-анализ',az:'AI təhlili',en:'AI analysis'})[i18n.language]||'AI analysis')}</summary><span class="operator-media-analysis sub">${esc(mediaAnalysisLabel(m))}</span></details>`:`<span class="operator-media-analysis sub">${esc(mediaAnalysisLabel(m))}</span>`}${directAudio?'':`<span class="operator-media-file-meta" data-media-meta>${esc(mediaMeta)}</span>`}</div>`:`<div data-user-content>${esc(m.body||t('attachment'))}</div>`;
    const actionLabels=globalThis.window?.tenantWhatsAppMessageActions;
    const actionStatus=deleted?`<span class="operator-message-deleted-status">${esc(actionLabels?.t('messageDeleted')||deletedLabel)}</span>`:(m.wa_edited||m.message_edited)?`<span class="operator-message-edited-status">${esc(actionLabels?.t('edited')||'Edited')}</span>`:'';
    const number=String(m.body||'').trim();
    const phoneLookup=offerPhoneLookup&&!readOnly&&route?.provider==='kommo'
      &&['tiktok','tiktok_kommo'].includes(String(m.channel||'').toLowerCase())
      &&m.direction==='incoming'&&m.message_type==='text'&&!deleted&&m.id
      &&number.length<=80&&/^\+?[0-9 ()-]+$/.test(number)&&number.replace(/\D/g,'').length>=9;
    const lookupLabel=({ru:'Найти WhatsApp',az:'WhatsApp söhbətini tap',en:'Find WhatsApp chat'})[i18n.language];
    const phoneAction=phoneLookup?`<button type="button" class="outline" data-deal-phone-message="${esc(m.id)}">${esc(lookupLabel)}</button>`:'';
    return `<article class="operator-message" ${readOnly?'':'tabindex="0" aria-haspopup="menu"'} data-direction="${esc(m.direction)}" data-message-index="${index}" data-message-id="${esc(quoteRowId(m))}" ${quoteRowAttributes(m,route)} ${m.customer_voice_status===true?`data-customer-voice-status="true" data-customer-voice-lead="${esc(m.source_lead_id||route?.lead_id||'')}"`:''}>${quote}${content}${phoneAction}${transcript}${messageFooter(m,route,author,actionStatus+deliveryMarkup(m)+copyControlMarkup(m)+(canReply?reply:''))}${canReply?'':reply}</article>`;
  }).join('');}

  // The case history uses the same presentation without activating a composer or dialogue side effects.
  function bindHistoryMessages(host,messages,isCurrent){
    host.onclick=async event=>{
      if(!isCurrent())return;
      const jump=event.target.closest('[data-quote-jump]');if(jump){jumpQuotedMessage(host,jump);return;}
      const button=event.target.closest('[data-copy-message]');if(!button)return;
      const message=messages.find(row=>String(row.id||row.external_id)===button.dataset.copyMessage),text=messageCopyText(message),status=button.parentElement.querySelector('[data-copy-status]');if(!text)return;
      let copied=false;try{if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);copied=true;}else if(document.execCommand){const input=document.createElement('textarea');input.value=text;input.style.cssText='position:fixed;opacity:0;pointer-events:none';document.body.append(input);input.select();copied=document.execCommand('copy');input.remove();}}catch{}
      if(isCurrent()&&button.isConnected)status.textContent=replyText(copied?'copied':'copyFailed');
    };
  }
  let navigationSerial=0,dialogLayer=null,dialogLayerSerial=0;
  function registerDialogLayer(close){
    if(!window.matchMedia?.('(max-width:900px)').matches||!history.state?.operatorDialog||dialogLayer)return ()=>{};
    const token=++dialogLayerSerial,layer={token,close};
    dialogLayer=layer;history.pushState({...history.state,operatorNativeLayer:token},'');
    return ()=>{
      if(dialogLayer!==layer)return;
      dialogLayer=null;
      if(history.state?.operatorNativeLayer===token)history.back();
    };
  }
  function dismissDialogLayer(state){
    if(!dialogLayer||state?.operatorNativeLayer===dialogLayer.token)return false;
    const layer=dialogLayer;dialogLayer=null;layer.close();
    const target=state?.operatorDialogOwner===identity(member)?state.operatorDialog:null;
    return state?.view==='dialogs'&&sameDialog(nativeDialog()||currentDialog,target);
  }
  const nativeDialog=()=>window.tenantZernioTrial?.activeRoute?.()||window.tenantInstagramDialogs?.activeRoute?.();
  function rememberDialogHistory(route,{replaceEntry=false}={}){
    navigationSerial++;
    if(!$('view-dialogs')?.classList.contains('active'))return;
    const mobile=!!window.matchMedia?.('(max-width: 900px)').matches;
    const dialog={provider:route.provider||'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id};
    if((route.zernio===true||route.nativeInstagram===true)&&!/^[a-f0-9]{64}$/.test(route.source_revision||''))return;
    if(route.zernio===true)dialog.zernio=true;
    if(route.nativeInstagram===true)dialog.nativeInstagram=true;
    if(/^[a-f0-9]{64}$/.test(route.source_revision||''))dialog.source_revision=route.source_revision;
    const previous=history.state;
    const state={...previous,view:'dialogs',operatorDialog:dialog,operatorDialogOwner:identity(member),operatorDialogHistoryEntry:previous?.operatorDialog?previous.operatorDialogHistoryEntry!==false:mobile||replaceEntry};
    if(state.operatorHelper!==contextKey('helper',route))delete state.operatorHelper;
    delete state.operatorPublication;delete state.operatorPublicationOwner;delete state.operatorNativeLayer;dialogLayer=null;
    if(!mobile||replaceEntry||previous?.operatorDialog||previous?.operatorPublication)history.replaceState(state,'');else history.pushState(state,'');
  }
  async function openColleagueDialog(route,revalidate=false){
    const target=colleagueId();
    if(!target||!route.colleague_read_only||route.observed_operator_id!==target)return false;
    const version=epoch,revision=++openRevision,serial=++dialogReadSerial;
    const valid=()=>version===epoch&&revision===openRevision&&serial===dialogReadSerial&&colleagueId()===target&&sameDialog(currentDialog,route);
    if(!revalidate){
      currentPage=null;displayedPage=null;pendingDialogRoute=route;currentDialog=route;
      $('operatorWorkspace').dataset.selected='true';$('operatorDialogs').dataset.conversationOpen='true';
      renderDialogSkeleton(route);renderRows();
    }
    const query=historyQuery(route);
    query.set('observed_operator_id',target);query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
    try{
      const fresh=await api('dialogs/history?'+query);
      if(!valid())return false;
      if(!sameDialog(fresh.dialog,route)||fresh.dialog.colleague_read_only!==true)throw Error(t('error'));
      pendingDialogRoute=null;
      const old=currentPage;
      fresh.dialog={...fresh.dialog,colleague_read_only:true,observed_operator_id:target};
      currentDialog=fresh.dialog;
      if(revalidate&&old&&JSON.stringify(fresh.messages||[])===JSON.stringify(old.colleagueLatest||old.messages||[]))return true;
      currentPage={...fresh,colleagueLatest:(fresh.messages||[]).slice()};displayedPage=currentPage;
      renderColleagueHistory(currentPage,query);
      return true;
    }catch(error){
      if(valid()){closeDialog(false,true);notice(error.message||t('error'));}
      return false;
    }
  }
  function colleagueMediaMarkup(item,route){
    const url=attachmentUrl(item,route),download=attachmentUrl(item,route,true);
    if(!url)return '';
    const kind=String(item.message_type||'').toLowerCase(),label=mediaLabel(item);
    const main=['audio','voice','ptt','voice_message'].includes(kind)?`<audio controls preload="none" src="${esc(url)}" aria-label="${esc(label)}"></audio>`:
      kind==='video'?`<video controls playsinline preload="none" src="${esc(url)}" aria-label="${esc(label)}"></video>`:
      `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`;
    return `<div class="operator-media-card">${main} <a href="${esc(download)}">${esc(t('downloadAttachment'))}</a></div>`;
  }
  function renderColleagueHistory(page,query){
    const route=page.dialog,host=$('operatorConversationContent'),header=$('operatorConversationHeader');
    const current=()=>currentPage===page&&sameDialog(currentDialog,route)&&colleagueId()===route.observed_operator_id;
    header.innerHTML=`<button type="button" class="operator-back-to-list" data-operator-back aria-label="${esc(t('backToList'))}">‹</button><div class="operator-conversation-head-copy"><strong data-user-content>${esc(dialogTitle(route))}</strong><div class="sub">${esc(colleagueText('read'))}${route.lifecycle?.state==='accepted'&&route.lifecycle.current_operator_name?' · '+esc(route.lifecycle.current_operator_name):''}</div></div>`;
    header.querySelector('[data-operator-back]').onclick=()=>closeDialog(false,true);
    host.innerHTML=`<section class="operator-dialog-shell" data-colleague-read-only><div class="operator-dialog-body"><section class="operator-chat-main"><div class="operator-chat-scrollarea"><div class="operator-history-tools"><button type="button" id="operatorColleagueEarlier" class="outline" ${page.next_before?'':'hidden'}>${esc(t('earlier'))}</button></div><div id="chatRows" class="operator-chat-history"></div></div></section></div><p id="operatorChatError" role="status"></p></section>`;
    const chat=$('chatRows'),older=$('operatorColleagueEarlier');
    const markup=items=>(items||[]).map(item=>{
      const attachment=item.source==='connect'&&['image','video','audio','voice','ptt','voice_message','document'].includes(String(item.message_type||'').toLowerCase());
      if(!attachment)return messageMarkup([item],route,{readOnly:true,quoteItems:page.messages});
      const caption=attachmentCaption(item);
      return `<article class="operator-message" data-direction="${esc(item.direction)}" data-message-id="${esc(quoteRowId(item))}" ${quoteRowAttributes(item,route)}>${caption?`<div data-user-content>${esc(caption)}</div>`:''}${colleagueMediaMarkup(item,route)}${messageFooter(item,route,`<span data-user-content>${esc(compactMessageAuthor(item))}</span>`)}</article>`;
    }).join('');
    chat.innerHTML=markup(page.messages)||esc(t('emptyHistory'));syncMessageDays(chat);chat.scrollTop=chat.scrollHeight;
    bindHistoryMessages(chat,page.messages,current);
    older.onclick=async()=>{
      if(!current()||!page.next_before)return;
      older.disabled=true;
      try{
        const params=new URLSearchParams(query);params.set('before',page.next_before);
        const previous=await api('dialogs/history?'+params);
        if(!current())return;
        if(!sameDialog(previous.dialog,route)||previous.dialog.colleague_read_only!==true)throw Error(t('error'));
        const fresh=(previous.messages||[]).filter(item=>!page.messages.some(m=>m.id===item.id));
        const height=chat.scrollHeight;page.messages.unshift(...fresh);
        chat.insertAdjacentHTML('afterbegin',markup(fresh));syncMessageDays(chat);chat.scrollTop+=chat.scrollHeight-height;
        page.next_before=previous.next_before;older.hidden=!page.next_before;
      }catch(error){if(current()){closeDialog(false,true);notice(error.message||t('error'));}}
      finally{if(current())older.disabled=false;}
    };
  }
  function refreshEmbeddedConversation(){
    const session=embeddedConversation;
    if(!session||!inDialogsView()||!currentDialog)return Promise.resolve();
    if(!session.refreshing){
      session.refreshing=openDialog(currentDialog,true,'',{revalidateAccess:true})
        .finally(()=>{session.refreshing=null;});
    }
    return session.refreshing;
  }
  function parkConversation(){
    if(currentDialog||pendingDialogRoute||$('operatorTransferConfirmation'))closeDialog(false,true);
  }
  function mountConversation(host,route,{snapshot=null,onAccessLost=()=>{},onPhoneLookup=null,supportCase=false,headerName=null,headerSource=null}={}){
    if(embeddedConversation||!hasRight('dialogs'))return null;
    install();
    const pane=$('operatorConversationPane'),origin=pane?.parentElement;
    if(!origin)return null;
    const previousSelection=selectedDialog,previousOwner=selectedDialogOwner;
    parkConversation();
    const session={host,route,headerName,headerSource,controller:new AbortController(),snapshot,onAccessLost,onPhoneLookup,supportCase,refreshing:null};
    embeddedConversation=session;
    host.append(pane);
    return {
      open:()=>openDialog(route,true,'',{userOpened:true}),
      release(){
        if(embeddedConversation!==session)return null;
        const page=displayedPage&&sameDialog(currentDialog,displayedPage.dialog)?displayedPage:null;
        session.controller.abort();
        parkConversation();
        embeddedConversation=null;
        origin.append(pane);
        selectedDialog=previousSelection;
        selectedDialogOwner=previousOwner;
        stopGroupWorkRefresh();
        return page;
      }
    };
  }
  function cancelDeferredChatCleanup(){
    const pending=pendingChatCleanup;if(!pending)return;
    if(typeof pending.frame==='number'){window.cancelAnimationFrame?.(pending.frame);clearTimeout(pending.frame);}
    if(pending.timer)clearTimeout(pending.timer);
    pendingChatCleanup=null;
  }
  function flushDeferredChatCleanup(route,revision){
    const pending=pendingChatCleanup;if(!pending||pending.revision!==revision||!sameDialog(pending.route,route))return false;
    cancelDeferredChatCleanup();
    if(pending.hadPrevious){announcedChatRouteKey='';document.dispatchEvent(new CustomEvent('tenant-chat-close'));}
    return true;
  }
  function deferChatCleanup(route,revision,hadPrevious){
    cancelDeferredChatCleanup();if(!hadPrevious)return;
    const pending={route,revision,hadPrevious,frame:0,timer:0};pendingChatCleanup=pending;
    pending.frame=afterLayout(()=>{if(pendingChatCleanup!==pending)return;pending.timer=setTimeout(()=>{
      if(pendingChatCleanup!==pending)return;
      pendingChatCleanup=null;
      if(revision!==openRevision||!sameDialog(route,currentDialog)||(currentPage&&sameDialog(currentPage.dialog,route)))return;
      announcedChatRouteKey='';document.dispatchEvent(new CustomEvent('tenant-chat-close'));
    },0);});
  }
  function announceDialogOpen(route){
    const key=dialogKey(route);if(announcedChatRouteKey===key)return;
    announcedChatRouteKey=key;document.dispatchEvent(new CustomEvent('tenant-chat-open',{detail:{lead_id:route.lead_id,surface:'operator'}}));
  }
  const separatePreviewMessageFields=['id','external_id','provider_message_id','quoted_provider_message_id',
    'source','channel','source_channel_id','source_conversation_id','source_lead_id',
    'direction','body','message_type','happened_at','created_at','author_type','author_name','crm_employee_author',
    'participant_jid','participant_alt','participant_phone','sending_number','recipient_name',
    'delivery_state','message_deleted','message_deleted_at','message_delete_source','wa_edited','message_edited',
    'call_is_video','media_filename','file_name','media_mime_type','media_size_bytes','media_version','duration_seconds',
    'has_transcription','audio_transcript','analysis_state','wa_reaction','own_reaction'];
  const separatePreviewDialogFields=['provider','channel_id','conversation_id','lead_id','customer_name','customer_kind',
    'conversation_kind','channel_name','manual_display_name','avatar_status'];
  function previewScalars(value,fields){
    const result={};
    for(const name of fields){const item=value?.[name];if(item===null||['string','number','boolean'].includes(typeof item))result[name]=item;}
    return result;
  }
  function separatePreviewMessage(message){
    const result=previewScalars(message,separatePreviewMessageFields);
    for(const name of ['wa_peer_reactions','peer_reactions'])if(Array.isArray(message?.[name]))
      result[name]=message[name].map(item=>previewScalars(item,['emoji','count']));
    if(Array.isArray(message?.contacts))result.contacts=message.contacts.map(item=>({
      ...previewScalars(item,['name']),phones:Array.isArray(item?.phones)?item.phones.filter(phone=>typeof phone==='string'):[]}));
    if(message?.location&&typeof message.location==='object')result.location=previewScalars(message.location,['latitude','longitude','name','address']);
    if(Array.isArray(message?.sources))result.sources=message.sources.map(item=>previewScalars(item,['direction','channel_name']));
    if(message?.call_recording&&typeof message.call_recording==='object')result.call_recording=previewScalars(message.call_recording,
      ['id','direction','duration_ms','complete','expires_at','test_recording','account_number','archived_owner_binding']);
    const thumbnail=message?.media_thumbnail;
    if(typeof thumbnail==='string'&&thumbnail.length<=24023&&/^data:image\/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+=*$/.test(thumbnail))result.media_thumbnail=thumbnail;
    return result;
  }
  // The independent proof authorizes this transcript, not CRM timelines or actions.
  // Apply the same display allowlist on reads, including old IndexedDB records.
  function separatePreviewPage(page){
    if(!page?.dialog||!Array.isArray(page.messages))return null;
    const dialog=previewScalars(page.dialog,separatePreviewDialogFields);
    for(const name of ['phone','manual_display_phone']){
      const phone=!page.dialog.contact_identity_conflict&&!page.dialog.identity_conflict&&verifiedDialogPhone({phone:page.dialog[name]});
      if(phone)dialog[name]=phone;
    }
    return {presentation_version:2,independent_read_scope:page.independent_read_scope,
      messages:page.messages.slice(-DIALOG_PREVIEW_MESSAGES_LIMIT).map(separatePreviewMessage),dialog,
      has_earlier:page.has_earlier===true||!!page.next_before||page.messages.length>DIALOG_PREVIEW_MESSAGES_LIMIT};
  }
  function separatePreviewRoute(route,display){
    // A newer authorized list row wins over an older presentation snapshot.
    return {...display,...route};
  }
  function saveSeparatePreview(access,page){
    if(!access?.allows(page.independent_read_scope)||!page.independent_read_scope)return;
    const preview=separatePreviewPage(page);if(!preview)return;
    // Drop thumbnails before they push an otherwise small preview out of warm memory.
    // Larger text snapshots keep the existing bounded IndexedDB fallback.
    const fits=()=>JSON.stringify(preview).length<=65536;
    if(JSON.stringify(preview).length*2+256>65536)for(const message of preview.messages)delete message.media_thumbnail;
    while(!fits()&&preview.messages.length>1){preview.messages.shift();preview.has_earlier=true;}
    if(fits())void access.save(preview);
  }
  async function openBellConversation(provider,target,stillCurrent){
    if(!hasRight('dialogs')||colleagueId()||embeddedConversation||!inDialogsView()||!stillCurrent())return false;
    install();cancelDialogHistoryRead();closeComments();
    const serial=++navigationSerial,owner=identity(member);
    const active=()=>owner===identity(member)&&inDialogsView()&&stillCurrent();
    if(provider==='instagram')
      return await window.tenantInstagramDialogs?.openBell(member,capabilities.instagram_inbox,target,active,
        ()=>serial===navigationSerial)===true;
    const source=capabilities.tiktok_zernio_read;
    if(provider!=='tiktok'||!source?.dialogs||target?.channel_id!==source.source_id)return false;
    return await window.tenantZernioTrial?.openBell(member,source.source_id,target,active)===true;
  }
  async function openDialog(route,fromHistory=false,caseLocationKey='',options={}){
    if(route?.provider==='instagram'&&(route.nativeInstagram===true||options.replaceHistoryEntry&&route.channel_id===capabilities.instagram_inbox&&route.source_revision)){
      if(!hasRight('dialogs')||colleagueId()||embeddedConversation||route.channel_id!==capabilities.instagram_inbox)return false;
      cancelDialogHistoryRead();closeComments();
      const serial=++navigationSerial,owner=identity(member);
      renderRows();
      return await window.tenantInstagramDialogs?.openRoute(route,{fromHistory,replaceEntry:options.replaceHistoryEntry===true,
        stillCurrent:()=>serial===navigationSerial&&owner===identity(member)&&inDialogsView()});
    }
    if(route?.provider==='tiktok'&&route.zernio===true){
      const source=capabilities.tiktok_zernio_read;
      if(!hasRight('dialogs')||colleagueId()||embeddedConversation||!source?.dialogs
          ||source.source_id!==route.channel_id)return false;
      cancelDialogHistoryRead();closeComments();
      return window.tenantZernioTrial?.openRoute(member,source.source_id,route,{staff:source.staff_read===true,fromHistory,replaceEntry:options.replaceHistoryEntry===true})===true;
    }
    if(window.tenantZernioTrial?.hasActiveChat())closeDialog(false,true,true);
    if(colleagueId()||route.colleague_read_only){cancelDialogHistoryRead();return openColleagueDialog(route,fromHistory);}
    if(!hasRight('dialogs')){notice(t('noAccess'));return false;}
    if(typeof route.compose_draft==='string'&&route.compose_draft.trim()){try{sessionStorage.setItem(contextKey('incoming-case-draft',route),route.compose_draft);}catch{notice(manualCaseCopy('storage'));return false;}}
    route={...route};delete route.compose_draft;
    const preferGroupSource=(options.preferGroupSource||(!currentDialog&&!pendingDialogRoute))
      &&!options.keepGroupSource&&!options.keepExactMergeRoute&&!embeddedConversation
      &&!route.case_attachment&&!route.source_message_id&&!historyMergeReadRoutes(route).length;
    if(route.search_overview_read_only===true&&!route.search_overview_query)route.search_overview_query=String(searchValue($('operatorSearch'))).trim();
    // An owner can work in an ordinary authorized route from the All queue.
    // The effective read-only flags and the server's exact history scope,
    // rather than that queue's overview query flag, determine eligibility.
    const separateMode=!options.legacyAccess&&!embeddedConversation&&!caseLocationKey
      &&!route.case_attachment&&!route.source_message_id&&!route.search_overview_read_only&&!route.owner_overview_read_only
      &&!route.archive_read_only&&!historyMergeId(route)&&!route.history_pair_id
      &&(!isDialogGroup(route)||window.tenantProfileSnapshot?.capabilities?.dialog_read_access_groups===true)
      &&route.provider==='connect'&&window.tenantDialogReadAccess?.eligible(member,route);
    if(!separateMode&&separateRead){separateRead.close();separateRead=null;}
    const previousRoute=currentDialog,routeChanged=!sameDialog(currentDialog,route),hadPrevious=!!currentDialog;
    const historySignal=selectDialogHistoryRead(route);
    if(routeChanged){stopReadWindow();suspendedRoute=null;}
    const verifiedPage=verifiedHistoryPages.delete(options.verifiedHistoryPage)?options.verifiedHistoryPage:null;
    const receipt=!separateMode&&!embeddedConversation&&!options.revalidateAccess&&!options.readingPosition&&!route.case_attachment&&!route.source_message_id&&
      !route.colleague_read_only&&!(preferGroupSource&&isDialogGroup(route))&&
      window.tenantDialogOnlineCache?.permission(historyPermissionKey(timelineHistoryQuery(route)));
    const prepared=receipt&&receipt.intentPage&&!options.groupWorkRefresh&&sameDialog(receipt.intentPage.dialog,route)&&
      window.tenantDialogOnlineCache.remaining(receipt)>14000?receipt.intentPage:null;
    if(receipt)delete receipt.intentPage;
    const earlyRead=prepared?Promise.resolve(prepared):!separateMode&&!receipt?.transcript&&routeChanged&&!embeddedConversation&&!verifiedPage&&window.tenantDialogOnlineCache
      ?readDialogHistory(route,null,options.groupWorkRefresh):null;
    earlyRead?.catch(()=>{});
    if(routeChanged){cancelDeferredChatCleanup();if(previousRoute)closeDialog(false,false,true,true);}
    const retained=!!displayedPage&&sameDialog(currentDialog,route)&&!!$('chatRows'),revision=retained?openRevision:++openRevision,readSerial=++dialogReadSerial,version=epoch;
    const knownTimeline=retained&&!route.source_message_id&&sameDialog(displayedPage?.dialog,route)?displayedPage:null;
    const renewal=options.renewReadWindow&&retained&&!pendingDialogRoute?activeReadWindow:null;
    const verifyingDisplayed=(options.revalidateAccess||renewal)&&retained&&!pendingDialogRoute;
    if(!verifyingDisplayed){
      cancelCaseLink();
      if(!retained)closeDialogDiagnostics(false);
      pendingDialogRoute=route;
    }
    const workspace=$('operatorWorkspace'),operatorHost=$('operatorDialogs'),content=$('operatorConversationContent');
    currentDialog={...route};selectedDialog=currentDialog;selectedDialogOwner=identity(member);
    if(!fromHistory&&!embeddedConversation)rememberDialogHistory(route,{replaceEntry:options.replaceHistoryEntry===true});
    if(!embeddedConversation)try{sessionStorage.setItem(contextKey('route',route),JSON.stringify({provider:route.provider||'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id}));}catch{}
    if(workspace&&workspace.dataset.selected!=='true')workspace.dataset.selected='true';
    if(operatorHost&&operatorHost.dataset.conversationOpen!=='true')operatorHost.dataset.conversationOpen='true';
    const cached=embeddedConversation
      ?(!retained&&sameDialog(embeddedConversation.snapshot?.dialog,route)?embeddedConversation.snapshot:null)
      :retained||route.lifecycle_enabled?null:cachedDialogPage(route);
    const cachedPreview=!retained&&!embeddedConversation?cachedDialogPreview(route):null;if(!retained&&routeChanged){const scrollKey=contextKey('scroll',route);try{const saved=sessionStorage.getItem(scrollKey);if(cachedPreview||saved!==null&&Number(saved)===0)sessionStorage.removeItem(scrollKey);}catch{}}
    if(cached&&embeddedConversation){cached.dialog={...cached.dialog,dialog_company_name:route.dialog_company_name??cached.dialog.dialog_company_name,...(route.case_attachment?{case_attachment:route.case_attachment}:{})};delete cached.dialog.company_binding;currentDialog=cached.dialog;selectedDialog=cached.dialog;currentPage=cached;renderRows();renderDialog(cached,{suppressRead:true});}
    
    let splitHistory=null,access=null;
    if(separateMode){
      serverWindows=true;
      access=separateFor(route)||window.tenantDialogReadAccess.start(member,route,{
        onLost(reason){
          if(separateRead!==access)return;
          if(reason==='expired'){
            if(sameDialog(route,currentDialog))hideReadWindow('expired',true);
          }else{
            separateRead=null;
            if(reason==='legacy'&&sameDialog(route,currentDialog)){
              closeDialog(false,true,true);
              void openDialog(route,true,caseLocationKey,{...options,legacyAccess:true});
            }else if(sameDialog(route,currentDialog))hideReadWindow('revoked');
          }
        },
        onGrant(){if(separateRead===access&&access.allows()&&suspendedRoute)resumeSuspended();}
      });
      separateRead=access;
    }
    if(!retained&&!(cached&&embeddedConversation)){
      currentPage=null;
      updateSelectedDialogRows();
      const warm=options.readingPosition?null:separatePreviewPage(access?.cachedNow?.());
      const warmReceipt=route.provider==='connect'&&receipt?.transcript?.firstElementChild&&
        window.tenantDialogOnlineCache.remaining(receipt)>0&&sameDialog(receipt.dialog,route);
      if(warm&&sameDialog(warm.dialog,route))renderDialogCachedPreview(separatePreviewRoute(route,warm.dialog),warm,{newShell:true});
      else if(warmReceipt)renderDialogCachedPreview({...route,...receipt.dialog},null,{newShell:true,receiptTranscript:receipt.transcript});
      else if(options.widgetResume)showMobileSuspendedRoute(route);
      else renderDialogSkeleton(route,receipt);
      if(receipt)armReadWindow(route,receipt);
    }
    if(routeChanged&&hadPrevious)deferChatCleanup(currentDialog,revision,true);
    if(!renewal){content?.setAttribute('aria-busy','true');notice('');}
    if(access){
        splitHistory=verifiedPage?null:readDialogHistory(route,knownTimeline,options.groupWorkRefresh);
        splitHistory?.catch(()=>{});
        const state=await access.ready();
        if(access!==separateRead||version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial)return false;
        if(state!=='allowed'||!access.allows()){hideReadWindow('expired',true);return false;}
        if(!retained&&(!options.readingPosition||options.workState)){
          const warm=separatePreviewPage(await access.cached());
          if(access!==separateRead||version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial||!access.allows())return false;
          if(warm&&sameDialog(warm.dialog,route))renderDialogCachedPreview(separatePreviewRoute(route,warm.dialog),warm);
        }
    }
    if(receipt?.transcript&&!retained){
      await new Promise(resolve=>afterLayout(()=>setTimeout(resolve,0)));
      if(version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial||!window.tenantDialogOnlineCache.remaining(receipt))return false;
      flushDeferredChatCleanup(route,revision);
      announceDialogOpen(route);
      document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
    }
    try{let page=verifiedPage||await (splitHistory||earlyRead||readDialogHistory(route,options.renewReadWindow?null:knownTimeline||(embeddedConversation?cached:null),options.groupWorkRefresh));
    if(version!==epoch||revision!==openRevision)return false;
    if(readSerial!==dialogReadSerial){
      // A group refresh can supersede a renewal and then fail. Its newer UI
      // request must not discard an already confirmed, identical read window.
      // Do not publish stale data or use this for a different projection.
      const renewed=options.renewReadWindow&&grantedPages.get(page),active=activeReadWindow;
      if(renewed&&active&&active===renewal&&sameDialog(route,currentDialog)&&sameDialog(page.dialog,route)&&
          renewed.key===active.key&&renewed.version===active.version&&window.tenantDialogOnlineCache?.remaining(renewed)>0)
        armReadWindow(route,renewed);
      return false;
    }
    if(page.combined_dialog){
      const combined=page.combined_dialog;
      if(options.keepExactMergeRoute||historyMergeReadRoutes(route).length||options.followedCombinedDialog||route.case_attachment||route.source_message_id||combined.provider!=='connect'||combined.channel_id!==route.channel_id||sameDialog(combined,route))throw new Error(t('error'));
      return openDialog(combined,false,'',{...options,followedCombinedDialog:true});
    }
    if(!sameDialog(page.dialog,route))throw new Error(t('error'));
    if(options.widgetResume&&!widgetFullHistory(page.dialog,options.widgetResume)){
      closeDialog(false,true,true);return false;
    }
    if(access){
      if(separateRead!==access||!access.allows())return false;
      if(!page.independent_read_scope){
        window.tenantDialogReadAccess.preferLegacy(member,route);
        closeDialog(false,true,true);
        return openDialog(route,true,caseLocationKey,{...options,legacyAccess:true});
      }
      if(!access.allows(page.independent_read_scope))return false;
      saveSeparatePreview(access,page);
    }
    const checkedReceipt=grantedPages.get(page);
    if(checkedReceipt){
      armReadWindow(route,checkedReceipt);
      if(!window.tenantDialogOnlineCache.remaining(checkedReceipt))return false;
      if(renewal&&renewal.key===checkedReceipt.key&&renewal.version===checkedReceipt.version)return true;
      if(!retained&&!embeddedConversation&&!options.readingPosition&&checkedReceipt.transcript&&!page.anchor_message_id&&
          !(preferGroupSource&&isDialogGroup(page.dialog))){
        const placeholder=content?.querySelector('.operator-dialog-loading-history');
        if(placeholder){
          // After a reload history.state contains identifiers only. Publish the
          // authorized name in the same frame as its matching ten messages.
          const title=$('operatorConversationHeader')?.querySelector('.operator-dialog-title-text');
          if(title)title.textContent=dialogTitle(page.dialog);
          renderLoadingActions(page.dialog,content);
          placeholder.replaceWith(checkedReceipt.transcript);
          content.querySelector('.operator-dialog-skeleton-label')?.remove();
          await new Promise(resolve=>afterLayout(()=>setTimeout(resolve,0)));
          if(version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial||
              !window.tenantDialogOnlineCache.remaining(checkedReceipt))return false;
          // renderDialog initializes chat integrations and visible attachments.
          // Doing that on the transient shell also delays its first paint.
        }
      }
    }
    const preferred=preferGroupSource&&!page.anchor_message_id&&groupOpeningSource(page.dialog);
    if(preferred){
      const choice=await readDialogHistory(preferred,null,false,true).catch(()=>null);
      if(version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial)return false;
      if(sameDialog(choice?.dialog,preferred)&&sameDialog(choice.dialog.group_reply_source,preferred)){
        route={...preferred,unread_count:route.unread_count};
        page=choice;
        if(!fromHistory)rememberDialogHistory(route,{replaceEntry:options.replaceHistoryEntry===true});
      }
    }
    const retainedHistory=retained&&!options.userOpened&&sameDialog(displayedPage?.dialog,page.dialog)
      &&!historyMergeChanged(displayedPage,page)?$('chatRows'):null;
    const readingPosition=options.readingPosition||(retainedHistory&&(resetHistoryWindows.has(page)||
        displayedRouteScope!==dialogRenderScope(page.dialog))?dialogReadingPosition(retainedHistory,displayedPage):null);
    if(readingPosition&&sameDialog(route,page.dialog)){
      const stillCurrent=()=>version===epoch&&revision===openRevision&&readSerial===dialogReadSerial;
      let projectionChanged=false;
      if(await restoreReadingWindow(route,page,readingPosition,stillCurrent,older=>{
        if(options.widgetResume&&!widgetFullHistory(older?.dialog,options.widgetResume))projectionChanged=true;
        return !projectionChanged;
      }))resetHistoryWindows.delete(page);
      if(!stillCurrent())return false;
      if(projectionChanged){closeDialog(false,true,true);return false;}
    }
    if(access&&!access.allows(page.independent_read_scope))return false;
    flushDeferredChatCleanup(route,revision);pendingDialogRoute=null;const replaceMergedHistory=resetHistoryWindows.has(page)||historyMergeChanged(displayedPage,page);if(replaceMergedHistory)discardHistoryMergeWindow(route);const lifecycleFloor=lifecycleListStates.get(contextKey('lifecycle-list',route)),incomingRevision=page.dialog.lifecycle?.revision,validRevision=Number.isSafeInteger(incomingRevision)&&incomingRevision>=0;if(lifecycleFloor&&validRevision&&incomingRevision<lifecycleFloor.revision){if(replaceMergedHistory)discardHistoryMergeWindow(route,{wipe:true});const staleMessage=({ru:'Состояние диалога изменилось. Обновите список и откройте его снова.',az:'Dialoqun vəziyyəti dəyişib. Siyahını yeniləyib yenidən açın.',en:'Conversation state changed. Refresh the list and open it again.'})[i18n.language]||'Conversation state changed.';const staleStatus=$('operatorChatError');if(staleStatus)staleStatus.textContent=staleMessage;else notice(staleMessage);return false;}if(page.dialog.lifecycle_enabled&&!validRevision){const state=page.dialog.lifecycle?.state;page.dialog={...page.dialog,can_send:false,lifecycle:{state}};}if(!Object.prototype.hasOwnProperty.call(page.dialog,'phone')&&sameDialog(currentDialog,page.dialog)&&page.dialog.customer_kind!=='group'&&page.dialog.conversation_kind!=='group'&&verifiedDialogPhone(currentDialog))page.dialog.phone=currentDialog.phone;if(route.search_overview_read_only===true)page.dialog.search_overview_query=route.search_overview_query;currentDialog={...page.dialog,...(route.case_attachment?{case_attachment:route.case_attachment}:{})};page.dialog=currentDialog;updateLifecycleList(currentDialog,currentDialog.lifecycle,true);if(caseLocationKey)consumeCaseLocation(caseLocationKey);selectedDialog=page.dialog;selectedDialogOwner=identity(member);if(!replaceMergedHistory)restoreOperatorEventsWindow(page,knownTimeline);else currentPage=null;retainDeliveryEvidence(currentPage,page);currentPage=page;page.scroll_to_latest=Number(route.unread_count)>0&&!page.anchor_message_id;let firstMarkup;
    if(options.readingPosition)page.scroll_to_latest=options.readingPosition.atBottom;
    else if(retained&&!options.userOpened)page.scroll_to_latest=false;
    if(!retained&&!embeddedConversation&&!readingPosition&&restoredTranscripts.has(page)&&!page.anchor_message_id&&!replaceMergedHistory){
      const placeholder=content?.querySelector('.operator-dialog-loading-history');
      if(placeholder){
        firstMarkup=dialogMessageMarkup(page.messages,page.dialog)||t('emptyHistory');
        const transcript=document.createElement('div');
        transcript.className='operator-chat-history';transcript.id='chatRows';
        transcript.inert=true;transcript.innerHTML=firstMarkup;
        placeholder.replaceWith(transcript);transcript.scrollTop=transcript.scrollHeight;
        // Let the authorized transcript paint before constructing the controls and side panel.
        if(!document.hidden)await new Promise(resolve=>afterLayout(()=>setTimeout(resolve,0)));
        if(version!==epoch||revision!==openRevision||readSerial!==dialogReadSerial||currentPage!==page)return false;
      }
    }
    const finalReceipt=grantedPages.get(page);
    if(finalReceipt){
      if(!window.tenantDialogOnlineCache.remaining(finalReceipt)){hideReadWindow('expired');return false;}
      armReadWindow(route,finalReceipt);
    }
    rememberDialogPage(route,page);renderDialog(page,{suppressRead:options.suppressRead===true,replaceMergedHistory,firstMarkup,readingPosition:options.readingPosition,workState:options.workState,widgetResume:options.widgetResume});notice('');if(options.userOpened&&!currentDialog.archive_read_only)window.tenantSharedReminders?.dialogOpened(currentDialog);const markRead=()=>{if(!options.suppressRead&&version===epoch&&revision===openRevision&&readSerial===dialogReadSerial&&currentPage===displayedPage&&sameDialog(route,currentDialog))void markDialogReadIfVisible(currentPage);};if(window.matchMedia?.('(max-width: 900px)').matches)afterLayout(markRead);else markRead();return true;}
    catch(error){if(historySignal?.aborted&&error.name==='AbortError')return false;if(version===epoch&&revision===openRevision&&readSerial===dialogReadSerial){
      if(embeddedConversation&&[401,403,404,409].includes(error.status)){
        closeDialog(false,true);
        embeddedConversation.onAccessLost(error);
        return false;
      }
      if(!receipt?.transcript&&content?.querySelector('.operator-dialog-cache-preview[data-cache-provisional="true"]')){pendingDialogRoute=null;showCachedDialogRefreshError(route,error);if(lifecycleUnavailable(error,route))return false;return false;}
      if(lifecycleUnavailable(error,route))return false;
      if(historyMergeId(displayedPage)&&sameDialog(displayedPage.dialog,route))discardHistoryMergeWindow(route,{wipe:true});
      if(options.revalidateAccess&&error.status===404){removeLifecycleDialog(route);notice(error.message);return false;}
      if(error.message!=='Request scope changed')pendingDialogRoute=null;
      const status=$('operatorChatError');
      if(status&&retained&&sameDialog(route,currentDialog)&&error.status>=500)historyRefreshError(error.message);
      else {
        notice(error.message);
        if(status)status.textContent=error.message;
        else if(content)content.innerHTML=`<section class="operator-dialog-shell" role="status"><p class="operator-error">${esc(error.message)}</p></section>`;
      }
      document.dispatchEvent(new CustomEvent('tenant-operator-error',{detail:{message:error.message}}));}return false;}
    finally{if(version===epoch&&revision===openRevision&&readSerial===dialogReadSerial){const host=$('operatorConversationContent');host?.setAttribute('aria-busy','false');host?.querySelector('[data-operator-dialog]')?.setAttribute('aria-busy','false');}}
  }
  const clientCardText=key=>({
    ru:{companyPanel:'Данные компании',sourceDisabled:'Источник отключён',phone:'Номер клиента',company:'Компания',title:'Данные клиента',group:'Группа',dialog:'Диалог',acceptedBy:'Диалог принял',currentOperator:'Диалог ведёт',source:'Источник',transfer:'Передача',delegated:'Передано сотруднику',staff:'Сотрудник',saved:'Имя сохранено',close:'Закрыть',resize:'Изменить ширину панели'},
    az:{companyPanel:'Şirkət məlumatları',sourceDisabled:'Mənbə deaktivdir',phone:'Müştərinin nömrəsi',company:'Şirkət',title:'Müştəri məlumatları',group:'Qrup',dialog:'Dialoq',acceptedBy:'Dialoqu qəbul edən',currentOperator:'Dialoqu aparan',source:'Mənbə',transfer:'Ötürülmə',delegated:'Əməkdaşa ötürülüb',staff:'Əməkdaş',saved:'Ad yadda saxlanıldı',close:'Bağla',resize:'Panelin enini dəyiş'},
    en:{companyPanel:'Company details',sourceDisabled:'Source disabled',phone:'Customer phone',company:'Company',title:'Customer details',group:'Group',dialog:'Conversation',acceptedBy:'Accepted by',currentOperator:'Handled by',source:'Source',transfer:'Transfer',delegated:'Handed off to staff',staff:'Employee',saved:'Name saved',close:'Close',resize:'Resize panel'}
  }[i18n.language]||{})[key]||'';
  let clientCardDispose=()=>{},refreshClientSupportCase=()=>{};
  const pendingClientNames=new Set();
  const clientCardStyle=document.createElement('style');clientCardStyle.textContent=`
    #operatorWorkspace .operator-list-pane #operatorSearch{
      border-radius:999px;background:color-mix(in srgb,var(--muted) 9%,var(--card));border-color:transparent
    }
    #operatorWorkspace .operator-list-pane #operatorSearch:focus-visible{border-color:var(--brand)}
    #operatorWorkspace .operator-list-pane #operatorFiltersToggle{border-radius:50%;box-shadow:none}
    #operatorWorkspace #operatorInboxModes button[data-inbox-tab]:focus-visible,
    #operatorWorkspace #operatorFiltersToggle:focus-visible{outline:2px solid var(--brand);outline-offset:1px}
    :is(.operator-history-tools,.deal-linked-dialog-tools,.task-chat-tools):has(>.operator-history-date:not([hidden])){
      position:relative;min-height:32px
    }
    .operator-history-date:not([hidden]){
      position:absolute;inset-inline-start:50%;top:50%;transform:translate(-50%,-50%);
      white-space:nowrap;pointer-events:none;border:1px solid var(--line);border-radius:999px;
      padding:2px 8px;background:var(--card);color:var(--ink);font-size:12px;line-height:1.3;font-weight:400
    }
    .operator-history-date[hidden]{display:none}
    @media(max-width:550px){
      :is(.operator-history-tools,.deal-linked-dialog-tools) :is(#operatorEarlier,#operatorColleagueEarlier,.deal-history-earlier){font-size:12px}
    }
    #operatorConversationLayout{position:relative;display:flex;flex:1;min-width:0;min-height:0;overflow:hidden}
    #operatorConversationLayout>.operator-conversation-content{min-width:0}
    #operatorConversationHeader:has(#operatorMoreActions[open]){position:relative;z-index:11}
    @media(min-width:901px){.operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open]){display:grid;grid-template-columns:minmax(0,1fr) 8px var(--operator-company-panel-width,clamp(260px,30%,460px));grid-template-rows:auto minmax(0,1fr)}.operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open])>#operatorConversationHeader{grid-column:1;grid-row:1}.operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open])>#operatorConversationLayout{display:contents}.operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open]) #operatorConversationContent{grid-column:1;grid-row:2;min-width:0;min-height:0}.operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open]) #operatorCompanyPanelResize{grid-column:2;grid-row:1/3}.operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open]) #operatorCompanyPanel{grid-column:3;grid-row:1/3;width:100%;height:100%;max-height:none;align-self:stretch}}
    #operatorCompanyPanelResize{display:none;box-sizing:border-box;position:relative;flex:0 0 8px;width:8px;min-width:8px;min-height:0;padding:0;border:0;border-radius:0;background:transparent;touch-action:none;cursor:col-resize;z-index:2}
    #operatorCompanyPanelResize::before{content:'';position:absolute;inset:0 auto 0 3px;width:2px;background:var(--line);transition:background-color .12s ease}
    #operatorCompanyPanelResize:hover::before,#operatorCompanyPanelResize:focus-visible::before,#operatorCompanyPanelResize[data-dragging="true"]::before{background:var(--brand)}
    #operatorCompanyPanelResize:focus-visible{outline:0}
    #operatorConversationLayout:has(> #operatorCompanyPanel[open])>#operatorCompanyPanelResize{display:block}
    .operator-conversation-header .operator-dialog-head-main{display:flex;align-items:center;flex-wrap:nowrap;min-width:0;gap:8px}
    .operator-conversation-header .operator-dialog-head-identity{display:flex;flex-direction:column;justify-content:center;gap:2px;flex:1;min-width:0}
    .operator-conversation-header .operator-dialog-title-slot{min-width:0;max-width:none;min-height:22px}
    .operator-conversation-header .operator-header-meta{display:flex;align-items:center;gap:4px;min-width:0;min-height:14px;color:var(--muted);font-size:12px;line-height:14px}
    .operator-conversation-header .operator-header-meta:empty{display:none}
    .operator-conversation-header .operator-client-phone,.operator-conversation-header .operator-client-source{display:block;min-width:0;max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .operator-conversation-header .operator-client-source{flex:0 1 auto}
    .operator-dialog-company-name{display:block;align-self:center;flex:0 1 auto;width:max-content;min-width:0;max-width:min(180px,38%);box-sizing:border-box;padding-inline:5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border-radius:5px;font-size:10px;font-weight:600;line-height:11px;color:#1d4ed8;background:#e8f1ff}
    .operator-dialog-company-name[hidden]{display:none!important}
    [data-theme="dark"] .operator-dialog-company-name{color:#bfdbfe;background:#1e3a5f}
    #operatorDialogPartnerName{min-width:0;max-width:min(180px,18vw);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    #operatorDialogPartnerName[hidden],#operatorConversationHeader .operator-dialog-head-secondary:has(> #operatorDialogPartnerName:not([hidden]))>.operator-agent-label{display:none}
    #operatorClientCardOpen,#operatorDialogTitleText{box-sizing:border-box;border:0;background:transparent;color:inherit;cursor:pointer;padding:0}
    #operatorClientCardOpen{display:grid;place-items:center;flex:none;width:44px;min-width:44px;height:44px;min-height:44px;margin:0;border-radius:8px}
    .operator-conversation-header .operator-header-avatar{margin:0;width:40px;height:40px;font-size:17px}
    #operatorClientCardOpen:focus-visible,#operatorDialogTitleText:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}
    #operatorDialogTitleText{font:inherit;text-align:start;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border-radius:5px;margin:0}
    .operator-history-tools{display:flex;align-items:center;gap:4px;flex:none;padding-inline-end:12px}
    .operator-history-tools button[hidden]{display:none}
    .operator-history-tools #operatorEarlier{margin:1px 8px;padding:2px 5px;min-height:32px}
    .operator-history-tools #operatorCompanyPanelOpen{display:grid;flex:none;place-items:center;margin:4px 0 4px auto;width:34px;height:34px;min-height:34px;padding:0;color:var(--muted)}
    .operator-history-tools #operatorCompanyPanelOpen[hidden]{display:none!important}
    .operator-history-tools #operatorCompanyPanelOpen:hover,.operator-history-tools #operatorCompanyPanelOpen[aria-expanded="true"]{color:var(--brand);background:var(--paper)}
    :is(#operatorClientCard,#operatorCompanyPanel){box-sizing:border-box;min-height:0;padding:0;background:var(--card);color:var(--ink);overflow:hidden;text-align:start}
    :is(#operatorClientCard,#operatorCompanyPanel):not([open]){display:none!important}
    :is(#operatorClientCard,#operatorCompanyPanel)[open]{display:flex;flex-direction:column}
    #operatorClientCard{position:fixed;inset:auto;inset-inline-start:50%;top:var(--operator-client-center,50%);transform:translate(-50%,-50%);width:min(420px,calc(100% - 24px));max-height:min(640px,calc(var(--operator-client-viewport-height,100dvh) - 24px));margin:0;border:1px solid var(--line);border-radius:15px;box-shadow:0 14px 52px #0003}
    #operatorClientCard::backdrop{background:#13223455}
    #operatorCompanyPanel{position:static;inset:auto;margin:0;width:var(--operator-company-panel-width,clamp(260px,30%,460px));max-width:none;max-height:var(--operator-client-available-height,100dvh);flex:0 0 var(--operator-company-panel-width,clamp(260px,30%,460px));align-self:stretch;border:0;border-bottom-left-radius:0;border-bottom-right-radius:0}
    /* The desktop pane clips its children to its own radius. Keep the other three corners unchanged. */
    .operator-conversation-pane:has(#operatorConversationLayout > #operatorCompanyPanel[open]){border-bottom-right-radius:0}
    :is(#operatorClientCard,#operatorCompanyPanel) .operator-client-panel-header{flex:none;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 14px;border-bottom:1px solid var(--line);background:var(--card)}
    :is(#operatorClientCard,#operatorCompanyPanel) h2{margin:0;font-size:1.05rem;line-height:1.3}
    #operatorCompanyPanel h2{font-size:.94rem}
    #operatorCompanyPanel #operatorCompanyPanelClose{display:grid;place-items:center;flex:none;margin-inline-start:auto;width:34px;height:34px;min-height:34px;padding:0;font-size:20px}
    #operatorCompanyPanel .operator-client-panel-content:has(#operatorCompanyView-main[hidden]) :is(#operatorSidebarDialogInfo,#operatorSidebarTransfer,#operatorSidebarDealCreate),
    #operatorClientCompanyHost:empty,#operatorSidebarTransfer [data-transfer-retry][hidden],#operatorSidebarTransfer [role=status]:empty{display:none!important}
    #operatorSidebarTransfer{display:grid;gap:6px;border-block-start:1px solid var(--line);padding-block-start:8px;font-size:.8rem}
    #operatorSidebarTransfer summary{min-height:36px;cursor:pointer;padding:8px;color:var(--brand);border:1px solid var(--line);border-radius:8px}
    #operatorSidebarTransfer [data-transfer-targets]{display:grid;gap:4px;max-height:190px;overflow:auto}
    #operatorSidebarTransfer [data-transfer-targets] button{margin-top:4px;width:100%;min-height:40px;text-align:start}
    #operatorSidebarTransfer p{margin:5px 0;color:var(--muted)}
    #operatorCancelConversationName{border:0;background:transparent;font-size:23px;min-width:40px;min-height:40px;padding:0}
    :is(#operatorClientCard,#operatorCompanyPanel) .operator-client-panel-content{min-height:0;flex:1 1 auto;display:grid;grid-auto-rows:max-content;align-content:start;gap:10px;padding:12px;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable}
    #operatorClientCard .operator-client-panel-block{min-width:0;border:1px solid var(--line);border-radius:10px;overflow:hidden}
    #operatorClientCard .operator-client-panel-block>summary{display:flex;align-items:center;gap:8px;padding:9px 11px;font-weight:650;cursor:pointer;background:var(--paper);list-style:none}
    #operatorClientCard .operator-client-panel-block>summary::-webkit-details-marker{display:none}
    #operatorClientCard .operator-client-panel-block>summary::before{content:'';width:7px;height:7px;border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;transform:rotate(-45deg);margin-inline-end:2px}
    #operatorClientCard .operator-client-panel-block[open]>summary::before{transform:rotate(45deg)}
    :is(#operatorClientCard,#operatorCompanyPanel) .operator-client-panel-row{display:grid;gap:3px;min-width:0;padding:6px 11px;border-top:1px solid var(--line);overflow-wrap:anywhere;font-size:13px;line-height:1.35}
    :is(#operatorClientCard,#operatorCompanyPanel) .operator-client-panel-row small{color:var(--muted);font-size:11px}
    :is(#operatorClientCard,#operatorCompanyPanel) .operator-client-panel-row:empty{display:none}
    :is(#operatorClientCard,#operatorCompanyPanel) .operator-client-panel-row[hidden]{display:none!important}
    #operatorClientCard form{display:grid;gap:8px;margin:0}
    :is(#operatorClientCard,#operatorCompanyPanel) label{display:grid;gap:5px;min-width:0}
    :is(#operatorClientCard,#operatorCompanyPanel) input,:is(#operatorClientCard,#operatorCompanyPanel) select{box-sizing:border-box;width:100%;min-width:0;height:34px;min-height:34px;margin:0;padding:4px 9px;border:1px solid var(--line);border-radius:8px;background:var(--paper);color:var(--ink);font:inherit;font-size:16px}
    #operatorClientCard .operator-display-name-field{position:relative;display:block;min-width:0}
    #operatorClientCard #operatorConversationNameInput{padding-inline-end:27px}
    #operatorClientCard [data-client-name-saved]{position:absolute;inset-inline-end:8px;top:50%;transform:translateY(-50%);color:var(--brand,#168456);font-weight:700;pointer-events:none}
    :is(#operatorClientCard,#operatorCompanyPanel) button{box-sizing:border-box;min-height:36px;padding:6px 9px;font:inherit;white-space:normal;overflow-wrap:anywhere;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink);cursor:pointer}
    #operatorClientCard button.primary{background:var(--brand-deep,#14523c);color:white}
    :is(#operatorClientCard,#operatorCompanyPanel) button:disabled,:is(#operatorClientCard,#operatorCompanyPanel) input:disabled{opacity:.6;cursor:default}
    :is(#operatorClientCard,#operatorCompanyPanel) button:focus-visible,:is(#operatorClientCard,#operatorCompanyPanel) input:focus-visible{outline:2px solid var(--brand);outline-offset:-2px}
    #operatorClientCard .operator-dialog-agent-status{justify-self:start;width:auto}
    #operatorClientCard .operator-agent-label{display:block!important;max-width:none!important;white-space:normal;overflow-wrap:anywhere}
    #operatorClientDeveloperHost{display:grid;gap:6px}
    #operatorClientDeveloperHost:not(:empty){margin-top:4px}
    #operatorClientDeveloperHost:empty,#operatorClientDeveloperStatus:empty,#operatorClientCard [data-client-card-error]:empty{display:none}
    #operatorClientDeveloperStatus{font-size:12px;color:var(--muted)}
    #operatorClientCard [data-client-card-error]{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;color:var(--danger,#ad2831)}
    @media(max-width:900px){
      #operatorCompanyPanelResize{display:none!important}
      .operator-history-tools #operatorCompanyPanelOpen{width:44px;min-width:44px;height:44px;min-height:44px;margin-block:0}
      #operatorCompanyPanel{position:fixed;z-index:30;inset:var(--operator-company-mobile-top,0px) auto auto var(--operator-company-mobile-left,0px);width:var(--operator-company-mobile-width,100%);height:var(--operator-company-mobile-height,100dvh);max-height:none;border:0;border-radius:0;padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)}
      #operatorCompanyPanel #operatorCompanyPanelClose{display:grid;place-items:center;flex:none;order:1;margin-inline-start:auto;width:44px;height:44px;min-height:44px;padding:0;font-size:22px}
      #operatorCompanyPanel .operator-client-panel-content{scrollbar-gutter:auto}
      #operatorConversationHeader .operator-conversation-head-copy{flex-direction:row;align-items:center;min-width:0}
      #operatorConversationHeader .operator-dialog-head-row{flex:1;min-width:0}
      .operator-conversation-header .operator-dialog-head-main{flex:1;min-width:0}
      #operatorConversationHeader .operator-dialog-head-secondary{position:static;flex:none;gap:3px}
      #operatorDialogPartnerName{display:none}
    }
    #operatorClientCard .operator-roster-heading{display:flex;align-items:center;gap:8px;justify-content:space-between}#operatorClientCard .operator-roster-heading h3{margin:0;font-size:14px;font-weight:600;line-height:1.35}#operatorClientCard .operator-roster-search-button{display:grid;place-items:center;width:32px;height:32px;min-height:32px;padding:0;flex:none;border:0;background:transparent;color:var(--muted)}#operatorClientCard .operator-roster-search-button svg{width:18px;height:18px}#operatorClientCard .operator-roster-count{margin:1px 0 3px;font-size:12px;color:var(--muted)}#operatorClientCard .operator-roster-list{list-style:none;margin:0;padding:0}#operatorClientCard .operator-roster-row{display:flex;align-items:center;gap:8px;min-height:34px;padding:3px 0;box-sizing:border-box}#operatorClientCard .operator-roster-avatar{display:grid;place-items:center;width:28px;height:28px;flex:none;border-radius:50%;background:var(--paper);color:var(--muted)}#operatorClientCard .operator-roster-avatar svg{width:17px;height:17px}#operatorClientCard .operator-roster-phone{font-size:13px;line-height:1.35;overflow-wrap:anywhere;min-width:0}#operatorClientCard .operator-roster-meta{margin-top:4px;font-size:12px;line-height:1.35;color:var(--muted)}#operatorClientCard .operator-roster-meta summary{cursor:pointer;min-height:28px;display:flex;align-items:center}#operatorClientCard .operator-roster-meta p{margin:4px 0}#operatorClientCard .operator-roster-unknown{margin:3px 0;font-size:12px;color:var(--muted)}#operatorClientCard .operator-roster-search{margin:0 0 3px}#operatorClientCard .operator-roster-search[hidden],#operatorClientCard .operator-roster-row[hidden]{display:none!important}
  `;document.head.append(clientCardStyle);
  function groupParticipantsText(key){return ({ru:{title:'Участники группы',count:'Участников',search:'Поиск участников',noMatch:'Участники не найдены',loading:'Загрузка…',unavailable:'Коннектор пока не передал состав группы.',snapshot:'Снимок состава',note:'Состав мог измениться. Показаны только номера, переданные WhatsApp.',unknown:'Участников без доступного номера',empty:'В снимке нет доступных номеров.'},az:{title:'Qrup iştirakçıları',count:'İştirakçılar',search:'İştirakçı axtarışı',noMatch:'İştirakçı tapılmadı',loading:'Yüklənir…',unavailable:'Konnektor qrupun tərkibini hələ ötürməyib.',snapshot:'Tərkibin qeydə alındığı vaxt',note:'Tərkib dəyişmiş ola bilər. Yalnız WhatsApp tərəfindən verilən nömrələr göstərilir.',unknown:'Nömrəsi əlçatan olmayan iştirakçılar',empty:'Qeyddə əlçatan nömrə yoxdur.'},en:{title:'Group participants',count:'Participants',search:'Search participants',noMatch:'No participants found',loading:'Loading…',unavailable:'The connector has not provided the group roster yet.',snapshot:'Roster snapshot',note:'Membership may have changed. Only numbers provided by WhatsApp are shown.',unknown:'Participants without an available number',empty:'No available numbers in this snapshot.'}})[i18n.language]?.[key]||key;}
  async function renderGroupParticipants(route,card,current){
    const host=card.querySelector('[data-group-participants]');if(!host||host.dataset.loading==='true')return;
    host.dataset.loading='true';host.replaceChildren();
    const heading=document.createElement('h3'),status=document.createElement('p');heading.textContent=groupParticipantsText('title');status.textContent=groupParticipantsText('loading');host.append(heading,status);
    try{
      const result=await api('dialogs/group-participants?'+new URLSearchParams({provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id}));
      if(!current()||!card.open)return;
      if(result.status!=='available'){status.textContent=groupParticipantsText('unavailable');return;}
      const phones=(result.phones||[]).filter(phone=>typeof phone==='string'&&/^\+[1-9]\d{6,14}$/.test(phone));
      const toolbar=document.createElement('div');toolbar.className='operator-roster-heading';host.prepend(toolbar);toolbar.append(heading);
      const searchButton=document.createElement('button');searchButton.type='button';searchButton.className='operator-roster-search-button';searchButton.setAttribute('aria-label',groupParticipantsText('search'));searchButton.title=groupParticipantsText('search');searchButton.setAttribute('aria-expanded','false');searchButton.setAttribute('aria-controls','operatorRosterSearch');searchButton.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg>';toolbar.append(searchButton);
      status.className='operator-roster-count';status.textContent=groupParticipantsText('count')+': '+(Number.isInteger(result.total)&&result.total>=phones.length?result.total:phones.length);
      const search=document.createElement('input');search.type='search';search.id='operatorRosterSearch';search.className='operator-roster-search';search.hidden=true;search.placeholder=groupParticipantsText('search');search.setAttribute('aria-label',groupParticipantsText('search'));host.append(search);
      const list=document.createElement('ul');list.className='operator-roster-list';list.setAttribute('aria-label',groupParticipantsText('title'));
      for(const phone of phones){const item=document.createElement('li');item.className='operator-roster-row';const avatar=document.createElement('span');avatar.className='operator-roster-avatar';avatar.setAttribute('aria-hidden','true');avatar.innerHTML='<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2Z"/></svg>';const label=document.createElement('span');label.className='operator-roster-phone';label.textContent=phone;label.dir='ltr';item.append(avatar,label);list.append(item);}host.append(list);
      const empty=document.createElement('p');empty.textContent=groupParticipantsText('empty');empty.hidden=phones.length>0;host.append(empty);
      const filter=()=>{const query=search.value.replace(/\s/g,'');let visible=0;for(const item of list.children){item.hidden=!item.textContent.includes(query);if(!item.hidden)visible++;}empty.hidden=visible>0;empty.textContent=groupParticipantsText(query?'noMatch':'empty');};
      search.addEventListener('input',filter);search.addEventListener('keydown',event=>{if(event.key==='Enter')event.preventDefault();});searchButton.addEventListener('click',()=>{search.hidden=!search.hidden;searchButton.setAttribute('aria-expanded',String(!search.hidden));if(search.hidden){search.value='';filter();}else search.focus();});
      if(result.unresolved){const unknown=document.createElement('p');unknown.className='operator-roster-unknown';unknown.textContent=groupParticipantsText('unknown')+': '+result.unresolved;host.append(unknown);}
      const details=document.createElement('details');details.className='operator-roster-meta';const summary=document.createElement('summary');summary.textContent=groupParticipantsText('snapshot');const timestamp=document.createElement('p');timestamp.textContent=new Date(result.observed_at).toLocaleString();const note=document.createElement('p');note.textContent=groupParticipantsText('note');details.append(summary,timestamp,note);host.append(details);
    }catch{if(current()&&card.open)status.textContent=groupParticipantsText('unavailable');}finally{host.dataset.loading='false';}
  }
  function paintArchiveCompany(route){
    const nameHost=$('operatorDialogCompanyName');
    if(!nameHost)return;
    const label=route?.provider==='operator_widget'?widgetCompany(route):capabilities.dialog_company_binding===true&&route?.archive_read_only
      &&inDialogsView()&&$('operatorDialogs')?.style.visibility!=='hidden'
      &&!route.owner_overview_read_only&&!route.search_overview_read_only
      &&typeof route.dialog_company_name==='string'?route.dialog_company_name:'';
    const companyRow=$('operatorWidgetCompanyRow');
    if(companyRow){
      companyRow.hidden=!label;
      companyRow.querySelector('span').textContent=route?.dialog_company_name||'';
      companyRow.querySelector('small').textContent=clientCardText('company')+(route?.crm_company_id?'':' (Operator)');
    }
    nameHost.textContent=label;
    nameHost.hidden=!label;
    if(label)nameHost.title=label;else nameHost.removeAttribute('title');
  }
  function paintDialogCompanySnapshot(route){
    if(route.provider==='operator_widget'||route.archive_read_only){
      paintArchiveCompany(route);
      return;
    }
    const nameHost=$('operatorDialogCompanyName');
    if(!nameHost)return;
    const label=capabilities.dialog_company_binding===true&&!route.owner_overview_read_only&&!route.search_overview_read_only
      ?route.company_binding?.company_name||route.dialog_company_name||'':'';
    nameHost.textContent=label;nameHost.hidden=!label;
    if(label)nameHost.title=label;else nameHost.removeAttribute('title');
  }
  const canCreateFromDialog=route=>!!route&&!embeddedConversation&&!route.archive_read_only&&!route.owner_overview_read_only
    &&!route.search_overview_read_only&&!route.case_attachment;
  const canCreateDialogDeal=route=>canCreateFromDialog(route)&&window.tenantDealCreate?.canCreate()===true;
  const canCreateDialogTask=route=>canCreateFromDialog(route)&&window.tenantTaskBridge?.canCreate?.()===true
    &&typeof window.tenantTaskFlow?.createFromDialog==='function';
  const hasDialogCrm=route=>['connect','kommo'].includes(route.provider)
    &&(!embeddedConversation||embeddedConversation.supportCase)&&!route.archive_read_only&&!route.owner_overview_read_only&&!route.search_overview_read_only
    &&(capabilities.dialog_company_binding===true||hasRight('customers')||hasRight('deals')||hasRight('tasks')
      ||canCreateDialogDeal(route)||canCreateDialogTask(route)||Boolean(window.tenantTaskFlow));
  const hasDialogCases=route=>route?.provider==='connect'&&!embeddedConversation&&!route.case_attachment
    &&!route.colleague_read_only&&(capabilities.support?.view??capabilities.modules?.support)===true;
  function openDialogDealCreate(route,onDialogSaved){
    const phone=isDialogGroup(route)?'':verifiedDialogPhone({phone:visualDialogPhone(route)});
    return window.tenantDealCreate.open({title:visualDialogTitle(route),dialogPhone:phone,onDialogSaved});
  }
  function mountDialogCompany(route,useSnapshot=true){
    if(!$('operatorCompanyPanel')?.open){
      paintDialogCompanySnapshot(route);
      return;
    }
    if(route.provider==='operator_widget'){
      window.tenantDialogueCompany?.clear();
      paintArchiveCompany(route);
      const host=$('operatorClientCompanyHost');
      if(!host)return;
      host.replaceChildren();
      const row=(label,value)=>{
        const item=document.createElement('div');item.className='operator-client-panel-row';
        const title=document.createElement('small');title.textContent=label;
        const data=document.createElement('span');data.textContent=value;item.append(title,data);
        host.append(item);
      };
      if(route.crm_company_id){
        row(clientCardText('company'),route.dialog_company_name);
        for(const field of ['phone','email','description']){
          const value=route.company_details?.[field];
          if(value)row(t('widget_company_'+field),value);
        }
      }else row(clientCardText('company'),t(route.company_status==='denied'?'widget_company_denied':'widget_company_unlinked'));
      if(route.operator_account)row('Operator',route.operator_account);
      return;
    }
    const casesEnabled=hasDialogCases(route);
    const companyRestricted=(route.archive_read_only||route.owner_overview_read_only||route.search_overview_read_only)
      &&member?.role!=='owner';
    if(companyRestricted&&!casesEnabled){
      window.tenantDialogueCompany?.clear();
      paintArchiveCompany(route);
      return;
    }
    const host=$('operatorClientCompanyHost'),owner=identity(member);
    const bindingEnabled=!companyRestricted&&capabilities.dialog_company_binding===true;
    const crmEnabled=hasDialogCrm(route);
    if(!bindingEnabled&&!crmEnabled&&!casesEnabled){window.tenantDialogueCompany?.clear();return;}
    const current=()=>inDialogsView()&&
      owner===identity(member)&&host?.isConnected&&sameDialog(route,currentDialog);
    let crmMount=null;
    window.tenantDialogueCompany?.mount({host,nameHost:companyRestricted?null:$('operatorDialogCompanyName'),partnerHost:companyRestricted?null:$('operatorDialogPartnerName'),route:useSnapshot?route:{...route,company_binding:undefined},member,isCurrent:current,crmEnabled,bindingEnabled,
      casesEnabled,multiCompany:capabilities.dialog_company_set===true,
      onCrmOpen:crmHost=>{
        if(!crmEnabled||!crmHost?.isConnected||!current())return;
        const crmApi=async(path,method='GET',data)=>{
          const options={method,...(data?{body:JSON.stringify({...data,expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id})}:{})};
          return (await rawApi(endpoint+path,options,{optionalScopedRead:true})).result;
        };
        const actionCurrent=()=>current()&&$('operatorCompanyPanel')?.open&&!crmHost.closest('[hidden]');
        const actions=[
          {id:'operatorCreateDeal',section:'deals',label:()=>window.tenantDealCreate?.label(),allowed:()=>canCreateDialogDeal(currentDialog),
            open:(_isCurrent,reload)=>openDialogDealCreate(currentDialog,reload)},
          {id:'operatorCreateTask',section:'tasks',label:()=>window.tenantTaskBridge?.label?.(),allowed:()=>canCreateDialogTask(currentDialog),
            open:(isCurrent,reload)=>window.tenantTaskFlow.createFromDialog(isCurrent,{
              kind:'dialog',provider:route.provider,lead_id:route.lead_id,channel_id:route.channel_id||'',conversation_id:route.conversation_id||''
            },reload)}
        ];
        crmMount=window.tenantDialogCrm?.mount({host:crmHost,route,member,api:crmApi,actions,actionCurrent,
          isCurrent:()=>current()&&crmHost.isConnected});
        crmMount?.load();
      },
      onCrmClear:()=>{crmMount?.dispose?.();crmMount=null;window.tenantDialogCrm?.clear?.();},
      onCompanySetChanged:name=>{
        if(owner!==identity(member)||embeddedConversation||!inDialogsView()||colleagueId())return;
        let changed=false;
        for(const row of rows){
          const sources=row.group_sources||[row];
          if(sources.length===1&&sameDialog(sources[0],route)){
            row.dialog_company_name=name;
            changed=true;
          }
        }
        if(changed)renderRows();
        listFlight=null;lastListAt=0;
        void refresh(false,false,{keepPages:true,listOnly:true,suppressRead:true});
      },
      onChanged:async binding=>{
        if(current()){currentDialog.company_binding=binding;if(displayedPage?.dialog)displayedPage.dialog.company_binding=binding;}
        if(current())window.tenantDialogCrm?.companyChanged?.(binding);
        if(listFlight)await listFlight.promise;
        if(current())await refresh(false,false,{revalidateSelected:true,suppressRead:true});
      }});
    if(companyRestricted)paintArchiveCompany(route);
  }
  function restoreDialogCompany(){
    if(currentDialog&&sameDialog(displayedPage?.dialog,currentDialog)&&
       ($('view-dialogs')?.classList.contains('active')||embeddedConversation?.supportCase&&inDialogsView())){
      if(currentDialog.provider==='operator_widget'){
        $('operatorClientCompanyHost')?.replaceChildren();
        paintArchiveCompany(null);
        void openDialog(currentDialog,true,'',{revalidateAccess:true,suppressRead:true});
        return;
      }
      if(currentDialog.archive_read_only&&member?.role!=='owner'){
        paintArchiveCompany(null);
        void openDialog(currentDialog,true,'',{revalidateAccess:true,suppressRead:true});
      }else mountDialogCompany(currentDialog,false);
    }
  }
  function supportCaseBlock(route,block){
    const item=route.support_case;
    const labels={
      ru:{title:'Обращение',heading:'Заголовок'},
      az:{title:'Müraciət',heading:'Başlıq'},
      en:{title:'Support case',heading:'Title'},
    };
    if(route.provider!=='connect'||!item||!['new','waiting','in_progress','resolved'].includes(item.status))return '';
    const copy=labels[i18n.language]||labels.en;
    const row=(label,value,field)=>`<div class="operator-client-panel-row" data-client-case-field="${field}"><small>${esc(label)}</small><span data-user-content>${esc(value)}</span></div>`;
    const title=String(item.title||item.description||'').replace(/\s+/g,' ').trim().slice(0,160);
    return block(copy.title,title?row(copy.heading,title,'title'):'');
  }
  async function showClientTransfer(route,card,current){
    const host=card.querySelector('[data-client-transfer]');
    if(host.dataset.requested||!route.lifecycle?.id||Number(route.lifecycle.revision)<2)return;
    host.dataset.requested='true';
    try{
      const {transfer}=await api('dialogs/transfer-details?'+historyQuery(route));
      if(!current()||!transfer)return;
      const text=document.createElement('span');
      text.textContent=[transfer.from_name||clientCardText('staff'),transfer.to_name||clientCardText('staff')].join(' → ');
      if(transfer.at)text.textContent+=' · '+i18n.date(transfer.at);
      host.querySelector('[data-client-transfer-value]').replaceChildren(text);
      host.hidden=false;
    }catch{delete host.dataset.requested;}
  }
  function patchDirectDialogNames(latest,page,chat){
    const route=latest.dialog,previous=page.dialog;
    if(page!==displayedPage||!chat.isConnected||pendingDialogRoute||
       !$('view-dialogs')?.classList.contains('active')||!isDirectConnectDialog(route)||!isDirectConnectDialog(previous)||
       !sameDialog(route,previous)||!sameDialog(route,currentDialog))return;
    const name=conversationHeaderName(route);
    const title=$('operatorDialogTitleText');
    if(title&&title.textContent!==name){
      title.textContent=name;
      const initial=$('operatorClientCardOpen')?.querySelector('.operator-header-avatar')?.firstChild;
      if(initial?.nodeType===Node.TEXT_NODE)initial.nodeValue=name.slice(0,1).toLocaleUpperCase();
    }
    // Only patch rendered direct incoming authors backed by this history page.
    // Do not infer names for older messages outside it or reset their media.
    const existing=new Map((page.messages||[]).map(message=>[String(message.id),message]));
    const articles=new Map([...chat.querySelectorAll('article[data-message-id]')].map(node=>[node.dataset.messageId,node]));
    const direct=message=>message?.source==='connect'&&message.author_type==='customer'&&message.direction==='incoming';
    for(const fresh of latest.messages||[]){
      const prior=existing.get(String(fresh.id));
      if(!fresh.id||!fresh.external_id||!direct(prior)||!direct(fresh)||
         prior.external_id!==fresh.external_id||
         String(prior.source_channel_id||route.channel_id)!==String(fresh.source_channel_id||route.channel_id)||
         String(prior.source_conversation_id||route.conversation_id)!==String(fresh.source_conversation_id||route.conversation_id))continue;
      prior.author_name=fresh.author_name;
      const label=articles.get(String(fresh.id))?.querySelector('[data-direct-message-author]');
      if(label){const author=messageAuthor(prior);if(label.textContent!==author)label.textContent=author;}
    }
    previous.customer_name=route.customer_name;
    currentDialog.customer_name=route.customer_name;
  }
  const pendingManualPhones=new Set();
  const canEditManualPhone=route=>canUseDuplicateSearch()&&route?.provider==='connect'&&!isDialogGroup(route)
    &&!completedDuplicateRoute(route)&&!route.owner_overview_read_only&&!route.search_overview_read_only&&!route.case_attachment
    &&(!route.lifecycle_enabled||route.lifecycle?.state==='waiting'||route.lifecycle?.state==='accepted'&&String(route.lifecycle.operator_id)===String(member?.telegram_id))
    &&!route.contact_identity_conflict&&!route.identity_conflict&&!verifiedDialogPhone(route)&&!contactDetails(route)?.phone;
  function headerActionMenu(items){
    return `<details id="operatorMoreActions" class="operator-more-actions"><summary class="operator-icon-button" aria-label="${esc(t('moreActions'))}" title="${esc(t('moreActions'))}">⋯</summary><div class="operator-action-menu" role="menu">${items}</div></details>`;
  }
  function composerContents({messageLabel=t('message'),sendLabel=t('send'),nativeTools=true,assistantReason='',preview=false}={}){
    const message=esc(messageLabel),send=esc(sendLabel);
    const assistant=esc(assistantReason||copilotText('title'));
    const extraActions=nativeTools?`<button type="button" class="outline operator-icon-action" id="operatorAIReply" aria-label="${esc(t('aiReply'))}" title="${esc(t('aiReply'))}"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 3.5 13.8 9l5.7 1.8-5.7 1.8L12 18.3l-1.8-5.7-5.7-1.8L10.2 9 12 3.5Zm7.2 11.8.9 2.6 2.4.8-2.4.8-.9 2.5-.8-2.5-2.5-.8 2.5-.8.8-2.6ZM5 15l.8 2.2 2.2.8-2.2.8L5 21l-.8-2.2-2.2-.8 2.2-.8L5 15Z"/></svg></button><button type="button" class="outline operator-icon-action operator-voice-launcher" id="operatorCopilotVoiceToggle" aria-label="${esc(copilotText('voice'))}" title="${esc(copilotText('voice'))}" data-voice-state="idle"><span class="operator-voice-wave" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i></span></button><button type="button" class="outline" id="operatorTraining">${esc(trainingText('button'))}</button>`:'';
    const previewControls=preview&&nativeTools&&window.tenantDialogComposer?.previewMarkup?.();
    if(previewControls)return `<div id="operatorComposerSource" hidden></div><div id="operatorReplyQuote" hidden></div>
      <textarea id="chatText" data-operator-composer rows="1" aria-label="${message}" placeholder="${message}"></textarea>
      <div class="operator-composer-actions"><div id="operatorActiveLifecycleActions" class="operator-active-lifecycle-actions"></div>${previewControls}<button type="button" id="sendChat" disabled hidden>${send}</button></div>`;
    return `${nativeTools?'<div id="operatorComposerSource" hidden></div><div id="operatorReplyQuote" hidden></div>':''}
      <textarea ${nativeTools?'id="chatText" data-operator-composer':'maxlength="6000"'} rows="1" aria-label="${message}" placeholder="${message}"></textarea>
      <div class="operator-composer-actions">
        <button type="button" class="outline operator-icon-action" ${nativeTools?'id="operatorCopilotToggle"':'data-external-draft disabled'} aria-label="${assistant}" title="${assistant}"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m12 3 1.5 6.5L20 11l-6.5 1.5L12 19l-1.5-6.5L4 11l6.5-1.5L12 3Zm7 11 .8 3.2L23 18l-3.2.8L19 22l-.8-3.2L15 18l3.2-.8L19 14Z"/></svg></button>
        <div ${nativeTools?'id="operatorActiveLifecycleActions"':''} class="operator-active-lifecycle-actions"></div>
        ${extraActions}
        <button type="${nativeTools?'button':'submit'}" class="primary" ${nativeTools?'id="sendChat"':''} aria-label="${send}" title="${send}">↑</button>
      </div>`;
  }

  function companyPanelButton(panelTitle){
    return `<button type="button" class="operator-icon-button" id="operatorCompanyPanelOpen" aria-controls="operatorCompanyPanel" aria-expanded="false" aria-label="${esc(panelTitle)}" title="${esc(panelTitle)}"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M14.5 4.5v15m2.5-10.5h1m-1 3h1"/></svg></button>`;
  }
  function companyPanelFrame(title,extra=''){
    return `<header class="operator-client-panel-header">${title?`<h2>${esc(title)}</h2>`:''}<button type="button" id="operatorCompanyPanelClose" aria-label="${esc(clientCardText('close'))}">×</button></header><div class="operator-client-panel-content"><div id="operatorClientCompanyHost"></div>${extra}</div>`;
  }
  function dialogHeadMarkup(route){
    const editable=route.provider==='connect'&&!route.archive_read_only,phone=visualDialogPhone(route);
    return `<button type="button" class="operator-back-to-list" data-operator-back aria-label="${esc(t('backToList'))}" title="${esc(t('backToList'))}">‹</button><div class="operator-conversation-head-copy">${dialogueHeaderIdentity(route,{name:conversationHeaderName(route),phone:phone||phoneUnavailable(),interactive:true,showAvatar:true})}<div class="operator-dialog-head-secondary">${!editable?`<span class="operator-agent-label" data-user-content>${esc(assignmentLabel(route))}</span>`:''}<span id="operatorCreateTicketHost"></span><span id="operatorBrowserCallHost"></span><span id="operatorDialogPartnerName" data-user-content hidden></span>${headerActionMenu(`${!editable?`<div class="operator-menu-agent"><small>${esc(t('agent'))}</small><span data-user-content>${esc(assignmentLabel(route))}</span></div>`:''}<div id="operatorPrimaryAction" class="operator-primary-action"></div><div id="operatorMenuExtra"></div>`)}</div></div><p id="operatorActionReason" class="operator-status-explanation" role="status" hidden></p>`;
  }
  function configureDialogHead(route,saveDisplayName){
    const head=$('operatorConversationHeader'),layout=$('operatorConversationLayout');
    if(!head||!layout)return;
    const hasCompany=()=>route.provider==='operator_widget'||capabilities.dialog_company_binding===true&&(member?.role==='owner'||(!route.archive_read_only&&!route.owner_overview_read_only));
    const hasGroupOperators=()=>Boolean(currentDialog?.group_active_operators?.some(Boolean));
    const hasCrm=()=>hasDialogCrm(route);
    const dealCreate=window.tenantDealCreate;
    const canCreateDeal=()=>!hasCrm()&&canCreateDialogDeal(route);
    const hasTransfer=canSidebarTransfer(route);
    const hasHandler=route.provider==='connect'&&route.lifecycle?.state==='accepted'&&Boolean(route.lifecycle?.current_operator_name);
    const handlerRow=`<div class="operator-client-panel-row" data-client-current-operator hidden><small>${esc(clientCardText('currentOperator'))}</small><span data-user-content></span></div>`;
    const panelTitle=hasCrm()&&!hasCompany()?'CRM':hasCompany()?clientCardText('companyPanel'):clientCardText('dialog');
    const editable=route.provider==='connect'&&!route.archive_read_only,group=route.customer_kind==='group'||route.conversation_kind==='group';
    const name=visualDialogTitle(route),phone=visualDialogPhone(route),channel=route.channel_name||'',scope=contextKey('client-card',route),owner=identity(member),oldCard=$('operatorClientCard');
    const menuWasOpen=oldCard?.dataset.scope===scope&&$('operatorMoreActions')?.open===true;
    const oldCompany=$('operatorCompanyPanel');
    const sameCard=oldCard?.dataset.scope===scope;
    const companySnapshot=sameCard&&oldCompany?.open?{
      focus:oldCompany.contains(document.activeElement)?document.activeElement.id:'',
      scroll:oldCompany.querySelector('.operator-client-panel-content').scrollTop
    }:null;
    const snapshot=sameCard&&oldCard.open?{value:$('operatorConversationNameInput')?.value,start:$('operatorConversationNameInput')?.selectionStart,end:$('operatorConversationNameInput')?.selectionEnd,focus:oldCard.contains(document.activeElement)?document.activeElement.id:'',scroll:oldCard.querySelector('.operator-client-panel-content').scrollTop,error:oldCard.querySelector('[data-client-card-error]')?.textContent,saved:oldCard.querySelector('[data-client-name-saved]')?.hidden===false,blocks:[...oldCard.querySelectorAll('.operator-client-panel-block')].map(block=>block.open)}:null;
    const developerNodes=sameCard?[...($('operatorClientDeveloperHost')?.childNodes||[])]:[],developerStatus=sameCard?[...($('operatorClientDeveloperStatus')?.childNodes||[])]:[];
    clientCardDispose(Boolean(companySnapshot));
    oldCard?.remove();oldCompany?.remove();
    head.className='operator-conversation-header';
    const headMarkup=dialogHeadMarkup(route);
    if(head.dataset.dialogPreviewHeader==='true'){
      const fresh=head.cloneNode(false);delete fresh.dataset.dialogPreviewHeader;fresh.innerHTML=headMarkup;
      patchDialogPreviewNode(head,fresh);
    }else head.innerHTML=headMarkup;
    if(menuWasOpen)$('operatorMoreActions').open=true;
    head.parentElement.querySelector('[data-identity-warning]')?.remove();if(route.identity_conflict){const warning=document.createElement('p');warning.dataset.identityWarning='true';warning.className='operator-ai-context';warning.setAttribute('role','status');warning.textContent=({ru:'История WhatsApp разделена между JID/LID. AI остановлен до проверки связи диалогов.',az:'WhatsApp tarixçəsi JID/LID arasında bölünüb. Əlaqə yoxlanana qədər AI dayandırılıb.',en:'WhatsApp history is split between JID/LID. AI is blocked pending identity review.'})[i18n.language];head.after(warning);}
    const trigger=$('operatorClientCardOpen'),title=$('operatorDialogTitleText');
    hydrateAvatars();
    const card=document.createElement('dialog');
    card.id='operatorClientCard';card.dataset.scope=scope;card.setAttribute('aria-labelledby','operatorClientCardTitle');
    const block=(label,content,expanded=true)=>`<details${expanded?' open':''} class="operator-client-panel-block"><summary>${esc(label)}</summary>${content}</details>`;
    const roster=group&&!route.archive_read_only?block(clientCardText('group'),'<section class="operator-client-panel-row" data-group-participants aria-live="polite"></section>',false):'';
    const display=editable&&!mergeDisplayName(route)?'':`<div class="operator-client-panel-row"><small>${esc(mergeDisplayName(route)?mergeDisplayCopy().name:t('displayName'))}</small><span data-panel-name data-user-content>${esc(name)}</span></div>`;
    const phoneRow=group?'':`<div class="operator-client-panel-row"><small>${esc(clientCardText('phone'))}</small><span data-panel-phone data-user-content>${esc(phone||phoneUnavailable())}</span></div>
      ${canEditManualPhone(route)?`<form id="operatorManualDisplayPhone" class="operator-client-panel-row"><label for="operatorManualDisplayPhoneInput">${esc(duplicateCopy('manual'))}</label><input id="operatorManualDisplayPhoneInput" type="tel" maxlength="32" autocomplete="off" value="${esc(verifiedDialogPhone({phone:route.manual_display_phone}))}" required><button type="submit" class="outline">${esc(duplicateCopy('save'))}</button><p data-manual-phone-status role="status"></p></form>`:''}`;
    const nameForm=editable?`<form id="operatorConversationName" class="operator-client-panel-row"><label for="operatorConversationNameInput">${esc(t('displayName'))}<span class="operator-display-name-field"><input id="operatorConversationNameInput" maxlength="180" autocomplete="off"><span data-client-name-saved role="status" aria-label="${esc(clientCardText('saved'))}" title="${esc(clientCardText('saved'))}" hidden>✓</span></span></label><p data-client-card-error role="alert"></p></form>`:'';
    const handoff=route.handoff_active?[route.handoff_source==='ai_handoff'?'AI':'',route.handoff_assignee_name||''].filter(Boolean).join(' → '):'';
    const conversation=block(clientCardText('dialog'),`<div class="operator-client-panel-row"${channel?'':' hidden'}><small>${esc(clientCardText('source'))}</small><span data-user-content>${esc(channel)}</span></div>
      ${handlerRow}
      <div class="operator-client-panel-row" data-client-accepted-by hidden><small>${esc(clientCardText('acceptedBy'))}</small><span data-user-content></span></div>
      <div class="operator-client-panel-row" data-client-transfer ${route.handoff_active?'':'hidden'}><small>${esc(clientCardText('transfer'))}</small><span data-client-transfer-value>${esc(handoff||clientCardText('delegated'))}</span></div>
      <div class="operator-client-panel-row"><small>${esc(t('agent'))}</small><span class="operator-agent-label" data-user-content>${esc(assignmentLabel(route))}</span><span class="operator-state operator-dialog-agent-status" data-panel-agent-status data-state="${esc(route.agent_status||route.display_state)}">${esc(agentModeLabel(route))}</span><div id="operatorClientDeveloperStatus"></div><div id="operatorClientDeveloperHost"></div></div>`);
    const widgetCompanyRow=route.provider==='operator_widget'?'<div id="operatorWidgetCompanyRow" class="operator-client-panel-row" hidden><small></small><span data-user-content></span></div>':'';
    card.innerHTML=`<header class="operator-client-panel-header"><h2 id="operatorClientCardTitle">${esc(clientCardText('title'))}</h2><button type="button" id="operatorCancelConversationName" aria-label="${esc(clientCardText('close'))}" autofocus>×</button></header><div class="operator-client-panel-content"><div class="operator-client-panel-block">${display}${nameForm}${phoneRow}${widgetCompanyRow}</div>${conversation}<div data-client-support-case hidden></div>${roster}</div>`;
    layout.append(card);
    const supportCase=embeddedConversation?.supportCase;
    const companyAction=supportCase?$('operatorMoreActions'):$('operatorConversationContent')?.querySelector('.operator-history-tools');
    if(hasCompany()||hasTransfer||hasHandler||canCreateDeal()||hasGroupOperators()||hasCrm()||hasDialogCases(route))companyAction?.insertAdjacentHTML(supportCase?'beforebegin':'beforeend',`${companyPanelButton(panelTitle)}`);
    const companyTrigger=$('operatorCompanyPanelOpen');
    const companyPanel=companyTrigger?document.createElement('dialog'):null;
    const companyPanelResize=companyPanel?document.createElement('button'):null;
    if(companyPanel){
      companyPanel.id='operatorCompanyPanel';companyPanel.setAttribute('aria-label',panelTitle);
      const createDealRow=dealCreate&&!hasCrm()?`<div id="operatorSidebarDealCreate" class="operator-client-panel-row"${canCreateDeal()?'':' hidden'}><button type="button" class="outline" id="operatorCreateDeal">${esc(dealCreate.label())}</button></div>`:'';
      companyPanel.innerHTML=companyPanelFrame(hasCompany()&&route.provider!=='operator_widget'?'':panelTitle,`${createDealRow}${hasTransfer?`<section id="operatorSidebarTransfer"><strong>${esc(clientCardText('dialog'))}</strong>${handlerRow}<details><summary data-operator-lifecycle="transfer">${esc(lifecycleText('transfer'))}</summary><div data-transfer-targets></div><p role="status"></p><button type="button" data-transfer-retry hidden>${esc(transferSidebarText('retry'))}</button></details></section>`:`<section id="operatorSidebarDialogInfo" hidden><strong>${esc(clientCardText('dialog'))}</strong>${handlerRow}</section>`}`);
      companyPanelResize.id='operatorCompanyPanelResize';companyPanelResize.type='button';companyPanelResize.setAttribute('role','separator');companyPanelResize.setAttribute('aria-orientation','vertical');companyPanelResize.setAttribute('aria-label',clientCardText('resize'));companyPanelResize.setAttribute('aria-controls',companyPanel.id);companyPanelResize.setAttribute('tabindex','0');
      layout.append(companyPanelResize,companyPanel);
      if(hasGroupOperators()){
        const block=$('operatorSidebarTransfer')||$('operatorSidebarDialogInfo');
        if(block.hidden){
          block.hidden=false;
        }
        const active=document.createElement('div');active.className='operator-client-panel-row';
        const label=document.createElement('small');label.textContent=t('groupInWorkBy');
        const names=document.createElement('span');names.dataset.groupActiveOperatorNames='';
        active.append(label,names);block.firstElementChild.after(active);
      }
    }
    updateDialogueAcceptor(route,card);
    paintDialogCompanySnapshot(route);
    hydrateContactDetails(route,head);
    const reason=$('operatorActionReason'),reasonText=compactExplanation(route,dialogReason(route));if(reasonText)reason.textContent=reasonText;
    const form=$('operatorConversationName'),input=$('operatorConversationNameInput'),saved=card.querySelector('[data-client-name-saved]'),error=card.querySelector('[data-client-card-error]'),listeners=[];
    let savedName=(route.manual_display_name||dialogTitle(route)).trim();
    $('operatorClientDeveloperHost').append(...developerNodes);$('operatorClientDeveloperStatus').append(...developerStatus);
    if(input){
      input.value=snapshot?.value??savedName;
      input.readOnly=pendingClientNames.has(scope);
      saved.hidden=!snapshot?.saved;
      if(snapshot?.error)error.textContent=snapshot.error;
    }
    const groupBlock=card.querySelector('[data-group-participants]')?.closest('details');
    const dialogueBlock=card.querySelector('#operatorClientDeveloperHost').closest('details');
    let authorized=true,opener=trigger;
    const current=()=>authorized&&inDialogsView()&&owner===identity(member)&&card.isConnected&&$('operatorClientCard')===card&&sameDialog(route,currentDialog);
    const createDealButton=companyPanel?.querySelector('#operatorCreateDeal');
    if(createDealButton)createDealButton.onclick=()=>{
      if(!current()||!companyPanel.open||!canCreateDeal())return;
      void openDialogDealCreate(currentDialog);
    };
    const loadRoster=()=>{if(card.open&&groupBlock?.open)void renderGroupParticipants(route,card,current);};
    groupBlock?.addEventListener('toggle',loadRoster);
    const caseSlot=card.querySelector('[data-client-support-case]');
    let caseRead=0,caseInFlight=false,caseExpanded=true;
    const clearSupportCase=()=>{
      const details=caseSlot.querySelector('details');
      if(details)caseExpanded=details.open;
      caseRead++;caseInFlight=false;caseSlot.hidden=true;caseSlot.replaceChildren();
    };
    const refreshCase=async(restart=false)=>{
      if(!current()||!card.open||route.provider!=='connect'||route.archive_read_only){clearSupportCase();return;}
      if(caseInFlight&&!restart)return;
      // No previous case name or status may remain visible during revalidation.
      clearSupportCase();caseInFlight=true;
      const check=caseRead,params=historyQuery(route);
      params.delete('anchor');params.set('support_case_only','1');
      try{
        const {dialog}=await api('dialogs/history?'+params);
        if(check!==caseRead||!current()||!card.open||!sameDialog(dialog,route))return;
        const markup=supportCaseBlock(dialog,block);
        if(!markup)return;
        caseSlot.innerHTML=markup;caseSlot.querySelector('details').open=caseExpanded;caseSlot.hidden=false;
      }catch{/* Optional case info remains absent if authorization or transport is unavailable. */}
      finally{if(check===caseRead)caseInFlight=false;}
    };
    refreshClientSupportCase=refreshCase;
    const companyPanelViewport=window.matchMedia?.('(max-width: 900px)');
    let companyPanelWasMobile=companyPanelViewport?.matches===true;
    const mobileCompany=()=>companyPanel?.open===true&&companyPanelViewport?.matches===true;
    const inertBefore=new Map();
    const syncChatInteraction=()=>{
      const chat=embeddedConversation?.host||$('operatorDialogs'),behind=new Set();
      // Isolate the chat, never the panel itself. Its in-panel close control
      // stays reachable while the full mobile viewport is covered.
      if(mobileCompany()&&chat?.contains(companyPanel)){
        for(let node=companyPanel;node!==chat;node=node.parentElement)
          for(const sibling of node.parentElement.children)if(sibling!==node)behind.add(sibling);
      }
      for(const [node,value] of inertBefore)if(!behind.has(node)){
        node.inert=value;inertBefore.delete(node);
      }
      for(const node of behind)if(!inertBefore.has(node)){
        inertBefore.set(node,node.inert);node.inert=true;
      }
    };
    const close=(restore=true)=>{
      if(restore&&document.activeElement===input)void persistName();
      clearSupportCase();
      if(card.open){if(typeof card.close==='function')card.close();else card.removeAttribute('open');}
      for(const button of [trigger,title])button.setAttribute('aria-expanded','false');
      if(restore){if(groupBlock)groupBlock.open=false;if(opener.isConnected)opener.focus({preventScroll:true});}
    };
    const closeTransferMenu=mountSidebarTransfer($('operatorSidebarTransfer'),route,current);
    const closeCompany=(restore=true,preservePublicLink=false)=>{
      if(!companyPanel?.open)return;
      closeTransferMenu();
      if(restore)window.tenantDialogueCompany?.closePicker?.();
      companyPanel.removeAttribute('open');companyTrigger?.setAttribute('aria-expanded','false');
      if(!preservePublicLink){
        window.tenantDialogueCompany?.clear?.();
        if(restore&&current())paintDialogCompanySnapshot(currentDialog);
      }
      if(companyPanel.parentElement!==layout)layout.append(companyPanelResize,companyPanel);
      syncChatInteraction();
      if(restore&&companyTrigger?.isConnected)companyTrigger.focus({preventScroll:true});
    };
    const companyPanelWidthKey=`operator-company-panel-width:${owner}`,conversationPane=$('operatorConversationPane');
    const panelWidthBounds=()=>{
      const available=conversationPane.getBoundingClientRect().width;
      const max=Math.max(200,Math.min(520,available-368,Math.floor((available-8)*.45)));
      return {min:Math.min(260,max),max};
    };
    const storedPanelWidth=()=>{try{const value=Number(localStorage.getItem(companyPanelWidthKey));return Number.isFinite(value)&&value>0?value:null;}catch{return null;}};
    const applyCompanyPanelWidth=(value=storedPanelWidth(),save=false)=>{
      if(!companyPanel||mobileCompany())return;
      const {min,max}=panelWidthBounds(),fallback=Math.min(max,Math.max(min,conversationPane.clientWidth*.3));
      const width=Math.round(Math.max(min,Math.min(max,Number(value)||fallback)));
      conversationPane.style.setProperty('--operator-company-panel-width',`${width}px`);
      companyPanelResize?.setAttribute('aria-valuemin',String(min));companyPanelResize?.setAttribute('aria-valuemax',String(max));companyPanelResize?.setAttribute('aria-valuenow',String(width));
      if(save)try{localStorage.setItem(companyPanelWidthKey,String(width));}catch{}
      return width;
    };
    if(companyPanelResize){
      let draggingPointer=null;
      companyPanelResize.addEventListener('pointerdown',event=>{
        if(!companyPanel.open||mobileCompany()||event.button!==0)return;
        event.preventDefault();draggingPointer=event.pointerId;companyPanelResize.dataset.dragging='true';companyPanelResize.setPointerCapture?.(event.pointerId);
        const move=moveEvent=>{if(moveEvent.pointerId!==draggingPointer)return;const rect=conversationPane.getBoundingClientRect();applyCompanyPanelWidth(rect.right-moveEvent.clientX-4);};
        const finish=finishEvent=>{if(finishEvent.pointerId!==draggingPointer)return;const value=Number.parseFloat(conversationPane.style.getPropertyValue('--operator-company-panel-width')),width=applyCompanyPanelWidth(value,true);draggingPointer=null;delete companyPanelResize.dataset.dragging;companyPanelResize.removeEventListener('pointermove',move);companyPanelResize.removeEventListener('pointerup',finish);companyPanelResize.removeEventListener('pointercancel',finish);};
        companyPanelResize.addEventListener('pointermove',move);companyPanelResize.addEventListener('pointerup',finish);companyPanelResize.addEventListener('pointercancel',finish);
      });
      companyPanelResize.addEventListener('keydown',event=>{
        if(!companyPanel.open||mobileCompany())return;
        const {min,max}=panelWidthBounds(),currentWidth=applyCompanyPanelWidth(Number.parseFloat(conversationPane.style.getPropertyValue('--operator-company-panel-width')));let next;
        if(event.key==='ArrowLeft')next=(currentWidth||min)+16;
        else if(event.key==='ArrowRight')next=(currentWidth||min)-16;
        else if(event.key==='Home')next=min;
        else if(event.key==='End')next=max;
        else return;
        event.preventDefault();applyCompanyPanelWidth(next,true);
      });
    }
    const resizePanel=()=>{
      if(!card.open&&!companyPanel?.open)return;
      const viewport=window.visualViewport;
      const top=viewport?.offsetTop||0,height=viewport?.height||window.innerHeight;
      if(card.open){
        card.style.setProperty('--operator-client-center',top+height/2+'px');
        card.style.setProperty('--operator-client-viewport-height',height+'px');
      }
      if(companyPanel?.open){
        const layoutTop=layout.getBoundingClientRect().top;
        if(mobileCompany()){
          // The animated conversation pane establishes a fixed-position containing
          // block and clips its children. Keep the mobile sheet above that pane.
          const root=embeddedConversation?.host||$('operatorDialogs');if(root&&companyPanel.parentElement!==root)root.append(companyPanel);
          companyPanel.style.setProperty('--operator-company-mobile-top',top+'px');
          companyPanel.style.setProperty('--operator-company-mobile-left',(viewport?.offsetLeft||0)+'px');
          companyPanel.style.setProperty('--operator-company-mobile-width',(viewport?.width||window.innerWidth)+'px');
          companyPanel.style.setProperty('--operator-company-mobile-height',height+'px');
        }else{
          if(companyPanel.parentElement!==layout||companyPanel.previousElementSibling!==companyPanelResize)layout.append(companyPanelResize,companyPanel);
          applyCompanyPanelWidth();
          companyPanel.style.setProperty('--operator-client-available-height',Math.max(1,top+height-Math.max(top,layoutTop))+'px');
        }
        syncChatInteraction();
      }
    };
    const open=(button=trigger,restore=false)=>{
      if(!current()||card.open)return;
      opener=button;if(!restore)dialogueBlock.open=true;if(typeof card.showModal==='function')card.showModal();else card.setAttribute('open','');for(const control of [trigger,title])control.setAttribute('aria-expanded','true');
      resizePanel();
      void refreshCase(true);
      if(!route.archive_read_only){
        if(groupBlock&&embeddedConversation?.supportCase&&!restore)groupBlock.open=true;
        else loadRoster();
        void showClientTransfer(route,card,current);
      }
      if(!snapshot)$('operatorCancelConversationName').focus({preventScroll:true});
    };
    trigger.onclick=()=>open(trigger);title.onclick=()=>open(title);
    $('operatorCancelConversationName').onclick=()=>close();
    card.addEventListener('cancel',event=>{event.preventDefault();close();});
    const hasLegacyCompanyPanel=()=>hasCompany()||canSidebarTransfer(currentDialog)||canCreateDeal()||hasGroupOperators();
    const companyAllowed=()=>current()&&(hasLegacyCompanyPanel()||hasCrm()||hasDialogCases(currentDialog));
    const restoreCasePanel=()=>supportCase&&!companyPanelViewport?.matches&&(hasCompany()||hasCrm());
    const openCompany=(restore=false)=>{
      if(!companyAllowed()||!companyPanel||companyPanel.open)return;
      companyPanel.setAttribute('open','');companyTrigger?.setAttribute('aria-expanded','true');
      mountDialogCompany(currentDialog);
      if(restore&&!mobileCompany()&&conversationPane.style.getPropertyValue('--operator-company-panel-width')){
        afterLayout(()=>{if(current()&&companyPanel.open)resizePanel();});
      }else resizePanel();
      window.tenantDialogueCompany?.refreshPublicLink?.();
      if(!restore)(mobileCompany()?$('operatorCompanyPanelClose'):($('operatorCompanyTab-main')||$('operatorSidebarTransfer')?.querySelector('summary')||(canCreateDeal()?createDealButton:null)))?.focus({preventScroll:true});
    };
    if(companyPanelViewport?.addEventListener){
      const onCompanyPanelViewportChange=event=>{
        const mobile=event.matches===true;
        if(mobile&&!companyPanelWasMobile)closeCompany(false);
        else if(!mobile&&companyPanelWasMobile&&restoreCasePanel())openCompany(true);
        companyPanelWasMobile=mobile;
        resizePanel();
      };
      companyPanelViewport.addEventListener('change',onCompanyPanelViewportChange);
      listeners.push(()=>companyPanelViewport.removeEventListener('change',onCompanyPanelViewportChange));
    }
    const dismissCompany=()=>closeCompany();
    if(companyPanel){
      companyTrigger.onclick=()=>{
        if(!companyAllowed())return;
        if(companyPanel.open){dismissCompany();return;}
        openCompany();
      };
      $('operatorCompanyPanelClose').onclick=dismissCompany;
      if(restoreCasePanel())openCompany(true);
    }
    for(const target of [window,window.visualViewport])if(target?.addEventListener){
      target.addEventListener('resize',resizePanel);
      listeners.push(()=>target.removeEventListener?.('resize',resizePanel));
    }
    window.visualViewport?.addEventListener?.('scroll',resizePanel);
    listeners.push(()=>window.visualViewport?.removeEventListener?.('scroll',resizePanel));
    const listen=(type,fn,capture=false)=>{document.addEventListener(type,fn,capture);listeners.push(()=>document.removeEventListener(type,fn,capture));};
    listen('keydown',event=>{
      if(event.key!=='Escape'||(!card.open&&!companyPanel?.open)||event.defaultPrevented||
         document.querySelector('#operatorLifecycleModal,#operatorCreateCaseModal:not([hidden]),#nativeDealModal.show,dialog[open]:not(#operatorClientCard,#operatorCompanyPanel)'))return;
      if(event.target.closest?.('[data-company-set-picker]')?.querySelector('#operatorCompanySetSearch:not([hidden])'))return;
      event.preventDefault();event.stopImmediatePropagation();
      if(card.open)close();else dismissCompany();
    },true);
    const destroy=()=>{clientCardDispose();card.remove();};
    listen('tenant-chat-close',destroy);
    listen('tenant-auth-invalid',destroy);
    const closeAll=()=>{close(false);closeCompany(false);};
    listen('tenant-auth-pending',()=>{authorized=false;closeAll();});
    listen('tenant-view',event=>{if(event.detail?.view!=='dialogs')closeAll();});
    listen('tenant-profile',()=>{
      authorized=owner===identity(member)&&hasRight('dialogs');
      if(!current()){closeAll();return;}
      if(card.open)void refreshCase(true);
      if(!companyPanel)return;
      if(createDealButton)createDealButton.parentElement.hidden=!canCreateDeal();
      companyTrigger.hidden=!companyAllowed();
      if(!companyAllowed())closeCompany(false);
      else if(companyPanel.open)window.tenantDialogueCompany?.refreshPublicLink?.(true);
      else if(restoreCasePanel())openCompany(true);
    });
    listen('tenant-dialog-reauthorized',()=>{if(card.open)void refreshCase(true);});
    clientCardDispose=(preservePublicLink=false)=>{
      if(refreshClientSupportCase===refreshCase)refreshClientSupportCase=()=>{};
      listeners.forEach(remove=>remove());close(false);closeCompany(false,preservePublicLink);
      companyPanelResize?.remove();companyPanel?.remove();
    };
    const activeCard=()=>{
      const active=$('operatorClientCard');
      return active?.dataset.scope===scope&&owner===identity(member)?active:null;
    };
    async function persistName(){
      if(!input||!current()||!card.open||pendingClientNames.has(scope))return;
      const desired=input.value.trim();
      if(desired===savedName)return;
      pendingClientNames.add(scope);input.readOnly=true;error.textContent='';saved.hidden=true;
      try{
        if(await saveDisplayName('conversation',desired)){
          savedName=(currentDialog.manual_display_name||dialogTitle(currentDialog)).trim();
          const active=activeCard(),field=active?.querySelector('#operatorConversationNameInput');
          const indicator=active?.querySelector('[data-client-name-saved]');
          if(field)field.value=savedName;
          if(indicator)indicator.hidden=false;
        }
      }catch(failure){
        const feedback=activeCard()?.querySelector('[data-client-card-error]');
        if(feedback)feedback.textContent=failure.message;
      }finally{
        pendingClientNames.delete(scope);
        const field=activeCard()?.querySelector('#operatorConversationNameInput');
        if(field)field.readOnly=false;
      }
    }
    const phoneForm=card.querySelector('#operatorManualDisplayPhone');
    if(phoneForm){
      const phoneInput=phoneForm.querySelector('input'),phoneButton=phoneForm.querySelector('button');
      phoneInput.disabled=phoneButton.disabled=pendingManualPhones.has(scope);
      phoneForm.onsubmit=async event=>{
        event.preventDefault();
        if(!current()||!canEditManualPhone(currentDialog)||pendingManualPhones.has(scope))return;
        const phone=verifiedDialogPhone({phone:phoneInput.value});
        const status=node=>node?.querySelector('[data-manual-phone-status]');
        if(!phone){status(card).textContent=duplicateCopy('noPhone');return;}
        const version=epoch;
        pendingManualPhones.add(scope);phoneInput.disabled=phoneButton.disabled=true;status(card).textContent='';
        try{
          const result=await api('dialogs/contact-display-phone','POST',{...duplicateRoute(route),phone});
          const stored=verifiedDialogPhone({phone:result?.display_phone});
          if(!stored)throw new Error('no display phone');
          if(version!==epoch||owner!==identity(member)||!sameDialog(currentDialog,route)||!canUseDuplicateSearch())return;
          currentDialog.manual_display_phone=stored;
          if(sameDialog(currentPage?.dialog,route))currentPage.dialog.manual_display_phone=stored;
          for(const row of rows)if(sameDialog(row,route))row.manual_display_phone=stored;
          const active=activeCard(),field=active?.querySelector('#operatorManualDisplayPhoneInput');
          if(field)field.value=stored;
          if(status(active))status(active).textContent=clientCardText('saved');
          for(const label of [active?.querySelector('[data-panel-phone]'),head.querySelector('[data-header-phone]')])if(label)label.textContent=visualDialogPhone(currentDialog);
          renderRows();
        }catch{if(version===epoch&&status(activeCard()))status(activeCard()).textContent=duplicateCopy('failed');}
        finally{
          pendingManualPhones.delete(scope);
          activeCard()?.querySelectorAll('#operatorManualDisplayPhone input,#operatorManualDisplayPhone button').forEach(field=>field.disabled=false);
        }
      };
    }
    if(form){
      form.onsubmit=event=>{event.preventDefault();void persistName();};
      input.onblur=()=>void persistName();
      input.oninput=()=>{saved.hidden=true;error.textContent='';};
    }
    if(companySnapshot&&companyPanel){
      openCompany(true);
      if(companySnapshot.focus&&companyPanel.contains($(companySnapshot.focus)))$(companySnapshot.focus).focus({preventScroll:true});
      companyPanel.querySelector('.operator-client-panel-content').scrollTop=companySnapshot.scroll;
    }
    if(snapshot){
      [...card.querySelectorAll('.operator-client-panel-block')].forEach((block,index)=>{if(index<snapshot.blocks.length)block.open=snapshot.blocks[index];});
      open(trigger,true);if(snapshot.focus&&card.contains($(snapshot.focus)))$(snapshot.focus).focus({preventScroll:true});
      if(input&&snapshot.start!==undefined)try{input.setSelectionRange(snapshot.start,snapshot.end);}catch{}
      card.querySelector('.operator-client-panel-content').scrollTop=snapshot.scroll||0;
    }
  }
  function agentModeLabel(route){
    if(route.agent_status==='restricted')return assignmentLabel(route);
    if(route.group_coordination?.primary_agent_id&&route.group_coordination.state==='human')return t('groupAgentHuman');
    if(route.group_coordination?.primary_agent_id&&route.group_coordination.state==='paused')return t('groupAgentPaused');
    if(route.group_coordination?.primary_agent_id&&route.group_coordination.state==='active'){
      if(route.agent_status==='error')return t('aiStatusError');
      if(route.agent_status==='automatic')return t('aiModeAutomatic');
      if(route.agent_status==='review')return t('aiModeReview');
      if(route.agent_status==='attention')return t('aiNeedsAttention');
      if(route.agent_mode==='manual')return t('groupAgentManual');
      return t('groupAgentAssigned');
    }
    if(route.agent_status==='error')return t('aiStatusError');
    if(route.agent_status==='automatic')return t('aiModeAutomatic');
    if(route.agent_status==='review'||(route.agent_status==='manual'&&route.agent_mode==='review'))return t('aiModeReview');
    if(route.agent_status==='manual')return t('aiModeManual');
    if(route.agent_status==='attention')return t('aiNeedsAttention');
    if(route.agent_status==='needs_assignment')return t('assignmentRequired');
    if(route.group_coordination&&!route.group_coordination.primary_agent_id)return (route.group_coordination.assignments||[]).length?t('groupNoCurrentAgent'):t('groupAssignmentRequired');
    if(!route.agent_id)return (route.agent_assignment?.agents?.length||0)?t('assignmentRequired'):t('noAvailableAgent');
    return route.agent_available?(route.agent_mode==='manual'?t('aiModeManual'):route.agent_mode==='review'?t('aiModeReview'):t('aiModeAutomatic')):t('aiNeedsAttention');
  }
  function assignmentLabel(route){
    if(route.assignment_display?.assigned)return route.assignment_display.name;
    if(route.agent_status==='restricted'&&!route.assignment_display)return ({ru:'Сведения об агенте недоступны',az:'Agent məlumatları əlçatan deyil',en:'Agent details unavailable'})[i18n.language]||'Agent details unavailable';
    return route.agent_name||t('noAgent');
  }
  function compactAgentModeLabel(route){
    const lang=window.tenantI18n?.language||'ru';
    const labels={ru:{review:'AI · Полуавто',manual:'AI · Ручной',automatic:'AI · Авто',attention:'AI · Проверка'},az:{review:'AI · Yarı avto',manual:'AI · Əl',automatic:'AI · Avto',attention:'AI · Yoxla'},en:{review:'AI · Semi-auto',manual:'AI · Manual',automatic:'AI · Auto',attention:'AI · Check'}};
    const status=route.agent_status==='manual'&&route.agent_mode==='review'?'review':route.agent_status||((route.agent_id&&route.agent_available)?(route.agent_mode||'automatic'):'');
    return labels[lang]?.[status]||agentModeLabel(route);
  }
  function dialogCondition(route){
    if(route.handoff_active)return t('handoffActive');
    if(route.agent_mode==='manual'&&route.agent_id)return t('manualCopilotAvailable');
    if(!route.can_resume_dialog_ai&&['conversation_identity_conflict','legacy_channel_ambiguous','unverified_outbound_audio'].includes(route.reason)){
      return t(route.reason==='unverified_outbound_audio'?'resumeCheckAudio':'resumeCheckIdentity');
    }
    if(route.agent_mode==='review'&&route.agent_id&&route.provider==='connect'&&!route.group_coordination){
      if(route.can_resume_dialog_ai)return t('reviewPaused');
      if(reviewDraftPaused(route))return '';
      return route.lifecycle?.state==='accepted'?t('reviewDraftNextIncoming'):t('reviewDraftAccept');
    }
    if(route.state==='paused')return t('automaticRepliesPaused');
    if(route.state==='human')return route.reason==='operator_agent_assigned'?t('assignedNotResumed'):t('automaticRepliesStopped');
    return '';
  }
  function dialogReason(route){if(route.agent_status_reason)return i18n.reason?i18n.reason(route.agent_status_reason):t('reasonUnknown');if(route.agent_assignment&&!route.agent_assignment.allowed&&route.agent_assignment.reason)return assignmentReason(route.agent_assignment.reason);const code=route.display_reason||route.reason;return !code&&route.display_state==='active'?'—':i18n.reason?i18n.reason(code):t('reasonUnknown');}
  function compactExplanation(route,reasonText){if(!route.controls_allowed)return i18n.reason?i18n.reason(route.control_block_reason):t('noAccess');if(['paused','human'].includes(route.state)&&!route.resume_allowed)return i18n.reason?i18n.reason(route.resume_block_reason):t('noAccess');if(['human','paused','blocked','error','unmanaged'].includes(route.display_state)||['attention','needs_assignment','error'].includes(route.agent_status))return reasonText;return '';}
  const diagnosisCopy={ru:{title:'Почему AI не отвечает?',checking:'Проверяю условия диалога…',close:'Закрыть',what:'Что делать?',details:'Технические подробности',agent:'Агент включён',agentOff:'Агент выключен',agentUnknown:'Не удалось проверить агента',channel:'WhatsApp-канал подключён',channelOff:'WhatsApp-канал недоступен',channelUnknown:'Не удалось проверить WhatsApp-канал',groups:'Работа в группах разрешена',groupsOff:'Работа в группах не разрешена',groupsPrivate:'Для личного диалога разрешение групп не требуется',mode:'Режим агента',schedule:'Расписание активно',scheduleOff:'Сейчас вне расписания агента',scheduleAny:'У агента нет ограничения по расписанию',dialog:'Состояние диалога',human:'Диалог передан сотруднику',paused:'AI приостановлен в диалоге',active:'AI не приостановлен в этом диалоге',limits:'Ограничения компании и сервера',limitOk:'Подтверждённых общих ограничений не найдено',limitUnknown:'Не удалось проверить общие ограничения',last:'Последний результат обработки',lastUnknown:'Нет подтверждённого результата для этого диалога',resume:'Доступность Resume',resumeAvailable:'Сервер разрешает возобновить AI',resumeUnavailable:'Resume сейчас недоступен',resumeNotNeeded:'Resume не требуется: AI не остановлен',ok:'Выполнено',blocked:'Есть ограничение',unknown:'Не удалось проверить',enableAgent:'Включите агента в настройках.',checkChannel:'Проверьте подключение и статус WhatsApp-канала.',allowGroups:'Разрешите обработку групповых сообщений, если это необходимо.',checkSchedule:'Проверьте рабочее расписание агента.',resumeAction:'Возобновите AI в диалоге, если сервер разрешает Resume.',administrator:'Не удалось определить точную причину. Требуется проверка администратора.',noAction:'Подтверждённых блокировок не найдено. Проверьте следующее новое сообщение клиента.',technicalWorker:'Worker heartbeat',technicalDeployment:'Deployment',technicalFlags:'Ограничения сервера',technicalQueue:'Очередь AI',technicalCodes:'Коды событий',noData:'Нет данных',lastSent:'Ответ отправлен',lastDraft:'Ответ подготовлен как черновик',lastWaiting:'Сообщение ожидает обработки',lastError:'Сообщение не обработано',lastSkipped:'Сообщение пропущено условиями агента'},az:{title:'AI niyə cavab vermir?',checking:'Dialoq şərtləri yoxlanılır…',close:'Bağla',what:'Nə etmək lazımdır?',details:'Texniki məlumat',agent:'Agent aktivdir',agentOff:'Agent söndürülüb',agentUnknown:'Agenti yoxlamaq mümkün olmadı',channel:'WhatsApp kanalı qoşulub',channelOff:'WhatsApp kanalı əlçatan deyil',channelUnknown:'WhatsApp kanalını yoxlamaq mümkün olmadı',groups:'Qrup mesajlarına icazə verilib',groupsOff:'Qrup mesajlarına icazə verilməyib',groupsPrivate:'Şəxsi dialoq üçün qrup icazəsi tələb olunmur',mode:'Agent rejimi',schedule:'İş qrafiki aktivdir',scheduleOff:'Hazırda agentin iş qrafikindən kənardadır',scheduleAny:'Agent üçün iş qrafiki məhdudiyyəti yoxdur',dialog:'Dialoqun vəziyyəti',human:'Dialoq əməkdaşa ötürülüb',paused:'Dialoqda AI dayandırılıb',active:'Bu dialoqda AI dayandırılmayıb',limits:'Şirkət və server məhdudiyyətləri',limitOk:'Təsdiqlənmiş ümumi məhdudiyyət tapılmadı',limitUnknown:'Ümumi məhdudiyyətləri yoxlamaq mümkün olmadı',last:'Son emal nəticəsi',lastUnknown:'Bu dialoq üçün təsdiqlənmiş nəticə yoxdur',resume:'Resume əlçatanlığı',resumeAvailable:'Server AI-ni davam etdirməyə icazə verir',resumeUnavailable:'Resume hazırda əlçatan deyil',resumeNotNeeded:'Resume lazım deyil: AI dayandırılmayıb',ok:'Yerinə yetirilib',blocked:'Məhdudiyyət var',unknown:'Yoxlamaq mümkün olmadı',enableAgent:'Agentin ayarlarda aktiv edin.',checkChannel:'WhatsApp kanalının qoşulmasını və statusunu yoxlayın.',allowGroups:'Lazımdırsa, qrup mesajlarının emalına icazə verin.',checkSchedule:'Agentin iş qrafikini yoxlayın.',resumeAction:'Server Resume-a icazə verirsə, dialoqda AI-ni davam etdirin.',administrator:'Dəqiq səbəbi müəyyən etmək mümkün olmadı. Administrator yoxlaması tələb olunur.',noAction:'Təsdiqlənmiş bloklama yoxdur. Müştərinin növbəti yeni mesajını yoxlayın.',technicalWorker:'Worker heartbeat',technicalDeployment:'Deployment',technicalFlags:'Server məhdudiyyətləri',technicalQueue:'AI növbəsi',technicalCodes:'Hadisə kodları',noData:'Məlumat yoxdur',lastSent:'Cavab göndərilib',lastDraft:'Cavab qaralama kimi hazırlanıb',lastWaiting:'Mesaj emal gözləyir',lastError:'Mesaj emal edilmədi',lastSkipped:'Mesaj agentin şərtlərinə görə buraxıldı'},en:{title:'Why is AI not replying?',checking:'Checking dialogue conditions…',close:'Close',what:'What should I do?',details:'Technical details',agent:'Agent is enabled',agentOff:'Agent is disabled',agentUnknown:'Could not verify the agent',channel:'WhatsApp channel is connected',channelOff:'WhatsApp channel is unavailable',channelUnknown:'Could not verify the WhatsApp channel',groups:'Group messages are allowed',groupsOff:'Group messages are not allowed',groupsPrivate:'A private dialogue does not need group permission',mode:'Agent mode',schedule:'Schedule is active',scheduleOff:'The agent is outside its schedule',scheduleAny:'The agent has no schedule restriction',dialog:'Dialogue state',human:'Dialogue is handed to an employee',paused:'AI is paused in this dialogue',active:'AI is not paused in this dialogue',limits:'Company and server restrictions',limitOk:'No confirmed general restriction was found',limitUnknown:'Could not verify general restrictions',last:'Last processing result',lastUnknown:'No confirmed result exists for this dialogue',resume:'Resume availability',resumeAvailable:'The server allows AI to resume',resumeUnavailable:'Resume is currently unavailable',resumeNotNeeded:'Resume is not needed: AI is not stopped',ok:'Passed',blocked:'Restriction found',unknown:'Could not verify',enableAgent:'Enable the agent in settings.',checkChannel:'Check the WhatsApp channel connection and status.',allowGroups:'Allow group-message processing if it is needed.',checkSchedule:'Check the agent schedule.',resumeAction:'Resume AI in the dialogue only if the server allows it.',administrator:'The exact cause could not be determined. Administrator review is required.',noAction:'No confirmed block was found. Check the customer’s next new message.',technicalWorker:'Worker heartbeat',technicalDeployment:'Deployment',technicalFlags:'Server restrictions',technicalQueue:'AI queue',technicalCodes:'Event codes',noData:'No data',lastSent:'Reply sent',lastDraft:'Reply prepared as a draft',lastWaiting:'Message is awaiting processing',lastError:'Message was not processed',lastSkipped:'Message was skipped by agent conditions'}};
  Object.assign(diagnosisCopy.ru,{technicalTenant:'Tenant ID',technicalScope:'Tenant/channel scope'});Object.assign(diagnosisCopy.az,{technicalTenant:'Tenant ID',technicalScope:'Tenant/channel scope'});Object.assign(diagnosisCopy.en,{technicalTenant:'Tenant ID',technicalScope:'Tenant/channel scope'});
  Object.assign(diagnosisCopy.ru,{aiUnavailable:'Общая диагностика AI недоступна для вашей роли.'});
  Object.assign(diagnosisCopy.az,{aiUnavailable:'Ümumi AI diaqnostikası rolunuz üçün əlçatan deyil.'});
  Object.assign(diagnosisCopy.en,{aiUnavailable:'Company-wide AI diagnostics are unavailable for your role.'});
  const dx=key=>(diagnosisCopy[window.tenantI18n?.language||'ru']||diagnosisCopy.ru)[key]||diagnosisCopy.ru[key]||key;
  const dxNode=(tag,text,className)=>{const node=document.createElement(tag);if(text!=null)node.textContent=String(text);if(className)node.className=className;return node;};
  const dxReason=code=>code&&i18n.reason?i18n.reason(code):dx('administrator');
  const dxRouteMatches=(event,route)=>event?.agent_id&&String(event.agent_id)===String(route.agent_id||'')&&event.channel?.provider===route.provider&&String(event.channel?.id||'').endsWith(':'+String(route.channel_id||''))&&Number(event.dialog?.lead_id)===Number(route.lead_id);
  function closeDialogDiagnostics(restoreFocus=true){diagnosticRevision++;const modal=$('operatorDiagnosticsModal');if(modal){modal.hidden=true;modal.replaceChildren();}const chat=$('chatRows');if(chat&&diagnosticScroll!==null)chat.scrollTop=diagnosticScroll;diagnosticScroll=null;const target=diagnosticFocus;diagnosticFocus=null;if(restoreFocus)(target?.isConnected?target:$('operatorMoreActions')?.querySelector('summary'))?.focus();}
  function diagnosisRow(host,state,title,description){const row=dxNode('section',null,'operator-diagnostic-row');row.dataset.state=state;const icon=dxNode('span',state==='ok'?'✓':state==='blocked'?'!':'?','operator-diagnostic-icon');icon.setAttribute('aria-label',dx(state));const copy=dxNode('div');copy.append(dxNode('strong',title),dxNode('p',description));row.append(icon,copy);host.append(row);}
  function diagnosisTechnical(host,technical,route){const fields=[['technicalTenant','tenant_id'],['technicalWorker','worker_last_seen_at'],['technicalDeployment','deployment_id'],['technicalFlags','server_flags'],['technicalQueue','queue'],['technicalCodes','reason_codes']];for(const [label,key] of fields){const value=technical?.[key],section=dxNode('section',null,'operator-diagnostic-technical-row');section.append(dxNode('h4',dx(label)));if(value==null||(Array.isArray(value)&&!value.length)){section.append(dxNode('p',dx('noData')));}else if(typeof value==='object'&&!Array.isArray(value)){const list=dxNode('dl');for(const [name,item] of Object.entries(value)){list.append(dxNode('dt',name),dxNode('dd',typeof item==='boolean'?(item?dx('ok'):dx('blocked')):typeof item==='number'?item:dx('noData')));}section.append(list);}else section.append(dxNode('p',Array.isArray(value)?value.join(', '):value));host.append(section);}const scope=dxNode('section',null,'operator-diagnostic-technical-row');scope.append(dxNode('h4',dx('technicalScope')),dxNode('p',[route.provider,route.channel_id,route.conversation_id].filter(Boolean).join(' · ')||dx('noData')));host.append(scope);}
  const legacyCopy={
    ru:{title:'Подтверждение канала старого диалога',check:'Проверить каналы',choose:'Выберите сохранённый WhatsApp-канал',restore:'Подтвердить канал и восстановить',confirm:'Подтвердить связь, сверенную по сохранённым маршрутам, сообщениям и событиям? Назначение и история сохранятся; AI останется остановлен.',saved:'Канал подтверждён. Обновите диалог; включение AI — отдельное действие.',unique_verified_route:'Канал однозначно подтверждён сохранёнными данными; конфликтов и ожидающих ответов нет.',multiple_channels:'Этот диалог найден в нескольких каналах. Выбор сотрудника сам по себе не подтверждает источник.',conflicting_state:'Для канала уже есть отдельное состояние. Автоматическое объединение запрещено.',legacy_agent_scope_mismatch:'Старый агент отсутствует или не имеет права работать на этом канале.',insufficient_evidence:'Сохранённых доказательств недостаточно; привязка остаётся заблокированной.',conflicting_evidence:'Задачи или события противоречат выбранному каналу либо агенту.',outstanding_work:'Есть ожидающие задачи, черновики или отправки с неопределённым результатом.',group_requires_review:'Для группы автоматическое восстановление не подтверждено; нужна отдельная проверка.',no_legacy_state:'Старое непривязанное состояние отсутствует.',evidence:'Сохранённые данные: {routes} маршрутов, {messages} сообщений, {jobs} задач, {drafts} черновиков, {events} каналов событий.',channelEvidence:'{messages} сообщений · {jobs} задач · {events} событий'},
    az:{title:'Köhnə dialoq üçün kanalın təsdiqi',check:'Kanalları yoxla',choose:'Saxlanmış WhatsApp kanalını seçin',restore:'Kanalı təsdiqlə və bərpa et',confirm:'Saxlanmış marşrut, mesaj və hadisələrə görə yoxlanmış əlaqə təsdiqlənsin? Təyinat və tarixçə saxlanacaq; AI dayandırılmış qalacaq.',saved:'Kanal təsdiqləndi. Dialoqu yeniləyin; AI ayrıca aktivləşdirilir.',unique_verified_route:'Kanal saxlanmış məlumatla birmənalı təsdiqləndi; ziddiyyət və gözləyən cavab yoxdur.',multiple_channels:'Bu dialoq bir neçə kanalda tapıldı. Əməkdaşın seçimi mənbəni təkbaşına sübut etmir.',conflicting_state:'Kanal üçün ayrıca vəziyyət mövcuddur. Avtomatik birləşdirmə qadağandır.',legacy_agent_scope_mismatch:'Köhnə agent yoxdur və ya bu kanala icazəsi çatmır.',insufficient_evidence:'Saxlanmış sübut kifayət etmir; əlaqə bloklanmış qalır.',conflicting_evidence:'Tapşırıqlar və ya hadisələr seçilmiş kanal/agentlə ziddiyyət təşkil edir.',outstanding_work:'Gözləyən tapşırıq, qaralama və ya nəticəsi qeyri-müəyyən göndəriş var.',group_requires_review:'Qrup üçün avtomatik bərpa təsdiqlənməyib; ayrıca yoxlama lazımdır.',no_legacy_state:'Əlaqəsiz köhnə vəziyyət yoxdur.',evidence:'Saxlanmış məlumat: {routes} marşrut, {messages} mesaj, {jobs} tapşırıq, {drafts} qaralama, {events} hadisə kanalı.',channelEvidence:'{messages} mesaj · {jobs} tapşırıq · {events} hadisə'},
    en:{title:'Confirm the legacy dialogue channel',check:'Review channels',choose:'Choose a saved WhatsApp channel',restore:'Confirm channel and recover',confirm:'Confirm the route verified against saved routes, messages and events? Assignment and history stay intact; AI remains stopped.',saved:'Channel confirmed. Refresh the dialogue; enabling AI remains separate.',unique_verified_route:'Persisted data uniquely confirms this channel; no conflicts or outstanding replies.',multiple_channels:'This dialogue exists on multiple channels. An operator choice alone does not prove its source.',conflicting_state:'A channel-local state already exists. Automatic merging is prohibited.',legacy_agent_scope_mismatch:'The legacy agent is missing or not scoped to this channel.',insufficient_evidence:'Persisted evidence is insufficient; the binding remains blocked.',conflicting_evidence:'Jobs or events conflict with the selected channel or agent.',outstanding_work:'Outstanding jobs, drafts or uncertain sends require review.',group_requires_review:'Automatic recovery for this group is not proven; separate review is required.',no_legacy_state:'No unbound legacy state exists.',evidence:'Saved evidence: {routes} routes, {messages} messages, {jobs} jobs, {drafts} drafts, {events} event channels.',channelEvidence:'{messages} messages · {jobs} jobs · {events} events'}
  };
  function legacyRecoveryControl(host,route,isCurrent){
    if(route.provider!=='connect'||![route.reason,route.resume_block_reason,route.control_block_reason,route.display_reason].includes('legacy_channel_ambiguous'))return;
    const copy=legacyCopy[window.tenantI18n?.language||'ru']||legacyCopy.ru,box=dxNode('section'),note=dxNode('p'),button=dxNode('button',copy.check),label=dxNode('label',copy.choose),select=dxNode('select');button.type='button';select.hidden=true;label.hidden=true;label.append(select);box.append(dxNode('h3',copy.title),note,label,button);host.append(box);let checked=null,selectedRoute=route;
    const read=async selected=>api('dialogs/legacy-recovery?'+historyQuery(selected)+'&'+new URLSearchParams({expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id}));
    const inspect=async selected=>{button.disabled=true;note.textContent='';try{checked=await read(selected);selectedRoute=selected;if(!isCurrent())return;const evidence=checked.evidence||{};note.textContent=[copy[checked.reason]||dx('administrator'),copy.evidence.replace('{routes}',evidence.route_count??0).replace('{messages}',evidence.message_count??0).replace('{jobs}',evidence.job_count??0).replace('{drafts}',evidence.draft_count??0).replace('{events}',evidence.event_channel_count??0)].join(' ');button.textContent=copy.restore;button.disabled=!checked.allowed;}catch(error){if(isCurrent()){note.textContent=error.message;button.disabled=false;}}};
    button.onclick=async()=>{if(checked?.allowed){if(!isCurrent()||!window.confirm(copy.confirm))return;button.disabled=true;try{await api('dialogs/legacy-recovery','POST',{provider:selectedRoute.provider,channel_id:selectedRoute.channel_id,conversation_id:selectedRoute.conversation_id,lead_id:selectedRoute.lead_id,expected_token:checked.expected_token,confirmed:true});if(isCurrent()){note.textContent=copy.saved;button.remove();label.remove();}}catch(error){if(isCurrent()){note.textContent=error.message;checked=null;button.disabled=false;}}return;}button.disabled=true;try{const initial=await read(route);if(!isCurrent())return;select.replaceChildren();const placeholder=dxNode('option',copy.choose);placeholder.value='';select.append(placeholder);for(const item of initial.channels||[]){const title=item.name||((window.tenantI18n?.language||'ru')==='az'?'WhatsApp kanalı':(window.tenantI18n?.language||'ru')==='en'?'WhatsApp channel':'WhatsApp-канал');const detail=[item.name||title,item.active?null:((window.tenantI18n?.language||'ru')==='en'?'inactive':(window.tenantI18n?.language||'ru')==='az'?'qeyri-aktiv':'неактивен'),copy.channelEvidence.replace('{messages}',item.message_count||0).replace('{jobs}',item.job_count||0).replace('{events}',item.event_count||0)].filter(Boolean).join(' · ');const option=dxNode('option',detail);option.value=JSON.stringify({provider:'connect',channel_id:item.channel_id,conversation_id:route.conversation_id,lead_id:item.lead_id});select.append(option);}label.hidden=false;select.hidden=false;button.disabled=true;if(!initial.channels?.length){note.textContent=copy[initial.reason]||dx('administrator');return;}select.onchange=()=>{checked=null;const value=select.value;if(!value){button.disabled=true;return;}inspect(JSON.parse(value));};if(initial.channels.length===1){select.value=select.options[1].value;await inspect(JSON.parse(select.value));}else {note.textContent=copy.multiple_channels;}}catch(error){if(isCurrent()){note.textContent=error.message;button.disabled=false;}}};
  }
  const continuationCopy={
    ru:{title:'Продолжить на существующем канальном состоянии',channel:'Выберите WhatsApp-канал',agent:'Выберите основного агента',save:'Сохранить разрешение для канала',confirm:'Разрешить продолжение только на выбранном канале? Старое состояние и история сохранятся. AI останется остановлен; Включить AI — отдельное действие.',saved:'Разрешение сохранено. Обновите выбранный диалог. AI остаётся остановлен; включение выполняется отдельно.',missing_state:'Нет одновременно старого и отдельного канального состояния.',must_be_stopped:'Сначала требуется остановить AI в выбранном канале.',outstanding_work:'Есть незавершённые задачи, черновики или отправки с неизвестным результатом.',no_eligible_agent:'Нет включённого основного агента с правами на этот канал.'},
    az:{title:'Mövcud kanal vəziyyəti ilə davam et',channel:'WhatsApp kanalını seçin',agent:'Əsas agenti seçin',save:'Kanal üçün icazəni saxla',confirm:'Yalnız seçilmiş kanalda davam etməyə icazə verilsin? Köhnə vəziyyət və tarixçə saxlanacaq. AI dayandırılmış qalacaq; aktivləşdirmə ayrıca edilir.',saved:'İcazə saxlanıldı. Seçilmiş dialoqu yeniləyin. AI dayandırılmış qalır; aktivləşdirmə ayrıca edilir.',missing_state:'Köhnə və ayrıca kanal vəziyyəti birlikdə mövcud deyil.',must_be_stopped:'Əvvəlcə seçilmiş kanalda AI dayandırılmalıdır.',outstanding_work:'Tamamlanmamış tapşırıq, qaralama və ya nəticəsi naməlum göndəriş var.',no_eligible_agent:'Bu kanala icazəsi olan aktiv əsas agent yoxdur.'},
    en:{title:'Continue on the existing channel state',channel:'Choose a WhatsApp channel',agent:'Choose a primary agent',save:'Save channel permission',confirm:'Allow continuation on the selected channel only? Legacy state and history will be preserved. AI will remain stopped; Resume is separate.',saved:'Permission saved. Refresh the selected dialogue. AI remains stopped; Resume is separate.',missing_state:'Both a legacy state and a separate channel state are required.',must_be_stopped:'Stop AI on the selected channel first.',outstanding_work:'Outstanding jobs, drafts or unknown send results require review.',no_eligible_agent:'No enabled primary agent is eligible for this channel.'}
  };
  function channelContinuationControl(host,route,isCurrent){
    if(route.provider!=='connect'||route.customer_kind==='group'||String(route.conversation_id).endsWith('@g.us')||![route.resume_block_reason,route.display_reason,route.assignment_block_reason].includes('legacy_channel_ambiguous'))return;
    const copy=continuationCopy[window.tenantI18n?.language||'ru']||continuationCopy.ru,box=dxNode('section'),start=dxNode('button',copy.title),note=dxNode('p');start.type='button';box.style.display='grid';box.style.gap='8px';box.append(start,note);host.append(box);
    const read=selected=>api('dialogs/legacy-continuation?'+historyQuery(selected)+'&'+new URLSearchParams({expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id}));
    start.onclick=async()=>{start.disabled=true;try{
      const initial=await read(route);if(!isCurrent())return;
      const channel=dxNode('select'),agent=dxNode('select'),save=dxNode('button',copy.save),channelLabel=dxNode('label',copy.channel),agentLabel=dxNode('label',copy.agent);
      channel.dataset.continuationChannel='';agent.dataset.continuationAgent='';save.dataset.continuationSave='';save.type='button';save.disabled=true;agent.disabled=true;
      const option=(select,value,label)=>{const o=dxNode('option',label);o.value=value;select.append(o);};
      option(channel,'',copy.channel);for(const item of initial.channels||[])option(channel,item.channel_id,item.name||copy.channel);option(agent,'',copy.agent);
      for(const label of [channelLabel,agentLabel]){label.style.display='grid';label.style.gap='4px';}for(const select of [channel,agent]){select.style.width='100%';select.style.minWidth='0';}channelLabel.append(channel);agentLabel.append(agent);box.append(channelLabel,agentLabel,save);start.remove();let selection=null,preview=null,epoch=0;
      channel.onchange=async()=>{const current=++epoch;save.disabled=true;agent.disabled=true;agent.replaceChildren();option(agent,'',copy.agent);preview=null;selection=null;note.textContent='';
        const item=(initial.channels||[]).find(c=>c.channel_id===channel.value);if(!item)return;
        const selected={...route,channel_id:item.channel_id,lead_id:item.lead_id};
        try{const checked=await read(selected);if(!isCurrent()||current!==epoch)return;preview=checked;selection=selected;note.textContent=copy[checked.reason]||'';
          if(!checked.allowed&&!checked.test_close_allowed)return;
          if(checked.test_close_allowed)note.textContent=({ru:'Будут закрыты без повторной обработки старые неизвестные запуски: ',az:'Təkrar icra edilmədən bağlanacaq köhnə naməlum icralar: ',en:'Old unknown runs to close without retry: '}[window.tenantI18n?.language||'ru'])+checked.test_close_count;
          for(const a of checked.agents||[])if(!checked.test_close_allowed||a.mode==='manual')option(agent,a.id,a.name);agent.disabled=false;
        }catch(error){if(isCurrent()&&current===epoch)note.textContent=error.message;}
      };
      agent.onchange=()=>{save.disabled=!(preview?.allowed||preview?.test_close_allowed)||!agent.value;};
      save.onclick=async()=>{if(!isCurrent()||!selection||!(preview?.allowed||preview?.test_close_allowed)||!agent.value||!window.confirm(copy.confirm))return;if(preview.test_close_allowed&&!window.confirm(({ru:'Подтверждаю: это мой тестовый диалог. Закрыть старые неизвестные запуски без повторной обработки и разрешить продолжение только на выбранном канале. Human Mode и Manual сохранятся.',az:'Təsdiq edirəm: bu mənim test dialoqumdur. Köhnə naməlum icraları təkrarlamadan bağla və yalnız seçilmiş kanalda davam etməyə icazə ver. Human Mode və Manual saxlanılır.',en:'I confirm this is my own test dialogue. Close old unknown runs without retry and permit only the selected channel. Human Mode and Manual remain unchanged.'})[window.tenantI18n?.language||'ru']))return;
        save.disabled=true;channel.disabled=true;agent.disabled=true;
        try{await api('dialogs/legacy-continuation','POST',{provider:'connect',channel_id:selection.channel_id,conversation_id:selection.conversation_id,lead_id:selection.lead_id,agent_id:agent.value,expected_token:preview.expected_token,confirmed:true,test_owner_confirmed:preview.test_close_allowed===true});if(isCurrent()){note.textContent=copy.saved;save.remove();}}
        catch(error){if(isCurrent()){note.textContent=error.message;channel.disabled=false;preview=null;}}
      };
    }catch(error){if(isCurrent()){note.textContent=error.message;start.disabled=false;}}};
  }
  const readAiDiagnostics=async path=>(await rawApi(endpoint+path,{}, {optionalScopedRead:true})).result;
  function openDialogDiagnostics(route,trigger=$('operatorMoreActions')?.querySelector('summary')){
    const current=++diagnosticRevision,chat=$('chatRows');diagnosticScroll=chat?chat.scrollTop:0;let modal=$('operatorDiagnosticsModal');if(!modal){modal=document.createElement('section');modal.id='operatorDiagnosticsModal';modal.hidden=true;document.body.append(modal);}if(modal.hidden)diagnosticFocus=trigger;modal.hidden=false;modal.innerHTML=`<div class="operator-diagnostics-backdrop" data-operator-diagnostics-close></div><article class="operator-diagnostics-card" role="dialog" aria-modal="true" aria-labelledby="operatorDiagnosticsTitle"><header><div><h2 id="operatorDiagnosticsTitle"></h2><p id="operatorDiagnosticsSubject"></p></div><button type="button" class="outline" id="operatorDiagnosticsClose"></button></header><div id="operatorDiagnosticsBody" class="operator-diagnostics-body" aria-live="polite"><div id="operatorAiDiagnostics"></div><div id="operatorReplyDiagnostics"></div></div></article>`;$('operatorDiagnosticsTitle').textContent=t('diagnostics');$('operatorDiagnosticsSubject').textContent=dialogTitle(route)+' · '+(assignmentLabel(route));$('operatorDiagnosticsClose').textContent=dx('close');$('operatorDiagnosticsClose').onclick=closeDialogDiagnostics;modal.querySelector('[data-operator-diagnostics-close]').onclick=closeDialogDiagnostics;const body=$('operatorAiDiagnostics');body.append(dxNode('p',dx('checking')));window.tenantChatSend?.renderDiagnostics?.($('operatorReplyDiagnostics'));$('operatorDiagnosticsClose').focus();
    const identityQuery=new URLSearchParams({expected_tenant_id:member?.tenant_id||'',expected_user_id:member?.telegram_id||'',limit:'30'}),isCurrent=()=>current===diagnosticRevision&&currentDialog?.lead_id===route.lead_id&&currentDialog?.channel_id===route.channel_id&&currentDialog?.conversation_id===route.conversation_id&&!modal.hidden;
    readAiDiagnostics('state?'+identityQuery).then(state=>{if(!isCurrent())return;body.replaceChildren();const agent=(state.agents||[]).find(item=>String(item.id)===String(route.agent_id||'')),channel=agent?.channels?.find(item=>item.provider===route.provider&&String(item.channel_id||'')===String(route.channel_id||'')),codes=channel?.reason_codes||[],recommendations=[];if(!agent){diagnosisRow(body,'unknown',dx('agentUnknown'),route.agent_name||dx('noData'));recommendations.push(dx('administrator'));}else{diagnosisRow(body,agent.enabled?'ok':'blocked',agent.enabled?dx('agent'):dx('agentOff'),agent.name);diagnosisRow(body,'ok',dx('mode'),agent.mode==='review'?t('filterAiReview'):agent.mode==='automatic'?t('filterAiAutomatic'):t('filterAiManual'));}
      const channelBlocked=route.channel_active===false||route.connected===false||codes.some(code=>['integration_disconnected','channel_connection_unconfirmed','channel_not_in_catalog'].includes(code));if(!channel)diagnosisRow(body,'unknown',dx('channelUnknown'),route.channel_name||dx('noData'));else diagnosisRow(body,channelBlocked?'blocked':'ok',channelBlocked?dx('channelOff'):dx('channel'),route.channel_name||channel.name||dx('noData'));if(channelBlocked)recommendations.push(dx('checkChannel'));
      const isGroup=route.customer_kind==='group',groupsAllowed=channel?.group_messages_allowed===true;if(isGroup){diagnosisRow(body,!channel?'unknown':groupsAllowed?'ok':'blocked',groupsAllowed?dx('groups'):dx('groupsOff'),groupsAllowed?route.channel_name||channel?.name:dxReason('group_messages_not_allowed'));if(!groupsAllowed)recommendations.push(dx('allowGroups'));}else diagnosisRow(body,'ok',dx('groupsPrivate'),route.channel_name||dx('noData'));
      if(!agent)diagnosisRow(body,'unknown',dx('schedule'),dx('noData'));else if(!agent.schedule?.start&&!agent.schedule?.windows?.length)diagnosisRow(body,'ok',dx('scheduleAny'),dx('noData'));else {diagnosisRow(body,agent.schedule_open===true?'ok':'blocked',agent.schedule_open===true?dx('schedule'):dx('scheduleOff'),(agent.schedule.windows||[agent.schedule]).map(w=>w.start+'–'+w.end).join(' · ')+' · '+(agent.schedule.timezone||dx('noData')));if(agent.schedule_open===false)recommendations.push(dx('checkSchedule'));}
      const stopped=['human','paused'].includes(route.state);diagnosisRow(body,'ok',dx('dialog'),route.state==='human'?dx('human'):route.state==='paused'?dx('paused'):dx('active'));
      const hardCodes=codes.filter(code=>['ai_agents_server_disabled','company_ai_disabled','emergency_stop','tenant_inactive','worker_unavailable','model_unavailable','ai_configuration_not_ready'].includes(code));if(!channel)diagnosisRow(body,'unknown',dx('limits'),dx('limitUnknown'));else diagnosisRow(body,hardCodes.length?'blocked':'ok',dx('limits'),hardCodes.length?dxReason(hardCodes[0]):dx('limitOk'));if(hardCodes.length)recommendations.push(dx('administrator'));
      const event=(state.events||[]).find(item=>dxRouteMatches(item,route));if(!event)diagnosisRow(body,'unknown',dx('last'),dx('lastUnknown'));else {const expectedStop=['manager_replied','human_handoff','conversation_human','conversation_human_or_paused','conversation_paused_or_human','conversation_paused','manager_pause','connect_human_takeover','customer_requested_manager','trigger_reply_sent_then_handoff'].includes(event.reason_code);const key=event.status==='sent'?'lastSent':event.status==='generated'?'lastDraft':event.status==='error'?'lastError':event.status==='skipped'?'lastSkipped':'lastWaiting';diagnosisRow(body,expectedStop||['sent','generated'].includes(event.status)?'ok':['error','skipped'].includes(event.status)?'blocked':'unknown',dx('last'),expectedStop?dxReason(event.reason_code):dx(key));if(!expectedStop&&['error','skipped'].includes(event.status))recommendations.push(dx('administrator'));}
      if(stopped&&route.agent_mode!=='manual'){const resumeState=route.resume_allowed===true?'ok':'blocked';diagnosisRow(body,resumeState,dx('resume'),route.resume_allowed===true?dx('resumeAvailable'):route.resume_block_reason?dxReason(route.resume_block_reason):dx('resumeUnavailable'));if(route.resume_allowed===true&&!isGroup&&!hardCodes.length)recommendations.push(dx('resumeAction'));else if(route.resume_allowed!==true)recommendations.push(dx('administrator'));}else diagnosisRow(body,'ok',dx('resume'),dx('resumeNotNeeded'));
      const actions=body.appendChild(dxNode('section',null,'operator-diagnostic-actions'));actions.append(dxNode('h3',dx('what')));const unique=[...new Set(recommendations)];for(const [index,item] of (unique.length?unique:[dx('noAction')]).entries()){const line=dxNode('p',item);if(index===0)line.dataset.primary='true';actions.append(line);}
      if(state.can_view_technical===true){legacyRecoveryControl(body,route,isCurrent);channelContinuationControl(body,route,isCurrent);}
      if(state.can_view_technical===true){const details=dxNode('details',null,'operator-diagnostic-technical'),content=dxNode('div');details.append(dxNode('summary',dx('details')),content);body.append(details);let loaded=false;details.ontoggle=async()=>{if(!details.open||loaded||!isCurrent())return;loaded=true;content.replaceChildren(dxNode('p',dx('checking')));try{const diagnostic=await readAiDiagnostics('state/technical?'+identityQuery);if(!isCurrent())return;content.replaceChildren();diagnosisTechnical(content,diagnostic.technical&&typeof diagnostic.technical==='object'?diagnostic.technical:{},route);}catch{if(isCurrent())content.replaceChildren(dxNode('p',dx('administrator')));}};}
      const audioMessages=(currentPage?.messages||[]).filter(message=>audioDiagnostics(message));if(audioMessages.length){const labels={ru:'Диагностика аудио',az:'Səs diaqnostikası',en:'Audio diagnostics'},section=dxNode('section',null,'operator-diagnostic-audio');section.setAttribute('aria-label',labels[i18n.language]||labels.en);section.append(dxNode('h3',labels[i18n.language]||labels.en));for(const message of audioMessages){const template=document.createElement('template');template.innerHTML=audioDiagnostics(message);if(template.content.firstElementChild)section.append(template.content.firstElementChild);}body.append(section);}
    }).catch(error=>{if(isCurrent())body.replaceChildren(dxNode('p',dx(error.status===403?'aiUnavailable':'administrator')));});
  }
  function closeGroupSettings(){groupSettingsRevision++;const modal=$('operatorGroupSettingsModal');if(modal){modal.hidden=true;modal.replaceChildren();}}
  async function openGroupSettings(route){
    const group=route.group_coordination,isGroup=Boolean(group);if(route.provider!=='connect')return;const current=++groupSettingsRevision;
    let modal=$('operatorGroupSettingsModal');if(!modal){modal=document.createElement('section');modal.id='operatorGroupSettingsModal';modal.hidden=true;document.body.append(modal);}
    modal.hidden=false;modal.innerHTML=`<div class="operator-group-settings-backdrop" aria-hidden="true"></div><article class="operator-group-settings-card" role="dialog" aria-modal="true" aria-labelledby="operatorGroupSettingsTitle"><header><div><h2 id="operatorGroupSettingsTitle"></h2><p id="operatorGroupSettingsSubject"></p></div><button type="button" class="outline" id="operatorGroupSettingsClose"></button></header><div id="operatorGroupSettingsBody" class="operator-group-settings-body"></div></article>`;
    $('operatorGroupSettingsTitle').textContent=t('groupSettingsTitle');$('operatorGroupSettingsSubject').textContent=dialogTitle(route)+' · '+(route.channel_name||t('channel'));$('operatorGroupSettingsClose').textContent=t('close');$('operatorGroupSettingsClose').onclick=closeGroupSettings;
    const body=$('operatorGroupSettingsBody');let choices,assignments=[],revision=0,currentAgentId='',legacyPreview=null,legacyPreviewValue='';
    try{
      if(isGroup){
        if(!group.can_configure)throw new Error(t('groupConfigureDenied'));
        assignments=Array.isArray(group.assignments)?group.assignments:[];revision=Number(group.revision)||0;
        choices=(group.agents||[]).filter(agent=>agent.role==='primary'&&(agent.scopes||[]).some(scope=>scope.provider==='connect'&&scope.allow_group_messages===true));
      }else{
        const result=await api('dialogs/agent-assignment?'+new URLSearchParams({...Object.fromEntries(historyQuery(route)),manage:'1'}));
        if(current!==groupSettingsRevision)return;choices=result.agents||[];revision=Number(result.revision)||0;currentAgentId=result.current_agent_id||route.agent_id||'';
        if(!result.can_manage)throw new Error(t('assignmentBusy'));
      }
    }catch(error){if(current!==groupSettingsRevision)return;body.append(dxNode('p',error.message||t('groupConfigureDenied')));$('operatorGroupSettingsClose')?.focus();return;}
    const single=assignments.length===1?assignments[0]:null,savedId=isGroup?(single?String(single.agent_id)+'|'+String(single.channel_id):''):String(currentAgentId||'');
    const currentOption=isGroup?choices.find(agent=>String(agent.id)===String(single?.agent_id)):choices.find(agent=>String(agent.id)===String(currentAgentId));
    body.append(dxNode('p',t('groupCurrentAgent')+': '+(currentOption?.name||(!assignments.length&&!currentAgentId?t('noAgent'):t('groupMissing')))));
    if(assignments.length>1)body.append(dxNode('p',t('groupLegacyAmbiguous')));
    const form=document.createElement('form');form.className='operator-group-settings-form';form.dataset.operatorGroupSettingsForm='true';const label=document.createElement('label'),select=document.createElement('select');select.setAttribute('aria-label',t('groupPrimary'));select.append(new Option(t('chooseAgent'),''));
    if(isGroup){const channels=group.channels||[];for(const agent of choices)for(const channel of channels){if((agent.scopes||[]).some(scope=>scope.provider==='connect'&&(!scope.channel_id||String(scope.channel_id)===String(channel.channel_id))&&scope.allow_group_messages===true))select.append(new Option(agent.name+' — '+channel.channel_name,String(agent.id)+'|'+String(channel.channel_id)));}}
    else for(const agent of choices)select.append(new Option(agent.name,String(agent.id)));
    if(savedId&&[...select.options].some(option=>option.value===savedId))select.value=savedId;
    else if(currentAgentId&&!choices.some(agent=>String(agent.id)===String(currentAgentId))){const stale=new Option(currentOption?.name||route.agent_name||t('groupMissing'),String(currentAgentId));stale.disabled=true;select.add(stale);select.value=String(currentAgentId);}
    label.append(dxNode('strong',t('groupPrimary')),select);form.append(label);
    const legacyBox=dxNode('section',null,'operator-group-legacy-preview'),legacyNote=dxNode('p',''),legacyDetails=document.createElement('details'),legacySummary=dxNode('summary',t('groupLegacyPreview')),legacyEvidence=dxNode('p',''),legacyPrior=dxNode('p',''),legacyBlockingHeading=dxNode('p',''),legacyInventory=dxNode('ul','', 'operator-group-legacy-work-items');legacyDetails.append(legacySummary,legacyEvidence,legacyPrior,legacyBlockingHeading,legacyInventory);legacyBox.hidden=true;legacyBox.append(legacyNote,legacyDetails);form.append(legacyBox);
    const actions=dxNode('div',null,'operator-group-settings-actions'),save=document.createElement('button'),cancel=document.createElement('button'),remove=document.createElement('button'),error=dxNode('p','');let requestId='';error.setAttribute('role','status');error.setAttribute('aria-live','polite');save.type='submit';save.className='primary';save.textContent=t('groupSave');cancel.type='button';cancel.className='outline';cancel.textContent=t('cancelEdit');cancel.onclick=closeGroupSettings;remove.type='button';remove.className='outline';remove.textContent=t('groupRemove');remove.disabled=!(assignments.length||currentAgentId);remove.onclick=()=>{select.value='';form.requestSubmit();};select.onchange=()=>{requestId='';};actions.append(save,cancel,remove);form.append(actions,error);form.onsubmit=async event=>{event.preventDefault();save.disabled=true;remove.disabled=true;try{
      const hasCurrent=Boolean(assignments.length||currentAgentId),nextValue=select.value;
      if(!nextValue&&!hasCurrent)throw Error(t('chooseAgent'));
      if(isGroup&&nextValue&&(!legacyPreview||legacyPreviewValue!==nextValue))throw Error(t('groupLegacyBlocked'));
      if(!nextValue&&hasCurrent&&!window.confirm(t('groupConfirmRemove')))return;
      if(isGroup){const next=nextValue?(()=>{const [agent_id,channel_id]=nextValue.split('|');return [{agent_id,channel_id}];})():[];let legacy_resolution;if(nextValue&&legacyPreview?.requires_resolution){if(legacyPreviewValue!==nextValue||!legacyPreview.allowed)throw Error(t('groupLegacyBlocked'));const channel=group.channels.find(row=>String(row.channel_id)===next[0].channel_id),agent=choices.find(row=>String(row.id)===next[0].agent_id),stopCount=Number(legacyPreview.safely_stoppable_queued_count)||0;const confirmation=[t('groupLegacyConfirmPrompt'),`${dialogTitle(route)} · ${channel?.channel_name||t('channel')} · ${agent?.name||''}`,stopCount?t('groupLegacyStopConfirm').replace('{count}',String(stopCount)):'',t('groupLegacyConfirm')].filter(Boolean).join('\n\n');if(!window.confirm(confirmation))return;legacy_resolution={confirmed:true,expected_token:legacyPreview.expected_token,agent_version:legacyPreview.agent_version,channel_id:next[0].channel_id,lead_id:legacyPreview.lead_id,agent_id:next[0].agent_id,...(stopCount?{cancel_queued_work:true}:{})};}else if(nextValue&&legacyPreviewValue&&legacyPreviewValue!==nextValue)throw Error(t('groupLegacyBlocked'));await api('dialogs/group-coordination','POST',{conversation_id:group.group_jid,expected_revision:revision,assignments:next,...(legacy_resolution?{legacy_resolution}:{})});}
      else {requestId=requestId||crypto.randomUUID();await api('dialogs/agent-assignment','POST',{provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id,agent_id:nextValue||null,expected_revision:revision,request_id:requestId});}
      if(current===groupSettingsRevision){closeGroupSettings();await refresh();await openDialog(route);}
    }catch(e){if(current===groupSettingsRevision)error.textContent=e.message;}finally{if(save.isConnected)save.disabled=isGroup&&legacyPreview?.requires_resolution&&(!legacyPreview.allowed||legacyPreviewValue!==select.value);if(remove.isConnected)remove.disabled=!(assignments.length||currentAgentId);}};
    const inspectLegacySelection=async()=>{
      const value=select.value;legacyPreview=null;legacyPreviewValue=value;legacyBox.hidden=true;
      if(!isGroup||!value)return;
      const [agent_id,channel_id]=value.split('|'),channel=group.channels.find(row=>String(row.channel_id)===channel_id);
      if(!channel)return;
      save.disabled=true;error.textContent='';
      const params=new URLSearchParams({provider:'connect',channel_id,conversation_id:group.group_jid,lead_id:String(channel.lead_id),agent_id,expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id});
      try{
        const result=await api('dialogs/group-legacy-resolution?'+params);
        if(current!==groupSettingsRevision||select.value!==value)return;
        legacyPreview=result;
        if(result.requires_resolution){
          legacyBox.hidden=false;
          const reasonKey=`groupLegacyReason_${String(result.reason||'unknown')}`;
          legacyNote.textContent=result.allowed?t('groupLegacyReview'):t(reasonKey)===(reasonKey)?t('groupLegacyReason_unknown'):t(reasonKey);
          const evidence=result.evidence||{},items=Array.isArray(result.work_items)?result.work_items:[],stoppable=Number(result.safely_stoppable_queued_count)||0,blocked=Number(result.blocked_work_count)||0,recordCount=Number(result.work_record_count)||items.length;
          const selectedState=evidence.selected_channel_state;
          if(result.allowed&&selectedState&&['paused','human'].includes(String(selectedState.state))){const stateKey=`groupLegacyChannelState_${selectedState.state}`,stateLabel=t(stateKey)===(stateKey)?String(selectedState.state):t(stateKey),stateAgent=choices.find(row=>String(row.id)===String(selectedState.agent_id)),agentLabel=stateAgent?.name?` · ${stateAgent.name}`:'';legacyNote.textContent+=' '+t('groupLegacySelectedStatePreserved').replace('{state}',stateLabel).replace('{agent}',agentLabel);}
          legacyEvidence.textContent=t('groupLegacyEvidence').replace('{routes}',String(evidence.route_count||0)).replace('{messages}',String(evidence.message_count||0)).replace('{links}',String(evidence.active_source_links||0)).replace('{work}',String(recordCount)+(result.work_inventory_truncated?'+':''));
          if(stoppable)legacyNote.textContent+=' '+t(blocked?'groupLegacyStopHeld':'groupLegacyStopNotice').replace('{count}',String(stoppable));
          if(blocked)legacyNote.textContent+=' '+t('groupLegacyBlockedWork').replace('{count}',String(blocked));
          legacyBlockingHeading.textContent=blocked?t('groupLegacyBlockingRecords').replace('{count}',String(blocked)):'';
          const prior=(result.current_assignments||[]).map(item=>{const oldAgent=choices.find(row=>String(row.id)===String(item.agent_id)),oldChannel=group.channels.find(row=>String(row.channel_id)===String(item.channel_id));return `${oldAgent?.name||t('groupMissing')} — ${oldChannel?.channel_name||t('channel')}`;});
          legacyPrior.textContent=t('groupLegacyPriorAssignments').replace('{assignments}',prior.length?prior.join('; '):t('noAgent'));
          const formatTime=value=>{if(!value)return'';const date=new Date(value);return Number.isNaN(date.getTime())?'':date.toLocaleString();};
          legacyInventory.replaceChildren(...items.map(item=>{
            const id=String(item.item_type==='job'?item.job_id:(item.item_id||item.job_id||'')).slice(0,80),relatedEvent=item.job_id&&String(item.job_id)!==id?String(item.job_id).slice(0,80):'',state=item.job_state||item.run_state||item.draft_state||item.event_state||'unknown',channelName=String(item.channel_id||'')?group.channels.find(row=>String(row.channel_id)===String(item.channel_id))?.channel_name||t('channel'):t('groupLegacyUnboundChannel'),type=t('groupLegacyMessageType_'+(item.message_type||'other')),attempts=item.attempts??item.event_attempts,lease=item.lease_until||item.event_lease_until,blocking=item.relevant_to_selection===true&&item.safely_stoppable!==true,rawCode=String(item.error_code||item.event_error_code||''),safeCode=/^[a-z0-9_:-]{1,64}$/i.test(rawCode)?rawCode:'',parts=[blocking?t('groupLegacyBlockingLabel'):'',`${item.item_type||'work'}: ${id}`,relatedEvent?`event: ${relatedEvent}`:'',item.run_id?`${t('groupLegacyRelatedRun')}: ${item.run_id}`:'',item.draft_id?`${t('groupLegacyRelatedDraft')}: ${item.draft_id}`:'',state,`${t('groupLegacyEventState')}: ${item.event_state||'unknown'}`,channelName,type,item.relevant_to_selection===false?t('groupLegacyOtherChannel'):'',item.model||'',attempts!=null?`${t('groupLegacyAttempts')}: ${attempts}`:'',safeCode?`${t('groupLegacyErrorCode')}: ${safeCode}`:'',lease?`${t('groupLegacyLease')}: ${lease}`:'',formatTime(item.created_at)?`${t('groupLegacyCreated')}: ${formatTime(item.created_at)}`:'',formatTime(item.updated_at)?`${t('groupLegacyUpdated')}: ${formatTime(item.updated_at)}`:'',formatTime(item.due_at)?`${t('groupLegacyDue')}: ${formatTime(item.due_at)}`:''];
            const row=dxNode('li',parts.filter(Boolean).join(' · '));if(blocking)row.dataset.blocking='true';return row;
          }));
          if(result.work_inventory_truncated)legacyInventory.append(dxNode('li',t('groupLegacyInventoryTruncated')));
          save.disabled=!result.allowed;
        }else save.disabled=false;
      }catch(e){if(current===groupSettingsRevision&&select.value===value){legacyPreview=null;legacyBox.hidden=false;legacyNote.textContent=e.message||t('groupLegacyBlocked');save.disabled=true;}}
    };
    select.onchange=()=>{requestId='';legacyPreview=null;legacyPreviewValue=select.value;inspectLegacySelection();};if(isGroup&&select.value)inspectLegacySelection();body.append(form);$('operatorGroupSettingsClose').focus();
  }
  function captureDialogInteractionState(route,host,includeScrollAnchor=true){
    const shell=host.querySelector('[data-operator-dialog]');if(shell?.dataset.dialogKey!==dialogKey(route))return null;
    const composer=host.querySelector('#chatText'),quote=host.querySelector('#operatorReplyQuote'),prompt=host.querySelector('#operatorCopilotPrompt'),copilot=host.querySelector('#operatorCopilot'),result=host.querySelector('#operatorCopilotResult'),insert=host.querySelector('#operatorCopilotInsert'),active=document.activeElement;
    const chat=host.querySelector('#chatRows'),chatRect=includeScrollAnchor?chat?.getBoundingClientRect():null,visibleMessage=includeScrollAnchor&&chat&&chatRect?[...chat.querySelectorAll('[data-message-id]')].find(node=>node.getBoundingClientRect().bottom>chatRect.top+1):null;
    const modeButton=[...host.querySelectorAll('[data-copilot-mode]')].find(button=>button.getAttribute('aria-pressed')==='true');
    const quoteTarget=quote&&!quote.hidden&&quote.dataset.quoteMessageId?{quote_message_id:quote.dataset.quoteMessageId,quote_channel_id:quote.dataset.quoteChannelId,quote_conversation_id:quote.dataset.quoteConversationId,pending:quote.dataset.replyPending==='true'}:null;
    let focus='';if(active===composer)focus='composer';else if(active===prompt)focus='copilotPrompt';else if(active?.id&&copilot?.contains(active))focus=active.id;
    let selection=null;if(focus)try{const field=focus==='composer'?composer:focus==='copilotPrompt'?prompt:active;selection={start:field.selectionStart,end:field.selectionEnd,direction:field.selectionDirection};}catch{}
    const state={draft:composer?.value,focus,selection,scrollAnchor:visibleMessage?{messageId:visibleMessage.dataset.messageId,offset:visibleMessage.getBoundingClientRect().top-chatRect.top,atBottom:atBottom(chat)}:null,quote:quoteTarget,copilotOpen:copilot&&!copilot.hidden,copilotPrompt:prompt?.value||'',copilotResult:result?.textContent||'',copilotResultHidden:result?.hidden??true,copilotInsertAvailable:insert&&!insert.hidden,copilotInsertContext:insert?.dataset.contextSignature||'',copilotMode:modeButton?.dataset.copilotMode||'chat',helperType:host.querySelector('#dialogHelperType')?.value||copilot?.dataset.helperType||'Helper',copilotScroll:copilot&&!copilot.hidden?(host.querySelector('#dialogHelperContent')?.scrollTop||0):0,copilotStatus:host.querySelector('#operatorCopilotStatus')?.textContent||'',templateOpen:host.querySelector('#operatorCopilotTemplates')?.open||false,templateFormHidden:host.querySelector('#operatorCopilotTemplateForm')?.hidden??true,templateName:host.querySelector('#operatorCopilotTemplateName')?.value||'',templateQuestion:host.querySelector('#operatorCopilotTemplateQuestion')?.value||'',templateId:host.querySelector('#operatorCopilotTemplateForm')?.dataset.editingId||''};
    // Saved composer text lives in session storage. A cached assistant panel
    // must not restore text that was cleared after an accepted send.
    // A provisional cached shell has no assistant editor. Its empty values
    // are placeholders, not an intentional edit of the saved assistant draft.
    if(!historyMergeId(displayedPage)&&!(shell.dataset.cacheProvisional==='true'&&!prompt))helperDrafts.set(contextKey('helper',route),{...state,draft:undefined,focus:'',copilotOpen:false});
    return state;
  }
  function restoreCaseDraft(route,composer){
    const key=contextKey('incoming-case-draft',route),draft=sessionStorage.getItem(key);if(!draft)return;
    const clearReview=()=>{const prior=$('operatorCaseDraftReview');if(prior){composer.removeEventListener('input',prior._draftInput);prior.remove();}};
    const use=()=>{composer.value=draft;composer.dispatchEvent(new Event('input',{bubbles:true}));sessionStorage.removeItem(key);clearReview();const status=$('operatorAIReplyStatus');if(status)status.textContent=copilotText('aiReplyReady');};
    if(!composer.value.trim()){use();return;}
    if(composer.value===draft){sessionStorage.removeItem(key);clearReview();return;}
    if($('operatorCaseDraftReview')?.dataset.caseDraft===draft)return;clearReview();
    const words=({ru:{title:'Черновик по ответу разработчика — клиенту не отправлен',kept:'Ваш текущий черновик сохранён. Освободите поле сообщения, чтобы использовать этот ответ.',use:'Вставить проверенный черновик'},az:{title:'Tərtibatçı cavabına əsaslanan qaralama — müştəriyə göndərilməyib',kept:'Cari qaralamanız saxlanılıb. Bu cavabı istifadə etmək üçün mesaj sahəsini boşaldın.',use:'Yoxlanmış qaralamanı əlavə et'},en:{title:'Developer reply draft — not sent to the customer',kept:'Your current draft is preserved. Clear the message field to use this reply.',use:'Use reviewed draft'}}[i18n.language]||{});
    const panel=document.createElement('section');panel.id='operatorCaseDraftReview';panel.dataset.caseDraft=draft;panel.className='operator-case-draft-review';const title=document.createElement('strong'),body=document.createElement('p'),hint=document.createElement('p'),insert=document.createElement('button');title.textContent=words.title;body.textContent=draft;hint.textContent=words.kept;insert.type='button';insert.className='outline';insert.textContent=words.use;insert.disabled=true;insert.onclick=()=>{if(!composer.value.trim())use();};panel._draftInput=()=>{insert.disabled=!!composer.value.trim();};composer.addEventListener('input',panel._draftInput);panel.append(title,body,hint,insert);composer.closest('.operator-composer').before(panel);
  }
  // Keep the mounted editor/media subtree for a refreshed snapshot of the
  // same route and permissions. Mutate the page object captured by handlers.
  function canonicalDialogScope(value){
    if(Array.isArray(value))return value.map(canonicalDialogScope);
    if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonicalDialogScope(value[key])]));
    return value;
  }
  const dialogRenderScope=route=>JSON.stringify(canonicalDialogScope([route?.shared_reminder?.can_schedule===true,Object.entries(route||{}).filter(([key])=>!(key==='customer_name'&&isDirectConnectDialog(route))&&!(key==='can_resume_dialog_ai'&&route.provider==='connect'&&route.lifecycle_enabled)&&!['unread_count','last_message_id','last_message_direction','last_message_type','last_message_text','last_message_preview','last_message_at','company_binding','dialog_company_name','shared_reminder','group_work_revision','group_active_operator_details'].includes(key)).map(([key,value])=>{
    if(key==='group_active_operators')return [key,Array.isArray(value)&&value.some(Boolean)];
    if(key!=='lifecycle'||!value)return [key,value];
    // A new incoming message advances both counters without changing the
    // mounted controls. Keep episode, operator and every action permission in
    // the scope; only the presence of an inbound affects the Accept control.
    const {accepted_by_name,company_completion,transfer_targets,revision,last_inbound_id,...lifecycle}=value;
    return [key,!!last_inbound_id,Object.entries(lifecycle).sort(([a],[b])=>a.localeCompare(b))];
    }).sort(([a],[b])=>a.localeCompare(b))]));
  function updateDialogueAcceptor(route,card=$('operatorClientCard')){
    if(card?.dataset.scope!==contextKey('client-card',route))return;
    const groupOperators=$('operatorCompanyPanel')?.querySelector('[data-group-active-operator-names]');
    if(groupOperators){
      const entries=route.group_active_operator_details;
      const names=entries?.length
        ?entries.filter(entry=>entry.name).map(entry=>[entry.name,entry.number||entry.source].filter(Boolean).join(' · '))
        :(route.group_active_operators||[]).filter(Boolean);
      groupOperators.textContent=names.join(', ');
      groupOperators.parentElement.hidden=!groupOperators.textContent;
    }
    const handler=route.lifecycle?.state==='accepted'?route.lifecycle?.current_operator_name||'':'';
    for(const row of [card.querySelector('[data-client-current-operator]'),$('operatorCompanyPanel')?.querySelector('[data-client-current-operator]')]){
      if(!row)continue;
      row.querySelector('span').textContent=handler;
      row.hidden=!handler;
      if(row.parentElement.id==='operatorSidebarDialogInfo'&&!row.parentElement.querySelector('[data-group-active-operator-names]'))row.parentElement.hidden=!handler;
    }
    const row=card.querySelector('[data-client-accepted-by]');
    if(!row)return;
    const name=route.lifecycle?.accepted_by_name||'';
    row.querySelector('span').textContent=name;
    row.hidden=!name;
  }
  function updateLatestIncomingShortcut(chat,page){
    const button=$('operatorLatestIncoming');
    if(!button)return;
    const messages=page.dialog.history_pair_id?(page.messages||[]):[];
    const incoming=messages.findLast(message=>message.direction==='incoming');
    button.hidden=!incoming||incoming===messages.at(-1);
    button.onclick=button.hidden?null:()=>{
      const node=[...chat.querySelectorAll('[data-message-id]')].find(row=>row.dataset.messageId===String(incoming.id));
      if(!node)return;
      const offset=node.getBoundingClientRect().top-chat.getBoundingClientRect().top;
      setTimelineScroll(chat,chat.scrollTop+offset-(chat.clientHeight-node.offsetHeight)/2,true);
    };
  }
  function renderDealProposal(route){
    const anchor=$('operatorAIReplyStatus'),previous=$('operatorDealProposal');
    const proposal=route?.deal_proposal;
    if(!anchor||embeddedConversation||!proposal){previous?.remove();return;}
    const key=JSON.stringify([i18n.language,proposal]);
    if(previous?.dataset.proposal===key)return;
    const c=({
      ru:{pick:'Выберите сделку',link:'Привязать к сделке',linked:'Переписка привязана к сделке',error:'Не удалось привязать переписку. Обновите диалог.'},
      az:{pick:'Sövdələşməni seçin',link:'Sövdələşməyə bağla',linked:'Yazışma sövdələşməyə bağlandı',error:'Yazışmanı bağlamaq mümkün olmadı. Dialoqu yeniləyin.'},
      en:{pick:'Choose a lead',link:'Link to lead',linked:'Conversation linked to the lead',error:'Could not link the conversation. Refresh the conversation.'}
    })[i18n.language]||{};
    const area=document.createElement('div');
    area.id='operatorDealProposal';
    area.className='operator-history-tools';
    area.dataset.proposal=key;
    const status=document.createElement('span');
    status.setAttribute('role','status');
    if(proposal.linked)status.textContent=c.linked;
    else{
      const deals=proposal.deals||[],single=proposal.suggested===true&&deals.length===1;
      if(!deals.length){previous?.remove();return;}
      const label=deal=>[deal.title||('#'+deal.id),deal.pipeline_name,deal.stage_name].filter(Boolean).join(' · ');
      let selector;
      if(!single){
        selector=document.createElement('select');
        selector.setAttribute('aria-label',c.pick);
        selector.add(new Option(c.pick,''));
        deals.forEach((deal,index)=>selector.add(new Option(label(deal),String(index))));
        area.append(selector);
      }
      const submit=document.createElement('button');
      submit.type='button';
      submit.className='outline';
      submit.textContent=single?c.link+' · '+label(deals[0]):c.link;
      if(single)submit.title=submit.textContent;
      submit.disabled=!single;
      if(selector)selector.onchange=()=>{submit.disabled=selector.value==='';};
      const revision=openRevision,who=identity(member);
      const current=()=>area.isConnected&&revision===openRevision&&who===identity(member)&&sameDialog(route,currentDialog);
      submit.onclick=async()=>{
        const deal=single?deals[0]:selector.value===''?null:deals[Number(selector.value)];
        if(!current()||!deal)return;
        submit.disabled=true;
        if(selector)selector.disabled=true;
        status.textContent='';
        try{
          await api('dialogs/deal-link','POST',{channel_id:route.channel_id,conversation_id:route.conversation_id,
            lead_id:Number(route.lead_id),context_id:proposal.context_id,deal_source:deal.source,
            deal_id:deal.id,suggested:single});
          if(current()){
            currentDialog.deal_proposal={linked:true};
            renderDealProposal(currentDialog);
          }
        }catch(error){
          if(!current())return;
          status.textContent=c.error;
          if(selector)selector.disabled=false;
          submit.disabled=false;
        }
      };
      area.append(submit);
    }
    area.append(status);
    if(previous)previous.replaceWith(area);
    else anchor.before(area);
  }
  function patchDialogPage(latest,{suppressRead=false}={}){
    const old=displayedPage,chat=$('chatRows');
    if(!old||!chat||displayedLanguage!==i18n.language||displayedRouteScope!==dialogRenderScope(latest.dialog)||latest.anchor_message_id&&latest.anchor_message_id!==old.anchor_message_id)return false;
    // Mounted handlers capture this exact route object. Refresh its values as
    // well as the visible page so Close/Dismiss submit the latest CAS revision
    // and inbound ID after an otherwise invisible history update.
    if(displayedRouteState&&sameDialog(displayedRouteState,latest.dialog)&&displayedRouteState!==latest.dialog){
      for(const key of Object.keys(displayedRouteState))if(!Object.prototype.hasOwnProperty.call(latest.dialog,key))delete displayedRouteState[key];
      Object.assign(displayedRouteState,latest.dialog);
      latest.dialog=displayedRouteState;
    }
    historyRefreshError();
    currentPage=old;old.messages ||= [];
    const follow=atBottom(chat),anchor=follow?null:timelineViewportAnchor(chat);
    reconcileGroupCopies(old,latest,chat,latest.dialog);
    patchDirectDialogNames(latest,old,chat);
    // Only a complete, unanchored history proves absence. A newest-page read
    // must not remove older messages explicitly loaded by the employee.
    if(latest.next_before===null&&!latest.anchor_message_id){
      const present=new Set((latest.messages||[]).map(message=>String(message.id)));
      old.messages=old.messages.filter(message=>{if(present.has(String(message.id)))return true;[...chat.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(message.id))?.remove();return false;});
      old.next_before=null;if($('operatorEarlier'))$('operatorEarlier').hidden=true;
    }
    const byId=new Map((old.messages||[]).map(m=>[String(m.id),m]));
    const newIncoming=(latest.messages||[]).some(message=>message.direction==='incoming'&&!byId.has(String(message.id)));
    if(newIncoming&&!latest.anchor_message_id)window.tenantAITools?.dialogChanged($('operatorAIReplyStatus'));
    updateDeliveryEvidence(latest,latest.dialog);updateAudioEvidence(latest,latest.dialog);updateVisualEvidence(latest,latest.dialog);
    for(const message of latest.messages||[]){
      const prior=byId.get(String(message.id));
      if(!prior){if(!(old.messages||[]).length&&chat.textContent.trim()===t('emptyHistory'))chat.replaceChildren();chat.insertAdjacentHTML('beforeend',dialogMessageMarkup([message],latest.dialog));old.messages.push(message);byId.set(String(message.id),message);}
      else {if(prior.media_version!==message.media_version||prior.message_type!==message.message_type||(prior.body!==message.body&&(!message.message_type||message.message_type==='text'))){const node=[...chat.querySelectorAll('[data-message-id]')].find(n=>n.dataset.messageId===String(message.id));if(node){const template=document.createElement('template');template.innerHTML=dialogMessageMarkup([message],latest.dialog);node.replaceWith(template.content);}}
        const ownChanged=prior.wa_reaction_event!==message.wa_reaction_event||
          prior.wa_reaction_available!==message.wa_reaction_available;
        if(!ownChanged)message.wa_reaction=prior.wa_reaction;
        if(ownChanged||JSON.stringify(prior.wa_peer_reactions||[])!==JSON.stringify(message.wa_peer_reactions||[])){
          const article=[...chat.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(message.id));
          paintReactions(article,message);
        }
        Object.assign(prior,message);}
    }
    window.tenantChatSend?.reconcilePreview(chat,latest.messages||[]);
    retainOperatorEvents(old,latest);const timelinePlaced=placeOperatorEvents(chat,old);
    for(const [key,value] of Object.entries(latest))if(!['messages','next_before','anchor_message_id','moizvonki_calls','moizvonkiTimeline','operator_events','operator_events_revision','operator_events_omitted_at','operator_events_retry_after_ms','operatorEventsRetryAt','shared_reminder_events','shared_reminder_events_omitted_at','sharedReminderTimeline','sharedReminderOmission','internal_comments','internal_comments_omitted_at','internalCommentTimeline','case_created_events','case_created_events_omitted_at','caseCreatedTimeline'].includes(key))old[key]=value;
    updateLatestIncomingShortcut(chat,old);
    currentDialog=old.dialog;displayedPage=old;renderHistoryMergeReadPicker();if(historyMergeId(old)||$('operatorComposerSource')?.dataset.mergeActionScope)renderComposerSourcePicker();updateDialogueAcceptor(currentDialog);mountDialogCompany(currentDialog);rememberDialogPage(old.dialog,old);restoreCaseDraft(old.dialog,$('chatText'));
    renderDealProposal(currentDialog);
    $('operatorMenuExtra')?._syncDialogResume?.();
    const anchorNode=anchor?.node.isConnected?anchor.node:
      anchor&&[...chat.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===anchor.node.dataset.messageId);
    setTimelineScroll(chat,follow?chat.scrollHeight:
      chat.scrollTop+(anchorNode?anchorNode.getBoundingClientRect().top-anchor.top:0),timelinePlaced||suppressRead);
    if(!follow&&newIncoming){const jump=$('operatorNewMessages');if(jump)jump.hidden=false;}
    document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
    if(newIncoming)scheduleExistingDraftReview(old);
    return true;
  }
  const reviewAttempts=new Set(),draftFlights=new Set();
  function reviewDraftPaused(route){
    const passive=['automatic_assignment_pending','operator_agent_assigned'];
    if(route.state==='paused')return !passive.includes(route.reason);
    if(route.state==='human')return ![...passive,'operator_accepted','manual_mode'].includes(route.reason);
    return false;
  }
  function canScheduleExistingDraft(route){
    return route?.can_send===true&&route.lifecycle?.state==='accepted'
      &&String(route.lifecycle.operator_id)===String(member?.telegram_id)
      &&(route.provider==='operator_widget'||route.provider==='connect'&&route.agent_mode==='review'&&!reviewDraftPaused(route));
  }
  function scheduleExistingDraftReview(page){
    const route=page?.dialog,input=$('chatText'),version=epoch,revision=openRevision;
    if(!input||page.anchor_message_id||!canScheduleExistingDraft(route))return;
    const scope=dialogRenderScope(route);
    const same=()=>version===epoch&&revision===openRevision&&$('chatText')===input
      &&input.isConnected&&!input.disabled&&!pendingDialogRoute&&inDialogsView()
      &&sameDialog(currentDialog,route)&&canScheduleExistingDraft(currentPage?.dialog)
      &&displayedRouteScope===scope&&dialogRenderScope(currentPage.dialog)===scope;
    queueMicrotask(()=>{if(same()&&currentPage===page)existingDraftReview(route,page,same);});
  }
  function existingDraftReview(route,page,same,{manual=false}={}){
    const input=$('chatText'),status=$('operatorAIReplyStatus');
    if(!input||!same()||!route.can_send||route.colleague_read_only||route.case_attachment||route.owner_overview_read_only)return;
    const latest=messages=>[...(messages||[])].reverse().find(row=>['incoming','outgoing'].includes(row.direction));
    const anchor=row=>String(row?.external_id||row?.id||'');
    const source=latest(page.messages),sourceId=anchor(source);
    if(!manual&&(!sourceId||source.direction!=='incoming'||input.value.trim()||
      route.lifecycle?.state!=='accepted'||String(route.lifecycle.operator_id)!==String(member?.telegram_id)))return;
    const before=input.value;
    if(manual&&before.trim()&&!window.confirm(t('replaceDraftConfirm')))return;
    const key=JSON.stringify([identity(member),route.provider,route.channel_id,route.conversation_id,route.lifecycle?.revision,sourceId]);
    if(draftFlights.has(key)||(!manual&&reviewAttempts.has(key)))return;
    draftFlights.add(key);
    reviewAttempts.add(key);
    if(reviewAttempts.size>128)reviewAttempts.delete(reviewAttempts.values().next().value);
    const payload={action:'reply_draft',provider:route.provider,lead_id:Number(route.lead_id),
      channel_id:route.channel_id,conversation_id:route.conversation_id,
      ...(manual?{request_id:crypto.randomUUID()}:{review:true})};
    api('dialogs/copilot','POST',payload).then(result=>{
      if(!same()||input.value!==before)return;
      if(!manual&&(result.source_message_id!==sourceId||anchor(latest(currentPage?.messages))!==sourceId))return;
      if(result?.approval_required===true){
        if(result.source_message_id===sourceId&&anchor(latest(currentPage?.messages))===sourceId)window.tenantAITools?.showReadApprovalRequired?.(status,result,api,same);
        return;
      }
      if(!result?.text)return;
      input.value=result.text;input.dispatchEvent(new Event('input',{bubbles:true}));
      if(status)status.textContent=t('aiReplyReady');
      window.tenantAITools?.showOperations(status,result.tool_operations,api,same,result.intake,()=>void refresh());
      if(manual)input.focus();
    }).catch(error=>{
      const issue=window.tenantAITools?.draftError?.(error);
      if((manual||issue)&&same()&&status)status.textContent=issue||error.message||t('aiReplyError');
    }).finally(()=>draftFlights.delete(key));
  }

  // The initial authorized snapshot and the live view share their layout.
  // Only renderDialog binds actions after a fresh full history response.
  function dialogShellMarkup(page,{firstMarkup,preview=false}={}){
    const route=page.dialog;
    return `<section data-operator-dialog data-dialog-key="${esc(dialogKey(route))}" ${route.owner_overview_read_only?'data-owner-overview-read-only':''} ${preview?'data-cache-provisional="true" aria-busy="true"':''} class="operator-dialog-shell${preview?' operator-dialog-cache-preview':''}"><p id="operatorChatError" class="operator-error" role="status"></p><div class="operator-dialog-body" id="operatorDialogBody"><section class="operator-chat-main"><div id="operatorMergedReadRoutes" hidden></div><div class="operator-chat-scrollarea"><div class="operator-history-tools"><button type="button" class="outline" id="operatorEarlier" ${(preview?page.has_earlier===true:page.next_before)?'':'hidden'}>${t('earlier')}</button><button type="button" id="operatorLatestIncoming" hidden>${esc(({ru:'К последнему входящему',az:'Son gələn mesaja',en:'Latest incoming'})[i18n.language]||'Latest incoming')}</button></div><div id="chatRows" class="operator-chat-history">${firstMarkup||(preview?cachedDialogMessageMarkup(route,page):dialogMessageMarkup(page.messages))||t('emptyHistory')}</div><button type="button" class="outline" id="operatorNewMessages" hidden>${esc(({ru:'Новые сообщения ↓',az:'Yeni mesajlar ↓',en:'New messages ↓'})[i18n.language]||'New messages ↓')}</button></div><p id="operatorAIReplyStatus" class="operator-error" role="status" aria-live="polite"></p><div id="operatorAIContextUsage" class="operator-ai-context" hidden></div><p id="operatorSendReason" class="sub"></p><div id="operatorAcceptAction" class="operator-accept-action"></div><div class="operator-composer">${composerContents({preview})}</div></section><div class="operator-copilot-backdrop" id="operatorCopilotBackdrop" hidden aria-hidden="true"></div><section class="operator-copilot" id="operatorCopilot" role="dialog" aria-label="${esc(copilotText('title'))}" hidden><header class="operator-copilot-header"><div><strong>${copilotText('title')}</strong><small>${esc(dialogTitle(route))}</small></div><button type="button" class="operator-icon-button" id="operatorCopilotClose" aria-label="${esc(completionText('close'))}" title="${esc(completionText('close'))}">×</button></header><div class="operator-copilot-actions operator-copilot-modes" aria-label="${esc(copilotText('title'))}"><button type="button" class="outline" data-copilot-mode="chat">${copilotText('question')}</button><button type="button" class="outline" data-copilot-mode="solution">${copilotText('solution')}</button><button type="button" class="outline" data-copilot-mode="instruction">${copilotText('instruction')}</button></div><label class="operator-copilot-prompt-label" for="operatorCopilotPrompt">${copilotText('prompt')}</label><textarea id="operatorCopilotPrompt" maxlength="1600" aria-label="${copilotText('prompt')}" placeholder="${copilotText('prompt')}"></textarea><div class="operator-copilot-actions"><button type="button" class="primary" id="operatorCopilotAsk">${copilotText('ask')}</button><button type="button" class="outline" id="operatorCopilotClear">${copilotText('clear')}</button></div><p id="operatorCopilotStatus" class="operator-error" role="status"></p><div id="operatorCopilotResult" class="operator-copilot-result" hidden></div><button type="button" class="outline" id="operatorCopilotInsert" hidden>${copilotTemplateText('insertResult')}</button><details id="operatorCopilotTemplates" class="operator-copilot-templates" hidden aria-label="${copilotTemplateText('title')}"><summary>${copilotTemplateText('title')}</summary><div id="operatorCopilotTemplateList" class="operator-copilot-template-list"></div><button type="button" class="outline" id="operatorCopilotTemplateCreate">${copilotTemplateText('create')}</button><form id="operatorCopilotTemplateForm" hidden><label>${copilotTemplateText('name')}<input id="operatorCopilotTemplateName" maxlength="80" required></label><label>${copilotTemplateText('question')}<textarea id="operatorCopilotTemplateQuestion" maxlength="1600" required></textarea></label><div class="operator-copilot-actions"><button type="submit" class="primary">${copilotTemplateText('save')}</button><button type="button" class="outline" id="operatorCopilotTemplateCancel">${copilotTemplateText('cancel')}</button></div></form><p id="operatorCopilotTemplateStatus" class="operator-error" role="status" aria-live="polite"></p></details></section></div></section>`;
  }

  function renderDialog(page,{suppressRead=false,replaceMergedHistory=false,firstMarkup,readingPosition,workState,widgetResume}={}){
    const route=page.dialog,host=$('operatorConversationContent');if(!host)return;
    if(!route.colleague_read_only)refreshDeliveryStatuses(page,route);
    scheduleGroupWorkRefresh();
    if(route.colleague_read_only){
      const query=historyQuery(route);query.set('observed_operator_id',route.observed_operator_id);
      query.set('expected_tenant_id',member.tenant_id);query.set('expected_user_id',member.telegram_id);
      if(colleagueId()===route.observed_operator_id)renderColleagueHistory(page,query);
      return;
    }
    const existingShell=host.querySelector('[data-operator-dialog]'),cacheProvisional=existingShell?.dataset.cacheProvisional==='true',cachedComposer=cacheProvisional?host.querySelector('#chatText'):null;
    if(!replaceMergedHistory&&existingShell?.dataset.dialogKey===dialogKey(route)&&existingShell.dataset.copilotBusy==='true'&&(!route.lifecycle_enabled||displayedRouteScope===dialogRenderScope(route))){updateDialogueAcceptor(route);copilotDeferredPage=page;return;}
    if(!cacheProvisional&&!replaceMergedHistory&&existingShell?.dataset.dialogKey===dialogKey(route)&&patchDialogPage(page,{suppressRead})){copilotDeferredPage=null;return;}
    const existingVoice=host.querySelector('[data-copilot-voice]');
    if(!replaceMergedHistory&&existingShell?.dataset.dialogKey===dialogKey(route)&&existingVoice?.isVoiceActive?.()&&(!route.lifecycle_enabled||displayedRouteScope===dialogRenderScope(route))){copilotDeferredPage=page;return;}
    if(existingVoice?.disposeVoice)void existingVoice.disposeVoice().catch(()=>{});
    if(copilotDeferredPage&&dialogKey(copilotDeferredPage.dialog)!==dialogKey(route))copilotDeferredPage=null;
    const promoteCache=cacheProvisional&&!replaceMergedHistory&&existingShell.dataset.dialogKey===dialogKey(route)
      &&promotableDialogPreviews.has(existingShell);
    if(!promoteCache)document.dispatchEvent(new CustomEvent('tenant-chat-render'));
    const helperKey=contextKey('helper',route),savedHelper=helperDrafts.get(helperKey),liveInteraction=captureDialogInteractionState(route,host,!cacheProvisional||promoteCache);
    const captured=cacheProvisional&&savedHelper?{...liveInteraction,...savedHelper,draft:liveInteraction?.draft??savedHelper.draft,focus:liveInteraction?.focus||savedHelper.focus,selection:liveInteraction?.focus?liveInteraction.selection:savedHelper.selection}:liveInteraction||savedHelper;
    if(promoteCache&&captured)captured.scrollAnchor=liveInteraction?.scrollAnchor;
    let interactionState=replaceMergedHistory&&captured?{draft:captured.draft,focus:captured.focus==='composer'?'composer':'',selection:captured.selection}:captured;
    if(readingPosition?.id&&!readingPosition.atBottom){
      interactionState={...interactionState,scrollAnchor:{messageId:readingPosition.id,offset:readingPosition.offset,atBottom:false}};
    }
    const wasReading=!!liveInteraction?.scrollAnchor&&!liveInteraction.scrollAnchor.atBottom;
    const newest=page.messages?.at(-1);
    const showNewMessages=wasReading&&($('operatorNewMessages')?.hidden===false||
      newest?.direction==='incoming'&&String(newest.id)!==String(displayedPage?.messages?.at(-1)?.id));
    if(replaceMergedHistory)helperDrafts.delete(contextKey('helper',route));
    cachedComposer?._dialogCacheDraftController?.abort();
    if(widgetResume){
      const draft=route.can_send===true&&typeof workState?.draft==='string'?workState.draft:
        route.can_send===true&&!workState?captured?.draft||'':'';
      interactionState={...interactionState,draft};
    }
    if(workState&&sameDialog(workState.route,route)&&route.can_send===true&&hasRight('dialogs')){
      const savedDraft=workState.draft;
      const draftKey=contextKey('draft',route);
      // Do not overwrite text typed in the meanwhile or revive a cleared draft.
      if(typeof savedDraft==='string'&&sessionStorage.getItem(draftKey)===null&&!captured?.draft){
        sessionStorage.setItem(draftKey,savedDraft);
        interactionState={...interactionState,draft:savedDraft};
        if(cachedComposer)cachedComposer.value=savedDraft;
      }
      const original=page.messages?.find(m=>String(m.id)===workState.quote);
      if(!interactionState?.quote&&original?.provider_message_id&&quoteChannel(original,route)===route.channel_id&&
          quoteConversation(original,route)===route.conversation_id){
        interactionState={...interactionState,quote:{quote_message_id:String(original.id),quote_channel_id:route.channel_id,
          quote_conversation_id:route.conversation_id,pending:false}};
      }
    }
    const companyToggleFocused=document.activeElement?.id==='operatorCompanyPanelOpen';
    const retainedMedia=new Map();
    if(!replaceMergedHistory&&existingShell?.dataset.dialogKey===dialogKey(route))host.querySelectorAll('[data-chat-attachment]').forEach(node=>{if(/^[a-f0-9]{64}$/.test(node.dataset.mediaVersion||''))retainedMedia.set([node.dataset.chatAttachment,node.dataset.attachmentLeadId,node.dataset.channelId,node.dataset.conversationId,node.dataset.mediaVersion,node.dataset.mediaKind].join('|'),node);});
    announceDialogOpen(route);
    const revision=openRevision,version=epoch,who=identity(member),renderSerial=++dialogRenderSerial;
    const same=()=>renderSerial===dialogRenderSerial&&version===epoch&&revision===openRevision&&currentDialog?.lead_id===route.lead_id&&currentDialog?.channel_id===route.channel_id&&currentDialog?.conversation_id===route.conversation_id&&host.querySelector('[data-operator-dialog]');
    const reasonText=dialogReason(route);
    const markup=dialogShellMarkup(page,{firstMarkup});
    if(promoteCache)promoteDialogPreview(existingShell,markup);
    else host.innerHTML=markup;
    renderDealProposal(route);
    if(promoteCache)delete cachedComposer._dialogCacheDraftController;
    if(cachedComposer&&!promoteCache){const freshComposer=$('chatText');if(freshComposer)freshComposer.replaceWith(cachedComposer);delete cachedComposer._dialogCacheDraftController;}
    const saveDisplayName=async(kind,displayName,participantJid='',source=route)=>{await api('dialogs/display-name','POST',{provider:'connect',lead_id:source.source_lead_id||route.lead_id,channel_id:source.source_channel_id||route.channel_id,conversation_id:route.conversation_id,kind,display_name:displayName,...(participantJid?{participant_jid:participantJid}:{})});const sourceViewCurrent=()=>who===identity(member)&&hasRight('dialogs')&&sameDialog(route,currentDialog)&&$('view-dialogs')?.classList.contains('active');if(!sourceViewCurrent())return false;const saved=t(kind==='participant'?'participantNameSaved':'nameSaved');if(kind==='participant')notice(saved);await refresh();if(!sourceViewCurrent())return false;if(!await openDialog({...currentDialog},true))throw Error(saved+' '+t('error'));return true;};
    configureDialogHead(route,saveDisplayName);
    if(companyToggleFocused)$('operatorCompanyPanelOpen')?.focus({preventScroll:true});
    const beginParticipantRename=button=>{const row=page.messages.find(m=>String(m.id)===button.dataset.participantMenu),participantJid=String(button.dataset.participantJid||'');if(!row||!participantJid)return;const meta=button.closest('.operator-message-meta');if(!meta||meta.querySelector('[data-participant-name-form]'))return;meta.querySelectorAll('[data-participant-context-menu]').forEach(menu=>menu.remove());button.hidden=true;const form=document.createElement('form');form.dataset.participantNameForm='true';form.className='operator-inline-name-edit';form.innerHTML=`<input maxlength="180" aria-label="${esc(t('displayName'))}"><button type="submit" class="operator-icon-button" aria-label="${esc(t('saveEdit'))}" title="${esc(t('saveEdit'))}">✓</button><button type="button" class="operator-icon-button" aria-label="${esc(t('cancelEdit'))}" title="${esc(t('cancelEdit'))}">×</button>`;const input=form.querySelector('input');input.value=row.author_name||'';form.querySelector('[type=button]').onclick=()=>{form.remove();button.hidden=false;};form.onsubmit=async event=>{event.preventDefault();const save=form.querySelector('[type=submit]');save.disabled=true;try{await saveDisplayName('participant',input.value,participantJid,row);}catch(error){if(same()){$('operatorChatError').textContent=error.message;save.disabled=false;}}};meta.append(form);input.focus();};
    const beginParticipantEmployeeLink=async button=>{const jid=String(button.dataset.participantJid||''),match=/^([0-9]{8,15})@s\.whatsapp\.net$/.exec(jid);if(!match){$('operatorChatError').textContent=t('employeeNumberUnavailable');return;}const meta=button.closest('.operator-message-meta');if(!meta||meta.querySelector('[data-employee-link-form]'))return;try{const response=await rawApi('/api/platform/members');const staff=(response.members||[]).filter(item=>item.active);if(!staff.length)throw new Error(t('employeeListUnavailable'));const form=document.createElement('form');form.dataset.employeeLinkForm='true';form.className='operator-inline-name-edit';const select=document.createElement('select'),save=document.createElement('button'),cancel=document.createElement('button'),status=document.createElement('span');select.setAttribute('aria-label',t('chooseEmployee'));select.append(new Option(t('chooseEmployee'),''));staff.forEach(item=>select.append(new Option(`${item.display_name||t('employee')} · ${item.role}`,String(item.telegram_id))));save.type='submit';save.className='operator-icon-button';save.textContent='✓';save.setAttribute('aria-label',t('saveEdit'));cancel.type='button';cancel.className='operator-icon-button';cancel.textContent='×';cancel.setAttribute('aria-label',t('cancelEdit'));status.setAttribute('role','status');form.append(select,save,cancel,status);cancel.onclick=()=>form.remove();form.onsubmit=async event=>{event.preventDefault();if(!select.value){status.textContent=t('chooseEmployee');return;}save.disabled=true;try{await rawApi('/api/platform/members',{method:'POST',body:JSON.stringify({action:'add_whatsapp_number',telegram_id:Number(select.value),phone:'+'+match[1],expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id})});status.textContent=t('employeeNumberSaved');document.dispatchEvent(new CustomEvent('tenant-members-changed'));await refresh();if(same())await openDialog(route);}catch(error){status.textContent=error.message;save.disabled=false;}};meta.append(form);select.focus();}catch(error){$('operatorChatError').textContent=error.message;}};
    const canManageEmployeeIdentities=()=>member?.role==='owner'||member?.role==='admin'||(member?.permissions||[]).includes('employees.manage');
    const openParticipantMenu=button=>{host.querySelectorAll('[data-participant-context-menu]').forEach(menu=>menu.remove());const menu=document.createElement('div'),rename=document.createElement('button');menu.className='operator-participant-menu';menu.dataset.participantContextMenu='true';menu.setAttribute('role','menu');rename.type='button';rename.dataset.participantRename='true';rename.textContent=t('editParticipantName');menu.append(rename);if(canManageEmployeeIdentities()){const link=document.createElement('button');link.type='button';link.dataset.participantEmployeeLink='true';link.dataset.participantJid=button.dataset.participantJid||'';link.textContent=t('markAsEmployee');menu.append(link);}button.closest('.operator-message-meta')?.append(menu);rename.focus();};
    host.onclick=event=>{const back=event.target.closest('[data-operator-back]');if(back&&host.contains(back)){closeDialog();return;}const link=event.target.closest('[data-participant-employee-link]');if(link&&host.contains(link)){beginParticipantEmployeeLink(link);return;}const rename=event.target.closest('[data-participant-rename]');if(rename&&host.contains(rename)){const name=rename.closest('.operator-message-meta')?.querySelector('[data-participant-menu]');if(name)beginParticipantRename(name);return;}const button=event.target.closest('[data-participant-menu]');if(button&&host.contains(button)){openParticipantMenu(button);return;}host.querySelectorAll('[data-participant-context-menu]').forEach(menu=>menu.remove());};
    host.onkeydown=event=>{const button=event.target.closest?.('[data-participant-menu]');if(button&&(event.key==='Enter'||event.key===' ')){event.preventDefault();openParticipantMenu(button);}};
    const actions=new Set(route.lifecycle_enabled?(route.can_resume_dialog_ai===true?['resume']:[]):route.available_actions||[]),primaryHost=$('operatorPrimaryAction'),moreHost=$('operatorMenuExtra');
    const actionButton=(label,action,primary=false)=>{const button=document.createElement('button');button.type='button';button.className=primary?'primary':'outline';button.textContent=t(label);button.dataset.operatorAction=action;button.disabled=!route.controls_allowed;button.onclick=async()=>{button.disabled=true;try{await changeState(route,action);if(same())await openDialog(route);}catch(error){if(same())$('operatorChatError').textContent=error.message;}finally{if(button.isConnected)button.disabled=!route.controls_allowed;}};return button;};
    const resumeUiAllowed=!!resumeActionScope(route);
    const resumeLabel=route.agent_mode==='review'?'resumeReview':route.agent_status==='restricted'||route.lifecycle_enabled?'resumeDialogAi':'resumeAutomatic';
    let primaryAction='';if(actions.has('pause')){primaryAction='pause';primaryHost.append(actionButton('switchToManual','pause',true));}else if(resumeUiAllowed&&!route.lifecycle_enabled){primaryAction='resume';primaryHost.append(actionButton(resumeLabel,'resume',true));}
    if(route.provider==='connect'&&!route.archive_read_only){const configure=document.createElement('button');configure.type='button';configure.className='outline';configure.textContent=t('groupSettingsTitle');configure.dataset.operatorGroupSettings='true';configure.onclick=()=>openGroupSettings(route);primaryHost.append(configure);}
    const menu=$('operatorMoreActions'),menuList=moreHost;
    const appendMenu=button=>{button.setAttribute('role','menuitem');menuList.append(button);};
    if(['connect','kommo','operator_widget'].includes(route.provider)&&!embeddedConversation&&!route.case_attachment&&!route.colleague_read_only)
      window.tenantDialogAIJournal?.mount({view:{},secondary:menu.parentElement,member,isCurrent:same,
        menuHost:menuList,getRoute:()=>route,getRevision:()=>route.widget_revision});

    if(['connect','operator_widget'].includes(route.provider)&&route.can_send&&!isDialogGroup(route)&&!embeddedConversation&&window.tenantAITools){
      const follow=document.createElement('button');
      follow.type='button';
      follow.textContent=window.tenantAITools.followLabel();
      follow.onclick=()=>{
        if(!same())return;
        menu.open=false;
        window.tenantAITools.showFollowUps($('operatorAIReplyStatus'),route,api,same);
      };
      appendMenu(follow);
    }
    if(route.test_recording_import_allowed){
      const upload=document.createElement('button');upload.type='button';upload.textContent='Добавить тестовую запись звонка';
      upload.onclick=()=>{const file=document.createElement('input');file.type='file';file.accept='.beincall.zip,application/zip';
        file.onchange=async()=>{if(!same()||!file.files?.[0])return;const selected=file.files[0];if(selected.size>7696400){$('operatorChatError').textContent='Запись слишком большая';return;}upload.disabled=true;
          const query=new URLSearchParams({channel_id:String(route.channel_id),conversation_id:String(route.conversation_id),lead_id:String(route.lead_id),expected_tenant_id:String(member.tenant_id),expected_user_id:String(member.telegram_id)});
          try{const response=await fetch('/api/platform/test-call-recordings?'+query,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/zip'},body:selected});const result=await response.json();if(!response.ok)throw new Error(result.error||'Не удалось сохранить запись');if(same())await openDialog(route,true);}
          catch(error){if(same())$('operatorChatError').textContent=error.message;}finally{if(upload.isConnected)upload.disabled=false;}
        };file.click();};appendMenu(upload);
    }
    if(actions.has('pause')&&primaryAction!=='pause')appendMenu(actionButton('switchToManual','pause'));
    if(actions.has('handoff')&&primaryAction!=='handoff')appendMenu(actionButton('takeover','handoff'));
    if(route.provider==='connect'&&route.lifecycle_enabled){
      // The history projection can change this one action during typing.
      // patchDialogPage refreshes the mounted route used by these handlers.
      moreHost._syncDialogResume=()=>{
        const previous=moreHost.querySelector('[data-operator-action="resume"]');
        if(resumeActionScope(route)){
          if(!previous)appendMenu(actionButton(resumeLabel,'resume'));
          else previous.disabled=!route.controls_allowed;
        }else previous?.remove();
        const explanation=$('operatorActionReason');
        if(explanation){
          explanation.textContent=compactExplanation(route,dialogReason(route));
          if(!explanation.textContent)explanation.hidden=true;
        }
      };
      moreHost._syncDialogResume();
    }else if(resumeUiAllowed&&primaryAction!=='resume')appendMenu(actionButton(resumeLabel,'resume'));
    const websiteChat=route.provider==='operator_widget';
    if(hasDialogSourceTabs(route)){
      const canComment=()=>identity(member)===who&&sameDialog(route,currentDialog)&&currentDialog.can_add_internal_comment===true&&
        !currentDialog.owner_overview_read_only&&!currentDialog.search_overview_read_only&&!currentDialog.colleague_read_only;
      window.tenantDialogSourceTabs?.({
        source:websiteChat?'widget':'whatsapp',key:contextKey('source',route),panel:host.querySelector('.operator-composer'),
        lifecycleActions:websiteChat?$('operatorActiveLifecycleActions'):null,
        canComment:canComment(),save:async attempt=>{
          if(!canComment())throw new Error(t('readOnly'));
          const {comment}=await api('dialogs/internal-comments','POST',{provider:route.provider,lead_id:route.lead_id,
            channel_id:route.channel_id||'',conversation_id:route.conversation_id||'',...attempt});
          if(canComment()&&currentPage)showInternalComment(comment);
        }
      });
    }
    if(route.lifecycle_enabled)renderLifecycleActions(route,primaryHost);
    if(route.provider==='connect'&&canCreateSupport()&&canOpenManualCase(route)){if(!embeddedConversation?.supportCase){const create=document.createElement('button');create.type='button';create.className='outline operator-create-ticket-compact';create.setAttribute('aria-label',t('createTicket'));create.title=t('createTicket');const plus=document.createElement('span');plus.textContent='+';plus.setAttribute('aria-hidden','true');const caption=document.createElement('span');caption.textContent=({ru:'Обращение',az:'sorğu',en:'Ticket'}[i18n.language]||t('createTicketCompact'));create.append(plus,caption);create.onclick=()=>openManualCaseCreate(route,create,same);create.dataset.operatorCreateTicket='true';$('operatorCreateTicketHost')?.append(create);}if(!route.lifecycle_enabled){const complete=document.createElement('button');complete.type='button';complete.className='outline';complete.textContent=completionText('complete');complete.dataset.operatorComplete='true';complete.onclick=()=>openCompletion(route);primaryHost.append(complete);}}
    if(!route.archive_read_only){const diagnostics=document.createElement('button');diagnostics.type='button';diagnostics.textContent=t('diagnostics');diagnostics.dataset.operatorDiagnostics='true';diagnostics.onclick=()=>{menu.open=false;openDialogDiagnostics(route);};appendMenu(diagnostics);}
    if(route.can_remove_dialog===true&&!embeddedConversation&&!route.case_attachment&&!route.owner_overview_read_only&&!route.search_overview_read_only&&!route.colleague_read_only)
      appendMenu(removalButton(route,menu,same));
    const trainingButton=$('operatorTraining'),caseAllowed=hasRight('dialogs')&&hasRight('support');trainingButton.hidden=!!route.lifecycle_enabled;trainingButton.disabled=!!route.lifecycle_enabled||route.provider!=='connect'||!route.agent_id||!caseAllowed;trainingButton.title=route.agent_status==='restricted'?assignmentLabel({...route,assignment_display:null}):!route.agent_id?trainingText('noAgent'):trainingButton.disabled?trainingText('noAccess'):trainingText('button');trainingButton.onclick=()=>openTraining(route,same);
    if(!route.lifecycle_enabled&&route.provider==='connect'){
      const menuTraining=document.createElement('button');menuTraining.type='button';menuTraining.id='operatorTrainingMenuAction';menuTraining.className='outline';menuTraining.textContent=trainingText('button');menuTraining.title=trainingButton.title;menuTraining.disabled=trainingButton.disabled;menuTraining.onclick=()=>{if(!same())return;menu.open=false;openTraining(route,same);};appendMenu(menuTraining);
    }
    const sendDraftKey=contextKey('draft',route),sendAllowed=route.can_send&&hasRight('dialogs');$('sendChat').disabled=!sendAllowed;$('chatText').disabled=!sendAllowed;
    let copilotMode=interactionState?.copilotMode||'chat',copilotBusy=false,copilotAnswer='',editingCopilotTemplateId=interactionState?.templateId||'';
    const copilotPanel=$('operatorCopilot'),copilotStatus=$('operatorCopilotStatus'),copilotResult=$('operatorCopilotResult'),copilotAsk=$('operatorCopilotAsk'),copilotInsert=$('operatorCopilotInsert');
    const dialogAiAssigned=route.provider==='connect'&&!!route.agent_id;
    const dialogAiAllowed=dialogAiAssigned&&route.can_use_copilot!==false;
    const dialogAiBlockReason=route.agent_status==='restricted'?assignmentLabel({...route,assignment_display:null}):!dialogAiAssigned?trainingText('noAgent'):({ru:'Нет права на использование AI-помощника',az:'AI köməkçidən istifadə icazəsi yoxdur',en:'You do not have permission to use the AI assistant'}[i18n.language]||'You do not have permission to use the AI assistant');
    for(const node of [$('operatorAIReply'),$('operatorCopilotToggle'),$('operatorCopilotVoiceToggle'),copilotAsk,...host.querySelectorAll('[data-copilot-mode]')]){node.disabled=!dialogAiAllowed;if(!dialogAiAllowed)node.title=dialogAiBlockReason;}
    if(!dialogAiAllowed)$('operatorAIReplyStatus').textContent=dialogAiAssigned?dialogAiBlockReason:'';
    const templateSection=$('operatorCopilotTemplates'),templateList=$('operatorCopilotTemplateList'),templateForm=$('operatorCopilotTemplateForm'),templateName=$('operatorCopilotTemplateName'),templateQuestion=$('operatorCopilotTemplateQuestion'),templateStatus=$('operatorCopilotTemplateStatus');
    const templateStorageKey=()=>`tenant.operator.copilot-question-templates.${identity(member)}`;
    const readCopilotTemplates=()=>{try{const items=JSON.parse(localStorage.getItem(templateStorageKey())||'[]');return Array.isArray(items)?items.filter(item=>item&&typeof item.id==='string'&&typeof item.name==='string'&&typeof item.prompt==='string').slice(0,20):[];}catch{return[];}};
    const writeCopilotTemplates=items=>{try{localStorage.setItem(templateStorageKey(),JSON.stringify(items));return true;}catch{templateStatus.textContent=copilotTemplateText('saveFailed');return false;}};
    function renderCopilotTemplates(){templateSection.hidden=copilotMode!=='instruction';templateList.replaceChildren();const items=readCopilotTemplates();if(!items.length){const empty=document.createElement('span');empty.className='sub';empty.textContent=copilotTemplateText('empty');templateList.append(empty);}for(const item of items){const row=document.createElement('div');row.className='operator-copilot-template-row';const use=document.createElement('button');use.type='button';use.className='outline';use.textContent=item.name;use.dataset.templateUse=item.id;use.title=item.prompt;use.onclick=()=>{if(!same())return;$('operatorCopilotPrompt').value=item.prompt;$('operatorCopilotPrompt').dispatchEvent(new Event('input',{bubbles:true}));templateStatus.textContent='';$('operatorCopilotPrompt').focus();};const edit=document.createElement('button');edit.type='button';edit.className='outline';edit.textContent=copilotTemplateText('edit');edit.dataset.templateEdit=item.id;edit.onclick=()=>{editingCopilotTemplateId=item.id;templateName.value=item.name;templateQuestion.value=item.prompt;templateStatus.textContent='';templateForm.dataset.editingId=editingCopilotTemplateId;templateForm.hidden=false;templateSection.open=true;templateName.focus();};const remove=document.createElement('button');remove.type='button';remove.className='outline';remove.textContent=copilotTemplateText('delete');remove.dataset.templateDelete=item.id;remove.onclick=()=>{if(!same()||!window.confirm(copilotTemplateText('deleteConfirm')))return;if(writeCopilotTemplates(readCopilotTemplates().filter(row=>row.id!==item.id)))renderCopilotTemplates();};row.append(use,edit,remove);templateList.append(row);}}
    $('operatorCopilotTemplateCreate').onclick=()=>{editingCopilotTemplateId='';templateForm.reset();templateStatus.textContent='';templateForm.dataset.editingId=editingCopilotTemplateId;templateForm.hidden=false;templateSection.open=true;templateName.focus();};$('operatorCopilotTemplateCancel').onclick=()=>{templateForm.hidden=true;editingCopilotTemplateId='';templateForm.reset();};templateForm.onsubmit=event=>{event.preventDefault();if(!same())return;const name=templateName.value.trim().slice(0,80),prompt=templateQuestion.value.trim().slice(0,1600);if(!name||!prompt)return;const items=readCopilotTemplates();if(!editingCopilotTemplateId&&items.length>=20){templateStatus.textContent=copilotTemplateText('limit');return;}const id=editingCopilotTemplateId||crypto.randomUUID?.()||`template-${Date.now()}-${Math.random()}`;const next=editingCopilotTemplateId?items.map(item=>item.id===editingCopilotTemplateId?{...item,name,prompt}:item):[...items,{id,name,prompt}];if(writeCopilotTemplates(next)){templateForm.hidden=true;templateForm.reset();editingCopilotTemplateId='';templateStatus.textContent='';renderCopilotTemplates();}};
    renderCopilotTemplates();
    const copilotBackdrop=$('operatorCopilotBackdrop'),copilotBody=$('operatorDialogBody'),copilotToggle=$('operatorCopilotToggle');
    const insertCopilotAnswer=()=>{if(!same()||!sendAllowed)return;const signature=copilotInsert.dataset.contextSignature,currentSignature=copilotContextSignature(currentPage?.dialog||currentDialog);if(!signature||signature!==currentSignature){copilotStatus.textContent=copilotTemplateText('staleResult');return;}const answer=copilotResult.textContent;if(!answer.trim())return;const composer=$('chatText');if(composer.value.trim()&&!window.confirm(copilotText('replace')))return;composer.value=answer;composer.dispatchEvent(new Event('input',{bubbles:true}));composer.focus();copilotStatus.textContent=copilotTemplateText('inserted');};copilotInsert.onclick=insertCopilotAnswer;
    const closeCopilot=()=>closeCopilotPanel();
    let voiceSection=null;
    const openCopilot=()=>{copilotPanel.hidden=false;const mobile=!!window.matchMedia?.('(max-width: 900px)').matches;copilotBackdrop.hidden=!mobile;copilotBody.dataset.copilotOpen=String(mobile);copilotPanel.setAttribute('aria-modal',String(mobile));if(mobile&&$('view-dialogs')?.classList.contains('active')){if(!history.state?.operatorDialog)rememberDialogHistory(route);if(history.state?.operatorHelper!==contextKey('helper',route))history.pushState({...history.state,operatorHelper:contextKey('helper',route)},'');}copilotToggle.setAttribute('aria-expanded','true');syncMobileViewport();void voiceSection?.activateVoice?.();const helperType=$('dialogHelperType');if(helperType){copilotPanel.scrollTop=0;helperType.focus({preventScroll:true});}else $('operatorCopilotPrompt').focus();};
    copilotToggle.setAttribute('aria-expanded','false');copilotToggle.onclick=()=>copilotPanel.hidden?openCopilot():closeCopilot();$('operatorCopilotClose').onclick=closeCopilot;
    host.querySelectorAll('[data-copilot-mode]').forEach(button=>button.onclick=()=>{copilotMode=button.dataset.copilotMode;host.querySelectorAll('[data-copilot-mode]').forEach(item=>item.setAttribute('aria-pressed',String(item===button)));renderCopilotTemplates();if(copilotMode==='solution')submitCopilot(copilotMode);else $('operatorCopilotPrompt').focus();});
    async function submitCopilot(mode=copilotMode){
      if(copilotBusy||!same())return;
      if(!dialogAiAllowed){$('operatorAIReplyStatus').textContent=dialogAiBlockReason;return;}
      const prompt=$('operatorCopilotPrompt').value.trim();if(['chat','instruction'].includes(mode)&&!prompt){copilotStatus.textContent=copilotText('prompt');$('operatorCopilotPrompt').focus();return;}
      const contextBox=$('operatorAIContextUsage');let hasIncomingMedia=false;if(mode==='reply'){contextBox.hidden=true;contextBox.replaceChildren();hasIncomingMedia=(currentPage?.messages||[]).some(message=>message.direction==='incoming'&&['image','document'].includes(String(message.message_type||'').toLowerCase()));if(hasIncomingMedia&&!window.confirm(copilotText('mediaConsent')))return;}copilotBusy=true;host.querySelector('[data-operator-dialog]')?.setAttribute('data-copilot-busy','true');copilotAsk.disabled=true;$('operatorAIReply').disabled=true;if(mode==='reply'){$('chatText').disabled=true;$('operatorAIReplyStatus').textContent=copilotText('working');}else copilotStatus.textContent=copilotText('working');copilotResult.hidden=true;copilotInsert.hidden=true;
      if(mode==='reply'&&$('chatText').value.trim()&&!window.confirm(t('replaceDraftConfirm'))){copilotBusy=false;host.querySelector('[data-operator-dialog]')?.removeAttribute('data-copilot-busy');copilotAsk.disabled=false;$('operatorAIReply').disabled=false;return;}const requestContextSignature=copilotContextSignature(currentPage?.dialog||currentDialog);let requestHandle=null;
      let audioRefreshSources=null;
      try{const latestIncoming=[...(currentPage?.messages||[])].reverse().find(message=>message.direction==='incoming'&&!['employee','operator','ai'].includes(message.author_type));
        const logical={mode,prompt:mode==='reply'?'':String(prompt).trim(),include_media:mode==='reply'&&hasIncomingMedia===true,assigned_context:requestContextSignature,latest_incoming_id:latestIncoming?.id||latestIncoming?.external_id||''};
        requestHandle=await copilotRequestIdentity(route,logical,same);if(!same())return;
        const result=await api('dialogs/copilot','POST',{provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id,mode,prompt:logical.prompt,request_id:requestHandle.id,...(mode==='reply'?{include_media:logical.include_media}:{})});
        finishCopilotRequest(requestHandle);if(!same())return;copilotAnswer=String(result.text||'');if(mode==='reply'){if(copilotAnswer.trim()){$('chatText').value=copilotAnswer;$('chatText').dispatchEvent(new Event('input',{bubbles:true}));$('chatText').focus();$('operatorAIReplyStatus').textContent=t('aiReplyReady');showCopilotContext(result.context_usage||{});const sources=new Set((result.context_usage?.evidence||[]).filter(item=>['audio','voice','voice_message','ptt','image','video','document'].includes(String(item.kind||'').toLowerCase())).map(item=>String(item.source_id)));audioRefreshSources=sources;}else $('operatorAIReplyStatus').textContent=t('aiReplyError');}else{copilotResult.textContent=copilotAnswer;copilotResult.hidden=false;copilotInsert.dataset.contextSignature=requestContextSignature;copilotInsert.hidden=!copilotAnswer.trim()||!sendAllowed;const sourceTitles=(result.knowledge_sources||[]).map(source=>source.title).filter(Boolean);copilotStatus.replaceChildren();copilotStatus.removeAttribute('aria-label');if(sourceTitles.length){const sourceIcon=document.createElement('span');sourceIcon.textContent='▤';sourceIcon.setAttribute('aria-hidden','true');sourceIcon.title=copilotText('knowledge');copilotStatus.setAttribute('aria-label',copilotText('knowledge')+': '+sourceTitles.join(', '));copilotStatus.append(sourceIcon,document.createTextNode(' '+sourceTitles.join(', ')));}}
        if(result.history_status==='cleared'){const target=mode==='reply'?$('operatorAIReplyStatus'):copilotStatus;const message=({ru:'Контекст очищен во время ответа, поэтому ответ не сохранён в истории AI.',az:'Cavab hazırlanarkən kontekst təmizləndi, buna görə cavab AI tarixçəsində saxlanmadı.',en:'The context was cleared during this response, so it was not saved in AI history.'}[i18n.language]||'The context was cleared during this response, so it was not saved in AI history.');target.textContent=[target.textContent,message].filter(Boolean).join(' ');}
      }catch(error){if(error.keepRequest===false)finishCopilotRequest(requestHandle);if(same()){if(mode==='reply')$('operatorAIReplyStatus').textContent=error.message||t('aiReplyError');else copilotStatus.textContent=error.message||copilotText('failed');$('operatorAIContextUsage')?.replaceChildren();if($('operatorAIContextUsage'))$('operatorAIContextUsage').hidden=true;}}
      finally{copilotBusy=false;if(same()){host.querySelector('[data-operator-dialog]')?.removeAttribute('data-copilot-busy');if(copilotAsk.isConnected)copilotAsk.disabled=!dialogAiAllowed;if($('operatorAIReply')?.isConnected)$('operatorAIReply').disabled=!dialogAiAllowed;if($('chatText')?.isConnected)$('chatText').disabled=!sendAllowed;const deferred=copilotDeferredPage;copilotDeferredPage=null;if(deferred&&currentPage===deferred&&sameDialog(deferred.dialog,route)){renderDialog(deferred);const markDisplayed=()=>{if(version===epoch&&revision===openRevision&&currentPage===displayedPage&&sameDialog(deferred.dialog,currentDialog))void markDialogReadIfVisible(currentPage);};if(window.matchMedia?.('(max-width: 900px)').matches)afterLayout(markDisplayed);else markDisplayed();}if(audioRefreshSources?.size)void refreshAudioEvidence(route,audioRefreshSources);}}
    }
    const voiceRoute={provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id};
    const voiceQuery=new URLSearchParams({...voiceRoute,expected_tenant_id:String(member?.tenant_id||''),expected_user_id:String(member?.telegram_id||'')});
    voiceSection=window.mountTenantCopilotVoice?.(host,{
      language:i18n.language,socketPath:endpoint+'dialogs/copilot-voice/ws?'+voiceQuery,
      preflight:()=>dialogAiAllowed&&(route.provider||'connect')==='connect'?api('dialogs/copilot-voice/preflight','POST',voiceRoute):Promise.resolve({available:false}),
      onState:state=>{const button=$('operatorCopilotVoiceToggle');if(button)button.dataset.voiceState=state;},
      isCurrent:()=>!!same()&&identity(member)===who,
      onIdle:()=>{const deferred=copilotDeferredPage;if(deferred&&version===epoch&&identity(member)===who&&currentPage===deferred&&sameDialog(deferred.dialog,route)&&sameDialog(currentDialog,route)){copilotDeferredPage=null;renderDialog(deferred);}},
    });
    copilotAsk.onclick=()=>submitCopilot(copilotMode==='instruction'?'instruction':'chat');
    const externalDraft=websiteChat||route.provider==='kommo';
    if(sendAllowed)scheduleExistingDraftReview(page);
    if(externalDraft&&sendAllowed){
      $('operatorAIReply').disabled=false;$('operatorAIReply').title=t('aiReply');
      $('operatorAIReply').onclick=()=>existingDraftReview(route,page,same,{manual:true});
    }else $('operatorAIReply').onclick=()=>{if(copilotBusy)return;submitCopilot('reply');};
    $('operatorCopilotVoiceToggle').onclick=()=>{if(copilotBusy||!dialogAiAllowed)return;void voiceSection?.startVoice?.();};
    $('operatorCopilotClear').onclick=async()=>{if(copilotBusy)return;const button=$('operatorCopilotClear');button.disabled=true;try{await api('dialogs/copilot','POST',{provider:'connect',lead_id:route.lead_id,channel_id:route.channel_id,conversation_id:route.conversation_id,mode:'clear'});if(!same())return;copilotAnswer='';copilotResult.hidden=true;copilotInsert.hidden=true;copilotInsert.dataset.contextSignature='';copilotStatus.textContent=copilotText('cleared');}catch(error){if(same())copilotStatus.textContent=error.message;}finally{if(button.isConnected)button.disabled=false;}};
    let draftQuote=null,pendingReply=null;const replyBox=$('operatorReplyQuote');
    function hidePendingQuote(){
      pendingReply?.dismiss?.();
      pendingReply=null;
    }
    function drawReplyQuote(){
      queueMobileWorkSave();
      const pending=!draftQuote&&Boolean(pendingReply?.data.quote_message_id);
      const target=draftQuote||(pending?pendingReply.data:null);
      replyBox.replaceChildren();
      replyBox.hidden=!target;
      if(!target){
        delete replyBox.dataset.quoteMessageId;
        delete replyBox.dataset.quoteChannelId;
        delete replyBox.dataset.quoteConversationId;
        delete replyBox.dataset.replyPending;
        return;
      }
      replyBox.dataset.quoteMessageId=target.quote_message_id;
      replyBox.dataset.quoteChannelId=target.quote_channel_id;
      replyBox.dataset.quoteConversationId=target.quote_conversation_id;
      replyBox.dataset.replyPending=String(pending);
      const source=page.messages.find(row=>String(row.id)===target.quote_message_id);
      const label=document.createElement('span');
      label.textContent=pending?replyText('pending'):source?messageAuthor(source)+': '+String(quotedMessagePreview(source)||t('attachment')).slice(0,160):replyText('preview');
      label.title=label.textContent;
      const cancel=document.createElement('button');
      const caption=replyText('remove');
      cancel.type='button';cancel.className='operator-cancel-reply';cancel.textContent='×';
      cancel.title=caption;cancel.setAttribute('aria-label',caption);
      cancel.onclick=()=>{
        if(pending)hidePendingQuote();
        else draftQuote=null;
        drawReplyQuote();
        $('chatText').focus();
      };
      replyBox.append(label,cancel);
    }
    function selectReplyMessage(messageId,{focus=true}={}){
      if(!same()||!sendAllowed)return false;
      const message=page.messages.find(row=>String(row.id)===String(messageId));
      if(!message)return false;
      if(!message.provider_message_id||String(message.source_channel_id||route.channel_id)!==String(route.channel_id)
        ||String(message.source_conversation_id||route.conversation_id)!==String(route.conversation_id)){
        $('operatorChatError').textContent=replyText('unavailable');
        return false;
      }
      $('operatorChatError').textContent='';
      hidePendingQuote();
      draftQuote={quote_message_id:String(message.id),quote_channel_id:route.channel_id,quote_conversation_id:route.conversation_id};
      drawReplyQuote();
      if(focus)$('chatText').focus();
      return true;
    }
    const chatRowsHost=$('chatRows'),swipeBlocked='button,a,input,select,textarea,audio,video,img,summary,[contenteditable=true],[data-quote-jump],[data-media-open],[data-media-download],[data-participant-menu],.operator-message-meta,.operator-media-preview,details[data-audio-transcript]';let replySwipe=null,replySwipeFeedbackTimer=null,replyLongPress=null,replyContextMenu=null;
    const audioScopeCurrent=()=>same()&&currentPage===page&&chatRowsHost.isConnected&&$('chatRows')===chatRowsHost;
    const audioMenuCopy=key=>t(key),audioResultSourceMatches=(result,message)=>result?.source&&String(result.source.channel_id)===String(route.channel_id)&&String(result.source.conversation_id)===String(route.conversation_id)&&String(result.source.message_id)===String(message.external_id)&&String(result.source.message_row_id)===String(message.id)&&(!result.message||(String(result.message.id)===String(message.id)&&String(result.message.external_id)===String(message.external_id))),audioRequestStorageKey=message=>`tenant.operator.audio-transcription-request.${identity(member)}.${route.channel_id}.${encodeURIComponent(route.conversation_id)}.${encodeURIComponent(message.id)}`;
    function rememberedAudioRequestKey(menu,message){if(menu?._audioIdempotencyKey)return menu._audioIdempotencyKey;try{const key=sessionStorage.getItem(audioRequestStorageKey(message));if(/^[0-9a-f-]{36}$/i.test(key||'')){menu._audioIdempotencyKey=key;return key;}if(key)sessionStorage.removeItem(audioRequestStorageKey(message));}catch{}return '';}
    function saveAudioRequestKey(menu,message,key){menu._audioIdempotencyKey=key;try{sessionStorage.setItem(audioRequestStorageKey(message),key);}catch{}}
    function clearAudioRequestKey(menu,message){delete menu._audioIdempotencyKey;try{sessionStorage.removeItem(audioRequestStorageKey(message));}catch{}}
    function audioMenuStatus(menu,key){const status=menu.querySelector('[data-audio-transcription-status]');if(status)status.textContent=audioMenuCopy(key);menu.querySelector('[data-audio-transcription-actions]')?.replaceChildren();}
    function renderAudioTranscriptionResult(menu,message,result,requestKey=''){
      const status=menu.querySelector('[data-audio-transcription-status]'),actions=menu.querySelector('[data-audio-transcription-actions]');if(!status||!actions)return;actions.replaceChildren();menu._audioResult=result;
      const state=result?.state,latest=result?.latest_success,history=Array.isArray(result?.history)?result.history:[];
      const requested=result?.requested_attempt,requestedState=String(requested?.state||'').toLowerCase(),requestedUnresolved=!!requestKey&&(!requested?state!=='ready':['reserved','sending','pending','unknown'].includes(requestedState));
      if(requestKey&&requested&&(requestedState==='completed'||requestedState==='failed_safe'))clearAudioRequestKey(menu,message);
      else if(requestKey&&!requested&&state==='ready')clearAudioRequestKey(menu,message);
      status.textContent=requestedUnresolved?(requestedState==='unknown'||state==='unknown'?audioMenuCopy('audioTranscriptionUnknown'):audioMenuCopy('audioTranscriptionPending')):state==='pending'?audioMenuCopy('audioTranscriptionPending'):state==='unknown'?audioMenuCopy('audioTranscriptionUnknown'):state==='blocked'?audioMenuCopy('audioTranscriptionBlocked'):'';
      const currentText=latest&&typeof latest.text==='string'?latest.text:'';
      if(currentText){const details=document.createElement('details'),summary=document.createElement('summary'),text=document.createElement('p');details.className='operator-audio-transcription-history';summary.textContent=latest.source_current===false?audioMenuCopy('audioTranscriptionPrevious'):audioMenuCopy('audioTranscriptionCurrent');text.textContent=currentText;details.append(summary,text);actions.append(details);}
      const prior=history.filter(entry=>entry&&entry.state==='completed'&&typeof entry.text==='string'&&entry.text&&String(entry.attempt_id||'')!==String(latest?.attempt_id||''));
      if(prior.length){const details=document.createElement('details'),summary=document.createElement('summary');details.className='operator-audio-transcription-history';summary.textContent=audioMenuCopy('audioTranscriptionHistory');for(const entry of prior){const item=document.createElement('p');item.textContent=[entry.created_at?i18n.date(entry.created_at):'',entry.text].filter(Boolean).join('\n');details.append(item);}details.prepend(summary);actions.append(details);}
      const allowed=Array.isArray(result?.allowed_actions)?result.allowed_actions:[],action=!requestedUnresolved&&state==='ready'&&allowed.includes('transcribe')?'transcribe':!requestedUnresolved&&state==='completed'&&allowed.includes('retranscribe')?'retranscribe':'';
      if(action){const button=document.createElement('button');button.type='button';button.className='outline';button.dataset.audioTranscriptionAction=action;button.textContent=audioMenuCopy(action==='retranscribe'?'retranscribeAudio':'transcribeAudio');actions.append(button);}
      else if(!status.textContent)status.textContent=audioMenuCopy('audioTranscriptionNoAction');
    }
    function applyAudioTranscriptionResult(message,result){
      const article=[...chatRowsHost.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(message.id));if(!article||!audioResultSourceMatches(result,message)||!audioScopeCurrent())return;const scrollTop=chatRowsHost.scrollTop;
      const dto=result.message&&typeof result.message==='object'?result.message:{},success=result.latest_success,text=success?.source_current===true&&typeof success.text==='string'?success.text:(dto.has_transcription&&typeof (dto.audio_transcript||dto.body)==='string'?(dto.audio_transcript||dto.body):'');
      for(const key of audioEvidenceFields)if(Object.prototype.hasOwnProperty.call(dto,key))message[key]=dto[key];
      if(text){message.has_transcription=true;message.audio_transcript=text;message.analysis_state='completed';}
      const analysis=article.querySelector('.operator-media-analysis');if(analysis)analysis.textContent=mediaAnalysisLabel(message);
      const prior=article.querySelector('[data-audio-transcript]');if(text){const details=document.createElement('details'),summary=document.createElement('summary'),body=document.createElement('div');details.dataset.audioTranscript='';summary.textContent=t('showTranscript');body.dataset.userContent='';body.textContent=text;details.append(summary,body);if(prior){details.open=prior.open;prior.replaceWith(details);}else article.insertBefore(details,article.querySelector('footer'));}else prior?.remove();
      const footer=article.querySelector('[data-message-footer-actions]');if(footer)footer.innerHTML=deliveryMarkup(message)+copyControlMarkup(message);
      chatRowsHost.scrollTop=scrollTop;rememberDialogPage(route,page);
    }
    async function loadAudioTranscriptionMenu(menu,force=false){
      if(!menu?.isConnected||!audioScopeCurrent())return;if(menu.dataset.posting==='true'||menu.dataset.loading==='true'||(menu.dataset.loaded==='true'&&!force))return;
      const message=page.messages.find(item=>String(item.id)===menu.dataset.messageRowId&&String(item.external_id)===menu.dataset.messageId);if(!message||message.source!=='connect'||!['audio','voice','voice_message','ptt'].includes(String(message.message_type||'').toLowerCase())){audioMenuStatus(menu,'audioTranscriptionUnavailable');menu.dataset.loaded='true';return;}
      if(!route.agent_id){audioMenuStatus(menu,'audioTranscriptionNoAgent');const button=document.createElement('button');button.type='button';button.disabled=true;button.textContent=audioMenuCopy('transcribeAudio');menu.querySelector('[data-audio-transcription-actions]')?.append(button);menu.dataset.loaded='true';return;}
      menu.dataset.loading='true';menu.dataset.loaded='false';audioMenuStatus(menu,'audioTranscriptionChecking');const query=new URLSearchParams({channel_id:String(route.channel_id),conversation_id:String(route.conversation_id),message_id:String(message.external_id),message_row_id:String(message.id)}),owner=who,rev=revision,openEpoch=version;
      const requestKey=rememberedAudioRequestKey(menu,message);if(requestKey)query.set('idempotency_key',requestKey);
      try{const response=await rawApi('/api/platform/ai/dialogs/audio-transcription?'+query);const result=response.result;if(owner!==identity(member)||openEpoch!==epoch||rev!==openRevision||!audioScopeCurrent()||!menu.isConnected)return;if(!audioResultSourceMatches(result,message)){audioMenuStatus(menu,'audioTranscriptionError');return;}menu.dataset.loaded='true';renderAudioTranscriptionResult(menu,message,result,requestKey);if(result.latest_success?.source_current===true)applyAudioTranscriptionResult(message,result);}
      catch(error){if(owner!==identity(member)||openEpoch!==epoch||rev!==openRevision||!audioScopeCurrent()||!menu.isConnected)return;menu.dataset.loaded='true';if(error.status===404)audioMenuStatus(menu,'audioTranscriptionUnavailable');else audioMenuStatus(menu,'audioTranscriptionError');}
      finally{delete menu.dataset.loading;if(!audioScopeCurrent())menu._audioReconcile?.();}
    }
    async function runAudioTranscription(menu,message,action){
      if(!audioScopeCurrent()||!menu.isConnected||menu.dataset.posting==='true'||!route.agent_id)return;
      const result=menu._audioResult;if(!audioResultSourceMatches(result,message)||!Array.isArray(result.allowed_actions)||!result.allowed_actions.includes(action)||!result.cost_token||!result.source?.source_version)return;
      const price=Number(result.price?.reserve_microusd),seconds=Number(result.price?.max_duration_seconds);if(!Number.isSafeInteger(price)||price<0||!Number.isFinite(seconds)||seconds<=0)return;
      const locale=i18n.language==='ru'?'ru-RU':i18n.language==='az'?'az-AZ':'en-GB',cost=new Intl.NumberFormat(locale,{style:'currency',currency:result.price.currency||'USD',minimumFractionDigits:2,maximumFractionDigits:6}).format(price/1e6),wholeMinutes=Math.floor(seconds/60),remainingSeconds=seconds-wholeMinutes*60,number=new Intl.NumberFormat(locale,{maximumFractionDigits:3}),durationText=wholeMinutes?(remainingSeconds?`${wholeMinutes} ${audioMenuCopy('audioMinuteUnit')} ${number.format(remainingSeconds)} ${audioMenuCopy('audioSecondUnit')}`:`${wholeMinutes} ${audioMenuCopy('audioMinuteUnit')}`):`${number.format(seconds)} ${audioMenuCopy('audioSecondUnit')}`;
      if(!window.confirm(audioMenuCopy('audioTranscriptionCost').replace('{cost}',cost).replace('{duration}',durationText)))return;
      const idempotencyKey=crypto.randomUUID();saveAudioRequestKey(menu,message,idempotencyKey);menu.dataset.posting='true';const actions=menu.querySelector('[data-audio-transcription-actions]'),status=menu.querySelector('[data-audio-transcription-status]');actions?.querySelectorAll('button').forEach(button=>button.disabled=true);if(status)status.textContent=audioMenuCopy('audioTranscriptionChecking');
      try{const body={channel_id:route.channel_id,conversation_id:route.conversation_id,message_id:message.external_id,message_row_id:message.id,source_version:result.source.source_version,action,cost_token:result.cost_token,idempotency_key:idempotencyKey,expected_tenant_id:member?.tenant_id,expected_user_id:member?.telegram_id};const response=await rawApi('/api/platform/ai/dialogs/audio-transcription',{method:'POST',body:JSON.stringify(body)});if(!audioScopeCurrent()||!menu.isConnected||!audioResultSourceMatches(response.result,message))return;menu.dataset.loaded='true';const confirmed=['completed','failed_safe'].includes(response.result.requested_attempt?.state||response.result.state);if(confirmed)clearAudioRequestKey(menu,message);renderAudioTranscriptionResult(menu,message,response.result,confirmed?'':idempotencyKey);if(response.result.latest_success?.source_current===true)applyAudioTranscriptionResult(message,response.result);}
      catch(error){if(!audioScopeCurrent()||!menu.isConnected)return;if(error.status&&error.status<500){clearAudioRequestKey(menu,message);menu.dataset.loaded='false';audioMenuStatus(menu,'audioTranscriptionError');}else{saveAudioRequestKey(menu,message,idempotencyKey);menu.dataset.loaded='false';audioMenuStatus(menu,'audioTranscriptionError');delete menu.dataset.posting;void loadAudioTranscriptionMenu(menu,true);}}
      finally{delete menu.dataset.posting;if(!audioScopeCurrent())menu._audioReconcile?.();}
    }
    chatRowsHost.addEventListener('toggle',event=>{const menu=event.target;if(!menu.matches?.('[data-audio-transcription-menu]'))return;if(menu.open)void loadAudioTranscriptionMenu(menu);else menu.dataset.loaded='false';},true);
    chatRowsHost.addEventListener('click',event=>{
      const button=event.target.closest('[data-deal-phone-message]');
      if(!button||!same()||!chatRowsHost.contains(button))return;
      embeddedConversation?.onPhoneLookup?.(button.dataset.dealPhoneMessage);
    });
    chatRowsHost.addEventListener('click',event=>{const action=event.target.closest('[data-audio-transcription-action]');if(action){event.preventDefault();const menu=action.closest('[data-audio-transcription-menu]'),message=page.messages.find(item=>String(item.id)===menu?.dataset.messageRowId&&String(item.external_id)===menu?.dataset.messageId);if(menu&&message)void runAudioTranscription(menu,message,action.dataset.audioTranscriptionAction);}});
    const reactionInFlight=new Set();
    const reactionStorageKey=message=>contextKey('reaction:'+message.id,route);
    const canReact=message=>!!(sendAllowed&&message.wa_reaction_available===true&&
      !route.owner_overview_read_only&&!route.search_overview_read_only&&!route.case_attachment&&
      (!historyMergeId(page)||(message.source_channel_id===route.channel_id&&
        message.source_conversation_id===route.conversation_id&&Number.isSafeInteger(message.source_lead_id)&&
        message.source_lead_id===Number(route.lead_id))));
    async function reactToMessage(message,article,selected){
      if(!same()||!canReact(message)||reactionInFlight.has(message.id))return;
      const storageKey=reactionStorageKey(message),pending=sessionStorage.getItem(storageKey);
      if(selected===undefined&&!pending)return;
      const requestId=pending||crypto.randomUUID();
      const emoji=selected===message.wa_reaction?'':selected;
      const identityFields={expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id};
      const query=new URLSearchParams({...identityFields,lead_id:route.lead_id,request_id:requestId});
      const check=()=>rawApi(reactionEndpoint+'?'+query,{}, {optionalScopedRead:true});
      const originalEvent=message.wa_reaction_event;
      reactionInFlight.add(message.id);
      sessionStorage.setItem(storageKey,requestId);
      closeReplyContextMenu(true);
      $('operatorChatError').textContent='';
      try{
        let result;
        if(pending)result=await check();
        else {
          try{
            result=await rawApi(reactionEndpoint,{method:'POST',body:JSON.stringify({
              ...identityFields,lead_id:route.lead_id,message_id:message.id,request_id:requestId,emoji
            })},{optionalScopedRead:true});
          }catch(error){if(error.status&&error.status<500)throw error;}
          if(!result||result.state==='unknown')result=await check();
        }
        if(result.state!=='accepted'){
          if(same())$('operatorChatError').textContent=reactionCopy('unknown');
          return;
        }
        if(sessionStorage.getItem(storageKey)===requestId)sessionStorage.removeItem(storageKey);
        if(same()&&article.isConnected&&message.wa_reaction_event===originalEvent){
          message.wa_reaction=result.emoji;
          paintReactions(article,message);
        }
      }catch(error){
        if((error.message==='reaction_request_unavailable'||!pending&&error.status&&error.status<500)&&sessionStorage.getItem(storageKey)===requestId)sessionStorage.removeItem(storageKey);
        if(same())$('operatorChatError').textContent=sessionStorage.getItem(storageKey)?reactionCopy('unknown'):reactionCopy('failed');
      }finally{reactionInFlight.delete(message.id);}
    }
    const messageMenuEvents=['tenant-chat-close','tenant-chat-open','tenant-chat-render','tenant-view','tenant-profile','tenant-auth-invalid','tenant-language'];
    function closeReplyContextMenu(restoreFocus=false){
      if(!replyContextMenu)return;const menu=replyContextMenu;replyContextMenu=null;
      document.removeEventListener('pointerdown',menu.outside,true);document.removeEventListener('keydown',menu.keys,true);
      for(const type of messageMenuEvents)document.removeEventListener(type,menu.closed);
      window.removeEventListener('resize',menu.position);window.visualViewport?.removeEventListener('resize',menu.position);window.visualViewport?.removeEventListener('scroll',menu.position);menu.observer?.disconnect();
      for(const {controller,parking} of menu.controllers){controller.hidden=true;controller.dataset.loaded='false';delete controller._audioReconcile;parking.append(controller);}
      menu.node.remove();if(restoreFocus&&menu.article.isConnected)menu.article.focus({preventScroll:true});
    }
    function openReplyContextMenu(article,messageId,x,y,touchedHost=null){
      if(route.owner_overview_read_only||route.search_overview_read_only)return false;
      if(!same()||currentPage!==page||!article.isConnected||!chatRowsHost.contains(article))return false;
      const message=page.messages.find(row=>String(row.id)===String(messageId));if(!message||message.message_deleted)return false;closeReplyContextMenu();
      const valid=()=>same()&&currentPage===page&&article.isConnected&&chatRowsHost.contains(article)&&article.dataset.messageId===String(messageId);
      const node=document.createElement('div');node.className='operator-reply-context-menu';node.tabIndex=-1;node.setAttribute('role','menu');node.setAttribute('aria-label',({ru:'Действия с сообщением',az:'Mesaj əməliyyatları',en:'Message actions'}[i18n.language]||'Message actions'));
      const addButton=(host,label,action)=>{const button=document.createElement('button');button.type='button';button.setAttribute('role','menuitem');button.textContent=label;button.onclick=()=>{if(valid())action(button);else closeReplyContextMenu();};host.append(button);return button;};
      const reply=addButton(node,replyText('action'),()=>{if(selectReplyMessage(messageId,{focus:false}))closeReplyContextMenu(true);});reply.dataset.replyContextAction='reply';reply.disabled=!sendAllowed||!message.provider_message_id;reply.title=reply.disabled?replyText('unavailable'):'';
      const messageActions=window.tenantWhatsAppMessageActions;
      const actionApi=async(url,options={})=>rawApi(url,options,{optionalScopedRead:options.method==='GET'});
      const actionScopeCurrent=()=>who===identity(member)&&inDialogsView()&&sameDialog(route,currentDialog)
        &&currentDialog?.can_send===true&&!currentDialog?.colleague_read_only&&!currentDialog?.archive_read_only;
      const actionAnchor=()=>article.isConnected?article:[...($('chatRows')?.querySelectorAll('[data-message-id]')||[])]
        .find(row=>row.dataset.messageId===String(messageId));
      const reloadActionMessage=async()=>{if(actionScopeCurrent()){sessionStorage.removeItem(contextKey('scroll',route));await openDialog(route,true,'',{suppressRead:true});}};
      if(messageActions?.canEdit(member,route,message)){const editAction=addButton(node,messageActions.t('edit'),()=>{
        closeReplyContextMenu();messageActions.openEdit({member,route,message,anchor:actionAnchor,api:actionApi,isCurrent:actionScopeCurrent,
          reload:reloadActionMessage,getMessage:()=>currentPage?.messages?.find(row=>String(row.id)===String(message.id)),
          onSaved:text=>{if(same())$('operatorChatError').textContent=text;}});
      });editAction.dataset.replyContextAction='edit';}
      if(messageActions?.canDelete(member,route,message)){const deleteAction=addButton(node,messageActions.t('delete'),()=>{
        closeReplyContextMenu();messageActions.openDelete({member,route,message,anchor:actionAnchor,api:actionApi,isCurrent:actionScopeCurrent,
          reload:reloadActionMessage,onSaved:text=>{if(same())$('operatorChatError').textContent=text;}});
      });deleteAction.dataset.replyContextAction='delete';}
      if(canReact(message)){
        if(sessionStorage.getItem(reactionStorageKey(message))){
          addButton(node,reactionCopy('check'),()=>void reactToMessage(message,article));
        }else{
          const picker=document.createElement('div');picker.className='operator-reaction-picker';
          picker.setAttribute('role','group');picker.setAttribute('aria-label',reactionCopy('action'));
          const label=document.createElement('span');label.textContent=reactionCopy('action');label.setAttribute('aria-hidden','true');picker.append(label);
          for(const emoji of reactionEmoji){
            const button=addButton(picker,emoji,()=>void reactToMessage(message,article,emoji));
            button.setAttribute('aria-label',emoji===message.wa_reaction?reactionCopy('remove'):reactionCopy('action')+' '+emoji);
            button.setAttribute('role','menuitemcheckbox');button.setAttribute('aria-checked',String(emoji===message.wa_reaction));
          }
          node.append(picker);
          if(message.wa_reaction&&!reactionEmoji.includes(message.wa_reaction)){
            addButton(node,reactionCopy('remove'),()=>void reactToMessage(message,article,''));
          }
        }
      }
      const controllers=[],preflights=[],mirrors=[],hosts=[...article.querySelectorAll('[data-chat-attachment]')],selected=touchedHost&&hosts.includes(touchedHost)?[touchedHost]:hosts;
      for(const file of selected){
        const sourceKey=()=>['chatAttachment','messageRowId','attachmentLeadId','channelId','conversationId','mediaVersion','mediaKind'].map(key=>file.dataset[key]||'').join('|'),source=sourceKey();
        const fileValid=()=>valid()&&file.isConnected&&article.contains(file)&&source===sourceKey();
        const group=document.createElement('div');group.dataset.contextFile=file.dataset.chatAttachment;group.setAttribute('role','group');
        const name=file.dataset.mediaFilename||mediaLabel(page.messages.find(row=>String(row.id)===file.dataset.messageRowId)||message),label=hosts.length>1?`${hosts.indexOf(file)+1}. ${name}`:name;group.setAttribute('aria-label',label);
        if(hosts.length>1){const heading=document.createElement('strong');heading.textContent=label;group.append(heading);}node.append(group);
        const primary=file.querySelector('[data-media-open]'),menuLoad=file.querySelector('[data-media-menu-load]'),download=file.querySelector('[data-media-download]'),fileStatus=file.querySelector('[data-media-load-status]');
        if(primary){const load=addButton(group,t('loadAttachment'),()=>{if(fileValid()&&!primary.disabled&&!(menuLoad?.hidden??primary.hidden))primary.click();});load.dataset.contextFileAction='load';mirrors.push(()=>{load.hidden=menuLoad?.hidden??primary.hidden;load.disabled=primary.disabled;load.textContent=primary.getAttribute('aria-busy')==='true'?primary.textContent:(menuLoad?.textContent||primary.textContent);load.setAttribute('aria-busy',String(primary.getAttribute('aria-busy')==='true'));});}
        if(download){const save=addButton(group,t('downloadAttachment'),()=>{if(fileValid()&&!download.disabled)download.click();});save.dataset.contextFileAction='download';mirrors.push(()=>{save.disabled=download.disabled;});}
        if(fileStatus){const feedback=document.createElement('span');feedback.setAttribute('role','status');feedback.setAttribute('aria-live','polite');group.append(feedback);mirrors.push(()=>{feedback.textContent=fileStatus.textContent;});}
        const controller=file.querySelector('[data-audio-transcription-menu]'),audioMessage=page.messages.find(row=>String(row.id)===file.dataset.messageRowId&&String(row.external_id)===file.dataset.chatAttachment);
        if(controller&&audioMessage&&String(controller.dataset.messageRowId)===String(audioMessage.id)&&String(controller.dataset.messageId)===String(audioMessage.external_id)){
          const parking=controller.parentElement;controllers.push({controller,parking});controller.hidden=false;group.append(controller);
          controller._audioReconcile=()=>{if(fileValid()&&node.isConnected)void loadAudioTranscriptionMenu(controller,true);};
          controller.onclick=event=>{const action=event.target.closest('[data-audio-transcription-action]');if(action&&controller.contains(action)){event.preventDefault();if(fileValid())void runAudioTranscription(controller,audioMessage,action.dataset.audioTranscriptionAction);else closeReplyContextMenu();}};
          // The existing controller retains posting/pending state when the message menu closes.
          if(controller.dataset.posting!=='true')preflights.push(()=>loadAudioTranscriptionMenu(controller,true));
        }
        mirrors.push(()=>{if(!fileValid())closeReplyContextMenu();});
      }
      node.addEventListener('pointerdown',()=>{suppressedMenuClick=null;},true);
      node.addEventListener('click',event=>{const press=suppressedMenuClick;if(event.isTrusted&&press&&performance.now()<press.until&&(event.pointerType==='touch'||event.sourceCapabilities?.firesTouchEvents)&&Math.abs(event.clientX-press.x)<20&&Math.abs(event.clientY-press.y)<20){event.preventDefault();event.stopImmediatePropagation();suppressedMenuClick=null;}},true);
      document.body.append(node);
      const position=()=>{if(!valid()){closeReplyContextMenu();return;}const v=window.visualViewport,left=v?.offsetLeft||0,top=v?.offsetTop||0,width=v?.width||innerWidth,height=v?.height||innerHeight;node.style.maxHeight=Math.max(1,height-16)+'px';const box=node.getBoundingClientRect();node.style.left=Math.max(left+8,Math.min(left+width-box.width-8,x-box.width/2))+'px';node.style.top=Math.max(top+8,Math.min(top+height-box.height-8,y-box.height/2))+'px';};
      const outside=event=>{if(!node.contains(event.target))closeReplyContextMenu();},keys=event=>{if(event.key==='Tab'){closeReplyContextMenu(true);return;}if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();closeReplyContextMenu(true);}else if(node.contains(document.activeElement)&&['ArrowDown','ArrowUp','Home','End'].includes(event.key)){const buttons=[...node.querySelectorAll('button:not(:disabled),summary')].filter(button=>button.getClientRects().length&&!button.hidden);if(!buttons.length)return;event.preventDefault();const at=buttons.indexOf(document.activeElement),next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(at+(event.key==='ArrowDown'?1:-1)+buttons.length)%buttons.length;buttons[next]?.focus({preventScroll:true});buttons[next]?.scrollIntoView({block:'nearest'});}},closed=()=>closeReplyContextMenu();
      const sync=()=>{if(!node.isConnected)return;for(const mirror of mirrors)mirror();if(node.isConnected)position();};
      const observer=new MutationObserver(sync);for(const file of selected)observer.observe(file,{attributes:true,childList:true,subtree:true,characterData:true});for(const {controller} of controllers)observer.observe(controller,{attributes:true,childList:true,subtree:true,characterData:true});
      replyContextMenu={node,article,outside,keys,closed,position,observer,controllers};document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',keys,true);for(const type of messageMenuEvents)document.addEventListener(type,closed);window.addEventListener('resize',position);window.visualViewport?.addEventListener('resize',position);window.visualViewport?.addEventListener('scroll',position);sync();for(const preview of preflights)void preview();((reply.disabled?[...node.querySelectorAll('button:not(:disabled)')].find(button=>!button.hidden&&button.getClientRects().length):reply)||node).focus({preventScroll:true});return true;
    }
    const menuBlocked='button,a,input,select,textarea,audio,video,summary,.operator-audio-controls,[contenteditable=true],[data-quote-jump],[data-participant-menu],details[data-audio-transcript]';
    const menuGestureBlocked=(event,article)=>(!event.target.closest('[data-photo-preview]')&&!!event.target.closest(menuBlocked))||[...article.querySelectorAll('.operator-audio-controls')].some(node=>{const rect=node.getBoundingClientRect();return event.clientX>=rect.left&&event.clientX<=rect.right&&event.clientY>=rect.top&&event.clientY<=rect.bottom;});
    let suppressedMenuClick=null;
    const cancelLongPress=()=>{if(replyLongPress)clearTimeout(replyLongPress.timer);replyLongPress=null;};
    chatRowsHost.addEventListener('pointerdown',event=>{
      suppressedMenuClick=null;if(replyLongPress)cancelLongPress();if(event.pointerType!=='touch'||!event.isPrimary||!same())return;
      const article=event.target.closest('.operator-message');if(!article||!chatRowsHost.contains(article)||menuGestureBlocked(event,article)||window.getSelection?.()?.toString())return;
      if(event.clientX<20||event.clientX>window.innerWidth-20)return;
      const press={pointerId:event.pointerId,article,messageId:article.dataset.messageId,host:event.target.closest('[data-chat-attachment]'),startX:event.clientX,startY:event.clientY,opened:false,timer:null,target:event.target.closest('[data-photo-preview]')||event.target};replyLongPress=press;
      press.timer=setTimeout(()=>{if(replyLongPress!==press||window.getSelection?.()?.toString())return;press.opened=openReplyContextMenu(article,press.messageId,press.startX,press.startY,press.host);if(press.opened){replySwipe=null;suppressedMenuClick={article,target:press.target,x:press.startX,y:press.startY,until:performance.now()+1500};}},560);
    });
    chatRowsHost.addEventListener('pointermove',event=>{const press=replyLongPress;if(!press||event.pointerId!==press.pointerId||press.opened)return;if(Math.abs(event.clientX-press.startX)>12||Math.abs(event.clientY-press.startY)>12||window.getSelection?.()?.toString())cancelLongPress();});
    chatRowsHost.addEventListener('pointerup',event=>{const press=replyLongPress;if(!press||event.pointerId!==press.pointerId)return;if(press.opened)suppressedMenuClick={article:press.article,target:press.target,x:press.startX,y:press.startY,until:performance.now()+1500};cancelLongPress();});
    chatRowsHost.addEventListener('pointercancel',cancelLongPress);chatRowsHost.addEventListener('scroll',()=>{const held=replyLongPress?.opened;cancelLongPress();if(held)closeReplyContextMenu();});
    chatRowsHost.addEventListener('click',event=>{if(event.isTrusted&&suppressedMenuClick&&performance.now()<suppressedMenuClick.until&&(event.target===suppressedMenuClick.target||suppressedMenuClick.target?.contains(event.target))){event.preventDefault();event.stopImmediatePropagation();suppressedMenuClick=null;}},true);
    chatRowsHost.addEventListener('contextmenu',event=>{const article=event.target.closest('.operator-message');if(!article||!chatRowsHost.contains(article)||menuGestureBlocked(event,article))return;const rect=article.getBoundingClientRect();if(replyContextMenu?.article===article||openReplyContextMenu(article,article.dataset.messageId,event.clientX||rect.x+rect.width/2,event.clientY||rect.y+rect.height/2,event.target.closest('[data-chat-attachment]'))){event.preventDefault();event.stopPropagation();if(replyLongPress){replyLongPress.opened=true;clearTimeout(replyLongPress.timer);}}});
    chatRowsHost.addEventListener('keydown',event=>{if(event.key!=='ContextMenu'&&!(event.shiftKey&&event.key==='F10'))return;const article=event.target.closest('.operator-message');if(!article||event.target.closest(menuBlocked))return;const rect=article.getBoundingClientRect();if(openReplyContextMenu(article,article.dataset.messageId,rect.x+rect.width/2,rect.y+rect.height/2)){event.preventDefault();event.stopPropagation();}});
    function clearSwipeFeedback(article){if(article)delete article.dataset.swipeReplyFeedback;if(replySwipeFeedbackTimer){clearTimeout(replySwipeFeedbackTimer);replySwipeFeedbackTimer=null;}}
    chatRowsHost.addEventListener('pointerdown',event=>{if(route.wecall||event.pointerType!=='touch'||!event.isPrimary||!same()||!sendAllowed)return;const article=event.target.closest('.operator-message');if(!article||!chatRowsHost.contains(article)||(event.target.closest(swipeBlocked)||menuGestureBlocked(event,article))||window.getSelection?.()?.toString())return;if(event.clientX<24||event.clientX>window.innerWidth-24)return;replySwipe={pointerId:event.pointerId,article,messageId:article.dataset.messageId,startX:event.clientX,startY:event.clientY,startedAt:performance.now(),ready:false};});
    chatRowsHost.addEventListener('pointermove',event=>{const swipe=replySwipe;if(!swipe||event.pointerId!==swipe.pointerId)return;const dx=event.clientX-swipe.startX,dy=event.clientY-swipe.startY;if(window.getSelection?.()?.toString()||Math.abs(dy)>28||dx>0){clearSwipeFeedback(swipe.article);replySwipe=null;return;}if(dx<=-56){swipe.ready=true;swipe.article.dataset.swipeReplyFeedback='true';}});
    chatRowsHost.addEventListener('pointerup',event=>{const swipe=replySwipe;if(!swipe||event.pointerId!==swipe.pointerId)return;replySwipe=null;if(!swipe.ready||performance.now()-swipe.startedAt>650||window.getSelection?.()?.toString()){clearSwipeFeedback(swipe.article);return;}event.preventDefault();selectReplyMessage(swipe.messageId,{focus:false});clearTimeout(replySwipeFeedbackTimer);replySwipeFeedbackTimer=setTimeout(()=>clearSwipeFeedback(swipe.article),360);});
    chatRowsHost.addEventListener('pointercancel',event=>{if(!replySwipe||event.pointerId!==replySwipe.pointerId)return;clearSwipeFeedback(replySwipe.article);replySwipe=null;});
    chatRowsHost.addEventListener('click',async event=>{const button=event.target.closest('[data-copy-message]');if(!button)return;event.preventDefault();event.stopPropagation();const message=page.messages.find(row=>String(row.id||row.external_id)===button.dataset.copyMessage),text=messageCopyText(message),status=button.parentElement.querySelector('[data-copy-status]');if(!text||!same()||currentPage!==page||!chatRowsHost.contains(button))return;let copied=false;try{if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(text);copied=true;}else if(document.execCommand){const input=document.createElement('textarea');input.value=text;input.style.cssText='position:fixed;opacity:0;pointer-events:none';document.body.append(input);input.select();copied=document.execCommand('copy');input.remove();}}catch{}if(button.isConnected&&same()&&currentPage===page)status.textContent=replyText(copied?'copied':'copyFailed');});
    chatRowsHost.addEventListener('click',event=>{const jump=event.target.closest('[data-quote-jump]');if(jump){const behavior=window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?'auto':'smooth';if(!jumpQuotedMessage(chatRowsHost,jump,{block:'center',behavior})) $('operatorChatError').textContent=({ru:'Исходное сообщение не загружено.',az:'Orijinal mesaj yüklənməyib.',en:'Original message is not loaded.'}[i18n.language]||'Original message is not loaded.');return;}const button=event.target.closest('[data-reply-message]');if(button)selectReplyMessage(button.dataset.replyMessage,{focus:true});});
    function restorePendingReply(pending,dismiss,started){
      if(started)draftQuote=null;
      pendingReply=pending.quote_preview_dismissed?null:{data:pending,dismiss};
      drawReplyQuote();
    }
    function settlePendingReply(){pendingReply=null;drawReplyQuote();}
    if(interactionState?.quote&&!interactionState.quote.pending){
      const {quote_message_id,quote_channel_id,quote_conversation_id}=interactionState.quote;
      draftQuote={quote_message_id,quote_channel_id,quote_conversation_id};
      drawReplyQuote();
    }
    window.tenantChatSend?.clearDiagnostics?.();
    if(websiteChat){
      const message=$('chatText'),button=$('sendChat'),reason=$('operatorSendReason');
      const surface=message.closest('.operator-composer');
      surface.dataset.widgetReply='true';
      const suggestionScope=window.tenantDialogQuickReplies?.scope(message);
      const ai=$('operatorAIReply');
      ai.hidden=!sendAllowed;
      for(const control of surface.querySelectorAll('.operator-composer-actions > button')){
        if(control!==button&&control!==ai)control.hidden=true;
      }
      window.tenantDialogComposer?.mountEmoji(message,surface.querySelector('.operator-composer-actions'),
        'operatorWidgetComposer',button,ai);
      const copy=({ru:['Operator отклонил авторизацию чата. Отправка из CRM недоступна.','Operator сохранил ответ.','Отправка не подтверждена. Проверьте историю перед повтором.','Operator отклонил ответ.','Ответ доставлен. Operator сохраняет его в истории.','Диалог ведёт другой оператор'],
        az:['Operator çat avtorizasiyasını qəbul etmədi. CRM-dən göndəriş bağlıdır.','Operator cavabı saxladı.','Göndəriş təsdiqlənməyib. Tarixçəni yoxlayın.','Operator cavabı rədd etdi.','Cavab çatdırıldı. Operator onu tarixçədə saxlayır.','Söhbəti başqa operator aparır'],
        en:['Operator rejected chat authentication. Sending from CRM is unavailable.','Operator saved the reply.','Delivery is uncertain. Check history before retrying.','Operator rejected the reply.','Reply delivered. Operator is saving it to history.','Another operator is handling this chat']})[i18n.language]||[];
      const socketBlocked=['widget_socket_unavailable','widget_socket_auth_denied'].includes(route.send_block_reason);
      if(socketBlocked){
        if(hasRight('dialogs')&&route.lifecycle?.can_close)message.disabled=false;
        reason.textContent=route.send_block_reason==='widget_socket_auth_denied'?copy[0]:({
          ru:'Нет соединения с чатом Operator. Черновик можно сохранить.',
          az:'Operator çatı ilə bağlantı yoxdur. Qaralamanı saxlaya bilərsiniz.',
          en:'Operator chat is unavailable. You can save a draft.'
        }[i18n.language]||'Operator chat is unavailable.');
      }else if(route.lifecycle?.state==='accepted'&&route.send_block_reason){
        reason.textContent=t(route.send_block_reason);
      }
      let sending=false;
      button.onclick=async()=>{
        const draft=message.value;
        const text=message.value.trim();
        if(!same()||!sendAllowed||!text||sending)return;
        sending=true;button.disabled=true;message.readOnly=true;
        const key=contextKey('widget-reply',route)+'.'+route.widget_revision;
        let pending;
        const preview=(state,receipt)=>window.tenantChatSend?.paintPreview(chatRowsHost,pending,state,t('emptyHistory'),receipt);
        const restoreDraft=()=>{
          if(!same()){
            if(sessionStorage.getItem(sendDraftKey)==='')sessionStorage.setItem(sendDraftKey,draft);
            return;
          }
          preview(null);
          if(message.value!=='')return;
          message.value=draft;
          message.dispatchEvent(new CustomEvent('input',{bubbles:true,detail:{draftRestored:true}}));
        };
        try{
          const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text));
          if(!same())return;
          const hash=Array.from(new Uint8Array(bytes),v=>v.toString(16).padStart(2,'0')).join('');
          const prior=JSON.parse(sessionStorage.getItem(key)||'null');
          const attempt=prior?.hash===hash?prior:{hash,request_id:crypto.randomUUID()};
          sessionStorage.setItem(key,JSON.stringify(attempt));
          pending={request_id:attempt.request_id,text};
          message.value='';message.dispatchEvent(new Event('input',{bubbles:true}));
          preview('sending',{key:'send_request_id',id:attempt.request_id});
          const result=await rawApi('/api/platform/operator/widget',{method:'POST',body:JSON.stringify({
            action:'reply',chat_id:String(route.lead_id),revision:route.widget_revision,text,request_id:attempt.request_id,
            expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})},{optionalScopedRead:true});
          if(['saved','rejected','pending'].includes(result.state))sessionStorage.removeItem(key);
          if(result.state==='saved'||result.state==='pending')window.tenantDialogQuickReplies?.resetDismissal(suggestionScope);
          if(!same()){
            if(result.state!=='saved'&&result.state!=='pending')restoreDraft();
            return;
          }
          const statuses={saved:copy[1],unknown:copy[2],rejected:copy[3],pending:copy[4]};
          reason.textContent=result.reason==='chat_not_owned'
            ? copy[5]+(result.operator?' · '+result.operator:'.')
            : result.reason==='widget_route_unconfirmed'?({
              ru:'Operator не подтвердил доступность этого диалога. Ответ не отправлен, текст сохранён.',
              az:'Operator bu söhbətin əlçatanlığını təsdiqləmədi. Cavab göndərilmədi, mətn saxlanıldı.',
              en:'Operator did not confirm this chat is available. Your reply was not sent. Your draft is kept.'
            }[i18n.language]||copy[3]):statuses[result.state]||copy[2];
          if(result.state==='saved'||result.state==='pending'){
            if([...chatRowsHost.querySelectorAll('[data-pending-text-send]')].some(row=>row.dataset.pendingTextSend===attempt.request_id)){
              preview('accepted',result.message_id?{key:'id',id:String(result.message_id)}:null);
              window.tenantChatSend?.reconcilePreview(chatRowsHost,currentPage?.messages||[]);
            }
            void appendNewMessages(route,true);
          }else restoreDraft();
        }catch(error){
          if(pending)restoreDraft();
          if(same())reason.textContent=error.message;
        }
        finally{if(same()){sending=false;message.readOnly=false;button.disabled=!sendAllowed;}}
      };
      message.setAttribute('enterkeyhint','send');
      message.addEventListener('keydown',event=>{if(sendAllowed&&!event.defaultPrevented&&event.key==='Enter'&&!event.shiftKey&&!event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.isComposing&&event.keyCode!==229){
        event.preventDefault();if(!event.repeat)button.click();
      }});
    }else if(sendAllowed&&window.tenantChatSend)window.tenantChatSend.bind({
      api:async(url,options)=>{
        if(options.method==='GET'||url==='/api/platform/crm/chat/send-status/close-unsubmitted')return rawApi(url,options,{optionalScopedRead:true});
        try{return await rawApi(url,options);}catch(error){if(same())lifecycleUnavailable(error,route);throw error;}
      },
      identity:who,leadId:route.lead_id,me:member,provider:route.provider,channelId:route.channel_id,draftKey:sendDraftKey,
      timeline:chatRowsHost,emptyText:t('emptyHistory'),getQuote:()=>draftQuote,onPending:restorePendingReply,onDiscard:settlePendingReply,
      isQuoteCurrent:pending=>String(pending.quote_channel_id)===String(route.channel_id)&&String(pending.quote_conversation_id)===String(route.conversation_id),
      onAccepted:()=>{settlePendingReply();return !!draftQuote;},isCurrent:same,
      reload:async(sent)=>{
        if(!same())return;
        if(route.provider==='connect'&&await refreshSentMessage(sent?.message_id))return true;
        if(same()){sessionStorage.removeItem(contextKey('scroll',route));await openDialog(route);}
      }
    });else $('operatorSendReason').textContent=route.owner_overview_read_only?(({ru:'Только просмотр',az:'Yalnız baxış',en:'Read only'})[i18n.language]||'Read only'):route.send_block_reason==='group_offline'?groupWorkText('offline'):route.send_block_reason==='dialog_accept_required'?'':t(route.send_block_reason||'sendUnavailable');
    window.tenantChatSend?.reconcilePreview?.(chatRowsHost,page.messages||[]);
    const replyDiagnostics=$('operatorReplyDiagnostics');
    if(replyDiagnostics){replyDiagnostics.replaceChildren();window.tenantChatSend?.renderDiagnostics?.(replyDiagnostics);}
    renderHistoryMergeReadPicker();renderComposerSourcePicker();
    const chat=$('chatRows'),timelinePlaced=placeOperatorEvents(chat,page);
    if(showNewMessages)$('operatorNewMessages').hidden=false;
    updateLatestIncomingShortcut(chat,page);
    const draftKey=contextKey('draft',route),composer=$('chatText'),composerSurface=composer.closest('.operator-composer'),dialogBody=$('operatorDialogBody'),newMessages=$('operatorNewMessages');composer.dataset.draftStorageKey=draftKey;const scrollKey=contextKey('scroll',route),savedScroll=sessionStorage.getItem(scrollKey);setTimelineScroll(chat,savedScroll===null||page.scroll_to_latest?chat.scrollHeight:Number(savedScroll),timelinePlaced||suppressRead);if(interactionState?.scrollAnchor){const anchor=[...chat.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(interactionState.scrollAnchor.messageId));if(anchor){if(interactionState.scrollAnchor.atBottom)chat.scrollTop=chat.scrollHeight;else{const delta=anchor.getBoundingClientRect().top-chat.getBoundingClientRect().top-interactionState.scrollAnchor.offset;if(Math.abs(delta)>0.5)chat.scrollTop+=delta;}}}chat.dataset.dialogScrollBound='true';chat.dataset.scrollStorageKey=scrollKey;chat.addEventListener('scroll',()=>{if(chat.dataset.dialogScrollRestoring==='true')return;sessionStorage.setItem(chat.dataset.scrollStorageKey||scrollKey,String(chat.scrollTop));queueMobileWorkSave();if(!timelineOnlyScroll(chat)&&atBottom(chat))void markDialogReadIfVisible(currentPage);});if(!promoteCache)composer.value=route.compose_draft??interactionState?.draft??sessionStorage.getItem(draftKey)??'';const updateComposerHeight=()=>{const rect=composerSurface.getBoundingClientRect(),style=window.getComputedStyle(composerSurface),marginBottom=parseFloat(style.marginBottom)||0;dialogBody.style.setProperty('--operator-composer-height',`${Math.ceil(rect.height+marginBottom)}px`);};const autosize=()=>{composer.style.height='auto';const height=Math.max(40,Math.min(180,composer.scrollHeight||40));composer.style.height=height+'px';composer.style.overflowY=composer.scrollHeight>composer.clientHeight?'auto':'hidden';updateComposerHeight();};composer._dialogAutosize=autosize;autosize();composer.addEventListener('input',()=>{sessionStorage.setItem(composer.dataset.draftStorageKey||draftKey,composer.value);autosize();queueMobileWorkSave();});newMessages.onclick=()=>{const behavior=window.matchMedia?.('(prefers-reduced-motion: reduce)').matches?'auto':'smooth';if(typeof chat.scrollTo==='function')chat.scrollTo({top:chat.scrollHeight,behavior});else chat.scrollTop=chat.scrollHeight;newMessages.hidden=true;if(behavior==='auto')void markDialogReadIfVisible(currentPage);};
    $('operatorEarlier').onclick=async()=>{
      const button=$('operatorEarlier'),before=page.next_before;if(button.disabled||!before)return;
      button.disabled=true;
      try{
        const query=timelineHistoryQuery(route),timelineRequested=query.get('operator_events')==='1'&&page.dialog?.lifecycle_enabled===true;
        const clientDeferred=timelineRequested&&page.operatorEventsRetryAt>Date.now();
        if(clientDeferred){
          query.delete('operator_events');
          if(!query.has('shared_reminder_events'))for(const key of ['expected_tenant_id','expected_user_id'])query.delete(key);
        }
        query.set('before',before);
        const earlier=await readSelectedHistory('dialogs/history?'+query,route);
        if(!same()||currentPage!==page||!button.isConnected||!sameDialog(earlier.dialog,route))return;
        const access=separateFor(route);
        if(access&&(!earlier.independent_read_scope||!access.allows(earlier.independent_read_scope)))return;
        if(historyMergeChanged(page,earlier)){
          discardHistoryMergeWindow(route,{wipe:true});
          await openDialog(route,true,'',{suppressRead:true,revalidateAccess:true});
          return;
        }
        if(earlier.dialog.history_pair_id!==page.dialog.history_pair_id){
          await openDialog(route,true);
          return;
        }
        const height=chat.scrollHeight,top=chat.scrollTop,viewportTop=chat.getBoundingClientRect().top,
          anchor=[...chat.querySelectorAll('[data-message-id]')].find(node=>node.getBoundingClientRect().bottom>viewportTop+1),
          anchorTop=anchor?.getBoundingClientRect().top;
        if(timelineRequested&&(clientDeferred||operatorEventRetry(earlier.operator_events_retry_after_ms))){
          // Message paging is independent: tell the operator that this
          // historical activity window was skipped instead of hiding that fact.
          const boundary=(page.messages||[]).find(message=>String(message.id)===String(before))||earlier.messages?.at(-1);
          noteOperatorEventOmission(page,boundary?.happened_at||boundary?.created_at);
        }
        page.messages=earlier.messages.concat(page.messages);
        chat.insertAdjacentHTML('afterbegin',dialogMessageMarkup(earlier.messages,route));
        retainOperatorEvents(page,earlier,{older:true});const timelinePlaced=placeOperatorEvents(chat,page);
        page.next_before=earlier.next_before;button.hidden=!page.next_before;
        updateLatestIncomingShortcut(chat,page);
        if(anchor?.isConnected&&Number.isFinite(anchorTop)){
          const moved=anchor.getBoundingClientRect().top-anchorTop;
          if(moved||timelinePlaced)setTimelineScroll(chat,chat.scrollTop+moved,timelinePlaced);
        }else setTimelineScroll(chat,top+(chat.scrollHeight-height),timelinePlaced);
        document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));
      }catch(error){if(error.name!=='AbortError'&&same())$('operatorChatError').textContent=error.message;}
      finally{if(button.isConnected)button.disabled=false;}
    };
    restoreCaseDraft(route,composer);
    if(route.provider==='connect'&&sendAllowed&&!route.archive_read_only&&!route.owner_overview_read_only&&
        !route.search_overview_read_only&&!route.case_attachment){
      // Suggestions use only the selected physical route, never a companion
      // message or owner-selected presentation label/number.
      window.tenantDialogQuickReplies?.attach(composer,route,()=>same()&&currentDialog?.can_send===true,updateComposerHeight);
    }
    copilotPanel.dataset.helperType=interactionState?.helperType||'Helper';
    if(interactionState){
      $('operatorCopilotPrompt').value=interactionState.copilotPrompt||'';
      copilotResult.textContent=interactionState.copilotResult||'';copilotResult.hidden=interactionState.copilotResultHidden??true;
      copilotStatus.textContent=interactionState.copilotStatus||'';
      copilotInsert.hidden=!interactionState.copilotInsertAvailable||!sendAllowed;copilotInsert.dataset.contextSignature=interactionState.copilotInsertContext||'';
      templateSection.open=interactionState.templateOpen===true;templateForm.hidden=interactionState.templateFormHidden??true;
      templateName.value=interactionState.templateName||'';templateQuestion.value=interactionState.templateQuestion||'';templateForm.dataset.editingId=interactionState.templateId||'';
      if(interactionState.copilotOpen){const mobile=!!window.matchMedia?.('(max-width: 900px)').matches;copilotPanel.hidden=false;copilotPanel.setAttribute('aria-modal',String(mobile));copilotBackdrop.hidden=!mobile;copilotBody.dataset.copilotOpen=String(mobile);copilotToggle.setAttribute('aria-expanded','true');}
    }
    host.querySelectorAll('[data-copilot-mode]').forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.copilotMode===copilotMode)));renderCopilotTemplates();
    host.querySelectorAll('[data-chat-attachment]').forEach(node=>{const old=retainedMedia.get([node.dataset.chatAttachment,node.dataset.attachmentLeadId,node.dataset.channelId,node.dataset.conversationId,node.dataset.mediaVersion,node.dataset.mediaKind].join('|'));if(old){for(const selector of ['.operator-media-analysis','[data-media-open]']){const previous=old.querySelector(selector),fresh=node.querySelector(selector);if(previous&&fresh){if(previous.matches('[data-photo-preview]')){previous.innerHTML=fresh.innerHTML;previous.setAttribute('aria-label',fresh.getAttribute('aria-label'));}else previous.textContent=fresh.textContent;}}const previousMenu=old.querySelector('[data-audio-transcription-menu]'),freshMenu=node.querySelector('[data-audio-transcription-menu]');if(previousMenu&&freshMenu){previousMenu.dataset.loaded='false';}node.replaceWith(old);}});

    displayedPage=page;displayedRouteState=route;queueMobileWorkSave();displayedLanguage=i18n.language;displayedRouteScope=dialogRenderScope(page.dialog);document.dispatchEvent(new CustomEvent('tenant-chat-attachments-ready'));syncCopilotViewport();if(interactionState?.copilotOpen){const body=$('dialogHelperContent');if(body)body.scrollTop=interactionState.copilotScroll||0;}if(interactionState?.focus==='composer'){if(!promoteCache){composer.focus({preventScroll:true});if(interactionState.selection)try{composer.setSelectionRange(interactionState.selection.start,interactionState.selection.end,interactionState.selection.direction);}catch{}}}else if(interactionState?.focus==='copilotPrompt'){const field=$('operatorCopilotPrompt');field?.focus({preventScroll:true});if(field&&interactionState.selection)try{field.setSelectionRange(interactionState.selection.start,interactionState.selection.end,interactionState.selection.direction);}catch{}}else if(interactionState?.focus&&copilotPanel.contains($(interactionState.focus))){const field=$(interactionState.focus);field.focus({preventScroll:true});if(interactionState.selection&&field.setSelectionRange)try{field.setSelectionRange(interactionState.selection.start,interactionState.selection.end,interactionState.selection.direction);}catch{}}else if(sendAllowed&&!window.matchMedia?.('(max-width: 900px)').matches)$('chatText').focus({preventScroll:true});
    if(!promoteCache&&interactionState?.focus==='composer'&&composer.value.trim())composer.dispatchEvent(new Event('input',{bubbles:true}));
    if(promoteCache&&interactionState?.scrollAnchor&&!interactionState.scrollAnchor.atBottom){
      const {messageId,offset}=interactionState.scrollAnchor;
      const anchor=[...chat.children].find(node=>node.dataset.messageId===messageId);
      if(anchor)setTimelineScroll(chat,chat.scrollTop+anchor.getBoundingClientRect().top-chat.getBoundingClientRect().top-offset,true);
    }
    if(!readingPosition?.id&&(firstMarkup||cacheProvisional)&&(!promoteCache||!interactionState?.scrollAnchor||interactionState.scrollAnchor.atBottom)&&(page.scroll_to_latest||savedScroll===null)&&!page.anchor_message_id){
      setTimelineScroll(chat,chat.scrollHeight,true);
      followOpeningMedia(chat);
    }
    if(page.anchor_message_id){const item=[...host.querySelectorAll('[data-message-id]')].find(node=>node.dataset.messageId===String(page.anchor_message_id));if(item)requestAnimationFrame(()=>{item.style.outline='2px solid var(--brand)';item.scrollIntoView({block:'center'});setTimeout(()=>{if(item.isConnected)item.style.outline='';},3000);});}
  }
  function followOpeningMedia(chat){
    if(!window.ResizeObserver||!chat.querySelector('[data-chat-attachment]'))return;
    const listeners=new AbortController();
    let followedTop=chat.scrollTop;
    const stop=()=>{observer.disconnect();listeners.abort();};
    const observer=new ResizeObserver(()=>{
      if(!chat.isConnected){stop();return;}
      // A scrollbar drag, keyboard navigation or restored reading position can
      // move the reader without a pointer event on the timeline itself.
      if(chat.scrollTop+2<Math.min(followedTop,chat.scrollHeight-chat.clientHeight)){stop();return;}
      chat.scrollTop=chat.scrollHeight;
      followedTop=chat.scrollTop;
    });
    observer.observe(chat);
    // A date divider or a text row can also wrap when the sidebar opens.
    for(const row of chat.children)observer.observe(row);
    for(const event of ['pointerdown','wheel','touchstart','keydown'])chat.addEventListener(event,stop,{passive:true,signal:listeners.signal});
    for(const event of ['tenant-chat-render','tenant-chat-close','tenant-chat-history-reset','tenant-auth-invalid'])
      document.addEventListener(event,stop,{signal:listeners.signal});
  }
  async function changeState(route,action){
    if(action==='resume'&&!window.confirm(t(route.agent_mode==='review'?'resumeReviewConfirm':'resumeConfirm')))return;
    const result=await api('conversations/'+encodeURIComponent(route.conversation_id)+'/'+action,'POST',{provider:route.provider,channel_id:route.channel_id,reason:action==='pause'?'operator_manual_control':action==='handoff'?'operator_handoff':'operator_resume'});
    await refresh();document.dispatchEvent(new CustomEvent('tenant-dialog-state',{detail:{route,result}}));if(action==='handoff')document.dispatchEvent(new CustomEvent('tenant-support-changed'));return result;
  }
  function assignmentReason(reason){return ['no_eligible_agent','agent_already_assigned'].includes(reason)?t(reason):i18n.reason(reason);}
function closeDialog(forget=true,fromHistory=false,preserveRows=false,preserveConversation=false,keepSeparate=false){if(forget===true&&!fromHistory)suspendedRoute=null;window.tenantInstagramDialogs?.close();window.tenantZernioTrial?.close();if(!keepSeparate){separateRead?.close();separateRead=null;}if(forget===true&&!fromHistory&&window.matchMedia?.('(max-width: 900px)').matches&&(($('operatorCopilot')&&!$('operatorCopilot').hidden)||helperHistoryClosing)){if(!helperHistoryClosing)closeCopilotPanel();return;}if(!preserveConversation)cancelDialogHistoryRead();stopReadWindow();if(currentDialog&&!currentDialog.colleague_read_only&&$('operatorConversationContent'))captureDialogInteractionState(currentDialog,$('operatorConversationContent'),!preserveRows);if(forget===true&&!fromHistory&&history.state?.operatorDialog&&$('view-dialogs')?.classList.contains('active')){if(history.state.operatorDialogHistoryEntry!==false)history.back();else{const state={...history.state};for(const key of ['operatorDialog','operatorDialogOwner','operatorDialogHistoryEntry','operatorHelper','operatorNativeLayer'])delete state[key];history.replaceState(state,'');}}else if(history.state?.operatorHelper){const state={...history.state};delete state.operatorHelper;history.replaceState(state,'');}cancelCaseLink();pendingDialogRoute=null;copilotDeferredPage=null;displayedPage=null;displayedRouteState=null;if(forget===true&&!embeddedConversation){if(!fromHistory&&inDialogsView()&&window.matchMedia?.('(max-width:900px)').matches&&member?.active===true){clearTimeout(mobileWorkTimer);mobileWorkTimer=0;void window.tenantDialogOnlineCache?.saveWork(member.tenant_id,member.telegram_id,{view:'dialogs',dialog:null});}sessionStorage.removeItem(contextKey('route'));if(!fromHistory){viewReturnDialog=null;viewReturnDialogOwner='';}}closeDialogDiagnostics(false);closeGroupSettings();cancelDeferredChatCleanup();announcedChatRouteKey='';if(!preserveConversation)document.dispatchEvent(new CustomEvent('tenant-chat-close'));openRevision++;currentDialog=null;currentPage=null;const workspace=$('operatorWorkspace');if(workspace&&!preserveConversation)workspace.dataset.selected='false';const host=$('operatorDialogs');if(host&&!preserveConversation)host.dataset.conversationOpen='false';const header=$('operatorConversationHeader'),content=$('operatorConversationContent');$('chatText')?._dialogCacheDraftController?.abort();if(!preserveConversation){if(header)header.innerHTML=`<div class="operator-conversation-empty">${t('chooseDialog')}</div>`;if(content)content.innerHTML=`<div class="operator-conversation-placeholder">${t('chooseDialog')}</div>`;}if($('operatorRows')&&!preserveRows)renderRows();}
  let notificationRouteHandled=false;
  function notificationDialogRoute(){
    try{
      const query=new URLSearchParams(window.location.search);
      if(query.get('view')!=='dialogs'||query.get('open_dialog')!=='1'||query.get('provider')!=='connect')return null;
      const lead=query.get('lead_id')||'',channel=query.get('channel_id')||'',conversation=query.get('conversation_id')||'';
      if(!/^\d{1,20}$/.test(lead)||!/^[0-9a-f-]{36}$/i.test(channel)||!conversation||conversation.length>220||/[\u0000-\u001f\u007f]/.test(conversation))return null;
      const anchor=query.get('source_message_id')||'';if(anchor&&!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(anchor))return null;
      return {provider:'connect',lead_id:Number(lead),channel_id:channel,conversation_id:conversation,...(anchor?{source_message_id:anchor}:{})};
    }catch{return null;}
  }
  function clearNotificationDialogRoute(){
    try{const url=new URL(window.location.href);for(const key of ['open_dialog','provider','lead_id','channel_id','conversation_id','source_message_id'])url.searchParams.delete(key);window.history.replaceState(window.history.state,'',url.pathname+url.search+url.hash);}catch{}
  }
  function profileChanged(data){
    unreadProjectionSuspended=false;
    if($('operatorDialogs'))$('operatorDialogs').style.visibility='';
    const next=data.member||null,changed=identity(next)!==identity(member)||JSON.stringify(next?.permissions)!==JSON.stringify(member?.permissions)||next?.role!==member?.role||next?.active!==member?.active||next?.department_id!==member?.department_id||JSON.stringify(data.capabilities)!==JSON.stringify(capabilities)||JSON.stringify(data.role_permissions)!==permissionScope;
    if(changed){unreadTab=false;listedDialogueSources.clear();forgetDialogList();navigationSerial++;if(commentsSession)closeComments();instagramCommentUnread=0;instagramCommentReadThrough=0;nativeListCount=0;window.tenantZernioTrial?.reset();setTikTokUnread(0);}
    permissionScope=JSON.stringify(data.role_permissions);
    member=next;capabilities=data.capabilities||{};loadSoundPreference();
    if(changed){stopMessageUpdates();messageRevision='';companyRevision='';mergeRequests.clear();closeDuplicateSearch(true);avatarRetryAfter.clear();}syncDuplicateButton();
if(changed){colleagueChoicesFlight=null;if($('operatorColleague')){$('operatorColleagueLabel').remove();$('operatorAgent').disabled=false;$('operatorState').disabled=false;}selectedSources=[];filterPreferencesLoaded=false;filterPreferencesFlight=null;filterSaveQueue=Promise.resolve();if($('operatorState'))$('operatorState').value='';if($('operatorFilterSaveStatus'))$('operatorFilterSaveStatus').textContent='';if($('operatorLifecycle'))$('operatorLifecycle').value='all';rememberOwnerOverviewMode();completeAllNotice('');viewReturnDialog=null;viewReturnDialogOwner='';pendingCopilotRequests.clear();lifecycleRequests.clear();lifecycleListStates.clear();dialogPageCache.clear();clearDialogPreviewCache();selectedDialog=null;selectedDialogOwner='';readMarkers.clear();readInFlight.clear();clearContactLookups();avatarAttempts.clear();avatarReady.clear();avatarQueue.length=0;listFlight=null;lastListKey='';lastListAt=0;stopAutoRefresh();latestMessageIds.clear();hasInitialDialogSnapshot=false;lastDialogSnapshotAt=0;epoch++;listRevision++;closeDialog(false);helperDrafts.clear();caseLinkKey='';rows=[];nextOffset=null;badge(0);if($('operatorRows'))$('operatorRows').innerHTML='';if($('operatorConversationContent'))$('operatorConversationContent').innerHTML=`<div class="operator-conversation-placeholder">${t('chooseDialog')}</div>`;if($('operatorChannel')){$('operatorChannel').value='';$('operatorAgent').value='';setOptions('operatorChannel',[],'allChannels');setOptions('operatorAgent',[],'allAgents');}}
    if(hasRight('dialogs')){refresh(false,true);scheduleAutoRefresh();const fromNotification=notificationDialogRoute();if(fromNotification){if(!notificationRouteHandled){notificationRouteHandled=true;const version=epoch,owner=identity(member);setTimeout(()=>{if(version!==epoch||owner!==identity(member)||!hasRight('dialogs')){notificationRouteHandled=false;return;}mobileRestoreFence={owner,key:dialogKey(fromNotification)};clearNotificationDialogRoute();void openDialog(fromNotification,false,'',{keepGroupSource:true});},0);}return;}if(!changed&&pendingDialogRoute)void openDialog(pendingDialogRoute);if(openLocationCaseLink())return;const route=history.state?.view==='dialogs'&&history.state?.operatorDialogOwner===identity(member)&&new URLSearchParams(location.search).get('view')==='dialogs'?history.state.operatorDialog:null;if(route?.channel_id&&route?.conversation_id&&!currentDialog&&!pendingDialogRoute&&!caseLinkPending){const version=epoch,revision=openRevision;setTimeout(()=>{if(version===epoch&&revision===openRevision&&!currentDialog&&!pendingDialogRoute&&!caseLinkPending&&hasRight('dialogs')&&$('view-dialogs')?.classList.contains('active'))openDialog(route,true);},0);}}else stopAutoRefresh();
  }
  window.addEventListener('storage',event=>{if(event.key===soundPrefKey())loadSoundPreference();if(event.key===readSyncKey()&&!document.hidden&&$('view-dialogs')?.classList.contains('active'))void refresh();});
  document.addEventListener('tenant-auth-pending',()=>{unreadProjectionSuspended=true;paintUnreadTabCount();navigationSerial++;cancelDialogHistoryRead();cancelIntent();stopMessageUpdates();if(currentDialog?.colleague_read_only)closeDialog(false,true);mergeRequests.clear();stopRowContacts();closeDuplicateSearch(true);if(currentDialog?.archive_read_only&&member?.role!=='owner')paintArchiveCompany(null);});
  document.addEventListener('tenant-profile',event=>{profileChanged(event.detail);restoreDialogCompany();scheduleMessageUpdates();});
  document.addEventListener('tenant-auth-invalid',()=>profileChanged({}));
  window.addEventListener('offline',stopMessageUpdates);
  window.addEventListener('online',()=>{
    stopMessageUpdates();
    if(!canWatchMessages())return;
    if(serverWindows||suspendedRoute){resumeSuspended();void refresh(false,false,{listOnly:true});}
    if(messageRevision)scheduleMessageUpdates(0);
    else void refresh(false,false,{revalidateSelected:true});
  });
  for(const name of ['tenant-view','visibilitychange'])document.addEventListener(name,()=>scheduleGroupWorkRefresh());
  for(const name of ['tenant-view','visibilitychange','tenant-dialog-reauthorized'])document.addEventListener(name,()=>scheduleMessageUpdates());
  document.addEventListener('tenant-chat-close',stopGroupWorkRefresh);
  for(const event of ['tenant-chat-render','tenant-chat-close','tenant-auth-invalid','tenant-auth-pending','tenant-view'])document.addEventListener(event,()=>{document.querySelectorAll('audio[data-test-call-audio]').forEach(audio=>{audio.pause();audio.removeAttribute('src');audio.load();});});
  document.addEventListener('tenant-auth-pending',()=>{if(caseLinkPending){cancelCaseLink();caseLinkKey='';}listFlight=null;listRevision++;lastListAt=0;if($('operatorDialogs'))$('operatorDialogs').style.visibility='hidden';});
  document.addEventListener('tenant-view',event=>{if(event.detail.view==='dialogs'){restoreDialogCompany();refresh(false,true);scheduleAutoRefresh();}else{cancelDialogHistoryRead();if(currentDialog?.colleague_read_only)closeDialog(false,true);closeDuplicateSearch(true);closeDialogDiagnostics(false);stopRowContacts();if(currentDialog?.archive_read_only&&member?.role!=='owner')paintArchiveCompany(null);if(currentDialog&&$('operatorWorkspace')?.dataset.selected==='true'&&selectedDialogOwner===identity(member)){viewReturnDialog={...currentDialog};viewReturnDialogOwner=identity(member);}if($('operatorCopilot')&&!$('operatorCopilot').hidden)closeCopilotPanel(true);scheduleAutoRefresh();cancelCaseLink();if(pendingDialogRoute||$('operatorTransferConfirmation'))closeDialog(false,true);}});
  document.addEventListener('tenant-dialog-refresh-failed',()=>{if(displayedListScope)concealDialogList();});
  document.addEventListener('tenant-dialog-reauthorized',()=>{
    // Reauthorize a concealed list. A visible list can keep its usual update
    // schedule while the selected conversation proves its own access.
    const needsList=!displayedListScope||listConcealed||displayedListSelection!==listSelection();
    if(needsList)listFlight=null;
    if(resumeSuspended()){
      if(needsList)void refresh(false,false,{listOnly:true,keepPages:true,tabReturn:true});
    }else{
      const pending=pendingDialogRoute;
      if(pending)void openDialog(pending,true,'',{revalidateAccess:true});
      if(needsList)void refresh(false,false,{revalidateSelected:!pending,keepPages:true,tabReturn:true});
      else if(!pending&&currentDialog){
        const access=separateFor(currentDialog);
        if(access){access.resume();resumeSuspended();}
        else if(activeReadWindow){armReadWindow(currentDialog,activeReadWindow);}
        else void openDialog(currentDialog,true,'',{revalidateAccess:true});
      }
    }
    scheduleAutoRefresh();
  });
  document.addEventListener('visibilitychange',()=>{
    if($('operatorRows'))hydrateRowContacts();
    if(document.hidden&&listFlight){
      listRevision++;listFlight=null;
      $('operatorRows')?.setAttribute('aria-busy','false');
      setSearchLoading(false);
    }
    if(document.hidden){if(window.Notification?.permission==='granted')scheduleAutoRefresh();else stopAutoRefresh();}
    else if(embeddedConversation)void refreshEmbeddedConversation();
    else if(!window.tenantRequestCoordinator){refresh();scheduleAutoRefresh();if($('view-dialogs')?.classList.contains('active'))void markDialogReadIfVisible(currentPage);}
  });
  window.addEventListener('focus',()=>{scheduleGroupWorkRefresh();updateBrowserNoticeButton();if(embeddedConversation)void refreshEmbeddedConversation();else if(!document.hidden&&!window.tenantRequestCoordinator)void markDialogReadIfVisible(currentPage);});
  window.addEventListener('beforeunload',stopAutoRefresh);
  window.addEventListener('beforeunload',stopMessageUpdates);
  window.addEventListener('popstate',event=>{
    navigationSerial++;helperHistoryClosing=false;
    if(document.querySelector('.operator-photo-viewer'))return;
    if(dismissDialogLayer(event.state))return;
    if(!event.state?.operatorHelper&&$('operatorCopilot')&&!$('operatorCopilot').hidden)closeCopilotPanel(true);
    cancelCaseLink();
    const state=event.state,owner=identity(member),workspace=$('operatorWorkspace');
    const publication=state?.view==='dialogs'&&state.operatorPublicationOwner===owner?state.operatorPublication:null;
    const publicationList=state?.operatorPublicationListOwner===owner?state.operatorPublicationList:null;
    if(publicationList&&state?.view==='dialogs'&&hasRight('dialogs')&&['instagram','tiktok'].includes(publicationList)&&!state.operatorDialog&&!commentsSession){
      if(nativeDialog()||currentDialog||pendingDialogRoute)closeDialog(true,true);
      openComments(publicationList,$('operatorInboxModes')?.querySelector('[data-inbox-tab="'+publicationList+'"]'));
    }
    if(commentsSession&&workspace?.dataset.publicationOpen&&(!publication||publication.provider!==commentsSession.provider))commentsSession.hideThread();
    if(publication&&hasRight('dialogs')&&['instagram','tiktok'].includes(publication.provider)){
      if(commentsSession?.provider!==publication.provider)openComments(publication.provider,$('operatorInboxModes')?.querySelector('[data-inbox-tab="'+publication.provider+'"]'));
      commentsSession?.restoreThread(publication.provider,publication.key);
      return;
    }
    const native=nativeDialog();
    const route=(state?.operatorDialogOwner===owner?state.operatorDialog:null)||(!native&&state?.view==='dialogs'&&viewReturnDialogOwner===owner?viewReturnDialog:null);
    if(state?.view==='dialogs'&&route&&hasRight('dialogs')){
      viewReturnDialog=null;viewReturnDialogOwner='';
      const opened=native||currentDialog;
      if(!sameDialog(opened,route)||(native&&opened.source_revision!==route.source_revision)||workspace?.dataset.selected!=='true')void openDialog(route,true);
    }else if(native||currentDialog||pendingDialogRoute||$('operatorTransferConfirmation')){
      if(state?.view==='dialogs'&&owner&&member?.active===true&&window.matchMedia?.('(max-width:900px)').matches){
        clearTimeout(mobileWorkTimer);mobileWorkTimer=0;
        void window.tenantDialogOnlineCache?.saveWork(member.tenant_id,member.telegram_id,{view:'dialogs',dialog:null});
      }
      viewReturnDialog=null;viewReturnDialogOwner='';
      closeDialog(true,true);
    }
    const query=new URLSearchParams(location.search),linkKey=[query.get('case_id')||'',query.get('message_id')||'',query.get('review_run_id')||'',query.get('case_version')||''].join(':');
    if(!state?.operatorCaseHandled||state.operatorCaseHandled!==linkKey)openLocationCaseLink();
  });
  document.addEventListener('tenant-language',()=>{renderSourceBar();syncDuplicateButton();closeDuplicateSearch(true);updateSoundButton();updateBrowserNoticeButton();if($('operatorRows')){setStates();setQueueModes();refresh();}if(currentDialog&&currentPage){const diagnosticsOpen=$('operatorDiagnosticsModal')&&!$('operatorDiagnosticsModal').hidden,settingsOpen=$('operatorGroupSettingsModal')&&!$('operatorGroupSettingsModal').hidden;renderDialog(currentPage);if(diagnosticsOpen)openDialogDiagnostics(currentDialog);if(settingsOpen)openGroupSettings(currentDialog);}});
  document.addEventListener('keydown',event=>{if(event.key==='Tab'&&$('operatorCopilot')&&!$('operatorCopilot').hidden&&window.matchMedia?.('(max-width: 900px)').matches){const nodes=[...$('operatorCopilot').querySelectorAll('button,input,select,textarea,summary,a[href]')].filter(node=>!node.disabled&&node.getClientRects().length);if(nodes.length){const first=nodes[0],last=nodes[nodes.length-1];if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}}}if(event.key!=='Escape'||document.querySelector('#nativeContactModal.show,#nativeEntityCard[data-contacts-directory-owner].show'))return;if($('operatorCopilot')&&!$('operatorCopilot').hidden){$('operatorCopilotClose')?.click();return;}if($('operatorGroupSettingsModal')&&!$('operatorGroupSettingsModal').hidden){closeGroupSettings();return;}if($('operatorDiagnosticsModal')&&!$('operatorDiagnosticsModal').hidden){closeDialogDiagnostics();return;}if(currentDialog||caseLinkPending||window.tenantZernioTrial?.hasActiveChat()||$('operatorTransferConfirmation'))closeDialog();});
  let caseLinkKey='';
  const caseLinkText=key=>({opening:{ru:'Открываем исходный диалог кейса…',az:'Halın ilkin dialoqu açılır…',en:'Opening the case conversation…'},invalid:{ru:'Ссылка на кейс неполная или некорректна.',az:'Hal keçidi natamam və ya yanlışdır.',en:'The case link is incomplete or invalid.'},unavailable:{ru:'Исходное сообщение кейса недоступно или у вас нет доступа к нему.',az:'Halın ilkin mesajı əlçatan deyil və ya ona girişiniz yoxdur.',en:'The original case message is unavailable or you do not have access to it.'}}[key]?.[i18n.language]||'The case conversation is unavailable.');
  const uuid=value=>/^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(String(value||''));
  function cancelCaseLink(){caseLinkRevision++;caseLinkPending=false;}
  async function resolveCaseLink(resolve,locationKey=''){
    closeDialog(false);
    window.tenantAppNavigate?.('dialogs',false);
    const revision=++caseLinkRevision,version=epoch;
    const current=()=>revision===caseLinkRevision&&version===epoch&&hasRight('dialogs');
    caseLinkPending=true;notice(caseLinkText('opening'));
    try{
      const route=await resolve();
      if(!current())return false;
      caseLinkPending=false;
      window.tenantAppNavigate?.('dialogs',false);
      await openDialog(route,false,locationKey,{userOpened:true});
      return true;
    }catch(error){
      if(!current())return false;
      caseLinkPending=false;
      notice(error?.message||caseLinkText('unavailable'));
      document.dispatchEvent(new CustomEvent('tenant-learning-deep-link-error',{detail:{message:error?.message||caseLinkText('unavailable')}}));
      return false;
    }finally{if(revision===caseLinkRevision)caseLinkPending=false;}
  }
  async function openCaseLink(data,locationKey=''){
    if(!hasRight('dialogs')){notice(t('noAccess'));return false;}
    const caseId=String(data?.case_id||''),messageId=String(data?.message_id||''),reviewId=data?.review_run_id?String(data.review_run_id):'',version=data?.expected_version;
    if(!uuid(caseId)||(messageId&&!uuid(messageId))||(reviewId&&!uuid(reviewId))){cancelCaseLink();notice(caseLinkText('invalid'));return false;}
    return resolveCaseLink(async()=>{
      const query=new URLSearchParams({expected_tenant_id:String(member?.tenant_id||''),expected_user_id:String(member?.telegram_id||'')});
      if(messageId)query.set('message_id',messageId);
      if(reviewId)query.set('review_run_id',reviewId);
      if(Number.isInteger(version)&&version>0)query.set('expected_version',String(version));
      const resolved=(await rawApi(endpoint+'knowledge-candidates/'+encodeURIComponent(caseId)+'/conversation?'+query)).result;
      if(!resolved?.route||String(resolved.case_id)!==caseId||!uuid(resolved.message_id)||(messageId&&String(resolved.message_id)!==messageId))throw Error(caseLinkText('unavailable'));
      return {...resolved.route,source_message_id:resolved.message_id,...(Number.isInteger(version)&&version>0?{case_attachment:{case_id:caseId,message_id:messageId,version}}:{})};
    },locationKey);
  }
  async function openLearningReviewLink(data,locationKey=''){
    if(!hasRight('dialogs')){notice(t('noAccess'));return false;}
    const reviewId=String(data?.review_run_id||''),messageId=String(data?.message_id||'');
    if(!uuid(reviewId)||!uuid(messageId)){cancelCaseLink();notice(caseLinkText('invalid'));return false;}
    return resolveCaseLink(async()=>{
      const resolved=(await rawApi(endpoint+'administrator/approvals?'+new URLSearchParams({review_run_id:reviewId}))).result;
      if(!resolved?.route||String(resolved.source_message_id)!==messageId)throw Error(caseLinkText('unavailable'));
      return {...resolved.route,source_message_id:resolved.source_message_id};
    },locationKey);
  }
  function consumeCaseLocation(key){
    const url=new URL(location.href),q=url.searchParams;
    if([q.get('case_id')||'',q.get('message_id')||'',q.get('review_run_id')||'',q.get('case_version')||''].join(':')!==key)return;
    for(const name of ['case_id','message_id','review_run_id','case_version'])q.delete(name);
    history.replaceState(history.state,'',url.pathname+url.search+url.hash);
    caseLinkKey='';
  }
  function openLocationCaseLink(){
    let query;try{query=new URLSearchParams(location.search);}catch{return;}
    const caseId=query.get('case_id'),messageId=query.get('message_id'),reviewId=query.get('review_run_id')||'',caseVersion=query.get('case_version');
    if(!caseId&&!messageId&&!reviewId){caseLinkKey='';return;}
    if(caseVersion&&(!/^[1-9]\d*$/.test(caseVersion)||!Number.isSafeInteger(Number(caseVersion))||!caseId||!messageId||reviewId)){notice(caseLinkText('invalid'));return true;}
    const key=[caseId||'',messageId||'',reviewId,caseVersion||''].join(':');
    if(key===caseLinkKey)return true;caseLinkKey=key;
    if(caseId)void openCaseLink({case_id:caseId,message_id:messageId,review_run_id:reviewId,...(caseVersion&&/^[1-9]\d*$/.test(caseVersion)?{expected_version:Number(caseVersion)}:{})},key);
    else void openLearningReviewLink({review_run_id:reviewId,message_id:messageId},key);
    history.replaceState({...history.state,operatorCaseHandled:key},'');
    return true;
  }
  function showReplyContext(){
    if(!hasRight('dialogs')||!currentDialog||!currentPage||!$('view-dialogs')?.classList.contains('active'))return false;
    const panel=$('operatorCopilot');if(!panel)return false;
    const mobile=!!window.matchMedia?.('(max-width: 900px)').matches;panel.hidden=false;
    if($('operatorCopilotBackdrop'))$('operatorCopilotBackdrop').hidden=!mobile;
    if($('operatorDialogBody'))$('operatorDialogBody').dataset.copilotOpen=String(mobile);
    $('operatorCopilotToggle')?.setAttribute('aria-expanded','true');syncMobileViewport();return true;
  }
  function updateCustomerVoiceDelivery(id,state){
    if(!['sent','delivered','read','failed','unknown'].includes(state)||!currentDialog||!currentPage)return;
    const message=(currentPage.messages||[]).find(row=>String(row.id)===String(id)&&row.customer_voice_status===true);
    if(!message)return;message.delivery_state=state;
    const article=[...document.querySelectorAll('#chatRows [data-message-id]')].find(node=>node.dataset.messageId===String(id));
    const footer=article?.querySelector('[data-message-footer-actions]');if(footer)footer.innerHTML=deliveryMarkup(message)+copyControlMarkup(message);
  }
  function appendNativeProfile(host,provider,handle){
    if(!host||typeof handle!=='string')return;
    const profile=provider==='instagram'&&/^[A-Za-z0-9_][A-Za-z0-9._]{0,29}$/.test(handle)
      ?'https://www.instagram.com/'+handle+'/'
      :provider==='tiktok'&&/^[A-Za-z0-9_][A-Za-z0-9._]{0,63}$/.test(handle)
      ?'https://www.tiktok.com/@'+handle:null;
    if(!profile)return;
    const network=provider==='instagram'?'Instagram':'TikTok';
    const label={ru:'Открыть профиль в ',az:'Profili aç: ',en:'Open profile on '}[i18n.language]||'Open profile on ';
    const line=document.createElement('div');line.className='operator-client-panel-row';
    const link=document.createElement('a');link.href=profile;link.target='_blank';link.rel='noopener noreferrer';link.textContent=label+network+' · @'+handle;
    line.append(link);host.append(line);return link;
  }
  window.tenantOperator={bindPublicCommentMenu,bindPublicCommentReply,registerDialogLayer,rememberDialogHistory,appendNativeProfile,canCreateSupport,lifecycleText,composerContents,companyPanelFrame,companyPanelButton,headerActionMenu,dialogRowContent,patchDialogRow,sortDialogRows,cardLifecycleBadge,formatDialogListTime,messageMarkup,attachmentLabel,decorateLifecycleAction,placeOperatorEvents,bindHistoryMessages,syncMessageDays,updateVisibleHistoryDay,renderHistoryHeader,openDialog,openBellConversation,openManualCaseCreate,showReplyContext,openCaseLink,openLearningReviewLink,openLocationCaseLink,closeDialog,changeState,refresh,refreshSentAttachment:refreshSentMessage,hasRight,updateCustomerVoiceDelivery,mountConversation,parkConversation,inDialogsView,setTikTokUnread,setZernioListCount,setInstagramListCount,soundTikTokIncoming,alertTikTokIncoming,setInstagramUnread,setInstagramCommentUnread,soundInstagramIncoming,get resolvingCaseLink(){return caseLinkPending},get dialogRevision(){return openRevision},get member(){return member},get currentDialog(){return currentDialog?{...currentDialog}:null}};
  if(window.tenantProfileSnapshot){profileChanged(window.tenantProfileSnapshot);scheduleMessageUpdates();}else fetch(window.TENANT_AI_AGENTS_CONFIG?.profileUrl||'/api/platform/me',{credentials:'same-origin',cache:'no-store'}).then(r=>r.ok?r.json():null).then(data=>{if(!member&&data?.member){profileChanged(data);scheduleMessageUpdates();}}).catch(()=>{});
document.addEventListener('click',event=>{if(event.target?.closest?.('#operatorNotificationToggle'))void requestBrowserNoticePermission();if(event.target?.closest?.('#operatorSoundToggle'))void (async()=>{if(!soundEnabled){soundEnabled=true;await unlockMessageSound();}else if(!soundUnlocked){await unlockMessageSound();}else soundEnabled=false;try{localStorage.setItem(soundPrefKey(),soundEnabled?'on':'off');}catch{}updateSoundButton();})();});document.addEventListener('tenant-view',()=>{if(document.getElementById('view-profile')?.classList.contains('active')){loadSoundPreference();updateBrowserNoticeButton();}});})();


