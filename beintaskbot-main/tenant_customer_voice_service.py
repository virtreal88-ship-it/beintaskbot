"""Customer voice sends: scoped receipts, one provider submission, safe recovery."""
import asyncio
import base64
import hashlib
import json
import re
import uuid
from urllib.parse import urlencode

from tenant_chat_send_policy import command as text_command
from tenant_chat_send_store import dispatch_guarded, authority, finish, mark_sending, reserve
from tenant_connect_transport import ConnectPreflightError, _request
from tenant_customer_voice import VoiceError, native_opus, validate_recording
from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect, _json
from tenant_whatsapp_native_projection import GROUP

DIRECT = re.compile(r'[0-9]{5,22}@(s\.whatsapp\.net|lid)')
GROUP_SCOPE_FIELDS = {'expected_channel_id', 'expected_conversation_id'}


def prepare(data, mime, content):
    if (not isinstance(data, dict) or set(data) - {'consultation_id'} - GROUP_SCOPE_FIELDS
            != {'request_id', 'lead_id', 'expected_tenant_id', 'expected_user_id'}):
        raise TenantLinearError('Sorğu düzgün deyil.', 400)
    group_scope = {}
    if GROUP_SCOPE_FIELDS & data.keys():
        group = data.get('expected_conversation_id')
        if not isinstance(group, str) or not GROUP.fullmatch(group):
            raise TenantLinearError('WhatsApp qrupunun mənbəyi düzgün deyil.', 400)
        try:
            channel = str(uuid.UUID(str(data['expected_channel_id'])))
        except (KeyError, ValueError):
            raise TenantLinearError('WhatsApp qrupunun mənbəyi düzgün deyil.', 400) from None
        group_scope = {'expected_channel_id': channel, 'expected_conversation_id': group}
    try:
        content, extension, mime = validate_recording(content, mime)
    except ValueError:
        raise TenantLinearError('Səs faylı düzgün deyil və ya limitdən böyükdür.', 400) from None
    value = {**text_command({**data, 'text': 'voice'}), **group_scope}
    value['text'] = ''
    value['file'] = {'name': 'voice.' + extension, 'mime': mime, 'size': len(content),
                     'sha256': hashlib.sha256(content).hexdigest(), 'type': 'audio'}
    return value, content


def _checked_receipt(value, route, request_id):
    try:
        message_id = str(uuid.UUID(str(value['id'])))
        operation_id = str(uuid.UUID(str(value.get('operationId', value['id']))))
        request_id = str(uuid.UUID(str(request_id)))
    except (KeyError, TypeError, ValueError):
        raise ValueError('invalid receipt') from None
    if (value.get('channelId') != route['channel_id'] or value.get('conversationId') != route['conversation_id']
            or value.get('clientMessageId') != request_id or value.get('retrySafe') is not False
            or str(value.get('authorId')) != str(route.get('author_id'))
            or str(value.get('crmConversationId')) != str(route.get('crm_conversation_id'))
            or value.get('status') not in {'unknown', 'sent', 'delivered', 'read', 'failed'}):
        raise ValueError('receipt scope mismatch')
    status = value['status']
    provider_id = value.get('externalMessageId')
    accepted = value.get('providerAccepted') is True and isinstance(provider_id, str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{5,200}', provider_id))
    if not accepted:
        return {'state': 'unknown', 'delivery_state': 'unknown', 'provider_accepted': False,
                'delivered': False, 'retry_safe': False, 'message_id': message_id,'operation_id':operation_id}
    if status in {'delivered', 'read'} and value.get('delivered') is not True:
        status = 'sent'
    if status not in {'sent', 'delivered', 'read', 'failed'}:
        raise ValueError('invalid accepted receipt')
    group_sender = {}
    if GROUP.fullmatch(route['conversation_id']):
        account = _native_account(route)
        if not account or value.get('participantJid') != account:
            raise ValueError('receipt sender mismatch')
        group_sender = {'participant_jid': account}
    return {'state': 'accepted', 'delivery_state': status, 'provider_accepted': True,
            'delivered': status in {'delivered', 'read'}, 'retry_safe': False,
            'message_id': message_id, 'operation_id':operation_id,'provider_message_id': provider_id, **group_sender}


def _connect_receipt(route, request_id):
    if route.get('native'):
        from tenant_whatsapp_native_transport import lookup
        value = lookup(route, request_id)
        if GROUP.fullmatch(route['conversation_id']):
            # The operation journal is read from this exact bound account.
            value['participantJid'] = _native_account(route)
        return _checked_receipt(value, route, request_id)
    value = _request(route['api_key'], 'GET', '/v1/channels/' + route['channel_id'] + '/customer-voice/requests/' + request_id + '?' +
                     urlencode({'conversationId': route['conversation_id']}))
    return _checked_receipt(value, route, request_id)


def _delivery_audio(route, mime, content):
    """Finish local encoding before the final authorization and provider step."""
    if not route.get('native'):
        return mime, content
    try:
        return 'audio/ogg', native_opus(content, mime)
    except VoiceError:
        raise TenantLinearError('Səs göndərilmədi: yazını hazırlamaq mümkün olmadı.', 422) from None


def _submit(route, request_id, mime, content):
    if route.get('native'):
        from tenant_whatsapp_native_transport import media_receipt
        return _checked_receipt(media_receipt(route,request_id,
            kind='voice',mime=mime,content=content),route,request_id)
    value = _request(route['api_key'], 'POST', '/v1/channels/' + route['channel_id'] + '/customer-voice',
                     {'conversationId': route['conversation_id'], 'clientMessageId': request_id,
                      'authorId': str(route['author_id']), 'crmConversationId': str(route['crm_conversation_id']),
                      'mime': mime, 'audioBase64': base64.b64encode(content).decode('ascii')},
                     safe_preflight_codes=('voice_manual_mode_unavailable',))
    return _checked_receipt(value, route, request_id)


def _native_account(route):
    return (route.get('native') or {}).get('scope', {}).get('account')


def _voice_supported(connection, integration):
    if connection[0] != 'connect':
        return False
    route = integration.get('route', {})
    return bool(DIRECT.fullmatch(connection[2]) or (
        GROUP.fullmatch(connection[2]) and _native_account(route)))


def _require_voice_route(connection, integration, command):
    if not _voice_supported(connection, integration):
        raise TenantLinearError('Bu dialoqda səs göndərilməsi əlçatan deyil.', 403)
    expected = command.get('expected_conversation_id')
    if (expected is not None or GROUP.fullmatch(connection[2])) and connection[1:] != [
            command.get('expected_channel_id'), expected]:
        raise TenantLinearError('WhatsApp qrupunun seçilmiş mənbəyi dəyişib.', 409)


def own_receipt(session, lead_id, request_id, *, native_receipt_guard=None):
    try:
        lead_id = int(lead_id)
        request_id = str(uuid.UUID(str(request_id)))
        if not 0 < lead_id < 2**63:
            raise ValueError()
    except (ValueError, TypeError):
        raise TenantLinearError('Sorğu düzgün deyil.', 400) from None
    with _connect() as conn:
        from tenant_customer_voice_manual_schema import ensure_schema as ensure_manual_schema
        ensure_manual_schema(conn)
        with conn.cursor() as cur:
            # Case/source locks precede target-dialog locks, matching dispatch.
            cur.execute('SELECT route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid AND lead_id=%s',(session['tenant_id'],session['telegram_id'],request_id,lead_id))
            prior=(cur.fetchone() or {}).get('route') or {}
            from tenant_consultation_chat_media import receipt_authority
            (profile,connection,integration),_,_=receipt_authority(cur,session,lead_id,request_id,prior)
            cur.execute('''SELECT state,message_id,route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid
              AND actor_id=%s AND lead_id=%s AND request_id=%s::uuid''',
                        (profile['tenant_id'], profile['telegram_id'], lead_id, request_id))
            row = cur.fetchone()
            if not row:
                raise TenantLinearError('Səs sorğusu tapılmadı.', 404)
            route = row.get('route') if isinstance(row.get('route'), dict) else {}
            if bool(route.get('a01_media_context')) != bool(native_receipt_guard):
                raise TenantLinearError('Media receipt unavailable',404)
            if native_receipt_guard is not None:
                native_receipt_guard(cur, connection, route['a01_media_context'])
                if row['state'] == 'blocked':
                    raise TenantLinearError('Upload was not submitted',409)
            if route.get('consultation_id'):
                from tenant_consultation_chat_media import authorize as case_authorize
                case_authorize(cur,session,{'consultation_id':route['consultation_id'],'lead_id':lead_id},sending=False)
            if (connection[0] != 'connect' or route.get('voice_protocol') is not True
                    or [route.get('channel_id'), route.get('conversation_id')] != connection[1:]):
                raise TenantLinearError('Səs sorğusunun dialoqu dəyişib.', 409)
            if GROUP.fullmatch(connection[2]) and (
                    not route.get('group_account_jid') or route['group_account_jid'] != _native_account(integration['route'])):
                raise TenantLinearError('Səs sorğusunun WhatsApp nömrəsi dəyişib.', 409)
            cur.execute('''SELECT outcome,recorded_at FROM saas_customer_voice_manual_checks WHERE tenant_id=%s::uuid
              AND actor_id=%s AND request_id=%s::uuid AND lead_id=%s''',
                        (profile['tenant_id'],profile['telegram_id'],request_id,lead_id))
            manual=cur.fetchone()
            return {'key': (profile['tenant_id'], int(profile['telegram_id']), request_id), 'lead_id': lead_id,
                    'connection': connection,
                    'credentials': {**integration['route'],'author_id':int(profile['telegram_id']),'crm_conversation_id':lead_id},
                    'receipt_state': row['state'],
                    **({'a01_receipt_guard':native_receipt_guard} if native_receipt_guard else {}),
                    'metadata':route,
                    'manual_confirmation': ({'outcome':manual['outcome'],'recorded_at':manual['recorded_at'].isoformat()} if manual else None)}


def can_send(session, lead_id, consultation_id=None):
    try:
        lead_id = int(lead_id)
        if not 0 < lead_id < 2**63:
            raise ValueError()
    except (ValueError, TypeError):
        raise TenantLinearError('Sorğu düzgün deyil.', 400) from None
    with _connect() as conn:
        with conn.cursor() as cur:
            from tenant_consultation_chat_media import authority_for_case
            _,connection,integration=authority_for_case(cur,session,lead_id,consultation_id)
            return _voice_supported(connection, integration)


def record_acceptance(session, item, receipt):
    """Recheck current access and atomically reconcile the local history row."""
    if receipt.get('provider_accepted') is not True:
        raise ValueError('provider acceptance required')
    from tenant_ai_agents_schema import ensure_schema as ensure_ai_schema
    from tenant_ai_dialog_scope import lock_dialog
    from tenant_chat_send_schema import ensure_schema
    from tenant_connect_transport import _schema as ensure_connect_schema
    from tenant_ai_agent_connect import mark_operator_reply
    tenant, actor, request_id = item['key']
    with _connect() as conn:
        ensure_ai_schema(conn); ensure_schema(conn); ensure_connect_schema(conn)
        conn.commit()
        with conn.cursor() as cur:
            from tenant_consultation_chat_media import receipt_authority
            binding=item.get('metadata') or item.get('command') or {}
            (profile,connection,integration),episode_bound,separate=receipt_authority(cur,session,item['lead_id'],request_id,binding)
            if connection != item['connection'] or connection[0] != 'connect':
                raise TenantLinearError('Dialoqa giriş dəyişib.', 409)
            guard = item.get('a01_receipt_guard')
            if guard is not None:
                context = (item.get('metadata') or {}).get('a01_media_context') or item['command']['a01_media_context']
                guard(cur, connection, context)
            lock_dialog(cur, tenant, 'connect', connection[1], connection[2])
            native=bool(integration.get('route',{}).get('native'))
            if native:
                from tenant_whatsapp_native_status import lock as status_lock
                status_lock(cur,tenant,connection[1],receipt['provider_message_id'])
            if episode_bound:
                from tenant_dialog_lifecycle import record_reconciled_dispatch
                record_reconciled_dispatch(cur,tenant,actor,item['lead_id'],request_id,connection[1],connection[2],receipt)
            cur.execute('''SELECT state,route,message_id FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s
              AND request_id=%s::uuid AND lead_id=%s FOR UPDATE''', (tenant, actor, request_id, item['lead_id']))
            saved = cur.fetchone()
            route = (saved or {}).get('route') or {}
            if (not saved or saved['state'] not in {'sending', 'unknown', 'accepted'} or route.get('voice_protocol') is not True
                    or [route.get('channel_id'), route.get('conversation_id')] != connection[1:]
                    or (saved['state'] == 'accepted' and saved.get('message_id') != receipt['message_id'])):
                raise TenantLinearError('Səs sorğusunun mənbəyi dəyişib.', 409)
            external = 'connect:' + receipt['message_id']
            cur.execute('''SELECT id,kommo_lead_id,channel,direction,raw FROM saas_crm_messages
              WHERE tenant_id=%s::uuid AND external_id=%s FOR UPDATE''', (tenant, external))
            existing = cur.fetchone()
            raw = (existing or {}).get('raw') or {}
            if existing and (existing['kommo_lead_id'] != item['lead_id'] or existing['channel'] != 'connect:' + connection[1]
                             or existing['direction'] != 'outgoing' or not isinstance(raw, dict)
                             or raw.get('externalMessageId') != receipt['provider_message_id']):
                raise TenantLinearError('Səs tarixçəsinin mənbəyi təsdiqlənmədi.', 409)
            already = bool(existing and raw.get('voice_receipt_request_id') == request_id)
            # An early webhook row can carry a generic or unrelated status.
            # Only this flow's already-confirmed receipt can preserve it.
            previous = raw.get('status') if already else None
            ranks = {'unknown': 0, 'pending': 0, 'sent': 1, 'failed': 2, 'delivered': 3, 'read': 4}
            status = receipt['delivery_state']
            if ranks.get(previous, 0) > ranks.get(status, 0):
                status = previous
            facts = {'source': 'connect', 'id': receipt['message_id'],
                     'externalMessageId': receipt['provider_message_id'],
                     'originClientMessageId': request_id, 'verified_employee_id': actor,
                     'voice_receipt_request_id': request_id, 'fromMe': True, 'status': status}
            # Older Connect versions return the exact message ID but have no
            # separate operation journal ID. Preserve compatibility without
            # inventing an operation ID for those receipts.
            operation_id=receipt.get('operation_id')
            if isinstance(operation_id,str):
                try:facts['connect_operation_id']=str(uuid.UUID(operation_id))
                except ValueError:pass
            if native:facts.update(channelId=connection[1],conversationId=connection[2])
            if GROUP.fullmatch(connection[2]):
                account = route.get('group_account_jid')
                if not account or receipt.get('participant_jid') != account:
                    raise TenantLinearError('Səsin WhatsApp hesabı təsdiqlənmədi.', 409)
                from tenant_connect_transport import _keep_verified_group_participant
                facts.update(participantJid=account, _crm_native_send_receipt=True)
                # The other source can observe only a LID. Reuse the verified
                # account pair of this dispatch's participant for this event.
                lid = ''
                if route.get('group_participant_id'):
                    cur.execute("""SELECT account_lid FROM saas_dialog_group_participants
                  WHERE tenant_id=%s::uuid AND id=%s::uuid AND episode_id=%s::uuid AND actor_id=%s
                    AND channel_id=%s::uuid AND conversation_id=%s AND account_jid=%s""",
                      (tenant, route['group_participant_id'], route.get('lifecycle_episode_id'),
                       actor, connection[1], connection[2], account))
                    lid = (cur.fetchone() or {}).get('account_lid') or ''
                if re.fullmatch(r'[0-9]{5,22}@lid', lid):
                    pair = {'lid': lid, 'jid': account}
                    if raw.get('participantIdentity') in (None, pair):
                        facts['participantIdentity'] = pair
                facts = _keep_verified_group_participant(raw, facts)
            author = str(profile.get('display_name') or 'Operator')[:120]
            if existing:
                cur.execute('''UPDATE saas_crm_messages SET author_name=%s,message_type='audio',raw=COALESCE(raw,'{}'::jsonb)||%s::jsonb
                  WHERE tenant_id=%s::uuid AND id=%s::uuid''', (author, _json(facts), tenant, str(existing['id'])))
            else:
                cur.execute('''INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,direction,channel,author_name,body,message_type,media_url,happened_at,raw)
                  VALUES(%s,%s::uuid,%s,%s,'outgoing',%s,%s,'','audio','',now(),%s::jsonb)''',
                            (uuid.uuid4(), tenant, item['lead_id'], external, 'connect:' + connection[1], author, _json(facts)))
            if native:
                from tenant_whatsapp_native_status import reconcile
                reconcile(cur,tenant,connection[1],receipt['provider_message_id'])
            if episode_bound:
                from tenant_dialog_lifecycle import record_message
                cur.execute('SELECT id FROM saas_crm_messages WHERE tenant_id=%s::uuid AND external_id=%s AND channel=%s AND kommo_lead_id=%s',(tenant,external,'connect:'+connection[1],item['lead_id']))
                membership_row=cur.fetchone()
                if membership_row:record_message(cur,tenant,connection[1],connection[2],str(membership_row['id']))
            if not already and not separate:
                mark_operator_reply(tenant, item['lead_id'], connection[1], connection[2], connection=conn, actor=actor)
            if saved['state'] != 'accepted':
                cur.execute('''INSERT INTO saas_tenant_audit_events(id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                  VALUES(%s,%s::uuid,%s,'chat_message_accepted','lead',%s,%s::jsonb)''',
                            (uuid.uuid4(),tenant,actor,str(item['lead_id']),_json({'message_id':receipt['message_id'],'type':'audio'})))
            from tenant_consultation_chat_media import reconcile as reconcile_case_media
            reconcile_case_media(cur,tenant,actor,request_id,route,receipt)
            cur.execute('''UPDATE saas_chat_send_receipts SET state='accepted',message_id=%s,updated_at=now()
              WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''', (receipt['message_id'], tenant, actor, request_id))
        conn.commit()


async def run(session, command, content, logger, *, native_guard=None, native_receipt_guard=None):
    options = {'native_guard':native_guard} if native_guard else {}
    item = await asyncio.to_thread(reserve, session, command, validate_route=_require_voice_route, **options)
    receipt_options = {'native_receipt_guard':native_receipt_guard} if native_receipt_guard else {}
    if 'cached_result' in item:
        return await check(session, command['lead_id'], command['request_id'], **receipt_options)
    a01_receipt_metadata = {}
    if native_guard is not None:
        item.update(a01_guard=native_guard,a01_receipt_guard=native_receipt_guard)
        a01_receipt_metadata['a01_media_context'] = command['a01_media_context']
    started = False

    def submit(credentials, request_id, mime, audio):
        nonlocal started
        _require_voice_route(item['connection'], {'route': credentials}, command)
        started = True
        try:
            return _submit(credentials, request_id, mime, audio)
        except TenantLinearError as error:
            if getattr(error, 'delivery_phase', None) == 'not_sent':
                started = False
            raise

    try:
        channel, conversation = item['connection'][1:]
        _, route = await asyncio.to_thread(mark_sending, item, {'origin':'connect','voice_protocol':True,
                                                               'channel_id':channel,'conversation_id':conversation,
                                                               **a01_receipt_metadata})
        route = {**route, 'author_id':item['key'][1], 'crm_conversation_id':command['lead_id']}
        mime, audio = await asyncio.to_thread(_delivery_audio, route, command['file']['mime'], content)
        receipt = await asyncio.to_thread(dispatch_guarded, item, route, submit, command['request_id'], mime, audio,
                                         group_voice=bool(GROUP.fullmatch(conversation)))
        if receipt['provider_accepted']:
            await asyncio.to_thread(record_acceptance, session, {**item, 'lead_id': command['lead_id']}, receipt)
        else:
            await asyncio.to_thread(finish, item, 'unknown')
        return receipt
    except Exception as error:
        if isinstance(error, ConnectPreflightError):
            # These two Connect codes are emitted only before the provider is
            # called. Restore this exact local draft so the employee can retry
            # after the per-dialog gate is resolved without risking a duplicate.
            await asyncio.to_thread(finish, item, 'blocked')
            result=TenantLinearError('Səs göndərilmədi: təhlükəsiz əlaqə təsdiqlənməyib.',409)
            result.keep_request=False
            result.error_code=error.code
            raise result from None
        try:
            await asyncio.to_thread(finish, item, 'unknown' if started else 'blocked')
        except Exception:
            logger.error('Customer voice receipt persistence unavailable')
        if isinstance(error, TenantLinearError) and not started:
            error.keep_request = False
            error.delivery_phase = 'not_sent'
            raise
        result = TenantLinearError('Göndərmə nəticəsi məlum deyil. Təkrar göndərməyin; vəziyyəti yoxlayın.' if started
                                   else 'Səs göndərilmədi. Dialoq icazəsini yoxlayın.', 503)
        result.keep_request = started
        result.delivery_phase = 'unknown' if started else 'not_sent'
        raise result from None


async def check(session, lead_id, request_id, *, native_receipt_guard=None):
    options = {'native_receipt_guard':native_receipt_guard} if native_receipt_guard else {}
    item = await asyncio.to_thread(own_receipt, session, lead_id, request_id, **options)
    receipt = await asyncio.to_thread(_connect_receipt, item['credentials'], item['key'][2])
    if native_receipt_guard is not None:
        current = await asyncio.to_thread(own_receipt, session, lead_id, request_id, **options)
        if current['connection'] != item['connection'] or current['credentials'] != item['credentials']:
            raise TenantLinearError('Media receipt scope changed',409)
    if receipt['provider_accepted']:
        await asyncio.to_thread(record_acceptance, session, item, receipt)
    else:
        fresh = await asyncio.to_thread(own_receipt, session, lead_id, request_id, **options)
        if fresh['connection'] != item['connection']:
            raise TenantLinearError('Dialoqa giriş dəyişib.', 409)
    return {**receipt,'manual_confirmation':item['manual_confirmation']}


def record_manual_confirmation(session, lead_id, request_id, outcome):
    """Store the employee's observation separately; never rewrite provider status."""
    if not isinstance(outcome,str) or outcome not in {'seen','not_seen','unsure'}:
        raise TenantLinearError('Yoxlama nəticəsi düzgün deyil.',400)
    item=own_receipt(session,lead_id,request_id)
    if item['receipt_state']!='unknown':
        raise TenantLinearError('Yalnız nəticəsi qeyri-müəyyən göndəriş yoxlanıla bilər.',409)
    tenant,actor,request=item['key']
    with _connect() as conn:
        from tenant_customer_voice_manual_schema import ensure_schema as ensure_manual_schema
        ensure_manual_schema(conn)
        with conn.cursor() as cur:
            profile,connection,_=authority(cur,session,item['lead_id'])
            if profile['tenant_id']!=tenant or int(profile['telegram_id'])!=actor or connection!=item['connection']:
                raise TenantLinearError('Dialoqa giriş dəyişib.',409)
            cur.execute('''SELECT state,route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s
              AND lead_id=%s AND request_id=%s::uuid FOR UPDATE''',(tenant,actor,item['lead_id'],request))
            saved=cur.fetchone();route=(saved or {}).get('route') or {}
            if (not saved or saved['state']!='unknown' or route.get('voice_protocol') is not True
                    or [route.get('channel_id'),route.get('conversation_id')]!=connection[1:]):
                raise TenantLinearError('Göndərişin vəziyyəti dəyişib.',409)
            cur.execute('''INSERT INTO saas_customer_voice_manual_checks(tenant_id,actor_id,request_id,lead_id,outcome)
              VALUES(%s::uuid,%s,%s::uuid,%s,%s) ON CONFLICT(tenant_id,actor_id,request_id)
              DO UPDATE SET lead_id=EXCLUDED.lead_id,outcome=EXCLUDED.outcome,recorded_at=now()
              RETURNING outcome,recorded_at''',(tenant,actor,request,item['lead_id'],outcome))
            row=cur.fetchone()
        conn.commit()
    return {'manual_confirmation':{'outcome':row['outcome'],'recorded_at':row['recorded_at'].isoformat()},
            'provider_state':'unknown'}


def visible_receipt(session, lead_id, row_id):
    """Allow an authorised dialog viewer to check an already-accepted voice row."""
    try:
        lead_id = int(lead_id); row_id = str(uuid.UUID(str(row_id)))
        if not 0 < lead_id < 2**63: raise ValueError()
    except (ValueError, TypeError):
        raise TenantLinearError('Sorğu düzgün deyil.', 400) from None
    with _connect() as conn:
        with conn.cursor() as cur:
            profile, connection, integration = authority(cur, session, lead_id)
            if connection[0] != 'connect': raise TenantLinearError('Səs vəziyyəti əlçatan deyil.', 404)
            cur.execute('''SELECT external_id,raw FROM saas_crm_messages WHERE tenant_id=%s::uuid AND id=%s::uuid
              AND kommo_lead_id=%s AND channel=%s AND direction='outgoing' AND message_type='audio' ''',
                        (profile['tenant_id'],row_id,lead_id,'connect:'+connection[1]))
            row=cur.fetchone(); raw=(row or {}).get('raw') or {}
            try:
                request_id=str(uuid.UUID(str(raw['voice_receipt_request_id'])))
                sender=int(raw['verified_employee_id'])
                message_id=str(uuid.UUID(str(row['external_id']).removeprefix('connect:')))
                provider_id=raw['externalMessageId']
            except (ValueError,TypeError,KeyError):
                raise TenantLinearError('Səs vəziyyəti əlçatan deyil.', 404) from None
            if row['external_id']!='connect:'+message_id or not isinstance(provider_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{5,200}',provider_id):
                raise TenantLinearError('Səs vəziyyəti əlçatan deyil.', 404)
            cur.execute('''SELECT route FROM saas_chat_send_receipts WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid
              AND lead_id=%s AND state='accepted' AND message_id=%s''', (profile['tenant_id'],sender,request_id,lead_id,message_id))
            saved=cur.fetchone(); route=(saved or {}).get('route') or {}
            if (not saved or route.get('voice_protocol') is not True or
                    [route.get('channel_id'),route.get('conversation_id')]!=connection[1:]):
                raise TenantLinearError('Səs vəziyyəti əlçatan deyil.', 404)
            return {'tenant':profile['tenant_id'],'lead_id':lead_id,'row_id':row_id,'request_id':request_id,
                    'message_id':message_id,'provider_id':provider_id,'connection':connection,
                    'credentials':{**integration['route'],'author_id':sender,'crm_conversation_id':lead_id}}


def save_visible_status(session, item, receipt):
    """Refresh only a previously verified row; never replay an employee handoff."""
    if (receipt.get('provider_accepted') is not True or receipt.get('message_id') != item['message_id'] or
            receipt.get('provider_message_id') != item['provider_id']):
        raise TenantLinearError('Səs vəziyyəti təsdiqlənmədi.', 409)
    fresh=visible_receipt(session,item['lead_id'],item['row_id'])
    if any(fresh[key]!=item[key] for key in ('tenant','connection','request_id','message_id','provider_id')):
        raise TenantLinearError('Dialoqa giriş dəyişib.', 409)
    with _connect() as conn:
        with conn.cursor() as cur:
            profile, connection, _=authority(cur,session,item['lead_id'])
            if profile['tenant_id']!=item['tenant'] or connection!=item['connection']:
                raise TenantLinearError('Dialoqa giriş dəyişib.', 409)
            cur.execute('''SELECT raw FROM saas_crm_messages WHERE tenant_id=%s::uuid AND id=%s::uuid
              AND kommo_lead_id=%s AND channel=%s AND direction='outgoing' FOR UPDATE''',
                        (item['tenant'],item['row_id'],item['lead_id'],'connect:'+connection[1]))
            row=cur.fetchone(); raw=(row or {}).get('raw') or {}
            if (not isinstance(raw,dict) or raw.get('voice_receipt_request_id')!=item['request_id'] or
                    raw.get('externalMessageId')!=item['provider_id']):
                raise TenantLinearError('Səs vəziyyəti dəyişib.', 409)
            ranks={'unknown':0,'pending':0,'sent':1,'failed':2,'delivered':3,'read':4}
            status=receipt['delivery_state']; old=raw.get('status')
            if ranks.get(old,0)>ranks.get(status,0):status=old
            cur.execute("UPDATE saas_crm_messages SET raw=COALESCE(raw,'{}'::jsonb)||%s::jsonb WHERE tenant_id=%s::uuid AND id=%s::uuid",
                        (_json({'status':status}),item['tenant'],item['row_id']))
        conn.commit()
    return status


async def check_visible(session, lead_id, row_id):
    item=await asyncio.to_thread(visible_receipt,session,lead_id,row_id)
    receipt=await asyncio.to_thread(_connect_receipt,item['credentials'],item['request_id'])
    status=await asyncio.to_thread(save_visible_status,session,item,receipt)
    return {'delivery_state':status}
