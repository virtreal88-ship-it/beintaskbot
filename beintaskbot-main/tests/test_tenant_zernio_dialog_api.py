import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from unittest.mock import patch

from test_tenant_zernio_projection import ACCOUNT,A,B,CA,consume,deliver,event,fixture,db
from test_tenant_support_inbox import database
from tenant_zernio_dialog_api import ENDPOINT,worker_route
from tenant_zernio_inbox import set_active


def test_disabled_without_explicit_switch():
    assert worker_route(member=None,canonical_origin="https://example.test",env={}) is None


def test_pilot_reads_exact_tenant_and_owner_without_legacy(db,monkeypatch):
    monkeypatch.delenv("TIKTOK_PILOT_ENABLED",raising=False)
    with db.cursor() as cur:
        epoch=fixture(cur)
        set_active(cur,A,CA,epoch,active=True)
        deliver(cur,epoch,event())
        consume(cur,epoch)
    db.commit()
    environment={"ZERNIO_TIKTOK_FRESH_READ_ENABLED":"1","ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1",
                 "ZERNIO_TIKTOK_TENANT_ID":A,"ZERNIO_TIKTOK_SOURCE_ID":CA,
                 "ZERNIO_TIKTOK_INCARNATION":epoch,"ZERNIO_TIKTOK_ACCOUNT_ID":ACCOUNT,
                 "ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"a"*64,"ZERNIO_TIKTOK_WEBHOOK_SECRET":"b"*64}
    profile={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
    actual=profile.copy()

    def auth(_request,owner_only):
        assert owner_only
        return profile.copy()

    async def scenario():
        method,path,handle=worker_route(member=auth,canonical_origin="https://example.test",env=environment,
                                         connection=lambda:db)
        app=web.Application()
        app.router.add_route(method,path,handle)
        params={"expected_tenant_id":A,"expected_user_id":"11","channel_id":CA}
        async with TestClient(TestServer(app)) as client:
            r=await client.get(ENDPOINT,params=params)
            assert r.status==200
            assert "no-store" in r.headers["Cache-Control"]
            [entry]=(await r.json())["dialogs"]
            r=await client.get(ENDPOINT,params={**params,"thread":entry["thread"],
                           "expected_revision":entry["journal_source_revision"]})
            assert r.status==200
            assert (await r.json())["messages"][0]["message"]=="same-native"
            r=await client.get(ENDPOINT,params=params,headers={"Origin":"https://other.example"})
            assert r.status==403
            r=await client.get(ENDPOINT,params={**params,"channel_id":B})
            assert r.status==404
            r=await client.get(ENDPOINT,params={**params,"expected_user_id":"999"})
            assert r.status==409
            actual["role"]="employee"
            r=await client.get(ENDPOINT,params=params)
            assert r.status==404

    with patch("tenant_scoped_access_store.read_access_profile",return_value=actual):
        asyncio.run(scenario())
