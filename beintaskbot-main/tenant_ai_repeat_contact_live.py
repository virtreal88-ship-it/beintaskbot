"""Use the existing Follow-ups journal for an opt-in, single live text step."""

import json
import os
from uuid import NAMESPACE_URL, uuid5

from tenant_ai_repeat_contact_policy import DELAY

TABLE = 'saas_ai_follow_up_live'
FLAG = 'AI_REPEAT_CONTACT_LIVE_ENABLED'


def enabled(tenant, env=None):
    env=os.environ if env is None else env
    return env.get(FLAG)=='1' and bool(tenant) and env.get('AI_REPEAT_CONTACT_TENANT')==str(tenant)


def configured_rule(cur, tenant, agent):
    cur.execute("""SELECT id::text,version,config FROM saas_ai_follow_up_scenarios
        WHERE tenant_id=%s AND agent_id=%s
          AND config @> '{"enabled":true,"automatic_on_silence":true}'
        ORDER BY id LIMIT 2 FOR SHARE""", (tenant, agent))
    rows = cur.fetchall()
    return rows[0] if len(rows) == 1 else None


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
         json.dumps({**context, 'repeat_contact': True}), rule['version'],
         confirmed_at, confirmed_at + DELAY,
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
    inbound=datetime.fromtimestamp(item['ts_us']/1_000_000,timezone.utc)
    decision=decide_repeat(confirmed_reply_at=confirmed_at,last_customer_at=inbound,
        now=confirmed_at,facts=FollowUpFacts(ai_available=True,route_authorized=True,relevant=True),
        schedule=agent.get('schedule') or {},adapter_verified=True,send_until=inbound+DELAY)
    if decision.reason!='source_window_closed':
        return None
    cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s AND status='active'",(active[0],))
    owner=(cur.fetchone() or {}).get('owner_telegram_id')
    if not owner:
        return None
    return register(cur,tenant=active[0],agent=agent['id'],source=active[1],thread=item['thread'],
        actor=owner,initial_request=str(request),confirmed_at=confirmed_at,
        context={'provider':'instagram','adapter':'instagram_standard','source_revision':item['source_revision']},
        stop_reason=decision.reason)


def recent(cur, tenant, agent):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS available",(TABLE,))
    if not cur.fetchone()['available']:
        return []
    cur.execute(f"""SELECT context->>'provider' AS source,reason,state,check_at,last_step_at
        FROM {TABLE} WHERE tenant_id=%s AND agent_id=%s AND context @> '{{"repeat_contact":true}}'
        ORDER BY created_at DESC,id LIMIT 15""",(tenant,agent))
    return cur.fetchall()
