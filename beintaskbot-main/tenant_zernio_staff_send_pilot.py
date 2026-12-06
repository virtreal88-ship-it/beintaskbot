"""Worker wiring for a default-off, one-request staff TikTok text pilot.

The HTTP layer is not a provisioning authority. An operator must install the
outbox, verify the old account out of band, and persist the resulting bounded
retirement receipt with the exact current Worker deployment and active fence.
"""
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import json
import os

from aiohttp import ClientSession

from tenant_linear_policy import TenantLinearError
from tenant_zernio_direct_fresh_guard import LegacyRetirement, PilotApproval
from tenant_zernio_direct_send_api import worker_route
from tenant_zernio_direct_work_api import _object
import tenant_zernio_outbox as outbox
from tenant_zernio_webhook import configured_receiver


class ScopedSession:
    @asynccontextmanager
    async def request(self, *args, **kwargs):
        async with ClientSession(trust_env=False) as session:
            async with session.request(*args, **kwargs) as response:
                yield response


def migrate_retirement(cur):
    """Explicit maintenance migration; never from the HTTP handler."""
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_staff_retirement (
        receipt_id uuid PRIMARY KEY,
        tenant_id uuid NOT NULL,
        source_id uuid NOT NULL,
        incarnation uuid NOT NULL,
        account_id text NOT NULL,
        worker_deployment_id uuid NOT NULL,
        old_account_id uuid NOT NULL,
        old_generation text NOT NULL,
        checked_at timestamptz NOT NULL,
        stopped boolean NOT NULL,
        queue_empty boolean NOT NULL,
        pairing_and_send_off boolean NOT NULL
    )""")


def read_retirement(cur, scope):
    cur.execute("""SELECT r.worker_deployment_id::text AS deployment, r.checked_at,
               r.stopped, r.queue_empty, r.pairing_and_send_off
          FROM saas_zernio_tiktok_staff_retirement r
          JOIN saas_zernio_tiktok_send_fences f
            ON (r.tenant_id,r.source_id,r.incarnation,r.account_id,r.receipt_id)
             = (f.tenant_id,f.source_id,f.incarnation,f.account_id,f.legacy_fence_receipt)
         WHERE (r.tenant_id,r.source_id,r.incarnation,r.account_id) =
               (%s::uuid,%s::uuid,%s::uuid,%s) AND f.state='enabled'
    """, scope)
    row = cur.fetchone()
    if not row:
        return None
    checked = row["checked_at"]
    if isinstance(checked, str):
        checked = datetime.fromisoformat(checked)
    return LegacyRetirement(scope,row["deployment"],checked,row["stopped"],row["queue_empty"],
                            row["pairing_and_send_off"])


_FIELDS = {"tenant_id","source_id","incarnation","account_id","conversation_id","request_id",
           "actor","work_revision","inbound_id","text_digest","expires_at"}


def configured_approval(env):
    """Only trusted server configuration can authorize an exact request."""
    if env.get("ZERNIO_TIKTOK_STAFF_SEND_PILOT") != "1" or env.get("TIKTOK_PILOT_ENABLED") != "0":
        return None
    scope = configured_receiver(env)
    raw = env.get("ZERNIO_TIKTOK_STAFF_PILOT_APPROVAL")
    if scope is None or type(raw) is not str or not 1 <= len(raw) <= 4096:
        return None
    try:
        v = json.loads(raw, object_pairs_hook=_object)
        if type(v) is not dict or v.keys() != _FIELDS:
            return None
        if (v["tenant_id"],v["source_id"],v["incarnation"],v["account_id"]) != (*scope.scope,scope.account_id):
            return None
        expires = datetime.fromisoformat(v["expires_at"])
        now = datetime.now(timezone.utc)
        if expires.utcoffset() is None or not now+timedelta(seconds=13) < expires <= now+timedelta(minutes=20):
            return None
        route = (*scope.scope,scope.account_id,outbox._id(v["conversation_id"]))
        outbox._uuid(env.get("RAILWAY_DEPLOYMENT_ID"))
        return PilotApproval(route,outbox._uuid(v["request_id"]),outbox._positive(v["actor"]),
                             outbox._positive(v["work_revision"]),outbox._id(v["inbound_id"]),
                             outbox._digest(v["text_digest"]),expires,actor_scope="staff")
    except (ValueError,TypeError,OverflowError,RecursionError):
        return None


def pilot_worker_route(*,member,canonical_origin,env=None,connection=None,session=None):
    env = os.environ if env is None else env
    approval = configured_approval(env)
    if approval is None:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection = _connect
    return worker_route(member=member,canonical_origin=canonical_origin,env=env,
                        connection=connection, session=ScopedSession() if session is None else session,
                        approval=approval,read_retirement=read_retirement,provider_quota_pilot=True)


TEST_TEXT = "BEIN TEST: CRM TikTok reply"


def browser_offer(cur, profile, scope, page, env):
    """Expose the fixed synthetic action only to the current accepted claimant."""
    from tenant_zernio_direct_fresh_guard import _body_digest, _latest
    from tenant_zernio_direct_work import _at
    from tenant_zernio_staff_access import principal, reply_claim, work_enabled

    approval = configured_approval(env)
    route = (*scope.scope, scope.account_id, page.get("thread"))
    work = page.get("work")
    if (approval is None or approval.route != route or profile.get("role") == "owner"
            or str(profile.get("telegram_id")) != str(approval.actor)
            or not work_enabled(env) or direct_credential_missing(env, scope)
            or not work or work.get("state") != "accepted" or work.get("revision") != approval.work_revision
            or approval.text_digest != _body_digest({"text": TEST_TEXT})):
        return None
    cur.execute("""SELECT to_regclass('saas_zernio_tiktok_staff_retirement') IS NOT NULL
        AND to_regclass('saas_zernio_tiktok_outbox') IS NOT NULL AS ready""")
    if not cur.fetchone()["ready"]:
        return None
    retired = read_retirement(cur, route[:4])
    now = datetime.now(timezone.utc)
    if (retired is None or retired.deployment_id != outbox._uuid(env["RAILWAY_DEPLOYMENT_ID"])
            or not now-timedelta(seconds=120) <= retired.checked_at <= now
            or not all(x is True for x in (retired.retired,retired.drained,retired.revoked))):
        return None
    subject=principal(cur,profile,scope.source_id,scope.account_id,scope.incarnation,receiver=scope)
    try:
        claim=reply_claim(cur,subject,route[4],expected_revision=page["journal_source_revision"],
                          expected_work_revision=approval.work_revision)
    except TenantLinearError:
        return None
    if claim["last_inbound_id"] != approval.inbound_id:
        return None
    observed=_latest(cur,scope,route[4])
    if (not observed or observed["platform_message_id"] != approval.inbound_id
            or not now-timedelta(hours=48)+timedelta(seconds=13) < _at(observed["sent_at"]) <= now):
        return None
    previous = outbox._row(cur,scope.scope,approval.request_id,lock=None)
    if previous:
        return None
    return {"request_id":approval.request_id,"text":TEST_TEXT,"work_revision":approval.work_revision}


def direct_credential_missing(env, scope):
    from tenant_zernio_direct_fresh_guard import direct_client
    return direct_client(None,scope,env=env) is None
