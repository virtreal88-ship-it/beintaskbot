"""Explicit A01 read-through to an exact message shown by the authorized latest page."""
import json
import time
from functools import partial
from http.client import HTTPException

from aiohttp import ClientError, web
from psycopg import Error as PostgresError

from tenant_browser_calls_api import body
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, ORIGIN, PREFIX, bearer
from tenant_mobile_a01_source_actions import RESPONSE, _check, _unique, _widget_params
from tenant_mobile_a01_sources import SOURCES, _context, _marker, _open, _seal, _tiktok_binding
from tenant_mobile_a01_work import enabled
from worker_crm_capacity import dialog_io

TTL=15*60


def receipt(scope,token,source,key,page):
    if not enabled() or not page.get('messages'):
        return None
    digested=None
    if source=='site':
        latest=page.get('read_through_message_id')
        if latest is not None and str(page['messages'][-1].get('id'))==str(latest):
            digested=str(latest)
    elif source=='tiktok' and page.get('read_tracking') is True:
        digested=next((m['message'] for m in reversed(page['messages'])
                       if not m.get('outgoing') and isinstance(m.get('message'),str)),None)
    elif source=='instagram' and page.get('read_only') is not True:
        latest=page.get('dialog',{}).get('last_incoming')
        if latest and any(m.get('id')==latest and m.get('direction')=='incoming' for m in page['messages']):
            digested=latest
    if not isinstance(digested,str) or not 1<=len(digested)<=512:
        return None
    # Expose no raw provider ID, bind the allowed cursor to this exact session and dialog.
    return _seal(scope,token,source,'seen',[_marker(scope,token,source,key),digested,int(time.time())])


def _mark_local(connect,scope,token,session,source,key,mid):
    if source=='site':
        from tenant_operator_widget_queue import read
        read(session,{**_widget_params(key),'message_id':mid},native_guard=lambda cur:_check(cur,scope,token,session))
        return {'status':'read'}
    from tenant_zernio_unread import mark
    with connect() as conn,conn.cursor() as cur:
        _check(cur,scope,token,session)
        cfg,_=_tiktok_binding(cur,session)
        if [cfg.source_id,cfg.incarnation]!=key[:2]:
            raise Denied(409)
        result=mark(cur,session,cfg,key[2],key[3],mid,staff_enabled=True)
        return {'status':'read','unread_count':result['unread_count']}


async def _mark_instagram(scope,token,session,key,mid):
    from tenant_instagram_api import target
    from tenant_instagram_inbox import _fetch, _forward, dispatch_io
    from tenant_instagram_work import operate
    url,headers=target(session,'dialogs')
    proof=await _fetch(url,headers,{'known':key[1],'proof':'1'})
    if proof.get('provider')!='instagram' or proof.get('thread')!=key[1] or not proof.get('peer'):
        raise Denied(409)
    result=await dispatch_io.run(partial(operate,session,'read',{'dialog':{**proof,'id':key[1]}},
        key[2],{'read_through':mid},lambda data:_forward(url,headers,data),
        native_guard=lambda cur:_check(cur,scope,token,session)))
    if result.get('state')!='read':
        raise Denied(409)
    return {'status':'read'}


def register_read(app,*,gate,connect):
    @gate
    async def read(request,scope):
        if not enabled():
            raise Denied(404)
        if (request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding')
                or request.query or request.content_type!='application/json'):
            raise Denied(403)
        source=request.match_info['source']
        if source not in SOURCES:
            raise Denied(404)
        token=bearer(request)
        key=_open(scope,token,source,'dialog',request.match_info['handle'])
        if not isinstance(key,list) or len(key)!=(4 if source=='tiktok' else 3):
            raise Denied(404)
        try:
            data=json.loads(await body(request,4096),object_pairs_hook=_unique)
            if type(data)is not dict or set(data)!={'receipt'} or not isinstance(data['receipt'],str):
                raise Denied(400)
            v=_open(scope,token,source,'seen',data['receipt'])
            stamp=int(time.time())
            if (not isinstance(v,list) or len(v)!=3 or v[0]!=_marker(scope,token,source,key)
                    or not isinstance(v[1],str) or not 1<=len(v[1])<=512
                    or type(v[2]) is not int or not stamp-TTL <= v[2] <= stamp):
                raise Denied(409)
            session,binding=await dialog_io.run(_context,connect,scope,token,source)
            if (key[:2] if source=='tiktok' else key[0])!=binding:
                raise Denied(409)
            result=(await _mark_instagram(scope,token,session,key,v[1]) if source=='instagram' else
                    await dialog_io.run(_mark_local,connect,scope,token,session,source,key,v[1]))
            return web.json_response(result,headers=RESPONSE)
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            raise Denied(400) from None
        except (PostgresError,OSError,ClientError,HTTPException,TimeoutError):
            raise Denied(503) from None

    app.router.add_post(PREFIX+'/sources/{source}/dialogs/{handle}/read',read)
