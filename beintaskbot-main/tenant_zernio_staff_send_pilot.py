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
