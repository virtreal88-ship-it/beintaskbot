"""Status-only company priority for already-authorized Zernio Direct results.

Input rows must come from the owner/staff readers for this exact receiver.
This projection has no effect on membership, permissions, or pagination.
"""
from collections import defaultdict

from tenant_dialog_company_identity import route_subject
from tenant_dialog_company_set import (
    _company_catalogue, _legacy_rows, _membership_changes, _priority_for_memberships,
    _resolve_set, _row_route, _stored_choices,
)
from tenant_beinsystems_operator_access import dialogue_chooser_enabled
from tenant_dialog_company_status import external_link_company_status_sql
from tenant_new_company_priority import settings
from tenant_policy import TenantPolicy


def _current_routes(receiver, rows):
    from tenant_zernio_company import scoped_route

    return {scoped_route(receiver, row['thread']): row for row in rows}


def _redacted_cutoffs(cur, tenant, policy, memberships, days):
    # Project dates only. Even owner views do not need a company label here.
    result = _priority_for_memberships(cur, tenant, policy, memberships, days,
                                       status_only_fallback=True, operator_allowed=False,
                                       generic_providers=('tiktok',))
    return {route: values[0]['expires_on'] for route, values in result.items() if values}


def _explicit_companies(cur, tenant, routes):
    # Zernio company memberships never route through a WhatsApp phone or
    # group. Use the same route-only choice as the TikTok company panel.
    chooser = dialogue_chooser_enabled(tenant)
    keys = {route: route_subject(route) for route in routes}
    subjects = sorted(keys.values())
    inherited = _legacy_rows(cur, tenant, sorted(routes), chooser)
    changes = _membership_changes(cur, tenant, subjects)
    names, mapped = _company_catalogue(cur, tenant, chooser, inherited, changes)
    choices = _stored_choices(cur, tenant, subjects)
    by_route, by_subject = defaultdict(list), defaultdict(list)
    for row in inherited:
        by_route[_row_route(row)].append(row)
    for row in changes:
        by_subject[row['subject']].append(row)
    result = {}
    for route, subject in keys.items():
        current = _resolve_set(tenant, chooser, subject, subject, [route], {route: subject},
                               by_route[route], by_subject[subject], names, mapped, choices[subject])
        if current.active:
            result[route] = {current.active.company}
        elif current.companies:
            result[route] = {entry.company for entry in current.companies.values()}
    return result


def _contact_company_statuses(cur, receiver, threads, days):
    if not threads:
        return {}
    projection = external_link_company_status_sql(
        tenant_sql='routes.tenant_id', channel_sql='routes.source_id',
        exact_thread_sql='routes.thread', provider='tiktok', days=days)
    cur.execute(f"""SELECT routes.thread, status.company_age, status.badge_expires_on
      FROM (SELECT %s::uuid AS tenant_id,%s::uuid AS source_id,
                   unnest(%s::text[]) AS thread) routes
      JOIN LATERAL ({projection}) status ON status.company_age IS NOT NULL""",
                (receiver.tenant_id, receiver.source_id, list(threads)))
    return {row['thread']:row for row in cur.fetchall()}


def classify_authorized_threads(cur,profile,receiver,threads):
    """Classify a bounded list of exact routes already authorized by the reader."""
    config=settings(profile)
    if not config['enabled'] or str(profile.get('tenant_id'))!=receiver.tenant_id or not threads:
        return {}
    if len(threads)>100:
        raise ValueError('TikTok company status batch is too large')
    routes=_current_routes(receiver,[{'thread':thread} for thread in threads])
    explicit=_explicit_companies(cur,receiver.tenant_id,routes)
    marked=_priority_for_memberships(cur,receiver.tenant_id,TenantPolicy(profile),explicit,config['days'],
                                      classify_only=True,current_operator=True) if explicit else {}
    fallback={route[3]:row['thread'] for route,row in routes.items() if route not in explicit}
    from_contacts=_contact_company_statuses(cur,receiver,fallback,config['days'])
    return {**{routes[route]['thread']:status for route,status in marked.items()},
            **{fallback[key]:row['company_age'] for key,row in from_contacts.items()}}


def enrich_authorized_result(cur, profile, receiver, data, *, detail):
    config = settings(profile)
    if not config['enabled'] or str(profile.get('tenant_id')) != receiver.tenant_id:
        return
    rows = [data] if detail else data.get('dialogs', [])
    if not rows:
        return
    routes = _current_routes(receiver, rows)
    tenant, source, days = receiver.tenant_id, receiver.source_id, config['days']
    policy = TenantPolicy(profile)
    # An explicit company with an old/unknown date must not cause a
    # fallback to a newer company on the linked contact.
    explicit = _explicit_companies(cur, tenant, routes)
    cutoffs = _redacted_cutoffs(cur, tenant, policy, explicit, days) if explicit else {}
    fallback = {route[3]: route for route in routes if route not in explicit}
    for thread,row in _contact_company_statuses(cur,receiver,fallback,days).items():
        if row['badge_expires_on']:
            cutoffs[fallback[thread]]=row['badge_expires_on']
    for route, cutoff in cutoffs.items():
        routes[route]['new_companies'] = [
            {'id': 'new-company-status', 'name': '', 'expires_on': cutoff},
        ]
