import asyncio
import json
from dataclasses import replace
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
import pytest

from test_tenant_support_inbox import database,db
from test_tenant_zernio_public_reply import OWNER,STAFF,ALLOW,command,fresh
from test_tenant_zernio_comments_api import ORIGIN,config
from test_tenant_zernio_projection import A,B,CA,CB,ACCOUNT
import tenant_zernio_comments_api as comments
import tenant_zernio_public_reply as queue
import tenant_zernio_public_reply_api as api


def test_default_off_and_no_authority_stub():
    env=config(str(uuid4()))
    route=lambda capability=None:api.worker_route(member=None,canonical_origin=ORIGIN,env=env,capability=capability)
    assert route(ALLOW) is None
    env.update({comments.ENABLED:"1",queue.ENABLED:"1"})
    assert route() is None
    assert route(ALLOW)[:2]==("POST",api.ENDPOINT)
    env["TIKTOK_PILOT_ENABLED"]="1"
    assert route(ALLOW) is None


def test_owner_queue_only_and_explicit_scope(fresh):
    db,scope=fresh
    env={**config(scope.incarnation),comments.ENABLED:"1",queue.ENABLED:"1"}
    def member(request,*,owner_only):
        assert owner_only
        return STAFF if request.headers.get("X-Synthetic-Case")=="staff" else OWNER
    route=api.worker_route(member=member,canonical_origin=ORIGIN,env=env,connection=lambda:db,capability=ALLOW)
    app=web.Application()
    verb,url,handler=route
    app.router.add_route(verb,url,handler)
    cmd=command(scope)
    cmd["expected_source_revision"]=cmd.pop("expected_revision")
    payload={**cmd,"channel_id":CA,"expected_tenant_id":A,"expected_user_id":"11"}
    same={"Origin":ORIGIN}

    async def run():
        async with TestClient(TestServer(app)) as client:
            for headers,value,expected in (
                ({},payload,403),
                ({"Origin":"https://evil.example"},payload,403),
                ({**same,"Sec-Fetch-Site":"cross-site"},payload,403),
                ({**same,"X-Synthetic-Case":"staff"},payload,404),
                (same,{**payload,"channel_id":CB},404),
                (same,{**payload,"expected_tenant_id":B},409),
                (same,{**payload,"expected_user_id":"12"},409),
                (same,{**payload,"accountId":ACCOUNT},400),
                (same,{**payload,"expected_source_revision":"a"*64},409),
                (same,{**payload,"post":"video-b"},409),
            ):
                result=await client.post(url,headers=headers,json=value)
                assert result.status==expected
                assert result.headers["Cache-Control"]=="private, no-store"
            duplicate=json.dumps(payload)[:-1]+',"comment":"comment-1"}'
            result=await client.post(url,headers={**same,"Content-Type":"application/json"},data=duplicate)
            assert result.status==400
            for _ in range(2):
                result=await client.post(url,headers=same,json=payload)
                assert result.status==202
                assert await result.json()=={"request_id":cmd["request_id"],"state":"queued"}
            result=await client.post(url,headers=same,json={**payload,"text":"different"})
            assert result.status==409

    asyncio.run(run())
    with db.cursor() as c:
        c.execute("""SELECT count(*) AS n,min(state) AS state FROM saas_zernio_tiktok_public_replies""")
        assert c.fetchone()=={"n":1,"state":"queued"}


def test_own_echo_bound_to_confirmed_id_and_epoch(fresh):
    db,scope=fresh
    cmd=command(scope)
    with db.cursor() as c:
        queue.enqueue(c,scope,OWNER,**cmd,capability=ALLOW)
        assert not queue.receipt_is_own(c,scope,post="video-a",reply_id="our-reply")
    db.commit()
    permit=queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=ALLOW)
    with db.cursor() as c:
        assert not queue.receipt_is_own(c,scope,post="video-a",reply_id="our-reply")
        assert queue.settle(c,scope,permit,queue.ReplyProof(ACCOUNT,"video-a","comment-1","our-reply"))=="confirmed"
        assert queue.receipt_is_own(c,scope,post="video-a",reply_id="our-reply")
        assert not queue.receipt_is_own(c,scope,post="video-b",reply_id="our-reply")
        assert not queue.receipt_is_own(c,scope,post="video-a",reply_id="other-reply")
        assert not queue.receipt_is_own(c,replace(scope,incarnation=str(uuid4())),post="video-a",reply_id="our-reply")


def test_stale_comment_not_reusable_after_rebind(fresh):
    db,scope=fresh
    import tenant_zernio_inbox as inbox
    with db.cursor() as c:
        new=inbox.prepare_binding(c,A,CA,ACCOUNT,expected_incarnation=scope.incarnation)
        inbox.set_active(c,A,CA,new,active=True)
        scoped=replace(scope,incarnation=new)
        from tenant_linear_policy import TenantLinearError
        with pytest.raises(TenantLinearError,match="public_reply_target_unverified"):
            queue.enqueue(c,scoped,OWNER,**command(scoped),capability=ALLOW)
