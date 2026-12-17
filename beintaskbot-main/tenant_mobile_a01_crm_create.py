"""Explicit native WhatsApp task creation through the canonical CRM writer."""
import os
import time
from uuid import UUID

from aiohttp import web

from tenant_crm_native_tasks import NativeTaskAccessError
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lead_id
from worker_crm_capacity import dialog_io

FLAG = 'BEINONE_A01_DIALOG_CRM_CREATE_ENABLED'


def _enabled():
    from tenant_mobile_a01_crm import enabled
    return enabled() and os.getenv(FLAG) == 'true'


def _task_route(cur, scope, token, lead):
    from tenant_mobile_a01_crm import _scope
    profile, route, _, policy, observer = _scope(cur, scope, token, lead)
    if observer or not policy.allows_action('tasks','create'):
        raise Denied(404)
    return profile, route


def task_choice(scope,token,profile,route):
    from tenant_mobile_a01_sources import _seal
    return _seal(scope,token,'wa-crm','task-create',
        [profile['tenant_id'],str(profile['telegram_id']),route,int(time.time())+1800])


def _proof(scope,token,profile,route,choice):
    from tenant_mobile_a01_sources import _open
    value=_open(scope,token,'wa-crm','task-create',choice)
    if (not isinstance(value,list) or len(value)!=4 or value[:3]!=
            [profile['tenant_id'],str(profile['telegram_id']),route] or type(value[3]) is not int or
            not int(time.time())<=value[3]<=int(time.time())+1800):
        raise Denied(409)


def parse(data):
    if not isinstance(data,dict) or set(data)!={'text','request_id','priority','due_at','choice'}:
        raise Denied(400)
    from tenant_mobile_a01_sources import OPAQUE
    if not isinstance(data['choice'],str) or not OPAQUE.fullmatch(data['choice']):
        raise Denied(400)
    text=data['text']
    due=data['due_at']
    if (not isinstance(text,str) or not 1<=len(text.strip())<=1000 or '\x00' in text
            or any(0xd800<=ord(c)<=0xdfff for c in text)
            or data['priority'] not in ('normal','high','urgent')
            or (due is not None and (not isinstance(due,str) or not 1<=len(due)<=40))):
        raise Denied(400)
    try:
        request=UUID(data['request_id'])
        if request.version!=4 or str(request)!=data['request_id']:
            raise ValueError
    except (TypeError,ValueError,AttributeError):
        raise Denied(400) from None
    return data


def create(connect,scope,token,lead,fields):
    from tenant_crm_native_tasks import _tenant, create_task
    from tenant_mobile_a01_login import require_current
    if not _enabled():
        raise Denied(404)
    # Establish tenant from the actual bearer. The final check is inside the
    # writer transaction, after its existing tenant admission lock.
    with connect() as conn, conn.cursor() as cur:
        profile, original = _task_route(cur,scope,token,lead)
    tenant,actor=profile['tenant_id'],profile['telegram_id']
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        _tenant(cur,tenant,lock=True)
        fresh, route = _task_route(cur,scope,token,lead)
        if fresh!=profile or route!=original or not _enabled():
            raise Denied(409)
        _proof(scope,token,fresh,route,fields['choice'])
        result=create_task(tenant,None,fields['text'],actor,created_by=actor,actor_id=actor,
            due_at=fields['due_at'],priority=fields['priority'],idempotency_key=fields['request_id'],
            origin={'kind':'dialog',**route},connection=conn)
        require_current(scope)
        if not result or not _enabled():
            raise Denied(409)
        return {'status':'created','request_id':fields['request_id']}


def register_create(app, *, gate, connect):
    @gate
    async def task(request,scope):
        if not _enabled():
            raise Denied(404)
        if request.query or request.headers.get('Origin',ORIGIN)!=ORIGIN or request.headers.get('Content-Encoding'):
            raise Denied(403)
        if request.content_type!='application/json':
            raise Denied(400)
        from tenant_browser_calls_api import body
        from tenant_mobile_a01_source_actions import _unique
        import json
        try:
            fields=parse(json.loads(await body(request,8192),object_pairs_hook=_unique))
            result=await dialog_io.run(create,connect,scope,bearer(request),lead_id(request.match_info['lead']),fields)
        except NativeTaskAccessError as error:
            raise Denied(error.status) from None
        except (ValueError,TypeError,UnicodeError,RecursionError):
            raise Denied(400) from None
        return web.json_response(result,headers=HEADERS)

    app.router.add_post(PREFIX+'/dialogs/{lead}/crm/task',task)
