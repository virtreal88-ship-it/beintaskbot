"""Tenant-scoped Connect support queue. Viewing never changes AI conversation state."""
import uuid
import hashlib
import json
from tenant_ai_dialog_scope import job_scope, lock_dialog
from tenant_ai_agents_schema import ensure_schema
from tenant_ai_agents_store import _audit, _decorate_conversation_state
from tenant_operator_access import authorize as _authorize
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect

from tenant_support_access import policy_access, predicate, require, require_create, mutation_result

STATUSES = {'new', 'waiting', 'in_progress', 'resolved'}
PRIORITIES = {'low', 'normal', 'high', 'urgent'}


def public(row):
    row=dict(row)
    # Internal responsibility is not an editable/displayed employee field yet.
    row.pop('access_responsible_id', None)
    row.pop('deleted_at', None)
    row.pop('manual_input_hash', None)
    row.pop('deal_origin', None)
    row.pop('customer_contact_id', None)
    row.pop('customer_company_id', None)
    if 'ai_state' in row:
        effective=_decorate_conversation_state({**row,'provider':'connect','state':row.get('ai_state') or 'active'})
        row['ai_state']=effective['display_state'] if row.get('agent_id') or row.get('ai_state') in {'human','paused'} else 'unmanaged'
        if row.get('unambiguous') is False:
            row['ai_state']='blocked'
            row['resume_allowed']=False
            row['resume_block_reason']='legacy_channel_ambiguous'
    return {key: value.isoformat() if hasattr(value, 'isoformat') else str(value) if isinstance(value, uuid.UUID) else value
            for key, value in dict(row).items()}


def _scoped_ai_documents(policy):
    return policy.profile.get('role') != 'owner' and policy.has_scoped_access('ai_agents')


def _ticket_public(row, policy):
    # Ticket access is not authority over the shared agent assignment/config.
    # Match the dialog projection's conservative boundary until agent-aware
    # shared metadata has its own separately authorized projection.
    result = public(row)
    if _scoped_ai_documents(policy):
        result['has_assigned_agent'] = bool(result.get('agent_id'))
        # Keep the support API shape stable while hiding shared agent data.
        # Detail may set these explicitly for authorized support updaters.
        result.setdefault('summary_available', False)
        result.setdefault('summary_current', False)
        for key in list(result):
            if key.startswith(('agent_', 'company_', 'latest_job_')) or key in {
                    'ai_reason', 'summary_agent_binding', 'summary_run_id'}:
                result.pop(key, None)
        result.update(controls_allowed=False, resume_allowed=False)
    return result


def route(cur, tenant, channel, conversation, lead_id=None):
    if lead_id is not None:
        try:
            lead_id = int(lead_id)
        except (TypeError, ValueError):
            raise TenantLinearError('Выберите диалог.') from None
        cur.execute('''SELECT c.*,ch.name AS channel_name FROM saas_connect_conversations c
          JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
          WHERE c.tenant_id=%s::uuid AND c.lead_id=%s AND ch.active=TRUE FOR SHARE OF c,ch''', (tenant, lead_id))
    else:
        channel = identifier(channel)
        conversation = str(conversation or '').strip()
        if not conversation or len(conversation) > 160:
            raise TenantLinearError('Выберите диалог.')
        cur.execute('''SELECT c.*,ch.name AS channel_name FROM saas_connect_conversations c
          JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
          WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid AND c.conversation_id=%s
            AND ch.active=TRUE FOR SHARE OF c,ch''', (tenant, channel, conversation))
    value = cur.fetchone()
    if not value or (channel and str(value['connect_channel_id']) != str(channel)) or (conversation and str(value['conversation_id']) != str(conversation)):
        raise TenantLinearError('Диалог или канал недоступен в этой компании.', 404)
    return dict(value)


def create_in_transaction(cur, tenant, channel, conversation, reason, event_key, *, actor=None, title='', description='', source='ai_handoff', lead_id=None, message_ids=None, bounded_episode=False, episode_id=None, expected_revision=None, priority='normal', next_steps='', original_description=None, employee_request='', manual_input_hash=None, reject_duplicate=False, require_dialog_company=False):
    """Caller initializes schema first; ticket and handoff commit together. No provider calls."""
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    lifecycle = lifecycle_enabled(cur, tenant)
    if lifecycle and (actor is None or source == 'ai_handoff'):
        return {'id': None, 'created': False, 'disabled': 'manual_episode_required'}
    if lifecycle and not manual_input_hash:
        if not episode_id or type(expected_revision) is not int or expected_revision<0 or message_ids is not None:
            raise TenantLinearError('Обновите принятый диалог перед созданием обращения.',409)
        episode_id=identifier(episode_id)
    elif not lifecycle and not manual_input_hash and (episode_id is not None or expected_revision is not None):
        raise TenantLinearError('Состояние диалога изменилось. Обновите его.',409)
    tenant = identifier(tenant)
    cur.execute('SELECT status FROM saas_tenants WHERE id=%s::uuid FOR SHARE', (tenant,))
    company = cur.fetchone() or {}
    from tenant_ai_agent_access import tenant_status_allows_management
    if not tenant_status_allows_management(company.get('status')):
        raise TenantLinearError('Компания архивирована или приостановлена.', 403)
    # Employee-triggered handoffs share this writer with the support form.
    # Service jobs have actor=None and retain their existing service authority.
    scoped_actor = None
    from tenant_scoped_access import scoped_access_enabled
    if actor is not None and scoped_access_enabled():
        from tenant_scoped_access_store import read_access_profile
        from tenant_policy import TenantPolicy
        current = read_access_profile(cur,tenant,actor,lock=True)
        if not current: raise TenantLinearError('Нет доступа.',403)
        current_policy = TenantPolicy(current)
        if current_policy.has_scoped_access('support'):
            scoped_actor = {'tenant_id':tenant,'telegram_id':actor}
            require_create(cur,scoped_actor)
    selected = route(cur, tenant, channel, conversation, lead_id)
    channel, conversation = str(selected['connect_channel_id']), selected['conversation_id']
    if lifecycle:
        # Same lock/order as lifecycle close/start/transfer and message admission.
        # Creation cannot race into a different episode or change its state.
        lock_dialog(cur,tenant,'connect',channel,conversation)
    if lifecycle or manual_input_hash:
        from tenant_dialog_access import require_source
        from tenant_dialog_consultations import access as dialogs_access
        from tenant_dialog_lifecycle import require_access
        _,_,dialog_policy=dialogs_access(cur,{'tenant_id':tenant,'telegram_id':actor},'dialogs')
        require_source(cur,tenant,dialog_policy,'connect',channel,'view')
        require_source(cur,tenant,dialog_policy,'connect',channel,'update')
        if lifecycle and not manual_input_hash:
            require_access(cur,tenant,actor,'connect',channel,conversation,'view',
                           owner=dialog_policy.profile.get('role')=='owner')
    cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('support:' + tenant + ':' + channel + ':' + conversation,))
    event_key = str(event_key)
    if not event_key or len(event_key) > 500:
        raise TenantLinearError('Некорректный код события.')
    cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', ('support-event:'+tenant+':'+event_key,))
    cur.execute('SELECT e.ticket_id,t.channel_id,t.conversation_id,t.created_by,t.dialog_episode_id::text AS dialog_episode_id,t.manual_input_hash FROM saas_support_events e JOIN saas_support_tickets t ON t.tenant_id=e.tenant_id AND t.id=e.ticket_id WHERE e.tenant_id=%s::uuid AND e.event_key=%s', (tenant, event_key))
    previous = cur.fetchone()
    if previous:
        if manual_input_hash:
            if previous['manual_input_hash'] != manual_input_hash or previous['created_by'] != actor:
                raise TenantLinearError('Этот код запроса уже использован.', 409)
        elif lifecycle and (previous.get('dialog_episode_id')!=episode_id or previous['created_by']!=actor):
            raise TenantLinearError('Код запроса принадлежит другому циклу диалога.',409)
        if str(previous['channel_id']) != channel or previous['conversation_id'] != conversation:
            raise TenantLinearError('Код события уже использован для другого диалога.',409)
        if scoped_actor and previous.get('created_by') != actor:
            require(cur,scoped_actor,previous['ticket_id'],'update',lock=True)
        return {'id': str(previous['ticket_id']), 'created': False}
    episode=None
    if manual_input_hash:
        if lifecycle:
            if not episode_id or type(expected_revision) is not int or expected_revision < 0 or message_ids is not None:
                raise TenantLinearError('Обновите принятый диалог перед созданием обращения.', 409)
            episode_id=identifier(episode_id)
            require_access(cur,tenant,actor,'connect',channel,conversation,'view',
                           owner=dialog_policy.profile.get('role')=='owner')
        elif episode_id is not None or expected_revision is not None:
            raise TenantLinearError('Состояние диалога изменилось. Обновите его.', 409)
    if lifecycle:
        from tenant_dialog_group_work import accepted_route, participant, snapshot
        from tenant_dialog_lifecycle import _row
        workflow=_row(cur,tenant,channel,conversation)
        if (not workflow or workflow['state']!='accepted'
                or str(workflow['id'])!=episode_id or int(workflow['revision'])!=expected_revision):
            raise TenantLinearError('Диалог уже изменился. Обновите его.',409)
        group = snapshot(cur, tenant, conversation)
        shared = accepted_route(group, workflow)
        if shared:
            if not participant(group, actor, channel):
                raise TenantLinearError('Подключитесь к группе через выбранный источник.', 409)
        elif workflow.get('operator_id') != actor:
            raise TenantLinearError('Диалог уже изменился. Обновите его.', 409)
        # A shared episode retains its leader even when a second employee
        # joins the same number. The case keeps the participant's exact route.
        cur.execute('''SELECT id::text,accepted_at,clock_timestamp() AS frozen_at FROM saas_dialog_episodes e
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND conversation_id=%s AND closed_at IS NULL
            AND CASE WHEN to_jsonb(e)->>'group_leader_channel_id' IS NULL
              THEN e.channel_id=%s::uuid AND e.operator_id=%s ELSE %s END
          FOR UPDATE''', (tenant,episode_id,conversation,channel,actor,shared))
        episode=cur.fetchone()
        if not episode:raise TenantLinearError('Текущий цикл диалога не подтверждён.',409)
    if require_dialog_company:
        from tenant_support_dialog_company import require_connect
        require_connect(cur, tenant, dialog_policy, ('connect', selected['lead_id'], channel, conversation))
    if not description:
        cur.execute('''SELECT body FROM saas_crm_messages WHERE tenant_id=%s::uuid AND kommo_lead_id=%s
          AND channel=%s AND direction='incoming' AND body<>''
          ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 1''',
          (tenant,selected['lead_id'],'connect:'+channel))
        latest = cur.fetchone() or {}
        description = str(latest.get('body') or '')[:240]
    ticket_id = str(uuid.uuid4())
    initial_description = str(description or reason or 'Требуется помощь сотрудника')[:1000]
    case_title = str(title or reason or initial_description or 'Обращение').strip()[:160]
    if reject_duplicate:
        from tenant_connect_dialog_equivalence import members
        _reject_duplicate_case(cur,tenant,case_title,initial_description,channel=channel,
                               conversations=list(members(cur,tenant,channel,conversation)))
    scope_kind = 'selected' if bounded_episode or message_ids is not None else 'snapshot'
    from tenant_support_customer_identity import snapshot
    customer_name, customer_phone = snapshot(cur, tenant, channel, conversation)
    conflict = ''
    if manual_input_hash is None:
        conflict = '''
          ON CONFLICT(tenant_id,channel_id,conversation_id)
          WHERE status<>'resolved' AND completion_outcome<>'test_stopped' AND manual_input_hash IS NULL DO UPDATE
            SET title=CASE WHEN saas_support_tickets.title='' THEN EXCLUDED.title ELSE saas_support_tickets.title END,
            source=CASE WHEN EXCLUDED.source='ai_handoff' THEN 'ai_handoff' ELSE saas_support_tickets.source END,
            reason=CASE WHEN EXCLUDED.source='ai_handoff' THEN EXCLUDED.reason ELSE saas_support_tickets.reason END,
            status=CASE WHEN EXCLUDED.source='ai_handoff' AND saas_support_tickets.status='new' THEN 'waiting' ELSE saas_support_tickets.status END'''
    cur.execute('''INSERT INTO saas_support_tickets(tenant_id,id,channel_id,conversation_id,source,reason,title,description,original_description,priority,next_steps,status,created_by,history_scope,access_responsible_id,dialog_episode_id,history_started_at,history_frozen_at,created_at,customer_display_name,customer_phone,employee_request,manual_input_hash)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::uuid,%s::timestamptz,%s::timestamptz,COALESCE(%s::timestamptz,now()),%s,%s,%s,%s)''' + conflict + '''
      RETURNING id''', (tenant,ticket_id,channel,conversation,source,str(reason or 'Требуется помощь сотрудника')[:1000],
        case_title,initial_description, original_description or initial_description, priority, next_steps, 'waiting' if source=='ai_handoff' else 'new',actor,scope_kind,actor,episode_id if episode else None,episode['accepted_at'] if episode else None,
        episode['frozen_at'] if episode else None,episode['frozen_at'] if episode else None,customer_name,customer_phone,
        employee_request,manual_input_hash))
    result_id = str(cur.fetchone()['id'])
    if scoped_actor and result_id != ticket_id:
        require(cur,scoped_actor,result_id,'update',lock=True)
    if result_id == ticket_id and episode:
        # Durable episode membership was admitted under the same dialog lock;
        # capture every member exactly once, including proven alias messages.
        cur.execute('''INSERT INTO saas_support_ticket_messages(tenant_id,ticket_id,message_id,event_key)
          SELECT %s::uuid,%s::uuid,m.id,%s FROM saas_dialog_episode_messages em
          JOIN saas_crm_messages m ON m.tenant_id=em.tenant_id AND m.id=em.message_id
          WHERE em.tenant_id=%s::uuid AND em.episode_id=%s::uuid AND m.channel=%s
            AND m.direction IN ('incoming','outgoing') AND em.recorded_at<=%s::timestamptz
          ON CONFLICT DO NOTHING''',(tenant,ticket_id,'dialog-episode:'+episode_id,tenant,episode_id,
              'connect:'+channel,episode['frozen_at']))
    elif result_id == ticket_id and not bounded_episode:
        from tenant_support_case_context import SNAPSHOT_LIMIT, _selection
        if message_ids is None:
            # Freeze the recorded acceptance interval for new cases. Legacy
            # sources without acceptance proof retain the bounded fallback.
            from tenant_support_case_context import load_scope, history_projection, predicate as case_predicate
            captured = history_projection(cur, load_scope(cur, tenant, ticket_id))
            if captured['history_context']['boundary_status'] == 'accepted_interval':
                # This is a new ticket in this transaction, not a widening
                # of a historical ticket's explicitly saved membership.
                where, args = case_predicate({**captured, 'kind': 'conversation'})
                cur.execute('SELECT m.id FROM saas_crm_messages m WHERE ' + where,
                            tuple(args))
            else:
                cur.execute('''SELECT id FROM saas_crm_messages
                  WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s
                    AND direction IN ('incoming','outgoing')
                  ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT %s''',
                  (tenant, selected['lead_id'], 'connect:' + channel, SNAPSHOT_LIMIT))
            snapshot_ids = [str(row['id']) for row in cur.fetchall()]
        else:
            selection_scope = {'tenant_id': tenant, 'lead_id': int(selected['lead_id']),
                               'channel_id': channel, 'kind': 'conversation'}
            snapshot_ids = [row['id'] for row in _selection(cur, selection_scope, message_ids, 80)]
        if snapshot_ids:
            cur.execute('''INSERT INTO saas_support_ticket_messages(tenant_id,ticket_id,message_id,event_key)
              SELECT %s::uuid,%s::uuid,m.id,%s FROM saas_crm_messages m
              WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s
                AND m.id=ANY(%s::uuid[]) ON CONFLICT DO NOTHING''',
              (tenant, ticket_id, 'case-snapshot:' + event_key, tenant, selected['lead_id'],
               'connect:' + channel, snapshot_ids))
    cur.execute('''INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)
      ON CONFLICT(tenant_id,event_key) DO NOTHING''', (tenant,event_key,result_id))
    return {'id': result_id, 'created': result_id == ticket_id}


def record_case_message_membership(cur, tenant, ticket_id, channel_id, conversation_id,
                                  external_message_ids, event_key):
    """Attach an explicitly bounded set of inbound and agent-reply messages to one ticket."""
    if not isinstance(external_message_ids,(list,tuple)) or not external_message_ids:
        return 0
    values=[]
    for value in external_message_ids[:30]:
        text=str(value or '').strip()
        if text.startswith('connect:'):text=text[len('connect:'):]
        if text and len(text)<=200 and text not in values:values.append(text)
    if not values:return 0
    cur.execute('''SELECT c.lead_id FROM saas_support_tickets t JOIN saas_connect_conversations c
      ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
      WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.channel_id=%s::uuid AND t.conversation_id=%s''',
      (tenant,ticket_id,channel_id,conversation_id))
    route=cur.fetchone()
    if not route:return 0
    from tenant_support_case_context import freeze_scope
    freeze_scope(cur, tenant, ticket_id)
    cur.execute('''INSERT INTO saas_support_ticket_messages(tenant_id,ticket_id,message_id,event_key)
      SELECT %s::uuid,%s::uuid,m.id,%s FROM saas_crm_messages m
      WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s
        AND m.direction IN ('incoming','outgoing') AND m.message_type IN ('text','image','video','audio','voice','document')
        AND m.external_id=ANY(%s::text[])
      ON CONFLICT(tenant_id,ticket_id,message_id) DO NOTHING RETURNING message_id''',
      (tenant,ticket_id,str(event_key or '')[:500],tenant,int(route['lead_id']),
       'connect:'+str(channel_id),list(dict.fromkeys([item for value in values for item in ('connect:'+value,value)]))))
    return len(cur.fetchall())


def record_case_selected_message_ids(cur,tenant,ticket_id,message_ids,event_key,maximum=30):
    """Record the owner's explicit, bounded transcript selection for this CASE."""
    if not isinstance(message_ids,(list,tuple)) or not 1<=len(message_ids)<=min(80,maximum):return 0
    keys=[]
    for value in message_ids:
        try:key=str(uuid.UUID(str(value)))
        except (ValueError,TypeError,AttributeError):return 0
        if key in keys:return 0
        keys.append(key)
    cur.execute('''SELECT t.channel_id::text AS channel_id,t.conversation_id,c.lead_id
      FROM saas_support_tickets t JOIN saas_connect_conversations c
        ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
      WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid''',(tenant,ticket_id))
    route=cur.fetchone()
    if not route:return 0
    from tenant_support_case_context import freeze_scope
    freeze_scope(cur, tenant, ticket_id)
    cur.execute('''INSERT INTO saas_support_ticket_messages(tenant_id,ticket_id,message_id,event_key)
      SELECT %s::uuid,%s::uuid,m.id,%s FROM saas_crm_messages m
      WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s AND m.id=ANY(%s::uuid[])
        AND m.direction IN ('incoming','outgoing') AND m.message_type IN ('text','image','video','audio','voice','document')
      ON CONFLICT(tenant_id,ticket_id,message_id) DO NOTHING''',
      (tenant,ticket_id,str(event_key or '')[:500],tenant,int(route['lead_id']),'connect:'+route['channel_id'],keys))
    # Return the number of selected messages verified in this exact
    # conversation, including IDs already linked to the CASE. Callers use
    # this as validation; INSERT's RETURNING count would incorrectly reject an
    # idempotent selection after the ticket renderer had already linked it.
    cur.execute('''SELECT count(*) AS n FROM saas_crm_messages
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s AND id=ANY(%s::uuid[])
        AND direction IN ('incoming','outgoing')
        AND message_type IN ('text','image','video','audio','voice','document')''',
      (tenant,int(route['lead_id']),'connect:'+route['channel_id'],keys))
    return int((cur.fetchone() or {}).get('n') or 0)


def handoff_ticket(cur, job, reason):
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    if lifecycle_enabled(cur, job['tenant_id']):
        return None
    if job.get('provider') != 'connect':
        return None
    description=''
    source_id=str(job.get('source_message_id') or '')
    if source_id:
        cur.execute('''SELECT external_id,body,raw,message_type,channel FROM saas_crm_messages
          WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s AND external_id=%s
            AND direction='incoming'
          ''',
          (job['tenant_id'],job['lead_id'],'connect:'+str(job['channel_id']),
           source_id if source_id.startswith('connect:') else 'connect:'+source_id))
        source=cur.fetchone()
        if source:
            from tenant_media_evidence import annotate_rows
            annotate_rows(cur,str(job['tenant_id']),[source])
            if ((source.get('media_evidence') or {}).get('has_audio_result')
                and (source.get('media_evidence') or {}).get('status') in {'processed','partial'}):
                description=str(source.get('media_evidence_context') or '')[:1000]
    ids=job.get('case_message_ids') if isinstance(job.get('case_message_ids'),(list,tuple)) else []
    source_id=str(job.get('source_message_id') or '')
    if source_id and source_id not in ids:ids=[*ids,source_id]
    receipt=create_in_transaction(cur, str(job['tenant_id']), job['channel_id'],
        job.get('conversation_id') or job.get('chat_id'), reason,
        'handoff:' + str(job['event_fingerprint']),description=description,bounded_episode=bool(ids))
    if receipt.get('id') and ids:
        record_case_message_membership(cur,str(job['tenant_id']),receipt['id'],job['channel_id'],
          job.get('conversation_id') or job.get('chat_id'),ids,'handoff:'+str(job['event_fingerprint']))
    if receipt.get('created') and job.get('agent_id'):
        cur.execute('''SELECT mode,response_policy FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid AND enabled=TRUE''',
          (job['tenant_id'],job['agent_id']))
        agent=cur.fetchone() or {};policy=agent.get('response_policy') or {}
        destinations=policy.get('developer_destinations') if isinstance(policy.get('developer_destinations'),list) else []
        if agent.get('mode')=='automatic' and policy.get('auto_case_dispatch_enabled') is True:
            cur.execute('''SELECT revision,agent_assignment_id,state,agent_id::text AS agent_id
              FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect'
                AND channel_id=%s AND conversation_id=%s''',
              (job['tenant_id'],str(job['channel_id']),str(job.get('conversation_id') or job.get('chat_id'))))
            source_state=cur.fetchone() or {}
            # Schema bootstrap is intentionally outside this business path.
            cur.execute("SELECT to_regclass('saas_ai_case_developer_dispatches') AS ready")
            if not (cur.fetchone() or {}).get('ready'):
                return receipt
            event_key=str(job.get('event_fingerprint') or '')[:500]
            if destinations:
                for target in destinations:
                    channel=str(target.get('channel_id') or '');conversation=str(target.get('conversation_id') or '')
                    key=channel+'|'+conversation
                    request=uuid.uuid5(uuid.NAMESPACE_URL,'auto-case-dispatch:'+str(job['tenant_id'])+':'+event_key+':'+key)
                    cur.execute('''INSERT INTO saas_ai_case_developer_dispatches(tenant_id,id,case_id,agent_id,event_key,destination_key,channel_id,conversation_id,owner_id,request_id,source_revision,source_assignment_id)
                      VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,%s,%s::uuid,%s,%s,%s::uuid,%s,%s::uuid) ON CONFLICT DO NOTHING''',
                      (job['tenant_id'],uuid.uuid4(),receipt['id'],job['agent_id'],event_key,key,channel,conversation,policy.get('auto_case_dispatch_owner_id'),request,
                       source_state.get('revision'),source_state.get('agent_assignment_id')))
            else:
                request=uuid.uuid5(uuid.NAMESPACE_URL,'auto-case-dispatch:'+str(job['tenant_id'])+':'+event_key+':blocked:no-recipient')
                cur.execute('''INSERT INTO saas_ai_case_developer_dispatches(tenant_id,id,case_id,agent_id,event_key,destination_key,owner_id,request_id,state,reason)
                  VALUES(%s::uuid,%s::uuid,%s::uuid,%s::uuid,%s,'blocked',%s,%s::uuid,'blocked','no_developer_recipient_configured') ON CONFLICT DO NOTHING''',
                  (job['tenant_id'],uuid.uuid4(),receipt['id'],job['agent_id'],event_key,policy.get('auto_case_dispatch_owner_id'),request))
    return receipt


def summarize_created(tenant, receipt):
    if receipt and receipt.get('created'):
        from tenant_support_inbox_summary import summarize
        try:
            summarize(str(tenant), receipt['id'])
        except Exception:
            # Ticket has already committed. An interrupted summary is never replayed automatically.
            import logging
            logging.getLogger(__name__).warning('Support summary unavailable; ticket preserved')


_CARD_SELECT = '''SELECT t.*,t.customer_display_name AS contact_name,t.customer_phone AS customer_verified_phone,
 c.lead_id,ch.name AS channel_name,creator.display_name AS creator_name,assignee.display_name AS assignee_name
 FROM saas_support_tickets t
 JOIN saas_connect_conversations c ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
 JOIN saas_connect_channels ch ON ch.tenant_id=t.tenant_id AND ch.connect_channel_id=t.channel_id
 LEFT JOIN saas_tenant_members creator ON creator.tenant_id=t.tenant_id AND creator.telegram_id=t.created_by
 LEFT JOIN saas_tenant_members assignee ON assignee.tenant_id=t.tenant_id AND assignee.telegram_id=t.assigned_to'''


_SELECT = '''SELECT t.*,t.customer_display_name AS contact_name,t.customer_phone AS phone,t.customer_phone AS customer_verified_phone,c.lead_id,COALESCE(lm.last_message_at,c.last_message_at) AS last_message_at,CASE origin.provider WHEN 'instagram' THEN 'Instagram' WHEN 'tiktok' THEN 'TikTok' WHEN 'operator_widget' THEN 'Чат сайта' ELSE ch.name END AS channel_name,m.display_name AS assignee_name,creator.display_name AS creator_name,
 (SELECT substring(e.event_key from 8) FROM saas_support_events e WHERE e.tenant_id=t.tenant_id
   AND e.ticket_id=t.id AND e.event_key LIKE 'manual:%%' ORDER BY e.event_key LIMIT 1) AS create_request_id,
 cs.state AS ai_state,cs.reason AS ai_reason,a.name AS agent_name,cs.agent_id AS agent_id,
 a.enabled AS agent_enabled,s.enabled AS company_enabled,s.emergency_stop AS company_emergency_stop,
 company.status AS tenant_status,j.state AS latest_job_state,j.error_code AS latest_job_error,
 t.assigned_developer_channel_id::text AS assigned_developer_channel_id,
 t.assigned_developer_conversation_id,COALESCE(NULLIF(dc.display_name,''),NULLIF(dc.contact_name,'')) AS assigned_developer_name,
 CASE WHEN t.response_due_manual THEN t.response_due_at
      WHEN sla.response_hours ? t.priority THEN t.created_at + make_interval(hours=>(sla.response_hours->>t.priority)::integer)
      ELSE NULL END AS response_due_at_effective,
 ch.active AS channel_active,cs.updated_at AS ai_updated_at,
 NOT ai_legacy_blocked(t.tenant_id,t.channel_id::text,t.conversation_id) AS unambiguous
 FROM saas_support_tickets t
 LEFT JOIN saas_connect_conversations c ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
 LEFT JOIN saas_connect_channels ch ON ch.tenant_id=t.tenant_id AND ch.connect_channel_id=t.channel_id
 LEFT JOIN saas_external_dialog_routes origin ON origin.tenant_id=t.tenant_id AND origin.id=t.external_route_id
 JOIN saas_tenants company ON company.id=t.tenant_id
 LEFT JOIN saas_ai_agent_settings s ON s.tenant_id=t.tenant_id
 LEFT JOIN LATERAL (SELECT agent_id,state,error_code FROM saas_ai_agent_jobs j0 WHERE j0.tenant_id=t.tenant_id
   AND j0.provider='connect' AND j0.channel_id=t.channel_id::text AND j0.conversation_id=t.conversation_id
   ORDER BY j0.updated_at DESC LIMIT 1) j ON TRUE
 LEFT JOIN saas_ai_conversation_state cs ON cs.tenant_id=t.tenant_id AND cs.provider='connect' AND cs.conversation_id=t.conversation_id AND cs.channel_id=t.channel_id::text
 LEFT JOIN saas_ai_agents a ON a.tenant_id=t.tenant_id AND a.id=cs.agent_id
 LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.assigned_to
 LEFT JOIN saas_tenant_members creator ON creator.tenant_id=t.tenant_id AND creator.telegram_id=t.created_by
 LEFT JOIN saas_connect_conversations dc ON dc.tenant_id=t.tenant_id
   AND dc.connect_channel_id=t.assigned_developer_channel_id AND dc.conversation_id=t.assigned_developer_conversation_id
 LEFT JOIN saas_support_sla_policies sla ON sla.tenant_id=t.tenant_id
 LEFT JOIN LATERAL (SELECT COALESCE(happened_at,created_at) AS last_message_at FROM saas_crm_messages
   WHERE tenant_id=t.tenant_id AND kommo_lead_id=c.lead_id AND channel='connect:'||t.channel_id::text
   ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 1) lm ON TRUE'''


def eligible_members(cur, tenant):
    cur.execute('''SELECT telegram_id,display_name,role FROM saas_tenant_members
      WHERE tenant_id=%s::uuid AND active=TRUE AND role<>'master'
      ORDER BY display_name,telegram_id''', (tenant,))
    return [dict(row) for row in cur.fetchall()]


def _case_companies(cur, tenant, policy, tickets):
    from tenant_dialog_company_binding import feature_for
    from tenant_dialog_company_set import list_company_badges
    from tenant_beinsystems_operator_access import operator_api_allowed

    case_read = (policy.action_scope('support', 'view') == 'all'
                 and operator_api_allowed(policy.profile))
    if not tickets or not (case_read or feature_for(policy.profile)):
        return {}
    # These rows have already passed the support ticket predicate. This
    # projection contains company labels only, never dialog access.
    routes = {('connect', row['lead_id'], str(row['channel_id']), row['conversation_id'])
              for row in tickets if not row.get('external_route_id') and not row.get('deal_origin') and not row.get('customer_contact_id')}
    if not routes:
        return {}
    return list_company_badges(cur, tenant, routes, policy=policy, authorized_cases=case_read)


def _case_new_companies(cur, tenant, policy, tickets):
    from tenant_dialog_company_set import new_company_badges
    from tenant_beinsystems_operator_access import operator_api_allowed

    case_read = policy.action_scope('support', 'view') == 'all' and operator_api_allowed(policy.profile)
    dialog_routes = {str(row['id']): ('connect', row['lead_id'], str(row['channel_id']), row['conversation_id'])
                     for row in tickets if row.get('lead_id') is not None
                     and not row.get('external_route_id') and not row.get('deal_origin') and not row.get('customer_contact_id')}
    deal_ids = {str(row['id']): origin['id'] for row in tickets
                if isinstance((origin := row.get('deal_origin')), dict)
                and origin.get('source') == 'native' and origin.get('id')}
    by_route = new_company_badges(cur, tenant, set(dialog_routes.values()), policy=policy,
                                  authorized_cases=case_read)
    from tenant_crm_native_deals import new_company_badges_for_deals
    by_deal = new_company_badges_for_deals(cur, policy.profile, set(deal_ids.values()))
    result = {**{ident: by_route[route] for ident, route in dialog_routes.items() if route in by_route},
              **{ident: by_deal[deal] for ident, deal in deal_ids.items() if deal in by_deal}}
    origins = {}
    cases = {}
    for ticket in tickets:
        origin = ticket.get('deal_origin') or {}
        if origin.get('source') != 'kommo' or not str(origin.get('id', '')).isdigit():
            continue
        lead = str(origin['id'])
        scope = (origin.get('account_id'), origin.get('connection_generation'))
        origins.setdefault(lead, set()).add(scope)
        cases[str(ticket['id'])] = lead
    expected = {lead: next(iter(values)) for lead, values in origins.items() if len(values) == 1}
    if expected:
        from tenant_kommo_company_priority import deal_badges
        kommo = deal_badges(cur, policy.profile, lead_ids=expected, expected_origins=expected)
        result.update({ident: kommo[lead] for ident, lead in cases.items() if lead in kommo})
    return result


def listing(profile, status='unresolved', assignee='', offset=0, search='', channel_id=''):
    if status not in STATUSES | {'unresolved','all','attention'}:
        raise TenantLinearError('Некорректный статус.')
    offset = max(0, min(int(offset), 1000000))
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, policy = policy_access(cur, profile)
            scope_sql, scope_args = predicate(policy)
            where, args = ['t.tenant_id=%s::uuid', scope_sql,
                '(t.customer_contact_id IS NOT NULL OR t.deal_origin IS NOT NULL OR origin.id IS NOT NULL OR (ch.connect_channel_id IS NOT NULL AND c.conversation_id IS NOT NULL))'], [tenant, *scope_args]
            # Keep navbar totals anchored to the same unfiltered, readable queue
            # routes, even when new case origins are added to the list.
            queue_scope = ' AND '.join(where)
            if status == 'unresolved':
                where.append("t.status<>'resolved'")
            elif status == 'attention':
                where.append("t.status<>'resolved' AND (t.priority IN ('urgent','high') OR "
                    "(CASE WHEN t.response_due_manual THEN t.response_due_at "
                    "WHEN sla.response_hours ? t.priority THEN t.created_at + make_interval(hours=>(sla.response_hours->>t.priority)::integer) "
                    "ELSE NULL END)<=now()+interval '4 hours' OR "
                    "(t.status='waiting' AND t.assigned_to IS NULL AND t.updated_at<now()-interval '4 hours'))")
            elif status != 'all':
                where.append('t.status=%s'); args.append(status)
            if assignee == 'unassigned':
                where.append('t.assigned_to IS NULL')
            elif assignee:
                where.append('t.assigned_to=%s'); args.append(actor if assignee=='me' else int(assignee))
            if search:
                where.append("concat_ws(' ',t.title,t.customer_display_name,t.customer_phone,t.description,t.id::text) ILIKE %s");args.append('%'+str(search)[:200]+'%')
            if channel_id:
                where.append('t.channel_id=%s::uuid');args.append(identifier(channel_id))
            from tenant_new_company_priority import settings as new_company_priority_settings
            config = new_company_priority_settings(policy.profile)
            filters = ' WHERE ' + ' AND '.join(where)
            new_companies = {}
            priority_order = ''
            priority_args = []
            if config['enabled'] and 'support' in config['queues']:
                # Read only exact routes from the existing case ACL before pagination.
                cur.execute('''SELECT t.id::text,t.channel_id,t.conversation_id,c.lead_id,t.deal_origin,t.external_route_id,t.customer_contact_id
                    FROM saas_support_tickets t
                    LEFT JOIN saas_connect_conversations c ON c.tenant_id=t.tenant_id
                      AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
                    LEFT JOIN saas_connect_channels ch ON ch.tenant_id=t.tenant_id AND ch.connect_channel_id=t.channel_id
                    LEFT JOIN saas_external_dialog_routes origin ON origin.tenant_id=t.tenant_id AND origin.id=t.external_route_id
                    LEFT JOIN saas_support_sla_policies sla ON sla.tenant_id=t.tenant_id
                    ''' + filters + " AND t.external_route_id IS NULL"
                    " AND (t.deal_origin IS NULL OR t.deal_origin->>'source' IN ('native','kommo'))", args)
                new_companies = _case_new_companies(cur, tenant, policy, cur.fetchall())
                ids = list(new_companies)
                if ids:
                    priority_order = '(t.id=ANY(%s::uuid[])) DESC,'
                    priority_args = [ids]
            cur.execute(_SELECT + filters + ' ORDER BY ' + priority_order + """
              (t.status<>'resolved') DESC,(t.priority='urgent') DESC,(t.priority='high') DESC,
              (CASE WHEN t.response_due_manual THEN t.response_due_at
                    WHEN sla.response_hours ? t.priority THEN t.created_at + make_interval(hours=>(sla.response_hours->>t.priority)::integer)
                    ELSE NULL END) ASC NULLS LAST,(t.source='ai_handoff') DESC,(t.status='waiting') DESC,t.created_at,t.id LIMIT 51 OFFSET %s""", (*args,*priority_args,offset))
            rows = cur.fetchall()
            companies_by_route = _case_companies(cur, tenant, policy, rows[:50])
            if config['enabled'] and 'support' not in config['queues']:
                new_companies = _case_new_companies(cur, tenant, policy, rows[:50])
            # Assignee options are mutation context, not a support-read grant
            # to enumerate the company roster. Only expose them when this page
            # contains a currently editable document.
            editable = True
            if policy.has_scoped_access('support'):
                from tenant_scoped_access_store import owned_resource_metadata
                editable = any(policy.legacy_allows('support') if policy.action_scope('support','update') is None else
                    policy.allows_resource('support','update',owned_resource_metadata(cur,tenant,row,lock=True))
                    for row in rows[:50])
            members = eligible_members(cur, tenant) if editable else []
            cur.execute("SELECT count(*) AS total FROM saas_support_tickets t WHERE t.tenant_id=%s::uuid AND t.status<>'resolved' AND " + scope_sql,(tenant,*scope_args))
            unresolved_count=int(cur.fetchone()['total'])
            cur.execute("""SELECT count(*) AS total FROM saas_support_tickets t
              LEFT JOIN saas_support_sla_policies sla ON sla.tenant_id=t.tenant_id
              WHERE t.tenant_id=%s::uuid AND t.status<>'resolved' AND """+scope_sql+""" AND
                (t.priority IN ('urgent','high') OR
                 (CASE WHEN t.response_due_manual THEN t.response_due_at
                       WHEN sla.response_hours ? t.priority THEN t.created_at + make_interval(hours=>(sla.response_hours->>t.priority)::integer)
                       ELSE NULL END)<=now()+interval '4 hours' OR
                 (t.status='waiting' AND t.assigned_to IS NULL AND t.updated_at<now()-interval '4 hours'))""",
              (tenant,*scope_args))
            attention_count=int(cur.fetchone()['total'])
            if policy.action_scope('support','view') is None:
                cur.execute('SELECT connect_channel_id::text AS id,name FROM saas_connect_channels WHERE tenant_id=%s::uuid ORDER BY name',(tenant,))
            else:
                cur.execute('SELECT ch.connect_channel_id::text AS id,ch.name FROM saas_connect_channels ch WHERE ch.tenant_id=%s::uuid AND EXISTS(SELECT 1 FROM saas_support_tickets t WHERE t.tenant_id=ch.tenant_id AND t.channel_id=ch.connect_channel_id AND '+scope_sql+') ORDER BY ch.name',(tenant,*scope_args))
            channels=[dict(row) for row in cur.fetchall()]
            sla_policy=None
            unassigned_count=None
            if policy.profile.get('role')=='owner':
                # Count the same accessible, active cases as the queue, independent
                # of the selected filters and pagination. Other roles get no field.
                cur.execute('''SELECT count(*) AS total FROM saas_support_tickets t
                    LEFT JOIN saas_connect_conversations c ON c.tenant_id=t.tenant_id
                      AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
                    LEFT JOIN saas_connect_channels ch ON ch.tenant_id=t.tenant_id AND ch.connect_channel_id=t.channel_id
                    LEFT JOIN saas_external_dialog_routes origin ON origin.tenant_id=t.tenant_id AND origin.id=t.external_route_id
                    WHERE ''' + queue_scope + " AND t.status<>'resolved' AND t.assigned_to IS NULL",
                    (tenant, *scope_args))
                unassigned_count=int(cur.fetchone()['total'])
                cur.execute('SELECT response_hours FROM saas_support_sla_policies WHERE tenant_id=%s::uuid',(tenant,))
                configured=cur.fetchone() or {}
                sla_policy=configured.get('response_hours') or {}
    ticket_rows=[_ticket_public(row,policy) for row in rows[:50]]
    for row in ticket_rows:
        route = ('connect', row['lead_id'], row['channel_id'], row['conversation_id'])
        if badges := new_companies.get(str(row['id'])):
            row['new_companies'] = badges
        if companies := companies_by_route.get(route):
            row['dialog_companies'] = companies
            if companies[0]['active']:
                row['dialog_company_name'] = companies[0]['name']
        row.pop('reply_draft',None)
        row.pop('risk_assessment',None)
    result={'tickets': ticket_rows, 'members': members, 'channels':channels, 'unresolved_count':unresolved_count,
            'attention_count':attention_count,'next_offset': offset+50 if len(rows)>50 else None}
    if sla_policy is not None:result['sla_policy']=sla_policy
    if unassigned_count is not None:result['unassigned_count']=unassigned_count
    return result


def list_dialog_cases(profile, channel, conversation, lead_id):
    from tenant_connect_dialog_equivalence import members
    from tenant_operator_access import access, assert_route
    from tenant_operator_dialogs import linked_support_rows

    channel = identifier(channel)
    try:
        lead_id = int(lead_id)
    except (TypeError, ValueError):
        raise TenantLinearError('Выберите диалог.',400) from None
    if not lead_id or not isinstance(conversation,str) or not 1<=len(conversation)<=160 or conversation.strip()!=conversation:
        raise TenantLinearError('Выберите диалог.',400)
    with _connect() as conn, conn.cursor() as cur:
        tenant, _, support_policy = policy_access(cur,profile)
        _, _, dialog_policy = access(cur,profile,'dialogs','view')
        route = assert_route(cur,tenant,dialog_policy,'connect',conversation,channel,lead_id,
                             allow_closed_archive=True,owner_overview=dialog_policy.profile.get('role')=='owner')
        identities = members(cur,tenant,channel,route['conversation_id'])
        return {'tickets':linked_support_rows(cur,tenant,support_policy,channel,identities,active_only=True)}


def _focused_case_attachment(cur, profile, tenant, ticket, material_scope, message_id):
    # Attachment-derived observations require the same current
    # dialog permission as opening the protected attachment bytes.
    _authorize(cur,profile,'dialogs')
    cur.execute('''SELECT id,external_id,message_type,channel,body,raw FROM saas_crm_messages
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s AND id=%s::uuid
        AND message_type IN ('image','audio','voice','video','document')''',
      (tenant,ticket['lead_id'],'connect:'+str(ticket['channel_id']),identifier(message_id)))
    focus_message=cur.fetchone()
    if focus_message and material_scope['kind'] != 'conversation':
        cur.execute('SELECT 1 FROM saas_support_ticket_messages WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND message_id=%s::uuid',(tenant,ticket['id'],identifier(message_id)))
        if not cur.fetchone():focus_message=None
    if not focus_message:raise TenantLinearError('Вложение недоступно в этом обращении.',404)
    focus_message=dict(focus_message)
    # Reuse only the existing exact-source receipt lookup. This is
    # read-only; it neither downloads media nor invokes a model.
    from tenant_media_evidence import annotate_rows
    annotate_rows(cur,tenant,[focus_message])
    focus_message.pop('raw',None);focus_message.pop('body',None);focus_message.pop('channel',None)
    return public(focus_message)


def _reject_duplicate_case(cur,tenant,title,description,*,route_id=None,channel=None,conversations=None):
    route_condition = 'external_route_id=%s' if route_id else 'channel_id=%s AND conversation_id=ANY(%s::text[])'
    route_args = (route_id,) if route_id else (channel,conversations)
    cur.execute("""SELECT 1 FROM saas_support_tickets WHERE tenant_id=%s AND deleted_at IS NULL
        AND status<>'resolved' AND lower(btrim(title))=lower(btrim(%s))
        AND lower(btrim(COALESCE(NULLIF(original_description,''),description)))=lower(btrim(%s))
        AND """ + route_condition + " LIMIT 1",(tenant,title,description,*route_args))
    if cur.fetchone():
        raise TenantLinearError('ai_tool_existing_case',409)


def create_external_in_transaction(cur, profile, route_id, data, request_id, *, reject_duplicate=False):
    """Native support ticket with a real external origin, no Connect/AI state."""
    tenant,actor,_=require_create(cur,profile)
    if set(data)-{'title','description','next_steps','priority'}:
        raise TenantLinearError('invalid_external_case_fields',400)
    title,description=data.get('title',''),data.get('description','')
    steps=data.get('next_steps','');priority=data.get('priority','normal')
    if (not all(isinstance(v,str) for v in (title,description,steps))
            or not title.strip() or not description.strip() or len(title)>160
            or len(description)>1000 or len(steps)>1000 or priority not in PRIORITIES):
        raise TenantLinearError('invalid_external_case_fields',400)
    if reject_duplicate:
        _reject_duplicate_case(cur,tenant,title,description,route_id=route_id)
    ident=str(uuid.uuid4())
    cur.execute('''INSERT INTO saas_support_tickets
      (tenant_id,id,external_route_id,channel_id,conversation_id,source,title,description,
       original_description,next_steps,priority,created_by,access_responsible_id,history_scope,summary_state,manual_input_hash)
      VALUES(%s::uuid,%s::uuid,%s::uuid,NULL,NULL,'manual',%s,%s,%s,%s,%s,%s,%s,'external','unavailable',%s)''',
      (tenant,ident,route_id,title.strip(),description.strip(),description.strip(),steps.strip(),priority,actor,actor,request_id))
    cur.execute('INSERT INTO saas_support_events(tenant_id,event_key,ticket_id) VALUES(%s::uuid,%s,%s::uuid)',
      (tenant,'external-manual:'+str(request_id),ident))
    _audit(cur,tenant,actor,'support_create','support_ticket',ident,{'external_route_id':str(route_id)})
    return {'id':ident}


def detail(profile, ticket_id, before=None, message_id=None, *, notification_id=None, card_history=False, compact_card=False,
           case_activity=False, defer_case_activity=False, activity_only=False):
    ticket_id=identifier(ticket_id)
    compact=card_history and compact_card
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, policy = require(cur, profile, ticket_id)
            cur.execute("""SELECT o.provider,o.account_id::text,o.thread_id,o.peer_id,o.source_revision
                FROM saas_support_tickets t JOIN saas_external_dialog_routes o
                ON o.tenant_id=t.tenant_id AND o.id=t.external_route_id
                WHERE t.tenant_id=%s AND t.id=%s""",(tenant,ticket_id))
            if origin := cur.fetchone():
                if activity_only:
                    return {'ticket_id':ticket_id, 'activity':None}
                from tenant_external_dialog_documents import fetch_document,project_document
                row=fetch_document(cur,tenant,'ticket',ticket_id)
                ticket={**project_document('ticket',row),**{key:row.get(key) for key in (
                    'original_description','created_at','updated_at','created_by','history_scope','source')}}
                ticket.update(channel_name={'tiktok':'TikTok','instagram':'Instagram'}.get(origin['provider'],'Чат сайта'),
                              support_update_allowed=False,controls_allowed=False,resume_allowed=False)
                # The browser-owned external route is retained only as the
                # case's origin. It is no longer authority to open a dialogue.
                # A namespaced Zernio record is not a retired browser route.
                if origin['provider']=='tiktok' and not origin['thread_id'].startswith('zernio:'):
                    ticket['dialog_unavailable']=True
                if origin['provider']=='operator_widget':
                    from tenant_ai_tool_source import widget_origin
                    route={'kind':'dialog','provider':'operator_widget','channel_id':origin['account_id'],
                           'conversation_id':origin['thread_id'],'lead_id':int(origin['peer_id'])}
                    try:
                        current=widget_origin(cur,tenant,actor,route,write=False)
                    except TenantLinearError as error:
                        if error.status not in (403,404,409):
                            raise
                    else:
                        if current['source_revision']==origin['source_revision']:
                            ticket['external_dialog']=route
                return {'ticket':ticket,'messages':[],'next_before':None,'external_source':True,
                        'capabilities':{'update':False,'delete':policy.profile.get('role')=='owner'}}
            cur.execute('SELECT 1 FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid AND customer_contact_id IS NOT NULL',(tenant,ticket_id))
            if cur.fetchone():
                if activity_only:
                    return {'ticket_id':ticket_id, 'activity':None}
                from tenant_support_customer_cases import detail as customer_detail
                return customer_detail(cur,profile,tenant,ticket_id,policy)
            cur.execute('SELECT 1 FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid AND deal_origin IS NOT NULL',(tenant,ticket_id))
            if cur.fetchone():
                if activity_only:
                    return {'ticket_id':ticket_id, 'activity':None}
                from tenant_support_deal_cases import detail as deal_detail
                return deal_detail(cur,profile,tenant,ticket_id,policy)
            if activity_only:
                # Journal reads share the exact ticket ACL above; they do not
                # fetch an editor DTO, eligible staff or any transcript.
                cur.execute("""SELECT t.id, t.channel_id, t.conversation_id, c.lead_id
                    FROM saas_support_tickets t
                    JOIN saas_connect_conversations c ON c.tenant_id=t.tenant_id
                      AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
                    JOIN saas_connect_channels ch ON ch.tenant_id=t.tenant_id AND ch.connect_channel_id=t.channel_id
                    WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL""", (tenant,ticket_id))
                journal=cur.fetchone()
                if not journal:
                    raise TenantLinearError('Обращение не найдено.',404)
                from tenant_support_case_activity import project as project_case_activity
                return {'ticket_id':ticket_id,'activity':project_case_activity(conn,cur,tenant,journal)}
            select = _CARD_SELECT if compact or case_activity else _SELECT
            cur.execute(select + ' WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND t.deleted_at IS NULL', (tenant,ticket_id))
            ticket = cur.fetchone()
            if not ticket:
                raise TenantLinearError('Обращение не найдено.', 404)
            notification_context=None
            if notification_id is not None:
                from tenant_notification_center import case_context
                notification_context=case_context(cur,profile,notification_id,ticket_id)
            ticket=dict(ticket)
            from tenant_new_company_priority import settings as new_company_priority_settings
            if new_company_priority_settings(policy.profile)['enabled']:
                badges = _case_new_companies(cur, tenant, policy, [ticket])
                if str(ticket['id']) in badges:
                    ticket['new_companies'] = badges[str(ticket['id'])]
            from tenant_support_case_context import load_scope, messages, metadata, history_projection, card_history_projection
            activity = None
            display_scope = None
            if case_activity:
                material_scope = load_scope(cur, tenant, ticket_id) if message_id else None
                history_context = {}
                history = {'messages': [], 'next_before': None}
                if not defer_case_activity:
                    from tenant_support_case_activity import project as project_case_activity
                    activity = project_case_activity(conn, cur, tenant, ticket)
            else:
                material_scope = load_scope(cur, tenant, ticket_id)
                display_scope = (card_history_projection if card_history else history_projection)(cur, material_scope)
                history_context = display_scope['history_context']
                page_size = 15 if compact else 50
                rows = messages(cur, display_scope, limit=page_size+1, before=before)
                next_before = str(rows[-page_size]['id']) if len(rows)>page_size else None
                rows = rows[-page_size:]
                # Keep internal raw/URLs out of the case browser projection.
                fields = ('id','external_id','direction','author_name','body','message_type','happened_at','created_at')
                if card_history:
                    from tenant_operator_dialogs import _message
                    from tenant_ai_group_coordination import group_jid
                    group = group_jid(ticket['conversation_id'])
                    rows = [_message(row, group=group, contact_name=ticket.get('contact_name') or '',
                                     contact_route=ticket['conversation_id']) for row in rows]
                    # Period history still uses the ordinary exact-source media authorization.
                    for row in rows:
                        row.pop('participant_jid', None)
                        row.pop('participant_alt', None)
                else:
                    rows = [{key: row.get(key) for key in fields} for row in rows]
                history = {'messages':[public(row) for row in rows], 'next_before':next_before}
                if compact and before and not message_id and notification_id is None:
                    return history

            from tenant_scoped_access_store import owned_resource_metadata
            can_update=(policy.legacy_allows('support') if policy.action_scope('support','update') is None else
                policy.allows_resource('support','update',owned_resource_metadata(cur,tenant,ticket,lock=True)))
            result = {**history, 'history_context':history_context,
                      'focus_message':_focused_case_attachment(cur,profile,tenant,ticket,material_scope,message_id) if message_id else None}
            if activity is not None:
                result['activity'] = activity
            elif case_activity and defer_case_activity:
                result['activity_deferred'] = True
            if compact or policy.has_scoped_access('support'):result['capabilities']={'update':can_update}
            if policy.profile.get('role')=='owner':result.setdefault('capabilities',{})['delete']=True
            if can_update:result['members']=eligible_members(cur,tenant)
            if notification_id is not None:result['notification_context']=notification_context
            if compact or case_activity:
                from tenant_dialog_company_set import revision_for_viewer
                return {**result, 'ticket':_ticket_public(ticket,policy), 'company_revision':revision_for_viewer(cur,tenant,policy)}

            scope_metadata = metadata(cur, display_scope)
            from tenant_support_summary_history import versions as summary_versions, fingerprint as summary_fingerprint,applied_version,pending_request
            summary_history = summary_versions(cur,tenant,ticket_id)
            summary_pending_request=pending_request(cur,tenant,ticket_id,actor)
            ticket['summary_hash'] = summary_fingerprint(ticket)
            applied_summary = applied_version(cur,tenant,ticket_id,ticket['summary_hash'])
            ticket['summary_language'] = applied_summary.get('language') if applied_summary else None
            restricted_ai = _scoped_ai_documents(policy)
            if not restricted_ai:
                try:
                    from tenant_dialog_ai_context import resolve, binding
                    from tenant_support_case_context import fingerprint
                    current = resolve(cur, tenant, {'channel_id': str(ticket['channel_id']), 'conversation_id': ticket['conversation_id']})
                    ticket['agent_id'] = str(current['agent_id'])
                    cur.execute('SELECT name,enabled FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid', (tenant, current['agent_id']))
                    agent = cur.fetchone() or {}
                    ticket['agent_name'] = agent.get('name') or ''
                    ticket['agent_enabled'] = bool(agent.get('enabled'))
                    ticket['summary_available'] = bool(agent.get('enabled') and ticket.get('company_enabled')
                                                       and not ticket.get('company_emergency_stop')
                                                       and str(current.get('model') or '').strip())
                    ticket['summary_current'] = bool(ticket.get('summary_agent_binding')) and (
                        ticket.get('summary_agent_binding') == binding(current)
                        and ticket.get('summary_scope_hash') == fingerprint(cur, material_scope))
                except TenantLinearError:
                    ticket['agent_id'] = None
                    ticket['agent_name'] = ''
                    ticket['summary_available'] = False
                    ticket['summary_current'] = False
            else:
                ticket['summary_available']=False
                ticket['summary_current']=False
                if can_update:
                    # Support updaters may explicitly run case analysis without
                    # receiving the agent identity or settings. Read no hidden
                    # assignment for users who cannot edit this case.
                    try:
                        from tenant_dialog_ai_context import resolve, binding
                        from tenant_support_case_context import fingerprint
                        current = resolve(cur, tenant, {'channel_id': str(ticket['channel_id']), 'conversation_id': ticket['conversation_id']})
                        cur.execute('''SELECT a.enabled,s.enabled AS settings_enabled,s.emergency_stop
                          FROM saas_ai_agents a JOIN saas_ai_agent_settings s ON s.tenant_id=a.tenant_id
                          WHERE a.tenant_id=%s::uuid AND a.id=%s::uuid''',(tenant,current['agent_id']))
                        flags=cur.fetchone() or {}
                        ticket['summary_available']=bool(flags.get('enabled') and flags.get('settings_enabled')
                            and not flags.get('emergency_stop') and str(current.get('model') or '').strip())
                        ticket['summary_current']=bool(ticket.get('summary_agent_binding')) and (
                            ticket.get('summary_agent_binding')==binding(current)
                            and ticket.get('summary_scope_hash')==fingerprint(cur,material_scope))
                    except TenantLinearError:
                        ticket['summary_available']=False
                        ticket['summary_current']=False
            cur.execute('''SELECT m.id,m.external_id,m.direction,m.message_type,m.happened_at,m.created_at
              FROM saas_support_ticket_messages cm JOIN saas_crm_messages m
                ON m.tenant_id=cm.tenant_id AND m.id=cm.message_id
              WHERE cm.tenant_id=%s::uuid AND cm.ticket_id=%s::uuid
                AND m.kommo_lead_id=%s AND m.channel=%s
                AND m.message_type IN ('image','audio','voice','video','document')
              ORDER BY cm.created_at DESC,m.id DESC LIMIT 30''',
              (tenant,ticket_id,ticket['lead_id'],'connect:'+str(ticket['channel_id'])))
            attached_media=[public(row) for row in cur.fetchall()]
            expert_results=[]
            if not restricted_ai:
                cur.execute('''SELECT e.id,e.status,e.result,e.error_code,e.created_at,a.name AS expert_name,r.model
                  FROM saas_ai_expert_tasks e JOIN saas_ai_agents a ON a.tenant_id=e.tenant_id AND a.id=e.expert_agent_id
                  JOIN saas_ai_agent_runs r ON r.tenant_id=e.tenant_id AND r.id=e.id
                  WHERE e.tenant_id=%s::uuid AND e.provider='connect' AND e.channel_id=%s AND e.conversation_id=%s
                  ORDER BY e.created_at DESC LIMIT 10''',(tenant,str(ticket['channel_id']),ticket['conversation_id']))
                expert_results=[public(row) for row in cur.fetchall()]
            else:
                summary_history=[{key:value for key,value in item.items()
                    if key not in {'run_id','agent_binding'}} for item in summary_history]
    return {**result,'expert_results':expert_results,'ticket':_ticket_public(ticket,policy),'summary_history':summary_history,
            'summary_pending_request':summary_pending_request,'attached_media':attached_media,'scope':scope_metadata}


def available_case_media(profile,ticket_id,before=None):
    """List media metadata from exactly one ticket source route, newest first."""
    return _available_case_materials(profile,ticket_id,before,media_only=True)


def available_case_messages(profile,ticket_id,before=None):
    """List bounded text previews and media metadata for explicit case additions."""
    return _available_case_materials(profile,ticket_id,before,media_only=False)


def _available_case_materials(profile,ticket_id,before,*,media_only):
    from tenant_operator_access import access,assert_route
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,_,policy=require(cur,profile,ticket_id)
            if policy.profile.get('role')!='owner' or not policy.allows('dialogs'):
                raise TenantLinearError('Только владелец с доступом к диалогам может просматривать материалы.',403)
            ticket_id=identifier(ticket_id)
            cur.execute('''SELECT t.id,t.channel_id::text AS channel_id,t.conversation_id,c.lead_id
              FROM saas_support_tickets t JOIN saas_connect_conversations c
                ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
              WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid''',(tenant,ticket_id))
            ticket=cur.fetchone()
            if not ticket:raise TenantLinearError('Обращение не найдено.',404)
            route=assert_route(cur,tenant,policy,'connect',ticket['conversation_id'],ticket['channel_id'],ticket['lead_id'])
            args=[tenant,int(route['lead_id']),'connect:'+str(route['connect_channel_id'])]
            cursor_clause=''
            if before:
                cursor_clause=''' AND (COALESCE(m.happened_at,m.created_at),m.id)<(
                  SELECT COALESCE(happened_at,created_at),id FROM saas_crm_messages
                  WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s AND id=%s::uuid)'''
                args.extend([tenant,int(route['lead_id']),'connect:'+str(route['connect_channel_id']),identifier(before)])
            preview = '' if media_only else ',left(m.body,1000) AS body,m.author_name'
            types = "('image','audio','voice','video','document')" if media_only else "('text','image','audio','voice','video','document')"
            cur.execute('''SELECT m.id,m.external_id,m.direction,m.message_type,m.happened_at,m.created_at'''+preview+'''
              FROM saas_crm_messages m WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s
                AND m.direction IN ('incoming','outgoing') AND m.message_type IN '''+types+cursor_clause+'''
              ORDER BY COALESCE(m.happened_at,m.created_at) DESC,m.id DESC LIMIT 51''',tuple(args))
            rows=cur.fetchall()
    return {'messages':[public(row) for row in rows[:50]],'next_before':str(rows[49]['id']) if len(rows)>50 else None}


def attach_case_media(profile,ticket_id,message_ids):
    """Attach explicitly selected media from the ticket's exact Connect route; no delivery or analysis."""
    return _attach_case_materials(profile,ticket_id,message_ids,media_only=True)


def attach_case_messages(profile,ticket_id,message_ids):
    """Explicitly union selected source text/media into a case, without external actions."""
    return _attach_case_materials(profile,ticket_id,message_ids,media_only=False)


def _attach_case_materials(profile,ticket_id,message_ids,*,media_only):
    maximum = 10 if media_only else 80
    if not isinstance(message_ids,list) or not 1<=len(message_ids)<=maximum:
        raise TenantLinearError('Выберите от 1 до '+str(maximum)+' материалов.')
    try:keys=[str(uuid.UUID(str(value))) for value in message_ids]
    except (ValueError,TypeError,AttributeError):raise TenantLinearError('Некорректный идентификатор вложения.') from None
    if len(set(keys))!=len(keys):raise TenantLinearError('Повторяющиеся вложения.')
    from tenant_operator_access import access,assert_route
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor,policy=require(cur,profile,ticket_id,'update',lock=True)
            if policy.profile.get('role')!='owner' or not policy.allows('dialogs'):
                raise TenantLinearError('Только владелец с доступом к диалогам может привязать вложение.',403)
            ticket_id=identifier(ticket_id)
            cur.execute('''SELECT t.id,t.status,t.channel_id::text AS channel_id,t.conversation_id,c.lead_id
              FROM saas_support_tickets t JOIN saas_connect_conversations c
                ON c.tenant_id=t.tenant_id AND c.connect_channel_id=t.channel_id AND c.conversation_id=t.conversation_id
              WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid FOR UPDATE OF t FOR SHARE OF c''',(tenant,ticket_id))
            ticket=cur.fetchone()
            if not ticket:raise TenantLinearError('Обращение не найдено.',404)
            if ticket['status']=='resolved':raise TenantLinearError('Обращение уже закрыто.',409)
            route=assert_route(cur,tenant,policy,'connect',ticket['conversation_id'],ticket['channel_id'],ticket['lead_id'])
            types = "('image','audio','voice','video','document')" if media_only else "('text','image','audio','voice','video','document')"
            cur.execute('''SELECT m.id FROM saas_crm_messages m
              WHERE m.tenant_id=%s::uuid AND m.kommo_lead_id=%s AND m.channel=%s AND m.id=ANY(%s::uuid[])
                AND m.direction IN ('incoming','outgoing')
                AND m.message_type IN '''+types+'''
                AND EXISTS (SELECT 1 FROM saas_connect_conversations c
                  WHERE c.tenant_id=m.tenant_id AND c.connect_channel_id=%s::uuid
                    AND c.conversation_id=%s AND c.lead_id=m.kommo_lead_id)''',
              (tenant,int(route['lead_id']),'connect:'+str(route['connect_channel_id']),keys,
               str(route['connect_channel_id']),route['conversation_id']))
            eligible={str(row['id']) for row in cur.fetchall()}
            if eligible!=set(keys):raise TenantLinearError('Вложение недоступно в исходном диалоге этого обращения.',404)
            event_key=('support-media-picker:' if media_only else 'support-material-picker:')+str(uuid.uuid4())
            if record_case_selected_message_ids(cur,tenant,ticket_id,keys,event_key,maximum=maximum)!=len(keys):
                raise TenantLinearError('Не удалось привязать выбранные вложения.',409)
            _audit(cur,tenant,actor,'support_ticket_media_attached' if media_only else 'support_ticket_messages_attached','support_ticket',ticket_id,
                   {'message_ids':keys,'source':'scoped_dialog_picker'})
        conn.commit()
    return {'ticket_id':ticket_id,'attached_message_ids':keys,'attached_count':len(keys)}


def create(profile, data, *, require_dialog_company=False):
    if isinstance(data,dict) and 'from_customer' in data:
        from tenant_support_customer_cases import create as create_customer_case
        return create_customer_case(profile,data)
    if isinstance(data,dict) and 'from_deal' in data:
        from tenant_support_deal_cases import create as create_deal_case
        return create_deal_case(profile,data)
    if not isinstance(data, dict) or set(data) - {'request_id','lead_id','channel_id','conversation_id','reason','title','description','message_ids',
        'assigned_developer_channel_id','assigned_developer_conversation_id','developer_confirmed','episode_id','expected_revision','priority','next_steps','original_description','employee_request'}:
        raise TenantLinearError('Некорректные поля обращения.')
    description=data.get('description')
    if not isinstance(description,str) or not description.strip() or len(description.strip())>1000:
        raise TenantLinearError('Укажите описание обращения (до 1000 символов).',400)
    title=data.get('title',description.strip()[:160])
    if not isinstance(title,str) or not title.strip() or len(title.strip())>160:
        raise TenantLinearError('Укажите заголовок обращения (до 160 символов).',400)
    priority=data.get('priority','normal')
    if priority not in ('normal','high','urgent'):
        raise TenantLinearError('Некорректный приоритет.',400)
    next_steps=data.get('next_steps','')
    employee_request=data.get('employee_request')
    if not isinstance(employee_request,str) or not employee_request.strip() or len(employee_request.strip())>1000:
        raise TenantLinearError('Укажите, что требуется сотруднику (до 1000 символов).',400)
    original=data.get('original_description',description)
    if not isinstance(next_steps,str) or len(next_steps.strip())>1000:
        raise TenantLinearError('Укажите, что нужно сделать (до 1000 символов).',400)
    if not isinstance(original,str) or not original.strip() or len(original.strip())>1000:
        raise TenantLinearError('Укажите исходное описание (до 1000 символов).',400)
    legacy_developer=any(key in data for key in ('assigned_developer_channel_id','assigned_developer_conversation_id','developer_confirmed'))
    if legacy_developer and (data.get('developer_confirmed') is not True or not data.get('assigned_developer_channel_id')
            or not isinstance(data.get('assigned_developer_conversation_id'),str)
            or not data.get('assigned_developer_conversation_id').strip()):
        raise TenantLinearError('Перед созданием обращения выберите и подтвердите разработчика.',409)
    if 'message_ids' in data and (not isinstance(data['message_ids'], list) or not 1 <= len(data['message_ids']) <= 80):
        raise TenantLinearError('Выберите от 1 до 80 сообщений обращения.')
    request_id = identifier(data.get('request_id'))
    input_data = {key: value for key, value in data.items() if key != 'request_id'}
    input_hash = hashlib.sha256(json.dumps(input_data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, _ = require_create(cur, profile)
            from tenant_dialog_consultations import access as dialogs_access,developer_target
            access_tenant,_dialog_actor,dialogs_policy=dialogs_access(cur,profile,'dialogs')
            if str(access_tenant)!=str(tenant):raise TenantLinearError('Диалог вне выбранной компании.',403)
            receipt = create_in_transaction(cur,tenant,data.get('channel_id'),data.get('conversation_id'),
                data.get('reason') or 'Создано сотрудником','manual:'+request_id,actor=actor,
                title=title.strip(),description=description.strip(),source='manual',lead_id=data.get('lead_id'),message_ids=data.get('message_ids'),
                episode_id=data.get('episode_id'),expected_revision=data.get('expected_revision'),
                priority=priority,next_steps=next_steps.strip(),original_description=original.strip(),
                employee_request=employee_request.strip(),manual_input_hash=input_hash,require_dialog_company=require_dialog_company)
            if receipt['created']:
                audit={'request_id':request_id, 'episode_id':data.get('episode_id'),
                       'lead_id':data.get('lead_id'), 'channel_id':data.get('channel_id'),
                       'developer_assignment':legacy_developer}
                if legacy_developer:
                    destination=developer_target(cur,tenant,dialogs_policy,
                        identifier(data['assigned_developer_channel_id']),data['assigned_developer_conversation_id'])
                    destination_channel=str(destination.get('channel_id') or destination['connect_channel_id'])
                    cur.execute('''UPDATE saas_support_tickets SET assigned_developer_channel_id=%s::uuid,
                      assigned_developer_conversation_id=%s WHERE tenant_id=%s::uuid AND id=%s::uuid''',
                      (destination_channel,destination['conversation_id'],tenant,receipt['id']))
                    audit.update(developer_confirmed=True,developer_channel_id=destination_channel)
                _audit(cur,tenant,actor,'support_create','support_ticket',receipt['id'],audit)
        conn.commit()
    try:
        result=mutation_result(profile,receipt['id'])
    except TenantLinearError as error:
        # A read may be revoked after the commit or during the data projection.
        if error.status not in (403,404): raise
        result={'readable':False}
    if result.get('readable') is False:
        return {'readable':False,'create_receipt':{'tenant_id':tenant,'actor_id':actor,'request_id':request_id}}
    ticket=result['ticket']
    ticket['create_request_id']=request_id
    result['case_created_event'] = _case_created_event(ticket)
    return result


def _case_created_event(ticket):
    at = ticket['created_at']
    return {'id': 'support-case:' + str(ticket['id']), 'kind': 'case_created',
            'at': at.isoformat() if hasattr(at, 'isoformat') else at}


def case_timeline(conn, cur, policy, tenant, channel, conversation, **window):
    """Project case creation to staff who can read both the exact dialog and the case."""
    from psycopg.errors import LockNotAvailable, QueryCanceled, UndefinedColumn, UndefinedTable
    from tenant_dialog_operator_timeline import history_window

    where, args = predicate(policy)
    if where == 'FALSE':
        return {'case_created_events': []}
    try:
        with conn.transaction():
            cur.execute("""SELECT current_setting('statement_timeout') AS previous,
                setting::integer AS milliseconds FROM pg_settings WHERE name='statement_timeout'""")
            timeout = cur.fetchone()
            cur.execute("SELECT set_config('statement_timeout',%s,true)", (f"{min(timeout['milliseconds'] or 200, 200)}ms",))
            stamps = history_window(cur, tenant, conversation, **window)
            rows = []
            if stamps is not None:
                lower, upper = stamps
                cur.execute(f"""SELECT t.id,t.created_at FROM saas_support_tickets t
                    WHERE t.tenant_id=%s::uuid AND t.channel_id=%s::uuid AND t.conversation_id=%s AND ({where})
                    AND (%s::timestamptz IS NULL OR t.created_at>=%s::timestamptz)
                    AND (%s::timestamptz IS NULL OR t.created_at<%s::timestamptz)
                    ORDER BY t.created_at DESC,t.id DESC LIMIT 61""",
                    (tenant, channel, conversation, *args, lower, lower, upper, upper))
                rows = cur.fetchall()
            cur.execute("SELECT set_config('statement_timeout',%s,true)", (timeout['previous'],))
    except (LockNotAvailable, QueryCanceled, UndefinedColumn, UndefinedTable):
        return {}
    result = {'case_created_events': [_case_created_event(row) for row in reversed(rows[:60])]}
    if len(rows) > 60:
        result['case_created_events_omitted_at'] = rows[59]['created_at'].isoformat()
    return result


def delete(profile, ticket_id):
    ticket_id = identifier(ticket_id)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, policy = policy_access(cur, profile)
            if policy.profile.get('role') != 'owner':
                raise TenantLinearError('Только владелец может удалить обращение.', 403)
            cur.execute('''SELECT status,deleted_at FROM saas_support_tickets
              WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE''', (tenant,ticket_id))
            row = cur.fetchone()
            if not row:
                raise TenantLinearError('Обращение недоступно.', 404)
            if row['deleted_at'] is None:
                from tenant_support_case_developer import _starting_chat
                if _starting_chat(cur,tenant,ticket_id):
                    raise TenantLinearError('support_developer_chat_open',409)
                cur.execute("""UPDATE saas_support_developer_chats SET closed_at=clock_timestamp(),closed_by=%s
                  WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND closed_at IS NULL""",(actor,tenant,ticket_id))
                # Keep the row and original conversation for audit/history.
                # Release the existing unique open-case slot without changing its index.
                cur.execute("""UPDATE saas_support_tickets SET deleted_at=now(),status='resolved'
                  WHERE tenant_id=%s::uuid AND id=%s::uuid""", (tenant,ticket_id))
                cur.execute("SELECT to_regclass('saas_public_case_shares') IS NOT NULL AS shares_ready")
                if cur.fetchone()['shares_ready']:
                    cur.execute('''UPDATE saas_public_case_shares SET revoked_at=now()
                      WHERE tenant_id=%s::uuid AND ticket_id=%s::uuid AND revoked_at IS NULL''', (tenant,ticket_id))
                _audit(cur,tenant,actor,'support_delete','support_ticket',ticket_id,{'previous_status':row['status']})
        conn.commit()
    return {'id': ticket_id, 'deleted': True}


def update(profile, ticket_id, data, *, connection=None):
    take = set(data) == {'action'} and data['action'] == 'take'
    if not take and set(data)-{'status','assigned_to','description','next_steps','suggestions','risk_assessment','priority','response_due_at','assigned_developer_channel_id','assigned_developer_conversation_id'}:
        raise TenantLinearError('Некорректные поля обращения.')
    if 'status' in data and data['status'] not in STATUSES:
        raise TenantLinearError('Некорректный статус.')
    if 'description' in data and (not isinstance(data['description'],str) or not data['description'].strip()):
        raise TenantLinearError('Укажите описание обращения.',400)
    if 'priority' in data and (not isinstance(data['priority'], str) or data['priority'] not in PRIORITIES):
        raise TenantLinearError('Некорректный приоритет.')
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect, connection) as conn:
        if connection is None:
            ensure_schema(conn)
        with conn.cursor() as cur:
            tenant, actor, policy = policy_access(cur, profile, 'update')
            ticket_id = identifier(ticket_id)
            cur.execute('SELECT channel_id::text,conversation_id FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid',(tenant,ticket_id))
            source_case=cur.fetchone()
            if not source_case:raise TenantLinearError('Обращение не найдено.',404)
            if source_case['channel_id'] is not None:
                lock_dialog(cur,tenant,'connect',source_case['channel_id'],source_case['conversation_id'])
            cur.execute('SELECT status,assigned_to FROM saas_support_tickets WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE',(tenant,ticket_id))
            current=cur.fetchone()
            require(cur,profile,ticket_id,'update',lock=True)
            if take:
                if current['status']=='resolved':
                    raise TenantLinearError('Обращение уже решено.',409)
                if current['assigned_to'] not in (None,actor):
                    raise TenantLinearError('Обращение уже взял другой сотрудник.',409)
                data={'status':'in_progress','assigned_to':actor}
            if data.get('status')=='resolved':
                from tenant_support_case_developer import ensure_no_open_chat
                ensure_no_open_chat(cur,tenant,ticket_id)
            if ('assigned_developer_channel_id' in data) != ('assigned_developer_conversation_id' in data):
                raise TenantLinearError('Выберите чат разработчика целиком.')
            if 'assigned_developer_channel_id' in data and data['assigned_developer_channel_id'] is not None:
                from tenant_operator_access import access
                tenant,_,developer_policy=access(cur,profile,'dialogs')
                from tenant_dialog_consultations import developer_target
                destination=developer_target(cur,tenant,developer_policy,
                    identifier(data['assigned_developer_channel_id']),data['assigned_developer_conversation_id'])
                data={**data,'assigned_developer_channel_id':str(destination.get('channel_id') or destination['connect_channel_id']),
                      'assigned_developer_conversation_id':str(destination['conversation_id'])}
            elif 'assigned_developer_channel_id' in data:
                data={**data,'assigned_developer_channel_id':None,'assigned_developer_conversation_id':None}
            if 'assigned_to' in data and data['assigned_to'] is not None:
                assigned = int(data['assigned_to'])
                target_profile = {'tenant_id':tenant,'telegram_id':assigned}
                # A scoped employee may be assigned by an authorized updater
                # even when this case is outside their current read scope.
                # Assignment itself does not grant read or update access.
                policy_access(cur, target_profile, 'view')
            fields, args = [], []
            for key, value in data.items():
                if key=='response_due_at':
                    if value is None or value=='':
                        fields.extend(['response_due_at=%s','response_due_manual=%s']);args.extend([None,False]);continue
                    if not isinstance(value,str) or len(value)>60:
                        raise TenantLinearError('Некорректный срок ответа.')
                    from datetime import datetime
                    try:value=datetime.fromisoformat(value.replace('Z','+00:00'))
                    except ValueError:raise TenantLinearError('Некорректный срок ответа.') from None
                    if value.tzinfo is None:raise TenantLinearError('Для срока ответа требуется часовой пояс.')
                    fields.extend(['response_due_at=%s','response_due_manual=%s']);args.extend([value,True]);continue
                fields.append(key+'=%s')
                if key=='assigned_to': value = int(value) if value is not None else None
                elif key=='assigned_developer_channel_id': value = identifier(value) if value is not None else None
                elif key=='assigned_developer_conversation_id':
                    if value is not None and (not isinstance(value,str) or not value or len(value)>200):
                        raise TenantLinearError('Диалог разработчика недоступен.',404)
                elif key!='status':
                    if not isinstance(value,str) or len(value)>4000: raise TenantLinearError('Слишком длинный текст.')
                args.append(value)
            if not fields: raise TenantLinearError('Нет изменений.')
            if 'status' in data:
                fields.append("resolved_at=CASE WHEN %s='resolved' THEN COALESCE(resolved_at,now()) ELSE NULL END");args.append(data['status'])
            try:
                cur.execute('UPDATE saas_support_tickets SET '+','.join(fields)+',updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid RETURNING id', (*args,tenant,ticket_id))
            except Exception as error:
                if getattr(error,'sqlstate',None) != '23505':
                    raise
                raise TenantLinearError('В этом диалоге уже есть открытое обращение.',409) from None
            if not cur.fetchone(): raise TenantLinearError('Обращение не найдено.',404)
            audit_data={**data,'case_progress_take':True} if take and current['status']!='in_progress' else data
            _audit(cur,tenant,actor,'support_update','support_ticket',ticket_id,audit_data)
        conn.commit()
    return mutation_result(profile,ticket_id) if connection is None else {'id':ticket_id}


def complete(profile, data):
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    """Close one Connect support request with an explicit staff outcome."""
    allowed={'request_id','lead_id','channel_id','conversation_id','outcome','note','propose_knowledge'}
    if not isinstance(data,dict) or set(data)-allowed:
        raise TenantLinearError('Некорректные параметры завершения обращения.')
    outcome=data.get('outcome')
    if outcome not in {'resolved_confirmed','recommendations_unknown','unresolved','informational'}:
        raise TenantLinearError('Выберите результат обращения.')
    note=data.get('note','')
    if not isinstance(note,str) or len(note)>1200: raise TenantLinearError('Комментарий слишком длинный.')
    propose=data.get('propose_knowledge',False)
    if type(propose) is not bool: raise TenantLinearError('Некорректный выбор базы знаний.')
    request_id=identifier(data.get('request_id'))
    channel=identifier(data.get('channel_id'))
    conversation=str(data.get('conversation_id') or '').strip()
    try: lead_id=int(data.get('lead_id'))
    except (TypeError,ValueError): raise TenantLinearError('Выберите диалог.') from None
    if not conversation or len(conversation)>160: raise TenantLinearError('Выберите диалог.')
    shape={'channel_id':channel,'conversation_id':conversation,'lead_id':lead_id,'outcome':outcome,'note':note,'propose_knowledge':propose}
    digest=hashlib.sha256(json.dumps(shape,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            if lifecycle_enabled(cur, profile['tenant_id']):
                raise TenantLinearError('Используйте кнопку «Завершить диалог».', 409)
            tenant,actor,policy=policy_access(cur,profile,'update')
            selected=route(cur,tenant,channel,conversation)
            if int(selected.get('lead_id') or 0)!=lead_id:
                raise TenantLinearError('Диалог изменился. Обновите его.',409)
            channel=str(selected['connect_channel_id']);conversation=str(selected['conversation_id'])
            lock_dialog(cur,tenant,'connect',channel,conversation)
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('support-complete:'+tenant+':'+channel+':'+conversation,))
            cur.execute('SELECT actor_id,input_hash,ticket_id,channel_id,conversation_id FROM saas_support_completions WHERE tenant_id=%s::uuid AND request_id=%s::uuid FOR UPDATE',(tenant,request_id))
            previous=cur.fetchone()
            if previous:
                if int(previous['actor_id'])!=actor or previous['input_hash']!=digest or str(previous['channel_id'])!=channel or previous['conversation_id']!=conversation:
                    raise TenantLinearError('Код завершения уже использован для другого обращения.',409)
                ticket_id=str(previous['ticket_id'])
                require(cur,profile,ticket_id,'update',lock=True)
            else:
                cur.execute('''SELECT id FROM saas_support_tickets WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s
                  AND status<>'resolved' AND deleted_at IS NULL AND completion_outcome<>'test_stopped'
                  ORDER BY created_at DESC,id DESC LIMIT 2 FOR UPDATE''',(tenant,channel,conversation))
                open_tickets=cur.fetchall()
                if len(open_tickets)>1:
                    raise TenantLinearError('Откройте нужное обращение и завершите его в карточке.',409)
                if open_tickets:
                    ticket_id=str(open_tickets[0]['id'])
                else:
                    require_create(cur,profile)
                    receipt=create_in_transaction(cur,tenant,channel,conversation,'Завершено сотрудником','completion:'+request_id,
                        actor=actor,description=note[:1000],source='manual',lead_id=lead_id)
                    ticket_id=str(receipt['id'])
                require(cur,profile,ticket_id,'update',lock=True)
                from tenant_support_case_developer import ensure_no_open_chat
                ensure_no_open_chat(cur,tenant,ticket_id)
                cur.execute('''UPDATE saas_support_tickets SET status='resolved',resolved_at=COALESCE(resolved_at,now()),
                  completion_outcome=%s,completion_note=%s,knowledge_candidate_requested=%s,updated_at=now()
                  WHERE tenant_id=%s::uuid AND id=%s::uuid''',(outcome,note,propose,tenant,ticket_id))
                cur.execute('''INSERT INTO saas_support_completions(tenant_id,request_id,actor_id,channel_id,conversation_id,input_hash,ticket_id)
                  VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s::uuid)''',(tenant,request_id,actor,channel,conversation,digest,ticket_id))
                _audit(cur,tenant,actor,'support_complete','support_ticket',ticket_id,{'outcome':outcome,'knowledge_candidate_requested':propose})
        conn.commit()
    return mutation_result(profile,ticket_id)


def handoff_recorded(cur, job):
    if job.get('provider') != 'connect':
        return False
    # Serialize replay checks with Resume and competing handoff transactions.
    lock_dialog(cur, job['tenant_id'], 'connect', job['channel_id'], job.get('conversation_id') or job.get('chat_id'))
    cur.execute("SELECT state FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='connect' AND conversation_id=%s AND channel_id=%s FOR UPDATE",
                (job['tenant_id'],job.get('conversation_id') or job.get('chat_id'),job_scope(job)))
    cur.fetchone()
    cur.execute("SELECT 1 FROM saas_support_events WHERE tenant_id=%s::uuid AND event_key=%s",
                (job['tenant_id'], 'handoff:' + str(job['event_fingerprint'])))
    return bool(cur.fetchone())
