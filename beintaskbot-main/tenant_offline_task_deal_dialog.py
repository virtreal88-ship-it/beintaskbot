"""Offline task → exact current deal → stored dialogue; no provider dispatch."""

from tenant_kommo_board_provenance import digest
from tenant_linear_policy import TenantLinearError
from tenant_policy import positive_id


def _current_deal(cur, policy, task, binding):
    from tenant_deal_dialog_links import offline_deal_binding
    from tenant_task_deal_binding import _saved, _scope, _target
    tenant, ident = policy.profile['tenant_id'], task['id']
    cur.execute("SELECT to_regclass('saas_crm_task_deal_bindings') IS NOT NULL AS ready")
    if not (cur.fetchone() or {}).get('ready'):
        return None
    saved = _saved(cur, tenant, 'kommo', ident, _scope(binding))
    if saved:
        source, ref = saved['deal_source'], saved['deal_ref']
        if not ref:
            return None  # The explicit detach overrides the imported ID.
        expected = _scope(binding) if source == 'kommo' else ('', '')
        if (saved['deal_account'], saved['deal_generation']) != expected:
            return None
        revision = saved['revision']
    else:
        cur.execute("""SELECT raw FROM saas_crm_tasks
            WHERE tenant_id=%s::uuid AND kommo_task_id=%s""", (tenant, int(ident)))
        raw = (cur.fetchone() or {}).get('raw') or {}
        # The connector writes kommo_lead_id only for lead entities. Bind both
        # the projection and the raw provider entity, not a matching number.
        ref = positive_id(raw.get('entity_id'))
        if (raw.get('entity_type') not in ('leads', 2, '2') or not ref
                or str(ref) != task.get('kommo_lead_id')):
            return None
        source, ref, revision = 'kommo', str(ref), task['source_revision']
    if source == 'kommo':
        if offline_deal_binding(cur, tenant, policy, ref) != binding:
            return None
    elif source == 'native':
        if not _target(cur, policy.profile, 'native', ref):
            return None
    else:
        return None
    return source, str(ref), digest([ident, *_scope(binding), source, ref, revision])


def _native_route(cur, tenant, policy, ident):
    from tenant_crm_native_access import scoped_sql
    from tenant_dialog_compose_api import _display_route
    from tenant_operator_access import assert_route
    predicate, params = scoped_sql(policy.profile, 'deals', 'view', 'd')
    contact, contacts = scoped_sql(policy.profile, 'customers', 'view', 'customer')
    cur.execute(f"""SELECT c.*,ch.name AS channel_name FROM saas_crm_native_deals d
      JOIN saas_connect_conversations c ON c.tenant_id=d.tenant_id
        AND c.connect_channel_id=d.channel_id AND c.conversation_id=d.conversation_id
      JOIN saas_connect_channels ch ON ch.tenant_id=d.tenant_id AND ch.connect_channel_id=d.channel_id AND ch.active
      WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL AND ({predicate})
        AND (d.contact_id IS NULL OR EXISTS(SELECT 1 FROM saas_crm_native_contacts customer
      WHERE customer.tenant_id=d.tenant_id AND customer.id=d.contact_id AND customer.archived_at IS NULL
         AND ({contact}))) AND c.conversation_kind='contact'""", (tenant, ident, *params, *contacts))
    row = cur.fetchone()
    if not row:
        return None
    route = _display_route(row)
    try:
        assert_route(cur, tenant, policy, 'connect', route['conversation_id'], route['channel_id'],
                     route['lead_id'], allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
    except TenantLinearError as error:
        if error.status not in (403,404,409):
            raise
        return None
    return route


def routes(cur, tenant, policy, record):
    from tenant_deal_dialog_links import routes as exact_links
    from tenant_deal_dialogs import composed_routes, offline_composed_deal_routes
    from tenant_dialog_compose_api import deal_contact
    if not record:
        return None, []
    binding, task = record
    deal = _current_deal(cur, policy, task, binding)
    if not deal:
        return None, []
    source, ident, key = deal
    bound = binding if source == 'kommo' else None
    candidates = exact_links(cur, tenant, policy, source, ident, bound, offline=True)
    if source == 'kommo':
        candidates.extend(offline_composed_deal_routes(cur, policy, ident, binding))
    else:
        candidates.extend(composed_routes(cur, policy, source, ident, deal_contact(cur,policy.profile,source,ident)))
        if route := _native_route(cur, tenant, policy, ident):
            candidates.append(route)
    # Inherited routes only advertise proofs with stored chat messages.
    # Episode-bound associations cannot fall back to the full conversation.
    accepted = {}
    for row in candidates[:30]:
        identity=(row['channel_id'],row['conversation_id'],str(row['lead_id']))
        if identity in accepted:
            continue
        route={**row, 'offline_task_history':True, 'task_deal_history_key':key}
        if present(cur, tenant, policy, source, ident, bound, route):
            accepted[identity]=route
    return deal, list(accepted.values())


def present(cur, tenant, policy, source, ident, binding, route):
    from tenant_deal_dialog_links import linked_history
    if route.get('deal_link_id'):
        try:
            return bool(linked_history(cur, tenant, policy, source, ident, binding, route['deal_link_id'],
                                       offline=True)['messages'])
        except TenantLinearError as error:
            if error.status not in (403,404,409):
                raise
            return False
    cur.execute("""SELECT 1 FROM saas_crm_messages WHERE tenant_id=%s::uuid AND channel=%s
      AND kommo_lead_id=%s AND direction IN ('incoming','outgoing') LIMIT 1""",
      (tenant,'connect:'+route['channel_id'],route['lead_id']))
    return bool(cur.fetchone())
