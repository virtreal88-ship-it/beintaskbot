/* Owner pairing uses the confirmed Connect source; no WhatsApp secrets persist in the browser. */
(()=>{
  'use strict';let current=null;
  const profile=()=>window.tenantOperator?.member||window.tenantProfileSnapshot?.member;
  const identity=p=>String(p?.tenant_id||'')+':'+String(p?.telegram_id||'');
  const node=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
  const localHours=owner=>window.tenantCompanyCallHours?.state(owner)||'open';
  const quietText=()=>({ru:'Проверка звонков возобновится в рабочее время.',az:'Zəng yoxlaması iş saatlarında davam edəcək.',en:'Call checks will resume during working hours.'}[window.tenantI18n?.language]||'Zəng yoxlaması iş saatlarında davam edəcək.');
  const localMinute=()=>window.tenantCompanyCallHours?.untilMinute()||60000;
  function close(){if(!current)return;clearTimeout(current.timer);clearTimeout(current.prefTimer);current.controller?.abort();current.preferenceController?.abort();current.dialog.close();current.dialog.remove();current=null;}
  async function update(state,provision=false){
    if(current!==state||identity(profile())!==state.identity){close();return;}
    state.button.disabled=true;clearTimeout(state.timer);state.image.removeAttribute('src');state.image.hidden=true;
    if(!provision&&localHours(state.owner)!=='open'){
      state.status.textContent=quietText();state.button.disabled=false;
      if(localHours(state.owner)==='closed')state.timer=setTimeout(()=>void update(state),localMinute());
      return;
    }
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
    toggle.disabled=true;prefRetry.hidden=true;prefStatus.textContent=copy.busy;clearTimeout(state.prefTimer);
    if(enabled===undefined&&localHours(state.owner)!=='open'){
      prefStatus.textContent=quietText();
      if(localHours(state.owner)==='closed')state.prefTimer=setTimeout(()=>void preferences(state),localMinute());
      return;
    }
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
  document.addEventListener('tenant-auth-invalid',close);document.addEventListener('tenant-profile',()=>{
    if(current&&identity(profile())!==current.identity)close();
    else if(current&&localHours(current.owner)!=='open'){
      current.controller?.abort(); current.preferenceController?.abort();
      void update(current); void preferences(current);
    }
  });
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
    const paint=(sources,localState)=>{for(const icon of host.querySelectorAll('[data-call-status-channel]')){
      const channel=channels.find(c=>String(c.id)===icon.dataset.callStatusChannel),value=localState||(channel?state(channel,sources):'unknown');
      const title=(labels[window.tenantI18n?.language]||labels.az)[value];icon.classList.add('connect-call-status');icon.dataset.state=value;icon.title=title;icon.setAttribute('role','img');icon.setAttribute('aria-label',title);
      icon.innerHTML='<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M5 3h4l2 5-3 2c1.5 3 3 4.5 6 6l2-3 5 2v4c0 1-1 2-2 2C10 20 4 14 3 5c0-1 1-2 2-2Z"/></svg>';
    }};
    const refresh=async()=>{
      clearTimeout(pollTimer);if(!valid()||document.visibilityState==='hidden'||!host.querySelector('[data-call-status-channel]'))return;const request=++serial;controller?.abort();const active=new AbortController();controller=active;paint(null);
      if(!owner.tenant_id||!owner.telegram_id)return;
      const hours=window.tenantCompanyCallHours?.state(owner)||'open';
      if(hours!=='open'){
        paint(null,hours==='closed'?'outside_hours':'unknown');
        if(hours==='closed')pollTimer=setTimeout(refresh,window.tenantCompanyCallHours.untilMinute());
        return;
      }
      const timer=setTimeout(()=>active.abort(),15000);
      try{const query=new URLSearchParams({expected_tenant_id:owner.tenant_id,expected_user_id:owner.telegram_id,heartbeat:'0'});
        const response=await fetch('/api/platform/browser-calls?'+query,{method:'GET',credentials:'same-origin',cache:'no-store',signal:active.signal});
        const data=await response.json();if(!response.ok||data.success===false)throw Error('unavailable');if(valid()&&request===serial)paint(data.result?.enabled===false?[]:data.result?.sources);
      }catch{if(valid()&&request===serial)paint(null);}finally{clearTimeout(timer);if(valid()&&request===serial&&document.visibilityState!=='hidden')pollTimer=setTimeout(refresh,15000);}
    };
    const visibility=()=>{if(document.visibilityState==='hidden'){clearTimeout(pollTimer);serial++;controller?.abort();paint(null);}else void refresh();};
    const stop=()=>{paint(null);stopped=true;serial++;clearTimeout(pollTimer);controller?.abort();window.removeEventListener('pagehide',stop);document.removeEventListener('visibilitychange',visibility);document.removeEventListener('tenant-calls-updated',refresh);document.removeEventListener('tenant-auth-invalid',stop);document.removeEventListener('tenant-profile',changed);};
    const changed=()=>{if(!valid()){paint(null);stop();}else if(window.tenantCompanyCallHours)void refresh();};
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
  const profile=()=>window.tenantOperator?.member||window.tenantProfileSnapshot?.member;
  const key=p=>p?.role==='owner'&&p.tenant_id&&p.telegram_id?String(p.tenant_id)+':'+String(p.telegram_id):'';
  const l10n={
    ru:['Рабочие часы компании','WhatsApp-звонки доступны только по этому расписанию и завершаются к закрытию. Переписка работает как обычно.','Ограничить рабочими часами','Часовой пояс (например, Asia/Baku)','Сохранить график','График сохранён.','Не удалось загрузить или сохранить график.','Пн Вт Ср Чт Пт Сб Вс','Работает','Открытие','Закрытие','Повторить'],
    az:['Şirkətin iş saatları','WhatsApp zəngləri bu qrafik üzrə işləyir və iş saatı bitəndə başa çatır. Yazışma davam edir.','İş saatları ilə məhdudlaşdır','Saat qurşağı (məs., Asia/Baku)','Qrafiki saxla','Qrafik saxlanıldı.','Qrafiki yükləmək və ya saxlamaq olmadı.','B.e. Ç.a. Ç. C.a. C. Ş. B.','İş günü','Başlanğıc','Son','Yenidən yoxla'],
    en:['Company working hours','WhatsApp calls follow this schedule and end at closing time. Messages are unaffected.','Limit to working hours','Time zone (e.g. Asia/Baku)','Save hours','Hours saved.','Could not load or save the schedule.','Mon Tue Wed Thu Fri Sat Sun','Working day','Opening','Closing','Try again']
  };
  const el=(tag,txt='')=>{const e=document.createElement(tag);e.textContent=txt;return e};
  const labelled=(txt,input)=>{const label=el('label',txt+' ');label.append(input);return label};
  let mounted='',request,loaded=false;
  function refresh(){
    const owner=profile(),scope=key(owner);
    if(scope===mounted||!host.isConnected||(scope&&host.hidden))return;
    request?.abort();mounted=scope;loaded=false;
    host.querySelector('[data-company-hours]')?.remove();
    if(!scope)return;
    const t=l10n[window.tenantI18n?.language||document.documentElement.lang]||l10n.az;
    const form=el('form');form.dataset.companyHours='';form.className='form-grid';
    const on=el('input');on.type='checkbox';
    const body=el('fieldset');body.hidden=true;
    const zone=el('input');zone.value=Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Baku';zone.maxLength=80;
    body.append(labelled(t[3],zone));
    const days=t[7].split(' ').map((day,i)=>{
      const row=el('div');row.style.cssText='display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 0';
      const work=el('input'),start=el('input'),end=el('input');
      work.type='checkbox';start.type=end.type='time';work.checked=i<5;
      start.value='09:00';end.value='18:00';start.setAttribute('aria-label',day+' '+t[9]);end.setAttribute('aria-label',day+' '+t[10]);
      const active=()=>{start.disabled=end.disabled=!work.checked};
      work.onchange=active;active();
      row.append(labelled(day,work),start,end);body.append(row);
      return {work,start,end,active};
    });
    const save=el('button',t[4]);save.type='submit';save.className='primary';save.disabled=true;
    const retry=el('button',t[11]);retry.type='button';retry.hidden=true;
    const status=el('p');status.setAttribute('role','status');
    form.append(el('h2',t[0]),el('p',t[1]),labelled(t[2],on),body,save,retry,status);host.append(form);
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
    async function send(write){
      request?.abort();
      const current=new AbortController();request=current;
      const timeout=setTimeout(()=>current.abort(),12000);
      save.disabled=true;retry.hidden=true;status.textContent='';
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
        if(!response.ok||!Object.hasOwn(data,'work_hours'))throw Error(data.error||t[6]);
        if(!valid())return;
        loaded=true;paint(data.work_hours);
        if(write){
          status.textContent=data.call_policy_applied===false?{ru:'График сохранён, но сервер звонков ещё не подтвердил обновление.',az:'Qrafik saxlanıldı, lakin zəng serveri yeniləməni hələ təsdiqləməyib.',en:'Hours saved, but the call service has not confirmed the update.'}[window.tenantI18n?.language]||'Qrafik saxlanıldı, lakin zəng serveri yeniləməni hələ təsdiqləməyib.':t[5];
          const snapshot=window.tenantProfileSnapshot;
          if(key(snapshot?.member)===scope)snapshot.call_work_hours={known:true,schedule:data.work_hours};
          document.dispatchEvent(new CustomEvent('tenant-calls-updated'));
        }
      }catch(error){if(valid()){status.textContent=error.name==='AbortError'?t[6]:error.message;retry.hidden=loaded;}}
      finally{clearTimeout(timeout);if(valid())save.disabled=!loaded;}
    }
    form.onsubmit=e=>{e.preventDefault();if(loaded)void send(true)};
    retry.onclick=()=>void send(false);void send(false);
  }
  document.addEventListener('tenant-profile',refresh);
  new MutationObserver(refresh).observe(host,{attributes:true,attributeFilter:['hidden']});
  document.addEventListener('tenant-auth-invalid',()=>{request?.abort();mounted='';host.querySelector('[data-company-hours]')?.remove()});
  document.addEventListener('tenant-language-change',()=>{mounted='';refresh();});
  refresh();
})();
