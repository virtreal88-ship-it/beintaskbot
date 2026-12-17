"""Opt-in reads of locally observed TikTok comments for the bound TikTok source roster."""
import json
import os
import re
from uuid import UUID

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_comments import _revision, comments, posts
from tenant_zernio_comment_access import can_reply, principal
import tenant_zernio_comment_recovery_view as recovery_view
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io, with_capacity_response

COMMENTS_ENDPOINT = "/api/platform/integrations/tiktok/zernio/comments"
ENABLED = "ZERNIO_TIKTOK_COMMENTS_READ_ENABLED"
HEADERS = {"Cache-Control": "private, no-store",
           "Cross-Origin-Resource-Policy": "same-origin",
           "X-Content-Type-Options": "nosniff"}
_SCOPE = frozenset(("expected_tenant_id", "expected_user_id", "channel_id"))
_REV = re.compile(r"[a-f0-9]{64}")


def _invalid():
    raise TenantLinearError("invalid_request", 400)


def _uuid(value):
    try:
        if str(UUID(value)) == value:
            return value
    except (TypeError, ValueError, AttributeError):
        pass
    _invalid()


def _cursor(value):
    if value is None:
        return None
    if len(value) > 1024:
        return _invalid()

    def object_(pairs):
        if len(pairs) != len({key for key, _ in pairs}):
            return _invalid()
        return dict(pairs)

    try:
        cursor = json.loads(value, object_pairs_hook=object_)
    except (ValueError, RecursionError):
        return _invalid()
    if (not isinstance(cursor, dict) or set(cursor) != {"at", "id", "revision"}
            or not all(isinstance(val, str) and 0 < len(val) <= 256 for val in cursor.values())
            or not _REV.fullmatch(cursor["revision"])):
        return _invalid()
    return cursor


def _operation(query):
    keys=set(query)
    if len(query) != len(keys) or not _SCOPE <= keys:
        return _invalid()
    _uuid(query["expected_tenant_id"])
    _uuid(query["channel_id"])
    user=query["expected_user_id"]
    if not re.fullmatch(r"[1-9][0-9]{0,18}", user) or int(user) >= 2**63:
        return _invalid()
    fields=keys-_SCOPE
    listing = "post" not in fields
    default = 30 if listing else 40
    limit=query.get("limit", str(default))
    if not re.fullmatch(r"[1-9][0-9]?", limit) or int(limit) > 50:
        return _invalid()
    if listing:
        if not fields <= {"before", "limit"}:
            return _invalid()
        return posts, {"before":_cursor(query.get("before")), "limit":int(limit)}
    required={"post", "expected_source_revision"}
    if not required <= fields <= required | {"parent", "after", "limit"}:
        return _invalid()
    rev=query["expected_source_revision"]
    if not _REV.fullmatch(rev):
        return _invalid()
    return comments, {"post":query["post"],"parent":query.get("parent"),
                      "after":_cursor(query.get("after")), "limit":int(limit), "expected_revision":rev}


def read_authorized(cur, profile, scope, reader, kwargs, env):
    """Shared current-source ACL and recovery selection for browser and native reads."""
    # Independent default-off flag. Before activation apply the
    # recovery migration, validate provider shapes and observe recovery
    # and query cost. This GET never fetches provider data or migrates.
    # Without the table, keep the current signed-only response/cursors.
    subject = None
    if profile.get("role") != "owner":
        subject = principal(cur,profile,scope)
    selected = reader
    options = {}
    history = recovery_view.enabled(env) and recovery_view.ready(cur)
    if history:
        selected = recovery_view.posts if reader is posts else recovery_view.comments
        options["allow_history"] = True
        if subject is not None:
            options["authorize_key"] = lambda *_: subject.route
    elif subject is not None:
        options["context"] = lambda *_,**__: (subject.route[:3], subject.incarnation, {"role":profile["role"]})
        # Public comments belong to the assigned source, not a Direct claim.
        options["authorize"] = lambda _cur,_current,tenant,source,account,inc,*_: (
            (tenant,source,account,inc)==subject.route)
    result = selected(cur, profile, scope.source_id, scope.account_id, scope.incarnation,
                      fresh_scope=scope, **options, **kwargs)
    return result, subject


def worker_route(*, member, canonical_origin, env=None, connection=None):
    env = os.environ if env is None else env
    scope = configured_receiver(env)
    if env.get(ENABLED) != "1" or scope is None or not canonical_origin:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection = _connect

    def error(code, status):
        return web.json_response({"error": code}, status=status, headers=HEADERS)

    def read(profile, reader, kwargs):
        with connection() as conn, conn.cursor() as cur:
            # Keep fresh profile/binding share locks for this request only.
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            result, subject = read_authorized(cur, profile, scope, reader, kwargs, env)
            if (reader is comments and (subject is None or can_reply(subject))
                    and env.get("ZERNIO_TIKTOK_PUBLIC_REPLY_ENABLED")=="1"):
                from tenant_zernio_public_reply_dispatch import approved_scope
                from tenant_zernio_permanent_retirement import is_permanently_retired
                if approved_scope(env)==scope and is_permanently_retired(cur,(*scope.scope,scope.account_id)):
                    cur.execute("SELECT to_regclass('saas_zernio_tiktok_public_replies') IS NOT NULL AS ready")
                    if cur.fetchone()["ready"]:
                        post=result["video"]
                        for row in result["comments"]:
                            if (row.get("own") is not True and row.get("ad") is False and
                                row.get("historical_only") is not True and re.fullmatch(r"[1-9][0-9]{0,24}",post)
                                and re.fullmatch(r"[1-9][0-9]{0,24}",row["comment"])):
                                row["public_reply_revision"]=_revision(
                                    (scope.tenant_id,scope.source_id,scope.account_id),scope.incarnation,
                                    "comment",post,row["comment"])
            return result

    @with_capacity_response
    async def handle(request):
        if request.method != "GET":
            return error("method_not_allowed", 405)
        origin=request.headers.get("Origin")
        if ((origin and origin.rstrip("/") != canonical_origin.rstrip("/"))
                or request.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"}):
            return error("comments_unavailable", 403)
        try:
            if len(request.query_string) > 3072:
                return error("invalid_request", 400)
            query=request.query
            reader, kwargs = _operation(query)
            profile = await session_io.run(member, request, owner_only=False)
            if (not profile or profile.get("active") is False
                    or str(profile.get("tenant_id")) != scope.tenant_id
                    or query["channel_id"] != scope.source_id):
                return error("comments_unavailable", 404)
            _expected(query, profile)
            result = await session_io.run(read, profile, reader, kwargs)
            body = json.dumps({**result,"read_only":not any(row.get("public_reply_revision") for row in result.get("comments",()))}, ensure_ascii=False, allow_nan=False, separators=(",",":")).encode()
            if len(body) > 1024 * 1024:
                return error("comments_response_too_large", 413)
            return web.Response(body=body, content_type="application/json", headers=HEADERS)
        except TenantLinearError as failure:
            code = str(failure)
            if code not in {"invalid_request", "invalid_shadow_page", "external_route_changed"}:
                code = "route_context_changed" if failure.status == 409 else "comments_unavailable"
            return error(code, failure.status)
        except PostgresError:
            return error("comments_unavailable", 503)
    return "GET", COMMENTS_ENDPOINT, handle
