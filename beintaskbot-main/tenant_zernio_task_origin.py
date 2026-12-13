"""Generation-bound native CRM tasks for Zernio TikTok Direct.

All admission is local and uses the existing current source/roster/work locks.
A browser origin is an address, not an authorization or provider receipt.
"""
import os
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _id
from tenant_zernio_direct_fresh_guard import _latest
from tenant_zernio_direct_work import enabled as direct_work_enabled
from tenant_zernio_staff_access import principal, route_work, work_enabled, _writable
from tenant_zernio_webhook import configured_receiver


def matches(origin):
    return (isinstance(origin, dict) and origin.get('kind')=='dialog'
            and origin.get('provider')=='tiktok' and 'source_revision' in origin)


def reserved_source(profile, origin, env=None):
    if not isinstance(origin, dict) or origin.get('provider')!='tiktok':
        return False
    scope = configured_receiver(os.environ if env is None else env)
    return bool(scope and scope.tenant_id==str(profile.get('tenant_id'))
                and scope.source_id==origin.get('channel_id'))


def _unavailable():
    raise TenantLinearError('task_origin_unavailable', 404)


def authorize(cur, profile, origin, *, write=False, internal_comment=False, env=None):
    """Authorize the exact live source and work scope inside the CRM transaction."""
    env = os.environ if env is None else env
    scope = configured_receiver(env)
    if (not matches(origin) or scope is None or not direct_work_enabled(env)
            or (str(profile.get('tenant_id')),origin.get('channel_id'))!=scope.scope[:2]):
        _unavailable()
    thread = _id(origin['conversation_id'])
    subject = principal(cur, profile, scope.source_id, scope.account_id,
                        scope.incarnation, receiver=scope)
    if not subject.owner and env.get('ZERNIO_TIKTOK_STAFF_READ_ENABLED')!='1':
        _unavailable()
    row = route_work(cur, subject, thread, expected_revision=origin['source_revision'])
    if not row:
        _unavailable()
    owns_episode = row['operator_id'] == subject.actor
    eligible = row['state'] == 'accepted' and owns_episode
    if internal_comment and row['state'] == 'closed':
        eligible = subject.owner or owns_episode
    can_write = eligible and _writable(subject) and (subject.owner or work_enabled(env))
    if write and not can_write:
        _unavailable()
    observed = _latest(cur,scope,thread)
    if not observed or observed['platform_message_id']!=row['last_inbound_id']:
        _unavailable()
    result = {'provider':'tiktok','lead_id':0,'channel_id':scope.source_id,
              'conversation_id':thread,'peer_id':observed['participant_id'],
              'source_revision':subject.revision(thread),'confirmed_phone':''}
    if internal_comment:
        result['can_comment'] = can_write
    elif write:
        from tenant_zernio_company import enabled as company_enabled, scoped_route
        if company_enabled(env):
            result['company_route'] = scoped_route(scope,thread)
    return result


def inherit_company(cur, tenant, actor, proof, context):
    """Use exactly the active choice on this proven generation-scoped route."""
    route = proof.get('company_route')
    if route is None:
        return context
    from tenant_crm_native_access import locked_resource
    from tenant_dialog_company_binding import feature_for
    from tenant_dialog_company_set import read_set
    from tenant_native_task_context import current_operator_company
    from tenant_scoped_access_store import read_access_profile

    current = read_access_profile(cur, tenant, actor, lock=True)
    if not current:
        _unavailable()
    if not feature_for(current):
        return context
    # The shared selection lock spans the insert. Selection/unlink needs the
    # same lock exclusively, so we can't inherit a different company midway.
    # Resolve the stored choice before filtering. Otherwise a hidden active
    # company could leave one visible member and silently switch the task.
    selected = read_set(cur, tenant, route)
    active = selected.active.company if selected.active else None
    if not active:
        return context
    if active.account:
        # Same contract as native dialog tasks: validate the current Operator
        # generation and don't turn a provider identity into a CRM foreign key.
        context['operator_company_ref'] = current_operator_company(cur,tenant,current,{
            'account':active.account, 'generation':active.generation, 'instance_id':active.instance,
        })
    else:
        # The chooser may display shared memberships. Linking to a native
        # record still requires the actor's ordinary company read permission.
        company = locked_resource(cur,current,'companies','view',
                                  'saas_crm_native_companies',tenant,active.id)
        if company:
            context['company_id'] = company['id']
    return context
