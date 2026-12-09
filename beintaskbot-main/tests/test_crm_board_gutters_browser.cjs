const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const shell=fs.readFileSync('docs/tenant-app.html','utf8');
const styles=[...shell.matchAll(/<style[^>]*>[\s\S]*?<\/style>/g)].map(m=>m[0]).join('');
const theme=fs.readFileSync('ui/src/app-theme.css','utf8');
const markup=`<!doctype html><html data-chakra-ui="ready"><head>${styles}<style>${theme}</style></head>
<body data-app-ui="kwid"><div class="shell"><aside></aside><main>
<section id="view-deals" class="view"><div class="top">Deals</div>
<div id="kommoDealSourcePanel" class="deal-source-panel"><div id="dealsList" class="table"></div></div>
<article id="nativeDealSourcePanel" class="panel deal-source-panel"><div id="nativeDealsList" class="table"></div></article></section>
<section id="view-tasks" class="view"><div class="top">Tasks</div><article class="panel task-source-panel"><div id="allTasksList" class="table"></div></article></section>
<section id="view-dialogs" class="view"><div id="operatorDialogs"></div></section>
<section id="view-support_cases" class="view"><div id="supportCases"></div></section>
<section id="view-customers" class="view"><div class="top">Customers</div><div id="customersList" class="table"></div></section>
</main></div></body></html>`;
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
  for(const width of [390,768,1366,1920,2560]){
   const page=await browser.newPage({viewport:{width,height:850}});
   try {
    await page.setContent(markup);
    for(const collapsed of [false,true]) for(const [view,ids] of Object.entries({deals:['dealsList','nativeDealsList'],tasks:['allTasksList'],dialogs:['operatorDialogs'],support_cases:['supportCases'],customers:['customersList']})){
     for(const mode of ['board','table']){
      const measured=await page.evaluate(({collapsed,view,ids,mode})=>{
       document.body.dataset.sidebar=collapsed?'collapsed':'expanded';
       document.querySelectorAll('main > .view').forEach(n=>n.classList.toggle('active',n.id==='view-'+view));
       for(const id of ids)document.getElementById(id).innerHTML='<div data-scroll-area style="overflow-x:auto;max-width:100%">'+(mode==='table'
         ?'<table style="min-width:2600px"><tr><td>Example</td></tr></table>'
         :'<div style="width:2600px;height:28px">Example</div>')+'</div>';
       const main=document.querySelector('main'),css=getComputedStyle(main),bounds=main.getBoundingClientRect();
       const sidebar=document.querySelector('aside').getBoundingClientRect();
       return {mainLeft:bounds.left,sidebarRight:sidebar.right,mainRight:bounds.right,client:document.documentElement.clientWidth,
        pageWidth:document.documentElement.scrollWidth,padding:css.paddingLeft,maxWidth:css.maxWidth,
        hosts:ids.map(id=>{const el=document.getElementById(id),r=el.getBoundingClientRect();const scroll=el.firstElementChild;return {left:r.left,right:r.right,scrolls:scroll.scrollWidth>scroll.clientWidth};})};
      },{collapsed,view,ids,mode});
      if((width>760&&['deals','tasks'].includes(view))||(width>900&&['dialogs','support_cases'].includes(view))){
       assert.equal(measured.maxWidth,'none');
       const gutter=view==='dialogs'?8:12;
       assert.equal(measured.padding,`${gutter}px`);
       assert(Math.abs(measured.mainRight-measured.client)<1,JSON.stringify(measured));
       for(const host of measured.hosts){
        assert(Math.abs(host.left-measured.mainLeft-gutter)<=1,JSON.stringify(measured));
        assert(Math.abs(measured.mainRight-host.right-gutter)<=1,JSON.stringify(measured));
        assert(host.scrolls);
       }
      }else assert.equal(measured.maxWidth,'1440px','other sections and mobile retain original page rules');
      assert.equal(measured.pageWidth,measured.client,JSON.stringify({width,view,collapsed,mode,measured}));
     }
    }
   }finally{await page.close()}
  }
 }finally{await browser.close()}
 console.log('PASS desktop deal, task, dialogue and case gutters with inner scrolling; mobile and other pages unchanged');
})().catch(e=>{console.error(e);process.exitCode=1});
