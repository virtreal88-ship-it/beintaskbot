"""Native public comments, independent of private Direct and WA notes."""
import json
import os
import re
from http.client import HTTPException

from aiohttp import ClientError, web
from psycopg import Error as PostgresError

from tenant_browser_calls_api import body
from tenant_instagram_api import target
from tenant_instagram_comments import dispatch, validate
from tenant_instagram_inbox import _fetch, dispatch_io
from tenant_instagram_source import source_for
from tenant_instagram_work import principal
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_comment_actions import ig_actions, register_comment_actions, tt_actions, tt_ready
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lock_session
from tenant_mobile_a01_sources import _marker, _open, _profile, _queries, _seal, _time, _validated_member
from tenant_member_access import hidden_module_pages
from tenant_policy import TenantPolicy
from tenant_zernio_comments import comments, posts
from tenant_zernio_comments_api import ENABLED, read_authorized
from tenant_zernio_comment_access import principal as tiktok_principal
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import dialog_io

SOURCES = ('instagram', 'tiktok')
ID = re.compile(r'[1-9][0-9]{0,31}')
GEN = re.compile(r'[a-f0-9]{32}')
VARY = {**HEADERS, 'Cross-Origin-Resource-Policy':'same-origin', 'X-Content-Type-Options':'nosniff'}


def current(cur, scope, token, source):
    session = lock_session(cur, scope, token)
    profile = _profile(cur, session)
    if 'dialogs' in hidden_module_pages(TenantPolicy(profile)):
        raise Denied(404)
    if source == 'instagram':
        tenant, _, authorized = principal(cur, session)
        return session, source_for(tenant), authorized
    cfg = configured_receiver(os.environ) if os.getenv(ENABLED)=='1' else None
    if not cfg or cfg.tenant_id != session['tenant_id']:
        raise Denied(404)
    tiktok_principal(cur, session, cfg)
    return session, cfg, profile


def binding(connect, scope, token, source):
    session,route,_=binding_profile(connect,scope,token,source)
    return session,route


def binding_profile(connect,scope,token,source):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1500ms'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        return current(cur,scope,token,source)


def tiktok_page(connect, scope, token, thread, cursor):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1500ms'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        _, cfg, profile = current(cur, scope, token, 'tiktok')
        route = [cfg.source_id, cfg.account_id, cfg.incarnation]
        key = None if thread is None else _open(scope,token,'tiktok','comments-thread',thread)
        if key is not None and (len(key)!=6 or key[:3]!=route):
            raise Denied(404)
        edge = [route, key]
        after = page_cursor(scope,token,'tiktok',cursor,edge)
        kwargs = {'limit':20, 'before':after} if key is None else {
            'limit':20, 'post':key[3], 'expected_revision':key[4], 'parent':key[5], 'after':after}
        page,_ = read_authorized(cur,profile,cfg,posts if key is None else comments,kwargs,os.environ)
        result=[]
        actions_ready=key is not None and tt_ready(cur,cfg)
        for row in page['posts' if key is None else 'comments']:
            if key is None:
                dest=[*route,row['video'],row['source_revision'],None]
                result.append(item(scope,token,'tiktok',dest,'publication',at=row.get('observed_at'),branch=dest))
            else:
                dest=[*key[:5],row['comment']]
                result.append(item(scope,token,'tiktok',dest,'comment',text=row.get('text'),at=row.get('created_at'),
                                   own=row.get('own'),parent=key if key[5] else None,branch=dest,
                                   actions=tt_actions(cur,scope,token,cfg,profile,dest,row) if actions_ready else None))
        return envelope(scope,token,'tiktok',result,edge,page.get('next_before' if key is None else 'next_after'),
                        coverage=page.get('coverage'))


def page_cursor(scope,token,source,raw,edge):
    if raw is None:
        return None
    value=_open(scope,token,source,'comments-page',raw)
    if not isinstance(value,list) or len(value)!=2 or value[0]!=edge:
        raise Denied(404)
    return value[1]


def item(scope,token,source,key,kind,*,text=None,author=None,at=None,hidden=None,own=None,parent=None,branch=None,actions=None):
    mark=lambda value:_marker(scope,token,source,['public-comment',value])
    return {'id':mark(key),'row_key':mark(key),'kind':kind,
            'text':text[:4000] if isinstance(text,str) else '',
            'author':author[:240] if isinstance(author,str) else None,
            'at':_time(at),'hidden':hidden is True or hidden==1,'own':own is True,
            'parent':mark(parent) if parent else None,'actions':actions or {},
            'branch':_seal(scope,token,source,'comments-thread',branch) if branch else None}


def envelope(scope,token,source,items,edge,cursor,*,unread=None,read_through=None,coverage=None):
    return {'items':items,'read_only':not any(row['actions'] for row in items),'unread':unread,'read_through':read_through,'coverage':coverage,
            'next':_seal(scope,token,source,'comments-page',[edge,cursor]) if cursor is not None else None}


def ig_summary(page):
    summary=page.get('summary')
    if not isinstance(summary,dict) or type(summary.get('unread')) is not int or type(summary.get('head')) is not int:
        raise Denied(503)
    if not (0<=summary['unread']<2**63 and 0<=summary['head']<2**63):
        raise Denied(503)
    return summary


async def instagram_page(connect,scope,token,thread,cursor):
    session,source=await dialog_io.run(binding,connect,scope,token,'instagram')
    key=None if thread is None else _open(scope,token,'instagram','comments-thread',thread)
    params={}
    if key is not None:
        if not isinstance(key,list) or len(key)!=4 or key[0]!=source:
            raise Denied(404)
        params['parent']=key[3]
    opened=None
    if cursor is not None:
        opened=_open(scope,token,'instagram','comments-page',cursor)
        if (not isinstance(opened,list) or len(opened)!=2 or not isinstance(opened[0],list) or len(opened[0])!=2
                or not isinstance(opened[0][0],list) or len(opened[0][0])!=3
                or opened[0][0][0]!=source or opened[0][1]!=key):
            raise Denied(404)
        params['after' if key is not None else 'before']=opened[1]
    url,headers=target(session,'comments')
    page=await _fetch(url,headers,params)
    live,live_source,profile=await dialog_io.run(binding_profile,connect,scope,token,'instagram')
    if (live,live_source)!=(session,source):
        raise Denied(404)
    if (page.get('provider')!='instagram' or not GEN.fullmatch(str(page.get('generation') or ''))
            or not ID.fullmatch(str(page.get('account_id') or '')) or not isinstance(page.get('items'),list)
            or len(page['items'])>25):
        raise Denied(503)
    route=[source,str(page['account_id']),page['generation']]
    edge=[route,key]
    if ((key is not None and key[:3]!=route) or (opened is not None and opened[0]!=edge)):
        raise Denied(404)
    result=[]
    for row in page['items']:
        comment=str(row['id'])
        parent=str(row['parent']) if row.get('parent') else None
        if not ID.fullmatch(comment) or (parent and not ID.fullmatch(parent)) or (key is not None and parent!=key[3]):
            continue
        dest=[*route,comment]
        result.append(item(scope,token,'instagram',dest,'comment',text=row.get('body'),author=row.get('username'),
                           at=row.get('created'),hidden=row.get('hidden'),parent=[*route,parent] if parent else None,
                           branch=dest if parent is None else None,
                           actions=ig_actions(scope,token,dest,row.get('hidden'),profile) if page.get('sync_status')!='permission_required' else None))
    summary=ig_summary(page) if key is None else None
    through=_seal(scope,token,'instagram','comments-read',[route,summary['head']]) if summary and summary['head'] else None
    return envelope(scope,token,'instagram',result,edge,page.get('next_reply' if key is not None else 'next'),
                    unread=summary['unread'] if summary else None,read_through=through,coverage=page.get('sync_status'))


def instagram_read(connect,scope,token,handle):
    route,head=_open(scope,token,'instagram','comments-read',handle)
    cmd=validate({'action':'mark_read','generation':route[2],'through':head})
    session,source=binding(connect,scope,token,'instagram')
    if source!=route[0]:
        raise Denied(404)
    def guard(cur):
        live,live_source,_=current(cur,scope,token,'instagram')
        if (live,live_source)!=(session,source):
            raise Denied(404)
    result=dispatch(session,cmd,connect=connect,native_guard=guard)
    if result.get('state')!='read':
        raise Denied(503)
    return {'unread':ig_summary(result)['unread']}


def register_comments(app,*,gate,connect):
    @gate
    async def capabilities(request,scope):
        _queries(request,set())
        token=bearer(request)
        original=await dialog_io.run(_validated_member,connect,scope,token)
        sources=[]
        for source in SOURCES:
            try:
                await dialog_io.run(binding,connect,scope,token,source)
            except (Denied,TenantLinearError) as exc:
                if exc.status not in (403,404,409):
                    raise
                continue
            except PostgresError:
                raise Denied(503) from None
            sources.append(source)
        if await dialog_io.run(_validated_member,connect,scope,token)!=original:
            raise Denied(403)
        return web.json_response({'sources':sources},headers=VARY)

    @gate
    async def page(request,scope):
        source=request.match_info['source']
        if source not in SOURCES:
            raise Denied(404)
        thread=request.match_info.get('handle')
        field='after' if thread else 'before'
        _queries(request,{field})
        token=bearer(request)
        raw=request.query.get(field)
        try:
            result=(await dialog_io.run(tiktok_page,connect,scope,token,thread,raw) if source=='tiktok'
                    else await instagram_page(connect,scope,token,thread,raw))
        except TenantLinearError:
            raise
        except (PostgresError,ClientError,TimeoutError,HTTPException,ValueError,KeyError,TypeError,OSError,IndexError):
            raise Denied(503) from None
        return web.json_response(result,headers=VARY)

    @gate
    async def read(request,scope):
        _queries(request,set())
        token=bearer(request)
        if request.content_type!='application/json':
            raise Denied(400)
        try:
            data=json.loads(await body(request,4096))
            if not isinstance(data,dict) or set(data)!={'through'} or not isinstance(data['through'],str):
                raise Denied(400)
            result=await dispatch_io.run(instagram_read,connect,scope,token,data['through'])
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,IndexError):
            raise Denied(400) from None
        except (PostgresError,ClientError,TimeoutError,HTTPException,OSError):
            raise Denied(503) from None
        return web.json_response(result,headers=VARY)

    app.router.add_get(PREFIX+'/comments/capabilities',capabilities,allow_head=False)
    app.router.add_get(PREFIX+'/comments/{source}',page,allow_head=False)
    app.router.add_get(PREFIX+'/comments/{source}/threads/{handle}',page,allow_head=False)
    app.router.add_post(PREFIX+'/comments/instagram/read',read)
    register_comment_actions(app,gate=gate,connect=connect,current=current,response_headers=VARY)
