"""Tenant-authenticated native deals; stores own scoped scalar queue receipts."""
import asyncio
from datetime import date, datetime
from uuid import UUID
from aiohttp import web
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, unavailable_response, with_capacity_response
from tenant_crm_native_deals import create_deal,get_deal,list_deals,update_deal,archive_deal,deal_options,set_deal_company_link,move_deal_stage,search_create_contacts,set_deal_responsible
from tenant_beinsystems_operator import OperatorError
from tenant_request_origin import require_json_post
from tenant_linear_policy import TenantLinearError
from tenant_policy import TenantPolicy
from tenant_crm_native_access import CRMAccessError
from tenant_crm_request_context import require_expected_context, CRMContextError, native_policy_profile


def _jsonable(value):
    if isinstance(value,UUID): return str(value)
    if isinstance(value,(date,datetime)): return value.isoformat()
    if isinstance(value,dict): return {k:_jsonable(v) for k,v in value.items()}
    if isinstance(value,list): return [_jsonable(v) for v in value]
    return value


def handler(member_from_request,origin,logger,*,company_relation=False):
    @with_capacity_response
    async def handle(request):
        profile = await session_io.run(member_from_request, request)
        if not profile:
            return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
        profile = native_policy_profile(profile)
        policy=TenantPolicy(profile)
        tenant_id=str(profile['tenant_id']); deal_id=request.match_info.get('id')
        actor = profile.get('telegram_id') or 0
        if deal_id:
            try: UUID(deal_id)
            except (TypeError,ValueError): return web.json_response({'success':False,'error':'invalid_id'},status=400)
        try:
            require_expected_context(request, profile)
            if company_relation:
                require_json_post(request,origin)
                data=await request.json()
                if (not deal_id or not isinstance(data,dict) or set(data)!={'company_id','unlink'}
                        or not isinstance(data.get('unlink'),bool)):
                    raise ValueError('invalid relation fields')
                if not policy.allows_action('deals','update'):
                    raise CRMAccessError()
                result=await asyncio.to_thread(set_deal_company_link,tenant_id,deal_id,
                    data['company_id'],unlink=data['unlink'],actor_id=actor)
                if result is None:
                    return web.json_response({'success':False,'error':'not_found'},status=404,
                        headers={'Cache-Control':'no-store'})
                return web.json_response({'success':True,'data':_jsonable(result)},
                    headers={'Cache-Control':'no-store'})
            if request.method=='GET':
                if deal_id and request.query.get('history_evidence')=='1':
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise CRMContextError('contacts_context_changed',409)
                    from tenant_sales_deal_evidence import read
                    result=await record_read_io.run(read,tenant_id,actor,deal_id)
                    return web.json_response({'success':True,**result},headers={'Cache-Control':'no-store'})
                if deal_id and request.query.get('history_sources')=='1':
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise CRMContextError('contacts_context_changed',409)
                    from tenant_sales_deal_sources import read
                    result=await read(profile,deal_id)
                    return web.json_response({'success':True,**result},headers={'Cache-Control':'no-store'})
                if deal_id and request.query.get('lifecycle')=='1':
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise CRMContextError('contacts_context_changed',409)
                    before=request.query.get('before')
                    if before is not None:
                        before=str(UUID(before))
                    from tenant_sales_deal_events import read
                    result=await record_read_io.run(read,tenant_id,actor,deal_id,before=before)
                    return web.json_response({'success':True,**result},headers={'Cache-Control':'no-store'})
                if not deal_id and 'contact_search' in request.query:
                    if not {'expected_tenant_id', 'expected_user_id'} <= set(request.query):
                        raise CRMContextError('contacts_context_changed', 409)
                    if not policy.allows_action('deals', 'create') or not policy.allows_action('customers', 'view'):
                        raise CRMAccessError()
                    term = request.query['contact_search'].strip()
                    if not 2 <= len(term) <= 120:
                        raise ValueError('invalid contact search')
                    rows = await record_read_io.run(search_create_contacts, tenant_id, term, actor_id=actor)
                    return web.json_response({'success':True,'contacts':_jsonable(rows)},headers={'Cache-Control':'no-store'})
                if request.query.get('options')=='1':
                    action = next((item for item in ('view', 'create', 'update') if policy.allows_action('deals', item)), None)
                    if action is None:
                        return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
                    result=await record_read_io.run(deal_options,tenant_id,actor_id=actor,action=action)
                    return web.json_response({'success':True,**_jsonable(result)},headers={'Cache-Control':'no-store'})
                if not policy.allows_action('deals','view'):
                    return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
                outcome=request.query.get('outcome')
                if outcome is not None and (len(request.query.getall('outcome'))!=1 or outcome not in ('open','all','won','lost')):
                    raise ValueError('invalid outcome')
                outcome_options={'outcome':outcome} if outcome is not None else {}
                if deal_id and request.query.get('board_row') == '1':
                    if not {'expected_tenant_id', 'expected_user_id'} <= request.query.keys():
                        raise CRMContextError('contacts_context_changed', 409)
                    pipeline = request.query.get('pipeline_id')
                    if pipeline is not None and (not 1 <= len(pipeline) <= 180 or pipeline != pipeline.strip() or not pipeline.isprintable()):
                        raise ValueError('invalid_pipeline')
                    rows = await record_read_io.run(list_deals, tenant_id, request.query.get('search', ''),
                        1, actor_id=actor, pipeline_id=pipeline, deal_id=deal_id, **outcome_options)
                    return web.json_response({'success': True, 'deal': _jsonable(rows[0]) if rows else None},
                                             headers={'Cache-Control': 'no-store'})
                if deal_id and request.query.get('notes')=='1':
                    from tenant_sales_deal_events import notes
                    result=await record_read_io.run(notes,tenant_id,actor,deal_id)
                    return web.json_response({'success':True,**_jsonable(result)},headers={'Cache-Control':'no-store'})
                if deal_id:
                    include_events=request.query.get('feed')=='1'
                    deal = await record_read_io.run(get_deal, tenant_id, deal_id, actor_id=actor,
                        **({'include_events':True} if include_events else {}))
                    if deal is None:
                        return web.json_response({'success':False,'error':'not_found'},status=404)
                    result = {'deal': deal}
                else:
                    raw = request.query.getall('offset', ['0'])
                    if (len(raw) != 1 or not raw[0].isascii() or not raw[0].isdecimal()
                            or len(raw[0]) > 10 or int(raw[0]) > 2_147_483_647):
                        raise ValueError('invalid_offset')
                    pipeline = request.query.get('pipeline_id')
                    if pipeline is not None and (not 1<=len(pipeline)<=180 or pipeline!=pipeline.strip() or not pipeline.isprintable()):
                        raise ValueError('invalid_pipeline')
                    offset, limit = int(raw[0]), 50
                    deals = await record_read_io.run(list_deals, tenant_id, request.query.get('search', ''),
                                                    limit + 1, actor_id=actor, offset=offset,
                                                    **outcome_options, **({'pipeline_id':pipeline} if pipeline is not None else {}))
                    result = {'deals': deals[:limit],
                              'next_offset': offset + limit if len(deals) > limit else None}
                return web.json_response({'success':True, **_jsonable(result)},headers={'Cache-Control':'no-store'})
            require_json_post(request,origin)
            data=await request.json()
            if not isinstance(data,dict): return web.json_response({'success':False,'error':'invalid_body'},status=400)
            action = data.get('action')
            # Resolve a valid operation before choosing its permission. An
            # item-only archive on the collection must never fall through to
            # create under a delete grant.
            allowed_actions = (None, 'update', 'archive', 'move_stage', 'set_responsible', 'set_contact', 'add_note','edit_note','delete_note') if deal_id else (None, 'create')
            if action not in allowed_actions:
                return web.json_response({'success': False, 'error': 'invalid_action'}, status=400)
            permission_action='delete' if action=='archive' else ('create' if not deal_id else 'update')
            if not policy.allows_action('deals',permission_action):
                return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
            if data.get('action')=='archive' and deal_id:
                result=await asyncio.to_thread(archive_deal,tenant_id,deal_id,actor_id=actor)
                return web.json_response({'success':True,'archived':result})
            if action in ('edit_note','delete_note'):
                from tenant_sales_deal_events import notes
                keys={'action','id','revision'}|({'text'} if action=='edit_note' else set())
                if set(data)!=keys or not isinstance(data['id'],str):
                    raise ValueError('invalid note fields')
                if not {'expected_tenant_id','expected_user_id'} <= set(request.query):
                    raise CRMContextError('contacts_context_changed',409)
                receipt=await asyncio.to_thread(notes,tenant_id,actor,deal_id,action=action,note_id=data['id'],
                    revision=data['revision'],text=data.get('text'))
                return web.json_response({'success':True,**_jsonable(receipt)},headers={'Cache-Control':'no-store'})
            if action == 'add_note':
                from tenant_sales_deal_events import notes
                if set(data)!={'action','request_id','text'} or not isinstance(data['request_id'],str):
                    raise ValueError('invalid note fields')
                if not {'expected_tenant_id','expected_user_id'} <= set(request.query):
                    raise CRMContextError('contacts_context_changed',409)
                receipt=await asyncio.to_thread(notes,tenant_id,actor,deal_id,request_id=data['request_id'],text=data['text'])
                return web.json_response({'success':True,**_jsonable(receipt)},headers={'Cache-Control':'no-store'})
            if action == 'set_contact':
                from tenant_crm_native_deals import set_deal_contact
                if set(data)!={'action','contact_id','expected_contact_id'} or any(value is not None and not isinstance(value,str) for value in (data['contact_id'],data['expected_contact_id'])):
                    raise ValueError('invalid relation fields')
                if not {'expected_tenant_id','expected_user_id'} <= set(request.query):
                    raise CRMContextError('contacts_context_changed',409)
                result=await asyncio.to_thread(set_deal_contact,tenant_id,deal_id,data['contact_id'],data['expected_contact_id'],actor_id=actor)
                if not result:return web.json_response({'success':False,'error':'not_found'},status=404)
                return web.json_response({'success':True,'deal':_jsonable(result)},headers={'Cache-Control':'no-store'})
            if action in ('set_responsible', 'move_stage'):
                local_only = data.get('local_only') is True
                if action == 'set_responsible':
                    if not local_only or set(data) != {'action','responsible_id','expected_updated_at','local_only'}:
                        raise ValueError('invalid responsible fields')
                else:
                    required = {'action','stage_id','expected_updated_at'}
                    allowed = ((required | {'pipeline_id','local_only'},) if 'local_only' in data
                               else (required, required | {'pipeline_id'}))
                    if (set(data) not in allowed or ('local_only' in data and not local_only)
                            or ('pipeline_id' in data and not isinstance(data['pipeline_id'], str))):
                        raise ValueError('invalid stage fields')
                if not {'expected_tenant_id', 'expected_user_id'} <= set(request.query):
                    raise CRMContextError('contacts_context_changed', 409)
                if action == 'set_responsible':
                    result = await asyncio.to_thread(set_deal_responsible, tenant_id, deal_id,
                        data['responsible_id'], expected_updated_at=data['expected_updated_at'], actor_id=actor)
                else:
                    result = await asyncio.to_thread(move_deal_stage, tenant_id, deal_id,
                        data['stage_id'], expected_updated_at=data['expected_updated_at'], actor_id=actor,
                        **({'pipeline_id':data['pipeline_id']} if 'pipeline_id' in data else {}),
                        allow_system_terminal=True, **({'local_only':True} if local_only else {}))
                if result is None:
                    return web.json_response({'success':False,'error':'not_found'},status=404,
                        headers={'Cache-Control':'no-store'})
                if local_only:
                    # Never fall through to the legacy full-record outbox,
                    # including a CAS-valid no-op with no sync receipt.
                    return web.json_response({'success':True,'deal':_jsonable(result)},
                        headers={'Cache-Control':'no-store'})
            else:
                result = None
            fields={k:data.get(k) for k in ('title','pipeline_id','stage_id','contact_id','responsible_id','channel_id','conversation_id','description')}
            if action == 'move_stage': pass
            elif deal_id:
                if 'budget' in data:
                    if not isinstance(data['budget'], str):
                        raise ValueError('invalid budget')
                    fields['budget'] = data['budget']
                for key in ('client_name_override', 'client_phone_override'):
                    if key in data:
                        if not isinstance(data[key], str):
                            raise ValueError('invalid client details')
                        fields[key] = data[key]
                terminal={'allow_system_terminal':True} if {'expected_tenant_id','expected_user_id'} <= request.query.keys() else {}
                if 'expected_updated_at' in data:
                    if not terminal:
                        raise CRMContextError('contacts_context_changed', 409)
                    if not isinstance(data['expected_updated_at'], str):
                        raise ValueError('invalid deal revision')
                    fields['expected_updated_at'] = data['expected_updated_at']
                result=await asyncio.to_thread(update_deal,tenant_id,deal_id,**fields,actor_id=actor,**terminal)
            else:
                if {'dialog_phone', 'operator_company','source_task_id'} & data.keys() and not {
                        'expected_tenant_id', 'expected_user_id'} <= set(request.query):
                    raise CRMContextError('contacts_context_changed', 409)
                if 'standard_form' in data:
                    if data['standard_form'] is not True or 'source_task_id' in data:
                        raise ValueError('invalid create form')
                    if not {'expected_tenant_id','expected_user_id'} <= set(request.query):
                        raise CRMContextError('contacts_context_changed',409)
                    fields['standard_form']=True
                if 'dialog_phone' in data:
                    if not isinstance(data['dialog_phone'], str):
                        raise ValueError('invalid dialog phone')
                    fields['dialog_phone'] = data['dialog_phone']
                if 'operator_company' in data:
                    fields['operator_company'] = data['operator_company']
                    fields['operator_profile'] = profile
                if 'source_task_id' in data:
                    fields['source_task_id'] = str(UUID(data['source_task_id']))
                if 'expected_source_task_updated_at' in data:
                    if 'source_task_id' not in fields or not isinstance(data['expected_source_task_updated_at'],str):
                        raise ValueError('invalid sales task version')
                    from tenant_crm_native_task_api import _sales_deal_proof
                    fields['sales_task_version']=data['expected_source_task_updated_at']
                    fields['sales_route_proof']=await _sales_deal_proof(profile,fields['source_task_id'])
                terminal={'allow_system_terminal':True} if fields.get('standard_form') is True else {}
                result=await asyncio.to_thread(create_deal,tenant_id,**fields,deal_id=data.get('id'),actor_id=actor,**terminal)
            if deal_id and result is None: return web.json_response({'success':False,'error':'not_found'},status=404)
            try:
                from tenant_crm_sync_outbox import enqueue_change
                if (result.get('sync') or {}).get('mode') != 'scoped_scalar':
                    await asyncio.to_thread(enqueue_change,tenant_id,'deal',str(result['id']))
            except Exception:
                logger.warning('CRM deal sync enqueue unavailable: tenant=%s',tenant_id)
            return web.json_response({'success':True,'deal':_jsonable(result)})
        except CRMContextError as exc:
            return web.json_response({'success':False,'error':exc.code,'code':exc.code},status=exc.status,
                                     headers={'Cache-Control':'no-store','Vary':'Cookie'})
        except CRMAccessError as exc:
            return web.json_response({'success': False, 'error': exc.code}, status=exc.status,
                                     headers={'Cache-Control': 'no-store'})
        except OperatorError as exc:
            return web.json_response({'success':False,'error':str(exc)},status=exc.status,headers={'Cache-Control':'no-store'})
        except TenantLinearError:
            return web.json_response({'success':False,'error':'invalid_origin'},status=403,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError) as exc:
            return web.json_response({'success':False,'error':str(exc)[:120]},status=400)
        except CapacityUnavailable:
            return unavailable_response()
        except Exception:
            logger.exception('Native CRM deal operation failed: tenant=%s',tenant_id)
            return web.json_response({'success':False,'error':'deal_operation_failed'},status=503,headers={'Cache-Control':'no-store'})
    return handle
