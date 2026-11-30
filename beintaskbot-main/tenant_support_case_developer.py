"""Explicit developer messages and seven-day public links for the support card."""
import base64
from datetime import datetime
import hashlib
import hmac
import json
import os
import re
import uuid

from tenant_linear_policy import TenantLinearError, identifier
from tenant_support_access import require
from tenant_support_case_context import all_messages, card_history_projection, load_scope
from tenant_platform_core import _fernet
import tenant_dialog_consultations as flow


# Cross-source identity is the full WhatsApp address. A source-local alias
# still works when marked on that exact source.
_SHARED_WHATSAPP_ADDRESS=r'^(?:[1-9][0-9]{5,22}@s\.whatsapp\.net|[0-9]{5,30}(?:-[0-9]{5,20})?@g\.us)$'


def _scope(cur, profile, ticket):
    from tenant_operator_access import access, assert_route
    tenant, actor, _ = require(cur, profile, ticket)
    scope = load_scope(cur, tenant, ticket)
    _, _, policy = access(cur, profile, 'dialogs', 'view')
    assert_route(cur,tenant,policy,'connect',scope['conversation_id'],scope['channel_id'],scope['lead_id'],
                 allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
    return tenant, actor, policy, scope


def _target(cur, tenant, policy, scope, channel, conversation):
    if (channel, conversation) == (scope['channel_id'], scope['conversation_id']):
        raise TenantLinearError('Выберите отдельный чат разработчика.', 400)
    return delivery_target(cur,tenant,policy,channel,conversation)


def delivery_target(cur,tenant,policy,channel,conversation):
    if not re.fullmatch(_SHARED_WHATSAPP_ADDRESS,conversation):
        return flow.developer_target(cur,tenant,policy,channel,conversation)
    from tenant_operator_dialogs import projection
    from tenant_ai_agent_runtime_flags import enabled
    target=flow.route(cur,tenant,policy,channel,conversation)
    sql,params=projection(cur,policy,duplicate_metadata_only=True)
    cur.execute(sql+'''SELECT 1 FROM visible marked JOIN saas_dialog_developer_markers m
      ON m.tenant_id=%s::uuid AND m.channel_id::text=marked.channel_id
        AND m.conversation_id=marked.conversation_id AND m.enabled
      WHERE marked.provider='connect' AND marked.channel_active AND marked.conversation_id=%s
      ORDER BY (marked.channel_id=%s) DESC,marked.channel_id LIMIT 1 FOR SHARE OF m''',
      (tenant,tenant,*params,enabled('AI_AGENTS_ENABLED'),tenant,conversation,channel))
    if not cur.fetchone():
        raise TenantLinearError('Получатель больше не отмечен Developer. Обновите список.',409)
    return target


def _whatsapp_available(cur, tenant, source):
    from tenant_platform_core import TenantPlatformError
    from tenant_whatsapp_native_transport import bind
    try:
        route=bind(cur,{'tenant_id':tenant,'channel_id':source['channel_id'],'api_key':''})
    except TenantPlatformError:
        return False
    return bool(route.get('native') or
                source['connected'] and source['status'] not in ('disabled','error','disconnected'))


def require_whatsapp(cur, tenant, channel):
    cur.execute("""SELECT ch.connect_channel_id::text AS channel_id,ch.status,EXISTS(
        SELECT 1 FROM saas_tenant_integrations i WHERE i.tenant_id=ch.tenant_id
          AND i.provider='connect' AND i.status='connected' FOR SHARE) AS connected
      FROM saas_connect_channels ch
      WHERE ch.tenant_id=%s::uuid AND ch.connect_channel_id=%s::uuid AND ch.active FOR SHARE OF ch""",
      (tenant,channel))
    source=cur.fetchone()
    if not source or not _whatsapp_available(cur,tenant,source):
        raise TenantLinearError('Источник WhatsApp недоступен.',409)


def _eligible_targets(cur, tenant, policy, scope, send_policy, recipient_key):
    from tenant_operator_dialogs import projection
    from tenant_ai_agent_runtime_flags import enabled
    from tenant_dialog_access import sql_filter
    if send_policy is None:return []
    sql, params = projection(cur, policy, duplicate_metadata_only=True)
    cur.execute(sql + '''
      SELECT v.channel_id,v.conversation_id,v.customer_name,v.channel_name,
         CASE WHEN v.conversation_id ~ %s THEN v.conversation_id
              ELSE v.channel_id||':'||v.conversation_id END AS recipient_key,
         ch.status,EXISTS(SELECT 1 FROM saas_tenant_integrations i WHERE i.tenant_id=ch.tenant_id
           AND i.provider='connect' AND i.status='connected') AS connected
      FROM visible v JOIN saas_connect_channels ch ON ch.tenant_id=%s::uuid AND ch.connect_channel_id::text=v.channel_id
      WHERE v.provider='connect' AND v.channel_active AND (v.channel_id,v.conversation_id)<>(%s,%s)
        AND (CASE WHEN v.conversation_id ~ %s THEN v.conversation_id
                  ELSE v.channel_id||':'||v.conversation_id END)=%s
        AND EXISTS(SELECT 1 FROM visible marked JOIN saas_dialog_developer_markers m ON m.tenant_id=ch.tenant_id
          AND m.channel_id::text=marked.channel_id AND m.conversation_id=marked.conversation_id AND m.enabled
          WHERE marked.provider='connect' AND marked.channel_active AND marked.conversation_id=v.conversation_id
            AND (marked.channel_id=v.channel_id OR v.conversation_id ~ %s))
        AND ch.active AND '''+
      sql_filter(send_policy,'v.provider','v.channel_id','update')+
      ' ORDER BY v.customer_name,v.channel_id,v.conversation_id LIMIT 200',
      (tenant,tenant,*params,enabled('AI_AGENTS_ENABLED'),_SHARED_WHATSAPP_ADDRESS,tenant,
       scope['channel_id'],scope['conversation_id'],_SHARED_WHATSAPP_ADDRESS,
       recipient_key,_SHARED_WHATSAPP_ADDRESS))
    result,available=[],{}
    for row in cur.fetchall():
        channel=row['channel_id']
        if channel not in available:available[channel]=_whatsapp_available(cur,tenant,row)
        if available[channel]:result.append({key:row[key] for key in
            ('channel_id','conversation_id','customer_name','channel_name','recipient_key')})
    return result


def active_chat(cur, tenant, ticket):
    cur.execute("""SELECT id::text,channel_id::text,conversation_id,opened_at FROM saas_support_developer_chats
      WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND closed_at IS NULL""",(tenant,ticket))
    return cur.fetchone()


def may_resolve(cur, tenant, ticket):
    cur.execute("""SELECT 1 FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid
      AND deleted_at IS NULL FOR UPDATE""",(tenant,ticket))
    return bool(cur.fetchone()) and not active_chat(cur,tenant,ticket) and not _starting_chat(cur,tenant,ticket)


def ensure_no_open_chat(cur, tenant, ticket):
    # Callers hold the support ticket row for update, also used by start/end.
    if active_chat(cur,tenant,ticket) or _starting_chat(cur,tenant,ticket):
        raise TenantLinearError('support_developer_chat_open',409)


def _starting_chat(cur, tenant, ticket, *, exclude=None):
    cur.execute("""SELECT 1 FROM saas_consultation_group_deliveries d
      JOIN saas_internal_consultations c ON c.tenant_id=d.tenant_id AND c.id=d.consultation_id
      WHERE d.tenant_id=%s::uuid AND d.case_id=%s::uuid AND c.evidence->>'case_chat_initial_v2'='true'
        AND c.evidence->>'case_chat_id'=d.request_id::text
        AND d.state IN ('ready','sending','pending','unknown')
        AND (%s::uuid IS NULL OR d.request_id<>%s::uuid) LIMIT 1""", (tenant,ticket,exclude,exclude))
    return bool(cur.fetchone())


def _chat_scope(cur, profile, ticket):
    tenant,actor,policy,scope=_scope(cur,profile,ticket)
    require(cur,profile,ticket,'update')
    return tenant,actor,policy,scope


def require_draft_chat(cur, profile, ticket, chat_id):
    tenant,_,policy,scope=_chat_scope(cur,profile,ticket)
    chat=active_chat(cur,tenant,ticket)
    if not chat or chat['id']!=chat_id:
        raise TenantLinearError('support_developer_chat_closed',409)
    send_policy=_send_policy(cur,profile,tenant,ticket,scope)
    if not send_policy or not _can_send_to(cur,tenant,policy,scope,send_policy,chat):
        raise TenantLinearError('Нет доступа к отправке разработчику.',403)


def _lock_ticket(cur, tenant, ticket):
    cur.execute("""SELECT status FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid
      AND deleted_at IS NULL FOR UPDATE""",(tenant,ticket))
    row=cur.fetchone()
    if not row:raise TenantLinearError('Обращение недоступно.',404)
    return row


def chat_action(profile, ticket, payload):
    ticket=identifier(ticket)
    if payload.get('action')!='end' or set(payload)!={'action','chat_id'}:
        raise TenantLinearError('Некорректный запрос.',400)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant,actor,_,_=_chat_scope(cur,profile,ticket)
        _lock_ticket(cur,tenant,ticket)
        require(cur,profile,ticket,'update',lock=True)
        current=active_chat(cur,tenant,ticket)
        chat_id=identifier(payload['chat_id'])
        if current and current['id']==chat_id:
            cur.execute("""UPDATE saas_support_developer_chats SET closed_by=%s,closed_at=clock_timestamp()
              WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND id=%s::uuid AND closed_at IS NULL""",
              (actor,tenant,ticket,chat_id))
            return {'active_chat':None}
        return {'active_chat':_public_chat(current,False)}


def _public_chat(current, allowed):
    if not current:return None
    if allowed:return dict(current)
    return {'id':current['id'],'restricted':True}


def _send_policy(cur, profile, tenant, ticket, scope):
    from tenant_operator_access import access
    from tenant_dialog_access import require_source
    try:
        require(cur,profile,ticket,'update')
        _,_,policy=access(cur,profile,'dialogs','update')
        require_source(cur,tenant,policy,'connect',scope['channel_id'],'update')
        return policy
    except TenantLinearError:
        return None


def _can_send_to(cur, tenant, policy, scope, send_policy, active):
    from tenant_dialog_access import require_source
    channel,conversation=active['channel_id'],active['conversation_id']
    try:
        require_source(cur,tenant,send_policy,'connect',channel,'update')
        _target(cur,tenant,policy,scope,channel,conversation)
        require_whatsapp(cur,tenant,channel)
        return True
    except TenantLinearError:
        return False


def recipient(channel, conversation):
    return conversation if re.fullmatch(_SHARED_WHATSAPP_ADDRESS,conversation) else channel+':'+conversation


def directory_revision(cur, tenant, policy):
    from tenant_dialog_access import sql_filter
    from tenant_dialog_lifecycle import visibility_sql
    col='ch.connect_channel_id::text'
    allowed=sql_filter(policy,"'connect'",col)
    can_write=sql_filter(policy,"'connect'",col,'update')
    visible=visibility_sql(cur,policy,"'connect'",col,'m.conversation_id')
    cur.execute(f"""SELECT md5(concat(
        (SELECT COALESCE(MAX(updated_at)::text,'0') FROM saas_dialog_developer_markers WHERE tenant_id=%s::uuid),
        COALESCE(string_agg(concat_ws(':',ch.connect_channel_id,ch.active,ch.status,ch.name,({can_write})),
                            ',' ORDER BY ch.connect_channel_id),''),
        (SELECT COALESCE(MAX(i.updated_at)::text,'0') FROM saas_tenant_integrations i
          WHERE i.tenant_id=%s::uuid AND i.provider='connect'),
        (SELECT string_agg(m.channel_id::text||':'||m.conversation_id, ',' ORDER BY m.channel_id,m.conversation_id)
          FROM saas_dialog_developer_markers m JOIN saas_connect_channels ch
            ON ch.tenant_id=m.tenant_id AND ch.connect_channel_id=m.channel_id
          WHERE m.tenant_id=%s::uuid AND m.enabled AND ch.active AND ({allowed}) AND ({visible}))
      )) AS revision FROM saas_connect_channels ch WHERE ch.tenant_id=%s::uuid AND ({allowed})""",
      (tenant,tenant,tenant,tenant))
    return cur.fetchone()['revision']


def directory_snapshot(cur, tenant, policy):
    from tenant_operator_dialogs import projection
    from tenant_ai_agent_runtime_flags import enabled
    revision=directory_revision(cur,tenant,policy)
    sql,params=projection(cur,policy,duplicate_metadata_only=True)
    cur.execute(sql+"""SELECT v.channel_id,v.conversation_id,v.customer_name
      FROM visible v JOIN saas_dialog_developer_markers m ON m.tenant_id=%s::uuid
        AND m.channel_id::text=v.channel_id AND m.conversation_id=v.conversation_id AND m.enabled
      WHERE v.provider='connect' AND v.channel_active
      ORDER BY v.customer_name,v.channel_id,v.conversation_id LIMIT 200""",
      (tenant,tenant,*params,enabled('AI_AGENTS_ENABLED'),tenant))
    entries={}
    for row in cur.fetchall():
        key=recipient(row['channel_id'],row['conversation_id'])
        entries.setdefault(key,{'recipient_key':key,'customer_name':row['customer_name'] or row['conversation_id']})
    return {'revision':revision,'recipients':list(entries.values())}


def workspace_directory(profile):
    from tenant_operator_access import access
    with flow._connect() as conn, conn.cursor() as cur:
        try:
            access(cur,profile,'support','update')
            tenant,_,policy=access(cur,profile,'dialogs','view')
            access(cur,profile,'dialogs','update')
        except TenantLinearError:
            return None
        cur.execute("SELECT to_regclass('saas_dialog_developer_markers') AS present")
        if cur.fetchone()['present']:
            return directory_snapshot(cur,tenant,policy)


def select_recipient(profile, ticket, key):
    if not isinstance(key,str) or not 1<=len(key)<=250:
        raise TenantLinearError('Выберите разработчика.',400)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant,_,policy,scope=_scope(cur,profile,identifier(ticket))
        send_policy=_send_policy(cur,profile,tenant,ticket,scope)
        if send_policy is None:
            raise TenantLinearError('Нет доступа к отправке разработчику.',403)
        targets=_eligible_targets(cur,tenant,policy,scope,send_policy,key)
        if not targets:
            raise TenantLinearError('Получатель или источник WhatsApp больше недоступен.',409)
        return {'destinations':targets}


def _read_history(cur, profile, tenant, actor, policy, scope, ticket, boundary, page_size, chat_id=None):
    send_policy=_send_policy(cur,profile,tenant,ticket,scope)
    cur.execute("""SELECT h.id::text,h.channel_id::text,h.conversation_id,h.opened_at,h.closed_at,
        c.lead_id,initial.consultation_id,ch.name AS channel_name,c.phone AS recipient_phone,
        COALESCE(NULLIF(c.manual_display_name,''),NULLIF(c.display_name,''),c.contact_name) AS recipient_name,
        opener.display_name AS opener_name,closer.display_name AS closer_name
      FROM saas_support_developer_chats h
      LEFT JOIN saas_connect_conversations c ON c.tenant_id=h.tenant_id AND c.connect_channel_id=h.channel_id
        AND c.conversation_id=h.conversation_id
      LEFT JOIN saas_connect_channels ch ON ch.tenant_id=h.tenant_id AND ch.connect_channel_id=h.channel_id
      LEFT JOIN saas_tenant_members opener ON opener.tenant_id=h.tenant_id AND opener.telegram_id=h.opened_by
      LEFT JOIN saas_tenant_members closer ON closer.tenant_id=h.tenant_id AND closer.telegram_id=h.closed_by
      LEFT JOIN LATERAL (
        SELECT d.consultation_id::text FROM saas_consultation_group_deliveries d
        JOIN saas_internal_consultations i ON i.tenant_id=d.tenant_id AND i.id=d.consultation_id
        WHERE d.tenant_id=h.tenant_id AND d.case_id=h.ticket_id AND d.channel_id=h.channel_id
          AND d.conversation_id=h.conversation_id AND d.state='sent' AND d.media_metadata='{}'::jsonb
          AND i.evidence->>'case_chat_id'=h.id::text
        ORDER BY d.created_at,d.request_id LIMIT 1
      ) initial ON TRUE
      WHERE h.tenant_id=%s::uuid AND h.ticket_id=%s::uuid
        AND (%s::uuid IS NULL OR h.id=%s::uuid)
        AND (%s::timestamptz IS NULL OR h.closed_at IS NULL OR h.opened_at<=%s::timestamptz)
      ORDER BY h.opened_at DESC,h.id DESC LIMIT %s""",(tenant,ticket,chat_id,chat_id,boundary[0],boundary[0],page_size + 1))
    sessions=cur.fetchall()
    starting=_starting_chat(cur,tenant,ticket)
    cur.execute('''WITH history AS (
      SELECT d.request_id::text AS message_id,d.body,d.state,d.created_at,d.channel_id::text,d.conversation_id,
             m.display_name AS author_name,'outgoing' AS direction,h.id::text AS chat_id,h.opened_at AS chat_opened_at,
             d.media_metadata->>'type' AS media_type,
             CASE WHEN d.media_metadata<>'{}'::jsonb AND d.state='sent' AND d.connect_message_id<>''
               THEN 'connect:'||d.connect_message_id END AS external_id,
             d.media_metadata->>'name' AS attachment_name,
             NULLIF(d.provider_message_id,'') AS provider_message_id,
             c.evidence->>'case_quote_provider_id' AS quoted_provider_message_id,
             CASE WHEN message.raw->>'status' IN ('delivered','read','failed') THEN message.raw->>'status'
               WHEN d.media_metadata->>'delivery_state' IN ('delivered','read','failed') THEN d.media_metadata->>'delivery_state'
               WHEN d.state IN ('sent','pending','unknown') THEN d.state
               WHEN d.state='blocked' THEN 'failed' ELSE 'pending' END AS delivery_state
      FROM saas_consultation_group_deliveries d
      JOIN saas_internal_consultations c ON c.tenant_id=d.tenant_id AND c.id=d.consultation_id AND c.case_id=d.case_id
      LEFT JOIN saas_support_developer_chats h ON h.tenant_id=d.tenant_id AND h.ticket_id=d.case_id
        AND h.id::text=c.evidence->>'case_chat_id' AND h.channel_id=d.channel_id AND h.conversation_id=d.conversation_id
      LEFT JOIN saas_tenant_members m ON m.tenant_id=d.tenant_id AND m.telegram_id=d.created_by
      LEFT JOIN saas_crm_messages message ON message.tenant_id=d.tenant_id AND d.connect_message_id<>''
        AND message.external_id='connect:'||d.connect_message_id AND message.direction='outgoing'
        AND message.channel='connect:'||d.channel_id::text
      WHERE d.tenant_id=%s::uuid AND d.case_id=%s::uuid AND c.evidence->>'case_manual_v1'='true'
        AND (h.id IS NOT NULL OR NOT (c.evidence ? 'case_chat_id'))
        AND (%s::uuid IS NULL OR h.id=%s::uuid)
      UNION ALL
      SELECT r.id::text,r.body,'received',r.happened_at,r.channel_id::text,r.conversation_id,r.author,'incoming',
             h.id::text,h.opened_at,r.message_type,r.source_external_id,NULL,
             source_message.raw->>'externalMessageId',source_message.raw->>'quotedExternalMessageId',NULL
      FROM saas_internal_consultations c
      JOIN saas_dialog_consultation_replies r ON r.tenant_id=c.tenant_id AND r.consultation_id=c.id
      JOIN saas_support_developer_chats h ON h.tenant_id=c.tenant_id AND h.ticket_id=c.case_id
        AND h.id::text=c.evidence->>'case_chat_id' AND h.channel_id=r.channel_id AND h.conversation_id=r.conversation_id
      LEFT JOIN saas_crm_messages source_message ON source_message.tenant_id=r.tenant_id
        AND source_message.external_id=r.source_external_id AND source_message.channel='connect:'||r.channel_id::text
        AND source_message.direction='incoming'
      WHERE c.tenant_id=%s::uuid AND c.case_id=%s::uuid AND r.source_kind='provider'
        AND (h.closed_at IS NULL OR (r.happened_at<=h.closed_at AND r.created_at<=h.closed_at))
        AND (%s::uuid IS NULL OR h.id=%s::uuid))
      SELECT * FROM history WHERE (%s::timestamptz IS NULL OR (created_at,message_id)<(%s::timestamptz,%s))
      ORDER BY created_at DESC,message_id DESC LIMIT %s''',
      (tenant,ticket,chat_id,chat_id,tenant,ticket,chat_id,chat_id,boundary[0],*boundary,page_size + 1))
    deliveries=cur.fetchall()
    current=active_chat(cur,tenant,ticket)
    authorised = {}
    for row in [*deliveries,*sessions]:
        key = (row['channel_id'], row['conversation_id'])
        if key not in authorised:
            authorised[key]=_can_view_target(cur,tenant,actor,policy,row)
    sessions=[row for row in sessions if authorised[(row['channel_id'],row['conversation_id'])]]
    active=next((row for row in sessions if current and row['id']==current['id']),None)
    if active:
        active['can_send']=bool(send_policy and _can_send_to(cur,tenant,policy,scope,send_policy,active))
        active['lead_id']=str(active['lead_id'] or '')
    visible=[row for row in reversed(deliveries[:page_size]) if authorised[(row['channel_id'],row['conversation_id'])]]
    # A cursor comes from visible data; it cannot disclose another target's timestamp.
    first=visible[0] if visible and len(deliveries)>page_size else None
    before=f"{first['created_at'].isoformat()}|{first['message_id']}" if first else None
    session_fields=('id','opened_at','closed_at','lead_id','channel_id','conversation_id','channel_name',
                    'recipient_name','recipient_phone','opener_name','closer_name')
    return {'can_start':send_policy is not None,'active_chat':active or _public_chat(current,False),'starting_chat':starting,
            'sessions':[{k:row[k] for k in session_fields} for row in sessions],
            'deliveries':visible,'next_before':before}


def read(profile, ticket, before=None, *, chat_id=None):
    ticket=identifier(ticket)
    boundary=(None,None)
    if before:
        try:
            stamp,message_id=before.split('|')
            stamp=datetime.fromisoformat(stamp)
            if stamp.tzinfo is None:
                raise ValueError()
            boundary=stamp,identifier(message_id)
        except (AttributeError,ValueError):
            raise TenantLinearError('Страница переписки недоступна.',400) from None
    if chat_id:
        chat_id=identifier(chat_id)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant,actor,policy,scope=_scope(cur,profile,ticket)
        return _read_history(cur,profile,tenant,actor,policy,scope,ticket,boundary,30,chat_id)


def _workspace_ready(cur):
    cur.execute("""SELECT to_regclass('saas_consultation_group_deliveries') IS NOT NULL
        AND to_regclass('saas_dialog_developer_markers') IS NOT NULL AS ready""")
    return cur.fetchone()['ready']


def _session_revision(cur,tenant,actor,policy,ticket,chat_id=None):
    current=active_chat(cur,tenant,ticket)
    active_id=current['id'] if current else None
    tracked=active_id or chat_id
    starting=_starting_chat(cur,tenant,ticket)
    if not tracked:
        return ('pending' if starting else '0'),active_id,starting
    if not current:
        cur.execute("""SELECT channel_id::text,conversation_id FROM saas_support_developer_chats
          WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND id=%s::uuid""",(tenant,ticket,tracked))
        current=cur.fetchone()
    if not current or not _can_view_target(cur,tenant,actor,policy,current):
        # Still notify the client to clear any previously visible history.
        return 'restricted',None,starting
    cur.execute("""WITH session AS MATERIALIZED (
      SELECT id,tenant_id,case_id FROM saas_internal_consultations
      WHERE tenant_id=%s::uuid AND case_id=%s::uuid AND evidence->>'case_chat_id'=%s
    )
    SELECT md5(concat_ws('|',
      (SELECT concat_ws(':',max(d.updated_at),count(*),
          string_agg(message.raw->>'status',',' ORDER BY d.request_id))
        FROM session c JOIN saas_consultation_group_deliveries d
          ON d.tenant_id=c.tenant_id AND d.consultation_id=c.id AND d.case_id=c.case_id
        LEFT JOIN saas_crm_messages message ON message.tenant_id=d.tenant_id AND d.connect_message_id<>''
          AND message.external_id='connect:'||d.connect_message_id AND message.direction='outgoing'
          AND message.channel='connect:'||d.channel_id::text),
      (SELECT concat_ws(':',max(r.created_at),count(*)) FROM session c
        JOIN saas_dialog_consultation_replies r ON r.tenant_id=c.tenant_id AND r.consultation_id=c.id
          AND r.source_kind='provider')
    )) AS revision""",(tenant,ticket,tracked))
    tag=cur.fetchone()['revision']
    return f'{active_id or "-"}:{int(starting)}:{tag}',active_id,starting


def _can_view_target(cur,tenant,actor,policy,row):
    from tenant_dialog_access import require_source
    from tenant_dialog_lifecycle import require_access
    channel,conversation=row['channel_id'],row['conversation_id']
    try:
        require_source(cur,tenant,policy,'connect',channel,'view')
        require_access(cur,tenant,actor,'connect',channel,conversation,'view',allow_closed_archive=True,
                       owner=policy.profile.get('role')=='owner')
        return True
    except TenantLinearError:
        return False


def _history_access_revision(cur, tenant, policy, ticket):
    # Newly visible messages do not invalidate an already authorized history page.
    from tenant_dialog_access import sql_filter
    from tenant_dialog_lifecycle import visibility_sql
    source = 'targets.channel_id'
    source_allowed = sql_filter(policy, "'connect'", source)
    visible = visibility_sql(cur, policy, "'connect'", source, 'targets.conversation_id',
                             allow_closed_archive=True)
    cur.execute(f'''
      WITH targets AS (
        SELECT channel_id::text, conversation_id FROM saas_support_developer_chats
         WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid
        UNION
        SELECT d.channel_id::text, d.conversation_id FROM saas_consultation_group_deliveries d
         JOIN saas_internal_consultations c ON c.tenant_id=d.tenant_id AND c.id=d.consultation_id AND c.case_id=d.case_id
         WHERE d.tenant_id=%s::uuid AND d.case_id=%s::uuid
           AND c.evidence->>'case_manual_v1'='true' AND NOT (c.evidence ? 'case_chat_id')
      )
      SELECT coalesce(md5(string_agg(channel_id||':'||conversation_id, ',' ORDER BY channel_id,conversation_id)), '0') AS revision
      FROM targets WHERE NOT (({source_allowed}) AND ({visible}))''', (tenant,ticket,tenant,ticket))
    return cur.fetchone()['revision']


def card_workspace(cur, profile, ticket):
    if not _workspace_ready(cur):
        return None
    try:
        tenant,actor,policy,scope=_scope(cur,profile,ticket)
    except TenantLinearError:
        return {'available':False}
    from tenant_dialog_company_set import revision_for_viewer
    revision,active_id,starting=_session_revision(cur,tenant,actor,policy,ticket)
    if not (active_id or starting):
        cur.execute("""SELECT EXISTS(SELECT 1 FROM saas_support_developer_chats
            WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid)
          OR EXISTS(SELECT 1 FROM saas_internal_consultations
            WHERE tenant_id=%s::uuid AND case_id=%s::uuid AND evidence->>'case_manual_v1'='true') AS has_history""",
            (tenant,ticket,tenant,ticket))
        has_history=cur.fetchone()['has_history']
    else:
        has_history=True
    result={'available':True,'revision':revision,
        'directory_revision':directory_revision(cur,tenant,policy),
        'history_access_revision':_history_access_revision(cur,tenant,policy,ticket) if has_history else '0',
        'company_revision':revision_for_viewer(cur,tenant,policy)}
    if has_history:
        result.update(_read_history(cur,profile,tenant,actor,policy,scope,ticket,(None,None),30))
    else:
        result['can_start']=_send_policy(cur,profile,tenant,ticket,scope) is not None
    return result


def read_workspace(profile, ticket):
    with flow._connect() as conn, conn.cursor() as cur:
        return card_workspace(cur, profile, identifier(ticket)) or {'available': False}


def watch(profile, ticket, chat_id=None):
    if chat_id:
        chat_id=identifier(chat_id)
    ticket=identifier(ticket)
    from tenant_dialog_company_set import revision_for_viewer
    with flow._connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '3000ms'")
        cur.execute("SET LOCAL lock_timeout = '500ms'")
        tenant,actor,policy,scope=_scope(cur,profile,ticket)
        revision,active_id,starting=_session_revision(cur,tenant,actor,policy,ticket,chat_id)
        return {'revision':revision,'active_id':active_id,'starting_chat':starting,
                'can_start':_send_policy(cur,profile,tenant,ticket,scope) is not None,
                'directory_revision':directory_revision(cur,tenant,policy),
                'history_access_revision':_history_access_revision(cur,tenant,policy,ticket),
                'company_revision':revision_for_viewer(cur,tenant,policy)}


def read_directory(profile, ticket):
    with flow._connect() as conn, conn.cursor() as cur:
        tenant,_,policy,_=_scope(cur,profile,identifier(ticket))
        if not policy.allows_action('support','update') or not policy.allows_action('dialogs','update'):
            return {'revision':directory_revision(cur,tenant,policy),'recipients':[]}
        return directory_snapshot(cur,tenant,policy)


def _quote_provider_id(cur, tenant, ticket, chat_id, channel, conversation, quote_id):
    cur.execute('''WITH session_consultations AS (
        SELECT id FROM saas_internal_consultations WHERE tenant_id=%(tenant)s::uuid
          AND case_id=%(ticket)s::uuid AND evidence->>'case_chat_id'=%(chat)s
      )
      SELECT d.provider_message_id FROM session_consultations c
      JOIN saas_consultation_group_deliveries d ON d.tenant_id=%(tenant)s::uuid AND d.consultation_id=c.id
        AND d.channel_id=%(channel)s::uuid AND d.conversation_id=%(conversation)s
        AND d.request_id=%(quote)s::uuid AND d.state='sent'
      UNION ALL
      SELECT m.raw->>'externalMessageId' FROM session_consultations c
      JOIN saas_dialog_consultation_replies r ON r.tenant_id=%(tenant)s::uuid AND r.consultation_id=c.id
        AND r.channel_id=%(channel)s::uuid AND r.conversation_id=%(conversation)s
        AND r.id=%(quote)s::uuid AND r.source_kind='provider'
      JOIN saas_crm_messages m ON m.tenant_id=r.tenant_id AND m.external_id=r.source_external_id
        AND m.channel='connect:'||r.channel_id::text AND m.direction='incoming' ''',
      {'tenant':tenant,'ticket':ticket,'chat':chat_id,'channel':channel,'conversation':conversation,'quote':quote_id})
    rows=cur.fetchall()
    provider_id=rows[0]['provider_message_id'] if len(rows)==1 else None
    if not isinstance(provider_id,str) or re.fullmatch(r'[A-Za-z0-9_-]{5,200}',provider_id) is None:
        raise TenantLinearError('support_developer_quote_unavailable',409)
    return provider_id


def send(profile, ticket, payload):
    required={'request_id','channel_id','conversation_id','text'}
    if set(payload) not in (required,required|{'chat_id'},required|{'chat_id','quote_id'}):
        raise TenantLinearError('Некорректное сообщение.', 400)
    ticket, request, destination=map(identifier,(ticket,payload['request_id'],payload['channel_id']))
    initial='chat_id' not in payload
    chat_id=request if initial else identifier(payload['chat_id'])
    quote_id=identifier(payload['quote_id']) if 'quote_id' in payload else None
    receiver, text = payload['conversation_id'],payload['text']
    if not isinstance(text,str) or not text.strip() or len(text)>4000:
        raise TenantLinearError('Введите сообщение до 4000 символов.', 400)
    if not isinstance(receiver,str) or not receiver or len(receiver)>200:
        raise TenantLinearError('Выберите разработчика.', 400)
    body = text.strip()
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        from tenant_consultation_chat_lock import lock_route
        lock_route(cur,profile['tenant_id'],ticket,destination,receiver)
        tenant, actor, policy, scope = _chat_scope(cur,profile,ticket)
        _lock_ticket(cur,tenant,ticket)
        require(cur,profile,ticket,'update',lock=True)
        _target(cur,tenant,policy,scope,destination,receiver)
        require_whatsapp(cur,tenant,destination)
        from tenant_dialog_access import require_source
        from tenant_operator_access import access
        _,_,send_policy=access(cur,profile,'dialogs','update')
        require_source(cur,tenant,send_policy,'connect',scope['channel_id'],'update')
        require_source(cur,tenant,send_policy,'connect',destination,'update')
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('dialog-consultation:'+tenant+':'+request,))
        cur.execute('''SELECT d.*,c.evidence FROM saas_consultation_group_deliveries d
          JOIN saas_internal_consultations c ON c.tenant_id=d.tenant_id AND c.id=d.consultation_id
          WHERE d.tenant_id=%s::uuid AND d.request_id=%s::uuid FOR UPDATE OF d''',(tenant,request))
        previous = cur.fetchone()
        if previous:
            if ((previous.get('evidence') or {}).get('case_manual_v1') is not True
                    or previous['evidence'].get('case_chat_id')!=chat_id
                    or previous['evidence'].get('case_quote_id')!=quote_id
                    or (previous['evidence'].get('case_chat_initial_v2') is True)!=initial
                    or str(previous['case_id'])!=ticket or previous['created_by']!=actor
                    or str(previous['channel_id'])!=destination or previous['conversation_id']!=receiver
                    or previous['body']!=body):
                raise TenantLinearError('Код запроса уже использован.', 409)
            if previous['state']!='ready':
                return {'state':previous['state'],'request_id':request}
            key = str(previous['consultation_id'])
        else:
            key = None
        assert_chat_send(cur,tenant,ticket,chat_id,destination,receiver,initial=initial)
        if key is None:
            evidence={'case_manual_v1':True,'case_chat_id':chat_id}
            if initial:
                evidence['case_chat_initial_v2']=True
            if quote_id:
                evidence['case_quote_id']=quote_id
                evidence['case_quote_provider_id']=_quote_provider_id(cur,tenant,ticket,chat_id,destination,receiver,quote_id)
            cur.execute('''SELECT 1 FROM saas_consultation_group_deliveries
              WHERE tenant_id=%s::uuid AND case_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s
                AND state IN ('ready','sending','pending','unknown') LIMIT 1''',(tenant,ticket,destination,receiver))
            if cur.fetchone():
                raise TenantLinearError('Дождитесь проверки предыдущей отправки.',409)
            cur.execute('''SELECT 1 FROM saas_ai_agent_runs WHERE tenant_id=%s::uuid AND id=%s::uuid
              UNION ALL SELECT 1 FROM saas_ai_agent_drafts WHERE tenant_id=%s::uuid AND id=%s::uuid LIMIT 1''',
              (tenant,request,tenant,request))
            if cur.fetchone():
                raise TenantLinearError('Код запроса уже использован.',409)
            cur.execute("SELECT to_regclass('saas_chat_send_receipts') AS ready")
            if (cur.fetchone() or {}).get('ready'):
                cur.execute('SELECT 1 FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND request_id=%s::uuid LIMIT 1',(tenant,request))
                if cur.fetchone():
                    raise TenantLinearError('Код запроса уже использован.',409)
            key = str(uuid.uuid4())
            cur.execute('''INSERT INTO saas_internal_consultations(tenant_id,id,case_id,channel_id,conversation_id,request_key,reason,evidence,status,created_by)
              VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s::jsonb,'waiting_specialist',%s)''',
              (tenant,key,ticket,scope['channel_id'],scope['conversation_id'],'support-card:'+request,body,
               json.dumps(evidence),actor))
            cur.execute('''INSERT INTO saas_consultation_group_deliveries
              (tenant_id,consultation_id,request_id,case_id,channel_id,conversation_id,body,body_hash,state,created_by,is_chat_followup)
              VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,'ready',%s,TRUE)''',
              (tenant,key,request,ticket,destination,receiver,body,hashlib.sha256(body.encode()).hexdigest(),actor))
        conn.commit()
    return {**flow.dispatch(profile,key,request),'request_id':request}


def assert_chat_send(cur, tenant, ticket, chat_id, destination, receiver, *, initial=False):
    row=_lock_ticket(cur,tenant,ticket)
    current=active_chat(cur,tenant,ticket)
    if initial and row['status']!='resolved':
        if current:raise TenantLinearError('support_developer_chat_open',409)
        if _starting_chat(cur,tenant,ticket,exclude=chat_id):
            raise TenantLinearError('Дождитесь проверки предыдущей отправки.',409)
        return
    if row['status']=='resolved' or not current or (
            current['id'],current['channel_id'],current['conversation_id'])!=(chat_id,destination,receiver):
        raise TenantLinearError('support_developer_chat_closed',409)


def open_on_receipt(cur, tenant, ticket, request, channel, receiver, actor):
    cur.execute("""INSERT INTO saas_support_developer_chats
      (tenant_id,ticket_id,id,channel_id,conversation_id,opened_by,opened_at)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,clock_timestamp())
      ON CONFLICT(tenant_id,ticket_id,id) DO NOTHING""",(tenant,ticket,request,channel,receiver,actor))


def _token(tenant, share):
    _fernet()  # Validate the deployment encryption key before deriving a bearer token.
    secret=os.environ['TENANT_ENCRYPTION_KEY'].strip().encode()
    digest=hmac.digest(secret,f'support-card-share:v1:{tenant}:{share}'.encode(),'sha256')
    return base64.urlsafe_b64encode(digest).decode().rstrip('=')


def _active_link(cur, tenant, ticket):
    cur.execute("""SELECT id::text,token_hash,expires_at FROM saas_public_case_shares
      WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND revoked_at IS NULL AND expires_at>now()
        AND revision_key LIKE 'support-card:v2:%%'
      ORDER BY created_at DESC,id DESC LIMIT 10""", (tenant,ticket))
    for row in cur.fetchall():
        token = _token(tenant,row['id'])
        if hmac.compare_digest(row['token_hash'],hashlib.sha256(token.encode()).hexdigest()):
            return {'path':'/public/case/'+token,'expires_at':row['expires_at']}
    return None


def _case_share_identity(cur, tenant, ticket, scope):
    from tenant_public_case import _public_text
    cur.execute('''SELECT t.created_by,t.status,t.priority,t.description,t.original_description,t.next_steps,
        c.conversation_id,c.conversation_kind,c.contact_name,c.display_name,c.manual_display_name,
        ch.name AS source_name,m.display_name AS assignee_name
      FROM saas_support_tickets t JOIN saas_connect_conversations c
        ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
      JOIN saas_connect_channels ch ON ch.tenant_id=t.tenant_id AND ch.connect_channel_id=t.channel_id
      LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.assigned_to
      WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid''', (tenant,ticket))
    source = cur.fetchone()
    identity, _ = flow._public_header(cur,tenant,source['created_by'],scope['channel_id'],source)
    identity['customer_name'] = _public_text(identity['customer_name'] or flow._human_preview_name(
        source['manual_display_name'] or source['contact_name'] or source['display_name'],source['conversation_id']))
    context = scope['history_context']
    identity.update(dialog_version=1,case={
        'number': ticket[:8].upper(),
        'source_name': _public_text(source['source_name']),
        'assignee_name': _public_text(flow._human_preview_name(source['assignee_name'])),
        'created_at': context['created_at'],
        'accepted_at': context['accepted_at'],
        'status': source['status'],
        'priority': source['priority'],
        'description': _public_text(source['description']),
        'original_description': _public_text(source['original_description']),
        'next_steps': _public_text(source['next_steps']),
    })
    return identity


def link(profile, ticket, payload=None):
    ticket=identifier(ticket)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant, actor, policy, scope=_scope(cur,profile,ticket)
        if policy.profile.get('role')!='owner':
            raise TenantLinearError('Только владелец может управлять ссылками.',403)
        if payload is None:
            return {'link':_active_link(cur,tenant,ticket)}
        if payload:
            # Accept the previous card's explicit destination while deployed clients refresh.
            if (set(payload)!={'channel_id','conversation_id'} or not isinstance(payload['conversation_id'],str)
                    or not payload['conversation_id'] or len(payload['conversation_id'])>200):
                raise TenantLinearError('Некорректный запрос.',400)
            _target(cur,tenant,policy,scope,identifier(payload['channel_id']),payload['conversation_id'])
        cur.execute('SELECT id FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid AND deleted_at IS NULL FOR UPDATE',
                    (tenant,ticket))
        if not cur.fetchone():raise TenantLinearError('Обращение недоступно.',404)
        existing=_active_link(cur,tenant,ticket)
        if existing:return {'link':existing}
        display_scope=card_history_projection(cur,scope)
        rows=all_messages(cur,display_scope)
        identity=_case_share_identity(cur,tenant,ticket,display_scope)
        # The public media reader verifies the exact route and frozen source version.
        media=[row['id'] for row in rows if row['kommo_lead_id']==scope['lead_id']
               and flow.public_preview_fields(row)['media_shareable']]
        allowed=set(media)
        public=[flow.public_dialog_message(row,scope,identity,allowed) for row in rows]
        share=str(uuid.uuid4())
        token=_token(tenant,share)
        cur.execute('''INSERT INTO saas_public_case_shares(id,tenant_id,ticket_id,channel_id,conversation_id,
          token_hash,selected_message_ids,selected_media_ids,public_messages,created_by,expires_at,revision_key,
          source_versions,is_partial,public_identity)
          VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,now()+interval '7 days',%s,
            %s::jsonb,%s,%s::jsonb)
          RETURNING expires_at''',(share,tenant,ticket,scope['channel_id'],scope['conversation_id'],
          hashlib.sha256(token.encode()).hexdigest(),json.dumps([row['id'] for row in rows]),json.dumps(media),json.dumps(public),
          actor,'support-card:v2:'+share,json.dumps({row['id']:flow.version(row) for row in rows if row['id'] in allowed}),
          any(row['message_type'] in flow._MEDIA_TYPES and row['id'] not in allowed for row in rows),json.dumps(identity)))
        expires=cur.fetchone()['expires_at']
        from tenant_ai_agents_store import _audit
        _audit(cur,tenant,actor,'public_case_share_create','support_ticket',ticket,{'share_id':share,'expires_in_days':7})
        return {'link':{'path':'/public/case/'+token,'expires_at':expires}}
