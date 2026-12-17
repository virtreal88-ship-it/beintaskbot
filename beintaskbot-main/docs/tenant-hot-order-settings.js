/* Settings only: never connects new companies to the shared legacy queue. */
(() => {
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const defaultLocations=[{id:'baku',name:'Bakı'},{id:'sumqayit',name:'Sumqayıt'},{id:'absheron',name:'Abşeron'},{id:'rayon',name:'Rayon'}];
  function locationCopy() {
    return ({
      ru:['Доставка','Город или район','Удалить','+ Город или район','Тариф выбранного адреса прибавляется к вознаграждению исполнителя.', 'Введите название города или района.','Доставка, ₼','Укажите тариф доставки в AZN, например 5.00.'],
      en:['Delivery by city or district','City or district','Remove','+ City or district','The selected address rate is added to the assignee’s reward.','Enter a city or district name.','Delivery, AZN','Enter a valid delivery rate in AZN, such as 5.00.'],
      az:['Çatdırılma','Şəhər və ya rayon','Sil','+ Şəhər və ya rayon','Seçilmiş ünvanın tarifi icraçının haqqına əlavə olunur.','Şəhər və ya rayonun adını yazın.','Çatdırılma, ₼','Çatdırılma haqqını AZN ilə yazın, məsələn 5.00.']
    })[window.tenantI18n?.language] || ['Delivery by city or district','City or district','Remove','+ City or district','The selected address rate is added to the assignee’s reward.','Enter a city or district name.','Delivery, AZN','Enter a valid delivery rate in AZN, such as 5.00.'];
  }
  const creditNote=()=>({ru:'Начисления записываются в CRM. Банковских переводов нет.',az:'Məbləğ CRM balansına yazılır. Bank köçürməsi edilmir.',en:'Credits are recorded in CRM. No bank transfer is made.'})[window.tenantI18n?.language]||'Credits are recorded in CRM. No bank transfer is made.';
  const compensationLabel=()=>({
    ru:'Начислять доставку и работу мастера по новым заказам',
    az:'Yeni sifarişlər üçün çatdırılma və usta haqqını hesabla',
    en:'Enable delivery and installer compensation for new orders'
  })[window.tenantI18n?.language]||'Enable delivery and installer compensation for new orders';
  function removal(kind,id,usage) {
    if(!usage||!Array.isArray(usage.services)||!Array.isArray(usage.locations))return 'unknown';
    return usage[kind].map(String).includes(String(id))?'used':'allowed';
  }
  function removalTitle(status,fallback){
    if(status==='allowed')return fallback;
    const words=({
      ru:['Уже используется в заказе. Можно снять «Активна».','Пока не проверено, используется ли в заказах.'],
      az:['Sifarişdə istifadə olunur. Aktivliyi söndürə bilərsiniz.','Sifarişdə istifadə olunub-olunmadığı yoxlanmayıb.'],
      en:['Used on an order. You can turn off Active.','Order usage has not been verified.'],
    })[window.tenantI18n?.language]||['Used on an order. You can turn off Active.','Order usage has not been verified.'];
    return words[status==='used'?0:1];
  }
  function locationRow(location,copy,removable='unknown') {
    return `<tr data-hot-location="${esc(location.id)}"><td><input aria-label="${esc(copy[1])}" data-hot-location-name maxlength="80" value="${esc(location.name)}" required></td><td><input aria-label="${esc(copy[6]+' · '+(location.name||copy[1]))}" data-delivery-reward inputmode="decimal" maxlength="12" value="${esc(location.delivery_reward_amount??'')}" placeholder="—"></td><td class="hot-catalog-check"><input type="checkbox" aria-label="${esc(tableCopy()[4]+' · '+(location.name||copy[1]))}" data-hot-location-active ${location.active!==false?'checked':''}></td><td class="hot-catalog-check"><span title="${esc(removalTitle(removable,copy[2]))}"><button type="button" class="outline danger" data-hot-location-remove aria-label="${esc(copy[2]+' · '+(location.name||copy[1]))}" ${removable==='allowed'?'':'disabled'}>×</button></span></td></tr>`;
  }
  const money=/^\d{1,9}(?:[.,]\d{1,2})?$/;
  function tableCopy(){
    return ({
      ru:['Товары и услуги','+ Услуга','Ставка, ₼','Товары и услуги','Активна','Настройки услуги','По городу','Доставка','Удалить услугу','Убрать услугу из списка новых заказов? Уже сохранённые заказы не изменятся.'],
      az:['Məhsullar və xidmətlər','+ Xidmət','Haqq, ₼','Məhsullar və xidmətlər','Aktivdir','Xidmət ayarları','Şəhərə görə','Çatdırılma','Xidməti sil','Xidmət yeni sifarişlərin siyahısından silinsin? Mövcud sifarişlər dəyişməyəcək.'],
      en:['Services and installer rates','+ Service','Rate, AZN','Products and services','Active','Service settings','By city','Delivery','Remove service','Remove from new orders? Existing orders will not change.'],
    })[window.tenantI18n?.language]||['Services and installer rates','+ Service','Rate, AZN','Products and services','Active','Service settings','By city','Delivery','Remove service','Remove from new orders? Existing orders will not change.'];
  }
  const installerLabel=()=>({ru:'Работа мастера',az:'Usta işi',en:'Installer work'})[window.tenantI18n?.language]||'Installer work';
  function serviceRow(service,removable='unknown') {
    const labels=tableCopy(),enabled=service.installation_rates!=null;
    const serviceName=service.name||labels[3];
    return `<tbody data-hot-service="${esc(service.id)}"><tr>
      <td><input aria-label="${labels[3]}" data-hot-name maxlength="120" value="${esc(service.name)}" required>
        <label class="hot-order-piecework"><input type="checkbox" data-hot-piecework ${enabled?'checked':''}>${installerLabel()}</label></td>
      <td><span data-hot-rate-mode ${enabled?'':'hidden'}>${labels[6]}</span><input aria-label="${esc(labels[2]+' · '+serviceName)}" data-legacy-service-reward data-hot-reward ${enabled?'hidden':''} inputmode="decimal" maxlength="20" value="${esc(service.reward_amount ?? '0.00')}" required></td>
      <td class="hot-catalog-check"><input aria-label="${labels[4]}" type="checkbox" data-hot-active ${service.active !== false ? 'checked' : ''}></td>
      <td class="hot-catalog-check"><span title="${esc(removalTitle(removable,labels[8]))}"><button type="button" class="outline danger" data-hot-service-remove aria-label="${esc(labels[8]+' · '+serviceName)}" ${removable==='allowed'?'':'disabled'}>×</button></span></td>
    </tr></tbody>`;
  }
  function render(settings,usage=null) {
    const copy=locationCopy(),locations=settings.locations ?? defaultLocations,labels=tableCopy();
    return `<section class="hot-catalog-panel"><label class="hot-order-piecework"><input type="checkbox" data-hot-compensation-enabled ${settings.compensation_enabled===true?'checked':''}>${compensationLabel()}</label><h3>${labels[0]}</h3><table class="hot-services-table" data-hot-services aria-label="${labels[0]}"><colgroup><col><col class="hot-rate-col"><col class="hot-active-col"><col class="hot-actions-col"></colgroup>
      <thead><tr><th scope="col">${labels[3]}</th><th scope="col">${labels[2]}</th><th class="hot-catalog-check" scope="col">${labels[4]}</th><th scope="col"><span class="hot-catalog-sr">${labels[5]}</span></th></tr></thead>
      ${(settings.services || []).map(service=>serviceRow(service,removal('services',service.id,usage))).join('')}
      </table><button type="button" class="outline" data-hot-add>${labels[1]}</button></section>
      <section class="hot-catalog-panel"><h3>${copy[0]}</h3><p class="wf-hint">${copy[4]}</p><table class="hot-locations-table" aria-label="${copy[0]}"><colgroup><col><col class="hot-rate-col"><col class="hot-active-col"><col class="hot-location-actions"></colgroup><thead><tr><th scope="col">${labels[7]}</th><th scope="col">${copy[6]}</th><th class="hot-catalog-check" scope="col">${labels[4]}</th><th scope="col"><span class="hot-catalog-sr">${copy[2]}</span></th></tr></thead>
      <tbody data-hot-locations>${locations.map(location=>locationRow(location,copy,removal('locations',location.id,usage))).join('')}</tbody></table>
      <button type="button" class="outline" data-hot-add-location>${copy[3]}</button><p class="wf-hint">${creditNote()}</p></section>`;
  }
  function install(root) {
    const locations=root.querySelector('[data-hot-locations]');
    const services=root.querySelector('[data-hot-services]');
    services.addEventListener('change', event=>{
      if(!event.target.matches('[data-hot-piecework]'))return;
      const row=event.target.closest('[data-hot-service]');
      row.querySelector('[data-hot-rate-mode]').hidden=!event.target.checked;
      row.querySelector('[data-hot-reward]').hidden=event.target.checked;
    });
    services.onclick=event=>{
      const remove=event.target.closest('[data-hot-service-remove]');
      if(!remove||remove.disabled||!window.confirm(tableCopy()[9]))return;
      remove.closest('[data-hot-service]').remove();
      services.dispatchEvent(new Event('input',{bubbles:true}));
    };
    root.querySelector('[data-hot-add-location]').onclick=()=>{
      if(locations.children.length>=100)return;
      locations.insertAdjacentHTML('beforeend',locationRow({id:crypto.randomUUID(),name:''},locationCopy(),'allowed'));
      locations.lastElementChild.querySelector('[data-hot-location-name]').focus();
    };
    locations.onclick=event=>{
      const remove=event.target.closest('[data-hot-location-remove]');
      if(remove&&!remove.disabled&&window.confirm(({
        ru:'Убрать доставку из списка новых заказов? Уже сохранённые заказы не изменятся.',
        az:'Çatdırılma yeni sifarişlərin siyahısından silinsin? Mövcud sifarişlər dəyişməyəcək.',
        en:'Remove delivery from new orders? Existing orders will not change.',
      })[window.tenantI18n?.language]||'Remove delivery from new orders? Existing orders will not change.')){
        remove.closest('[data-hot-location]').remove();
        locations.dispatchEvent(new Event('input',{bubbles:true}));
      }
    };
    root.querySelector('[data-hot-add]').onclick = () => {
      const list = root.querySelector('[data-hot-services]');
      if(list.querySelectorAll('[data-hot-service]').length >= 100) return;
      list.insertAdjacentHTML('beforeend',serviceRow({id:crypto.randomUUID(),name:'',active:true},'allowed'));
      list.lastElementChild.querySelector('[data-hot-name]').focus();
    };
  }
  function read(root, previous) {
    const services = [...root.querySelectorAll('[data-hot-service]')].map(row=>{
      const prior=(previous.services||[]).find(service=>service.id===row.dataset.hotService)||{};
      const service={...prior,id:row.dataset.hotService,name:row.querySelector('[data-hot-name]').value.trim(),
        active:row.querySelector('[data-hot-active]').checked,reward_amount:row.querySelector('[data-hot-reward]').value.trim()};
      const mode=row.querySelector('[data-hot-piecework]');
      if(mode?.checked)service.installation_rates={...(prior.installation_rates||{})};
      if(mode&&!mode.checked)delete service.installation_rates;
      return service;
    });
    if(services.some(service=>!service.name)) throw new Error('Xidmətin adını yazın.');
    if(services.some(service=>!/^\d{1,9}(\.\d{1,2})?$/.test(service.reward_amount))) throw new Error('Xidmət haqqını 0.00 və ya müsbət AZN məbləği kimi yazın.');
    const locations=[...root.querySelectorAll('[data-hot-location]')].map(row=>{
      const amount=String(row.querySelector('[data-delivery-reward]')?.value??'').trim();
      if(amount&&!money.test(amount))throw new Error(locationCopy()[7]);
      const prior=(previous.locations||[]).find(location=>location.id===row.dataset.hotLocation);
      const active=row.querySelector('[data-hot-location-active]')?.checked;
      return {id:row.dataset.hotLocation,name:row.querySelector('[data-hot-location-name]').value.trim(),
        ...(active===false?{active:false}:prior&&Object.hasOwn(prior,'active')?{active:true}: {}),
        ...(amount?{delivery_reward_amount:amount.replace(',','.')}:
          previous.locations?.some(previousLocation=>previousLocation.id===row.dataset.hotLocation&&previousLocation.delivery_reward_amount!=null)
            ?{delivery_reward_amount:null}: {})};
    });
    if(locations.some(location=>!location.name))throw new Error(locationCopy()[5]);
    const {create_roles, claim_roles, locations:priorLocations, compensation_enabled:previousActivation, ...settings} = previous;
    // Do not materialize unchanged defaults on unrelated workflow saves.
    const changed=JSON.stringify(locations)!==JSON.stringify(priorLocations ?? defaultLocations);
    const enabled=root.querySelector('[data-hot-compensation-enabled]')?.checked===true;
    const activation=enabled===(previousActivation===true)?{}:{compensation_enabled:enabled};
    return {...settings,...activation,services,...(changed?{locations}:{})};
  }
  if(typeof document!=='undefined'){
    const style=document.createElement('style');
    style.textContent='.hot-catalog-panel{border:1px solid var(--line);border-radius:12px;padding:12px;margin:12px 0;min-width:0}.hot-catalog-panel table{width:100%;table-layout:fixed;border-collapse:collapse}.hot-catalog-panel th,.hot-catalog-panel td{padding:4px;text-align:start}.hot-catalog-panel :is(input[data-hot-name],input[data-hot-location-name],input[inputmode=decimal]){min-width:0;width:100%;box-sizing:border-box}.hot-catalog-panel .hot-catalog-check{text-align:center}.hot-rate-col{width:28%}.hot-active-col,.hot-actions-col,.hot-location-actions{width:48px}.hot-catalog-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}.hot-order-piecework{display:flex!important;align-items:center;gap:5px;font-size:12px}.hot-order-piecework input{width:auto!important}';
    document.head.append(style);
  }
  window.tenantHotOrderSettings={render,install,read};
})();
