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
    csv_report(spend='12 USD'),
    csv_report(spend='-1'),
    csv_report(chats='3.5'),
    csv_report(currency='usd'),
    csv_report(extras=[['Total']]),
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


def test_filters_bound_range_and_validate_account():
    assert stats._filters({'from': '2026-01-01', 'to': '2026-12-31', 'advertiser_id': ACCOUNT}) == [
        date(2026, 1, 1), date(2026, 12, 31), ACCOUNT, None, None, None
    ]
    with pytest.raises(TenantLinearError):
        stats._filters({'from': '2025-01-01', 'to': '2026-12-31'})
