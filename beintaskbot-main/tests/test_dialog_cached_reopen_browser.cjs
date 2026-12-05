/* Cached dialog reopen behavior with synthetic CRM APIs only. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.resolve(__dirname,'../docs'),tenant='00000000-0000-4000-8000-000000000101';
const profile={success:true,member:{tenant_id:tenant,telegram_id:33,role:'owner',active:true,permissions:['dialogs']},capabilities:{modules:{tasks:true,dialogs:true},dialog_reply_templates:true,dialog_company_binding:true}};
const sharedConversation='994100000777@s.whatsapp.net';
const dialogs=[
  {suffix:'01',channel_id:'00000000-0000-4000-8000-000000000201',conversation_id:sharedConversation,lead_id:101,customer_name:'Synthetic Shared 01',channel_name:'WhatsApp 01'},
  {suffix:'02',channel_id:'00000000-0000-4000-8000-000000000202',conversation_id:'994100000778@s.whatsapp.net',lead_id:102,customer_name:'Synthetic A02',channel_name:'WhatsApp 02'},
  ...Array.from({length:19},(_,index)=>{const suffix=String.fromCharCode(66+index);return{suffix,channel_id:`00000000-0000-4000-8000-0000000002${String(index+3).padStart(2,'0')}`,conversation_id:`994100000${String(780+index)}@s.whatsapp.net`,lead_id:103+index,customer_name:`Synthetic ${suffix}`,channel_name:`Source ${suffix}`};})
].map(row=>({...row,provider:'connect',customer_kind:'contact',state:'human',can_send:true,controls_allowed:true,available_actions:[],last_message_id:`${row.suffix}-50`,last_message_direction:'outgoing'}));
const historyByChannel=new Map(dialogs.map(row=>[row.channel_id,0]));
const crypto=require('node:crypto');
let referencedRows=0;
const leaseTest=process.env.DIALOG_LEASE_TEST==='1';
if(leaseTest)dialogs[2].conversation_id=dialogs[1].conversation_id;
if(process.env.DIALOG_DISK_TEST==='1')Object.assign(dialogs[0],{
  lifecycle_enabled:true,lifecycle:{revision:1,state:'accepted',can_close:true,can_dismiss:true},
});
const leaseServer=leaseTest||process.env.DIALOG_DISK_TEST==='1'||process.env.DIALOG_SYNC_TEST==='1'||process.env.DIALOG_HISTORY_BENCH==='1';
function pageResponse(route,payload,field){
  const headers=route.request().headers();
  if(headers['x-dialog-cache']!=='1')return route.fulfill({json:payload});
  const known=(headers['x-dialog-rows']||'').split(',');
  const records=payload.result[field],hashes=records.map(row=>crypto.createHash('sha256').update(JSON.stringify(row)).digest('hex').slice(0,32));
  const rows=records.map((row,i)=>{const index=known.indexOf(hashes[i]);if(index<0)return row;referencedRows++;return index;});
  const context={...payload.result};delete context[field];
  const contextHash=crypto.createHash('sha256').update(JSON.stringify(context)).digest('hex').slice(0,32);
  const reuse=headers['x-dialog-context']===contextHash;
  const latest=field==='messages'&&new URL(route.request().url()).searchParams.get('compact_history')==='1'&&!new URL(route.request().url()).searchParams.has('before');
  return route.fulfill({json:{...payload,result:{...(reuse?{}:context),[field]:rows},cache_page:{field,hashes,context:contextHash,reuse_context:reuse,...(leaseServer&&field==='dialogs'?{online_only:true}:{}),...(leaseServer&&latest?{read_window_ms:15000}:{})}}});
}
function gate(){let arrived,release;const waiting=new Promise(resolve=>arrived=resolve),held=new Promise(resolve=>release=resolve);return{waiting,release,hold:async()=>{arrived();await held;}};}
function history(row,query,count=50){
  const all=Array.from({length:count},(_,index)=>({id:`${row.suffix}-${index+1}`,direction:index>=50||index%2?'incoming':'outgoing',body:`Synthetic ${row.suffix} message ${index+1}`,message_type:'text',created_at:new Date(Date.UTC(2026,10,1,0,index)).toISOString()}));
  if(row.channel_id===dialogs[0].channel_id)all[49]={id:'01-media-row',external_id:'synthetic-media-01',direction:'incoming',body:'Synthetic 01 message 50',message_type:'image',source:'connect',source_lead_id:row.lead_id,source_channel_id:row.channel_id,source_conversation_id:row.conversation_id,media_version:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',media_filename:'cached-01.png',media_size_bytes:68};
  const limit=query?.get('compact_history')==='1'?10:50,before=query?.get('before'),end=before?all.findIndex(m=>m.id===before):all.length;
  const messages=all.slice(Math.max(0,end-limit),end);
  return{success:true,result:{dialog:{...row},messages,next_before:end>limit?String(messages[0].id):null}};
}
function keyFor(url){const channel=new URL(url).searchParams.get('channel_id');return dialogs.find(row=>row.channel_id===channel);}
function percentile(values,p){const sorted=[...values].sort((a,b)=>a-b);return sorted[Math.min(sorted.length-1,Math.ceil(p*sorted.length)-1)]||0;}
(async()=>{
  const browser=await chromium.launch({args:['--no-sandbox']});
  let historyGate=null;
  try{
    const syncMobile=process.env.DIALOG_SYNC_MOBILE==='1';
    const context=await browser.newContext({viewport:syncMobile?{width:390,height:780}:{width:1280,height:840}}),page=await context.newPage();
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    const baseAssets=new Map(),baseline=process.env.DIALOG_BENCH_BASE;
    if(baseline){
      assert.match(baseline,/^[a-f0-9]{40}$/);assert.equal(process.env.DIALOG_HISTORY_BENCH,'1');
      for(const name of ['tenant-app.html','tenant-operator-dialogs.js','tenant-chat-attachments.js','tenant-request-coordinator.js','tenant-chakra-ui.js','tenant-horizontal-scroll.js','tenant-dialog-consultations.js']){
        baseAssets.set(name,require('node:child_process').execFileSync('git',['show',baseline+':beintaskbot-main/docs/'+name],{maxBuffer:8000000}));
      }
    }
    let deniedChannel='',transientFailures=0,sendCalls=0,attachmentRequests=0,mediaDownloads=0,mediaValidations=0;
    const syncTest=process.env.DIALOG_SYNC_TEST==='1',events=new (require('node:events').EventEmitter)();
    let head=50;
    await page.route('**/*',async route=>{
      const url=new URL(route.request().url()),name=url.pathname;
      const fulfill=(data,status=200)=>route.fulfill({status,json:data});
      if(name==='/app')return route.fulfill({contentType:'text/html',body:baseAssets.get('tenant-app.html')||fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8')});
      if(name.startsWith('/assets/')&&baseAssets.has(path.basename(name)))return route.fulfill({contentType:'application/javascript',body:baseAssets.get(path.basename(name))});
      if(name.startsWith('/assets/')){const file=path.join(docs,path.basename(name));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
      if(name==='/api/platform/me')return fulfill(profile);
      if(name.endsWith('/chat/attachment')){
        attachmentRequests++;
        if(route.request().headers()['if-none-match']==='"fixture-image-v1"'){
          if(deniedChannel===dialogs[0].channel_id)return fulfill({success:false},403);
          mediaValidations++;return route.fulfill({status:304,headers:{etag:'"fixture-image-v1"'}});
        }
        if(url.searchParams.has('cache_only'))return route.fulfill({status:204,body:''});
        mediaDownloads++;
        const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jboAAAAAASUVORK5CYII=','base64');
        return route.fulfill({status:200,headers:{etag:'"fixture-image-v1"','content-type':'image/png','content-length':String(png.length),'content-disposition':'inline; filename="synthetic.png"'},body:png});
      }
      if(name.endsWith('/dialogs/company-panel/preferences'))return fulfill({success:true,result:{open:false}});
      if(syncTest&&name.endsWith('/dialogs/updates')){
        if(url.searchParams.get('revision')===String(head))await new Promise(resolve=>{
          const finish=()=>{clearTimeout(timeout);events.off('commit',finish);resolve();};
          const timeout=setTimeout(finish,1500);events.once('commit',finish);
        });
        return fulfill({success:true,result:{revision:String(head),selected_changed:true,selected_latest:false}});
      }
      if(name.endsWith('/dialog-company'))return fulfill({success:true,binding:null});
      if(name.endsWith('/reply-templates'))return fulfill({success:true,result:{available:false,templates:[]}});
      if(name.endsWith('/dialogs/history')){
        const row=keyFor(route.request().url());if(!row)return fulfill({success:false,error:'unknown synthetic dialog'},404);
        historyByChannel.set(row.channel_id,(historyByChannel.get(row.channel_id)||0)+1);
        const currentGate=historyGate&&historyGate.channel_id===row.channel_id?historyGate.gate:null;
        if(currentGate){if(!historyGate.persistent)historyGate=null;await currentGate.hold();}
        if(deniedChannel===row.channel_id)return fulfill({success:false,error:'Synthetic access denied',scope_verified:true},403);
        if(transientFailures&&row.channel_id===dialogs[2].channel_id){transientFailures--;return fulfill({success:false,error:'Synthetic temporary failure'},503);}
        return pageResponse(route,history(row,url.searchParams,syncTest&&row===dialogs[1]?head:50),'messages');
      }
      if(/\/messages\/send$/.test(name)||/\/dialogs\/send$/.test(name)){sendCalls++;return fulfill({success:true});}
      if(name.endsWith('/dialogs')){
        const offset=Number(url.searchParams.get('offset'))||0;
        const rows=syncTest?dialogs.slice(offset,offset+10):dialogs;
        const next=syncTest&&offset+rows.length<dialogs.length?offset+rows.length:null;
        return pageResponse(route,{success:true,result:{dialogs:rows,channels:[],agents:[],next_offset:next,
          ...(syncTest?{message_revision:String(head)}:{})}},'dialogs');
      }
      return fulfill({success:true,result:{}});
    });
    await page.goto('https://crm.test/app?view=dialogs');
    const rowFor=row=>page.locator('#operatorRows .operator-row').filter({hasText:row.customer_name}).first(),clickRow=row=>rowFor(row).evaluate(el=>{window.__cacheClickAt=performance.now();el.onclick?.();});
    const openRoute=row=>page.evaluate(route=>{window.__cacheClickAt=performance.now();void window.tenantOperator.openDialog(route,true);},row);
    const waitForFull=row=>page.waitForFunction(({name,text})=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false'&&document.querySelector('#operatorConversationHeader')?.textContent.includes(name)&&document.querySelector('#chatRows')?.textContent.includes(text)&&document.querySelector('#chatText'),{name:row.customer_name,text:`Synthetic ${row.suffix} message 50`},{timeout:8000});
    const openAndWait=async row=>{
      await rowFor(row).waitFor({state:'visible'});
      await openRoute(row);await waitForFull(row);
    };

    if(leaseTest){
      const a=dialogs[1],b=dialogs[2],last='Synthetic 02 message 50';
      const settled=()=>page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
      const visible=()=>page.locator('#chatRows').filter({hasText:last}).count();
      await rowFor(a).waitFor();
      await openAndWait(a);await settled();
      await openAndWait(a);await settled();
      const slowRenewal=gate();
      historyGate={channel_id:a.channel_id,gate:slowRenewal};
      const expiring=[];
      await page.exposeFunction('recordUnexpectedReadExpiry',reason=>expiring.push(reason));
      await page.evaluate(()=>{
        window.__slowRenewalComposer=document.querySelector('#chatText');
        document.addEventListener('tenant-dialog-read-window-ended',event=>{
          if(event.detail?.reason==='expired')void window.recordUnexpectedReadExpiry('expired');
        });
      });
      await Promise.race([slowRenewal.waiting,new Promise((_,reject)=>setTimeout(()=>reject(Error('Refresh did not leave time for a slow history response')),10000))]);
      await new Promise(resolve=>setTimeout(resolve,5500));
      assert.equal(await visible(),1,'a slow authorized refresh must not blank the open chat');
      assert.equal(await page.evaluate(()=>window.__slowRenewalComposer===document.querySelector('#chatText')),true,
        'background renewal must keep the same composer');
      slowRenewal.release();
      await waitForFull(a);
      assert.deepEqual(expiring,[],'no access-expiry event during a valid slow response');
      const otherNumber=gate();historyGate={channel_id:b.channel_id,gate:otherNumber};
      await openRoute(b);await otherNumber.waiting;
      assert.equal(await visible(),0,'same WhatsApp client on a different source cannot use this grant');
      assert.equal(await page.locator('#chatRows .operator-message').count(),0);
      otherNumber.release();await settled();
      const returning=gate();historyGate={channel_id:a.channel_id,gate:returning};
      await openRoute(a);await returning.waiting;
      assert.equal(await visible(),1,'warm legacy return shows the prior receipt immediately');
      assert.equal(await page.locator('#chatRows article[data-message-id]').count(),10);
      await page.evaluate(()=>{
        const shell=document.querySelector('[data-operator-dialog]'),editor=document.getElementById('chatText');
        editor.focus();editor.value='Legacy warm draft';editor.setSelectionRange(7,7);
        editor.dispatchEvent(new Event('input',{bubbles:true}));
        window.__legacyWarm={shell,editor,rows:document.getElementById('chatRows'),
          newest:document.querySelector('#chatRows article[data-message-id]:last-of-type')};
      });
      assert.equal(await page.locator('#sendChat').isDisabled(),true);
      returning.release();await waitForFull(a);
      assert.deepEqual(await page.evaluate(()=>{
        const prior=window.__legacyWarm,editor=document.getElementById('chatText');
        return [prior.shell===document.querySelector('[data-operator-dialog]'),prior.editor===editor,
          prior.rows===document.getElementById('chatRows'),prior.newest.isConnected,editor.value,
          document.activeElement===editor,editor.selectionStart];
      }),[true,true,true,true,'Legacy warm draft',true,7],'authorized late history updates the mounted chat in place');
      await openAndWait(b);
      const held=gate();historyGate={channel_id:a.channel_id,gate:held,persistent:true};
      await openRoute(a);await held.waiting;
      assert.equal(await visible(),1,'valid server grant restored the exact history before the response');
      assert.equal(await page.locator('#chatRows .operator-message').count(),10);
      await page.waitForFunction(text=>!document.querySelector('#chatRows')?.textContent.includes(text),last,{timeout:17000});
      historyGate=null;held.release();await waitForFull(a);
      for(const count of [20,30]){
        await page.locator('#operatorEarlier').click();
        await page.waitForFunction(count=>document.querySelectorAll('#chatRows article[data-message-id]').length===count,count);
      }
      await page.evaluate(id=>{
        const chat=document.getElementById('chatRows'),row=chat.querySelector('[data-message-id="'+id+'"]');
        chat.scrollTop+=row.getBoundingClientRect().top-chat.getBoundingClientRect().top-25;
      },a.suffix+'-27');
      const {id:readingId,offset:readingOffset}=await page.locator('#chatRows').evaluate(chat=>new Promise(resolve=>
        requestAnimationFrame(()=>requestAnimationFrame(()=>{
          const top=chat.getBoundingClientRect().top;
          const row=[...chat.querySelectorAll('article[data-message-id]')].find(node=>node.getBoundingClientRect().bottom>top+1);
          resolve({id:row.dataset.messageId,offset:row.getBoundingClientRect().top-top});
        }))));
      const assertReadingWindow=async()=>{
        const restored=await page.evaluate(id=>{
          const chat=document.getElementById('chatRows'),row=chat.querySelector('[data-message-id="'+id+'"]');
          return {count:chat.querySelectorAll('article[data-message-id]').length,
            offset:row?row.getBoundingClientRect().top-chat.getBoundingClientRect().top:null};
        },readingId);
        assert.equal(restored.count,30,'reauthorization restores the same loaded pages');
        assert(restored.offset!==null&&Math.abs(restored.offset-readingOffset)<2,
          `reauthorization keeps the visible message in place (expected ${readingOffset}, observed ${restored.offset})`);
      };
      const renewal=gate();historyGate={channel_id:a.channel_id,gate:renewal,persistent:true};
      await renewal.waiting;
      await page.waitForFunction(text=>!document.querySelector('#chatRows')?.textContent.includes(text),last,{timeout:17000});
      historyGate=null;renewal.release();await waitForFull(a);await assertReadingWindow();
      await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,value:false});window.dispatchEvent(new Event('offline'));});
      assert.equal(await visible(),0,'offline hides the granted history');
      const reconnect=gate();historyGate={channel_id:a.channel_id,gate:reconnect,persistent:true};
      await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,value:true});window.dispatchEvent(new Event('online'));});
      await Promise.race([reconnect.waiting,new Promise((_,reject)=>setTimeout(()=>reject(Error('Reconnect did not reauthorize')),6000))]);
      assert.equal(await visible(),0,'reconnect must wait for a new server confirmation');
      historyGate=null;reconnect.release();await waitForFull(a);await assertReadingWindow();
      await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));});
      assert.equal(await visible(),0,'a sleeping tab drops its transcript');
      const wake=gate();historyGate={channel_id:a.channel_id,gate:wake,persistent:true};
      await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:false});document.dispatchEvent(new Event('visibilitychange'));});
      await Promise.race([wake.waiting,new Promise((_,reject)=>setTimeout(()=>reject(Error('Resume did not reauthorize')),6000))]);
      assert.equal(await visible(),0,'wake waits for authorization even inside the old window');
      historyGate=null;wake.release();await waitForFull(a);await assertReadingWindow();
      await openAndWait(b);await settled();
      const denial=gate();historyGate={channel_id:a.channel_id,gate:denial};deniedChannel=a.channel_id;
      await openRoute(a);await denial.waiting;assert.equal(await visible(),1);denial.release();
      await page.waitForFunction(text=>!document.querySelector('#chatRows')?.textContent.includes(text),last);
      await page.evaluate(()=>window.tenantDialogOnlineCache.flushed());
      const remaining=await page.evaluate(channel=>new Promise((resolve,reject)=>{
        const db=indexedDB.open('beintaskbot-dialogs-online-v1');
        db.onsuccess=()=>{
          const tx=db.result.transaction('keys'),read=tx.objectStore('keys').getAllKeys();
          read.onsuccess=()=>resolve(read.result.filter(id=>String(id).includes(channel)));
          tx.oncomplete=()=>db.result.close();
        };
        db.onerror=()=>reject(db.error);
      }),a.channel_id);
      assert.deepEqual(remaining,[],'403 purges the revoked history from IndexedDB');
      assert.equal(sendCalls,0);assert.deepEqual(errors,[]);
      console.log('15s read grant: warm transcript, expiry, offline, fresh reconnect and 403 verified');return;
    }
    if(syncTest){
      const selected=dialogs[1];
      selected.lifecycle_enabled=true;
      selected.lifecycle={revision:1,state:'accepted',operator_id:33,can_close:true};
      await page.locator('#operatorMore').click();
      const extraRow=rowFor(dialogs[15]);
      await extraRow.waitFor();
      await openAndWait(selected);
      const cdp=await context.newCDPSession(page);await cdp.send('Emulation.setCPUThrottlingRate',{rate:6});
      const samples=[];
      const commit=n=>{
        head+=n;selected.last_message_id=selected.suffix+'-'+head;
        selected.last_message_direction='incoming';selected.last_message_preview='Synthetic '+selected.suffix+' message '+head;
        const at=Date.now();events.emit('commit');return at;
      };
      const visible=async()=> (await page.waitForFunction(({id,last})=>{
        return document.querySelector('#chatRows [data-message-id="'+id+'"]')&&
          document.querySelector('#operatorRows')?.textContent.includes(last)?Date.now():false;
      },{id:selected.last_message_id,last:selected.last_message_preview},{timeout:15000})).jsonValue();
      const history=page.locator('#chatRows');
      for(const oldest of [31,21]){
        await page.locator('#operatorEarlier').click();
        await history.locator('[data-message-id="'+selected.suffix+'-'+oldest+'"]').waitFor();
      }
      const readingMessage=selected.suffix+'-25';
      const position=()=>page.evaluate(id=>{
        const chat=document.getElementById('chatRows'),message=chat?.querySelector('[data-message-id="'+id+'"]');
        return message?{offset:message.getBoundingClientRect().top-chat.getBoundingClientRect().top,
          gap:chat.scrollHeight-chat.scrollTop-chat.clientHeight}:null;
      },readingMessage);
      await page.evaluate(id=>{
        const chat=document.getElementById('chatRows'),message=chat.querySelector('[data-message-id="'+id+'"]');
        chat.scrollTop+=message.getBoundingClientRect().top-chat.getBoundingClientRect().top-24;
      },readingMessage);
      const readingPosition=await position();
      assert(readingPosition.gap>100,'the test is reading an older page');
      commit(1);await visible();
      await page.locator('#operatorNewMessages').waitFor();
      assert.equal(await extraRow.count(),1,'a live list update keeps the already loaded page');
      assert(Math.abs((await position()).offset-readingPosition.offset)<2,'an incremental update keeps the same message at the same position');
      // A change to dialog controls forces the full render path while reading.
      await history.evaluate(chat=>{window.readingHistoryBeforeRefresh=chat;});
      selected.lifecycle={...selected.lifecycle,revision:2,can_dismiss:true};
      commit(1);await visible();
      await page.waitForFunction(()=>document.getElementById('chatRows')!==window.readingHistoryBeforeRefresh);
      const afterRedraw=await position();
      assert(afterRedraw&&Math.abs(afterRedraw.offset-readingPosition.offset)<2,'a permission-checked redraw restores the older visible message');
      await page.locator('#operatorNewMessages').click();
      await page.waitForFunction(()=>{
        const chat=document.getElementById('chatRows');return chat.scrollHeight-chat.scrollTop-chat.clientHeight<28;
      });
      for(let i=0;i<20;i++){const at=commit(1);samples.push(await visible()-at);}
      for(const gap of [19,111]){
        await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,value:false});window.dispatchEvent(new Event('offline'));});
        const old=head;commit(gap);
        await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,value:true});window.dispatchEvent(new Event('online'));});
        await visible();
        await page.waitForFunction(id=>document.querySelector('#chatRows [data-message-id="'+id+'"]'),selected.suffix+'-'+(old+1),{timeout:45000});
        const ids=await page.locator('#chatRows [data-message-id]').evaluateAll(nodes=>nodes.map(node=>node.dataset.messageId));
        for(let i=old+1;i<=head;i++)assert.equal(ids.filter(id=>id===selected.suffix+'-'+i).length,1);
      }
      assert.equal(sendCalls,0);assert.deepEqual(errors,[]);
      console.log(JSON.stringify({fixture:'synthetic commit to history and list',cpu:'6x',samples:20,p50_ms:percentile(samples,.5),p90_ms:percentile(samples,.9),reconnected_batches:[19,111]}));return;
    }
    if(process.env.DIALOG_DISK_TEST==='1'){
      await clickRow(dialogs[0]);
      await waitForFull(dialogs[0]);
      const preview=page.locator('#chatRows [data-chat-attachment] [data-media-preview]');
      await preview.waitFor();assert.equal(mediaDownloads,1);
      const reauthorize=gate();
      historyGate={channel_id:dialogs[0].channel_id,gate:reauthorize};
      await page.addInitScript(name=>{
        function frame(){
          const rows=document.querySelectorAll('#chatRows article.operator-message');
          if(rows.length===10){
            window.__firstRestoredFrame={
              named:document.querySelector('#operatorConversationHeader').textContent.includes(name),
              preview:!!rows[0].closest('[data-cache-provisional="true"]'),
              controls:[...document.querySelectorAll('#operatorActiveLifecycleActions [data-operator-lifecycle]')]
                .map(button=>[button.dataset.operatorLifecycle,button.disabled]),
            };
          }else requestAnimationFrame(frame);
        }
        requestAnimationFrame(frame);
      },dialogs[0].customer_name);
      await page.reload();
      await reauthorize.waiting;
      assert.equal(await page.locator('#chatRows .operator-message').count(),0,'F5 waits for fresh route authorization');
      reauthorize.release();
      await waitForFull(dialogs[0]);await preview.waitFor();
      assert.deepEqual(await page.evaluate(()=>window.__firstRestoredFrame),
        {named:true,preview:true,controls:[['dismiss',true],['close',true]]},
        'F5 paints the verified title, ten saved rows and guarded actions together');
      assert.equal(await page.locator('#operatorActiveLifecycleActions [data-operator-lifecycle=close]').isEnabled(),true);
      assert.equal(mediaDownloads,1,'reload transferred no media bytes');
      assert.ok(mediaValidations>0,'server verified current file access after reload');
      assert.ok(referencedRows>=10,'disk history survived reload');
      const checks=mediaValidations,download=page.waitForEvent('download');
      await page.locator('#chatRows [data-media-download]').first().evaluate(button=>button.click());
      assert.equal((await download).suggestedFilename(),'synthetic.png');
      assert.equal(mediaValidations,checks+1,'manual download rechecks its own route');
      assert.equal(mediaDownloads,1,'download reuses the authorized full-size file');
      deniedChannel=dialogs[0].channel_id;
      await openAndWait(dialogs[1]);await openRoute(dialogs[0]);
      await page.locator('#operatorChatError').filter({hasText:'Synthetic access denied'}).waitFor();
      assert.equal(await page.locator('#chatRows').count(),0,'no disk history exposed after denial');
      await page.evaluate(async()=>{
        document.dispatchEvent(new CustomEvent('tenant-auth-invalid'));
        await window.tenantDialogOnlineCache.flushed();
        const db=await new Promise(resolve=>{const r=indexedDB.open('beintaskbot-dialogs-online-v1');r.onsuccess=()=>resolve(r.result);});
        const values=await new Promise(resolve=>{const r=db.transaction('values').objectStore('values').count();r.onsuccess=()=>resolve(r.result);});
        db.close();if(values!==0)throw Error('Logout left stored messages or blobs');
      });
      assert.deepEqual(errors,[]);console.log('PASS: full reload, disk history, media 304, source denial and logout purge');return;
    }
    if(process.env.DIALOG_HISTORY_BENCH==='1'){
      const instrument=()=>page.evaluate(()=>{
        const original=window.fetch;
        window.fetch=async function(url,...args){
          const start=performance.now(),result=await original.call(this,url,...args);
          if(String(url).includes('/dialogs/history?'))window.__historyTiming={start,end:performance.now()};
          return result;
        };
      });
      await instrument();
      const cdp=await context.newCDPSession(page);await cdp.send('Emulation.setCPUThrottlingRate',{rate:6});
      for(const row of dialogs.slice(1,6))await openAndWait(row);
      const samples=[],handlers=[],requestStart=[],responseEnd=[],afterAuth=[],headers=[],historyReads=[...historyByChannel.values()].reduce((sum,n)=>sum+n,0);
      const initialRefs=referencedRows;
      const trace=process.env.DIALOG_CLICK_TRACE?[]:null;
      if(trace){
        cdp.on('Tracing.dataCollected',event=>trace.push(...event.value));
        await cdp.send('Tracing.start',{categories:'devtools.timeline,blink.user_timing,v8.execute'});
      }
      if(process.env.DIALOG_CPU_PROFILE){await cdp.send('Profiler.enable');await cdp.send('Profiler.start');}
      for(let i=0;i<30;i++){
        const row=dialogs[1+(i%5)];
        if(process.env.DIALOG_RELOAD_BENCH==='1'){
          await page.reload();await rowFor(row).waitFor();await instrument();
        }
        await page.evaluate(route=>{
          window.__clickSample=new Promise((resolve,reject)=>document.addEventListener('click',()=>{
          const start=performance.now(),last='Synthetic '+route.suffix+' message 50';
          performance.mark('dialog-bench-click');
          let headerAt,handler;
          document.addEventListener('click',()=>{handler=performance.now()-start;},{once:true});
          const frame=()=>{
            const chat=document.getElementById('chatRows');
            const header=document.getElementById('operatorConversationHeader').textContent.includes(route.customer_name);
            if(header&&headerAt===undefined)headerAt=performance.now()-start;
            if(chat?.querySelectorAll('.operator-message').length>=10&&chat.textContent.includes(last)&&header){
              const req=window.__historyTiming;
              const end=performance.now();
              performance.mark('dialog-bench-visible');
              resolve([end-start,req?.start>=start?req.start-start:null,req?.start>=start?req.end-start:null,headerAt,req?.start>=start?end-req.end:null,handler]);
            }else if(performance.now()-start>15000)reject(Error('Timed out waiting for ten messages'));
            else requestAnimationFrame(frame);
          };
          requestAnimationFrame(frame);
          },{capture:true,once:true}));
        },row);
        await rowFor(row).click();
        const sample=await page.evaluate(()=>new Promise((resolve,reject)=>{
          const timer=setTimeout(()=>reject(Error('No visible frame after the list click')),20000);
          window.__clickSample.then(result=>{clearTimeout(timer);resolve(result);},error=>{clearTimeout(timer);reject(error);});
        }));
        samples.push(sample[0]);headers.push(sample[3]);handlers.push(sample[5]);
        if(sample[1]!==null)requestStart.push(sample[1]);
        if(sample[2]!==null)responseEnd.push(sample[2]);
        if(sample[4]!==null)afterAuth.push(sample[4]);
        await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
      }
      if(!baseline)assert(referencedRows-initialRefs>=300,'all ten authorized rows restored on each warm reopening');
      if(!baseline)assert(await page.locator('#operatorCompanyPanelResize').count()<=1,'rebuilding the sidebar must dispose its previous resize handle');
      if(trace){
        const complete=new Promise(resolve=>cdp.once('Tracing.tracingComplete',resolve));
        await cdp.send('Tracing.end');await complete;
        const starts=trace.filter(e=>e.name==='dialog-bench-click').sort((a,b)=>a.ts-b.ts);
        const ends=trace.filter(e=>e.name==='dialog-bench-visible').sort((a,b)=>a.ts-b.ts);
        const total=new Map();
        for(let i=0;i<starts.length;i++)for(const e of trace){
          if(e.pid!==starts[i].pid||e.tid!==starts[i].tid||!e.dur)continue;
          const us=Math.min(e.ts+e.dur,ends[i].ts)-Math.max(e.ts,starts[i].ts);
          if(us<=0)continue;
          const data=e.args?.data;
          const label=e.name+(data?.url?' '+data.url.split('/').pop().slice(0,48)+':'+data.lineNumber:'');
          total.set(label,(total.get(label)||0)+us/1000);
        }
        console.log('Mean traced milliseconds inside click-to-history (nested events overlap):',[...total].sort((a,b)=>b[1]-a[1]).slice(0,22).map(([key,value])=>[key,Math.round(value/starts.length)]));
      }
      console.log('Click handler p90:',percentile(handlers,.9),'ms; frames before a response:',30-responseEnd.length);
      if(process.env.DIALOG_CPU_PROFILE){
        const {profile}=await cdp.send('Profiler.stop');
        const parents=new Map(profile.nodes.flatMap(n=>(n.children||[]).map(id=>[id,n])));
        console.log(JSON.stringify(profile.nodes.sort((a,b)=>b.hitCount-a.hitCount).slice(0,20).map(n=>[n.callFrame.functionName,n.callFrame.url.split('/').pop(),n.callFrame.lineNumber+1,n.hitCount,parents.get(n.id)?.callFrame.functionName,n.positionTicks?.sort((a,b)=>b.ticks-a.ticks).slice(0,3)])));
      }
      console.log(JSON.stringify({transitions:30,reload:process.env.DIALOG_RELOAD_BENCH==='1',cpu:'6x',fixture:'local API, no injected delay',p50_ms:percentile(samples,.5),p90_ms:percentile(samples,.9),request_start_p90:requestStart.length?percentile(requestStart,.9):null,response_end_p90:responseEnd.length?percentile(responseEnd,.9):null,header_p90:percentile(headers,.9),validated_to_frame_p90:afterAuth.length?percentile(afterAuth,.9):null,history_requests:[...historyByChannel.values()].reduce((sum,n)=>sum+n,0)-historyReads,references:referencedRows-initialRefs}));
      return;
    }
    // Cold open must expose a writable composer immediately and retain its DOM node.
    const coldGate=gate();historyGate={channel_id:dialogs[0].channel_id,gate:coldGate};
    await clickRow(dialogs[0]);await Promise.race([coldGate.waiting,new Promise((_,reject)=>setTimeout(()=>reject(new Error('cold history request not observed')),8000))]);
    const coldInput=page.locator('#chatText');await coldInput.waitFor({timeout:5000});
    assert.equal(await coldInput.isEnabled(),true,'cold-open composer is writable before the history API responds');
    await coldInput.fill('cold draft');await coldInput.evaluate(el=>{el.setSelectionRange(4,4);window.coldComposer=el;});
    coldGate.release();await page.waitForFunction(()=>document.querySelector('#chatRows')?.textContent.includes('Synthetic 01 message 50'));assert.equal(await page.locator('#chatRows .operator-message').count(),10,'compact first page contains exactly ten messages');assert.equal(await page.locator('#chatRows').textContent().then(text=>text.includes('Synthetic 01 message 41')),true,'first page starts with the latest ten-message window');assert.equal(await page.locator('#chatRows').textContent().then(text=>text.includes('Synthetic 01 message 40')),false,'older messages remain for pagination');
    assert.equal(await coldInput.evaluate(el=>el===window.coldComposer),true,'cold-open refresh preserves the same textarea node');
    assert.equal(await coldInput.inputValue(),'cold draft');
    assert.equal(await coldInput.evaluate(el=>el.selectionStart),4);

    for(const row of dialogs.slice(1))await openAndWait(row);

    // Returning to a warm chat shows the animated loading shell, never a truncated preview, while a 2-second API request is held.
    const delayed=gate();historyGate={channel_id:dialogs[0].channel_id,gate:delayed};
    await openRoute(dialogs[1]);await page.waitForFunction(()=>document.querySelector('#chatRows')?.textContent.includes('Synthetic 02 message 50'),undefined,{timeout:8000});await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false',undefined,{timeout:8000});
    await page.evaluate(leadId=>document.dispatchEvent(new CustomEvent('tenant-chat-history-reset',{detail:{lead_id:leadId,dropCache:true}})),dialogs[0].lead_id);
    await page.evaluate(({tenant,row})=>sessionStorage.setItem(`tenant.operator.scroll.${tenant}.33.connect.${row.channel_id}.${row.conversation_id}`,'0'),{tenant,row:dialogs[0]});
    const requestsBeforeDelayed=historyByChannel.get(dialogs[0].channel_id),mediaRequestsBeforeDelayed=attachmentRequests;
    const autoPhoto=page.waitForResponse(response=>{const url=new URL(response.url());return url.pathname.endsWith('/chat/attachment')&&(url.searchParams.has('auto_preview')||response.status()===304);},{timeout:8000});
    await openRoute(dialogs[0]);await page.waitForFunction(()=>document.querySelector('#operatorConversationHeader')?.textContent.includes('Synthetic Shared 01'),undefined,{timeout:5000});await Promise.race([delayed.waiting,new Promise((_,reject)=>setTimeout(()=>reject(new Error('delayed history request not observed')),8000))]);
    assert.equal(historyByChannel.get(dialogs[0].channel_id),requestsBeforeDelayed+1,'one history request is issued for one warm reopen');
    const loading=page.locator('.operator-dialog-loading');await loading.waitFor();
    assert.equal(await page.locator('#chatRows').count(),0,'truncated cached messages are not flashed before the full API response');assert.equal(await loading.locator('.operator-dialog-skeleton-line').count(),5,'animated loading skeleton remains visible');
    await page.waitForTimeout(50);
    assert.equal(attachmentRequests,mediaRequestsBeforeDelayed,'skeleton state does not start attachment downloads before full history arrives');
    assert.equal(await page.locator('#operatorConversationContent').getAttribute('aria-busy'),'true','loading shell remains visible while the history request is held');
    assert.equal(await page.locator('#operatorConversationHeader').textContent().then(text=>text.includes('Synthetic Shared 01')),true);
    assert.equal(await page.locator('#operatorConversationHeader').textContent().then(text=>text.includes('WhatsApp 01')),true,'source is visible in the header');
    assert.equal(await page.locator('#chatRows').count(),0,'history is withheld until the authoritative API page arrives');assert.equal(await page.evaluate(({tenant,row})=>sessionStorage.getItem(`tenant.operator.scroll.${tenant}.33.connect.${row.channel_id}.${row.conversation_id}`),{tenant,row:dialogs[0]}),null,'stale first-message scroll offset is discarded');assert.notEqual(await loading.locator('.operator-dialog-skeleton-line').first().evaluate(el=>getComputedStyle(el,'::after').animationDuration),'0s','loading shimmer animation remains enabled');
    assert.equal(await page.locator('#chatText').isEnabled(),true,'draft input is enabled while access is being checked');
    assert.equal(await page.locator('#operatorConversationContent #sendChat').isDisabled(),true,'sending stays disabled until the fresh response');
    assert.equal(await page.locator('.operator-dialog-skeleton-label').count(),1,'loading shell explains that full history is being fetched');
    assert.equal(await page.locator('.operator-dialog-refresh-shimmer').count(),0,'loading shell uses the animated skeleton lines');
    const previewInput=page.locator('#chatText');
    await previewInput.fill('typed while checking');await previewInput.evaluate(el=>{el.setSelectionRange(7,7);window.cachedComposer=el;});
    await page.waitForTimeout(2050);
    console.log('DELAYED_API_MOCK delay_ms=2050 truncated_preview_visible=false loading_skeleton_visible=true composer_editable=true send_disabled_until_fresh_permission=true');
    assert.equal(await page.locator('.operator-dialog-loading').count(),1,'animated loading shell remains visible during the delayed request');assert.equal(await page.locator('#chatRows').count(),0,'no shortened history is shown while waiting');
    delayed.release();await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
    assert.equal(await page.locator('#chatRows .operator-message').count(),10,'the complete first page contains ten messages');
    // Sample a presented frame, after the browser has delivered initial media resize notifications.
    const bottomGap=await page.locator('#chatRows').evaluate(el=>new Promise(resolve=>requestAnimationFrame(()=>
      requestAnimationFrame(()=>resolve(el.scrollHeight-el.clientHeight-el.scrollTop)))));
    assert.ok(bottomGap<=2,`full history opens on the latest messages (bottom gap ${bottomGap}px)`);
    const visibleAttachment=page.locator('#chatRows [data-chat-attachment]').first();
    await visibleAttachment.waitFor({timeout:5000});await visibleAttachment.scrollIntoViewIfNeeded();
    await autoPhoto;await visibleAttachment.locator('[data-media-preview]').waitFor({timeout:5000});
    assert.equal(attachmentRequests>mediaRequestsBeforeDelayed,true,'visible attachment loads through its separate endpoint after normal history render');
    assert.equal(await previewInput.evaluate(el=>el===window.cachedComposer),true,'the textarea node remains mounted after refresh');
    assert.equal(await previewInput.inputValue(),'typed while checking');
    assert.equal(await previewInput.evaluate(el=>el.selectionStart),7,'caret is restored');
    assert.equal(await page.locator('#operatorConversationContent #sendChat').isDisabled(),false,'fresh response enables sending when authorized');
    assert.equal(sendCalls,0,'typing while the permission check is pending does not send later');

    // A distinct source keeps its own route and history.
    await openAndWait(dialogs[1]);
    assert.equal(await page.locator('#operatorConversationHeader').textContent().then(text=>text.includes('WhatsApp 02')),true);
    assert.equal(await page.locator('#chatRows').textContent().then(text=>text.includes('Synthetic 02 message 50')),true);

    // Measure 20 unique warm transitions under 6x CPU slowdown. Hold each API response until first paint.
    const cdp=await context.newCDPSession(page);await cdp.send('Emulation.setCPUThrottlingRate',{rate:6});
    await openAndWait(dialogs[0]);
    const samples=[],heldGates=[];let metricHistoryRequests=0;
    for(let index=0;index<20;index++){
      const next=dialogs[index+1];
      const requestGate=gate();historyGate={channel_id:next.channel_id,gate:requestGate};
      const requestsBefore=historyByChannel.get(next.channel_id)||0;
      const paint=page.evaluate(route=>new Promise(resolve=>{
        const content=document.querySelector('#operatorConversationContent'),key=`connect:${route.channel_id}:${route.conversation_id}:${route.lead_id}`,started=performance.now();let settled=false;
        const observer=new MutationObserver(()=>check());
        const check=()=>{const shell=content?.querySelector('.operator-dialog-loading');if(settled||shell?.dataset.dialogKey!==key||!shell.querySelector('#chatText'))return;settled=true;const dom=performance.now()-started;observer.disconnect();requestAnimationFrame(()=>resolve({dom,frame:performance.now()-started}));};
        observer.observe(content,{childList:true,subtree:true});void window.tenantOperator.openDialog(route,true);check();
      }),next);
      await Promise.race([requestGate.waiting,new Promise((_,reject)=>setTimeout(()=>reject(new Error(`history request ${index+1} not observed`)),8000))]);
      assert.equal(historyByChannel.get(next.channel_id),requestsBefore+1,`warm reopen ${index+1} makes exactly one history request`);
      metricHistoryRequests++;
      const elapsed=await paint;samples.push(elapsed);heldGates.push(requestGate);
    }
    heldGates.forEach(requestGate=>requestGate.release());await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
    const median=percentile(samples.map(sample=>sample.frame),.5),p90=percentile(samples.map(sample=>sample.frame),.9),domP90=percentile(samples.map(sample=>sample.dom),.9);
    console.log(`CACHE_METRICS transitions=${samples.length} cpu=6x median_ms=${median.toFixed(1)} p90_ms=${p90.toFixed(1)} dom_p90_ms=${domP90.toFixed(1)} cached_previews_shown=0 loading_shells=20 history_requests=${metricHistoryRequests} api_held_until_paint=true`);
    assert.equal(samples.length,20);
    assert(p90<=100,`warm-cache click-to-first-frame p90 ${p90.toFixed(1)}ms exceeded 100ms`);

    // A late response from the first A open cannot overwrite the current B route after A → B → A-like switching.
    const staleGate=gate();historyGate={channel_id:dialogs[0].channel_id,gate:staleGate};
    await openRoute(dialogs[0]);await Promise.race([staleGate.waiting,new Promise((_,reject)=>setTimeout(()=>reject(new Error('stale history request not observed')),8000))]);
    await openRoute(dialogs[1]);await page.waitForFunction(()=>document.querySelector('#operatorConversationHeader')?.textContent.includes('Synthetic A02')&&document.querySelector('#chatRows')?.textContent.includes('Synthetic 02 message 50'));
    await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
    staleGate.release();await page.waitForTimeout(50);
    assert.equal(await page.locator('#operatorConversationHeader').textContent().then(text=>text.includes('Synthetic A02')),true,'a late history response cannot replace the selected route');
    assert.equal(await page.locator('#chatRows').textContent().then(text=>text.includes('Synthetic 02 message 50')),true,'late history cannot replace the current messages');

    // A revoked route exposes no cached messages; reopening after a transient failure retries the full history.
    const syntheticBMessage=`Synthetic ${dialogs[2].suffix} message 50`,syntheticCMessage=`Synthetic ${dialogs[3].suffix} message 50`;
    deniedChannel=dialogs[0].channel_id;await openAndWait(dialogs[2]);
    const deniedGate=gate();historyGate={channel_id:dialogs[0].channel_id,gate:deniedGate};
    await openRoute(dialogs[2]);await page.waitForFunction(text=>document.querySelector('#chatRows')?.textContent.includes(text),syntheticBMessage);
    await openRoute(dialogs[0]);await deniedGate.waiting;await page.locator('.operator-dialog-loading').waitFor();assert.equal(await page.locator('#chatRows').count(),0,'denied routes never expose cached message content');deniedGate.release();
    await page.locator('#operatorChatError').filter({hasText:'Synthetic access denied'}).waitFor();
    assert.equal(await page.locator('#operatorConversationContent').textContent().then(text=>text.includes('Synthetic 01 message 50')),false,'revoked cached history is removed');
    deniedChannel='';
    await openAndWait(dialogs[2]);transientFailures=1;
    await openRoute(dialogs[3]);await page.waitForFunction(text=>document.querySelector('#chatRows')?.textContent.includes(text),syntheticCMessage);
    await openRoute(dialogs[2]);await page.waitForFunction(()=>document.querySelector('#operatorChatError')?.textContent.includes('Synthetic temporary failure'));
    assert.equal(await page.locator('#chatRows').count(),0,'failed refresh does not leave a shortened cached transcript visible');
    await openRoute(dialogs[2]);await page.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
    assert.equal(await page.locator('#chatRows').textContent().then(text=>text.includes(syntheticBMessage)),true,'reopening retries the full history request');
    assert.deepEqual(errors,[]);
    console.log('PASS: cached and cold reopen, composer identity/caret, source isolation, delayed API, access revoke, transient retry.');

    // Mobile viewport checks the same mounted composer and retained draft/focus during refresh.
    const mobile=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2});
    mobile.on('pageerror',error=>errors.push(error.message));
    await mobile.route('**/*',async route=>{
      const url=new URL(route.request().url()),name=url.pathname;
      const fulfill=(data,status=200)=>route.fulfill({status,json:data});
      if(name==='/app')return route.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8')});
      if(name.startsWith('/assets/')){const file=path.join(docs,path.basename(name));return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});}
      if(name==='/api/platform/me')return fulfill(profile);
      if(name.endsWith('/dialogs/company-panel/preferences'))return fulfill({success:true,result:{open:false}});
      if(name.endsWith('/dialog-company'))return fulfill({success:true,binding:null});
      if(name.endsWith('/reply-templates'))return fulfill({success:true,result:{available:false,templates:[]}});
      if(name.endsWith('/dialogs/history')){const row=keyFor(route.request().url());if(!row)return fulfill({success:false},404);const currentGate=historyGate&&historyGate.channel_id===row.channel_id?historyGate.gate:null;if(currentGate){historyGate=null;await currentGate.hold();}return fulfill(history(row,url.searchParams));}
      if(name.endsWith('/dialogs'))return fulfill({success:true,result:{dialogs,channels:[],agents:[],next_offset:null}});
      return fulfill({success:true,result:{}});
    });
    await mobile.goto('https://crm.test/app?view=dialogs');
    // The imperative open call assumes an admitted profile. A real operator
    // cannot click the list before the first authorized list is rendered.
    await mobile.locator('.operator-row').first().waitFor();
    const mobileOpen=row=>mobile.evaluate(route=>void window.tenantOperator.openDialog(route,true),row);
    await mobileOpen(dialogs[0]);await mobile.waitForFunction(()=>document.querySelector('#chatRows')?.textContent.includes('Synthetic 01 message 50'));
    await mobileOpen(dialogs[1]);await mobile.waitForFunction(()=>document.querySelector('#chatRows')?.textContent.includes('Synthetic 02 message 50'));
    const mobileGate=gate();historyGate={channel_id:dialogs[0].channel_id,gate:mobileGate};
    await mobile.evaluate(({tenant,row})=>sessionStorage.setItem(`tenant.operator.scroll.${tenant}.33.connect.${row.channel_id}.${row.conversation_id}`,'0'),{tenant,row:dialogs[0]});
    const mobileInput=mobile.locator('#chatText');await mobileOpen(dialogs[0]);await mobileGate.waiting;await mobile.waitForFunction(()=>document.querySelector('.operator-dialog-loading'));
    assert.equal(await mobile.locator('#chatRows').count(),0,'mobile does not flash a shortened preview');assert.equal(await mobile.evaluate(({tenant,row})=>sessionStorage.getItem(`tenant.operator.scroll.${tenant}.33.connect.${row.channel_id}.${row.conversation_id}`),{tenant,row:dialogs[0]}),null,'mobile clears the stale top offset');
    await mobileInput.fill('mobile draft');await mobileInput.evaluate(el=>{el.focus();el.setSelectionRange(6,6);window.mobileComposer=el;});mobileGate.release();
    await mobile.waitForFunction(()=>document.querySelector('#operatorConversationContent')?.getAttribute('aria-busy')==='false');
    assert.equal(await mobile.locator('#chatText').evaluate(el=>el===window.mobileComposer),true);
    assert.equal(await mobile.locator('#chatText').inputValue(),'mobile draft');
    assert.equal(await mobile.locator('#chatText').evaluate(el=>el.selectionStart),6);
    assert.equal(await mobile.evaluate(()=>document.activeElement?.id), 'chatText');
    assert.deepEqual(errors,[]);
    console.log('PASS: mobile viewport retains composer, focus, draft, and caret.');
    await mobile.close();
  }finally{historyGate?.gate?.release();await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
