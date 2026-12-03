const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':undefined)});
  try{
    const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto(process.env.AI_TOOLS_FLOW_URL);
    const mode=process.env.AI_TOOLS_FLOW_MODE;
    if(mode.startsWith('existing-deal')){
      const host=page.locator('#operatorAIToolOperations');
      const approve=host.getByRole('button',{name:'Подтвердить действие',exact:true});
      await approve.waitFor();assert(await approve.isDisabled());
      const listResponse=page.waitForResponse(async r=>r.url().includes('/tool-operations/')&&r.request().postDataJSON()?.decision==='list_deals');
      await host.getByRole('button',{name:'Выберите существующую сделку',exact:true}).click();
      const listed=await (await listResponse).json();
      assert.equal(listed.result.state,'selection_required');assert.equal(listed.result.deals.length,2);
      const select=host.locator('select');assert.equal(await select.inputValue(),'');
      const second=listed.result.deals.find(x=>x.title==='Synthetic second deal');
      const options=await select.locator('option').evaluateAll(rows=>rows.map(x=>({value:x.value,text:x.textContent})));
      await select.selectOption(options.find(x=>x.text.includes('Synthetic second deal')).value);
      if(mode!=='existing-deal')await page.evaluate(()=>fetch('/fixture/change-deal',{method:'POST'}));
      const response=page.waitForResponse(r=>r.url().includes('/tool-operations/')&&r.request().postDataJSON()?.decision==='approve');
      await host.getByRole('button',{name:/Подтвердить действие для сделки · Synthetic second deal/}).click();
      const reply=await response;
      if(mode==='existing-deal'){
        assert.equal(reply.status(),200);const body=await reply.json();
        assert.equal(body.result.state,'applied');assert.equal(body.result.result.deal_id,second.id);
        await host.getByText('Выполнено',{exact:true}).waitFor();
      }else{
        assert([403,404,409].includes(reply.status()));
        await host.getByText('Сделка, контекст или права изменились. Обновите предложение и выберите сделку заново.',{exact:true}).waitFor();
        assert.equal(await host.getByText('Выполнено',{exact:true}).count(),0);
        assert(await select.isDisabled());
      }
      assert.deepEqual(errors,[]);console.log('PASS real HTTP/SQL TikTok UI flow',mode);return;
    }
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
