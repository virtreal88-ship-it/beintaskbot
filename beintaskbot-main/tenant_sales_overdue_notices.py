"""Native sales overdue alerts in the existing internal owner bell only."""
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from tenant_sales_risk_evidence import overdue_task

POLICY_KEY = 'sales_contact_monitor'
EVENT = 'sales_task_overdue'
DEADLINE_KEY = "floor(extract(epoch FROM t.due_at) * 1000000)::bigint::text"
EVENT_KEY_SQL = f"'{EVENT}:' || t.id::text || ':' || {DEADLINE_KEY}"


def _active():
    return """g.policy_key='sales_contact_monitor' AND g.value @> '{"overdue_tasks":true}'
        AND t.status='open' AND t.archived_at IS NULL AND t.completed_at IS NULL
        AND t.sales_handoff IS NOT NULL AND t.sales_handoff<>'{}'::jsonb
        AND t.due_at>=g.updated_at AND t.due_at<now()"""


def observe(cur, *, limit=40):
    """Bounded committed task evidence without message access or external sends."""
    cur.execute(f"""SELECT t.id::text,t.tenant_id::text,t.due_at,t.status,
        TRUE AS sales_handoff, c.owner_telegram_id AS actor,g.updated_at AS activation,now() AS checked,
        {EVENT_KEY_SQL} AS event_key
      FROM saas_tenant_workflow_policies g
      JOIN saas_tenants c ON c.id=g.tenant_id AND c.status='active'
      JOIN saas_tenant_members m ON (m.tenant_id,m.telegram_id)=(c.id,c.owner_telegram_id)
        AND m.active AND m.role='owner'
      JOIN saas_crm_native_tasks t ON t.tenant_id=c.id
      WHERE {_active()}
        AND NOT EXISTS(SELECT 1 FROM saas_tenant_notifications n
            WHERE n.tenant_id=c.id AND n.telegram_id=c.owner_telegram_id AND n.event_key=({EVENT_KEY_SQL}))
      ORDER BY t.due_at,t.id LIMIT %s FOR UPDATE OF t SKIP LOCKED""",(limit,))
    count=0
    for row in cur.fetchall():
        row={**row,**{key:datetime.fromisoformat(row[key]) for key in ('due_at','activation','checked')
                     if isinstance(row[key],str)}}
        finding=overdue_task(row['tenant_id'],row,started_at=row['activation'],checked_at=row['checked'])
        if not finding:
            continue
        tenant, actor=row['tenant_id'],row['actor']
        notice_id=uuid5(NAMESPACE_URL,f'beintaskbot:{tenant}:{actor}:{row["event_key"]}')
        cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url)
          VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id""",
          (notice_id,tenant,actor,row['event_key'],'Satış tapşırığı gecikib',
           'Müştəri ilə əlaqə tapşırığının vaxtı bitib. Tapşırığı açın və nəticəni yoxlayın.',
           finding['target_url']))
        count+=bool(cur.fetchone())
    return count


def visibility_sql(policy):
    """Recheck current owner, exact task, task permission and unresolved deadline."""
    if policy.profile.get('role')!='owner' or not policy.allows_action('tasks','view'):
        return 'FALSE',[]
    from tenant_native_task_access import read_where
    boundary, args=read_where(policy.profile)
    return f"""EXISTS(SELECT 1 FROM saas_crm_native_tasks t
        JOIN saas_tenants c ON c.id=t.tenant_id AND c.status='active'
        JOIN saas_tenant_workflow_policies g ON g.tenant_id=t.tenant_id
        LEFT JOIN saas_crm_native_deals d ON (d.tenant_id,d.id)=(t.tenant_id,t.deal_id)
      WHERE {boundary} AND t.tenant_id::text=split_part(p.target_url,'&task_tenant=',2)
        AND c.owner_telegram_id=p.telegram_id
        AND t.id::text=split_part(p.event_key,':',2)
        AND p.event_key=({EVENT_KEY_SQL})
        AND p.target_url=('/app?view=tasks&task_source=native&task_id='||t.id::text||'&task_tenant='||t.tenant_id::text)
        AND {_active()})""",args
