(() => {
  const labels = {
    ru:{tab:'Инструменты',task:'Создавать самостоятельную задачу',off:'Запрещено',approval:'После подтверждения',
        hint:'Разрешения действуют в рамках прав сотрудника и доступа к источнику.',
        unavailable:'Разрешения настраиваются у сохранённого основного агента.',save:'Сохранить разрешения',
        saved:'Разрешения сохранены',loading:'Загрузка…',error:'Не удалось загрузить инструменты.',retry:'Обновить',
        conflict:'Разрешения изменились. Обновите список и повторите выбор.',approve:'Создать задачу',cancel:'Отклонить',
        duplicate:'Такая открытая задача уже существует. Новая задача не создана.',applied:'Задача создана',cancelled:'Предложение отклонено',failed:'Задачу не удалось создать. Обновите диалог и проверьте права.'},
    az:{tab:'Alətlər',task:'Müstəqil tapşırıq yaratmaq',off:'Qadağandır',approval:'Təsdiqdən sonra',
        hint:'İcazələr əməkdaşın hüquqları və mənbəyə girişlə məhdudlaşır.',
        unavailable:'İcazələr saxlanmış əsas agent üçün tənzimlənir.',save:'İcazələri saxla',
        saved:'İcazələr saxlanıldı',loading:'Yüklənir…',error:'Alətlər yüklənmədi.',retry:'Yenilə',
        conflict:'İcazələr dəyişib. Siyahını yeniləyib yenidən seçin.',approve:'Tapşırıq yarat',cancel:'Rədd et',
        duplicate:'Belə açıq tapşırıq artıq mövcuddur. Yeni tapşırıq yaradılmadı.',applied:'Tapşırıq yaradıldı',cancelled:'Təklif rədd edildi',failed:'Tapşırıq yaradılmadı. Dialoqu yeniləyib icazələri yoxlayın.'},
    en:{tab:'Tools',task:'Create a standalone task',off:'Denied',approval:'After approval',
        hint:'Tool grants work within staff permissions and access to the dialogue source.',
        unavailable:'Tool permissions are configured on a saved primary agent.',save:'Save permissions',
        saved:'Permissions saved',loading:'Loading…',error:'Could not load the tools.',retry:'Refresh',
        conflict:'Permissions changed. Refresh the list and repeat your selection.',approve:'Create task',cancel:'Dismiss',
        duplicate:'A matching open task already exists. No new task was created.',applied:'Task created',cancelled:'Proposal dismissed',failed:'Could not create the task. Refresh the conversation and check your access.'}
  };
  const copy = () => labels[window.tenantI18n?.language || document.documentElement.lang] || labels.en;
  const toolNames={
    ru:{'task.create':'Создать самостоятельную задачу','contact.create':'Создать контакт','company.create':'Создать компанию','deal.create':'Создать сделку','case.create':'Создать обращение','case.assign':'Назначить обращение','deal.move':'Сменить этап сделки','dialog.comment':'Добавить внутренний комментарий','task.assign':'Назначить задачу','task.set_status':'Изменить статус задачи',automatic:'Автоматически',journal:'Журнал действий',pending:'Ожидает выполнения',done:'Выполнено',stopped:'Отменено',execute:'Подтвердить действие'},
    az:{'task.create':'Müstəqil tapşırıq yarat','contact.create':'Kontakt yarat','company.create':'Şirkət yarat','deal.create':'Sövdələşmə yarat','case.create':'Müraciət yarat','case.assign':'Müraciəti təyin et','deal.move':'Sövdələşmənin mərhələsini dəyiş','dialog.comment':'Daxili şərh əlavə et','task.assign':'Tapşırığı təyin et','task.set_status':'Tapşırığın statusunu dəyiş',automatic:'Avtomatik',journal:'Əməliyyat jurnalı',pending:'İcranı gözləyir',done:'Tamamlandı',stopped:'Ləğv edildi',execute:'Əməliyyatı təsdiqlə'},
    en:{'task.create':'Create standalone task','contact.create':'Create contact','company.create':'Create company','deal.create':'Create deal','case.create':'Create case','case.assign':'Assign case','deal.move':'Change deal stage','dialog.comment':'Add internal comment','task.assign':'Assign task','task.set_status':'Change task status',automatic:'Automatic',journal:'Action journal',pending:'Awaiting execution',done:'Completed',stopped:'Cancelled',execute:'Approve action'}
  };
  const names=()=>toolNames[window.tenantI18n?.language || document.documentElement.lang]||toolNames.en;
  const toolLabel=id=>names()[id]||id;
  const root = () => document.getElementById('aiTools');
  let agentId, api, model, selection, epoch=0, busy=false, statusKey='';
  const dirty = () => Boolean(model?.available && model.catalog.some(tool=>mode(model.grants,tool.id)!==mode(selection,tool.id)));
  const mode = (grants,id) => grants?.[id] || 'denied';

  function element(tag,text) {
    const node=document.createElement(tag);
    if(text)node.textContent=text;
    return node;
  }
  function button(text, action) {
    const node=element('button',text);
    node.type='button';
    node.className='outline';
    node.onclick=action;
    return node;
  }
  function render() {
    const host=root();
    if(!host)return;
    const c=copy(), title=document.getElementById('aiToolsTabLabel');
    if(title)title.textContent=c.tab;
    if(!agentId||model?.available===false) {
      host.replaceChildren(element('p',c.unavailable));
      return;
    }
    const status=element('p',c[statusKey]);
    status.setAttribute('role','status');
    if(!model) {
      host.replaceChildren(status);
      if(!busy)host.append(button(c.retry,refresh));
      return;
    }
    const save=button(c.save,savePermissions);
    save.disabled=busy||!dirty();
    const controls=model.catalog.map(tool=>{
      const picker=element('select'),label=element('label',toolLabel(tool.id));
      const modes={denied:c.off,approval:c.approval,automatic:names().automatic};
      for(const value of tool.modes)picker.add(new Option(modes[value],value));
      picker.value=mode(selection,tool.id);
      picker.disabled=busy;
      picker.onchange=()=>{
        selection[tool.id]=picker.value;
        save.disabled=!dirty();
        if(statusKey==='saved'){
          statusKey='';
          status.textContent='';
        }
      };
      label.className='ai-tool-mode';
      label.append(picker);
      return label;
    });
    host.replaceChildren(...controls,element('p',c.hint),save,status);
    if(model.operations?.length) {
      const journal=element('details');
      journal.append(element('summary',names().journal));
      const list=element('ul');
      for(const row of model.operations) {
        const state={pending:names().pending,applied:names().done,cancelled:names().stopped}[row.state];
        list.append(element('li',[toolLabel(row.tool_id),state,
          new Date(row.resolved_at||row.created_at).toLocaleString()].join(' · ')));
      }
      journal.append(list);
      host.append(journal);
    }
    if(statusKey==='conflict')host.append(button(c.retry,refresh));
  }
  async function refresh() {
    const run=++epoch,selected=agentId;
    busy=true;
    statusKey='loading';
    render();
    try{
      const result=await api('agents/'+encodeURIComponent(selected)+'/tools');
      if(run!==epoch)return;
      model=result;
      selection={...result.grants};
      statusKey='';
    }catch{
      if(run===epoch)statusKey='error';
    }finally{
      if(run===epoch){busy=false;render();}
    }
  }
  async function savePermissions() {
    if(busy||!dirty())return;
    const run=epoch,selected=agentId;
    busy=true;
    render();
    try{
      const result=await api('agents/'+encodeURIComponent(selected)+'/tools','PATCH',
        {expected_version:model.version,grants:selection});
      if(run!==epoch)return;
      model=result;
      selection={...result.grants};
      statusKey='saved';
    }catch(error){
      if(run===epoch)statusKey=error.status===409?'conflict':'error';
    }finally{
      if(run===epoch){
        busy=false;
        render();
        root()?.dispatchEvent(new Event('change',{bubbles:true}));
      }
    }
  }
  function open(agent,request) {
    const next=agent?.role!=='expert'&&agent?.id||null;
    if(next===agentId && model){render();return;}
    close();
    agentId=next;
    api=request;
    if(next)void refresh();
    else render();
  }
  function close() {
    epoch++;
    agentId=null;
    model=null;
    selection=null;
    busy=false;
    statusKey='';
  }
  function showOperations(anchor, operations, request, current) {
    if(!anchor||!Array.isArray(operations)||!operations.length)return;
    const container=element('div');
    container.id='operatorAIToolOperations';
    anchor.parentElement?.querySelector('#operatorAIToolOperations')?.remove();
    const c=copy();
    for(const operation of operations) {
      if(!names()[operation.tool_id])continue;
      const row=element('div');
      const message=element('p',toolLabel(operation.tool_id)+' · '+operation.text);
      message.setAttribute('role','status');
      async function decide(decision) {
        yes.disabled=no.disabled=true;
        try{
          const result=await request('tool-operations/'+encodeURIComponent(operation.id),'POST',{decision});
          if(!current()||!container.isConnected)return;
          message.textContent=result.state==='applied'?names().done:names().stopped;
          yes.remove();
          no.remove();
        }catch(error){
          if(!current()||!container.isConnected)return;
          const duplicate=error?.message==='ai_tool_existing_task'||error?.errorCode==='ai_tool_existing_task'||error?.code==='ai_tool_existing_task';
          message.textContent=duplicate?c.duplicate:c.failed;
          yes.disabled=duplicate;
          no.disabled=false;
        }
      }
      const yes=button(operation.tool_id==='task.create'?c.approve:names().execute,()=>decide('approve'));
      const no=button(c.cancel,()=>decide('cancel'));
      row.append(message,yes,no);
      container.append(row);
    }
    if(container.childElementCount)anchor.after(container);
  }
  async function dialogRequest(member,path,method,data,signal) {
    const response=await fetch('/api/platform/ai/'+path,{method,signal,credentials:'same-origin',
      cache:'no-store',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...data,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})});
    const payload=await response.json();
    if(!response.ok||!payload.success)throw Object.assign(Error(payload.error||copy().failed),{status:response.status});
    return payload.result;
  }
  const followCopy = () => ({
    ru:{title:'Повторный контакт',pick:'Выберите сценарий',empty:'Нет активных сценариев с доступными CRM-действиями.',
        start:'Запустить',refresh:'Обновить',cancel:'Остановить',confirm:'Создать задачу',close:'Закрыть',
        states:{active:'В работе',complete:'Завершён',stopped:'Остановлен',cancelled:'Отменён'},
        error:'Повторный контакт недоступен. Проверьте права, назначение агента и разрешение на создание задач.'},
    az:{title:'Təkrar əlaqə',pick:'Ssenarini seçin',empty:'Əlçatan CRM əməliyyatları olan aktiv ssenari yoxdur.',
        start:'Başlat',refresh:'Yenilə',cancel:'Dayandır',confirm:'Tapşırıq yarat',close:'Bağla',
        states:{active:'İcradadır',complete:'Tamamlanıb',stopped:'Dayanıb',cancelled:'Ləğv edilib'},
        error:'Təkrar əlaqə əlçatan deyil. Agent təyinatını və tapşırıq yaratma icazəsini yoxlayın.'},
    en:{title:'Follow-ups',pick:'Select a scenario',empty:'There are no enabled scenarios with permitted CRM actions.',
        start:'Start',refresh:'Refresh',cancel:'Cancel sequence',confirm:'Create task',close:'Close',
        states:{active:'Active',complete:'Completed',stopped:'Stopped',cancelled:'Cancelled'},
        error:'Follow-ups are unavailable. Check the agent assignment and task creation permission.'}
  })[window.tenantI18n?.language || document.documentElement.lang] || {
    title:'Follow-ups',pick:'Select a scenario',empty:'There are no enabled scenarios with permitted CRM actions.',
    start:'Start',refresh:'Refresh',cancel:'Cancel sequence',confirm:'Create task',close:'Close',
    states:{active:'Active',complete:'Completed',stopped:'Stopped',cancelled:'Cancelled'},error:'Follow-ups are unavailable.'
  };
  function showFollowUps(anchor,route,request,current) {
    if(!anchor?.isConnected||!current())return;
    const c=followCopy(),existing=document.getElementById('operatorLiveFollowUps');
    existing?.remove();
    const box=element('section'),body=element('div'),status=element('p');
    box.id='operatorLiveFollowUps';
    box.className='operator-ai-context';
    status.setAttribute('role','status');
    const close=button(c.close,()=>box.remove());
    box.append(element('strong',c.title),close,status,body);
    anchor.after(box);
    close.focus();
    const identity={provider:route.provider,channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:Number(route.lead_id)};
    let inFlight=false;
    async function submit(action, extra={}) {
      if(inFlight||!current()||!box.isConnected)return;
      inFlight=true;
      const controls=[...body.querySelectorAll('button,select')].filter(node=>!node.disabled);
      controls.forEach(node=>node.disabled=true);
      status.textContent=copy().loading;
      try{
        const value=await request('dialogs/follow-ups','POST',{...identity,action,...extra});
        if(!current()||!box.isConnected)return;
        status.textContent='';
        renderLive(value);
      }catch{
        if(current()&&box.isConnected)status.textContent=c.error;
      }finally{
        inFlight=false;
        controls.forEach(node=>node.disabled=false);
      }
    }
    function renderLive(value) {
      body.replaceChildren();
      const refresh=button(c.refresh,()=>submit('list'));
      body.append(refresh);
      const picker=element('select');
      picker.setAttribute('aria-label',c.pick);
      picker.add(new Option(c.pick,''));
      for(const scenario of value.scenarios)picker.add(new Option(scenario.name,scenario.id));
      if(value.scenarios.length) {
        const description=element('p'),start=button(c.start,()=>{
          const row=value.scenarios.find(item=>item.id===picker.value);
          if(row)void submit('start',{scenario_id:row.id,scenario_version:row.version});
        });
        start.disabled=true;
        picker.onchange=()=>{
          const row=value.scenarios.find(item=>item.id===picker.value);
          description.textContent=row?.condition||'';
          start.disabled=!row;
        };
        body.append(picker,description,start);
      }else body.append(element('p',c.empty));
      for(const sequence of value.sequences) {
        const line=element('div');
        line.append(element('p',sequence.name+' · '+(c.states[sequence.state]||sequence.state)));
        if(sequence.state==='active') {
          line.append(button(c.cancel,()=>submit('cancel',{sequence_id:sequence.id})));
          if(sequence.operation_state==='pending'&&sequence.operation_mode!=='automatic') {
            const approve=button(sequence.tool_id==='task.create'?c.confirm:names().execute,async()=>{
              if(inFlight||!current()||!box.isConnected)return;
              approve.disabled=true;
              try{
                await request('tool-operations/'+encodeURIComponent(sequence.operation_id),'POST',{decision:'approve'});
                await submit('list');
              }catch(error){
                if(current()&&box.isConnected){
                  const duplicate=error?.message==='ai_tool_existing_task'||error?.errorCode==='ai_tool_existing_task'||error?.code==='ai_tool_existing_task';
                  status.textContent=duplicate?copy().duplicate:c.error;
                  if(duplicate)approve.remove();
                }
              }finally{approve.disabled=false;}
            });
            line.append(element('p',sequence.task_text),approve);
          }
        }
        body.append(line);
      }
    }
    body.append(button(c.refresh,()=>submit('list')));
    void submit('list');
  }
  document.addEventListener('tenant-language',() => {
    if(agentId)render();
    const title=document.getElementById('aiToolsTabLabel');
    if(title)title.textContent=copy().tab;
  });
  if(document.getElementById('aiToolsTabLabel'))document.getElementById('aiToolsTabLabel').textContent=copy().tab;
  window.tenantAITools={open,close,dirty,showOperations,showFollowUps,dialogRequest,toolLabel,followLabel:()=>followCopy().title};
})();
