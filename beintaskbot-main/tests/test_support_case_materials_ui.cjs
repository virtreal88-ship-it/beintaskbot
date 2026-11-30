const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const settle=async()=>{for(let i=0;i<15;i++)await new Promise(resolve=>setImmediate(resolve));};
const ok=result=>({ok:true,json:async()=>({success:true,result})});
const ticket={id:'10000000-0000-4000-8000-000000000001',lead_id:41,channel_id:'channel-a',conversation_id:'client',status:'in_progress',assigned_to:11,contact_name:'Synthetic customer',channel_name:'Synthetic WhatsApp',description:'Employee description',next_steps:'Employee next step',priority:'normal',created_at:'2026-11-01T12:00:00Z'};
(async()=>{
 const dom=new JSDOM('<section id="view-support"><div id="operatorSupport"></div></section>',{url:'https://crm.test/app',runScripts:'outside-only'}),w=dom.window,d=w.document,calls=[];
 const member={tenant_id:'company-a',telegram_id:11,role:'owner',display_name:'Support'};
 const action={id:'message:synthetic',kind:'message_sent',message_kind:'text',at:'2026-11-01T12:02:00Z',actor_name:'Support'};
 w.tenantOperator={member,hasRight:()=>true,messageMarkup(){assert.fail('Overview must not render conversation messages');}};
 w.HTMLElement.prototype.scrollIntoView=function(){};
 w.fetch=async(url,init={})=>{
  calls.push({url,init});
  const parsed=new URL(url,'https://crm.test');
  if(parsed.pathname==='/api/platform/me')return{ok:true,json:async()=>({member})};
  if(parsed.pathname==='/api/platform/ai/support-tickets'&&parsed.search)return ok({tickets:[ticket],members:[{telegram_id:11,display_name:'Support'}],channels:[],next_offset:null});
  if(parsed.pathname==='/api/platform/ai/support-tickets/'+ticket.id){
   assert.equal(parsed.searchParams.get('case_activity'),'1','the overview requests the factual action log');
   assert.equal(parsed.searchParams.has('card_history'),false,'the retired acceptance interval is not requested');
   assert.equal(parsed.searchParams.has('compact_card'),false);
   assert.equal(parsed.searchParams.has('before'),false);
   return ok({ticket,capabilities:{update:true},activity:{available:true,events:[action],omitted:false},messages:[],next_before:null});
  }
  if(parsed.pathname.endsWith('/public-shares'))return ok([]);
  if(parsed.pathname.endsWith('/dialogs/history')||parsed.pathname.endsWith('/messages')||parsed.pathname.includes('/crm/chat/attachment'))
   throw Error('Overview must not fetch dialogue history or media');
  return ok({});
 };
 w.tenantCaseConsultations={mount(){assert.fail('The developer form is not part of the overview');}};
 w.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-operator-i18n.js'),'utf8'));
 w.eval(fs.readFileSync(path.join(__dirname,'../docs/tenant-support-inbox.js'),'utf8'));
 await settle();
 d.querySelector('[data-support-id]').click();await settle();
 assert.equal(d.querySelector('#supportTab-overview').getAttribute('aria-selected'),'true');
 assert.equal(d.querySelector('#supportHistory'),null,'the case overview has no acceptance-to-creation transcript');
 assert.equal(d.querySelector('#supportCaseMaterials'),null,'the old material picker is removed');
 assert.equal(d.querySelector('#caseMediaLoad'),null);
 assert.equal(d.querySelector('#supportDescription').value,'Employee description');
 assert.equal(d.querySelector('#supportNextSteps').value,'Employee next step');
 assert.match(d.querySelector('#supportActionLog').textContent,/Написал клиенту/);
 assert.match(d.querySelector('#supportActionLog').textContent,/Support/);
 assert.equal(calls.filter(call=>String(call.url).includes('case_activity=1')).length,1);
 assert.equal(calls.some(call=>String(call.url).includes('card_history=1')),false);
 assert.equal(calls.some(call=>String(call.url).includes('/dialogs/history')),false);
 assert.equal(calls.some(call=>String(call.url).includes('/messages')),false);
 assert.equal(calls.some(call=>String(call.url).includes('/crm/chat/attachment')),false);
 dom.window.close();console.log('PASS: case overview uses the factual action log and does not fetch the retired message transcript or media');
})().catch(error=>{console.error(error);process.exitCode=1;});
