"""Order detail, editable sale price and independently authorized CRM references."""
import hashlib
import json
import re
from decimal import Decimal
from uuid import uuid4

from tenant_crm_native_access import scoped_sql
from tenant_hot_order_schema import ensure_hot_order_schema
from tenant_hot_orders import TenantHotOrderError, identity, public_row
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import assert_route
from tenant_order_deal_links import _linked, _order, current, insert_link, reference, require_deal
from tenant_platform import _connect
from tenant_policy import TenantPolicy


def price_minor(value):
    if value is None or value == '':
        return None
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?',value):
        raise TenantHotOrderError('Sifariş qiymətini AZN ilə yazın, məsələn 25.00.')
    return int(Decimal(value)*100)


def deal_budget(deal_row):
    raw=deal_row.get('raw') or {}
    value=deal_row.get('budget')
    if value in ('',None):
        value=raw.get('price') if isinstance(raw,dict) else None
    if value is None or isinstance(value,bool):
        return None
    try:
        price=price_minor(str(value))
    except TenantHotOrderError:
        return None
    return format(Decimal(price)/100,'.2f') if price is not None else None


def customer_ref(value):
    if not isinstance(value, dict) or set(value)-{'contact_id','company_id'}:
        raise TenantHotOrderError('Müştəri və ya şirkət seçin.')
    return {key:identity(value[key]) for key in ('contact_id','company_id') if value.get(key)}


def resolve_customer(cur, profile, refs, *, required=False, company_from_contact=True):
    """Resolve CRM cards by primary key and apply their own ACL, never match by name."""
    spec = (
        ('contact_id','contact','customers','saas_crm_native_contacts','display_name'),
        ('company_id','company','companies','saas_crm_native_companies','name'),
    )
    result = {}
    refs = dict(refs)
    inferred_company = False
    for key, kind, module, table, label in spec:
        if not refs.get(key):
            continue
        predicate, params = scoped_sql(profile,module,'view','r')
        company_column = ', r.company_id' if kind == 'contact' else ''
        cur.execute(f"""SELECT r.id::text AS id, r.{label} AS label{company_column} FROM {table} r
            WHERE r.tenant_id=%s AND r.id=%s AND r.archived_at IS NULL AND ({predicate})
            FOR SHARE OF r""", (profile['tenant_id'],refs[key],*params))
        row = cur.fetchone()
        if not row:
            if required and (kind != 'company' or not inferred_company):
                raise TenantHotOrderError('Müştəri və ya şirkət əlçatan deyil.',404)
            continue
        contact_company = row.pop('company_id', None)
        if company_from_contact and contact_company and not refs.get('company_id'):
            refs['company_id'] = contact_company
            inferred_company = True
        result.update({key:row['id'],kind:row})
        result.setdefault('label',row['label'][:120])
    if required and 'label' not in result:
        raise TenantHotOrderError('Müştəri və ya şirkət seçin.')
    return result


def _editable(policy, row):
    return row['status'] in ('open','claimed') and (policy.policy.privileged or
        str(row['created_by'])==str(policy.policy.profile['telegram_id']))


def _visible(cur, policy, ident, *, lock=False):
    row = _order(cur, policy.policy.profile['tenant_id'], ident, lock=lock)
    if not row or not policy.can_view(row):
        raise TenantHotOrderError('Sifariş tapılmadı.',404)
    return row


def deal_customer(cur, profile, deal_row):
    refs = {key:deal_row.get(key) for key in ('contact_id','company_id')}
    raw = deal_row.get('raw')
    embedded = raw.get('_embedded') if isinstance(raw, dict) else None
    if not any(refs.values()) and deal_row.get('kommo_lead_id') and isinstance(embedded, dict):
        refs = _kommo_customer_refs(cur, profile['tenant_id'], deal_row, embedded)
    return resolve_customer(cur,profile,refs)


def _kommo_customer_refs(cur, tenant, deal, embedded):
    from tenant_crm_relation_identity import current_binding, lock_read_binding
    from tenant_kommo_board_provenance import revisions

    refs = {}
    external = {}
    for kind, key in (('contact','contacts'), ('company','companies')):
        rows = embedded.get(key)
        if not isinstance(rows, list):
            continue
        valid = [row for row in rows if isinstance(row, dict) and
                 re.fullmatch(r'[0-9]{1,19}', str(row.get('id')))]
        primary = [row for row in valid if row.get('is_main') is True]
        choices = primary or valid
        ids = {str(row['id']) for row in choices}
        if len(ids) == 1:
            external[kind] = ids.pop()
    if not external:
        return refs
    binding = lock_read_binding(cur, tenant)
    lead = str(deal['kommo_lead_id'])
    if not binding or lead not in revisions(cur,tenant,'leads',[lead],binding=binding,expected_raw={lead:deal['raw']}):
        return refs
    for kind, external_id in external.items():
        cur.execute("""SELECT internal_id FROM saas_crm_relation_identities
            WHERE tenant_id=%s AND provider='kommo' AND account_id=%s AND connection_generation=%s
              AND entity_type=%s AND external_id=%s""",
            (tenant,binding.account_id,binding.connection_generation,kind,external_id))
        row = cur.fetchone()
        if row:
            refs[kind+'_id'] = row['internal_id']
    return refs if current_binding(cur,tenant,lock=False)==binding else {}


def add_missing_customer(customer, inherited):
    for kind in ('contact','company'):
        if kind not in customer and kind in inherited:
            customer[kind] = inherited[kind]
            customer[kind+'_id'] = inherited[kind+'_id']
    if 'label' not in customer and inherited:
        customer['label'] = inherited['label']
    return customer


def detail(profile, order_id):
    ident = identity(order_id)
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy = current(cur,profile)
            row = _visible(cur,policy,ident)
            relation = _linked(cur,fresh['tenant_id'],ident)
            deal, inherited = None, {}
            if relation:
                try:
                    deal_row,_ = require_deal(cur,fresh,relation)
                except TenantHotOrderError as exc:
                    if exc.status not in (403,404):
                        raise
                else:
                    deal = {**relation,'label':deal_row.get('title') or deal_row.get('name') or relation['id'],
                            'budget':deal_budget(deal_row)}
                    inherited = deal_customer(cur,fresh,deal_row)
            refs = resolve_customer(cur,fresh,{key:row[key] for key in ('contact_id','company_id') if row.get(key)},
                                    company_from_contact=False)
            for kind in ('contact','company'):
                if not row.get(kind+'_id') and kind in inherited:
                    refs[kind]=inherited[kind]
            return {'order':public_row(row,policy),'deal':deal,'contact':refs.get('contact'),
                    'company':refs.get('company'),'editable':_editable(policy,row),
                    'has_deal':relation is not None}


def customer_dialogs(profile, order_id):
    """Read exact saved WhatsApp routes for the attached CRM records."""
    ident = identity(order_id)
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy = current(cur, profile)
            row = _visible(cur, policy, ident)
            dialogs = TenantPolicy(fresh)
            if not dialogs.allows_action('dialogs','view'):
                return []
            refs = resolve_customer(cur, fresh, {key:row.get(key) for key in ('contact_id','company_id')},
                                    company_from_contact=False)
            relation = _linked(cur, fresh['tenant_id'], ident) if not (row.get('contact_id') and row.get('company_id')) else None
            if relation:
                try:
                    deal, _ = require_deal(cur,fresh,relation)
                except TenantHotOrderError as exc:
                    if exc.status not in (403,404):
                        raise
                else:
                    inherited = deal_customer(cur,fresh,deal)
                    for key in ('contact_id','company_id'):
                        if not row.get(key) and inherited.get(key):
                            refs[key] = inherited[key]
            if not refs:
                return []
            tenant=fresh['tenant_id']
            predicate, params = scoped_sql(fresh,'customers','view','c')
            cur.execute(f"""SELECT DISTINCT conv.connect_channel_id::text AS channel_id,conv.conversation_id,conv.lead_id
                FROM saas_crm_native_contact_conversations links
                JOIN saas_crm_native_contacts c ON (c.tenant_id,c.id)=(links.tenant_id,links.contact_id)
                JOIN saas_connect_conversations conv ON (conv.tenant_id,conv.connect_channel_id,conv.conversation_id)=
                    (links.tenant_id,links.channel_id,links.conversation_id)
                WHERE links.tenant_id=%s AND links.provider='connect' AND c.archived_at IS NULL
                  AND (c.id=%s OR c.company_id=%s) AND ({predicate})
                ORDER BY conv.conversation_id,channel_id LIMIT 50""",
                (tenant,refs.get('contact_id'),refs.get('company_id'),*params))
            candidates = cur.fetchall()
            results = []
            for candidate in candidates:
                try:
                    route=assert_route(cur,tenant,dialogs,'connect',candidate['conversation_id'],
                                       candidate['channel_id'],candidate['lead_id'])
                except TenantLinearError as exc:
                    if exc.status not in (403,404,409):
                        raise
                    continue
                results.append({**candidate,'provider':'connect','channel_name':'WhatsApp',
                                'customer_name':route.get('contact_name') or ''})
            return results


def update(profile, data):
    ident,request = identity(data.get('order_id')),identity(data.get('request_id'))
    fields = {}
    for key,limit in (('description',8000),('address',500),('phone',80)):
        value = data.get(key)
        if not isinstance(value,str) or len(value.strip())>limit or (key=='description' and not value.strip()):
            raise TenantHotOrderError('Sifariş məlumatları düzgün deyil.')
        fields[key]=value.strip()
    fields['priority'] = data.get('priority')
    if fields['priority'] not in ('normal','urgent'):
        raise TenantHotOrderError('Prioritet düzgün deyil.')
    fields['price_minor'] = price_minor(data.get('price'))
    if 'customer' in data:
        fields['customer'] = customer_ref(data['customer'])
    if 'deal' in data:
        fields['deal'] = reference(data['deal'])
    version = data.get('expected_updated_at')
    if not isinstance(version,str) or not 1<=len(version)<=64:
        raise TenantHotOrderError('Sifarişin versiyası düzgün deyil.')
    digest = hashlib.sha256(json.dumps([version,fields],sort_keys=True).encode()).hexdigest()
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy = current(cur,profile)
            if 'deal' in fields:
                deal_row, writable = require_deal(cur,fresh,fields['deal'],update=True)
                if not writable:
                    raise TenantHotOrderError('İcazə yoxdur.',403)
            customer = resolve_customer(cur,fresh,fields['customer'],required=True) if 'customer' in fields else None
            row = _visible(cur,policy,ident,lock=True)
            if not _editable(policy,row):
                raise TenantHotOrderError('Sifarişi dəyişmək üçün icazəniz yoxdur.',403)
            if str(row.get('edit_request_id'))==request:
                if row['edit_fingerprint']!=digest:
                    raise TenantHotOrderError('Sorğu dəyişib.',409)
                return public_row(row,policy)
            if public_row(row)['updated_at']!=version:
                raise TenantHotOrderError('Sifariş dəyişib. Səhifəni yeniləyin.',409)
            inherited = {}
            if 'deal' in fields:
                linked = _linked(cur,fresh['tenant_id'],ident)
                if linked and linked!=fields['deal']:
                    raise TenantHotOrderError('Sifariş artıq başqa sövdələşməyə bağlıdır.',409)
                if not linked:
                    insert_link(cur,fresh,ident,fields['deal'])
                    inherited = deal_customer(cur,fresh,deal_row)
            if customer is not None:
                add_missing_customer(customer,inherited)
            cur.execute("""UPDATE saas_hot_orders SET description=%s,address=%s,phone=%s,priority=%s,price_minor=%s,
                client_name=%s,contact_id=%s,company_id=%s,updated_at=clock_timestamp(),
                edit_request_id=%s,edit_fingerprint=%s WHERE tenant_id=%s AND id=%s RETURNING *""",
                (fields['description'],fields['address'],fields['phone'],fields['priority'],fields['price_minor'],
                 customer['label'] if customer else row['client_name'],
                 customer.get('contact_id') if customer else row.get('contact_id') or inherited.get('contact_id'),
                 customer.get('company_id') if customer else row.get('company_id') or inherited.get('company_id'),
                 request,digest,fresh['tenant_id'],ident))
            saved = cur.fetchone()
            cur.execute("""INSERT INTO saas_tenant_audit_events
                (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                VALUES (%s,%s,%s,'hot_order_updated','hot_order',%s,'{}')""",
                (uuid4(),fresh['tenant_id'],fresh['telegram_id'],ident))
    return public_row(saved,policy)
