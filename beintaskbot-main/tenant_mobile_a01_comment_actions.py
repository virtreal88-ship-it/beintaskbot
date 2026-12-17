"""Explicit A01 public comment actions using only existing PWA provider authorities."""
import json
import os
import re
from http.client import HTTPException
from time import monotonic

from aiohttp import ClientError, web
from psycopg import Error as PostgresError

from tenant_browser_calls_api import body
from tenant_instagram_comments import dispatch as instagram_dispatch, validate
from tenant_instagram_inbox import dispatch_io
from tenant_instagram_source import allowed
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, ORIGIN, PREFIX, bearer
from tenant_mobile_a01_sources import _open, _queries, _seal
from tenant_zernio_comments import _revision
import tenant_zernio_public_reply as queue
from tenant_zernio_public_reply_api import _object
from tenant_zernio_public_reply_dispatch import approved_scope, capability_for, dispatch, verify_target
from tenant_zernio_staff_send_pilot import ScopedSession
from worker_crm_capacity import dialog_io

IG = {'public_reply':'update','hide':'update','unhide':'update','delete':'delete'}
NUM = re.compile(r'[1-9][0-9]{0,24}')


def ig_actions(scope,token,key,hidden,profile):
    return {action:_seal(scope,token,'instagram','comments-action',[key,action])
            for action,right in IG.items() if allowed(profile,right)
            and not (action=='hide' and hidden or action=='unhide' and not hidden)}


def tt_ready(cur,cfg):
    if os.getenv('ZERNIO_TIKTOK_COMMENTS_READ_ENABLED')!='1' or approved_scope(os.environ)!=cfg:
        return False
    cur.execute("SELECT to_regclass('saas_zernio_tiktok_public_replies') IS NOT NULL AS ready")
    return cur.fetchone()['ready'] is True


def tt_actions(cur, scope, token, cfg, profile, key, row):
    if (row.get('own') is True or row.get('ad') is not False or row.get('historical_only') is True
            or not NUM.fullmatch(key[3]) or not NUM.fullmatch(key[5])):
        return {}
    revision=_revision((cfg.tenant_id,cfg.source_id,cfg.account_id),cfg.incarnation,'comment',key[3],key[5])
    try:
        exact,inc,subject,hit=queue.inspect_target(cur,cfg,profile,key[3],key[5],revision)
    except TenantLinearError as exc:
        if exc.status in (403,404,409):
            return {}
        raise
    if not capability_for(cfg,os.environ)(cur,subject,*exact,inc,key[3],key[5],hit['author_id'],hit['first_event_id']):
        return {}
    return {'public_reply':_seal(scope,token,'tiktok','comments-action',[key,revision])}


def ig_action(connect,current,scope,token,target,request_id,data,reconcile):
    key,action=target
    if action not in IG:
        raise Denied(404)
    source,_,generation,comment=key
    if reconcile:
        cmd={'action':'reconcile','target_action':action}
    else:
        cmd={'action':action}
        if action=='public_reply':
            if 'text' not in data or not isinstance(data['text'],str) or '\u0000' in data['text']:
                raise Denied(400)
            cmd['text']=data['text']
    if ('text' in data) != (not reconcile and action=='public_reply'):
        raise Denied(400)
    cmd=validate({**cmd,'request':request_id,'generation':generation,'id':comment})
    with connect() as conn,conn.cursor() as cur:
        profile,live,_=current(cur,scope,token,'instagram')
    if source!=live:
        raise Denied(404)

    def guard(cur):
        fresh,fresh_source,authorized=current(cur,scope,token,'instagram')
        if (fresh,fresh_source)!=(profile,source) or not allowed(authorized,IG[action]):
            raise Denied(404)
    result=instagram_dispatch(profile,cmd,connect=connect,native_guard=guard)
    state=result.get('state')
    if state not in {'accepted','unknown','rejected','already_pending_or_sent'}:
        state='unknown'
    return state


async def tt_action(connect,current,scope,token,target,request_id,text):
    key,revision=target
    source,account,incarnation,post,_,comment=key
    if not isinstance(text,str) or not text.strip() or len(text)>1000 or '\x00' in text:
        raise Denied(400)
    text.encode('utf-8')  # Match browser rejection of invalid wire text.

    def inspect():
        with connect() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            session,cfg,profile=current(cur,scope,token,'tiktok')
            if [cfg.source_id,cfg.account_id,cfg.incarnation]!=[source,account,incarnation] or not tt_ready(cur,cfg):
                raise Denied(404)
            exact,inc,subject,hit=queue.inspect_target(cur,cfg,profile,post,comment,revision)
            if not capability_for(cfg,os.environ)(cur,subject,*exact,inc,post,comment,hit['author_id'],hit['first_event_id']):
                raise Denied(404)
            # Return durable matching terminal records without another provider
            # verification; a completed reply may no longer be eligible to send.
            old=queue._row(cur,exact,request_id)
            if old:
                fields=('incarnation','actor','post','comment','author_id','first_event_id','revision','reply_text')
                spec=(incarnation,subject.actor,post,comment,hit['author_id'],hit['first_event_id'],revision,text)
                if tuple(old[field] for field in fields)!=spec:
                    raise TenantLinearError('public_reply_request_conflict',409)
                if old['state']!='queued':
                    return session,cfg,None,old['state']
            return session,cfg,dict(hit),None

    session,cfg,hit,old=await dialog_io.run(inspect)
    if old:
        return 'unknown' if old=='submitted' else old
    remote=ScopedSession()
    if not await verify_target(cfg,post=post,comment=comment,target=hit,env=os.environ,session=remote):
        raise TenantLinearError('public_reply_target_unverified',404)
    verified_at=monotonic()

    def ownership(target_post,target_comment,actual):
        return (monotonic()-verified_at<=10 and (target_post,target_comment)==(post,comment) and actual==hit)

    def capability(cur,*args):
        latest,binding,_=current(cur,scope,token,'tiktok')
        return (latest,binding)==(session,cfg) and capability_for(cfg,os.environ)(cur,*args)

    def submit():
        with connect() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            return queue.enqueue(cur,cfg,session,request_id=request_id,post=post,comment=comment,expected_revision=revision,
                                 text=text,capability=capability,ownership=ownership)

    state=await dialog_io.run(submit)
    if state=='queued':
        try:
            state=await dispatch(cfg,request_id,connection=connect,capability=capability,
                                 session=remote,env=os.environ,ownership=ownership)
        except (PostgresError,TenantLinearError,Denied):
            state='unknown'
    return state if state in ('confirmed','cancelled') else 'unknown'


def register_comment_actions(app,*,gate,connect,current,response_headers):
    @gate
    async def action(request,scope):
        _queries(request,set())
        origin=request.headers.get('Origin')
        if (origin and origin.rstrip('/')!=ORIGIN) or request.headers.get('Sec-Fetch-Site') in {'cross-site','same-site'}:
            raise Denied(403)
        token=bearer(request)
        source=request.match_info.get('source','instagram')
        reconcile=request.path.endswith('/reconcile')
        if source not in ('instagram','tiktok') or (reconcile and source!='instagram'):
            raise Denied(404)
        if request.content_type!='application/json':
            raise Denied(400)
        try:
            data=json.loads(await body(request,4096),object_pairs_hook=_object)
            if (not isinstance(data,dict) or not {'target','request_id'}<=set(data)<={'target','request_id','text'}
                    or not isinstance(data['target'],str)):
                raise Denied(400)
            request_id=queue._request(data['request_id'])
            target=_open(scope,token,source,'comments-action',data['target'])
            if source=='instagram':
                state=await dispatch_io.run(ig_action,connect,current,scope,token,target,request_id,data,reconcile)
            else:
                state=await tt_action(connect,current,scope,token,target,request_id,data.get('text'))
        except TenantLinearError:
            raise
        except (ValueError,TypeError,KeyError,IndexError,RecursionError):
            raise Denied(400) from None
        except (PostgresError,ClientError,TimeoutError,HTTPException,OSError):
            raise Denied(503) from None
        return web.json_response({'request_id':request_id,'state':state},headers=response_headers)

    app.router.add_post(PREFIX+'/comments/{source}/action',action)
    app.router.add_post(PREFIX+'/comments/instagram/reconcile',action)
