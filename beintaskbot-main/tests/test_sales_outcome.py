from uuid import uuid4

import pytest

from tenant_crm_native_tasks import NativeTaskAccessError,set_task_state
from tenant_sales_outcome import options,project
from test_internal_ai_tools import A,workspace,db,database


def create(workspace, *, sales):
    ident=str(uuid4())
    workspace.execute("""INSERT INTO saas_crm_native_tasks
      (id,tenant_id,text,responsible_id,created_by,access_responsible_id,sales_handoff)
      VALUES(%s,%s,'Synthetic sales work',11,11,11,%s::jsonb)""",
      (ident,A,'{"contact_request":"callback"}' if sales else None))
    workspace.commit()
    return ident


def test_outcome_must_be_structured_and_sales_only_and_keeps_existing_note(workspace):
    regular=create(workspace,sales=False)
    sales=create(workspace,sales=True)
    for ident,code in [(regular,'contacted'),(sales,'other'),(sales,'deal_linked')]:
        with pytest.raises(NativeTaskAccessError,match='sales_outcome_unavailable'):
            set_task_state(A,ident,'completed',actor_id=11,sales_outcome=code)
    with pytest.raises(NativeTaskAccessError):
        set_task_state(A,sales,'completed',actor_id=987,sales_outcome='no_answer')
    row=set_task_state(A,sales,'completed',actor_id=11,sales_outcome='callback',
                       resolution='Customer asked for next week.')
    assert row['sales_outcome']=='callback' and row['resolution']=='Customer asked for next week.'
    reopened=set_task_state(A,sales,'open',actor_id=11)
    assert reopened['sales_outcome'] is None and reopened['resolution']=='Customer asked for next week.'
    assert set_task_state(A,regular,'completed',actor_id=11,resolution='Regular note')['resolution']=='Regular note'


def test_deal_linked_outcome_requires_real_active_deal_and_no_id_in_options(workspace):
    sales=create(workspace,sales=True)
    did=str(uuid4())
    workspace.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,settings)
        VALUES(%s,'native:sales','{"provider":"beintaskbot"}')""",(A,))
    workspace.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id)
        VALUES(%s,'native:sales','active')""",(A,))
    workspace.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id)
        VALUES(%s,%s,'Synthetic opportunity','native:sales','active')""",(did,A))
    workspace.execute("UPDATE saas_crm_native_tasks SET deal_id=%s WHERE tenant_id=%s AND id=%s",(did,A,sales))
    workspace.commit()
    record={'sales_handoff':{'contact_request':'callback'},'status':'open','deal_id':did,
            'linked_deal_active':True,'capabilities':{'complete':True}}
    assert options(record)[-1]=='deal_linked' and did not in options(record)
    assert not project(record).get('linked_deal_active')
    row=set_task_state(A,sales,'completed',actor_id=11,sales_outcome='deal_linked')
    assert row['sales_outcome']=='deal_linked'
