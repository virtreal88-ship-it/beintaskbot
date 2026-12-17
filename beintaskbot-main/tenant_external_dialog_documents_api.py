"""Same-origin backend contract for provider-attested document contexts."""
import json
from aiohttp import web
from tenant_ai_agents_api import _expected,_origin
from tenant_browser_calls_api import body
from tenant_crm_native_deal_api import _jsonable
from tenant_crm_native_access import CRMAccessError
from tenant_crm_native_tasks import NativeTaskAccessError
from tenant_linear_policy import TenantLinearError
from tenant_support_dialog_company import COMPANY_REQUIRED
from tenant_external_dialog_route import verify
from tenant_external_dialog_documents import operate
from worker_crm_capacity import session_io,with_capacity_response


def handler(member,origin,logger):
    @with_capacity_response
    async def handle(request):
        try:
            profile=await session_io.run(member,request)
            if not profile:raise TenantLinearError('forbidden',403)
            _origin(request,origin)
            if request.content_type!='application/json':raise TenantLinearError('json_required',415)
            data=json.loads(await body(request,32*1024))
            if not isinstance(data,dict):raise TenantLinearError('invalid_request',400)
            _expected(data,profile)
            if data.get('action')=='instagram_origins':
                from tenant_instagram_document_origins import origins
                return web.json_response({'success':True,'result':await origins(profile,data)},headers={'Cache-Control':'no-store'})
            allowed={'expected_tenant_id','expected_user_id','route','action','kind','id','parent_document',
                     'fields','request_id','expected_route_revision','offset','limit'}
            if set(data)-allowed:raise TenantLinearError('invalid_request_fields',400)
            if data.get('action') in ('zernio_list','zernio_create_deal','zernio_notes','zernio_comment'):
                from tenant_external_dialog_route import route_key
                route=route_key(data.get('route'))
                if route['provider']!='tiktok':
                    raise TenantLinearError('unsupported_external_provider',400)
                action={'zernio_list':'list','zernio_create_deal':'create',
                        'zernio_notes':'notes','zernio_comment':'comment'}[data['action']]
                allowed={'route','action','expected_tenant_id','expected_user_id','expected_route_revision'}
                if action=='create':
                    allowed.update(('request_id','fields'))
                elif action=='comment':
                    allowed.update(('request_id','fields'))
                if set(data)-allowed or not isinstance(data.get('expected_route_revision'),str):
                    raise TenantLinearError('invalid_document_request',400)
                zernio_origin={**route,'kind':'dialog','source_revision':data['expected_route_revision']}
                command={'action':action,'expected_route_revision':zernio_origin['source_revision']}
                if action=='create':
                    command.update(kind='deal',request_id=data.get('request_id'),fields=data.get('fields'))
                elif action=='comment':
                    command.update(request_id=data.get('request_id'),fields=data.get('fields'))
                result=await session_io.run(operate,profile,zernio_origin,command,zernio=True)
                return web.json_response({'success':True,'result':_jsonable(result)},headers={'Cache-Control':'no-store'})
            if data.get('action') in ('phone','set_phone'):
                proof=await verify(profile,data.get('route'),phone_evidence=True)
            else:
                proof=await verify(profile,data.get('route'))
            if data.get('action')=='related_channels' and proof['provider']=='instagram':
                from tenant_instagram_related_channels import channels
                if data.get('expected_route_revision')!=proof['source_revision']:
                    raise TenantLinearError('external_route_changed',409)
                result=await channels(profile,proof,data.get('id'))
            else:
                result=await session_io.run(operate,profile,proof,{k:v for k,v in data.items() if k not in {'route','expected_tenant_id','expected_user_id'}})
            return web.json_response({'success':True,'result':_jsonable(result)},headers={'Cache-Control':'no-store'})
        except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as error:
            return web.json_response({'success':False,'error':str(error),
                **({'error_code':COMPANY_REQUIRED,'code':COMPANY_REQUIRED} if str(error)==COMPANY_REQUIRED else {})},status=error.status,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError,KeyError):
            return web.json_response({'success':False,'error':'invalid_document_request'},status=400,headers={'Cache-Control':'no-store'})
        except Exception:
            logger.error('External dialogue document operation failed')
            return web.json_response({'success':False,'error':'document_service_unavailable'},status=503,headers={'Cache-Control':'no-store'})
    return handle
