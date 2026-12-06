"""Loopback CRM staff replies with isolated database and synthetic provider."""
import asyncio
from datetime import datetime, timezone
import json
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

import tenant_zernio_outbox as o
from tenant_zernio_staff_access import apply_work
from tenant_zernio_staff_reply import ENDPOINT, FLAG, can_reopen, offer, route
from tenant_zernio_staff_send_pilot import migrate_retirement
from tenant_zernio_webhook import configured_receiver
from test_tenant_zernio_client import Response
from test_tenant_zernio_direct_actions import ORIGIN, config
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup


@pytest.mark.parametrize("timeout",[False,True])
def test_staff_reply_persists_intent_across_requests(setup,timeout):
    db, initial_scope, _=setup
    env={**config(initial_scope.incarnation),"TIKTOK_PILOT_ENABLED":"0","RAILWAY_DEPLOYMENT_ID":str(uuid4()),
         "ZERNIO_TIKTOK_DIRECT_API_KEY":"fixture-zernio-credential","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",
         "ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1",FLAG:"1"}
    scope=configured_receiver(env)
    thread="new"
    fence=uuid4()
    with db.cursor() as cur:
        o.migrate(cur);migrate_retirement(cur)
        o.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=fence,
                              archive_manifest_digest="a"*64,verify_legacy_fence=lambda *_:True)
        cur.execute("""INSERT INTO saas_zernio_tiktok_staff_retirement
                VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,'synthetic',%s,true,true,true)""",
                (str(fence),*scope.scope,scope.account_id,env["RAILWAY_DEPLOYMENT_ID"],str(uuid4()),datetime.now(timezone.utc)))
        operator=_actor(cur,scope,31)
        source_rev=operator.revision(thread)
        apply_work(cur,operator,thread,expected_revision=source_rev,action="accept",expected_work_revision=1)
        page={"thread":thread,"journal_source_revision":source_rev,"work":{"state":"accepted","revision":2}}
        assert offer(cur,_auth(31),scope,page,env)=={"version":1,"work_revision":2}
        assert offer(cur,_auth(32),scope,page,env) is None
    db.commit()

    attempts=[]
    class Provider:
        def request(self,method,url,**kwargs):
            if method=="POST":
                attempts.append(kwargs["json"]["message"])
                if timeout:
                    raise TimeoutError()
                value={"success":True,"data":{"messageId":str(len(attempts)),"conversationId":thread}}
            else:
                value={"data":{"id":thread,"accountId":scope.account_id,"platform":"tiktok",
                               "status":"active","participantId":"native-contact"}}
            return Response(body=json.dumps(value).encode())
    async def exercise():
        wires=dict(member=lambda *_args,**_opts:_auth(31),canonical_origin=ORIGIN,connection=lambda:db,session=Provider())
        assert route(**wires,env={**env,FLAG:"0"}) is None
        app=web.Application();app.router.add_route(*route(**wires,env=env))
        body={"expected_tenant_id":scope.tenant_id,"expected_user_id":"31","channel_id":scope.source_id,
              "thread":thread,"expected_source_revision":source_rev,"expected_work_revision":2,
              "request_id":str(uuid4()),"text":"Synthetic first"}
        async with TestClient(TestServer(app)) as client:
            headers={"Origin":ORIGIN}
            assert (await client.post(ENDPOINT,json=body)).status==403
            assert (await client.post(ENDPOINT,json={**body,"thread":"closed"},headers=headers)).status>=400
            for _ in range(2):
                started=await client.post(ENDPOINT,json=body,headers=headers)
                assert await started.json()=={"state":"unknown" if timeout else "accepted","request_id":body["request_id"]}
            assert len(attempts)==1
            second={**body,"request_id":str(uuid4()),"text":"Synthetic second"}
            attempted=await client.post(ENDPOINT,json=second,headers=headers)
            assert attempted.status==(409 if timeout else 200)
            assert len(attempts)==(1 if timeout else 2)
    asyncio.run(exercise())
    with db.cursor() as cur:
        own=_actor(cur,scope,31)
        other=_actor(cur,scope,32)
        assert apply_work(cur,own,thread,expected_revision=source_rev,action="close",expected_work_revision=2)["work"]["state"]=="closed"
        reopen=lambda c,a,t,w:can_reopen(c,a,scope,t,w,env)
        from tenant_linear_policy import TenantLinearError
        with pytest.raises(TenantLinearError):
            apply_work(cur,other,thread,expected_revision=source_rev,action="start",expected_work_revision=3,reopen=reopen)
        with pytest.raises(TenantLinearError):
            apply_work(cur,own,thread,expected_revision=source_rev,action="start",expected_work_revision=2,reopen=reopen)
        updated=apply_work(cur,own,thread,expected_revision=source_rev,action="start",expected_work_revision=3,reopen=reopen)
        assert updated["work"]["state"]=="accepted" and updated["work"]["revision"]==4
    assert len(attempts)==(1 if timeout else 2)
