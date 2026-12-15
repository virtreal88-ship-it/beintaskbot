"""Bounded, transactional event capture for the opted-in new-company pilot.

No description, customer name, or provider payload is stored here. The worker
must recheck the recipient, exact scope and delivery settings independently.
"""
import json
import os
from uuid import NAMESPACE_URL, uuid5

from tenant_new_company_activity_policy import material_changes
from tenant_new_company_priority import KEY, validate_settings, window_sql


TENANT_ENV = 'BEINONE_NEW_COMPANY_ACTIVITY_TENANT'


def enabled(tenant):
    return bool(tenant and os.environ.get(TENANT_ENV) == str(tenant))


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_new_company_activity_events (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        id UUID NOT NULL,
        recipient_id BIGINT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('task','order','deal','support','linear')),
        record_id UUID NOT NULL,
        record_version TEXT NOT NULL,
        changes JSONB NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        bell_state TEXT NOT NULL DEFAULT 'pending' CHECK(bell_state IN ('pending','published','skipped')),
        telegram_state TEXT NOT NULL DEFAULT 'pending'
          CHECK(telegram_state IN ('pending','sending','delivered','unknown','skipped')),
        claim_at TIMESTAMPTZ,
        PRIMARY KEY(tenant_id,id),
        UNIQUE(tenant_id,recipient_id,kind,record_id,record_version)
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_new_company_activity_pending_idx
      ON saas_new_company_activity_events(created_at,tenant_id,id)
      WHERE bell_state='pending' OR telegram_state='pending'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_new_company_activity_sending_idx
      ON saas_new_company_activity_events(claim_at) WHERE telegram_state='sending'""")


def enqueue_crm_event(cur, tenant, kind, before, after, *, created=False, completed=False, event_version=None):
    """Native tasks/deals, with strict built-in relation SQL."""
    if not enabled(tenant) or kind not in ('task', 'deal') or not after:
        return
    changes = material_changes(kind, before, after, created=created, completed=completed)
    if not changes:
        return
    cur.execute("""SELECT t.owner_telegram_id AS recipient,p.value AS rule
      FROM saas_tenants t JOIN saas_tenant_members m
        ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id AND m.active AND m.role='owner'
      JOIN saas_tenant_workflow_policies p ON p.tenant_id=t.id AND p.policy_key=%s
      WHERE t.id=%s::uuid AND t.status='active'""", (KEY, tenant))
    entry = cur.fetchone()
    if not entry:
        return
    try:
        config = entry['rule']
        validate_settings(config)
    except (KeyError, ValueError, TypeError):
        return
    if config['enabled'] is not True:
        return
    version = after.get('updated_at') or event_version
    if version is None:
        return
    version = version.isoformat() if hasattr(version, 'isoformat') else str(version)
    if kind == 'deal' and 'stage' in changes:
        cur.execute("""SELECT stage_type FROM saas_tenant_pipeline_stages
          WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s""",
                    (tenant, after['pipeline_id'], after['stage_id']))
        if (cur.fetchone() or {}).get('stage_type') in ('won','lost'):
            changes = tuple('completed' if change=='stage' else change for change in changes)
    record_id = str(after['id'])
    receipt = uuid5(NAMESPACE_URL, f'beinone:new-company:{tenant}:{entry["recipient"]}:{kind}:{record_id}:{version}')
    if kind == 'task':
        relation = """SELECT t.tenant_id,coalesce(t.company_id,d.company_id) AS company_id,
                          coalesce(t.contact_id,d.contact_id) AS contact_id
            FROM saas_crm_native_tasks t LEFT JOIN saas_crm_native_deals d
              ON d.tenant_id=t.tenant_id AND d.id=t.deal_id AND d.archived_at IS NULL
            WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.archived_at IS NULL
              /* Unresolved explicit external company must not fall through to a contact. */
              AND (t.operator_company_ref IS NULL OR t.company_id IS NOT NULL)"""
    else:
        relation = """SELECT d.tenant_id,d.company_id,d.contact_id FROM saas_crm_native_deals d
            WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL"""
    window = window_sql('co', config['days'])
    cur.execute(f"""WITH record AS ({relation}),
        candidates AS (
          SELECT tenant_id,company_id FROM record WHERE company_id IS NOT NULL
          UNION
          SELECT r.tenant_id,c.company_id FROM record r JOIN saas_crm_native_contacts c
            ON c.tenant_id=r.tenant_id AND c.id=r.contact_id AND c.archived_at IS NULL
          WHERE r.company_id IS NULL AND c.company_id IS NOT NULL
          UNION
          SELECT r.tenant_id,cl.company_id FROM record r
          JOIN saas_crm_native_contacts c
            ON c.tenant_id=r.tenant_id AND c.id=r.contact_id AND c.archived_at IS NULL
          JOIN saas_crm_native_contact_company_links cl ON cl.tenant_id=c.tenant_id AND cl.contact_id=c.id
          WHERE r.company_id IS NULL
        )
        INSERT INTO saas_new_company_activity_events
          (tenant_id,id,recipient_id,kind,record_id,record_version,changes)
        SELECT %s::uuid,%s::uuid,%s,%s,%s::uuid,%s,%s::jsonb
        WHERE EXISTS (SELECT 1 FROM candidates x JOIN saas_crm_native_companies co
          ON co.tenant_id=x.tenant_id AND co.id=x.company_id
          WHERE co.archived_at IS NULL AND ({window}))
        ON CONFLICT DO NOTHING""",
        (tenant, record_id, tenant, receipt, entry['recipient'], kind, record_id, version, json.dumps(changes)))
