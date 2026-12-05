const fs = require('node:fs');
const assert = require('node:assert/strict');
const { JSDOM } = require('../.support-test-deps/node_modules/jsdom');

const load = file => fs.readFileSync('docs/'+file, 'utf8');
const settle = async () => {
  for (let tick=0; tick<16; tick++) await new Promise(resolve => setImmediate(resolve));
};
const scope = (provider, channel_id, pipeline_id='', stage_id='', instructions='', groups=false) =>
  ({ provider, channel_id, pipeline_id, stage_id, instructions, allow_group_messages:groups });

(async () => {
  const dom = new JSDOM(load('tenant-app.html'), { url:'https://crm.test/app?view=ai_agents', runScripts:'outside-only' });
  const w = dom.window, d = w.document, $ = id => d.getElementById(id);
  d.querySelectorAll('.view').forEach(node=>node.classList.toggle('active',node.id==='view-ai_agents'));
  w.confirm=()=>true;w.scrollTo=()=>{};w.tenantViewDemand={watch(){}};
  w.tenantProfileSnapshot={member:{tenant_id:'test-tenant',telegram_id:42,role:'owner',active:true},capabilities:{modules:{ai_agents:true}}};
  w.eval(load('tenant-operator-i18n.js'));
  w.tenantI18n.setLanguage('en');
  const oldScopes = [
    scope('connect','wecall-1','','','',true),
    scope('kommo','chat-a','1','a','First rule'),
    scope('kommo','chat-b','1','b','Second rule'),
  ];
  let agent = {id:'agent-saved', name:'Existing', role:'primary', version:1, enabled:true,
    instructions:'Base instruction', mode:'manual', model:'local-model', scopes:oldScopes, safety:{verified_facts:true}};
  const writes = [];
  const ok = result => ({ok:true,status:200,json:async()=>({success:true,result})});
  w.fetch = async (url,opts={}) => {
    const p = new URL(String(url),w.location).pathname;
    if (p.endsWith('/agents/settings')) return ok({enabled:true});
    if (p.endsWith('/simulation/settings')) return ok({});
    if (p.endsWith('/agents/options')) return ok({
      connect_channels:[{id:'wecall-1', name:'WhatsApp 01'},{id:'wecall-3',name:'WhatsApp 03'}],
      external_channels:[{provider:'tiktok',id:'tt',name:'TikTok'}],
      channels:[{id:'chat-a',name:'Kommo A'},{id:'chat-b',name:'Kommo B'}],
      pipelines:[{pipeline_id:'1',name:'Sales'},{pipeline_id:'2',name:'Renewal'}],
      stages:[{pipeline_id:'1',stage_id:'a',name:'New'},{pipeline_id:'1',stage_id:'b',name:'Qualified'},
        {pipeline_id:'2',stage_id:'renew',name:'Renew'}], models:['local-model']
    });
    if (p.endsWith('/dialog-consultations/destinations')) return ok({destinations:[]});
    if (p.endsWith('/agents/agent-saved') && opts.method==='PATCH') {
      const data=JSON.parse(opts.body);
      writes.push(data);
      agent={...agent,...data,version:agent.version+1};
      return ok(agent);
    }
    if (p.endsWith('/agents')) return ok([agent]);
    if (p.endsWith('/pilot')) return ok({});
    throw Error('Unexpected route '+p);
  };
  w.eval(load('tenant-dialog-source-members.js'));
  w.eval(load('tenant-ai-agents.js'));
  await settle();
  d.dispatchEvent(new w.CustomEvent('tenant-ai-edit-created-agent',{detail:{agentId:agent.id}}));
  await settle();
  const save=async()=>{$('aiSaveAgent').click();await settle();};
  const picker=$('aiChannelSelected'), search=picker.querySelector('input[type=search]');
  $('aiAgentName').value='Renamed';
  await save();
  assert.equal(writes.length,1);
  assert.equal('scopes' in writes[0],false,'an unrelated save preserves exact legacy scopes');
  assert.equal('safety' in writes[0],false);
  assert.deepEqual(agent.scopes,oldScopes);
  assert.equal(writes[0].mode,'manual');

  picker.querySelector('.staff-source-toggle').click();
  search.value='03';
  search.dispatchEvent(new w.Event('input'));
  const choices=[...picker.querySelectorAll('.staff-source-option')];
  assert.deepEqual(choices.filter(node=>!node.hidden).map(node=>node.textContent),['WhatsApp · WeCall · WhatsApp 03']);
  choices.find(node=>node.textContent.endsWith('WhatsApp 03')).querySelector('input').click();
  search.value='TikTok';
  search.dispatchEvent(new w.Event('input'));
  choices.find(node=>node.textContent==='TikTok').querySelector('input').click();
  const pipeline=$('aiPipelineCards').querySelector('[data-pipeline]');
  const field=pipeline.querySelector('[data-stage-instruction]');
  field.value='Updated first rule';
  field.dispatchEvent(new w.Event('input',{bubbles:true}));
  await save();
  assert.equal(writes.length,2);
  assert.deepEqual(writes[1].scopes,[
    scope('connect','wecall-1','','','',true), scope('connect','wecall-3'),
    scope('kommo','chat-a','1','a','Updated first rule'),
    scope('kommo','chat-b','1','b','Second rule'), scope('tiktok','tt')
  ]);
  assert.equal(writes[1].mode,'manual');
  assert.equal([...$('aiChannelId').selectedOptions].length,5,'server scopes reload into the same shared picker');
  $('aiAllChannelsEnabled').click();
  assert.equal($('aiChannelPickerArea').hidden,true);
  $('aiAgentMode').value='review';
  $('aiAgentMode').dispatchEvent(new w.Event('change',{bubbles:true}));
  await save();
  assert.equal(writes[2].mode,'review');
  assert.deepEqual(writes[2].scopes[0],{provider:'all_channels'});
  assert.equal(writes[2].response_policy.auto_case_dispatch_enabled,false);
  assert.equal($('aiAgentMode').value,'review');
  assert.equal($('aiReviewBeforeSend'),null);assert.equal($('aiGenerateManually'),null);
  $('aiAllChannelsEnabled').click();
  await save();
  assert.equal(writes[3].scopes.some(row=>row.provider==='all_channels'),false);
  assert.equal(writes[3].mode,'review');
  dom.window.close();
  console.log('PASS mixed WhatsApp/Kommo/TikTok selection, search, old scope retention, stage rule and Manual mode');
})().catch(error=>{console.error(error);process.exitCode=1;});
