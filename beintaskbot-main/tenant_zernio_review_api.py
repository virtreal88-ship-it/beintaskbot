
"""On-view review-only drafting on newly authorized TikTok inbound messages."""
import hashlib
import hmac
import json
import os

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_ai_agent_runtime_flags import enabled as ai_enabled
from tenant_ai_spend_budget import limit_microusd
from tenant_dialog_access import require_independent_ai
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access
from tenant_tiktok_ai_draft import agent_status, generate_for_route
from tenant_zernio_dialog_read import staff_history
from tenant_zernio_direct_send_api import FIELDS, HEADERS
from tenant_zernio_direct_work import _at
from tenant_zernio_direct_work_api import _object
from tenant_zernio_outbox import _id, _positive
from tenant_zernio_review_state import FLAG, change, current_offer, read, ready
from tenant_zernio_staff_draft import _agent
from tenant_zernio_staff_reply import OWNER_FLAG, _available, _claim, configured_scope
from worker_crm_capacity import session_io, with_capacity_response

ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/review"
REQUEST_FIELDS = (FIELDS - {"text", "request_id"}) | {"action", "expected_review_revision", "inbound_id"}


SCOPE_PIN = "ZERNIO_TIKTOK_REVIEW_SCOPE_SHA256"


def scope_sha256(scope):
    return hashlib.sha256(json.dumps(
        [scope.tenant_id, scope.source_id, scope.account_id, scope.incarnation],
        separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def scope_for(env):
    if env.get(FLAG) != "1" or not ai_enabled("AI_AGENTS_ENABLED"):
        return None
    scope = configured_scope(env)
    pin = env.get(SCOPE_PIN, "")
    if scope is None or not isinstance(pin, str) or len(pin) != 64 or not pin.isascii():
        return None
    if not hmac.compare_digest(pin, scope_sha256(scope)):
        return None
    return scope


def _review_agent(agent):
    # The native pilot is review-only even when this shared agent's
    # configured mode is Automatic on another channel. Never change the
    # stored mode. Manual remains an explicit opt-out from suggestions.
    if agent.get("mode") not in {"review", "automatic"}:
        raise TenantLinearError("review_unavailable", 409)
    return {**agent, "mode": "review"}


def _authority(cur, profile, scope, thread, revision, work_revision, env):
    allow_owner = env.get(OWNER_FLAG) == "1"
    subject, latest, sent_at = _claim(cur, profile, scope, thread, revision, work_revision, allow_owner=allow_owner)
    _, _, policy = access(cur, profile, "dialogs", "update")
    # The manual fallback for support-case formatters is not automatic review.
    if not policy.can_use_chat_ai():
        raise TenantLinearError("ai_permission_required", 403)
    require_independent_ai(policy)
    tenant, actor, config, agent = _agent(cur, profile, scope, thread, revision, work_revision, subject.actor, allow_owner=allow_owner)
    agent = _review_agent(agent)
    if (actor != subject.actor or not limit_microusd(tenant)
            or not agent_status(cur, tenant, "tiktok", config, agent)["available"]):
        raise TenantLinearError("review_unavailable", 409)
    cur.execute("""SELECT 1 FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid
        AND scopes @> %s::jsonb""",(tenant,agent["id"],json.dumps([{"provider":"tiktok","channel_id":scope.source_id}])))
    if not cur.fetchone():
        raise TenantLinearError("review_source_not_configured",409)
    return (tenant, actor, config, agent), latest["platform_message_id"], sent_at


def offer(cur, profile, scope, page, env):
    if scope_for(env) != scope or not ready(cur):
        return None
    try:
        (_, actor, _, agent), inbound_id, sent_at = _authority(
            cur, profile, scope, page["thread"], page["journal_source_revision"], page["work"]["revision"], env)
        value = current_offer(read(cur, scope, page["thread"]), actor, agent, sent_at)
        if value["eligible"]:
            value["inbound_id"] = inbound_id
        return value
    except TenantLinearError:
        return None


def run(connection, profile, scope, cmd, env, *, native_guard=None):
    thread = _id(cmd["thread"])
    work_revision = _positive(cmd["expected_work_revision"])
    source_revision = cmd["expected_source_revision"]
    action, revision = cmd["action"], cmd["expected_review_revision"]
    if (action not in ("enable", "pause", "resume", "draft") or type(revision) is not int
            or not 0 <= revision < 2**63-1 or (action != "draft" and cmd["inbound_id"] is not None)):
        raise TenantLinearError("invalid_request", 400)
    wanted = _id(cmd["inbound_id"]) if action == "draft" else None

    def authorize(cur):
        if native_guard is not None:
            native_guard(cur,scope)
        if scope_for(env) != scope or not ready(cur) or not _available(cur, scope, env):
            raise TenantLinearError("review_unavailable", 404)
        return _authority(cur, profile, scope, thread, source_revision, work_revision, env)

    def exact(cur):
        info, native_id, sent_at = authorize(cur)
        _, actor, _, agent = info
        projection = current_offer(read(cur, scope, thread), actor, agent, sent_at)
        if not (projection["eligible"] and projection["revision"] == revision and native_id == wanted):
            raise TenantLinearError("review_state_changed", 409)
        page = staff_history(cur, profile, scope, thread, expected_revision=source_revision, limit=16)
        # A reply from a human or media-only message is not a new draft request.
        rows = [{"message":r["message"], "body":r["body"], "outgoing":r["outgoing"],
                 "media_kind":"unsupported" if r["attachments"] else None} for r in page["messages"]]
        if not rows or rows[-1]["message"] != native_id or rows[-1]["outgoing"] or rows[-1]["media_kind"] or not rows[-1]["body"]:
            raise TenantLinearError("review_unavailable", 409)
        return info, rows

    with connection() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        if action != "draft":
            (_, actor, _, agent), _, _ = authorize(cur)
            return dict(change(cur, scope, thread, actor, agent, action, revision))
        initial, evidence = exact(cur)

    def context(cur):
        info, rows = exact(cur)
        if rows != evidence or (info[3]["id"], info[3]["version"]) != (initial[3]["id"], initial[3]["version"]):
            raise TenantLinearError("review_state_changed", 409)
        return info

    result = generate_for_route(profile, "tiktok", scope.source_id, thread, None, evidence,
                                context, review=True, native_text_review=lambda _cur: [
                                    scope.account_id, scope.incarnation, revision])
    if not result.get("available") or result.get("source_message_id") != wanted:
        raise TenantLinearError("review_unavailable", 409)
    return {"inbound_id": wanted, "revision": revision, "text": result["text"]}


def route(*, member, canonical_origin, connection, env=None):
    env = os.environ if env is None else env
    scope = scope_for(env)
    if scope is None or not canonical_origin:
        return None

    def respond(status, **body):
        return web.json_response(body, status=status, headers=HEADERS)

    @with_capacity_response
    async def handler(request):
        if (request.method != "POST" or request.headers.get("Origin", "").rstrip("/") != canonical_origin.rstrip("/")
                or request.headers.get("Sec-Fetch-Site") == "cross-site"):
            return respond(403, error="unavailable")
        if request.content_type != "application/json" or request.query_string:
            return respond(400, error="invalid_request")
        try:
            profile = await session_io.run(member, request, owner_only=False)
            if not isinstance(profile, dict) or str(profile.get("tenant_id")) != scope.tenant_id:
                return respond(404, error="unavailable")
            payload = bytearray()
            async for chunk in request.content.iter_chunked(1024):
                payload.extend(chunk)
                if len(payload) > 4096:
                    return respond(400, error="invalid_request")
            data = json.loads(payload, object_pairs_hook=_object)
            if type(data) is not dict or data.keys() != REQUEST_FIELDS:
                return respond(400, error="invalid_request")
            _expected(data, profile)
            if data["channel_id"] != scope.source_id:
                return respond(404, error="unavailable")
            return respond(200, **await session_io.run(run, connection, profile, scope, data, env))
        except TenantLinearError as error:
            return respond(error.status, error="review_unavailable")
        except (TypeError, ValueError, KeyError, RecursionError):
            return respond(400, error="invalid_request")
        except PostgresError:
            return respond(503, error="unavailable")

    return "POST", ENDPOINT, handler
