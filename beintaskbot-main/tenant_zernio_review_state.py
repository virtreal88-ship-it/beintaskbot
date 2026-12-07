
"""Exact-room, opt-in state for TikTok draft review; no outbound transport."""

from datetime import datetime

from tenant_linear_policy import TenantLinearError
from tenant_zernio_direct_work import KEY, _at, _key

FLAG = "ZERNIO_TIKTOK_REVIEW_DRAFTS_ENABLED"
TABLE = "saas_zernio_tiktok_review_state"


def ready(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", (TABLE,))
    return (cur.fetchone() or {}).get("ready") is True


def read(cur, scope, thread, *, lock=False):
    cur.execute(f"""SELECT actor,agent_id::text,agent_version,revision,active,resume_after
       FROM {TABLE} WHERE {KEY}""" + (" FOR UPDATE" if lock else " FOR SHARE"), _key(scope, thread))
    return cur.fetchone()


def current_offer(row, actor, agent, sent_at):
    """Approved mode and actor/agent changes require a new, explicit enable."""
    matches = (row is not None and row["actor"] == actor
               and row["agent_id"] == agent["id"] and row["agent_version"] == agent["version"])
    if not matches:
        return {"action": "enable", "revision": row["revision"] if row else 0, "eligible": False}
    return {"action": "pause" if row["active"] else "resume",
            "revision": row["revision"],
            "eligible": row["active"] and isinstance(sent_at, datetime) and sent_at > _at(row["resume_after"])}


def change(cur, scope, thread, actor, agent, action, expected):
    """Caller must hold the exact work row lock and check the current grant."""
    row = read(cur, scope, thread, lock=True)
    projection = current_offer(row, actor, agent, None)
    if projection["revision"] != expected or projection["action"] != action:
        raise TenantLinearError("review_state_changed", 409)
    key = _key(scope, thread)
    cur.execute(f"""INSERT INTO {TABLE}
      (tenant_id,source_id,account_id,incarnation,conversation_id,
       actor,agent_id,agent_version,revision,active,resume_after)
       VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s::uuid,%s,%s,%s,clock_timestamp())
       ON CONFLICT (tenant_id,source_id,account_id,incarnation,conversation_id)
       DO UPDATE SET actor=EXCLUDED.actor,agent_id=EXCLUDED.agent_id,agent_version=EXCLUDED.agent_version,
           revision=EXCLUDED.revision,active=EXCLUDED.active,resume_after=EXCLUDED.resume_after
       RETURNING revision,active""", (*key, actor, agent["id"], agent["version"], expected+1, action!="pause"))
    return cur.fetchone()


def freeze(cur, scope, thread, env):
    # All callers already hold the exact work lock. Disabled installs do
    # not query the optional feature table.
    if env.get(FLAG) != "1" or not ready(cur):
        return
    cur.execute(f"""UPDATE {TABLE}
        SET active=FALSE,revision=revision+1,resume_after=clock_timestamp()
        WHERE {KEY} AND active""", _key(scope,thread))
