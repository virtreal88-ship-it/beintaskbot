"""Internal metadata-only queue for approved TikTok Direct automatic arrivals.

Provision explicitly; do not mount or claim work until the dedicated worker,
its current authorization and sending path are available and tested.
"""
import json
from datetime import datetime, timedelta
from uuid import uuid4

from tenant_zernio_automatic_admission import eligible_turn

TABLE = "saas_zernio_tiktok_automatic_turns"
PROCESS_LEASE_SECONDS = 90


def provision(cur):
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        tenant_id uuid NOT NULL, source_id uuid NOT NULL, account_id text NOT NULL,
        incarnation uuid NOT NULL, conversation_id text NOT NULL, inbound_id text NOT NULL,
        request_id uuid NOT NULL, inbound_at timestamptz NOT NULL,
        work_revision bigint NOT NULL CHECK (work_revision > 0),
        state text NOT NULL DEFAULT 'queued'
            CHECK (state IN ('queued','processing','skipped','sent','unknown')),
        lease_token uuid, lease_until timestamptz,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(), not_before timestamptz, model_started_at timestamptz, stop_reason text,
        PRIMARY KEY (tenant_id,source_id,incarnation,conversation_id,inbound_id),
        UNIQUE (tenant_id,source_id,request_id),
        FOREIGN KEY (tenant_id,source_id,account_id,conversation_id)
            REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id)
            ON DELETE CASCADE,
        CHECK ((state='processing') = (lease_token IS NOT NULL AND lease_until IS NOT NULL))
    )""")
    cur.execute(f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS timeline_event jsonb")
    cur.execute(f"""CREATE INDEX IF NOT EXISTS zernio_tiktok_automatic_ready
        ON {TABLE}(tenant_id,source_id,incarnation,created_at,request_id)
        WHERE state IN ('queued','processing')""")


def _scope(receiver):
    return (*receiver.scope, receiver.account_id)


def admit(cur, receiver, event, projection, *, enabled_since, now):
    """Called inside the projection transaction, after verified Direct work observation."""
    request = eligible_turn(receiver, event, projection, enabled_since=enabled_since, now=now)
    if request is None:
        return False
    m = event.item
    cur.execute(f"""INSERT INTO {TABLE}
        (tenant_id,source_id,incarnation,account_id,conversation_id,inbound_id,request_id,inbound_at,work_revision)
        SELECT w.tenant_id,w.source_id,w.incarnation,w.account_id,w.conversation_id,w.last_inbound_id,
               %s::uuid,w.last_inbound_at,w.revision
        FROM saas_zernio_tiktok_direct_work AS w
        JOIN saas_zernio_tiktok_bindings AS b USING (tenant_id,source_id,account_id,incarnation)
        WHERE w.tenant_id=%s::uuid AND w.source_id=%s::uuid AND w.incarnation=%s::uuid AND w.account_id=%s
          AND w.conversation_id=%s AND w.last_inbound_id=%s AND w.last_inbound_at=%s
          AND w.state='waiting' AND w.operator_id IS NULL AND b.state='active'
        ON CONFLICT DO NOTHING RETURNING request_id""",
        (request, *_scope(receiver), m.conversation_id, m.platform_message_id, m.sent_at))
    return cur.fetchone() is not None


def claim(cur, receiver, *, now, enabled_since):
    """Expire stale arrivals; an interrupted processing lease becomes uncertain."""
    if not isinstance(enabled_since, datetime) or enabled_since.utcoffset() is None or enabled_since >= now:
        return None
    key = _scope(receiver)
    cutoff = max(enabled_since, now - timedelta(minutes=10))
    cur.execute(f"""UPDATE {TABLE} SET state='unknown',stop_reason='processing_lease_expired',
        lease_token=NULL,lease_until=NULL
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
          AND state='processing' AND lease_until<=%s""", (*key, now))
    cur.execute(f"""UPDATE {TABLE} SET state='skipped',stop_reason='expired_arrival'
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
          AND state='queued' AND inbound_at<=%s""", (*key, cutoff))
    cur.execute(f"""WITH candidate AS (
        SELECT q.request_id FROM {TABLE} AS q JOIN saas_zernio_tiktok_bindings AS b
          USING(tenant_id,source_id,account_id,incarnation)
        WHERE q.tenant_id=%s::uuid AND q.source_id=%s::uuid AND q.incarnation=%s::uuid AND q.account_id=%s
          AND q.state='queued' AND q.inbound_at>%s AND (q.not_before IS NULL OR q.not_before<=%s) AND b.state='active'
        ORDER BY q.created_at,q.request_id FOR UPDATE OF q SKIP LOCKED LIMIT 1
    ) UPDATE {TABLE} AS q SET state='processing',lease_token=%s::uuid,lease_until=%s
      FROM candidate WHERE q.tenant_id=%s::uuid AND q.source_id=%s::uuid
      AND q.incarnation=%s::uuid AND q.account_id=%s AND q.request_id=candidate.request_id
      RETURNING q.*""", (*key, cutoff, now, str(uuid4()), now+timedelta(seconds=PROCESS_LEASE_SECONDS), *key))
    return cur.fetchone()


def finish(cur, receiver, request_id, lease, *, state, reason=None, timeline_event=None):
    if state not in {'skipped','sent','unknown'}:
        raise ValueError('invalid_terminal_state')
    if timeline_event is not None:
        cur.execute(f"""UPDATE {TABLE} SET timeline_event=%s::jsonb
            WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
              AND request_id=%s::uuid AND lease_token=%s::uuid AND state='processing'""",
            (json.dumps(timeline_event), *_scope(receiver), request_id, lease))
    cur.execute(f"""UPDATE {TABLE} SET state=%s,stop_reason=%s,lease_token=NULL,lease_until=NULL
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
          AND request_id=%s::uuid AND lease_token=%s::uuid AND state='processing' RETURNING state""",
        (state, reason, *_scope(receiver), request_id, lease))
    return cur.fetchone() is not None

def ready(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(TABLE,))
    return (cur.fetchone() or {}).get("ready") is True


def defer(cur,receiver,request_id,lease,until):
    """Only used before generation when a configured response delay applies."""
    cur.execute(f"""UPDATE {TABLE} SET state='queued',not_before=%s,lease_token=NULL,lease_until=NULL
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
          AND request_id=%s::uuid AND lease_token=%s::uuid AND state='processing' RETURNING state""",
        (until,*_scope(receiver),request_id,lease))
    return cur.fetchone() is not None
