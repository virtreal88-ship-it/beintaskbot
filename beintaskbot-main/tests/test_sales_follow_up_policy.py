from datetime import datetime, timedelta, timezone

import pytest

from tenant_ai_follow_up_policy import scenario
from tenant_linear_policy import TenantLinearError
from tenant_sales_follow_up_policy import EVENTS, is_still_current, task_trigger, verified_candidate

TENANT = 'e3faddec-3bae-4c30-adc3-cef6b35a9767'
CHANNEL = '42b4be4d-8aa2-4e91-b218-2e4edec07cc7'
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
BEFORE = NOW - timedelta(hours=1)
ROUTE = {'provider': 'instagram', 'channel_id': CHANNEL, 'conversation_id': 'thread-1',
         'source_revision': 'generation-a'}
MESSAGE = {'id': 'message-1', 'direction': 'outgoing', 'at': BEFORE}


def config(**extra):
    return dict(name='Callback', condition='Needs a second call',
                steps=[{'kind': 'task.create', 'delay': 1, 'unit': 'hours', 'content': 'Call again'}],
                message_limit=0, **extra)


@pytest.mark.parametrize('event', EVENTS)
def test_sales_configuration_is_bound_and_off_by_default(event):
    saved = scenario(config(sales_event=event))
    assert saved['sales_event'] == event
    assert saved['enabled'] is False and saved['message_limit'] == 0
    assert 'sales_event' not in scenario(config())


@pytest.mark.parametrize('change', [
    {'message_limit': 1}, {'stop_on_dialog_change': False}, {'stop_on_deal_change': False},
    {'sales_event': 'made_up'}, {'sales_event': None},
    {'steps': [{'kind': 'fixed_message', 'delay': 2, 'unit': 'hours', 'content': 'No live sends'}]},
])
def test_sales_configuration_cannot_allow_outbound_or_unbounded_actions(change):
    with pytest.raises(TenantLinearError, match='invalid_sales_follow_up'):
        scenario({**config(sales_event='no_answer'), **change})


def candidate(**changes):
    return verified_candidate(**dict(tenant=TENANT, route=ROUTE, event='proposal_sent',
        evidence_id='native-audit-id', observed_at=NOW, current_route=ROUTE, current_message=MESSAGE,
        activation_at=BEFORE, resolved=False) | changes)


def test_idempotency_is_exact_scope_and_is_not_a_phone_match():
    assert candidate() == candidate(observed_at=NOW)
    assert candidate()['key'] != candidate(evidence_id='different-audit-id')['key']
    other = {**ROUTE, 'conversation_id': 'thread-2'}
    assert candidate(route=other, current_route=other)['key'] != candidate()['key']
    assert candidate(current_route={**ROUTE, 'channel_id': TENANT}) is None
    assert candidate(current_route={**ROUTE, 'source_revision': 'generation-b'}) is None
    assert candidate(current_route={**ROUTE, 'conversation_id': 'thread-2'}) is None
    assert candidate(route={**ROUTE, 'source_revision': ''}, current_route={**ROUTE, 'source_revision': ''}) is None


def test_out_of_order_absent_disabled_or_resolved_do_not_start():
    assert candidate(activation_at=NOW+timedelta(seconds=1)) is None
    assert candidate(current_message=None) is None
    assert candidate(current_message={**MESSAGE, 'direction': 'incoming'}) is None
    assert candidate(current_message={**MESSAGE, 'at': NOW+timedelta(seconds=1)}) is None
    assert candidate(current_message={**MESSAGE, 'at': None}) is None
    assert candidate(resolved=True) is None
    assert is_still_current(candidate(),MESSAGE)
    assert not is_still_current(candidate(),{**MESSAGE,'id':'message-2','direction':'incoming'})


def test_only_first_committed_no_answer_or_callback_becomes_evidence():
    assert task_trigger('open','completed','no_answer') == 'no_answer'
    assert task_trigger('open','completed','callback') == 'callback_requested'
    assert task_trigger('open','completed','demo') is None  # Appointment is not completed demo.
    assert task_trigger('completed','completed','no_answer') is None
    assert task_trigger('completed','open','callback') is None
