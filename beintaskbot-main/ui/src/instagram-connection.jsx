import React, {useEffect, useRef, useState} from 'react';
import {Button, Input, Stack, Text} from '@chakra-ui/react';

const labels = {
  ru: {
    loading:'Проверяем подключение…', disabled:'Подключение к официальному API пока выключено.',
    disconnected:'Аккаунт не подключён.', connected:'Аккаунт подключён к Instagram API.',
    login_required:'Токен истёк или отозван. Получите новый токен в Meta.',
    permission_required:'Meta отказала в доступе. Проверьте роль аккаунта и разрешение на сообщения.',
    restricted:'Meta временно ограничила доступ.', different_account:'Проверьте имя и токен выбранного аккаунта.',
    unavailable:'Не удалось проверить подключение.', username:'Instagram-аккаунт (@username)',
    token:'Токен доступа Instagram', connect:'Подключить аккаунт', disconnect:'Отключить', refresh:'Обновить',
    setup:'В приложении компании в Meta откройте Instagram → API setup with Instagram business login. Добавьте профессиональный аккаунт и получите токен с доступом к сообщениям.',
    lastSync:'Последняя проверка входящих', dashboard:'Открыть Meta App Dashboard',
  },
  az: {
    loading:'Bağlantı yoxlanılır…', disabled:'Rəsmi API bağlantısı söndürülüb.',
    disconnected:'Hesab qoşulmayıb.', connected:'Hesab Instagram API-yə qoşulub.',
    login_required:'Tokenin vaxtı bitib və ya ləğv edilib. Meta-da yeni token alın.',
    permission_required:'Meta girişə icazə vermədi. Hesabın rolunu və mesaj icazəsini yoxlayın.',
    restricted:'Meta girişi müvəqqəti məhdudlaşdırıb.', different_account:'Hesab adını və tokeni yoxlayın.',
    unavailable:'Bağlantını yoxlamaq mümkün olmadı.', username:'Instagram hesabı (@username)',
    token:'Instagram giriş tokeni', connect:'Hesabı qoş', disconnect:'Bağlantını kəs', refresh:'Yenilə',
    setup:'Meta tətbiqində Instagram → API setup with Instagram business login bölməsini açın. Peşəkar hesabı əlavə edib mesajlara giriş tokenini alın.',
    lastSync:'Gələn mesajların son yoxlanışı', dashboard:'Meta App Dashboard aç',
  },
  en: {
    loading:'Checking connection…', disabled:'The official API connection is disabled.',
    disconnected:'No account connected.', connected:'Account connected to the Instagram API.',
    login_required:'The token expired or was revoked. Generate a new token in Meta.',
    permission_required:'Meta denied access. Check the account role and messaging permission.',
    restricted:'Meta temporarily limited access.', different_account:'Check the account username and token.',
    unavailable:'Could not verify the connection.', username:'Instagram account (@username)',
    token:'Instagram access token', connect:'Connect account', disconnect:'Disconnect', refresh:'Refresh',
    setup:'In your company’s Meta app, open Instagram → API setup with Instagram business login. Add your professional account and generate a token with messaging access.',
    lastSync:'Last inbox check', dashboard:'Open Meta App Dashboard',
  },
};

export function InstagramConnection({profile, language, api}) {
  const t = labels[language] || labels.en;
  const {tenant_id, telegram_id} = profile.member;
  const [status, setStatus] = useState({state:'loading'});
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(null);
  const query = new URLSearchParams({expected_tenant_id:tenant_id, expected_user_id:telegram_id});
  async function request(data) {
    if (inFlight.current) return;
    const ctrl = new AbortController();
    inFlight.current = ctrl;
    setBusy(true);
    try {
      const result = await api('/api/platform/integrations/instagram/account?' + query, {
        method:data ? 'POST' : 'GET', signal:ctrl.signal, ...(data && {body:JSON.stringify(data)}),
      });
      if (!ctrl.signal.aborted) setStatus(result);
    } catch {
      if (!ctrl.signal.aborted) setStatus({state:'unavailable'});
    } finally {
      if (inFlight.current === ctrl) { inFlight.current = null; setBusy(false); }
    }
  }
  useEffect(() => {
    void request();
    return () => { inFlight.current?.abort(); inFlight.current = null; };
  }, [tenant_id, telegram_id]);
  function login(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    form.elements.access_token.value = '';
    void request({action:'connect', ...data});
  }
  const canLogin = !['disabled','loading','connected'].includes(status.state) &&
    status.retry_at !== undefined && status.retry_at <= Date.now()/1000;
  return <Stack gap="3" data-instagram-connection="">
    <Text role="status">{t[status.state] || t.unavailable} {status.username && '@'+status.username}</Text>
    {status.state==='connected' && status.last_sync && <Text>{t.lastSync} · {new Date(status.last_sync*1000).toLocaleString(language)}</Text>}
    {status.state==='connected' && status.sync_state && status.sync_state!=='ok' && <Text>{t[status.sync_state]||t.unavailable}</Text>}
    {status.retry_at > Date.now()/1000 && <time>{new Date(status.retry_at*1000).toLocaleString(language)}</time>}
    {canLogin && <form onSubmit={login}><Stack gap="3">
      <Text>{t.setup}</Text>
      <a href="https://developers.facebook.com/apps/" target="_blank" rel="noopener noreferrer">{t.dashboard}</a>
      <label>{t.username}<Input name="username" autoComplete="off" required maxLength={31}/></label>
      <label>{t.token}<Input name="access_token" type="password" autoComplete="off" required maxLength={3000}/></label>
      <Button type="submit" disabled={busy}>{t.connect}</Button>
    </Stack></form>}
    {status.state === 'connected' && <Button disabled={busy} onClick={()=>request({action:'disconnect'})}>{t.disconnect}</Button>}
    <Button variant="outline" disabled={busy} onClick={()=>request()}>{t.refresh}</Button>
  </Stack>;
}
