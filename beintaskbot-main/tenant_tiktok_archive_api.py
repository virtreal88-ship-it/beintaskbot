"""Explicit read-only TikTok archive HTTP adapter. Not registered by this module."""
from functools import partial
import json
import math
import os
import re
from uuid import UUID

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_dialog_read_access import enabled_providers
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import session_io,with_capacity_response

ARCHIVE_ENDPOINT = "/api/platform/integrations/tiktok/archive"
HEADERS = {"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
           "Cross-Origin-Resource-Policy":"same-origin"}
REVISION = re.compile(r"[a-f0-9]{64}")
POSITION = re.compile(r"-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,16})?")
BASE = frozenset(("expected_tenant_id","expected_user_id","inbox","channel_id"))


def enabled(profile,source):
    """Each tenant/source must be explicitly enabled; the default is no archive."""
    from tenant_tiktok_source import source_access,source_for
    try:
        tenant = str(UUID(str(profile["tenant_id"])))
        if str(UUID(str(source))) != source or source_for(tenant) != source:
            return False
    except (TypeError,ValueError,KeyError):
        return False
    entries={entry.strip() for entry in os.getenv("TIKTOK_ARCHIVE_READ_ROUTES","").split(",")}
    return f"{tenant}:{source}" in entries and source_access(profile)


def _position(value):
    if value is None:
        return None
    if not POSITION.fullmatch(value):
        raise TenantLinearError("invalid_request",400)
    result = float(value) if "." in value else int(value)
    if not math.isfinite(result) or not -2**53 < result < 2**53:
        raise TenantLinearError("invalid_request",400)
    return result


def command(query):
    """Parse only the archive's exact route shapes; no caller-supplied ordinal."""
    if len(query) != len(set(query)) or not BASE <= set(query) or query["inbox"]!="1":
        raise TenantLinearError("invalid_request",400)
    parts=set(query)-BASE
    if parts=={"thread","proof"} and query["proof"]=="1":
        return "proof",query["thread"],{}
    authorization={"expected_route_revision","expected_archive_scope"}
    if parts=={"avatar"}|authorization:
        kind, thread, params = "media",query["avatar"],{"avatar":True}
    elif parts=={"thread","media"}|authorization:
        kind, thread, params = "media",query["thread"],{"message":query["media"]}
    elif ({"thread"}|authorization <= parts <=
          {"thread","before","after","limit"}|authorization
          and not {"before","after"} <= parts):
        limit=query.get("limit","50")
        if not re.fullmatch(r"[1-9][0-9]{0,2}",limit) or int(limit)>100:
            raise TenantLinearError("invalid_request",400)
        kind,thread,params="history",query["thread"],dict(limit=int(limit),
            before=_position(query.get("before")),after=_position(query.get("after")))
    else:
        raise TenantLinearError("invalid_request",400)
    expected=query["expected_route_revision"]
    scope=query["expected_archive_scope"]
    if not REVISION.fullmatch(expected) or not REVISION.fullmatch(scope):
        raise TenantLinearError("invalid_request",400)
    return kind,thread,{**params,"expected_revision":expected,"expected_scope":scope}


def operation(profile,route,kind,kwargs):
    from tenant_platform_core import _connect
    from tenant_tiktok_archive_read import history,media,proof
    reader={"proof":proof,"history":history,"media":media}[kind]
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("SET LOCAL statement_timeout='5s'")
        if not enabled(profile,route["channel_id"]):
            raise TenantLinearError("archive_unavailable",404)
        return reader(cur,profile,route,**kwargs)


def handler(member,canonical_origin):
    def error(code,status):
        return web.json_response({"error":code},status=status,headers=HEADERS)

    @with_capacity_response
    async def handle(request):
        if request.method!="GET":
            return error("method_not_allowed",405)
        # Keep bearer/cookie-backed fixture endpoints same-origin. Ordinary
        # same-origin GET requests need not include an Origin header.
        origin=request.headers.get("Origin")
        if ((origin and origin.rstrip("/")!=canonical_origin.rstrip("/"))
            or request.headers.get("Sec-Fetch-Site")=="cross-site"):
            return error("archive_unavailable",403)
        try:
            query=request.query
            kind,thread,kwargs=command(query)
            profile=await session_io.run(member,request,owner_only=False)
            if not enabled(profile,query["channel_id"]):
                return error("archive_unavailable",404)
            _expected(query,profile)
            if kind=="proof" and "tiktok" not in enabled_providers(profile):
                return error("read_access_disabled",409)
            route={"provider":"tiktok","channel_id":query["channel_id"],"conversation_id":thread,"lead_id":0}
            result=await session_io.run(partial(operation,profile,route,kind,kwargs))
            if kind=="media":
                mime,content=result
                return web.Response(body=content,content_type=mime,headers=HEADERS)
            if kind=="proof":
                rev=result["source_revision"]
                result={"scope":result["archive_scope"],"route_revision":rev,
                        "read_window_ms":15000,"archive":True}
            body=json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
            if len(body)>4*1024*1024:
                return error("archive_response_too_large",413)
            return web.Response(body=body,content_type="application/json",headers=HEADERS)
        except TenantLinearError as failure:
            # Keep these exact transition reasons; do not surface raw SQL or
            # profile-error details in a message/archive response.
            allowed={"external_route_changed","dialog_unavailable","invalid_request","archive_media_integrity_failed"}
            code=str(failure) if str(failure) in allowed else "archive_unavailable"
            return error(code,failure.status)
        except (ValueError,TypeError,KeyError):
            return error("invalid_request",400)
        except PostgresError:
            return error("archive_unavailable",503)
    return handle
