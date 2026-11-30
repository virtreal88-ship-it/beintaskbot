const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const settle=async()=>{for(let i=0;i<15;i++)await new Promise(resolve=>setImmediate(resolve));};
const ok=result=>({ok:true,json:async()=>({success:true,result})});
const ticket={id:'10000000-0000-4000-8000-000000000001',lead_id:41,channel_id:'channel-a',conversation_id:'client',status:'new',summary_state:'unavailable'};
const text={id:'10000000-0000-4000-8000-000000000002',external_id:'connect:text',message_type:'text',body:'Current issue',direction:'incoming',created_at:'2026-11-01T12:02:00Z'};
const audio={id:'10000000-0000-4000-8000-000000000003',external_id:'connect:audio',message_type:'audio',body:'',direction:'incoming',created_at:'2026-11-01T12:01:00Z'};
const laterText={id:'10000000-0000-4000-8000-000000000005',external_id:'connect:followup',message_type:'text',body:'Customer provided another detail',direction:'incoming',created_at:'2026-11-01T12:03:00Z'};
const video={id:'10000000-0000-4000-8000-000000000004',external_id:'connect:video',message_type:'video',body:'',direction:'incoming',created_at:'2026-11-01T12:00:00Z'};
(async()=>{
 const dom=new JSDOM('<section id="view-support"><div id="operatorSupport"></div></section>',{url:'https://crm.test/app',runScripts:'outside-only'}),w=dom.window,d=w.document,calls=[];
 const member={tenant_id:'company-a',telegram_id:11,role:'owner'};
 w.tenantOperator={member,hasRight:()=>true,messageMarkup(items,route,options){
  assert.equal(options.readOnly,true);assert.equal(route.channel_id,ticket.channel_id);
  return items.map(item=>'<article data-message-id="'+item.id+'"></article>').join('');
 }};
 w.HTMLElement.prototype.scrollIntoView=function(){};
 let failDetail=false,failEarlier=false;
 w.fetch=async(url,init={})=>{
  calls.push({url,init});
  const parsed=new URL(url,'https://crm.test');
  if(url==='/api/platform/me')return{ok:true,json:async()=>({member})};
  if(parsed.pathname==='/api/platform/ai/support-tickets/'+ticket.id){
   assert.equal(parsed.searchParams.get('card_history'),'1');
   if(parsed.searchParams.has('before')){
    assert.equal(parsed.searchParams.get('before'),'older');
    return failEarlier?{ok:false,status:503,json:async()=>({success:false,error:'Earlier messages unavailable'})}:ok({ticket,messages:[audio,text],next_before:null});
   }
   return failDetail?{ok:false,status:503,json:async()=>({success:false,error:'Case history unavailable'})}:ok({ticket,messages:[text],next_before:'older'});
  }
  if(url==='/api/platform/ai/support-tickets/'+ticket.id+'/messages')return init.method==='POST'?ok({attached_message_ids:[video.id,laterText.id]}):ok({messages:[video,laterText],next_before:null});
  if(url.endsWith('/public-shares'))return ok([]);
  return ok({tickets:[ticket],members:[{telegram_id:11,display_name:'Owner'}],next_offset:null});
 };
 w.tenantCaseConsultations={mount(){assert.fail('Legacy consultation form cannot mount inside the case card');}};
 w.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-operator-i18n.js'),'utf8'));w.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-support-inbox.js'),'utf8'));
 await settle();d.querySelector('[data-support-id]').click();await settle();
 assert.equal(d.querySelector('#supportSummary'),null,'removed AI actions are not mounted');
 assert.equal(d.querySelector('#supportCaseMaterials'),null);assert.equal(d.querySelector('#supportOperatorContext'),null);
 const historyIds=()=>Array.from(d.querySelectorAll('#supportHistory [data-message-id]'),node=>node.dataset.messageId);
 assert.deepEqual(historyIds(),[text.id]);
 assert.equal(d.querySelector('#supportPanel-history textarea:not(#supportDescription,#supportNextSteps)'),null,'case history has no reply composer');
 assert.equal(d.querySelector('#supportDescription').readOnly,true);
 assert.equal(d.querySelector('#supportNextStepsField').hidden,true);
 d.querySelector('#supportEditDescription').click();
 assert.equal(d.querySelector('#supportDescription').readOnly,false);
 d.querySelector('#supportDescription').value='Keep my draft';d.querySelector('#supportDescription').dispatchEvent(new w.Event('input',{bubbles:true}));
 failEarlier=true;d.querySelector('#supportEarlier').click();await settle();
 assert.equal(d.querySelector('#supportDialogueNotice').textContent,'Earlier messages unavailable');
 assert.deepEqual(historyIds(),[text.id]);failEarlier=false;
 d.querySelector('#supportEarlier').click();await settle();
 assert.deepEqual(historyIds(),[audio.id,text.id],'period history deduplicates overlapping pages');
 assert.equal(d.querySelector('#supportDescription').value,'Keep my draft','pagination preserves staff edits');
 assert.equal(d.querySelector('#caseMediaLoad'),null,'manual material selection is removed');
 assert.equal(calls.some(call=>call.url.endsWith('/messages')),false,'no manual material picker API calls');
 assert.equal(calls.some(call=>call.url.includes('/crm/chat/attachment')),false,'material listing never downloads bytes');
 const changed=()=>d.dispatchEvent(new w.CustomEvent('tenant-dialog-state',{detail:{route:{lead_id:ticket.lead_id,channel_id:ticket.channel_id,conversation_id:ticket.conversation_id}}}));
 const before=calls.length;
 d.dispatchEvent(new w.CustomEvent('tenant-dialog-state',{detail:{route:{lead_id:ticket.lead_id,channel_id:'other',conversation_id:ticket.conversation_id}}}));
 await settle();assert.equal(calls.length,before,'another route is not a case refresh');
 assert.equal(d.querySelector('#supportDescription').value,'Keep my draft');
 Object.assign(ticket,{agent_id:'agent-a',summary_available:false,summary_state:'generating',summary_current:false,summary:''});
 changed();await settle();
 assert.equal(d.querySelector('#supportSummaryHistorical'),null,'a pending summary is not a historical result');
 assert.equal(d.querySelector('#supportSummary'),null,'a generating summary cannot be retried');
 failDetail=true;changed();await settle();
 assert.equal(d.querySelector('#supportDetail').hidden,false);
 assert.equal(d.querySelector('#supportDetailNotice').textContent,'Case history unavailable','detail loading errors remain in the selected card');
 assert.equal(d.querySelector('#supportDescription'),null,'the failed response cannot show stale case content');
 const failed=calls.at(-1);
 failDetail=false;d.querySelector('#supportRetry').click();await settle();
 assert(calls.slice(calls.indexOf(failed)+1).some(call=>call.url===failed.url),'retry keeps the same case and read scope');
 assert.equal(d.querySelector('#supportDescription').value,'Keep my draft');
 dom.window.close();console.log('PASS: pinned case history, pagination, removed material/AI controls and modal errors');
})().catch(error=>{console.error(error);process.exitCode=1;});
