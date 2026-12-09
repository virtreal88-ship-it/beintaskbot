const {JSDOM,VirtualConsole}=require('../.support-test-deps/node_modules/jsdom');
const assert=require('node:assert/strict');
const {appHtml,installFixture}=require('./task_read_save_flow_fixture.cjs');
const pause=()=>new Promise(resolve=>setTimeout(resolve,60));
(async()=>{
 const captured={};const writes=[];
 const dom=new JSDOM(appHtml(),{url:'https://fixture.test/app?view=tasks&lang=ru',runScripts:'dangerously',
  pretendToBeVisual:true,virtualConsole:new VirtualConsole(),beforeParse(w){
   w.Response=Response;w.Headers=Headers;w.Request=Request;w.matchMedia=()=>({matches:false,addEventListener(){}});
   w.eval('('+installFixture.toString()+')({})');
   w.taskFlowFixture.flags[1].reschedule=false;
   const task=w.taskFlowFixture.kommo[0];task.source_revision=null;task.offline_edit_revision='a'.repeat(64);
   const fetch=w.fetch;w.fetch=async(input,options={})=>{
    const u=new URL(input,w.location);
    assert.notEqual(u.pathname,'/api/platform/crm/tasks/reschedule','retained move must not call Kommo');
    if(u.pathname!=='/api/platform/crm/tasks/offline-edit')return fetch(input,options);
    assert.equal(options.method,'POST');
    assert.equal(u.searchParams.get('expected_user_id'),'11');
    const command=JSON.parse(options.body);writes.push(command);
    return new Response(JSON.stringify({success:true,local_only:true,task:{...task,due_at:command.due_at,offline_edit_revision:'b'.repeat(64)}}),{status:200});
   };
   w.tenantChakraCRM={renderTasks:(rows,settings)=>captured[settings.source]={rows,settings}};
  }});
 const w=dom.window;
 try{
  for(let n=0;n<30&&!captured.kommo?.rows.length;n++)await pause();
  const select=w.document.getElementById('taskFeedSource');select.value='kommo';select.dispatchEvent(new w.Event('change',{bubbles:true}));await pause();
  const row=captured.kommo.rows[0],due='2032-02-02T10:00:00.000Z';
  assert(captured.kommo.settings.canMove(row));
  assert(!captured.kommo.settings.canMove({...row,offline_edit_revision:null}));
  assert(!captured.kommo.settings.canMove({...row,status:'completed'}));
  await captured.kommo.settings.onMove(row.id,due);
  assert.deepEqual(writes,[{task_id:row.id,expected_revision:'a'.repeat(64),due_at:due}]);
  assert.equal(captured.kommo.rows[0].due_at,due);
  assert.equal(captured.kommo.rows[0].text,row.text);
  assert.equal(captured.kommo.rows[0].offline_edit_revision,'b'.repeat(64));
  console.log('PASS retained Kommo drag uses CRM-only date command and preserves task text');
 }finally{w.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
