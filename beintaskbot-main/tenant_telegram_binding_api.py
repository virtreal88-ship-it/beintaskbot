"""Browser endpoint for a self-service, one-time Telegram binding."""
import asyncio
from dataclasses import dataclass
from collections.abc import Awaitable, Callable
from aiohttp import web
from tenant_telegram_binding import valid_bot_username


@dataclass(frozen=True)
class TelegramBindingContext:
    member: Callable[..., dict | None]
    request_binding: Callable[..., dict]
    binding_status: Callable[..., dict]
    origin: str
    bot_username: Callable[[], Awaitable[str]]
    platform_error: type[Exception]


def handler(context: TelegramBindingContext):
    async def handle(request: web.Request) -> web.Response:
        profile = context.member(request)
        if not profile:
            return web.json_response({'success': False, 'error': 'Platforma girişi tələb olunur.'}, status=401)
        try:
            if request.method == 'GET':
                result = await asyncio.to_thread(context.binding_status, tenant_id=str(profile['tenant_id']), actor_id=int(profile['telegram_id']))
            elif request.method == 'POST':
                if request.headers.get('Origin', '').rstrip('/') != context.origin.rstrip('/'):
                    return web.json_response({'success': False, 'error': 'Sorğunun mənbəyi düzgün deyil.'}, status=403)
                username = valid_bot_username(await context.bot_username())
                if not username:
                    return web.json_response({'success':False, 'error':'telegram_bot_unavailable'},status=503,
                                             headers={'Cache-Control':'no-store'})
                result = await asyncio.to_thread(context.request_binding, tenant_id=str(profile['tenant_id']), actor_id=int(profile['telegram_id']), bot_username=username)
            else:
                return web.json_response({'success':False,'error':'method_not_allowed'},status=405,headers={'Allow':'GET, POST'})
            return web.json_response({'success': True, **result}, headers={'Cache-Control': 'no-store'})
        except context.platform_error as exc:
            return web.json_response({'success': False, 'error': str(exc)}, status=400)
    return handle
