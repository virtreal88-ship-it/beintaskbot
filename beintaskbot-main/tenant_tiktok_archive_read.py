"""Read the verified legacy TikTok archive without using or calling its Gateway."""
from hashlib import sha256
import json
import re
import math
from uuid import UUID

from tenant_external_dialog_route import attest, route_key
from tenant_linear_policy import TenantLinearError

MAX_MEDIA = 12 * 1024 * 1024
MEDIA = frozenset(("audio/mpeg","audio/mp4","audio/ogg","audio/webm","audio/wav",
                   "video/mp4","video/webm","image/jpeg","image/png","image/webp","image/gif"))
RECORDS = "tiktok_legacy_archive.records"


def _deny():
    raise TenantLinearError("dialog_unavailable",404)


def _access(cur,profile,channel):
    from tenant_scoped_access_store import read_access_profile
    from tenant_tiktok_source import source_access,source_for

    try:
        tenant=str(UUID(str(profile["tenant_id"])))
        actor=int(profile["telegram_id"])
        channel=str(UUID(str(channel)))
    except (KeyError,ValueError,TypeError):
        return _deny()
    if not 0 < actor < 2**63 or channel!=source_for(tenant):
        return _deny()
    current=read_access_profile(cur,tenant,actor,lock=False)
    if (not current or current.get("active") is not True
            or not source_access({**current,"tenant_id":tenant,"telegram_id":actor},"view")):
        return _deny()
    return tenant,actor,channel


def _find(cur,tenant,channel,ordinal,table,thread):
    cur.execute(f"""SELECT fields FROM {RECORDS} WHERE (tenant,account,ordinal,table_name)=
       (%s::uuid,%s::uuid,%s,%s) AND fields->>'thread'=%s LIMIT 2""",(tenant,channel,ordinal,table,thread))
    found=cur.fetchall()
    if len(found)>1:
        return _deny()
    return found[0]["fields"] if found else None


def _proof(cur,profile,route,expected_revision,expected_scope=None):
    tenant,actor,channel=_access(cur,profile,route["channel_id"])
    # Read only the immutable cohort approved by the cutover receipt, not the
    # latest import head (a staging/final-delta import can move that head).
    cur.execute("""SELECT c.ordinal,c.archive_digest FROM saas_tiktok_native_archive_cohorts c
         JOIN tiktok_legacy_archive.snapshots s ON (s.tenant,s.account,s.ordinal)=
                (c.tenant_id,c.source_id,c.ordinal)
         WHERE c.tenant_id=%s::uuid AND c.source_id=%s::uuid AND s.complete
           AND s.snapshot_sha=c.archive_digest""",(tenant,channel))
    row=cur.fetchone()
    if not row or not re.fullmatch(r"[a-f0-9]{64}",row["archive_digest"]):
        return _deny()
    ordinal=row["ordinal"]
    thread=route["conversation_id"]
    if not _find(cur,tenant,channel,ordinal,"threads",thread):
        return _deny()
    peer=_find(cur,tenant,channel,ordinal,"thread_peers",thread)
    if not peer or not peer.get("peer"):
        return _deny()
    cur.execute(f"""SELECT fields->>'generation' AS generation FROM {RECORDS}
        WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'account_generations') LIMIT 2""",
        (tenant,channel,ordinal))
    generations=cur.fetchall()
    if len(generations)!=1:
        return _deny()
    remote={"thread":thread,"peer":peer["peer"],"generation":generations[0]["generation"]}
    phone=_find(cur,tenant,channel,ordinal,"verified_phones",thread)
    if phone and phone.get("peer")==peer["peer"]:
        remote.update(confirmed_phone=phone.get("phone"),phone_origin="tiktok_contact_card")
    proof=attest(route,remote)
    if expected_revision is not None and proof["source_revision"]!=expected_revision:
        raise TenantLinearError("external_route_changed",409)
    # Document links keep their exact historic revision. Warehouse/pane proof
    # is instead domain-separated by actor and the pinned immutable version.
    scope=sha256(json.dumps(["tiktok-legacy-archive/v1",tenant,actor,channel,thread,
        proof["source_revision"],ordinal,row["archive_digest"]],separators=(",",":")).encode()).hexdigest()
    if expected_scope is not None and expected_scope!=scope:
        raise TenantLinearError("external_route_changed",409)
    return (tenant,actor,channel,ordinal,{**proof,"archive_scope":scope})


def proof(cur,profile,route,*,expected_revision=None):
    """Returns the existing immutable account/peer proof for old CRM links."""
    route=route_key(route)
    if route["provider"]!="tiktok":
        return _deny()
    return _proof(cur,profile,route,expected_revision)[-1]


def _cursor(value):
    if value is None:
        return None
    if (type(value) not in (int,float) or not math.isfinite(value)
            or not -2**53 < value < 2**53):
        raise TenantLinearError("invalid_archive_cursor",400)
    return value


def history(cur,profile,route,*,before=None,after=None,limit=50,expected_revision=None,expected_scope=None):
    """Original message IDs and positions, within one published snapshot ordinal."""
    route=route_key(route)
    if route["provider"]!="tiktok":
        return _deny()
    before,after=_cursor(before),_cursor(after)
    if type(limit) is not int or not 1<=limit<=100 or before is not None and after is not None:
        raise TenantLinearError("invalid_archive_cursor",400)
    tenant,actor,channel,ordinal,known=_proof(cur,profile,route,expected_revision,expected_scope)
    thread=route["conversation_id"]
    select_older=after is None
    predicate=(" AND (fields->>'position')::double precision<%s" if before is not None else
               " AND (fields->>'position')::double precision>%s" if after is not None else "")
    order="DESC" if select_older else "ASC"
    cursor=(before if before is not None else after)
    cur.execute(f"""WITH page AS (
      SELECT tenant,account,ordinal,fields
      FROM {RECORDS} WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'messages')
      AND fields->>'thread'=%s {predicate}
      ORDER BY (fields->>'position')::double precision {order},fields->>'message' {order} LIMIT %s
    ) SELECT p.fields AS entry,q.fields AS quote,a.fields AS media,a.payload_sha IS NOT NULL AS media_ready,
      EXISTS(SELECT 1 FROM {RECORDS} i WHERE (i.tenant,i.account,i.ordinal)=(p.tenant,p.account,p.ordinal)
        AND i.table_name='dialog_incoming' AND i.fields->>'thread'=p.fields->>'thread'
        AND (i.fields->>'position')::double precision=(p.fields->>'position')::double precision) AS incoming
    FROM page p LEFT JOIN {RECORDS} q ON (q.tenant,q.account,q.ordinal)=(p.tenant,p.account,p.ordinal)
      AND q.table_name='message_quotes' AND q.fields->>'thread'=p.fields->>'thread'
      AND q.fields->>'message'=p.fields->>'message'
    LEFT JOIN {RECORDS} a ON (a.tenant,a.account,a.ordinal)=(p.tenant,p.account,p.ordinal)
      AND a.table_name='message_media' AND a.fields->>'thread'=p.fields->>'thread'
      AND a.fields->>'message'=p.fields->>'message'
    ORDER BY (p.fields->>'position')::double precision {order},p.fields->>'message' {order}""",
    (tenant,channel,ordinal,thread,*(() if cursor is None else (cursor,)),limit+1))
    raw=cur.fetchall()
    messages=[]
    for row in raw[:limit]:
        m,q,a = row["entry"],row["quote"] or {},row["media"] or {}
        messages.append({"sequence":m["position"],"message":m["message"],"sender":m["sender"],"body":m["body"],
                         "outgoing":int(m["outgoing"]),"sent_at":m.get("sent_at"),"quote":q.get("body"),
                         "quoted_id":q.get("quoted_id"),"media_kind":a.get("kind"),"share_url":a.get("share_url"),
                         "media_ready":bool(row["media_ready"] and a.get("mime") in MEDIA),
                         "new_incoming":False,"archive_incoming":bool(row["incoming"])})
    if select_older:
        messages.reverse()
    thread_info=_find(cur,tenant,channel,ordinal,"threads",thread)
    stored=_find(cur,tenant,channel,ordinal,"dialog_work",thread) or {}
    cur.execute(f"""SELECT fields->>'position' AS position FROM {RECORDS}
       WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'dialog_reads')
       AND fields->>'thread'=%s AND fields->>'operator'=%s""",(tenant,channel,ordinal,thread,str(actor)))
    through=cur.fetchone()
    return {"messages":messages,"title":thread_info.get("title"),"read_only":True,"can_reply":False,
            "read_through":float(through["position"]) if through else 0,
            "work":{"state":stored.get("state","idle"),"operator":stored.get("operator"),
                    "revision":stored.get("revision",0)},
            "earlier_available":select_older and len(raw)>limit,
            "independent_read_scope":known["archive_scope"],
            "journal_source_revision":known["source_revision"],"archive":True}


def media(cur,profile,route,message=None,*,expected_revision=None,expected_scope=None,avatar=False):
    """Authorized bytes from the exact completed snapshot. Never returns a URL."""
    route=route_key(route)
    if (route["provider"]!="tiktok" or (avatar and message is not None) or not avatar and
        (not isinstance(message,str) or not 1<=len(message)<=200 or any(ord(c)<33 for c in message))):
        return _deny()
    tenant,_,channel,ordinal,_=_proof(cur,profile,route,expected_revision,expected_scope)
    table="peer_avatars" if avatar else "message_media"
    cur.execute(f"""SELECT payload,payload_sha,fields->>'mime' AS mime FROM {RECORDS}
        WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,%s)
        AND fields->>'thread'=%s AND (%s OR fields->>'message'=%s)
        AND octet_length(payload) BETWEEN 1 AND %s LIMIT 2""",
        (tenant,channel,ordinal,table,route["conversation_id"],avatar,message,128*1024 if avatar else MAX_MEDIA))
    rows=cur.fetchall()
    if len(rows)!=1:
        return _deny()
    row=rows[0]
    data=bytes(row["payload"])
    mime="image/png" if avatar else row["mime"]
    if (mime not in MEDIA or sha256(data).hexdigest()!=row["payload_sha"]
            or (avatar and not data.startswith(b"\x89PNG\r\n\x1a\n"))):
        raise TenantLinearError("archive_media_integrity_failed",502)
    return mime,data
