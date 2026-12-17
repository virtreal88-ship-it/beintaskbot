"""Native direct WhatsApp quote and reaction commands, fenced by current episode."""
from aiohttp import web

from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lead_id
from tenant_mobile_a01_media import EXACT, FIELDS, PROVIDER_ID, _args, _hidden, _message_id, _one, _render
from worker_crm_capacity import dialog_io


def _transport(cur, profile, route, *, native_only=False):
    from tenant_connect_transport import quoted_once_scope
    from tenant_chat_send_store import connect_route

    transport = connect_route(cur, profile['tenant_id'], route[3])
    if (not transport or (transport['channel_id'], transport['conversation_id']) != route[1:3]
            or not (transport.get('native') or not native_only and quoted_once_scope(profile['tenant_id'], route[1]))):
        raise Denied(404)
    return transport


def lock_episode(cur, profile, route, episode, revision):
    # The lifecycle writer locks this same row before changing the assignment
    # or episode. Re-read the expected episode under lock through dispatch.
    cur.execute("""SELECT 1 AS present FROM saas_dialog_workflows
      WHERE tenant_id=%s::uuid AND channel_id=%s::uuid AND conversation_id=%s
        AND id=%s::uuid AND revision=%s AND state='accepted' AND operator_id=%s FOR SHARE""",
                (profile['tenant_id'],route[1],route[2],episode,revision,profile['telegram_id']))
    if not cur.fetchone():
        raise Denied(409)


def quote_proof(cur, profile, route, message):
    from tenant_mobile_a01_work import rich_enabled
    if not rich_enabled() or _hidden(cur, profile):
        raise Denied(404)
    transport = _transport(cur, profile, route)
    row = _one(cur, profile, route, message, lock=True)
    raw = (row or {}).get('raw') or {}
    provider = raw.get('externalMessageId') if isinstance(raw, dict) else None
    if not isinstance(provider, str) or not PROVIDER_ID.fullmatch(provider):
        raise Denied(404)
    native = transport.get('native') or {}
    return (provider, native.get('gateway_id'), (native.get('scope') or {}).get('generation'))


def flags(cur, profile, route, work, messages):
    from tenant_mobile_a01_work import rich_enabled
    if not rich_enabled() or not work.get('can_reply') or _hidden(cur, profile):
        return
    try:
        transport = _transport(cur, profile, route)
    except Denied:
        return
    from tenant_whatsapp_native_reactions import _enabled as reactions_enabled, _target, attach
    reaction_rows = []
    may_react = bool(transport.get('native')) and reactions_enabled()
    ids = [message['id'] for message in messages if message['kind'] != 'deleted']
    cur.execute('SELECT ' + FIELDS + ' FROM saas_crm_messages WHERE ' + EXACT + ' AND id=ANY(%s::uuid[])',
                (*_args(profile,route),ids))
    by_id = {row['id']:row for row in cur.fetchall()}
    for message in messages:
        row = by_id.get(message['id'])
        raw = (row or {}).get('raw') or {}
        target = raw.get('externalMessageId') if isinstance(raw, dict) else None
        if isinstance(target, str) and PROVIDER_ID.fullmatch(target):
            message['quote_available'] = True
        if row and may_react:
            row.update(source_channel_id=route[1], source_conversation_id=route[2])
            exact_target = _target(row)
            if exact_target and exact_target['chat'] == route[2]:
                reaction_rows.append(row)
    if reaction_rows:
        attach(cur, profile['tenant_id'], reaction_rows)
        projections = {r['id']:r for r in reaction_rows}
        for message in messages:
            row = projections.get(message['id'])
            if row:
                message.update(reaction_available=row['wa_reaction_available'],
                               reaction=row['wa_reaction'],reactions=row['wa_peer_reactions'])


def quote_result(result, request_id):
    if result.get('delivery_phase') == 'not_sent' or result.get('state') == 'blocked':
        status = 'blocked'
    elif result.get('provider_accepted') is True:
        status = 'sent'
    else:
        status = 'unknown'
    reply = {'status':status,'request_id':request_id}
    if result.get('delivery_state') in {'pending','retrying','unknown','failed','sent','delivered','read'}:
        reply['delivery_state'] = result['delivery_state']
    return reply


def _draft_quote(connect, scope, token, lead, message, episode):
    from tenant_mobile_a01_work import _reply_profile, _work, exact
    with connect() as conn, conn.cursor() as cur:
        profile, route, _, policy, _ = exact(cur, scope, token, lead, action='update')
        work = _work(cur, profile, route, policy, False)
        profile, route = _reply_profile(cur, scope, token, lead, episode, work['revision'])
        lock_episode(cur, profile, route, episode, work['revision'])
        quote_proof(cur, profile, route, message)
        value = _render(_one(cur, profile, route, message))
        return {key:value[key] for key in ('id','text','kind')}


def _quote_status_context(connect, scope, token, lead, request):
    from tenant_mobile_a01_login import lock_session
    with connect() as conn, conn.cursor() as cur:
        profile = lock_session(cur, scope, token)
        cur.execute("""SELECT route,state,message_id FROM saas_chat_send_receipts
          WHERE tenant_id=%s::uuid AND actor_id=%s AND lead_id=%s AND request_id=%s::uuid""",
                    (profile['tenant_id'],profile['telegram_id'],lead,request))
        row = cur.fetchone()
        stored = row and row['route']
        if not stored or not stored.get('a01_quote_context') or not stored.get('quote_message_id'):
            raise Denied(404)
        data = {**stored['a01_quote_context'], 'quote_message_id':stored['quote_message_id']}
        return row, data


async def _quote_status(connect, scope, token, lead, request):
    from tenant_mobile_a01_work import prepare_reply
    from tenant_chat_send_store import quoted_status_credentials
    from tenant_connect_transport import quoted_delivery_status
    from tenant_platform import TenantPlatformError
    row, data = await dialog_io.run(_quote_status_context, connect, scope, token, lead, request)
    profile, route, check = await dialog_io.run(prepare_reply, connect, scope, token, lead, data)
    stored = row['route']
    command = {'lead_id':lead,'quote_message_id':data['quote_message_id'],
               'quote_channel_id':route[1],'quote_conversation_id':route[2]}
    item = {'key':(profile['tenant_id'],profile['telegram_id'],request),'connection':list(route[:3]),
            'command':command,'quote':stored['quoted_external_message_id'],'a01_guard':check}
    if row['state'] == 'blocked':
        return quote_result({'state':'blocked'}, request)
    credentials = await dialog_io.run(quoted_status_credentials, item)
    try:
        value = await dialog_io.run(quoted_delivery_status, credentials,row['message_id'],request,item['quote'])
    except TenantPlatformError:
        return quote_result({}, request)
    # A receipt lookup never performs a second provider submission, writes a
    # local message, or discloses an internal provider message key.
    await dialog_io.run(quoted_status_credentials, item)
    return quote_result(value,request)


def _reaction_command(connect, scope, token, lead, request_id, data=None):
    from tenant_linear_policy import TenantLinearError
    from tenant_mobile_a01_login import lock_session
    from tenant_mobile_a01_work import _reply_profile, rich_enabled
    from tenant_whatsapp_native_reactions import _target, send, status

    with connect() as conn, conn.cursor() as cur:
        session = lock_session(cur, scope, token)

    def guard(cur, candidate_lead, message, selected, provider_key, context):
        try:
            if not rich_enabled() or candidate_lead != lead:
                raise Denied(404)
            profile, route = _reply_profile(cur, scope, token, lead, context['episode'], context['revision'])
            if profile != session or _hidden(cur, profile):
                raise Denied(404)
            lock_episode(cur, profile, route, context['episode'], context['revision'])
            transport = _transport(cur, profile, route, native_only=True)
            if (selected['channel_id'], selected['conversation_id'], selected.get('native')) != (
                    route[1], route[2], transport.get('native')):
                raise Denied(409)
            row = _one(cur, profile, route, message, lock=True)
            if not row:
                raise Denied(404)
            row.update(source_channel_id=route[1], source_conversation_id=route[2])
            bound = _target(row)
            if not bound or bound['chat'] != route[2] or bound['key'] != provider_key:
                raise Denied(409)
        except Denied as exc:
            raise TenantLinearError('reaction_scope_changed', exc.status) from None

    result = (send(session,lead,data['message_id'],request_id,data['emoji'],native_guard=guard,
                   native_context={'episode':data['episode'],'revision':data['revision']})
              if data is not None else status(session,lead,request_id,native_guard=guard))
    return {'state':result['state'],'emoji':result['emoji'],'request_id':request_id}


def register_actions(app, *, gate, connect):
    from tenant_mobile_a01_work import rich_enabled

    @gate
    async def draft_quote(request, scope):
        if not rich_enabled():
            raise Denied(404)
        if sorted(request.query) != ['episode','message_id']:
            raise Denied(400)
        result = await dialog_io.run(_draft_quote, connect, scope, bearer(request),
                                     lead_id(request.match_info['lead']), _message_id(request.query['message_id']),
                                     _message_id(request.query['episode']))
        return web.json_response(result,headers=HEADERS)

    @gate
    async def reply_status(request,scope):
        if not rich_enabled():
            raise Denied(404)
        if list(request.query) != ['request_id']:
            raise Denied(400)
        result = await _quote_status(connect, scope, bearer(request), lead_id(request.match_info['lead']),
                                     _message_id(request.query['request_id']))
        return web.json_response(result,headers=HEADERS)

    @gate
    async def reaction(request, scope):
        if not rich_enabled():
            raise Denied(404)
        if request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding'):
            raise Denied(403)
        if (request.query or request.content_type!='application/json' or request.content_length is None
                or not 0<request.content_length<=1024):
            raise Denied(400)
        from tenant_mobile_a01_work import _id
        from tenant_whatsapp_native_reactions import EMOJI
        try:
            data = await request.json()
            if (not isinstance(data,dict) or set(data) != {'message_id','emoji','request_id','episode','revision'}
                    or type(data['revision']) is not int or not 0<=data['revision']<2**63
                    or not isinstance(data['emoji'],str) or data['emoji'] not in EMOJI | {''}):
                raise Denied(400)
            request_id = _id(data['request_id'],require_v4=True)
            data['message_id'],data['episode'] = _id(data['message_id']),_id(data['episode'])
        except (ValueError,TypeError) as exc:
            raise Denied(400) from exc
        result = await dialog_io.run(_reaction_command,connect,scope,bearer(request),
                                     lead_id(request.match_info['lead']),request_id,data)
        return web.json_response(result,headers=HEADERS)

    @gate
    async def reaction_status(request, scope):
        if not rich_enabled():
            raise Denied(404)
        if list(request.query) != ['request_id']:
            raise Denied(400)
        result = await dialog_io.run(_reaction_command,connect,scope,bearer(request),
                                     lead_id(request.match_info['lead']),_message_id(request.query['request_id']))
        return web.json_response(result,headers=HEADERS)

    app.router.add_post(PREFIX+'/dialogs/{lead}/reaction',reaction)
    app.router.add_get(PREFIX+'/dialogs/{lead}/reaction/status',reaction_status,allow_head=False)
    app.router.add_get(PREFIX+'/dialogs/{lead}/draft-quote',draft_quote,allow_head=False)
    app.router.add_get(PREFIX+'/dialogs/{lead}/reply/status',reply_status,allow_head=False)
