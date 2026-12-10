/* Daily delivery reports inside the existing owner analytics page. */
(() => {
  'use strict';
  const endpoint = '/api/platform/ai/analytics/ads';
  const header = 'Date,Ad account ID,Campaign ID,Ad group ID,Ad ID,Ad name,Creative type,Currency,Spend,Impressions,Clicks (destination),Conversations (TikTok direct message)';
  const copy = {
    ru: {
      title: 'Статистика TikTok Ads', from: 'С даты', to: 'По дату', load: 'Показать',
      account: 'ID кабинета', campaign: 'ID кампании', group: 'ID группы', ad: 'Ad ID',
      exportTime: 'Время выгрузки на устройстве', reportOffset: 'Смещение кабинета (UTC)', currency: 'Валюта CSV', file: 'Дневной отчёт CSV', template: 'Скачать заголовки CSV',
      qualification: 'Приёмка оригинального CSV не завершена',
      import: 'Импортировать', loading: 'Подождите…', failed: 'Не удалось выполнить запрос.',
      empty: 'В этот период статистика не загружена.', truncated: 'Показано 200 строк. Уточните фильтры.',
      note: 'Импортируйте статистику Ads Manager с разбивкой по дням и объявлениям. Сумма — расход на рекламу без налогов и пополнений. Диалоги TikTok являются агрегатами кабинета. Продажи и CAC здесь пока не считаются.',
      fields: ['Объявление', 'Ad ID', 'Группа', 'Расход', 'Показы', 'Клики', 'CTR', 'CPC', 'CPM', 'Диалоги', 'Цена диалога', 'Дни', 'Выгрузка'],
      imported: (updated, rows) => `Обновлено ${updated} из ${rows} строк.`,
    },
    az: {
      title: 'TikTok Ads statistikası', from: 'Başlama tarixi', to: 'Bitmə tarixi', load: 'Göstər',
      account: 'Reklam hesabının ID-si', campaign: 'Kampaniya ID-si', group: 'Qrup ID-si', ad: 'Ad ID',
      exportTime: 'Cihazda hesabatın ixrac vaxtı', reportOffset: 'Reklam hesabının saat fərqi (UTC)', currency: 'CSV valyutası', file: 'Gündəlik CSV hesabatı', template: 'CSV başlıqlarını endir',
      qualification: 'Orijinal CSV faylının yoxlanması tamamlanmayıb',
      import: 'İdxal et', loading: 'Gözləyin…', failed: 'Sorğunu icra etmək mümkün olmadı.',
      empty: 'Bu dövr üçün statistika yüklənməyib.', truncated: '200 sətir göstərilir. Filtrləri dəqiqləşdirin.',
      note: 'Ads Manager statistikasını gün və reklam üzrə idxal edin. Məbləğ vergi və balans artımlarını əhatə etmir. TikTok dialoqları reklam hesabının ümumi göstəriciləridir. Satışlar və CAC hələ hesablanmır.',
      fields: ['Reklam', 'Ad ID', 'Qrup', 'Xərc', 'Göstəriş', 'Klik', 'CTR', 'CPC', 'CPM', 'Dialoqlar', 'Dialoqun qiyməti', 'Günlər', 'İxrac'],
      imported: (updated, rows) => `${rows} sətirdən ${updated} yeniləndi.`,
    },
    en: {
      title: 'TikTok Ads statistics', from: 'Start date', to: 'End date', load: 'Show',
      account: 'Ad account ID', campaign: 'Campaign ID', group: 'Ad group ID', ad: 'Ad ID',
      exportTime: 'Report export time on this device', reportOffset: 'Ad account offset (UTC)', currency: 'CSV currency', file: 'Daily CSV report', template: 'Download CSV headers',
      qualification: 'Original CSV validation is incomplete',
      import: 'Import', loading: 'Please wait…', failed: 'The request could not be completed.',
      empty: 'No statistics imported for this period.', truncated: 'Showing 200 rows. Narrow the filters.',
      note: 'Import Ads Manager statistics by day and ad. Spend excludes tax and top-ups. TikTok conversations are ad account aggregates. Sales and CAC are not calculated here yet.',
      fields: ['Ad', 'Ad ID', 'Group', 'Spend', 'Impressions', 'Clicks', 'CTR', 'CPC', 'CPM', 'Conversations', 'Cost per conversation', 'Days', 'Exported'],
      imported: (updated, rows) => `Updated ${updated} of ${rows} rows.`,
    },
  };

  let member;
  let mounted;
  function profileChanged(next) {
    const key = (profile) => [profile?.tenant_id, profile?.telegram_id, profile?.role].join('/');
    if (key(member) !== key(next)) {
      mounted?.replaceChildren();
      mounted = undefined;
    }
    member = next;
  }
  document.addEventListener('tenant-profile', event => profileChanged(event.detail?.member));
  document.addEventListener('tenant-auth-pending', () => profileChanged(null));
  document.addEventListener('tenant-auth-invalid', () => profileChanged(null));

  function node(name, text, className) {
    const item = document.createElement(name);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  }

  function field(form, label, type, value = '', required = true) {
    const wrapper = node('label', label);
    const input = document.createElement('input');
    input.type = type;
    input.value = value;
    input.required = required;
    if (type === 'text') {
      input.inputMode = 'numeric';
      input.pattern = '[0-9]{1,30}';
    }
    wrapper.append(input);
    form.append(wrapper);
    return input;
  }

  function localTime(value) {
    return new Date(value.getTime() - value.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  }

  window.tenantTikTokAds = function mount(panel) {
    if (member?.role !== 'owner' || (mounted === panel && panel.childElementCount)) return;
    mounted = panel;
    const expected = { expected_tenant_id: String(member.tenant_id), expected_user_id: String(member.telegram_id) };
    const language = window.tenantI18n?.language || 'ru';
    const w = copy[language] || copy.ru;
    const card = node('article', undefined, 'panel');
    panel.replaceChildren(card);
    card.append(node('h2', w.title), node('p', w.note, 'sub'));
    const filters = document.createElement('form');
    const now = Date.now();
    const start = field(filters, w.from, 'date', localTime(new Date(now - 29 * 86400000)).slice(0, 10));
    const end = field(filters, w.to, 'date', localTime(new Date(now)).slice(0, 10));
    const account = field(filters, w.account, 'text', '', false);
    const campaign = field(filters, w.campaign, 'text', '', false);
    const group = field(filters, w.group, 'text', '', false);
    const ad = field(filters, w.ad, 'text', '', false);
    const load = node('button', w.load, 'primary');
    filters.append(load);

    const importForm = document.createElement('form');
    const file = field(importForm, w.file, 'file');
    file.accept = '.csv,text/csv';
    const observed = field(importForm, w.exportTime, 'datetime-local');
    const reportAccount = field(importForm, w.account, 'text', '', false);
    const currency = field(importForm, w.currency, 'text', '', false);
    currency.pattern = '[A-Za-z]{3}';
    currency.inputMode = 'text';
    currency.placeholder = 'USD';
    const reportOffset = field(importForm, w.reportOffset, 'text', '+04:00');
    reportOffset.pattern = '[+\\-][0-9]{2}:[0-9]{2}';
    reportOffset.inputMode = 'text';
    const submit = node('button', w.import);
    const template = node('a', w.template);
    template.href = 'data:text/csv;charset=utf-8,' + encodeURIComponent(header + '\r\n');
    template.download = 'tiktok-daily-report.csv';
    importForm.append(submit, template);
    for (const form of [filters, importForm]) {
      Object.assign(form.style, { display: 'flex', flexWrap: 'wrap', alignItems: 'end', gap: '12px', marginBottom: '14px' });
      for (const label of form.querySelectorAll('label')) label.style.display = 'grid';
    }
    const message = node('p', '', 'sub');
    message.setAttribute('role', 'status');
    const importMessage = node('p', '', 'sub');
    importMessage.setAttribute('role', 'status');
    const result = document.createElement('div');
    result.style.overflowX = 'auto';
    card.append(node('p', w.qualification, 'sub'), filters, message, result, importForm, importMessage);

    const current = () => mounted === panel && card.isConnected &&
      String(member?.tenant_id) === expected.expected_tenant_id &&
      String(member?.telegram_id) === expected.expected_user_id && member?.role === 'owner';
    async function request(url, options = {}) {
      const response = await fetch(url, { credentials: 'same-origin', cache: 'no-store', ...options });
      const data = await response.json();
      if (!response.ok || !data.success) throw new Error(data.error || w.failed);
      return data.result;
    }

    function show(data) {
      result.replaceChildren();
      message.textContent = data.truncated ? w.truncated : data.ads.length ? '' : w.empty;
      if (!data.ads.length) return;
      const table = document.createElement('table');
      const titles = table.createTHead().insertRow();
      for (const title of w.fields) {
        const th = node('th', title);
        th.scope = 'col';
        titles.append(th);
      }
      const body = table.createTBody();
      for (const row of data.ads) {
        const tr = body.insertRow();
        const values = [
          row.ad_name, row.ad_id, row.ad_group_id, row.spend + ' ' + row.currency,
          row.impressions, row.destination_clicks, row.ctr == null ? null : row.ctr + '%',
          row.cpc, row.cpm, row.conversations, row.cost_per_conversation, row.days,
          new Date(row.observed_at).toLocaleString(language),
        ];
        for (const value of values) tr.insertCell().textContent = value ?? '—';
      }
      result.append(table);
    }

    let generation = 0;
    async function refresh(force = false) {
      if ((load.disabled && !force) || !filters.reportValidity()) return;
      const read = ++generation;
      load.disabled = true;
      message.textContent = w.loading;
      const query = new URLSearchParams({ ...expected, from: start.value, to: end.value,
        advertiser_id: account.value, campaign_id: campaign.value, ad_group_id: group.value, ad_id: ad.value });
      try {
        const data = await request(endpoint + '?' + query);
        if (current() && generation === read) show(data);
      } catch (error) {
        if (current() && generation === read) message.textContent = error.message || w.failed;
      } finally {
        if (generation === read) load.disabled = false;
      }
    }

    filters.addEventListener('submit', event => { event.preventDefault(); void refresh(); });
    importForm.addEventListener('submit', async event => {
      event.preventDefault();
      if (submit.disabled || !current()) return;
      submit.disabled = true;
      importMessage.textContent = w.loading;
      try {
        if (!file.files[0] || file.files[0].size > 256 * 1024) throw new Error(w.failed);
        const report = new TextDecoder('utf-8', { fatal: true }).decode(await file.files[0].arrayBuffer());
        if (!current()) return;
        const observed_at = new Date(observed.value).toISOString();
        const data = await request(endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...expected, observed_at, report, advertiser_id: reportAccount.value,
            currency: currency.value.toUpperCase(), report_offset: reportOffset.value }) });
        if (current()) {
          importMessage.textContent = w.imported(data.updated, data.rows);
          await refresh(true);
        }
      } catch (error) {
        if (current()) importMessage.textContent = error.message || w.failed;
      } finally {
        submit.disabled = false;
      }
    });
    void refresh();
  };
})();
