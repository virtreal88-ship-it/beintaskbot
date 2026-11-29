const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(path.join(__dirname,'..','docs/tenant-push-sw.js'),'utf8');
const handlers={},shown=[],opened=[],requests=[];
const tenant='00000000-0000-0000-0000-000000000101',scope=tenant+':33',audience='a'.repeat(64);
const id='00000000-0000-0000-0000-000000000123',another='00000000-0000-0000-0000-000000000124';
const route='/app?view=dialogs&open_dialog=1&provider=connect&channel_id=00000000-0000-0000-0000-000000000201&lead_id=41&conversation_id=fixture';
let authorized=true,privateTarget=route;
const self={location:{origin:'https://crm.test'},registration:{
  showNotification:async(title,options)=>shown.push({title,options}),
  getNotifications:async()=>shown.map(item=>({close:()=>{item.closed=true}})),
},clients:{openWindow:async url=>opened.push(url)},addEventListener:(name,handler)=>handlers[name]=handler};
const fetch=async(url,options)=>{
 assert.equal(url,'/api/platform/push/notice');assert.equal(options.credentials,'same-origin');
 const body=JSON.parse(options.body);requests.push(body);
 return {ok:true,json:async()=>({notice:authorized?{scope,...(body.click?{url:privateTarget}:{})}:null})};
};
const vmContext={self,URL,URLSearchParams,fetch,Promise};
let sourceForTest=source;
try{vmContext.indexedDB=require('fake-indexeddb').indexedDB;}catch{
  // The earlier consultation workflow also calls this script without npm's
  // test dependencies. Exercise the same handlers with an in-memory receipt.
  sourceForTest+='\nconst testReceipts=new Set();incomingReceipts=async(id,release=false)=>{if(release){testReceipts.delete(id);return false;}if(testReceipts.has(id))return false;testReceipts.add(id);return true;};';
}
vm.runInNewContext(sourceForTest,vmContext);

function run(name,event){
 let work;
 handlers[name]({...event,waitUntil:promise=>{work=promise}});
 return work;
}
function push(notification_id){
 return run('push',{data:{json:()=>({kind:'crm_notice',event:'incoming_message',audience,notification_id,
   title:'private name +900000000',body:'private preview',url:'https://invalid.test'})}});
}
function poll(message_id){
 return run('message',{source:{url:'https://crm.test/app'},data:{type:'crm-incoming-check',scope,message_id}});
}
function click(data){
 return run('notificationclick',{notification:{data,close(){}}});
}
(async()=>{
 await Promise.all([poll(id),poll(id),push(id)]);
 assert.equal(shown.length,1,'Fallback from two tabs and push display only once');
 assert.equal(shown[0].title,'CRM Smart Assistant');
 assert.equal(shown[0].options.body,'Yeni mesaj var. Kabinetdə yoxlayın.');
 assert.equal(shown[0].options.tag,'crm-message-'+id);
 assert.equal(shown[0].options.data.url,undefined);
 assert(!JSON.stringify(shown).includes('private'));
 await click(shown[0].options.data);
 assert.equal(opened[0],route);
 assert.equal(requests.at(-1).click,true,'Click rechecks the latest grant');
 authorized=false;
 await click(shown[0].options.data);
 await push(another);
 assert.equal(opened.length,1);
 assert.equal(shown.length,1,'A switched/revoked session cannot display a queued push');
 authorized=true;
 privateTarget='https://invalid.test/app?view=dialogs';
 await click(shown[0].options.data);
 assert.equal(opened.at(-1),'/app','An untrusted result cannot leave the CRM origin');
 privateTarget=route;
 await push(another);
 assert.equal(shown.length,2);
 assert.notEqual(shown[0].options.tag,shown[1].options.tag);
 await run('message',{source:{url:'https://crm.test/app'},data:{type:'crm-push-signout'}});
 assert(shown.every(item=>item.closed));
 await click({url:'https://invalid.test/app?view=dialogs'});
 assert.equal(opened.at(-1),'/app','An old notification cannot take the user directly to a customer route');
 console.log('PASS: one incoming banner across tabs and Web Push, no preview, rechecked click, active account and signout.');
})().catch(error=>{console.error(error);process.exitCode=1;});
