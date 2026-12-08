"""Authenticated, same-origin boundary for personal task-source preferences."""
import asyncio
from dataclasses import dataclass
from collections.abc import Callable
from aiohttp import web
from tenant_task_flow import query, TaskFlowError
from tenant_crm_view_preferences import TASK_STATUSES


@dataclass(frozen=True)
class TaskViewContext:
    member: Callable
    preferences: Callable
    origin: str
    platform_error: type[Exception]
    invalid_message: str = 'Tapşırıq mənbəyi düzgün deyil.'
    failure_message: str = 'Tapşırıq görünüşü yüklənmədi və ya saxlanmadı.'
    sources: tuple[str, ...] = ('native', 'kommo', 'all')
    modes: tuple[str, ...] = ()


def handler(context: TaskViewContext):
    def response(value, status=200):
        return web.json_response(value, status=status, headers={'Cache-Control': 'no-store'})

    async def handle(request):
        if request.method not in {'GET', 'POST'}:
            return response({'success': False, 'error': 'Method not allowed'}, 405)
        profile = context.member(request)
        if not profile or profile.get('active') is not True:
            return response({'success': False, 'error': 'Platforma girişi tələb olunur.'}, 401)
        try:
            query(request, profile, required=True)
        except TaskFlowError as exc:
            return response({'success': False, 'error': exc.code}, exc.status)
        options = {'source': None}
        if request.method == 'POST':
            if request.headers.get('Origin', '').rstrip('/') != context.origin.rstrip('/'):
                return response({'success': False, 'error': 'Sorğunun mənbəyi düzgün deyil.'}, 403)
            try:
                data = await request.json()
                fields = {'source', 'mode', 'hidden_native_stages', 'pipeline', 'stage_key'} if context.modes else {'source', 'status'}
                if not isinstance(data, dict) or not data or set(data) - fields:
                    raise ValueError()
                if 'source' in data and data['source'] not in context.sources:
                    raise ValueError()
                if 'status' in data and data['status'] not in TASK_STATUSES:
                    raise ValueError()
                if 'mode' in data and data['mode'] not in context.modes:
                    raise ValueError()
                if 'hidden_native_stages' in data and not isinstance(data['hidden_native_stages'], list):
                    raise ValueError()
                if 'pipeline' in data and not isinstance(data['pipeline'], str):
                    raise ValueError()
                if 'stage_key' in data and not isinstance(data['stage_key'], str):
                    raise ValueError()
                options.update(data)
            except Exception:
                return response({'success': False, 'error': context.invalid_message}, 400)
        try:
            result = await asyncio.to_thread(context.preferences, tenant_id=str(profile['tenant_id']),
                                            actor_id=int(profile['telegram_id']), **options)
            return response({'success': True, **result})
        except context.platform_error as exc:
            return response({'success': False, 'error': str(exc)}, 400)
        except Exception:
            return response({'success': False, 'error': context.failure_message}, 503)
    return handle
