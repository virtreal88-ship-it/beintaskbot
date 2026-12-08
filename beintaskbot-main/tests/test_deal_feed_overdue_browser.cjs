const assert=require('node:assert/strict');
const {chromium}=require('../.support-test-deps/node_modules/playwright');
(async()=>{
 const b=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH,args:['--no-sandbox']});
 try{for(const width of [390,1440]){
  const p=await b.newPage({viewport:{width,height:830}});
  await p.setContent('<main></main>');
  await p.addScriptTag({path:'docs/tenant-kommo-deal-card.js'});
  const facts=await p.evaluate(()=>{
   const base={due_at:'2000-01-01T10:00:00Z',description:'Test task'};
   return [
     {...base,status:'open',source:'native'},
     {...base,status:'open',source:'kommo'},
     {...base,status:'completed',source:'kommo'},
     {...base,status:'open',source:'kommo',due_at:'2090-01-01T10:00:00Z'},
     {...base,source:'kommo'}
   ].map(task=>{
     const card=window.tenantKommoDealCard.taskFeedActivity(task);
     document.querySelector('main').append(card);
     return {red:!!card.querySelector('[data-task-overdue]'),color:card.querySelector('[data-task-overdue]')?.style.color, description:card.lastElementChild.textContent};
   });
  });
  assert.deepEqual(facts.map(x=>x.red),[true,true,false,false,false]);
  assert.match(facts[0].color,/danger/);
  assert.ok(facts.every(x=>x.description==='Test task'));
  await p.close();
 }console.log('PASS no overdue styling on completed, future or unknown task status at 390/1440');}
 finally{await b.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
