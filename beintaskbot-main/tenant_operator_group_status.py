"""Presentation of active work across independently visible group sources."""

from tenant_ai_group_coordination import group_jid
from tenant_dialog_access import sql_filter
from tenant_dialog_group_work import ready as group_work_ready
from tenant_dialog_lifecycle import visibility_sql
from tenant_operator_dialog_removal import CONNECT_VISIBLE_SQL


def attach_active_operators(cur, tenant, policy, cards, *, source_modes=None):
    groups = [card for card in cards if card['provider'] == 'connect'
              and card.get('lifecycle_enabled') and group_jid(card['conversation_id'])]
    if not groups:
        return
    allowed = sql_filter(policy, "'connect'", "c.connect_channel_id::text")
    lifecycle_visible = visibility_sql(cur, policy, "'connect'", "c.connect_channel_id::text",
                                       "c.conversation_id", owner_overview=True)
    shared_ready = group_work_ready(cur)
    participants = """
      UNION ALL
      SELECT visible.*,p.actor_id,p.account_jid,TRUE AS joined
      FROM visible JOIN saas_dialog_group_participants p
        ON (p.tenant_id,p.channel_id,p.conversation_id)
          =(visible.tenant_id,visible.channel_id,visible.conversation_id)
      JOIN saas_dialog_episodes e ON e.tenant_id=p.tenant_id AND e.id=p.episode_id
        AND e.conversation_id=p.conversation_id AND e.closed_at IS NULL
      JOIN saas_dialog_workflows w ON (w.tenant_id,w.channel_id,w.conversation_id)
        =(p.tenant_id,p.channel_id,p.conversation_id) AND w.id=p.episode_id AND w.state='accepted'
      WHERE p.left_at IS NULL
    """ if shared_ready else ""
    local_only = "AND to_jsonb(e)->>'group_leader_channel_id' IS NULL" if shared_ready else ""
    cur.execute(f"""WITH visible AS (
      SELECT c.tenant_id,c.connect_channel_id AS channel_id,c.conversation_id,c.lead_id,ch.name AS source_name
      FROM saas_connect_conversations c
      JOIN saas_connect_channels ch USING(tenant_id,connect_channel_id)
      WHERE c.tenant_id=%s::uuid AND c.conversation_id=ANY(%s::text[]) AND ch.active
        AND ({allowed}) AND ({lifecycle_visible}) AND ({CONNECT_VISIBLE_SQL})
        AND NOT EXISTS(SELECT 1 FROM saas_connect_dialog_links dl
          WHERE dl.tenant_id=c.tenant_id AND dl.channel_id=c.connect_channel_id
            AND dl.source_id=c.conversation_id AND dl.active)
    ), operators AS (
      SELECT visible.*,w.operator_id AS actor_id,'' AS account_jid,FALSE AS joined
      FROM visible JOIN saas_dialog_workflows w
        ON (w.tenant_id,w.channel_id,w.conversation_id)
          =(visible.tenant_id,visible.channel_id,visible.conversation_id)
      JOIN saas_dialog_episodes e ON e.tenant_id=w.tenant_id AND e.id=w.id
        AND e.conversation_id=w.conversation_id AND e.closed_at IS NULL
      WHERE w.state='accepted' {local_only}
      {participants}
    )
    SELECT o.conversation_id,o.channel_id::text,o.lead_id,o.source_name,o.actor_id,o.account_jid,o.joined,
      COALESCE(BTRIM(m.display_name),'') AS name
    FROM operators o LEFT JOIN saas_tenant_members m ON m.tenant_id=%s::uuid AND m.telegram_id=o.actor_id
    ORDER BY o.conversation_id,name,o.actor_id,o.channel_id""",
        (tenant, sorted({card['conversation_id'] for card in groups}), tenant))
    actor = int(policy.profile['telegram_id'])
    names, details, own_routes = {}, {}, {}
    for item in cur.fetchall():
        conversation = item['conversation_id']
        channel = item['channel_id']
        name = item['name']
        if source_modes is not None:
            account = item['account_jid'] or source_modes.get(channel, {}).get('account_jid') or ''
            number = account.partition('@')[0]
            details.setdefault(conversation, []).append({
                'name': name,
                'source': item['source_name'],
                'number': '+' + number if number.isascii() and number.isdigit() else '',
            })
        names.setdefault(conversation, {})[item['actor_id']] = name
        if item['actor_id'] == actor:
            own_routes.setdefault(conversation, []).append((item['joined'], {
                'provider': 'connect', 'conversation_id': conversation, 'channel_id': channel,
                'channel_name': item['source_name'], 'lead_id': item['lead_id'],
            }))
    for card in groups:
        conversation = card['conversation_id']
        card['group_active_operators'] = list(names.get(conversation, {}).values())
        if source_modes is not None:
            card['group_active_operator_details'] = details.get(conversation, [])
        routes = own_routes.get(conversation, [])
        joined = [route for participating, route in routes if participating]
        preferred = joined or [route for _, route in routes]
        if len(preferred) == 1:
            card['group_reply_source'] = preferred[0]
