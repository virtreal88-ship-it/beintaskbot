const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {JSDOM}=require('jsdom');
const code=fs.readFileSync(require('node:path').join(__dirname,'../docs/tenant-task-dialog-tab.js'),'utf8');
const scope={expected_tenant_id:'00000000-0000-4000-8000-000000000001',expected_user_id:'42'};
const task='00000000-0000-4000-8000-000000000009';
const channel='00000000-0000-4000-8000-000000000077';
const route={provider:'connect',lead_id:'47',channel_id:channel,conversation_id:'test-chat'};
const channelOnly={...route,channel_name:'Sales inbox',customer_name:'Sales inbox',conversation_id:'994501234567@s.whatsapp.net'};
test('task dialogue uses the confirmed matching customer in place of the channel label',async()=>{
 const {mount,host,dom}=fixture(async()=>response({success:true,document:{kind:'dialog',messages:[]}}));
 const row={id:task,related_dialog:channelOnly,ordinary_dialog_read:false,contact_name:'Verified customer',phone:'050 123 45 67'};
 const h=mount({source:'native',row});await flush();
 assert.equal(host.querySelector('.support-linked-source-title').textContent,'Verified customer');
 assert.equal(host.querySelector('.task-chat-header strong').textContent,'Verified customer');
 assert.equal(host.querySelector('.task-chat-source-badge').textContent,'WhatsApp');
 assert.match(host.querySelector('.support-linked-source-sub').textContent,/Sales inbox/);
 assert.match(host.querySelector('.task-chat-header small').textContent,/050/);
 h.release();
 const mismatched=mount({source:'native',row:{...row,phone:'055 123 45 67'}});await flush();
 assert.equal(host.querySelector('.task-chat-header strong').textContent,'+994501234567');
 assert.doesNotMatch(host.querySelector('.task-chat-header').textContent,/Verified customer/);
 mismatched.release();dom.window.close();
});

const attachmentUrl=(message,overrides={})=>'/api/platform/crm/chat/attachment?'+new URLSearchParams({
  ...scope,linked_task_id:task,channel_id:channel,conversation_id:route.conversation_id,lead_id:route.lead_id,message_id:message,...overrides
});
const response=data=>({ok:true,json:async()=>data});
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function fixture(fetch,operator={}){
  const dom=new JSDOM('<main class="modal show"><section id="host"></section></main>',
    {url:'https://crm.test/app',runScripts:'outside-only'});
  Object.assign(dom.window,{tenantI18n:{language:'en',t:()=>''},tenantOperator:operator,fetch});
  dom.window.eval(code);
  const host=dom.window.document.querySelector('#host');
  return {host,dom,mount:options=>dom.window.tenantTaskDialogTab.mount(host,{scope,isCurrent:()=>true,...options})};
}
test('only starts on tab selection, keeps its spinner until reply and preserves older messages',async()=>{
  let finish;
  const pending=new Promise(resolve=>{finish=resolve;});
  const calls=[];
  const {mount,host,dom}=fixture((url,options)=>{
    calls.push([new URL(url,'https://crm.test'),options]);
    if(calls.length===1)return pending;
    return Promise.resolve(response({success:true,document:{kind:'dialog',messages:[{id:'2',body:'older'}]}}));
  });
  assert.equal(calls.length,0);
  const handle=mount({source:'native',row:{id:task,related_dialog:route,ordinary_dialog_read:false,customer_name:'Synthetic customer'}});
  assert.equal(calls.length,1);
  assert.equal(host.getAttribute('aria-busy'),'true');
  assert.equal(host.querySelectorAll('.task-dialog-spinner').length,1);
  assert.equal(calls[0][0].pathname,'/api/platform/crm/native/tasks/'+task);
  assert.equal(calls[0][0].searchParams.get('linked_kind'),'dialog');
  assert.equal(calls[0][0].searchParams.get('expected_user_id'),'42');
  assert.equal(calls[0][1].method,'GET');
  finish(response({success:true,document:{kind:'dialog',next_before:task,messages:[
    {id:'1',body:'<img src=x onerror=alert(1)>',attachment_url:'https://outside.test/file'},
    {id:'3',body:'file',message_type:'document',attachment_url:attachmentUrl('doc')}
  ]}}));
  await flush();
  assert.equal(host.getAttribute('aria-busy'),'false');
  assert.equal(host.querySelector('img'),null);
  assert.equal(host.querySelectorAll('[data-chat-attachment]').length,1);
  assert.equal(host.querySelector('[data-chat-attachment]').dataset.linkedTaskId,task);
  assert.match(host.textContent,/read-only/);
  assert.equal(host.querySelector('.task-dialog-sources h3').textContent,'Conversations');
  assert.equal(host.querySelectorAll('.task-dialog-sources button[aria-pressed=true]').length,1);
  assert.equal(host.querySelector('.task-chat-header strong').textContent,'Synthetic customer');
  host.querySelector('.task-dialog-sources button').click();
  assert.equal(calls.length,1,'selecting the active conversation does not reload it');
  host.querySelector('.task-chat-tools button').click();
  await flush();
  assert.equal(calls[1][0].searchParams.get('before'),task);
  assert.deepEqual([...host.querySelectorAll('article p')].map(n=>n.textContent),['older','<img src=x onerror=alert(1)>','file']);
  handle.release();dom.window.close();
});
test('exact normally readable route mounts the same operator session as a support case, releases when superseded',async()=>{
  const events=[];
  let open;
  const {mount,host,dom}=fixture(()=>assert.fail('no speculative task request'),{
    mountConversation:(_,current,options)=>{
      assert.equal(current,route);
      assert.equal(options.supportCase,true);
      return {open:()=>new Promise(resolve=>{open=resolve;}),release:()=>events.push('released')};
    }
  });
  const previous=mount({source:'native',row:{id:task,related_dialog:route,ordinary_dialog_read:true}});
  assert.equal(host.getAttribute('aria-busy'),'true');
  const replacement=mount({source:'native',row:{id:task}});
  open(true);await flush();
  assert.deepEqual(events,['released']);
  assert.match(host.textContent,/No accessible conversation/);
  previous.release();
  assert.match(host.textContent,/No accessible conversation/);
  replacement.release();dom.window.close();
});
test('requests deal routes only for an authorized Kommo deal and ignores late replies after release',async()=>{
  let finish;
  const signals=[];
  const {mount,host,dom}=fixture((url,{signal})=>{
    assert.equal(new URL(url,'https://crm.test').searchParams.get('deal_id'),'84');
    assert.match(url,/for-deal\?/);
    signals.push(signal);
    return new Promise(resolve=>{finish=resolve;});
  },{mountConversation:()=>assert.fail('must not mount after closing')});
  let handle=mount({source:'kommo',row:{id:'51',kommo_lead_id:'84',deal_readable:false}});
  assert.equal(signals.length,0);handle.release();
  handle=mount({source:'kommo',row:{id:'51',kommo_lead_id:'84',deal_readable:true}});
  assert.equal(signals.length,1);
  handle.release();
  assert.equal(signals[0].aborted,true);
  finish(response({success:true,result:{dialogs:[route]}}));
  await flush();
  assert.equal(host.textContent,'');dom.window.close();
});
test('Zernio history verifies exact channel, thread, revision and account before rendering',async()=>{
  const revision='a'.repeat(64);
  const tiktok={provider:'tiktok',zernio:true,channel_id:channel,conversation_id:'thread',source_revision:revision};
  const {mount,host,dom}=fixture(async url=>{
    const u=new URL(url,'https://crm.test');
    assert.match(u.pathname,/zernio\/dialogs\/staff$/);
    assert.equal(u.searchParams.get('channel_id'),channel);
    assert.equal(u.searchParams.get('expected_revision'),revision);
    assert.equal(u.searchParams.get('thread'),'thread');
    return response({thread:'wrong',journal_source_revision:revision,read_only:true,messages:[{message:'first',body:'secret'}]});
  });
  const h=mount({source:'native',row:{id:task,related_dialog:tiktok,ordinary_dialog_read:true},
    member:{tenant_id:scope.expected_tenant_id,telegram_id:42,role:'employee'}});
  await flush();
  assert.doesNotMatch(host.textContent,/secret/);
  assert.match(host.textContent,/No accessible conversation/);
  h.release();dom.window.close();
});

test('multiple verified deals require selecting a conversation, even on the Kommo feed',async()=>{
  let selected=null;
  const {mount,host,dom}=fixture(async url=>{
    assert.match(url,/for-deal\?/);
    return response({success:true,result:{dialogs:[route,{...route,lead_id:'48',conversation_id:'other'}]}});
  },{mountConversation:(_,value)=>{selected=value;return {open:async()=>true,release(){}};}});
  const h=mount({source:'kommo',row:{id:'51',kommo_lead_id:'84',deal_readable:true}});
  await flush();
  assert.equal(selected,null);
  assert.match(host.textContent,/Choose a linked conversation/);
  host.querySelectorAll('.support-linked-sources button')[1].click();
  await flush();
  assert.equal(selected.conversation_id,'other');
  h.release();dom.window.close();
});
test('Instagram task origin is looked up lazily and exact history waits for its independent read proof',async()=>{
  const revision='b'.repeat(64), requests=[];
  const instagram={provider:'instagram',channel_id:channel,conversation_id:'ig-thread',source_revision:revision};
  const actor={tenant_id:scope.expected_tenant_id,telegram_id:42,role:'owner'};
  let open, revoke, stopped=0;
  const {mount,host,dom}=fixture(async(url,opts)=>{
    requests.push(url);
    if(url==='/api/platform/dialog-documents'){
      assert.equal(opts.method,'POST');
      assert.equal(JSON.parse(opts.body).action,'instagram_origins');
      assert.equal(JSON.parse(opts.body).id,task);
      return response({success:true,result:{routes:[{...instagram,channel_id:'wrong'},instagram]}});
    }
    const query=new URL(url,'https://crm.test').searchParams;
    assert.equal(query.get('thread'),'ig-thread');
    assert.equal(query.get('source_revision'),revision);
    return response({work:{source_revision:revision},independent_read_scope:'the-scope',
      messages:[{id:'i1',body:'verified text'}]});
  });
  dom.window.tenantProfileSnapshot={member:actor,capabilities:{instagram_inbox:channel}};
  dom.window.tenantDialogReadAccess={eligible:()=>true,start:(_,r,callbacks)=>{
    assert.equal(r.conversation_id,instagram.conversation_id);
    revoke=callbacks.onLost;
    return {ready:()=>new Promise(resolve=>{open=resolve;}),allows:s=>s==='the-scope',close(){stopped++;}};
  }};
  assert.equal(requests.length,0);
  const h=mount({source:'native',row:{id:task}});
  await flush();
  assert.equal(requests.length,2);
  assert.equal(host.getAttribute('aria-busy'),'true');
  assert.doesNotMatch(host.textContent,/verified text/);
  open('allowed');await flush();
  assert.match(host.textContent,/verified text/);
  revoke('revoked');
  assert.doesNotMatch(host.textContent,/verified text/);
  assert.equal(stopped,1);
  h.release();dom.window.close();
});


test('reopened task loads its saved WhatsApp route from the server again',async()=>{
  let reads=0,opens=0;
  const {mount,host,dom}=fixture(async url=>{
    const u=new URL(url,'https://crm.test');
    assert.equal(u.pathname,'/api/platform/crm/native/tasks/'+task);
    assert.equal(u.searchParams.get('linked_dialogues'),'1');
    assert.equal(u.searchParams.get('expected_tenant_id'),scope.expected_tenant_id);
    reads++;
    return response({success:true,result:{dialogs:[route,route]}});
  },{mountConversation:(_,selected)=>{
    assert.equal(selected.conversation_id,route.conversation_id);
    return {open:async()=>{opens++;return true},release(){}};
  }});
  for(let i=0;i<2;i++){
    const session=mount({source:'native',row:{id:task,contact_card_id:'00000000-0000-4000-8000-000000000010'}});
    await flush();
    assert.equal(host.querySelectorAll('[data-route-key]').length,1);
    assert.equal(reads,i+1);
    assert.equal(opens,i+1);
    session.release();
  }
  dom.window.close();
});


test('task transcript uses the shared loader for photos, voice and files and rejects attachments outside its route',async()=>{
  const media=[];
  const mime={photo:'image/png',voice:'audio/ogg',doc:'application/pdf'};
  const {mount,host,dom}=fixture(async url=>{
    const req=new URL(url,'https://crm.test');
    if(req.pathname==='/api/platform/me')return response({member:{tenant_id:scope.expected_tenant_id,telegram_id:42}});
    if(req.pathname==='/api/platform/crm/chat/attachment'){
      media.push(req);return new Response(new Uint8Array([1,2,3]),{headers:{'Content-Type':mime[req.searchParams.get('message_id')]}});
    }
    return response({success:true,document:{kind:'dialog',messages:[
      ...[['photo','image'],['voice','voice'],['doc','document']].map(([id,message_type])=>({id,message_type,attachment_url:attachmentUrl(id)})),
      {id:'other',message_type:'image',attachment_url:attachmentUrl('other',{conversation_id:'foreign-chat'})}
    ]}});
  });
  dom.window.URL.createObjectURL=()=> 'blob:media-'+media.length;
  dom.window.URL.revokeObjectURL=()=>{};
  dom.window.HTMLMediaElement.prototype.pause=function(){};
  dom.window.eval(fs.readFileSync(require('node:path').join(__dirname,'../docs/tenant-chat-attachments.js'),'utf8'));
  const handle=mount({source:'native',row:{id:task,related_dialog:route,ordinary_dialog_read:false}});
  await flush();
  assert.equal(host.querySelectorAll('[data-chat-attachment]').length,3);
  assert.equal(media.length,0);
  for(const button of host.querySelectorAll('[data-media-open]'))await button.onclick();
  assert.deepEqual(media.map(url=>url.searchParams.get('message_id')),['photo','voice','doc']);
  for(const url of media){
    assert.equal(url.searchParams.get('linked_task_id'),task);
    assert.equal(url.searchParams.get('expected_tenant_id'),scope.expected_tenant_id);
    assert.equal(url.searchParams.get('expected_user_id'),'42');
    assert.equal(url.searchParams.get('conversation_id'),route.conversation_id);
  }
  assert.equal(host.querySelectorAll('img[data-media-preview=image], [data-media-preview=audio] audio, a[data-media-preview=file]').length,3);
  handle.release();dom.window.close();
});

test('task media revalidates cached bytes after reopening; revoked source cannot reuse them',async()=>{
  const version='a'.repeat(64),writes=[],fetches=[];
  let revoked=false,bytes=0;
  const {mount,host,dom}=fixture(async url=>{
    const req=new URL(url,'https://crm.test');
    if(req.pathname==='/api/platform/me')return response({member:{tenant_id:scope.expected_tenant_id,telegram_id:42}});
    assert.notEqual(req.pathname,'/api/platform/crm/chat/attachment','scoped task media uses the authorized cache path');
    return response({success:true,document:{kind:'dialog',messages:[
      {id:'photo',message_type:'image',attachment_url:attachmentUrl('photo',{expected_media_version:version})}
    ]}});
  });
  const blob=new Blob([new Uint8Array([1,2,3])],{type:'image/png'});
  dom.window.URL.createObjectURL=()=> 'blob:media-'+fetches.length;
  dom.window.URL.revokeObjectURL=()=>{};
  dom.window.tenantDialogOnlineCache={
    async fetchMedia(url,options,tenant,user){
      const req=new URL(url,'https://crm.test');
      assert.equal(req.searchParams.get('linked_task_id'),task);
      assert.equal(req.searchParams.get('channel_id'),route.channel_id);
      assert.equal(req.searchParams.get('conversation_id'),route.conversation_id);
      assert.equal(req.searchParams.get('expected_media_version'),version);
      assert.equal(tenant,scope.expected_tenant_id);assert.equal(user,42);
      assert.equal(options.cache,'no-store');
      fetches.push(req);
      if(revoked)return {response:new Response(null,{status:403})};
      if(writes.length)return {response:new Response(null,{status:304}),stored:writes[0]};
      bytes+=blob.size;
      return {hit:{synthetic:true},response:new Response(blob,{headers:{'Content-Type':'image/png','ETag':'"photo"'}})};
    },
    async write(hit,proof,value){assert.equal(proof,'"photo"');writes.push(value);}
  };
  dom.window.eval(fs.readFileSync(require('node:path').join(__dirname,'../docs/tenant-chat-attachments.js'),'utf8'));
  for(let visit=0;visit<3;visit++){
    revoked=visit===2;
    const handle=mount({source:'native',row:{id:task,related_dialog:route,ordinary_dialog_read:false}});
    await flush();
    await host.querySelector('[data-media-open]').onclick();
    assert.equal(!!host.querySelector('img[data-media-preview=image]'),!revoked);
    handle.release();
  }
  assert.equal(fetches.length,3,'each reopen must authorize');
  assert.equal(bytes,3,'only the first authorized open transfers the binary');
  assert.equal(writes.length,1);
  dom.window.close();
});

test('offline Kommo task uses exact read-only history and has no provider send path',async()=>{
  const requests=[];
  const linked={...route,offline_task_history:true};
  const {mount,host,dom}=fixture(async (url,options)=>{
    const query=new URL(url,'https://crm.test').searchParams;
    assert.equal(options.method,'GET');
    if(query.get('task_deal_cache'))return response({success:true,result:{dialogs:[]}});
    requests.push(query);
    const result=query.get('history')?{dialog:linked,messages:[{id:'m1',body:'Saved local message'}]}:
      {dialogs:[linked],compose_phone:''};
    return response({success:true,result});
  },{mountConversation:()=>assert.fail('must not mount sending controls')});
  dom.window.tenantProfileSnapshot={integrations:[]};
  const handle=mount({source:'kommo',row:{id:'472',deal_readable:false}});
  await flush();await flush();
  assert.equal(requests.length,2);
  assert.equal(requests[0].get('task_id'),'472');
  assert.equal(requests[1].get('history'),'1');
  assert.equal(requests[1].get('channel_id'),channel);
  assert.equal(requests[1].get('conversation_id'),route.conversation_id);
  assert.match(host.textContent,/Saved local message/);
  assert.match(host.textContent,/read-only/);
  assert.doesNotMatch(host.textContent,/Open full|Start a new chat/);
  handle.release();dom.window.close();
});
