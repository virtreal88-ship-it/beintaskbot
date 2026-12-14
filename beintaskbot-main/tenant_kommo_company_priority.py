"""Project local company priority on proven Kommo snapshots and identities."""
from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_deal_dialog_candidates import allowed_kommo
from tenant_kommo_board_provenance import digest
from tenant_new_company_priority import company_payload, settings, window_sql
from tenant_policy import TenantPolicy


_COMPANY_IDS = (
    "raw->>'company_id'", "raw#>>'{_embedded,company,id}'",
    "raw#>>'{_embedded,companies,0,id}'",
)


def _company_id(raw):
    embedded = raw.get('_embedded')
    embedded = embedded if isinstance(embedded, dict) else {}
    company = embedded.get('company')
    companies = embedded.get('companies', [])
    if not isinstance(companies, list) or any(not isinstance(item, dict) for item in companies):
        return None
    identifiers = [raw.get('company_id'), company.get('id') if isinstance(company, dict) else None]
    identifiers.extend(item.get('id') for item in companies)
    ids = {str(value) for value in identifiers if value not in (None, '', 0, '0')}
    return next(iter(ids)) if len(ids) == 1 else None


def _stable_origin(cur, tenant, binding):
    return (current_binding(cur, tenant, lock=False) == binding
            and (binding is not None or not kommo_connected(cur, tenant)))


def deal_badges(cur, profile, *, lead_ids=None, expected_origins=None):
    cfg = settings(profile)
    if not cfg['enabled'] or (lead_ids is not None and not lead_ids):
        return {}
    tenant = profile['tenant_id']
    policy = TenantPolicy(profile)
    if not policy.kommo_access():
        return {}
    binding = current_binding(cur, tenant, lock=False)
    if not binding and kommo_connected(cur, tenant):
        return {}
    from tenant_crm_native_access import related_scope_sql
    scope, scope_args = related_scope_sql(profile, 'companies', 'c')
    scope_filters, params = [], []
    if binding:
        scope_filters.append('p.account_id=%s AND p.connection_generation=%s')
        params.extend([binding.account_id, binding.connection_generation])
    if lead_ids is not None:
        scope_filters.append('d.kommo_lead_id=ANY(%s::bigint[])')
        params.append(list(lead_ids))
    filters = ' AND '.join(scope_filters) or 'TRUE'
    explicit_ids = ', '.join('d.' + expr for expr in _COMPANY_IDS)
    days = cfg['days']
    # The saved row's origin selects the mapping even when disconnected.
    # A reapplied lead ID on a different account cannot borrow that mapping.
    cur.execute(f"""SELECT d.tenant_id,d.kommo_lead_id,d.pipeline_id,d.status_id,d.raw,
        p.account_id AS proof_account,p.connection_generation AS proof_generation,
        p.raw_digest,i.external_id AS mapped_company,{company_payload('c', days)} AS badge
      FROM saas_crm_deals d
      JOIN saas_crm_board_provenance p ON p.tenant_id=d.tenant_id
        AND p.resource='leads' AND p.external_id=d.kommo_lead_id
      JOIN saas_crm_relation_identities i ON i.tenant_id=d.tenant_id
        AND i.provider='kommo' AND i.entity_type='company'
        AND i.account_id=p.account_id AND i.connection_generation=p.connection_generation
        AND i.external_id=ANY(ARRAY[{explicit_ids}])
      JOIN saas_crm_native_companies c ON c.tenant_id=i.tenant_id AND c.id=i.internal_id
      WHERE d.tenant_id=%s::uuid AND d.deleted_at IS NULL AND c.archived_at IS NULL
        AND ({scope}) AND ({window_sql('c', days)}) AND ({filters})""", (tenant, *scope_args, *params))
    result = {}
    for row in cur.fetchall():
        ident = str(row['kommo_lead_id'])
        if expected_origins is not None and expected_origins.get(ident) != (row['proof_account'], row['proof_generation']):
            continue
        raw = row['raw']
        if (isinstance(raw, dict) and _company_id(raw) == row['mapped_company']
                and row['raw_digest'] == digest(raw) and allowed_kommo(policy, row)):
            result[ident] = [row['badge']]
    return result if result and _stable_origin(cur, tenant, binding) else {}


def task_badges(cur, profile, binding, *, task_id=None):
    if not settings(profile)['enabled']:
        return {}
    tenant = profile['tenant_id']
    badge_by_deal = deal_badges(cur, profile)
    if not badge_by_deal or not _stable_origin(cur, tenant, binding):
        return {}
    # An explicit task company takes precedence over the linked lead.
    cur.execute("""SELECT t.kommo_task_id,t.kommo_lead_id,t.raw,p.raw_digest
      FROM saas_crm_tasks t
      JOIN saas_crm_board_provenance p ON p.tenant_id=t.tenant_id
        AND p.resource='tasks' AND p.external_id=t.kommo_task_id
      JOIN saas_crm_board_provenance lead ON lead.tenant_id=t.tenant_id
        AND lead.resource='leads' AND lead.external_id=t.kommo_lead_id
        AND lead.account_id=p.account_id AND lead.connection_generation=p.connection_generation
      WHERE t.tenant_id=%s::uuid AND t.kommo_lead_id=ANY(%s::bigint[])
        AND (%s::bigint IS NULL OR t.kommo_task_id=%s::bigint)
        AND NOT EXISTS (SELECT 1 FROM saas_operator_kommo_task_accounts company
          WHERE company.tenant_id=t.tenant_id AND company.kommo_task_id=t.kommo_task_id
            AND company.account_id=p.account_id AND company.connection_generation=p.connection_generation
            AND company.company_ref->>'account' IS NOT NULL)
      """, (tenant, list(map(int, badge_by_deal)), task_id, task_id))
    result = {str(row['kommo_task_id']): badge_by_deal[str(row['kommo_lead_id'])]
              for row in cur.fetchall() if isinstance(row['raw'], dict) and row['raw_digest'] == digest(row['raw'])}
    return result if result and _stable_origin(cur, tenant, binding) else {}
