"""Loopback CRM requests and simulated Zernio; no real messages."""
import asyncio
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from tenant_tiktok_source import policy_key, save_external_source_members
from tenant_zernio_direct_fresh_guard import CompleteProviderWindow, LegacyRetirement, PilotApproval, _body_digest
from tenant_zernio_direct_send_api import ENDPOINT, worker_route
from tenant_zernio_direct_work import _at
from tenant_zernio_staff_send_pilot import TEST_TEXT, browser_offer, migrate_retirement, pilot_worker_route
from tenant_zernio_outbox import bind_verified_route, enable_after_cutover, migrate
from tenant_zernio_staff_access import apply_work
from test_tenant_zernio_client import Response, Session
from test_tenant_zernio_direct_actions import ORIGIN, config
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup


@pytest.mark.parametrize("provider_timeout",[False,True])
@pytest.mark.parametrize("provider_quota_pilot",[False,True])
def test_current_staff_post_is_one_attempt_and_scope_is_checked(setup,provider_timeout,provider_quota_pilot):
    db, scope, _ = setup
    env={**config(scope.incarnation),"TIKTOK_PILOT_ENABLED":"0","RAILWAY_DEPLOYMENT_ID":str(uuid4()),
         "ZERNIO_TIKTOK_DIRECT_API_KEY":"fixture-direct-credential",
         "ZERNIO_TIKTOK_STAFF_SEND_PILOT":"1","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1"}
    from tenant_zernio_webhook import configured_receiver
    scope=configured_receiver(env)
    thread="new"
    route=(*scope.scope,scope.account_id,thread)
    request=str(uuid4())
    text=TEST_TEXT
    receipt=uuid4()
    with db.cursor() as cur:
        migrate(cur)
        migrate_retirement(cur)
        # Seed the fence in this isolated database only. Production retirement is not simulated as verified.
        enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=receipt,
                            archive_manifest_digest="a"*64,verify_legacy_fence=lambda *_:True)
        bind_verified_route(cur,*scope.scope,thread,thread,identity_receipt=uuid4(),verify_identity=lambda *_:True)
        staff=_actor(cur,scope,31)
        rev=staff.revision(thread)
        assert apply_work(cur,staff,thread,expected_revision=rev,action="accept",expected_work_revision=1)["work"]["revision"]==2
        cur.execute("SELECT last_inbound_id, last_inbound_at FROM saas_zernio_tiktok_direct_work WHERE conversation_id=%s",(thread,))
        work=cur.fetchone()
    db.commit()
    page={"thread":thread,"journal_source_revision":rev,"work":{"state":"accepted","revision":2}}
    now=datetime.now(timezone.utc)
    permit=PilotApproval(route,request,31,2,work["last_inbound_id"],_body_digest({"text":text}),
                         now+timedelta(minutes=10),actor_scope="staff")
    retired=LegacyRetirement(route[:4],env["RAILWAY_DEPLOYMENT_ID"],now,True,True,True)
    env["ZERNIO_TIKTOK_STAFF_PILOT_APPROVAL"]=json.dumps(dict(
        zip(("tenant_id","source_id","incarnation","account_id","conversation_id"), route),
        request_id=request, actor=31, work_revision=2, inbound_id=permit.inbound_id,
        text_digest=permit.text_digest, expires_at=permit.expires_at.isoformat()))
    with db.cursor() as cur:
        cur.execute("""INSERT INTO saas_zernio_tiktok_staff_retirement
            VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'legacy-gen',%s,true,true,true)""",
            (str(receipt),*route[:4],env["RAILWAY_DEPLOYMENT_ID"],str(uuid4()),now))
    db.commit()
    window=CompleteProviderWindow(route,work["last_inbound_id"],_at(work["last_inbound_at"]),now,(),True,True)
    class Provider(Session):
        def __init__(self):
            super().__init__()
            self.participant="native-contact"

        def request(self,method,url,**kwargs):
            self.calls.append(((method,url),kwargs))
            if method=="POST":
                if provider_timeout:
                    raise TimeoutError()
                data={"success":True,"data":{"messageId":"one-native-receipt"}}
            elif url.endswith("/messages"):
                data={"messages":[{"id":"one-native-receipt","conversationId":thread,"accountId":scope.account_id,
                                   "platform":"tiktok","direction":"outgoing"}]}
            else:
                data={"data":{"id":thread,"accountId":scope.account_id,"platform":"tiktok",
                              "participantId":self.participant,"status":"active"}}
            return Response(body=json.dumps(data).encode())

    with db.cursor() as cur:
        assert browser_offer(cur,_auth(32),scope,page,env) is None
        assert browser_offer(cur,_auth(31),scope,page,env)=={"request_id":request,"text":text,"work_revision":2}
        assert browser_offer(cur,_auth(31),scope,{**page,"thread":"closed"},env) is None
    db.commit()
    session=Provider()
    def post_count():
        return sum(args[0]=="POST" for args,_ in session.calls)
    active_actor=31

    def authentication(req, owner_only):
        assert owner_only is False
        return _auth(active_actor)

    async def scenario():
        nonlocal active_actor
        kwargs=dict(member=authentication,canonical_origin=ORIGIN,session=session,connection=lambda:db,
                    approval=permit,read_retirement=lambda *_:retired,read_window=None if provider_quota_pilot else lambda *_:window,
                    provider_quota_pilot=provider_quota_pilot)
        assert worker_route(**{**kwargs,"read_retirement":None},env=env) is None
        assert worker_route(**kwargs,env={**env,"ZERNIO_TIKTOK_DIRECT_API_KEY":""}) is None
        app=web.Application()
        if provider_quota_pilot:
            wiring=dict(member=authentication,canonical_origin=ORIGIN,session=session,connection=lambda:db)
            assert pilot_worker_route(**wiring,env={**env,"ZERNIO_TIKTOK_STAFF_PILOT_APPROVAL":""}) is None
            assert pilot_worker_route(**wiring,env={**env,"TIKTOK_PILOT_ENABLED":"1"}) is None
            app.router.add_route(*pilot_worker_route(**wiring,env=env))
        else:
            app.router.add_route(*worker_route(**kwargs,env=env))
        async with TestClient(TestServer(app)) as client:
            base={"expected_tenant_id":scope.tenant_id,"expected_user_id":"31","channel_id":scope.source_id,
                  "thread":thread,"expected_source_revision":rev,"expected_work_revision":2,
                  "request_id":request,"text":text}
            h={"Origin":ORIGIN}
            assert (await client.post(ENDPOINT,json=base)).status==403
            assert (await client.post(ENDPOINT,json={**base,"thread":"assigned"},headers=h)).status==404
            assert (await client.post(ENDPOINT,json={**base,"request_id":str(uuid4())},headers=h)).status==404
            assert (await client.post(ENDPOINT,json={**base,"text":"Different body"},headers=h)).status==404
            active_actor=32
            assert (await client.post(ENDPOINT,json={**base,"expected_user_id":"32"},headers=h)).status==404
            assert not session.calls
            active_actor=31
            if provider_quota_pilot:
                session.participant="unrelated-peer"
                assert (await client.post(ENDPOINT,json=base,headers=h)).status==404
                assert post_count()==0
                session.participant="native-contact"
            for _ in range(2):
                response=await client.post(ENDPOINT,json=base,headers=h)
                assert response.status==200
                assert await response.json()=={"state":"unknown" if provider_timeout else "accepted","request_id":request}
            assert post_count()==1
            with db.cursor() as cur:
                assert browser_offer(cur,_auth(31),scope,page,env) is None
                save_external_source_members(cur,scope.tenant_id,11,policy_key(scope.source_id),[32,34],1)
            db.commit()
            assert (await client.post(ENDPOINT,json=base,headers=h)).status==404
            assert post_count()==1

    asyncio.run(scenario())
