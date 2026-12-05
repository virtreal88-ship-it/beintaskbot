"""Exact first-close evidence for an employee-started native sales Follow-up."""
from tenant_ai_follow_up_store import _datetime
from tenant_linear_policy import TenantLinearError, identifier
from tenant_native_task_access import read_where
from tenant_sales_follow_up_policy import task_trigger


def completion(cur, profile, route, task_id):
    from tenant_scoped_access_store import read_access_profile
    if route['provider'] not in ('connect','instagram','operator_widget','tiktok'):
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
    route_fields=('provider','channel_id','conversation_id',
                  'source_revision' if route['provider'] in ('instagram','tiktok') else 'lead_id')
    if route['provider']=='operator_widget':
        from tenant_ai_tool_source import widget_origin
        binding=widget_origin(cur,profile['tenant_id'],actor,route,write=True)
        if origin.get('source_revision')!=binding['source_revision']:
            raise TenantLinearError('sales_follow_up_source_unavailable',409)
    if (not event or evidence.get('sales_outcome')!=row['sales_outcome'] or origin.get('kind')!='dialog'
            or any(origin.get(key)!=route[key] for key in route_fields)):
        raise TenantLinearError('sales_follow_up_source_unavailable',409)
    return {'event':event,'event_id':row['event_id'],'at':_datetime(row['completed_at'])}


def source_seen_before(cur, tenant, message, observed_at, *, route, evidence=None):
    # `message` came from the existing exact source helper, not a request body.
    if not message:
        return False
    if route['provider'] in ('instagram','tiktok'):
        from datetime import datetime, timezone
        proof=(evidence or {}).get('proof') or {}
        if (proof.get('source_revision')!=route.get('source_revision')
                or message['direction']!='incoming'
                or message['id']!=(evidence.get('last_incoming') if route['provider']=='instagram'
                                   else (evidence.get('message') or {}).get('id'))):
            return False
        sent,seen=evidence.get('incoming_at'),evidence.get('incoming_first_seen_us')
        if (type(sent) is not int or type(seen) is not int or observed_at.tzinfo is None
                or not 0<sent<=seen):
            return False
        since=observed_at.astimezone(timezone.utc)-datetime(1970,1,1,tzinfo=timezone.utc)
        completed_us=(since.days*86400+since.seconds)*1_000_000+since.microseconds
        return seen<completed_us
    if route['provider']=='operator_widget':
        if message['direction']!='incoming':
            return False
        cur.execute("""SELECT 1 FROM saas_widget_dialogs d
          JOIN saas_widget_sources s USING (tenant_id,instance)
          JOIN saas_widget_messages m USING (tenant_id,instance,chat_id,identity)
          WHERE d.tenant_id=%s AND d.instance=%s AND d.chat_id=%s AND d.identity=%s
            AND d.visible AND d.state='accepted' AND d.before_id IS NULL
            AND d.fetched_at=d.upstream_at AND d.latest_in=m.mid AND d.high_id>=m.mid
            AND m.mid::text=%s AND m.sender='client'
            AND m.first_seen_revision=d.revision AND m.first_seen_generation=s.generation
            AND m.at<=m.first_seen_at AND m.first_seen_at<%s
          FOR SHARE OF d,s,m""",
          (tenant,route['channel_id'],route['lead_id'],route['conversation_id'],message['id'],observed_at))
        return bool(cur.fetchone())
    if route['provider']!='connect':
        return False
    cur.execute("""SELECT COALESCE(happened_at,created_at) <= %s AND created_at<=%s AS contemporaneous
        FROM saas_crm_messages WHERE tenant_id=%s::uuid AND id=%s::uuid""",(observed_at,observed_at,tenant,message['id']))
    return bool((cur.fetchone() or {}).get('contemporaneous'))
