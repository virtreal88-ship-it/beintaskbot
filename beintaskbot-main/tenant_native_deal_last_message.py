"""Preview from a saved native-deal or exact current customer chat, never phone discovery."""

import os

import psycopg

from tenant_linear_policy import TenantLinearError


def enabled(tenant):
    return str(tenant) in os.getenv('CRM_NATIVE_DEAL_MESSAGE_PREVIEW_TENANTS', '').split(',')


def dialog_policy(cur, tenant, actor):
    """Acquire dialog rollout before any native deal membership/row locks."""
    if actor is None or not enabled(tenant):
        return None
    from tenant_operator_access import access
    cur.execute('SAVEPOINT native_message_access')
    try:
        _, _, policy = access(cur, {'tenant_id': tenant, 'telegram_id': actor}, 'dialogs', 'view')
    except (TenantLinearError, psycopg.errors.LockNotAvailable):
        cur.execute('ROLLBACK TO SAVEPOINT native_message_access')
        policy = None
    cur.execute('RELEASE SAVEPOINT native_message_access')
    return policy


def _read(cur, policy, rows):
    from tenant_crm_native_access import scoped_sql
    from tenant_dialog_access import sql_filter
    from tenant_dialog_lifecycle import visibility_sql
    from tenant_dialog_presence import work_status_routing_sources
    from tenant_operator_dialog_removal import CONNECT_VISIBLE_SQL
    from tenant_schema_preflight import ready

    ids = [str(row['id']) for row in rows if row.get('contact_id')]
    if not ids or len(ids) > 100:
        return {}
    profile = policy.profile
    tenant, actor = profile['tenant_id'], int(profile['telegram_id'])
    if not ready(cur, {name: [] for name in (
            'saas_crm_messages', 'saas_connect_conversations', 'saas_connect_channels',
            'saas_crm_native_contact_conversations', 'saas_crm_native_dialog_contacts', 'saas_connect_dialog_links',
            'saas_dialog_workflows', 'saas_dialog_episodes', 'saas_operator_dialog_removals',
            'saas_crm_deal_dialog_links', 'saas_dialog_episode_messages')}, ['saas_crm_messages_history_position']):
        return {}
    deals, deal_args = scoped_sql(profile, 'deals', 'view', 'd')
    contacts, contact_args = scoped_sql(profile, 'customers', 'view', 'customer')
    companies, company_args = scoped_sql(profile, 'companies', 'view', 'co')
    channel = 'c.connect_channel_id::text'
    scope = sql_filter(policy, "'connect'", channel)
    visibility = visibility_sql(cur, policy, "'connect'", channel, 'c.conversation_id')
    # Preview deliberately avoids the broader owner/colleague/search and
    # closed-archive exceptions. Source-specific queue presence is not inferred.
    routing = sorted(work_status_routing_sources(tenant))
    cur.execute(f"""WITH authorized AS MATERIALIZED (
      SELECT d.id,c.tenant_id,c.connect_channel_id,c.lead_id,episode.id AS episode_id
      FROM saas_crm_native_deals d
      JOIN saas_crm_native_contact_conversations link ON link.tenant_id=d.tenant_id
        AND link.provider='connect' AND link.contact_id=d.contact_id
        AND ((d.channel_id IS NULL AND COALESCE(d.conversation_id,'')='')
          OR (link.channel_id=d.channel_id AND link.conversation_id=d.conversation_id))
      JOIN saas_connect_conversations c ON c.tenant_id=link.tenant_id
        AND c.connect_channel_id=link.channel_id AND c.conversation_id=link.conversation_id
      JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id
        AND ch.connect_channel_id=c.connect_channel_id AND ch.active
      JOIN saas_crm_native_contacts customer ON customer.tenant_id=d.tenant_id
        AND customer.id=d.contact_id AND customer.archived_at IS NULL
      LEFT JOIN saas_dialog_workflows work ON work.tenant_id=c.tenant_id
        AND work.channel_id=c.connect_channel_id AND work.conversation_id=c.conversation_id
      LEFT JOIN saas_dialog_episodes episode ON episode.tenant_id=work.tenant_id AND episode.id=work.id
        AND episode.channel_id=work.channel_id AND episode.conversation_id=work.conversation_id
        AND episode.lead_id=c.lead_id AND episode.operator_id=work.operator_id
        AND ((work.state='accepted' AND episode.closed_at IS NULL)
          OR (work.state='closed' AND episode.closed_at IS NOT NULL AND work.closed_at=episode.closed_at))
      WHERE d.tenant_id=%s::uuid AND d.id=ANY(%s::uuid[]) AND d.archived_at IS NULL
        AND ({deals}) AND ({contacts}) AND ({scope}) AND ({visibility})
        AND (d.company_id IS NULL OR EXISTS(SELECT 1 FROM saas_crm_native_companies co
          WHERE co.tenant_id=d.tenant_id AND co.id=d.company_id AND co.archived_at IS NULL
          AND ({companies})))
        AND c.conversation_kind='contact' AND c.conversation_id !~* '@g[.]us$'
        AND (work.id IS NULL OR work.state='waiting' OR
          (work.operator_id=%s AND (work.state='accepted' OR (work.state='closed' AND episode.id IS NOT NULL))))
        AND (NOT(c.connect_channel_id::text=ANY(%s::text[]))
          OR (work.state IN ('accepted','closed') AND work.operator_id=%s))
        AND NOT EXISTS(SELECT 1 FROM saas_crm_native_dialog_contacts override
          WHERE override.tenant_id=c.tenant_id AND override.provider='connect'
            AND override.channel_id=c.connect_channel_id::text
            AND override.conversation_id=c.conversation_id AND override.lead_id=c.lead_id
            AND override.contact_id<>d.contact_id)
        AND NOT EXISTS(SELECT 1 FROM saas_connect_dialog_links l
          WHERE l.tenant_id=c.tenant_id AND l.channel_id=c.connect_channel_id AND l.active
            AND (l.source_id=c.conversation_id OR l.canonical_id=c.conversation_id))
        AND (episode.id IS NOT NULL OR NOT EXISTS(SELECT 1 FROM saas_dialog_episodes ep
          WHERE ep.tenant_id=c.tenant_id AND ep.channel_id=c.connect_channel_id
            AND ep.conversation_id=c.conversation_id AND ep.closed_at IS NOT NULL))
        AND NOT EXISTS(SELECT 1 FROM saas_crm_deal_dialog_links dl WHERE dl.tenant_id=d.tenant_id
          AND dl.deal_source='native' AND dl.deal_id=d.id::text)
        AND ({CONNECT_VISIBLE_SQL})
      )
      SELECT DISTINCT ON (r.id) r.id,latest.message_type,latest.excerpt,latest.deleted
      FROM authorized r
      CROSS JOIN LATERAL (
        SELECT m.message_type,left(btrim(m.body),240) AS excerpt,
          COALESCE(m.happened_at,m.created_at) AS message_at,m.external_id,
          COALESCE(m.raw->'message_deleted'='true'::jsonb,FALSE) AS deleted
        FROM saas_crm_messages m WHERE m.tenant_id=r.tenant_id AND m.kommo_lead_id=r.lead_id
          AND m.channel='connect:'||r.connect_channel_id::text
          AND m.direction IN ('incoming','outgoing')
          AND (r.episode_id IS NULL OR EXISTS (SELECT 1 FROM saas_dialog_episode_messages em
             WHERE em.tenant_id=r.tenant_id AND em.episode_id=r.episode_id AND em.message_id=m.id))
        ORDER BY COALESCE(m.happened_at,m.created_at) DESC,m.external_id DESC LIMIT 1
      ) latest ORDER BY r.id,latest.message_at DESC,latest.external_id DESC,r.connect_channel_id,r.lead_id""", (tenant, ids, *deal_args, *contact_args, *company_args, actor, routing, actor))
    # No URLs, authors, raw fields, filenames or captions in media previews.
    kinds={'audio':'audio','voice':'audio','image':'image','video':'video','file':'file','document':'file'}
    result={}
    for row in cur.fetchall():
        if row['deleted']:
            continue
        if row['message_type']=='text' and row['excerpt']:
            result[str(row['id'])]={'last_message':row['excerpt']}
        elif row['message_type'] in kinds:
            result[str(row['id'])]={'last_message_kind':kinds[row['message_type']]}
    return result


def previews(cur, policy, rows):
    if not rows or policy is None:
        return rows
    cur.execute('SAVEPOINT native_message_preview')
    try:
        latest = _read(cur, policy, rows)
    except (TenantLinearError, psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn,
            psycopg.errors.SerializationFailure, psycopg.errors.LockNotAvailable, psycopg.errors.QueryCanceled):
        cur.execute('ROLLBACK TO SAVEPOINT native_message_preview')
        latest = {}
    cur.execute('RELEASE SAVEPOINT native_message_preview')
    return [{**row, **latest[str(row['id'])]} if str(row['id']) in latest else row for row in rows]
