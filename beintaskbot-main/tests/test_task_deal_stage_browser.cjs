/* Task card stage choice, consent and compound receipt, synthetic browser only. */
const assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');

function stageFixture(){
  const f=window.taskFlowFixture,fetchBase=window.fetch;
  const data=window.stageFixture={stage:'one',updated:'2026-12-01T00:00:00+00:00',writes:[],denied:false};
  const names={one:'Incoming',two:'Negotiating',three:'Review'};
  const json=(payload,status=200)=>new Response(JSON.stringify(payload),{status,headers:{'content-type':'application/json'}});
  window.fetch=async(input,options={})=>{
    const url=new URL(input,location.href),task=f.native[0], method=options.method||'GET';
    if(url.pathname.endsWith('/native/tasks/'+f.task)&&url.searchParams.get('linked_deal_stage')==='1'){
      return json({success:true,deal_stage:{deal_id:f.deal,pipeline_id:'local',stage_id:data.stage,
        stage_name:names[data.stage],updated_at:data.updated,can_move:!data.denied,
        stages:data.denied?[]:Object.entries(names).map(([stage_id,name])=>({stage_id,name}))}});
    }
    if(url.pathname.endsWith('/native/tasks/'+f.task)&&method==='POST'){
      const cmd=JSON.parse(options.body);
      data.writes.push(cmd);
      const move=cmd.linked_deal_stage;
      if(move&&(data.denied||move.deal_id!==f.deal||move.expected_updated_at!==data.updated)){
        return json({success:false,error:'deal_conflict'},409);
      }
      if(move){data.stage=move.stage_id;data.updated=new Date(Date.parse(data.updated)+1000).toISOString();}
      if(cmd.action==='complete')task.status='completed';
      if(cmd.action==='reopen')task.status='open';
      if(cmd.action==='update')Object.assign(task,{text:cmd.text,responsible_id:cmd.responsible_id,due_at:cmd.due_at,priority:cmd.priority});
      task.updated_at=new Date(Date.parse(task.updated_at)+1000).toISOString();
      const receipt=move?{deal_stage_change:{deal_id:f.deal,pipeline_id:'local',stage_id:data.stage}}:{};
      return json({success:true,task:{...task,...receipt}});
    }
    return fetchBase(input,options);
  };
}
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
  try{
    for(const width of [390,1440]){
      const page=await browser.newPage({viewport:{width,height:width===390?740:900}});
      const errors=[];page.on('pageerror',e=>errors.push(e.message));
      await page.addInitScript({content:'('+installFixture.toString()+')({});('+stageFixture.toString()+')();'});
      await page.route('https://fixture.test/app**',r=>r.fulfill({contentType:'text/html',body:appHtml()}));
      await page.goto('https://fixture.test/app?view=tasks&lang=en');
      await page.waitForFunction(()=>window.tenantTaskFlow?.sourceActions('native').view);
      const open=()=>page.evaluate(()=>window.tenantTaskFlow.open('native',window.taskFlowFixture.task,{push:false}));
      const writes=()=>page.evaluate(()=>window.stageFixture.writes);
      assert(await open());
      const stage=page.locator('[data-task-linked-deal-stage] select');
      await stage.waitFor(); assert.equal(await stage.inputValue(),'one'); assert.equal((await writes()).length,0);
      const save=page.locator('#taskFlowCard [data-crm-header-save]');
      const priority=page.locator('#taskFlowCardPriority select');
      assert.equal(await priority.isVisible(),true,'priority stays visible after tabs render');
      assert.equal(await page.locator('#taskFlowCardBody [data-native-card-priority]').count(),0);
      const geometry=await priority.evaluate(control=>{
        const rect=control.getBoundingClientRect(), title=document.querySelector('#taskFlowCardTitle').getBoundingClientRect();
        const style=getComputedStyle(control);
        return {aligned:Math.abs(rect.y+rect.height/2-title.y-title.height/2)<=7,border:style.borderTopWidth,fill:style.backgroundColor};
      });
      assert.deepEqual(geometry,{aligned:true,border:'0px',fill:'rgba(0, 0, 0, 0)'});
      const headerAlignment=await page.locator('#taskFlowCard .modal-head').evaluate(header=>{
        const center=e=>{const b=e.getBoundingClientRect();return b.top+b.height/2;};
        const heading=header.querySelector('.task-card-heading'),actions=header.querySelector('.crm-header-actions');
        return {aligned:Math.abs(center(heading)-center(actions))<=1,actionInset:getComputedStyle(actions).marginTop};
      });
      assert.deepEqual(headerAlignment,{aligned:true,actionInset:'10px'});
      await priority.selectOption('urgent');
      assert.equal(await priority.locator('..').getAttribute('data-priority'),'urgent');
      await stage.selectOption('two');
      assert.equal((await writes()).length,0,'choosing an option alone never writes the deal');
      await save.click();
      // The draft has value 'two' before Save resolves; the refreshed current-stage option proves the receipt was rendered.
      await page.waitForFunction(()=>{
        const select=document.querySelector('[data-task-linked-deal-stage] select');
        return window.stageFixture.writes.length===1&&select?.options[0]?.value==='two'&&select.value==='two'&&!select.disabled;
      });
      assert.equal((await writes())[0].priority,'urgent');
      assert.deepEqual((await writes())[0].linked_deal_stage,{
        deal_id:await page.evaluate(()=>window.taskFlowFixture.deal),
        pipeline_id:'local',stage_id:'two',expected_updated_at:'2026-12-01T00:00:00+00:00'});
      const complete=page.locator('#taskFlowCard .task-detail-completion-native [data-task-card-state]');
      const completionLayout=await complete.evaluate(button=>{
        const b=button.getBoundingClientRect(),group=button.parentElement,g=group.getBoundingClientRect();
        return {centered:Math.abs(b.left+b.width/2-g.left-g.width/2)<2, background:getComputedStyle(button).backgroundColor,
          width:b.width,groupWidth:g.width,topGap:getComputedStyle(group).marginTop,visible:b.top>=0&&b.bottom<=innerHeight&&button.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2))};
      });
      assert(completionLayout.centered&&completionLayout.visible,JSON.stringify(completionLayout));
      assert.equal(completionLayout.background,'rgb(241, 245, 249)');
      assert(Math.abs(completionLayout.width-completionLayout.groupWidth)<=1);
      assert.equal(completionLayout.topGap,'12px');
      await complete.click();
      const completionStage=page.locator('#nativeTaskCompletionDialog [data-task-linked-deal-stage] select');
      assert.equal(await completionStage.inputValue(),'two');
      await completionStage.selectOption('three');
      assert.equal((await writes()).length,1);
      await page.locator('[data-task-cancel-complete]').click();
      assert.equal(await stage.inputValue(),'two','cancel discards only changes made in the completion popup');
      await complete.click();
      assert.equal(await completionStage.inputValue(),'two');
      await completionStage.selectOption('three');
      await page.locator('[data-native-complete-confirm]').click();
      await page.waitForFunction(()=>window.stageFixture.writes.length===2&&
        document.querySelector('#taskFlowCard [data-task-status]')?.dataset.taskStatus==='completed');
      assert.equal((await writes())[1].action,'complete');
      assert.equal((await writes())[1].linked_deal_stage.stage_id,'three');
      await page.locator('#taskFlowCard [data-task-card-state]').click();
      await page.waitForFunction(()=>window.stageFixture.writes.length===3);
      assert.equal((await writes())[2].linked_deal_stage,undefined);
      await complete.click();
      assert.equal(await completionStage.inputValue(),'three');
      await page.locator('[data-native-complete-confirm]').click();
      await page.waitForFunction(()=>window.stageFixture.writes.length===4&&
        document.querySelector('#taskFlowCard [data-task-status]')?.dataset.taskStatus==='completed');
      assert.equal((await writes())[3].linked_deal_stage,undefined,'completing with the current stage does not request a move');
      assert.deepEqual(errors,[]);
      await page.close();
      console.log('PASS current stage, save, completion and reopen at '+width);
    }
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
