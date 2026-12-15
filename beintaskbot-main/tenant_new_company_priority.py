"""Startup priority from tenant-owned company dates and exact CRM relations."""
from datetime import date, datetime
import re


KEY = 'new_company_priority'
QUEUES = ('companies', 'customers', 'dialogs', 'support', 'deals', 'tasks', 'hot_orders')
DEFAULT_DAYS = 30
MAX_DAYS = (date.max - date.min).days
_ISO_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')


def parse_date(value):
    if value is None or value == '':
        return None
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        raise ValueError('invalid company start date')
    return date.fromisoformat(value)


def operator_start_date(data):
    """Seed from Operator's verified account registration timestamp."""
    value = data.get('registermoment')
    if not isinstance(value, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}', value):
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def validate_settings(value):
    if (not isinstance(value, dict) or set(value) != {'enabled', 'days', 'queues'}
            or type(value['enabled']) is not bool or type(value['days']) is not int
            or not 1 <= value['days'] <= MAX_DAYS
            or not isinstance(value['queues'], list)
            or any(not isinstance(queue, str) or queue not in QUEUES for queue in value['queues'])
            or len(set(value['queues'])) != len(value['queues'])):
        raise ValueError('invalid new company priority settings')


def settings(profile):
    from tenant_policy import TenantPolicy

    value = TenantPolicy(profile or {}).policies.get(KEY)
    try:
        validate_settings(value)
    except ValueError:
        return {'enabled': False, 'days': DEFAULT_DAYS, 'queues': []}
    return value


def window_sql(alias, days):
    # Calendar days in UTC, independent of a database session's time zone.
    today = "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date"
    return f'{alias}.work_started_on <= {today} AND {alias}.work_started_on > {today} - {int(days)}'


def company_payload(alias, days):
    return (f"jsonb_build_object('id',{alias}.id,'name',{alias}.name,"
            f"'expires_on',{alias}.work_started_on + {int(days)})")


def scalar_badge(profile, alias):
    config = settings(profile)
    if not config['enabled']:
        return "'[]'::jsonb"
    days = config['days']
    return (f"CASE WHEN {window_sql(alias, days)} THEN jsonb_build_array("
            f"{company_payload(alias, days)}) ELSE '[]'::jsonb END")


def badge_join(profile, tenant_sql, company_sql, company_args=()):
    """Resolve accessible companies on the database page query itself.

    tenant_sql and company_sql are trusted SQL fragments from the caller.
    The latter is a predicate on np, typically an exact company reference.
    """
    config = settings(profile)
    if not config['enabled']:
        return "LEFT JOIN LATERAL (SELECT '[]'::jsonb AS companies) priority ON TRUE", []
    from tenant_crm_native_access import related_scope_sql

    scope, args = related_scope_sql(profile, 'companies', 'np')
    days = config['days']
    return f"""LEFT JOIN LATERAL (
      SELECT COALESCE(jsonb_agg({company_payload('np', days)} ORDER BY np.name, np.id),
                      '[]'::jsonb) AS companies
      FROM saas_crm_native_companies np
      WHERE np.tenant_id={tenant_sql} AND np.archived_at IS NULL
        AND ({company_sql}) AND ({scope}) AND ({window_sql('np', days)})
    ) priority ON TRUE""", [*company_args, *args]


def contact_company_sql(cur, profile, alias, *, contact_id=None, include_memberships=False):
    """Join companies via explicit CRM contact-to-dialog edges and source ACLs."""
    from tenant_crm_native_access import scoped_sql
    from tenant_policy import TenantPolicy

    native = f'np.id={alias}.company_id'
    if include_memberships:
        native = f"""({native} OR EXISTS(
            SELECT 1 FROM saas_crm_native_contact_company_links members
            WHERE (members.tenant_id,members.contact_id,members.company_id)
                 =({alias}.tenant_id,{alias}.id,np.id)))"""
    config = settings(profile)
    if not config['enabled']:
        return native, []
    policy = TenantPolicy(profile)
    if not policy.allows_action('dialogs', 'view') or not policy.allows_action('customers', 'view'):
        return native, []
    tenant = profile['tenant_id']
    cur.execute(f"""SELECT EXISTS (
        SELECT 1 FROM saas_crm_native_companies probe
        WHERE probe.tenant_id=%s::uuid AND probe.archived_at IS NULL
          AND ({window_sql('probe', config['days'])})
    ) AS any_new""", (tenant,))
    if not cur.fetchone()['any_new']:
        return native, []
    scope, args = scoped_sql(profile, 'customers', 'view', 'contact')
    cur.execute(f"""WITH routes AS (
      SELECT l.contact_id, c.lead_id, l.channel_id::text, l.conversation_id
      FROM saas_crm_native_contact_conversations l
      JOIN saas_connect_conversations c ON c.tenant_id=l.tenant_id
        AND c.connect_channel_id=l.channel_id AND c.conversation_id=l.conversation_id
      WHERE l.tenant_id=%s::uuid AND l.provider='connect'
      UNION
      SELECT d.contact_id,d.lead_id,d.channel_id,d.conversation_id
      FROM saas_crm_native_dialog_contacts d WHERE d.tenant_id=%s::uuid AND d.provider='connect'
    )
    SELECT r.contact_id::text,r.lead_id,r.channel_id,r.conversation_id
    FROM routes r JOIN saas_crm_native_contacts contact ON contact.tenant_id=%s::uuid AND contact.id=r.contact_id
    WHERE contact.archived_at IS NULL AND ({scope})
      AND (%s::uuid IS NULL OR contact.id=%s::uuid)""", (tenant, tenant, tenant, *args, contact_id, contact_id))
    rows = cur.fetchall()
    if not rows:
        return native, []
    from tenant_dialog_company_set import new_company_badges
    import json

    def route(row):
        return ('connect', row['lead_id'], row['channel_id'], row['conversation_id'])

    by_route = new_company_badges(cur, tenant, {route(row) for row in rows}, policy=policy, catalogue_ids=True)
    links = {}
    for row in rows:
        if companies := by_route.get(route(row)):
            links.setdefault(row['contact_id'], set()).update(company['id'] for company in companies)
    if not links:
        return native, []
    return f"({native} OR (%s::jsonb->{alias}.id::text) ? np.id::text)", [
        json.dumps({ident: sorted(company_ids) for ident, company_ids in links.items()})
    ]


def operator_link_sql(tenant_sql, account_sql, instance_sql, generation_sql, *, company_alias="np"):
    """Match an explicit Operator reference through its verified catalogue identity."""
    from tenant_beinsystems_operator_access import PROVIDER

    return f"""EXISTS (
      SELECT 1 FROM saas_beinsystems_operator_company_imports mapping
      JOIN saas_tenant_integrations connection ON connection.tenant_id=mapping.tenant_id
        AND connection.provider='{PROVIDER}' AND connection.status='connected'
        AND connection.metadata->>'connection_instance_id'={instance_sql}
        AND connection.metadata->>'generation'={generation_sql}
      WHERE mapping.tenant_id={tenant_sql} AND mapping.company_id={company_alias}.id
        AND mapping.external_account={account_sql}
        AND mapping.last_seen_connection_instance_id::text={instance_sql}
        AND mapping.last_seen_generation={generation_sql}
    )"""


def priority_order(profile, queue, expression='new_companies'):
    config = settings(profile)
    return f"({expression} <> '[]'::jsonb) DESC," if config['enabled'] and queue in config['queues'] else ''


def record_company_sql(profile, alias, linked_company_sql):
    """Apply an explicit verified Operator reference before any native fallback."""
    from tenant_policy import TenantPolicy

    ref = f'{alias}.operator_company_ref'
    external = 'FALSE'
    if profile and TenantPolicy(profile).allows_action('operator_data', 'view'):
        external = operator_link_sql(f'{alias}.tenant_id', f"{ref}->>'account'",
                                     f"{ref}->>'instance_id'", f"{ref}->>'generation'")
    return f"""CASE WHEN {alias}.company_id IS NOT NULL THEN np.id={alias}.company_id
                    WHEN {ref}->>'account' IS NOT NULL THEN {external}
                    ELSE ({linked_company_sql}) END"""


def seed_bound_operator_date(cur, tenant, account, credentials):
    """Seed an existing catalogue record without adding a new company permission."""
    if (account_date := credentials.get('company_start_date')) is None:
        return
    cur.execute("""SELECT company_id FROM saas_beinsystems_operator_company_imports
      WHERE tenant_id=%s::uuid AND external_account=%s
        AND last_seen_connection_instance_id=%s::uuid AND last_seen_generation=%s""",
      (tenant, account, credentials['connection_instance_id'], credentials['generation']))
    if row := cur.fetchone():
        initialize_operator_date(cur, tenant, row['company_id'], account_date)


def initialize_operator_date(cur, tenant, company, account_date):
    if account_date is not None:
        cur.execute("""UPDATE saas_crm_native_companies
          SET work_started_on=%s, work_started_on_set=TRUE
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND archived_at IS NULL
            AND NOT work_started_on_set AND work_started_on IS NULL""",
          (account_date, tenant, company))
