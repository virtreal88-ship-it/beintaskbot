"""Durable TikTok lifecycle for an explicitly mapped Zernio route; no runtime registration."""
from dataclasses import dataclass
import re
from uuid import UUID

from tenant_linear_policy import TenantLinearError

STATES=frozenset(("idle","waiting","accepted","closed","dismissed"))
KEY="tenant_id=%s::uuid AND source_id=%s::uuid AND conversation_id=%s"
ARCHIVE="tiktok_legacy_archive.records"


def _error(code,status=409):
    raise TenantLinearError(code,status)


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError,TypeError):
        return _error("invalid_tiktok_route",400)


def _identifier(value):
    if not isinstance(value,str) or not 1<=len(value)<=200 or any(not 33<=ord(c)<=126 for c in value):
        return _error("invalid_tiktok_route",400)
    return value


def _actor(value,nullable=False):
    if nullable and value in (None,""):
        return None
    if type(value) is str and re.fullmatch(r"[1-9][0-9]{0,18}",value):
        value=int(value)
    if type(value) is not int or not 0<value<2**63:
        return _error("invalid_tiktok_operator",400)
    return value


def _digest(value):
    if not isinstance(value,str) or not re.fullmatch(r"[a-f0-9]{64}",value):
        return _error("archive_snapshot_unverified",409)
    return value


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_tiktok_native_archive_cohorts(
      tenant_id uuid NOT NULL,source_id uuid NOT NULL,ordinal bigint NOT NULL CHECK(ordinal>0),
      archive_digest text NOT NULL,cutover_receipt uuid NOT NULL UNIQUE,
      PRIMARY KEY(tenant_id,source_id)
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_tiktok_native_dialog_work(
      tenant_id uuid NOT NULL,source_id uuid NOT NULL,conversation_id text NOT NULL,
      state text NOT NULL CHECK(state IN ('idle','waiting','accepted','closed','dismissed')),
      operator_id bigint, revision bigint NOT NULL CHECK(revision>=0),archive_ordinal bigint NOT NULL CHECK(archive_ordinal>0),
      PRIMARY KEY(tenant_id,source_id,conversation_id),
      FOREIGN KEY(tenant_id,source_id) REFERENCES saas_tiktok_native_archive_cohorts
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_tiktok_native_dialog_work_events(
      tenant_id uuid NOT NULL,source_id uuid NOT NULL,conversation_id text NOT NULL,revision bigint NOT NULL CHECK(revision>0),
      state text NOT NULL CHECK(state IN ('waiting','accepted','closed','dismissed')),
      operator_id bigint, performed_by bigint,action text,occurred_at timestamptz NOT NULL,
      imported boolean NOT NULL,
      PRIMARY KEY(tenant_id,source_id,conversation_id,revision),
      FOREIGN KEY(tenant_id,source_id,conversation_id) REFERENCES saas_tiktok_native_dialog_work
    )""")


def pin_final_snapshot(cur,tenant,source,ordinal,archive_digest,receipt,*,verify_cutover):
    """Privileged migration step: requires trusted persisted cutover proof, not a request flag."""
    tenant,source,receipt=_uuid(tenant),_uuid(source),_uuid(receipt)
    archive_digest=_digest(archive_digest)
    if type(ordinal) is not int or ordinal<=0:
        return _error("archive_snapshot_unverified")
    cur.execute("""SELECT s.snapshot_sha FROM tiktok_legacy_archive.heads h
      JOIN tiktok_legacy_archive.snapshots s USING(tenant,account,ordinal)
      WHERE h.tenant=%s::uuid AND h.account=%s::uuid AND h.ordinal=%s AND s.complete FOR SHARE OF h,s""",
      (tenant,source,ordinal))
    row=cur.fetchone()
    if (not row or row["snapshot_sha"]!=archive_digest or not callable(verify_cutover)
            or verify_cutover(cur,tenant,source,ordinal,archive_digest,receipt) is not True):
        return _error("archive_snapshot_unverified")
    cur.execute("""INSERT INTO saas_tiktok_native_archive_cohorts(tenant_id,source_id,ordinal,archive_digest,cutover_receipt)
       VALUES(%s::uuid,%s::uuid,%s,%s,%s::uuid) ON CONFLICT DO NOTHING""",
       (tenant,source,ordinal,archive_digest,receipt))
    cur.execute("""SELECT ordinal,archive_digest,cutover_receipt::text FROM saas_tiktok_native_archive_cohorts
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid FOR SHARE""",(tenant,source))
    final=cur.fetchone()
    if not final or (final["ordinal"],final["archive_digest"],final["cutover_receipt"])!=(ordinal,archive_digest,receipt):
        return _error("archive_snapshot_changed")


@dataclass(frozen=True)
class Work:
    state:str
    operator:int|None
    revision:int

    def response(self):
        return {"state":self.state,"operator":str(self.operator) if self.operator is not None else None,
                "revision":self.revision}


def _current(cur,key,*,lock):
    cur.execute(f"""SELECT state,operator_id,revision FROM saas_tiktok_native_dialog_work WHERE {KEY}"""
       + (" FOR UPDATE" if lock else " FOR SHARE"),key)
    row=cur.fetchone()
    if not row:
        return _error("tiktok_work_unavailable")
    return Work(row["state"],row["operator_id"],row["revision"])


def hydrate_thread(cur,tenant,source,conversation):
    """Copy one exact pinned legacy thread. A replay cannot overwrite active work."""
    tenant,source=_uuid(tenant),_uuid(source)
    conversation=_identifier(conversation)
    key=(tenant,source,conversation)
    cur.execute("""SELECT c.ordinal,c.archive_digest FROM saas_tiktok_native_archive_cohorts c
      JOIN tiktok_legacy_archive.snapshots s ON (s.tenant,s.account,s.ordinal)=(c.tenant_id,c.source_id,c.ordinal)
      WHERE c.tenant_id=%s::uuid AND c.source_id=%s::uuid AND s.complete AND s.snapshot_sha=c.archive_digest FOR SHARE OF c,s""",
      (tenant,source))
    cohort=cur.fetchone()
    if not cohort:
        return _error("archive_snapshot_unverified")
    ordinal=cohort["ordinal"]
    cur.execute(f"""SELECT fields FROM {ARCHIVE}
       WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'threads')
       AND fields->>'thread'=%s LIMIT 2""",(tenant,source,ordinal,conversation))
    if len(cur.fetchall())!=1:
        return _error("archive_thread_unavailable",404)
    cur.execute(f"""SELECT fields FROM {ARCHIVE}
       WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'dialog_work')
       AND fields->>'thread'=%s LIMIT 2""",(tenant,source,ordinal,conversation))
    rows=cur.fetchall()
    if len(rows)>1:
        return _error("archive_work_invalid")
    raw=rows[0]["fields"] if rows else None
    if raw:
        if raw["state"] not in STATES-{"idle"} or type(raw["revision"]) is not int or not 0<raw["revision"]<2**63:
            return _error("archive_work_invalid")
        operator=_actor(raw.get("operator"),nullable=raw["state"]=="waiting")
        state,revision=raw["state"],raw["revision"]
    else:
        cur.execute(f"""SELECT 1 FROM {ARCHIVE}
          WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'dialog_incoming')
          AND fields->>'thread'=%s LIMIT 1""",(tenant,source,ordinal,conversation))
        state,operator,revision=("waiting" if cur.fetchone() else "idle"),None,0
    cur.execute(f"""SELECT fields FROM {ARCHIVE}
       WHERE (tenant,account,ordinal,table_name)=(%s::uuid,%s::uuid,%s,'dialog_work_events')
       AND fields->>'thread'=%s ORDER BY (fields->>'revision')::bigint""",(tenant,source,ordinal,conversation))
    events=[]
    for row in cur.fetchall():
        event=row["fields"]
        if (event["state"] not in STATES-{"idle"} or type(event["revision"]) is not int or
                event["revision"]!=len(events)+1 or type(event["occurred"]) is not int
                or not 0<event["occurred"]<2**32):
            return _error("archive_work_invalid")
        who=_actor(event.get("operator"),nullable=event["state"]=="waiting")
        events.append((event["revision"],event["state"],who,event["occurred"]))
    if revision!=len(events) or events and events[-1][:3]!=(revision,state,operator):
        return _error("archive_work_invalid")
    cur.execute("""INSERT INTO saas_tiktok_native_dialog_work(tenant_id,source_id,conversation_id,state,operator_id,revision,archive_ordinal)
       VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING 1""",
       (*key,state,operator,revision,ordinal))
    if not cur.fetchone():
        return _current(cur,key,lock=False)
    for current,state,who,at in events:
        cur.execute("""INSERT INTO saas_tiktok_native_dialog_work_events
            (tenant_id,source_id,conversation_id,revision,state,operator_id,occurred_at,imported)
            VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,to_timestamp(%s),true)""",(*key,current,state,who,at))
    return _current(cur,key,lock=False)


def _mapped_route(cur,tenant,source,incarnation,conversation):
    values=(_uuid(tenant),_uuid(source),_uuid(incarnation),_identifier(conversation))
    cur.execute("""SELECT b.account_id,r.provider_conversation_id,r.identity_receipt::text
        FROM saas_zernio_tiktok_bindings b JOIN saas_zernio_tiktok_send_routes r USING(tenant_id,source_id,incarnation)
        WHERE (b.tenant_id,b.source_id,b.incarnation,r.conversation_id)=(%s::uuid,%s::uuid,%s::uuid,%s)
          AND b.state='active' FOR SHARE OF b,r""",values)
    row=cur.fetchone()
    if not row:
        return _error("tiktok_work_mapping_unavailable")
    return (values[0],values[1],values[3]),row


def _profile(cur,tenant,source,actor,action,*,lock=False):
    from tenant_scoped_access_store import read_access_profile
    from tenant_tiktok_source import source_access,source_for
    profile=read_access_profile(cur,tenant,actor,lock=lock)
    current={**(profile or {}),"tenant_id":tenant,"telegram_id":actor}
    if (not profile or current.get("active") is not True or source_for(tenant)!=source
            or not source_access(current,action)):
        return _error("tiktok_work_unavailable",404)
    return current


def _principal(profile,tenant,source):
    if (not isinstance(profile,dict) or _uuid(profile.get("tenant_id"))!=_uuid(tenant)
            or "source_id" in profile and _uuid(profile["source_id"])!=_uuid(source)):
        return _error("tiktok_work_unavailable",404)
    return _actor(profile.get("telegram_id"))


def read(cur,profile,tenant,source,incarnation,conversation):
    actor=_principal(profile,tenant,source)
    key,_=_mapped_route(cur,tenant,source,incarnation,conversation)
    _profile(cur,*key[:2],actor,"view")
    return _current(cur,key,lock=False).response()


def _next(work,actor,action,target):
    if action=="transfer":
        if work.state!="accepted" or work.operator!=actor or target==actor or target is None:
            return _error("tiktok_work_invalid_transfer")
        return "accepted",target
    if action=="close":
        if work.state!="accepted" or work.operator!=actor:
            return _error("tiktok_work_not_assigned")
        return "closed",actor
    if action=="dismiss":
        if work.state not in ("waiting","idle"):
            return _error("tiktok_work_changed")
        return "dismissed",actor
    if action=="accept" and work.state!="accepted":
        return "accepted",actor
    if action=="start" and work.state in ("closed","dismissed","idle"):
        return "accepted",actor
    return _error("tiktok_work_changed")


def transition(cur,profile,tenant,source,incarnation,conversation,action,expected_revision,*,target=None):
    actor=_principal(profile,tenant,source)
    if (type(expected_revision) is not int or not 0<=expected_revision<2**63-1
            or action not in {"accept","start","close","dismiss","transfer"}
            or (action=="transfer")!=(target is not None)):
        return _error("invalid_tiktok_work",400)
    key,_=_mapped_route(cur,tenant,source,incarnation,conversation)
    # Keep the same lock order as send dispatch: binding, mapping, then work.
    work=_current(cur,key,lock=True)
    current=_profile(cur,*key[:2],actor,"update",lock=True)
    if work.revision!=expected_revision:
        return _error("tiktok_work_changed")
    target=_actor(target) if target is not None else None
    state,who=_next(work,actor,action,target)
    if target is not None:
        _profile(cur,*key[:2],target,"update")
        if current.get("role")!="owner":
            from tenant_dialog_presence import is_transfer_online
            if not is_transfer_online(cur,key[0],target,source_channel=None,lock=False,online_only=True):
                return _error("tiktok_work_invalid_transfer")
    next_revision=expected_revision+1
    cur.execute(f"""UPDATE saas_tiktok_native_dialog_work SET state=%s,operator_id=%s,revision=%s WHERE {KEY}""",
                (state,who,next_revision,*key))
    cur.execute("""INSERT INTO saas_tiktok_native_dialog_work_events
        (tenant_id,source_id,conversation_id,revision,state,operator_id,performed_by,action,occurred_at,imported)
        VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,clock_timestamp(),false)""",
        (*key,next_revision,state,who,actor,action))
    return Work(state,who,next_revision).response()


def authorize_human_send(cur,cmd,body):
    """Existing outbox authorize callback; AI needs independently proven authorization."""
    if cmd.agent_ref is not None or cmd.agent_version is not None:
        return False
    try:
        key,now=_mapped_route(cur,cmd.tenant,cmd.source,cmd.incarnation,cmd.conversation)
        work=_current(cur,key,lock=False)
        _profile(cur,*key[:2],cmd.actor,"update",lock=True)
        return ((now["account_id"],now["provider_conversation_id"])==(cmd.account,cmd.provider_conversation)
                and work==Work("accepted",cmd.actor,cmd.work_revision))
    except TenantLinearError:
        return False
