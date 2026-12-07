"""Deal-local customer display fields. Never send this edit to Kommo."""
import hashlib
import json
import re
from dataclasses import asdict
from uuid import uuid4

from aiohttp import web
from tenant_crm_relation_identity import lock_read_binding
from tenant_kommo_deal_details import snapshot_fields
from tenant_kommo_local_state import audit, enabled, write
from tenant_member_access import page_capabilities
from tenant_policy import TenantPolicy, positive_id
from tenant_task_flow import TaskFlowError, _attempt, _positive, query
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, with_capacity_response


def can_edit(profile, original, effective):
    policy = TenantPolicy(profile)
    if (not policy.kommo_access() or not page_capabilities(profile).get('deals')
            or not policy.can_read_kommo_chat(original) or not policy.can_read_kommo_chat(effective)
            or policy.action_scope('deals','view') not in (None,'all')
            or not policy.allows_action('deals','update') or policy.action_scope('deals','update') not in (None,'all')):
        return False
    if profile.get('role') == 'owner':
        return True
    def in_scope(row):
        return any(positive_id(row.get('pipeline_id'))==entry['pipeline_id'] and
            (not entry['status_ids'] or positive_id(row.get('status_id')) in entry['status_ids'])
            for entry in policy.kommo_pipeline_scope())
    # Reading an own-created lead is not permission to edit.
    return in_scope(original) and in_scope(effective)


def _inherited(row):
    snapshot=snapshot_fields(row)
    return (snapshot.get('contact_name') or '', snapshot.get('contact_phone') or '')


def _parts(binding, ident, raw_proof, row, overlay):
    local=(overlay or {}).get('customer') or {}
    old_name,old_phone=_inherited(row)
    value=dict(contact_name=local['name'] if local.get('name') is not None else old_name,
               contact_phone=local['phone'] if local.get('phone') is not None else old_phone)
    revision=[asdict(binding),str(ident),raw_proof,str(local.get('revision') or ''),old_name,old_phone]
    value['customer_revision']=hashlib.sha256(json.dumps(revision,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    value['customer_local_fields']=[field for field in ('name','phone') if local.get(field) is not None]
    return value,local


def display(binding, ident, raw_proof, profile, original, effective, overlay):
    if not raw_proof or not TenantPolicy(profile).can_read_kommo_chat(effective):
        return effective
    fields,_ = _parts(binding,ident,raw_proof,original,overlay)
    effective={**effective,**fields,'can_edit_customer':can_edit(profile,original,effective)}
    if 'phone' in fields['customer_local_fields']:
        effective['phone']=fields['contact_phone']
    return effective


def _text(value,limit):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
        raise TaskFlowError('deal_invalid_customer')
    return value.strip()


def _phone(value):
    value=_text(value,49)
    if value and (not re.fullmatch(r'[+0-9(). -]+',value)
        or value.count('+')>1 or ('+' in value and not value.startswith('+'))
        or not 5<=sum(c.isdigit() for c in value)<=18):
        raise TaskFlowError('deal_invalid_customer')
    return value


def update(profile,data):
    if not isinstance(data,dict) or set(data)!={'lead_id','contact_name','contact_phone','expected_customer_revision'}:
        raise TaskFlowError('deal_invalid_customer')
    if not isinstance(data['lead_id'],str):
        raise TaskFlowError('deal_invalid_customer')
    ident=_positive(data['lead_id'])
    expected=data['expected_customer_revision']
    if not isinstance(expected,str) or not re.fullmatch('[0-9a-f]{64}',expected):
        raise TaskFlowError('deal_invalid_customer')
    raw_name,raw_phone=data['contact_name'],data['contact_phone']
    if any(not isinstance(value,str) or len(value)>512 for value in (raw_name,raw_phone)):
        raise TaskFlowError('deal_invalid_customer')

    def save(cur,current,_all):
        from tenant_kommo_local_deal import locked_snapshot, project
        tenant,actor=current['tenant_id'],current['telegram_id']
        if not enabled(tenant):
            raise TaskFlowError('kommo_deal_unavailable',404)
        binding=lock_read_binding(cur,tenant)
        if not binding:
            raise TaskFlowError('kommo_deal_unavailable',404)
        original,proof,overlay=locked_snapshot(cur,binding,ident)
        effective=project(original,overlay,proof)
        if not can_edit(current,original,effective):
            raise TaskFlowError('kommo_deal_unavailable',404)
        fields,local=_parts(binding,ident,proof,original,overlay)
        if fields['customer_revision']!=expected:
            raise TaskFlowError('deal_customer_changed',409)
        values=dict(name=raw_name if raw_name==fields['contact_name'] else _text(raw_name,180),
                    phone=raw_phone if raw_phone==fields['contact_phone'] else _phone(raw_phone))
        previous={key:local.get(key) for key in values}
        next_values={key:previous[key] if values[key]==fields['contact_'+key] else values[key] or None for key in values}
        if next_values!=previous:
            new={**next_values,'revision':str(uuid4())}
            write(cur,binding,'leads',ident,{**(overlay or {}),'customer':new})
            audit(cur,binding,actor,'kommo_deal_customer_local','kommo_lead',ident,
                  {'updated_fields':[key for key in values if next_values[key]!=previous[key]]})
            fields,_=_parts(binding,ident,proof,original,{**(overlay or {}),'customer':new})
        return {**fields,'can_edit_customer':True}
    return _attempt(profile,save)


def handler(*, member, origin, logger):
    def response(data,status=200):
        return web.json_response(data,status=status,headers={'Cache-Control':'no-store'})
    @with_capacity_response
    async def handle(request):
        try:
            profile=await session_io.run(member,request)
            if (not profile or request.method!='PUT' or request.content_type!='application/json'
                    or request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/')):
                raise TaskFlowError('kommo_deal_unavailable',403)
            if set(query(request,profile,required=True))!={'expected_tenant_id','expected_user_id'}:
                raise TaskFlowError('deal_invalid_customer')
            try:
                data=await request.json()
            except (ValueError,TypeError):
                raise TaskFlowError('deal_invalid_customer') from None
            result=await record_read_io.run(update,profile,data)
            return response({'success':True,'customer':result})
        except TaskFlowError as exc:
            return response({'success':False,'error':exc.code},exc.status)
        except CapacityUnavailable:
            raise
        except Exception:
            logger.exception('Kommo deal customer edit unavailable')
            return response({'success':False,'error':'deal_customer_unavailable'},503)
    return handle

