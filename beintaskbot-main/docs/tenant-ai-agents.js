/* Tenant AI Agents console; every mutation is same-origin and re-authorized server-side. */
(()=>{
 const $=id=>document?.getElementById(id), esc=s=>String(s??'').replace(/[&<>\x27"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"\x27":'&#39;','"':'&quot;'}[c]));
 const t=(key,params)=>window.tenantI18n?.t(key,params)||key;
 const modeKeys={automatic:'agentModeAutomatic',review:'agentModeReview',manual:'agentModeManual'};
 const agentModeLabel=mode=>t(modeKeys[mode]||modeKeys.manual);
 function updateModeHelp(){
   const select=$('aiAgentMode'),help=$('aiAgentModeHelp');
   if(!select||!help)return;
   help.dataset.i18n=(modeKeys[select.value]||modeKeys.manual)+'Help';
   help.textContent=t(help.dataset.i18n);
 }

 const modelBudgetLabel=row=>row?.company_budget_supported===false
   ? ' · '+({ru:'нет тарифа для общего лимита',az:'ümumi limit üçün tarif yoxdur',en:'no company-budget rate'})[window.tenantI18n?.language||'az']
   : '';
 let aiLoad=null,aiLoadState="idle",profileScope="",aiAllowed=false,aiLoadedAt=0;
 const agentsVisible=()=>!!$('view-ai_agents')?.classList.contains('active')||!$('view-ai_agents');
 let aiEpoch=0,aiReady=false,effectiveCompanyMode='manual',simulationConfig=null;
	let agentTriggers=[],triggerPage=1,triggerPageSize=10,triggerLoadEpoch=0;
 let agentSave=null;
 let knowledgeSaveBusy=false,knowledgeLoadRevision=0,knowledgeEditorRevision=0,knowledgeDraftScope="";
 const knowledgeDrafts=new Map(),knowledgeRejections=new Map();
 let profile=null, settings=null, agents=[], selected=null, selectedTrigger=null, agentOptions={pipelines:[],stages:[],channels:[],models:[]};
 const uiConfig=window.TENANT_AI_AGENTS_CONFIG||{};
 const endpoint=uiConfig.endpoint||'/api/platform/ai/';
 function installOverview(){
  const page=$('view-ai_agents'),noticeEl=$('aiAgentsNotice');if(!page||!noticeEl||$('aiAgentsOverview'))return;
  const card=document.createElement('article');card.id='aiAgentsOverview';
  card.innerHTML=`<header class="ai-overview-header"><div><h1>AI Agents</h1><p data-i18n="agentsHint">${t('agentsHint')}</p></div><div class="ai-overview-actions"><button type="button" class="outline" data-ai-overview-back hidden></button><button type="button" class="outline" data-ai-overview-create>${t('createAgent')}</button><button type="button" class="outline" data-ai-overview-settings>${t('companySettings')}</button><button type="button" class="outline" data-ai-overview-state data-i18n="aiState">${t('aiState')}</button></div></header><h2 data-i18n="agentsTitle">${t('agentsTitle')}</h2><div id="aiOverviewAgents"></div>`;
  const style=document.createElement('style');style.textContent=`#aiAgentsOverview{margin:0 0 16px;padding:22px 24px;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:17px;box-shadow:0 10px 32px #00000014}#aiAgentsOverview .ai-overview-header{display:flex;align-items:flex-start;justify-content:space-between;gap:16px}#aiAgentsOverview h1{font-size:23px;line-height:1.25;letter-spacing:-.45px;margin:0;color:var(--ink)}#aiAgentsOverview .ai-overview-header p{color:var(--muted);margin:5px 0 0;font-size:14px}#aiAgentsOverview .ai-overview-actions{display:flex;align-items:center;gap:10px}#aiOverviewStatus{display:inline-flex;align-items:center;min-height:26px;padding:4px 10px;border:0;border-radius:99px;background:#fff2d9;color:#8a5a00;font-size:12px;font-weight:700;white-space:nowrap}#aiOverviewStatus[data-state=active]{background:#dff7e8;color:#11733b}#aiOverviewStatus[data-state=off]{background:#edf0ef;color:#68736f}#aiOverviewStatus[data-state=emergency]{background:#fee4e2;color:#a4231a}#aiOverviewStatus:hover{filter:brightness(.96)}#aiAgentsOverview .ai-overview-agent{display:flex;align-items:center;gap:12px;margin:23px 0 18px;padding:0 0 19px;border-bottom:1px solid var(--line);min-width:0}#aiAgentsOverview .ai-overview-avatar{width:46px;height:46px;display:grid;place-items:center;flex:none;border-radius:12px;background:var(--paper);color:var(--ink)}#aiAgentsOverview .ai-overview-avatar svg{width:23px;height:23px}#aiAgentsOverview .ai-overview-agent-copy{min-width:0;display:grid;gap:3px}#aiAgentsOverview .ai-overview-agent-copy strong{font-size:17px;color:var(--ink);overflow-wrap:anywhere}#aiAgentsOverview .ai-overview-agent-copy span{font-size:13px;color:var(--muted)}#aiAgentsOverview .ai-overview-facts{display:grid;gap:10px;margin-bottom:22px}#aiAgentsOverview .ai-overview-facts>div{display:flex;justify-content:space-between;align-items:center;gap:14px;color:var(--ink)}#aiAgentsOverview .ai-overview-facts b{font-size:14px;text-align:right;overflow-wrap:anywhere}#aiAgentsOverview #aiOverviewAutoReplies{color:var(--muted)}#aiAgentsOverview #aiOverviewAutoReplies[data-enabled=true]{color:#159447}#aiAgentsOverview .ai-overview-tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}#aiAgentsOverview .ai-overview-tiles button{min-width:0;min-height:104px;padding:14px 15px;display:grid;align-content:start;justify-items:start;gap:5px;text-align:left;background:var(--card);border:1px solid var(--line);border-radius:13px;color:var(--ink);transition:border-color .15s,background .15s}#aiAgentsOverview .ai-overview-tiles button:hover,#aiAgentsOverview .ai-overview-tiles button:focus-visible{background:var(--paper);border-color:var(--brand);outline:none}#aiAgentsOverview .ai-overview-tiles svg{width:20px;height:20px;margin-bottom:3px;color:var(--muted)}#aiAgentsOverview .ai-overview-tiles strong{font-size:14px}#aiAgentsOverview .ai-overview-tiles small{color:var(--muted);font-size:12px}#aiAgentsOverview [data-ai-overview-refresh]:empty{display:none}.ai-agents-modal{position:fixed;inset:0;z-index:16000;display:grid;place-items:center;padding:clamp(12px,3vw,28px)}.ai-agents-modal[hidden]{display:none!important}.ai-agents-modal-backdrop{position:absolute;inset:0;background:#071d1688;backdrop-filter:blur(3px)}.ai-agents-dialog{position:relative;z-index:1;width:min(760px,100%);max-height:min(88vh,900px);display:flex;flex-direction:column;overflow:hidden;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:18px;box-shadow:0 24px 80px #0005}.ai-agents-dialog-head{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:18px 22px;border-bottom:1px solid var(--line)}.ai-agents-dialog-head h2{margin:0;font-size:19px}.ai-agents-dialog-body{overflow:auto;padding:18px 22px}.ai-agents-dialog-body>.panel{margin:0!important}.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane] .ai-editor-heading{display:none}.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane] [data-ai-editor-section]{display:none!important}.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=behavior] [data-ai-editor-section=behavior],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=behavior] [data-ai-editor-section=safety],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=knowledge] [data-ai-editor-section=knowledge],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=triggers] [data-ai-editor-section=triggers],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane="follow-ups"] [data-ai-editor-section="follow-ups"],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=dialogs] [data-ai-editor-section=dialogs]{display:block!important}.ai-agents-dialog-body #aiAgentEditor hr{display:none}@media(max-width:560px){#aiAgentsOverview{padding:18px 15px}#aiAgentsOverview .ai-overview-header p{font-size:12px}#aiAgentsOverview .ai-overview-actions{align-items:flex-end;flex-direction:column;gap:6px}#aiAgentsOverview .ai-overview-agent-copy span{line-height:1.35}#aiAgentsOverview .ai-overview-facts>div{align-items:flex-start}#aiAgentsOverview .ai-overview-tiles{grid-template-columns:1fr 1fr;gap:8px}#aiAgentsOverview .ai-overview-tiles button{min-height:100px;padding:12px 10px}.ai-agents-dialog{max-height:94vh}.ai-agents-dialog-head{padding:15px 16px}.ai-agents-dialog-body{padding:15px 16px}}`;
  style.textContent+=`.ai-editor-tabs{display:flex;gap:4px;padding:4px;margin:0 0 18px;background:var(--paper);border:1px solid var(--line);border-radius:12px}.ai-editor-tabs button{flex:1;padding:9px 12px;border:0;border-radius:8px;background:transparent;color:var(--muted);font:inherit;font-weight:700;cursor:pointer;transition:.16s}.ai-editor-tabs button:hover{color:var(--ink)}.ai-editor-tabs button.is-active{background:var(--card);color:var(--ink);box-shadow:0 1px 5px #00000018}.ai-agent-pane label{display:grid;gap:7px;margin:0 0 15px;color:var(--ink);font-weight:700}.ai-agent-pane input:not([type=checkbox]),.ai-agent-pane select,.ai-agent-pane textarea{box-sizing:border-box;width:100%;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:10px;padding:10px 11px;font:inherit}.ai-agent-pane select[multiple]{min-height:128px;padding:6px}.ai-agent-pane select[multiple] option{padding:7px;border-radius:6px}.ai-agent-pane small{font-weight:400;color:var(--muted);line-height:1.35}.ai-switch-row{grid-template-columns:auto 1fr;align-items:start;cursor:pointer;padding:12px;border:1px solid var(--line);border-radius:11px;background:var(--paper)}.ai-switch-row input{margin-top:3px;accent-color:var(--brand)}.ai-switch-row span{display:grid;gap:3px}.ai-scope{margin:18px 0;padding:15px;border:1px solid var(--line);border-radius:12px;background:var(--paper)}.ai-scope>div:first-child{display:grid;gap:4px;margin-bottom:10px}.ai-scope-selected{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px;min-height:20px}.ai-scope-selected small{padding:3px 0}.ai-selected-chip{display:inline-flex;align-items:center;gap:5px;padding:4px 8px;border:1px solid color-mix(in srgb,var(--brand) 26%,var(--line));border-radius:999px;background:var(--card);color:var(--ink);font:12px inherit;cursor:pointer}.ai-selected-chip:hover{border-color:var(--brand);color:var(--brand)}.ai-selected-chip span{font-size:16px;line-height:10px}.ai-editor-footer{display:flex;gap:9px;justify-content:flex-end;margin-top:22px;padding-top:16px;border-top:1px solid var(--line)}.ai-editor-footer button{min-width:128px}`;
  style.textContent+=`.ai-editor-section-nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:0 0 18px}.ai-editor-section-nav button{min-width:0;display:grid;gap:3px;padding:12px 13px;text-align:left;border:1px solid var(--line);border-radius:12px;background:var(--paper);color:var(--ink);font:inherit;cursor:pointer}.ai-editor-section-nav button:hover,.ai-editor-section-nav button:focus-visible{border-color:var(--brand);outline:none}.ai-editor-section-nav button.is-active{background:var(--card);border-color:var(--brand);box-shadow:0 1px 6px #00000018}.ai-editor-section-nav b{font-size:13px}.ai-editor-section-nav small{color:var(--muted);font-size:12px;line-height:1.3}.ai-agent-section>h3{margin:0 0 5px;color:var(--ink);font-size:18px}.ai-agent-section>h4{margin:20px 0 9px;color:var(--ink);font-size:14px}.ai-mode-explainer,.ai-info-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px;margin:15px 0}.ai-mode-explainer>div,.ai-info-card{display:grid;gap:4px;padding:11px 12px;border:1px solid var(--line);border-radius:10px;background:var(--paper)}.ai-mode-explainer b,.ai-info-card b{font-size:13px}.ai-mode-explainer small,.ai-info-card small{color:var(--muted);line-height:1.35}.ai-effective-status{min-height:1.35em;margin:12px 0;color:var(--muted);font-size:13px;line-height:1.4}.ai-effective-status[data-state=good]{color:#137442}.ai-effective-status[data-state=warn]{color:#8a5a00}.ai-effective-status[data-state=blocked]{color:#a4231a}.ai-schedule-fields{margin-top:14px}.ai-weekdays{display:flex;flex-wrap:wrap;gap:8px 12px;margin:0 0 15px;padding:11px 12px;border:1px solid var(--line);border-radius:10px}.ai-weekdays legend{padding:0 4px;color:var(--muted);font-size:13px}.ai-weekdays label{display:flex;align-items:center;gap:5px;margin:0;font-size:13px}.ai-weekdays input{accent-color:var(--brand)}.ai-dialog-legend{display:flex;flex-wrap:wrap;gap:7px;margin:12px 0 18px}.ai-dialog-legend span,.ai-dialog-state{display:inline-flex;align-items:center;padding:4px 8px;border-radius:999px;background:var(--paper);color:var(--muted);font-size:12px;font-weight:700}.ai-dialog-state[data-state=active]{background:#dff7e8;color:#137442}.ai-dialog-state[data-state=human]{background:#fff2d9;color:#8a5a00}.ai-dialog-state[data-state=paused]{background:#edf0ef;color:#5d6864}.ai-dialog-actions,.ai-agent-chat-toggle{display:flex;flex-wrap:wrap;gap:7px;justify-content:flex-end}.ai-agent-chat-toggle{align-items:center;margin-top:7px}.ai-agent-chat-state{display:inline-flex;align-items:center;padding:4px 8px;border-radius:999px;background:var(--paper);color:var(--muted);font-size:12px;font-weight:700}.ai-agent-chat-state.is-active{background:#dff7e8;color:#137442}.ai-agent-chat-state.is-human{background:#fff2d9;color:#8a5a00}.ai-agent-chat-toggle-button{min-height:32px;padding:6px 10px;border-radius:9px;font:inherit;font-size:12px;font-weight:700}.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane] [data-ai-editor-section]{display:none!important}.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=basics] [data-ai-editor-section=basics],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=advanced] [data-ai-editor-section=advanced],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=schedule] [data-ai-editor-section=schedule],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=stopping] [data-ai-editor-section=stopping],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=knowledge] [data-ai-editor-section=knowledge],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=triggers] [data-ai-editor-section=triggers],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane="follow-ups"] [data-ai-editor-section="follow-ups"],.ai-agents-dialog-body #aiAgentEditor[data-ai-active-pane=dialogs] [data-ai-editor-section=dialogs]{display:block!important}@media(max-width:560px){.ai-editor-section-nav{grid-template-columns:1fr}.ai-mode-explainer,.ai-info-grid{grid-template-columns:1fr}.ai-editor-footer{flex-wrap:wrap}.ai-editor-footer button{flex:1;min-width:0}.ai-dialog-actions,.ai-agent-chat-toggle{justify-content:flex-start}}`;
  style.textContent+=`.ai-dialog-group{margin:17px 0}.ai-dialog-group>h4{margin:0 0 8px}.ai-dialog-card{display:grid;gap:8px;margin:8px 0;padding:13px;border:1px solid var(--line);border-radius:12px;background:var(--card)}.ai-dialog-card-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}.ai-dialog-card-head b{overflow-wrap:anywhere}.ai-dialog-facts{display:flex;flex-wrap:wrap;gap:5px 9px;color:var(--muted);font-size:12px;line-height:1.4}.ai-dialog-reason{color:#8a5a00}.ai-dialog-state[data-state=blocked],.ai-agent-chat-state.is-blocked{background:#fee4e2;color:#a4231a}.ai-agent-chat-toggle{align-items:flex-start}.ai-agent-chat-summary{display:grid;gap:3px;min-width:0;margin-right:auto}.ai-agent-chat-summary small{color:var(--muted);line-height:1.35;overflow-wrap:anywhere}.ai-agent-chat-summary small[data-reason]{color:#8a5a00}.ai-agent-chat-toggle-button[disabled]{cursor:not-allowed;opacity:.62}`;
  style.textContent+=`.ai-overview-company-facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:22px 0}.ai-overview-company-facts>div{padding:13px;border:1px solid var(--line);border-radius:12px;background:var(--paper);display:grid;gap:6px}.ai-overview-company-facts span{font-size:12px;color:var(--muted)}.ai-company-agent{display:flex;gap:15px;justify-content:space-between;padding:17px 0;border-bottom:1px solid var(--line)}.ai-overview-header{flex-wrap:wrap}.ai-company-agent small{display:block;color:var(--muted);margin-top:4px}.ai-company-agent>div:last-child{display:flex;gap:8px;align-items:center}.ai-overview-actions{flex-wrap:wrap}.ai-agents-dialog-body .panel{background:var(--card);color:var(--ink)}@media(max-width:800px){.ai-overview-company-facts{grid-template-columns:1fr 1fr}.ai-company-agent{flex-direction:column}.ai-overview-actions{justify-content:flex-start!important;align-items:flex-start!important}}`;
  style.textContent+=`#aiAgentEditor .sub{white-space:normal!important;overflow:visible;text-overflow:clip}@media(max-width:600px){.ai-editor-section-nav{display:flex!important;flex-wrap:nowrap;overflow-x:auto;position:sticky;top:0;background:var(--card);z-index:2;padding:6px 0 10px}.ai-editor-section-nav button{flex:0 0 auto;white-space:nowrap;padding:10px}.ai-agents-dialog-head h2{overflow-wrap:anywhere;min-width:0}}`;

  style.textContent+=`.ai-trigger-page-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.ai-trigger-page-head h3{margin:0 0 4px}.ai-trigger-page-head p{margin:0}.ai-trigger-filters{display:grid;grid-template-columns:minmax(180px,1fr) minmax(130px,190px) minmax(150px,220px);gap:8px;margin:12px 0}.ai-trigger-filters input,.ai-trigger-filters select{min-width:0;min-height:40px;padding:8px 10px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink);font:inherit}.ai-trigger-list{min-width:0}.ai-trigger-table{width:100%;table-layout:fixed;border-collapse:collapse;color:var(--ink)}.ai-trigger-table th,.ai-trigger-table td{padding:9px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;overflow-wrap:anywhere}.ai-trigger-table th{font-size:12px;color:var(--muted);font-weight:650}.ai-trigger-table td{font-size:13px}.ai-trigger-table .trigger-actions{display:flex;gap:5px;flex-wrap:wrap}.ai-trigger-table .trigger-actions button{font-size:12px;min-height:32px;padding:5px 8px}.ai-trigger-state{display:inline-flex;border-radius:20px;padding:3px 8px;background:var(--paper);color:var(--muted);font-size:12px}.ai-trigger-state[data-enabled=true]{color:var(--success,#16834a)}.ai-trigger-pagination{display:flex;align-items:center;justify-content:flex-end;gap:7px;margin:10px 0}.ai-trigger-pagination span{margin-right:auto;color:var(--muted);font-size:12px}.ai-trigger-editor{margin-top:12px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--paper)}.ai-trigger-editor>summary{font-weight:650;cursor:pointer}.ai-trigger-editor-form{padding-top:12px}.ai-trigger-empty{padding:18px;border:1px dashed var(--line);border-radius:10px;color:var(--muted);text-align:center}@media(max-width:760px){.ai-trigger-filters{grid-template-columns:minmax(0,1fr)}.ai-trigger-table,.ai-trigger-table tbody,.ai-trigger-table tr,.ai-trigger-table td{display:block;width:100%}.ai-trigger-table thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0)}.ai-trigger-table tr{padding:8px 0;border-bottom:1px solid var(--line)}.ai-trigger-table td{display:grid;grid-template-columns:minmax(90px,28%) minmax(0,1fr);gap:8px;border:0;padding:5px 4px}.ai-trigger-table td:before{content:attr(data-label);font-size:11px;color:var(--muted);font-weight:650}.ai-trigger-table .trigger-actions{justify-content:flex-start}.ai-trigger-pagination{flex-wrap:wrap}.ai-trigger-pagination span{flex:1 0 100%}}`;
  style.textContent+=`.ai-save-action[aria-busy=true]::before{content:"";display:inline-block;box-sizing:border-box;width:1em;height:1em;margin-inline-end:.5em;vertical-align:-.12em;border:2px solid currentColor;border-inline-end-color:transparent;border-radius:50%;animation:ai-agent-save-spin .7s linear infinite}@keyframes ai-agent-save-spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.ai-save-action[aria-busy=true]::before{animation:none}}.ai-knowledge-summary{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:14px 0;padding:13px;border:1px solid var(--line);border-radius:10px;background:var(--paper)}.ai-knowledge-summary p{margin:4px 0 0}.ai-knowledge-entry{margin-bottom:14px}.ai-knowledge-entry summary{cursor:pointer;font-weight:650;padding:9px 0}`;
  document.head.appendChild(style);
  const oldTop=page.querySelector(':scope > .top');if(oldTop)oldTop.remove();page.insertBefore(card,noticeEl);
  card.querySelectorAll('[data-ai-overview-section]').forEach(button=>button.addEventListener('click',()=>{const agent=agents.find(item=>item.id===selected?.id)||agents[0]||null;switch(button.dataset.aiOverviewSection){case'aiKnowledgeTitle':if(agent)editAgent(agent,'knowledge');else openContent('aiAgentManagement','Создать агента');break;case'aiAgentInstructions':if(agent)editAgent(agent,'basics');else openContent('aiAgentManagement','Создать агента');break;case'aiTriggerName':if(agent)editAgent(agent,'triggers');else openContent('aiAgentManagement','Создать агента');break;}}));
  card.querySelector('[data-ai-overview-create]').addEventListener('click',()=>document.dispatchEvent(new CustomEvent('tenant-ai-create-request')));
  card.querySelector('[data-ai-overview-state]').addEventListener('click',openAIState);
  card.querySelector('[data-ai-overview-settings]').addEventListener('click',()=>openContent('aiCompanySettings',t('companySettings')));
  $('aiOverviewAgents').appendChild($('aiAgentList'));
  const backButton=card.querySelector('[data-ai-overview-back]');if(uiConfig.backAction){backButton.hidden=false;backButton.textContent=uiConfig.backLabel||'Назад';backButton.addEventListener('click',uiConfig.backAction)}
  $('aiAgentEditor').querySelectorAll('[data-ai-section-nav]').forEach(button=>{const key=button.dataset.aiSectionNav;button.id='aiTab-'+key;button.setAttribute('role','tab');button.setAttribute('aria-controls','aiPane-'+key);button.addEventListener('click',()=>showEditorSection(key));const pane=document.querySelector('[data-ai-editor-section='+key+']');if(pane){pane.id='aiPane-'+key;pane.setAttribute('role','tabpanel');pane.setAttribute('aria-labelledby',button.id);}});const tabs=$('aiAgentEditor').querySelector('.ai-editor-section-nav');tabs.setAttribute('role','tablist');tabs.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;const buttons=[...tabs.querySelectorAll('button')],index=buttons.indexOf(document.activeElement);event.preventDefault();const next=event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(event.key==='ArrowRight'?1:-1)+buttons.length)%buttons.length;buttons[next].click();buttons[next].focus();});
  $('aiAgentEditor').querySelectorAll('[data-ai-open-knowledge]').forEach(button=>button.addEventListener('click',()=>selected?showEditorSection('knowledge'):notice('Сначала сохраните агента, затем добавьте базу знаний.')));
  $('aiAgentEditor').querySelectorAll('[data-ai-open-dialogs]').forEach(button=>button.addEventListener('click',()=>{if(!confirmDiscardEditor())return;returnEditorHome();document.querySelector('.nav [data-view=dialogs]')?.click()}));
  $('aiAgentEditor').querySelectorAll('[data-ai-back-to-basics]').forEach(button=>button.addEventListener('click',()=>showEditorSection('basics')));
  $('aiAgentsModalClose')?.addEventListener('click',closeModal);document.querySelector('[data-ai-modal-close]')?.addEventListener('click',closeModal);
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!$('aiAgentsModal').hidden)closeModal()});
  window.tenantI18n?.capture(card);
 }
 let modalNode=null,modalPlaceholder=null,modalReturnFocus=null,aiStatePanel=null;
 function openAIState(){
  if(!profile||!window.tenantAIState)return;
  let host=$('aiUnifiedState');if(!host){host=document.createElement('div');host.id='aiUnifiedState';host.hidden=true;$('view-ai_agents').append(host)}
  openModalContent(host,t('aiState'));
  aiStatePanel=window.tenantAIState.mount(host,{profile,showTitle:false,language:window.tenantI18n?.language||'ru',onOpenDialog:route=>{closeModal();return window.tenantOperator?.openDialog(route)}});
 }

  function openContent(id,title){const node=$(id);if(!node)return;openModalContent(node,title)}
  function normalizeEditorPane(pane){return ({behavior:'basics',scope:'basics',stopping:'advanced'})[pane]||pane||'basics'}
  function activateEditorSection(pane,title){const editor=$('aiAgentEditor'),section=normalizeEditorPane(pane);editor.dataset.aiActivePane=section;$('aiSaveAgent').hidden=['knowledge','follow-ups','tools'].includes(section);editor.querySelectorAll('[data-ai-section-nav]').forEach(button=>{const active=button.dataset.aiSectionNav===section;button.classList.toggle('is-active',active);button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;});if(title&&$('aiEditorPageTitle'))$('aiEditorPageTitle').textContent=selected?.name||t('newAgent');refreshEditorStatus();return section}
  function openEditorPane(pane,title){const editor=$('aiAgentEditor');activateEditorSection(pane,title);showEditorWorkspace();}
  let restoringAgentRoute=false;
  function updateAgentRoute(agentId,section,replace=false){const url=new URL(location.href);url.searchParams.set('view','ai_agents');if(section!=='follow-ups')url.searchParams.delete('ai_followup');if(section!=='triggers')url.searchParams.delete('ai_trigger');if(agentId){url.searchParams.set('ai_agent',agentId);url.searchParams.set('ai_section',section);}else{url.searchParams.delete('ai_agent');url.searchParams.delete('ai_section');}if(url.href===location.href)return;history[replace?'replaceState':'pushState']({...history.state,view:'ai_agents'},'',url);}
  function restoreAgentRoute(){if(document.readyState!=='complete'){window.addEventListener('load',restoreAgentRoute,{once:true});return;}if(!aiReady||!agentsVisible())return;const params=new URLSearchParams(location.search);if(params.get('view')!=='ai_agents')return;const id=params.get('ai_agent'),pane=params.get('ai_section')||'basics';if(!id){if(editorPage&&!editorPage.hidden){if(!confirmDiscardEditor()){updateAgentRoute(selected?.id,$('aiAgentEditor').dataset.aiActivePane||'basics',true);return;}restoringAgentRoute=true;returnEditorHome();restoringAgentRoute=false;}return;}const agent=agents.find(row=>String(row.id)===id);if(!agent)return;const valid=['basics','advanced','schedule','knowledge','triggers','follow-ups','tools'].includes(pane)?pane:'basics';if(selected?.id!==agent.id&&!editorPage?.hidden&&!confirmDiscardEditor()){updateAgentRoute(selected?.id,$('aiAgentEditor').dataset.aiActivePane||'basics',true);return;}restoringAgentRoute=true;try{if(selected?.id===agent.id&&!editorPage?.hidden)showEditorSection(valid);else editAgent(agent,valid);}finally{restoringAgentRoute=false;}}
  window.addEventListener('popstate',restoreAgentRoute);
  function showEditorSection(pane){const section=normalizeEditorPane(pane),keys={basics:'agentMainTab',advanced:'agentAdvancedTab',schedule:'schedule',knowledge:'knowledge',triggers:'triggers'};openEditorPane(section,t(keys[section]||'editAgent')+(selected?' · '+selected.name:''));if(selected?.id&&!restoringAgentRoute)updateAgentRoute(selected.id,section);if(section==='knowledge'){renderKnowledgeOverview();restoreKnowledgeOperation();}if(section==='triggers')loadTriggers();if(section==='follow-ups')window.tenantAIFollowUps?.open(selected,api);if(section==='tools')window.tenantAITools?.open(selected,api);}

 function openModalContent(node,title){if(modalNode)closeModal();notice('');const modal=$('aiAgentsModal'),body=document.querySelector('.ai-agents-dialog-body');modalReturnFocus=document.activeElement;modalPlaceholder=document.createComment('ai-modal-origin');node.parentNode.insertBefore(modalPlaceholder,node);modalNode=node;node.hidden=false;body.replaceChildren(node);$('aiAgentsModalTitle').textContent=title;modal.hidden=false;document.body.dataset.aiModalOpen='true';$('aiAgentsModalClose').focus();}
 function closeModal(){aiStatePanel?.destroy();aiStatePanel=null;if(!modalNode)return;const modal=$('aiAgentsModal');modalNode.hidden=true;if(modalNode.id==='aiAgentEditor')delete modalNode.dataset.aiActivePane;if(modalPlaceholder?.parentNode)modalPlaceholder.parentNode.insertBefore(modalNode,modalPlaceholder);modalPlaceholder?.remove();modalPlaceholder=null;modalNode=null;$('aiAgentsModalBody').replaceChildren();modal.hidden=true;delete document.body.dataset.aiModalOpen;modalReturnFocus?.focus?.();modalReturnFocus=null;}
 function renderCompanyStatus(){const host=$('aiStatusSummary');if(!host||!settings)return;const state=settings.runtime||{};host.textContent=[t('companyAI')+': '+t(settings.enabled?'on':'off'),t('companyAutoSend')+': '+t(settings.auto_send_enabled?'allowed':'denied')].join(' · ');$('aiKillSwitch').textContent=[t('serverLimits'),'AI: '+t(settings.server_ai_agents_enabled?'on':'off'),t('companyAutoSend')+': '+t(settings.server_auto_send_enabled?'allowed':'denied'),state.staging_mode?'STAGING_MODE':'',state.daily_ai_limit!=null?t('dailyCalls')+': '+state.daily_ai_limit:'',state.platform_token_limit?t('dailyTokens')+': '+state.platform_token_limit:''].filter(Boolean).join(' · ');}
 function renderCompanyControls(){
  const mode=$('aiCompanyMode'),help=$('aiCompanyModeHelp'),status=$('aiCompanyModeStatus'),extraction=$('aiSupportCaseExtractionMode'),extractionChannels=$('aiSupportCaseChannels'),extractionWrap=$('aiSupportCaseChannelsWrap'),extractionStatus=$('aiSupportCaseExtractionStatus');if(!mode||!settings)return;
  effectiveCompanyMode=settings.operating_mode||'manual';mode.value=effectiveCompanyMode;
  const runtime=settings.runtime||{},simulationAllowed=runtime.simulation_runtime_enabled===true;const simOption=mode.querySelector('option[value="simulation"]');if(simOption)simOption.disabled=!simulationAllowed;
  help.textContent=({manual:t('modeManual'),active:t('modeActive'),simulation:t('modeSimulation')})[mode.value]||t('modeManual');
  if(!simulationAllowed&&runtime.simulation_runtime_block_reason==='global_feature_flag_disabled')help.textContent+=' '+t('simulationUnavailable');
  if(mode.value==='simulation'&&!simulationAllowed){status.textContent=t('simulationUnavailable');status.dataset.state='blocked';}
  else if(mode.value==='simulation'){status.textContent=t('modeExecution')+': '+(simulationConfig?.enabled===true?t('simulationRunning'):t('simulationNotStarted'));status.dataset.state=simulationConfig?.enabled===true?'good':'warn';}
  else if(mode.value==='active'){const ready=!!(settings.enabled&&!settings.emergency_stop&&settings.auto_send_enabled&&settings.server_auto_send_enabled&&settings.server_ai_agents_enabled&&agents.some(agent=>agent.role!=='expert'&&agent.enabled&&agent.mode==='automatic'));status.textContent=t('modeExecution')+': '+(ready?t('activeConfigured'):t(settings.emergency_stop?'emergency_stop':'activeBlocked'));status.dataset.state=ready?'good':'warn';}
  else{status.textContent=t('modeExecution')+': '+t('modeManual');status.dataset.state='good';}
  const extractionMode=settings.support_case_extraction_mode||(settings.support_case_extraction_enabled?'automatic':'off'),extractionAllowed=runtime.support_case_extraction_runtime_enabled===true;
  extraction.value=extractionMode;extractionWrap.hidden=extractionMode!=='automatic';
  const selected=new Set(settings.support_case_extraction_channels||[]);extractionChannels.innerHTML=(agentOptions.channels||[]).filter(channel=>channel.active!==false).map(channel=>`<option value="${esc(channel.id||channel.channel_id||'')}" ${selected.has(String(channel.id||channel.channel_id||''))?'selected':''}>${esc(channel.name||channel.phone||channel.id||channel.channel_id||'')}</option>`).join('');
  extraction.disabled=extractionMode==='automatic'&&!extractionAllowed;extractionChannels.disabled=extraction.disabled;
  extractionStatus.textContent=extractionMode==='automatic'?(extractionAllowed?t('on')+' · '+t('caseExtractionHelp'):t('caseExtractionUnavailable')):(extractionMode==='manual'?'Ручной запуск доступен в Кейсы поддержки.':'Автоматический анализ выключен.');extractionStatus.dataset.state=extractionMode==='automatic'&&extractionAllowed?'good':'warn';extraction.onchange=()=>{extractionWrap.hidden=extraction.value!=='automatic';};const stop=$('aiStopSimulation');if(stop)stop.hidden=effectiveCompanyMode!=='simulation'||simulationConfig?.enabled!==true;
  mode.onchange=()=>{help.textContent=({manual:t('modeManual'),active:t('modeActive'),simulation:t('modeSimulation')})[mode.value]||t('modeManual');if(mode.value==='simulation'&&!simulationAllowed){mode.value=effectiveCompanyMode;status.textContent=t('simulationUnavailable');status.dataset.state='blocked';}};
 }
 function renderModelStatus(){const host=$('aiAgentModelStatus');if(!host)return;const catalog=agentOptions?.model_catalog||{},models=agentOptions?.models||[];const saved=selected?.model||'';if(models.length){host.textContent=(saved&&!models.some(row=>(typeof row==='string'?row:row.id)===saved)?`${t('modelsUnavailable')} ${saved}`:t(catalog.source==='platform'?'modelSourcePlatform':'modelSourceCompany'));host.dataset.state='good';}else{host.textContent=catalog.reason==='no_models_configured'?t('modelsNoConfigured'):catalog.reason==='chat_ai_provider_not_ready'?t('modelsProviderNotReady'):t('modelsUnavailable');host.dataset.state='warn';}const retry=$('aiAgentModelRetry');if(retry)retry.disabled=false;}

 async function api(path,method='GET',data){const version=aiEpoch,who=profile?.tenant_id+':'+profile?.telegram_id;if(method!=='GET'&&(!profile||!aiAllowed))throw new Error(t('noAccess'));const conversationAction=method==='POST'&&/^conversations\/[^/]+\/(pause|handoff|resume)$/.test(path);if(method!=='GET'&&!aiReady&&!conversationAction)throw new Error(t('loading'));const response=await fetch(endpoint+path,{method,credentials:'same-origin',cache:'no-store',headers:{...(data?{'Content-Type':'application/json'}:{}),...(method==='GET'?{'X-Tenant-Id':String(profile?.tenant_id||''),'X-User-Id':String(profile?.telegram_id||'')}:{})},...(data?{body:JSON.stringify({...data,expected_tenant_id:profile?.tenant_id,expected_user_id:profile?.telegram_id})}:{})});const payload=await response.json().catch(()=>({}));if(!document?.body||version!==aiEpoch||who!==profile?.tenant_id+':'+profile?.telegram_id)throw new Error(t('companyChanged'));if(!response.ok||!payload.success){if(response.status===401||(response.status===403&&['agents','agents/settings'].includes(path))||(method==='GET'&&response.status===409)){receiveProfile(null);if(response.status===409)void window.tenantRequestCoordinator?.revalidateProfile().catch(()=>{});}const error=new Error(payload.error||t('error'));error.status=response.status;throw error;}return payload.result;}

 function notice(message){const editorNotice=$('aiEditorNotice');if(editorNotice){editorNotice.textContent=window.tenantI18n?.source(message)||message||'';editorNotice.hidden=!message;editorNotice.classList.toggle('show',!!message);}const modalNotice=$('aiModalNotice');if(modalNotice){modalNotice.textContent=window.tenantI18n?.source(message)||message||'';modalNotice.hidden=!message;}const el=$('aiAgentsNotice');if(el){el.textContent=window.tenantI18n?.source(message)||message||'';el.classList.toggle('show',!!message)}}

 function load({visit=false}={}){
  if(!profile||!aiAllowed||!agentsVisible())return Promise.resolve();
  if(aiLoad)return aiLoad;
  if(visit&&aiReady&&Date.now()-aiLoadedAt<30000)return Promise.resolve();
  const version=aiEpoch;aiReady=false;aiLoadState='loading';renderAgents();
  document.querySelectorAll('[data-ai-overview-create],[data-ai-overview-settings]').forEach(button=>button.disabled=true);
  aiLoad=(async()=>{try{
    const [nextSettings,nextSimulation,nextAgents,nextOptions,nextDeveloperTargets]=await Promise.all([
      api('agents/settings'),api('simulation/settings').catch(()=>null),api('agents'),
      api('agents/options?cached=1').catch(()=>({pipelines:[],stages:[],channels:[],models:[],model_catalog:{state:'unavailable',reason:'request_failed'}})),
      document.documentElement.dataset.developerConsultations==='retired'?Promise.resolve([]):api('dialog-consultations/destinations').then(value=>value.destinations||[]).catch(()=>[])
    ]);
    if(version!==aiEpoch)return;
    settings=nextSettings;simulationConfig=nextSimulation;agents=nextAgents;agentOptions={...nextOptions,developer_destinations:nextDeveloperTargets};
    renderCompanyControls();renderModelStatus();renderCompanyStatus();$('aiAgentsEnabled').checked=!!settings.enabled;$('aiCompanyEmergencyStop').checked=!!settings.emergency_stop;$('aiAutoSend').checked=!!settings.auto_send_enabled;$('aiCrmActions').checked=!!settings.crm_actions_enabled;$('aiNativeCrmActions').checked=!!settings.native_crm_actions_enabled;$('aiReplyLimit').value=String(settings.max_replies_per_chat||20);$('aiCompanyInstructions').value=settings.company_instructions||'';$('aiAutoSend').disabled=profile.role!=='owner';$('aiCrmActions').disabled=profile.role!=='owner';$('aiNativeCrmActions').disabled=profile.role!=='owner';renderCompanyStatus();renderAgents();$('aiCompanyCrmActions').hidden=!agents.some(agent=>(agent.scopes||[]).some(scope=>(scope.provider||'kommo')==='kommo'));if(version!==aiEpoch)return;aiReady=true;aiLoadedAt=Date.now();aiLoadState='ready';renderAgents();document.querySelectorAll('[data-ai-overview-create],[data-ai-overview-settings]').forEach(button=>button.disabled=false);notice('');restoreAgentRoute();}catch(error){if(version===aiEpoch){aiLoadState='error';renderAgents();notice(window.aiExpertEditor?.error(error.message)||error.message)}}finally{if(version===aiEpoch){aiLoad=null;}}})();return aiLoad;}
  async function openDeleteDialog(agent){
  const opener=document.activeElement,lang=window.tenantI18n?.language||'az';
  const copy=lang==='ru'?{title:'Удалить агента',loading:'Загружаем последствия…',confirm:'Удалить без возможности восстановления',cancel:'Отмена',done:'Агент удалён. История и опубликованные знания сохранены.',dialogs:'Диалоги будут приостановлены и отвязаны',queued:'Ожидающие задачи будут остановлены',runs:'Сохранённые AI-запуски',knowledge:'Источники знаний сохранены',links:'Связи опубликованных кейсов',campaigns:'Анализы',active:'Активные анализы',blocked:'Дождитесь завершения задач или остановите активный анализ.',note:'Настройки агента удаляются без возможности восстановления. Сообщения клиентов, история AI, записи расходов и опубликованные знания сохраняются. Отправка сообщений не запускается.'}:lang==='en'?{title:'Delete agent',loading:'Checking impact…',confirm:'Permanently delete agent',cancel:'Cancel',done:'Agent deleted. History and published knowledge were preserved.',dialogs:'Dialogs will be paused and unassigned',queued:'Queued tasks will be stopped',runs:'Saved AI runs',knowledge:'Knowledge sources preserved',links:'Published case links',campaigns:'Analyses',active:'Active analyses',blocked:'Wait for running tasks or stop active analysis first.',note:'Agent configuration will be permanently removed. Customer messages, AI history, spending records and published knowledge are preserved. No customer messages will be sent.'}:{title:'Agenti sil',loading:'Təsirlər yoxlanılır…',confirm:'Agenti bərpa olunmadan sil',cancel:'Ləğv et',done:'Agent silindi. Tarixçə və dərc olunmuş biliklər saxlanıldı.',dialogs:'Dialoqlar dayandırılacaq və agentdən ayrılacaq',queued:'Növbədəki tapşırıqlar dayandırılacaq',runs:'Saxlanmış AI nəticələri',knowledge:'Bilik mənbələri saxlanılır',links:'Dərc olunmuş müraciət əlaqələri',campaigns:'Təhlillər',active:'Aktiv təhlillər',blocked:'Aktiv tapşırıq bitənədək gözləyin və ya aktiv təhlili dayandırın.',note:'Agent konfiqurasiyası həmişəlik silinəcək. Müştəri mesajları, AI tarixçəsi, sərfiyyat qeydləri və dərc olunmuş biliklər saxlanılır. Mesaj göndərilmir.'};
  const modal=document.createElement('div');modal.className='modal crm-modal show';modal.innerHTML=`<section class="modal-card crm-modal-card" role="dialog" aria-modal="true" aria-labelledby="deleteAgentTitle"><div class="modal-head"><h2 id="deleteAgentTitle">${esc(copy.title)}: ${esc(agent.name)}</h2><button class="close" type="button" aria-label="${esc(t('close'))}">×</button></div><p data-delete-impact>${esc(copy.loading)}</p><p class="sub">${esc(copy.note)}</p><p class="notice" data-delete-status role="alert" hidden></p><div class="crm-modal-actions"><button class="outline" type="button" data-cancel>${esc(copy.cancel)}</button><button class="primary danger" type="button" data-confirm disabled>${esc(copy.confirm)}</button></div></section>`;
  document.body.append(modal);const close=()=>{modal.remove();opener?.focus?.();},impact=modal.querySelector('[data-delete-impact]'),status=modal.querySelector('[data-delete-status]'),button=modal.querySelector('[data-confirm]');
  modal.querySelector('.close').onclick=close;modal.querySelector('[data-cancel]').onclick=close;modal.onclick=e=>{if(e.target===modal)close();};
  try{const preview=await api(`agents/${encodeURIComponent(agent.id)}/delete-preview`);const x=preview.impact||{},blocked=(x.active_executions||0)>0||(x.active_campaigns||0)>0;impact.textContent=[`${copy.dialogs}: ${x.assigned_dialogs||0}`,`${copy.queued}: ${x.queued_jobs||0}`,`${copy.runs}: ${x.runs||0}`,`${copy.knowledge}: ${x.knowledge_sources||0}`,`${copy.links}: ${x.published_case_links||0}`,`${copy.campaigns}: ${x.analysis_campaigns||0}`,`${copy.active}: ${x.active_campaigns||0}`,`Running: ${x.active_executions||0}`].join(' · ');button.disabled=preview.irreversible!==true||preview.confirmation_required!==true||blocked;if(blocked){status.textContent=copy.blocked;status.hidden=false;}}
  catch(error){impact.textContent=window.aiExpertEditor?.error(error.message)||error.message;status.textContent='Əməliyyatın təsiri yoxlanmadı; silmə bloklanıb.';status.hidden=false;}
  button.onclick=async()=>{button.disabled=true;status.hidden=false;status.textContent=copy.loading;try{const result=await api('agents/'+encodeURIComponent(agent.id),'DELETE',{confirm_agent_id:agent.id,expected_version:Number(agent.version)});if(result.deleted!==true)throw new Error('Silinmə təsdiqlənmədi. Yeniləyin və statusu yoxlayın.');await load();close();notice(copy.done);}catch(error){button.disabled=false;status.textContent=window.aiExpertEditor?.error(error.message)||error.message;}};
  modal.querySelector('.close').focus();
}

  function channelLabel(provider){
    return {connect:'WhatsApp · WeCall',kommo:'Kommo',tiktok:'TikTok',instagram:'Instagram',operator_widget:t('agentSiteWidget')}[provider];
  }
  function agentScopeLabel(agent){
    if(agent.role==='expert')return window.aiExpertEditor?.typeLabel('expert')||'Internal agent';
    const providers=(agent.scopes||[]).map(scope=>scope.provider||'kommo');
    if(providers.includes('all_channels'))return t('allChannels');
    return [...new Set(providers.map(channelLabel).filter(Boolean))].join(' · ')||t('agentMissingChannel');
  }
  function renderAgents(){const host=$('aiAgentList'),canArchive=profile?.role==='owner';if(!host)return;host.setAttribute('aria-busy',String(aiLoadState==='loading'));if(aiLoadState!=='ready'&&!agents.length){host.textContent=aiLoadState==='error'?t('error'):t('loading');return;}host.innerHTML=agents.length?agents.map(agent=>`<article class="ai-company-agent"><div><b data-user-content>${esc(agent.name)}</b><small>${t(agent.enabled?'on':'off')} · ${esc(agentModeLabel(agent.mode))} · ${esc(agent.model||'AI')}</small><small>${esc(agentScopeLabel(agent))}</small></div><div><button type="button" class="${agent.enabled?'outline danger':'primary'}" data-toggle-agent="${esc(agent.id)}">${t(agent.enabled?'disableAgent':'enableAgent')}</button><button type="button" class="outline" data-edit-agent="${esc(agent.id)}">${t('editAgent')}</button>${canArchive?`<button type="button" class="outline danger" data-delete-agent="${esc(agent.id)}">${t('delete')}</button>`:''}</div></article>`).join(''):`<p>${t('noAgents')}</p>`;host.querySelectorAll('[data-toggle-agent]').forEach(button=>button.onclick=async()=>{const agent=agents.find(item=>item.id===button.dataset.toggleAgent);if(!agent)return;button.disabled=true;try{const saved=await api('agents/'+agent.id,'PATCH',{enabled:!agent.enabled,expected_version:Number(agent.version)});agents=agents.map(item=>item.id===saved.id?saved:item);if(selected?.id===saved.id)selected=saved;renderAgents();notice(`${saved.name}: ${t(saved.enabled?'on':'off')}`)}catch(error){await load();notice(window.aiExpertEditor?.error(error.message)||error.message)}});host.querySelectorAll('[data-edit-agent]').forEach(button=>button.onclick=()=>editAgent(agents.find(agent=>agent.id===button.dataset.editAgent)));host.querySelectorAll('[data-delete-agent]').forEach(button=>button.onclick=()=>{const agent=agents.find(item=>item.id===button.dataset.deleteAgent);if(agent)openDeleteDialog(agent);});}

 function selectValues(id){return [...$(id).selectedOptions].map(option=>option.value)} function enableMultiClick(id){const box=$(id);if(!box||box.dataset.multiClick)return;box.dataset.multiClick='true';box.addEventListener('mousedown',event=>{const option=event.target;if(option?.tagName!=='OPTION')return;event.preventDefault();option.selected=!option.selected;box.dispatchEvent(new Event('change',{bubbles:true}))})}
 function setOptions(id,rows,selectedValues,placeholder){const box=$(id),chosen=new Set((selectedValues||[]).map(String));box.innerHTML=(placeholder?`<option value="">${esc(placeholder)}</option>`:'')+rows.map(row=>`<option value="${esc(row.value)}" ${chosen.has(String(row.value))?'selected':''}>${esc(row.label)}</option>`).join('')}
  function normalizeSchedule(value){if(typeof value==='string'){try{value=JSON.parse(value)}catch{value={}}}return value&&typeof value==='object'&&!Array.isArray(value)?value:{}}
  const scheduleDays=['scheduleMon','scheduleTue','scheduleWed','scheduleThu','scheduleFri','scheduleSat','scheduleSun'];
  function scheduleRows(){return [...($('aiScheduleWeek')?.children||[])];}
  function renderSchedule(agent){
    const schedule=normalizeSchedule(agent?.schedule),enabled=Object.keys(schedule).length>0;
    const windows=Array.isArray(schedule.windows)?schedule.windows:[schedule];
    $('aiScheduleEnabled').checked=enabled;
    $('aiScheduleTimezone').value=schedule.timezone||'Asia/Baku';
    const week=$('aiScheduleWeek');
    week.dataset.weekly=String(Array.isArray(schedule.windows));
    week.innerHTML=scheduleDays.map((key,day)=>{
      const shift=windows.find(row=>(row.days||[0,1,2,3,4,5,6]).includes(day));
      return `<div class="ai-weekly-row" data-schedule-day="${day}">
        <label class="ai-weekly-day"><input name="aiScheduleDay" type="checkbox" value="${day}" ${shift?'checked':''}><span data-i18n="${key}">${esc(t(key))}</span></label>
        <label><span data-i18n="scheduleBegin">${esc(t('scheduleBegin'))}</span><input name="aiScheduleStart" type="time" value="${esc(shift?.start||schedule.start||'09:00')}"></label>
        <label><span data-i18n="scheduleFinish">${esc(t('scheduleFinish'))}</span><input name="aiScheduleEnd" type="time" value="${esc(shift?.end||schedule.end||'18:00')}"></label>
        </div>`;
    }).join('');
    week.oninput=syncScheduleUi;
    week.onchange=syncScheduleUi;
    syncScheduleUi();
  }
  function scheduleLabel(window){
    return window.days.map(day=>t(scheduleDays[day])).join(', ')+': '+window.start+'–'+window.end+
      (window.end<window.start?t('nextDay'):'');
  }
  function readSchedule(){
    if(!$('aiScheduleEnabled').checked)return {};
    const timezone=$('aiScheduleTimezone').value.trim(),grouped=new Map();
    const read=(row,name)=>row.querySelector('[name='+name+']');
    scheduleRows().forEach(row=>{
      const day=read(row,'aiScheduleDay');
      if(!day.checked)return;
      const start=read(row,'aiScheduleStart').value,end=read(row,'aiScheduleEnd').value,key=start+'|'+end;
      if(!grouped.has(key))grouped.set(key,{days:[],start,end});
      grouped.get(key).days.push(Number(day.value));
    });
    const windows=[...grouped.values()];
    if(windows.length===1&&$('aiScheduleWeek').dataset.weekly!=='true')return {timezone,...windows[0]};
    return {timezone,windows};
  }
  function scheduleProblem(schedule){
    const windows=schedule.windows||[schedule];
    if(!schedule.timezone||!windows.length||windows.some(w=>!w.days?.length||!w.start||!w.end))return 'scheduleIncomplete';
    if(windows.some(w=>w.start===w.end))return 'scheduleSame';
    return '';
  }
  function syncScheduleUi(){
    const enabled=$('aiScheduleEnabled').checked,fields=$('aiScheduleFields'),status=$('aiScheduleStatus');
    fields.hidden=!enabled;
    scheduleRows().forEach((row,day)=>{
      const checked=row.querySelector('[name=aiScheduleDay]').checked;
      row.querySelectorAll('input[type=time]').forEach((input,index)=>{
        input.disabled=!checked;
        input.setAttribute('aria-label',t(scheduleDays[day])+': '+t(index===0?'scheduleBegin':'scheduleFinish'));
      });
    });
    if(!enabled){status.textContent=t('scheduleAlways');status.dataset.state='good';return;}
    const schedule=readSchedule(),problem=scheduleProblem(schedule);
    status.textContent=problem?t(problem):(schedule.windows||[schedule]).map(scheduleLabel).join(' · ')+' · '+schedule.timezone;
    status.dataset.state=problem?'warn':'good';
  }

 const channelKey=(provider,channel)=>JSON.stringify([provider,String(channel||'')]);
 const kommoKey=channelKey('kommo','');
 const stageKey=scope=>JSON.stringify([scope.provider==='kommo_stage'?'kommo':scope.provider||'kommo',String(scope.pipeline_id||''),String(scope.stage_id||'')]);
 const scopeKey=scope=>JSON.stringify([channelKey(scope.provider||'kommo',scope.channel_id),stageKey(scope)]);
 const scopeProviders=()=>new Set($('aiAllChannelsEnabled').checked?['connect','kommo','tiktok','instagram','operator_widget']:
  selectValues('aiChannelId').map(value=>JSON.parse(value)[0]));
 let scopeDraft=null;
 function syncTriggerProviderControls(){
  const providers=scopeProviders(),hint=$('aiTriggerProviderHint');
  document.querySelectorAll('[data-ai-trigger-kommo-only]').forEach(node=>node.hidden=!providers.has('kommo'));
  document.querySelectorAll('[data-ai-trigger-native-only]').forEach(node=>node.hidden=!providers.has('connect'));
  const nativeSource=['connect','tiktok','instagram','operator_widget'].some(provider=>providers.has(provider));
  document.querySelectorAll('[data-ai-trigger-crm-field]').forEach(node=>node.hidden=!nativeSource);
  hint.textContent='';hint.dataset.state='';
 }
 function readScopeSelections(){
  const channels=selectValues('aiChannelId').map(value=>JSON.parse(value));
  const stages=[...$('aiPipelineCards').querySelectorAll('[data-pipeline]')].flatMap(card=>{
   if(!card.querySelector('[data-pipeline-active]').checked)return [];
   const select=card.querySelector('[data-pipeline-stages]');
   const options=card.querySelector('[data-pipeline-all]').checked?select.options:select.selectedOptions;
   return [...options].map(option=>JSON.parse(option.value));
  });
  return {channels,stages,all:$('aiAllChannelsEnabled').checked};
 }
 function renderScopeStatus(){
  const {channels,stages,all}=readScopeSelections(),providers=scopeProviders();
  $('aiChannelPickerArea').hidden=all;
  $('aiChannelId').disabled=all;
  $('aiKommoScope').hidden=!providers.has('kommo')&&!providers.has('connect');
  for(const card of $('aiPipelineCards').querySelectorAll('[data-pipeline]')){
   card.hidden=!providers.has(card.dataset.pipeline==='native_stage'?'connect':'kommo');
  }
  $('aiGroupMessagesOption').hidden=!channels.some(([provider])=>provider==='connect');
  const status=$('aiScopeStatus');
  const error=!all&&!channels.length?'agentMissingChannel':
   channels.some(([provider,id])=>provider==='kommo'&&!id)&&!stages.some(([provider])=>provider==='kommo')?'agentMissingStages':'';
  status.textContent=error?t(error):'';
  status.dataset.state=error?'warn':'';
  syncTriggerProviderControls();
 }
 function renderPipelineCards(scopes,selectedStages,editedInstructions={}){
  const host=$('aiPipelineCards');
  const stageRows=agentOptions.stages||[];
  const original=new Map();
  for(const scope of scopes.filter(row=>['kommo','native_stage','kommo_stage'].includes(row.provider||'kommo'))){
   const key=stageKey(scope);
   if(!original.has(key))original.set(key,new Set());
   original.get(key).add(scope.instructions||'');
  }
  host.innerHTML=(agentOptions.pipelines||[]).map(pipeline=>{
   const provider=pipeline.provider||'kommo';
   const rows=stageRows.filter(row=>String(row.pipeline_id)===String(pipeline.pipeline_id)).map(row=>({...row,key:stageKey({...row,provider})}));
   const name=(provider==='native_stage'?'BeinOne':'Kommo')+' · '+(pipeline.name||pipeline.pipeline_id);
   if(!rows.length)return '';
   const enabled=rows.some(row=>selectedStages.has(row.key));
   return `<details class="ai-pipeline-card" data-pipeline="${provider}" ${enabled?'open':''}>
     <summary>${esc(name)}</summary>
     <div class="ai-pipeline-body">
       <div class="ai-pipeline-switches">
         <label class="ai-reference-switch"><input type="checkbox" role="switch" data-pipeline-active ${enabled?'checked':''}><b>${esc(t('agentActiveSwitch'))}</b></label>
         <label class="ai-reference-switch" data-pipeline-all-row><input type="checkbox" role="switch" data-pipeline-all><b>${esc(t('agentAllStages'))}</b></label>
       </div>
       <div data-pipeline-stage-field><b>${esc(t('agentSelectStages'))}</b>
         <select data-pipeline-stages multiple size="${Math.min(rows.length,5)}" aria-label="${esc(name)}">
           ${rows.map(row=>`<option value="${esc(row.key)}" ${selectedStages.has(row.key)?'selected':''}>${esc(row.name||row.stage_id)}</option>`).join('')}
         </select><div data-pipeline-selection></div>
       </div>
       <details class="ai-pipeline-card ai-pipeline-stage-instructions" data-pipeline-instructions>
         <summary>${esc(t('agentStageInstructions'))}</summary>
         <div class="ai-pipeline-body">
           ${rows.map(row=>{
            const versions=original.get(row.key)||new Set(),title=row.name||row.stage_id;
            const value=editedInstructions[row.key]??(versions.size===1?[...versions][0]:'');
            return `<details class="ai-pipeline-card" data-stage-rule><summary>${esc(title)}</summary>
              <div class="ai-pipeline-body"><textarea rows="3" maxlength="5000" data-stage-instruction="${esc(row.key)}"
               aria-label="${esc(title)}" placeholder="${esc(t(versions.size>1?'agentStageVariants':'agentStagePlaceholder'))}">${esc(value)}</textarea></div>
            </details>`;
           }).join('')}
         </div>
       </details>
     </div></details>`;
  }).join('');
  host.querySelectorAll('[data-pipeline]').forEach(card=>{
   const active=card.querySelector('[data-pipeline-active]'),all=card.querySelector('[data-pipeline-all]');
   const stages=card.querySelector('[data-pipeline-stages]'),options=[...stages.options];
   const texts=[...card.querySelectorAll('[data-stage-instruction]')];
   const container=card.querySelector('[data-pipeline-selection]');
   all.checked=options.every(option=>option.selected);
   const sync=()=>{
    all.disabled=!active.checked;
    all.closest('[data-pipeline-all-row]').hidden=all.disabled;
    stages.disabled=!active.checked||all.checked;
    stages.closest('[data-pipeline-stage-field]').hidden=stages.disabled;
    card.querySelector('[data-pipeline-instructions]').hidden=!active.checked||(!all.checked&&!stages.selectedOptions.length);
    texts.forEach((input,i)=>{
     input.closest('[data-stage-rule]').hidden=!(all.checked||options[i].selected);
     input.oninput=()=>{scopeDraft.instructions[input.dataset.stageInstruction]=input.value;};
    });
    window.tenantDialogSourcePicker?.attachSelect(stages,container,stages.getAttribute('aria-label'),{chooseLabel:t('agentSelectStages')});
    renderScopeStatus();
   };
   active.onchange=all.onchange=stages.onchange=sync;
   sync();
  });
 }
 function renderScopeOptions(agent,{refresh=false}={}){
  const scopes=agent?.scopes||[];
  const preserved=refresh&&scopeDraft?readScopeSelections():null;
  const group=$('aiAllowGroupMessages'),changedGroup=refresh&&scopeDraft?.groupChanged===true;
  const all=$('aiAllChannelsEnabled');
  all.checked=preserved?.all??scopes.some(scope=>scope.provider==='all_channels');
  all.disabled=profile?.role!=='owner'||agentOptions.scoped===true;
  all.onchange=renderScopeStatus;
  if(!refresh||!scopeDraft)scopeDraft={instructions:{},groupChanged:false};
  const rows=new Map();
  const addChannel=(provider,row)=>{
   const label=channelLabel(provider)||provider;
   const value=channelKey(provider,row.id);
   rows.set(value,{value,label:row.name===label?label:`${label} · ${row.name||row.id}`});
  };
  for(const row of agentOptions.connect_channels||[])addChannel('connect',row);
  for(const row of agentOptions.channels||[])addChannel('kommo',row);
  for(const row of agentOptions.external_channels||[])addChannel(row.provider,row);
  if((agentOptions.pipelines||[]).some(pipe=>pipe.provider!=='native_stage')&&!agentOptions.scoped)rows.set(kommoKey,{value:kommoKey,label:t('agentLegacyKommo')});
  const chosen=preserved?preserved.channels.map(([provider,id])=>channelKey(provider,id))
   :scopes.filter(scope=>!['native_stage','all_channels','kommo_stage'].includes(scope.provider)).map(scope=>channelKey(scope.provider||'kommo',scope.channel_id));
  for(const value of chosen){
   const [provider,id]=JSON.parse(value);
   if(!rows.has(value))addChannel(provider,{id,name:id||t('agentLegacyKommo')});
  }
  setOptions('aiChannelId',[...rows.values()],chosen);
  const connectScopes=scopes.filter(scope=>scope.provider==='connect');
  if(!changedGroup){
   group.checked=connectScopes.length>0&&connectScopes.every(scope=>scope.allow_group_messages===true);
   group.indeterminate=!group.checked&&connectScopes.some(scope=>scope.allow_group_messages===true);
  }
  group.onchange=()=>{scopeDraft.groupChanged=true;};
  const box=$('aiChannelId');
  const refreshChannels=()=>{
   window.tenantDialogSourcePicker?.attachSelect(box,$('aiChannelSelected'),t('agentChannelsSection'),{searchable:true,chooseLabel:t('agentSelectChannels')});
   renderScopeStatus();
  };
  box.onchange=refreshChannels;
  const selectedStages=new Set(preserved?preserved.stages.map(pair=>JSON.stringify(pair)):
   scopes.filter(row=>['kommo','native_stage','kommo_stage'].includes(row.provider||'kommo')).map(stageKey));
  renderPipelineCards(scopes,selectedStages,scopeDraft.instructions);
  refreshChannels();
  if(!preserved)scopeDraft.initial=readScopeSelections();
  const models=(agentOptions.models||[]).map(model=>typeof model==='string'?{value:model,label:model}:{value:String(model.id||''),label:String(model.label||model.id||'')+modelBudgetLabel(model)+(model.reasoning_levels?.length?' · '+model.reasoning_levels.join(' / '):'')});
  const current=refresh?$('aiAgentModel').value:agent?.model||'';
  if(current&&!models.some(item=>item.value===current))models.push({value:current,label:`${current} (current)`});
  if(agent&&!current)models.unshift({value:'',label:'—'});
  setOptions('aiAgentModel',models,[agent?current:models[0]?.value||'']);
  $('aiAgentModel').disabled=!models.length;
 }
 function serializeAgentScopes({channels,stages,all},existingScopes,instructions,groupOverride){
  const existing=new Map(existingScopes.map(scope=>[scopeKey(scope),scope]));
  const oldKommo=existingScopes.filter(scope=>(scope.provider||'kommo')==='kommo');
  const previousStages=new Set(oldKommo.map(stageKey));
  const previousChannels=new Set(oldKommo.map(scope=>String(scope.channel_id||'')));
  const kommoStages=stages.filter(([kind])=>kind==='kommo').map(([,pipeline,stage])=>[pipeline,stage]);
  const result=all?[{provider:'all_channels'}]:[];
  if(all&&!channels.some(([provider])=>provider==='kommo')){
   for(const [pipeline_id,stage_id] of kommoStages){
    const rule={provider:'kommo_stage',pipeline_id,stage_id,channel_id:'',allow_group_messages:false};
    const key=stageKey(rule);
    result.push({...rule,instructions:instructions[key]??existing.get(scopeKey(rule))?.instructions??''});
   }
  }
  for(const [provider,channel_id] of channels){
   const keys=provider==='kommo'&&kommoStages.length?kommoStages:channel_id?[['','']]:[];
   if(all&&provider==='connect'&&!channel_id)continue;
   for(const [pipeline_id,stage_id] of keys){
    const candidate={provider,pipeline_id,stage_id,channel_id};
    const old=existing.get(scopeKey(candidate)),key=stageKey(candidate);
    if(provider==='kommo'&&!old&&previousStages.has(key)&&previousChannels.has(channel_id))continue;
    result.push({...candidate,instructions:provider==='kommo'&&Object.hasOwn(instructions,key)?instructions[key]:old?.instructions||'',
     allow_group_messages:provider==='connect'&&(groupOverride??(old?.allow_group_messages===true))});
   }
  }
  if(all||channels.some(([provider])=>provider==='connect')){
   for(const [provider,pipeline_id,stage_id] of stages.filter(([kind])=>kind==='native_stage')){
    const scope={provider,pipeline_id,stage_id,channel_id:'',allow_group_messages:false};
    const key=stageKey(scope),old=existing.get(scopeKey(scope));
    result.push({...scope,instructions:Object.hasOwn(instructions,key)?instructions[key]:old?.instructions||''});
   }
  }
  return result;
 }
 function readAgentScopes(existing){
  const selected=readScopeSelections(),previous=existing?.scopes||[];
  const initial=scopeDraft.initial;
  const edited=Object.keys(scopeDraft.instructions).length>0;
  if(existing&&existing.role!=='expert'&&!scopeDraft.groupChanged&&!edited&&JSON.stringify(selected)===JSON.stringify(initial))
   return undefined;
  if(!selected.all&&!selected.channels.length)throw new Error(t('agentMissingChannel'));
  if(selected.channels.some(([provider,id])=>provider==='kommo'&&!id)&&!selected.stages.some(([provider])=>provider==='kommo'))throw new Error(t('agentMissingStages'));
  const effective=serializeAgentScopes(selected,previous,scopeDraft.instructions,
   scopeDraft.groupChanged?$('aiAllowGroupMessages').checked:null);
  const visibleStages=new Set([...$('aiPipelineCards').querySelectorAll('[data-pipeline-stages] option')].map(option=>option.value));
  const retainedChannels=new Set(selected.channels.map(([provider,id])=>channelKey(provider,id)));
  for(const scope of previous){
   if(visibleStages.has(stageKey(scope)))continue;
   const provider=scope.provider||'kommo';
   if((provider==='kommo'&&retainedChannels.has(channelKey('kommo',scope.channel_id)))
      ||(provider==='native_stage'&&(selected.all||selected.channels.some(([kind])=>kind==='connect')))
      ||(provider==='kommo_stage'&&selected.all))
    effective.push(scope);
  }
  return effective;
 }
  function renderCaseDispatch(agent){
    if(document.documentElement.dataset.developerConsultations==='retired')return;
    const policy=agent?.response_policy||{},targets=agentOptions.developer_destinations||[],stored=policy.developer_destinations||[],reserve=policy.developer_reserve_destination;
    const key=row=>row?String(row.channel_id)+'|'+String(row.conversation_id):'',rows=targets.map(row=>({value:key(row),label:(row.customer_name||row.conversation_id)+' · '+(row.channel_name||row.channel_id)}));
    for(const row of [...stored,...(reserve?[reserve]:[])])if(!rows.some(item=>item.value===key(row)))rows.push({value:key(row),label:(row.name||row.customer_name||'Разработчик')+' (нет доступа — проверьте адресата)'});
    const picker=$('aiCaseDeveloperRecipients');picker.dataset.legacyMultiple=String(stored.length>1);
    setOptions('aiCaseDeveloperRecipients',[{value:'',label:stored.length>1?'Выберите основного вместо прежнего списка':'Выберите разработчика'},...rows],stored.length===1?[key(stored[0])]:['']);
    setOptions('aiCaseDeveloperReserve',[{value:'',label:'Без резервного'},...rows],reserve?[key(reserve)]:['']);
    $('aiCaseAutoDispatch').checked=policy.auto_case_dispatch_enabled===true;
    for(const id of ['aiCaseDeveloperRecipients','aiCaseDeveloperReserve']){const field=$(id);field.onchange=renderCaseDispatchStatus;for(const option of field.options)option.dataset.available=String(!option.value||targets.some(row=>key(row)===option.value));}
    $('aiCaseAutoDispatch').onchange=renderCaseDispatchStatus;renderCaseDispatchStatus();
  }
  function renderCaseDispatchStatus(){
    if(document.documentElement.dataset.developerConsultations==='retired')return;
    const toggle=$('aiCaseAutoDispatch'),picker=$('aiCaseDeveloperRecipients'),reserve=$('aiCaseDeveloperReserve'),status=$('aiCaseDispatchStatus');if(!toggle||!picker||!reserve||!status)return;
    const manual=$('aiAgentMode').value!=='automatic';toggle.disabled=manual;picker.disabled=false;reserve.disabled=false;
    const old=selected?.response_policy||{},routeKey=row=>row?String(row.channel_id)+'|'+String(row.conversation_id):'',unchanged=picker.value===((old.developer_destinations||[]).length===1?routeKey(old.developer_destinations[0]):'')&&reserve.value===routeKey(old.developer_reserve_destination),stopping=manual||!toggle.checked;
    const blocked=[...picker.selectedOptions,...reserve.selectedOptions].filter(option=>option.value&&option.dataset.available==='false'&&!(stopping&&unchanged));
    const error=blocked.length?'Отправка заблокирована: проверьте недоступных разработчиков.':reserve.value&&reserve.value===picker.value?'Основной и резервный разработчики должны отличаться.':reserve.value&&!picker.value?'Сначала выберите основного разработчика.':picker.dataset.legacyMultiple==='true'&&!picker.value&&!stopping?'Ранее было несколько получателей. Выберите основного перед сохранением; прежняя настройка пока не изменена.':toggle.checked&&!manual&&!picker.value?'Выберите основного разработчика.':'';
    picker.setCustomValidity(error);reserve.setCustomValidity(error);status.textContent=error||(manual?'Manual Mode: отправку подтверждает сотрудник.':toggle.checked?'Автоматически отправляем только основному разработчику.':'Автоматическая отправка выключена.')+' Резервный не получает сообщения автоматически.';status.dataset.state=error?'warn':'';
  }
  function editAgent(agent,pane='basics'){enableMultiClick('aiChannelId');stashKnowledgeDraft();knowledgeEditorRevision++;window.tenantAITools?.close();selected=agent||null;restoreKnowledgeDraft();$('aiKnowledgeEntry').open=!knowledgeFieldsEmpty();$('aiEditorTitle').textContent=t(agent?'editAgent':'newAgent');$('aiAgentId').value=agent?.id||'';$('aiAgentVersion').value=agent?.version||'';$('aiAgentName').value=agent?.name||'';$('aiAgentMode').value=agent?.mode||'manual';$('aiAgentLanguage').value=agent?.language||'auto';$('aiAgentStyle').value=agent?.style||'balanced';$('aiAgentEnabled').checked=!!agent?.enabled;$('aiAgentDelay').value=Number.isInteger(agent?.delay_seconds)?agent.delay_seconds:40;$('aiAgentInstructions').value=agent?.instructions||'';const responsePolicy=agent?.response_policy||{};const actionBox=$('aiNoAnswerAction');actionBox.querySelector('[data-legacy-action]')?.remove();const retiredPolicy=document.documentElement.dataset.developerConsultations==='retired'&&responsePolicy.action==='consult_developer';if(responsePolicy.action==='consult_developer'&&!retiredPolicy){const option=new Option(t('agentLegacyConsultation'),'consult_developer');option.dataset.legacyAction='';actionBox.add(option);}$('aiNoAnswerEnabled').checked=responsePolicy.enabled===true;$('aiNoAnswerAction').value=retiredPolicy?'handoff':responsePolicy.action||'stop';$('aiNoAnswerFallback').value=responsePolicy.fallback_action||'stop';$('aiNoAnswerLimit').value=String(responsePolicy.max_clarifications||1);$('aiNoAnswerStopReply').value=responsePolicy.stop_reply||'';$('aiNoAnswerEnabled').onchange=translateNoAnswerPolicy;$('aiNoAnswerAction').onchange=translateNoAnswerPolicy;translateNoAnswerPolicy();renderCaseDispatch(agent);renderSchedule(agent);renderScopeOptions(agent);window.aiExpertEditor?.render(agent,agents);updateModeHelp();$('aiAgentMode').onchange=()=>{updateModeHelp();refreshEditorStatus();renderCaseDispatchStatus();};$('aiAgentEnabled').onchange=()=>{updateModeHelp();refreshEditorStatus();};$('aiScheduleEnabled').onchange=syncScheduleUi;$('aiScheduleTimezone').oninput=syncScheduleUi;$('aiTriggerList').innerHTML='';agentTriggers=[];resetTriggerForm();$('aiTriggerEditorDetails').open=false;showEditorSection(pane);markEditorClean();}
 function triggerCopy(){const lang=window.tenantI18n?.language||'az';return({ru:{create:'Создать',edit:'Изменить',copy:'Копировать',enable:'Включить',disable:'Выключить',remove:'Удалить',name:'Название',status:'Активность',condition:'Условие',actions:'Действия',expert:'Связанный Expert',management:'Управление',search:'Поиск по триггерам',allStatus:'Все статусы',active:'Включён',inactive:'Выключен',allActions:'Все действия',empty:'Триггеры не найдены.',confirmDelete:'Удалить этот триггер? Это действие нельзя отменить.',copySuffix:'(копия)',saved:'Триггер сохранён.',copied:'Создана выключенная копия триггера.',deleted:'Триггер удалён.',updated:'Статус триггера обновлён.',previous:'Назад',next:'Далее',of:'из',editSummary:'Создать или изменить триггер',expertOnly:'Внутренние эксперты не запускают клиентские триггеры.',newInquiry:'Новое обращение',phone:'Получен телефон',phrase:'Ключевая фраза',allTeam:'Вся команда',blocked:'Недоступен',noExpert:'Эксперт не привязан',blocked:'Эксперт недоступен для этого агента',load:'Загрузка триггеров…',loadFailed:'Не удалось загрузить триггеры. Повторите попытку.',save:'Сохранить триггер'},az:{create:'Yarat',edit:'Dəyiş',copy:'Kopyala',enable:'Aktiv et',disable:'Söndür',remove:'Sil',name:'Ad',status:'Aktivlik',condition:'Şərt',actions:'Əməliyyatlar',expert:'Bağlı ekspert',management:'İdarəetmə',search:'Triggerlərdə axtar',allStatus:'Bütün statuslar',active:'Aktivdir',inactive:'Söndürülüb',allActions:'Bütün əməliyyatlar',empty:'Trigger tapılmadı.',confirmDelete:'Bu trigger silinsin? Bu əməliyyat geri qaytarılmır.',copySuffix:'(surət)',saved:'Trigger saxlanıldı.',copied:'Trigger söndürülmüş surət kimi yaradıldı.',deleted:'Trigger silindi.',updated:'Trigger statusu yeniləndi.',previous:'Əvvəlki',next:'Növbəti',of:'/',editSummary:'Trigger yarat və ya dəyiş',expertOnly:'Daxili ekspertlər müştəri triggerlərini icra etmir.',newInquiry:'Yeni müraciət',phone:'Telefon alındı',phrase:'Açar ifadə',allTeam:'Bütün komanda',blocked:'Əlçatan deyil',noExpert:'Ekspert qoşulmayıb',blocked:'Ekspert bu agent üçün əlçatan deyil',load:'Triggerlər yüklənir…',loadFailed:'Triggerləri yükləmək olmadı. Yenidən cəhd edin.',save:'Triggeri saxla'},en:{create:'Create',edit:'Edit',copy:'Copy',enable:'Enable',disable:'Disable',remove:'Delete',name:'Name',status:'Status',condition:'Condition',actions:'Actions',expert:'Linked Expert',management:'Manage',search:'Search triggers',allStatus:'All statuses',active:'Enabled',inactive:'Disabled',allActions:'All actions',empty:'No triggers found.',confirmDelete:'Delete this trigger? This cannot be undone.',copySuffix:'(copy)',saved:'Trigger saved.',copied:'A disabled copy of the trigger was created.',deleted:'Trigger deleted.',updated:'Trigger status updated.',previous:'Previous',next:'Next',of:'of',editSummary:'Create or edit trigger',expertOnly:'Internal Experts do not run customer triggers.',newInquiry:'New inquiry',phone:'Phone received',phrase:'Keyword phrase',allTeam:'Whole team',blocked:'Unavailable',noExpert:'No Expert is linked',blocked:'Expert is unavailable for this agent',load:'Loading triggers…',loadFailed:'Could not load triggers. Please try again.',save:'Save trigger'}})[lang]||{};}
 function triggerLayoutCopy(){const lang=window.tenantI18n?.language||'az';return({ru:{basic:'Основные',fields:'Поля триггера',fieldsHint:'Добавьте данные, которые ИИ должен извлечь из разговора. Позже их можно использовать в действиях.',actions:'Действия',advanced:'Дополнительные настройки',collapseAll:'Свернуть все',expandAll:'Развернуть все',cancel:'Отмена',active:'Активно',name:'Название',condition:'Условие',type:'Тип условия',phrase:'Ключевая фраза'},az:{basic:'Əsas',fields:'Trigger sahələri',fieldsHint:'Süni intellektin söhbətdən çıxarmalı olduğu məlumatları əlavə edin. Sonra onları əməliyyatlarda istifadə edə bilərsiniz.',actions:'Əməliyyatlar',advanced:'Əlavə ayarlar',collapseAll:'Hamısını yığ',expandAll:'Hamısını aç',cancel:'Ləğv et',active:'Aktivdir',name:'Ad',condition:'Şərt',type:'Şərt növü',phrase:'Açar ifadə'},en:{basic:'Basics',fields:'Trigger fields',fieldsHint:'Add information AI should extract from the conversation. You can use it in actions later.',actions:'Actions',advanced:'Additional settings',collapseAll:'Collapse all',expandAll:'Expand all',cancel:'Cancel',active:'Active',name:'Name',condition:'Condition',type:'Condition type',phrase:'Key phrase'}})[lang]||{};}
 function installTriggerEditorLayout(){
  const details=$('aiTriggerEditorDetails'),form=details?.querySelector('.ai-trigger-editor-form');
  if(!form||form.dataset.quillLayout==='true')return;
  const directGrids=[...form.children].filter(node=>node.classList?.contains('grid'));
  const initialGrid=directGrids[0],nameLabel=$('aiTriggerName')?.closest('label'),typeLabel=$('aiTriggerType')?.closest('label'),phraseLabel=$('aiTriggerPhrase')?.closest('label'),enabledLabel=$('aiTriggerEnabled')?.closest('label');
  const semantic=$('aiSemanticFields'),semanticCondition=$('aiSemanticText')?.closest('label'),semanticReply=$('aiSemanticReply')?.closest('label');
  if(!initialGrid||!nameLabel||!typeLabel||!phraseLabel||!enabledLabel||!semantic||!semanticCondition)return;
  const make=(tag,cls,text)=>{const node=document.createElement(tag);if(cls)node.className=cls;if(text)node.textContent=text;return node;};
  const card=(key,open=false)=>{const node=make('details','ai-trigger-card ai-trigger-section');node.dataset.triggerSection=key;node.open=open;const summary=make('summary','ai-trigger-card-summary'),title=make('span');title.dataset.triggerLayoutCopy=key;summary.append(title);if(key==='fields'){const hint=make('small');hint.dataset.triggerLayoutCopy='fieldsHint';summary.append(hint);}node.append(summary);const body=make('div','ai-trigger-card-body');node.append(body);return{node,body};};
  const main=make('section','ai-trigger-card ai-trigger-main-card'),mainTitle=make('header','ai-trigger-card-heading');mainTitle.dataset.triggerLayoutCopy='basic';main.append(mainTitle);const mainBody=make('div','ai-trigger-card-body');main.append(mainBody);
  const nameRow=make('div','ai-trigger-name-row'),conditionRow=make('div','ai-trigger-condition-row');
  nameRow.append(nameLabel,enabledLabel);conditionRow.append(typeLabel,phraseLabel);mainBody.append(nameRow,conditionRow,semanticCondition);
  const labelText=(label,key)=>{let span=label.querySelector(':scope > [data-trigger-field-label]');if(!span){span=make('span','');span.dataset.triggerFieldLabel=key;const first=[...label.childNodes].find(node=>node.nodeType===Node.TEXT_NODE&&node.textContent.trim());if(first)first.remove();label.prepend(span);}};
  labelText(nameLabel,'name');labelText(typeLabel,'type');labelText(phraseLabel,'phrase');enabledLabel.classList.add('ai-trigger-enabled');const toggleLabel=enabledLabel.querySelector('[data-trigger-copy="enabled"]');if(toggleLabel)toggleLabel.dataset.triggerLayoutCopy='active';semanticCondition.querySelector('[data-trigger-copy]')?.removeAttribute('data-trigger-copy');semanticCondition.querySelector('span')?.setAttribute('data-trigger-layout-copy','condition');
  const fields=card('fields',false),actions=card('actions',true),advanced=card('advanced',true);
  const fieldsBody=fields.body,advancedSemantic=make('div','ai-trigger-advanced-semantic');
  semanticCondition.dataset.triggerSemanticCondition='';
  const priorityGrid=semantic.querySelector('#aiSemanticPriority')?.closest('.grid'),filters=semantic.querySelector(':scope > details'),preview=semantic.querySelector('[data-trigger-copy="previewOnly"]');
  for(const node of [semanticReply,priorityGrid,filters,preview])if(node)advancedSemantic.append(node);
  const semanticHint=$('aiIntakeHint');if(semanticHint)fieldsBody.append(semanticHint);
  fieldsBody.append(semantic);
  const parameterGrids=directGrids.slice(1);for(const grid of parameterGrids)fieldsBody.append(grid);
  const advancedBody=advanced.body;advancedBody.append(advancedSemantic);
  const order=$('aiTriggerOrderPanel'),picker=form.querySelector('.ai-trigger-action-picker');
  const actionBody=actions.body,bulk=make('div','ai-trigger-accordion-tools');const collapse=make('button','outline');collapse.type='button';collapse.dataset.triggerSectionsToggle='closed';collapse.dataset.triggerLayoutCopy='collapseAll';const expand=make('button','outline');expand.type='button';expand.dataset.triggerSectionsToggle='open';expand.dataset.triggerLayoutCopy='expandAll';bulk.append(collapse,expand);actionBody.append(bulk);if(order)actionBody.append(order);if(picker)actionBody.append(picker);
  const footer=make('footer','ai-trigger-editor-footer');const save=$('aiAddTrigger');if(save){save.classList.remove('outline');save.classList.add('primary');footer.append(save);}const cancel=make('button','outline');cancel.type='button';cancel.dataset.triggerCancel='';cancel.dataset.triggerLayoutCopy='cancel';footer.append(cancel);
  const provider=$('aiTriggerProviderHint'),handoff=$('aiHandoffCapabilityNote');
  for(const node of [main,fields.node,bulk,actions.node,advanced.node,footer]){if(node===bulk)continue;form.append(node);}
  // Keep the global accordion controls immediately above the action card.
  actions.node.before(bulk);if(provider)form.insertBefore(provider,main);if(handoff)form.insertBefore(handoff,main);
  initialGrid.remove();for(const grid of parameterGrids)if(!grid.children.length)grid.remove();
  form.dataset.quillLayout='true';
  const updateVisibility=()=>{const isSemantic=$('aiTriggerType').value==='semantic';semanticCondition.hidden=!isSemantic;advancedSemantic.hidden=!isSemantic;};
  $('aiTriggerType').addEventListener('change',updateVisibility);updateVisibility();
  bulk.addEventListener('click',event=>{const button=event.target.closest('[data-trigger-sections-toggle]');if(!button)return;const open=button.dataset.triggerSectionsToggle==='open';form.querySelectorAll('details.ai-trigger-section').forEach(panel=>panel.open=open);});
  cancel.addEventListener('click',()=>form.querySelector('[data-trigger-return]')?.click());
  $('aiTriggerOrder').addEventListener('click',event=>{const button=event.target.closest('[data-trigger-remove]');if(!button)return;const index=Number(button.dataset.triggerIndex),action=triggerOrder[index];if(!action)return;triggerOrder.splice(index,1);const checkbox=document.querySelector(`[name="aiTriggerAction"][value="${CSS.escape(action)}"]`);if(checkbox)checkbox.checked=false;renderTriggerOrder();});
  document.addEventListener('tenant-language',translateTriggerLayout);translateTriggerLayout();
 }
 function translateTriggerLayout(){const copy=triggerLayoutCopy(),form=$('aiTriggerEditorDetails')?.querySelector('.ai-trigger-editor-form');if(!form)return;form.querySelectorAll('[data-trigger-layout-copy]').forEach(node=>{const value=copy[node.dataset.triggerLayoutCopy];if(value)node.textContent=value;});for(const label of form.querySelectorAll('[data-trigger-field-label]')){const value=copy[label.dataset.triggerFieldLabel];if(value)label.textContent=value;}const type=$('aiTriggerType');if(type){const options=type.options;const language=window.tenantI18n?.language||'az';const values={ru:['Условие по смыслу','Новое обращение','Получен телефон','Ключевая фраза'],az:['Məna üzrə şərt','Yeni müraciət','Telefon alındı','Açar ifadə'],en:['Semantic condition','New inquiry','Phone received','Key phrase']}[language]||[];[...options].forEach((option,index)=>{if(values[index])option.textContent=values[index];});}const cancel=form.querySelector('[data-trigger-cancel]');if(cancel)cancel.textContent=copy.cancel||'Cancel';}
 function triggerTypeLabel(type){const c=triggerCopy();return type==='phone_received'?c.phone:type==='phrase'?c.phrase:c.newInquiry;}
 const crmTriggerTools={crm_capture_phone:'customer.save_phone',crm_read_documents:'crm.documents',crm_create_task:'task.create',crm_create_contact:'contact.create',crm_create_company:'company.create',crm_create_deal:'deal.create',crm_assign_deal:'deal.assign',crm_move_deal:'deal.move',crm_create_case:'case.create',crm_assign_case:'case.assign',crm_comment:'dialog.comment',crm_assign_task:'task.assign',crm_set_task_status:'task.set_status',crm_transfer_dialog:'dialog.transfer'};
 const intakeActions={
   greeting:[],general_question:[],product_question:[],
   manager_request:['crm_create_task','crm_transfer_dialog'],
   qualified_lead:['crm_create_task','crm_create_deal','crm_transfer_dialog'],
   technical_issue:['crm_create_case','crm_assign_case','crm_transfer_dialog'],
   employee_request:['crm_transfer_dialog']
 };
 const intakeUi={
   ru:{title:'Первичная обработка',regular:'Обычный триггер',template:'Подставить шаблон',assignee:'Ответственный',choose:'Выберите сотрудника',due:'Срок задачи после подтверждения, ч',hint:'Действует в режиме «Проверять перед отправкой». Каждое действие CRM подтверждает сотрудник.',labels:['Приветствие','Общий вопрос','Продажи · вопрос о продукте','Продажи · просьба позвонить','Продажи · квалифицированный лид','Поддержка · техническая проблема','Просьба о сотруднике'],sales:['Клиент явно просит, чтобы менеджер связался с ним.', 'Уточни потребность клиента. Для звонка спроси номер, если он неизвестен.','Связаться с клиентом'],support:['Клиент описывает техническую проблему с продуктом или услугой.','Уточни, что именно не работает. Используй связанное обращение, если проблема та же.','Техническая проблема','Проверить описанную проблему']},
   az:{title:'İlkin emal',regular:'Adi trigger',template:'Şablonu tətbiq et',assignee:'Məsul əməkdaş',choose:'Əməkdaşı seçin',due:'Təsdiqdən sonra tapşırığın müddəti, saat',hint:'Yalnız göndərməzdən əvvəl yoxlama rejimində işləyir. Hər CRM əməliyyatını əməkdaş təsdiqləyir.',labels:['Salamlaşma','Ümumi sual','Satış · məhsul sualı','Satış · zəng xahişi','Satış · ixtisaslaşdırılmış müraciət','Dəstək · texniki problem','Əməkdaşla danışmaq xahişi'],sales:['Müştəri açıq şəkildə menecerin onunla əlaqə saxlamasını istəyir.','Müştərinin ehtiyacını dəqiqləşdir. Zəng üçün nömrə məlum deyilsə, onu soruş.','Müştəri ilə əlaqə saxla'],support:['Müştəri məhsul və ya xidmətlə bağlı texniki problem təsvir edir.','Nəyin işləmədiyini dəqiqləşdir. Problem eynidirsə, mövcud müraciətdən istifadə et.','Texniki problem','Təsvir edilən problemi yoxla']},
   en:{title:'Customer intake',regular:'Standard trigger',template:'Use template',assignee:'Responsible employee',choose:'Choose an employee',due:'Task deadline after approval, hours',hint:'Runs in review-before-send mode. An employee approves each CRM action.',labels:['Greeting','General question','Sales · product question','Sales · callback request','Sales · qualified lead','Support · technical problem','Request for an employee'],sales:['The customer explicitly asks a manager to contact them.','Clarify what the customer needs. Ask for a callback number if it is unknown.','Contact the customer'],support:['The customer describes a technical problem with a product or service.','Clarify what is failing. Reuse the linked case if this is the same problem.','Technical problem','Investigate the reported problem']}
 };
 const intakeCopy=()=>intakeUi[window.tenantI18n?.language]||intakeUi.az;
 const salesModes=['fixed','choose','round_robin','least_load'];
 const salesIntents=new Set(['manager_request','qualified_lead']);
 const salesCopy={
   ru:{title:'Передача в отдел продаж',toggle:'Настроить назначение менеджера',help:'Только для отдельного действия «Создать задачу». Здесь не меняется ответственный по диалогу.',mode:'Способ назначения',modes:['Один менеджер','Руководитель выбирает из списка','По очереди','У кого меньше открытых задач продаж'],managers:'Менеджеры',empty:'Не удалось получить список активных сотрудников.',unavailable:'Недоступный сотрудник',fixed:'Выберите одного активного менеджера.',pool:'Выберите от 1 до 32 активных менеджеров.',onlyTask:'Оставьте только действие «Создать задачу» или выключите настройку назначения.',task:'Укажите текст и срок задачи от 1 до 720 часов.'},
   az:{title:'Satış şöbəsinə yönləndirmə',toggle:'Menecer təyinatını qur',help:'Yalnız ayrıca «Tapşırıq yarat» əməliyyatı üçün. Dialoqun məsul əməkdaşı burada dəyişmir.',mode:'Təyinat üsulu',modes:['Bir menecer','Rəhbər siyahıdan seçir','Növbə ilə','Açıq satış tapşırığı ən az olana'],managers:'Menecerlər',empty:'Aktiv əməkdaşların siyahısını almaq olmadı.',unavailable:'Əlçatan olmayan əməkdaş',fixed:'Bir aktiv menecer seçin.',pool:'1–32 aktiv menecer seçin.',onlyTask:'Yalnız «Tapşırıq yarat» əməliyyatını saxlayın və ya təyinat ayarını söndürün.',task:'Tapşırıq mətnini və 1–720 saatlıq müddəti göstərin.'},
   en:{title:'Sales handoff',toggle:'Configure manager assignment',help:'For a standalone Create task action only. This does not reassign the conversation.',mode:'Assignment method',modes:['Fixed manager','Supervisor chooses from the pool','Round robin','Fewest open sales tasks'],managers:'Managers',empty:'The active employee list is unavailable.',unavailable:'Unavailable employee',fixed:'Select one active manager.',pool:'Select 1 to 32 active managers.',onlyTask:'Keep only Create task or turn off manager assignment.',task:'Enter the task text and a deadline of 1 to 720 hours.'}
 };
 const salesText=()=>salesCopy[window.tenantI18n?.language]||salesCopy.az;
 let salesManagers=new Set();
 function salesTaskOnly(){return $('aiTriggerType').value==='semantic'&&salesIntents.has($('aiIntakeIntent').value)&&triggerOrder.length===1&&triggerOrder[0]==='crm_create_task';}
 function activeIntakeEmployees(){return intakeEmployees?.who===profile?.tenant_id+':'+profile?.telegram_id?intakeEmployees.rows:[];}
 function renderSalesHandoff(){
   const c=salesText(),settings=$('aiSalesHandoffSettings'),checkbox=$('aiSalesHandoffEnabled'),mode=$('aiSalesHandoffMode');
   const applicable=$('aiTriggerType').value==='semantic'&&salesIntents.has($('aiIntakeIntent').value);
   $('aiSalesHandoffField').hidden=!applicable||(!salesTaskOnly()&&!checkbox.checked);
   settings.hidden=!checkbox.checked;
   const value=mode.value;
   mode.replaceChildren(...salesModes.map((key,index)=>new Option(c.modes[index],key)));
   mode.value=salesModes.includes(value)?value:'fixed';
   for(const [id,key] of [['Title','title'],['Toggle','toggle'],['Help','help'],['ModeLabel','mode'],['ManagersLabel','managers']])$('aiSalesHandoff'+id).textContent=c[key];
   const staff=new Map(activeIntakeEmployees().filter(row=>Number(row.telegram_id)>0).map(row=>[Number(row.telegram_id),row.display_name]));
   const choices=new Map(staff);
   for(const id of salesManagers)if(!choices.has(id))choices.set(id,c.unavailable+' #'+id);
   $('aiSalesHandoffPool').replaceChildren(...[...choices].map(([id,name])=>{
     const label=document.createElement('label'),input=document.createElement('input');
     label.className='ai-switch-row';
     input.type='checkbox';input.value=String(id);input.checked=salesManagers.has(id);
     input.onchange=()=>{if(input.checked)salesManagers.add(id);else salesManagers.delete(id);};
     label.append(input,document.createTextNode(name));return label;
   }));
   $('aiSalesHandoffPoolHelp').textContent=!staff.size?c.empty:mode.value==='fixed'?c.fixed:c.pool;
 }
 function configuredSalesHandoff(condition){
   const c=salesText(),mode=$('aiSalesHandoffMode').value,manager_ids=[...salesManagers];
   if(!salesTaskOnly())throw new Error(c.onlyTask);
   const active=new Set(activeIntakeEmployees().map(row=>Number(row.telegram_id)));
   if(!salesModes.includes(mode)||!manager_ids.length||manager_ids.length>32||manager_ids.some(id=>!active.has(id))||(mode==='fixed'&&manager_ids.length!==1))throw new Error(mode==='fixed'?c.fixed:c.pool);
   if(!condition.native_task_text.trim()||!Number.isInteger(condition.crm_task_due_hours)||condition.crm_task_due_hours<1||condition.crm_task_due_hours>720)throw new Error(c.task);
   return {semantic:condition.semantic,native_responsible_id:'',native_task_text:condition.native_task_text,crm_task_due_hours:condition.crm_task_due_hours,sales_handoff:{mode,manager_ids}};
 }
 let intakeEmployees=null;
 async function intakeStaff() {
   const who=profile?.tenant_id+':'+profile?.telegram_id, epoch=aiEpoch;
   if(!profile||intakeEmployees?.who===who)return;
   const state={who,rows:[]};
   intakeEmployees=state;
   try{
     const response=await fetch('/api/platform/members',{credentials:'same-origin',cache:'no-store',
       headers:{'X-Tenant-Id':String(profile.tenant_id),'X-User-Id':String(profile.telegram_id)}});
     const data=await response.json();
     if(intakeEmployees!==state||epoch!==aiEpoch)return;
     if(!response.ok||!Array.isArray(data.members))throw Error();
     state.rows=data.members.filter(row=>row.active&&row.display_name&&Number.isSafeInteger(Number(row.telegram_id)));
     renderIntake();
   }catch{
     if(intakeEmployees===state)intakeEmployees=null;
   }
 }
 function renderIntake() {
   const kind=$('aiIntakeIntent'), employee=$('aiIntakeAssignee'), c=intakeCopy();
   const choice=kind.value, target=employee.value;
   kind.replaceChildren(new Option(c.regular,''),
     ...Object.keys(intakeActions).map((value,index)=>new Option(c.labels[index],value)));
   kind.value=choice;
   $('aiIntakeLabel').textContent=c.title;
   const template=$('aiIntakeTemplate');
   template.textContent=c.template;
   template.hidden=!['manager_request','technical_issue'].includes(choice);
   const hint=$('aiIntakeHint');
   hint.hidden=!choice;
   hint.textContent=c.hint;
   const needsEmployee=Boolean(choice&&triggerOrder.some(value=>['crm_create_task','crm_assign_case','crm_transfer_dialog'].includes(value)));
   const salesSelected=salesTaskOnly()&&$('aiSalesHandoffEnabled').checked;
   $('aiIntakeAssigneeField').hidden=!needsEmployee||salesSelected;
   renderSalesHandoff();
   $('aiIntakeAssigneeField').querySelector('span').textContent=c.assignee;
   $('aiIntakeDueField').hidden=!choice||!triggerOrder.includes('crm_create_task');
   $('aiIntakeDueField').querySelector('span').textContent=c.due;
   const rows=activeIntakeEmployees();
   employee.replaceChildren(new Option(c.choose,''),...rows.map(row=>new Option(row.display_name,String(row.telegram_id))));
   if(target&&!Array.from(employee.options).some(option=>option.value===target))employee.add(new Option(c.assignee,target));
   employee.value=target;
   $('aiNativeResponsibleId').closest('label').hidden=Boolean(choice)||
     !['connect','tiktok','instagram','operator_widget'].some(provider=>scopeProviders().has(provider));
 }
 const crmTriggerFields={crm_contact_name:'aiCrmContactName',crm_case_title:'aiCrmCaseTitle',crm_case_description:'aiCrmCaseDescription',crm_case_steps:'aiCrmCaseSteps',crm_comment_text:'aiCrmCommentText',crm_deal_stage_id:'aiCrmDealStageId',crm_task_status:'aiCrmTaskStatus'};
 function triggerActionLabel(action){if(crmTriggerTools[action])return window.tenantAITools?.toolLabel(crmTriggerTools[action])||crmTriggerTools[action];const lang=window.tenantI18n?.language||'az',labels={ru:{call_expert:'Вызвать AI-эксперта',handoff:'Передать менеджеру',handoff_after_reply:'Ответить и передать менеджеру',update_phone:'Записать проверенный телефон в Kommo',move_stage:'Изменить этап Kommo',create_task:'Создать задачу Kommo',native_find_create_contact:'Найти native-контакт',native_find_create_company:'Найти/создать компанию',native_find_create_deal:'Найти/создать сделку',native_move_stage:'Изменить этап native-сделки',native_assign_responsible:'Назначить ответственного',native_create_task:'Создать native-задачу',native_get_deal_status:'Получить статус сделки',native_get_task_status:'Получить статус задачи'},az:{call_expert:'AI ekspertinə müraciət et',handoff:'Əməkdaşa yönləndir',handoff_after_reply:'Cavab ver və əməkdaşa yönləndir',update_phone:'Yoxlanmış telefonu Kommo-da qeyd et',move_stage:'Kommo mərhələsini dəyiş',create_task:'Kommo tapşırığı yarat',native_find_create_contact:'Native kontaktı tap',native_find_create_company:'Şirkəti tap və ya yarat',native_find_create_deal:'Sövdələşməni tap və ya yarat',native_move_stage:'Native sövdələşmənin mərhələsini dəyiş',native_assign_responsible:'Məsul əməkdaşı təyin et',native_create_task:'Native tapşırıq yarat',native_get_deal_status:'Sövdələşmənin statusunu al',native_get_task_status:'Tapşırığın statusunu al'},en:{call_expert:'Ask AI Expert',handoff:'Hand off to manager',handoff_after_reply:'Reply and hand off to manager',update_phone:'Save verified phone in Kommo',move_stage:'Change Kommo stage',create_task:'Create Kommo task',native_find_create_contact:'Find native contact',native_find_create_company:'Find or create company',native_find_create_deal:'Find or create deal',native_move_stage:'Change native deal stage',native_assign_responsible:'Assign responsible employee',native_create_task:'Create native task',native_get_deal_status:'Get deal status',native_get_task_status:'Get task status'}};return labels[lang]?.[action]||labels.az[action]||triggerCopy().allActions;}
 function triggerExpertSummary(trigger){if(!(trigger.actions||[]).includes('call_expert'))return '—';const ids=Array.isArray(trigger.condition?.expert_agent_ids)?trigger.condition.expert_agent_ids:(selected?.expert_policy?.expert_agent_ids||(selected?.expert_policy?.expert_agent_id?[selected.expert_policy.expert_agent_id]:[]));if(!ids.length)return triggerCopy().noExpert;const names=ids.map(id=>{const expert=agents.find(a=>a.id===id);if(!expert||expert.role!=='expert'||!expert.enabled)return null;const allowed=expert.expert_policy?.allowed_primary_ids||[];if(expert.expert_policy?.internal===true&&!allowed.includes(selected?.id))return null;return expert.name;}).filter(Boolean);return names.length?names.join(', '):triggerCopy().blocked;}
 const semanticCopy={
   ru:{semantic:'Условие по смыслу',semanticText:'Когда должно сработать правило?',responseInstructions:'Инструкция для ответа AI',priority:'Приоритет (больше — раньше)',limit:'Лимит на чат (0 — без лимита)',filters:'Дополнительные условия',channel:'Канал',pipeline:'Воронка',stage:'Этап сделки',dialogState:'Состояние диалога',previewOnly:'Проверьте условие в тестовом чате. Рабочие CRM-действия выполняются в порядке списка и по разрешениям на вкладке «Инструменты».',actionSequence:'Порядок действий',chooseActions:'Выбрать действия',enabled:'Триггер включён',any:'Любое значение',waiting:'Ожидает сотрудника',accepted:'В работе',closed:'Завершён',up:'Выше',down:'Ниже',test:'Тестировать'},
   az:{semantic:'Mənaya görə şərt',semanticText:'Qayda nə vaxt işə düşməlidir?',responseInstructions:'AI cavabı üçün təlimat',priority:'Prioritet (yüksək dəyər əvvəl)',limit:'Çat limiti (0 — limitsiz)',filters:'Əlavə şərtlər',channel:'Kanal',pipeline:'Satış xətti',stage:'Sövdələşmə mərhələsi',dialogState:'Dialoqun vəziyyəti',previewOnly:'Şərti test çatında yoxlayın. CRM əməliyyatları siyahı sırası ilə və «Alətlər» icazələrinə uyğun icra olunur.',actionSequence:'Əməliyyatların sırası',chooseActions:'Əməliyyatları seç',enabled:'Trigger aktivdir',any:'İstənilən dəyər',waiting:'Əməkdaş gözləyir',accepted:'İcradadır',closed:'Bağlanıb',up:'Yuxarı',down:'Aşağı',test:'Test et'},
   en:{semantic:'Condition by meaning',semanticText:'When should this rule match?',responseInstructions:'AI reply instructions',priority:'Priority (higher runs first)',limit:'Limit per chat (0 means unlimited)',filters:'Additional conditions',channel:'Channel',pipeline:'Pipeline',stage:'Deal stage',dialogState:'Conversation status',previewOnly:'Test the condition in test chat. CRM actions run in the listed order according to the Tools permissions.',actionSequence:'Action order',chooseActions:'Choose actions',enabled:'Trigger is enabled',any:'Any value',waiting:'Waiting for staff',accepted:'In progress',closed:'Closed',up:'Move up',down:'Move down',test:'Test'}
 };
 let triggerOrder=[];
 const triggerText=key=>(semanticCopy[window.tenantI18n?.language]||semanticCopy.az)[key];
 const triggerFilterIds={channel:'aiSemanticChannel',pipeline:'aiSemanticPipeline',stage:'aiSemanticStage',dialog_state:'aiSemanticState'};
 function triggerOptions(id,rows,value=$(id).value){
   const control=$(id);
   control.replaceChildren(new Option(triggerText('any'),''));
   for(const row of rows)control.add(new Option(row.label,row.value));
   if(value&&!rows.some(row=>row.value===value))control.add(new Option(value,value));
   control.value=value||'';
 }
 function renderTriggerFilters(values={}){
   const current=key=>values[key]??$(triggerFilterIds[key]).value;
   const channels=[...$('aiChannelId').options].filter(option=>option.value).flatMap(option=>{
     const [provider,channel]=JSON.parse(option.value);
     return channel?[{value:provider+':'+channel,label:option.textContent}]:[];
   });
   const pipelines=(agentOptions.pipelines||[]).map(row=>({value:String(row.pipeline_id),label:row.name||row.pipeline_id}));
   const stages=(agentOptions.stages||[]).filter(row=>String(row.pipeline_id)===current('pipeline'))
     .map(row=>({value:String(row.stage_id),label:row.name||row.stage_id}));
   triggerOptions('aiSemanticChannel',channels,current('channel'));
   triggerOptions('aiSemanticPipeline',pipelines,current('pipeline'));
   triggerOptions('aiSemanticStage',stages,current('stage'));
   triggerOptions('aiSemanticState',['waiting','accepted','closed'].map(value=>({value,label:triggerText(value)})),current('dialog_state'));
   $('aiSemanticStage').disabled=!$('aiSemanticPipeline').value;
 }
 function renderTriggerEditor(){
   const kind=$('aiTriggerType').value,semantic=kind==='semantic';
   const intake=$('aiIntakeIntent').value;
   const hasNativeSource=['connect','tiktok','instagram','operator_widget'].some(provider=>scopeProviders().has(provider));
   document.querySelectorAll('[data-ai-trigger-crm-tool]').forEach(label=>{
     const choice=label.querySelector('input');
     label.hidden=!semantic||!hasNativeSource||(intake?!intakeActions[intake].includes(choice.value):choice.value==='crm_transfer_dialog');
     choice.disabled=label.hidden;
     if(label.hidden){choice.checked=false;triggerOrder=triggerOrder.filter(action=>action!==choice.value);}
   });
   for(const choice of document.querySelectorAll('[name=aiTriggerAction]')){
     const label=choice.closest('label');
     if(semantic&&intake&&!label.hasAttribute('data-ai-trigger-crm-tool')){
       choice.disabled=true;choice.checked=false;
       label.dataset.intakeHidden='true';label.hidden=true;
     }else if(label.dataset.intakeHidden){
       delete label.dataset.intakeHidden;label.hidden=false;choice.disabled=false;
     }
     choice.checked=triggerOrder.includes(choice.value);
   }
   $('aiSemanticFields').hidden=!semantic;
   $('aiSemanticText')?.closest('label')?.toggleAttribute('hidden',!semantic);
   $('aiTriggerEditorDetails')?.querySelector('.ai-trigger-advanced-semantic')?.toggleAttribute('hidden',!semantic);
   $('aiTriggerPhraseField').hidden=kind!=='phrase';
   $('aiTriggerType').querySelector('[value=semantic]').textContent=triggerText('semantic');
   document.querySelectorAll('[data-trigger-copy]').forEach(node=>node.textContent=triggerText(node.dataset.triggerCopy));
   renderTriggerFilters();
   renderTriggerOrder();
 }
 function renderTriggerOrder(){
   renderIntake();
   const target=$('aiCrmDealTarget'),targetLabel=$('aiCrmDealTargetField');
   targetLabel.hidden=!triggerOrder.includes('crm_assign_deal')||$('aiTriggerType').value!=='semantic';
   const targetCopy=({ru:['Источник сделки','Из предыдущего шага','Существующая сделка — явный выбор сотрудником'],az:['Sövdələşmə mənbəyi','Əvvəlki addımdan','Mövcud sövdələşmə — əməkdaşın açıq seçimi'],en:['Deal source','From previous step','Existing deal — explicit staff selection']})[window.tenantI18n?.language||'az'];
   $('aiCrmDealTargetHint').textContent=window.tenantAITools?.existingDealHint?.()||'';
   targetLabel.querySelector('span').textContent=targetCopy[0];[...target.options].forEach((option,i)=>option.textContent=targetCopy[i+1]);

   const values={
     ru:['Имя контакта','Заголовок обращения','Описание проблемы','Что требуется сделать','Внутренний комментарий','Целевой этап','Статус задачи','Открыта','Выполнена'],
     az:['Kontaktın adı','Müraciətin başlığı','Problemin təsviri','Nə etmək lazımdır','Daxili şərh','Hədəf mərhələ','Tapşırığın statusu','Açıq','Tamamlanıb'],
     en:['Contact name','Case title','Problem description','Next steps','Internal comment','Target stage','Task status','Open','Completed']
   }[window.tenantI18n?.language||'az'];
   Object.entries(crmTriggerFields).forEach(([key],index)=>{
     const field=document.querySelector('[data-ai-crm-param="'+key+'"]');
     const action={crm_contact_name:'crm_create_contact',crm_comment_text:'crm_comment',crm_deal_stage_id:'crm_move_deal',crm_task_status:'crm_set_task_status'}[key]||'crm_create_case';
     if(field){
       field.hidden=!triggerOrder.includes(action)||(key==='crm_case_description'&&$('aiIntakeIntent').value==='technical_issue');
       field.querySelector('span').textContent=values[index];
       if(key==='crm_task_status'){
         const options=field.querySelector('select').options;
         [options[1].textContent,options[2].textContent]=values.slice(-2);
       }
     }
   });
   $('aiTriggerOrderPanel').hidden=!triggerOrder.length;
   $('aiTriggerOrder').innerHTML=triggerOrder.map((action,index)=>`<li class="ai-trigger-order-item"><span class="ai-trigger-order-grip" aria-hidden="true">↕</span><strong>${esc(triggerActionLabel(action))}</strong><span class="ai-trigger-order-controls">
     <button type="button" class="outline" aria-label="${esc(triggerText('up')+' · '+triggerActionLabel(action))}" data-trigger-move="-1" data-trigger-index="${index}" ${index?'':'disabled'}>↑</button>
     <button type="button" class="outline" aria-label="${esc(triggerText('down')+' · '+triggerActionLabel(action))}" data-trigger-move="1" data-trigger-index="${index}" ${index<triggerOrder.length-1?'':'disabled'}>↓</button>
     <button type="button" class="outline danger" aria-label="${esc(({ru:'Удалить действие',az:'Əməliyyatı sil',en:'Remove action'}[window.tenantI18n?.language||'az'])+' · '+triggerActionLabel(action))}" data-trigger-remove data-trigger-index="${index}">×</button>
   </span></li>`).join('');
 }
 function setSemanticRule(value={}){
   renderIntake();
   $('aiIntakeIntent').value=value.intake||'';
   const sales=value.salesHandoff;
   $('aiSalesHandoffEnabled').checked=!!sales;
   $('aiSalesHandoffMode').value=salesModes.includes(sales?.mode)?sales.mode:'fixed';
   salesManagers=new Set((Array.isArray(sales?.manager_ids)?sales.manager_ids:[]).filter(id=>Number.isSafeInteger(id)&&id>0));
   $('aiIntakeAssignee').replaceChildren(new Option(intakeCopy().assignee,$('aiNativeResponsibleId').value));
   $('aiIntakeDueHours').value=value.dueHours||'';
   if(value.intake)void intakeStaff();
   $('aiSemanticText').value=value.text||'';
   $('aiSemanticReply').value=value.instructions||'';
   $('aiSemanticPriority').value=value.priority??50;
   $('aiSemanticLimit').value=value.limit??1;
   renderTriggerFilters(Object.fromEntries(Object.keys(triggerFilterIds).map(key=>[key,value[key]||''])));
 }
 function translateTriggerUi(){renderTriggerEditor();const c=triggerCopy(),lang=window.tenantI18n?.language||'az';const set=(id,value)=>{const node=$(id);if(node)node.textContent=value;};set('aiTriggerManagementTitle',t('triggers'));set('aiTriggerManagementDescription',({ru:'Условия, при которых AI выполняет определённые действия.',az:'Şərtlər yarandıqda AI-nin icra etdiyi əməliyyatlar.',en:'Conditions under which AI performs defined actions.'})[lang]);set('aiTriggerCreate',c.create);set('aiTriggerEditorSummary',c.editSummary);set('aiAddTrigger',selectedTrigger?c.edit:c.save);const q=$('aiTriggerSearch');if(q)q.placeholder=c.search;const status=$('aiTriggerStatusFilter');if(status){status.options[0].text=c.allStatus;status.options[1].text=c.active;status.options[2].text=c.inactive;}const filter=$('aiTriggerActionFilter');if(filter){const chosen=filter.value,values=[...new Set([...document.querySelectorAll('[name=aiTriggerAction]')].map(x=>x.value))];filter.innerHTML=`<option value="">${esc(c.allActions)}</option>`+values.map(value=>`<option value="${esc(value)}">${esc(triggerActionLabel(value))}</option>`).join('');filter.value=values.includes(chosen)?chosen:'';}document.querySelectorAll('[name=aiTriggerAction]').forEach(box=>{const label=box.closest('label'),text=[...(label?.childNodes||[])].find(node=>node.nodeType===Node.TEXT_NODE);if(text)text.textContent=' '+triggerActionLabel(box.value);});set('aiTriggerPrevious',c.previous);set('aiTriggerNext',c.next);}
 function makeTriggerPayload(){const kind=$('aiTriggerType').value,actions=[...triggerOrder],condition={...(window.aiExpertEditor?.triggerTargets()||{}),phrase:$('aiTriggerPhrase').value,target_stage_id:$('aiTriggerStage').value,task_text:$('aiTriggerTask').value,native_company_name:$('aiNativeCompanyName').value,native_deal_title:$('aiNativeDealTitle').value,native_pipeline_id:$('aiNativePipelineId').value,native_stage_id:$('aiNativeStageId').value,native_responsible_id:$('aiNativeResponsibleId').value?Number($('aiNativeResponsibleId').value):'',native_task_text:$('aiNativeTaskText').value,native_task_id:$('aiNativeTaskId').value};for(const [key,id] of Object.entries(crmTriggerFields)){if($(id)?.value.trim())condition[key]=$(id).value;}if(kind==='semantic'){
  condition.phrase='';
  if(actions.includes('crm_assign_deal')&&$('aiCrmDealTarget').value==='existing')condition.crm_deal_target='existing';
  condition.semantic={text:$('aiSemanticText').value,instructions:$('aiSemanticReply').value,
    priority:$('aiSemanticPriority').valueAsNumber,limit:$('aiSemanticLimit').valueAsNumber,
    ...Object.fromEntries(Object.entries(triggerFilterIds).map(([key,id])=>[key,$(id).value]))};
  if($('aiIntakeIntent').value){
    condition.semantic.intake=$('aiIntakeIntent').value;
    condition.native_responsible_id=$('aiIntakeAssignee').value?Number($('aiIntakeAssignee').value):'';
    if(actions.includes('crm_create_task')&&$('aiIntakeDueHours').value)condition.crm_task_due_hours=$('aiIntakeDueHours').valueAsNumber;
  }
 }const sales=kind==='semantic'&&salesIntents.has(condition.semantic?.intake)&&$('aiSalesHandoffEnabled').checked;return{name:$('aiTriggerName').value,trigger_type:kind==='semantic'?'phrase':kind,condition:sales?configuredSalesHandoff(condition):condition,actions,enabled:$('aiTriggerEnabled').checked};}
 function resetTriggerForm(){selectedTrigger=null;$('aiCrmDealTarget').value='previous';Object.values(crmTriggerFields).forEach(id=>{if($(id))$(id).value='';});['aiTriggerName','aiTriggerPhrase','aiTriggerStage','aiTriggerTask','aiNativeCompanyName','aiNativeDealTitle','aiNativePipelineId','aiNativeStageId','aiNativeResponsibleId','aiNativeTaskText','aiNativeTaskId'].forEach(id=>{if($(id))$(id).value='';});if($('aiTriggerType'))$('aiTriggerType').value='semantic';document.querySelectorAll('[name=aiTriggerAction]').forEach(box=>box.checked=false);if($('aiTriggerEnabled'))$('aiTriggerEnabled').checked=false;if($('aiTriggerHelpers'))[...$('aiTriggerHelpers').options].forEach(x=>x.selected=false);if($('aiAddTrigger'))$('aiAddTrigger').textContent=triggerCopy().save;triggerOrder=[];setSemanticRule();renderTriggerEditor();}
 function editTrigger(trigger,navigate=true){selectedTrigger=trigger;const condition=trigger.condition||{};$('aiCrmDealTarget').value=condition.crm_deal_target==='existing'?'existing':'previous';for(const [key,id] of Object.entries(crmTriggerFields)){if($(id))$(id).value=condition[key]||'';}$('aiTriggerName').value=trigger.name||'';$('aiTriggerType').value=condition.semantic?'semantic':trigger.trigger_type||'new_inquiry';$('aiTriggerPhrase').value=condition.phrase||'';$('aiTriggerStage').value=condition.target_stage_id||'';$('aiTriggerTask').value=condition.task_text||'';$('aiNativeCompanyName').value=condition.native_company_name||'';$('aiNativeDealTitle').value=condition.native_deal_title||'';$('aiNativePipelineId').value=condition.native_pipeline_id||'';$('aiNativeStageId').value=condition.native_stage_id||'';$('aiNativeResponsibleId').value=condition.native_responsible_id||'';$('aiNativeTaskText').value=condition.native_task_text||'';$('aiNativeTaskId').value=condition.native_task_id||'';const ids=condition.expert_agent_ids||[];if($('aiTriggerHelpers'))[...$('aiTriggerHelpers').options].forEach(option=>option.selected=ids.includes(option.value));triggerOrder=[...(trigger.actions||[])];setSemanticRule({...condition.semantic,dueHours:condition.crm_task_due_hours,salesHandoff:condition.sales_handoff});renderTriggerEditor();$('aiTriggerEnabled').checked=trigger.enabled===true;$('aiAddTrigger').textContent=triggerCopy().edit;$('aiTriggerEditorDetails').open=true;setTriggerEditorPage(true,navigate);$('aiTriggerName').focus();}
 function renderTriggerTable(){const host=$('aiTriggerList');if(!host)return;const c=triggerCopy(),needle=($('aiTriggerSearch')?.value||'').trim().toLocaleLowerCase(),status=$('aiTriggerStatusFilter')?.value||'',action=$('aiTriggerActionFilter')?.value||'';let rows=agentTriggers.filter(row=>(!status||(status==='active'?row.enabled:!row.enabled))&&(!action||(row.actions||[]).includes(action)));rows=rows.filter(row=>[row.name,triggerTypeLabel(row.trigger_type),row.condition?.phrase,row.condition?.semantic?.text,(row.actions||[]).map(triggerActionLabel).join(' '),triggerExpertSummary(row)].join(' ').toLocaleLowerCase().includes(needle));const total=rows.length,pages=Math.max(1,Math.ceil(total/triggerPageSize));triggerPage=Math.min(triggerPage,pages);rows=rows.slice((triggerPage-1)*triggerPageSize,triggerPage*triggerPageSize);if(!rows.length)host.innerHTML=`<div class="ai-trigger-empty">${esc(c.empty)}</div>`;else{const labels=[c.name,c.status,c.condition,c.actions,c.expert,c.management];host.innerHTML=`<table class="ai-trigger-table"><thead><tr>${labels.map(x=>`<th>${esc(x)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>{const acts=(row.actions||[]).map(triggerActionLabel),condition=row.condition?.semantic?.text||(row.trigger_type==='phrase'?(row.condition?.phrase||''):triggerTypeLabel(row.trigger_type)),expert=triggerExpertSummary(row);return `<tr><td data-label="${esc(c.name)}"><b>${esc(row.name)}</b></td><td data-label="${esc(c.status)}"><button type="button" role="switch" class="ai-trigger-switch" aria-checked="${row.enabled===true}" aria-label="${esc(row.enabled?c.disable:c.enable)}" data-trigger-toggle="${esc(row.id)}"><span></span></button></td><td data-label="${esc(c.condition)}">${esc(condition||'—')}</td><td data-label="${esc(c.actions)}">${esc(acts.join(', ')||'—')}</td><td data-label="${esc(c.expert)}">${esc(expert)}</td><td data-label="${esc(c.management)}"><div class="trigger-actions"><button type="button" class="outline" data-trigger-edit="${esc(row.id)}">${esc(c.edit)}</button><button type="button" class="outline" data-trigger-copy="${esc(row.id)}">${esc(c.copy)}</button>${row.condition?.semantic?`<button type="button" class="outline" data-trigger-test="${esc(row.id)}">${esc(triggerText('test'))}</button>`:''}<button type="button" class="outline danger" data-trigger-delete="${esc(row.id)}">${esc(c.remove)}</button></div></td></tr>`;}).join('')}</tbody></table>`;}
  const from=total?(triggerPage-1)*triggerPageSize+1:0,to=Math.min(triggerPage*triggerPageSize,total);$('aiTriggerCount').textContent=`${from}–${to} ${c.of} ${total}`;$('aiTriggerPrevious').disabled=triggerPage<=1;$('aiTriggerNext').disabled=triggerPage>=pages;
  host.querySelectorAll('[data-trigger-edit]').forEach(button=>button.onclick=()=>{const row=agentTriggers.find(x=>x.id===button.dataset.triggerEdit);if(row)editTrigger(row);});
  host.querySelectorAll('[data-trigger-copy]').forEach(button=>button.onclick=async()=>{const row=agentTriggers.find(x=>x.id===button.dataset.triggerCopy);if(!row||!selected)return;button.disabled=true;try{const suffix=` ${c.copySuffix}`,name=row.name.slice(0,120-suffix.length)+suffix;await api(`agents/${selected.id}/triggers`,'POST',{name,trigger_type:row.trigger_type,condition:row.condition||{},actions:row.actions||[],enabled:false});await loadTriggers();notice(c.copied);}catch(error){notice(window.aiExpertEditor?.error(error.message)||error.message);}finally{button.disabled=false;}});
  host.querySelectorAll('[data-trigger-test]').forEach(button=>button.onclick=()=>window.tenantAITesting?.open(selected.id,button.dataset.triggerTest));
  host.querySelectorAll('[data-trigger-toggle]').forEach(button=>button.onclick=async()=>{const row=agentTriggers.find(x=>x.id===button.dataset.triggerToggle);if(!row||!selected)return;button.disabled=true;try{await api(`agents/${selected.id}/triggers/${row.id}`,'PATCH',{enabled:row.enabled!==true,expected_version:Number(row.version)});await loadTriggers();notice(c.updated);}catch(error){notice(window.aiExpertEditor?.error(error.message)||error.message);button.disabled=false;}});
  host.querySelectorAll('[data-trigger-delete]').forEach(button=>button.onclick=async()=>{const row=agentTriggers.find(x=>x.id===button.dataset.triggerDelete);if(!row||!selected||!confirm(c.confirmDelete))return;button.disabled=true;try{await api(`agents/${selected.id}/triggers/${row.id}`,'DELETE',{});await loadTriggers();notice(c.deleted);}catch(error){notice(window.aiExpertEditor?.error(error.message)||error.message);button.disabled=false;}});
 }
 async function loadTriggers(){const epoch=++triggerLoadEpoch;if(!selected){agentTriggers=[];const note=$('aiTriggerExpertNote'),form=$('aiTriggerEditorDetails'),create=$('aiTriggerCreate');if(note){note.textContent=triggerCopy().expertOnly;note.hidden=false;}if(form)form.hidden=true;if(create)create.hidden=true;renderTriggerTable();return;}const note=$('aiTriggerExpertNote'),create=$('aiTriggerCreate'),form=$('aiTriggerEditorDetails');if(selected.role==='expert'){if(note){note.textContent=triggerCopy().expertOnly;note.hidden=false;}if(create)create.hidden=true;if(form)form.hidden=true;agentTriggers=[];renderTriggerTable();return;}if(note)note.hidden=true;if(create)create.hidden=false;if(form)form.hidden=false;const agentId=selected.id,c=triggerCopy(),host=$('aiTriggerList');if(host)host.innerHTML=`<div class="ai-trigger-empty" role="status" aria-live="polite">${esc(c.load)}</div>`;try{const rows=await api(`agents/${agentId}/triggers`);if(epoch!==triggerLoadEpoch||selected?.id!==agentId)return;agentTriggers=Array.isArray(rows)?rows:[];triggerPage=1;translateTriggerUi();renderTriggerTable();restoreTriggerRoute();}catch(error){if(epoch!==triggerLoadEpoch||selected?.id!==agentId)return;if(host)host.innerHTML=`<div class="ai-trigger-empty" role="alert">${esc(c.loadFailed)} ${esc(error.message||'')}</div>`;const count=$('aiTriggerCount');if(count)count.textContent='';}}
 function triggerEditorSnapshot(){return JSON.stringify([...$('aiTriggerEditorDetails').querySelectorAll('input,select,textarea')].map(el=>[el.name||el.id,el.type==='checkbox'||el.type==='radio'?el.checked:el.multiple?[...el.selectedOptions].map(x=>x.value):el.value]));}
 let triggerEditorBaseline='';
 function confirmTriggerLeave(){if(!triggerEditorBaseline||triggerEditorSnapshot()===triggerEditorBaseline)return true;return confirm(({ru:'Оставить несохранённые изменения триггера?',az:'Triqqerin yadda saxlanılmamış dəyişikliklərini tərk edirsiniz?',en:'Discard unsaved trigger changes?'})[window.tenantI18n?.language||'az']);}
 function triggerRoute(id,replace=false){const url=new URL(location.href);if(id)url.searchParams.set('ai_trigger',id);else url.searchParams.delete('ai_trigger');if(url.href!==location.href)history[replace?'replaceState':'pushState']({...history.state},'',url);}
 function restoreTriggerRoute(){const params=new URLSearchParams(location.search);if(params.get('view')!=='ai_agents'||params.get('ai_section')!=='triggers'||!selected)return;const id=params.get('ai_trigger');const pane=document.querySelector('[data-ai-editor-section=triggers]');if(!id){if(pane?.classList.contains('ai-trigger-editing')){if(!confirmTriggerLeave()){triggerRoute(selectedTrigger?.id||'new',true);return;}setTriggerEditorPage(false,false);$('aiTriggerEditorDetails').open=false;resetTriggerForm();updateEditorDirty();}return;}if(pane?.classList.contains('ai-trigger-editing')&&(selectedTrigger?.id||'new')===id)return;if(id==='new'){if(pane?.classList.contains('ai-trigger-editing')&&!confirmTriggerLeave()){triggerRoute(selectedTrigger?.id||'new',true);return;}resetTriggerForm();$('aiTriggerEditorDetails').open=true;setTriggerEditorPage(true,false);return;}const row=agentTriggers.find(item=>String(item.id)===id);if(row){if(pane?.classList.contains('ai-trigger-editing')&&!confirmTriggerLeave()){triggerRoute(selectedTrigger?.id||'new',true);return;}editTrigger(row,false);}}
 window.addEventListener('popstate',restoreTriggerRoute);
 function setTriggerEditorPage(active,navigate=true){if(navigate)triggerRoute(active?(selectedTrigger?.id||'new'):null);const pane=document.querySelector('[data-ai-editor-section=triggers]');if(!pane)return;pane.classList.toggle('ai-trigger-editing',active);if(active&&selectedTrigger)pane.querySelector('[data-trigger-section=fields]')?.setAttribute('open','');if(active)triggerEditorBaseline=triggerEditorSnapshot();else triggerEditorBaseline='';let back=pane.querySelector('[data-trigger-return]');if(!back){back=document.createElement('button');back.type='button';back.className='outline';back.dataset.triggerReturn='';back.onclick=()=>{if(!confirmTriggerLeave())return;setTriggerEditorPage(false);$('aiTriggerEditorDetails').open=false;resetTriggerForm();updateEditorDirty();};const header=document.createElement('header');header.className='ai-trigger-editor-heading';const breadcrumb=document.createElement('div');breadcrumb.className='sub';breadcrumb.dataset.triggerBreadcrumb='';const title=document.createElement('h2');title.dataset.triggerTitle='';header.append(back,breadcrumb,title);$('aiTriggerEditorDetails').querySelector('.ai-trigger-editor-form').prepend(header);}const lang=window.tenantI18n?.language||'az',label=({ru:'Триггеры',az:'Triqqerlər',en:'Triggers'})[lang],heading=(selectedTrigger?({ru:'Редактирование',az:'Redaktə',en:'Edit'}):({ru:'Новый триггер',az:'Yeni triqqer',en:'New trigger'}))[lang];back.textContent=({ru:'← К триггерам',az:'← Triqqerlərə',en:'← Triggers'})[lang];pane.querySelector('[data-trigger-breadcrumb]').textContent=[selected?.name,label,heading].filter(Boolean).join(' › ');pane.querySelector('[data-trigger-title]').textContent=heading+(selectedTrigger?.name?' '+selectedTrigger.name:'');}
 function beginCreateTrigger(){resetTriggerForm();$('aiTriggerEditorDetails').open=true;setTriggerEditorPage(true);$('aiTriggerName').focus();}
 function bindTriggerManagement(){translateTriggerUi();
  $('aiTriggerType').onchange=renderTriggerEditor;
  const transfer=document.createElement('label'),transferInput=document.createElement('input');
  transfer.dataset.aiTriggerCrmTool='';
  transferInput.type='checkbox';
  transferInput.name='aiTriggerAction';
  transferInput.value='crm_transfer_dialog';
  transfer.append(transferInput,document.createTextNode(' '+triggerActionLabel(transferInput.value)));
  document.querySelector('.ai-trigger-action-picker').append(transfer);
  $('aiSalesHandoffEnabled').onchange=()=>{renderIntake();if($('aiSalesHandoffEnabled').checked)void intakeStaff();};
  $('aiSalesHandoffMode').onchange=renderSalesHandoff;
  $('aiIntakeIntent').onchange=()=>{
    const value=$('aiIntakeIntent').value,allowed=intakeActions[value];
    if(!salesIntents.has(value)){$('aiSalesHandoffEnabled').checked=false;salesManagers.clear();}

    if(allowed)triggerOrder=triggerOrder.filter(action=>allowed.includes(action));
    else triggerOrder=triggerOrder.filter(action=>action!=='crm_transfer_dialog');
    renderTriggerEditor();
    if(value)void intakeStaff();
  };
  $('aiIntakeTemplate').onclick=()=>{
    const choice=$('aiIntakeIntent').value,c=intakeCopy();
    const preset=choice==='manager_request'?c.sales:c.support;
    $('aiTriggerName').value=c.labels[Object.keys(intakeActions).indexOf(choice)];
    $('aiSemanticText').value=preset[0];
    $('aiSemanticReply').value=preset[1];
    $('aiSemanticLimit').value=0;
    if(choice==='manager_request'){
      $('aiNativeTaskText').value=preset[2];$('aiIntakeDueHours').value=24;
      triggerOrder=['crm_create_task'];
    }else{
      $('aiCrmCaseTitle').value=preset[2];$('aiCrmCaseSteps').value=preset[3];
      triggerOrder=['crm_create_case','crm_assign_case'];
    }
    $('aiTriggerEnabled').checked=false;
    renderTriggerEditor();
  };
  $('aiSemanticPipeline').onchange=()=>renderTriggerFilters({stage:''});
  document.querySelectorAll('[name=aiTriggerAction]').forEach(box=>box.onchange=()=>{
    if(box.checked){if(triggerOrder.length>=4){box.checked=false;return;}triggerOrder.push(box.value);}
    else triggerOrder=triggerOrder.filter(action=>action!==box.value);
    renderTriggerOrder();
  });
  $('aiTriggerOrder').onclick=event=>{
    const button=event.target.closest('[data-trigger-move]');if(!button)return;
    const index=Number(button.dataset.triggerIndex),target=index+Number(button.dataset.triggerMove);
    if(target<0||target>=triggerOrder.length)return;
    [triggerOrder[index],triggerOrder[target]]=[triggerOrder[target],triggerOrder[index]];
    renderTriggerOrder();
    $('aiTriggerOrder').querySelector(`[data-trigger-index="${target}"][data-trigger-move="${button.dataset.triggerMove}"]:enabled`)?.focus();
  };
$('aiTriggerCreate').onclick=beginCreateTrigger;$('aiTriggerSearch').oninput=()=>{triggerPage=1;renderTriggerTable();};$('aiTriggerStatusFilter').onchange=()=>{triggerPage=1;renderTriggerTable();};$('aiTriggerActionFilter').onchange=()=>{triggerPage=1;renderTriggerTable();};$('aiTriggerPrevious').onclick=()=>{triggerPage=Math.max(1,triggerPage-1);renderTriggerTable();};$('aiTriggerNext').onclick=()=>{triggerPage++;renderTriggerTable();};}
 function agentEditorCopy(){
  return ({
   ru:{save:'Сохранить изменения',saving:'Сохраняю…',knowledge:'База знаний агента',scope:'Доступные знания',company:'Агент использует материалы компании, доступные для AI.',expert:'Эксперт использует доступные материалы компании и свои отдельные источники.',notSaved:'Сначала сохраните агента.',open:'Открыть Центр знаний',add:'Добавить источник',title:'Название источника',text:'Текст',addText:'Добавить текст',fileTitle:'Название файла',upload:'Загрузить файл',back:'Вернуться к настройкам агента'},
   az:{save:'Dəyişiklikləri saxla',saving:'Saxlanılır…',knowledge:'Agentin bilik bazası',scope:'Əlçatan materiallar',company:'Agent AI üçün əlçatan olan şirkət materiallarından istifadə edir.',expert:'Ekspert şirkətin əlçatan materiallarından və öz ayrıca mənbələrindən istifadə edir.',notSaved:'Əvvəlcə agenti saxlayın.',open:'Bilik Mərkəzini aç',add:'Mənbə əlavə et',title:'Mənbənin adı',text:'Mətn',addText:'Mətn əlavə et',fileTitle:'Faylın adı',upload:'Faylı yüklə',back:'Agentin ayarlarına qayıt'},
   en:{save:'Save changes',saving:'Saving…',knowledge:'Agent knowledge base',scope:'Available knowledge',company:'This agent uses company material available to AI.',expert:'This expert uses available company material and its own separate sources.',notSaved:'Save the agent first.',open:'Open Knowledge Center',add:'Add a source',title:'Source title',text:'Text',addText:'Add text',fileTitle:'File title',upload:'Upload file',back:'Back to agent settings'}
  })[window.tenantI18n?.language||'az'];
 }
 function renderKnowledgeOverview(){
  const pane=document.querySelector('[data-ai-editor-section="knowledge"]'),c=agentEditorCopy();
  if(!pane)return;
  for(const label of pane.querySelectorAll('[data-agent-knowledge-copy]'))label.textContent=c[label.dataset.agentKnowledgeCopy];
  $('aiKnowledgeScopeSummary').textContent=!selected?.id?c.notSaved:selected.role==='expert'?c.expert:c.company;
  $('aiKnowledgeEntry').hidden=!selected?.id;
  const url=new URL('/app',location.origin);url.searchParams.set('view','knowledge_center');
  if(selected?.id)url.searchParams.set('agent_id',selected.id);
  pane.querySelector('[data-knowledge-center-link]').href=url.pathname+url.search;
 }
 // Retain the existing post-write list visibility check, but do not fetch or
 // render the company's full source catalog on entering the agent's card.
 async function loadKnowledgeAfterSave(){
  const revision=++knowledgeLoadRevision,epoch=aiEpoch,agentId=selected?.id;
  const allRows=await api('knowledge');
  if(revision!==knowledgeLoadRevision||epoch!==aiEpoch||selected?.id!==agentId)return null;
  return allRows.filter(row=>!row.agent_id||row.agent_id===agentId);
 }
 function renderAgentSave(){
  const button=$('aiSaveAgent'),pending=!!agentSave;
  button.disabled=pending;button.setAttribute('aria-busy',String(pending));
  button.textContent=agentEditorCopy()[pending?'saving':'save'];
  $('aiCancelAgent').disabled=pending;
  $('aiAgentEditor').inert=pending;
 }
 document.addEventListener('tenant-language',()=>{renderAgentSave();renderKnowledgeOverview();});

  async function setConversationAction(conversation,action,{provider='kommo',channelId='',reason=''}={}){return api(`conversations/${encodeURIComponent(conversation)}/${action}`,'POST',{reason:reason||`manager_${action}`,provider,channel_id:channelId})}
 $('aiSaveSettings').onclick=async()=>{try{const patch={enabled:$('aiAgentsEnabled').checked,emergency_stop:$('aiCompanyEmergencyStop').checked,auto_send_enabled:$('aiAutoSend').checked,crm_actions_enabled:$('aiCrmActions').checked,native_crm_actions_enabled:$('aiNativeCrmActions').checked,max_replies_per_chat:Number($('aiReplyLimit').value),company_instructions:$('aiCompanyInstructions').value,support_case_extraction_mode:$('aiSupportCaseExtractionMode').value,support_case_extraction_channels:[...$('aiSupportCaseChannels').selectedOptions].map(option=>option.value)};if($('aiCompanyMode').value!==effectiveCompanyMode)patch.operating_mode=$('aiCompanyMode').value;settings=await api('agents/settings','PATCH',patch);renderCompanyControls();renderCompanyStatus();notice(t('savedCompany'))}catch(e){await load();notice(window.aiExpertEditor?.error(e.message)||e.message)}};
 $('aiNewAgent').onclick=()=>editAgent(null);$('aiCancelAgent').onclick=()=>{if(!confirmDiscardEditor())return;selected=null;returnEditorHome();};
  $('aiSaveAgent').onclick=async()=>{if(agentSave)return;const request={epoch:aiEpoch,editor:knowledgeEditorRevision,pane:$('aiAgentEditor').dataset.aiActivePane};try{const expertSettings=window.aiExpertEditor?.read()||{role:'primary',expert_policy:{}},isExpert=expertSettings.role==='expert',existing=agents.find(item=>item.id===$('aiAgentId').value),delay=Number($('aiAgentDelay').value),schedule=readSchedule();const scopes=isExpert?[]:readAgentScopes(existing);if(!Number.isInteger(delay)||delay<0||delay>300)throw new Error('Задержка должна быть целым числом от 0 до 300 секунд.');if($('aiScheduleEnabled').checked){const problem=scheduleProblem(schedule);if(problem)throw new Error(t(problem));}renderCaseDispatchStatus();if($('aiCaseDeveloperRecipients').validationMessage)throw new Error($('aiCaseDeveloperRecipients').validationMessage);const developerRoute=value=>{if(!value)return null;const [channel_id,...parts]=value.split('|');return{channel_id,conversation_id:parts.join('|')}};const data={...expertSettings,name:$('aiAgentName').value,instructions:$('aiAgentInstructions').value,enabled:$('aiAgentEnabled').checked,mode:isExpert?'manual':$('aiAgentMode').value,model:$('aiAgentModel').value,language:$('aiAgentLanguage').value,style:$('aiAgentStyle').value,delay_seconds:delay,schedule,scopes,response_policy:{enabled:$('aiNoAnswerEnabled').checked,action:$('aiNoAnswerAction').value,...($('aiNoAnswerAction').value==='consult_developer'?{developer_id:existing.response_policy.developer_id}:{}),fallback_action:$('aiNoAnswerFallback').value,max_clarifications:Number($('aiNoAnswerLimit').value),stop_reply:$('aiNoAnswerStopReply').value,auto_case_dispatch_enabled:$('aiCaseAutoDispatch').checked&&$('aiAgentMode').value==='automatic',...($('aiCaseDeveloperRecipients').dataset.legacyMultiple==='true'&&!$('aiCaseDeveloperRecipients').value?{developer_destinations:existing?.response_policy?.developer_destinations||[]}:{developer_routing:'primary_reserve',developer_destinations:[$('aiCaseDeveloperRecipients').value].filter(Boolean).map(developerRoute),developer_reserve_destination:developerRoute($('aiCaseDeveloperReserve').value)})},safety:{protect_internal:true,verified_facts:true,block_adult:true,block_prompt_injection:true,scope_only:true}};const id=$('aiAgentId').value;if(id){data.expected_version=Number($('aiAgentVersion').value);delete data.safety;if(data.scopes===undefined)delete data.scopes;if(data.model===(existing?.model||''))delete data.model;}agentSave=request;renderAgentSave();notice('');
  const saved=await api(id?`agents/${id}`:'agents',id?'PATCH':'POST',data);
  if(request.epoch!==aiEpoch||request.editor!==knowledgeEditorRevision)return;
  selected=saved;await load();
  if(request.epoch!==aiEpoch||request.editor!==knowledgeEditorRevision)return;
  editAgent(saved,request.pane);notice(t('savedAgent'));
 }catch(e){if(request.epoch===aiEpoch&&request.editor===knowledgeEditorRevision)notice(window.aiExpertEditor?.error(e.message)||e.message);}
 finally{if(agentSave===request){agentSave=null;renderAgentSave();}}};
 $('aiStopSimulation').onclick=()=>{if(!confirm(t('stopSimulation')+'?'))return;$('aiCompanyMode').value='manual';$('aiSaveSettings').click();};
 $('aiAgentModelRetry').onclick=async()=>{const button=$('aiAgentModelRetry'),host=$('aiAgentModelStatus');button.disabled=true;if(host){host.textContent=t('modelsLoading');host.dataset.state='';}try{agentOptions=await api('agents/options?cached=1');renderScopeOptions(selected);renderModelStatus();}catch(error){agentOptions={...agentOptions,models:[],model_catalog:{state:'unavailable',reason:'request_failed'}};renderModelStatus();if(host)host.textContent=t('modelsUnavailable');}finally{button.disabled=false;}};
 window.tenantAITriggerLabels={action:triggerActionLabel};
 bindTriggerManagement();
 installTriggerEditorLayout();
 document.addEventListener('tenant-language',()=>{translateTriggerUi();renderTriggerTable();});
 function knowledgeSaveCopy(key){const lang=window.tenantI18n?.language||'az';return ({
  saved:{ru:'Источник знаний сохранён.',az:'Bilik mənbəyi saxlanıldı.',en:'Knowledge source saved.'},
  refreshFailed:{ru:'Источник сохранён, но чтение не удалось. Повторная отправка заблокирована; следующее нажатие проверит сохранение.',az:'Mənbə saxlanıldı, lakin oxunmadı. Təkrar göndərmə bloklanıb; növbəti klik saxlanmanı yoxlayacaq.',en:'Source saved, but readback failed. Resending is blocked; the next click will check the save.'},
  unconfirmed:{ru:'Сохранение не подтверждено. Черновик остаётся только в этой вкладке; повторная отправка заблокирована. Следующее нажатие только проверит результат.',az:'Saxlanma təsdiqlənmədi. Qaralama yalnız bu tabdadır; təkrar göndərmə bloklanıb. Növbəti klik yalnız nəticəni yoxlayacaq.',en:'Save is unconfirmed. The draft remains only in this tab; resending is blocked. The next click only checks the result.'},
  missingDraft:{ru:'Результат сохранения не подтверждён. После перезагрузки черновик недоступен: серверный источник пока не удалось прочитать. Повторная отправка исходной операции заблокирована.',az:'Saxlanma nəticəsi təsdiqlənmədi. Yenilənmədən sonra qaralama əlçatan deyil: server mənbəyi oxunmadı. İlkin əməliyyatın təkrar göndərilməsi bloklanıb.',en:'Save outcome is unconfirmed. The draft is unavailable after reload because its server source could not be read. Resending the original operation is blocked.'},
  rejected:{ru:'Сервер отклонил сохранение. Исправьте указанные данные для новой операции; повтор исходной отправки заблокирован.',az:'Server saxlanmanı rədd etdi. Yeni əməliyyat üçün göstərilən məlumatı düzəldin; ilkin göndərmənin təkrarı bloklanıb.',en:'The server rejected the save. Correct the indicated input for a new operation; resending the original is blocked.'},
  storageFailed:{ru:'Не удалось защитить сохранение от повтора в этом браузере. Отправка не выполнена.',az:'Bu brauzerdə təkrar göndərmədən qoruma mümkün olmadı. Göndərilmədi.',en:'This browser could not protect the save against resending. Nothing was submitted.'}
 }[key]?.[lang]||key);}
 function knowledgeEditorKey(){return profile&&selected?.id?JSON.stringify([profile.tenant_id,String(profile.telegram_id),selected.id]):'';}
 function clearKnowledgeFields(){for(const id of ['aiKnowledgeTitle','aiKnowledgeContent','aiKnowledgeFileTitle','aiKnowledgeFile'])$(id).value='';}
 function stashKnowledgeDraft(){if(knowledgeDraftScope)knowledgeDrafts.set(knowledgeDraftScope,{title:$('aiKnowledgeTitle').value,content:$('aiKnowledgeContent').value,fileTitle:$('aiKnowledgeFileTitle').value,files:[...$('aiKnowledgeFile').files]});}
 function restoreKnowledgeDraft(){
  clearKnowledgeFields();knowledgeDraftScope=knowledgeEditorKey();const draft=knowledgeDrafts.get(knowledgeDraftScope);if(!draft)return;
  $('aiKnowledgeTitle').value=draft.title;$('aiKnowledgeContent').value=draft.content;$('aiKnowledgeFileTitle').value=draft.fileTitle;
  if(draft.files.length&&typeof DataTransfer==='function'){const transfer=new DataTransfer();draft.files.forEach(file=>transfer.items.add(file));$('aiKnowledgeFile').files=transfer.files;}
 }
 function knowledgeFieldsEmpty(){return !['aiKnowledgeTitle','aiKnowledgeContent','aiKnowledgeFileTitle'].some(id=>$(id).value)&&!$('aiKnowledgeFile').files.length;}
 function knowledgeOperationKey(){return 'tenant.knowledge.create.v1:'+profile.tenant_id+':'+profile.telegram_id;}
 function knowledgeOperations(key){try{const data=JSON.parse(localStorage.getItem(key)||'{}');if(!data||typeof data!=='object'||Array.isArray(data))throw new Error();return data;}catch(error){throw new Error(knowledgeSaveCopy('storageFailed'));}}
 function writeKnowledgeOperations(key,data){try{
  // Durable storage contains operation metadata only, never draft/file/error text.
  const safe=Object.fromEntries(Object.entries(data).map(([hash,row])=>[hash,{id:row.id,fingerprint:row.fingerprint,tenant:row.tenant,actor:row.actor,agentId:row.agentId,editorId:row.editorId,state:row.state,createdAt:row.createdAt}]));
  const value=JSON.stringify(safe);localStorage.setItem(key,value);if(localStorage.getItem(key)!==value)throw new Error();
 }catch(error){throw new Error(knowledgeSaveCopy('storageFailed'));}}
 function matchingKnowledgeReceipt(saved,op){return saved?.id===op.id&&saved?.create_request_id===op.id&&saved?.tenant_id===op.tenant&&String(saved?.created_by)===op.actor&&(saved?.agent_id||null)===op.agentId;}
 async function restoreKnowledgeOperation(){
  if(!profile||!selected)return;
  const tenant=profile.tenant_id,actor=String(profile.telegram_id),editorId=selected.id,scope=selected.role==='expert'?selected.id:null,epoch=aiEpoch,revision=knowledgeEditorRevision,key=knowledgeOperationKey();
  const same=()=>epoch===aiEpoch&&revision===knowledgeEditorRevision&&profile?.tenant_id===tenant&&String(profile?.telegram_id)===actor&&selected?.id===editorId;
  const memoryDraft=knowledgeDrafts.has(knowledgeDraftScope);
  try{
   if(!navigator.locks?.request)throw new Error(knowledgeSaveCopy('storageFailed'));
   await navigator.locks.request(key,async()=>{
    if(!same())return;
    const rows=knowledgeOperations(key),op=Object.values(rows).reverse().find(row=>row.state!=='confirmed'&&row.tenant===tenant&&row.actor===actor&&row.agentId===scope&&row.editorId===editorId);
    if(!op)return;
    try{
     const saved=await api('knowledge?id='+encodeURIComponent(op.id)+'&create_request_id='+encodeURIComponent(op.id));
     if(!same())return;if(!matchingKnowledgeReceipt(saved,op))throw new Error();
     op.state='confirmed';writeKnowledgeOperations(key,rows);
     // Only authorized server content may restore a text form after restart.
     // File bytes are never persisted or reconstructed into the file picker.
     if(!memoryDraft&&knowledgeFieldsEmpty()&&saved.kind==='text'){$('aiKnowledgeTitle').value=saved.title||'';$('aiKnowledgeContent').value=saved.content||'';updateEditorDirty();}
     notice(knowledgeSaveCopy('saved')+' '+op.id);
    }catch(error){if(same())notice(knowledgeSaveCopy(knowledgeFieldsEmpty()?'missingDraft':op.state==='rejected'?'rejected':'unconfirmed')+' '+(knowledgeRejections.get(op.id)||'')+' '+op.id);}
   });
  }catch(error){if(same())notice(error.message);}
 }
 async function knowledgeFingerprint(value){const bytes=typeof value==='string'?new TextEncoder().encode(value):value;return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))].map(b=>b.toString(16).padStart(2,'0')).join('');}
 async function knowledgeFileBytes(file){if(file.arrayBuffer)return file.arrayBuffer();return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(reader.error);reader.readAsArrayBuffer(file);});}
 async function submitKnowledge(fileMode=false){
  if(knowledgeSaveBusy)return;
  const target=selected,epoch=aiEpoch,editorRevision=knowledgeEditorRevision,tenant=profile?.tenant_id,actor=String(profile?.telegram_id);
  const same=()=>epoch===aiEpoch&&editorRevision===knowledgeEditorRevision&&selected?.id===target?.id&&profile?.tenant_id===tenant&&String(profile?.telegram_id)===actor;
  const title=$('aiKnowledgeTitle').value,content=$('aiKnowledgeContent').value,fileTitle=$('aiKnowledgeFileTitle').value,file=$('aiKnowledgeFile').files[0];
  let op=null,key='',records=null,dispatched=false;
  knowledgeSaveBusy=true;$('aiAddKnowledge').disabled=true;$('aiUploadKnowledge').disabled=true;
  try{
   if(!target)throw new Error('Əvvəlcə agenti saxlayın.');
   if(!profile||!aiAllowed)throw new Error(t('noAccess'));if(!aiReady)throw new Error(t('loading'));
   if(fileMode&&!file)throw new Error('Yüklənəcək faylı seçin.');
   if(!navigator.locks?.request||!crypto.subtle||!crypto.randomUUID)throw new Error(knowledgeSaveCopy('storageFailed'));
   key=knowledgeOperationKey();const agentId=target.role==='expert'?target.id:null;
   const fileHash=fileMode?await knowledgeFingerprint(await knowledgeFileBytes(file)):null;
   const fingerprint=await knowledgeFingerprint(JSON.stringify({tenant,actor,agentId,fileMode,title:(fileMode?fileTitle:title).trim(),content:fileMode?fileHash:content.trim(),fileName:fileMode?file.name:null}));
   if(!same())return;
   // A browser-wide lock closes the concurrent-tab read/create race. The durable
   // record is written before POST; an existing operation is always GET-only.
   await navigator.locks.request(key,async()=>{
    if(!same())return;
    records=knowledgeOperations(key);op=records[fingerprint];
    if(!op){
     const fresh={id:crypto.randomUUID(),fingerprint,tenant,actor,agentId,editorId:target.id,state:'uncertain',createdAt:Date.now()};
     records[fingerprint]=fresh;writeKnowledgeOperations(key,records);op=fresh;
     let saved;
     if(fileMode){
      const form=new FormData();form.append('file',file);form.append('title',fileTitle);if(agentId)form.append('agent_id',agentId);
      form.append('expected_tenant_id',tenant);form.append('expected_user_id',actor);form.append('create_request_id',op.id);
      dispatched=true;const response=await fetch(endpoint+'knowledge/upload',{method:'POST',credentials:'same-origin',body:form}),result=await response.json();
      if(!response.ok||!result.success){const error=new Error(result.error||'Fayl yüklənmədi.');error.status=response.status;throw error;}saved=result.result;
     }else{dispatched=true;saved=await api('knowledge','POST',{title,kind:'text',content,active:true,create_request_id:op.id,...(agentId?{agent_id:agentId}:{})});}
     if(saved?.id!==op.id||saved?.create_request_id!==op.id)throw new Error(knowledgeSaveCopy('unconfirmed'));
     op.state='accepted';writeKnowledgeOperations(key,records);
    }
    if(!same())return;
    // 404, unavailable readback, identity mismatch, or an old server without a
    // receipt never unlock a POST. Only the exact committed receipt proves it.
    const saved=await api('knowledge?id='+encodeURIComponent(op.id)+'&create_request_id='+encodeURIComponent(op.id));
    if(!same())return;
    if(!matchingKnowledgeReceipt(saved,op))throw new Error(knowledgeSaveCopy('unconfirmed'));
    op.state='confirmed';writeKnowledgeOperations(key,records);
    if(fileMode){if($('aiKnowledgeFile').files[0]===file)$('aiKnowledgeFile').value='';if($('aiKnowledgeFileTitle').value===fileTitle)$('aiKnowledgeFileTitle').value='';}
    else{if($('aiKnowledgeTitle').value===title)$('aiKnowledgeTitle').value='';if($('aiKnowledgeContent').value===content)$('aiKnowledgeContent').value='';}
    updateEditorDirty();
    try{const rows=await loadKnowledgeAfterSave();if(!same())return;if(!rows?.some(row=>row.id===op.id))throw new Error();notice(knowledgeSaveCopy('saved')+' '+op.id);}
    catch(error){if(same())notice(knowledgeSaveCopy('refreshFailed')+' '+op.id);}
   });
  }catch(error){
   if(op&&dispatched&&op.state==='uncertain'&&error.status>=400&&error.status<500){
    try{await navigator.locks.request(key,()=>{const latest=knowledgeOperations(key),current=latest[op.fingerprint];if(current?.id===op.id&&current.state==='uncertain'){current.state='rejected';knowledgeRejections.set(op.id,error.message);writeKnowledgeOperations(key,latest);}if(current?.id===op.id)op=current;});}
    catch(storageError){/* The pre-dispatch uncertain record remains locked. */}
   }
   if(same())notice(op?knowledgeSaveCopy(op.state==='rejected'?'rejected':['accepted','confirmed'].includes(op.state)?'refreshFailed':'unconfirmed')+' '+(knowledgeRejections.get(op.id)||'')+' '+op.id:(window.aiExpertEditor?.error(error.message)||error.message));
  }
  finally{knowledgeSaveBusy=false;$('aiAddKnowledge').disabled=false;$('aiUploadKnowledge').disabled=false;}
 }
 $('aiAddKnowledge').onclick=()=>submitKnowledge(false);
 $('aiUploadKnowledge').onclick=()=>submitKnowledge(true);
 $('aiAddTrigger').onclick=async()=>{try{if(!selected||selected.role==='expert')throw new Error('Save a Primary agent before adding triggers.');const data=makeTriggerPayload();for(let i=0;i<data.actions.length;i++){if(data.actions[i]==='crm_assign_deal'&&(!(data.condition.crm_deal_target==='existing'?i===0:['crm_create_deal','crm_move_deal'].includes(data.actions[i-1]))||!Number.isSafeInteger(data.condition.native_responsible_id)||data.condition.native_responsible_id<1))throw Error(({ru:'Назначение сделки: выберите существующую сделку для первого шага либо сначала создайте сделку/смените этап. Укажите ID ответственного.',az:'Məsul təyin etmək üçün ilk addım üçün mövcud sövdələşmə seçin və ya əvvəl onu yaradın/mərhələsini dəyişin. Əməkdaş ID-sini göstərin.',en:'Assign deal: choose an existing deal for the first step, or first create a deal/change its stage. Enter a responsible employee ID.'})[window.tenantI18n?.language||'az']);}if(selectedTrigger)data.expected_version=Number(selectedTrigger.version);await api(`agents/${selected.id}/triggers${selectedTrigger?'/'+selectedTrigger.id:''}`,selectedTrigger?'PATCH':'POST',data);resetTriggerForm();$('aiTriggerEditorDetails').open=false;setTriggerEditorPage(false);await loadTriggers();notice(triggerCopy().saved);}catch(error){notice(window.aiExpertEditor?.error(error.message)||error.message)}};
 let chatControlInput=null,chatControlLead='',chatControlEpoch=0,chatControlAttempt=0;
 const chatObserver=new MutationObserver(()=>{if(document?.body)syncChatAgentControl();});chatObserver.observe(document.body,{childList:true,subtree:true});
 window.addEventListener('popstate',()=>syncChatAgentControl(true));
 installOverview();
 function installWorkspaceTabs(){
  const page=$('view-ai_agents'),teamSection=$('view-ai_teams'),teamRoot=$('aiTeamsCenter');if(!page||!teamRoot||$('aiWorkspaceTabs'))return;
  const style=document.createElement('style');style.textContent='.ai-workspace-tabs{display:flex;gap:6px;margin:0 0 14px;padding:4px;border:1px solid var(--line);border-radius:12px;background:var(--paper);width:max-content;max-width:100%}.ai-workspace-tabs button{border:0;border-radius:8px;background:transparent;color:var(--muted);font:inherit;font-weight:650;padding:9px 16px;cursor:pointer}.ai-workspace-tabs button[aria-selected="true"]{background:var(--card);color:var(--ink);box-shadow:0 1px 4px #0002}.ai-workspace-panel[hidden]{display:none!important}@media(max-width:600px){.ai-workspace-tabs{width:100%}.ai-workspace-tabs button{flex:1}}';document.head.append(style);
  const labels=()=>({ru:['Агенты','Команды'],az:['AI agentlər','Komandalar'],en:['Agents','Teams']}[window.tenantI18n?.language||'az']||['Agents','Teams']);
  const tabs=document.createElement('div');tabs.id='aiWorkspaceTabs';tabs.className='ai-workspace-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',labels().join(' / '));
  tabs.innerHTML='<button type="button" role="tab" id="aiWorkspaceAgentsTab" aria-controls="aiWorkspaceAgents" aria-selected="true"></button><button type="button" role="tab" id="aiWorkspaceTeamsTab" aria-controls="aiWorkspaceTeams" aria-selected="false"></button>';
  const agentsPane=document.createElement('div');agentsPane.id='aiWorkspaceAgents';agentsPane.className='ai-workspace-panel';agentsPane.setAttribute('role','tabpanel');agentsPane.setAttribute('aria-labelledby','aiWorkspaceAgentsTab');
  const teamsPane=document.createElement('div');teamsPane.id='aiWorkspaceTeams';teamsPane.className='ai-workspace-panel';teamsPane.setAttribute('role','tabpanel');teamsPane.setAttribute('aria-labelledby','aiWorkspaceTeamsTab');teamsPane.hidden=true;
  while(page.firstChild)agentsPane.append(page.firstChild);teamsPane.append(teamRoot);page.append(tabs,agentsPane,teamsPane);teamSection?.remove();
  const activate=name=>{const teams=name==='teams';agentsPane.hidden=teams;teamsPane.hidden=!teams;$('aiWorkspaceAgentsTab').setAttribute('aria-selected',String(!teams));$('aiWorkspaceTeamsTab').setAttribute('aria-selected',String(teams));if(teams){if(window.tenantAiTeams)window.tenantAiTeams.refresh();else document.dispatchEvent(new CustomEvent('tenant-ai-team-tab'));}sessionStorage.setItem('tenant.ai.workspace.tab',teams?'teams':'agents');};
  $('aiWorkspaceAgentsTab').addEventListener('click',()=>activate('agents'));$('aiWorkspaceTeamsTab').addEventListener('click',()=>activate('teams'));
  const translateTabs=()=>{const text=labels();$('aiWorkspaceAgentsTab').textContent=text[0];$('aiWorkspaceTeamsTab').textContent=text[1];tabs.setAttribute('aria-label',text.join(' / '));};translateTabs();document.addEventListener('tenant-language',()=>{translateTabs();translateTriggerUi();renderTriggerTable();});
  const legacy=new URLSearchParams(location.search).get('view')==='ai_teams';if(legacy){const url=new URL(location.href);url.searchParams.set('view','ai_agents');history.replaceState({view:'ai_agents'},'',url);sessionStorage.setItem('tenant.app.view','ai_agents');$('aiAgentsNav')?.click();activate('teams');}else if(sessionStorage.getItem('tenant.ai.workspace.tab')==='teams')activate('teams');
 }
 installWorkspaceTabs();
 let editorPage=null,editorBaseline='',editorDirty=false;
 function editorSnapshot(){const editor=$('aiAgentEditor');if(!editor)return'';return JSON.stringify([...editor.querySelectorAll('input,textarea,select')].filter(node=>!node.closest('#aiFollowUps,#aiTools')).map(node=>({id:node.id,name:node.name,type:node.type,value:node.type==='checkbox'||node.type==='radio'?node.checked:node.multiple?[...node.selectedOptions].map(x=>x.value):node.value})));}
 function markEditorClean(){editorBaseline=editorSnapshot();editorDirty=false;refreshEditorStatus();}
 function updateEditorDirty(){editorDirty=!!editorBaseline&&(editorSnapshot()!==editorBaseline||window.tenantAIFollowUps?.dirty()===true||window.tenantAITools?.dirty()===true);const badge=$('aiEditorDirtyStatus');if(badge)badge.hidden=!editorDirty;}
 function confirmDiscardEditor(){if(agentSave)return false;if(!editorDirty)return true;const lang=window.tenantI18n?.language||'az',message={ru:'Есть несохранённые изменения. Закрыть редактор и потерять их?',az:'Saxlanılmamış dəyişikliklər var. Redaktoru bağlayıb onları itirmək istəyirsiniz?',en:'You have unsaved changes. Leave the editor and discard them?'}[lang];if(!confirm(message))return false;editorDirty=false;return true;}
 function refreshEditorStatus(){const title=$('aiEditorPageTitle'),status=$('aiEditorAgentStatus');if(title)title.textContent=selected?.name||t('newAgent');if(status){const lang=window.tenantI18n?.language||'az',labels={ru:{primary:'Основной',expert:'Внутренний эксперт',enabled:'Включён',disabled:'Выключен',},az:{primary:'Əsas agent',expert:'Daxili ekspert',enabled:'Aktivdir',disabled:'Söndürülüb'},en:{primary:'Primary',expert:'Internal expert',enabled:'Enabled',disabled:'Disabled'}}[lang];const role=$('aiAgentRole')?.value||selected?.role||'primary',enabled=$('aiAgentEnabled')?.checked??selected?.enabled,mode=role==='expert'?'manual':$('aiAgentMode')?.value||selected?.mode||'manual';status.textContent=[labels[role==='expert'?'expert':'primary'],enabled?labels.enabled:labels.disabled,agentModeLabel(mode)].join(' · ');status.dataset.enabled=String(!!enabled);}}
 function translateResponsePolicy(){const lang=window.tenantI18n?.language||'az',copy={ru:['Управление ответами','Если сотрудник ответил клиенту, AI прекращает обработку диалога согласно действующим правилам остановки.',],az:['Cavabların idarə edilməsi','Əməkdaş müştəriyə cavab verdikdə, mövcud dayandırma qaydalarına uyğun olaraq AI dialoqu emal etməyi dayandırır.',],en:['Response handling','When a staff member replies to the customer, AI stops processing the conversation under the existing stop rules.',]}[lang]||[];['aiResponseManagementTitle','aiResponseManagementDescription'].forEach((id,index)=>{const node=$(id);if(node)node.textContent=copy[index];});}
 function translateNoAnswerPolicy(){const lang=window.tenantI18n?.language||'az',copy={ru:{title:'Если AI не знает ответа',help:'Безопасное действие применяется при проверяемом недостатке подтверждённых знаний. Пустой поиск никогда не считается доказательством ответа.',enabled:'Включить безопасное действие',enabledHelp:'Для уже существующих агентов настройка выключена, пока вы явно её не включите.',action:'Действие',fallback:'Резервное действие',limit:'Максимум уточнений',stopReply:'Ответ перед остановкой (необязательно)',note:'Handoff и обращения используют существующий Support Inbox/CRM. Платные вызовы и автоматическая отправка не включаются этой настройкой.'},az:{title:'AI cavabı bilmədikdə',help:'Təhlükəsiz əməl təsdiqlənmiş biliyin çatışmadığı yoxlanıla bilən halda tətbiq olunur. Boş axtarış heç vaxt cavab sübutu sayılmır.',enabled:'Təhlükəsiz əməli aktiv et',enabledHelp:'Mövcud agentlərdə bu seçim siz açıq şəkildə aktiv edənədək söndürülmüş qalır.',action:'Əməl',fallback:'Ehtiyat əməl',limit:'Maksimum dəqiqləşdirmə',stopReply:'Dayandırmadan əvvəl cavab (istəyə bağlı)',note:'Yönləndirmə və müraciətlər mövcud Support Inbox/CRM-dən istifadə edir. Bu parametr ödənişli çağırış və avtomatik göndərişi aktiv etmir.'},en:{title:'If AI does not know the answer',help:'The safe action applies when missing verified knowledge can be checked. An empty retrieval is never treated as evidence for an answer.',enabled:'Enable safe action',enabledHelp:'This remains off for existing agents until you explicitly enable it.',action:'Action',fallback:'Fallback action',limit:'Maximum clarifications',stopReply:'Reply before stopping (optional)',note:'Handoffs and requests use the existing Support Inbox/CRM. This setting does not enable paid calls or automatic sending.'}}[lang]||{};const ids={aiNoAnswerTitle:'title',aiNoAnswerHelp:'help',aiNoAnswerEnabledLabel:'enabled',aiNoAnswerEnabledHelp:'enabledHelp',aiNoAnswerActionLabel:'action',aiNoAnswerFallbackLabel:'fallback',aiNoAnswerLimitLabel:'limit',aiNoAnswerStopReplyLabel:'stopReply',aiNoAnswerRuntimeNote:'note'};for(const [id,key] of Object.entries(ids)){const node=$(id);if(node&&copy[key])node.textContent=copy[key]}const options={ru:['Остановиться','Передать сотруднику','Создать обращение сотруднику','Задать уточняющий вопрос','Вызвать внутреннего Expert','Остановиться и ожидать сотрудника','Передать сотруднику'],az:['Dayanmaq','Əməkdaşa yönləndirmək','Əməkdaş üçün müraciət yaratmaq','Dəqiqləşdirici sual vermək','Daxili Eksperti çağırmaq','Dayanmaq və əməkdaş gözləmək','Əməkdaşa yönləndirmək'],en:['Stop','Hand off to an employee','Create an employee request','Ask a clarifying question','Ask an internal Expert','Stop and wait for an employee','Hand off to an employee']}[lang];if(options){['aiNoAnswerAction','aiNoAnswerFallback'].forEach((id,index)=>$(id)?.querySelectorAll('option').forEach((option,i)=>{if(!option.hasAttribute('data-legacy-action'))option.textContent=options[index?5+i:i]}))}const action=$('aiNoAnswerAction')?.value;const clarify=$('aiNoAnswerClarifyFields');if(clarify)clarify.hidden=action!=='clarify';const enabled=$('aiNoAnswerEnabled')?.checked===true;['aiNoAnswerAction','aiNoAnswerFallback'].forEach(id=>{if($(id))$(id).disabled=!enabled});if($('aiNoAnswerLimit'))$('aiNoAnswerLimit').disabled=!enabled||action!=='clarify';if($('aiNoAnswerStopReply'))$('aiNoAnswerStopReply').disabled=!enabled||action!=='stop';}
 function installEditorWorkspace(){const page=$('view-ai_agents'),home=$('aiWorkspaceAgents'),teams=$('aiWorkspaceTeams'),tabs=$('aiWorkspaceTabs'),editor=$('aiAgentEditor');if(!page||!home||!editor||editorPage)return;
  const style=document.createElement('style');style.textContent='.ai-editor-page[hidden]{display:none!important}.ai-editor-page{min-width:0;width:100%;}.ai-editor-page-head{display:flex;align-items:center;justify-content:space-between;gap:14px;margin:0 0 12px;padding:10px 0;border-bottom:1px solid var(--line)}.ai-editor-breadcrumb{display:flex;align-items:center;gap:8px;min-width:0;flex-wrap:wrap}.ai-editor-breadcrumb button{border:0;background:transparent;color:var(--brand);font:inherit;font-weight:650;cursor:pointer;padding:6px}.ai-editor-breadcrumb h1{font-size:clamp(19px,2vw,25px);margin:0;overflow-wrap:anywhere}.ai-editor-head-meta{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.ai-editor-status{font-size:12px;color:var(--muted);max-width:50vw;overflow-wrap:anywhere}.ai-editor-status[data-enabled=false]{color:var(--muted)}.ai-editor-dirty{font-size:12px;color:var(--warning,#9a6700)}.ai-editor-actions{display:flex;gap:8px;flex:none}.ai-editor-actions .ai-editor-footer{display:flex;gap:8px;margin:0;padding:0;border:0}.ai-editor-actions .ai-editor-footer button{min-width:100px}.ai-editor-page #aiEditorTitle{display:none!important}.ai-editor-page>#aiAgentEditor{margin:0!important;padding:0;border:0;box-shadow:none;background:transparent}.ai-editor-page #aiAgentEditor[data-ai-active-pane] [data-ai-editor-section]{display:none!important}.ai-editor-page #aiAgentEditor[data-ai-active-pane=basics] [data-ai-editor-section=basics],.ai-editor-page #aiAgentEditor[data-ai-active-pane=advanced] [data-ai-editor-section=advanced],.ai-editor-page #aiAgentEditor[data-ai-active-pane=schedule] [data-ai-editor-section=schedule],.ai-editor-page #aiAgentEditor[data-ai-active-pane=triggers] [data-ai-editor-section=triggers],.ai-editor-page #aiAgentEditor[data-ai-active-pane="follow-ups"] [data-ai-editor-section="follow-ups"],.ai-editor-page #aiAgentEditor[data-ai-active-pane="tools"] [data-ai-editor-section="tools"],.ai-editor-page #aiAgentEditor[data-ai-active-pane=knowledge] [data-ai-editor-section=knowledge]{display:block!important}.ai-editor-page .ai-editor-section-nav{display:flex!important;flex-wrap:nowrap;overflow-x:auto;gap:5px;margin:0 0 12px;padding:4px;position:sticky;top:0;z-index:3;background:var(--card);border-bottom:1px solid var(--line)}.ai-editor-page .ai-editor-section-nav button{display:flex;align-items:center;justify-content:center;flex:1 0 auto;min-height:38px;padding:7px 13px;white-space:nowrap;border:0;border-radius:8px;background:transparent;color:var(--muted)}.ai-editor-page .ai-editor-section-nav button.is-active{background:var(--paper);color:var(--ink)}.ai-editor-page .ai-agent-section{padding:clamp(14px,2vw,24px);border:1px solid var(--line);border-radius:14px;background:var(--card);color:var(--ink)}.ai-stopping-policy{margin-top:18px;padding:14px;border:1px solid var(--line);border-radius:12px;background:var(--paper)}.ai-stopping-policy h3{margin:0 0 5px;font-size:15px}.ai-stopping-policy .sub{margin:0 0 9px}.ai-stopping-policy details{margin-top:10px}.ai-stopping-policy summary{cursor:pointer;font-size:13px;font-weight:600}@media(max-width:760px){.ai-editor-page-head{align-items:flex-start;flex-direction:column}.ai-editor-head-meta{width:100%;justify-content:space-between}.ai-editor-actions{width:100%}.ai-editor-actions .ai-editor-footer{width:100%}.ai-editor-actions .ai-editor-footer button{flex:1;min-width:0}.ai-editor-page .ai-editor-section-nav{position:sticky;top:0}.ai-editor-status{max-width:68vw}}';document.head.append(style);
  editorPage=document.createElement('section');editorPage.id='aiAgentEditorPage';editorPage.className='ai-editor-page';editorPage.hidden=true;editorPage.innerHTML='<header class="ai-editor-page-head"><div class="ai-editor-breadcrumb"><span aria-hidden="true">/</span><div><h1 id="aiEditorPageTitle"></h1><span id="aiEditorAgentStatus" class="ai-editor-status"></span><span id="aiEditorDirtyStatus" class="ai-editor-dirty" hidden></span></div></div><div class="ai-editor-head-meta"><div class="ai-editor-actions" id="aiEditorActions"></div></div></header><div id="aiEditorNotice" class="notice" role="status" aria-live="polite" hidden></div>';
  page.append(editorPage);editorPage.append(editor);editor.hidden=true;const actions=$('aiEditorActions'),footer=editor.querySelector('.ai-editor-footer'),back=$('aiCancelAgent');if(footer)actions.append(footer);if(back){back.remove();back.className='ai-editor-back outline';editorPage.querySelector('.ai-editor-breadcrumb').prepend(back);}const translateBack=()=>{if(back)back.textContent={ru:'← К AI-агентам',az:'← AI agentlərə',en:'← AI agentlər'}[window.tenantI18n?.language||'az'];const dirty=$('aiEditorDirtyStatus');if(dirty)dirty.textContent={ru:'Несохранённые изменения',az:'Saxlanılmamış dəyişikliklər',en:'Unsaved changes'}[window.tenantI18n?.language||'az'];};translateBack();translateResponsePolicy();translateNoAnswerPolicy();document.addEventListener('tenant-language',()=>{translateBack();translateResponsePolicy();translateNoAnswerPolicy();refreshEditorStatus();});
  if(back)back.onclick=()=>{if(confirmDiscardEditor()){returnEditorHome();updateAgentRoute(null);}};const stop=$('aiStoppingPolicy');const advanced=editor.querySelector('[data-ai-editor-section="advanced"]');if(stop&&advanced)advanced.append(stop);
  const roleSelect=$('aiAgentRole');roleSelect?.addEventListener('change',refreshEditorStatus);const nav=editor.querySelector('.ai-editor-section-nav');if(nav){nav.setAttribute('role','tablist');nav.setAttribute('aria-label','Agent settings');nav.querySelectorAll('[data-ai-section-nav]').forEach(button=>{const pane=button.dataset.aiSectionNav;button.setAttribute('role','tab');button.setAttribute('aria-controls','aiEditorSection-'+pane);});editor.querySelectorAll('[data-ai-editor-section]').forEach(section=>{const pane=section.dataset.aiEditorSection;section.id='aiEditorSection-'+pane;section.setAttribute('role','tabpanel');});nav.addEventListener('keydown',event=>{const buttons=[...nav.querySelectorAll('[role=tab]')],index=buttons.indexOf(document.activeElement);if(index<0)return;let next=index;if(event.key==='ArrowRight')next=(index+1)%buttons.length;else if(event.key==='ArrowLeft')next=(index-1+buttons.length)%buttons.length;else if(event.key==='Home')next=0;else if(event.key==='End')next=buttons.length-1;else return;event.preventDefault();buttons[next].focus();buttons[next].click();});}
  editor.addEventListener('input',updateEditorDirty);editor.addEventListener('change',updateEditorDirty);document.addEventListener('tenant-view',event=>{if(!editorPage.hidden&&event.detail?.view!=='ai_agents'&&editorDirty&&!confirmDiscardEditor()){const current=$('.nav [data-view].active');if(current&&current.dataset.view==='ai_agents')$('aiAgentsNav')?.click();}});
  document.addEventListener('click',event=>{const target=event.target.closest('.nav [data-view],a[data-knowledge-center-link]');if(!target||editorPage.hidden||target.dataset.view==='ai_agents'||(!editorDirty&&!agentSave))return;if(!confirmDiscardEditor()){event.preventDefault();event.stopImmediatePropagation();return;}returnEditorHome();},true);
  window.addEventListener('beforeunload',event=>{if(!editorPage?.hidden&&(editorDirty||agentSave)){event.preventDefault();event.returnValue='';}});
 }
 function showEditorWorkspace(){installEditorWorkspace();const tabs=$('aiWorkspaceTabs'),agentsPane=$('aiWorkspaceAgents'),teamsPane=$('aiWorkspaceTeams');if(tabs)tabs.hidden=true;if(agentsPane)agentsPane.hidden=true;if(teamsPane)teamsPane.hidden=true;if(editorPage)editorPage.hidden=false;const editor=$('aiAgentEditor');if(editor)editor.hidden=false;refreshEditorStatus();}
 function returnEditorHome(){window.tenantAIFollowUps?.close();window.tenantAITools?.close();stashKnowledgeDraft();clearKnowledgeFields();knowledgeDraftScope='';if(editorPage)editorPage.hidden=true;const tabs=$('aiWorkspaceTabs'),agentsPane=$('aiWorkspaceAgents'),teamsPane=$('aiWorkspaceTeams'),teamSelected=sessionStorage.getItem('tenant.ai.workspace.tab')==='teams';if(tabs)tabs.hidden=false;if(agentsPane)agentsPane.hidden=teamSelected;if(teamsPane)teamsPane.hidden=!teamSelected;editorDirty=false;editorBaseline='';notice('');}
 installEditorWorkspace();
 $('aiRefreshKommoCatalog').onclick=async()=>{try{agentOptions=await api('agents/options');renderScopeOptions(selected,{refresh:true});}catch(error){notice(window.aiExpertEditor?.error(error.message)||error.message);}};
 document.addEventListener('tenant-language',()=>{aiStatePanel?.setLanguage(window.tenantI18n?.language||'ru');renderCompanyStatus();renderAgents();updateModeHelp();syncScheduleUi();syncTriggerProviderControls();if(modalNode)$('aiAgentsModalTitle').textContent=modalNode.id==='aiUnifiedState'?t('aiState'):modalNode.id==='aiTestingCenter'?'Тестирование AI Agents':t(modalNode.id==='aiCompanySettings'?'companySettings':'editAgent')+(modalNode.id==='aiAgentEditor'&&selected?' · '+selected.name:'');});
 document.querySelector('[data-ai-overview-diagnostics]')?.addEventListener('click',async event=>{
  const button=event.currentTarget;button.disabled=true;button.textContent='Проверяю…';
  try{
   const result=await api('diagnostics?limit=10');
   const has=(object,key)=>Object.prototype.hasOwnProperty.call(object,key);
   const system=result?.system,runtime=result?.runtime,flags=result?.server_flags;
   const valid=result&&typeof result==='object'&&!Array.isArray(result)
    &&system&&typeof system==='object'&&typeof system.tenant_id==='string'&&typeof system.tenant_status==='string'
    &&has(system,'auto_send_enabled')&&typeof system.company_settings_configured==='boolean'
    &&typeof system.company_ai_enabled==='boolean'&&typeof system.emergency_stop==='boolean'
    &&typeof system.auto_send_enabled==='boolean'&&Number.isInteger(system.connected_connect_accounts)
    &&Number.isInteger(system.active_connect_channels)
    &&flags&&typeof flags.ai_agents_enabled==='boolean'&&typeof flags.auto_send_enabled==='boolean'
    &&runtime&&typeof runtime==='object'&&typeof runtime.configured_ai_agents_enabled==='boolean'
    &&typeof runtime.configured_auto_send_enabled==='boolean'&&typeof runtime.staging_mode==='boolean'
    &&typeof runtime.service_id==='string'&&typeof runtime.deployment_id==='string'
    &&Array.isArray(result.channels)&&Array.isArray(result.agents)&&Array.isArray(result.events)
    &&typeof result.latest_event_found==='boolean';
   if(!valid){const error=new Error('Сервер вернул неполный ответ диагностики; состояния не показаны.');error.status=200;throw error;}
   const latest=result.events[0],state=system;
   const details=[`Tenant: ${state.tenant_id||'не определён'}`];
   if(runtime.service_name||runtime.service_id)details.push(`Процесс: ${runtime.service_name||'worker'} (${runtime.service_id||'ID не передан'})`);
   if(runtime.deployment_id)details.push(`Deployment: ${runtime.deployment_id}`);
   if(runtime.environment_name||runtime.environment_id)details.push(`Окружение: ${runtime.environment_name||''} ${runtime.environment_id||''}`.trim());
   details.push(`Флаги процесса (Railway env → действует): AI_AGENTS_ENABLED=${runtime.configured_ai_agents_enabled?'true':'false'} → ${flags.ai_agents_enabled?'true':'false'}, AI_AGENTS_AUTO_SEND_ENABLED=${runtime.configured_auto_send_enabled?'true':'false'} → ${flags.auto_send_enabled?'true':'false'}${runtime.staging_mode?' (STAGING_MODE=true)':''}`);
   details.push(`AI компании: ${state.company_ai_enabled?'включён':'выключен'}; автоотправка компании: ${state.company_settings_configured?(state.auto_send_enabled?'разрешена':'выключена'):'настройки компании ещё не созданы'}`);
   details.push(`Автоотправка компании/сервера: ${state.auto_send_enabled?'разрешена':'запрещена'}/${flags.auto_send_enabled?'разрешена':'запрещена'}`);
   details.push(`Connect: ${state.connected_connect_accounts||0} подключений, ${state.active_connect_channels||0} активных каналов${(result.channels||[]).length?` (${result.channels.map(channel=>`${channel.name||'WhatsApp'} ${channel.channel_id}${channel.active?'':' — неактивен'}`).join(', ')})`:''}`);
   if(profile?.tenant_id&&state.tenant_id&&String(profile.tenant_id)!==String(state.tenant_id))details.push('Ошибка: настройки и диагностика открыты для разных компаний. Перезагрузите кабинет и выберите одну компанию.');
   if(!flags.ai_agents_enabled)details.push('Блокировка: на Railway в сервисе worker включите AI_AGENTS_ENABLED=true, затем дождитесь нового deployment.');
   if(!state.company_settings_configured||!state.company_ai_enabled)details.push('Блокировка компании: в AI Agents → Настройки включите «AI Agents активен для компании» и сохраните.');
   if(!state.active_connect_channels)details.push('Канал не привязан к этой компании: откройте Tənzimləmələr → Connect WhatsApp, подключите Connect и выберите канал для этой компании.');
   const linkedChannelIds=new Set((result.channels||[]).filter(channel=>channel.active).map(channel=>String(channel.channel_id)));
   const matchingAgents=(result.agents||[]).filter(agent=>agent.enabled&&(agent.connect_scope_channel_ids||[]).some(id=>!id||linkedChannelIds.has(String(id))));
   if((result.agents||[]).length)details.push(`Агенты: ${result.agents.map(agent=>`${agent.name||agent.agent_id}: ${agent.enabled?'включён':'выключен'}, ${agent.mode||'режим не задан'}, Connect scope ${(agent.connect_scope_channel_ids||[]).join(', ')||'не задан'}`).join('; ')}`);
   if(state.active_connect_channels&&!matchingAgents.length)details.push('Нет включённого агента с Connect scope для привязанного канала. В редакторе агента выберите точный WhatsApp-канал и сохраните.');
   if(runtime.configured_auto_send_enabled&&!flags.auto_send_enabled&&runtime.staging_mode)details.push('Переменная автоотправки задана, но runtime блокирует её в режиме STAGING_MODE. Проверьте, что production-сервис worker не запущен как staging.');
   if(!latest){details.push('Входящих событий Connect в BeinOne нет. Регистрация канала сама по себе не подтверждает доставку webhook: проверьте доставку событий на стороне Connect.');notice(details.join(' · '));return;}
   details.push(`Последнее событие: ${latest.received_at||'время неизвестно'}`,`состояние webhook: ${latest.event_state||'неизвестно'}`);
   if(latest.event_error)details.push(`webhook: ${latest.event_error}`);
   details.push(`агент: ${latest.agent_name||'не выбран'}`);
   if(latest.job_state)details.push(`AI-задача: ${latest.job_state}`);
   if(latest.job_error)details.push(`причина: ${latest.job_error}`);
   if(latest.run_state)details.push(`модель: ${latest.run_state}`);
   if(latest.auto_send_block_reason)details.push(`отправка: ${latest.auto_send_block_reason}`);
   notice(details.join(' · '));
  }catch(error){const status=Number.isInteger(error.status)?` (HTTP ${error.status})`:'';notice(`Не удалось получить диагностику${status}: ${error.message||'проверьте соединение с сервером'}`)}
  finally{button.disabled=false;button.textContent=t('diagnostics')}
 });
 function dialogStateMeta(value){const state=String(value||'').toLowerCase();if(state==='active')return{state,label:'AI активен'};if(state==='paused')return{state,label:'AI приостановлен'};if(state==='human')return{state,label:'Передан человеку'};if(state==='blocked')return{state,label:'AI заблокирован'};return{state:'blocked',label:'AI заблокирован'}}
 function dialogReason(value){const code=String(value||'').trim(),labels={manager_replied:'Сотрудник ответил вручную',manager_pause:'Сотрудник приостановил AI',human_handoff:'Сотрудник передал диалог человеку',customer_requested_manager:'Клиент запросил сотрудника',trigger_reply_sent_then_handoff:'После ответа AI диалог передан человеку',server_ai_disabled:'AI отключён на сервере',company_ai_disabled:'AI отключён для компании',emergency_stop:'Включена аварийная остановка',tenant_ai_unavailable:'AI недоступен для компании',agent_not_found:'Для диалога не найден агент',agent_disabled:'Агент отключён',ai_emergency_stop:'Включена аварийная остановка',connect_admission_blocked:'Канал или настройки компании не разрешают работу AI',ai_agents_server_disabled:'AI отключён на сервере',conversation_human_or_paused:'Диалог уже остановлен для человека или паузы',newer_inbound:'Получено более новое сообщение клиента'};return labels[code]||code}
 function dialogTime(value){if(!value)return'';const parsed=new Date(value);return Number.isNaN(parsed.getTime())?String(value):parsed.toLocaleString()}
 async function openAiDialog(row){const lead=String(row.lead_id||'').trim(),opener=window.openInboxChat||window.openDealViewById||window.openNoticeClient;if(!lead||typeof opener!=='function'){notice('Переписка пока недоступна для открытия в этом интерфейсе.');return}closeModal();await opener(lead)}
 async function loadHandoffs(){window.tenantOperator?.refresh();}

 async function syncChatAgentControl(force=false){if(!profile||!aiAllowed)return;const input=$('deal-chat-input')||$('notice-reply-input'),leadId=String(history.state?.leadId||'').trim();if(!input||!leadId){$('aiAgentChatToggle')?.remove();chatControlInput=input;chatControlLead=leadId;return}if(!force&&input===chatControlInput&&leadId===chatControlLead&&($('aiAgentChatToggle')||Date.now()-chatControlAttempt<5000))return;const request=++chatControlEpoch;chatControlInput=input;chatControlLead=leadId;chatControlAttempt=Date.now();$('aiAgentChatToggle')?.remove();let conversation='';let provider='kommo',channelId='';try{if(!conversation){const owned=await api(`conversations/for-lead/${encodeURIComponent(leadId)}`);conversation=String(owned?.conversation_id||'');provider=String(owned?.provider||'kommo');channelId=String(owned?.channel_id||'')}if(!conversation)return;const routeQuery=new URLSearchParams({provider,channel_id:channelId});const state=await api(`conversations/${encodeURIComponent(conversation)}/state?${routeQuery}`);if(request!==chatControlEpoch||input!==($('deal-chat-input')||$('notice-reply-input'))||String(history.state?.leadId||'')!==leadId)return;const meta=dialogStateMeta(state.display_state||state.state),box=document.createElement('div');box.id='aiAgentChatToggle';box.className='ai-agent-chat-toggle';const summary=document.createElement('div');summary.className='ai-agent-chat-summary';const stateText=document.createElement('span');stateText.className=`ai-agent-chat-state is-${meta.state}`;stateText.textContent=`${state.agent_name||'AI Agent'} · ${meta.label}`;summary.append(stateText);const reason=dialogReason(state.display_reason||state.resume_block_reason||state.reason);if(reason){const detail=document.createElement('small');detail.dataset.reason='';detail.textContent=`Причина: ${reason}`;summary.append(detail)}if(state.updated_at){const detail=document.createElement('small');detail.textContent=`Изменено: ${dialogTime(state.updated_at)}`;summary.append(detail)}box.append(summary);const addAction=(label,action,className='outline')=>{const button=document.createElement('button');button.type='button';button.className=`ai-agent-chat-toggle-button ${className}`;button.textContent=label;button.onclick=async()=>{button.disabled=true;const before=button.textContent;button.textContent='Сохраняю…';try{await setConversationAction(conversation,action,{provider,channelId,reason:action==='pause'?'webapp_chat_pause':action==='handoff'?'webapp_chat_handoff':'webapp_chat_resume'});await syncChatAgentControl(true);await loadHandoffs()}catch(error){button.textContent=error.message;button.disabled=false;setTimeout(()=>{if(!button.disabled)button.textContent=before},2800)}};box.append(button)};if(meta.state==='active'){addAction('Приостановить AI','pause');addAction('Передать человеку','handoff','outline danger')}else if((meta.state==='paused'||meta.state==='human')&&state.resume_allowed!==false){addAction('Возобновить AI','resume','primary')}else if(meta.state==='paused'||meta.state==='human'){const blocked=document.createElement('small');blocked.textContent=`Resume недоступен: ${dialogReason(state.resume_block_reason)||'обязательная блокировка'}`;box.append(blocked)}const field=input.closest('.notice-reply-field')||input.closest('.wa-composer')||input.parentElement,aiButton=field?.querySelector('#notice-reply-ai,#deal-chat-ai');if(aiButton)aiButton.insertAdjacentElement('afterend',box);else field.append(box)}catch{/* The server must resolve a tenant-owned dialogue before exposing control. */}}
 document.addEventListener('tenant-ai-agent-created',()=>load());
 document.addEventListener('tenant-ai-edit-created-agent',async event=>{try{const rows=await api('agents'),agent=rows.find(row=>row.id===event.detail?.agentId);if(agent)editAgent(agent)}catch(error){notice(window.aiExpertEditor?.error(error.message)||error.message)}});
 // Scoped agent documents deliberately do not load company settings, teams,
 // knowledge, diagnostics, simulations, destinations or provider refreshes.
 function createScopedAgentConsole(){
  let generation=0,identity='',snapshot=null,rows=[],options=null,loading=null,busy=false,scopedLoadedAt=0;
  const page=$('view-ai_agents'),host=document.createElement('article'),hidden=new Map();
  host.id='aiScopedDocuments';host.className='ai-scoped-documents';host.hidden=true;page?.append(host);
  const words=()=>({ru:{title:'AI-агенты',create:'Создать агента',refresh:'Обновить',name:'Название',instructions:'Инструкции',model:'Модель',sources:'Источники',mode:'Режим',manual:'Вручную',automatic:'Автоматически',enabled:'Включён',save:'Сохранить',cancel:'Отмена',edit:'Изменить',archive:'Архивировать неиспользуемого',limited:'Только документы агентов. Общие настройки, знания, команды и окончательное удаление доступны отдельно.',noRead:'Просмотр агентов не разрешён.',saved:'Сохранено',error:'Не удалось выполнить операцию'},az:{title:'AI agentləri',create:'Agent yarat',refresh:'Yenilə',name:'Ad',instructions:'Təlimatlar',model:'Model',sources:'Mənbələr',mode:'Rejim',manual:'Əl ilə',automatic:'Avtomatik',enabled:'Aktiv',save:'Saxla',cancel:'Ləğv et',edit:'Dəyiş',archive:'İstifadəsiz agenti arxivlə',limited:'Yalnız agent sənədləri. Ümumi ayarlar, bilik, komandalar və birdəfəlik silmə ayrıdır.',noRead:'Agentlərə baxış icazəsi yoxdur.',saved:'Saxlanıldı',error:'Əməliyyat alınmadı'},en:{title:'AI agents',create:'Create agent',refresh:'Refresh',name:'Name',instructions:'Instructions',model:'Model',sources:'Sources',mode:'Mode',manual:'Manual',automatic:'Automatic',enabled:'Enabled',save:'Save',cancel:'Cancel',edit:'Edit',archive:'Archive unused agent',limited:'Agent documents only. Shared settings, knowledge, teams and permanent deletion are separate.',noRead:'Agent viewing is not allowed.',saved:'Saved',error:'Operation failed'}}[window.tenantI18n?.language||'az']);
  const allowed=action=>snapshot?.capabilities?.ai_documents?.[action]===true;
  function clear(){scopedLoadedAt=0;rows=[];options=null;host.replaceChildren();}
  function show(){for(const child of page?.children||[]){if(child===host)continue;if(!hidden.has(child))hidden.set(child,child.hidden);child.hidden=true;}host.hidden=false;}
  function restore(){host.hidden=true;for(const [child,value]of hidden)child.hidden=value;hidden.clear();}
  async function request(path,method='GET',body){const epoch=generation,who=identity,member=snapshot.member;const response=await fetch(endpoint+path,{method,credentials:'same-origin',cache:'no-store',headers:{'X-Tenant-Id':String(member.tenant_id),'X-User-Id':String(member.telegram_id),...(body?{'Content-Type':'application/json'}:{})},...(body?{body:JSON.stringify({...body,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})}:{})});const payload=await response.json();if(epoch!==generation||who!==identity)throw new Error('companyChanged');if(!response.ok||!payload.success){if([401,403,404].includes(response.status)){clear();host.textContent=payload.error||words().error;}throw new Error(payload.error||words().error);}return payload.result;}
  function render(){
   show();const w=words();host.innerHTML=`<header class="ai-scoped-header"><div><h2>${esc(w.title)}</h2><p class="ai-scoped-description">${esc(w.limited)}</p></div><div class="ai-scoped-actions"><button type="button" data-scoped-refresh>${esc(w.refresh)}</button>${allowed('create')?`<button type="button" class="ai-scoped-primary" data-scoped-create ${options?'':'disabled'}>${esc(w.create)}</button>`:''}</div></header><p role="status" data-scoped-notice></p><div class="ai-scoped-list" data-scoped-list></div><div class="ai-scoped-editor" data-scoped-editor></div>`;
   host.querySelector('[data-scoped-refresh]').onclick=()=>load();host.querySelector('[data-scoped-create]')?.addEventListener('click',()=>edit(null));
   const list=host.querySelector('[data-scoped-list]');if(!allowed('view'))list.textContent=w.noRead;
   for(const row of rows){
    const card=document.createElement('article');card.className='ai-scoped-card';
    const heading=document.createElement('div');heading.className='ai-scoped-card-heading';const name=document.createElement('h3');name.textContent=row.name;heading.append(name);
    const mode=document.createElement('span');mode.className='ai-scoped-mode';mode.textContent=row.mode==='automatic'?w.automatic:w.manual;heading.append(mode);card.append(heading);
    const instructions=document.createElement('details');instructions.className='ai-scoped-instructions';const summary=document.createElement('summary');summary.textContent=w.instructions;instructions.append(summary);const text=document.createElement('p');text.textContent=row.instructions;instructions.append(text);card.append(instructions);
    const actions=document.createElement('div');actions.className='ai-scoped-actions';
    if(allowed('update')&&row.capabilities?.update){const button=document.createElement('button');button.type='button';button.textContent=w.edit;button.onclick=()=>edit(row);actions.append(button);}
    if(allowed('delete')&&row.capabilities?.delete){const button=document.createElement('button');button.type='button';button.className='ai-scoped-danger';button.dataset.scopedArchive=row.id;button.textContent=w.archive;button.onclick=async()=>{if(busy)return;busy=true;button.disabled=true;try{await request('agents/'+encodeURIComponent(row.id)+'/archive-unused','POST',{expected_version:row.version});await load();}catch(error){const notice=host.querySelector('[data-scoped-notice]');if(notice)notice.textContent=error.message;}finally{busy=false;button.disabled=false;}};actions.append(button);}
    if(actions.childElementCount)card.append(actions);list.append(card);
   }
  }
  function edit(row){if(!options||busy||!(row?allowed('update')&&row.capabilities?.update:allowed('create')))return;const w=words(),editor=host.querySelector('[data-scoped-editor]');const sources=[...(options?.external_channels||[]).map(item=>({label:item.name,scope:{provider:item.provider,channel_id:item.id}})),...(options?.connect_channels||[]).map(item=>({label:item.name,scope:{provider:'connect',channel_id:item.id}})),...(options?.stages||[]).map(item=>({label:((options.pipelines||[]).find(p=>String(p.pipeline_id)===String(item.pipeline_id))?.name||'')+' / '+item.name,scope:{provider:'kommo',pipeline_id:item.pipeline_id,stage_id:item.stage_id}}))];const key=source=>[source.provider||'kommo',source.channel_id||'',source.pipeline_id||'',source.stage_id||''].join(':');const saved=new Map((row?.scopes||[]).map(source=>[key(source),source]));editor.innerHTML=`<h3>${esc(row?w.edit:w.create)}</h3><form><label>${esc(w.mode)}<select name="mode"><option value="manual">${esc(w.manual)}</option><option value="automatic" ${row?.mode==='automatic'?'selected':''}>${esc(w.automatic)}</option></select></label><label>${esc(w.name)}<input name="name" required maxlength="120" value="${esc(row?.name||'')}"></label><label>${esc(w.instructions)}<textarea name="instructions" required>${esc(row?.instructions||'')}</textarea></label><label>${esc(w.model)}<select name="model"><option value=""></option>${(options?.models||[]).map(item=>`<option value="${esc(item.id)}" ${item.id===row?.model?'selected':''}>${esc((item.label||item.id)+(item.company_budget_supported===false?' · '+(({ru:'нет тарифа для общего лимита',az:'ümumi limit üçün tarif yoxdur',en:'no company-budget rate'})[window.tenantI18n?.language]||'ümumi limit üçün tarif yoxdur'):''))}</option>`).join('')}</select></label><label>${esc(w.sources)}<span data-scoped-source-picker></span><select name="sources" multiple>${sources.map((item,index)=>`<option value="${index}" ${saved.has(key(item.scope))?'selected':''}>${esc(item.label)}</option>`).join('')}</select></label><label><input name="enabled" type="checkbox" ${row?.enabled?'checked':''} ${row?'':'disabled'}>${esc(w.enabled)}</label><button type="submit" class="ai-save-action">${esc(w.save)}</button><button type="button" data-scoped-cancel>${esc(w.cancel)}</button></form>`;
   const form=editor.querySelector('form'),epoch=generation;const renderSources=()=>window.tenantDialogSourcePicker?.attachSelect(form.elements.sources,form.querySelector('[data-scoped-source-picker]'),w.sources);form.elements.sources.onchange=renderSources;renderSources();editor.scrollIntoView?.({block:'nearest',behavior:'smooth'});form.elements.name.focus();editor.querySelector('[data-scoped-cancel]').onclick=()=>{if(!busy)editor.replaceChildren();};form.onsubmit=async event=>{event.preventDefault();if(busy||epoch!==generation)return;busy=true;const save=form.querySelector('[type=submit]');save.setAttribute('aria-busy','true');save.textContent=agentEditorCopy().saving;for(const button of form.querySelectorAll('button'))button.disabled=true;const data={name:form.elements.name.value,instructions:form.elements.instructions.value,mode:form.elements.mode.value,scopes:[...form.elements.sources.selectedOptions].map(option=>{const scope=sources[Number(option.value)].scope;return saved.get(key(scope))||scope;}),...(row?{enabled:form.elements.enabled.checked,expected_version:row.version}:{enabled:false})};if(form.elements.model.value&&form.elements.model.value!==row?.model)data.model=form.elements.model.value;try{await request(row?'agents/'+row.id:'agents',row?'PATCH':'POST',data);if(epoch!==generation)return;editor.replaceChildren();await load();if(epoch===generation)host.querySelector('[data-scoped-notice]').textContent=w.saved;}catch(error){if(epoch===generation){const notice=host.querySelector('[data-scoped-notice]');if(notice)notice.textContent=error.message;}}finally{if(epoch===generation){busy=false;save.removeAttribute('aria-busy');save.textContent=w.save;for(const button of form.querySelectorAll('button'))button.disabled=false;}}};
  }
  function load(){if(!snapshot?.capabilities?.ai_documents?.scoped||!agentsVisible())return Promise.resolve();if(loading)return loading;const epoch=generation;loading=(async()=>{try{const result=await Promise.all([allowed('view')?request('agents'):[],(allowed('create')||allowed('update'))?request('agents/options?cached=1'):null]);if(epoch!==generation)return;[rows,options]=result;scopedLoadedAt=Date.now();render();}catch(error){if(epoch===generation){clear();show();host.textContent=error.message;}}finally{if(epoch===generation)loading=null;}})();return loading;}
  return {profile(data){
    const next=JSON.stringify([data?.member?.tenant_id,data?.member?.telegram_id,data?.member?.role,data?.member?.active,data?.member?.permissions,
      data?.member?.department_id,data?.capabilities?.ai_documents,data?.role_permissions]);
    const scoped=data?.member?.active!==false&&!!data?.capabilities?.ai_documents?.scoped;
    if(next===identity){snapshot=data;if(scoped&&!scopedLoadedAt)void load();return scoped;}
    generation++;identity=next;snapshot=data;loading=null;busy=false;scopedLoadedAt=0;clear();if(data?.member?.active!==false&&data?.capabilities?.ai_documents?.scoped){show();render();void load();return true;}restore();return false;},load,visit:()=>{if(!scopedLoadedAt||Date.now()-scopedLoadedAt>=30000)return load();}};
 }
 const scopedAgentConsole=createScopedAgentConsole();

 function receiveProfile(data){
  if($('view-ai_agents'))$('view-ai_agents').style.visibility='';
  const next=data?.member||null,nextScope=JSON.stringify([next?.tenant_id,next?.telegram_id,next?.role,next?.active,next?.permissions,data?.capabilities,data?.role_permissions]);
  if(nextScope!==profileScope){window.tenantAITools?.close();stashKnowledgeDraft();clearKnowledgeFields();knowledgeDraftScope='';document.querySelectorAll('[data-ai-overview-create],[data-ai-overview-settings]').forEach(button=>button.disabled=true);aiEpoch++;chatControlEpoch++;aiLoad=null;aiReady=false;aiLoadState='idle';closeModal();settings=null;simulationConfig=null;agents=[];selected=null;agentOptions={pipelines:[],stages:[],channels:[],models:[]};agentSave=null;renderAgentSave();$('aiStatusSummary').textContent='';$('aiAgentChatToggle')?.remove();if(editorPage)returnEditorHome();renderAgents();}
  profileScope=nextScope;profile=next;aiAllowed=!!next&&next.active!==false&&data?.capabilities?.modules?.ai_agents!==false;
  if(scopedAgentConsole.profile(data)){aiAllowed=false;return;}
  if(aiAllowed&&agentsVisible())void load({visit:true});
  if(!aiAllowed){$('aiAgentList').textContent=t('noAccess');$('aiAgentList').setAttribute('aria-busy','false');}
 }
 document.addEventListener('tenant-profile',event=>receiveProfile(event.detail));
 document.addEventListener('tenant-auth-invalid',()=>receiveProfile(null));
 document.addEventListener('tenant-auth-pending',()=>{scopedAgentConsole.profile(null);aiEpoch++;chatControlEpoch++;aiLoad=null;aiReady=false;aiAllowed=false;if(aiLoadState==='loading')aiLoadState='idle';if($('view-ai_agents'))$('view-ai_agents').style.visibility='hidden';});
 document.addEventListener('tenant-view',event=>{if(event.detail?.view==='ai_agents'){void scopedAgentConsole.visit();void load({visit:true}).then(restoreAgentRoute);}});
 if(window.tenantProfileSnapshot)receiveProfile(window.tenantProfileSnapshot);
 else fetch(uiConfig.profileUrl||'/api/platform/me',{credentials:'same-origin',cache:'no-store'}).then(response=>response.ok?response.json():null).then(data=>{if(!profile&&data?.member)receiveProfile(data)}).catch(()=>{});
})();
