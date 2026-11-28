"""Bounded owner notices for persistent provider authentication refusals.

Only real 2xx/401 outcomes enter this queue. It stores no credential, request,
response, record ID, or customer data; queue overload drops observations safely.
"""
import asyncio
import hashlib
import threading
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from queue import Empty, Full, Queue
from uuid import uuid4
from zoneinfo import ZoneInfo
import json

from tenant_notice_transport import attempt

CAPACITY = 128
FAILURE_WINDOW = 900
MIN_FAILURE_GAP = 55
_EVENTS = Queue(maxsize=CAPACITY)
_SUBMIT_LOCK = threading.Lock()
_LINEAR_KEY_TENANTS = OrderedDict()
_LINEAR_KEY_LIMIT = 512
_LAST_FAILURE = {}
_LAST_SUCCESS = {}
_PROVIDERS = {'kommo': 'Kommo', 'linear': 'Linear'}


def register_linear_key(key, tenant_id):
    """Remember only a bounded hash-to-tenant association, never the API key."""
    if not isinstance(key, str) or not isinstance(tenant_id, str):
        return False
    normalized = key.strip()
    tenant = str(tenant_id)
    if not 10 <= len(normalized) <= 512 or not tenant:
        return False
    fingerprint = hashlib.sha256(normalized.encode()).hexdigest()
    with _SUBMIT_LOCK:
        previous = _LINEAR_KEY_TENANTS.get(fingerprint)
        _LINEAR_KEY_TENANTS[fingerprint] = tenant if previous in (None, tenant) else ''
        _LINEAR_KEY_TENANTS.move_to_end(fingerprint)
        while len(_LINEAR_KEY_TENANTS) > _LINEAR_KEY_LIMIT:
            _LINEAR_KEY_TENANTS.popitem(last=False)
    return True


def observe_linear_key(key, *, failed):
    if not isinstance(key, str):
        return False
    fingerprint = hashlib.sha256(key.strip().encode()).hexdigest()
    with _SUBMIT_LOCK:
        tenant = _LINEAR_KEY_TENANTS.get(fingerprint)
    # An empty association means the same key was observed for multiple tenants;
    # fail closed rather than risk cross-tenant notices.
    if not tenant:
        return False
    return submit(tenant, 'linear', failed=failed)


def _configured_tenant():
    from tenant_beinsystems_operator_access import configured_workspace_id
    return str(configured_workspace_id() or '')


def submit(tenant_id, provider, *, failed, observed_at=None):
    """Non-blocking observation hook. Returns False on scope/queue exclusions."""
    tenant = str(tenant_id or '')
    if tenant != _configured_tenant() or provider not in _PROVIDERS or type(failed) is not bool:
        return False
    at = observed_at or datetime.now(timezone.utc)
    if not isinstance(at, datetime) or at.tzinfo is None:
        return False
    at = at.astimezone(timezone.utc)
    key = (tenant, provider)
    with _SUBMIT_LOCK:
        if failed:
            previous = _LAST_FAILURE.get(key)
            if previous and (at - previous).total_seconds() < MIN_FAILURE_GAP:
                return False
            _LAST_FAILURE[key] = at
        else:
            previous_success = _LAST_SUCCESS.get(key)
            previous_failure = _LAST_FAILURE.get(key)
            if previous_success and (at - previous_success).total_seconds() < MIN_FAILURE_GAP:
                if not previous_failure or previous_failure <= previous_success:
                    return False
            _LAST_SUCCESS[key] = at
    try:
        _EVENTS.put_nowait((tenant, provider, failed, at))
        return True
    except Full:
        return False


def transition(state, failed, at, *, owner, incident_factory=uuid4):
    """Require two actual refusals 55s–15m apart; only a 2xx can recover."""
    current = dict(state or {})
    previous_at = current.get('last_event_at')
    if previous_at:
        previous_at = datetime.fromisoformat(previous_at)
        if at <= previous_at:
            return current, None
    last_outcome = current.get('last_outcome')
    last_failure = current.get('last_failure_at')
    if failed:
        if last_outcome != 'failure' or not last_failure:
            current.update(failure_count=1, first_failure_at=at.isoformat(),
                           last_failure_at=at.isoformat())
        else:
            last = datetime.fromisoformat(last_failure)
            gap = (at - last).total_seconds()
            first = datetime.fromisoformat(current['first_failure_at'])
            if gap > FAILURE_WINDOW or (at - first).total_seconds() > FAILURE_WINDOW:
                current.update(failure_count=1, first_failure_at=at.isoformat(),
                               last_failure_at=at.isoformat())
            elif gap >= MIN_FAILURE_GAP:
                current.update(failure_count=int(current.get('failure_count', 1)) + 1,
                               last_failure_at=at.isoformat())
        current['last_outcome'] = 'failure'
        if int(current.get('failure_count', 0)) >= 2 and not current.get('incident_id'):
            incident = str(incident_factory())
            current.update(incident_id=incident, recipient_id=int(owner),
                           down_acknowledged=False)
            result = {'kind': 'down', 'incident_id': incident, 'recipient_id': int(owner)}
        else:
            result = None
    else:
        result = None
        incident = current.get('incident_id')
        if incident:
            result = {'kind': 'up', 'incident_id': incident,
                      'recipient_id': int(current.get('recipient_id') or owner)}
        current.update(failure_count=0, first_failure_at=None, last_failure_at=None,
                       incident_id=None, recipient_id=None, down_acknowledged=False,
                       last_outcome='success')
    current['last_event_at'] = at.isoformat()
    return current, result


def _db():
    from tenant_platform_core import _connect
    return _connect(connect_timeout=3, options='-c lock_timeout=300 -c statement_timeout=1200')


def _take_events(limit=CAPACITY):
    items = []
    for _ in range(max(1, min(int(limit), CAPACITY))):
        try:
            items.append(_EVENTS.get_nowait())
        except Empty:
            break
    return sorted(items, key=lambda item: (item[0], item[1], item[3]))


def _connected(cur, tenant, provider):
    cur.execute("""SELECT 1 FROM saas_tenants t JOIN saas_tenant_integrations i
      ON i.tenant_id=t.id WHERE t.id=%s::uuid AND t.status='active'
      AND i.provider=%s AND i.status='connected'""", (tenant, provider))
    return bool(cur.fetchone())


def _record_event(tenant, provider, failed, at):
    if tenant != _configured_tenant() or provider not in _PROVIDERS:
        return False
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None or not _connected(cur, tenant, provider):
            return False
        cur.execute("""INSERT INTO saas_owner_integration_auth_state(tenant_id,provider)
          VALUES(%s::uuid,%s) ON CONFLICT DO NOTHING""", (tenant, provider))
        cur.execute("""SELECT state FROM saas_owner_integration_auth_state
          WHERE tenant_id=%s::uuid AND provider=%s FOR UPDATE""", (tenant, provider))
        row = cur.fetchone()
        if row is None:
            return False
        previous = row['state']
        updated, notice = transition(previous, failed, at, owner=owner)
        if updated != previous:
            cur.execute("""UPDATE saas_owner_integration_auth_state SET state=%s::jsonb,updated_at=now()
              WHERE tenant_id=%s::uuid AND provider=%s""",
              (json.dumps(updated), tenant, provider))
        if notice:
            if notice['kind'] == 'up':
                cur.execute("""SELECT status FROM saas_owner_integration_auth_notices
                  WHERE tenant_id=%s::uuid AND provider=%s AND incident_id=%s::uuid AND kind='down'""",
                  (tenant, provider, notice['incident_id']))
                down = cur.fetchone()
                if not down or down['status'] in ('unknown','skipped'):
                    cur.execute("""UPDATE saas_owner_integration_auth_notices SET status='skipped',updated_at=now()
                      WHERE tenant_id=%s::uuid AND provider=%s AND incident_id=%s::uuid
                        AND kind='down' AND status='pending'""",
                      (tenant, provider, notice['incident_id']))
                    return True
            cur.execute("""INSERT INTO saas_owner_integration_auth_notices
              (tenant_id,provider,incident_id,kind,recipient_id)
              VALUES(%s::uuid,%s,%s::uuid,%s,%s) ON CONFLICT DO NOTHING""",
              (tenant, provider, notice['incident_id'], notice['kind'], notice['recipient_id']))
    return True


def flush():
    processed = 0
    for tenant, provider, failed, at in _take_events():
        # Provider observations never alter the original API result.
        try:
            _record_event(tenant, provider, failed, at)
            processed += 1
        except Exception:
            continue
    return processed


def _claim():
    tenant = _configured_tenant()
    if not tenant:
        return None
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None:
            return None
        cur.execute("""UPDATE saas_owner_integration_auth_notices SET status='unknown',updated_at=now()
          WHERE tenant_id=%s::uuid AND status='sending' AND updated_at<now()-interval '5 minutes'""",
          (tenant,))
        cur.execute("""UPDATE saas_owner_integration_auth_notices n SET status='skipped',updated_at=now()
          WHERE n.tenant_id=%s::uuid AND n.status='pending' AND NOT EXISTS (
            SELECT 1 FROM saas_tenant_integrations i JOIN saas_tenants t ON t.id=i.tenant_id
            WHERE i.tenant_id=n.tenant_id AND i.provider=n.provider AND i.status='connected' AND t.status='active')""",
          (tenant,))
        cur.execute("""UPDATE saas_owner_integration_auth_notices u SET status='skipped',updated_at=now()
          WHERE u.tenant_id=%s::uuid AND u.kind='up' AND u.status='pending' AND EXISTS (
            SELECT 1 FROM saas_owner_integration_auth_notices d
            WHERE d.tenant_id=u.tenant_id AND d.provider=u.provider
              AND d.incident_id=u.incident_id AND d.kind='down' AND d.status IN ('unknown','skipped'))""",
          (tenant,))
        cur.execute("""SELECT n.* FROM saas_owner_integration_auth_notices n
          JOIN saas_tenants t ON t.id=n.tenant_id
          WHERE n.tenant_id=%s::uuid AND t.status='active' AND n.status='pending'
            AND n.recipient_id=%s AND (n.kind='down' OR EXISTS (
              SELECT 1 FROM saas_owner_integration_auth_notices d
              WHERE d.tenant_id=n.tenant_id AND d.provider=n.provider
                AND d.incident_id=n.incident_id AND d.kind='down' AND d.status='delivered'))
          ORDER BY n.updated_at LIMIT 1 FOR UPDATE OF n SKIP LOCKED""", (tenant, owner))
        item = cur.fetchone()
        if not item:
            return None
        if not _connected(cur, tenant, item['provider']) or _owner(cur, tenant) != item['recipient_id']:
            cur.execute("""UPDATE saas_owner_integration_auth_notices SET status='skipped',updated_at=now()
              WHERE tenant_id=%s::uuid AND provider=%s AND incident_id=%s::uuid AND kind=%s AND status='pending'""",
              (tenant, item['provider'], item['incident_id'], item['kind']))
            conn.commit()
            return None
        cur.execute("""UPDATE saas_owner_integration_auth_notices SET status='sending',updated_at=now()
          WHERE tenant_id=%s::uuid AND provider=%s AND incident_id=%s::uuid AND kind=%s AND status='pending'""",
          (tenant, item['provider'], item['incident_id'], item['kind']))
        item = dict(item)
        item['send'] = True
    return item


def _still_allowed(item):
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        return (str(item['tenant_id']) == _configured_tenant()
            and _owner(cur, str(item['tenant_id'])) == item['recipient_id']
            and _connected(cur, str(item['tenant_id']), item['provider']))


def _message(item):
    from datetime import datetime
    at = datetime.now(ZoneInfo('Asia/Baku')).strftime('%Y-%m-%d %H:%M')
    label = _PROVIDERS[item['provider']]
    detail = 'устойчивая ошибка авторизации' if item['kind'] == 'down' else 'авторизация восстановлена'
    return (f'CRM: {detail} {label}. Область: интеграция {label}. Время Баку: {at}. '
            'https://crm.pro.az/app')


def _finish(item, status, message_id=None):
    with _db() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_owner_integration_auth_notices SET status=%s,message_id=%s,updated_at=now()
          WHERE tenant_id=%s::uuid AND provider=%s AND incident_id=%s::uuid AND kind=%s AND status='sending'""",
          (status, message_id, item['tenant_id'], item['provider'], item['incident_id'], item['kind']))


async def deliver(bot, logger):
    if bot is None:
        return
    await asyncio.to_thread(flush)
    for _ in range(8):
        try:
            item = await asyncio.to_thread(_claim)
            if item is None:
                break
            if not item.get('send') or not await asyncio.to_thread(_still_allowed, item):
                await asyncio.to_thread(_finish, item, 'skipped')
                continue
            result = await attempt(item, 'telegram', bot, text=_message, parts=lambda text: [text])
            await asyncio.to_thread(_finish, item,
                'delivered' if result.status == 'delivered' and result.message_id else 'unknown',
                result.message_id if result.status == 'delivered' else None)
            if result.status != 'delivered':
                logger.warning('Owner integration auth notice outcome unknown; no replay')
        except Exception:
            logger.warning('Owner integration auth notice unavailable')
            break
