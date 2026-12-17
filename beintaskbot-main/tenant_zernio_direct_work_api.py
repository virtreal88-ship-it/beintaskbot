"""Exact TikTok Direct work actions; never grant sending."""
from functools import partial
import hmac
import json
import os
import re

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _id,_rev
from tenant_zernio_direct_work import allowed_actions, enabled, ready, transition
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io,with_capacity_response

ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/work"
FIELDS = {"expected_tenant_id","expected_user_id","channel_id","thread",
          "expected_source_revision","expected_work_revision","action"}


def _object(pairs):
    d=dict(pairs)
    if len(d)!=len(pairs):
        raise ValueError("duplicate")
    return d


def _update(connection,profile,cfg,payload,*,staff_enabled=False,reopen_env=None,native_guard=None):
    thread=_id(payload["thread"])
    revision=payload["expected_source_revision"]
    bound=(cfg.tenant_id,cfg.source_id,cfg.account_id)
    if not isinstance(revision,str) or not re.fullmatch("[a-f0-9]{64}",revision):
        raise TenantLinearError("invalid_request",400)
    if not hmac.compare_digest(revision,_rev(bound,cfg.incarnation,thread)):
        raise TenantLinearError("external_route_changed",409)
    with connection() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1000ms'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        if native_guard is not None:
            native_guard(cur)
        if not ready(cur):
            raise TenantLinearError("unavailable",503)
        if staff_enabled and (profile.get("role")!="owner" or payload["action"]=="start"):
            from tenant_zernio_staff_access import apply_work, principal
            subject=principal(cur,profile,cfg.source_id,cfg.account_id,cfg.incarnation,receiver=cfg)
            reopen=None
            if payload["action"]=="start" and reopen_env is not None:
                from tenant_zernio_staff_reply import can_reopen
                reopen=lambda c,a,t,row:can_reopen(c,a,cfg,t,row,reopen_env)
            result=apply_work(cur,subject,thread,expected_revision=revision,action=payload["action"],
                              expected_work_revision=payload["expected_work_revision"],reopen=reopen)
            if reopen_env is not None:
                from tenant_zernio_review_state import freeze
                freeze(cur,cfg,thread,reopen_env)
            return {**result,"staff_work":True,"can_reply":False}
        result=transition(cur,profile,cfg,thread,payload["action"],payload["expected_work_revision"])
        if reopen_env is not None:
            from tenant_zernio_review_state import freeze
            freeze(cur,cfg,thread,reopen_env)
        return {"work":result,"work_actions":allowed_actions(result,profile["telegram_id"]),"can_reply":False}


def worker_route(*,member,canonical_origin,env=None,connection=None):
    env=os.environ if env is None else env
    if not enabled(env) or (cfg:=configured_receiver(env)) is None:
        return None
    from tenant_zernio_staff_access import work_enabled
    staff_enabled=work_enabled(env)
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect

    def reply(data,status=200):
        return web.json_response(data,status=status,headers={"Cache-Control":"private, no-store",
                                 "X-Content-Type-Options":"nosniff","Cross-Origin-Resource-Policy":"same-origin"})

    @with_capacity_response
    async def handler(request):
        if request.method!="POST":
            return reply({"error":"method_not_allowed"},405)
        if request.headers.get("Origin","").rstrip("/")!=canonical_origin.rstrip("/") or request.headers.get("Sec-Fetch-Site")=="cross-site":
            return reply({"error":"unavailable"},403)
        if request.content_type!="application/json" or request.query_string:
            return reply({"error":"invalid_request"},400)
        try:
            profile=await session_io.run(member,request,owner_only=not staff_enabled)
            if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=cfg.tenant_id:
                return reply({"error":"unavailable"},404)
            body=bytearray()
            async for chunk in request.content.iter_chunked(1024):
                body.extend(chunk)
                if len(body)>4096:
                    return reply({"error":"invalid_request"},400)
            args=json.loads(body,object_pairs_hook=_object)
            if type(args) is not dict or args.keys()!=FIELDS:
                return reply({"error":"invalid_request"},400)
            if args["action"] not in ("accept", "close") and not (
                    args["action"]=="start" and staff_enabled and env.get("ZERNIO_TIKTOK_STAFF_REPLY_ENABLED")=="1"
                    and (profile.get("role")!="owner" or env.get("ZERNIO_TIKTOK_OWNER_REPLY_ENABLED")=="1")):
                return reply({"error":"invalid_request"},400)
            _expected(args,profile)
            if args["channel_id"]!=cfg.source_id:
                return reply({"error":"unavailable"},404)
            result=await session_io.run(partial(_update,connection,profile,cfg,args,staff_enabled=staff_enabled,reopen_env=env))
            return reply(result)
        except TenantLinearError as exc:
            code=str(exc)
            allowed={"work_revision_changed","work_transition_unavailable","external_route_changed"}
            # Stable domain errors allow a client to re-read stale state.
            return reply({"error":code if code in allowed else "invalid_request" if exc.status==400 else "unavailable"},exc.status)
        except (ValueError,TypeError,KeyError,RecursionError):
            return reply({"error":"invalid_request"},400)
        except PostgresError:
            return reply({"error":"unavailable"},503)

    return ("POST",ENDPOINT,handler)
