"""A small, permission-filtered revision for WhatsApp dialog refreshes."""
from tenant_dialog_access import sql_filter
from tenant_dialog_lifecycle import visibility_sql
from tenant_operator_access import access
from tenant_platform import _connect


def visible_revision(cur, tenant, policy, selected=None, *, include_company=False, since=None):
    source = 'c.connect_channel_id::text'
    allowed = sql_filter(policy, "'connect'", source)
    visible = visibility_sql(cur, policy, "'connect'", source, 'c.conversation_id')
    cur.execute(f"""SELECT COALESCE(MAX(c.updated_at)::text,'0') AS revision,
        MAX(c.updated_at) FILTER(WHERE c.connect_channel_id=%s::uuid AND c.conversation_id=%s)
          = MAX(c.updated_at) AS selected_latest,
        MAX(c.updated_at) FILTER(WHERE c.connect_channel_id=%s::uuid AND c.conversation_id=%s)
          > %s::timestamptz AS selected_changed
        FROM saas_connect_conversations c
        JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id
          AND ch.connect_channel_id=c.connect_channel_id AND ch.active
        WHERE c.tenant_id=%s::uuid AND ({allowed}) AND ({visible})
        AND NOT EXISTS (SELECT 1 FROM saas_operator_dialog_removals removed
            WHERE removed.tenant_id=c.tenant_id AND removed.provider='connect'
              AND removed.channel_id=c.connect_channel_id AND removed.conversation_id=c.conversation_id
              AND removed.lead_id=c.lead_id
              AND (c.last_message_at IS NULL OR removed.removed_at >= c.last_message_at))""",
        (*(selected or (None,None)), *(selected or (None,None)), since, tenant))
    row = cur.fetchone()
    result = {'revision': row['revision']}
    if selected:
        result['selected_latest'] = row['selected_latest'] is True
        if since is not None:
            result['selected_changed'] = row['selected_changed'] is True
    if include_company:
        from tenant_dialog_company_set import revision_for_viewer
        company_revision = revision_for_viewer(cur, tenant, policy)
        if company_revision is not None:
            result['company_revision'] = company_revision
    return result


def read_revision(profile, selected=None, *, include_company=False, since=None):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '1500ms'")
        cur.execute("SET LOCAL lock_timeout = '250ms'")
        tenant, _, policy = access(cur, profile, 'dialogs')
        result = visible_revision(cur, tenant, policy, selected, include_company=include_company, since=since)
        if include_company:
            result.setdefault('company_revision', '0')
        return result
