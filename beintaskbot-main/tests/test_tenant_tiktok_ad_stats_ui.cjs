const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM } = require(path.resolve(__dirname, '../.support-test-deps/node_modules/jsdom'));
const read = file => fs.readFileSync(path.resolve(__dirname, '../docs', file), 'utf8');

(async () => {
  const dom = new JSDOM('<main id="aiAnalyticsPage"></main><div id="aiBusinessAnalystHost"></div>', {
    url: 'https://crm.test/app', runScripts: 'outside-only',
  });
  const { window } = dom;
  const { document } = window;
  const signal = member => document.dispatchEvent(new window.CustomEvent('tenant-profile', { detail: { member } }));
  const calls = [];
  let finish;
  window.fetch = (url, options) => {
    calls.push({ url, options });
    return new Promise(resolve => { finish = resolve; });
  };
  const app = { tenant_id: 'tenant-a', telegram_id: 7, role: 'owner' };
  window.eval(read('tenant-ai-analytics.js'));
  window.eval(read('tenant-tiktok-ads.js'));
  const tab = document.querySelector('#ai-analytics-tab-ads');
  const panel = document.querySelector('#ai-analytics-panel-ads');
  assert.equal(panel.hidden, true);
  signal({ ...app, role: 'agent' });
  tab.click();
  assert.equal(calls.length, 0);
  signal(app);
  document.querySelector('#ai-analytics-tab-overview').click();
  tab.click();
  assert.equal(calls.length, 1);
  assert.equal(new URL(calls[0].url, window.location).searchParams.get('expected_tenant_id'), 'tenant-a');
  finish({ ok: true, json: async () => ({ success: true, result: { ads: [{
    ad_id: '1884185128782849', ad_name: '<img src=x onerror=alert(1)>', ad_group_id: '1884184326731842',
    spend: '2.00', currency: 'USD', observed_at: '2026-12-10T14:30:00Z',
  }] } }) });
  await new Promise(resolve => setImmediate(resolve));
  assert.match(panel.textContent, /1884185128782849/);
  assert.match(panel.textContent, /Приёмка оригинального CSV не завершена/);
  assert.equal(panel.querySelector('img'), null);
  panel.querySelector('form').dispatchEvent(new window.Event('submit', { bubbles: true, cancelable: true }));
  assert.equal(calls.length, 2);
  signal({ ...app, tenant_id: 'tenant-b' });
  finish({ ok: true, json: async () => ({ success: true, result: { ads: [] } }) });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(panel.childElementCount, 0);
  dom.window.close();
  console.log('TikTok Ads tab access, safe text rendering and tenant switch passed.');
})().catch(error => { console.error(error); process.exitCode = 1; });
