const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const script=path.join(__dirname,'../docs/tenant-instagram-dialogs.js');
const source='00000000-0000-0000-0000-000000000201',tenant='00000000-0000-0000-0000-000000000101';
const thread='instagram-queue-fixture',scope='a'.repeat(64);
const row={id:thread,title:'Synthetic Instagram lead',preview:'Hello',updated:Date.now()*1000};
const apiPrefix='/api/platform/integrations/instagram/dialogs';
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));

(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||undefined});
  const turns=[],requests=[],errors=[],agedReads=[];
  let revokeAge=false;
  let epoch=1,state='waiting',operator=null,inbound=null,arrival=0,unread=0;
  const token=()=>String(epoch).padStart(64,'0');
  const wake=()=>{++epoch;for(const resolve of turns.splice(0))resolve();};
  const projection=actor=>({work:{source_revision:scope,revision:epoch,state,operator,
    employee_name:operator?'Operator '+operator:null,last_incoming:inbound,
    available_actions:state==='waiting'?['accept']:state==='accepted'&&operator===actor?['close','transfer']:[]},
    can_reply:state==='accepted'&&operator===actor,can_comment:false});
  async function session(actor,role,queue){
    let listReads=0;
    const isolated=await browser.newContext();
    const page=await isolated.newPage();
    page.on('pageerror',error=>errors.push(error.message));
    await page.route('**/*',async route=>{
      if(route.request().isNavigationRequest())return route.fulfill({contentType:'text/html',body:'<div id="operatorRows"></div>'});
      const {pathname,searchParams:p}=new URL(route.request().url());
      assert.equal(pathname,apiPrefix);assert.equal(p.get('expected_tenant_id'),tenant);assert.equal(p.get('expected_user_id'),actor);
      if(p.has('queue_revision')){
        if(p.get('known_revision')===token())await new Promise(resolve=>turns.push(resolve));
        return route.fulfill({json:{revision:token()}}).catch(()=>{});
      }
      if(p.has('work')){
        assert.equal(actor,'1');
        const command=route.request().postDataJSON();
        assert.equal(command.revision,epoch);assert.equal(command.action,'accept');assert.equal(state,'waiting');
        requests.push(command.action);state='accepted';operator=actor;wake();
        return route.fulfill({json:{state:'applied',revision:epoch}});
      }
      ++listReads;
      if(actor==='3'){
        const age=p.get('company_age'),offset=Number(p.get('offset')),proof=p.get('company_age_proof');
        agedReads.push([age,offset,proof]);
        if(revokeAge&&!age)return route.fulfill({status:403,json:{error:'source_unavailable'}});
        const aged={...row,...projection(actor),new_companies:[{id:'new-company-status',name:'',expires_on:'2099-01-01'}],
          ...(proof?{company_age:'new'}:{})};
        if(age==='new'&&offset===0)return route.fulfill({json:{dialogs:[],next_offset:100}});
        if(age==='old')return route.fulfill({json:{dialogs:[],next_offset:null}});
        return route.fulfill({json:{dialogs:[aged],next_offset:null}});
      }
      return route.fulfill({json:{dialogs:[{...row,...projection(actor),unread,incoming_at:row.updated,
        incoming_first_seen_us:arrival,last_incoming:inbound}]}});
    });
    await page.goto('https://crm.test/app');
    await page.evaluate(({source,tenant,actor,role})=>{
      // Isolated contexts simulate two operators with independently visible tabs.
      Object.defineProperty(document,'hidden',{get:()=>false});
      window.tenantI18n={language:'en'};window.sounds=[];window.badge=0;
      window.tenantOperator={dialogRowContent:({name,unread})=>name+(unread?' · '+unread:''),
        formatDialogListTime:()=>'',cardLifecycleBadge:()=>'',setInstagramUnread:n=>window.badge=n,
        soundInstagramIncoming:(_,__,id)=>window.sounds.push(id)};
      window.setQueue=(q,age,onlyUnread=false)=>window.tenantInstagramDialogs.mount({tenant_id:tenant,telegram_id:actor,role},source,'',q,false,null,age,false,onlyUnread);
    },{source,tenant,actor,role});
    await page.addScriptTag({path:script});
    const mount=q=>page.evaluate(value=>window.setQueue(value),q);
    await mount(queue);
    return {page,mount,rows:()=>page.locator('#operatorRows').textContent(),reads:()=>listReads};
  }
  const wait=async predicate=>{
    for(let i=0;i<100;i++){if(await predicate())return;await pause(15);}
    throw Error('Timed out waiting for queue update');
  };
  try{
    const owner=await session('1','owner','all');
    const staff=await session('2','employee','active');
    await wait(async()=>turns.length===2&&(await staff.rows())===row.title);
    const readBefore=staff.reads();
    await owner.page.evaluate(({apiPrefix,tenant,epoch})=>fetch(apiPrefix+'?expected_tenant_id='+tenant+'&expected_user_id=1&work=1',
      {method:'POST',body:JSON.stringify({revision:epoch,action:'accept'})}),{apiPrefix,tenant,epoch});
    await wait(async()=>(await staff.rows())===''); // No staff action and no 10-second list tick.
    assert(staff.reads()>readBefore);
    await staff.mount('all');
    assert.equal(await staff.rows(),row.title);
    await staff.page.evaluate(()=>window.setQueue('all','all',true));
    assert.equal(await staff.rows(),'');
    assert.deepEqual(requests,['accept']);
    inbound='first';arrival=row.updated+1;unread=1;wake();
    await wait(async()=>(await staff.rows())===row.title+' · 1');
    assert.equal(await staff.page.evaluate(()=>window.badge),1);
    assert.deepEqual(await staff.page.evaluate(()=>window.sounds),['first']);
    inbound='second';arrival=row.updated+2;unread=2;wake(); // Same provider timestamp.
    await wait(async()=>(await staff.rows())===row.title+' · 2');
    assert.deepEqual(await staff.page.evaluate(()=>window.sounds),['first','second']);
    const beforeTransfer=staff.reads();
    await staff.mount('active');assert.equal(await staff.rows(),'');
    operator='2';wake(); // A transfer is not a new inbound message.
    await wait(async()=>staff.reads()>beforeTransfer&&(await staff.rows())===row.title+' · 2');
    assert.deepEqual(await staff.page.evaluate(()=>window.sounds),['first','second']);
    state='closed';unread=0;wake();
    await wait(async()=>(await staff.rows())===''&&await staff.page.evaluate(()=>window.badge)===0);
    await staff.page.evaluate(()=>window.setQueue('completed','all',true));
    assert.equal(await staff.rows(),'');
    await staff.mount('completed');assert.equal(await staff.rows(),row.title);
    await staff.mount('new');assert.equal(await staff.rows(),'');
    state='waiting';operator=null;inbound=null;const beforeNoInbound=staff.reads();wake();
    await wait(async()=>staff.reads()>beforeNoInbound);
    assert.equal(await staff.rows(),'','outgoing-only is not new');
    inbound='new-episode';arrival=row.updated+3;wake();
    await wait(async()=>(await staff.rows())===row.title);
    state='accepted';operator='2';wake();
    await wait(async()=>(await staff.rows())==='');
    state='closed';wake();
    const aged=await session('3','owner','all');
    const ageSelect=age=>aged.page.evaluate(value=>window.setQueue('all',value),age);
    await wait(async()=>await aged.rows()===row.title);
    await ageSelect('new');
    const more=aged.page.getByRole('button',{name:'More Instagram chats'});
    await more.waitFor();
    assert(!await aged.page.getByRole('option',{name:row.title}).count());
    await more.click();
    await aged.page.getByRole('option',{name:row.title}).waitFor();
    assert.deepEqual(agedReads.filter(([age])=>age),[['new',0,null],['new',100,null]]);
    wake(); // Ordinary revalidation shouldn't restart the filtered scan.
    await wait(()=>agedReads.some(([age,_offset,proof])=>!age&&proof==='1'));
    assert.equal(agedReads.filter(([age])=>age).length,2);
    await aged.page.getByRole('option',{name:row.title}).waitFor();
    await ageSelect('old');
    await aged.page.getByText('No matching Instagram chats yet.').waitFor();
    assert(!await aged.page.getByRole('option',{name:row.title}).count());
    await ageSelect('new');await more.click();
    await aged.page.getByRole('option',{name:row.title}).waitFor();
    revokeAge=true;wake();
    await aged.page.getByRole('option',{name:row.title}).waitFor({state:'hidden'});
    assert(!await more.isVisible());
    assert.deepEqual(errors,[]);
    console.log('PASS Instagram queue: independent sessions, accept/transfer/close, same-second unread and dedup');
  }finally{
    for(const page of browser.contexts().flatMap(context=>context.pages()))await page.evaluate(()=>window.tenantInstagramDialogs?.reset());
    wake();
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
