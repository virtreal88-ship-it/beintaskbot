const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');const html=fs.readFileSync('docs/tenant-app.html','utf8');
const source=html.slice(html.indexOf('  function loadDeals(refresh='),html.indexOf("  document.addEventListener('tenant-kommo-deal-contact-changed'"));
(async()=>{const urls=[],search={value:''},state={view:'deals',deals:[]};let pipeline='';const rows=(n)=>Array.from({length:n},(_,j)=>({kommo_lead_id:j+1}));const context=vm.createContext({
URLSearchParams,$:name=>name==='dealSearch'?search:{},state,dealFeedEpoch:1,dealsBusy:false,dealsFlights:new Map(),dealOffset:0,dealQuery:'',dealKommoPipeline:'',dealTotal:0,dealFeeds:{},dealLoaded:{},dealReadAt:{},dealWarnings:{},dealDenied:{},dealReadFailed:{},dealsReadSerial:0,window:{},kommoDealConnection:()=>false,dealFeedScope:()=>({tenant:'fixture',actor:11}),dealFeedCurrent:()=>true,dealFeedAllowed:()=>true,showsDealSource:()=>true,selectedKommoPipeline:()=>pipeline,setLoading(){},renderDealFeeds(){},dealFeedCopy:()=>({stale:'stale'}),
api:async url=>{const q=new URL(url,'https://fixture.invalid').searchParams;urls.push(q);return q.has('native_placement_pipeline')?{deals:rows(69),total:69}:{deals:rows(100),total:7082};}});
const load=vm.runInContext(source+'\nloadDeals',context);
await load();assert.equal(urls[0].has('native_placement_pipeline'),false);assert.equal(state.deals.length,100);
pipeline='native-example';await load();assert.equal(urls[1].get('native_placement_pipeline'),'native-example');assert.equal(state.deals.length,69);assert.equal(context.dealTotal,69);
await load(false,true);assert.equal(urls.length,2);
pipeline='';await load();assert.equal(urls[2].has('native_placement_pipeline'),false);assert.equal(state.deals.length,100);
console.log('PASS snapshot board: 69 matched rows loaded directly, source filter and pagination reset');})().catch(e=>{console.error(e);process.exitCode=1});
