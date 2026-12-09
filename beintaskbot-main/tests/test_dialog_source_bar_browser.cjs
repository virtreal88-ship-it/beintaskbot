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
   let preference={channel:'',agent:'',state:'',lifecycle:'all'},posts=[];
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
    if(url.pathname.endsWith('/instagram/comments')){
      const make=(id,media,caption,body)=>({id,media,caption,body,username:'fixture',created:100});
      return route.fulfill({json:{generation:'a'.repeat(32),sync_status:'ok',items:[
        make('11','21','Post One','First comment'),make('12','22','Post Two','Second comment'),
        make('13','21','Post One','Another first comment'),
      ]}});
    }
    if(url.pathname.endsWith('/tiktok/zernio/dialogs'))return route.fulfill({json:{dialogs:[],next_before:null}});
    if(url.pathname.endsWith('/tiktok/zernio/comments')){
      if(url.searchParams.has('post'))return route.fulfill({json:{comments:[{comment:'1',text:'TikTok fixture comment'}],next_after:null}});
      return route.fulfill({json:{posts:[{video:'fixture-video',title:'Video Three',source_revision:'a'.repeat(64)}],next_before:null}});
    }
    if(url.pathname.endsWith('/dialogs'))return ok({dialogs:[],agents:[],channels:[
      {id:'connect:a',name:'Texniki'},{id:'connect:b',name:'Other'},
      {id:'kommo:tt',name:'Kommo TikTok'},{id:'kommo:ig',name:'Instagram'},{id:'operator_widget:chat',name:'Chat'}
    ],total_count:0,unread_count:0,next_offset:null});
    return ok({});
   });
   await page.goto('https://dialog-test.example/app?view=dialogs');
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';});
   async function scripts(){
     for(const name of ['tenant-operator-i18n','tenant-comment-publications','tenant-instagram-comments','tenant-zernio-trial','tenant-operator-dialogs'])
       await page.addScriptTag({path:path.join(root,'docs/'+name+'.js')});
   }
   await scripts();
   const modes=page.locator('#operatorInboxModes button');
   await modes.nth(1).waitFor();
   assert.deepEqual(await modes.allTextContents(),['Çatlar','TikTok şərhləri','Instagram şərhləri']);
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
   const publications=page.locator('#operatorCommentPublications');
   const thread=page.locator('#operatorPublicationConversation');
   const chats=modes.nth(0),tiktok=modes.nth(1),instagram=modes.nth(2);
   await instagram.click();
   const first=publications.getByRole('button',{name:/Post One/});
   const second=publications.getByRole('button',{name:/Post Two/});
   await first.click();
   await thread.getByText('First comment',{exact:true}).waitFor();
   await thread.getByText('Another first comment',{exact:true}).waitFor();
   assert(!await thread.getByText('Second comment',{exact:true}).isVisible());
   if(width<900)await thread.locator('[data-publications-back]').click();
   await second.click();
   await thread.getByText('Second comment',{exact:true}).waitFor();
   assert(!await thread.getByText('First comment',{exact:true}).isVisible());
   if(width<900)await thread.locator('[data-publications-back]').click();
   await tiktok.click();
   await publications.getByRole('button',{name:/Video Three/}).click();
   await thread.getByText('TikTok fixture comment',{exact:true}).waitFor();
   assert(!await thread.getByText('Second comment',{exact:true}).isVisible());
   if(width<900)await thread.locator('[data-publications-back]').click();
   await chats.click();
   assert(!await publications.isVisible());assert(!await thread.isVisible());
   await filterToggle.click();assert.equal(await filterChannel.inputValue(),'connect:a');
   assert.deepEqual(posts.map(value=>value.channel),['connect:a']);
   const links=await page.evaluate(()=>{
     const panel=document.createElement('div');document.body.append(panel);
     for(const [provider,handle] of [['instagram','peer.name'],['tiktok','peer_x'],['tiktok','@display.title'],['instagram','..'],['instagram','/attacker.example']])
       window.tenantOperator.appendNativeProfile(panel,provider,handle);
     return [...panel.querySelectorAll('a')].map(a=>[a.href,a.rel]);
   });
   assert.deepEqual(links,[['https://www.instagram.com/peer.name/','noopener noreferrer'],['https://www.tiktok.com/@peer_x','noopener noreferrer']]);
   await page.reload();
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');document.querySelector('.shell').style.gridTemplateColumns='minmax(0,1fr)';});
   await scripts();
   await page.waitForFunction(()=>document.querySelector('#operatorChannel')?.value==='connect:a');
   await filterToggle.click();
   assert(await filterChannel.isVisible());
   assert.equal(await filterChannel.inputValue(),'connect:a');
   await page.close();
  }
  console.log('PASS Channel filter, keyboard, saved selection, publication navigation on desktop/mobile and verified profile links');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
