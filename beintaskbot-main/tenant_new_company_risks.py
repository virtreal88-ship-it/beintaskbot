"""Local prospective scan for the focused owner bell, not an external connector."""
import os
from datetime import datetime, timezone

from tenant_native_task_access import read_where
from tenant_new_company_activity_store import TENANT_ENV, enabled, task_company_proof_sql
from tenant_new_company_priority import settings
from tenant_policy import TenantPolicy
from tenant_proactive_risk_policy import analyze_crm_task

SCOPE = 'beinone-native:new-company:v1'
PAGE = 20

_TASK_SOURCE = """FROM saas_crm_native_tasks t
  LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
    AND d.archived_at IS NULL"""


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_new_company_risk_scan (
      tenant_id uuid PRIMARY KEY REFERENCES saas_tenants(id) ON DELETE CASCADE,
      baseline timestamptz NOT NULL DEFAULT now(),
      next_scan timestamptz NOT NULL DEFAULT now(),
      after_id uuid
    )""")


def task_proof(owner):
    policy = TenantPolicy(owner)
    config = settings(owner)
    if not (enabled(owner['tenant_id']) and owner.get('role') == 'owner'
            and policy.allows_action('tasks', 'view') and config['enabled']):
        return 'FALSE', []
    scope, args = read_where(owner)
    company = task_company_proof_sql('t', config['days'])
    return f"t.status='open' AND ({scope}) AND ({company})", args


def native_findings(task, now):
    row = {**task, 'completed': task['status'] != 'open',
           'kommo_task_id': str(task['id']), 'raw': {'updated_at':task['updated_at'].isoformat()}}
    return analyze_crm_task(row, checked_at=now)


def current_task(cur, owner, source_id):
    from uuid import UUID
    try:
        ident = str(UUID(str(source_id)))
    except (ValueError, TypeError):
        return None
    proof, args = task_proof(owner)
    cur.execute(f"""SELECT t.id,t.text,t.status,t.due_at,t.responsible_id,t.updated_at
      {_TASK_SOURCE} WHERE t.id=%s::uuid AND ({proof})""", (ident,*args))
    return cur.fetchone()


def observe(cur, tenant):
    """Seed a no-backfill baseline and rotate through at most PAGE current tasks."""
    if not enabled(tenant):
        return 0
    from tenant_proactive_risk_delivery import _owner_profile, alertable
    from tenant_proactive_risk_store import replace_source_findings

    cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s::uuid AND status='active'", (tenant,))
    tenant_row=cur.fetchone()
    if not tenant_row or not tenant_row['owner_telegram_id']:
        return 0
    owner=_owner_profile(cur, tenant, tenant_row['owner_telegram_id'])
    if not owner:
        return 0
    proof,args=task_proof(owner)
    if proof=='FALSE':
        return 0
    cur.execute("INSERT INTO saas_new_company_risk_scan(tenant_id) VALUES(%s::uuid) ON CONFLICT DO NOTHING",(tenant,))
    cur.execute("""SELECT baseline,after_id FROM saas_new_company_risk_scan
      WHERE tenant_id=%s::uuid AND next_scan<=now() FOR UPDATE SKIP LOCKED""",(tenant,))
    state=cur.fetchone()
    if not state:
        return 0
    cur.execute(f"""SELECT t.id,t.text,t.status,t.due_at,t.responsible_id,t.updated_at
      {_TASK_SOURCE} WHERE ({proof}) AND t.updated_at>=%s
       AND (%s::uuid IS NULL OR t.id>%s::uuid)
      ORDER BY t.id LIMIT %s""",(*args,state['baseline'],state['after_id'],state['after_id'],PAGE))
    tasks=cur.fetchall()
    now=datetime.now(timezone.utc)
    cur.execute("""SELECT source_id,source_version,rule_id,severity,confidence
      FROM saas_proactive_risk_findings WHERE tenant_id=%s::uuid AND source_kind='crm_task'
        AND source_scope=%s AND source_id=ANY(%s::text[])""",(tenant,SCOPE,[str(task['id']) for task in tasks]))
    prior={}
    for row in cur.fetchall():
        prior.setdefault(row['source_id'],set()).add(
            (row['source_version'],row['rule_id'],row['severity'],row['confidence']))
    for task in tasks:
        source_id,version=str(task['id']),task['updated_at'].isoformat()
        findings=[item for item in native_findings(task, now) if alertable(item)]
        signature={(version,item['rule_id'],item['severity'],item['confidence']) for item in findings}
        if signature != prior.get(source_id,set()):
            replace_source_findings(cur,tenant,'crm_task',source_id,version,
                'CRM task',findings,source_scope=SCOPE,source_checked_at=now)
    cur.execute("""UPDATE saas_new_company_risk_scan SET after_id=%s,next_scan=now()+interval '1 minute'
      WHERE tenant_id=%s::uuid""",(tasks[-1]['id'] if len(tasks)==PAGE else None,tenant))
    return len(tasks)


def observe_configured(cur):
    tenant=os.environ.get(TENANT_ENV)
    return observe(cur,tenant) if tenant else 0
