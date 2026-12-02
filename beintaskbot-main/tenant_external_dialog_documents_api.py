"""Same-origin backend contract for provider-attested document contexts."""
import json
from aiohttp import web
from tenant_ai_agents_api import _expected,_origin
from tenant_browser_calls_api import body
from tenant_crm_native_deal_api import _jsonable
from tenant_crm_native_access import CRMAccessError
from tenant_linear_policy import TenantLinearError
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
            allowed={'expected_tenant_id','expected_user_id','route','action','kind','id','parent_document',
                     'fields','request_id','expected_route_revision','offset','limit'}
            if set(data)-allowed:raise TenantLinearError('invalid_request_fields',400)
            proof=await verify(profile,data.get('route'))
            result=await session_io.run(operate,profile,proof,{k:v for k,v in data.items() if k not in {'route','expected_tenant_id','expected_user_id'}})
            return web.json_response({'success':True,'result':_jsonable(result)},headers={'Cache-Control':'no-store'})
        except (TenantLinearError,CRMAccessError) as error:
            return web.json_response({'success':False,'error':str(error)},status=error.status,headers={'Cache-Control':'no-store'})
        except (ValueError,TypeError,KeyError):
            return web.json_response({'success':False,'error':'invalid_document_request'},status=400,headers={'Cache-Control':'no-store'})
        except Exception:
            logger.error('External dialogue document operation failed')
            return web.json_response({'success':False,'error':'document_service_unavailable'},status=503,headers={'Cache-Control':'no-store'})
    return handle
