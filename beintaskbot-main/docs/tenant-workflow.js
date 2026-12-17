/* Owner workflow editor. All choices and rights belong to the current tenant. */
(() => {
  const $ = id => document.getElementById(id);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const roles = {owner:'Şirkət sahibi',admin:'Administrator',manager:'Vərəq istifadəçisi',worker:'İcraçı',master:'Usta'};
  let session, config, baseline, catalog = {pipelines:[],users:[]}, loaded = false, loading = false, epoch = 0;
  const ownerScope = data => data?.member?.role === 'owner' && data.member.active !== false ?
    JSON.stringify([data.member.tenant_id, data.member.telegram_id]) : '';
  function reset() {
    epoch++; session=null; config=null; baseline=null; catalog={pipelines:[],users:[]}; loaded=false; loading=false;
    $('workflowPanel')?.remove();
  }
  async function api(path, data) {
    const response = await fetch(path, {credentials:'same-origin',cache:'no-store',
      ...(data ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)} : {})});
    const result = await response.json();
    if(!response.ok || !result.success) throw new Error(result.error || 'Ayarlar yüklənmədi.');
    return result;
  }
  function policies() {
    return Object.fromEntries((config.policies || []).map(row => [row.policy_key,row.value]));
  }
  function check(name, label, on) {
    return `<label class="wf-check"><input type="checkbox" data-wf="${escape(name)}" ${on ? 'checked' : ''}>${escape(label)}</label>`;
  }
  function install(data) {
    if(ownerScope(session) !== ownerScope(data)) reset();
    if(!ownerScope(data)) return;
    session = data;
    if($('workflowPanel')) return;
    const host = $('profile-company-settings') || document.querySelector('#view-settings > .grid');
    if(!host) return;
    document.head.insertAdjacentHTML('beforeend', `<style>
      .wf-wide{grid-column:1/-1}.wf-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}
      .wf-tabs button[aria-selected=true]{background:#e6f6ed;border-color:#73b59e}
      .wf-pane[hidden]{display:none}.wf-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}
      .panel .wf-check{display:flex;align-items:center;gap:8px;margin:8px 0;font-weight:500}
      .panel .wf-check input{width:auto;flex-shrink:0}.wf-card{border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:12px}
      .wf-card summary{cursor:pointer;font-weight:650}.wf-card h3{margin:0 0 10px}.wf-hint{font-size:12px;color:var(--muted)}
      .wf-footer{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:16px}.wf-result{font-size:13px;white-space:pre-wrap}
      .wf-notification-row{display:grid;grid-template-columns:minmax(0,1fr) 70px 50px;gap:8px;align-items:center;border-bottom:1px solid var(--line);padding:7px 0;font-size:13px}
      .wf-notification-row[hidden]{display:none}.panel .wf-notification-row label{display:flex;justify-content:center;margin:0}.panel .wf-notification-row input{width:auto}
    </style>`);
    host.insertAdjacentHTML('beforeend', `<article class="panel owner-only wf-wide" id="workflowPanel">
      <h2>İş qaydaları</h2><p>Vərəqləri və şirkət qaydalarını buradan idarə edin.</p>
      <button class="outline" id="wfLoad" type="button">Ayarları aç</button>
      <div id="wfEditor" hidden><div class="wf-tabs" role="tablist">
        <button class="outline" data-wf-tab="pipelines" role="tab" aria-selected="true">Vərəqlər və mərhələlər</button>

        <button class="outline" data-wf-tab="rules" role="tab" aria-selected="false">İş qaydaları</button>
      </div><div id="wf-pipelines" class="wf-pane"></div><div id="wf-rules" class="wf-pane" hidden></div><button class="outline" id="wfAddLocalPipeline" type="button">+ BeinOne vərəqi yarat</button>
      <div class="wf-footer"><button class="primary" id="wfSave" type="button">Ayarları saxla</button><span class="wf-hint">Dəyişikliklər növbəti sorğudan etibarən tətbiq olunur.</span></div></div>
      <div id="wfResult" class="wf-result" role="status" aria-live="polite"></div></article>`);
    const invite = $('inviteRole');
    if(invite && ![...invite.options].some(option => option.value === 'admin')) invite.insertAdjacentHTML('beforeend','<option value="admin">Administrator</option>');
    $('wfLoad').onclick = load;
    $('wfSave').onclick = save;
    $('wfAddLocalPipeline').onclick = addLocalPipeline;
    $('workflowPanel').querySelectorAll('[data-wf-tab]').forEach(button => button.onclick = () => {
      $('workflowPanel').querySelectorAll('[data-wf-tab]').forEach(tab => tab.setAttribute('aria-selected',String(tab === button)));
      $('workflowPanel').querySelectorAll('.wf-pane').forEach(pane => {pane.hidden = pane.id !== 'wf-'+button.dataset.wfTab;});
      $('wfAddLocalPipeline').hidden=button.dataset.wfTab!=='pipelines';
    });
  }
  function combinedPipelines() {
    const saved = new Map((config.pipelines || []).map(row => [String(row.pipeline_id),row]));
    const selected = new Map((((session.member.onboarding || {}).pipeline || {}).selected || []).map(row => [String(row.id),row]));
    const all = new Map(catalog.pipelines.map(row => [String(row.pipeline_id),row]));
    for(const row of config.pipelines || []) if(!all.has(String(row.pipeline_id))) all.set(String(row.pipeline_id), {...row,stages:[]});
    return [...all.values()].map(row => {
      const prior = saved.get(String(row.pipeline_id));
      const stageMap = new Map((row.stages || []).map(stage => [String(stage.stage_id), stage]));
      for(const stage of config.stages || []) if(String(stage.pipeline_id) === String(row.pipeline_id)) stageMap.set(String(stage.stage_id),stage);
      return {...row, ...prior, active:prior ? prior.active : (row.native ? true : selected.has(String(row.pipeline_id))),
        stages:[...stageMap.values()].map(stage => ({...stage, settings:{...(stage.settings || {}), visible: stage.settings?.visible ?? (!selected.get(String(row.pipeline_id))?.stage_ids?.length || selected.get(String(row.pipeline_id)).stage_ids.includes(Number(stage.stage_id)))}}))};
    });
  }
  async function load() {
    if(loading) return;
    const revision=epoch;
    loading=true; $('wfLoad').disabled=true; $('wfLoad').textContent='Yüklənir…'; $('wfResult').textContent='';
    try {
      const [me, workflow, choices] = await Promise.all([api('/api/platform/me'),api('/api/platform/workflow'),api('/api/platform/workflow/catalog')]);
      if(revision!==epoch || ownerScope(me)!==ownerScope(session)) return;
      session=me; config=workflow; catalog=choices;
      render(); baseline=otherFields(); loaded=true; $('wfEditor').hidden=false; $('wfLoad').textContent='Kommo siyahısını yenilə';
      $('wfResult').textContent=(choices.warnings || []).join('\n');
    } catch(error) { if(revision===epoch){$('wfResult').textContent=error.message; $('wfLoad').textContent='Yenidən yoxla';} }
    finally {if(revision===epoch){loading=false; $('wfLoad').disabled=false;}}
  }
  function render() {
    const rows=combinedPipelines(), rules=policies(), members=(session.members || []).filter(member => member.active);
    const memberOptions=members.map(member => `<option value="${escape(member.telegram_id)}">${escape(member.display_name)}</option>`).join('');
    const taskMemberOptions=members.filter(member=>member.role==='owner'||(member.permissions||[]).includes('tasks')).map(member=>`<option value="${escape(member.telegram_id)}">${escape(member.display_name)}</option>`).join('');
    $('wf-pipelines').innerHTML=rows.map(row => `<details class="wf-card" data-pipeline="${escape(row.pipeline_id)}">
      <summary>${escape(row.name)}</summary>${check('active','Bu vərəq aktivdir',row.active)}
      <label>Vərəqin sahibi<select data-owner><option value="">Təyin edilməyib</option>${memberOptions}</select></label>
      <p class="wf-hint">Bu tenant vərəqi BeinOne-da saxlanılır; Kommo dəyişdirilmir.</p><button class="outline" type="button" data-add-stage="${escape(row.pipeline_id)}">+ Mərhələ</button>
      ${(row.stages || []).map(stage => `<div class="wf-grid wf-card" data-stage="${escape(stage.stage_id)}">
        <div>${check('visible',stage.name,stage.settings?.visible !== false)}</div>
        <label>Sıra<input type="number" data-sort value="${Number(stage.sort_order) || 0}" min="0"></label>
        <label>Növ<select data-stage-type><option value="open">İşdə</option><option value="won">Uğurlu</option><option value="lost">İmtina</option></select></label>
        <label class="wf-wide"><input type="checkbox" data-native-task-enabled ${stage.settings?.native_task?.enabled ? 'checked' : ''}> Mərhələyə daxil olduqda BeinOne tapşırığı yarat</label>
        <label class="wf-wide">Tapşırıq mətni<input data-native-task-text maxlength="3500" value="${escape(stage.settings?.native_task?.text || '')}" placeholder="Müştəri ilə əlaqə saxla"></label>
        <label>İcraçı<select data-native-task-responsible><option value="">Sövdələşmənin məsulu</option>${taskMemberOptions}</select></label>
        <label>Son tarix (gün)<input type="number" data-native-task-days min="0" max="365" value="${Number(stage.settings?.native_task?.due_days ?? 1)}"></label></div>`).join('')}</details>`).join('') || '<p>BeinOne vərəqi yaradın; Kommo bağlantısı tələb olunmur.</p>';
    rows.forEach(row => {
      const element=$('wf-pipelines').querySelector(`[data-pipeline="${CSS.escape(String(row.pipeline_id))}"]`);
      element.querySelector('[data-owner]').value=String(row.owner_telegram_id || '');
      (row.stages || []).forEach(stage => {element.querySelector(`[data-stage="${CSS.escape(String(stage.stage_id))}"] [data-stage-type]`).value=stage.stage_type || 'open';});
    });
    $('wf-pipelines').querySelectorAll('[data-add-stage]').forEach(button=>button.onclick=()=>{const pipeline=rows.find(row=>String(row.pipeline_id)===button.dataset.addStage);if(!pipeline)return;pipeline.stages.push({stage_id:String(nextLocalId()),name:'Yeni mərhələ',sort_order:pipeline.stages.length,stage_type:'open',settings:{visible:true}});catalog.pipelines=[...catalog.pipelines.filter(row=>String(row.pipeline_id)!==String(pipeline.pipeline_id)),pipeline];render();});
    const priority = rules.new_company_priority || {enabled:false,days:30,queues:[]};
    const priorityCopy = ({
      ru:['Приоритет новых компаний','Включить','Дней с начала работы','Очереди','Компании','Клиенты','Диалоги','Обращения','Сделки','Задачи','Заказы'],
      az:['Yeni şirkətlərin prioriteti','Aktiv et','İşə başladıqdan sonra gün sayı','Növbələr','Şirkətlər','Müştərilər','Dialoqlar','Müraciətlər','Sövdələşmələr','Tapşırıqlar','Sifarişlər'],
      en:['New company priority','Enable','Days from start date','Queues','Companies','Contacts','Conversations','Support cases','Leads','Tasks','Orders']
    })[window.tenantI18n?.language || 'az'];
    const priorityQueues = ['companies','customers','dialogs','support','deals','tasks','hot_orders'];
    $('wf-rules').innerHTML=`
      <p class="wf-hint">${escape(({ru:'Доступ к воронкам и ИИ: Компания → Сотрудники → карточка сотрудника → Права.',az:'Vərəqlərə və süni intellektə giriş: Şirkət → Əməkdaşlar → əməkdaş kartı → Hüquqlar.',en:'Pipeline and AI access: Company → Employees → employee card → Rights.'})[window.tenantI18n?.language] || 'Vərəqlərə və süni intellektə giriş: Şirkət → Əməkdaşlar → əməkdaş kartı → Hüquqlar.')}</p>
      <fieldset data-company-priority-settings>
        <legend>${escape(priorityCopy[0])}</legend>
        <label class="wf-check"><input type="checkbox" data-priority-enabled ${priority.enabled?'checked':''}>${escape(priorityCopy[1])}</label>
        <label>${escape(priorityCopy[2])}<input type="number" data-priority-days min="1" max="3652058" value="${Number(priority.days)}" required></label>
        <div>${escape(priorityCopy[3])}</div>
        <div class="wf-grid">${priorityQueues.map((queue,index)=>'<label class="wf-check"><input type="checkbox" data-priority-queue="'+queue+'" '+(priority.queues.includes(queue)?'checked':'')+'>'+escape(priorityCopy[index+4])+'</label>').join('')}</div>
      </fieldset>
      <h3>Tapşırıq təsdiqləri</h3><div data-task-rules>${check('creation_requires_admin','Yaradılarkən təsdiq tələb olunur',rules.task_approval?.creation_requires_admin)}${check('completion_requires_admin','Tamamlanarkən təsdiq tələb olunur',rules.task_approval?.completion_requires_admin)}${check('self_created_exempt','Özünə yaradılmış tapşırıq təsdiq tələb etmir',rules.task_approval?.self_created_exempt !== false)}</div>
      <h3>Sövdələşmələr</h3><div data-deal-rules>${check('requires_admin','Tamamlanarkən təsdiq tələb olunur',rules.deal_completion?.requires_admin)}</div>
      <div data-hot-rules>${window.tenantHotOrderSettings.render(rules.hot_orders || {}, config.hot_order_catalog_usage)}</div>
      <h3>Maliyyə</h3><p class="wf-hint">Valyuta: AZN. Əməliyyatlar real bank köçürməsi deyil. Köhnə balanslar dəyişmir.</p><div data-finance-rules>${check('allow_negative_balances','Mənfi balansa icazə ver',rules.finance?.allow_negative_balances===true)}</div>
      <h3>Şirkətin bildiriş məhdudiyyətləri</h3><div data-notifications>${Object.entries({...Object.fromEntries((session.capabilities?.notification_events || []).map(event=>[event.key,true])),telegram:true,push:true,...session.member.notification_rules,...rules.notifications}).map(([key,on])=>check(key,({telegram:'Telegram kanalı',push:'Push kanalı'})[key] || (session.capabilities?.notification_events || []).find(event=>event.key === key)?.label || key,on)).join('')}</div>
      <p class="wf-hint">SaaS: tapşırıq təyini, gecikmə, yeni sövdələşmə və daxil olan mesajlar üçün Telegram/Push qoşulub. Hər əməkdaş üçün hadisə və kanalı ayrıca seçin. Təsdiqin nəticəsi yalnız sorğunu yaradan əməkdaşa gəlir. Köhnə məlumatlar toplu göndərilmir.</p>`;
    window.tenantHotOrderSettings.install($('wf-rules').querySelector('[data-hot-rules]'));
  }
  // Compare the existing form in memory. Never submit pipeline IDs, tariffs,
  // service fields, or other drafts as part of this one-checkbox operation.
  function otherFields() {
    const host=$('workflowPanel');
    return JSON.stringify([...host.querySelectorAll('#wf-pipelines input,#wf-pipelines select,#wf-pipelines textarea,#wf-rules input,#wf-rules select,#wf-rules textarea')]
      .filter(node=>!node.matches('[data-hot-compensation-enabled]'))
      .map(node=>[node.type,node.value,/^(checkbox|radio)$/.test(node.type)?node.checked:null,
        node.closest('[data-pipeline]')?.dataset.pipeline,node.closest('[data-stage]')?.dataset.stage,
        node.closest('[data-hot-service]')?.dataset.hotService,node.closest('[data-hot-location]')?.dataset.hotLocation,
        node.dataset.wf,node.dataset.priorityQueue]));
  }
  const compensationControl=()=>$('wf-rules')?.querySelector('[data-hot-compensation-enabled]');
  window.tenantWorkflowDraftIsDirty=()=>{
    if(!loaded||!$('workflowPanel')||baseline===null||baseline===undefined)return true;
    const control=compensationControl();
    return (control&&control.checked!==(policies().hot_orders?.compensation_enabled===true))
      ||otherFields()!==baseline;
  };
  const mixedChanges=()=>({
    ru:'Чтобы изменить начисления, сохраните только этот переключатель. Остальные правки не отправлены.',
    az:'Hesablamanı dəyişmək üçün yalnız bu seçimi saxlayın. Digər dəyişikliklər göndərilmədi.',
    en:'Save the compensation switch on its own. Your other edits have not been submitted.',
  })[window.tenantI18n?.language]||'Hesablamanı dəyişmək üçün yalnız bu seçimi saxlayın. Digər dəyişikliklər göndərilmədi.';
  async function saveCompensation(control,revision,scope,confirmSaved){
    const next=control.checked, expected=policies().hot_orders?.compensation_enabled===true;
    if(otherFields()!==baseline)throw new Error(mixedChanges());
    const tenant=String(session.member.tenant_id), actor=String(session.member.telegram_id);
    const {order_compensation:receipt}=await api('/api/platform/workflow',{
      order_compensation:{expected,enabled:next},expected_tenant_id:tenant,expected_user_id:actor});
    if(revision!==epoch||ownerScope(session)!==scope)return;
    if(receipt?.tenant_id!==tenant||receipt?.actor_id!==actor||receipt.compensation_enabled!==next)
      throw new Error('Saxlanma təsdiqlənmədi. Səhifəni yeniləyin.');
    const hot=(config.policies||[]).find(row=>row.policy_key==='hot_orders');
    if(hot)hot.value={...hot.value,compensation_enabled:next};
    else config.policies=[...(config.policies||[]),{policy_key:'hot_orders',value:{compensation_enabled:next}}];
    // Do not repaint or reset unrelated drafts typed during this request.
    if(window.tenantWorkflowDraftIsDirty()===false)window.tenantProfileSettingsWrite?.('workflow')?.();
    else confirmSaved?.();
    $('wfResult').textContent='Ayarlar saxlanıldı.';
  }
  let localIdCounter=0;
  function nextLocalId(){localIdCounter++;return Math.floor(1000000000+Math.random()*8000000000000000);}
  function addLocalPipeline(){const name=prompt('Yeni BeinOne vərəqinin adı:');if(!name||!name.trim())return;const id=String(nextLocalId()),stage={stage_id:String(nextLocalId()),name:'Yeni',sort_order:0,stage_type:'open',settings:{visible:true}};catalog.pipelines.push({pipeline_id:id,name:name.trim().slice(0,180),active:true,owner_telegram_id:null,stages:[stage],settings:{provider:'beintaskbot'},native:true});render();}
  const flags = root => Object.fromEntries([...root.querySelectorAll('input[data-wf]')].map(input => [input.dataset.wf,input.checked]));
  async function save() {
    if(!loaded || loading) return;
    const revision=epoch, scope=ownerScope(session);
    const confirmSaved=window.tenantProfileSettingsWrite?.('workflow');
    loading=true; $('wfSave').disabled=true; $('wfSave').textContent='Saxlanılır…'; $('wfResult').textContent='';
    try {
      const comp=compensationControl(), expected=policies().hot_orders?.compensation_enabled===true;
      if(comp&&comp.checked!==expected){
        await saveCompensation(comp,revision,scope,confirmSaved);
        return;
      }
      if(comp&&otherFields()===baseline){
        confirmSaved?.();
        return;
      }
      const rows=combinedPipelines(), nextRules={...policies()}, nextPipelines=[], nextStages=[];
      $('wf-pipelines').querySelectorAll('[data-pipeline]').forEach(card => {
        const row=rows.find(p=>String(p.pipeline_id)===card.dataset.pipeline);
        nextPipelines.push({...row,stages:undefined,active:card.querySelector('[data-wf="active"]').checked,owner_telegram_id:Number(card.querySelector('[data-owner]').value) || null});
        card.querySelectorAll('[data-stage]').forEach(stage => {
          const original=row.stages.find(s=>String(s.stage_id)===stage.dataset.stage);
          nextStages.push({...original,pipeline_id:row.pipeline_id,sort_order:Number(stage.querySelector('[data-sort]').value),stage_type:stage.querySelector('[data-stage-type]').value,settings:{...original.settings,visible:stage.querySelector('[data-wf="visible"]').checked,native_task:{enabled:stage.querySelector('[data-native-task-enabled]').checked,text:stage.querySelector('[data-native-task-text]').value.trim(),responsible_id:Number(stage.querySelector('[data-native-task-responsible]').value)||null,due_days:Number(stage.querySelector('[data-native-task-days]').value||1)}}});
        });
      });
      delete nextRules.members;
      nextRules.task_approval=flags($('wf-rules').querySelector('[data-task-rules]'));
      nextRules.deal_completion=flags($('wf-rules').querySelector('[data-deal-rules]'));
      nextRules.hot_orders=window.tenantHotOrderSettings.read($('wf-rules').querySelector('[data-hot-rules]'),nextRules.hot_orders || {});
      const priorityForm = $('wf-rules').querySelector('[data-company-priority-settings]');
      const priority = {
        enabled:priorityForm.querySelector('[data-priority-enabled]').checked,
        days:Number(priorityForm.querySelector('[data-priority-days]').value),
        queues:[...priorityForm.querySelectorAll('[data-priority-queue]:checked')].map(node=>node.dataset.priorityQueue)
      };
      if (!Number.isInteger(priority.days) || priority.days < 1 || priority.days > 3652058) {
        throw new Error(({ru:'Укажите срок в днях.',en:'Enter a whole number of days.',az:'Müddəti günlə göstərin.'})[window.tenantI18n?.language] || 'Enter a whole number of days.');
      }
      if (nextRules.new_company_priority || priority.enabled || priority.days !== 30 || priority.queues.length) nextRules.new_company_priority=priority;
      nextRules.finance={...(nextRules.finance || {}),currency:'AZN',...flags($('wf-rules').querySelector('[data-finance-rules]'))};
      nextRules.notifications=flags($('wf-rules').querySelector('[data-notifications]'));
      const saved=await api('/api/platform/workflow',{pipelines:nextPipelines,stages:nextStages,policies:nextRules,
        expected_tenant_id:String(session.member.tenant_id),expected_user_id:String(session.member.telegram_id)});
      if(revision!==epoch) return;
      // The POST already confirms persistence. Do not rely on another profile
      // fetch or collapse every open pipeline to acknowledge this save.
      const opened=new Set([...$('wf-pipelines').querySelectorAll('details[open][data-pipeline]')].map(node=>node.dataset.pipeline));
      config=saved;
      render(); baseline=otherFields();
      confirmSaved?.();
      $('wf-pipelines').querySelectorAll('details[data-pipeline]').forEach(node=>{node.open=opened.has(node.dataset.pipeline);});
      $('wfResult').textContent='Ayarlar saxlanıldı.';
      try {
        const me=await api('/api/platform/me');
        if(revision===epoch&&ownerScope(me)===scope){session=me;document.dispatchEvent(new CustomEvent('tenant-profile',{detail:session}));}
      } catch { /* A subsequent profile refresh does not undo the confirmed write. */ }
    } catch(error) { if(revision===epoch) $('wfResult').textContent='Saxlama tamamlanmadı: '+error.message; }
    finally {if(revision===epoch){loading=false;$('wfSave').disabled=false;$('wfSave').textContent='Ayarları saxla';}}
  }
  let receivedProfile=false;
  document.addEventListener('tenant-profile',event=>{receivedProfile=true;install(event.detail);});
  for (const type of ['tenant-auth-invalid','tenant-auth-pending'])
    document.addEventListener(type,()=>{receivedProfile=true;reset();});
  if(window.tenantProfileSnapshot) install(window.tenantProfileSnapshot);
  else api('/api/platform/me').then(data=>{if(!receivedProfile) install(data);}).catch(()=>{});
})();
