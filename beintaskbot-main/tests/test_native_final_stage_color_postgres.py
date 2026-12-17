"""Exact native board/options projection and isolated final color acceptance."""
import asyncio
import logging

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest
from psycopg.errors import CheckViolation
import psycopg
from psycopg.rows import dict_row

import tenant_board_columns as columns
import tenant_crm_native_deals as deals
from tenant_native_final_stages import authorize_color
from tenant_board_columns_api import handler as board_handler
from tenant_crm_native_deal_api import handler as deal_handler
from test_connect_channel_multiprocess import database
from test_native_deal_stage_delete import A, B, board, db, source, stages
from test_staff_internal_stage_layout import setup_staff


def test_exact_staff_board_projection_preserves_finals(stages, monkeypatch):
    setup_staff(stages, monkeypatch)

    def connect():
        return psycopg.connect(stages.dsn, row_factory=dict_row)
    monkeypatch.setattr(columns, '_connect', connect)
    monkeypatch.setattr(columns, '_ensure_schema', lambda _: None)
    monkeypatch.setattr(deals, '_connect', connect)
    monkeypatch.setattr(deals, '_ensure_schema', lambda _: None)
    logger = logging.getLogger(__name__)
    origin = 'https://fixture.invalid'
    actor = {'id': 77}

    def member(_):
        return {'tenant_id': A, 'telegram_id': actor['id'], 'role':'owner' if actor['id']==11 else 'operator', 'active': True, 'permissions': ['deals:view']}

    async def run():
        app = web.Application()
        board_url, deal_url = '/api/platform/crm/board-columns', '/api/platform/crm/native/deals'
        app.router.add_post(board_url, board_handler(member, origin, logger))
        app.router.add_get(deal_url, deal_handler(member, origin, logger))
        async with TestClient(TestServer(app)) as client:
            async def options(uid):
                actor['id'] = uid
                res = await client.get(deal_url, params={'options':'1','expected_tenant_id':A,'expected_user_id':uid})
                assert res.status == 200, await res.text()
                return [r for r in (await res.json())['workflows'] if r['pipeline_id']=='own' and r.get('system_final')]

            async def edit(uid, sid, **kw):
                actor['id'] = uid
                return await client.post(board_url, params={'expected_tenant_id':A,'expected_user_id':uid},
                    headers={'Origin':origin}, json={'source':'native','action':'edit_stage','pipeline_id':'own','stage_id':sid,**kw})

            before = await options(77)
            assert [r['outcome'] for r in before] == ['won','lost']
            won = before[0]['stage_id']
            result = await edit(77,'empty',name='Safe ordinary rename')
            assert result.status == 200, await result.text()
            projected = [r['stage_id'] for r in (await result.json())['pipeline']['stages'] if r.get('system_final')]
            assert projected == [r['stage_id'] for r in before]
            rejected = await edit(77,won,color='#334455')
            assert rejected.status == 403, await rejected.text()
            existing = await options(11)
            a = await edit(11,won,name='Do not apply',color='#334455')
            assert a.status == 409, await a.text()
            assert await options(11) == existing
            assert all(not r['can_color_stage'] for r in before) and all(r['can_color_stage'] for r in existing)
            personal = await edit(11,won,color='#334455')
            assert personal.status == 200, await personal.text()
            stages = (await personal.json())['pipeline']['stages']
            assert [r['outcome'] for r in stages if r.get('system_final')] == ['won','lost']
            assert next(r for r in stages if r['stage_id']==won)['color'] == '#334455'
            assert (await options(11))[0]['color'] == '#334455'

            monkeypatch.setenv('CRM_STAFF_PIPELINE_EDITOR_TENANTS', A)
            assert all(r['can_color_stage'] for r in await options(77))
            wrong = await edit(78,won,color='#222222')
            assert wrong.status == 403, await wrong.text()
            reset = await edit(77,won,color=None)
            assert reset.status == 200, await reset.text()
            assert (await options(77))[0]['color'] is None
            with pytest.raises(CheckViolation),connect() as conn,conn.cursor() as cur:
                authorize_color(cur,A,'own',won,'#778899')
                cur.execute("""UPDATE saas_tenant_pipeline_stages SET updated_at=now(),
                    settings=jsonb_build_object('color','#778899','visible',false)
                    WHERE tenant_id=%s AND pipeline_id='own' AND stage_id=%s""",(A,won))

    asyncio.run(run())
