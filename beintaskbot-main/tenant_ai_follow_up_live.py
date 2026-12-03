"""Opt-in task Follow-ups for live personal WhatsApp dialogues.

Scheduling uses the same policy as simulation. A due step offers the ordinary
CRM tool approval, and advances only from that tool's durable receipt.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from tenant_ai_agent_runtime_flags import enabled
from tenant_ai_crm_tool_runtime import _allowed_tools, _facts, _message, _operation_key, _reserve, route_state
from tenant_ai_dialog_scope import lock_dialog
from tenant_ai_follow_up_policy import FollowUpFacts, FollowUpProgress, decide
from tenant_ai_follow_up_store import _datetime
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect, _json


def provision(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_ai_follow_up_live (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, id UUID NOT NULL, scenario_id UUID NOT NULL,
      actor_id BIGINT NOT NULL, channel_id UUID NOT NULL, conversation_id TEXT NOT NULL,
      source_id UUID NOT NULL, context JSONB NOT NULL, scenario_version INTEGER NOT NULL,
      state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','stopped','complete','cancelled')),
      reason TEXT NOT NULL DEFAULT '', step_index INTEGER NOT NULL DEFAULT 0,
      last_step_at TIMESTAMPTZ NOT NULL DEFAULT now(), check_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      operation_id UUID NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id,agent_id,id),
      UNIQUE (tenant_id,agent_id,scenario_id,channel_id,conversation_id,source_id),
      FOREIGN KEY (tenant_id,agent_id,scenario_id)
        REFERENCES saas_ai_follow_up_scenarios (tenant_id,agent_id,id) ON DELETE CASCADE)""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_ai_follow_up_live_active_idx
      ON saas_ai_follow_up_live (tenant_id,agent_id,scenario_id,channel_id,conversation_id)
      WHERE state='active'""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_ai_follow_up_live_due_idx
      ON saas_ai_follow_up_live (check_at,id) WHERE state='active'""")


def _admit(cur, profile, route):
    from tenant_ai_group_coordination import group_jid
    from tenant_dialog_reply_draft import _route_context
    from tenant_ai_crm_tool_runtime import _can_create_task
    if not enabled('AI_AGENTS_ENABLED') or group_jid(route['conversation_id']):
        raise TenantLinearError('ai_follow_up_live_unavailable',409)
    tenant,actor,_,agent = _route_context(cur,profile,(
        'connect',route['channel_id'],route['conversation_id'],route['lead_id']),respect_schedule=False)
    grants = _allowed_tools(cur,tenant,agent['id'])
    if grants['grants'].get('task.create')!='approval' or not _can_create_task(cur,tenant,actor):
        raise TenantLinearError('ai_follow_up_task_permission_required',403)
    state = route_state(cur,tenant,route)
    if state.get('state')=='paused' or (state.get('state')=='human' and state.get('reason')!='manual_mode'):
        raise TenantLinearError('ai_follow_up_live_unavailable',409)
    return tenant,actor,agent,grants['version'],state.get('revision')


def _task_scenarios(cur,tenant,agent):
    cur.execute("""SELECT id::text,version,config FROM saas_ai_follow_up_scenarios
        WHERE tenant_id=%s AND agent_id=%s AND config @> '{"enabled":true}'
        ORDER BY updated_at DESC,id LIMIT 50""", (tenant,agent))
    return [row for row in cur.fetchall() if all(step['kind']=='task.create' for step in row['config']['steps'])]


def _dialog_rows(cur,tenant,agent,actor,route):
    cur.execute("""SELECT f.id::text,f.state,f.reason,f.step_index,f.check_at,f.operation_id::text,
          s.config->>'name' AS name,o.state AS operation_state,o.arguments->>'text' AS task_text
        FROM saas_ai_follow_up_live f JOIN saas_ai_follow_up_scenarios s
          ON (s.tenant_id,s.agent_id,s.id)=(f.tenant_id,f.agent_id,f.scenario_id)
        LEFT JOIN saas_ai_tool_operations o ON (o.tenant_id,o.agent_id,o.id)=(f.tenant_id,f.agent_id,f.operation_id)
        WHERE f.tenant_id=%s AND f.agent_id=%s AND f.actor_id=%s
          AND f.channel_id=%s AND f.conversation_id=%s
        ORDER BY (f.state='active') DESC,f.created_at DESC,f.id LIMIT 12""",
        (tenant,agent,actor,route['channel_id'],route['conversation_id']))
    return [dict(row) for row in cur.fetchall()]


def _route(data):
    keys = {'provider','channel_id','conversation_id','lead_id'}
    if (data.get('provider')!='connect' or type(data.get('lead_id')) is not int or data['lead_id']<1
          or not isinstance(data.get('conversation_id'),str) or not 1<=len(data['conversation_id'])<=180):
        raise TenantLinearError('ai_follow_up_live_invalid_route',400)
    return {'kind':'dialog',**{key:data[key] for key in keys},'channel_id':identifier(data['channel_id'])}


def execute(profile,data):
    fields={'provider','channel_id','conversation_id','lead_id','action'}
    action = data.get('action')
    extra = {'list':set(),'start':{'scenario_id','scenario_version'},'cancel':{'sequence_id'}}
    if not isinstance(action,str) or action not in extra or set(data)!=fields|extra[action]:
        raise TenantLinearError('ai_follow_up_live_invalid_request',400)
    route = _route(data)
    with _connect() as conn, conn.cursor() as cur:
        tenant=identifier(profile.get('tenant_id'))
        lock_dialog(cur,tenant,'connect',route['channel_id'],route['conversation_id'])
        tenant,actor,agent,grants_version,revision = _admit(cur,profile,route)
        scenarios = _task_scenarios(cur,tenant,agent['id'])
        if action=='start':
            chosen = identifier(data['scenario_id'])
            version = data.get('scenario_version')
            if type(version) is not int:
                raise TenantLinearError('ai_follow_up_changed',409)
            selected = next((row for row in scenarios if row['id']==chosen and row['version']==version),None)
            message = _message(cur,tenant,route)
            if not selected or not message:
                raise TenantLinearError('ai_follow_up_changed',409)
            context={**route,'source':message,'facts':_facts(cur,tenant,route),'ai_revision':revision,
                     'agent_version':agent['version'],'grants_version':grants_version}
            cur.execute("""INSERT INTO saas_ai_follow_up_live
                (tenant_id,agent_id,id,scenario_id,actor_id,channel_id,conversation_id,source_id,context,scenario_version)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s) ON CONFLICT DO NOTHING""",
                (tenant,agent['id'],uuid4(),chosen,actor,route['channel_id'],route['conversation_id'],
                 message['id'],_json(context),version))
        elif action=='cancel':
            ident=identifier(data['sequence_id'])
            cur.execute("""UPDATE saas_ai_follow_up_live SET state='cancelled',reason='cancelled_by_staff'
              WHERE tenant_id=%s AND agent_id=%s AND id=%s AND actor_id=%s AND channel_id=%s
                AND conversation_id=%s AND state='active' RETURNING operation_id""",
              (tenant,agent['id'],ident,actor,route['channel_id'],route['conversation_id']))
            current=cur.fetchone()
            if current:
                _cancel_operation(cur,tenant,current['operation_id'])
        return {'scenarios':[{'id':row['id'],'name':row['config']['name'],'version':row['version'],
                              'condition':row['config']['condition']} for row in scenarios],
                'sequences':_dialog_rows(cur,tenant,agent['id'],actor,route)}


def _cancel_operation(cur,tenant,operation):
    if operation:
        cur.execute("""UPDATE saas_ai_tool_operations SET state='cancelled',resolved_at=now()
          WHERE tenant_id=%s AND id=%s AND state='pending'""", (tenant,operation))


def _check(cur, row, profile, *, at_approval=False):
    route=row['context']
    tenant,_,agent,grants,revision=_admit(cur,profile,route)
    cur.execute("""SELECT version,config FROM saas_ai_follow_up_scenarios
      WHERE tenant_id=%s AND agent_id=%s AND id=%s FOR SHARE""", (tenant,row['agent_id'],row['scenario_id']))
    scenario=cur.fetchone()
    if (agent['id']!=str(row['agent_id']) or agent['version']!=route['agent_version']
            or grants!=route['grants_version'] or revision!=route['ai_revision']
            or not scenario or scenario['version']!=row['scenario_version']):
        raise TenantLinearError('ai_follow_up_changed',409)
    config=scenario['config']
    message=_message(cur,tenant,route)
    facts=_facts(cur,tenant,route)
    previous=route['facts']
    changed=(not message or message!=route['source'])
    progress=FollowUpProgress(row['id'],row['step_index'],_datetime(row['last_step_at']))
    result=decide(config,progress,FollowUpFacts(
        ai_available=True,route_authorized=True,relevant=not changed,
        customer_replied=bool(changed and message and message['direction']=='incoming'),
        staff_replied=bool(changed and message and message['direction']=='outgoing'),
        dialog_changed=facts['dialog_state']!=previous['dialog_state'],
        deal_changed=(facts['pipeline'],facts['stage'])!=(previous['pipeline'],previous['stage'])),
        agent['schedule'] or {},now=datetime.now(timezone.utc))
    if at_approval and result.state!='ready':
        raise TenantLinearError('ai_follow_up_changed',409)
    return result,config


def authorize_operation(cur,profile,row_context,operation):
    cur.execute("""SELECT * FROM saas_ai_follow_up_live WHERE tenant_id=%s AND id=%s
        AND actor_id=%s AND operation_id=%s AND state='active' FOR UPDATE""",
        (profile['tenant_id'],row_context['sequence_id'],profile['telegram_id'],operation))
    row=cur.fetchone()
    if not row:
        raise TenantLinearError('ai_follow_up_changed',409)
    _check(cur,row,profile,at_approval=True)


def _due_row(conn,identity):
    tenant,agent,ident,channel,conversation=identity
    now=datetime.now(timezone.utc)
    with conn.cursor() as cur:
        lock_dialog(cur,tenant,'connect',str(channel),conversation)
        cur.execute("""SELECT * FROM saas_ai_follow_up_live
            WHERE tenant_id=%s AND agent_id=%s AND id=%s AND state='active' AND check_at<=now()
            FOR UPDATE SKIP LOCKED""", (tenant,agent,ident))
        row=cur.fetchone()
        if not row:
            return
        profile={'tenant_id':str(tenant),'telegram_id':row['actor_id']}
        operation=row['operation_id']
        try:
            result,config=_check(cur,row,profile)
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
                cur.execute("""UPDATE saas_ai_follow_up_live SET step_index=%s,operation_id=NULL,
                   state=%s,last_step_at=%s,check_at=now() WHERE tenant_id=%s AND agent_id=%s AND id=%s""",
                   (next_step,'complete' if next_step==len(config['steps']) else 'active',
                    receipt['resolved_at'],tenant,agent,ident))
                return
            if not receipt or receipt['state']=='cancelled' or not receipt['fresh']:
                _stop(cur,row,'stopped','approval_cancelled_or_expired')
                return
        elif result.state=='ready':
            args={'text':config['steps'][row['step_index']]['content'],'responsible_id':row['actor_id']}
            context={**row['context'],'sequence_id':str(ident)}
            key=_operation_key('follow-up',row['context'],result.operation_key)
            pending=_reserve(cur,str(tenant),str(agent),row['actor_id'],key,context,args)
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


def tick(logger=None):
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('saas_ai_follow_up_live') IS NOT NULL AS ready")
        if not cur.fetchone()['ready']:
            return
        cur.execute("""SELECT tenant_id,agent_id,id,channel_id,conversation_id
          FROM saas_ai_follow_up_live WHERE state='active' AND check_at<=now()
          ORDER BY check_at,id LIMIT 10""")
        rows=cur.fetchall()
    for row in rows:
        identity=tuple(row[col] for col in ('tenant_id','agent_id','id','channel_id','conversation_id'))
        try:
            with _connect() as conn:
                _due_row(conn,identity)
        except Exception:
            if logger is None:
                raise
            logger.warning('AI Follow-up sequence check failed')
            with _connect() as conn, conn.cursor() as cur:
                cur.execute("""UPDATE saas_ai_follow_up_live SET check_at=now()+interval '1 minute'
                  WHERE tenant_id=%s AND agent_id=%s AND id=%s AND state='active' AND check_at<=now()""",
                  identity[:3])


async def run(logger):
    while True:
        if enabled('AI_AGENTS_ENABLED'):
            try:
                await asyncio.to_thread(tick,logger)
            except Exception:
                logger.warning('AI Follow-ups check failed')
        await asyncio.sleep(10)
