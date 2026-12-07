const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});try{
for(const width of [390,1024,1440])for(const theme of ['light','dark']){
 const page=await browser.newPage({viewport:{width,height:900}});
 const html=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'');
 await page.setContent(html);await page.evaluate(theme=>{document.documentElement.dataset.appTheme=theme;window.tenantI18n={language:'ru'};window.calls=[];window.reply={success:true,phone:'+994551234567',deals:[{id:9,name:'Duplicate',contact_name:'<img onerror=alert(1)>',phone:'0551234567'}]};window.fetch=async(url,opts={})=>{calls.push(String(url));if(String(url).includes('/duplicates?')){if(window.delayed)await new Promise(r=>window.finish=r);return {ok:true,json:async()=>reply};}return {ok:true,json:async()=>({success:true,items:[],result:{tickets:[],members:[],channels:[],unresolved_count:0}})};};window.tenantTaskFlow={capture:()=>({}),current:()=>true,read:async()=>({tasks:[],sources:[]}),api:async()=>({notes:[]})};},theme);
 for(const name of ['tenant-operator-i18n.js','tenant-kommo-deal-card.js','tenant-support-inbox.js'])await page.addScriptTag({content:fs.readFileSync('docs/'+name,'utf8')});
 await page.evaluate(()=>{
 tenantI18n.setLanguage('ru');document.dispatchEvent(new CustomEvent('tenant-profile',{detail:{member:{tenant_id:'fixture',telegram_id:11,role:'manager',active:true,permissions:['deals','support','dialogs']},capabilities:{modules:{deals:true,support:true,dialogs:true}}}}));
 window.tenantOperator={hasRight:()=>true,openManualCaseCreate:async source=>window.openedCase=source};
 document.getElementById('dealModal').classList.add('show');const host=document.getElementById('modalContent');host.innerHTML='<div class="chat-placeholder"><div id="chatRows">History</div><div><textarea id="chatText"></textarea></div></div>';
 tenantKommoDealCard.mount({host,deal:{kommo_lead_id:7,contact_name:'Client',phone:'0551234567'},isCurrent:()=>true});document.dispatchEvent(new CustomEvent('tenant-chat-open',{detail:{lead_id:7}}));
 });
 await page.locator('#dealModal>.modal-card').evaluate(async n=>{await Promise.all(n.getAnimations().map(a=>a.finished));});
 const support=page.locator('#dealModal .deal-feed-compose [data-feed-mode=case]');
 await support.waitFor();
 assert(await support.evaluate(n=>n.closest('form')?.querySelector('textarea')));
 assert.equal(await page.locator('#supportCreateFromChat').count(),0);
 assert.equal(await page.locator('[data-duplicate-search]').count(),0);
 await support.click();
 await page.getByRole('textbox',{name:'Описание обращения'}).waitFor();
 assert.equal(await page.evaluate(()=>window.openedCase),undefined);
 assert.equal(await page.evaluate(()=>calls.filter(x=>x.includes('/duplicates?')).length),0);
 await page.close();
}
console.log('PASS deal case composer entry, no duplicate action, desktop/mobile and both themes');
}finally{await browser.close();}})().catch(e=>{console.error(e);process.exitCode=1;});
