const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'../.support-test-deps/node_modules/playwright');
const docs=path.join(__dirname,'../docs');
const route={provider:'instagram',channel_id:'00000000-0000-0000-0000-000000000201',conversation_id:'thread-a',
  lead_id:0,source_revision:'a'.repeat(64)};
const record='00000000-0000-0000-0000-000000001111';
const member={tenant_id:'00000000-0000-0000-0000-000000000101',telegram_id:23};
const locales={
  ru:['Исходное сообщение','Сохранить номер','Указан сотрудником','Диалоги контакта','Найти','Диалог Instagram'],
  az:['Mənbə mesaj','Nömrəni saxla','Əməkdaş daxil edib','Əlaqənin dialoqları','Axtar','Instagram dialoqu'],
  en:['Source message','Save phone','Entered by staff','Contact conversations','Search','Instagram conversation']
};

async function scenario(browser,width,language){
  const page=await browser.newPage({viewport:{width,height:800}});
  const errors=[],requests=[];
  const [source,save,staff,channels,search,origin]=locales[language];
  let canManage=true,phone={phone:'+994501234567',origin:'customer_message',revision:1,source_message:'mid1'};
  const docsByKind={contacts:[{kind:'contact',display_name:'Linked contact',id:record}],tasks:[],deals:[],tickets:[],companies:[]};
  page.on('pageerror',err=>errors.push(err.message));
  await page.route('**/*',async intercepted=>{
    if(intercepted.request().isNavigationRequest()){
      return intercepted.fulfill({contentType:'text/html',body:'<section id="records"></section><aside id="origin"></aside>'});
    }
    assert.equal(new URL(intercepted.request().url()).pathname,'/api/platform/dialog-documents');
    const command=intercepted.request().postDataJSON();requests.push(command);
    assert.equal(command.expected_user_id,member.telegram_id);
    assert.equal(command.expected_tenant_id,member.tenant_id);
    if(command.action!=='instagram_origins'){
      assert.equal(command.route.provider,'instagram');assert.equal(command.route.conversation_id,route.conversation_id);
      assert.equal(command.expected_route_revision,route.source_revision);
    }
    let result={route_revision:route.source_revision};
    switch(command.action){
      case 'list':Object.assign(result,{documents:docsByKind,can_manage:canManage,create_kinds:canManage?['task']:[],
        suggested_deals:canManage?[{id:record,label:'Suggested deal'}]:[]});break;
      case 'set_phone':
        assert.deepEqual(command.fields,{previous_revision:1,phone:'+994552223344'});
        phone={phone:command.fields.phone,origin:'staff',source_message:null,revision:2};
        // fall through to the same server response shape
      case 'phone':Object.assign(result,{phone,candidates:[]});break;
      case 'search':assert.equal(command.fields.query,'ACME');result.items=[{label:'Existing company',id:record}];break;
      case 'link':assert.equal(command.kind,'company');assert.equal(command.id,record);result.linked=true;break;
      case 'related_channels':result.routes=[{provider:'connect',channel_id:'wa',conversation_id:'wa-customer',lead_id:2}];break;
      case 'instagram_origins':result={routes:[route]};break;
      default:throw Error(command.action);
    }
    return intercepted.fulfill({json:{result}});
  });
  try{
    await page.goto('https://crm.test/app');
    await page.evaluate(({route,member,language})=>{
      window.tenantI18n={language};window.tenantProfileSnapshot={member,capabilities:{instagram_inbox:route.channel_id}};
      window.tenantTaskBridge={canCreate:()=>true,label:()=>'Task form'};
      window.tenantTaskFlow={createFromDialog:(_current,origin)=>window.taskOrigin=origin};
      window.tenantAppNavigate=(view,push)=>{
        if(view!=='dialogs'||push!==true)return false;
        history.pushState({view},'', '/app?view=dialogs');return true;
      };
      window.tenantOperator={openDialog:async(target,fromHistory,key,options)=>{
        if(target.provider==='connect'){window.related=target;return true;}
        window.backlink={target,fromHistory,key,options};return true;
      }};
      window.mountCrm=()=>{
        window.abort?.abort();window.abort=new AbortController();
        window.tenantInstagramCrm.mount({host:document.querySelector('#records'),route,member,
          row:{title:'Customer'},isCurrent:()=>true,signal:window.abort.signal,
          scrollToMessage:async id=>{window.message=id;return true;}});
      };
    },{route,member,language});
    for(const file of ['tenant-dialogue-crm-panel.js','tenant-instagram-crm.js'])await page.addScriptTag({path:path.join(docs,file)});
    await page.evaluate(()=>window.mountCrm());
    await page.getByRole('button',{name:source,exact:true}).click();
    assert.equal(await page.evaluate(()=>window.message),'mid1');
    await page.getByRole('button',{name:'Task form'}).click();
    assert.deepEqual(await page.evaluate(()=>window.taskOrigin),
      {kind:'dialog',provider:'instagram',channel_id:route.channel_id,conversation_id:route.conversation_id,source_revision:route.source_revision});
    await page.locator('input[type=tel]').fill('+994552223344');
    await page.getByRole('button',{name:save,exact:true}).click();
    await page.getByText(staff,{exact:true}).waitFor();
    await page.getByRole('button',{name:channels}).click();
    await page.getByRole('button',{name:'WhatsApp · wa-customer'}).click();
    assert.equal(await page.evaluate(()=>window.related.conversation_id),'wa-customer');
    assert.equal(requests.filter(r=>r.action==='link').length,0);
    await page.locator('select').selectOption('company');
    await page.locator('input:not([type])').fill('ACME');
    await page.getByRole('button',{name:search,exact:true}).click();
    await page.getByRole('button',{name:/Existing company/}).click();
    await page.getByRole('button',{name:/Suggested deal/}).waitFor();
    assert.equal(requests.filter(r=>r.action==='link').length,1);
    await page.evaluate(record=>window.tenantInstagramCrm.origins(document.querySelector('#origin'),'contact',record,()=>true),record);
    await page.getByRole('button',{name:origin,exact:true}).click();
    await page.waitForFunction(()=>Boolean(window.backlink));
    assert.deepEqual(await page.evaluate(()=>window.backlink),
      {target:{...route,nativeInstagram:true},fromHistory:false,key:'',options:{replaceHistoryEntry:true}});
    assert.equal(new URL(page.url()).searchParams.get('view'),'dialogs');
    await page.goBack();
    assert.equal(new URL(page.url()).searchParams.get('view'),null);
    canManage=false;await page.evaluate(()=>window.mountCrm());
    await page.getByText(staff,{exact:true}).waitFor();
    assert.equal(await page.getByRole('button',{name:save,exact:true}).count(),0);
    assert.equal(await page.getByRole('button',{name:'Task form'}).count(),0);
    assert.equal(await page.getByRole('button',{name:/Suggested deal/}).count(),0);
    assert.deepEqual(errors,[]);console.log('PASS Instagram CRM',width,language);
  }finally{await page.close();}
}
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||undefined});
  try{for(const [width,language] of [[1366,'ru'],[390,'az'],[360,'en']])await scenario(browser,width,language);}
  finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
