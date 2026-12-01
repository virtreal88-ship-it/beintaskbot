import React, {useEffect, useRef, useState} from 'react';
import {Button, Stack, Text} from '@chakra-ui/react';

const labels = {
  disabled:'Автоматический транспорт TikTok выключен до подтверждения допустимости доступа.',
  disconnected:'Аккаунт ещё не подключён.', pairing:'Подтвердите вход в приложении TikTok по QR-коду.',
  login_required:'TikTok не подтвердил вход. Требуется повторное подключение.',
  connected:'Аккаунт подключён. Переписка доступна в разделе «Диалоги».',
  browser_unavailable:'Серверный Chromium не запустился. Проверьте среду запуска шлюза.',
  resuming:'Восстанавливается серверная сессия.', sync_error:'Часть переписки пока недоступна.'
};

export function TikTokConnection({profile}) {
  const [data,setData]=useState(null), [error,setError]=useState(''), [busy,setBusy]=useState(false);
  const control=useRef(null);
  const member=profile.member;
  function request(action,signal) {
    return window.tenantTikTokDialogs.api(member,{account:'1'},action?{action}:null,signal);
  }
  useEffect(()=>{
    const abort=new AbortController();control.current=abort;
    let timer;
    async function read() {
      try {
        const state=await request(null,abort.signal);
        if(!abort.signal.aborted){setData(state);setError('');}
      } catch {if(!abort.signal.aborted)setError('Шлюз TikTok временно недоступен.');}
      finally {if(!abort.signal.aborted)timer=setTimeout(read,2500);}
    }
    void read();return ()=>{abort.abort();clearTimeout(timer);};
  },[member.tenant_id,member.telegram_id]);
  async function act(action) {
    const signal=control.current.signal;
    setBusy(true);
    try {const next=await request(action,signal);if(!signal.aborted){setData(next);setError('');}}
    catch {if(!signal.aborted)setError('Не удалось изменить подключение.');}
    finally {if(!signal.aborted)setBusy(false);}
  }
  return <Stack gap="3" data-tiktok-connection="">
    <Text role="status">{labels[data?.state]||'Загрузка…'}</Text>
    {error&&<Text role="alert">{error}</Text>}
    {data?.handle&&<Text>@{data.handle}</Text>}
    {data?.state==='pairing'&&data.qr&&<img width="220" height="220" alt="QR-код входа в TikTok" src={'data:image/png;base64,'+data.qr}/>}
    {['disconnected','login_required','browser_unavailable'].includes(data?.state)&&<Button disabled={busy} onClick={()=>act('connect')}>Подключить аккаунт TikTok</Button>}
    {data && !['disconnected','disabled'].includes(data.state)&&<Button variant="outline" disabled={busy} onClick={()=>act('disconnect')}>Отключить</Button>}
  </Stack>;
}
