const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const path=require('node:path'),fs=require('node:fs');
const shell=fs.readFileSync(path.resolve(__dirname,'../docs/tenant-app.html'),'utf8');
assert.match(shell,/const archive=kommoDealConnection\(\)===false&&x.native_placement;/);
const script=path.resolve(__dirname,'../docs/tenant-deal-dialogue.js');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
  try{
    for(const [width,inboxRight] of [[390,false],[1440,true]]){
      const page=await browser.newPage({viewport:{width,height:800}});
      await page.setContent('<main id="modal"><div id="panel" hidden></div><div id="legacy"></div></main>');
      await page.addScriptTag({path:script});
      await page.evaluate(inboxRight=>{
        const key='a'.repeat(64),pub='com.example.kommo';
        window.requests=[];
        window.tenantI18n={language:'ru'};
        // The deal-read ACL remains valid even if the general inbox is disabled.
        window.tenantOperator={hasRight:()=>inboxRight};
        const modal=document.querySelector('#modal');
        window.tenantDealDialogue.mount({modal,panel:modal.querySelector('#panel'),chat:modal.querySelector('#legacy'),
          source:'kommo',id:'42',member:{tenant_id:'fixture-tenant',telegram_id:'31'},current:()=>true,
          legacyChat:{savedKommo:true,customer_name:'Verified contact',channel_name:'Kommo',relation:'direct'},
          async api(raw,options){
            const u=new URL(raw,'https://crm.test');
            window.requests.push([u.pathname,u.searchParams.get('lead_id'),u.searchParams.get('expected_tenant_id'),u.searchParams.get('expected_user_id'),options?.method||'GET']);
            if(u.pathname==='/api/platform/ai/dialogs/for-deal')return {result:{offline_read_only:true,dialogs:[]}};
            if(u.searchParams.get('retained_archive')!=='1')throw Error('Provider-independent cache mode required');
            if(u.searchParams.has('cursor')&&u.searchParams.get('archive_key')!==key)throw Error('Exact channel fence required');
            if(u.pathname!=='/api/platform/crm/chat/history')throw Error('Unexpected endpoint');
            if(u.searchParams.has('cursor'))return {source:'cache',archive_key:key,archive_channel:pub,messages:[{external_id:'1',channel:pub,direction:'incoming',body:'Earlier archive',author_name:'Example client',happened_at:'2026-10-28T12:40:00Z'}]};
            return {source:'cache',archive_key:key,archive_channel:pub,next_cursor:'fixture-next',messages:[
              {external_id:'4',channel:'connect:foreign',direction:'incoming',body:'Foreign other source'},
              {external_id:'3',channel:pub,direction:'outgoing',body:'Exact stored archive',author_name:'Example staff',happened_at:'2026-10-29T12:45:00Z'}]};
          }
        });
      },inboxRight);
      const panel=page.locator('#panel');
      assert.deepEqual(await page.evaluate(()=>window.requests),[]);
      await panel.evaluate(node=>{node.hidden=false;node.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:'dialog'}}));});
      await panel.getByText('Exact stored archive').waitFor();
      assert.equal(await panel.getByText('Foreign other source').count(),0);
      assert.equal(await panel.locator('textarea').count(),0);
      assert.deepEqual(await page.evaluate(()=>window.requests.filter(r=>r[0].includes('/crm/chat/history'))),[['/api/platform/crm/chat/history','42','fixture-tenant','31','GET']]);
      await panel.locator('.deal-linked-dialog-tools button').click();
      await panel.getByText('Earlier archive').waitFor();
      assert.deepEqual(await panel.locator('.deal-archive-bubble p').allTextContents(),['Earlier archive','Exact stored archive']);
      assert.deepEqual(await panel.locator('.deal-archive-bubble footer span').allTextContents(),['Example client','Example staff']);
      assert.equal(await panel.locator('.deal-archive-day').count(),2);
      assert.equal(await panel.locator('.deal-archive-bubble time').count(),2);
      const [layout,left,right]=await Promise.all([panel.locator('.deal-archive-transcript').boundingBox(),panel.locator('.deal-archive-bubble').first().boundingBox(),panel.locator('.deal-archive-bubble').last().boundingBox()]);
      assert.ok(left.x-layout.x<25&&layout.x+layout.width-right.x-right.width<25);
      assert.ok(left.width<layout.width*.9&&right.width<layout.width*.9);
      await page.close();
    }
    console.log('PASS saved history: exact deal and channel, separate Kommo subtitle, read-only pagination, 390/1440');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
