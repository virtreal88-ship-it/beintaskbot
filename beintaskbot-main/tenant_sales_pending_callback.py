"""Redacted proof of a staff-confirmed callback still awaiting a native task."""
from datetime import timedelta

from tenant_ai_follow_up_store import _datetime
from tenant_linear_policy import TenantLinearError, identifier
from tenant_sales_risk_evidence import unmet_contact

GRACE=timedelta(minutes=10)


def read(cur, profile, sequence_id, *, activated_at):
    """Only an exact still-due staff-confirmed obligation, not model text.

    A pending initial AI suggestion, a failed/no-answer sequence, or a disputed
    provider snapshot does not prove that a customer callback was promised.
    """
    from tenant_ai_follow_up_live import _check
    from tenant_ai_tool_source import widget_origin
    from tenant_sales_follow_up_source import completion
    from tenant_platform_core import _json

    tenant,actor=profile['tenant_id'],profile['telegram_id']
    cur.execute("""SELECT f.*,o.id::text AS pending_id,o.created_at AS pending_at,now() AS checked
      FROM saas_ai_follow_up_live f JOIN saas_ai_tool_operations o
        ON (o.tenant_id,o.agent_id,o.id)=(f.tenant_id,f.agent_id,f.operation_id)
      WHERE f.tenant_id=%s::uuid AND f.id=%s::uuid AND f.actor_id=%s AND f.state='active'
        AND f.step_index=0 AND f.context->>'provider' IN ('connect','operator_widget')
        AND o.actor_id=f.actor_id AND o.state='pending' AND o.expires_at>now()
        AND o.resolved_at IS NULL AND o.tool_id='task.create' AND o.context->>'mode'='approval'
        AND o.context->>'sequence_id'=f.id::text
        AND o.context->>'sales_event_id'=f.context->>'sales_event_id'
        AND o.context->>'sales_task_id'=f.context->>'sales_task_id'
        AND o.context->'source'=f.context->'source'
        AND o.created_at>=%s AND o.created_at<=now()-interval '10 minutes'""",
        (tenant,identifier(sequence_id),actor,activated_at))
    item=cur.fetchone()
    if not item:
        return None
    route=item['context']
    try:
        typed=completion(cur,profile,route,route['sales_task_id'])
        if (typed['event']!='callback_requested' or typed['event_id']!=route['sales_event_id']
                or _datetime(item['pending_at'])<typed['at']):
            return None
        decision,config,_=_check(cur,item,profile)
        if decision.state!='ready' or config.get('sales_event')!='callback_requested':
            return None
        keys=('kind','provider','channel_id','conversation_id','lead_id')
        origin={key:route[key] for key in keys}
        if route['provider']=='operator_widget':
            revision=widget_origin(cur,tenant,actor,route,write=True)['source_revision']
            # Exact current, gap-free upstream head covers the callback check.
            cur.execute("""SELECT 1 FROM saas_widget_dialogs WHERE tenant_id=%s::uuid AND instance=%s::uuid
                AND chat_id=%s AND identity=%s AND visible AND state='accepted' AND operator_id=%s
                AND fetched_at=upstream_at AND before_id IS NULL AND active_snapshot IS NULL
                AND high_id=latest_in AND checked_at BETWEEN now()-interval '90 seconds' AND now()""",
                (tenant,route['channel_id'],route['lead_id'],route['conversation_id'],actor))
            if not cur.fetchone():
                return None
        else:
            revision=None
            # A direct Connect observation is not authoritative for a merged or
            # split route. Until that provenance is implemented, do not infer.
            from tenant_connect_dialog_equivalence import lead_members
            if [int(n) for n in lead_members(cur,tenant,route['channel_id'],route['lead_id'])]!=[route['lead_id']]:
                return None
    except TenantLinearError as error:
        if error.status>=500:
            raise
        return None
    cur.execute("""SELECT 1 FROM saas_crm_native_tasks n
      WHERE n.tenant_id=%s::uuid AND n.id<>%s::uuid AND n.origin @> %s::jsonb
        AND (%s::text IS NULL OR NOT (n.origin ? 'source_revision') OR n.origin->>'source_revision'=%s)
        AND ((n.status='open' AND n.archived_at IS NULL) OR n.created_at>=%s) LIMIT 1""",
        (tenant,route['sales_task_id'],_json(origin),revision,revision,typed['at']))
    if cur.fetchone():
        return None
    from tenant_sales_risk_evidence import _key
    pending,checked=_datetime(item['pending_at']),_datetime(item['checked'])
    scope=_key(tenant,route['provider'],route['channel_id'],route['conversation_id'],str(route['lead_id']),revision or '')
    fact=unmet_contact(tenant,{'kind':'callback_without_task','tenant_id':tenant,
        'proof_complete':True,'not_handled':True,'scope_key':scope,'message_id':item['pending_id'],
        'message_at':pending,'checked_through':checked},started_at=activated_at,checked_at=checked,grace=GRACE)
    return {**fact,'task_id':route['sales_task_id'],'completion_id':typed['event_id']} if fact else None


EVENT='sales_callback_pending'
_OPTED_IN="policy_key='sales_callback_monitor' AND value @> '{\"pending_task\":true}'"
TASK_URL="('/app?view=tasks&task_source=native&task_id='||t.id::text||'&task_tenant='||t.tenant_id::text)"
EVENT_KEY=f"('{EVENT}:'||t.id::text||':'||f.id::text||':'||o.id::text)"
# Cheap bounded preselection for both the producer and personal read. The
# full route/source/assignment/pending proof below uses local storage only.
CANDIDATES="""FROM saas_ai_follow_up_live f
 JOIN saas_ai_tool_operations o ON (o.tenant_id,o.agent_id,o.id)=(f.tenant_id,f.agent_id,f.operation_id)
 JOIN saas_crm_native_tasks t ON t.tenant_id=f.tenant_id AND t.id::text=f.context->>'sales_task_id'
 JOIN saas_tenants c ON c.id=t.tenant_id AND c.status='active'
 JOIN saas_tenant_members m ON (m.tenant_id,m.telegram_id)=(f.tenant_id,f.actor_id) AND m.active
 JOIN saas_tenant_workflow_policies g ON g.tenant_id=t.tenant_id AND g.policy_key='sales_callback_monitor'
    AND g.value @> '{"pending_task":true}'
"""
FILTER="""WHERE f.state='active' AND f.step_index=0 AND f.context->>'provider' IN ('connect','operator_widget')
 AND t.status='completed' AND t.archived_at IS NULL AND t.sales_outcome='callback'
 AND t.responsible_id=f.actor_id AND o.actor_id=f.actor_id
 AND o.state='pending' AND o.resolved_at IS NULL AND o.expires_at>now()
 AND o.created_at BETWEEN g.updated_at AND now()-interval '10 minutes'"""


def _verified(cur, profile, row):
    from tenant_policy import TenantPolicy
    from tenant_native_task_access import read_where
    policy=TenantPolicy(profile)
    if not (policy.allows_action('tasks','view') and policy.allows_action('dialogs','view')):
        return False
    clause,args=read_where(profile)
    cur.execute(f"""SELECT 1 FROM saas_crm_native_tasks t
      LEFT JOIN saas_crm_native_deals d ON (t.tenant_id,t.deal_id)=(d.tenant_id,d.id)
      WHERE t.id=%s::uuid AND t.responsible_id=%s AND ({clause})""",
      (row['task_id'],profile['telegram_id'],*args))
    if not cur.fetchone():
        return False
    fact=read(cur,profile,row['sequence_id'],activated_at=_datetime(row['updated_at']))
    return bool(fact and fact['task_id']==row['task_id'] and fact['message_id']==row['operation_id'])


_COLUMNS=f"""t.id::text AS task_id,f.tenant_id::text AS tenant,f.actor_id,
 f.id::text AS sequence_id,o.id::text AS operation_id,g.updated_at,
 {EVENT_KEY} AS event_key,{TASK_URL} AS target_url"""


def observe(cur, *, limit=20):
    """One staff bell per current receipt, never a message or external outbox."""
    from uuid import NAMESPACE_URL, uuid5
    from tenant_scoped_access_store import read_access_profile

    cur.execute(f"""SELECT {_COLUMNS} {CANDIDATES} {FILTER}
       AND NOT EXISTS(SELECT 1 FROM saas_tenant_notifications n WHERE n.tenant_id=f.tenant_id
         AND n.telegram_id=f.actor_id AND n.event_key={EVENT_KEY})
       ORDER BY o.created_at,o.id LIMIT %s""",(max(1,min(limit,50)),))
    found=0
    for row in cur.fetchall():
        tenant,actor=row['tenant'],row['actor_id']
        profile=read_access_profile(cur,tenant,actor)
        if not profile or not _verified(cur,profile,row):
            continue
        cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url)
          VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id""",
          (uuid5(NAMESPACE_URL,f'beintaskbot:{tenant}:{actor}:{row["event_key"]}'),tenant,actor,row['event_key'],
           'Təkrar zəng tapşırığı gözləyir','Təkrar zəng qeyd edilib, amma yeni tapşırıq hələ yaradılmayıb.',
           row['target_url']))
        found+=bool(cur.fetchone())
    return found


def visibility_sql(cur, policy):
    """Exact revalidation shared by list, count and read mutation."""
    if not (policy.allows_action('tasks','view') and policy.allows_action('dialogs','view')):
        return 'FALSE',[]
    tenant,actor=policy.profile['tenant_id'],policy.profile['telegram_id']
    cur.execute(f"SELECT 1 FROM saas_tenant_workflow_policies WHERE tenant_id=%s::uuid AND {_OPTED_IN}",(tenant,))
    if not cur.fetchone():
        return 'FALSE',[]
    cur.execute(f"""SELECT {_COLUMNS},n.id::text AS notification_id {CANDIDATES}
       JOIN saas_tenant_notifications n ON n.tenant_id=f.tenant_id AND n.telegram_id=f.actor_id
          AND n.event_key={EVENT_KEY} AND n.target_url={TASK_URL}
       {FILTER} AND f.tenant_id=%s::uuid AND f.actor_id=%s
       ORDER BY o.created_at DESC,o.id LIMIT 50""",(tenant,actor))
    visible=[row['notification_id'] for row in cur.fetchall() if _verified(cur,policy.profile,row)]
    return ('p.id=ANY(%s::uuid[])',[visible]) if visible else ('FALSE',[])
