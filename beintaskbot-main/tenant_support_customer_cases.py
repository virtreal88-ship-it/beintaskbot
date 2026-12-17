"""Create and read source-free support cases for an exact CRM customer."""
import hashlib
import json
from uuid import uuid4

from tenant_crm_native_access import scoped_sql
from tenant_linear_policy import TenantLinearError, identifier
from tenant_support_access import policy_access, predicate, require, require_create


def _contact(cur, tenant, policy, contact, *, lock=False):
    scope, args = scoped_sql(policy.profile, 'customers', 'view', 'c')
    cur.execute(f"""SELECT c.display_name,c.company_id::text
      FROM saas_crm_native_contacts c
      WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL AND ({scope})"""
      + (' FOR SHARE OF c' if lock else ''), [tenant, contact, *args])
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('Клиент недоступен.', 404)
    return row


def _company(cur, tenant, policy, company, *, lock=False):
    scope, args = scoped_sql(policy.profile, 'companies', 'view', 'co')
    cur.execute(f"""SELECT co.name FROM saas_crm_native_companies co
      WHERE co.tenant_id=%s::uuid AND co.id=%s::uuid AND co.archived_at IS NULL AND ({scope})"""
      + (' FOR SHARE OF co' if lock else ''), [tenant, company, *args])
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('Компания недоступна.', 404)
    return row


def _linked(cur, tenant, contact, company, primary):
    # Contact membership writers serialize on the same contact row. Test the
    # secondary edge after locking the parent, not in its pre-lock snapshot.
    if company == primary:
        return True
    cur.execute("""SELECT 1 FROM saas_crm_native_contact_company_links
      WHERE tenant_id=%s::uuid AND contact_id=%s::uuid AND company_id=%s::uuid FOR SHARE""",
                (tenant, contact, company))
    return bool(cur.fetchone())


def _required(value, maximum, message):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= maximum:
        raise TenantLinearError(message, 400)
    return value.strip()


def create(profile, data):
    from tenant_support_inbox_store import _audit, _connect, ensure_schema
    allowed = {'request_id', 'from_customer', 'title', 'description', 'employee_request', 'priority'}
    if set(data) - allowed:
        raise TenantLinearError('Некорректные поля обращения.', 400)
    ref = data.get('from_customer')
    if not isinstance(ref, dict) or set(ref) != {'id', 'company_id'}:
        raise TenantLinearError('Сначала выберите компанию клиента.', 400)
    contact = identifier(ref['id'])
    if not ref['company_id']:
        raise TenantLinearError('Сначала выберите компанию клиента.', 400)
    company, request = identifier(ref['company_id']), identifier(data.get('request_id'))
    title = _required(data.get('title'), 160, 'Укажите заголовок обращения (до 160 символов).')
    description = _required(data.get('description'), 1000, 'Укажите описание обращения (до 1000 символов).')
    employee = _required(data.get('employee_request'), 1000, 'Укажите, что требуется сотруднику.')
    priority = data.get('priority', 'normal')
    if priority not in ('normal', 'high', 'urgent'):
        raise TenantLinearError('Некорректный приоритет.', 400)
    key = 'customer-manual:' + request
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, policy = require_create(cur, profile)
            row = _contact(cur, tenant, policy, contact, lock=True)
            _company(cur, tenant, policy, company, lock=True)
            digest = hashlib.sha256(json.dumps([str(actor), contact, company, title, description, employee, priority],
                                               ensure_ascii=False).encode()).hexdigest()
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (str(tenant)+':'+key,))
            cur.execute("""SELECT t.id::text,t.manual_input_hash,t.deleted_at
              FROM saas_support_events e JOIN saas_support_tickets t ON (t.tenant_id,t.id)=(e.tenant_id,e.ticket_id)
              WHERE e.tenant_id=%s::uuid AND e.event_key=%s""", (tenant, key))
            previous = cur.fetchone()
            if previous:
                if previous['manual_input_hash'] != digest or previous['deleted_at']:
                    raise TenantLinearError('Запрос не соответствует сохранённому обращению.', 409)
                ident = previous['id']
            else:
                if not _linked(cur, tenant, contact, company, row['company_id']):
                    raise TenantLinearError('Выбранная компания больше не связана с клиентом.', 422)
                ident = str(uuid4())
                cur.execute("""INSERT INTO saas_support_tickets
                  (tenant_id,id,customer_contact_id,customer_company_id,source,title,description,original_description,
                   employee_request,priority,created_by,access_responsible_id,history_scope,summary_state,
                   manual_input_hash,customer_display_name)
                  VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,'manual',%s,%s,%s,%s,%s,%s,%s,
                         'customer','unavailable',%s,%s)""",
                  (tenant, ident, contact, company, title, description, description, employee, priority,
                   actor, actor, digest, row['display_name']))
                cur.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',
                            (tenant, key, ident))
                _audit(cur, tenant, actor, 'support_create', 'support_ticket', ident,
                       {'source':'customer','request_id':request})
            receipt = {'request_id':request,'tenant_id':str(tenant),'actor_id':str(actor),
                       'customer_contact_id':contact,'customer_company_id':company}
            try:
                require(cur, profile, ident)
            except TenantLinearError as error:
                if error.status not in (403,404):
                    raise
                return {'readable':False, 'create_receipt':receipt}
            return {'readable':True, 'create_receipt':receipt,
                    'ticket':{'id':ident,'tenant_id':str(tenant),'create_request_id':request,
                              'customer_contact_id':contact,'customer_company_id':company}}


def listing(profile, contact):
    from tenant_support_inbox_store import _connect, ensure_schema, public
    contact = identifier(contact)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, policy = policy_access(cur, profile)
            _contact(cur, tenant, policy, contact)
            scope, args = predicate(policy)
            cur.execute(f"""SELECT t.id::text,t.title,t.status,t.created_at,t.customer_contact_id::text
              FROM saas_support_tickets t WHERE t.tenant_id=%s::uuid AND t.customer_contact_id=%s::uuid
                AND ({scope}) ORDER BY t.created_at DESC,t.id DESC LIMIT 50""", [tenant, contact, *args])
            return {'customer_scope':{'tenant_id':str(tenant),'actor_id':str(actor),'customer_contact_id':contact},
                    'tickets':[{**public(row),'customer_contact_id':contact} for row in cur.fetchall()]}


def detail(cur, profile, tenant, ticket_id, policy):
    from tenant_support_inbox_store import _SELECT, _ticket_public, eligible_members
    cur.execute(_SELECT+' WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL', (tenant,ticket_id))
    row = cur.fetchone()
    if not row or not row.get('customer_contact_id'):
        raise TenantLinearError('Обращение не найдено.', 404)
    try:
        require(cur, profile, ticket_id, 'update')
        can_update = True
    except TenantLinearError as error:
        if error.status not in (403,404):
            raise
        can_update = False
    ticket = _ticket_public(row, policy)
    ticket.update(support_update_allowed=can_update, controls_allowed=False, resume_allowed=False,
                  dialog_unavailable=True, channel_name='CRM')
    contact, company = str(row['customer_contact_id']), str(row['customer_company_id'])
    try:
        _contact(cur, tenant, policy, contact)
    except TenantLinearError as error:
        if error.status not in (403,404):
            raise
    else:
        ticket.update(customer_contact_id=contact, related_customer={'id':contact})
    try:
        organization = _company(cur, tenant, policy, company)
    except TenantLinearError as error:
        if error.status not in (403,404):
            raise
    else:
        ticket.update(customer_company_id=company, dialog_company_name=organization['name'])
    return {'ticket':ticket,'messages':[],'next_before':None,
            'members':eligible_members(cur, tenant) if can_update else []}
