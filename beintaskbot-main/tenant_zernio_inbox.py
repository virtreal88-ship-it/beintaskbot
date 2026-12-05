"""Durable TikTok webhook staging, with no network calls or sender.

Call migrate() at startup, not in a request. The HTTP adapter has to select
the trusted configured callback incarnation and verify the provider signature
against the raw bytes. All calls take an existing transaction cursor. Ack only
after committing receive(); project business events in the same transaction
as lock_lease()/finish() so a new binding cannot race a stale projection.
Staged events are permanently non-live; post-activation arrivals still require
provider occurrence-time, history/import, and independent CRM automation checks.
"""
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

MAX_BODY = 256 * 1024
EVENTS = frozenset({"message.received", "message.sent", "comment.received",
                    "account.disconnected"})


class InboxError(ValueError):
    """Stable, non-sensitive error code safe to map at the HTTP boundary."""


@dataclass(frozen=True)
class Delivery:
    """Only a signature-verified provider parser should construct this."""
    event_id: str
    account_id: str | None
    platform: str
    kind: str
    test: bool = False


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError) as exc:
        raise InboxError("invalid_scope") from exc


def _external(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 256 or any(not 33 <= ord(c) <= 126 for c in value):
        raise InboxError("invalid_event_identity")
    return value


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_bindings (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        source_id UUID NOT NULL,
        account_id TEXT NOT NULL UNIQUE,
        incarnation UUID NOT NULL UNIQUE,
        state TEXT NOT NULL CHECK(state IN ('staged','active','disabled')),
        activated_at TIMESTAMPTZ,
        PRIMARY KEY(tenant_id,source_id),
        UNIQUE(tenant_id,source_id,account_id)
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_inbox (
        tenant_id UUID NOT NULL, source_id UUID NOT NULL, account_id TEXT NOT NULL,
        incarnation UUID NOT NULL, event_id TEXT NOT NULL, kind TEXT NOT NULL,
        body BYTEA, body_digest TEXT NOT NULL, live_arrival BOOLEAN NOT NULL DEFAULT false, received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        ready_at TIMESTAMPTZ NOT NULL DEFAULT now(), attempts INTEGER NOT NULL DEFAULT 0,
        lease_token UUID, lease_until TIMESTAMPTZ,
        state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','processing','done','dead')),
        PRIMARY KEY(tenant_id,source_id,incarnation,event_id),
        FOREIGN KEY(tenant_id,source_id,account_id)
          REFERENCES saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_zernio_tiktok_inbox_ready
        ON saas_zernio_tiktok_inbox(tenant_id,source_id,incarnation,ready_at,received_at)
        WHERE state IN ('pending','processing')""")


def prepare_binding(cur, tenant_id, source_id, verified_account_id, *, expected_incarnation=None):
    """Privileged orchestration only; caller verifies Zernio account ownership.

    A source's provider account cannot silently move. Reconnection rotates the
    incarnation and returns to staged, never enabling any sending.
    """
    tenant, source = _uuid(tenant_id), _uuid(source_id)
    account = _external(verified_account_id)
    incarnation = str(uuid4())
    if expected_incarnation is None:
        cur.execute("""INSERT INTO saas_zernio_tiktok_bindings
            (tenant_id,source_id,account_id,incarnation,state)
            VALUES(%s::uuid,%s::uuid,%s,%s::uuid,'staged') ON CONFLICT DO NOTHING
            RETURNING incarnation::text""", (tenant,source,account,incarnation))
    else:
        cur.execute("""UPDATE saas_zernio_tiktok_bindings SET incarnation=%s::uuid,state='staged',activated_at=NULL
            WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND incarnation=%s::uuid
            RETURNING incarnation::text""",
            (incarnation,tenant,source,account,_uuid(expected_incarnation)))
    if cur.fetchone() is None:
        raise InboxError("binding_changed")
    return incarnation


def set_active(cur, tenant_id, source_id, incarnation, *, active):
    """Switch this receiver only; the transport cutover must fence old senders separately."""
    if type(active) is not bool:
        raise InboxError("invalid_binding_state")
    cur.execute("""UPDATE saas_zernio_tiktok_bindings SET state=%s,
        activated_at=CASE WHEN %s THEN coalesce(activated_at,clock_timestamp()) ELSE NULL END
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
          AND state IN ('staged','active') RETURNING incarnation""",
        ("active" if active else "disabled", active, _uuid(tenant_id), _uuid(source_id), _uuid(incarnation)))
    if cur.fetchone() is None:
        raise InboxError("binding_changed")


def _binding(cur, tenant, source, incarnation, *, active=False):
    from tenant_scoped_access import ACTIVE_TENANT_STATUSES
    states = "b.state='active'" if active else "b.state IN ('staged','active')"
    cur.execute(f"""SELECT b.account_id,b.state,b.activated_at FROM saas_zernio_tiktok_bindings b
        JOIN saas_tenants t ON t.id=b.tenant_id
        WHERE b.tenant_id=%s::uuid AND b.source_id=%s::uuid AND b.incarnation=%s::uuid
          AND t.status=ANY(%s::text[]) AND {states} FOR SHARE OF b,t""",
        (tenant,source,incarnation,sorted(ACTIVE_TENANT_STATUSES)))
    result = cur.fetchone()
    if result is None:
        raise InboxError("binding_changed")
    return result


def receive(cur, tenant_id, source_id, incarnation, raw_body, signature, *, verify):
    """Store before responding. `verify(raw_body, signature)` must raise or return Delivery."""
    if not isinstance(raw_body, bytes) or not 1 <= len(raw_body) <= MAX_BODY:
        raise InboxError("invalid_event_size")
    delivery = verify(raw_body, signature)
    if type(delivery) is not Delivery:
        raise InboxError("unverified_event")
    event_id = _external(delivery.event_id)
    tenant,source,generation = map(_uuid,(tenant_id,source_id,incarnation))
    bound = _binding(cur,tenant,source,generation)
    if delivery.test is True and delivery.kind == "webhook.test" and delivery.account_id is None:
        return "verified_test"
    if delivery.platform != "tiktok" or delivery.kind not in EVENTS or delivery.test is not False:
        raise InboxError("unsupported_event")
    account = _external(delivery.account_id)
    if account != bound["account_id"]:
        raise InboxError("foreign_account")
    digest = sha256(raw_body).hexdigest()
    key = (tenant,source,generation,event_id)
    cur.execute("""INSERT INTO saas_zernio_tiktok_inbox
        (tenant_id,source_id,incarnation,event_id,account_id,kind,body,body_digest,live_arrival)
        VALUES(%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
        RETURNING event_id""", (*key,account,delivery.kind,raw_body,digest,bound['state']=='active'))
    if cur.fetchone():
        return "accepted"
    cur.execute("""SELECT body_digest,kind FROM saas_zernio_tiktok_inbox
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND event_id=%s""", key)
    previous = cur.fetchone()
    if not previous or previous["body_digest"] != digest or previous["kind"] != delivery.kind:
        raise InboxError("event_conflict")
    return "duplicate"


def claim(cur, tenant_id, source_id, incarnation, *, limit=16, lease_seconds=60):
    """Lease committed work only after activation; an interrupted worker can resume."""
    if type(limit) is not int or not 1 <= limit <= 64 or type(lease_seconds) is not int or not 5 <= lease_seconds <= 300:
        raise InboxError("invalid_lease")
    tenant,source,generation = map(_uuid,(tenant_id,source_id,incarnation))
    active_binding=_binding(cur,tenant,source,generation,active=True)
    scope = (tenant,source,generation)
    cur.execute("""UPDATE saas_zernio_tiktok_inbox SET state='dead',lease_token=NULL,lease_until=NULL
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
          AND state='processing' AND attempts>=8 AND lease_until<=clock_timestamp()""",scope)
    cur.execute("""WITH candidate AS (
        SELECT event_id FROM saas_zernio_tiktok_inbox
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
          AND attempts<8 AND ready_at<=now() AND
             (state='pending' OR state='processing' AND lease_until<=clock_timestamp())
        ORDER BY ready_at,received_at,event_id LIMIT %s FOR UPDATE SKIP LOCKED
    ) UPDATE saas_zernio_tiktok_inbox i SET state='processing',attempts=attempts+1,
        lease_token=%s::uuid,lease_until=clock_timestamp()+make_interval(secs=>%s)
        FROM candidate c WHERE i.tenant_id=%s::uuid AND i.source_id=%s::uuid AND i.incarnation=%s::uuid
          AND i.event_id=c.event_id
        RETURNING i.event_id,i.kind,i.body,i.attempts,i.live_arrival,i.lease_token::text AS lease_token""",
        (*scope,limit,str(uuid4()),lease_seconds,*scope))
    return [{**row,'activated_at':active_binding['activated_at']} for row in cur.fetchall()]


def _lease(cur,tenant_id,source_id,incarnation,event_id,lease_token):
    scope = tuple(map(_uuid,(tenant_id,source_id,incarnation)))
    _binding(cur,*scope,active=True)
    return (*scope,_external(event_id),_uuid(lease_token))


def lock_lease(cur, tenant_id, source_id, incarnation, event_id, lease_token):
    """Lock current binding and valid lease until the caller's projection commits."""
    key = _lease(cur,tenant_id,source_id,incarnation,event_id,lease_token)
    cur.execute("""SELECT body,kind,attempts,live_arrival FROM saas_zernio_tiktok_inbox
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND event_id=%s
          AND lease_token=%s::uuid AND state='processing' AND lease_until>clock_timestamp() FOR UPDATE""",key)
    row = cur.fetchone()
    if not row:
        raise InboxError("lease_changed")
    return row


def finish(cur, tenant_id, source_id, incarnation, event_id, lease_token, *, success, delay_seconds=30):
    if type(success) is not bool or type(delay_seconds) is not int or not 1 <= delay_seconds <= 3600:
        raise InboxError("invalid_lease")
    key = _lease(cur,tenant_id,source_id,incarnation,event_id,lease_token)
    cur.execute("""UPDATE saas_zernio_tiktok_inbox SET
        state=CASE WHEN %s THEN 'done' WHEN attempts>=8 THEN 'dead' ELSE 'pending' END,
        body=CASE WHEN %s THEN NULL ELSE body END, lease_token=NULL, lease_until=NULL,
        ready_at=clock_timestamp()+make_interval(secs=>%s)
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND event_id=%s
          AND lease_token=%s::uuid AND state='processing' AND lease_until>clock_timestamp() RETURNING state""",
        (success,success,delay_seconds,*key))
    row = cur.fetchone()
    if not row:
        raise InboxError("lease_changed")
    return row["state"]


def webhook_handler(*, connection, callback_scope, verify, enabled=False):
    """Unmounted entry point. callback_scope resolves only trusted server config.

    callback_scope(request) returns (tenant, source, incarnation) or None and
    must not derive any of them from event JSON. verify(scope,raw,signature,
    header_id,header_event) verifies that incarnation's secret and returns
    a normalized Delivery. Signature failures should raise InboxError or
    return None; other verification exceptions default to retryable 503.
    """
    import asyncio
    from aiohttp import web

    def persist(scope, raw, signature, header_id, header_event):
        with connection() as conn:
            with conn.cursor() as cur:
                receive(cur,*scope,raw,signature,verify=lambda data,sig:verify(scope,data,sig,header_id,header_event))
        # The context's commit must succeed before this worker returns.

    async def handle(request):
        headers={"Cache-Control":"no-store"}
        if enabled is not True or request.method!="POST":
            return web.Response(status=404,headers=headers)
        scope=callback_scope(request)
        if not scope:
            return web.Response(status=404,headers=headers)
        if request.content_type!="application/json":
            return web.Response(status=415,headers=headers)
        auth=[request.headers.getall(name,[]) for name in
              ("X-Zernio-Signature","X-Zernio-Event-Id","X-Zernio-Event")]
        if any(len(values)!=1 for values in auth):
            return web.Response(status=403,headers=headers)
        if request.content_length is not None and request.content_length>MAX_BODY:
            return web.Response(status=413,headers=headers)
        raw=bytearray()
        try:
            async for part in request.content.iter_chunked(4096):
                raw.extend(part)
                if len(raw)>MAX_BODY:
                    return web.Response(status=413,headers=headers)
            await asyncio.to_thread(persist,scope,bytes(raw),*(values[0] for values in auth))
        except InboxError as error:
            status={"foreign_account":403,"unverified_event":403,"binding_changed":404,
                    "event_conflict":409,"invalid_event_size":400,
                    "unsupported_event":400,"invalid_event_identity":400}.get(str(error),400)
            return web.Response(status=status,headers=headers)
        except Exception:
            # No body/details in a provider-facing response or logs. Retry later.
            return web.Response(status=503,headers=headers)
        return web.Response(status=204,headers=headers)
    return handle
