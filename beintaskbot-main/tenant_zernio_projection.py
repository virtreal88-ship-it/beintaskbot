"""Shadow projection for exact-account TikTok events.

No mapping to legacy CRM routes, AI, unread writes or outgoing API operations.
All functions take an existing PostgreSQL transaction cursor.
"""
from dataclasses import dataclass
from datetime import datetime
import hmac
from hashlib import sha256
from uuid import UUID

from tenant_zernio_client import Comment, Event, Message, _date, _decode, _parse_comment, _parse_message


class ProjectionError(ValueError):
    pass


@dataclass(frozen=True)
class Projection:
    kind: str
    inserted: bool
    live_observation: bool
    native_id: str | None


def migrate(cur):
    # Apply after tenant_zernio_inbox.migrate; one account is bound to the
    # existing internal source. Keep history across the same account reconnect.
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_conversations (
        tenant_id UUID NOT NULL,source_id UUID NOT NULL,account_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,participant_id TEXT,
        first_seen_at TIMESTAMPTZ NOT NULL,last_message_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY(tenant_id,source_id,account_id,conversation_id),
        FOREIGN KEY(tenant_id,source_id,account_id)
           REFERENCES saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_messages (
        tenant_id UUID NOT NULL,source_id UUID NOT NULL,account_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,platform_message_id TEXT NOT NULL,zernio_message_id TEXT NOT NULL,
        direction TEXT NOT NULL CHECK(direction IN ('incoming','outgoing')),sent_at TIMESTAMPTZ NOT NULL,
        body TEXT,sender_id TEXT NOT NULL,sent_via TEXT,quote_id TEXT,metadata_type TEXT,standby BOOLEAN NOT NULL,
        attachments JSONB NOT NULL,first_event_id TEXT NOT NULL,first_observed_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY(tenant_id,source_id,account_id,conversation_id,platform_message_id),
        UNIQUE(tenant_id,source_id,account_id,zernio_message_id),
        FOREIGN KEY(tenant_id,source_id,account_id,conversation_id)
           REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS zernio_tiktok_shadow_message_time
          ON saas_zernio_tiktok_messages(tenant_id,source_id,account_id,conversation_id,sent_at,platform_message_id)""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_posts (
        tenant_id UUID NOT NULL,source_id UUID NOT NULL,account_id TEXT NOT NULL,
        platform_post_id TEXT NOT NULL,zernio_post_id TEXT,first_seen_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY(tenant_id,source_id,account_id,platform_post_id),
        UNIQUE(tenant_id,source_id,account_id,zernio_post_id),
        FOREIGN KEY(tenant_id,source_id,account_id)
           REFERENCES saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_comments (
        tenant_id UUID NOT NULL,source_id UUID NOT NULL,account_id TEXT NOT NULL,
        platform_post_id TEXT NOT NULL,platform_comment_id TEXT NOT NULL,parent_comment_id TEXT,
        author_id TEXT NOT NULL,body TEXT NOT NULL,created_at TIMESTAMPTZ NOT NULL,
        own BOOLEAN,ad BOOLEAN NOT NULL,first_event_id TEXT NOT NULL,first_observed_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY(tenant_id,source_id,account_id,platform_post_id,platform_comment_id),
        FOREIGN KEY(tenant_id,source_id,account_id,platform_post_id)
           REFERENCES saas_zernio_tiktok_posts(tenant_id,source_id,account_id,platform_post_id) ON DELETE CASCADE
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS zernio_tiktok_shadow_comment_time
          ON saas_zernio_tiktok_comments(tenant_id,source_id,account_id,platform_post_id,created_at,platform_comment_id)""")

    from tenant_zernio_unread import provision
    provision(cur)


_SCOPE = "tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s"


def _scope(tenant, source, account):
    return str(UUID(str(tenant))), str(UUID(str(source))), account


def _guard(value, limit, *, nullable=False):
    if nullable and value is None:
        return
    if not isinstance(value,str) or "\x00" in value or len(value.encode("utf-8"))>limit:
        raise ProjectionError("projection_field_bounds")


def _clock(value):
    return value if isinstance(value,datetime) else _date(value)


def _project_message(cur, scope, event):
    import json

    msg = event.item
    for value in (msg.conversation_id,msg.platform_message_id,msg.message_id,msg.sender_id):
        _guard(value,512)
    for value in (msg.participant_id,msg.quote_id,msg.metadata_type):
        _guard(value,512,nullable=True)
    _guard(msg.text,96000,nullable=True)
    t = "saas_zernio_tiktok_conversations"
    cur.execute(f"""INSERT INTO {t}
        (tenant_id,source_id,account_id,conversation_id,participant_id,first_seen_at,last_message_at)
        VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s)
        ON CONFLICT(tenant_id,source_id,account_id,conversation_id) DO UPDATE
        SET participant_id=coalesce({t}.participant_id,EXCLUDED.participant_id)
        WHERE {t}.participant_id IS NULL OR EXCLUDED.participant_id IS NULL
           OR {t}.participant_id=EXCLUDED.participant_id RETURNING conversation_id""",
        (*scope,msg.conversation_id,msg.participant_id,event.occurred_at,msg.sent_at))
    if cur.fetchone() is None:
        raise ProjectionError("conversation_participant_changed")
    # Retain normalized attachment descriptors and positions. Remote URLs are
    # not stable identifiers nor a safe default for client display/fetch.
    assets = [{"kind": asset.kind, "mime": asset.mime, "remote_available": asset.remote_url is not None}
              for asset in msg.attachments]
    p = (*scope,msg.conversation_id,msg.platform_message_id,msg.message_id)
    cur.execute("""INSERT INTO saas_zernio_tiktok_messages
       (tenant_id,source_id,account_id,conversation_id,platform_message_id,zernio_message_id,direction,
        sent_at,body,sender_id,sent_via,quote_id,metadata_type,standby,attachments,first_event_id,first_observed_at)
       VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)
       ON CONFLICT DO NOTHING RETURNING platform_message_id""",
       (*p,msg.direction,msg.sent_at,msg.text,msg.sender_id,msg.sent_via,msg.quote_id,msg.metadata_type,msg.standby,
        json.dumps(assets),event.event_id,event.occurred_at))
    inserted = cur.fetchone() is not None
    if not inserted:
        cur.execute(f"""SELECT zernio_message_id,direction,sent_at,sender_id,body FROM saas_zernio_tiktok_messages
            WHERE {_SCOPE} AND conversation_id=%s AND platform_message_id=%s""", p[:-1])
        old = cur.fetchone()
        if (not old or (old["zernio_message_id"],old["direction"],_clock(old["sent_at"]),old["sender_id"],old["body"])
                != (msg.message_id,msg.direction,msg.sent_at,msg.sender_id,msg.text)):
            raise ProjectionError("message_identity_conflict")
    else:
        cur.execute(f"""UPDATE {t} SET last_message_at=greatest(last_message_at,%s)
          WHERE {_SCOPE} AND conversation_id=%s""", (msg.sent_at,*scope,msg.conversation_id))
    return inserted,msg.platform_message_id,msg.sent_at


def _project_comment(cur, scope, event):
    c = event.item
    for value in (c.post_id,c.comment_id,c.author_id):
        _guard(value,512)
    for value in (c.zernio_post_id,c.parent_id):
        _guard(value,512,nullable=True)
    _guard(c.text,96000)
    t = "saas_zernio_tiktok_posts"
    cur.execute(f"""INSERT INTO {t} (tenant_id,source_id,account_id,platform_post_id,zernio_post_id,first_seen_at)
        VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (*scope,c.post_id,c.zernio_post_id,event.occurred_at))
    cur.execute(f"SELECT zernio_post_id FROM {t} WHERE {_SCOPE} AND platform_post_id=%s FOR UPDATE",
        (*scope,c.post_id))
    post = cur.fetchone()
    if not post or post["zernio_post_id"] not in (None,c.zernio_post_id) and c.zernio_post_id is not None:
        raise ProjectionError("post_identity_conflict")
    if post["zernio_post_id"] is None and c.zernio_post_id is not None:
        # Never steal a mapped Zernio post ID from another native post.
        cur.execute(f"""SELECT platform_post_id FROM {t} WHERE {_SCOPE} AND zernio_post_id=%s""",
                    (*scope,c.zernio_post_id))
        linked = cur.fetchone()
        if linked and linked["platform_post_id"] != c.post_id:
            raise ProjectionError("post_identity_conflict")
        cur.execute(f"""UPDATE {t} SET zernio_post_id=%s WHERE {_SCOPE} AND platform_post_id=%s""",
                    (c.zernio_post_id,*scope,c.post_id))
    key = (*scope,c.post_id,c.comment_id)
    table = "saas_zernio_tiktok_comments"
    cur.execute(f"""INSERT INTO {table}
        (tenant_id,source_id,account_id,platform_post_id,platform_comment_id,parent_comment_id,author_id,body,
         created_at,own,ad,first_event_id,first_observed_at)
        VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING platform_comment_id""",
        (*key,c.parent_id,c.author_id,c.text,c.created_at,c.own,c.ad,event.event_id,event.occurred_at))
    inserted = cur.fetchone() is not None
    if not inserted:
        cur.execute(f"""SELECT parent_comment_id,author_id,body,created_at,own FROM {table}
            WHERE {_SCOPE} AND platform_post_id=%s AND platform_comment_id=%s FOR UPDATE""", key)
        old = cur.fetchone()
        if (not old or (old["parent_comment_id"],old["author_id"],old["body"],_clock(old["created_at"]))
                != (c.parent_id,c.author_id,c.text,c.created_at)
                or old["own"] is not None and c.own is not None and old["own"] != c.own):
            raise ProjectionError("comment_identity_conflict")
        if old["own"] is None and c.own is not None:
            cur.execute(f"""UPDATE {table} SET own=%s
                WHERE {_SCOPE} AND platform_post_id=%s AND platform_comment_id=%s""", (c.own,*key))
    return inserted,c.comment_id,c.created_at


def project(cur, tenant_id, source_id, expected_account, event, *, live_arrival=False, activated_at=None, received_at=None):
    """Project a typed verified record, not arbitrary source JSON.

    live_observation describes first genuine post-cutover observation only.
    It does not authorize triage or an AI send.
    """
    if type(event) is not Event or event.test or event.account_id != expected_account:
        raise ProjectionError("unverified_event")
    if event.kind == "account.disconnected" and event.item is None:
        raise ProjectionError("connection_event_requires_orchestrator")
    if event.truncated:
        raise ProjectionError("full_provider_payload_required")
    scope = _scope(tenant_id,source_id,expected_account)
    if event.kind in ("message.received","message.sent") and type(event.item) is Message:
        inserted,native_id,occurred = _project_message(cur,scope,event)
    elif event.kind == "comment.received" and type(event.item) is Comment:
        inserted,native_id,occurred = _project_comment(cur,scope,event)
    else:
        raise ProjectionError("invalid_event_kind")
    live = (inserted and live_arrival is True and activated_at is not None and received_at is not None
            and _clock(activated_at) <= occurred <= _clock(received_at)
            and _clock(activated_at) <= event.occurred_at <= _clock(received_at))
    return Projection(event.kind,inserted,live,native_id)


def _parse_lease(raw, event_id, kind, account_id):
    """Re-normalize the exact body whose digest the verified ingress wrote."""
    data = _decode(raw)
    if (data.get("id"),data.get("event")) != (event_id,kind) or data.get("test") is True:
        raise ProjectionError("inbox_envelope_changed")
    account = data.get("account")
    if not isinstance(account,dict):
        raise ProjectionError("invalid_event_account")
    claimed = account.get("accountId", account.get("id")) if kind == "comment.received" else account.get("accountId")
    if claimed != account_id or account.get("id") not in (None,account_id) or account.get("platform","tiktok") != "tiktok":
        raise ProjectionError("foreign_event_account")
    if kind == "comment.received":
        item = _parse_comment(data)
    elif kind in ("message.received","message.sent"):
        item = _parse_message(data,kind)
    else:
        raise ProjectionError("invalid_event_kind")
    return Event(event_id,kind,account_id,_date(data.get("timestamp")),item,False,data.get("truncated") is True)


def project_lease(cur, tenant_id, source_id, incarnation, event_id, lease_token, *, on_projected=None):
    """Verify committed ingress bytes and finish exactly this lease atomically."""
    from tenant_zernio_inbox import finish,lock_lease

    lease = lock_lease(cur,tenant_id,source_id,incarnation,event_id,lease_token)
    cur.execute("""SELECT i.body_digest,i.received_at,b.activated_at,b.account_id
        FROM saas_zernio_tiktok_inbox i JOIN saas_zernio_tiktok_bindings b
        USING(tenant_id,source_id,account_id,incarnation)
        WHERE i.tenant_id=%s::uuid AND i.source_id=%s::uuid AND i.incarnation=%s::uuid AND i.event_id=%s
          AND b.state='active'""",(tenant_id,source_id,incarnation,event_id))
    current = cur.fetchone()
    if not current or not isinstance(lease["body"], (bytes,memoryview)):
        raise ProjectionError("unverified_event")
    raw = bytes(lease["body"])
    digest = sha256(raw).hexdigest()
    if not hmac.compare_digest(digest,current["body_digest"]):
        raise ProjectionError("inbox_body_changed")
    # Ingress verified the external HMAC *before* writing this exact raw body.
    # Internal decoding is deliberately available only through a locked lease,
    # not through a public 'preverified' flag in the provider parser.
    event = _parse_lease(raw,event_id,lease["kind"],current["account_id"])
    result = project(cur,tenant_id,source_id,current["account_id"],event,live_arrival=lease["live_arrival"],
                     activated_at=current["activated_at"],received_at=current["received_at"])
    finish(cur,tenant_id,source_id,incarnation,event_id,lease_token,success=True)
    if on_projected is not None:
        on_projected(cur,event,result)
    return result


def lookup_message(cur,tenant_id,source_id,account_id,conversation_id,platform_message_id):
    """No cross-account/cross-thread inference. Returns only exact native matches."""
    cur.execute(f"""SELECT platform_message_id,zernio_message_id,direction,sent_at
         FROM saas_zernio_tiktok_messages WHERE {_SCOPE}
         AND conversation_id=%s AND platform_message_id=%s""",
         (*_scope(tenant_id,source_id,account_id),conversation_id,platform_message_id))
    return cur.fetchone()
