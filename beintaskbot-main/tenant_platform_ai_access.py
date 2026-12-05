"""Private provider management and tenant-safe AI entitlements."""
import asyncio
import os

from aiohttp import web
from tenant_linear_policy import TenantLinearError,identifier


def provider_admin(profile):
    """Platform grant is independent of the current workspace role."""
    if not isinstance(profile,dict) or profile.get('active') is False:
        return False
    actor=profile.get('telegram_id')
    if not actor:
        return False
    value=str(actor)
    canonical={item.strip() for item in os.environ.get('AI_PLATFORM_PROVIDER_ADMIN_IDS','').split(',')
               if item.strip().isdigit()}
    return value.isdigit() and value in canonical


def private_handler(member, handler):
    """Check a verified browser session before processing the request body or calling providers."""
    async def handle(request):
        if not provider_admin(member(request)):
            return web.json_response({'success':False,'error':'platform_provider_admin_required'},
                status=403,headers={'Cache-Control':'no-store','Vary':'Cookie'})
        return await handler(request)
    return handle


def entitlements(profile):
    """Return only tenant budget and bounded model readiness, never connection state or credentials."""
    from tenant_policy import TenantPolicy
    from tenant_platform import _connect
    from tenant_ai_spend_budget import company_limit_status,ensure_schema,limit_microusd,monthly_breakdown,monthly_limit_enabled,price,standard_response_fallback
    from tenant_ai_agent_key_policy import platform_service_ready,platform_model_choices
    from tenant_ai_agent_models import legacy
    from tenant_ai_video_model import MODELS,tariff_status
    if not profile or profile.get('active') is False:
        raise TenantLinearError('forbidden',403)
    policy=TenantPolicy(profile)
    if not (policy.privileged or policy.allows('chat_ai') or policy.allows('ai_agents')):
        raise TenantLinearError('forbidden',403)
    tenant=identifier(profile.get('tenant_id'))
    cap=limit_microusd(tenant)
    with _connect() as conn:
        if cap:
            ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("""SELECT metadata->>'photo_model' AS model
              FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider='chat_ai'""",(tenant,))
            photo=(cur.fetchone() or {}).get('model') or ''
            spending=company_limit_status(cur,tenant) if cap else None
            if spending is not None:
                spending={**spending,'window':'monthly_utc' if monthly_limit_enabled(tenant) else 'legacy'}
            spend_breakdown=monthly_breakdown(cur,tenant) if cap else None
    available=bool(platform_service_ready() and cap and spending)
    models=[{'id':opt['id'],'label':opt['label']} for opt in platform_model_choices()
            if opt['id'] and not legacy(opt['id']) and (price(opt['id']) or standard_response_fallback(opt['id']))] if available else []
    return {'service_available':bool(available and models),'models':models,'company_spend_limit':spending,
            'spend_by_model':spend_breakdown,'photo_model':photo,'video_model_tariffs':{model:tariff_status(model,tenant) for model in MODELS}}


def entitlement_handler(member,logger):
    async def handle(request):
        headers={'Cache-Control':'no-store','Vary':'Cookie'}
        try:
            profile=member(request)
            expected={'expected_tenant_id':'tenant_id','expected_user_id':'telegram_id'}
            if set(expected)&request.query.keys() and any(
                    str(request.query.get(key) or '')!=str((profile or {}).get(value) or '')
                    for key,value in expected.items()):
                raise TenantLinearError('ai_entitlement_context_changed',409)
            return web.json_response({'success':True,**await asyncio.to_thread(entitlements,profile)},headers=headers)
        except TenantLinearError as exc:
            return web.json_response({'success':False,'error':str(exc)},status=exc.status,headers=headers)
        except Exception:
            logger.warning('Tenant AI entitlement read unavailable')
            return web.json_response({'success':False,'error':'ai_entitlements_unavailable'},status=503,headers=headers)
    return handle


def platform_catalog(profile, *, check_realtime=None):
    """Platform admin only: reconcile served API model IDs with the explicit policy."""
    from tenant_ai_agent_key_policy import platform_model,platform_model_choices,platform_service_ready,platform_token_limit
    from tenant_chat_ai_provider import ChatAIProviderError,REALTIME_METADATA_MODELS,list_models,check_realtime_model
    if not provider_admin(profile):
        raise TenantLinearError('platform_provider_admin_required',403)
    result={'provider':'OpenAI','credential_source':'platform','configured_models':platform_model_choices(),
            'model_ids':[],'default_model':platform_model(),
            'tenant_token_cap':platform_token_limit(identifier(profile['tenant_id'])),
            'generation_access_verified':False}
    if not platform_service_ready():
        return {**result,'status':'unavailable','reason_code':'platform_connection_unavailable'}
    key=os.environ['OPENAI_API_KEY']
    try:
        result.update(status='listed',model_ids=list_models(key))
    except ChatAIProviderError as error:
        category=error.category if error.category in {'invalid_credentials','project_access','billing_or_quota',
            'model_access','rate_limit','request_rejected'} else 'unknown'
        return {**result,'status':'unavailable','reason_code':'provider_'+category}
    except Exception:
        return {**result,'status':'unavailable','reason_code':'model_list_unavailable'}
    if check_realtime in REALTIME_METADATA_MODELS:
        try:
            result['realtime_model_check']=check_realtime_model(key,check_realtime)
        except Exception:
            result['realtime_model_check']={'model':check_realtime,'available':None,
                'generation_access_verified':False,'error':'Не удалось выполнить проверку модели.'}
    return result


def catalog_handler(member,logger):
    async def handle(request):
        headers={'Cache-Control':'no-store','Vary':'Cookie'}
        try:
            return web.json_response({'success':True,**await asyncio.to_thread(platform_catalog,member(request))},headers=headers)
        except TenantLinearError as exc:
            return web.json_response({'success':False,'error':str(exc)},status=exc.status,headers=headers)
        except Exception:
            logger.warning('Platform provider model metadata unavailable')
            return web.json_response({'success':False,'error':'platform_provider_catalog_unavailable'},status=503,headers=headers)
    return handle
