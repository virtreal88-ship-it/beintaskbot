"""Permission-checked API for native CRM tasks; no provider calls."""
import asyncio
import re
import json
from datetime import date,datetime
from uuid import UUID
from aiohttp import web
from worker_crm_capacity import CapacityUnavailable, record_read_io, session_io, unavailable_response, with_capacity_response
from tenant_crm_native_tasks import create_task,get_task,list_tasks,update_task,set_task_state,archive_task,task_options,NativeTaskAccessError,task_access_allowed
from tenant_policy import TenantPolicy
from tenant_scoped_access import scoped_access_enabled
from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_tasks import can_transfer_to_manager, task_can_assign_others
from tenant_linear_policy import TenantLinearError

class TaskRequestOriginError(TenantLinearError):
    pass
from tenant_request_origin import require_json_post
from tenant_task_flow import query as flow_query,read as read_flow,TaskFlowError
from tenant_crm_request_context import native_policy_profile

def _jsonable(value):
    if isinstance(value,UUID):return str(value)
    if isinstance(value,(date,datetime)):return value.isoformat()
    if isinstance(value,dict):return {k:_jsonable(v) for k,v in value.items()
        if k not in {'access_responsible_id','access_responsible_department_id','origin','company_id','operator_company_ref','linked_deal_active'}}
    if isinstance(value,list):return [_jsonable(v) for v in value]
    return value

def _allowed(policy,row,actor_id):
    return task_access_allowed(policy,row,actor_id)


def _expected(data,tenant,actor):
    if 'expected_tenant_id' not in data and 'expected_user_id' not in data:return
    try:
        matches=str(UUID(str(data.get('expected_tenant_id'))))==str(UUID(tenant)) and str(data.get('expected_user_id'))==str(actor)
    except (ValueError,TypeError,AttributeError):matches=False
    if not matches:raise NativeTaskAccessError('task_context_changed',409)

async def _sales_deal_proof(profile,task_id):
    from tenant_sales_task_deals import external_target
    target=await record_read_io.run(external_target,profile,task_id)
    if target is None:
        return None
    from tenant_external_dialog_route import verify
    return await verify(profile,target)


def handler(member_from_request,origin,logger):
    @with_capacity_response
    async def handle(request):
        profile = await session_io.run(member_from_request, request)
        profile=native_policy_profile(profile) if profile else None
        policy=TenantPolicy(profile or {})
        # Assignment is a row-level read/completion exception. Do not require a
        # generic read/update grant before the transactional store evaluates it.
        if not profile or profile.get('active') is False:
            return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
        linked_read=request.method=='GET' and bool({'linked_kind','linked_from'} & request.query.keys())
        if not linked_read and not scoped_access_enabled() and not any(policy.allows_action('tasks', action) for action in ('view','create','update','delete')):
            return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
        tenant=str(profile['tenant_id']); actor=int(profile['telegram_id']); task_id=request.match_info.get('id')
        if task_id:
            try:task_id=str(UUID(task_id))
            except (TypeError,ValueError):return web.json_response({'success':False,'error':'invalid_id'},status=400)
        try:
            params=flow_query(request,profile)
            if request.method=='GET':
                _expected(request.query,tenant,actor)
                if not task_id and 'customer_search' in request.query:
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise NativeTaskAccessError('task_context_changed',409)
                    from tenant_crm_native_tasks import find_task_customers
                    found=await record_read_io.run(find_task_customers,tenant,actor,request.query['customer_search'],request.query.get('task_id'))
                    return web.json_response({'success':True,**_jsonable(found)},headers={'Cache-Control':'no-store'})
                if task_id and request.query.get('linked_dialogues')=='1' and not linked_read:
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise NativeTaskAccessError('task_context_changed',409)
                    from tenant_native_task_links import task_dialogs
                    dialogs=await record_read_io.run(task_dialogs,profile,task_id)
                    return web.json_response({'success':True,'result':{'dialogs':dialogs}},headers={'Cache-Control':'no-store'})
                if task_id and request.query.get('linked_deal_stage')=='1' and not linked_read:
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise NativeTaskAccessError('task_context_changed',409)
                    from tenant_task_deal_stage import choices
                    result=await record_read_io.run(choices,profile,task_id)
                    return web.json_response({'success':True,'deal_stage':_jsonable(result)},headers={'Cache-Control':'no-store'})
                if task_id and request.query.get('sales_deals')=='1' and not linked_read:
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise NativeTaskAccessError('task_context_changed',409)
                    from tenant_sales_task_deals import choices
                    proof=await _sales_deal_proof(profile,task_id)
                    result=await record_read_io.run(choices,profile,task_id,remote=proof)
                    return web.json_response({'success':True,**result},headers={'Cache-Control':'no-store'})
                if linked_read:
                    from tenant_native_task_links import linked_tasks, read_target
                    if not {'expected_tenant_id','expected_user_id'} <= request.query.keys():
                        raise NativeTaskAccessError('task_context_changed',409)
                    source=request.query.get('linked_from')
                    kind=request.query.get('linked_kind')
                    if source and not kind:
                        ref=json.loads(source)
                        if not isinstance(ref,dict):
                            raise ValueError('invalid source')
                        thread=None
                        if ref.get('kind')=='dialog' and ref.get('provider')=='tiktok':
                            from tenant_zernio_task_origin import matches, reserved_source
                            if not matches(ref):
                                if reserved_source(profile,ref):
                                    raise TenantLinearError('task_origin_unavailable',404)
                                from tenant_tiktok_api import prove_thread
                                thread=await prove_thread(profile,ref)
                        result=await record_read_io.run(linked_tasks,profile,ref,target_id=task_id,tiktok_thread=thread)
                        return web.json_response({'success':True,'task' if task_id else 'tasks':result},
                                                 headers={'Cache-Control':'no-store'})
                    if kind and task_id and not source:
                        cursor=request.query.get('before')
                        if request.query.get('provider')=='tiktok' and kind=='dialog':
                            from tenant_tiktok_api import read_linked_task_thread
                            if cursor is not None and len(cursor)>240:raise ValueError('invalid cursor')
                            target=await read_linked_task_thread(profile,task_id,cursor)
                        else:
                            before=str(UUID(cursor)) if cursor else None
                            target=await record_read_io.run(read_target,profile,task_id,kind,before)
                        return web.json_response({'success':True,'document':target},headers={'Cache-Control':'no-store'})
                    raise ValueError('invalid linked read')
                if 'customer_create_options' in request.query:
                    keys={'customer_create_options','expected_tenant_id','expected_user_id'}
                    if task_id or set(request.query)!=keys or any(len(request.query.getall(k))!=1 for k in keys):
                        raise NativeTaskAccessError('task_context_changed',409)
                    options=await record_read_io.run(task_options,tenant,actor,policy.privileged,standalone=True,
                      customer_contact_id=request.query['customer_create_options'])
                    return web.json_response({'success':True,**_jsonable(options)},headers={'Cache-Control':'no-store','Vary':'Cookie'})
                if not scoped_access_enabled() and not policy.allows_action('tasks','view'):
                    return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
                if not task_id and request.query.get('options')=='1':
                    options=await record_read_io.run(task_options,tenant,actor,policy.privileged,
                      deal_id=request.query.get('deal_id'),task_id=request.query.get('task_id'),standalone=request.query.get('standalone')=='1')
                    return web.json_response({'success':True,**_jsonable(options)},headers={'Cache-Control':'no-store'})
                if 'expected_tenant_id' in params:
                    result=await record_read_io.run(read_flow,profile,source='native',task_id=task_id,search=request.query.get('search',''))
                    return web.json_response({'success':True,**result},headers={'Cache-Control':'no-store'})
                if task_id:
                    row=await record_read_io.run(get_task,tenant,task_id,actor_id=actor)
                    if not row:return web.json_response({'success':False,'error':'not_found'},status=404)
                    return web.json_response({'success':True,'task':_jsonable(row)},headers={'Cache-Control':'no-store'})
                rows=await record_read_io.run(list_tasks,tenant,search=request.query.get('search',''),actor_id=actor,limit=100)
                return web.json_response({'success':True,'tasks':_jsonable(rows)},headers={'Cache-Control':'no-store'})
            try:
                require_json_post(request,origin)
            except TenantLinearError as exc:
                raise TaskRequestOriginError("invalid_origin",403) from exc
            data=await request.json()
            if not isinstance(data,dict):return web.json_response({'success':False,'error':'invalid_body'},status=400)
            _expected(data,tenant,actor)
            expected_context={'expected_tenant_id','expected_user_id'} <= data.keys()
            data={key:value for key,value in data.items() if key not in {'expected_tenant_id','expected_user_id'}}
            version={}
            if 'expected_updated_at' in data:
                if not task_id or not isinstance(data['expected_updated_at'],str) or not data['expected_updated_at']:
                    return web.json_response({'success':False,'error':'invalid_task_version'},status=400)
                version={'expected_updated_at':data.pop('expected_updated_at')}
            permission_action='create' if not task_id else ('delete' if data.get('action')=='archive' else 'update')
            if (data.get('action')!='complete' or not scoped_access_enabled()) and not policy.allows_action('tasks',permission_action):
                return web.json_response({'success':False,'error':'forbidden'},status=403,headers={'Cache-Control':'no-store'})
            if not task_id and 'from_deal' in data:
                source=data['from_deal']
                retained = 'offline_revision' in data
                keys = {'from_deal','text','due_at','request_id'} | ({'offline_revision'} if retained else set())
                if (not expected_context or set(data)!=keys
                        or not isinstance(source,dict) or set(source)!={'source','id'}
                        or source['source'] not in ('native','kommo') or not isinstance(source['id'],str)
                        or not isinstance(data['request_id'],str) or not data['due_at']
                        or retained and (source['source']!='kommo' or not isinstance(data['offline_revision'],str)
                                         or not re.fullmatch('[a-f0-9]{64}',data['offline_revision']))):
                    raise ValueError('invalid task fields')
                deal_id=source['id'] if source['source']=='native' else None
                feed_deal={**source,'offline_revision':data['offline_revision']} if retained else source
                row=await asyncio.to_thread(create_task,tenant,deal_id,data['text'],0,due_at=data['due_at'],
                    created_by=actor,actor_id=actor,idempotency_key=data['request_id'],feed_deal=feed_deal)
                return web.json_response({'success':True,'task':_jsonable(row),'linked_deal':source},
                                         headers={'Cache-Control':'no-store'})
            if not task_id:
                if set(data)-{'deal_id','text','responsible_id','due_at','request_id','origin','creation_reason','priority','sales_callback','customer_contact_id'}:return web.json_response({'success':False,'error':'invalid_fields'},status=400)
                responsible=int(data.get('responsible_id') or actor)
                if not task_can_assign_others(policy) and responsible!=actor:return web.json_response({'success':False,'error':'forbidden_assignment'},status=403)
                if not policy.privileged and policy.requires_task_approval(creator_id=actor,executor_id=responsible):return web.json_response({'success':False,'error':'approval_required'},status=403)
                source=data.get('origin')
                zernio_origin=False
                if isinstance(source,dict) and source.get('provider')=='tiktok':
                    from tenant_zernio_task_origin import matches, reserved_source
                    zernio_origin=matches(source)
                    if (zernio_origin and (not expected_context or 'sales_callback' in data)
                            or not zernio_origin and reserved_source(profile,source)):
                        raise NativeTaskAccessError('task_origin_unavailable',409)
                if 'sales_callback' in data:
                    from tenant_native_task_context import normalize_origin
                    from tenant_sales_handoff import create_manual
                    exact_origin=normalize_origin(data.get('origin'),data.get('deal_id'))
                    remote=None
                    if exact_origin.get('provider') in ('tiktok','instagram'):
                        from tenant_ai_tool_source import read_remote_source
                        remote=await read_remote_source(profile,exact_origin)
                    row=await asyncio.to_thread(create_manual,profile,data,remote=remote)
                    return web.json_response({'success':True,'task':_jsonable(row)},headers={'Cache-Control':'no-store'})
                route_proof=None
                if not zernio_origin and isinstance(source,dict) and source.get('provider') in ('tiktok','instagram'):
                    from tenant_external_dialog_route import verify
                    route_proof=await verify(profile,{'provider':source['provider'],'lead_id':0,
                        'channel_id':source.get('channel_id'),'conversation_id':source.get('conversation_id')})
                row=await asyncio.to_thread(create_task,tenant,data.get('deal_id'),data.get('text'),responsible,due_at=data.get('due_at'),created_by=actor,idempotency_key=data.get('request_id'),actor_id=actor,origin=data.get('origin'),
                    creation_reason=data.get('creation_reason',''),priority=data.get('priority','normal'),route_proof=route_proof,
                    customer_contact_id=data.get('customer_contact_id'))
            else:
                if data.get('action')=='set_contact':
                    if not expected_context or not version:
                        raise NativeTaskAccessError('task_context_changed',409)
                    if set(data)!={'action','contact_id'}:
                        raise ValueError('invalid fields')
                    from tenant_crm_native_tasks import set_task_customer
                    result=await asyncio.to_thread(set_task_customer,tenant,task_id,data['contact_id'],actor_id=actor,**version)
                    return web.json_response({'success':True,**_jsonable(result)},headers={'Cache-Control':'no-store'})
                if data.get('action')=='link_sales_deal':
                    if not expected_context or not version:
                        raise NativeTaskAccessError('task_context_changed',409)
                    if set(data)!={'action','deal_id'}:
                        raise ValueError('invalid fields')
                    from tenant_sales_task_deals import link
                    proof=await _sales_deal_proof(profile,task_id)
                    result=await asyncio.to_thread(link,profile,task_id,data['deal_id'],
                                                   version['expected_updated_at'],remote=proof)
                    return web.json_response({'success':True,**result},headers={'Cache-Control':'no-store'})
                current=await record_read_io.run(get_task,tenant,task_id,actor_id=actor,operation='complete' if data.get('action')=='complete' else permission_action)
                if not current:return web.json_response({'success':False,'error':'not_found'},status=404)
                action=data.get('action')
                stage_selected='linked_deal_stage' in data
                selected_stage=data.pop('linked_deal_stage',None)
                if stage_selected and (not expected_context or not version or action not in {'update','complete'}):
                    raise NativeTaskAccessError('task_context_changed',409)

                async def write_task(fn,*args,**kwargs):
                    if stage_selected:
                        from functools import partial
                        from tenant_task_deal_stage import apply
                        return await asyncio.to_thread(apply,profile,task_id,selected_stage,partial(fn,*args,**kwargs))
                    return await asyncio.to_thread(fn,*args,**kwargs)

                if action=='archive' and data=={'action':'archive'}:
                    result=await asyncio.to_thread(archive_task,tenant,task_id,actor_id=actor,**version)
                    return web.json_response({'success':True,'archived':result})
                if action in {'complete','reopen'} and not set(data)-({'action','resolution','sales_outcome'} if action=='complete' else {'action'}):
                    result_fields={'sales_outcome':data['sales_outcome']} if 'sales_outcome' in data else {}
                    row=await write_task(set_task_state,tenant,task_id,'completed' if action=='complete' else 'open',
                        resolution=data.get('resolution'),actor_id=actor,**version,**result_fields)
                elif action=='update' and not (set(data)-{'action','text','responsible_id','due_at','priority'}):
                    responsible=int(data.get('responsible_id') or current['responsible_id'])
                    if not task_can_assign_others(policy) and not can_transfer_to_manager(policy) and (not scoped_access_enabled() or responsible!=int(current['responsible_id'])) and responsible!=actor:return web.json_response({'success':False,'error':'forbidden_assignment'},status=403)
                    row=await write_task(update_task,tenant,task_id,data.get('text',current['text']),responsible,due_at=data.get('due_at',current['due_at']),priority=data.get('priority'),actor_id=actor,**version)
                else:return web.json_response({'success':False,'error':'invalid_action'},status=400)
            return web.json_response({'success':True,'task':_jsonable(row)},headers={'Cache-Control':'no-store'})
        except NativeTaskAccessError as exc:
            return web.json_response({'success':False,'error':exc.code},status=exc.status,headers={'Cache-Control':'no-store'})
        except TaskFlowError as exc:
            return web.json_response({'success':False,'error':exc.code},status=exc.status,headers={'Cache-Control':'no-store'})
        except CRMAccessError as exc:
            return web.json_response({'success':False,'error':exc.code},status=exc.status)
        except TaskRequestOriginError:
            return web.json_response({'success':False,'error':'invalid_origin'},status=403)
        except TenantLinearError as exc:
            return web.json_response({'success':False,'error':'task_origin_unavailable'},status=exc.status)
        except (ValueError,TypeError) as exc:
            return web.json_response({'success':False,'error':str(exc)[:120]},status=400)
        except CapacityUnavailable:
            return unavailable_response()
        except Exception:
            logger.exception('Native CRM task operation failed: tenant=%s',tenant)
            return web.json_response({'success':False,'error':'task_operation_failed'},status=503,headers={'Cache-Control':'no-store'})
    return handle
