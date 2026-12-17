"""Company prerequisite for an explicit human Create from a dialogue."""
from tenant_linear_policy import TenantLinearError
from tenant_beinsystems_operator_access import is_operator_workspace

COMPANY_REQUIRED = 'support_dialog_company_required'


def require_active(cur, tenant, policy, route):
    # Same resolver and membership/choice locks as the existing dialog panel.
    # Preserve a unique implicit active company and an explicit choice among
    # multiple companies. A list badge or contact's company is not enough.
    from tenant_dialog_company_set import read_set
    from tenant_beinsystems_operator import OperatorError
    try:
        current = read_set(cur, tenant, route, policy=policy)
    except OperatorError as error:
        if error.status != 409:
            raise
        raise TenantLinearError(COMPANY_REQUIRED, 409) from None
    if current.active:
        company = current.active.company
        if company.account:
            # This can be a verified Operator account, not a local company id.
            return True
        cur.execute("""SELECT 1 FROM saas_crm_native_companies
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL FOR SHARE""",
                    (tenant, company.id))
        if cur.fetchone():
            return True
    if route[0] != 'tiktok' or current.companies:
        raise TenantLinearError(COMPANY_REQUIRED, 409)
    return False


def require_connect(cur, tenant, policy, route):
    # Outside the designated workspace the existing PWA has no company selector.
    if is_operator_workspace(tenant):
        require_active(cur, tenant, policy, route)


def require_external(cur, tenant, actor_profile, proof, route_id):
    if not is_operator_workspace(tenant):
        return
    if proof['provider'] == 'tiktok':
        from tenant_policy import TenantPolicy
        if require_active(cur, tenant, TenantPolicy(actor_profile),
                          ('tiktok', 0, proof['channel_id'], proof['conversation_id'])):
            return
    # External document panels do not have a separate active choice. The
    # single live company directly linked to this exact revision is sufficient;
    # multiple live companies require an unambiguous route binding.
    cur.execute("""SELECT c.id FROM saas_external_dialog_documents d
       JOIN saas_crm_native_companies c ON c.tenant_id=d.tenant_id AND c.id=d.id
       WHERE d.tenant_id=%s::uuid AND d.route_id=%s::uuid AND d.kind='company'
         AND c.archived_at IS NULL ORDER BY c.id LIMIT 2 FOR SHARE OF c""",
                (tenant, route_id))
    if len(cur.fetchall()) != 1:
        raise TenantLinearError(COMPANY_REQUIRED, 409)
