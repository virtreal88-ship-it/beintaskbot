const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const source=fs.readFileSync('docs/tenant-deal-dialogue.js','utf8');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:850}});
   page.setDefaultTimeout(8000);
   await page.setContent('<main id="modal"><div id="panel" hidden></div><div id="legacy"></div></main>');
   await page.addScriptTag({content:source});
   await page.evaluate(()=>{
    const modal=document.querySelector('#modal'),panel=modal.querySelector('#panel');
    const key='b'.repeat(64),channel='fixture-source',conversation='15550000003@s.whatsapp.net';
    const route={provider:'connect',lead_id:21001,channel_id:channel,conversation_id:conversation,
      customer_name:'WhatsApp customer',customer_phone:'+15550000003',channel_name:'WhatsApp source',
      relation:'contact',offline_composed_history:true,offline_read_only:true,deal_customer_history_key:key};
    window.detached=false;window.requests=[];
    window.tenantI18n={language:'ru'};
    window.tenantOperator={hasRight:()=>true,messageMarkup:(messages,_route,options)=>{
      if(options.readOnly!==true)throw Error('Expected display-only rendering');
      return messages.map(m=>'<p>'+m.body+'</p>').join('');
    },bindHistoryMessages:()=>{},mountConversation:()=>{throw Error('Do not load an editable conversation');}};
    tenantDealDialogue.mount({modal,panel,chat:modal.querySelector('#legacy'),source:'kommo',id:'917',
      member:{tenant_id:'test-tenant',telegram_id:71},current:()=>true,
      legacyChat:{savedKommo:true,customer_name:'Old deal customer',channel_name:'Kommo',relation:'direct'},
      async api(raw,options){
       const u=new URL(raw,'https://fixture.test');
       requests.push([u.pathname,Object.fromEntries(u.searchParams),options.method||'GET']);
       if(u.pathname.endsWith('/for-deal'))
         return {result:{offline_read_only:true,dialogs:detached?[]:[route]}};
       if(u.pathname.endsWith('/chat/history'))
         return {source:'cache',archive_key:'a'.repeat(64),archive_channel:'legacy product',messages:[
          {external_id:'archive',channel:'legacy product',direction:'incoming',body:'Stored Kommo archive'}]};
       if(u.pathname.endsWith('/dialogs/new')){
        const q=Object.fromEntries(u.searchParams);
        if(detached||q.history!=='1'||q.deal_customer_history_key!==key||q.channel_id!==channel||
            q.conversation_id!==conversation||q.lead_id!=='21001'||q.deal_id!=='917')throw Error('Foreign route');
        return {result:{dialog:route,messages:[{body:q.before?'Older WhatsApp':'Current WhatsApp'}],
          next_before:q.before?null:'first-position'}};
       }
       throw Error('Unknown endpoint');
      }});
   });
   const panel=page.locator('#panel'),choices=panel.locator('.deal-dialogue-choice');
   assert.equal(await page.evaluate(()=>requests.length),0);
   await panel.evaluate(p=>{p.hidden=false;p.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:'dialog'}}));});
   await panel.getByText('Stored Kommo archive').waitFor();
   assert.equal(await choices.count(),2);
   await choices.getByText('WhatsApp customer').click();
   await panel.getByText('Current WhatsApp').waitFor();
   assert.equal(await panel.getByText('Stored Kommo archive').count(),0);
   await panel.locator('.deal-history-earlier').click();
   await panel.getByText('Older WhatsApp').waitFor();
   assert.equal(await panel.locator('textarea').count(),0);
   await page.evaluate(()=>{detached=true;document.querySelector('#modal').dispatchEvent(new Event('deal-dialogues-refresh'));});
   await panel.getByText('Stored Kommo archive').waitFor();
   assert.equal(await choices.count(),1);
   assert(await page.evaluate(()=>requests.every(request=>request[2]==='GET')));
   await page.close();
  }
  console.log('PASS retained deal WhatsApp and separate Kommo archive, read-only pagination and detach at 390/1440');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
