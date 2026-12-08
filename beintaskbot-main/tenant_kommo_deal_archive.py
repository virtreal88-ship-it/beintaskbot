"""Soft-archive a verified Kommo deal solely in this CRM while disconnected."""
from tenant_crm_native_access import CRMAccessError, current_access
from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import audit, enabled
from tenant_kommo_native_placement import ready, normalize, native_placement, revision, can_archive_offline
from tenant_scoped_access_store import owned_resource_metadata
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy

def archive(tenant, actor, data):
    if not isinstance(data,dict) or set(data)!={'lead_id','revision'}:
        raise ValueError('invalid_archive')
    ident,_,_,expected=normalize({**data, 'pipeline_id':'archive','stage_id':'archive'})
    if actor is None or not enabled(tenant):
        raise CRMAccessError()
    with _connect() as conn,conn.cursor() as cur:
        current_binding(cur,tenant)
        if kommo_connected(cur,tenant):
            raise CRMAccessError('archive_requires_disconnected_kommo',409)
        profile=current_access(cur,tenant,actor,'deals','delete')
        cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s::uuid AND status='active' FOR SHARE",(tenant,))
        tenant_row=cur.fetchone()
        if (not tenant_row or (profile.get('role')=='owner' and tenant_row['owner_telegram_id']!=actor)
                or not TenantPolicy(profile).kommo_access()):
            raise CRMAccessError()
        if not ready(cur):
            raise CRMAccessError('archive_temporarily_unavailable',503)
        cur.execute("""SELECT tenant_id,kommo_lead_id,pipeline_id,status_id,raw,deleted_at,crm_archived_account
            FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s FOR UPDATE""",(tenant,ident))
        source=cur.fetchone()
        if not source or not isinstance(source['raw'],dict) or source['raw'].get('source')=='connect' or not TenantPolicy(profile).can_access_kommo_deal(source):
            raise CRMAccessError('archive_deal_unavailable',404)
        cur.execute("""SELECT account_id,connection_generation,source_revision,raw_digest
            FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid AND resource='leads'
            AND external_id=%s FOR SHARE""",(tenant,ident))
        proof=cur.fetchone()
        if not proof or proof['raw_digest']!=digest(source['raw']):
            raise CRMAccessError('archive_source_unverified',409)
        binding=ProviderBinding(str(tenant),'kommo',proof['account_id'],proof['connection_generation'])
        cur.execute("""SELECT value FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid AND resource='leads'
            AND external_id=%s AND account_id=%s AND connection_generation=%s FOR SHARE""",
            (tenant,ident,binding.account_id,binding.connection_generation))
        overlay=(cur.fetchone() or {}).get('value') or {}
        placement=native_placement(overlay)
        effective={**source,**({key:overlay.get(key) for key in ('pipeline_id','status_id')} if overlay.get('revision') else {})}
        from tenant_policy import positive_id
        responsible=positive_id((overlay.get('deal_fields') or {}).get('responsible_id')) or None
        resource=owned_resource_metadata(cur,tenant,{**source,'access_responsible_id':responsible},lock=True)
        if not can_archive_offline(profile,source,effective,resource):
            raise CRMAccessError()
        if revision(proof['source_revision'],placement)!=expected:
            raise CRMAccessError('archive_deal_changed',409)
        if source['deleted_at'] and source['crm_archived_account']!=binding.account_id:
            raise CRMAccessError('archive_deal_unavailable',404)
        if not source['deleted_at']:
            cur.execute("""UPDATE saas_crm_deals SET deleted_at=now(),crm_archived_account=%s
                WHERE tenant_id=%s::uuid AND kommo_lead_id=%s""",(binding.account_id,tenant,ident))
            audit(cur,binding,actor,'kommo_deal_archived_in_crm','kommo_lead',ident,
                  {'account_id':binding.account_id,'connection_generation':binding.connection_generation})
        conn.commit()
    return {'lead_id':str(ident),'archived':True}
