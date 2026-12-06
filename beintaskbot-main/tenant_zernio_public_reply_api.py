"""Opt-in one-shot public reply for the bound company owner.

Registration requires an exact trusted provider capability verifier and
deployment-specific guarded dispatcher; an accepted request is not a send.
"""
import json
from time import monotonic

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_comments_api import ENABLED as READ_ENABLED, HEADERS, _REV, _uuid
from tenant_zernio_dialog_read import _id
import tenant_zernio_public_reply as queue
from worker_crm_capacity import session_io, with_capacity_response

ENDPOINT = "/api/platform/integrations/tiktok/zernio/comments/reply"
MAX_BODY = 6144
FIELDS = {"expected_tenant_id", "expected_user_id", "channel_id", "request_id",
          "post", "comment", "expected_source_revision", "text"}
VISIBLE_ERRORS = {"invalid_request", "invalid_comment_request", "invalid_comment_reply",
                  "external_route_changed", "public_reply_request_conflict",
                  "public_reply_already_in_progress", "public_reply_target_unverified",
                  "public_reply_capability_unverified"}


def _invalid():
    raise TenantLinearError("invalid_request",400)


def _object(pairs):
    data=dict(pairs)
    if len(data)!=len(pairs):
        _invalid()
    return data


async def _payload(request):
    if (request.content_type!="application/json" or
            request.content_length is not None and request.content_length>MAX_BODY):
        _invalid()
    raw=bytearray()
    async for part in request.content.iter_chunked(2048):
        raw.extend(part)
        if len(raw)>MAX_BODY:
            _invalid()
    try:
        data=json.loads(raw,object_pairs_hook=_object)
    except (ValueError,UnicodeDecodeError,RecursionError):
        _invalid()
    if not isinstance(data,dict) or set(data)!=FIELDS or any(type(v) is not str for v in data.values()):
        _invalid()
    try:
        data["text"].encode("utf-8")
    except UnicodeEncodeError:
        _invalid()
    _uuid(data["expected_tenant_id"])
    _uuid(data["channel_id"])
    queue._request(data["request_id"])
    _id(data["post"])
    _id(data["comment"])
    if not _REV.fullmatch(data["expected_source_revision"]):
        _invalid()
    return data


def worker_route(*,member,canonical_origin,env=None,connection=None,capability=None,deliver=None,verify=None):
    import os
    env=os.environ if env is None else env
    scope=queue.runtime(env)
    if scope is None or env.get(READ_ENABLED)!="1" or not canonical_origin or not callable(capability):
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect

    def begin_target(profile,data):
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            key,inc,current,hit=queue.inspect_target(cur,scope,profile,data["post"],data["comment"],
                                                    data["expected_source_revision"])
            if not capability(cur,current,*key,inc,data["post"],data["comment"],hit["author_id"],hit["first_event_id"]):
                raise TenantLinearError("public_reply_capability_unverified",409)
            return dict(hit)

    def submit(profile,data,ownership):
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            return queue.enqueue(cur,scope,profile,request_id=data["request_id"],post=data["post"],
                                 comment=data["comment"],expected_revision=data["expected_source_revision"],
                                 text=data["text"],capability=capability,ownership=ownership)

    def response(value,status):
        return web.json_response(value,status=status,headers=HEADERS)

    @with_capacity_response
    async def handle(request):
        if request.method!="POST":
            return response({"error":"method_not_allowed"},405)
        origin=request.headers.get("Origin","")
        if (not origin or origin.rstrip("/")!=canonical_origin.rstrip("/")
                or request.headers.get("Sec-Fetch-Site") in {"cross-site","same-site"}):
            return response({"error":"comments_unavailable"},403)
        try:
            if request.query_string:
                _invalid()
            data=await _payload(request)
            profile=await session_io.run(member,request,owner_only=True)
            if (not profile or profile.get("role")!="owner" or profile.get("active") is False
                    or str(profile.get("tenant_id"))!=scope.tenant_id or data["channel_id"]!=scope.source_id):
                return response({"error":"comments_unavailable"},404)
            _expected(data,profile)
            ownership=None
            if verify is not None:
                hit=await session_io.run(begin_target,profile,data)
                if not await verify(data["post"],data["comment"],hit):
                    raise TenantLinearError("public_reply_target_unverified",404)
                verified_at=monotonic()
                def ownership(post,comment,current):
                    return (monotonic()-verified_at <= 10 and
                            (post,comment)==(data["post"],data["comment"]) and current==hit)
            state=await session_io.run(submit,profile,data,ownership)
            if deliver is not None and state == "queued":
                try:
                    state=await deliver(data["request_id"],ownership)
                except (PostgresError,TenantLinearError):
                    state="unknown"
                if state not in {"confirmed","unknown"}:
                    # A parallel identical request may already own the permit.
                    # Never advertise permission to issue a fresh request.
                    state="unknown"
            if state=="submitted":
                state="unknown"
            return response({"request_id":data["request_id"],"state":state},202 if state=="queued" else 200)
        except TenantLinearError as exc:
            code=str(exc)
            if code not in VISIBLE_ERRORS:
                code="route_context_changed" if exc.status==409 else "comments_unavailable"
            return response({"error":code},exc.status)
        except PostgresError:
            return response({"error":"comments_unavailable"},503)
    return "POST",ENDPOINT,handle


def production_route(*,member,canonical_origin,env=None,connection=None,session=None):
    """Mount only when the reviewed scope and dedicated key match the deployment."""
    import os
    from tenant_zernio_public_reply_dispatch import approved_scope, capability_for, dispatch, verify_target
    env=os.environ if env is None else env
    scope=approved_scope(env)
    if scope is None:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect
    if session is None:
        from tenant_zernio_staff_send_pilot import ScopedSession
        session=ScopedSession()
    capability=capability_for(scope,env)

    async def verify(post,comment,target):
        return await verify_target(scope,post=post,comment=comment,target=target,env=env,session=session)

    async def deliver(request_id,ownership):
        return await dispatch(scope,request_id,connection=connection,capability=capability,
                              session=session,env=env,ownership=ownership)
    return worker_route(member=member,canonical_origin=canonical_origin,env=env,connection=connection,
                        capability=capability,deliver=deliver,verify=verify)
