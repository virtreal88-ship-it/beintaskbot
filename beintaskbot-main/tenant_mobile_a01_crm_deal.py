"""Native WhatsApp dialog-linked ordinary deals with opaque eligible stages."""
import json
import os
import time
from uuid import UUID

from aiohttp import web

from tenant_crm_native_access import CRMAccessError, current_access, require_defined_relation
from tenant_crm_native_deals import create_deal, workflow_options
from tenant_mobile_a01_login import Denied, HEADERS, ORIGIN, PREFIX, bearer, lead_id, require_current
from tenant_mobile_a01_sources import OPAQUE, _open, _seal
from worker_crm_capacity import dialog_io

FLAG='BEINONE_A01_DIALOG_CRM_DEAL_ENABLED'


def enabled():
    from tenant_mobile_a01_crm import enabled as crm
    return crm() and os.getenv(FLAG)=='true'


def context(cur,profile,route):
    from tenant_dialog_crm_relations import _saved_dialog_contact,_visible_saved_contact
    tenant,actor=profile['tenant_id'],profile['telegram_id']
    grant=current_access(cur,tenant,actor,'deals','create')
    require_defined_relation(grant,'deals','dialogs')
    contact_grant=current_access(cur,tenant,actor,'customers','view')
    saved=_saved_dialog_contact(cur,tenant,route)
    if not saved or saved.get('conflict'):
        raise Denied(404)
    contact=_visible_saved_contact(cur,tenant,contact_grant,saved)
    if not contact:
        raise Denied(404)
    rows,_=workflow_options(cur,tenant,grant,internal_only=True)
    return contact,rows


def options(cur,scope,token,profile,route,observer):
    if not enabled() or observer:
        return []
    from tenant_mobile_a01_crm import _safe
    try:
        contact,rows=context(cur,profile,route)
    except (Denied,CRMAccessError) as error:
        if error.status in (403,404,409):
            return []
        raise
    key=[profile['tenant_id'],str(profile['telegram_id']),route,str(contact['id'])]
    expiry=int(time.time())+1800
    out=[]
    for row in rows[:40]:
        pipeline,name=_safe(row.get('pipeline_name')),_safe(row.get('stage_name'))
        if pipeline and name:
            out.append({'pipeline':pipeline,'stage':name,'choice':_seal(scope,token,'wa-crm','deal-stage',
                [*key,row['pipeline_id'],row['stage_id'],expiry])})
    return out


def parse(data):
    if not isinstance(data,dict) or set(data)!={'choice','request_id','title','description'}:
        raise Denied(400)
    for key,maxlen in [('title',240),('description',12000)]:
        s=data[key]
        if (not isinstance(s,str) or len(s.strip())>maxlen or '\x00' in s or any(0xd800<=ord(c)<=0xdfff for c in s)):
            raise Denied(400)
    if not isinstance(data['choice'],str) or not OPAQUE.fullmatch(data['choice']):
        raise Denied(400)
    try:
        request=UUID(data['request_id'])
        if request.version!=4 or str(request)!=data['request_id']:
            raise ValueError
    except (TypeError,ValueError,AttributeError):
        raise Denied(400) from None
    return data


def create(connect,scope,token,lead,data):
    from tenant_crm_scalar_store import lock_admission
    from tenant_dialog_crm_relations import _verified_phone
    from tenant_mobile_a01_crm import _scope
    if not enabled():
        raise Denied(404)
    choice=_open(scope,token,'wa-crm','deal-stage',data['choice'])
    if (not isinstance(choice,list) or len(choice)!=7 or type(choice[6]) is not int or
            not int(time.time())<=choice[6]<=int(time.time())+1800):
        raise Denied(409)
    with connect() as conn,conn.cursor() as cur:
        profile,route,_,_,observer=_scope(cur,scope,token,lead)
        if observer:
            raise Denied(404)
    tenant,actor=profile['tenant_id'],profile['telegram_id']
    with connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        lock_admission(cur,tenant,actor)
        current,fresh,_,_,observer=_scope(cur,scope,token,lead)
        if observer or current!=profile or fresh!=route or not enabled():
            raise Denied(409)
        contact,rows=context(cur,current,fresh)
        if choice[:4]!=[tenant,str(actor),fresh,str(contact['id'])]:
            raise Denied(409)
        pipeline,stage=choice[4:6]
        if not any((r['pipeline_id'],r['stage_id'])==(pipeline,stage) for r in rows):
            raise Denied(409)
        # Serialize with existing contact linking and check the selected record
        # again before the canonical deal insert.
        from tenant_ai_dialog_scope import lock_dialog
        lock_dialog(cur,tenant,'connect',route['channel_id'],route['conversation_id'])
        cur.execute("""SELECT contact_id FROM saas_crm_native_dialog_contacts
          WHERE tenant_id=%s::uuid AND provider='connect' AND lead_id=%s AND channel_id=%s AND conversation_id=%s
          FOR SHARE""", (tenant,lead,route['channel_id'],route['conversation_id']))
        cur.fetchall()
        cur.execute("""SELECT contact_id FROM saas_crm_native_contact_conversations
          WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s::uuid AND conversation_id=%s
          FOR SHARE""", (tenant,route['channel_id'],route['conversation_id']))
        cur.fetchall()
        cur.execute("""SELECT p.pipeline_id FROM saas_tenant_pipelines p JOIN saas_tenant_pipeline_stages s
            USING (tenant_id,pipeline_id) WHERE p.tenant_id=%s::uuid AND p.pipeline_id=%s AND s.stage_id=%s
            AND p.active FOR SHARE OF p,s""",(tenant,pipeline,stage))
        if not cur.fetchone():
            raise Denied(409)
        verified,latest=context(cur,current,fresh)
        if str(verified['id'])!=str(contact['id']) or not any(
                (row['pipeline_id'],row['stage_id'])==(pipeline,stage) for row in latest):
            raise Denied(409)
        result=create_deal(tenant,data['title'],pipeline,stage,contact_id=contact['id'],
            actor_id=actor,channel_id=route['channel_id'],conversation_id=route['conversation_id'],
            dialog_phone=_verified_phone(cur,tenant,route),description=data['description'],
            deal_id=data['request_id'],connection=conn,standard_form=True)
        require_current(scope)
        if not result or not enabled():
            raise Denied(409)
        return {'status':'created','request_id':data['request_id']}


def register_deal(app, *, gate, connect):
    @gate
    async def deal(request,scope):
        if not enabled():
            raise Denied(404)
        if (request.query or request.headers.get('Origin',ORIGIN)!=ORIGIN or request.headers.get('Content-Encoding')
                or request.content_type!='application/json'):
            raise Denied(403)
        from tenant_browser_calls_api import body
        from tenant_mobile_a01_source_actions import _unique
        try:
            data=parse(json.loads(await body(request,64000),object_pairs_hook=_unique))
            result=await dialog_io.run(create,connect,scope,bearer(request),lead_id(request.match_info['lead']),data)
        except CRMAccessError as error:
            raise Denied(error.status) from None
        except ValueError as error:
            raise Denied(409 if str(error) in ('deal id conflict','conversation already linked to another deal') else 400) from None
        except (TypeError,UnicodeError,RecursionError):
            raise Denied(400) from None
        return web.json_response(result,headers=HEADERS)
    app.router.add_post(PREFIX+'/dialogs/{lead}/crm/deal',deal)
