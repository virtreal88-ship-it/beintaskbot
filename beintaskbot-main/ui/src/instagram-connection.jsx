import React, {useEffect, useRef, useState} from 'react';
import {Button, Input, Stack, Text} from '@chakra-ui/react';

const labels = {
  ru: {
    loading:'Проверяем подключение…', disabled:'Автоматический доступ к Instagram пока выключен.',
    disconnected:'Аккаунт не подключён.', connected:'Сессия аккаунта сохранена.', login_required:'Требуется вход.',
    code_required:'Instagram запросил код. Повторите вход с кодом подтверждения.',
    verify_in_app:'Откройте Instagram и пройдите проверку аккаунта.',
    restricted:'Instagram временно ограничил доступ.', different_account:'Для этого источника нужен ранее подключённый аккаунт.',
    unavailable:'Не удалось подтвердить состояние подключения.', username:'Имя пользователя', password:'Пароль',
    code:'Код двухфакторной авторизации (если включена)', login:'Войти', disconnect:'Отключить', refresh:'Обновить',
  },
  az: {
    loading:'Bağlantı yoxlanılır…', disabled:'Instagram-a avtomatik giriş hazırda söndürülüb.',
    disconnected:'Hesab qoşulmayıb.', connected:'Hesabın sessiyası saxlanılıb.', login_required:'Giriş tələb olunur.',
    code_required:'Instagram kod tələb edir. Təsdiq kodu ilə yenidən daxil olun.',
    verify_in_app:'Instagram tətbiqini açıb hesabı təsdiqləyin.', restricted:'Instagram girişi müvəqqəti məhdudlaşdırıb.',
    different_account:'Bu mənbə üçün əvvəl qoşulmuş hesab lazımdır.', unavailable:'Bağlantının vəziyyətini yoxlamaq mümkün olmadı.',
    username:'İstifadəçi adı', password:'Şifrə', code:'İki mərhələli təsdiq kodu (aktivdirsə)', login:'Daxil ol',
    disconnect:'Bağlantını kəs', refresh:'Yenilə',
  },
  en: {
    loading:'Checking connection…', disabled:'Automated access to Instagram is currently off.',
    disconnected:'No account connected.', connected:'Account session saved.', login_required:'Sign in to continue.',
    code_required:'Instagram requires a code. Sign in again with the verification code.',
    verify_in_app:'Open Instagram and complete the account verification.', restricted:'Instagram temporarily restricted access.',
    different_account:'Sign in with the account already linked to this source.', unavailable:'Could not verify the connection.',
    username:'Username', password:'Password', code:'Two-factor code (if enabled)', login:'Sign in', disconnect:'Disconnect', refresh:'Refresh',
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
    form.elements.password.value = '';
    form.elements.code.value = '';
    void request({action:'login', ...data});
  }
  const canLogin = !['disabled','loading','connected'].includes(status.state) &&
    status.retry_at !== undefined && status.retry_at <= Date.now()/1000;
  return <Stack gap="3" data-instagram-connection="">
    <Text role="status">{t[status.state] || t.unavailable} {status.username && '@'+status.username}</Text>
    {status.retry_at > Date.now()/1000 && <time>{new Date(status.retry_at*1000).toLocaleString(language)}</time>}
    {canLogin && <form onSubmit={login}><Stack gap="3">
      <label>{t.username}<Input name="username" autoComplete="username" required maxLength={30}/></label>
      <label>{t.password}<Input name="password" type="password" autoComplete="current-password" required maxLength={512}/></label>
      <label>{t.code}<Input name="code" type="password" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6,8}" maxLength={8}/></label>
      <Button type="submit" disabled={busy}>{t.login}</Button>
    </Stack></form>}
    {status.state === 'connected' && <Button disabled={busy} onClick={()=>request({action:'disconnect'})}>{t.disconnect}</Button>}
    <Button variant="outline" disabled={busy} onClick={()=>request()}>{t.refresh}</Button>
  </Stack>;
}
