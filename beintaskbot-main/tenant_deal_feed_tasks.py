"""CRM-local task linked to a proven deal. Never calls the Kommo API."""
import re

from tenant_crm_native_access import CRMAccessError
from tenant_policy import TenantPolicy, positive_id


def kommo_target(cur, profile, ident, *, binding=None):
    from tenant_crm_relation_identity import current_binding
    from tenant_kommo_local_deal import locked_snapshot, project
    from tenant_task_flow import TaskFlowError
    ident = str(ident)
    if not re.fullmatch(r'[1-9][0-9]{0,18}', ident) or int(ident) >= 2**63:
        raise ValueError('invalid deal id')
    tenant = profile['tenant_id']
    binding = binding or current_binding(cur, tenant, lock=False)
    policy = TenantPolicy(profile)
    if not binding or not policy.kommo_access() or policy.action_scope('deals','view') not in (None,'all'):
        raise CRMAccessError('deal_unavailable',404)
    try:
        row, proof, overlay = locked_snapshot(cur,binding,int(ident))
    except TaskFlowError as error:
        raise CRMAccessError('deal_unavailable',error.status) from error
    effective = project(row,overlay,proof)
    if not (policy.can_read_kommo_chat(row) and policy.can_read_kommo_chat(effective)):
        raise CRMAccessError('deal_unavailable',404)
    return binding, effective, (overlay or {}).get('deal_fields') or {}


def kommo_origin(binding, ident):
    return {'kind':'kommo_deal','id':str(ident),'account_id':binding.account_id,
            'connection_generation':binding.connection_generation}


def resolve_kommo(cur, tenant, company, actor, ident):
    from tenant_crm_native_tasks import _profiles, NativeTaskAccessError
    profiles = _profiles(cur,tenant,company,[actor],lock=True)
    profile = profiles.get(actor) or {}
    if not profile.get('active'):
        raise NativeTaskAccessError('task_access_revoked')
    binding, row, fields = kommo_target(cur,profile,ident)
    responsible = positive_id(fields.get('responsible_id'))
    if not responsible:
        raw = row['raw']
        external = positive_id(raw.get('responsible_user_id')) or positive_id(raw.get('created_by'))
        matches = [member_id for member_id,m in _profiles(cur,tenant,company).items()
                   if external and m.get('active') and TenantPolicy(m).kommo_user_id()==external]
        if len(matches)==1:
            responsible=matches[0]
    if not responsible:
        raise NativeTaskAccessError('deal_assignee_unavailable',409)
    context={'contact_id':None,'company_id':None,'channel_id':None,'conversation_id':'','operator_company_ref':None}
    if contact := fields.get('contact_id'):
        cur.execute("""SELECT c.id,c.company_id FROM saas_crm_native_contacts c
          WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL FOR SHARE OF c""",(tenant,contact))
        saved=cur.fetchone()
        if not saved:
            raise NativeTaskAccessError('task_contact_unavailable',409)
        context.update(contact_id=saved['id'],company_id=saved['company_id'])
    return kommo_origin(binding,ident), responsible, context
