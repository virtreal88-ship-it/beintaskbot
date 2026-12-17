const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const root=path.join(__dirname,'..');
const html=fs.readFileSync(path.join(root,'docs/tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,headless:true});
 try{
  for(const width of [1440,390,320]){
   const page=await browser.newPage({viewport:{width,height:width===320?568:800}});
   page.setDefaultTimeout(8000);
   const legacyChannel=width===1440?'connect:*':width===390?'tiktok:00000000-0000-0000-0000-000000000123':'instagram:ig';
   const legacySource=legacyChannel.split(':')[0];
   let preference={channel:legacyChannel,agent:'',state:'',lifecycle:'all'},posts=[],lists=[];
   const tikTokRequests=[];
   let releaseLate, requestedLate;
   const lateResponse=new Promise(resolve=>{releaseLate=resolve;});
   const lateRequested=new Promise(resolve=>{requestedLate=resolve;});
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
    if(url.pathname.endsWith('/tiktok/zernio/dialogs')){
      const before=url.searchParams.get('before');
      tikTokRequests.push([before,Number(url.searchParams.get('limit'))]);
      const row=(thread,name,at)=>({thread,journal_source_revision:'b'.repeat(64),peer:{verified:true,display_name:name},last_message_at:at});
      const top=row('tiktok-example','Synthetic TikTok','2026-06-01T12:00:00Z');
      if(before==='late-cursor'){requestedLate();await lateResponse;try{return await route.fulfill({json:{dialogs:[row('late','Stale TikTok','2026-06-01T08:00:00Z')],next_before:null}});}catch{return;}}
      if(before==='tiktok-cursor')return route.fulfill({json:{dialogs:[top,row('tiktok-older','Older TikTok','2026-06-01T10:30:00Z')],next_before:'late-cursor'}});
      return route.fulfill({json:{dialogs:[top,...Array.from({length:24},(_,i)=>row('tt-'+i,'TikTok extra '+i,'2026-06-01T10:00:00Z'))],next_before:'tiktok-cursor'}});
    }
    if(url.pathname.endsWith('/dialogs')){
      const sources=(url.searchParams.get('sources')||'').split(',').filter(Boolean);
      const channel=url.searchParams.get('channel');
      const offset=Number(url.searchParams.get('offset')||0);
      const pageSize=Number(url.searchParams.get('page_size'));
      lists.push({sources,channel,offset,pageSize});
      const wa={provider:'connect',channel_id:'a',channel_name:'Texniki',lead_id:10,conversation_id:'fixture-user',customer_name:'Synthetic WhatsApp',last_message_at:'2026-06-01T11:00:00Z'};
      const kommo={provider:'kommo',channel_id:'tt',channel_name:'Kommo TikTok',lead_id:11,conversation_id:'fixture-kommo',customer_name:'Synthetic Kommo',last_message_at:'2026-06-01T10:00:00Z'};
      const include=row=>(!sources.length||sources.includes(row.provider))&&(!channel||channel===row.provider+':'+row.channel_id||channel==='connect:*'&&row.provider==='connect');
      const waNext={...wa,lead_id:12,conversation_id:'fixture-older',customer_name:'Older WhatsApp',last_message_at:'2026-06-01T09:00:00Z'};
      const extras=Array.from({length:19},(_,i)=>({...wa,lead_id:100+i,conversation_id:'wa-extra-'+i,customer_name:'WA extra '+i,last_message_at:'2026-06-01T10:00:00Z'}));
      const all=[wa,...extras,waNext,kommo].filter(include);
      const dialogs=all.slice(offset,offset+pageSize);
      const more=all.length>offset+pageSize;
      return ok({dialogs,agents:[],channels:[
        {id:'connect:a',name:'Texniki'},{id:'connect:b',name:'Other'},
        {id:'kommo:tt',name:'Kommo TikTok'},{id:'kommo:ig',name:'Instagram'},{id:'operator_widget:chat',name:'Chat'}
      ],total_count:all.length,unread_count:0,next_offset:more?offset+pageSize:null});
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
   assert.deepEqual(await modes.allTextContents(),['Çatlar','Oxunmamış','TikTok şərhləri','Instagram şərhləri']);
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
     ['', 'connect:a','connect:b']);
   assert.equal(await filterChannel.inputValue(),'');
   await page.waitForFunction(expected=>document.querySelector('[data-source-filter="'+expected+'"]')?.checked,legacySource);
   assert(lists.some(({channel,sources})=>channel===''&&sources.join(',')===legacySource));
   await page.locator('#operatorSourceTrigger').click();
   for(const source of ['connect','tiktok','instagram','operator_widget','kommo'])
     assert(await page.locator('[data-source-filter="'+source+'"]').isVisible());
   await page.locator('[data-source-filter=""]').check();
   await filterChannel.focus();
   await filterChannel.selectOption('connect:a');
   await page.waitForFunction(()=>window.savedSource==='connect:a');
   await filterChannel.press('Escape');
   assert(!await filterChannel.isVisible());
   assert.equal(await page.locator(':focus').getAttribute('id'),'operatorFiltersToggle');
   await filterToggle.click();
   const sourceFilter=page.locator('#operatorSourceFilter'),sourceTrigger=page.locator('#operatorSourceTrigger');
   assert(!await sourceFilter.isVisible());
   await sourceTrigger.press('ArrowDown');
   assert.equal(await sourceTrigger.getAttribute('aria-expanded'),'true');
   assert.equal(await page.locator(':focus').getAttribute('data-source-filter'),'');
   await page.keyboard.press('Escape');
   assert(!await sourceFilter.isVisible());
   assert(await filterChannel.isVisible());
   assert.equal(await page.locator(':focus').getAttribute('id'),'operatorSourceTrigger');
   await sourceTrigger.click();
   const wa=sourceFilter.locator('[data-source-filter="connect"]'),tt=sourceFilter.locator('[data-source-filter="tiktok"]');
   await wa.check();
   await tt.check();
   assert.equal(await sourceTrigger.locator('span').textContent(),'WhatsApp, TikTok');
   assert(await sourceFilter.isVisible());
   await filterChannel.focus();
   assert(!await sourceFilter.isVisible());
   assert(await filterChannel.isVisible());
   await sourceTrigger.click();
   assert.equal(await filterChannel.inputValue(),'connect:a');
   assert(await page.locator('#operatorSourceScopeHint').isVisible());
   const list=page.locator('#operatorRows');
   await list.getByText('Synthetic WhatsApp',{exact:true}).waitFor();
   assert.equal(await list.getByText('Synthetic TikTok',{exact:true}).count(),0);
   await tt.uncheck();assert.equal(await filterChannel.inputValue(),'connect:a');
   assert(!await page.locator('#operatorSourceScopeHint').isVisible());
   await tt.check();
   for(let i=0;i<40&&(preference.channel!=='connect:a'||preference.sources?.length!==2);i++)await new Promise(r=>setTimeout(r,50));
   assert.equal(preference.channel,'connect:a');
   assert.deepEqual(preference.sources,['connect','tiktok']);
   await page.reload();
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';});
   await scripts();
   await list.getByText('Synthetic WhatsApp',{exact:true}).waitFor();
   await filterToggle.click();
   assert.equal(await filterChannel.inputValue(),'connect:a');
   assert.equal(await tt.isChecked(),true);
   assert.equal(await list.getByText('Synthetic TikTok',{exact:true}).count(),0);
   await filterChannel.selectOption('');
   await filterToggle.click();
   await list.getByText('Synthetic WhatsApp',{exact:true}).waitFor();
   await list.getByText('Synthetic TikTok',{exact:true}).waitFor();
   assert.equal(await list.getByText('Synthetic Kommo',{exact:true}).count(),0);
   assert.deepEqual(await list.locator('button.operator-row').evaluateAll(rows=>rows.filter(row=>/Synthetic (TikTok|WhatsApp)/.test(row.textContent)).map(row=>[row.textContent,Number(row.style.order)]).sort((a,b)=>a[1]-b[1]).map(row=>row[0].match(/Synthetic (TikTok|WhatsApp)/)?.[1])),['TikTok','WhatsApp']);
   await page.waitForFunction(()=>document.querySelector('#operatorResultsCount').textContent.includes('46+'));
   await page.locator('#operatorMore').click();
   await list.getByText('Older WhatsApp',{exact:true}).waitFor();
   assert(lists.some(row=>row.offset===0&&row.pageSize===20&&row.sources.join(',')==='connect,tiktok'));
   assert(lists.some(row=>row.offset===20&&row.pageSize===10&&row.sources.join(',')==='connect,tiktok'));
   const tikTokMore=list.locator('[data-zernio-trial-rows] button:not(.operator-row)');
   await tikTokMore.click();
   await list.getByText('Older TikTok',{exact:true}).waitFor();
   assert.deepEqual(tikTokRequests.find(([before])=>before==='tiktok-cursor'),['tiktok-cursor',25]);
   assert.equal(await list.getByText('Synthetic TikTok',{exact:true}).count(),1);
   await tikTokMore.click();
   await Promise.race([lateRequested,new Promise((_,reject)=>setTimeout(()=>reject(Error('no late TikTok request')),5000))]);
   await filterToggle.click();await sourceTrigger.click();await tt.uncheck();releaseLate();
   await page.waitForFunction(()=>document.querySelector('#operatorResultsCount').textContent.includes('21'));
   assert.equal(await list.locator('[data-zernio-trial-rows]').count(),0);
   assert.equal(await list.getByText('Stale TikTok',{exact:true}).count(),0);
   await tt.check();await filterToggle.click();
   await list.getByText('Synthetic TikTok',{exact:true}).waitFor();
   await page.waitForFunction(()=>document.querySelector('#operatorResultsCount').textContent.includes('46+'));
   for(let i=0;i<40&&preference.sources?.length!==2;i++)await new Promise(r=>setTimeout(r,50));
   assert.deepEqual(preference.sources,['connect','tiktok']);
   await page.reload();
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';});
   await scripts();
   await list.getByText('Synthetic TikTok',{exact:true}).waitFor();
   await filterToggle.click();
   assert(!await sourceFilter.isVisible());
   assert.equal(await sourceTrigger.locator('span').textContent(),'WhatsApp, TikTok');
   await sourceTrigger.click();
   assert.equal(await wa.isChecked(),true);assert.equal(await tt.isChecked(),true);
   await sourceFilter.locator('[data-source-filter=""]').check();
   assert.equal(await sourceTrigger.locator('span').textContent(),'Bütün mənbələr');
   assert(!await wa.isChecked()&&!await tt.isChecked());
   await filterToggle.click();
   assert(!await sourceFilter.isVisible());
   await page.close();
  }
  console.log('PASS multiple dialogue sources, keyboard, count, stable ordering/paging and preferences on desktop/mobile');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
