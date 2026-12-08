"""Exact offline deal archive when the denormalized deal summary is empty."""
from contextlib import nullcontext

import asyncio
import logging

import pytest

from test_kommo_board_provenance_postgres import A, B, board, database, db, seed, source
from tenant_kommo_local_state import migrate, write
from tenant_linear_policy import TenantLinearError
import tenant_chat_history_store as history


@pytest.fixture
def archive(board, monkeypatch):
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    monkeypatch.setattr(history,'_connect',lambda:nullcontext(board))
    _, obs = seed(board,'leads',{'id':100042,'pipeline_id':20,'status_id':22})
    board.execute("""UPDATE saas_crm_deals SET pipeline_id=20,status_id=22,channel='',last_message_at=NULL
        WHERE tenant_id=%s::uuid AND kommo_lead_id=100042""",(A,))
    board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
        VALUES(%s::uuid,'20','Assigned','{"provider":"kommo"}'),(%s::uuid,'local','Internal','{"provider":"beintaskbot"}')""",(A,A))
    board.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s::uuid,'local','stage','Internal stage')""",(A,))
    board.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,active,permissions)
        VALUES(%s::uuid,71,'manager',true,'[]'),(%s::uuid,72,'manager',true,'[]')""",(A,A))
    board.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members','{"71":{"pipeline_ids":["20"],"access_scopes":{"deals":{"view":"all"},"dialogs":{"view":"none"}}},
        "72":{"pipeline_ids":["20"],"access_scopes":{"deals":{"view":"none"},"dialogs":{"view":"all"}}}}')
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,))
    with board.cursor() as cur:
        migrate(cur)
        write(cur,obs.binding,'leads',100042,{'native_placement':{'pipeline_id':'local','stage_id':'stage','revision':'local-stage-proof'}})
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    for tenant, lead, key, channel in ((A,100042,'first','com.fixture.kommo'),(A,100042,'second','com.fixture.kommo'),
                                       (A,100042,'foreign-system',' Connect:foreign'),(B,100042,'other-tenant','com.fixture.kommo'),
                                       (A,43,'other-deal','com.fixture.kommo')):
        board.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,body)
            VALUES(gen_random_uuid(),%s::uuid,%s,%s,'incoming',%s,'Fixture')""",(tenant,lead,key,channel))
    board.commit()
    return board


def member(actor=71,tenant=A):
    return {'tenant_id':tenant,'telegram_id':actor}


def test_retained_exact_unique_channel_no_inbox_right_and_scoped_pages(archive):
    page=history.page(member(),100042,limit=1,retained_archive=True)
    assert page['archive_channel']=='com.fixture.kommo' and page['has_more']
    assert {row['external_id'] for row in page['messages']}=={'second'}
    older=history.page(member(),100042,page['next_cursor'],retained_archive=True,archive_key=page['archive_key'])
    assert {row['external_id'] for row in older['messages']}=={'first'}
    for denied in (member(72),member(22,B)):
        with pytest.raises(TenantLinearError):history.page(denied,100042,retained_archive=True)
    with pytest.raises(TenantLinearError):history.page(member(),100042,page['next_cursor'],retained_archive=True,archive_key='0'*64)
    with pytest.raises(ValueError):history.page(member(),100042,page['next_cursor'],retained_archive=True)
    archive.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s::uuid",(A,))
    archive.commit()
    with pytest.raises(TenantLinearError):history.page(member(),100042,retained_archive=True)


def test_mixed_non_connect_archive_remains_unavailable(archive):
    archive.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel)
        VALUES(gen_random_uuid(),%s::uuid,100042,'unproved-channel','incoming','other legacy channel')""",(A,))
    archive.commit()
    assert history.page(member(),100042,retained_archive=True)['messages']==[]


def test_actual_get_validates_session_proof_and_never_uses_connect_alias(archive):
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from tenant_chat_history_api import handler

    async def requests():
        route='/api/platform/crm/chat/history'
        app=web.Application()
        app.router.add_get(route,handler(lambda _request:member(),logging.getLogger(__name__)))
        params={'expected_tenant_id':A,'expected_user_id':'71','lead_id':'100042','limit':'1','retained_archive':'1'}
        async with TestClient(TestServer(app)) as client:
            allowed=await client.get(route,params=params)
            assert allowed.status==200 and allowed.headers['Cache-Control']=='no-store'
            data=await allowed.json()
            assert data['messages'][0]['channel']=='com.fixture.kommo'
            denied=await client.get(route,params={**params,'expected_user_id':'72'})
            assert denied.status==409
            stale=await client.get(route,params={**params,'cursor':data['next_cursor'],'archive_key':'0'*64})
            assert stale.status==409
            archive.execute("INSERT INTO saas_connect_conversations "
                "(tenant_id,connect_channel_id,conversation_id,lead_id,conversation_kind) "
                "VALUES(%s::uuid,%s::uuid,'numeric-foreign-source',100042,'contact')",
                (A,'00000000-0000-0000-0000-0000000000c9'))
            archive.commit()
            collision=await client.get(route,params=params)
            assert collision.status==403
    asyncio.run(requests())
