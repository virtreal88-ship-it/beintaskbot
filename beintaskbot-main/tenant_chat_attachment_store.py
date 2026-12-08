"""Read one attachment through current membership and deal scope, never a client URL."""
import uuid
from tenant_platform import _connect, _read_tenant_workflow, _fernet
from tenant_policy import TenantPolicy
from tenant_ai_agent_access import tenant_status_allows_management
from tenant_linear_policy import TenantLinearError


def load(session: dict, lead_id: object, message_id: object, *, channel_id=None, conversation_id=None, _audio_aliases=False, allow_closed_archive=False, owner_overview=False, search_overview=False, search='', observed_operator_id=None, linked_task_id=None) -> dict:
    tenant = str(uuid.UUID(str(session['tenant_id'])))
    actor, lead = int(session['telegram_id']), int(str(lead_id))
    if not 0 < lead < 2**63 or not isinstance(message_id, str) or not 0 < len(message_id) <= 500:
        raise ValueError('Invalid attachment identity')
    is_connect = message_id.startswith('connect:')
    if observed_operator_id is not None and (not is_connect or not channel_id or not conversation_id
            or allow_closed_archive or owner_overview or search_overview):
        raise TenantLinearError('Fayl bu dialoqda mövcud deyil.',404)
    with _connect() as conn:
        with conn.cursor() as cur:
            from tenant_dialog_rollout import guard
            guard(cur, tenant)
            from tenant_scoped_access import scoped_access_enabled
            if scoped_access_enabled():
                from tenant_scoped_access_store import read_access_profile
                member = read_access_profile(cur, tenant, actor, lock=True)
            else:
                cur.execute('''SELECT m.*,t.status AS tenant_status,t.modules FROM saas_tenant_members m
                  JOIN saas_tenants t ON t.id=m.tenant_id WHERE m.tenant_id=%s::uuid
                  AND m.telegram_id=%s FOR SHARE OF m,t''', (tenant, actor))
                member = cur.fetchone()
            # Read-only Connect previews follow the same lifecycle gate as Dialogs.
            status_allowed = bool(member) and (tenant_status_allows_management(member['tenant_status'])
                if is_connect else member['tenant_status'] == 'active')
            if not member or member['active'] is not True or not status_allowed:
                raise TenantLinearError('İcazə yoxdur.', 403)
            profile = {**member, 'tenant_id': tenant, 'workflow': _read_tenant_workflow(cur, tenant)}
            cur.execute('''SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid
              AND kommo_lead_id=%s AND deleted_at IS NULL FOR SHARE''', (tenant, lead))
            deal = cur.fetchone()
            policy = TenantPolicy(profile)
            selected_scope=policy.action_scope('dialogs','view')
            allowed = (selected_scope!='none' if selected_scope is not None else policy.legacy_allows('dialogs')) if is_connect else policy.can_read_kommo_chat(deal)
            retained_host=None
            if not is_connect and not deal and not linked_task_id:
                from tenant_retained_kommo_chat_scope import authorize_read
                retained_host=authorize_read(cur,tenant,policy,lead,attachment=True)
                allowed=bool(retained_host)
            link=None
            if linked_task_id:
                from tenant_native_task_links import exact_dialog,task_for_read
                _,task=task_for_read(cur,session,linked_task_id)
                link=exact_dialog(cur,tenant,task)
                if (not link or link['provider']!=('connect' if is_connect else 'kommo')
                        or str(link['lead_id'])!=str(lead) or not channel_id
                        or str(link['channel_id'])!=str(channel_id)
                        or str(link['conversation_id'])!=str(conversation_id or '')):
                    raise TenantLinearError('linked_document_unavailable',404)
            if not link and not allowed:
                raise TenantLinearError('Bu çat üçün icazəniz yoxdur.', 403)
            cur.execute('''SELECT id,external_id,channel,direction,body,media_url,message_type,raw FROM saas_crm_messages
              WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND external_id=%s''', (tenant, lead, message_id))
            row = cur.fetchone()
            if not row or (link and (row['channel']!=('connect:' if is_connect else '')+str(link['channel_id'])
                    or row['direction'] not in {'incoming','outgoing'})):
                raise TenantLinearError('Fayl tapılmadı.', 404)
            if is_connect:
                from tenant_connect_transport import connect_route
                reference = str(uuid.UUID(message_id.removeprefix('connect:')))
                # Read a retained attachment from an inactive channel. Sending,
                # Copilot and AI media execution still require an active route.
                route = connect_route(cur, tenant, lead, historical_read=True)
                kind=str(row.get('message_type') or '').lower()
                kind={'ptt':'audio','voice_message':'audio','photo':'image','file':'document'}.get(kind,kind)
                if (not route or not route.get('api_key') or bool(channel_id) != bool(conversation_id)
                        or (channel_id and str(channel_id) != str(route['channel_id']))
                        or (conversation_id and str(conversation_id) != str(route['conversation_id']))
                        or row.get('channel') != 'connect:' + route['channel_id']
                        or kind not in {'image', 'audio', 'voice', 'video', 'document'}
                        or row.get('direction') not in {'incoming', 'outgoing'}):
                    raise TenantLinearError('Fayl bu dialoqda və kanalda mövcud deyil.', 404)
                from tenant_dialog_access import require_source
                if not link:require_source(cur,tenant,policy,'connect',route['channel_id'],'view')
                if search_overview:
                    from tenant_operator_dialogs import search_overview_matches
                    if not (channel_id and conversation_id and search_overview_matches(
                            cur,tenant,policy,route['channel_id'],route['conversation_id'],lead,search)):
                        raise TenantLinearError('Fayl bu dialoqda mövcud deyil.',404)
                from tenant_dialog_lifecycle import require_access
                # Preserve raw route identity so the locked check can detect a
                # concurrent merge/rollback instead of checking only its old target.
                if observed_operator_id is not None:
                    from tenant_operator_access import assert_route
                    assert_route(cur,tenant,policy,'connect',str(conversation_id),str(channel_id),lead,
                                 observed_operator_id=observed_operator_id)
                elif not link:
                    require_access(cur,tenant,actor,'connect',route['channel_id'],route['conversation_id'],
                                   allow_closed_archive=allow_closed_archive and bool(channel_id and conversation_id),
                                   owner_overview=bool(owner_overview and channel_id and conversation_id and member.get('role')=='owner'),
                                   search_overview=bool(search_overview and channel_id and conversation_id),
                                   owner=member.get('role')=='owner')
                row=dict(row)
                row['message_type']=kind
                raw = row.get('raw') if isinstance(row.get('raw'), dict) else {}
                if raw.get('conversationId') and raw['conversationId'] != route['conversation_id']:
                    raise TenantLinearError('Fayl bu dialoqda mövcud deyil.', 404)
                return {'provider': 'connect', 'row': dict(row), 'route': route, 'message_id': reference}
            from tenant_dialog_access import require_kommo_lead_read
            if not link and not retained_host:require_kommo_lead_read(cur,tenant,policy,lead,deal)
            if str(row.get('channel') or '').startswith('connect:'):
                raise TenantLinearError('Fayl bu dialoqda mövcud deyil.', 404)
            cur.execute('''SELECT account_domain,connected_at,status,secrets FROM saas_tenant_integrations
              WHERE tenant_id=%s::uuid AND provider='kommo' FOR SHARE''', (tenant,))
            connection = cur.fetchone()
            if (not connection or connection['status'] != 'connected' or not connection['secrets']
                    or (retained_host and connection['account_domain'] != retained_host)):
                raise TenantLinearError('Kommo bağlantısını yoxlayın.', 409)
        conn.commit()
    return {'row': dict(row), 'connection': dict(connection)}


def token(item: dict) -> str:
    import json
    tokens = json.loads(_fernet().decrypt(bytes(item['connection']['secrets'])))
    value = tokens.get('access_token') if isinstance(tokens, dict) else None
    if not isinstance(value, str) or not value:
        raise TenantLinearError('Kommo bağlantısını yeniləyin.', 409)
    return value
