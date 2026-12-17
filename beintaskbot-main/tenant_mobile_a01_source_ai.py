"""Explicit, editable native Direct drafts. No send, reviews, CRM tools or automatic intake."""
import json
import os
from functools import partial
from uuid import UUID

from aiohttp import ClientError, web
from psycopg import Error as PostgresError

from tenant_browser_calls_api import body
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_dialog import draft_enabled
from tenant_mobile_a01_login import Denied, ORIGIN, PREFIX, bearer
from tenant_mobile_a01_source_actions import RESPONSE, _check, _revision, _unique, _widget_params
from tenant_mobile_a01_sources import SOURCES, _context, _marker, _open, _seal, _tiktok_binding
from worker_crm_capacity import dialog_io, session_io


def _validate_route(cur,scope,token,session):
    if not draft_enabled():
        raise TenantLinearError('ai_dialog_unavailable',404)
    return _check(cur,scope,token,session)


def _site_snapshot(cur,scope,token,session,key,revision,provider_revision):
    from tenant_operator_widget_queue import authorized, scope as widget_scope
    current=_validate_route(cur,scope,token,session)
    route,actor,_=authorized(cur,current,_widget_params(key),update=True)
    if (route['state']!='accepted' or route['operator_id']!=actor or
            route['version']!=revision or route['revision']!=provider_revision):
        raise TenantLinearError('ai_dialog_changed',409)
    cur.execute('''SELECT mid,sender,body,attachment,at FROM saas_widget_messages
        WHERE tenant_id=%s AND instance=%s AND chat_id=%s AND identity=%s
        ORDER BY mid DESC LIMIT 16''',widget_scope(route))
    return current,list(reversed(cur.fetchall()))


def _site_draft(connect,scope,token,session,key,revision,provider_revision,request_id):
    from tenant_dialog_reply_draft import draft
    from tenant_operator_widget_queue import history
    with connect() as conn,conn.cursor() as cur:
        profile,rows=_site_snapshot(cur,scope,token,session,key,revision,provider_revision)
    page=history(profile,_widget_params(key))
    if not page.get('dialog',{}).get('can_send'):
        raise TenantLinearError('ai_dialog_unavailable',409)
    messages=[{'id':str(row['mid']),'body':row['body'],'happened_at':(row['at'].isoformat() if hasattr(row['at'],'isoformat') else str(row['at'])),
               'direction':{'client':'incoming','operator':'outgoing'}.get(row['sender'],'system'),
               'message_type':'text','widget_attachment':row['attachment']} for row in rows]
    def guard(cur,tenant,actor):
        if (tenant,actor)!=(session['tenant_id'],session['telegram_id']):
            raise TenantLinearError('ai_dialog_changed',409)
        _,fresh=_site_snapshot(cur,scope,token,session,key,revision,provider_revision)
        if fresh!=rows:
            raise TenantLinearError('ai_dialog_changed',409)
    return draft(profile,{**_widget_params(key),'action':'draft','request_id':request_id},
                 native_guard=guard,native_messages=messages)


def _available_for_text(cur,value,provider):
    from tenant_ai_crm_tool_runtime import plans_enabled
    from tenant_tiktok_ai_draft import agent_status
    tenant,_,config,agent=value
    return not plans_enabled(cur,tenant,agent['id']) and agent_status(cur,tenant,provider,config,agent)['available'] is True


def draft_capability(connect,scope,token,source,session,key,page,work):
    """Never call a model or the provider for a capability check."""
    if not draft_enabled() or work.get('can_reply') is not True:
        return {}
    revision,route_revision,_=_revision(scope,token,source,key,work['revision'])
    latest=None
    try:
        if source=='site':
            from tenant_dialog_reply_draft import _route_context
            with connect() as conn,conn.cursor() as cur:
                profile,rows=_site_snapshot(cur,scope,token,session,key,revision,route_revision)
                if not any(row['body'] and not row['attachment'] and row['sender']=='client' for row in rows):
                    return {}
                exact=('operator_widget',key[0],key[2],key[1])
                if not _available_for_text(cur,_route_context(cur,profile,exact,respect_schedule=False),'operator_widget'):
                    return {}
        elif source=='tiktok':
            from tenant_zernio_staff_draft import OWNER_FLAG, _agent, _selection, enabled
            from tenant_zernio_staff_reply import _available
            with connect() as conn,conn.cursor() as cur:
                profile=_validate_route(cur,scope,token,session)
                cfg,_=_tiktok_binding(cur,session)
                if enabled(os.environ)!=cfg or [cfg.source_id,cfg.incarnation]!=key[:2] or not _available(cur,cfg,os.environ):
                    return {}
                owner=os.environ.get(OWNER_FLAG)=='1'
                actor,latest=_selection(cur,profile,cfg,key[2],route_revision,revision,allow_owner=owner)
                if not _available_for_text(cur,_agent(cur,profile,cfg,key[2],route_revision,revision,
                                                       actor,allow_owner=owner),'tiktok'):
                    return {}
        else:
            from tenant_instagram_ai import options
            latest=page.get('dialog',{}).get('last_incoming')
            if not (latest and any(m.get('id')==latest and m.get('direction')=='incoming' and m.get('body')
                                   and m.get('kind','text')=='text' for m in page.get('messages',[]))):
                return {}
            status=options(session,{**page,'work':{'source_revision':route_revision,'revision':revision}})
            if status.get('available') is not True or status.get('crm_tools'):
                return {}
    except (TenantLinearError,PostgresError):
        return {}  # Optional AI must never make the ordinary history unavailable.
    proof=_seal(scope,token,source,'ai-draft',[_marker(scope,token,source,key),revision,route_revision,latest])
    return {'can_ai_draft':True,'ai_draft_revision':proof}


async def _tiktok_draft(connect,scope,token,session,key,revision,route_revision,latest,request_id):
    from tenant_zernio_staff_draft import OWNER_FLAG, _selection, enabled, run_draft

    def bind(cur,cfg):
        profile=_validate_route(cur,scope,token,session)
        actual,_=_tiktok_binding(cur,session)
        if actual!=cfg or enabled(os.environ)!=cfg or [cfg.source_id,cfg.incarnation]!=key[:2]:
            raise TenantLinearError('ai_dialog_changed',409)
        if _selection(cur,profile,cfg,key[2],route_revision,revision,
                      allow_owner=os.environ.get(OWNER_FLAG)=='1')[1]!=latest:
            raise TenantLinearError('ai_dialog_changed',409)
        return profile

    def prepare():
        with connect() as conn,conn.cursor() as cur:
            cfg,_=_tiktok_binding(cur,session)
            return cfg,bind(cur,cfg)

    cfg,profile=await session_io.run(prepare)
    return await session_io.run(partial(run_draft,connect,os.environ,cfg,profile,key[2],route_revision,
                                        revision,request_id,native_guard=bind))


def register_draft(app,*,gate,connect):
    @gate
    async def make(request,scope):
        if not draft_enabled():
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
            payload=json.loads(await body(request,4096),object_pairs_hook=_unique)
            if type(payload)is not dict or set(payload)!={'revision','request_id'} or not isinstance(payload['revision'],str):
                raise Denied(400)
            request_id=payload['request_id']
            if not isinstance(request_id,str) or str(UUID(request_id))!=request_id or UUID(request_id).version!=4:
                raise Denied(400)
            v=_open(scope,token,source,'ai-draft',payload['revision'])
            if (not isinstance(v,list) or len(v)!=4 or v[0]!=_marker(scope,token,source,key)
                    or type(v[1]) is not int or not 0<=v[1]<2**63
                    or not isinstance(v[2],str) or len(v[2])!=64
                    or (source!='site' and (v[2]!=key[-1] or not isinstance(v[3],str) or not 1<=len(v[3])<=512))):
                raise Denied(409)
            session,binding=await dialog_io.run(_context,connect,scope,token,source)
            if (key[:2] if source=='tiktok' else key[0])!=binding:
                raise Denied(409)
            revision,route_revision,latest=v[1:]
            if source=='site':
                value=await session_io.run(_site_draft,connect,scope,token,session,key,revision,route_revision,request_id)
            elif source=='tiktok':
                value=await _tiktok_draft(connect,scope,token,session,key,revision,route_revision,latest,request_id)
            else:
                from tenant_instagram_ai import draft
                value=await draft(session,'reply',{'thread':key[1],'request':request_id,'source_message_id':latest,
                                  'revision':revision,'source_revision':route_revision},
                                  native_guard=lambda cur:_validate_route(cur,scope,token,session))
            if isinstance(value,dict) and (value.get('approval_required') or value.get('tool_operations')):
                raise Denied(409)
            text=value.get('text') if isinstance(value,dict) else value
            if not isinstance(text,str) or not text.strip():
                raise Denied(409)
            return web.json_response({'status':'ready','text':text,'request_id':request_id},headers=RESPONSE)
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            raise Denied(400) from None
        except (PostgresError,OSError,ClientError,TimeoutError):
            raise Denied(503) from None

    app.router.add_post(PREFIX+'/sources/{source}/dialogs/{handle}/ai-draft',make)


def review_capability(connect,scope,token,session,key,work):
    """Reuse the already pinned TikTok review state only; never start a draft here."""
    from tenant_zernio_review_api import _authority, offer, scope_for
    from tenant_ai_crm_tool_runtime import plans_enabled
    if not draft_enabled() or work.get('can_reply') is not True or scope_for(os.environ) is None:
        return {}
    revision,route_revision,_=_revision(scope,token,'tiktok',key,work['revision'])
    try:
        with connect() as conn,conn.cursor() as cur:
            profile=_validate_route(cur,scope,token,session)
            cfg,_=_tiktok_binding(cur,session)
            if scope_for(os.environ)!=cfg or [cfg.source_id,cfg.incarnation]!=key[:2]:
                return {}
            status=offer(cur,profile,cfg,{'thread':key[2],'journal_source_revision':route_revision,
                                         'work':{'revision':revision}},os.environ)
            if not status:
                return {}
            (tenant,_,config,agent),_,_=_authority(cur,profile,cfg,key[2],route_revision,revision,os.environ)
            if plans_enabled(cur,tenant,agent['id']):
                return {}
    except (TenantLinearError,PostgresError):
        return {}
    sealed=_seal(scope,token,'tiktok','ai-state',[_marker(scope,token,'tiktok',key),revision,
                 route_revision,status['revision'],status['action']])
    return {'ai_state_action':status['action'],'ai_state_revision':sealed}


def _review_change(connect,scope,token,session,key,revision,route_revision,state_rev,action):
    from tenant_zernio_review_api import run, scope_for, _authority
    from tenant_ai_crm_tool_runtime import plans_enabled
    with connect() as conn,conn.cursor() as cur:
        profile=_validate_route(cur,scope,token,session)
        cfg,_=_tiktok_binding(cur,session)
    def guard(cur,expected):
        fresh=_validate_route(cur,scope,token,session)
        active,_=_tiktok_binding(cur,session)
        if active!=expected or [active.source_id,active.incarnation]!=key[:2] or scope_for(os.environ)!=active:
            raise TenantLinearError('ai_dialog_changed',409)
        (tenant,_,_,agent),_,_=_authority(cur,fresh,active,key[2],route_revision,revision,os.environ)
        if plans_enabled(cur,tenant,agent['id']):
            raise TenantLinearError('ai_native_tools_require_browser',409)
    return run(connect,profile,cfg,{'thread':key[2],'expected_source_revision':route_revision,
                'expected_work_revision':revision,'expected_review_revision':state_rev,
                'action':action,'inbound_id':None},os.environ,native_guard=guard)


def register_review_state(app,*,gate,connect):
    @gate
    async def change(request,scope):
        if not draft_enabled():
            raise Denied(404)
        if (request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding')
                or request.query or request.content_type!='application/json'):
            raise Denied(403)
        token=bearer(request)
        source='tiktok'
        try:
            data=json.loads(await body(request,4096),object_pairs_hook=_unique)
            if (type(data)is not dict or set(data)!={'revision','action'}
                    or not isinstance(data['revision'],str) or data['action'] not in {'enable','pause','resume'}):
                raise Denied(400)
            key=_open(scope,token,source,'dialog',request.match_info['handle'])
            p=_open(scope,token,source,'ai-state',data['revision'])
            if (not isinstance(key,list) or len(key)!=4 or not isinstance(p,list) or len(p)!=5
                    or p[0]!=_marker(scope,token,source,key) or p[2]!=key[3] or p[4]!=data['action']
                    or type(p[1]) is not int or not 0<p[1]<2**63
                    or type(p[3]) is not int or not 0<=p[3]<2**63-1):
                raise Denied(409)
            session,binding=await dialog_io.run(_context,connect,scope,token,source)
            if binding!=key[:2]:
                raise Denied(409)
            result=await dialog_io.run(_review_change,connect,scope,token,session,key,p[1],p[2],p[3],p[4])
            return web.json_response({'status':'ok','active':result['active']},headers=RESPONSE)
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            raise Denied(400) from None
        except PostgresError:
            raise Denied(503) from None

    app.router.add_post(PREFIX+'/sources/tiktok/dialogs/{handle}/ai-state',change)
