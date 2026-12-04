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
    for(const [role,width,editor,lang] of [['owner',1280,true,'ru'],['employee',390,true,'az'],['employee',390,false,'en']]){
      const owner=role==='owner',writes=[],comments=[],events=[];
      const work={state:'waiting',operator:null,revision:2,source_revision:'source-revision',last_incoming:'1',available_actions:editor?['accept']:[]};
      let blocked=false,access=true;
      const messages=[{id:'1',body:'Hello',kind:'text',direction:'incoming',ts:row.updated}];
      const page=await browser.newPage({viewport:{width,height:850}});
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      await page.route('**/*',async route=>{
        const req=route.request(), {pathname,searchParams}=new URL(req.url());
        if(pathname==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
        if(pathname.startsWith('/assets/')){
          const file=path.join(docs,path.basename(pathname));
          return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
        }
        if(pathname==='/api/platform/me')return route.fulfill({json:{success:true,member:{tenant_id:tenant,telegram_id:123,role,active:true},
          capabilities:{instagram_gateway:owner,instagram_inbox:source,dialog_reply_templates:editor,modules:{dialogs:true,integrations:true}}}});
        if(pathname==='/api/platform/ai/dialogs/reply-templates')return route.fulfill({json:{success:true,result:{
          available:true,templates:[{id:'welcome',name:'Welcome',body:'Welcome back.',visibility:'personal'}],allowed_visibility:['personal']}}});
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
          if(!access)return route.fulfill({status:403,json:{error:'forbidden'}});
          if(req.method()==='POST'){
            const data=req.postDataJSON();
            assert.equal(data.source_revision,work.source_revision);
            if(searchParams.has('read'))return route.fulfill({json:{state:'read'}});
            assert(editor);
            assert.equal(data.revision,work.revision);
            if(searchParams.has('work')){
              assert(work.available_actions.includes(data.action));
              assert.match(data.request,/^[0-9a-f-]{36}$/);
              if(data.action==='transfer')assert.equal(data.target,'456');
              if(data.action==='dismiss')assert.equal(data.message,work.last_incoming);
              ++work.revision;
              const close=data.action==='close',transfer=data.action==='transfer';
              Object.assign(work,{no_reply_marked:data.action==='dismiss',state:close?'closed':'accepted',operator:close?null:transfer?'456':'123',employee_name:close?'':transfer?'Employee B':'Employee A',
                available_actions:close?['start']:transfer?(owner?['takeover']:[]):['transfer','close','dismiss']});
              events.push({id:'e'+work.revision,action:data.action,employee_name:'Employee A',at:new Date().toISOString()});
              return route.fulfill({json:{work}});
            }
            if(searchParams.has('comment')){
              assert.match(data.request,/^[0-9a-f-]{36}$/);assert.equal(data.note,'Internal note');
              comments.push({id:'n1',note:data.note,employee_name:'Employee A',at:new Date().toISOString()});
              return route.fulfill({json:{state:'saved'}});
            }
            assert.equal(work.operator,'123');assert(!blocked);writes.push(data);
            return route.fulfill({json:{state:'unknown'}});
          }
          if(searchParams.has('thread'))assert.equal(searchParams.get('source_revision'),work.source_revision);
          if(searchParams.has('transfer_targets'))return route.fulfill({json:{targets:[{id:'456',name:'Employee B'}]}});
          const canReply=editor&&work.operator==='123'&&!blocked;
          return route.fulfill({json:searchParams.has('thread')?{work,account_username:'company',internal_comments:comments,operator_events:events,
            can_comment:editor&&work.operator==='123'&&work.state==='accepted',can_reply:canReply,send_block_reason:canReply?null:blocked?'outside_window':work.state==='closed'?'closed':editor?'accept_required':'source_readonly',
            messages}:{dialogs:[{...row,work}]}});
        }
        return route.fulfill({json:{success:true,result:pathname.endsWith('/dialogs')?{dialogs:[],channels:[],agents:[],next_offset:null}:{}}});
      });
      await page.goto('https://crm.test/app?view=dialogs&site_lang='+lang);
      await page.locator('[data-thread-key*="instagram"]').click();
      const text=page.locator('#operatorConversationContent .operator-composer textarea');
      await page.locator('#operatorConversationContent .operator-message').first().waitFor({timeout:8000}).catch(async error=>{
        throw new Error([error.message,...errors,await page.locator('#operatorConversationContent').innerText()].join('\n'));
      });
      const content=page.locator('#operatorConversationContent');
      const commentTab=content.locator('.dialog-source-tabs button').last();
      const action=name=>page.locator('[data-operator-lifecycle="'+name+'"]');
      assert(await text.isDisabled());
      assert(await commentTab.isDisabled());
      if(editor){
        await action('accept').click();
        await page.locator('#operatorMoreActions summary').click();
        await page.locator('#operatorReplyTemplatesOpen').click();
        await page.locator('#operatorReplyTemplateModal [data-reply-template-insert]').click();
        assert.equal(await text.inputValue(),'Welcome back.');assert.equal(writes.length,0);
        await text.fill('Test reply');
        await page.locator('.operator-message').first().evaluate(node=>{node.dataset.preserved='yes';});
        await commentTab.click();
        await content.locator('.dialog-note-input').fill('Internal note');
        await content.locator('.dialog-note-send').click();
        await content.locator('[data-internal-comment-body]').filter({hasText:'Internal note'}).waitFor();
        assert.equal(writes.length,0);
        assert.equal((await content.locator('.operator-message').first().getAttribute('data-preserved')),'yes');
        await content.getByRole('button',{name:'Instagram',exact:true}).click();
        assert.equal(await text.inputValue(),'Test reply');
        const send=page.locator('#operatorConversationContent .operator-composer [type=submit]');
        await send.click();
        await page.waitForFunction(()=>!document.querySelector('#operatorConversationContent textarea').readOnly);
        await send.click();
        await page.waitForFunction(()=>!document.querySelector('#operatorConversationContent textarea').readOnly);
        assert.equal(writes.length,2);
        assert.equal(writes[0].request,writes[1].request);
        await action('dismiss').click();await page.waitForFunction(()=>document.querySelector('[data-operator-lifecycle="dismiss"]')?.getAttribute('aria-pressed')==='true');
        await action('close').click();await action('start').waitFor();
        assert(await text.isDisabled());assert(await commentTab.isDisabled());
        blocked=true;
        if(owner)await action('start').click();
        else{
          Object.assign(work,{state:'waiting',operator:null,employee_name:null,last_incoming:'2',revision:work.revision+1,available_actions:['accept']});
          messages.push({id:'2',body:'Fresh customer message',kind:'text',direction:'incoming',ts:row.updated+1_000_000});
          await action('accept').waitFor();
          await content.getByText('Fresh customer message',{exact:true}).waitFor();
          await action('accept').click();
        }
        await action('close').waitFor();
        assert(await text.isDisabled());assert(await commentTab.isEnabled());
        await content.getByText(/24/).last().waitFor();
        await page.locator('#operatorCompanyPanelOpen').click();
        assert(await page.locator('#operatorCompanyPanel[open]').isVisible());
        await page.locator('#operatorCompanyPanelClose').click();
        await page.locator('#operatorMoreActions summary').click();
        await action('transfer').click();await page.locator('#operatorMoreActions select').selectOption('456');
        await action('transfer').click();
        await page.waitForFunction(()=>!document.querySelector('[data-operator-lifecycle="transfer"]'));
        assert.equal(work.operator,'456');
        assert.equal(writes.length,2);
        if(owner){
          assert(await text.isDisabled());await action('takeover').click();
          await action('close').waitFor();assert.equal(work.operator,'123');
        }
        await page.reload();
        await page.locator('[data-thread-key*="instagram"]').click();
        await content.locator('[data-internal-comment-body]').filter({hasText:'Internal note'}).waitFor();
        assert.equal(await text.inputValue(),'Test reply');assert(await text.isDisabled());
      }
      if(owner){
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
      }else if(!editor){
        assert(await text.isDisabled());
        assert.equal(writes.length,0);
        access=false;
        await page.locator('#operatorConversationContent .operator-message').first().waitFor({state:'detached'});
        assert.equal(await page.locator('[data-thread-key*="instagram"]').count(),0);
      }
      assert.deepEqual(errors,[]);await page.close();
    }
    process.stdout.write('PASS Instagram lifecycle, private notes, Meta window, transfer, stable history nodes, owner and employee access on desktop/mobile\n');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
