const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_PATH || '../.support-test-deps/node_modules/playwright');

const root=path.resolve(__dirname,'..','docs');
const tenant='00000000-0000-0000-0000-000000000101';
const source='00000000-0000-0000-0000-000000000201';
const thread='synthetic-tiktok-conversation';
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true},
  capabilities:{tiktok_inbox:source,modules:{dialogs:true}}};
const work={state:'accepted',operator:'33',revision:1};
const incoming={message:'incoming',sequence:1,sender:'Test contact',outgoing:false,body:'Customer question',sent_at:1790000000};
const row={thread,title:'Synthetic customer',can_reply:true,state:'accepted',crm_operator:'33',preview:incoming.body,last_message_at:incoming.sent_at};

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||
   (fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':chromium.executablePath()),args:['--no-sandbox']});
 try{
  for(const width of [1366,390]){
   const page=await browser.newPage({viewport:{width,height:900}});
   const sends=[],requests=[],errors=[];
   let messages=[incoming],deliveries=[],approvalRequired=false;
   const readApprovals=[];
   page.on('pageerror',error=>errors.push(error.message));
   await page.route('**/*',async route=>{
    const job=route.request(),url=new URL(job.url()),name=url.pathname,query=url.searchParams;
    if(name==='/app')return route.fulfill({path:path.join(root,'tenant-app.html')});
    if(name.startsWith('/assets/')){
     const file=path.join(root,path.basename(name));
     return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    if(name==='/api/platform/me')return route.fulfill({json:profile});
    if(name==='/api/platform/ai/tool-operations/00000000-0000-0000-0000-000000000301'){
      const command=job.postDataJSON();
      assert.equal(command.expected_tenant_id,tenant);assert.equal(command.expected_user_id,33);
      readApprovals.push(command.decision);
      return route.fulfill({json:{success:true,result:{state:'applied',result:{document_count:1}}}});
    }
    if(name==='/api/platform/integrations/tiktok/dialogs'){
     assert.equal(query.get('inbox'),'1');
     if(query.has('ai')){
      if(job.method()==='GET')return route.fulfill({json:{available:true,review:true}});
      const command=job.postDataJSON();
      requests.push(command);
      const latest=messages.at(-1);
      if(approvalRequired)return route.fulfill({json:{available:true,approval_required:true,source_message_id:latest.message,
        tool_operations:[{id:'00000000-0000-0000-0000-000000000301',tool_id:'crm.documents',text:''}]}});
      return route.fulfill({json:{available:true,text:command.review?'Review this reply':'Manual AI draft',source_message_id:latest.message}});
     }
     if(job.method()==='POST'&&!query.has('read')&&!query.has('work')){
      const command=job.postDataJSON();
      assert.equal(command.thread,thread);
      sends.push(command);
      deliveries=[{id:command.request,receipt:'outgoing',status:'accepted',text:command.text}];
      messages=[...messages,{message:'outgoing',sequence:3,sender:'Staff',outgoing:true,body:command.text,sent_at:1790000002}];
      return route.fulfill({json:{status:'accepted',message_id:'outgoing'}});
     }
     if(query.has('thread')){
      const history=query.has('after')?messages.filter(row=>row.sequence>Number(query.get('after'))):messages;
      return route.fulfill({json:{title:row.title,work,can_reply:true,messages:history,commands:deliveries,operator_events:[]}});
     }
     return route.fulfill({json:{dialogs:[row],commands:deliveries}});
    }
    const result=name.endsWith('/dialogs')?{dialogs:[],channels:[],agents:[],next_offset:null}:
      name.endsWith('/support-tickets')?{tickets:[],channels:[],members:[],next_offset:null}:{};
    return route.fulfill({json:{success:true,result}});
   });
   await page.goto('https://crm.test/app?view=dialogs');
   await page.locator('[data-tiktok-dialogs] button[data-thread-key]').click();
   const editor=page.locator('[data-tiktok-chat] .operator-composer textarea');
   await page.waitForFunction(()=>document.querySelector('[data-tiktok-chat] textarea')?.value==='Review this reply');
   assert.equal(sends.length,0);
   assert.deepEqual(requests,[{thread,review:true}]);
   await editor.fill('');
   await page.locator('[data-external-draft]').click();
   await page.waitForFunction(()=>document.querySelector('[data-tiktok-chat] textarea')?.value==='Manual AI draft');
   assert.equal(requests[1].thread,thread);
   assert.ok(requests[1].request);
   assert.equal(sends.length,0);
   await editor.fill('The employee edited this draft');
   approvalRequired=true;
   await page.locator('[data-external-draft]').click();
   await page.locator('#operatorAIToolOperations button').first().waitFor();
   assert.equal(await editor.inputValue(),'The employee edited this draft');
   assert.equal(requests.length,3);
   await page.locator('#operatorAIToolOperations button').first().click();
   await page.waitForFunction(()=>!document.querySelector('#operatorAIToolOperations button'));
   assert.deepEqual(readApprovals,['approve']);
   assert.equal(requests.length,3,'read approval never automatically requests another AI draft');
   assert.equal(sends.length,0);
   assert.equal(await editor.inputValue(),'The employee edited this draft');
   approvalRequired=false;
   await page.locator('[data-tiktok-send]').click();
   await page.waitForFunction(()=>document.querySelector('[data-message-id="outgoing"]'));
   assert.equal(sends.length,1);
   assert.equal(sends[0].text,'The employee edited this draft');
   assert.equal(await page.getByText('The employee edited this draft',{exact:true}).count(),1);
   assert.deepEqual(errors,[]);
   console.log('PASS TikTok review, manual draft and one explicit send at '+width+'px');
   await page.close();
  }
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
