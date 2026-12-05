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
