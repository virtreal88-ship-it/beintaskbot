"""Daily TikTok delivery figures imported from Ads Manager by a tenant owner."""
import asyncio
import csv
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import logging
import os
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
ROLLOUT_TENANT_ENV = 'TIKTOK_ADS_REPORT_TENANT_ID'
ID = re.compile(r'[0-9]{1,30}')
DECIMAL = re.compile(r'[0-9]{1,12}(?:\.[0-9]{1,6})?')
INTEGER = re.compile(r'[0-9]{1,12}')
ALIASES = {
    'Date': ('By Day',),
    'Ad account ID': ('Advertiser ID', 'Account ID'),
    'Spend': ('Total cost',),
    'Conversations (TikTok direct message)': ('Conversations (TikTok direct message)*',),
}
OPTIONAL_FIELDS = frozenset({
    'Ad account ID', 'Creative type', 'Currency', 'Conversations (TikTok direct message)',
})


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


def _report_reader(report):
    for delimiter in (',', ';', '\t'):
        reader = csv.reader(StringIO(report.lstrip('\ufeff'), newline=''), delimiter=delimiter, strict=True)
        try:
            columns = [value.strip().casefold() for value in next(reader, [])]
        except csv.Error:
            continue
        if len(columns) > 1 and any(name in {'date', 'by day'} for name in columns):
            return reader, columns, delimiter
    raise _invalid('Не удалось распознать столбцы CSV.')


def _column_positions(columns):
    positions = []
    for field in REPORT_FIELDS:
        accepted = {name.casefold() for name in (field, *ALIASES.get(field, ()))}
        matches = [index for index, name in enumerate(columns) if name in accepted]
        if len(matches) > 1 or (not matches and field not in OPTIONAL_FIELDS):
            raise _invalid('Проверьте столбцы CSV. Нужны данные по дням и объявлениям без дополнительных разбивок.')
        positions.append(matches[0] if matches else None)
    extra_columns = {'account name', 'ad account name', 'campaign name', 'ad group name'}
    extra = set(columns) - {columns[index] for index in positions if index is not None}
    if len(columns) != len(set(columns)) or not extra <= extra_columns:
        raise _invalid('Используйте шаблон CSV без дополнительных метрик и разбивок.')
    return positions


def _currency(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Z]{3}', value):
        raise _invalid('Укажите трёхбуквенный код валюты рекламного кабинета.')
    return value


def _cost(value, currency, delimiter):
    suffix = re.fullmatch(r'(.+) ([A-Z]{3})', value)
    if suffix:
        value, reported_currency = suffix.groups()
        if reported_currency != currency:
            raise _invalid('Валюта суммы отличается от валюты рекламного кабинета.')
    # CSV exports can contain grouped US amounts. With semicolon or tab
    # separators, also allow an ungrouped decimal comma.
    if re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]{1,6})?', value) and (
        '.' in value or delimiter == ','
    ):
        value = value.replace(',', '')
    elif delimiter != ',' and re.fullmatch(r'[0-9]{1,12},[0-9]{1,2}', value):
        value = value.replace(',', '.')
    if not DECIMAL.fullmatch(value):
        raise _invalid('Проверьте формат суммы расхода.')
    return Decimal(value)


def read_report(report, *, advertiser_id='', currency=''):
    """Read the daily Ads Manager report and preserve provider IDs as text."""
    if not isinstance(report, str) or not report or len(report.encode('utf-8')) > REPORT_SIZE:
        raise _invalid('Выберите CSV объёмом до 256 КиБ.')
    if not isinstance(advertiser_id, str) or not isinstance(currency, str):
        raise _invalid()
    if advertiser_id:
        _id(advertiser_id)
    if currency:
        _currency(currency)
    rows = {}
    footer = None
    try:
        reader, columns, delimiter = _report_reader(report)
        positions = _column_positions(columns)
        for line in reader:
            if not any(value.strip() for value in line):
                continue
            if len(line) != len(columns) or footer is not None:
                raise _invalid('Строки CSV должны иметь одинаковый набор столбцов, а итог идти последним.')
            day, account, campaign, group, ad, name, creative, code, spend, views, clicks, chats = (
                line[i].strip() if i is not None else '' for i in positions
            )
            if not ad and re.fullmatch(r'(?:grand )?total(?: of *[0-9]+ results?)?', line[0].strip().casefold()):
                footer = (spend, views, clicks)
                continue
            if len(rows) >= 500:
                raise _invalid('В CSV допускается до 500 строк статистики.')
            if (account and advertiser_id and account != advertiser_id) or (
                code and currency and code != currency
            ):
                raise _invalid('Рекламный кабинет или валюта в CSV не соответствуют указанным при импорте.')
            code = _currency(code or currency)
            key = (_id(account or advertiser_id), _id(ad), _day(day))
            if key in rows:
                raise _invalid('Для объявления и даты найдены несколько строк. Уберите дополнительные разбивки.')
            rows[key] = (
                _id(campaign), _id(group), _label(name, 250), _label(creative, 80, True), code,
                _cost(spend, code, delimiter), _count(views), _count(clicks),
                _count('' if chats in {'-', '—'} else chats, optional=True),
            )
    except csv.Error:
        raise _invalid('Некорректный формат CSV.') from None
    if not rows:
        raise _invalid('В отчёте нет строк статистики.')
    scopes = {(account, values[4]) for (account, _, _), values in rows.items()}
    if len(scopes) != 1:
        raise _invalid('Импортируйте по одному рекламному кабинету и валюте за раз.')
    if footer is not None:
        _, code = next(iter(scopes))
        spend, views, clicks = footer
        totals = (_cost(spend, code, delimiter), _count(views), _count(clicks))
        if totals != tuple(sum(values[index] for values in rows.values()) for index in (5, 6, 7)):
            raise _invalid('Итог CSV не совпадает с суммой строк по расходу, показам или кликам.')
    return rows


def _observed(value):
    try:
        observed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise _invalid('Укажите дату и время выгрузки.') from None
    if observed.tzinfo is None or observed > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise _invalid('Укажите фактическое время выгрузки с часовым поясом.')
    return observed


def _export_day(observed, report_offset):
    if report_offset is None:
        return observed.date()
    match = re.fullmatch(r'([+-])([0-9]{2}):([0-9]{2})', report_offset) if isinstance(report_offset, str) else None
    if not match:
        raise _invalid('Укажите смещение часового пояса рекламного кабинета, например +04:00.')
    sign, hours, minutes = match.groups()
    offset_minutes = int(hours) * 60 + int(minutes)
    if int(minutes) >= 60 or offset_minutes > 14 * 60:
        raise _invalid('Некорректное смещение часового пояса.')
    offset = timezone(timedelta(minutes=offset_minutes if sign == '+' else -offset_minutes))
    return observed.astimezone(offset).date()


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
        report = read_report(payload.get('report'), advertiser_id=payload.get('advertiser_id', ''),
                             currency=payload.get('currency', ''))
        export_day = _export_day(observed, payload.get('report_offset'))
        if any(day > export_day for _, _, day in report):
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
            required = {'report', 'observed_at', 'expected_tenant_id', 'expected_user_id'}
            optional = {'advertiser_id', 'currency', 'report_offset'}
            if importing and (
                not isinstance(payload, dict) or not required <= payload.keys() <= required | optional
            ):
                raise _invalid()
            _expected(payload, profile)
            rollout_tenant = os.environ.get(ROLLOUT_TENANT_ENV, '').strip().lower()
            if not rollout_tenant or str(profile['tenant_id']).lower() != rollout_tenant:
                raise TenantLinearError('Ручной импорт рекламы пока отключён для этой компании.', 404)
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
