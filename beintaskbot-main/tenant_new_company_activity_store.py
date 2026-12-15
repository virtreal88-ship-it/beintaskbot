"""Bounded, transactional event capture for the opted-in new-company pilot.

No description, customer name, or provider payload is stored here. The worker
must recheck the recipient, exact scope and delivery settings independently.
"""
import os
from uuid import NAMESPACE_URL, uuid5

from tenant_new_company_priority import KEY, operator_link_sql, validate_settings, window_sql


TENANT_ENV = 'BEINONE_NEW_COMPANY_ACTIVITY_TENANT'


def enabled(tenant):
    return bool(tenant and os.environ.get(TENANT_ENV) == str(tenant))


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_new_company_activity_events (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        id UUID NOT NULL,
        recipient_id BIGINT NOT NULL,
        kind TEXT NOT NULL CHECK(kind='task'),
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


def task_company_proof_sql(task, days):
    """Qualified company on the exact already visible task; no guessed links."""
    window = window_sql('co', days)
    # Aliases are fixed code values, never user input. Explicit references
    # must be verified against the current connection before any fallback.
    ref = f'{task}.operator_company_ref'
    external = operator_link_sql(
        f'{task}.tenant_id', f"{ref}->>'account'", f"{ref}->>'instance_id'",
        f"{ref}->>'generation'", company_alias='co',
    )
    return f"""EXISTS (
      SELECT 1 FROM saas_crm_native_companies co
      LEFT JOIN saas_crm_native_deals d ON d.tenant_id={task}.tenant_id
        AND d.id={task}.deal_id AND d.archived_at IS NULL
      WHERE co.tenant_id={task}.tenant_id AND co.archived_at IS NULL AND ({window})
        AND CASE WHEN {task}.company_id IS NOT NULL THEN co.id={task}.company_id
          WHEN {ref} IS NOT NULL THEN ({external})
          WHEN d.company_id IS NOT NULL THEN co.id=d.company_id
          ELSE EXISTS (
            SELECT 1 FROM saas_crm_native_contacts c
            WHERE c.tenant_id={task}.tenant_id AND c.id=COALESCE({task}.contact_id,d.contact_id)
              AND c.archived_at IS NULL AND (c.company_id=co.id OR EXISTS (
                SELECT 1 FROM saas_crm_native_contact_company_links cl
                WHERE (cl.tenant_id,cl.contact_id,cl.company_id)=(c.tenant_id,c.id,co.id)
              ))
          ) END)"""


def enqueue_crm_event(cur, tenant, kind, before, after, *, created=False, completed=False, event_version=None):
    """For the personal pilot only the creation of a native task is a notice."""
    if not enabled(tenant) or kind != 'task' or not created or not after:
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
    record_id = str(after['id'])
    receipt = uuid5(NAMESPACE_URL, f'beinone:new-company:{tenant}:{entry["recipient"]}:{kind}:{record_id}:{version}')
    proof = task_company_proof_sql('t', config['days'])
    cur.execute(f"""INSERT INTO saas_new_company_activity_events
          (tenant_id,id,recipient_id,kind,record_id,record_version,changes)
        SELECT %s::uuid,%s::uuid,%s,'task',%s::uuid,%s,'["created"]'::jsonb
        WHERE EXISTS (SELECT 1 FROM saas_crm_native_tasks t WHERE t.tenant_id=%s::uuid
            AND t.id=%s::uuid AND t.archived_at IS NULL AND ({proof}))
        ON CONFLICT DO NOTHING""",
        (tenant,receipt,entry['recipient'],record_id,version,tenant,record_id))
