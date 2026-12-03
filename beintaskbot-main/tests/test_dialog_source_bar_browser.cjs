const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const root=path.join(__dirname,'..');
const html=fs.readFileSync(path.join(root,'docs/tenant-app.html'),'utf8').replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,headless:true});
 try{
  for(const width of [1440,390]){
   const page=await browser.newPage({viewport:{width,height:800}});
   let preference={channel:'',agent:'',state:'',lifecycle:'all'},posts=[];
   const profile={member:{tenant_id:'tenant',telegram_id:33,role:'operator',active:true},capabilities:{modules:{dialogs:true},tiktok_inbox:'tt'}};
   await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    if(request.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html});
    if(url.pathname.endsWith('/me'))return route.fulfill({json:profile});
    const ok=result=>route.fulfill({json:{success:true,result}});
    if(url.pathname.endsWith('/dialogs/preferences')){
      if(request.method()==='POST'){preference=request.postDataJSON();posts.push(preference);await page.evaluate(value=>{window.savedSource=value;},preference.channel);}
      return ok(preference);
    }
    if(url.pathname.endsWith('/dialogs'))return ok({dialogs:[],agents:[],channels:[
      {id:'connect:a',name:'Texniki'},{id:'connect:b',name:'Other'},
      {id:'kommo:tt',name:'Kommo TikTok'},{id:'kommo:ig',name:'Instagram'},{id:'operator_widget:chat',name:'Chat'}
    ],total_count:0,unread_count:0,next_offset:null});
    return ok({});
   });
   await page.goto('https://dialog-test.example/app?view=dialogs');
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');});
   await page.addScriptTag({path:path.join(root,'docs/tenant-operator-i18n.js')});
   await page.addScriptTag({path:path.join(root,'docs/tenant-operator-dialogs.js')});
   await page.waitForFunction(()=>document.querySelectorAll('#operatorSourceItems button').length===6);
   const labels=await page.locator('#operatorSourceItems button').allTextContents();
   assert.deepEqual(labels,['Hamısı','WhatsApp','TikTok','Kommo TikTok','Instagram','Chat']);
   assert(await page.locator('#operatorSourceItems').getByRole('button',{name:'TikTok',exact:true}).isVisible());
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
     ['', 'connect:*', 'connect:a', 'connect:b', 'kommo:tt', 'kommo:ig', 'operator_widget:chat', 'tiktok:tt']);
   await filterChannel.selectOption('connect:a');
   await page.waitForFunction(()=>window.savedSource==='connect:a');
   await filterChannel.press('Escape');
   assert(!await filterChannel.isVisible());
   assert.equal(await page.locator(':focus').getAttribute('id'),'operatorFiltersToggle');
   const all=page.locator('#operatorSourceItems button').first();
   assert(await all.isVisible());
   async function selectSource(label,value){
     let button=page.locator('#operatorSourceItems').getByRole('button',{name:label,exact:true});
     if(!await button.isVisible()){
       if(!await page.locator('#operatorSourceOverflow').evaluate(node=>node.open))
         await page.locator('#operatorSourceOverflow summary').click();
       button=page.locator('#operatorSourceMenu').getByRole('button',{name:label,exact:true});
     }
     await button.click();
     await page.waitForFunction(value=>document.querySelector('#operatorChannel').value===value,value);
     await page.waitForFunction(value=>window.savedSource===value,value);
   }
   await selectSource('TikTok','tiktok:tt');
   await selectSource('Kommo TikTok','kommo:tt');
   await selectSource('WhatsApp','connect:*');
   await selectSource('Other','connect:b');
   await filterToggle.click();
   assert.equal(await filterChannel.inputValue(),'connect:b');
   await filterChannel.press('Escape');
   assert.deepEqual(posts.map(value=>value.channel),['connect:a','tiktok:tt','kommo:tt','connect:*','connect:b']);
   const hidden=await page.locator('#operatorSourceItems button[hidden]').count();
   assert(await page.locator('#operatorSourceOverflow summary').isVisible());
   await page.locator('#operatorSourceOverflow summary').click();
   assert.equal(await page.locator('#operatorSourceMenu button').count(),hidden+2);
   await page.evaluate(()=>{
     const button=document.createElement('button');button.dataset.tiktokComments='';button.textContent='Комментарии TikTok';
     button.onclick=()=>{document.body.dataset.commentOpened='yes';};
     document.querySelector('#operatorRows').append(button);
     document.dispatchEvent(new Event('tenant-tiktok-comments-change'));
   });
   if(!await page.locator('#operatorSourceOverflow').evaluate(node=>node.open))await page.locator('#operatorSourceOverflow summary').click();
   await page.locator('#operatorSourceMenu').getByRole('button',{name:'Комментарии TikTok'}).click();
   assert.equal(await page.locator('body').getAttribute('data-comment-opened'),'yes');
   await page.reload();
   await page.evaluate(()=>{const view=document.querySelector('#view-dialogs');view.classList.add('active');view.style.display='block';document.querySelectorAll('aside').forEach(node=>node.style.display='none');});
   await page.addScriptTag({path:path.join(root,'docs/tenant-operator-i18n.js')});
   await page.addScriptTag({path:path.join(root,'docs/tenant-operator-dialogs.js')});
   await page.waitForFunction(()=>document.querySelector('#operatorChannel')?.value==='connect:b');
   await page.locator('#operatorSourceOverflow summary').click();
   assert.equal(await page.locator('#operatorSourceMenu button[aria-pressed=true]').textContent(),'Other');
   await filterToggle.click();
   assert(await filterChannel.isVisible());
   assert.equal(await filterChannel.inputValue(),'connect:b');
   await page.close();
  }
  console.log('PASS Channel filter, keyboard, synchronized source buttons, saved selection and responsive overflow');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
