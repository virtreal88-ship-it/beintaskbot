"""Durable, tenant/actor-specific receipts reserved before external writes."""
import json
import uuid
from tenant_platform import _connect, _read_tenant_workflow, _fernet, TenantPlatformError
from tenant_chat_send_schema import ensure_schema
from tenant_chat_send_policy import fingerprint
from tenant_policy import TenantPolicy
from tenant_linear_policy import TenantLinearError
from tenant_connect_transport import connect_route
from tenant_whatsapp_native_projection import GROUP


def _group_connection(connection):
    return bool(connection[0] == 'connect' and GROUP.fullmatch(connection[2]))


def _guard_support_reply(cur, session, command, connection):
    if ticket_id := command.get('support_ticket_id'):
        from tenant_operator_access import access
        from tenant_support_reply import require_dialog_view, require_route
        route = require_route(cur, session, ticket_id, lock=True)
        if command['lead_id'] != route['lead_id'] or connection != ['connect', route['channel_id'], route['conversation_id']]:
            raise TenantLinearError('Источник обращения изменился.', 409)
        require_dialog_view(cur, session, route)
        access(cur, session, 'dialogs', 'update')


def separate_case_delivery(binding):
    # Authorize these deliveries against the case's own conversation boundary.
    return bool(binding and binding.get('case_chat'))


def authority(cur, session, lead_id, *, lifecycle_receipt=None, lifecycle_status=None, case_binding=None):
    tenant, actor = str(uuid.UUID(str(session['tenant_id']))), int(session['telegram_id'])
    from tenant_dialog_rollout import guard
    guard(cur, tenant)
    from tenant_scoped_access_store import read_access_profile
    profile=read_access_profile(cur,tenant,actor,lock=True)
    if not profile or profile['active'] is not True or profile['tenant_status'] != 'active':
        raise TenantLinearError('İcazə yoxdur.', 403)
    profile = {**profile, 'tenant_id': tenant}
    policy = TenantPolicy(profile)
    cur.execute('SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL FOR SHARE', (tenant, lead_id))
    deal = cur.fetchone()
    from tenant_dialog_access import require_source,scope
    if scope(policy,'update') is None and not policy.legacy_allows('dialogs') and (not policy.allows('deals') or not policy.can_access_deal(deal)):
        raise TenantLinearError('Mesaj göndərmək üçün icazəniz yoxdur.', 403)
    try:
        connect = connect_route(cur, tenant, lead_id)
    except TenantPlatformError as error:
        if str(error) in {'native_source_unavailable','native_source_changed'}:
            cur.execute("""SELECT conversation_id FROM saas_connect_conversations
              WHERE tenant_id=%s::uuid AND lead_id=%s""",(tenant,lead_id))
            source=cur.fetchone()
            from tenant_dialog_group_work import active, snapshot
            if source and active(snapshot(cur,tenant,source['conversation_id'])):
                from tenant_whatsapp_native_groups import membership_error
                raise membership_error('native_group_session_unavailable',
                                       sending=lifecycle_status is None and lifecycle_receipt is None) from None
        raise
    if connect:
        require_source(cur,tenant,policy,'connect',connect['channel_id'],'update')
        if case_binding and (connect['channel_id'],connect['conversation_id'])!=(
                case_binding['channel_id'],case_binding['conversation_id']):
            raise TenantLinearError('Получатель обращения изменился.',409)
        if separate_case_delivery(case_binding):
            if GROUP.fullmatch(connect['conversation_id']) and connect.get('native'):
                connect={**connect,'verify_group_membership':True}
            return profile, ['connect', connect['channel_id'], connect['conversation_id']], {'provider':'connect','route':connect}
        from tenant_dialog_lifecycle import require_access, enabled as lifecycle_enabled
        if lifecycle_status is not None and lifecycle_enabled(cur, tenant):
            # Read-only delivery status/reconciliation of this actor's durable
            # operation. Never used by reserve, upload, mark_sending or dispatch.
            from tenant_ai_dialog_scope import lock_dialog
            lock_dialog(cur,tenant,'connect',connect['channel_id'],connect['conversation_id'])
            cur.execute('''SELECT 1 FROM saas_chat_send_receipts sr
              JOIN saas_dialog_episodes e ON e.tenant_id=sr.tenant_id AND e.id::text=sr.route->>'lifecycle_episode_id'
              WHERE sr.tenant_id=%s::uuid AND sr.actor_id=%s AND sr.request_id=%s::uuid AND sr.lead_id=%s
                AND sr.state IN ('sending','unknown','accepted')
                AND ((e.channel_id=%s::uuid AND e.lead_id=sr.lead_id) OR sr.route->>'group_channel_id'=%s)
                AND e.conversation_id=%s''',
              (tenant,actor,str(uuid.UUID(str(lifecycle_status))),lead_id,connect['channel_id'],connect['channel_id'],connect['conversation_id']))
            if not cur.fetchone():raise TenantLinearError('Сохранённая отправка не найдена.',404)
        elif lifecycle_receipt is not None and lifecycle_enabled(cur, tenant):
            # Internal persistence only, never send/upload authority. An accepted
            # dispatch receipt proves the operation before close/transfer.
            request_id,external_id=lifecycle_receipt
            from tenant_ai_dialog_scope import lock_dialog
            lock_dialog(cur,tenant,'connect',connect['channel_id'],connect['conversation_id'])
            cur.execute('''SELECT 1 FROM saas_dialog_episode_sends es
              JOIN saas_chat_send_receipts sr ON sr.tenant_id=es.tenant_id AND sr.request_id=es.request_id
              WHERE es.tenant_id=%s::uuid AND es.channel_id=%s::uuid AND es.conversation_id=%s
                AND es.request_id=%s::uuid AND es.external_id=%s
                AND sr.actor_id=%s AND sr.lead_id=%s AND sr.state IN ('sending','unknown','accepted')''',
              (tenant,connect['channel_id'],connect['conversation_id'],str(uuid.UUID(str(request_id))),str(external_id).removeprefix('connect:'),actor,lead_id))
            if not cur.fetchone():raise TenantLinearError('Подтверждённая отправка не найдена.',409)
        else:
            require_access(cur,tenant,actor,'connect',connect['channel_id'],connect['conversation_id'],'update')
            if lifecycle_enabled(cur,tenant):
                from tenant_dialog_group_work import send_context
                group = send_context(cur,tenant,actor,policy,connect)
                if group:
                    connect={**connect,**group,'verify_group_membership':True}
        return profile, ['connect', connect['channel_id'], connect['conversation_id']], {'provider': 'connect', 'route': connect}
    if case_binding:
        raise TenantLinearError('Источник обращения недоступен.',409)
    cur.execute('SELECT 1 FROM saas_connect_conversations WHERE tenant_id=%s::uuid AND lead_id=%s',(tenant,lead_id))
    if cur.fetchone():
        raise TenantLinearError('Исходный Connect-канал недоступен; отправка через другой канал запрещена.',409)
    if scope(policy,'update') is None and (not policy.allows('deals') or not policy.can_access_deal(deal)):
        raise TenantLinearError('Mesaj göndərmək üçün icazəniz yoxdur.', 403)
    if not policy.can_read_kommo_chat(deal):
        raise TenantLinearError('Сделка недоступна по назначенным воронкам Kommo.', 403)
    require_source(cur,tenant,policy,'kommo','','update')
    # Match the credential reader: OAuth wins when connected, otherwise the
    # tenant's manual connection. Lock both rows so switching modes cannot race
    # the final provider dispatch, and never fall back from broken OAuth secrets.
    cur.execute("""SELECT provider,account_domain,connected_at,status,secrets
      FROM saas_tenant_integrations WHERE tenant_id=%s::uuid
        AND provider IN ('kommo','kommo_manual')
      ORDER BY CASE WHEN provider='kommo' THEN 0 ELSE 1 END FOR SHARE""", (tenant,))
    integration = next((row for row in cur.fetchall() if row['status'] == 'connected'), None)
    if not integration or integration['status'] != 'connected' or not integration['secrets']:
        raise TenantLinearError('Bu çat üçün Connect və ya Kommo bağlantısını yoxlayın.', 409)
    prefix = 'manual:' if integration.get('provider') == 'kommo_manual' else ''
    return profile, [prefix + integration['account_domain'], str(integration['connected_at'])], integration


def _kommo_send_tokens(integration, tenant):
    try:
        tokens = json.loads(_fernet().decrypt(bytes(integration['secrets'])))
    except Exception as exc:
        raise TenantLinearError('Kommo bağlantısını yeniləyin.', 409) from exc
    if (not isinstance(tokens, dict) or not isinstance(tokens.get('access_token'), str)
            or not tokens['access_token'] or
            (integration.get('provider') == 'kommo_manual' and
             (tokens.get('tenant_id') != tenant or tokens.get('provider') != 'kommo_manual'))):
        raise TenantLinearError('Kommo bağlantısını yeniləyin.', 409)
    return tokens


def quote_target(cur,tenant,command,connection):
    if not command.get('quote_message_id'):return None
    if connection[0]!='connect' or connection[1:]!=[command['quote_channel_id'],command['quote_conversation_id']]:
        raise TenantLinearError('İstinad edilən dialoq dəyişib.',409)
    cur.execute("""SELECT raw->>'externalMessageId' AS provider_id FROM saas_crm_messages
      WHERE tenant_id=%s::uuid AND id=%s::uuid AND kommo_lead_id=%s AND channel=%s
        AND direction IN ('incoming','outgoing') FOR SHARE""",
      (tenant,command['quote_message_id'],command['lead_id'],'connect:'+connection[1]))
    found=cur.fetchone();value=(found or {}).get('provider_id')
    import re
    if not isinstance(value,str) or not re.fullmatch('[A-Za-z0-9_-]{5,200}',value):
        raise TenantLinearError('İstinad edilən mesaj bu dialoqda əlçatan deyil.',409)
    return value


def reserve(session, command, *, validate_route=None, native_guard=None):
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            from tenant_consultation_chat_media import authorize as case_authorize, reserve as case_reserve
            case_binding=case_authorize(cur,session,command)
            profile, connection, integration = authority(cur, session, command['lead_id'],case_binding=case_binding)
            if native_guard is not None and connection!=native_guard(cur):
                raise TenantLinearError('a01_reply_context_changed',409)
            _guard_support_reply(cur, session, command, connection)
            quote=quote_target(cur,profile['tenant_id'],command,connection)
            key = (profile['tenant_id'], int(profile['telegram_id']), command['request_id'])
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))', (f"chat-send:{key[0]}:{command['lead_id']}",))
            cur.execute("UPDATE saas_chat_send_receipts SET state=CASE WHEN state='preparing' THEN 'blocked' ELSE 'unknown' END,updated_at=now() WHERE tenant_id=%s::uuid AND lead_id=%s AND state IN ('preparing','sending') AND updated_at<now()-interval '10 minutes'", (key[0], command['lead_id']))
            cur.execute('SELECT * FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid FOR UPDATE', key)
            row = cur.fetchone()
            if row:
                if row['input_hash'] != fingerprint(command):
                    raise TenantLinearError('Eyni sorğu kodu ilə fərqli mesaj göndərilib.', 409)
                if row['state'] == 'accepted':
                    cached={'state':'accepted','message_id':row['message_id'],**({'manual_review':True} if row.get('resolution') else {})}
                    return {'cached_result':cached,**({'key':key,'command':command,'connection':connection,'profile':profile,'quote':quote,'native':bool(integration.get('route',{}).get('native'))} if command.get('quote_message_id') else {})}
                from tenant_connect_transport import quoted_once_scope
                if quote and connection[0]=='connect' and (integration.get('route',{}).get('native') or quoted_once_scope(key[0],connection[1])) and row['state'] in {'sending','unknown'}:
                    return {'check_only':True,'key':key,'command':command,'connection':connection,'profile':profile,'quote':quote,'native':bool(integration.get('route',{}).get('native'))}
                error = TenantLinearError('Bu sorğu təkrarlanmır. Göndərilmə vəziyyətini Kommo-da yoxlayın.', 409)
                error.keep_request = row['state'] != 'blocked'
                conn.commit()  # Persist stale receipt transitions before returning the refusal.
                raise error
            if validate_route is not None:
                validate_route(connection, integration, command)
            # A voice attempt with an unknown outcome remains non-retryable by
            # its request ID, but must not freeze unrelated conversation sends.
            cur.execute("""SELECT request_id FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND lead_id=%s
              AND state IN ('preparing','sending','unknown')
              AND NOT (state='unknown' AND COALESCE(route->>'voice_protocol','false')='true') LIMIT 1""", (key[0], command['lead_id']))
            if cur.fetchone():
                conn.commit()
                raise TenantLinearError('Bu çatda başqa göndərmə yoxlanılır. Kommo-da vəziyyəti yoxlayın.', 409)
            from tenant_dialog_rollout import guard
            rollout = guard(cur, profile['tenant_id'])
            generation = rollout.generation if rollout.enforced and connection[0]=='connect' else 0
            case_reserve(cur,session,command,connection,case_binding)
            prepared = {'lifecycle_generation':generation}
            if case_binding:
                prepared['consultation_id']=case_binding['consultation_id']
            if validate_route is not None and _group_connection(connection):
                prepared['group_voice_binding'] = integration['route']['native']
                if rollout.enforced:
                    from tenant_dialog_lifecycle import _row as lifecycle_row
                    episode = lifecycle_row(cur, profile['tenant_id'], connection[1], connection[2])
                    prepared['group_voice_episode'] = str((episode or {}).get('id') or '')
            if integration.get('route',{}).get('group_participant_id'):
                prepared['group_participant_id']=integration['route']['group_participant_id']
            cur.execute("INSERT INTO saas_chat_send_receipts(tenant_id,actor_id,request_id,lead_id,input_hash,state,route) VALUES(%s::uuid,%s,%s::uuid,%s,%s,'preparing',%s::jsonb)", (*key, command['lead_id'], fingerprint(command),json.dumps(prepared)))
        conn.commit()
    return {'key': key, 'command': command, 'connection': connection, 'profile': profile, 'quote':quote}


def mark_sending(item, route):
    with _connect() as conn:
        from tenant_ai_group_coordination import group_jid,stop as stop_group
        is_group=item.get('connection',[None])[0]=='connect' and group_jid(item['connection'][2])
        if is_group:
            from tenant_ai_agents_schema import ensure_schema as ensure_ai_schema
            ensure_ai_schema(conn)
        ensure_schema(conn)
        if is_group:conn.commit()
        with conn.cursor() as cur:
            from tenant_consultation_chat_media import authorize as case_authorize, guard as case_guard, state as case_state
            session={'tenant_id':item['key'][0],'telegram_id':item['key'][1]}
            a01_guard=item.get('a01_guard')
            case_binding=case_authorize(cur,session,item['command'])
            profile, connection, integration = authority(cur,session,item['command']['lead_id'],case_binding=case_binding)
            if a01_guard is not None and (connection!=item['connection'] or connection!=a01_guard(cur)):
                raise TenantLinearError('a01_reply_context_changed',409)
            _guard_support_reply(cur, profile, item['command'], connection)
            from tenant_dialog_rollout import guard
            rollout = guard(cur, profile['tenant_id'])
            generation = rollout.generation if rollout.enforced and connection[0]=='connect' else 0
            cur.execute('SELECT route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid FOR UPDATE',item['key'])
            prepared = cur.fetchone() or {}
            if (prepared.get('route') or {}).get('lifecycle_generation',0) != generation:
                raise TenantLinearError('Режим диалога изменился. Подготовьте новую отправку.',409)
            case_guard(cur,item,prepared.get('route') or {})
            route = {**route, 'lifecycle_generation':generation,**({'consultation_id':item['command']['consultation_id']} if item['command'].get('consultation_id') else {})}
            if ticket_id := item['command'].get('support_ticket_id'):
                route['support_ticket_id'] = ticket_id
            if connection != item['connection']:
                raise TenantLinearError('Kommo bağlantısı dəyişib.', 409)
            if quote_target(cur,profile['tenant_id'],item['command'],connection)!=item.get('quote'):
                raise TenantLinearError('İstinad edilən mesaj dəyişib.',409)
            if integration.get('provider') == 'connect':
                credentials = integration['route']
                group_participant = credentials.get('group_participant_id')
                if (prepared.get('route') or {}).get('group_participant_id') != group_participant:
                    raise TenantLinearError('Участие в группе изменилось. Подготовьте новую отправку.',409)
                if group_participant:
                    route.update(group_participant_id=group_participant,group_channel_id=connection[1])
                if route.get('voice_protocol') and _group_connection(connection):
                    binding = credentials.get('native')
                    account = ((binding or {}).get('scope') or {}).get('account')
                    if not account or (prepared.get('route') or {}).get('group_voice_binding') != binding:
                        raise TenantLinearError('Источник голосового сообщения изменился. Запишите его заново.', 409)
                    route['group_account_jid'] = account
                from tenant_dialog_lifecycle import ai_blocked, enabled as lifecycle_enabled
                managed=lifecycle_enabled(cur, profile['tenant_id']) and ai_blocked(cur,profile['tenant_id'],'connect',credentials['channel_id'],credentials['conversation_id'])
                if is_group and not managed and not separate_case_delivery(case_binding):
                    stop_group(cur,profile['tenant_id'],credentials['conversation_id'],reason='verified_employee_reply',actor=profile['telegram_id'])
            else:
                tokens = _kommo_send_tokens(integration, profile['tenant_id'])
                credentials = {'account_domain': integration['account_domain'], 'access_token': tokens['access_token']}
            from tenant_connect_transport import quoted_once_scope
            if item.get('quote') and connection[0]=='connect' and (credentials.get('native') or quoted_once_scope(profile['tenant_id'],connection[1])):
                route={**route,'quote_protocol':True,'quote_message_id':item['command']['quote_message_id'],'quote_channel_id':connection[1],
                    'quote_conversation_id':connection[2],'quoted_external_message_id':item['quote']}
                if item.get('a01_guard') is not None:
                    native_context = item['command']['a01_context']
                    route['a01_quote_context'] = {'episode':native_context['episode'],
                                                  'revision':native_context['revision']}
            from tenant_dialog_lifecycle import enabled as lifecycle_enabled, _row as lifecycle_row
            if connection[0]=='connect' and not separate_case_delivery(case_binding) and lifecycle_enabled(cur, profile['tenant_id']):
                episode=lifecycle_row(cur,profile['tenant_id'],connection[1],connection[2])
                episode_id = str(episode['id'])
                if ('group_voice_episode' in (prepared.get('route') or {})
                        and prepared['route']['group_voice_episode'] != episode_id):
                    raise TenantLinearError('Обращение изменилось. Подготовьте новую отправку.', 409)
                route={**route,'lifecycle_episode_id':episode_id}
            cur.execute("UPDATE saas_chat_send_receipts SET state='sending',route=%s::jsonb,updated_at=now() WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid AND state='preparing' RETURNING request_id", (json.dumps(route), *item['key']))
            if not cur.fetchone():
                raise TenantLinearError('Göndərmə artıq işlənir.', 409)
            case_state(cur,item,'sending')
        conn.commit()
    return profile, credentials


def upload_credentials(item, live_deal=None):
    """Fresh authority before upload, without claiming message sending."""
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            profile, connection, integration = authority(cur,
                {'tenant_id': item['key'][0], 'telegram_id': item['key'][1]}, item['command']['lead_id'])
            if connection != item['connection']:
                raise TenantLinearError('Kommo bağlantısı dəyişib.', 409)
            if live_deal is not None and (int(live_deal.get('id') or 0) != item['command']['lead_id']
                    or not TenantPolicy(profile).can_read_kommo_chat({**live_deal, 'tenant_id': item['key'][0]})):
                raise TenantLinearError('Sövdələşməyə giriş dəyişib.', 403)
            tokens = _kommo_send_tokens(integration, profile['tenant_id'])
        conn.commit()
    return {'account_domain': integration['account_domain'], 'access_token': tokens['access_token']}


def finish(item, state, message_id=None):
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("UPDATE saas_chat_send_receipts SET state=%s,message_id=%s,updated_at=now() WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid AND state IN ('preparing','sending') RETURNING lead_id", (state, message_id, *item['key']))
            row = cur.fetchone()
            if row and state in {'unknown','blocked'}:
                from tenant_consultation_chat_media import state as case_state
                case_state(cur,item,state)
            if row and state == 'accepted':
                cur.execute('''INSERT INTO saas_tenant_audit_events(id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                  VALUES(%s,%s::uuid,%s,'chat_message_accepted','lead',%s,%s::jsonb)''',
                  (uuid.uuid4(), item['key'][0], item['key'][1], str(row['lead_id']), json.dumps({'message_id': message_id})))
        conn.commit()


def quoted_status_credentials(item):
    """Fresh employee/tenant/source authority for a read-only receipt lookup."""
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            profile,connection,integration=authority(cur,{'tenant_id':item['key'][0],'telegram_id':item['key'][1]},item['command']['lead_id'])
            native_guard = item.get('a01_guard')
            if native_guard is not None and connection != native_guard(cur):
                raise TenantLinearError('a01_quote_scope_changed', 409)
            if connection!=item['connection'] or integration.get('provider')!='connect':
                raise TenantLinearError('İstinad edilən dialoq dəyişib.',409)
            if quote_target(cur,profile['tenant_id'],item['command'],connection)!=item.get('quote'):
                raise TenantLinearError('İstinad edilən mesaj dəyişib.',409)
            return {**integration['route'],**({'native_actor_id':item['key'][1]} if integration['route'].get('native') else {})}


def record_quoted_delivery(item,message_id,status):
    """Persist a scoped read receipt for history; never change send idempotency."""
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            profile,connection,_=authority(cur,{'tenant_id':item['key'][0],'telegram_id':item['key'][1]},item['command']['lead_id'])
            native_guard = item.get('a01_guard')
            if native_guard is not None and connection != native_guard(cur):
                raise TenantLinearError('a01_quote_scope_changed', 409)
            if connection!=item['connection'] or connection[0]!='connect':
                raise TenantLinearError('İstinad edilən dialoq dəyişib.',409)
            cur.execute("UPDATE saas_chat_send_receipts SET route=route||%s::jsonb,updated_at=now() WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid AND state='accepted' AND message_id=%s",
                (json.dumps(status),*item['key'],message_id))
            provider=status.get('provider_message_id')
            metadata={'status':status['delivery_state'],**({'externalMessageId':provider} if provider else {})}
            cur.execute('''UPDATE saas_crm_messages SET raw=COALESCE(raw,'{}'::jsonb)||%s::jsonb||jsonb_build_object('status',
              CASE WHEN raw->>'status'='read' THEN 'read'
                WHEN raw->>'status'='delivered' AND %s<>'read' THEN 'delivered'
                WHEN raw->>'status'='sent' AND %s IN ('pending','retrying','unknown') THEN 'sent' ELSE %s END)
              WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s AND external_id=%s AND direction='outgoing'
                AND (%s::text IS NULL OR raw->>'externalMessageId' IS NULL OR raw->>'externalMessageId'=%s)''',
              (json.dumps(metadata),status['delivery_state'],status['delivery_state'],status['delivery_state'],item['key'][0],item['command']['lead_id'],
               'connect:'+connection[1],'connect:'+message_id,provider,provider))
        conn.commit()


def accept_quoted_lookup(item,message_id):
    """Bind an already-existing Connect receipt; this function never dispatches."""
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            profile,connection,_=authority(cur,{'tenant_id':item['key'][0],'telegram_id':item['key'][1]},item['command']['lead_id'])
            native_guard = item.get('a01_guard')
            if native_guard is not None and connection != native_guard(cur):
                raise TenantLinearError('a01_quote_scope_changed', 409)
            if connection!=item['connection'] or quote_target(cur,profile['tenant_id'],item['command'],connection)!=item['quote']:
                raise TenantLinearError('İstinad edilən dialoq dəyişib.',409)
            cur.execute("UPDATE saas_chat_send_receipts SET state='accepted',message_id=%s,updated_at=now() WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid AND state IN ('sending','unknown')",(message_id,*item['key']))
        conn.commit()


def _send_status_ids(lead_id, request_id):
    lead_id = int(lead_id)
    if not 0 < lead_id < 2**63:
        raise ValueError('Invalid lead')
    return lead_id, str(uuid.UUID(str(request_id)))


def _saved_send_status(row):
    if not row:
        return {'state': 'unavailable'}
    route = row.get('route') or {}
    if (row['state'] == 'accepted' and route.get('quote_protocol') is True
            and route.get('provider_accepted') is not True):
        # Queue admission for legacy quotes does not establish provider acceptance.
        return {'state': 'unknown'}
    return {'state': row['state']}


def _read_send_row(cur, tenant, actor, lead_id, request_id):
    cur.execute("""SELECT state,route FROM saas_chat_send_receipts
      WHERE tenant_id=%s::uuid AND actor_id=%s AND lead_id=%s AND request_id=%s::uuid""",
      (tenant, actor, lead_id, request_id))
    return cur.fetchone()


def read_send_status(session, lead_id, request_id):
    """Read an exact, owned send receipt, without reserving or dispatching."""
    lead_id, request_id = _send_status_ids(lead_id, request_id)
    with _connect() as conn, conn.cursor() as cur:
        profile, _, _ = authority(cur, session, lead_id)
        return _saved_send_status(_read_send_row(cur, profile['tenant_id'], profile['telegram_id'],
                                                  lead_id, request_id))


def close_unsubmitted_send(session, lead_id, request_id):
    """Fence the exact missing request before allowing the browser to move on."""
    lead_id, request_id = _send_status_ids(lead_id, request_id)
    with _connect() as conn, conn.cursor() as cur:
        profile, _, _ = authority(cur, session, lead_id)
        tenant, actor = profile['tenant_id'], profile['telegram_id']
        # Reserve commits a receipt before any provider submission. Take its
        # dialogue lock and claim the same unique key so a delayed POST cannot
        # reserve it after we report the attempt closed.
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                    (f'chat-send:{tenant}:{lead_id}',))
        cur.execute("""INSERT INTO saas_chat_send_receipts
          (tenant_id,actor_id,request_id,lead_id,input_hash,state,route)
          VALUES(%s::uuid,%s,%s::uuid,%s,'closed-before-reservation','blocked',%s::jsonb)
          ON CONFLICT(tenant_id,actor_id,request_id) DO NOTHING RETURNING state,route""",
          (tenant, actor, request_id, lead_id, json.dumps({'closed_before_reservation': True})))
        row = cur.fetchone()
        if not row:
            row = _read_send_row(cur, tenant, actor, lead_id, request_id)
        if not row:
            raise TenantLinearError('Sorğu bu dialoqa aid deyil.', 409)
        return _saved_send_status(row)


def read_quoted_receipt(session,lead_id,request_id=None):
    """Read an existing own receipt only. No reservation or send transition."""
    from tenant_connect_transport import quoted_once_scope
    lead_id=int(lead_id)
    if not 0<lead_id<2**63:raise TenantLinearError('Sorğu düzgün deyil.',400)
    if request_id:request_id=str(uuid.UUID(str(request_id)))
    with _connect() as conn:
        with conn.cursor() as cur:
            profile,connection,integration=authority(cur,session,lead_id)
            if connection[0]!='connect' or not (integration.get('route',{}).get('native') or quoted_once_scope(profile['tenant_id'],connection[1])):
                raise TenantLinearError('İstinad vəziyyəti bu çat üçün əlçatan deyil.',404)
            cur.execute("""SELECT request_id::text,lead_id,state,message_id,route FROM saas_chat_send_receipts
              WHERE tenant_id=%s::uuid AND actor_id=%s AND lead_id=%s """+
              ("AND request_id=%s::uuid" if request_id else "AND route->>'quote_protocol'='true'")+" ORDER BY created_at DESC,request_id DESC LIMIT 1",
              (profile['tenant_id'],profile['telegram_id'],lead_id,*([request_id] if request_id else [])))
            row=cur.fetchone()
            if not row:raise TenantLinearError('Bu çatda əvvəlki istinad sorğusu tapılmadı.',404)
            route=row['route'] if isinstance(row['route'],dict) else {}
            if route.get('origin')!='connect':raise TenantLinearError('Sorğunun mənbəyi dəyişib.',409)
            if route.get('quote_channel_id') and [route['quote_channel_id'],route.get('quote_conversation_id')]!=connection[1:]:
                raise TenantLinearError('İstinad edilən dialoq dəyişib.',409)
            command={'lead_id':lead_id,'request_id':row['request_id'],**{key:route[key] for key in ('quote_message_id','quote_channel_id','quote_conversation_id') if key in route}}
            quote=quote_target(cur,profile['tenant_id'],command,connection) if command.get('quote_message_id') else None
            if quote and quote!=route.get('quoted_external_message_id'):raise TenantLinearError('İstinad edilən mesaj dəyişib.',409)
            return {'key':(profile['tenant_id'],profile['telegram_id'],row['request_id']),'command':command,'connection':connection,
                'quote':quote,'message_id':row['message_id'],'receipt_state':row['state'],'credentials':{**integration['route'],'tenant_id':profile['tenant_id'],**({'native_actor_id':profile['telegram_id']} if integration['route'].get('native') else {})}}


def dispatch_guarded(item, expected_credentials, callback, *args, group_voice=False, **kwargs):
    """Final authority and source locks span the single provider operation.

    Scope revocation, employee deactivation, department reassignment and source
    unbinding serialize against this boundary. An operation already accepted
    by the provider cannot be recalled; receipts retain that ordering.
    """
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    from tenant_scoped_access import scoped_access_enabled
    with _connect() as conn:
        with conn.cursor() as cur:
            from tenant_consultation_chat_media import authorize as case_authorize, guard as case_guard
            session={'tenant_id':item['key'][0],'telegram_id':item['key'][1]}
            a01_guard=item.get('a01_guard')
            case_binding=case_authorize(cur,session,item.get('command',{}))
            if item.get('command',{}).get('consultation_id'):
                cur.execute('SELECT route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid',item['key'])
                case_guard(cur,item,(cur.fetchone() or {}).get('route') or {})
            from tenant_dialog_rollout import guard
            rollout=guard(cur,item['key'][0])
            # Preserve the original unscoped legacy final-dispatch behavior,
            # but never outside the shared activation barrier.
            if a01_guard is None and not case_binding and not group_voice and not item.get('command',{}).get('support_ticket_id') and not rollout.enforced and not scoped_access_enabled() and item.get('connection',[None])[0]=='connect':
                from tenant_whatsapp_native_transport import guard_dispatch
                guard_dispatch(cur,item['key'][0],expected_credentials)
                dispatch_credentials={**expected_credentials,'_native_cursor':cur,'native_actor_id':item['key'][1]} if expected_credentials.get('native') else expected_credentials
                return callback(dispatch_credentials,*args,**kwargs)
            profile,connection,integration=authority(cur,session,item['command']['lead_id'],case_binding=case_binding)
            if a01_guard is not None and (connection!=item['connection'] or connection!=a01_guard(cur)):
                raise TenantLinearError('a01_reply_context_changed',409)
            _guard_support_reply(cur, profile, item['command'], connection)
            from tenant_dialog_rollout import guard
            rollout = guard(cur, profile['tenant_id'])
            generation = rollout.generation if rollout.enforced and connection[0]=='connect' else 0
            cur.execute('SELECT route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid',item['key'])
            saved = cur.fetchone() or {}
            if (saved.get('route') or {}).get('lifecycle_generation',0) != generation:
                raise TenantLinearError('Режим диалога изменился. Подготовьте новую отправку.',409)
            if connection!=item['connection']:
                raise TenantLinearError('Источник диалога изменился.',409)
            if connection[0]=='connect':
                current=integration['route']
                if (any(str(current.get(key))!=str(expected_credentials.get(key)) for key in ('channel_id','conversation_id','api_key'))
                        or current.get('native')!=expected_credentials.get('native')):
                    raise TenantLinearError('Источник диалога изменился.',409)
                if ((saved.get('route') or {}).get('group_participant_id') != current.get('group_participant_id')
                        or current.get('group_participant_id') != expected_credentials.get('group_participant_id')):
                    raise TenantLinearError('Участие в группе изменилось. Подготовьте новую отправку.',409)
            if connection[0]=='connect' and not separate_case_delivery(case_binding) and lifecycle_enabled(cur, profile['tenant_id']):
                from tenant_dialog_lifecycle import _row as lifecycle_row
                current_episode=lifecycle_row(cur,profile['tenant_id'],connection[1],connection[2])
                cur.execute('SELECT route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid',item['key'])
                receipt=cur.fetchone() or {}
                if (receipt.get('route') or {}).get('lifecycle_episode_id')!=str((current_episode or {}).get('id')):
                    raise TenantLinearError('Обращение изменилось. Подготовьте новую отправку.',409)
            dispatch_credentials={**expected_credentials,'_native_cursor':cur,'native_actor_id':item['key'][1]} if expected_credentials.get('native') else expected_credentials
            result=callback(dispatch_credentials,*args,**kwargs)
            if connection[0]=='connect' and not separate_case_delivery(case_binding):
                from tenant_dialog_lifecycle import record_dispatch
                record_dispatch(cur,profile['tenant_id'],connection[1],connection[2],item['command']['request_id'],result)
                if (current.get('group_participant_id') and isinstance(result,dict)
                        and result.get('provider_accepted') is not False):
                    from tenant_dialog_group_work import record_provider_id
                    record_provider_id(cur,profile['tenant_id'],item['command']['request_id'],result)
            return result
