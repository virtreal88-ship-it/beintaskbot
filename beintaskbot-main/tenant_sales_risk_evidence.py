"""Evidence builders for the existing notification pipeline.

A missing or partial observation is not a lost-client finding. Consumers
must read committed tenant-owned records and recheck recipient visibility.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import urlencode
from uuid import UUID


def _aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _uuid(value):
    return str(UUID(str(value)))


def _key(*fields):
    return sha256('|'.join(fields).encode()).hexdigest()


def overdue_task(tenant, row, *, started_at, checked_at):
    """One finding for the task and recorded deadline (not each polling tick)."""
    if (not row.get('sales_handoff') or row.get('status') != 'open'
            or row.get('archived_at') is not None or row.get('completed_at') is not None):
        return None
    due = row.get('due_at')
    if not all(map(_aware, (started_at, due, checked_at))) or not started_at <= due < checked_at:
        return None
    try:
        tenant = _uuid(tenant)
        if _uuid(row.get('tenant_id')) != tenant:
            return None
        task = _uuid(row.get('id'))
    except (ValueError, TypeError, AttributeError):
        return None
    deadline = due.astimezone(timezone.utc).isoformat(timespec='microseconds')
    return {'kind': 'sales_task_overdue', 'key': _key(tenant, task, deadline), 'task_id': task,
            'due_at': deadline, 'target_url': '/app?' + urlencode({
                'view': 'tasks', 'task_source': 'native', 'task_id': task, 'task_tenant': tenant})}


def unmet_contact(tenant, evidence, *, started_at, checked_at, grace):
    """Proof for explicit requests with a missing task or an unprocessed repeat.

    The observation supplies explicit current route proof and the watermark of
    checked tasks/CRM actions. A partial page or a qualification guess is not
    evidence of absence. This builder does not inspect message bodies.
    """
    kind = evidence.get('kind')
    if kind not in ('callback_without_task', 'repeat_inbound_unhandled'):
        return None
    if evidence.get('proof_complete') is not True or evidence.get('not_handled') is not True:
        return None
    observed, watermark = evidence.get('message_at'), evidence.get('checked_through')
    if (not all(map(_aware, (started_at, observed, watermark, checked_at)))
            or not isinstance(grace, timedelta) or not timedelta() < grace <= timedelta(days=30)):
        return None
    if not started_at <= observed <= watermark <= checked_at or watermark - observed < grace:
        return None
    try:
        tenant = _uuid(tenant)
        if _uuid(evidence.get('tenant_id')) != tenant:
            return None
    except (ValueError, TypeError, AttributeError):
        return None
    proof = evidence.get('scope_key')
    message = evidence.get('message_id')
    if (not isinstance(proof, str) or len(proof) != 64 or set(proof) - set('0123456789abcdef')
            or not isinstance(message, str) or not 1 <= len(message) <= 1024
            or any(ord(c) < 32 or ord(c) == 127 for c in message)):
        return None
    return {'kind': kind, 'key': _key(tenant, kind, proof, message), 'scope_key': proof,
            'message_id': message, 'message_at': observed.astimezone(timezone.utc).isoformat()}
