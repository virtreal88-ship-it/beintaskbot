"""Current, exact authorization for an automatic TikTok Direct turn.

No provider or model traffic here. Call again before every side effect; a
changed policy fingerprint, message or work revision invalidates the turn.
"""
from datetime import timedelta
import json

from tenant_ai_agent_schedule import is_open
from tenant_ai_agent_actions import matching_triggers
from tenant_ai_agent_crm_actions import phone_candidate
from tenant_zernio_direct_work import _at
from tenant_zernio_automatic_admission import MAX_INGRESS_AGE


def _same_scope(receiver, job):
    return (tuple(str(job.get(k)) for k in ("tenant_id","source_id","incarnation"))==receiver.scope
            and job.get("account_id")==receiver.account_id)


def authorize(cur, receiver, job, *, now, enabled_since):
    if not _same_scope(receiver,job) or enabled_since is None:
        return None, "scope_changed"
    stamp=_at(job["inbound_at"])
    if not max(enabled_since, now-MAX_INGRESS_AGE)<stamp<=now:
        return None, "incoming_not_fresh"
    tenant,source,incarnation=receiver.scope
    thread=job["conversation_id"]
    cur.execute("""SELECT w.state,w.operator_id,w.revision,w.last_inbound_id,w.last_inbound_at
        FROM saas_zernio_tiktok_direct_work w JOIN saas_zernio_tiktok_bindings b
          USING(tenant_id,source_id,account_id,incarnation)
        WHERE w.tenant_id=%s::uuid AND w.source_id=%s::uuid AND w.incarnation=%s::uuid
           AND w.account_id=%s AND w.conversation_id=%s AND b.state='active' FOR SHARE OF w,b""",
        (tenant,source,incarnation,receiver.account_id,thread))
    work=cur.fetchone()
    if (not work or work["state"]!="waiting" or work["operator_id"] is not None
            or work["revision"]!=job["work_revision"] or work["last_inbound_id"]!=job["inbound_id"]
            or _at(work["last_inbound_at"])!=stamp):
        return None, "conversation_changed"
    cur.execute("""SELECT platform_message_id,direction,body,standby,attachments,sent_at
        FROM saas_zernio_tiktok_messages WHERE tenant_id=%s::uuid AND source_id=%s::uuid
          AND account_id=%s AND conversation_id=%s
        ORDER BY sent_at DESC,platform_message_id DESC LIMIT 1 FOR SHARE""",(tenant,source,receiver.account_id,thread))
    message=cur.fetchone()
    if (not message or message["platform_message_id"]!=job["inbound_id"]
            or message["direction"]!="incoming" or message["standby"] or message["attachments"]
            or not isinstance(message["body"],str) or not message["body"].strip()):
        return None, "newer_or_invalid_message"
    cur.execute("""SELECT s.enabled,s.auto_send_enabled,s.operating_mode,s.emergency_stop,s.updated_at,
        s.company_instructions,s.max_replies_per_chat,t.status AS tenant_status,
        (extract(epoch FROM s.updated_at)*1000000)::bigint AS settings_revision_us
        FROM saas_ai_agent_settings s JOIN saas_tenants t ON t.id=s.tenant_id
        WHERE s.tenant_id=%s::uuid FOR SHARE OF s,t""",(tenant,))
    settings=cur.fetchone()
    if (not settings or settings["tenant_status"]!="active" or settings["operating_mode"]!="active"
            or not settings["enabled"] or not settings["auto_send_enabled"] or settings["emergency_stop"]
            or _at(settings["updated_at"])>stamp):
        return None, "company_policy_blocks"
    cur.execute("""SELECT a.id::text,a.version,a.model,a.language,a.instructions,a.schedule,a.scopes,
              a.delay_seconds,a.response_policy,a.updated_at
        FROM saas_ai_agents a WHERE a.tenant_id=%s::uuid AND a.role='primary' AND a.enabled
          AND a.archived_at IS NULL AND a.mode='automatic'
          AND a.scopes @> %s::jsonb ORDER BY a.id LIMIT 2 FOR SHARE""",
        (tenant,json.dumps([{"provider":"tiktok","channel_id":source}])))
    agents=cur.fetchall()
    if len(agents)!=1:
        return None, "automatic_agent_not_unique"
    agent=agents[0]
    allowed=[s for s in agent["scopes"] if s.get("provider")=="tiktok" and s.get("channel_id")==source
             and not s.get("pipeline_id") and not s.get("stage_id")]
    if len(allowed)!=1 or not agent["model"] or _at(agent["updated_at"])>stamp:
        return None, "agent_scope_or_version_changed"
    if not is_open(agent["schedule"] or {}):
        return None, "outside_schedule"
    if (agent["response_policy"] or {}).get("enabled") is True:
        return None, "unsupported_no_answer_policy"
    if now < stamp+timedelta(seconds=max(0,int(agent["delay_seconds"] or 0))):
        return None, "not_due"
    cur.execute("""SELECT state,agent_id::text,revision,resumed_at FROM saas_ai_conversation_state
          WHERE tenant_id=%s::uuid AND provider='tiktok' AND channel_id=%s AND conversation_id=%s FOR SHARE""",
        (tenant,source,thread))
    control=cur.fetchone()
    if control and (control["state"]!="active" or control["agent_id"] not in (None,agent["id"])
            or control["resumed_at"] and stamp<=_at(control["resumed_at"])):
        return None, "conversation_ai_paused_or_changed"
    cur.execute("""SELECT id::text,name,version,trigger_type,condition,actions,updated_at
          FROM saas_ai_agent_triggers WHERE tenant_id=%s::uuid AND agent_id=%s::uuid AND enabled
          ORDER BY id FOR SHARE""",(tenant,agent["id"]))
    rules=cur.fetchall()
    if any(rule["trigger_type"] not in {"phrase","phone_received"}
           or rule["actions"] not in (["handoff_after_reply"], ["handoff"]) or not isinstance(rule["condition"],dict)
           or rule["condition"].get("semantic") or _at(rule["updated_at"])>stamp for rule in rules):
        return None,"unsupported_or_changed_reply_rule"
    # Match the same exact text/phone rules as the other native DM pipeline.
    # The sole configured action is a local handoff, never a CRM task or deal.
    matched=matching_triggers(rules,message["body"],phone=phone_candidate(message["body"]))
    immediate=next((rule for rule in matched if rule["actions"]==["handoff"]),None)
    trigger=immediate or next(iter(matched),None)
    cur.execute("""SELECT count(*) AS n,
          count(*) FILTER (WHERE state IN ('queued','leased','dispatching','unknown')) AS unresolved
        FROM saas_zernio_tiktok_outbox
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
          AND conversation_id=%s AND request_id<>%s::uuid
          AND state IN ('queued','leased','dispatching','accepted','unknown') AND agent_ref IS NOT NULL""",
        (tenant,source,incarnation,receiver.account_id,thread,job["request_id"]))
    previous=cur.fetchone()
    if not immediate and (previous["unresolved"] or previous["n"]>=int(settings["max_replies_per_chat"])):
        return None,"conversation_reply_limit_or_unresolved"
    fingerprint=(agent["id"],agent["version"],agent["updated_at"],settings["updated_at"],
                 work["revision"],(control or {}).get("revision"),
                 tuple((rule["id"],rule["version"],rule["updated_at"]) for rule in rules))
    return {"settings":settings,"agent":agent,"fingerprint":fingerprint,"control_revision":(control or {}).get("revision"),"handoff":bool(trigger),"handoff_immediate":bool(immediate),
            "trigger_name":trigger["name"] if trigger else None,"instructions":
            "\n".join(str(part or "") for part in (settings["company_instructions"],agent["instructions"],allowed[0].get("instructions")))}, None
