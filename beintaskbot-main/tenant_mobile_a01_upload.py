"""Bounded, explicitly tapped WhatsApp Direct uploads for native A01."""
import asyncio
import hashlib
import json
import logging
import os
import shutil

from aiohttp import web

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lead_id, lock_session
from tenant_mobile_a01_media import _hidden
from tenant_mobile_a01_message_actions import _transport, lock_episode
from tenant_mobile_a01_work import _id, _reply_profile, enabled as write_enabled
from worker_crm_capacity import dialog_io

MAX = 5 * 1024 * 1024
ATTACHMENTS = {'image/jpeg','image/png','image/webp','application/pdf'}
VOICE = {'audio/mp4','audio/ogg','audio/webm'}
LOG = logging.getLogger(__name__)


def _enabled(kind):
    if not write_enabled() or os.environ.get('BEINONE_A01_UPLOAD_ENABLED') != 'true':
        return False
    from tenant_customer_media_api import enabled as media_enabled
    from tenant_customer_voice_api import enabled as voice_enabled
    return voice_enabled() and bool(shutil.which('ffmpeg')) if kind=='voice' else media_enabled()


def _proof(cur, profile, route, *, lock=False):
    from tenant_dialog_presence import is_online
    from tenant_operator_access import access

    if _hidden(cur, profile):
        raise Denied(404)
    _, actor, policy = access(cur, profile, 'dialogs', 'update')
    if policy.profile.get('role') != 'owner' and not is_online(cur, profile['tenant_id'], actor,
                                                             source_channel=route[1],lock=lock):
        raise Denied(409)
    # Do not probe a provider when loading history. Only an already-bound
    # native transport can prove support locally; legacy Connect stays hidden.
    transport = _transport(cur, profile, route, native_only=True)
    native = transport['native']
    scope = native.get('scope') or {}
    if not native.get('gateway_id') or not scope.get('generation') or not scope.get('account'):
        raise Denied(404)
    material = [*route,native['gateway_id'],scope['generation'],scope['account']]
    return hashlib.sha256(json.dumps(material,separators=(',',':')).encode()).hexdigest()


def capabilities(cur, profile, route, work):
    result = {'can_attach':False,'can_voice':False}
    if not work.get('can_reply') or not (_enabled('voice') or _enabled('attachment')):
        return result
    try:
        _proof(cur,profile,route)
    except (Denied,TenantLinearError) as exc:
        if exc.status not in (403,404,409):
            raise
        return result
    return {'can_attach':_enabled('attachment'),'can_voice':_enabled('voice')}


def _upload_context(connect, scope, token, lead, kind, data=None):
    with connect() as conn, conn.cursor() as cur:
        if data is None:
            return lock_session(cur,scope,token),None
        if not _enabled(kind):
            raise Denied(404)
        profile,route = _reply_profile(cur,scope,token,lead,data['episode'],data['revision'])
        lock_episode(cur,profile,route,data['episode'],data['revision'])
        return profile, {'episode':data['episode'],'revision':data['revision'],'source':_proof(cur,profile,route,lock=True)}


def _guard(scope, token, lead, kind, profile):
    def validate(cur, context):
        try:
            if not _enabled(kind):
                raise Denied(404)
            current,route = _reply_profile(cur,scope,token,lead,context['episode'],context['revision'])
            if current != profile:
                raise Denied(404)
            lock_episode(cur,current,route,context['episode'],context['revision'])
            if _proof(cur,current,route,lock=True) != context['source']:
                raise Denied(409)
            return list(route[:3])
        except Denied as exc:
            raise TenantLinearError('Upload context changed',exc.status) from None
    return validate


async def _bytes(part, limit):
    content = bytearray()
    while not part.at_eof():
        piece = await part.read_chunk(65536)
        if len(content)+len(piece)>limit:
            raise Denied(413)
        content.extend(piece)
    return bytes(content)


def _prepared(kind, profile, lead, data, filename, mime, blob, context):
    fields = {'lead_id':lead,'request_id':data['request_id']}
    if kind=='voice':
        from tenant_customer_voice_service import prepare
        command,blob = prepare({**fields,'expected_tenant_id':profile['tenant_id'],
                                'expected_user_id':profile['telegram_id']},mime,blob)
    else:
        from tenant_chat_upload_policy import prepare
        command = prepare({**fields,'text':data['text']},filename,mime,blob)
    command['a01_media_context'] = context
    return command,blob


def _command(value, kind):
    fields = {'request_id','episode','revision'} | ({'text'} if kind=='attachment' else set())
    if not isinstance(value,dict) or set(value)!=fields or type(value['revision']) is not int or not 0<=value['revision']<2**63:
        raise Denied(400)
    if kind=='attachment' and (not isinstance(value['text'],str) or len(value['text'])>4096 or '\x00' in value['text']):
        raise Denied(400)
    return {**value,'request_id':_id(value['request_id'],require_v4=True),'episode':_id(value['episode'])}


def _receipt(data, request_id):
    accepted = data.get('provider_accepted') is True and data.get('state')=='accepted'
    delivery = data.get('delivery_state') if accepted else 'unknown'
    if delivery not in {'sent','delivered','read','failed','unknown'}:
        delivery = 'unknown'
    return {'status':'sent' if accepted and delivery!='failed' else 'unknown',
            'state': 'accepted' if accepted else 'unknown','delivery_state':delivery,
            'provider_accepted':accepted,'request_id':request_id,'retry_safe':False}


def register_uploads(app, *, gate, connect):
    from tenant_chat_upload_api import SLOTS as media_slots
    from tenant_customer_voice_api import SLOTS as voice_slots
    from tenant_customer_media_service import run as send_media, check as media_status
    from tenant_customer_voice_service import run as send_voice, check as voice_status

    def make(kind, send, check, slots):
        @gate
        async def post(request, scope):
            if not _enabled(kind):
                raise Denied(404)
            if request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding'):
                raise Denied(403)
            if request.query or request.content_type!='multipart/form-data' or request.content_length == 0:
                raise Denied(400)
            if request.content_length is not None and request.content_length>MAX+16384:
                raise Denied(413)
            token,lead = bearer(request),lead_id(request.match_info['lead'])
            if slots.locked():
                raise Denied(429)
            async with slots:
                try:
                    async with asyncio.timeout(30):
                        reader = await request.multipart()
                        meta = await reader.next()
                        if meta is None or meta.name!='command' or not hasattr(meta,'read_chunk') or any(
                                meta.headers.get(key) for key in ('Content-Encoding','Content-Transfer-Encoding')):
                            raise Denied(400)
                        data = _command(json.loads(await _bytes(meta,8192)),kind)
                        profile,context = await dialog_io.run(_upload_context,connect,scope,token,lead,kind,data)
                        file = await reader.next()
                        if file is None or file.name!='file' or not hasattr(file,'read_chunk') or any(
                                file.headers.get(key) for key in ('Content-Encoding','Content-Transfer-Encoding')):
                            raise Denied(400)
                        mime = file.headers.get('Content-Type','').split(';',1)[0].strip().lower()
                        if mime not in (VOICE if kind=='voice' else ATTACHMENTS):
                            raise Denied(400)
                        filename = file.filename
                        body = await _bytes(file,MAX)
                        if await reader.next() is not None:
                            raise Denied(400)
                    command,body = await asyncio.to_thread(_prepared,kind,profile,lead,data,filename,mime,body,context)
                except TenantLinearError:
                    raise
                except (ValueError,TypeError,KeyError,AssertionError) as error:
                    raise Denied(400) from error
                except TimeoutError as error:
                    raise Denied(429) from error
                validate = _guard(scope,token,lead,kind,profile)

                def receipt_guard(cur, connection, stored):
                    if validate(cur,stored)!=connection:
                        raise TenantLinearError('Upload context changed',409)

                try:
                    result = await send(profile,command,body,LOG,
                        native_guard=lambda c:validate(c,context),native_receipt_guard=receipt_guard)
                except TenantLinearError as error:
                    if getattr(error,'keep_request',False):
                        result = {}
                    elif error.status == 422:
                        raise Denied(400) from error
                    else:
                        raise
            return web.json_response(_receipt(result,data['request_id']),headers=HEADERS)

        @gate
        async def status(request,scope):
            if not _enabled(kind):
                raise Denied(404)
            if list(request.query)!=['request_id']:
                raise Denied(400)
            token,lead = bearer(request),lead_id(request.match_info['lead'])
            try:
                request_id = _id(request.query['request_id'],require_v4=True)
            except (ValueError,TypeError,AttributeError) as error:
                raise Denied(400) from error
            profile,_ = await dialog_io.run(_upload_context,connect,scope,token,lead,kind)
            validate = _guard(scope,token,lead,kind,profile)

            def receipt_guard(cur, connection, stored):
                if validate(cur,stored)!=connection:
                    raise TenantLinearError('Upload context changed',409)

            from tenant_platform import TenantPlatformError
            try:
                result = await check(profile,lead,request_id,native_receipt_guard=receipt_guard)
            except TenantPlatformError:
                result = {}
            return web.json_response(_receipt(result,request_id),headers=HEADERS)

        app.router.add_post(PREFIX+'/dialogs/{lead}/'+kind,post)
        app.router.add_get(PREFIX+'/dialogs/{lead}/'+kind+'/status',status,allow_head=False)

    make('attachment',send_media,media_status,media_slots)
    make('voice',send_voice,voice_status,voice_slots)
