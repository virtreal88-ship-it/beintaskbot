/* The worker is authoritative; this helper formats server values or an unsaved preview only. */
(() => {
  const MAX=99999999999;
  const own=(row,key)=>Object.hasOwn(row||{},key);
  const contract=row=>own(row,'delivery_reward_amount')||own(row,'total_reward_amount');
  function minor(value) {
    const [whole='',fraction='']=String(value??'').trim().replace(',','.').split('.');
    if(!/^\d{1,9}$/.test(whole)||!/^\d{0,2}$/.test(fraction)||String(value??'').split(/[,.]/).length>2)return null;
    return Number(whole)*100+Number(fraction.padEnd(2,'0'));
  }
  function sum(base,fee) {
    const amount=minor(base), delivery=fee==null||fee===''?0:minor(fee);
    if(amount==null||delivery==null||amount+delivery>MAX)return null;
    return ((amount+delivery)/100).toFixed(2);
  }
  function copy() {
    return ({
      ru:{base:'Ставка услуги',install:'Ставка мастера',delivery:'Доставка',total:'Итого вознаграждение',draft:'Итог по новому адресу уточнится после сохранения.'},
      az:{base:'Xidmət haqqı',install:'Ustanın haqqı',delivery:'Çatdırılma',total:'Yekun mükafat',draft:'Yeni ünvan üzrə yekun məbləğ saxlanıldıqdan sonra görünəcək.'},
      en:{base:'Service rate',install:'Installer rate',delivery:'Delivery',total:'Total reward',draft:'The amount for the new address will appear after saving.'},
    })[window.tenantI18n?.language]||{base:'Service rate',install:'Installer rate',delivery:'Delivery',total:'Total reward',draft:'The amount for the new address will appear after saving.'};
  }
  function money(value) {
    const amount=minor(value);
    return amount==null?'—':new Intl.NumberFormat(window.tenantI18n?.language||'az',{minimumFractionDigits:2,maximumFractionDigits:2}).format(amount/100)+' ₼';
  }
  function line(base,fee,total,installation=false) {
    const c=copy();
    return [((installation?c.install:c.base)+': '+money(base)),c.delivery+': '+money(fee),c.total+': '+money(total)].join(' · ');
  }
  window.tenantHotOrderReward={contract,sum,copy,money,line};
})();
