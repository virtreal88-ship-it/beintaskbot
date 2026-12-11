const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {chromium}=require(process.env.PLAYWRIGHT_PATH||'../.support-test-deps/node_modules/playwright');
const {selectAppLanguage}=require('./account_controls_browser.cjs');

const root=path.resolve(__dirname,'..');
const tenant='00000000-0000-0000-0000-000000000065';
const profile={success:true,member:{tenant_id:tenant,telegram_id:11,role:'owner',active:true},capabilities:{modules:{ai_agents:true}}};
const screenshotDir=process.env.FOLLOW_UP_SCREENSHOTS;

function startApi(){
  const env={...process.env,PYTHONPATH:[root,__dirname,process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
    DATABASE_URL:'postgresql://invalid.invalid/disabled'};
  const child=spawn(process.env.FOLLOW_UP_TEST_PYTHON||'python',['tests/test_tenant_ai_follow_up_store.py'],{cwd:root,env});
  let output='',errors='';
  child.stderr.on('data',chunk=>errors+=chunk);
  const finished=new Promise(resolve=>child.on('close',resolve));
  const url=new Promise((resolve,reject)=>{
    const timeout=setTimeout(()=>{child.stdin.end();reject(new Error('Follow-up API startup timed out '+errors));},40000);
    child.on('error',error=>{clearTimeout(timeout);reject(error);});
    child.on('close',code=>{clearTimeout(timeout);reject(new Error('Follow-up API exited '+code+' '+errors));});
    child.stdout.on('data',chunk=>{
      output+=chunk;
      const match=output.match(/FOLLOW_UP_URL=(http:\/\/127\.0\.0\.1:\d+)\r?\n/);
      if(match){clearTimeout(timeout);resolve(match[1]);}
    });
  });
  return {url,stop:async()=>{child.stdin.end('close\n');await finished;}};
}

(async()=>{
  const api=startApi();
  let browser;
  try{
    const apiUrl=await api.url;
    browser=await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE_PATH||(fs.existsSync('/usr/bin/chromium')?'/usr/bin/chromium':chromium.executablePath()),args:['--no-sandbox']});
    const modes=[[1366,1000,'ru'],[390,844,'ru'],[390,844,'az'],[1366,1000,'en']];
    for(const [index,[width,height,locale]] of modes.entries()){
      const agent={id:'00000000-0000-0000-0000-'+(301+index).toString(16).padStart(12,'0'),name:'Поддержка клиентов',
                   instructions:'Помогай клиентам.',role:'primary',version:1,enabled:true,mode:'manual',scopes:[]};
      const page=await browser.newPage({viewport:{width,height}});
      const errors=[], commands=[], outbound=[];
      page.on('pageerror',error=>errors.push(error.message));
      page.on('dialog',dialog=>dialog.accept());
      await page.route('**/*',async route=>{
        const req=route.request(), pathname=new URL(req.url()).pathname;
        if(pathname==='/app')return route.fulfill({path:path.join(root,'docs/tenant-app.html')});
        if(pathname.startsWith('/assets/')){
          const file=path.join(root,'docs',path.basename(pathname));
          return fs.existsSync(file)?route.fulfill({path:file}):route.fulfill({status:404,body:''});
        }
        if(pathname==='/api/platform/me')return route.fulfill({json:profile});
        let data={};
        if(pathname.endsWith('/agents'))data=[agent];
        else if(pathname.endsWith('/agents/options'))data={models:[],connect_channels:[],external_channels:[],channels:[],pipelines:[],stages:[]};
        else if(pathname.endsWith('/agents/settings'))data={enabled:true};
        else if(pathname.endsWith('/follow-ups')){
          const payload=req.method()==='POST'?req.postDataJSON():undefined;
          if(payload)commands.push(payload);
          const response=await fetch(apiUrl+pathname.replace('/api/platform/ai',''),{
            method:req.method(),headers:{Origin:'https://crm.test',...(payload?{'Content-Type':'application/json'}:{})},
            ...(payload?{body:JSON.stringify(payload)}:{})
          });
          const body=await response.json();
          if(!response.ok)errors.push(String(response.status)+' '+String(body.error));
          return route.fulfill({status:response.status,json:body});
        }else if(pathname.endsWith('/dialogs'))data={dialogs:[],channels:[],agents:[]};
        else if(pathname.endsWith('/support-tickets'))data={tickets:[],channels:[],members:[]};
        else if(/(chat\/send|delivery|webhook)/.test(pathname)&&req.method()==='POST')outbound.push(pathname);
        return route.fulfill({json:{success:true,result:data}});
      });
      await page.goto('https://crm.test/app?view=ai_agents');
      await selectAppLanguage(page,locale);
      await page.locator('[data-edit-agent]').first().click();
      await page.locator('[data-ai-section-nav="follow-ups"]').click();
      await page.locator('[data-fu-new]').click();
      const themeColors={};
      for(const theme of ['light','dark']){
        await page.evaluate(value=>document.documentElement.dataset.appTheme=value,theme);
        themeColors[theme]=await page.locator('#aiFollowUps .fu-editor').evaluate(el=>({background:getComputedStyle(el).backgroundColor,color:getComputedStyle(el).color,input:getComputedStyle(el.querySelector('input:not([type=checkbox])')).backgroundColor}));
      }
      assert.notEqual(themeColors.light.background,themeColors.dark.background,'form follows the selected theme');
      assert.notEqual(themeColors.light.color,themeColors.dark.color,'form text follows the selected theme');
      assert.notEqual(themeColors.light.input,themeColors.dark.input,'input follows the selected theme');
      await page.evaluate(()=>document.documentElement.dataset.appTheme='light');
      assert.equal(await page.locator('[data-fu-editor] [name="enabled"]').isChecked(),false);
      await page.locator('[data-fu-editor] [name="name"]').fill('Уточнение после консультации');
      await page.locator('[name="condition"]').fill('Клиент не ответил после консультации по настройке кассы.');
      await page.locator('[name="delay0"]').fill('2');
      await page.locator('[name="content0"]').fill('Здравствуйте! Удалось ли настроить кассу?');
      await page.locator('[data-fu-add]').click();
      await page.locator('[name="kind1"]').selectOption('task.create');
      await page.locator('[name="unit1"]').selectOption('days');
      await page.locator('[name="content1"]').fill('Уточнить, нужна ли помощь с настройкой.');
      await page.locator('[data-fu-move="-1"][data-index="1"]').click();
      assert.equal(await page.locator('[name="kind0"]').inputValue(),'task.create');
      await page.locator('[data-fu-move="-1"][data-index="1"]').click();
      await page.locator('[data-fu-editor] button[type="submit"]').click();
      await page.locator('[data-fu-test]').waitFor();
      assert.deepEqual(commands[0].config.steps.map(s=>s.kind),['fixed_message','task.create']);
      assert.equal(commands[0].config.steps[0].delay,2);
      assert.equal(await page.locator('#aiEditorDirtyStatus').isVisible(),false);
      await page.locator('[data-fu-test]').click();
      await page.locator('[data-fu-start] button[type="submit"]').click();
      await page.locator('[data-fu-run]').waitFor();
      assert.equal(commands[1].source,'beintaskbot');
      assert.equal(commands[1].has_deal,false);
      await page.locator('[data-fu-run] [name="minutes"]').fill('120');
      await page.locator('[data-fu-run] button[type="submit"]').click();
      await page.waitForFunction(()=>document.querySelectorAll('.fu-history li').length===2);
      assert.equal(commands[2].minutes,120);
      await page.locator('[data-fu-edit]').click();
      assert(new URL(page.url()).searchParams.get('ai_followup'));
      await page.reload();
      await page.locator('[data-fu-editor]').waitFor({state:'visible'});
      assert.equal(await page.locator('[data-fu-editor] [name=name]').inputValue(),'Уточнение после консультации');
      await page.goBack();
      await page.locator('[data-fu-edit]').waitFor({state:'visible'});
      await page.goForward();
      await page.locator('[data-fu-editor]').waitFor({state:'visible'});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      if(screenshotDir&&locale==='ru'){
        fs.mkdirSync(screenshotDir,{recursive:true});
        await page.evaluate(()=>{document.querySelector('#aiFollowUps').scrollIntoView({block:'start'});window.scrollBy(0,-185);});
        await page.screenshot({path:path.join(screenshotDir,`follow-ups-${width===390?'mobile':'desktop'}.png`)});
        if(width===390){
          await page.locator('[data-fu-run]').scrollIntoViewIfNeeded();
          await page.evaluate(()=>document.querySelector('[data-fu-run]').scrollIntoView({block:'center'}));
          await page.screenshot({path:path.join(screenshotDir,'follow-ups-mobile-history.png')});
        }
      }
      await page.locator('[data-fu-editor-back]').click();
      await page.locator('[data-fu-cancel]').click();
      await page.locator('[data-fu-run]').waitFor({state:'hidden'});
      assert.equal(commands[3].action,'cancel');
      for(const order of [['deal.create','deal.assign','deal.move'],['deal.create','deal.move','deal.assign']]){
        await page.locator('[data-fu-new]').click();
        await page.locator('[data-fu-editor] [name="name"]').fill('Deal assignment '+order.join('-'));
        await page.locator('[data-fu-editor] [name="condition"]').fill('Synthetic customer asks for a deal');
        for(let i=0;i<order.length;i++){
          if(i)await page.locator('[data-fu-add]').click();
          await page.locator('[name="kind'+i+'"]').selectOption(order[i]);
          for(const input of await page.locator('[name^="parameter'+i+'_"]').all()){
            const name=await input.getAttribute('name');
            if(name.endsWith('_target')){await input.selectOption('previous');continue;}
            await input.fill(name.endsWith('responsible_id')?'11':name.endsWith('title')?'Synthetic deal':'00000000-0000-0000-0000-000000000001');
          }
        }
        const assign=order.indexOf('deal.assign');
        for(let i=assign;i>0;i--)await page.locator('[data-fu-move="-1"][data-index="'+i+'"]').click();
        const before=commands.length;
        await page.locator('[data-fu-editor] button[type="submit"]').click();
        assert.equal(commands.length,before,'invalid predecessor must not reach the API');
        for(let i=0;i<assign;i++)await page.locator('[data-fu-move="1"][data-index="'+i+'"]').click();
        await page.locator('[name="parameter'+assign+'_responsible_id"]').fill('');
        await page.locator('[data-fu-editor] button[type="submit"]').click();
        assert.equal(commands.length,before,'missing responsible must not reach the API');
        await page.locator('[name="parameter'+assign+'_responsible_id"]').fill('11');
        await page.locator('[data-fu-editor] button[type="submit"]').click();
        await page.locator('[data-fu-editor]').waitFor({state:'hidden'});
        assert.deepEqual(commands.at(-1).config.steps.map(s=>s.kind),order);
        assert.equal(commands.at(-1).config.steps[assign].parameters.responsible_id,11);
      }

      await page.locator('[data-fu-new]').click();
      await page.locator('[data-fu-editor] [name="name"]').fill('Explicit existing deal');
      await page.locator('[data-fu-editor] [name="condition"]').fill('Synthetic assignment request');
      await page.locator('[name="kind0"]').selectOption('deal.assign');
      assert.equal(await page.locator('[name="parameter0_target"]').inputValue(),'previous');
      await page.locator('[name="parameter0_responsible_id"]').fill('11');
      const noTarget=commands.length;
      await page.locator('[data-fu-editor] button[type="submit"]').click();
      assert.equal(commands.length,noTarget,'default previous cannot silently select an existing deal');
      await page.locator('[name="parameter0_target"]').selectOption('existing');
      await page.locator('[data-fu-editor] button[type="submit"]').click();
      await page.locator('[data-fu-editor]').waitFor({state:'hidden'});
      assert.deepEqual(commands.at(-1).config.steps[0].parameters,{responsible_id:11,target:'existing'});
      assert.deepEqual(outbound,[]);
      assert.deepEqual(errors,[]);
      console.log(`PASS Follow-ups ${width}px ${locale}: edit, order, simulate without deal, history, cancel`);
      await page.close();
    }
  }finally{if(browser)await browser.close();await api.stop();}
})().catch(error=>{console.error(error);process.exitCode=1;});

