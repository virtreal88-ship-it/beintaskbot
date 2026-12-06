"""Tests never contact a public account."""
import asyncio
import json

import pytest
from test_tenant_zernio_client import Response
from test_tenant_zernio_comments_api import config
from test_tenant_zernio_public_reply import ALLOW, OWNER, command, fresh
from test_tenant_support_inbox import database, db

import tenant_zernio_public_reply as queue
from tenant_zernio_public_reply_dispatch import _config, dispatch, OPS_FLAG, WRITE_KEY


@pytest.mark.parametrize("result",["confirmed","ambiguous","timeout","expired"])
def test_public_dispatch_consumes_one_exact_owner_permit(fresh, result, monkeypatch):
    db,scope=fresh
    env={**config(scope.incarnation),queue.ENABLED:"1",OPS_FLAG:"1",
         "TIKTOK_PILOT_ENABLED":"0",WRITE_KEY:"fixture-public-write-key"}
    # The fixture creates a distinct Receiver for signed ingestion and an
    # equivalent server-configured Receiver for the transport.
    scope=queue.runtime(env)
    assert _config(scope,{**env,"ZERNIO_TIKTOK_COMMENT_READ_API_KEY":env[WRITE_KEY]}) is None
    assert _config(scope,{**env,"TIKTOK_PILOT_ENABLED":"1"}) is None
    assert _config(scope,{**env,OPS_FLAG:"0"}) is None
    cmd=command(scope)
    with db.cursor() as cur:
        assert queue.enqueue(cur,scope,OWNER,**cmd,capability=ALLOW)=="queued"
    db.commit()
    calls=[]
    if result=="expired":
        ticks=iter((0,20,30))
        monkeypatch.setattr("tenant_zernio_public_reply_dispatch.monotonic",lambda:next(ticks))

    class Sender:
        def request(self,method,url,**kwargs):
            assert method=="POST" and url.endswith("/inbox/comments/"+cmd["post"])
            assert kwargs["headers"]["Idempotency-Key"].startswith("btb-pub-")
            assert kwargs["json"]=={"accountId":scope.account_id,"commentId":cmd["comment"],"message":cmd["text"]}
            calls.append(url)
            if result=="timeout":
                raise TimeoutError()
            body={"commentId":"7777777","isReply":True}
            if result=="ambiguous":
                body["parentCommentId"]="wrong-parent"
            return Response(body=json.dumps({"success":True,"data":body}).encode())

    async def exercise():
        args=dict(connection=lambda:db,capability=ALLOW,session=Sender(),env=env)
        assert await dispatch(scope,cmd["request_id"],**args)==("confirmed" if result=="confirmed" else "unknown")
        assert await dispatch(scope,cmd["request_id"],**args)=="not_approved"
    asyncio.run(exercise())
    assert len(calls)==(0 if result=="expired" else 1)
    with db.cursor() as cur:
        assert queue.receipt_is_own(cur,scope,post=cmd["post"],reply_id="7777777") is (result=="confirmed")
