const assert=require('node:assert/strict');
const {test}=require('node:test');
const {mount,settle,until,writes,edit,submit,input}=require('./employee_card_fixture.cjs');
const route='/api/platform/workflow';
const editable=['display_name','role','active','work_settings'];
const manager={role:'manager',editable_fields:editable,work_settings:{version:'original-work-settings',values:{creation_requires_admin:true,completion_requires_admin:false,deal_completion_requires_admin:true}}};
const pipeline=(id,name)=>({pipeline_id:id,name,active:true,settings:{provider:'beintaskbot'}});
function syntheticWorkflow(b,{prior,conflict=false,badReceipt=false}={}){
 const original=b.w.fetch,posts=[],gets=[],state={prior,conflict,badReceipt};
 const workflow=ids=>({success:true,pipelines:[pipeline(1,'Synthetic Inbox'),pipeline('2','Synthetic Sales'),pipeline('3','Synthetic Projects')],policies:[{policy_key:'members',value:{22:{pipeline_ids:ids,ai_enabled:true},23:{pipeline_ids:['2']}}}]});
 const reply=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}});
 b.w.fetch=(input,options={})=>{
  const path=new URL(String(input),b.w.location.href).pathname;
  if(path===route+'/catalog')throw Error('Unexpected legacy Kommo catalog request');
  if(path!==route)return original(input,options);
  if(options.method!=='POST'){gets.push(path);return Promise.resolve(reply(workflow(state.prior)));}
  const payload=JSON.parse(options.body);posts.push(payload);
  if(state.conflict)return Promise.resolve(reply({success:false,error:'Vərəq girişi dəyişib. Ayarları yeniləyin.'},400));
  state.prior=payload.member_pipeline_changes[0].pipeline_ids;
  return Promise.resolve(reply(workflow(state.badReceipt?['1']:state.prior)));
 };
 return {posts,gets,state};
}
const section=form=>form.querySelector('[data-staff-funnel-access]');
const toggle=(form,id)=>form.querySelector('[data-staff-funnel][value="'+id+'"]');
const status=form=>form.querySelector('[data-funnel-status]').textContent;
test('active owner changes only the manager funnel assignments, retaining the exact raw CAS snapshot and unavailable IDs',async t=>{
 const b=await mount({role:'owner',row:manager});t.after(b.close);
 const api=syntheticWorkflow(b,{prior:[1,'missing']});
 const form=edit(b);
 assert.equal(section(form)?.parentElement.dataset.staffPane,'rights');
 await until(()=>toggle(form,'2'));
 assert.equal(toggle(form,'1').checked,true);
 assert.equal(toggle(form,'missing').checked,true);
 assert.equal(toggle(form,'missing').disabled,true);
 toggle(form,'2').click();
 submit(b,form);await until(()=>/saved/i.test(status(form)));
 assert.deepEqual(api.posts,[{member_pipeline_changes:[{telegram_id:'22',expected_pipeline_ids:[1,'missing'],pipeline_ids:['1','missing','2']}]}]);
 assert.equal(writes(b).length,0);
 submit(b,form);await settle();
 assert.equal(api.posts.length,1);
 assert.deepEqual(api.gets,[route]);
});
test('conflict never retries blindly or resets other employee drafts, and refresh affects only the funnel section',async t=>{
 const b=await mount({role:'owner',row:manager});t.after(b.close);
 const api=syntheticWorkflow(b,{prior:null,conflict:true});
 const form=edit(b);await until(()=>toggle(form,'1'));
 const displayName=input(b,form,'display_name','Synthetic retained draft');
 toggle(form,'1').click();submit(b,form);await until(()=>/changed elsewhere/.test(status(form)));
 assert.equal(api.posts[0].member_pipeline_changes[0].expected_pipeline_ids,null);
 assert.equal(toggle(form,'1').checked,true);
 assert.equal(displayName.value,'Synthetic retained draft');
 submit(b,form);await settle();assert.equal(api.posts.length,1);assert.equal(writes(b).length,0);
 api.state.conflict=false;api.state.prior=['3'];form.querySelector('[data-funnel-reload]').click();
 await until(()=>toggle(form,'3')?.checked);
 assert.equal(displayName.value,'Synthetic retained draft');
 toggle(form,'2').click();submit(b,form);await until(()=>writes(b).length===1);
 assert.deepEqual(api.posts[1],{member_pipeline_changes:[{telegram_id:'22',expected_pipeline_ids:['3'],pipeline_ids:['3','2']}]});
 assert.deepEqual(writes(b)[0].body.changes,{display_name:'Synthetic retained draft'});
});
test('read-only, inactive, non-manager and non-owner cards never request the workflow',async t=>{
 for(const [role,row] of [['admin',manager],['owner',{...manager,active:false}],['owner',{...manager,role:'worker'}],['owner',{...manager,editable_fields:['display_name']}]]){
  const b=await mount({role,row});t.after(b.close);
  const api=syntheticWorkflow(b);const form=edit(b);assert(form);
  assert.equal(section(form),null);await settle();assert.deepEqual(api.gets,[]);
 }
});
test('retirement suppresses old task and deal overrides, even if an obsolete control is present',async t=>{
 const b=await mount({role:'owner',capabilities:{orders_replace_legacy_approvals:true},row:{...manager,role:'worker'}});t.after(b.close);
 const form=edit(b);
 for(const key of ['creation_requires_admin','completion_requires_admin','deal_completion_requires_admin'])assert.equal(form.querySelector('[data-work-setting="'+key+'"]'),null);
 const ai=form.querySelector('[data-work-setting="ai_enabled"]');assert(ai);ai.value='true';
 const obsolete=b.d.createElement('select');obsolete.dataset.workSetting='creation_requires_admin';obsolete.innerHTML='<option value="false" selected>No</option>';form.append(obsolete);
 submit(b,form);await until(()=>writes(b).length===1);
 assert.deepEqual(writes(b)[0].body.changes,{work_settings:{expected_version:'original-work-settings',changes:{ai_enabled:true}}});
});
