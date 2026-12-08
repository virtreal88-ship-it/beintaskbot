"""Fresh membership/deal authority and bounded history in one transaction."""
import uuid
from tenant_platform import _connect, _read_tenant_workflow
from tenant_chat_history_schema import ensure_schema
from tenant_chat_history_cursor import encode, decode
from tenant_crm_queries import public_crm_row
from tenant_policy import TenantPolicy
from tenant_linear_policy import TenantLinearError


def _session_policy(cur, tenant, actor):
    from tenant_dialog_rollout import guard
    from tenant_scoped_access import scoped_access_enabled
    guard(cur, tenant)
    if scoped_access_enabled():
        from tenant_scoped_access_store import read_access_profile
        profile = read_access_profile(cur, tenant, actor, lock=True)
    else:
        cur.execute("""SELECT m.*,t.status AS tenant_status,t.modules FROM saas_tenant_members m
          JOIN saas_tenants t ON t.id=m.tenant_id WHERE m.tenant_id=%s::uuid AND m.telegram_id=%s FOR SHARE OF m,t""",
          (tenant, actor))
        profile = cur.fetchone()
    if not profile or profile['active'] is not True or profile['tenant_status'] != 'active':
        raise TenantLinearError('İcazə yoxdur.', 403)
    return TenantPolicy({**profile, 'tenant_id':tenant, 'workflow':_read_tenant_workflow(cur, tenant)})


def _read_page(cur, session, tenant, policy, lead, position, size, *, exact_kommo=False):
    from tenant_dialog_access import scope, require_kommo_lead_read, lead_message_filter
    cur.execute('SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL FOR SHARE',
                (tenant, lead))
    deal = cur.fetchone()
    kommo = policy.can_read_kommo_chat(deal)
    if exact_kommo:
        if not deal:
            raise TenantLinearError('Сделка недоступна.',404)
        require_kommo_lead_read(cur,tenant,policy,lead,deal)
        source_guard = "channel NOT LIKE 'connect:%%'"
    else:
        # This legacy direct-reader fallback is intentionally not available
        # to task links: a purged deal is not a current task association.
        from tenant_retained_kommo_chat_scope import authorize_read
        retained = not deal and authorize_read(cur,tenant,policy,lead)
        if not retained and scope(policy) is None and not kommo and not policy.can_access_deal(deal):
            raise TenantLinearError('Çat tarixçəsi üçün icazəniz yoxdur.', 403)
        source_guard = ("channel NOT LIKE 'connect:%%'" if retained else
                        lead_message_filter(cur,tenant,policy,lead,kommo_deal=deal if kommo else None))
    condition = ' AND (COALESCE(happened_at,created_at),external_id)<(%s::timestamptz,%s)' if position else ''
    values = [tenant, lead, *(position or ()), size + 1]
    cur.execute("""SELECT external_id,direction,channel,author_name,body,message_type,media_url,happened_at,created_at,
      COALESCE(happened_at,created_at) AS position_at FROM saas_crm_messages
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND """+source_guard+condition+"""
      ORDER BY COALESCE(happened_at,created_at) DESC,external_id DESC LIMIT %s""", values)
    rows = cur.fetchall()
    more = len(rows) > size
    selected = rows[:size]
    next_cursor = encode(session, lead, selected[-1]) if more else None
    messages = [public_crm_row({key:value for key,value in row.items() if key != 'position_at'})
                for row in reversed(selected)]
    return {'messages':messages, 'has_more':more, 'next_cursor':next_cursor, 'source':'cache'}


def page(session: dict, lead_id: object, cursor: str = '', limit: object = 120) -> dict:
    lead, size = int(str(lead_id)), int(str(limit))
    tenant, actor = str(uuid.UUID(str(session['tenant_id']))), int(session['telegram_id'])
    if not 0 < lead < 2**63 or not 1 <= size <= 120:
        raise ValueError('Invalid page')
    position = decode(cursor, session, lead)
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            policy = _session_policy(cur, tenant, actor)
            result = _read_page(cur,session,tenant,policy,lead,position,size)
        conn.commit()
    return result


def task_kommo_page(session, task_id, proof='', cursor=''):
    """Same cached history as the deal, re-proven from the current task each page."""
    from tenant_crm_relation_identity import lock_read_binding
    from tenant_dialog_compose_api import _offline_task_record
    from tenant_offline_task_deal_dialog import _current_deal
    tenant, actor = str(uuid.UUID(str(session['tenant_id']))), int(session['telegram_id'])
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            policy = _session_policy(cur,tenant,actor)
            if lock_read_binding(cur, tenant):
                raise TenantLinearError('Диалог недоступен.',404)

            def current():
                record = _offline_task_record(cur,policy.profile,task_id)
                return _current_deal(cur,policy,record[1],record[0]) if record else None

            relation = current()
            if not relation or relation[0]!='kommo':
                raise TenantLinearError('Диалог недоступен.',404)
            _, deal_id, exact = relation
            if proof and proof!=exact:
                raise TenantLinearError('Связь задачи со сделкой изменилась.',409)
            lead = int(deal_id)
            result = _read_page(cur,session,tenant,policy,lead,decode(cursor,session,lead),50 if proof else 1,
                                exact_kommo=True)
            if current()!=relation:
                raise TenantLinearError('Связь задачи со сделкой изменилась.',409)
        conn.commit()
    if not proof and not result['messages']:
        return {'dialogs':[]}
    dialog={'provider':'kommo','lead_id':deal_id,'channel_id':'','conversation_id':'',
            'channel_name':'Kommo','task_deal_cache_key':exact,'relation':'direct'}
    if not proof:
        return {'dialogs':[dialog]}
    return {**result,'dialog':dialog}
