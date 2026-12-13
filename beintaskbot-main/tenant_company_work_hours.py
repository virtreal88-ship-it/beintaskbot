"""Tenant-wide work hours. Call admission uses these, not an AI schedule."""
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tenant_ai_agent_schedule import is_open, next_open
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access
from tenant_platform import _connect, _json

CLOCK = re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]')


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_company_work_hours (
        tenant_id UUID PRIMARY KEY REFERENCES saas_tenants(id) ON DELETE CASCADE,
        schedule JSONB)""")
    cur.execute('ALTER TABLE saas_company_work_hours ADD COLUMN IF NOT EXISTS revision BIGINT NOT NULL DEFAULT 1')


def validate(value):
    # Missing (or explicitly disabled) schedules preserve 24/7 behavior.
    if value is None:
        return None
    try:
        if not isinstance(value, dict) or set(value) != {'timezone', 'days'}:
            raise ValueError()
        zone, days = value['timezone'], value['days']
        if not isinstance(zone, str) or not 1 <= len(zone) <= 80:
            raise ValueError()
        ZoneInfo(zone)
        if not isinstance(days, list) or len(days) != 7 or all(d is None for d in days):
            raise ValueError()
        for day in days:
            if day is None:
                continue
            if not isinstance(day, dict) or set(day) != {'start', 'end'}:
                raise ValueError()
            if not all(isinstance(day[k], str) and CLOCK.fullmatch(day[k]) for k in ('start', 'end')):
                raise ValueError()
            if day['start'] == day['end']:
                raise ValueError()
    except (ValueError, ZoneInfoNotFoundError) as e:
        raise TenantLinearError('Укажите часовой пояс и рабочие интервалы компании.', 400) from e
    return {'timezone': zone, 'days': days}


def read(cur, tenant):
    cur.execute('SELECT schedule FROM saas_company_work_hours WHERE tenant_id=%s::uuid', (tenant,))
    row = cur.fetchone()
    return row['schedule'] if row else None


def gateway_policy(cur, tenant):
    cur.execute('SELECT schedule,revision FROM saas_company_work_hours WHERE tenant_id=%s::uuid', (tenant,))
    row = cur.fetchone()
    try:
        return {'revision': int(row['revision']) if row else 0,
                'schedule': validate(row['schedule']) if row else None}
    except TenantLinearError:
        return {'revision': int(row['revision']), 'invalid': True}


def publish_gateway_policy(profile):
    # Explicit owner setting save, not a schedule poll. The supervisor updates
    # the exact source file without touching its connected messaging session.
    from tenant_call_sources import remote
    tenant = str(profile['tenant_id'])
    with _connect() as conn,conn.cursor() as cur:
        policy = gateway_policy(cur, tenant)
        cur.execute('''SELECT gateway_id FROM saas_browser_call_sources
            WHERE tenant_id=%s::uuid AND enabled=TRUE''', (tenant,))
        sources = [str(row['gateway_id']) for row in cur.fetchall()]
    pending = False
    for source in sources:
        try:
            result = remote('/v1/sources/'+source+'/call-hours', {'tenant_id':tenant, **policy})
            pending |= result.get('applied') is not True
        except TenantLinearError:
            pending = True
    return not pending


def profile_schedule(profile):
    # Company scope comes only from the authenticated platform profile.
    with _connect() as conn,conn.cursor() as cur:
        return validate(read(cur, profile['tenant_id']))


def open_now(cur, tenant, *, now=None):
    value = read(cur, tenant)
    if value is None:
        return True
    try:
        return is_open(_runtime_schedule(value), now=now)
    except TenantLinearError:
        # A corrupt persisted schedule must never allow new calls, but does
        # not prevent ending an already active call or delivering recordings.
        return False


def _runtime_schedule(value):
    schedule = validate(value)
    return {'timezone': schedule['timezone'], 'windows': [
        dict(hours, days=[day]) for day, hours in enumerate(schedule['days']) if hours is not None
    ]}


def next_open_at(cur, tenant, *, now=None):
    value = read(cur, tenant)
    if value is not None:
        try:
            return next_open(_runtime_schedule(value), now=now)
        except TenantLinearError:
            pass
    return None


def company_settings(profile, *, writing=False, value=None):
    from tenant_browser_calls import _lock_preferences
    with _connect() as conn, conn.cursor() as cur:
        tenant, _, policy = access(cur, profile, 'dialogs', action='view')
        if policy.profile.get('role') != 'owner':
            raise TenantLinearError('График работы доступен только владельцу компании.', 403)
        if writing:
            schedule = validate(value)
            _lock_preferences(cur, tenant, write=True)
            cur.execute("""INSERT INTO saas_company_work_hours (tenant_id,schedule)
              VALUES(%s::uuid,%s::jsonb) ON CONFLICT(tenant_id) DO UPDATE SET
                schedule=EXCLUDED.schedule,revision=saas_company_work_hours.revision+1""",
                        (tenant, _json(schedule) if schedule is not None else None))
        return read(cur, tenant)
