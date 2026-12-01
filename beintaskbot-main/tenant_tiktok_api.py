"""Owner-only pilot access to the selected company's private TikTok gateway."""
import json
import os
from urllib.parse import urlsplit
from uuid import UUID

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from tenant_ai_agents_api import _expected, _origin
from tenant_browser_calls_api import HEADERS, body
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import session_io


def manual_pilot(profile):
    return bool(os.getenv("TIKTOK_PILOT_ENABLED") == "1" and profile and profile.get("role") == "owner"
                and os.getenv("TIKTOK_PILOT_TENANT_ID") == str(profile.get("tenant_id")))


def handler(member, origin, logger):
    async def handle(request):
        def error(code, status):
            return web.json_response({"error": code}, status=status, headers=HEADERS)

        if os.getenv("TIKTOK_PILOT_ENABLED") != "1":
            return error("unavailable", 404)
        profile = await session_io.run(member, request, owner_only=True)
        tenant = os.getenv("TIKTOK_PILOT_TENANT_ID")
        if not manual_pilot(profile):
            return error("unavailable", 404)
        try:
            _expected(request.query, profile)
            data = None
            if request.method == "POST":
                _origin(request, origin)
                if request.content_type != "application/json":
                    return error("invalid_request", 400)
                data = json.loads(await body(request, 32 * 1024))
                if not isinstance(data, dict) or (request.query.get("manual") != "1" and set(data) != {"thread", "request", "text"}):
                    return error("invalid_request", 400)
            if len(request.query) != len(set(request.query)):
                return error("invalid_request", 400)
            params = {k: v for k, v in request.query.items() if k not in {"expected_tenant_id", "expected_user_id"}}
            base = urlsplit(os.getenv("TIKTOK_GATEWAY_URL", ""))
            token = os.getenv("TIKTOK_GATEWAY_TOKEN", "")
            account = os.getenv("TIKTOK_PILOT_ACCOUNT_ID", "")
            if (not base.hostname or base.username or base.password or base.path not in ("", "/")
                    or base.fragment or base.query or not (base.scheme == "https" or
                    base.scheme == "http" and (base.hostname in {"127.0.0.1", "::1", "localhost"}
                                               or base.hostname.endswith(".railway.internal")))
                    or len(token) < 32 or not account):
                return error("gateway_unavailable", 503)
            headers = {"Authorization": "Bearer " + token, "X-Tenant-Id": tenant, "X-Account-Id": str(UUID(account))}
            if params.get("manual") == "1":
                headers["X-Owner-Id"] = str(profile["telegram_id"])
            async with ClientSession(timeout=ClientTimeout(total=6)) as client:
                async with client.request(request.method, f"{base.scheme}://{base.netloc}/v1/dialogs",
                                          params=params, json=data, headers=headers, allow_redirects=False) as result:
                    if result.status not in {200, 202, 400, 403, 404, 409, 503} or result.content_type != "application/json":
                        return error("gateway_unavailable", 503)
                    payload = bytearray()
                    async for part in result.content.iter_chunked(64 * 1024):
                        payload.extend(part)
                        if len(payload) > 4 * 1024 * 1024:
                            return error("gateway_unavailable", 503)
                    try:
                        response = json.loads(payload)
                    except (UnicodeDecodeError, ValueError):
                        return error("gateway_unavailable", 503)
                    if not isinstance(response, dict):
                        return error("gateway_unavailable", 503)
                    return web.json_response(response, status=result.status, headers=HEADERS)
        except TenantLinearError as exc:
            return error(str(exc), exc.status)
        except (ValueError, TypeError):
            return error("invalid_request", 400)
        except (ClientError, TimeoutError):
            logger.warning("tiktok_pilot_gateway_unavailable")
            return error("gateway_unavailable", 503)

    return handle
