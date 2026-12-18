import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import psycopg
from psycopg.errors import CheckViolation, UniqueViolation
from psycopg.rows import dict_row
import pytest

import tenant_board_columns as columns
import tenant_crm_native_deals as deals
from tenant_crm_native_deal_api import handler
from tenant_board_columns_api import handler as board_handler
from tenant_native_final_stages import LABELS, authorize_rename, migrate
from test_connect_channel_multiprocess import database
from test_kommo_board_provenance_postgres import A, B, board, source, db


def test_native_finals_no_backfill_scope_close_reopen_and_options(board,monkeypatch):
    def connect():
        return psycopg.connect(board.dsn,row_factory=dict_row)
    ident, other = uuid4(), uuid4()
    with connect() as conn:
        # Simulate native rows that existed before the additive migration.
        conn.execute('ALTER TABLE saas_tenant_pipelines DISABLE TRIGGER beinone_provision_native_terminal_stages')
        conn.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES(%s,'legacy-native','Legacy',jsonb_build_object('provider','beintaskbot'))",(A,))
        conn.execute('ALTER TABLE saas_tenant_pipelines ENABLE TRIGGER beinone_provision_native_terminal_stages')
        for tenant,pid,provider in ((A,'native-final-fixture','beintaskbot'),
                (B,'native-final-fixture','beintaskbot'),(A,'57991','kommo'),
                (A,'opaque-providerless-fixture',''),(A,'opaque-kommo-fixture','kommo')):
            conn.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
                VALUES(%s,%s,'Synthetic pipeline',jsonb_build_object('provider',%s::text))""",(tenant,pid,provider))
            conn.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,stage_type)
                VALUES(%s,%s,'custom-won',%s,'won')""",(tenant,pid,LABELS['won']))
        conn.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,pipeline_id,stage_id,title)
             VALUES(%s,%s,'native-final-fixture','custom-won','Old unmoved deal'),
                   (%s,%s,'native-final-fixture','custom-won','Foreign original')""",(ident,A,other,B))
        saved=conn.execute('SELECT * FROM saas_crm_native_deals WHERE id=%s',(ident,)).fetchone()
    def run_migrate(_):
        with connect() as conn,conn.cursor() as cur:
            migrate(cur)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run_migrate,(1,2)))
    with connect() as conn:
        conn.execute("UPDATE saas_tenant_pipelines SET settings=settings WHERE tenant_id=%s AND pipeline_id='legacy-native'",(A,))
        assert conn.execute("SELECT count(*) AS n FROM saas_tenant_pipeline_stages WHERE tenant_id=%s AND pipeline_id='legacy-native'",(A,)).fetchone()['n']==0
        finals=conn.execute("""SELECT stage_id,system_final_outcome,name,sort_order FROM saas_tenant_pipeline_stages
          WHERE tenant_id=%s AND pipeline_id='native-final-fixture' AND system_final_outcome IS NOT NULL ORDER BY sort_order""",(A,)).fetchall()
        assert [row['system_final_outcome'] for row in finals]==['won','lost']
        assert {row['system_final_outcome']:row['name'] for row in finals}==LABELS
        ids={row['system_final_outcome']:row['stage_id'] for row in finals}
        assert conn.execute('SELECT * FROM saas_crm_native_deals WHERE id=%s',(ident,)).fetchone()==saved
        assert conn.execute("SELECT count(*) AS n FROM saas_tenant_pipeline_stages WHERE pipeline_id IN ('57991','opaque-providerless-fixture','opaque-kommo-fixture') AND system_final_outcome IS NOT NULL").fetchone()['n']==0
        assert conn.execute("""SELECT count(*) AS n FROM saas_tenant_pipeline_stages WHERE tenant_id=%s
            AND pipeline_id='native-final-fixture' AND system_final_outcome IS NOT NULL""",(B,)).fetchone()['n']==2
        conn.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES(%s,'synthetic-delete','No ordinary stage',jsonb_build_object('provider','native'))",(A,))
        assert conn.execute("SELECT count(*) AS n FROM saas_tenant_pipeline_stages WHERE tenant_id=%s AND pipeline_id='synthetic-delete' AND system_final_outcome IS NOT NULL",(A,)).fetchone()['n']==2
        conn.execute("DELETE FROM saas_tenant_pipelines WHERE tenant_id=%s AND pipeline_id='synthetic-delete'",(A,))
        assert conn.execute("SELECT count(*) AS n FROM saas_tenant_pipeline_stages WHERE tenant_id=%s AND pipeline_id='synthetic-delete'",(A,)).fetchone()['n']==0
    for query in ("UPDATE saas_tenant_pipeline_stages SET name='Old generic rename',updated_at=now() WHERE tenant_id=%s AND stage_id=%s",
                  "UPDATE saas_tenant_pipeline_stages SET sort_order=2 WHERE tenant_id=%s AND stage_id=%s",
                  "DELETE FROM saas_tenant_pipeline_stages WHERE tenant_id=%s AND stage_id=%s"):
        with pytest.raises(CheckViolation),connect() as conn:
            conn.execute(query,(A,ids['won']))
    with pytest.raises(CheckViolation),connect() as conn,conn.cursor() as cur:
        authorize_rename(cur, A, 'native-final-fixture', ids['won'], 'Not a settings edit')
        cur.execute("""UPDATE saas_tenant_pipeline_stages SET name='Not a settings edit',
                    updated_at=now(),settings=jsonb_build_object('visible',false)
                    WHERE tenant_id=%s AND stage_id=%s""", (A,ids['won']))
    with pytest.raises(UniqueViolation),connect() as conn:
        conn.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,stage_type,system_final_outcome)
            VALUES(%s,'native-final-fixture','attempt','duplicate','won','won')""",(A,))

    monkeypatch.setattr(deals,'_connect',connect)
    monkeypatch.setattr(deals,'_ensure_schema',lambda _:None)
    monkeypatch.setattr(columns,'_connect',connect)
    monkeypatch.setattr(columns,'_ensure_schema',lambda _:None)
    monkeypatch.setattr('tenant_sales_deal_events._connect',connect)
    patch={'source':'native','pipeline_id':'native-final-fixture'}
    for command in ({'action':'edit_stage','stage_id':ids['won'],'name':'No','color':'#126578'},
                    {'action':'delete_stage','stage_id':ids['lost']},
                    {'action':'move_stage','stage_id':'custom-won','anchor_id':ids['won'],'position':'before'}):
        with pytest.raises(columns.ColumnError,match='system_final_stage'):
            columns.save(A,11,{**patch,**command})
    async def rename_finals():
        app = web.Application()
        route = '/api/platform/crm/board-columns'
        profile = {'tenant_id': A, 'telegram_id': 11, 'role': 'owner', 'active': True}
        app.router.add_post(route, board_handler(lambda _: profile, 'https://fixture.invalid', logging.getLogger(__name__)))
        async with TestClient(TestServer(app)) as client:
            denied = await client.post(route, params={'expected_tenant_id': A, 'expected_user_id': 11},
                headers={'Origin': 'https://fixture.invalid'}, json={**patch, 'action': 'edit_stage',
                    'stage_id': ids['lost'], 'name': ' '})
            assert denied.status == 400
            for actor, status in ((22, 409), (11, 200)):
                res = await client.post(route, params={'expected_tenant_id': A, 'expected_user_id': actor},
                    headers={'Origin': 'https://fixture.invalid'}, json={**patch, 'action': 'edit_stage',
                        'stage_id': ids['won'], 'name': 'Successful synthetic deal'})
                assert res.status == status, await res.text()
                if status == 200:
                    stages = [row for row in (await res.json())['pipeline']['stages'] if row.get('system_final')]
                    assert [row['outcome'] for row in stages] == ['won', 'lost']
                    assert stages[0]['stage_id'] == ids['won'] and stages[0]['name_customized']
                    assert stages[0]['name'] == 'Successful synthetic deal' and stages[0]['default_name'] == LABELS['won']
                    assert stages[0]['can_rename_stage'] and not stages[0]['can_edit_stage_layout']
            res = await client.post(route, params={'expected_tenant_id': A, 'expected_user_id': 11},
                headers={'Origin': 'https://fixture.invalid'}, json={**patch, 'action': 'edit_stage',
                    'stage_id': ids['lost'], 'name': LABELS['won']})
            assert res.status == 200, await res.text()
            stages = (await res.json())['pipeline']['stages']
            assert stages[-1]['outcome'] == 'lost' and stages[-1]['name_customized']
            assert next(row for row in stages if row['stage_id'] == 'custom-won')['name'] == LABELS['won']

    asyncio.run(rename_finals())
    with pytest.raises(columns.ColumnError):
        columns.save(B, 22, {**patch, 'action': 'edit_stage', 'stage_id': ids['won'], 'name': 'Foreign'})
    run_migrate(None)
    assert [row['stage_name'] for row in deals.deal_options(A, actor_id=11)['workflows']
            if row['stage_id'] == ids['won']] == ['Successful synthetic deal']
    created={'action':'create_pipeline','source':'native','pipeline_id':'native-'+str(uuid4()),
             'name':'Fresh pipeline','initial_stage':'Start'}
    def create(_):
        return columns.save(A,11,created)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first,repeat=list(pool.map(create,(1,2)))
    assert first==repeat
    assert {row.get('outcome') for row in first['stages'] if row.get('system_final')}=={'won','lost'}

    # Simulate old stage-delete: the cohort UPDATE fails before its DELETE
    # and the entire old transaction rolls back intact.
    with pytest.raises(CheckViolation,match='native_terminal_requires_explicit_card_move'),connect() as conn:
        conn.execute("UPDATE saas_crm_native_deals SET stage_id=%s WHERE tenant_id=%s AND id=%s",
                     (ids['lost'],A,ident))
        conn.execute("DELETE FROM saas_tenant_pipeline_stages WHERE tenant_id=%s AND stage_id='custom-won'",(A,))
    with connect() as conn:
        assert conn.execute('SELECT * FROM saas_crm_native_deals WHERE id=%s',(ident,)).fetchone()==saved
    open_deal=deals.get_deal(A,str(ident),actor_id=11)
    assert open_deal['closure_outcome'] is None and open_deal['closed_at'] is None
    assert deals.get_deal(B,str(ident),actor_id=22) is None
    with pytest.raises(ValueError):
        deals.move_deal_stage(A,str(ident),ids['won'],expected_updated_at=open_deal['updated_at'],actor_id=11,
                              pipeline_id='57991')
    with pytest.raises((ValueError,CheckViolation)):
        deals.move_deal_stage(A,str(ident),ids['won'],expected_updated_at=open_deal['updated_at'],actor_id=11,native_only=True)
    mounted_profile={'tenant_id':A,'telegram_id':11,'role':'owner','active':True}
    async def explicit_win():
        app=web.Application()
        url='/api/platform/crm/native/deals/'+str(ident)
        app.router.add_post('/api/platform/crm/native/deals/{id}',handler(lambda _:mounted_profile,'https://fixture.invalid',logging.getLogger(__name__)))
        async with TestClient(TestServer(app)) as client:
            result=await client.post(url,params={'expected_tenant_id':A,'expected_user_id':'11'},
                headers={'Origin':'https://fixture.invalid'},
                json={'action':'move_stage','stage_id':ids['won'],'expected_updated_at':open_deal['updated_at'].isoformat(),
                      'pipeline_id':'native-final-fixture','local_only':True})
            assert result.status==200,await result.text()
            result=await result.json()
            assert result['deal']['closure_outcome']=='won' and result['deal']['closed_at']
    asyncio.run(explicit_win())
    won=deals.get_deal(A,str(ident),actor_id=11)
    assert won['closure_outcome']=='won' and won['closed_at'] is not None
    unchanged=deals.move_deal_stage(A,str(ident),ids['won'],expected_updated_at=won['updated_at'],actor_id=11)
    assert unchanged['closed_at']==won['closed_at']
    assert [str(row['id']) for row in deals.list_deals(A,actor_id=11,outcome='won')]==[str(ident)]
    assert all(str(row['id'])!=str(ident) for row in deals.list_deals(A,actor_id=11,outcome='open'))
    assert [str(row['id']) for row in deals.list_deals(A,actor_id=11,outcome='all')]==[str(ident)]
    edited=deals.update_deal(A,str(ident),'Edited while closed','native-final-fixture',ids['won'],actor_id=11)
    assert edited['closure_outcome']=='won' and edited['closed_at']==won['closed_at']
    closed=deals.move_deal_stage(A,str(ident),ids['lost'],expected_updated_at=edited['updated_at'],actor_id=11,
                                  allow_system_terminal=True)
    assert closed['closure_outcome']=='lost' and closed['closed_at']>=won['closed_at']

    profile={'tenant_id':A,'telegram_id':11,'role':'owner','active':True}
    async def mounted():
        app=web.Application()
        api=handler(lambda _:profile,'https://fixture.invalid',logging.getLogger(__name__))
        url='/api/platform/crm/native/deals'
        app.router.add_get(url,api)
        app.router.add_get(url+'/{id}',api)
        async with TestClient(TestServer(app)) as client:
            context={'expected_tenant_id':A,'expected_user_id':'11'}
            options=await client.get(url,params={**context,'options':'1'})
            assert options.status==200,await options.text()
            stages=[row for row in (await options.json())['workflows']
                    if row['pipeline_id']=='native-final-fixture' and row.get('system_final')]
            assert [row['outcome'] for row in stages]==['won','lost']
            assert all(row['can_rename_stage'] for row in stages)
            assert len(stages)==2 and all(not row['can_place_kommo'] and not row['can_edit_stage_layout'] for row in stages)
            for outcome,expected in [('open',[]),('won',[]),('lost',[str(ident)]),('all',[str(ident)])]:
                res=await client.get(url,params={**context,'outcome':outcome})
                assert res.status==200,await res.text()
                assert [row['id'] for row in (await res.json())['deals']]==expected
            single=await client.get(url+'/'+str(ident),params={**context,'board_row':'1','outcome':'open'})
            assert (await single.json())['deal'] is None
            full=await client.get(url+'/'+str(ident),params=context)
            assert full.status==200,await full.text()
            assert (await full.json())['deal']['closure_outcome']=='lost'
    asyncio.run(mounted())
    with pytest.raises(CheckViolation,match='native_terminal_requires_explicit_card_move'),connect() as conn:
        conn.execute("UPDATE saas_crm_native_deals SET stage_id='custom-won' WHERE tenant_id=%s AND id=%s",(A,ident))
    async def reopen_through_card():
        app = web.Application()
        app.router.add_post('/api/platform/crm/native/deals/{id}',
                            handler(lambda _: profile, 'https://fixture.invalid', logging.getLogger(__name__)))
        async with TestClient(TestServer(app)) as client:
            for stamp, code in ((None, 409), (open_deal['updated_at'].isoformat(), 409), (closed['updated_at'].isoformat(), 200)):
                data = {'action':'update','title':'Edited on reopen','pipeline_id':'native-final-fixture','stage_id':'custom-won'}
                if stamp is not None:
                    data['expected_updated_at'] = stamp
                response = await client.post('/api/platform/crm/native/deals/'+str(ident),
                    params={'expected_tenant_id':A,'expected_user_id':'11'},
                    headers={'Origin':'https://fixture.invalid'}, json=data)
                assert response.status == code, await response.text()
            reopened = (await response.json())['deal']
            assert reopened['closure_outcome'] is None and reopened['closed_at'] is None
    asyncio.run(reopen_through_card())
    with connect() as conn:
        actual=conn.execute("""SELECT payload FROM saas_tenant_audit_events
            WHERE tenant_id=%s AND entity_type='native_deal' AND entity_id=%s
            AND payload->>'kind'='stage_changed' ORDER BY created_at""",(A,str(ident))).fetchall()
        assert [row['payload']['closure_outcome'] for row in actual]==['won','lost',None]
        assert conn.execute("SELECT count(*) AS n FROM saas_crm_native_tasks WHERE tenant_id=%s",(A,)).fetchone()['n']==0
