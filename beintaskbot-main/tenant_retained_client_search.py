"""Search current CRM links on cached Kommo rows without provider traffic."""
from tenant_crm_native_access import scoped_sql
from tenant_crm_queries import search_predicate
from tenant_crm_relation_identity import ProviderBinding, current_binding, kommo_connected
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import enabled
from tenant_policy import TenantPolicy


def _mode(cur, tenant):
    if not enabled(tenant):
        return None, False
    from tenant_kommo_task_offline import _ready
    if not _ready(cur):
        return None, False
    binding = current_binding(cur, tenant, lock=False)
    return binding, not binding and not kommo_connected(cur, tenant)


def _proof(tenant, resource, row, binding):
    raw = row['raw']
    ident = str(row['external_id'])
    if not isinstance(raw, dict) or raw.get('source') == 'connect' or str(raw.get('id')) != ident:
        return None
    try:
        origin = ProviderBinding(str(tenant), 'kommo', row['account_id'], row['connection_generation'])
    except ValueError:
        return None
    if binding and binding != origin:
        return None
    raw_digest = digest(raw)
    if (raw_digest != row['raw_digest'] or row['source_revision'] != digest({
        'binding': vars(origin), 'resource': resource, 'id': ident, 'raw': raw_digest,
    })):
        return None
    return origin


def _contact_where(profile, search):
    scoped, args = scoped_sql(profile, 'customers', 'view', 'c')
    match, terms = search_predicate(search, ('c.display_name', 'c.phone'), ('c.phone',))
    return f"c.archived_at IS NULL AND ({scoped}) AND {match}", [*args, *terms]


def deals(cur, profile, search, *, lead_id=None):
    tenant = profile['tenant_id']
    policy = TenantPolicy(profile)
    if not policy.kommo_access() or not policy.allows_action('deals', 'view'):
        return []
    binding, detached = _mode(cur, tenant)
    if not binding and not detached:
        return []
    contact, args = _contact_where(profile, search)
    cur.execute(f"""SELECT d.*, p.external_id,p.account_id,p.connection_generation,
        p.raw_digest,p.source_revision,l.value AS overlay
        FROM saas_crm_deals d
        JOIN saas_crm_board_provenance p ON p.tenant_id=d.tenant_id
          AND p.resource='leads' AND p.external_id=d.kommo_lead_id
        JOIN saas_crm_kommo_local_state l ON (l.tenant_id,l.resource,l.external_id,l.account_id,l.connection_generation)
          = (p.tenant_id,p.resource,p.external_id,p.account_id,p.connection_generation)
        JOIN saas_crm_native_contacts c ON c.tenant_id=p.tenant_id
          AND c.id::text=l.value->'deal_fields'->>'contact_id'
        WHERE d.tenant_id=%s::uuid AND d.deleted_at IS NULL AND {contact}
          {"AND d.kommo_lead_id=%s" if lead_id is not None else ""}""",
        [tenant, *args, *([lead_id] if lead_id is not None else [])])
    from tenant_kommo_local_deal import project
    from tenant_kommo_deal_customer import _retained_contact_account
    seen, result = {}, []
    for row in cur.fetchall():
        origin = _proof(tenant, 'leads', row, binding)
        if not origin or not isinstance(row['overlay'], dict):
            continue
        if detached:
            if origin not in seen:
                seen[origin] = _retained_contact_account(cur, origin)
            if not seen[origin]:
                continue
        if (policy.can_read_kommo_chat(row)
                and policy.can_read_kommo_chat(project(row, row['overlay'], row['source_revision']))):
            result.append(row['external_id'])
    return result


def tasks(cur, profile, search):
    tenant = profile['tenant_id']
    binding, detached = _mode(cur, tenant)
    if not binding and not detached:
        return []
    from tenant_kommo_task_offline import _task_scope
    if detached and not _task_scope(TenantPolicy(profile), 'view', tenant):
        return []
    cur.execute("SELECT to_regclass('saas_crm_task_customer_overrides') IS NOT NULL AS ready")
    if not cur.fetchone()['ready']:
        return []
    contact, args = _contact_where(profile, search)
    # Only explicit selections or later links on the original deal are candidates.
    # A current explicit blank/unreadable link suppresses inherited matching.
    cur.execute(f"""SELECT t.kommo_task_id,t.kommo_lead_id,t.raw,p.external_id,
        p.account_id,p.connection_generation,p.raw_digest,p.source_revision,
        o.contact_selected,c.id::text AS matching_contact
        FROM saas_crm_tasks t
        JOIN saas_crm_board_provenance p ON p.tenant_id=t.tenant_id
          AND p.resource='tasks' AND p.external_id=t.kommo_task_id
        LEFT JOIN saas_crm_task_customer_overrides o ON o.tenant_id=t.tenant_id
          AND o.source='kommo' AND o.task_ref=t.kommo_task_id::text
          AND o.account_id=p.account_id AND o.connection_generation=p.connection_generation
        LEFT JOIN saas_crm_kommo_local_state l ON %s AND l.tenant_id=t.tenant_id
          AND l.resource='leads' AND l.external_id=t.kommo_lead_id
          AND l.account_id=p.account_id AND l.connection_generation=p.connection_generation
          AND NOT coalesce(o.contact_selected,FALSE)
        JOIN saas_crm_native_contacts c ON c.tenant_id=t.tenant_id AND c.id::text=(
          CASE WHEN o.contact_selected THEN o.linked_contact_id::text
               ELSE l.value->'deal_fields'->>'contact_id' END)
        WHERE t.tenant_id=%s::uuid AND {contact}""", [detached, tenant, *args])
    rows = cur.fetchall()
    from tenant_retained_task_customer import origins, source_domains
    domains = source_domains(cur, tenant) if detached and rows else set()
    result, inherited, retained, raw = [], [], {}, {}
    for row in rows:
        origin = _proof(tenant, 'tasks', row, binding)
        if not origin or (domains and domains != {origin.account_id}):
            continue
        if row['contact_selected']:
            result.append(row['external_id'])
        elif detached:
            ident = str(row['external_id'])
            retained[ident] = (origin, row['source_revision'], {}, False)
            raw[ident] = row['raw']
            inherited.append({**row, 'id': ident})
    if inherited:
        from tenant_task_flow import _task_customers
        _task_customers(cur, profile, 'kommo', inherited)
        effective = origins(cur, profile, inherited, retained, raw, {})
        result.extend(row['external_id'] for row in inherited
                      if effective.get(row['id']) == row['matching_contact'])
    return result
