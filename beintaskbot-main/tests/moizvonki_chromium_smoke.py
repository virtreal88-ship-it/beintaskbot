"""Browser contract for the actual timeline event/player code, without a provider."""
from pathlib import Path
import os
import shlex
from playwright.sync_api import sync_playwright
from tempfile import TemporaryDirectory

text = (Path(__file__).resolve().parents[1]/'docs/tenant-operator-dialogs.js').read_text()
event_code = text[text.index('  function retainMoizvonki('):text.index('  function retainOperatorEvents(')]
placement = text[text.index('  function placeOperatorEvents('):text.index('    if(Number.isFinite(omission)){', text.index('  function placeOperatorEvents('))]
with TemporaryDirectory() as tmp:
    file = Path(tmp)/'smoke.html'
    file.write_text('''<!DOCTYPE html><html><body><div id="chat"><div data-message-id="msg">Existing message</div></div>
<output id="result">FAIL</output><script>
const timelineStamp=value=>Date.parse(value),i18n={language:'ru',date:s=>s},
operatorEventOrder=(a,b)=>timelineStamp(a.at)-timelineStamp(b.at),boundedOperatorEvents=(p,a)=>a,
retainAiActivity=()=>{},retainCaseCreatedEvents=()=>{},messageClock=s=>s,syncMessageDays=()=>{},
aiActivityLabels={}, member={tenant_id:'test-tenant',telegram_id:1};
let plays=0;HTMLMediaElement.prototype.play=function(){plays++;return Promise.resolve()};
''' + event_code + placement + '''
return true;
}
const chat=document.querySelector('#chat'), call='0f887137-6673-4569-a99b-d41021539c33',
route={channel_id:'chan',lead_id:'43',conversation_id:'peer'},
callItem={id:call,happened_at:'2026-12-14T12:02:00Z',moizvonki_call:{direction:'incoming',status:'answered',duration_seconds:29,recording_available:true}},
page={dialog:route,messages:[{id:'msg',happened_at:'2026-12-14T12:05:00Z'}],moizvonki_calls:[callItem]};
const check=(v,msg)=>{if(!v)throw Error(msg)};
try{
  placeOperatorEvents(chat,page);
  check(chat.children[0].dataset.operatorTimelineEvent==='moizvonki:'+call,'relative order');
  check(chat.children[0].textContent.includes('0:29'),'duration');
  check(!chat.querySelector('audio')&&plays===0,'no audio before click');
  retainMoizvonki(page,{moizvonki_calls:[callItem]});
  placeOperatorEvents(chat,page);
  check(chat.querySelectorAll('[data-operator-timeline-event]').length===1,'replay dedup');
  chat.querySelector('button').click();
  check(plays===1&&chat.querySelector('audio').src.includes('/calls/'+call+'/audio?'),'player');
  retainMoizvonki(page,{moizvonki_calls:[]});
  placeOperatorEvents(chat,page);
  check(!chat.querySelector('audio'),'access removal');
  document.querySelector('#result').textContent='PASS_MOIZ_PLAYER';
}catch(e){document.querySelector('#result').textContent=e.message;}
</script></body></html>''')
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get('MOIZ_CHROMIUM','/usr/bin/chromium'),
            args=shlex.split(os.environ.get('MOIZ_CHROMIUM_ARGS','')),timeout=10000)
        try:
            page=browser.new_page()
            page.goto(file.as_uri())
            result=page.locator('#result').text_content()
            assert result=='PASS_MOIZ_PLAYER', result
        finally:
            browser.close()
    print('Chromium timeline, replay, click-to-play and removal: PASS')
