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
    ru:{'task.create':'Создать самостоятельную задачу','contact.create':'Создать контакт','company.create':'Создать компанию','deal.create':'Создать сделку','case.create':'Создать обращение','case.assign':'Назначить обращение','deal.assign':'Назначить сделку','deal.move':'Сменить этап сделки','dialog.comment':'Добавить внутренний комментарий','task.assign':'Назначить задачу','task.set_status':'Изменить статус задачи',automatic:'Автоматически',journal:'Журнал действий',pending:'Ожидает выполнения',done:'Выполнено',stopped:'Отменено',execute:'Подтвердить действие'},
    az:{'task.create':'Müstəqil tapşırıq yarat','contact.create':'Kontakt yarat','company.create':'Şirkət yarat','deal.create':'Sövdələşmə yarat','case.create':'Müraciət yarat','case.assign':'Müraciəti təyin et','deal.assign':'Sövdələşməyə məsul təyin et','deal.move':'Sövdələşmənin mərhələsini dəyiş','dialog.comment':'Daxili şərh əlavə et','task.assign':'Tapşırığı təyin et','task.set_status':'Tapşırığın statusunu dəyiş',automatic:'Avtomatik',journal:'Əməliyyat jurnalı',pending:'İcranı gözləyir',done:'Tamamlandı',stopped:'Ləğv edildi',execute:'Əməliyyatı təsdiqlə'},
    en:{'task.create':'Create standalone task','contact.create':'Create contact','company.create':'Create company','deal.create':'Create deal','case.create':'Create case','case.assign':'Assign case','deal.assign':'Assign deal','deal.move':'Change deal stage','dialog.comment':'Add internal comment','task.assign':'Assign task','task.set_status':'Change task status',automatic:'Automatic',journal:'Action journal',pending:'Awaiting execution',done:'Completed',stopped:'Cancelled',execute:'Approve action'}
  };
  const phoneCopy=()=>({
    ru:{name:'Записать номер со слов клиента',hint:'Будет добавлена внутренняя заметка. Номер не подтверждён и не устанавливает связь с контактом или WhatsApp.',approve:'Добавить внутреннюю заметку',saved:'Добавлена заметка с неподтверждённым номером',failed:'Запись номера не подтверждена. Обновите диалог и проверьте источник и права.'},
    az:{name:'Müştərinin yazdığı nömrəni qeyd et',hint:'Daxili qeyd əlavə ediləcək. Nömrə təsdiqlənməyib və kontakt və ya WhatsApp ilə əlaqə yaratmır.',approve:'Daxili qeyd əlavə et',saved:'Təsdiqlənməmiş nömrə ilə qeyd əlavə edildi',failed:'Nömrənin qeydi təsdiqlənmədi. Dialoqu yeniləyin, mənbəni və icazələri yoxlayın.'},
    en:{name:'Record a customer-stated number',hint:'An internal note will be added. The number is unverified and does not establish a contact or WhatsApp link.',approve:'Add internal note',saved:'Added a note with an unverified number',failed:'Recording the number was not confirmed. Refresh the dialogue and check the source and access.'}
  })[window.tenantI18n?.language||document.documentElement.lang]||{name:'Record a customer-stated number',hint:'Internal note only. Unverified number; no identity or WhatsApp link.',approve:'Add internal note',saved:'Added a note with an unverified number',failed:'Recording the number was not confirmed.'};
  const intakeCopy=()=>({
    ru:{title:'Первичная обработка',sales:'Продажи',support:'Поддержка',general:'Общие вопросы',existing_case:'Найдено связанное обращение',case_review_required:'Сначала проверьте связанные обращения',case_unverified:'Связь с обращением не подтверждена',callback_phone_required:'Для звонка нужен номер клиента',sales_manager_unavailable:'Не удалось назначить менеджера. Запрос сохранён.',missing_details:'Уточните запрос клиента',permission_required:'Проверьте права на действие',transfer:'Передать диалог',unknown:'Передача не подтверждена. Обновите диалог и проверьте ответственного.',open:'Открыть обращение'},
    az:{title:'İlkin emal',sales:'Satış',support:'Dəstək',general:'Ümumi suallar',existing_case:'Əlaqəli müraciət tapıldı',case_review_required:'Əvvəlcə əlaqəli müraciətləri yoxlayın',case_unverified:'Müraciətlə əlaqə təsdiqlənmədi',callback_phone_required:'Zəng üçün müştərinin nömrəsi lazımdır',sales_manager_unavailable:'Menecer təyin edilmədi. Sorğu saxlanıldı.',missing_details:'Müştərinin istəyini dəqiqləşdirin',permission_required:'Əməliyyat icazələrini yoxlayın',transfer:'Dialoqu ötür',unknown:'Ötürmə təsdiqlənmədi. Dialoqu yeniləyin və məsul əməkdaşı yoxlayın.',open:'Müraciəti aç'},
    en:{title:'Customer intake',sales:'Sales',support:'Support',general:'General questions',existing_case:'Related case found',case_review_required:'Review the related cases first',case_unverified:'The case match could not be verified',callback_phone_required:'A callback number is required',sales_manager_unavailable:'No manager could be assigned. The request was kept.',missing_details:'Clarify what the customer needs',permission_required:'Check action permissions',transfer:'Transfer dialogue',unknown:'Transfer was not confirmed. Refresh the dialogue and check the assignee.',open:'Open case'}
  })[window.tenantI18n?.language||'en'];
  const names=()=>({...toolNames[window.tenantI18n?.language || document.documentElement.lang]||toolNames.en,
    'intake.classify':intakeCopy().title,'dialog.transfer':intakeCopy().transfer,
    'customer.save_phone':phoneCopy().name,
    'crm.documents':({ru:'Читать связанные CRM-документы',az:'Əlaqəli CRM sənədlərini oxu',en:'Read related CRM documents'})[window.tenantI18n?.language||document.documentElement.lang]||'Read related CRM documents'});
  const toolLabel=id=>names()[id]||id;
  const root = () => document.getElementById('aiTools');
  const dialogViews=new WeakMap();
  const contextChanged=()=>({ru:'Клиент ответил. Ожидающее действие больше нельзя подтвердить.',az:'Müştəri cavab verdi. Gözləyən əməliyyatı artıq təsdiqləmək olmaz.',en:'The customer replied. The pending action can no longer be approved.'})[window.tenantI18n?.language||document.documentElement.lang]||'The customer replied. Refresh the pending action.';
  const errorCode=error=>error?.errorCode||error?.code||error?.message;
  const duplicateCodes=new Set(['ai_tool_existing_task','ai_tool_existing_deal','ai_tool_existing_case']);
  const duplicateText=code=>code==='ai_tool_existing_task'?copy().duplicate:({ru:'Такая открытая запись уже существует. Новая запись не создана.',az:'Belə açıq qeyd artıq mövcuddur. Yeni qeyd yaradılmadı.',en:'A matching open record already exists. No new record was created.'})[window.tenantI18n?.language||document.documentElement.lang]||copy().duplicate;
  const staleError=error=>['ai_tool_context_changed','ai_follow_up_changed','ai_tool_operation_expired','ai_tool_read_approval_changed'].includes(errorCode(error));
  const terminalError=error=>staleError(error)||[403,404].includes(error?.status);
  const unavailableAction=()=>({ru:'Действие недоступно или устарело. Обновите диалог и проверьте права.',az:'Əməliyyat əlçatan deyil və ya köhnəlib. Dialoqu yeniləyin və icazələri yoxlayın.',en:'The action is unavailable or outdated. Refresh the dialogue and check your access.'})[window.tenantI18n?.language||document.documentElement.lang]||copy().failed;
  const readApprovalNotice=()=>({ru:'Чтение подтверждено. Повторно запросите черновик AI: доступ к документам будет проверен заново. Содержимое документов здесь не показывается.',az:'Oxuma təsdiqləndi. AI qaralamasını yenidən sorğulayın: sənədlərə giriş yenidən yoxlanacaq. Sənədlərin məzmunu burada göstərilmir.',en:'Reading approved. Request a new AI draft: document access will be checked again. Document contents are not displayed here.'})[window.tenantI18n?.language||document.documentElement.lang]||'Reading approved. Request a new AI draft; access will be checked again.';
  const draftError=error=>errorCode(error)==='ai_tool_read_approval_changed'?({ru:'Связанные данные или доступ изменились. Требуется новое подтверждение чтения. Автоматический повтор AI-запроса не выполняется.',az:'Əlaqəli məlumatlar və ya giriş dəyişib. Oxuma üçün yeni təsdiq tələb olunur. AI sorğusu avtomatik təkrarlanmır.',en:'Related data or access changed. Reading requires new approval. The AI request is not retried automatically.'})[window.tenantI18n?.language||document.documentElement.lang]||'Reading requires new approval. No automatic AI retry.':'';
  const renewedReadNotice=()=>({ru:'Для текущего запроса требуется подтверждение чтения. Подтвердите его, затем запросите черновик AI. Сейчас модель не вызывалась.',az:'Cari sorğu üçün oxumanın təsdiqi tələb olunur. Oxumanı təsdiqləyin, sonra AI qaralamasını sorğulayın. Hazırda model çağırılmayıb.',en:'This request requires reading approval. Approve it, then request an AI draft. The model has not been called yet.'})[window.tenantI18n?.language||document.documentElement.lang]||'Approve reading again, then request an AI draft. The model has not been called.';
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
    const controls=model.catalog.filter(tool=>tool.available===true).map(tool=>{
      const picker=element('select'),label=element('label',toolLabel(tool.id));
      const modes={denied:c.off,approval:c.approval,automatic:names().automatic};
      for(const value of tool.modes)picker.add(new Option(modes[value],value));
      picker.dataset.aiTool=tool.id;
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
      if(tool.id==='customer.save_phone')label.append(element('p',phoneCopy().hint));
      return label;
    });
    host.replaceChildren(...controls,element('p',c.hint),save,status);
    if(model.operations?.length) {
      const journal=element('details');
      journal.append(element('summary',names().journal));
      const list=element('ul');
      for(const row of model.operations) {
        const state={pending:names().pending,applied:names().done,cancelled:names().stopped}[row.state];
        const intake=row.intake, labels=intakeCopy();
        list.append(element('li',[toolLabel(row.tool_id),state,
          labels[intake?.direction],intake?.rule,intake?.reason,labels[intake?.outcome],
          row.responsible_name,row.approver_name,
          new Date(row.resolved_at||row.created_at).toLocaleString()].filter(Boolean).join(' · ')));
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
  const dealChoiceCopy=()=>({
    ru:{pick:'Выберите существующую сделку',empty:'Нет доступных сделок в этом диалоге.',confirm:'Подтвердить действие для сделки',hint:'Выбор сделки не выполняет действие. Проверьте выбранную сделку перед подтверждением.',stale:'Сделка, контекст или права изменились. Обновите предложение и выберите сделку заново.'},
    az:{pick:'Mövcud sövdələşməni seçin',empty:'Bu dialoqda əlçatan sövdələşmə yoxdur.',confirm:'Sövdələşmə üçün əməliyyatı təsdiqlə',hint:'Seçim əməliyyatı icra etmir. Təsdiqdən əvvəl seçilmiş sövdələşməni yoxlayın.',stale:'Sövdələşmə, kontekst və ya icazələr dəyişib. Təklifi yeniləyib sövdələşməni yenidən seçin.'},
    en:{pick:'Select an existing deal',empty:'No accessible deals in this conversation.',confirm:'Confirm action for deal',hint:'Selecting a deal does not execute the action. Check the selected deal before confirming.',stale:'The deal, context or access changed. Refresh the proposal and select the deal again.'}
  })[window.tenantI18n?.language||document.documentElement.lang]||{pick:'Select an existing deal',empty:'No accessible deals.',confirm:'Confirm action for deal',hint:'Check the selected deal before confirming.',stale:'Refresh the proposal and select the deal again.'};
  const existingDealHint=()=>({ru:'Для существующей сделки требуется разрешение «После подтверждения». Automatic недоступен. Сделку сотрудник выбирает при выполнении действия.',az:'Mövcud sövdələşmə üçün «Təsdiqdən sonra» icazəsi tələb olunur. Automatic əlçatan deyil. Konkret sövdələşməni əməkdaş icra zamanı seçir.',en:'Existing deals require the After approval permission. Automatic is unavailable. Staff select the specific deal when executing the action.'})[window.tenantI18n?.language||document.documentElement.lang]||'Existing deals require After approval; Automatic is unavailable.';
  const dealChoiceLabel=row=>row.title+' · #'+row.id.slice(-8);
  // A choice is intentionally empty even when the server returns a single deal.
  function dealChoice(rows,onChange) {
    const c=dealChoiceCopy(),box=element('div'),label=element('label',c.pick),select=element('select');
    select.setAttribute('aria-label',c.pick);
    select.style.cssText='display:block;max-width:100%;width:100%;min-width:0';
    select.add(new Option(c.pick,''));
    const candidates=Array.isArray(rows)?rows:[];
    candidates.forEach((row,index)=>select.add(new Option(dealChoiceLabel(row),String(index+1))));
    select.disabled=!candidates.length;
    select.onchange=()=>onChange(candidates[Number(select.value)-1]||null);
    label.append(select);box.append(label,element('p',candidates.length?c.hint:c.empty));
    return {box,select};
  }
  function operationDealChoice(id,request,valid,onChange) {
    const box=element('div'),status=element('p'),c=dealChoiceCopy();
    status.setAttribute('role','status');
    let selected=null,token='',loading=false,blocked=false;
    const load=button(c.pick,async()=>{
      if(loading||blocked||!valid())return;
      loading=true;load.disabled=true;status.textContent=copy().loading;
      try{
        const value=await request('tool-operations/'+encodeURIComponent(id),'POST',{decision:'list_deals'});
        if(!valid()||!box.isConnected)return;
        if(value.state!=='selection_required'||!Array.isArray(value.deals)||typeof value.selection_token!=='string'||!value.selection_token)throw Error('invalid_selection');
        token=value.selection_token;
        const picker=dealChoice(value.deals.filter(row=>typeof row.title==='string'&&typeof row.id==='string'&&/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(String(row.id))),row=>{
          if(blocked||!valid())return;
          selected=row;onChange(row);
        });
        box.replaceChildren(picker.box,status);status.textContent='';
      }catch(error){
        if(!valid()||!box.isConnected)return;
        blocked=true;status.textContent=c.stale;onChange(null);
      }finally{loading=false;}
    });
    box.append(load,status);
    return {box,payload:()=>!blocked&&valid()&&selected&&token?{deal_id:selected.id,selection_token:token}:null,
      stop(){blocked=true;selected=null;box.querySelectorAll('button,select').forEach(node=>node.disabled=true);}};
  }
  const salesManagerCopy=()=>({
    ru:{prompt:'Выберите менеджера для задачи',empty:'Нет доступных менеджеров для назначения.',stale:'Не удалось подтвердить назначение. Обновите диалог и снова выберите менеджера.'},
    az:{prompt:'Tapşırıq üçün menecer seçin',empty:'Təyin etmək üçün əlçatan menecer yoxdur.',stale:'Təyinat təsdiqlənmədi. Dialoqu yeniləyib meneceri yenidən seçin.'},
    en:{prompt:'Choose a manager for this task',empty:'No eligible managers are available.',stale:'Assignment could not be confirmed. Refresh the conversation and choose a manager again.'}
  })[window.tenantI18n?.language||document.documentElement.lang]||{prompt:'Choose a manager for this task',empty:'No eligible managers are available.',stale:'Assignment could not be confirmed. Refresh the conversation and choose a manager again.'};
  function operationSalesManagerChoice(candidates,onChange){
    const c=salesManagerCopy(),box=element('div'),select=document.createElement('select'),byId=new Map();
    box.dataset.aiSalesManagerChoice='';
    for(const item of candidates){
      if(!Number.isSafeInteger(item?.id)||item.id<=0||typeof item.name!=='string'||!item.name.trim()||byId.has(item.id))continue;
      byId.set(item.id,item.name.trim());
    }
    if(!byId.size){const status=element('p',c.empty);status.setAttribute('role','status');box.append(status);return {box,select:null,payload:()=>null};}
    const label=element('label',c.prompt);
    label.style.display='grid';
    select.style.maxWidth='100%';
    select.append(new Option(c.prompt,''));
    for(const [id,name] of byId)select.append(new Option(name,String(id)));
    const payload=()=>{const id=Number(select.value);return byId.has(id)?{sales_manager_id:id}:null;};
    select.onchange=()=>onChange(payload());
    label.append(select);box.append(label);
    return {box,select,payload};
  }
  function showOperations(anchor, operations, request, current, intake, onTransfer) {
    if(!anchor)return;
    anchor.parentElement?.querySelector('#operatorAIToolOperations')?.remove();
    anchor.parentElement?.querySelector('[data-ai-intake-notice]')?.remove();
    let notice;
    if(intake){
      const labels=intakeCopy();
      notice=element('div',[labels[intake.direction],labels[intake.outcome]].filter(Boolean).join(' · '));
      notice.dataset.aiIntakeNotice='';
      notice.setAttribute('role','status');
      if(intake.case_id&&window.tenantSupportInbox?.openLinked){
        notice.append(button(labels.open,()=>window.tenantSupportInbox.openLinked(intake.case_id)));
      }
      anchor.after(notice);
    }
    if(!Array.isArray(operations)||!operations.length){
      const view=dialogViews.get(anchor)||{};
      view.invalidateOperations=()=>notice?.remove();
      dialogViews.set(anchor,view);
      return;
    }
    const container=element('div');
    container.id='operatorAIToolOperations';
    const c=copy();
    let sourceChanged=false;
    const view=dialogViews.get(anchor)||{};
    view.invalidateOperations=()=>{
      if(!current()||!container.isConnected)return;
      sourceChanged=true;
      notice?.remove();
      for(const row of container.children){
        row.querySelectorAll('button,select').forEach(control=>control.disabled=true);
        row.querySelector('[role=status]').textContent=contextChanged();
      }
    };
    dialogViews.set(anchor,view);
    for(const operation of operations) {
      if(!names()[operation.tool_id])continue;
      const row=element('div');
      const phone=operation.tool_id==='customer.save_phone';
      const message=element('p',phone?phoneCopy().hint:toolLabel(operation.tool_id)+' · '+operation.text);
      message.setAttribute('role','status');
      let deciding=false,invalidated=false;
      const requiresDeal=operation.requires_deal_selection===true;
      const requiresManager=operation.tool_id==='task.create'&&Array.isArray(operation.sales_managers);
      let choice,managerChoice;
      async function decide(decision) {
        if(deciding||invalidated||sourceChanged||(decision==='approve'&&yes.disabled)||!current()||!container.isConnected)return;
        const selectedDeal=decision==='approve'&&requiresDeal?choice?.payload():null;
        if(decision==='approve'&&requiresDeal&&!selectedDeal)return;
        const selectedManager=decision==='approve'&&requiresManager?managerChoice?.payload():null;
        if(decision==='approve'&&requiresManager&&!selectedManager)return;
        deciding=true;
        choice?.box.querySelectorAll('button,select').forEach(node=>node.disabled=true);
        if(managerChoice?.select)managerChoice.select.disabled=true;
        yes.disabled=no.disabled=true;
        try{
          const result=await request('tool-operations/'+encodeURIComponent(operation.id),'POST',{decision,...(selectedDeal||{}),...(selectedManager||{})});
          if(!current()||!container.isConnected||((requiresDeal||requiresManager)&&sourceChanged))return;
          if(!['applied','cancelled'].includes(result.state))throw Error('unconfirmed_result');
          if(operation.tool_id==='dialog.transfer'){
            if(result.state==='applied'&&result.result?.responsible_id!==operation.responsible_id)throw Error('unconfirmed_result');
            if(result.result?.reason==='ai_tool_transfer_unconfirmed'){
              message.textContent=intakeCopy().unknown;yes.remove();no.remove();return;
            }
            if(result.state==='applied')onTransfer?.();
          }
          if(operation.tool_id==='deal.assign'&&result.state==='applied'&&!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(String(result.result?.deal_id||'')))throw Error('unconfirmed_result');
          if(selectedDeal&&result.state==='applied'&&result.result?.deal_id!==selectedDeal.deal_id)throw Error('unconfirmed_result');
          if(phone&&result.state==='applied'&&!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(String(result.result?.comment_id||'')))throw Error('unconfirmed_result');
          message.textContent=result.state==='applied'?(phone?phoneCopy().saved:operation.tool_id==='crm.documents'?readApprovalNotice():operation.tool_id==='task.create'?c.applied:names().done):duplicateCodes.has(result.result?.reason)?duplicateText(result.result.reason):names().stopped;
          choice?.stop();managerChoice?.box.remove();yes.remove();
          no.remove();
        }catch(error){
          if(!current()||!container.isConnected)return;
          const duplicate=duplicateCodes.has(errorCode(error));
          const uncertain=errorCode(error)==='ai_tool_transfer_unconfirmed';
          invalidated=sourceChanged||terminalError(error)||uncertain||((phone||requiresDeal||requiresManager)&&[400,409].includes(error?.status));
          if(requiresDeal){choice?.stop();invalidated=true;}
          message.textContent=uncertain?intakeCopy().unknown:duplicate?duplicateText(errorCode(error)):sourceChanged?contextChanged():requiresDeal?dealChoiceCopy().stale:phone?phoneCopy().failed:requiresManager&&invalidated?salesManagerCopy().stale:draftError(error)||(invalidated?unavailableAction():c.failed);
          yes.disabled=duplicate||invalidated||(requiresManager&&!managerChoice?.payload());
          no.disabled=invalidated;
          if(managerChoice?.select)managerChoice.select.disabled=duplicate||invalidated;
        }finally{
          deciding=false;
        }
      }
      const yes=button(phone?phoneCopy().approve:operation.tool_id==='task.create'?c.approve:names().execute,()=>decide('approve'));
      const no=button(c.cancel,()=>decide('cancel'));
      row.append(message);
      if(requiresDeal){
        yes.disabled=true;yes.style.cssText='max-width:100%;white-space:normal;overflow-wrap:anywhere';
        choice=operationDealChoice(operation.id,request,()=>current()&&container.isConnected&&!sourceChanged&&!invalidated&&!deciding,deal=>{yes.disabled=!deal;yes.textContent=deal?dealChoiceCopy().confirm+' · '+dealChoiceLabel(deal):names().execute;});
        row.append(choice.box);
      }
      if(requiresManager){
        yes.disabled=true;
        managerChoice=operationSalesManagerChoice(operation.sales_managers,payload=>{
          if(current()&&container.isConnected&&!sourceChanged&&!invalidated&&!deciding)yes.disabled=!payload;
        });
        row.append(managerChoice.box);
      }
      row.append(yes,no);
      container.append(row);
    }
    if(container.childElementCount)anchor.after(container);
  }
  async function dialogRequest(member,path,method,data,signal) {
    const response=await fetch('/api/platform/ai/'+path,{method,signal,credentials:'same-origin',
      cache:'no-store',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...data,expected_tenant_id:member.tenant_id,expected_user_id:member.telegram_id})});
    const payload=await response.json();
    if(!response.ok||!payload.success)throw Object.assign(Error(payload.error||copy().failed),{status:response.status,errorCode:payload.error});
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
    let refreshTimer;
    const close=button(c.close,()=>{clearTimeout(refreshTimer);box.remove();});
    box.append(element('strong',c.title),close,status,body);
    anchor.after(box);
    close.focus();
    const identity={provider:route.provider,channel_id:route.channel_id,conversation_id:route.conversation_id,lead_id:Number(route.lead_id)};
    let inFlight=false,lastValue,staleOperations=new Set(),blockedOperations=new Map();
    const view=dialogViews.get(anchor)||{};
    view.invalidateFollowUps=()=>{
      if(!current()||!box.isConnected)return;
      for(const sequence of lastValue?.sequences||[])if(sequence.operation_id)staleOperations.add(sequence.operation_id);
      body.querySelectorAll('button,select').forEach(control=>control.disabled=true);
      status.textContent=contextChanged();
      if(!inFlight)void submit('list');
    };
    dialogViews.set(anchor,view);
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
      }catch(error){
        if(current()&&box.isConnected){
          status.textContent=terminalError(error)?unavailableAction():c.error;
          if(terminalError(error))body.replaceChildren(button(c.refresh,()=>submit('list')));
        }
      }finally{
        inFlight=false;
        controls.forEach(node=>node.disabled=false);
      }
    }
    function renderLive(value) {
      lastValue=value;
      clearTimeout(refreshTimer);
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
        if(sequence.tool_id)line.append(element('p',toolLabel(sequence.tool_id)+' · '+(sequence.operation_mode==='automatic'?names().automatic:copy().approval)));
        if(sequence.state==='active') {
          line.append(button(c.cancel,()=>submit('cancel',{sequence_id:sequence.id})));
          if(sequence.operation_state==='pending'&&staleOperations.has(sequence.operation_id)){
            line.append(element('p',contextChanged()));
            refreshTimer=setTimeout(()=>{if(current()&&box.isConnected)void submit('list');},3000);
          }else if(sequence.operation_state==='pending'&&blockedOperations.has(sequence.operation_id)){
            line.append(element('p',blockedOperations.get(sequence.operation_id)));
          }else if(sequence.operation_state==='pending'&&sequence.operation_mode!=='automatic') {
            const phone=sequence.tool_id==='customer.save_phone',requiresDeal=sequence.requires_deal_selection===true;
            let choice;
            const approve=button(phone?phoneCopy().approve:sequence.tool_id==='task.create'?c.confirm:names().execute,async()=>{
              if(inFlight||!current()||!box.isConnected)return;
              const selectedDeal=requiresDeal?choice?.payload():null;
              if(requiresDeal&&!selectedDeal)return;
              inFlight=true;
              const controls=[...body.querySelectorAll('button,select')].filter(node=>!node.disabled);
              controls.forEach(node=>node.disabled=true);
              try{
                const result=await request('tool-operations/'+encodeURIComponent(sequence.operation_id),'POST',{decision:'approve',...(selectedDeal||{})});
                if(!current()||!box.isConnected||(requiresDeal&&staleOperations.has(sequence.operation_id)))return;
                if(!['applied','cancelled'].includes(result.state))throw Error('unconfirmed_result');
                if(sequence.tool_id==='deal.assign'&&result.state==='applied'&&!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(String(result.result?.deal_id||'')))throw Error('unconfirmed_result');
                if(selectedDeal&&result.state==='applied'&&result.result?.deal_id!==selectedDeal.deal_id)throw Error('unconfirmed_result');
                if(phone&&result.state==='applied'&&!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(String(result.result?.comment_id||'')))throw Error('unconfirmed_result');
                const outcome=result.state==='applied'?(sequence.tool_id==='customer.save_phone'?phoneCopy().saved:sequence.tool_id==='task.create'?copy().applied:names().done):names().stopped;
                inFlight=false;
                await submit('list');
                if(current()&&box.isConnected)status.textContent=outcome;
              }catch(error){
                if(current()&&box.isConnected){
                  const duplicate=duplicateCodes.has(errorCode(error)),stale=requiresDeal||terminalError(error)||(phone&&[400,409].includes(error?.status));
                  if(requiresDeal)choice?.stop();
                  status.textContent=duplicate?duplicateText(errorCode(error)):staleOperations.has(sequence.operation_id)?contextChanged():requiresDeal?dealChoiceCopy().stale:phone?phoneCopy().failed:stale?unavailableAction():c.error;
                  if(duplicate||stale){blockedOperations.set(sequence.operation_id,status.textContent);approve.remove();}
                }
              }finally{
                inFlight=false;controls.forEach(node=>{if(!line.contains(node)||(!blockedOperations.has(sequence.operation_id)&&!staleOperations.has(sequence.operation_id)))node.disabled=false;});
                if(staleOperations.has(sequence.operation_id)&&current()&&box.isConnected)refreshTimer=setTimeout(()=>submit('list'),3000);
              }
            });
            line.append(element('p',sequence.tool_id==='customer.save_phone'?phoneCopy().hint:sequence.task_text));
            if(requiresDeal){
              approve.disabled=true;approve.style.cssText='max-width:100%;white-space:normal;overflow-wrap:anywhere';
              choice=operationDealChoice(sequence.operation_id,request,()=>current()&&box.isConnected&&line.isConnected&&!staleOperations.has(sequence.operation_id)&&!blockedOperations.has(sequence.operation_id)&&!inFlight,deal=>{approve.disabled=!deal;approve.textContent=deal?dealChoiceCopy().confirm+' · '+dealChoiceLabel(deal):names().execute;});
              line.append(choice.box);
            }
            line.append(approve);
          }
        }
        if(sequence.reason==='customer_replied')line.append(element('p',contextChanged()));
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
  function dialogChanged(anchor){const view=anchor&&dialogViews.get(anchor);view?.invalidateOperations?.();view?.invalidateFollowUps?.();}
  function showReadApprovalRequired(anchor,result,request,current){
    if(result?.approval_required!==true)return false;
    if(!anchor||!current()||!anchor.isConnected)return true;
    const operations=(Array.isArray(result.tool_operations)?result.tool_operations:[]).filter(row=>row.tool_id==='crm.documents');
    anchor.textContent=operations.length?renewedReadNotice():unavailableAction();
    showOperations(anchor,operations,request,current);
    return true;
  }
  window.tenantAITools={open,close,dirty,showOperations,showFollowUps,dialogChanged,dialogRequest,toolLabel,draftError,showReadApprovalRequired,existingDealHint,followLabel:()=>followCopy().title};
})();
