const assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
const {html,installFixture,installDeals}=require('./deal_source_picker_fixture.cjs');
function placementFixture(options){
  if(options.staff)taskFlowFixture.profile.role='manager';
  taskFlowFixture.profile.integrations=[{provider:'kommo',status:'disconnected'}];
  taskFlowFixture.profile.capabilities.actions.deals.delete=true;
  const fetchBase=window.fetch;
  let archived=false;
  window.archiveCalls=[];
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
      sessionStorage.setItem(storedKey,JSON.stringify(placement));
      return result({lead_id:command.lead_id,native_placement_revision:next,native_placement:placement});
    }
    if(p==='/api/platform/crm/deals/local-archive'){const command=JSON.parse(opts.body);archiveCalls.push(command);archived=true;return result({lead_id:command.lead_id,archived:true});}
    if(p==='/api/platform/crm/deal/notes')offlineNoteRequests.push(u.href);
    if(p==='/api/platform/crm/deal'){
      placementOpens.push(u.searchParams.get('lead_id'));
      window.tenantTaskFlow={capture:()=>({}),current:()=>true,sourceActions:()=>({view:true}),identity:()=>'',api:window.fetch,
        read:async()=>({sources:[]}),readLinkedTasks:async()=>({tasks:[]})};
      const moved=JSON.parse(sessionStorage.getItem(storedKey)), id=Number(u.searchParams.get('lead_id'));
      return result({deal:{kommo_lead_id:id,name:id===1?'Kommo Alpha':'Kommo Beta',pipeline_id:'1',status_id:'10',stage_name:'New',
        ...(id===1?{native_placement:moved,native_placement_revision:moved?next:rev,kommo_archive_revision:rev,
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
      return result({...data,deals:data.deals.filter(row=>!archived||String(row.kommo_lead_id)!=='1').map(row=>String(row.kommo_lead_id)==='1'?{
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
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    await page.addInitScript('('+installFixture.toString()+')({});('+installDeals.toString()+')({});('+placementFixture.toString()+')('+JSON.stringify({staff:process.env.DEAL_ARCHIVE_STAFF==='1'})+')');
    const cardScript=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8');
    const shell=html().replace('</body>',()=>'<script>'+cardScript.replace(/<\/script/gi,'<\\/script')+'</script></body>');
    await page.route('**/*',r=>r.request().isNavigationRequest()?r.fulfill({contentType:'text/html',body:shell}):r.abort());
    await page.goto('https://fixture.test/app?view=deals&lang=ru');
    const first=page.locator('[data-deal-source="kommo"][data-deal-open-surface="1"]');
    await page.getByRole('button',{name:'Таблица',exact:true}).click();
    await page.locator('tr[data-deal-source=kommo][data-deal-open-surface="1"]').getByText('Kommo Alpha',{exact:true}).click();
    const card=page.locator('#dealModal'),actions=card.getByRole('button',{name:'Действия',exact:true});
    const remove=card.getByRole('button',{name:'Удалить',exact:true}),confirm=page.locator('#crmRecordRemoval');
    await actions.click();
    assert.deepEqual(await card.locator('.crm-header-menu-panel button:visible').allTextContents(),['Удалить']);
    await remove.click();
    await confirm.getByRole('button',{name:'Отмена',exact:true}).click();
    assert.deepEqual(await page.evaluate(()=>archiveCalls),[]);
    if(!await remove.isVisible())await actions.click();
    await remove.click();
    await confirm.getByRole('button',{name:'Удалить',exact:true}).click();
    await card.waitFor({state:'hidden'});await first.waitFor({state:'detached'});
    assert.deepEqual(await page.evaluate(()=>archiveCalls),[{lead_id:'1',revision:'1'.repeat(64)}]);
    console.log('PASS: Kommo archive confirmation, cancel and one CRM-only write');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
