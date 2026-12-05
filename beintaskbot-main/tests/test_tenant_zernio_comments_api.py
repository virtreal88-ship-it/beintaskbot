"""Loopback HTTP against isolated PostgreSQL, with synthetic signed comment events."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from multidict import MultiDict

from test_tenant_support_inbox import database, db
from test_tenant_zernio_projection import A, B, CA, CB, ACCOUNT, fixture
from test_tenant_zernio_comments import observe
from tenant_linear_policy import TenantLinearError
import tenant_zernio_comments_api as api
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
        assert owner_only
        case = request.headers.get("X-Synthetic-Case")
        member_calls.append(case)
        if case == "anonymous":
            raise TenantLinearError("Private auth text", 401)
        if case == "staff":
            return {**owner, "role": "employee"}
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
    env = {**config(ep), api.ENABLED: "1"}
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
                (base, {"X-Synthetic-Case":"staff"}, 404),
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
