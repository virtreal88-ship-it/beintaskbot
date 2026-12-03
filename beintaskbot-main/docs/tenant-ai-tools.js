(() => {
  const labels = {
    ru:{tab:'Инструменты',task:'Создавать самостоятельную задачу',off:'Запрещено',approval:'После подтверждения',
        hint:'Сотрудник проверяет предложение в диалоге. Подтверждение создаёт задачу в CRM.',
        unavailable:'Разрешения настраиваются у сохранённого основного агента.',save:'Сохранить разрешения',
        saved:'Разрешения сохранены',loading:'Загрузка…',error:'Не удалось загрузить инструменты.',retry:'Обновить',
        conflict:'Разрешения изменились. Обновите список и повторите выбор.',approve:'Создать задачу',cancel:'Отклонить',
        applied:'Задача создана',cancelled:'Предложение отклонено',failed:'Задачу не удалось создать. Обновите диалог и проверьте права.'},
    az:{tab:'Alətlər',task:'Müstəqil tapşırıq yaratmaq',off:'Qadağandır',approval:'Təsdiqdən sonra',
        hint:'Əməkdaş təklifi dialoqda yoxlayır. Təsdiq CRM-də tapşırıq yaradır.',
        unavailable:'İcazələr saxlanmış əsas agent üçün tənzimlənir.',save:'İcazələri saxla',
        saved:'İcazələr saxlanıldı',loading:'Yüklənir…',error:'Alətlər yüklənmədi.',retry:'Yenilə',
        conflict:'İcazələr dəyişib. Siyahını yeniləyib yenidən seçin.',approve:'Tapşırıq yarat',cancel:'Rədd et',
        applied:'Tapşırıq yaradıldı',cancelled:'Təklif rədd edildi',failed:'Tapşırıq yaradılmadı. Dialoqu yeniləyib icazələri yoxlayın.'},
    en:{tab:'Tools',task:'Create a standalone task',off:'Denied',approval:'After approval',
        hint:'Staff review the proposal in the conversation. Approval creates a task in the CRM.',
        unavailable:'Tool permissions are configured on a saved primary agent.',save:'Save permissions',
        saved:'Permissions saved',loading:'Loading…',error:'Could not load the tools.',retry:'Refresh',
        conflict:'Permissions changed. Refresh the list and repeat your selection.',approve:'Create task',cancel:'Dismiss',
        applied:'Task created',cancelled:'Proposal dismissed',failed:'Could not create the task. Refresh the conversation and check your access.'}
  };
  const copy = () => labels[window.tenantI18n?.language || document.documentElement.lang] || labels.en;
  const root = () => document.getElementById('aiTools');
  let agentId, api, model, selection, epoch=0, busy=false, statusKey='';
  const dirty = () => Boolean(model?.available && (model.grants['task.create'] || 'denied') !== selection);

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
    const picker=element('select');
    const label=element('label',c.task);
    picker.add(new Option(c.off,'denied'));
    if(model.catalog.some(tool=>tool.id==='task.create'&&tool.modes.includes('approval'))) {
      picker.add(new Option(c.approval,'approval'));
    }
    picker.value=selection;
    picker.disabled=busy;
    const save=button(c.save,savePermissions);
    save.disabled=busy||!dirty();
    picker.onchange=()=>{
      selection=picker.value;
      save.disabled=!dirty();
      if(statusKey==='saved') {
        statusKey='';
        status.textContent='';
      }
    };
    label.append(picker);
    host.replaceChildren(label,element('p',c.hint),save,status);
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
      selection=result.grants['task.create']||'denied';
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
        {expected_version:model.version,grants:{'task.create':selection}});
      if(run!==epoch)return;
      model=result;
      selection=result.grants['task.create'];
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
      if(operation.tool_id!=='task.create')continue;
      const row=element('div');
      const message=element('p',c.task+' · '+operation.text);
      message.setAttribute('role','status');
      async function decide(decision) {
        yes.disabled=no.disabled=true;
        try{
          const result=await request('tool-operations/'+encodeURIComponent(operation.id),'POST',{decision});
          if(!current()||!container.isConnected)return;
          message.textContent=result.state==='applied'?c.applied:c.cancelled;
          yes.remove();
          no.remove();
        }catch{
          if(!current()||!container.isConnected)return;
          message.textContent=c.failed;
          yes.disabled=no.disabled=false;
        }
      }
      const yes=button(c.approve,()=>decide('approve'));
      const no=button(c.cancel,()=>decide('cancel'));
      row.append(message,yes,no);
      container.append(row);
    }
    if(container.childElementCount)anchor.after(container);
  }
  const followCopy = () => ({
    ru:{title:'Повторный контакт',pick:'Выберите сценарий',empty:'Нет активных сценариев с шагами создания задач.',
        start:'Запустить',refresh:'Обновить',cancel:'Остановить',confirm:'Создать задачу',close:'Закрыть',
        states:{active:'В работе',complete:'Завершён',stopped:'Остановлен',cancelled:'Отменён'},
        error:'Повторный контакт недоступен. Проверьте права, назначение агента и разрешение на создание задач.'},
    az:{title:'Təkrar əlaqə',pick:'Ssenarini seçin',empty:'Tapşırıq yaratma addımı olan aktiv ssenari yoxdur.',
        start:'Başlat',refresh:'Yenilə',cancel:'Dayandır',confirm:'Tapşırıq yarat',close:'Bağla',
        states:{active:'İcradadır',complete:'Tamamlanıb',stopped:'Dayanıb',cancelled:'Ləğv edilib'},
        error:'Təkrar əlaqə əlçatan deyil. Agent təyinatını və tapşırıq yaratma icazəsini yoxlayın.'},
    en:{title:'Follow-ups',pick:'Select a scenario',empty:'There are no enabled task-only scenarios.',
        start:'Start',refresh:'Refresh',cancel:'Cancel sequence',confirm:'Create task',close:'Close',
        states:{active:'Active',complete:'Completed',stopped:'Stopped',cancelled:'Cancelled'},
        error:'Follow-ups are unavailable. Check the agent assignment and task creation permission.'}
  })[window.tenantI18n?.language || document.documentElement.lang] || {
    title:'Follow-ups',pick:'Select a scenario',empty:'There are no enabled task-only scenarios.',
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
    const identity={provider:'connect',channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:Number(route.lead_id)};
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
          if(sequence.operation_state==='pending') {
            const approve=button(c.confirm,async()=>{
              if(inFlight||!current()||!box.isConnected)return;
              approve.disabled=true;
              try{
                await request('tool-operations/'+encodeURIComponent(sequence.operation_id),'POST',{decision:'approve'});
                await submit('list');
              }catch{
                if(current()&&box.isConnected)status.textContent=c.error;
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
  window.tenantAITools={open,close,dirty,showOperations,showFollowUps,followLabel:()=>followCopy().title};
})();
