const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const code=fs.readFileSync('docs/tenant-task-dialog-tab.js','utf8');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,1440]){
   const page=await browser.newPage({viewport:{width,height:820}});
   await page.route('**/*',r=>r.request().isNavigationRequest()
     ?r.fulfill({contentType:'text/html',body:'<main class="modal show"><div id="host"></div></main>'}):r.abort());
   await page.goto('https://synthetic-crm.fixture/app');
   const errors=[];page.on('pageerror',e=>errors.push(e.message));
   await page.addScriptTag({content:code});
   await page.evaluate(()=>{
    const tenant='00000000-0000-4000-8000-000000000001',channel='00000000-0000-4000-8000-000000000077';
    const task={provider:'connect',channel_id:channel,conversation_id:'exact',lead_id:'50',
      channel_name:'WhatsApp',customer_name:'Exact task route',offline_task_history:true};
    const duplicate={...task,offline_task_history:false,customer_name:'Duplicate task candidate',task_client_history_key:'dedupe'};
    const client={...duplicate,conversation_id:'by-client',lead_id:'51',customer_name:'Customer candidate',task_client_history_key:'client'};
    const deal={provider:'kommo',channel_id:'',conversation_id:'',lead_id:'52',
      channel_name:'Kommo',customer_name:'Current deal cache',task_deal_cache_key:'a'.repeat(64)};
    const member={tenant_id:tenant,telegram_id:'42'};
    window.tenantI18n={language:'en',t:()=>''};
    window.tenantProfileSnapshot={member,integrations:[]};
    window.tenantOperator={mountConversation(){throw Error('No provider controls');}};
    window.calls=[];
    let explicit=true;
    const response=result=>new Response(JSON.stringify({success:true,result}));
    window.fetch=async(path,options)=>{
     const u=new URL(path,location.origin),query=Object.fromEntries(u.searchParams);
     calls.push({method:options.method,path:u.pathname,query});
     if(u.pathname!=='/api/platform/ai/dialogs/new'||query.task_id!=='601'||query.deal_id)throw Error('wrong path');
     if(query.task_deal_cache){
      if(query.client_dialogues||query.history||query.lead_id)throw Error('mixed histories');
      return response(query.task_deal_cache_key?{dialog:deal,messages:[{id:'kommo',body:'Known deal dialogue'}]}:{dialogs:[deal]});
     }
     if(query.history){
      if(query.task_client_history_key)return response({dialog:client,messages:[{id:'client',body:'Known client dialogue'}]});
      return response({dialog:task,messages:[{id:'task',body:'Known explicit task dialogue'}]});
     }
     if(query.client_dialogues!=='1')throw Error('missing customer opt-in');
     return response({dialogs:explicit?[task,duplicate,client]:[client],compose_phone:''});
    };
    window.openTask=hasDirect=>{
     explicit=hasDirect;
     tenantTaskDialogTab.mount(document.querySelector('#host'),{
      source:'kommo',row:{id:'601',kommo_lead_id:'999',deal_readable:true},member,
      scope:{expected_tenant_id:tenant,expected_user_id:'42'},isCurrent:()=>true});
    };
    openTask(true);
   });
   await page.getByText('Known explicit task dialogue',{exact:true}).waitFor();
   assert.equal(await page.getByRole('button',{name:/Duplicate task candidate/}).count(),0);
   assert.deepEqual(await page.locator('.task-dialog-source-list button').allTextContents().then(values=>
      values.map(value=>value.match(/Exact task route|Current deal cache|Customer candidate/)[0])),
      ['Exact task route','Current deal cache','Customer candidate']);
   await page.getByRole('button',{name:/Customer candidate/}).click();
   await page.getByText('Known client dialogue',{exact:true}).waitFor();
   await page.evaluate(()=>openTask(false));
   await page.getByText('Known deal dialogue',{exact:true}).waitFor();
   assert.ok((await page.evaluate(()=>window.calls)).every(r=>r.method==='GET'));
   assert.equal(await page.getByRole('button',{name:/Open full|Start a new chat/}).count(),0);
   assert.deepEqual(errors,[]);
   await page.close();
  }
  console.log('PASS merged task priorities and independent read-only modes on 390/1440');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
