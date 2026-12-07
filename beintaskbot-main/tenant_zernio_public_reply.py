"""Unregistered one-shot public reply queue. No network, API route, or worker here."""
from dataclasses import dataclass, field
import hashlib
import os
from uuid import UUID, uuid4

from tenant_linear_policy import TenantLinearError
from tenant_zernio_comment_access import can_reply, principal
from tenant_zernio_comments import _revision
from tenant_zernio_dialog_read import _id
from tenant_zernio_webhook import Receiver, configured_receiver

ENABLED = "ZERNIO_TIKTOK_PUBLIC_REPLY_ENABLED"
_SCOPE = "tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s"
_KEY = _SCOPE + " AND request_id=%s::uuid"


@dataclass(frozen=True)
class Permit:
    request_id: str
    token: str = field(repr=False)
    account: str
    post: str
    comment: str
    text: str = field(repr=False)
    idempotency_key: str
    incarnation: str


@dataclass(frozen=True)
class ReplyProof:
    """For a trusted provider adapter only; never construct from a CRM request."""
    account: str
    post: str
    parent: str
    reply: str


def migrate(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_public_replies (
          tenant_id uuid NOT NULL, source_id uuid NOT NULL, account_id text NOT NULL,
          incarnation uuid NOT NULL, request_id uuid NOT NULL, actor bigint NOT NULL,
          post text NOT NULL, comment text NOT NULL, author_id text NOT NULL,
          first_event_id text NOT NULL, revision text NOT NULL, reply_text text NOT NULL,
          state text NOT NULL DEFAULT 'queued' CHECK (state IN
               ('queued','submitted','unknown','confirmed','cancelled')),
          submission_token uuid, submitted_at timestamptz, provider_reply_id text,
          created_at timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY(tenant_id,source_id,account_id,request_id),
          FOREIGN KEY(tenant_id,source_id,account_id,post,comment)
            REFERENCES saas_zernio_tiktok_comments
            (tenant_id,source_id,account_id,platform_post_id,platform_comment_id),
          CHECK ((state='confirmed') = (provider_reply_id IS NOT NULL)),
          CHECK ((state IN ('submitted','unknown','confirmed')) = (submission_token IS NOT NULL)),
          CHECK ((submission_token IS NULL) = (submitted_at IS NULL))
        )""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS zernio_one_unresolved_public_reply
        ON saas_zernio_tiktok_public_replies(tenant_id,source_id,account_id,post,comment)
        WHERE state IN ('queued','submitted','unknown')""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS zernio_public_reply_provider_receipt
        ON saas_zernio_tiktok_public_replies(tenant_id,source_id,account_id,post,provider_reply_id)
        WHERE provider_reply_id IS NOT NULL""")


def runtime(env=None):
    env = os.environ if env is None else env
    if env.get(ENABLED) != "1":
        return None
    fresh = configured_receiver(env)
    if fresh is None:
        return None
    # Only stale own gateway configuration is relevant; absent legacy scope is ambiguous.
    if env.get("TIKTOK_PILOT_ENABLED") == "1" and env.get("TIKTOK_PILOT_TENANT_ID") in (None,"",fresh.tenant_id):
        return None
    return fresh


def _request(value):
    try:
        parsed = UUID(value)
    except (TypeError,ValueError,AttributeError):
        raise TenantLinearError("invalid_comment_request",400) from None
    if not parsed.int or str(parsed) != value:
        raise TenantLinearError("invalid_comment_request",400)
    return value


def _require(runtime_scope):
    if type(runtime_scope) is not Receiver:
        raise TenantLinearError("public_reply_unavailable",404)
    return (runtime_scope.tenant_id,runtime_scope.source_id,runtime_scope.account_id)


def inspect_target(cur, scope, profile, post, comment, revision):
    key = _require(scope)
    current = principal(cur, profile, scope)
    inc = scope.incarnation
    if current.route != (*key, inc) or not can_reply(current):
        raise TenantLinearError("public_reply_unavailable",404)
    post,comment = _id(post),_id(comment)
    rev = _revision(key,inc,"comment",post,comment)
    if rev != revision:
        raise TenantLinearError("external_route_changed",409)
    cur.execute("""SELECT c.author_id,c.first_event_id,c.own,c.ad,c.parent_comment_id
        FROM saas_zernio_tiktok_posts p
        JOIN saas_zernio_tiktok_comments c USING(tenant_id,source_id,account_id,platform_post_id)
        WHERE p.tenant_id=%s::uuid AND p.source_id=%s::uuid AND p.account_id=%s
          AND p.platform_post_id=%s AND c.platform_comment_id=%s
          AND EXISTS (SELECT 1 FROM saas_zernio_tiktok_inbox i
              WHERE i.tenant_id=c.tenant_id AND i.source_id=c.source_id AND i.account_id=c.account_id
                AND i.incarnation=%s::uuid AND i.event_id=c.first_event_id
                AND i.kind='comment.received' AND i.state='done' AND i.live_arrival)
          FOR SHARE OF p,c""",
        (*key,post,comment,inc))
    hit = cur.fetchone()
    if not hit or hit["ad"] is not False or hit["own"] is True or not hit["author_id"]:
        raise TenantLinearError("public_reply_target_unverified",404)
    return key,inc,current,hit


def _authorization(cur, scope, profile, post, comment, revision, capability, ownership=None):
    key,inc,current,hit=inspect_target(cur,scope,profile,post,comment,revision)
    accepted=ownership(post,comment,hit) if callable(ownership) else hit["own"] is False
    if accepted is not True:
        raise TenantLinearError("public_reply_target_unverified",404)
    # A caller must provide an authoritative no-write permission/capability
    # proof for this exact route; signer/cloud reachability alone isn't enough.
    if not callable(capability) or capability(
        cur,current,*key,inc,post,comment,hit["author_id"],hit["first_event_id"]
    ) is not True:
        raise TenantLinearError("public_reply_capability_unverified",409)
    return current.actor,hit["author_id"],hit["first_event_id"]


def _row(cur,key,request):
    cur.execute(f"""SELECT incarnation::text,actor,post,comment,author_id,first_event_id,revision,reply_text,state
        FROM saas_zernio_tiktok_public_replies WHERE {_KEY}""",(*key,request))
    return cur.fetchone()


def enqueue(cur, runtime_scope, profile, *, request_id, post, comment, expected_revision, text, capability=None, ownership=None):
    key = _require(runtime_scope)
    request_id = _request(request_id)
    if not isinstance(text,str) or not text.strip() or len(text)>1000 or "\x00" in text:
        raise TenantLinearError("invalid_comment_reply",400)
    actor,author,event = _authorization(cur,runtime_scope,profile,post,comment,expected_revision,capability,ownership)
    expected = (runtime_scope.incarnation,actor,post,comment,author,event,expected_revision,text)
    cur.execute("""INSERT INTO saas_zernio_tiktok_public_replies
        (tenant_id,source_id,account_id,request_id,incarnation,actor,post,comment,author_id,first_event_id,revision,reply_text)
        VALUES (%s::uuid,%s::uuid,%s,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING""",(*key,request_id,*expected))
    row = _row(cur,key,request_id)
    if row is None:
        raise TenantLinearError("public_reply_already_in_progress",409)
    indices = ("incarnation","actor","post","comment","author_id","first_event_id","revision","reply_text")
    if tuple(row[k] for k in indices) != expected:
        raise TenantLinearError("public_reply_request_conflict",409)
    return row["state"]


def _key(key,request_id):
    return "btb-pub-" + hashlib.sha256(":".join((*key,request_id)).encode()).hexdigest()


def authorize_and_submit(connection, runtime_scope, request_id, *, capability=None, ownership=None):
    """Commit exactly one permit before any future adapter could send it."""
    key = _require(runtime_scope)
    request_id = _request(request_id)
    with connection() as conn, conn.cursor() as cur:
        row = _row(cur,key,request_id)
        if row is None or row["state"] != "queued" or row["incarnation"] != runtime_scope.incarnation:
            return None
        actor = {"tenant_id":key[0],"telegram_id":row["actor"]}
        proof = _authorization(cur,runtime_scope,actor,row["post"],row["comment"],row["revision"],capability,ownership)
        if proof != (row["actor"],row["author_id"],row["first_event_id"]):
            return None
        token = str(uuid4())
        cur.execute(f"""UPDATE saas_zernio_tiktok_public_replies
            SET state='submitted',submission_token=%s::uuid,submitted_at=clock_timestamp()
            WHERE {_KEY} AND incarnation=%s::uuid AND state='queued'
            RETURNING request_id""",(token,*key,request_id,runtime_scope.incarnation))
        if not cur.fetchone():
            return None
        permit = Permit(request_id,token,key[2],row["post"],row["comment"],row["reply_text"],
                        _key(key,request_id),runtime_scope.incarnation)
    return permit


def settle(cur, runtime_scope, permit, proof=None):
    """Finalize as confirmed only on exact positive receipt; nothing retries."""
    key = _require(runtime_scope)
    if (type(permit) is not Permit or permit.account != key[2]
            or permit.incarnation != runtime_scope.incarnation):
        raise TenantLinearError("public_reply_unavailable",404)
    provider_id = None
    if (type(proof) is ReplyProof and (proof.account,proof.post,proof.parent)==(permit.account,permit.post,permit.comment)
            and proof.reply != permit.comment):
        try:
            provider_id = _id(proof.reply)
        except TenantLinearError:
            pass
    state = "confirmed" if provider_id else "unknown"
    cur.execute(f"""UPDATE saas_zernio_tiktok_public_replies
        SET state=%s,provider_reply_id=%s WHERE {_KEY}
        AND incarnation=%s::uuid AND submission_token=%s::uuid AND state='submitted'
        AND post=%s AND comment=%s RETURNING state""",
        (state,provider_id,*key,permit.request_id,permit.incarnation,permit.token,permit.post,permit.comment))
    row = cur.fetchone()
    return row["state"] if row else None


def receipt_is_own(cur, runtime_scope, *, post, reply_id):
    """Suppress exact confirmed echoes even if the webhook omits ownership.

    Only matching provider reply ID is evidence: equal text, parent alone and
    an uncertain attempt never classify a comment as our own.
    """
    key = _require(runtime_scope)
    cur.execute(f"""SELECT 1 FROM saas_zernio_tiktok_public_replies
        WHERE {_SCOPE} AND incarnation=%s::uuid AND post=%s AND provider_reply_id=%s
        AND state='confirmed'""", (*key,runtime_scope.incarnation,_id(post),_id(reply_id)))
    return cur.fetchone() is not None
