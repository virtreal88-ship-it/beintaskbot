"""HTTP boundary for tenant-scoped browser push devices."""
import asyncio
import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from aiohttp import web
from tenant_push_binding import BINDING_COOKIE, BINDING_TTL, DEVICE_COOKIE
from worker_crm_capacity import CapacityUnavailable, session_io, with_capacity_response


@dataclass(frozen=True)
class PushApiContext:
    member: Callable[..., dict | None]
    list_devices: Callable[..., list]
    register_device: Callable[..., dict]
    disable_device: Callable[..., None]
    origin: str
    max_devices: int
    public_key: str
    private_key: str
    platform_error: type[Exception]
    logger: object
    signed_session: Callable[..., dict | None] | None = None
    issue_binding: Callable[..., str | None] | None = None


def _set_binding(context, response, request, device_id):
    if context.signed_session and context.issue_binding and device_id:
        token = context.issue_binding(context.signed_session(request), device_id)
        if token:
            response.set_cookie(BINDING_COOKIE, token, max_age=BINDING_TTL,
                                httponly=True, secure=True, samesite="Lax", path="/")
    return response


def handler(context: PushApiContext) -> Callable:
    async def handle(request: web.Request) -> web.Response:
        try:
            profile = await session_io.run(context.member, request)
        except CapacityUnavailable:
            from worker_crm_capacity import unavailable_response
            return unavailable_response()
        if not profile or profile.get("active") is not True:
            return web.json_response({"success": False, "error": "İcazə yoxdur."}, status=403)
        request_origin = request.headers.get("Origin", "").rstrip("/")
        if request.method != "GET" and (
                request.content_type != "application/json" or request_origin != context.origin.rstrip("/")):
            return web.json_response(
                {"success": False, "error": "Sorğunun mənbəyi düzgün deyil."}, status=403)
        headers = {"Cache-Control": "no-store"}
        delivery_enabled = bool(context.public_key and context.private_key)
        try:
            if request.method == "GET":
                devices = await asyncio.to_thread(context.list_devices, profile)
                response = web.json_response({
                    "success": True, "devices": devices, "max_devices": context.max_devices,
                    "tenant_id": str(profile["tenant_id"]), "user_id": str(profile["telegram_id"]),
                    "public_key": context.public_key, "delivery_enabled": delivery_enabled,
                }, headers=headers)
                device_id = request.cookies.get(DEVICE_COOKIE) if context.issue_binding else None
                if device_id and any(device["device_id"] == device_id for device in devices):
                    _set_binding(context, response, request, device_id)
                return response
            data = await request.json()
            if not isinstance(data, dict):
                raise ValueError("Sorğu düzgün deyil.")
            if (data.get("expected_tenant_id", str(profile["tenant_id"])) != str(profile["tenant_id"])
                    or str(data.get("expected_user_id", profile["telegram_id"])) != str(profile["telegram_id"])):
                return web.json_response(
                    {"success": False, "error": "Kabinet dəyişib. Səhifəni yeniləyin."},
                    status=409, headers=headers)
            if data.get("action") == "subscribe":
                options = {"browser_session": context.signed_session(request)} if context.signed_session else {}
                device = await asyncio.to_thread(
                    context.register_device, profile, data.get("subscription"), data.get("label", ""), **options)
                response = web.json_response(
                    {"success": True, "device": device, "delivery_enabled": delivery_enabled}, headers=headers)
                response.set_cookie(
                    DEVICE_COOKIE, device["device_id"], max_age=BINDING_TTL,
                    httponly=True, secure=True, samesite="Lax", path="/")
                return _set_binding(context, response, request, device["device_id"])
            if data.get("action") == "unsubscribe":
                await asyncio.to_thread(context.disable_device, profile, data.get("device_id"))
                return web.json_response({"success": True}, headers=headers)
            raise ValueError("Əməliyyat düzgün deyil.")
        except (ValueError, context.platform_error) as exc:
            return web.json_response({"success": False, "error": str(exc)}, status=400, headers=headers)
        except Exception:
            # Subscription URLs and keys are private; never log request/error bodies.
            context.logger.error("Tenant push device API failed: tenant=%s", profile["tenant_id"])
            return web.json_response(
                {"success": False, "error": "Cihaz ayarları saxlanmadı."}, status=500, headers=headers)

    return handle

def browser_notice_handler(member, origin, logger, *, signed_session=None, push_binding=None, resolve_notice=None):
    """Only the first-party service worker and authenticated CRM pages resolve notices."""
    if resolve_notice is None:
        from tenant_browser_notice import resolve as resolve_notice

    @with_capacity_response
    async def handle(request):
        headers = {"Cache-Control": "no-store", "Vary": "Cookie"}
        if (request.headers.get("Origin", "").rstrip("/") != origin.rstrip("/")
                or request.content_type != "application/json"):
            return web.json_response({"notice": None}, status=403, headers=headers)
        body = bytearray()
        async for chunk in request.content.iter_chunked(1025):
            body.extend(chunk)
            if len(body) > 1024:
                return web.json_response({"notice": None}, status=413, headers=headers)
        try:
            data = json.loads(body)
            if not isinstance(data, dict) or set(data) - {"message_id", "audience", "scope", "click"}:
                raise ValueError
            if "message_id" in data:
                data["message_id"] = str(uuid.UUID(data["message_id"]))
            for key in ("scope", "audience"):
                if key in data and (not isinstance(data[key], str) or len(data[key]) > 80):
                    raise ValueError
            if "click" in data and type(data["click"]) is not bool:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return web.json_response({"notice": None}, status=400, headers=headers)

        def read_notice():
            options = {"browser_session": signed_session(request)} if signed_session else {}
            binding = push_binding(request) if push_binding and data.get("audience") and not data.get("click") else None
            if binding:
                return resolve_notice(None, binding=binding, device_id=request.cookies.get(DEVICE_COOKIE), **options, **data)
            return resolve_notice(member(request), device_id=request.cookies.get(DEVICE_COOKIE), **options, **data)

        try:
            result = await session_io.run(read_notice)
            return web.json_response(result, headers=headers)
        except CapacityUnavailable:
            raise
        except Exception:
            logger.warning("CRM browser notice lookup unavailable")
            return web.json_response({"notice": None}, status=503, headers=headers)

    return handle
