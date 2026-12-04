const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_PATH || '../.support-test-deps/node_modules/playwright');

const docs = path.resolve(__dirname,'../docs');
const source='00000000-0000-0000-0000-000000000101';
const tenant='00000000-0000-0000-0000-000000000102';
const row={id:'300',title:'Example Customer',username:'sample',pending:1,preview:'Hello',updated:1800000000000000,unread:1};

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||chromium.executablePath()});
  try {
    for(const role of ['owner','employee']){
      const owner=role==='owner', writes=[];
      const page=await browser.newPage({viewport:{width:owner?1280:390,height:850}});
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      await page.route('**/*',async route=>{
        const req=route.request(), {pathname,searchParams}=new URL(req.url());
        if(pathname==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
        if(pathname.startsWith('/assets/')){
          const file=path.join(docs,path.basename(pathname));
          return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
        }
        if(pathname==='/api/platform/me')return route.fulfill({json:{success:true,member:{tenant_id:tenant,telegram_id:123,role,active:true},
          capabilities:{instagram_gateway:owner,instagram_inbox:source,modules:{dialogs:true,integrations:true}}}});
        if(pathname==='/api/platform/integrations/instagram/account'){
          assert(owner);
          if(req.method()==='POST'){
            assert.deepEqual(req.postDataJSON(),{action:'connect',username:'example',access_token:'fixture-'.repeat(4)});
            return route.fulfill({json:{success:true,state:'connected',username:'example',retry_at:0}});
          }
          return route.fulfill({json:{success:true,state:'disconnected',retry_at:0}});
        }
        if(pathname==='/api/platform/integrations/instagram/dialogs'){
          assert.equal(searchParams.get('expected_tenant_id'),tenant);
          if(req.method()==='POST'){
            const data=req.postDataJSON();
            if(searchParams.get('read')!=='1'){assert(owner);writes.push(data);}
            return route.fulfill({json:{state:'unknown'}});
          }
          return route.fulfill({json:searchParams.has('thread')?{can_reply:owner,messages:[{id:'1',body:'Hello',kind:'text',direction:'incoming',ts:row.updated}]}:{dialogs:[row]}});
        }
        return route.fulfill({json:{success:true,result:pathname.endsWith('/dialogs')?{dialogs:[],channels:[],agents:[],next_offset:null}:{}}});
      });
      await page.goto('https://crm.test/app?view=dialogs');
      await page.locator('[data-thread-key*="instagram"]').click();
      const text=page.locator('#operatorConversationContent .operator-composer textarea');
      await page.locator('#operatorConversationContent .operator-message').first().waitFor();
      if(owner){
        await text.fill('Test reply');
        const send=page.locator('#operatorConversationContent .operator-composer [type=submit]');
        await send.click();
        await page.waitForFunction(()=>!document.querySelector('#operatorConversationContent textarea').readOnly);
        await send.click();
        await page.waitForFunction(()=>!document.querySelector('#operatorConversationContent textarea').readOnly);
        assert.equal(writes.length,2);
        assert.equal(writes[0].request,writes[1].request);
        await page.goto('https://crm.test/app?view=integrations');
        const card=page.locator('#chakra-integrations-root').getByText('Instagram',{exact:true});
        await card.locator('xpath=ancestor::*[.//button][1]//button').click();
        await page.locator('[data-instagram-connection]').waitFor();
        const form=page.locator('[data-instagram-connection] form');
        await form.locator('[name=username]').fill('example');
        await form.locator('[name=access_token]').fill('fixture-'.repeat(4));
        await form.locator('[type=submit]').click();
        await page.getByText(/@example/).waitFor();
        assert.equal(await page.locator('[data-instagram-connection] input').count(),0);
      }else{
        assert(await text.isDisabled());
        assert.equal(writes.length,0);
      }
      assert.deepEqual(errors,[]);await page.close();
    }
    process.stdout.write('PASS Instagram owner connection, unknown-send replay and read-only employee\n');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
