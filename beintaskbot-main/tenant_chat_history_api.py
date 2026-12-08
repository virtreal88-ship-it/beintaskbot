"""Separate cache pagination API; no provider calls or external writes."""
from aiohttp import web
from worker_crm_capacity import dialog_io, session_io
from tenant_chat_history_store import page
from tenant_linear_policy import TenantLinearError
from tenant_read_session import require_read_session


def handler(member_from_request, logger):
    async def handle(request):
        headers = {'Cache-Control':'no-store'}
        attempted = False

        def observe(failed):
            try:
                from tenant_operator_api import _dialog_list_observer
                _dialog_list_observer.submit(session['tenant_id'], failed, logger, 'dialog_history')
            except Exception:
                logger.warning('CRM dialog history alert checkpoint unavailable')

        try:
            session = await session_io.run(require_read_session, request, member_from_request)
            archived = request.query.get('retained_archive')
            if archived not in (None, '1') or archived is None and 'archive_key' in request.query:
                raise ValueError('Invalid archive query')
            attempted = archived is None
            options = {'retained_archive':True, 'archive_key':request.query.get('archive_key','')} if archived else {}
            result = await dialog_io.run(page, session, request.query.get('lead_id'),
                request.query.get('cursor', ''), request.query.get('limit', '120'), **options)
            if attempted: observe(False)
            return web.json_response({'success':True, **result}, headers=headers)
        except TenantLinearError as error:
            if attempted:
                try:
                    from tenant_owner_operational_alerts import dialog_operation_failure
                    if dialog_operation_failure(error): observe(True)
                except Exception:
                    logger.warning('CRM dialog history alert checkpoint unavailable')
            return web.json_response({'success':False, 'error':str(error)}, status=error.status, headers=headers)
        except (ValueError, TypeError, KeyError):
            return web.json_response({'success':False, 'error':'Tarixçə səhifəsi düzgün deyil.'}, status=400, headers=headers)
        except Exception as error:
            if attempted:
                try:
                    from tenant_owner_operational_alerts import dialog_operation_failure
                    if dialog_operation_failure(error): observe(True)
                except Exception:
                    logger.warning('CRM dialog history alert checkpoint unavailable')
            logger.error('Tenant history page unavailable')
            return web.json_response({'success':False, 'error':'Tarixçə yüklənmədi. Yenidən yoxlayın.'}, status=503, headers=headers)
    return handle
