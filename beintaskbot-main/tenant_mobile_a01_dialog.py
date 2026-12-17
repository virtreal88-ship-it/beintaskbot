import hashlib
import json
import os
"""Projection for the existing A01 WhatsApp wire format."""

import re

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, lock_session
from tenant_operator_access import access, assert_route

DIRECT_ADDRESS = re.compile(r'[^@\s]+@(?:s\.whatsapp\.net|lid)')


def public_dialog(row):
    return {'id': str(row['lead_id']), 'title': str(row.get('customer_name') or row.get('contact_name') or 'WhatsApp')[:240],
            'source': 'WhatsApp', 'unread': max(0, int(row.get('unread_count') or 0))}


def list_dialogs(connect, scope, token, offset):
    from tenant_operator_dialogs import listing

    with connect() as conn, conn.cursor() as cur:
        profile = lock_session(cur, scope, token)
    result = listing(profile, offset=offset, lifecycle='all', page_size=20, sources=('connect',))
    with connect() as conn, conn.cursor() as cur:
        fresh = lock_session(cur, scope, token)
        tenant, _, policy = access(cur, fresh)
        dialogs = []
        for row in result['dialogs']:
            if not DIRECT_ADDRESS.fullmatch(str(row.get('conversation_id') or '')):
                continue
            try:
                route = assert_route(cur, tenant, policy, 'connect', lead_id=row['lead_id'])
            except TenantLinearError as error:
                if error.status not in (403, 404):
                    raise
                continue
            if (str(route['connect_channel_id']), route['conversation_id']) == (str(row['channel_id']), row['conversation_id']):
                dialogs.append(public_dialog(row))
    return {'dialogs': dialogs, 'next_offset': result['next_offset']}


def authorized(cur, scope, token, lead, action):
    from tenant_connect_dialog_equivalence import canonical
    from tenant_connect_identity import conflicted

    profile = lock_session(cur, scope, token)
    tenant, _, policy = access(cur, profile, 'dialogs', action)
    row = assert_route(cur, tenant, policy, 'connect', lead_id=lead, action=action)
    address, source = row['conversation_id'], str(row['connect_channel_id'])
    if (int(row['lead_id']) != lead or not DIRECT_ADDRESS.fullmatch(address)
            or canonical(cur, tenant, source, address) != address or conflicted(cur, tenant, source, address)):
        raise Denied(404)
    return profile, ('connect', source, address, lead), row


def page_rows(cur, tenant, source, lead, before=None, count=20):
    channel = 'connect:' + source
    cursor = ''
    args = [tenant, lead, channel]
    if before:
        cur.execute("""SELECT COALESCE(happened_at,created_at) AS at FROM saas_crm_messages
            WHERE tenant_id=%s AND kommo_lead_id=%s AND channel=%s AND id=%s
              AND direction IN ('incoming','outgoing')""", (*args,before))
        mark = cur.fetchone()
        if not mark:
            raise Denied(404)
        cursor = ' AND (COALESCE(happened_at,created_at),id)<(%s,%s)'
        args.extend((mark['at'],before))
    cur.execute("""SELECT id::text,external_id,direction,body,message_type,happened_at,
                      COALESCE(happened_at,created_at) AS at,
                      (raw->'message_deleted'='true'::jsonb) AS deleted
               FROM saas_crm_messages
               WHERE tenant_id=%s AND kommo_lead_id=%s AND channel=%s
                 AND direction IN ('incoming','outgoing')""" + cursor + """
               ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT %s""", (*args,count+1))
    newest = cur.fetchall()
    next_before = newest[count-1]['id'] if len(newest)>count else None
    return list(reversed(newest[:count])), next_before


def draft_enabled():
    return os.environ.get('BEINONE_A01_DRAFT_ENABLED') == 'true'


def acceptance(cur, profile, route):
    from tenant_dialog_reply_draft import _review_acceptance, _route_context
    episode, revision = _review_acceptance(cur,profile['tenant_id'],profile['telegram_id'],route)
    _route_context(cur,profile,route,respect_schedule=False)
    return episode,int(revision)


def history(connect, scope, token, lead, before):
    with connect() as conn, conn.cursor() as cur:
        profile,route,row = authorized(cur,scope,token,lead,'view')
        rows,cursor = page_rows(cur,profile['tenant_id'],route[1],lead,before)
        result = {'dialog':public_dialog(row),'draft_only':True,'next_before':cursor,
                  'messages':[{'id':r['id'],'direction':r['direction'],
                               'text':str(r.get('body') or '')[:4000] if not r['deleted'] else '',
                               'kind':'deleted' if r['deleted'] else r['message_type'] or 'text',
                               'at':r['at'].isoformat()} for r in rows]}
        result['work'] = {'can_reply':False,'can_ai_draft':False,'reason':'read_only'}
    if not draft_enabled() or before:
        return result
    try:
        with connect() as conn, conn.cursor() as cur:
            _,current,_ = authorized(cur,scope,token,lead,'update')
            if current!=route or not draft_enabled():
                raise Denied(404)
            episode,revision = acceptance(cur,profile,route)
        result['work'].update(state='accepted',can_reply=True,can_ai_draft=True,
                              episode=episode,revision=revision,reason=None)
        result['draft_scopes'] = {'whatsapp':scope.digest('draft',f"{profile['tenant_id']}:{profile['telegram_id']}:{route[1]}:{lead}:{episode}")}
    except TenantLinearError as exc:
        if exc.status not in {403,404,409}:
            raise
    except Denied as exc:
        if exc.status != 404:
            raise
    with connect() as conn, conn.cursor() as cur:
        _,fresh,_ = authorized(cur,scope,token,lead,'view')
        if fresh != route:
            raise Denied(404)
    return result


def snapshot(rows):
    # Include content and tombstones so provider edits cannot publish a stale draft.
    return hashlib.sha256(json.dumps(rows,sort_keys=True,default=str).encode()).hexdigest()


def prepare_draft(connect, scope, token, lead, data):
    from tenant_dialog_reply_draft import draft

    if not draft_enabled():
        raise Denied(404)
    expected = (data['episode'], data['revision'])
    with connect() as conn, conn.cursor() as cur:
        profile,route,_ = authorized(cur,scope,token,lead,'update')
        if acceptance(cur,profile,route) != expected:
            raise Denied(409)
        rows,_ = page_rows(cur,profile['tenant_id'],route[1],lead,count=16)
        evidence = snapshot(rows)
    messages = [{**row,'happened_at':row['at'].isoformat()} for row in rows if not row['deleted']]

    def verify(cur, tenant, actor):
        try:
            if (str(tenant),int(actor)) != (profile['tenant_id'],profile['telegram_id']) or not draft_enabled():
                raise Denied(404)
            current_profile,current,_ = authorized(cur,scope,token,lead,'update')
            if current_profile != profile or current != route or acceptance(cur,current_profile,route) != expected:
                raise Denied(409)
        except Denied as error:
            raise TenantLinearError('a01_draft_context_changed',error.status) from None
        fresh,_ = page_rows(cur,profile['tenant_id'],route[1],lead,count=16)
        if snapshot(fresh) != evidence:
            raise TenantLinearError('a01_draft_context_changed',409)

    try:
        response=draft(profile,{'action':'reply_draft','provider':'connect','channel_id':route[1],
            'conversation_id':route[2],'lead_id':lead,'request_id':data['request_id']},native_guard=verify,
            native_messages=messages)
    except TenantLinearError as exc:
        if str(exc)=='ai_native_tools_require_browser':
            return {'status':'browser_required'}
        raise
    if response.get('approval_required') or response.get('tool_operations'):
        raise Denied(409)
    text=response.get('text')
    if not isinstance(text,str) or not 0<len(text.strip())<=2000:
        return {'status':'unavailable'}
    with connect() as conn, conn.cursor() as cur:
        verify(cur,profile['tenant_id'],profile['telegram_id'])
    return {'status':'ready','text':text}
