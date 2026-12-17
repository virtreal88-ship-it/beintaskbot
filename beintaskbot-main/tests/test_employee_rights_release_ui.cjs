const assert=require('node:assert/strict');
const {test}=require('node:test');
const {mount,edit,settle,writes,submit}=require('./employee_card_fixture.cjs');
const work_settings={version:'test-only-1',values:{},defaults:{},
 module_pages:['customers','deals'],notifications:[{key:'task_created',channels:['internal']}]};
test('owner and admin own card keeps Details only; another employee still has rights and notifications when authorized',async t=>{
 for(const role of ['owner','admin']){
  const editable=['display_name','role','active','work_settings'];
  const b=await mount({actor:22,role,row:{role,editable_fields:editable,work_settings},otherRows:[{telegram_id:23,role:'worker',editable_fields:editable,work_settings}]});
  t.after(b.close);
  const own=edit(b);
  assert.deepEqual([...own.querySelectorAll('[data-staff-pane-tab]')].map(node=>node.dataset.staffPaneTab),['details']);
  assert.equal(own.elements.namedItem('role').disabled,true);
  submit(b,own);await settle();assert.equal(writes(b).length,0);
  b.d.querySelector('[data-staff-close]').click();
  const other=edit(b,'profile',23);
  assert.deepEqual([...other.querySelectorAll('[data-staff-pane-tab]')].map(node=>node.dataset.staffPaneTab),['details','rights','modules','notifications']);
  assert.equal(other.elements.namedItem('role').disabled,false);
 }
});
test('ordinary employee cannot navigate directly to a hidden module; existing route stays open without override',async t=>{
 const pages={profile:true,employees:true,customers:true};
 const b=await mount({role:'manager',pages:{...pages,customers:false},capabilities:{hidden_module_pages:['customers'],actions:{customers:{create:true,view:false}}}});t.after(b.close);
 assert.equal(b.w.tenantAppNavigate('customers',true),false);
 assert.equal(b.d.getElementById('view-customers').dataset.pageHidden,'true');
 assert.equal(b.d.getElementById('view-customers').classList.contains('active'),false);
 const legacy=await mount({role:'manager',pages});t.after(legacy.close);
 assert.equal(legacy.w.tenantAppNavigate('customers',true),true);
 assert.equal(legacy.d.getElementById('view-customers').classList.contains('active'),true);
});
