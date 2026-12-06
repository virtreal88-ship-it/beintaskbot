"""Opt-in display metadata for an exactly authorized new TikTok Direct route."""
from tenant_zernio_client import Message

FLAG="ZERNIO_TIKTOK_DIRECT_INFO_ENABLED"
PILOT="ZERNIO_TIKTOK_FRESH_READ_ENABLED"
PEERS="saas_zernio_tiktok_direct_peer_display"


def info_enabled(env):
    return env.get(FLAG)=="1" and env.get(PILOT)=="1"


def migrate(cur):
    """Optional operator-provisioned schema; never creates tables at runtime."""
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {PEERS} (
       tenant_id uuid NOT NULL,source_id uuid NOT NULL,account_id text NOT NULL,
       incarnation uuid NOT NULL,conversation_id text NOT NULL,
       participant_name text,participant_username text,observed_at timestamptz NOT NULL,
       PRIMARY KEY(tenant_id,source_id,account_id,incarnation,conversation_id),
       FOREIGN KEY(tenant_id,source_id,account_id,conversation_id)
         REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id)
         ON DELETE CASCADE
    )""")


def ready(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(PEERS,))
    row=cur.fetchone()
    return bool(row and row["ready"])


def apply_projection(cur,cfg,event,result):
    """Internal hook: same transaction as verification, projection and finish."""
    m=event.item
    if (event.account_id!=cfg.account_id or event.kind!="message.received" or not result.inserted
            or type(m) is not Message or m.direction!="incoming" or m.standby
            or m.sender_id!=m.participant_id or not (m.participant_name or m.participant_username)):
        return
    cur.execute(f"""INSERT INTO {PEERS} AS p
       (tenant_id,source_id,account_id,incarnation,conversation_id,participant_name,participant_username,observed_at)
       VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s,%s)
       ON CONFLICT(tenant_id,source_id,account_id,incarnation,conversation_id) DO UPDATE
         SET participant_name=coalesce(EXCLUDED.participant_name,p.participant_name),
             participant_username=coalesce(EXCLUDED.participant_username,p.participant_username),
             observed_at=EXCLUDED.observed_at
         WHERE p.observed_at<EXCLUDED.observed_at""",
       (*cfg.scope[:2],cfg.account_id,cfg.incarnation,m.conversation_id,m.participant_name,m.participant_username,event.occurred_at))


def enrich_authorized_result(cur,cfg,data,*,detail,include_preview=True):
    """Only after the Direct reader verifies the exact viewer/binding/revision."""
    rows=[data] if detail else data["dialogs"]
    if not rows:
        return data
    threads=[row["thread"] for row in rows]
    labels={}
    previews={}
    if ready(cur):
        cur.execute(f"""SELECT conversation_id,participant_name,participant_username
           FROM {PEERS} WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s
           AND incarnation=%s::uuid AND conversation_id=ANY(%s::text[])""",
           (*cfg.scope[:2],cfg.account_id,cfg.incarnation,threads))
        labels={r["conversation_id"]:(r["participant_name"],r["participant_username"]) for r in cur.fetchall()}
    if not detail and include_preview:
        # This uses the existing shadow table. Missing optional label schema
        # never hides a preview or interrupts the existing inbound projection.
        cur.execute("""SELECT t.conversation_id,left(m.body,160) AS preview
           FROM unnest(%s::text[]) AS t(conversation_id)
           JOIN LATERAL (
               SELECT body FROM saas_zernio_tiktok_messages
               WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s
                 AND conversation_id=t.conversation_id
               ORDER BY sent_at DESC,platform_message_id DESC LIMIT 1
           ) m ON TRUE""",(threads,*cfg.scope[:2],cfg.account_id))
        previews={r["conversation_id"]:r["preview"] for r in cur.fetchall()}
    for row in rows:
        name,username=labels.get(row["thread"],(None,None))
        row.update(title=name or ("@"+username if username else None),
                   peer={"verified":True,"display_name":name,"username":username} if name or username else None)
        if not detail and include_preview:
            row["preview"]=previews.get(row["thread"])
    return data
