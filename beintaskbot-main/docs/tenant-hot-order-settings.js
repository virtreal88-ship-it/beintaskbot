/* Settings only: never connects new companies to the shared legacy queue. */
(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function serviceRow(service) {
    return `<div class="wf-card" data-hot-service="${esc(service.id)}"><label>Xidmətin adı<input data-hot-name maxlength="120" value="${esc(service.name)}" required></label><label>İcraçının xidmət haqqı (AZN)<input data-hot-reward inputmode="decimal" maxlength="20" value="${esc(service.reward_amount ?? '0.00')}" required></label><label class="wf-check"><input type="checkbox" data-hot-active ${service.active !== false ? 'checked' : ''}>Aktivdir</label></div>`;
  }
  function render(settings) {
    return `<h3>İsti sifariş qaydaları</h3><p class="wf-hint">Xidmət haqqı sifariş yarananda sabitlənir və yalnız tamamlanma təsdiqlənəndə icraçının daxili balansına yazılır. Təsdiq tələb olunmursa, tamamlama zamanı yazılır. 0.00 — hesablanmır. Bank köçürməsi edilmir. Köhnə sifarişlər dəyişmir. Bildiriş yalnız ümumi mətn və kabinet linkidir.</p><label class="wf-check"><input type="checkbox" data-hot-completion ${settings.completion_requires_admin!==false ? 'checked' : ''}>Tamamlanmanı redaktə hüququ olan başqa əməkdaş təsdiqləsin</label><div data-hot-services>${(settings.services || []).map(serviceRow).join('')}</div><button type="button" class="outline" data-hot-add>+ Xidmət</button>`;
  }
  function install(root) {
    root.querySelector('[data-hot-add]').onclick = () => {
      const list = root.querySelector('[data-hot-services]');
      if(list.children.length >= 100) return;
      list.insertAdjacentHTML('beforeend',serviceRow({id:crypto.randomUUID(),name:'',active:true}));
      list.lastElementChild.querySelector('[data-hot-name]').focus();
    };
  }
  function read(root, previous) {
    const services = [...root.querySelectorAll('[data-hot-service]')].map(row=>({
      ...(previous.services || []).find(service=>service.id === row.dataset.hotService),
      id:row.dataset.hotService,name:row.querySelector('[data-hot-name]').value.trim(),active:row.querySelector('[data-hot-active]').checked,
      reward_amount:row.querySelector('[data-hot-reward]').value.trim()}));
    if(services.some(service=>!service.name)) throw new Error('Xidmətin adını yazın.');
    if(services.some(service=>!/^\d{1,9}(\.\d{1,2})?$/.test(service.reward_amount))) throw new Error('Xidmət haqqını 0.00 və ya müsbət AZN məbləği kimi yazın.');
    const {create_roles, claim_roles, ...settings} = previous;
    return {...settings,services,completion_requires_admin:root.querySelector('[data-hot-completion]').checked};
  }
  window.tenantHotOrderSettings={render,install,read};
})();
