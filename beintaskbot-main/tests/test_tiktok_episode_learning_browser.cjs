/* Both widths run in real Chromium; every API and message is synthetic. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const root=path.resolve(__dirname,'../docs'),tenant='00000000-0000-4000-8000-000000000101';
const source='00000000-0000-4000-8000-000000000201',thread='synthetic-tiktok-dialog',agent='00000000-0000-4000-8000-000000000301';
const sourceRevision='a'.repeat(64),scope='b'.repeat(64),workStamp='c'.repeat(64);
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true,permissions:['dialogs']},
  capabilities:{modules:{dialogs:true},dialog_read_access_providers:['tiktok'],tiktok_inbox:source}};
const row={thread,title:'Synthetic customer',can_reply:true,state:'accepted',crm_operator:'33',preview:'Question',last_message_at:1790000000};
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||
   (fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':chromium.executablePath()),args:['--no-sandbox']});
 try{
  for(const width of [1280,390]){
   const page=await browser.newPage({viewport:{width,height:900}}),submissions=[],assignments=[],errors=[];
   page.on('pageerror',error=>errors.push(error.message));
   await page.route('**/*',async route=>{
    const job=route.request(),url=new URL(job.url()),name=url.pathname,query=url.searchParams;
    const reply=(json,status=200)=>route.fulfill({json,status});
    if(name==='/app')return route.fulfill({path:path.join(root,'tenant-app.html')});
    if(name.startsWith('/assets/')){
      const file=path.join(root,path.basename(name));
      return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    if(name==='/api/platform/me')return reply(profile);
    if(name.endsWith('/dialogs/read-access'))return reply({scope,route_revision:sourceRevision,read_window_ms:15000});
    if(name.endsWith('/dialogs/agent-assignment')){
      if(job.method()==='POST'){
        const body=job.postDataJSON();
        assert.equal(body.agent_id,agent);
        assert.equal(body.expected_route_revision,sourceRevision);
        assert.equal(body.route_revision,workStamp);
        assert.equal(body.expected_user_id,33);
        assignments.push(body);
        return reply({success:true,result:{agent_id:agent,revision:1}});
      }
      assert.equal(query.get('expected_route_revision'),sourceRevision);
      return reply({success:true,result:{agents:[{id:agent,name:'Synthetic agent'}],route_revision:workStamp,revision:0,can_manage:true}});
    }
    if(name.endsWith('/knowledge-candidates/operator-episode-submit')){
      assert.equal(job.method(),'POST');
      const body=job.postDataJSON();
      submissions.push(body);
      assert.equal(body.provider,'tiktok');
      assert.equal(body.conversation_id,thread);
      assert.equal(body.source_revision,sourceRevision);
      return submissions.length===1?reply({success:true,result:{request:{status:'waiting_for_history'},candidate_count:0}}):
        reply({success:true,result:{request:{id:agent,status:'completed'},candidate_count:1,agent_name:'Synthetic agent'}});
    }
    if(name==='/api/platform/integrations/tiktok/dialogs'){
      if(query.has('ai'))return reply({available:false});
      assert.ok(job.method()!=='POST'||query.has('read'),'No customer posts allowed');
      if(query.has('thread'))return reply({title:row.title,work:{state:'accepted',operator:'33',revision:1},
        can_reply:true,messages:[{message:'incoming',sequence:1,body:'Question',sender:'Fixture',outgoing:false,sent_at:1790000000}],
        commands:[],operator_events:[],independent_read_scope:scope});
      return reply({dialogs:[row],commands:[]});
    }
    const result=name.endsWith('/dialogs')?{dialogs:[],channels:[],agents:[],next_offset:null}:{};
    return reply({success:true,result});
   });
   await page.goto('https://crm.test/app?view=dialogs');
   await page.locator('[data-tiktok-dialogs] button[data-thread-key]').click();
   const draft=page.locator('[data-tiktok-chat] .operator-composer textarea');
   await draft.fill('Preserve this draft');
   const menu=page.locator('#operatorConversationHeader details summary').first();
   await menu.click();
   await page.locator('[data-tiktok-agent-assignment]').click();
   const modal=page.locator('#operatorGroupSettingsModal');
   await modal.locator('select').selectOption(agent);
   await modal.locator('button[type=submit]').click();
   await modal.waitFor({state:'hidden'});
   assert.equal(assignments.length,1);
   await menu.click();
   await page.locator('[data-operator-episode-learning]').click();
   const learning=page.locator('#operatorEpisodeLearning');
   await learning.getByRole('status').filter({hasText:/первого клика|original click time|ilk klik/}).waitFor();
   await learning.locator('button').first().click();
   await learning.getByRole('status').filter({hasText:/Публикации не было|Nothing was published|Dərc olunmadı/}).waitFor();
   assert.equal(submissions.length,2);
   assert.equal(submissions[0].request_id,submissions[1].request_id);
   assert.equal(await draft.inputValue(),'Preserve this draft');
   assert.deepEqual(errors,[]);
   console.log('PASS TikTok training assignment, pending retry and stable editor at '+width+'px');
   await page.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
