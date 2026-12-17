"""Narrow A01 direct WhatsApp CRM projection and explicit existing-contact binding."""
import os
import time

from aiohttp import web
from psycopg.errors import UndefinedTable

from tenant_crm_native_access import CRMAccessError, current_access
from tenant_dialog_access import require_source
from tenant_dialog_crm_relations import (
    _company_candidates, _contact_rows, _dialog_company, _native_deals, _phone_digits,
    _saved_dialog_contact, _tasks, _verified_phone, _visible_saved_contact, save_contact_in_transaction,
)
from tenant_linear_policy import TenantLinearError
from tenant_member_access import hidden_module_pages
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, body_allowed, lead_id, require_current
from tenant_mobile_a01_sources import OPAQUE, _marker, _open, _seal
from tenant_mobile_a01_work import exact
from tenant_operator_dialogs import _safe_group_name, linked_support_rows
from tenant_support_access import policy_access
from worker_crm_capacity import dialog_io

READ_FLAG = 'BEINONE_A01_DIALOG_CRM_ENABLED'
BIND_FLAG = 'BEINONE_A01_DIALOG_CRM_BIND_ENABLED'
LIMIT = 12


def enabled(flag=READ_FLAG):
    return os.environ.get(flag) == 'true'


def _scope(cur, scope, token, lead, *, bind=False):
    profile, route, raw, policy, observing = exact(cur, scope, token, lead, observe_owner=True)
    if 'dialogs' in hidden_module_pages(policy):
        raise Denied(404)
    if bind:
        if observing:
            raise Denied(403)
        require_source(cur, profile['tenant_id'], policy, 'connect', route[1], 'update')
        # Serialize against PWA workflow transition and then read the exact route
        # again; the previous observer check is not a substitute for fresh ACL.
        from tenant_ai_dialog_scope import lock_dialog
        lock_dialog(cur, profile['tenant_id'], 'connect', route[1], route[2])
        fresh, current_route, current_raw, current_policy, _ = exact(cur, scope, token, lead, action='update')
        if fresh != profile or current_route != route:
            raise Denied(409)
        profile, raw, policy = fresh, current_raw, current_policy
    return profile, dict(zip(('provider', 'channel_id', 'conversation_id', 'lead_id'), route)), raw, policy, observing


def _optional(cur, load):
    cur.execute('SAVEPOINT a01_crm_scope')
    try:
        value = load()
    except (TenantLinearError, CRMAccessError) as exc:
        if exc.status not in (403, 404, 503):
            raise
        cur.execute('ROLLBACK TO SAVEPOINT a01_crm_scope')
        value = None
    except UndefinedTable:
        cur.execute('ROLLBACK TO SAVEPOINT a01_crm_scope')
        value = None
    cur.execute('RELEASE SAVEPOINT a01_crm_scope')
    return value


def _contacts(cur, tenant, actor, route):
    profile = current_access(cur, tenant, actor, 'customers', 'view')
    binding = _saved_dialog_contact(cur, tenant, route)
    dispute = bool(binding and binding.get('conflict'))
    phone, numbers = _phone_digits(_verified_phone(cur, tenant, route))
    selected = _visible_saved_contact(cur, tenant, profile, binding) if binding and not dispute else None
    # Do not look up alternate phone input, all company contacts, or partial names.
    matches = [item for item in _contact_rows(cur, tenant, profile, numbers)
               if phone and _phone_digits(item.get('phone'))[0] == phone] if numbers else []
    if selected:
        matches = [{**selected, 'selected': True}, *[item for item in matches if item['id'] != selected['id']]]
    return matches, binding, dispute, phone


def _safe(value, *, limit=180):
    return ' '.join(str(value or '').split())[:limit]


def _choice_scope(cur, profile, route):
    from tenant_dialog_lifecycle import _row
    workflow = _row(cur, profile['tenant_id'], route['channel_id'], route['conversation_id']) or {}
    return [profile['tenant_id'], str(profile['telegram_id']), route['channel_id'],
            route['conversation_id'], str(route['lead_id']), str(workflow.get('id') or ''),
            int(workflow.get('revision') or 0)]


def _can_bind(cur, profile, policy, route, observer):
    if observer or not enabled(BIND_FLAG) or not policy.allows_action('dialogs', 'update'):
        return False
    try:
        require_source(cur, profile['tenant_id'], policy, 'connect', route['channel_id'], 'update')
        return True
    except TenantLinearError as exc:
        if exc.status in (403, 404):
            return False
        raise


def project(cur, scope, token, profile, route, raw, policy, observer):
    tenant, actor = profile['tenant_id'], profile['telegram_id']
    contact_view = _optional(cur, lambda: _contacts(cur, tenant, actor, route))
    contacts, binding, dispute, verified_phone = contact_view or ([], None, False, '')
    # Use only the exact selected dialogue company, with independent company view proof.
    company = _optional(cur, lambda: _dialog_company(cur, tenant, actor, policy, route))
    company_id = (company or {}).get('company_id')
    companies = _company_candidates(cur, tenant, actor, {str(company_id)}) if company_id else []
    company_id = companies[0]['id'] if companies else None
    # Contact-dependent rows follow only a selected/visible contact; never a heuristic phone join.
    contact_ids = [str(item['id']) for item in contacts if item.get('selected')]
    deals = _optional(cur, lambda: _native_deals(cur, tenant,
        current_access(cur, tenant, actor, 'deals', 'view'), contact_ids, [], company_id, route))
    tasks = _optional(cur, lambda: _tasks(cur, tenant, actor, contact_ids,
        [str(row['id']) for row in deals or []], company_id, route))
    def cases():
        _, _, support = policy_access(cur, profile)
        return linked_support_rows(cur, tenant, support, route['channel_id'],
                                   [route['conversation_id']], active_only=True, max_rows=LIMIT)
    appeals = _optional(cur, cases)
    domain = _choice_scope(cur, profile, route)
    allow_attach = bool(contact_view and verified_phone and not binding and not dispute and
                        _can_bind(cur, profile, policy, route, observer))
    expires = int(time.time()) + 180

    def rows(name, values, title, status=None):
        output = []
        for value in (values or [])[:LIMIT]:
            item = {'key': _marker(scope, token, 'wa-crm', [*domain, name, str(value['id'])]),
                    'title': _safe(value.get(title))}
            if not item['title']:
                continue
            if status and value.get(status):
                item['status'] = _safe(value[status], limit=80)
            if name == 'contacts':
                item.update(selected=bool(value.get('selected')), phone=_phone_digits(value.get('phone'))[0])
                if allow_attach and (not (company or {}).get('company_id') or str(value.get('company_id') or '') == str(company_id or '')):
                    item['attach'] = _seal(scope, token, 'wa-crm', 'existing-contact',
                                           [domain, str(value['id']), verified_phone, expires])
            output.append(item)
        return output

    require_current(scope)
    from tenant_mobile_a01_crm_create import _enabled as create_enabled, task_choice
    can_create = create_enabled() and not observer and policy.allows_action('tasks','create')
    from tenant_mobile_a01_crm_appeal import companies as appeal_companies, proof as appeal_proof
    appeal = appeal_proof(cur,scope,token,profile,route,observer)
    from tenant_mobile_a01_crm_deal import options as deal_options
    return {'schema': 1, 'create_appeal':appeal,
            'deal_stages':deal_options(cur,scope,token,profile,route,observer),
            'appeal_companies':appeal_companies(cur,scope,token,profile,route,appeal),
            'create_task':task_choice(scope,token,profile,route) if can_create else None,
            'client': {'title': _safe(_safe_group_name({**raw, 'customer_name': raw.get('customer_name') or raw.get('contact_name')})) or 'WhatsApp',
            'phone': verified_phone if contacts else ''},
            'sections': {'contacts': rows('contacts', contacts, 'display_name'),
                         'companies': rows('companies', companies, 'name'),
                         'deals': rows('deals', deals, 'title', 'stage_name'),
                         'tasks': rows('tasks', tasks, 'title', 'status'),
                         'appeals': rows('appeals', appeals, 'title', 'status')},
            'contact_bound': bool(binding and any(item.get('selected') for item in contacts)),
            'contact_conflict': dispute,
            'partial': any(value is None for value in (contact_view, company, deals, tasks, appeals))}


def panel(connect, scope, token, lead, choice=None):
    if not enabled() or (choice is not None and not enabled(BIND_FLAG)):
        raise Denied(404)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        profile, route, raw, policy, observer = _scope(cur, scope, token, lead, bind=choice is not None)
        if choice is not None:
            decoded = _open(scope, token, 'wa-crm', 'existing-contact', choice)
            if (not isinstance(decoded, list) or len(decoded) != 4 or
                    decoded[0] != _choice_scope(cur, profile, route) or type(decoded[3]) is not int or
                    not int(time.time()) <= decoded[3] <= int(time.time()) + 180):
                raise Denied(409)
            _, contact_id, original_phone, _ = decoded
            contacts, existing, dispute, phone = _contacts(cur, profile['tenant_id'], profile['telegram_id'], route)
            if (dispute or not phone or original_phone != phone or
                    (existing and str(existing['contact_id']) != contact_id) or not any(
                    str(item['id']) == contact_id and _phone_digits(item.get('phone'))[0] == phone for item in contacts)):
                raise Denied(409)
            if not enabled(BIND_FLAG):
                raise Denied(404)
            save_contact_in_transaction(cur, profile, {**route, 'contact_id': contact_id, 'phone': phone},
                                        allow_company_write=False)
        return project(cur, scope, token, profile, route, raw, policy, observer)


def register_crm(app, *, gate, connect):
    @gate
    async def read(request, scope):
        if request.query:
            raise Denied(400)
        view = await dialog_io.run(panel, connect, scope, bearer(request), lead_id(request.match_info['lead']))
        return web.json_response(view, headers=HEADERS)

    @gate
    async def attach(request, scope):
        body_allowed(request, 'application/json')
        if request.headers.get('Origin', ORIGIN) != ORIGIN:
            raise Denied(403)
        try:
            data = await request.json()
        except (ValueError, TypeError):
            raise Denied(400) from None
        choice = data.get('choice') if isinstance(data, dict) and set(data) == {'choice'} else None
        if not isinstance(choice, str) or not OPAQUE.fullmatch(choice):
            raise Denied(400)
        try:
            view = await dialog_io.run(panel, connect, scope, bearer(request), lead_id(request.match_info['lead']), choice)
        except CRMAccessError as exc:
            raise Denied(exc.status) from None
        return web.json_response(view, headers=HEADERS)

    app.router.add_get(PREFIX + '/dialogs/{lead}/crm', read, allow_head=False)
    app.router.add_post(PREFIX + '/dialogs/{lead}/crm', attach)

    from tenant_mobile_a01_source_crm import register_source_crm
    register_source_crm(app, gate=gate, connect=connect)

    from tenant_mobile_a01_crm_create import register_create
    register_create(app, gate=gate, connect=connect)

    from tenant_mobile_a01_crm_appeal import register_appeal
    register_appeal(app, gate=gate, connect=connect)

    from tenant_mobile_a01_crm_deal import register_deal
    register_deal(app, gate=gate, connect=connect)
