"""Retain exact, positively confirmed outgoing text replies; never sends a message."""
import asyncio
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from tenant_zernio_client import APIError, ProtocolError, _date, _id

TABLE = "saas_zernio_tiktok_automatic_history"
def _joins(cur):
    cur.execute("SELECT to_regclass('saas_zernio_tiktok_automatic_turns') IS NOT NULL AS present")
    if not cur.fetchone()['present']:
        return """LEFT JOIN LATERAL (SELECT NULL::timestamptz AS inbound_at,
          NULL::text AS state,NULL::text AS conversation_id,false AS repeat_contact) a ON TRUE
          JOIN saas_zernio_tiktok_bindings b ON
          (b.tenant_id,b.source_id,b.incarnation,b.account_id)=(o.tenant_id,o.source_id,o.incarnation,o.account_id)"""
    cur.execute("SELECT to_regclass('saas_ai_follow_up_live') IS NOT NULL AS present")
    repeat = """
      UNION ALL
      SELECT original.inbound_at,'sent',f.conversation_id,true
      FROM saas_ai_follow_up_live f JOIN saas_zernio_tiktok_automatic_turns original
        ON original.tenant_id=f.tenant_id AND original.source_id=f.channel_id
        AND original.request_id::text=COALESCE(f.context->>'original_request',f.source_id) AND original.conversation_id=f.conversation_id
      WHERE (f.tenant_id,f.channel_id,f.id,f.agent_id,f.conversation_id)=
            (o.tenant_id,o.source_id,o.request_id,o.agent_ref,o.conversation_id)
        AND original.incarnation=o.incarnation AND original.account_id=o.account_id AND original.state='sent'
        AND f.context @> '{"repeat_contact":true,"adapter":"zernio_direct","attempted":true}'
        AND f.context->>'source_revision'=o.incarnation::text AND f.context->>'account_id'=o.account_id
    """ if cur.fetchone()['present'] else ''
    return f"""
      LEFT JOIN LATERAL (
        SELECT initial.inbound_at,initial.state,initial.conversation_id,false AS repeat_contact
        FROM saas_zernio_tiktok_automatic_turns initial
        WHERE (initial.tenant_id,initial.source_id,initial.incarnation,initial.account_id,initial.request_id)=
              (o.tenant_id,o.source_id,o.incarnation,o.account_id,o.request_id)
        {repeat}
      ) a ON TRUE
      JOIN saas_zernio_tiktok_bindings b ON
        (b.tenant_id,b.source_id,b.incarnation,b.account_id)=(o.tenant_id,o.source_id,o.incarnation,o.account_id)
    """

PROOF = """
 o.state='accepted' AND o.provider_message_id IS NOT NULL
 AND o.provider_conversation_id=o.conversation_id AND b.state='active'
 AND ((o.agent_ref IS NOT NULL AND a.state='sent' AND o.conversation_id=a.conversation_id
       AND a.inbound_at>=b.activated_at)
      OR (o.agent_ref IS NULL AND o.actor>0 AND o.created_at>=b.activated_at))
"""
MISSING = """
 NOT EXISTS (SELECT 1 FROM saas_zernio_tiktok_messages m
 WHERE (m.tenant_id,m.source_id,m.account_id,m.conversation_id)=
       (o.tenant_id,o.source_id,o.account_id,o.conversation_id)
 AND m.direction='outgoing'
 AND o.provider_message_id IN (m.platform_message_id,m.zernio_message_id))
"""

def provision(cur):
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
      tenant_id uuid NOT NULL, source_id uuid NOT NULL, request_id uuid NOT NULL,
      sent_at timestamptz NOT NULL, body text NOT NULL, sender_id text NOT NULL,
      PRIMARY KEY(tenant_id,source_id,request_id),
      FOREIGN KEY(tenant_id,source_id,request_id)
        REFERENCES saas_zernio_tiktok_outbox(tenant_id,source_id,request_id) ON DELETE CASCADE)""")


def ready(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS available",(TABLE,))
    return bool((cur.fetchone() or {}).get("available"))


def _scope(receiver):
    return (*receiver.scope,receiver.account_id)


def candidates(cur, receiver):
    if not ready(cur):
        return []
    joins=_joins(cur)
    cur.execute(f"""SELECT o.request_id::text,o.conversation_id,o.provider_message_id,
         o.payload_digest,CASE WHEN o.agent_ref IS NULL THEN o.created_at - interval '5 seconds'
         ELSE a.inbound_at END AS inbound_at,o.created_at
      FROM saas_zernio_tiktok_outbox o {joins}
      WHERE o.tenant_id=%s::uuid AND o.source_id=%s::uuid AND o.incarnation=%s::uuid
        AND o.account_id=%s AND o.created_at>now()-interval '24 hours' AND {PROOF} AND {MISSING}
        AND NOT EXISTS (SELECT 1 FROM {TABLE} h WHERE
        (h.tenant_id,h.source_id,h.request_id)=(o.tenant_id,o.source_id,o.request_id))
      ORDER BY o.created_at DESC LIMIT 8""",_scope(receiver))
    return cur.fetchall()


def _utc(stamp):
    return _date(stamp) if isinstance(stamp,str) else stamp


def verified_message(page, candidate, account, *, now):
    rows=page.get("messages") if type(page) is dict else None
    if not isinstance(rows,list):
        return None
    matches=[r for r in rows if type(r) is dict and r.get("id")==candidate["provider_message_id"]]
    if len(matches)!=1:
        return None
    row=matches[0]
    if (row.get("accountId")!=account or row.get("conversationId")!=candidate["conversation_id"]
        or row.get("platform")!="tiktok" or row.get("direction")!="outgoing"
        or row.get("isDeleted") is True or row.get("attachments")!=[]):
        return None
    try:
        body=row.get("message")
        if not isinstance(body,str) or not body or "\x00" in body or len(body.encode())>1000:
            return None
        if sha256(json.dumps({"text":body},sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()!=candidate["payload_digest"]:
            return None
        stamp=_date(row.get("sentAt"))
        if not max(_utc(candidate["inbound_at"]),_utc(candidate["created_at"])-timedelta(seconds=5))<=stamp<=now:
            return None
        return stamp,body,_id(row.get("senderId"))
    except (ProtocolError,TypeError,ValueError):
        return None


def _save(cur, receiver, candidate, message):
    joins=_joins(cur)
    cur.execute(f"""INSERT INTO {TABLE}(tenant_id,source_id,request_id,sent_at,body,sender_id)
      SELECT o.tenant_id,o.source_id,o.request_id,%s,%s,%s FROM saas_zernio_tiktok_outbox o {joins}
      WHERE o.tenant_id=%s::uuid AND o.source_id=%s::uuid AND o.incarnation=%s::uuid AND o.account_id=%s
        AND o.request_id=%s::uuid AND o.conversation_id=%s AND o.provider_message_id=%s
        AND o.payload_digest=%s AND {PROOF} AND {MISSING}
      ON CONFLICT DO NOTHING RETURNING request_id""",
      (*message,*_scope(receiver),candidate["request_id"],candidate["conversation_id"],
       candidate["provider_message_id"],candidate["payload_digest"]))
    return cur.fetchone() is not None


async def reconcile(receiver, client, transaction):
    if client.account_id!=receiver.account_id:
        return
    rows=await transaction(lambda cur:candidates(cur,receiver))
    pages={}
    for row in rows:
        thread=row["conversation_id"]
        if thread not in pages:
            try:
                async with asyncio.timeout(4):
                    pages[thread]=await client.list_messages(thread,limit=30)
            except (APIError,ProtocolError,TimeoutError,OSError,ValueError):
                pages[thread]=None
        parsed=verified_message(pages[thread],row,receiver.account_id,now=datetime.now(timezone.utc))
        if parsed is not None:
            await transaction(lambda cur:_save(cur,receiver,row,parsed))


def history_union(cur,scope,incarnation,thread,*,include_zernio_alias=False,include_attribution=False):
    """Only append inside an already-authorized detail query, before paging."""
    if not ready(cur):
        return "",(),""
    joins=_joins(cur)
    # An accepted repeat may already be in canonical webhook history; the
    # recovery table only contains sends whose webhook was missing at readback.
    # When there is no recovery row, keep the existing ID and paging timestamp.
    attribution = ",a.repeat_contact" if include_attribution else ""
    matching_history = "LEFT JOIN" if include_attribution else "JOIN"
    history_required = "AND (h.request_id IS NOT NULL OR a.repeat_contact)" if include_attribution else ""
    stable = f"""LEFT JOIN LATERAL (
       SELECT CASE WHEN h.request_id IS NOT NULL THEN o.provider_message_id END AS stable_id,
              h.sent_at AS stable_at{attribution}
       FROM saas_zernio_tiktok_outbox o {matching_history} {TABLE} h USING(tenant_id,source_id,request_id)
       {joins}
       WHERE (o.tenant_id,o.source_id,o.account_id,o.conversation_id)=
             (m.tenant_id,m.source_id,m.account_id,m.conversation_id)
         AND o.incarnation=%s::uuid AND o.provider_conversation_id=m.conversation_id
         AND m.direction='outgoing' AND {PROOF}
         AND o.provider_message_id IN (m.platform_message_id,m.zernio_message_id)
       {history_required}
       ORDER BY (h.request_id IS NOT NULL) DESC,o.created_at DESC LIMIT 1
       ) reply_key ON TRUE"""
    alias = ",o.provider_message_id" if include_zernio_alias else ""
    return f"""UNION ALL
       SELECT o.provider_message_id{alias},'outgoing',h.sent_at,h.body,h.sender_id,NULL,'[]'::jsonb{attribution}
       FROM {TABLE} h JOIN saas_zernio_tiktok_outbox o USING(tenant_id,source_id,request_id)
       {joins}
       WHERE o.tenant_id=%s::uuid AND o.source_id=%s::uuid AND o.account_id=%s AND o.incarnation=%s::uuid
         AND o.conversation_id=%s AND {PROOF} AND {MISSING}
    """,(*scope,incarnation,thread),stable

