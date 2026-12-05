"""Exact first-close evidence for an employee-started native sales Follow-up."""
from tenant_ai_follow_up_store import _datetime
from tenant_linear_policy import TenantLinearError, identifier
from tenant_native_task_access import read_where
from tenant_sales_follow_up_policy import task_trigger


def completion(cur, profile, route, task_id):
    from tenant_scoped_access_store import read_access_profile
    if route['provider'] != 'connect':
        raise TenantLinearError('sales_follow_up_source_unavailable',409)
    actor=profile['telegram_id']
    current=read_access_profile(cur,profile['tenant_id'],actor)
    if not current or not current.get('active'):
        raise TenantLinearError('sales_follow_up_source_unavailable',404)
    scope,params=read_where(current)
    cur.execute(f"""SELECT a.id::text AS event_id,t.completed_at,t.sales_outcome,a.payload AS evidence,
          t.origin
      FROM saas_crm_native_tasks t
      LEFT JOIN saas_crm_native_deals d ON (d.tenant_id,d.id)=(t.tenant_id,t.deal_id)
      JOIN LATERAL (SELECT id,actor_telegram_id,payload FROM saas_tenant_audit_events a
        WHERE a.tenant_id=t.tenant_id AND a.entity_type='native_task' AND a.entity_id=t.id::text
          AND a.action='task_completed' AND a.payload->>'previous_status'='open'
          AND a.created_at=t.completed_at
          AND NOT EXISTS (SELECT 1 FROM saas_tenant_audit_events prior
            WHERE prior.tenant_id=t.tenant_id AND prior.entity_type='native_task'
              AND prior.entity_id=t.id::text AND prior.action='task_completed'
              AND prior.payload->>'previous_status'='open' AND prior.created_at<a.created_at)
          ORDER BY a.id LIMIT 2) a ON TRUE
      WHERE {scope} AND t.id=%s::uuid AND t.status='completed' AND t.sales_handoff IS NOT NULL
        AND t.responsible_id=%s AND a.actor_telegram_id=%s FOR SHARE OF t""",
        (*params,identifier(task_id),actor,actor))
    rows=cur.fetchall()
    if len(rows)!=1:
        raise TenantLinearError('sales_follow_up_source_unavailable',404)
    row=rows[0]
    origin=row['origin']
    evidence=row['evidence']
    event=task_trigger(evidence.get('previous_status'),evidence.get('status'),row['sales_outcome'])
    if (not event or evidence.get('sales_outcome')!=row['sales_outcome'] or origin.get('kind')!='dialog'
            or any(origin.get(key)!=route[key] for key in ('provider','channel_id','conversation_id','lead_id'))):
        raise TenantLinearError('sales_follow_up_source_unavailable',409)
    return {'event':event,'event_id':row['event_id'],'at':_datetime(row['completed_at'])}


def source_seen_before(cur, tenant, message, observed_at):
    # `message` came from the existing exact source helper, not a request body.
    if not message:
        return False
    cur.execute("""SELECT COALESCE(happened_at,created_at) <= %s AND created_at<=%s AS contemporaneous
        FROM saas_crm_messages WHERE tenant_id=%s::uuid AND id=%s::uuid""",(observed_at,observed_at,tenant,message['id']))
    return bool((cur.fetchone() or {}).get('contemporaneous'))
