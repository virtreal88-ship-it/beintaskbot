from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from tenant_ai_follow_up_policy import FollowUpFacts
from tenant_ai_repeat_contact_policy import DELAY, decide_repeat

CLIENT = datetime(2026, 12, 11, 6, tzinfo=timezone.utc)
REPLY = CLIENT + timedelta(minutes=5)
FACTS = FollowUpFacts(ai_available=True, route_authorized=True, relevant=True)


def decision(**changes):
    return decide_repeat(**{**dict(
        confirmed_reply_at=REPLY, last_customer_at=CLIENT, now=REPLY + DELAY,
        facts=FACTS, schedule={}, adapter_verified=True,
        send_until=CLIENT + timedelta(hours=48),
    ), **changes})


def test_tiktok_can_send_once_after_exact_delay():
    assert decision(now=REPLY + DELAY - timedelta(seconds=1)).state == 'wait'
    assert decision().state == 'ready'
    assert decision(already_attempted=True).reason == 'repeat_already_attempted'


def test_standard_instagram_window_ends_before_repeat_is_due():
    assert decision(now=REPLY, send_until=CLIENT + DELAY).reason == 'source_window_closed'


def test_no_early_send_or_overrun_if_working_window_is_closed():
    schedule = {'timezone':'UTC','start':'10:00','end':'14:00','days':[0]}
    assert decision(schedule=schedule).reason == 'source_window_closed'


@pytest.mark.parametrize('flag,reason', [
    ('customer_replied','customer_replied'),
    ('staff_replied','staff_replied'),
    ('dialog_changed','dialog_changed'),
    ('customer_opted_out','customer_opted_out'),
    ('deal_changed','scenario_no_longer_relevant'),
])
def test_late_activity_cancels(flag, reason):
    assert decision(facts=replace(FACTS, **{flag: True})).reason == reason


def test_disabled_or_unknown_source_does_not_send():
    assert decision(facts=replace(FACTS,route_authorized=False)).state == 'stop'
    assert decision(adapter_verified=False,send_until=None).reason == 'source_send_unverified'
    assert decision(send_until=CLIENT.replace(tzinfo=None)).reason == 'source_send_unverified'


@pytest.mark.parametrize('change', [
    {'message_limit':2}, {'respect_schedule':False}, {'stop_on_dialog_change':False},
    {'steps':[{'kind':'fixed_message','delay':23,'unit':'hours','content':'Salam.'}]},
    {'steps':[{'kind':'generated_message','delay':24,'unit':'hours','content':'Salam.'}]},
])
def test_explicit_automatic_rule_is_narrow(change):
    from tenant_ai_follow_up_policy import scenario
    from tenant_linear_policy import TenantLinearError
    raw = dict(name='One reminder', condition='Customer did not reply',
               steps=[{'kind':'fixed_message','delay':24,'unit':'hours','content':'Salam.'}])
    assert 'automatic_on_silence' not in scenario(raw)
    assert scenario({**raw,'automatic_on_silence':True})['automatic_on_silence']
    with pytest.raises(TenantLinearError,match='invalid_automatic_follow_up'):
        scenario({**raw,'automatic_on_silence':True,**change})
