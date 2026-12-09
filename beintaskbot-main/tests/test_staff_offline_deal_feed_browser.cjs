const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const scripts=['tenant-operator-i18n.js','tenant-kommo-deal-note-create.js','tenant-kommo-deal-card.js','tenant-support-inbox.js'];
const shell=fs.readFileSync('docs/tenant-app.html','utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/g,'');
function fixture({allowNote,allowCase,grantCase=true,connected}){
 const member={tenant_id:'fixture',telegram_id:77,role:'operator',active:true,permissions:['deals']};
 const profile=window.tenantProfileSnapshot={member,capabilities:{actions:{support:{create:grantCase}},modules:{deals:true}},integrations:[{provider:'kommo_manual',status:connected?'connected':'disconnected'}]};
 const headerScope={expected_tenant_id:'fixture',expected_user_id:77},rev='a'.repeat(64);
 window.requests=[];window.noteRefreshes=0;window.noteRemovals=0;
 document.addEventListener('tenant-kommo-deal-note-edited',event=>{
  if(event.detail.identity===headerScope)window.noteRefreshes++;
 });
 document.addEventListener('tenant-kommo-deal-note-deleted',event=>{
  if(event.detail.identity===headerScope)window.noteRemovals++;
 });
 window.savedNotes=allowNote&&!connected?[{id:'own-existing',text:'Own CRM note',created_at:'2026-12-08T10:00:00Z',revision:'rev-old',editable:true}]:[];
 window.fetch=async(url,opts={})=>{
  const u=new URL(url,location.origin),method=opts.method||'GET';
  requests.push([u.pathname+u.search,method,opts.body?JSON.parse(opts.body):null]);
  const reply=(value,status=200)=>new Response(JSON.stringify({success:status===200,result:value}),{status,headers:{'Content-Type':'application/json'}});
  if(u.searchParams.get('deal_case_create')==='1')return allowCase?
    reply({deal_scope:{tenant_id:'fixture',actor_id:'77',deal_source:'kommo',deal_id:'12'},offline_revision:rev}):reply({},403);
  if(u.pathname.endsWith('support-tickets')&&method==='POST'){
   const body=JSON.parse(opts.body);
   return reply({readable:false,create_receipt:{request_id:body.request_id,tenant_id:'fixture',actor_id:'77',deal_source:'kommo',deal_id:'12'}});
  }
  return reply({});
 };
 window.tenantTaskFlow={
  capture:()=>headerScope,current:()=>true,sourceActions:()=>({view:true}),
  feedTask:()=>({canSubmit:()=>true,submit:async()=>({})}),readLinkedTasks:async()=>({tasks:[]}),
  read:async source=>({source,tasks:[],sources:[{source,view:true,create:true}]}),
  async api(path,opts={}){
   const u=new URL(path,location.origin),method=opts.method||'GET';
   requests.push([u.pathname+u.search,method,opts.body||null]);
   if(u.pathname.endsWith('/notes')){
    if(connected&&u.searchParams.get('local')==='1')return {notes:[],can_create:allowNote};
    if(u.searchParams.get('offline')!=='1')return {notes:[]};
    if(method==='POST'){
     if(opts.body.action==='edit_note'){
      const prev=savedNotes.find(item=>item.id===opts.body.id&&item.revision===opts.body.revision);
      if(!prev)throw Error('note_changed');
      Object.assign(prev,{text:opts.body.text,revision:'rev-new'});
      return {note:{...prev}};
     }
     if(opts.body.action==='delete_note'){
      const index=savedNotes.findIndex(item=>item.id===opts.body.id&&item.revision===opts.body.revision);
      if(index<0)throw Error('note_changed');
      savedNotes.splice(index,1);
      return {deleted:opts.body.id};
     }
     const note={id:opts.body.request_id,text:opts.body.text,created_at:'2026-12-08T10:00:00Z',revision:'rev-added',editable:true};
     savedNotes.push(note);return {note};
    }
    return {notes:savedNotes,can_create:allowNote,offline_revision:rev};
   }
   return {};
  }
 };
 document.dispatchEvent(new CustomEvent('tenant-profile',{detail:profile}));
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const [width,flags] of [
   [390,{allowNote:true,allowCase:true}],
   [1440,{allowNote:false,allowCase:true}],
   [390,{allowNote:true,allowCase:false}],
   [1440,{allowNote:false,allowCase:false,grantCase:false}],
   [1440,{allowNote:true,allowCase:true,connected:true}]
  ]){
   const page=await browser.newPage({viewport:{width,height:910}});
   page.setDefaultTimeout(10000);
   const errors=[];page.on('pageerror',error=>errors.push(error.message));
   await page.route('**/*',route=>route.request().isNavigationRequest()?route.fulfill({contentType:'text/html',body:shell}):route.abort());
   await page.goto('https://fixture.test/app?view=deals&lang=ru');
   for(const name of scripts)await page.addScriptTag({content:fs.readFileSync('docs/'+name,'utf8')});
   await page.evaluate(fixture,flags);
   await page.evaluate(connected=>{
    tenantI18n.setLanguage('ru');
    const host=document.getElementById('modalContent');document.getElementById('dealModal').classList.add('show');
    host.innerHTML='<div class="chat-placeholder"><div id="chatRows"></div></div>';
    window.openFixture=()=>tenantKommoDealCard.mount({host,deal:{kommo_lead_id:12,name:'Synthetic deal',
      ...(connected?{}:{feed_saved_notes:[{id:'own-existing',text:'Own CRM note',editable:false},
        {id:'imported',text:'Imported archived note',editable:false}]})},isCurrent:()=>true});
    openFixture();
   },!!flags.connected);
   const compose=page.locator('#dealModal .deal-feed-compose');
   await compose.locator('[data-feed-mode=task]').waitFor();
   await page.waitForFunction(connected=>requests.some(r=>r[0]==='/api/platform/crm/deal/notes?local=1&lead_id=12'+(connected?'':'&offline=1')),!!flags.connected);
   const note=compose.locator('[data-feed-mode=note]'),support=compose.locator('[data-feed-mode=case]');
   if(flags.allowNote)await note.waitFor();else await note.waitFor({state:'hidden'});
   if(flags.allowCase)await support.waitFor();else await support.waitFor({state:'hidden'});
   assert.deepEqual(await page.evaluate(()=>requests.filter(r=>r[1]!=='GET')),[]);
   if(!flags.connected&&flags.allowNote){
    const own=page.locator('[data-note-id="own-existing"]'),imported=page.locator('[data-note-id="imported"]');
    await own.getByRole('button',{name:'Own CRM note',exact:true}).click();
    const editor=own.locator('.deal-feed-note-edit');
    assert.equal(await editor.getByRole('button',{name:'Удалить'}).count(),1);
    page.once('dialog',dialog=>dialog.dismiss());
    await editor.getByRole('button',{name:'Удалить'}).click();
    assert.equal(await page.evaluate(()=>requests.some(r=>r[2]?.action==='delete_note')),false);
    await editor.locator('textarea').fill('Corrected own note');
    await editor.getByRole('button',{name:'Подтвердить'}).click();
    await own.getByRole('button',{name:'Corrected own note',exact:true}).waitFor();
    assert.equal(await imported.getByRole('button',{name:'Imported archived note',exact:true}).count(),0);
    assert.equal(await page.evaluate(()=>noteRefreshes),1);
    const edit=await page.evaluate(()=>requests.find(r=>r[2]?.action==='edit_note')[2]);
    assert.deepEqual(edit,{action:'edit_note',id:'own-existing',revision:'rev-old',text:'Corrected own note',offline_revision:'a'.repeat(64)});
    await note.click();
    await compose.locator('textarea').fill('Synthetic offline note');
    await compose.locator('button[type=submit]').click();
    await page.getByText('Synthetic offline note',{exact:true}).waitFor();
    const payload=await page.evaluate(()=>requests.find(r=>r[1]==='POST'&&r[2]?.action==='add_note')[2]);
    assert.equal(payload.offline_revision,'a'.repeat(64));
   }
   if(!flags.connected&&flags.allowCase){
    await support.click();
    await compose.locator('textarea').fill('Synthetic offline case');
    await compose.locator('button[type=submit]').click();
    await compose.getByText('Обращение создано').waitFor();
    const payload=await page.evaluate(()=>requests.find(r=>r[1]==='POST'&&r[0].endsWith('support-tickets'))[2]);
    assert.deepEqual(payload.from_deal,{source:'kommo',id:'12'});
    assert.equal(payload.offline_revision,'a'.repeat(64));
   }
   if(!flags.connected){
    if(flags.allowNote){
     await page.evaluate(()=>openFixture());
     await page.getByRole('button',{name:'Corrected own note',exact:true}).waitFor();
     const own=page.locator('[data-note-id="own-existing"]');
     assert.equal(await own.count(),1);
     await own.getByRole('button',{name:'Corrected own note',exact:true}).click();
     page.once('dialog',dialog=>dialog.accept());
     await own.locator('.deal-feed-note-edit').getByRole('button',{name:'Удалить'}).click();
     await own.waitFor({state:'detached'});
     assert.equal(await page.evaluate(()=>noteRemovals),1);
     assert.deepEqual(await page.evaluate(()=>requests.find(r=>r[2]?.action==='delete_note')[2]),
      {action:'delete_note',id:'own-existing',revision:'rev-new',offline_revision:'a'.repeat(64)});
     await page.getByText('Imported archived note',{exact:true}).waitFor();
    }else{
     await page.getByText('Own CRM note',{exact:true}).waitFor();
     assert.equal(await page.getByRole('button',{name:'Own CRM note',exact:true}).count(),0);
    }
    assert.equal(await page.evaluate(()=>requests.some(r=>r[0].includes('include_events=1'))),false);
    assert.equal(await page.evaluate(()=>requests.some(r=>r[0].includes('/chat/send'))),false);
   }
   assert.deepEqual(errors,[]);await page.close();
  }
  console.log('PASS offline staff note/case composer, denial and connected compatibility at 390/1440 px');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
