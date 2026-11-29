"""Read only verified milestones for an exact support case from a dialogue."""
from tenant_linear_policy import TenantLinearError, identifier


def read_progress(profile, ticket_id, channel, conversation, lead):
    from tenant_support_inbox_store import _connect
    from tenant_operator_access import access, assert_route
    from tenant_connect_dialog_equivalence import members
    from tenant_support_access import require
    from tenant_dialog_access import require_source
    from tenant_dialog_lifecycle import require_access

    ticket_id, channel = identifier(ticket_id), identifier(channel)
    try:
        lead = int(lead)
    except (ValueError, TypeError):
        raise TenantLinearError('Выберите диалог.', 400) from None
    if lead <= 0 or not isinstance(conversation, str) or not conversation or len(conversation) > 160 or conversation.strip() != conversation:
        raise TenantLinearError('Выберите диалог.', 400)
    with _connect() as conn, conn.cursor() as cur:
        tenant, actor, policy = access(cur, profile, 'dialogs', 'view')
        owner = policy.profile.get('role') == 'owner'
        route = assert_route(cur,tenant,policy,'connect',conversation,channel,lead,
                             allow_closed_archive=True,owner_overview=owner)
        identities = members(cur, tenant, channel, route['conversation_id'])
        require(cur, profile, ticket_id)
        cur.execute("""SELECT status,created_at,resolved_at FROM saas_support_tickets
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND channel_id=%s::uuid
            AND conversation_id=ANY(%s::text[]) AND deleted_at IS NULL""",
          (tenant,ticket_id,channel,list(identities)))
        ticket = cur.fetchone()
        if not ticket:
            raise TenantLinearError('Обращение недоступно.',404)
        events = [{'kind':'created','at':ticket['created_at']}]
        cur.execute("""SELECT a.created_at AS at,m.display_name AS actor,
               CASE WHEN a.payload->>'case_progress_take'='true' THEN 'taken'
                    ELSE 'in_progress' END AS kind
          FROM saas_tenant_audit_events a
          LEFT JOIN saas_tenant_members m ON m.tenant_id=a.tenant_id AND m.telegram_id=a.actor_telegram_id
          WHERE a.tenant_id=%s::uuid AND a.entity_type='support_ticket' AND a.entity_id=%s
            AND a.action='support_update' AND a.payload->>'status'='in_progress'
          ORDER BY a.created_at,a.id LIMIT 1""",(tenant,ticket_id))
        if entry := cur.fetchone():
            events.append(dict(entry))
        cur.execute("""WITH milestones AS (
          SELECT d.created_at AS at,h.id AS session_id,h.closed_at,h.channel_id::text AS channel_id,
                 h.conversation_id,'developer_sent' AS kind
          FROM saas_support_developer_chats h
          JOIN saas_internal_consultations c ON c.tenant_id=h.tenant_id AND c.case_id=h.ticket_id
            AND c.evidence->>'case_chat_id'=h.id::text AND c.evidence->>'case_manual_v1'='true'
          JOIN saas_consultation_group_deliveries d ON d.tenant_id=c.tenant_id AND d.consultation_id=c.id
            AND d.case_id=h.ticket_id AND d.channel_id=h.channel_id AND d.conversation_id=h.conversation_id
          WHERE h.tenant_id=%s::uuid AND h.ticket_id=%s::uuid AND d.state='sent'
            AND (h.closed_at IS NULL OR d.created_at<=h.closed_at)
          UNION ALL
          SELECT r.happened_at,h.id,h.closed_at,h.channel_id::text,h.conversation_id,'developer_replied'
          FROM saas_support_developer_chats h
          JOIN saas_internal_consultations c ON c.tenant_id=h.tenant_id AND c.case_id=h.ticket_id
            AND c.evidence->>'case_chat_id'=h.id::text AND c.evidence->>'case_manual_v1'='true'
          JOIN saas_dialog_consultation_replies r ON r.tenant_id=c.tenant_id AND r.consultation_id=c.id
            AND r.channel_id=h.channel_id AND r.conversation_id=h.conversation_id
          WHERE h.tenant_id=%s::uuid AND h.ticket_id=%s::uuid AND r.source_kind='provider'
            AND (h.closed_at IS NULL OR (r.happened_at<=h.closed_at AND r.created_at<=h.closed_at))
        ) SELECT session_id,closed_at,channel_id,conversation_id,kind,min(at) AS at,max(at) AS latest
        FROM milestones GROUP BY session_id,closed_at,channel_id,conversation_id,kind
        ORDER BY (closed_at IS NULL) DESC,min(at) DESC,kind LIMIT 40""",(tenant,ticket_id,tenant,ticket_id))
        scopes, latest = {}, None
        for row in cur.fetchall():
            key = row['channel_id'],row['conversation_id']
            if key not in scopes:
                try:
                    require_source(cur,tenant,policy,'connect',key[0],'view')
                    require_access(cur,tenant,actor,'connect',*key,'view',allow_closed_archive=True,owner=owner)
                    scopes[key] = True
                except TenantLinearError:
                    scopes[key] = False
            if not scopes[key]:
                continue
            events.append({'kind':row['kind'],'at':row['at']})
            if row['closed_at'] is None and row['latest'] is not None:
                marker = row['latest'],row['kind']=='developer_replied',row['kind']
                if latest is None or marker > latest:
                    latest = marker
        status = ticket['status']
        if status=='resolved' and ticket['resolved_at']:
            events.append({'kind':'resolved','at':ticket['resolved_at']})
        elif status=='in_progress' and latest:
            status = 'developer_replied' if latest[2]=='developer_replied' else 'waiting_developer'
        return {'status':status,'events':[
            {**event,'at':event['at'].isoformat()} for event in sorted(
                (event for event in events if event['at'] is not None),key=lambda event:event['at'])]}
