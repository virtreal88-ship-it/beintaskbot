"""Bounded tenant-owner digest of CRM synchronization errors; no customer payload."""
import asyncio
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from tenant_platform import _connect
from tenant_notice_transport import attempt

_ZONE = ZoneInfo("Asia/Baku")
_DUE = time(18, 0)
# Fixed statements, no raw error code, customer ID, or provider payload is selected.
_COUNTS = (
    ("saas_crm_sync_outbox", "Ошибки синхронизации контактов и сделок",
     "state IN ('failed','conflict','unknown')"),
    ("saas_crm_scalar_outbox", "Не подтверждены изменения контактов и сделок",
     "state IN ('conflict','unknown','needs_verification')"),
    ("saas_crm_relation_outbox", "Ошибки синхронизации связей CRM",
     "state IN ('conflict','unknown')"),
)


def window(now):
    local = now.astimezone(_ZONE)
    end = datetime.combine(local.date(), _DUE, tzinfo=_ZONE)
    if local < end:
        return None
    return (local.date().isoformat(), (end-timedelta(days=1)).astimezone(timezone.utc),
            end.astimezone(timezone.utc))


def _db():
    return _connect(connect_timeout=3, options="-c lock_timeout=500 -c statement_timeout=2500")


def _recovered_media_count(cur, tenant, start, end, category):
    """Count only exact transient media failures later processed via retry_of."""
    predicates = {
        'media': """prior.value->>'failure_code' IN ('provider_timeout','provider_connection_error')
          AND prior.value->>'failure_stage' IN ('audio_transcription','visual_analysis')""",
        'rate_limit': """((prior.value->>'code'='source_rate_limited'
            AND prior.value->>'failure_stage'='media_download')
          OR (prior.value->>'failure_code'='provider_http_429_rate_limit'
            AND prior.value->>'failure_stage' IN ('audio_transcription','visual_analysis')))""",
    }
    if category not in predicates:
        return None
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", ("saas_knowledge_extractions",))
    if not (cur.fetchone() or {}).get('ready'):
        return None
    cur.execute(f"""WITH children AS (
        SELECT tenant_id,id,status,route,source_refs,media_results,created_at,completed_at
        FROM saas_knowledge_extractions
        WHERE tenant_id=%s::uuid AND status='completed'
          AND completed_at >= %s AND completed_at < %s
          AND route ? 'retry_of'
        ORDER BY completed_at,id LIMIT 101
    )
    SELECT count(*) AS n FROM (
      SELECT DISTINCT parent.id, prior.value->>'id' AS media_ref
      FROM children child
      JOIN saas_knowledge_extractions parent
        ON parent.tenant_id=child.tenant_id AND parent.id::text=child.route->>'retry_of'
      CROSS JOIN LATERAL jsonb_array_elements(parent.media_results) AS prior(value)
      JOIN LATERAL jsonb_array_elements(child.media_results) AS recovered(value)
        ON recovered.value->>'id'=prior.value->>'id'
      WHERE parent.status IN ('failed','completed') AND parent.created_at < child.created_at
        AND parent.source_refs=child.source_refs
        AND parent.route->>'channel_id'=child.route->>'channel_id'
        AND parent.route->>'conversation_id'=child.route->>'conversation_id'
        AND prior.value->>'status'='error'
        AND prior.value->>'kind' IN ('image','audio','voice','document')
        AND recovered.value->>'status'='processed'
        AND recovered.value->>'kind'=prior.value->>'kind'
        AND ${predicates[category]}
      LIMIT 101
    ) recovered""", (tenant,start,end))
    return int(cur.fetchone()['n'])


def _collect(cur, tenant, start, end):
    items = []
    for table, label, condition in _COUNTS:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", (table,))
        if not cur.fetchone()['ready']:
            continue
        # Cap per category and never retrieve individual records or raw logs.
        cur.execute(f"""SELECT count(*) AS n FROM (
          SELECT 1 FROM {table}
          WHERE tenant_id=%s::uuid AND updated_at>=%s AND updated_at<%s AND {condition}
          LIMIT 101
        ) errors""", (tenant, start, end))
        count = int(cur.fetchone()['n'])
        if count:
            items.append((label, '100+' if count > 100 else str(count)))
    # Only exact retry_of parent/child pairs with same tenant, route, and
    # source snapshot qualify. No raw media, message IDs, or query text leave SQL.
    recovered_media = _recovered_media_count(cur, tenant, start, end, 'media')
    if recovered_media:
        items.append(('Сбои медиа, исправленные повтором', '100+' if recovered_media > 100 else str(recovered_media)))
    recovered_limits = _recovered_media_count(cur, tenant, start, end, 'rate_limit')
    if recovered_limits:
        items.append(('Краткие лимиты медиа, снятые повтором', '100+' if recovered_limits > 100 else str(recovered_limits)))
    return items


def _claim(tenant, period):
    from tenant_connect_health import _owner
    day, start, end = period
    with _db() as conn, conn.cursor() as cur:
        # The row only holds the last processed period. Lock the transaction
        # across claim and snapshot, never across network delivery.
        cur.execute("""INSERT INTO saas_owner_crm_digest_checkpoint(tenant_id)
          VALUES(%s::uuid) ON CONFLICT DO NOTHING""", (tenant,))
        cur.execute("""SELECT last_day::text AS day FROM saas_owner_crm_digest_checkpoint
          WHERE tenant_id=%s::uuid FOR UPDATE""", (tenant,))
        saved = cur.fetchone()
        if not saved or (saved['day'] or '') >= day:
            return None
        owner = _owner(cur, tenant)
        if owner is None:
            return None
        items = _collect(cur, tenant, start, end)
        cur.execute("""UPDATE saas_owner_crm_digest_checkpoint SET last_day=%s::date,
          updated_at=now() WHERE tenant_id=%s::uuid""", (day, tenant))
        if items:
            return {'recipient_id': owner, 'day': day, 'items': items, 'send': True}
    return None


def _still_owner(tenant, recipient):
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        return _owner(cur, tenant) == recipient


def _text(item):
    lines = [f"CRM: сводка ошибок за сутки к 18:00 ({item['day']}, по Баку)"]
    lines.extend(f"• {label}: {count}" for label, count in item['items'])
    return "\n".join(lines + ["Проверьте разделы CRM и настройки интеграций.", "https://crm.pro.az/app"])


async def deliver(bot, logger):
    from tenant_operator_widget_sync import enabled
    tenant = enabled()
    period = window(datetime.now(timezone.utc))
    if bot is None or not tenant or not period:
        return
    item = await asyncio.to_thread(_claim, tenant, period)
    if not item or not await asyncio.to_thread(_still_owner, tenant, item['recipient_id']):
        return
    result = await attempt(item, 'telegram', bot, text=_text, parts=lambda text: [text])
    if result.status != 'delivered':
        logger.warning("Owner CRM error digest delivery unknown; no automatic replay")
