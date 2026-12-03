"""Finite admission for blocking CRM operations, including after caller cancellation."""
import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from functools import partial, wraps
from threading import BoundedSemaphore

import psycopg


class CapacityUnavailable(RuntimeError):
    pass


db_scope = ContextVar('crm_db_scope', default=None)


def postgres_budget():
    scope = db_scope.get()
    if scope is None:
        return {}
    name, statement_ms = scope
    return {'application_name': name, 'connect_timeout': 3,
            'options': f'-c lock_timeout=1500 -c statement_timeout={statement_ms}'}


def unavailable_response():
    from aiohttp import web
    return web.json_response({'success': False, 'error': 'CRM müvəqqəti əlçatan deyil.'}, status=503,
                             headers={'Cache-Control': 'no-store'})


def with_capacity_response(handler):
    @wraps(handler)
    async def handle(request):
        try:
            response = await handler(request)
        except CapacityUnavailable:
            response = unavailable_response()
        except Exception as exc:
            if _unexpected_server_exception(exc):
                _observe_platform_auth(handler, request, 500, None)
            raise
        if response.status == 200 or response.status >= 500:
            _observe_platform_auth(handler, request, response.status, response)
        return response
    return handle




def _observe_platform_auth(handler, request, status, response=None):
    if getattr(handler, '__name__', '') not in {'email_login', 'me'}:
        return
    try:
        from worker_platform_auth_alerts import observe_auth_response
        observe_auth_response(handler.__name__, request, status, response)
    except Exception:
        logging.getLogger(__name__).warning("platform_auth_witness_hook_failed")


def _unexpected_server_exception(exc):
    from aiohttp import web
    if isinstance(exc, web.HTTPException):
        return exc.status >= 500
    # Malformed JSON and ordinary input conversion errors are not incidents.
    return not isinstance(exc, (ValueError, UnicodeError))


class WorkPool:
    def __init__(self, name, workers, capacity, deadline, statement_ms):
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=name)
        self.slots = BoundedSemaphore(capacity)
        self.deadline = deadline
        self.db_settings = (name, statement_ms)

    async def run(self, fn, *args, **kwargs):
        if not self.slots.acquire(blocking=False):
            raise CapacityUnavailable()
        token = db_scope.set(self.db_settings)
        try:
            work = self.executor.submit(copy_context().run, partial(fn, *args, **kwargs))
        except BaseException:
            self.slots.release()
            raise
        finally:
            db_scope.reset(token)
        work.add_done_callback(lambda _: self.slots.release())
        try:
            return await asyncio.wait_for(asyncio.wrap_future(work), self.deadline)
        except (TimeoutError, psycopg.OperationalError) as exc:
            raise CapacityUnavailable() from exc


session_io = WorkPool('crm-session', 6, 12, 8, 5000)
dialog_io = WorkPool('crm-dialog', 6, 12, 12, 9000)
dialog_access_io = WorkPool('crm-dialog-access', 3, 9, 3, 900)
dialog_revision_io = WorkPool('crm-dialog-revision', 2, 12, 4, 1500)
record_read_io = WorkPool('crm-record-read', 6, 12, 12, 9000)
legacy_access_io = WorkPool('crm-legacy-access', 4, 8, 8, 5000)
legacy_deal_io = WorkPool('crm-legacy-deal', 3, 6, 12, 6000)
avatar_auth_io = WorkPool('crm-avatar-auth', 2, 2, 4, 2000)


# The witness is process-local and deliberately independent of PostgreSQL.
# It starts only in Railway; tests inject a synthetic sender and never send.
_platform_auth_witness = None
if os.environ.get("RAILWAY_SERVICE_ID"):
    try:
        from legacy_runtime_config import (TELEGRAM_TOKEN, ADMIN_CHAT_ID,
                                           CANONICAL_WEB_ORIGIN)
        from tenant_browser_session import COOKIE_NAME
        from worker_platform_auth_alerts import PlatformAuthWitness, install_witness
        _platform_auth_witness = PlatformAuthWitness(
            token=TELEGRAM_TOKEN, recipient_id=ADMIN_CHAT_ID,
            origin=CANONICAL_WEB_ORIGIN, cookie_name=COOKIE_NAME,
            logger=logging.getLogger("platform_auth_witness"))
        install_witness(_platform_auth_witness)
        _platform_auth_witness.start()
    except Exception:
        logging.getLogger(__name__).warning("platform_auth_witness_start_failed")
