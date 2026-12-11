"""Durable Zernio TikTok send intents. This module never performs network writes.

Only the coordinator may record a verified legacy-fence receipt and bind provider
conversation IDs. The caller must commit `authorize_dispatch` before making
exactly one network attempt, respect the returned absolute deadline (including
the client timeout), and never start late. A crash after this boundary is
always uncertain, including a crash before writing to the socket. Never
re-lease it.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
from uuid import UUID, uuid4


class OutboxError(ValueError):
    """Stable, non-sensitive error code."""


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (TypeError, AttributeError, ValueError) as error:
        raise OutboxError('invalid_scope') from error


def _id(value):
    if not isinstance(value,str) or not 1<=len(value)<=256 or not all(33<=ord(c)<=126 for c in value):
        raise OutboxError('invalid_identifier')
    return value


def _positive(value):
    if type(value) is not int or not 0<value<2**63:
        raise OutboxError('invalid_work_proof')
    return value


def _digest(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{64}',value):
        raise OutboxError('invalid_digest')
    return value


def migrate(cur):
    """Unregistered migration, after the receive binding schema is installed."""
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_send_fences(
      tenant_id UUID NOT NULL,source_id UUID NOT NULL,account_id TEXT NOT NULL,incarnation UUID NOT NULL,
      legacy_fence_receipt UUID NOT NULL UNIQUE, archive_manifest_digest TEXT
        CHECK(archive_manifest_digest IS NULL OR archive_manifest_digest ~ '^[a-f0-9]{64}$'),
      state TEXT NOT NULL CHECK(state IN ('enabled','stopped')),
      PRIMARY KEY(tenant_id,source_id,incarnation),
      FOREIGN KEY(tenant_id,source_id,account_id)
        REFERENCES saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_send_routes(
      tenant_id UUID NOT NULL,source_id UUID NOT NULL,incarnation UUID NOT NULL,
      conversation_id TEXT NOT NULL, provider_conversation_id TEXT NOT NULL, identity_receipt UUID NOT NULL,
      PRIMARY KEY(tenant_id,source_id,incarnation,conversation_id),
      UNIQUE(tenant_id,source_id,incarnation,provider_conversation_id),
      FOREIGN KEY(tenant_id,source_id,incarnation)
        REFERENCES saas_zernio_tiktok_send_fences(tenant_id,source_id,incarnation) ON DELETE CASCADE)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_outbox(
      tenant_id UUID NOT NULL,source_id UUID NOT NULL,incarnation UUID NOT NULL,account_id TEXT NOT NULL,
      conversation_id TEXT NOT NULL,provider_conversation_id TEXT NOT NULL,request_id UUID NOT NULL,
      actor BIGINT NOT NULL,work_revision BIGINT NOT NULL,agent_ref UUID,agent_version BIGINT,
      body JSONB, payload_digest TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued'
        CHECK(state IN ('queued','leased','dispatching','accepted','unknown','cancelled')),
      lease_token UUID,lease_until TIMESTAMPTZ, dispatch_deadline TIMESTAMPTZ,
      provider_message_id TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY(tenant_id,source_id,request_id),
      FOREIGN KEY(tenant_id,source_id,incarnation,conversation_id)
        REFERENCES saas_zernio_tiktok_send_routes(tenant_id,source_id,incarnation,conversation_id) ON DELETE CASCADE)""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_zernio_tiktok_outbox_provider_id
      ON saas_zernio_tiktok_outbox(tenant_id,source_id,incarnation,provider_conversation_id,provider_message_id)
      WHERE provider_message_id IS NOT NULL""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_zernio_tiktok_outbox_one_dispatch
      ON saas_zernio_tiktok_outbox(tenant_id,source_id,incarnation,conversation_id)
      WHERE state='dispatching'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_zernio_tiktok_outbox_ready
      ON saas_zernio_tiktok_outbox(tenant_id,source_id,incarnation,created_at,request_id)
      WHERE state IN ('queued','leased','dispatching')""")

    # Shared confirmed-reply history also retains manually sent text.
    from tenant_zernio_automatic_history import provision
    provision(cur)


def _bound(cur, scope, *, lock='SHARE'):
    # Names are constants selected only by internal callers.
    cur.execute(f"""SELECT account_id,state FROM saas_zernio_tiktok_bindings
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid FOR {lock}""",scope)
    row=cur.fetchone()
    if not row or row['state']!='active':
        raise OutboxError('binding_changed')
    return row['account_id']


def _fence(cur,scope,*,lock='SHARE'):
    account=_bound(cur,scope)
    cur.execute(f"""SELECT account_id,state FROM saas_zernio_tiktok_send_fences
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid FOR {lock}""",scope)
    row=cur.fetchone()
    if not row or row['state']!='enabled' or row['account_id']!=account:
        raise OutboxError('sender_disabled')
    return account


def enable_after_cutover(cur,tenant,source,incarnation,*,legacy_fence_receipt,archive_manifest_digest,verify_legacy_fence):
    """Privileged coordinator only; no browser request should call this.

    Verify a persisted archival and legacy-revocation receipt through the
    injected coordinator callback. A boolean from the request is not evidence.
    The callback must do bounded DB checks only, while this binding is locked.
    This legacy cutover path cannot activate a fresh-install binding without
    that evidence. Fresh activation needs a separate verified coordinator.
    """
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    receipt,digest=_uuid(legacy_fence_receipt),_digest(archive_manifest_digest)
    account=_bound(cur,scope,lock='UPDATE')
    if (not callable(verify_legacy_fence) or
            verify_legacy_fence(cur,scope,account,receipt,digest) is not True):
        raise OutboxError('legacy_fence_unverified')
    _enable_fence(cur, scope, account, receipt, digest)


@dataclass(frozen=True)
class FreshRetirementReceipt:
    """Typed output of a trusted operational reader, not client input."""
    id: str
    legacy_scope: tuple[str, str, str, str]  # tenant, source, legacy account, generation
    new_scope: tuple[str, str, str, str]    # tenant, source, incarnation, Zernio account
    deployment_id: str
    checked_at: datetime
    disabled: bool
    queue_drained: bool
    send_revoked: bool
    pair_revoked: bool


def enable_fresh(cur,tenant,source,incarnation,*,legacy_account,legacy_generation,env,read_retirement):
    """Coordinator only, no archive for explicitly fresh connections.

    Caller must be server-owned. The bounded, local reader must validate the
    current durable legacy tombstone and privileges for the exact identity.
    A deployment flag, a historical receipt, or an empty query cannot serve
    as this proof. Dispatch still needs its independent current checks.
    """
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    old=(*scope[:2],_id(legacy_account),_id(legacy_generation))
    if env.get("TIKTOK_PILOT_ENABLED")!="0" or not callable(read_retirement):
        raise OutboxError("legacy_fence_unverified")
    deployment=_uuid(env.get("RAILWAY_DEPLOYMENT_ID"))
    account=_bound(cur,scope,lock="UPDATE")
    new=(*scope,account)
    proof=read_retirement(cur,old,new,deployment)
    now=datetime.now(timezone.utc)
    if (type(proof) is not FreshRetirementReceipt or proof.legacy_scope!=old
            or proof.new_scope!=new or proof.deployment_id!=deployment
            or not isinstance(proof.checked_at,datetime) or proof.checked_at.utcoffset() is None
            or not now-timedelta(seconds=120)<=proof.checked_at<=now
            or not all(v is True for v in (proof.disabled,proof.queue_drained,
                                           proof.send_revoked,proof.pair_revoked))):
        raise OutboxError("legacy_fence_unverified")
    _enable_fence(cur,scope,account,_uuid(proof.id),None)


def _enable_fence(cur,scope,account,receipt,digest):
    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_send_fences WHERE tenant_id=%s::uuid AND source_id=%s::uuid
      AND state='enabled' LIMIT 1""",scope[:2])
    if cur.fetchone():
        raise OutboxError('sender_already_enabled')
    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_outbox WHERE tenant_id=%s::uuid AND source_id=%s::uuid
      AND state='dispatching' LIMIT 1""",scope[:2])
    if cur.fetchone():
        raise OutboxError('sender_draining')
    cur.execute("""INSERT INTO saas_zernio_tiktok_send_fences
      (tenant_id,source_id,incarnation,account_id,legacy_fence_receipt,archive_manifest_digest,state)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s,'enabled')""",(*scope,account,receipt,digest))


def bind_verified_route(cur,tenant,source,incarnation,conversation,provider_conversation,*,identity_receipt,verify_identity):
    """Privileged single-row mapping, guarded by exact provider-native evidence."""
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    account=_fence(cur,scope)
    internal,remote,receipt=_id(conversation),_id(provider_conversation),_uuid(identity_receipt)
    if not callable(verify_identity) or verify_identity(cur,scope,account,internal,remote,receipt) is not True:
        raise OutboxError('unverified_conversation')
    cur.execute("""INSERT INTO saas_zernio_tiktok_send_routes
      (tenant_id,source_id,incarnation,conversation_id,provider_conversation_id,identity_receipt)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s,%s,%s::uuid) ON CONFLICT DO NOTHING""",(*scope,internal,remote,receipt))
    if _route(cur,scope,internal)!=remote:
        raise OutboxError('conversation_mapping_changed')


def _route(cur,scope,conversation,*,lock='SHARE'):
    cur.execute(f"""SELECT provider_conversation_id FROM saas_zernio_tiktok_send_routes
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
        AND conversation_id=%s FOR {lock}""",(*scope,conversation))
    row=cur.fetchone()
    if not row:
        raise OutboxError('conversation_mapping_required')
    return row['provider_conversation_id']


@dataclass(frozen=True)
class Command:
    tenant: str
    source: str
    incarnation: str
    account: str
    conversation: str
    provider_conversation: str
    request_id: str
    actor: int
    work_revision: int
    agent_ref: str | None
    agent_version: int | None


_COLUMNS="""request_id::text,incarnation::text,account_id,conversation_id,provider_conversation_id,
  actor,work_revision,agent_ref::text,agent_version,state,payload_digest,provider_message_id,body,
  lease_token::text"""


def _command(scope,row):
    return Command(*scope,row['account_id'],row['conversation_id'],row['provider_conversation_id'],
                   row['request_id'],row['actor'],row['work_revision'],row['agent_ref'],row['agent_version'])


def _body(text,image):
    if image is None and isinstance(text,str) and 1<=len(text.strip())<=6000 and len(text)<=6000:
        return {'text':text}
    if text is None and isinstance(image,dict) and set(image)=={'attachment_id','mime','size','digest'}:
        if image['mime'] in ('image/png','image/jpeg') and type(image['size']) is int and 0<image['size']<=3_000_000:
            return {'image':{**image,'attachment_id':_uuid(image['attachment_id']),'digest':_digest(image['digest'])}}
    raise OutboxError('invalid_payload')


def _row(cur,scope,req,*,lock='UPDATE'):
    cur.execute(f"""SELECT {_COLUMNS} FROM saas_zernio_tiktok_outbox
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND request_id=%s::uuid {'FOR '+lock if lock else ''}""",(*scope[:2],req))
    return cur.fetchone()


def enqueue(cur,tenant,source,incarnation,conversation,request_id,actor,work_revision,*,
            authorize,text=None,image=None,agent_ref=None,agent_version=None):
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    account=_fence(cur,scope)
    conversation,request_id=_id(conversation),_uuid(request_id)
    actor,work_revision=_positive(actor),_positive(work_revision)
    if (agent_ref is None)!=(agent_version is None):
        raise OutboxError('invalid_work_proof')
    if agent_ref is not None:
        agent_ref,agent_version=_uuid(agent_ref),_positive(agent_version)
    remote=_route(cur,scope,conversation)
    cmd=Command(*scope,account,conversation,remote,request_id,actor,work_revision,agent_ref,agent_version)
    body=_body(text,image)
    # Recheck the caller for replays too; do not leak command existence to a new actor.
    if not callable(authorize) or authorize(cur,cmd,body) is not True:
        raise OutboxError('send_not_authorized')
    serialized=json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    fingerprint=sha256(serialized.encode()).hexdigest()
    cur.execute("""INSERT INTO saas_zernio_tiktok_outbox
      (tenant_id,source_id,incarnation,account_id,conversation_id,provider_conversation_id,request_id,
       actor,work_revision,agent_ref,agent_version,body,payload_digest)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s::uuid,%s,%s,%s::uuid,%s,%s::jsonb,%s)
      ON CONFLICT DO NOTHING""",(*scope,account,conversation,remote,request_id,actor,work_revision,
          agent_ref,agent_version,serialized,fingerprint))
    row=_row(cur,scope,request_id)
    if not row or row['incarnation']!=scope[2] or _command(scope,row)!=cmd or row['payload_digest']!=fingerprint:
        raise OutboxError('request_conflict')
    return {'state':row['state'],'request_id':request_id,'provider_message_id':row['provider_message_id']}


def claim(cur,tenant,source,incarnation,*,lease_seconds=30,request_id=None):
    """Lease only pre-dispatch work; never retry the network after dispatch."""
    if type(lease_seconds) is not int or not 5<=lease_seconds<=120:
        raise OutboxError('invalid_lease')
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    _fence(cur,scope)
    requested=_uuid(request_id) if request_id is not None else None
    cur.execute("""WITH one AS (
      SELECT o.request_id FROM saas_zernio_tiktok_outbox o WHERE
       o.tenant_id=%s::uuid AND o.source_id=%s::uuid AND o.incarnation=%s::uuid
       AND (%s::uuid IS NULL OR o.request_id=%s::uuid)
       AND (o.state='queued' OR o.state='leased' AND o.lease_until<=now())
       AND NOT EXISTS (SELECT 1 FROM saas_zernio_tiktok_outbox s WHERE
          s.tenant_id=o.tenant_id AND s.source_id=o.source_id AND s.incarnation=o.incarnation
          AND s.conversation_id=o.conversation_id AND s.state='dispatching')
       ORDER BY o.created_at,o.request_id LIMIT 1 FOR UPDATE SKIP LOCKED
    ) UPDATE saas_zernio_tiktok_outbox SET state='leased',lease_token=%s::uuid,lease_until=now()+make_interval(secs=>%s)
       WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND request_id=(SELECT request_id FROM one)
       RETURNING request_id::text,lease_token::text""",(*scope,requested,requested,str(uuid4()),lease_seconds,*scope[:2]))
    return cur.fetchone()


def authorize_dispatch(cur,tenant,source,incarnation,request_id,lease_token,*,authorize):
    """Recheck source, assignment/revision, quota/window and attached image digest.

    The callback must validate current CRM rights, employee or exact active AI
    job, provider window and local stored attachment. If the caller can't prove
    all these in a bounded local DB check the callback must decline.
    """
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    account=_fence(cur,scope)
    request_id,lease_token=_uuid(request_id),_uuid(lease_token)
    hint=_row(cur,scope,request_id,lock=None)
    if not hint or hint['incarnation']!=scope[2]:
        raise OutboxError('lease_changed')
    # Serialize competing commands for this conversation before locking their rows.
    remote=_route(cur,scope,hint['conversation_id'],lock='UPDATE')
    row=_row(cur,scope,request_id)
    if (row['state']!='leased' or row['lease_token']!=lease_token
            or row['account_id']!=account or row['provider_conversation_id']!=remote):
        raise OutboxError('lease_changed')
    command=_command(scope,row)
    if not callable(authorize) or authorize(cur,command,row['body']) is not True:
        cur.execute("""UPDATE saas_zernio_tiktok_outbox SET state='cancelled',body=NULL,lease_token=NULL,lease_until=NULL
          WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND request_id=%s::uuid""",(*scope[:2],request_id))
        return None
    cur.execute("""UPDATE saas_zernio_tiktok_outbox o SET state='dispatching',
       dispatch_deadline=clock_timestamp()+interval '90 seconds',lease_until=NULL
       WHERE o.tenant_id=%s::uuid AND o.source_id=%s::uuid AND o.request_id=%s::uuid
        AND o.incarnation=%s::uuid AND o.lease_token=%s::uuid AND o.lease_until>clock_timestamp()
        AND NOT EXISTS (SELECT 1 FROM saas_zernio_tiktok_outbox s WHERE
          s.tenant_id=o.tenant_id AND s.source_id=o.source_id AND s.incarnation=o.incarnation
          AND s.conversation_id=o.conversation_id AND s.state='dispatching')
       RETURNING dispatch_deadline""",(*scope[:2],request_id,scope[2],lease_token))
    permit=cur.fetchone()
    if not permit:
        raise OutboxError('lease_changed')
    return {'command':command,'body':row['body'],'idempotency_key':request_id,
            'dispatch_deadline':permit['dispatch_deadline']}


def record_result(cur,tenant,source,incarnation,request_id,lease_token,*,provider_message_id=None,confirmed=False,not_sent=False,verify_receipt=None):
    """Only the trusted dispatcher may report a proven non-send; no outcome is re-leased."""
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    request_id,lease_token=_uuid(request_id),_uuid(lease_token)
    if (type(confirmed) is not bool or type(not_sent) is not bool
            or confirmed and provider_message_id is None
            or not_sent and (confirmed or provider_message_id is not None)):
        raise OutboxError('invalid_provider_receipt')
    if provider_message_id is not None:
        provider_message_id=_id(provider_message_id)
        row=_row(cur,scope,request_id)
        if (not row or row['incarnation']!=scope[2] or row['state']!='dispatching'
                or row['lease_token']!=lease_token):
            raise OutboxError('lease_changed')
        if not callable(verify_receipt) or verify_receipt(cur,_command(scope,row),provider_message_id) is not True:
            raise OutboxError('unverified_provider_receipt')
    # Finishing an already-dispatched request may record its disposition after
    # cutover, but never allows new network work. It is pinned to the old token.
    if confirmed:
        # Save only a positively verified receipt, atomically with acceptance,
        # before the transient outbox payload is cleared. No send is retried.
        from tenant_zernio_automatic_history import TABLE
        cur.execute(f"""INSERT INTO {TABLE}(tenant_id,source_id,request_id,sent_at,body,sender_id)
          SELECT tenant_id,source_id,request_id,clock_timestamp(),body->>'text',actor::text
          FROM saas_zernio_tiktok_outbox
          WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND request_id=%s::uuid
            AND lease_token=%s::uuid AND state='dispatching' AND agent_ref IS NULL
            AND jsonb_typeof(body->'text')='string'
          ON CONFLICT DO NOTHING""",(*scope,request_id,lease_token))
    state='accepted' if confirmed else 'cancelled' if not_sent else 'unknown'
    cur.execute("""UPDATE saas_zernio_tiktok_outbox SET state=%s,provider_message_id=%s,body=NULL,
       lease_token=NULL,dispatch_deadline=NULL
       WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND request_id=%s::uuid
         AND lease_token=%s::uuid AND state='dispatching' RETURNING state""",
       (state,provider_message_id,*scope,request_id,lease_token))
    if not cur.fetchone():
        raise OutboxError('lease_changed')
    return state


def recover_uncertain(cur,tenant,source,incarnation):
    """Expired post-dispatch leases are terminal even when no receipt exists."""
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    cur.execute("""UPDATE saas_zernio_tiktok_outbox SET state='unknown',body=NULL,lease_token=NULL,dispatch_deadline=NULL
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
        AND state='dispatching' AND dispatch_deadline<=clock_timestamp()
      RETURNING request_id::text""",scope)
    return cur.fetchall()


def reconcile(cur,tenant,source,incarnation,account,remote,provider_message_id,*,verify_observation):
    """Match provider-native ID only. Never attach a text/time-based candidate."""
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    account,remote,mid=map(_id,(account,remote,provider_message_id))
    if (account!=_fence(cur,scope) or not callable(verify_observation) or
            verify_observation(cur,scope,account,remote,mid) is not True):
        raise OutboxError('unverified_provider_receipt')
    cur.execute("""UPDATE saas_zernio_tiktok_outbox SET state='accepted'
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
       AND account_id=%s AND provider_conversation_id=%s AND provider_message_id=%s AND state='unknown'
      RETURNING request_id::text""",(*scope,account,remote,mid))
    return cur.fetchone()


def stop(cur,tenant,source,incarnation):
    """Stop new dispatch, cancel unsent work, report attempts the cutover must drain."""
    scope=tuple(map(_uuid,(tenant,source,incarnation)))
    _fence(cur,scope,lock='UPDATE')
    cur.execute("""UPDATE saas_zernio_tiktok_send_fences SET state='stopped'
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid""",scope)
    cur.execute("""UPDATE saas_zernio_tiktok_outbox SET state='cancelled',body=NULL,lease_token=NULL,lease_until=NULL
      WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND state IN ('queued','leased')""",scope)
    cur.execute("""SELECT request_id::text FROM saas_zernio_tiktok_outbox WHERE tenant_id=%s::uuid
      AND source_id=%s::uuid AND incarnation=%s::uuid AND state='dispatching' ORDER BY request_id""",scope)
    return cur.fetchall()
