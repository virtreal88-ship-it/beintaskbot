"""Actual SQL on disposable PostgreSQL/PGlite and synthetic webhook payloads."""
from hashlib import sha256
import hmac
import json
from uuid import uuid4

import pytest
from test_tenant_support_inbox import A, B, CA, CB, database, db
import tenant_zernio_inbox as inbox

KEY = b"local synthetic webhook key"


def verify(raw, signature):
    expected = hmac.new(KEY,raw,sha256).hexdigest()
    if not hmac.compare_digest(expected,signature):
        return None
    return inbox.Delivery(**json.loads(raw))


def sample(**overrides):
    raw=json.dumps({"event_id":"fixture-event","account_id":"account:fixture",
                    "platform":"tiktok","kind":"message.received",**overrides}).encode()
    return raw,hmac.new(KEY,raw,sha256).hexdigest()


def ingest(cur,epoch,*args,tenant=A,source=CA):
    return inbox.receive(cur,tenant,source,epoch,*args,verify=verify)


def test_verified_exact_account_replay_and_wrong_account(db):
    with db.cursor() as cur:
        inbox.migrate(cur)
        epoch=inbox.prepare_binding(cur,A,CA,"account:fixture")
        raw,sig=sample()
        assert ingest(cur,epoch,raw,sig)=="accepted"
        assert ingest(cur,epoch,raw,sig)=="duplicate"
        assert ingest(cur,epoch,*sample(kind="webhook.test",account_id=None,test=True))=="verified_test"
        for body,code in [(sample(kind="comment.received"),"event_conflict"),
                          (sample(account_id="foreign"),"foreign_account"),
                          (sample(platform="instagram"),"unsupported_event"),
                          ((raw+" ".encode(),sig),"unverified_event"),
                          ((b"x"*(inbox.MAX_BODY+1),sig),"invalid_event_size")]:
            with pytest.raises(inbox.InboxError,match=code):
                ingest(cur,epoch,*body)
        with pytest.raises(inbox.InboxError,match="binding_changed"):
            ingest(cur,epoch,raw,sig,tenant=B,source=CB)
        with pytest.raises(inbox.InboxError,match="binding_changed"):
            inbox.prepare_binding(cur,B,CB,"account:fixture")
        cur.execute("SELECT event_id,body FROM saas_zernio_tiktok_inbox")
        assert cur.fetchall()==[{"event_id":"fixture-event","body":raw}]


def test_live_fence_lease_single_claim_expiry_recovery_and_terminal_replay(db):
    with db.cursor() as cur:
        inbox.migrate(cur)
        epoch=inbox.prepare_binding(cur,A,CA,"account:fixture")
        raw,sig=sample()
        ingest(cur,epoch,raw,sig)
        with pytest.raises(inbox.InboxError,match="binding_changed"):
            inbox.claim(cur,A,CA,epoch)
        inbox.set_active(cur,A,CA,epoch,active=True)
        assert ingest(cur,epoch,*sample(event_id="live"))=="accepted"
        initial=inbox.claim(cur,A,CA,epoch)
        assert len(initial)==2 and not inbox.claim(cur,A,CA,epoch)
        first={row["event_id"]:row for row in initial}
        assert first["fixture-event"]["live_arrival"] is False
        assert first["live"]["live_arrival"] is True
        cur.execute("UPDATE saas_zernio_tiktok_inbox SET lease_until=now()-interval '1 second'")
        lease=inbox.claim(cur,A,CA,epoch)
        assert len(lease)==2
        current={row["event_id"]:row for row in lease}
        assert current["fixture-event"]["attempts"]==2
        with pytest.raises(inbox.InboxError,match="lease_changed"):
            inbox.lock_lease(cur,A,CA,epoch,"fixture-event",first["fixture-event"]["lease_token"])
        token=current["fixture-event"]["lease_token"]
        assert inbox.lock_lease(cur,A,CA,epoch,"fixture-event",token)["body"]==raw
        assert inbox.finish(cur,A,CA,epoch,"fixture-event",token,success=True)=="done"
        assert ingest(cur,epoch,raw,sig)=="duplicate"
        cur.execute("SELECT body,state FROM saas_zernio_tiktok_inbox WHERE event_id='fixture-event'")
        assert cur.fetchone()=={"body":None,"state":"done"}
        rotated=inbox.prepare_binding(cur,A,CA,"account:fixture",expected_incarnation=epoch)
        assert rotated!=epoch
        with pytest.raises(inbox.InboxError,match="binding_changed"):
            inbox.lock_lease(cur,A,CA,epoch,"live",current["live"]["lease_token"])
        with pytest.raises(inbox.InboxError,match="binding_changed"):
            ingest(cur,epoch,raw,sig)
        assert ingest(cur,rotated,raw,sig)=="accepted"


def test_transient_retry_ceiling_and_disconnect(db):
    with db.cursor() as cur:
        inbox.migrate(cur)
        epoch=inbox.prepare_binding(cur,A,CA,"account:fixture")
        inbox.set_active(cur,A,CA,epoch,active=True)
        ingest(cur,epoch,*sample(kind="comment.received"))
        for attempt in range(1,9):
            [job]=inbox.claim(cur,A,CA,epoch)
            assert job["attempts"]==attempt
            state=inbox.finish(cur,A,CA,epoch,job["event_id"],job["lease_token"],success=False)
            assert state==("dead" if attempt==8 else "pending")
            assert not inbox.claim(cur,A,CA,epoch)
            cur.execute("UPDATE saas_zernio_tiktok_inbox SET ready_at=now()")
        assert not inbox.claim(cur,A,CA,epoch)
        inbox.set_active(cur,A,CA,epoch,active=False)
        with pytest.raises(inbox.InboxError,match="binding_changed"):
            ingest(cur,epoch,*sample())


def test_http_ack_only_after_commit_and_signed_callback(db):
    import asyncio
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer

    with db.cursor() as cur:
        inbox.migrate(cur)
        epoch=inbox.prepare_binding(cur,A,CA,"account:fixture")
    db.commit()

    class Store:
        def __enter__(self):
            return db
        def __exit__(self,kind,*args):
            db.rollback() if kind or unavailable[0] else db.commit()
            if unavailable[0] and kind is None:
                raise RuntimeError("synthetic commit failure")

    unavailable=[False]
    app=web.Application()
    cfg={"connection":Store,"callback_scope":lambda _:(A,CA,epoch),
         "verify":lambda scope,body,sig,event_id,event:verify(body,sig)}
    app.router.add_post("/disabled",inbox.webhook_handler(**cfg))
    app.router.add_post("/open",inbox.webhook_handler(**cfg,enabled=True))
    async def test():
        raw,sig=sample()
        headers={"X-Zernio-Signature":sig,"X-Zernio-Event-Id":"fixture-event",
                 "X-Zernio-Event":"message.received","Content-Type":"application/json"}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post("/disabled",data=raw,headers=headers)).status==404
            assert (await client.post("/open",data=raw+b" ",headers=headers)).status==403
            unavailable[0]=True
            assert (await client.post("/open",data=raw,headers=headers)).status==503
            assert db.query("SELECT event_id FROM saas_zernio_tiktok_inbox")==[]
            unavailable[0]=False
            assert (await client.post("/open",data=raw,headers=headers)).status==204
            assert db.query("SELECT event_id FROM saas_zernio_tiktok_inbox")==[{"event_id":"fixture-event"}]
            assert (await client.post("/open",data=raw,headers=headers)).status==204
    asyncio.run(test())
