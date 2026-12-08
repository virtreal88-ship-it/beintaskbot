const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const path=require('node:path');
const script=path.resolve(__dirname,'../docs/tenant-deal-dialogue.js');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:800}});
      await page.setContent('<main id="modal"><div id="panel"></div><div id="legacy"></div></main>');
      await page.addScriptTag({path:script});
      await page.evaluate(()=>{
        const pub='com.example.kommo';
        window.requests=[];
        window.tenantI18n={language:'ru'};
        // The deal-read ACL remains valid even if the general inbox is disabled.
        window.tenantOperator={hasRight:()=>false};
        const modal=document.querySelector('#modal');
        window.tenantDealDialogue.mount({modal,panel:modal.querySelector('#panel'),chat:modal.querySelector('#legacy'),
          source:'kommo',id:'42',member:{tenant_id:'fixture-tenant',telegram_id:'31'},current:()=>true,
          legacyChat:{savedKommo:true,archiveChannel:pub,customer_name:'Verified contact',channel_name:'Kommo',relation:'direct'},
          async api(raw,options){
            const u=new URL(raw,'https://crm.test');
            window.requests.push([u.pathname,u.searchParams.get('lead_id'),u.searchParams.get('expected_tenant_id'),u.searchParams.get('expected_user_id'),options?.method||'GET']);
            if(u.pathname!=='/api/platform/crm/chat/history')throw Error('Unexpected endpoint');
            if(u.searchParams.has('cursor'))return {source:'cache',messages:[{external_id:'1',channel:pub,direction:'incoming',body:'Earlier archive'}]};
            return {source:'cache',next_cursor:'fixture-next',messages:[
              {external_id:'4',channel:'connect:foreign',direction:'incoming',body:'Foreign other source'},
              {external_id:'3',channel:pub,direction:'outgoing',body:'Exact stored archive'}]};
          }
        });
      });
      const panel=page.locator('#panel');
      await panel.getByText('Exact stored archive').waitFor();
      assert.equal(await panel.getByText('Foreign other source').count(),0);
      assert.equal(await panel.locator('textarea').count(),0);
      assert.deepEqual(await page.evaluate(()=>window.requests),[['/api/platform/crm/chat/history','42','fixture-tenant','31','GET']]);
      await panel.locator('.deal-linked-dialog-tools button').click();
      await panel.getByText('Earlier archive').waitFor();
      assert.deepEqual(await panel.locator('.deal-message>div').allTextContents(),['Earlier archive','Exact stored archive']);
      await page.close();
    }
    console.log('PASS saved history: exact deal and channel, separate Kommo subtitle, read-only pagination, 390/1440');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});

