"""Bounded read-only attachment endpoint; fresh authority before returning bytes."""
import asyncio
import hashlib
import json
import mimetypes
import time
from collections import OrderedDict
from contextlib import nullcontext
from urllib.parse import quote
from aiohttp import web
from worker_crm_capacity import session_io
from tenant_chat_attachment_store import load, token
from tenant_chat_attachment_provider import download
from tenant_linear_policy import TenantLinearError
from tenant_read_session import require_read_session

SLOTS = asyncio.Semaphore(3)
VIDEO_STREAM_SLOTS = asyncio.Semaphore(2)
REQUESTS = OrderedDict()
MEDIA_CACHE = OrderedDict()
MEDIA_CACHE_BYTES = 0
MEDIA_INFLIGHT = {}
VIDEO_INFLIGHT = {}
LARGE_VIDEO_CACHE = {}
LARGE_VIDEO_TTL = 120
VIDEO_STREAM_TIMEOUT = 15 * 60
MEDIA_CACHE_LIMIT = 32 * 1024 * 1024
# Expired entries are removed lazily by cache reads; LRU/byte limits are separate.
MEDIA_CACHE_TTL = 1800
MEDIA_PENDING_LIMIT = 12


def _media_name(raw, mime=''):
    stack, seen = [raw], 0
    while stack and seen < 120:
        item = stack.pop(); seen += 1
        if isinstance(item, dict):
            for key in ('fileName', 'filename', 'file_name', 'documentName', 'originalName'):
                value = item.get(key)
                if isinstance(value, str) and value.strip() and not any(ord(c) < 32 for c in value):
                    name = value.strip().replace('\\', '/').rsplit('/', 1)[-1]
                    if name and name not in {'.', '..'}:
                        return name[:160]
            stack.extend(value for value in item.values() if isinstance(value, (dict, list)))
        elif isinstance(item, list):
            stack.extend(value for value in item if isinstance(value, (dict, list)))
    extension = mimetypes.guess_extension(str(mime or '').split(';', 1)[0].strip().lower()) or ''
    return 'attachment' + extension


def _media_key(session, item, lead, message):
    route = item.get('route') or {}
    row = item.get('row') or {}
    raw = row.get('raw') if isinstance(row.get('raw'), (dict, list)) else {}
    # Do not place connection credentials or provider URLs in cache keys.
    binding = route.get('native') or route.get('native_media') or {}
    bound_source = (binding.get('gateway_id'), (binding.get('scope') or {}).get('generation'))
    material = json.dumps([raw, bound_source], sort_keys=True, default=str, separators=(',', ':'))
    digest = hashlib.sha256(material.encode('utf-8')).hexdigest()
    return (str(session['tenant_id']), str(lead), str(message), str(item.get('provider') or ''),
            str(route.get('channel_id') or ''), str(route.get('conversation_id') or ''), digest)


def _cache_get(key):
    global MEDIA_CACHE_BYTES
    now = time.monotonic()
    for old_key, (_expires, data, _mime, _name) in list(MEDIA_CACHE.items()):
        if _expires <= now:
            MEDIA_CACHE.pop(old_key, None); MEDIA_CACHE_BYTES -= len(data)
    value = MEDIA_CACHE.get(key)
    if value is None:
        return None
    MEDIA_CACHE.move_to_end(key)
    return value[1:]


def _cache_put(key, result):
    global MEDIA_CACHE_BYTES
    data, _mime, _name = result
    if not data or len(data) > MEDIA_CACHE_LIMIT:
        return
    previous = MEDIA_CACHE.pop(key, None)
    if previous:
        MEDIA_CACHE_BYTES -= len(previous[1])
    while MEDIA_CACHE_BYTES + len(data) > MEDIA_CACHE_LIMIT and MEDIA_CACHE:
        _old_key, (_expires, old_data, _old_mime, _old_name) = MEDIA_CACHE.popitem(last=False)
        MEDIA_CACHE_BYTES -= len(old_data)
    MEDIA_CACHE[key] = (time.monotonic() + MEDIA_CACHE_TTL, *result)
    MEDIA_CACHE_BYTES += len(data)


def _content_disposition(filename, *, inline=False):
    safe = ''.join(c for c in filename if ord(c) >= 32 and c not in '\r\n"\\')[:120] or 'attachment'
    fallback = ''.join(c if 32 <= ord(c) < 127 else '_' for c in safe) or 'attachment'
    disposition = 'inline' if inline else 'attachment'
    return f'{disposition}; filename="{fallback}"; filename*=UTF-8\'\'{quote(safe, safe=".-_")}'


def _byte_range(value, length):
    if not value:
        return None
    import re
    match = re.fullmatch(r'bytes=(\d*)-(\d*)', str(value).strip())
    if not match or not length:
        return False
    first, last = match.groups()
    if not first and not last:
        return False
    if not first:
        count = int(last)
        if count <= 0:
            return False
        return max(0, length - count), length - 1
    start = int(first)
    end = min(length - 1, int(last)) if last else length - 1
    return (start, end) if start < length and end >= start else False


def admit(session, *, automatic_photo=False, video=False):
    now = time.monotonic()
    for key in list(REQUESTS):
        if REQUESTS[key][1] <= now:
            del REQUESTS[key]
    keys = [(str(session['tenant_id']), str(session['telegram_id'])), (str(session['tenant_id']), '*')]
    caps = [20, 60]
    if automatic_photo:
        # Leave room inside Connect's shared 20/min tenant budget for human/AI work.
        keys.append((str(session['tenant_id']), 'automatic-video' if video else 'automatic-photo'))
        caps.append(4 if video else 8)
    blocked = [(key, cap) for key, cap in zip(keys, caps)
               if REQUESTS.get(key, (0, 0))[0] >= cap]
    if len(REQUESTS) > 2000 or blocked:
        wait = max((REQUESTS[key][1] - now for key, _cap in blocked), default=60)
        error = TenantLinearError('Çox sorğu göndərilib. Göstərilən müddətdən sonra yoxlayın.', 429)
        error.retry_after = max(1, min(3600, int(wait + 0.999)))
        raise error
    for key in keys:
        count, until = REQUESTS.get(key, (0, now + 60))
        REQUESTS[key] = (count + 1, until)


def _check_case_attachment(session, item, query):
    keys=('case_id','case_message_id','case_version')
    if query.get('support_ticket_id'):
        if any(query.get(k) for k in keys) or item.get('provider')!='connect' or item['row']['message_type']!='document':
            raise TenantLinearError('Некорректная ссылка на вложение.', 400)
        from tenant_support_case_context import require_card_message
        route = item.get('route') or {}
        return require_card_message(session, query['support_ticket_id'], route.get('channel_id'),
                                    route.get('conversation_id'), query.get('lead_id'), item['row']['id'])
    if not any(query.get(k) for k in keys):return
    if not all(query.get(k) for k in keys):raise TenantLinearError('Некорректная ссылка на вложение.',400)
    from tenant_knowledge_candidates_store import conversation_link
    version=int(query['case_version'])
    resolved=conversation_link(session,query['case_id'],query['case_message_id'],expected_version=version)
    route=item.get('route') or {};selected=resolved['route']
    if (str((item.get('row') or {}).get('id'))!=resolved['message_id']
        or str(route.get('channel_id'))!=str(selected['channel_id'])
        or str(route.get('conversation_id'))!=str(selected['conversation_id'])
        or str(query.get('lead_id'))!=str(selected['lead_id'])):
        raise TenantLinearError('Вложение недоступно в этом кейсе.',403)


def handler(member_from_request, request_provider, logger, *, native_authority=None):
    async def handle(request):
        global MEDIA_CACHE_BYTES
        headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
                   'Content-Security-Policy': "default-src 'none'; sandbox", 'Referrer-Policy': 'no-referrer'}
        try:
            if native_authority is not None:
                session, lead, message, scope, item = await native_authority(request)
            else:
                session = await session_io.run(require_read_session, request, member_from_request)
                lead, message = request.query.get('lead_id'), request.query.get('message_id')
                scope={'channel_id':request.query.get('channel_id') or None,
                       'conversation_id':request.query.get('conversation_id') or None}
                from tenant_operator_access import observed_operator
                colleague=observed_operator(request.query,incompatible=('owner_overview','search_overview',
                    'case_id','case_message_id','case_version','support_ticket_id'))
                linked_task=request.query.get('linked_task_id')
                if linked_task is not None:
                    from tenant_linear_policy import identifier
                    if (not {'expected_tenant_id','expected_user_id'}<=request.query.keys()
                            or any(name in request.query for name in ('case_id','case_message_id','case_version',
                                'support_ticket_id','observed_operator_id','owner_overview','search_overview'))):
                        raise TenantLinearError('invalid_linked_attachment',400)
                    scope['linked_task_id']=identifier(linked_task)
                elif colleague is not None:
                    scope['observed_operator_id']=colleague
                elif all(scope.values()) and not {'case_id','case_message_id'} & request.query.keys():
                    scope['allow_closed_archive']=True
                    if request.query.get('owner_overview')=='1':
                        scope['owner_overview']=True
                    if request.query.get('search_overview')=='1':
                        scope['search_overview']=True
                        scope['search']=request.query.get('search','')
                item = await asyncio.to_thread(load, session, lead, message, **scope)
                await asyncio.to_thread(_check_case_attachment,session,item,request.query)
            automatic_photo = request.query.get('auto_preview') == '1'
            video = item.get('provider') == 'connect' and item['row']['message_type'] == 'video'
            expected_version = request.query.get('expected_media_version')
            if expected_version or automatic_photo:
                from tenant_media_evidence import media_version
                if expected_version != media_version((item.get('row') or {}).get('raw')):
                    raise TenantLinearError('Fayl dəyişib. Dialoqu yeniləyin.', 409)
            automatic_kinds = {'image', 'audio', 'voice', 'video', 'document'}
            if automatic_photo and (item.get('provider') != 'connect' or item['row']['message_type'] not in automatic_kinds):
                raise TenantLinearError('Bu fayl növü üçün avtomatik baxış mümkün deyil.', 400)
            key = _media_key(session, item, lead, message)
            if native_authority is not None:
                key = (*key, 'a01-safe-metadata')
            request_headers = getattr(request, 'headers', {})
            # The persisted Connect object reference and native binding generation
            # fence the immutable message attachment; the viewer and exact route
            # fence the browser validation proof (in particular task-only reads).
            tag = None
            if expected_version and item.get('provider')=='connect' and key[4] and key[5]:
                proof = [session['telegram_id'], key, scope, expected_version,
                         [request.query.get(k) for k in
                          ('case_id', 'case_message_id', 'case_version', 'support_ticket_id')]]
                tag = '"' + hashlib.sha256(json.dumps(proof,sort_keys=True,default=str).encode()).hexdigest() + '"'
                if not request_headers.get('Range') and request_headers.get('If-None-Match') == tag:
                    return web.Response(status=304,headers={**headers,'ETag':tag})
            result = _cache_get(key)
            if result is None and video:
                retained = LARGE_VIDEO_CACHE.get(key)
                if retained and retained[0] > time.monotonic():
                    result = retained[1]
            if result is None and request.query.get('cache_only') == '1' and item.get('provider') == 'connect' and not video:
                from tenant_connect_media import media_backpressure, _media_limited
                wait = media_backpressure(item['route'])
                if wait: raise _media_limited(wait)
            if result is None and request.query.get('cache_only') == '1':
                # A preview probe never joins a provider flight or starts a download.
                return web.Response(status=204, headers=headers)
            if result is None:
                flights = VIDEO_INFLIGHT if video else MEDIA_INFLIGHT
                task = flights.get(key)
                if task is None:
                    if len(flights) >= (1 if video else MEDIA_PENDING_LIMIT):
                        error = TenantLinearError('Fayllar yüklənir. Göstərilən müddətdən sonra yenidən yoxlayın.', 429)
                        error.retry_after = 5
                        raise error
                    admit(session, automatic_photo=automatic_photo, video=video)

                    async def fetch_and_verify():
                        async with (nullcontext() if video else SLOTS):
                            if item.get('provider') == 'connect':
                                from tenant_connect_media import download_media
                                options = {'preview_documents': True}
                                if automatic_photo: options['automatic_photo'] = True
                                data, content_type = await download_media(item, **options)
                            else:
                                async with asyncio.timeout(15):
                                    account = await request_provider(session['tenant_id'], 'GET', 'account', params={'with': 'drive_url'})
                                bearer = await asyncio.to_thread(token, item)
                                data, content_type = await asyncio.to_thread(download, item['row'], account.get('drive_url'), bearer)
                        if native_authority is not None:
                            from tenant_operator_dialogs import _media_filename
                            filename = _media_filename(item['row'].get('raw')) or _media_name({}, content_type)
                        else:
                            filename = _media_name((item.get('row') or {}).get('raw'), content_type)
                        result = data, content_type, filename
                        if video and len(data) > MEDIA_CACHE_LIMIT:
                            # One short-lived large preview lets an authorized returning
                            # viewer reuse the latest download without evicting photos or audio.
                            expiry = time.monotonic() + LARGE_VIDEO_TTL
                            LARGE_VIDEO_CACHE.clear()
                            LARGE_VIDEO_CACHE[key] = expiry, result
                            def expire():
                                if (LARGE_VIDEO_CACHE.get(key) or (None,))[0] == expiry:
                                    LARGE_VIDEO_CACHE.pop(key, None)
                            asyncio.get_running_loop().call_later(LARGE_VIDEO_TTL, expire)
                        else:
                            _cache_put(key, result)
                        return result

                    task = asyncio.create_task(fetch_and_verify())
                    flights[key] = task
                    def settled(done):
                        if flights.get(key) is done: flights.pop(key, None)
                        if not done.cancelled(): done.exception()
                    task.add_done_callback(settled)
                try:
                    result = await asyncio.shield(task)
                finally:
                    if flights.get(key) is task and task.done():
                        flights.pop(key, None)
            # Recheck authorization and tenant/channel/message ownership for every request,
            # including cache hits and concurrent waiters.
            if native_authority is not None:
                current = (await native_authority(request))[-1]
            else:
                current = await asyncio.to_thread(load, session, lead, message, **scope)
            if current != item:
                raise TenantLinearError('Çat və ya bağlantı dəyişib. Yeniləyin.', 409)
            if native_authority is None:
                await asyncio.to_thread(_check_case_attachment,session,current,request.query)
            content, mime, filename = result
            inline = request.query.get('download')!='1' and (mime.startswith(('image/', 'audio/', 'video/')) or mime in {'application/pdf', 'text/plain'})
            headers['Content-Disposition'] = _content_disposition(filename, inline=inline)
            headers['Accept-Ranges'] = 'bytes'
            requested_range = _byte_range(request_headers.get('Range'), len(content))
            if requested_range is False:
                headers['Content-Range'] = f'bytes */{len(content)}'
                return web.Response(status=416, headers=headers)
            if requested_range is not None:
                start, end = requested_range
                headers['Content-Range'] = f'bytes {start}-{end}/{len(content)}'
            else:
                start, end = 0, len(content) - 1
            size = end - start + 1
            headers['Content-Length'] = str(size)
            status = 206 if requested_range is not None else 200
            if tag and status == 200 and size:
                headers['ETag'] = tag
            if video and size > MEDIA_CACHE_LIMIT:
                if VIDEO_STREAM_SLOTS.locked():
                    for name in ('Content-Disposition', 'Accept-Ranges', 'Content-Range', 'Content-Length', 'ETag'):
                        headers.pop(name, None)
                    error = TenantLinearError('Videolar yüklənir. Bir az sonra yoxlayın.', 429)
                    error.retry_after = 5
                    raise error
                async with VIDEO_STREAM_SLOTS:
                    return await _stream_video(request, content, start, end, mime, status, headers)
            if requested_range is not None:
                return web.Response(status=206, body=content[start:end + 1], content_type=mime, headers=headers)
            return web.Response(body=content, content_type=mime, headers=headers)
        except TenantLinearError as error:
            if error.status == 429:
                headers['Retry-After'] = str(getattr(error, 'retry_after', 60))
            payload = {'success': False, 'error': str(error)}
            if getattr(error, 'code', None):
                payload['code'] = error.code
            return web.json_response(payload, status=error.status, headers=headers)
        except (ValueError, TypeError, KeyError):
            return web.json_response({'success': False, 'error': 'Fayl yüklənmədi. Fayl icazəsini və faylın mövcudluğunu yoxlayın.'}, status=400, headers=headers)
        except Exception:
            logger.warning('Tenant attachment unavailable')
            return web.json_response({'success': False, 'error': 'Fayl yüklənmədi. Yenidən yoxlayın.'}, status=503, headers=headers)
    return handle


async def _stream_video(request, content, start, end, mime, status, headers):
    stream = web.StreamResponse(status=status, headers=headers)
    stream.content_type = mime
    try:
        async with asyncio.timeout(VIDEO_STREAM_TIMEOUT):
            await stream.prepare(request)
            view = memoryview(content)
            for offset in range(start, end + 1, 65536):
                await stream.write(view[offset:min(offset + 65536, end + 1)])
            await stream.write_eof()
    except (ConnectionError, TimeoutError):
        # Headers may already be sent. Close a timed-out transfer so the
        # browser detects the incomplete body and can show a retry.
        if request.transport is not None:
            request.transport.close()
    return stream
