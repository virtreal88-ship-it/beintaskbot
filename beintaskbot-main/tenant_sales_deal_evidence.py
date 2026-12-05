"""Bounded related CRM evidence without duplicating conversation content."""
from datetime import datetime

from tenant_crm_native_access import CRMAccessError,current_access,scoped_sql
from tenant_linear_policy import TenantLinearError,identifier
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy


MAX_EVENTS=50


def _tasks(cur,tenant,deal):
    # Same exact one-hop authority as tenant_native_task_links.linked_tasks:
    # ordinary R of this deal authorizes these directly related task records only.
    cur.execute("""SELECT e.id::text,e.kind,e.at
        FROM saas_crm_native_tasks t
        CROSS JOIN LATERAL (VALUES
            (t.id,'task_created',t.created_at),(t.id,'task_completed',t.completed_at)
        ) AS e(id,kind,at)
        WHERE t.tenant_id=%s::uuid AND t.deal_id=%s::uuid
          AND t.archived_at IS NULL AND e.at IS NOT NULL
        ORDER BY e.at DESC,e.id DESC LIMIT %s""",(tenant,deal,MAX_EVENTS+1))
    return cur.fetchall()


def _ai(cur,profile,tenant,deal):
    # Agent/document view never follows from deal access. Only confirmed
    # metadata about this exact deal is projected, not prompts or decisions.
    if not TenantPolicy(profile).allows_action('ai_agents','view'):
        return []
    cur.execute("SELECT to_regclass('saas_ai_tool_operations') IS NOT NULL AS ready")
    if not cur.fetchone()['ready']:
        return []
    scope,args=scoped_sql(profile,'ai_agents','view','a')
    cur.execute(f"""SELECT o.id::text,o.tool_id,o.resolved_at AS at
        FROM saas_ai_tool_operations o JOIN saas_ai_agents a
          ON (a.tenant_id,a.id)=(o.tenant_id,o.agent_id)
        WHERE o.tenant_id=%s::uuid AND o.result->>'deal_id'=%s
          AND o.tool_id IN ('deal.create','deal.move','deal.assign') AND o.state='applied'
          AND o.resolved_at IS NOT NULL AND a.archived_at IS NULL AND ({scope})
        ORDER BY o.resolved_at DESC,o.id DESC LIMIT %s""",[tenant,deal,*args,MAX_EVENTS+1])
    kinds={'deal.create':'ai_deal_created','deal.move':'ai_deal_stage','deal.assign':'ai_deal_responsible'}
    return [{'at':r['at'],'id':r['id'],'kind':kinds[r['tool_id']]} for r in cur.fetchall()]


def _cases(cur,profile,tenant,deal):
    from tenant_support_access import policy_access,predicate,require
    try:
        _,_,policy=policy_access(cur,profile)
    except TenantLinearError as error:
        if error.status in (403,404):return []
        raise
    where,args=predicate(policy,'view','s')
    cur.execute(f"""SELECT s.id::text,'case_opened' AS kind,s.created_at AS at
      FROM saas_support_tickets s WHERE s.tenant_id=%s::uuid AND ({where}) AND (
        EXISTS (SELECT 1 FROM saas_crm_native_tasks t
          WHERE t.tenant_id=s.tenant_id AND t.deal_id=%s::uuid AND t.archived_at IS NULL
            AND t.origin->>'kind'='case' AND t.origin->>'id'=s.id::text)
        OR EXISTS (SELECT 1 FROM saas_external_document_edges e
          WHERE e.tenant_id=s.tenant_id AND e.left_kind='deal' AND e.left_id=%s::uuid
            AND e.right_kind='ticket' AND e.right_id=s.id))
      ORDER BY s.created_at DESC,s.id DESC LIMIT %s""",[tenant,*args,deal,deal,MAX_EVENTS+1])
    visible=[]
    for row in cur.fetchall():
        try:
            require(cur,profile,row['id'])
        except TenantLinearError as error:
            if error.status not in (403,404):raise
        else:
            visible.append(row)
    return visible


def _connect_activity(cur,profile,tenant,deal):
    # A scoped read of one message/episode does not grant the rest of the chat.
    from tenant_sales_deal_sources import _connect_route
    route=_connect_route(cur,profile,deal,ordinary=True)
    if not route:return []
    channel,thread,lead=route['channel_id'],route['conversation_id'],route['lead_id']
    cur.execute("""SELECT m.id::text,m.message_type AS kind,COALESCE(m.happened_at,m.created_at) AS at
      FROM saas_crm_messages m WHERE m.tenant_id=%s::uuid AND m.channel=%s AND m.kommo_lead_id=%s
        AND m.direction='system' AND m.message_type IN ('call_missed','call_rejected','call_observed')
        AND m.raw->>'message_deleted' IS DISTINCT FROM 'true'
      ORDER BY COALESCE(m.happened_at,m.created_at) DESC,m.id DESC LIMIT %s""",
      (tenant,'connect:'+channel,lead,MAX_EVENTS+1))
    calls=cur.fetchall()
    cur.execute("SELECT to_regclass('saas_dialog_internal_comments') IS NOT NULL AS ready")
    notes=[]
    if cur.fetchone()['ready']:
        cur.execute("""SELECT c.id::text,'staff_comment' AS kind,c.created_at AS at FROM saas_dialog_internal_comments c
          WHERE c.tenant_id=%s::uuid AND c.provider='connect' AND c.channel_id=%s
            AND c.conversation_id=%s AND c.lead_id=%s ORDER BY c.created_at DESC,c.id DESC LIMIT %s""",
          (tenant,channel,thread,lead,MAX_EVENTS+1))
        notes=cur.fetchall()
    return [{**row,'route':route} for row in [*calls,*notes]]


def _stamp(value):
    return datetime.fromisoformat(value) if isinstance(value,str) else value


def read(tenant,actor,deal_id):
    deal=identifier(deal_id)
    with _connect() as conn,conn.cursor() as cur:
        profile=current_access(cur,tenant,actor,'deals','view')
        where,args=scoped_sql(profile,'deals','view','d')
        cur.execute(f"""SELECT d.channel_id,d.conversation_id FROM saas_crm_native_deals d WHERE d.tenant_id=%s::uuid
            AND d.id=%s::uuid AND d.archived_at IS NULL AND ({where}) FOR SHARE OF d""",
            [tenant,deal,*args])
        current=cur.fetchone()
        if not current:
            raise CRMAccessError('deal_unavailable',404)
        rows=[*_tasks(cur,tenant,deal),*_ai(cur,profile,tenant,deal),
              *_cases(cur,profile,tenant,deal),*_connect_activity(cur,profile,tenant,current)]
    events=sorted(rows,key=lambda r:(_stamp(r['at']),r['id'],r['kind']),reverse=True)
    return {'limited':len(events)>MAX_EVENTS,'events':[
        {'at':_stamp(r['at']).isoformat(),'id':r['id'],'kind':r['kind'],
         **({'route':r['route']} if 'route' in r else {})} for r in events[:MAX_EVENTS]]}
