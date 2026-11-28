"""Presentation of active work across independently visible group sources."""

from tenant_ai_group_coordination import group_jid
from tenant_dialog_access import sql_filter
from tenant_dialog_group_work import ready as group_work_ready
from tenant_dialog_lifecycle import visibility_sql
from tenant_operator_dialog_removal import CONNECT_VISIBLE_SQL


def attach_active_operators(cur, tenant, policy, cards):
    groups = [card for card in cards if card['provider'] == 'connect'
              and card.get('lifecycle_enabled') and group_jid(card['conversation_id'])]
    if not groups:
        return
    allowed = sql_filter(policy, "'connect'", "c.connect_channel_id::text")
    visible = visibility_sql(cur, policy, "'connect'", "c.connect_channel_id::text",
                             "c.conversation_id", owner_overview=True)
    participants = """
      UNION
      SELECT visible.conversation_id,p.actor_id
      FROM visible JOIN saas_dialog_group_participants p
        ON (p.tenant_id,p.channel_id,p.conversation_id)
          =(visible.tenant_id,visible.connect_channel_id,visible.conversation_id)
      JOIN saas_dialog_episodes e ON e.tenant_id=p.tenant_id AND e.id=p.episode_id
        AND e.conversation_id=p.conversation_id AND e.closed_at IS NULL
      WHERE p.left_at IS NULL
    """ if group_work_ready(cur) else ""
    cur.execute(f"""WITH visible AS (
      SELECT c.tenant_id,c.connect_channel_id,c.conversation_id FROM saas_connect_conversations c
      JOIN saas_connect_channels ch USING(tenant_id,connect_channel_id)
      WHERE c.tenant_id=%s::uuid AND c.conversation_id=ANY(%s::text[]) AND ch.active
        AND ({allowed}) AND ({visible}) AND ({CONNECT_VISIBLE_SQL})
        AND NOT EXISTS(SELECT 1 FROM saas_connect_dialog_links dl
          WHERE dl.tenant_id=c.tenant_id AND dl.channel_id=c.connect_channel_id
            AND dl.source_id=c.conversation_id AND dl.active)
    ), operators AS (
      SELECT visible.conversation_id,w.operator_id AS actor_id
      FROM visible JOIN saas_dialog_workflows w
        ON (w.tenant_id,w.channel_id,w.conversation_id)
          =(visible.tenant_id,visible.connect_channel_id,visible.conversation_id)
      JOIN saas_dialog_episodes e ON e.tenant_id=w.tenant_id AND e.id=w.id
        AND e.conversation_id=w.conversation_id AND e.closed_at IS NULL
      WHERE w.state='accepted'
      {participants}
    )
    SELECT o.conversation_id,COALESCE(BTRIM(m.display_name),'') AS name
    FROM operators o LEFT JOIN saas_tenant_members m ON m.tenant_id=%s::uuid AND m.telegram_id=o.actor_id
    ORDER BY o.conversation_id,name,o.actor_id""",
        (tenant, sorted({card['conversation_id'] for card in groups}), tenant))
    names = {}
    for item in cur.fetchall():
        names.setdefault(item['conversation_id'], []).append(item['name'])
    for card in groups:
        card['group_active_operators'] = names.get(card['conversation_id'], [])
