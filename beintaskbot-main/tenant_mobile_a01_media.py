"""Read-only A01 WhatsApp attachment and quote projection."""
import logging
import re
from uuid import UUID

from aiohttp import web

from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lead_id
from worker_crm_capacity import dialog_io

PROVIDER_ID = re.compile(r'[A-Za-z0-9_-]{5,200}')
TYPES = {'image': 'image', 'photo': 'image', 'audio': 'audio', 'voice': 'audio',
         'ptt': 'audio', 'voice_message': 'audio', 'video': 'video', 'document': 'document',
         'file': 'document'}
EXACT = """tenant_id=%s::uuid AND kommo_lead_id=%s AND channel=%s
           AND direction IN ('incoming','outgoing')
           AND raw->'message_deleted' IS DISTINCT FROM 'true'::jsonb
           AND raw->'conversationIdentityConflict' IS DISTINCT FROM 'true'::jsonb
           AND (NULLIF(raw->>'_crm_provider_conversation_id','') IS NULL OR raw->>'_crm_provider_conversation_id'=%s)
           AND (NULLIF(raw->>'conversationId','') IS NULL OR raw->>'conversationId'=%s)"""
FIELDS = 'id::text,external_id,channel,direction,body,media_url,message_type,raw,COALESCE(happened_at,created_at) AS at'


def _args(profile, route):
    return (profile['tenant_id'], route[3], 'connect:' + route[1], route[2], route[2])


def _hidden(cur, profile):
    from tenant_member_access import hidden_module_pages
    from tenant_operator_access import access
    _, _, policy = access(cur, profile, 'dialogs', 'view')
    return 'dialogs' in hidden_module_pages(policy)


def _message_id(value):
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError):
        raise Denied(400) from None


def _one(cur, profile, route, message, *, lock=False):
    cur.execute('SELECT ' + FIELDS + ' FROM saas_crm_messages WHERE ' + EXACT + ' AND id=%s::uuid' + (' FOR SHARE' if lock else ''),
                (*_args(profile, route), message))
    return cur.fetchone()


def _original(cur, profile, route, reply):
    raw = reply.get('raw') or {}
    target = raw.get('quotedExternalMessageId') if isinstance(raw, dict) else None
    if not isinstance(target, str) or not PROVIDER_ID.fullmatch(target):
        return None
    cur.execute('SELECT ' + FIELDS + ' FROM saas_crm_messages WHERE ' + EXACT + """
                AND raw->>'externalMessageId'=%s
                AND (COALESCE(happened_at,created_at),id)<(%s,%s::uuid) LIMIT 2""",
                (*_args(profile, route), target, reply['at'], reply['id']))
    found = cur.fetchall()
    return found[0] if len(found) == 1 else None


def _render(row):
    raw = row.get('raw') or {}
    raw = raw if isinstance(raw, dict) else {}
    kind = row.get('message_type') or 'text'
    kind = TYPES.get(kind, kind)
    value = {'id': row['id'], 'direction': row['direction'], 'text': str(row.get('body') or '')[:4000],
             'kind': kind, 'at': row['at'].isoformat()}
    if kind in TYPES and str(row.get('external_id') or '').startswith('connect:'):
        from tenant_operator_dialogs import _media_filename, _media_size
        try:
            UUID(row['external_id'].removeprefix('connect:'))
        except ValueError:
            pass
        else:
            media = {'kind': TYPES[kind]}
            filename, size = _media_filename(raw), _media_size(raw)
            if filename:
                media['filename'] = filename
            if size is not None:
                media['size_bytes'] = size
            value.update(media=media, media_available=True)
    status = raw.get('status')
    if value['direction'] == 'outgoing' and isinstance(status, str):
        if status in {'pending', 'retrying', 'unknown', 'failed', 'sent', 'delivered', 'read'}:
            value['delivery'] = status
        elif status in {'accepted', 'queued', 'sending', 'reserved'}:
            value['delivery'] = 'pending'
    return value


def enrich(cur, profile, route, messages):
    if not messages or _hidden(cur, profile):
        return
    ids = [m['id'] for m in messages if m['kind'] != 'deleted']
    cur.execute('SELECT ' + FIELDS + ' FROM saas_crm_messages WHERE ' + EXACT + ' AND id=ANY(%s::uuid[])',
                (*_args(profile, route), ids))
    by_id = {row['id']: row for row in cur.fetchall()}
    for message in messages:
        row = by_id.get(message['id'])
        if not row:
            continue
        message.update(_render(row))
        original = _original(cur, profile, route, row)
        if original:
            quote = _render(original)
            message['quoted'] = {key: quote[key] for key in ('id', 'text', 'kind')}


def _view(cur, scope, token, lead):
    # Match the existing A01 history reader, including its explicitly scoped
    # owner-observer branch. This does not confer any update/send permission.
    from tenant_mobile_a01_dialog import authorized
    from tenant_mobile_a01_work import enabled, exact
    if enabled():
        profile, route, row, _policy, _observer = exact(cur, scope, token, lead, observe_owner=True)
        return profile, route, row
    return authorized(cur, scope, token, lead, 'view')


def quoted_window(connect, scope, token, lead, reply_id):
    from tenant_mobile_a01_dialog import public_dialog
    with connect() as conn, conn.cursor() as cur:
        profile, route, dialog = _view(cur, scope, token, lead)
        if _hidden(cur, profile):
            raise Denied(404)
        reply = _one(cur, profile, route, reply_id)
        anchor = _original(cur, profile, route, reply) if reply else None
        if not anchor:
            raise Denied(404)
        cur.execute('SELECT ' + FIELDS + ' FROM saas_crm_messages WHERE ' + EXACT + """
                    AND (COALESCE(happened_at,created_at),id)<=(%s,%s::uuid)
                    ORDER BY COALESCE(happened_at,created_at) DESC,id DESC LIMIT 21""",
                    (*_args(profile, route), anchor['at'], anchor['id']))
        rows = cur.fetchall()
        return {'dialog': public_dialog(dialog), 'anchor_message_id': anchor['id'],
                'messages': [_render(r) for r in reversed(rows[:20])],
                'next_before': rows[19]['id'] if len(rows) > 20 else None}


def _attachment(connect, scope, token, lead, message):
    from tenant_connect_transport import connect_route
    with connect() as conn, conn.cursor() as cur:
        profile, route, _ = _view(cur, scope, token, lead)
        if _hidden(cur, profile):
            raise Denied(404)
        row = _one(cur, profile, route, message)
        rendered = _render(row) if row else {}
        if not rendered.get('media'):
            raise Denied(404)
        transport = connect_route(cur, profile['tenant_id'], lead, historical_read=True)
        if (not transport or (transport['channel_id'], transport['conversation_id']) != route[1:3]):
            raise Denied(404)
        row['message_type'] = rendered['media']['kind']
        exact = {'channel_id': route[1], 'conversation_id': route[2]}
        item = {'provider': 'connect', 'row': row, 'route': transport,
                'message_id': str(UUID(row['external_id'].removeprefix('connect:')))}
        return profile, lead, message, exact, item


def register_media(app, *, gate, connect):
    from tenant_chat_attachment_api import handler

    @gate
    async def attachment(request, scope):
        if request.query:
            raise Denied(400)
        lead, message = lead_id(request.match_info['lead']), _message_id(request.match_info['message'])
        token = bearer(request)
        from tenant_mobile_a01_groups import enabled as groups_enabled
        if groups_enabled():
            from tenant_mobile_a01_groups import is_group, attachment as group_attachment
            if await dialog_io.run(is_group,connect,scope,token,lead):
                return await group_attachment(request,scope,connect,lead,message,combined=False)

        from tenant_mobile_a01_recordings import response as recording_response
        recording=await recording_response(request,scope,connect,token,lead,message)
        if recording is not None:
            return recording

        async def authority(_request):
            try:
                return await dialog_io.run(_attachment, connect, scope, token, lead, message)
            except Denied as exc:
                from tenant_linear_policy import TenantLinearError
                raise TenantLinearError('Attachment unavailable', exc.status) from None

        if request.method == 'HEAD':
            await dialog_io.run(_attachment, connect, scope, token, lead, message)
            return web.Response(status=204, headers=HEADERS)
        serve = handler(None, None, logging.getLogger(__name__), native_authority=authority)
        return await serve(request)

    @gate
    async def quoted(request, scope):
        if request.query:
            raise Denied(400)
        from tenant_mobile_a01_groups import physical_if_group
        token,lead,message = bearer(request),lead_id(request.match_info['lead']),_message_id(request.match_info['message'])
        result = await dialog_io.run(lambda:physical_if_group(connect,scope,token,lead,quote=message))
        if result is None:
            result = await dialog_io.run(quoted_window,connect,scope,token,lead,message)
        return web.json_response(result, headers=HEADERS)

    app.router.add_get(PREFIX + '/dialogs/{lead}/media/{message}', attachment)
    app.router.add_get(PREFIX + '/dialogs/{lead}/history/quoted/{message}', quoted, allow_head=False)
