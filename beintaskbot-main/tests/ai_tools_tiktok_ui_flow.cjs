const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined)});
  try{
    const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(process.env.AI_TOOLS_FLOW_URL);
    const phone=process.env.AI_TOOLS_FLOW_MODE==='phone';
    const approve=page.getByRole('button',{name:phone?'Добавить внутреннюю заметку':'Создать задачу',exact:true});
    await approve.waitFor();
    if(phone){assert(!(await page.locator('body').innerText()).includes('+994700000001'));assert(!(await page.locator('#operatorAIToolOperations').innerText()).includes('0001'));}
    if(process.env.AI_TOOLS_FLOW_MODE!=='reply'){
      const response=page.waitForResponse(r=>r.url().includes('/tool-operations/'));
      await approve.click();
      const result=await (await response).json();
      assert.equal(result.result.state,'applied');
      if(phone)assert.match(result.result.result.comment_id,/^[0-9a-f-]{36}$/i);
      await page.getByText(phone?'Добавлена заметка с неподтверждённым номером':'Задача создана',{exact:true}).waitFor();
      assert.equal(await approve.count(),0);
      if(phone){assert(!(await page.locator('body').innerText()).includes('+994700000001'));assert(!(await page.locator('#operatorAIToolOperations').innerText()).includes('0001'));}
    }else{
      await page.getByRole('button',{name:'Ответ клиента',exact:true}).click();
      await page.getByText('Клиент ответил. Ожидающее действие больше нельзя подтвердить.',{exact:true}).first().waitFor();
      assert.equal(await approve.count(),0);
      assert.equal(await page.getByText('Задача создана',{exact:true}).count(),0);
    }
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    assert.deepEqual(errors,[]);
    console.log('PASS real HTTP/SQL TikTok UI flow',process.env.AI_TOOLS_FLOW_MODE);
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
