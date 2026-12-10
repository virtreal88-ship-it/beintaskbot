"""Daily TikTok delivery figures imported from Ads Manager by a tenant owner."""
import asyncio
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import logging
import re

from aiohttp import web

from tenant_ai_agents_api import _expected
from tenant_ai_business_analytics import _owner
from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect
from tenant_schema_preflight import lock_schema, ready

REPORT_FIELDS = (
    'Date', 'Ad account ID', 'Campaign ID', 'Ad group ID', 'Ad ID', 'Ad name',
    'Creative type', 'Currency', 'Spend', 'Impressions', 'Clicks (destination)',
    'Conversations (TikTok direct message)',
)
REPORT_SIZE = 256 * 1024
TABLE = 'saas_tiktok_ad_daily_stats'
ID = re.compile(r'[0-9]{1,30}')
DECIMAL = re.compile(r'[0-9]{1,12}(?:\.[0-9]{1,6})?')
INTEGER = re.compile(r'[0-9]{1,12}')


def _invalid(message='Некорректный рекламный отчёт.'):
    return TenantLinearError(message, 400)


def _id(value):
    if not ID.fullmatch(value):
        raise _invalid('Рекламные ID должны быть указаны точными цифрами без округления.')
    return value


def _day(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise _invalid('Укажите дату в формате YYYY-MM-DD.')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _invalid('Укажите корректную дату.') from None


def _count(value, optional=False):
    if optional and not value:
        return None
    if not INTEGER.fullmatch(value):
        raise _invalid('Показы, клики и диалоги должны быть целыми числами.')
    return int(value)


def _label(value, limit, allow_empty=False):
    if (not value and not allow_empty) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise _invalid('Проверьте название объявления и тип креатива.')
    return value


def read_report(report):
    """Read a normalized, unbroken daily export. Preserve provider IDs as text."""
    if not isinstance(report, str) or not report or len(report.encode('utf-8')) > REPORT_SIZE:
        raise _invalid('Выберите CSV объёмом до 256 КиБ.')
    reader = csv.reader(StringIO(report.lstrip('\ufeff'), newline=''), strict=True)
    rows = {}
    try:
        columns = next(reader, [])
        if len(columns) != len(set(columns)) or not set(REPORT_FIELDS).issubset(columns):
            raise _invalid('В отчёте нет обязательных столбцов. Используйте шаблон CSV.')
        positions = [columns.index(field) for field in REPORT_FIELDS]
        for line in reader:
            if not line:
                continue
            if len(line) != len(columns) or reader.line_num > 501:
                raise _invalid('В CSV допускается до 500 строк с одинаковым набором столбцов.')
            day, account, campaign, group, ad, name, creative, currency, spend, views, clicks, chats = (
                line[i].strip() for i in positions
            )
            if not re.fullmatch(r'[A-Z]{3}', currency) or not DECIMAL.fullmatch(spend):
                raise _invalid('Укажите валюту и расход числом, без символа валюты.')
            key = (_id(account), _id(ad), _day(day))
            values = (
                _id(campaign), _id(group), _label(name, 250), _label(creative, 80, True), currency,
                Decimal(spend), _count(views), _count(clicks), _count(chats, optional=True),
            )
            if key in rows:
                raise _invalid('Для объявления и даты найдены несколько строк. Уберите дополнительные разбивки.')
            rows[key] = values
    except csv.Error:
        raise _invalid('Некорректный формат CSV.') from None
    if not rows:
        raise _invalid('В отчёте нет строк статистики.')
    return rows


def _observed(value):
    try:
        observed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise _invalid('Укажите дату и время выгрузки.') from None
    if observed.tzinfo is None or observed > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise _invalid('Укажите фактическое время выгрузки с часовым поясом.')
    return observed


def ensure_schema(conn):
    columns = {TABLE: ['tenant_id', 'advertiser_id', 'ad_id', 'day', 'currency', 'observed_at']}
    with conn.cursor() as cur:
        if ready(cur, columns, []):
            return
        lock_schema(cur)
        cur.execute("""CREATE TABLE IF NOT EXISTS saas_tiktok_ad_daily_stats (
            tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
            advertiser_id TEXT NOT NULL, ad_id TEXT NOT NULL, day DATE NOT NULL,
            campaign_id TEXT NOT NULL, ad_group_id TEXT NOT NULL, ad_name TEXT NOT NULL,
            creative_type TEXT NOT NULL, currency TEXT NOT NULL,
            spend NUMERIC(18,6) NOT NULL CHECK (spend >= 0),
            impressions BIGINT NOT NULL CHECK (impressions >= 0),
            destination_clicks BIGINT NOT NULL CHECK (destination_clicks >= 0),
            conversations BIGINT CHECK (conversations >= 0),
            source TEXT NOT NULL CHECK (source = 'tiktok_ads_manager_csv'),
            observed_at TIMESTAMPTZ NOT NULL, imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            imported_by BIGINT NOT NULL,
            PRIMARY KEY (tenant_id, advertiser_id, ad_id, day)
        )""")
        cur.execute("""CREATE INDEX IF NOT EXISTS saas_tiktok_ad_daily_stats_period
            ON saas_tiktok_ad_daily_stats (tenant_id, day)""")
    conn.commit()


def save_rows(cur, tenant, actor, rows, observed):
    updated = 0
    for (account, ad, day), values in sorted(rows.items()):
        cur.execute("""INSERT INTO saas_tiktok_ad_daily_stats AS stat
            (tenant_id, advertiser_id, ad_id, day, campaign_id, ad_group_id, ad_name, creative_type,
             currency, spend, impressions, destination_clicks, conversations, observed_at, imported_by, source)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'tiktok_ads_manager_csv')
            ON CONFLICT (tenant_id, advertiser_id, ad_id, day) DO UPDATE
            SET ad_name = excluded.ad_name, creative_type = excluded.creative_type,
                spend = excluded.spend, impressions = excluded.impressions,
                destination_clicks = excluded.destination_clicks, conversations = excluded.conversations,
                observed_at = excluded.observed_at, imported_at = now(), imported_by = excluded.imported_by
            WHERE stat.observed_at < excluded.observed_at AND
                (stat.campaign_id, stat.ad_group_id, stat.currency) =
                (excluded.campaign_id, excluded.ad_group_id, excluded.currency)
            RETURNING ad_id""", (tenant, account, ad, day, *values, observed, actor))
        if cur.fetchone():
            updated += 1
            continue
        cur.execute("""SELECT campaign_id, ad_group_id, currency FROM saas_tiktok_ad_daily_stats
            WHERE tenant_id = %s AND advertiser_id = %s AND ad_id = %s AND day = %s""",
                    (tenant, account, ad, day))
        existing = cur.fetchone()
        if (existing['campaign_id'], existing['ad_group_id'], existing['currency']) != (
            values[0], values[1], values[4]
        ):
            raise TenantLinearError('В отчёте конфликтует рекламная группа, кампания или валюта.', 409)
    return updated


def _filters(query):
    start, end = _day(query.get('from')), _day(query.get('to'))
    if not timedelta() <= end - start <= timedelta(days=365):
        raise _invalid('Выберите период не более 366 дней.')
    filters = [start, end]
    for name in ('advertiser_id', 'campaign_id', 'ad_group_id', 'ad_id'):
        value = query.get(name, '')
        filters.append(_id(value) if value else None)
    return filters


def load_rows(cur, tenant, filters):
    cur.execute("""SELECT advertiser_id, campaign_id, ad_group_id, ad_id, currency,
        (array_agg(ad_name ORDER BY day DESC))[1] AS ad_name,
        (array_agg(creative_type ORDER BY day DESC))[1] AS creative_type,
        sum(spend) AS spend, sum(impressions) AS impressions,
        sum(destination_clicks) AS destination_clicks,
        CASE WHEN count(conversations)=count(*) THEN sum(conversations) END AS conversations,
        max(observed_at) AS observed_at, max(imported_at) AS imported_at, count(*) AS days
        FROM saas_tiktok_ad_daily_stats
        WHERE tenant_id = %s AND day BETWEEN %s AND %s
        AND advertiser_id = coalesce(%s::text, advertiser_id)
        AND campaign_id = coalesce(%s::text, campaign_id)
        AND ad_group_id = coalesce(%s::text, ad_group_id)
        AND ad_id = coalesce(%s::text, ad_id)
        GROUP BY advertiser_id, campaign_id, ad_group_id, ad_id, currency
        ORDER BY sum(spend) DESC, advertiser_id, ad_id, campaign_id, ad_group_id, currency
        LIMIT 201""", (tenant, *filters))
    rows = cur.fetchall()
    for row in rows:
        spend = Decimal(str(row['spend']))
        views = row['impressions'] = int(row['impressions'])
        clicks = row['destination_clicks'] = int(row['destination_clicks'])
        chats = row['conversations']
        if chats is not None:
            chats = row['conversations'] = int(chats)
        row['spend'] = str(spend)
        row['ctr'] = str(round(Decimal(clicks) * 100 / views, 4)) if views else None
        row['cpc'] = str(round(spend / clicks, 4)) if clicks else None
        row['cpm'] = str(round(spend * 1000 / views, 4)) if views else None
        row['cost_per_conversation'] = str(round(spend / chats, 4)) if chats else None
        for name in ('observed_at', 'imported_at'):
            row[name] = row[name].isoformat() if hasattr(row[name], 'isoformat') else str(row[name])
    return {'ads': rows[:200], 'truncated': len(rows) > 200, 'source': 'tiktok_ads_manager_csv'}


def run(profile, payload, importing):
    report = observed = None
    if importing:
        observed = _observed(payload.get('observed_at'))
        report = read_report(payload.get('report'))
        if any(day > observed.astimezone(timezone.utc).date() + timedelta(days=1) for _, _, day in report):
            raise _invalid('Дата статистики позже времени выгрузки.')
    else:
        filters = _filters(payload)
    with _connect() as conn:
        with conn.cursor() as cur:
            _owner(cur, profile)
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor = _owner(cur, profile)
            if importing:
                result = {'rows': len(report), 'updated': save_rows(cur, tenant, actor, report, observed)}
            else:
                result = load_rows(cur, tenant, filters)
        if importing:
            conn.commit()
        return result


def handler(member_from_request, canonical_origin, logger=None):
    log = logger or logging.getLogger(__name__)

    async def handle(request):
        response_headers = {'Cache-Control': 'no-store'}
        try:
            origin = request.headers.get('Origin', '').rstrip('/')
            importing = request.method == 'POST'
            if (origin or importing) and origin != canonical_origin.rstrip('/'):
                raise TenantLinearError('Недопустимый источник запроса.', 403)
            profile = member_from_request(request)
            if not profile or profile.get('role') != 'owner':
                raise TenantLinearError('Доступ разрешён владельцу компании.', 403)
            if importing:
                if request.content_type != 'application/json':
                    raise _invalid()
                try:
                    payload = await request.json()
                except (ValueError, UnicodeError):
                    raise _invalid() from None
            else:
                payload = request.query
            if importing and (not isinstance(payload, dict) or set(payload) != {
                'report', 'observed_at', 'expected_tenant_id', 'expected_user_id'
            }):
                raise _invalid()
            _expected(payload, profile)
            result = await asyncio.to_thread(run, profile, payload, importing)
            return web.json_response({'success': True, 'result': result}, headers=response_headers)
        except TenantLinearError as error:
            return web.json_response({'success': False, 'error': str(error)}, status=error.status,
                                     headers=response_headers)
        except web.HTTPRequestEntityTooLarge:
            return web.json_response({'success': False, 'error': 'Отчёт слишком большой.'}, status=413,
                                     headers=response_headers)
        except Exception:
            log.error('TikTok ads report operation failed')
            return web.json_response({'success': False, 'error': 'Рекламная статистика временно недоступна.'},
                                     status=503, headers=response_headers)

    return handle
