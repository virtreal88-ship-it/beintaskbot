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
    const tenant='00000000-0000-4000-8000-000000000001';
    const token='a'.repeat(64);
    const route={provider:'kommo',lead_id:'101',channel_id:'',conversation_id:'',
      channel_name:'Kommo',task_deal_cache_key:token};
    const member={tenant_id:tenant,telegram_id:'42',role:'manager'};
    window.tenantI18n={language:'en',t:()=>''};
    window.tenantProfileSnapshot={member,integrations:[{provider:'kommo',status:'not_connected'},{provider:'connect',status:'disconnected'}]};
    window.tenantOperator={mountConversation(){throw Error('Must not start an interactive provider conversation');}};
    window.calls=[];
    window.fetch=async(path,options)=>{
     const u=new URL(path,location.origin),query=Object.fromEntries(u.searchParams);
     calls.push({method:options.method,path:u.pathname,query});
     if(u.pathname!=='/api/platform/ai/dialogs/new'||query.task_id!=='601'||query.task_source!=='kommo'
       ||query.lead_id||query.deal_id)throw Error('Must trust the current server-proved deal');
     if(!query.task_deal_cache)return new Response('{}',{status:403}); // No generic dialog permission.
     if(!query.task_deal_cache_key)return new Response(JSON.stringify({success:true,result:{dialogs:[route]}}));
     if(query.task_deal_cache_key!==token)throw Error('Unexpected proof');
     return new Response(JSON.stringify({success:true,result:{dialog:route,messages:[
      {external_id:query.cursor?'older':'newer',body:query.cursor?'Earlier cached reply from Nov 27':'Cached Kommo message'}],
      next_cursor:query.cursor?null:'opaque-page'}}));
    };
    window.tenantTaskDialogTab.mount(document.querySelector('#host'),{
     source:'kommo',row:{id:'601',kommo_lead_id:'wrong-unused',deal_readable:true},member,
     scope:{expected_tenant_id:tenant,expected_user_id:'42'},isCurrent:()=>true});
   });
   await page.getByText('Cached Kommo message',{exact:true}).waitFor();
   await page.getByText('This conversation is read-only.',{exact:true}).waitFor();
   await page.getByRole('button',{name:'Earlier messages',exact:true}).click();
   await page.getByText('Earlier cached reply from Nov 27',{exact:true}).waitFor();
   assert.ok((await page.evaluate(()=>window.calls)).every(r=>r.method==='GET'));
   assert.equal(await page.getByRole('button',{name:/Open full|Start a new chat/}).count(),0);
   assert.deepEqual(errors,[]);
   await page.close();
  }
  console.log('PASS exact cached Kommo task transcript without dialogue grant or provider access at 390/1440');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
