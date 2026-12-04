import os
from uuid import UUID

from tenant_policy import TenantPolicy
from tenant_linear_policy import TenantLinearError


def source_for(tenant):
    if os.getenv('INSTAGRAM_INBOX_ENABLED') != '1' or not tenant or str(tenant) != os.getenv('INSTAGRAM_TENANT_ID'):
        return None
    try:
        return str(UUID(os.environ['INSTAGRAM_SOURCE_ID']))
    except (ValueError,KeyError):
        return None


def card(profile):
    source = source_for(profile.get('tenant_id'))
    if not source:
        return None
    policy = TenantPolicy(profile).policies.get('instagram_dialog_source_'+source) or {}
    return {'provider':'instagram','name':'Instagram','source_id':source,'active':True,
            'employee_ids':policy.get('employee_ids',[]),'revision':policy.get('revision',0),
            'assigned_direct_replies':policy.get('assigned_direct_replies') is True}


def allowed(profile, action='view'):
    if not profile or profile.get('active') is not True or profile.get('tenant_status','active') != 'active':
        return False
    row = card(profile)
    if not row:
        return False
    if profile.get('role') == 'owner':
        return True
    permissions = TenantPolicy(profile)
    if int(profile['telegram_id']) not in row['employee_ids'] or not permissions.allows_action('dialogs','view'):
        return False
    if action=='direct_text':
        if permissions.allows_action('dialogs','update'):
            return True
        from tenant_member_access import page_capabilities
        return row['assigned_direct_replies'] and page_capabilities(profile)['dialogs']
    return permissions.allows_action('dialogs',action)


def set_members(cur,tenant,actor,source,ids,expected,*,assigned_direct_replies=None):
    if source != source_for(tenant):
        raise TenantLinearError('instagram_source_unavailable',404)
    from tenant_tiktok_source import save_external_source_members
    return save_external_source_members(cur,tenant,actor,'instagram_dialog_source_'+source,ids,expected,
        boolean_options={'assigned_direct_replies':assigned_direct_replies})


def agent_channel(cur,tenant,actor):
    """Return the configured Direct source only to staff who may work on it."""
    from tenant_scoped_access_store import read_access_profile
    source=source_for(tenant)
    if source and allowed(read_access_profile(cur,tenant,actor,lock=True),'update'):
        return source
    return None
