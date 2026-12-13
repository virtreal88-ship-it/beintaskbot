// Synthetic browser clock; no CRM or provider traffic.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const docs=path.resolve(__dirname,'../docs');
function setup(){
  let now=Date.parse('2026-12-13T12:59:58.000Z'),sequence=0;
  const timers=new Map(),requests=[];
  const defaultScope={tenant_id:'A',telegram_id:41,active:true};
  const profile={member:defaultScope,call_work_hours:{known:true,schedule:{timezone:'Asia/Baku',days:Array(7).fill({start:'17:00',end:'17:01'})}}};
  const fakeDay=class extends Date {static now(){return now;}};
  const listen=()=>{const handlers=new Map();return {
    addEventListener(type,cb){const set=handlers.get(type)||new Set();set.add(cb);handlers.set(type,set);},
    removeEventListener(type,cb){handlers.get(type)?.delete(cb);},
    fire(type,event={}){for(const f of handlers.get(type)||[])f(event);}
  };};
  const icon={dataset:{callStatusChannel:'s'},style:{},classList:{add(){}},setAttribute(){}};
  const host={isConnected:true,querySelector(){return icon;},querySelectorAll(){return [icon];}};
  const makeNode=()=>({...listen(),style:{},append(){},remove(){},setAttribute(){},removeAttribute(){},close(){},showModal(){}});
  const document={...listen(),visibilityState:'visible',hidden:false,
    body:makeNode(),head:makeNode(),createElement:makeNode,getElementById(){return null;}};
  const fakeFetch=async url=>{requests.push(url);return {ok:true,json:async()=>({result:{enabled:true,sources:[],calls:[]}})};};
  const peers=[];
  class Channel {
    constructor(){peers.push(this);}
    postMessage(){}
    close(){this.closed=true;}
  }
  const window={...listen(),tenantOperator:{member:defaultScope},tenantProfileSnapshot:profile,BroadcastChannel:Channel};
  const ctx=vm.createContext({window,document,Intl,Date:fakeDay,URLSearchParams,AbortController,navigator:{},BroadcastChannel:Channel,
    performance:{now:()=>now},
    setTimeout(f,ms){const id=++sequence;timers.set(id,{f,at:now+ms});return id;},
    clearTimeout(id){timers.delete(id);},clearInterval(id){timers.delete(id);},setInterval(){return 0;},fetch:fakeFetch});
  for(const file of ['tenant-browser-calls.js','tenant-call-sources.js'])vm.runInContext(fs.readFileSync(path.join(docs,file),'utf8'),ctx,{filename:file});
  const settle=async()=>{for(let i=0;i<20;i++)await Promise.resolve();};
  const advance=async size=>{now+=size;
    for(const [id,t] of Array.from(timers.entries()))if(t.at<=now&&timers.has(id)){timers.delete(id);t.f();await settle();}
  };
  return {window,document,profile,host,icon,requests,defaultScope,advance,settle,peers};
}
(async()=>{
  const h=setup();
  const unmount=h.window.tenantCallSourceIndicators.mount(h.host,[{id:'s',phone:'5551234'}],h.defaultScope);
  await h.settle();
  assert.equal(h.requests.length,0,'fresh CRM load and source settings must be quiet before opening');
  assert.equal(h.icon.dataset.state,'outside_hours');
  h.document.fire('tenant-profile');
  h.document.fire('tenant-chat-attachments-ready');
  h.document.fire('tenant-calls-updated');
  h.document.fire('tenant-dialog-reauthorized');
  h.document.fire('visibilitychange');
  h.window.fire('pageshow',{persisted:true});
  h.document.hidden=true;h.document.visibilityState='hidden';
  for(const data of ['visible-idle','wake'])h.peers.at(-1).onmessage({data});
  h.document.hidden=false;h.document.visibilityState='visible';
  await h.settle();
  assert.equal(h.requests.length,0,'visibility, restored page, peer wakes, route changes and status refresh must not bypass hours');
  await h.advance(2000);
  assert.equal(h.requests.length,2,'both pollers automatically wake at local opening without a reload');
  const lastOpen=h.requests.length;
  await h.advance(60000);
  h.peers.at(-1).onmessage({data:'wake'});
  h.document.fire('visibilitychange');
  h.window.fire('pageshow',{persisted:true});
  await h.settle();
  assert.equal(h.requests.length,lastOpen,'next closing prevents further network requests');
  assert.equal(h.icon.dataset.state,'outside_hours');
  h.window.tenantOperator.member={tenant_id:'B',telegram_id:42,active:true};
  h.document.fire('tenant-profile');
  await h.settle();
  assert.equal(h.requests.length,lastOpen,'a profile for A cannot authorize requests for B');
  h.window.tenantProfileSnapshot={member:h.window.tenantOperator.member,call_work_hours:{known:true,schedule:null}};
  h.document.fire('tenant-profile');
  await h.settle();
  assert.equal(h.requests.length,lastOpen+1,'unrestricted company remains online');
  unmount();
  const admin=setup();admin.defaultScope.role='owner';
  admin.document.fire('click',{target:{closest(){return {dataset:{connectCalls:'a0000000-0000-4000-8000-000000000001'}};}}});
  await admin.settle();
  assert.equal(admin.requests.length,0,'the owner pairing view also suppresses automatic call-sources and preference reads outside hours');
  console.log('quiet-hours browser clocks and company scope passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
