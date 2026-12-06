(() => {
  const root = document.getElementById('aiFollowUps');
  if (!root) return;
  const words = {
    ru:['Повторный контакт','Сценарии','Новый сценарий','Название','Условие запуска','Активен','По рабочему времени','При смене состояния диалога','При смене этапа сделки','Лимит сообщений','Шаги','Добавить шаг','Сохранить сценарий','Интервал','Минуты','Часы','Дни','Готовый текст','Инструкция для AI','Создать задачу','Текст или инструкция','Выше','Ниже','Удалить шаг','Изменить','Проверить','Активные симуляции','История симуляций','Пока пусто','Продвинуть время','Минут симуляции','Событие','Остановить','Нативный диалог','Есть сделка','Условие совпало','Запустить симуляцию','Режим симуляции. Клиенту ничего не отправляется, документы CRM не меняются.','Сначала сохраните основного агента.','Не удалось выполнить запрос.','Отменить симуляцию?','Включён','Выключен','Проверка сценария','Обновить','Остановить при изменениях','Источник'],
    az:['Təkrar əlaqə','Ssenarilər','Yeni ssenari','Ad','Başlama şərti','Aktivdir','İş qrafikinə uyğun','Dialoqun vəziyyəti dəyişdikdə','Sövdələşmənin mərhələsi dəyişdikdə','Mesaj limiti','Addımlar','Addım əlavə et','Ssenarini saxla','Fasilə','Dəqiqə','Saat','Gün','Hazır mətn','AI üçün təlimat','Tapşırıq yarat','Mətn və ya təlimat','Yuxarı','Aşağı','Addımı sil','Dəyiş','Yoxla','Aktiv simulyasiyalar','Simulyasiya tarixçəsi','Hələ boşdur','Vaxtı irəli çək','Simulyasiya dəqiqələri','Hadisə','Dayandır','Daxili dialoq','Sövdələşmə var','Şərt uyğundur','Simulyasiyanı başlat','Simulyasiya rejimi. Müştəriyə mesaj göndərilmir və CRM sənədləri dəyişmir.','Əvvəlcə əsas agenti saxlayın.','Sorğunu icra etmək olmadı.','Simulyasiya ləğv edilsin?','Aktiv','Söndürülüb','Ssenarinin yoxlanması','Yenilə','Dəyişiklikdə dayandır','Mənbə'],
    en:['Follow-ups','Scenarios','New scenario','Name','Start condition','Enabled','Respect working hours','When conversation status changes','When deal stage changes','Message limit','Steps','Add step','Save scenario','Delay','Minutes','Hours','Days','Fixed message','AI instructions','Create task','Text or instructions','Move up','Move down','Remove step','Edit','Test','Active simulations','Simulation history','Nothing here yet','Advance time','Simulated minutes','Event','Cancel','Native conversation','Has a deal','Condition matches','Start simulation','Simulation only. No customer messages or changes to CRM documents.','Save a primary agent first.','The request failed.','Cancel this simulation?','Enabled','Disabled','Test scenario','Refresh','Stop on changes','Source']
  };
  const keys = 'title scenarios create name condition enabled schedule dialog deal limit steps add save delay minutes hours days fixed generated task content up down remove edit test active history empty advance time event cancel native hasDeal match start warning saveAgent error confirm on off testTitle refresh stop source'.split(' ');
  const reasons = {
    ru:['Нет события','Ответ клиента','Ответ сотрудника','Клиент отказался','Состояние диалога изменилось','Этап сделки изменился','Сценарий неактуален','AI выключен','Доступ отозван','Запущено','Условие подтверждено','Условие не совпало','Ожидает срока или рабочего времени','Шаг симулирован','Шаг пропущен','Лимит сообщений','Остановлено','Агент недоступен или нет прав','Сценарий выключен','Отменено вручную','Завершено'],
    az:['Hadisə yoxdur','Müştəri cavab verdi','Əməkdaş cavab verdi','Müştəri imtina etdi','Dialoqun vəziyyəti dəyişdi','Mərhələ dəyişdi','Ssenari aktual deyil','AI söndürülüb','İcazə ləğv olundu','Başladı','Şərt təsdiqləndi','Şərt uyğun deyil','Vaxtı və ya iş qrafikini gözləyir','Addım simulyasiya edildi','Addım ötürüldü','Mesaj limiti','Dayandırıldı','Agent və ya icazə əlçatan deyil','Ssenari söndürülüb','Əl ilə ləğv olundu','Tamamlandı'],
    en:['No event','Customer replied','Staff replied','Customer opted out','Conversation status changed','Deal stage changed','Scenario no longer relevant','AI disabled','Access revoked','Started','Condition confirmed','Condition did not match','Waiting for time or working hours','Step simulated','Step skipped','Message limit','Stopped','AI or permission unavailable','Scenario disabled','Cancelled manually','Complete']
  };
  const eventKeys = 'none customer_replied staff_replied customer_opted_out dialog_changed deal_changed irrelevant ai_disabled permission_revoked'.split(' ');
  const reasonKeys = [...eventKeys, ...'started condition_confirmed condition_not_met not_due simulated skipped message_limit stopped permission_or_ai_unavailable scenario_disabled manual_cancel complete'.split(' ')];
  const labels = (table, keyList, key) => (table[window.tenantI18n?.language] || table.az)[keyList.indexOf(key)] || key;
  const t = key => labels(words, keys, key);
  const salesLabels = {
    ru:{create:'Новый сценарий продаж',trigger:'Результат задачи',no_answer:'Не дозвонились',callback_requested:'Нужно перезвонить',hint:'Сотрудник запускает сценарий из завершённой задачи. Он создаёт запрос на новую задачу, без сообщения клиенту.', unsupported:'Условие пока не поддерживается',owner:'Настройку сценария продаж меняет только владелец.'},
    az:{create:'Yeni satış ssenarisi',trigger:'Tapşırığın nəticəsi',no_answer:'Zəngə cavab verilmədi',callback_requested:'Geri zəng etmək lazımdır',hint:'Əməkdaş ssenarini tamamlanmış tapşırıqdan başladır. Müştəriyə mesaj göndərilmədən yeni tapşırıq sorğusu yaranır.',unsupported:'Bu şərt hələ dəstəklənmir',owner:'Satış ssenarisini yalnız sahib dəyişə bilər.'},
    en:{create:'New sales scenario',trigger:'Task outcome',no_answer:'No answer',callback_requested:'Callback needed',hint:'Staff start this from a completed task. It requests a new task without messaging the customer.',unsupported:'Condition not yet supported',owner:'Only the owner can edit this sales scenario.'}
  };
  const sales = () => salesLabels[window.tenantI18n?.language] || salesLabels.az;
  const salesEvents = ['no_answer','callback_requested'];
  const why = key => labels(reasons,reasonKeys,({scenario_no_longer_relevant:'irrelevant',wait:'not_due',cancelled:'manual_cancel',stop:'stopped'})[key]||key);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[ch]);
  const options = (rows,selected) => rows.map(([value,label]) => `<option value="${esc(value)}" ${value===selected?'selected':''}>${esc(label)}</option>`).join('');
  const check = (field, label, value) => `<label class="fu-check"><input type="checkbox" name="${field}" ${value?'checked':''}> ${esc(t(label))}</label>`;
  const kinds = () => [['fixed_message',t('fixed')],['generated_message',t('generated')],['task.create',t('task')],...['contact.create','company.create','dialog.comment','deal.create','deal.assign','deal.move','case.create','case.assign','task.assign','task.set_status'].map(id=>[id,window.tenantAITools?.toolLabel(id)||id])];
  const sources = () => [['beintaskbot',t('native')],['whatsapp','WhatsApp'],['tiktok','TikTok'],['instagram','Instagram'],['widget','Widget'],['kommo','Kommo']];
  const blank = () => ({kind:'fixed_message',delay:1,unit:'hours',content:''});
  const fields = () => ({name:'',condition:'',enabled:false,respect_schedule:true,message_limit:1,stop_on_dialog_change:true,stop_on_deal_change:true,steps:[blank()]});
  let agent, request, epoch=0, busy=false, result, draft, simulation, baseline='', error='';
  const date = value => new Date(value).toLocaleString(document.documentElement.lang || 'az');

  const parameterFields={
    'deal.create':['title','pipeline_id','stage_id'],'case.create':['title','description','next_steps'],
    'deal.assign':['responsible_id','target'],'deal.move':['stage_id'],'case.assign':['responsible_id'],
    'task.assign':['responsible_id'],'task.set_status':['status']
  };
  const parameterLabels=()=>({
    ru:{target:'Источник сделки',previous:'Из предыдущего шага',existing:'Существующая сделка — явный выбор сотрудником',title:'Название',pipeline_id:'ID воронки',stage_id:'ID этапа',description:'Описание проблемы',next_steps:'Что требуется сделать',responsible_id:'ID сотрудника',status:'Статус задачи',open:'Открыта',completed:'Выполнена'},
    az:{target:'Sövdələşmə mənbəyi',previous:'Əvvəlki addımdan',existing:'Mövcud sövdələşmə — əməkdaşın açıq seçimi',title:'Ad',pipeline_id:'Mərhələlər qrupunun ID-si',stage_id:'Mərhələ ID-si',description:'Problemin təsviri',next_steps:'Nə etmək lazımdır',responsible_id:'Əməkdaş ID-si',status:'Tapşırığın statusu',open:'Açıq',completed:'Tamamlanıb'},
    en:{target:'Deal source',previous:'From previous step',existing:'Existing deal — explicit staff selection',title:'Title',pipeline_id:'Pipeline ID',stage_id:'Stage ID',description:'Problem description',next_steps:'Next steps',responsible_id:'Employee ID',status:'Task status',open:'Open',completed:'Completed'}
  })[window.tenantI18n?.language||'az'];
  function fieldsForStep(step,i) {
    const fields=parameterFields[step.kind];
    if(!fields){
      const taskHint=step.kind==='task.create'?({ru:'Самостоятельная задача: сделка не требуется. Выполнение зависит от разрешения инструмента.',az:'Müstəqil tapşırıq: sövdələşmə tələb olunmur. İcra alətin icazəsindən asılıdır.',en:'Standalone task: no deal is required. Execution depends on the tool permission.'})[window.tenantI18n?.language||'az']:'';
      return `<textarea name="content${i}" aria-label="${t('content')}" placeholder="${t('content')}" maxlength="4000" rows="2" required>${esc(step.content)}</textarea>${taskHint?`<p class="sub">${esc(taskHint)}</p>`:''}`;
    }
    const labels=parameterLabels();
    return `<div class="fu-grid">${fields.map(key=>{
      const name='parameter'+i+'_'+key,value=step.parameters?.[key]??'';
      const input=key==='target'?`<select name="${name}">${options([['previous',labels.previous],['existing',labels.existing]],value||'previous')}</select>`:key==='status'
        ?`<select name="${name}" required>${options([['',''],['open',labels.open],['completed',labels.completed]],value)}</select>`
        :`<input name="${name}" ${key==='responsible_id'?'type="number" min="1"':'maxlength="1000"'} value="${esc(value)}" required>`;
      return `<label>${labels[key]}${input}${key==='target'?`<small class="sub">${esc(window.tenantAITools?.existingDealHint?.()||'')}</small>`:''}</label>`;
    }).join('')}</div>`;
  }

  function readDraft() {
    const form=root.querySelector('[data-fu-editor]');
    if (!draft || !form) return;
    const data=new FormData(form), config=draft.config;
    if(config.sales_event){
      const event=data.get('sales_event');
      if(!salesEvents.includes(event) || result?.can_manage_sales!==true)return;
      Object.assign(config,{sales_event:event,name:data.get('name'),condition:data.get('condition'),
        enabled:data.has('enabled'),respect_schedule:data.has('respect_schedule'),message_limit:0,
        stop_on_dialog_change:true,stop_on_deal_change:true,steps:[{kind:'task.create',
          delay:Number(data.get('delay0')),unit:data.get('unit0'),content:data.get('content0')||''}]});
      return;
    }
    for(const key of ['name','condition'])config[key]=data.get(key);
    for(const key of ['enabled','respect_schedule','stop_on_dialog_change','stop_on_deal_change'])config[key]=data.has(key);
    config.message_limit=Number(data.get('message_limit'));
    config.steps=config.steps.map((_,i)=>{
      const kind=data.get('kind'+i),fields=parameterFields[kind];
      const step={kind,delay:Number(data.get('delay'+i)),unit:data.get('unit'+i),content:fields?'':data.get('content'+i)||''};
      if(fields)step.parameters=Object.fromEntries(fields.filter(key=>key!=='target'||data.get('parameter'+i+'_'+key)==='existing').map(key=>{
        const value=data.get('parameter'+i+'_'+key)||'';
        return [key,key==='responsible_id'?Number(value):value];
      }));
      return step;
    });
  }

  const signature = config => JSON.stringify([
    ...['sales_event','name','condition','enabled','respect_schedule','stop_on_dialog_change','stop_on_deal_change','message_limit'].map(key=>config[key]),
    config.steps.map(step=>[step.kind,step.delay,step.unit,step.content,step.parameters])
  ]);

  function dirty(){
    if(!draft)return false;
    readDraft();
    return signature(draft.config)!==baseline;
  }
  function openDraft(value){
    draft=structuredClone(value);
    baseline=signature(draft.config);
    simulation=null;
    render();
    root.querySelector('[name=name]').focus();
    root.dispatchEvent(new Event('change',{bubbles:true}));
  }

  function editor() {
    if(!draft)return '';
    const c=draft.config;
    if(c.sales_event){
      const l=sales(),step=c.steps[0];
      if(result?.can_manage_sales!==true || !salesEvents.includes(c.sales_event))return '';
      return `<form class="fu-card fu-editor" data-fu-editor><p class="sub">${esc(l.hint)}</p><div class="fu-grid">
        <label>${t('name')}<input name="name" maxlength="120" required value="${esc(c.name)}"></label>
        <label>${esc(l.trigger)}<select name="sales_event">${options(salesEvents.map(key=>[key,l[key]]),c.sales_event)}</select></label>
        </div><label>${t('condition')}<textarea name="condition" maxlength="700" rows="2" required>${esc(c.condition)}</textarea></label>
        <div class="fu-inline">${check('enabled','enabled',c.enabled)}${check('respect_schedule','schedule',c.respect_schedule)}</div>
        <h4>${t('task')}</h4><div class="fu-step-top">
        <label>${t('delay')}<input name="delay0" type="number" min="1" required value="${esc(step.delay)}"></label>
        <select name="unit0" aria-label="${t('delay')}">${options(['minutes','hours','days'].map(u=>[u,t(u)]),step.unit)}</select>
        </div>${fieldsForStep(step,0)}<button class="primary" type="submit">${t('save')}</button></form>`;
    }
    return `<form class="fu-card fu-editor" data-fu-editor><div class="fu-grid">
      <label>${t('name')}<input name="name" maxlength="120" required value="${esc(c.name)}"></label>
      <label>${t('limit')}<input name="message_limit" type="number" min="0" max="10" required value="${c.message_limit}"></label>
    </div><label>${t('condition')}<textarea name="condition" maxlength="700" rows="2" required>${esc(c.condition)}</textarea></label>
    <div class="fu-inline">${check('enabled','enabled',c.enabled)}${check('respect_schedule','schedule',c.respect_schedule)}</div>
    <details><summary>${t('stop')}</summary>${check('stop_on_dialog_change','dialog',c.stop_on_dialog_change)}${check('stop_on_deal_change','deal',c.stop_on_deal_change)}</details>
    <h4>${t('steps')}</h4>
    <ol class="fu-steps">${c.steps.map((s,i)=>`<li><div class="fu-step-top">
      <select name="kind${i}" aria-label="${t('steps')} ${i+1}">${options(kinds(),s.kind)}</select>
      <label>${t('delay')}<input name="delay${i}" type="number" min="1" required value="${s.delay}"></label>
      <select name="unit${i}" aria-label="${t('delay')}">${options(['minutes','hours','days'].map(u=>[u,t(u)]),s.unit)}</select>
      <div class="fu-inline fu-reorder"><button type="button" class="outline" aria-label="${t('up')}" data-fu-move="-1" data-index="${i}" ${i?'':'disabled'}>↑</button>
      <button type="button" class="outline" aria-label="${t('down')}" data-fu-move="1" data-index="${i}" ${i<c.steps.length-1?'':'disabled'}>↓</button>
      <button type="button" class="outline" aria-label="${t('remove')}" data-fu-remove="${i}" ${c.steps.length>1?'':'disabled'}>×</button></div>
      </div>${fieldsForStep(s,i)}</li>`).join('')}</ol>
    <div class="fu-inline"><button type="button" class="outline" data-fu-add ${c.steps.length>=10?'disabled':''}>${t('add')}</button><button class="primary" type="submit">${t('save')}</button></div></form>`;
  }

  function runForm() {
    return !simulation?'':`<form data-fu-start class="fu-card"><h4>${t('testTitle')} · ${esc(simulation.config.name)}</h4>
    <p>${esc(simulation.config.condition)}</p>
    <label>${t('source')}<select name="source">${options(sources(),'beintaskbot')}</select></label>
    <div class="fu-inline">${check('has_deal','hasDeal',false)}${check('condition_matches','match',true)}</div>
    <button class="outline" type="submit">${t('start')}</button></form>`;
  }

  function render() {
    document.getElementById('aiFollowUpsTabLabel').textContent=t('title');
    if(!agent || agent.role!=='primary'){
      root.textContent=t('saveAgent');return;
    }
    const current=result||{scenarios:[],simulations:[],history:[]};
    const active=current.simulations.filter(row=>row.state==='active');
    root.innerHTML=`<div class="fu-heading"><div><h3>${t('title')}</h3><p class="sub">${t('warning')}</p></div>
    <div class="fu-inline"><button class="outline" type="button" data-fu-refresh>${t('refresh')}</button><button class="primary" type="button" data-fu-new>${t('create')}</button>${current.can_manage_sales===true?`<button class="outline" type="button" data-fu-new-sales>${esc(sales().create)}</button>`:''}</div></div>
    <p role="status" class="sub" data-fu-status>${esc(error)}</p>
    <div class="fu-workspace"><div>
      <h4>${t('scenarios')}</h4><ul class="fu-list">${current.scenarios.map(row=>`<li class="fu-card"><div class="fu-heading"><div><b>${esc(row.config.name)}</b>
        <span class="fu-chip">${t(row.config.enabled?'on':'off')}</span>${row.config.sales_event?` <span class="fu-chip">${esc(sales()[row.config.sales_event]||sales().unsupported)}</span>`:''}</div><div class="fu-inline">${!row.config.sales_event||(current.can_manage_sales===true&&salesEvents.includes(row.config.sales_event))?`<button class="outline" data-fu-edit="${esc(row.id)}">${t('edit')}</button>`:''}
        <button class="outline" data-fu-test="${esc(row.id)}">${t('test')}</button></div></div><p>${esc(row.config.condition)}</p></li>`).join('')||`<li class="sub">${t('empty')}</li>`}</ul>
      ${editor()}${runForm()}
    </div><div>
      <h4>${t('active')}</h4><div class="fu-list">${active.map(row=>`<form class="fu-card" data-fu-run="${esc(row.id)}"><b>${esc(row.name)}</b>
        <p class="sub">${esc(sources().find(([key])=>key===row.context.source)?.[1])} · ${esc(date(row.current_at))}</p>
        <div class="fu-grid"><label>${t('time')}<input name="minutes" type="number" min="0" max="43200" value="60" required></label>
        <label>${t('event')}<select name="event">${options(eventKeys.map(key=>[key,why(key)]),'none')}</select></label></div>
        <div class="fu-inline"><button class="outline" type="submit">${t('advance')}</button><button class="outline" type="button" data-fu-cancel="${esc(row.id)}">${t('cancel')}</button></div></form>`).join('')||`<p class="sub">${t('empty')}</p>`}</div>
      <h4>${t('history')}</h4><ol class="fu-history">${current.history.map(row=>`<li><small>${esc(date(row.simulated_at))}</small> <b>${esc(row.name)}</b>
        <p>${esc(why(row.detail.state))}${row.detail.kind?' · '+esc(kinds().find(([key])=>key===row.detail.kind)?.[1]):''}${row.detail.reason&&why(row.detail.reason)!==why(row.detail.state)?' · '+esc(why(row.detail.reason)):''}
        ${row.detail.due_at&&row.detail.state==='wait'?' · '+esc(date(row.detail.due_at)):''}</p></li>`).join('')||`<li class="sub">${t('empty')}</li>`}</ol>
    </div></div>`;
  }

  async function load(data, completed) {
    if(!agent||busy)return;
    const before=epoch;
    busy=true;
    const buttons=[...root.querySelectorAll('button:not(:disabled)')];
    buttons.forEach(button=>button.disabled=true);
    try{
      const payload=await request(`agents/${encodeURIComponent(agent.id)}/follow-ups`,data?'POST':'GET',data);
      if(before!==epoch)return;
      result=payload;error='';
      completed?.();
      render();
    }catch(e){
      if(before!==epoch)return;
      error=({'follow_up_changed':{ru:'Сценарий или симуляция изменились. Обновите список.',az:'Ssenari və ya simulyasiya dəyişib. Siyahını yeniləyin.',en:'The scenario or simulation changed. Refresh the list.'}}[e.message]?.[window.tenantI18n?.language])||t('error');
      const host=root.querySelector('[data-fu-status]');
      if(host)host.textContent=error;
    }finally{
      if(before===epoch){busy=false;buttons.forEach(button=>button.disabled=false);}
    }
  }

  root.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b||busy)return;
    const row=result?.scenarios.find(x=>x.id===(b.dataset.fuEdit||b.dataset.fuTest));
    if(b.hasAttribute('data-fu-refresh')){readDraft();load();return;}
    if(b.hasAttribute('data-fu-new-sales')&&result?.can_manage_sales===true){
      openDraft({id:crypto.randomUUID(),version:0,config:{...fields(),sales_event:'no_answer',message_limit:0,steps:[{...blank(),kind:'task.create'}]}});return;
    }
    if(b.hasAttribute('data-fu-new')){openDraft({id:crypto.randomUUID(),version:0,config:fields()});return;}
    if(row&&b.dataset.fuEdit&&(!row.config.sales_event||(result?.can_manage_sales===true&&salesEvents.includes(row.config.sales_event)))){openDraft(row);return;}
    if(row&&b.dataset.fuTest){readDraft();simulation=structuredClone(row);simulation.runId=crypto.randomUUID();render();root.querySelector('[data-fu-start] select').focus();return;}
    if(b.dataset.fuCancel){
      const run=result.simulations.find(x=>x.id===b.dataset.fuCancel);
      if(run&&confirm(t('confirm'))){readDraft();load({action:'cancel',id:run.id,request_id:crypto.randomUUID(),expected_version:run.version});}
      return;
    }
    if(!draft)return;
    readDraft();
    const steps=draft.config.steps;
    if(b.hasAttribute('data-fu-add')&&steps.length<10)steps.push(blank());
    else if(b.dataset.fuRemove!==undefined&&steps.length>1)steps.splice(Number(b.dataset.fuRemove),1);
    else if(b.dataset.fuMove){
      const i=Number(b.dataset.index),to=i+Number(b.dataset.fuMove);
      if(to>=0&&to<steps.length)[steps[i],steps[to]]=[steps[to],steps[i]];
    }else return;
    render();
    root.dispatchEvent(new Event('change',{bubbles:true}));
  });

  root.addEventListener('change',e=>{
    const field=e.target,match=/^kind(\d+)$/.exec(field.name||'');
    if(!draft||busy||!match)return;
    const index=Number(match[1]),before=draft.config.steps[index]?.kind;
    if(!parameterFields[before]&&!parameterFields[field.value])return;
    const name=field.name;
    readDraft();
    render();
    root.querySelector('[name="'+name+'"]')?.focus();
  });

  root.addEventListener('submit',e=>{
    e.preventDefault();if(busy)return;
    const form=e.target,data=new FormData(form);
    readDraft();
    if(form.hasAttribute('data-fu-editor')&&draft){
      if(draft.config.sales_event&&result?.can_manage_sales!==true)return;
      if(draft.config.steps.some((step,i)=>step.kind==='deal.assign'&&(!(step.parameters?.target==='existing'?i===0:['deal.create','deal.move'].includes(draft.config.steps[i-1]?.kind))||!Number.isSafeInteger(step.parameters?.responsible_id)||step.parameters.responsible_id<1))){error=({ru:'Для первого шага явно выберите существующую сделку. Иначе назначение должно идти после создания или смены этапа. Укажите ID ответственного.',az:'İlk addım üçün mövcud sövdələşməni açıq seçin. Digər hallarda təyinat yaratma və ya mərhələ dəyişikliyindən sonra olmalıdır. Əməkdaş ID-sini göstərin.',en:'Explicitly choose an existing deal for the first step; otherwise assignment must follow creation or stage change. Enter a responsible employee ID.'})[window.tenantI18n?.language||'az'];render();return;}
      load({action:'save',id:draft.id,expected_version:draft.version,config:draft.config},()=>{draft=null;baseline='';root.dispatchEvent(new Event('change',{bubbles:true}));});
    }else if(form.hasAttribute('data-fu-start')&&simulation){
      load({action:'start',id:simulation.runId,scenario_id:simulation.id,expected_version:simulation.version,
            source:data.get('source'),has_deal:data.has('has_deal'),matches:data.has('condition_matches')},()=>{simulation=null;});
    }else if(form.dataset.fuRun){
      const run=result.simulations.find(x=>x.id===form.dataset.fuRun);
      if(run)load({action:'advance',id:run.id,request_id:crypto.randomUUID(),expected_version:run.version,
                   minutes:Number(data.get('minutes')),event:data.get('event')});
    }
  });
  document.addEventListener('tenant-language',()=>{
    document.getElementById('aiFollowUpsTabLabel').textContent=t('title');
    if(agent&&!busy){readDraft();render();}
  });
  let identity;
  document.addEventListener('tenant-profile',event=>{
    const member=event.detail?.member, current=member&&[member.tenant_id,member.telegram_id].join(':');
    if(identity!==current){
      identity=current;epoch++;busy=false;agent=request=result=draft=simulation=null;error='';root.replaceChildren();
    }
  });
  document.getElementById('aiFollowUpsTabLabel').textContent=t('title');
  window.tenantAIFollowUps={dirty,close(){
    epoch++;busy=false;agent=request=result=draft=simulation=null;baseline=error='';root.replaceChildren();
  },open(selected,api){
    readDraft();
    const preserve=agent?.id===selected?.id;
    epoch++;busy=false;agent=selected?.id?selected:null;request=api;error='';
    if(!preserve)result=draft=simulation=null;
    render();
    if(agent?.role==='primary')load();
  }};
})();
