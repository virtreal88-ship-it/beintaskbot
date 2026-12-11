(() => {
  const language=()=>({ru:0,az:1,en:2})[window.tenantI18n?.language]??0;
  const w=(ru,az,en)=>[ru,az,en][language()];
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  const labels=()=>({
    fixed_message:w('Отправить сообщение','Mesaj göndər','Send message'),
    'deal.move':w('Изменить этап сделки','Sövdələşmənin mərhələsini dəyiş','Change deal stage'),
    'dialog.close':w('Завершить диалог','Dialoqu tamamla','Close conversation'),
  });
  const conditions=()=>({
    unanswered:w('Клиент не ответил','Müştəri cavab verməyib','Customer has not replied'),
    unanswered_and_deal_unchanged:w('Клиент не ответил и этап сделки не изменился','Müştəri cavab verməyib və mərhələ dəyişməyib','No reply and deal stage unchanged')
  });
  const days=()=>[
    w('Понедельник','Bazar ertəsi','Monday'),w('Вторник','Çərşənbə axşamı','Tuesday'),
    w('Среда','Çərşənbə','Wednesday'),w('Четверг','Cümə axşamı','Thursday'),
    w('Пятница','Cümə','Friday'),w('Суббота','Şənbə','Saturday'),w('Воскресенье','Bazar','Sunday')
  ];
  const units=(value)=>({
    minutes:w(value===1?'минута':'мин.','dəq.','min'),
    hours:w('ч.','saat',value===1?'hour':'hours'),
    days:w(value===1?'день':(value>1&&value<5?'дня':'дней'),'gün',value===1?'day':'days')
  });
  const option=(list,selected)=>Object.entries(list).map(([k,v])=>`<option value="${esc(k)}" ${k===selected?'selected':''}>${esc(v)}</option>`).join('');
  const blankAction=(kind='fixed_message')=>kind==='dialog.close'?{kind}:kind==='deal.move'?{kind,content:'',parameters:{stage_id:''}}:{kind,content:''};
  const blankStep=()=>({delay:24,unit:'hours',condition:'unanswered',actions:[blankAction()]});
  const workDefaults=()=>({timezone:'Asia/Baku',days:Array.from({length:7},(_,i)=>({enabled:i<5,start:'09:00',end:'19:00'}))});
  const fields=()=>({schema_version:2,enabled:false,name:'',message_limit:1,work_hours:null,steps:[blankStep()]});
  const sw=(name,on,title)=>`<label class="fub-switch"><input type="checkbox" name="${esc(name)}" ${on?'checked':''} aria-label="${esc(title)}"><span></span></label>`;
  function stageOptions(options, value){
    const names=Object.fromEntries((options?.pipelines||[]).map(x=>[String(x.pipeline_id),x.name]));
    const available=(options?.stages||[]).filter(x=>x.stage_id!=null);
    const placeholder=w('Выберите этап','Mərhələni seçin','Select a stage');
    const missing=value&&!available.some(x=>String(x.stage_id)===value)?{[value]:w('Сохранённый этап (не в списке)','Saxlanılmış mərhələ siyahıda yoxdur','Saved stage unavailable')}: {};
    return option({'':placeholder,...missing,...Object.fromEntries(available.map(x=>[String(x.stage_id),[names[x.pipeline_id],x.name].filter(Boolean).join(' / ')]))},value);
  }
  function render(c,expanded,options,canActivate){
    const names=labels(),captions=conditions(),work=c.work_hours||workDefaults();
    const open=(key,fallback=false)=>expanded.has(key)?(expanded.get(key)?'open':''):(fallback?'open':'');
    return `<form data-fu-editor data-fub class="fub-form">
      <label class="fub-name">${w('Название сценария','Ssenarinin adı','Scenario name')}<input name="name" maxlength="120" required value="${esc(c.name)}"></label>
      <div class="fub-intro"><h4>${w('Шаги','Addımlar','Steps')}</h4><p>${w('Добавьте действия для этого повторного контакта','Təkrar əlaqə üçün əməliyyatlar əlavə edin','Add actions for this follow-up')}</p></div>
      ${c.steps.map((step,i)=>`<details class="fub-panel fub-step" data-fub-key="step-${i}" ${open('step-'+i,i===0)}>
        <summary><b>${w('Шаг','Addım','Step')} ${i+1} · ${esc(step.delay)} ${esc(units(step.delay)[step.unit])}</b><span>${esc(step.actions.map(a=>names[a.kind]||a.kind).join(', '))}</span></summary>
        <div class="fub-body"><label>${w('Время ожидания после предыдущего сообщения','Öncəki mesajdan sonra gözləmə müddəti','Wait after previous message')}</label>
        <div class="fub-duration"><input type="number" min="1" max="43200" required name="fub-delay-${i}" value="${esc(step.delay)}" aria-label="${w('Задержка','Fasilə','Delay')}"><select name="fub-unit-${i}" aria-label="${w('Единица времени','Zaman vahidi','Time unit')}">${option(units(2),step.unit)}</select></div>
        <details class="fub-panel fub-nested" data-fub-key="condition-${i}" ${open('condition-'+i)}><summary>${w('Когда выполнять этот шаг','Bu addımı nə vaxt icra etməli','When to run this step')}</summary><div class="fub-body"><select name="fub-cond-${i}" aria-label="${w('Условие','Şərt','Condition')}">${option(captions,step.condition)}</select></div></details>
        <h5>${w('Действия','Əməliyyatlar','Actions')}</h5>
        ${step.actions.map((a,j)=>`<div class="fub-action"><div class="fub-action-head"><select name="fub-kind-${i}-${j}" aria-label="${w('Действие','Əməliyyat','Action')}">${option(names,a.kind)}</select><button type="button" class="fub-icon" data-fub-delete-action="${i}:${j}" ${step.actions.length===1?'disabled':''} aria-label="${w('Удалить действие','Əməliyyatı sil','Remove action')}">×</button></div>
        ${a.kind==='fixed_message'?`<textarea rows="2" name="fub-content-${i}-${j}" maxlength="1000" required aria-label="${w('Текст сообщения','Mesaj mətni','Message text')}">${esc(a.content)}</textarea>`:a.kind==='deal.move'?`<select name="fub-stage-${i}-${j}" required aria-label="${w('Этап сделки','Sövdələşmə mərhələsi','Deal stage')}">${stageOptions(options,a.parameters?.stage_id||'')}</select>`:`<p>${w('Если в шаге есть сообщение, закрыть только после подтверждения отправки.','Addımda mesaj varsa, yalnız göndəriş təsdiqləndikdən sonra bağla.','If the step has a message, close only after confirmed send.')}</p>`}</div>`).join('')}
        <div class="fub-links"><button type="button" data-fub-add-action="${i}" ${step.actions.length>=8?'disabled':''}>+ ${w('Добавить действие','Əməliyyat əlavə et','Add action')}</button>${c.steps.length>1?`<button type="button" data-fub-delete-step="${i}">${w('Удалить шаг','Addımı sil','Delete step')}</button>`:''}</div>
        </div></details>`).join('')}
      <button type="button" class="fub-blue fub-add-step" data-fub-add-step ${c.steps.length>=10?'disabled':''}>+ ${w('Добавить следующий шаг','Növbəti addımı əlavə et','Add next step')}</button>
      <details class="fub-panel" data-fub-key="work" ${open('work')}><summary><b>${w('Рабочие часы','İş saatları','Working hours')}</b><span>${w('Укажите, в какие дни и часы выполнять шаги','Addımlar üçün günləri və saatları göstərin','Choose when steps can run')}</span></summary>
        <div class="fub-body"><div class="fub-row"><label>${w('Ограничить рабочими часами','İş saatları ilə məhdudlaşdır','Use working hours')}</label>${sw('fub-work',!!c.work_hours,w('Рабочие часы','İş saatları','Working hours'))}</div>
        <label>${w('Часовой пояс','Saat qurşağı','Time zone')}<input name="fub-zone" value="${esc(work.timezone)}" maxlength="80"></label>
        ${work.days.map((d,i)=>`<div class="fub-day"><b>${esc(days()[i])}</b><input type="time" name="fub-start-${i}" value="${esc(d.start)}" aria-label="${esc(days()[i])} ${w('с','başlanğıc','start')}"><input type="time" name="fub-end-${i}" value="${esc(d.end)}" aria-label="${esc(days()[i])} ${w('до','son','end')}">${sw('fub-day-'+i,d.enabled,days()[i])}</div>`).join('')}</div></details>
      <details class="fub-panel" data-fub-key="advanced" ${open('advanced')}><summary><b>${w('Дополнительные настройки','Əlavə parametrlər','Advanced settings')}</b><span>${w('Ограничения по сообщениям и источникам','Mesaj və mənbə məhdudiyyətləri','Message and source limits')}</span></summary><div class="fub-body">
        <div class="fub-row"><label>${w('Активен','Aktivdir','Enabled')}</label>${canActivate?sw('enabled',c.enabled,w('Активен','Aktivdir','Enabled')):`<small>${w('Черновик: доступна симуляция','Qaralama: simulyasiya mümkündür','Draft: simulation available')}</small>`}</div>
        <label>${w('Лимит сообщений','Mesaj limiti','Message limit')}<input name="message_limit" type="number" min="1" max="10" required value="${esc(c.message_limit)}"></label>
        <p class="fub-note">${w('Настройки применяются ко всем источникам агента. Если источник не разрешает отправку, сообщение и действия, которые от него зависят, пропускаются. Причина будет в истории.','Parametrlər agentin bütün mənbələrinə tətbiq edilir. Mənbə göndərişə icazə verməsə, mesaj və ondan asılı əməliyyatlar ötürülür. Səbəb tarixçədə göstərilir.','Settings apply to the agent’s sources. If a source does not allow sending, the message and dependent actions are skipped. The reason appears in history.')}</p>
      </div></details>
      <div class="fub-footer"><button type="submit" class="fub-blue">${w('Сохранить','Saxla','Save')}</button><button type="button" data-fub-cancel>${w('Отмена','Ləğv et','Cancel')}</button></div>
    </form>`;
  }
  function read(form,current,expanded){
    const d=new FormData(form), get=name=>d.get(name), c=structuredClone(current);
    for(const item of form.querySelectorAll('details[data-fub-key]'))expanded.set(item.dataset.fubKey,item.open);
    c.name=get('name')||'';
    if(form.elements.enabled)c.enabled=d.has('enabled');
    c.message_limit=Number(get('message_limit'));
    c.work_hours=d.has('fub-work')?{timezone:get('fub-zone'),days:days().map((_,i)=>({
      enabled:d.has('fub-day-'+i),start:get('fub-start-'+i),end:get('fub-end-'+i)
    }))}:null;
    c.steps=c.steps.map((step,i)=>({delay:Number(get('fub-delay-'+i)),unit:get('fub-unit-'+i),
      condition:get('fub-cond-'+i),actions:step.actions.map((old,j)=>{
        const key=i+'-'+j,kind=get('fub-kind-'+key), action=blankAction(kind);
        if(kind==='fixed_message')action.content=get('fub-content-'+key)??old.content??'';
        if(kind==='deal.move')action.parameters.stage_id=get('fub-stage-'+key)??old.parameters?.stage_id??'';
        return action;
      })}));
    return c;
  }
  function modify(button,config,expanded){
    const d=button.dataset, s=config.steps;
    if(button.hasAttribute('data-fub-add-step')&&s.length<10){
      expanded.set('step-'+s.length,true);
      if(config.message_limit===s.length)config.message_limit=Math.min(10,config.message_limit+1);
      s.push(blankStep());
    } else if(d.fubAddAction!==undefined && s[+d.fubAddAction]?.actions.length<8){
      const a=s[+d.fubAddAction].actions, kind=!a.some(x=>x.kind==='deal.move')?'deal.move':'dialog.close';
      const close=a.findIndex(x=>x.kind==='dialog.close');
      if(close>=0&&kind!=='dialog.close')a.splice(close,0,blankAction(kind)); else a.push(blankAction(kind));
    } else if(d.fubDeleteAction!==undefined){
      const [i,j]=d.fubDeleteAction.split(':').map(Number);
      if(s[i]?.actions.length>1)s[i].actions.splice(j,1);
    } else if(d.fubDeleteStep!==undefined&&s.length>1)s.splice(+d.fubDeleteStep,1);
    else return false;
    return true;
  }
  window.tenantFollowUpBuilder={fields,render,read,modify,labels};
})();
