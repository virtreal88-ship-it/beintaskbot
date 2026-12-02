/* CRM is lazy in the dialogue panel; records and explicit group phone links stay route-safe. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const root=path.resolve(__dirname,'..'),docs=path.join(root,'docs');
const html=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
const tenant='00000000-0000-0000-0000-000000000101',channel='00000000-0000-0000-0000-000000000201';
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||undefined,args:['--no-sandbox']});
 try{
  for(const width of [360,1440]){
   const page=await browser.newPage({viewport:{width,height:820},hasTouch:width<900}),errors=[];
   page.on('pageerror',error=>errors.push(error.stack));
   await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:html}):route.abort());
   await page.goto('https://crm.test/app?view=dialogs');
   await page.evaluate(({tenant,channel})=>{
    document.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.id==='view-dialogs'));
    Object.defineProperty(document,'hidden',{get:()=>true});
    const profile={member:{tenant_id:tenant,telegram_id:33,role:'operator',permissions:['dialogs','customers','deals','tasks'],active:true},capabilities:{modules:{dialogs:true},dialog_company_binding:false}};
    window.tenantProfileSnapshot=profile;
    const direct={provider:'connect',lead_id:41,channel_id:channel,conversation_id:'994501234567@s.whatsapp.net',customer_kind:'contact',phone:'+994501234567',customer_name:'Test client',channel_name:'WhatsApp',can_send:false,available_actions:[]};
    const group={provider:'connect',lead_id:42,channel_id:channel,conversation_id:'120000000000000001@g.us',conversation_kind:'group',customer_kind:'group',customer_name:'Test group',channel_name:'WhatsApp group',can_send:false,available_actions:[]};
   window.crmFixtures={direct,group,created:false,crmCalls:[],posts:[],opens:[],latencies:[],delay:160};
    window.tenantContactsBridge={openEntity:(kind,id)=>window.crmFixtures.opens.push([kind,String(id)]),openLegacyDeal:id=>window.crmFixtures.opens.push(['kommo',String(id)])};
    window.tenantContactsDirectory={openNative:id=>window.crmFixtures.opens.push(['contact',String(id)])};
    const ok=result=>({ok:true,status:200,json:async()=>({success:true,result})});
    window.fetch=async(target,options={})=>{
     const url=new URL(target,location.href),path=url.pathname,method=options.method||'GET',body=options.body?JSON.parse(options.body):null;
     if(path==='/api/platform/me')return {ok:true,json:async()=>profile};
     if(path==='/api/platform/ai/dialogs')return ok({dialogs:[window.crmFixtures.direct],channels:[],agents:[],next_offset:null});
     if(path.endsWith('/dialogs/history')){
      const route=url.searchParams.get('conversation_id')===group.conversation_id?group:direct;
      return ok({dialog:route,messages:[{id:'message-1',direction:'incoming',body:'The chat remains available'}],next_before:null});
     }
     if(path.endsWith('/dialogs/crm-relations')){
      const started=performance.now();
      window.crmFixtures.crmCalls.push({conversation_id:url.searchParams.get('conversation_id'),lookup_phone:url.searchParams.get('lookup_phone')||''});
      if(window.crmFixtures.delay)await new Promise(resolve=>setTimeout(resolve,window.crmFixtures.delay));
      window.crmFixtures.latencies.push(performance.now()-started);
      if(url.searchParams.has('lookup_phone'))return ok({contacts:[],matching_contacts:[],deals:[],tasks:[],dialogs:[],phone:'+994501234567',company:{id:'',name:''},contact_binding:false,contact_can_edit:true,source_errors:{}});
      if(url.searchParams.get('conversation_id')===group.conversation_id){
       return ok(window.crmFixtures.created?{contacts:[{id:'contact-new',display_name:'Group customer',phone:'+994501234567',source:'Beintaskbot',selected:true}],matching_contacts:[{id:'contact-new',display_name:'Group customer',phone:'+994501234567'}],deals:[],tasks:[],dialogs:[],phone:'+994501234567',company:{id:'',name:''},contact_binding:true,contact_can_edit:true,source_errors:{}}:{contacts:[],matching_contacts:[],deals:[],tasks:[],dialogs:[],phone:'',company:{id:'',name:''},contact_binding:false,contact_can_edit:true,source_errors:{}});
      }
      return ok({contacts:[{id:'contact-1',display_name:'Test client',phone:'+994501234567',source:'Beintaskbot',selected:true}],deals:[{id:'deal-1',title:'Order Alpha',stage_name:'Qualified',responsible_name:'Deal owner',source:'Beintaskbot',relation:'contact'}],tasks:[{id:'task-1',title:'Call customer',status:'open',due_at:'2026-12-01T12:00:00Z',responsible_name:'Task owner',source:'Beintaskbot'}],dialogs:[{provider:'connect',lead_id:42,channel_id:channel,conversation_id:group.conversation_id,customer_name:'Test group',customer_phone:'+994501234567',assignee_name:'Chat owner',channel_name:'WhatsApp group',relation:'company'}],company:{id:'company-1',name:'Example company'},contact_binding:true,contact_can_edit:false,source_errors:{Kommo:'The source is temporarily unavailable.'}});
     }
     if(path.endsWith('/dialogs/crm-contact')&&method==='POST'){
      window.crmFixtures.posts.push(body);window.crmFixtures.created=true;return ok({contact_id:'contact-new',phone:'+994501234567',created:true});
     }
     return ok({});
    };
   },{tenant,channel});
   for(const file of ['tenant-operator-i18n.js','tenant-dialog-company.js','tenant-dialogue-crm-panel.js','tenant-operator-dialogs.js'])await page.addScriptTag({path:path.join(docs,file)});
   await page.evaluate(async()=>{
    tenantI18n.setLanguage('en');let started=performance.now();await tenantOperator.refresh();window.crmFixtures.listOpenMs=performance.now()-started;
    started=performance.now();await tenantOperator.openDialog(window.crmFixtures.direct);window.crmFixtures.chatOpenMs=performance.now()-started;
   });
   assert.equal(await page.locator('#chatRows').getByText('The chat remains available').count(),1,'chat opens before any CRM request');
   assert.deepEqual(await page.evaluate(()=>window.crmFixtures.crmCalls),[],'opening list/chat does not request CRM relationships');
   const toggle=page.locator('#operatorCompanyPanelOpen');await toggle.waitFor();assert(await toggle.isVisible(),'CRM panel is available when company binding capability is absent');
   await toggle.click();const panel=page.locator('#operatorCompanyPanel');await panel.waitFor();
   const tabs=panel.getByRole('tab');assert.deepEqual(await tabs.allTextContents(),['Main','Tasks','Modules','Payments','CRM']);
   const crmTab=panel.getByRole('tab',{name:'CRM'});await crmTab.click();
   await page.waitForFunction(()=>window.crmFixtures.crmCalls.length===1);
   await panel.locator('.operator-dialog-crm-open').filter({hasText:'Order Alpha'}).waitFor();
   assert.equal(await panel.locator('.operator-dialog-crm-errors').innerText(),'Kommo: The source is temporarily unavailable.');
   const crmBody=panel.locator('#operatorCompanyView-crm [data-company-section-body]');
   assert.match(await crmBody.innerText(),/Contacts[\s\S]*Test client[\s\S]*Beintaskbot[\s\S]*Deals[\s\S]*Order Alpha[\s\S]*Tasks[\s\S]*Call customer/);
   assert.match(await crmBody.innerText(),/Qualified[\s\S]*Deal owner[\s\S]*Task owner[\s\S]*Chat owner/);
   assert.equal(await panel.locator('[data-crm-contact-form]').count(),0,'a bound client is read-only');
   await page.evaluate(()=>{const original=tenantOperator.openDialog;crmFixtures.realOpenDialog=original;tenantOperator.openDialog=route=>{crmFixtures.opens.push(['dialog',route.conversation_id]);return Promise.resolve(true);};});
   await panel.locator('.operator-dialog-crm-open').filter({hasText:'Test client'}).click();
   await panel.locator('.operator-dialog-crm-open').filter({hasText:'Order Alpha'}).click();
   await panel.locator('.operator-dialog-crm-open').filter({hasText:'Call customer'}).click();
   await panel.locator('.operator-dialog-crm-open').filter({hasText:'Test group'}).click();
   assert.deepEqual(await page.evaluate(()=>window.crmFixtures.opens),[['contact','contact-1'],['deal','deal-1'],['task','task-1'],['dialog','120000000000000001@g.us']]);
   await page.evaluate(async()=>{window.crmFixtures.delay=0;await window.crmFixtures.realOpenDialog(window.crmFixtures.group,true);});
   await page.locator('#operatorCompanyPanelOpen').click();
   const groupTab=panel.getByRole('tab',{name:'CRM'});await groupTab.click();
   const contactForm=panel.locator('[data-crm-contact-form]');await contactForm.waitFor();
   assert.match(await contactForm.innerText(),/Customer contact/);
   const phone=contactForm.locator('input[type=tel]');await phone.fill('+994 50 123 45 67');await contactForm.getByRole('button',{name:'Find contact'}).click();
   const name=contactForm.locator('[data-new-contact-name]');await name.waitFor();await name.fill('Group customer');
   await contactForm.getByRole('button',{name:'Create and link contact'}).click();
   await page.waitForFunction(()=>window.crmFixtures.posts.length===1);
   const posted=await page.evaluate(()=>window.crmFixtures.posts[0]);
   assert.equal(posted.provider,'connect');assert.equal(posted.conversation_id,'120000000000000001@g.us');assert.equal(posted.phone,'+994 50 123 45 67');
   assert.equal(await page.evaluate(()=>tenantOperator.currentDialog.conversation_id),'120000000000000001@g.us','the client phone never changes the group message address');
   assert.deepEqual(errors,[]);
   const timing=await page.evaluate(()=>window.crmFixtures);
   assert(timing.crmCalls.length>=2,'CRM data is loaded when its tab is opened and when the user searches or saves a contact');
   console.log(`  ${width}px: list ${timing.listOpenMs.toFixed(1)}ms, chat ${timing.chatOpenMs.toFixed(1)}ms; CRM read ${timing.latencies.map(value=>value.toFixed(1)).join('/')}ms`);
   await page.close();
  }
  console.log('PASS Chromium 360/1440: lazy CRM reads, partial-source failure, existing record navigation and separate group customer phone');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
