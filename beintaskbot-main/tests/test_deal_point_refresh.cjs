const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const html=fs.readFileSync('docs/tenant-app.html','utf8');
const point=html.slice(html.indexOf('  const dealBoardRowReads='),html.indexOf('  function refreshChangedKommoCard'));
const requests=[],tenant={epoch:1,tenant:'tenant-a',actor:21};
let filters={query:'Əli',pipeline:'p1',source:'all'},renders=0;
const a={id:'a',title:'Original',updated_at:'2026-12-01T12:00:00Z'},
      b={id:'b',title:'Other',updated_at:'2026-12-02T12:00:00Z'};
const kommo=[{kommo_lead_id:7,name:'Original'},{kommo_lead_id:8,name:'Untouched'}];
const cx={URLSearchParams,state:{deals:kommo},dealFeeds:{native:[b,a],kommo},dealLoaded:{native:true,kommo:true},
  dealDenied:{},dealWarnings:{},dealActive:'all',dealPipeline:'all',dealPrefSerial:1,nativeDealPipeline:'p1',
  dealKommoPipeline:'p1',nativeDealQuery:'Əli',dealQuery:'Əli',nativeDealsOffset:50,
  dealsBusy:false,dealOffset:100,dealTotal:300,dealsReadSerial:0,dealsFlights:new Map(),
  nativeDealsBusy:false,nativeDealsSerial:0,nativeDealOutcome:'open',nativeLoadedOutcome:'open',dealAllowed:true,dealFeedScope:()=>({...tenant}),
  dealFeedCurrent:s=>Object.keys(tenant).every(key=>tenant[key]===s[key]),
  dealFeedAllowed:()=>cx.dealAllowed,showsDealSource:s=>filters.source==='all'||s===filters.source,
  dealSearchValue:()=>filters.query,selectedNativePipeline:()=>filters.pipeline,selectedKommoPipeline:()=>filters.pipeline,
  setLoading(){},$:()=>({}),renderDealNotice(){},dealFeedCopy:()=>({stale:'stale'}),renderDealFeeds:()=>{renders++},
  api:(path,options)=>new Promise((resolve,reject)=>requests.push({url:new URL(path,'https://fixture.test'),options,resolve,reject}))};
const refresh=vm.runInNewContext(point+';refreshDealBoardRow',cx);
const check=(req,pathname,params)=>{
  assert.equal(req.url.pathname,pathname);
  assert.deepEqual(Object.fromEntries(req.url.searchParams),params);
  assert.equal(req.options.cache,'no-store');
};
const expected={expected_tenant_id:'tenant-a',expected_user_id:'21',board_row:'1',search:'Əli'};
(async()=>{
  const old=refresh('native','a'),recent=refresh('native','a');
  assert.equal(requests.length,2);
  for(const req of requests)check(req,'/api/platform/crm/native/deals/a',{...expected,pipeline_id:'p1',outcome:'open'});
  requests[1].resolve({deal:{...a,title:'Newer',updated_at:'2026-12-03T12:00:00Z'}});
  await recent; requests[0].resolve({deal:{...a,title:'Older'}});
  await old;
  assert.deepEqual(cx.dealFeeds.native.map(x=>x.title),['Newer','Other']);
  assert.equal(cx.dealFeeds.native[1],b);
  const prevTenant=refresh('native','a');tenant.epoch++;
  requests.at(-1).resolve({deal:{...a,title:'Wrong tenant'}});await prevTenant;
  assert.equal(cx.dealFeeds.native[0].title,'Newer');
  const prevSource=refresh('native','a');filters.source='kommo';cx.dealPrefSerial++;filters.source='all';
  requests.at(-1).resolve({deal:null});await prevSource;
  assert.equal(cx.dealFeeds.native[0].title,'Newer');
  const wrongId=refresh('native','a');requests.at(-1).resolve({deal:{...b,title:'Wrong id'}});await wrongId;
  assert.equal(cx.dealFeeds.native[1],b);
  const leave=refresh('kommo',7);
  check(requests.at(-1),'/api/platform/crm/deal',{...expected,lead_id:'7',native_placement_pipeline:'p1'});
  requests.at(-1).resolve({deal:null});await leave;
  assert.deepEqual(kommo,[{kommo_lead_id:8,name:'Untouched'}]);
  assert.equal(cx.dealOffset,99);assert.equal(cx.dealTotal,299);
  await refresh('kommo',7);
  assert.equal(cx.dealOffset,99);assert.equal(cx.dealTotal,299);
  assert.equal(requests.length,6);
  assert.equal(renders,2);
  // The production save/link entry points must not trigger a collection reload.
  assert.match(html,/modal\.dispatchEvent\(new Event\('deal-feed-refresh'\)\);void refreshDealBoardRow\('native',x\.id,boardScope\)/);
  assert.match(html,/modal\.dispatchEvent\(new Event\('deal-dialogues-refresh'\)\);void refreshDealBoardRow\('native',x\.id,boardScope\)/);
  assert.match(html,/if\(id\)void refreshDealBoardRow\('native',savedId,boardScope\);\s*else if\(nativeAction\('deals','view'\)\)await loadNativeDeals/);
  assert.match(html,/void refreshDealBoardRow\('kommo',leadId\)/);
  const card=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8');
  assert.match(card,/status\.textContent='';saved=true;window\.tenantCrmSaveFeedback\?\.saved\(\);\s*document\.dispatchEvent\(new CustomEvent\('tenant-kommo-deal-contact-changed',\{detail:\{identity,leadId:deal\.kommo_lead_id\}/);
  console.log('PASS exact board row URLs, native sort, same-ID race, identity/filter scope, unmatched count and save wiring');
})().catch(err=>{console.error(err);process.exitCode=1;});
