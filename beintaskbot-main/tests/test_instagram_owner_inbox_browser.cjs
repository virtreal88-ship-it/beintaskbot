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
      const owner=role==='owner',writes=[],comments=[],events=[],uploads=[],actions=[],receiptChecks=[],interactive=[];
      const noticeId='abcd0000-0000-4000-8000-000000000123';
      const work={state:'waiting',operator:null,revision:2,source_revision:'a'.repeat(64),last_incoming:'1',available_actions:editor?['accept']:[]};
      let blocked=false,access=true,rich=true,holdHistory=null,resumeAuthority=true;
      const messages=[
        {id:'1',body:'Hello',kind:'text',direction:'incoming',ts:row.updated,attachments:[{key:'photo-1',name:'picture.png',kind:'image',available:true},{key:'audio-1',name:'voice.m4a',kind:'audio',available:true},{key:'missing',kind:'unsupported',available:false}]},
        {id:'out',body:'Quoted reply',kind:'text',direction:'outgoing',ts:row.updated+1,reply_to:'1'},
        {id:'seen',body:'Previous reply',kind:'text',direction:'outgoing',ts:row.updated+2,seen_at:row.updated+3},
      ];
      const picture=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jH3kAAAAASUVORK5CYII=','base64');
      const page=await browser.newPage({viewport:{width,height:850},isMobile:width<900,hasTouch:width<900});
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
        if(pathname==='/api/platform/integrations/instagram/attachment'){
          assert.equal(searchParams.get('thread'),row.id);
          assert.equal(searchParams.get('expected_user_id'),'123');
          assert.equal(searchParams.get('expected_tenant_id'),tenant);
          assert.equal(searchParams.get('source_revision'),work.source_revision);
          if(searchParams.has('receipt')){
            assert.equal(req.method(),'GET');
            const id=searchParams.get('receipt');receiptChecks.push(id);
            const upload=uploads.find(item=>item===id);
            return route.fulfill({json:upload?{state:'accepted',provider_id:'uploaded'}:{state:'unknown'}});
          }
          if(req.method()==='POST'){
            assert(editor&&!blocked&&work.operator==='123');
            assert.equal(searchParams.get('revision'),String(work.revision));
            assert.equal(searchParams.get('name'),'sample.png');assert.equal(searchParams.get('reply_to'),'1');
            assert.equal(req.headers()['content-type'],'image/png');
            assert.deepEqual(req.postDataBuffer(),picture);
            const id=searchParams.get('request');assert.match(id,/^[0-9a-f-]{36}$/);
            uploads.push(id);return route.fulfill({json:{state:'unknown'}});
          }
          assert.equal(searchParams.get('message'),'1');assert.equal(searchParams.get('key'),'photo-1');
          return route.fulfill({contentType:'image/png',body:picture});
        }
        if(pathname==='/api/platform/integrations/instagram/transcription'){
          assert(editor&&!blocked&&work.operator==='123');
          assert.equal(searchParams.get('expected_tenant_id'),tenant);assert.equal(searchParams.get('expected_user_id'),'123');
          const data=req.postDataJSON();assert.equal(data.message,'1');assert.equal(data.key,'audio-1');assert.match(data.request,/^[0-9a-f-]{36}$/);
          assert.equal(data.thread,row.id);assert.equal(data.revision,work.revision);assert.equal(data.source_revision,work.source_revision);
          return route.fulfill({json:{state:'ready',transcript:'Verified transcription'}});
        }
        if(pathname==='/api/platform/integrations/instagram/message-action'){
          const data=req.postDataJSON();assert(editor&&!blocked&&work.operator==='123');
          assert.equal(data.thread,row.id);assert.equal(data.revision,work.revision);assert.equal(data.source_revision,work.source_revision);
          assert.equal(searchParams.get('expected_tenant_id'),tenant);assert.equal(searchParams.get('expected_user_id'),'123');
          assert.match(data.request,/^[0-9a-f-]{36}$/);actions.push(data);
          return route.fulfill({json:{state:'accepted'}});
        }
        if(pathname==='/api/platform/integrations/instagram/dialogs'){
          assert.equal(searchParams.get('expected_tenant_id'),tenant);
          if(!access)return route.fulfill({status:403,json:{error:'forbidden'}});
          if(searchParams.has('notice')){
            assert.equal(searchParams.get('notice'),noticeId);assert.equal(req.method(),'GET');
            return route.fulfill({json:{route:{provider:'instagram',channel_id:source,conversation_id:row.id,source_revision:work.source_revision}}});
          }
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
                available_actions:close?['start']:transfer?(owner?['takeover']:[]):['transfer','close','dismiss',...(['accept','start','takeover'].includes(data.action)?['resume_ai']:[])]});
              events.push({id:'e'+work.revision,action:data.action,employee_name:'Employee A',at:new Date().toISOString()});
              return route.fulfill({json:{work}});
            }
            if(searchParams.has('comment')){
              assert.match(data.request,/^[0-9a-f-]{36}$/);assert.equal(data.note,'Internal note');
              comments.push({id:'n1',note:data.note,employee_name:'Employee A',at:new Date().toISOString()});
              return route.fulfill({json:{state:'saved'}});
            }
            assert.equal(work.operator,'123');assert(!blocked);
            if(data.template){
              assert.match(data.request,/^[0-9a-f-]{36}$/);assert(!data.reply_to);interactive.push(data);
              return route.fulfill({json:{state:'accepted',provider_id:'accepted-choices-'+interactive.length}});
            }
            writes.push(data);
            return route.fulfill({json:{state:'unknown'}});
          }
          if(searchParams.has('thread'))assert.equal(searchParams.get('source_revision'),work.source_revision);
          if(searchParams.has('transfer_targets'))return route.fulfill({json:{targets:[{id:'456',name:'Employee B'}]}});
          const canReply=editor&&work.operator==='123'&&!blocked;
          const history=searchParams.has('thread');
          const historyWork={...work,available_actions:work.available_actions.filter(action=>resumeAuthority||action!=='resume_ai')};
          const reply=history?{work:historyWork,account_username:'company',internal_comments:comments,operator_events:events,can_transcribe:canReply,
            can_send_templates:canReply&&rich,can_send_media:canReply&&rich,can_message_action:canReply&&rich,
            can_comment:editor&&work.operator==='123'&&work.state==='accepted',can_reply:canReply,send_block_reason:canReply?null:blocked?'outside_window':work.state==='closed'?'closed':editor?'accept_required':'source_readonly',
            messages}:{dialogs:[{...row,can_reply:canReply,can_comment:editor&&work.operator==='123'&&work.state==='accepted',
              work:{...work,may_check_resume_ai:resumeAuthority&&editor&&work.operator==='123',
                available_actions:work.available_actions.filter(action=>action!=='resume_ai')},needs_employee:work.state==='waiting'}]};
          if(history&&holdHistory){
            const held=holdHistory;holdHistory=null;held.entered();await held.release;
          }
          return route.fulfill({json:reply});
        }
        return route.fulfill({json:{success:true,result:pathname.endsWith('/dialogs')?{dialogs:[],channels:[],agents:[],next_offset:null}:{}}});
      });
      await page.goto('https://crm.test/app?view=dialogs&site_lang='+lang+(owner?'&instagram_notice='+noticeId:''));
      const inboxRow=page.locator('[data-thread-key*="instagram"]');
      const status=inboxRow.locator('[data-needs-employee]');
      await status.waitFor({state:'attached'});
      assert.equal(await status.textContent(),{ru:'Нужен сотрудник',az:'Əməkdaş tələb olunur',en:'Employee needed'}[lang]);
      if(!owner){
        const bounds=await status.boundingBox();
        assert(bounds&&bounds.x>=0&&bounds.x+bounds.width<=width);
        await inboxRow.click();
      }
      const text=page.locator('#operatorConversationContent .operator-composer textarea');
      await page.locator('#operatorConversationContent .operator-message').first().waitFor({timeout:8000}).catch(async error=>{
        throw new Error([error.message,...errors,await page.locator('#operatorConversationContent').innerText()].join('\n'));
      });
      const content=page.locator('#operatorConversationContent');
      if(width<900){
        const expected=await page.evaluate(()=>history.state?.operatorDialog);
        assert.equal(expected?.provider,'instagram');assert.equal(expected?.source_revision,work.source_revision);
        const depth=await page.evaluate(()=>history.length);
        await page.goBack();
        await text.waitFor({state:'hidden'});
        await page.goForward();
        await text.waitFor();
        assert.equal(await page.evaluate(()=>history.length),depth);
        await page.locator('#operatorConversationHeader .operator-back-to-list').click();
        await text.waitFor({state:'hidden'});
        await page.goForward();
        await text.waitFor();
      }
      const commentTab=content.locator('.dialog-source-tabs button').last();
      const action=name=>page.locator('[data-operator-lifecycle="'+name+'"]');
      assert(await text.isDisabled());
      assert(await commentTab.isDisabled());
      assert(await content.locator('[data-instagram-attach]').isDisabled());
      assert.equal(await content.locator('[data-delivery-state=read]').count(),1);
      assert.equal(await content.locator('[data-message-id="out"] [data-delivery-state]').count(),0);
      assert.equal(await content.locator('[data-quote-jump="1"] .operator-quote-preview').innerText(),'Hello');
      const received=content.locator('[data-message-id="1"]'),files=received.locator('[data-ig-attachments] section');
      assert.equal(await files.count(),3);assert.equal(await files.last().locator('a').count(),0);
      assert(await received.locator('[data-ig-transcription]').isHidden());
      const download=new URL(await files.first().locator('a').getAttribute('href'),'https://crm.test');
      assert.equal(download.origin,'https://crm.test');assert.equal(download.searchParams.get('download'),'1');
      await files.first().getByRole('button').click();
      await files.first().locator('img[src^="blob:"]').waitFor();
      assert.equal(actions.length,0);
      if(editor){
        await action('accept').click();
        const resume=page.locator('[data-resume-ai]');
        await resume.waitFor();
        assert.equal(await resume.textContent(),lang==='ru'?'Возобновить ИИ':'AI-ni bərpa et');
        let resumeReadEntered,releaseResumeRead;
        const historyStarted=new Promise(resolve=>{resumeReadEntered=resolve;});
        holdHistory={entered:resumeReadEntered,release:new Promise(resolve=>{releaseResumeRead=resolve;})};
        await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
        await historyStarted;
        assert.equal(await resume.isVisible(),true,'queue response must not clear the confirmed history control');
        resumeAuthority=false;
        await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
        await resume.waitFor({state:'detached'});
        const oldDetail=page.waitForResponse(response=>response.url().includes('/instagram/dialogs?')&&new URL(response.url()).searchParams.has('thread'));
        releaseResumeRead();
        await oldDetail;
        assert.equal(await resume.count(),0,'stale detail may not restore a revoked action');
        resumeAuthority=true;
        await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
        await resume.waitFor();
        await resume.click();
        await resume.waitFor({state:'hidden'});
        assert.equal(events.at(-1)?.action,'resume_ai');
        assert.equal(writes.length,0);

        const transcript=received.locator('[data-ig-transcription]');
        await transcript.getByRole('button').click();
        await transcript.getByText('Verified transcription').waitFor();
        const menu=received.locator('[data-instagram-actions]');
        await menu.locator('summary').click();await menu.locator('[data-emoji="👍"]').click();
        await page.waitForFunction(()=>!document.querySelector('[data-instagram-actions]')?.open);
        await menu.locator('summary').click();await menu.locator('[role=menuitem]').first().click();
        await content.locator('[data-instagram-quote]:visible').waitFor();
        assert.equal(actions[0].action,'react');assert.equal(actions[0].reaction,'👍');
        assert.equal(await received.locator('.operator-reaction-row').count(),0);
        await menu.locator('summary').click();await menu.locator('[role=menuitem]').last().click();
        assert.equal(actions.at(-1).action,'mark_seen');
        assert.equal(await content.locator('[data-message-id="out"] [data-delivery-state]').count(),0);
        await text.pressSequentially('test');
        await page.waitForRequest(request=>request.url().includes('/message-action?')&&request.postDataJSON().action==='typing_on');
        await text.fill('');
        const picker=content.locator('.operator-composer input[type=file]');
        await picker.setInputFiles({name:'bad.exe',mimeType:'application/x-msdownload',buffer:picture});
        assert.equal(await page.locator('.operator-media-preview[open]').count(),0);
        await picker.setInputFiles({name:'sample.png',mimeType:'image/png',buffer:picture});
        const preview=page.locator('.operator-media-preview[open]');
        await preview.waitFor();assert.equal(await preview.locator('textarea,input').count(),0);
        assert.equal(uploads.length,0);
        blocked=true;
        const reopen=()=>page.evaluate(route=>window.tenantInstagramDialogs.openRoute(route),{provider:'instagram',channel_id:source,conversation_id:row.id,source_revision:work.source_revision});
        await reopen();await preview.waitFor({state:'detached'});
        assert(await transcript.isHidden());assert.equal(await transcript.locator('p').textContent(),'');
        assert.equal(uploads.length,0);
        blocked=false;await reopen();
        await picker.setInputFiles({name:'sample.png',mimeType:'image/png',buffer:picture});
        await preview.locator('#operatorMediaPreviewSend').click();
        await preview.waitFor({state:'detached'});
        await content.locator('[data-instagram-check]').click();
        await content.locator('[data-instagram-check]').waitFor({state:'hidden'});
        assert.equal(uploads.length,1);assert.deepEqual(receiptChecks,[uploads[0]]);
        await content.locator('[data-instagram-quote]').waitFor({state:'hidden'});
        const configure=page.locator('[data-ig-choice-open]'),options=content.locator('[data-ig-choice-editor]');
        const sendDraft=content.locator('.operator-composer [type=submit]');
        await page.locator('#operatorMoreActions summary').click();await configure.click();
        await text.fill('Choose an option');await options.locator('[data-option] input').fill('20'.repeat(11));
        await sendDraft.click();assert.equal(interactive.length,0);assert.equal(writes.length,0);
        await options.locator('[data-option] input').fill('Call');await sendDraft.click();
        await options.waitFor({state:'hidden'});await page.waitForFunction(()=>document.querySelector('#operatorConversationContent .operator-composer textarea').value==='');
        assert.deepEqual(interactive[0].template,{kind:'quick_replies',options:[{type:'reply',title:'Call'}]});
        await page.locator('#operatorMoreActions summary').click();await configure.click();
        await options.locator(':scope > select').selectOption('buttons');const choice=options.locator('[data-option]');
        await choice.locator('select').selectOption('web_url');await choice.locator('input').first().fill('Support');
        await choice.locator('[type=url]').fill('https://example.com/support');await text.fill('Open support');await sendDraft.click();
        await options.waitFor({state:'hidden'});await page.waitForFunction(()=>document.querySelector('#operatorConversationContent .operator-composer textarea').value==='');
        assert.deepEqual(interactive[1].template,{kind:'buttons',options:[{type:'web_url',title:'Support',url:'https://example.com/support'}]});
        // Have an older history request still delivering yesterday's capabilities.
        let entered,release;
        const sawOldHistory=new Promise(resolve=>{entered=resolve;});
        holdHistory={entered,release:new Promise(resolve=>{release=resolve;})};
        const oldRead=reopen();
        await sawOldHistory;
        rich=false;
        await page.evaluate(route=>{
          window.__pendingFreshInstagramRead=window.tenantInstagramDialogs.openRoute(route);
        },{provider:'instagram',channel_id:source,conversation_id:row.id,source_revision:work.source_revision});
        release();
        await oldRead;
        assert(await page.evaluate(()=>window.__pendingFreshInstagramRead));
        assert(await configure.isHidden());assert(await content.locator('[data-instagram-attach]').isDisabled());
        assert(await menu.isHidden());assert(await text.isEnabled());
        rich=true;await reopen();
        await menu.locator('summary').click();await menu.locator('[role=menuitem]').first().click();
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
        assert.equal(writes.length,1);assert.equal(writes[0].reply_to,'1');
        assert.equal(receiptChecks.at(-1),writes[0].request);
        await text.evaluate(editor=>{editor.focus();editor.setSelectionRange(2,5);window.stableIGEditor=editor;
          window.stableIGClose=document.querySelector('[data-operator-lifecycle="close"]');});
        work.revision++;work.last_incoming='fresh-follow-up';
        messages.push({id:'fresh-follow-up',body:'Synthetic incoming during typing',kind:'text',direction:'incoming',ts:row.updated+500_000});
        await reopen();
        await content.getByText('Synthetic incoming during typing',{exact:true}).waitFor();
        assert(await text.evaluate(editor=>editor===stableIGEditor&&editor===document.activeElement&&editor.selectionStart===2&&editor.selectionEnd===5&&
          document.querySelector('[data-operator-lifecycle="close"]')===stableIGClose),'new incoming preserves the mounted editor and unchanged close action');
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
        if(width<900){
          await page.goBack();
          await page.locator('#operatorCompanyPanel').waitFor({state:'hidden'});
          assert(await text.isVisible());
        }else await page.locator('#operatorCompanyPanelClose').click();
        await page.locator('#operatorMoreActions summary').click();
        await action('transfer').click();await page.locator('#operatorMoreActions select').selectOption('456');
        await action('transfer').click();
        await page.waitForFunction(()=>!document.querySelector('[data-operator-lifecycle="transfer"]'));
        assert.equal(work.operator,'456');
        assert.equal(writes.length,1);
        if(owner){
          assert(await text.isDisabled());await action('takeover').click();
          await action('close').waitFor();assert.equal(work.operator,'123');
        }
        await page.reload();
        if(width<900)await text.waitFor();
        else await page.locator('[data-thread-key*="instagram"]').click();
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
