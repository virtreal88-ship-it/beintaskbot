/* Bind the shared AI tools to the currently attested Instagram conversation. */
(()=>{
  'use strict';
  const labels={
    ru:{draft:'Подготовить черновик AI',agent:'AI-агент',choose:'Выберите агента',none:'Отключить агента',save:'Сохранить',use:'Вставить черновик',failed:'Не удалось подготовить черновик.',changed:'Диалог изменился. Проверьте последнее сообщение.',denied:'AI недоступен для этого диалога.',review:'Проверка перед отправкой'},
    az:{draft:'AI qaralaması hazırla',agent:'AI agenti',choose:'Agenti seçin',none:'Agenti söndür',save:'Yadda saxla',use:'Qaralamanı daxil et',failed:'Qaralamanı hazırlamaq mümkün olmadı.',changed:'Dialoq dəyişdi. Son mesajı yoxlayın.',denied:'Bu dialoq üçün AI əlçatan deyil.',review:'Göndərməzdən əvvəl yoxlama'},
    en:{draft:'Draft with AI',agent:'AI agent',choose:'Select an agent',none:'Disable agent',save:'Save',use:'Insert draft',failed:'Could not prepare the draft.',changed:'The conversation changed. Check the latest message.',denied:'AI is unavailable in this conversation.',review:'Review before sending'}
  };
  const budgetLabels={
    ru:{ai_spend_price_unknown:'Для этой модели не настроена стоимость. Черновик не запущен.',ai_spend_budget_exhausted:'Лимит расходов на ИИ исчерпан. Черновик не запущен.'},
    az:{ai_spend_price_unknown:'Bu modelin qiyməti təyin edilməyib. Qaralama hazırlanmadı.',ai_spend_budget_exhausted:'AI büdcə limiti bitib. Qaralama hazırlanmadı.'},
    en:{ai_spend_price_unknown:'This model has no configured price. The draft was not started.',ai_spend_budget_exhausted:'The AI spending limit has been reached. The draft was not started.'}
  };
  const element=(tag,text,cls)=>{
    const node=document.createElement(tag);if(text)node.textContent=text;if(cls)node.className=cls;
    if(tag==='button')node.type='button';return node;
  };
  const journalCopy={
    ru:{title:'Журнал ИИ',close:'Закрыть',loading:'Загрузка…',error:'Не удалось загрузить журнал.',empty:'Нет записей для этого диалога.',time:'Время входящего',queued:'В очереди',processing:'Обрабатывается',sent:'Отправлено',skipped:'Пропущено',unknown:'Отправка не подтверждена',ai_agent_handoff:'Нужен сотрудник',ai_agent_paused:'Автоответы приостановлены',ai_agent_resumed:'Автоответы возобновлены',ai_task_created:'ИИ создал задачу',action:'Действие в CRM подтверждено',settings_changed:'Настройки изменились',conversation_changed:'Диалог изменился',staff_control:'Диалог обрабатывается сотрудником или ИИ приостановлен',needs_employee:'Нужен сотрудник',expired:'Срок обработки истёк',schedule:'Вне рабочего графика',limit:'Достигнут лимит',disabled:'Автоответ недоступен',no_reply:'Ответ не сформирован',delivery_unconfirmed:'Отправка не подтверждена',other:'Причина не уточнена'},
    az:{title:'AI jurnalı',close:'Bağla',loading:'Yüklənir…',error:'Jurnalı yükləmək mümkün olmadı.',empty:'Bu dialoq üçün qeyd yoxdur.',time:'Gələn mesajın vaxtı',queued:'Növbədə',processing:'Emal olunur',sent:'Göndərildi',skipped:'Ötürüldü',unknown:'Göndəriş təsdiqlənməyib',ai_agent_handoff:'Əməkdaş tələb olunur',ai_agent_paused:'Avtomatik cavablar dayandırılıb',ai_agent_resumed:'Avtomatik cavablar bərpa olunub',ai_task_created:'AI tapşırıq yaratdı',action:'CRM əməliyyatı təsdiqləndi',settings_changed:'Parametrlər dəyişdi',conversation_changed:'Dialoq dəyişdi',staff_control:'Dialoqu əməkdaş idarə edir və ya AI dayandırılıb',needs_employee:'Əməkdaş tələb olunur',expired:'Emal müddəti başa çatıb',schedule:'İş vaxtından kənar',limit:'Limitə çatılıb',disabled:'Avtomatik cavab əlçatan deyil',no_reply:'Cavab hazırlanmayıb',delivery_unconfirmed:'Göndəriş təsdiqlənməyib',other:'Səbəb göstərilməyib'},
    en:{title:'AI journal',close:'Close',loading:'Loading…',error:'Could not load the journal.',empty:'No entries for this conversation.',time:'Incoming message time',queued:'Queued',processing:'Processing',sent:'Sent',skipped:'Skipped',unknown:'Send unconfirmed',ai_agent_handoff:'Staff needed',ai_agent_paused:'Automatic replies paused',ai_agent_resumed:'Automatic replies resumed',ai_task_created:'AI created a task',action:'CRM action confirmed',settings_changed:'Settings changed',conversation_changed:'Conversation changed',staff_control:'Staff control or AI pause',needs_employee:'Staff needed',expired:'Processing window expired',schedule:'Outside working hours',limit:'Limit reached',disabled:'Automatic reply unavailable',no_reply:'No reply generated',delivery_unconfirmed:'Send unconfirmed',other:'Reason unspecified'}
  };
  const journalMore={
    ru:{unrecorded:'Для этой переписки нет записей с подтверждённым источником.',drafted:'Черновик готов',failed:'Обработка не удалась',statusTime:'Обновлено',actionsOnly:'Для этого источника доступны только подтверждённые действия ИИ.'},
    az:{unrecorded:'Bu yazışma üçün mənbəyi təsdiqlənmiş qeyd yoxdur.',drafted:'Qaralama hazırdır',failed:'Emal uğursuz oldu',statusTime:'Yenilənib',actionsOnly:'Bu mənbə üçün yalnız təsdiqlənmiş AI əməliyyatları göstərilir.'},
    en:{unrecorded:'There are no source-verified records for this conversation.',drafted:'Draft prepared',failed:'Processing failed',statusTime:'Updated',actionsOnly:'Only confirmed AI actions are available for this source.'}
  };
  function mountJournal(view,secondary,member,isCurrent,requestJournal,menuHost){
    if(member?.role!=='owner'||!secondary)return;
    const disclosure=secondary.querySelector('#operatorMoreActions'),menu=disclosure?.querySelector('[role=menu]');
    if(!menu)return;
    const language=window.tenantI18n?.language;
    const t={...(journalCopy[language]||journalCopy.en),...(journalMore[language]||journalMore.en)};
    const button=element('button',t.title,'outline');
    if(!requestJournal)button.dataset.instagramAiJournal='';
    button.dataset.dialogAiJournal='';button.setAttribute('role','menuitem');
    (menuHost||menu).append(button);view.updateMenu?.();
    const modal=element('dialog');modal.dataset.instagramJournalPanel='';modal.setAttribute('aria-label',t.title);
    modal.style.inlineSize='min(34rem,calc(100% - 2rem))';
    modal.style.maxBlockSize='calc(100% - 2rem)';modal.style.overflow='auto';
    const header=element('header','','operator-client-panel-header');
    const close=element('button','×','outline');close.setAttribute('aria-label',t.close);
    const body=element('div','','operator-client-panel-content');body.setAttribute('aria-live','polite');
    header.append(element('h2',t.title),close);modal.append(header,body);
    let read=null, observer=null;
    close.onclick=()=>modal.close();
    modal.addEventListener('close',()=>{
      observer?.disconnect();observer=null;read?.abort();read=null;body.replaceChildren();modal.remove();
      if(isCurrent()&&!view.abort?.signal.aborted){
        const summary=disclosure.querySelector('summary');if(summary?.isConnected)summary.focus();
      }
    });
    view.abort?.signal.addEventListener('abort',()=>{observer?.disconnect();read?.abort();modal.remove();},{once:true});
    button.onclick=async()=>{
      if(!isCurrent()||view.abort?.signal.aborted||modal.open)return;
      disclosure.open=false;document.body.append(modal);modal.showModal();
      observer=new MutationObserver(()=>{if(modal.open&&(!disclosure.isConnected||!isCurrent()))modal.close();});
      observer.observe(document.getElementById('view-dialogs')||document.body,{childList:true,subtree:true});
      body.replaceChildren(element('p',t.loading));
      const pending=read=new AbortController();
      const stillHere=()=>read===pending&&modal.open&&isCurrent()&&!view.abort?.signal.aborted;
      try{
        let response;
        if(requestJournal)response=await requestJournal(pending.signal);
        else{
          const route=view.route;
          const params=new URLSearchParams({journal:'1',thread:route.conversation_id,source_revision:route.source_revision,
            expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id});
          response=await fetch('/api/platform/integrations/instagram/dialogs?'+params,
            {credentials:'same-origin',cache:'no-store',signal:pending.signal});
        }
        const data=await response.json();
        if(!response.ok){
          if(stillHere()&&data.error==='journal_route_unrecorded'){body.replaceChildren(element('p',t.unrecorded));return;}
          throw Error();
        }
        if(!stillHere())return;
        if(!Array.isArray(data.entries))throw Error();
        const list=element('ul');
        for(const entry of data.entries.slice(0,20)){
          const stamp=new Date(entry.at);if(!Number.isFinite(stamp.getTime()))continue;
          const attempt=entry.kind==='attempt';
          const label=attempt?(Object.hasOwn(t,entry.status)?t[entry.status]:null)
            :(Object.hasOwn(t,entry.kind)?t[entry.kind]:t.action);
          if(!label)continue;
          const row=element('li'),at=element('time',stamp.toLocaleString(language));at.dateTime=stamp.toISOString();
          row.append(element('strong',label),element('span',' · '+(attempt?(entry.time_kind==='status'?t.statusTime:t.time)+': ':'')),at);
          if(attempt&&entry.reason)row.append(element('p',Object.hasOwn(t,entry.reason)?t[entry.reason]:t.other));
          list.append(row);
        }
        body.replaceChildren(list.childElementCount?list:element('p',t.empty));
        if(data.coverage==='actions')body.append(element('p',t.actionsOnly));
      }catch{if(stillHere())body.replaceChildren(element('p',t.error));}
    };
  }
  function mount({view,form,button,secondary,member,isCurrent,post,refresh}){
    const language=window.tenantI18n?.language;
    const t=labels[language]||labels.en, budget=budgetLabels[language]||budgetLabels.en;
    mountJournal(view,secondary,member,isCurrent);
    const tools=window.tenantAITools;
    if(!button||!tools)return;
    const anchor=element('div'),panel=element('section'),draftPreview=element('div');
    panel.append(draftPreview,anchor);view.entry.before(panel);
    const follow=element('button',tools.followLabel(),'outline'),agent=element('span','','operator-agent-label');
    follow.hidden=true;agent.hidden=true;follow.dataset.igFollow='';secondary.prepend(agent,follow);
    const picker=element('select'),save=element('button',t.save,'outline'),settings=element('div');
    picker.setAttribute('aria-label',t.agent);save.dataset.igAgentSave='';settings.append(picker,save);
    const menu=secondary.querySelector('[role=menu]');
    let capability=null,latest=null,activeKey='',pickerKey='',busy=false,pendingReview=null,suppressReview=null,assignKey='',assignId='';
    const current=()=>isCurrent()&&!view.abort?.signal.aborted;
    const writable=()=>current()&&view.canReply&&!view.changing;
    const allowed=()=>writable()&&capability?.available===true;
    const eligible=()=>allowed()&&!view.sending&&latest?.direction==='incoming'&&latest.kind==='text'&&!!latest.body?.trim()
      &&!latest.deleted&&latest.id===view.work?.last_incoming;
    const live=key=>current()&&key===activeKey;
    const scopedRequest=(path,method,data)=>tools.dialogRequest(member,path,method,data,view.abort.signal);
    const payload=(message,id)=>({thread:view.route.conversation_id,source_revision:view.route.source_revision,
      revision:view.work.revision,source_message_id:message,request:id});
    function paint(){
      button.hidden=!capability;button.disabled=busy||!eligible();
      button.title=capability?.available?t.draft:t.denied;button.setAttribute('aria-label',button.title);
      follow.hidden=!allowed();follow.disabled=busy||!latest;
      settings.hidden=!capability?.assignment||!writable();save.hidden=settings.hidden;picker.disabled=busy||settings.hidden;
      if(settings.hidden)settings.remove();
      else if(settings.parentNode!==menu)menu.append(settings);
      save.disabled=busy||settings.hidden||!picker.value||!view.work?.last_incoming;
      view.updateMenu();
    }
    function updateAgents(){
      const assignment=capability?.assignment,key=JSON.stringify(assignment);
      if(pickerKey!==key){
        pickerKey=key;picker.replaceChildren(new Option(t.choose,''));
        if(assignment){
          picker.add(new Option(t.none,'none'));
          for(const row of assignment.agents||[])picker.add(new Option(row.name,row.id));
          picker.value=assignment.current_agent_id||(assignment.revision?'none':'');
        }
      }
      agent.textContent=[capability?.agent_name,capability?.review?t.review:null].filter(Boolean).join(' · ');
      agent.title=agent.textContent;agent.hidden=!agent.textContent;
    }
    picker.onchange=paint;
    save.onclick=async()=>{
      if(!writable()||!capability?.assignment||save.disabled||busy||!view.work.last_incoming)return;
      const id=picker.value==='none'?null:picker.value,version=capability.assignment.revision,key=activeKey;
      const token=JSON.stringify([key,id,version]);
      if(assignKey!==token){assignId=crypto.randomUUID();assignKey=token;}
      busy=true;paint();suppressReview=latest?.id;
      try{
        const result=await post('assign',{...payload(view.work.last_incoming,assignId),agent_id:id,assignment_revision:version});
        if(!live(key))return;
        if(result.state!=='applied'||!Number.isInteger(result.assignment_revision))throw Error();
        assignKey='';await refresh();
      }catch{if(live(key)){view.notice.textContent=t.changed;void refresh();}}
      finally{busy=false;if(current())paint();}
    };
    function toolRequest(key){
      return (path,method,data)=>{
        if(!allowed()||!live(key))throw Error('ai_tool_context_changed');
        return scopedRequest(path,method,data);
      };
    }
    follow.onclick=()=>{
      if(follow.disabled||!allowed())return;
      const key=activeKey;
      tools.showFollowUps(anchor,view.route,(path,method,data)=>{
        if(!live(key)||!allowed())throw Error('ai_follow_up_changed');
        if(path==='dialogs/follow-ups'){
          data={...data,source_revision:view.route.source_revision};
          if(data.action==='start')Object.assign(data,{revision:view.work.revision,source_message_id:latest.id});
        }
        return scopedRequest(path,method,data);
      },()=>allowed()&&live(key));
    };
    function insert(text,focus=true){
      view.input.value=text;view.input.dispatchEvent(new Event('input',{bubbles:true}));if(focus)view.input.focus();
    }
    async function generate(mode){
      if(busy||!eligible()||document.hidden||form.classList.contains('dialog-channel-muted'))return;
      if(view.media?.hasPendingUpload()||document.querySelector('.operator-media-preview[open]'))return;
      const key=activeKey,message=latest.id,before=view.input.value,auto=mode==='review';
      const retryKey=view.draftKey+':ai:'+mode;
      if(auto){
        if(!capability.review||pendingReview===key||suppressReview===message||before.trim())return;
        pendingReview=key;
      }
      const prior=JSON.parse(sessionStorage.getItem(retryKey)||'null');
      const signature=JSON.stringify([message,view.work.revision,capability.assignment?.revision,capability.agent_name]);
      const request=prior?.signature===signature?prior.request:crypto.randomUUID();
      sessionStorage.setItem(retryKey,JSON.stringify({signature,request}));
      busy=true;paint();
      const valid=()=>live(key)&&eligible();
      try{
        const result=await post(mode,payload(message,request));
        if(!valid()||result?.source_message_id!==message||document.hidden)return;
        sessionStorage.removeItem(retryKey);
        if(result.approval_required===true){
          tools.showReadApprovalRequired(anchor,result,toolRequest(key),valid);return;
        }
        if(!result||result.available===false||typeof result.text!=='string'||!result.text.trim())return;
        anchor.replaceChildren();draftPreview.replaceChildren();
        tools.showOperations(anchor,result.tool_operations,toolRequest(key),valid,result.intake,()=>{
          if(!current())return;view.canReply=false;view.input.disabled=true;view.send.disabled=true;paint();void refresh();
        });
        if(form.classList.contains('dialog-channel-muted')||view.input.value!==before||before.trim()){
          if(auto)return;
          const preview=element('p',result.text),use=element('button',t.use,'outline');draftPreview.append(preview,use);
          use.onclick=()=>{if(valid()&&!form.classList.contains('dialog-channel-muted')){insert(result.text);draftPreview.replaceChildren();}};
        }else insert(result.text,!auto);
      }catch(error){
        if([400,403,404,409,422].includes(error.status))sessionStorage.removeItem(retryKey);
        if(valid()){
          const budgetError=Object.hasOwn(budget,error.errorCode)?budget[error.errorCode]:null;
          view.notice.textContent=budgetError||tools.draftError(error)||(error.status===409?t.changed:t.failed);
          if(!budgetError&&(error.status===403||error.status===409))void refresh();
        }
      }finally{busy=false;if(current())paint();}
    }
    button.onclick=()=>void generate('reply');button.dataset.igDraft='';
    function history(page){
      const next=page?.messages?.at(-1)||null,ai=page?.ai||null;
      const key=JSON.stringify([view.canReply,view.work?.revision,next?.id,next?.body,next?.kind,next?.deleted,ai?.available,ai?.agent_name,ai?.assignment?.revision,ai?.review]);
      if(activeKey&&activeKey!==key){
        tools.dialogChanged(anchor);
        draftPreview.replaceChildren();anchor.replaceChildren();
        for(const section of panel.querySelectorAll('#operatorAIToolOperations,#operatorLiveFollowUps,[data-ai-intake-notice]'))section.remove();
      }
      activeKey=key;latest=next;capability=ai;
      updateAgents();paint();
      if(ai?.review)void generate('review');
    }
    return {history};
  }
  window.tenantInstagramAI={mount};
  window.tenantDialogAIJournal={mount({view,secondary,member,isCurrent,menuHost,getRoute,getRevision}){
    mountJournal(view,secondary,member,isCurrent,signal=>{
      const route=getRoute();
      const target={provider:route.provider,channel_id:String(route.channel_id||''),
        conversation_id:String(route.conversation_id||''),lead_id:Number(route.lead_id||0)};
      return fetch('/api/platform/dialogs/ai-journal',{method:'POST',credentials:'same-origin',
        cache:'no-store',signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({route:target,source_revision:getRevision?.()||'',
          expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})});
    },menuHost);
  }};
})();
