/* Exact Orders PWA UI with a scoped, synthetic server. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {installFixture}=require('./task_read_save_flow_fixture.cjs');
const docs=path.resolve(__dirname,'../docs');
const assets=new Set(['tenant-operator-i18n.js','tenant-hot-order-card.js','tenant-hot-orders.js']);
const full=fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8');
const body=full.match(/<section class="view" id="view-hot_orders">.*?<[/]section>/s)[0].replace('class="view"','class="view active"');
const badgeStart=full.indexOf('  const newCompanyStyle=');
const badgeHelper=full.slice(badgeStart,full.indexOf('  setInterval(',badgeStart));
assert.match(badgeHelper,/window.tenantCompanyPriorityBadge =/);
const css=Array.from(full.matchAll(/<style\b[^>]*>[\s\S]*?<[/]style>/gi),m=>m[0]).join('');
const html='<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'+css+
 '<button data-view="hot_orders">Заказы</button>'+body;
function installOrders(){
 const profile=taskFlowFixture.profile,original=fetch;
 Object.assign(profile.member,{active:true,role:'owner',telegram_id:20});
 profile.capabilities.modules.hot_orders=true;profile.capabilities.hot_orders={can_create:true,services:[{id:'repair',name:'Repair'}],locations:[{id:'baku',name:'Bakı'},{id:'ganja',name:'Gəncə'}]};
 const active='11111111-1111-4111-8111-111111111111',cancelled='22222222-2222-4222-8222-222222222222';
 const state=window.ordersFixture={prefs:{20:{status:'active',mine:false},21:{status:'completed',mine:true}},requests:[],held:false,releases:{},stage:'cancelled',assigned:'21',location:{id:'removed-city',name:'Исторический адрес'},due:'2026-12-16'};
 const version='2026-12-15T19:00:00+00:00';
 const make=(id,staff=id===active?state.assigned:'21')=>({id,status:id===active?(state.visual?'open':'claimed'):state.stage,service_id:'repair',
   service_name:state.visual?'Установка оборудования':'Repair',created_at:version,price:'650.00',location:id===active?state.location:null,due_date:state.due,address:state.visual?'Баку':'Synthetic delivery',client_name:id===active?(state.visual?'Тестовая компания':'Active fixture'):'Cancelled fixture',description:'Synthetic',
   new_companies:id===active?[{name:state.visual?'Тестовый профиль':'Fixture & Sons',expires_on:'2099-12-31'}]:[],updated_at:version,responsible_id:staff,responsible_name:state.visual?'Не назначен':staff==='21'?'Second employee':'First employee',
   actions:{claim:state.visual&&id===active,assign:profile.member.role==='owner'&&id===active,reopen:profile.member.role==='owner'&&id===cancelled&&state.stage==='cancelled'}});
 const json=(data,status=200)=>new Response(JSON.stringify({success:status===200,...data}),{status,headers:{'Content-Type':'application/json'}});
 window.confirm=()=>true;
 window.fetch=async(url,options={})=>{
  const uri=new URL(url,location.href);
  if(uri.pathname!=='/api/platform/hot-orders')return original(url,options);
  const query=Object.fromEntries(uri.searchParams),body=options.body?JSON.parse(options.body):null;
  state.requests.push({query,body});
  const user=String(profile.member.telegram_id),relation=query.relation;
  if(String(body?.expected_user_id??query.expected_user_id)!==user)return json({error:'Wrong context'},409);
  if(body?.action==='save_preferences'){const {status,mine}=body;if(status)state.prefs[user].status=status;
    if(typeof mine==='boolean')state.prefs[user].mine=mine;return json({preferences:state.prefs[user]});}
  if(body?.action==='reopen'){
    if(state.stage!=='cancelled'||body.order_id!==cancelled||body.expected_updated_at!==version)return json({error:'Invalid reopen'},409);
    state.stage='claimed';return json({order:make(cancelled)});
  }
  if(relation==='detail'){
    const order=make(query.order_id);
    return json({order,editable:order.status==='claimed',contact:{label:'Synthetic contact',id:'contact-1',phone:'12345'}});
  }
  if(relation==='preferences')return json({preferences:state.prefs[user]});
  if(state.rejectList&&!relation)return json({error:'Denied'},403);
  if(state.held&&query.status==='open'){
    state.captured=true;await new Promise(resolve=>{state.releases.open=resolve;});
    return json({orders:[{...make(active),client_name:'STALE ORDERS'}],total:1,open_count:57});
  }
  const records=[make(active),make(cancelled)].filter(o=>(query.status==='all'||
    (query.status==='active'?['open','claimed','submitted'].includes(o.status):o.status===query.status))&&
    (query.mine!=='1'||o.responsible_id===user));
  return json({orders:records,total:records.length,open_count:2});
 };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const page=await browser.newPage({viewport:{width,height:900}});
  try{
   await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:html}):r.abort());
   await page.clock.setFixedTime(new Date('2026-12-16T10:00:00Z'));
   await page.goto('https://fixture.test/app',{waitUntil:'domcontentloaded',timeout:90000});
   page.setDefaultTimeout(50000);
   await page.evaluate('('+installFixture.toString()+')({});('+installOrders.toString()+')()');
   if(process.env.HOT_ORDER_CARD_PREVIEW_DIR)await page.evaluate(()=>{ordersFixture.visual=true;});
   await page.addScriptTag({content:"const esc=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');\n"+badgeHelper});
   for(const asset of assets)await page.addScriptTag({content:fs.readFileSync(path.join(docs,asset),'utf8')});
   await page.evaluate(()=>{
    window.tenantI18n={language:'ru'};
    document.dispatchEvent(new CustomEvent('tenant-profile',{detail:taskFlowFixture.profile}));
   });
   const filter=page.locator('#hotOrderFilterStatus'),mine=page.locator('#hotOrderFilterMine'),rows=page.locator('#hotOrderList');
   await filter.waitFor();
   for(const theme of ['light','dark']){
     await page.evaluate(theme=>document.documentElement.dataset.appTheme=theme,theme);
     const style=await filter.evaluate(el=>{
       const css=getComputedStyle(el), box=el.getBoundingClientRect();
       const mine=el.nextElementSibling.getBoundingClientRect();
       return {appearance:css.appearance,radius:css.borderTopLeftRadius,
         hasChevron:css.backgroundImage.includes('linear-gradient'),border:css.borderTopWidth,
         height:box.height,mineHeight:mine.height,x:box.x,right:box.right,screen:innerWidth};
     });
     assert.equal(style.appearance,'none');assert.equal(style.radius,'12px');
     assert.equal(style.hasChevron,true);assert.equal(style.border,'1px');
     assert.ok(style.height>=40&&Math.abs(style.height-style.mineHeight)<=2,'the filter has the adjacent button height');
     assert.ok(style.x>=0&&style.right<=style.screen,'the select stays within the viewport');
   }
   if(process.env.HOT_ORDER_CARD_PREVIEW_DIR){
     await page.evaluate(()=>{
       document.documentElement.dataset.appTheme='dark';
       const view=document.querySelector('#view-hot_orders');
       view.querySelector('.top h1').textContent='Заказы';
       view.querySelector('#hotOrderCount').textContent='1 заказ';
       document.body.style.padding='12px';document.body.style.margin='0';
       document.querySelector('body > [data-view=hot_orders]').hidden=true;
     });
     const row=rows.locator('article').first();
     await row.locator('.hot-order-service').waitFor();
     assert.equal(await row.locator('[data-order-deadline]').textContent(),'Сегодня');
     assert.equal(await row.locator('.hot-order-footer').count(),1);
     assert.equal(await row.locator('.hot-assignee').textContent(),'Ответственный · Не назначен');
     const sizes=await row.evaluate(el=>({right:el.getBoundingClientRect().right,scroll:el.scrollWidth,client:el.clientWidth,screen:innerWidth,radius:getComputedStyle(el).borderTopLeftRadius}));
     assert.ok(sizes.right<=sizes.screen&&sizes.scroll<=sizes.client+1);
     assert.equal(sizes.radius,'12px');
     await rows.screenshot({path:path.join(process.env.HOT_ORDER_CARD_PREVIEW_DIR,width===390?'BeinOne-orders-mobile.png':'BeinOne-orders-desktop.png')});
     console.log('PASS compact Orders card in Chromium at '+width);
     continue;
   }
   if(process.env.HOT_ORDER_FILTER_STYLE_ONLY==='1'){
     assert.equal(await filter.inputValue(),'active');
     await filter.selectOption('all');
     await page.waitForFunction(()=>ordersFixture.prefs[20].status==='all');
     assert.equal(await mine.getAttribute('aria-pressed'),'false');
     console.log('PASS Orders status filter style, layout and selection at '+width);
     continue;
   }
   await page.locator('.hot-order-title').filter({hasText:'Active fixture'}).waitFor();
   const header=rows.locator('article header').first(),heading=header.locator('.hot-order-heading');
   const badge=heading.locator('[data-new-company-badge]');
   assert.equal(await badge.count(),1);
   assert.match(await badge.textContent(),/Fixture & Sons/);
   assert.equal(await header.locator(':scope > [data-order-status]').count(),1);
   const adjacent=await heading.evaluate(el=>{
     const name=el.querySelector('h2').getBoundingClientRect(),badge=el.querySelector('[data-new-company-badge]').getBoundingClientRect();
     const inline=badge.left>=name.right && badge.left-name.right<=10 && Math.abs(badge.top-name.top)<12;
     const wrapped=innerWidth<600 && Math.abs(badge.left-name.left)<=2 && badge.top>=name.bottom && badge.top-name.bottom<=6;
     return inline || wrapped;
   });
   assert.ok(adjacent,'the company should sit immediately to the right of the customer');
   const deadline=rows.locator('.hot-details > [data-order-deadline]');
   const color=async (state,light,dark)=>{
     assert.equal(await deadline.getAttribute('data-order-deadline'),state);
     await page.evaluate(()=>document.documentElement.removeAttribute('data-app-theme'));
     assert.equal(await deadline.evaluate(el=>getComputedStyle(el).color),light);
     await page.evaluate(()=>document.documentElement.dataset.appTheme='dark');
     assert.equal(await deadline.evaluate(el=>getComputedStyle(el).color),dark);
   };
   assert.equal(await deadline.textContent(),'Сегодня');
   await color('today','rgb(23, 97, 52)','rgb(137, 222, 164)');
   assert.equal(await rows.locator('.hot-actions [data-order-deadline]').count(),0);
   const aligned=()=>deadline.evaluate(el=>{
     const date=el.parentElement.querySelector('[data-order-created]').getBoundingClientRect();
     const due=el.getBoundingClientRect(),line=el.parentElement.getBoundingClientRect();
     return Math.abs(due.right-line.right)<=2 && due.left>=date.right && (Math.abs(due.top-date.top)<=9 || innerWidth<600);
   });
   assert.ok(await aligned());
   await page.evaluate(()=>{ordersFixture.due='2026-12-15';});
   await page.locator('#hotOrderRefresh').click();
   await deadline.filter({hasText:'Просрочено на 1 день'}).waitFor();
   await color('overdue','rgb(158, 37, 50)','rgb(255, 156, 167)');
   await page.evaluate(()=>{ordersFixture.due='2026-12-17';});
   await page.locator('#hotOrderRefresh').click();
   await deadline.filter({hasText:'До исполнения: 1 день'}).waitFor();
   await color('upcoming','rgb(0, 93, 160)','rgb(135, 203, 255)');
   for(const theme of ['light','dark']){
     await page.evaluate(theme=>document.documentElement.dataset.appTheme=theme,theme);
     const colors=await deadline.evaluate(el=>{
       const status=el.closest('article').querySelector('[data-order-status]');
       return [el,status].map(node=>{const css=getComputedStyle(node);return [css.color,css.backgroundColor];});
     });
     assert.deepEqual(colors[0],colors[1],'future deadlines match the in-progress badge exactly');
   }
   assert.ok(await aligned());
   assert.equal(await filter.inputValue(),'active');assert.equal(await mine.getAttribute('aria-pressed'),'false');
   assert.equal(await page.evaluate(()=>ordersFixture.requests.filter(r=>r.body).length),0,'restoring server choices must not write');
   await filter.selectOption('cancelled');
   await rows.locator('.hot-order-title').filter({hasText:'Cancelled fixture'}).waitFor();
   assert.equal(await rows.locator('[data-new-company-badge], [data-order-deadline]').count(),0);
   await rows.locator('.hot-order-title').filter({hasText:'Cancelled fixture'}).click();
   const card=page.locator('#hotOrderCard');
   const state=card.getByRole('combobox',{name:'Статус'});
   await state.locator('option[value=reopen]').waitFor({state:'attached'});
   assert.equal(await state.locator('option[value=reopen]').textContent(),'В работе');
   assert.ok(await card.getByRole('combobox',{name:'Ответственный'}).isDisabled());
   await state.selectOption('reopen');
   await card.locator('[data-crm-header-save]').click();
   await state.locator('option[value=""]').filter({hasText:'В работе'}).waitFor({state:'attached'});
   assert.equal(await state.locator('option[value=reopen]').count(),0);
   assert.ok(await card.getByRole('combobox',{name:'Ответственный'}).isDisabled());
   const sent=await page.evaluate(()=>ordersFixture.requests.flatMap(r=>r.body?.action==='reopen'?[r.body]:[]));
   assert.equal(sent.length,1);assert.equal(String(sent[0].expected_user_id),'20');
   assert.equal(sent[0].expected_updated_at,'2026-12-15T19:00:00+00:00');
   assert.equal('responsible_id' in sent[0],false);
   await card.locator('[data-crm-header-close]').click();
   console.log('PASS reopen through Orders card, locked executor, viewport '+width);

   await mine.click();await page.waitForFunction(()=>ordersFixture.prefs[20].mine===true);
   await page.evaluate(()=>{ordersFixture.held=true;});
   await filter.selectOption('open');await page.waitForFunction(()=>ordersFixture.captured===true);
   await filter.selectOption('all');await page.waitForFunction(()=>ordersFixture.prefs[20].status==='all');
   await page.evaluate(()=>{
     document.dispatchEvent(new Event('tenant-auth-pending'));
     const profile=taskFlowFixture.profile;
     Object.assign(profile.member,{telegram_id:21,role:'employee'});
     document.dispatchEvent(new CustomEvent('tenant-profile',{detail:profile}));
   });
   await page.waitForFunction(()=>document.getElementById('hotOrderFilterStatus').value==='completed');
   await page.evaluate(()=>ordersFixture.releases.open());
   assert.doesNotMatch(await rows.textContent(),/STALE ORDERS/);
   const posts=await page.evaluate(()=>ordersFixture.requests.flatMap(r=>r.body?[r.body]:[]));
   assert.ok(posts.length>0&&posts.every(p=>['save_preferences','reopen'].includes(p.action)));
   assert.ok(posts.every(p=>!Object.hasOwn(p,'status')||!Object.hasOwn(p,'mine')));
   await filter.selectOption('active');
   await page.evaluate(()=>{ordersFixture.rejectList=true;});await page.locator('#hotOrderRefresh').click();
   await page.waitForFunction(()=>document.getElementById('hotOrderNotice').textContent==='Denied');
   assert.equal(await filter.isVisible(),false);assert.doesNotMatch(await rows.textContent(),/Active fixture/);
   console.log('PASS Orders scoped status/persistence and role fencing, viewport '+width);
  }finally{await page.close();}
 }}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
