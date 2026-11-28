"""Explicit developer messages and seven-day public links for the support card."""
import base64
import hashlib
import hmac
import json
import os
import re
import uuid

from tenant_linear_policy import TenantLinearError, identifier
from tenant_support_access import require
from tenant_support_case_context import card_history_projection, load_scope, messages
from tenant_platform_core import _fernet
import tenant_dialog_consultations as flow


def _scope(cur, profile, ticket, *, send=False):
    from tenant_operator_access import access, assert_route
    tenant, actor, _ = require(cur, profile, ticket)
    scope = load_scope(cur, tenant, ticket)
    _, _, policy = access(cur, profile, 'dialogs', 'update' if send else 'view')
    if send:
        flow._case_access(cur, profile, ticket, scope['channel_id'], scope['conversation_id'], sending=True)
        from tenant_dialog_access import require_source
        require_source(cur,tenant,policy,'connect',scope['channel_id'],'update')
    else:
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


def read(profile, ticket):
    ticket = identifier(ticket)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant, actor, policy, scope = _scope(cur, profile, ticket)
        targets = _eligible_targets(cur, tenant, policy, scope)
        from tenant_dialog_access import require_source
        from tenant_dialog_lifecycle import require_access
        cur.execute('''SELECT d.request_id::text,d.body,d.state,d.created_at,d.channel_id::text,d.conversation_id,
            m.display_name AS author_name
          FROM saas_consultation_group_deliveries d
          LEFT JOIN saas_tenant_members m ON m.tenant_id=d.tenant_id AND m.telegram_id=d.created_by
          WHERE d.tenant_id=%s::uuid AND d.case_id=%s::uuid
          ORDER BY d.created_at DESC,d.request_id DESC LIMIT 100''', (tenant,ticket))
        deliveries = cur.fetchall()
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
        return {'destinations':targets,'deliveries':[row for row in reversed(deliveries)
                 if authorised[(row['channel_id'],row['conversation_id'])]]}


def send(profile, ticket, payload):
    if set(payload) != {'request_id','channel_id','conversation_id','text'}:
        raise TenantLinearError('Некорректное сообщение.', 400)
    ticket, request, destination = map(identifier,(ticket,payload['request_id'],payload['channel_id']))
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
        tenant, actor, policy, scope = _scope(cur,profile,ticket,send=True)
        _target(cur,tenant,policy,scope,destination,receiver)
        from tenant_dialog_access import require_source
        require_source(cur,tenant,policy,'connect',destination,'update')
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('dialog-consultation:'+tenant+':'+request,))
        cur.execute('''SELECT d.*,c.evidence FROM saas_consultation_group_deliveries d
          JOIN saas_internal_consultations c ON c.tenant_id=d.tenant_id AND c.id=d.consultation_id
          WHERE d.tenant_id=%s::uuid AND d.request_id=%s::uuid FOR UPDATE OF d''',(tenant,request))
        previous = cur.fetchone()
        if previous:
            if ((previous.get('evidence') or {}).get('case_manual_v1') is not True
                    or str(previous['case_id'])!=ticket or previous['created_by']!=actor
                    or str(previous['channel_id'])!=destination or previous['conversation_id']!=receiver
                    or previous['body']!=body):
                raise TenantLinearError('Код запроса уже использован.', 409)
            if previous['state']!='ready':
                return {'state':previous['state'],'request_id':request}
            key = str(previous['consultation_id'])
        else:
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
               json.dumps({'case_manual_v1':True}),actor))
            cur.execute('''INSERT INTO saas_consultation_group_deliveries
              (tenant_id,consultation_id,request_id,case_id,channel_id,conversation_id,body,body_hash,state,created_by,is_chat_followup)
              VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,'ready',%s,TRUE)''',
              (tenant,key,request,ticket,destination,receiver,body,hashlib.sha256(body.encode()).hexdigest(),actor))
        conn.commit()
    return {**flow.dispatch(profile,key,request),'request_id':request}


def _token(tenant, share):
    _fernet()  # Validate the deployment encryption key before deriving a bearer token.
    secret=os.environ['TENANT_ENCRYPTION_KEY'].strip().encode()
    digest=hmac.digest(secret,f'support-card-share:v1:{tenant}:{share}'.encode(),'sha256')
    return base64.urlsafe_b64encode(digest).decode().rstrip('=')


def _active_link(cur, tenant, ticket):
    cur.execute("""SELECT s.id::text,s.token_hash,s.expires_at,s.revision_key,d.body
      FROM saas_public_case_shares s
      LEFT JOIN saas_internal_consultations c ON c.tenant_id=s.tenant_id AND c.id=s.consultation_id
      LEFT JOIN saas_consultation_group_deliveries d ON d.tenant_id=s.tenant_id AND d.consultation_id=c.id
        AND d.case_id=c.case_id AND d.channel_id=s.group_channel_id AND d.conversation_id=s.group_conversation_id
        AND NOT d.is_chat_followup
      WHERE s.tenant_id=%s::uuid AND s.revoked_at IS NULL AND s.expires_at>now()
        AND ((s.ticket_id=%s::uuid AND s.revision_key LIKE 'support-card:%%')
          OR (c.case_id=%s::uuid AND d.body IS NOT NULL))
      ORDER BY s.created_at DESC,s.id DESC LIMIT 10""", (tenant,ticket,ticket))
    for row in cur.fetchall():
        # Older seven-day links were generated once and retained only in their case delivery.
        if (row['revision_key'] or '').startswith('support-card:'):
            tokens = [_token(tenant,row['id'])]
        else:
            tokens = re.findall(r'/public/case/([A-Za-z0-9_-]{43})(?![A-Za-z0-9_-])',row['body'])
        for token in tokens:
            if hmac.compare_digest(row['token_hash'],hashlib.sha256(token.encode()).hexdigest()):
                return {'path':'/public/case/'+token,'expires_at':row['expires_at']}
    return None


def link(profile, ticket, payload=None):
    from tenant_public_case import _public_text
    ticket=identifier(ticket)
    with flow._connect() as conn, conn.cursor() as cur:
        flow.require_schema(conn)
        tenant, actor, policy, scope=_scope(cur,profile,ticket)
        if policy.profile.get('role')!='owner':
            raise TenantLinearError('Только владелец может управлять ссылками.',403)
        if payload is None:
            return {'link':_active_link(cur,tenant,ticket)}
        if (set(payload)!={'channel_id','conversation_id'} or not isinstance(payload['conversation_id'],str)
                or not payload['conversation_id'] or len(payload['conversation_id'])>200):
            raise TenantLinearError('Выберите разработчика.',400)
        channel=identifier(payload['channel_id'])
        conversation=payload['conversation_id']
        _target(cur,tenant,policy,scope,channel,conversation)
        cur.execute('SELECT id FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid AND deleted_at IS NULL FOR UPDATE',
                    (tenant,ticket))
        if not cur.fetchone():raise TenantLinearError('Обращение недоступно.',404)
        existing=_active_link(cur,tenant,ticket)
        if existing:return {'link':existing}
        rows=messages(cur,card_history_projection(cur,scope),limit=50)
        public=[{'id':row['id'],'speaker':'Müştəri' if row['direction']=='incoming' else 'Əməkdaş',
                 'text':_public_text(row['body']),'type':'text','at':row['happened_at'].isoformat()}
                for row in rows if row['message_type']=='text' and _public_text(row['body'])]
        if not public:raise TenantLinearError('В периоде обращения нет текста для ссылки.',409)
        share=str(uuid.uuid4())
        token=_token(tenant,share)
        cur.execute('''INSERT INTO saas_public_case_shares(id,tenant_id,ticket_id,channel_id,conversation_id,
          group_channel_id,group_conversation_id,token_hash,selected_message_ids,public_messages,created_by,expires_at,revision_key)
          VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s::jsonb,%s::jsonb,%s,now()+interval '7 days',%s)
          RETURNING expires_at''',(share,tenant,ticket,scope['channel_id'],scope['conversation_id'],channel,conversation,
          hashlib.sha256(token.encode()).hexdigest(),json.dumps([row['id'] for row in public]),json.dumps(public),
          actor,'support-card:'+share))
        expires=cur.fetchone()['expires_at']
        from tenant_ai_agents_store import _audit
        _audit(cur,tenant,actor,'public_case_share_create','support_ticket',ticket,{'share_id':share,'expires_in_days':7})
        return {'link':{'path':'/public/case/'+token,'expires_at':expires}}
