"""Read-only TikTok shadow pages. Not authority for sending or legacy CRM links."""
from datetime import datetime
import hashlib
import json
from uuid import UUID

from tenant_linear_policy import TenantLinearError


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (TypeError, ValueError):
        raise TenantLinearError("dialog_unavailable",404) from None


def _id(value):
    if not isinstance(value,str) or not 1<=len(value.encode("utf-8"))<=512 or any(ord(c)<33 for c in value):
        raise TenantLinearError("invalid_shadow_page",400)
    return value


def _deny():
    raise TenantLinearError("dialog_unavailable",404)


def _context(cur,profile,source,account,incarnation,*,fresh_scope=None):
    from tenant_scoped_access_store import read_access_profile
    from tenant_scoped_access import ACTIVE_TENANT_STATUSES
    from tenant_tiktok_source import source_access,source_for
    from tenant_zernio_webhook import Receiver

    try:
        tenant=_uuid(profile["tenant_id"])
        actor=int(profile["telegram_id"])
        source=_uuid(source)
        incarnation=_uuid(incarnation)
    except (KeyError,TypeError,ValueError,OverflowError):
        return _deny()
    if not 0<actor<2**63:
        return _deny()
    if fresh_scope is None:
        if source_for(tenant)!=source:
            return _deny()
    elif (type(fresh_scope) is not Receiver or
            (tenant,source,incarnation,account)!=(*fresh_scope.scope,fresh_scope.account_id)):
        return _deny()
    current=read_access_profile(cur,tenant,actor,lock=True)
    if (not current or current.get("active") is not True
            or str(current.get("tenant_id"))!=tenant
            or fresh_scope is not None and current.get("tenant_status") not in ACTIVE_TENANT_STATUSES):
        return _deny()
    if fresh_scope is not None:
        if current.get("role")!="owner":
            return _deny()
    elif not source_access({**current,"telegram_id":actor},"view"):
        return _deny()
    cur.execute("""SELECT account_id FROM saas_zernio_tiktok_bindings WHERE
        tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND incarnation=%s::uuid
        AND state='active' FOR SHARE""",(tenant,source,_id(account),incarnation))
    if not cur.fetchone():
        return _deny()
    return ((tenant,source,account),incarnation,current)


def _rev(scope,incarnation,thread):
    # Use a namespace unlike legacy gateway attestations. Not a legacy mapping.
    return hashlib.sha256(json.dumps(["zernio-tiktok-shadow-v1",*scope,incarnation,thread],
        separators=(",",":")).encode()).hexdigest()


def _limit(value):
    if type(value) is not int or not 1<=value<=100:
        raise TenantLinearError("invalid_shadow_page",400)
    return value


_SCOPE="tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s"


def list_dialogs(cur,profile,source,account,incarnation,*,limit=30,before=None,fresh_scope=None):
    """Owner pilot list only until authoritative employee queue visibility is wired."""
    scope,inc,current=_context(cur,profile,source,account,incarnation,fresh_scope=fresh_scope)
    if current["role"]!="owner":
        return _deny()
    limit=_limit(limit)
    clause=""
    params=()
    if before is not None:
        stamp,ident=_cursor(before,_rev(scope,inc,None))
        clause="AND (last_message_at,conversation_id)<(%s,%s)"
        params=(stamp,ident)
    cur.execute(f"""SELECT conversation_id,last_message_at FROM saas_zernio_tiktok_conversations
       WHERE {_SCOPE} {clause} ORDER BY last_message_at DESC,conversation_id DESC LIMIT %s""",
       (*scope,*params,limit+1))
    seen=cur.fetchall()
    rows=[{"thread":r["conversation_id"],"title":None,"last_message_at":_time(r["last_message_at"]),
           "journal_source_revision":_rev(scope,inc,r["conversation_id"]),
           "read_only":True,"can_reply":False} for r in seen[:limit]]
    last=seen[limit-1] if len(seen)>limit else None
    return {"dialogs":rows,"next_before":_key(_rev(scope,inc,None),last["last_message_at"],last["conversation_id"])
            if last else None,"shadow":True,"archive":False,"history_complete":False}


def _time(value):
    return value.isoformat() if isinstance(value,datetime) else value


def _key(revision,stamp,ident):
    return {"revision":revision,"at":_time(stamp),"id":ident}


def _cursor(value,revision):
    if not isinstance(value,dict) or value.keys()!={"revision","at","id"}:
        raise TenantLinearError("invalid_shadow_page",400)
    if value["revision"]!=revision:
        raise TenantLinearError("external_route_changed",409)
    try:
        if not isinstance(value["at"],str) or len(value["at"])>64:
            raise ValueError
        stamp=datetime.fromisoformat(value["at"])
        if stamp.utcoffset() is None or not 2<=stamp.year<=9998:
            raise ValueError
    except (ValueError,OverflowError):
        raise TenantLinearError("invalid_shadow_page",400) from None
    return stamp,_id(value["id"])


def history(cur,profile,source,account,incarnation,thread,*,expected_revision=None,before=None,after=None,limit=50,
            authorize_thread=None,fresh_scope=None):
    """Newest/tail/older shadow page; authorization is rechecked on every request.

    Staff are denied unless the caller wires current, authoritative route/work access.
    The trusted callback takes (cur,current_profile,source,account,thread,revision),
    must return True explicitly and must not infer any mapping to the old Gateway.
    """
    scope,inc,current=_context(cur,profile,source,account,incarnation,fresh_scope=fresh_scope)
    thread=_id(thread)
    revision=_rev(scope,inc,thread)
    if current["role"]!="owner" and (authorize_thread is None
            or authorize_thread(cur,current,source,account,thread,revision) is not True):
        return _deny()
    if expected_revision is not None and expected_revision!=revision:
        raise TenantLinearError("external_route_changed",409)
    limit=_limit(limit)
    if before is not None and after is not None:
        raise TenantLinearError("invalid_shadow_page",400)
    cur.execute(f"""SELECT 1 FROM saas_zernio_tiktok_conversations
         WHERE {_SCOPE} AND conversation_id=%s""",(*scope,thread))
    if not cur.fetchone():
        return _deny()
    clause=""
    params=()
    latest_first=after is None
    direction="DESC" if latest_first else "ASC"
    if before is not None or after is not None:
        params=_cursor(before if latest_first else after,revision)
        clause="AND (sent_at,platform_message_id)"+("<" if latest_first else ">")+"(%s,%s)"
    cur.execute(f"""SELECT platform_message_id,direction,sent_at,body,sender_id,quote_id,attachments
         FROM saas_zernio_tiktok_messages WHERE {_SCOPE} AND conversation_id=%s {clause}
         ORDER BY sent_at {direction},platform_message_id {direction} LIMIT %s""",
         (*scope,thread,*params,limit+1))
    seen=cur.fetchall()
    more=len(seen)>limit
    rows=seen[:limit]
    if latest_first:
        rows.reverse()
    messages=[]
    for r in rows:
        media=[{"kind":a.get("kind"),"mime":a.get("mime"),"available":False} for a in (r["attachments"] or [])]
        messages.append({"message":r["platform_message_id"],"sender":r["sender_id"],
                         "body":r["body"],"outgoing":int(r["direction"]=="outgoing"),
                         "sent_at":_time(r["sent_at"]),"quoted_id":r["quote_id"],
                         "attachments":media,"media_ready":False})
    def key(row):
        return _key(revision,row["sent_at"],row["platform_message_id"])
    return {"thread":thread,"messages":messages,"title":None,"read_only":True,"can_reply":False,
            "journal_source_revision":revision,"earlier_available":latest_first and more,
            "next_before":key(rows[0]) if latest_first and more else None,
            "next_after":key(rows[-1]) if rows else None,
            "more_after":not latest_first and more,"shadow":True,"archive":False,"history_complete":False}
