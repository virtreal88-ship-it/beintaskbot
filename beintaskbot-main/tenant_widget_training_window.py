"""Private evidence for the employee-accepted portion of a widget chat."""
from datetime import datetime
from hashlib import sha256

from tenant_linear_policy import TenantLinearError


def _stamp(value):
    if isinstance(value,str):
        return datetime.fromisoformat(value.replace('Z','+00:00'))
    return value


def _scope_revision(generation, chat, identity):
    return sha256(f'{generation}:{chat}:{identity}'.encode()).hexdigest()


def acceptance_receipt(cur, before, updated, *, actor):
    """Persist the real lower bound only for a witnessed, completed head."""
    from tenant_operator_widget_sync import scope
    tenant,instance,chat,identity=scope(before)
    if (updated['state']!='accepted' or updated['operator_id']!=actor
            or before['before_id'] is not None or before['active_snapshot'] is not None
            or before['fetched_at']!=before['upstream_at'] or not before['high_id']
            or not before.get('training_checked_through')
            or before.get('training_checked_revision')!=before['revision']):
        return None
    cur.execute("SELECT generation FROM saas_widget_sources WHERE tenant_id=%s AND instance=%s",(tenant,instance))
    source=cur.fetchone()
    if not source or source['generation']!=before['training_checked_generation']:
        return None
    stamp=_stamp(updated['event_at'])
    watermark=_stamp(before['training_checked_through'])
    if stamp<watermark or (stamp-watermark).total_seconds()>120:
        return None
    return {'schema':1,'generation':source['generation'],'route_revision':before['revision'],
            'source_revision':_scope_revision(source['generation'],chat,identity),
            'operator':actor,'accepted_at':stamp.isoformat(),'high_id':before['high_id'],
            'acceptance_version':updated['version']}


def _reject(reason='training_widget_not_attested'):
    raise TenantLinearError(reason,409)


def anchor(cur, profile, route, *, cutoff):
    """Pin the lower bound and exact binding independently of head refresh."""
    from tenant_ai_source_scope import matching_scope
    from tenant_dialog_access import require_independent_ai
    from tenant_operator_widget_queue import authorized,event_key
    from tenant_operator_widget_sync import scope
    from tenant_support_access import require_create
    if route.get('provider')!='operator_widget' or not isinstance(cutoff,datetime) or cutoff.tzinfo is None:
        _reject()
    row,actor,policy=authorized(cur,profile,route,update=True,require_provider_write=False,local_comment=True)
    require_independent_ai(policy)
    require_create(cur,profile)
    tenant,instance,chat,identity=scope(row)
    if (row['state']!='accepted' or row['operator_id']!=actor
            or not row['visible'] or row['upstream_status']!='open'):
        _reject()
    from tenant_widget_agent_assignment import scope_revision
    source_revision=scope_revision(cur,tenant,instance,chat,identity)
    generation=row['training_checked_generation']
    if not generation or _scope_revision(generation,chat,identity)!=source_revision:
        _reject()
    if route.get('source_revision')!=source_revision:
        _reject()
    # The latest human lifecycle transition must be actual acceptance/start.
    # Never use a transfer, status flag, tip message, or a historical accept
    # from a prior generation as an acceptance by the current employee.
    cur.execute("""SELECT id::text,payload,actor_telegram_id,action FROM saas_tenant_audit_events
      WHERE tenant_id=%s::uuid AND entity_type='operator_widget_dialog' AND entity_id=%s
        AND action IN ('widget_accept','widget_start','widget_transfer','widget_close')
      ORDER BY CASE WHEN jsonb_typeof(payload->'work_version')='number'
        THEN (payload->>'work_version')::numeric END DESC NULLS LAST,created_at DESC,id DESC LIMIT 1""",(tenant,event_key((tenant,instance,chat,identity))))
    latest=cur.fetchone() or {}
    saved=(latest.get('payload') or {}).get('training_window') or {}
    if (latest.get('action') not in ('widget_accept','widget_start') or latest.get('actor_telegram_id')!=actor
            or saved.get('schema')!=1 or saved.get('operator')!=actor or saved.get('generation')!=generation
            or saved.get('source_revision')!=source_revision or saved.get('route_revision')!=row['revision']
            or type(saved.get('acceptance_version')) is not int or saved['acceptance_version']>row['version']
            or saved['acceptance_version']!=(latest.get('payload') or {}).get('work_version')
            or type(saved.get('high_id')) is not int or not 0<saved['high_id']<=row['high_id']):
        _reject()
    accepted=_stamp(saved['accepted_at'])
    if accepted>=cutoff:
        _reject()
    # The ordinary widget draft path resolves scope candidates dynamically. It
    # does not prove a dialog-level assignment; never fall back to that set.
    cur.execute("""SELECT a.id::text AS agent_id,a.version AS agent_version,a.name AS agent_name,a.scopes,
        cs.agent_assignment_id::text AS assignment_id,cs.revision AS assignment_revision
      FROM saas_ai_conversation_state cs JOIN saas_ai_agents a
        ON (a.tenant_id,a.id)=(cs.tenant_id,cs.agent_id)
      WHERE cs.tenant_id=%s::uuid AND cs.provider='operator_widget' AND cs.channel_id=%s
        AND cs.conversation_id=%s AND cs.agent_assignment_id IS NOT NULL
        AND a.role='primary' AND a.enabled AND a.archived_at IS NULL FOR SHARE OF cs,a""",(tenant,source_revision,identity))
    binding=cur.fetchone()
    if not binding or not matching_scope(binding['scopes'],'operator_widget',instance):
        _reject('training_widget_assignment_missing')
    return (tenant,instance,chat,identity,row,generation,source_revision,latest,saved,accepted,binding)


def read_window(cur, profile, route, *, cutoff):
    """Return private context only when both boundaries and assignment are proven."""
    (tenant,instance,chat,identity,row,generation,source_revision,latest,saved,accepted,binding)=anchor(
        cur,profile,route,cutoff=cutoff)
    if (row['before_id'] is not None or row['active_snapshot'] is not None
            or row['fetched_at']!=row['upstream_at'] or not row.get('training_checked_through')
            or row.get('training_checked_revision')!=row['revision']
            or _stamp(row['training_checked_through'])<cutoff):
        _reject('training_widget_waiting_for_head')
    cur.execute("""SELECT mid,sender,body,at,attachment,first_seen_at,first_seen_generation,first_seen_revision
      FROM saas_widget_messages WHERE (tenant_id,instance,chat_id,identity)=(%s,%s,%s,%s)
        AND mid>%s AND mid<=%s ORDER BY mid LIMIT 121 FOR SHARE""",
        (tenant,instance,chat,identity,saved['high_id'],row['high_id']))
    messages=cur.fetchall()
    if len(messages)>120:
        _reject()
    result=[]
    prior=accepted
    for message in messages:
        at,seen=_stamp(message['at']),_stamp(message['first_seen_at'])
        if at>cutoff:
            if seen is not None and seen<=cutoff:
                _reject()
            continue
        if (seen is None or not accepted<at<=seen<=cutoff or at<prior or message['attachment']
                or message['first_seen_generation']!=generation or message['first_seen_revision']!=row['revision']
                or message['sender'] not in ('client','operator') or not message['body'].strip()):
            _reject()
        prior=at
        # Operator-origin alone cannot prove whether a staff member or AI sent
        # it. It is training context only, never success/action evidence.
        result.append({**message,'role':'customer' if message['sender']=='client' else 'unverified'})
    if not any(message['role']=='customer' for message in result):
        _reject()
    return {'acceptance_id':latest['id'],'source_revision':source_revision,'work_revision':row['version'],'acceptance_revision':saved['acceptance_version'],
            'accepted_at':accepted,'cutoff':cutoff,
            'assignment':{k:v for k,v in binding.items() if k!='scopes'},'messages':result}


def pin_click(cur, profile, route, click_id, *, received_at):
    """Reserve the first authorized click without waiting for a fresh head.

    The caller commits only this small, redacted receipt before waiting. An
    identical retry cannot expand the interval or switch assignments.
    """
    from uuid import NAMESPACE_URL,uuid5
    from tenant_linear_policy import identifier
    from tenant_platform_core import _json
    from tenant_operator_widget_queue import event_key

    tenant,actor=identifier(profile['tenant_id']),int(profile['telegram_id'])
    if not isinstance(received_at,datetime) or received_at.tzinfo is None:
        _reject()
    # Include the account and actor but deliberately not the route in the
    # command identity. Reusing this click on another chat must be rejected.
    key=uuid5(NAMESPACE_URL,f'beintaskbot:widget-training:{tenant}:{actor}:{identifier(click_id)}')
    params=(str(key),tenant,actor)

    def saved():
        cur.execute("""SELECT payload FROM saas_tenant_audit_events WHERE id=%s::uuid
          AND tenant_id=%s::uuid AND actor_telegram_id=%s AND action='widget_training_click'
          AND entity_type='operator_widget_dialog'""",params)
        row=cur.fetchone()
        return row['payload'] if row else None

    def fingerprint(at):
        (company,instance,chat,identity,row,_,source,latest,_,_,binding)=anchor(cur,profile,route,cutoff=at)
        return {'schema':1,'route':event_key((company,instance,chat,identity)),
                'source_revision':source,'dialog_revision':row['revision'],'acceptance_id':latest['id'],
                'agent_id':binding['agent_id'],'agent_version':binding['agent_version'],
                'assignment_id':binding['assignment_id'],'assignment_revision':binding['assignment_revision'],
                'cutoff':at.isoformat()}

    found=saved()
    if not found:
        proposed=fingerprint(received_at)
        cur.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
          VALUES(%s::uuid,%s::uuid,%s,'widget_training_click','operator_widget_dialog',%s,%s::jsonb)
          ON CONFLICT (id) DO NOTHING""",(*params,proposed['route'],_json(proposed)))
        found=saved()
    if not found or found!=fingerprint(_stamp(found['cutoff'])):
        _reject('training_widget_click_changed')
    return str(key),_stamp(found['cutoff'])
