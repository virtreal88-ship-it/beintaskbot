"""Repeat-contact adapter for the exact active Zernio TikTok Direct route."""
import asyncio
from datetime import datetime, timedelta, timezone

from tenant_ai_follow_up_policy import FollowUpFacts
from tenant_ai_repeat_contact_live import TABLE, configured_rule, enabled, register
from tenant_ai_repeat_contact_policy import decide_repeat
from tenant_zernio_automatic_queue import TABLE as TURNS
from tenant_zernio_automatic_send import send_turn
from tenant_zernio_client import ProtocolError, _date
from tenant_zernio_direct_work import _at
from tenant_zernio_permanent_retirement import is_permanently_retired


def clock():
    return datetime.now(timezone.utc)


def enroll(cur, scope, job, snapshot, when):
    """Only a positively accepted initial send can establish a baseline."""
    cur.execute(f"""SELECT o.provider_message_id,t.owner_telegram_id
      FROM {TURNS} a JOIN saas_zernio_tiktok_outbox o
        USING(tenant_id,source_id,incarnation,account_id,request_id)
      JOIN saas_tenants t ON t.id=a.tenant_id
      WHERE a.tenant_id=%s AND a.source_id=%s AND a.incarnation=%s AND a.account_id=%s
        AND a.request_id=%s AND a.conversation_id=%s AND o.conversation_id=a.conversation_id
        AND a.state='sent' AND o.state='accepted' AND o.provider_message_id IS NOT NULL
        AND o.agent_ref=%s AND o.agent_version=%s AND t.status='active'""",
        (*scope.scope,scope.account_id,job['request_id'],job['conversation_id'],
         snapshot['agent']['id'],snapshot['agent']['version']))
    row = cur.fetchone()
    if not row or not row['owner_telegram_id']:
        return None
    return register(cur,tenant=scope.tenant_id,agent=snapshot['agent']['id'],source=scope.source_id,
        thread=job['conversation_id'],actor=row['owner_telegram_id'],
        initial_request=str(job['request_id']),confirmed_at=when,
        context={'provider':'tiktok','adapter':'zernio_direct','source_revision':scope.incarnation,
                 'account_id':scope.account_id,'initial_provider_id':row['provider_message_id'],
                 'inbound_at':_at(job['inbound_at']).isoformat(),'inbound_id':job['inbound_id'],
                 'work_revision':job['work_revision'],'agent_version':snapshot['agent']['version'],
                 'settings_version':snapshot['settings']['settings_revision_us'],
                 'control_revision':snapshot.get('control_revision')})


def _where():
    return """tenant_id=%s AND channel_id=%s AND context @> %s::jsonb
        AND context->>'source_revision'=%s AND context->>'account_id'=%s"""


def _scope(scope):
    return (scope.tenant_id,scope.source_id,'{"repeat_contact":true,"adapter":"zernio_direct"}',
            scope.incarnation,scope.account_id)


def _take(cur, scope, now):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS available", (TABLE,))
    if not cur.fetchone()['available']:
        return None
    cur.execute(f"""SELECT *,id::text AS request_id,agent_id::text AS agent_ref FROM {TABLE}
        WHERE {_where()} AND state='active' AND check_at<=%s
        ORDER BY check_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""", (*_scope(scope),now))
    row = cur.fetchone()
    if row:
        cur.execute(f"UPDATE {TABLE} SET check_at=%s WHERE tenant_id=%s AND agent_id=%s AND id=%s",
                    (now+timedelta(minutes=2),row['tenant_id'],row['agent_id'],row['id']))
    return row


def _record(cur, row, state, reason, due=None):
    cur.execute(f"""UPDATE {TABLE} SET state=%s,reason=%s,check_at=COALESCE(%s,check_at)
        WHERE tenant_id=%s AND agent_id=%s AND id=%s AND state='active'""",
        (state,reason or '',due,row['tenant_id'],row['agent_id'],row['id']))


def _check(cur, scope, row, now, *, armed=False):
    c=row['context']
    cur.execute(f"""SELECT state,context FROM {TABLE} WHERE {_where()} AND id=%s AND agent_id=%s FOR SHARE""",
                (*_scope(scope),row['id'],row['agent_id']))
    active=cur.fetchone()
    if not active or active['state']!='active' or bool(active['context'].get('attempted'))!=armed:
        return None,'repeat_already_attempted',None
    cur.execute("""SELECT EXISTS (SELECT 1 FROM pg_constraint
        WHERE conrelid=to_regclass('saas_zernio_tiktok_direct_work')
          AND conname='zernio_tiktok_direct_work_operator_state') AS ready""")
    if not cur.fetchone()['ready'] or not is_permanently_retired(cur,(*scope.scope,scope.account_id)):
        return None,'source_send_unverified',None
    rule=configured_rule(cur,scope.tenant_id,row['agent_ref'])
    if not rule or (rule['id'],rule['version'])!=(str(row['scenario_id']),row['scenario_version']):
        return None,'scenario_disabled_or_changed',None
    cur.execute("""SELECT a.id::text,a.version,a.schedule,s.updated_at,s.max_replies_per_chat
      FROM saas_ai_agents a JOIN saas_ai_agent_settings s ON s.tenant_id=a.tenant_id
      JOIN saas_tenants t ON t.id=a.tenant_id
      WHERE a.tenant_id=%s AND a.id=%s AND a.role='primary' AND a.enabled
      AND a.mode='automatic' AND a.archived_at IS NULL AND a.version=%s AND t.status='active'
      AND s.enabled AND s.auto_send_enabled AND NOT s.emergency_stop AND s.operating_mode='active'
      AND (extract(epoch FROM s.updated_at)*1000000)::bigint=%s AND a.scopes @> %s::jsonb
      AND NOT EXISTS (SELECT 1 FROM saas_ai_agents other
        WHERE other.tenant_id=a.tenant_id AND other.id<>a.id AND other.role='primary'
        AND other.mode='automatic' AND other.enabled AND other.archived_at IS NULL
        AND other.scopes @> %s::jsonb)
      FOR SHARE OF a,s,t""",
        (scope.tenant_id,row['agent_id'],c['agent_version'],c['settings_version'],
         *(['[{"provider":"tiktok","channel_id":"'+scope.source_id+'"}]']*2)))
    agent=cur.fetchone()
    if not agent:
        return None,'permission_or_ai_unavailable',None
    cur.execute("""SELECT w.state,w.operator_id,w.revision,w.last_inbound_id
        FROM saas_zernio_tiktok_direct_work w JOIN saas_zernio_tiktok_bindings b
          USING(tenant_id,source_id,account_id,incarnation)
        WHERE w.tenant_id=%s AND w.source_id=%s AND w.incarnation=%s AND w.account_id=%s
          AND w.conversation_id=%s AND b.state='active' FOR SHARE OF w,b""",
        (*scope.scope,scope.account_id,row['conversation_id']))
    work=cur.fetchone()
    cur.execute("""SELECT state,agent_id::text,revision FROM saas_ai_conversation_state
        WHERE tenant_id=%s AND provider='tiktok' AND channel_id=%s AND conversation_id=%s FOR SHARE""",
        (*scope.scope[:2],row['conversation_id']))
    control=cur.fetchone() or {}
    facts=FollowUpFacts(ai_available=True,route_authorized=bool(work),relevant=True,
        customer_replied=bool(work and work['last_inbound_id']!=c['inbound_id']),
        dialog_changed=bool(not work or work['state']!='waiting' or work['operator_id'] is not None
            or work['revision']!=c['work_revision'] or control.get('state','active')!='active'
            or control.get('agent_id') not in (None,row['agent_ref'])
            or control.get('revision')!=c['control_revision']))
    inbound=_at(c['inbound_at'])
    result=decide_repeat(confirmed_reply_at=_at(row['last_step_at']),last_customer_at=inbound,now=now,
        facts=facts,schedule=agent['schedule'] or {},adapter_verified=True,
        send_until=inbound+timedelta(hours=48))
    if result.state!='ready':
        return None,result.reason,result.due_at if result.state=='wait' else None
    cur.execute("""SELECT state,provider_message_id FROM saas_zernio_tiktok_outbox
        WHERE tenant_id=%s AND source_id=%s AND incarnation=%s AND account_id=%s
          AND conversation_id=%s AND request_id<>%s
          AND (state IN ('queued','leased','dispatching','unknown')
              OR (state='accepted' AND created_at>=%s))
        ORDER BY created_at DESC LIMIT 12 FOR SHARE""",
        (*scope.scope,scope.account_id,row['conversation_id'],row['id'],inbound))
    previous=cur.fetchall()
    if (len(previous)!=1 or previous[0]['state']!='accepted'
            or previous[0]['provider_message_id']!=c['initial_provider_id']):
        return None,'conversation_advanced_or_reply_limit',None
    cur.execute('''SELECT count(*) AS n FROM saas_zernio_tiktok_outbox
        WHERE tenant_id=%s AND source_id=%s AND incarnation=%s AND account_id=%s
        AND conversation_id=%s AND state='accepted' AND agent_ref IS NOT NULL''',
        (*scope.scope,scope.account_id,row['conversation_id']))
    if cur.fetchone()['n']>=agent['max_replies_per_chat']:
        return None,'conversation_advanced_or_reply_limit',None
    return {'agent':agent,'fingerprint':(rule['id'],rule['version']),
            'text':rule['config']['steps'][0]['content']},None,None


def provider_silence(page, *, scope, thread, receipt, now):
    """Require the confirmed initial reply to be the single newest provider row."""
    messages=page.get('messages') if isinstance(page,dict) else None
    if not isinstance(messages,list) or not messages:
        return False
    try:
        if any(not isinstance(m,dict) or m.get('accountId')!=scope.account_id
               or m.get('conversationId')!=thread or m.get('platform')!='tiktok'
               or m.get('direction') not in {'incoming','outgoing'}
               or not isinstance(m.get('id'),str) for m in messages):
            return False
        dated=[(_date(m.get('sentAt')),m) for m in messages]
        anchor=[(stamp,m) for stamp,m in dated if m['id']==receipt]
        if len(anchor)!=1:
            return False
        stamp,m=anchor[0]
        return (m['direction']=='outgoing' and m.get('isDeleted') is not True and stamp<=now
                and all(other<stamp for other,row in dated if row is not m))
    except (ProtocolError,TypeError,ValueError):
        return False



def _finish_accepted(cur, scope, row):
    from tenant_zernio_direct_work import close_confirmed_repeat
    c=row['context']
    closed=close_confirmed_repeat(cur,scope,row['conversation_id'],row['id'],
                                c['inbound_id'],c['work_revision'])
    reason='repeat_sent_and_closed' if closed else 'repeat_sent_dialog_changed'
    _record(cur,row,'complete',reason)
    return 'complete'


async def process_one(*, env, scope, transaction, client, now=clock):
    from tenant_zernio_automatic_worker import runtime
    activation=runtime(env)
    if not enabled(scope.tenant_id,env) or not activation or activation[0]!=scope or client.account_id!=scope.account_id:
        return None
    row=await transaction(lambda cur:_take(cur,scope,now()))
    if not row:
        return None

    if (env.get('ZERNIO_TIKTOK_DIRECT_AUTOMATIC_ROLLOUT')=='canary' and
            row['conversation_id']!=env.get('ZERNIO_TIKTOK_DIRECT_AUTOMATIC_CANARY_THREAD')):
        await transaction(lambda cur:_record(cur,row,'stopped','outside_controlled_thread'))
        return 'stopped'

    async def finish(state,reason,due=None):
        await transaction(lambda cur:_record(cur,row,state,reason,due))
        return state

    try:
        if row['context'].get('attempted'):
            # Only the existing durable outbox can confirm a crash-boundary send.
            def accepted(cur):
                cur.execute("""SELECT state FROM saas_zernio_tiktok_outbox
                    WHERE tenant_id=%s AND source_id=%s AND incarnation=%s AND account_id=%s
                      AND conversation_id=%s AND request_id=%s""",
                    (*scope.scope,scope.account_id,row['conversation_id'],row['id']))
                return (cur.fetchone() or {}).get('state')=='accepted'
            if await transaction(accepted):
                return await transaction(lambda cur:_finish_accepted(cur,scope,row))
            return await finish('stopped','send_unconfirmed')
        proof,reason,due=await transaction(lambda cur:_check(cur,scope,row,now()))
        if not proof:
            return await finish('active' if due else 'stopped',reason,due)
        async with asyncio.timeout(4):
            page=await client.list_messages(row['conversation_id'],limit=20)
        c=row['context']
        if not provider_silence(page,scope=scope,thread=row['conversation_id'],
                                receipt=c['initial_provider_id'],now=now()):
            return await finish('stopped','provider_silence_unverified')

        def arm(cur):
            cur.execute(f"""UPDATE {TABLE} SET context=context || '{{"attempted":true}}'::jsonb
                WHERE tenant_id=%s AND agent_id=%s AND id=%s AND state='active'
                AND NOT (context @> '{{"attempted":true}}') RETURNING id""",
                (row['tenant_id'],row['agent_id'],row['id']))
            return cur.fetchone() is not None

        if not await transaction(arm):
            return None
        checked_at=now()

        def recheck(cur,_job,instant):
            if (not enabled(scope.tenant_id,env) or runtime(env)!=activation or
                    not checked_at<=instant<checked_at+timedelta(seconds=15)):
                return None,'source_send_unverified'
            current,why,_=_check(cur,scope,row,instant,armed=True)
            return current,why

        job={**c,'request_id':row['request_id'],'conversation_id':row['conversation_id']}
        state,why=await send_turn(scope,job,proof,proof['text'],
            transaction=transaction,current=recheck,client=client)
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning('TikTok repeat-contact boundary: %s',type(error).__name__)
        # A durable attempt marker makes a later check receipt-only.
        if 'checked_at' in locals():
            return 'pending_receipt'
        return await finish('stopped','source_send_unverified')
    if state=='sent':
        return await transaction(lambda cur:_finish_accepted(cur,scope,row))
    return await finish('stopped',why or 'send_unconfirmed')
