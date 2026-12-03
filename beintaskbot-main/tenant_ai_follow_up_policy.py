"""Validation and scheduling decisions for configured follow-up sequences."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from tenant_ai_agent_schedule import next_open
from tenant_linear_policy import TenantLinearError

_UNITS = {'minutes': 60, 'hours': 3600, 'days': 86400}
_MAX_DELAY = 30 * _UNITS['days']


def _text(value, length):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= length:
        raise TenantLinearError('invalid_follow_up_text', 400)
    return value.strip()


def _step(value):
    if not isinstance(value, dict) or set(value) != {'kind','delay','unit','content'}:
        raise TenantLinearError('invalid_follow_up_step', 400)
    kind, delay, unit = value['kind'], value['delay'], value['unit']
    if kind not in ('fixed_message', 'generated_message', 'task.create'):
        raise TenantLinearError('invalid_follow_up_step_kind', 400)
    if not isinstance(unit, str) or unit not in _UNITS or type(delay) is not int:
        raise TenantLinearError('invalid_follow_up_delay', 400)
    seconds = delay * _UNITS[unit]
    if not 60 <= seconds <= _MAX_DELAY:
        raise TenantLinearError('invalid_follow_up_delay', 400)
    return {'kind': kind, 'delay': delay, 'unit': unit,
            'content': _text(value['content'], 4000 if kind == 'fixed_message' else 1500)}


def scenario(value):
    """Validate saved configuration independently of any action adapter."""
    permitted = {'name','enabled','condition','steps','respect_schedule','message_limit',
                 'stop_on_dialog_change','stop_on_deal_change'}
    if not isinstance(value, dict) or set(value) - permitted:
        raise TenantLinearError('invalid_follow_up_scenario', 400)
    steps = value.get('steps')
    if not isinstance(steps, list) or not 1 <= len(steps) <= 10:
        raise TenantLinearError('invalid_follow_up_steps', 400)
    flags = {'enabled': False, 'respect_schedule': True, 'stop_on_dialog_change': True,
             'stop_on_deal_change': True}
    for key, default in flags.items():
        flags[key] = value.get(key, default)
        if type(flags[key]) is not bool:
            raise TenantLinearError('invalid_follow_up_flag', 400)
    limit = value.get('message_limit', 1)
    if type(limit) is not int or not 0 <= limit <= 10:
        raise TenantLinearError('invalid_follow_up_limit', 400)
    return {'name': _text(value.get('name'), 120), 'condition': _text(value.get('condition'), 700),
            'steps': [_step(step) for step in steps], 'message_limit': limit, **flags}


@dataclass(frozen=True)
class FollowUpFacts:
    """Current server-confirmed facts for one tenant and conversation route."""

    ai_available: bool
    route_authorized: bool
    relevant: bool
    customer_replied: bool = False
    staff_replied: bool = False
    customer_opted_out: bool = False
    dialog_changed: bool = False
    deal_changed: bool = False


@dataclass(frozen=True)
class FollowUpProgress:
    sequence_id: UUID
    step_index: int
    last_confirmed_at: datetime
    messages_sent: int = 0
    status: str = 'active'


@dataclass(frozen=True)
class Decision:
    state: str
    reason: str = ''
    due_at: datetime | None = None
    operation_key: str = ''


def decide(config, progress, facts, schedule, *, now):
    """Plan a single due step. The caller advances only after a durable receipt."""
    if progress.step_index < 0 or progress.messages_sent < 0:
        return Decision('stop', 'invalid_sequence_progress')
    if progress.status != 'active':
        return Decision('stop', 'sequence_' + progress.status)
    if not config['enabled']:
        return Decision('stop', 'scenario_disabled')
    if not facts.ai_available or not facts.route_authorized:
        return Decision('stop', 'permission_or_ai_unavailable')
    if facts.customer_opted_out:
        return Decision('stop', 'customer_opted_out')
    if facts.customer_replied:
        return Decision('stop', 'customer_replied')
    if facts.staff_replied:
        return Decision('stop', 'staff_replied')
    if not facts.relevant:
        return Decision('stop', 'scenario_no_longer_relevant')
    if config['stop_on_dialog_change'] and facts.dialog_changed:
        return Decision('stop', 'dialog_changed')
    if config['stop_on_deal_change'] and facts.deal_changed:
        return Decision('stop', 'deal_changed')
    if progress.step_index >= len(config['steps']):
        return Decision('complete')
    step = config['steps'][progress.step_index]
    if step['kind'] != 'task.create' and progress.messages_sent >= config['message_limit']:
        return Decision('skip', 'message_limit')
    earliest = progress.last_confirmed_at + timedelta(seconds=step['delay'] * _UNITS[step['unit']])
    if config['respect_schedule']:
        candidate = max(now, earliest)
        earliest = next_open(schedule, now=candidate) or earliest
    if now < earliest:
        return Decision('wait', 'not_due', earliest)
    return Decision('ready', due_at=earliest,
                    operation_key=f'follow-up:{progress.sequence_id}:{progress.step_index}')
