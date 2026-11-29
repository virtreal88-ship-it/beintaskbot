"""Explicit developer messages and seven-day public links for the support card."""
import base64
from datetime import datetime
import hashlib
import hmac
import json
import os
import uuid

from tenant_linear_policy import TenantLinearError, identifier
from tenant_support_access import require
from tenant_support_case_context import all_messages, card_history_projection, load_scope
from tenant_platform_core import _fernet
import tenant_dialog_consultations as flow


def _scope(cur, profile, ticket):
    from tenant_operator_access import access, assert_route
    tenant, actor, _ = require(cur, profile, ticket)
    scope = load_scope(cur, tenant, ticket)
    _, _, policy = access(cur, profile, 'dialogs', 'view')
    assert_route(cur,tenant,policy,'connect',scope['conversation_id'],scope['channel_id'],scope['lead_id'],
                 allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
    return tenant, actor, policy, scope


def _target(cur, tenant, policy, scope, channel, conversation):
    target = flow.developer_target(cur, tenant, policy, channel, conversation)
    if (channel, conversation) == (scope['channel_id'], scope['conversation_id']):
        raise TenantLinearError('Выберите отдельный чат разработчика.', 400)
    return target


def _eligible_targets(cur, tenant, policy, scope):
    from tenant_operator_dialogs import projection
    from tenant_ai_agent_runtime_flags import enabled
    sql, params = projection(cur, policy)
    cur.execute(sql + '''
      SELECT v.channel_id,v.conversation_id,v.customer_name,v.channel_name
      FROM visible v JOIN saas_dialog_developer_markers m ON m.tenant_id=%s::uuid
        AND m.channel_id::text=v.channel_id AND m.conversation_id=v.conversation_id AND m.enabled
      WHERE v.provider='connect' AND v.channel_active AND (v.channel_id,v.conversation_id)<>(%s,%s)
      ORDER BY v.customer_name,v.channel_id,v.conversation_id LIMIT 200''',
      (tenant,tenant,*params,enabled('AI_AGENTS_ENABLED'),tenant,scope['channel_id'],scope['conversation_id']))
    return [dict(row) for row in cur.fetchall()]


def active_chat(cur, tenant, ticket):
    cur.execute("""SELECT id::text,channel_id::text,conversation_id,opened_at FROM saas_support_developer_chats
      WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND closed_at IS NULL""",(tenant,ticket))
    return cur.fetchone()


def may_resolve(cur, tenant, ticket):
    cur.execute("""SELECT 1 FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid
      AND deleted_at IS NULL FOR UPDATE""",(tenant,ticket))
    return bool(cur.fetchone()) and not active_chat(cur,tenant,ticket)


def ensure_no_open_chat(cur, tenant, ticket):
    # Callers hold the support ticket row for update, also used by start/end.
    if active_chat(cur,tenant,ticket):
        raise TenantLinearError('support_developer_chat_open',409)


def _chat_scope(cur, profile, ticket):
    tenant,actor,policy,scope=_scope(cur,profile,ticket)
    require(cur,profile,ticket,'update')
    return tenant,actor,policy,scope


def _lock_ticket(cur, tenant, ticket):
    cur.execute("""SELECT status FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid
      AND deleted_at IS NULL FOR UPDATE""",(tenant,ticket))
    row=cur.fetchone()
    if not row:raise TenantLinearError('Обращение недоступно.',404)
    return row


def chat_action(profile, ticket, payload):
    ticket=identifier(ticket)
    action=payload.get('action')
    if (action=='start' and set(payload)!={'action','channel_id','conversation_id'}
            or action=='end' and set(payload)!={'action','chat_id'} or action not in ('start','end')):
        raise TenantLinearError('Некорректный запрос.',400)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant,actor,policy,scope=_chat_scope(cur,profile,ticket)
        row=_lock_ticket(cur,tenant,ticket)
        require(cur,profile,ticket,'update',lock=True)
        current=active_chat(cur,tenant,ticket)
        if action=='end':
            chat_id=identifier(payload['chat_id'])
            cur.execute("""UPDATE saas_support_developer_chats SET closed_by=%s,closed_at=now()
              WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND id=%s::uuid AND closed_at IS NULL""",
              (actor,tenant,ticket,chat_id))
            return {'active_chat':active_chat(cur,tenant,ticket)}
        if row['status']=='resolved':raise TenantLinearError('Обращение уже закрыто.',409)
        channel=identifier(payload['channel_id'])
        destination=_target(cur,tenant,policy,scope,channel,payload['conversation_id'])
        conversation=destination['conversation_id']
        from tenant_operator_access import access
        from tenant_dialog_access import require_source
        _,_,send_policy=access(cur,profile,'dialogs','update')
        require_source(cur,tenant,send_policy,'connect',scope['channel_id'],'update')
        require_source(cur,tenant,send_policy,'connect',channel,'update')
        if current:
            if (current['channel_id'],current['conversation_id'])!=(channel,conversation):
                raise TenantLinearError('support_developer_chat_open',409)
            return {'active_chat':current}
        cur.execute("""INSERT INTO saas_support_developer_chats(tenant_id,ticket_id,id,channel_id,conversation_id,opened_by)
          VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s)
          RETURNING id::text,channel_id::text,conversation_id,opened_at""",
          (tenant,ticket,str(uuid.uuid4()),channel,conversation,actor))
        return {'active_chat':cur.fetchone()}


def _public_chat(current, allowed):
    if not current:return None
    if allowed:return dict(current)
    return {'id':current['id'],'restricted':True}


def read(profile, ticket, before=None):
    ticket = identifier(ticket)
    boundary = (None, None)
    if before:
        try:
            stamp, message_id = before.split('|')
            stamp = datetime.fromisoformat(stamp)
            if stamp.tzinfo is None:raise ValueError()
            boundary = stamp,identifier(message_id)
        except (AttributeError,ValueError):
            raise TenantLinearError('Страница переписки недоступна.',400) from None
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant, actor, policy, scope = _scope(cur, profile, ticket)
        targets = _eligible_targets(cur, tenant, policy, scope)
        from tenant_dialog_access import require_source
        from tenant_dialog_lifecycle import require_access
        cur.execute('''WITH history AS (
          SELECT d.request_id::text AS message_id,d.body,d.state,d.created_at,d.channel_id::text,d.conversation_id,
                 m.display_name AS author_name,'outgoing' AS direction,h.id::text AS chat_id,h.opened_at AS chat_opened_at
          FROM saas_consultation_group_deliveries d
          JOIN saas_internal_consultations c ON c.tenant_id=d.tenant_id AND c.id=d.consultation_id AND c.case_id=d.case_id
          LEFT JOIN saas_support_developer_chats h ON h.tenant_id=d.tenant_id AND h.ticket_id=d.case_id
            AND h.id::text=c.evidence->>'case_chat_id' AND h.channel_id=d.channel_id AND h.conversation_id=d.conversation_id
          LEFT JOIN saas_tenant_members m ON m.tenant_id=d.tenant_id AND m.telegram_id=d.created_by
          WHERE d.tenant_id=%s::uuid AND d.case_id=%s::uuid AND c.evidence->>'case_manual_v1'='true'
            AND (h.id IS NOT NULL OR NOT (c.evidence ? 'case_chat_id'))
          UNION ALL
          SELECT r.id::text,r.body,'received',r.happened_at,r.channel_id::text,r.conversation_id,r.author,'incoming',
                 h.id::text,h.opened_at
          FROM saas_internal_consultations c
          JOIN saas_dialog_consultation_replies r ON r.tenant_id=c.tenant_id AND r.consultation_id=c.id
          JOIN saas_support_developer_chats h ON h.tenant_id=c.tenant_id AND h.ticket_id=c.case_id
            AND h.id::text=c.evidence->>'case_chat_id' AND h.channel_id=r.channel_id AND h.conversation_id=r.conversation_id
          WHERE c.tenant_id=%s::uuid AND c.case_id=%s::uuid AND r.source_kind='provider')
          SELECT * FROM history WHERE (%s::timestamptz IS NULL OR (created_at,message_id)<(%s::timestamptz,%s))
          ORDER BY created_at DESC,message_id DESC LIMIT 101''',(tenant,ticket,tenant,ticket,boundary[0],*boundary))
        deliveries=cur.fetchall()
        current=active_chat(cur,tenant,ticket)
        authorised = {}
        for row in deliveries:
            key = (row['channel_id'], row['conversation_id'])
            if key not in authorised:
                try:
                    require_source(cur,tenant,policy,'connect',key[0],'view')
                    require_access(cur,tenant,actor,'connect',*key,'view',allow_closed_archive=True,
                                   owner=policy.profile.get('role')=='owner')
                    authorised[key] = True
                except TenantLinearError:
                    authorised[key] = False
        current_visible=bool(current and any((target['channel_id'],target['conversation_id'])==
            (current['channel_id'],current['conversation_id']) for target in targets))
        visible=[row for row in reversed(deliveries[:100]) if authorised[(row['channel_id'],row['conversation_id'])]]
        # A cursor comes from visible data; it cannot disclose another target's timestamp.
        first=visible[0] if visible and len(deliveries)>100 else None
        before=f"{first['created_at'].isoformat()}|{first['message_id']}" if first else None
        return {'destinations':targets,'active_chat':_public_chat(current,current_visible),
                'deliveries':visible,'next_before':before}


def send(profile, ticket, payload):
    if set(payload) != {'request_id','channel_id','conversation_id','chat_id','text'}:
        raise TenantLinearError('Некорректное сообщение.', 400)
    ticket, request, destination, chat_id=map(identifier,(ticket,payload['request_id'],payload['channel_id'],payload['chat_id']))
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
                    or str(previous['case_id'])!=ticket or previous['created_by']!=actor
                    or str(previous['channel_id'])!=destination or previous['conversation_id']!=receiver
                    or previous['body']!=body):
                raise TenantLinearError('Код запроса уже использован.', 409)
            if previous['state']!='ready':
                return {'state':previous['state'],'request_id':request}
            key = str(previous['consultation_id'])
        else:
            key = None
        assert_chat_send(cur,tenant,ticket,chat_id,destination,receiver)
        if key is None:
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
               json.dumps({'case_manual_v1':True,'case_chat_id':chat_id}),actor))
            cur.execute('''INSERT INTO saas_consultation_group_deliveries
              (tenant_id,consultation_id,request_id,case_id,channel_id,conversation_id,body,body_hash,state,created_by,is_chat_followup)
              VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,'ready',%s,TRUE)''',
              (tenant,key,request,ticket,destination,receiver,body,hashlib.sha256(body.encode()).hexdigest(),actor))
        conn.commit()
    return {**flow.dispatch(profile,key,request),'request_id':request}


def assert_chat_send(cur, tenant, ticket, chat_id, destination, receiver):
    row=_lock_ticket(cur,tenant,ticket)
    current=active_chat(cur,tenant,ticket)
    if row['status']=='resolved' or not current or (
            current['id'],current['channel_id'],current['conversation_id'])!=(chat_id,destination,receiver):
        raise TenantLinearError('support_developer_chat_closed',409)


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
