"""Prepare, check source and authority, checkpoint, send once, record receipt."""
import asyncio
from tenant_chat_send_policy import command, resolve_route
from tenant_chat_send_store import dispatch_guarded, reserve, mark_sending, finish, quoted_status_credentials, record_quoted_delivery, accept_quoted_lookup
from tenant_chat_send_provider import send
from tenant_policy import TenantPolicy
from tenant_linear_policy import TenantLinearError
from tenant_connect_transport import ConnectPreflightError, send as send_connect, record_outbound as record_connect_outbound, quoted_delivery_status, quoted_once_scope


async def run(session, data, request, wait_slot, logger, *, native_guard=None, native_context=None):
    try:
        normalized=command(data)
        if native_guard is not None:
            normalized['a01_context']=native_context
            item=await asyncio.to_thread(reserve,session,normalized,native_guard=native_guard)
            item['a01_guard']=native_guard
        else:
            item=await asyncio.to_thread(reserve,session,normalized)
    except TenantLinearError as error:
        if isinstance(data,dict) and data.get('quote_message_id') and getattr(error,'delivery_phase',None)!='not_sent':
            error.keep_request=True
        raise
    scoped_quote=bool(item.get('quote') and item.get('connection',[None])[0]=='connect' and (item.get('native') or quoted_once_scope(item['key'][0],item['connection'][1])))
    if item.get('check_only'):
        # Timeout/inflight recovery is a GET, never another provider POST.
        status=await _quoted_status(item,None)
        if status.get('message_id') and status.get('provider_accepted'):
            await asyncio.to_thread(accept_quoted_lookup,item,status['message_id'])
        return {'state':'accepted' if status.get('provider_accepted') else 'unknown',**status}
    if 'cached_result' in item:
        if scoped_quote:
            return {**item['cached_result'],**await _quoted_status(item,item['cached_result']['message_id'])}
        return item['cached_result']
    external_started = False
    try:
        tenant, _, _ = item['key']
        lead_id = item['command']['lead_id']
        is_connect = item['connection'][0] == 'connect'
        if is_connect:
            route = {'origin': 'connect'}
            profile, credentials = await asyncio.to_thread(mark_sending, item, route)
            if credentials.get('native') and item.get('quote'):scoped_quote=True
        else:
            async with asyncio.timeout(45):
                route = await resolve_route(tenant, lead_id, request)
                live = await request(tenant, 'GET', f'leads/{lead_id}')
            profile, credentials = await asyncio.to_thread(mark_sending, item, route)
            if int(live.get('id') or 0) != lead_id or not TenantPolicy(profile).can_read_kommo_chat({
                **live, 'tenant_id': tenant, 'kommo_lead_id': lead_id}):
                raise TenantLinearError('Sövdələşmənin icraçısı və ya mərhələsi dəyişib.', 403)
        external_started = True
        message_id = await asyncio.to_thread(dispatch_guarded, item, credentials, send_connect, item['command']['text'], item['command']['request_id'], return_receipt=True, **({'quoted_message_id':item['quote']} if item.get('quote') else {})) if is_connect else await asyncio.to_thread(dispatch_guarded, item, credentials, send, route, item['command']['text'], wait_slot)
        receipt = message_id.get('receipt') if isinstance(message_id,dict) else None
        if isinstance(message_id,dict): message_id=message_id['message_id']
        if is_connect and not scoped_quote:
            await asyncio.to_thread(record_connect_outbound, tenant, lead_id, credentials, item['command']['text'], message_id, author=profile.get('display_name') or str(profile['telegram_id']), actor=profile['telegram_id'], **({'receipt':receipt} if receipt else {}), **({'quoted_message_id':item['quote']} if item.get('quote') else {}))
        await asyncio.to_thread(finish, item, 'accepted', message_id)
        return {'state':'accepted','message_id':message_id,'origin':route['origin'],**(await _quoted_status(item,message_id) if scoped_quote else {})}
    except TenantLinearError:
        await asyncio.to_thread(finish, item, 'blocked')
        raise
    except Exception as failure:
        if is_connect and isinstance(failure, ConnectPreflightError) and failure.code == 'conversation_identity_conflict':
            await asyncio.to_thread(finish, item, 'blocked')
            error = TenantLinearError('Mesaj göndərilmədi. WhatsApp dialoqunun nömrə və LID tarixçələri arasında ziddiyyət var. Administrator dialoq bağlantısını yoxlamalıdır.', 409)
            error.keep_request = False
            raise error from None
        if (is_connect and item.get('quote') and isinstance(failure, ConnectPreflightError)
                and failure.code in {'quoted_source_scope_conflict', 'quoted_message_unavailable'}):
            await asyncio.to_thread(finish, item, 'blocked')
            return {'state': 'blocked', 'quote_protocol': True, 'delivery_state': 'failed',
                    'delivery_phase': 'not_sent', 'provider_accepted': False, 'retry_safe': True,
                    'error_code': failure.code}
        try:
            await asyncio.to_thread(finish, item, 'unknown' if external_started else 'blocked')
        except Exception:
            logger.error('Tenant chat receipt persistence failed; no retry')
        logger.warning('Tenant chat send unavailable; no automatic retry')
        error = TenantLinearError('Nəticə məlum deyil. Yenidən göndərməyin; Kommo-da yoxlayın.' if external_started else 'Mesaj göndərilmədi. Çat mənbəyini və Kommo bağlantısını yoxlayın.', 503)
        error.keep_request = external_started
        if external_started and is_connect and credentials.get('verify_group_membership'):
            error.delivery_phase = 'unknown'
        raise error from None


async def _quoted_status(item,message_id):
    try:
        credentials=await asyncio.to_thread(quoted_status_credentials,item)
        credentials={**credentials,'tenant_id':item['key'][0]}
        status=await asyncio.to_thread(quoted_delivery_status,credentials,message_id,item['command']['request_id'],item['quote'])
        if item.get('a01_guard') is not None:
            current = await asyncio.to_thread(quoted_status_credentials, item)
            if {**current, 'tenant_id':item['key'][0]} != credentials:
                return {'quote_protocol':True,'delivery_state':'unknown','provider_accepted':False,'delivered':False,'retry_safe':False}
        if status.get('message_id'):
            if status.get('provider_accepted'):
                await asyncio.to_thread(record_connect_outbound,item['key'][0],item['command']['lead_id'],credentials,item['command']['text'],status['message_id'],author=(item.get('profile') or {}).get('display_name') or str(item['key'][1]),actor=item['key'][1],quoted_message_id=item['quote'],**({'receipt':{
                    '_crm_native_send_receipt':True,'channelId':credentials['channel_id'],'conversationId':credentials['conversation_id'],
                    'externalMessageId':status['provider_message_id'],'fromMe':True}} if credentials.get('native') else {}))
            await asyncio.to_thread(record_quoted_delivery,item,status['message_id'],status)
        return status
    except Exception:
        # Acceptance/unknown outcomes are never replayed to check their status.
        return {'quote_protocol':True,'delivery_state':'unknown','provider_accepted':False,'delivered':False,'retry_safe':False}
