"""Read-only TikTok shadow pages. Not authority for sending or legacy CRM links."""
from datetime import datetime
import hashlib
import json
from uuid import UUID

from tenant_linear_policy import TenantLinearError
from tenant_zernio_automatic_history import history_union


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


def _work_events(cur, scope, incarnation, thread):
    from tenant_zernio_direct_work import EVENTS
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(EVENTS,))
    if not cur.fetchone()["ready"]:
        return []
    cur.execute(f"""SELECT e.id::text,e.action,e.created_at,m.display_name
        FROM {EVENTS} e LEFT JOIN saas_tenant_members m
          ON m.tenant_id=e.tenant_id AND m.telegram_id=e.actor_id
        WHERE e.tenant_id=%s::uuid AND e.source_id=%s::uuid AND e.account_id=%s
          AND e.incarnation=%s::uuid AND e.conversation_id=%s
        ORDER BY e.created_at,e.id LIMIT 60""",(*scope,incarnation,thread))
    kinds={"accept":"dialog_accept","close":"dialog_close","start":"dialog_start","dismiss":"dialog_dismiss"}
    return [{"id":"tiktok-work:"+row["id"],"kind":kinds[row["action"]],
             "at":_time(row["created_at"]),"employee_name":str(row["display_name"] or "").strip()[:120]}
            for row in cur.fetchall()]


def _queue_states(queue):
    return {"new": ["waiting"], "active": ["accepted"], "completed": ["closed","dismissed"]}.get(queue)


def _contact_filter(alias):
    # Contact links refer to the current incarnation and a hash of the provider conversation ID.
    return f"""EXISTS(SELECT 1 FROM saas_crm_native_contact_conversations link
      WHERE link.tenant_id={alias}.tenant_id AND link.channel_id={alias}.source_id
        AND link.provider='tiktok' AND link.contact_id=%s::uuid
        AND link.conversation_id='zernio:'||%s::text||':'||
          encode(sha256(convert_to({alias}.conversation_id,'UTF8')),'hex'))"""

def _age_revision(scope,inc,identity,profile,age,queue,contact_id):
    if age=='all':
        return _rev(scope,inc,identity)
    from tenant_new_company_priority import settings
    config=settings(profile)
    return _rev(scope, inc, ['company-age', identity, profile['telegram_id'],
                              age,config['enabled'],config['days'],queue,contact_id])


def _bounded_status_page(cur, profile, receiver, seen, size, limit, age):
    """Advance the raw cursor even on an empty, bounded matching page."""
    if age=='all':
        return seen[:limit], seen[limit-1] if len(seen)>limit else None
    from tenant_zernio_company_priority import classify_authorized_threads
    if receiver is None:
        return _deny()
    eligible=seen[:size]
    statuses=classify_authorized_threads(cur,profile,receiver,[r['conversation_id'] for r in eligible])
    matched=[r for r in eligible if statuses.get(r['conversation_id'])==age]
    if len(matched)>limit:
        return matched[:limit],matched[limit-1]
    return matched,eligible[-1] if len(seen)>size else None


def list_dialogs(cur,profile,source,account,incarnation,*,limit=30,before=None,fresh_scope=None,queue=None,contact_id=None,company_age="all",unread_only=False):
    """Owner pilot list only until authoritative employee queue visibility is wired."""
    scope,inc,current=_context(cur,profile,source,account,incarnation,fresh_scope=fresh_scope)
    if current["role"]!="owner":
        return _deny()
    limit=_limit(limit)
    size=limit if company_age=='all' else 100
    revision=_age_revision(scope,inc,None,profile,company_age,queue,contact_id)
    if unread_only:
        revision=_rev(scope,inc,['unread',revision,current['telegram_id'],queue,contact_id])
    clause=""
    params=()
    if before is not None:
        stamp,ident=_cursor(before,revision)
        clause="AND (last_message_at,conversation_id)<(%s,%s)"
        params=(stamp,ident)
    if contact_id:
        clause+=' AND '+_contact_filter('c')
        params+=(contact_id,inc)
    if states:=_queue_states(queue):
        from tenant_zernio_direct_work import TABLE, ready
        if not ready(cur):
            return {"dialogs":[],"next_before":None,"shadow":True,"archive":False,"history_complete":False}
        clause+=f""" AND EXISTS(SELECT 1 FROM {TABLE} w WHERE
            (w.tenant_id,w.source_id,w.account_id,w.conversation_id)=
            (c.tenant_id,c.source_id,c.account_id,c.conversation_id)
            AND w.incarnation=%s::uuid AND w.state=ANY(%s::text[]))"""
        params+=(inc,states)
    if unread_only:
        from tenant_zernio_unread import list_predicate
        predicate, unread_params=list_predicate(cur,'c',current['telegram_id'],inc)
        clause+=" AND "+predicate
        params+=unread_params
    cur.execute(f"""SELECT conversation_id,last_message_at FROM saas_zernio_tiktok_conversations c
       WHERE {_SCOPE} {clause} ORDER BY last_message_at DESC,conversation_id DESC LIMIT %s""",
       (*scope,*params,size+1))
    selected,last=_bounded_status_page(cur,profile,fresh_scope,cur.fetchall(),size,limit,company_age)
    rows=[{"thread":r["conversation_id"],"title":None,"last_message_at":_time(r["last_message_at"]),
           "journal_source_revision":_rev(scope,inc,r["conversation_id"]),
           "read_only":True,"can_reply":False} for r in selected]
    from tenant_zernio_unread import enrich
    enrich(cur,(*scope,inc),int(profile['telegram_id']),{'dialogs':rows})
    return {"dialogs":rows,"next_before":_key(revision,last["last_message_at"],last["conversation_id"])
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
    extra,extra_params,stable=history_union(cur,scope,inc,thread,include_attribution=True)
    msg_id="coalesce(reply_key.stable_id,m.platform_message_id)" if stable else "m.platform_message_id"
    stamp="coalesce(reply_key.stable_at,m.sent_at)" if stable else "m.sent_at"
    repeat="coalesce(reply_key.repeat_contact,false)" if stable else "false"
    cur.execute(f"""SELECT * FROM (
         SELECT {msg_id} AS platform_message_id,m.direction,{stamp} AS sent_at,m.body,m.sender_id,m.quote_id,m.attachments,
                {repeat} AS repeat_contact
         FROM saas_zernio_tiktok_messages m {stable} WHERE {_SCOPE} AND conversation_id=%s
         {extra}
         ) detail WHERE TRUE {clause}
         ORDER BY sent_at {direction},platform_message_id {direction} LIMIT %s""",
         (*((inc,) if stable else ()),*scope,thread,*extra_params,*params,limit+1))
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
                         "attachments":media,"media_ready":False,
                         **({"author_type":"ai","automation_kind":"repeat_contact"} if r.get("repeat_contact") else {})})
    def key(row):
        return _key(revision,row["sent_at"],row["platform_message_id"])
    from tenant_zernio_unread import ready as unread_ready
    from tenant_ai_dialog_activity import tiktok_page as ai_tiktok_page
    ai_activity=ai_tiktok_page(cur,scope[0],scope[1],thread,inc,
                               [row["message"] for row in messages])
    return {"thread":thread,"messages":messages,"title":None,"read_only":True,"can_reply":False,
            "operator_events":_work_events(cur,scope,inc,thread),
            **ai_activity,
            "read_tracking":unread_ready(cur),
            "journal_source_revision":revision,"earlier_available":latest_first and more,
            "next_before":key(rows[0]) if latest_first and more else None,
            "next_after":key(rows[-1]) if rows else None,
            "more_after":not latest_first and more,"shadow":True,"archive":False,"history_complete":False}


# The message row doesn't yet record the first incarnation separately. An
# identical event ID can be received again after a reconnect (the inbox PK
# includes incarnation). Treat the witness as ambiguous if ANY retained other
# incarnation has that ID; do not silently upgrade old data to the new ACL.
# Read-only staff access relies on retaining prior ingress identity rows; a
# future cleanup must add an immutable first-incarnation marker before pruning.
_STAFF_MESSAGE_PROOF = """
  EXISTS (SELECT 1 FROM saas_zernio_tiktok_inbox i
          WHERE i.tenant_id=m.tenant_id AND i.source_id=m.source_id AND i.account_id=m.account_id
            AND i.incarnation=b.incarnation AND i.event_id=m.first_event_id
            AND i.state='done' AND i.live_arrival AND NOT m.standby
            AND i.kind=CASE m.direction WHEN 'incoming' THEN 'message.received' ELSE 'message.sent' END
            AND m.sent_at BETWEEN b.activated_at AND i.received_at
            AND m.first_observed_at BETWEEN b.activated_at AND i.received_at
            AND NOT EXISTS (SELECT 1 FROM saas_zernio_tiktok_inbox alias
                            WHERE alias.tenant_id=i.tenant_id AND alias.source_id=i.source_id
                              AND alias.account_id=i.account_id AND alias.event_id=i.event_id
                              AND alias.incarnation<>i.incarnation))
"""

_STAFF_BINDING = """SELECT tenant_id,source_id,account_id,incarnation,activated_at
    FROM saas_zernio_tiktok_bindings
    WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s
      AND incarnation=%s::uuid AND state='active' AND activated_at IS NOT NULL"""


def _staff(cur, profile, receiver):
    from tenant_zernio_direct_work import ready
    from tenant_zernio_staff_access import principal
    subject = principal(cur, profile, receiver.source_id, receiver.account_id, receiver.incarnation,
                        receiver=receiver)
    if subject.owner or not ready(cur):
        _deny()
    return subject


def staff_list_dialogs(cur, profile, receiver, *, limit=30, before=None, queue=None, contact_id=None, company_age="all",unread_only=False):
    """Texts, status and ordering come only from the current eligible queue."""
    from tenant_zernio_staff_access import list_visibility
    subject = _staff(cur, profile, receiver)
    limit = _limit(limit)
    size=limit if company_age=='all' else 100
    revision = _age_revision(subject.route[:3],subject.incarnation,["staff-read-queue",subject.actor],
                             profile,company_age,queue,contact_id)
    if unread_only:
        revision=_rev(subject.route[:3],subject.incarnation,['unread',revision,subject.actor,queue,contact_id])
    visibility, visibility_params = list_visibility(subject)
    if unread_only:
        from tenant_zernio_unread import list_predicate
        predicate, unread_params=list_predicate(cur,'w',subject.actor,subject.incarnation)
        visibility=f"({visibility}) AND "+predicate
        visibility_params=(*visibility_params,*unread_params)
    if contact_id:
        visibility = f'({visibility}) AND '+_contact_filter('w')
        visibility_params = (*visibility_params,contact_id,subject.incarnation)
    if states:=_queue_states(queue):
        visibility=f"({visibility}) AND w.state=ANY(%s::text[])"
        visibility_params=(*visibility_params,states)
    before_params, before_clause = (), ""
    if before is not None:
        before_params = _cursor(before,revision)
        before_clause = "WHERE (latest.sent_at,w.conversation_id)<(%s,%s)"
    cur.execute(f"""WITH binding AS ({_STAFF_BINDING}),
       eligible AS MATERIALIZED (
           SELECT w.* FROM saas_zernio_tiktok_direct_work w JOIN binding b
             USING(tenant_id,source_id,account_id,incarnation) WHERE {visibility})
       SELECT w.conversation_id,w.state,latest.sent_at,left(latest.body,160) AS preview
       FROM eligible w CROSS JOIN binding b
       JOIN LATERAL (
           SELECT m.sent_at,m.body FROM saas_zernio_tiktok_messages m
           WHERE (m.tenant_id,m.source_id,m.account_id,m.conversation_id)
                 =(w.tenant_id,w.source_id,w.account_id,w.conversation_id)
             AND {_STAFF_MESSAGE_PROOF}
           ORDER BY m.sent_at DESC,m.platform_message_id DESC LIMIT 1
       ) latest ON TRUE
       {before_clause}
       ORDER BY latest.sent_at DESC,w.conversation_id DESC LIMIT %s""",
       (*subject.route,*visibility_params,*before_params,size+1))
    selected,last=_bounded_status_page(cur,profile,receiver,cur.fetchall(),size,limit,company_age)
    rows = [{"thread":r["conversation_id"],"title":None,"preview":r["preview"],
             "last_message_at":_time(r["sent_at"]),"journal_source_revision":subject.revision(r["conversation_id"]),
             "read_only":True,"can_reply":False,"work_state":r["state"]} for r in selected]
    from tenant_zernio_unread import enrich
    enrich(cur,(*subject.route[:3],subject.incarnation),subject.actor,{'dialogs':rows})
    return {"dialogs":rows,"next_before":_key(revision,last["sent_at"],last["conversation_id"]) if last else None,
            "shadow":True,"archive":False,"history_complete":False}


def staff_history(cur, profile, receiver, thread, *, expected_revision=None, before=None, after=None, limit=50, offer_work=False):
    """Exact current Zernio Direct history; no staff mutations or archive.

    Roster and route/work entitlement are checked again on every page, and
    every returned row needs a nonambiguous signed current-epoch witness.
    """
    from tenant_zernio_staff_access import route_work, work_payload
    subject = _staff(cur, profile, receiver)
    thread = _id(thread)
    work = route_work(cur, subject, thread, expected_revision=expected_revision)
    revision = subject.revision(thread)
    if before is not None and after is not None:
        raise TenantLinearError("invalid_shadow_page",400)
    limit = _limit(limit)
    cursor_params, clause = (), ""
    latest_first = after is None
    direction = "DESC" if latest_first else "ASC"
    if before is not None or after is not None:
        cursor_params = _cursor(before if latest_first else after,revision)
        clause = "AND (sent_at,platform_message_id)"+("<" if latest_first else ">")+"(%s,%s)"
    extra,extra_params,stable=history_union(cur,subject.route[:3],subject.incarnation,thread,include_attribution=True)
    msg_id="coalesce(reply_key.stable_id,m.platform_message_id)" if stable else "m.platform_message_id"
    stamp="coalesce(reply_key.stable_at,m.sent_at)" if stable else "m.sent_at"
    repeat="coalesce(reply_key.repeat_contact,false)" if stable else "false"
    cur.execute(f"""WITH binding AS ({_STAFF_BINDING})
        SELECT * FROM (
        SELECT {msg_id} AS platform_message_id,m.direction,{stamp} AS sent_at,m.body,m.sender_id,m.quote_id,m.attachments,
                {repeat} AS repeat_contact
        FROM saas_zernio_tiktok_messages m JOIN binding b USING(tenant_id,source_id,account_id) {stable}
        WHERE m.conversation_id=%s AND {_STAFF_MESSAGE_PROOF}
        {extra}
        ) detail WHERE TRUE {clause}
        ORDER BY sent_at {direction},platform_message_id {direction} LIMIT %s""",
        (*subject.route,*((subject.incarnation,) if stable else ()),thread,*extra_params,*cursor_params,limit+1))
    seen = cur.fetchall()
    rows = seen[:limit]
    if latest_first:
        rows.reverse()
    # Do not expose references to unproven/older messages (including IDs).
    visible = {r["platform_message_id"] for r in rows}
    messages = []
    for row in rows:
        media = [{"kind":a.get("kind"),"mime":a.get("mime"),"available":False} for a in (row["attachments"] or [])]
        messages.append({"message":row["platform_message_id"],"sender":row["sender_id"],"body":row["body"],
            "outgoing":int(row["direction"]=="outgoing"),"sent_at":_time(row["sent_at"]),
            "quoted_id":row["quote_id"] if row["quote_id"] in visible else None,"attachments":media,"media_ready":False,
            **({"author_type":"ai","automation_kind":"repeat_contact"} if row.get("repeat_contact") else {})})

    def key(row):
        return _key(revision,row["sent_at"],row["platform_message_id"])
    from tenant_zernio_unread import ready as unread_ready
    from tenant_ai_dialog_activity import tiktok_page as ai_tiktok_page
    ai_activity=ai_tiktok_page(cur,subject.route[0],subject.route[1],thread,subject.incarnation,
                               [row["message"] for row in messages])
    return {"thread":thread,"messages":messages,"title":None,"read_only":True,"can_reply":False,
            "operator_events":_work_events(cur,subject.route[:3],subject.incarnation,thread),
            **ai_activity,
            "read_tracking":unread_ready(cur),
            "work_state":work["state"],"journal_source_revision":revision,
            **({"staff_work":True,**work_payload(subject,work)} if offer_work else {"work_actions":[]}),
            "earlier_available":latest_first and len(seen)>limit,
            "next_before":key(rows[0]) if latest_first and len(seen)>limit else None,
            "next_after":key(rows[-1]) if rows else None,"more_after":not latest_first and len(seen)>limit,
            "shadow":True,"archive":False,"history_complete":False}
