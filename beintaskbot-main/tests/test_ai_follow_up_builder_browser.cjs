const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||undefined,args:['--no-sandbox']});
  try{
    for(const [width,height] of [[1300,900],[390,844]]){
      const page=await browser.newPage({viewport:{width,height}});
      page.on('pageerror',e=>console.error('Synthetic browser:',e.message));
      await page.route('https://builder.test/',r=>r.fulfill({contentType:'text/html',body:'<span id="aiFollowUpsTabLabel"></span><div id="aiFollowUps"></div>'}));
      await page.goto('https://builder.test/');
      await page.addStyleTag({path:path.resolve(__dirname,'../docs/tenant-ai-dashboard.css')});
      await page.addStyleTag({content:':root{--card:#fff;--ink:#151515;--paper:#f4f4f4;--line:#ddd;--muted:#667;--brand:#0674b3}html[data-app-theme=dark]{--card:#151515;--ink:#fff;--paper:#242424;--line:#444;--muted:#aaa;--brand:#40a9e0}'});
      await page.evaluate(()=>window.tenantI18n={language:'ru'});
      await page.addScriptTag({path:path.resolve(__dirname,'../docs/tenant-ai-follow-up-builder.js')});
      await page.addScriptTag({path:path.resolve(__dirname,'../docs/tenant-ai-follow-ups.js')});
      await page.evaluate(()=>{
        window.commands=[];
        window.tenantAIFollowUps.open({id:'SYNTHETIC',role:'primary'},async(path,method,data)=>{
          if(path.startsWith('agents/options'))return {pipelines:[{pipeline_id:'P',name:'Продажи'}],stages:[{pipeline_id:'P',stage_id:'A',name:'Перезвонить'}]};
          if(data)window.commands.push(data);
          return {scenarios:[],simulations:[],history:[],repeat_contact:{available:true,builder_live:true,results:[]}};
        });
      });
      await page.locator('[data-fub-new]').click();
      const themes={};for(const theme of ['light','dark']){await page.evaluate(value=>document.documentElement.dataset.appTheme=value,theme);themes[theme]=await page.locator('.fub-form').evaluate(el=>({background:getComputedStyle(el).backgroundColor,color:getComputedStyle(el).color,input:getComputedStyle(el.querySelector('input[name=name]')).backgroundColor}));}assert.notEqual(themes.light.background,themes.dark.background);assert.notEqual(themes.light.color,themes.dark.color);assert.notEqual(themes.light.input,themes.dark.input);await page.evaluate(()=>document.documentElement.dataset.appTheme='light');
      await page.locator('input[name=name]').fill('Проверка');
      await page.locator('[name=fub-delay-0]').fill('2');
      await page.locator('[name=fub-unit-0]').selectOption('days');
      await page.locator('[name=fub-content-0-0]').fill('Синтетика');
      await page.locator('[data-fub-add-action="0"]').click();
      await page.locator('[name=fub-stage-0-1]').selectOption('A');
      const summary=page.locator('[data-fub-key="step-0"]>summary');
      assert.match(await summary.innerText(),/2 дня/);
      assert.match(await summary.innerText(),/Изменить этап сделки/);
      await summary.click();
      assert.equal(await page.locator('[name=fub-delay-0]').isVisible(),false);
      assert.equal(await page.locator('[data-fub-key="work"]').evaluate(node=>node.open),false);
      assert.equal(await page.locator('[data-fub-key="advanced"]').evaluate(node=>node.open),false);
      await page.locator('[data-fub-key="work"]>summary').click();
      assert.equal(await page.locator('.fub-day').count(),7);
      await page.locator('[name=fub-work]').check();
      await page.locator('[name=fub-end-0]').fill('17:30');
      await page.locator('[data-fub-add-step]').click();
      assert.equal(await page.locator('.fub-step').count(),2);
      await page.locator('[name=fub-content-1-0]').fill('Второе синтетическое сообщение');
      const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
      assert.equal(overflow,false);
      if(process.env.FOLLOW_UP_SCREENSHOTS){
        await page.screenshot({path:path.join(process.env.FOLLOW_UP_SCREENSHOTS,'follow-up-builder-'+width+'.png'),fullPage:true});
      }
      const invalid=await page.locator('[data-fub]').evaluate(form=>[...form.elements].filter(e=>e.validationMessage).map(e=>[e.name,e.validationMessage,e.value]));
      assert.deepEqual(invalid,[]);
      await page.locator('[data-fub] [type=submit]').click();
      await page.waitForFunction(()=>window.commands.filter(c=>c.action==='save').length===1);
      const config=await page.evaluate(()=>window.commands.find(c=>c.action==='save').config);
      assert.equal(config.steps.length,2);
      assert.equal(config.steps[0].unit,'days');
      assert.equal(config.steps[0].actions[0].content,'Синтетика');
      assert.deepEqual(config.steps[0].actions[1].parameters,{stage_id:'A'});
      assert.equal(config.work_hours.days[0].end,'17:30');
      await page.close();
    }
    console.log('Builder: desktop and mobile expanded/collapsed, ordered actions and weekly schedule passed');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
