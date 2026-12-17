"""Bounded owner-only order catalog usage, including archived order references."""
from tenant_hot_order_policy import order_locations


def catalog_ids(settings: dict) -> tuple[set[str], set[str]]:
    return ({row['id'] for row in settings.get('services', [])},
            {row['id'] for row in order_locations(settings)})


def catalog_usage(cur, tenant, services, locations) -> dict[str, list[str]]:
    if not services and not locations:
        return {'services': [], 'locations': []}
    cur.execute('''SELECT 'services' AS kind, candidate.id FROM unnest(%s::text[]) candidate(id)
        WHERE EXISTS (SELECT 1 FROM saas_hot_orders
            WHERE tenant_id=%s::uuid AND service_id=candidate.id)
        UNION ALL
        SELECT 'locations', candidate.id FROM unnest(%s::text[]) candidate(id)
        WHERE EXISTS (SELECT 1 FROM saas_hot_orders WHERE tenant_id=%s::uuid
            AND location IS NOT NULL AND location->>'id'=candidate.id)
        OR EXISTS (SELECT 1 FROM saas_hot_orders WHERE tenant_id=%s::uuid
            AND installation_paid_location IS NOT NULL AND installation_paid_location->>'id'=candidate.id)
        OR EXISTS (SELECT 1 FROM saas_hot_order_location_history
            WHERE tenant_id=%s::uuid AND location_id=candidate.id)
        ORDER BY kind,id''', (sorted(services),tenant,sorted(locations),tenant,tenant,tenant))
    used = {'services': [], 'locations': []}
    for row in cur.fetchall():
        used[row['kind']].append(row['id'])
    return used


def remember_location(cur, tenant, order, old_location):
    if old_location is not None:
        cur.execute('''INSERT INTO saas_hot_order_location_history(tenant_id,order_id,location_id)
            VALUES (%s::uuid,%s::uuid,%s) ON CONFLICT DO NOTHING''', (tenant, order, old_location))
