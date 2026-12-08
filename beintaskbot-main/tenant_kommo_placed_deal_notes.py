"""Account- and actor-scoped proof for notes from locally moved Kommo deals."""
from dataclasses import dataclass

from tenant_crm_native_access import CRMAccessError
from tenant_crm_relation_contract import ProviderBinding
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import enabled
from tenant_kommo_native_placement import native_placement, ready, NATIVE_PIPELINE


MAX_MOVED_DEALS = 2000


@dataclass(frozen=True)
class MovedDealProof:
    historical_binding: ProviderBinding
    source_revision: str
    pipeline_id: str
    stage_id: str
    placement_revision: str


def proven_moved_leads(cur, live_binding, actor, *, lead_ids=None, lock=False):
    """Return source/placement proofs only; never return or fetch note bodies.

    Caller owns the transaction and must independently confirm the live binding.
    A historical generation is eligible only while its exact current cached
    proof, raw digest, audited owner placement and active internal stage match.
    """
    if (not isinstance(live_binding, ProviderBinding) or live_binding.provider != 'kommo'
            or type(actor) is not int or actor <= 0 or not enabled(live_binding.tenant_id)
            or not ready(cur)):
        raise CRMAccessError('moved_notes_unavailable', 409)
    filter_ids = list(dict.fromkeys(lead_ids)) if lead_ids is not None else None
    if filter_ids is not None and (len(filter_ids)>MAX_MOVED_DEALS
            or any(type(i) is not int or not 1<=i<2**63 for i in filter_ids)):
        raise ValueError('Invalid moved deal allowlist')
    if filter_ids == []:
        return {}
    tenant, account = live_binding.tenant_id, live_binding.account_id
    params=[tenant,actor,actor,account]
    selection=''
    if filter_ids is not None:
        selection=' AND l.external_id=ANY(%s::bigint[])'
        params.append(filter_ids)
    params.append(MAX_MOVED_DEALS+1)
    locks=' FOR UPDATE OF d,l FOR SHARE OF b,p,s,t,m' if lock else ''
    cur.execute(f"""SELECT l.external_id,l.connection_generation,l.value->'native_placement' AS placement,
                  b.source_revision,b.raw_digest,d.raw
        FROM saas_tenants t
        JOIN saas_tenant_members m ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
                              AND m.role='owner' AND m.active
        JOIN saas_crm_kommo_local_state l ON l.tenant_id=t.id AND l.resource='leads'
        JOIN saas_tenant_pipelines p ON p.tenant_id=t.id AND p.active AND {NATIVE_PIPELINE}
             AND p.pipeline_id=l.value->'native_placement'->>'pipeline_id'
        JOIN saas_tenant_pipeline_stages s ON s.tenant_id=p.tenant_id AND s.pipeline_id=p.pipeline_id
             AND s.stage_id=l.value->'native_placement'->>'stage_id'
        JOIN saas_crm_board_provenance b ON b.tenant_id=l.tenant_id AND b.resource=l.resource
             AND b.external_id=l.external_id AND b.account_id=l.account_id
             AND b.connection_generation=l.connection_generation
        JOIN saas_crm_deals d ON d.tenant_id=l.tenant_id AND d.kommo_lead_id=l.external_id
             AND d.deleted_at IS NULL
        WHERE t.id=%s::uuid AND t.status='active' AND t.owner_telegram_id=%s AND m.telegram_id=%s
          AND l.account_id=%s AND LOWER(TRIM(s.name)) NOT IN ('неразобранное','unsorted')
          AND EXISTS(SELECT 1 FROM saas_tenant_audit_events a
            WHERE a.tenant_id=l.tenant_id AND a.actor_telegram_id=t.owner_telegram_id
              AND a.action='kommo_deal_native_placement' AND a.entity_type='kommo_lead'
              AND a.entity_id=l.external_id::text AND a.payload->>'account_id'=l.account_id
              AND a.payload->>'connection_generation'=l.connection_generation
              AND a.payload->'to'->>'pipeline_id'=p.pipeline_id AND a.payload->'to'->>'stage_id'=s.stage_id)
          {selection} ORDER BY l.external_id LIMIT %s{locks}""",params)
    rows=cur.fetchall()
    if len(rows)>MAX_MOVED_DEALS:
        raise CRMAccessError('moved_notes_scope_too_large', 409)
    proven={}
    for row in rows:
        raw=row['raw']
        item=native_placement({'native_placement':row['placement']})
        if (not item or not isinstance(raw,dict) or raw.get('source')=='connect'
                or digest(raw)!=row['raw_digest']):
            continue
        binding=ProviderBinding(tenant,'kommo',account,row['connection_generation'])
        proven[row['external_id']]=MovedDealProof(binding,row['source_revision'],
            item['pipeline_id'],item['stage_id'],item['revision'])
    return proven
