"""Same-origin, explicitly wired, controlled manual text reply endpoint.

No global mount or proof producer is supplied here. The source retirement,
provider-window and one-shot approvals must be server-owned, exact and current.
"""
import json
import os

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _id, _rev
from tenant_zernio_client import APIError, ProtocolError
from tenant_zernio_direct_fresh_guard import (PilotApproval, _body_digest, direct_client, load_current,
                                             read_pilot_identity)
from tenant_zernio_direct_work import enabled as direct_work_enabled
from tenant_zernio_direct_work_api import _object
from tenant_zernio_dispatch import dispatch_lease
import tenant_zernio_outbox as outbox
from tenant_zernio_staff_access import work_enabled
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io, with_capacity_response

ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/send"
FIELDS = {"expected_tenant_id", "expected_user_id", "channel_id", "thread",
          "expected_source_revision", "expected_work_revision", "request_id", "text"}
HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
           "Cross-Origin-Resource-Policy": "same-origin"}


async def submit(scope, command, *, client, transaction, current, worker=dispatch_lease, image=None, return_receipt=False):
    """Durably record one request before dispatch; a replay never changes its body."""
    thread, request_id, actor, revision, text = command

    def prepare(cur):
        item = outbox.enqueue(cur, *scope.scope, thread, request_id, actor, revision, text=text, image=image,
                              authorize=lambda cur, cmd, body: current(cur, cmd, body) is not None)
        if item["state"] != "queued":
            return item, None
        return item, outbox.claim(cur, *scope.scope, request_id=request_id)

    item, lease = await transaction(prepare)
    if lease is None:
        # dispatching/leased means not confirmed; it is never a reason to POST again.
        state = item["state"] if item["state"] in {"accepted", "cancelled"} else "unknown"
        result = {**item, "state": state}
    else:
        result = await worker(scope.scope, request_id, lease["lease_token"], transaction=transaction,
                              load_current=current, client=client)
    if not return_receipt:
        return result["state"]
    state = result["state"]
    return {"state": state, **({"provider_message_id": result["provider_message_id"]}
                                if state == "accepted" and result.get("provider_message_id") else {})}


def worker_route(*, member, canonical_origin, session, connection, approval, read_retirement,
                 read_window=None, provider_quota_pilot=False, env=None):
    env = os.environ if env is None else env
    scope = configured_receiver(env)
    if (env.get("ZERNIO_TIKTOK_STAFF_SEND_PILOT") != "1" or not work_enabled(env)
            or not direct_work_enabled(env) or not canonical_origin or scope is None or type(approval) is not PilotApproval or approval.actor_scope != "staff"
            or approval.route[:4] != (*scope.scope, scope.account_id)
            or not callable(read_retirement)
            or not (callable(read_window) or provider_quota_pilot is True)
            or (client := direct_client(session, scope, env=env)) is None):
        return None

    current = load_current(scope, env=env, approved=approval, read_retirement=read_retirement,
                           read_window=read_window)

    async def transaction(callback):
        def run():
            with connection() as conn, conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='1s'")
                cur.execute("SET LOCAL statement_timeout='5s'")
                return callback(cur)
        return await session_io.run(run)

    def reply(status, **values):
        return web.json_response(values, status=status, headers=HEADERS)

    @with_capacity_response
    async def handler(request):
        if request.method != "POST":
            return reply(405, error="method_not_allowed")
        if (request.headers.get("Origin", "").rstrip("/") != canonical_origin.rstrip("/")
                or request.headers.get("Sec-Fetch-Site") == "cross-site"):
            return reply(403, error="unavailable")
        if request.content_type != "application/json" or request.query_string:
            return reply(400, error="invalid_request")
        try:
            profile = await session_io.run(member, request, owner_only=False)
            if not isinstance(profile, dict) or str(profile.get("tenant_id")) != scope.tenant_id:
                return reply(404, error="unavailable")
            buf = bytearray()
            async for part in request.content.iter_chunked(1024):
                buf.extend(part)
                if len(buf) > 32768:
                    return reply(400, error="invalid_request")
            body = json.loads(buf, object_pairs_hook=_object)
            if type(body) is not dict or body.keys() != FIELDS:
                return reply(400, error="invalid_request")
            _expected(body, profile)
            thread, request_id = _id(body["thread"]), outbox._uuid(body["request_id"])
            actor = outbox._positive(int(profile["telegram_id"]))
            revision = outbox._positive(body["expected_work_revision"])
            outbox._body(body["text"], None)
            if body["channel_id"] != scope.source_id or thread != approval.route[4]:
                return reply(404, error="unavailable")
            if body["expected_source_revision"] != _rev(
                    (scope.tenant_id, scope.source_id, scope.account_id), scope.incarnation, thread):
                return reply(409, error="external_route_changed")
            active_current = current
            if provider_quota_pilot is True:
                if ((request_id, actor, revision) != (approval.request_id, approval.actor, approval.work_revision)
                        or _body_digest({"text":body["text"]}) != approval.text_digest):
                    return reply(404, error="unavailable")
                try:
                    identity = await read_pilot_identity(client, approval.route)
                except (APIError, ProtocolError):
                    return reply(503, error="reply_availability_unconfirmed")
                if identity is None:
                    return reply(404, error="unavailable")
                active_current = load_current(scope, env=env, approved=approval, read_retirement=read_retirement,
                                              provider_identity=identity)
            state = await submit(scope, (thread, request_id, actor, revision, body["text"]),
                                 client=client, transaction=transaction, current=active_current)
            return reply(200, state=state, request_id=request_id)
        except outbox.OutboxError as exc:
            code = str(exc)
            if code == "request_conflict":
                return reply(409, error="request_conflict")
            if code in {"lease_changed", "dispatch_deadline_passed"}:
                return reply(200, state="unknown", request_id=request_id)
            if code in {"invalid_payload", "invalid_uuid", "invalid_work_proof"}:
                return reply(400, error="invalid_request")
            return reply(404, error="unavailable")
        except TenantLinearError as exc:
            return reply(exc.status, error="unavailable")
        except (ValueError, TypeError, KeyError, RecursionError):
            return reply(400, error="invalid_request")
        except PostgresError:
            # The request might have had a committed attempt. Never imply safe resubmission.
            return reply(503, error="outcome_not_confirmed")

    return ("POST", ENDPOINT, handler)
