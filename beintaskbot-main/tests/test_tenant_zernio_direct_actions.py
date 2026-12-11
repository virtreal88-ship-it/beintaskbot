"""Synthetic signed events and owner ACL across the local loopback HTTP stack."""
import asyncio
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer

from test_tenant_support_inbox import database,db
from test_tenant_zernio_projection import ACCOUNT,A,B,CA,deliver,event,fixture
from tenant_zernio_dialog_api import worker_route as reads,ENDPOINT as READ
from tenant_zernio_direct_work_api import worker_route as actions,ENDPOINT as WORK
from tenant_zernio_direct_info import migrate
from tenant_zernio_direct_work import migrate as migrate_work
from tenant_zernio_inbox import set_active
from tenant_zernio_projection_worker import batch
from tenant_zernio_webhook import configured_receiver

ORIGIN="https://example.test"
USER={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active","company_owner_id":11}
BASE={"expected_tenant_id":A,"expected_user_id":"11","channel_id":CA}


def config(epoch):
    return {"ZERNIO_TIKTOK_FRESH_READ_ENABLED":"1","ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1",
            "ZERNIO_TIKTOK_TENANT_ID":A,"ZERNIO_TIKTOK_SOURCE_ID":CA,
            "ZERNIO_TIKTOK_INCARNATION":epoch,"ZERNIO_TIKTOK_ACCOUNT_ID":ACCOUNT,
            "ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"a"*64,"ZERNIO_TIKTOK_WEBHOOK_SECRET":"b"*64,
            "ZERNIO_TIKTOK_DIRECT_INFO_ENABLED":"1","ZERNIO_TIKTOK_DIRECT_WORK_ENABLED":"1"}


def test_signed_peer_and_work_over_owner_http(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        migrate(cur)
        migrate_work(cur)
        set_active(cur,A,CA,epoch,active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        own=event(seq=1,thread="known",native="n1",external="e1")
        own["message"]["sender"].update(name="Ali Məmməd",username="@ali.example",picture="https://never-pass.example/key")
        mismatch=event(seq=2,thread="other",native="n2",external="e2")
        mismatch["message"]["sender"].update(id="mismatch",name="Do not attribute",username="other")
        opaque=event(seq=3,thread="opaque",native="n3",external="e3")
        opaque["message"]["sender"].update(name="native-contact",username="181818181818181818")
        note=event("comment.received",seq=4,native="native-note")
        sent=event("message.sent",seq=5,thread="sent-only",native="n5",external="e5")
        for value in (own,mismatch,opaque,note,sent):
            assert deliver(cur,epoch,value)=="accepted"
    db.commit()
    env=config(epoch)
    assert batch(lambda:db,configured_receiver(env),direct_info=True,direct_work=True)["projected"]==5
    actual=USER.copy()

    def auth(_req,owner_only):
        assert owner_only is True
        return USER.copy()

    async def scenario():
        assert actions(member=auth,canonical_origin=ORIGIN,env={}) is None
        app=web.Application()
        for getter in (reads,actions):
            app.router.add_route(*getter(member=auth,canonical_origin=ORIGIN,env=env,connection=lambda:db))
        async with TestClient(TestServer(app)) as client:
            listing=await client.get(READ,params=BASE)
            assert listing.status==200
            rows={r["thread"]:r for r in (await listing.json())["dialogs"]}
            assert rows["known"]["peer"]=={"verified":True,"display_name":"Ali Məmməd","username":"ali.example"}
            assert rows["known"]["preview"]=="Synthetic message"
            assert rows["other"]["peer"] is None and rows["opaque"]["peer"] is None
            assert "never-pass" not in repr(rows)
            assert all("work" not in row for row in rows.values())
            details=await client.get(READ,params={**BASE,"thread":"known"})
            page=await details.json()
            assert page["peer"]==rows["known"]["peer"]
            assert page["work"]["state"]=="waiting"
            assert page["work_actions"]==["accept"]
            for thread in ("other", "sent-only"):
                assert "work_actions" not in await (await client.get(READ,params={**BASE,"thread":thread})).json()
            cmd={**BASE,"thread":"known","expected_source_revision":rows["known"]["journal_source_revision"],
                 "expected_work_revision":1,"action":"accept"}
            h={"Origin":ORIGIN}
            assert (await client.post(WORK,json=cmd)).status==403
            assert (await client.post(WORK,json={**cmd,"action":"dismiss"},headers=h)).status==400
            assert (await client.post(WORK,json={**cmd,"channel_id":B},headers=h)).status==404
            assert (await client.post(WORK,json={**cmd,"expected_user_id":"99"},headers=h)).status==409
            assert (await client.post(WORK,json={**cmd,"thread":"other"},headers=h)).status==409
            actual["role"]="employee"
            assert (await client.post(WORK,json=cmd,headers=h)).status==404
            actual["role"]="owner"
            actual["company_owner_id"]=999
            assert (await client.post(WORK,json=cmd,headers=h)).status==404
            actual["company_owner_id"]=11
            response=await client.post(WORK,json=cmd,headers=h)
            assert response.status==200
            assert await response.json()=={"work":{"state":"accepted","operator":"11","revision":2},"work_actions":["close"],"can_reply":False}
            accepted_page=await (await client.get(READ,params={**BASE,"thread":"known"})).json()
            assert [event["kind"] for event in accepted_page["operator_events"]]==["dialog_accept"]
            assert (await client.post(WORK,json=cmd,headers=h)).status==409
            final=await client.post(WORK,json={**cmd,"action":"close","expected_work_revision":2},headers=h)
            assert final.status==200
            assert await final.json()=={"work":{"state":"closed","operator":"11","revision":3},
                                        "work_actions":[],"can_reply":False}
            closed_page=await (await client.get(READ,params={**BASE,"thread":"known"})).json()
            assert [event["kind"] for event in closed_page["operator_events"]]==["dialog_accept","dialog_close"]
            assert all(event["employee_name"] for event in closed_page["operator_events"])
            assert (await client.get(READ,params={**BASE,"thread":"other"})).status==409

    with patch("tenant_scoped_access_store.read_access_profile",return_value=actual):
        asyncio.run(scenario())


def test_optional_schema_missing_preserves_existing_projection(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        set_active(cur,A,CA,epoch,active=True)
        assert deliver(cur,epoch,event())=="accepted"
    db.commit()
    assert batch(lambda:db,configured_receiver(config(epoch)),direct_info=True,direct_work=True)["projected"]==1
    with db.cursor() as cur:
        cur.execute("SELECT state FROM saas_zernio_tiktok_inbox")
        assert cur.fetchone()["state"]=="done"
