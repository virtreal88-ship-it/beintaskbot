const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
function placementFixture(){
  taskFlowFixture.profile.integrations=[{provider:'kommo',status:'disconnected'}];
  const fetchBase=window.fetch;
  const rev='1'.repeat(64), next='2'.repeat(64), storedKey='fixture-kommo-placement';
  window.placementWrites=[];
  window.offlineNoteRequests=[];
  window.placementOpens=[];
  const result=data=>new Response(JSON.stringify({success:true,...data}),{headers:{'Content-Type':'application/json'}});
  window.fetch=async(url,opts={})=>{
    const u=new URL(url,location.href),p=u.pathname;
    if(p==='/api/platform/crm/deals/native-placement'){
      const command=JSON.parse(opts.body);
      placementWrites.push({command,actor:u.searchParams.get('expected_user_id')});
      const placement={pipeline_id:'1',stage_id:command.stage_id,pipeline_name:'Native pipeline',stage_name:command.stage_id==='20'?'Second internal':'Native stage',stage_color:null};
      const was=JSON.parse(sessionStorage.getItem(storedKey));
      sessionStorage.setItem(storedKey,JSON.stringify(placement));
      const event=was?{kind:'stage_changed',id:'transition-1',stage_from:was.stage_name,stage_to:placement.stage_name,actor:'Rufat',created_at:'2026-12-01T12:00:00Z'}:null;
      if(event)sessionStorage.setItem('fixture-placement-event',JSON.stringify(event));
      return result({lead_id:command.lead_id,native_placement_revision:next,native_placement:placement,feed_event:event});
    }
    if(p==='/api/platform/crm/deal/notes')offlineNoteRequests.push(u.href);
    if(p==='/api/platform/crm/deal'){
      placementOpens.push(u.searchParams.get('lead_id'));
      window.tenantTaskFlow={capture:()=>({}),current:()=>true,sourceActions:()=>({view:true}),identity:()=>'',api:window.fetch,
        read:async()=>({sources:[]}),readLinkedTasks:async()=>({tasks:[]})};
      const moved=JSON.parse(sessionStorage.getItem(storedKey)), id=Number(u.searchParams.get('lead_id'));
      return result({deal:{kommo_lead_id:id,name:id===1?'Kommo Alpha':'Kommo Beta',pipeline_id:'1',status_id:'10',stage_name:'New',
        ...(id===1?{native_placement:moved,native_placement_revision:moved?next:rev,
          feed_events:[JSON.parse(sessionStorage.getItem('fixture-placement-event'))].filter(Boolean),
          feed_saved_notes:[{id:'fixture-note',text:'Saved CRM note',editable:false}],
          feed_tasks:{linked:[],kommo:[{id:'55',feed_deal_id:'1',text:'Saved Kommo task',description:'Saved Kommo task'}]}
        }:{native_placement_unverified:true})}});
    }
    const response=await fetchBase(url,opts);
    if(p==='/api/platform/crm/deal-view-preferences'){
      const data=await response.json(), patch=opts.body?JSON.parse(opts.body):{};
      if(patch.pipeline)sessionStorage.setItem('fixture-placement-pipeline',patch.pipeline);
      return result({...data,pipeline:sessionStorage.getItem('fixture-placement-pipeline')||'all'});
    }
    if(p==='/api/platform/crm/deals'){
      const data=await response.json(),placement=JSON.parse(sessionStorage.getItem(storedKey));
      return result({...data,deals:data.deals.map(row=>String(row.kommo_lead_id)==='1'?{
        ...row,native_placement_revision:placement?next:rev,...(placement?{native_placement:placement}:{})
      }:{...row,native_placement_unverified:true})});
    }
    if(p==='/api/platform/crm/native/deals'&&u.searchParams.has('options')){
      const data=await response.json();
      return result({...data,workflows:[...data.workflows.map(row=>({...row,can_manage_columns:true})),{pipeline_id:'1',pipeline_name:'Native pipeline',stage_id:'20',stage_name:'Second internal',can_manage_columns:true}]});
    }
    return response;
  };
}
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try{
   for(const width of [390,1440]){
    const page=await browser.newPage({viewport:{width,height:900}});
    await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+placementFixture.toString()+')()');
    const cardScript=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8');
    const shell=html().replace('</body>',()=>'<script>'+cardScript.replace(/<\/script/gi,'<\\/script')+'</script></body>');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const cols=page.locator('[data-native-pipeline="1"][data-native-stage="10"]');
    const target=cols.locator('[data-deal-source="kommo"][data-deal-open-surface="1"]');
    const first=page.locator('[data-deal-source="kommo"][data-deal-open-surface="1"]');
    await first.waitFor();
    assert.equal(await first.getByRole('combobox',{name:'Внутренний этап',exact:true}).count(),0);
    assert.equal(await first.getByRole('button',{name:'Перенести внутри CRM',exact:true}).count(),0);
    const card=page.locator('#dealModal'), change=card.getByRole('button',{name:'Этап сделки',exact:true});
    const dataPane=async()=>{if(width<900)await card.locator('[data-deal-pane=data]').click();};
    const savedInCrm=async()=>{
      const success=page.locator('#crmSaveSuccess');
      await success.waitFor();
      assert.equal(await success.innerText(),'Успешно сохранено в Beintaskbot.');
      assert.equal(await card.getByText('Этап сохранён внутри CRM.',{exact:true}).count(),0,
        'the card must not repeat the shared confirmation');
    };
    await page.locator('[data-deal-source="kommo"][data-deal-open-surface="2"]').click();
    await dataPane();
    await card.getByText('Источник сделки не подтверждён.',{exact:true}).waitFor();
    assert.equal(await change.isDisabled(),true);
    assert.deepEqual(await page.evaluate(()=>placementWrites),[]);
    await card.getByRole('button',{name:'Закрыть',exact:true}).click();
    await first.click();
    await dataPane();
    await change.click();
    await card.getByRole('option',{name:'Native stage',exact:true}).click();
    await savedInCrm();
    await card.getByRole('button',{name:'Закрыть',exact:true}).click();
    await target.waitFor();
    assert.equal(await first.count(),1);
    assert.equal(await page.locator('[data-kommo-stage-key] [data-deal-open-surface="1"]').count(),0);
    assert.equal((await page.evaluate(()=>placementWrites))[0].command.lead_id,'1');
    assert.equal((await page.evaluate(()=>placementWrites))[0].command.revision,'1'.repeat(64));
    await page.reload();
    await target.waitFor();
    await page.getByRole('combobox',{name:'Воронка',exact:true}).selectOption('native|1');
    await target.waitFor();
    await page.waitForFunction(()=>document.querySelectorAll('[data-deal-source="kommo"]').length===1);
    await page.getByRole('button',{name:'Таблица',exact:true}).click();
    const tableRow=page.locator('tr[data-deal-source="kommo"][data-deal-open-surface="1"]');
    await tableRow.getByText('Native stage',{exact:true}).waitFor();
    await tableRow.getByText('Kommo Alpha',{exact:true}).click();
    await page.waitForFunction(()=>placementOpens.includes('1'));
    await dataPane();
    await change.click();
    await card.getByRole('option',{name:'Second internal',exact:true}).click();
    await savedInCrm();
    assert.equal(await card.locator('[data-retained-stage] .deal-stage-combined-value').innerText(),'Second internal');
    assert.deepEqual((await page.evaluate(()=>placementWrites)).at(-1).command,
      {lead_id:'1',pipeline_id:'1',stage_id:'20',revision:'2'.repeat(64)});
    assert.equal(await card.isVisible(),true);
    await card.getByRole('tab',{name:'Лента',exact:true}).click();
    await card.getByText('Saved CRM note',{exact:true}).waitFor();
    await card.getByText('Saved Kommo task',{exact:true}).waitFor();
    const event=card.locator('[data-deal-event="stage_changed"]');
    await event.getByText(/Native stage → Second internal.*Rufat/).waitFor();
    assert.equal(await event.count(),1);
    assert.deepEqual(await page.evaluate(()=>offlineNoteRequests),[]);
    await card.getByRole('button',{name:'Закрыть',exact:true}).click();
    await tableRow.getByText('Kommo Alpha',{exact:true}).click();
    await card.getByRole('tab',{name:'Лента',exact:true}).click();
    await event.getByText(/Native stage → Second internal.*Rufat/).waitFor();
    assert.equal(await event.count(),1);
    await page.close();
   }
   console.log('PASS: local move preserves one original card, pipeline filter, reload, original route and unverified status');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
