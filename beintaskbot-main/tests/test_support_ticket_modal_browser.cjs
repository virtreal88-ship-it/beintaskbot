/* Real card, shared company panel and conversation against isolated fixtures. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.SUPPORT_CASES_PLAYWRIGHT||'../.support-test-deps/node_modules/playwright');
const {docs,assets,appHtml,installNotificationCaseFixture}=require('./notification_case_targets_fixture.cjs');
const staticAssets=new Set([...assets,'tenant-chat-attachments.js','tenant-dialog-company.js','tenant-dialogue-crm-panel.js','tenant-customer-voice-store.js','tenant-case-chat-media.js','tenant-contacts-directory.js','tenant-dialog-composer.js','tenant-dialog-new-chat.js']);
const executable=process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined);
const app=appHtml().replace('</body>','<script src="/assets/tenant-chat-attachments.js"></script><script src="/assets/tenant-dialogue-crm-panel.js"></script><script src="/assets/tenant-dialog-company.js"></script><script src="/assets/tenant-customer-voice-store.js"></script><script src="/assets/tenant-case-chat-media.js"></script><script src="/assets/tenant-contacts-directory.js"></script><script src="/assets/tenant-dialog-composer.js"></script><script src="/assets/tenant-dialog-new-chat.js"></script></body>');
const photo=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a1ZkAAAAASUVORK5CYII=','base64');
const audio=fs.readFileSync(path.join(__dirname,'fixtures/connect-voice-tone.ogg'));
const video=Buffer.from('GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAIlEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEyTbuMU6uEHFO7a1OsggIP7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjMuMS4xMDFXQYxMYXZmNjMuMS4xMDFEiYhAf0AAAAAAABZUrmvXrgEAAAAAAABO14EBc8WI5hv6Of/0PD6cgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QO5rKA4JCwgRi6gRiagQJVsIRVuYEBVe6BAOwBAAAAAAAAAgAAElTDZ/pzc59jwIBnyJlFo4dFTkNPREVSRIeMTGF2ZjYzLjEuMTAxc3PVY8CLY8WI5hv6Of/0PD5nyKBFo4dFTkNPREVSRIeTTGF2YzYzLjEuMTAxIGxpYnZweGfIoUWjiERVUkFUSU9ORIeTMDA6MDA6MDAuNTAwMDAwMDAwAB9DtnXZ54EAo72BAACA0AIAnQEqGAAYAABHCIWFiIWEiAICAnWqA/gCCCEIPQD+/00S//xYV/FhX8WFf/FhX/z8zu3F/OYAo5WBAPoAsQEABRCsABgAGFgv9AAIcAAcU7trkbuPs4EAt4r3gQHxggGx8IED','base64'); // 24 × 24 synthetic WebM, two solid-color frames.

function installCardFixture(){
  installNotificationCaseFixture({}); // Replaced by the fixture source before execution.
  const fixture=window.notificationCaseFixture,previous=window.fetch;
  const {caseA,caseB,channel,route,profile}=fixture;
  fixture.developerPosts=[];fixture.patches=[];fixture.media=[];fixture.companyReads=[];
  const contactId='10000000-0000-4000-8000-000000000777';
  fixture.crmReads=[];fixture.openedRecords=[];fixture.groupRosterReads=[];
  const groupRoute={...route,conversation_id:'120363411822115400@g.us',customer_kind:'group',customer_name:'Synthetic customer group'};
  fixture.groupRoute=groupRoute;
  const groupTicket=fixture.tickets.find(ticket=>ticket.id===caseA);
  Object.assign(groupTicket,{conversation_id:groupRoute.conversation_id,contact_name:groupRoute.customer_name});
  // Only the parallel deal chat API is stubbed. The host deal modal and deal lookup are real.
  window.tenantDealChat={read:()=>Promise.resolve(null)};
  const restored=JSON.parse(sessionStorage.getItem('card-fixture-developer')||'null');
  fixture.deliveries=restored?.deliveries||{[caseA]:[],[caseB]:[]};fixture.chats={};
  fixture.sessions=restored?.sessions||{[caseA]:[],[caseB]:[]};fixture.developerReads=[];fixture.workspaceReads=[];fixture.files=[];fixture.linkPosts=[];fixture.readOnly=false;
  fixture.formatPosts=[];
  profile.capabilities.dialog_company_binding=true;
  profile.capabilities.dialog_company_set=true;
  profile.capabilities.support_case_ai=true;
  const source='/api/platform/ai/support-tickets/';
  const developer={customer_name:'Synthetic developer',channel_name:'Testing',channel_id:channel,conversation_id:'120363411822115409@g.us'};
  const otherSource={...developer,channel_id:'10000000-0000-4000-8000-000000000299',channel_name:'Testing two'};
  fixture.otherSource=otherSource.channel_id;
  fixture.activeCompany='internal-company';fixture.companyVersion='company';
  fixture.companyWrites=[];
  profile.developer_directory={revision:'directory',recipients:[{recipient_key:developer.conversation_id,customer_name:developer.customer_name}]};
  const developerState=id=>({available:true,revision:JSON.stringify([fixture.chats[id]?.id,fixture.deliveries[id].length]),
    directory_revision:'directory',company_revision:fixture.companyVersion,can_start:!fixture.readOnly,
    active_chat:fixture.chats[id]||null,sessions:fixture.sessions[id],deliveries:fixture.deliveries[id]});
  for(const ticket of fixture.tickets){
    Object.assign(ticket,{creator_name:'Original author',original_description:'Original description',priority:'normal',employee_request:'Check the source connection',
      assigned_developer_channel_id:channel,assigned_developer_conversation_id:developer.conversation_id});
  }
  const legacy=fixture.tickets.find(ticket=>ticket.id===caseB);
  Object.assign(legacy,{description:'',original_description:'',priority:'low',response_due_at:'2026-11-05T10:00:00Z',customer_verified_phone:'+994500000042'});
  const message=(id,type,body)=>({id,external_id:'connect:'+id,direction:'incoming',source:'connect',message_type:type,author_name:'Customer',
    author_type:'customer',body,happened_at:'2026-11-02T12:00:00Z',media_version:'a'.repeat(64)});
  const reply=(result,status=200)=>new Response(JSON.stringify(status>=400?{success:false,error:result}:{success:true,result}),
    {status,headers:{'Content-Type':'application/json'}});
  const native=fixture.nativeFetch;
  window.fetch=async(input,options={})=>{
    const url=new URL(String(input),location),method=options.method||'GET';
    if(url.pathname==='/api/platform/crm/native/deals/native-id'||url.pathname==='/api/platform/crm/deal'){
      fixture.openedRecords.push(url.pathname+url.search);
      return reply('Internal denial',403);
    }
    if(url.pathname==='/api/platform/crm/chat/attachment'){
      fixture.media.push(Object.fromEntries(url.searchParams));
      return native(input,options);
    }
    if(url.pathname.endsWith('/media-capability')||url.pathname.endsWith('/voice-capability'))
      return new Response(JSON.stringify({success:true,enabled:url.pathname.endsWith('/media-capability')}),
        {headers:{'Content-Type':'application/json'}});
    if(url.pathname.endsWith('/send-media')){
      const data=options.body;
      const command=JSON.parse(data.get('command'));
      const active=Object.values(fixture.chats).find(chat=>chat.consultation_id===command.consultation_id);
      assert(active&&Number(active.lead_id)===command.lead_id);
      const id=Object.keys(fixture.chats).find(value=>fixture.chats[value]===active);
      fixture.files.push({id,lead_id:command.lead_id,name:data.get('file').name});
      fixture.deliveries[id].push({message_id:crypto.randomUUID(),state:'sent',direction:'outgoing',body:data.get('file').name,
        chat_id:active.id,created_at:new Date().toISOString(),media_type:'file',external_id:'connect:document'});
      return new Response(JSON.stringify({success:true,provider_accepted:true,state:'accepted',delivery_state:'sent',message_id:'document'}),{headers:{'Content-Type':'application/json'}});
    }
    if(url.pathname.endsWith('/dialogs/crm-relations')){
      const scope=Object.fromEntries(url.searchParams);fixture.crmReads.push(scope);
      if(fixture.readOnly)return reply('CRM records are restricted',403);
      return reply({contacts:[{id:contactId,display_name:'Permitted CRM contact',selected:true}],
        tasks:[{id:'synthetic-task',title:'Native CRM task'}],
        deals:[{id:'native-id',title:'Native fixture deal',source:'Beintaskbot'},{id:'42',title:'Kommo fixture deal',source:'Kommo'}],
        source_errors:{Kommo:'Temporary source failure'},contact_binding:{contact_id:contactId}});
    }
    if(url.pathname==='/api/platform/crm/native/contacts/'+contactId)
      return new Response(JSON.stringify({success:true,data:{id:contactId,display_name:'Permitted CRM contact',
        phone:'+994500000000',actions:{update:false}}}),{headers:{'Content-Type':'application/json'}});
    if(url.pathname==='/api/platform/crm/native/contacts'&&url.searchParams.has('listing'))
      return new Response(JSON.stringify({success:true,actions:{view:true,update:true}}),{headers:{'Content-Type':'application/json'}});
    if(url.pathname.startsWith('/api/platform/operator/dialog-company')){
      const body=options.body?JSON.parse(options.body):{};
      fixture.companyReads.push({path:url.pathname,query:Object.fromEntries(url.searchParams),body});
      // This fixture has no support-wide Operator grant for the case-only path.
      if(url.searchParams.has('case_id')||body.case_id)return reply('Нет доступа к связанному диалогу.',403);
      const general=url.pathname==='/api/platform/operator/dialog-company';
      const profile=body.action==='company_profile',section=body.action==='company_tasks';
      const extra=profile?{company_profile:{state:'available',actions:[],registration_phone:'+994000000000',balance:25}}:section?{company_section:{state:'available',rows:[]}}:{};
      if(fixture.companyDenied)return reply('Нет доступа к связанному диалогу.',403);
      if(body.action==='select_company'){
        if(fixture.readOnly)return reply('Нет прав на изменение.',403);
        fixture.activeCompany=body.company_id;fixture.companyVersion+='!';fixture.companyWrites.push(body);
      }
      const companies=fixture.noCompany?[]:[{id:'internal-company',name:'Bound company',revision:'r1'},
        ...(fixture.multipleCompanies?[{id:'second-company',name:'Second company',revision:'r2'}]:[])];
      return new Response(JSON.stringify(general?{success:true,...extra,company_set:{companies,
        active_company_id:fixture.noCompany?null:fixture.activeCompany,can_manage:!fixture.readOnly,can_search_operator:!fixture.readOnly}}:
        {success:true,public_link:{state:'rejected'}}),{headers:{'Content-Type':'application/json'}});
    }
    if(url.pathname.endsWith('/dialogs/read')&&fixture.crossOwnerDialog)fixture.crossOwnerReadPosts=(fixture.crossOwnerReadPosts||0)+1;
    if(url.pathname.endsWith('/dialogs/history')){
      fixture.fullHistory=Object.fromEntries(url.searchParams);
      if(fixture.dialogueDenied)return reply('Dialogue access denied',403);
      const dialog=url.searchParams.get('conversation_id')===groupRoute.conversation_id?groupRoute:{...route,phone:'+994500000042',...(fixture.caseSourceList?.find(row=>row.channel_id===url.searchParams.get('channel_id'))||{})};
      if(fixture.crossOwnerDialog){
        if(!url.searchParams.has('search_overview'))return reply('Accepted by another employee',404);
        if(url.searchParams.get('search_overview')!=='1'||url.searchParams.get('search')!==dialog.conversation_id
            ||url.searchParams.get('channel_id')!==dialog.channel_id
            ||url.searchParams.get('expected_user_id')!==String(profile.member.telegram_id)
            ||url.searchParams.has('owner_overview'))return reply('Exact search access required',404);
        return reply({dialog:{...dialog,search_overview_read_only:true,can_send:false,controls_allowed:false,
          lifecycle_enabled:true,lifecycle:{state:'accepted',revision:1,operator_id:33,current_operator_name:'Other operator'}},
          messages:[message('colleague-case-message','text','Linked colleague read-only message')],next_before:null});
      }
      const history=[message('outside-case','text','Older outside-case message')];
      if(fixture.newDialogueMessage)history.push(message('new-case-dialogue','text','Latest dialogue message'));
      return reply({dialog:{...dialog,can_send:!fixture.readOnly,controls_allowed:!fixture.readOnly},
        messages:history,next_before:null});
    }
    if(url.pathname.endsWith('/dialogs/group-participants')){
      fixture.groupRosterReads.push({method,scope:Object.fromEntries(url.searchParams)});
      return reply({status:'available',phones:['+994500000041'],observed_at:'2026-11-02T10:00:00Z',total:1});
    }
    if(url.pathname.endsWith('/dialogs/new')){
      if(method==='GET')return reply({sources:[{channel_id:fixture.otherSource,name:'Personal source',owned_by_me:true},{channel_id:channel,name:'Shared source',owned_by_me:false}]});
      const outgoing=JSON.parse(options.body);fixture.newCaseChatPosts=(fixture.newCaseChatPosts||0)+1;
      if(outgoing.channel_id!==fixture.otherSource||outgoing.phone!=='+994500000042'||!outgoing.text)return reply('Wrong route',400);
      const newRoute={...route,channel_id:fixture.otherSource,channel_name:'Personal source'};
      fixture.caseSourceList.push(newRoute);return reply({route:newRoute,state:'accepted'});
    }
    if(url.pathname.startsWith(source)&&url.searchParams.get('linked_dialogues')==='1'&&fixture.caseSourceList){
      return reply({dialogs:fixture.caseSourceList,verified_phone:'+994500000042'});
    }
    if(url.pathname.startsWith(source)){
      const [id,part]=url.pathname.slice(source.length).split('/'),ticket=fixture.tickets.find(item=>item.id===id);
      if(!ticket)return reply('Not found',404);
      if(part==='description'&&method==='POST'){
        fixture.formatPosts.push({id,body:JSON.parse(options.body)});
        if(fixture.failFormatting)return reply('AI unavailable',503);
        if(JSON.parse(options.body).chat_id)return reply({text:'Polished developer draft'});
        return reply({description:'Formatted problem',next_steps:'Check cable'});
      }
      if(part==='developer-link'){
        if(method==='POST'){
          fixture.linkPosts.push({id,body:JSON.parse(options.body)});
          ticket.link={path:'/public/case/'+'b'.repeat(43),expires_at:new Date(Date.now()+3600000).toISOString()};
        }
        return reply({link:ticket.link||(id===caseA?{path:'/public/case/'+'a'.repeat(43),expires_at:new Date(Date.now()+3600000).toISOString()}:null)});
      }
      if(part==='developer'){
        if(method==='POST'){
          const body=JSON.parse(options.body),active=fixture.chats[id];
          if(body.action==='end'){
            if(body.chat_id===active?.id){active.closed_at=new Date().toISOString();active.closer_name='Synthetic owner';delete fixture.chats[id];}
            return reply({active_chat:fixture.chats[id]||null});
          }
          if(body.chat_id!==active?.id)return reply('support_developer_chat_closed',409);
          fixture.developerPosts.push({id,body});
          const selected=[developer,otherSource].find(item=>item.channel_id===body.channel_id&&item.conversation_id===body.conversation_id);
          if(!selected)return reply('Invalid source',403);
          if(!active){
            fixture.chats[id]={...selected,id:body.request_id,lead_id:99,can_send:true,consultation_id:crypto.randomUUID(),opened_at:new Date().toISOString(),opener_name:'Synthetic owner',recipient_name:selected.customer_name};
            fixture.sessions[id].unshift(fixture.chats[id]);
          }
          const chat=fixture.chats[id];
          fixture.deliveries[id].push({message_id:crypto.randomUUID(),state:'sent',direction:'outgoing',body:body.text,
            chat_id:chat.id,chat_opened_at:chat.opened_at,author_name:'Synthetic owner',created_at:new Date().toISOString(),delivery_state:'delivered',
            provider_message_id:body.request_id,
            quoted_provider_message_id:fixture.deliveries[id].find(row=>row.message_id===body.quote_id)?.provider_message_id});
          if(body.text==='First exact message')
            fixture.deliveries[id].push({message_id:crypto.randomUUID(),direction:'incoming',body:'Developer replied without quoting',
              chat_id:chat.id,author_name:'Synthetic developer',created_at:new Date().toISOString()});
          return reply({state:'sent',request_id:body.request_id});
        }
        if(url.searchParams.get('watch')==='1'){
          const state=developerState(id);
          return reply({revision:state.revision,directory_revision:state.directory_revision,
            company_revision:state.company_revision,active_id:state.active_chat?.id});
        }
        if(url.searchParams.get('workspace')==='1'){
          fixture.workspaceReads.push(id);
          return reply(developerState(id));
        }
        fixture.developerReads.push(id);
        if(url.searchParams.has('recipient_key'))return reply({destinations:fixture.readOnly?[]:id===caseA?[developer,otherSource]:[developer]});
        return reply(developerState(id));
      }
      if(method==='PATCH'){
        const {expected_tenant_id,expected_user_id,...fields}=JSON.parse(options.body);
        fixture.patches.push(fields);
        if(fields.status==='resolved'&&fixture.chats[id])return reply('support_developer_chat_open',409);
        assert(Boolean(expected_tenant_id)&&Boolean(expected_user_id));
        Object.assign(ticket,fields);
      }
      if(method!=='GET'&&method!=='PATCH')throw Error('Unexpected ticket mutation '+method);
      const before=url.searchParams.has('before');
      const messages=before?[{...message('document','document',''),media_filename:'sample.pdf',happened_at:'2026-11-02T10:00:00Z'},message('earlier','text','Earlier within-case message')]:[
        ...Array.from({length:11},(_,index)=>({...message('case-text-'+index,'text','Within-case context '+index),
          happened_at:new Date(Date.UTC(2026,10,2,11,0,index)).toISOString()})),
        message('within','text','Within-case message'),message('photo','image','Photo'),message('voice','audio',''),message('video','video',''),
      ];
      return reply({ticket,messages,company_revision:fixture.companyVersion,next_before:before?null:'before',capabilities:
        {delete:profile.member.role==='owner',update:!fixture.readOnly}});
    }
    if(url.pathname==='/api/platform/ai/support-tickets')return reply({tickets:fixture.tickets,
      members:[{telegram_id:11,display_name:'Original owner'},{telegram_id:33,display_name:'Another employee'}],channels:[],next_offset:null});
    return previous(input,options);
  };
  function assert(value){if(!value)throw Error('Missing mutation identity');}
}

(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:executable});
 try{
  for(const width of [1280,390]){
   const context=await browser.newContext({viewport:{width,height:844}}),page=await context.newPage();
   const problems=[],avatarReads=[];
   let failNextVideo=width<900;
   page.setDefaultTimeout(12000);
   page.on('pageerror',error=>problems.push(error.message));
   await page.addInitScript({content:'window.caseNativeFetch=window.fetch.bind(window);('+installCardFixture.toString()
     .replace('installNotificationCaseFixture({});','('+installNotificationCaseFixture.toString()+')({});')
     .replace('const native=fixture.nativeFetch;','const native=window.caseNativeFetch;')+')();'});
   await page.route('**/*',route=>{
     const url=new URL(route.request().url());
     if(url.pathname==='/app')return route.fulfill({contentType:'text/html',body:app});
     const name=path.basename(url.pathname);
     if(url.pathname.startsWith('/assets/')&&staticAssets.has(name))
       return route.fulfill({contentType:'text/javascript',body:fs.readFileSync(path.join(docs,name),'utf8')});
     if(url.pathname==='/api/platform/ai/dialogs/avatar'){
       avatarReads.push(Object.fromEntries(url.searchParams));
       return route.fulfill({contentType:'image/png',body:photo});
     }
     if(url.pathname==='/api/platform/crm/chat/attachment'){
       const id=url.searchParams.get('message_id');
       if(url.searchParams.get('cache_only')==='1')return route.fulfill({status:204});
       if(id==='connect:video'&&url.searchParams.get('auto_preview')==='1'&&failNextVideo){
         failNextVideo=false;
         return route.fulfill({status:503,json:{error:'Temporary video failure'}});
       }
       const attachments={voice:['audio/ogg',audio],video:['video/webm',video],document:['application/pdf',Buffer.from('%PDF-1.4\n%%EOF\n')]};
       const [contentType,body]=attachments[id.split(':').at(-1)]||['image/png',photo];
       return route.fulfill({contentType,body,...(id==='connect:document'?{headers:{'Content-Disposition':'attachment; filename=sample.pdf'}}:{})});
     }
     return route.abort();
   });
   await page.goto('https://example.test/app?view=support&lang=ru');
   const rows=page.locator('[data-support-id]');
   assert.equal(await rows.first().locator('..').locator('.support-customer-phone').count(),0);
   await rows.nth(1).locator('..').getByText('+994500000042',{exact:true}).waitFor();
   await rows.first().click();
   await page.locator('#supportTicketTitle').waitFor();
   assert.equal(await page.locator('#supportTab-history').getAttribute('aria-selected'),'true');
   const formatAction=page.locator('#supportFormatDescription');
   await formatAction.waitFor({state:'visible'});
   const liveTab=page.getByRole('tab',{name:'Диалог',exact:true});
   await liveTab.waitFor();
   assert.equal(await page.locator('#supportOpenDialogue,#supportCustomerOverlay').count(),0);
   const statusField=page.locator('#supportCaseData #supportCaseStatus');
   const resolve=page.locator('#supportCaseData #supportCaseActions #supportResolve');
   const headerMenu=page.locator('#supportHeaderMenu > summary');
   assert.deepEqual(await page.locator('.support-header-actions > *').evaluateAll(nodes=>nodes.map(node=>node.id)),
     ['supportHeaderMenu','supportSave','supportClose']);
   const actions=await page.locator('#supportHeaderMenu > summary, #supportSave, #supportClose').evaluateAll(nodes=>
     nodes.map(node=>{const {top,left,right,height}=node.getBoundingClientRect();return {top,left,right,height};}));
   assert.deepEqual(actions.map(action=>action.height),[44,44,44],'header actions share a 44px height at '+width+'px');
   assert(actions.every(action=>action.top===actions[0].top),'header actions align on one row');
   assert.equal(actions[1].left-actions[0].right,actions[2].left-actions[1].right,'header action gaps are equal');
   await page.locator('#supportSave').focus();
   await page.keyboard.press('Tab');
   assert.equal(await page.locator('#supportClose').evaluate(button=>{
     const {outlineWidth,outlineOffset}=getComputedStyle(button);
     return button.matches(':focus-visible')&&parseFloat(outlineWidth)>0&&parseFloat(outlineOffset)+parseFloat(outlineWidth)<=0;
   }),true,'keyboard focus stays visible inside the button');
   assert.equal(await page.locator('.support-card-header').evaluate(header=>{
     const card=header.closest('#supportDetailContent').getBoundingClientRect();
     const bounds=header.getBoundingClientRect();
     return bounds.top>=card.top&&[...header.querySelectorAll('h2,#supportClose,#supportSave,.support-header-menu summary')]
       .every(element=>element.getBoundingClientRect().top>=card.top+8);
   }),true);
   if(width<900)await page.locator('#supportTab-details').click();
   await statusField.waitFor();
   await resolve.waitFor();
   assert.equal(await page.locator('#supportEditStatus').count(),0);
   assert.equal(await page.locator('#supportCaseData').getByRole('heading',{name:'Контакт',exact:true}).count(),0);
   const historyHeader=page.locator('#supportCaseClient');
   await historyHeader.getByRole('heading',{name:'Synthetic customer group',exact:true}).waitFor();
   await historyHeader.locator('.operator-header-avatar img[src]').waitFor();
   assert.equal(await historyHeader.getByText('Synthetic WhatsApp',{exact:true}).count(),0);
   assert.equal(await page.locator('#supportCaseData').getByText('Synthetic WhatsApp',{exact:true}).count(),1);
   assert.equal(await historyHeader.locator('[data-header-phone]').count(),0);
   assert.equal(await page.evaluate(()=>!!notificationCaseFixture.fullHistory),false,'opening the case does not load the full dialogue');
   assert.equal(avatarReads[0].conversation_id,await page.evaluate(()=>notificationCaseFixture.groupRoute.conversation_id));
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerReads.length),0);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.workspaceReads.length),0);
   assert.equal(await page.locator('#supportDeveloperComposer').count(),0);
   await page.locator('#supportTab-history').click();
   await page.locator('#supportHistory').getByText('Within-case message').waitFor();
   assert.equal(await formatAction.isVisible(),true);
   assert.equal(await page.locator('#supportHistory + #supportCaseActivity #supportOriginalDescription').textContent(),'Original description');
   await page.locator('#supportCaseActivity').getByRole('heading',{name:'Описание обращения',exact:true}).waitFor();
   assert.equal(await page.locator('#supportEmployeeRequest h4').textContent(),'Что требуется сотруднику');
   assert.equal(await page.locator('#supportEmployeeRequest p').textContent(),'Check the source connection');
   const descriptionLayout=await page.locator('#supportCaseActivity').evaluate(card=>{
     const heading=card.querySelector('.support-description-heading');
     const edit=card.querySelector('#supportEditDescription'),scroller=card.closest('#supportHistoryScroll');
     const pencil={offset:heading.getBoundingClientRect().right-edit.getBoundingClientRect().right,
       border:getComputedStyle(edit).borderTopWidth,height:edit.getBoundingClientRect().height};
     const history=scroller.querySelector('#supportHistory'),display=history.style.display;
     try{
       history.style.display='none';
       return {...pencil,bottomGap:scroller.getBoundingClientRect().bottom-card.getBoundingClientRect().bottom};
     }finally{history.style.display=display;}
   });
   assert.deepEqual(descriptionLayout,{offset:0,border:'0px',height:44,bottomGap:10},
     'the description has a borderless pencil on the right and no stretch below short content');
   if(width<900){
     const videoCard=page.locator('#supportHistory [data-chat-attachment="connect:video"]');
     await videoCard.scrollIntoViewIfNeeded();
     await videoCard.getByRole('status').getByText('Temporary video failure',{exact:true}).waitFor();
     await videoCard.locator('[data-media-open]').click();
     await videoCard.locator('video[src^="blob:"]').waitFor();
   }
   assert.equal(await page.locator('#supportPanel-history textarea:not(.support-case-text), #supportOpenChat, #supportCreateTask').count(),0);
   assert.equal(await page.locator('#supportDescription').getAttribute('readonly'),'');
   assert.equal(await page.locator('#supportPanel-history [data-reply-message]').count(),0);
   assert.equal(await page.locator('#supportClose').textContent(),'Закрыть');
   if(width>900){
     const tracks=await page.locator('.support-card-columns').evaluate(node=>getComputedStyle(node).gridTemplateColumns.split(' ').map(parseFloat));
     const total=tracks.reduce((x,y)=>x+y,0);
     assert.deepEqual(tracks.map(x=>Math.round(x/total*100)),[30,50,20]);
     const divider=page.getByRole('separator');
     const bounds=await divider.boundingBox();
     await page.mouse.move(bounds.x+bounds.width/2,bounds.y+40);await page.mouse.down();
     await page.mouse.move(bounds.x-80,bounds.y+40,{steps:5});await page.mouse.up();
     assert(Number(await divider.getAttribute('aria-valuenow'))>20);
     await divider.focus();await page.keyboard.press('Home');assert.equal(await divider.getAttribute('aria-valuenow'),'20');
   }else{
     assert.equal(await page.locator('#supportDetailContent').evaluate(n=>n.scrollWidth<=n.clientWidth+1),true);
     assert.equal(await page.evaluate(()=>notificationCaseFixture.companyReads.length),0);
     await page.locator('#supportTab-company').click();
   }
   await page.locator('#supportCompanyHost').getByText('Bound company',{exact:true}).first().waitFor({state:'attached'});
   const company=page.locator('#supportCompanyHost');
   await company.getByText('+994000000000',{exact:true}).waitFor();
   const customerLink=company.locator('#operatorCompanyView-tasks [data-company-public-link]');
   assert.equal(await customerLink.isVisible(),false);
   await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-auth-pending')));
   assert.equal(await company.locator('[data-operator-dialog-company]').count(),0);
   await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-profile',{detail:notificationCaseFixture.profile})));
   await company.getByText('+994000000000',{exact:true}).waitFor({timeout:4000});
   const binding=company.getByRole('searchbox');
   assert(await binding.isVisible());
   assert.equal(await company.locator('[aria-pressed=true].operator-company-set-name').textContent(),'Bound company');
   const pickerAppearance=await company.evaluate(host=>{
     const properties=['minHeight','height','paddingTop','paddingRight','paddingBottom','paddingLeft',
       'borderTopWidth','backgroundColor','fontWeight','resize','lineHeight'];
     return ['.operator-company-set-name[aria-pressed=true]',
       '.operator-company-set-chip button:not(.operator-company-set-name)',
       '.operator-company-set-field textarea[role=searchbox]'].map(selector=>{
       const style=getComputedStyle(host.querySelector(selector));
       return Object.fromEntries(properties.map(property=>[property,style[property]]));
     });
   });
   await company.getByText(/25.*AZN/).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyReads.some(row=>row.path==='/api/platform/operator/dialog-company'&&row.query.channel_id===notificationCaseFixture.channel)),true);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyReads.some(row=>['company_tasks','company_modules','company_history'].includes(row.body.action))),false);
   const tasks=page.locator('#operatorCompanyTab-tasks');await tasks.click();
   await page.waitForFunction(()=>notificationCaseFixture.companyReads.some(row=>row.body.action==='company_tasks'&&row.body.expected_company_id==='internal-company'));
   await customerLink.getByRole('button',{name:'Скопировать ссылку'}).waitFor();
   await customerLink.getByRole('status').getByText('Operator отклонил запрос ссылки.').waitFor();
   assert.equal(await customerLink.getByText('Ссылка для клиента',{exact:true}).isVisible(),false);
   await page.locator('#operatorCompanyTab-main').click();
   await page.evaluate(()=>{const f=notificationCaseFixture;f.multipleCompanies=true;f.companyVersion+='!';});
   const activeCompany=company.locator('[aria-pressed=true].operator-company-set-name');
   const secondCompany=company.getByRole('button',{name:'Second company',exact:true});
   await secondCompany.click();
   await activeCompany.filter({hasText:/^Second company$/}).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyWrites.length),1);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyWrites[0].company_set),true);
   await tasks.click();
   await page.waitForFunction(()=>notificationCaseFixture.companyReads.some(row=>row.body.action==='company_tasks'&&row.body.expected_company_id==='second-company'));
   await page.locator('#operatorCompanyTab-main').click();
   await page.evaluate(()=>{const f=notificationCaseFixture;f.activeCompany='internal-company';f.companyVersion+='!';});
   await activeCompany.filter({hasText:/^Bound company$/}).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyWrites.length),1);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.crmReads.length),0);
   await page.evaluate(()=>{
     const f=notificationCaseFixture;
     f.crmCreationOpens=[];
     Object.assign(window.tenantDealCreate,{
       canCreate:()=>true,label:()=> 'Создать сделку',open:fields=>f.crmCreationOpens.push({kind:'deal',...fields})
     });
     Object.assign(window.tenantTaskBridge,{canCreate:()=>true,label:()=> 'Создать задачу'});
     window.tenantTaskFlow={
       ready:()=>false,pending:()=>null,editorReady:()=>true,sourceActions:()=>({create:true}),labels:()=>({}),
       createFromDialog:current=>{
         if(!current())return false;
         f.crmCreationOpens.push({kind:'task'});
         return true;
       }
     };
   });
   await page.locator('#operatorCompanyTab-crm').click();
   const caseCrm=page.locator('#operatorCompanyView-crm');
   await caseCrm.getByText('Permitted CRM contact').waitFor();
   await caseCrm.getByText('Native CRM task').waitFor();
   const supportUrl=page.url();
   await caseCrm.getByRole('button',{name:/Permitted CRM contact/}).click();
   const contactCard=page.locator('#nativeEntityCard[data-type=contact]');
   await contactCard.getByText(/\+994500000000/).waitFor();
   assert.equal(page.url(),supportUrl);
   assert.equal(await page.locator('#supportDetail').isVisible(),true);
   assert.equal(await contactCard.locator('[data-native-card-edit]').isVisible(),false);
   await page.keyboard.press('Escape');
   assert.equal(await contactCard.isVisible(),false);
   assert.equal(await caseCrm.isVisible(),true);
   const gaps=await caseCrm.locator('section').evaluateAll(sections=>sections.map(section=>getComputedStyle(section).rowGap));
   assert.ok(gaps.length>=3&&gaps.every(gap=>parseFloat(gap)>=8));
   await caseCrm.getByText('Kommo: Temporary source failure').waitFor();
   const createDeal=caseCrm.locator('section > h3:text-is("Сделки") + div').getByRole('button',{name:'Создать сделку',exact:true});
   const createTask=caseCrm.locator('section > h3:text-is("Задачи") + div').getByRole('button',{name:'Создать задачу',exact:true});
   await createDeal.click();
   await createTask.click();
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.crmCreationOpens),[
     {kind:'deal',title:'Synthetic customer group',dialogPhone:''},{kind:'task'}
   ]);
   await page.evaluate(()=>{delete window.tenantTaskFlow;});
   assert.equal(await page.evaluate(()=>{
     const f=notificationCaseFixture,scope=f.crmReads[0];
     return f.crmReads.length===1&&scope.channel_id===f.channel&&scope.lead_id==='41'&&
       scope.conversation_id===f.groupRoute.conversation_id&&scope.expected_tenant_id===f.tenant&&scope.expected_user_id==='11';
   }),true);
   await page.getByRole('button',{name:/Native fixture deal/}).click();
   await page.locator('#nativeEntityCard').getByText(/Сделка недоступна/).waitFor();
   assert.equal(await page.locator('#nativeEntityCard').getAttribute('data-type'),'deal');
   await page.locator('#nativeEntityCard .close').click();
   await page.getByRole('button',{name:/Kommo fixture deal/}).click();
   await page.locator('#dealModal').getByText(/Сделка недоступна/).waitFor();
   await page.locator('#closeModal').click();
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.openedRecords),[
     '/api/platform/crm/native/deals/native-id','/api/platform/crm/deal?lead_id=42'
   ]);
   await page.locator('#operatorCompanyTab-main').click();
   await page.locator('#supportTab-history').click();
   const photoCard=page.locator('#supportHistory [data-chat-attachment="connect:photo"]');
   await photoCard.scrollIntoViewIfNeeded();
   await photoCard.locator('img[data-media-preview]').waitFor();
   await page.locator('#supportHistory [data-chat-attachment="connect:voice"]').scrollIntoViewIfNeeded();
   await page.locator('#supportHistory audio[src^="blob:"]').waitFor();
   const voice=page.locator('#supportHistory audio[src^="blob:"]');
   await voice.evaluate(async node=>{node.muted=true;await node.play();});
   await page.waitForFunction(()=>document.querySelector('#supportHistory audio')?.currentTime>0);
   const player=page.locator('#supportHistory video[src^="blob:"]');
   await page.locator('#supportHistory [data-chat-attachment="connect:video"]').scrollIntoViewIfNeeded();
   await player.waitFor();await player.evaluate(async node=>{node.muted=true;await node.play();});
   await page.waitForFunction(()=>document.querySelector('#supportHistory video')?.currentTime>0);
   if(process.env.SUPPORT_CARD_SCREENSHOTS){const folder=process.env.SUPPORT_CARD_SCREENSHOTS;fs.mkdirSync(folder,{recursive:true});await page.screenshot({path:path.join(folder,'support-ticket-'+width+'.png')});}
   assert.equal(await page.evaluate(()=>notificationCaseFixture.media.every(row=>row.channel_id===notificationCaseFixture.channel&&row.lead_id==='41')),true);
   await page.locator('#supportHistoryScroll').evaluate(node=>{
     node.scrollTop=-(node.scrollHeight-node.clientHeight);node.dispatchEvent(new Event('scroll'));
   });
   await page.locator('#supportHistory').getByText('Earlier within-case message').waitFor();
   const file=page.locator('#supportHistory [data-chat-attachment="connect:document"]');await file.scrollIntoViewIfNeeded();
   await file.locator('a[data-media-preview="file"][download="sample.pdf"]').waitFor();
   const documentReads=await page.evaluate(()=>notificationCaseFixture.media.filter(row=>row.message_id==='connect:document'));
   assert.deepEqual(documentReads.map(row=>[row.cache_only,row.auto_preview]),[['1',undefined],[undefined,'1']],
     'a cache miss starts one automatic document download');
   const caseScope=await page.evaluate(()=>[notificationCaseFixture.caseA,notificationCaseFixture.channel,notificationCaseFixture.groupRoute.conversation_id]);
   for(const row of documentReads)assert.deepEqual([row.support_ticket_id,row.channel_id,row.conversation_id],caseScope);
   if(width<900)await page.locator('#supportTab-details').click();
   assert.equal(await page.locator('#supportCreator').textContent(),'Original author');
   const created=await page.locator('#supportCreatedAt').textContent();
   await page.locator('#supportLinkCopy:enabled').waitFor();
   assert.equal(await page.locator('#supportPublicLink a').innerText(),'Ссылка для разработчика');
   assert.deepEqual(await page.locator('#supportPriority option').evaluateAll(nodes=>nodes.map(n=>n.value)),['urgent','high','normal']);
   await page.locator('#supportPriority').selectOption('urgent');
   await page.waitForFunction(()=>notificationCaseFixture.patches.length===1&&!document.querySelector('#supportSave').disabled);
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.patches[0]),{priority:'urgent'});
   await page.locator('#supportEditAssignee').selectOption('33');
   await page.locator('#supportTab-history').click();
   assert.equal(await page.locator('#supportOriginalDescription').textContent(),'Original description');
   const format=page.getByRole('button',{name:'Обработка ИИ'});
   assert.equal(await page.evaluate(()=>notificationCaseFixture.formatPosts.length),0);
   await page.evaluate(()=>notificationCaseFixture.failFormatting=true);
   await format.click();
   await page.locator('#supportFormatStatus').getByText('AI unavailable').waitFor();
   await page.locator('#supportDescription').fill('New employee description');
   assert.equal(await page.locator('#supportNextSteps').inputValue(),'Employee next step');
   await page.locator('#supportNextSteps').fill('');
   await page.locator('#supportCloseDescription').click();
   await page.evaluate(()=>notificationCaseFixture.failFormatting=false);
   await format.click();
   await page.locator('#supportFormatStatus').getByText(/Проверьте результат/).waitFor();
   assert.equal(await page.locator('#supportDescription').inputValue(),'Formatted problem');
   assert.equal(await page.locator('#supportNextSteps').inputValue(),'Check cable');
   assert.equal(await page.evaluate(()=>{
     const f=notificationCaseFixture,{id,body}=f.formatPosts.at(-1);
     return id===f.caseA&&body.description==='New employee description'&&
       body.expected_tenant_id===f.tenant&&String(body.expected_user_id)==='11'&&f.patches.length===1;
   }),true);
   await page.locator('#supportSaveReview').click();
   await page.waitForFunction(()=>notificationCaseFixture.patches.length===2);
   await page.waitForFunction(()=>!document.querySelector('#supportSave').disabled);
   assert.equal(await page.locator('#supportOriginalDescription').textContent(),'Original description');
   assert.equal(await page.locator('#supportCreatedAt').textContent(),created);
   const initialDeveloperReads=await page.evaluate(()=>notificationCaseFixture.developerReads.length);
   await page.locator('#supportTab-developer').click();
   await page.locator('#supportDeveloperComposer').waitFor({state:'attached'});
   assert.equal(await page.evaluate(()=>notificationCaseFixture.workspaceReads.length),1);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerReads.length),initialDeveloperReads);
   const input=page.locator('#supportDeveloperText.support-case-text'),
     target=page.locator('#supportDeveloperTarget'),source=page.locator('#supportDeveloperSource'),
     send=page.locator('#supportDeveloperSend'),end=page.locator('#supportDeveloperEnd');
   await input.waitFor();
   assert.equal(await page.locator('#supportDeveloperNew').count(),0);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerReads.length),initialDeveloperReads);
   assert.equal(await input.inputValue(),'Original description');
   assert.equal(await send.isDisabled(),true);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerPosts.length),0);
   await target.selectOption('120363411822115409@g.us');
   await page.waitForFunction(()=>document.querySelector('#supportDeveloperSource').options.length===3);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerReads.length),initialDeveloperReads+1);
   assert.equal(await source.inputValue(),'');
   assert.equal(await source.locator('option').count(),3);
   await source.selectOption({label:'Testing two'});
   await input.fill('First exact message');
   const reads=await page.evaluate(()=>notificationCaseFixture.developerReads.length);
   await page.locator('#supportTab-history').click();
   await page.locator('#supportTab-developer').click();
   assert.equal(await input.inputValue(),'First exact message');
   assert.equal(await source.locator('option:checked').textContent(),'Testing two');
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerReads.length),reads);
   await send.evaluate(button=>{button.click();button.click();});
   await page.locator('#supportDeveloperCurrentHistory').getByText('First exact message',{exact:true}).waitFor();
   assert.equal(await input.inputValue(),'');
   assert.equal(await target.isVisible(),false);
   await page.locator('#supportDeveloperChatRoute').getByText(/Testing two.*Synthetic developer/).waitFor();
   const history=page.locator('#supportDeveloperCurrentHistory');
   await history.locator('[data-direction=system]').getByText('Диалог начат',{exact:true}).waitFor();
   await history.locator('.operator-message-origin').getByText(/Synthetic owner/).waitFor();
   await history.locator('[data-delivery-state=delivered]').waitFor();
   const incoming=history.locator('[data-direction=incoming]');
   await incoming.getByText('Developer replied without quoting',{exact:true}).waitFor();
   await incoming.locator('.operator-message-origin').getByText('Synthetic developer',{exact:true}).waitFor();
   await history.locator('[data-direction=outgoing] .operator-message-details summary').click();
   await history.getByText('Кому: Synthetic developer',{exact:true}).waitFor();
   await page.locator('#supportDeveloperEmoji').click();
   await page.locator('#supportDeveloperEmojiPanel').getByRole('button',{name:'😀',exact:true}).first().click();
   assert.equal(await input.inputValue(),'😀');
   await input.fill('');
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.developerPosts.map(({body})=>[body.text,body.channel_id,body.chat_id??null])),
     [['First exact message',await page.evaluate(()=>notificationCaseFixture.otherSource),null]]);
   await history.locator('[data-reply-message]').click();
   await page.locator('#supportDeveloperReply').getByText(/First exact message/).waitFor();
   await input.fill('Follow-up with quote');
   await page.locator('#supportDeveloperAI').click();
   await page.waitForFunction(()=>document.querySelector('#supportDeveloperText').value==='Polished developer draft');
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerPosts.length),1);
   await input.fill('Follow-up with quote');
   await input.press('Enter');
   const followup=history.locator('.operator-message').filter({hasText:'Follow-up with quote'});
   await followup.locator('.operator-quote-preview').getByText('First exact message',{exact:true}).waitFor();
   assert.equal(await page.locator('#supportDeveloperReply').isVisible(),false);
   const media=page.locator('#supportDeveloperMedia');
   await media.locator('button:enabled').filter({hasText:'Прикрепить файл'}).waitFor();
   await media.locator('input[type=file]').setInputFiles({name:'synthetic.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF-1.7 test')});
   await media.getByRole('button',{name:'Отправить вложение'}).click();
   await page.locator('#supportDeveloperCurrentHistory').getByText('synthetic.pdf',{exact:true}).first().waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.files.length),1);
   if(width<900)await page.locator('#supportTab-details').click();
   const originalStatus=await statusField.getAttribute('data-status');
   await resolve.click();
   await page.getByText('Сначала завершите диалог с разработчиком',{exact:true}).waitFor();
   assert.equal(await statusField.getAttribute('data-status'),originalStatus);
   await page.locator('#supportResolveWarning button').click();
   if(width<900)await page.locator('#supportTab-developer').click();
   await end.click();
   await end.waitFor({state:'hidden'});
   await target.waitFor();
   assert.equal(await input.inputValue(),'Original description');
   await target.selectOption('120363411822115409@g.us');
   await source.selectOption({label:'Testing'});
   await input.fill('New session');
   await send.click();
   await page.locator('#supportDeveloperCurrentHistory').getByText('New session',{exact:true}).waitFor();
   assert.equal(await page.locator('#supportDeveloperComposer').evaluate(form=>!!(form.compareDocumentPosition(document.querySelector('#supportDeveloperPastHistory'))&Node.DOCUMENT_POSITION_FOLLOWING)),true);
   assert.match(await page.locator('#supportDeveloperPastHistory > details > summary').first().innerText(),/Synthetic developer/);
   assert.equal(await page.locator('#supportDeveloperCurrentHistory').getByText('First exact message').count(),0);
   await page.locator('#supportDeveloperPastHistory > details > summary').click();
   await page.locator('#supportDeveloperPastHistory .operator-message > [data-user-content]').getByText('First exact message',{exact:true}).waitFor();
   await page.locator('#supportDeveloperPastHistory').getByText(/Диалог завершён/).waitFor();
   await end.click();
   await end.waitFor({state:'hidden'});
   if(width<900)await page.locator('#supportTab-details').click();
   await resolve.click();
   await page.locator('#supportCaseStatus[data-status=resolved]').waitFor();
   await page.locator('#supportTab-history').click();
   const companyReadsBeforeChat=await page.evaluate(()=>notificationCaseFixture.companyReads.length);
   await liveTab.click();
   await page.locator('#supportLinkedDialog').getByText('Older outside-case message').waitFor();
   if(width>=900)await page.setViewportSize({width:965,height:700});
   const composerBounds=await page.locator('#supportLinkedDialog #chatText').evaluate(node=>{
     const field=node.getBoundingClientRect(),panel=document.querySelector('#supportPanel-dialog').getBoundingClientRect();
     return {top:field.top,bottom:field.bottom,panelTop:panel.top,panelBottom:panel.bottom,viewport:window.innerHeight};
   });
   assert(composerBounds.top>=composerBounds.panelTop&&composerBounds.bottom<=Math.min(composerBounds.panelBottom,composerBounds.viewport)+1,'dialogue input remains visible inside the case panel');
   if(width>=900)await page.setViewportSize({width,height:844});
   await page.getByRole('tabpanel',{name:'Диалог',exact:true}).getByText('Older outside-case message').waitFor();
   assert.equal(await liveTab.getAttribute('aria-selected'),'true');
   assert.equal(await page.locator('#supportOriginalDescription').isVisible(),false);
   assert.equal(await page.evaluate(()=>{
     const {fullHistory,channel,groupRoute}=notificationCaseFixture;
     return fullHistory.channel_id===channel&&fullHistory.conversation_id===groupRoute.conversation_id&&fullHistory.lead_id==='41';
   }),true,'loads the confirmed conversation route from the case');
   assert.equal(await page.locator('[data-operator-create-ticket]').count(),0);
   const linkedCompany=page.locator('#supportLinkedDialog #operatorCompanyPanel');
   const companyTrigger=page.locator('#supportLinkedDialog #operatorCompanyPanelOpen');
   if(width<900){
     assert.equal(await linkedCompany.isVisible(),false);
     await companyTrigger.click();
   }
   await linkedCompany.getByText('+994000000000',{exact:true}).waitFor();
   assert.equal(await linkedCompany.locator('[aria-pressed=true].operator-company-set-name').textContent(),'Bound company');
   const dialoguePickerAppearance=await linkedCompany.evaluate(host=>{
     const properties=['minHeight','height','paddingTop','paddingRight','paddingBottom','paddingLeft',
       'borderTopWidth','backgroundColor','fontWeight','resize','lineHeight'];
     return ['.operator-company-set-name[aria-pressed=true]',
       '.operator-company-set-chip button:not(.operator-company-set-name)',
       '.operator-company-set-field textarea[role=searchbox]'].map(selector=>{
       const style=getComputedStyle(host.querySelector(selector));
       return Object.fromEntries(properties.map(property=>[property,style[property]]));
     });
   });
   assert.deepEqual(pickerAppearance,dialoguePickerAppearance,'case and dialogue company pickers share the same visual styles');
   assert.equal(await page.locator('#supportDetail [data-operator-dialog-company]').count(),1);
   assert.equal(await page.evaluate(from=>{
     const f=notificationCaseFixture;
     return f.companyReads.slice(from).some(({query})=>query.lead_id==='41'&&query.channel_id===f.channel&&
       query.conversation_id===f.groupRoute.conversation_id&&query.expected_tenant_id===f.tenant&&query.expected_user_id==='11');
   },companyReadsBeforeChat),true);
   if(width>=900){
     const header=await page.locator('#supportLinkedDialog #operatorConversationHeader').boundingBox();
     const panel=await linkedCompany.boundingBox();
     assert(header&&panel&&header.x+header.width<=panel.x,'the company panel is to the right of the chat');
   }
   await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-auth-pending')));
   assert.equal(await linkedCompany.locator('[data-operator-dialog-company]').count(),0);
   await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-profile',{detail:notificationCaseFixture.profile})));
   if(width<900)await companyTrigger.click();
   await linkedCompany.getByText('+994000000000',{exact:true}).waitFor();
   await linkedCompany.locator('#operatorCompanyTab-crm').click();
   await linkedCompany.getByText('Permitted CRM contact',{exact:true}).waitFor();
   if(width<900){
     await linkedCompany.locator('#operatorCompanyPanelClose').click();
     await linkedCompany.waitFor({state:'hidden'});
   }
   const groupHeader=page.locator('#supportLinkedDialog #operatorConversationHeader');
   const groupAvatar=groupHeader.locator('#operatorClientCardOpen');
   await groupHeader.getByRole('button',{name:'Synthetic customer group',exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.groupRosterReads.length),0);
   await groupAvatar.click();
   const clientCard=page.locator('#operatorClientCard');
   await clientCard.getByText('+994500000041',{exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>{
     const f=notificationCaseFixture,[read]=f.groupRosterReads;
     return f.groupRosterReads.length===1&&read.method==='GET'&&read.scope.channel_id===f.channel&&
       read.scope.lead_id==='41'&&read.scope.conversation_id===f.groupRoute.conversation_id;
   }),true,'the existing roster opens for the exact linked group and channel');
   await page.keyboard.press('Escape');
   await clientCard.waitFor({state:'hidden'});
   assert(await groupAvatar.evaluate(node=>node===document.activeElement));
   await page.locator('#supportTab-history').click();
   assert.equal(await page.locator('#supportTab-history').getAttribute('aria-selected'),'true');
   assert.equal(await page.locator('#supportOriginalDescription').textContent(),'Original description');
   assert.equal(await page.locator('#supportTab-history').evaluate(node=>node===document.activeElement),true);
   assert.equal(await page.locator('#supportLinkedDialog #operatorConversationPane').count(),0);
   await page.evaluate(()=>notificationCaseFixture.newDialogueMessage=true);
   await liveTab.click();
   await page.locator('#supportLinkedDialog').getByText('Latest dialogue message',{exact:true}).waitFor();
   if(width>=900)await linkedCompany.getByText('+994000000000',{exact:true}).waitFor();
   const readsBeforeDeveloper=await page.evaluate(()=>{
     const f=notificationCaseFixture;
     return [f.companyReads.length,f.developerReads.length];
   });
   await page.locator('#supportTab-developer').click();
   await page.locator('#supportDeveloperPastHistory .operator-message > [data-user-content]').getByText('First exact message',{exact:true}).waitFor({state:'attached'});
   if(width>=900)await company.getByText('+994000000000',{exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(()=>{
     const f=notificationCaseFixture;
     return [f.companyReads.length,f.developerReads.length];
   }),readsBeforeDeveloper,'leaving the linked dialogue for Developer reuses the mounted case company and conversation');
   if(width<900)await page.locator('#supportTab-company').click();
   await page.locator('#supportCompanyHost').getByText('Bound company',{exact:true}).first().waitFor({state:'attached'});
   await page.locator('#supportClose').click();
   await page.locator('#supportDetail').waitFor({state:'hidden'});
   await rows.nth(1).click();
   await page.locator('#supportTicketTitle').waitFor();
   if(width<900)await page.locator('#supportTab-details').click();
   assert.equal(await page.locator('#supportPriority').inputValue(),'low');
   assert.equal(await page.locator('#supportPriority option:checked').textContent(),'Низкий');
   await page.locator('#supportEditAssignee').selectOption('33');
   await page.locator('#supportSave').click();
   await page.waitForFunction(()=>notificationCaseFixture.patches.length===5&&!document.querySelector('#supportSave').disabled);
   assert.equal(await page.locator('#supportPriority').inputValue(),'low');
   const preserved=await page.evaluate(()=>({patch:notificationCaseFixture.patches.at(-1),ticket:notificationCaseFixture.tickets.find(ticket=>ticket.id===notificationCaseFixture.caseB)}));
   assert.equal('priority' in preserved.patch||'response_due_at' in preserved.patch,false);
   assert.equal(preserved.ticket.response_due_at,'2026-11-05T10:00:00Z');
   assert.equal('description' in preserved.patch,false,'blank legacy description does not block unrelated saves');
   page.once('dialog',dialog=>dialog.accept());
   await page.locator('#supportLinkCreate').click();
   const link=page.locator('#supportPublicLink a');
   await link.waitFor();
   assert.equal(await page.getByRole('heading',{name:'Публичная ссылка для разработчика',exact:true}).count(),0);
   const linkUrl=await link.getAttribute('href');
   assert.equal(await page.evaluate(()=>notificationCaseFixture.linkPosts.length),1);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.linkPosts.some(({body})=>body.channel_id||body.conversation_id)),false);
   await page.locator('#supportClose').click();
   await page.locator('#supportDetail').waitFor({state:'hidden'});
   await rows.nth(1).click();
   await page.locator('#supportTicketTitle').waitFor();
   if(width<900&&!await page.locator('#supportPanel-details').isVisible())await page.locator('#supportTab-details').click();
   await link.waitFor();
   assert.equal(await link.getAttribute('href'),linkUrl);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.linkPosts.length),1);
   await page.locator('#supportTab-developer').click();
   await input.waitFor();
   assert.equal(await input.inputValue(),'');
   await target.selectOption('120363411822115409@g.us');
   await page.waitForFunction(()=>document.querySelector('#supportDeveloperSource').selectedOptions[0]?.textContent==='Testing');
   assert.equal(await source.locator('option:checked').textContent(),'Testing');
   await input.fill('Only for case B');
   await send.click();
   await page.locator('#supportDeveloperCurrentHistory').getByText('Only for case B',{exact:true}).waitFor();
   assert.equal(await page.locator('#supportDeveloperHistory').getByText('First exact message').count(),0);
   await end.click();
   await end.waitFor({state:'hidden'});
   await page.evaluate(()=>{notificationCaseFixture.tickets.find(ticket=>ticket.id===notificationCaseFixture.caseB).link=null;});
   await page.locator('#supportClose').click();
   await page.locator('#supportDetail').waitFor({state:'hidden'});
   await page.evaluate(()=>{notificationCaseFixture.readOnly=true;});
   await rows.nth(1).click();
   await page.locator('#supportTicketTitle').waitFor();
   assert.equal(await page.locator('#supportFormatDescription').count(),0);
   if(width<900&&!await page.locator('#supportPanel-details').isVisible())await page.locator('#supportTab-details').click();
   assert.equal(await page.locator('#supportPublicLink').getByText('Активной ссылки нет.').count(),0);
   assert.equal(await page.locator('#supportLinkCopy').isDisabled(),true);
   if(width<900)await page.locator('#supportTab-company').click();
   await company.getByRole('button',{name:'Bound company',exact:true}).waitFor();
   assert.equal(await company.getByRole('button',{name:'Bound company',exact:true}).isDisabled(),true);
   assert.equal(await company.getByRole('button',{name:'Second company',exact:true}).isDisabled(),true);
   assert.equal(await activeCompany.textContent(),'Bound company');
   assert.equal(await company.getByRole('button',{name:/Отвязать/}).count(),0);
   await page.evaluate(()=>{const f=notificationCaseFixture;f.companyDenied=true;f.companyVersion+='!';});
   await company.getByText('Нет доступа к связанному диалогу.',{exact:false}).waitFor();
   assert.equal(await company.locator('[data-company-value]').isVisible(),false);
   assert.equal(await activeCompany.count(),0);
   await page.evaluate(()=>{const f=notificationCaseFixture;f.companyDenied=false;f.noCompany=true;f.companyVersion+='!';});
   await company.locator('[data-company-value]').getByText('Компании ещё не привязаны.',{exact:true}).waitFor();
   await page.locator('#operatorCompanyTab-crm').click();
   await page.locator('#operatorCompanyView-crm').getByText('Не удалось загрузить связанные записи.').waitFor();
   assert.equal(await page.locator('#operatorCompanyView-crm').getByText('Permitted CRM contact').count(),0);
   assert.equal(await caseCrm.getByRole('button',{name:/Создать (сделку|задачу)/}).count(),0);
   await page.locator('#supportTab-developer').click();
   assert.equal(await page.locator('#supportDeveloperText').isVisible(),false);
   assert.equal(await page.locator('#supportDeveloperSend').isDisabled(),true);
   assert.equal(await page.locator('#supportDeveloperHistory').getByText('First exact message').count(),0);
   await page.locator('#supportTab-history').click();
   await liveTab.click();
   await page.locator('#supportLinkedDialog #chatText').waitFor();
   assert.equal(await page.locator('#supportLinkedDialog #chatText').isDisabled(),true);
   assert.deepEqual(await page.locator('#supportLinkedDialog #chatText').evaluate(field=>{
     const root=document.documentElement,saved=root.getAttribute('data-app-theme');
     try{return ['light','dark'].map(theme=>{
       root.setAttribute('data-app-theme',theme);
       return getComputedStyle(field).backgroundColor;
     });}finally{if(saved===null)root.removeAttribute('data-app-theme');else root.setAttribute('data-app-theme',saved);}
   }),['rgba(0, 0, 0, 0)','rgba(0, 0, 0, 0)'],'the embedded reply input inherits the composer background');
   assert.equal(await page.locator('#supportLinkedDialog #operatorBrowserCallHost button:enabled').count(),0);
   await page.locator('#supportLinkedDialog [data-header-phone]').getByText('+994500000042',{exact:true}).waitFor();
   await page.locator('#supportLinkedDialog #operatorClientCardOpen').click();
   await clientCard.locator('[data-panel-phone]').getByText('+994500000042',{exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.groupRosterReads.length),1);
   await page.keyboard.press('Escape');
   if(width<900)await companyTrigger.click();
   await linkedCompany.getByText('Компании ещё не привязаны.',{exact:true}).waitFor({state:'attached'});
   assert.equal(await linkedCompany.getByText('Bound company',{exact:true}).count(),0);
   await linkedCompany.locator('#operatorCompanyTab-crm').click();
   await linkedCompany.getByText('Не удалось загрузить связанные записи.').waitFor();
   assert.equal(await linkedCompany.getByText('Permitted CRM contact').count(),0);
   if(width<900)await linkedCompany.locator('#operatorCompanyPanelClose').click();
   await page.locator('#supportTab-history').click();
   if(width<900)await page.locator('#supportTab-details').click();
   await historyHeader.getByRole('heading',{name:'Synthetic customer B',exact:true}).waitFor();
   await historyHeader.locator('[data-header-phone]').getByText('+994500000042',{exact:true}).waitFor();
   await page.locator('#supportTab-history').click();
   for(const [locale,labels] of [['az',['Müraciət','Tərtibatçı','Dialoq']],['en',['Case','Developer','Dialogue']],['ru',['Обращение','Разработчик','Диалог']]]){
     await page.evaluate(value=>tenantI18n.setLanguage(value),locale);
     await page.waitForFunction(label=>document.querySelector('#supportTab-developer')?.textContent===label,labels[1]);
     const tabs=await page.locator('#supportTab-history,#supportTab-developer').allTextContents();
     assert.deepEqual([...tabs,await page.locator('#supportTab-dialog').textContent()],labels);
     assert.equal(await page.locator('#supportDetailContent').evaluate(node=>node.scrollWidth<=node.clientWidth+1),true);
   }
   await page.evaluate(()=>notificationCaseFixture.crossOwnerDialog=true);
   await liveTab.click();
   await page.locator('#supportLinkedDialog').getByText('Linked colleague read-only message',{exact:true}).waitFor();
   assert.equal(await page.locator('#supportLinkedDialog #chatText').isDisabled(),true);
   assert(await page.evaluate(()=>notificationCaseFixture.fullHistory.search_overview==='1'));
   await page.locator('#supportTab-history').click();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.crossOwnerReadPosts||0),0);
   if(width>=900){
     await page.evaluate(()=>{const f=notificationCaseFixture;f.crossOwnerDialog=false;f.caseSourceList=[{...f.route,original:true}];});
     await liveTab.click();
     const startCaseChat=page.locator('#supportLinkedSources .support-linked-new');
     await startCaseChat.waitFor();assert.equal(await startCaseChat.textContent(),'Начать новый чат');
     await startCaseChat.click();
     const newChat=page.locator('.operator-new-chat-dialog[open]');
     await newChat.waitFor();
     assert.equal(await newChat.locator('[data-field=phone]').inputValue(),'+994500000042');
     assert.equal(await newChat.locator('[data-field=source]').isDisabled(),true);
     assert.equal(await page.evaluate(()=>notificationCaseFixture.newCaseChatPosts||0),0);
     await newChat.locator('[data-field=text]').fill('Synthetic case reply');
     await newChat.locator('[data-new-chat-send]').click();
     await page.locator('#supportLinkedSources').getByRole('button',{name:'Personal source',exact:true}).waitFor();
    const selectedLinkedSource=page.locator('#supportLinkedSources .support-linked-source[aria-pressed=true]');
    assert.equal(await selectedLinkedSource.count(),1);
    assert.equal(await selectedLinkedSource.locator('.support-linked-source-avatar').count(),1);
    assert.equal(await selectedLinkedSource.locator('.support-linked-source-title').textContent(),'Synthetic customer');
    assert.match(await selectedLinkedSource.locator('.support-linked-source-sub').textContent(),/Personal source/);
     assert.equal(await startCaseChat.count(),0);
     assert.equal(await page.evaluate(()=>notificationCaseFixture.newCaseChatPosts),1);
     await page.locator('#supportTab-history').click();
     await page.evaluate(()=>{delete notificationCaseFixture.caseSourceList;});
   }
   await page.evaluate(()=>{notificationCaseFixture.crossOwnerDialog=false;notificationCaseFixture.dialogueDenied=true;});
   await liveTab.click();
   await page.locator('#supportLinkedNotice').getByText('Связанный диалог недоступен.').waitFor();
   assert.equal(await page.locator('#supportLinkedDialog #operatorConversationPane').count(),0);
   await page.locator('#supportTab-history').click();
   const caseA=await page.evaluate(()=>{
     const {sessions,deliveries,caseA}=notificationCaseFixture;
     sessionStorage.setItem('card-fixture-developer',JSON.stringify({sessions,deliveries}));
     return caseA;
   });
   await page.goto('https://example.test/app?view=support&lang=ru&support_ticket_tab=developer&support_ticket_id='+caseA);
   const sessions=page.locator('#supportDeveloperPastHistory > details');
   await page.waitForFunction(()=>document.querySelectorAll('#supportDeveloperPastHistory > details').length===2);
   await sessions.nth(0).locator(':scope > summary').click();
   await sessions.nth(1).locator(':scope > summary').click();
   assert.equal(await page.locator('#supportDeveloperPastHistory').getByText(/Диалог завершён/).count(),2);
   await page.locator('#supportDeveloperPastHistory .operator-message > [data-user-content]').getByText('First exact message',{exact:true}).waitFor();
   await page.locator('#supportDeveloperPastHistory').getByText('New session',{exact:true}).waitFor();
   assert.equal(await page.locator('#supportDeveloperHistory').getByText('Only for case B').count(),0);
   assert.deepEqual(problems,[]);
   await context.close();
  }
  console.log('PASS support card on desktop and mobile, linked dialogue header and company, period media, developer send, priority, expiry and read-only dialogue');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
