(() => {
  'use strict';
  let scope = '', card = null, pending = null, hydrated = false, observer = null;
  const label = (az, en, ru) => ({az, en, ru})[window.tenantI18n?.language] || az;
  const call = async (method, signal) => {
    const response = await fetch('/api/platform/telegram/binding', {method, signal,
      credentials: 'same-origin', cache: 'no-store',
      headers: method === 'POST' ? {'Content-Type': 'application/json'} : {}});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) {
      if (data.error==='telegram_bot_unavailable') throw Error(label(
        'Telegram botu hazır deyil. Bir az sonra yenidən yoxlayın.',
        'The Telegram bot is not available yet. Try again shortly.',
        'Не удалось получить ссылку на Telegram. Попробуйте ещё раз чуть позже.'));
      throw Error(data.error || 'Telegram unavailable');
    }
    return data;
  };
  function visible() {
    return card?.isConnected && !card.hidden &&
      !!card.closest('#view-profile.active') &&
      card.closest('#profile-company-settings')?.querySelector('[data-settings-tab=notifications][aria-selected=true]');
  }
  async function refresh() {
    if (!visible() || hydrated || pending) return;
    const current = card, operation = pending = new AbortController();
    const state = current.querySelector('[data-state]'), button = current.querySelector('[data-bind]');
    try {
      const data = await call('GET', operation.signal);
      if (card !== current || operation.signal.aborted) return;
      state.textContent = data.bound ?
        label('Telegram qoşulub. Bu hesab Telegram bildirişlərini ala bilər.', 'Telegram is connected. This account can receive Telegram notifications.', 'Telegram подключён. Этот аккаунт может получать уведомления в Telegram.') :
        label('Telegram qoşulmayıb. Bildirişlər yalnız kabinetdə görünəcək.', 'Telegram is disconnected. Notifications appear only in your workspace.', 'Telegram не подключён. Уведомления доступны только в кабинете.');
      button.hidden = !!data.bound;
      button.disabled = false;
    } catch (error) {
      if (card === current && !operation.signal.aborted) state.textContent = error.message;
    } finally {
      if (pending === operation) { pending = null; hydrated = true; }
    }
  }
  function show(profile) {
    const member = profile?.member;
    const identity = member?.tenant_id && member.telegram_id && member.active !== false ?
      JSON.stringify([member.tenant_id, member.telegram_id]) : '';
    if (identity !== scope) {
      pending?.abort(); pending = null; hydrated = false;
      observer?.disconnect(); observer = null;
      card?.remove(); card = null; scope = identity;
    }
    const host = document.getElementById('profile-company-settings');
    if (!scope || card || !host) return;
    const current = card = document.createElement('article');
    current.id = 'telegramBinding';
    current.className = 'panel';
    current.hidden = true;
    current.innerHTML = '<h2>Telegram bildirişləri</h2><p class="sub" data-state>Yoxlanılır…</p><button class="outline" type="button" data-bind disabled>Telegramı qoş</button> <a data-telegram-link target="_blank" rel="noopener noreferrer" hidden></a>';
    current.querySelector('h2').textContent = label('Telegram bildirişləri', 'Telegram notifications', 'Уведомления Telegram');
    current.querySelector('[data-state]').textContent = label('Yoxlanılır…', 'Checking…', 'Проверяем…');
    current.querySelector('[data-bind]').textContent = label('Telegramı qoş', 'Connect Telegram', 'Подключить Telegram');
    host.append(current);
    observer = new MutationObserver(refresh);
    observer.observe(current, {attributes:true,attributeFilter:['hidden']});
    const state = current.querySelector('[data-state]'), button = current.querySelector('[data-bind]');
    const link=current.querySelector('[data-telegram-link]');
    link.textContent=label('Telegramı aç','Open Telegram','Открыть Telegram');
    button.onclick = async () => {
      if (card !== current || !visible() || pending || button.disabled) return;
      const operation = pending = new AbortController();
      button.disabled = true;
      link.hidden=true;link.removeAttribute('href');
      try {
        const data = await call('POST', operation.signal);
        if (card !== current || operation.signal.aborted || !visible()) return;
        if (!/^https:\/\/t\.me\/[A-Za-z][A-Za-z0-9_]{4,31}\?start=bind_[A-Za-z0-9_-]+$/.test(data.deep_link||''))
          throw Error(label('Telegram linki yaranmadı. Yenidən yoxlayın.','The Telegram link could not be created. Try again.','Не удалось создать ссылку на Telegram. Попробуйте ещё раз.'));
        // A response arrives outside the initiating click. Mobile browsers may
        // block its new window, so always keep a tappable link in the card.
        link.href=data.deep_link;link.hidden=false;
        window.open(data.deep_link, '_blank', 'noopener');
        state.textContent = label('Telegramda açılan bir dəfəlik linki təsdiqləyin. Link 15 dəqiqə qüvvədədir.', 'Confirm the one-time link in Telegram. It expires in 15 minutes.', 'Подтвердите одноразовую ссылку в Telegram. Она действует 15 минут.');
      } catch (error) {
        if (card === current && !operation.signal.aborted) state.textContent = error.message;
      } finally {
        if (pending === operation) { pending = null; button.disabled = false; }
      }
    };
    refresh();
  }
  document.addEventListener('tenant-profile', event => show(event.detail));
  document.addEventListener('tenant-view', refresh);
  for (const type of ['tenant-auth-invalid', 'tenant-auth-pending'])
    document.addEventListener(type, () => show(null));
  show(window.tenantProfileSnapshot);
})();
