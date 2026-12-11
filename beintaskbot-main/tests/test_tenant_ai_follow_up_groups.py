from datetime import datetime, timedelta, timezone

import pytest

from tenant_ai_follow_up_groups import check, normalize_step, weekly_schedule
from tenant_ai_follow_up_policy import FollowUpFacts
from tenant_linear_policy import TenantLinearError

FACTS=FollowUpFacts(True,True,True)
AT=datetime(2026,12,11,7,tzinfo=timezone.utc)
SEND={'kind':'fixed_message','content':'A synthetic message'}
MOVE={'kind':'deal.move','content':'','parameters':{'stage_id':'stage-2'}}
CLOSE={'kind':'dialog.close'}


def step(*actions, delay=2, unit='days'):
    return normalize_step(dict(delay=delay,unit=unit,condition='unanswered',actions=list(actions)))


def test_one_step_can_send_move_and_close_without_implicit_close():
    assert step(SEND,MOVE)['actions']==[SEND,MOVE]
    assert step(SEND,MOVE,CLOSE)['actions']==[SEND,MOVE,CLOSE]
    assert step(CLOSE)['actions']==[CLOSE]


@pytest.mark.parametrize('actions', [(MOVE,SEND),(CLOSE,SEND),(SEND,SEND)])
def test_dependency_order_is_not_ambiguous(actions):
    with pytest.raises(TenantLinearError,match='invalid_follow_up_action_order'):
        step(*actions)


def test_two_day_example_expires_when_its_source_no_longer_allows_send():
    assert check(step(SEND,MOVE),FACTS,now=AT,previous_confirmed_at=AT,
                 source_verified=True,send_until=AT+timedelta(hours=48)).reason=='source_window_closed'
    assert check(step(MOVE),FACTS,now=AT,previous_confirmed_at=AT).state=='wait'


def test_weekly_schedule_only_runs_on_enabled_days_and_at_configured_hours():
    days=[dict(enabled=i==0,start='09:00',end='19:00') for i in range(7)]
    schedule=weekly_schedule('Asia/Baku',days)
    result=check(step(MOVE),FACTS,now=AT,previous_confirmed_at=AT,schedule=schedule)
    assert (result.due_at.weekday(),result.due_at.hour)==(0,5)
    empty=weekly_schedule('Asia/Baku',[{**day,'enabled':False} for day in days])
    assert check(step(MOVE),FACTS,now=AT,previous_confirmed_at=AT,schedule=empty).reason=='no_working_hours'
