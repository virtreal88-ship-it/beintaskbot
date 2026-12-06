"""Native sales overdue alerts in the existing internal owner bell only."""
from datetime import datetime
from uuid import NAMESPACE_URL, uuid5

from tenant_sales_risk_evidence import overdue_task

POLICY_KEY = 'sales_contact_monitor'
EVENT = 'sales_task_overdue'
CALLBACK_EVENT = 'sales_callback_overdue'
DEADLINE_KEY = "floor(extract(epoch FROM t.due_at) * 1000000)::bigint::text"
def _event_key(event):
    return f"'{event}:' || t.id::text || ':' || {DEADLINE_KEY}"


def _callback():
    # An applied staff-approved Follow-up receipt must point to this exact task
    # and to a committed first completion with the callback outcome.
    return """EXISTS(SELECT 1 FROM saas_ai_tool_operations o
      JOIN saas_ai_follow_up_live f ON f.tenant_id=o.tenant_id AND f.agent_id=o.agent_id
        AND f.id::text=o.context->>'sequence_id' AND f.actor_id=o.actor_id
        AND o.id IN (f.operation_id,f.previous_operation_id)
      JOIN saas_crm_native_tasks original ON original.tenant_id=f.tenant_id
        AND original.id::text=f.context->>'sales_task_id' AND original.id<>t.id
      JOIN saas_tenant_audit_events a ON a.tenant_id=original.tenant_id
        AND a.id::text=f.context->>'sales_event_id'
        AND a.entity_type='native_task' AND a.entity_id=original.id::text
        AND a.actor_telegram_id=f.actor_id AND a.created_at=original.completed_at
      WHERE o.tenant_id=t.tenant_id AND o.id=(CASE WHEN t.idempotency_key ~
        '^manual:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
        THEN substring(t.idempotency_key FROM 8)::uuid END)
        AND o.tool_id='task.create' AND o.state='applied' AND o.context->>'mode'='approval'
        AND o.result->>'task_id'=t.id::text AND o.resolved_at>=g.updated_at
        AND t.origin->>'kind'='dialog' AND original.origin->>'kind'='dialog'
        AND t.origin->>'provider'=f.context->>'provider'
        AND original.origin->>'provider'=f.context->>'provider'
        AND t.origin->>'channel_id'=f.channel_id::text AND original.origin->>'channel_id'=f.channel_id::text
        AND t.origin->>'conversation_id'=f.conversation_id
        AND original.origin->>'conversation_id'=f.conversation_id
        AND f.state IN ('active','complete')
        AND o.context->>'sales_event_id'=f.context->>'sales_event_id'
        AND o.context->>'sales_task_id'=original.id::text
        AND original.sales_handoff IS NOT NULL AND original.archived_at IS NULL
        AND original.status='completed' AND original.sales_outcome='callback'
        AND a.action='task_completed'
        AND a.payload @> '{"previous_status":"open","status":"completed","sales_outcome":"callback"}'
        AND NOT EXISTS(SELECT 1 FROM saas_tenant_audit_events prior
            WHERE prior.tenant_id=a.tenant_id AND prior.entity_type=a.entity_type
              AND prior.entity_id=a.entity_id AND prior.action=a.action
              AND prior.payload->>'previous_status'='open' AND prior.created_at<a.created_at))"""


def _active(event):
    evidence = ("t.sales_handoff IS NOT NULL AND t.sales_handoff<>'{}'::jsonb"
                if event == EVENT else "t.sales_handoff IS NULL AND " + _callback())
    return """g.policy_key='sales_contact_monitor' AND g.value @> '{"overdue_tasks":true}'
        AND t.status='open' AND t.archived_at IS NULL AND t.completed_at IS NULL
        AND t.due_at>=g.updated_at AND t.due_at<now() AND """ + evidence


def _observe(cur, event, limit):
    key = _event_key(event)
    cur.execute(f"""SELECT t.id::text,t.tenant_id::text,t.due_at,t.status,
        TRUE AS sales_handoff, c.owner_telegram_id AS actor,g.updated_at AS activation,now() AS checked,
        {key} AS event_key
      FROM saas_tenant_workflow_policies g
      JOIN saas_tenants c ON c.id=g.tenant_id AND c.status='active'
      JOIN saas_tenant_members m ON (m.tenant_id,m.telegram_id)=(c.id,c.owner_telegram_id)
        AND m.active AND m.role='owner'
      JOIN saas_crm_native_tasks t ON t.tenant_id=c.id
      WHERE {_active(event)}
        AND NOT EXISTS(SELECT 1 FROM saas_tenant_notifications n
            WHERE n.tenant_id=c.id AND n.telegram_id=c.owner_telegram_id AND n.event_key=({key}))
      ORDER BY t.due_at,t.id LIMIT %s FOR UPDATE OF t SKIP LOCKED""",(limit,))
    title, body = (
        ('Müştəriyə təkrar zəng gecikib',
         'Təsdiqlənmiş təkrar zəng tapşırığının vaxtı bitib və tapşırıq hələ açıqdır.')
        if event == CALLBACK_EVENT else
        ('Satış tapşırığı gecikib',
         'Müştəri ilə əlaqə tapşırığının vaxtı bitib. Tapşırığı açın və nəticəni yoxlayın.'))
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
          (notice_id,tenant,actor,row['event_key'],title,body,
           finding['target_url']))
        count+=bool(cur.fetchone())
    return count


def observe(cur, *, limit=40):
    """Only committed native task evidence; never read or send messages."""
    count = _observe(cur, EVENT, limit)
    if count < limit:
        cur.execute("""SELECT to_regclass('saas_ai_tool_operations') IS NOT NULL
            AND to_regclass('saas_ai_follow_up_live') IS NOT NULL AS ready""")
        if cur.fetchone()['ready']:
            count += _observe(cur, CALLBACK_EVENT, limit - count)
    return count


def visibility_sql(policy, event=EVENT):
    """Recheck current owner, exact task, task permission and unresolved deadline."""
    if event not in (EVENT, CALLBACK_EVENT) or policy.profile.get('role')!='owner' or not policy.allows_action('tasks','view'):
        return 'FALSE',[]
    from tenant_native_task_access import read_where
    boundary, args=read_where(policy.profile)
    key = _event_key(event)
    return f"""EXISTS(SELECT 1 FROM saas_crm_native_tasks t
        JOIN saas_tenants c ON c.id=t.tenant_id AND c.status='active'
        JOIN saas_tenant_workflow_policies g ON g.tenant_id=t.tenant_id
        LEFT JOIN saas_crm_native_deals d ON (d.tenant_id,d.id)=(t.tenant_id,t.deal_id)
      WHERE {boundary} AND t.tenant_id::text=split_part(p.target_url,'&task_tenant=',2)
        AND c.owner_telegram_id=p.telegram_id
        AND t.id::text=split_part(p.event_key,':',2)
        AND p.event_key=({key})
        AND p.target_url=('/app?view=tasks&task_source=native&task_id='||t.id::text||'&task_tenant='||t.tenant_id::text)
        AND {_active(event)})""",args
