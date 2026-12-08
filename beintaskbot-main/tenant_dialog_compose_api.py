"""Source-scoped creation and first send for a new direct WhatsApp chat.

The endpoint only creates a route after an exact tenant/channel/phone lookup.
An existing route is returned for opening in the ordinary dialog; the caller
must not send the composed text from the new-chat form in that case.
"""
import asyncio
import json
import re
import uuid

from aiohttp import web
from worker_crm_capacity import session_io

from tenant_ai_agents_api import _expected
from tenant_chat_send_policy import command as send_command, fingerprint
from tenant_chat_send_service import run as send_run
from tenant_dialog_access import require_source
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access
from tenant_platform import _connect
from tenant_request_origin import require_json_post


def normalize_international_number(value):
    """Accept explicit international E.164 only; never infer a country code."""
    if not isinstance(value, str):
        raise TenantLinearError('Введите номер в международном формате, например +994501234567.')
    number=value.strip()
    if not re.fullmatch(r'\+[1-9][0-9]{5,14}',number):
        raise TenantLinearError('Введите номер в международном формате: знак + и от 6 до 15 цифр.')
    return number[1:]


def _channel_options(profile):
    from tenant_connect_transport import _schema
    with _connect() as conn:
        _schema(conn)
        with conn.cursor() as cur:
            tenant,actor,policy=access(cur,profile,'dialogs',action='update')
            cur.execute("SELECT to_regclass('saas_dialog_source_members') AS source_members")
            has_binding_table = bool((cur.fetchone() or {}).get('source_members'))
            ownership = """EXISTS (SELECT 1 FROM saas_dialog_source_members m WHERE m.tenant_id=ch.tenant_id
                AND m.provider='connect' AND m.source_id=ch.connect_channel_id AND m.employee_id=%s)""" if has_binding_table else 'FALSE'
            cur.execute('''SELECT ch.connect_channel_id::text AS channel_id,ch.name,
              ''' + ownership + ''' AS owned_by_me FROM saas_connect_channels ch JOIN saas_tenants t ON t.id=ch.tenant_id AND t.status='active'
              JOIN saas_tenant_integrations i ON i.tenant_id=t.id AND i.provider='connect' AND i.status='connected'
              WHERE ch.tenant_id=%s::uuid AND ch.active AND ch.status NOT IN ('disabled','error')
              ORDER BY ch.name,ch.connect_channel_id''',((actor,tenant) if has_binding_table else (tenant,)))
            result=[]
            for row in cur.fetchall():
                try:
                    require_source(cur,tenant,policy,'connect',row['channel_id'],'update')
                except TenantLinearError:
                    continue
                result.append({'channel_id':row['channel_id'],'name':row['name'] or 'WhatsApp','owned_by_me':bool(row['owned_by_me'])})
            return {'sources':result,'deal_context':True}


def _validate_payload(profile,payload):
    if not isinstance(payload,dict):
        raise TenantLinearError('Некорректный запрос.',400)
    _expected(payload,profile)
    try:
        channel=str(uuid.UUID(str(payload.get('channel_id') or '')))
        request_id=str(uuid.UUID(str(payload.get('request_id') or '')))
        case_ticket_id=str(uuid.UUID(str(payload['case_ticket_id']))) if payload.get('case_ticket_id') else None
        task_source=payload.get('task_source')
        task_ref=str(payload.get('task_id') or '')
        if task_source=='kommo':
            if not re.fullmatch(r'[1-9][0-9]{0,18}',task_ref) or int(task_ref)>=2**63:
                raise ValueError()
            task_id=None
        elif task_source is None:
            task_id=str(uuid.UUID(task_ref)) if task_ref else None
        else:
            raise ValueError()
    except (TypeError,ValueError):
        raise TenantLinearError('Выберите WhatsApp-источник и повторите отправку.',400) from None
    deal_source=payload.get('deal_source')
    deal_id=str(payload.get('deal_id') or '')
    deal_scope={}
    if deal_source is not None or deal_id:
        try:
            if deal_source=='native':
                deal_id=str(uuid.UUID(deal_id))
            elif deal_source!='kommo' or not re.fullmatch(r'[1-9][0-9]{0,18}',deal_id) or int(deal_id)>=2**63:
                raise ValueError()
        except ValueError:
            raise TenantLinearError('Invalid deal.',400) from None
        deal_scope={'deal_source':deal_source,'deal_id':deal_id}
    if sum(map(bool,(case_ticket_id,task_id,deal_scope,task_source)))>1:
        raise TenantLinearError('Некорректный запрос.',400)
    phone=normalize_international_number(payload.get('phone'))
    text=payload.get('text')
    if not isinstance(text,str) or not text.strip() or len(text.strip())>8000:
        raise TenantLinearError('Введите сообщение длиной до 8000 символов.',400)
    return {'channel_id':channel,'request_id':request_id,'phone':phone,'text':text.strip(),**({'case_ticket_id':case_ticket_id} if case_ticket_id else {'task_id':task_id} if task_id else {}),**deal_scope,**({'task_source':'kommo','task_ref':task_ref} if task_source else {})}


def _validate_case_phone(cur,profile,ticket_id,phone,channel_id):
    from tenant_support_reply import (assignee_case_phone,require_dialog_view,require_route,
                                      verified_case_phone)

    route=require_route(cur,profile,ticket_id)
    try:
        tenant=require_dialog_view(cur,profile,route)
    except TenantLinearError as error:
        if error.status not in (403,404):
            raise
        verified=assignee_case_phone(cur,profile,ticket_id,route,sending_channel=channel_id)
    else:
        verified=verified_case_phone(cur,tenant,route)
    if verified!='+'+phone:
        raise TenantLinearError('Номер клиента не подтверждён для этого обращения.',409)


def _validate_task_phone(cur,profile,task_id,phone):
    from tenant_native_task_links import task_for_read
    from tenant_crm_native_access import scoped_sql
    current,task=task_for_read(cur,profile,task_id)
    predicate,args=scoped_sql(current,'customers','view','c')
    cur.execute(f'''SELECT c.phone FROM saas_crm_native_tasks t
        JOIN saas_crm_native_contacts c ON c.id=t.contact_id AND c.tenant_id=t.tenant_id
        WHERE t.tenant_id=%s::uuid AND t.id=%s::uuid AND c.id=%s::uuid
          AND t.archived_at IS NULL AND c.archived_at IS NULL AND ({predicate})
        FOR SHARE OF t,c''',[current['tenant_id'],task_id,task.get('contact_id'),*args])
    row=cur.fetchone()
    verified=re.sub(r'[\s().-]','','' if not row else str(row.get('phone') or ''))
    if verified!='+'+phone:
        raise TenantLinearError('Номер клиента не подтверждён для этой задачи.',409)
    return str(task['contact_id'])


def deal_contact(cur, profile, source, deal_id, *, update=False):
    """Use the deal's current CRM contact, never an inferred phone match."""
    from tenant_crm_native_access import CRMAccessError, scoped_sql
    from tenant_deal_feed_tasks import kommo_target
    from tenant_deal_dialog_candidates import allowed_kommo
    from tenant_policy import TenantPolicy
    tenant=profile['tenant_id']
    binding=None
    if source=='kommo_task':
        from tenant_task_flow import TaskFlowError, _rows
        from tenant_task_customer import _kommo_link_task
        from tenant_crm_relation_identity import lock_read_binding
        if not TenantPolicy(profile).allows('tasks'):
            return None
        try:
            if update:
                binding,task=_kommo_link_task(cur,profile,deal_id)
            else:
                binding=lock_read_binding(cur,tenant)
                rows=_rows(cur,profile,'kommo',task_id=deal_id) if binding else []
                task=rows[0] if rows and rows[0].get('source_revision') else {}
        except TaskFlowError:
            return None
        contact=task.get('contact_card_id')
    elif source=='native':
        view, view_args=scoped_sql(profile,'deals','view','d')
        edit, edit_args=scoped_sql(profile,'deals','update','d') if update else ('TRUE',[])
        cur.execute(f"""SELECT d.contact_id FROM saas_crm_native_deals d
          WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL
          AND ({view}) AND ({edit})""" + (' FOR SHARE OF d' if update else ''),
          (tenant,deal_id,*view_args,*edit_args))
        contact=(cur.fetchone() or {}).get('contact_id')
    else:
        try:
            binding,deal,fields=kommo_target(cur,profile,deal_id)
        except CRMAccessError:
            return None
        if update and not allowed_kommo(TenantPolicy(profile),deal,update=True):
            return None
        contact=fields.get('contact_id')
    return _contact_target(cur, profile, contact, binding, update=update)


def _contact_target(cur, profile, contact, binding, *, update=False):
    from tenant_crm_native_access import scoped_sql
    tenant = profile['tenant_id']
    if not contact:
        return None
    predicate,args=scoped_sql(profile,'customers','view','c')
    cur.execute(f"""SELECT c.phone FROM saas_crm_native_contacts c
           WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL AND ({predicate})"""
           + (' FOR SHARE OF c' if update else ''),(tenant,contact,*args))
    row=cur.fetchone()
    phone=re.sub(r'[\s().-]','','' if not row else str(row.get('phone') or ''))
    if not re.fullmatch(r'\+[1-9][0-9]{5,14}',phone):
        return None
    return (str(contact),phone[1:],str(binding.account_id) if binding else '',
            str(binding.connection_generation) if binding else '')


def _link_deal_dialog(cur, tenant, payload, target, route):
    if not target:
        return
    contact,phone,account,generation=target
    cur.execute("""INSERT INTO saas_crm_composed_deal_routes
       (tenant_id,deal_source,deal_id,account_id,generation,contact_id,phone,channel_id,conversation_id,lead_id)
       VALUES (%s::uuid,%s,%s,%s,%s,%s::uuid,%s,%s::uuid,%s,%s)
       ON CONFLICT (tenant_id,deal_source,deal_id,account_id,generation,channel_id,conversation_id)
       DO UPDATE SET contact_id=excluded.contact_id,phone=excluded.phone,lead_id=excluded.lead_id""",
       (tenant,payload['deal_source'],payload['deal_id'],account,generation,contact,phone,
        route['channel_id'],route['conversation_id'],route['lead_id']))


def _link_task_dialog(cur, tenant, payload, contact_id, route):
    if not contact_id:
        return
    cur.execute("""INSERT INTO saas_native_task_dialog_routes
        (tenant_id,task_id,contact_id,phone,channel_id,conversation_id,lead_id)
        VALUES (%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s,%s)
        ON CONFLICT DO NOTHING""",
        (tenant,payload['task_id'],contact_id,payload['phone'],route['channel_id'],
         route['conversation_id'],route['lead_id']))


def _link_case_dialog(cur,profile,ticket_id,channel_id,conversation_id):
    cur.execute('''INSERT INTO saas_support_ticket_dialog_routes
      (tenant_id,ticket_id,channel_id,conversation_id,linked_by)
      VALUES(%s::uuid,%s::uuid,%s::uuid,%s,%s) ON CONFLICT DO NOTHING''',
      (profile['tenant_id'],ticket_id,channel_id,conversation_id,int(profile['telegram_id'])))


def _display_route(row):
    return {'provider':'connect','lead_id':int(row['lead_id']),
        'channel_id':str(row['connect_channel_id']),'conversation_id':str(row['conversation_id']),
        'channel_name':row.get('channel_name') or 'WhatsApp',
        'customer_name':(row.get('manual_display_name') or row.get('contact_name') or
                         row.get('display_name') or ('+'+str(row.get('phone') or ''))),
        'conversation_kind':'contact'}


def _find_exact_routes(cur,tenant,channel,phone):
    jid=phone+'@s.whatsapp.net'
    legacy=phone+'@c.us'
    cur.execute('''SELECT c.*,ch.name AS channel_name
      FROM saas_connect_conversations c
      JOIN saas_connect_channels ch ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
      WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid
        AND c.conversation_id NOT LIKE '%%@g.us'
        AND c.conversation_kind IN ('contact','')
        AND (regexp_replace(COALESCE(c.phone,''),'[^0-9]','','g')=%s
          OR c.conversation_id=ANY(%s::text[])
          OR EXISTS(SELECT 1 FROM saas_connect_direct_identities i
            WHERE i.tenant_id=c.tenant_id AND i.connect_channel_id=c.connect_channel_id
              AND i.canonical_conversation_id=c.conversation_id AND i.identity_key=ANY(%s::text[])))
      ORDER BY c.lead_id LIMIT 3 FOR UPDATE OF c''',(tenant,channel,phone,[jid,legacy],[jid,legacy]))
    return cur.fetchall()


def _prepare(profile,payload):
    from tenant_connect_transport import _schema,connect_route
    from tenant_connect_identity import conflicted
    from tenant_connect_direct_identity import lock_identities, verified_phone_jid
    from tenant_dialog_lifecycle import enabled as lifecycle_enabled
    from tenant_dialog_rollout import guard
    from tenant_dialog_presence import is_online

    with _connect() as conn:
        _schema(conn)
        if payload.get('case_ticket_id'):
            from tenant_ai_agents_schema import ensure_schema
            ensure_schema(conn)
        with conn.cursor() as cur:
            tenant,actor,policy=access(cur,profile,'dialogs',action='update')
            require_source(cur,tenant,policy,'connect',payload['channel_id'],'update')
            if payload.get('case_ticket_id'):
                _validate_case_phone(cur,profile,payload['case_ticket_id'],payload['phone'],payload['channel_id'])
            task_contact = (_validate_task_phone(cur,profile,payload['task_id'],payload['phone'])
                            if payload.get('task_id') else None)
            deal_target=None
            if payload.get('task_source')=='kommo':
                payload={**payload,'deal_source':'kommo_task','deal_id':payload['task_ref']}
            if payload.get('deal_id'):
                deal_target=deal_contact(cur,policy.profile,payload['deal_source'],payload['deal_id'],update=True)
                if not deal_target or deal_target[1]!=payload['phone']:
                    raise TenantLinearError('Deal contact or permissions changed.',409)
            cur.execute('''SELECT ch.name FROM saas_connect_channels ch JOIN saas_tenants t ON t.id=ch.tenant_id
              JOIN saas_tenant_integrations i ON i.tenant_id=t.id AND i.provider='connect' AND i.status='connected'
              WHERE ch.tenant_id=%s::uuid AND ch.connect_channel_id=%s::uuid AND ch.active
                AND ch.status NOT IN ('disabled','error') AND t.status='active' FOR SHARE OF ch,t,i''',
                (tenant,payload['channel_id']))
            channel_row=cur.fetchone()
            if not channel_row:raise TenantLinearError('WhatsApp-источник отключён или недоступен.',409)

            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                (f'new-direct-chat:{tenant}:{payload["channel_id"]}:{payload["phone"]}',))
            phone_jid=payload['phone']+'@s.whatsapp.net'
            lock_identities(cur,tenant,payload['channel_id'],[phone_jid, payload['phone']+'@c.us'])
            routes=_find_exact_routes(cur,tenant,payload['channel_id'],payload['phone'])
            if len(routes)>1:
                raise TenantLinearError('Для этого номера найдено несколько переписок в выбранном источнике. Попросите владельца проверить их.',409)
            if routes:
                row=routes[0]
                if (verified_phone_jid(cur,tenant,payload['channel_id'],row['conversation_id']) != phone_jid
                        or conflicted(cur,tenant,payload['channel_id'],str(row['conversation_id']))):
                    raise TenantLinearError('Номер связан с конфликтующими WhatsApp-идентификаторами. Откройте существующий диалог через список.',409)
                if payload.get('case_ticket_id'):
                    _link_case_dialog(cur,profile,payload['case_ticket_id'],payload['channel_id'],row['conversation_id'])
                from tenant_dialog_lifecycle import require_access
                require_access(cur,tenant,actor,'connect',payload['channel_id'],row['conversation_id'],'view',owner=policy.profile.get('role')=='owner')
                route=_display_route(row)
                _link_task_dialog(cur,tenant,payload,task_contact,route)
                # An identical prior attempt may only be recovered through the
                # existing idempotent sender; no retry is dispatched here.
                from tenant_chat_send_schema import ensure_schema
                ensure_schema(conn)
                command=send_command({'lead_id':route['lead_id'],'request_id':payload['request_id'],'text':payload['text']})
                cur.execute('''SELECT lead_id,input_hash,state FROM saas_chat_send_receipts
                  WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''',
                  (tenant,actor,payload['request_id']))
                receipt=cur.fetchone()
                recover=bool(receipt and int(receipt['lead_id'])==route['lead_id']
                             and receipt['input_hash']==fingerprint(command))
                _link_deal_dialog(cur,tenant,payload,deal_target,route)
                conn.commit()
                return {'route':route,'existing':True,'recover':recover,'command':command if recover else None}

            lifecycle=lifecycle_enabled(cur,tenant)
            rollout=guard(cur,tenant) if lifecycle else None
            if lifecycle and not rollout.admission_enabled:
                raise TenantLinearError('Приём новых диалогов сейчас приостановлен.',409)
            if lifecycle and policy.profile.get('role')!='owner' and not is_online(cur,tenant,actor,lock=True,source_channel=payload['channel_id']):
                raise TenantLinearError('Установите статус «Онлайн», чтобы начать новый диалог.',403)

            conversation=payload['phone']+'@s.whatsapp.net'
            cur.execute('''INSERT INTO saas_connect_conversations
              (tenant_id,connect_channel_id,conversation_id,contact_name,phone,display_name,conversation_kind,last_message_at)
              VALUES(%s::uuid,%s::uuid,%s,'',%s,'','contact',now())
              ON CONFLICT(tenant_id,connect_channel_id,conversation_id) DO NOTHING
              RETURNING lead_id,connect_channel_id,conversation_id,contact_name,phone,display_name,manual_display_name''',
              (tenant,payload['channel_id'],conversation,payload['phone']))
            row=cur.fetchone()
            if not row:
                routes=_find_exact_routes(cur,tenant,payload['channel_id'],payload['phone'])
                if len(routes)!=1:raise TenantLinearError('Переписка с этим номером уже создаётся. Обновите список диалогов.',409)
                row=routes[0]
                if (verified_phone_jid(cur,tenant,payload['channel_id'],row['conversation_id']) != phone_jid
                        or conflicted(cur,tenant,payload['channel_id'],str(row['conversation_id']))):
                    raise TenantLinearError('Номер связан с конфликтующими WhatsApp-идентификаторами. Откройте существующий диалог через список.',409)
                if payload.get('case_ticket_id'):
                    _link_case_dialog(cur,profile,payload['case_ticket_id'],payload['channel_id'],row['conversation_id'])
                from tenant_dialog_lifecycle import require_access
                require_access(cur,tenant,actor,'connect',payload['channel_id'],row['conversation_id'],'view',owner=policy.profile.get('role')=='owner')
                route=_display_route(row)
                _link_task_dialog(cur,tenant,payload,task_contact,route)
                _link_deal_dialog(cur,tenant,payload,deal_target,route)
                conn.commit()
                return {'route':route,'existing':True,'recover':False}
            row={**row,'channel_name':channel_row['name']}
            route=_display_route(row)
            if conflicted(cur,tenant,payload['channel_id'],conversation):
                raise TenantLinearError('Номер связан с конфликтующими WhatsApp-идентификаторами.',409)
            if payload.get('case_ticket_id'):
                _link_case_dialog(cur,profile,payload['case_ticket_id'],payload['channel_id'],conversation)
            # Bind the actual selected source before committing a new route.
            if not connect_route(cur,tenant,route['lead_id']):
                raise TenantLinearError('Выбранный WhatsApp-источник не подтвердил маршрут отправки.',409)
            _link_task_dialog(cur,tenant,payload,task_contact,route)
            _link_deal_dialog(cur,tenant,payload,deal_target,route)
        conn.commit()
    return {'route':route,'existing':False,'recover':False,'lifecycle':lifecycle}


def _offline_task_record(cur, profile, ident):
    """Recheck exact task provenance, current CRM task and customer read grants."""
    from tenant_crm_relation_contract import ProviderBinding
    from tenant_crm_relation_identity import kommo_connected
    from tenant_kommo_task_offline import _ready, _task_scope
    from tenant_kommo_local_state import enabled
    from tenant_policy import TenantPolicy
    from tenant_task_flow import _rows
    tenant = profile['tenant_id']
    policy = TenantPolicy(profile)
    if (not enabled(tenant) or kommo_connected(cur, tenant) or not policy.kommo_task_access()
            or not _task_scope(policy, 'view', tenant) or not _ready(cur)):
        return None
    cur.execute("""SELECT account_id,connection_generation FROM saas_crm_board_provenance
      WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=%s""", (tenant, int(ident)))
    stamp = cur.fetchone()
    if not stamp:
        return None
    try:
        binding = ProviderBinding(str(tenant), 'kommo', **stamp)
    except ValueError:
        return None
    rows = _rows(cur, profile, 'kommo', task_id=ident, historical_binding=binding, limit=1)
    if not rows or not rows[0].get('source_revision'):
        return None
    return binding, rows[0]


def _offline_task_target(cur, profile, ident, record):
    from tenant_task_customer import _read_overrides
    if not record:
        return None
    binding, _ = record
    tenant = profile['tenant_id']
    # The stored choice is scoped to the same task/account/generation. An
    # explicit unlink remains an unlink, even if the original phone still matches.
    cur.execute("SELECT to_regclass('saas_crm_task_customer_overrides') IS NOT NULL AS ready")
    if not (cur.fetchone() or {}).get('ready'):
        return None
    override = _read_overrides(cur, tenant, 'kommo', [ident],
                               (binding.account_id, binding.connection_generation)).get(ident, {})
    contact = override.get('linked_contact_id') if override.get('contact_selected') else None
    return _contact_target(cur, profile, contact, binding)


def _matches_history(route, requested):
    return (route['channel_id'] == requested.get('channel_id')
            and route['conversation_id'] == requested.get('conversation_id')
            and str(route['lead_id']) == requested.get('lead_id')
            and route.get('task_deal_history_key') == requested.get('task_deal_history_key')
            and route.get('task_client_history_key') == requested.get('task_client_history_key'))


def _offline_composed_history(cur, tenant, routes, requested):
    from tenant_linear_policy import identifier
    from tenant_operator_dialogs import _message
    route = next((row for row in routes if _matches_history(row, requested)), None)
    if not route:
        raise TenantLinearError('Диалог недоступен.', 404)
    before = identifier(requested['before']) if requested.get('before') else None
    channel = 'connect:' + route['channel_id']
    lead = route['lead_id']
    cur.execute("""WITH anchor AS (
      SELECT COALESCE(happened_at,created_at) AS stamp,id FROM saas_crm_messages
      WHERE tenant_id=%s::uuid AND channel=%s AND kommo_lead_id=%s AND id=%s::uuid
        AND direction IN ('incoming','outgoing')
    )
    SELECT id,external_id,direction,channel,author_name,body,message_type,happened_at,created_at,raw,
           kommo_lead_id AS source_lead_id
    FROM saas_crm_messages WHERE tenant_id=%s::uuid AND channel=%s AND kommo_lead_id=%s
      AND direction IN ('incoming','outgoing')
      AND (%s OR (COALESCE(happened_at,created_at),id)<(SELECT stamp,id FROM anchor))
    ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 51""",
    (tenant, channel, lead, before, tenant, channel, lead, not before))
    rows = cur.fetchall()
    messages = []
    for row in reversed(rows[:50]):
        item = _message({**row, 'source_channel_id':route['channel_id'],
                         'source_conversation_id':route['conversation_id']})
        item.pop('quoted_provider_message_id', None)
        messages.append(item)
    return {'dialog':route, 'messages':messages, 'next_before':str(rows[49]['id']) if len(rows)>50 else None}


def _kommo_task_dialogs(profile, ident, history=None, *, include_client=False):
    from tenant_crm_relation_identity import current_binding, kommo_connected, lock_read_binding
    from tenant_deal_dialogs import composed_routes
    with _connect() as conn,conn.cursor() as cur:
        tenant,actor,policy=access(cur,profile,'dialogs')
        live = lock_read_binding(cur, tenant)
        if not live:
            from tenant_deal_dialog_links import linked_history
            from tenant_offline_task_deal_dialog import routes as deal_routes
            from tenant_task_client_dialogs import append_distinct, routes as client_routes

            def snapshot():
                record = _offline_task_record(cur, policy.profile, ident)
                target = _offline_task_target(cur, policy.profile, ident, record)
                direct = [{**row, 'offline_task_history': True} for row in
                          composed_routes(cur, policy, 'kommo_task', ident, target)]
                deal, inherited = deal_routes(cur, tenant, policy, record)
                exact = append_distinct(direct, inherited)
                if not include_client or not record or not record[1].get('contact_card_id'):
                    return record, deal, exact
                binding, task = record
                key = ['kommo',ident,binding.account_id,binding.connection_generation]
                candidates = client_routes(cur,tenant,policy,task['contact_card_id'],key)
                return record, deal, append_distinct(exact, candidates)

            record, deal, routes = snapshot()
            page = None
            if history is not None:
                selected = next((row for row in routes if _matches_history(row, history)), None)
                if not selected:
                    raise TenantLinearError('Диалог недоступен.', 404)
                if selected.get('deal_link_id'):
                    source, deal_ident, _ = deal
                    binding = record[0] if source == 'kommo' else None
                    page = linked_history(cur, tenant, policy, source, deal_ident, binding,
                                          selected['deal_link_id'], history.get('before'), offline=True)
                    page['dialog'] = selected
                else:
                    page = _offline_composed_history(cur, tenant, [selected], history)
            fresh_record, fresh_deal, fresh_routes = snapshot()
            if (current_binding(cur, tenant, lock=False) or kommo_connected(cur, tenant)
                    or bool(record) != bool(fresh_record)
                    or record and fresh_record and record[0] != fresh_record[0] or deal != fresh_deal
                    or page and page['dialog'] not in fresh_routes):
                raise TenantLinearError('Диалог недоступен.', 404)
            return page if history is not None else {'dialogs': fresh_routes, 'compose_phone': ''}
        if history is not None:
            raise TenantLinearError('Диалог недоступен.', 404)
        target=deal_contact(cur,policy.profile,'kommo_task',ident)
        routes=composed_routes(cur,policy,'kommo_task',ident,target)
        return {'dialogs':routes,
                'compose_phone':'+'+target[1] if target and policy.allows_action('dialogs','update') else ''}


def _native_task_customer_dialogs(profile, ident, history=None):
    from tenant_native_task_links import task_for_read
    from tenant_task_client_dialogs import routes
    with _connect() as conn,conn.cursor() as cur:
        tenant, _, policy = access(cur,profile,'dialogs')

        def read():
            _,task = task_for_read(cur,policy.profile,ident)
            cur.execute("""SELECT contact_id FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid
                AND id=%s::uuid AND archived_at IS NULL FOR SHARE""", (tenant,ident))
            locked=cur.fetchone()
            if not locked or locked.get('contact_id') != task.get('contact_id'):
                raise TenantLinearError('Задача изменилась.',409)
            return routes(cur,tenant,policy,task.get('contact_id'),['native',ident])

        if history is None:
            return {'dialogs':read(), 'compose_phone':''}
        page = _offline_composed_history(cur,tenant,read(),history)
        if page['dialog'] not in read():
            raise TenantLinearError('Диалог недоступен.',404)
        return page


def _offline_deal_dialog_history(profile, ident, requested):
    from tenant_crm_relation_identity import lock_read_binding
    from tenant_deal_dialog_links import offline_deal_binding
    from tenant_deal_dialogs import offline_composed_deal_routes, offline_deal_customer_routes
    with _connect() as conn, conn.cursor() as cur:
        tenant, _, policy = access(cur, profile, 'dialogs')
        if lock_read_binding(cur, tenant):
            raise TenantLinearError('Диалог недоступен.', 404)
        binding = offline_deal_binding(cur, tenant, policy, ident)

        def resolve():
            key = requested.get('deal_customer_history_key')
            if not key:
                return offline_composed_deal_routes(cur, policy, ident, binding)
            return [route for route in offline_deal_customer_routes(cur, policy, ident, binding)
                    if route['deal_customer_history_key'] == key]

        page = _offline_composed_history(cur, tenant, resolve(), requested)
        if (offline_deal_binding(cur, tenant, policy, ident) != binding or page['dialog'] not in resolve()):
            raise TenantLinearError('Диалог недоступен.', 404)
        return page


def handler(member_from_request,canonical_origin,request_provider,wait_slot,logger):
    async def handle(request):
        headers={'Cache-Control':'no-store'}
        try:
            profile=await session_io.run(member_from_request, request)
            if not profile:raise TenantLinearError('Нет доступа.',403)
            if request.method=='GET':
                _expected(request.query,profile)
                query = request.query
                if 'deal_customer_history_key' in query and (query.get('deal_source')!='kommo'
                        or query.get('history')!='1' or 'task_source' in query):
                    raise TenantLinearError('Некорректный запрос.',400)
                history = {key:query.get(key) for key in ('channel_id','conversation_id','lead_id','before','task_deal_history_key','task_client_history_key')} if query.get('history') == '1' else None
                if query.get('deal_source') == 'kommo' and history is not None and 'task_source' not in query:
                    ident=query.get('deal_id','')
                    if not re.fullmatch(r'[1-9][0-9]{0,18}',ident) or int(ident)>=2**63:
                        raise TenantLinearError('Invalid deal.',400)
                    if 'deal_customer_history_key' in query:
                        key=query.get('deal_customer_history_key','')
                        if not re.fullmatch(r'[a-f0-9]{64}',key) or any(history.get(field) for field in
                                ('task_deal_history_key','task_client_history_key')):
                            raise TenantLinearError('Некорректный запрос.',400)
                        history['deal_customer_history_key']=key
                        from worker_crm_capacity import CapacityUnavailable, dialog_io
                        try:
                            result=await dialog_io.run(_offline_deal_dialog_history,profile,ident,history)
                        except CapacityUnavailable:
                            raise TenantLinearError('История временно недоступна. Повторите запрос.',503) from None
                    else:
                        result=await asyncio.to_thread(_offline_deal_dialog_history,profile,ident,history)
                elif query.get('task_source')=='native':
                    from tenant_linear_policy import identifier
                    ident=identifier(query.get('task_id',''))
                    result=await asyncio.to_thread(_native_task_customer_dialogs,profile,ident,history)
                elif query.get('task_source')=='kommo':
                    ident=query.get('task_id','')
                    if not re.fullmatch(r'[1-9][0-9]{0,18}',ident) or int(ident)>=2**63:
                        raise TenantLinearError('Invalid task.',400)
                    if query.get('task_deal_cache')=='1':
                        from tenant_chat_history_store import task_kommo_page
                        from worker_crm_capacity import CapacityUnavailable, dialog_io
                        proof=query.get('task_deal_cache_key','')
                        cursor=query.get('cursor','')
                        if (history is not None or 'lead_id' in query or 'deal_id' in query
                                or 'client_dialogues' in query
                                or proof and not re.fullmatch(r'[a-f0-9]{64}',proof) or cursor and not proof):
                            raise TenantLinearError('Некорректный запрос.',400)
                        try:
                            result=await dialog_io.run(task_kommo_page,profile,ident,proof,cursor)
                        except CapacityUnavailable:
                            raise TenantLinearError('История временно недоступна. Повторите запрос.',503) from None
                        except (TypeError,ValueError,KeyError):
                            raise TenantLinearError('Некорректная страница истории.',400) from None
                    else:
                        include_client=query.get('client_dialogues')=='1' or bool(history and history.get('task_client_history_key'))
                        result=await asyncio.to_thread(_kommo_task_dialogs,profile,ident,history,include_client=include_client)
                else:
                    result=await asyncio.to_thread(_channel_options,profile)
                return web.json_response({'success':True,'result':result},headers=headers)
            require_json_post(request,canonical_origin)
            if request.content_length is not None and request.content_length>12000:
                raise TenantLinearError('Слишком большой запрос.',413)
            payload=_validate_payload(profile,await request.json())
            prepared=await asyncio.to_thread(_prepare,profile,payload)
            command=prepared.get('command') or send_command({
                'lead_id':prepared['route']['lead_id'],'request_id':payload['request_id'],'text':payload['text']})
            if prepared['existing'] and not prepared['recover']:
                return web.json_response({'success':True,'result':{'existing':True,'route':prepared['route']}},headers=headers)
            if not prepared['existing'] and prepared.get('lifecycle'):
                from tenant_dialog_lifecycle import mutate
                accept_id=str(uuid.uuid5(uuid.NAMESPACE_URL,
                    f"new-direct-chat:{profile['tenant_id']}:{profile['telegram_id']}:{payload['request_id']}"))
                await asyncio.to_thread(mutate,profile,{'action':'accept','provider':'connect',
                    'channel_id':prepared['route']['channel_id'],'conversation_id':prepared['route']['conversation_id'],
                    'lead_id':prepared['route']['lead_id'],'expected_revision':0,'request_id':accept_id})
            result=await send_run(profile,command,request_provider,wait_slot,logger)
            return web.json_response({'success':True,'result':{'existing':False,'route':prepared['route'],**result}},headers=headers)
        except TenantLinearError as error:
            return web.json_response({'success':False,'error':str(error),
                **({'keep_request':True} if getattr(error,'keep_request',False) else {})},status=error.status,headers=headers)
        except (TypeError,ValueError,KeyError):
            return web.json_response({'success':False,'error':'Проверьте номер, источник и текст сообщения.'},status=400,headers=headers)
        except Exception:
            logger.exception('New direct dialogue send failed')
            return web.json_response({'success':False,'error':'Результат отправки неизвестен. Не создавайте новый запрос; откройте этот источник и проверьте диалог.','keep_request':True},status=503,headers=headers)
    return handle
