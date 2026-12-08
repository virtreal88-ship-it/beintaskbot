const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const scripts=['tenant-deal-dialogue.js','tenant-task-dialog-tab.js'];
const ids={tenant:'00000000-0000-4000-8000-000000000001',channel:'00000000-0000-4000-8000-000000000077'};
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:820}});
      await page.route('**/*',r=>r.request().isNavigationRequest()
        ?r.fulfill({contentType:'text/html',body:'<main id="modal" class="modal show"><div id="deal"></div><div id="legacy"></div><section id="task"></section></main>'})
        :r.abort());
      await page.goto('https://synthetic-crm.fixture/app');
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      for(const name of scripts)await page.addScriptTag({content:fs.readFileSync('docs/'+name,'utf8')});
      await page.evaluate(({channel,tenant})=>{
        window.requests=[];
        const actor={tenant_id:tenant,telegram_id:'42',role:'manager'};
        const route={provider:'connect',channel_id:channel,conversation_id:'only-linked-route',lead_id:'58',channel_name:'WhatsApp'};
        const dealRoute={...route,deal_link_id:'only-link',offline_read_only:true};
        const taskRoute={...route,offline_task_history:true,deal_link_id:'only-link',task_deal_history_key:'saved-association'};
        const page=(dialog,body)=>({dialog,messages:[{id:'m1',body}]});
        async function api(path,opts={}){
          const u=new URL(path,location.origin);
          const method=opts.method||'GET';
          window.requests.push({path:u.pathname,query:Object.fromEntries(u.searchParams),method});
          if(u.pathname.includes('for-deal'))return {result:{dialogs:[dealRoute],offline_read_only:true}};
          if(u.pathname.includes('deal-history'))return {result:page(dealRoute,'Saved deal transcript')};
          if(u.pathname.endsWith('/new')){
            if(u.searchParams.get('history')==='1')return {result:page(taskRoute,'Saved task transcript')};
            return {result:{dialogs:[taskRoute],compose_phone:''}};
          }
          throw new Error('Invalid request: '+path);
        }
        window.tenantProfileSnapshot={member:actor,integrations:[]};
        window.tenantI18n={language:'en',t:()=>''};
        window.tenantOperator={hasRight:()=>true,messageMarkup:messages=>messages.map(item=>'<article>'+item.body+'</article>').join(''),
          bindHistoryMessages:()=>{},mountConversation:()=>{throw Error('live dialog must not mount');}};
        window.tenantDialogNewChat={openForDeal:()=>{throw Error('compose must not open');}};
        window.fetch=async(path,options)=>new Response(JSON.stringify(await api(path,options)),{headers:{'Content-Type':'application/json'}});
        const panel=document.querySelector('#deal');
        const chat=document.querySelector('#legacy');
        const modal=document.querySelector('#modal');
        window.dealPane=tenantDealDialogue.mount({panel,chat,modal,source:'kommo',id:'620',member:actor,api,
          current:()=>true,legacyChat:{channel_name:'Kommo'},openLegacyChat:()=>{throw Error('legacy must not open');}});
        window.openTask=()=>tenantTaskDialogTab.mount(document.querySelector('#task'),{
          source:'kommo',row:{id:'621',kommo_lead_id:'620',deal_readable:true},member:actor,
          scope:{expected_tenant_id:tenant,expected_user_id:'42'},isCurrent:()=>true});
      },ids);
      await page.getByText('Saved deal transcript',{exact:true}).waitFor();
      assert.equal(await page.getByRole('button',{name:'Start a new chat'}).count(),0);
      await page.evaluate(()=>{
        const panel=document.querySelector('#deal');
        panel.hidden=true;panel.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:'feed'}}));
        panel.hidden=false;panel.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:'dialog'}}));
      });
      await page.getByText('Saved deal transcript',{exact:true}).waitFor();
      await page.evaluate(()=>openTask());
      await page.getByText('Saved task transcript',{exact:true}).waitFor();
      await page.getByText('This conversation is read-only.',{exact:true}).waitFor();
      const requests=await page.evaluate(()=>window.requests);
      assert.ok(requests.every(r=>r.method==='GET'));
      assert.ok(requests.filter(r=>r.path.endsWith('deal-history')).every(r=>r.query.deal_id==='620'&&r.query.link_id==='only-link'));
      assert.ok(requests.some(r=>r.query.task_id==='621'&&r.query.history==='1'&&r.query.conversation_id==='only-linked-route'&&r.query.task_deal_history_key==='saved-association'));
      assert.equal(requests.filter(r=>r.path.endsWith('for-deal')).length,1,'task must never read the original deal by browser ID');
      assert.deepEqual(errors,[]);
      await page.close();
    }
    console.log('PASS task receives only saved history through its current deal at 390/1440 px');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
