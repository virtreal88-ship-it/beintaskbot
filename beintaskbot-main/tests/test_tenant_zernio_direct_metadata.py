"""Synthetic signed metadata; disposable PostgreSQL and same-owner HTTP only."""
import asyncio
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer

from test_tenant_support_inbox import database,db
from test_tenant_zernio_projection import ACCOUNT,A,B,CA,deliver,event,fixture
from tenant_zernio_dialog_api import worker_route,ENDPOINT
from tenant_zernio_direct_info import migrate
from tenant_zernio_inbox import set_active
from tenant_zernio_projection_worker import batch
from tenant_zernio_webhook import configured_receiver

ORIGIN="https://example.test"
USER={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
BASE={"expected_tenant_id":A,"expected_user_id":"11","channel_id":CA}


def config(epoch):
    return {"ZERNIO_TIKTOK_FRESH_READ_ENABLED":"1","ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1",
            "ZERNIO_TIKTOK_TENANT_ID":A,"ZERNIO_TIKTOK_SOURCE_ID":CA,
            "ZERNIO_TIKTOK_INCARNATION":epoch,"ZERNIO_TIKTOK_ACCOUNT_ID":ACCOUNT,
            "ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"a"*64,"ZERNIO_TIKTOK_WEBHOOK_SECRET":"b"*64,
            "ZERNIO_TIKTOK_DIRECT_INFO_ENABLED":"1"}


def test_signed_exact_metadata_and_bounded_private_preview(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        migrate(cur)
        set_active(cur,A,CA,epoch,active=True)
        own=event(seq=1,thread="known",native="n1",external="e1")
        own["message"]["text"]="P"*190
        own["message"]["sender"].update(name="Ali Məmməd",username="@ali.example",picture="https://never-pass.example/key")
        mismatch=event(seq=2,thread="other",native="n2",external="e2")
        mismatch["message"]["sender"].update(id="mismatch",name="Do not attribute",username="other")
        opaque=event(seq=3,thread="opaque",native="n3",external="e3")
        opaque["message"]["sender"].update(name="native-contact",username="181818181818181818")
        for value in (own,mismatch,opaque):
            assert deliver(cur,epoch,value)=="accepted"
    db.commit()
    env=config(epoch)
    assert batch(lambda:db,configured_receiver(env),direct_info=True)["projected"]==3
    actual=USER.copy()

    def auth(_req,owner_only):
        assert owner_only is True
        return USER.copy()

    async def scenario():
        app=web.Application()
        app.router.add_route(*worker_route(member=auth,canonical_origin=ORIGIN,env=env,connection=lambda:db))
        async with TestClient(TestServer(app)) as client:
            listing=await client.get(ENDPOINT,params=BASE)
            assert listing.status==200
            rows={r["thread"]:r for r in (await listing.json())["dialogs"]}
            assert rows["known"]["peer"]=={"verified":True,"display_name":"Ali Məmməd","username":"ali.example"}
            assert rows["known"]["preview"]=="P"*160
            assert rows["other"]["peer"] is None and rows["opaque"]["peer"] is None
            assert "never-pass" not in repr(rows) and not any("work" in row for row in rows.values())
            params={**BASE,"thread":"known","expected_revision":rows["known"]["journal_source_revision"]}
            details=await client.get(ENDPOINT,params=params)
            assert (await details.json())["peer"]==rows["known"]["peer"]
            assert (await client.get(ENDPOINT,params={**params,"expected_revision":"f"*64})).status==409
            assert (await client.get(ENDPOINT,params={**params,"channel_id":B})).status==404
            actual["role"]="employee"
            assert (await client.get(ENDPOINT,params=params)).status==404

    with patch("tenant_scoped_access_store.read_access_profile",return_value=actual):
        asyncio.run(scenario())


def test_unprovisioned_metadata_schema_does_not_interrupt_pilot(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        set_active(cur,A,CA,epoch,active=True)
        assert deliver(cur,epoch,event())=="accepted"
    db.commit()
    env=config(epoch)
    assert batch(lambda:db,configured_receiver(env),direct_info=True)["projected"]==1

    async def scenario(enabled):
        app=web.Application()
        app.router.add_route(*worker_route(member=lambda *_a,**_kw:USER,canonical_origin=ORIGIN,
            env={**env,"ZERNIO_TIKTOK_DIRECT_INFO_ENABLED":enabled},connection=lambda:db))
        async with TestClient(TestServer(app)) as client:
            res=await client.get(ENDPOINT,params=BASE)
            assert res.status==200
            [row]=(await res.json())["dialogs"]
            if enabled=="1":
                assert row["preview"]=="Synthetic message" and row["peer"] is None
            else:
                assert "preview" not in row and "peer" not in row
    with patch("tenant_scoped_access_store.read_access_profile",return_value=USER):
        asyncio.run(scenario("1"))
        asyncio.run(scenario("0"))
