"""Weekly settings preserve shift start days, server admission and legacy agents."""
from datetime import datetime, timezone

import pytest

from tenant_ai_agent_schedule import is_open, next_open, overlaps
from tenant_ai_agents_policy import agent, configure_schedule, public_schedule
from tenant_linear_policy import TenantLinearError


WORK = {'timezone':'Asia/Baku','windows':[
    {'days':[0,1,2,3,4],'start':'20:00','end':'08:00'},
    {'days':[5,6],'start':'17:00','end':'08:00'},
]}


def at(stamp):
    return datetime.fromisoformat('2026-12-'+stamp+':00+04:00')


@pytest.mark.parametrize('stamp,allowed',[
    ('04T19:59',False),('04T20:00',True),('05T00:00',True),('05T07:59',True),
    ('05T08:00',False),('05T16:59',False),('05T17:00',True),
    ('06T07:59',True),('06T08:00',False),('06T17:00',True),
    ('07T07:59',True),('07T08:00',False),('07T17:00',False),('07T20:00',True),
])
def test_support_schedule_at_exact_boundaries(stamp,allowed):
    assert is_open(agent({'schedule':WORK})['schedule'],now=at(stamp)) is allowed


@pytest.mark.parametrize('now,due',[
    ('04T19:59','04T20:00'),('05T08:00','05T17:00'),('06T16:59','06T17:00'),
    ('07T08:00','07T20:00'),('06T23:59',None),
])
def test_next_shift_defers_to_right_start_day_and_timezone(now,due):
    result=next_open(WORK,now=at(now))
    assert result==(at(due).astimezone(timezone.utc) if due else None)


def test_schedule_overlap_uses_weekend_and_previous_day():
    def weekend(start,end,days):
        return configure_schedule({'timezone':'Asia/Baku','days':days,'start':start,'end':end})
    assert not overlaps(WORK,weekend('08:00','17:00',[5,6]))
    assert overlaps(WORK,weekend('16:00','17:01',[5]))
    assert overlaps(WORK,weekend('07:59','08:01',[0]))
    assert not overlaps(WORK,weekend('17:00','20:00',[0]))


@pytest.mark.parametrize('bad',[{**WORK,'days':[0]},{**WORK,'windows':[]},
    {**WORK,'timezone':'Invalid/Zone'},
    {**WORK,'windows':[{'days':[0,0],'start':'20:00','end':'08:00'}]},
    {**WORK,'windows':[{'days':[0],'start':'20:00','end':'20:00'}]},
    {**WORK,'windows':[{'days':[0],'start':'24:00','end':'08:00'}]},
    {**WORK,'windows':[{'days':[True],'start':'20:00','end':'08:00'}]},
    {**WORK,'windows':[WORK['windows'][0],{'days':[1,5],'start':'17:00','end':'08:00'}]}])
def test_invalid_schedule_is_rejected_before_writes(bad):
    with pytest.raises(TenantLinearError):
        configure_schedule(bad)


def test_projection_and_legacy_round_trip():
    assert configure_schedule(WORK)==public_schedule(WORK)==WORK
    legacy={'timezone':'Asia/Baku','start':'22:00','end':'06:00','days':[6]}
    assert configure_schedule(legacy)==public_schedule(legacy)==legacy
    assert is_open(legacy,now=at('07T05:59'))
    assert not is_open(legacy,now=at('07T06:00'))
    assert configure_schedule({})=={} and is_open({})
    malformed={**WORK,'windows':[{**WORK['windows'][0],'private':'internal'}]}
    assert 'private' not in public_schedule(malformed)['windows'][0]


def test_next_shift_handles_spring_gap_and_second_fall_hour():
    sunday=[6]
    spring={'timezone':'Europe/Berlin','windows':[{'days':sunday,'start':'02:30','end':'03:05'}]}
    assert next_open(spring,now=datetime.fromisoformat('2026-03-29T00:59:00+00:00'))==datetime.fromisoformat('2026-03-29T01:00:00+00:00')
    fall={'timezone':'Europe/Berlin','windows':[{'days':sunday,'start':'01:30','end':'02:40'}]}
    assert next_open(fall,now=datetime.fromisoformat('2026-10-25T00:50:00+00:00'))==datetime.fromisoformat('2026-10-25T01:00:00+00:00')
