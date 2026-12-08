"""Resolve saved deal routes using the same access checks as operator history."""

import asyncio
import logging
from threading import Event

import psycopg

from tenant_crm_native_access import CRMAccessError
from tenant_crm_relation_identity import current_binding, lock_read_binding
from tenant_kommo_board_provenance import revisions
from tenant_linear_policy import TenantLinearError, identifier
from tenant_operator_access import access, assert_route
from tenant_operator_dialogs import ensure_schema, projection, runtime_flag
from tenant_platform import _connect
from worker_crm_capacity import CapacityUnavailable, WorkPool

logger = logging.getLogger(__name__)
_deal_dialog_io = WorkPool('crm-deal-dialog', 3, 6, 7, 2500)


class _ReadCancellation:
    def __init__(self):
        self.stopped = Event()
        self.connection = None

    def check(self):
        if self.stopped.is_set():
            raise CapacityUnavailable()

    def cancel_query(self):
        conn = self.connection
        if conn is not None and not conn.closed:
            try:
                conn.cancel_safe(timeout=.5)
            except psycopg.Error:
                pass  # The database deadlines still bound cleanup.


async def read_for_request(request, profile, source, deal_id):
    cancellation = _ReadCancellation()
    task = asyncio.create_task(_deal_dialog_io.run(
        linked_dialogs, profile, source, deal_id, cancellation=cancellation))
    try:
        # Aiohttp may leave handlers running after the client disconnects.
        while not task.done():
            await asyncio.wait((task,), timeout=.1)
            transport = request.transport
            if not task.done() and (transport is None or transport.is_closing()):
                raise asyncio.CancelledError
        return await task
    except (asyncio.CancelledError, CapacityUnavailable):
        cancellation.stopped.set()
        task.cancel()
        await asyncio.to_thread(cancellation.cancel_query)
        raise


def _budget(cur):
    cur.execute("SET LOCAL lock_timeout='750ms'")
    cur.execute("SET LOCAL statement_timeout='2500ms'")
    cur.execute("SET LOCAL idle_in_transaction_session_timeout='5000ms'")
    if getattr(getattr(getattr(cur, 'connection', None), 'info', None), 'server_version', 0) >= 170000:
        cur.execute("SET LOCAL transaction_timeout='5000ms'")


def _optional_read(cur, cancellation, errors, savepoint, source, error_message, read, *, default=None):
    cancellation.check()
    cur.execute('SAVEPOINT ' + savepoint)
    try:
        value = read()
    except Exception as error:
        cur.execute('ROLLBACK TO SAVEPOINT ' + savepoint)
        cancellation.check()
        errors[source] = error_message
        logger.warning('Optional deal dialogue read unavailable (%s: %s)', savepoint, type(error).__name__)
        value = default
    cur.execute('RELEASE SAVEPOINT ' + savepoint)
    return value


def composed_routes(cur, policy, source, deal_id, target):
    from tenant_dialog_compose_api import _display_route
    from tenant_connect_direct_identity import verified_phone_jid
    from tenant_connect_identity import conflicted
    if not target:
        return []
    tenant=policy.profile['tenant_id']
    contact,phone,account,generation=target
    cur.execute("""SELECT c.*,ch.name AS channel_name FROM saas_crm_composed_deal_routes l
      JOIN saas_connect_conversations c ON c.tenant_id=l.tenant_id AND c.connect_channel_id=l.channel_id
        AND c.conversation_id=l.conversation_id AND c.lead_id=l.lead_id
      JOIN saas_connect_channels ch ON ch.tenant_id=l.tenant_id AND ch.connect_channel_id=l.channel_id AND ch.active
      WHERE l.tenant_id=%s::uuid AND l.deal_source=%s AND l.deal_id=%s AND l.account_id=%s AND l.generation=%s
        AND l.contact_id=%s::uuid AND l.phone=%s ORDER BY l.linked_at DESC LIMIT 30""",
        (tenant,source,deal_id,account,generation,contact,phone))
    result=[]
    for row in cur.fetchall():
        route=_display_route(row)
        channel,conversation=route['channel_id'],route['conversation_id']
        if verified_phone_jid(cur,tenant,channel,conversation)!=phone+'@s.whatsapp.net' or conflicted(cur,tenant,channel,conversation):
            continue
        try:
            assert_route(cur,tenant,policy,'connect',conversation,channel,route['lead_id'],
                         allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
        except TenantLinearError as error:
            if error.status not in (403,404,409):
                raise
            continue
        result.append(route)
    return result


def offline_composed_deal_routes(cur, policy, ident, binding):
    from tenant_dialog_compose_api import _contact_target
    from tenant_kommo_local_state import read
    if not binding:
        return []
    overlay = read(cur, binding, 'leads', ident) or {}
    fields = overlay.get('deal_fields') or {}
    target = _contact_target(cur, policy.profile, fields.get('contact_id'), binding)
    return [{**row, 'offline_composed_history': True, 'offline_read_only': True}
            for row in composed_routes(cur, policy, 'kommo', ident, target)]



def offline_deal_customer_routes(cur, policy, ident, binding):
    """Display WhatsApp only for the current verified CRM contact, never link it."""
    from tenant_kommo_deal_customer import _retained_contact_account
    from tenant_kommo_local_state import read
    from tenant_task_client_dialogs import routes as customer_routes

    if not binding:
        return []
    overlay = read(cur, binding, 'leads', ident) or {}
    fields = overlay.get('deal_fields') or {}
    if not fields.get('contact_id') or not _retained_contact_account(cur, binding):
        return []
    source = ('retained-kommo-deal', str(ident), binding.account_id,
              binding.connection_generation, fields.get('people_revision'))
    verified = customer_routes(cur, binding.tenant_id, policy, fields['contact_id'], source)
    return [{**{key:value for key,value in row.items() if key != 'task_client_history_key'},
             'deal_customer_history_key':row['task_client_history_key'],
             'offline_composed_history':True, 'offline_read_only':True}
            for row in verified]


def linked_dialogs(profile, source, deal_id, *, cancellation=None):
    from tenant_connect_transport import _schema as ensure_connect_schema
    from tenant_crm_native_deals import read_deal
    from tenant_deal_dialog_links import (auto_settings, enabled as deal_links_enabled,
                                          offline_deal_binding, routes)
    from tenant_dialog_crm_relations import related_dialogs_for_deal

    if source == 'native':
        try:
            deal_id = identifier(deal_id)
        except TenantLinearError:
            raise TenantLinearError('Сделка не найдена.', 404) from None
    elif (source != 'kommo' or not isinstance(deal_id, str) or not deal_id.isascii()
          or not deal_id.isdecimal() or len(deal_id) >= 20 or not 0 < int(deal_id) < 2**63):
        raise TenantLinearError('Сделка не найдена.', 404)

    cancellation = cancellation or _ReadCancellation()
    cancellation.check()
    with _connect() as conn:
        cancellation.connection = conn
        cancellation.check()
        ensure_schema(conn)
        ensure_connect_schema(conn)
        with conn.cursor() as cur:
            _budget(cur)
            cancellation.check()
            tenant, actor, policy = access(cur, profile, 'dialogs')
            binding = None
            if source == 'native':
                try:
                    deal = read_deal(cur, tenant, deal_id, actor_id=actor)
                except CRMAccessError as error:
                    raise TenantLinearError('Сделка недоступна.', error.status) from None
                if not deal:
                    raise TenantLinearError('Сделка не найдена.', 404)
                channel, conversation = deal.get('channel_id'), deal.get('conversation_id')
                predicate = "provider='connect' AND channel_id=%s AND conversation_id=%s" if channel and conversation else 'FALSE'
                params = (str(channel), conversation) if channel and conversation else ()
            else:
                # Numeric Connect IDs are unrelated to Kommo deal IDs.
                predicate = "provider='kommo' AND lead_id=%s AND (last_message_at IS NOT NULL OR conversation_id<>'')"
                params = (int(deal_id),)
                binding = lock_read_binding(cur, tenant)
                cur.execute("""SELECT d.* FROM saas_crm_deals d
                    WHERE d.tenant_id=%s::uuid AND d.kommo_lead_id=%s AND d.deleted_at IS NULL""",
                    (tenant, params[0]))
                deal = cur.fetchone()
                if not policy.kommo_access() or not policy.can_access_kommo_deal(deal):
                    raise TenantLinearError('Сделка недоступна.', 404)
                if not binding:
                    offline = offline_deal_binding(cur, tenant, policy, deal_id)
                    attached = routes(cur, tenant, policy, source, deal_id, offline, offline=True) if offline else []
                    attached_keys = {(row['provider'], row['channel_id'], row['conversation_id']) for row in attached}
                    attached.extend(row for row in offline_composed_deal_routes(cur, policy, deal_id, offline)
                                    if (row['provider'], row['channel_id'], row['conversation_id']) not in attached_keys)
                    from tenant_task_client_dialogs import append_distinct
                    errors = {}
                    candidates = _optional_read(cur, cancellation, errors, 'retained_customer_chats', 'WhatsApp',
                        'Не удалось проверить диалоги клиента.',
                        lambda: offline_deal_customer_routes(cur, policy, deal_id, offline), default=[]) if offline else []
                    if offline and offline_deal_binding(cur, tenant, policy, deal_id) != offline:
                        return {'dialogs': [], 'offline_read_only': True}
                    return {'dialogs': append_distinct([dict(row, relation='direct') for row in attached], candidates),
                            'offline_read_only': True, **({'source_errors':errors} if errors else {})}
                expected = {str(params[0]): deal['raw']}
                if not revisions(cur, tenant, 'leads', params, binding=binding, expected_raw=expected):
                    return {'dialogs': []}

            owner_overview = policy.profile.get('role') == 'owner'
            sql, scopes = projection(cur, policy, allow_closed_archive=True, owner_overview=owner_overview)
            cur.execute(sql + f"""
                SELECT provider, lead_id, channel_id, conversation_id, customer_name,
                       CASE WHEN conversation_kind!='group' THEN phone ELSE '' END AS customer_phone,
                       channel_name, assigned_to, assignee_name
                FROM visible WHERE {predicate}
                ORDER BY channel_name, channel_id, conversation_id
                """, (tenant, tenant, *scopes, runtime_flag('AI_AGENTS_ENABLED'), *params))
            candidates = cur.fetchall()
            dialogs = []
            for row in candidates:
                try:
                    assert_route(cur, tenant, policy, row['provider'], row['conversation_id'],
                                 row['channel_id'], row['lead_id'], allow_closed_archive=True,
                                 owner_overview=owner_overview)
                except TenantLinearError as error:
                    if error.status not in (403, 404):
                        raise
                    continue
                dialogs.append(dict(row))
            # Keep direct chats if a shorter, optional lookup fails. Roll its
            # savepoint back before touching the cursor again after a timeout.
            cur.execute("SET LOCAL lock_timeout='300ms'")
            cur.execute("SET LOCAL statement_timeout='1000ms'")
            errors = {}
            attached = _optional_read(cur, cancellation, errors, 'deal_saved_chats', 'Связанные чаты',
                'Не удалось загрузить привязанные чаты.',
                lambda: routes(cur, tenant, policy, source, deal_id, binding), default=[])
            from tenant_dialog_compose_api import deal_contact
            target = _optional_read(cur,cancellation,errors,'deal_compose_contact','WhatsApp contact',
                'Unable to verify the customer phone.',
                lambda: deal_contact(cur,policy.profile,source,deal_id))
            composed = _optional_read(cur,cancellation,errors,'deal_composed_chats','WhatsApp chats',
                'Unable to load chats started from this deal.',
                lambda: composed_routes(cur,policy,source,deal_id,target),default=[])
            existing_keys={(row['provider'],row['channel_id'],row['conversation_id']) for row in attached}
            attached.extend(row for row in composed if (row['provider'],row['channel_id'],row['conversation_id']) not in existing_keys)
            attached_keys = {(row['provider'], row['channel_id'], row['conversation_id']) for row in attached}
            direct = [row for row in dialogs
                      if (row['provider'], row['channel_id'], row['conversation_id']) not in attached_keys]
            result = {'dialogs': [dict(row, relation='direct') for row in [*direct, *attached]]}
            if target and policy.allows_action('dialogs','update'):
                result['compose_phone']='+'+target[1]
            related = _optional_read(cur, cancellation, errors, 'deal_crm_relationships', 'CRM',
                'Не удалось загрузить дополнительные связи контакта и компании.',
                lambda: related_dialogs_for_deal(cur, tenant, policy, source, deal,
                    binding=binding, source_errors=errors), default=[])
            def route_key(row):
                return row['provider'], str(row['lead_id']), str(row['channel_id']), row['conversation_id']
            seen = {route_key(row) for row in result['dialogs']}
            for row in related:
                key = route_key(row)
                if key not in seen:
                    seen.add(key)
                    result['dialogs'].append(row)
            if (source == 'kommo' and deal_links_enabled(tenant) and 'Связанные чаты' not in errors
                    and any(row['provider']=='kommo' and row['channel_name'].lower() in ('tiktok','tiktok_kommo')
                            for row in dialogs)):
                from tenant_deal_dialog_candidates import allowed_kommo
                if (deal['status_id'] > 0 and deal['status_id'] not in (142,143) and allowed_kommo(policy, deal, update=True)
                        and policy.allows_action('dialogs', 'update')):
                    settings = _optional_read(cur, cancellation, errors, 'deal_whatsapp_settings', 'WhatsApp',
                        'Не удалось загрузить настройки привязки WhatsApp.',
                        lambda: auto_settings(cur, tenant, policy, deal_id, binding, linked=bool(attached)))
                    result['can_find_whatsapp'] = 'WhatsApp' not in errors
                    result['auto_whatsapp'] = settings
            cancellation.check()
            if source == 'kommo' and (
                    not revisions(cur, tenant, 'leads', params, binding=binding, expected_raw=expected)
                    or current_binding(cur, tenant, lock=False) != binding):
                return {'dialogs': []}
            if errors:
                result['source_errors'] = errors
            return result
