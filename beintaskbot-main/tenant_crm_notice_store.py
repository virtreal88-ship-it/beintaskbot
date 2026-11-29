"""Bounded round-robin observations; plan/observe in one DB transaction."""
import json
import uuid
import re
from datetime import datetime, timezone
from tenant_platform import _connect, _read_tenant_workflow
from tenant_crm_notice_schema import ensure_schema
from tenant_crm_notice_policy import eligible, transitions, task_route
from tenant_proactive_risk_policy import analyze_crm_task, source_timestamp, crm_scope_from_connection
from tenant_proactive_risk_schema import ensure_schema as ensure_risk_schema
from tenant_proactive_risk_store import replace_source_findings, mark_checked

RESOURCES = {
    'lead': ('saas_crm_deals', 'kommo_lead_id'),
    'task': ('saas_crm_tasks', 'kommo_task_id'),
    'message': ('saas_crm_messages', 'external_id'),
}


def profiles(cur, tenant: str) -> list[dict]:
    cur.execute('''SELECT m.*,t.name AS tenant_name,t.status AS tenant_status,t.modules,t.notification_rules,t.onboarding
      FROM saas_tenant_members m JOIN saas_tenants t ON t.id=m.tenant_id
      WHERE m.tenant_id=%s::uuid AND m.active=TRUE''', (tenant,))
    rows = cur.fetchall()
    workflow = _read_tenant_workflow(cur, tenant)
    return [{**row, 'tenant_id': tenant, 'workflow': workflow} for row in rows]


def connection_id(cur, tenant: str) -> str:
    cur.execute("SELECT account_domain,connected_at FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='kommo' AND status='connected'", (tenant,))
    row = cur.fetchone()
    return str(row['account_domain']) + ':' + str(row['connected_at']) if row and row.get('account_domain') else ''


def resource(cur, tenant: str, kind: str, key: str) -> dict | None:
    table, field = RESOURCES[kind]  # fixed server constants, never user SQL
    cur.execute(f'SELECT * FROM {table} WHERE tenant_id=%s::uuid AND {field}::text=%s', (tenant, key))
    row = cur.fetchone()
    return hydrate(cur, tenant, kind, row) if row else None


def hydrate(cur, tenant: str, kind: str, row: dict) -> dict:
    row = {**row, 'tenant_id': tenant}
    if kind in {'task', 'message'} and row.get('kommo_lead_id'):
        cur.execute('SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s',
                    (tenant, row['kommo_lead_id']))
        row['deal'] = cur.fetchone()
    return row


def connect_dialog_route(row: dict) -> dict | None:
    """Build a bounded route only from the persisted, tenant-owned Connect message facts."""
    raw=row.get('raw') or {}
    if (not isinstance(raw,dict) or row.get('direction')!='incoming'
            or not str(row.get('channel') or '').startswith('connect:')):
        return None
    try:
        channel=str(uuid.UUID(str(raw.get('channelId') or '')))
        lead_id=int(row.get('kommo_lead_id'))
    except (ValueError,TypeError,AttributeError):
        return None
    conversation=str(raw.get('conversationId') or '').strip()
    if (str(row.get('channel'))!='connect:'+channel or not 0<lead_id<10**20
            or not conversation or len(conversation)>220 or re.search(r'[\x00-\x1f\x7f]',conversation)):
        return None
    return {'provider':'connect','lead_id':lead_id,'channel_id':channel,'conversation_id':conversation}


def _can_handle_incoming(cur, member, row):
    from tenant_connect_dialog_equivalence import canonical
    from tenant_dialog_access import require_source
    from tenant_dialog_lifecycle import _row, enabled, require_access
    from tenant_linear_policy import TenantLinearError
    from tenant_policy import TenantPolicy

    tenant, actor = str(member['tenant_id']), int(member['telegram_id'])
    policy = TenantPolicy(member)
    if not policy.allows_action('dialogs', 'update'):
        return False
    route = connect_dialog_route(row)
    try:
        if str(row.get('channel') or '').startswith('connect:'):
            if not route:
                return False
            channel = route['channel_id']
            require_source(cur, tenant, policy, 'connect', channel, 'update')
            if enabled(cur, tenant):
                conversation = canonical(cur, tenant, channel, route['conversation_id'])
                state = (_row(cur, tenant, channel, conversation) or {}).get('state', 'waiting')
                if state == 'accepted':
                    require_access(cur, tenant, actor, 'connect', channel, conversation, action='update')
                elif state != 'waiting':
                    return False
        else:
            require_source(cur, tenant, policy, 'kommo', str(row.get('channel') or ''), 'update')
    except TenantLinearError:
        return False
    return True


def plan(cur, tenant: str, kind: str, key: str, row: dict, event: str, version: str, members: list[dict], connection: str, *, channels=('telegram','push')) -> None:
    from tenant_dialog_rollout import guard as rollout_guard
    rollout_guard(cur, tenant)
    # Freeze permitted recipients now, then recheck at claim. No catch-up on opt-in.
    event_id = str(uuid.uuid4())
    payload={'connection': connection, 'route': task_route(row), 'due_at': row.get('due_at')}
    if event=='incoming_message' and kind=='message':
        dialog_route=connect_dialog_route(row)
        if dialog_route:payload['connect_dialog']=dialog_route
    cur.execute('''INSERT INTO saas_crm_notice_events(id,tenant_id,event,kind,source_key,version,payload)
      VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s::jsonb)
      ON CONFLICT(tenant_id,event,source_key,version) DO NOTHING RETURNING id''',
      (event_id, tenant, event, kind, key, connection + ':' + version, json.dumps(payload, default=str)))
    if not cur.fetchone(): return
    for member in members:
        recipient = member['telegram_id']
        if 'telegram' in channels and source_eligible(cur,member, event, row, 'telegram'):
            cur.execute('''INSERT INTO saas_crm_notice_deliveries(tenant_id,event_id,recipient_id,channel)
              VALUES(%s::uuid,%s::uuid,%s,'telegram') ON CONFLICT DO NOTHING''', (tenant, event_id, recipient))
        if 'push' in channels and source_eligible(cur,member, event, row, 'push'):
            cur.execute('''INSERT INTO saas_crm_notice_deliveries(tenant_id,event_id,recipient_id,channel,endpoint_hash)
              SELECT %s::uuid,%s::uuid,b.telegram_id,'push',b.endpoint_hash
              FROM saas_member_push_devices b JOIN saas_push_devices p USING(endpoint_hash)
              WHERE b.tenant_id=%s::uuid AND b.telegram_id=%s AND b.active=TRUE
                AND p.owner_telegram_id=b.telegram_id ON CONFLICT DO NOTHING''', (tenant, event_id, tenant, recipient))


def plan_connect_message(cur, tenant: str, channel_id: str, conversation_id: str,
                         lead_id: int, external_id: str, message: dict) -> None:
    """Use the existing notice outbox for one newly accepted Connect inbound; no Telegram side effect."""
    row={'tenant_id':str(tenant),'kommo_lead_id':lead_id,'external_id':str(external_id),
         'channel':'connect:'+str(channel_id),'direction':'incoming','raw':message or {}}
    route=connect_dialog_route(row)
    if not route or route['channel_id']!=str(channel_id) or route['conversation_id']!=str(conversation_id):
        return
    plan(cur,str(tenant),'message',str(external_id),row,'incoming_message','incoming',
         profiles(cur,str(tenant)),connection_id(cur,str(tenant)),channels=('push',))


def cleanup_expired_risk_findings(cur) -> None:
    """Expire old CRM findings only after their exact connection scope is inactive."""
    cur.execute('''WITH expired AS (
      SELECT tenant_id,source_kind,source_id,rule_id FROM saas_proactive_risk_findings f
      WHERE source_kind='crm_task' AND checked_at<now()-interval '90 days'
        AND NOT EXISTS (
          SELECT 1 FROM saas_tenant_integrations i
          WHERE i.tenant_id=f.tenant_id AND i.provider='kommo' AND i.status='connected'
            AND f.source_scope=i.account_domain||':'||floor(extract(epoch from i.connected_at)*1000000)::bigint::text)
      ORDER BY checked_at LIMIT 100 FOR UPDATE SKIP LOCKED)
      DELETE FROM saas_proactive_risk_findings f USING expired e
      WHERE f.tenant_id=e.tenant_id AND f.source_kind=e.source_kind
        AND f.source_id=e.source_id AND f.rule_id=e.rule_id''')


def observe() -> int:
    with _connect() as conn:
        ensure_schema(conn)
        ensure_risk_schema(conn)
        with conn.cursor() as cur:
            cleanup_expired_risk_findings(cur)
            cur.execute("INSERT INTO saas_crm_notice_scan(tenant_id) SELECT id FROM saas_tenants WHERE status='active' ON CONFLICT DO NOTHING")
            cur.execute('''SELECT s.* FROM saas_crm_notice_scan s JOIN saas_tenants t ON t.id=s.tenant_id
              WHERE t.status='active' AND s.next_scan<=now()
                AND EXISTS(SELECT 1 FROM saas_tenant_integrations i WHERE i.tenant_id=s.tenant_id AND i.provider='kommo' AND i.status='connected')
              ORDER BY s.next_scan,s.tenant_id
              LIMIT 1 FOR UPDATE OF s SKIP LOCKED''')
            scan = cur.fetchone()
            if not scan:
                conn.commit(); return 0
            tenant, positions = str(scan['tenant_id']), dict(scan['positions'])
            from tenant_dialog_rollout import guard as rollout_guard
            rollout_guard(cur, tenant)
            connection = connection_id(cur, tenant)
            if connection != scan['connection_id']:
                positions = {}
                scan['baseline'] = datetime.now(timezone.utc)
                cur.execute('DELETE FROM saas_crm_notice_observations WHERE tenant_id=%s::uuid', (tenant,))
                cur.execute('UPDATE saas_crm_notice_scan SET baseline=%s,connection_id=%s WHERE tenant_id=%s::uuid', (scan['baseline'], connection, tenant))
            members = profiles(cur, tenant)
            count = 0
            for kind, (table, field) in RESOURCES.items():
                cur.execute(f'''SELECT *,{field}::text AS source_key FROM {table}
                  WHERE tenant_id=%s::uuid AND {field}::text>%s ORDER BY {field}::text LIMIT 50''',
                  (tenant, positions.get(kind, '')))
                rows = cur.fetchall()
                cur.execute('''SELECT source_key,state FROM saas_crm_notice_observations
                  WHERE tenant_id=%s::uuid AND kind=%s AND source_key=ANY(%s)''', (tenant, kind, [row['source_key'] for row in rows]))
                previous = {row['source_key']: row['state'] for row in cur.fetchall()}
                leads = {}
                if kind != 'lead':
                    cur.execute('SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=ANY(%s)', (tenant, [row['kommo_lead_id'] for row in rows if row.get('kommo_lead_id')]))
                    leads = {row['kommo_lead_id']: row for row in cur.fetchall()}
                observations = []
                for row in rows:
                    key = row['source_key']
                    row = {**row, 'tenant_id': tenant}
                    if kind != 'lead': row['deal'] = leads.get(row.get('kommo_lead_id'))
                    state, events = transitions(kind, row, previous.get(key), scan['baseline'], datetime.now(timezone.utc))
                    for event, stamp in events:
                        if event == 'incoming_message' and str(row.get('channel') or '').startswith('connect:'):
                            channels = ('telegram',)
                        else:
                            channels = ('telegram', 'push')
                        plan(cur, tenant, kind, key, row, event, stamp, members, connection, channels=channels)
                    if kind == 'task':
                        raw = row.get('raw') or {}
                        source_version = str(raw.get('updated_at') or row.get('synced_at') or row.get('due_at') or '')
                        findings = [] if row.get('completed') is True else analyze_crm_task(row)
                        replace_source_findings(cur, tenant, 'crm_task', key, source_version,
                            'CRM task ' + key, findings, source_scope=crm_scope_from_connection(connection),
                            source_checked_at=source_timestamp(row.get('synced_at')))
                    observations.append((tenant, kind, key, json.dumps(state)))
                    count += 1
                if observations:
                    cur.executemany('''INSERT INTO saas_crm_notice_observations(tenant_id,kind,source_key,state)
                      VALUES(%s::uuid,%s,%s,%s::jsonb) ON CONFLICT(tenant_id,kind,source_key) DO UPDATE SET state=EXCLUDED.state''', observations)
                if kind == 'task' and len(rows) < 50:
                    mark_checked(cur, tenant, 'crm_task', crm_scope_from_connection(connection))
                positions[kind] = rows[-1]['source_key'] if len(rows) == 50 else ''
            cur.execute("UPDATE saas_crm_notice_scan SET positions=%s::jsonb,next_scan=now()+interval '1 minute' WHERE tenant_id=%s::uuid", (json.dumps(positions), tenant))
        conn.commit()
    return count


def _dialog_notice_visible(cur,member,event,row):
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled, require_access
    from tenant_linear_policy import TenantLinearError
    if event!='incoming_message' or not lifecycle_enabled(cur, str(member['tenant_id'])) or not str(row.get('channel') or '').startswith('connect:'):
        return True
    route=connect_dialog_route(row)
    if not route:return False
    try:
        require_access(cur,str(member['tenant_id']),int(member['telegram_id']),'connect',route['channel_id'],route['conversation_id'],
                       owner=member.get('role')=='owner')
    except TenantLinearError:return False
    return True


def _source_visible(cur,member,event,row,channel):
    """Exact source check at both enqueue and current-recipient claim."""
    from tenant_policy import TenantPolicy
    from tenant_dialog_access import scope,require_source
    from tenant_linear_policy import TenantLinearError
    from tenant_scoped_access import scoped_access_enabled
    if event=='incoming_message':
        from tenant_dialog_rollout import guard as rollout_guard
        rollout_guard(cur, str(member['tenant_id']))
    if event!='incoming_message' or not scoped_access_enabled():
        return eligible(member,event,row,channel) and _dialog_notice_visible(cur,member,event,row)
    from tenant_scoped_access_store import read_access_profile
    current=read_access_profile(cur,member['tenant_id'],member['telegram_id'],lock=True)
    if not current:return False
    member={**member,**current};policy=TenantPolicy(member)
    if scope(policy) is None:return eligible(member,event,row,channel) and _dialog_notice_visible(cur,member,event,row)
    source=str(row.get('channel') or '')
    try:
        require_source(cur,str(member['tenant_id']),policy,
          'connect' if source.startswith('connect:') else 'kommo',source.removeprefix('connect:'))
    except TenantLinearError:return False
    return eligible(member,event,row,channel,source_allowed=True) and _dialog_notice_visible(cur,member,event,row)


def source_eligible(cur, member, event, row, channel):
    """Authorize the same live operator at enqueue, dispatch and browser display."""
    if not _source_visible(cur, member, event, row, channel):
        return False
    return event != 'incoming_message' or channel != 'push' or _can_handle_incoming(cur, member, row)


def incoming_route(cur, row):
    """Resolve the current exact route without looking up notification content."""
    tenant = str(row['tenant_id'])
    if str(row.get('channel') or '').startswith('connect:'):
        route = connect_dialog_route(row)
        if not route:
            return None
        cur.execute("""SELECT 1 FROM saas_connect_conversations c
          JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id AND ch.active
          WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid
            AND c.conversation_id=%s AND c.lead_id=%s""",
          (tenant, route['channel_id'], route['conversation_id'], route['lead_id']))
        if not cur.fetchone():
            return None
        from tenant_whatsapp_native_rollout import modes
        native = modes(cur, tenant).get(route['channel_id'])
        if native is not None:
            return route if native['enabled'] and not native['paused'] else None
        cur.execute("""SELECT 1 FROM saas_tenant_integrations
          WHERE tenant_id=%s::uuid AND provider='connect' AND status='connected'""", (tenant,))
        return route if cur.fetchone() else None

    deal = row.get('deal') or {}
    lead = deal.get('kommo_lead_id')
    channel = str(row.get('channel') or '')
    if not lead or deal.get('deleted_at') or not connection_id(cur, tenant):
        return None
    cur.execute("""SELECT channel_id,conversation_id FROM saas_ai_agent_jobs
      WHERE tenant_id=%s::uuid AND provider='kommo' AND lead_id=%s
      ORDER BY updated_at DESC LIMIT 1""", (tenant, lead))
    job = cur.fetchone() or {}
    # A different job channel cannot stand in for the actual message source.
    if job.get('channel_id') and str(job['channel_id']) != channel:
        return None
    return {'provider':'kommo','lead_id':lead,'channel_id':channel,
            'conversation_id':str(job.get('conversation_id') or '')}
