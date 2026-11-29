/* Real card, shared company panel and conversation against isolated fixtures. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require(process.env.SUPPORT_CASES_PLAYWRIGHT||'../.support-test-deps/node_modules/playwright');
const {docs,assets,appHtml,installNotificationCaseFixture}=require('./notification_case_targets_fixture.cjs');
const staticAssets=new Set([...assets,'tenant-chat-attachments.js','tenant-dialog-company.js','tenant-dialogue-crm-panel.js']);
const executable=process.env.CHROMIUM_EXECUTABLE_PATH||process.env.CHROMIUM_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined);
const app=appHtml().replace('</body>','<script src="/assets/tenant-chat-attachments.js"></script><script src="/assets/tenant-dialogue-crm-panel.js"></script><script src="/assets/tenant-dialog-company.js"></script></body>');
const photo=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a1ZkAAAAASUVORK5CYII=','base64');
const audio=fs.readFileSync(path.join(__dirname,'fixtures/connect-voice-tone.ogg'));
const video=Buffer.from('GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAIlEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEyTbuMU6uEHFO7a1OsggIP7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjMuMS4xMDFXQYxMYXZmNjMuMS4xMDFEiYhAf0AAAAAAABZUrmvXrgEAAAAAAABO14EBc8WI5hv6Of/0PD6cgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QO5rKA4JCwgRi6gRiagQJVsIRVuYEBVe6BAOwBAAAAAAAAAgAAElTDZ/pzc59jwIBnyJlFo4dFTkNPREVSRIeMTGF2ZjYzLjEuMTAxc3PVY8CLY8WI5hv6Of/0PD5nyKBFo4dFTkNPREVSRIeTTGF2YzYzLjEuMTAxIGxpYnZweGfIoUWjiERVUkFUSU9ORIeTMDA6MDA6MDAuNTAwMDAwMDAwAB9DtnXZ54EAo72BAACA0AIAnQEqGAAYAABHCIWFiIWEiAICAnWqA/gCCCEIPQD+/00S//xYV/FhX8WFf/FhX/z8zu3F/OYAo5WBAPoAsQEABRCsABgAGFgv9AAIcAAcU7trkbuPs4EAt4r3gQHxggGx8IED','base64'); // 24 × 24 synthetic WebM, two solid-color frames.

function installCardFixture(){
  installNotificationCaseFixture({}); // Replaced by the fixture source before execution.
  const fixture=window.notificationCaseFixture,previous=window.fetch;
  const {caseA,caseB,channel,route,profile}=fixture;
  fixture.developerPosts=[];fixture.patches=[];fixture.media=[];fixture.companyReads=[];
  fixture.crmReads=[];fixture.openedRecords=[];fixture.groupRosterReads=[];
  const groupRoute={...route,conversation_id:'120363411822115400@g.us',customer_kind:'group',customer_name:'Synthetic customer group'};
  fixture.groupRoute=groupRoute;
  const groupTicket=fixture.tickets.find(ticket=>ticket.id===caseA);
  Object.assign(groupTicket,{conversation_id:groupRoute.conversation_id,contact_name:groupRoute.customer_name});
  // Only the parallel deal chat API is stubbed. The host deal modal and deal lookup are real.
  window.tenantDealChat={read:()=>Promise.resolve(null)};
  fixture.deliveries={[caseA]:[],[caseB]:[]};fixture.chats={};fixture.linkPosts=[];fixture.readOnly=false;
  fixture.formatPosts=[];
  profile.capabilities.dialog_company_binding=true;
  profile.capabilities.support_case_ai=true;
  const source='/api/platform/ai/support-tickets/';
  const developer={customer_name:'Synthetic developer',channel_name:'Testing',channel_id:channel,conversation_id:'120363411822115409@g.us'};
  for(const ticket of fixture.tickets){
    Object.assign(ticket,{creator_name:'Original author',original_description:'Original description',priority:'normal',
      assigned_developer_channel_id:channel,assigned_developer_conversation_id:developer.conversation_id});
  }
  const legacy=fixture.tickets.find(ticket=>ticket.id===caseB);
  Object.assign(legacy,{description:'',priority:'low',response_due_at:'2026-11-05T10:00:00Z',customer_verified_phone:'+994500000042'});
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
    if(url.pathname.endsWith('/dialogs/crm-relations')){
      const scope=Object.fromEntries(url.searchParams);fixture.crmReads.push(scope);
      if(fixture.readOnly)return reply('CRM records are restricted',403);
      return reply({contacts:[{id:'synthetic-contact',display_name:'Permitted CRM contact',selected:true}],
        tasks:[{id:'synthetic-task',title:'Native CRM task'}],
        deals:[{id:'native-id',title:'Native fixture deal',source:'Beintaskbot'},{id:'42',title:'Kommo fixture deal',source:'Kommo'}],contact_binding:{contact_id:'synthetic-contact'}});
    }
    if(url.pathname.startsWith('/api/platform/operator/dialog-company')){
      const body=options.body?JSON.parse(options.body):{};
      fixture.companyReads.push({path:url.pathname,query:Object.fromEntries(url.searchParams),body});
      const general=url.pathname==='/api/platform/operator/dialog-company';
      const profile=body.action==='company_profile',section=body.action==='company_tasks';
      const extra=profile?{company_profile:{state:'available',actions:[],registration_phone:'+994000000000',balance:25}}:section?{company_section:{state:'available',rows:[]}}:{};
      return new Response(JSON.stringify(general?{success:true,...extra,binding:fixture.noCompany?null:{company_id:'internal-company',company_name:'Bound company',can_manage:false}}:{success:true,public_link:{state:'rejected'}}),{headers:{'Content-Type':'application/json'}});
    }
    if(url.pathname.endsWith('/dialogs/history')){
      fixture.fullHistory=Object.fromEntries(url.searchParams);
      const dialog=url.searchParams.get('conversation_id')===groupRoute.conversation_id?groupRoute:{...route,phone:'+994500000042'};
      return reply({dialog:{...dialog,can_send:!fixture.readOnly,controls_allowed:!fixture.readOnly},
        messages:[message('outside-case','text','Older outside-case message')],next_before:null});
    }
    if(url.pathname.endsWith('/dialogs/group-participants')){
      fixture.groupRosterReads.push({method,scope:Object.fromEntries(url.searchParams)});
      return reply({status:'available',phones:['+994500000041'],observed_at:'2026-11-02T10:00:00Z',total:1});
    }
    if(url.pathname.startsWith(source)){
      const [id,part]=url.pathname.slice(source.length).split('/'),ticket=fixture.tickets.find(item=>item.id===id);
      if(!ticket)return reply('Not found',404);
      if(part==='description'&&method==='POST'){
        fixture.formatPosts.push({id,body:JSON.parse(options.body)});
        if(fixture.failFormatting)return reply('AI unavailable',503);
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
          const body=JSON.parse(options.body);
          if(body.action){
            if(body.action==='start'){
              const old=fixture.deliveries[id][0];
              if(old)fixture.deliveries[id].push({state:'received',direction:'incoming',body:'Late verified answer',
                chat_id:old.chat_id,chat_opened_at:old.chat_opened_at,author_name:'Synthetic developer',created_at:'2026-11-02T13:00:00Z'});
              fixture.chats[id]={...developer,id:crypto.randomUUID(),opened_at:'2026-11-02T11:00:00Z'};
            }
            else if(body.chat_id===fixture.chats[id]?.id)delete fixture.chats[id];
            return reply({active_chat:fixture.chats[id]||null});
          }
          if(body.chat_id!==fixture.chats[id]?.id)return reply('support_developer_chat_closed',409);
          fixture.developerPosts.push({id,body});
          fixture.deliveries[id].push({state:'sent',direction:'outgoing',body:body.text,chat_id:body.chat_id,chat_opened_at:fixture.chats[id].opened_at,author_name:'Synthetic owner',created_at:'2026-11-02T12:00:00Z'});
          return reply({state:'sent',request_id:body.request_id});
        }
        return reply({destinations:[developer],active_chat:fixture.chats[id]||null,deliveries:fixture.deliveries[id]});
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
        message('within','text','Within-case message'),message('photo','image','Photo'),message('voice','audio',''),message('video','video',''),
      ];
      return reply({ticket,messages,next_before:before?null:'before',capabilities:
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
   await rows.first().click();
   await page.locator('#supportTicketTitle').waitFor();
   assert.equal(await page.locator('#supportTab-activity').getAttribute('aria-selected'),'true');
   const formatAction=page.locator('#supportOpenDialogue + #supportFormatDescription');
   await formatAction.waitFor({state:'visible'});
   assert.equal(await formatAction.evaluate(button=>{
     const ai=button.getBoundingClientRect(),dialog=button.previousElementSibling.getBoundingClientRect();
     return ai.left>=dialog.right&&ai.top<dialog.bottom&&ai.bottom>dialog.top;
   }),true,'the AI and dialogue actions share one row');
   const statusField=page.locator('#supportCaseData #supportEditStatus');
   assert.equal(await page.locator('.support-card-header #supportEditStatus').count(),0);
   assert.equal(await page.locator('.support-card-header').evaluate(header=>{
     const card=header.closest('#supportDetailContent').getBoundingClientRect();
     const bounds=header.getBoundingClientRect();
     return bounds.top>=card.top&&[...header.querySelectorAll('h2,#supportClose,#supportSave,.support-header-menu summary')]
       .every(element=>element.getBoundingClientRect().top>=card.top+8);
   }),true);
   if(width<900)await page.locator('#supportTab-details').click();
   await statusField.waitFor();
   assert.equal(await page.locator('#supportTab-dialog,#supportTake,#supportResolve').count(),0);
   assert.equal(await page.locator('#supportCaseData').getByRole('heading',{name:'Контакт',exact:true}).count(),0);
   assert.deepEqual(avatarReads,[],'hidden history does not fetch the conversation avatar');
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.media),[],'hidden case history makes no attachment requests');
   await page.locator('#supportTab-history').click();
   await page.locator('#supportHistory').getByText('Within-case message').waitFor();
   const historyHeader=page.locator('#supportHistoryHeader');
   await historyHeader.getByRole('heading',{name:'Synthetic customer group',exact:true}).waitFor();
   await historyHeader.getByText('Synthetic WhatsApp',{exact:true}).waitFor();
   await historyHeader.locator('.operator-header-avatar img[src]').waitFor();
   assert.equal(await historyHeader.locator('[data-header-phone]').count(),0);
   assert.equal(await page.locator('#supportOpenDialogue').isVisible(),false);
   assert.equal(await formatAction.isVisible(),false);
   assert.equal(await page.evaluate(()=>!!notificationCaseFixture.fullHistory),false,'viewing the header does not load the full dialogue');
   assert.equal(avatarReads[0].conversation_id,await page.evaluate(()=>notificationCaseFixture.groupRoute.conversation_id));
   assert.equal(await historyHeader.evaluate(header=>header.getBoundingClientRect().bottom<=document.querySelector('#supportHistoryScroll').getBoundingClientRect().top),true);
   if(width>=900)await historyHeader.getByText('Bound company',{exact:true}).waitFor();
   if(width<900){
     const videoCard=page.locator('#supportHistory [data-chat-attachment="connect:video"]');
     await videoCard.getByRole('status').getByText('Temporary video failure',{exact:true}).waitFor();
     await videoCard.locator('[data-media-open]').click();
     await videoCard.locator('video[src^="blob:"]').waitFor();
   }
   assert.equal(await page.locator('#supportPanel-history textarea, #supportOpenChat, #supportCreateTask').count(),0);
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
   const customerLink=company.locator('[data-company-public-link]');
   await customerLink.getByRole('button',{name:'Скопировать ссылку'}).waitFor();
   await customerLink.getByRole('status').getByText('Operator отклонил запрос ссылки.').waitFor();
   assert.equal(await customerLink.getByText('Ссылка для клиента',{exact:true}).isVisible(),false);
   await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-auth-pending')));
   assert.equal(await company.locator('[data-operator-dialog-company]').count(),0);
   await page.evaluate(()=>document.dispatchEvent(new CustomEvent('tenant-profile',{detail:notificationCaseFixture.profile})));
   await company.getByText('+994000000000',{exact:true}).waitFor({timeout:4000});
   const binding=company.getByRole('searchbox');
   assert(await binding.isVisible());
   assert.equal(await binding.inputValue(),'Bound company');
   await company.getByText(/25.*AZN/).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyReads.some(row=>row.path==='/api/platform/operator/dialog-company'&&row.query.channel_id===notificationCaseFixture.channel)),true);
   assert.equal(await page.evaluate(()=>notificationCaseFixture.companyReads.some(row=>['company_tasks','company_modules','company_history'].includes(row.body.action))),false);
   const tasks=page.locator('#operatorCompanyTab-tasks');await tasks.click();
   await page.waitForFunction(()=>notificationCaseFixture.companyReads.some(row=>row.body.action==='company_tasks'&&row.body.expected_company_id==='internal-company'));
   await page.locator('#operatorCompanyTab-main').click();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.crmReads.length),0);
   await page.locator('#operatorCompanyTab-crm').click();
   await page.locator('#operatorCompanyView-crm').getByText('Permitted CRM contact').waitFor();
   await page.locator('#operatorCompanyView-crm').getByText('Native CRM task').waitFor();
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
   await page.locator('#supportHistory [data-chat-attachment="connect:photo"] img[data-media-preview]').waitFor();
   await page.locator('#supportHistory audio[src^="blob:"]').waitFor();
   const voice=page.locator('#supportHistory audio[src^="blob:"]');
   await voice.evaluate(async node=>{node.muted=true;await node.play();});
   await page.waitForFunction(()=>document.querySelector('#supportHistory audio')?.currentTime>0);
   const player=page.locator('#supportHistory video[src^="blob:"]');
   await player.waitFor();await player.evaluate(async node=>{node.muted=true;await node.play();});
   await page.waitForFunction(()=>document.querySelector('#supportHistory video')?.currentTime>0);
   if(process.env.SUPPORT_CARD_SCREENSHOTS){const folder=process.env.SUPPORT_CARD_SCREENSHOTS;fs.mkdirSync(folder,{recursive:true});await page.screenshot({path:path.join(folder,'support-ticket-'+width+'.png')});}
   assert.equal(await page.evaluate(()=>notificationCaseFixture.media.every(row=>row.channel_id===notificationCaseFixture.channel&&row.lead_id==='41')),true);
   await page.locator('#supportHistoryScroll').evaluate(node=>{
     node.scrollTop=0;node.dispatchEvent(new Event('scroll'));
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
   await page.locator('#supportLinkCopy').waitFor();
   assert.deepEqual(await page.locator('#supportPriority option').evaluateAll(nodes=>nodes.map(n=>n.value)),['urgent','high','normal']);
   await page.locator('#supportPriority').selectOption('urgent');
   await page.waitForFunction(()=>notificationCaseFixture.patches.length===1&&!document.querySelector('#supportSave').disabled);
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.patches[0]),{priority:'urgent'});
   await page.locator('#supportEditAssignee').selectOption('33');
   await page.locator('#supportTab-activity').click();
   assert.equal(await page.locator('#supportOriginalDescription').textContent(),'Original description');
   await page.locator('#supportDescription').fill('   ');
   await page.locator('#supportSave').click();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.patches.length),1);
   await page.locator('#supportDescription').fill('New employee description');
   const format=page.getByRole('button',{name:'Обработать с ИИ'});
   assert.equal(await page.evaluate(()=>notificationCaseFixture.formatPosts.length),0);
   await page.evaluate(()=>notificationCaseFixture.failFormatting=true);
   await format.click();
   await page.locator('#supportFormatStatus').getByText('AI unavailable').waitFor();
   assert.equal(await page.locator('#supportDescription').inputValue(),'New employee description');
   assert.equal(await page.locator('#supportNextSteps').inputValue(),'Employee next step');
   await page.locator('#supportNextSteps').fill('');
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
   await page.locator('#supportSave').click();
   await page.waitForFunction(()=>notificationCaseFixture.patches.length===2);
   await page.waitForFunction(()=>!document.querySelector('#supportSave').disabled);
   assert.equal(await page.locator('#supportOriginalDescription').textContent(),'Original description');
   assert.equal(await page.locator('#supportCreatedAt').textContent(),created);
   await page.locator('#supportTab-developer').click();
   const input=page.locator('#supportDeveloperText');
   await page.locator('#supportDeveloperTarget:enabled').waitFor();
   assert.equal(await input.isVisible(),false);
   await page.locator('#supportDeveloperTarget').selectOption('0');
   await page.locator('#supportDeveloperStart').click();
   await input.waitFor();
   if(width<900)await page.locator('#supportTab-details').click();
   const originalStatus=await statusField.inputValue();
   await statusField.selectOption('resolved');
   await page.getByText('Сначала завершите диалог с разработчиком',{exact:true}).waitFor();
   assert.equal(await statusField.inputValue(),originalStatus);
   await page.locator('#supportResolveWarning button').click();
   if(width<900)await page.locator('#supportTab-developer').click();
   assert.equal(await input.inputValue(),'');
   assert.equal(await page.evaluate(()=>notificationCaseFixture.developerPosts.length),0);
   await input.fill('First exact message');
   await page.locator('#supportDeveloperSend').evaluate(button=>{button.click();button.click();});
   await page.locator('#supportDeveloperHistory').getByText('First exact message',{exact:true}).waitFor();
   assert.deepEqual(await page.evaluate(()=>notificationCaseFixture.developerPosts.map(post=>post.body.text)),['First exact message']);
   await page.locator('#supportDeveloperEnd').click();
   await page.locator('#supportDeveloperStart').click();
   await page.locator('#supportDeveloperEnd').waitFor();
   const activeHistory=page.locator('#supportDeveloperCurrentHistory');
   await activeHistory.getByText('Переписка ещё не началась.').waitFor();
   assert.equal(await activeHistory.getByText('Late verified answer').count(),0);
   await page.locator('#supportDeveloperPastHistory summary').click();
   await page.locator('#supportDeveloperPastHistory').getByText('First exact message').waitFor();
   await page.locator('#supportDeveloperPastHistory').getByText('Late verified answer').waitFor();
   await page.locator('#supportDeveloperEnd').click();
   await page.locator('#supportDeveloperEnd').waitFor({state:'hidden'});
   if(width<900)await page.locator('#supportTab-details').click();
   await statusField.selectOption('resolved');
   await page.waitForFunction(()=>!document.querySelector('#supportEditStatus').disabled);
   assert.equal(await statusField.inputValue(),'resolved');
   await page.locator('#supportTab-activity').click();
   await page.locator('#supportDescription').fill('Unsaved note');
   const companyReadsBeforeChat=await page.evaluate(()=>notificationCaseFixture.companyReads.length);
   await page.locator('#supportOpenDialogue').click();
   await page.locator('#supportLinkedDialog').getByText('Older outside-case message').waitFor();
   assert.equal(await page.locator('[data-operator-create-ticket]').count(),0);
   const linkedCompany=page.locator('#supportLinkedDialog #operatorCompanyPanel');
   const companyTrigger=page.locator('#supportLinkedDialog #operatorCompanyPanelOpen');
   if(width<900){
     assert.equal(await linkedCompany.isVisible(),false);
     await companyTrigger.click();
   }
   await linkedCompany.getByText('+994000000000',{exact:true}).waitFor();
   assert.equal(await linkedCompany.getByRole('searchbox').inputValue(),'Bound company');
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
   await page.locator('#supportCustomerClose').click();
   assert.equal(await page.locator('#supportTab-activity').getAttribute('aria-selected'),'true');
   assert.equal(await page.locator('#supportDescription').inputValue(),'Unsaved note');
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
   await page.evaluate(()=>{notificationCaseFixture.tickets.find(ticket=>ticket.id===notificationCaseFixture.caseB).link=null;});
   await page.locator('#supportClose').click();
   await page.locator('#supportDetail').waitFor({state:'hidden'});
   await page.evaluate(()=>{notificationCaseFixture.readOnly=true;notificationCaseFixture.noCompany=true;});
   await rows.nth(1).click();
   await page.locator('#supportTicketTitle').waitFor();
   assert.equal(await page.locator('#supportFormatDescription').count(),0);
   if(width<900&&!await page.locator('#supportPanel-details').isVisible())await page.locator('#supportTab-details').click();
   await page.locator('#supportPublicLink').getByText('Активной ссылки нет.').waitFor();
   assert.equal(await page.locator('#supportLinkCopy').count(),0);
   if(width<900)await page.locator('#supportTab-company').click();
   await page.locator('#supportCompanyHost [data-company-value]').getByText('Недоступна',{exact:true}).waitFor();
   await page.locator('#operatorCompanyTab-crm').click();
   await page.locator('#operatorCompanyView-crm').getByText('Не удалось загрузить связанные записи.').waitFor();
   assert.equal(await page.locator('#operatorCompanyView-crm').getByText('Permitted CRM contact').count(),0);
   await page.locator('#supportTab-developer').click();
   assert.equal(await page.locator('#supportDeveloperText').isVisible(),false);
   assert.equal(await page.locator('#supportDeveloperSend').isDisabled(),true);
   assert.equal(await page.locator('#supportDeveloperHistory').getByText('First exact message').count(),0);
   await page.locator('#supportOpenDialogue').click();
   await page.locator('#supportLinkedDialog #chatText').waitFor();
   assert.equal(await page.locator('#supportLinkedDialog #chatText').isDisabled(),true);
   assert.equal(await page.locator('#supportLinkedDialog #operatorBrowserCallHost button:enabled').count(),0);
   await page.locator('#supportLinkedDialog [data-header-phone]').getByText('+994500000042',{exact:true}).waitFor();
   await page.locator('#supportLinkedDialog #operatorClientCardOpen').click();
   await clientCard.locator('[data-panel-phone]').getByText('+994500000042',{exact:true}).waitFor();
   assert.equal(await page.evaluate(()=>notificationCaseFixture.groupRosterReads.length),1);
   await page.keyboard.press('Escape');
   if(width<900)await companyTrigger.click();
   await linkedCompany.getByText('Недоступна',{exact:true}).waitFor({state:'attached'});
   assert.equal(await linkedCompany.getByText('Bound company',{exact:true}).count(),0);
   await linkedCompany.locator('#operatorCompanyTab-crm').click();
   await linkedCompany.getByText('Не удалось загрузить связанные записи.').waitFor();
   assert.equal(await linkedCompany.getByText('Permitted CRM contact').count(),0);
   if(width<900)await linkedCompany.locator('#operatorCompanyPanelClose').click();
   await page.locator('#supportCustomerClose').click();
   await page.locator('#supportTab-history').click();
   await historyHeader.getByRole('heading',{name:'Synthetic customer B',exact:true}).waitFor();
   await historyHeader.locator('[data-header-phone]').getByText('+994500000042',{exact:true}).waitFor();
   const historyMenu=historyHeader.locator('summary');
   await historyMenu.click();
   await page.keyboard.press('Escape');
   assert.equal(await page.locator('#supportDetail').isVisible(),true);
   assert.equal(await page.locator('#supportHistoryOpenDialogue').isVisible(),false);
   await historyMenu.click();
   await historyHeader.getByRole('button',{name:'Диалог',exact:true}).click();
   await page.locator('#supportLinkedDialog #chatText').waitFor();
   assert.equal(await page.locator('#supportLinkedDialog #chatText').isDisabled(),true);
   await page.locator('#supportCustomerClose').click();
   assert.equal(await historyMenu.evaluate(node=>node===document.activeElement),true);
   assert.equal(await page.locator('#supportTab-history').getAttribute('aria-selected'),'true');
   for(const [locale,labels] of [['az',['Lent','Müraciətlər','Tərtibatçı','Dialoq']],['en',['Activity','Tickets','Developer','Dialogue']],['ru',['Лента','Обращения','Разработчик','Диалог']]]){
     await page.evaluate(value=>tenantI18n.setLanguage(value),locale);
     await page.waitForFunction(label=>document.querySelector('#supportTab-developer')?.textContent===label,labels[2]);
     const actual=await page.locator('#supportTab-history,#supportOpenDialogue,#supportTab-activity,#supportTab-developer').allTextContents();
     assert.deepEqual(actual,labels);
     assert.equal(await page.locator('#supportDetailContent').evaluate(node=>node.scrollWidth<=node.clientWidth+1),true);
   }
   assert.deepEqual(problems,[]);
   await context.close();
  }
  console.log('PASS support card on desktop and mobile, linked dialogue header and company, period media, developer send, priority, expiry and read-only dialogue');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
