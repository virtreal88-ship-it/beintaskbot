"""Pure contract for grouped follow-up steps; this module cannot send or mutate."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tenant_ai_agent_schedule import next_open
from tenant_ai_follow_up_policy import _UNITS, _step, _text
from tenant_linear_policy import TenantLinearError

_SEND = ('fixed_message', 'generated_message')
_STAGE_OR_CLOSE = ('deal.move', 'dialog.close')


def _invalid(key):
    return TenantLinearError(key, 400)


def normalize_step(raw):
    if not isinstance(raw, dict) or set(raw) != {'delay','unit','condition','actions'}:
        raise _invalid('invalid_follow_up_group')
    unit, delay, actions = raw['unit'], raw['delay'], raw['actions']
    if (not isinstance(unit, str) or unit not in _UNITS or type(delay) is not int
            or not 60 <= delay * _UNITS[unit] <= 30 * 86400):
        raise _invalid('invalid_follow_up_delay')
    if raw['condition'] not in ('unanswered', 'unanswered_and_deal_unchanged'):
        raise _invalid('invalid_follow_up_condition')
    if not isinstance(actions, list) or not 1 <= len(actions) <= 8:
        raise _invalid('invalid_follow_up_actions')
    output = []
    for action in actions:
        if not isinstance(action, dict) or 'delay' in action or 'unit' in action:
            raise _invalid('invalid_follow_up_action')
        if action == {'kind':'dialog.close'}:
            output.append(dict(action))
        else:
            normalized = _step({**action,'delay':delay,'unit':unit})
            output.append({k:v for k,v in normalized.items() if k not in ('delay','unit')})
    order = [a['kind'] for a in output]
    sends = [i for i, kind in enumerate(order) if kind in _SEND]
    if (len(sends) > 1 or order.count('dialog.close') > 1
            or ('dialog.close' in order and order[-1]!='dialog.close')
            or (sends and any(k in _STAGE_OR_CLOSE for k in order[:sends[0]]))):
        raise _invalid('invalid_follow_up_action_order')
    return {'delay':delay,'unit':unit,'condition':raw['condition'],'actions':output}


def weekly_schedule(zone, days):
    """Keep disabled days disabled; omitted days never imply a full week."""
    if not isinstance(zone,str) or not isinstance(days,list) or len(days)!=7:
        raise _invalid('invalid_follow_up_schedule')
    try:
        ZoneInfo(zone)
    except (ValueError, ZoneInfoNotFoundError):
        raise _invalid('invalid_follow_up_schedule')
    def minute(s):
        if not isinstance(s,str) or len(s)!=5 or s[2]!=':' or not (s[:2]+s[3:]).isascii() or not (s[:2]+s[3:]).isdigit():
            raise _invalid('invalid_follow_up_schedule')
        hour,m=map(int,s.split(':'))
        if hour>23 or m>59:
            raise _invalid('invalid_follow_up_schedule')
        return hour*60+m
    windows=[]
    for day, config in enumerate(days):
        if not isinstance(config,dict) or set(config)!={'enabled','start','end'} or type(config['enabled']) is not bool:
            raise _invalid('invalid_follow_up_schedule')
        start,end=map(minute,(config['start'],config['end']))
        if config['enabled']:
            if start==end:
                raise _invalid('ambiguous_follow_up_work_hours')
            windows.append({'days':[day],'start':config['start'],'end':config['end']})
    return {'timezone':zone,'windows':windows}


@dataclass(frozen=True)
class Verdict:
    state: str
    reason: str = ''
    due_at: datetime | None = None


def check(step, facts, *, now, previous_confirmed_at, schedule=None, send_until=None, source_verified=False):
    if (not isinstance(now,datetime) or not isinstance(previous_confirmed_at,datetime)
            or now.utcoffset() is None or previous_confirmed_at.utcoffset() is None or previous_confirmed_at>now):
        return Verdict('stop','invalid_anchor')
    for applies, reason in (
        (not facts.ai_available or not facts.route_authorized,'permission_or_ai_unavailable'),
        (facts.customer_opted_out,'customer_opted_out'), (facts.customer_replied,'customer_replied'),
        (facts.staff_replied,'staff_replied'), (facts.dialog_changed,'dialog_changed'),
        (not facts.relevant,'scenario_no_longer_relevant'),
        (step['condition']=='unanswered_and_deal_unchanged' and facts.deal_changed,'deal_changed'),
    ):
        if applies:
            return Verdict('stop',reason)
    due=max(now,previous_confirmed_at+timedelta(seconds=step['delay']*_UNITS[step['unit']]))
    if schedule is not None:
        if 'windows' in schedule and not schedule['windows']:
            return Verdict('stop','no_working_hours')
        due=next_open(schedule,now=due) or due
    if any(a['kind'] in _SEND for a in step['actions']):
        if source_verified is not True or (send_until is not None and (
                not isinstance(send_until,datetime) or send_until.utcoffset() is None)):
            return Verdict('skip','source_send_unverified',due)
        if send_until is not None and due+timedelta(seconds=15)>=send_until:
            return Verdict('skip','source_window_closed',due)
    return Verdict('wait' if now<due else 'ready','',due)

def normalize_builder(raw):
    if not isinstance(raw,dict) or set(raw)!={'schema_version','enabled','name','steps','work_hours','message_limit'}:
        raise _invalid('invalid_follow_up_builder')
    if (type(raw['schema_version']) is not int or raw['schema_version']!=2
            or type(raw['enabled']) is not bool or type(raw['message_limit']) is not int
            or not 1<=raw['message_limit']<=10 or not isinstance(raw['steps'],list)
            or not 1<=len(raw['steps'])<=10):
        raise _invalid('invalid_follow_up_builder')
    hours=raw['work_hours']
    if hours is not None:
        if not isinstance(hours,dict) or set(hours)!={'timezone','days'}:
            raise _invalid('invalid_follow_up_schedule')
        weekly_schedule(hours['timezone'],hours['days'])
    steps=[normalize_step(step) for step in raw['steps']]
    if any(any(a['kind']=='dialog.close' for a in step['actions']) for step in steps[:-1]):
        raise _invalid('follow_up_close_requires_last_step')
    return {**raw,'name':_text(raw['name'],120),'steps':steps}


def simulate_group(config, index, sent, facts, *, now, anchor, source, has_deal, last_customer_at=None, schedule_default=None):
    step=config['steps'][index]
    work=config['work_hours']
    schedule=schedule_default if work is None else weekly_schedule(work['timezone'],work['days'])
    # Simulation uses the selected template source, not customer or provider data.
    limits={'instagram':24,'tiktok':48}
    stop=(last_customer_at or anchor)+timedelta(hours=limits[source]) if source in limits else None
    decision=check(step,facts,now=now,previous_confirmed_at=anchor,schedule=schedule,
                   send_until=stop,source_verified=True)
    actions=[]
    did_send=False
    if decision.state in ('ready','skip'):
        has_message=any(a['kind'] in _SEND for a in step['actions'])
        for action in step['actions']:
            kind=action['kind']
            reason=''
            if decision.state=='skip':
                reason=decision.reason
            elif kind in _SEND:
                if sent>=config['message_limit']:
                    reason='message_limit'
                else:
                    did_send=True
            elif kind in _STAGE_OR_CLOSE and has_message and not did_send:
                reason='waiting_for_send_receipt'
            elif kind=='deal.move' and not has_deal:
                reason='no_unique_linked_deal'
            actions.append({'kind':kind,'state':'skipped' if reason else 'simulated',
                            **({'reason':reason} if reason else {})})
    return decision,actions,did_send
