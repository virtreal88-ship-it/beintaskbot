/* Both deal entry points use the current /app shell. External providers are fixtures. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium,devices} = require('../.support-test-deps/node_modules/playwright');
const {installFixture} = require('./task_read_save_flow_fixture.cjs');
const docs = path.resolve(__dirname, '../docs');
const assets = new Set(['tenant-operator-i18n.js', 'tenant-request-coordinator.js', 'tenant-view-demand.js',
  'tenant-task-flow.js', 'tenant-tasks.js', 'tenant-kommo-deal-card.js', 'tenant-deal-chat.js', 'tenant-chat-history.js', 'tenant-chat-ai.js',
  'tenant-dialog-company.js', 'tenant-dialogue-crm-panel.js', 'tenant-deal-dialogue.js', 'tenant-operator-dialogs.js', 'tenant-chat-send.js',
  'tenant-dialog-composer.js', 'tenant-customer-media-ui.js', 'tenant-search-inputs.js']);
const html = fs.readFileSync(path.join(docs, 'tenant-app.html'), 'utf8').replace(
  /<script\b[^>]*src="([^"]+)"[^>]*><\/script>/gi,
  (_, url) => {
    const file=path.basename(url.split('?')[0]);
    return assets.has(file) ? '<script>' +
      fs.readFileSync(path.join(docs, file), 'utf8').replace(/<\/script/gi, '<\\/script') + '</script>' : '';
  });

function installDealResponses({native, linking, limited, operatorCompany, longDetails, pilot, phoneInChat, autoLink, dialogPhone, dialogCompany}) {
  const f = window.taskFlowFixture, originalFetch = window.fetch;
  const channel = '10000000-0000-4000-8000-000000000301';
  const route = {provider:'connect', channel_id:channel,
    conversation_id:phoneInChat?'994555000103@s.whatsapp.net':'15550101010@s.whatsapp.net',
    lead_id:77, can_send:true, last_message_at:'2026-11-25T16:00:00Z'};
  const scopedAuto=autoLink==='scoped';
  const whatsapp = {...route,customer_kind:'contact',channel_name:scopedAuto?'Test · …5105':'Test · …101',customer_name:'Test buyer'};
  const sourceOptions=[
    {id:channel,name:'Test source',phone_suffix:'5105'},
    {id:'10000000-0000-4000-8000-000000000341',name:'Other source',phone_suffix:'5101'},
    {id:'10000000-0000-4000-8000-000000000342',name:'Other source',phone_suffix:'5102'}
  ];
  let selectedSource=sessionStorage.getItem('fixture-auto-whatsapp-source');
  const autoSettings=()=>({channel_id:selectedSource,sources:sourceOptions,
    revision:selectedSource?'b'.repeat(64):'a'.repeat(64),locked:dealProof.linked});
  const tiktokRoute = {provider:'kommo',lead_id:7,channel_id:'TikTok',conversation_id:'',channel_name:'TikTok'};
  const phoneMessage = {id:'synthetic-phone-first',direction:'outgoing',author_type:'operator',
    source:'connect',body:'First WhatsApp reply from the phone',message_type:'text',
    created_at:'2026-11-25T16:25:00Z'};
  const detail = {title:'Подключение кассового модуля', name:'Подключение кассового модуля', contact_name:'Айгюн Мамедова',
    contact_phone:'+994 50 123 45 67', phone:'+994 50 123 45 67', company_name:'Araz Retail',
    responsible_name:'Айдан Алиева', description:'Подключить кассовый модуль для новой точки в Баку и согласовать время настройки.',
    pipeline_name:'Подключение', stage_name:'В работе', price:320};
  const kommo = {...detail, responsible_id:99, responsible_name:'',kommo_lead_id:7, pipeline_id:1, status_id:2};
  if(phoneInChat)Object.assign(kommo,{contact_phone:'',phone:''});
  if(longDetails)Object.assign(kommo,{contact_name:'',contact_phone:'',phone:'',company_name:'',
    detail_fields:Array.from({length:26},(_,i)=>({label:'Custom field '+i,value:'Value '+i}))});
  const local = {...detail, id:f.deal, pipeline_id:'1', stage_id:'2', actions:{view:true,update:!limited,archive:!limited},
    updated_at:'2026-11-25T16:00:00Z', channel_id:linking==='none'?'':channel,
    conversation_id:linking==='none'?'':route.conversation_id};
  const stages = [{pipeline_id:'1',pipeline_name:'Подключение',stage_id:'2',stage_name:'В работе'},
    {pipeline_id:'1',pipeline_name:'Подключение',stage_id:'3',stage_name:'Согласование'}];
  const history = [
    ['incoming','Айгюн Мамедова','Добрый день! Хотим подключить кассу в новой точке. Что нужно подготовить?'],
    ['outgoing','Айдан Алиева','Добрый день. Пришлите, пожалуйста, модель кассы и фото маркировки.'],
    ['incoming','Айгюн Мамедова','Отправляю фото. Принтер уже на месте.','image'],
    ['outgoing','Айдан Алиева','Спасибо, модель подходит. Можем подключить модуль завтра после 10:00.'],
    ['incoming','Айгюн Мамедова','Завтра после 10:00 удобно. Спасибо!']
  ].map(([direction, author_name, body, message_type='text'],i)=>({external_id:'demo-'+i,
    channel:'WhatsApp', direction, author_name, body, message_type, happened_at:'2026-11-25T16:0'+i+':00Z'}));
  if(dialogPhone)route.phone=dialogPhone;
  const contact='10000000-0000-4000-8000-000000000302';
  const access = {view:true, create:!limited, update:!limited, delete:!limited};
  Object.assign(f.profile.capabilities.modules,{deals:true,dialogs:true});
  f.profile.capabilities.actions={deals:access,tasks:access,customers:{view:!limited}};
  f.profile.capabilities.pages={deals:true,dialogs:true,tasks:true,profile:true};
  f.profile.capabilities.deal_operator_company=operatorCompany;
  if(dialogCompany)f.profile.capabilities.dialog_company_binding=true;
  f.profile.integrations=[{provider:'kommo',status:'connected'}];
  f.kommo=[{source:'kommo',id:'8',kommo_lead_id:7,description:'Согласовать время установки'}];
  window.dealProof={route,requests:[],rejectMove:false,
    linked:pilot&&sessionStorage.getItem('fixture-deal-dialog-link')==='saved'};
  const json=(data,status=200)=>new Response(JSON.stringify({success:status===200,...data}),{status,headers:{'Content-Type':'application/json'}});
  let companyBinding=limited?'test-binding':null;
  const binding=()=>({company_id:companyBinding,company_name:companyBinding?'deal-company':null,
    can_manage:!limited,can_search_operator:!limited,can_unlink:!limited});
  window.fetch=async (input,options={})=>{
    const url=new URL(input,location.href),p=url.pathname,method=options.method||'GET';
    dealProof.requests.push({p,method,query:url.search,body:options.body?JSON.parse(options.body):null});
    if(dialogCompany&&p==='/api/platform/operator/dialog-company'&&method==='GET')return json({binding:binding()});
    if(p.startsWith('/api/platform/operator/deal-company')){
      const fields=method==='GET'?Object.fromEntries(url.searchParams):JSON.parse(options.body);
      if(fields.source==='native'&&fields.action==='create_search')
        return limited?json({},403):json({accounts:[{account:'deal-company'}]});
      if(fields.source!==(native?'native':'kommo')||fields.deal_id!==(native?f.deal:'7'))return json({},404);
      if(method==='GET')return json({binding:binding()});
      if('operator_search' in fields)return limited?json({},403):json({accounts:[{account:'deal-company'}]});
      if(fields.expected_company_id!==companyBinding)return json({},409);
      if(fields.operator_account==='deal-company'&&!limited){companyBinding='test-binding';return json({binding:binding()});}
      if(fields.company_id===null&&!limited){companyBinding=null;return json({binding:binding()});}
      if(fields.action==='company_profile')return json({company_profile:{state:'available',registration_phone:'+994 12 123 45 67',balance:25,partner_name:'Test partner'}});
      if(p.endsWith('/public-link'))return json({public_link:{state:'available',url:'https://1000.az/test01'}});
      const rows={company_tasks:[['TEST-22','Operator task','Open']],company_modules:[['Point of sale']],
        company_history:[['2026-11-25','25','credit','AZN']]};
      if(rows[fields.action])return json({company_section:{state:'available',rows:rows[fields.action]}});
      return json({},400);
    }
    if(p==='/api/platform/crm/deal-view-preferences')return json({source:native?'native':'kommo'});
    if(p==='/api/platform/crm/native/deals'&&method==='POST')
      return limited?json({},403):json({deal:Object.assign(local,JSON.parse(options.body),{id:f.deal})});
    if(p==='/api/platform/crm/native/deals'&&url.searchParams.has('contact_search'))
      return limited?json({},403):json({contacts:[{id:contact,display_name:'Контакт вне первой страницы'}]});
    if(p==='/api/platform/crm/native/deals')
      return json(url.searchParams.has('options')?{workflows:stages,contacts:[],members:[]}:{deals:dealProof.archived?[]:[local]});
    if(p==='/api/platform/crm/native/deals/'+f.deal){
      if(method==='POST'){if(dealProof.rejectMove)return json({error:'Смена этапа отклонена'},403);
        const change=JSON.parse(options.body);
        if(change.action==='archive'){
          if(limited||url.searchParams.get('expected_tenant_id')!==f.A||url.searchParams.get('expected_user_id')!=='11')return json({},403);
          dealProof.archived=true;
          return json({archived:true});
        }
        local.stage_id=change.stage_id||local.stage_id;
        local.updated_at='2026-11-25T16:10:00Z';}
      return json({deal:local});
    }
    if(p==='/api/platform/crm/deal')return url.searchParams.has('details')?
      json({details:limited?{}:{responsible_name:'Айдан Алиева'}}):json({deal:kommo});
    if(p==='/api/platform/crm/deal/notes')return json({notes:[{id:'note-1',text:'Клиент подтвердил время установки.',created_at:'2026-11-25T16:00:00Z'}],
      calls:[{type:'call_in',created_at:'2026-11-25T16:01:00Z'}],stages:[{stage_id:'2',pipeline_id:'1',created_at:'2026-11-25T15:00:00Z'}]});
    if(p==='/api/platform/crm/deal-board-preferences')return json({catalog:[]});
    if(p==='/api/platform/ai/dialogs/deal-link'&&pilot){
      const data=JSON.parse(options.body);
      if(data.auto_source===true&&scopedAuto){
        if(data.deal_id!=='7'||data.channel_id!==channel||data.expected_revision!==autoSettings().revision)
          return json({},409);
        selectedSource=channel;
        sessionStorage.setItem('fixture-auto-whatsapp-source',channel);
        return json({result:{channel_id:channel,revision:autoSettings().revision}});
      }
      if(data.auto_phone===true){
        if(method!=='POST'||data.deal_id!=='7')return json({},400);
        if(!autoLink||scopedAuto&&selectedSource!==channel)return json({result:{linked:false}});
        dealProof.linked=true;
        if(scopedAuto)sessionStorage.setItem('fixture-deal-dialog-link','saved');
        return json({result:{linked:true,link_id:'test-link'}});
      }
      if(method!=='POST'||data.deal_id!=='7'||data.context_id!=='first-message'||
        (phoneInChat?data.suggested||data.phone_message_id!=='number-message':!data.suggested))
        return json({},400);
      dealProof.linked=true;
      sessionStorage.setItem('fixture-deal-dialog-link','saved');
      return json({result:{linked:true,link_id:'test-link'}});
    }
    if(p==='/api/platform/ai/dialogs/deal-phone-candidates'&&phoneInChat){
      if(url.searchParams.get('message_id')!=='number-message'||url.searchParams.get('deal_id')!=='7')
        return json({error:'Unavailable'},404);
      return json({result:{candidates:dealProof.phoneReady?[{...whatsapp,context_id:'first-message'}]:[]}});
    }
    if(p==='/api/platform/ai/dialogs/deal-history'&&pilot){
      if(dealProof.denied||url.searchParams.get('link_id')!=='test-link'||url.searchParams.get('deal_id')!=='7')
        return json({error:'Unavailable'},404);
      return json({result:{dialog:{...whatsapp,deal_link_id:'test-link'},messages:[phoneMessage],next_before:null}});
    }
    if(p==='/api/platform/ai/dialogs/for-deal'){
      if(linking==='denied')return json({error:'Forbidden'},403);
      if(dealProof.dialogRead==='stalled'){
        return new Promise((_,reject)=>options.signal.addEventListener('abort',()=>{
          dealProof.dealReadAborts=(dealProof.dealReadAborts||0)+1;
          reject(new DOMException('Aborted','AbortError'));
        },{once:true}));
      }
      if(dealProof.dialogRead==='error')return json({error:'Unavailable'},503);
      if(pilot)return json({result:{dialogs:[tiktokRoute,...(dealProof.linked?[{...whatsapp,deal_link_id:'test-link'}]:[])],
        can_find_whatsapp:phoneInChat===true,...(scopedAuto?{auto_whatsapp:autoSettings()}: {})}});
      const selected={...route,provider:native?'connect':'kommo',lead_id:native?77:7,customer_name:'Тестовый клиент',channel_name:'Тестовый источник'};
      if(dealProof.dialogRead==='partial')return json({result:{dialogs:[{...selected,relation:'direct'}],source_errors:{CRM:'Unavailable'}}});
      if(dealProof.dialogRead==='related')return json({result:{dialogs:[{...selected,relation:'direct'},{...whatsapp,relation:'contact'}]}});
      return json({result:{dialogs:['linked','empty'].includes(linking)?[selected]:[]}});
    }
    if(p==='/api/platform/ai/dialogs/history'){
      if(pilot){
        if(url.searchParams.get('provider')==='kommo')return json({result:{dialog:{...tiktokRoute,
          customer_kind:'contact',customer_name:'Test buyer',can_send:false,available_actions:[]},
          messages:[{id:'test-tiktok',direction:'incoming',source:'kommo',message_type:'text',
            body:'TikTok test enquiry',channel:'tiktok_kommo',created_at:'2026-11-25T16:00:00Z'},
            ...(phoneInChat?[{id:'number-message',direction:'incoming',source:'kommo',message_type:'text',
              body:'055 500 01 03',channel:'tiktok_kommo',created_at:'2026-11-25T16:05:00Z'}]:[])],
          next_before:null}});
        const proposal=dealProof.linked?{linked:true}:{suggested:true,context_id:'first-message',
          deals:[{source:'kommo',id:'7',title:'Test TikTok sale'}]};
        return json({result:{dialog:{...whatsapp,channel_active:true,available_actions:[],deal_proposal:proposal},
          messages:[phoneMessage],next_before:null}});
      }
      const dialog={...route,provider:native?'connect':'kommo',lead_id:native?77:7,customer_name:'Тестовый клиент',channel_name:'Тестовый источник',
        customer_kind:'contact',channel_active:true,state:'human',can_send:!limited,available_actions:[]};
      return json({result:{dialog,messages:[{id:'quoted-incoming',direction:'incoming',
        body:'Запись операторского диалога',provider_message_id:'quote-provider-1',message_type:'text',
        created_at:'2026-11-25T16:12:00Z'}],next_before:null}});
    }
    if(p==='/api/platform/crm/chat/send'){
      if(dealProof.holdSend)await new Promise(resolve=>{dealProof.confirmSend=resolve;});
      return json({state:'accepted',provider_accepted:true,quote_protocol:true});
    }
    if(p==='/api/platform/ai/dialogs'){
      if(linking==='denied')return json({error:'Forbidden'},403);
      if(pilot)return json({result:{dialogs:[whatsapp]}});
      const available=linking==='wrong'?[{...route,channel_id:'other'}]:[native?route:{...route,provider:'kommo',lead_id:7}];
      return json({result:{dialogs:linking==='none'?[]:available}});
    }
    if(p==='/api/platform/crm/chat/history'||p==='/api/platform/crm/chat')
      return json({messages:linking==='linked'?history:[],next_cursor:null});
    return originalFetch(input,options);
  };
}

async function open(page, native) {
  await page.waitForFunction(()=>window.tenantProfileSnapshot?.member?.active===true);
  await page.evaluate(native=>{
    if(!dealProof.bindWrapped){
      const original=window.tenantChatSend.bind;
      window.tenantChatSend.bind=options=>{dealProof.sendBound=options.leadId;original(options);};
      dealProof.bindWrapped=true;
    }
    if(native){const trigger=document.createElement('button');trigger.dataset.nativeOpen='deal:'+taskFlowFixture.deal;
      document.body.append(trigger);trigger.click();trigger.remove();}
    else document.dispatchEvent(new CustomEvent('tenant-duplicate-open',{detail:{lead_id:7}}));
  },native);
  const modal=page.locator(native?'#nativeEntityCard':'#dealModal');
  await modal.getByRole('tab',{name:'Чат',exact:true}).waitFor();
  return modal;
}

async function checkCreateTaskFromDeal(browser,native){
  const page=await browser.newPage({viewport:{width:390,height:900}});
  page.setDefaultTimeout(8000);
  try{
    await page.addInitScript(installFixture,{empty:true,taskSource:native?'kommo':'native'});
    await page.addInitScript(installDealResponses,{native,linking:'none',limited:false});
    await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html}):route.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const deal=await open(page,native);
    await deal.getByRole('tab',{name:'Лента'}).click();
    const create=deal.locator('[data-related-create]');
    await create.click();
    const form=page.locator(native?'#nativeTaskModal':'#tenantTaskModal');
    await deal.waitFor({state:'hidden'});
    assert(await form.isVisible());
    assert.equal(await page.locator('#taskSourceModal').count(),0);
    const expectedDeal=native?await page.evaluate(()=>taskFlowFixture.deal):'7';
    assert.equal(await form.locator(native?'#nativeTaskDeal':'#taskLead').inputValue(),expectedDeal);
    await (native?form.getByRole('button',{name:'Отмена',exact:true}):form.locator('#taskCancel')).click();
    await deal.waitFor();
    assert.equal(await create.evaluate(button=>button===document.activeElement),true);
    assert.equal(await page.evaluate(()=>taskFlowFixture.calls.filter(call=>call.method==='POST'&&call.path.includes('/tasks')).length),0);
    if(native){
      await create.click();
      await form.locator('#nativeTaskText').fill('Задача из карточки сделки');
      await form.locator('#nativeTaskResponsible').selectOption('22');
      await form.locator(':is(#nativeTaskModal [data-crm-header-save],#nativeTaskSave):visible').click();
      await deal.getByText('Задача из карточки сделки').waitFor();
      const write=await page.evaluate(()=>taskFlowFixture.calls.find(call=>call.method==='POST'&&call.path.includes('/tasks')));
      assert.equal(write.path,'/api/platform/crm/native/tasks');
      assert.equal(write.body.deal_id,expectedDeal);
    }
  }finally{await page.close();}
}

async function checkCreateDealFromDialog(browser,{width,limited=false}){
  const phone=width>900?'+994 50 123 45 67':undefined;
  const page=await browser.newPage({...(width<900?devices['Pixel 7']:{}),viewport:{width,height:900}});
  page.setDefaultTimeout(7000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(installFixture,{});
  await page.addInitScript(installDealResponses,{native:true,linking:'linked',limited,dialogPhone:phone,
    operatorCompany:!limited,dialogCompany:!limited});
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
  await page.goto('https://fixture.test/app?view=dialogs&lang=ru');
  await page.waitForFunction(()=>window.tenantOperator?.member?.active===true);
  await page.evaluate(()=>window.tenantOperator.openDialog(dealProof.route));
  await page.getByText('Запись операторского диалога',{exact:true}).waitFor();
  const toggle=page.locator('#operatorCompanyPanelOpen'), panel=page.locator('#operatorCompanyPanel');
  const create=panel.getByRole('button',{name:'Создать сделку',exact:true});
  const createTask=panel.getByRole('button',{name:'Создать задачу',exact:true});
  const modal=page.locator('#nativeDealModal');
  assert.equal(await toggle.count(),1,'CRM remains available without edit permissions');
  if(await toggle.getAttribute('aria-expanded')!=='true')await toggle.click();
  assert.equal(await create.count(),0,'deal creation is absent on the company tab');
  assert.equal(await createTask.count(),0,'task creation is absent on the company tab');
  await panel.getByRole('tab',{name:'CRM',exact:true}).click();
  if(limited){
    assert.equal(await create.count(),0);
    assert.equal(await createTask.count(),0);
  }else{
    await create.waitFor();
    await createTask.waitFor();
    const crm=panel.locator('#operatorCompanyView-crm');
    assert.equal(await crm.locator('section > h3:text-is("Сделки") + div #operatorCreateDeal').count(),1);
    assert.equal(await crm.locator('section > h3:text-is("Задачи") + div #operatorCreateTask').count(),1);
    const refreshCompany=()=>page.evaluate(()=>window.tenantDialogueCompany.refreshPublicLink(true));
    const assertCrmSelected=async()=>{
      assert.equal(await panel.getByRole('tab',{name:'CRM',exact:true}).getAttribute('aria-selected'),'true');
      assert.equal(await crm.isVisible(),true);
    };
    await refreshCompany();
    await assertCrmSelected();
    const taskModal=page.locator('#nativeTaskModal');
    if(width>=900){
      await page.evaluate(()=>{taskFlowFixture.flags.find(item=>item.source==='native').create=false;});
      await createTask.click();
      await crm.getByText('Не удалось открыть форму. Проверьте доступ и повторите.',{exact:true}).waitFor();
      assert.equal(await taskModal.isVisible(),false);
      await page.evaluate(()=>{taskFlowFixture.flags.find(item=>item.source==='native').create=true;});
    }
    await createTask.click();
    await taskModal.waitFor();
    await taskModal.locator('#nativeTaskDealLink').waitFor({state:'visible'});
    assert.equal(await taskModal.locator('h2').textContent(),'Создать задачу');
    assert.equal(await taskModal.locator('#nativeTaskDealLink').getAttribute('title'),'Sales deal');
    assert(await page.evaluate(()=>dealProof.requests.some(r=>r.p==='/api/platform/crm/tasks'&&r.method==='GET'&&
      r.query.includes('source=native')&&r.query.includes('expected_user_id=11'))));
    await refreshCompany();
    await taskModal.locator('[data-crm-close]').first().click();
    await taskModal.waitFor({state:'hidden'});
    await assertCrmSelected();
    await page.evaluate(()=>{
      document.getElementById('nativeDealChannel').value=dealProof.route.channel_id;
      document.getElementById('nativeDealConversation').value='previous-conversation';
    });
    await create.click();
    await modal.waitFor();
    assert.equal(await modal.locator('h2').textContent(),'Создать сделку');
    assert.equal(await modal.locator('#nativeDealTitle').inputValue(),'Тестовый клиент');
    await refreshCompany();
    await page.keyboard.press('Escape');
    await modal.waitFor({state:'hidden'});
    await assertCrmSelected();
    assert.equal(await page.evaluate(()=>dealProof.requests.some(r=>r.method==='POST'&&
      ['/api/platform/crm/native/deals','/api/platform/crm/native/tasks'].includes(r.p))),false);
    await create.click();
    await modal.locator('#nativeDealStage option').first().waitFor({state:'attached'});
    const phoneField=modal.locator('#nativeDealPhone');
    assert.equal(await phoneField.isVisible(),Boolean(phone));
    if(phone)assert.equal(await phoneField.inputValue(),phone);
    const description=modal.locator('textarea#nativeDealDescription');
    assert.equal(await description.evaluate(node=>getComputedStyle(node).resize),'vertical');
    await description.fill('First line\nSecond line');
    const contactSearch=modal.getByRole('searchbox',{name:'Контакт'});
    await contactSearch.focus();
    await contactSearch.pressSequentially('Контакт');
    await modal.getByRole('button',{name:'Контакт вне первой страницы',exact:true}).click();
    const companySearch=modal.getByRole('searchbox',{name:'Компания Operator'});
    await companySearch.focus();
    await companySearch.pressSequentially('deal');
    await modal.getByRole('button',{name:'@deal-company',exact:true}).click();
    await modal.locator('button[type=submit]').click();
    await modal.waitFor({state:'hidden'});
    const saves=await page.evaluate(()=>dealProof.requests.filter(r=>
      r.p==='/api/platform/crm/native/deals'&&r.method==='POST'));
    assert.equal(saves.length,1);
    assert.equal(saves[0].body.title,'Тестовый клиент');
    assert.equal(saves[0].body.channel_id,null);
    assert.equal(saves[0].body.conversation_id,'');
    assert.equal(saves[0].body.dialog_phone,phone||'');
    assert.equal(saves[0].body.description,'First line\nSecond line');
    assert.deepEqual(saves[0].body.operator_company,{account:'deal-company',search:'deal'});
    assert.equal(saves[0].body.contact_id,'10000000-0000-4000-8000-000000000302');
  }
  assert.deepEqual(errors,[]);
  await page.close();
}

async function checkMultichannelPilot(browser,width) {
  const page=await browser.newPage({...(width<900?devices['Pixel 7']:{}),viewport:{width,height:900}}),errors=[];
  page.setDefaultTimeout(7000);
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(installFixture,{});
  await page.addInitScript(installDealResponses,{native:false,linking:'linked',pilot:true});
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
  await page.goto('https://fixture.test/app?view=dialogs&lang=ru');
  await page.waitForFunction(()=>window.tenantOperator?.member?.active===true);
  await page.evaluate(()=>window.tenantOperator.openDialog(dealProof.route));
  await page.getByText('First WhatsApp reply from the phone',{exact:true}).waitFor();
  await page.getByRole('button',{name:'Привязать к сделке · Test TikTok sale'}).click();
  await page.getByText('Переписка привязана к сделке',{exact:true}).waitFor();
  const actions=await page.evaluate(()=>dealProof.requests.filter(r=>r.method==='POST'&&r.p.includes('deal')));
  assert.deepEqual(actions.map(r=>r.p),['/api/platform/ai/dialogs/deal-link']);
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  await page.addStyleTag({content:fs.readFileSync(path.join(docs,'../ui/src/app-theme.css'),'utf8')});
  const modal=await open(page,false);
  await modal.getByRole('tab',{name:'Диалог',exact:true}).click();
  const workspace=modal.locator('.deal-linked-dialog');
  const sidebar=modal.getByRole('complementary',{name:'Диалоги'});
  const whatsapp=sidebar.getByRole('button',{name:/Test buyer.*WhatsApp · Test · …101/});
  const tiktok=sidebar.getByRole('button',{name:'TikTok',exact:true});
  const back=modal.getByRole('button',{name:'К выбору диалога',exact:true});
  await sidebar.getByRole('heading',{name:'Диалоги',exact:true}).waitFor();
  assert.equal(await sidebar.getByRole('button').count(),2);
  if(process.env.DEAL_CARD_SCREENSHOTS&&width<900){
    await workspace.screenshot({path:path.join(process.env.DEAL_CARD_SCREENSHOTS,'deal-dialogues-mobile-list.png')});
  }
  await whatsapp.click();
  await modal.getByText('First WhatsApp reply from the phone',{exact:true}).waitFor();
  await modal.locator('.deal-linked-chat-header').getByText('Test buyer',{exact:true}).waitFor();
  assert.equal(await modal.getByText('TikTok test enquiry',{exact:true}).count(),0);
  assert.equal(await modal.locator('.deal-linked-transcript article').count(),1);
  assert(await modal.getByRole('button',{name:'Открыть полную историю чата'}).isVisible());
  if(width>=900){
    assert.equal(await whatsapp.getAttribute('aria-pressed'),'true');
    assert.equal(await back.isVisible(),false);
    const listBounds=await sidebar.boundingBox(),chatBounds=await modal.locator('.deal-linked-dialog-main').boundingBox();
    assert(listBounds.x+listBounds.width<=chatBounds.x+1&&listBounds.width<chatBounds.width,'the chat has the larger pane to the right of the list');
  }else{
    assert.equal(await sidebar.isVisible(),false,'a phone shows the selected chat at full width');
    assert.equal(await workspace.evaluate(node=>node.scrollWidth<=node.clientWidth+1),true);
    if(process.env.DEAL_CARD_SCREENSHOTS){
      await workspace.screenshot({path:path.join(process.env.DEAL_CARD_SCREENSHOTS,'deal-dialogues-mobile-chat.png')});
    }
    await back.click();
    await sidebar.waitFor();
    assert.equal(await whatsapp.evaluate(button=>button===document.activeElement),true);
  }
  if(process.env.DEAL_CARD_SCREENSHOTS&&width>=900){
    await workspace.screenshot({path:path.join(process.env.DEAL_CARD_SCREENSHOTS,'deal-dialogues-desktop.png')});
  }
  await tiktok.click();
  await modal.getByText('TikTok test enquiry',{exact:true}).waitFor();
  assert.equal(await modal.getByText('First WhatsApp reply from the phone',{exact:true}).count(),0);
  if(width<900)await back.click();
  await page.evaluate(()=>{dealProof.denied=true;});
  await whatsapp.click();
  await modal.getByText('К сделке не привязан доступный диалог.',{exact:true}).filter({visible:true}).waitFor();
  assert.equal(await modal.getByText('First WhatsApp reply from the phone',{exact:true}).count(),0);
  assert.deepEqual(errors,[]);
  await page.close();
}

async function checkNumberInTikTokMessage(browser, {width=1300,autoLink=false}={}) {
  const scopedAuto=autoLink==='scoped';
  const page=await browser.newPage({viewport:{width,height:900}}),errors=[];
  page.setDefaultTimeout(7000);
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(installFixture,{});
  await page.addInitScript(installDealResponses,{native:false,linking:'linked',pilot:true,phoneInChat:true,autoLink});
  await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
  await page.goto('https://fixture.test/app?view=deals&lang=ru');
  const modal=await open(page,false);
  await modal.getByRole('tab',{name:'Диалог',exact:true}).click();
  if(autoLink){
    if(scopedAuto){
      const sources=modal.getByRole('combobox',{name:'Источник WhatsApp для автопривязки'});
      await sources.waitFor();
      assert.equal(await sources.locator('option').count(),4);
      await page.waitForFunction(()=>dealProof.requests.some(r=>r.body?.auto_phone===true));
      assert.equal(await page.evaluate(()=>dealProof.linked),false);
      await sources.selectOption({label:'Test source · …5105'});
    }
    const label=scopedAuto?/WhatsApp · Test · …5105/:/WhatsApp · Test · …101/;
    if(width<900){
      await modal.locator('.deal-dialogue-choice').filter({hasText:label}).waitFor({state:'attached'});
      await modal.getByRole('button',{name:'К выбору диалога',exact:true}).click();
    }
    const linked=modal.getByRole('complementary',{name:'Диалоги'}).getByRole('button',{
      name:label
    });
    await linked.waitFor();
    if(width>=900)assert(await modal.getByText('055 500 01 03',{exact:true}).isVisible());
    await linked.click();
  }else{
    const lookup=modal.getByRole('button',{name:'Найти WhatsApp',exact:true});
    await lookup.click();
    await modal.getByText('По этому номеру пока нет доступного WhatsApp-диалога.',{exact:true}).waitFor();
    await page.evaluate(()=>{dealProof.phoneReady=true;});
    await lookup.click();
    await modal.getByRole('button',{name:'Привязать WhatsApp · Test · …101',exact:true}).click();
  }
  await modal.getByText('First WhatsApp reply from the phone',{exact:true}).waitFor();
  assert.equal(await modal.getByText('055 500 01 03',{exact:true}).count(),0);
  const requests=await page.evaluate(()=>dealProof.requests.filter(r=>r.method==='POST'&&r.p.includes('deal')));
  if(scopedAuto){
    assert.deepEqual(requests.map(r=>[r.body.auto_phone||false,r.body.auto_source||false,r.body.deal_id]),
      [[true,false,'7'],[false,true,'7'],[true,false,'7']]);
    assert.equal(await modal.locator('.deal-linked-transcript article').count(),1);
    assert.equal(await page.evaluate(()=>dealProof.requests.some(r=>r.method==='POST'&&r.p.endsWith('/send'))),false);
    await page.reload();
    const reopened=await open(page,false);
    await reopened.getByRole('tab',{name:'Диалог',exact:true}).click();
    const sources=reopened.getByRole('combobox',{name:'Источник WhatsApp для автопривязки'});
    await sources.waitFor();
    assert.equal(await sources.locator('option:checked').textContent(),'Test source · …5105');
    assert(await sources.isDisabled());
    assert.equal(await page.evaluate(()=>dealProof.requests.filter(r=>r.body?.auto_phone).length),0);
  }else if(autoLink)assert.deepEqual(requests.map(r=>[r.body.auto_phone,r.body.deal_id]),[[true,'7']]);
  else assert.deepEqual(requests.filter(r=>!r.body.auto_phone).map(r=>r.body.phone_message_id),['number-message']);
  assert.deepEqual(errors,[]);
  await page.close();
}

async function checkDealDialogueRecovery(browser){
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  try{
    await page.addInitScript(installFixture,{});
    await page.addInitScript(installDealResponses,{native:false,linking:'linked'});
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const modal=await open(page,false);
    const dialogue=modal.getByRole('tab',{name:'Диалог',exact:true});
    const chat=modal.getByRole('tab',{name:'Чат',exact:true});
    const retry=modal.getByRole('button',{name:'Повторить',exact:true});
    const reads=()=>page.evaluate(()=>dealProof.requests.filter(r=>r.p.endsWith('/dialogs/for-deal')).length);
    assert.equal(await reads(),0,'related chats are lazy');

    await page.evaluate(()=>{dealProof.dialogRead='stalled';});
    await dialogue.click();
    await page.waitForFunction(()=>dealProof.requests.some(r=>r.p.endsWith('/dialogs/for-deal')));
    await chat.click();
    await page.waitForFunction(()=>dealProof.dealReadAborts===1);
    assert.equal(await retry.count(),0,'leaving the tab aborts the request');

    await dialogue.click();
    await retry.waitFor({timeout:12000});
    assert.equal(await reads(),2);
    assert.equal(await page.evaluate(()=>dealProof.dealReadAborts),2);
    await modal.getByText('Не удалось загрузить диалог.',{exact:true}).waitFor();

    await page.evaluate(()=>{dealProof.dialogRead='error';});
    await retry.click();
    await retry.waitFor();
    assert.equal(await reads(),3);

    await page.evaluate(()=>{dealProof.dialogRead='partial';});
    await retry.click();
    await modal.getByText('Часть связей CRM временно недоступна.',{exact:true}).waitFor();
    await modal.getByText('Запись операторского диалога',{exact:true}).waitFor();
    assert.equal(await reads(),4,'the direct chat is still readable');

    await chat.click();
    await page.evaluate(()=>{dealProof.dialogRead='related';});
    await dialogue.click();
    await modal.getByRole('button',{name:/Напрямую/}).waitFor();
    await modal.getByRole('button',{name:/По контакту/}).waitFor();
    assert.equal(await reads(),5,'reopening retries an incomplete result');
    assert.deepEqual(errors,[]);
  }finally{await page.close();}
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  const screenshots=process.env.DEAL_CARD_SCREENSHOTS;
  if(screenshots)fs.mkdirSync(screenshots,{recursive:true});
  try{
    const variants=[[false,360,'none',false,'dark',true],
        [false,1440,'empty'],[false,1440,'none'],[true,390,'none'],[true,390,'wrong'],[true,390,'denied',true],[false,390,'none',true]];
    for(const native of [false,true])for(const width of [1440,390])for(const theme of ['light','dark'])variants.push([native,width,'linked',false,theme]);
    for(const [native,width,linking,limited=false,theme='light',longDetails=false] of variants){
      const operatorCompany=theme==='dark'||limited;
      const page=await browser.newPage({...(width<900?devices['Pixel 7']:{}),viewport:{width,height:900},colorScheme:theme}),errors=[];
      page.setDefaultTimeout(7000);
      page.on('pageerror',error=>errors.push(error.message));
      await page.addInitScript(installFixture,{});
      await page.addInitScript(installDealResponses,{native,linking,limited,operatorCompany,longDetails});
      await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
      await page.goto('https://fixture.test/app?view=deals&lang=ru');
      await page.addStyleTag({content:fs.readFileSync(path.join(docs,'../ui/src/app-theme.css'),'utf8')});
      await page.evaluate(theme=>{document.body.dataset.appUi='kwid';document.documentElement.dataset.appTheme=theme;},theme);
      const counter=await page.evaluate(()=>{
        const styles=id=>getComputedStyle(document.getElementById(id));
        const deal=styles('dealCount'), task=styles('nativeTaskCount');
        return {sameType:deal.fontFamily===task.fontFamily&&deal.fontSize===task.fontSize&&deal.color===task.color,
          background:deal.backgroundColor,border:deal.borderTopWidth,padding:deal.paddingTop};
      });
      assert.deepEqual(counter,{sameType:true,background:'rgba(0, 0, 0, 0)',border:'0px',padding:'0px'});
      const modal=await open(page,native);
      assert(await modal.getByRole('heading',{name:'Подключение кассового модуля'}).isVisible());
      assert(!/Айгюн Мамедова|\+994/.test(await modal.locator('.modal-head').textContent()));
      assert.equal(await modal.getByRole('tab',{name:'Чат',exact:true}).getAttribute('aria-selected'),'true');
      if(width<900)await modal.locator('[data-deal-pane=data]').click();
      assert.equal(await modal.getByRole('button',{name:'Действия',exact:true}).isVisible(),native&&!limited);
      const info=modal.locator('.deal-info-panel');
      if(longDetails){
        assert.equal(await info.getByRole('heading',{name:'Контакт',exact:true}).count(),0);
        assert(await info.evaluate(panel=>panel.scrollHeight>panel.clientHeight));
      }else{
        assert(await info.getByText('Araz Retail',{exact:true}).isVisible());
        assert(await info.getByText('Айгюн Мамедова',{exact:true}).isVisible());
        assert(await info.getByText('+994 50 123 45 67',{exact:true}).isVisible());
      }
      if(!native)await info.getByText(limited?'Имя недоступно':'Айдан Алиева',{exact:true}).waitFor();
      if(limited)assert(await modal.locator('.deal-stage-trigger').isDisabled());
      if(operatorCompany){
        const trigger=info.locator('[data-deal-operator-company]');
        const inView=await trigger.evaluate(button=>{
          const bounds=button.getBoundingClientRect(),area=button.closest('.deal-info-panel').getBoundingClientRect();
          return {height:bounds.height, top:bounds.top,bottom:bounds.bottom,panelTop:area.top,panelBottom:area.bottom,display:getComputedStyle(button).display,minHeight:getComputedStyle(button).minHeight};
        });
        assert(inView.height>=40&&inView.top>=inView.panelTop&&inView.bottom<=inView.panelBottom+1,JSON.stringify({native,width,limited,longDetails,...inView}));
        await trigger.click();
        const panel=modal.getByRole('dialog',{name:'Компания Operator',exact:true});
        const search=panel.locator('#operatorDialogueCompanySearch');
        if(!limited){
          await search.focus();
          await panel.locator('#operatorDialogueCompanySearch:not([readonly]):not([disabled])').waitFor();
          await search.pressSequentially('deal');
          await panel.getByRole('button',{name:'@deal-company',exact:true}).click();
        }else{
          assert.equal(await search.getAttribute('readonly'),'');
        }
        await panel.getByText('+994 12 123 45 67',{exact:true}).waitFor();
        await panel.getByText('Test partner',{exact:true}).waitFor();
        await panel.getByRole('tab',{name:'Задачи'}).click();
        await panel.getByRole('link',{name:'https://1000.az/test01'}).waitFor();
        await panel.getByText('Operator task',{exact:true}).waitFor();
        await panel.getByRole('tab',{name:'Модули'}).click();
        await panel.getByText('Point of sale',{exact:true}).waitFor();
        await panel.getByRole('tab',{name:'Платежи'}).click();
        await panel.locator('table').waitFor();
        await panel.getByRole('button',{name:'Закрыть',exact:true}).click();
        await panel.waitFor({state:'detached'});
        assert.match(await trigger.textContent(),/deal-company/);
        await trigger.click();
        await panel.getByText('+994 12 123 45 67',{exact:true}).waitFor();
        if(!limited&&width<900){
          page.once('dialog',dialog=>dialog.accept());
          await panel.getByRole('button',{name:'Снять связь',exact:true}).click();
          await panel.getByRole('tab',{name:'Главная',exact:true}).focus();
          await page.waitForFunction(()=>dealProof.requests.some(r=>r.body?.company_id===null));
          await panel.locator('[data-company-profile]').waitFor({state:'hidden'});
          await trigger.filter({hasText:/^Компания Operator$/}).waitFor();
        }
        await panel.getByRole('button',{name:'Закрыть',exact:true}).click();
        await panel.waitFor({state:'detached'});
        assert.equal(await page.evaluate(()=>dealProof.requests.some(r=>r.p.includes('/operator/dialog-company'))),false);
      }else{
        assert.equal(await info.locator('[data-deal-operator-company]').count(),0);
        assert.equal(await page.evaluate(()=>dealProof.requests.some(r=>r.p.includes('/operator/deal-company'))),false);
      }
      if(width<900)await modal.locator('[data-deal-pane=chat]').click();
      assert.equal(await modal.locator('.modal-card').evaluate(n=>n.scrollWidth<=n.clientWidth+1),true);
      const savedCount=()=>page.evaluate(()=>dealProof.requests.filter(r=>r.p==='/api/platform/crm/chat/history').length);
      const dialogue=modal.getByRole('tab',{name:'Диалог',exact:true});
      assert.equal(await page.evaluate(()=>dealProof.requests.filter(r=>r.p.endsWith('/dialogs/for-deal')).length),0);
      if(linking==='linked'){
        await modal.getByText('Завтра после 10:00 удобно. Спасибо!',{exact:true}).waitFor();
        assert(await dialogue.isVisible());
        assert.equal(await modal.locator('#chatRows').count(),1);
        assert.equal(await savedCount(),1);
        assert(await page.evaluate(()=>dealProof.requests.some(r=>r.p==='/api/platform/crm/chat/history'&&r.query.includes('limit=40'))));
        assert.equal(await modal.locator('[data-chat-attachment]').count(),1);
        assert.equal(await page.evaluate(()=>dealProof.sendBound),native?77:7);
        assert.equal(await page.evaluate(()=>dealProof.requests.filter(r=>r.p.endsWith('/deal/notes')).length),0);
        if(theme==='light'){
          await modal.locator('#chatText').fill('Черновик сделки');
          await dialogue.click();
          await modal.getByText('Запись операторского диалога',{exact:true}).waitFor();
          const operatorInput=modal.locator('.deal-linked-dialog #chatText');
          await modal.locator('[data-message-id="quoted-incoming"]').click({button:'right'});
          await page.locator('[data-reply-context-action=reply]').click();
          await operatorInput.fill('Черновик диалога');
          await modal.locator('#operatorReplyQuote').waitFor();
          assert.equal(await page.locator('#chatText').count(),1);
          await modal.getByRole('tab',{name:'Лента'}).click();
          await dialogue.click();
          assert.equal(await operatorInput.inputValue(),'Черновик диалога');
          await modal.locator('#operatorReplyQuote').waitFor();
          await page.evaluate(()=>{dealProof.holdSend=true;});
          await modal.locator('.deal-linked-dialog #operatorComposerPrimary').click();
          await page.waitForFunction(()=>!!dealProof.confirmSend);
          await modal.getByRole('tab',{name:'Чат',exact:true}).click();
          assert.equal(await modal.locator('#chatText').inputValue(),'Черновик сделки');
          await page.evaluate(()=>dealProof.confirmSend());
          await dialogue.click();
          await page.waitForFunction(()=>document.querySelector('.deal-linked-dialog #chatText')?.value==='');
          const sends=await page.evaluate(()=>dealProof.requests.filter(r=>r.p==='/api/platform/crm/chat/send'));
          assert.equal(sends.length,1);
          assert.equal(sends[0].body.quote_message_id,'quoted-incoming');
          assert.equal(sends[0].body.quote_channel_id,'10000000-0000-4000-8000-000000000301');
          await modal.getByRole('tab',{name:'Чат',exact:true}).click();
          assert.equal(await page.locator('#chatText').count(),1);
          assert.equal(await page.evaluate(()=>dealProof.requests.filter(r=>r.p.endsWith('/dialogs/for-deal')).length),1);
        }
        if(screenshots)await page.screenshot({path:path.join(screenshots,`${native?'beintaskbot':'kommo'}-${width}-${theme}.png`)});
        if(width<900){
          await modal.locator('#chatText').focus();
          await page.evaluate(()=>{
            Object.defineProperty(visualViewport,'height',{configurable:true,value:540});
            visualViewport.dispatchEvent(new Event('resize'));
          });
          const box=await modal.locator('#chatText').boundingBox();
          assert(box.y+box.height<=541,'composer stays above the reduced visual viewport');
          await page.evaluate(()=>{delete visualViewport.height;visualViewport.dispatchEvent(new Event('resize'));});
        }
        if(native){
          if(width<900)await modal.locator('[data-deal-pane=data]').click();
          const stage=modal.locator('[data-deal-stage-selection]'),save=modal.locator('[data-crm-header-save]');
          await page.evaluate(()=>{dealProof.rejectMove=true;});
          await stage.selectOption(await stage.locator('option[data-stage="3"]').getAttribute('value'));
          await save.click();
          await modal.getByText('Смена этапа отклонена',{exact:true}).waitFor();
          assert.equal(JSON.parse(await stage.inputValue())[1],'3','failed save keeps the requested value');
          await page.evaluate(()=>{dealProof.rejectMove=false;});
          await save.click();
          await page.locator('#crmSaveSuccess:visible').waitFor();
          assert.equal(JSON.parse(await stage.inputValue())[1],'3');
          const title=modal.locator('#nativeEntityTitle input');
          assert.equal(await title.inputValue(),'Подключение кассового модуля');
          assert.equal(await modal.locator('form [data-deal-edit-field=title]').count(),0,'the single title input lives in the heading');
          assert.equal(await page.locator('#nativeDealModal.show').count(),0);
          await modal.locator('[data-crm-header-close]').click();
          await open(page,true);
          if(width<900)await modal.locator('[data-deal-pane=data]').click();
          assert.equal(JSON.parse(await stage.inputValue())[1],'3');
        }else{
          await modal.locator('#chatText').fill('Черновик');
          await modal.getByRole('tab',{name:'Лента'}).click();
          const task=modal.locator('[data-related-task]');
          await task.waitFor();
          assert.match(await task.textContent(),/Согласовать время установки/);
          await modal.getByText('Входящий звонок',{exact:false}).waitFor();
          const events=await modal.locator('.deal-feed-entry').evaluateAll(nodes=>nodes.map(n=>Number(n.dataset.dealWhen)));
          assert.deepEqual(events,events.slice().sort((a,b)=>b-a));
          await modal.locator('[data-deal-pane=chat]').click();
          assert.equal(await modal.locator('#chatText').inputValue(),'Черновик');
          assert(await modal.locator('.deal-chat-history').isVisible());
        }
      }else if(native){
        await modal.locator('[data-deal-pane=chat]').click();
        assert(await modal.getByText('К сделке не привязан доступный диалог.').isVisible());
        assert.equal(await modal.getByRole('button',{name:'Открыть диалог'}).count(),0);
        assert.equal(await modal.locator('#chatText').count(),0);
        assert.equal(await savedCount(),0);
      }else{
        await modal.getByText('Сообщений пока нет.',{exact:true}).waitFor();
        await dialogue.click();
        if(linking==='empty'){
          await modal.getByText('Запись операторского диалога',{exact:true}).waitFor();
        }else await modal.getByText('К сделке не привязан доступный диалог.',{exact:true}).filter({visible:true}).waitFor();
      }
      if(native&&linking==='none'&&!limited){
        await modal.locator('[data-deal-pane=data]').click();
        const remove=modal.getByRole('button',{name:'Удалить',exact:true});
        const menu=modal.getByRole('button',{name:'Действия',exact:true});
        await page.evaluate(()=>{window.confirm=()=>false;});
        await menu.click();await remove.click();
        assert.equal(await page.evaluate(()=>dealProof.requests.filter(r=>r.body?.action==='archive').length),0);
        await page.evaluate(()=>{window.confirm=()=>true;});
        await menu.click();await remove.click();
        await modal.waitFor({state:'hidden'});
        assert.equal(await page.evaluate(()=>dealProof.archived),true);
        assert.equal(await page.evaluate(()=>dealProof.requests.filter(r=>r.body?.action==='archive').length),1);
      }
      assert.deepEqual(errors,[]);
      await page.close();
    }
    for(const width of [1440,390])await checkMultichannelPilot(browser,width);
    await checkNumberInTikTokMessage(browser);
    for(const width of [1300,390]){
      await checkNumberInTikTokMessage(browser,{width,autoLink:true});
      await checkNumberInTikTokMessage(browser,{width,autoLink:'scoped'});
    }
    for(const width of [1440,390])await checkCreateDealFromDialog(browser,{width});
    await checkCreateDealFromDialog(browser,{width:1440,limited:true});
    await checkDealDialogueRecovery(browser);
    for(const native of [true,false])await checkCreateTaskFromDeal(browser,native);
    console.log('PASS deal card: Chromium native + Kommo, scoped WhatsApp linkage, responsive layout, stage/edit, lazy related data, authorised and missing routes');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
