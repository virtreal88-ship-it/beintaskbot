"""Owner-only HTTP boundary for tenant workflow configuration."""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from aiohttp import web


@dataclass(frozen=True)
class WorkflowApiContext:
    member: Callable[..., dict | None]
    load_workflow: Callable[..., dict]
    save_workflow: Callable[..., dict]
    crm_request: Callable[..., object]
    role_permissions: dict
    platform_error: type[Exception]
    logger: object
    canonical_origin: str = ''


def _owner(context: WorkflowApiContext, request: web.Request) -> dict | None:
    return context.member(request, owner_only=True)


async def _object_body(request: web.Request) -> dict:
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("Workflow məlumatı düzgün deyil.")
    return data


def handlers(context: WorkflowApiContext) -> dict[str, Callable]:
    async def config(request: web.Request) -> web.Response:
        profile = _owner(context, request)
        if not profile:
            return web.json_response({"success": False, "error": "Yalnız şirkət sahibi üçün."}, status=403)
        tenant_id = str(profile["tenant_id"])
        owner_id = int(profile["telegram_id"])
        try:
            if request.method == "GET":
                workflow = await asyncio.to_thread(
                    context.load_workflow, tenant_id=tenant_id, owner_id=owner_id)
            else:
                data = await _object_body(request)
                if 'order_compensation' in data:
                    headers={'Cache-Control':'no-store'}
                    if (not context.canonical_origin
                            or request.headers.get('Origin') != context.canonical_origin
                            or request.content_type != 'application/json'):
                        return web.json_response({'success':False,'error':'Sorğunun mənbəyi düzgün deyil.'},
                                                 status=403,headers=headers)
                    toggle = data['order_compensation']
                    if (set(data) != {'order_compensation','expected_tenant_id','expected_user_id'}
                            or not isinstance(toggle,dict) or set(toggle) != {'expected','enabled'}
                            or any(type(toggle[key]) is not bool for key in toggle)
                            or toggle['expected'] is toggle['enabled']):
                        return web.json_response({'success':False,'error':'Workflow məlumatı düzgün deyil.'},
                                                 status=400,headers=headers)
                    if data['expected_tenant_id'] != tenant_id or data['expected_user_id'] != str(owner_id):
                        return web.json_response({'success':False,'error':'Kabinet dəyişib. Səhifəni yeniləyin.'},
                                                 status=409,headers=headers)
                    from tenant_workflow_store import OrderCompensationConflict, save_order_compensation
                    try:
                        result = await asyncio.to_thread(save_order_compensation, tenant_id=tenant_id,
                                                         owner_id=owner_id, **toggle)
                    except OrderCompensationConflict as error:
                        return web.json_response({'success':False,'error':str(error)},status=409,headers=headers)
                    return web.json_response({'success':True,'order_compensation':result},headers=headers)
                policies = data.get('policies')
                orders = policies.get('hot_orders') if isinstance(policies, dict) else None
                if isinstance(orders, dict) and 'compensation_enabled' in orders:
                    if (str(data.get('expected_tenant_id') or '') != tenant_id
                            or str(data.get('expected_user_id') or '') != str(owner_id)):
                        return web.json_response({'success':False,'error':'Kabinet dəyişib. Səhifəni yeniləyin.'},
                                                 status=409,headers={'Cache-Control':'no-store'})

                if 'members' in data or (isinstance(data.get('policies'), dict) and any(
                        str(key or '').strip()[:120] == 'members' for key in data['policies'])):
                    raise context.platform_error("Əməkdaş ayarlarını Şirkət → Əməkdaşlar bölməsində dəyişin.")
                workflow = await asyncio.to_thread(
                    context.save_workflow,
                    tenant_id=tenant_id,
                    owner_id=owner_id,
                    pipelines=data.get("pipelines"),
                    stages=data.get("stages"),
                    policies=data.get("policies"),
                    member_pipeline_changes=data.get("member_pipeline_changes"),
                )
            return web.json_response({"success": True, **workflow,
                                      "role_permissions": context.role_permissions})
        except context.platform_error as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400)
        except (ValueError, TypeError):
            return web.json_response({"success": False, "error": "Workflow məlumatı düzgün deyil."}, status=400)
        except Exception:
            context.logger.exception("Tenant workflow configuration failed: tenant=%s", tenant_id)
            return web.json_response({"success": False, "error": "Workflow ayarları saxlanmadı."}, status=500)

    async def catalog(request: web.Request) -> web.Response:
        profile = _owner(context, request)
        if not profile:
            return web.json_response({"success": False, "error": "Yalnız şirkət sahibi üçün."}, status=403)
        tenant_id = str(profile["tenant_id"])
        try:
            result = await context.crm_request(tenant_id, "GET", "leads/pipelines", params=None)
        except Exception:
            context.logger.warning("Tenant workflow catalog failed: tenant=%s kind=pipelines", tenant_id)
            return web.json_response({"success": True, "pipelines": [], "users": [],
                                      "warnings": ["Kommo vərəqləri yüklənmədi."]})
        pipelines = []
        for item in (result.get("_embedded") or {}).get("pipelines", []):
            pipelines.append({
                "pipeline_id": str(item["id"]),
                "name": item.get("name") or "",
                "stages": [
                    {"stage_id": str(stage["id"]), "name": stage.get("name") or "",
                     "sort_order": int(stage.get("sort") or 0)}
                    for stage in (item.get("_embedded") or {}).get("statuses", [])
                ],
            })
        # Employees are application memberships, not paid Kommo users.
        return web.json_response({"success": True, "pipelines": pipelines,
                                  "users": [], "warnings": []})

    return {"config": config, "catalog": catalog}
