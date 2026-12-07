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
        assert not owner_only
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
                ({**same,"X-Synthetic-Case":"staff"}, {**payload,"expected_user_id":"12"},404),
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


@pytest.mark.parametrize("behavior",["confirmed","timeout","wrong_author","wrong_account","own","no_reply"])
def test_production_entry_proves_native_target_and_never_repeats_provider_post(fresh,monkeypatch,behavior):
    from test_tenant_zernio_client import Response
    from test_tenant_zernio_projection import consume,deliver,event
    from tenant_zernio_public_reply_dispatch import APPROVAL, OPS_FLAG, WRITE_KEY, approval_fingerprint
    db,scope=fresh
    env={**config(scope.incarnation),comments.ENABLED:"1",queue.ENABLED:"1",OPS_FLAG:"1",
         WRITE_KEY:"synthetic-comment-write-key"}
    member=lambda request,**kwargs:OWNER
    assert api.production_route(member=member,canonical_origin=ORIGIN,env=env) is None
    env[APPROVAL]=approval_fingerprint(queue.runtime(env),env[WRITE_KEY])
    assert api.production_route(member=member,canonical_origin=ORIGIN,env={**env,WRITE_KEY:"different-key-fixture"}) is None
    monkeypatch.setattr("tenant_zernio_permanent_retirement.is_permanently_retired",lambda *_:True)
    post,native="1234567","2345678"
    value=event("comment.received",seq=99,native=native,own=None)
    value["post"]["platformPostId"]=value["comment"]["platformPostId"]=post
    with db.cursor() as cur:
        deliver(cur,scope.incarnation,value)
        consume(cur,scope.incarnation)
    db.commit()
    calls=[]

    class Provider:
        def request(self,method,url,**kwargs):
            assert url.endswith("/inbox/comments/"+post)
            if method=="GET":
                assert kwargs["params"]["accountId"]==ACCOUNT
                result={"meta":{"accountId":"wrong" if behavior=="wrong_account" else ACCOUNT,
                                "postId":post,"platform":"tiktok"},"comments":[
                    {"platform":"tiktok","id":native,"parentId":None,"canReply":behavior!="no_reply",
                     "canDelete":behavior=="own","from":{"id":"wrong" if behavior=="wrong_author" else "native-author",
                                                        "isOwner":behavior=="own"}}]}
                return Response(body=json.dumps(result).encode())
            assert method=="POST" and kwargs["json"]["commentId"]==native
            calls.append(kwargs["headers"]["Idempotency-Key"])
            if behavior=="timeout":
                raise TimeoutError()
            return Response(body=b'{"success":true,"data":{"commentId":"9991234","isReply":true}}')

    route=api.production_route(member=member,canonical_origin=ORIGIN,env=env,connection=lambda:db,session=Provider())
    app=web.Application()
    app.router.add_route(*route)
    app.router.add_route(*comments.worker_route(member=member,canonical_origin=ORIGIN,env=env,connection=lambda:db))
    ctx={"channel_id":CA,"expected_tenant_id":A,"expected_user_id":"11"}

    async def run():
        async with TestClient(TestServer(app)) as client:
            postrev=queue._revision((A,CA,ACCOUNT),scope.incarnation,"post",post)
            read=await client.get(comments.COMMENTS_ENDPOINT,params={**ctx,"post":post,"expected_source_revision":postrev})
            assert read.status==200
            view=await read.json()
            assert view["read_only"] is False
            revision=view["comments"][0]["public_reply_revision"]
            cmd=command(scope,post,native)
            assert revision==cmd.pop("expected_revision")
            payload={**ctx,**cmd,"expected_source_revision":revision}
            expected=behavior if behavior=="confirmed" else "unknown"
            for _ in range(2):
                result=await client.post(api.ENDPOINT,headers={"Origin":ORIGIN},json=payload)
                if behavior in {"confirmed","timeout"}:
                    assert result.status==200
                    assert (await result.json())["state"]==expected
                else:
                    assert result.status==404
                    assert (await result.json())["error"]=="public_reply_target_unverified"
            if behavior=="timeout":
                result=await client.post(api.ENDPOINT,headers={"Origin":ORIGIN},json={**payload,"request_id":str(uuid4())})
                assert result.status==409
        assert len(calls)==(1 if behavior in {"confirmed","timeout"} else 0)

    asyncio.run(run())


# The established TikTok CI job collects the focused Direct task tests too.
from test_tenant_zernio_task_origin import (  # noqa: E402,F401
    setup, test_exact_generation_and_live_work_claim,
    test_creates_one_task_and_links_exact_chat_without_gateway,
    test_revoked_or_missing_company_does_not_fall_back_to_another_company,
    test_operator_active_company_reuses_verified_identity_without_native_fk,
)


def test_reply_http_for_assigned_operator_not_viewer_or_outsider(staff_setup):
    from test_tenant_zernio_comments import observe
    db,scope,_=staff_setup
    with db.cursor() as cur:
        observe(cur,scope.incarnation,90,"public-video",own=False)
        queue.migrate(cur)
    db.commit()
    actor=[31]
    def member(request,*,owner_only):
        assert not owner_only
        return {"tenant_id":A,"telegram_id":actor[0],"role":"operator","active":True}
    env={**config(scope.incarnation),comments.ENABLED:"1",queue.ENABLED:"1"}
    route=api.worker_route(member=member,canonical_origin=ORIGIN,env=env,connection=lambda:db,capability=ALLOW)
    app=web.Application()
    app.router.add_route(*route)
    cmd=command(scope,"public-video","comment-90")
    cmd["expected_source_revision"]=cmd.pop("expected_revision")
    payload={**cmd,"channel_id":CA,"expected_tenant_id":A}
    async def run():
        async with TestClient(TestServer(app)) as client:
            for who,status in ((36,404),(35,404),(31,202),(31,202)):
                actor[0]=who
                result=await client.post(api.ENDPOINT,headers={"Origin":ORIGIN},
                                         json={**payload,"expected_user_id":str(who)})
                assert result.status==status
                if status==202:
                    assert (await result.json())["state"]=="queued"
    asyncio.run(run())
    with db.cursor() as cur:
        cur.execute("SELECT actor,state FROM saas_zernio_tiktok_public_replies")
        assert cur.fetchall()==[{"actor":31,"state":"queued"}]


from test_tenant_zernio_staff_access import setup as staff_setup
