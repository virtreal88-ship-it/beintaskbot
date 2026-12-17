"""HTTP boundary for tenant hot-order commands and review lists."""
import asyncio
from collections.abc import Callable
from dataclasses import dataclass

from aiohttp import web


@dataclass(frozen=True)
class HotOrderApiContext:
    member: Callable[..., dict | None]
    policy: Callable[[dict], object]
    list_orders: Callable[..., dict]
    create_order: Callable[..., dict]
    change_order: Callable[..., dict]
    completion_command: Callable[..., dict]
    origin: str
    hot_order_error: type[Exception]
    logger: object


def handler(context: HotOrderApiContext) -> Callable:
    async def handle(request: web.Request) -> web.Response:
        headers = {"Cache-Control": "no-store"}
        try:
            profile = context.member(request)
            if not profile:
                return web.json_response(
                    {"success": False, "error": "İcazə yoxdur."}, status=403, headers=headers)
            policy = context.policy(profile)
            if request.method == "GET":
                if not policy.allows("hot_orders"):
                    raise context.hot_order_error("İcazə yoxdur.", 403)
                query = request.rel_url.query
                if query.get("relation") or any(key in query for key in ("order_id","status","mine","expected_tenant_id","expected_user_id")):
                    if (query.get("expected_tenant_id") != str(profile["tenant_id"])
                            or query.get("expected_user_id") != str(profile["telegram_id"])):
                        raise context.hot_order_error("Kabinet dəyişib. Səhifəni yeniləyin.",409)
                if query.get("relation"):
                    if query["relation"] in {"erp_catalog","erp_product","erp_stocks","erp_partners","erp_order"}:
                        import tenant_hot_order_erp as erp
                        if query["relation"]=="erp_order":
                            result={"erp_order":await asyncio.to_thread(erp.detail,profile,query.get("order_id"))}
                        else:
                            result=await erp.catalog(profile,query)
                        return web.json_response({"success":True,**result},headers=headers)
                    if query["relation"] == "compensation":
                        from tenant_hot_order_compensation import access
                        if set(query) != {'relation','order_id','expected_tenant_id','expected_user_id'}:
                            raise context.hot_order_error("Sorğu düzgün deyil.",400)
                        return web.json_response({"success":True,"compensation":await asyncio.to_thread(access,profile,query["order_id"])},headers=headers)
                    if query["relation"] == "preferences":
                        from tenant_hot_orders import list_preferences
                        if set(query) != {'relation','expected_tenant_id','expected_user_id'}:
                            raise context.hot_order_error("Sifariş filtri düzgün deyil.")
                        result = await asyncio.to_thread(list_preferences, profile)
                        return web.json_response({"success":True,"preferences":result},headers=headers)
                    if query["relation"] == "installation_assignees":
                        from tenant_hot_order_card import installation_assignees
                        if set(query) != {'relation','order_id','expected_tenant_id','expected_user_id'}:
                            raise context.hot_order_error("Sorğu düzgün deyil.")
                        rows = await asyncio.to_thread(installation_assignees,profile,query.get("order_id"))
                        return web.json_response({"success":True,"assignees":rows},headers=headers)
                    if query["relation"] == "assignees":
                        from tenant_hot_order_card import assignees
                        rows = await asyncio.to_thread(assignees,profile,query.get("order_id"))
                        return web.json_response({"success":True,"assignees":rows},headers=headers)
                    if query["relation"] == "detail":
                        from tenant_hot_order_card import detail
                        result = await asyncio.to_thread(detail, profile, query.get("order_id"))
                        return web.json_response({"success": True, **result}, headers=headers)
                    if query["relation"] == "kommo_history":
                        from tenant_hot_order_card import kommo_history
                        result = await asyncio.to_thread(kommo_history, profile, query)
                        return web.json_response({"success": True, **result}, headers=headers)
                    if query["relation"] == "customer_dialogs":
                        from tenant_hot_order_card import customer_dialogs
                        rows = await asyncio.to_thread(customer_dialogs, profile, query.get("order_id"))
                        return web.json_response({"success": True, "dialogs": rows}, headers=headers)
                    from tenant_order_deal_links import read_relation
                    result = await asyncio.to_thread(read_relation, profile, query)
                    return web.json_response({"success": True, **result}, headers=headers)
                filters = {"approvals_only": True} if request.rel_url.query.get("approvals") == "1" else {}
                if "order_id" in query:
                    filters["order_id"] = query["order_id"]
                if "status" in query:
                    filters["status"] = query["status"]
                if "mine" in query:
                    if query["mine"] not in ("0","1"):
                        raise context.hot_order_error("Sifariş filtri düzgün deyil.")
                    filters["mine"] = query["mine"] == "1"
                result = await asyncio.to_thread(
                    context.list_orders, profile,
                    limit=int(request.rel_url.query.get("limit", "50")),
                    offset=int(request.rel_url.query.get("offset", "0")), **filters)
                return web.json_response({"success": True, **result}, headers=headers)
            request_origin = request.headers.get("Origin", "").rstrip("/")
            if request.content_type != "application/json" or request_origin != context.origin.rstrip("/"):
                return web.json_response(
                    {"success": False, "error": "Sorğunun mənbəyi düzgün deyil."},
                    status=403, headers=headers)
            data = await request.json()
            if not isinstance(data, dict):
                raise context.hot_order_error("Sorğu düzgün deyil.")
            if (str(data.get("expected_tenant_id") or "") != str(profile["tenant_id"])
                    or str(data.get("expected_user_id") or "") != str(profile["telegram_id"])):
                return web.json_response(
                    {"success": False, "error": "Kabinet dəyişib. Səhifəni yeniləyin."},
                    status=409, headers=headers)
            action = data.get("action")
            if action == "save_preferences":
                from tenant_hot_orders import list_preferences
                if request.method != "POST":
                    raise context.hot_order_error("Sorğu metodu düzgün deyil.",405)
                prefs = {key:value for key,value in data.items() if key not in {
                    "action","expected_tenant_id","expected_user_id"}}
                result = await asyncio.to_thread(list_preferences, profile, prefs)
                return web.json_response({"success":True,"preferences":result},headers=headers)
            if action in ("save_erp_lines","export_erp_draft","reopen") and request.method != "POST":
                raise context.hot_order_error("Sorğu metodu düzgün deyil.",405)
            required = {"create": "create", "delete": "delete"}.get(action, "update") if isinstance(action, str) else "update"
            if not policy.allows_action("hot_orders", required):
                raise context.hot_order_error("İcazə yoxdur.", 403)
            if action == "save_compensation":
                from tenant_hot_order_compensation import access
                if request.method!="POST" or set(data)!={'action','order_id','expected_tenant_id','expected_user_id','expected_revision','entries'}:
                    raise context.hot_order_error("Sorğu düzgün deyil.",400)
                return web.json_response({"success":True,"compensation":await asyncio.to_thread(access,profile,data["order_id"],data)},headers=headers)
            if action == "create":
                order = await asyncio.to_thread(context.create_order, profile, data)
            elif action=="save_erp_lines":
                from tenant_hot_order_erp import save
                order=await asyncio.to_thread(save,profile,data)
            elif action=="export_erp_draft":
                from tenant_hot_order_erp import export
                order=await export(profile,data)
            elif action == "link_deal":
                from tenant_order_deal_links import link_order
                order = await asyncio.to_thread(link_order, profile, data)
            elif action == "update":
                from tenant_hot_order_card import update
                order = await asyncio.to_thread(update, profile, data)
            elif action == "reopen":
                from tenant_hot_orders import reopen_order
                if set(data) != {"action","order_id","expected_updated_at","expected_tenant_id","expected_user_id"}:
                    raise context.hot_order_error("Sorğu düzgün deyil.")
                order = await asyncio.to_thread(reopen_order, profile, data)
            elif action in {"claim", "release", "cancel", "delete"}:
                order = await asyncio.to_thread(
                    context.change_order, profile, order_id=data.get("order_id"), action=action)
            elif action in {"complete", "approve", "reject"}:
                order = await asyncio.to_thread(context.completion_command, profile, data)
            else:
                raise context.hot_order_error("Əməliyyat düzgün deyil.")
            return web.json_response({"success": True, "order": order}, headers=headers)
        except context.hot_order_error as exc:
            return web.json_response(
                {"success": False, "error": str(exc), **({"code":exc.code} if getattr(exc,"code",None) else {})},
                status=getattr(exc, "status", 400), headers=headers)
        except ValueError:
            return web.json_response(
                {"success": False, "error": "Sorğu düzgün deyil."}, status=400, headers=headers)
        except Exception:
            context.logger.error("Tenant hot-order API failed")
            return web.json_response(
                {"success": False, "error": "Sifariş əməliyyatı tamamlanmadı."},
                status=503, headers=headers)

    return handle
