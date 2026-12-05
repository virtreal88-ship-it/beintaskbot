"""Owner pilot work actions only; never claims a right to send."""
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


def _update(connection,profile,cfg,payload):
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
        if not ready(cur):
            raise TenantLinearError("unavailable",503)
        return transition(cur,profile,cfg,thread,payload["action"],payload["expected_work_revision"])


def worker_route(*,member,canonical_origin,env=None,connection=None):
    env=os.environ if env is None else env
    if not enabled(env) or (cfg:=configured_receiver(env)) is None:
        return None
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
            profile=await session_io.run(member,request,owner_only=True)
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
            if args["action"] not in ("accept", "close"):
                return reply({"error":"invalid_request"},400)
            _expected(args,profile)
            if args["channel_id"]!=cfg.source_id:
                return reply({"error":"unavailable"},404)
            result=await session_io.run(partial(_update,connection,profile,cfg,args))
            return reply({"work":result,"work_actions":allowed_actions(result,profile["telegram_id"]),"can_reply":False})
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
