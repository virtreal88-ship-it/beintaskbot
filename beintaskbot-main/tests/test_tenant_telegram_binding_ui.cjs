const assert=require('node:assert/strict');
const fs=require('node:fs');
const {JSDOM}=require(process.env.SUPPORT_CASES_JSDOM||'jsdom');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  const dom=new JSDOM('<div id="view-profile" class="active"><div id="profile-company-settings"><button data-settings-tab="notifications" aria-selected="true"></button></div></div>',{url:'https://crm.pro.az/app?view=profile',runScripts:'outside-only'});
  try {
    const w=dom.window,d=w.document;
    w.tenantI18n={language:'ru'};
    w.tenantProfileSnapshot={member:{tenant_id:'synthetic-tenant',telegram_id:42,active:true}};
    const link='https://t.me/bein_test_bot?start=bind_synthetic';
    let response, opened=0;
    w.open=(url)=>{assert.equal(url,link);opened++;return null};
    w.fetch=async(_path,{method})=> method==='GET'?{ok:true,json:async()=>({success:true,bound:false})}:response;
    w.eval(fs.readFileSync('docs/tenant-telegram-binding.js','utf8'));
    const card=d.querySelector('#telegramBinding'),button=card.querySelector('[data-bind]'),fallback=card.querySelector('a');
    card.hidden=false;await tick();assert.equal(button.disabled,false);
    assert(fallback.hidden);
    response={ok:true,json:async()=>({success:true,deep_link:link})};
    button.click();await tick();assert.equal(opened,1);
    assert.equal(fallback.href,link);assert.equal(fallback.hidden,false,'mobile popup unavailable: link remains tappable');
    response={ok:false,status:503,json:async()=>({success:false,error:'telegram_bot_unavailable'})};
    button.click();await tick();assert.equal(opened,1);assert(fallback.hidden);
    assert.match(card.textContent,/Не удалось получить ссылку/);
    response={ok:true,json:async()=>({success:true,deep_link:'https://example.invalid/abc'})};
    button.click();await tick();assert.equal(opened,1);assert(fallback.hidden);
    console.log('Telegram binding fallback, unavailable bot, unsafe link: PASS');
  } finally {dom.window.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
