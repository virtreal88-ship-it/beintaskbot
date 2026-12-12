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
  const why = key => labels(reasons,reasonKeys,({scenario_no_longer_relevant:'irrelevant',wait:'not_due',cancelled:'manual_cancel',stop:'stopped'})[key]||key);
  const liveCopy = () => ({
    ru:{toggle:'Автоматически отправить один готовый текст через 24 часа тишины и завершить после отправки',title:'Повторный контакт: отправки и пропуски',pending:'Ожидает',sent:'Отправлено, диалог завершён',changed:'Отправлено, диалог изменился и не закрыт',expired:'Окно отправки источника истекло. Диалог не закрыт.',stopped:'Не отправлено, диалог не закрыт',notice:'Работает в назначенных источниках агента, если источник разрешает отправку. Быстрые тесты ниже ничего не отправляют.'},
    az:{toggle:'24 saat cavab gəlməsə, bir hazır mesajı avtomatik göndər və sonra dialoqu tamamla',title:'Təkrar əlaqə: göndərişlər və ötürülənlər',pending:'Gözləyir',sent:'Göndərildi, dialoq tamamlandı',changed:'Göndərildi, dialoq dəyişdiyi üçün bağlanmadı',expired:'Mənbənin göndərmə müddəti bitib. Dialoq bağlanmadı.',stopped:'Göndərilmədi, dialoq bağlanmadı',notice:'Mənbə icazə verdikdə agentin təyin olunduğu mənbələrdə işləyir. Aşağıdakı sınaqlar mesaj göndərmir.'},
    en:{toggle:'Send one fixed message after 24 hours of silence and close after sending',title:'Repeat contact: sends and skips',pending:'Waiting',sent:'Sent and closed',changed:'Sent; conversation changed and was not closed',expired:'The source messaging window expired. Conversation was not closed.',stopped:'Not sent; conversation was not closed',notice:'Runs on sources assigned to the agent when the source allows sending. Tests below send nothing.'}
  })[window.tenantI18n?.language||'az'];
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[ch]);
  const options = (rows,selected) => rows.map(([value,label]) => `<option value="${esc(value)}" ${value===selected?'selected':''}>${esc(label)}</option>`).join('');
  const check = (field, label, value) => `<label class="fu-check"><input type="checkbox" name="${field}" ${value?'checked':''}> ${esc(t(label))}</label>`;
  const kinds = () => [['fixed_message',t('fixed')],['generated_message',t('generated')],['task.create',t('task')],...['contact.create','company.create','dialog.comment','deal.create','deal.assign','deal.move','case.create','case.assign','task.assign','task.set_status'].map(id=>[id,window.tenantAITools?.toolLabel(id)||id])];
  const sources = () => [['beintaskbot',t('native')],['whatsapp','WhatsApp'],['tiktok','TikTok'],['instagram','Instagram'],['widget','Widget'],['kommo','Kommo']];
  const blank = () => ({kind:'fixed_message',delay:1,unit:'hours',content:''});
  const fields = () => ({name:'',condition:'',enabled:false,respect_schedule:true,message_limit:1,stop_on_dialog_change:true,stop_on_deal_change:true,steps:[blank()]});
  const builder=window.tenantFollowUpBuilder, expanded=new Map();
  let builderOptions;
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
    if(draft.config.schema_version===2){draft.config=builder.read(form,draft.config,expanded);return;}
    const data=new FormData(form), config=draft.config;
    for(const key of ['name','condition'])config[key]=data.get(key);
    for(const key of ['enabled','respect_schedule','stop_on_dialog_change','stop_on_deal_change'])config[key]=data.has(key);
    if(result?.repeat_contact?.available)config.automatic_on_silence=data.has('automatic_on_silence');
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

  const signature = config => config.schema_version===2 ? JSON.stringify(config) : JSON.stringify([
    ...['name','condition','enabled','respect_schedule','stop_on_dialog_change','stop_on_deal_change','message_limit'].map(key=>config[key]),
    !!config.automatic_on_silence,config.steps.map(step=>[step.kind,step.delay,step.unit,step.content,step.parameters])
  ]);

  function dirty(){
    if(!draft)return false;
    readDraft();
    return signature(draft.config)!==baseline;
  }
  function followupRoute(id,replace=false){const url=new URL(location.href);if(id)url.searchParams.set('ai_followup',id);else url.searchParams.delete('ai_followup');if(url.href!==location.href)history[replace?'replaceState':'pushState']({...history.state},'',url);}
  function restoreFollowupRoute(){if(!agent||!result||new URLSearchParams(location.search).get('ai_section')!=='follow-ups')return;const id=new URLSearchParams(location.search).get('ai_followup');if(draft&&(String(draft.id)===id||(id==='new'&&!draft.version)))return;if(draft&&dirty()&&!confirm(({ru:'Оставить несохранённые изменения?',az:'Yadda saxlanılmamış dəyişiklikləri tərk edirsiniz?',en:'Discard unsaved changes?'})[window.tenantI18n?.language||'az'])){followupRoute(draft.version?draft.id:'new',true);return;}if(!id){draft=null;baseline='';render();return;}const row=result.scenarios.find(item=>String(item.id)===id);if(row)openDraft(row,false);else if(id==='new')openDraft({id:crypto.randomUUID(),version:0,config:builder&&result.repeat_contact?.builder_live===true?builder.fields():fields()},false);}
  window.addEventListener('popstate',restoreFollowupRoute);
  function openDraft(value,navigate=true){
    draft=structuredClone(value);expanded.clear();
    baseline=signature(draft.config);
    simulation=null;
    if(navigate)followupRoute(value.version?value.id:'new');
    render();
    root.querySelector('[name=name]').focus();
    root.dispatchEvent(new Event('change',{bubbles:true}));
  }

  function editor() {
    if(!draft)return '';
    const c=draft.config;
    if(c.schema_version===2)return builder.render(c,expanded,builderOptions,result?.repeat_contact?.builder_live===true);
    return `<form class="fu-card fu-editor" data-fu-editor><div class="fu-grid">
      <label>${t('name')}<input name="name" maxlength="120" required value="${esc(c.name)}"></label>
      <label>${t('limit')}<input name="message_limit" type="number" min="0" max="10" required value="${c.message_limit}"></label>
    </div><label>${t('condition')}<textarea name="condition" maxlength="700" rows="2" required>${esc(c.condition)}</textarea></label>
    <div class="fu-inline">${check('enabled','enabled',c.enabled)}${check('respect_schedule','schedule',c.respect_schedule)}</div>
    ${result?.repeat_contact?.available ? `<label class="fu-check"><input type="checkbox" name="automatic_on_silence" ${c.automatic_on_silence?'checked':''}> ${esc(liveCopy().toggle)}</label>` : ''}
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
    <p>${esc(simulation.config.condition||t('warning'))}</p>
    <label>${t('source')}<select name="source">${options(sources(),'beintaskbot')}</select></label>
    <div class="fu-inline">${check('has_deal','hasDeal',false)}${check('condition_matches','match',true)}</div>
    <button class="outline" type="submit">${t('start')}</button></form>`;
  }

  function render() {
    document.getElementById('aiFollowUpsTabLabel').textContent=t('title');
    if(!agent || agent.role!=='primary'){
      root.textContent=t('saveAgent');return;
    }
    if(draft){
      const lang=window.tenantI18n?.language||'az';
      const heading=({ru:'Редактирование',az:'Redaktə',en:'Edit'})[lang];
      root.innerHTML=`<header class="fu-editor-page-head"><button type="button" class="outline" data-fu-editor-back>← ${t('title')}</button><div class="sub">${esc(agent.name)} › ${t('title')} › ${esc(heading)}</div><h2>${esc(heading)} ${esc(draft.config.name||'')}</h2></header><p role="status" class="sub" data-fu-status>${esc(error)}</p>${editor()}${draft.config.schema_version===2?'':`<button class="outline" type="button" data-fub-cancel>${t('cancel')}</button>`}`;
      return;
    }
    const current=result||{scenarios:[],simulations:[],history:[]};
    const active=current.simulations.filter(row=>row.state==='active');
    const live=current.repeat_contact;
    const copy=liveCopy();
    const isBuilder=!!builder&&live?.builder_live===true;
    const sentOnly={ru:'Отправлено',az:'Göndərildi',en:'Sent'}[window.tenantI18n?.language||'az'];
    const sentAlreadyClosed={ru:'Отправлено. Диалог уже был закрыт',az:'Göndərildi. Dialoq artıq bağlı idi',en:'Sent. The conversation was already closed'}[window.tenantI18n?.language||'az'];
    const sendUntil={ru:'Отправить до',az:'Göndəriş üçün son vaxt',en:'Send by'}[window.tenantI18n?.language||'az'];
    const effectWords=({ru:{stage_changed:'Этап изменён',no_unique_or_unchanged_linked_deal:'Этап не изменён: нет одной неизменённой связанной сделки',stage_or_access_unavailable:'Этап недоступен'},az:{stage_changed:'Mərhələ dəyişdirildi',no_unique_or_unchanged_linked_deal:'Mərhələ dəyişdirilmədi: uyğun bağlı sövdələşmə yoxdur',stage_or_access_unavailable:'Mərhələ əlçatan deyil'},en:{stage_changed:'Stage changed',no_unique_or_unchanged_linked_deal:'Stage not changed: no single unchanged linked deal',stage_or_access_unavailable:'Stage unavailable'}})[window.tenantI18n?.language||'az'];
    const notAvailable={ru:'Источник пока не поддерживает такую отправку',az:'Mənbə hələ bu göndərişi dəstəkləmir',en:'This source does not currently support this send'}[window.tenantI18n?.language||'az'];
    const liveStatus=row=>({source_send_unverified:notAvailable,repeat_sent:sentOnly,repeat_sent_rule_changed:sentOnly,
      repeat_sent_and_closed:copy.sent,repeat_sent_dialog_already_closed:sentAlreadyClosed,repeat_sent_dialog_changed:copy.changed,
      source_window_closed:copy.expired})[row.reason]||
      (row.state==='active'?copy.pending:(eventKeys.includes(row.reason)?why(row.reason)+' · ':'')+copy.stopped);
    root.innerHTML=`<div class="fu-heading"><div><h3>${t('title')}</h3><p class="sub">${live?.available?esc(copy.notice):t('warning')}</p></div>
    <div class="fu-inline"><button class="outline" type="button" data-fu-refresh>${t('refresh')}</button><button class="primary" type="button" ${isBuilder?'data-fub-new':'data-fu-new'}>${t('create')}</button></div></div>
    <p role="status" class="sub" data-fu-status>${esc(error)}</p>
    <div class="fu-workspace"><div>
      <h4>${t('scenarios')}</h4>${builder&&!isBuilder?`<button type="button" class="outline" data-fub-new>${t('create')} · ${t('steps')}</button>`:''}<ul class="fu-list">${current.scenarios.map(row=>`<li class="fu-card"><div class="fu-heading"><div><b>${esc(row.config.name)}</b>
        <span class="fu-chip">${t(row.config.enabled?'on':'off')}</span></div><div class="fu-inline"><button class="outline" data-fu-edit="${esc(row.id)}">${t('edit')}</button>
        <button class="outline" data-fu-test="${esc(row.id)}">${t('test')}</button></div></div><p>${esc(row.config.schema_version===2 ? row.config.steps.map(s=>s.actions.map(a=>builder?.labels()?.[a.kind]||a.kind).join(', ')).join(' → ') : row.config.condition)}</p></li>`).join('')||`<li class="sub">${t('empty')}</li>`}</ul>
      ${editor()}${runForm()}
      ${live?.available?`<h4>${esc(copy.title)}</h4><ol class="fu-history">${live.results.map(row=>`<li><small>${esc(date(row.check_at))}</small> <b>${esc(sources().find(([key])=>key===row.source)?.[1]||row.source)}</b><p>${esc(liveStatus(row))}</p>${row.send_until?`<small>${esc(sendUntil)}: ${esc(date(row.send_until))}</small>`:''}${(row.effects||[]).filter(k=>effectWords[k]).map(k=>`<p>${esc(effectWords[k])}</p>`).join('')}</li>`).join('')||`<li class="sub">${t('empty')}</li>`}</ol>`:''}
    </div><div>
      <h4>${t('active')}</h4><div class="fu-list">${active.map(row=>`<form class="fu-card" data-fu-run="${esc(row.id)}"><b>${esc(row.name)}</b>
        <p class="sub">${esc(sources().find(([key])=>key===row.context.source)?.[1])} · ${esc(date(row.current_at))}</p>
        <div class="fu-grid"><label>${t('time')}<input name="minutes" type="number" min="0" max="43200" value="60" required></label>
        <label>${t('event')}<select name="event">${options(eventKeys.map(key=>[key,why(key)]),'none')}</select></label></div>
        <div class="fu-inline"><button class="outline" type="submit">${t('advance')}</button><button class="outline" type="button" data-fu-cancel="${esc(row.id)}">${t('cancel')}</button></div></form>`).join('')||`<p class="sub">${t('empty')}</p>`}</div>
      <h4>${t('history')}</h4><ol class="fu-history">${current.history.map(row=>`<li><small>${esc(date(row.simulated_at))}</small> <b>${esc(row.name)}</b>
        <p>${esc(why(row.detail.state))}${row.detail.kind?' · '+esc(kinds().find(([key])=>key===row.detail.kind)?.[1]):''}${row.detail.reason&&why(row.detail.reason)!==why(row.detail.state)?' · '+esc(why(row.detail.reason)):''}
        ${row.detail.actions?.map(a=>`<span> · ${esc(builder?.labels()?.[a.kind]||a.kind)}: ${esc(why(a.reason||a.state))}</span>`).join('')||''}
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
      if(new URLSearchParams(location.search).has('ai_followup')&&!draft)restoreFollowupRoute();
      render();
    }catch(e){
      if(before!==epoch)return;
      error=({'follow_up_builder_live_unavailable':{ru:'Для запуска добавьте готовое сообщение первым действием каждого шага и проверьте лимит сообщений.',az:'Başlatmaq üçün hər addımın ilk əməliyyatı hazır mesaj olmalı və mesaj limiti kifayət etməlidir.',en:'Each live step must start with a fixed message, and the message limit must allow all steps.'},'follow_up_close_requires_last_step':{ru:'Завершение диалога ставьте в последнем шаге.',az:'Dialoqu tamamlamağı son addıma qoyun.',en:'Close the conversation in the last step.'},'invalid_follow_up_action_order':{ru:'Сначала сообщение, затем смена этапа или завершение.',az:'Əvvəl mesaj, sonra mərhələ dəyişikliyi və ya tamamlama.',en:'Put the message before stage change or closure.'},'invalid_automatic_follow_up':{ru:'Для автоотправки оставьте один шаг: готовый текст через 24 часа, лимит 1, по рабочему времени.',az:'Avtomatik göndəriş üçün bir addım saxlayın: 24 saat, hazır mətn, limit 1 və iş qrafiki.',en:'Automatic repeat contact requires one fixed message after 24 hours, a limit of 1, and working hours.'},'automatic_follow_up_already_enabled':{ru:'У этого агента уже включён автоматический повторный контакт.',az:'Bu agent üçün avtomatik təkrar əlaqə artıq aktivdir.',en:'This agent already has an active automatic repeat contact.'},'follow_up_changed':{ru:'Сценарий или симуляция изменились. Обновите список.',az:'Ssenari və ya simulyasiya dəyişib. Siyahını yeniləyin.',en:'The scenario or simulation changed. Refresh the list.'}}[e.message]?.[window.tenantI18n?.language])||t('error');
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
    if(b.hasAttribute('data-fub-new')){openDraft({id:crypto.randomUUID(),version:0,config:builder.fields()});
      const before=epoch;request('agents/options?cached=1').then(v=>{if(before===epoch&&draft?.config.schema_version===2){readDraft();builderOptions=v;render();}}).catch(()=>{});return;}
    if(b.hasAttribute('data-fub-cancel')||b.hasAttribute('data-fu-editor-back')){if(dirty()&&!confirm(({ru:'Оставить несохранённые изменения?',az:'Yadda saxlanılmamış dəyişiklikləri tərk edirsiniz?',en:'Discard unsaved changes?'})[window.tenantI18n?.language||'az']))return;draft=null;baseline='';followupRoute(null);render();root.dispatchEvent(new Event('change',{bubbles:true}));return;}
    if(b.hasAttribute('data-fu-new')){openDraft({id:crypto.randomUUID(),version:0,config:fields()});return;}
    if(row&&b.dataset.fuEdit){if(row.config.schema_version===2&&!builder){error=t('error');render();return;}openDraft(row);return;}
    if(row&&b.dataset.fuTest){readDraft();simulation=structuredClone(row);simulation.runId=crypto.randomUUID();render();root.querySelector('[data-fu-start] select').focus();return;}
    if(b.dataset.fuCancel){
      const run=result.simulations.find(x=>x.id===b.dataset.fuCancel);
      if(run&&confirm(t('confirm'))){readDraft();load({action:'cancel',id:run.id,request_id:crypto.randomUUID(),expected_version:run.version});}
      return;
    }
    if(!draft)return;
    readDraft();
    if(draft.config.schema_version===2){if(builder.modify(b,draft.config,expanded)){render();root.dispatchEvent(new Event('change',{bubbles:true}));}return;}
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
    const field=e.target;
    if(draft?.config.schema_version===2){if(!busy&&/^fub-(kind|unit|delay)-/.test(field.name||'')){
      const name=field.name;readDraft();render();root.querySelector('[name="'+name+'"]')?.focus();}
      return;
    }
    const match=/^kind(\d+)$/.exec(field.name||'');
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
      if(draft.config.steps.some((step,i)=>step.kind==='deal.assign'&&(!(step.parameters?.target==='existing'?i===0:['deal.create','deal.move'].includes(draft.config.steps[i-1]?.kind))||!Number.isSafeInteger(step.parameters?.responsible_id)||step.parameters.responsible_id<1))){error=({ru:'Для первого шага явно выберите существующую сделку. Иначе назначение должно идти после создания или смены этапа. Укажите ID ответственного.',az:'İlk addım üçün mövcud sövdələşməni açıq seçin. Digər hallarda təyinat yaratma və ya mərhələ dəyişikliyindən sonra olmalıdır. Əməkdaş ID-sini göstərin.',en:'Explicitly choose an existing deal for the first step; otherwise assignment must follow creation or stage change. Enter a responsible employee ID.'})[window.tenantI18n?.language||'az'];render();return;}
      load({action:'save',id:draft.id,expected_version:draft.version,config:draft.config},()=>{draft=null;baseline='';followupRoute(null);root.dispatchEvent(new Event('change',{bubbles:true}));});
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
      identity=current;epoch++;busy=false;builderOptions=null;agent=request=result=draft=simulation=null;error='';root.replaceChildren();
    }
  });
  document.getElementById('aiFollowUpsTabLabel').textContent=t('title');
  window.tenantAIFollowUps={dirty,close(){
    epoch++;busy=false;agent=request=result=draft=simulation=null;baseline=error='';root.replaceChildren();
  },open(selected,api){
    readDraft();
    const preserve=agent?.id===selected?.id;
    epoch++;busy=false;agent=selected?.id?selected:null;request=api;error='';
    if(!preserve){builderOptions=null;result=draft=simulation=null;}
    render();
    if(agent?.role==='primary')load();
  }};
})();
