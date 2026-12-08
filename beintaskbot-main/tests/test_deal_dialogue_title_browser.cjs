
const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const path=require('node:path');
const script=path.resolve(__dirname,'../docs/tenant-deal-dialogue.js');

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:820}});
      await page.setContent('<main id="deal-modal"><div id="deal-panel"></div><div id="legacy-chat"></div></main>');
      await page.addScriptTag({path:script});
      await page.evaluate(()=>{
        window.attached={display_name:'Aylin Customer',phone:'050 555 12 34'};
        window.requests=[];
        window.tenantI18n={language:'ru'};
        const channel='11111111-0000-4000-8000-000000000040', name='Rüfət Staff';
        const base={provider:'connect',channel_id:channel,channel_name:name,customer_name:'  RÜFƏT   STAFF ',offline_read_only:true,relation:'direct'};
        const route=(id,conversation,extras={})=>({...base,conversation_id:conversation,deal_link_id:'link-'+id,lead_id:id,...extras});
        const dialogs=[
          route(11,'994505551234@s.whatsapp.net',{customer_phone:'994505551234'}),
          route(12,'994505551235@c.us',{customer_phone:'994505551235'}),
          route(13,'123456789@lid',{customer_phone:''}),
          route(14,'994505551234-1000@g.us',{customer_name:'Board members',conversation_kind:'group',customer_phone:'994505551234'}),
          route(15,'994505551236@s.whatsapp.net',{customer_name:'Other verified customer',customer_phone:'994505551236'}),
          route(16,'19995550000@lid',{customer_phone:'994505551234'}),
          route(17,'994505551239@s.whatsapp.net',{customer_phone:'994505551234',identity_conflict:true}),
        ];
        window.tenantOperator={
          hasRight:right=>right==='dialogs',
          messageMarkup(messages){return '<p>'+messages[0].body+'</p>';},
          bindHistoryMessages(){},
        };
        const modal=document.querySelector('#deal-modal');
        window.tenantDealDialogue.mount({
          panel:modal.querySelector('#deal-panel'),chat:modal.querySelector('#legacy-chat'),modal,source:'kommo',id:99,
          member:{tenant_id:'aaaaaaaa-0000-4000-8000-000000000050',telegram_id:'42',role:'manager'},
          current:()=>true,crmContact:()=>window.attached,
          async api(raw,opts){
            const u=new URL(raw,'https://crm.test');
            window.requests.push([u.pathname,u.searchParams.get('link_id'),opts?.method||'GET',u.searchParams.get('expected_user_id')]);
            if(u.pathname.endsWith('/for-deal'))return {result:{dialogs,offline_read_only:true}};
            if(u.pathname.endsWith('/deal-history')){
              const route=dialogs.find(x=>x.deal_link_id===u.searchParams.get('link_id'));
              return {result:{dialog:{...route,customer_name:name},messages:[{body:'Transcript '+route.lead_id}]}};
            }
            throw new Error('Unexpected API path');
          }
        });
      });
      const title=page.locator('.deal-linked-chat-header strong');
      const transcript=page.locator('.deal-linked-transcript');
      const rows=page.locator('.deal-dialogue-choice');
      const names=['Aylin Customer','+994505551235','WhatsApp','Board members','Other verified customer','Aylin Customer','WhatsApp'];
      await transcript.locator('text=Transcript 11').waitFor();
      assert.deepEqual(await rows.locator('strong').allTextContents(),names);
      assert.equal(await title.textContent(),names[0]);
      assert.equal(await page.locator('.deal-linked-chat-header [data-deal-dialogue-channel]').textContent(),'Rüfət Staff');
      assert.equal(await rows.first().locator('[data-deal-dialogue-channel]').textContent(),'Rüfət Staff');
      assert.equal(await rows.first().locator('small').last().textContent(),'Напрямую');
      for(let i=1;i<names.length;i++){
        await rows.nth(i).click();
        await transcript.locator('text=Transcript '+(11+i)).waitFor();
        assert.equal(await title.textContent(),names[i]);
      }
      await page.evaluate(()=>{
        window.attached=null;
        document.querySelector('#deal-modal').dispatchEvent(new Event('deal-dialogues-refresh'));
      });
      await transcript.locator('text=Transcript 11').waitFor();
      assert.equal(await title.textContent(),'+994505551234');
      assert.equal(await rows.filter({hasText:'Aylin Customer'}).count(),0);
      assert.deepEqual(await page.evaluate(()=>window.requests),
        [ ['/api/platform/ai/dialogs/for-deal',null,'GET','42'],
          ...Array.from({length:7},(_,i)=>['/api/platform/ai/dialogs/deal-history','link-'+(11+i),'GET','42']),
          ['/api/platform/ai/dialogs/for-deal',null,'GET','42'],
          ['/api/platform/ai/dialogs/deal-history','link-11','GET','42'] ]);
      await page.close();
      console.log('OK manager deal dialogue title '+width+'px');
    }
  }finally{await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});

