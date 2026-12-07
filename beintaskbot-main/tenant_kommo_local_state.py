"""Durable CRM-only state. Never modifies or queues a Kommo write."""
import json
import os
import uuid


def enabled(tenant):
    return str(tenant) in {value.strip() for value in os.getenv('KOMMO_LOCAL_ACTION_TENANTS', '').split(',') if value.strip()}


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_kommo_local_state (
      tenant_id UUID NOT NULL, resource TEXT NOT NULL CHECK (resource IN ('leads','tasks')),
      external_id BIGINT NOT NULL CHECK (external_id > 0), account_id TEXT NOT NULL,
      connection_generation TEXT NOT NULL, value JSONB NOT NULL,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, resource, external_id, account_id, connection_generation))""")


def read(cur, binding, resource, ident):
    cur.execute("""SELECT value FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid
      AND resource=%s AND external_id=%s AND account_id=%s AND connection_generation=%s""",
      (binding.tenant_id, resource, ident, binding.account_id, binding.connection_generation))
    return (cur.fetchone() or {}).get('value')


def write(cur, binding, resource, ident, value):
    cur.execute("""INSERT INTO saas_crm_kommo_local_state
      (tenant_id,resource,external_id,account_id,connection_generation,value)
      VALUES (%s::uuid,%s,%s,%s,%s,%s::jsonb)
      ON CONFLICT (tenant_id,resource,external_id,account_id,connection_generation)
      DO UPDATE SET value=EXCLUDED.value,updated_at=clock_timestamp()""",
      (binding.tenant_id, resource, ident, binding.account_id, binding.connection_generation, json.dumps(value)))


def join(resource, binding, table_alias):
    if resource not in ('leads', 'tasks') or not table_alias.isidentifier():
        raise ValueError('invalid Local Kommo projection')
    column = 'kommo_lead_id' if resource == 'leads' else 'kommo_task_id'
    return f""" LEFT JOIN saas_crm_kommo_local_state local_kommo
      ON local_kommo.tenant_id={table_alias}.tenant_id AND local_kommo.external_id={table_alias}.{column}
      AND local_kommo.resource='{resource}' AND local_kommo.account_id=%s AND local_kommo.connection_generation=%s """, (
      binding.account_id, binding.connection_generation)


def audit(cur, binding, actor, action, resource, ident, payload):
    event_id=uuid.uuid4()
    cur.execute("""INSERT INTO saas_tenant_audit_events
       (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
       VALUES (%s,%s::uuid,%s,%s,%s,%s,%s::jsonb)""",
       (event_id, binding.tenant_id, actor, action, resource, str(ident), json.dumps(payload)))
    return str(event_id)
