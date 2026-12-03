const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.isConnected=true;this.disabled=false;this.textContent='';}
  append(...items){this.children.push(...items);}
  after(child){this.sibling=child;}
  setAttribute(){}
  remove(){this.isConnected=false;}
  querySelector(){return null;}
  get childElementCount(){return this.children.length;}
}
const document={documentElement:{lang:'ru'},createElement:tag=>new Element(tag),getElementById:()=>null,addEventListener(){}};
const window={tenantI18n:{language:'ru'}};
vm.runInNewContext(fs.readFileSync('docs/tenant-ai-tools.js','utf8'),{document,window,Option:function(){}});
(async()=>{
  const anchor=new Element('p');anchor.parentElement=new Element('div');
  let calls=0;
  window.tenantAITools.showOperations(anchor,[{id:'one',tool_id:'task.create',text:'test'}],async()=>{
    calls++;const e=Error('ai_tool_existing_task');e.status=409;throw e;
  },()=>true);
  const [message,yes,no]=anchor.sibling.children[0].children;
  await yes.onclick();
  assert.equal(calls,1);
  assert.equal(message.textContent,'Такая открытая задача уже существует. Новая задача не создана.');
  assert.equal(yes.disabled,true);
  assert.equal(no.disabled,false);
  console.log('Duplicate task conflict is shown without a false success or retry.');
})().catch(error=>{console.error(error);process.exitCode=1;});
