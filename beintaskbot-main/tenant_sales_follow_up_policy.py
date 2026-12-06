"""Deterministic sales Follow-up triggers; no model or outbound effects."""
from datetime import datetime
from hashlib import sha256
import json
from uuid import UUID

from tenant_linear_policy import TenantLinearError

EVENTS = ('no_answer', 'customer_silent', 'proposal_sent', 'callback_requested', 'demo_completed')
_TASK_OUTCOMES = {'no_answer': 'no_answer', 'callback': 'callback_requested'}
_REMOTE = {'tiktok', 'instagram', 'operator_widget'}


def validate_event(value, steps, flags, message_limit):
    if (not isinstance(value, str) or value not in EVENTS or message_limit != 0
            or not flags['stop_on_deal_change'] or not flags['stop_on_dialog_change']
            or len(steps) != 1 or steps[0]['kind'] != 'task.create'):
        raise TenantLinearError('invalid_sales_follow_up', 400)
    return value


def task_trigger(previous_status, status, outcome):
    """Candidate from a committed first completion, not from submitted text."""
    if previous_status == 'open' and status == 'completed':
        return _TASK_OUTCOMES.get(outcome)
    return None


def _identity(value):
    return str(UUID(str(value)))


def _text(value, limit):
    if (not isinstance(value, str) or not 1 <= len(value) <= limit
            or value != value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError('invalid sales evidence')
    return value


def _aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def verified_candidate(*, tenant, route, event, evidence_id, observed_at,
                       current_route, current_message, activation_at, resolved):
    """Bind caller-verified facts to an exact route and current message.

    The worker must read the route and message server-side under the existing
    locks/permissions. A request body, prompt, or customer text is not proof.
    """
    if event not in EVENTS or resolved is not False:
        return None
    if not (_aware(observed_at) and _aware(activation_at) and observed_at >= activation_at):
        return None
    try:
        keys = ('provider', 'channel_id', 'conversation_id', 'source_revision')
        provider, channel, thread, generation = [route.get(key) for key in keys]
        if provider not in {'connect', *_REMOTE} or [current_route.get(key) for key in keys] != [
                provider, channel, thread, generation]:
            return None
        tenant, channel = _identity(tenant), _identity(channel)
        thread = _text(thread, 220)
        if provider in _REMOTE:
            generation = _text(generation, 128)
        else:
            generation = '' if generation is None or generation == '' else _text(generation, 128)
        # Older/out-of-order observations must not schedule against a newer
        # inbound. Missing timestamp or identity is not positive evidence.
        message_id = _text(current_message.get('id'), 1024)
        if current_message.get('direction') not in ('outgoing', 'incoming'):
            return None
        message_at = current_message.get('at')
        if not _aware(message_at) or message_at > observed_at:
            return None
        if event in ('customer_silent', 'proposal_sent') and current_message['direction'] != 'outgoing':
            return None
        evidence_id = _text(evidence_id, 160)
    except (AttributeError, TypeError, ValueError):
        return None
    # Idempotent per evidence, independent of the assignee, user locale or retries.
    value = [tenant, provider, channel, thread, generation, event, evidence_id]
    return {'key': sha256(json.dumps(value, separators=(',', ':')).encode()).hexdigest(),
            'event': event, 'message_id': message_id, 'observed_at': observed_at}


def is_still_current(candidate, message):
    """Do not schedule if an exact fresh history read shows any newer reply."""
    return bool(candidate and message and message.get('id') == candidate['message_id']
                and _aware(message.get('at')) and message['at'] <= candidate['observed_at'])
