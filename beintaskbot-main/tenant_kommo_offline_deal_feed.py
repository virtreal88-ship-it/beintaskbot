"""Exact read boundary for CRM-only staff activity on proven offline Kommo deals."""
import re

from tenant_crm_native_access import CRMAccessError
from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import kommo_connected
from tenant_deal_feed_tasks import kommo_target
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import enabled
from tenant_kommo_native_placement import ready
from tenant_member_access import page_capabilities
from tenant_policy import TenantPolicy


def offline_target(cur, profile, lead_id):
    tenant = str(profile['tenant_id'])
    ident = str(lead_id)
    if not re.fullmatch(r'[1-9][0-9]{0,18}', ident) or int(ident) >= 2**63:
        raise CRMAccessError('deal_unavailable', 404)
    if (not TenantPolicy(profile).allows_action('deals', 'view') or not page_capabilities(profile).get('deals')
            or not enabled(tenant) or kommo_connected(cur, tenant) or not ready(cur)):
        raise CRMAccessError('deal_unavailable', 404)
    cur.execute("""SELECT account_id,connection_generation FROM saas_crm_board_provenance
      WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=%s""", (tenant, int(ident)))
    provenance = cur.fetchone()
    if not provenance:
        raise CRMAccessError('deal_unavailable', 404)
    binding = ProviderBinding(tenant, 'kommo', provenance['account_id'], provenance['connection_generation'])
    # Reuse source-revision/raw proof and exact original/effective deal ACL checks.
    return kommo_target(cur, profile, ident, binding=binding)


def revision(binding, lead_id):
    return digest(['offline-deal-feed', binding.tenant_id, binding.account_id,
                   binding.connection_generation, str(lead_id)])
