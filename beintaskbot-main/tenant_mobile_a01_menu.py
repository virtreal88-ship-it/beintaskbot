"""Exact A01 WhatsApp dialog menu: existing owner journal and inbox removal."""
import os
import time

from aiohttp import web
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lead_id, lock_session
from tenant_mobile_a01_media import _hidden
from tenant_mobile_a01_work import _id
from worker_crm_capacity import dialog_io

CONFIRM = {
 'ru':'Убрать этот диалог из списка на выбранном канале? Переписка сохранится. Новое сообщение клиента вернёт диалог в список.',
 'az':'Bu dialoq seçilmiş kanalın siyahısından silinsin? Yazışma saxlanılacaq. Müştərinin yeni mesajı dialoqu siyahıya qaytaracaq.',
 'en':'Remove this conversation from the selected channel’s list? The history will be kept. A new customer message will bring it back.',
}


def enabled():
    return os.environ.get('BEINONE_A01_DIALOG_MENU_ENABLED')=='true'


def _route(cur,scope,token,lead):
    from tenant_whatsapp_native_projection import GROUP
    from tenant_dialog_lifecycle import _row, enabled as lifecycle_enabled
    from tenant_mobile_a01_dialog import authorized
    from tenant_operator_access import _resolve_connect_route, access

    if not enabled():
        raise Denied(404)
    profile = lock_session(cur,scope,token)
    tenant,_,policy = access(cur,profile,'dialogs','view')
    if _hidden(cur,profile):
        raise Denied(404)
    candidate = _resolve_connect_route(cur,tenant,lead_id=lead)
    address = candidate['conversation_id']
    if GROUP.fullmatch(address):
        # The native group scope is transcript, lines and roster only.  Do
        # not mint a removal permit or expose the direct AI journal here.
        raise Denied(404)
    _,_,source = authorized(cur,scope,token,lead,'view')
    channel = str(source['connect_channel_id'])
    work = _row(cur,tenant,channel,address) if lifecycle_enabled(cur,tenant) else None
    route = {'provider':'connect','channel_id':channel,'conversation_id':address,'lead_id':lead}
    return profile,policy,route,work


def _fingerprint(profile, route, work):
    # Exact current channel, actor, and episode revision; opaque on wire.
    return [profile['tenant_id'],profile['telegram_id'],*[route[k] for k in ('channel_id','conversation_id','lead_id')],
            str((work or {}).get('id') or ''),int((work or {}).get('revision') or 0)]


def _permit_codec(scope, token, lead):
    from tenant_mobile_a01_sources import _open,_seal
    signed=scope.digest('a01-removal-secret',token)
    aad=['a01-operator-dialog-removal-v1',lead]
    return (lambda value:_seal(scope,signed,aad,'dismiss-inbox',value),
            lambda handle:_open(scope,signed,aad,'dismiss-inbox',handle))


def _can_remove(policy, route, work):
    from tenant_operator_dialog_removal import can_remove
    return can_remove(policy,{**route,'lifecycle':{'operator_id':(work or {}).get('operator_id')}})


def available(cur,scope,token,lead):
    if not enabled():
        return False
    try:
        _,policy,_,_=_route(cur,scope,token,lead)
    except (Denied,TenantLinearError) as exc:
        if exc.status not in (403,404,409):
            raise
        return False
    return policy.profile.get('role')=='owner'


def menu(connect,scope,token,lead):
    with connect() as conn,conn.cursor() as cur:
        profile,policy,route,work = _route(cur,scope,token,lead)
        owner = policy.profile.get('role')=='owner'
        permitted = _can_remove(policy,route,work)
        result={'can_remove_dialog':permitted,'can_view_ai_journal':owner}
        if permitted:
            seal,_ = _permit_codec(scope,token,lead)
            result['removal_permit'] = seal([_fingerprint(profile,route,work),int(time.time())])
            result['removal_confirmation'] = CONFIRM
        return result


def remove(connect,scope,token,lead,request_id,permit):
    from tenant_operator_dialog_removal import remove as pwa_remove
    _,open_ = _permit_codec(scope,token,lead)
    fingerprint,issued = open_(permit)
    if type(issued) is not int or not 0<=int(time.time())-issued<=300:
        raise Denied(409)
    with connect() as conn,conn.cursor() as cur:
        profile,policy,route,work = _route(cur,scope,token,lead)
        if not _can_remove(policy,route,work):
            raise Denied(403)
        if _fingerprint(profile,route,work)!=fingerprint:
            raise Denied(409)

    def guard(cur,_provided,selected):
        try:
            current,rights,live,workflow=_route(cur,scope,token,lead)
            if not _can_remove(rights,live,workflow):
                raise Denied(403)
            if (dict(live,lead_id=str(live['lead_id']))!=selected or _fingerprint(current,live,workflow)!=fingerprint
                    or not 0<=int(time.time())-issued<=300):
                raise Denied(409)
        except Denied as error:
            raise TenantLinearError('dialog_removal_scope_changed',error.status) from None

    result=pwa_remove(profile,dict(route,request_id=request_id,confirmed=True),native_guard=guard)
    if result.get('removed') is not True or any(str(result.get(key))!=str(value) for key,value in route.items()):
        raise Denied(409)
    return {'removed':True,'dialog_id':str(lead),'request_id':request_id,'history_preserved':True}


def journal(connect,scope,token,lead):
    from tenant_dialog_ai_journal import read
    with connect() as conn,conn.cursor() as cur:
        profile,policy,route,work = _route(cur,scope,token,lead)
        if policy.profile.get('role')!='owner':
            raise Denied(404)
        proof=_fingerprint(profile,route,work)
    result=read(profile,route,'')
    with connect() as conn,conn.cursor() as cur:
        profile,policy,route,work=_route(cur,scope,token,lead)
        if policy.profile.get('role')!='owner' or _fingerprint(profile,route,work)!=proof:
            raise Denied(409)
    return {'coverage':result['coverage'],'entries':result['entries']}


def register_menu(app,*,gate,connect):
    @gate
    async def get_menu(request,scope):
        if request.query:
            raise Denied(400)
        result=await dialog_io.run(menu,connect,scope,bearer(request),lead_id(request.match_info['lead']))
        return web.json_response(result,headers=HEADERS)

    @gate
    async def get_journal(request,scope):
        if request.query:
            raise Denied(400)
        result=await dialog_io.run(journal,connect,scope,bearer(request),lead_id(request.match_info['lead']))
        return web.json_response(result,headers=HEADERS)

    @gate
    async def post_remove(request,scope):
        if not enabled():
            raise Denied(404)
        if request.headers.get('Origin') not in (None,ORIGIN) or request.headers.get('Content-Encoding'):
            raise Denied(403)
        if (request.query or request.content_type!='application/json' or request.content_length is None
                or not 0<request.content_length<=4096):
            raise Denied(400)
        try:
            data=await request.json()
            if (not isinstance(data,dict) or set(data)!={'request_id','permit','confirmed'} or data['confirmed'] is not True
                    or not isinstance(data['permit'],str) or len(data['permit'])>2048):
                raise Denied(400)
            request_id=_id(data['request_id'],require_v4=True)
        except (TypeError,ValueError,AttributeError) as error:
            raise Denied(400) from error
        result=await dialog_io.run(remove,connect,scope,bearer(request),lead_id(request.match_info['lead']),request_id,data['permit'])
        return web.json_response(result,headers=HEADERS)

    app.router.add_get(PREFIX+'/dialogs/{lead}/menu',get_menu,allow_head=False)
    app.router.add_get(PREFIX+'/dialogs/{lead}/menu/ai-journal',get_journal,allow_head=False)
    app.router.add_post(PREFIX+'/dialogs/{lead}/remove',post_remove)
