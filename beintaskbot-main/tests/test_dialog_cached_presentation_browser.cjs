/* Real cache and renderer; synthetic APIs only. No production reads or writes. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=process.env.DIALOG_PRESENTATION_DOCS?path.resolve(process.env.DIALOG_PRESENTATION_DOCS):path.resolve(__dirname,'../docs');
const tenant='00000000-0000-4000-8000-000000000101',channel='00000000-0000-4000-8000-000000000201';
const scope='a'.repeat(64),stamp=i=>new Date(Date.UTC(2026,10,1,12,i)).toISOString();
const thumbnail='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aWQAAAABJRU5ErkJggg==';
const dialog={provider:'connect',channel_id:channel,conversation_id:'1234567890-123456@g.us',lead_id:102,
  customer_name:'Synthetic group presentation',customer_kind:'group',channel_name:'Synthetic source',avatar_status:'available',
  state:'human',can_send:true,controls_allowed:true,available_actions:[],lifecycle_enabled:true,
  lifecycle:{revision:3,state:'accepted',operator_id:33,can_close:true},can_add_internal_comment:true};
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true,permissions:['dialogs']},
  capabilities:{modules:{dialogs:true},dialog_read_access_providers:['connect'],dialog_read_access_groups:true}};
const messages=Array.from({length:10},(_,n)=>{
  const i=n+1,outgoing=i%2===0;
  return {id:'m'+i,external_id:'connect:synthetic-'+i,provider_message_id:'provider-'+i,source:'connect',
    source_channel_id:channel,source_conversation_id:dialog.conversation_id,source_lead_id:102,
    direction:outgoing?'outgoing':'incoming',body:'Synthetic message '+i+' with enough words to wrap at mobile width.',
    message_type:'text',happened_at:stamp(i),created_at:stamp(i),media_thumbnail:thumbnail,
    media_url:'https://private.invalid/do-not-persist-'+i,can_send:true,
    wa_reaction_event:{token:'DO_NOT_PERSIST_REACTION_TOKEN'},
    author_type:outgoing?'operator':'participant',author_name:outgoing?'Synthetic Administrator':'Synthetic Customer',
    ...(outgoing?{crm_employee_author:true,delivery_state:'sent'}:{participant_jid:'994100000777@s.whatsapp.net',participant_phone:'+994100000777'})};
});
Object.assign(messages[3],{wa_reaction:'👍',wa_peer_reactions:[{emoji:'❤️',count:2}],wa_reaction_available:true});
Object.assign(messages[5],{wa_edited:true});
Object.assign(messages[7],{quoted_provider_message_id:'provider-7'});
Object.assign(messages[8],{message_type:'image',body:'Synthetic attachment',media_filename:'synthetic.png',media_size_bytes:68,
  media_version:'b'.repeat(64)});
Object.assign(messages[9],{message_deleted:true,body:''});
const freshPage={dialog,messages,next_before:'m1',independent_read_scope:scope,
  operator_events:[],
  operator_events_revision:3,internal_comments:[],shared_reminder_events:[],case_created_events:[]};
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aWQAAAABJRU5ErkJggg==','base64');
function gate(){let arrive,release;const waiting=new Promise(resolve=>arrive=resolve),held=new Promise(resolve=>release=resolve);return{waiting,release,block:async()=>{arrive();await held;}};}
async function observed(promise,label){let timer;try{return await Promise.race([promise,new Promise((_,reject)=>timer=setTimeout(()=>reject(Error(label)),7000))]);}finally{clearTimeout(timer);}}
const settled=page=>page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false'&&
  document.querySelector('[data-operator-dialog]')?.dataset.cacheProvisional!=='true'&&document.querySelector('#chatRows [data-message-id="m10"]'));
const frame=page=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
async function openApp(page){
  await page.goto('https://crm.test/app?view=dialogs');
  await page.locator('#operatorRows .operator-row').first().waitFor();
  await page.waitForFunction(()=>document.documentElement.dataset.chakraUi==='ready');
  await frame(page);
}
async function readStored(page){return page.evaluate(()=>new Promise((resolve,reject)=>{
  const request=indexedDB.open('beintaskbot-dialogs-online-v1');request.onerror=()=>reject(request.error);
  request.onsuccess=()=>{const db=request.result,tx=db.transaction('values'),read=tx.objectStore('values').getAll();
    read.onsuccess=()=>resolve(read.result.map(entry=>entry.value).find(value=>value?.independent_read_scope));
    tx.oncomplete=()=>db.close();};
}));}
async function presentation(page){return page.evaluate(()=>{
  const chat=document.querySelector('#chatRows'),r=node=>{const box=node.getBoundingClientRect();return{top:box.top,height:box.height,width:box.width};};
  return {messages:[...chat.querySelectorAll('article[data-message-id]')].map(article=>({
    id:article.dataset.messageId,author:article.querySelector('.operator-message-origin')?.textContent,
    reaction:article.querySelector('[data-whatsapp-reactions]')?.textContent||'',
    edited:!!article.querySelector('.operator-message-edited-status'),
    deleted:!!article.querySelector('[data-message-deleted]'),
    provider:article.dataset.providerMessageId||'',quote:article.querySelector('[data-quote-jump]')?.dataset.quoteJump||'',
    media:article.querySelector('.operator-media-card')?.dataset.mediaFilename||'',
    height:r(article).height
  })),history:r(chat),composer:r(document.querySelector('.operator-composer')),
    editor:r(document.querySelector('#chatText')),header:r(document.querySelector('#operatorConversationHeader')),
    avatar:!!document.querySelector('#operatorConversationHeader .operator-header-avatar img'),
    composerDetail:[...document.querySelectorAll('.operator-composer,.operator-composer > *, .operator-composer-actions > *')].map(node=>{
      const style=getComputedStyle(node);return{tag:node.tagName,id:node.id,cls:node.className,rect:r(node),
        style:Object.fromEntries(['display','boxSizing','height','borderTopWidth','borderBottomWidth','paddingTop','paddingBottom','marginTop','marginBottom','lineHeight','fontSize','gap'].map(name=>[name,style[name]])),
        focus:document.activeElement===node,hidden:node.hidden,disabled:node.disabled};}),
    photo:[...chat.querySelectorAll('[data-message-id="m9"] .operator-media-card, [data-message-id="m9"] .operator-media-card > *')].map(node=>({
      tag:node.tagName,attrs:[...node.attributes].filter(attribute=>!['src','srcset'].includes(attribute.name)).map(attribute=>[attribute.name,attribute.value]),
      height:r(node).height,display:getComputedStyle(node).display,text:node.textContent.slice(0,90)})),
    events:[...chat.querySelectorAll('[data-operator-timeline-event]')].map(el=>el.dataset.operatorTimelineEvent)};
});}
function verifyPresentation(preview,full,label){
  const fields=rows=>rows.map(({height,...row})=>row);
  assert.deepEqual(fields(preview.messages),fields(full.messages),label+': cached author/source/quotes/reactions/edited/media presentation must match history');
  for(let i=0;i<full.messages.length;i++)assert(Math.abs(preview.messages[i].height-full.messages[i].height)<2,
    label+': message '+full.messages[i].id+' changes height during promotion: '+preview.messages[i].height+' → '+full.messages[i].height);
  for(const item of ['composer','editor','header'])assert(Math.abs(preview[item].height-full[item].height)<2,
    label+': '+item+' height must be ready before history: '+preview[item].height+' → '+full[item].height+
      (item==='composer'?' '+JSON.stringify({preview:preview.composerDetail,full:full.composerDetail}):''));
  assert.equal(preview.avatar,full.avatar,label+': preview must retain the already-authorized avatar slot');
}
(async()=>{
  const browser=await chromium.launch({args:['--no-sandbox']});
  const page=await browser.newPage({viewport:{width:390,height:780}});
  await page.addInitScript(()=>{
    // Delay only the real attachment composer's IndexedDB setup, not the
    // dialog cache. This makes its normally brief mounting gap deterministic.
    let factory;
    Object.defineProperty(window,'createTenantVoiceStore',{configurable:true,get:()=>factory,set:original=>{
      factory=function(...args){const store=original.apply(this,args);
        if(args[1]==='media'){
          const ownerVersion=store.ownerVersion;
          store.ownerVersion=async(...params)=>{
            if(window.__mediaMountGate){window.__mediaMountBlocked=true;await window.__mediaMountGate;}
            return ownerVersion.apply(store,params);
          };
        }
        return store;
      };
    }});
  });
  let historyGate=null,accessGate=null,denied=false,historyCalls=0;
  const errors=[],mutations=[],previewMedia=[];page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const request=route.request(),{pathname:name}=new URL(request.url()),reply=(json,status=200)=>route.fulfill({json,status}).catch(()=>{});
    if(name==='/app')return route.fulfill({path:path.join(docs,'tenant-app.html')});
    if(name.startsWith('/assets/')){
      const filename=path.basename(name),file=filename==='tenant-operator-dialogs.js'&&process.env.DIALOG_PRESENTATION_SCRIPT
        ?path.resolve(process.env.DIALOG_PRESENTATION_SCRIPT):path.join(docs,filename);
      return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
    }
    if(name==='/api/platform/me')return reply(profile);
    if(name.endsWith('/dialogs/avatar'))return route.fulfill({contentType:'image/png',body:png});
    if(name==='/api/platform/crm/chat/attachment'){
      if(historyGate)previewMedia.push(name);
      return route.fulfill({contentType:'image/png',body:png,headers:{ETag:'"synthetic-photo"'}});
    }
    if(name.endsWith('/dialogs/read-access')){
      assert.deepEqual(request.postDataJSON().route,{provider:'connect',channel_id:channel,conversation_id:dialog.conversation_id,lead_id:102});
      if(accessGate)await accessGate.block();
      return denied?reply({error:'dialog_unavailable'},403):reply({scope,read_window_ms:15000});
    }
    if(name.endsWith('/dialogs/history')){historyCalls++;if(historyGate)await historyGate.block();return reply({success:true,result:freshPage});}
    if(name.endsWith('/dialogs/updates'))return reply({success:true,result:{revision:'1',selected_changed:false}});
    if(name.endsWith('/dialogs')&&request.method()==='GET')return reply({success:true,result:{dialogs:[dialog],channels:[],agents:[],next_offset:null,message_revision:'1'}});
    if(name.endsWith('/preferences'))return reply({success:true,result:{open:false}});
    if(historyGate&&request.method()!=='GET'&&!name.endsWith('/dialogs/read'))mutations.push(name);
    if(historyGate&&(/\/media(?:\/|$)/.test(name)||name==='/api/platform/crm/chat/attachment'))previewMedia.push(name);
    return reply({success:true,result:{}});
  });
  try{
    await openApp(page);
    await page.evaluate(route=>window.tenantOperator.openDialog(route,true),dialog);await settled(page);await frame(page);
    const full=await presentation(page);
    assert(full.messages[0].author.includes('Synthetic Customer'),'fixture must use actual enriched group authors');
    assert(full.messages[3].reaction.includes('👍')&&full.messages[5].edited&&full.messages[8].media==='synthetic.png'&&full.messages[9].deleted);
    let stored;
    for(let i=0;i<30;i++){stored=await readStored(page);if(stored)break;await page.waitForTimeout(30);}
    assert(stored,'first authorized page must reach IndexedDB');
    // A read proof alone does not authorize staff-only timeline or CRM context.
    for(const key of ['operator_events','internal_comments','shared_reminder_events','case_created_events'])
      assert.equal(Object.hasOwn(stored,key),false,key+' must not be restored under an independent message-read proof');
    for(const key of ['can_send','controls_allowed','available_actions','lifecycle','can_add_internal_comment'])
      assert.equal(Object.hasOwn(stored.dialog,key),false,key+' is not a cached display capability');
    for(const message of stored.messages)for(const key of ['media_url','can_send','wa_reaction_event','wa_reaction_available'])
      assert.equal(Object.hasOwn(message,key),false,key+' is not cached presentation data');
    await page.evaluate(()=>window.tenantOperator.closeDialog(false,true));
    const warm=gate();historyGate=warm;
    await page.evaluate(route=>void window.tenantOperator.openDialog(route,true),dialog);
    await observed(warm.waiting,'warm history request');await page.locator('#chatRows [data-message-id="m10"]').waitFor();
    await frame(page);
    let preview=await presentation(page);
    assert.equal(preview.events.length,0,'cached staff events stay withheld before fresh history');
    assert.equal(await page.locator('#sendChat').isDisabled(),true,'cached send is disabled');
    assert.equal(await page.locator('[data-operator-lifecycle]:enabled').count(),0,'cached lifecycle actions cannot execute');
    await page.locator('#chatText').fill('Draft during revalidation');
    await frame(page);
    await page.evaluate(()=>{
      const shell=document.querySelector('[data-operator-dialog]'),editor=document.querySelector('#chatText'),chat=document.querySelector('#chatRows');
      chat.scrollTop=80;
      const anchor=[...chat.querySelectorAll('article[data-message-id]')].find(node=>node.getBoundingClientRect().bottom>chat.getBoundingClientRect().top+1);
      if(chat.scrollHeight-chat.clientHeight-chat.scrollTop<32)throw Error('Fixture must read above the bottom');
      editor.focus({preventScroll:true});editor.setSelectionRange(6,12,'backward');
      window.__presentationNodes={shell,editor,chat,anchor,offset:anchor.getBoundingClientRect().top-chat.getBoundingClientRect().top};
    });
    preview=await presentation(page);
    historyGate=null;warm.release();await settled(page);await frame(page);
    const promoted=await presentation(page);
    const retained=await page.evaluate(()=>{
      const n=window.__presentationNodes;return{same:n.shell===document.querySelector('[data-operator-dialog]')&&n.editor===document.querySelector('#chatText')&&n.chat===document.querySelector('#chatRows')&&n.anchor===n.chat.querySelector('[data-message-id="'+n.anchor.dataset.messageId+'"]'),
        draft:n.editor.value,focus:document.activeElement===n.editor,selection:[n.editor.selectionStart,n.editor.selectionEnd,n.editor.selectionDirection],
        shift:Math.abs(n.anchor.getBoundingClientRect().top-n.chat.getBoundingClientRect().top-n.offset)};
    });
    if(process.env.DIALOG_PRESENTATION_DIAGNOSTIC==='1')console.log(JSON.stringify({storedMessageKeys:Object.keys(stored.messages[0]),storedDialogKeys:Object.keys(stored.dialog),warm:{full,preview,promoted,retained}},null,2));
    else verifyPresentation(preview,promoted,'warm memory');
    if(process.env.DIALOG_PRESENTATION_DIAGNOSTIC!=='1')assert.equal(stored.messages.filter(message=>message.media_thumbnail===thumbnail).length,10,
      'small inline thumbnails fit with all ten message records');
    assert.equal(retained.same,true,'promotion must keep mounted shell, editor, history, message');
    assert.equal(retained.draft,'Draft during revalidation');assert.equal(retained.focus,true);assert.deepEqual(retained.selection,[6,12,'backward']);
    if(process.env.DIALOG_PRESENTATION_DIAGNOSTIC!=='1')assert(retained.shift<2,'promotion must retain the reading anchor, observed '+retained.shift);
    // New document: memory proofs are gone, while the real IndexedDB snapshot remains.
    await openApp(page);
    const disk=gate(),proof=gate();historyGate=disk;accessGate=proof;
    await page.evaluate(route=>void window.tenantOperator.openDialog(route,true),dialog);
    await observed(proof.waiting,'fresh-document read proof');await observed(disk.waiting,'fresh-document history');
    assert.equal(await page.locator('#chatRows [data-message-id]').count(),0,'IndexedDB does not bypass a fresh authorization');
    accessGate=null;proof.release();await page.locator('#chatRows [data-message-id="m10"]').waitFor();await frame(page);
    // Compare the same unloaded photo presentation. Loading a newly visible
    // media file is a separate background transition, covered by media tests.
    await page.locator('#chatRows').evaluate(chat=>{chat.scrollTop=80;});await frame(page);
    assert.equal(await page.locator('#chatRows').evaluate(chat=>
      chat.querySelector('[data-message-id="m9"]').getBoundingClientRect().top>=chat.getBoundingClientRect().bottom),true,
      'the photo must be below the reading viewport while comparing cached and full markup');
    const diskPreview=await presentation(page);
    assert.equal(diskPreview.events.length,0,'disk snapshot cannot reveal staff timeline');
    assert.equal(await page.locator('#sendChat').isDisabled(),true);
    assert.equal(await page.locator('[data-operator-lifecycle]:enabled').count(),0);
    await page.evaluate(()=>{window.__mediaMountGate=new Promise(resolve=>window.__releaseMediaMount=resolve);});
    freshPage.operator_events=[{id:'synthetic-start',kind:'start',at:stamp(0),employee_name:'Synthetic Administrator'}];
    historyGate=null;disk.release();await settled(page);await frame(page);
    await page.waitForFunction(()=>window.__mediaMountBlocked===true);
    const diskFull=await presentation(page);
    assert.deepEqual(diskFull.events,['synthetic-start'],'staff timeline may appear after fresh history');
    if(process.env.DIALOG_PRESENTATION_DIAGNOSTIC==='1')console.log(JSON.stringify({disk:{preview:diskPreview,full:diskFull}},null,2));
    else verifyPresentation(diskPreview,diskFull,'IndexedDB document restore');
    await page.evaluate(()=>{window.__releaseMediaMount();window.__mediaMountGate=null;});
    await page.waitForFunction(()=>{const plus=document.getElementById('operatorMediaAdd');return plus&&!plus.hasAttribute('data-dialog-preview-control');});await frame(page);
    const mountedHeight=await page.locator('.operator-composer').evaluate(node=>node.getBoundingClientRect().height);
    if(process.env.DIALOG_PRESENTATION_DIAGNOSTIC!=='1')assert(Math.abs(mountedHeight-diskFull.composer.height)<2,
      'late attachment composer setup cannot move the chat: '+diskFull.composer.height+' → '+mountedHeight);
    // Thumbnail growth may not evict the warm text snapshot or remove its ten messages.
    for(const message of messages)message.media_thumbnail='data:image/png;base64,'+'A'.repeat(4000);
    await page.evaluate(route=>window.tenantOperator.openDialog(route,true),dialog);await settled(page);
    let budget;
    for(let i=0;i<30;i++){budget=await readStored(page);if(budget?.messages.every(message=>!message.media_thumbnail))break;await page.waitForTimeout(30);}
    assert.equal(budget.messages.length,10,'thumbnail budget does not truncate the ten-message window');
    assert.equal(budget.messages.some(message=>message.media_thumbnail),false,'oversize thumbnails are discarded before text');
    assert(JSON.stringify(budget).length*2+256<=65536,'display DTO stays within the existing memory budget');
    const inMemory=await page.evaluate(({tenant,channel,conversation_id})=>{
      const key='independent-history-v1:'+JSON.stringify([tenant,'33',{provider:'connect',channel_id:channel,conversation_id,lead_id:102}]);
      return !!window.tenantDialogOnlineCache.peek('page',key,tenant,33)?.rows;
    },{tenant,channel,conversation_id:dialog.conversation_id});
    assert.equal(inMemory,true,'bounded display DTO remains synchronously available in memory');
    // No schema migration: an already installed client may still have the old DTO.
    await page.evaluate(()=>new Promise((resolve,reject)=>{
      const request=indexedDB.open('beintaskbot-dialogs-online-v1');request.onerror=()=>reject(request.error);
      request.onsuccess=()=>{const db=request.result,tx=db.transaction('values','readwrite'),store=tx.objectStore('values'),cursor=store.openCursor();
        cursor.onsuccess=()=>{const row=cursor.result;if(!row)return;const value=row.value.value;
          if(value?.independent_read_scope){
            const {provider,channel_id,conversation_id,lead_id,customer_name,customer_kind}=value.dialog;
            row.update({...row.value,value:{independent_read_scope:value.independent_read_scope,
              operator_events:[{id:'cached-privileged-event',kind:'start',at:'2026-11-01T12:00:00Z',employee_name:'CACHED_PRIVILEGED_CONTEXT'}],
              dialog:{provider,channel_id,conversation_id,lead_id,customer_name,customer_kind,can_send:true,
                lifecycle_enabled:true,lifecycle:{revision:999,state:'closed',can_start:true},
                company_binding:{company_name:'CACHED_PRIVILEGED_CONTEXT'}},
              messages:value.messages.map(({id,external_id,direction,body,message_type,happened_at,created_at,author_name,message_deleted},index)=>
                ({id,external_id,direction,body,message_type,happened_at,created_at,...(index?{author_name}:{sending_number:'+994100000000'}),message_deleted}))}});
          }row.continue();};tx.oncomplete=()=>{db.close();resolve();};tx.onerror=()=>reject(tx.error);};
    }));
    await openApp(page);
    const legacy=gate();historyGate=legacy;
    await page.evaluate(route=>void window.tenantOperator.openDialog(route,true),dialog);
    await observed(legacy.waiting,'legacy DTO history');await page.locator('#chatRows [data-message-id="m10"]').waitFor();
    const oldAuthors=await page.locator('#chatRows .operator-message-origin').allTextContents();
    if(process.env.DIALOG_PRESENTATION_DIAGNOSTIC==='1')console.log(JSON.stringify({legacyAuthors:oldAuthors}));
    else{
      const sender=await page.evaluate(()=>({ru:'Отправитель',az:'Göndərən',en:'Sender'})[window.tenantI18n.language]);
      assert.deepEqual(oldAuthors,messages.map((message,index)=>index?message.author_name:sender),'legacy author_name or neutral sender must not turn into a fake system event');
    }
    assert.equal(await page.locator('[data-operator-timeline-event="cached-privileged-event"]').count(),0,'old unsafe cache context is sanitized on read');
    assert.equal((await page.locator('#operatorConversationPane').textContent()).includes('CACHED_PRIVILEGED_CONTEXT'),false);
    assert.equal(await page.locator('#sendChat').isDisabled(),true);
    assert.equal(await page.locator('[data-operator-lifecycle]:enabled').count(),0);
    historyGate=null;legacy.release();await settled(page);
    // A denial still fences both the disk preview and a late successful history.
    await openApp(page);
    denied=true;const rejected=gate();historyGate=rejected;
    const rejectedOpen=page.evaluate(route=>window.tenantOperator.openDialog(route,true),dialog);
    await observed(rejected.waiting,'denied route history');
    assert.equal(await rejectedOpen,false,'denied open must finish without waiting for history');
    assert.equal(await page.locator('#chatRows [data-message-id]').count(),0,'denied proof never reveals a disk preview');
    const late=page.waitForResponse(response=>new URL(response.url()).pathname.endsWith('/dialogs/history'));
    historyGate=null;rejected.release();await (await late).finished();await frame(page);
    assert.equal(await page.locator('#chatRows [data-message-id]').count(),0,'late history cannot resurrect a denied cached route');
    assert.deepEqual(errors,[]);assert.deepEqual(mutations,[],'cache preview never initiates mutations');
    assert.deepEqual(previewMedia,[],'cache preview never hydrates private media before fresh history');
    console.log((process.env.DIALOG_PRESENTATION_DIAGNOSTIC==='1'?'DIAGNOSTIC':'PASS')+' 390px cached presentation: authors, sources, reactions, edits, quotes, media, stable shell, fresh proof, legacy DTO, denial and restricted context; history calls '+historyCalls);
  }finally{historyGate?.release();accessGate?.release();await page.close();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
