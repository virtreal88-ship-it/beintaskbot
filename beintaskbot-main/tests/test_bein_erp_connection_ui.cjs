const assert=require('node:assert/strict'),fs=require('node:fs');
const {JSDOM}=require('../.support-test-deps/node_modules/jsdom');
const dom=new JSDOM('<div id="integrationSettingsHost"></div>',{runScripts:'outside-only',url:'https://crm.example/app'});
const {window}=dom;
const profile={member:{tenant_id:'T',telegram_id:7},integrations:[{provider:'beinsystems',status:'not_connected',management_actions:{create:true,view:true}}]};
let activate;const requests=[];
window.tenantViewDemand={watch:w=>{if(w.provider==='beinsystems')activate=w.activate;}};
window.fetch=async(path,options)=>{
  requests.push([path,JSON.parse(options.body)]);
  return {ok:true,json:async()=>({success:true,integration:{status:'connected'},message:'Filiallar: North, South · Anbarlar: One, Two'})};
};
window.eval(fs.readFileSync(require.resolve('../docs/tenant-shared-integration-settings.js'),'utf8'));
activate(profile);
const panel=window.document.getElementById('sharedIntegration-beinsystems');
const click=(name)=>[...panel.querySelectorAll('button')].find(b=>b.textContent===name).click();
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
 assert.equal(panel.querySelector('[data-branch]'),null);
 click('Tokeni saxla');await tick();assert.equal(requests.length,0);
 panel.querySelector('[data-url]').value='https://erp.example/';
 panel.querySelector('[data-key]').value='bei_int_fixture_1234567890';
 click('Tokeni saxla');await tick();
 assert.deepEqual(requests[0],['/api/platform/integrations/beinsystems',{action:'connect',token:'bei_int_fixture_1234567890',base_url:'https://erp.example/',expected_tenant_id:'T',expected_user_id:7}]);
 assert.match(panel.querySelector('[data-message]').textContent,/North, South.*One, Two/);
 assert.equal(panel.querySelector('[data-key]').value,'');
})().catch(error=>{console.error(error);process.exitCode=1;}).finally(()=>dom.window.close());
