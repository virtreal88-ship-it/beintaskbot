"""Operator-scoped Instagram media and sender actions on the existing private gateway."""
import asyncio
import json
import re
from http.client import HTTPConnection,HTTPException
from urllib.parse import urlencode,urlsplit
from uuid import UUID

from aiohttp import ClientError,web
from psycopg import OperationalError
from tenant_ai_agents_api import _expected,_origin
from tenant_browser_calls_api import HEADERS,body
from tenant_instagram_api import target
from tenant_instagram_inbox import _fetch,_forward,dispatch_io
from tenant_instagram_source import allowed
from tenant_instagram_work import operate
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import CapacityUnavailable,dialog_io,session_io

MAX_FILE = 25*1024*1024
UPLOADS = asyncio.Semaphore(3)
READ_TYPES = {'audio/aac','audio/mp4','audio/x-m4a','audio/wav','audio/x-wav','image/png','image/jpeg',
              'video/mp4','video/ogg','video/x-msvideo','video/quicktime','video/webm','application/pdf'}
COMMON = {'expected_tenant_id','expected_user_id'}


def _resource(url,headers,params,*,upload=None):
    address=urlsplit(url)
    conn=HTTPConnection(address.hostname,address.port,timeout=42)
    try:
        path=address.path+'?'+urlencode(params)
        if upload is None:
            conn.request('GET',path,headers=headers)
        else:
            mime,blob=upload
            conn.request('POST',path,body=blob,headers={**headers,'Content-Type':mime})
        reply=conn.getresponse()
        if reply.status!=200:
            raise TenantLinearError('attachment_unavailable',reply.status if reply.status in {400,403,404,409,413,415,429} else 503)
        if upload is not None or 'receipt' in params or params.get('verify')=='1':
            return json.loads(reply.read(16384))
        mime=reply.getheader('Content-Type','').split(';')[0]
        length=reply.getheader('Content-Length','')
        if mime not in READ_TYPES or not length.isdecimal() or not 0<int(length)<=MAX_FILE:
            raise TenantLinearError('attachment_unavailable',404)
        data=reply.read(int(length)+1)
        if len(data)!=int(length):
            raise TenantLinearError('attachment_unavailable',503)
        return mime,data
    finally:
        conn.close()


def _identifier(data,key,cap):
    value=data.get(key)
    if not isinstance(value,str) or not 1<=len(value)<=cap or any(ord(c)<33 for c in value):
        raise ValueError('invalid_identifier')
    return value


def handler(member,origin,*,actions=False):
    async def attachment(request):
        writing=request.method=='POST'
        try:
            profile=await session_io.run(member,request)
            _expected(request.query,profile)
            if not allowed(profile,'update' if writing else 'view'):
                raise TenantLinearError('source_unavailable',404)
            if writing: _origin(request,origin)
            data=dict(request.query)
            if actions:
                if set(data)-COMMON or request.content_type!='application/json': raise ValueError
                data=json.loads(await body(request,8192))
                if not isinstance(data,dict): raise ValueError
            remote,headers=target(profile,'dialogs')
            media=remote.rsplit('/',1)[0]+'/attachment'
            thread=_identifier(data,'thread',512)
            revision=_identifier(data,'source_revision',64)
            if not re.fullmatch('[0-9a-f]{64}',revision): raise ValueError
            params={'thread':thread}
            control={}
            fields={'thread','source_revision'}
            if writing:
                fields.update(('request','revision'))
                control['request']=str(UUID(_identifier(data,'request',36)))
                version=data['revision']
                if actions:
                    if type(version) is not int: raise ValueError
                elif not isinstance(version,str) or not re.fullmatch('[0-9]{1,19}',version): raise ValueError
                control['revision']=int(version)
                if not 0<=control['revision']<2**63: raise ValueError
                params['request']=control['request']
            if actions:
                mode='message_action'
                action=_identifier(data,'action',20)
                fields.add('action')
                params['action']=action
                if action not in ('react','unreact','typing_on','typing_off','mark_seen'): raise ValueError
                if action in ('react','unreact'):
                    fields.add('message')
                    params['message']=_identifier(data,'message',1024)
                if action=='react':
                    fields.add('reaction')
                    params['reaction']=_identifier(data,'reaction',8)
            elif writing:
                mode='upload'
                fields.add('name')
                name=data.get('name','')
                if not 1<=len(name)<=255 or any(ord(c)<32 or c in '/\\' for c in name): raise ValueError
                params['name']=name
                if 'reply_to' in data:
                    fields.add('reply_to')
                    params['reply_to']=_identifier(data,'reply_to',1024)
            elif 'receipt' in data:
                mode='receipt'
                fields.add('receipt')
                params['receipt']=str(UUID(_identifier(data,'receipt',36)))
            else:
                mode='attachment'
                fields.update(('message','key'))
                options = {'download','preview'}.intersection(data)
                if len(options)>1 or any(data[k]!='1' for k in options): raise ValueError
                fields.update(options)
                params['message']=_identifier(data,'message',1024)
                params['key']=_identifier(data,'key',32)
                if not re.fullmatch('[0-9a-f]{32}',params['key']): raise ValueError
            if set(data)-(set() if actions else COMMON)!=fields: raise ValueError
            proof=await _fetch(remote,headers,{'known':thread,'proof':'1'})
            if proof.get('provider')!='instagram' or proof.get('thread')!=thread:
                raise TenantLinearError('external_route_unproven',409)
            page={'dialog':{**proof,'id':thread}}
            def dispatch(blob=None):
                def invoke(route):
                    if actions:
                        return _forward(remote,headers,{**params,'proof':route})
                    return _resource(media,headers,{**params,**route},upload=blob)
                return dispatch_io.run(operate,profile,mode,page,revision,control,invoke)
            if mode=='upload':
                if request.content_type not in READ_TYPES: raise TenantLinearError('unsupported_attachment',415)
                cap=8*1024*1024 if request.content_type.startswith('image/') else MAX_FILE
                if not request.content_length or request.content_length>cap: raise TenantLinearError('attachment_too_large',413)
                if UPLOADS.locked(): raise TenantLinearError('busy',429)
                async with UPLOADS:
                    blob=await asyncio.wait_for(request.content.readexactly(request.content_length),40)
                    result=await dispatch((request.content_type,blob))
            else:
                result=await dispatch()
            if mode=='attachment':
                # Also recheck access after waiting for the remote CDN.
                await dialog_io.run(operate,profile,mode,page,revision,control,lambda route:None)
                mime,blob=result
                if data.get('preview'):
                    if mime!='application/pdf' or not blob.startswith(b'%PDF-') or not blob[-4096:].rstrip().endswith(b'%%EOF'):
                        raise TenantLinearError('attachment_unavailable',415)
                    return web.Response(body=blob,content_type=mime,headers={**HEADERS,'Content-Disposition':'inline',
                        'Content-Security-Policy':"default-src 'none'; sandbox; frame-ancestors 'none'; base-uri 'none'",
                        'X-Frame-Options':'DENY','Cross-Origin-Opener-Policy':'same-origin'})
                disposition='attachment' if data.get('download') or mime=='application/pdf' else 'inline'
                return web.Response(body=blob,content_type=mime,headers={**HEADERS,'Content-Disposition':disposition,
                    'Content-Security-Policy':"default-src 'none'; sandbox",'X-Content-Type-Options':'nosniff'})
            return web.json_response(result,headers=HEADERS)
        except TenantLinearError as exc:
            return web.json_response({'error':str(exc)},status=exc.status,headers=HEADERS)
        except (OSError,HTTPException,ClientError,CapacityUnavailable,OperationalError):
            return web.json_response({'error':'gateway_unavailable'},status=503,headers=HEADERS)
        except (ValueError,TypeError,KeyError,EOFError):
            return web.json_response({'error':'invalid_request'},status=400,headers=HEADERS)
    return attachment
