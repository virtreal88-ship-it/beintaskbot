from datetime import datetime, timedelta, timezone

from tenant_sales_risk_evidence import overdue_task, unmet_contact
from test_sales_follow_up_policy import TENANT, CHANNEL, NOW, BEFORE


def test_overdue_evidence_is_exact_and_idempotent():
    row = dict(tenant_id=TENANT, id=CHANNEL, status='open', sales_handoff={'phone':'PRIVATE'},
               due_at=NOW-timedelta(minutes=15))
    notice = overdue_task(TENANT, row, started_at=BEFORE, checked_at=NOW)
    assert notice['kind']=='sales_task_overdue'
    assert 'task_source=native' in notice['target_url'] and f'task_tenant={TENANT}' in notice['target_url']
    assert 'PRIVATE' not in str(notice)
    assert overdue_task(TENANT, row, started_at=BEFORE, checked_at=NOW+timedelta(minutes=1))==notice
    assert overdue_task(CHANNEL, row, started_at=BEFORE, checked_at=NOW) is None
    assert overdue_task(TENANT, {**row,'status':'completed'}, started_at=BEFORE, checked_at=NOW) is None
    assert overdue_task(TENANT, row, started_at=NOW, checked_at=NOW) is None


def test_missing_or_incomplete_negative_observation_never_creates_warning():
    evidence = dict(kind='callback_without_task', tenant_id=TENANT, proof_complete=True,
                    not_handled=True, message_at=BEFORE, checked_through=NOW,
                    scope_key='a'*64, message_id='provider-msg')
    options = dict(started_at=BEFORE, checked_at=NOW, grace=timedelta(minutes=30))
    result = unmet_contact(TENANT,evidence,**options)
    assert result['message_id']=='provider-msg'
    assert result['key']!=unmet_contact(TENANT,{**evidence,'scope_key':'b'*64},**options)['key']
    assert unmet_contact(TENANT,{**evidence,'not_handled':False},**options) is None
    assert unmet_contact(TENANT,{**evidence,'proof_complete':False},**options) is None
    assert unmet_contact(TENANT,{**evidence,'checked_through':BEFORE},**options) is None
    assert unmet_contact(CHANNEL,evidence,**options) is None
