from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from tenant_ai_follow_up_policy import FollowUpFacts, FollowUpProgress, decide, scenario
from tenant_linear_policy import TenantLinearError

NOW = datetime(2026, 12, 7, 4, tzinfo=timezone.utc)
FACTS = FollowUpFacts(ai_available=True, route_authorized=True, relevant=True)
START = FollowUpProgress(uuid4(), 0, NOW)
MESSAGE = {'kind':'generated_message','delay':1,'unit':'hours','content':'Offer to clarify the original question.'}
TASK = {'kind':'task.create','delay':1,'unit':'days','content':'Check on the unanswered request.'}


def config(**settings):
    return scenario({'name':'Unanswered question','condition':'Client has not replied.',
                     'steps':[MESSAGE,TASK],**settings})


def test_scenario_is_off_by_default():
    assert decide(config(),START,FACTS,{},now=NOW).reason == 'scenario_disabled'


@pytest.mark.parametrize('change,reason',[
    ({'ai_available':False},'permission_or_ai_unavailable'),
    ({'route_authorized':False},'permission_or_ai_unavailable'),
    ({'customer_replied':True},'customer_replied'),
    ({'staff_replied':True},'staff_replied'),
    ({'customer_opted_out':True},'customer_opted_out'),
    ({'relevant':False},'scenario_no_longer_relevant'),
    ({'dialog_changed':True},'dialog_changed'),
    ({'deal_changed':True},'deal_changed'),
])
def test_new_information_stops_a_pending_sequence(change,reason):
    assert decide(config(enabled=True),START,replace(FACTS,**change),{},now=NOW).reason == reason


def test_schedule_and_stable_operation_key():
    work = {'timezone':'Asia/Baku','days':[0],'start':'10:00','end':'20:00'}
    cfg = config(enabled=True)
    first = decide(cfg,START,FACTS,work,now=NOW)
    assert first.state == 'wait' and first.due_at == NOW + timedelta(hours=2)
    ready = decide(cfg,START,FACTS,work,now=first.due_at)
    assert ready.state == 'ready'
    assert ready.operation_key == decide(cfg,START,FACTS,work,now=first.due_at).operation_key
    assert not decide(cfg,replace(START,status='unknown'),FACTS,work,now=first.due_at).operation_key


def test_task_step_can_follow_exhausted_message_limit_and_uses_new_operation_key():
    cfg = config(enabled=True)
    now = NOW + timedelta(days=1)
    assert decide(cfg,replace(START,messages_sent=1),FACTS,{},now=now).reason == 'message_limit'
    task = decide(cfg,replace(START,step_index=1,messages_sent=1),FACTS,{},now=now)
    assert task.state == 'ready' and task.operation_key.endswith(':1')
    assert decide(cfg,replace(START,step_index=2),FACTS,{},now=now).state == 'complete'


@pytest.mark.parametrize('step',[{**MESSAGE,'delay':0},{**MESSAGE,'delay':31,'unit':'days'},
                                  {**MESSAGE,'kind':'webhook'},{**MESSAGE,'delay':True}])
def test_arbitrary_actions_or_invalid_intervals_are_rejected(step):
    with pytest.raises(TenantLinearError):
        config(steps=[step])
