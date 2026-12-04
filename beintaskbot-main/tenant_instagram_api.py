"""Owner connection to one configured Instagram account over Railway private networking."""
import json
import os
from uuid import UUID

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from tenant_ai_agents_api import _expected, _origin
from tenant_browser_calls_api import HEADERS, body
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import session_io


def owner_access(profile):
    tenant = os.getenv('INSTAGRAM_TENANT_ID')
    return bool(tenant and profile and profile.get('active') is True and profile.get('role') == 'owner'
                and profile.get('tenant_status', 'active') == 'active' and str(profile.get('tenant_id')) == tenant)


def handler(member, origin):
    async def account(request):
        def reply(data, status=200):
            return web.json_response(data, headers=HEADERS, status=status)
        profile = await session_io.run(member, request, owner_only=True)
        if not owner_access(profile):
            return reply({'error':'unavailable'}, 404)
        try:
            _expected(request.query, profile)
            args = {}
            if request.method == 'POST':
                _origin(request, origin)
                if request.content_type != 'application/json':
                    return reply({'error':'invalid_request'}, 415)
                data = json.loads(await body(request, 4096))
                if not isinstance(data, dict) or not (data == {'action':'disconnect'} or
                        data.get('action') == 'login' and set(data) <= {'action','username','password','code'}):
                    return reply({'error':'invalid_request'}, 400)
                args['json'] = data
            token = os.getenv('INSTAGRAM_GATEWAY_TOKEN', '')
            source = str(UUID(os.environ['INSTAGRAM_SOURCE_ID']))
            if len(token) < 32:
                return reply({'error':'gateway_unavailable'}, 503)
            headers = {'Authorization':'Bearer '+token, 'X-Tenant-Id':str(profile['tenant_id']), 'X-Source-Id':source}
            async with ClientSession(timeout=ClientTimeout(total=90)) as client:
                async with client.request(request.method, 'http://instagram-gateway.railway.internal:8080/v1/account',
                                          headers=headers, allow_redirects=False, **args) as remote:
                    if remote.status != 200:
                        status = remote.status if remote.status in {400,409,429} else 503
                        return reply({'error':'gateway_unavailable'}, status)
                    result = await remote.json()
                    return reply({'success':True, **{k:result[k] for k in ('state','username','retry_at') if k in result}})
        except TenantLinearError as exc:
            return reply({'error':str(exc)}, exc.status)
        except (ValueError, UnicodeError):
            return reply({'error':'invalid_request'}, 400)
        except (KeyError, ClientError, TimeoutError):
            return reply({'error':'gateway_unavailable'}, 503)
    return account
