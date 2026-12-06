"""Opt-in CRM Follow-ups for live dialogues.

Scheduling uses the same policy as simulation. A due step offers the ordinary
CRM tool approval, and advances only from that tool's durable receipt.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from tenant_ai_agent_runtime_flags import enabled
from tenant_ai_crm_tool_runtime import (_actor_policy,_allowed_tools,_facts,_message,_operation_key,
                                       _reserve,active_agent,route_state,run_automatic_tick)
from tenant_ai_tool_source import lock_source,make_route,read_remote_source
from tenant_ai_follow_up_policy import CRM_STEPS
from tenant_ai_follow_up_policy import FollowUpFacts, FollowUpProgress, decide
from tenant_ai_follow_up_store import _datetime
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect, _json


class FollowUpNotDue(TenantLinearError):
    def __init__(self,due_at):
        super().__init__('ai_follow_up_not_due',409)
        self.due_at=due_at


def provision(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_ai_follow_up_live (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, id UUID NOT NULL, scenario_id UUID NOT NULL,
      actor_id BIGINT NOT NULL, channel_id UUID NOT NULL, conversation_id TEXT NOT NULL,
      source_id TEXT NOT NULL, context JSONB NOT NULL, scenario_version INTEGER NOT NULL,
      state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','stopped','complete','cancelled')),
      reason TEXT NOT NULL DEFAULT '', step_index INTEGER NOT NULL DEFAULT 0,
      last_step_at TIMESTAMPTZ NOT NULL DEFAULT now(), check_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      operation_id UUID NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id,agent_id,id),
      UNIQUE (tenant_id,agent_id,scenario_id,channel_id,conversation_id,source_id),
      FOREIGN KEY (tenant_id,agent_id,scenario_id)
        REFERENCES saas_ai_follow_up_scenarios (tenant_id,agent_id,id) ON DELETE CASCADE)""")
    cur.execute("ALTER TABLE saas_ai_follow_up_live ADD COLUMN IF NOT EXISTS previous_operation_id UUID")
    cur.execute("""SELECT atttypid='uuid'::regtype AS old FROM pg_attribute
      WHERE attrelid='saas_ai_follow_up_live'::regclass AND attname='source_id' AND NOT attisdropped""")
    if cur.fetchone()['old']:
        cur.execute("ALTER TABLE saas_ai_follow_up_live ALTER COLUMN source_id TYPE TEXT USING source_id::text")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_ai_follow_up_live_active_idx
      ON saas_ai_follow_up_live (tenant_id,agent_id,scenario_id,channel_id,conversation_id)
      WHERE state='active'""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_ai_follow_up_live_sales_event_idx
      ON saas_ai_follow_up_live (tenant_id,source_id)
      WHERE context ? 'sales_event_id'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_ai_follow_up_live_due_idx
      ON saas_ai_follow_up_live (check_at,id) WHERE state='active'""")


def _connect_sales_assignment(cur,tenant,actor,route):
    from tenant_dialog_lifecycle import enabled as enforced, _row
    if not enforced(cur,tenant):
        return None
    row=_row(cur,tenant,route['channel_id'],route['conversation_id'])
    if not row or row['state']!='accepted' or row['operator_id']!=actor:
        raise TenantLinearError('ai_follow_up_live_unavailable',409)
    return [str(row['id']),row['revision']]


def _admit(cur,profile,route,evidence=None,*,sales_task=False):
    if not enabled('AI_AGENTS_ENABLED'):
        raise TenantLinearError('ai_follow_up_live_unavailable',409)
    # On Direct the workflow lock precedes the agent binding lock, as it does for reassignment.
    state=route_state(cur,profile['tenant_id'],route,evidence) if route['provider']=='instagram' else None
    tenant,actor,_,agent=active_agent(cur,profile,route,respect_schedule=False)
    grants=_allowed_tools(cur,tenant,agent['id'])
    if state is None:
        state=route_state(cur,tenant,route,evidence)
    if sales_task and route['provider']=='instagram':
        if evidence.get('actor')!=actor:
            raise TenantLinearError('ai_follow_up_live_unavailable',409)
        cur.execute("""SELECT state,reason,revision FROM saas_ai_conversation_state WHERE tenant_id=%s
          AND provider='instagram' AND channel_id=%s AND conversation_id=%s FOR SHARE""",
            (tenant,route['source_revision'],route['conversation_id']))
        ownership=cur.fetchone() or {}
        if (ownership.get('state')=='paused' or ownership.get('state')=='human'
                and ownership.get('reason') not in ('instagram_staff_accepted','instagram_staff_replied')):
            raise TenantLinearError('ai_follow_up_live_unavailable',409)
        state={**state,'revision':state['revision']+':'+str(ownership.get('revision',0))}
    if sales_task and route['provider']=='tiktok' and (
            not evidence or evidence.get('actor')!=actor
            or (evidence.get('proof') or {}).get('source_revision')!=route.get('source_revision')):
        raise TenantLinearError('ai_follow_up_live_unavailable',409)
    assignment=_connect_sales_assignment(cur,tenant,actor,route) if sales_task and route['provider']=='connect' else None
    task_during_takeover=assignment is not None and state.get('reason') in ('operator_accepted','manager_replied')
    if (not state and route['provider'] in ('tiktok','instagram')
            or state.get('state')=='paused'
            or (state.get('state')=='human' and state.get('reason')!='manual_mode' and not task_during_takeover)):
        raise TenantLinearError('ai_follow_up_live_unavailable',409)
    return tenant,actor,agent,grants,state.get('revision'),assignment


def _task_scenarios(cur,tenant,agent,actor,grants,provider,*,sales_event=None):
    from tenant_ai_crm_adapters import PERMISSIONS
    cur.execute("""SELECT id::text,version,config,updated_at FROM saas_ai_follow_up_scenarios
        WHERE tenant_id=%s AND agent_id=%s AND config @> '{"enabled":true}'
          AND config->>'sales_event' IS NOT DISTINCT FROM %s::text
        ORDER BY updated_at DESC,id LIMIT 50""", (tenant,agent,sales_event))
    rows=cur.fetchall()
    policy=_actor_policy(cur,tenant,actor)
    return [row for row in rows if not (row['config']['steps'][0]['kind']=='deal.assign'
        and (grants.get('deal.assign')!='approval' or row['config']['steps'][0]['parameters'].get('target')!='existing')) and all(
        (kind:=step['kind']) in CRM_STEPS and grants.get(kind) in ('approval','automatic')
        and (kind!='case.create' or provider!='operator_widget')
        and policy.allows_action(*PERMISSIONS[kind])
        for step in row['config']['steps'])]


def _dialog_rows(cur,tenant,agent,actor,route):
    cur.execute("""SELECT f.id::text,f.state,f.reason,f.step_index,f.check_at,f.operation_id::text,
          s.config->>'name' AS name,o.state AS operation_state,o.tool_id,o.context->>'mode' AS operation_mode,
          (o.tool_id='deal.assign' AND o.context->>'previous_operation' IS NULL) AS requires_deal_selection,
          COALESCE(o.arguments->>'text',o.arguments->>'name',o.arguments->>'title',o.arguments->>'status') AS task_text
        FROM saas_ai_follow_up_live f JOIN saas_ai_follow_up_scenarios s
          ON (s.tenant_id,s.agent_id,s.id)=(f.tenant_id,f.agent_id,f.scenario_id)
        LEFT JOIN saas_ai_tool_operations o ON (o.tenant_id,o.agent_id,o.id)=(f.tenant_id,f.agent_id,f.operation_id)
        WHERE f.tenant_id=%s AND f.agent_id=%s AND f.actor_id=%s
          AND f.channel_id=%s AND f.conversation_id=%s AND f.context->>'provider'=%s
          AND (%s!='instagram' OR f.context->>'source_revision'=%s)
        ORDER BY (f.state='active') DESC,f.created_at DESC,f.id LIMIT 12""",
        (tenant,agent,actor,route['channel_id'],route['conversation_id'],route['provider'],
         route['provider'],route.get('source_revision')))
    return [dict(row) for row in cur.fetchall()]


async def execute_request(profile,data):
    evidence=None
    if data.get('provider')=='tiktok' and data.get('action') in ('list_sales','start_sales'):
        from tenant_tiktok_sales_evidence import read
        evidence=await read(profile,_route(data))
    elif data.get('provider') in ('tiktok','instagram'):
        evidence=await read_remote_source(profile,_route(data))
    return await asyncio.to_thread(execute,profile,data,evidence=evidence)


def _route(data):
    return make_route(data.get('provider'),data.get('channel_id'),data.get('conversation_id'),data.get('lead_id'))


def execute(profile,data,*,evidence=None):
    fields={'provider','channel_id','conversation_id','lead_id','action'}
    action = data.get('action')
    extra = {'list':set(),'start':{'scenario_id','scenario_version'},'cancel':{'sequence_id'}}
    if data.get('provider') in ('connect','instagram','operator_widget','tiktok'):
        extra.update(list_sales={'task_id'},start_sales={'task_id','scenario_id','scenario_version'})
    if data.get('provider')=='instagram':
        fields.add('source_revision')
        extra['start'].update(('revision','source_message_id'))
    if not isinstance(action,str) or action not in extra or set(data)!=fields|extra[action]:
        raise TenantLinearError('ai_follow_up_live_invalid_request',400)
    route = _route(data)
    if route['provider']=='instagram':
        if (not evidence or evidence['proof']['source_revision']!=data['source_revision']
                or action=='start' and (type(data['revision']) is not int or data['revision']!=evidence['work_revision']
                or data['source_message_id']!=(evidence.get('message') or {}).get('id'))):
            raise TenantLinearError('ai_follow_up_changed',409)
        route['source_revision']=data['source_revision']
    if route['provider']=='tiktok' and action in ('list_sales','start_sales'):
        if (not evidence or evidence.get('actor')!=profile.get('telegram_id')
                or any(evidence['proof'].get(k)!=route[k] for k in ('provider','channel_id','conversation_id'))):
            raise TenantLinearError('ai_follow_up_changed',409)
        route['source_revision']=evidence['proof']['source_revision']
    with _connect() as conn, conn.cursor() as cur:
        tenant=identifier(profile.get('tenant_id'))
        lock_source(cur,tenant,route)
        task_flow=action in ('list_sales','start_sales')
        tenant,actor,agent,grants,revision,assignment = _admit(cur,profile,route,evidence,sales_task=task_flow)
        sales=None
        if task_flow:
            from tenant_sales_follow_up_source import completion
            sales=completion(cur,profile,route,data['task_id'])
        scenarios = _task_scenarios(cur,tenant,agent['id'],actor,grants['grants'],route['provider'],
                                    sales_event=sales['event'] if sales else None)
        receipt=None
        if sales:
            from tenant_sales_follow_up_source import source_seen_before
            sales_message=_message(cur,tenant,route,evidence)
            if not source_seen_before(cur,tenant,sales_message,sales['at'],route=route,evidence=evidence):
                raise TenantLinearError('ai_follow_up_changed',409)
            scenarios=[row for row in scenarios if sales['at'] >= _datetime(row['updated_at'])]
            cur.execute("""SELECT id::text,state FROM saas_ai_follow_up_live WHERE tenant_id=%s AND source_id=%s
                 AND context ? 'sales_event_id' AND agent_id=%s AND channel_id=%s AND conversation_id=%s AND actor_id=%s""",
                (tenant,'sales:'+sales['event_id'],agent['id'],route['channel_id'],route['conversation_id'],actor))
            receipt=cur.fetchone()
        if action in ('start','start_sales'):
            chosen = identifier(data['scenario_id'])
            version = data.get('scenario_version')
            if type(version) is not int:
                raise TenantLinearError('ai_follow_up_changed',409)
            selected = next((row for row in scenarios if row['id']==chosen and row['version']==version),None)
            message = sales_message if sales else _message(cur,tenant,route,evidence)
            if not selected or not message:
                raise TenantLinearError('ai_follow_up_changed',409)
            context={**route,'source':message,'facts':_facts(cur,tenant,route,evidence,actor=actor),'ai_revision':revision,
                     'agent_version':agent['version'],'grants_version':grants['version']}
            if sales:
                context.update(sales_task_id=identifier(data['task_id']),sales_event_id=sales['event_id'],
                               sales_assignment=assignment)
            cur.execute("""INSERT INTO saas_ai_follow_up_live
                (tenant_id,agent_id,id,scenario_id,actor_id,channel_id,conversation_id,source_id,context,scenario_version,last_step_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,COALESCE(%s::timestamptz,now())) ON CONFLICT DO NOTHING""",
                (tenant,agent['id'],uuid4(),chosen,actor,route['channel_id'],route['conversation_id'],
                 'sales:'+sales['event_id'] if sales else message['id'],_json(context),version,sales['at'] if sales else None))
            if sales:
                cur.execute("""SELECT id::text,state FROM saas_ai_follow_up_live
                    WHERE tenant_id=%s AND agent_id=%s AND scenario_id=%s AND channel_id=%s AND conversation_id=%s
                      AND source_id=%s AND actor_id=%s AND scenario_version=%s""",
                    (tenant,agent['id'],chosen,route['channel_id'],route['conversation_id'],
                     'sales:'+sales['event_id'],actor,version))
                receipt=cur.fetchone()
                if not receipt:
                    raise TenantLinearError('ai_follow_up_changed',409)
        elif action=='cancel':
            ident=identifier(data['sequence_id'])
            cur.execute("""UPDATE saas_ai_follow_up_live SET state='cancelled',reason='cancelled_by_staff'
              WHERE tenant_id=%s AND agent_id=%s AND id=%s AND actor_id=%s AND channel_id=%s
                AND conversation_id=%s AND context->>'provider'=%s AND state='active'
                AND (%s!='instagram' OR context->>'source_revision'=%s) RETURNING operation_id""",
              (tenant,agent['id'],ident,actor,route['channel_id'],route['conversation_id'],route['provider'],
               route['provider'],route.get('source_revision')))
            current=cur.fetchone()
            if current:
                _cancel_operation(cur,tenant,current['operation_id'])
        if receipt and grants['grants'].get('task.create') in ('approval','automatic'):
            from tenant_ai_crm_adapters import PERMISSIONS
            may_approve=_actor_policy(cur,tenant,actor).allows_action(*PERMISSIONS['task.create'])
            cur.execute("""SELECT o.id::text AS approval_id,o.arguments->>'text' AS approval_text
                FROM saas_ai_follow_up_live f JOIN saas_ai_tool_operations o
                  ON (o.tenant_id,o.agent_id,o.id)=(f.tenant_id,f.agent_id,f.operation_id)
                WHERE f.tenant_id=%s AND f.agent_id=%s AND f.id=%s
                  AND f.actor_id=%s AND o.actor_id=f.actor_id AND f.state='active' AND %s
                  AND f.context->'sales_assignment' IS NOT DISTINCT FROM %s::jsonb
                  AND f.context->>'ai_revision' IS NOT DISTINCT FROM %s::text
                  AND f.scenario_version=(SELECT version FROM saas_ai_follow_up_scenarios
                    WHERE (tenant_id,agent_id,id)=(f.tenant_id,f.agent_id,f.scenario_id)
                      AND config @> '{"enabled":true}')
                  AND o.tool_id='task.create' AND o.context->>'mode'='approval'
                  AND o.state='pending' AND o.expires_at>now()""",
                        (tenant,agent['id'],receipt['id'],actor,may_approve,_json(assignment),revision))
            pending=cur.fetchone()
            if pending:
                receipt={**receipt,**pending}
        return {'scenarios':[{'id':row['id'],'name':row['config']['name'],'version':row['version'],
                              'condition':row['config']['condition']} for row in scenarios],
                'sequences':[] if task_flow else _dialog_rows(cur,tenant,agent['id'],actor,route),
                **({'sales_sequence':dict(receipt)} if receipt else {})}


def _cancel_operation(cur,tenant,operation):
    if operation:
        cur.execute("""UPDATE saas_ai_tool_operations SET state='cancelled',resolved_at=now()
          WHERE tenant_id=%s AND id=%s AND state='pending'""", (tenant,operation))


def _check(cur, row, profile, *, at_approval=False,evidence=None):
    route=row['context']
    tenant,actor,agent,grants,revision,assignment=_admit(cur,profile,route,evidence,sales_task=bool(route.get('sales_task_id')))
    cur.execute("""SELECT version,config FROM saas_ai_follow_up_scenarios
      WHERE tenant_id=%s AND agent_id=%s AND id=%s FOR SHARE""", (tenant,row['agent_id'],row['scenario_id']))
    scenario=cur.fetchone()
    if at_approval and scenario and scenario['version']==row['scenario_version']:
        steps=scenario['config']['steps']
        if row['step_index']<len(steps) and grants['grants'].get(steps[row['step_index']]['kind'],'denied')=='denied':
            raise TenantLinearError('ai_follow_up_permission_required',403)
    if (agent['id']!=str(row['agent_id']) or agent['version']!=route['agent_version']
            or grants['version']!=route['grants_version'] or revision!=route['ai_revision']
            or not scenario or scenario['version']!=row['scenario_version']):
        raise TenantLinearError('ai_follow_up_changed',409)
    config=scenario['config']
    if config.get('sales_event'):
        from tenant_sales_follow_up_source import completion,source_seen_before
        evidence_row=completion(cur,profile,route,route.get('sales_task_id'))
        if (evidence_row['event']!=config['sales_event'] or evidence_row['event_id']!=route.get('sales_event_id')
                or assignment!=route.get('sales_assignment')
                or (route['provider'] in ('instagram','operator_widget','tiktok') and not source_seen_before(cur,tenant,
                    _message(cur,tenant,route,evidence),evidence_row['at'],route=route,evidence=evidence))
                or grants['grants'].get('task.create') not in ('approval','automatic')):
            raise TenantLinearError('ai_follow_up_changed',409)
    elif route.get('sales_task_id'):
        raise TenantLinearError('ai_follow_up_changed',409)
    message=_message(cur,tenant,route,evidence)
    facts=_facts(cur,tenant,route,evidence,actor=actor)
    from tenant_ai_crm_adapters import PERMISSIONS
    step=config['steps'][row['step_index']] if row['step_index']<len(config['steps']) else None
    if step and (step['kind'] not in CRM_STEPS or grants['grants'].get(step['kind']) not in ('approval','automatic')
                 or not _actor_policy(cur,tenant,actor).allows_action(*PERMISSIONS[step['kind']])):
        raise TenantLinearError('ai_follow_up_changed',409)
    previous=route['facts']
    changed=(not message or message!=route['source'])
    progress=FollowUpProgress(row['id'],row['step_index'],_datetime(row['last_step_at']))
    result=decide(config,progress,FollowUpFacts(
        ai_available=True,route_authorized=True,relevant=not changed,
        customer_replied=bool(changed and message and message['direction']=='incoming'),
        staff_replied=bool(changed and message and message['direction']=='outgoing'),
        dialog_changed=facts['dialog_state']!=previous['dialog_state'],
        deal_changed=(facts.get('deal_id'),facts['pipeline'],facts['stage'])!=(previous.get('deal_id'),previous['pipeline'],previous['stage'])),
        agent['schedule'] or {},now=datetime.now(timezone.utc))
    if at_approval:
        if result.state=='wait':
            raise FollowUpNotDue(result.due_at)
        if result.state!='ready':
            raise TenantLinearError('ai_follow_up_changed',409)
    return result,config,grants['grants']


def authorize_operation(cur,profile,row_context,operation,*,evidence=None):
    cur.execute("""SELECT * FROM saas_ai_follow_up_live WHERE tenant_id=%s AND id=%s
        AND actor_id=%s AND operation_id=%s AND state='active' FOR UPDATE""",
        (profile['tenant_id'],row_context['sequence_id'],profile['telegram_id'],operation))
    row=cur.fetchone()
    if not row:
        raise TenantLinearError('ai_follow_up_changed',409)
    _check(cur,row,profile,at_approval=True,evidence=evidence)


def record_selected_deal(cur,tenant,actor,agent,context,operation,result,evidence):
    """Pin a staff-selected deal only while exact-source and independent access hold."""
    deal=result['deal_id']
    facts=_facts(cur,tenant,{**context,'selected_deal_id':deal},evidence,actor=actor)
    if facts.get('deal_id')!=deal:
        raise TenantLinearError('ai_tool_context_changed',409)
    changes={key:facts[key] for key in ('deal_id','pipeline','stage')}
    cur.execute("""UPDATE saas_ai_follow_up_live
      SET context=jsonb_set(context || %s::jsonb,'{facts}',(context->'facts') || %s::jsonb)
      WHERE tenant_id=%s AND agent_id=%s AND id=%s AND operation_id=%s AND state='active' RETURNING id""",
      (_json({'selected_deal_id':deal}),_json(changes),tenant,agent,context['sequence_id'],operation))
    if not cur.fetchone():
        raise TenantLinearError('ai_follow_up_changed',409)


def record_deal_effect(cur,tenant,actor,agent,context,operation,result,args,evidence):
    """Accept the sequence's own confirmed stage change as its next baseline."""
    facts=_facts(cur,tenant,context,evidence,actor=actor)
    if facts.get('deal_id')!=result['deal_id'] or facts['stage']!=args['stage_id']:
        return
    changes={key:facts[key] for key in ('deal_id','pipeline','stage')}
    cur.execute("""UPDATE saas_ai_follow_up_live
      SET context=jsonb_set(context,'{facts}',(context->'facts') || %s::jsonb)
      WHERE tenant_id=%s AND agent_id=%s AND id=%s AND operation_id=%s AND state='active'""",
      (_json(changes),tenant,agent,context['sequence_id'],operation))


def _due_row(conn,identity,*,evidence=None):
    tenant,agent,ident,route=identity
    now=datetime.now(timezone.utc)
    with conn.cursor() as cur:
        lock_source(cur,tenant,route)
        cur.execute("""SELECT * FROM saas_ai_follow_up_live
            WHERE tenant_id=%s AND agent_id=%s AND id=%s AND state='active' AND check_at<=now()
            FOR UPDATE SKIP LOCKED""", (tenant,agent,ident))
        row=cur.fetchone()
        if not row:
            return
        profile={'tenant_id':str(tenant),'telegram_id':row['actor_id']}
        operation=row['operation_id']
        try:
            result,config,grants=_check(cur,row,profile,evidence=evidence)
        except TenantLinearError as exc:
            if exc.status>=500:
                raise
            _stop(cur,row,'stopped','permission_or_context_changed')
            return
        if result.state in ('stop','complete'):
            _stop(cur,row,'complete' if result.state=='complete' else 'stopped',result.reason)
            return
        at=now+timedelta(minutes=1)
        if operation:
            cur.execute("""SELECT state,resolved_at,expires_at>now() AS fresh FROM saas_ai_tool_operations
              WHERE tenant_id=%s AND id=%s""", (tenant,operation))
            receipt=cur.fetchone()
            if receipt and receipt['state']=='applied':
                next_step = row['step_index']+1
                cur.execute("""UPDATE saas_ai_follow_up_live SET step_index=%s,previous_operation_id=operation_id,operation_id=NULL,
                   state=%s,last_step_at=%s,check_at=now() WHERE tenant_id=%s AND agent_id=%s AND id=%s""",
                   (next_step,'complete' if next_step==len(config['steps']) else 'active',
                    receipt['resolved_at'],tenant,agent,ident))
                return
            if not receipt or receipt['state']=='cancelled' or not receipt['fresh']:
                _stop(cur,row,'stopped','approval_cancelled_or_expired')
                return
        elif result.state=='ready':
            step=config['steps'][row['step_index']]
            tool=step['kind']
            args=step.get('parameters')
            if args is None:
                args=({'text':step['content'],'responsible_id':row['actor_id']} if tool=='task.create'
                      else {('text' if tool=='dialog.comment' else 'name'):step['content']})
            previous=row.get('previous_operation_id')
            context={**row['context'],'sequence_id':str(ident),'mode':'approval' if config.get('sales_event') else grants[tool],
                     'audit_reason':{'kind':'follow_up','name':config['name'],
                                     'condition':config['condition'],'step':row['step_index']},
                     'previous_operation':str(previous) if previous else None}
            key=_operation_key('follow-up',row['context'],result.operation_key)
            pending=_reserve(cur,str(tenant),str(agent),row['actor_id'],key,context,args,tool=tool)
            if pending:
                operation=pending['id']
            else:
                _stop(cur,row,'stopped','receipt_unavailable')
                return
        elif result.due_at:
            at=min(at,result.due_at)
        cur.execute("""UPDATE saas_ai_follow_up_live SET operation_id=%s,check_at=%s
            WHERE tenant_id=%s AND agent_id=%s AND id=%s""", (operation,at,tenant,agent,ident))


def _stop(cur,row,state,reason):
    _cancel_operation(cur,row['tenant_id'],row['operation_id'])
    cur.execute("""UPDATE saas_ai_follow_up_live SET state=%s,reason=%s
        WHERE tenant_id=%s AND agent_id=%s AND id=%s""",
        (state,reason,row['tenant_id'],row['agent_id'],row['id']))


def _due(remote):
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("SELECT to_regclass('saas_ai_follow_up_live') IS NOT NULL AS ready")
        if not cur.fetchone()['ready']:
            return []
        cur.execute("""SELECT tenant_id::text,agent_id,id,context,actor_id FROM saas_ai_follow_up_live
          WHERE state='active' AND check_at<=now() AND ((context->>'provider') IN ('tiktok','instagram'))=%s
          ORDER BY check_at,id LIMIT 10""",(remote,))
        return list(cur.fetchall())


def _defer_or_stop(row,error,logger):
    with _connect() as conn,conn.cursor() as cur:
        lock_source(cur,row['tenant_id'],row['context'])
        cur.execute("""SELECT * FROM saas_ai_follow_up_live WHERE tenant_id=%s AND agent_id=%s AND id=%s
          AND state='active' AND check_at<=now() FOR UPDATE""", (row['tenant_id'],row['agent_id'],row['id']))
        current=cur.fetchone()
        if not current:
            return
        if isinstance(error,TenantLinearError) and error.status<500:
            _stop(cur,current,'stopped','permission_or_context_changed')
        else:
            logger.warning('AI Follow-up sequence check failed')
            cur.execute("""UPDATE saas_ai_follow_up_live SET check_at=now()+interval '1 minute'
              WHERE tenant_id=%s AND agent_id=%s AND id=%s""",
              (row['tenant_id'],row['agent_id'],row['id']))


def _execute_due(row,evidence=None):
    identity=tuple(row[col] for col in ('tenant_id','agent_id','id','context'))
    with _connect() as conn:
        _due_row(conn,identity,evidence=evidence)


def tick(logger=None):
    for row in _due(False):
        try:
            _execute_due(row)
        except Exception as error:
            if logger is None:
                raise
            _defer_or_stop(row,error,logger)


def _remote_actor(row):
    from tenant_scoped_access_store import read_access_profile
    with _connect() as conn,conn.cursor() as cur:
        profile=read_access_profile(cur,row['tenant_id'],row['actor_id'])
        if not profile or not profile.get('active'):
            raise TenantLinearError('ai_follow_up_live_unavailable',403)
        return profile


async def tick_remote(logger):
    async def one(row):
        try:
            actor=await asyncio.to_thread(_remote_actor,row)
            if row['context']['provider']=='tiktok' and row['context'].get('sales_task_id'):
                from tenant_tiktok_sales_evidence import read
                evidence=await read(actor,row['context'])
            else:
                evidence=await read_remote_source(actor,row['context'])
            await asyncio.to_thread(_execute_due,row,evidence)
        except Exception as error:
            await asyncio.to_thread(_defer_or_stop,row,error,logger)
    rows=await asyncio.to_thread(_due,True)
    for offset in range(0,len(rows),3):
        await asyncio.gather(*(one(row) for row in rows[offset:offset+3]))


async def run(logger):
    while True:
        if enabled('AI_AGENTS_ENABLED'):
            try:
                await asyncio.to_thread(tick,logger)
                await tick_remote(logger)
                await run_automatic_tick(logger)
            except Exception:
                logger.warning('AI Follow-ups check failed')
        await asyncio.sleep(10)
