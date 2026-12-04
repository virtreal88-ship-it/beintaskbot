import React, {useEffect, useRef, useState} from 'react';
import {Button, Stack, Text} from '@chakra-ui/react';

const labels = {
  disabled:'Автоматический транспорт TikTok выключен до подтверждения допустимости доступа.',
  disconnected:'Аккаунт ещё не подключён.', pairing:'Подтвердите вход в приложении TikTok по QR-коду.',
  pairing_elsewhere:'Подключение уже открыто в другой карточке.',
  confirming:'QR-код отсканирован. Проверяем подключение аккаунта.',
  login_required:'TikTok не подтвердил вход. Требуется повторное подключение.',
  connected:'Аккаунт подключён. Переписка доступна в разделе «Диалоги».',
  browser_unavailable:'Серверный Chromium не запустился. Проверьте среду запуска шлюза.',
  resuming:'Восстанавливается серверная сессия.', sync_error:'Не удалось завершить обновление переписки. Уже загруженные сообщения доступны в «Диалогах».'
};

const qrReasons = {
  scan_try_later:'TikTok выдал QR, но попросил отложить проверку сканирования.',
  issue_try_later:'TikTok временно отложил выдачу QR.',
  provider_busy:'Сервис входа TikTok временно недоступен.',
  rate_limited:'TikTok временно ограничил частоту запросов на вход.',
  http_denied:'TikTok отказал шлюзу в доступе к авторизации.',
  declined:'TikTok сообщил, что попытка входа отклонена или отменена.',
  verification_required:'TikTok запросил дополнительную проверку входа.',
  owner_window_expired:'Время входа истекло. Серверное окно закрыто.',
  inbox_owner_unverified:'Сообщения TikTok открылись. Шлюзу пока не удалось подтвердить владельца аккаунта.',
  post_scan_unconfirmed:'QR отсканирован. TikTok не подтвердил вход в серверном браузере.',
  provider_error:'TikTok вернул ошибку авторизации.'
};

function clockText(seconds) {
  return Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
}

export function TikTokConnection({profile}) {
  const [data,setData]=useState(null), [error,setError]=useState(''), [busy,setBusy]=useState(false);
  const [now,setNow]=useState(0);
  const [windowKey,setWindowKey]=useState('');
  const controls=useRef(null);
  const {tenant_id,telegram_id}=profile.member;
  useEffect(()=>{
    const member={tenant_id,telegram_id};
    let session;
    function start() {
      const abort=new AbortController();
      const params={account:'1',card:crypto.randomUUID()};
      let timer, sequence=0, connecting=false, mutating=false;
      async function request(action) {
        const version=++sequence;
        const sent=performance.now();
        try {
          const state=await window.tenantTikTokDialogs.api(member,params,action?{action}:null,abort.signal);
          if(abort.signal.aborted || version!==sequence)return;
          if(!['pairing','confirming'].includes(state.state))connecting=false;
          const received=performance.now();
          if(!state.owner_window)setWindowKey('');
          setNow(received);
          setData({...state,deadline:sent+(state.qr_remaining_ms||0),
            windowDeadline:sent+(state.window_remaining_ms||0),
            retryDeadline:received+(state.retry_remaining_ms||0)});
          setError('');
        } catch {
          if(!abort.signal.aborted && version===sequence)setError(action?'Не удалось изменить подключение.':'Шлюз TikTok временно недоступен.');
        }
      }
      async function read() {
        const version=sequence+1;
        await request(null);
        if(!abort.signal.aborted && version===sequence)timer=setTimeout(read,1800);
      }
      controls.current=async (action)=>{
        if(mutating || abort.signal.aborted)return;
        mutating=true;
        clearTimeout(timer);
        setBusy(true);
        if(action==='connect')connecting=true;
        // Prevent an earlier status read from scheduling a second poll loop.
        if(action==='window'){
          try{
            const grant=await window.tenantTikTokDialogs.api(member,params,{action},abort.signal);
            if(!abort.signal.aborted)setWindowKey(grant.window_key||'');
          }catch{if(!abort.signal.aborted)setError('Окно подтверждения уже недоступно.');}
        }else await request(action);
        mutating=false;
        if(!abort.signal.aborted){setBusy(false);clearTimeout(timer);void read();}
      };
      session=()=>{
        abort.abort();clearTimeout(timer);
        controls.current=null;
        if(connecting)void window.tenantTikTokDialogs.api(member,params,{action:'close'},undefined,true).catch(()=>{});
      };
      setData(null);setBusy(false);setError('');setWindowKey('');
      void read();
    }
    function leave(){session?.();session=null;}
    function restore(e){if(e.persisted && !session)start();}
    start();
    window.addEventListener('pagehide',leave);
    window.addEventListener('pageshow',restore);
    return ()=>{window.removeEventListener('pagehide',leave);window.removeEventListener('pageshow',restore);leave();};
  },[tenant_id,telegram_id]);
  const paused=(data?.retry_remaining_ms||0)>0;
  const ticking=Boolean(data?.qr || windowKey)||paused;
  useEffect(()=>{
    if(!ticking)return;
    const tick=setInterval(()=>setNow(performance.now()),250);
    return ()=>clearInterval(tick);
  },[ticking]);
  const seconds=Math.max(0,Math.ceil(((data?.deadline||0)-now)/1000));
  const retrySeconds=Math.max(0,Math.ceil(((data?.retryDeadline||0)-now)/1000));
  const windowSeconds=Math.max(0,Math.ceil(((data?.windowDeadline||0)-now)/1000));
  const finalEvent=data?.state==='login_required' && data.last_pairing?.site_event;
  const reason=finalEvent||data?.retry_reason;
  const nativeEvent=data?.owner_window && data.last_pairing?.site_event;
  const nativeLabel=nativeEvent==='inbox_owner_unverified'?qrReasons.inbox_owner_unverified:
    nativeEvent==='verification_required'?'TikTok ожидает подтверждение владельца в серверном браузере.':
    nativeEvent==='server_sign_in'?'Войдите на странице TikTok в серверном браузере. Оставьте карточку открытой до подтверждения подключения.':
    nativeEvent==='post_scan_check'?'QR отсканирован. Для подтверждения на странице TikTok откройте серверный браузер.':
    nativeEvent==='native_wait'?'TikTok продолжает вход на своей странице. Можно открыть серверный браузер.':'';
  const act=action=>controls.current?.(action);
  const batch=data?.history_batch;
  const partial=data?.state==='sync_error'&&batch?.unavailable>0
    ? `Аккаунт подключён. За последнее обновление удалось прочитать историю ${batch.checked-batch.unavailable} из ${batch.checked} проверенных чатов.`:'';
  const opening=data?.server_sign_in&&data.state==='confirming'&&!data.owner_window?'Открываем вход в серверном браузере…':'';
  return <Stack gap="3" data-tiktok-connection="">
    <Text role="status">{nativeLabel||opening||partial||qrReasons[reason]||labels[data?.state]||'Загрузка…'}</Text>
    {batch?.directory_incomplete&&<Text>Список остальных чатов обновлён частично.</Text>}
    {['post_scan_unconfirmed','provider_error','owner_window_expired'].includes(finalEvent) && Number.isInteger(data.last_pairing.qr_error_code) &&
      <Text>Код ответа TikTok: {data.last_pairing.qr_error_code}</Text>}
    {error&&<Text role="alert">{error}</Text>}
    {data?.handle&&<Text>@{data.handle}</Text>}
    {data?.owner_window && (data.window_remaining_ms==null || windowSeconds>0) && (windowKey ? <>
      <Text>Ключ временного окна: <strong>{windowKey}</strong></Text>
      <a href="http://127.0.0.1:16951/vnc.html#autoconnect=true&resize=scale&host=&path=websockify" target="_blank" rel="noopener noreferrer">Открыть серверный браузер TikTok</a>
      {data.window_remaining_ms!=null && <Text role="timer">До закрытия окна: {clockText(windowSeconds)}</Text>}
      <Text>Откройте окно через туннель Railway и введите его ключ. Логин, пароль и код вводите на странице tiktok.com.</Text>
    </> : <Button variant="outline" disabled={busy} onClick={()=>act('window')}>Открыть окно входа</Button>)}
    {paused&&<Text role="timer">{retrySeconds>0
      ? (data.retry_scheduled?'Оставьте карточку открытой. Шлюз повторит вход один раз через ':'Следующая попытка доступна через ')+clockText(retrySeconds)
      : 'Проверяем доступность следующей попытки…'}</Text>}
    {data?.state==='pairing'&&!data.server_sign_in&&!paused&&(data.qr && seconds>0 ? <>
      <img width="220" height="220" alt="QR-код входа в TikTok" src={'data:image/png;base64,'+data.qr}/>
      <Text role="timer">Срок действия QR-кода: {clockText(seconds)}</Text>
    </> : <Text>Получаем новый QR-код…</Text>)}
    {['disconnected','login_required','browser_unavailable'].includes(data?.state)&&<Button disabled={busy||paused} onClick={()=>act('connect')}>{data.server_sign_in?'Войти в серверном браузере':'Подключить аккаунт TikTok'}</Button>}
    {data && ['connected','sync_error','resuming','login_required'].includes(data.state)&&<Button variant="outline" disabled={busy} onClick={()=>act('disconnect')}>Отключить</Button>}
  </Stack>;
}
