const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
process.env.TZ='Asia/Baku';
const document=new JSDOM('<main></main>').window.document,chat=document.querySelector('main');
const source=fs.readFileSync('docs/tenant-operator-dialogs.js','utf8');
const scope={document, i18n:{language:'ru',date:stamp=>new Date(stamp).toLocaleString('ru-RU')},
  esc:value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),
  t:x=>x,messageAuthor:m=>m.author_name||'Client',replyText:x=>x,quotedMessagePreview:m=>m.body,
  deliveryMarkup:()=>'<i data-delivery>✓</i>',copyControlMarkup:()=>'<button data-copy-message>Copy</button>',
  currentPage:null};
vm.createContext(scope);
vm.runInContext(source.slice(source.indexOf('  function missedCallLabel('),source.indexOf('\n  function rememberDialogHistory')),scope);
const group={provider:'connect',channel_id:'channel-a',conversation_id:'123@g.us',customer_kind:'group'};
const direct={...group,conversation_id:'12025550100@s.whatsapp.net',customer_kind:'contact'};
const row={id:'client',direction:'incoming',source:'connect',message_type:'text',participant_jid:'12025550101@s.whatsapp.net',
  participant_phone:'+12025550101',
  author_type:'participant',author_name:'Test <Client>',body:'Original',provider_message_id:'client-local',
  happened_at:'2026-10-12T20:24:51Z',sources:[{direction:'incoming',channel_name:'Texniki Dəstək'},{direction:'incoming',channel_name:'Nizami Qasımov'}],
  wa_peer_reactions:[{emoji:'👍',count:2}]};
const reply={...row,id:'reply',direction:'outgoing',author_type:'employee',author_name:'Nuranə',
  participant_jid:'12025550102@s.whatsapp.net',sending_number:'+12025550102',provider_message_id:'reply-local',
  quoted_provider_message_id:'client-local',happened_at:'2026-10-12T20:25:51Z',
  sources:[{direction:'outgoing',channel_name:'Texniki Dəstək'}]};
const render=(items,route=group)=>scope.messageMarkup(items,route,{readOnly:true});
chat.innerHTML=render([row,reply]);
const get=(id,selector)=>chat.querySelector('[data-message-id="'+id+'"]').querySelector(selector);
assert.equal(get('client','.operator-message-origin').textContent,'Test <Client>· +12025550101');
assert.equal(get('client','.operator-message-actions time').textContent,'00:24');
assert.equal(get('client','.operator-message-details').open,false);
assert.match(get('client','.operator-message-details').textContent,/13\.10\.2026, 00:24:51/);
assert.equal(get('client','.operator-message-details [data-group-source=incoming]').textContent,'Получено в: Texniki Dəstək, Nizami Qasımov');
assert.equal(get('client','footer > .operator-message-actions > [data-whatsapp-reactions]').textContent,'👍 2');
assert.equal(get('reply','.operator-quote-author').textContent,'Test <Client> · +12025550101');
assert.equal(get('reply','.operator-quote-preview').textContent,'Original');
assert.equal(get('reply','.operator-message-origin').textContent,'Nuranə');
assert.match(get('reply','.operator-message-details').textContent,/\+12025550102/);
assert(get('reply','[data-message-footer-actions] [data-delivery]'));
assert(get('reply','[data-message-footer-actions] [data-copy-message]'));
assert(!render([row,reply],direct).includes('+12025550101'),'personal routes do not repeat client phone');
const {participant_phone,...unconfirmed}=row;
assert(!render([{...unconfirmed,participant_jid:'12025550101@lid'}]).includes(participant_phone),'privacy alias is not a phone');
const altRow={...row,participant_jid:'12345678901@lid',participant_alt:'12025550101@s.whatsapp.net'};
chat.innerHTML=render([altRow,reply]);
assert.equal(get('client','.operator-message-participant-phone').textContent,'· +12025550101');
assert.equal(get('reply','.operator-quote-author').textContent,'Test <Client> · +12025550101');
assert(!render([altRow,reply],direct).includes('+12025550101'),'never show the alternate phone in a direct chat');
assert(!render([{...altRow,participant_phone:undefined}]).includes(participant_phone),'the browser does not use an alternate JID as phone evidence');
assert(!render([{...unconfirmed,participant_alt:'12025550199@c.us'}]).includes(participant_phone),'conflicting phone addresses are not proof');
assert(render([{...row,participant_jid:'12345678901@lid'}]).includes(participant_phone),'the confirmed phone can accompany a bare LID');

assert(!render([{...row,author_type:'employee'}]).includes('+12025550101'),'employee is not a customer');
assert(!render([{...row,source_channel_id:'other'},reply]).includes('operator-quote-author'),'do not resolve a same-ID quote on another channel');
const jumpHost=document.createElement('section');
const wrongChannel={...row,id:'wrong-channel',source_channel_id:'channel-b',body:'Wrong channel'};
const wrongConversation={...row,id:'wrong-conversation',source_conversation_id:'other@g.us',body:'Wrong group'};
const jumped=[];
const clickQuote=(items,exclude)=>{
  jumpHost.innerHTML=render(items);
  if(exclude)jumpHost.querySelector(`[data-message-id="${exclude}"]`).remove();
  for(const node of jumpHost.querySelectorAll('[data-message-id]'))node.scrollIntoView=()=>jumped.push(node.dataset.messageId);
  scope.bindHistoryMessages(jumpHost,items,()=>true);
  jumpHost.querySelector('[data-quote-jump]').click();
};
clickQuote([wrongChannel,wrongConversation,row,reply]);
assert.deepEqual(jumped,['client'],'jump must go to the same source/conversation as the preview, not first provider ID');
clickQuote([wrongChannel,wrongConversation,row,reply],'client');
clickQuote([wrongChannel,wrongConversation,reply]);
assert.match(jumpHost.querySelector('[data-quote-jump]').textContent,/не загружено/);
clickQuote([{...row,id:'duplicate'},row,reply]);
assert.deepEqual(jumped,['client'],'an unloaded original or ambiguous ID must not jump to a different row');
scope.chat=chat;
const days=()=>{vm.runInContext('syncMessageDays(chat)',scope);return [...chat.querySelectorAll('[data-message-day]')];};
assert.equal(days().length,1);
chat.insertAdjacentHTML('afterbegin',render([{...row,id:'same',happened_at:'2026-10-12T20:00:00Z'}]));
assert.equal(days().length,1,'prepended same-day page moves divider rather than duplicating it');
assert.equal(days()[0].nextElementSibling.dataset.messageId,'same');
chat.insertAdjacentHTML('afterbegin',render([{...row,id:'older',happened_at:'2026-10-12T19:59:59Z'}]));
chat.insertAdjacentHTML('beforeend',render([{...row,id:'newer',happened_at:'2026-10-13T20:00:00Z'}]));
assert.deepEqual(days().map(d=>d.nextElementSibling.dataset.messageId),['older','same','newer']);
for(const language of ['ru','az','en']){
  scope.i18n.language=language;
  assert.deepEqual(days().map(d=>d.textContent),['12.10.2026','13.10.2026','14.10.2026']);
  assert.equal(days()[1].getAttribute('aria-label'),'13.10.2026');
}
const RealDate=Date;const asOf=new RealDate('2026-10-14T01:00:00+04:00');
scope.Date=class extends RealDate{constructor(...args){super(...(args.length?args:[asOf.getTime()]));}};
scope.i18n.language='az';
assert.deepEqual(days().map(d=>d.textContent),['12.10.2026','Dünən','Bu gün']);
assert.equal(days()[2].title,'14.10.2026');
vm.runInContext(source.slice(source.indexOf('  function formatDialogListTime('),source.indexOf('  function isSelectedMergeCard(')),scope);
for(const [language,today,yesterday] of [['ru','Сегодня','Вчера'],['az','Bu gün','Dünən'],['en','Today','Yesterday']]){
  scope.i18n.language=language;
  assert.equal(scope.formatDialogListTime('2026-10-13T20:00:00Z'),today);
  assert.equal(scope.formatDialogListTime('2026-10-13T19:59:59Z'),yesterday);
  assert.equal(scope.formatDialogListTime('2026-10-12T19:59:59Z'),'12.10.2026');
  assert.equal(scope.formatDialogListTime('invalid'),'');
}
delete scope.Date;
scope.i18n.language='ru';
const details=get('reply','.operator-message-details');details.open=true;
assert.equal(days().length,3);assert.equal(get('reply','.operator-message-details'),details,'date update preserves open details');
assert.match(source,/\.operator-reaction-row\{display:flex;justify-content:flex-end/);
console.log('PASS compact message footer, exact group phone/quotes, full routing details, reactions and day boundaries');
