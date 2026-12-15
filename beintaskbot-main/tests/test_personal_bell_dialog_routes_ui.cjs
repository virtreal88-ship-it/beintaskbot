/* Full bell and real provider UI adapters; all HTTP responses are synthetic. */
const fs=require('node:fs'),assert=require('node:assert/strict');
const {JSDOM}=require(process.env.SUPPORT_CASES_JSDOM||'../.support-test-deps/node_modules/jsdom');
const read=f=>fs.readFileSync('docs/'+f,'utf8');
const tik='a0000000-0000-4000-8000-000000000001',ig='a0000000-0000-4000-8000-000000000002',event='a0000000-0000-4000-8000-000000000003';
const source='a0000000-0000-4000-8000-000000000010',revision='a'.repeat(64),missing='a0000000-0000-4000-8000-000000000004';
const notifications=()=>[{id:ig,event_key:'instagram_incoming:'+event,target_url:'/app?view=dialogs&instagram_notice='+event,title:'Instagram'},
 {id:tik,event_key:'tiktok_incoming:'+tik,target_url:'/app?view=dialogs',title:'TikTok'},
 {id:missing,event_key:'tiktok_incoming:'+missing,target_url:'/app?view=dialogs',title:'Revoked'}];
async function verify(mobile){
 const rows=notifications();
 const dom=new JSDOM(read('tenant-app.html'),{url:'https://example.test/app?view=deals',runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window,d=w.document;
 try{
  const profile={member:{tenant_id:'tenant',telegram_id:11,role:'owner',active:true},capabilities:{modules:{dialogs:true},instagram_inbox:source,tiktok_zernio_read:{dialogs:true,source_id:source}}};
  w.tenantProfileSnapshot=profile;
  const avatar=d.createElement('button');avatar.className='app-avatar-button';d.body.append(avatar);w.matchMedia=query=>({matches:mobile&&String(query).includes('900px'),addListener(){},removeListener(){},addEventListener(){},removeEventListener(){}});
  w.HTMLElement.prototype.getClientRects=()=>[{}];
  w.tenantAppNavigate=view=>{for(const el of d.querySelectorAll('.view'))el.classList.toggle('active',el.id==='view-'+view);d.dispatchEvent(new w.CustomEvent('tenant-view',{detail:{view}}));return true;};
  let historyReads=[],bellReads=[],resolutions=[],releaseTikTok;
  const sleep=()=>new Promise(r=>setTimeout(r,20));
  const wait=async(predicate,name)=>{for(let i=0;i<100;i++){if(predicate())return;await sleep();}assert.fail(name+'; '+JSON.stringify({historyReads,bellReads,resolutions,menu:d.querySelector('#dialogConsultationMenu')?.textContent}));};
  const result=(data,status=200)=>({ok:status===200,status,json:async()=>data,headers:{get:()=>null}});
  const ok=data=>result({success:true,result:data});
  const route=(provider,thread)=>({provider,channel_id:source,conversation_id:thread,source_revision:revision,zernio:provider==='tiktok'});
  w.fetch=async(value,opts={})=>{
   const {pathname,searchParams:q}=new URL(value,w.location);
   if(pathname.endsWith('/me'))return result(profile);
   if(pathname==='/api/platform/notifications')return ok({notifications:rows.filter(r=>!r.read_at),unread_count:rows.filter(r=>!r.read_at).length});
   if(pathname.endsWith('/tiktok-dialog')){
    resolutions.push(pathname);
    assert.equal(opts.headers['X-User-Id'],'11');assert.equal(opts.headers['X-Tenant-Id'],'tenant');
    return pathname.includes(missing)?result({success:false,error:'Revoked'},404):ok(route('tiktok','olderTikTok'));
   }
   if(pathname.startsWith('/api/platform/notifications/')&&pathname.endsWith('/read')){
    const id=pathname.split('/').at(-2);assert.equal(opts.method,'POST');
    bellReads.push(id);rows.find(r=>r.id===id).read_at='now';return ok({read_at:'now',unread_count:rows.filter(r=>!r.read_at).length});
   }
   if(q.has('queue_revision'))return new Promise(()=>{});
   if(pathname.includes('/instagram/')&&pathname.endsWith('/dialogs')){
    if(q.has('notice')){assert.equal(q.get('notice'),event);resolutions.push('instagram');return result({route:route('instagram','olderInstagram')});}
    if(q.has('thread')){
     historyReads.push(q.get('thread'));assert.equal(q.get('thread'),'olderInstagram');assert.equal(q.get('source_revision'),revision);
     return result({dialog:{id:'olderInstagram',title:'Instagram target'},messages:[{id:'m1',body:'Target history Instagram',kind:'text',direction:'incoming',ts:1760000000000000}],work:{state:'waiting',revision:1,source_revision:revision}});
    }
    return result({dialogs:[]}); // not present in the currently loaded queue
   }
   if(pathname.includes('/tiktok/zernio/')&&pathname.endsWith('/dialogs')){
    if(q.has('thread')){
     historyReads.push(q.get('thread'));assert.equal(q.get('thread'),'olderTikTok');assert.equal(q.get('expected_revision'),revision);
     return new Promise(resolve=>{releaseTikTok=()=>resolve(result({thread:'olderTikTok',journal_source_revision:revision,read_only:true,messages:[],
          peer:{verified:true,display_name:'TikTok target'}}));});
    }
    return result({dialogs:[]});
   }
   if(pathname.endsWith('/dialogs/preferences'))return ok({lifecycle:'all',sources:['connect']});
   if(pathname.endsWith('/dialogs'))return ok({dialogs:[],channels:[],agents:[],next_offset:null});
   return ok({});
  };
  for(const f of ['tenant-operator-i18n.js','tenant-dialog-source-tabs.js','tenant-instagram-dialogs.js','tenant-zernio-trial.js','tenant-operator-dialogs.js','tenant-dialog-consultations.js'])w.eval(read(f));
  d.dispatchEvent(new w.CustomEvent('tenant-profile',{detail:profile}));
  const bell=()=>d.querySelector('#dialogConsultationBell'),menu=()=>d.querySelector('#dialogConsultationMenu');
  const click=async(id)=>{if(menu().hidden)bell().click();await wait(()=>d.querySelector('[data-notification-id="'+id+'"]'),'notice present');const button=d.querySelector('[data-notification-id="'+id+'"] [data-notification-action=open]');assert(button);button.click();};
  d.dispatchEvent(new w.Event('tenant-language'));
  await click(ig);await wait(()=>bellReads.includes(ig),'Instagram ack');
  assert.match(d.querySelector('#operatorConversationContent').textContent,/Target history Instagram/);
  assert.equal(w.tenantInstagramDialogs.activeRoute().conversation_id,'olderInstagram');assert(menu().hidden);
  await click(tik);await wait(()=>typeof releaseTikTok==='function','exact TikTok history request');
  assert(!bellReads.includes(tik),'no ack before exact TikTok history is authorized');
  releaseTikTok();await wait(()=>bellReads.includes(tik),'TikTok ack');
  assert.equal(w.tenantZernioTrial.activeRoute().conversation_id,'olderTikTok');assert(menu().hidden);
  await click(missing);await wait(()=>menu().querySelector('[role=alert]'),'revoked notification error');
  assert(!bellReads.includes(missing));assert.deepEqual(historyReads,['olderInstagram','olderTikTok']);
  assert.equal(resolutions.length,3);assert.deepEqual(bellReads,[ig,tik]);
  console.log('PASS '+(mobile?'mobile':'desktop')+' personal bell opens exact Instagram/TikTok chats outside filtered lists and acknowledges only after authorized history.');
 }finally{dom.window.close();}
}
(async()=>{await verify(false);await verify(true);})().catch(error=>{console.error(error);process.exitCode=1;});
