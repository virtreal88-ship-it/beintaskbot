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
  resuming:'Восстанавливается серверная сессия.', sync_error:'Часть переписки пока недоступна.'
};

export function TikTokConnection({profile}) {
  const [data,setData]=useState(null), [error,setError]=useState(''), [busy,setBusy]=useState(false);
  const [now,setNow]=useState(0);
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
          setNow(performance.now());
          setData({...state,deadline:sent+(state.qr_remaining_ms||0)});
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
        await request(action);
        mutating=false;
        if(!abort.signal.aborted){setBusy(false);clearTimeout(timer);void read();}
      };
      session=()=>{
        abort.abort();clearTimeout(timer);
        controls.current=null;
        if(connecting)void window.tenantTikTokDialogs.api(member,params,{action:'close'},undefined,true).catch(()=>{});
      };
      setData(null);setBusy(false);setError('');
      void read();
    }
    function leave(){session?.();session=null;}
    function restore(e){if(e.persisted && !session)start();}
    start();
    window.addEventListener('pagehide',leave);
    window.addEventListener('pageshow',restore);
    return ()=>{window.removeEventListener('pagehide',leave);window.removeEventListener('pageshow',restore);leave();};
  },[tenant_id,telegram_id]);
  useEffect(()=>{
    if(!data?.qr)return;
    const tick=setInterval(()=>setNow(performance.now()),250);
    return ()=>clearInterval(tick);
  },[Boolean(data?.qr)]);
  const seconds=Math.max(0,Math.ceil(((data?.deadline||0)-now)/1000));
  const act=action=>controls.current?.(action);
  return <Stack gap="3" data-tiktok-connection="">
    <Text role="status">{labels[data?.state]||'Загрузка…'}</Text>
    {error&&<Text role="alert">{error}</Text>}
    {data?.handle&&<Text>@{data.handle}</Text>}
    {data?.state==='pairing'&&(data.qr && seconds>0 ? <>
      <img width="220" height="220" alt="QR-код входа в TikTok" src={'data:image/png;base64,'+data.qr}/>
      <Text role="timer">Срок действия QR-кода: {Math.floor(seconds/60)}:{String(seconds%60).padStart(2,'0')}</Text>
    </> : <Text>Получаем новый QR-код…</Text>)}
    {['disconnected','login_required','browser_unavailable'].includes(data?.state)&&<Button disabled={busy} onClick={()=>act('connect')}>Подключить аккаунт TikTok</Button>}
    {data && ['connected','sync_error','resuming','login_required'].includes(data.state)&&<Button variant="outline" disabled={busy} onClick={()=>act('disconnect')}>Отключить</Button>}
  </Stack>;
}
