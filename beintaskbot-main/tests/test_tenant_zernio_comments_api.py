"""Loopback HTTP against isolated PostgreSQL, with synthetic signed comment events."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from multidict import MultiDict

from test_tenant_support_inbox import database, db
from test_tenant_zernio_projection import A, B, CA, CB, ACCOUNT, fixture
from test_tenant_zernio_staff_access import setup
from test_tenant_zernio_comments import observe
from test_tenant_zernio_comment_recovery_store import bound
from test_tenant_zernio_comment_recovery_view import discover, roots, signed
from test_tenant_zernio_comment_read import ACCOUNT as RECOVERY_ACCOUNT, VIDEO, entry
from tenant_linear_policy import TenantLinearError
import tenant_zernio_comments_api as api
import tenant_zernio_comment_recovery_view as recovery_view
import tenant_zernio_inbox as inbox


ORIGIN = "https://crm.example"


def config(ep):
    return {
        "ZERNIO_TIKTOK_WEBHOOK_ENABLED": "1",
        "ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID": "ab" * 32,
        "ZERNIO_TIKTOK_WEBHOOK_SECRET": "synthetic-webhook-secret" * 2,
        "ZERNIO_TIKTOK_TENANT_ID": A,
        "ZERNIO_TIKTOK_SOURCE_ID": CA,
        "ZERNIO_TIKTOK_INCARNATION": ep,
        "ZERNIO_TIKTOK_ACCOUNT_ID": ACCOUNT,
    }


def test_worker_route_does_not_exist_without_both_flags():
    env = config("00000000-0000-4000-9000-000000000001")
    make = lambda: api.worker_route(member=None, canonical_origin=ORIGIN, env=env)
    assert make() is None
    env[api.ENABLED] = "1"
    env["ZERNIO_TIKTOK_WEBHOOK_ENABLED"] = "0"
    assert make() is None
    env["ZERNIO_TIKTOK_WEBHOOK_ENABLED"] = "1"
    env["ZERNIO_TIKTOK_ACCOUNT_ID"] = ""
    assert make() is None


def test_exact_owner_scope_only_with_observed_partial_coverage(db, monkeypatch):
    monkeypatch.delenv("TIKTOK_PILOT_ENABLED", raising=False)
    owner = {"tenant_id": A, "telegram_id": 11, "role": "owner",
             "active": True, "tenant_status": "active"}
    access = [owner]
    member_calls = []

    def member(request, *, owner_only):
        assert owner_only is False
        case = request.headers.get("X-Synthetic-Case")
        member_calls.append(case)
        if case == "anonymous":
            raise TenantLinearError("Private auth text", 401)
        if case == "staff":
            return {**owner, "telegram_id":12, "role":"employee"}
        if case == "foreign":
            return {**owner, "tenant_id": B}
        return owner

    def read_access(cur, tenant, actor, *, lock):
        assert (tenant, actor, lock) == (A, 11, True)
        return access[0]

    monkeypatch.setattr("tenant_scoped_access_store.read_access_profile", read_access)
    with db.cursor() as cur:
        ep = fixture(cur)
        inbox.set_active(cur, A, CA, ep, active=True)
        observe(cur, ep, 1, "video-a")
        observe(cur, ep, 2, "video-a", parent="comment-1", own=True)
        observe(cur, ep, 3, "video-a", ad=True)
        observe(cur, ep, 4, "video-b")
        inbox.prepare_binding(cur, B, CB, "foreign-synthetic-account")
        cur.execute("""INSERT INTO saas_zernio_tiktok_posts
            (tenant_id,source_id,account_id,platform_post_id,first_seen_at)
            VALUES(%s::uuid,%s::uuid,%s,'foreign-video',CURRENT_TIMESTAMP)""", (B, CB, "foreign-synthetic-account"))
    db.commit()
    # Even an early recovery-view flag must keep the old API shape and
    # pagination if its migration was not applied.
    env = {**config(ep), api.ENABLED:"1", recovery_view.FLAG:"1"}
    route = api.worker_route(member=member, canonical_origin=ORIGIN, env=env, connection=lambda:db)
    assert route[:2] == ("GET", api.COMMENTS_ENDPOINT)
    _, url, handle = route
    app = web.Application()
    app.router.add_route("*",url,handle)
    base = {"expected_tenant_id":A, "expected_user_id":"11", "channel_id":CA}

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            for method, query, headers, status in (
                ("POST", base, {}, 405),
                ("GET", base, {"Origin":"https://other.example"}, 403),
                ("GET", base, {"Sec-Fetch-Site":"same-site"}, 403),
                ("GET", {**base,"limit":"51"}, {}, 400),
                ("GET", {**base,"post":"video-a"}, {}, 400),
                ("GET", {**base,"account":ACCOUNT}, {}, 400),
                ("GET", MultiDict([*base.items(),("channel_id",CB)]), {}, 400),
                ("GET", {**base,"before":'{"at":"a","at":"b","id":"a","revision":"'+ "a"*64 +'"}'}, {}, 400),
            ):
                result=await client.request(method,url,params=query,headers=headers)
                assert result.status == status
            assert not member_calls
            for query, headers, status in (
                (base, {"X-Synthetic-Case":"anonymous"}, 401),
                ({**base,"expected_user_id":"12"}, {"X-Synthetic-Case":"staff"}, 404),
                ({**base,"expected_tenant_id":B}, {"X-Synthetic-Case":"foreign"}, 404),
                ({**base,"channel_id":CB}, {}, 404),
                ({**base,"expected_user_id":"12"}, {}, 409),
            ):
                result=await client.get(url,params=query,headers=headers)
                assert result.status == status
                assert "Private" not in await result.text()

            first = await client.get(url, params={**base,"limit":"1"})
            assert first.status == 200 and first.headers["Cache-Control"] == "private, no-store"
            data=await first.json()
            assert data["coverage"] == "observed_only" and data["sync_complete"] is False
            assert data["read_only"] is True
            rest=await client.get(url, params={**base,"before":json.dumps(data["next_before"])})
            assert rest.status == 200
            by_post={r["video"]:r for r in [*data["posts"],*(await rest.json())["posts"]]}
            assert set(by_post) == {"video-a","video-b"}
            assert all("historical_only" not in row for row in by_post.values())
            revision=by_post["video-a"]["source_revision"]
            detail={**base,"post":"video-a","expected_source_revision":revision}
            response=await client.get(url,params={**detail,"limit":"1"})
            page=await response.json()
            assert response.status == 200 and [r["comment"] for r in page["comments"]] == ["comment-1"]
            response=await client.get(url,params={**detail,"after":json.dumps(page["next_after"])})
            tail=await response.json()
            assert response.status == 200 and [r["comment"] for r in tail["comments"]] == ["comment-3"]
            assert tail["comments"][0]["ad"] is True
            response=await client.get(url,params={**detail,"parent":"comment-1"})
            assert response.status == 200
            assert [r["comment"] for r in (await response.json())["comments"]] == ["comment-2"]
            for changed, status in (
                ({**detail,"expected_source_revision":by_post["video-b"]["source_revision"]},409),
                ({**detail,"post":"foreign-video"},404),
                ({**detail,"post":"video-b","expected_source_revision":by_post["video-b"]["source_revision"],"parent":"comment-1"},404),
                ({**detail,"parent":"comment-1","after":json.dumps(page["next_after"])},409),
            ):
                blocked=await client.get(url,params=changed)
                assert blocked.status == status
            access[0]={**owner,"active":False}
            blocked=await client.get(url,params=base)
            assert blocked.status == 404
            access[0]=owner
            with db.cursor() as cur:
                inbox.set_active(cur,A,CA,ep,active=False)
            db.commit()
            blocked=await client.get(url,params=detail)
            assert blocked.status == 404

    asyncio.run(exercise())


def test_recovery_get_selector_off_by_default_keeps_signed_path_and_opt_in_rechecks_permissions(bound,monkeypatch):
    db,scope=bound
    owner={"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
    discover(db,scope,"external",VIDEO)
    roots(db,scope,"external",entry("same",message="cached overlap"),entry("historic",message="cached comment"))
    signed(db,scope,VIDEO,"same")
    signed(db,scope,"signed-only-video","other",seq=2)
    env={**config(scope.incarnation),api.ENABLED:"1","ZERNIO_TIKTOK_ACCOUNT_ID":RECOVERY_ACCOUNT}
    verb,url,handle=api.worker_route(member=lambda request,**kw:owner,canonical_origin=ORIGIN,
                                     env=env,connection=lambda:db)
    assert verb=="GET"
    app=web.Application()
    app.router.add_route("*",url,handle)
    base={"expected_tenant_id":A,"expected_user_id":"11","channel_id":CA}

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            previous=await client.get(url,params={**base,"limit":"1"})
            assert previous.status==200
            prior=await previous.json()
            assert prior["next_before"] and "historical_only" not in prior["posts"][0]
            legacy=await client.get(url,params=base)
            assert legacy.status==200
            legacy_post=next(row for row in (await legacy.json())["posts"] if row["video"]==VIDEO)
            no_recovery=await client.get(url,params={**base,"post":VIDEO,
                                        "expected_source_revision":legacy_post["source_revision"]})
            assert [c["comment"] for c in (await no_recovery.json())["comments"]]==["same"]

            env[recovery_view.FLAG]="1"
            old=await client.get(url,params={**base,"before":json.dumps(prior["next_before"])})
            assert old.status==409
            result=await client.get(url,params=base)
            merged=await result.json()
            assert result.status==200 and merged["read_only"] and not merged["sync_complete"]
            assert len(merged["posts"])==2
            post_view=next(row for row in merged["posts"] if row["video"]==VIDEO)
            args={**base,"post":VIDEO,"expected_source_revision":post_view["source_revision"]}
            result=await client.get(url,params=args)
            assert result.status==200
            comments={row["comment"]:row for row in (await result.json())["comments"]}
            assert comments["same"]["text"]=="signed body"
            assert comments["historic"]["historical_only"] and not comments["historic"]["can_reply"]
            assert (await client.post(url,params=args)).status==405
            with monkeypatch.context() as mp:
                mp.setattr("tenant_scoped_access_store.read_access_profile",lambda *a,**k:{**owner,"active":False})
                blocked=await client.get(url,params=args)
                assert blocked.status==404 and "cached comment" not in await blocked.text()
            env[recovery_view.FLAG]="0"
            reset=await client.get(url,params=args)
            assert reset.status==409
            back=await client.get(url,params={**args,"expected_source_revision":legacy_post["source_revision"]})
            assert back.status==200 and [c["comment"] for c in (await back.json())["comments"]]==["same"]

    asyncio.run(exercise())


def test_staff_comments_follow_current_source_roster_and_reply_permissions(setup, monkeypatch):
    from tenant_tiktok_source import policy_key
    from tenant_zernio_public_reply import migrate
    from test_tenant_zernio_projection import consume, deliver, event

    db,receiver,_=setup
    video="7490000000000000001"
    number="7490000000000000002"
    with db.cursor() as cur:
        migrate(cur)
        payload=event("comment.received",seq=77,native=number,own=False)
        payload["comment"]["platformPostId"]=video
        payload["post"]["platformPostId"]=video
        assert deliver(cur,receiver.incarnation,payload)=="accepted"
        assert len(consume(cur,receiver.incarnation))==1
    db.commit()
    env={**config(receiver.incarnation),api.ENABLED:"1","ZERNIO_TIKTOK_PUBLIC_REPLY_ENABLED":"1"}
    from tenant_zernio_webhook import configured_receiver
    monkeypatch.setattr("tenant_zernio_public_reply_dispatch.approved_scope",configured_receiver)
    monkeypatch.setattr("tenant_zernio_permanent_retirement.is_permanently_retired",lambda *a:True)

    def member(request,*,owner_only):
        assert owner_only is False
        # The authoritative DB grants, not anything on this transport object,
        # decide whether the actor can see or answer the comments.
        return {"tenant_id":A,"telegram_id":int(request.headers["X-Actor"]),"active":True,
                "role":"admin","permissions":["dialogs"]}

    from tenant_zernio_trial_capability import configured_staff_capability
    eligible={"tenant_id":A,"telegram_id":31,"role":"operator","active":True}
    assert configured_staff_capability(eligible,env=env,connection=lambda:db)=={
        "source_id":CA,"dialogs":False,"comments":True,"staff_read":False}
    assert configured_staff_capability({**eligible,"telegram_id":35},env=env,connection=lambda:db) is None
    _,url,handle=api.worker_route(member=member,canonical_origin=ORIGIN,env=env,connection=lambda:db)
    app=web.Application()
    app.router.add_route("*",url,handle)

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def get(actor,**query):
                params={"expected_tenant_id":A,"expected_user_id":str(actor),"channel_id":CA,**query}
                return await client.get(url,params=params,headers={"X-Actor":str(actor)})
            permitted=await get(31)
            assert permitted.status==200
            [post]=(await permitted.json())["posts"]
            branch={"post":video,"expected_source_revision":post["source_revision"]}
            reply=await get(31,**branch)
            assert reply.status==200
            data=await reply.json()
            assert not data["read_only"] and len(data["comments"][0]["public_reply_revision"])==64
            view_only=await get(36,**branch)
            assert view_only.status==200
            data=await view_only.json()
            assert data["read_only"] and "public_reply_revision" not in data["comments"][0]
            # No Dialogues view; no production component request to the provider.
            assert (await get(35)).status==404
            assert (await get(31,channel_id=CB)).status==404

            # Recovery pages use the same staff access before any metadata read.
            from tenant_zernio_comment_recovery_store import migrate as migrate_history
            with db.cursor() as cur:
                migrate_history(cur)
            db.commit()
            env[recovery_view.FLAG]="1"
            recovered=await get(36)
            assert recovered.status==200
            [post]=(await recovered.json())["posts"]
            assert post["video"]==video
            branch["expected_source_revision"]=post["source_revision"]
            assert (await get(36,**branch)).status==200

            with db.cursor() as cur:
                cur.execute("UPDATE saas_tenant_workflow_policies SET value=%s::jsonb WHERE tenant_id=%s AND policy_key=%s",
                            (json.dumps({"employee_ids":[36]}),A,policy_key(CA)))
            db.commit()
            # Fresh list and formerly valid exact branch both fail after roster removal.
            assert (await get(31)).status==404
            assert (await get(31,**branch)).status==404
            assert (await get(36,**branch)).status==200

    asyncio.run(exercise())
