const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||'/usr/bin/chromium',args:['--no-sandbox']});
 try {
  for(const width of [390,1440])for(const mode of ['kanban','list']){
   const page=await browser.newPage({viewport:{width,height:900}});
   try {
    await page.setContent('<html lang="en"><body><div id="dealsList"></div></body></html>');
    await page.evaluate(()=>{window.tenantViewDemand={watch(){}};});
    await page.addScriptTag({content:fs.readFileSync('docs/tenant-chakra-ui.js','utf8')});
    await page.evaluate(({mode})=>{
     const placement={pipeline_id:'staff',stage_id:'review',pipeline_name:'Sales',stage_name:'Review'};
     const base={pipeline_id:'10',status_id:'100',native_placement:placement,native_placement_revision:'a'.repeat(64)};
     tenantChakraCRM.renderDealFeed([
       {...base,kommo_lead_id:55,name:'Retained deal',last_message:'Real latest message',
         last_note:{text:'Literal <em>note</em>'}},
       {...base,kommo_lead_id:56,name:'Unannotated retained deal',last_message:'Message without saved notes'},
     ],()=>{}, {sources:['kommo','native'],mode,offlineKommo:true,
       nativeRows:[{id:'native-fixture',title:'Native deal',pipeline_id:'staff',stage_id:'review',
           last_message:'Native distinct message',last_note:{text:'Native distinct note'}},
         {id:'native-voice',title:'Native voice deal',pipeline_id:'staff',stage_id:'review',last_message_kind:'audio'}],
       nativeWorkflows:[placement],nativeHiddenStages:[]});
    },{mode});
    await page.getByText('Literal <em>note</em>',{exact:true}).waitFor();
    assert.equal(await page.locator('[data-deal-last-message]').count(),4);
    assert.equal(await page.locator('[data-deal-last-note]').count(),2);
    assert.equal(await page.locator('[data-deal-note-text]').filter({hasText:'Literal'}).textContent(),'Literal <em>note</em>');
    assert.equal(await page.locator('[data-deal-note-text] em').count(),0,'note content stays plain text');
    assert.equal(await page.getByText('Latest message',{exact:true}).count(),4);
    assert.equal(await page.getByText('Latest note',{exact:true}).count(),2);
    assert.equal(await page.locator('[data-deal-last-note]').first().evaluate(el=>getComputedStyle(el).borderInlineStartWidth),'3px');
    assert.equal(await page.getByText('Native distinct note',{exact:true}).count(),1);
    assert.equal(await page.getByText('Native distinct message',{exact:true}).count(),1);
    assert.equal(await page.getByText('Voice message',{exact:true}).count(),1);
   }finally{await page.close();}
  }
  console.log('PASS distinct licensed note/message styling on native and external outer cards, desktop/mobile Kanban/list');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
