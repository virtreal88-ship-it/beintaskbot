"""Fresh TikTok Direct work state, independent of legacy/archive and sending."""
from datetime import datetime

from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _context, _deny, _id
from tenant_zernio_webhook import Receiver

KEY = "tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND incarnation=%s::uuid AND conversation_id=%s"
TABLE = "saas_zernio_tiktok_direct_work"
EVENTS = "saas_zernio_tiktok_direct_work_events"


def migrate(cur):
    """Explicit provisioning step after the signed inbox and projection schema."""
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        tenant_id uuid NOT NULL, source_id uuid NOT NULL, account_id text NOT NULL,
        incarnation uuid NOT NULL, conversation_id text NOT NULL,
        state text NOT NULL CHECK (state IN ('waiting','accepted','closed','dismissed')),
        operator_id bigint CHECK (operator_id > 0), revision bigint NOT NULL CHECK (revision > 0),
        last_inbound_at timestamptz NOT NULL, last_inbound_id text NOT NULL,
        ended_at timestamptz,
        CHECK ((state IN ('closed','dismissed')) = (ended_at IS NOT NULL)),
        CHECK ((state IN ('accepted','closed')) = (operator_id IS NOT NULL)),
        PRIMARY KEY(tenant_id,source_id,account_id,incarnation,conversation_id),
        FOREIGN KEY(tenant_id,source_id,account_id,conversation_id)
          REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id)
          ON DELETE CASCADE
    )""")
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {EVENTS} (
        id uuid PRIMARY KEY, tenant_id uuid NOT NULL, source_id uuid NOT NULL,
        account_id text NOT NULL, incarnation uuid NOT NULL, conversation_id text NOT NULL,
        actor_id bigint NOT NULL, action text NOT NULL CHECK(action IN ('accept','close','dismiss','start')),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        FOREIGN KEY(tenant_id,source_id,account_id,conversation_id)
          REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id)
          ON DELETE CASCADE
    )""")
    cur.execute(f"""CREATE INDEX IF NOT EXISTS zernio_tiktok_direct_work_events_route_idx
        ON {EVENTS}(tenant_id,source_id,account_id,incarnation,conversation_id,created_at,id)""")


FLAG = "ZERNIO_TIKTOK_DIRECT_WORK_ENABLED"


def enabled(env):
    return env.get(FLAG) == "1" and env.get("ZERNIO_TIKTOK_FRESH_READ_ENABLED") == "1"


def ready(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", (TABLE,))
    row = cur.fetchone()
    return bool(row and row["ready"])


def allowed_actions(row, actor):
    if not row:
        return []
    if row["state"] == "waiting":
        return ["accept"]
    if row["state"] == "accepted" and row["operator"] == str(actor):
        return ["close"]
    return []


def _key(scope, conversation):
    if type(scope) is not Receiver:
        return _deny()
    return (*scope.scope[:2],scope.account_id,scope.incarnation,_id(conversation))


def _get(cur,key,*,lock):
    cur.execute(f"""SELECT state,operator_id,revision,last_inbound_at,last_inbound_id,ended_at
       FROM {TABLE} WHERE {KEY}""" + (" FOR UPDATE" if lock else " FOR SHARE"),key)
    return cur.fetchone()


def _public(row):
    who=row["operator_id"]
    return {"state":row["state"],"operator":str(who) if who is not None else None,
            "revision":row["revision"]}


def _record_event(cur,key,actor,action):
    from uuid import uuid4
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(EVENTS,))
    if not cur.fetchone()["ready"]:
        return  # Preserve the status transition during a staggered schema rollout.
    cur.execute(f"""INSERT INTO {EVENTS}
        (id,tenant_id,source_id,account_id,incarnation,conversation_id,actor_id,action)
        VALUES(%s,%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s)""",
        (uuid4(),*key,actor,action))


def _at(value):
    return value if isinstance(value,datetime) else datetime.fromisoformat(value)


def observe(cur,scope,conversation,native_id):
    """Internal only; invoke after verified project_lease, in its same transaction.

    Never create work on a synthetic event, historical/staged input, public
    comment, outgoing message, inactive/superseded binding or guessed alias.
    Inputs are exact identifiers, not proof: the durable inbox and projection
    must agree on the original first delivery and verified arrival window.
    """
    key=_key(scope,conversation)
    native_id=_id(native_id)
    cur.execute("""SELECT b.activated_at FROM saas_zernio_tiktok_bindings b
        JOIN saas_tenants t ON t.id=b.tenant_id
        WHERE b.tenant_id=%s::uuid AND b.source_id=%s::uuid AND b.account_id=%s
          AND b.incarnation=%s::uuid AND b.state='active' AND t.status=ANY(%s::text[])
        FOR SHARE OF b,t""",(*key[:4],_active_statuses()))
    if not cur.fetchone():
        return None
    cur.execute("""SELECT m.sent_at FROM saas_zernio_tiktok_messages m
        JOIN saas_zernio_tiktok_conversations c
          ON (c.tenant_id,c.source_id,c.account_id,c.conversation_id)=(m.tenant_id,m.source_id,m.account_id,m.conversation_id)
         AND c.participant_id=m.sender_id
        JOIN saas_zernio_tiktok_inbox i
          ON (i.tenant_id,i.source_id,i.account_id,i.event_id)=(m.tenant_id,m.source_id,m.account_id,m.first_event_id)
        JOIN saas_zernio_tiktok_bindings b
          ON (b.tenant_id,b.source_id,b.account_id,b.incarnation)=(i.tenant_id,i.source_id,i.account_id,i.incarnation)
        WHERE i.tenant_id=%s::uuid AND i.source_id=%s::uuid AND i.account_id=%s AND i.incarnation=%s::uuid
          AND m.conversation_id=%s AND m.platform_message_id=%s AND m.direction='incoming' AND NOT m.standby
          AND i.kind='message.received' AND i.state='done' AND i.live_arrival
          AND m.sent_at BETWEEN b.activated_at AND i.received_at
          AND m.first_observed_at BETWEEN b.activated_at AND i.received_at
        FOR SHARE OF m,i""",(*key,native_id))
    witness=cur.fetchone()
    if not witness:
        return None
    sent=witness["sent_at"]
    cur.execute(f"""INSERT INTO {TABLE}
       (tenant_id,source_id,account_id,incarnation,conversation_id,state,revision,last_inbound_at,last_inbound_id)
       VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,'waiting',1,%s,%s)
       ON CONFLICT DO NOTHING RETURNING state,operator_id,revision""",(*key,sent,native_id))
    created=cur.fetchone()
    if created:
        return _public(created)
    row=_get(cur,key,lock=True)
    if not row or (_at(sent),native_id)<=(_at(row["last_inbound_at"]),row["last_inbound_id"]):
        return _public(row) if row else None
    if row["ended_at"] is not None and _at(sent)<=_at(row["ended_at"]):
        return _public(row)  # provider delivered a pre-close message late
    reopen=row["state"] in {"closed","dismissed"}
    cur.execute(f"""UPDATE {TABLE} SET state=%s,operator_id=%s,ended_at=%s,last_inbound_at=%s,
       last_inbound_id=%s,revision=revision+1 WHERE {KEY} RETURNING state,operator_id,revision""",
       ("waiting" if reopen else row["state"],None if reopen else row["operator_id"],
        None if reopen else row["ended_at"],sent,native_id,*key))
    return _public(cur.fetchone())


def _active_statuses():
    from tenant_scoped_access import ACTIVE_TENANT_STATUSES
    return sorted(ACTIVE_TENANT_STATUSES)


def _authorized(cur,profile,scope,conversation):
    key=_key(scope,conversation)
    _,_,current=_context(cur,profile,scope.source_id,scope.account_id,
                                          scope.incarnation,fresh_scope=scope)
    # Fresh _context independently locks the current valid owner; don't use
    # caller role, old membership, a supplied employee ID or legacy flags.
    actor=int(profile["telegram_id"])
    if str(current.get("company_owner_id"))!=str(actor):
        return _deny()
    return key,actor


def read(cur,profile,scope,conversation):
    key,_actor=_authorized(cur,profile,scope,conversation)
    row=_get(cur,key,lock=False)
    return _public(row) if row else _deny()


def transition(cur,profile,scope,conversation,action,expected_revision):
    key,actor=_authorized(cur,profile,scope,conversation)
    if not isinstance(action,str) or action not in ("accept","close","dismiss","start"):
        raise TenantLinearError("invalid_work_action",400)
    if type(expected_revision) is not int or not 0<expected_revision<2**63:
        raise TenantLinearError("invalid_work_revision",400)
    row=_get(cur,key,lock=True)
    if not row:
        return _deny()
    current=row["state"]
    if expected_revision!=row["revision"]:
        raise TenantLinearError("work_revision_changed",409)
    state,operator,ended=None,None,False
    if ((action=="accept" and current=="waiting")
            or (action=="start" and current in ("closed","dismissed"))):
        state,operator="accepted",actor
    elif action=="close" and current=="accepted" and row["operator_id"]==actor:
        state,operator,ended="closed",actor,True
    elif action=="dismiss" and current=="waiting":
        state,ended="dismissed",True
    if state is None:
        raise TenantLinearError("work_transition_unavailable",409)
    cur.execute(f"""UPDATE {TABLE} SET state=%s,operator_id=%s,
        ended_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END,revision=revision+1
        WHERE {KEY} RETURNING state,operator_id,revision""",(state,operator,ended,*key))
    updated=cur.fetchone()
    _record_event(cur,key,actor,action)
    return _public(updated)


def close_confirmed_repeat(cur, scope, conversation, request_id, inbound_id, expected_revision):
    """End a still-waiting episode using a scoped, accepted follow-up receipt.

    No employee is impersonated. A newer inbound or staff acceptance wins;
    later inbound messages reopen the episode through the ordinary observer.
    """
    key=_key(scope,conversation)
    cur.execute(f"""UPDATE {TABLE} w SET state='closed',ended_at=clock_timestamp(),revision=w.revision+1
       WHERE w.tenant_id=%s AND w.source_id=%s AND w.account_id=%s AND w.incarnation=%s
         AND w.conversation_id=%s AND w.state='waiting' AND w.operator_id IS NULL
         AND w.last_inbound_id=%s AND w.revision=%s
         AND EXISTS (SELECT 1 FROM saas_zernio_tiktok_outbox o
             JOIN saas_zernio_tiktok_bindings b USING(tenant_id,source_id,incarnation,account_id)
             JOIN saas_ai_follow_up_live f ON f.tenant_id=o.tenant_id AND f.channel_id=o.source_id
               AND f.id=o.request_id AND f.agent_id=o.agent_ref AND f.conversation_id=o.conversation_id
             WHERE (o.tenant_id,o.source_id,o.account_id,o.incarnation,o.conversation_id)=
                   (w.tenant_id,w.source_id,w.account_id,w.incarnation,w.conversation_id)
             AND o.request_id=%s AND o.state='accepted' AND o.provider_message_id IS NOT NULL
             AND b.state='active' AND f.state='active'
             AND f.context @> '{{"repeat_contact":true,"adapter":"zernio_direct","attempted":true}}'
             AND f.context->>'source_revision'=o.incarnation::text AND f.context->>'account_id'=o.account_id)
         RETURNING w.state""",(*key,inbound_id,expected_revision,request_id))
    return cur.fetchone() is not None

def provision_repeat_close(cur):
    """Permit a closed, system-owned episode without fabricating an operator."""
    cur.execute("""SELECT conname,pg_get_constraintdef(oid) AS definition FROM pg_constraint
      WHERE conrelid=%s::regclass AND contype='c'""",(TABLE,))
    rows=cur.fetchall()
    name='zernio_tiktok_direct_work_operator_state'
    if any(r['conname']==name for r in rows):
        return
    prior=[r['conname'] for r in rows if 'operator_id IS NOT NULL' in r['definition']]
    # The original table owns this exact autogenerated constraint.
    if prior!=['saas_zernio_tiktok_direct_work_check1']:
        raise RuntimeError('unexpected_direct_work_operator_schema')
    cur.execute(f"""ALTER TABLE {TABLE}
        DROP CONSTRAINT saas_zernio_tiktok_direct_work_check1,
        ADD CONSTRAINT {name} CHECK (CASE WHEN state='accepted' THEN operator_id IS NOT NULL
          WHEN state='closed' THEN true ELSE operator_id IS NULL END)""")
