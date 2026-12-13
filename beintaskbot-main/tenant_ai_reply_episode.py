"""Exact, source-local boundaries for AI reply context (not the UI timeline)."""

import hashlib
import json

from tenant_linear_policy import TenantLinearError


def last_connect_close(cur, tenant, channel, conversation, lead, *, accepted_at=None):
    """Read the last durable completion for this exact WhatsApp route.

    The caller holds the lifecycle/route lock and has already checked access.
    An absent boundary is valid for the first conversation, not for an
    inconsistent route or an episode overlapping the current acceptance.
    """
    # Legacy installations/tests without CRM lifecycle storage have no close to read.
    cur.execute("SELECT to_regclass('saas_dialog_episodes') IS NOT NULL AS ready")
    if not (cur.fetchone() or {}).get('ready'):
        return None
    cur.execute("""SELECT id::text AS id, lead_id, closed_at
        FROM saas_dialog_episodes
        WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s
          AND closed_at IS NOT NULL
        ORDER BY closed_at DESC,id DESC LIMIT 1""", (tenant, channel, conversation))
    boundary = cur.fetchone()
    if boundary and (boundary['lead_id'] != lead or
                     (accepted_at is not None and boundary['closed_at'] >= accepted_at)):
        raise TenantLinearError('ai_tool_context_changed', 409)
    return boundary


def display_route_close(cur,tenant,actor,provider,channel,conversation,lead):
    if provider=='connect':
        from tenant_ai_dialog_scope import lock_dialog
        lock_dialog(cur,tenant,provider,channel,conversation)
        closed=last_connect_close(cur,tenant,channel,conversation,lead)
        return closed['closed_at'] if closed else None
    if provider=='operator_widget':
        from tenant_operator_widget_queue import authorized
        work,_,_=authorized(cur,{'tenant_id':tenant,'telegram_id':actor},
            {'provider':provider,'channel_id':channel,'conversation_id':conversation,'lead_id':lead},
            update=True,lock=True)
        return work.get('closed_at')
    return None


def review_connect_messages(cur, tenant, channel, conversation, lead, actor, episode_id):
    """Load only text inputs within the exact currently accepted source route."""
    cur.execute("""SELECT e.accepted_at
        FROM saas_dialog_workflows w JOIN saas_dialog_episodes e
          ON e.tenant_id=w.tenant_id AND e.id=w.id AND e.channel_id=w.channel_id
          AND e.conversation_id=w.conversation_id AND e.operator_id=w.operator_id
        JOIN saas_connect_conversations c ON c.tenant_id=w.tenant_id
          AND c.connect_channel_id=w.channel_id AND c.conversation_id=w.conversation_id
          AND c.lead_id=e.lead_id
        WHERE w.tenant_id=%s::uuid AND w.channel_id=%s::uuid AND w.conversation_id=%s
          AND w.id=%s::uuid AND e.lead_id=%s AND w.operator_id=%s
          AND w.state='accepted' AND e.closed_at IS NULL
          AND NOT EXISTS (SELECT 1 FROM saas_dialog_episodes other
            WHERE other.tenant_id=e.tenant_id AND other.channel_id=e.channel_id
              AND other.conversation_id=e.conversation_id AND other.id<>e.id
              AND other.closed_at IS NULL)""",
        (tenant, channel, conversation, episode_id, lead, actor))
    episode = cur.fetchone()
    if not episode:
        raise TenantLinearError('ai_tool_context_changed', 409)
    boundary = last_connect_close(cur, tenant, channel, conversation, lead, accepted_at=episode['accepted_at'])
    # Incoming messages while waiting do not have membership yet: a trusted
    # timestamp after the exact closure is enough. Outgoing must be attributed
    # to this episode so a delayed provider echo can't cross the boundary.
    bounded = "AND m.happened_at > %s::timestamptz" if boundary else ""
    cur.execute(f"""SELECT m.id::text AS id,m.external_id,m.direction,m.message_type,
          CASE WHEN m.raw->>'message_deleted'='true' THEN '' ELSE m.body END AS body,
          x.episode_id::text AS bound_episode
        FROM saas_crm_messages m LEFT JOIN saas_dialog_episode_messages x
          ON x.tenant_id=m.tenant_id AND x.message_id=m.id
        WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s
          AND (m.direction='incoming'
               AND COALESCE(m.raw->>'_crm_provider_time_verified','') <> 'false' AND (x.episode_id IS NULL OR x.episode_id=%s::uuid)
               OR m.direction='outgoing' AND x.episode_id=%s::uuid)
          {bounded}
        ORDER BY m.happened_at DESC NULLS LAST,m.created_at DESC,m.id DESC LIMIT 16""",
        (tenant, lead, 'connect:'+channel, episode_id, episode_id,
         *((boundary['closed_at'],) if boundary else ())))
    messages = list(reversed(cur.fetchall()))
    # Bind cache identity and publication to the exact episode and message
    # evidence, including edits/deletions that need not bump workflow revision.
    identity = hashlib.sha256(json.dumps(
        [str(episode_id), str(boundary and boundary['id']), messages],
        ensure_ascii=True, sort_keys=True).encode()).hexdigest()
    return messages, identity
