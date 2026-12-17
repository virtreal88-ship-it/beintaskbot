/* Owner pairing uses the confirmed Connect source; no WhatsApp secrets persist in the browser. */
(()=>{
  'use strict';let current=null;
  const profile=()=>window.tenantOperator?.member||window.tenantProfileSnapshot?.member;
  const identity=p=>String(p?.tenant_id||'')+':'+String(p?.telegram_id||'');
  const node=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
  function close(){if(!current)return;clearTimeout(current.timer);current.controller?.abort();current.preferenceController?.abort();current.dialog.close();current.dialog.remove();current=null;}
  async function update(state,provision=false){
    if(current!==state||identity(profile())!==state.identity){close();return;}
    state.button.disabled=true;clearTimeout(state.timer);state.image.removeAttribute('src');state.image.hidden=true;
    const q=new URLSearchParams({expected_tenant_id:state.owner.tenant_id,expected_user_id:state.owner.telegram_id});
    const controller=new AbortController();state.controller=controller;const timeout=setTimeout(()=>controller.abort(),30000);
    try{
      const response=await fetch('/api/platform/call-sources/'+encodeURIComponent(state.channel)+'?'+q,{method:provision?'POST':'GET',credentials:'same-origin',cache:'no-store',signal:controller.signal,
        headers:provision?{'Content-Type':'application/json'}:undefined,body:provision?JSON.stringify({confirm_source_pairing:true}):undefined});
      const payload=await response.json();if(!response.ok)throw new Error(payload.error||'Не удалось проверить подключение');
      if(current!==state||identity(profile())!==state.identity)return;
      const result=payload.result;
      if(result.unified){state.title.textContent='WhatsApp источника';state.info.textContent='Один QR подключает сообщения и звонки этого номера. История и доступ сотрудников сохраняются.';}
      const labels={not_configured:'Звонки для источника ещё не подключены.',provisioning:'Подготавливаем сервер звонков…',pairing:'Откройте WhatsApp нужного номера → Связанные устройства → Привязать устройство.',ready:'Звонки подключены. Сотрудники с доступом к этому источнику могут звонить из диалога.',offline:'Номер привязан, но соединение с WhatsApp временно потеряно.',identity_mismatch:'Подключён другой номер. Звонки заблокированы: номер должен совпадать с источником.'};
      state.status.textContent=(result.phone?'Номер источника: +'+result.phone+'. ':'')+(labels[result.state]||'Проверяем подключение…');
      if(result.unified&&result.state==='ready')state.status.textContent=result.activation_pending?'Номер подключён. Отправка будет доступна после проверки переноса источника.':'Сообщения и звонки подключены через единый WhatsApp.';
      state.button.hidden=result.state==='ready';state.button.textContent=result.state==='not_configured'?'Подключить звонки':'Обновить QR';
      if(result.state==='pairing'&&/^[A-Za-z0-9+/=]{16,24000}$/.test(result.qr||'')){state.image.src='data:image/png;base64,'+result.qr;state.image.hidden=false;}
      if(result.state==='ready')document.dispatchEvent(new CustomEvent('tenant-calls-updated',{detail:{channel_id:state.channel}}));
      if((result.state!=='ready'||result.activation_pending)&&result.state!=='not_configured'&&result.state!=='identity_mismatch')state.timer=setTimeout(()=>void update(state),5000);
    }catch(error){if(current===state){state.status.textContent=error.name==='AbortError'?'Сервер ещё не ответил. Можно повторить проверку.':error.message;state.timer=setTimeout(()=>void update(state),10000);}}
    finally{clearTimeout(timeout);if(current===state)state.button.disabled=false;}
  }
  const preferenceCopy={
    ru:{title:'Звонки WhatsApp для всей компании',desc:'Выключает новые звонки в CRM. Переписка, история и текущие разговоры не меняются.',enabled:'Звонки включены',disabled:'Звонки выключены',busy:'Проверяем настройку…',error:'Не удалось подтвердить настройку звонков. Проверяем текущее состояние.',retry:'Проверить снова'},
    az:{title:'Şirkət üzrə WhatsApp zəngləri',desc:'CRM-də yeni zəngləri söndürür. Yazışma, tarixçə və cari zənglər dəyişmir.',enabled:'Zənglər aktivdir',disabled:'Zənglər söndürülüb',busy:'Ayar yoxlanılır…',error:'Zəng ayarını təsdiqləmək olmadı. Cari vəziyyət yoxlanılır.',retry:'Yenidən yoxla'},
    en:{title:'Company-wide WhatsApp calls',desc:'Turns off new calls in CRM. Chats, history and calls in progress are unaffected.',enabled:'Calls are on',disabled:'Calls are off',busy:'Checking settings…',error:'Could not confirm the call setting. Checking the current state.',retry:'Check again'}
  };
  async function preferences(state,enabled){
    const {toggle,prefStatus,prefRetry,copy}=state;
    const valid=()=>current===state&&identity(profile())===state.identity&&profile()?.role==='owner';
    if(!valid())return;
    toggle.disabled=true;prefRetry.hidden=true;prefStatus.textContent=copy.busy;
    const q=new URLSearchParams({expected_tenant_id:state.owner.tenant_id,expected_user_id:state.owner.telegram_id});
    const controller=new AbortController();state.preferenceController=controller;
    const timeout=setTimeout(()=>controller.abort(),12000);
    try{
      const response=await fetch('/api/platform/browser-calls/preferences?'+q,{
        method:enabled===undefined?'GET':'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,
        headers:enabled===undefined?undefined:{'Content-Type':'application/json'},
        body:enabled===undefined?undefined:JSON.stringify({enabled})
      });
      const payload=await response.json();
      if(!response.ok||typeof payload.result?.enabled!=='boolean')throw Error('unconfirmed');
      if(!valid())return;
      toggle.checked=payload.result.enabled;toggle.disabled=false;
      prefStatus.textContent=toggle.checked?copy.enabled:copy.disabled;
      if(enabled!==undefined)document.dispatchEvent(new CustomEvent('tenant-calls-updated'));
    }catch{
      if(!valid())return;
      if(enabled!==undefined){void preferences(state);return;}
      prefStatus.textContent=copy.error;prefRetry.hidden=false;
    }finally{clearTimeout(timeout);}
  }
  function open(channel){
    if(profile()?.role!=='owner'||!/^[0-9a-f-]{36}$/i.test(channel))return;
    close();const dialog=node('dialog');dialog.className='browser-call-panel';dialog.setAttribute('aria-label','Звонки источника WhatsApp');
    const title=node('h2','Звонки источника'),dismiss=node('button','×');dismiss.type='button';dismiss.className='browser-call-close';dismiss.setAttribute('aria-label','Закрыть настройки звонков');dismiss.onclick=close;
    const status=node('p','Проверяем источник…');status.setAttribute('role','status');const image=node('img');image.alt='QR подключения звонков WhatsApp';image.hidden=true;image.style.cssText='display:block;max-width:100%;width:240px;margin:auto';
    const info=node('p','Номер звонка будет совпадать с источником диалога. Переписки и существующее подключение не меняются. Записи обеих сторон хранятся 30 дней.');
    const button=node('button','Подключить звонки');button.type='button';button.className='primary';
    const copy=preferenceCopy[window.tenantI18n?.language]||preferenceCopy.az;
    const settings=node('fieldset'),legend=node('legend',copy.title),label=node('label',copy.title+' ');
    const toggle=node('input');toggle.type='checkbox';toggle.disabled=true;label.append(toggle);
    const prefStatus=node('p',copy.busy);prefStatus.setAttribute('role','status');
    const prefRetry=node('button',copy.retry);prefRetry.type='button';prefRetry.hidden=true;
    settings.append(legend,node('p',copy.desc),label,prefStatus,prefRetry);
    dialog.append(dismiss,title,status,image,info,button,settings);document.body.append(dialog);
    current={dialog,title,info,status,image,button,channel,toggle,prefStatus,prefRetry,copy,owner:{...profile()},identity:identity(profile())};const state=current;
    button.onclick=()=>void update(state,true);dialog.addEventListener('cancel',event=>{event.preventDefault();close();});dialog.showModal();toggle.onchange=()=>void preferences(state,toggle.checked);prefRetry.onclick=()=>void preferences(state);void preferences(state);void update(state);
  }
  document.addEventListener('click',event=>{const button=event.target.closest('[data-connect-calls]');if(button)open(button.dataset.connectCalls);});
  document.addEventListener('tenant-auth-invalid',close);document.addEventListener('tenant-profile',()=>{if(current&&identity(profile())!==current.identity)close();});
  window.addEventListener('pagehide',close);
})();

/* Passive inventory indicators: this endpoint never pairs, provisions or heartbeats. */
(()=>{
  const mounts=new WeakMap();
  const phone=value=>String(value||'').replace(/\D/g,'');
  const identity=member=>JSON.stringify([member?.tenant_id,member?.telegram_id]);
  const labels={ru:{paused:'Звонки отключены владельцем',outside_hours:'Звонки вне рабочих часов компании недоступны',online:'Звонки подключены',offline:'Звонки: источник не в сети',pilot_online:'Звонки: тестовое подключение активно',pilot_offline:'Звонки: тестовое подключение не в сети',unavailable:'Звонки недоступны для этого источника',unknown:'Статус подключения звонков неизвестен',mismatch:'Звонки: номер источника не совпадает'},az:{paused:'Zəngləri şirkət sahibi söndürüb',outside_hours:'Şirkətin iş saatlarından kənar zənglər əlçatan deyil',online:'Zənglər qoşulub',offline:'Zənglər: mənbə oflayndır',pilot_online:'Zənglər: sınaq bağlantısı aktivdir',pilot_offline:'Zənglər: sınaq bağlantısı oflayndır',unavailable:'Bu mənbə üçün zənglər əlçatan deyil',unknown:'Zəng bağlantısının statusu məlum deyil',mismatch:'Zənglər: mənbənin nömrəsi uyğun deyil'},en:{paused:'Calls are off for this company',outside_hours:'Calls are unavailable outside company working hours',online:'Calls connected',offline:'Calls: source offline',pilot_online:'Calls: test connection online',pilot_offline:'Calls: test connection offline',unavailable:'Calls unavailable for this source',unknown:'Call connection status unknown',mismatch:'Calls: source number mismatch'}};
  function state(channel,sources){
    if(!Array.isArray(sources))return 'unknown';
    const matches=sources.filter(s=>String(s.channel_id)===String(channel.id));
    if(!matches.length)return 'unavailable';if(matches.length!==1||channel.phoneConflict)return 'unknown';
    const source=matches[0];if(source.outside_work_hours===true)return 'outside_hours';if(source.admission_paused===true)return 'paused';const number=phone(channel.phone),actual=phone(source.number);
    if(!number||!actual)return 'unknown';if(number!==actual)return 'mismatch';
    if(source.permanent===false)return source.online===true?'pilot_online':source.online===false?'pilot_offline':'unknown';if(source.permanent!==true)return 'unknown';
    return source.online===true?'online':source.online===false?'offline':'unknown';
  }
  function mount(host,channels,member,options={}){
    mounts.get(host)?.();let stopped=false,serial=0,controller,pollTimer;
    const owner={...member},scope=identity(owner);
    const valid=()=>!stopped&&host.isConnected&&options.isCurrent?.()!==false&&(!window.tenantProfileSnapshot?.member||identity(window.tenantProfileSnapshot.member)===scope);
    const paint=sources=>{for(const icon of host.querySelectorAll('[data-call-status-channel]')){
      const channel=channels.find(c=>String(c.id)===icon.dataset.callStatusChannel),value=channel?state(channel,sources):'unknown';
      const title=(labels[window.tenantI18n?.language]||labels.az)[value];icon.classList.add('connect-call-status');icon.dataset.state=value;icon.title=title;icon.setAttribute('role','img');icon.setAttribute('aria-label',title);
      icon.innerHTML='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M5 3h4l2 5-3 2c1.5 3 3 4.5 6 6l2-3 5 2v4c0 1-1 2-2 2C10 20 4 14 3 5c0-1 1-2 2-2Z"/></svg>';
    }};
    const refresh=async()=>{
      clearTimeout(pollTimer);if(!valid()||document.visibilityState==='hidden'||!host.querySelector('[data-call-status-channel]'))return;const request=++serial;controller?.abort();const active=new AbortController();controller=active;paint(null);
      if(!owner.tenant_id||!owner.telegram_id)return;
      const timer=setTimeout(()=>active.abort(),15000);
      try{const query=new URLSearchParams({expected_tenant_id:owner.tenant_id,expected_user_id:owner.telegram_id,heartbeat:'0'});
        const response=await fetch('/api/platform/browser-calls?'+query,{method:'GET',credentials:'same-origin',cache:'no-store',signal:active.signal});
        const data=await response.json();if(!response.ok||data.success===false)throw Error('unavailable');if(valid()&&request===serial)paint(data.result?.enabled===false?[]:data.result?.sources);
      }catch{if(valid()&&request===serial)paint(null);}finally{clearTimeout(timer);if(valid()&&request===serial&&document.visibilityState!=='hidden')pollTimer=setTimeout(refresh,15000);}
    };
    const visibility=()=>{if(document.visibilityState==='hidden'){clearTimeout(pollTimer);serial++;controller?.abort();paint(null);}else void refresh();};
    const stop=()=>{paint(null);stopped=true;serial++;clearTimeout(pollTimer);controller?.abort();window.removeEventListener('pagehide',stop);document.removeEventListener('visibilitychange',visibility);document.removeEventListener('tenant-calls-updated',refresh);document.removeEventListener('tenant-auth-invalid',stop);document.removeEventListener('tenant-profile',changed);};
    const changed=()=>{if(!valid()){paint(null);stop();}};
    mounts.set(host,stop);window.addEventListener('pagehide',stop);document.addEventListener('visibilitychange',visibility);document.addEventListener('tenant-calls-updated',refresh);document.addEventListener('tenant-auth-invalid',stop);document.addEventListener('tenant-profile',changed);
    void refresh();return stop;
  }
  window.tenantCallSourceIndicators={mount,state};
})();

/* Company Settings owns the schedule; source settings never define a second one. */
(()=>{
  'use strict';
  const host=document.getElementById('companyManagement');
  if(!host)return;
  const list=document.getElementById('companyManagementList');
  const profile=()=>window.tenantOperator?.member||window.tenantProfileSnapshot?.member;
  const key=p=>p?.role==='owner'&&p.active!==false&&p.tenant_id&&p.telegram_id?String(p.tenant_id)+':'+String(p.telegram_id):'';
  const l10n={
    ru:{
      title:'Мои компании',summary:'Здесь можно менять названия компаний и удалять тестовые компании. Основную и текущую компании удалить нельзя.',
      loading:'Загрузка компаний…',empty:'У вас пока нет компаний.',listError:'Не удалось загрузить список компаний.',
      current:'Текущая',primary:'Основная',created:'Создана',warning:'Связанные данные',name:'Название компании',rename:'Переименовать',remove:'Удалить тестовую компанию',
      confirmRename:'Сохранить',cancelRename:'Отмена',renameFailed:'Не удалось переименовать компанию.',removeFailed:'Не удалось удалить компанию.',confirmRemove:'Данные тестовой компании будут удалены. Продолжить?',confirmId:'Для подтверждения введите ID компании точно как указано:',none:'Нет',
      hours:'Рабочие часы компании',detail:'Расписание действует только для новых WhatsApp-звонков. Переписка и текущие разговоры не прерываются.',
      limit:'Ограничить звонки рабочими часами',zone:'Часовой пояс',save:'Сохранить график',saved:'График сохранён.',
      hoursLoading:'Загрузка графика…',hoursSaving:'Сохраняем график…',hoursLoadError:'Не удалось загрузить график звонков.',hoursSaveError:'Не удалось сохранить график. Проверьте часовой пояс и время.',
      days:['Пн','Вт','Ср','Чт','Пт','Сб','Вс'],working:'Рабочий день',start:'Открытие',end:'Закрытие',retry:'Повторить'
    },
    az:{
      title:'Şirkətlərim',summary:'Şirkətlərin adını dəyişə və sınaq şirkətlərini silə bilərsiniz. Əsas və cari şirkət silinmir.',
      loading:'Şirkətlər yüklənir…',empty:'Hələ şirkətiniz yoxdur.',listError:'Şirkət siyahısını yükləmək olmadı.',
      current:'Cari',primary:'Əsas',created:'Yaradılıb',warning:'Əlaqəli məlumatlar',name:'Şirkətin adı',rename:'Adı dəyiş',remove:'Sınaq şirkətini sil',
      confirmRename:'Saxla',cancelRename:'Ləğv et',renameFailed:'Şirkətin adını dəyişmək olmadı.',removeFailed:'Şirkəti silmək olmadı.',confirmRemove:'Sınaq şirkətinin məlumatları silinəcək. Davam edilsin?',confirmId:'Təsdiq üçün şirkətin ID-sini olduğu kimi daxil edin:',none:'Yoxdur',
      hours:'Şirkətin iş saatları',detail:'Qrafik yalnız yeni WhatsApp zənglərinə aiddir. Yazışma və cari zənglər dayanmır.',
      limit:'Zəngləri iş saatları ilə məhdudlaşdır',zone:'Saat qurşağı',save:'Qrafiki saxla',saved:'Qrafik saxlanıldı.',
      hoursLoading:'Qrafik yüklənir…',hoursSaving:'Qrafik saxlanılır…',hoursLoadError:'Zəng qrafikini yükləmək olmadı.',hoursSaveError:'Qrafiki saxlamaq olmadı. Saat qurşağını və vaxtı yoxlayın.',
      days:['B.e.','Ç.a.','Ç.','C.a.','C.','Ş.','B.'],working:'İş günü',start:'Başlanğıc',end:'Son',retry:'Yenidən yoxla'
    },
    en:{
      title:'My companies',summary:'Rename companies or delete test companies here. The primary and current companies cannot be deleted.',
      loading:'Loading companies…',empty:'You do not have any companies yet.',listError:'Could not load your companies.',
      current:'Current',primary:'Primary',created:'Created',warning:'Related data',name:'Company name',rename:'Rename',remove:'Delete test company',
      confirmRename:'Save',cancelRename:'Cancel',renameFailed:'Could not rename the company.',removeFailed:'Could not delete the company.',confirmRemove:'The test company and its data will be deleted. Continue?',confirmId:'To confirm, enter the company ID exactly as shown:',none:'None',
      hours:'Company working hours',detail:'The schedule applies only to new WhatsApp calls. Messages and calls already in progress are unaffected.',
      limit:'Limit calls to working hours',zone:'Time zone',save:'Save hours',saved:'Hours saved.',
      hoursLoading:'Loading hours…',hoursSaving:'Saving hours…',hoursLoadError:'Could not load call hours.',hoursSaveError:'Could not save the schedule. Check the time zone and hours.',
      days:['Mon','Tue','Wed','Thu','Fri','Sat','Sun'],working:'Working day',start:'Opening',end:'Closing',retry:'Try again'
    }
  };
  const warningNames={
    ru:{'əməkdaş':'Сотрудники','WhatsApp kanalı':'Каналы WhatsApp','AI bağlantısı/agent ayarları':'Настройки ИИ',
      'sövdələşmə':'Сделки','tapşırıq':'Задачи','çat mesajı':'Сообщения','maliyyə qeydi':'Финансовые записи',
      'mesaj göndəriş qeydi':'Записи отправки сообщений','əməliyyat tarixçəsi':'История операций','bildiriş tarixçəsi':'История уведомлений'},
    en:{'əməkdaş':'Employees','WhatsApp kanalı':'WhatsApp channels','AI bağlantısı/agent ayarları':'AI configuration',
      'sövdələşmə':'Deals','tapşırıq':'Tasks','çat mesajı':'Messages','maliyyə qeydi':'Finance records',
      'mesaj göndəriş qeydi':'Message delivery records','əməliyyat tarixçəsi':'Activity history','bildiriş tarixçəsi':'Notification history'}
  };
  const lang=()=>window.tenantI18n?.language||document.documentElement.lang||'az';
  const copy=()=>l10n[lang()]||l10n.az;
  const el=(tag,txt='',className='')=>{const e=document.createElement(tag);e.textContent=txt;if(className)e.className=className;return e};
  const labelled=(txt,input,className='')=>{const label=el('label','',className),caption=el('span',txt);label.append(caption,input);return {label,caption}};
  function warnings(row) {
    const dictionary=warningNames[lang()];
    return (Array.isArray(row.warnings)?row.warnings:[]).map(value=>{
      const text=String(value), match=/^(\d+)\s+(.+)$/.exec(text);
      if(!dictionary)return text;
      if(match&&dictionary[match[2]])return dictionary[match[2]]+': '+match[1];
      return dictionary[text]||text;
    });
  }
  function date(value) {
    if(!value)return '—';
    const result=new Date(value);
    if(!Number.isFinite(result.getTime()))return '—';
    return new Intl.DateTimeFormat(lang(),{dateStyle:'medium'}).format(result);
  }

  document.head.append(el('style',"\n#companyManagement{display:grid;gap:12px;min-width:0}\n#companyManagement[hidden],#companyManagement [hidden]{display:none!important}\n#companyManagement>h2,#companyManagement>p{margin:0}\n#companyManagement>p{color:var(--muted,var(--app-muted))}\n#companyManagementList{display:grid;gap:8px;min-width:0}\n#companyManagement .co-settings-company,#companyManagement .co-settings-hours{border:1px solid var(--line,var(--app-line));border-radius:12px;padding:14px;min-width:0}\n#companyManagement .co-settings-company{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:12px 20px;align-items:start}\n#companyManagement .co-settings-company-info,#companyManagement .co-settings-company-actions,#companyManagement .co-settings-company-field,#companyManagement .co-settings-zone{display:grid;gap:6px;min-width:0}\n#companyManagement .co-settings-company-heading{display:flex;flex-wrap:wrap;gap:6px;align-items:center;overflow-wrap:anywhere}\n#companyManagement .co-settings-badge{font-size:11px;font-weight:650;border:1px solid var(--line,var(--app-line));border-radius:999px;padding:1px 8px;color:var(--muted,var(--app-muted))}\n#companyManagement .co-settings-badge[data-current]{background:var(--brand-soft,var(--app-accent-soft));border-color:transparent;color:var(--brand,var(--app-brand))}\n#companyManagement .co-settings-id{display:block;overflow-wrap:anywhere;color:var(--muted,var(--app-muted));font-size:12px}\n#companyManagement :is(.co-settings-company-meta,.co-settings-list-status){margin:0;color:var(--muted,var(--app-muted));font-size:13px}\n#companyManagement .co-settings-company-field,#companyManagement .co-settings-zone{margin:0;color:var(--muted,var(--app-muted));font-size:13px}\n#companyManagement .co-settings-zone{max-width:320px}\n#companyManagement .co-settings-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:flex-end}\n#companyManagement :is(.co-settings-company-field,.co-settings-zone,.co-settings-day) input:not([type=checkbox]){margin:0;width:100%;min-width:0;box-sizing:border-box}\n#companyManagement .co-settings-hours{display:grid;gap:12px;margin:0}\n#companyManagement .co-settings-hours-head{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,auto);gap:10px 22px;align-items:center}\n#companyManagement .co-settings-hours-head h3,#companyManagement .co-settings-hours-head p{margin:0}\n#companyManagement .co-settings-hours-head h3{font-size:16px}\n#companyManagement .co-settings-hours-head p{margin-top:4px;color:var(--muted,var(--app-muted))}\n#companyManagement .co-settings-hours-toggle{display:flex;gap:8px;align-items:center;margin:0;min-width:0;font-size:13px;font-weight:600;cursor:pointer}\n#companyManagement .co-settings-hours-toggle input[type=checkbox]{appearance:none;flex:0 0 34px;width:34px;height:20px;margin:0;padding:0;border-radius:999px;border:1px solid var(--line,var(--app-line));background:var(--card,var(--app-surface));display:grid;align-items:center;cursor:pointer}\n#companyManagement .co-settings-hours-toggle input[type=checkbox]::before{content:'';width:14px;height:14px;border-radius:50%;margin-left:2px;background:var(--muted,var(--app-muted))}\n#companyManagement .co-settings-hours-toggle input[type=checkbox]:checked{background:var(--brand,var(--app-brand,#167fa7));border-color:transparent}\n#companyManagement .co-settings-hours-toggle input[type=checkbox]:checked::before{background:#fff;transform:translateX(14px)}\n#companyManagement .co-settings-hours-toggle input[type=checkbox]:focus-visible{outline:2px solid var(--brand,var(--app-brand,#167fa7));outline-offset:2px}\n#companyManagement .co-settings-hours-toggle input[type=checkbox]:disabled{opacity:.55;cursor:not-allowed}\n#companyManagement .co-settings-hours-body{border:0;border-top:1px solid var(--line,var(--app-line));padding:12px 0 0;margin:0;min-inline-size:0;display:grid;gap:10px}\n#companyManagement .co-settings-days{display:grid;gap:4px;max-width:510px}\n#companyManagement .co-settings-day{display:grid;grid-template-columns:minmax(65px,.85fr) repeat(2,minmax(0,1fr));gap:6px 10px;align-items:center;min-width:0}\n#companyManagement .co-settings-day-head{color:var(--muted,var(--app-muted));font-size:12px;font-weight:600}\n#companyManagement .co-settings-day-label{display:flex;flex-direction:row-reverse;justify-content:flex-end;gap:8px;align-items:center;margin:0;font-size:13px}\n#companyManagement .co-settings-day-label input[type=checkbox]{width:auto;margin:0;accent-color:var(--brand,var(--app-brand,#167fa7))}\n#companyManagement .co-settings-hours-foot{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between}\n#companyManagement .co-settings-hours-foot .co-settings-actions{margin-inline-start:auto}\n#companyManagement .co-settings-hours-status{font-size:13px;margin:0;color:var(--muted,var(--app-muted))}\n#companyManagement .co-settings-hours-status:empty{display:none}\n#companyManagement .co-settings-hours-status[data-state=error]{border-inline-start:2px solid var(--danger,#b75d52);padding-inline-start:8px}\n@media(max-width:720px){#companyManagement .co-settings-company,#companyManagement .co-settings-hours-head{grid-template-columns:minmax(0,1fr)}\n  #companyManagement .co-settings-company,#companyManagement .co-settings-hours{padding:12px}\n  #companyManagement .co-settings-actions button{max-width:100%;white-space:normal}\n  #companyManagement .co-settings-day{gap:5px}\n  #companyManagement .co-settings-day input[type=time]{padding-inline:5px}\n}\n"));
  document.head.append(el('style', `
#profileQuickActions:has(#profileCurrentCompanyRename:not(:empty)){display:grid;grid-template-columns:minmax(0,1fr) auto;width:min(100%,32rem);align-items:end}
#profileCurrentCompanyRename{min-width:0;max-width:100%}
#profileCurrentCompanyRename>div{display:flex;justify-content:flex-end;min-width:0}
#profileCurrentCompanyRename [hidden]{display:none!important}
#profileCurrentCompanyRename .co-current-company-editor{display:grid;grid-template-columns:minmax(0,1fr) auto auto;width:100%;min-width:0;align-items:center;gap:8px;margin:0}
#profileCurrentCompanyRename .co-current-company-editor input{min-width:0;width:100%;max-width:100%;height:36px;box-sizing:border-box;margin:0;padding:0 10px;border:1px solid var(--line,var(--app-line,#d9dfe3));border-radius:8px;background:var(--card,var(--app-surface,#fff));color:var(--ink,#18332c);font:inherit;font-size:14px}
#profileCurrentCompanyRename .co-current-company-editor input:focus-visible{outline:2px solid var(--brand,var(--app-brand,#167fa7));outline-offset:1px}
#profileCurrentCompanyRename button{height:36px;min-height:36px;padding:0 10px;font-size:13px;white-space:nowrap}
@media(max-width:540px){#profileQuickActions:has(#profileCurrentCompanyRename:not(:empty)){grid-template-columns:minmax(0,1fr);justify-items:end}
#profileCurrentCompanyRename{width:100%}
#profileCurrentCompanyRename .co-current-company-editor{gap:5px}
#profileCurrentCompanyRename button{padding-inline:7px}}

`));
  let currentRename=null,renameControl=null;
  const clearRename=()=>{currentRename=null;renameControl?.root.remove();renameControl=null;};
  const validRename=value=>value===currentRename&&key(profile())===value.scope;
  function mountRename(){
    const value=currentRename,slot=document.getElementById('profileCurrentCompanyRename');
    if(!value||!slot||!validRename(value))return;
    if(renameControl?.root.parentNode===slot)return;
    const root=el('div'),open=el('button','','outline'),form=el('form','','co-current-company-editor');
    open.type='button';open.setAttribute('aria-expanded','false');form.hidden=true;
    const input=el('input');input.maxLength=120;input.required=true;input.value=value.company.name;
    const save=el('button','','primary'),cancel=el('button','','outline');
    save.type='submit';cancel.type='button';
    const update=()=>{const t=copy();open.textContent=t.rename;input.setAttribute('aria-label',t.name);save.textContent=t.confirmRename;cancel.textContent=t.cancelRename};
    const setOpen=editing=>{form.hidden=!editing;open.hidden=editing;open.setAttribute('aria-expanded',String(editing));(editing?input:open).focus({preventScroll:true});if(editing)input.select()};
    open.onclick=()=>{if(validRename(value))setOpen(true)};
    cancel.onclick=()=>{input.value=value.company.name;setOpen(false)};
    form.onkeydown=e=>{if(e.key==='Escape'&&!save.disabled){e.preventDefault();cancel.click()}};
    form.onsubmit=async e=>{
      e.preventDefault();
      const name=input.value.trim();
      if(!validRename(value)||!name||save.disabled)return;
      if(name===value.company.name){setOpen(false);return;}
      save.disabled=cancel.disabled=input.disabled=true;
      try{
        const ok=await value.rename(value.company,name);
        if(ok===true&&key(profile())===value.scope){
          if(visibleValue())setOpen(false);
          document.dispatchEvent(new CustomEvent('tenant-current-company-renamed',{detail:{tenant_id:value.company.id,name}}));
        }
      }finally{
        if(visibleValue())save.disabled=cancel.disabled=input.disabled=false;
      }
    };
    const visibleValue=()=>validRename(value)&&root.isConnected;
    form.append(input,save,cancel);root.append(open,form);slot.append(root);
    renameControl={root,update};update();
  }
  new MutationObserver(mountRename).observe(document.body,{childList:true,subtree:true});
  const title=host.querySelector(':scope > h2'), intro=host.querySelector(':scope > p');
  let rowLocalizers=[],emptyState='loading',emptyNode=list?.querySelector('.sub'),localizeSchedule=null;
  function localize(){
    const t=copy();
    if(title)title.textContent=t.title;
    if(intro)intro.textContent=t.summary;
    if(emptyNode)emptyNode.textContent=t[emptyState];
    rowLocalizers.forEach(fn=>fn());renameControl?.update();
    localizeSchedule?.();
  }
  function listStatus(state) {
    if(!list)return;
    clearRename();
    if(title)title.hidden=false;if(intro)intro.hidden=false;list.hidden=false;
    rowLocalizers=[];emptyState=state;
    emptyNode=el('p',copy()[state],'co-settings-list-status');
    emptyNode.dataset.state=state;emptyNode.setAttribute('role','status');
    list.replaceChildren(emptyNode);
  }
  function renderCompanies(rows,{rename,remove}){
    if(!list)return;
    rowLocalizers=[];emptyNode=null;
    if(!Array.isArray(rows)||!rows.length){listStatus('empty');return;}
    const owner=profile(),scope=key(owner);
    const currentCompany=scope&&rows.find(company=>company.is_current===true&&String(company.id)===String(owner.tenant_id));
    if(currentCompany){
      if(currentRename?.scope!==scope||currentRename.company.name!==currentCompany.name){
        clearRename();currentRename={scope,company:currentCompany,rename};
      }else Object.assign(currentRename,{company:currentCompany,rename});
      mountRename();
    }else clearRename();
    const fragment=document.createDocumentFragment();
    for(const company of rows){
      if(company===currentCompany||company.is_current===true||String(company.id)===String(owner?.tenant_id))continue;
      const card=el('article','','co-settings-company');
      const info=el('div','','co-settings-company-info');
      const heading=el('div','','co-settings-company-heading');
      const name=el('strong',company.name);
      const current=el('span','','co-settings-badge'),primary=el('span','','co-settings-badge');
      if(company.is_current){current.dataset.current='';heading.append(name,current);}else heading.append(name);
      if(company.is_primary)heading.append(primary);
      const id=el('code','ID: '+company.id,'co-settings-id');
      const created=el('p','','co-settings-company-meta');
      const warning=el('p','','co-settings-company-meta');
      if(!company.warnings?.length)warning.hidden=true;
      info.append(heading,id,created,warning);
      const form=el('div','','co-settings-company-actions');
      const field=el('input');field.value=company.name;field.maxLength=120;
      field.dataset.companyName=company.id;
      const edit=labelled('',field,'co-settings-company-field');
      const actions=el('div','','co-settings-actions');
      const renameButton=el('button','','outline');renameButton.type='button';renameButton.dataset.companyRename=company.id;
      const removeButton=el('button','','outline danger');removeButton.type='button';removeButton.dataset.companyDelete=company.id;
      renameButton.onclick=()=>rename(company,field.value.trim());
      removeButton.onclick=()=>{
        const t=copy(),summary=warnings(company).join(' · ')||t.none;
        if(!confirm(t.confirmRemove+'\n\n'+name.textContent+'\nID: '+company.id+'\n'+t.warning+': '+summary))return;
        const typed=prompt(t.confirmId+'\n'+company.id);
        if(typed===company.id)return remove(company,typed);
      };
      actions.append(renameButton);
      if(company.can_delete)actions.append(removeButton);
      form.append(edit.label,actions);
      card.append(info,form);fragment.append(card);
      rowLocalizers.push(()=>{
        const t=copy();current.textContent=t.current;primary.textContent=t.primary;
        created.textContent=t.created+': '+date(company.created_at);
        warning.textContent=t.warning+': '+warnings(company).join(' · ');
        edit.caption.textContent=t.name;renameButton.textContent=t.rename;removeButton.textContent=t.remove;
      });
    }
    const hasOthers=fragment.childElementCount>0;
    if(title)title.hidden=!hasOthers;if(intro)intro.hidden=!hasOthers;list.hidden=!hasOthers;
    list.replaceChildren(fragment);localize();
  }
  window.tenantCompanySettingsUI={render:renderCompanies,fail:()=>listStatus('listError'),copy};
  let mounted='',request,loaded=false;
  function refresh(){
    const owner=profile(),scope=key(owner);
    if(currentRename&&currentRename.scope!==scope)clearRename();
    if(scope===mounted||!host.isConnected||(scope&&host.hidden))return;
    request?.abort();mounted=scope;loaded=false;localizeSchedule=null;
    host.querySelector('[data-company-hours]')?.remove();
    if(!scope)return;
    const form=el('form','','co-settings-hours');form.dataset.companyHours='';
    const header=el('div','','co-settings-hours-head'),heading=el('div');
    const hoursTitle=el('h3');hoursTitle.id='companyHoursTitle';
    const detail=el('p');detail.id='companyHoursDetail';
    form.setAttribute('aria-labelledby',hoursTitle.id);
    heading.append(hoursTitle,detail);
    const on=el('input');on.type='checkbox';on.setAttribute('role','switch');on.setAttribute('aria-describedby',detail.id);
    const toggle=labelled('',on,'co-settings-hours-toggle');
    header.append(heading,toggle.label);
    const body=el('fieldset','','co-settings-hours-body');body.hidden=true;body.id='companyHoursFields';
    on.setAttribute('aria-controls',body.id);
    const zone=el('input');zone.value=Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Baku';zone.maxLength=80;zone.placeholder='Asia/Baku';
    const zoneField=labelled('',zone,'co-settings-zone');body.append(zoneField.label);
    const grid=el('div','','co-settings-days');
    const tableHead=el('div','','co-settings-day co-settings-day-head');
    const working=el('span'),opening=el('span'),closing=el('span');
    tableHead.append(working,opening,closing);grid.append(tableHead);
    const days=Array.from({length:7},(_,i)=>{
      const row=el('div','','co-settings-day');
      const work=el('input'),start=el('input'),end=el('input');
      work.type='checkbox';start.type=end.type='time';work.checked=i<5;
      start.value='09:00';end.value='18:00';
      const day=labelled('',work,'co-settings-day-label');
      const active=()=>{start.disabled=end.disabled=!work.checked};
      work.onchange=active;active();
      row.append(day.label,start,end);grid.append(row);
      return {day,work,start,end,active};
    });
    body.append(grid);
    const save=el('button','','primary');save.type='submit';save.disabled=true;
    const retry=el('button','','outline');retry.type='button';retry.hidden=true;
    const footer=el('div','','co-settings-hours-foot'),actions=el('div','','co-settings-actions');
    const status=el('p','','co-settings-hours-status');status.setAttribute('role','status');status.setAttribute('aria-live','polite');
    actions.append(retry,save);footer.append(status,actions);
    form.append(header,body,footer);host.append(form);
    on.onchange=()=>{body.hidden=!on.checked};
    const id={expected_tenant_id:owner.tenant_id,expected_user_id:owner.telegram_id};
    const paint=work=>{
      on.checked=!!work;body.hidden=!on.checked;
      if(work){zone.value=work.timezone;work.days.forEach((day,i)=>{
        const row=days[i];row.work.checked=!!day;
        if(day){row.start.value=day.start;row.end.value=day.end;}
        row.active();
      });}
    };
    let statusKey='';
    const setStatus=(message,style='')=>{
      statusKey=message;status.dataset.state=style;status.textContent=message?copy()[message]:'';
    };
    localizeSchedule=()=>{
      const t=copy();
      hoursTitle.textContent=t.hours;detail.textContent=t.detail;toggle.caption.textContent=t.limit;
      zoneField.caption.textContent=t.zone;save.textContent=t.save;retry.textContent=t.retry;
      working.textContent=t.working;opening.textContent=t.start;closing.textContent=t.end;
      days.forEach((row,i)=>{const day=t.days[i];row.day.caption.textContent=day;
        row.work.setAttribute('aria-label',day+' · '+t.working);
        row.start.setAttribute('aria-label',day+' · '+t.start);row.end.setAttribute('aria-label',day+' · '+t.end);
      });
      setStatus(statusKey,status.dataset.state);
    };
    localizeSchedule();
    async function send(write){
      request?.abort();
      const current=new AbortController();request=current;
      const timeout=setTimeout(()=>current.abort(),12000);
      save.disabled=true;on.disabled=true;retry.hidden=true;
      form.setAttribute('aria-busy','true');setStatus(write?'hoursSaving':'hoursLoading');
      const query=new URLSearchParams({resource:'work_hours',...id});
      const valid=()=>form.isConnected&&key(profile())===scope&&request===current;
      try{
        const payload=write?{action:'work_hours',...id,work_hours:on.checked?{
          timezone:zone.value.trim(),days:days.map(d=>d.work.checked?{start:d.start.value,end:d.end.value}:null)
        }:null}:null;
        const response=await fetch('/api/platform/companies/manage?'+query,{
          method:write?'POST':'GET',credentials:'same-origin',cache:'no-store',signal:current.signal,
          headers:write?{'Content-Type':'application/json'}:undefined,body:write?JSON.stringify(payload):undefined
        });
        const data=await response.json();
        if(!response.ok||!Object.hasOwn(data,'work_hours'))throw Error('hours_unavailable');
        if(!valid())return;
        loaded=true;paint(data.work_hours);
        setStatus(write?'saved':'',write?'success':'');
        if(write)document.dispatchEvent(new CustomEvent('tenant-calls-updated'));
      }catch{if(valid()){setStatus(write?'hoursSaveError':'hoursLoadError','error');retry.hidden=loaded;}}
      finally{clearTimeout(timeout);if(valid()){save.disabled=!loaded;on.disabled=!loaded;form.setAttribute('aria-busy','false');}}
    }
    form.onsubmit=e=>{e.preventDefault();if(loaded&&!save.disabled)void send(true)};
    retry.onclick=()=>void send(false);void send(false);
  }
  document.addEventListener('tenant-profile',refresh);
  new MutationObserver(refresh).observe(host,{attributes:true,attributeFilter:['hidden']});
  document.addEventListener('tenant-auth-invalid',()=>{request?.abort();mounted='';localizeSchedule=null;host.querySelector('[data-company-hours]')?.remove();listStatus('loading')});
  for(const type of ['tenant-language','tenant-language-change'])document.addEventListener(type,localize);
  localize();refresh();
  window.tenantLoadOwnedCompaniesUI?.();
})();
