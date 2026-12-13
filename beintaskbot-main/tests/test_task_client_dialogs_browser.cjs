const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const code=fs.readFileSync('docs/tenant-task-dialog-tab.js','utf8');
const ids={tenant:'00000000-0000-4000-8000-000000000001',channel:'00000000-0000-4000-8000-000000000077',
  first:'00000000-0000-4000-8000-000000000024',second:'00000000-0000-4000-8000-000000000025'};
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:820}});
      await page.route('**/*',r=>r.request().isNavigationRequest()
        ?r.fulfill({contentType:'text/html',body:'<main class="modal show"><section id="host"></section></main>'})
        :r.abort());
      await page.goto('https://synthetic-crm.fixture/app');
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      await page.addScriptTag({content:code});
      await page.evaluate(({channel,tenant,first,second})=>{
        const direct={provider:'connect',channel_id:channel,conversation_id:'exact',lead_id:'1001',
          channel_name:'WhatsApp',customer_name:'Direct task chat',offline_task_history:true};
        const dup={...direct,offline_task_history:false,customer_name:'Duplicate direct row',task_client_history_key:'client-1'};
        const one={...dup,conversation_id:'phone-1',lead_id:'1002',customer_name:'Customer A by number'};
        const two={...dup,conversation_id:'phone-2',lead_id:'1003',customer_name:'Customer B by number',task_client_history_key:'client-2'};
        const scope={expected_tenant_id:tenant,expected_user_id:'42'};
        let source,contact,tab;
        window.calls=[];
        window.tenantI18n={language:'en',t:()=>''};
        window.tenantProfileSnapshot={integrations:[],member:{tenant_id:tenant,telegram_id:'42'}};
        window.tenantOperator={mountConversation(host,route,options){
          if(contact===first)return null;
          if(options.supportCase||route.conversation_id!=='phone-2')throw Error('Invalid full WhatsApp route');
          return {open(){
            const audio=document.createElement('audio');audio.controls=true;
            const start=document.createElement('button');start.textContent='Start conversation';
            host.replaceChildren(audio,start);
            return true;
          },release(){host.replaceChildren();}};
        }};
        window.fetch=async(input,opt={})=>{
          const u=new URL(input,location.origin),args=Object.fromEntries(u.searchParams);
          calls.push({path:u.pathname,method:opt.method,args});
          const active=contact===first?one:two;
          if(args.linked_dialogues)return new Response(JSON.stringify({success:true,result:{dialogs:[]}}));
          if(args.task_source!==source||u.pathname!=='/api/platform/ai/dialogs/new')throw Error('Unexpected request');
          if(!args.history)return new Response(JSON.stringify({success:true,result:{dialogs:source==='kommo'
            ?[direct,dup,active]:[active],compose_phone:''}}));
          const selected=args.task_client_history_key?active:direct;
          if(args.conversation_id!==selected.conversation_id||args.task_client_history_key!==selected.task_client_history_key)throw Error('Wrong route');
          return new Response(JSON.stringify({success:true,result:{dialog:selected,messages:[
            {id:'stored',body:selected===active?'Saved message for '+active.customer_name:'Saved direct task message'}]}}));
        };
        window.openTask=(kind,id)=>{
          source=kind;contact=id;tab?.release();
          tab=tenantTaskDialogTab.mount(document.querySelector('#host'),{source,row:{
            id:kind==='kommo'?'701':'00000000-0000-4000-8000-000000000071',
            related_contact:{id},contact_card_id:id},scope,isCurrent:()=>true});
        };
        window.first=first;window.second=second;
        openTask('kommo',first);
      },ids);
      await page.getByText('Saved direct task message',{exact:true}).waitFor();
      assert.equal(await page.getByText('Duplicate direct row',{exact:true}).count(),0);
      await page.getByRole('button',{name:/Customer A by number/}).click();
      await page.getByText('Saved message for Customer A by number',{exact:true}).waitFor();
      await page.getByText('This conversation is read-only.',{exact:true}).waitFor();
      await page.evaluate(()=>openTask('kommo',second));
      await page.getByRole('button',{name:/Customer B by number/}).click();
      await page.getByRole('button',{name:'Start conversation',exact:true}).waitFor();
      assert.equal(await page.locator('audio[controls]').count(),1);
      assert.equal(await page.getByText('Saved message for Customer A by number',{exact:true}).count(),0);
      assert.equal(await page.getByRole('button',{name:/Open full|Start a new chat/}).count(),0);
      await page.evaluate(()=>openTask('native',second));
      await page.getByRole('button',{name:'Start conversation',exact:true}).waitFor();
      assert.equal(await page.locator('audio[controls]').count(),1);
      const calls=await page.evaluate(()=>window.calls);
      assert.ok(calls.every(r=>r.method==='GET'));
      assert.ok(calls.some(r=>r.args.task_source==='kommo'&&r.args.task_client_history_key==='client-1'));
      assert.ok(!calls.some(r=>r.args.task_source==='native'&&r.args.history));
      assert.deepEqual(errors,[]);
      await page.close();
    }
    console.log('PASS task customer display-only phone candidates, direct priority and customer switch at 390/1440 px');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
