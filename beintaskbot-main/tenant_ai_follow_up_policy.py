"""Validation and scheduling decisions for configured follow-up sequences."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from tenant_ai_agent_schedule import next_open
from tenant_ai_crm_adapters import PREDECESSORS
from tenant_linear_policy import TenantLinearError

_UNITS = {'minutes': 60, 'hours': 3600, 'days': 86400}
_MAX_DELAY = 30 * _UNITS['days']
CRM_STEPS = ('task.create','contact.create','company.create','dialog.comment',
             'deal.create','deal.move','deal.assign','case.create','case.assign','task.assign','task.set_status')
PARAMETERS = {
    'deal.create':{'title':240,'pipeline_id':120,'stage_id':120},
    'deal.move':{'stage_id':120},
    'deal.assign':{'responsible_id':None},
    'case.create':{'title':160,'description':1000,'next_steps':1000},
    'case.assign':{'responsible_id':None},
    'task.assign':{'responsible_id':None},
    'task.set_status':{'status':15},
}


def _text(value, length):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= length:
        raise TenantLinearError('invalid_follow_up_text', 400)
    return value.strip()


def _step(value):
    if not isinstance(value,dict) or not {'kind','delay','unit','content'}<=set(value):
        raise TenantLinearError('invalid_follow_up_step', 400)
    kind, delay, unit = value['kind'], value['delay'], value['unit']
    if kind not in ('fixed_message','generated_message',*CRM_STEPS):
        raise TenantLinearError('invalid_follow_up_step_kind', 400)
    if not isinstance(unit, str) or unit not in _UNITS or type(delay) is not int:
        raise TenantLinearError('invalid_follow_up_delay', 400)
    seconds = delay * _UNITS[unit]
    if not 60 <= seconds <= _MAX_DELAY:
        raise TenantLinearError('invalid_follow_up_delay', 400)
    base={'kind':kind,'delay':delay,'unit':unit}
    if kind in PARAMETERS:
        fields=PARAMETERS[kind]
        values=value.get('parameters')
        if kind=='deal.assign' and isinstance(values,dict) and 'target' in values:
            if values['target'] not in ('previous','existing'):
                raise TenantLinearError('invalid_follow_up_step',400)
            fields={**fields,'target':8}
        if (set(value)!={*base,'content','parameters'} or value['content']!=''
                or not isinstance(values,dict) or set(values)!=set(fields)):
            raise TenantLinearError('invalid_follow_up_step',400)
        params={}
        for key,limit in fields.items():
            param=values[key]
            if limit is None:
                if type(param) is not int or not 0<param<2**63:
                    raise TenantLinearError('invalid_follow_up_step',400)
                params[key]=param
            else:
                params[key]=_text(param,limit)
        if kind=='task.set_status' and params['status'] not in ('open','completed'):
            raise TenantLinearError('invalid_follow_up_step',400)
        return {**base,'content':'','parameters':params}
    if set(value)!={*base,'content'}:
        raise TenantLinearError('invalid_follow_up_step',400)
    limits={'fixed_message':4000,'generated_message':1500,'task.create':1500,
            'contact.create':180,'company.create':240,'dialog.comment':2000}
    return {'kind':kind,'delay':delay,'unit':unit,'content':_text(value['content'],limits[kind])}


def scenario(value):
    """Validate saved configuration independently of any action adapter."""
    permitted = {'name','enabled','condition','steps','respect_schedule','message_limit',
                 'stop_on_dialog_change','stop_on_deal_change','automatic_on_silence'}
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
    steps=[_step(step) for step in steps]
    for index,step in enumerate(steps):
        tool=step['kind']
        standalone=tool=='deal.assign' and index==0 and step['parameters'].get('target')=='existing'
        if tool=='deal.assign' and index>0 and step['parameters'].get('target')=='existing':
            raise TenantLinearError('invalid_follow_up_step',400)
        if tool in PREDECESSORS and not standalone and (index==0 or steps[index-1]['kind'] not in PREDECESSORS[tool]):
            error='ai_tool_previous_task_required' if tool.startswith('task.') else 'ai_tool_previous_document_required'
            raise TenantLinearError(error,409)
    automatic = value.get('automatic_on_silence', False)
    if type(automatic) is not bool:
        raise TenantLinearError('invalid_follow_up_flag', 400)
    if automatic and (len(steps) != 1 or steps[0]['kind'] != 'fixed_message' or limit != 1
                      or steps[0]['delay'] * _UNITS[steps[0]['unit']] != 86400
                      or not flags['respect_schedule'] or not flags['stop_on_dialog_change']
                      or len(steps[0]['content'].encode('utf-8')) > 1000):
        raise TenantLinearError('invalid_automatic_follow_up', 400)
    return {'name': _text(value.get('name'), 120), 'condition': _text(value.get('condition'), 700),
            'steps':steps, 'message_limit': limit, **flags,
            **({'automatic_on_silence': True} if automatic else {})}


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
    if step['kind'] not in CRM_STEPS and progress.messages_sent >= config['message_limit']:
        return Decision('skip', 'message_limit')
    earliest = progress.last_confirmed_at + timedelta(seconds=step['delay'] * _UNITS[step['unit']])
    if config['respect_schedule']:
        candidate = max(now, earliest)
        earliest = next_open(schedule, now=candidate) or earliest
    if now < earliest:
        return Decision('wait', 'not_due', earliest)
    return Decision('ready', due_at=earliest,
                    operation_key=f'follow-up:{progress.sequence_id}:{progress.step_index}')
