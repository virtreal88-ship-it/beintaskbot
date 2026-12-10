"""Provider-free tests for the official report import."""
import csv
from datetime import date, datetime, timezone
from io import StringIO

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_tiktok_ad_stats as stats
from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import A, B, database, db

ACCOUNT = '7660468967945011218'
AD = '1884185128782849'
DAY = date(2026, 12, 10)
OBSERVED = datetime(2026, 12, 10, 14, 30, tzinfo=timezone.utc)
ORIGIN = 'https://example.test'
PROFILE = {'tenant_id': A, 'telegram_id': 11, 'role': 'owner'}


def csv_report(*, spend='5.250000', chats='', ad=AD, currency='USD', extras=()):
    columns = stats.REPORT_FIELDS
    row = [DAY.isoformat(), ACCOUNT, '1884181234567890', '1884184326731842', ad,
           'ERP Cloud, demo', 'Video', currency, spend, '125', '10', chats]
    output = StringIO()
    csv.writer(output).writerows([columns, row, *extras])
    return output.getvalue()


def test_csv_preserves_long_ids_and_unknown_conversations():
    rows = stats.read_report('\ufeff' + csv_report())
    assert list(rows) == [(ACCOUNT, AD, DAY)]
    assert rows[ACCOUNT, AD, DAY][-1] is None
    assert stats.read_report(csv_report(chats='0'))[ACCOUNT, AD, DAY][-1] == 0


@pytest.mark.parametrize('report', [
    'Date,Ad ID,Spend\r\n2026-12-10,1884,3',
    csv_report(ad='1.88418512878285E+15'),
    csv_report(spend='12 EUR'),
    csv_report(spend='-1'),
    csv_report(chats='3.5'),
    csv_report(currency='usd'),
])
def test_rejects_inexact_or_aggregate_rows(report):
    with pytest.raises(TenantLinearError):
        stats.read_report(report)


def test_duplicate_day_cannot_be_added_twice():
    report = csv_report()
    with pytest.raises(TenantLinearError):
        stats.read_report(report + report.splitlines()[-1] + '\r\n')


def test_replay_correction_and_tenant_isolation(db):
    stats.ensure_schema(db)
    rows = stats.read_report(csv_report())
    filters = [DAY, DAY, ACCOUNT, None, None, AD]
    with db.cursor() as cur:
        assert stats.save_rows(cur, A, 11, rows, OBSERVED) == 1
        assert stats.save_rows(cur, A, 11, rows, OBSERVED) == 0
        later = OBSERVED.replace(hour=15)
        correction = stats.read_report(csv_report(spend='3.00', chats='2'))
        assert stats.save_rows(cur, A, 11, correction, later) == 1
        assert stats.save_rows(cur, A, 11, rows, OBSERVED) == 0
        assert stats.load_rows(cur, B, filters)['ads'] == []
        assert stats.save_rows(cur, B, 22, rows, OBSERVED) == 1
        ad, = stats.load_rows(cur, A, filters)['ads']
        assert ad['spend'] == '3.000000'
        assert ad['conversations'] == 2
        assert ad['ctr'] == '8.0000'
        assert ad['cost_per_conversation'] == '1.5000'
        assert stats.load_rows(cur, B, filters)['ads'][0]['conversations'] is None
        with pytest.raises(TenantLinearError, match='конфликтует'):
            stats.save_rows(cur, A, 11, stats.read_report(csv_report(currency='AZN')), later)


@pytest.mark.asyncio
async def test_route_rejects_employee_wrong_tenant_and_cross_origin(monkeypatch):
    calls = []
    monkeypatch.setenv(stats.ROLLOUT_TENANT_ENV, A)
    monkeypatch.setattr(stats, 'run', lambda *args: calls.append(args) or {'ads': []})
    app = web.Application()
    handler = stats.handler(lambda req: PROFILE | {'role': req.headers.get('Test-Role', 'owner')}, ORIGIN)
    app.router.add_get('/ads', handler)
    app.router.add_post('/ads', handler)
    scope = {'expected_tenant_id': A, 'expected_user_id': '11'}
    async with TestClient(TestServer(app)) as client:
        resp = await client.get('/ads', params=scope, headers={'Test-Role': 'member'})
        assert resp.status == 403
        resp = await client.get('/ads', params=scope | {'expected_tenant_id': B})
        assert resp.status == 409
        resp = await client.post('/ads', json=scope, headers={'Origin': 'https://other.example.test'})
        assert resp.status == 403
        assert calls == []
        resp = await client.get('/ads', params=scope)
        assert resp.status == 200
        assert resp.headers['Cache-Control'] == 'no-store'
        assert len(calls) == 1
        monkeypatch.setenv(stats.ROLLOUT_TENANT_ENV, B)
        assert (await client.get('/ads', params=scope)).status == 404
        monkeypatch.delenv(stats.ROLLOUT_TENANT_ENV)
        assert (await client.get('/ads', params=scope)).status == 404
        assert len(calls) == 1


def test_filters_bound_range_and_validate_account():
    assert stats._filters({'from': '2026-01-01', 'to': '2026-12-31', 'advertiser_id': ACCOUNT}) == [
        date(2026, 1, 1), date(2026, 12, 31), ACCOUNT, None, None, None
    ]
    with pytest.raises(TenantLinearError):
        stats._filters({'from': '2025-01-01', 'to': '2026-12-31'})

def test_daily_ads_manager_columns_with_explicit_account_currency_and_total():
    # Header names from TikTok reporting and the displayed Ads Manager metrics.
    report = (
        'By Day,Campaign ID,Ad Group ID,Ad ID,Ad Name,Total cost,Impressions,'
        'Clicks (destination),Conversations (TikTok direct message)*\r\n'
        f'2026-12-10,123,456,{AD},"ERP, Cloud","1,234.56 USD",126,2,0\r\n'
        'Total,,,,,"1,234.56 USD",126,2,0\r\n'
    )
    row = stats.read_report(report, advertiser_id=ACCOUNT, currency='USD')[ACCOUNT, AD, DAY]
    assert str(row[5]) == '1234.56'
    assert row[6:] == (126, 2, 0)
    with pytest.raises(TenantLinearError, match='Валюта суммы'):
        stats.read_report(report, advertiser_id=ACCOUNT, currency='AZN')
    with pytest.raises(TenantLinearError):
        stats.read_report(report.replace('Clicks (destination)', 'Clicks'), advertiser_id=ACCOUNT, currency='USD')


def test_semicolon_local_decimal_and_missing_conversation_column():
    report = (
        'By Day;Campaign ID;Ad group ID;Ad ID;Ad name;Total cost;Impressions;Clicks (destination)\n'
        f'2026-12-10;123;456;{AD};ERP;10,25;100;2\n'
    )
    values = stats.read_report(report, advertiser_id=ACCOUNT, currency='AZN')[ACCOUNT, AD, DAY]
    assert str(values[5]) == '10.25'
    assert values[-1] is None


def test_report_day_stays_in_report_timezone_around_midnight():
    instant = datetime(2026, 12, 9, 20, 5, tzinfo=timezone.utc)
    assert stats._export_day(instant, '+04:00') == DAY
    assert stats._export_day(instant, '-08:00') == date(2026, 12, 9)
    with pytest.raises(TenantLinearError):
        stats._export_day(instant, '+14:01')
    with pytest.raises(TenantLinearError):
        stats._observed('2026-12-10T00:05')


def test_partial_update_leaves_other_dates_and_currencies_separate(db):
    stats.ensure_schema(db)
    other_ad, other_day = '1884194697675906', date(2026, 12, 9)
    with db.cursor() as cur:
        full = stats.read_report(csv_report(chats='3'))
        values = full[ACCOUNT, AD, DAY]
        full[ACCOUNT, AD, other_day] = values
        full['111', other_ad, DAY] = (*values[:4], 'AZN', *values[5:])
        assert stats.save_rows(cur, A, 11, full, OBSERVED) == 3
        partial = stats.read_report(csv_report(spend='1.75', chats=''))
        assert stats.save_rows(cur, A, 11, partial, OBSERVED.replace(hour=15)) == 1
        assert stats.save_rows(cur, A, 11, partial, OBSERVED.replace(hour=15)) == 0
        result = stats.load_rows(cur, A, [other_day, DAY, None, None, None, None])
        by_currency = {row['currency']: row for row in result['ads']}
        assert by_currency['USD']['days'] == 2
        assert by_currency['USD']['spend'] == '7.000000'
        assert by_currency['USD']['conversations'] is None
        assert by_currency['AZN']['spend'] == '5.250000'
        assert by_currency['AZN']['conversations'] == 3


def test_custom_report_account_id_column_from_ads_manager():
    report = (
        'Account ID,Campaign name,Campaign ID,Ad group name,Ad group ID,'
        'Ad name,Ad ID,By Day,Spend,Impressions,Clicks (destination)\r\n'
        f'{ACCOUNT},Campaign,123,Group,456,ERP,{AD},2026-12-10,0.02,26,0\r\n'
        'Total of2 results,,,,,,,,0.02,26,0\r\n'
    )
    row, = stats.read_report(report, currency='USD').values()
    assert str(row[5]) == '0.02'
    with pytest.raises(TenantLinearError, match='не соответствуют'):
        stats.read_report(report, advertiser_id='123', currency='USD')


def test_requires_matching_report_footer_and_no_extra_dimensions():
    extra_dimension = csv_report().replace('Date,', 'Placement,Date,', 1).replace(
        DAY.isoformat(), 'TikTok,' + DAY.isoformat(), 1
    )
    with pytest.raises(TenantLinearError, match='разбивок'):
        stats.read_report(extra_dimension)
    bad_footer = ['Total of 1 result', '', '', '', '', '', '', 'USD', '5.25', '131', '10', '']
    with pytest.raises(TenantLinearError, match='Итог CSV'):
        stats.read_report(csv_report(extras=[bad_footer]))
