"""Authoritative evidence for a repeated sales contact on the website widget."""
from datetime import timedelta
from hashlib import sha256
import json

from tenant_ai_follow_up_store import _datetime
from tenant_ai_tool_source import widget_origin
from tenant_linear_policy import TenantLinearError
from tenant_sales_follow_up_source import completion
from tenant_sales_risk_evidence import unmet_contact

GRACE = timedelta(minutes=10)


def read(cur, profile, route, task_id, *, activated_at):
    """Return redacted evidence only for a previously handled, assigned sales task.

    Reuse the worker's exact first completion and current widget authorization.
    A stale snapshot, incomplete sync or missing first-seen proof is not absence
    of a reply. The caller must re-run this check under current owner/task ACL
    before displaying a notification.
    """
    if route.get('provider') != 'operator_widget':
        return None
    tenant, actor = profile['tenant_id'], profile['telegram_id']
    try:
        origin = widget_origin(cur, tenant, actor, route, write=True)
        handled = completion(cur, profile, route, task_id)
    except TenantLinearError as error:
        if error.status >= 500:
            raise
        return None
    args = (tenant, route['channel_id'], route['lead_id'], route['conversation_id'])
    cur.execute("""SELECT d.latest_in,d.revision,s.generation,now() AS checked
      FROM saas_widget_dialogs d JOIN saas_widget_sources s USING (tenant_id,instance)
      WHERE (d.tenant_id,d.instance,d.chat_id,d.identity)=(%s,%s,%s,%s)
        AND d.visible AND d.state='accepted' AND d.operator_id=%s AND d.upstream_status='open'
        AND d.before_id IS NULL AND d.active_snapshot IS NULL AND d.fetched_at=d.upstream_at
        AND d.high_id=d.latest_in
        AND d.checked_at BETWEEN now()-interval '90 seconds' AND now()
        AND s.refreshed_at BETWEEN now()-interval '90 seconds' AND now()
      FOR SHARE OF d,s""", (*args, actor))
    head = cur.fetchone()
    if not head:
        return None
    cur.execute("""SELECT mid,sender,at,first_seen_at,first_seen_generation,first_seen_revision
      FROM saas_widget_messages WHERE (tenant_id,instance,chat_id,identity)=(%s,%s,%s,%s)
        AND sender IN ('client','operator') ORDER BY mid DESC LIMIT 2 FOR SHARE""", args)
    messages = cur.fetchall()
    if len(messages)!=2 or messages[0]['mid']!=head['latest_in']:
        return None
    checked = _datetime(head['checked'])
    after = max(handled['at'], activated_at)
    for row in messages:
        if (row['sender']!='client' or row['first_seen_generation']!=head['generation']
                or row['first_seen_revision']!=head['revision'] or not row['first_seen_at']
                or not after < _datetime(row['at']) <= _datetime(row['first_seen_at']) <= checked):
            return None
    newest, older = messages
    if (_datetime(newest['first_seen_at']) + GRACE > checked
            or _datetime(newest['at']) < _datetime(older['at'])):
        return None
    # Suppress an open or previously acted-on obligation on this exact route.
    # Missing generation on an otherwise matching native task is ambiguous,
    # so it suppresses the signal rather than making a false missing-task claim.
    cur.execute("""SELECT 1 FROM saas_crm_native_tasks n
      WHERE n.tenant_id=%s AND n.id<>%s::uuid AND n.origin @> %s::jsonb
        AND (NOT (n.origin ? 'source_revision') OR n.origin->>'source_revision'=%s)
        AND ((n.status='open' AND n.archived_at IS NULL)
             OR n.updated_at>=%s) LIMIT 1""",
      (tenant, task_id, json.dumps({key:origin[key] for key in (
          'kind','provider','channel_id','lead_id','conversation_id')}),
       origin['source_revision'], handled['at']))
    if cur.fetchone():
        return None
    scope = sha256(json.dumps([route['channel_id'], route['lead_id'],
        route['conversation_id'], origin['source_revision']], separators=(',', ':')).encode()).hexdigest()
    return unmet_contact(tenant, {
        'kind':'repeat_inbound_unhandled','tenant_id':tenant,
        'proof_complete':True,'not_handled':True,'scope_key':scope,
        'message_id':str(newest['mid']),'message_at':_datetime(newest['at']),
        'checked_through':checked
    },started_at=activated_at,checked_at=checked,grace=GRACE)


POLICY_KEY='sales_repeat_monitor'
EVENT='sales_widget_repeat'
TASK_URL="('/app?view=tasks&task_source=native&task_id='||t.id::text||'&task_tenant='||t.tenant_id::text)"
EVENT_KEY=f"('{EVENT}:'||t.id::text||':'||d.latest_in::text)"
ORIGIN_MATCH="""t.origin @> jsonb_build_object('kind','dialog','provider','operator_widget',
          'channel_id',d.instance::text,'lead_id',d.chat_id,'conversation_id',d.identity)"""
PROOF_SQL='''d.visible AND d.state='accepted' AND d.operator_id=t.responsible_id
    AND d.upstream_status='open' AND d.before_id IS NULL AND d.active_snapshot IS NULL
    AND d.fetched_at=d.upstream_at AND d.high_id=d.latest_in
    AND d.checked_at BETWEEN now()-interval '90 seconds' AND now()
    AND s.refreshed_at BETWEEN now()-interval '90 seconds' AND now()
    AND t.origin->>'source_revision'=encode(sha256(convert_to(s.generation || ':' || d.chat_id::text || ':' || d.identity,'UTF8')),'hex')
    AND g.policy_key='sales_repeat_monitor' AND g.value @> '{"widget":true}'
    AND t.status='completed' AND t.archived_at IS NULL AND t.sales_handoff IS NOT NULL
    AND t.sales_outcome IN ('no_answer','callback')
    AND EXISTS(SELECT 1 FROM saas_tenant_audit_events a
        WHERE a.tenant_id=t.tenant_id AND a.entity_type='native_task' AND a.entity_id=t.id::text
          AND a.actor_telegram_id=t.responsible_id AND a.action='task_completed'
          AND a.created_at=t.completed_at AND a.payload->>'previous_status'='open'
          AND a.payload->>'status'='completed' AND a.payload->>'sales_outcome'=t.sales_outcome
          AND NOT EXISTS(SELECT 1 FROM saas_tenant_audit_events prior
              WHERE prior.tenant_id=a.tenant_id AND prior.entity_type=a.entity_type
                AND prior.entity_id=a.entity_id AND prior.action=a.action
                AND prior.payload->>'previous_status'='open' AND prior.created_at<a.created_at))
    AND (SELECT count(*)=2 AND bool_and((r.sender='client'
          AND r.first_seen_generation=s.generation AND r.first_seen_revision=d.revision
          AND r.at>greatest(t.completed_at,g.updated_at) AND r.at<=r.first_seen_at
          AND r.first_seen_at<=now()-interval '10 minutes') IS TRUE) AND max(r.mid)=d.latest_in
          AND max(r.at) FILTER(WHERE r.mid=d.latest_in)>=max(r.at) FILTER(WHERE r.mid<>d.latest_in)
         FROM (SELECT mid,sender,at,first_seen_generation,first_seen_revision,first_seen_at
           FROM saas_widget_messages r WHERE (r.tenant_id,r.instance,r.chat_id,r.identity)=
              (d.tenant_id,d.instance,d.chat_id,d.identity) AND r.sender IN ('client','operator')
           ORDER BY mid DESC LIMIT 2) r)
    AND NOT EXISTS(SELECT 1 FROM saas_crm_native_tasks n
        WHERE n.tenant_id=t.tenant_id AND n.id<>t.id
          AND n.origin @> jsonb_build_object('kind','dialog','provider','operator_widget',
            'channel_id',d.instance::text,'lead_id',d.chat_id,'conversation_id',d.identity)
          AND (NOT (n.origin ? 'source_revision') OR n.origin->>'source_revision'=t.origin->>'source_revision')
          AND ((n.status='open' AND n.archived_at IS NULL) OR n.updated_at>=t.completed_at))'''


def _opted_in(cur, tenant):
    cur.execute("""SELECT 1 FROM saas_tenant_workflow_policies WHERE tenant_id=%s::uuid
        AND policy_key='sales_repeat_monitor' AND value @> '{"widget":true}'""",(tenant,))
    return bool(cur.fetchone())


def observe(cur, *, limit=20):
    """Check bounded eligible widget work; no external notifications or sends."""
    from uuid import NAMESPACE_URL, uuid5
    from tenant_operator_widget_sync import enabled
    from tenant_operator_widget_queue import source
    from tenant_scoped_access_store import read_access_profile
    tenant=enabled()
    if not tenant or not _opted_in(cur,tenant):
        return 0
    cur.execute("""SELECT to_regclass('saas_widget_dialogs') IS NOT NULL
        AND to_regclass('saas_widget_sources') IS NOT NULL AS ready""")
    if not cur.fetchone()['ready']:
        return 0
    cur.execute(f"""SELECT t.id::text AS task_id,t.responsible_id AS actor,d.instance::text AS instance,
          d.chat_id,d.identity,d.latest_in,g.updated_at,{EVENT_KEY} AS event_key,{TASK_URL} AS target_url
        FROM saas_tenant_workflow_policies g JOIN saas_tenants c ON c.id=g.tenant_id AND c.status='active'
        JOIN saas_crm_native_tasks t ON t.tenant_id=c.id
        JOIN saas_tenant_members m ON (m.tenant_id,m.telegram_id)=(c.id,t.responsible_id) AND m.active
        JOIN saas_widget_dialogs d ON d.tenant_id=t.tenant_id AND {ORIGIN_MATCH}
        JOIN saas_widget_sources s ON (s.tenant_id,s.instance)=(d.tenant_id,d.instance)
        WHERE t.tenant_id=%s::uuid AND {PROOF_SQL}
          AND NOT EXISTS(SELECT 1 FROM saas_tenant_notifications n
            WHERE n.tenant_id=t.tenant_id AND n.telegram_id=t.responsible_id AND n.event_key={EVENT_KEY})
        ORDER BY d.checked_at DESC,t.id LIMIT %s""",(tenant,limit))
    found=0
    for row in cur.fetchall():
        actor=row['actor']
        profile=read_access_profile(cur,tenant,actor)
        current_source=source(cur,profile) if profile else None
        if current_source!=(row['instance'],True):
            continue
        route={'kind':'dialog','provider':'operator_widget','channel_id':row['instance'],
               'lead_id':row['chat_id'],'conversation_id':row['identity']}
        proof=read(cur,profile,route,row['task_id'],activated_at=_datetime(row['updated_at']))
        if not proof or proof['message_id']!=str(row['latest_in']):
            continue
        cur.execute("""INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url)
          VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id""",
          (uuid5(NAMESPACE_URL,f'beintaskbot:{tenant}:{actor}:{row["event_key"]}'),tenant,actor,row['event_key'],
           'Müştəri yenidən yazıb','Satış dialoqunda cavabsız təkrar müraciət var. Tapşırığı yoxlayın.',row['target_url']))
        found+=bool(cur.fetchone())
    return found


def visibility_sql(cur, policy):
    from tenant_operator_widget_queue import source, guard
    from tenant_native_task_access import read_where
    if not (policy.allows_action('dialogs','view') and policy.allows_action('tasks','view')):
        return 'FALSE',[]
    from tenant_operator_widget_sync import enabled
    tenant=str(policy.profile['tenant_id'])
    if enabled()!=tenant or not _opted_in(cur,tenant):
        return 'FALSE',[]
    binding=source(cur,policy.profile)
    if not binding or binding[1] is not True or not guard(cur,policy.profile['tenant_id']).enforced:
        return 'FALSE',[]
    boundary, args=read_where(policy.profile)
    return f"""EXISTS(SELECT 1 FROM saas_crm_native_tasks t
      JOIN saas_tenants c ON c.id=t.tenant_id AND c.status='active'
      JOIN saas_tenant_workflow_policies g ON g.tenant_id=t.tenant_id
      JOIN saas_widget_dialogs d ON d.tenant_id=t.tenant_id AND {ORIGIN_MATCH}
      JOIN saas_widget_sources s ON (s.tenant_id,s.instance)=(d.tenant_id,d.instance)
      LEFT JOIN saas_crm_native_deals deal ON (deal.tenant_id,deal.id)=(t.tenant_id,t.deal_id)
      WHERE t.id::text=split_part(p.event_key,':',2) AND t.tenant_id=p.tenant_id
        AND t.responsible_id=p.telegram_id AND d.instance=%s::uuid
        AND p.event_key={EVENT_KEY} AND p.target_url={TASK_URL}
        AND {PROOF_SQL} AND ({boundary.replace('d.', 'deal.')}))""",[binding[0],*args]
