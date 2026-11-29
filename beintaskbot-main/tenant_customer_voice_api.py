"""Same-origin voice recording ingress; no automatic provider retries."""
import asyncio
import json
import os
import re
from aiohttp import web
from worker_crm_capacity import session_io
from tenant_customer_voice import MAX_RECORDING_BYTES
from tenant_customer_voice_service import can_send, check, check_visible, prepare, record_manual_confirmation, run
from tenant_linear_policy import TenantLinearError
from tenant_read_session import require_read_session
from tenant_whatsapp_native_projection import GROUP

SLOTS = asyncio.Semaphore(2)


def enabled():
    return os.environ.get('CUSTOMER_VOICE_ENABLED', '').lower() == 'true'


def read_session(request, member_from_request):
    member=member_from_request(request)
    if not member:
        raise TenantLinearError('İcazə yoxdur.',401)
    try:
        return require_read_session(request,lambda _:member)
    except TenantLinearError as error:
        if error.status==409:error.error_code='voice_identity_changed'
        raise


def error_data(error,keep_request):
    return {'success':False,'error':str(error),'keep_request':keep_request,
            **({'delivery_phase':error.delivery_phase} if getattr(error,'delivery_phase',None) else {}),
            **({'error_code':error.error_code} if getattr(error,'error_code',None) else {})}


def handler(member_from_request, origin, logger):
    async def handle(request):
        headers = {'Cache-Control': 'no-store'}
        try:
            session = await session_io.run(member_from_request, request)
            if not session:raise TenantLinearError('İcazə yoxdur.',401)
            if not enabled():
                raise TenantLinearError('Səs göndərilməsi əlçatan deyil.', 404)
            if (request.method != 'POST' or request.content_type != 'multipart/form-data'
                    or request.headers.get('Origin', '').rstrip('/') != origin.rstrip('/')):
                raise TenantLinearError('İcazə yoxdur.', 403)
            if SLOTS.locked():
                raise TenantLinearError('Səs göndərilir. Bir az sonra yoxlayın.', 429)
            async with SLOTS:
                async with asyncio.timeout(30):
                    reader = await request.multipart()
                    part = await reader.next()
                    if part is None or part.name != 'command':
                        raise ValueError()
                    chunks, length = [], 0
                    while not part.at_eof():
                        chunk = await part.read_chunk(8192); length += len(chunk)
                        if length > 32768:
                            raise ValueError()
                        chunks.append(chunk)
                    data = json.loads(b''.join(chunks))
                    if not isinstance(data, dict):
                        raise ValueError()
                    if (str(data.get('expected_tenant_id')), str(data.get('expected_user_id'))) != (str(session['tenant_id']), str(session['telegram_id'])):
                        error=TenantLinearError('Kabinet dəyişib.',409);error.error_code='voice_identity_changed';raise error
                    part = await reader.next()
                    if part is None or part.name != 'file' or part.headers.get('Content-Encoding') or part.headers.get('Content-Transfer-Encoding'):
                        raise ValueError()
                    mime = part.headers.get('Content-Type', '').split(';')[0].strip().lower()
                    chunks, length = [], 0
                    while not part.at_eof():
                        chunk = await part.read_chunk(65536); length += len(chunk)
                        if length > MAX_RECORDING_BYTES:
                            raise TenantLinearError('Səs faylı 5 MB-dan böyükdür.', 413)
                        chunks.append(chunk)
                    if await reader.next() is not None:
                        raise ValueError()
                if not await asyncio.to_thread(can_send, session, data.get('lead_id')):
                    raise TenantLinearError('Bu dialoqda səs göndərilməsi əlçatan deyil.', 403)
                command, content = await asyncio.to_thread(prepare, data, mime, b''.join(chunks))
                result = await run(session, command, content, logger)
            return web.json_response({'success': True, **result}, headers=headers)
        except TenantLinearError as error:
            return web.json_response(error_data(error,getattr(error,'keep_request',False)), status=error.status, headers=headers)
        except (ValueError, TypeError, KeyError):
            return web.json_response({'success': False, 'error': 'Səs sorğusu düzgün deyil.', 'keep_request': False}, status=400, headers=headers)
        except Exception:
            logger.error('Customer voice request unavailable')
            return web.json_response({'success': False, 'error': 'Göndərmə nəticəsini yoxlayın.', 'keep_request': True}, status=503, headers=headers)
    return handle


def receipt_handler(member_from_request, logger):
    async def handle(request):
        headers = {'Cache-Control': 'no-store'}
        try:
            session = await session_io.run(read_session, request, member_from_request)
            from tenant_consultation_chat_media import validate_read
            await asyncio.to_thread(validate_read,session,request.query.get('lead_id'),request.query.get('consultation_id'),request.query.get('request_id'))
            result = await check(session, request.query.get('lead_id'), request.query.get('request_id'))
            return web.json_response({'success': True, **result}, headers=headers)
        except TenantLinearError as error:
            return web.json_response(error_data(error,True), status=error.status, headers=headers)
        except Exception:
            logger.warning('Customer voice receipt read unavailable; no dispatch')
            return web.json_response({'success': False, 'error': 'Səsin vəziyyəti yoxlanmadı. Təkrar göndərməyin.', 'keep_request': True}, status=503, headers=headers)
    return handle


def manual_confirmation_handler(member_from_request, origin, logger):
    async def handle(request):
        headers={'Cache-Control':'no-store'}
        try:
            session=await session_io.run(member_from_request, request)
            if not session:
                raise TenantLinearError('İcazə yoxdur.',401)
            if (request.method!='POST' or request.content_type!='application/json'
                    or request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/')):
                raise TenantLinearError('İcazə yoxdur.',403)
            data=await request.json()
            required={'lead_id','request_id','expected_tenant_id','expected_user_id','outcome'}
            if not isinstance(data,dict) or set(data)!=required:
                raise TenantLinearError('Sorğu düzgün deyil.',400)
            if (str(data['expected_tenant_id']),str(data['expected_user_id']))!=(str(session['tenant_id']),str(session['telegram_id'])):
                error=TenantLinearError('Kabinet dəyişib.',409);error.error_code='voice_identity_changed';raise error
            result=await asyncio.to_thread(record_manual_confirmation,session,data['lead_id'],data['request_id'],data['outcome'])
            return web.json_response({'success':True,**result},headers=headers)
        except TenantLinearError as error:
            return web.json_response(error_data(error,True),status=error.status,headers=headers)
        except Exception:
            logger.warning('Customer voice manual confirmation unavailable')
            return web.json_response({'success':False,'error':'Əl ilə yoxlama saxlanmadı.','keep_request':True},status=503,headers=headers)
    return handle


def _log_capability_failure(logger, query, session, stage, error):
    # The client's group hint is for diagnostics only. The lead and the
    # authenticated session still determine all access checks.
    group = (query.get('expected_conversation_id') or '') if session else ''
    lead = query.get('lead_id') or ''
    code = getattr(error, 'error_code', '') or ''
    sqlstate = getattr(error, 'sqlstate', '') or ''
    logger.warning(
        'Customer voice capability unavailable requested_group=%s lead_id=%s stage=%s reason=%s code=%s sqlstate=%s',
        group if GROUP.fullmatch(group) else '-',
        lead if session and re.fullmatch(r'[0-9]{1,19}', lead) else '-',
        stage, type(error).__name__,
        code if isinstance(code,str) and re.fullmatch(r'[a-z0-9_]{1,64}', code) else '-',
        sqlstate if isinstance(sqlstate,str) and re.fullmatch(r'[0-9A-Z]{5}', sqlstate) else '-',
    )


def capability_handler(member_from_request, logger):
    async def handle(request):
        headers = {'Cache-Control': 'no-store'}
        session = None
        stage = 'session'
        try:
            session = await session_io.run(read_session, request, member_from_request)
            stage = 'read_scope'
            from tenant_consultation_chat_media import validate_read
            await asyncio.to_thread(validate_read,session,request.query.get('lead_id'),request.query.get('consultation_id'))
            stage = 'send_capability'
            allowed = await asyncio.to_thread(can_send, session, request.query.get('lead_id'),request.query.get('consultation_id'))
            return web.json_response({'success': True, 'enabled': bool(enabled() and allowed),
                                      'recovery_enabled': bool(allowed)}, headers=headers)
        except TenantLinearError as error:
            if error.status == 503:
                _log_capability_failure(logger, request.query, session, stage, error)
            return web.json_response(error_data(error,True), status=error.status, headers=headers)
        except Exception as error:
            _log_capability_failure(logger, request.query, session, stage, error)
            return web.json_response({'success': False, 'error': 'Səs göndərilməsi əlçatan deyil.'}, status=503, headers=headers)
    return handle


def status_handler(member_from_request, logger):
    async def handle(request):
        headers={'Cache-Control':'no-store'}
        try:
            session=await session_io.run(read_session, request, member_from_request)
            result=await check_visible(session,request.query.get('lead_id'),request.query.get('message_row_id'))
            return web.json_response({'success':True,**result},headers=headers)
        except TenantLinearError as error:
            return web.json_response(error_data(error,True),status=error.status,headers=headers)
        except Exception:
            logger.warning('Customer voice delivery status unavailable')
            return web.json_response({'success':False,'error':'Səs vəziyyəti yoxlanmadı.'},status=503,headers=headers)
    return handle
