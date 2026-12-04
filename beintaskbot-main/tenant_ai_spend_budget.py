"""Shared, server-owned monetary reservations for paid AI provider calls."""
import json
import math
import os
import uuid

from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect

MICRO = 1_000_000


def _json_env(name):
    try:
        value = json.loads(str(os.environ.get(name) or '{}'))
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def limit_microusd(tenant_id):
    """A missing tenant cap preserves current non-pilot behavior."""
    try:
        return max(0, int(_json_env('AI_TENANT_SPEND_LIMITS_MICROUSD').get(str(tenant_id))))
    except (TypeError, ValueError):
        return 0


def price(model):
    raw = _json_env('AI_MODEL_PRICES_MICROUSD_PER_MILLION').get(str(model))
    if not isinstance(raw, dict):
        return None
    try:
        incoming, outgoing = int(raw['input']), int(raw['output'])
        return (incoming, outgoing) if incoming >= 0 and outgoing >= 0 else None
    except (KeyError, TypeError, ValueError):
        return None


def instagram_manual_standard_price(model):
    """Bound the exact missing Sol tariff only for a Standard Instagram draft."""
    if model != 'gpt-6.2-sol':
        return None
    try:
        configured = json.loads(os.getenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION') or '{}')
    except ValueError:
        return None
    if not isinstance(configured, dict) or model in configured:
        return None  # Explicit rates or invalid/disabled entries still win.
    # Published Standard long-context ceiling, including a possible 12h
    # cache write. All input is conservatively counted at that ceiling.
    # https://developers.openai.com/api/docs/models/gpt-6.2-sol
    return (10_000_000, 15_000_000)


def media_price(model, operation):
    """Return an allowlisted, fixed worst-case price for one media call.

    Media APIs do not consistently return token usage.  They therefore cannot
    share the text-token tariff.  Operations require an explicit tariff for the exact model/operation,
    except the published, duration-bounded Whisper ASR tariff below. Other
    unknown models/operations remain closed.
    """
    if operation not in {'asr', 'vision_low'}:
        return None
    # A known, published duration tariff may supply a conservative default;
    # explicit values (including an intentional invalid/disabled entry) win.
    # Do not silently repair malformed financial configuration.
    try:
        registry = json.loads(str(os.environ.get('AI_MEDIA_OPERATION_PRICES_MICROUSD') or '{}'))
    except ValueError:
        return None
    if not isinstance(registry, dict):
        return None
    raw = registry.get(str(model), {})
    if not isinstance(raw, dict):
        return None
    if str(model) == 'whisper-1' and operation == 'asr' and operation not in raw:
        from tenant_ai_asr_model import minimum_reserve_microusd
        return minimum_reserve_microusd('whisper-1')
    try:
        value = int(raw.get(operation))
        return value if value > 0 else None
    except (TypeError, ValueError):
        return None


# Keep this preflight aligned with the additive DDL below (including nested schemas).
_SCHEMA_COLUMNS = {
    'saas_ai_spend_reservations': (
        'actual_microusd call_key campaign_id completed_at created_at grant_id id kind '
        'media_operation media_unit_microusd media_units model reserved_microusd state '
        'tenant_id '
    ).split(),
}
_SCHEMA_INDEXES = ['saas_ai_spend_reservations_grant_idx', 'saas_ai_spend_reservations_tenant_idx']


def ensure_schema(conn):
    with conn.cursor() as cur:
        from tenant_schema_preflight import ready, lock_schema
        if ready(cur, _SCHEMA_COLUMNS, _SCHEMA_INDEXES):
            return
        lock_schema(cur)
        if ready(cur, _SCHEMA_COLUMNS, _SCHEMA_INDEXES):
            return
        cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_spend_reservations(
          tenant_id UUID NOT NULL, id UUID NOT NULL, call_key TEXT NOT NULL, model TEXT NOT NULL,
          kind TEXT NOT NULL, reserved_microusd BIGINT NOT NULL CHECK(reserved_microusd >= 0),
          media_operation TEXT, media_unit_microusd BIGINT, media_units INTEGER,
          campaign_id UUID, grant_id UUID,
          actual_microusd BIGINT, state TEXT NOT NULL CHECK(state IN ('reserved','settled','unknown','released')),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(), completed_at TIMESTAMPTZ,
          PRIMARY KEY(tenant_id,id), UNIQUE(tenant_id,call_key))''')
        # These fields pin a media tariff at admission.  Settlement must never
        # consult a later mutable runtime price configuration.
        cur.execute('ALTER TABLE saas_ai_spend_reservations ADD COLUMN IF NOT EXISTS media_operation TEXT')
        cur.execute('ALTER TABLE saas_ai_spend_reservations ADD COLUMN IF NOT EXISTS media_unit_microusd BIGINT')
        cur.execute('ALTER TABLE saas_ai_spend_reservations ADD COLUMN IF NOT EXISTS media_units INTEGER')
        cur.execute('ALTER TABLE saas_ai_spend_reservations ADD COLUMN IF NOT EXISTS campaign_id UUID')
        cur.execute('ALTER TABLE saas_ai_spend_reservations ADD COLUMN IF NOT EXISTS grant_id UUID')
        cur.execute('CREATE INDEX IF NOT EXISTS saas_ai_spend_reservations_tenant_idx ON saas_ai_spend_reservations(tenant_id,state)')
        cur.execute('CREATE INDEX IF NOT EXISTS saas_ai_spend_reservations_grant_idx ON saas_ai_spend_reservations(tenant_id,grant_id,state)')


def _cost(prices, input_tokens, output_tokens):
    return (int(math.ceil(max(0, int(input_tokens)) * prices[0] / MICRO)) +
            int(math.ceil(max(0, int(output_tokens)) * prices[1] / MICRO)))


def _total_cost_upper(prices, total_tokens):
    """Use the higher token tariff when a caller has only a total bound."""
    return int(math.ceil(max(0, int(total_tokens)) * max(prices) / MICRO))


def _grant_admit(cur, tenant_id, campaign_id, amount):
    if not campaign_id:
        return
    cur.execute('''SELECT g.id,g.status,g.cap_microusd,c.progress FROM saas_ai_media_grants g
      JOIN saas_knowledge_campaigns c ON c.tenant_id=g.tenant_id AND c.id=g.campaign_id
      WHERE g.tenant_id=%s::uuid AND g.campaign_id=%s::uuid AND g.id=%s::uuid
        AND g.status='active' AND c.status='running' AND c.approved_at IS NOT NULL
      FOR UPDATE OF g''',(tenant_id,campaign_id,campaign_id))
    grant=cur.fetchone()
    if not grant:
        raise TenantLinearError('ai_media_grant_inactive',409)
    cur.execute('''SELECT COALESCE(sum(CASE WHEN state IN ('reserved','unknown') THEN reserved_microusd
      ELSE COALESCE(actual_microusd,reserved_microusd) END),0) AS used FROM saas_ai_spend_reservations
      WHERE tenant_id=%s::uuid AND grant_id=%s::uuid''',(tenant_id,grant['id']))
    used=int((cur.fetchone() or {}).get('used') or 0)
    if (grant.get('progress') or {}).get('case_extensions'):
        # Conservative lifetime bound for explicitly extended case batches:
        # include prior unlinked settled amounts and unsettled holds as well as
        # the original grant. The tenant spend lock serializes new reservations.
        cur.execute('''SELECT COALESCE(sum(CASE WHEN state IN ('reserved','unknown') THEN reserved_microusd
          ELSE COALESCE(actual_microusd,reserved_microusd) END),0) AS used
          FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND grant_id IS NULL
          AND state IN ('reserved','unknown','settled')''',(tenant_id,))
        used+=int((cur.fetchone() or {}).get('used') or 0)
    if used+int(amount)>int(grant['cap_microusd']):
        raise TenantLinearError('ai_media_grant_budget_exhausted',429)


def reserve(cur, tenant_id, call_key, kind, model, input_upper=0, output_upper=0, *, total_upper=0, campaign_id=None, track_uncapped=False, _bounded_prices=None):
    """Atomically reserve a conservative upper bound before a provider call.

    The per-tenant advisory lock serializes all four call paths. An existing
    call key is idempotent; an unknown or settled call can never be charged
    again. Unknown model price is fail-closed whenever a tenant cap exists.
    """
    cap = limit_microusd(tenant_id)
    if not cap and not campaign_id and not track_uncapped:
        return None
    prices = _bounded_prices if _bounded_prices is not None else price(model)
    if not prices:
        raise TenantLinearError('ai_spend_price_unknown', 409)
    amount = _total_cost_upper(prices, total_upper) if total_upper else _cost(prices, input_upper, output_upper)
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ('tenant-ai-spend:' + str(tenant_id),))
    cur.execute('SELECT id,state,campaign_id,grant_id FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key=%s FOR UPDATE',
                (tenant_id, str(call_key)[:200]))
    old = cur.fetchone()
    if old:
        if campaign_id and (str(old.get('campaign_id') or '')!=str(campaign_id) or str(old.get('grant_id') or '')!=str(campaign_id)):
            raise TenantLinearError('ai_spend_reservation_scope_mismatch',409)
        if old['state'] in {'reserved', 'unknown', 'settled'}:
            return str(old['id'])
        raise TenantLinearError('ai_spend_reservation_released', 409)
    cur.execute('''SELECT COALESCE(sum(CASE WHEN state IN ('reserved','unknown') THEN reserved_microusd
                    ELSE COALESCE(actual_microusd,reserved_microusd) END),0) AS used
                   FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid''', (tenant_id,))
    if cap and int((cur.fetchone() or {}).get('used') or 0) + amount > cap:
        raise TenantLinearError('ai_spend_budget_exhausted', 429)
    _grant_admit(cur,tenant_id,campaign_id,amount)
    reservation_id = str(uuid.uuid4())
    cur.execute('''INSERT INTO saas_ai_spend_reservations
                  (tenant_id,id,call_key,model,kind,reserved_microusd,campaign_id,grant_id,state)
                  VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s::uuid,%s::uuid,'reserved')''',
                (tenant_id, reservation_id, str(call_key)[:200], str(model)[:100], str(kind)[:40], amount,campaign_id,campaign_id))
    return reservation_id


def reserve_media(cur, tenant_id, call_key, kind, model, operation, units, *, campaign_id=None, track_uncapped=False, _shared_dialog_asr=False):
    """Reserve a fixed, configured upper bound before a media provider call.

    An internally bounded owner workflow may track its explicit grant even
    without a global tenant cap. Ordinary uncapped callers remain unchanged.
    """
    cap = limit_microusd(tenant_id)
    if not cap and not campaign_id and not track_uncapped:
        return None
    if type(units) is not int or units < 1:
        raise TenantLinearError('ai_spend_media_units_invalid', 409)
    if _shared_dialog_asr:
        from tenant_ai_asr_model import STRONG_MODEL, scoped_strong_quote
        if model != STRONG_MODEL or operation != 'asr':
            raise TenantLinearError('shared_asr_scope_unavailable', 409)
        unit = scoped_strong_quote(tenant_id)['reserve_microusd']
    else:
        unit = media_price(model, operation)
    if unit is None:
        raise TenantLinearError('ai_spend_media_price_unknown', 409)
    amount = unit * units
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ('tenant-ai-spend:' + str(tenant_id),))
    cur.execute('SELECT id,state,campaign_id,grant_id FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key=%s FOR UPDATE',
                (tenant_id, str(call_key)[:200]))
    old = cur.fetchone()
    if old:
        if campaign_id and (str(old.get('campaign_id') or '')!=str(campaign_id) or str(old.get('grant_id') or '')!=str(campaign_id)):
            raise TenantLinearError('ai_spend_reservation_scope_mismatch',409)
        if old['state'] in {'reserved', 'unknown', 'settled'}:
            return str(old['id'])
        raise TenantLinearError('ai_spend_reservation_released', 409)
    cur.execute('''SELECT COALESCE(sum(CASE WHEN state IN ('reserved','unknown') THEN reserved_microusd
                    ELSE COALESCE(actual_microusd,reserved_microusd) END),0) AS used
                   FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid''', (tenant_id,))
    if cap and int((cur.fetchone() or {}).get('used') or 0) + amount > cap:
        raise TenantLinearError('ai_spend_budget_exhausted', 429)
    _grant_admit(cur,tenant_id,campaign_id,amount)
    reservation_id = str(uuid.uuid4())
    cur.execute('''INSERT INTO saas_ai_spend_reservations
                  (tenant_id,id,call_key,model,kind,reserved_microusd,media_operation,media_unit_microusd,media_units,campaign_id,grant_id,state)
                  VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s::uuid,%s::uuid,'reserved')''',
                (tenant_id, reservation_id, str(call_key)[:200], str(model)[:100], str(kind)[:40], amount,
                 operation, unit, units,campaign_id,campaign_id))
    return reservation_id


def settle_media(tenant_id, call_key, *, operation, attempted_units=0, reserved_units=0, unknown=False):
    """Settle only known completed media calls; ambiguity retains the reserve."""
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ('tenant-ai-spend:' + str(tenant_id),))
            cur.execute('''SELECT reserved_microusd,state,media_operation,media_unit_microusd,media_units
                           FROM saas_ai_spend_reservations
                           WHERE tenant_id=%s::uuid AND call_key=%s FOR UPDATE''',
                        (tenant_id, str(call_key)[:200]))
            row = cur.fetchone()
            if not row or row['state'] != 'reserved':
                conn.commit(); return
            # A pre-existing reservation without immutable media metadata is
            # deliberately quarantined as unknown rather than re-priced from
            # the current environment.
            try:
                unit=int(row.get('media_unit_microusd'))
                planned_units=int(row.get('media_units'))
            except (TypeError, ValueError):
                unit=planned_units=0
            valid_plan=(row.get('media_operation')==operation and unit>0 and planned_units>0
                        and (not reserved_units or int(reserved_units)==planned_units))
            actual = (None if unknown or not valid_plan
                      else unit * max(0, int(attempted_units or 0)))
            if actual is None or actual > int(row['reserved_microusd']):
                cur.execute("UPDATE saas_ai_spend_reservations SET state='unknown',completed_at=now() WHERE tenant_id=%s::uuid AND call_key=%s",
                            (tenant_id, str(call_key)[:200]))
            elif not attempted_units:
                cur.execute("UPDATE saas_ai_spend_reservations SET state='released',actual_microusd=0,completed_at=now() WHERE tenant_id=%s::uuid AND call_key=%s",
                            (tenant_id, str(call_key)[:200]))
            else:
                cur.execute("UPDATE saas_ai_spend_reservations SET state='settled',actual_microusd=%s,completed_at=now() WHERE tenant_id=%s::uuid AND call_key=%s",
                            (actual, tenant_id, str(call_key)[:200]))
        conn.commit()


def settle(tenant_id, call_key, usage, unknown=False, *, reserved_prices=None, campaign_id=None, track_uncapped=False):
    """Settle confirmed tokens; ambiguity retains the entire reservation."""
    if not limit_microusd(tenant_id) and not campaign_id and not track_uncapped:
        return
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ('tenant-ai-spend:' + str(tenant_id),))
            cur.execute('SELECT model,reserved_microusd,state,campaign_id FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key=%s FOR UPDATE',
                        (tenant_id, str(call_key)[:200]))
            row = cur.fetchone()
            if (not row or row['state'] != 'reserved'
                or campaign_id and str(row.get('campaign_id') or '')!=str(campaign_id)):
                conn.commit()
                return
            prices = reserved_prices if reserved_prices is not None else price(row['model'])
            values = usage if isinstance(usage, dict) else {}
            if unknown or not prices:
                actual = None
            else:
                incoming = values.get('input_tokens')
                outgoing = values.get('output_tokens')
                total = values.get('total_tokens')
                if incoming is None or outgoing is None:
                    actual = _total_cost_upper(prices, total or 0)
                else:
                    actual = max(_cost(prices, incoming, outgoing), _total_cost_upper(prices, total or 0))
                # A provider report outside the preflight upper bound is not a
                # safe settlement. Retain the full reserve and block future work.
                if actual > int(row['reserved_microusd']):
                    actual = None
            if actual is None:
                cur.execute("UPDATE saas_ai_spend_reservations SET state='unknown',completed_at=now() WHERE tenant_id=%s::uuid AND call_key=%s",
                            (tenant_id, str(call_key)[:200]))
            else:
                cur.execute("UPDATE saas_ai_spend_reservations SET state='settled',actual_microusd=%s,completed_at=now() WHERE tenant_id=%s::uuid AND call_key=%s",
                            (actual, tenant_id, str(call_key)[:200]))
        conn.commit()


def release(tenant_id, call_key, *, campaign_id=None, track_uncapped=False):
    """Release only a confirmed pre-provider cancellation."""
    if not limit_microusd(tenant_id) and not campaign_id and not track_uncapped:
        return
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ('tenant-ai-spend:' + str(tenant_id),))
            cur.execute("UPDATE saas_ai_spend_reservations SET state='released',actual_microusd=0,completed_at=now() WHERE tenant_id=%s::uuid AND call_key=%s AND state='reserved' AND (%s OR campaign_id=%s::uuid)",
                        (tenant_id, str(call_key)[:200],bool(limit_microusd(tenant_id)) or track_uncapped,campaign_id))
        conn.commit()
