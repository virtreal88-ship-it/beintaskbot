/* The normal CRM task form is exercised against a synthetic HTTP fixture. */
const assert=require('node:assert/strict');
const {JSDOM,VirtualConsole}=require(process.env.SUPPORT_CASES_JSDOM||'../.support-test-deps/node_modules/jsdom');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const settle=async()=>{for(let i=0;i<12;i++)await new Promise(resolve=>setTimeout(resolve,0));};
const dealTitle='<b>Exact title & original text</b>';
(async()=>{
  const dom=new JSDOM(appHtml(),{url:'https://fixture.test/app?view=tasks&lang=ru',runScripts:'dangerously',pretendToBeVisual:true,
    virtualConsole:new VirtualConsole(),beforeParse(w){w.Response=Response;w.Headers=Headers;w.Request=Request;w.matchMedia=()=>({matches:false,addEventListener(){}});w.eval('('+installFixture.toString()+')({standalone:true,empty:true})');}});
  const w=dom.window,d=w.document,f=w.taskFlowFixture,flow=w.tenantTaskFlow,$=id=>d.getElementById(id);
  const isOpen=id=>$(id).classList.contains('show');
  const foreignPosts=()=>f.calls.filter(row=>row.method==='POST'&&row.path==='/api/platform/crm/tasks');
  try{
    for(let i=0;i<10&&!w.tenantTaskBridge?.canCreate();i++)await settle();
    assert.equal(w.tenantTaskBridge.canCreate(),true);
    f.flags[1].local_completion=true;
    let dismissed=0;
    assert.equal(await flow.createForKommoDeal('9007199254740993',()=>true,()=>dismissed++,dealTitle,'Текст из ленты'),true);
    await settle();
    assert.equal(isOpen('tenantTaskModal'),false);
    assert.equal(isOpen('nativeTaskModal'),true);
    assert.equal($('nativeTaskText').value,'Сделка Kommo #9007199254740993 — '+dealTitle+'\n\nТекст из ленты');
    assert.equal($('nativeTaskDeal').value,'');
    assert(!f.calls.some(row=>row.path==='/api/platform/crm/tasks/options'),'local mode never opens external task options');
    $('nativeTaskModal').querySelector('[data-crm-close]').click();
    assert.equal(dismissed,1);

    f.flags[1].local_completion=false;
    f.flags[1].view=false;
    assert.equal(await flow.createForKommoDeal('7',()=>true,null,'No Kommo access'),true);
    await settle();
    const taskText=$('nativeTaskText').value+'Call the client.';
    $('nativeTaskText').value=taskText;
    $('nativeTaskDue').value='2099-11-10T10:30';
    $('nativeTaskResponsible').value='11';
    $('nativeTaskResponsible').dispatchEvent(new w.Event('change'));
    $('nativeTaskForm').dispatchEvent(new w.Event('submit',{cancelable:true}));
    await settle();
    const localPosts=f.calls.filter(row=>row.method==='POST'&&row.path==='/api/platform/crm/native/tasks');
    assert.equal(localPosts.length,1);
    assert.equal(localPosts[0].body.text,taskText);
    assert.equal(localPosts[0].body.deal_id,null);
    assert.equal(localPosts[0].body.origin,undefined);
    assert.equal(foreignPosts().length,0);

    f.flags[1].view=true;
    // The normal Kommo route remains offered to other tenants. A missing
    // selected deal is a preflight failure, never after a write.
    assert.equal(await flow.createForKommoDeal('999',()=>true,null,'Missing external options'),true);
    await settle();
    assert.equal(isOpen('nativeTaskModal'),true);
    assert.equal(isOpen('tenantTaskModal'),false);
    assert.match($('nativeTaskText').value,/#999 /);
    $('nativeTaskModal').querySelector('[data-crm-close]').click();
    assert.equal(await flow.createForKommoDeal('7',()=>true,null,'Active Kommo','Draft from feed'),true);
    assert.equal(isOpen('tenantTaskModal'),true);
    assert.equal($('taskBody').value,'Draft from feed');
    assert.equal(isOpen('nativeTaskModal'),false);
    w.tenantExternalTasks.leave();

    f.flags[1].local_completion=true;
    w.sessionStorage.setItem('crm-task:'+f.A+':11',JSON.stringify({
      request_id:'12345678-1234-4234-8234-123456789abc',text:'Unknown external task',lead_id:'7'}));
    await assert.rejects(flow.createForKommoDeal('7',()=>true,null,'Do not create twice'),/не подтверждён/i);
    assert.equal(isOpen('nativeTaskModal'),false);
    assert.equal(isOpen('tenantTaskModal'),false);
    assert.equal(foreignPosts().length,0);
    w.sessionStorage.removeItem('crm-task:'+f.A+':11');

    f.flags[0].create=false;
    assert.equal(await flow.createForKommoDeal('7',()=>true,null,'Read only'),false);
    assert.equal(isOpen('nativeTaskModal'),false);
    f.flags[0].create=true;
    let cardCurrent=true;
    f.hold=(url,method)=>method==='GET'&&url.pathname==='/api/platform/crm/tasks'&&url.searchParams.get('source')==='native';
    const opening=flow.createForKommoDeal('7',()=>cardCurrent,null,'Old card');
    for(let i=0;i<10&&!f.pending.length;i++)await settle();
    assert.equal(f.pending.length,1);
    cardCurrent=false;
    f.pending.shift()();
    assert.equal(await opening,false);
    assert.equal(isOpen('nativeTaskModal'),false);
    console.log('PASS Kommo deal task: local mode, normal standalone save, active external path, preflight fallback, pending and stale guards');
  }finally{w.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
