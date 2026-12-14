"""Tenant-scoped relationships between existing deal cards and the order queue."""
from uuid import uuid4

from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_deals import read_deal
from tenant_hot_order_schema import ensure_hot_order_schema
from tenant_hot_orders import TenantHotOrderError, authorize, identity
from tenant_platform import _connect
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


def reference(raw):
    if not isinstance(raw, dict) or set(raw) != {'source', 'id'}:
        raise TenantHotOrderError('Sövdələşmə seçin.')
    source, value = raw['source'], raw['id']
    if source == 'native':
        return {'source': source, 'id': identity(value)}
    value = str(value)
    if source == 'kommo' and value.isascii() and value.isdecimal() and len(value) <= 19:
        number = int(value)
        if 0 < number < 2**63:
            return {'source': source, 'id': str(number)}
    raise TenantHotOrderError('Sövdələşmə seçin.')


def current(cur, profile):
    fresh = read_access_profile(cur, profile['tenant_id'], profile['telegram_id'], lock=True)
    if not fresh:
        raise TenantHotOrderError('İcazə yoxdur.', 403)
    return fresh, authorize(fresh)


def require_deal(cur, fresh, deal, *, update=False):
    tenant, actor = fresh['tenant_id'], fresh['telegram_id']
    policy = TenantPolicy(fresh)
    if deal['source'] == 'native':
        # Hold the deal through link creation, including its responsibility and archive state.
        if update:
            cur.execute("""SELECT id FROM saas_crm_native_deals
                WHERE tenant_id=%s AND id=%s AND archived_at IS NULL FOR SHARE""", (tenant, deal['id']))
            if not cur.fetchone():
                raise TenantHotOrderError('Sövdələşmə tapılmadı.', 404)
        try:
            row = read_deal(cur, tenant, deal['id'], actor_id=actor)
        except CRMAccessError:
            row = None
        if row:
            return row, bool(row.get('actions', {}).get('update'))
    else:
        cur.execute("""SELECT * FROM saas_crm_deals
            WHERE tenant_id=%s AND kommo_lead_id=%s AND deleted_at IS NULL FOR SHARE""",
                    (tenant, int(deal['id'])))
        row = cur.fetchone()
        if (policy.kommo_access() and not policy.legacy_crm_view_restricted()
                and policy.can_access_kommo_deal(row)):
            return row, policy.allows_action('deals', 'update') and policy.action_scope('deals', 'update') in (None, 'all')
    raise TenantHotOrderError('Sövdələşmə tapılmadı.', 404)


def insert_link(cur, profile, order_id, deal):
    tenant, actor = profile['tenant_id'], profile['telegram_id']
    cur.execute("""INSERT INTO saas_hot_order_deal_links(tenant_id,order_id,source,deal_id,linked_by)
        VALUES (%s,%s,%s,%s,%s)""", (tenant, order_id, deal['source'], deal['id'], actor))
    cur.execute("""INSERT INTO saas_tenant_audit_events
        (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
        VALUES (%s,%s,%s,'hot_order_deal_linked','hot_order',%s,jsonb_build_object('source',%s::text,'deal_id',%s::text))""",
                (uuid4(), tenant, actor, str(order_id), deal['source'], deal['id']))


def _order(cur, tenant, ident, *, lock=False):
    cur.execute("""SELECT * FROM saas_hot_orders WHERE tenant_id=%s AND id=%s""" +
                (' FOR UPDATE' if lock else ''), (tenant, ident))
    return cur.fetchone()


def _linked(cur, tenant, ident):
    cur.execute("""SELECT source,deal_id AS id FROM saas_hot_order_deal_links WHERE tenant_id=%s AND order_id=%s""",
                (tenant, ident))
    return cur.fetchone()


def link_order(profile, data):
    deal, ident = reference(data.get('deal')), identity(data.get('order_id'))
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy = current(cur, profile)
            tenant, actor = fresh['tenant_id'], fresh['telegram_id']
            deal_row, writable = require_deal(cur, fresh, deal, update=True)
            if not writable:
                raise TenantHotOrderError('İcazə yoxdur.', 403)
            row = _order(cur, tenant, ident, lock=True)
            if not row or not policy.can_view(row):
                raise TenantHotOrderError('Sifariş tapılmadı.', 404)
            if not (policy.policy.privileged or str(row['created_by']) == str(actor)):
                raise TenantHotOrderError('İcazə yoxdur.', 403)
            existing = _linked(cur, tenant, ident)
            if existing and existing != deal:
                raise TenantHotOrderError('Sifariş artıq başqa sövdələşməyə bağlıdır.', 409)
            if not existing:
                insert_link(cur, fresh, ident, deal)
                from tenant_hot_order_card import deal_customer
                customer = deal_customer(cur,fresh,deal_row)
                if customer:
                    cur.execute("""UPDATE saas_hot_orders SET contact_id=COALESCE(contact_id,%s),
                        company_id=COALESCE(company_id,%s),updated_at=clock_timestamp()
                        WHERE tenant_id=%s AND id=%s""", (customer.get('contact_id'),customer.get('company_id'),tenant,ident))
    return {'id': ident, 'deal': deal}


def read_relation(profile, query):
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy = current(cur, profile)
            tenant, actor = fresh['tenant_id'], fresh['telegram_id']
            if query['relation'] == 'order':
                order_id = identity(query.get('order_id'))
                row = _order(cur, tenant, order_id)
                if not row or not policy.can_view(row):
                    raise TenantHotOrderError('Sifariş tapılmadı.', 404)
                deal = _linked(cur, tenant, order_id)
                if deal:
                    require_deal(cur, fresh, deal)
                return {'deal': deal}
            if query['relation'] != 'deal':
                raise TenantHotOrderError('Sorğu düzgün deyil.')
            deal = reference({'source':query.get('source'), 'id':query.get('deal_id')})
            deal_row, writable = require_deal(cur, fresh, deal)
            services = [item['id'] for item in policy.services() if policy.matches_service(item['id'])]
            cur.execute("""SELECT o.id, o.client_name, o.status, o.created_at, o.description
                FROM saas_hot_orders o JOIN saas_hot_order_deal_links l
                  ON l.tenant_id=o.tenant_id AND l.order_id=o.id
                WHERE l.tenant_id=%s AND l.source=%s AND l.deal_id=%s AND o.archived_at IS NULL
                  AND (%s OR o.created_by=%s OR o.claimed_by=%s OR (o.status='open' AND o.service_id=ANY(%s)))
                ORDER BY o.created_at DESC, o.id DESC LIMIT 100""",
                (tenant,deal['source'],deal['id'],policy.policy.privileged,actor,actor,
                 services if policy.allowed('claim') else []))
            orders = [dict(row,id=str(row['id']),created_at=row['created_at'].isoformat()) for row in cur.fetchall()]
            candidates = []
            if writable and 'search' in query:
                search = str(query['search']).strip()
                if len(search) > 120:
                    raise TenantHotOrderError('Axtarış çox uzundur.')
                cur.execute("""SELECT o.id,o.client_name,o.created_at,o.status,o.description FROM saas_hot_orders o
                    WHERE o.tenant_id=%s AND o.archived_at IS NULL AND (%s OR o.created_by=%s)
                      AND NOT EXISTS (SELECT 1 FROM saas_hot_order_deal_links l
                                      WHERE l.tenant_id=o.tenant_id AND l.order_id=o.id)
                      AND (strpos(lower(o.client_name),lower(%s))>0 OR left(o.id::text,length(%s))=%s OR %s='')
                    ORDER BY o.created_at DESC,o.id DESC LIMIT 30""",
                    (tenant,policy.policy.privileged,actor,search,search,search,search))
                candidates = [dict(row,id=str(row['id']),created_at=row['created_at'].isoformat()) for row in cur.fetchall()]
            from tenant_hot_order_card import deal_budget, deal_customer
            customer = deal_customer(cur,fresh,deal_row,include_phone=True)
            return {'orders': orders, 'candidates': candidates, 'can_link': writable,
                    'contact':customer.get('contact'),'company':customer.get('company'),
                    'budget':deal_budget(deal_row),
                    'can_create': writable and policy.allowed('create')}
