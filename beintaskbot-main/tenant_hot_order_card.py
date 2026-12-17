"""Order detail, editable sale price and independently authorized CRM references."""
import hashlib
import json
import re
from datetime import date
from decimal import Decimal
from uuid import uuid4

from tenant_crm_native_access import scoped_sql
from tenant_hot_order_catalog import remember_location
from tenant_hot_order_schema import ensure_hot_order_schema
from tenant_hot_orders import (TenantHotOrderError, identity, public_row,
                               location_delivery_reward, order_location_id, resolve_order_location)
from tenant_hot_order_reward_policy import combined_reward_minor
from tenant_dialog_crm_relations import related_dialogs_for_deal
from tenant_order_deal_links import _linked, _order, current, insert_link, reference, require_deal
from tenant_platform import _connect
from tenant_policy import TenantPolicy


def price_minor(value):
    if value is None or value == '':
        return None
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,2})?',value):
        raise TenantHotOrderError('Sifariş qiymətini AZN ilə yazın, məsələn 25.00.')
    return int(Decimal(value)*100)


def due_date(value):
    if value is None or value == '':
        return None
    if isinstance(value,str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise TenantHotOrderError('İcra tarixi düzgün deyil.')


def responsible_id(value):
    if value is None or value == '':
        return None
    if type(value) in (str,int) and re.fullmatch(r'[1-9][0-9]{0,18}',str(value)) and int(value)<2**63:
        return int(value)
    raise TenantHotOrderError('İcraçı düzgün seçilməyib.')


def verify_responsible(cur, tenant, ident):
    if ident is None:
        return
    cur.execute("""SELECT 1 FROM saas_tenant_members
        WHERE tenant_id=%s::uuid AND telegram_id=%s AND active FOR SHARE""",(tenant,ident))
    if not cur.fetchone():
        raise TenantHotOrderError('İcraçı əlçatan deyil.',409)


def assignees(profile, order_id=None):
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile)
            if order_id:
                row=_visible(cur,policy,identity(order_id))
                if row['status']!='open' or not policy.can_edit(row):
                    return []
            elif not policy.allowed('create'):
                raise TenantHotOrderError('İcazə yoxdur.',403)
            cur.execute("""SELECT telegram_id::text AS id,display_name AS label
                FROM saas_tenant_members WHERE tenant_id=%s::uuid AND active
                ORDER BY lower(display_name),telegram_id""",(fresh['tenant_id'],))
            return cur.fetchall()


def installation_assignees(profile, order_id):
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh,policy=current(cur,profile,action='update')
            if not policy.is_company_owner() or not policy.allowed('view'):
                raise TenantHotOrderError('İcazə yoxdur.',403)
            row=_visible(cur,policy,identity(order_id),lock=True)
            if (row.get('installation_rates') is None or row.get('installation_approved_at') is not None
                    or not policy.can_review(row)):
                raise TenantHotOrderError('Montaj təsdiqləməyə hazır deyil.',409)
            cur.execute("""SELECT * FROM saas_tenant_members WHERE tenant_id=%s::uuid
                AND active AND telegram_id<>%s ORDER BY lower(display_name),telegram_id""",
                (fresh['tenant_id'],fresh['company_owner_id']))
            from tenant_hot_order_policy import HotOrderPolicy
            return [{'id':str(member['telegram_id']),'label':member['display_name']} for member in cur.fetchall()
                    if HotOrderPolicy(TenantPolicy({**fresh,**member})).allowed('update')
                    and HotOrderPolicy(TenantPolicy({**fresh,**member})).allowed('view')]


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


def resolve_customer(cur, profile, refs, *, required=False, company_from_contact=True,include_phone=False):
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
        if kind == 'contact' and include_phone:
            company_column += ', r.phone'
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


def _visible(cur, policy, ident, *, lock=False):
    row = _order(cur, policy.policy.profile['tenant_id'], ident, lock=lock)
    if not row or not policy.can_view(row):
        raise TenantHotOrderError('Sifariş tapılmadı.',404)
    return row


def deal_customer(cur, profile, deal_row, *, include_phone=False):
    refs = {key:deal_row.get(key) for key in ('contact_id','company_id')}
    raw = deal_row.get('raw')
    embedded = raw.get('_embedded') if isinstance(raw, dict) else None
    if not any(refs.values()) and deal_row.get('kommo_lead_id') and isinstance(embedded, dict):
        refs = _kommo_customer_refs(cur, profile['tenant_id'], deal_row, embedded)
    return resolve_customer(cur,profile,refs,include_phone=include_phone)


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
                    inherited = deal_customer(cur,fresh,deal_row,include_phone=True)
            refs = resolve_customer(cur,fresh,{key:row[key] for key in ('contact_id','company_id') if row.get(key)},
                                    company_from_contact=False,include_phone=True)
            for kind in ('contact','company'):
                if not row.get(kind+'_id') and kind in inherited:
                    refs[kind]=inherited[kind]
            phone = refs.get('contact', {}).pop('phone','') or ''
            order = {**public_row(row,policy),'phone':phone}
            from tenant_new_company_priority import settings as new_company_priority_settings
            if new_company_priority_settings(fresh)['enabled']:
                from tenant_hot_orders import order_company_badge
                badge, badge_args = order_company_badge(cur, fresh, contact_id=row.get('contact_id'))
                cur.execute(f'''SELECT priority.companies FROM saas_hot_orders o {badge}
                  WHERE o.tenant_id=%s::uuid AND o.id=%s::uuid''', (*badge_args, fresh['tenant_id'], ident))
                order['new_companies'] = cur.fetchone()['companies']
            responsible = row.get('responsible_id') or row.get('claimed_by')
            if responsible:
                cur.execute('SELECT display_name FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=%s',
                            (fresh['tenant_id'],responsible))
                order['responsible_name'] = (cur.fetchone() or {}).get('display_name') or ''
                order['responsible_id'] = str(responsible)
            return {'order':order,'deal':deal,'contact':refs.get('contact'),
                    'company':refs.get('company'),'editable':policy.can_edit(row),
                    'has_deal':relation is not None, **({'can_manage_compensation':True} if policy.is_company_owner() else {})}


def kommo_history(profile, query):
    """Read the exact attached Kommo transcript under current order and deal access."""
    from tenant_chat_history_schema import ensure_schema
    from tenant_chat_history_store import _read_page, _session_policy, decode
    from tenant_crm_relation_identity import kommo_connected, lock_read_binding
    from tenant_kommo_board_provenance import revisions
    from tenant_linear_policy import TenantLinearError

    ident = identity(query.get('order_id'))
    expected = reference({'source': 'kommo', 'id': query.get('deal_id')})
    cursor, key = query.get('cursor', ''), query.get('archive_key', '')
    if key and (not cursor or not re.fullmatch('[a-f0-9]{64}', key)):
        raise ValueError('Invalid retained cursor')
    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    lead = int(expected['id'])
    position = decode(cursor, profile, lead)
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        ensure_schema(conn)
        with conn.cursor() as cur:
            fresh, order_policy = current(cur, profile)
            _visible(cur, order_policy, ident)
            if _linked(cur, tenant, ident) != expected:
                raise TenantHotOrderError('Sövdələşmə tapılmadı.', 404)
            try:
                policy = _session_policy(cur, tenant, actor)
                binding = lock_read_binding(cur, tenant)
                deal, _ = require_deal(cur, fresh, expected)
                if bool(binding) != kommo_connected(cur, tenant):
                    raise TenantHotOrderError('Bağlantı dəyişib.', 409)
                retained = binding is None
                if binding and not revisions(cur, tenant, 'leads', (lead,), binding=binding,
                                             expected_raw={str(lead): deal['raw']}):
                    raise TenantHotOrderError('Sövdələşmə tapılmadı.', 404)
                if cursor and bool(key) != retained:
                    raise TenantHotOrderError('Bağlantı dəyişib.', 409)
                result = _read_page(cur, profile, tenant, policy, lead, position, 40,
                                    exact_kommo=True, retained_archive=retained, archive_key=key)
                if lock_read_binding(cur, tenant) != binding:
                    raise TenantHotOrderError('Bağlantı dəyişib.', 409)
            except TenantLinearError as exc:
                raise TenantHotOrderError(str(exc), exc.status) from exc
    return result


def customer_dialogs(profile, order_id):
    """Resolve the current order customer with the same rules as a native deal."""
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
            return related_dialogs_for_deal(cur,fresh['tenant_id'],dialogs,'native',refs)


def update(profile, data):
    ident,request = identity(data.get('order_id')),identity(data.get('request_id'))
    fields = {}
    for key,limit in (('description',8000),('address',500),('phone',80)):
        if key in {'phone','address'} and key not in data:
            continue
        value = data.get(key)
        if not isinstance(value,str) or len(value.strip())>limit or (key=='description' and not value.strip()):
            raise TenantHotOrderError('Sifariş məlumatları düzgün deyil.')
        fields[key]=value.strip()
    if 'due_date' in data:
        fields['due_date'] = due_date(data['due_date'])
    if 'location_id' in data:
        fields['location_id'] = order_location_id(data['location_id'])
    if 'responsible_id' in data:
        fields['responsible_id'] = responsible_id(data['responsible_id'])
    if 'priority' in data:
        fields['priority'] = data['priority']
    if 'priority' in fields and fields['priority'] not in ('normal','urgent'):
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
            fresh,policy = current(cur,profile,action='update')
            if 'deal' in fields:
                deal_row, writable = require_deal(cur,fresh,fields['deal'],update=True)
                if not writable:
                    raise TenantHotOrderError('İcazə yoxdur.',403)
            customer = resolve_customer(cur,fresh,fields['customer'],required=True) if 'customer' in fields else None
            row = _order(cur, fresh['tenant_id'], ident, lock=True)
            if not row or not policy.owns_tenant(row):
                raise TenantHotOrderError('Sifariş tapılmadı.', 404)
            if not policy.can_edit(row):
                raise TenantHotOrderError('Sifarişi dəyişmək üçün icazəniz yoxdur.',403)
            if str(row.get('edit_request_id'))==request:
                if row['edit_fingerprint']!=digest:
                    raise TenantHotOrderError('Sorğu dəyişib.',409)
                return public_row(row,policy)
            if public_row(row)['updated_at']!=version:
                raise TenantHotOrderError('Sifariş dəyişib. Səhifəni yeniləyin.',409)
            location = row.get('location')
            delivery = row.get('delivery_reward_minor')
            if 'location_id' in fields and fields['location_id'] != (location or {}).get('id'):
                location = resolve_order_location(policy.settings, fields['location_id'])
                if row.get('compensation_v2') and not row.get('installation_approved_at'):
                    if not policy.compensation_enabled():
                        raise TenantHotOrderError('Çatdırılma qeydə alınıb. Yeni tarif seçimi deaktivdir.', 409,
                                                  'hot_order_delivery_snapshot_locked')
                    delivery = location_delivery_reward(policy.settings, location)
                if row.get('installation_rates') is None:
                    combined_reward_minor(int(row.get('reward_minor') or 0), delivery)
                remember_location(cur, fresh['tenant_id'], ident, (row.get('location') or {}).get('id'))
            if 'responsible_id' in fields:
                if row['status'] != 'open':
                    raise TenantHotOrderError('Sifariş artıq icradadır.',409)
                verify_responsible(cur,fresh['tenant_id'],fields['responsible_id'])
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
            cur.execute("""UPDATE saas_hot_orders SET description=%s,address=%s,phone=%s,priority=%s,price_minor=%s,due_date=%s,responsible_id=%s,
                client_name=%s,contact_id=%s,company_id=%s,updated_at=clock_timestamp(),
                location=%s::jsonb,delivery_reward_minor=%s,edit_request_id=%s,edit_fingerprint=%s WHERE tenant_id=%s AND id=%s RETURNING *""",
                (fields['description'],fields.get('address',row['address']),fields.get('phone',row['phone']),fields.get('priority',row['priority']),fields['price_minor'],
                 fields.get('due_date',row.get('due_date')),fields.get('responsible_id',row.get('responsible_id')),
                 customer['label'] if customer else row['client_name'],
                 customer.get('contact_id') if customer else row.get('contact_id') or inherited.get('contact_id'),
                 customer.get('company_id') if customer else row.get('company_id') or inherited.get('company_id'),
                 json.dumps(location) if location else None,delivery,request,digest,fresh['tenant_id'],ident))
            saved = cur.fetchone()
            cur.execute("""INSERT INTO saas_tenant_audit_events
                (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                VALUES (%s,%s,%s,'hot_order_updated','hot_order',%s,'{}')""",
                (uuid4(),fresh['tenant_id'],fresh['telegram_id'],ident))
    return public_row(saved,policy)
