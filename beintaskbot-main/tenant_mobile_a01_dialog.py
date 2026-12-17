import hashlib
import json
import os
"""Projection for the existing A01 WhatsApp wire format."""

import re
from datetime import datetime
from uuid import UUID

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, lock_session
from tenant_operator_access import access, assert_route

DIRECT_ADDRESS = re.compile(r'[^@\s]+@(?:s\.whatsapp\.net|lid)')


def public_dialog(row):
    return {'id': str(row['lead_id']), 'title': str(row.get('customer_name') or row.get('contact_name') or 'WhatsApp')[:240],
            'source': 'WhatsApp', 'unread': max(0, int(row.get('unread_count') or 0))}


def _list_time(value):
    try:
        at = value if isinstance(value, datetime) else datetime.fromisoformat(value)
        return at.isoformat() if at.tzinfo is not None else None
    except (TypeError, ValueError):
        return None


def _authorized_previews(cur, tenant, listed):
    # Reuse exact message IDs from the authorized list. Never widen to history
    # or copies attached through an alternate lead, and never show tombstones.
    requested = []
    for row in listed:
        try:
            ident = str(UUID(str(row.get('last_message_id') or '')))
        except ValueError:
            continue
        requested.append((row['lead_id'], 'connect:' + str(row['channel_id']), ident))
    if not requested:
        return {}
    leads, channels, ids = map(list, zip(*requested))
    cur.execute("""SELECT m.kommo_lead_id AS lead_id, m.channel, m.id::text AS id, LEFT(m.body, 240) AS body
        FROM unnest(%s::bigint[],%s::text[],%s::uuid[]) AS wanted(lead,channel,id)
        JOIN saas_crm_messages m ON (m.kommo_lead_id,m.channel,m.id)=(wanted.lead,wanted.channel,wanted.id)
        WHERE m.tenant_id=%s AND m.direction IN ('incoming','outgoing')
          AND COALESCE(m.message_type,'text')='text'
          AND m.raw->'message_deleted' IS DISTINCT FROM 'true'::jsonb""", (leads,channels,ids,tenant))
    return {(row['lead_id'],row['channel'],row['id']): ' '.join((row['body'] or '').split())[:160] for row in cur.fetchall()}


def list_dialogs(connect, scope, token, offset, filters=None, group_scope=None):
    from tenant_operator_dialogs import listing
    from tenant_mobile_a01_groups import GROUP, enabled as groups_enabled, list_group

    with connect() as conn, conn.cursor() as cur:
        profile = lock_session(cur, scope, token)
    if filters is None:
        result=listing(profile,offset=offset,lifecycle='all',page_size=20,sources=('connect',))
    else:
        from tenant_mobile_a01_filters import local_authority, listing_args
        if local_authority(connect,scope,token,filters,'whatsapp')!=profile:
            raise Denied(404)
        if group_scope != groups_enabled():
            raise Denied(409)
        result=listing(profile,offset=offset,page_size=20,native_groups=group_scope,
                       **listing_args('whatsapp',filters,None))
    with connect() as conn, conn.cursor() as cur:
        fresh = lock_session(cur, scope, token)
        tenant, _, policy = access(cur, fresh)
        listed = []
        groups = {}
        for row in result['dialogs']:
            address = str(row.get('conversation_id') or '')
            if groups_enabled() and GROUP.fullmatch(address):
                group = list_group(cur, fresh, row)
                if group:
                    groups[row['lead_id']]=group
                    listed.append(row)
                continue
            if not DIRECT_ADDRESS.fullmatch(address):
                continue
            try:
                from tenant_mobile_a01_work import enabled, exact as work_route
                if filters is not None and enabled() and (row.get('owner_overview_read_only')
                        or row.get('search_overview_read_only')):
                    _,_,route,_,_=work_route(cur,scope,token,row['lead_id'],observe_owner=True)
                else:
                    route=assert_route(cur,tenant,policy,'connect',lead_id=row['lead_id'])
            except (Denied,TenantLinearError) as error:
                if error.status not in (403, 404):
                    raise
                continue
            if (str(route['connect_channel_id']), route['conversation_id']) == (str(row['channel_id']), row['conversation_id']):
                listed.append(row)
        previews = _authorized_previews(cur, tenant, [r for r in listed if r['lead_id'] not in groups])
        dialogs = [{**(groups[row['lead_id']] if row['lead_id'] in groups else public_dialog(row)),
                    'at':_list_time(row.get('last_message_at')),
                    'preview':('' if row['lead_id'] in groups else previews.get((row['lead_id'],'connect:'+str(row['channel_id']),row.get('last_message_id')),''))}
                   for row in listed]
    payload={'dialogs':dialogs,'next_offset':result['next_offset']}
    if filters is not None:
        from tenant_mobile_a01_filters import local_authority, next_page
        if local_authority(connect,scope,token,filters,'whatsapp')!=profile:
            raise Denied(404)
        for dialog,row in zip(dialogs,listed):
            dialog['new_company']=bool(row.get('new_companies'))
            dialog['work_state']=(row.get('lifecycle') or {}).get('state')
            if row.get('owner_overview_read_only') or row.get('search_overview_read_only'):
                dialog['read_only']=True
        if group_scope != groups_enabled():
            raise Denied(409)
        payload['next_before']=next_page(scope,token,'whatsapp',[profile['tenant_id'],profile['telegram_id'],group_scope],
                                         filters,payload.pop('next_offset'))
        payload['agents']=result.get('agents',[])
    return payload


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


def page_rows(cur, tenant, source, lead, before=None, count=20, *, records=False):
    channel = 'connect:' + source
    cursor = ''
    directions = "direction IN ('incoming','outgoing')"
    if records:
        from tenant_mobile_a01_recordings import match_recording
        directions = '(' + directions + " OR (direction='system' AND message_type='call_recording' AND EXISTS (" + match_recording + ')))'
    args = [tenant, lead, channel]
    where = ' WHERE tenant_id=%s AND kommo_lead_id=%s AND channel=%s AND ' + directions
    if before:
        cur.execute('SELECT COALESCE(happened_at,created_at) AS at FROM saas_crm_messages m'
                    + where + ' AND id=%s', (*args,before))
        mark = cur.fetchone()
        if not mark:
            raise Denied(404)
        cursor = ' AND (COALESCE(happened_at,created_at),id)<(%s,%s)'
        args.extend((mark['at'],before))
    cur.execute("""SELECT id::text,external_id,direction,body,message_type,happened_at,
                      COALESCE(happened_at,created_at) AS at,
                      (raw->'message_deleted'='true'::jsonb) AS deleted
               FROM saas_crm_messages m""" + where + cursor + """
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
    from tenant_mobile_a01_work import enabled as write_enabled,history_work
    may_write=write_enabled()
    with connect() as conn, conn.cursor() as cur:
        if may_write:
            profile,route,row,work=history_work(cur,scope,token,lead)
        else:
            profile,route,row = authorized(cur,scope,token,lead,'view')
            work={'can_reply':False,'can_ai_draft':False,'reason':'read_only'}
        from tenant_mobile_a01_recordings import ready, project
        records = ready(cur)
        if records and may_write:
            try:
                _,record_route,_=authorized(cur,scope,token,lead,'view')
                records=record_route==route
            except (Denied,TenantLinearError) as error:
                if error.status not in (403,404,409):
                    raise
                records=False
        rows,cursor = page_rows(cur,profile['tenant_id'],route[1],lead,before,records=records)
        result = {'dialog':public_dialog(row),'draft_only':not may_write,'next_before':cursor,
                  'messages':[{'id':r['id'],'direction':r['direction'],
                               'text':str(r.get('body') or '')[:4000] if not r['deleted'] else '',
                               'kind':'deleted' if r['deleted'] else r['message_type'] or 'text',
                               'at':r['at'].isoformat()} for r in rows]}
        from tenant_mobile_a01_media import enrich
        enrich(cur, profile, route, result['messages'])
        if records:
            project(cur,profile,route,result['messages'])
        from tenant_mobile_a01_menu import available as menu_available
        if not before and menu_available(cur,scope,token,lead):
            result['dialog_menu_available']=True
        from tenant_mobile_a01_message_actions import flags
        flags(cur, profile, route, work, result['messages'])
        from tenant_mobile_a01_upload import capabilities as upload_capabilities
        work.update(upload_capabilities(cur, profile, route, work))
        result['work']=work
        if before is None:
            from tenant_mobile_a01_crm import enabled as crm_enabled
            if crm_enabled():
                from tenant_member_access import hidden_module_pages
                from tenant_policy import TenantPolicy
                from tenant_scoped_access_store import read_access_profile
                current = read_access_profile(cur, profile['tenant_id'], profile['telegram_id'])
                if current and 'dialogs' not in hidden_module_pages(TenantPolicy(current)):
                    result['crm_panel'] = True
    if not draft_enabled() or before:
        return result
    try:
        with connect() as conn, conn.cursor() as cur:
            _,current,_ = authorized(cur,scope,token,lead,'update')
            if current!=route or not draft_enabled():
                raise Denied(404)
            episode,revision = acceptance(cur,profile,route)
        if may_write and (work.get('episode'),work.get('revision'))!=(episode,revision):
            raise Denied(409)
        result['work'].update(state='accepted',can_ai_draft=True,episode=episode,revision=revision)
        if not may_write:
            result['work'].update(can_reply=True,reason=None)
        result['draft_scopes'] = {'whatsapp':scope.digest('draft',f"{profile['tenant_id']}:{profile['telegram_id']}:{route[1]}:{lead}:{episode}")}
    except TenantLinearError as exc:
        if exc.status not in {403,404,409}:
            raise
    except Denied as exc:
        if exc.status != 404:
            raise
    with connect() as conn, conn.cursor() as cur:
        if may_write:
            _,fresh,_,latest=history_work(cur,scope,token,lead)
            if (latest.get('episode'),latest.get('revision'))!=(work.get('episode'),work.get('revision')):
                raise Denied(409)
        else:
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
