/* Exercise the production renewal scheduler with deterministic time and history outcomes. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../docs/tenant-operator-dialogs.js'),'utf8');
const arm=source.slice(source.indexOf('  function armReadWindow('),source.indexOf("  document.addEventListener('tenant-dialog-read-window-ended'",source.indexOf('  function armReadWindow(')));
function fixture(){
  let now=0,serial=0;const timers=new Map(),calls=[],expired=[];
  const route={provider:'connect',channel_id:'synthetic-source',conversation_id:'synthetic@g.us',lead_id:1};
  const context={window:{tenantDialogOnlineCache:{remaining:receipt=>Math.max(0,receipt.until-now)}},document:{hidden:false},navigator:{onLine:true},
    embeddedConversation:null,currentDialog:route,pendingDialogRoute:null,activeReadWindow:null,
    sameDialog:(a,b)=>a===b,inDialogsView:()=>true,
    setTimeout:(callback,delay)=>{const id=++serial;timers.set(id,{at:now+delay,callback});return id;},clearTimeout:id=>timers.delete(id),
    openDialog:async()=>{calls.push(now);return false;},hideReadWindow:reason=>expired.push({reason,at:now}),renewReadTimer:null,expireReadTimer:null};
  context.stopReadWindow=()=>{context.clearTimeout(context.renewReadTimer);context.clearTimeout(context.expireReadTimer);context.activeReadWindow=null;};
  vm.createContext(context);vm.runInContext(arm,context);
  const tick=async until=>{
    for(;;){
      const entries=[...timers].filter(([,timer])=>timer.at<=until).sort((a,b)=>a[1].at-b[1].at);
      if(!entries.length)break;
      const [id,timer]=entries[0];timers.delete(id);now=timer.at;timer.callback();
      for(let i=0;i<5;i++)await Promise.resolve();
    }
    now=until;for(let i=0;i<5;i++)await Promise.resolve();
  };
  const receipt={until:15000};context.armReadWindow(route,receipt);
  return{context,calls,expired,tick,receipt};
}
(async()=>{
  const scopeCode=source.slice(source.indexOf('  const dialogRenderScope='),source.indexOf('  function updateDialogueAcceptor('));
  const rendering={isDirectConnectDialog:route=>route.customer_kind==='contact'};vm.createContext(rendering);
  vm.runInContext(scopeCode+';this.scope=dialogRenderScope;',rendering);
  const group={provider:'connect',channel_id:'source',conversation_id:'group@g.us',lead_id:1,group_work_revision:'episode:1:0:1',
    lifecycle:{id:'episode',revision:1,state:'accepted',operator_id:33,can_close:true,last_inbound_id:'m1'}};
  const refreshed={...group,group_work_revision:'episode:1:0:2',lifecycle:{...group.lifecycle,revision:2,last_inbound_id:'m2'}};
  assert.equal(rendering.scope(group),rendering.scope(refreshed),'routine inbound counters do not replace the chat');
  assert.equal(rendering.scope({...group,group_active_operators:['First'],group_active_operator_details:[{name:'First'}],
    lifecycle:{...group.lifecycle,group_work:{role:'participant',id:'episode'}}}),
    rendering.scope({...refreshed,group_active_operators:['Renamed'],group_active_operator_details:[{name:'Renamed'}],
    lifecycle:{...refreshed.lifecycle,group_work:{id:'episode',role:'participant'}}}),
    'nested object order and display-only group participant names keep the same mounted controls');
  for(const lifecycle of [{operator_id:44},{can_close:false},{state:'closed'},{id:'other-episode'},{last_inbound_id:null}])
    assert.notEqual(rendering.scope(group),rendering.scope({...group,lifecycle:{...group.lifecycle,...lifecycle}}),'effective action/episode changes remain significant');
  assert.notEqual(rendering.scope(group),rendering.scope({...group,channel_id:'another-source'}),'source changes remain significant');
  const busy=fixture();await busy.tick(6000);busy.context.pendingDialogRoute=busy.context.currentDialog;
  await busy.tick(8500);assert.deepEqual(busy.calls,[]);
  busy.context.pendingDialogRoute=null;await busy.tick(9000);
  assert.ok(busy.calls.length>0,'a refresh occupying the renewal slot must not permanently cancel renewal');
  assert.equal(busy.expired.length,0);
  await busy.tick(14999);assert.equal(busy.expired.length,0);
  await busy.tick(15000);assert.deepEqual(busy.expired,[{reason:'expired',at:15000}]);
  assert.ok(busy.calls.length<=8,'transient errors retry with a bounded pause');
  const pending=fixture();let complete;pending.context.openDialog=()=>{pending.calls.push(7500);return new Promise(resolve=>complete=resolve);};
  await pending.tick(14999);assert.equal(pending.calls.length,1,'one renewal remains in flight');
  await pending.tick(15000);assert.deepEqual(pending.expired,[{reason:'expired',at:15000}]);complete(false);
  const replaced=fixture();await replaced.tick(6000);replaced.context.pendingDialogRoute=replaced.context.currentDialog;
  await replaced.tick(8000);replaced.context.armReadWindow(replaced.context.currentDialog,{until:23000});
  replaced.context.pendingDialogRoute=null;await replaced.tick(15000);assert.equal(replaced.calls.length,0,'old busy timers cannot act on the replacement grant');
  console.log('PASS legacy grant renewal: busy retry, transient failure backoff, one flight, original deadline and supersession');
})().catch(error=>{console.error(error);process.exitCode=1;});
