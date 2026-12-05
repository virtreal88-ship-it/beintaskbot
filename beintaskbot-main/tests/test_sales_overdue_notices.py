"""Real isolated SQL tests for native bell publication and read-time fencing."""
import pytest

import tenant_notification_center as center
import tenant_sales_overdue_notices as sales
from tenant_crm_native_tasks import set_task_state
from tenant_policy import validate_workflow_patch
from test_internal_ai_tools import A, B, PROFILE, database, db, workspace
from test_sales_outcome import create


def opt_in(db, tenant=A, actor=11, enabled=True):
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_at,updated_by)
      VALUES(%s,'sales_contact_monitor',jsonb_build_object('overdue_tasks',%s::boolean),now()-interval '1 hour',%s)
      ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(tenant,enabled,actor))
    db.commit()


def deadline(db,ident,minutes):
    db.execute("UPDATE saas_crm_native_tasks SET due_at=now()+(%s::int*interval '1 minute') WHERE id=%s",(minutes,ident))
    db.commit()


def scan(db):
    with db.cursor() as cur:
        result=sales.observe(cur)
    db.commit()
    return result


def test_overdue_sales_opt_in_exact_links_dedupe_and_auto_resolution(workspace,monkeypatch):
    monkeypatch.setattr(center,'_connect',lambda:workspace)
    missed=create(workspace,sales=True)
    older=create(workspace,sales=True)
    later=create(workspace,sales=True)
    support=create(workspace,sales=False)
    for ident,offset in [(missed,-5),(older,-70),(later,5),(support,-10)]:
        deadline(workspace,ident,offset)
    assert scan(workspace)==0
    opt_in(workspace)
    assert scan(workspace)==1 and scan(workspace)==0
    seen=center.listing(PROFILE)['notifications']
    assert len(seen)==1 and seen[0]['kind']=='tasks'
    assert seen[0]['target_url']==f'/app?view=tasks&task_source=native&task_id={missed}&task_tenant={A}'
    assert 'Synthetic sales work' not in str(seen)
    assert center.listing({'tenant_id':B,'telegram_id':22})['notifications']==[]
    set_task_state(A,missed,'completed',actor_id=11,sales_outcome='contacted')
    assert center.listing(PROFILE)['notifications']==[]
    assert scan(workspace)==0


def test_current_owner_policy_and_deadline_must_still_match(workspace,monkeypatch):
    monkeypatch.setattr(center,'_connect',lambda:workspace)
    ident=create(workspace,sales=True)
    deadline(workspace,ident,-5)
    opt_in(workspace)
    assert scan(workspace)==1
    opt_in(workspace,enabled=False)
    assert center.listing(PROFILE)['notifications']==[]
    opt_in(workspace)
    deadline(workspace,ident,60)
    assert center.listing(PROFILE)['notifications']==[]
    assert scan(workspace)==0
    deadline(workspace,ident,-3)
    assert scan(workspace)==1
    assert len(center.listing(PROFILE)['notifications'])==1
    workspace.execute("UPDATE saas_tenant_members SET role='admin' WHERE tenant_id=%s AND telegram_id=11",(A,))
    workspace.commit()
    assert center.listing(PROFILE)['notifications']==[]


@pytest.mark.parametrize('value',[{'overdue_tasks':1},{'overdue_tasks':False,'activated_at':'yesterday'},[]])
def test_opt_in_requires_a_boolean_and_cannot_backdate_it(value):
    with pytest.raises(ValueError):
        validate_workflow_patch(None,None,{'sales_contact_monitor':value})
