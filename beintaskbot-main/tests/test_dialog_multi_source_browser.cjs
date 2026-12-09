const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const root=path.join(__dirname,'..');
const html=fs.readFileSync(path.join(root,'docs/tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,headless:true});
 try{
  for(const width of [1440,390]){
   const page=await browser.newPage({viewport:{width,height:800}});
   page.setDefaultTimeout(8000);
   let preference={channel:'',agent:'',state:'',lifecycle:'all'},posts=[],lists=[];
   const profile={member:{tenant_id:'tenant',telegram_id:33,role:'owner',active:true},capabilities:{modules:{dialogs:true},tiktok_zernio_read:{source_id:'00000000-0000-0000-0000-000000000123',dialogs:true,comments:true},instagram_inbox:'ig'}};
   await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    if(request.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
    if(url.pathname.endsWith('/me'))return route.fulfill({json:profile});
    const ok=result=>route.fulfill({json:{success:true,result}});
    if(url.pathname.endsWith('/dialogs/preferences')){
      if(request.method()==='POST'){preference=request.postDataJSON();posts.push(preference);await page.evaluate(value=>{window.savedSource=value;},preference.channel);}
      return ok(preference);
    }
    if(url.pathname.endsWith('/tiktok/zernio/dialogs'))return route.fulfill({json:{dialogs:[{
     thread:'tiktok-example',journal_source_revision:'b'.repeat(64),peer:{verified:true,display_name:'Synthetic TikTok'},last_message_at:'2026-06-01T12:00:00Z'
    }],next_before:null}});
    if(url.pathname.endsWith('/dialogs')){
      const sources=(url.searchParams.get('sources')||'').split(',').filter(Boolean);
      const channel=url.searchParams.get('channel');
      const offset=Number(url.searchParams.get('offset')||0);
      lists.push({sources,channel,offset});
      const wa={provider:'connect',channel_id:'a',channel_name:'Texniki',lead_id:10,conversation_id:'fixture-user',customer_name:'Synthetic WhatsApp',last_message_at:'2026-06-01T11:00:00Z'};
      const kommo={provider:'kommo',channel_id:'tt',channel_name:'Kommo TikTok',lead_id:11,conversation_id:'fixture-kommo',customer_name:'Synthetic Kommo',last_message_at:'2026-06-01T10:00:00Z'};
      const include=row=>(!sources.length||sources.includes(row.provider))&&(!channel||channel===row.provider+':'+row.channel_id||channel==='connect:*'&&row.provider==='connect');
      const dialogs=offset?[{...wa,lead_id:12,conversation_id:'fixture-older',customer_name:'Older WhatsApp',last_message_at:'2026-06-01T09:00:00Z'}].filter(include):[wa,kommo].filter(include);
      const more=!offset&&sources.join(',')==='connect,tiktok'&&dialogs.some(row=>row.provider==='connect');
      return ok({dialogs,agents:[],channels:[
        {id:'connect:a',name:'Texniki'},{id:'connect:b',name:'Other'},
        {id:'kommo:tt',name:'Kommo TikTok'},{id:'kommo:ig',name:'Instagram'},{id:'operator_widget:chat',name:'Chat'}
      ],total_count:dialogs.length+Number(more||offset>0),unread_count:0,next_offset:more?50:null});
    }
    return ok({});
   });
   await page.goto('https://dialog-test.example/app?view=dialogs');
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';});
   async function scripts(){
     for(const name of ['tenant-operator-i18n','tenant-zernio-trial','tenant-operator-dialogs'])
       await page.addScriptTag({path:path.join(root,'docs/'+name+'.js')});
   }
   await scripts();
   const modes=page.locator('#operatorInboxModes button');
   await modes.nth(1).waitFor();
   assert.deepEqual(await modes.allTextContents(),['Çatlar','Şərhlər']);
   const filterToggle=page.locator('#operatorFiltersToggle');
   const filterChannel=page.locator('#operatorAdvanced #operatorChannel');
   assert.equal(await page.locator('#operatorChannel').count(),1);
   assert(!await filterChannel.isVisible());
   await filterToggle.focus();
   await filterToggle.press('ArrowDown');
   assert(await filterChannel.isVisible());
   assert.equal(await page.locator(':focus').getAttribute('id'),'operatorChannel');
   assert.equal(await filterChannel.locator('..').locator('span').textContent(),'Kanal');
   assert.deepEqual(await filterChannel.locator('option').evaluateAll(options=>options.map(o=>o.value)),
     ['', 'connect:*', 'tiktok:00000000-0000-0000-0000-000000000123','kommo:tt','kommo:ig','instagram:ig','operator_widget:chat','connect:a','connect:b']);
   await filterChannel.selectOption('connect:a');
   await page.waitForFunction(()=>window.savedSource==='connect:a');
   await filterChannel.press('Escape');
   assert(!await filterChannel.isVisible());
   assert.equal(await page.locator(':focus').getAttribute('id'),'operatorFiltersToggle');
   await filterToggle.click();
   await filterChannel.selectOption('');
   const sourceFilter=page.locator('#operatorSourceFilter');
   const wa=sourceFilter.locator('[data-source-filter="connect"]'),tt=sourceFilter.locator('[data-source-filter="tiktok"]');
   await wa.check();
   await tt.check();
   await filterToggle.click();
   const list=page.locator('#operatorRows');
   await list.getByText('Synthetic WhatsApp',{exact:true}).waitFor();
   await list.getByText('Synthetic TikTok',{exact:true}).waitFor();
   assert.equal(await list.getByText('Synthetic Kommo',{exact:true}).count(),0);
   assert.deepEqual(await list.locator('button.operator-row').evaluateAll(rows=>rows.map(row=>[row.textContent,Number(row.style.order)]).sort((a,b)=>a[1]-b[1]).map(row=>row[0].match(/Synthetic (TikTok|WhatsApp)/)?.[1])),['TikTok','WhatsApp']);
   await page.waitForFunction(()=>document.querySelector('#operatorResultsCount').textContent.includes('3'));
   await page.locator('#operatorMore').click();
   await list.getByText('Older WhatsApp',{exact:true}).waitFor();
   assert(lists.some(row=>row.offset===50&&row.sources.join(',')==='connect,tiktok'));
   assert.deepEqual(preference.sources,['connect','tiktok']);
   await page.reload();
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';});
   await scripts();
   await list.getByText('Synthetic TikTok',{exact:true}).waitFor();
   await filterToggle.click();
   assert.equal(await wa.isChecked(),true);assert.equal(await tt.isChecked(),true);
   await page.close();
  }
  console.log('PASS multiple dialogue sources, keyboard, count, stable ordering/paging and preferences on desktop/mobile');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
