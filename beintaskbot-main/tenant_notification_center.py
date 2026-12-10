"""Personal notification ledger reads; no transports, subscriptions or AI calls."""
import base64
from datetime import datetime
import json
from urllib.parse import urlencode

from tenant_ai_agent_access import tenant_status_allows_management
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect, _read_tenant_workflow
from tenant_policy import TenantPolicy


def _access(cur, profile):
    if not isinstance(profile, dict):
        raise TenantLinearError('Нет доступа.', 403)
    tenant = identifier(profile.get('tenant_id'))
    from tenant_dialog_rollout import guard as rollout_guard
    rollout_guard(cur, tenant)
    try:
        actor = int(profile.get('telegram_id'))
    except (TypeError, ValueError):
        raise TenantLinearError('Нет доступа.', 403) from None
    cur.execute('''SELECT m.*,t.status AS tenant_status,t.modules,t.onboarding,t.notification_rules
      FROM saas_tenant_members m JOIN saas_tenants t ON t.id=m.tenant_id
      WHERE m.tenant_id=%s::uuid AND m.telegram_id=%s FOR SHARE OF m,t''', (tenant, actor))
    member = cur.fetchone()
    if not member or member.get('active') is not True or not tenant_status_allows_management(member.get('tenant_status')):
        raise TenantLinearError('Нет доступа к активной компании.', 403)
    return tenant, actor, TenantPolicy({**member, 'tenant_id': tenant,
        'workflow': _read_tenant_workflow(cur, tenant)})


def _parameter_bytes(column):
    """Compare a query value exactly as URLSearchParams decodes it.

    Encode literal characters and percent escapes to hex rather than decoding
    arbitrary bytes as UTF-8. Malformed or invalid UTF-8 escapes cannot abort a
    whole notification read, and double encoding never matches a different JID.
    The SQL column expression is fixed by this module, never supplied by users.
    """
    # Literal percent signs in parametrized SQL are parsed by psycopg before
    # PostgreSQL sees the regex. Construct them in SQL to keep both drivers
    # on the same exact URL-decoding predicate.
    return """(SELECT string_agg(CASE WHEN part[1] ~ ('^' || chr(37) || '[0-9A-Fa-f]{2}$')
      THEN lower(substring(part[1] from 2))
      ELSE encode(convert_to(replace(part[1],'+',' '),'UTF8'),'hex') END,
      '' ORDER BY part_order)
      FROM regexp_matches(""" + column + """, '(' || chr(37) || '[0-9A-Fa-f]{2}|.)', 'g')
        WITH ORDINALITY AS query_parts(part,part_order))"""


def _eligible(cur, tenant, actor, policy):
    """One predicate for rows, unread count and read mutation, including revoked access.

    CTE inlining lets the unread count use the existing personal/read_at index;
    pagination never returns the employee's full notification history.
    """
    from tenant_dialog_access import scope,sql_filter
    dialog_scope=scope(policy)
    def module_allowed(module):
        if module=='support' and policy.action_scope('support','view') is not None:
            return policy.action_scope('support','view')!='none'
        return dialog_scope!='none' if module=='dialogs' and dialog_scope is not None else policy.legacy_allows(module) if module=='dialogs' else policy.allows(module)
    modules = ('tasks', 'deals', 'customers', 'dialogs', 'support', 'hot_orders',
               'linear', 'finance', 'employees', 'settings', 'integrations',
               'ai_agents', 'night_report')
    module_case = 'CASE p.module ' + ' '.join(
        "WHEN '" + module + "' THEN " + ('TRUE' if module_allowed(module) else 'FALSE')
        for module in modules) + " WHEN 'account' THEN TRUE WHEN 'approvals' THEN " + (
        'TRUE' if policy.privileged and any(policy.allows(m) for m in ('tasks', 'deals', 'hot_orders')) else 'FALSE') + ' ELSE FALSE END'
    cur.execute("""SELECT to_regclass('saas_dialog_consultation_replies') IS NOT NULL AS replies,
      to_regclass('saas_support_tickets') IS NOT NULL AS tickets,
      to_regclass('saas_connect_dialog_links') IS NOT NULL AS links,
      to_regclass('saas_support_events') IS NOT NULL AS events,
      to_regclass('saas_internal_consultations') IS NOT NULL AS consultations,
      to_regclass('saas_tenant_webhook_events') IS NOT NULL AS webhooks,
      to_regclass('saas_approval_notification_events') IS NOT NULL AS approval_events,
      to_regclass('saas_instagram_notice_cursor') IS NOT NULL AND to_regclass('saas_instagram_dialog_work') IS NOT NULL
        AND to_regclass('saas_crm_notice_events') IS NOT NULL AS instagram_notices,
      to_regclass('saas_task_commands') IS NOT NULL AS approval_commands,
      to_regclass('saas_linear_notice_events') IS NOT NULL AND
        to_regclass('saas_linear_snapshots') IS NOT NULL AS linear_notices""")
    ready = cur.fetchone() or {}
    from tenant_instagram_notices import bell_guard
    instagram_guard,instagram_args=bell_guard(policy,ready.get('instagram_notices'))
    from tenant_notifications import notification_channels
    linear_guard, linear_args = 'FALSE', []
    if (ready.get('linear_notices') and policy.profile.get('tenant_status')=='active'
            and 'internal' in notification_channels(policy, event='linear_done', tenant_id=tenant)):
        # The proof of visibility was obtained from this exact snapshot, role
        # and Linear configuration. Hide stale rows rather than exposing old scope.
        linear_guard = """split_part(p.event_key,':',3)=%s AND EXISTS (
          SELECT 1 FROM saas_linear_notice_events le
          JOIN saas_linear_snapshots ls USING(tenant_id,issue_id)
          JOIN saas_tenant_integrations li ON li.tenant_id=le.tenant_id AND li.provider='linear'
          WHERE le.tenant_id=p.tenant_id AND le.id=CASE WHEN
            split_part(p.event_key,':',2) ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
            THEN split_part(p.event_key,':',2)::uuid END
          AND le.event='linear_done' AND ls.source_version=le.source_version AND li.status='connected'
          AND li.metadata->'settings'->'workflow'->'enabled'='true'::jsonb
          AND li.metadata->'settings'->'workflow'->'sync_enabled'='true'::jsonb
          AND ls.source_scope=floor(extract(epoch from li.updated_at)*1000000)::bigint::text||':'||
            (li.metadata->'settings'->>'team_id')
        )"""
        linear_args = [policy.profile['role']]
    consult_joins = ''
    consult_columns = 'NULL::text AS reply_id,NULL::text AS consultation_id,NULL::text AS source_channel,NULL::text AS source_conversation,NULL::bigint AS source_lead,NULL::text AS case_id'
    consult_guard = 'FALSE'
    if ready.get('replies'):
        consult_joins = '''LEFT JOIN saas_dialog_consultation_replies r ON r.tenant_id=n.tenant_id
          AND r.id::text=CASE WHEN split_part(n.event_key,':',1)='dialog_consultation' THEN split_part(n.event_key,':',2) ELSE '' END
          LEFT JOIN saas_internal_consultations c ON c.tenant_id=r.tenant_id AND c.id=r.consultation_id
          LEFT JOIN saas_connect_conversations v ON v.tenant_id=c.tenant_id
            AND v.connect_channel_id=c.channel_id AND v.conversation_id=c.conversation_id
          LEFT JOIN saas_connect_channels ch ON ch.tenant_id=v.tenant_id AND ch.connect_channel_id=v.connect_channel_id'''
        consult_columns = 'r.id::text AS reply_id,c.id::text AS consultation_id,c.channel_id::text AS source_channel,c.conversation_id AS source_conversation,v.lead_id AS source_lead,c.case_id::text AS case_id'
        consult_guard = ('TRUE' if module_allowed('dialogs') else 'FALSE') + ' AND '+sql_filter(policy,"'connect'",'c.channel_id::text')+''' AND r.id IS NOT NULL AND v.lead_id IS NOT NULL AND ch.active=TRUE'''
        consult_guard += ' AND (c.case_id IS NULL OR ' + ('TRUE' if module_allowed('support') else 'FALSE') + ')'
        from tenant_dialog_lifecycle import visibility_sql
        consult_guard += ' AND '+visibility_sql(cur,policy,"'connect'",'c.channel_id::text','c.conversation_id')
        if ready.get('links'):
            consult_guard += ''' AND NOT EXISTS(SELECT 1 FROM saas_connect_dialog_links dl
              WHERE dl.tenant_id=c.tenant_id AND dl.channel_id=c.channel_id AND dl.source_id=c.conversation_id AND dl.active)'''
    # Recover old links from exact durable event receipts, before applying
    # module visibility. Never infer a case from the latest ticket or a lead
    # number that could belong to either Connect or Kommo.
    case_joins=''
    proof_ctes=[]
    proof_params=[]
    approval_join=''
    approval_column='FALSE AS approval_finished'
    if ready.get('approval_events') and ready.get('approval_commands'):
        # Legacy event keys omit the creator. Never guess which command owns
        # a key shared by multiple creators, or infer completion from absence.
        proof_ctes.append('''finished_approval_proofs AS MATERIALIZED (
          SELECT e.request_id::text||':'||e.event AS notification_event_key
          FROM saas_approval_notification_events e
          LEFT JOIN saas_task_commands c USING(tenant_id,actor_id,request_id)
          WHERE e.tenant_id=%s::uuid
            AND e.event IN ('task_approval_requested','task_completion_requested')
          GROUP BY e.request_id,e.event
          HAVING count(*)=1 AND bool_and(e.expanded AND
            COALESCE(c.state->>'step' IN ('done','rejected'),FALSE))
        )''')
        proof_params.append(tenant)
        approval_join=' LEFT JOIN finished_approval_proofs ap ON ap.notification_event_key=n.event_key'
        approval_column='(ap.notification_event_key IS NOT NULL) AS approval_finished'
    handoff_case='NULL::text'
    consultation_case='NULL::text'
    consultation_id='NULL::text'
    consultation_reason="''::text"
    if ready.get('tickets') and ready.get('events'):
        proof_ctes.append('''handoff_proofs AS MATERIALIZED (
          SELECT DISTINCT 'ai_handoff:'||st.conversation_id||':'||substring(se.event_key from 9) AS notification_event_key,
            st.id::text AS case_id FROM saas_support_events se
          JOIN saas_support_tickets st ON st.tenant_id=se.tenant_id AND st.id=se.ticket_id
          JOIN saas_connect_conversations cv ON cv.tenant_id=st.tenant_id
            AND cv.connect_channel_id=st.channel_id AND cv.conversation_id=st.conversation_id
          JOIN saas_connect_channels cc ON cc.tenant_id=cv.tenant_id AND cc.connect_channel_id=cv.connect_channel_id
          WHERE se.tenant_id=%s::uuid AND se.event_key LIKE 'handoff:%%'
        ), handoff_unique AS MATERIALIZED (
          SELECT notification_event_key,min(case_id) AS case_id,count(*) AS matches
          FROM handoff_proofs GROUP BY notification_event_key
        )''')
        proof_params.append(tenant)
        case_joins+=''' LEFT JOIN handoff_unique hu ON hu.notification_event_key=n.event_key
          LEFT JOIN handoff_proofs he ON he.notification_event_key=n.event_key
            AND he.case_id=lower(substring(n.target_url from '[?&]support_ticket_id=([^&#]+)'))'''
        handoff_case="""CASE WHEN COALESCE(substring(n.target_url from '[?&]support_ticket_id=([^&#]+)'),'')=''
          THEN CASE WHEN hu.matches=1 THEN hu.case_id END ELSE he.case_id END"""
    if ready.get('tickets') and ready.get('consultations'):
        case_joins+=''' LEFT JOIN saas_internal_consultations ic ON ic.tenant_id=n.tenant_id
          AND n.event_key='ai_consultation:'||ic.request_key
          LEFT JOIN saas_support_tickets it ON it.tenant_id=ic.tenant_id AND it.id=ic.case_id
            AND it.channel_id=ic.channel_id AND it.conversation_id=ic.conversation_id
          LEFT JOIN saas_connect_conversations iv ON iv.tenant_id=it.tenant_id
            AND iv.connect_channel_id=it.channel_id AND iv.conversation_id=it.conversation_id
          LEFT JOIN saas_connect_channels ich ON ich.tenant_id=iv.tenant_id AND ich.connect_channel_id=iv.connect_channel_id'''
        consultation_case='CASE WHEN ich.connect_channel_id IS NOT NULL THEN it.id::text END'
        consultation_id='ic.id::text'
        consultation_reason="COALESCE(NULLIF(ic.evidence->>'reason_code',''),ic.evidence->>'signal','')"
    kommo_proven='FALSE'
    if ready.get('webhooks'):
        proof_ctes.append('''kommo_proofs AS MATERIALIZED (
          SELECT DISTINCT 'ai_handoff:'||(payload->>'chat_id')||':'||fingerprint AS notification_event_key,
            payload->>'lead_id' AS lead_id FROM saas_tenant_webhook_events
          WHERE tenant_id=%s::uuid AND provider='kommo'
        )''')
        proof_params.append(tenant)
        case_joins+=''' LEFT JOIN kommo_proofs kp ON kp.notification_event_key=n.event_key
          AND kp.lead_id=substring(n.target_url from '[?&]deal_id=([^&#]+)')'''
        kommo_proven='kp.notification_event_key IS NOT NULL'
    case_columns='''COALESCE('''+handoff_case+','+consultation_case+''') AS case_target_id,
        '''+consultation_id+''' AS case_consultation_id,
        CASE WHEN '''+handoff_case+''' IS NOT NULL THEN n.body ELSE '''+consultation_reason+''' END AS case_reason_code,
        ('''+kommo_proven+''') AS kommo_proven'''
    ticket_guard = "p.target_ticket=''"
    if ready.get('tickets'):
        ticket_guard += ''' OR EXISTS(SELECT 1 FROM saas_support_tickets st
          WHERE st.tenant_id=p.tenant_id AND st.id::text=p.target_ticket)'''
    dialog_guard = '''(p.target_lead='' AND p.target_channel='' AND p.target_conversation='') OR EXISTS(
      SELECT 1 FROM saas_connect_conversations cv JOIN saas_connect_channels cc
        ON cc.tenant_id=cv.tenant_id AND cc.connect_channel_id=cv.connect_channel_id
      WHERE cv.tenant_id=p.tenant_id AND cv.lead_id::text=p.target_lead
        AND cv.connect_channel_id::text=p.target_channel AND p.target_conversation<>'' AND cc.active=TRUE
        AND encode(convert_to(cv.conversation_id,'UTF8'),'hex')=''' + _parameter_bytes('p.target_conversation') + ')'
    from tenant_dialog_lifecycle import visibility_sql
    dialog_guard=dialog_guard[:-1]+' AND '+visibility_sql(cur,policy,"'connect'",'cv.connect_channel_id::text','cv.conversation_id')+')'
    if dialog_scope is not None:
        dialog_guard='('+dialog_guard+') AND '+sql_filter(policy,"'connect'",'p.target_channel')
    deal_scope, deal_args = [], []
    if policy.profile.get('role') == 'owner':
        deal_scope.append('TRUE')
    else:
        for item in policy.pipeline_scope():
            clause = 'd.pipeline_id=%s'; deal_args.append(item['pipeline_id'])
            if item['status_ids']:
                clause += ' AND d.status_id=ANY(%s::bigint[])'; deal_args.append(item['status_ids'])
            deal_scope.append('(' + clause + ')')
    deal_guard = '''p.target_deal='' OR EXISTS(SELECT 1 FROM saas_crm_deals d
      WHERE d.tenant_id=p.tenant_id AND d.kommo_lead_id::text=p.target_deal AND d.deleted_at IS NULL AND (''' + (' OR '.join(deal_scope) or 'FALSE') + '))'
    support_guard, support_args = 'TRUE', []
    if policy.action_scope('support','view') is not None:
        from tenant_support_access import predicate
        support_sql, support_args = predicate(policy,alias='scope_ticket')
        support_guard = ("(p.module<>'support' AND COALESCE(p.case_id,'')='') OR EXISTS("
            "SELECT 1 FROM saas_support_tickets scope_ticket WHERE scope_ticket.tenant_id=p.tenant_id "
            "AND scope_ticket.id::text=COALESCE(NULLIF(p.case_target_id,''),NULLIF(p.case_id,''),NULLIF(p.target_ticket,'')) AND "
            + support_sql + ")") if ready.get('tickets') else "p.module<>'support' AND COALESCE(p.case_id,'')=''"
        if not ready.get('tickets'): support_args=[]
    sql = 'WITH '+(', '.join(proof_ctes)+', ' if proof_ctes else '')+'''personal AS NOT MATERIALIZED (
      SELECT n.*,''' + consult_columns + ',' + case_columns + ',' + approval_column + ''',
        split_part(n.event_key,':',1)='dialog_consultation' AS is_reply,
        (''' + consult_guard + ''') AS reply_allowed,
        COALESCE(substring(n.target_url from '[?&]view=([^&#]+)'),'') AS target_view,
        COALESCE(substring(n.target_url from '[?&]support_ticket_id=([^&#]+)'),'') AS target_ticket,
        COALESCE(substring(n.target_url from '[?&]lead_id=([^&#]+)'),'') AS target_lead,
        COALESCE(substring(n.target_url from '[?&]channel_id=([^&#]+)'),'') AS target_channel,
        COALESCE(substring(n.target_url from '[?&]conversation_id=([^&#]+)'),'') AS target_conversation,
        COALESCE(substring(n.target_url from '[?&]deal_id=([^&#]+)'),'') AS target_deal
      FROM saas_tenant_notifications n ''' + consult_joins + case_joins + approval_join + '''
      WHERE n.tenant_id=%s::uuid AND n.telegram_id=%s
    ), classified AS NOT MATERIALIZED (
      SELECT personal.*,CASE WHEN is_reply THEN 'legacy'
        WHEN case_target_id IS NOT NULL THEN 'case'
        WHEN event_key ~ '^(ai_handoff|ai_consultation):' AND NOT kommo_proven THEN 'unavailable'
        ELSE 'legacy' END AS target_state,
        CASE WHEN event_key ~ '^ai_handoff:' THEN 'ai_handoff'
          WHEN event_key ~ '^ai_consultation:' THEN 'ai_consultation' END AS event_kind,
        CASE WHEN is_reply THEN 'dialogs'
        WHEN case_target_id IS NOT NULL THEN 'support'
        WHEN target_view<>'' THEN target_view
        WHEN event_key ~ '(^|:)task(_|:)' THEN 'tasks'
        WHEN event_key ~ '(^|:)hot_order(_|:)' THEN 'hot_orders'
        WHEN event_key ~ '(^|:)linear(_|:)' THEN 'linear'
        WHEN event_key ~ '^(ai_consultation|internal_consultation):' THEN 'support'
        WHEN event_key ~ '^(ai_handoff|new_lead):' THEN 'deals'
        ELSE 'account' END AS module FROM personal
    ), eligible AS NOT MATERIALIZED (
      SELECT p.* FROM classified p
      WHERE split_part(p.event_key,':',1) NOT IN ('dialog_consultation','ai_consultation','internal_consultation')
        AND (CASE WHEN split_part(p.event_key,':',1)='instagram_incoming'
        THEN (''' + instagram_guard + ''')
        WHEN split_part(p.event_key,':',1)='linear_done' THEN (''' + linear_guard + ''')
        WHEN p.is_reply THEN p.reply_allowed ELSE
        (p.target_url='' OR p.target_url ~ '^/app([?][^#[:cntrl:]]*)?$') AND (''' + module_case + ''')
        AND (p.target_state='case' OR (
        (p.target_view<>'support' OR (''' + ticket_guard + '''))
        AND (p.target_view<>'dialogs' OR (''' + dialog_guard + '''))
        AND (p.target_view NOT IN ('deals','customers') OR (''' + deal_guard + ''')))) END) AND (''' + support_guard + ''')
    ) '''
    return sql, [*proof_params, tenant, actor, *instagram_args, *linear_args, *deal_args, *support_args]


def _cursor(value, status):
    if not value:
        return None
    try:
        if not isinstance(value, str) or len(value) > 500:
            raise ValueError
        decoded = json.loads(base64.urlsafe_b64decode(value + '=' * (-len(value) % 4)))
        if set(decoded) != {'at', 'id', 'status'} or decoded['status'] != status:
            raise ValueError
        stamp = datetime.fromisoformat(decoded['at'].replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError
        return stamp.isoformat(), identifier(decoded['id'])
    except (ValueError, TypeError, KeyError, AttributeError, UnicodeError):
        raise TenantLinearError('Обновите список уведомлений.', 400) from None


def _public(row):
    value = {key: str(row[key]) if row.get(key) is not None else None
             for key in ('id', 'event_key', 'created_at', 'read_at', 'reply_id')}
    value.update(title=str(row.get('title') or '')[:200], body=str(row.get('body') or '')[:1000],
                 target_url=str(row.get('target_url') or ''), kind='consultation' if row.get('is_reply') else row.get('module') or 'account',
                 target_state=row.get('target_state') or 'legacy')
    if row.get('risk_update_pending') is True:
        value['risk_update_pending'] = True
    if isinstance(row.get('risk_update'), dict):
        value['risk_update'] = row['risk_update']
    if row.get('is_reply'):
        value['consultation_id'] = str(row['consultation_id'])
        value['case_id'] = str(row['case_id']) if row.get('case_id') else None
        params = {'view': 'dialogs', 'open_dialog': '1', 'provider': 'connect',
                  'lead_id': row['source_lead'], 'channel_id': row['source_channel'],
                  'conversation_id': row['source_conversation'], 'consultation_reply_id': row['reply_id']}
        if row.get('case_id'):
            params['support_ticket_id'] = row['case_id']
        value['target_url'] = '/app?' + urlencode(params)
    elif value['target_state']=='case':
        value.update(case_id=str(row['case_target_id']),event_kind=row['event_kind'],
                     reason_code=str(row.get('case_reason_code') or ''))
        if row.get('case_consultation_id'):
            value['consultation_id']=str(row['case_consultation_id'])
        value['target_url']='/app?'+urlencode({'view':'support','support_ticket_id':value['case_id'],
                                             'notification_id':value['id']})
    elif value['target_state']=='unavailable':
        value.update(target_url='',event_kind=row.get('event_kind'),reason_code='')
    return value


def case_context(cur,profile,notification_id,ticket_id):
    """Exact personal event context on the existing authorized case transaction."""
    key=identifier(notification_id)
    ticket_id=identifier(ticket_id)
    tenant,actor,policy=_access(cur,profile)
    sql,params=_eligible(cur,tenant,actor,policy)
    cur.execute(sql+'SELECT * FROM eligible WHERE id=%s::uuid',(*params,key))
    row=cur.fetchone()
    if not row:raise TenantLinearError('Уведомление недоступно.',404)
    item=_public(row)
    if item['target_state']!='case' or item.get('case_id')!=ticket_id:
        raise TenantLinearError('notification_target_changed',409)
    context={field:item[field] for field in ('case_id','event_key','event_kind','reason_code','created_at','title','body')}
    context['notification_id']=key
    if item.get('consultation_id'):context['consultation_id']=item['consultation_id']
    return context


def _hydrate_risk_updates(cur, tenant, actor, rows):
    """Hydrate an owner page with one bounded live Linear request, never cached.

    Prior source labels are stored only in the scoped update outbox, not the
    notification ledger; they are projected only after current authorization.
    """
    candidates = {}
    for row in rows:
        if not str(row.get('event_key') or '').startswith('proactive_risk:'):
            continue
        try:
            event_id = identifier(row['event_key'].split(':', 1)[1])
        except TenantLinearError:
            continue
        candidates[event_id] = row
    if not candidates:
        return
    cur.execute("SELECT to_regclass('saas_proactive_risk_alert_events') IS NOT NULL AS ready")
    if not (cur.fetchone() or {}).get('ready'):
        return
    from tenant_proactive_risk_delivery import (_owner_profile, _channels,
        material_update_details, material_update_text, material_update_payload)
    cur.execute("""SELECT * FROM saas_proactive_risk_alert_events
      WHERE tenant_id=%s::uuid AND recipient_id=%s AND id=ANY(%s::uuid[])""",
      (tenant, actor, list(candidates)))
    events = {str(event['id']): event for event in cur.fetchall()}
    updates = []
    for event_id, row in candidates.items():
        event = events.get(event_id)
        if not event:
            row.update(title='Tapşırıq üzrə bildiriş', body='Bildiriş artıq əlçatan deyil.',
                       target_url='', target_state='unavailable')
            continue
        if event.get('event_type') != 'linear_update':
            continue
        row.pop('risk_update', None)
        row.update(risk_update_pending=True, title='Tapşırıq üzrə yenilənmə',
                   body='Mənbəni təsdiqləmək mümkün olmadı. Daha sonra yoxlayın.',
                   target_url='', target_state='unavailable')
        if event.get('state') == 'expanded':
            updates.append(event)
    if not updates:
        return
    try:
        owner = _owner_profile(cur, tenant, actor)
        if not owner or 'internal' not in _channels(owner, tenant):
            return
        details = material_update_details(cur, updates, owner, timeout=(1, 2))
    except (TenantLinearError, TimeoutError, ConnectionError, OSError):
        # A source outage must not expose saved or unverified source text.
        return
    for event in updates:
        event_id = str(event['id'])
        detail = details.get(event_id)
        if not detail:
            continue
        title, body = material_update_text(event, detail)
        candidates[event_id].update(title=title, body=body,
            risk_update=material_update_payload(event, detail), target_state='legacy',
            target_url='/app?view=linear&risk_alert_id=' + event_id)


def listing(profile, status='unread', limit=20, before=''):
    if status not in {'unread', 'all'}:
        raise TenantLinearError('Некорректный фильтр уведомлений.', 400)
    try:
        limit = int(limit)
        if not 1 <= limit <= 50:
            raise ValueError
    except (ValueError, TypeError):
        raise TenantLinearError('Некорректный размер страницы.', 400) from None
    cursor = _cursor(before, status)
    with _connect() as conn:
        with conn.cursor() as cur:
            tenant, actor, policy = _access(cur, profile)
            sql, params = _eligible(cur, tenant, actor, policy)
            where = ["read_at IS NULL AND NOT approval_finished"] if status == 'unread' else ['TRUE']
            if cursor:
                where.append('(created_at,id)<(%s::timestamptz,%s::uuid)'); params += list(cursor)
            cur.execute(sql + '''SELECT page.*,totals.unread_count FROM
              (SELECT count(*) AS unread_count FROM eligible WHERE read_at IS NULL AND NOT approval_finished) totals
              LEFT JOIN LATERAL(SELECT * FROM eligible WHERE ''' + ' AND '.join(where) + '''
                ORDER BY created_at DESC,id DESC LIMIT %s) page ON TRUE''', (*params, limit + 1))
            rows = cur.fetchall()
            unread = int(rows[0]['unread_count']) if rows else 0
            rows = [row for row in rows if row.get('id')]
            _hydrate_risk_updates(cur, tenant, actor, rows[:limit])
    next_before = None
    if len(rows) > limit:
        last = rows[limit - 1]
        raw = json.dumps({'at': str(last['created_at']), 'id': str(last['id']), 'status': status}).encode()
        next_before = base64.urlsafe_b64encode(raw).decode().rstrip('=')
    return {'notifications': [_public(row) for row in rows[:limit]], 'unread_count': unread,
            'next_before': next_before, 'status': status}


_UNSET=object()


def mark_read(profile, notification_id, *, opened_case_id=_UNSET,opened_event_key=_UNSET):
    key = identifier(notification_id)
    receipt=opened_case_id is not _UNSET or opened_event_key is not _UNSET
    if receipt:
        if not isinstance(opened_case_id,str) or not isinstance(opened_event_key,str) or not 1<=len(opened_event_key)<=700:
            raise TenantLinearError('Некорректный запрос.',400)
        opened_case_id=identifier(opened_case_id)
    with _connect() as conn:
        with conn.cursor() as cur:
            tenant, actor, policy = _access(cur, profile)
            if receipt:
                # Serialize a scoped receipt before reading its projection.
                # PostgreSQL may otherwise wait on UPDATE and then recheck a
                # newer target row against an older subquery snapshot.
                cur.execute('''SELECT id FROM saas_tenant_notifications
                  WHERE tenant_id=%s::uuid AND telegram_id=%s AND id=%s::uuid FOR UPDATE''',
                  (tenant,actor,key))
                if not cur.fetchone():raise TenantLinearError('Уведомление недоступно.',404)
                tenant,actor,policy=_access(cur,profile)
            sql, params = _eligible(cur, tenant, actor, policy)
            cur.execute(sql + 'SELECT * FROM eligible WHERE id=%s::uuid', (*params, key))
            row = cur.fetchone()
            if not row:
                raise TenantLinearError('Уведомление недоступно.', 404)
            if receipt and (row.get('target_state')!='case' or row.get('case_target_id')!=opened_case_id or row['event_key']!=opened_event_key):
                raise TenantLinearError('notification_target_changed',409)
            update='''UPDATE saas_tenant_notifications SET read_at=COALESCE(read_at,now())
              WHERE tenant_id=%s::uuid AND telegram_id=%s AND (id=%s::uuid OR (%s AND event_key=%s))
              '''
            values=(tenant, actor, key, bool(row.get('reply_id')), row['event_key'])
            if receipt:
                # Recheck in the mutation statement as well: a stale case
                # receipt never acknowledges a newly rebound event.
                update=sql+update+'''AND event_key=%s AND target_url=%s
                  AND EXISTS(SELECT 1 FROM eligible p WHERE p.id=%s::uuid
                  AND p.target_state='case' AND p.case_target_id=%s AND p.event_key=%s) '''
                values=(*params,*values,row['event_key'],row['target_url'],key,opened_case_id,opened_event_key)
            cur.execute(update+'RETURNING read_at',values)
            changed=cur.fetchone()
            if not changed:raise TenantLinearError('notification_target_changed',409)
            stamp = changed['read_at']
            if row.get('reply_id'):
                cur.execute('''INSERT INTO saas_dialog_consultation_reads(tenant_id,reply_id,actor_id)
                  VALUES(%s::uuid,%s::uuid,%s) ON CONFLICT DO NOTHING''', (tenant, row['reply_id'], actor))
            cur.execute(sql + 'SELECT count(*) AS unread_count FROM eligible WHERE read_at IS NULL AND NOT approval_finished', tuple(params))
            unread = int(cur.fetchone()['unread_count'])
        conn.commit()
    return {'id': key, 'read_at': str(stamp), 'unread_count': unread}
