"""CRM deal-origin cases do not require a provider conversation or send messages."""
import hashlib
import json
import re
from datetime import datetime, timezone
from uuid import uuid4
from tenant_linear_policy import TenantLinearError, identifier
from tenant_support_access import require, require_create, policy_access, predicate
from tenant_crm_native_access import CRMAccessError, scoped_sql
from tenant_policy import TenantPolicy

BOUND_KEYS=('source','id','account_id','connection_generation')


def _origin(cur,profile,ref,*,offline=False):
    if not isinstance(ref,dict) or set(ref)!={'source','id'} or not isinstance(ref['id'],str):
        raise TenantLinearError('Некорректная сделка.',400)
    tenant=profile['tenant_id'];policy=TenantPolicy(profile)
    if not policy.allows_action('deals','view'):
        raise TenantLinearError('Сделка недоступна.',404)
    if ref['source']=='native' and not offline:
        ident=identifier(ref['id'])
        where,args=scoped_sql(profile,'deals','view','d')
        cur.execute(f'''SELECT d.contact_id::text,d.created_at,creator.display_name AS author_name
          FROM saas_crm_native_deals d LEFT JOIN LATERAL(
            SELECT m.display_name FROM saas_tenant_audit_events a JOIN saas_tenant_members m
              ON (m.tenant_id,m.telegram_id)=(a.tenant_id,a.actor_telegram_id)
            WHERE a.tenant_id=d.tenant_id AND a.entity_type='native_deal' AND a.entity_id=d.id::text AND a.action='deal_lifecycle_recorded' AND a.payload->>'kind'='created'
            ORDER BY a.created_at,a.id LIMIT 1) creator ON TRUE
          WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({where})''',[tenant,ident,*args])
        row=cur.fetchone()
        if not row:raise TenantLinearError('Сделка недоступна.',404)
        origin={'source':'native','id':ident,'created_at':row['created_at'].isoformat(),'author_name':row['author_name']}
        contact_id=row['contact_id']
    elif ref['source']=='kommo':
        from tenant_deal_feed_tasks import kommo_target
        try:
            if offline:
                from tenant_kommo_offline_deal_feed import offline_target
                binding,row,fields=offline_target(cur,profile,ref['id'])
            else:
                binding,row,fields=kommo_target(cur,profile,ref['id'])
        except (CRMAccessError,ValueError):
            raise TenantLinearError('Сделка недоступна.',404) from None
        raw=row.get('raw') or {};stamp=raw.get('created_at')
        origin={'source':'kommo','id':ref['id'],'account_id':binding.account_id,'connection_generation':binding.connection_generation,
                'created_at':datetime.fromtimestamp(stamp,timezone.utc).isoformat() if type(stamp) is int and 0<stamp<4102444800 else None}
        if offline:
            from tenant_kommo_offline_deal_feed import revision
            origin.update(offline=True,offline_revision=revision(binding,ref['id']))
        contact_id=fields.get('contact_id')
    else:raise TenantLinearError('Некорректная сделка.',400)
    contact={}
    if contact_id and policy.allows_action('customers','view'):
        where,args=scoped_sql(profile,'customers','view','c')
        cur.execute(f'''SELECT c.display_name,c.phone FROM saas_crm_native_contacts c
          WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL AND ({where})''',[tenant,contact_id,*args])
        contact=cur.fetchone() or {}
    return origin,contact


def create(profile,data):
    from tenant_support_inbox_store import _connect,ensure_schema,_audit
    offline='offline_revision' in data
    if set(data)!=({'request_id','from_deal','description'}|({'offline_revision'} if offline else set())) or (
            offline and (not isinstance(data['offline_revision'],str) or not re.fullmatch('[a-f0-9]{64}',data['offline_revision']))):
        raise TenantLinearError('Некорректные поля обращения.',400)
    request=identifier(data['request_id']);description=data['description']
    if not isinstance(description,str) or not description.strip() or len(description.strip())>1000:
        raise TenantLinearError('Укажите описание обращения (до 1000 символов).',400)
    description=description.strip();key='deal-manual:'+request
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            if offline:
                # Match the tenant-before-resource lock ordering of offline CRM writes.
                from tenant_crm_relation_identity import current_binding
                if current_binding(cur,identifier(profile.get('tenant_id'))):
                    raise TenantLinearError('Подключение Kommo изменилось. Откройте сделку заново.',409)
            tenant,actor,policy=require_create(cur,profile)
            origin,contact=_origin(cur,policy.profile,data['from_deal'],offline=offline)
            if offline and origin.pop('offline_revision')!=data['offline_revision']:
                raise TenantLinearError('Подключение Kommo изменилось. Откройте сделку заново.',409)
            bound=[origin.get(k) for k in BOUND_KEYS]
            digest=hashlib.sha256(json.dumps([str(actor),bound,description],ensure_ascii=False).encode()).hexdigest()
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(str(tenant)+':'+key,))
            cur.execute('''SELECT t.id::text,t.manual_input_hash,t.created_at,t.deleted_at,t.title
              FROM saas_support_events e JOIN saas_support_tickets t ON (t.tenant_id,t.id)=(e.tenant_id,e.ticket_id)
              WHERE e.tenant_id=%s::uuid AND e.event_key=%s''',(tenant,key))
            previous=cur.fetchone()
            if previous:
                if previous['manual_input_hash']!=digest or previous['deleted_at']:
                    raise TenantLinearError('Запрос не соответствует сохранённому обращению.',409)
                ident,stamp,title=previous['id'],previous['created_at'],previous['title']
            else:
                ident=str(uuid4())
                title='Сделка № '+(origin['id'] if origin['source']=='kommo' else origin['id'][:8].upper())
                cur.execute('''INSERT INTO saas_support_tickets
                 (tenant_id,id,deal_origin,source,title,description,original_description,
                  priority,created_by,access_responsible_id,history_scope,summary_state,manual_input_hash,
                  customer_display_name,customer_phone)
                 VALUES(%s::uuid,%s::uuid,%s::jsonb,'manual',%s,%s,%s,'normal',%s,%s,'deal','unavailable',%s,%s,%s)
                 RETURNING created_at''',(tenant,ident,json.dumps(origin),title,description,description,actor,actor,digest,
                      contact.get('display_name') or '',contact.get('phone') or ''))
                stamp=cur.fetchone()['created_at']
                cur.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',(tenant,key,ident))
                _audit(cur,tenant,actor,'support_create','support_ticket',ident,{'source':'deal','request_id':request})
            receipt=dict(request_id=request,tenant_id=str(tenant),actor_id=str(actor),
                         deal_source=origin['source'],deal_id=origin['id'])
            try:require(cur,profile,ident)
            except TenantLinearError as error:
                if error.status not in (403,404):raise
                return {'readable':False,'create_receipt':receipt}
            return {'readable':True,'create_receipt':receipt,'ticket':_feed_ticket(cur,tenant,ident,policy)}


def _feed_ticket(cur,tenant,ticket_id,policy):
    from tenant_support_inbox_store import public
    cur.execute('''SELECT t.id::text,t.title,t.description,t.created_at,t.status,m.display_name AS creator_name
        FROM saas_support_tickets t LEFT JOIN saas_tenant_members m
          ON (m.tenant_id,m.telegram_id)=(t.tenant_id,t.created_by)
        WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL''',(tenant,ticket_id))
    row=cur.fetchone()
    if not row:
        raise TenantLinearError('Обращение недоступно.',404)
    return {**public(row),'can_delete':policy.profile.get('role')=='owner'}


def creation_scope(profile,ref):
    """No data beyond permission to create a case for this exact offline deal."""
    from tenant_support_inbox_store import _connect,ensure_schema
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor,policy=require_create(cur,profile)
            origin,_=_origin(cur,policy.profile,ref,offline=True)
            return {'deal_scope':{'deal_source':origin['source'],'deal_id':origin['id'],
                                  'tenant_id':str(tenant),'actor_id':str(actor)},
                    'offline_revision':origin['offline_revision']}


def listing(profile,ref,*,offline=False):
    from tenant_support_inbox_store import _connect,ensure_schema,public
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor,policy=policy_access(cur,profile)
            origin,_=_origin(cur,policy.profile,ref,offline=offline)
            bound={key:origin[key] for key in BOUND_KEYS if key in origin}
            where,args=predicate(policy)
            cur.execute(f'''SELECT t.id::text,t.title,t.description,t.created_at,t.status,m.display_name AS creator_name
              FROM saas_support_tickets t LEFT JOIN saas_tenant_members m
                ON (m.tenant_id,m.telegram_id)=(t.tenant_id,t.created_by)
              WHERE t.tenant_id=%s::uuid AND ({where}) AND t.deal_origin @> %s::jsonb
              ORDER BY t.created_at DESC,t.id DESC LIMIT 50''',[tenant,*args,json.dumps(bound)])
            return {'deal_scope':{'deal_source':origin['source'],'deal_id':origin['id'],
                    'tenant_id':str(tenant),'actor_id':str(actor)},
                    'tickets':[{**public(row),'can_delete':policy.profile.get('role')=='owner'} for row in cur.fetchall()]}


def detail(cur,profile,tenant,ticket_id,policy):
    from tenant_support_inbox_store import _SELECT,_ticket_public,eligible_members
    cur.execute(_SELECT+' WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL',(tenant,ticket_id))
    row=cur.fetchone()
    if not row:raise TenantLinearError('Обращение не найдено.',404)
    try:
        require(cur,profile,ticket_id,'update')
        can_update=True
    except TenantLinearError as error:
        if error.status not in (403,404):raise
        can_update=False
    ticket=_ticket_public(row,policy);origin=row['deal_origin']
    ticket.update(support_update_allowed=can_update,controls_allowed=False,resume_allowed=False,dialog_unavailable=True,
                  deal_created_at=origin.get('created_at'),deal_author_name=origin.get('author_name'),channel_name='CRM')
    try:
        current,_=_origin(cur,policy.profile,{key:origin[key] for key in ('source','id')},offline=origin.get('offline') is True)
    except TenantLinearError as error:
        if error.status not in (403,404,409):raise
    else:
        if all(origin.get(key)==current.get(key) for key in BOUND_KEYS):
            ticket['related_deal']={key:current[key] for key in ('source','id')}
            if current['source'] == 'native':
                from tenant_crm_native_deals import new_company_badges_for_deals
                badges = new_company_badges_for_deals(cur, policy.profile, [current['id']])
                if current['id'] in badges:
                    ticket['new_companies'] = badges[current['id']]
    return {'ticket':ticket,'messages':[],'next_before':None,'members':eligible_members(cur,tenant) if can_update else []}
