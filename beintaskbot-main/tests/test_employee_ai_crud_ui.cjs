const assert=require('node:assert/strict');
const {test}=require('node:test');
const {mount,edit,submit,until,writes}=require('./employee_card_fixture.cjs');
const actions=['view','create','update','delete'];
const work_settings={version:'work-v1',values:{ai_agents_manage:true,ai_enabled:true},defaults:{},notifications:[]};
const access_settings={version:'access-v1',scoped_access_enabled:true,scope_catalog:{ai_agents:actions},scoped_actions:{ai_agents:{view:'all',delete:'none'}},legacy_actions:{ai_agents:{view:true,create:true,update:true,delete:false}}};
test('AI management uses four existing CRUD operations without changing the dialog AI toggle or legacy grants',async t=>{
 const app=await mount({role:'owner',language:'ru',row:{role:'admin',editable_fields:['access_settings','work_settings'],work_settings,access_settings}});
 t.after(app.close);
 const form=edit(app), row=form.querySelector('[data-staff-pane=rights] [data-scope-row=ai_agents]');
 assert.match(row.querySelector('[role=rowheader]').textContent,/Управление ИИ-агентами/);
 assert.deepEqual([...row.querySelectorAll('[data-access-scope]')].map(x=>x.dataset.accessScope),['create','view','update','delete']);
 assert.equal(form.querySelector('[data-work-setting=ai_agents_manage]'),null);
 assert.equal(form.querySelector('[data-work-setting=ai_enabled]').value,'true');
 assert.equal(row.querySelector('[data-access-scope=create]').value,'legacy');
 assert.equal(row.querySelector('[data-access-scope=delete]').value,'none');
 const stale=app.d.createElement('input');stale.dataset.workSetting='ai_agents_manage';stale.value='false';form.append(stale);
 row.querySelector('[data-access-scope=update]').value='self';
 submit(app,form);
 await until(()=>writes(app).length===1);
 assert.deepEqual(writes(app)[0].body.changes,{access_settings:{expected_version:'access-v1',changes:{scopes:{ai_agents:{update:'self'}}}}});
});
test('legacy administrator still uses the existing control when four CRUD settings are not offered',async t=>{
 const app=await mount({role:'owner',row:{role:'admin',editable_fields:['work_settings'],work_settings}});
 t.after(app.close);
 assert.equal(edit(app).querySelector('[data-work-setting=ai_agents_manage]').value,'true');
});

test('personal Modules tab saves only navigation visibility and leaves CRUD intact',async t=>{
 const settings={...work_settings,module_pages:['customers','tasks'],values:{hidden_module_pages:['tasks'],ai_enabled:true}};
 const app=await mount({role:'owner',language:'ru',row:{role:'manager',editable_fields:['access_settings','work_settings'],work_settings:settings,access_settings}});
 t.after(app.close);
 const form=edit(app);
 form.querySelector('[data-staff-pane-tab=modules]').click();
 const pane=form.querySelector('[data-staff-pane=modules]');
 assert.equal(pane.hidden,false);
 assert.equal(form.querySelector('[data-staff-pane=rights]').hidden,true);
 const customers=pane.querySelector('[data-staff-module-page=customers]');
 assert.equal(customers.checked,true);
 assert.equal(pane.querySelector('[data-staff-module-page=tasks]').checked,false);
 customers.click(); submit(app,form);
 await until(()=>writes(app).length===1);
 assert.deepEqual(writes(app)[0].body.changes,{work_settings:{expected_version:'work-v1',changes:{hidden_module_pages:['customers','tasks']}}});
});
