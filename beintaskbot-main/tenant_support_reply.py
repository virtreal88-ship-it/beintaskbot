"""Exact support-case route and confirmed replies sent from the case card."""
from tenant_linear_policy import TenantLinearError, identifier
from tenant_operator_access import access, assert_route
from tenant_support_access import require


def require_route(cur, session, ticket_id, *, lock=False):
    tenant, _, _ = require(cur, session, ticket_id)
    cur.execute("""SELECT c.lead_id,t.channel_id::text,t.conversation_id
        FROM saas_support_tickets t JOIN saas_connect_conversations c
          ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id
          AND c.conversation_id=t.conversation_id
        WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid""" + (' FOR SHARE OF t' if lock else ''),
        (tenant, identifier(ticket_id)))
    route = cur.fetchone()
    if not route:
        raise TenantLinearError('Связанный диалог недоступен.', 404)
    return route


def require_dialog_view(cur, session, route):
    tenant, _, policy = access(cur, session, 'dialogs')
    assert_route(cur, tenant, policy, 'connect', route['conversation_id'],
                 route['channel_id'], route['lead_id'])
    return tenant


def verified_case_phone(cur, tenant, route):
    import re
    from tenant_connect_direct_identity import direct_identity, verified_phone_jid
    from tenant_connect_identity import conflicted

    channel, conversation = route['channel_id'], route['conversation_id']
    if not direct_identity(conversation) or conflicted(cur, tenant, channel, conversation):
        return ''
    verified = verified_phone_jid(cur, tenant, channel, conversation)
    match = re.fullmatch(r'([1-9][0-9]{5,14})@s[.]whatsapp[.]net', verified or '')
    return '+' + match[1] if match else ''


def require_responsible_case(cur, session, ticket_id, route):
    """Authorize only the active assignee with case update access."""
    tenant, actor, _ = require(cur, session, ticket_id, 'update')
    cur.execute("""SELECT customer_phone FROM saas_support_tickets
      WHERE tenant_id=%s::uuid AND id=%s::uuid AND assigned_to=%s AND deleted_at IS NULL
        AND channel_id=%s::uuid AND conversation_id=%s FOR SHARE""",
        (tenant, identifier(ticket_id), actor, route['channel_id'], route['conversation_id']))
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('Только ответственный может начать чат из этого обращения.',403)
    return tenant, actor, row['customer_phone']


def assignee_case_phone(cur, session, ticket_id, route, *, sending_channel=None):
    """Treat a validated case number as case data, not permission on its source."""
    tenant, actor, saved_phone = require_responsible_case(cur, session, ticket_id, route)
    if sending_channel is not None:
        cur.execute("""SELECT 1 FROM saas_dialog_source_members WHERE tenant_id=%s::uuid
          AND provider='connect' AND source_id=%s::uuid AND employee_id=%s FOR SHARE""",
            (tenant, sending_channel, actor))
        if not cur.fetchone():
            raise TenantLinearError('Выберите свой доступный WhatsApp-источник.',403)
    live_phone = verified_case_phone(cur, tenant, route)
    return live_phone if live_phone and live_phone == saved_phone else ''


def assignee_history(session, ticket_id, before=None):
    """Read only the case's frozen evidence, never the original live inbox."""
    from tenant_support_case_context import card_history_projection, load_scope, messages
    from tenant_support_inbox_store import public
    from tenant_platform import _connect

    with _connect() as conn, conn.cursor() as cur:
        route = require_route(cur, session, ticket_id)
        tenant, _, _ = require_responsible_case(cur, session, ticket_id, route)
        scope = card_history_projection(cur, load_scope(cur, tenant, ticket_id,
                                                       route['channel_id'], route['conversation_id']))
        size = 20
        rows = messages(cur, scope, limit=size+1, before=before)
        next_before = str(rows[-size]['id']) if len(rows)>size else None
        fields = ('id','direction','author_name','body','message_type','happened_at','created_at')
        return {'messages':[public({field: row.get(field) for field in fields}) for row in rows[-size:]],
                'next_before':next_before}


def context(session, ticket_id):
    from tenant_chat_send_store import authority, ensure_schema
    from tenant_platform import TenantPlatformError, _connect
    from tenant_support_inbox_store import public

    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            route = require_route(cur, session, ticket_id)
            try:
                tenant = require_dialog_view(cur, session, route)
            except TenantLinearError as error:
                if error.status not in (403, 404, 409):
                    raise
                return {'route': route, 'can_send': False, 'messages': []}

            try:
                access(cur, session, 'dialogs', 'update')
                _, connection, _ = authority(cur, session, route['lead_id'])
                can_send = connection == ['connect', route['channel_id'], route['conversation_id']]
            except TenantLinearError as error:
                if error.status not in (403, 404, 409, 503):
                    raise
                can_send = False
            except TenantPlatformError as error:
                if str(error) not in {'native_source_unavailable', 'native_source_changed'}:
                    raise
                can_send = False
            cur.execute("""SELECT DISTINCT m.id,m.external_id,m.direction,m.author_name,
                    m.body,m.message_type,m.happened_at,m.created_at
                FROM saas_chat_send_receipts r JOIN saas_crm_messages m
                  ON m.tenant_id=r.tenant_id AND m.external_id='connect:'||r.message_id
                  AND m.kommo_lead_id=r.lead_id
                WHERE r.tenant_id=%s::uuid AND r.lead_id=%s AND r.state='accepted'
                  AND r.route->>'support_ticket_id'=%s
                  AND m.channel=%s AND m.direction='outgoing' AND m.message_type='text'
                ORDER BY m.happened_at DESC NULLS LAST,m.id DESC LIMIT 50""",
                (tenant, route['lead_id'], identifier(ticket_id), 'connect:'+route['channel_id']))
            return {'route': route, 'can_send': can_send, 'messages': [public(row) for row in reversed(cur.fetchall())]}


def linked_dialogues(session, ticket_id):
    """Return distinct authorized WhatsApp routes, without opening their history."""
    import re
    from tenant_connect_direct_identity import verified_phone_jid
    from tenant_connect_identity import conflicted
    from tenant_connect_transport import _schema as ensure_connect_schema
    from tenant_operator_dialogs import projection, runtime_flag, search_overview_matches
    from tenant_platform import _connect

    with _connect() as conn:
        from tenant_ai_agents_schema import ensure_schema
        ensure_schema(conn)
        ensure_connect_schema(conn)
        with conn.cursor() as cur:
            route = require_route(cur, session, ticket_id)
            tenant, _, policy = access(cur, session, 'dialogs')
            channel, jid, lead = route['channel_id'], route['conversation_id'], route['lead_id']
            original_visible = search_overview_matches(cur, tenant, policy, channel, jid, lead, jid)
            if original_visible:
                phone = verified_case_phone(cur, tenant, route)
            else:
                try:
                    phone = assignee_case_phone(cur, session, ticket_id, route)
                except TenantLinearError as error:
                    if error.status not in (403,404):
                        raise
                    raise TenantLinearError('Связанный диалог недоступен.',404) from None
            digits = phone.lstrip('+')
            verified = digits+'@s.whatsapp.net' if phone else ''
            aliases = [verified, digits+'@c.us'] if phone and original_visible else []
            group = original_visible and bool(re.fullmatch(r'[1-9][0-9-]{4,48}@g[.]us', jid))
            sql, scopes = projection(cur, policy, allow_closed_archive=True, search_overview=True)
            cur.execute(sql + """
              SELECT v.provider, v.lead_id, v.channel_id, v.conversation_id, v.channel_name,
                     v.customer_name, (v.channel_id=%s AND v.conversation_id=%s AND v.lead_id=%s) AS original,
                     EXISTS (SELECT 1 FROM saas_support_ticket_dialog_routes l
                       WHERE l.tenant_id=%s::uuid AND l.ticket_id=%s::uuid
                         AND l.channel_id::text=v.channel_id AND l.conversation_id=v.conversation_id) AS case_linked
              FROM visible v WHERE v.provider='connect' AND (
                (%s AND v.channel_id=%s AND v.conversation_id=%s AND v.lead_id=%s)
                OR (%s AND v.conversation_id=%s)
                OR v.conversation_id=ANY(%s::text[])
                OR EXISTS (SELECT 1 FROM saas_connect_direct_identities i
                   WHERE i.tenant_id=%s::uuid AND i.connect_channel_id::text=v.channel_id
                     AND i.canonical_conversation_id=v.conversation_id AND i.identity_key=ANY(%s::text[]))
                OR EXISTS (SELECT 1 FROM saas_support_ticket_dialog_routes l
                   WHERE l.tenant_id=%s::uuid AND l.ticket_id=%s::uuid
                     AND l.channel_id::text=v.channel_id AND l.conversation_id=v.conversation_id)
              ) AND (%s OR NOT (v.channel_id=%s AND v.conversation_id=%s AND v.lead_id=%s))
              ORDER BY original DESC, case_linked DESC, v.channel_name, v.channel_id, v.lead_id LIMIT 25
            """, (tenant,tenant,*scopes,runtime_flag('AI_AGENTS_ENABLED'),
                  channel,jid,lead,tenant,identifier(ticket_id),original_visible,channel,jid,lead,group,jid,aliases,
                  tenant,aliases,tenant,identifier(ticket_id),original_visible,channel,jid,lead))
            rows=cur.fetchall()
            dialogs = []
            for row in rows:
                if not row['original'] and not group and (
                    conflicted(cur, tenant, row['channel_id'], row['conversation_id'])
                    or verified_phone_jid(cur, tenant, row['channel_id'], row['conversation_id']) != verified
                ):
                    continue
                # IDs are serialized as strings to preserve exact browser comparisons.
                dialogs.append({**row,'lead_id':str(row['lead_id']),
                                'case_linked':row['case_linked'] is True})
            return {'dialogs':dialogs,'verified_phone':phone,'case_history_only':not original_visible}
