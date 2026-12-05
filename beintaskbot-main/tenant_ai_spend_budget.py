"""Shared, server-owned monetary reservations for paid AI provider calls."""
import json
import math
import os
import uuid
from datetime import datetime,timezone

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


COMPANY_LIMIT_POLICY = 'company_ai_spend_limit'


def _limit_lock(cur, tenant_id):
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", ('tenant-ai-spend:' + str(tenant_id),))


def _company_limit(cur, tenant_id, ceiling):
    if not ceiling:
        return 0, ''
    cur.execute("""SELECT value FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s::uuid AND policy_key=%s""", (tenant_id, COMPANY_LIMIT_POLICY))
    row = cur.fetchone()
    data = row.get('value') if row else {}
    if not isinstance(data, dict):
        raise TenantLinearError('ai_spend_limit_unavailable', 503)
    cap = data.get('cap_microusd', ceiling)
    if type(cap) is not int or cap <= 0:
        raise TenantLinearError('ai_spend_limit_unavailable', 503)
    return min(cap, ceiling), data.get('revision') or ''


def month_bounds(cur):
    """Calendar UTC month, via the transaction clock shared with created_at."""
    cur.execute("""SELECT start_at AT TIME ZONE 'UTC' AS period_start,
        (start_at+interval '1 month') AT TIME ZONE 'UTC' AS period_end
        FROM (SELECT date_trunc('month', now() AT TIME ZONE 'UTC') AS start_at) p""")
    row=cur.fetchone()
    def utc(value):
        if isinstance(value,str):
            value=datetime.fromisoformat(value.replace('Z','+00:00'))
        return value.astimezone(timezone.utc)
    return utc(row['period_start']),utc(row['period_end'])


def monthly_limit_enabled(tenant_id):
    # Keep legacy admission intact until the exact workspace has been cut over.
    return _json_env('AI_TENANT_MONTHLY_SPEND').get(str(tenant_id)) is True


def _used(cur, tenant_id):
    # Previous-period final charges stay in history. Unresolved work remains
    # a hold across the boundary; a rollover must not release it implicitly.
    query = """SELECT COALESCE(sum(CASE WHEN state IN ('reserved','unknown') THEN reserved_microusd
                      ELSE COALESCE(actual_microusd,reserved_microusd) END),0) AS used
               FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid"""
    params = (tenant_id,)
    if monthly_limit_enabled(tenant_id):
        start,end = month_bounds(cur)
        query += """ AND ((created_at >= %s AND created_at < %s)
                        OR (created_at < %s AND state IN ('reserved','unknown')))"""
        params += (start,end,start)
    cur.execute(query,params)
    return int((cur.fetchone() or {}).get('used') or 0)


_USAGE_FUNCTIONS={
    'active_primary':'automatic_replies','active_primary_retry':'automatic_replies',
    'instagram_automatic':'automatic_replies','operator_copilot':'copilot','saved_only_copilot':'copilot',
    'chat_ai_text':'chat_ai','chat_ai_asr':'transcription',
    'dialog_audio_asr':'transcription','owner_asr_comparison':'transcription',
    'knowledge_asr':'knowledge','knowledge_vision':'knowledge','knowledge_text':'knowledge',
    'episode_media':'attachment_analysis','connect_photo':'attachment_analysis',
    'news_classify':'news_ai','realtime_response':'voice_ai',
}


def _usage_function(kind):
    if kind.startswith('connect_video_'):
        return 'attachment_analysis'
    if kind.startswith('simulation_replay_'):
        return 'simulation'
    return _USAGE_FUNCTIONS.get(kind,'other')


def monthly_breakdown(cur,tenant_id):
    """Two views of the same settled CRM charges, without holds or provider invoice claims."""
    start,end=month_bounds(cur)
    cur.execute("""SELECT model,report_kind AS kind,sum(actual_microusd) AS charged FROM (
        SELECT model,actual_microusd,CASE WHEN kind='operator_copilot' AND call_key LIKE 'legacy-chat:%%'
          THEN 'chat_ai_text' ELSE kind END AS report_kind
        FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND state='settled'
          AND actual_microusd IS NOT NULL AND created_at >= %s AND created_at < %s
        ) scoped GROUP BY model,report_kind""",(tenant_id,start,end))
    by_model,by_function={},{}
    for row in cur.fetchall():
        model,charged=row['model'],int(row['charged'])
        by_model[model]=by_model.get(model,0)+charged
        models=by_function.setdefault(_usage_function(row['kind']),{})
        models[model]=models.get(model,0)+charged

    def project(totals):
        return [{'model':model,'actual_microusd':amount}
                for model,amount in sorted(totals.items(),key=lambda item:(-item[1],item[0]))]

    functions=[{'function':feature,'actual_microusd':sum(models.values()),'models':project(models)}
               for feature,models in by_function.items()]
    return {'period_start':start.isoformat(),'period_end':end.isoformat(),
            'basis':'settled_crm_charge','models':project(by_model),
            'functions':sorted(functions,key=lambda row:(-row['actual_microusd'],row['function']))}


def company_limit_status(cur, tenant_id):
    ceiling = limit_microusd(tenant_id)
    if not ceiling:
        return None
    cap, revision = _company_limit(cur, tenant_id, ceiling)
    return {'cap_microusd':cap, 'remaining_microusd':max(0, cap-_used(cur, tenant_id)),
            'ceiling_microusd':ceiling, 'revision':revision}


def set_company_limit(cur, tenant_id, actor, amount, revision):
    ceiling = limit_microusd(tenant_id)
    if not ceiling or type(amount) is not int or not 0 < amount <= ceiling:
        raise TenantLinearError('ai_spend_limit_outside_company_ceiling', 400)
    _limit_lock(cur, tenant_id)
    previous, current_revision = _company_limit(cur, tenant_id, ceiling)
    if revision != current_revision:
        raise TenantLinearError('ai_spend_limit_changed', 409)
    if amount != previous:
        cur.execute("""INSERT INTO saas_tenant_workflow_policies (tenant_id,policy_key,value,updated_by)
            VALUES(%s::uuid,%s,%s::jsonb,%s) ON CONFLICT(tenant_id,policy_key) DO UPDATE
            SET value=EXCLUDED.value,updated_by=EXCLUDED.updated_by,updated_at=now()""",
            (tenant_id, COMPANY_LIMIT_POLICY, json.dumps({'cap_microusd':amount, 'revision':str(uuid.uuid4())}), actor))
    return company_limit_status(cur, tenant_id)


def price(model):
    raw = _json_env('AI_MODEL_PRICES_MICROUSD_PER_MILLION').get(str(model))
    if not isinstance(raw, dict):
        return None
    try:
        incoming, outgoing = int(raw['input']), int(raw['output'])
        return (incoming, outgoing) if incoming >= 0 and outgoing >= 0 else None
    except (KeyError, TypeError, ValueError):
        return None


# Exact model IDs, Standard rate ceilings in millionths of USD per million
# tokens. Conservatively cover higher long-context and cache-write rates.
# Provider requests using these defaults must explicitly use Standard.
# https://developers.openai.com/api/docs/pricing
_STANDARD_RESPONSE_MAX = {
    'gpt-4.1': (7_000_000, 28_000_000),
    'gpt-4.1-2025-04-14': (7_000_000, 28_000_000),
    'gpt-5.4': (5_000_000, 22_500_000),
    'gpt-5.4-mini': (1_500_000, 9_000_000),
    'gpt-5.4-nano': (400_000, 2_500_000),
    'gpt-5.4-pro': (60_000_000, 270_000_000),
    'gpt-5.5': (10_000_000, 45_000_000),
    'gpt-5.5-pro': (60_000_000, 270_000_000),
    'gpt-5.6-luna': (400_000, 2_400_000),
    'gpt-5.6-sol': (10_000_000, 45_000_000),
    'gpt-5.6-terra': (4_000_000, 18_000_000),
    'gpt-6-astra': (50_000_000, 75_000_000),
    'gpt-6-luna': (500_000, 750_000),
    'gpt-6-sol': (10_000_000, 15_000_000),
    'gpt-6.1-sol': (10_000_000, 15_000_000),
    'gpt-6.1-terra': (5_000_000, 7_500_000),
    'gpt-6.2-astra': (40_000_000, 60_000_000),
    'gpt-6.2-sol': (10_000_000, 15_000_000),
}


def standard_response_fallback(model):
    try:
        configured = json.loads(os.getenv('AI_MODEL_PRICES_MICROUSD_PER_MILLION') or '{}')
    except ValueError:
        return None
    if not isinstance(configured, dict) or model in configured:
        return None  # Explicit rates or invalid/disabled entries still win.
    return _STANDARD_RESPONSE_MAX.get(model)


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
        cur.execute('CREATE INDEX IF NOT EXISTS saas_ai_spend_reservations_month_idx ON saas_ai_spend_reservations(tenant_id,created_at)')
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
    _limit_lock(cur, tenant_id)
    cap, _ = _company_limit(cur, tenant_id, cap)
    cur.execute('SELECT id,state,campaign_id,grant_id FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key=%s FOR UPDATE',
                (tenant_id, str(call_key)[:200]))
    old = cur.fetchone()
    if old:
        if campaign_id and (str(old.get('campaign_id') or '')!=str(campaign_id) or str(old.get('grant_id') or '')!=str(campaign_id)):
            raise TenantLinearError('ai_spend_reservation_scope_mismatch',409)
        if old['state'] in {'reserved', 'unknown', 'settled'}:
            return str(old['id'])
        raise TenantLinearError('ai_spend_reservation_released', 409)
    if cap and _used(cur, tenant_id) + amount > cap:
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
    _limit_lock(cur, tenant_id)
    cap, _ = _company_limit(cur, tenant_id, cap)
    cur.execute('SELECT id,state,campaign_id,grant_id FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key=%s FOR UPDATE',
                (tenant_id, str(call_key)[:200]))
    old = cur.fetchone()
    if old:
        if campaign_id and (str(old.get('campaign_id') or '')!=str(campaign_id) or str(old.get('grant_id') or '')!=str(campaign_id)):
            raise TenantLinearError('ai_spend_reservation_scope_mismatch',409)
        if old['state'] in {'reserved', 'unknown', 'settled'}:
            return str(old['id'])
        raise TenantLinearError('ai_spend_reservation_released', 409)
    if cap and _used(cur, tenant_id) + amount > cap:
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


def account_response(tenant_id, call_key, kind, generator, credential, model, mode, lines, draft, **options):
    """One paid Responses call under the same company ledger; no send effects."""
    if not limit_microusd(tenant_id):
        return generator(credential, model, mode, lines, draft, **options)
    if not isinstance(call_key, str) or not call_key or len(call_key)>200:
        raise TenantLinearError('ai_spend_request_key_required',409)
    from tenant_chat_ai_provider import request_payload

    fallback = standard_response_fallback(model)
    context = {key:options[key] for key in ('instructions','extra_context','max_output_tokens') if key in options}
    if fallback:
        options['service_tier'] = 'default'
    wire = request_payload(model, mode, lines, draft, **context)
    # Wire bytes bound text tokens, and images need their own bound instead
    # of charging base64 bytes as text. The tenant can never bypass admission.
    input_upper = len(json.dumps(wire).encode()) + 8192 + 32768 * len(options.get('images') or [])
    tariff = {'_bounded_prices':fallback} if fallback else {}
    settlement = {'reserved_prices':fallback} if fallback else {}
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            _limit_lock(cur, tenant_id)
            cur.execute("SELECT 1 FROM saas_ai_spend_reservations WHERE tenant_id=%s::uuid AND call_key=%s",
                        (tenant_id, str(call_key)[:200]))
            if cur.fetchone():
                raise TenantLinearError('ai_spend_request_already_used',409)
            reserve(cur, tenant_id, call_key, kind, model, input_upper, wire['max_output_tokens'], **tariff)
        conn.commit()
    wants_usage = options.get('with_usage') is True
    options['with_usage'] = True
    options['strict_usage'] = True
    guard = options.get('before_dispatch')
    denied_before_io = False
    if guard:
        def check(wire):
            nonlocal denied_before_io
            try:
                guard(wire)
            except Exception:
                denied_before_io = True
                raise
        options['before_dispatch'] = check
    try:
        result, usage = generator(credential, model, mode, lines, draft, **options)
    except Exception:
        if denied_before_io:
            release(tenant_id, call_key)
        else:
            settle(tenant_id, call_key, None, unknown=True, **settlement)
        raise
    settle(tenant_id, call_key, usage, unknown=usage is None, **settlement)
    return (result, usage) if wants_usage else result
