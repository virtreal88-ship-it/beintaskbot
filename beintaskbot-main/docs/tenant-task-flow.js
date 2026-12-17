/* Source-qualified task reads, navigation and save receipts. No provider refresh here. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  if (!$('view-tasks')) return;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const uuid = value => /^[a-f\d]{8}-[a-f\d]{4}-[a-f\d]{4}-[a-f\d]{4}-[a-f\d]{12}$/i.test(String(value || ''));
  const taskId = (source, id) => source === 'native' ? uuid(id) ? String(id).toLowerCase() : null : /^[1-9]\d*$/.test(String(id)) ? String(id) : null;
  const copy = {
    ru: {eyebrow:'ПЛАН РАБОТЫ',title:'Задачи',intro:'Выберите источник задач. Ваш выбор сохраняется в профиле.',create:'Создать задачу',refresh:'Обновить список',search:'Поиск по задачам',status:'Статус',all:'Все',open:'Открыта',completed:'Завершена',windowHint:'Поиск и фильтр применяются ко всем доступным задачам источника.',loading:'Загрузка…',empty:'В этом источнике задач нет.',emptyOpen:'Открытых задач нет.',emptyCompleted:'Завершённых задач нет.',noMatches:'По запросу совпадений нет.',error:'Не удалось загрузить задачи. Обновите список.',stale:'Обновление не удалось. Показан ранее загруженный список.',denied:'Задачи этого источника сейчас недоступны.',auth:'Проверяем текущий доступ…',compactCount:'Задач: {visible} / {shown}',count:'Показано {visible} из {shown} загруженных',more:'Есть ещё задачи.',cancel:'Отмена',close:'Закрыть',view:'Открыть',edit:'Редактировать',complete:'Завершить',reopen:'Открыть снова',archive:'Удалить',deal:'Сделка',assignee:'Исполнитель',due:'Срок',none:'Не указан',native:'BeinOne',kommo:'Kommo · сохранённые данные',saved:'Задача сохранена. Текущий статус: ',pending:'Запрос ожидает согласования. Задача ещё не создана.',approvals:'Открыть согласования',unknown:'Результат сохранения не подтверждён. Не создавайте задачу повторно; проверьте прежний запрос.',check:'Проверить прежний запрос',notConfirmed:'Сохранение не подтверждено. Прежний запрос сохранён; автоматической повторной отправки нет.',rejected:'Запрос отклонён. Новая задача этим запросом не подтверждена.',cacheUnavailable:'Создание подтверждено; текущие данные задачи пока недоступны. Повторное создание не требуется.',binding:'Эта ссылка относится к другой компании или имеет неверный контекст. Выберите задачу в текущем списке.',unavailable:'Задача больше недоступна или не найдена.',conflict:'Задача изменилась. Ваш текст сохранён. Загрузите текущую версию и проверьте изменения перед сохранением.',unsafeComplete:'Завершение этого внешнего идентификатора недоступно в текущей форме.',confirmArchive:'Удалить задачу? Связанные записи сохранятся.',readAgain:'Загрузить текущую задачу',writeDenied:'Текущее право изменения недоступно. Введённые данные сохранены.',sync:'Административная синхронизация Kommo',syncHint:'Отдельная синхронизация обращается к Kommo. Обновление списка только читает сохранённые задачи.'},
    az: {eyebrow:'İŞ PLANI',title:'Tapşırıqlar',intro:'Tapşırıq mənbəyini seçin. Seçiminiz profilinizdə saxlanılır.',create:'Tapşırıq yarat',refresh:'Siyahını yenilə',search:'Tapşırıqlarda axtarış',status:'Vəziyyət',all:'Hamısı',open:'Açıq',completed:'Tamamlandı',windowHint:'Axtarış və filtr mənbədə görə bildiyiniz bütün tapşırıqlara aiddir.',loading:'Tapşırıqlar yüklənir…',empty:'Bu mənbədə tapşırıq yoxdur.',emptyOpen:'Açıq tapşırıq yoxdur.',emptyCompleted:'Tamamlanmış tapşırıq yoxdur.',noMatches:'Uyğunluq yoxdur.',error:'Tapşırıqları yükləmək mümkün olmadı. Siyahını yeniləyin.',stale:'Yeniləmə alınmadı. Əvvəl yüklənmiş siyahı göstərilir.',denied:'Bu mənbənin tapşırıqları hazırda əlçatan deyil.',auth:'Cari giriş yoxlanılır…',compactCount:'Tapşırıqlar: {visible} / {shown}',count:'{shown} yüklənmiş tapşırıqdan {visible} göstərilir',more:'Daha çox tapşırıq var.',cancel:'Ləğv et',close:'Bağla',view:'Aç',edit:'Redaktə et',complete:'Tamamla',reopen:'Yenidən aç',archive:'Sil',deal:'Sövdələşmə',assignee:'İcraçı',due:'Son tarix',none:'Göstərilməyib',native:'BeinOne',kommo:'Kommo · saxlanmış məlumatlar',saved:'Tapşırıq saxlanıldı. Cari vəziyyət: ',pending:'Sorğu təsdiq gözləyir. Tapşırıq hələ yaradılmayıb.',approvals:'Təsdiqlərə keç',unknown:'Saxlama nəticəsi təsdiqlənməyib. Yenidən yaratmayın; əvvəlki sorğunu yoxlayın.',check:'Əvvəlki sorğunu yoxla',notConfirmed:'Saxlama təsdiqlənməyib. Əvvəlki sorğu saxlanılıb; avtomatik təkrar göndərilmir.',rejected:'Sorğu rədd edilib. Bu sorğu ilə yeni tapşırıq təsdiqlənməyib.',cacheUnavailable:'Yaradılma təsdiqlənib; tapşırığın cari məlumatları hələ əlçatan deyil. Yenidən yaratmaq lazım deyil.',binding:'Bu keçid başqa şirkətə aiddir və ya konteksti yanlışdır. Cari siyahıdan tapşırıq seçin.',unavailable:'Tapşırıq artıq əlçatan deyil və ya tapılmadı.',conflict:'Tapşırıq dəyişib. Mətniniz saxlanılıb. Cari versiyanı yükləyib dəyişiklikləri yoxlayın.',unsafeComplete:'Bu xarici identifikatoru cari formada tamamlamaq mümkün deyil.',confirmArchive:'Tapşırıq silinsin? Əlaqəli qeydlər saxlanılacaq.',readAgain:'Cari tapşırığı yüklə',writeDenied:'Cari dəyişiklik hüququ əlçatan deyil. Daxil etdiyiniz məlumatlar saxlanılıb.',sync:'Kommo inzibati sinxronizasiyası',syncHint:'Ayrıca sinxronizasiya Kommo-ya müraciət edir. Siyahının yenilənməsi yalnız saxlanmış tapşırıqları oxuyur.'},
    en: {eyebrow:'WORK PLAN',title:'Tasks',intro:'Choose a task source. Your selection is saved to your profile.',create:'Create task',refresh:'Reload list',search:'Search tasks',status:'Status',all:'All',open:'Open',completed:'Completed',windowHint:'Search and status apply to all accessible tasks in this source.',loading:'Loading tasks…',empty:'There are no tasks in this source.',emptyOpen:'No open tasks.',emptyCompleted:'No completed tasks.',noMatches:'No matching tasks.',error:'Could not load tasks. Reload the list.',stale:'Reload failed. The previously loaded list is shown.',denied:'Tasks in this source are currently unavailable.',auth:'Checking current access…',compactCount:'Tasks: {visible} / {shown}',count:'Showing {visible} of {shown} loaded',more:'More tasks are available.',cancel:'Cancel',close:'Close',view:'Open',edit:'Edit',complete:'Complete',reopen:'Reopen',archive:'Delete',deal:'Deal',assignee:'Assignee',due:'Due',none:'Not set',native:'BeinOne',kommo:'Kommo · saved data',saved:'Task saved. Current status: ',pending:'The request is awaiting approval. A task has not been created yet.',approvals:'Open approvals',unknown:'The save result is unconfirmed. Do not create another task; check the original request.',check:'Check original request',notConfirmed:'Saving is not confirmed. The original request is retained; it is never sent again automatically.',rejected:'The request was rejected. A new task has not been confirmed for it.',cacheUnavailable:'Creation is confirmed; current task data is unavailable. Do not create another task.',binding:'This link belongs to another company or has an invalid context. Choose a task in the current list.',unavailable:'This task is no longer available or was not found.',conflict:'The task changed. Your text is preserved. Load the current version and review it before saving.',unsafeComplete:'This external identifier cannot be completed with the current form.',confirmArchive:'Delete this task? Related records will be retained.',readAgain:'Load current task',writeDenied:'The current update permission is unavailable. Your input is preserved.',sync:'Administrative Kommo synchronization',syncHint:'Separate synchronization contacts Kommo. Reloading the list only reads saved tasks.'}
  };
  const text = () => copy[window.tenantI18n?.language] || copy.az;
  const rows = {native:{rows:[],phase:'idle',serial:0,page:null},kommo:{rows:[],phase:'idle',serial:0,page:null}};
  let profile=null, key='', epoch=0, paused=true, routeRevision=0, cardRevision=0, card=null, opener=null, dealOrigin=null, proofSerial=0, proving=false, receiptContext='', editorPaused=false, editorProofSerial=0;
  const visible = () => $('view-tasks').classList.contains('active');
  const identity = () => ({expected_tenant_id:profile?.member?.tenant_id,expected_user_id:String(profile?.member?.telegram_id || '')});
  // Refresh timestamps are not authority. Keep connection generations, metadata and grants.
  const integrationAuthority = rows => Array.isArray(rows)?rows.map(({updated_at,...binding})=>binding):rows;
  const fingerprint = data => JSON.stringify([data?.member?.tenant_id,data?.member?.telegram_id,data?.member?.active,data?.member?.role,Array.isArray(data?.member?.permissions)?data.member.permissions:[],data?.member?.workflow,data?.capabilities,data?.role_permissions,integrationAuthority(data?.integrations)]);
  const verifiedReviewer = () => profile?.member?.role==='owner'&&profile?.capabilities?.moderation_reviewer===true&&/^-[1-9]\d*$/.test(String(profile?.member?.telegram_id));
  const allowed = () => !paused && profile?.member?.active===true && uuid(profile?.member?.tenant_id)&&(/^[1-9]\d*$/.test(String(profile?.member?.telegram_id))||verifiedReviewer());
  const capture = () => ({epoch,key,...identity()});
  const current = scope => scope.epoch===epoch && scope.key===key && allowed();
  const kommoArchiveOnline=()=>profile?.integrations?.some?.(row=>['kommo','kommo_manual'].includes(row.provider)&&row.status==='connected')===true;
  const sourceActions = source => rows[source]?.page?.sources?.find(item=>item.source===source)
    || Object.values(rows).map(value=>value.page?.sources?.find(item=>item.source===source)).find(Boolean) || {};
  // Source permissions establish which feed can be opened; each native task
  // carries the authoritative actions for this particular row.
  const taskActions = (source, task, sourcePermissions={}) => source==='native' && task?.capabilities
    ? {update:task.capabilities.update===true, complete:task.capabilities.complete===true,
       reopen:task.capabilities.reopen===true, archive:task.capabilities.delete===true}
    : sourcePermissions;
  const canEnter = source => sourceActions(source).view===true&&(sourceActions(source).create===true||(source==='native'?!!pending('native'):window.tenantExternalTasks?.hasPending()));
  const staleError = () => Object.assign(new Error('task_context_changed'),{stale:true});
  async function api(path, {method='GET',body,scope=capture(),flow=false,signal}={}) {
    const url=new URL(path,location.origin);
    for(const name of ['expected_tenant_id','expected_user_id'])url.searchParams.set(name,scope[name]);
    if(flow)url.searchParams.set('flow','1');
    let response;
    try {response=await fetch(url.pathname+url.search,{method,signal,credentials:'same-origin',headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});}
    catch(error){if(!current(scope))throw staleError();error.unknown=method!=='GET';throw error;}
    let data;try{data=await response.json();}catch{data=null;}
    if(!current(scope))throw staleError();
    if(!response.ok || !data || typeof data!=='object' || Array.isArray(data) || data.success!==true){
      const code=typeof data?.code==='string'?data.code:typeof data?.error==='string'&&/^[a-z_]{1,80}$/.test(data.error)?data.error:'task_unavailable';
      const error=Object.assign(new Error(code),{status:response.status,keepRequest:data?.keep_request,unknown:method!=='GET'&&(response.status>=500||response.ok||!data||data.success!==false||data.retry_same_request===true),code});
      if(method!=='GET'&&!body?.customer_contact_id&&(response.status===403||response.status===409&&code==='task_context_changed'))void proveAccess();
      throw error;
    }
    return data;
  }
  let preferredSource='native', activeSource='native', preferenceSerial=0, preferenceBusy=false, preferenceMessage='';
  const statuses = ['open', 'completed', 'all'];
  let savedStatus = 'open', preferenceRead = null, statusWrites = Promise.resolve(), statusSerial = 0;
  const feedSources = ['native','kommo'];
  const sourceVisible = source => source===activeSource ||
    activeSource==='all' && sourceActions(source).view===true && rows[source].phase!=='forbidden';
  const selectedSources = () => activeSource==='all' ? feedSources.filter(sourceVisible) : [activeSource];
  const creationSource = () => selectedSources().find(source=>rows[source].phase!=='forbidden' && canEnter(source));
  const canCreateFromFeed = () => allowed() && !preferenceRead && !!creationSource();
  const refreshSelection = options => Promise.allSettled(selectedSources().map(source=>refreshSource(source,options)));
  const taskStatus = () => {
    const requested = new URL(location.href).searchParams.get('task_status');
    return statuses.includes(requested) ? requested : savedStatus;
  };
  const preferencePath = '/api/platform/crm/task-view-preferences';
  const pagers = {
    all: $('allTasksMore') ? window.tenantListPagination($('allTasksMore'), () => void refreshSelection({append:true})) : null,
    native: window.tenantListPagination($('nativeTasksMore'), () => void refreshSource('native', {append:true})),
    kommo: window.tenantListPagination($('tasksMore'), () => void refreshSource('kommo', {append:true}))
  };
  const sourceCopy = () => ({ru:{label:'Источник задач',saving:'Сохраняем выбор…',failed:'Не удалось сохранить выбор. Повторите выбор источника.',loadFailed:'Сохранённый выбор не загрузился. Можно выбрать источник снова.'},az:{label:'Tapşırıq mənbəyi',saving:'Seçim saxlanılır…',failed:'Seçimi saxlamaq mümkün olmadı. Mənbəni yenidən seçin.',loadFailed:'Saxlanmış seçim yüklənmədi. Mənbəni yenidən seçə bilərsiniz.'},en:{label:'Task source',saving:'Saving selection…',failed:'Could not save your selection. Select the source again.',loadFailed:'Saved selection could not be loaded. You can select a source again.'}}[window.tenantI18n?.language] || {label:'Tapşırıq mənbəyi',saving:'Seçim saxlanılır…',failed:'Seçimi saxlamaq mümkün olmadı.',loadFailed:'Saxlanmış seçim yüklənmədi.'});
  function renderSourcePicker(){
    const select=$('taskFeedSource');if(!select)return;
    const unavailable=source=>rows[source].phase==='forbidden'||sourceActions(source).view===false;
    const target=routeTarget();
    const wanted=preferredSource==='all'?'all':target&&!target.error&&['native','kommo'].includes(target.source)?target.source:preferredSource;
    activeSource=wanted==='all'?'all':!unavailable(wanted)?wanted:['native','kommo'].find(source=>sourceActions(source).view===true&&!unavailable(source))||wanted;
    select.value=activeSource;select.disabled=!allowed()||preferenceBusy||!['native','kommo'].some(source=>sourceActions(source).view===true);
    $('nativeTaskCreate').disabled=!canCreateFromFeed();
    for(const option of select.options) {
      if(option.value==='all'){option.textContent=text().all;option.disabled=!feedSources.some(s=>sourceActions(s).view===true&&!unavailable(s));}
      else option.disabled=unavailable(option.value)||sourceActions(option.value).view!==true;
    }
    $('taskFeedSourceLabel').textContent=sourceCopy().label;
    $('taskFeedPreferenceNotice').textContent=preferenceBusy?sourceCopy().saving:preferenceMessage;
    $('taskStatus').disabled = !allowed() || !!preferenceRead;
    for(const source of ['native','kommo']){
      const panel=$(source==='native'?'nativeTasksList':'tasksList')?.closest('.task-source-panel');
      if(panel)panel.hidden=source!==activeSource;
      const counter=$(source==='native'?'nativeTaskCount':'kommoTaskCount');if(counter)counter.hidden=source!==activeSource;
      const controls=$(source==='native'?'nativeTaskViewControls':'kommoTaskViewControls');if(controls)controls.hidden=source!==activeSource;
    }
    const allPanel=$('allTasksList')?.closest('.task-source-panel');
    if(allPanel)allPanel.hidden=activeSource!=='all';
    for(const id of ['allTaskCount','allTaskViewControls'])if($(id))$(id).hidden=activeSource!=='all';
    if(activeSource==='all')renderCombined();
    for (const source of ['native','kommo','all']) renderPager(source);
  }
  async function loadSourcePreference(){
    if(!$('taskFeedSource')||!allowed())return;
    const serial=++preferenceSerial,scope=capture();preferenceBusy=true;preferenceMessage='';renderSourcePicker();
    try {
      const result = await api(preferencePath, {scope});
      if (serial!==preferenceSerial) return;
      if (!['native','kommo','all'].includes(result.source)) throw new Error('invalid_preference');
      preferredSource = result.source;
      savedStatus = statuses.includes(result.status) ? result.status : 'open';
      $('taskStatus').value = taskStatus();
    }
    catch(error){if(serial!==preferenceSerial||error.stale)return;preferenceMessage=sourceCopy().loadFailed;}
    finally {
      if (serial===preferenceSerial && current(scope)) {
        preferenceRead = null;
        preferenceBusy = false;
        renderSourcePicker();
      }
    }
  }
  async function saveSourcePreference(){
    const select=$('taskFeedSource'),chosen=select.value;if(!allowed()||preferenceBusy||(chosen==='all'?!feedSources.some(s=>sourceActions(s).view===true):sourceActions(chosen).view!==true))return;
    clearTarget();preferredSource=chosen;renderSourcePicker();void refreshSelection({force:true});const serial=++preferenceSerial,scope=capture();preferenceBusy=true;preferenceMessage='';renderSourcePicker();
    try{const result=await api(preferencePath,{method:'POST',body:{source:chosen},scope});if(serial!==preferenceSerial)return;if(result.source!==chosen)throw new Error('invalid_preference');}
    catch(error){if(serial!==preferenceSerial||error.stale)return;preferenceMessage=sourceCopy().failed;}
    finally{if(serial===preferenceSerial&&current(scope)){preferenceBusy=false;renderSourcePicker();}}
  }
  function saveStatusPreference(status) {
    if (!allowed() || !statuses.includes(status)) return;
    const scope = capture(), serial = ++statusSerial;
    preferenceMessage = '';
    renderSourcePicker();
    statusWrites = statusWrites.then(async () => {
      if (!current(scope) || serial!==statusSerial) return;
      try {
        const result = await api(preferencePath, {method:'POST', body:{status}, scope});
        if (result.status!==status) throw new Error('invalid_preference');
        savedStatus = status;
      } catch (error) {
        if (current(scope) && serial===statusSerial && !error.stale) {
          preferenceMessage = ({ru:'Не удалось сохранить статус. Выберите его снова.',
            az:'Vəziyyət saxlanmadı. Yenidən seçin.', en:'Could not save the status. Select it again.'}[window.tenantI18n?.language] || 'Vəziyyət saxlanmadı.');
          renderSourcePicker();
        }
      }
    });
  }
  const read = (source, extra={},scope=capture(),signal) => api('/api/platform/crm/tasks?'+new URLSearchParams({flow:'1',source,...extra}),{scope,signal});
  let cardDetailRead=null;
  function abortCardRead(){const previous=cardDetailRead;cardDetailRead=null;previous?.abort();}
  function beginCardRead(){abortCardRead();return cardDetailRead=new AbortController();}
  function finishCardRead(controller){if(cardDetailRead===controller)cardDetailRead=null;}
  const cleanText = value => String(value||'').replace(/\n?\[CRM:[a-f0-9]{32}\]/g,'');
  function rowValid(source,row){return row&&row.source===source&&typeof row.id==='string'&&taskId(source,row.id)&&['open','completed'].includes(row.status)&&typeof row.text==='string';}
  const date = value => value && !Number.isNaN(new Date(value).getTime()) ? new Date(value).toLocaleString(window.tenantI18n?.language||'az',{dateStyle:'medium',timeStyle:'short'}) : text().none;
  const filters=()=>({search:$('taskSearch').value.trim().slice(0,160),status:$('taskStatus').value||'open'});
  const queryKey = query => JSON.stringify(query);
  function renderPager(source) {
    const canAppend=state=>state.query===queryKey(filters())&&Number.isSafeInteger(state.page?.next_offset);
    if(source==='all'){
      const states=selectedSources().map(source=>rows[source]);
      pagers.all?.({more:allowed()&&visible()&&activeSource==='all'&&states.some(canAppend),
        busy:states.some(state=>!!state.promise),loadingLabel:text().loading});
      return;
    }
    const state = rows[source];
    pagers[source]({more: allowed() && visible() && source===activeSource&&canAppend(state),
                    busy: !!state.promise, loadingLabel: text().loading});
    if(activeSource==='all')renderPager('all');
  }
  function filtered(source){const {search,status}=filters(),query=search.toLocaleLowerCase(),state=rows[source];
    return state.rows.filter(row=>(status==='all'||row.status===status)&&(!query||state.search===search||
      [row.display_title,row.text,row.deal_title,row.contact_name,row.company_name,row.responsible_name,row.phone]
        .some(value=>String(value||'').toLocaleLowerCase().includes(query))));}
  function linkedDeal(source,row){
    if(!allowed()||row?.deal_readable!==true)return null;
    const id=String(source==='native'?row.deal_id||'':row.kommo_lead_id||'');
    return (source==='native'?uuid(id):/^[1-9]\d*$/.test(id))?id:null;
  }
  function taskContactMarkup(row){
    const name=String(row.customer_name??row.contact_name??'').trim(),phone=String(row.customer_phone??row.phone??'').trim();
    return name||phone?'<span data-task-client>'+ (name?'<strong data-card-client-name style="display:block;color:var(--app-ink,var(--ink));line-height:1.4">'+esc(name)+'</strong>':'')+
      (phone&&phone!==name?'<span class="sub" data-card-client-phone style="display:block;color:var(--app-muted,var(--muted));line-height:1.4">'+esc(phone)+'</span>':'')+'</span>':'';
  }
  function taskFeedTitle(row){
    const generic=value=>['task','задача','tapşırıq'].includes(value.toLowerCase());
    const description=[row.text,row.description].map(value=>cleanText(value).trim()).find(value=>value&&!generic(value))||'';
    const title=cleanText(row.display_title||row.text||row.description).trim();
    return {label:generic(title)&&description?description:title,description:description!==title&&!generic(title)?description:''};
  }
  function taskFeedDeadline(row){
    const due=Date.parse(row.due_at||'');
    const overdue=(row.status||'open')==='open'&&row.completed!==true&&Number.isFinite(due)&&due<Date.now();
    return '<p class="sub" data-task-feed-deadline'+(overdue?' data-task-feed-overdue style="color:var(--app-task-overdue,#c73737)"':'')+'>'+esc(date(row.due_at))+'</p>';
  }
  function taskPriorityLabel(row) {
    return nativePriorities.includes(row.priority) ? contextLabels()[row.priority] : '';
  }
  function taskPriorityMarkup(row) {
    const label = taskPriorityLabel(row);
    return label ? `<span class="task-priority-badge" data-task-priority="${esc(row.priority)}">${esc(label)}</span>` : '';
  }
  function bindFallbackTaskCards(host,source){
    for(const surface of host.querySelectorAll('.task-flow-row[data-task-open-surface]')){
      const type=source==='all'?surface.dataset.taskFeedSource:source,id=surface.dataset.taskOpenSurface;
      surface.onclick=event=>{if(!event.defaultPrevented&&!event.target.closest('button,a,input,select,textarea,[role="button"]'))void open(type,id);};
    }
  }

  const retainedMoveAllowed=row=>row?.status==='open'&&/^[a-f0-9]{64}$/.test(row.offline_edit_revision||'');
  const taskCanMove=(source,row)=>!pendingMove(source,row.id)&&(source==='kommo'
    ?retainedMoveAllowed(row)||sourceActions(source).reschedule===true&&typeof row.source_revision==='string'&&!!row.source_revision
    :taskActions(source,row,sourceActions(source)).update===true);
  function renderCombined(){
    const host=$('allTasksList'),counter=$('allTaskCount'),notice=$('allTasksNotice');
    if(!host||!counter||!notice)return;
    const c=text(),sources=selectedSources(),phase=sources.map(source=>rows[source].phase);
    const ready=source=>allowed()&&['ready','stale'].includes(rows[source].phase);
    const visibleRows=sources.filter(ready).flatMap(filtered);
    const timestamp=row=>Date.parse(row.created_at||'')||0;
    const companyPriority=row=>row.new_company_queue_priority===true
      && !!window.tenantCompanyPriorityModel?.(row.new_companies)?.current.length;
    visibleRows.sort((a,b)=>Number(companyPriority(b))-Number(companyPriority(a))||timestamp(b)-timestamp(a)||a.source.localeCompare(b.source)||String(b.id).localeCompare(String(a.id),undefined,{numeric:true}));
    const loaded=sources.filter(ready).reduce((n,source)=>n+rows[source].rows.length,0);
    const more=sources.some(source=>ready(source)&&rows[source].page?.has_more);
    const broken=phase.some(value=>['error','stale'].includes(value));
    const pending=feedSources.some(source=>sourceActions(source).view!==false&&['idle','loading'].includes(rows[source].phase));
    const {search,status}=filters();
    const empty=!allowed()?c.auth:pending?c.loading:broken?c.error:!sources.length?c.denied:search?c.noMatches:status==='open'?c.emptyOpen:status==='completed'?c.emptyCompleted:c.empty;
    notice.textContent=broken&&loaded?c.stale:'';
    notice.classList.toggle('show',!!notice.textContent);
    counter.textContent=sources.some(ready)?c.compactCount.replace('{visible}',String(visibleRows.length)).replace('{shown}',String(loaded))+(more?' +':''):'';
    counter.title=counter.textContent?c.count.replace('{visible}',String(visibleRows.length)).replace('{shown}',String(loaded))+(more?' · '+c.more:''):'';
    if(counter.title)counter.setAttribute('aria-label',counter.title);else counter.removeAttribute('aria-label');
    const settings={target:'allTasksList',source:'all',labels:c,empty,completionId,priorityLabel:taskPriorityLabel,
      canMove:row=>taskCanMove(row.source,row),
      pendingMove:row=>!!pendingMove(row.source,row.id),onCheckMove:(id,row)=>checkMove(row.source,id),
      onMove:(id,due,row)=>moveDue(row.source,id,due),onOpen:(id,row)=>open(row.source,id),
      canComplete:row=>sourceActions(row.source).complete===true};
    if(window.tenantChakraCRM?.renderTasks)window.tenantChakraCRM.renderTasks(visibleRows,settings);
    else {
      host.innerHTML=visibleRows.length?visibleRows.map(row=>`<div class="task-flow-row" data-task-open-surface="${esc(row.id)}" data-task-feed-source="${esc(row.source)}"><div><button type="button" class="task-flow-open" data-task-flow-open="${esc(row.id)}" data-task-feed-source="${esc(row.source)}">${esc(taskFeedTitle(row).label)}</button>${taskContactMarkup(row)}${taskFeedTitle(row).description?'<p data-task-description>'+esc(taskFeedTitle(row).description)+'</p>':''}${row.company_name?'<p class="task-feed-company" data-task-company-name>'+esc(row.company_name)+'</p>':''}${taskFeedDeadline(row)}</div>${taskPriorityMarkup(row)}${window.tenantCompanyPriorityBadge?.(row.new_companies)||''}<span class="badge">${esc(c[row.status])}</span></div>`).join(''):`<div class="empty">${esc(empty)}</div>`;
      bindFallbackTaskCards(host,'all');
      host.querySelectorAll('[data-task-flow-open]').forEach(button=>button.onclick=()=>open(button.dataset.taskFeedSource,button.dataset.taskFlowOpen));
    }
  }
  function renderSource(source){
    const state=rows[source],target=source==='native'?'nativeTasksList':'tasksList',notice=$(source==='native'?'nativeTasksNotice':'tasksNotice'),c=text(),selected=filtered(source);
    const phase=!allowed()?'auth':state.phase;
    notice.textContent=phase==='stale'?c.stale:phase==='error'?c.error:phase==='forbidden'?c.denied:'';notice.classList.toggle('show',!!notice.textContent);
    const {search, status} = filters();
    const emptyResult = search ? c.noMatches : status==='open' ? c.emptyOpen : status==='completed' ? c.emptyCompleted : c.empty;
    const empty=phase==='loading'||phase==='idle'?c.loading:phase==='auth'?(profile?c.auth:c.loading):phase==='forbidden'?c.denied:phase==='error'?c.error:emptyResult;
    const rendered=['ready','stale'].includes(phase)?selected:[];
    const settings={target,source,labels:c,completionId,empty,priorityLabel:taskPriorityLabel,canMove:row=>taskCanMove(source,row),moveNeedsSync:row=>source==='kommo'&&sourceActions(source).reschedule===true&&!row.source_revision&&!retainedMoveAllowed(row),pendingMove:row=>!!pendingMove(source,row.id),onCheckMove:id=>checkMove(source,id),onMove:(id,due)=>moveDue(source,id,due),complete:sourceActions(source).complete===true,completionId,onOpen:id=>open(source,id),onEdit:id=>edit(id),onState:(id,action)=>changeState(id,action)};
    if(window.tenantChakraCRM?.renderTasks)window.tenantChakraCRM.renderTasks(rendered,settings);
    else $(target).innerHTML=rendered.length?rendered.map(row=>`<div class="task-flow-row" data-task-open-surface="${esc(row.id)}"><div><button class="task-flow-open" data-task-flow-open="${esc(row.id)}">${esc(taskFeedTitle(row).label)}</button>${taskContactMarkup(row)}${taskFeedTitle(row).description?'<p data-task-description>'+esc(taskFeedTitle(row).description)+'</p>':''}${row.company_name?'<p class="task-feed-company" data-task-company-name>'+esc(row.company_name)+'</p>':''}<p class="sub">${esc(row.deal_title||'')} ${esc(row.responsible_name||'')}</p>${taskFeedDeadline(row)}</div><div>${taskPriorityMarkup(row)}${window.tenantCompanyPriorityBadge?.(row.new_companies)||''}<span class="badge">${esc(c[row.status])}</span>${source==='kommo'&&row.status==='open'&&sourceActions(source).complete===true?(completionId(row.id)!==null?`<button class="outline" data-task-complete="${esc(row.id)}">${esc(c.complete)}</button>`:`<p class="sub">${esc(c.unsafeComplete)}</p>`):''}</div></div>`).join(''):`<div class="empty">${esc(empty)}</div>`;
    if(!window.tenantChakraCRM?.renderTasks)bindFallbackTaskCards($(target),source);
    $(target).querySelectorAll('[data-task-flow-open]').forEach(button=>button.onclick=()=>open(source,button.dataset.taskFlowOpen));
    const counter=$(source==='native'?'nativeTaskCount':'kommoTaskCount');
    const showCount=state.page&&allowed();
    counter.textContent=showCount?(activeSource==='all'?c[source]+' · ':'')+c.compactCount.replace('{visible}',String(selected.length)).replace('{shown}',String(state.rows.length))+(state.page.has_more?' +':''):'';
    // Keep loaded-window details accessible without expanding the source header.
    counter.title=showCount?c.count.replace('{visible}',String(selected.length)).replace('{shown}',String(state.rows.length))+(state.page.has_more?' · '+c.more:'')+' · '+c.windowHint:'';
    if(counter.title)counter.setAttribute('aria-label',counter.title);else counter.removeAttribute('aria-label');
  }
  function render(){const c=text();$('taskSearch').placeholder=c.search;document.querySelectorAll('[data-task-flow-label]').forEach(node=>node.textContent=c[node.dataset.taskFlowLabel]||'');$('nativeTaskCreate').textContent='+ '+c.create;for(const option of $('taskStatus').options)option.textContent=c[option.value];for(const source of ['native','kommo'])renderSource(source);renderSourcePicker();}
  function moveStorageKey(source,id){const who=identity();return `task-deadline:${who.expected_tenant_id}:${who.expected_user_id}:${source}:${id}`;}
  function pendingMove(source,id){try{const value=JSON.parse(sessionStorage.getItem(moveStorageKey(source,id))||'null');return value&&uuid(value.request_id)&&value.task_id===id&&typeof value.due_at==='string'?value:null;}catch{return null;}}
  function applyMoveReceipt(result,command,scope){
    if(!current(scope))throw staleError();
    if(typeof result.source_revision!=='string'||!result.source_revision||result.state!=='confirmed'||result.source!=='kommo'||result.task_id!==command.task_id||result.request_id!==command.request_id||new Date(result.due_at).getTime()!==new Date(command.due_at).getTime())throw Object.assign(new Error('board_outcome_unknown'),{unknown:true});
    sessionStorage.removeItem(moveStorageKey('kommo',command.task_id));
    rows.kommo.rows=rows.kommo.rows.map(row=>row.id===command.task_id?{...row,due_at:result.due_at,source_revision:result.source_revision}:row);rows.kommo.phase='ready';renderSource('kommo');if(activeSource==='all')renderCombined();
  }
  async function moveKommoDue(task,due,scope){
    if(typeof task.source_revision!=='string'||!task.source_revision)throw new Error('board_sync_required');
    if(!due||new Date(due).getTime()<=Date.now())throw new Error('invalid_due');
    const command={request_id:crypto.randomUUID(),task_id:task.id,expected_due_at:task.due_at||null,due_at:due,source_revision:task.source_revision};
    const storage=moveStorageKey('kommo',task.id);
    // Save the original command before sending. An ambiguous response offers
    // read-only verification, never another PATCH under a fresh command ID.
    sessionStorage.setItem(storage,JSON.stringify(command));
    try{const result=await api('/api/platform/crm/tasks/reschedule',{method:'POST',scope,body:command});applyMoveReceipt(result,command,scope);return result;}
    catch(error){if(current(scope)&&!error.unknown&&!error.stale)sessionStorage.removeItem(storage);throw error;}
    finally{if(current(scope))renderSource('kommo');}
  }
  async function checkMove(source,id){
    const command=pendingMove(source,id),scope=capture();if(source!=='kommo'||!command||!allowed()||!sourceVisible(source))return;
    try{const result=await api('/api/platform/crm/tasks/reschedule?'+new URLSearchParams({request_id:command.request_id}),{scope});applyMoveReceipt(result,command,scope);const box=$('tasksFlowNotice');box.textContent='';box.classList.remove('show');}
    catch(error){if(current(scope)){if(error.keepRequest===false){sessionStorage.removeItem(moveStorageKey(source,id));renderSource(source);}const box=$('tasksFlowNotice');box.textContent=error.keepRequest===false?text().conflict:text().unknown;box.classList.add('show');}}
  }
  const movingTasks = new Set();
  async function moveDue(source,id,due){
    const scope=capture(),state=rows[source],lock=scope.key+':'+source+':'+id;
    const task=state?.rows.find(row=>row.id===id);
    if(!['native','kommo'].includes(source)||!sourceVisible(source)||!current(scope)||!visible()||!task||task.status!=='open'||(source==='kommo'? !retainedMoveAllowed(task)&&sourceActions(source).reschedule!==true : taskActions(source,task,sourceActions(source)).update!==true)||movingTasks.has(lock))throw new Error('task_forbidden');
    if(due!==null&&(typeof due!=='string'||Number.isNaN(new Date(due).getTime())))throw new Error('invalid_due');
    if(pendingMove(source,id))throw new Error('board_outcome_unknown');
    movingTasks.add(lock);
    // Keep cards and filters in place while saving. CAS prevents overwriting a
    // newer edit; never resubmit an ambiguous write automatically.
    ++state.serial;state.promise=null;
    try{
      if(source==='kommo'&&retainedMoveAllowed(task)){
        if(!due||new Date(due).getTime()<=Date.now())throw new Error('invalid_due');
        const receipt=await api('/api/platform/crm/tasks/offline-edit',{method:'POST',scope,body:{task_id:id,expected_revision:task.offline_edit_revision,due_at:due}});
        if(!current(scope))throw staleError();
        const saved=receipt.task;
        if(receipt.local_only!==true||!rowValid(source,saved)||saved.id!==id||!retainedMoveAllowed(saved)||new Date(saved.due_at).getTime()!==new Date(due).getTime())throw Object.assign(new Error('invalid_receipt'),{unknown:true});
        state.rows=state.rows.map(row=>row.id===id?{...row,...saved,source}:row);state.phase='ready';renderSource(source);if(activeSource==='all')renderCombined();saveFeedback();return;
      }
      if(source==='kommo'){await moveKommoDue(task,due,scope);if(current(scope))saveFeedback();return;}
      const result=await api('/api/platform/crm/native/tasks/'+encodeURIComponent(id),{method:'POST',scope,body:{action:'update',due_at:due,expected_updated_at:task.updated_at,...identity()}});
      const saved=result.task;
      if(!saved||saved.id!==id||!saved.updated_at||(due===null?saved.due_at!==null:new Date(saved.due_at).getTime()!==new Date(due).getTime()))throw Object.assign(new Error('invalid_receipt'),{unknown:true});
      if(current(scope)){state.rows=state.rows.map(row=>row.id===id?{...row,...saved,source}:row);state.phase='ready';renderSource(source);if(activeSource==='all')renderCombined();saveFeedback();}
    }catch(error){if(current(scope)){const box=$('tasksFlowNotice');box.textContent=error.unknown?text().unknown:error.status===409?text().conflict:text().writeDenied;box.classList.add('show');}throw error;}
    finally{movingTasks.delete(lock);}
  }
  async function refreshSource(source, {force=false, append=false, visit=false}={}) {
    if (!allowed() || !visible() || routeTarget()?.error) return;
    const scope = capture();
    if (preferenceRead) await preferenceRead;
    if (!current(scope) || !visible() || routeTarget()?.error) return;

    const state = rows[source], query = filters(), key = queryKey(query);
    const previous = state.query===key, offset = append ? state.page?.next_offset : 0;
    if (append && (!sourceVisible(source) || !previous || !Number.isSafeInteger(offset))) return;
    if (state.promise && !force) return state.promise;
    if (visit && previous && state.phase==='ready' && Date.now()-state.loadedAt<30000) return;
    const serial = ++state.serial;
    const requestCurrent = () => current(scope) && serial===state.serial && key===queryKey(filters());
    if (!state.page) {
      state.phase = 'loading';
      renderSource(source);
    }

    const promise = (async () => {
      try {
        const incoming = [];
        const target = !append && previous ? state.rows.length : 0;
        const recentQuery = {...query, order:'recent'};
        let page, next = offset;
        do {
          page = await read(source, next ? {...recentQuery, offset:next} : recentQuery, scope);
          if (!requestCurrent()) return;
          if (page.source!==source || !Array.isArray(page.tasks) ||
              !page.tasks.every(row => rowValid(source,row)) || !Array.isArray(page.sources)) {
            throw new Error('invalid_task_list');
          }
          incoming.push(...page.tasks);
          next = Number.isSafeInteger(page.next_offset) && page.next_offset>next ? page.next_offset : null;
        } while (next!==null && incoming.length<target);
        const merged = append ? [...state.rows, ...incoming] : incoming;
        state.search = query.search;
        state.query = key;
        state.rows = [...new Map(merged.map(row => [row.id, row])).values()];
        state.page = {...page, next_offset:next};
        state.loadedAt = Date.now();
        state.phase = 'ready';
      } catch (error) {
        if (!requestCurrent() || error.stale) return;
        const denied = error.status===401 || error.status===403;
        state.phase = denied ? 'forbidden' : state.page ? 'stale' : 'error';
        if (denied) {
          state.rows = [];
          state.page = null;
        }
        if (error.status===409) void proveAccess();
      } finally {
        if (current(scope) && serial===state.serial) {
          state.promise = null;
          enforcePrivateAccess();
          render();
          window.tenantTaskBridge?.render();
          window.tenantExternalTasks?.render();
          window.tenantTaskCompletion?.render();
        }
      }
    })();
    state.promise = promise;
    renderPager(source);
    return promise;
  }
  const refresh=()=>Promise.allSettled(['native','kommo'].map(source=>refreshSource(source)));
  const revisit=()=>Promise.allSettled(['native','kommo'].map(source=>refreshSource(source,{visit:true})));
  const start=()=>Promise.allSettled(['native','kommo'].map(source=>rows[source].phase==='idle'?refreshSource(source):rows[source].promise));
  function openCreateForActiveSource(){
    if(!canCreateFromFeed())return;
    if(creationSource()==='native')return window.tenantTaskBridge?.openCreate();
    return window.tenantExternalTasks?.open();
  }
  function hide(modal,focus=true){if(modal?.id==='taskFlowCard'){abortCardRead();resetCardTabs();}modal.classList.remove('show');if(focus&&allowed())(opener?.isConnected?opener:$('nativeTaskCreate'))?.focus();}
  function clearCardPrivate(){abortCardRead();resetCardTabs();for(const id of ['taskFlowCardTitle','taskFlowCardBody','taskFlowCardNotice','taskFlowCardActions'])$(id)?.replaceChildren();$('taskFlowCardNotice')?.classList.remove('show');}
  function clear(){dealOrigin=null;$('taskFlowCard')?.removeAttribute('data-task-deal-origin');preferenceSerial++;preferenceRead=null;statusSerial++;preferenceBusy=false;preferenceMessage='';epoch++;routeRevision++;cardRevision++;editorProofSerial++;editorPaused=false;card=null;for(const value of Object.values(rows)){value.serial++;value.rows=[];value.page=null;value.query=null;value.search='';value.phase='idle';value.promise=null;}$('taskFlowCard')?.classList.remove('show');clearCardPrivate();if(!proving||receiptContext!==`${profile?.member?.tenant_id}:${profile?.member?.telegram_id}`)$('taskSavedNotice').hidden=true;render();}
  const style=document.createElement('style');style.textContent='body .task-flow-modal[data-linked-context=true].show{z-index:10002}body #taskFlowCard[data-task-deal-origin].show{z-index:10030}#view-tasks [hidden],.task-flow-modal [hidden]{display:none!important}#view-tasks .top{flex-wrap:wrap}#view-tasks .task-source-panel{margin-top:0;min-width:0}#view-tasks .task-flow-row{display:flex;justify-content:space-between;gap:12px;padding:16px;border-bottom:1px solid var(--line)}#view-tasks .task-flow-row>div{min-width:0}.task-flow-row[data-task-open-surface]{cursor:pointer}.task-feed-client{color:var(--app-accent,#0284c7);font-weight:500}.task-feed-company{display:inline-block;max-width:100%;margin-block:3px 5px;padding:3px 9px;border:1px solid var(--app-line,var(--line));border-radius:7px;background:var(--app-raised,var(--paper));color:var(--app-ink,var(--ink));font-size:13px;font-weight:650;overflow-wrap:anywhere}#view-tasks .task-flow-row button{min-height:44px;overflow-wrap:anywhere}#view-tasks .task-flow-open{text-align:left;background:none;border:0;color:var(--ink);font:inherit;font-weight:700}#view-tasks input,#view-tasks select{min-height:44px;min-width:0;max-width:100%}.task-flow-modal .modal-card{max-width:680px;width:calc(100% - 24px);max-height:calc(100dvh - 24px);overflow:auto;box-sizing:border-box}.task-flow-modal button{min-height:44px;max-width:100%;white-space:normal}.task-flow-modal .modal-head{align-items:start}.task-flow-modal .modal-head h2{overflow-wrap:anywhere;min-width:0}.task-flow-modal .crm-modal-actions{display:flex;gap:10px;flex-wrap:wrap}.task-flow-modal p{overflow-wrap:anywhere}.task-flow-modal :focus-visible,#view-tasks :focus-visible{outline:3px solid #087c5c;outline-offset:3px}';document.head.append(style);
  // The rest of the controller uses only authorized exact-read responses.
  const targetParams=['task_source','task_id','task_tenant'];
  function routeTarget(){
    const url=new URL(location.href),bound=url.searchParams.getAll('task_tenant'),stored=history.state?.taskTenant;
    if(bound.length>1||bound.length===1&&(!uuid(bound[0])||bound[0].toLowerCase()!==String(profile?.member?.tenant_id).toLowerCase())||stored!==undefined&&(!uuid(stored)||stored.toLowerCase()!==String(profile?.member?.tenant_id).toLowerCase()))return {error:true};
    const sources=url.searchParams.getAll('task_source'),ids=url.searchParams.getAll('task_id');
    if(!sources.length&&!ids.length)return null;
    if(sources.length!==1||ids.length!==1||!['native','kommo'].includes(sources[0])||!taskId(sources[0],ids[0]))return {error:true};
    return {source:sources[0],id:taskId(sources[0],ids[0])};
  }
  function bindingNotice(on){const box=$('tasksFlowNotice');box.dataset.taskBindingError=String(on);box.textContent=on?text().binding:'';box.classList.toggle('show',on);if(on){const button=document.createElement('button');button.type='button';button.className='outline';button.textContent=text().refresh;button.onclick=()=>{clearTarget();bindingNotice(false);void route();void refresh();};box.append(button);}}
  function updateRoute(source,id,{push=true}={}){
    if(push)history.replaceState({...history.state,taskScroll:window.scrollY||0},'',location.href);
    const url=new URL(location.href);url.searchParams.set('view','tasks');url.searchParams.set('task_source',source);url.searchParams.set('task_id',id);url.searchParams.set('task_tenant',profile.member.tenant_id);
    url.searchParams.set('task_q',$('taskSearch').value);url.searchParams.set('task_status',$('taskStatus').value);
    const state={...history.state,view:'tasks',taskTenant:profile.member.tenant_id,taskScroll:window.scrollY||0};history[push?'pushState':'replaceState'](state,'',url);
  }
  function clearTarget(){if(new URL(location.href).searchParams.get('view')!=='tasks')return;const url=new URL(location.href);for(const name of targetParams)url.searchParams.delete(name);const next={...history.state};delete next.taskTenant;history.replaceState(next,'',url);}
  function ensureCard(){let modal=$('taskFlowCard');if(modal)return modal;modal=document.createElement('div');modal.id='taskFlowCard';modal.className='modal crm-modal task-flow-modal';modal.innerHTML='<section class="modal-card crm-modal-card" role="dialog" aria-modal="true" aria-labelledby="taskFlowCardTitle"><div class="modal-head"><div class="task-card-heading"><h2 id="taskFlowCardTitle"></h2><span id="taskFlowCardPriority" hidden></span></div><button type="button" class="close" data-task-card-close>×</button></div><div id="taskDetailTabs" class="task-detail-tabs" role="tablist" hidden></div><div id="taskAlternatePanel" role="tabpanel" hidden></div><div id="taskFlowCardNotice" class="notice" role="status"></div><div id="taskFlowCardBody"></div><div id="taskFlowCardActions" class="crm-modal-actions"></div></section>';document.body.append(modal);modal.querySelector('[data-task-card-close]').onclick=closeCard;return modal;}
  function activeRecordOrigin(){
    const button=document.activeElement,modal=button?.closest?.('#nativeEntityCard.show,#dealModal.show');
    if(!modal)return null;
    const view=modal.dataset.type,id=modal.dataset.id,rev=modal.dataset.revision,
      branch=button.closest('.deal-card-layout')||button.parentElement;
    return {button,current:()=>modal.classList.contains('show')&&branch?.isConnected&&modal.dataset.revision===rev&&modal.dataset.id===id,
      ...(view==='deal'?{dealSource:'native',dealId:id}:{})};
  }
  async function openFromLink(source,id){id=taskId(source,id);if(!allowed()||!id)return false;
    const context=activeRecordOrigin();if(context)return openFromDeal(source,id,context);if(!visible()){const origin=window.tenantTaskBridge?.origin();if(origin)history.replaceState({...history.state,taskOrigin:{...origin,tenant:profile.member.tenant_id,actor:String(profile.member.telegram_id)}},'',location.href);window.tenantTaskBridge?.hideOrigin();updateRoute(source,id);if(!window.tenantAppNavigate('tasks',false))return false;return true;}window.tenantTaskBridge?.hideOrigin();return open(source,id);}
  function attachDealOrigin(modal,origin){
    dealOrigin=origin||null;modal.toggleAttribute('data-task-deal-origin',Boolean(origin));
  }
  function openFromDeal(source,id,origin,reference=null){
    if(!origin?.current()||!origin.button?.isConnected)return false;
    return open(source,id,{push:false,origin,linkedFallback:reference});
  }
  async function archiveFromDeal(id,origin){
    if(await open('native',id,{push:false,origin}))await changeState(id,'archive');
  }
  function completionId(value,retained=false){
    const id=String(value??'');
    if(!/^[1-9]\d{0,18}$/.test(id)||id.length===19&&id>'9223372036854775807')return null;
    if(Number.isSafeInteger(Number(id)))return Number(id);
    return retained||sourceActions('kommo').local_completion===true?id:null;
  }
  function suspendForCompletion(id){
    if(card?.source!=='kommo'||card.id!==id||!$('taskFlowCard')?.classList.contains('show'))return null;
    const state=card;
    cardRevision++;resetCardTabs();$('taskFlowCard').classList.remove('show');
    const token={...capture(),source:'kommo',id,routeRevision,cardRevision,origin:dealOrigin};
    const valid=()=>card===state&&current(token)&&token.cardRevision===cardRevision&&token.routeRevision===routeRevision
      &&(!token.origin||token.origin.current());
    if(state.task.offline_completion_revision){
      token.mountDealStage=(host,locked)=>renderTaskDealStage(host,state,{isActive:valid,locked});
      token.selectedDealStage=()=>valid()?taskDealStageSelection(state):null;
    }
    return token;
  }
  function restoreAfterCompletion(token){if(token?.origin&&current(token)&&token.cardRevision===cardRevision&&token.origin.current())return openFromDeal(token.source,token.id,token.origin);const target=routeTarget();if(!token||!current(token)||!visible()||token.routeRevision!==routeRevision||token.cardRevision!==cardRevision||target?.source!==token.source||target?.id!==token.id)return false;return open(token.source,token.id,{push:false,revision:routeRevision});}
  function saveFeedback(fallback=''){
    if(!window.tenantCrmSaveFeedback?.saved)return fallback;
    window.tenantCrmSaveFeedback.saved();
    return '';
  }
  function operationMessage(message){receiptContext=`${profile?.member?.tenant_id}:${profile?.member?.telegram_id}`;const box=$('taskSavedNotice');box.textContent=message;box.hidden=false;box.classList.add('show');}
  function closeCard({force=false}={}){
    const value=card;
    if(value?.nativeSaving||value?.contactSaving||value?.saving||value?.stateSaving)return;
    const nativeDirty=nativeCardDirty(value)||value?.source==='native'&&!!taskDealStageSelection(value),kommoDirty=value?.source==='kommo'&&value.textDraft!==undefined&&value.textDraft!==cleanText(value.task?.text)&&!textUpdatePending(value.id);
    const offlineDirty=offlineTaskDirty(value)||value?.source==='kommo'&&!!taskDealStageSelection(value);
    if(!force&&(nativeDirty||kommoDirty||offlineDirty)){
      const currentCard=()=>card===value&&allowed()&&$('taskFlowCard')?.classList.contains('show');
      const ask=window.tenantUnsavedClose?.ask;
      if(ask){ask({current:currentCard,canSave:()=>nativeDirty?value.canSaveAndExit?.()===true:!!$('taskFlowCardActions').querySelector(offlineDirty?'[data-offline-task-save]:enabled':'[data-task-text-save]:enabled'),
        save:()=>nativeDirty?value.saveAndExit?.():offlineDirty?saveOfflineTask({closeAfter:true}):saveKommoText({closeAfter:true}),discard:()=>closeCard({force:true})});return;}
      if(!confirm(text().cancel+'?'))return;
    }
    cardRevision++;card=null;const modal=$('taskFlowCard'),origin=dealOrigin;
    if(modal){hide(modal,false);attachDealOrigin(modal,null);}
    if(origin){if(allowed()&&origin.current()&&origin.button?.isConnected)origin.button.focus();return;}
    clearTarget();if(allowed()){const currentButton=value?[...($(activeSource==='all'?'allTasksList':value.source==='native'?'nativeTasksList':'tasksList')||document.createDocumentFragment()).querySelectorAll('[data-task-flow-open]')].find(node=>node.dataset.taskFlowOpen===value.id):null;(currentButton||opener?.isConnected&&opener||$('nativeTaskCreate')).focus();}}
  const formStyle=document.createElement('style');formStyle.textContent=':is(#taskDetailTabs,#hotOrderTabs):not([hidden]){display:flex;align-items:stretch;gap:4px;overflow-x:auto;margin:0 0 16px;padding:0;border-bottom:1px solid var(--line)}:is(#taskDetailTabs,#hotOrderTabs) button{flex:0 0 auto;width:auto;min-height:50px;padding:0 10px;border:0;border-bottom:3px solid transparent;border-radius:0;background:transparent;box-shadow:none;color:var(--muted);font:inherit;font-size:15px;font-weight:500;white-space:nowrap}:is(#taskDetailTabs,#hotOrderTabs) button:hover{color:var(--ink)}:is(#taskDetailTabs,#hotOrderTabs) button[aria-selected=true]{border-bottom-color:#007fbd;color:#007fbd;font-weight:700}:is(#taskDetailTabs,#hotOrderTabs) button:focus-visible{outline:2px solid #007fbd;outline-offset:-4px}@media(max-width:639px){:is(#taskDetailTabs,#hotOrderTabs):not([hidden]){gap:2px;padding:0}:is(#taskDetailTabs,#hotOrderTabs) button{padding:0 8px;font-size:14px}}#taskFlowCard .crm-modal-card{width:min(680px,100%);box-sizing:border-box}[data-task-customer]{margin-bottom:14px}#taskFlowCard [data-task-customer-link]{display:block;color:var(--app-accent,#007fbd);text-decoration:underline;overflow-wrap:anywhere}#taskFlowCard .task-customer-linked{display:flex;gap:12px;align-items:center;justify-content:space-between}#taskFlowCard [data-task-contact-detach]{width:auto;flex:0 0 auto;min-height:32px;padding:0 4px;background:none;border:0;box-shadow:none;color:var(--app-accent,#007fbd);font:inherit;text-decoration:underline}#taskFlowCard .task-contact-search{position:relative}#taskFlowCard [data-task-contact-matches]:not([hidden]){display:grid;position:absolute;inset:calc(100% + 4px) auto auto 0;width:min(340px,100%);max-height:176px;overflow:auto;z-index:5;padding:5px;gap:2px;background:var(--card);border:1px solid var(--line);border-radius:9px;box-shadow:0 5px 18px #0002;font-size:13px}#taskFlowCard [data-task-contact-matches] button{font-size:13px;min-height:36px;text-align:start;justify-content:start;white-space:normal}.task-detail-fields,#taskFlowCardBody .meta.task-detail-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}.task-detail-field{min-width:0;margin:0;gap:7px;font-size:14px}.task-detail-field b,.task-detail-description b{display:block;font-size:14px;color:var(--muted);font-weight:400;margin-bottom:7px}.task-detail-field>div,#taskFlowCard .task-detail-field input,#taskFlowCard .task-detail-field select{min-width:0;max-width:100%;width:100%;box-sizing:border-box;min-height:44px;padding:11px 12px;border:1px solid var(--line);border-radius:9px;color:var(--ink);font:inherit;line-height:1.4}.task-detail-field>div{overflow-wrap:anywhere;background:var(--paper)}#taskFlowCard .task-detail-field input,#taskFlowCard .task-detail-field select{background:var(--card)}.task-detail-completion{margin-top:18px;padding-top:18px;border-top:1px solid var(--line)}.task-detail-completion button{width:100%;min-height:52px;border:0;border-radius:4px;background:#3dce91;color:#fff;font-size:16px;font-weight:400;text-transform:uppercase;box-shadow:none}.task-detail-completion button:disabled{opacity:.55}.task-detail-description{display:block;margin-top:18px}.task-detail-description textarea{width:100%;box-sizing:border-box;font:inherit;padding:12px;min-height:120px;border:1px solid var(--line);border-radius:9px;color:var(--ink);background:var(--card);resize:vertical}.task-detail-description,.task-detail-resolution{width:100%;box-sizing:border-box}.task-detail-description [data-task-description]{width:100%;min-height:120px}.task-detail-resolution{display:block;margin-top:14px}.task-detail-resolution textarea{display:block;width:100%;min-height:88px;box-sizing:border-box;resize:vertical}.task-detail-description [data-task-description][readonly]{background:var(--paper);cursor:default}@media(max-width:639px){.task-detail-fields,#taskFlowCardBody .meta.task-detail-fields{grid-template-columns:minmax(0,1fr)}}';document.head.append(formStyle);
  const saveStyle=document.createElement('style');saveStyle.textContent='.task-save-spinner{display:inline-block;width:15px;height:15px;border:2px solid currentColor;border-top-color:transparent;border-radius:50%;animation:task-save-spin .7s linear infinite;vertical-align:middle;margin-inline-end:7px}#taskFlowCardActions [data-task-card-archive]{order:-1;margin-inline-end:auto}#taskFlowCard #taskFlowCardActions:not([hidden]):has([data-offline-task-save]){flex-shrink:0;padding-block-end:12px}#taskFlowCard .task-detail-completion-native{display:flex;justify-content:center;margin:8px 0 2px;padding-top:0;border-top:0;gap:0}#taskFlowCard .task-detail-completion-native button{width:auto;min-width:192px;min-height:42px;padding:0 16px;border-radius:10px;background:transparent;color:#0078b8;font:inherit;font-weight:650;text-transform:none}#taskFlowCard .task-detail-completion-native button:not(:disabled):hover{background:#ceeaf8}#taskFlowCard[data-task-save-handoff],#taskFlowCard[data-task-save-handoff] .modal-card{animation:none!important;transition:none!important}@keyframes task-save-spin{to{transform:rotate(360deg)}}';document.head.append(saveStyle);
  function taskSaveLabel(button,title,busy){
    button.textContent=title;button.setAttribute('aria-busy',String(busy));
    if(busy){const spinner=document.createElement('span');spinner.className='task-save-spinner';spinner.setAttribute('aria-hidden','true');button.prepend(spinner);}
  }
  const completionStyle=document.createElement('style');
  completionStyle.textContent='#nativeTaskCompletionDialog{position:fixed;inset:0;margin:auto;width:min(420px,calc(100% - 32px));max-height:calc(100dvh - 32px);box-sizing:border-box;padding:20px;border:1px solid var(--line);border-radius:14px;background:var(--card);color:var(--ink);box-shadow:0 16px 45px #0004;overflow:auto}#nativeTaskCompletionDialog::backdrop{background:#0005}#nativeTaskCompletionDialog h2{margin:0 0 14px;font-size:18px}#nativeTaskCompletionDialog textarea,#nativeTaskCompletionDialog select{margin:0 0 12px;box-sizing:border-box;width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink);font:inherit}#nativeTaskCompletionDialog textarea{min-height:100px;resize:vertical}#nativeTaskCompletionDialog .crm-modal-actions{display:flex;justify-content:flex-end;gap:8px;margin:8px 0 0}#nativeTaskCompletionDialog .crm-modal-actions button{min-height:44px;width:auto}';
  document.head.append(completionStyle);
  const formLabels=()=>({ru:{contact:'Клиент',phone:'Телефон клиента',body:'Описание задачи',save:'Сохранить',saving:'Сохраняем…'},az:{contact:'Müştəri adı',phone:'Müştəri telefonu',body:'Tapşırığın mətni',save:'Yadda saxla',saving:'Saxlanılır…'},en:{contact:'Customer',phone:'Customer phone',body:'Task description',save:'Save',saving:'Saving…'}}[window.tenantI18n?.language]||{contact:'Müştəri adı',phone:'Müştəri telefonu',body:'Tapşırığın mətni',save:'Yadda saxla',saving:'Saxlanılır…'});
  function textUpdateKey(id){const who=identity();return `kommo-task-text:${who.expected_tenant_id}:${who.expected_user_id}:${id}`;}
  function textUpdatePending(id){try{return JSON.parse(sessionStorage.getItem(textUpdateKey(id))||'null');}catch{return null;}}
  const editUnconfirmed=()=>({ru:'Не удалось подтвердить изменение задачи. Проверьте её текущую версию.',az:'Tapşırığın dəyişikliyi təsdiqlənmədi. Cari versiyanı yoxlayın.',en:'The task update could not be confirmed. Check the current version.'})[window.tenantI18n?.language]||'Tapşırığın dəyişikliyi təsdiqlənmədi. Cari versiyanı yoxlayın.';
  async function saveKommoText({closeAfter=false}={}){
    const value=card,scope=capture(),input=$('kommoTaskText');if(!value||value.source!=='kommo'||!input||value.saving||value.actions?.edit_text!==true)return;
    const row=value.task,storage=textUpdateKey(row.id);if(row.status!=='open'||!row.source_revision)return;let command=textUpdatePending(row.id),checking=!!command;
    if(!command){const content=input.value.trim();command={request_id:crypto.randomUUID(),task_id:row.id,source_revision:row.source_revision,expected_text:row.text||'',text:content};try{sessionStorage.setItem(storage,JSON.stringify(command));}catch{ $('taskFlowCardNotice').textContent=text().unknown;$('taskFlowCardNotice').classList.add('show');return;}}
    value.saving=true;value.textDraft=input.value;let saved=false;renderCard();
    try{const result=await api('/api/platform/crm/tasks/update'+(checking?'?'+new URLSearchParams({request_id:command.request_id}):''),{scope,method:checking?'GET':'POST',...(checking?{}:{body:command})});
      if(!current(scope)||card!==value)return;
      if(result.state!=='confirmed'||result.source!=='kommo'||result.task_id!==command.task_id||result.request_id!==command.request_id||result.text!==command.text||typeof result.source_revision!=='string'||typeof result.task_text!=='string')throw Object.assign(new Error('board_outcome_unknown'),{unknown:true});
      sessionStorage.removeItem(storage);value.task={...row,text:result.task_text,source_revision:result.source_revision};value.textDraft=result.text;rows.kommo.rows=rows.kommo.rows.map(item=>item.id===row.id?{...item,text:result.task_text,source_revision:result.source_revision}:item);renderSource('kommo');value.message=saveFeedback(text().saved+text()[row.status]);saved=true;
    }catch(error){if(!current(scope)||card!==value)return;if(!checking&&!error.unknown||error.keepRequest===false)sessionStorage.removeItem(storage);value.message=error.unknown||checking&&error.keepRequest!==false?editUnconfirmed():text().conflict;value.needsRefresh=!textUpdatePending(row.id);}
    finally{if(current(scope)&&card===value){value.saving=false;if(saved&&closeAfter)closeCard({force:true});else renderCard();}}
  }
  const localDue=value=>{const d=new Date(value);return value&&!Number.isNaN(d.getTime())?new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16):'';};

  const offlineTaskCopy=()=>({
    ru:{save:'Сохранить в CRM',hint:'Изменения сохраняются только в CRM.',conflict:'Не удалось подтвердить сохранение. Проверьте текущую версию задачи перед повтором.'},
    en:{save:'Save in CRM',hint:'Changes are saved only in CRM.',conflict:'The save could not be confirmed. Check the current task before retrying.'},
    az:{save:'CRM-də saxla',hint:'Dəyişikliklər yalnız CRM-də saxlanılır.',conflict:'Saxlama təsdiqlənmədi. Yenidən cəhd etməzdən əvvəl tapşırığı yoxlayın.'}
  })[window.tenantI18n?.language]||{save:'CRM-də saxla',hint:'Dəyişikliklər yalnız CRM-də saxlanılır.',conflict:'Tapşırığı yenidən yoxlayın.'};
  function offlineTaskWritable(value){
    return value?.source==='kommo'&&value.task?.status==='open'&&/^[a-f0-9]{64}$/.test(value.task.offline_edit_revision||'');
  }
  function offlineTaskFields(row){
    return {text:cleanText(row?.text),due:localDue(row?.due_at),priority:nativePriorities.includes(row?.priority)?row.priority:''};
  }
  function offlineTaskDirty(value){
    if(!value?.offlineDraft)return false;
    const before=offlineTaskFields(value.task);
    return Object.keys(before).some(k=>before[k]!==value.offlineDraft[k]);
  }
  function offlineUnlinkRevision(value,relation){
    const version=value?.task?.offline_unlink?.[relation];
    return value?.source==='kommo'&&/^[a-f0-9]{64}$/.test(version||'')?version:null;
  }
  async function unlinkOfflineTask(value,relation){
    const expected_revision=offlineUnlinkRevision(value,relation),scope=capture();
    if(!expected_revision||value.saving||value.contactSaving||value.needsRefresh||card!==value)return;
    const old=value.task,task_id=String(old.id);
    value.saving=true;value.message='';renderCard();
    try{
      const result=await api('/api/platform/crm/tasks/offline-unlink',{method:'POST',scope,body:{task_id,expected_revision,relation,...identity()}});
      if(!current(scope)||card!==value)return;
      const task=result.task;
      if(result.local_only!==true||result.unlinked!==relation||!rowValid('kommo',task)||task.id!==task_id
          ||offlineUnlinkRevision({source:'kommo',task},relation))throw Error('invalid_offline_unlink_receipt');
      value.task=task;
      if(relation==='contact'){value.contactTerm='';value.focusContact=activeTaskTab==='details';}
      rows.kommo.rows=rows.kommo.rows.map(item=>String(item.id)===task_id?task:item);
      renderSource('kommo');if(activeSource==='all')renderCombined();
      window.tenantCrmSaveFeedback?.saved();
    }catch{
      if(current(scope)&&card===value){value.message=offlineTaskCopy().conflict;value.needsRefresh=true;}
    }finally{
      if(current(scope)&&card===value){value.saving=false;renderCard();}
    }
  }
  async function saveOfflineTask({closeAfter=false}={}){
    const value=card,scope=capture();
    const selection=taskDealStageSelection(value);
    if(!offlineTaskWritable(value)||value.saving||value.needsRefresh||(!offlineTaskDirty(value)&&!selection))return;
    const row=value.task,draft=value.offlineDraft;
    const due=draft.due?new Date(draft.due===localDue(row.due_at)?row.due_at:draft.due):null;
    if(!draft.text.trim()||due&&!Number.isFinite(due.getTime()))return;
    const command={task_id:String(row.id),expected_revision:row.offline_edit_revision,text:draft.text.trim(),due_at:due?due.toISOString():null,priority:draft.priority||null,...(selection?{linked_deal_stage:selection}:{})};
    value.saving=true;value.message='';renderCard();let saved=false;
    try{
      const result=await api('/api/platform/crm/tasks/offline-edit',{method:'POST',scope,body:command});
      if(!current(scope)||card!==value)return;
      const updated=result.task;
      if(result.local_only!==true||!taskDealStageReceipt(updated,selection)||!rowValid('kommo',updated)||updated.id!==command.task_id||updated.text!==command.text||
          (updated.priority||null)!==command.priority||
          (updated.due_at?new Date(updated.due_at).getTime():null)!==(due?due.getTime():null))throw Error('invalid_offline_task_receipt');
      value.task={...row,...updated,offline_edit_revision:updated.offline_edit_revision||''};
      value.offlineDraft=null;value.needsRefresh=false;
      if(selection){value.linkedDealStage=undefined;value.linkedDealStageDraft=null;}
      rows.kommo.rows=rows.kommo.rows.map(item=>String(item.id)===command.task_id?{...item,...value.task}:item);
      renderSource('kommo');if(activeSource==='all')renderCombined();
      value.message=saveFeedback(text().saved+text()[row.status]);saved=true;
    }catch{
      if(current(scope)&&card===value){value.message=offlineTaskCopy().conflict;value.needsRefresh=true;}
    }finally{
      if(current(scope)&&card===value){value.saving=false;if(saved&&closeAfter)closeCard({force:true});else renderCard();}
    }
  }
  async function saveCardDue(){
    const value=card,scope=capture(),input=$('kommoTaskDue');
    if(!value||value.source!=='kommo'||value.saving||value.actions?.reschedule!==true||value.task.status!=='open')return;
    const row=value.task,pending=pendingMove('kommo',row.id);
    let due;
    if(!pending){if(!input?.value||!input.reportValidity())return;due=new Date(input.value).toISOString();if(new Date(due).getTime()<=Date.now()){input.setCustomValidity(text().unavailable);input.reportValidity();return;}if(new Date(due).getTime()===new Date(row.due_at).getTime())return;}
    value.saving=true;renderCard();
    try{
      if(pending){const result=await api('/api/platform/crm/tasks/reschedule?'+new URLSearchParams({request_id:pending.request_id}),{scope});applyMoveReceipt(result,pending,scope);due=result.due_at;value.task={...row,due_at:due,source_revision:result.source_revision};}
      else {const result=await moveKommoDue(row,due,scope);if(!current(scope)||card!==value)return;value.task={...row,due_at:result.due_at,source_revision:result.source_revision};}
      if(current(scope)&&card===value)value.message=saveFeedback(text().saved+text()[row.status]);
    }catch(error){if(current(scope)&&card===value){if(error.keepRequest===false)sessionStorage.removeItem(moveStorageKey('kommo',row.id));value.message=error.unknown||pending&&error.keepRequest!==false?text().unknown:text().conflict;value.needsRefresh=!pendingMove('kommo',row.id);}}
    finally{if(current(scope)&&card===value){value.saving=false;renderCard();}}
  }
  const contextCopy={
    ru:{back:'Назад',readOnly:'Только просмотр',earlier:'Ранее',noDeal:'Без сделки',priority:'Приоритет',low:'Низкий',normal:'Обычный',high:'Высокий',urgent:'Срочный',reason:'Причина создания',resolution:'Результат выполнения',company:'Компания',contact:'Клиент',case:'Открыть обращение',dialog:'Открыть диалог',deal:'Открыть сделку',createDeal:'Создать сделку',author:'Автор'},
    az:{back:'Geri',readOnly:'Yalnız baxış',earlier:'Əvvəlki',noDeal:'Sövdələşməsiz',priority:'Prioritet',low:'Aşağı',normal:'Adi',high:'Yüksək',urgent:'Təcili',reason:'Yaradılma səbəbi',resolution:'İcra nəticəsi',company:'Şirkət',contact:'Müştəri',case:'Müraciəti aç',dialog:'Dialoqu aç',deal:'Sövdələşməni aç',createDeal:'Sövdələşmə yarat',author:'Müəllif'},
    en:{back:'Back',readOnly:'Read only',earlier:'Earlier',noDeal:'No lead',priority:'Priority',low:'Low',normal:'Normal',high:'High',urgent:'Urgent',reason:'Reason for creation',resolution:'Completion result',company:'Company',contact:'Customer',case:'Open case',dialog:'Open conversation',deal:'Open lead',createDeal:'Create lead',author:'Author'}
  };
  const contextLabels=()=>contextCopy[window.tenantI18n?.language]||contextCopy.az;
  const nativePath='/api/platform/crm/native/tasks';
  function linkedPath(id,params){
    return nativePath+(id?'/'+encodeURIComponent(id):'')+'?'+new URLSearchParams({...identity(),...params});
  }
  const readLinkedTasks=source=>api(linkedPath(null,{linked_from:JSON.stringify(source)}));
  async function showContextTask(doc,isCurrent,signal){
    if(signal.aborted||!isCurrent()||doc.kind!=='task'||!taskId('native',doc.id))return;
    const modal=ensureCard(),serial=++cardRevision;
    resetCardTabs();opener=document.activeElement;
    card={source:'native',id:doc.id,task:doc,actions:{},linked:true};
    modal.dataset.linkedContext='true';modal.classList.add('show');
    $('taskFlowCardNotice').classList.remove('show');
    renderCard();modal.querySelector('[data-task-card-close]').focus();
    signal.addEventListener('abort',()=>{if(cardRevision===serial)closeCard();},{once:true});
    if(doc.native_card_available!==true||!allowed())return;
    const scope=capture();
    try{
      const data=await read('native',{task_id:doc.id},scope);
      if(signal.aborted||!isCurrent()||!current(scope)||serial!==cardRevision||!modal.classList.contains('show'))return;
      const access=data.sources?.find(item=>item.source==='native');
      if(access?.view!==true||data.source!=='native'||!rowValid('native',data.task)||data.task.id!==doc.id)return;
      card={source:'native',id:doc.id,task:data.task,actions:taskActions('native',data.task,access)};
      renderCard();
    }catch{
      // The independently authorized contextual projection remains readable.
    }
  }
  async function openLinkedTask(id,source,origin=null){
    origin=origin||activeRecordOrigin();
    if(!taskId('native',id)||!allowed())return false;
    const scope=capture(),serial=++cardRevision,modal=ensureCard(),controller=beginCardRead();
    resetCardTabs();opener=document.activeElement;card=null;attachDealOrigin(modal,origin);
    $('taskFlowCardTitle').textContent=text().loading;
    $('taskFlowCardBody').replaceChildren();$('taskFlowCardActions').replaceChildren();
    modal.dataset.linkedContext='true';modal.classList.add('show');
    try{
      const response=await api(linkedPath(id,{linked_from:JSON.stringify(source)}),{scope,signal:controller.signal});
      if(!current(scope)||serial!==cardRevision||origin&&!origin.current())return false;
      if(!rowValid('native',response.task)||response.task.id!==id)throw Error('invalid_task');
      card={source:'native',id,task:response.task,actions:{},linked:true};
      renderCard();modal.querySelector('[data-task-card-close]').focus();return true;
    }catch{
      if(!controller.signal.aborted&&current(scope)&&serial===cardRevision)$('taskFlowCardTitle').textContent=text().unavailable;
      return false;
    }finally{finishCardRead(controller);}
  }

  function openLinkedDocument(task,kind){
    const previous=card,scope=capture(),serial=++cardRevision,modal=ensureCard();
    const body=$('taskFlowCardBody'),footer=$('taskFlowCardActions'),labels=contextLabels(),c=text();
    const title=$('taskFlowCardTitle');
    resetCardTabs();card=null;title.textContent=c.loading;body.replaceChildren();footer.replaceChildren();
    modal.classList.add('show');
    const back=document.createElement('button');back.type='button';back.className='outline';
    back.textContent=labels.back;back.onclick=()=>{
      if(!current(scope)||serial!==cardRevision)return;
      cardRevision++;card=previous;renderCard();
    };
    footer.append(back);
    const load=async(before)=>{
      if(!current(scope)||serial!==cardRevision)return;
      try{
        const params={linked_kind:kind,...(before?{before}:{})};
        if(kind==='dialog'&&task.related_dialog?.provider==='tiktok')params.provider='tiktok';
        const {document:value}=await api(linkedPath(task.id,params),{scope});
        if(!current(scope)||serial!==cardRevision||value?.kind!==kind)return;
        title.textContent=value.title||labels[kind];
        const section=document.createElement('section');section.className='task-linked-document';
        if(kind==='dialog'){
          for(const item of value.messages){
            const message=document.createElement('article');message.className='operator-message';
            const header=document.createElement('small');header.textContent=[item.author_name,date(item.at)].filter(Boolean).join(' · ');
            const content=document.createElement('div');content.textContent=item.body||item.message_type||'';
            message.append(header,content);
            if(typeof item.attachment_url==='string'&&item.attachment_url.startsWith('/api/platform/crm/chat/attachment?')){
              const link=document.createElement('a');link.href=item.attachment_url;link.target='_blank';link.rel='noopener';
              link.textContent=({ru:'Открыть вложение',az:'Qoşmanı aç',en:'Open attachment'})[window.tenantI18n?.language]||'Qoşmanı aç';
              message.append(link);
            }
            section.append(message);
          }
        }else{
          for(const key of ['status','priority','responsible_name','created_at','description','employee_request','phone','email']){
            if(!value[key])continue;
            const field=document.createElement('p');field.textContent=key==='created_at'?date(value[key]):value[key];
            section.append(field);
          }
        }
        body.prepend(section);
        if(!before){
          const access=document.createElement('p');access.className='sub';access.textContent=labels.readOnly;
          body.prepend(access);
        }
        const older=footer.querySelector('[data-task-linked-older]');older?.remove();
        if(value.next_before){
          const button=document.createElement('button');button.type='button';button.className='outline';
          button.dataset.taskLinkedOlder='';button.textContent=labels.earlier;
          button.onclick=()=>{button.disabled=true;void load(value.next_before);};footer.prepend(button);
        }
      }catch{
        if(current(scope)&&serial===cardRevision)title.textContent=c.unavailable;
      }
    };
    void load();
  }

  function renderRelated(host,tasks,source){
    const rows=Array.isArray(tasks)?tasks.filter(task=>uuid(task.id)&&typeof task.text==='string'):[];
    if(!rows.length)return;
    const section=document.createElement('section'),title=document.createElement('h3');
    title.textContent=text().title;section.append(title);
    for(const task of rows){
      const button=document.createElement('button');button.type='button';button.className='outline';
      button.textContent=task.text;
      button.onclick=()=>void(source?openLinkedTask(task.id,source):openFromLink('native',task.id));
      section.append(button);
    }
    host.append(section);
  }
  const salesTaskCopy={
    ru:{title:'Передача в отдел продаж',product:'Продукт',business:'Тип бизнеса',request:'Что запросил клиент',phone:'Телефон для связи',missing:'Номер не указан',customer_supplied:'Номер предоставил клиент, не подтверждён',confirmed:'Подтверждённый номер',callback:'Обратный звонок',consultation:'Консультация',demo:'Демонстрация',interest:'Интерес к продукту'},
    az:{title:'Satış şöbəsinə yönləndirmə',product:'Məhsul',business:'Biznes növü',request:'Müştərinin istəyi',phone:'Əlaqə nömrəsi',missing:'Nömrə göstərilməyib',customer_supplied:'Müştərinin verdiyi nömrə, təsdiqlənməyib',confirmed:'Təsdiqlənmiş nömrə',callback:'Geri zəng',consultation:'Məsləhət',demo:'Nümayiş',interest:'Məhsula maraq'},
    en:{title:'Sales handoff',product:'Product',business:'Business type',request:'Customer request',phone:'Callback number',missing:'No number supplied',customer_supplied:'Supplied by the customer, not confirmed',confirmed:'Confirmed number',callback:'Callback',consultation:'Consultation',demo:'Demo',interest:'Product interest'}
  };
  const salesOutcomeLabels={
    ru:{label:'Результат',choose:'Выберите результат (необязательно)',contacted:'Связались',no_answer:'Нет ответа',interested:'Клиент заинтересован',callback:'Нужно перезвонить',demo:'Договорились о демонстрации',declined:'Клиент отказался',deal_linked:'Сделка привязана'},
    az:{label:'Nəticə',choose:'Nəticə seçin (istəyə görə)',contacted:'Əlaqə saxlanıldı',no_answer:'Cavab yoxdur',interested:'Müştəri maraqlanır',callback:'Geri zəng etmək lazımdır',demo:'Nümayiş razılaşdırıldı',declined:'Müştəri imtina etdi',deal_linked:'Sövdələşmə əlaqələndirildi'},
    en:{label:'Outcome',choose:'Choose an outcome (optional)',contacted:'Contacted',no_answer:'No answer',interested:'Interested',callback:'Callback needed',demo:'Demo agreed',declined:'Declined',deal_linked:'Lead linked'}
  };
  const salesOutcomeCodes=new Set(['contacted','no_answer','interested','callback','demo','declined','deal_linked']);
  const salesOutcomes=()=>salesOutcomeLabels[window.tenantI18n?.language]||salesOutcomeLabels.az;
  function salesOptions(state){
    const row=state?.task;
    return state?.source==='native'&&!state.linked&&state.actions?.complete===true&&row?.status==='open'
      &&row.sales_handoff&&Array.isArray(row.sales_outcome_options)
      ? [...new Set(row.sales_outcome_options.filter(value=>salesOutcomeCodes.has(value)))]:[];
  }
  function renderSalesOutcomeChoice(host,state){
    const choices=salesOptions(state);if(!choices.length)return;
    const c=salesOutcomes(),label=document.createElement('label'),caption=document.createElement('b'),select=document.createElement('select');
    label.className='task-detail-field';label.style.display='block';
    caption.textContent=c.label;select.id='nativeTaskSalesOutcome';select.style.maxWidth='100%';
    select.append(new Option(c.choose,''));
    for(const code of choices)select.append(new Option(c[code],code));
    select.value=choices.includes(state.salesOutcomeDraft)?state.salesOutcomeDraft:'';
    select.disabled=state.stateSaving===true;
    select.onchange=()=>{if(card===state&&!state.stateSaving)state.salesOutcomeDraft=select.value;};
    label.append(caption,select);host.append(label);
  }
  function renderSalesTask(host,details){
    if(!details||typeof details!=='object'||Array.isArray(details))return;
    const c=salesTaskCopy[window.tenantI18n?.language]||salesTaskCopy.az;
    const section=document.createElement('section'),title=document.createElement('h3'),fields=document.createElement('div');
    section.dataset.taskSalesHandoff='';title.textContent=c.title;fields.className='task-detail-fields';
    const add=(label,value)=>{
      const item=document.createElement('div'),caption=document.createElement('b'),content=document.createElement('div');
      item.className='task-detail-field';caption.textContent=label;content.textContent=value;
      item.append(caption,content);fields.append(item);return content;
    };
    for(const [key,label] of [['product','product'],['business_type','business']]){
      if(typeof details[key]==='string'&&details[key].trim())add(c[label],details[key]);
    }
    if(['callback','consultation','demo','interest'].includes(details.contact_request))add(c.request,c[details.contact_request]);
    const state=['customer_supplied','confirmed'].includes(details.phone_state)?details.phone_state:'missing';
    const phone=state!=='missing'&&typeof details.phone==='string'?details.phone.trim():'';
    const field=add(c.phone,phone?'':c.missing);
    field.dataset.taskSalesPhone='';
    if(phone){
      if(/^\+[1-9]\d{7,14}$/.test(phone)){
        const link=document.createElement('a');link.href='tel:'+phone;link.textContent=phone;field.append(link);
      }else field.append(document.createTextNode(phone));
      const note=document.createElement('small');note.style.display='block';note.textContent=c[state];field.append(note);
    }
    section.append(title,fields);host.append(section);
  }
  const salesDealLabels={
    ru:{open:'Привязать сделку',choose:'Выберите существующую сделку',link:'Привязать',create:'Создать сделку',empty:'Подходящая сделка недоступна.',stale:'Не удалось обновить связь. Откройте задачу заново.'},
    az:{open:'Sövdələşmə bağla',choose:'Mövcud sövdələşməni seçin',link:'Bağla',create:'Sövdələşmə yarat',empty:'Uyğun sövdələşmə əlçatan deyil.',stale:'Əlaqəni yeniləmək olmadı. Tapşırığı yenidən açın.'},
    en:{open:'Link a lead',choose:'Select an existing lead',link:'Link',create:'Create lead',empty:'No eligible lead is available.',stale:'Could not update the link. Reopen the task.'}
  };
  async function showSalesDealOptions(host,trigger){
    const snapshot=card,row=snapshot?.task,scope=capture();
    if(!row||snapshot.linked||snapshot.stateSaving||snapshot.actions?.update!==true||!host.isConnected)return;
    const valid=()=>current(scope)&&card===snapshot&&host.isConnected&&visible();
    const c=salesDealLabels[window.tenantI18n?.language]||salesDealLabels.az;
    const path='/api/platform/crm/native/tasks/'+encodeURIComponent(row.id);
    trigger.disabled=true;
    host.textContent=text().loading;
    try{
      const data=await api(path+'?'+new URLSearchParams({...identity(),sales_deals:'1'}),{scope});
      if(!valid())return;
      if(!data.task_version||data.task_version!==row.updated_at||!Array.isArray(data.choices)||data.choices.length>50)
        throw Error('invalid_sales_deal_options');
      host.replaceChildren();
      const button=(label)=>{const b=document.createElement('button');b.className='outline';b.type='button';b.textContent=label;return b;};
      if(data.choices.length){
        const label=document.createElement('label'),caption=document.createElement('span'),select=document.createElement('select'),link=button(c.link);
        label.className='task-detail-field';caption.textContent=c.choose;
        select.style.maxWidth='100%';select.append(new Option(c.choose,''));
        for(const deal of data.choices){
          if(!taskId('native',deal?.id)||typeof deal.title!=='string')throw Error('invalid_sales_deal');
          select.append(new Option(cleanText(deal.title),deal.id));
        }
        link.disabled=true;
        select.onchange=()=>{link.disabled=!select.value;};
        link.onclick=async()=>{
          if(!valid()||!select.value||snapshot.stateSaving)return;
          const selected=select.value;select.disabled=true;link.disabled=true;trigger.disabled=true;
          try{
            const saved=await api(path,{method:'POST',scope,body:{action:'link_sales_deal',deal_id:selected,
              expected_updated_at:data.task_version,...identity()}});
            if(!valid())return;
            if(saved.deal_id!==selected||!saved.task_version)throw Error('invalid_sales_deal_receipt');
            await open('native',row.id,{push:false});
          }catch{if(valid())host.textContent=c.stale;}
          finally{if(valid())trigger.disabled=false;}
        };
        label.append(caption,select);host.append(label,link);
      }else host.textContent=c.empty;
    }catch{if(valid())host.textContent=c.stale;}
    finally{if(valid())trigger.disabled=false;}
  }

  const tabWords=()=>({
    ru:{details:'Данные задачи',dialog:'Диалог',company:'Компания',phone:'Телефон клиента',customer:'Имя клиента',done:'Данные клиента сохранены.',retry:'Не удалось сохранить данные клиента.'},
    az:{details:'Tapşırığın məlumatları',dialog:'Dialoq',company:'Şirkət',phone:'Müştəri telefonu',customer:'Müştəri adı',done:'Müştəri məlumatları saxlanıldı.',retry:'Müştəri məlumatları saxlanılmadı.'},
    en:{details:'Task details',dialog:'Conversation',company:'Company',phone:'Customer phone',customer:'Customer name',done:'Customer details saved.',retry:'Could not save customer details.'}
  }[window.tenantI18n?.language]||{
    details:'Tapşırığın məlumatları',dialog:'Dialoq',company:'Şirkət',phone:'Müştəri telefonu',customer:'Müştəri adı',done:'Müştəri məlumatları saxlanıldı.',retry:'Müştəri məlumatları saxlanılmadı.'
  });
  let mountedTaskTab=null, activeTaskTab='details', taskTabOwner=null;
  function releaseTaskTab() {
    const mounted=mountedTaskTab;mountedTaskTab=null;
    if(mounted?.release)mounted.release();else mounted?.destroy?.();
  }
  function resetCardTabs({keepCompletion=false}={}){
    if(!keepCompletion)closeNativeCompletion();
    const priority=$('taskFlowCardPriority');if(!keepCompletion&&priority){priority.replaceChildren();priority.hidden=true;}
    taskTabOwner=null;activeTaskTab='details';releaseTaskTab();
    $('taskFlowCard')?.removeAttribute('data-task-dialog-active');
    for(const id of ['taskDetailTabs','taskAlternatePanel']){const node=$(id);if(node){node.hidden=true;node.replaceChildren();}}
    for(const id of ['taskFlowCardBody','taskFlowCardActions'])if($(id))$(id).hidden=false;
  }
  function renderCardTabs(){
    const nav=$('taskDetailTabs'),host=$('taskAlternatePanel');
    if(!nav||!host||!card?.task)return;
    const keys=['details'];
    if(window.tenantTaskDialogTab)keys.push('dialog');
    if(window.tenantTaskCompanyTab)keys.push('company');
    if(keys.length===1){resetCardTabs({keepCompletion:true});return;}
    if(taskTabOwner!==card){resetCardTabs({keepCompletion:true});taskTabOwner=card;}
    nav.hidden=false;
    if(!nav.childElementCount){
      for(const key of keys){
        const b=document.createElement('button');b.type='button';b.className='outline';b.id='task-detail-tab-'+key;
        b.dataset.taskDetailTab=key;b.setAttribute('role','tab');
        b.setAttribute('aria-controls',key==='details'?'taskFlowCardBody':'taskAlternatePanel');
        b.onclick=()=>selectTaskTab(key);
        b.onkeydown=event=>{
          const here=keys.indexOf(key),next=event.key==='Home'?0:event.key==='End'?keys.length-1:
            event.key==='ArrowRight'?(here+1)%keys.length:event.key==='ArrowLeft'?(here+keys.length-1)%keys.length:-1;
          if(next<0)return;
          event.preventDefault();selectTaskTab(keys[next]);$('task-detail-tab-'+keys[next])?.focus();
        };
        nav.append(b);
      }
    }
    const words=tabWords();
    for(const b of nav.children){const key=b.dataset.taskDetailTab;b.textContent=words[key];b.setAttribute('aria-selected',String(key===activeTaskTab));b.tabIndex=key===activeTaskTab?0:-1;}
    const body=$('taskFlowCardBody');body.setAttribute('role','tabpanel');body.setAttribute('aria-labelledby','task-detail-tab-details');
    body.hidden=activeTaskTab!=='details';$('taskFlowCardActions').hidden=body.hidden;host.hidden=!body.hidden;
    $('taskFlowCard').toggleAttribute('data-task-dialog-active',activeTaskTab==='dialog');
  }
  const taskDialogCustomerKey=row=>{
    const current=Object.hasOwn(row||{},'related_contact')?row.related_contact?.id
      :Object.hasOwn(row||{},'contact_id')?row.contact_id:row?.contact_card_id;
    return JSON.stringify([current||'',row?.customer_phone||row?.contact_card_phone||row?.contact_phone||'']);
  };
  let displayedTaskDialogCustomer='';
  function selectTaskTab(key,refresh=false){
    if(!card?.task||taskTabOwner!==card||key===activeTaskTab&&!refresh||!allowed())return;
    activeTaskTab=key;releaseTaskTab();renderCardTabs();
    const host=$('taskAlternatePanel');host.replaceChildren();
    if(key==='details')return;
    host.setAttribute('aria-labelledby','task-detail-tab-'+key);
    const value=card,scope=capture(),serial=cardRevision;
    const isCurrent=()=>current(scope)&&card===value&&taskTabOwner===value&&serial===cardRevision&&activeTaskTab===key&&$('taskFlowCard')?.classList.contains('show');
    const scopedApi=(path,options={})=>api(path,{...options,scope});
    const openFull=(route=value.task.related_dialog)=>{
      if(!isCurrent()||!route)return;
      hide($('taskFlowCard'),false);
      window.tenantAppNavigate?.('dialogs',true);
      return window.tenantOperator?.openDialog(route,false,'',{replaceHistoryEntry:true});
    };
    if(key==='dialog'){
      displayedTaskDialogCustomer=taskDialogCustomerKey(value.task);
      mountedTaskTab=window.tenantTaskDialogTab.mount(host,{source:value.source,row:value.task,isCurrent,api:scopedApi,scope,member:profile.member,openFull});
    }
    else {
      const workspace=document.createElement('div');host.append(workspace);
      mountedTaskTab=window.tenantTaskCompanyTab.mount(workspace,{source:value.source,row:value.task,scope,isCurrent,onSaved:receipt=>{
        if(!isCurrent()||!receipt||typeof receipt!=='object')return;
        if(typeof receipt.company_name==='string'||receipt.company_name===null){value.task={...value.task,operator_company_name:receipt.company_name};renderCard();void refreshSavedRow(value.source,value.task.id);}
      }});
      if(value.source==='native'&&value.task.related_company){
        const link=document.createElement('button');link.type='button';link.className='outline';
        link.textContent=({ru:'Открыть карточку компании',az:'Şirkət kartını aç',en:'Open company card'}[window.tenantI18n?.language]||'Şirkət kartını aç');
        link.onclick=()=>{
          if(!isCurrent())return;
          if(value.task.related_company.ordinary_read===false)return openLinkedDocument(value.task,'company');
          hide($('taskFlowCard'),false);
          return window.tenantTaskBridge?.restoreOrigin('company',value.task.related_company.id);
        };
        host.append(link);
      }
    }
  }
  const taskContactLabels=()=>({
    ru:{detach:'Открепить',hint:'Имя или номер клиента',loading:'Ищем клиента…',empty:'Клиенты не найдены',error:'Не удалось загрузить клиентов'},
    az:{detach:'Ayır',hint:'Müştərinin adı və ya nömrəsi',loading:'Müştəri axtarılır…',empty:'Müştəri tapılmadı',error:'Müştərilər yüklənmədi'},
    en:{detach:'Unlink',hint:'Customer name or phone number',loading:'Searching…',empty:'No customers found',error:'Could not load customers'}
  }[window.tenantI18n?.language]||{detach:'Ayır',hint:'Müştərinin adı və ya nömrəsi',loading:'Müştəri axtarılır…',empty:'Müştəri tapılmadı',error:'Müştərilər yüklənmədi'});
  const retainedCustomerRevision=value=>value?.source==='kommo'&&!value.task?.source_revision&&
    /^[a-f0-9]{64}$/.test(value.task?.offline_customer_revision||'')?value.task.offline_customer_revision:null;
  const taskContactWritable=value=>nativeCardWritable(value)||value?.source==='kommo'&&!value.linked&&
    (Boolean(retainedCustomerRevision(value)&&!value.needsRefresh)||value.task?.can_link_customer===true&&/^[a-f0-9]{64}$/.test(value.task.customer_revision||''));
  async function changeTaskContact(value,contactId){
    if(card!==value||!taskContactWritable(value)||value.nativeConflict||value.contactSaving||value.nativeSaving||value.saving||value.stateSaving||!allowed())return;
    const scope=capture(),serial=cardRevision,row=value.task,external=value.source==='kommo',retained=retainedCustomerRevision(value);
    if(retained&&(!uuid(contactId)||value.needsRefresh))return;
    const valid=()=>current(scope)&&card===value&&serial===cardRevision;
    value.contactSaving=true;value.message='';renderCard();
    try{
      if(retained){
        const {task}=await api('/api/platform/crm/tasks/customer',{method:'PUT',scope,body:{
          action:'set_retained_contact',source:'kommo',task_id:row.id,contact_id:contactId,expected_customer_revision:retained}});
        if(!valid())return;
        if(!rowValid('kommo',task)||task.id!==row.id||task.related_contact?.id!==contactId||
          !retainedCustomerRevision({...value,task})||typeof task.customer_name!=='string'||typeof task.customer_phone!=='string'){
          throw Object.assign(Error('invalid_retained_contact_receipt'),{unknown:true});
        }
        value.task=task;
      }else if(external){
        const {task}=await api('/api/platform/crm/tasks/customer',{method:'PUT',scope,body:{
          action:'set_contact',source:'kommo',task_id:row.id,contact_id:contactId,expected_customer_revision:row.customer_revision}});
        if(!valid())return;
        if(task?.id!==row.id||task.contact_id!==contactId||!/^[a-f0-9]{64}$/.test(task.customer_revision||'')||
          typeof task.customer_name!=='string'||typeof task.customer_phone!=='string'||
          (contactId===null?task.related_contact!==null:task.related_contact?.id!==contactId)){
          throw Object.assign(Error('invalid_contact_receipt'),{unknown:true});
        }
        value.task={...row,...task,contact_card_id:contactId,has_local_customer_link:Boolean(contactId),
          contact_name:task.customer_name,phone:task.customer_phone,contact_card_phone:task.customer_phone};
      }else{
        const data=await api('/api/platform/crm/native/tasks/'+encodeURIComponent(row.id),{method:'POST',scope,body:{
          action:'set_contact',contact_id:contactId,expected_updated_at:row.updated_at,
          expected_tenant_id:scope.expected_tenant_id,expected_user_id:scope.expected_user_id}});
        if(!valid())return;
        const contact=data.contact;
        if(data.task_id!==row.id||!Number.isFinite(Date.parse(data.updated_at))||
          (contactId===null?contact!==null:contact?.id!==contactId||typeof contact.display_name!=='string')){
          throw Object.assign(Error('invalid_contact_receipt'),{unknown:true});
        }
        value.task={...value.task,updated_at:data.updated_at,contact_id:contactId,
          related_contact:contact?{id:contact.id,name:contact.display_name,ordinary_read:true}:null,
          contact_name:contact?.display_name||'',customer_name:contact?.display_name||'',
          phone:contact?.phone||'',customer_phone:contact?.phone||''};
      }
      value.contactTerm='';
      if(activeTaskTab==='details')value.focusContact=contactId===null;
      window.tenantCrmSaveFeedback?.saved(contactId===null?'taskContactDetached':'taskContactAttached');
      void refreshSavedRow(value.source,value.task.id);
    }catch(error){
      if(!valid())return;
      const conflict=['task_conflict','task_customer_changed'].includes(error.code);
      value.message=conflict?text().conflict:error.unknown?text().unknown:text().writeDenied;
      if(conflict||error.unknown){
        if(retained)value.needsRefresh=true;
        else value.nativeConflict=true;
      }
      if(error.status===403||error.status===404&&error.code!=='task_contact_unavailable')void proveAccess();
    }finally{
      value.contactSaving=false;
      if(valid())renderCard();
    }
  }
  function renderCustomer(body,value){
    const row=value.task,contact=row.related_contact,label=contextLabels().contact,labels=taskContactLabels();
    const name=row.customer_name??row.contact_name??contact?.name??'';
    const phone=row.customer_phone??row.phone??row.contact_phone??contact?.phone??'';
    const group=document.createElement('div');group.dataset.taskCustomer='';group.className='task-detail-field';
    const title=document.createElement('b');title.textContent=label;group.append(title);
    const writable=taskContactWritable(value),busy=Boolean(value.nativeSaving||value.saving||value.contactSaving||value.stateSaving||value.nativeConflict);
    const localDetach=offlineUnlinkRevision(value,'contact'),retained=retainedCustomerRevision(value);
    function addDetach(display){
      display.classList.add('task-customer-linked');
      const detach=document.createElement('button');detach.type='button';detach.dataset.taskContactDetach='';
      detach.textContent=labels.detach;detach.disabled=busy||Boolean(localDetach&&value.needsRefresh);
      detach.onclick=()=>void (localDetach?unlinkOfflineTask(value,'contact'):changeTaskContact(value,null));
      display.append(detach);
    }
    if(uuid(contact?.id)){
      const display=document.createElement('div'),link=document.createElement('a');
      link.href='#nativeEntityCard';link.dataset.taskCustomerLink='';link.textContent=[name,phone].filter(Boolean).join(' · ')||label;
      link.onclick=event=>{
        event.preventDefault();
        if(card!==value||card.task!==row||!allowed()||value.nativeSaving||value.saving||value.stateSaving||value.contactSaving)return;
        if(contact.ordinary_read===false&&nativeCardDirty(value)&&!confirm(text().cancel+'?'))return;
        if(contact.ordinary_read===false)return void openLinkedDocument(row,'contact');
        const scope=capture(),serial=cardRevision;
        const isCurrent=()=>card===value&&current(scope)&&cardRevision===serial&&$('taskFlowCard')?.classList.contains('show')&&value.task.related_contact?.id===contact.id;
        void window.tenantContactsDirectory?.openNative(contact.id,{push:false,isCurrent,editOnOpen:true,returnToOrigin:true,onEdited:updated=>{
          if(!isCurrent()||updated.id!==contact.id)return;
          value.task={...value.task,customer_name:updated.display_name,contact_name:updated.display_name,customer_phone:updated.phone||'',phone:updated.phone||'',contact_card_phone:updated.phone||'',related_contact:{...contact,name:updated.display_name}};
          renderCard();void refreshSavedRow(value.source,value.task.id);
        }});
      };
      display.append(link);
      if(writable||localDetach)addDetach(display);
      group.append(display);
    }else if(writable){
      const wrap=document.createElement('section');wrap.className='task-contact-search';
      const input=document.createElement('input');input.type='search';input.maxLength=100;input.autocomplete='off';
      input.dataset.taskContactSearch='';input.placeholder=labels.hint;input.setAttribute('aria-label',labels.hint);
      input.disabled=busy;input.value=value.contactTerm??phone??'';
      const results=document.createElement('section');results.dataset.taskContactMatches='';results.hidden=true;
      wrap.append(input,results);
      const display=document.createElement('div');
      display.append(wrap);group.append(display);
      const scope=capture();
      let timer,search=0;
      const currentField=()=>card===value&&card.task===row&&current(scope)&&input.isConnected&&!input.disabled&&activeTaskTab==='details';
      input.oninput=()=>{
        clearTimeout(timer);const ticket=++search,query=input.value.trim(),number=/^[+0-9() .\-]+$/.test(query)?query.replace(/[^0-9]/g,''):'';value.contactTerm=input.value;
        results.hidden=true;results.replaceChildren();
        if(number?number.length<4||number.length>18:(query.match(/\p{L}/gu)?.length||0)<2||query.split(/\s+/).length>5)return;
        timer=setTimeout(async()=>{
          if(!currentField()||ticket!==search)return;
          results.hidden=false;results.textContent=labels.loading;
          try{
            const external=value.source==='kommo';
            const endpoint=external?'/api/platform/crm/tasks/customer':'/api/platform/crm/native/tasks';
            const data=await api(endpoint+'?'+new URLSearchParams({...external&&{source:'kommo'},...retained&&{retained_revision:retained},task_id:row.id,customer_search:query}),{scope});
            if(!currentField()||ticket!==search)return;
            if(!Array.isArray(data.customers))throw Error('invalid_customers');
            results.replaceChildren();
            for(const candidate of data.customers){
              if(!uuid(candidate?.id)||typeof candidate.display_name!=='string'||typeof candidate.phone!=='string')continue;
              const option=document.createElement('button');option.type='button';option.className='outline';
              option.textContent=[candidate.display_name,candidate.phone].filter(Boolean).join(' · ');
              option.onclick=()=>{if(currentField()&&ticket===search)void changeTaskContact(value,candidate.id);};
              results.append(option);
            }
            if(!results.children.length)results.textContent=labels.empty;
          }catch{if(currentField()&&ticket===search)results.textContent=labels.error;}
        },250);
      };
      input.onkeydown=event=>{
        if(event.key==='ArrowDown'&&results.querySelector('button')){event.preventDefault();results.querySelector('button').focus();}
      };
      if(!retained)queueMicrotask(()=>{
        if(!currentField())return;
        window.tenantContactsDirectory?.mountCreatePicker?.(input,{
          isCurrent:()=>card===value&&current(scope)&&activeTaskTab==='details'&&taskContactWritable(value),
          onSaved:customer=>{if(uuid(customer?.id))void changeTaskContact(value,customer.id);}
        });
      });
      if(value.source==='kommo'&&((!retained&&(name||phone||row.has_local_customer_link))||localDetach)){
        wrap.style.flex='1';
        wrap.style.minWidth='0';
        input.style.width='100%';
        addDetach(display);
      }
      if(value.focusContact){value.focusContact=false;queueMicrotask(()=>{if(currentField())input.focus();});}
    }else{
      const display=document.createElement('div');display.textContent=[name,phone].filter(Boolean).join(' · ')||text().none;if(localDetach)addDetach(display);group.append(display);
    }
    body.prepend(group);
  }
  const nativePriorities=['low','normal','high','urgent'];
  function nativeCardDraft(row){
    return {text:cleanText(row.text),due:localDue(row.due_at),priority:row.priority||'normal',assignee:String(row.responsible_id??'')};
  }
  function nativeCardWritable(value){
    return value?.source==='native'&&!value.linked&&value.actions?.update===true&&Boolean(value.task?.updated_at);
  }
  function nativeCardDirty(value){
    if(!value?.nativeDraft||!value.task)return false;
    const base=nativeCardDraft(value.task);
    return Object.keys(base).some(key=>base[key]!==value.nativeDraft[key]);
  }

  const linkedDealStageCopy=()=>({
    ru:{label:'Этап сделки',loading:'Загружаю текущий этап…',unavailable:'Не удалось загрузить этап'},
    en:{label:'Lead stage',loading:'Loading current stage…',unavailable:'Could not load the stage'},
    az:{label:'Sövdələşmə mərhələsi',loading:'Cari mərhələ yüklənir…',unavailable:'Mərhələni yükləmək mümkün olmadı'}
  }[window.tenantI18n?.language]||{label:'Sövdələşmə mərhələsi',loading:'Cari mərhələ yüklənir…',unavailable:'Mərhələni yükləmək mümkün olmadı'});
  function stageDealReference(value){
    const row=value?.task;
    const link=row?.task_deal_binding;
    if(link?.linked)return link.link||null;
    const native=String(row?.deal_id||row?.related_deal_id||'');
    if(value?.source==='native'&&uuid(native))return {source:'native',id:native};
    const retained=String(row?.related_kommo_deal_id||row?.kommo_lead_id||'');
    return /^[1-9][0-9]{0,18}$/.test(retained)?{source:'kommo',id:retained}:null;
  }
  function taskDealStageSelection(value){
    const base=value?.linkedDealStage, stage=value?.linkedDealStageDraft,ref=stageDealReference(value);
    if(!base?.can_move||base.deal_id!==ref?.id||(base.deal_source||'native')!==ref?.source||!stage||
       stage===base.stage_id||!base.stages.some(row=>row.stage_id===stage))return null;
    return {deal_id:base.deal_id,pipeline_id:base.pipeline_id,stage_id:stage,expected_updated_at:base.updated_at,
            ...(ref.source==='kommo'?{deal_source:'kommo'}:{})};
  }
  function taskDealStageReceipt(result,selection){
    if(!selection)return true;
    const got=result?.deal_stage_change;
    return got?.deal_id===selection.deal_id&&got.pipeline_id===selection.pipeline_id&&got.stage_id===selection.stage_id;
  }
  function renderTaskDealStage(body,value,{isActive=()=>true,locked=()=>false,onChange=null}={}){
    const ref=stageDealReference(value);
    if(!ref||value.linked||value.source==='kommo'&&kommoArchiveOnline())return;
    const dealId=ref.id;
    const scope=capture(),slot=document.createElement('label'),caption=document.createElement('b');
    const words=linkedDealStageCopy();
    slot.className='task-detail-field';slot.dataset.taskLinkedDealStage='';
    caption.textContent=words.label;
    const relation=body.querySelector('[data-task-deal-binding]');
    const position=body.querySelector('[data-task-stage-position]');
    if(position)position.replaceWith(slot);else if(relation)relation.after(slot);else body.append(slot);
    const valid=()=>{const latest=stageDealReference(value);return card===value&&current(scope)&&isActive()&&latest?.id===dealId&&latest?.source===ref.source;};
    const paint=()=>{
      if(!slot.isConnected||!valid())return;
      const data=value.linkedDealStage;
      if(data===null){slot.hidden=true;return;}
      slot.hidden=false;slot.replaceChildren(caption);
      if(!data||!data.can_move||!data.stages.length){
        const status=document.createElement('span');status.setAttribute('role','status');
        status.textContent=data?.stage_name|| (value.linkedDealStageError?words.unavailable:words.loading);
        slot.append(status);return;
      }
      const select=document.createElement('select');select.setAttribute('aria-label',words.label);
      select.add(new Option(data.stage_name,data.stage_id));
      for(const row of data.stages)if(row.stage_id!==data.stage_id)select.add(new Option(row.name,row.stage_id));
      select.value=value.linkedDealStageDraft||data.stage_id;
      select.disabled=!!(locked()||value.nativeSaving||value.stateSaving||value.contactSaving||value.nativeConflict||value.saving||value.needsRefresh);
      select.onchange=()=>{if(!valid()||select.disabled||locked())return;
        value.linkedDealStageDraft=select.value===data.stage_id?null:select.value;
        onChange?.(select.value);
        value.syncLinkedDealStageSave?.();
      };
      slot.append(select);
    };
    paint();
    if(value.linkedDealStage!==undefined)return;
    if(!value.linkedDealStageRequest){
      const native=value.source==='native',path=native?'/api/platform/crm/native/tasks/'+encodeURIComponent(value.id):'/api/platform/crm/tasks/deal-binding';
      const params={...identity(),linked_deal_stage:'1',...(native?{}:{source:'kommo',flow:'1',task_id:value.id})};
      value.linkedDealStageRequest=api(path+'?'+new URLSearchParams(params),{scope}).then(response=>{
        if(!valid())return;
        const data=response.deal_stage;
        if(data===null){value.linkedDealStage=null;return;}
        if(!data||data.deal_id!==dealId||(data.deal_source||'native')!==ref.source||typeof data.pipeline_id!=='string'||typeof data.stage_id!=='string'||
           typeof data.stage_name!=='string'||typeof data.updated_at!=='string'||typeof data.can_move!=='boolean'||
           !Array.isArray(data.stages)||!data.stages.every(row=>typeof row?.stage_id==='string'&&typeof row?.name==='string')){
          value.linkedDealStageError=true;return;
        }
        value.linkedDealStage=data;
      }).catch(()=>{if(valid())value.linkedDealStageError=true;}).finally(()=>{value.linkedDealStageRequest=null;});
    }
    value.linkedDealStageRequest.then(paint);
  }
  function renderNativeCardEditor(body,value,description,footer){
    const row=value.task,scope=capture(),serial=cardRevision,c=text(),labels=formLabels();
    const valid=()=>typeof document!=='undefined'&&body.isConnected&&card===value&&serial===cardRevision&&current(scope)&&nativeCardWritable(value);
    const draft=value.nativeDraft||=nativeCardDraft(row);
    const assignee=body.querySelector('[data-native-card-assignee]');
    const priority=body.querySelector('[data-native-card-priority]');
    const due=body.querySelector('[data-native-card-due]');
    const field=description.querySelector('textarea');
    field.required=true;field.maxLength=3500;field.value=draft.text;
    due.value=draft.due;priority.value=draft.priority;
    const save=document.createElement('button');save.type='button';save.className='primary';save.dataset.nativeCardSave='';
    taskSaveLabel(save,value.nativeSaving?labels.saving:labels.save,value.nativeSaving===true);footer.prepend(save);
    const readAgain=document.createElement('button');readAgain.type='button';readAgain.className='outline';
    readAgain.dataset.nativeCardReload='';readAgain.textContent=c.readAgain;footer.append(readAgain);
    function sync(){
      if(!valid())return;
      const blocked=Boolean(value.nativeSaving||value.contactSaving||value.nativeConflict||value.nativeOptionsError||value.stateSaving);
      const members=value.nativeMembers;
      if(members&&!assignee.dataset.loaded){assignee.dataset.loaded='1';assignee.replaceChildren(new Option(c.none,''),...members.map(m=>{const option=new Option(m.display_name,String(m.telegram_id));option.disabled=m.assignable===false;return option;}));assignee.value=draft.assignee;}
      else if(!assignee.options.length)assignee.add(new Option(row.responsible_name||c.none,draft.assignee));
      field.readOnly=blocked;due.readOnly=blocked;priority.disabled=blocked;assignee.disabled=blocked||!members;
      save.disabled=blocked||!members?.some(m=>m.assignable!==false&&String(m.telegram_id)===draft.assignee)||(!nativeCardDirty(value)&&!taskDealStageSelection(value))||!draft.text.trim();
      readAgain.hidden=!value.nativeConflict&&!value.nativeOptionsError;
    }
    field.oninput=()=>{draft.text=field.value;sync()};
    due.oninput=()=>{draft.due=due.value;sync()};
    priority.onchange=()=>{draft.priority=priority.value;sync()};
    assignee.onchange=()=>{draft.assignee=assignee.value;sync()};
    readAgain.onclick=()=>{
      if(!valid()||value.nativeSaving)return;
      if(value.nativeConflict){if(!nativeCardDirty(value)||confirm(c.cancel+'?'))void open('native',row.id,{push:false});}
      else {value.nativeOptionsError=false;value.nativeMembers=null;value.message='';renderCard();}
    };
    sync();
    if(!value.nativeMembers&&!value.nativeOptionsError){
      if(!value.nativeOptionsRequest){
        const query=new URLSearchParams({options:'1',standalone:'1',task_id:row.id});
        if(row.deal_id)query.set('deal_id',row.deal_id);
        value.nativeOptionsRequest=api('/api/platform/crm/native/tasks?'+query,{scope}).then(options=>{
          if(!valid())return;
          const a=options.assignment;
          const actor=String(profile?.member?.telegram_id);
          if(a?.status!=='ready'||!['tenant','self','manager'].includes(a.scope)||!['active_tasks_view_update','active_tasks_assignment'].includes(a.criterion)||
            (options.selected_deal_id??null)!==(row.deal_id??null)||!Array.isArray(options.members)||!options.members.length||
            !options.members.every(m=>m&&typeof m.display_name==='string'&&(/^[1-9]\d*$/.test(String(m.telegram_id))||
                profile?.capabilities?.moderation_reviewer===true&&profile?.member?.role==='owner'&&String(m.telegram_id)===actor&&/^-[1-9]\d*$/.test(actor))&&
                (a.scope!=='self'||String(m.telegram_id)===actor)))throw Error('invalid_options');
          value.nativeMembers=options.members;
        }).catch(error=>{
          if(!valid())return;
          value.nativeOptionsError=true;value.message=c.writeDenied;
          if([403,404].includes(error.status))void proveAccess();
        }).finally(()=>{if(valid()){value.nativeOptionsRequest=null;if(field.isConnected){if(value.nativeOptionsError){const box=$('taskFlowCardNotice');box.textContent=value.message;box.classList.add('show');}sync();}else renderCard();}});
      }
    }
    const saveEdits=async(closeAfter=false)=>{
      if(!valid()||save.disabled||!field.reportValidity()||!due.reportValidity())return;
      let saved=false;
      const selection=taskDealStageSelection(value);
      const sent={text:draft.text,responsible_id:draft.assignee,due_at:draft.due===localDue(row.due_at)?row.due_at??null:draft.due?new Date(draft.due).toISOString():null,priority:draft.priority,...(selection?{linked_deal_stage:selection}:{})};
      value.nativeSaving=true;value.message='';taskSaveLabel(save,labels.saving,true);sync();
      try{
        const task=await saveNative(row.id,sent,row.updated_at);
        if(!valid())return;
        value.task={...value.task,...task,source:'native'};value.nativeDraft=null;
        if(selection){value.linkedDealStage=undefined;value.linkedDealStageDraft=null;}
        value.actions=taskActions('native',task,value.actions);value.message=saveFeedback(c.saved+c[task.status]);
        if(closeAfter)void refreshSavedRow('native',task.id);else confirmed('native',task);saved=true;
      }catch(error){
        if(!valid())return;
        value.nativeConflict=true;
        value.message=error.code==='task_conflict'?c.conflict:error.unknown?editUnconfirmed():c.writeDenied;
        if([403,404].includes(error.status)||error.status===409&&error.code!=='task_conflict')void proveAccess();
      }finally{value.nativeSaving=false;if(valid()&&saved&&closeAfter)closeCard({force:true});else if(card===value&&current(scope))renderCard();}
    };
    value.syncLinkedDealStageSave=sync;
    save.onclick=()=>void saveEdits();value.saveAndExit=()=>saveEdits(true);value.canSaveAndExit=()=>valid()&&!save.disabled;
  }
  let nativeCompletion=null;
  function closeNativeCompletion({restoreFocus=false}={}){
    const popup=nativeCompletion;if(!popup)return;
    nativeCompletion=null;popup.state.completing=false;
    if(popup.dialog.open&&typeof popup.dialog.close==='function')popup.dialog.close();
    popup.dialog.remove();
    if(restoreFocus&&card===popup.state&&current(popup.scope)&&$('taskFlowCard')?.classList.contains('show')){
      popup.state.linkedDealStageDraft=popup.initialStageDraft;
      const editor=$('taskFlowCard').querySelector('[data-task-linked-deal-stage] select');
      if(editor&&popup.state.linkedDealStage)editor.value=popup.initialStageDraft||popup.state.linkedDealStage.stage_id;
      popup.state.syncLinkedDealStageSave?.();
      $('taskFlowCard').querySelector('[data-task-card-state]')?.focus();
    }
  }
  function openNativeCompletion(state){
    if(nativeCompletion||card!==state||!allowed()||state.task.status!=='open'||state.actions?.complete!==true)return;
    const scope=capture(),labels=contextLabels(),words=text(),dialog=document.createElement('dialog');
    const valid=()=>nativeCompletion?.state===state&&card===state&&current(scope);
    dialog.id='nativeTaskCompletionDialog';dialog.setAttribute('aria-modal','true');
    dialog.setAttribute('aria-labelledby','nativeTaskCompletionTitle');
    const title=document.createElement('h2');title.id='nativeTaskCompletionTitle';title.textContent=labels.resolution;
    const form=document.createElement('form'),status=document.createElement('p');status.className='notice';status.setAttribute('role','status');
    renderSalesOutcomeChoice(form,state);
    const result=document.createElement('textarea');result.maxLength=3500;result.id='nativeTaskResolution';
    result.placeholder=labels.resolution;result.setAttribute('aria-label',labels.resolution);
    result.value=state.resolutionDraft||'';result.oninput=()=>{if(valid())state.resolutionDraft=result.value;};
    const actions=document.createElement('div');actions.className='crm-modal-actions';
    const cancel=document.createElement('button');cancel.type='button';cancel.className='outline';cancel.dataset.taskCancelComplete='';
    cancel.textContent=words.cancel;cancel.onclick=()=>{if(valid()&&!state.stateSaving)closeNativeCompletion({restoreFocus:true});};
    const submit=document.createElement('button');submit.type='submit';submit.className='primary';submit.dataset.nativeCompleteConfirm='';
    submit.textContent=words.complete;actions.append(cancel,submit);
    form.append(result,status,actions);dialog.append(title,form);
    form.onsubmit=event=>{event.preventDefault();if(valid()&&!state.stateSaving&&!state.completionError)void changeState(state.id,'complete');};
    dialog.addEventListener('cancel',event=>{event.preventDefault();if(valid()&&!state.stateSaving)closeNativeCompletion({restoreFocus:true});});
    nativeCompletion={dialog,scope,state,submit,cancel,status,initialStageDraft:state.linkedDealStageDraft};state.completing=true;
    document.body.append(dialog);
    const stageSlot=document.createElement('div');form.insertBefore(stageSlot,result);
    renderTaskDealStage(stageSlot,state,{isActive:valid,locked:()=>!!state.completionError,onChange:stage=>{
      const editor=$('taskFlowCard')?.querySelector('[data-task-linked-deal-stage] select');
      if(editor)editor.value=stage;
    }});
    if(typeof dialog.showModal==='function')dialog.showModal();else dialog.setAttribute('open','');
    if(state.completionError)showNativeCompletionError(state,state.completionError);
    result.focus();
  }
  function showNativeCompletionError(state,message){
    const popup=nativeCompletion;if(popup?.state!==state)return;
    popup.status.textContent=message;popup.status.classList.add('show');popup.cancel.disabled=false;
    const button=popup.submit;button.type='button';button.disabled=false;button.textContent=text().readAgain;
    button.onclick=()=>{if(nativeCompletion===popup&&card===state&&current(popup.scope)){
      closeNativeCompletion();void open('native',state.id,{push:false});
    }};
  }
  const taskDealAlignment=document.createElement('style');
  taskDealAlignment.textContent=`
    #taskFlowCard #taskFlowCardBody :is(.task-detail-fields-offline,.task-detail-fields:has(>[data-task-deal-binding])){align-items:start!important}
    #taskFlowCard #taskFlowCardBody :is(.task-detail-fields-offline,.task-detail-fields:has(>[data-task-deal-binding]))>:is(label.task-detail-field,[data-task-deal-binding],.task-detail-fields-offline>div.task-detail-field){
      display:flex!important;flex-direction:column!important;justify-content:flex-start!important;align-self:start!important;gap:0!important;margin:0!important;padding:0!important
    }
    #taskFlowCard #taskFlowCardBody :is(.task-detail-fields-offline,.task-detail-fields:has(>[data-task-deal-binding]))>:is(label.task-detail-field,[data-task-deal-binding],.task-detail-fields-offline>div.task-detail-field)>b{
      display:block!important;margin:0 0 7px!important;padding:0!important;line-height:20px!important
    }
    #taskFlowCard #taskFlowCardBody [data-task-overdue]{color:var(--app-danger,var(--danger,#b42318))}
    #taskFlowCard #taskFlowCardBody :is([data-task-deal-search],[data-native-card-priority],#offlineTaskDue,#offlineTaskPriority){margin-block:0!important;box-sizing:border-box!important;height:44px!important;min-height:44px!important}
    #taskFlowCard #taskFlowCardBody [data-task-deal-binding]>.task-deal-binding-empty{margin:0!important;padding:0!important;border:0!important;min-height:0!important}
  `;
  document.head.append(taskDealAlignment);
  const descriptionFocus=document.createElement('style');
  descriptionFocus.textContent=`
    #taskFlowCard #taskFlowCardBody textarea[data-task-description]:is(:focus,:focus-visible){
      border:1px solid var(--app-accent,#1378bf)!important;outline:0!important;box-shadow:none!important;
    }
  `;
  document.head.append(descriptionFocus);
  document.addEventListener('pointerdown',event=>{
    const field=$('taskFlowCard')?.querySelector('[data-task-deal-binding] .task-deal-binding-empty');
    if(field&&!field.contains(event.target))field.dispatchEvent(new Event('task-deal-search-close'));
  },true);
  // Ship presentation with the picker, including previews that retain the old app shell.
  const taskDealStyle=document.createElement('style');
  taskDealStyle.textContent=`
 #taskFlowCardBody [data-task-deal-binding]>.task-deal-binding{display:flex;align-items:center;justify-content:space-between;gap:8px;min-height:44px;width:100%;box-sizing:border-box;padding:3px 10px 3px 13px;border:1px solid var(--line);border-radius:10px;background:var(--paper);position:relative}
 #taskFlowCardBody .task-deal-binding a{color:var(--app-accent,#007fbd);text-decoration:none;overflow-wrap:anywhere}
 #taskFlowCardBody .task-deal-binding a:hover{text-decoration:underline}
 #taskFlowCardBody .task-deal-binding button{min-height:28px;padding:4px 8px}
 #taskFlowCardBody .task-deal-binding .task-deal-detach{color:var(--app-accent,#007fbd);background:transparent;border:0;box-shadow:none;font:inherit;min-height:40px}
 #taskFlowCardBody .task-deal-binding .task-deal-detach:hover:enabled{text-decoration:underline}
 #taskFlowCardBody .task-deal-binding .task-deal-detach:focus-visible{outline:2px solid currentColor;outline-offset:1px}
 #taskFlowCard #taskFlowCardBody [data-task-deal-binding] .task-deal-binding-empty{padding:0;border:0;background:transparent;min-height:0}
 #taskFlowCardBody .task-deal-binding-empty input{box-sizing:border-box;width:100%;min-width:0;min-height:44px}
 #taskFlowCardBody .task-deal-binding-empty:has(.task-deal-search-clear:not([hidden])) input{padding-inline-end:40px}
 #taskFlowCardBody [data-task-deal-search]::-webkit-search-cancel-button{appearance:none}
 #taskFlowCardBody .task-deal-binding-empty .task-deal-search-clear{position:absolute;inset-inline-end:6px;top:7px;width:30px;height:30px;min-height:0;padding:0;border:0;box-shadow:none;background:transparent;color:var(--muted);font-size:22px;line-height:1}
 #taskFlowCardBody .task-deal-binding-empty .task-deal-search-clear:hover{background:var(--paper);color:var(--ink)}
 #taskFlowCardBody .task-deal-binding-current .task-deal-detach{margin-inline-start:auto;flex:none}
 #taskFlowCardBody .task-deal-binding-current a{display:flex;align-items:center;flex:1;align-self:stretch;min-width:0;min-height:36px;color:var(--app-accent,#007fbd)}
 #nativeDealModal[data-task-deal-create-overlay]{z-index:10035!important}
 #taskFlowCardBody .task-deal-binding-empty:has(.task-deal-create) input{padding-inline-end:40px}
 #taskFlowCardBody .task-deal-binding-empty:has(.task-deal-create):has(.task-deal-search-clear:not([hidden])) input{padding-inline-end:72px}
 #taskFlowCardBody .task-deal-binding-empty:has(.task-deal-create) .task-deal-search-clear{inset-inline-end:37px}
 #taskFlowCardBody .task-deal-binding-empty .task-deal-create{position:absolute;inset-inline-end:6px;top:7px;width:30px;height:30px;min-height:0;padding:0;border:0;box-shadow:none;background:none;color:var(--app-accent,#007fbd);font-size:21px;line-height:1}
 #taskFlowCardBody .task-deal-binding-empty .task-deal-create:hover{background:var(--paper)}
 html:not([data-app-theme=dark]) #taskFlowCardBody .task-deal-results:not([hidden]){background:#fff}
 #taskFlowCardBody [data-task-deal-binding]>small{display:block;margin-top:4px;color:var(--muted)}
 #taskFlowCardBody [data-task-deal-binding]>small:empty{display:none}
 #taskFlowCard #taskFlowCardBody :is(.task-detail-fields-offline,.task-detail-fields:has(>[data-task-deal-binding]))>.task-detail-field{display:flex;flex-direction:column;align-self:start;gap:0;margin:0}
 #taskFlowCard #taskFlowCardBody :is(.task-detail-fields-offline,.task-detail-fields:has(>[data-task-deal-binding]))>.task-detail-field>b{margin:0 0 7px;font-size:14px;line-height:20px}
 #taskFlowCard #taskFlowCardBody :is(.task-detail-fields-offline,.task-detail-fields:has(>[data-task-deal-binding]))>.task-detail-field>select{margin:0}
 #taskFlowCardBody .task-deal-results:not([hidden]){position:absolute;top:100%;left:0;right:0;z-index:5;display:grid;max-height:180px;overflow:auto;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:4px}
 #taskFlowCardBody .task-deal-results button{background:transparent;color:var(--ink);text-align:left;white-space:normal}
 #taskFlowCardBody .task-deal-results button:hover{background:var(--paper)}
`;
  document.head.append(taskDealStyle);
  function mountTaskDealBinding(state,box){
    const lang=window.tenantI18n?.language,words=({
      ru:['Найти сделку','Открепить','Сделка привязана','Сделка откреплена','Нет доступных сделок','Не удалось изменить привязку','Сделка недоступна','Загрузка…'],
      az:['Sövdələşmə axtar','Ayır','Sövdələşmə bağlandı','Sövdələşmə ayrıldı','Əlçatan sövdələşmə yoxdur','Bağlantı dəyişmədi','Sövdələşmə əlçatan deyil','Yüklənir…'],
      en:['Find a deal','Detach','Deal linked','Deal detached','No available deals','Could not change the link','Deal unavailable','Loading…']
    })[lang]||['Find a deal','Detach','Deal linked','Deal detached','No available deals','Could not change the link','Deal unavailable','Loading…'];
    const scope=capture(),model=state.task.task_deal_binding||{linked:false,editable:false};
    const isCurrent=()=>card===state&&current(scope)&&box.isConnected;
    const node=(tag,value)=>{const el=document.createElement(tag);if(value)el.textContent=value;return el;};
    const caption=node('b',text().deal),field=node('span'),status=node('small');field.className='task-deal-binding';
    status.setAttribute('role','status');box.replaceChildren(caption,field,status);
    let saving=false,request=null,timer=null,serial=0;
    function closeSearch(){
      clearTimeout(timer);request?.abort();++serial;
      const list=field.querySelector('.task-deal-results');if(list){list.hidden=true;list.replaceChildren();}
    }
    async function requestDeal(method='GET',params={},payload,signal){
      const query=new URLSearchParams({expected_tenant_id:scope.expected_tenant_id,
        expected_user_id:scope.expected_user_id,source:state.source,task_id:state.id,...params});
      const res=await fetch('/api/platform/crm/tasks/deal-binding?'+query,{method,credentials:'same-origin',cache:'no-store',
        ...(payload?{headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{}),signal});
      const response=await res.json();if(!res.ok||response.success!==true)throw Error(words[5]);return response;
    }
    async function save(deal){
      if(saving||!isCurrent()||!model.editable)return;
      saving=true;closeSearch();field.setAttribute('aria-busy','true');
      const controls=[...field.querySelectorAll('button,input')];controls.forEach(el=>el.disabled=true);
      status.textContent=words[7];
      try{
        const result=await requestDeal('PUT',{}, {deal,revision:model.revision});
        if(!isCurrent())return;
        const next=result.binding;
        if(!next||next.linked!==Boolean(deal)||deal&&(next.link?.id!==deal.id||next.link?.source!==deal.source))throw Error(words[5]);
        state.task.task_deal_binding=next;
        state.task.related_deal_id=next.link?.source==='native'?next.link.id:null;
        state.task.related_kommo_deal_id=next.link?.source==='kommo'?next.link.id:null;
        if(state.source==='kommo')state.task.kommo_lead_id=next.link?.source==='kommo'?next.link.id:null;
        else{
          state.task.deal_id=state.task.related_deal_id;
          state.linkedDealStage=undefined;state.linkedDealStageDraft=null;
          state.linkedDealStageError=false;state.linkedDealStageRequest=null;
          $('taskFlowCardBody').querySelector('[data-task-linked-deal-stage]')?.remove();
          renderTaskDealStage($('taskFlowCardBody'),state);
          state.syncLinkedDealStageSave?.();
        }
        mountTaskDealBinding(state,box);box.querySelector('[role=status]').textContent=deal?words[2]:words[3];
      }catch(_error){if(isCurrent())status.textContent=words[5];}
      finally{saving=false;if(isCurrent()){field.removeAttribute('aria-busy');controls.forEach(el=>el.disabled=false);}}
    }
    if(model.linked){
      field.classList.add('task-deal-binding-current');
      if(model.link){
        const link=node('a','#'+(model.link.source==='native'?model.link.id.slice(0,8).toUpperCase():model.link.id));
        link.href='#nativeEntityCard';link.title=model.link.name||link.textContent;
        link.onclick=event=>{
          event.preventDefault();if(!isCurrent()||saving)return;
          if(dealOrigin?.current()&&String(dealOrigin.dealId)===String(model.link.id)&&dealOrigin.dealSource===model.link.source){closeCard();return;}
          if(model.link.source==='kommo')void window.tenantContactsBridge?.openLegacyDeal(model.link.id,{fromTask:true});
          else void window.tenantTaskBridge?.restoreOrigin('deal',model.link.id,{fromTask:true});
        };field.append(link);
      }else field.append(node('span',words[6]));
      if(model.editable){const detach=node('button',words[1]);detach.type='button';detach.className='task-deal-detach';detach.onclick=()=>void save(null);field.append(detach);}
      return;
    }
    const search=node('input'),list=node('span');search.type='search';search.placeholder=words[0];search.setAttribute('aria-label',words[0]);search.autocomplete='off';
    search.dataset.taskDealSearch='';list.className='task-deal-results';list.hidden=true;field.classList.add('task-deal-binding-empty');field.append(search,list);
    if(!model.editable){
      search.disabled=true;
      status.textContent=state.task.task_deal_binding?({ru:'Нет прав изменить привязку сделки.',en:'You cannot change this deal link.',az:'Sövdələşmə bağlantısını dəyişmək icazəniz yoxdur.'}[lang]||words[6]):({ru:'Привязка недоступна в этой карточке.',en:'Linking is unavailable in this task card.',az:'Bu kartda sövdələşmə bağlamaq mümkün deyil.'}[lang]||words[6]);
      return;
    }
    const clear=node('button','×');clear.type='button';clear.className='task-deal-search-clear';clear.hidden=true;
    clear.setAttribute('aria-label',({ru:'Очистить поиск сделки',az:'Sövdələşmə axtarışını təmizlə',en:'Clear deal search'})[lang]||'Clear deal search');
    field.insertBefore(clear,list);
    if(window.tenantDealCreate?.canCreate?.()){
      const createLabel=({ru:'Создать сделку',az:'Sövdələşmə yarat',en:'Create deal'})[lang]||'Create deal';
      const create=node('button','+');create.type='button';create.className='task-deal-create';
      create.setAttribute('aria-label',createLabel);create.title=createLabel;
      field.insertBefore(create,list);
      create.onclick=()=>{
        if(!isCurrent()||saving||!window.tenantDealCreate.canCreate())return;
        closeSearch();
        let confirmed=null;
        const contact=state.task.related_contact;
        const initialContact=contact?.id&&contact.ordinary_read===true?{id:contact.id,label:[contact.name,state.task.contact_card_phone].filter(Boolean).join(' · ')}:null;
        void window.tenantDealCreate.open({taskBindingOrigin:true,initialContact,
          createRelated:async(kind,id,values)=>{
            if(!isCurrent()||kind!=='deal')throw Error(words[5]);
            const result=await requestDeal('PUT',{}, {revision:model.revision,new_deal:{...values,id}});
            if(!isCurrent()||String(result.deal?.id)!==id||result.binding?.link?.id!==id||result.binding.link.source!=='native')throw Error(words[5]);
            confirmed=result.binding;
            return result.deal;
          },onSaved:()=>{
            if(!isCurrent()||!confirmed)return;
            state.task.task_deal_binding=confirmed;
            state.task.related_deal_id=confirmed.link.id;
            state.task.related_kommo_deal_id=null;
            mountTaskDealBinding(state,box);box.querySelector('[role=status]').textContent=words[2];
          }});
      };
    }
    clear.onpointerdown=event=>event.preventDefault();
    clear.onclick=()=>{if(!isCurrent()||saving)return;search.value='';search.focus();searchLater(0);};
    field.addEventListener('task-deal-search-close',closeSearch);
    function searchLater(delay){
      clear.hidden=!search.value;
      closeSearch();const version=serial,query=search.value.trim();
      timer=setTimeout(async()=>{
        if(!isCurrent()||version!==serial)return;
        request=new AbortController();list.hidden=false;list.replaceChildren(node('small',words[7]));
        try{
          const {items}=await requestDeal('GET',{q:query},null,request.signal);
          if(!isCurrent()||version!==serial)return;list.replaceChildren();
          const available=(Array.isArray(items)?items:[]).filter(item=>['native','kommo'].includes(item?.source)&&taskId(item.source,item.id));
          for(const item of query?available:available.slice(0,5)){
            const option=node('button',item.name||('#'+item.id));option.type='button';
            option.onclick=()=>void save({source:item.source,id:item.id});list.append(option);
          }
          if(!query&&available.length>5)list.append(node('small',({ru:'Остальные сделки можно найти поиском',az:'Digər sövdələşmələri axtarışla tapın',en:'Search for more deals'})[lang]||'Search for more deals'));
          if(!list.children.length)list.append(node('small',words[4]));
        }catch(_error){if(isCurrent()&&version===serial)list.replaceChildren(node('small',words[5]));}
      },delay);
    }
    search.onfocus=()=>searchLater(0);search.onclick=()=>{if(list.hidden)searchLater(0);};search.oninput=()=>searchLater(220);
    search.onkeydown=event=>{if(event.key==='Escape'&&!list.hidden){event.preventDefault();event.stopPropagation();closeSearch();}};
    field.onfocusout=event=>{if(!field.contains(event.relatedTarget))closeSearch();};
  }
  function renderCard(){if(!card?.task)return;const c=text(),f=formLabels(),row=card.task,source=card.source,actions=card.actions||{},body=$('taskFlowCardBody');$('taskFlowCardTitle').textContent=({ru:'Задача',en:'Task',az:'Tapşırıq'}[window.tenantI18n?.language]||'Tapşırıq');$('taskFlowCardTitle').insertAdjacentHTML('beforeend',window.tenantCompanyPriorityBadge?.(row.new_companies)||'');$('taskFlowCard').querySelector('[data-task-card-close]').setAttribute('aria-label',c.close);
    // Refresh only the exact, still-open feed row, from the verified task, never its draft.
    if(dealOrigin?.button?.isConnected&&dealOrigin.current()){
      dealOrigin.button.dispatchEvent(new CustomEvent('tenant-confirmed-deal-task',{detail:{...row,source}}));
    }
    const field=(label,value,isDue=false,isPriority=false)=>`<div class="task-detail-field" ${isPriority?'data-task-priority-field':''}><b>${esc(label)}</b><div ${isDue?'data-task-due-value':''}>${esc(value||c.none)}</div></div>`;
    const inlineNative=nativeCardWritable(card), relatedLabels=contextLabels();
    const offline=offlineTaskWritable(card),draft=offline?(card.offlineDraft??=offlineTaskFields(row)):null;
    const archiveRevision=source==='kommo'&&!kommoArchiveOnline()&&/^[a-f0-9]{64}$/.test(row.offline_archive_revision||'')
      ?row.offline_archive_revision:'';
    const kommoDeal=source==='native'&&taskId('kommo',row.related_kommo_deal_id);
    const dealId=kommoDeal|| (source==='native'&&uuid(row.related_deal_id)?String(row.related_deal_id):source==='kommo'?linkedDeal(source,row):null);
    const dealField=row.task_deal_binding?'<section class="task-detail-field" data-task-deal-binding></section>':dealId?'<div class="task-detail-field"><b>'+esc(c.deal)+'</b><div><a data-task-open-deal href="#nativeEntityCard" style="color:#007fbd;overflow-wrap:anywhere" title="'+esc(row.deal_title||row.related_kommo_deal_title||'')+'">#'+esc(row.deal_number||dealId)+'</a></div></div>':row.deal_id||row.kommo_lead_id?field(c.deal,row.deal_title):'<section class="task-detail-field" data-task-deal-binding></section>';
    body.innerHTML=source==='kommo'?`<div class="task-detail-fields${offline?' task-detail-fields-offline':''}">${field(c.assignee,row.responsible_name)}${offline?`<label class="task-detail-field"><b>${esc(c.due)}</b><input id="offlineTaskDue" type="datetime-local" value="${esc(draft.due)}" ${card.saving?'disabled':''}></label>`:actions.reschedule===true&&row.status==='open'&&row.source_revision?`<div class="task-detail-field"><b id="kommoTaskDueLabel">${esc(c.due)}</b><input aria-labelledby="kommoTaskDueLabel" id="kommoTaskDue" type="datetime-local" required value="${esc(localDue(row.due_at))}" ${card.saving||pendingMove('kommo',row.id)||textUpdatePending(row.id)?'disabled':''}></div>`:field(c.due,date(row.due_at),true)}${offline?`<label class="task-detail-field" data-task-priority-field><b>${esc(relatedLabels.priority)}</b><select id="offlineTaskPriority" ${card.saving?'disabled':''}><option value="">${esc(c.none)}</option>${nativePriorities.map(p=>'<option value="'+p+'"'+(p===draft.priority?' selected':'')+'>'+esc(relatedLabels[p])+'</option>').join('')}</select></label>`:field(relatedLabels.priority,nativePriorities.includes(row.priority)?relatedLabels[row.priority]:'',false,true)}${dealField}</div><label class="task-detail-description"><b>${esc(f.body)}</b><textarea id="kommoTaskText" data-task-description rows="4" maxlength="3500" ${(offline||actions.edit_text===true&&row.status==='open'&&row.source_revision&&!textUpdatePending(row.id))&&!card.saving?'':'readonly'}>${esc(offline?draft.text:card.textDraft??textUpdatePending(row.id)?.text??cleanText(row.text))}</textarea></label>`:`<div class="meta task-detail-fields">${inlineNative?'<label class="task-detail-field"><b>'+esc(c.assignee)+'</b><select data-native-card-assignee required></select></label>':field(c.assignee,row.responsible_name)}${inlineNative?'<label class="task-detail-field"><b>'+esc(c.due)+'</b><input type="datetime-local" data-native-card-due></label>':field(c.due,date(row.due_at),true)}${dealField}${inlineNative?'<label class="task-detail-field" data-task-priority-field><b>'+esc(relatedLabels.priority)+'</b><select data-native-card-priority>'+nativePriorities.map(p=>'<option value="'+p+'">'+esc(relatedLabels[p])+'</option>').join('')+'</select></label>':field(relatedLabels.priority,relatedLabels[row.priority||'normal'],false,true)}</div>`;
    const dueValue=body.querySelector('[data-task-due-value],#offlineTaskDue,#kommoTaskDue,[data-native-card-due]');
    if(dueValue){
      const paintDue=deadline=>dueValue.toggleAttribute('data-task-overdue',
        row.status==='open'&&row.completed!==true&&Date.parse(deadline)<Date.now());
      paintDue(row.due_at);
      if(dueValue.tagName==='INPUT')dueValue.addEventListener('input',()=>paintDue(dueValue.value));
    }
    const dealEditor=body.querySelector('[data-task-deal-binding]');
    if(dealEditor)mountTaskDealBinding(card,dealEditor);
    const dealLink=body.querySelector('[data-task-open-deal]');
    if(dealLink)dealLink.onclick=event=>{
      event.preventDefault();if(!allowed()||card?.task!==row||card.nativeSaving||card.contactSaving)return;
      if(dealOrigin?.current()&&String(dealOrigin.dealId)===String(dealId)&&dealOrigin.dealSource===(kommoDeal||source==='kommo'?'kommo':'native')){closeCard();return;}
      if(source==='native'&&row.ordinary_deal_read===false){
        if(!nativeCardDirty(card)||confirm(c.cancel+'?'))void openLinkedDocument(row,'deal');
        return;
      }
      if(kommoDeal)void window.tenantContactsBridge?.openLegacyDeal(dealId,{fromTask:true});
      else if(source==='native')void window.tenantTaskBridge?.restoreOrigin('deal',dealId,{fromTask:true});
      else void window.tenantContactsBridge?.openLegacyDeal(dealId,{fromTask:true});
    };
    const lower=document.createElement('section');lower.className='task-detail-lower';
    const addCompletion=(attribute,value,callback,disabled=false)=>{
      const group=document.createElement('div');group.className='task-detail-completion task-detail-completion-native';
      const button=document.createElement('button');button.type='button';button.setAttribute(attribute,value);
      button.textContent=({ru:'Задача выполнена',az:'Tapşırıq tamamlandı',en:'Task completed'}[window.tenantI18n?.language]||'Tapşırıq tamamlandı');
      button.disabled=disabled;
      if(callback)button.onclick=callback;
      group.append(button);lower.append(group);
    };
    if(source==='kommo'&&row.completed_locally&&row.local_result_text){
      const local=({ru:'Результат (только в CRM)',az:'Nəticə (yalnız CRM-də)',en:'Result (CRM only)'}[window.tenantI18n?.language]||'Nəticə (yalnız CRM-də)');
      body.insertAdjacentHTML('beforeend',field(local,row.local_result_text));
    }
    if($('kommoTaskDue'))$('kommoTaskDue').onchange=()=>{ $('kommoTaskDue').setCustomValidity('');void saveCardDue();};
    if($('kommoTaskText')&&!offline)$('kommoTaskText').oninput=event=>{card.textDraft=event.target.value};
    const notice=$('taskFlowCardNotice');notice.textContent=card.message||'';notice.classList.toggle('show',!!card.message);
    const footer=$('taskFlowCardActions');footer.replaceChildren();
    const add=(label,callback,attribute)=>{const button=document.createElement('button');button.className='outline';button.type='button';button.textContent=label;if(attribute)button.setAttribute(attribute,'');button.onclick=callback;footer.append(button);};
    if(source==='kommo'&&pendingMove('kommo',row.id)){add(c.check,saveCardDue,'data-task-due-check');footer.lastChild.disabled=!!card.saving;}
    if(source==='kommo'&&card.needsRefresh)add(c.readAgain,async()=>{const value=card,scope=capture();try{const data=await read('kommo',{task_id:row.id},scope);if(card!==value||!current(scope))return;if(!rowValid('kommo',data.task)||data.task.id!==row.id)throw Error('invalid_task');value.task=data.task;value.actions=data.sources?.find(item=>item.source==='kommo')||{};value.needsRefresh=false;value.message='';renderCard();}catch{if(card===value&&current(scope)){value.message=c.unavailable;renderCard();}}});
    let syncOfflineButtons=null;
    if(offline){
      add(card.saving?f.saving:offlineTaskCopy().save,saveOfflineTask,'data-offline-task-save');
      const button=footer.lastChild;button.title=offlineTaskCopy().hint;
      taskSaveLabel(button,card.saving?f.saving:offlineTaskCopy().save,Boolean(card.saving));
      const sync=syncOfflineButtons=()=>{button.disabled=Boolean(card.saving||card.needsRefresh||(!offlineTaskDirty(card)&&!taskDealStageSelection(card))||!draft.text.trim());const finish=lower.querySelector('[data-task-complete]'),remove=footer.querySelector('[data-task-offline-archive]');if(finish)finish.disabled=Boolean(card.saving||card.needsRefresh||offlineTaskDirty(card));if(remove)remove.disabled=Boolean(card.saving||card.needsRefresh||offlineTaskDirty(card));};
      for(const [id,k] of [['offlineTaskDue','due'],['offlineTaskPriority','priority'],['kommoTaskText','text']])$(id).oninput=e=>{draft[k]=e.target.value;sync();};
      sync();
    }
    if(archiveRevision){
      const value=card,scope=capture();
      add(c.archive,async()=>{
        if(card!==value||value.saving||value.needsRefresh||offlineTaskDirty(value)||!current(scope)||kommoArchiveOnline()||!confirm(c.confirmArchive))return;
        if(card!==value||!current(scope)||kommoArchiveOnline())return;
        value.saving=true;renderCard();
        try{
          const receipt=await api('/api/platform/crm/tasks/offline-archive',{method:'POST',scope,body:{task_id:String(row.id),expected_revision:archiveRevision}});
          if(card!==value||!current(scope))return;
          if(receipt.archived!==true||receipt.local_only!==true||String(receipt.task_id)!==String(row.id))throw Error(c.unavailable);
          const origin=dealOrigin;
          value.saving=false;closeCard({force:true});
          if(origin?.current())origin.button.closest('[data-feed-item]')?.remove();
          await refreshSource('kommo',{force:true});
        }catch(error){
          if(card!==value||!current(scope))return;
          value.saving=false;value.message=error.message||c.unavailable;renderCard();
        }
      },'data-task-offline-archive');
      const remove=footer.lastChild;
      remove.disabled=Boolean(card.saving||card.needsRefresh||offlineTaskDirty(card));
    }
    if(!offline&&source==='kommo'&&actions.edit_text===true&&row.status==='open'&&row.source_revision){add(card.saving?f.saving:textUpdatePending(row.id)?c.check:f.save,saveKommoText,'data-task-text-save');footer.lastChild.disabled=!!card.saving||!!pendingMove('kommo',row.id);}
    if(source==='native'){
      if(!card.linked&&!window.tenantTaskDialogTab)void window.tenantInstagramCrm?.origins(footer,'task',String(row.id),()=>card?.task===row,()=>hide($('taskFlowCard'),false));
      const related=contextLabels();
      if(card.linked){
        const access=document.createElement('p');access.className='sub';access.textContent=related.readOnly;
        body.prepend(access);
      }
      body.insertAdjacentHTML('beforeend', '<div class="task-detail-fields">'+
        ''+
        (row.related_company||row.operator_company_name?field(related.company,row.related_company?.name||row.operator_company_name):'')+
        (row.creation_reason?field(related.reason,row.creation_reason):'')+
        (row.resolution?field(related.resolution,row.resolution):'')+'</div>');
      renderSalesTask(body,row.sales_handoff);
      if(salesOutcomeCodes.has(row.sales_outcome)){
        const display=document.createElement('div'),c=salesOutcomes();
        display.dataset.taskSalesOutcomeSaved='';display.className='task-detail-fields';
        display.innerHTML=field(c.label,c[row.sales_outcome]);body.append(display);
      }
      const openRelated=callback=>()=>{
        hide($('taskFlowCard'),false);
        void callback();
      };
      if(row.related_company&&!window.tenantTaskCompanyTab)add(related.company,row.related_company.ordinary_read===false?()=>openLinkedDocument(row,'company'):openRelated(()=>window.tenantTaskBridge?.restoreOrigin('company',row.related_company.id)),'data-task-open-company');
      if(row.related_case_id)add(related.case,row.ordinary_case_read===false?()=>openLinkedDocument(row,'case'):openRelated(()=>window.tenantSupportInbox?.openLinked(row.related_case_id)),'data-task-open-case');
      if(row.related_dialog&&!window.tenantTaskDialogTab)add(related.dialog,row.ordinary_dialog_read===false?()=>openLinkedDocument(row,'dialog'):openRelated(()=>{
        window.tenantAppNavigate?.('dialogs',true);
        return window.tenantOperator?.openDialog(row.related_dialog,false,'',{replaceHistoryEntry:true});
      }),'data-task-open-dialog');
      if(!row.related_deal_id&&!row.task_deal_binding?.linked&&!card.linked&&row.sales_handoff&&actions.update===true){
        const slot=document.createElement('section'),labels=salesDealLabels[window.tenantI18n?.language]||salesDealLabels.az;
        slot.dataset.taskSalesDeals='';slot.setAttribute('aria-live','polite');body.append(slot);
        add(labels.open,event=>showSalesDealOptions(slot,event.currentTarget),'data-task-sales-deals-open');
      }
      if(row.status==='open'&&actions.complete===true){
        addCompletion('data-task-card-state','',()=>{
          if(card?.task!==row||card.nativeSaving||card.contactSaving||card.stateSaving)return;
          openNativeCompletion(card);
        },Boolean(card.nativeSaving||card.contactSaving||card.stateSaving));
      }if(row.status==='completed'&&(row.capabilities?actions.reopen===true:actions.complete===true))add(c.reopen,()=>changeState(row.id,'reopen'),'data-task-card-state');if(actions.archive===true)add(c.archive,()=>changeState(row.id,'archive'),'data-task-card-archive');}
    else if(row.status==='open'){
      const retained=/^[a-f0-9]{64}$/.test(row.offline_completion_revision||'');
      const legacy=actions.complete===true&&(actions.local_completion!==true||!Array.isArray(profile?.integrations)||kommoArchiveOnline());
      if(retained||legacy){
        if(completionId(row.id,retained)!==null){
          addCompletion('data-task-complete',row.id);
          if(retained)lower.querySelector('[data-task-complete]').dataset.retainedCompletionRevision=row.offline_completion_revision;
        }else{const reason=document.createElement('p');reason.textContent=c.unsafeComplete;footer.append(reason);}
      }
    }
    let description=body.querySelector('.task-detail-description');
    if(source==='native'){
      description=document.createElement('label');description.className='task-detail-description';
      const caption=document.createElement('b');caption.textContent=f.body;
      const area=document.createElement('textarea');area.readOnly=true;area.rows=3;
      area.dataset.taskDescription='';area.defaultValue=cleanText(row.text);area.setAttribute('aria-label',f.body);
      description.append(caption,area);
    }
    if(description){description.querySelector('textarea').dataset.taskStatus=row.status;lower.prepend(description);}
    body.append(lower);
    syncOfflineButtons?.();
    card.syncLinkedDealStageSave=syncOfflineButtons||null;
    if(inlineNative)renderNativeCardEditor(body,card,description,footer);
    const priorityField=body.querySelector('[data-task-priority-field]'),headerPriority=$('taskFlowCardPriority');
    if(priorityField&&headerPriority){
      const priority=priorityField.querySelector('select'),display=priority||priorityField.querySelector('div');
      const position=document.createElement('span');position.hidden=true;position.dataset.taskStagePosition='';
      priorityField.replaceWith(position);
      if(display){
        if(priority)priority.setAttribute('aria-label',relatedLabels.priority);
        const paintPriority=()=>{headerPriority.dataset.priority=priority?.value??(row.priority||'normal');};
        priority?.addEventListener('input',paintPriority);
        headerPriority.replaceChildren(display);headerPriority.hidden=false;paintPriority();
      }
    }
    renderTaskDealStage(body,card);
    renderCustomer(body,card);
    renderCardTabs();
    if(activeTaskTab==='dialog'&&displayedTaskDialogCustomer!==taskDialogCustomerKey(row))selectTaskTab('dialog',true);
    if(source==='native'&&card.stateSaving)footer.querySelectorAll('button').forEach(button=>button.disabled=true);
    if(source==='kommo')add(c.close,closeCard,'data-task-card-dismiss');
    if(source==='kommo'&&(card.saving||pendingMove('kommo',row.id)))$('taskFlowCard').querySelectorAll('#taskFlowCardActions button, #taskFlowCardBody [data-task-complete]').forEach(button=>{if(!button.hasAttribute('data-task-due-check')||card.saving)button.disabled=true;});
    }
  async function open(source,id,{push=true,revision=routeRevision,handoff=null,origin=null,linkedFallback=null}={}){
    id=taskId(source,id);if(!id||!allowed()||!(visible()||origin?.current())||handoff&&!handoff.isCurrent())return false;
    const target=routeTarget();if(target?.error){bindingNotice(true);return false;}
    const scope=capture(),serial=++cardRevision,modal=ensureCard(),controller=beginCardRead();
    const relevant=()=>!controller.signal.aborted&&current(scope)&&serial===cardRevision&&revision===routeRevision&&(origin?origin.current():visible())&&
      (handoff?handoff.isCurrent():modal.classList.contains('show'));
    const prepare=()=>{
      resetCardTabs();opener=document.activeElement;card={source,id,task:null};delete modal.dataset.linkedContext;attachDealOrigin(modal,origin);
      modal.toggleAttribute('data-task-save-handoff',Boolean(handoff));
      $('taskFlowCardTitle').textContent=text().loading;$('taskFlowCardBody').replaceChildren();$('taskFlowCardActions').replaceChildren();
      $('taskFlowCardNotice').classList.remove('show');modal.querySelector('[data-task-card-close]').setAttribute('aria-label',text().close);
    };
    if(!handoff){prepare();modal.classList.add('show');}
    try{
      const data=await read(source,{task_id:id},scope,controller.signal);
      if(!relevant())return false;
      if(data.sources?.find(value=>value.source===source)?.view!==true||data.source!==source||!rowValid(source,data.task)||data.task.id!==id)throw new Error('invalid_task');
      if(handoff)prepare();
      card={source,id,task:data.task,actions:taskActions(source,data.task,data.sources?.find(value=>value.source===source)||{})};
      renderCard();
      if(handoff){modal.classList.add('show');handoff.reveal();}
      if(push)updateRoute(source,id);
      modal.querySelector('[data-task-card-close]').focus();return true;
    }catch(error){
      if(!relevant()||error.stale)return false;
      if(linkedFallback&&source==='native')return openLinkedTask(id,linkedFallback,origin);
      if(!handoff){$('taskFlowCardTitle').textContent=text().unavailable;$('taskFlowCardBody').replaceChildren();const box=$('taskFlowCardNotice');box.textContent=text().unavailable;box.classList.add('show');}
      if(error.status===403||error.status===409)void proveAccess();return false;
    }finally{finishCardRead(controller);}
  }
  function edit(id){if(card?.source==='native'&&card.actions?.update===true){hide($('taskFlowCard'),false);return window.tenantTaskBridge?.edit(id);}}
  async function changeState(id,action){
    if(!card||card.stateSaving||card.nativeSaving||card.contactSaving||card.source!=='native'||card.id!==id||!allowed()||!(card.actions?.[action]===true||(action==='reopen'&&!card.task?.capabilities&&card.actions?.complete===true)))return;const snapshot=card,scope=capture(),serial=cardRevision;
    const dirty=nativeCardDirty(snapshot);
    if(action==='archive'){
      const ask=window.tenantConfirmRecordRemoval;
      const accepted=ask?await ask(text().confirmArchive,dirty):confirm(text().confirmArchive);
      if(!accepted||!current(scope)||serial!==cardRevision||card!==snapshot||snapshot.stateSaving||snapshot.nativeSaving||snapshot.contactSaving||card.actions?.archive!==true)return;
    }else if(dirty&&!confirm(text().cancel+'?'))return;
    snapshot.nativeDraft=null;
    const salesOutcome=action==='complete'&&salesOptions(snapshot).includes(snapshot.salesOutcomeDraft)?snapshot.salesOutcomeDraft:null;
    const selection=action==='complete'?taskDealStageSelection(snapshot):null;
    snapshot.stateSaving=true;
    if($('nativeTaskSalesOutcome'))$('nativeTaskSalesOutcome').disabled=true;
    if($('nativeTaskResolution'))$('nativeTaskResolution').readOnly=true;
    if(nativeCompletion?.state===snapshot){
      nativeCompletion.submit.disabled=true;nativeCompletion.cancel.disabled=true;
      const stage=nativeCompletion.dialog.querySelector('[data-task-linked-deal-stage] select');
      if(stage)stage.disabled=true;
    }

    $('taskFlowCardActions').querySelectorAll('button').forEach(button=>button.disabled=true);
    try{const data=await api('/api/platform/crm/native/tasks/'+encodeURIComponent(id),{method:'POST',scope,body:{action,...identity(),expected_updated_at:snapshot.task.updated_at,...(action==='complete'&&snapshot.resolutionDraft?.trim()?{resolution:snapshot.resolutionDraft.trim()}:{}),...(salesOutcome?{sales_outcome:salesOutcome}:{}),...(selection?{linked_deal_stage:selection}:{})}});if(!current(scope)||serial!==cardRevision||card!==snapshot)return;if(action==='archive'){if(data.archived!==true)throw Object.assign(new Error('invalid_receipt'),{unknown:true});snapshot.stateSaving=false;const origin=dealOrigin;closeCard({force:true});if(origin?.current())origin.button.closest('[data-feed-item]')?.remove();await refreshSource('native',{force:true});return;}if(!rowValid('native',{...data.task,source:'native',status:data.task?.status})||data.task.id!==id||data.task.status!==(action==='complete'?'completed':'open')||(salesOutcome&&data.task.sales_outcome!==salesOutcome)||!taskDealStageReceipt(data.task,selection))throw Object.assign(new Error('invalid_receipt'),{unknown:true});closeNativeCompletion();card={...snapshot,...(selection?{linkedDealStage:undefined,linkedDealStageDraft:null}:{}),stateSaving:false,completing:false,salesOutcomeDraft:'',resolutionDraft:'',task:{...data.task,source:'native'},actions:taskActions('native',data.task,snapshot.actions)};renderCard();
      const confirmedCard=card;
      try{
        const latest=await confirmed('native',data.task,{detail:true});
        if(current(scope)&&card===confirmedCard&&!confirmedCard.stateSaving&&!confirmedCard.nativeSaving&&!confirmedCard.contactSaving&&
          latest&&validTaskDetail('native',id,latest)&&latest.task.status===data.task.status&&
          !(Date.parse(latest.task.updated_at)<Date.parse(data.task.updated_at))&&(!salesOutcome||latest.task.sales_outcome===salesOutcome)){
          card={...confirmedCard,task:latest.task,actions:taskActions('native',latest.task,latest.sources?.find(row=>row.source==='native')||{})};
          renderCard();
        }
      }catch(error){
        if(current(scope)&&card===confirmedCard&&[401,403,404].includes(error.status)){
          card=null;cardRevision++;clearCardPrivate();$('taskFlowCard')?.classList.remove('show');
        }
      }}
    catch(error){if(!current(scope)||serial!==cardRevision||card!==snapshot||error.stale)return;const box=$('taskFlowCardNotice');box.textContent=error.unknown?text().unknown:error.code==='task_conflict'?text().conflict:text().writeDenied;box.classList.add('show');if(action==='complete'){snapshot.completionError=box.textContent;showNativeCompletionError(snapshot,box.textContent);}const button=document.createElement('button');button.type='button';button.className='outline';button.textContent=text().readAgain;button.onclick=()=>open('native',id,{push:false});$('taskFlowCardActions').replaceChildren(button);if(error.status===403||error.status===409&&error.code!=='task_conflict')void proveAccess();}
    finally{snapshot.stateSaving=false;}
  }
  function storageKey(source,scope=capture()){return `task-flow:${scope.expected_tenant_id}:${scope.expected_user_id}:${source}`;}
  function pending(source){try{const value=JSON.parse(sessionStorage.getItem(storageKey(source))||'null'),command=value?.command;return value&&value.tenant===profile?.member?.tenant_id&&value.actor===String(profile?.member?.telegram_id)&&value.source===source&&uuid(command?.request_id)&&typeof command.text==='string'&&command.text.length<=3500&&(!command.deal_id||uuid(command.deal_id))&&(/^[1-9]\d*$/.test(String(command.responsible_id))||(allowed()&&verifiedReviewer()&&String(command.responsible_id)===String(profile.member.telegram_id)))&&(!command.due_at||!Number.isNaN(new Date(command.due_at).getTime()))?value:null;}catch{return null;}}
  function savePending(source,command){const scope=capture(),value={source,tenant:scope.expected_tenant_id,actor:scope.expected_user_id,command:JSON.parse(JSON.stringify(command))};sessionStorage.setItem(storageKey(source,scope),JSON.stringify(value));return value;}
  function clearPending(source,scope=capture()){sessionStorage.removeItem(storageKey(source,scope));}
  function validCommand(source,value,request){if(!value||value.source!==source||value.request_id!==request||!['created','approval_pending','unknown','rejected','not_confirmed'].includes(value.state))return false;if(value.state!=='created')return value.task_id===null&&value.task===null&&value.cache_state==='not_applicable';return typeof value.task_id==='string'&&!!taskId(source,value.task_id)&&(value.task===null?value.cache_state==='unavailable':value.cache_state==='available'&&rowValid(source,value.task)&&value.task.id===value.task_id);}
  async function checkRequest(source,request){const data=await read(source,{request_id:request});if(data.source!==source||data.sources?.find(row=>row.source===source)?.view!==true||!validCommand(source,data.command,request))throw new Error('invalid_command');rows[source].page={...rows[source].page,sources:data.sources,limit:data.limit};return data.command;}
  function savedRoute(source,id){if(!visible()||!allowed()||!taskId(source,id))return;const previous=routeTarget();if(previous?.error)return;updateRoute(source,id,{push:previous?.source!==source||previous?.id!==id});}
  const rowReads = new Map();
  const validTaskDetail=(source,id,page)=>page?.sources?.find(row=>row.source===source)?.view===true
    &&page.source===source&&rowValid(source,page.task)&&String(page.task.id)===String(id);
  async function refreshSavedRow(source,id,{detail=false}={}){
    const state=rows[source], scope=capture(), query=filters(), key=queryKey(query);
    const readDetail=async()=>{
      if(!detail||!current(scope))return;
      const readback=await read(source,{task_id:id},scope);
      if(!validTaskDetail(source,id,readback))throw Object.assign(Error('invalid_task_row'),{status:403});
      return readback;
    };
    if(!visible()||state.query!==key)return readDetail();
    const slot=source+':'+id, token={};
    rowReads.set(slot,token);
    const relevant=()=>rowReads.get(slot)===token&&current(scope)&&state.query===key&&queryKey(filters())===key;
    try{
      if(state.promise)await state.promise;
      if(!relevant())return readDetail();
      const serial=state.serial;
      let updated=null, readback;
      try{
        const page=await read(source,{task_id:id,...(detail?{filter_match:'1',match_search:query.search,match_status:query.status}:query)},scope);
        if(!validTaskDetail(source,id,page))throw Object.assign(Error('invalid_task_row'),{status:403});
        if(detail){
          readback=page;
          // Mixed deployments: an older backend may ignore filter_match;
          // use the authorized detail but don't guess the filtered membership.
          if(typeof page.matches_filters!=='boolean')return readback;
        }
        if(!detail||page.matches_filters)updated=page.task;
      }catch(error){
        if(!relevant()||serial!==state.serial){if(detail)throw error;return;}
        if(error.status===401||error.status===403){
          state.phase='forbidden';state.rows=[];state.page=null;
          enforcePrivateAccess();render();if(detail)throw error;return;
        }
        if(error.status!==404){
          state.phase='stale';
          if(error.status===409)void proveAccess();
          render();if(detail)throw error;return;
        }
        if(detail)readback=error;
      }
      if(!relevant()||serial!==state.serial){if(readback instanceof Error)throw readback;return readback;}
      const index=state.rows.findIndex(row=>String(row.id)===String(id));
      // A direct link can open a row beyond the loaded prefix. Only the next page owns it.
      if(index<0&&state.page?.has_more){if(readback instanceof Error)throw readback;return readback;}
      if(index>=0)state.rows.splice(index,1);
      if(updated)state.rows.splice(index<0?0:index,0,updated);
      if(Number.isSafeInteger(state.page?.next_offset))state.page.next_offset=Math.max(0,state.page.next_offset+Number(!!updated)-Number(index>=0));
      render();
      if(readback instanceof Error)throw readback;
      return readback;
    }finally{if(rowReads.get(slot)===token)rowReads.delete(slot);}
  }
  function confirmed(source,task,{detail=false}={}){
    const message=saveFeedback(text().saved+text()[task.status||(task.completed?'completed':'open')]);
    if(message)operationMessage(message);
    else{const box=$('taskSavedNotice');box.hidden=true;box.classList.remove('show');box.textContent='';}
    savedRoute(source,task.id);
    const readback=refreshSavedRow(source,task.id,{detail});
    if(detail)return readback;
  }
  function commandNotice(command){
    if(command.state==='created'&&command.task){confirmed(command.source,command.task);void open(command.source,command.task_id,{push:false});return;}
    receiptContext=`${profile?.member?.tenant_id}:${profile?.member?.telegram_id}`;const box=$('taskSavedNotice');box.hidden=false;box.classList.add('show');box.textContent=text()[command.state==='created'?'cacheUnavailable':command.state==='approval_pending'?'pending':command.state==='rejected'?'rejected':command.state==='unknown'?'unknown':'notConfirmed'];if(command.state==='created'){savedRoute(command.source,command.task_id);void open(command.source,command.task_id,{push:false});}if(command.state==='approval_pending'){const nav=document.querySelector('.nav [data-view="approvals"]');if(nav&&!nav.hidden){const button=document.createElement('button');button.type='button';button.className='outline';button.textContent=text().approvals;button.onclick=()=>window.tenantAppNavigate('approvals',true);box.append(button);}}}
  async function saveNative(id,body,version,{replay=false}={}){
    const scope=capture(),command={...body,text:String(body.text||'').trim()};
    if(!id)savePending('native',command);
    const matches=task=>{
      const sameDue=task&&(command.due_at==null?task.due_at==null:
        task.due_at!=null&&Date.parse(task.due_at)===Date.parse(command.due_at));
      return !!(task&&taskId('native',task.id)&&(!id||task.id===id)&&task.text===command.text&&
        String(task.responsible_id)===String(command.responsible_id)&&sameDue&&
        (!id||(task.updated_at&&(!command.priority||task.priority===command.priority)))&&
        (id||((task.deal_id??null)===(command.deal_id??null)&&String(task.created_by)===scope.expected_user_id&&
          (!command.customer_contact_id||task.contact_id===command.customer_contact_id)))&&
        ['open','completed'].includes(task.status));
    };
    try{
      const path='/api/platform/crm/native/tasks'+(id?'/'+encodeURIComponent(id):'');
      const result=await api(path,{method:'POST',scope,body:{...command,...identity(),...(id?{action:'update',expected_updated_at:version}:{})}});
      if(!matches(result.task)||!taskDealStageReceipt(result.task,command.linked_deal_stage))throw Object.assign(new Error('invalid_receipt'),{unknown:true});
      if(!id)clearPending('native',scope);
      return result.task;
    }catch(error){
      if(id&&!command.linked_deal_stage&&error.unknown&&current(scope)&&version){
        // Reconcile the existing task only; a lost reply is not permission to repeat a write.
        try{
          const data=await read('native',{task_id:id},scope),task=data.task;
          if(data.source==='native'&&data.sources?.find(item=>item.source==='native')?.view===true&&
             rowValid('native',task)&&matches(task)&&Date.parse(task.updated_at)>Date.parse(version))return task;
        }catch(readError){if(readError.stale)throw readError;}
      }
      if(!id&&!replay&&!error.unknown&&!error.stale)clearPending('native',scope);
      throw error;
    }
  }
  async function route(){const revision=++routeRevision;if(!visible()||!allowed())return;const target=routeTarget();bindingNotice(!!target?.error);if(target?.error){cardRevision++;card=null;$('taskFlowCard')?.classList.remove('show');clearCardPrivate();return;}const url=new URL(location.href);$('taskSearch').value=url.searchParams.get('task_q')||'';$('taskStatus').value=taskStatus();render();if(target){if(target.source==='native'&&$('nativeTaskModal').classList.contains('show')&&$('nativeTaskId').value===target.id)return;if(card?.source===target.source&&card.id===target.id&&card.task&&$('taskFlowCard')?.classList.contains('show'))return;await open(target.source,target.id,{push:false,revision});}else{abortCardRead();resetCardTabs();$('taskFlowCard')?.classList.remove('show');cardRevision++;card=null;}if(history.state?.taskScroll&&!target)window.scrollTo?.(0,history.state.taskScroll);}
  function beginEditor(){editorProofSerial++;editorPaused=false;const box=$('tasksFlowNotice');if(box.dataset.taskEditorProof==='true'){box.replaceChildren();box.classList.remove('show');delete box.dataset.taskEditorProof;}}
  async function proveEditor({fromOptions=false}={}){const id=$('nativeTaskId').value,modal=$('nativeTaskModal');if(!id||!modal.classList.contains('show')||!allowed())return;const serial=++editorProofSerial,scope=capture(),token=window.tenantTaskBridge.snapshot();editorPaused=true;modal.style.visibility='hidden';window.tenantTaskBridge.render();const box=$('tasksFlowNotice');box.dataset.taskEditorProof='true';box.textContent=text().auth;box.classList.add('show');
    const relevant=()=>serial===editorProofSerial&&current(scope)&&window.tenantTaskBridge.same(token)&&$('nativeTaskId').value===id&&modal.classList.contains('show');
    try{const data=await read('native',{task_id:id},scope);if(!relevant())return;if(!rowValid('native',data.task)||data.task.id!==id||data.sources?.find(row=>row.source==='native')?.view!==true)throw new Error('invalid_view_proof');rows.native.page={...rows.native.page,sources:data.sources,limit:data.limit};editorPaused=false;modal.style.visibility='';box.replaceChildren();box.classList.remove('show');delete box.dataset.taskEditorProof;window.tenantTaskBridge.render();if(taskActions('native',data.task,sourceActions('native')).update!==true)window.tenantTaskBridge.readOnly();else if(fromOptions)window.tenantTaskBridge.blockOptions();else void window.tenantTaskBridge.refreshOptions();}
    catch(error){if(!relevant())return;if(error.status===403||error.status===404){delete box.dataset.taskEditorProof;modal.classList.remove('show');window.tenantTaskBridge.reset();box.textContent=text().unavailable;box.classList.add('show');if(card?.source==='native'&&card.id===id){card=null;cardRevision++;clearCardPrivate();}rows.native.rows=rows.native.rows.filter(row=>row.id!==id);void refreshSource('native',{force:true});}else{box.textContent=text().error;const retry=document.createElement('button');retry.className='outline';retry.type='button';retry.dataset.taskEditorRetry='true';retry.textContent=text().readAgain;retry.onclick=()=>{if(relevant())void proveEditor({fromOptions});};box.append(retry);}}
  }
  function conceal(){resetCardTabs();for(const id of ['nativeTaskModal','tenantTaskModal','tenantCompleteModal','taskFlowCard'])if($(id))$(id).style.visibility='hidden';}
  function enforcePrivateAccess(){for(const source of ['native','kommo'])if(rows[source].phase==='forbidden'||sourceActions(source).view===false){if(source==='native'){$('nativeTaskModal').classList.remove('show');window.tenantTaskBridge?.reset();}else window.tenantExternalTasks?.clear();if(card?.source===source){cardRevision++;card=null;$('taskFlowCard')?.classList.remove('show');clearCardPrivate();}}}
  async function proveAccess(){if(proving)return;proving=true;const serial=++proofSerial,scope=capture();paused=true;conceal();render();try{window.tenantRequestCoordinator?.reset();await window.tenantReloadProfile();if(serial!==proofSerial||scope.expected_tenant_id!==profile?.member?.tenant_id||scope.expected_user_id!==String(profile?.member?.telegram_id))return;if(profile?.member?.active!==true){clear();return;}paused=false;await refresh();enforcePrivateAccess();
      let primaryConfirmed=true;const id=$('nativeTaskId').value,formToken=window.tenantTaskBridge?.snapshot();if(id&&$('nativeTaskModal').classList.contains('show')){try{await read('native',{task_id:id});}catch(error){primaryConfirmed=false;if([403,404].includes(error.status)&&window.tenantTaskBridge?.same(formToken)){$('nativeTaskModal').classList.remove('show');window.tenantTaskBridge?.reset();}}}
      if(serial!==proofSerial||scope.expected_tenant_id!==profile?.member?.tenant_id||scope.expected_user_id!==String(profile?.member?.telegram_id))return;
      for(const [id,source] of [['nativeTaskModal','native'],['tenantTaskModal','kommo'],['tenantCompleteModal','kommo'],['taskFlowCard',card?.source]])if($(id)&&source&&sourceActions(source).view===true&&rows[source].phase==='ready'&&(id!=='nativeTaskModal'||primaryConfirmed))$(id).style.visibility='';
    }catch{if(serial===proofSerial){paused=true;render();}}finally{proving=false;if(paused){const box=$('tasksFlowNotice');box.textContent=text().auth;box.classList.add('show');const retry=document.createElement('button');retry.className='outline';retry.textContent=text().readAgain;retry.onclick=()=>proveAccess();box.append(retry);}}}
  function apply(data){const next=fingerprint(data);if(next===key&&!paused)return;const hadProfile=!!profile,same=profile?.member?.tenant_id===data?.member?.tenant_id&&String(profile?.member?.telegram_id)===String(data?.member?.telegram_id);if(hadProfile&&!same&&proving){proofSerial++;proving=false;}profile=data;key=next;paused=false;if(!same){preferredSource='native';savedStatus='open';statusWrites=Promise.resolve();}clear();preferenceRead=allowed()&&$('taskFeedSource')?loadSourcePreference():null;renderSourcePicker();window.tenantTaskBridge?.render();if(hadProfile&&!same){$('taskSearch').value='';$('taskStatus').value='open';clearTarget();if(new URL(location.href).searchParams.get('view')==='tasks'){const url=new URL(location.href);url.searchParams.delete('task_q');url.searchParams.delete('task_status');history.replaceState(history.state,'',url);}}if(!allowed()){for(const id of ['nativeTaskModal','tenantTaskModal','tenantCompleteModal']){const modal=$(id);if(modal){modal.classList.remove('show');modal.querySelector('form')?.reset();}}}else if(visible()){if(hadProfile&&same&&!proving)void proveEditor();void route();void start();}if(proving){conceal();const serial=proofSerial;Promise.resolve().then(()=>{if(proving&&serial===proofSerial)conceal();});}}
  let searchTimer;
  const rememberFilters=()=>{for(const state of Object.values(rows)){++state.serial;state.promise=null;}
    clearTimeout(searchTimer);const scope=capture();searchTimer=setTimeout(()=>{if(current(scope))void refreshSelection({force:true});},250);render();if(new URL(location.href).searchParams.get('view')==='tasks'&&!routeTarget()?.error){const url=new URL(location.href);url.searchParams.set('task_q',$('taskSearch').value);url.searchParams.set('task_status',$('taskStatus').value);history.replaceState({...history.state,taskScroll:window.scrollY||0},'',url);}};
  if($('taskFeedSource'))$('taskFeedSource').onchange=saveSourcePreference;
  $('tasksRefresh').onclick=()=>refresh();$('nativeTaskCreate').onclick=openCreateForActiveSource;$('taskSearch').oninput=rememberFilters;$('taskStatus').onchange=()=>{rememberFilters();saveStatusPreference($('taskStatus').value);};
  document.addEventListener('tenant-profile',event=>apply(event.detail));
  document.addEventListener('tenant-auth-pending',()=>{paused=true;clear();});document.addEventListener('tenant-auth-invalid',()=>{paused=true;profile=null;key='';clear();});
  document.addEventListener('tenant-language',()=>{render();renderCard();});document.addEventListener('tenant-chakra-ready',render);
  document.addEventListener('tenant-view',()=>{if(visible()){void route();void revisit();}else{abortCardRead();resetCardTabs();$('taskFlowCard')?.classList.remove('show');cardRevision++;window.tenantTaskBridge?.leave();window.tenantExternalTasks?.leave();window.tenantTaskCompletion?.leave();}});
  window.addEventListener('popstate',()=>{if(!visible()){const origin=history.state?.taskOrigin;if(origin&&origin.tenant===profile?.member?.tenant_id&&origin.actor===String(profile?.member?.telegram_id)&&['deal','company'].includes(origin.type)&&uuid(origin.id))void window.tenantTaskBridge?.restoreOrigin(origin.type,origin.id);}void route();if(visible() && selectedSources().some(source=>rows[source].query!==queryKey(filters())))void refreshSelection({force:true});});
  document.addEventListener('tenant-crm-refresh-failed',()=>{if(visible()&&allowed())for(const source of selectedSources())if(rows[source].page){rows[source].phase='stale';renderSource(source);}});
  document.addEventListener('tenant-crm-reauthorized',()=>{if(visible()&&allowed())void refreshSelection();});
  document.addEventListener('tenant-crm-cache-refresh',event=>{if(event.detail?.resource==='tasks'&&event.detail.tenant_id===profile?.member?.tenant_id&&event.detail.expected_user_id===String(profile?.member?.telegram_id)&&sourceVisible('native'))void refreshSource('native');});
  document.addEventListener('tenant-crm-sync-complete',event=>{if(event.detail?.tenant_id===profile?.member?.tenant_id&&event.detail?.resources?.includes('tasks'))void refresh();});
  document.addEventListener('keydown',event=>{const modal=$('taskFlowCard');if(!modal?.classList.contains('show')||window.tenantUnsavedClose?.active()||$('nativeContactModal')?.classList.contains('show')||$('nativeEntityCard')?.matches('.show[data-contact-return-to-origin]')||!dealOrigin&&document.querySelector('.show[data-task-deal-overlay]'))return;if(nativeCompletion){if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();if(!nativeCompletion.state.stateSaving)closeNativeCompletion({restoreFocus:true});}return;}if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();closeCard();}else if(event.key==='Tab'){const controls=[...modal.querySelectorAll('button,a,input,select,textarea')].filter(node=>!node.disabled&&node.tabIndex>=0&&!node.closest('[hidden],.crm-header-original')),first=controls[0],last=controls.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}}},true);
  const feedDraftKey=(source,scope=capture())=>'deal-feed-task:'+scope.expected_tenant_id+':'+scope.expected_user_id+':'+source.source+':'+source.id;
  function pendingDealTask(source){
    try{const p=JSON.parse(sessionStorage.getItem(feedDraftKey(source))||'null');
      return p?.from_deal?.source===source.source&&p.from_deal.id===source.id&&uuid(p.request_id)&&typeof p.text==='string'&&Number.isFinite(Date.parse(p.due_at))?p:null;
    }catch{return null;}
  }
  function feedTask(source,onSaved,isCurrent,{offlineRevision}={}){
    const words=({ru:{saved:'Задача сохранена',assignee:'У сделки нет доступного ответственного для задачи.',permission:'Нет прав назначить задачу ответственному по сделке.'},
      en:{saved:'Task saved',assignee:'This lead has no available assignee.',permission:'You cannot assign a task to the lead owner.'},
      az:{saved:'Tapşırıq saxlanıldı',assignee:'Sövdələşmənin uyğun məsul şəxsi yoxdur.',permission:'Məsul şəxsə tapşırıq təyin etmək icazəniz yoxdur.'}})[window.tenantI18n?.language];
    return {pendingText:()=>pendingDealTask(source)?.text,pendingDue:()=>pendingDealTask(source)?.due_at,canSubmit:()=>!!pendingDealTask(source),
      submit:async(textValue,due)=>{
        const scope=capture(),key=feedDraftKey(source,scope),previous=pendingDealTask(source);
        if(!allowed()||!current(scope)||!isCurrent())return {message:text().unavailable};
        const parsed=new Date(due);
        if(!previous&&(!textValue||!Number.isFinite(parsed.getTime())))return {message:text().unavailable};
        const command=previous||{request_id:crypto.randomUUID(),from_deal:source,text:textValue,due_at:parsed.toISOString(),
          ...(/^[a-f0-9]{64}$/.test(offlineRevision||'')?{offline_revision:offlineRevision}:{})};
        try{
          sessionStorage.setItem(key,JSON.stringify(command));
          const receipt=await api('/api/platform/crm/native/tasks',{scope,method:'POST',body:{...command,...identity()}});
          const task=receipt.task;
          if(!taskId('native',task?.id)||task.text!==command.text||Date.parse(task.due_at)!==Date.parse(command.due_at)||
             task.priority!=='normal'||String(task.created_by)!==scope.expected_user_id||receipt.linked_deal?.source!==source.source||
             receipt.linked_deal.id!==source.id)throw Object.assign(Error('invalid_receipt'),{unknown:true});
          sessionStorage.removeItem(key);
          let message='';
          if(isCurrent()){onSaved(task);message=saveFeedback(words?.saved||'Tapşırıq saxlanıldı');}
          void refreshSource('native',{force:true});
          return {clear:true,message};
        }catch(e){
          if(!previous&&!e.unknown&&!e.stale)sessionStorage.removeItem(key);
          return {message:e.code==='deal_assignee_unavailable'?words?.assignee:e.code==='forbidden_assignment'||e.code==='approval_required'?words?.permission:
            e.unknown||previous?text().unknown:text().unavailable};
        }
      }};
  }
  async function createForKommoDeal(leadId,isCurrent=()=>true,onDismiss=null,dealTitle=null,initialText=''){
    const scope=capture(),ident=taskId('kommo',leadId),bridge=window.tenantTaskBridge,external=window.tenantExternalTasks;
    const stillHere=()=>current(scope)&&isCurrent();
    if(!ident||!allowed()||!stillHere())return false;
    const canFallback=()=>typeof dealTitle==='string'&&typeof bridge?.openCreate==='function';
    const local=async()=>{
      if(!stillHere()||!canFallback())return false;
      // A new local task is not recovery for a previous (possibly accepted)
      // external or internal write. Check that request in its own source.
      if(external?.hasPending()||pending('native'))throw Error(text().unknown);
      let result;
      try{result=await read('native',{},scope);}
      catch(error){if(error.stale||error.code==='task_context_changed'||error.status===403||!stillHere())return false;throw error;}
      const permissions=result.sources?.find(item=>item.source==='native');
      if(!stillHere()||!canFallback()||result.source!=='native'||permissions?.view!==true||permissions.create!==true)return false;
      if(external?.hasPending()||pending('native'))throw Error(text().unknown);
      rows.native.page={...rows.native.page,sources:result.sources};
      if(bridge.canCreate?.()!==true)return false;
      const caption=({ru:'Сделка Kommo',az:'Kommo sövdələşməsi',en:'Kommo deal'}[window.tenantI18n?.language]||'Kommo');
      const reference=caption+' #'+ident+(dealTitle?' — '+dealTitle:'');
      return bridge.openCreate({initialText:(reference.slice(0,3498)+'\n\n'+initialText).slice(0,3500),
        onClose:task=>{
          if(!current(scope))return;
          if(!task){onDismiss?.();return;}
          if(!visible())queueMicrotask(()=>{if(current(scope)&&!visible())void openFromLink('native',task.id);});
        }});
    };
    let result;
    try{result=await read('kommo',{},scope);}
    catch(error){if(error.stale||error.code==='task_context_changed'||!stillHere())return false;if(!canFallback())throw error;return local();}
    if(!stillHere()||result.source!=='kommo')return false;
    const permissions=result.sources?.find(item=>item.source==='kommo');
    if(permissions?.local_completion===true||permissions?.create!==true)return local();
    rows.kommo.page={...rows.kommo.page,sources:result.sources};
    if(external?.hasPending())throw Error(text().unknown);
    let opened;
    try{opened=await external?.open({initial:{lead_id:ident,...(initialText?{text:initialText}:{})},isOriginCurrent:isCurrent,onDismiss,
      fallBackBeforeWrite:canFallback()});}
    catch(error){if(error.stale||error.code==='task_context_changed'||!stillHere())return false;throw error;}
    if(opened||!stillHere()||!canFallback())return !!opened;
    return local();
  }
  async function createForNativeDeal(deal,isCurrent,onClose,initialText=''){
    const scope=capture();
    if(!allowed()||!isCurrent())return false;
    const result=await read('native',{deal_filter:String(deal.id)},scope);
    if(!current(scope)||!isCurrent()||result.source!=='native'||result.sources?.find(item=>item.source==='native')?.create!==true)return false;
    const draft=pending('native');
    if(draft&&draft.command.deal_id!==String(deal.id))throw new Error(text().unknown);
    rows.native.page={...rows.native.page,sources:result.sources};
    return window.tenantTaskBridge?.openCreate({deal,onClose,initialText});
  }
  async function createForNativeContact(contact,isCurrent,onClose){
    const scope=capture();
    if(!uuid(contact?.id)||!current(scope)||!isCurrent()||window.tenantTaskBridge?.canCreateCustomer()!==true)return false;
    const result=await api('/api/platform/crm/native/tasks?customer_create_options='+encodeURIComponent(contact.id),{scope});
    const proof=result.customer_create;
    if(!current(scope)||!isCurrent()||proof?.contact_id!==contact.id||proof.tenant_id!==scope.expected_tenant_id||
       proof.actor_id!==scope.expected_user_id)return false;
    const draft=pending('native');
    if(draft&&(draft.command.customer_contact_id!==contact.id||draft.command.deal_id||draft.command.origin))throw Error(text().unknown);
    return window.tenantTaskBridge?.openCreate({contact,isCurrent,onClose,customerOptions:result});
  }
  async function createFromDialog(isCurrent,origin,reload){
    const bridge=window.tenantTaskBridge,scope=capture();
    if(!allowed()||!isCurrent()||!bridge?.canCreate())return false;
    const result=await read('native',{},scope);
    const actions=result.sources?.find(item=>item.source==='native');
    if(!current(scope)||!isCurrent()||!bridge.canCreate()||result.source!=='native'
      ||actions?.view!==true||actions?.create!==true)return false;
    rows.native.page={...rows.native.page,sources:result.sources};
    const draft=pending('native');
    if(draft&&JSON.stringify(draft.command.origin||null)!==JSON.stringify(origin||null))throw new Error(text().unknown);
    return bridge.openCreate({origin,onClose:task=>{if(task)reload?.();}});
  }
  window.tenantTaskFlow={createForNativeContact,showContextTask,contextLabels,renderRelated,readLinkedTasks,openLinkedTask,createFromDialog,createForKommoDeal,createForNativeDeal,feedTask,openFromDeal,archiveFromDeal,openCreateForActiveSource,start,ready:allowed,editorReady:()=>!editorPaused,beginEditor,proveEditor,openFromLink,completionId,suspendForCompletion,restoreAfterCompletion,operationMessage,refresh,refreshSource,open,edit,read,api,capture,current,identity,sourceActions,labels:text,proveAccess,pending,savePending,clearPending,saveNative,checkRequest,validCommand,commandNotice,confirmed,resumeCard:route};
  if(window.tenantProfileSnapshot)apply(window.tenantProfileSnapshot);else render();
})();
