"""Offline reconciliation of exact TikTok Direct identity; does not alter CRM links."""
from hashlib import sha256
import json
import re

from tenant_external_dialog_route import attest, route_key
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _id, _rev, _uuid

_NATIVE=re.compile(r"[1-9][0-9]{0,29}")


def _native(value):
    return isinstance(value,str) and _NATIVE.fullmatch(value) is not None


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_dialog_mappings (
        tenant_id UUID NOT NULL,source_id UUID NOT NULL,account_id TEXT NOT NULL,
        incarnation UUID NOT NULL,archive_ordinal BIGINT NOT NULL,new_thread TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('matched','unresolved','conflict')),
        reason TEXT NOT NULL,evidence_count INTEGER NOT NULL,evidence_digest TEXT,
        old_thread TEXT,old_revision TEXT,new_revision TEXT NOT NULL,
        PRIMARY KEY(tenant_id,source_id,account_id,incarnation,archive_ordinal,new_thread),
        FOREIGN KEY(tenant_id,source_id,account_id)
            REFERENCES saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE,
        CHECK ((status='matched')=(old_thread IS NOT NULL AND old_revision IS NOT NULL))
    )""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS zernio_tiktok_mapping_reverse
        ON saas_zernio_tiktok_dialog_mappings(tenant_id,source_id,account_id,incarnation,archive_ordinal,old_thread)
        WHERE status='matched'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS tiktok_legacy_message_identity ON tiktok_legacy_archive.records
        (tenant,account,ordinal,(fields->>'message')) WHERE table_name='messages'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS zernio_tiktok_native_message_identity
        ON saas_zernio_tiktok_messages(tenant_id,source_id,account_id,platform_message_id)""")


_SCOPE="tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s"
_ARC="tenant=%s::uuid AND account=%s::uuid AND ordinal=%s"


def reconcile(cur,tenant,source,account,incarnation,new_thread,*,namespace_verified=None):
    """Trusted migration job only. Caller commits; returns an explicit scoped observation.

    namespace_verified must affirm this exact binding and snapshot (not merely
    documentation or provider display name), including provenance of numeric
    platformMessageId and participantId. No active or verified head => no alias.
    Invoke again after a published head, reconnect, or changed evidence; never
    use this observational table as user authority or as a legacy CRM mutation.
    """
    tenant,source,incarnation=_uuid(tenant),_uuid(source),_uuid(incarnation)
    account,new_thread=_id(account),_id(new_thread)
    scope=(tenant,source,account)
    cur.execute(f"""SELECT 1 AS active FROM saas_zernio_tiktok_bindings WHERE {_SCOPE}
       AND incarnation=%s::uuid AND state='active' FOR UPDATE""",(*scope,incarnation))
    if not cur.fetchone():
        return {"status":"unresolved","reason":"binding_not_active"}
    cur.execute("""SELECT h.ordinal FROM tiktok_legacy_archive.heads h
       JOIN tiktok_legacy_archive.snapshots s USING(tenant,account,ordinal)
       WHERE h.tenant=%s::uuid AND h.account=%s::uuid AND s.complete FOR SHARE OF h,s""",(tenant,source))
    head=cur.fetchone()
    if not head:
        return {"status":"unresolved","reason":"no_completed_archive"}
    ordinal=head["ordinal"]
    arc=(tenant,source,ordinal)
    new_revision=_rev(scope,incarnation,new_thread)
    key=(*scope,incarnation,ordinal,new_thread)
    cur.execute(f"""SELECT participant_id FROM saas_zernio_tiktok_conversations WHERE {_SCOPE}
       AND conversation_id=%s""",(*scope,new_thread))
    projected=cur.fetchone()
    if not projected:
        return {"status":"unresolved","reason":"shadow_thread_missing"}

    def record(status,reason,ids=(),old=None,old_revision=None):
        digest=sha256(json.dumps(sorted(set(ids)),separators=(",",":")).encode()).hexdigest() if ids else None
        cur.execute("""INSERT INTO saas_zernio_tiktok_dialog_mappings
          (tenant_id,source_id,account_id,incarnation,archive_ordinal,new_thread,status,reason,evidence_count,
           evidence_digest,old_thread,old_revision,new_revision)
          VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s)
          ON CONFLICT (tenant_id,source_id,account_id,incarnation,archive_ordinal,new_thread) DO UPDATE
          SET status=excluded.status,reason=excluded.reason,evidence_count=excluded.evidence_count,
              evidence_digest=excluded.evidence_digest,old_thread=excluded.old_thread,old_revision=excluded.old_revision""",
          (*key,status,reason,len(set(ids)),digest,old,old_revision,new_revision))
        result={"status":status,"reason":reason,"archive_ordinal":ordinal,"new_revision":new_revision}
        if status=="matched":
            result.update(old_route={"provider":"tiktok","channel_id":source,"conversation_id":old,"lead_id":0},
                          old_revision=old_revision)
        return result

    if not callable(namespace_verified) or namespace_verified(tenant,source,account,incarnation,ordinal) is not True:
        return record("unresolved","native_namespace_unverified")

    # Two-way uniqueness: every exact cross-provider native-ID observation
    # touching either side of the candidate must be confined to that same pair.
    # Bound the witness to the old head; shared identifiers in outgoing rows
    # cannot validate a match and conflicting direction disqualifies the pair.
    def overlaps(column,thread):
        condition={"new":"m.conversation_id","old":"(a.fields->>'thread')"}[column]
        cur.execute(f"""SELECT a.fields->>'thread' AS old,m.conversation_id AS new,
           m.platform_message_id AS id,a.fields->>'outgoing' AS outgoing,m.direction
           FROM saas_zernio_tiktok_messages m JOIN tiktok_legacy_archive.records a
             ON a.fields->>'message'=m.platform_message_id AND a.table_name='messages'
           WHERE (m.tenant_id,m.source_id,m.account_id)=(%s::uuid,%s::uuid,%s)
             AND (a.tenant,a.account,a.ordinal)=(%s::uuid,%s::uuid,%s)
             AND {condition}=%s AND m.platform_message_id ~ '^[1-9][0-9]{{0,29}}$'
           LIMIT 10001""",(*scope,*arc,thread))
        return cur.fetchall()

    forward=overlaps("new",new_thread)
    incoming=[r for r in forward if r["outgoing"] in ("0","false") and r["direction"]=="incoming"]
    if not incoming:
        return record("unresolved","no_shared_incoming_id")
    ids=[r["id"] for r in incoming]
    old=incoming[0]["old"]
    def clean(observations):
        return (0<len(observations)<=10000
                and len({r["id"] for r in observations})==len(observations)
                and all(r["old"]==old and r["new"]==new_thread
                        and ((r["direction"]=="incoming" and r["outgoing"] in ("0","false"))
                          or (r["direction"]=="outgoing" and r["outgoing"] in ("1","true"))) for r in observations))
    if not old or not clean(forward) or not clean(overlaps("old",old)):
        return record("conflict","ambiguous_native_message",ids)

    def fields(table,thread=None):
        where=" AND fields->>'thread'=%s" if thread is not None else ""
        cur.execute(f"""SELECT fields FROM tiktok_legacy_archive.records WHERE {_ARC}
            AND table_name=%s {where} LIMIT 2""",(*arc,table,*(() if thread is None else (thread,))))
        return [r["fields"] for r in cur.fetchall()]

    generations,peers,threads=fields("account_generations"),fields("thread_peers",old),fields("threads",old)
    if (len(generations),len(peers),len(threads))!=(1,1,1):
        return record("unresolved","legacy_route_unproven",ids)
    generation=generations[0].get("generation")
    peer=peers[0].get("peer")
    try:
        canonical=route_key({"provider":"tiktok","channel_id":source,"conversation_id":old,"lead_id":0})
        proof=attest(canonical,{"thread":old,"peer":peer,"generation":generation})
    except TenantLinearError:
        return record("unresolved","legacy_route_unproven",ids)

    cur.execute(f"""SELECT fields->>'uid' AS uid,fields->>'peer' AS peer
        FROM tiktok_legacy_archive.records WHERE {_ARC} AND table_name='dm_peer_identity'
        AND fields->>'generation'=%s AND fields->>'thread'=%s LIMIT 2""",(*arc,generation,old))
    witnesses=cur.fetchall()
    if len(witnesses)>1 or (witnesses and (witnesses[0]["peer"]!=peer or witnesses[0]["uid"]=="")):
        return record("conflict","ambiguous_legacy_participant",ids)
    uid=witnesses[0]["uid"] if witnesses else None
    pid=projected["participant_id"]
    if _native(uid) and _native(pid):
        if uid!=pid:
            return record("conflict","native_participant_mismatch",ids)
        cur.execute(f"""SELECT 1 FROM tiktok_legacy_archive.records WHERE {_ARC}
            AND table_name='dm_peer_identity' AND fields->>'generation'=%s AND fields->>'uid'=%s
            AND fields->>'thread'<>%s LIMIT 1""",(*arc,generation,uid,old))
        duplicate_old=bool(cur.fetchone())
        cur.execute(f"""SELECT 1 FROM saas_zernio_tiktok_conversations WHERE {_SCOPE}
           AND participant_id=%s AND conversation_id<>%s LIMIT 1""",(*scope,pid,new_thread))
        if duplicate_old or cur.fetchone():
            return record("conflict","ambiguous_native_participant",ids)

    return record("matched","unique_native_incoming",ids,old,proof["source_revision"])
