"""Authenticated board column commands with transaction-bound authorization."""
import asyncio

from aiohttp import web

from tenant_board_columns import (ColumnError, is_staff_editor_command, is_staff_layout_command,
                                  save, staff_pipeline_editor_enabled)
from tenant_crm_request_context import CRMContextError, require_expected_context
from tenant_linear_policy import TenantLinearError
from tenant_request_origin import require_json_post
from worker_crm_capacity import CapacityUnavailable, session_io, with_capacity_response


def handler(member, origin, logger):
    @with_capacity_response
    async def handle(request):
        headers = {'Cache-Control': 'no-store', 'Vary': 'Cookie'}
        try:
            require_json_post(request, origin)
            current = await session_io.run(member, request)
            if not current or current.get('active') is not True:
                raise ColumnError('column_owner_required', 403)
            if set(request.query) != {'expected_tenant_id', 'expected_user_id'}:
                raise CRMContextError('contacts_context_changed', 409)
            require_expected_context(request, current)
            command = await request.json()
            if (current.get('role') != 'owner' and not is_staff_layout_command(command)
                    and not (staff_pipeline_editor_enabled(current['tenant_id']) and is_staff_editor_command(command))):
                raise ColumnError('column_owner_required', 403)
            result = await asyncio.to_thread(save, str(current['tenant_id']), int(current['telegram_id']), command)
            return web.json_response({'success': True, 'pipeline': result}, headers=headers)
        except (ColumnError, CRMContextError) as exc:
            return web.json_response({'success': False, 'error': str(exc)}, status=exc.status, headers=headers)
        except TenantLinearError:
            return web.json_response({'success': False, 'error': 'invalid_origin'}, status=403, headers=headers)
        except ValueError:
            return web.json_response({'success': False, 'error': 'invalid_column_change'}, status=400, headers=headers)
        except CapacityUnavailable:
            raise
        except Exception:
            logger.exception('Board column update failed')
            return web.json_response({'success': False, 'error': 'column_save_unavailable'}, status=503, headers=headers)

    return handle
