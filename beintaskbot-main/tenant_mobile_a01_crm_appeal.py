"""Native WA direct form using the same ordinary-company appeal writer as PWA."""
import hashlib
import json
import os
import time
from uuid import UUID

from aiohttp import web

from tenant_crm_native_tasks import _tenant
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lead_id, require_current
from tenant_mobile_a01_sources import OPAQUE, _open, _seal
from tenant_support_dialog_company import COMPANY_REQUIRED
from worker_crm_capacity import dialog_io

FLAG='BEINONE_A01_DIALOG_CRM_APPEAL_ENABLED'


def enabled():
    from tenant_mobile_a01_crm import enabled as crm
    return crm() and os.getenv(FLAG)=='true'


def proof(cur,scope,token,profile,route,observer):
    if not enabled() or observer:
        return None
    from tenant_dialog_access import require_source
    from tenant_dialog_lifecycle import enabled as lifecycle, _row
    from tenant_support_access import require_create
    try:
        tenant,actor,policy=require_create(cur,profile)
        require_source(cur,tenant,policy,'connect',route['channel_id'],'update')
    except TenantLinearError as exc:
        if exc.status in (403,404):
            return None
        raise
    episode,revision=None,None
    if lifecycle(cur,tenant):
        row=_row(cur,tenant,route['channel_id'],route['conversation_id'])
        if not row or row['state']!='accepted' or row['operator_id']!=actor:
            return None
        episode,revision=str(row['id']),int(row['revision'])
    return _seal(scope,token,'wa-crm','appeal-create',
                 [tenant,str(actor),route,episode,revision,int(time.time())+1800])


def parse(data):
    if not isinstance(data,dict) or set(data)!={'title','description','employee_request','priority','choice','request_id'}:
        raise Denied(400)
    data=dict(data)
    for key,cap in [('title',160),('description',1000),('employee_request',1000)]:
        value=data[key]
        if (not isinstance(value,str) or not 1<=len(value.strip())<=cap or '\x00' in value
                or any(0xd800<=ord(c)<=0xdfff for c in value)):
            raise Denied(400)
        data[key]=value.strip()
    if data['priority'] not in ('normal','high','urgent') or not isinstance(data['choice'],str) or not OPAQUE.fullmatch(data['choice']):
        raise Denied(400)
    try:
        request=UUID(data['request_id'])
        if request.version!=4 or str(request)!=data['request_id']:
            raise ValueError
    except (AttributeError,TypeError,ValueError):
        raise Denied(400) from None
    return data


def create(connect,scope,token,lead,data):
    from tenant_mobile_a01_crm import _scope
    from tenant_support_access import require_create
    from tenant_support_inbox_store import create_in_transaction, _audit
    if not enabled():
        raise Denied(404)
    decoded=_open(scope,token,'wa-crm','appeal-create',data['choice'])
    if (not isinstance(decoded,list) or len(decoded)!=6 or type(decoded[5]) is not int or
            not int(time.time())<=decoded[5]<=int(time.time())+1800):
        raise Denied(409)
    with connect() as conn,conn.cursor() as cur:
        profile,route,_,_,_=_scope(cur,scope,token,lead)
    with connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        tenant, actor=profile['tenant_id'],profile['telegram_id']
        _tenant(cur,tenant,lock=True)
        current,current_route,_,_,_=_scope(cur,scope,token,lead)
        if not enabled() or current!=profile or current_route!=route or decoded[:3]!=[tenant,str(actor),route]:
            raise Denied(409)
        require_create(cur,current)
        episode,revision=decoded[3:5]
        request=data['request_id']
        frozen={k:data[k] for k in ('title','description','employee_request','priority')}
        frozen.update(dialog=route,episode=episode,revision=revision)
        fingerprint=hashlib.sha256(json.dumps(frozen,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        result=create_in_transaction(cur,tenant,route['channel_id'],route['conversation_id'],
            'Создано сотрудником','manual:'+request,actor=actor,source='manual',lead_id=lead,
            title=data['title'],description=data['description'],original_description=data['description'],
            employee_request=data['employee_request'],priority=data['priority'],episode_id=episode,
            expected_revision=revision,manual_input_hash=fingerprint,require_dialog_company=True)
        require_current(scope)
        if not result.get('id') or not enabled():
            raise Denied(409)
        if result['created']:
            _audit(cur,tenant,actor,'support_create','support_ticket',result['id'],
                {'request_id':request,'episode_id':episode,'lead_id':lead,
                 'channel_id':route['channel_id'],'developer_assignment':False})
        return {'status':'created','request_id':request}


def companies(cur,scope,token,profile,route,has_appeal):
    if not has_appeal:
        return []
    from tenant_beinsystems_operator_access import is_operator_workspace
    from tenant_dialog_company_set import _access, snapshot
    from tenant_beinsystems_operator import OperatorError
    from tenant_mobile_a01_crm import _safe
    route_key=('connect',route['lead_id'],route['channel_id'],route['conversation_id'])
    if not is_operator_workspace(profile['tenant_id']):
        return []
    try:
        tenant,actor,policy=_access(cur,profile,route_key)
        listing=snapshot(cur,tenant,actor,policy,route_key)
    except (OperatorError,TenantLinearError) as exc:
        if exc.status not in (403,404,409):
            raise
        return []
    options=[]
    for row in listing.get('companies',[])[:25]:
        name=_safe(row.get('name'))
        if not name:
            continue
        selected=row['id']==listing.get('active_company_id')
        choice=(_seal(scope,token,'wa-crm','appeal-company',
                    [tenant,str(actor),route,row['id'],row['revision'],int(time.time())+1800])
                if listing.get('can_manage') and not selected else None)
        options.append({'title':name,'selected':selected,'choice':choice})
    return options


def choose(connect,scope,token,lead,choice):
    from tenant_beinsystems_operator import OperatorError
    from tenant_dialog_company_set import _access, _can_edit, _save_choice, mark_changed, read_set
    from tenant_mobile_a01_crm import _scope
    allowed=_open(scope,token,'wa-crm','appeal-company',choice)
    if (not isinstance(allowed,list) or len(allowed)!=6 or type(allowed[5]) is not int or
            not int(time.time())<=allowed[5]<=int(time.time())+1800):
        raise Denied(409)
    with connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        profile,route,_,_,observer=_scope(cur,scope,token,lead)
        if not enabled() or observer or allowed[:3]!=[profile['tenant_id'],str(profile['telegram_id']),route]:
            raise Denied(409)
        route_key=('connect',lead,route['channel_id'],route['conversation_id'])
        try:
            tenant,actor,policy=_access(cur,profile,route_key,write=True)
            _can_edit(cur,tenant,actor,policy,route_key,write=True)
            current=read_set(cur,tenant,route_key,write=True,policy=policy)
            candidate=current.companies.get(allowed[3])
            if not candidate or candidate.revision!=allowed[4]:
                raise Denied(409)
            _save_choice(cur,tenant,current.subject,allowed[3])
            mark_changed(cur,tenant)
        except OperatorError as error:
            raise Denied(error.status) from None
        require_current(scope)
        if not enabled():
            raise Denied(404)
        return {'status':'selected'}


def register_appeal(app, *, gate, connect):
    @gate
    async def appeal(request,scope):
        if not enabled():
            raise Denied(404)
        if (request.query or request.headers.get('Origin',ORIGIN)!=ORIGIN or request.headers.get('Content-Encoding')
                or request.content_type!='application/json'):
            raise Denied(403)
        from tenant_browser_calls_api import body
        from tenant_mobile_a01_source_actions import _unique
        try:
            data=parse(json.loads(await body(request,12288),object_pairs_hook=_unique))
            result=await dialog_io.run(create,connect,scope,bearer(request),lead_id(request.match_info['lead']),data)
        except TenantLinearError as exc:
            if exc.status==409 and str(exc)==COMPANY_REQUIRED:
                return web.json_response({'error_code':COMPANY_REQUIRED},status=409,headers=HEADERS)
            raise
        except (ValueError,TypeError,UnicodeError,RecursionError):
            raise Denied(400) from None
        return web.json_response(result,headers=HEADERS)
    app.router.add_post(PREFIX+'/dialogs/{lead}/crm/appeal',appeal)

    @gate
    async def choose_company(request,scope):
        if not enabled():
            raise Denied(404)
        if (request.query or request.headers.get('Origin',ORIGIN)!=ORIGIN or request.headers.get('Content-Encoding')
                or request.content_type!='application/json'):
            raise Denied(403)
        from tenant_browser_calls_api import body
        from tenant_mobile_a01_source_actions import _unique
        try:
            data=json.loads(await body(request,2048),object_pairs_hook=_unique)
            if (not isinstance(data,dict) or set(data)!={'choice'} or not isinstance(data['choice'],str)
                    or not OPAQUE.fullmatch(data['choice'])):
                raise Denied(400)
            result=await dialog_io.run(choose,connect,scope,bearer(request),lead_id(request.match_info['lead']),data['choice'])
        except (ValueError,TypeError,UnicodeError,RecursionError):
            raise Denied(400) from None
        return web.json_response(result,headers=HEADERS)
    app.router.add_post(PREFIX+'/dialogs/{lead}/crm/appeal/company',choose_company)
