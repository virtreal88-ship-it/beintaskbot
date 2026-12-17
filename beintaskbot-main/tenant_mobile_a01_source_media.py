"""Use the existing Instagram-owned media gateway without provider URLs at the APK boundary."""
import re
from functools import partial
from http.client import HTTPException

from aiohttp import ClientError, web
from psycopg import Error as PostgresError

from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, PREFIX, bearer
from tenant_mobile_a01_source_actions import RESPONSE, _check
from tenant_mobile_a01_sources import _context, _marker, _open, _seal
from worker_crm_capacity import dialog_io

FORMAT_KEY=re.compile(r'[0-9a-f]{32}')
KINDS={'image','audio','video','file'}


def _text(value,cap):
    return isinstance(value,str) and 1<=len(value)<=cap and all(ord(c)>=33 for c in value)


def _name(raw):
    return ''.join(c for c in str(raw or '') if ord(c)>=32 and c not in '/\\\u007f')[:128]


def attachments(scope,token,key,message):
    items=message.get('attachments')
    mid=message.get('id')
    if message.get('deleted') is True or not _text(mid,512) or not isinstance(items,list):
        return []
    rows=[]
    for item in items[:8]:
        if not isinstance(item,dict) or item.get('available') is not True or item.get('kind') not in KINDS:
            continue
        tag=item.get('key')
        if not isinstance(tag,str) or not FORMAT_KEY.fullmatch(tag):
            continue
        media=_seal(scope,token,'instagram','attachment',
                    [_marker(scope,token,'instagram',key),mid,tag,item['kind']])
        value={'id':media,'kind':'document' if item['kind']=='file' else item['kind']}
        name=_name(item.get('name'))
        if name:
            value['filename']=name
        if type(item.get('size')) is int and 0<item['size']<=25*1024*1024:
            value['size_bytes']=item['size']
        rows.append(value)
    return rows


async def _instagram_proof(session,key):
    from tenant_instagram_api import target
    from tenant_instagram_inbox import _fetch
    remote,headers=target(session,'dialogs')
    proof=await _fetch(remote,headers,{'known':key[1],'proof':'1'})
    if proof.get('provider')!='instagram' or proof.get('thread')!=key[1] or not proof.get('peer'):
        raise Denied(409)
    return remote.rsplit('/',1)[0]+'/attachment',headers,{'dialog':{**proof,'id':key[1]}}


async def _read_instagram(scope,token,session,key,mid,attachment_key,kind,*,verify=False):
    from tenant_instagram_attachments import _resource, READ_TYPES, MAX_FILE
    from tenant_instagram_inbox import dispatch_io
    from tenant_instagram_work import operate
    media,headers,page=await _instagram_proof(session,key)
    def guard(cur):
        _check(cur,scope,token,session,write=False)

    def stream(route):
        return _resource(media,headers,{'thread':key[1],'message':mid,'key':attachment_key,**route,
                                       **({'verify':'1'} if verify else {})})

    result=await dispatch_io.run(partial(operate,session,'attachment',page,key[2],{},stream,
                                       native_guard=guard,observe=False))
    await dialog_io.run(partial(operate,session,'attachment',page,key[2],{},lambda _route:None,
                                native_guard=guard,observe=False))
    if verify:
        if result!={'thread':key[1],'message':mid,'key':attachment_key,'kind':kind}:
            raise Denied(404)
        return None
    mime, data=result
    compatible=((kind=='file' and mime=='application/pdf') or mime.startswith(kind+'/'))
    if mime not in READ_TYPES or not compatible or not isinstance(data,bytes) or not 0<len(data)<=MAX_FILE:
        raise Denied(404)
    return mime,data


def register_media_read(app,*,gate,connect):
    @gate
    async def read(request,scope):
        if request.query:
            raise Denied(400)
        token=bearer(request)
        src='instagram'
        key=_open(scope,token,src,'dialog',request.match_info['handle'])
        info=_open(scope,token,src,'attachment',request.match_info['attachment'])
        if (not isinstance(key,list) or len(key)!=3 or not isinstance(info,list) or len(info)!=4
                or info[0]!=_marker(scope,token,src,key) or not _text(info[1],512)
                or not isinstance(info[2],str) or not FORMAT_KEY.fullmatch(info[2]) or info[3] not in KINDS):
            raise Denied(404)
        try:
            session,binding=await dialog_io.run(_context,connect,scope,token,src)
            if key[0]!=binding:
                raise Denied(404)
            verify=request.method=='HEAD'
            payload=await _read_instagram(scope,token,session,key,*info[1:],verify=verify)
            if await dialog_io.run(_context,connect,scope,token,src)!=(session,binding):
                raise Denied(404)
            if verify:
                return web.Response(status=204,headers=RESPONSE)
            mime,data=payload
            return web.Response(body=data,content_type=mime,headers={**RESPONSE,
                'Content-Disposition':'attachment' if mime=='application/pdf' else 'inline',
                'Content-Security-Policy':"default-src 'none'; sandbox; frame-ancestors 'none'; base-uri 'none'"})
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,UnicodeError):
            raise Denied(404) from None
        except (OSError,HTTPException,ClientError,TimeoutError,PostgresError):
            raise Denied(503) from None

    path=PREFIX+'/sources/instagram/dialogs/{handle}/media/{attachment}'
    app.router.add_get(path,read,allow_head=False)
    app.router.add_head(path,read)


async def _upload_instagram(reader,scope,token,session,key,revision,route_revision,request_id):
    import asyncio
    from tenant_instagram_attachments import _resource, READ_TYPES, MAX_FILE, UPLOADS
    from tenant_instagram_inbox import dispatch_io
    from tenant_instagram_work import operate
    if UPLOADS.locked():
        raise Denied(429)
    media,headers,page=await _instagram_proof(session,key)
    if 'media' not in (page['dialog'].get('capabilities') or []):
        raise Denied(404)
    async with UPLOADS, asyncio.timeout(30):
        part=await reader.next()
        if (part is None or getattr(part,'name',None)!='file' or not part.filename
                or part.headers.get('Content-Transfer-Encoding') or part.headers.get('Content-Encoding')):
            raise Denied(400)
        name=part.filename
        if not 1<=len(name)<=255 or any(ord(c)<32 or c in '/\\' or ord(c)==127 for c in name):
            raise Denied(400)
        mime=part.headers.get('Content-Type')
        if mime not in READ_TYPES:
            raise Denied(415)
        cap=8*1024*1024 if mime.startswith('image/') else MAX_FILE
        data=bytearray()
        while chunk:=await part.read_chunk(65536):
            data.extend(chunk)
            if len(data)>cap:
                raise Denied(413)
        if not data or await reader.next() is not None:
            raise Denied(400)
        blob=bytes(data)
        # Reject browser upload MIME confusion before handing bytes to the private gateway.
        if (mime=='image/png' and not blob.startswith(b'\x89PNG\r\n\x1a\n')
                or mime=='image/jpeg' and not blob.startswith(b'\xff\xd8\xff')):
            raise Denied(415)
        def submit(proof):
            return _resource(media,headers,{'thread':key[1],'request':request_id,'name':name,**proof},
                             upload=(mime,blob))
        answer=await dispatch_io.run(partial(operate,session,'upload',page,route_revision,
             {'request':request_id,'revision':revision},submit,
             native_guard=lambda cur:_check(cur,scope,token,session)))
    return answer.get('state','unknown')


def register_media_upload(app,*,gate,connect):
    @gate
    async def upload(request,scope):
        import asyncio
        import json
        from uuid import UUID
        from tenant_mobile_a01_login import ORIGIN
        from tenant_mobile_a01_work import enabled
        from tenant_mobile_a01_source_actions import _revision, _tiktok_reply, _unique
        from tenant_instagram_attachments import MAX_FILE
        from tenant_zernio_staff_reply import MAX_IMAGE
        source=request.match_info['source']
        if not enabled() or source not in {'instagram','tiktok'}:
            raise Denied(404)
        if (request.query or request.headers.get('Origin') not in (None,ORIGIN)
                or request.headers.get('Content-Encoding') or request.content_type!='multipart/form-data'):
            raise Denied(403)
        maximum=MAX_FILE if source=='instagram' else MAX_IMAGE
        if request.content_length is not None and not 0<request.content_length<=maximum+8192:
            raise Denied(413)
        token=bearer(request)
        key=_open(scope,token,source,'dialog',request.match_info['handle'])
        if not isinstance(key,list) or len(key)!=(4 if source=='tiktok' else 3):
            raise Denied(404)
        request_id=None
        try:
            session,binding=await dialog_io.run(_context,connect,scope,token,source)
            if (key[:2] if source=='tiktok' else key[0])!=binding:
                raise Denied(409)
            async with asyncio.timeout(8):
                reader=await request.multipart()
                intent=await reader.next()
                if (intent is None or getattr(intent,'name',None)!='intent' or intent.filename is not None
                        or intent.headers.get('Content-Encoding') or intent.headers.get('Content-Transfer-Encoding')):
                    raise Denied(400)
                raw=bytearray()
                while chunk:=await intent.read_chunk(4096):
                    raw.extend(chunk)
                    if len(raw)>4096:
                        raise Denied(413)
                data=json.loads(raw,object_pairs_hook=_unique)
            if type(data)is not dict or set(data)!={'revision','request_id'} or not isinstance(data['revision'],str):
                raise Denied(400)
            revision,route_revision,_=_revision(scope,token,source,key,data['revision'])
            identifier=data['request_id']
            if not isinstance(identifier,str) or str(UUID(identifier))!=identifier or UUID(identifier).version!=4:
                raise Denied(400)
            request_id=identifier
            if source=='tiktok':
                status=await _tiktok_reply(connect,request,scope,token,session,key,revision,route_revision,data,media_reader=reader)
            else:
                status=await _upload_instagram(reader,scope,token,session,key,revision,route_revision,request_id)
            result='sent' if status in {'saved','accepted'} else 'rejected' if status in {'rejected','not_sent'} else 'unknown'
            return web.json_response({'status':result,'request_id':request_id},headers=RESPONSE)
        except TenantLinearError as exc:
            if request_id is None or exc.status<500:
                raise
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            raise Denied(400) from None
        except (OSError,HTTPException,ClientError,TimeoutError,PostgresError):
            if request_id is None:
                raise Denied(503) from None
        return web.json_response({'status':'unknown','request_id':request_id},headers=RESPONSE)

    app.router.add_post(PREFIX+'/sources/{source}/dialogs/{handle}/media',upload)
