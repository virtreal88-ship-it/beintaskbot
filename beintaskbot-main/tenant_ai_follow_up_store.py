"""Storage and simulation for Follow-ups. This module has no action executor."""

import json
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID

from tenant_ai_agents_store import _audit, _authorize
from tenant_ai_follow_up_policy import CRM_STEPS, FollowUpFacts, FollowUpProgress, decide, scenario
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect, _json

_SOURCES = ('beintaskbot', 'whatsapp', 'tiktok', 'instagram', 'widget', 'kommo')
_EVENTS = ('none', 'customer_replied', 'staff_replied', 'customer_opted_out',
           'dialog_changed', 'deal_changed', 'irrelevant', 'ai_disabled', 'permission_revoked')
_TABLES = ('saas_ai_follow_up_scenarios', 'saas_ai_follow_up_simulations', 'saas_ai_follow_up_events')


def _ready(cur):
    cur.execute('SELECT to_regclass(%s) IS NOT NULL AND to_regclass(%s) IS NOT NULL AND to_regclass(%s) IS NOT NULL AS present', _TABLES)
    return cur.fetchone()['present']


def provision_schema(cur):
    if _ready(cur):
        return
    from tenant_schema_preflight import lock_schema
    lock_schema(cur)
    if _ready(cur):
        return
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_follow_up_scenarios (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, id UUID NOT NULL,
      version INTEGER NOT NULL DEFAULT 1, config JSONB NOT NULL, created_by BIGINT NOT NULL,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (tenant_id,agent_id,id),
      FOREIGN KEY (tenant_id,agent_id) REFERENCES saas_ai_agents(tenant_id,id) ON DELETE CASCADE)''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_follow_up_simulations (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, id UUID NOT NULL, scenario_id UUID NOT NULL,
      created_by BIGINT NOT NULL, context JSONB NOT NULL, config JSONB NOT NULL, schedule JSONB NOT NULL,
      state TEXT NOT NULL CHECK(state IN ('active','stopped','complete','cancelled')),
      version INTEGER NOT NULL DEFAULT 1, step_index INTEGER NOT NULL DEFAULT 0,
      messages_sent INTEGER NOT NULL DEFAULT 0, current_at TIMESTAMPTZ NOT NULL,
      last_step_at TIMESTAMPTZ NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id,agent_id,id),
      FOREIGN KEY (tenant_id,agent_id,scenario_id) REFERENCES saas_ai_follow_up_scenarios(tenant_id,agent_id,id) ON DELETE CASCADE)''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_follow_up_events (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, simulation_id UUID NOT NULL, request_id UUID NOT NULL,
      version INTEGER NOT NULL, simulated_at TIMESTAMPTZ NOT NULL, fingerprint TEXT NOT NULL,
      detail JSONB NOT NULL, UNIQUE (tenant_id,agent_id,simulation_id,version),
      PRIMARY KEY (tenant_id,agent_id,simulation_id,request_id),
      FOREIGN KEY (tenant_id,agent_id,simulation_id) REFERENCES saas_ai_follow_up_simulations(tenant_id,agent_id,id) ON DELETE CASCADE)''')
    cur.execute('''CREATE INDEX IF NOT EXISTS saas_ai_follow_up_simulations_actor_idx
                   ON saas_ai_follow_up_simulations (tenant_id,agent_id,created_by,state,created_at DESC)''')


def _datetime(value):
    return datetime.fromisoformat(value) if isinstance(value,str) else value


def _public(row):
    return {key: value.isoformat() if isinstance(value, datetime) else str(value) if isinstance(value, UUID) else value
            for key, value in row.items()}


def _view(cur, tenant, agent, actor):
    cur.execute('''SELECT id,version,config,updated_at FROM saas_ai_follow_up_scenarios
                  WHERE tenant_id=%s AND agent_id=%s ORDER BY updated_at DESC,id LIMIT 50''', (tenant,agent))
    scenarios = [_public(row) for row in cur.fetchall()]
    cur.execute('''SELECT id,scenario_id,version,state,step_index,messages_sent,current_at,context,config->>'name' AS name
                  FROM saas_ai_follow_up_simulations WHERE tenant_id=%s AND agent_id=%s AND created_by=%s
                  ORDER BY (state='active') DESC,created_at DESC,id LIMIT 40''', (tenant,agent,actor))
    simulations = [_public(row) for row in cur.fetchall()]
    cur.execute('''SELECT e.simulation_id,e.version,e.simulated_at,e.detail,s.config->>'name' AS name
                  FROM saas_ai_follow_up_events e JOIN saas_ai_follow_up_simulations s
                    ON (s.tenant_id,s.agent_id,s.id)=(e.tenant_id,e.agent_id,e.simulation_id)
                  WHERE e.tenant_id=%s AND e.agent_id=%s AND s.created_by=%s
                  ORDER BY e.simulated_at DESC,e.version DESC,e.simulation_id LIMIT 100''',(tenant,agent,actor))
    history = [_public(row) for row in cur.fetchall()]
    from tenant_ai_repeat_contact_live import enabled, recent
    live = [_public(row) for row in recent(cur,tenant,agent)] if enabled(tenant) else []
    return {'scenarios':scenarios,'simulations':simulations,'history':history,
            'repeat_contact':{'available':enabled(tenant),'builder_live':enabled(tenant),'results':live}}


def _save(cur, tenant, agent, actor, data):
    key = identifier(data.get('id'))
    version = data.get('expected_version')
    if type(version) is not int or version < 0:
        raise TenantLinearError('follow_up_version_required',409)
    raw=data.get('config')
    if isinstance(raw,dict) and raw.get('schema_version')==2:
        from tenant_ai_follow_up_groups import normalize_builder
        config=normalize_builder(raw)
        if config['enabled']:
            from tenant_ai_repeat_contact_live import builder_live_available
            if not builder_live_available(tenant,config):
                raise TenantLinearError('follow_up_builder_live_unavailable',409)
    else:
        config=scenario(raw)
    if config['enabled'] and (config.get('automatic_on_silence') or config.get('schema_version')==2):
        from tenant_ai_repeat_contact_live import enabled
        if not enabled(tenant):
            raise TenantLinearError('automatic_follow_up_unavailable',409)
        cur.execute("SELECT 1 FROM saas_tenants WHERE id=%s AND status='active' AND owner_telegram_id=%s FOR SHARE",
                    (tenant,actor))
        if not cur.fetchone():
            raise TenantLinearError('automatic_follow_up_owner_required',403)
        cur.execute("""SELECT 1 FROM saas_ai_follow_up_scenarios
            WHERE tenant_id=%s AND agent_id=%s AND id<>%s AND config @> '{"enabled":true}'
            AND (config @> '{"automatic_on_silence":true}' OR config @> '{"schema_version":2}') LIMIT 1""",
            (tenant,agent,key))
        if cur.fetchone():
            raise TenantLinearError('automatic_follow_up_already_enabled',409)
    cur.execute('SELECT version,config FROM saas_ai_follow_up_scenarios WHERE tenant_id=%s AND agent_id=%s AND id=%s FOR UPDATE',
                (tenant,agent,key))
    previous = cur.fetchone()
    if previous and previous['config'] == config and previous['version'] == version + 1:
        return
    if previous:
        if previous['version'] != version:
            raise TenantLinearError('follow_up_changed',409)
        cur.execute('''UPDATE saas_ai_follow_up_scenarios SET config=%s::jsonb,version=version+1,updated_at=now()
                      WHERE tenant_id=%s AND agent_id=%s AND id=%s''', (_json(config),tenant,agent,key))
    else:
        if version:
            raise TenantLinearError('follow_up_unavailable',404)
        cur.execute('SELECT count(*) AS total FROM saas_ai_follow_up_scenarios WHERE tenant_id=%s AND agent_id=%s',(tenant,agent))
        if cur.fetchone()['total'] >= 50:
            raise TenantLinearError('follow_up_capacity',409)
        cur.execute('INSERT INTO saas_ai_follow_up_scenarios(tenant_id,agent_id,id,config,created_by) VALUES(%s,%s,%s,%s::jsonb,%s)',
                    (tenant,agent,key,_json(config),actor))
    _audit(cur,tenant,actor,'ai_follow_up_saved','ai_follow_up',key,{'enabled':config['enabled']})


def _fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _event(cur, tenant, agent, simulation, request, version, at, detail, data):
    cur.execute('''INSERT INTO saas_ai_follow_up_events
                (tenant_id,agent_id,simulation_id,request_id,version,simulated_at,fingerprint,detail)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s::jsonb)''',
                (tenant,agent,simulation,request,version,at,_fingerprint(data),_json(detail)))


def _run(cur,tenant,agent,key):
    cur.execute('SELECT * FROM saas_ai_follow_up_simulations WHERE tenant_id=%s AND agent_id=%s AND id=%s FOR UPDATE',
                (tenant,agent,key))
    return cur.fetchone()


def _retry(cur,tenant,agent,key,request,data):
    cur.execute('SELECT fingerprint FROM saas_ai_follow_up_events WHERE tenant_id=%s AND agent_id=%s AND simulation_id=%s AND request_id=%s',
                (tenant,agent,key,request))
    previous = cur.fetchone()
    if previous and previous['fingerprint'] != _fingerprint(data):
        raise TenantLinearError('follow_up_request_reused',409)
    return previous is not None


def _start(cur,tenant,agent,actor,schedule,data):
    key, scenario_id = identifier(data.get('id')),identifier(data.get('scenario_id'))
    source, has_deal, matches = data.get('source'),data.get('has_deal'),data.get('matches')
    context = {'source':source,'has_deal':has_deal}
    if source not in _SOURCES or type(has_deal) is not bool or type(matches) is not bool:
        raise TenantLinearError('follow_up_context_invalid',400)
    previous = _run(cur,tenant,agent,key)
    if previous:
        if previous['created_by'] != actor or not _retry(cur,tenant,agent,key,key,data):
            raise TenantLinearError('follow_up_request_reused',409)
        return
    cur.execute('SELECT config,version FROM saas_ai_follow_up_scenarios WHERE tenant_id=%s AND agent_id=%s AND id=%s FOR SHARE',
                (tenant,agent,scenario_id))
    saved = cur.fetchone()
    if not saved:
        raise TenantLinearError('follow_up_unavailable',404)
    if type(data.get('expected_version')) is not int or data['expected_version'] != saved['version']:
        raise TenantLinearError('follow_up_changed',409)
    cur.execute("SELECT count(*) AS total FROM saas_ai_follow_up_simulations WHERE tenant_id=%s AND agent_id=%s AND created_by=%s AND (state='active' OR created_at>now()-interval '1 day')",
                (tenant,agent,actor))
    if cur.fetchone()['total'] >= 40:
        raise TenantLinearError('follow_up_capacity',409)
    at = datetime.now(timezone.utc).replace(second=0,microsecond=0)
    if saved['config'].get('schema_version')==2:
        context['last_customer_at']=(at-timedelta(minutes=5)).isoformat()
    cur.execute('''INSERT INTO saas_ai_follow_up_simulations
                  (tenant_id,agent_id,id,scenario_id,created_by,context,config,schedule,state,current_at,last_step_at)
                  VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s,%s)''',
                (tenant,agent,key,scenario_id,actor,_json(context),_json(saved['config']),_json(schedule),
                 'active' if matches else 'stopped',at,at))
    _event(cur,tenant,agent,key,key,1,at,{'state':'started' if matches else 'stopped',
           'reason':'condition_confirmed' if matches else 'condition_not_met'},data)


def _update(cur,tenant,agent,actor,data):
    key, request = identifier(data.get('id')),identifier(data.get('request_id'))
    run = _run(cur,tenant,agent,key)
    if not run or run['created_by'] != actor:
        raise TenantLinearError('follow_up_unavailable',404)
    if _retry(cur,tenant,agent,key,request,data):
        return
    if run['state'] != 'active' or run['version'] != data.get('expected_version') or type(data.get('expected_version')) is not int:
        raise TenantLinearError('follow_up_changed',409)
    cur.execute('SELECT count(*) AS total FROM saas_ai_follow_up_events WHERE tenant_id=%s AND agent_id=%s AND simulation_id=%s',
                (tenant,agent,key))
    if cur.fetchone()['total'] >= 100 and data['action'] != 'cancel':
        raise TenantLinearError('follow_up_capacity',409)
    at, step, sent = _datetime(run['current_at']),run['step_index'],run['messages_sent']
    last_step, state = _datetime(run['last_step_at']),run['state']
    if data['action'] == 'cancel':
        state, detail = 'cancelled',{'state':'cancelled','reason':'manual_cancel'}
    else:
        minutes, event = data.get('minutes'),data.get('event')
        if type(minutes) is not int or not 0 <= minutes <= 43200 or event not in _EVENTS:
            raise TenantLinearError('follow_up_context_invalid',400)
        at += timedelta(minutes=minutes)
        cur.execute('SELECT config FROM saas_ai_follow_up_scenarios WHERE tenant_id=%s AND agent_id=%s AND id=%s FOR SHARE',
                    (tenant,agent,run['scenario_id']))
        latest = cur.fetchone()['config']
        # Explicit sandbox launch can exercise a saved, disabled draft.
        config = {**run['config'], 'enabled': latest == run['config'] or latest['enabled']}
        if latest != run['config'] and latest['enabled']:
            event = 'irrelevant'
        fact_keys = ('customer_replied','staff_replied','customer_opted_out','dialog_changed','deal_changed')
        facts = FollowUpFacts(event!='ai_disabled',event!='permission_revoked',event!='irrelevant',
                             **{key: event==key and (key!='deal_changed' or run['context']['has_deal']) for key in fact_keys})
        if config.get('schema_version')==2:
            from tenant_ai_follow_up_groups import simulate_group
            if not config['enabled']:
                detail={'state':'stop','reason':'scenario_disabled','event':event}
                state='stopped'
            else:
                decision,actions,did_send=simulate_group(config,step,sent,facts,now=at,anchor=last_step,
                    source=run['context']['source'],has_deal=run['context']['has_deal'],
                    last_customer_at=_datetime(run['context'].get('last_customer_at')) or last_step,
                    schedule_default=run['schedule'] or None)
                detail={'state':decision.state,'reason':decision.reason,'event':event,
                        'due_at':decision.due_at.isoformat() if decision.due_at else None}
                if decision.state in ('ready','skip'):
                    detail.update(state='simulated' if decision.state=='ready' else 'skipped',
                                  actions=actions,step=step+1)
                    sent+=int(did_send)
                    step+=1
                    last_step=at
                    if step==len(config['steps']):
                        state='complete'
                elif decision.state=='stop':
                    state='stopped'
        else:
            progress = FollowUpProgress(UUID(str(run['id'])),step,last_step,sent)
            decision = decide(config,progress,facts,run['schedule'],now=at)
            detail = {k: v.isoformat() if isinstance(v,datetime) else v for k,v in asdict(decision).items()}
            detail['event'] = event
            if decision.state in {'ready','skip'}:
                kind = config['steps'][step]['kind']
                detail.update(state='simulated' if decision.state=='ready' else 'skipped',kind=kind,step=step+1)
                sent += int(decision.state=='ready' and kind not in CRM_STEPS)
                step += 1
                last_step = at
                if step == len(config['steps']):
                    state = 'complete'
            elif decision.state in {'stop','complete'}:
                state = 'stopped' if decision.state=='stop' else 'complete'
    version = run['version']+1
    cur.execute('''UPDATE saas_ai_follow_up_simulations SET state=%s,version=%s,step_index=%s,messages_sent=%s,current_at=%s,last_step_at=%s
                  WHERE tenant_id=%s AND agent_id=%s AND id=%s''',
                (state,version,step,sent,at,last_step,tenant,agent,key))
    _event(cur,tenant,agent,key,request,version,at,detail,data)


def execute(profile, agent_id, data=None):
    agent = identifier(agent_id)
    with _connect() as conn, conn.cursor() as cur:
        tenant,actor = _authorize(cur,profile)
        cur.execute("SELECT schedule FROM saas_ai_agents WHERE tenant_id=%s AND id=%s AND role='primary' AND archived_at IS NULL" +
                    (" FOR UPDATE" if data is not None else " FOR SHARE"), (tenant,agent))
        principal = cur.fetchone()
        if not principal:
            raise TenantLinearError('follow_up_unavailable',404)
        if not _ready(cur):
            raise TenantLinearError('follow_up_storage_unavailable',503)
        if data is not None:
            fields = {'save':{'id','expected_version','config'},
                      'start':{'id','scenario_id','expected_version','source','has_deal','matches'},
                      'advance':{'id','request_id','expected_version','minutes','event'},
                      'cancel':{'id','request_id','expected_version'}}
            action = data.get('action')
            if not isinstance(action,str) or action not in fields or set(data) != fields[action] | {'action'}:
                raise TenantLinearError('follow_up_context_invalid',400)
            if action == 'save':
                _save(cur,tenant,agent,actor,data)
            elif action == 'start':
                _start(cur,tenant,agent,actor,principal['schedule'] or {},data)
            else:
                _update(cur,tenant,agent,actor,data)
        result = _view(cur,tenant,agent,actor)
        conn.commit()
        return result
