"""Bounded tenant queue operations with transactional authorization and audit."""
import hashlib
import json
import uuid

from tenant_platform import _connect
from tenant_policy import TenantPolicy
from tenant_hot_order_policy import HotOrderPolicy, order_locations, valid_location_id
from tenant_hot_order_schema import ensure_hot_order_schema
from tenant_hot_order_notice_schema import enqueue_hot_order_notice
from tenant_hot_order_reward_policy import combined_reward_minor, delivery_reward_minor, format_reward, installation_amount, service_reward
from decimal import Decimal


LIST_STATUSES = frozenset(('active','all','open','claimed','submitted','completed','cancelled'))


class TenantHotOrderError(ValueError):
    def __init__(self, message: str, status: int = 400, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def order_location_id(value: object) -> str | None:
    if value is None or value == '':
        return None
    if not valid_location_id(value):
        raise TenantHotOrderError('Şəhər və ya rayon seçin.')
    return value


def resolve_order_location(settings: dict, ident: str | None) -> dict | None:
    if ident is None:
        return None
    location = next((row for row in order_locations(settings, active_only=True) if row['id'] == ident), None)
    if location is None:
        raise TenantHotOrderError('Bu şəhər və ya rayon artıq siyahıda deyil.', 409, 'hot_order_location_unavailable')
    return location


def location_delivery_reward(settings: dict, location: dict | None) -> int | None:
    ident = (location or {}).get('id')
    configured = next((row for row in settings.get('locations', []) if row['id'] == ident), {})
    return delivery_reward_minor(configured.get('delivery_reward_amount'))


def visible_order_reward(row: dict, policy: HotOrderPolicy) -> bool:
    if not policy.owns_tenant(row):
        return False
    actor = str(policy.policy.profile.get('telegram_id'))
    if row.get('installation_rates') is not None:
        installer = (row.get('installation_installer_id') if row.get('installation_approved_at') is not None
                     else row.get('claimed_by') or row.get('responsible_id'))
        return policy.is_company_owner() or (installer is not None and actor == str(installer))
    recipient = row.get('responsible_id') or row.get('claimed_by')
    return (policy.is_company_owner() or (recipient is not None and actor == str(recipient))
            or policy.can_review(row))


def identity(value: object) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise TenantHotOrderError('Sorğu ID-si düzgün deyil.') from None


def authorize(profile: dict, action='view') -> HotOrderPolicy:
    policy = HotOrderPolicy(TenantPolicy(profile))
    if not profile.get('tenant_id') or not profile.get('telegram_id') or not policy.allowed(action):
        raise TenantHotOrderError('İsti sifarişlər üçün icazəniz yoxdur.', 403)
    return policy


def public_row(row: dict, policy: HotOrderPolicy | None = None) -> dict:
    result = {key: (value.isoformat() if hasattr(value, 'isoformat') else str(value) if isinstance(value, uuid.UUID) else value)
            for key, value in row.items() if key not in {'fingerprint','request_id','archived_at',
                'price_minor','contact_id','company_id','operator_company_ref','edit_request_id','edit_fingerprint',
                'installation_rates','installation_installer_id','installation_result','installation_paid_minor',
                'installation_paid_location','installation_approved_at','installation_reward_entry_id',
                'reward_minor','delivery_reward_minor','installation_paid_delivery_minor','compensation_v2','reward_entry_id','compensation_plan'}}
    if row.get('responsible_id') is not None:
        result['responsible_id'] = str(row['responsible_id'])
    if row.get('due_date') is not None:
        result['due_date'] = str(result['due_date'])[:10]
    if row.get('price_minor') is not None:
        result['price'] = format(Decimal(row['price_minor'])/100, '.2f')
    if policy:
        result['actions'] = {'claim':policy.can_claim(row), 'cancel':policy.can_cancel(row),
            'complete':policy.can_complete(row),'approve':policy.can_review(row),'reject':policy.can_review(row),
            'delete':policy.can_delete(row),
            'release':policy.can_release(row),'reopen':policy.can_reopen(row)}
        result['service_name'] = next((service['name'] for service in policy.settings.get('services', [])
                                       if service['id'] == row.get('service_id')), row.get('service_id',''))
    visible_reward = policy is not None and not row.get('compensation_plan') and visible_order_reward(row, policy)
    if visible_reward:
        if 'reward_entry_id' in row:
            result['reward_entry_id'] = str(row['reward_entry_id']) if row['reward_entry_id'] else None
        base = int(row.get('reward_minor') or 0)
        delivery = row.get('delivery_reward_minor')
        result['reward_amount'] = format_reward(base)
        result['delivery_reward_amount'] = format_reward(delivery) if delivery is not None else None
        result['total_reward_amount'] = format_reward(base + (delivery or 0))
    if row.get('installation_rates') is not None:
        approved = row.get('installation_approved_at') is not None
        result['installation_stage'] = 'project' if approved else 'installation'
        paid = row.get('installation_reward_entry_id') is not None
        settled_without_credit = (approved and row.get('status') == 'completed'
            and row.get('installation_paid_minor') == 0 and not row.get('installation_paid_delivery_minor'))
        result['installation_approved'] = approved
        if visible_reward:
            result['installation_paid'] = paid
            result['installation_settled'] = paid or settled_without_credit
            result.pop('reward_amount', None)
        result.pop('reward_entry_id', None)
        if policy:
            actor = policy.policy.profile.get('telegram_id')
            private = visible_reward
            if private:
                rates = row['installation_rates']
                amount = (format_reward(row['installation_paid_minor']) if approved else
                          rates.get((row.get('location') or {}).get('id')))
                result['installation_amount'] = amount
                delivery = row.get('installation_paid_delivery_minor') if approved else row.get('delivery_reward_minor')
                result['delivery_reward_amount'] = format_reward(delivery) if delivery is not None else None
                result['total_reward_amount'] = (
                    format_reward(installation_amount(amount) + (delivery or 0))
                    if amount is not None else None)
            assignee = row.get('responsible_id') or row.get('claimed_by')
            if approved and (private or assignee is not None and str(actor) == str(assignee) and policy.can_view(row)):
                result['installation_result'] = row['installation_result']
    if policy and row.get('compensation_plan'):
        if policy.is_company_owner():
            result['explicit_compensation_plan']=True
            # This required legacy handoff input is a workflow baseline only;
            # it is not credited when an explicit compensation plan exists.
            if row.get('installation_rates') is not None and row.get('installation_approved_at') is None:
                result['installation_amount']=row['installation_rates'].get((row.get('location') or {}).get('id'))
        actor=str(policy.policy.profile.get('telegram_id'))
        own=next((item for item in row['compensation_plan'] if item['employee_id']==actor),None)
        if own:
            from tenant_hot_order_compensation import _entries
            own_amount=own['amount'] if row.get('status')=='completed' else _entries(
                [{key:own[key] for key in ('employee_id','mode','value')}],row.get('price_minor'))[0]['amount']
            result['own_compensation_amount']=own_amount
            result['own_compensation_accrued']=row.get('status')=='completed'
            result['total_reward_amount']=own_amount
    return result


def audit(cur, profile: dict, order_id: str, action: str, payload: dict | None = None) -> None:
    event_id = uuid.uuid4()
    cur.execute('''INSERT INTO saas_tenant_audit_events (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
        VALUES (%s,%s::uuid,%s,%s,'hot_order',%s,%s::jsonb)''',
        (event_id, str(profile['tenant_id']), int(profile['telegram_id']), 'hot_order_' + action, order_id, json.dumps(payload or {})))
    if action in {'create','release'}:
        enqueue_hot_order_notice(cur,str(profile['tenant_id']),order_id,str(event_id))


def create_order(profile: dict, data: dict) -> dict:
    policy = authorize(profile, 'create')
    payload = {}
    linked_customer = 'customer' in data
    for key, maximum, required in [('service_id',80,True),('client_name',120,not linked_customer),('description',8000,True),
                                   ('phone',80,False),('address',500,False)]:
        value = data.get(key, '')
        if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
            raise TenantHotOrderError('Müştəri, xidmət və mətn sahələrini düzgün doldurun.')
        payload[key] = value.strip()
    payload['priority'] = data.get('priority', 'normal')
    from tenant_order_deal_links import reference
    deal = reference(data['deal']) if 'deal' in data else None
    if deal:
        payload['deal'] = deal
    if linked_customer or 'price' in data:
        from tenant_hot_order_card import customer_ref, price_minor
        payload['price_minor'] = price_minor(data.get('price'))
        if linked_customer:
            payload['customer'] = customer_ref(data['customer'])
    if 'due_date' in data:
        from tenant_hot_order_card import due_date
        payload['due_date'] = due_date(data['due_date'])
    if 'responsible_id' in data:
        from tenant_hot_order_card import responsible_id
        payload['responsible_id'] = responsible_id(data['responsible_id'])
    if 'location_id' in data and (location_id := order_location_id(data['location_id'])) is not None:
        payload['location_id'] = location_id
    if payload['priority'] not in ('normal', 'urgent'):
        raise TenantHotOrderError('Prioritet düzgün deyil.')
    if payload['service_id'] not in {row['id'] for row in policy.services()}:
        raise TenantHotOrderError('Aktiv xidmət seçin.')
    request_id = identity(data.get('request_id'))
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    tenant, user, order_id = str(profile['tenant_id']), int(profile['telegram_id']), str(uuid.uuid4())
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            from tenant_order_deal_links import current, require_deal
            fresh, policy = current(cur, profile, action='create')
            if deal:
                deal_row, writable = require_deal(cur, fresh, deal, update=True)
                if not writable:
                    raise TenantHotOrderError('İcazə yoxdur.', 403)
            if payload['service_id'] not in {item['id'] for item in policy.services()}:
                raise TenantHotOrderError('Aktiv xidmət seçin.')
            if 'responsible_id' in payload:
                from tenant_hot_order_card import verify_responsible
                verify_responsible(cur, tenant, payload['responsible_id'])
            customer = {}
            if linked_customer:
                from tenant_hot_order_card import resolve_customer
                customer = resolve_customer(cur, fresh, payload['customer'], required=bool(payload['customer']))
            order_price=payload.get('price_minor')
            if deal:
                from tenant_hot_order_card import add_missing_customer, deal_budget, deal_customer, price_minor
                add_missing_customer(customer,deal_customer(cur,fresh,deal_row))
                if 'price' not in data:
                    order_price=price_minor(deal_budget(deal_row))
            # Idempotent retries must survive a later removal of the selected location.
            if payload.get('location_id'):
                cur.execute('''SELECT * FROM saas_hot_orders
                    WHERE tenant_id=%s::uuid AND created_by=%s AND request_id=%s::uuid''', (tenant, user, request_id))
                previous = cur.fetchone()
                if previous:
                    if previous['fingerprint'] != fingerprint:
                        raise TenantHotOrderError('Bu sorğu ID-si başqa sifariş üçün istifadə edilib.', 409)
                    if previous.get('archived_at') is not None:
                        raise TenantHotOrderError('Sifariş silinib.', 410)
                    return public_row(previous, policy)
            location = resolve_order_location(policy.settings, payload.get('location_id'))
            service_private = next(s for s in policy.settings['services'] if s['id']==payload['service_id'])
            # Enrollment is allowed only for new orders in the explicitly opted-in tenant.
            enrolled = policy.compensation_enabled()
            installation = service_private.get('installation_rates') if enrolled else None
            delivery = location_delivery_reward(policy.settings, location) if enrolled else None
            base = 0 if installation is not None else service_reward(policy.settings, payload['service_id'])
            if installation is None:
                combined_reward_minor(base, delivery)
            cur.execute('''INSERT INTO saas_hot_orders
                (tenant_id,id,request_id,fingerprint,status,service_id,client_name,description,phone,address,priority,
                 reward_minor,created_by,price_minor,contact_id,company_id,due_date,responsible_id,location,installation_rates,delivery_reward_minor,compensation_v2)
                VALUES (%s::uuid,%s::uuid,%s::uuid,%s,'open',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s)
                ON CONFLICT (tenant_id,created_by,request_id) DO NOTHING RETURNING *''',
                (tenant, order_id, request_id, fingerprint, payload['service_id'],
                 customer.get('label') or payload['client_name'] or f'Sifariş #{order_id[:8]}',
                 payload['description'], payload['phone'], payload['address'], payload['priority'],
                 base, user,order_price,
                 customer.get('contact_id'),customer.get('company_id'),payload.get('due_date'),payload.get('responsible_id'),
                 json.dumps(location) if location else None, json.dumps(installation) if installation is not None else None,delivery,enrolled))
            row = cur.fetchone()
            if row:
                if deal:
                    from tenant_order_deal_links import insert_link
                    insert_link(cur, fresh, order_id, deal)
                audit(cur, profile, order_id, 'create')
            else:
                cur.execute('''SELECT * FROM saas_hot_orders
                    WHERE tenant_id=%s::uuid AND created_by=%s AND request_id=%s::uuid''', (tenant, user, request_id))
                row = cur.fetchone()
                if not row or row['fingerprint'] != fingerprint:
                    raise TenantHotOrderError('Bu sorğu ID-si başqa sifariş üçün istifadə edilib.', 409)
                if row.get('archived_at') is not None:
                    raise TenantHotOrderError('Sifariş silinib.', 410)
        conn.commit()
    return public_row(row, policy)


def order_company_badge(cur, profile, *, contact_id=None):
    from tenant_crm_native_access import related_scope_sql
    from tenant_new_company_priority import badge_join, contact_company_sql, record_company_sql

    contact_access, contact_args = related_scope_sql(profile, 'customers', 'c')
    linked, linked_args = contact_company_sql(cur, profile, 'c', contact_id=contact_id)
    company_ref = record_company_sql(profile, 'o', f'''EXISTS (
      SELECT 1 FROM saas_crm_native_contacts c
      WHERE c.tenant_id=o.tenant_id AND c.id=o.contact_id AND c.archived_at IS NULL
        AND ({contact_access}) AND ({linked})
    )''')
    return badge_join(profile, 'o.tenant_id', company_ref, [*contact_args, *linked_args])


def list_preferences(profile, change=None):
    from tenant_order_deal_links import current

    if change is not None and (not isinstance(change,dict) or not change
            or set(change) - {'status','mine'}
            or ('status' in change and (not isinstance(change['status'],str) or change['status'] not in LIST_STATUSES))
            or ('mine' in change and type(change['mine']) is not bool)):
        raise TenantHotOrderError('Sifariş filtri düzgün deyil.')
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, _ = current(cur, profile)
            ident = (fresh['tenant_id'],fresh['telegram_id'])
            if change is None:
                cur.execute('SELECT status,mine FROM saas_hot_order_list_preferences WHERE tenant_id=%s AND telegram_id=%s', ident)
                return cur.fetchone() or {'status':'active','mine':False}
            status, mine = change.get('status'), change.get('mine')
            cur.execute("""INSERT INTO saas_hot_order_list_preferences (tenant_id,telegram_id,status,mine)
                VALUES(%s,%s,COALESCE(%s,'active'),COALESCE(%s,FALSE))
                ON CONFLICT(tenant_id,telegram_id) DO UPDATE SET
                    status=COALESCE(%s,saas_hot_order_list_preferences.status),
                    mine=COALESCE(%s,saas_hot_order_list_preferences.mine)
                RETURNING status,mine""", (*ident,status,mine,status,mine))
            return cur.fetchone()


def list_orders(profile: dict, *, limit: int = 50, offset: int = 0, approvals_only: bool = False,
                order_id=None, status=None, mine=None) -> dict:
    policy = authorize(profile)
    filtered = status is not None or mine is not None
    if (status is not None and (not isinstance(status,str) or status not in LIST_STATUSES)
            or mine is not None and type(mine) is not bool or filtered and (approvals_only or order_id is not None)):
        raise TenantHotOrderError('Sifariş filtri düzgün deyil.')
    limit, offset = max(1, min(int(limit), 100)), max(0, min(int(offset), 100000))
    tenant = str(profile['tenant_id'])
    where, values = 'tenant_id=%s::uuid AND archived_at IS NULL', [tenant]
    if order_id is not None:
        where += ' AND id=%s::uuid'
        values.append(identity(order_id))
    if status == 'active':
        where += " AND status IN ('open','claimed','submitted')"
    elif status not in (None,'all'):
        where += ' AND status=%s'
        values.append(status)
    if mine:
        where += ' AND COALESCE(responsible_id,claimed_by)=%s'
        values.append(int(profile['telegram_id']))
    if approvals_only:
        where += " AND status='submitted' AND claimed_by IS DISTINCT FROM %s"
        values.append(profile['telegram_id'])
    from tenant_new_company_priority import priority_order
    order = priority_order(profile, 'hot_orders', 'priority.companies')
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            if filtered or approvals_only:
                from tenant_order_deal_links import current
                profile, policy = current(cur, profile)
                order = priority_order(profile, 'hot_orders', 'priority.companies')
            if approvals_only and not policy.can_review_queue():
                raise TenantHotOrderError('Təsdiq üçün icazəniz yoxdur.', 403)
            if approvals_only and not policy.is_company_owner():
                where += " AND installation_rates IS NULL AND delivery_reward_minor IS NULL AND compensation_v2 IS NOT TRUE"
            cur.execute("SELECT count(*) AS total, count(*) FILTER (WHERE status='open' "
                        "AND claimed_by IS NULL) AS open_count FROM saas_hot_orders WHERE " + where, values)
            counts = cur.fetchone()
            total = int(counts['total'])
            open_count = int(counts.get('open_count', 0))
            if (order_id is not None or filtered) and not approvals_only:
                cur.execute("""SELECT count(*) AS open_count FROM saas_hot_orders
                    WHERE tenant_id=%s::uuid AND archived_at IS NULL AND status='open' AND claimed_by IS NULL""",
                            (tenant,))
                open_count = int(cur.fetchone()['open_count'])
            badge, badge_args = order_company_badge(cur, profile)
            # Sort the ordinary queue before pagination; review ordering is unchanged.
            due_order = '' if approvals_only else 'o.due_date ASC NULLS LAST, '
            cur.execute('SELECT o.*, EXISTS(SELECT 1 FROM saas_hot_order_deal_links l '
                        'WHERE l.tenant_id=o.tenant_id AND l.order_id=o.id) AS has_deal, '
                        '(SELECT m.display_name FROM saas_tenant_members m '
                        'WHERE m.tenant_id=o.tenant_id AND m.telegram_id=COALESCE(o.responsible_id,o.claimed_by)) '
                        f'AS responsible_name, priority.companies AS new_companies FROM saas_hot_orders o {badge} WHERE ' + where +
                        f' ORDER BY {due_order}{order} o.created_at DESC,o.id DESC LIMIT %s OFFSET %s', [*badge_args,*values,limit,offset])
            rows = cur.fetchall()
    return {'orders':[public_row(row, policy) for row in rows], 'total':total, 'open_count':open_count, 'limit':limit, 'offset':offset}


def delete_order(profile: dict, order_id: str) -> dict:
    from tenant_scoped_access_store import read_access_profile

    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh = read_access_profile(cur, tenant, actor, lock=True)
            if not fresh:
                raise TenantHotOrderError('Sifarişi silmək üçün icazəniz yoxdur.', 403)
            authorize(fresh, 'delete')
            cur.execute('''SELECT archived_at FROM saas_hot_orders
                WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE''', (tenant,order_id))
            row = cur.fetchone()
            if not row:
                raise TenantHotOrderError('Sifariş tapılmadı.', 404)
            if row['archived_at'] is None:
                # Bump the version to retire notices from before the deletion.
                cur.execute('''UPDATE saas_hot_orders SET archived_at=clock_timestamp(),updated_at=clock_timestamp()
                    WHERE tenant_id=%s::uuid AND id=%s::uuid''',(tenant,order_id))
                audit(cur, fresh, order_id, 'delete')
        conn.commit()
    return {'id':order_id,'deleted':True}


def reopen_order(profile, data):
    from tenant_scoped_access_store import read_access_profile
    from tenant_order_deal_links import current

    ident = identity(data.get('order_id'))
    version = data.get('expected_updated_at')
    if not isinstance(version,str) or not 1<=len(version)<=64:
        raise TenantHotOrderError('Sifarişin versiyası düzgün deyil.')
    tenant = str(profile['tenant_id'])
    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy = current(cur, profile, action='update')
            cur.execute('SELECT * FROM saas_hot_orders WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE', (tenant,ident))
            row = cur.fetchone()
            if not row or not policy.owns_tenant(row):
                raise TenantHotOrderError('Sifariş tapılmadı.', 404)
            if not policy.can_reopen(row) or public_row(row)['updated_at'] != version:
                raise TenantHotOrderError('Sifariş dəyişib. Səhifəni yeniləyin.', 409)
            executor = row.get('claimed_by') or row.get('responsible_id') or int(fresh['telegram_id'])
            if str(executor) != str(fresh['telegram_id']):
                prior = read_access_profile(cur, tenant, executor, lock=True)
                if not prior or not HotOrderPolicy(TenantPolicy(prior)).allowed('update'):
                    raise TenantHotOrderError('İcraçı əlçatan deyil.',409)
            cur.execute("""UPDATE saas_hot_orders SET status='claimed',claimed_by=%s,responsible_id=%s,
                claimed_at=clock_timestamp(),updated_at=clock_timestamp()
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND status='cancelled' RETURNING *""",
                (executor,executor,tenant,ident))
            changed = cur.fetchone()
            audit(cur,fresh,ident,'reopen',{'from_status':'cancelled','to_status':'claimed','executor_id':executor})
        conn.commit()
    return public_row(changed,policy)


def change_order(profile: dict, *, order_id: str, action: str) -> dict:
    if action not in {'claim','release','cancel','delete'}:
        raise TenantHotOrderError('Əməliyyat düzgün deyil.')
    order_id = identity(order_id)
    if action == 'delete':
        return delete_order(profile, order_id)
    tenant, user = str(profile['tenant_id']), int(profile['telegram_id'])
    from tenant_order_deal_links import current

    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy = current(cur, profile, action='update')
            # Serializes claims. A second employee sees the committed status,
            # not a stale pre-check. All checks/writes remain in this tenant.
            cur.execute('SELECT * FROM saas_hot_orders WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE', (tenant,order_id))
            row = cur.fetchone()
            if not row or not policy.owns_tenant(row):
                raise TenantHotOrderError('Sifariş tapılmadı.', 404)
            if action == 'claim' and row['status'] == 'claimed' and row['claimed_by'] == user:
                return public_row(row, policy)
            if action == 'claim':
                permitted = policy.can_claim(row)
                target, claimant = 'claimed', user
            elif action == 'release':
                permitted = policy.can_release(row)
                target, claimant = 'open', None
            else:
                permitted = policy.can_cancel(row)
                target, claimant = 'cancelled', None
            if not permitted:
                raise TenantHotOrderError('Sifariş dəyişib və ya əməliyyat üçün icazəniz yoxdur.', 409)
            cur.execute('''UPDATE saas_hot_orders SET status=%s,claimed_by=%s,
                responsible_id=CASE WHEN %s='claimed' THEN COALESCE(responsible_id,%s) ELSE responsible_id END,
                claimed_at=CASE WHEN %s='claimed' THEN now() ELSE NULL END,updated_at=now()
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND status=%s RETURNING *''',
                (target,claimant,target,claimant,target,tenant,order_id,row['status']))
            result = cur.fetchone()
            if not result:
                raise TenantHotOrderError('Sifariş artıq dəyişib.', 409)
            audit(cur, fresh, order_id, action)
        conn.commit()
    return public_row(result, policy)
