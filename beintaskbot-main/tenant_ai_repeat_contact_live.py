"""Use the existing Follow-ups journal for an opt-in, single live text step."""

import json
import os
from uuid import NAMESPACE_URL, uuid5
from datetime import timedelta
from tenant_ai_follow_up_policy import _UNITS

from tenant_ai_repeat_contact_policy import DELAY

TABLE = 'saas_ai_follow_up_live'
FLAG = 'AI_REPEAT_CONTACT_LIVE_ENABLED'


def enabled(tenant, env=None):
    env=os.environ if env is None else env
    return env.get(FLAG)=='1' and bool(tenant) and env.get('AI_REPEAT_CONTACT_TENANT')==str(tenant)


def configured_rule(cur, tenant, agent):
    cur.execute("""SELECT id::text,version,config FROM saas_ai_follow_up_scenarios
        WHERE tenant_id=%s AND agent_id=%s
          AND config @> '{"enabled":true}'
          AND (config @> '{"automatic_on_silence":true}' OR config @> '{"schema_version":2}')
        ORDER BY id LIMIT 2 FOR SHARE""", (tenant, agent))
    rows = cur.fetchall()
    if len(rows)!=1:
        return None
    rule=rows[0]
    return rule if rule['config'].get('schema_version')!=2 or supported_builder(rule['config']) else None


def register(cur, *, tenant, agent, source, thread, actor, initial_request, confirmed_at, context, stop_reason=None):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS available", (TABLE,))
    if not cur.fetchone()['available']:
        return None
    rule = configured_rule(cur, tenant, agent)
    if not rule:
        return None
    # The same initial receipt can never start two runs, even across restarts.
    key = str(uuid5(NAMESPACE_URL, 'beinone:repeat-contact:' + json.dumps(
        [tenant, source, thread, initial_request], separators=(',', ':'))))
    # A confirmed new reply resets the silence clock. Never replace a send
    # whose one-attempt boundary was already crossed.
    if not stop_reason:
        cur.execute(f"""UPDATE {TABLE} SET state='stopped',reason='customer_replied'
           WHERE tenant_id=%s AND agent_id=%s AND scenario_id=%s AND channel_id=%s AND conversation_id=%s
             AND state='active' AND id<>%s AND last_step_at<%s AND context @> %s::jsonb
             AND NOT (context @> '{{"attempted":true}}')""",
            (tenant,agent,rule['id'],source,thread,key,confirmed_at,
             json.dumps({k:context[k] for k in ('provider','adapter','source_revision')} | {'repeat_contact':True})))
    cur.execute(f"""INSERT INTO {TABLE}
        (tenant_id,agent_id,id,scenario_id,actor_id,channel_id,conversation_id,source_id,
         context,scenario_version,last_step_at,check_at,state,reason)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        (tenant, agent, key, rule['id'], actor, source, thread, initial_request,
         json.dumps({**context,'repeat_contact':True,'original_request':initial_request}),rule['version'],
         confirmed_at,confirmed_at+delay_for(rule['config'],0),
         "stopped" if stop_reason else "active", stop_reason or ""))
    return key if cur.fetchone() else None

def instagram_window_closed(cur, active, item, agent, request, confirmed_at):
    """At this delay the normal Instagram window always ends first.

    The existing Instagram receipt does not attest eligibility for ad exceptions.
    No alternate transport, customer send, or close is attempted here.
    """
    from datetime import datetime, timezone
    from tenant_ai_follow_up_policy import FollowUpFacts
    from tenant_ai_repeat_contact_policy import decide_repeat
    rule=configured_rule(cur,active[0],agent['id'])
    if not rule:
        return None
    cfg=rule['config']
    inbound=datetime.fromtimestamp(item['ts_us']/1_000_000,timezone.utc)
    schedule=agent.get('schedule') or {}
    if cfg.get('schema_version')==2 and cfg['work_hours'] is not None:
        from tenant_ai_follow_up_groups import weekly_schedule
        h=cfg['work_hours']
        schedule=weekly_schedule(h['timezone'],h['days'])
    decision=decide_repeat(confirmed_reply_at=confirmed_at,last_customer_at=inbound,
        now=confirmed_at,facts=FollowUpFacts(ai_available=True,route_authorized=True,relevant=True),
        schedule=schedule,adapter_verified=True,send_until=inbound+DELAY,
        delay=delay_for(cfg,0))
    reason=('no_working_hours' if 'windows' in schedule and not schedule['windows'] else
            'source_window_closed' if decision.reason=='source_window_closed' else 'source_send_unverified')
    cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s AND status='active'",(active[0],))
    owner=(cur.fetchone() or {}).get('owner_telegram_id')
    if not owner:
        return None
    return register(cur,tenant=active[0],agent=agent['id'],source=active[1],thread=item['thread'],
        actor=owner,initial_request=str(request),confirmed_at=confirmed_at,
        context={'provider':'instagram','adapter':'instagram_standard','source_revision':item['source_revision'],
                 'inbound_at':inbound.isoformat()},
        stop_reason=reason)


def recent(cur, tenant, agent):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS available",(TABLE,))
    if not cur.fetchone()['available']:
        return []
    cur.execute(f"""SELECT context->>'provider' AS source,reason,state,check_at,last_step_at,
          COALESCE(context->'effects','[]'::jsonb) AS effects,
          CASE WHEN context->>'provider'='tiktok' AND context ? 'inbound_at'
            THEN (context->>'inbound_at')::timestamptz+interval '48 hours'
            WHEN context->>'provider'='instagram' AND context ? 'inbound_at'
            THEN (context->>'inbound_at')::timestamptz+interval '24 hours' END AS send_until
        FROM {TABLE} WHERE tenant_id=%s AND agent_id=%s AND context @> '{{"repeat_contact":true}}'
        ORDER BY created_at DESC,id LIMIT 15""",(tenant,agent))
    return cur.fetchall()

def supported_builder(config):
    steps=config['steps']
    return (1<=len(steps)<=config['message_limit']
        and all((kinds:=[a['kind'] for a in step['actions']]) and kinds[0]=='fixed_message'
                and kinds.count('fixed_message')==1 and kinds.count('deal.move')<=1
                and all(k in ('fixed_message','deal.move','dialog.close') for k in kinds)
                and len(step['actions'][0]['content'].encode())<=1000 for step in steps))


def builder_live_available(tenant, config):
    return enabled(tenant) and supported_builder(config)


def delay_for(config, index):
    if config.get('schema_version')!=2:
        return DELAY
    step=config['steps'][index]
    return timedelta(seconds=step['delay']*_UNITS[step['unit']])


def actions_for(config, index):
    if config.get('schema_version')==2:
        return config['steps'][index]['actions']
    return [config['steps'][0],{'kind':'dialog.close'}]


def advance(cur, row, *, config, at, provider_id, context):
    index=row['step_index']+1
    if index>=len(config['steps']):
        return None
    prev_id=str(row['id'])
    key=str(uuid5(NAMESPACE_URL,'beinone:repeat-contact-next:'+prev_id))
    c={k:v for k,v in context.items() if k!='attempted'}
    c={**c,'baseline_provider_id':provider_id,
           'prior_provider_ids':[*c.get('prior_provider_ids',[c['initial_provider_id']]),provider_id]}
    cur.execute(f"""INSERT INTO {TABLE}
        (tenant_id,agent_id,id,scenario_id,actor_id,channel_id,conversation_id,source_id,
         context,scenario_version,last_step_at,check_at,step_index)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""",
        (row['tenant_id'],row['agent_id'],key,row['scenario_id'],row['actor_id'],row['channel_id'],
         row['conversation_id'],prev_id,json.dumps(c),row['scenario_version'],at,
         at+delay_for(config,index),index))
    return key if cur.fetchone() else None
