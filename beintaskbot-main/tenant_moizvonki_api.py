"""Mounted pilot: webhook ingress and scoped audio revalidation."""
import asyncio
import hmac
import re
import os
from collections import deque
from datetime import datetime, timezone
from time import monotonic
from uuid import UUID

import aiohttp
from aiohttp import web

from tenant_moizvonki_calls import CallEventError, ingest
from tenant_moizvonki_crm import pilot, playback_authority, _contact_read
from tenant_moizvonki_media import MediaUnavailable, RecordingCache, provider_action
from tenant_moizvonki_provider import (ProviderAccessError, receive_finish, verify_callback, finish_event,
    recording_lookup_plan, verified_rest_finish, _read_json)
from tenant_linear_policy import TenantLinearError
from tenant_read_session import require_read_session



def ingest_webhook(cfg, credential, body):
    from tenant_platform_core import _connect, _ensure_schema
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            return receive_finish(cur, tenant_id=cfg.tenant, connection_id=cfg.connection,
                                  expected_account_id=cfg.account,expected_digest=cfg.digest,
                                  presented_token=credential,body=body,azerbaijan=cfg.az)


def ingest_confirmed(cfg,event):
    from tenant_platform_core import _connect, _ensure_schema
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            return ingest(cur,tenant_id=cfg.tenant,connection_id=cfg.connection,event=event,azerbaijan=cfg.az,
                          create_contact=True)


def routes(member,logger):
    cache = RecordingCache()
    recent = deque(maxlen=80)
    verification_slots=asyncio.Semaphore(3)
    async def webhook(request):
        return await webhook_impl(request,False)

    async def direct(request):
        return await webhook_impl(request,True)

    async def webhook_impl(request, direct_mode):
        cfg = pilot()
        if not cfg:
            return web.Response(status=404)
        try:
            if direct_mode and os.environ.get('BEINONE_MOIZVONKI_DIRECT')!='1':
                return web.Response(status=404)
            credential=(request.query.get('proof') if direct_mode else request.headers.get('X-BeinOne-Moizvonki-Token'))
            verify_callback(cfg.digest, credential)
            if request.content_type!='application/json' or request.headers.get('Content-Encoding','identity')!='identity':
                return web.Response(status=415)
            if request.content_length is not None and request.content_length>32768:
                return web.Response(status=413)
            async with asyncio.timeout(5):
                body = bytearray()
                async for part in request.content.iter_chunked(4096):
                    body.extend(part)
                    if len(body)>32768:
                        return web.Response(status=413)
            if direct_mode:
                # Direct deliveries are always authenticated with the per-endpoint
                # proof and independently matched to the account-scoped REST API.
                # The provider does not document a read endpoint for the numeric
                # ID. If omitted, its callback ID is syntactic validation only.
                account=cfg.account
                if not account:
                    envelope=_read_json(bytes(body))
                    meta=envelope.get('webhook')
                    if not isinstance(meta,dict):
                        return web.Response(status=422)
                    account=meta.get('account_id')
                event=finish_event(bytes(body),expected_account_id=account,expected_digest=cfg.digest,
                                   presented_token=credential,azerbaijan=cfg.az)
                if not event:
                    return web.json_response({'success':True})
                age=(datetime.now(timezone.utc)-event.occurred_at).total_seconds()
                if not -300<=age<=7*86400:
                    return web.Response(status=422)
                now=monotonic()
                while recent and recent[0]<now-60:
                    recent.popleft()
                if len(recent)>=recent.maxlen or verification_slots.locked():
                    return web.Response(status=429,headers={'Retry-After':'15'})
                recent.append(now)
                async with verification_slots:
                    response=await provider_action(cfg,recording_lookup_plan(event.external_id))
                confirmed=verified_rest_finish(event,response,account_id=account,token=credential,
                                               digest=cfg.digest,azerbaijan=cfg.az)
                if not confirmed or pilot()!=cfg:
                    return web.Response(status=409)
                await asyncio.to_thread(ingest_confirmed,cfg,confirmed)
            else:
                if not cfg.account:
                    return web.Response(status=404)
                await asyncio.to_thread(ingest_webhook,cfg,credential,bytes(body))
            return web.json_response({'success':True})
        except ProviderAccessError:
            return web.Response(status=403)
        except (CallEventError, ValueError):
            return web.Response(status=422)
        except Exception:
            logger.error('Moizvonki webhook unavailable')
            return web.Response(status=503)

    async def contact_calls(request):
        cfg=pilot()
        headers={'Cache-Control':'private, no-store'}
        try:
            if not cfg:
                raise ProviderAccessError('not_available')
            session=await asyncio.to_thread(require_read_session,request,member)
            contact_id=str(UUID(request.match_info['contact_id']))
            q=request.query
            before=None
            if 'before_at' in q or 'before_id' in q:
                at=datetime.fromisoformat(q['before_at'])
                if at.utcoffset() is None:
                    raise ValueError('invalid cursor')
                before=at,str(UUID(q['before_id']))
            data=await asyncio.to_thread(_contact_read,cfg,session,contact_id,None,before)
            if pilot()!=cfg:
                raise ProviderAccessError('not_available')
            return web.json_response({'success':True,**data},headers=headers)
        except (ProviderAccessError,TenantLinearError,KeyError,ValueError,TypeError):
            return web.Response(status=404,headers=headers)
        except Exception:
            logger.error('Moizvonki contact timeline unavailable')
            return web.Response(status=503,headers=headers)

    async def audio(request):
        cfg=pilot()
        unavailable={'Cache-Control':'no-store'}
        if not cfg or not cfg.hosts:
            return web.Response(status=404,headers=unavailable)
        try:
            session=await asyncio.to_thread(require_read_session,request,member)
            q=request.query
            call_id=str(UUID(request.match_info['call_id']))
            if 'contact_id' in q:
                if any(k in q for k in ('lead_id','channel_id','conversation_id')):
                    raise ProviderAccessError('not_available')
                authorize,args=_contact_read,(cfg,session,str(UUID(q['contact_id'])),call_id)
            else:
                lead=int(q['lead_id'])
                conversation=q['conversation_id']
                if not 0<lead<2**63 or not 0<len(conversation)<=160:
                    raise ProviderAccessError('not_available')
                route={'provider':'connect','channel_id':str(UUID(q['channel_id'])),
                       'conversation_id':conversation,'lead_id':lead}
                authorize,args=playback_authority,(cfg,session,route,call_id)
            target=await asyncio.to_thread(authorize,*args)
            item=await cache.get(cfg,target)
            if (pilot()!=cfg or target!=await asyncio.to_thread(authorize,*args)):
                return web.Response(status=404,headers=unavailable)
            if item is None:
                return web.Response(status=404,headers=unavailable)
            mime,data,tag=item
            headers={'Cache-Control':'private, no-cache, must-revalidate',
                     'ETag':tag,'X-Content-Type-Options':'nosniff'}
            if hmac.compare_digest(request.headers.get('If-None-Match','').encode(),tag.encode()):
                return web.Response(status=304,headers=headers)
            headers['Accept-Ranges']='bytes'
            range_value=request.headers.get('Range')
            if range_value and request.headers.get('If-Range',tag)==tag:
                match=re.fullmatch(r'bytes=([0-9]{0,12})-([0-9]{0,12})',range_value)
                if not match or not any(match.groups()):
                    return web.Response(status=416,headers={**unavailable,'Content-Range':f'bytes */{len(data)}'})
                left,right=match.groups()
                start=int(left) if left else max(0,len(data)-int(right))
                end=min(len(data)-1,int(right)) if left and right else len(data)-1
                if start>end:
                    return web.Response(status=416,headers={**unavailable,'Content-Range':f'bytes */{len(data)}'})
                return web.Response(status=206,body=data[start:end+1],content_type=mime,
                                    headers={**headers,'Content-Range':f'bytes {start}-{end}/{len(data)}'})
            return web.Response(body=data,content_type=mime,headers=headers)
        except (ProviderAccessError,TenantLinearError,KeyError,ValueError,TypeError):
            return web.Response(status=404,headers=unavailable)
        except (MediaUnavailable,aiohttp.ClientError,TimeoutError,OSError):
            return web.Response(status=503,headers=unavailable)
        except Exception:
            logger.error('Moizvonki playback unavailable')
            return web.Response(status=503,headers=unavailable)

    return [
        ('POST','/api/platform/integrations/moizvonki/webhook',webhook),
        ('POST','/api/platform/integrations/moizvonki/direct-finish',direct),
        ('GET','/api/platform/moizvonki/contacts/{contact_id:[0-9a-fA-F-]{36}}/calls',contact_calls),
        ('GET','/api/platform/moizvonki/calls/{call_id:[0-9a-fA-F-]{36}}/audio',audio),
    ]
