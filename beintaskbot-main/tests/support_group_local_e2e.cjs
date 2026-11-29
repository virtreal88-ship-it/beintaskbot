// Local HTTP/store/signed-webhook integration only; providers and AI are synthetic.
const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
(async()=>{
 const {GROUP_E2E_ORIGIN:origin,GROUP_E2E_CASE:ticket,GROUP_E2E_OLD_CONSULT:oldConsult,GROUP_E2E_IMAGE:image,GROUP_E2E_IMAGE2:image2}=process.env;
 assert.ok(origin&&ticket&&oldConsult&&image&&image2);
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',headless:true,args:['--no-sandbox']});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}}),writes=[];
  page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname.startsWith('/api/'))writes.push(new URL(request.url()).pathname);});
  async function openLegacyConsultation(){
   await page.locator('#supportTab-developer').click();
   await page.evaluate(async id=>{
    const panel=document.getElementById('supportPanel-developer'),host=document.createElement('div');
    panel.append(host);
    const [profile,response]=await Promise.all([
      fetch('/api/platform/me').then(r=>r.json()),
      fetch('/api/platform/ai/support-tickets/'+encodeURIComponent(id)).then(r=>r.json())
    ]);
    const {ticket,messages,capabilities}=response.result;
    tenantCaseConsultations.mount({host,member:profile.member,
      ticket:{...ticket,support_update_allowed:capabilities.update!==false},
      getMessages:()=>messages,isCurrent:()=>host.isConnected});
   },ticket);
  }
  await page.goto(origin+'/app');await page.locator('[data-support-id="'+ticket+'"]').click();
  const caseDeveloper=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/'+ticket+'/developer'));
  await openLegacyConsultation();
  const caseDeveloperResponse=await caseDeveloper;
  assert.equal(caseDeveloperResponse.status(),200,await caseDeveloperResponse.text());
  assert.equal(await page.locator('#supportDeveloperText').inputValue(),'Internet is down','the original case description is an unsent draft');
  assert.equal(writes.length,0,'opening the case and the legacy controller does not send');
  await page.locator('[data-consult-id="'+oldConsult+'"]').waitFor();
  async function sendImage(id,summary){
   await page.locator('#supportTab-developer').click();await page.locator('#consultCreate').click();const form=page.locator('#caseDeveloperForm');await form.waitFor();assert.equal(await form.locator('#consultRecipient').count(),1);
   assert.equal(await form.locator('#consultReason').inputValue(),'','a follow-up never reuses an earlier remote access code');
   await form.locator('#consultReason').fill(summary);await form.locator('.case-consult-materials > summary').click();assert.equal(await form.locator('#caseConsultFirst,#caseConsultLast').count(),0);assert.equal(await form.locator('[data-case-media-check]').count(),0,'attachments follow the selected fragment automatically');
   assert.equal(await form.locator('#caseConsultRecipientConfirm').count(),0);assert.equal(await form.locator('#caseConsultSend').isDisabled(),false);
   const dispatchResponse=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/dispatch'));
   await form.locator('#caseConsultSend').evaluate(button=>{button.click();button.click();});const response=await dispatchResponse,result=await response.json();assert.equal(response.status(),200,JSON.stringify(result));assert.equal(result.result?.state,'pending',JSON.stringify(result));
   await page.locator('#consultRows').getByText(/принял запрос в очередь/).last().waitFor();assert.equal(await page.locator('.developer-chat-composer').count(),0,'queue receipt prevents follow-up until confirmed');
   return page.locator('[data-consult-id]').filter({has:page.locator('.developer-chat-outgoing p').filter({hasText:summary})});
  }
  const first=await sendImage(image,'50 → 49,9992');
  const earlyReply=await page.request.post(origin+'/simulate/reply');assert.equal(earlyReply.status(),200);assert.equal((await earlyReply.json()).linked_replies,0,'unconfirmed provider receipt cannot bind the reply');
  await page.locator('#supportConsultations .support-heading').getByRole('button',{name:'Обновить',exact:true}).click();assert.equal(await page.locator('[data-consultation-reply]').count(),0);
  const receipt=await page.request.post(origin+'/simulate/receipt');assert.equal(receipt.status(),200);const confirmed=await receipt.json();assert.equal(confirmed.state,'sent');assert.equal(confirmed.reconciled,1,'signed provider receipt recovers the earlier signed reply once');
  await page.locator('#supportConsultations .support-heading').getByRole('button',{name:'Обновить',exact:true}).click();await first.getByText(/We are investigating/).waitFor();
  const draftResponse=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/draft'));
  await first.getByRole('button',{name:'Подготовить AI-черновик клиенту',exact:true}).click();const draft=await draftResponse,draftResult=await draft.json();assert.equal(draft.status(),200,JSON.stringify(draftResult));assert.equal(draftResult.result?.customer_message_sent,false);await first.getByText('We are checking.',{exact:true}).waitFor();
  assert.equal((await page.request.post(origin+'/simulate/client-attachment')).status(),200);
  await page.reload();await page.locator('#supportTicketTitle').waitFor();assert.equal(new URL(page.url()).searchParams.get('support_ticket_id'),ticket,'reload restores the exact case');
  await openLegacyConsultation();await page.getByText('We are checking.',{exact:true}).waitFor();
  await page.locator('#supportTab-history').click();
  const detailUrl=origin+'/api/platform/ai/support-tickets/'+ticket;
  const [frozen,period]=await Promise.all([detailUrl,detailUrl+'?card_history=1'].map(async url=>{
   const response=await page.request.get(url);assert.equal(response.status(),200);return (await response.json()).result.messages;
  }));
  assert.equal(frozen.some(row=>row.id===image2),false,'new attachments do not expand frozen consultation evidence');
  assert.equal(period.some(row=>row.id===image),true,'case history includes the attachment received during the accepted interval');
  assert.equal(period.some(row=>row.id===image2),false,'case history excludes attachments received after creation');
  await page.locator('#supportTab-developer').click();const composer=page.locator('.developer-chat-composer');await composer.locator('textarea').fill('Customer provided a new image.');const followupResponse=page.waitForResponse(response=>response.request().method()==='POST'&&new URL(response.url()).pathname.endsWith('/messages'));await composer.locator('button[type=submit]').click();assert.equal((await followupResponse).status(),200);const second=first;
  const secondEarly=await page.request.post(origin+'/simulate/reply');assert.equal(secondEarly.status(),200);assert.equal((await secondEarly.json()).linked_replies,1,'second pending request cannot bind before its own receipt');
  const secondReceipt=await page.request.post(origin+'/simulate/receipt');assert.equal(secondReceipt.status(),200);assert.equal((await secondReceipt.json()).state,'sent');
  await page.locator('#supportConsultations .support-heading').getByRole('button',{name:'Обновить',exact:true}).click();await second.getByText(/We are investigating/).last().waitFor();await page.getByText('We are checking.',{exact:true}).waitFor();
  assert.equal(writes.filter(path=>path.endsWith('/dispatch')).length,1,'one initial dispatch');assert.equal(writes.filter(path=>path.endsWith('/messages')).length,1,'one explicit chat follow-up');assert.equal(writes.filter(path=>path.endsWith('/draft')).length,1,'one explicit private AI draft');assert.equal(writes.filter(path=>path==='/api/platform/ai/dialog-consultations').length,1);
  assert.equal(writes.some(path=>/crm\/chat\/send|dialogs\/send|internal-consultations/.test(path)),false,'no automatic customer send or obsolete transport');
  console.log('PASS: Chromium/local HTTP/SQL: two bounded group queue sends, signed receipts/replies, one explicit unsent draft, fresh follow-up file.');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
