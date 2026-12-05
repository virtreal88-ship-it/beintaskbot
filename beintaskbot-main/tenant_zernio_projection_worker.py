"""Drain signed TikTok events into the read model, without sending or touching legacy."""
import asyncio
import logging
import os

from tenant_zernio_inbox import InboxError, _binding, claim, finish
from tenant_zernio_projection import ProjectionError, project_lease
from tenant_zernio_webhook import configured_receiver

log = logging.getLogger(__name__)
ENABLED = "ZERNIO_TIKTOK_PROJECTION_ENABLED"


def batch(connection, receiver, *, direct_info=False):
    # Commit claims before work. A crash releases unfinished items by lease.
    scope = receiver.scope
    with connection() as conn, conn.cursor() as cur:
        binding = _binding(cur, *scope, active=True)
        if binding["account_id"] != receiver.account_id:
            raise InboxError("binding_changed")
        jobs = claim(cur, *scope, limit=12, lease_seconds=90)
    result = {"projected":0, "requeued":0, "failed":0}
    for job in jobs:
        key = (*scope, job["event_id"], job["lease_token"])
        try:
            with connection() as conn, conn.cursor() as cur:
                if direct_info:
                    from tenant_zernio_direct_info import apply_projection,ready
                    if ready(cur):
                        project_lease(cur,*key,on_projected=lambda c,e,r:apply_projection(
                            c,receiver,e,r))
                    else:
                        # Optional schema is provisioned explicitly. Do not stop
                        # the existing signed read pilot if it is not ready yet.
                        project_lease(cur,*key)
                else:
                    project_lease(cur,*key)
            result["projected"] += 1
        except (ProjectionError, InboxError):
            # The projection transaction rolled back; never ACK a partial row.
            try:
                with connection() as conn, conn.cursor() as cur:
                    state = finish(cur, *key, success=False,
                                   delay_seconds=min(60 * 2**(job["attempts"]-1), 1800))
            except InboxError:
                # Activation or the lease moved while this worker was processing.
                continue
            result["failed" if state == "dead" else "requeued"] += 1
    return result


async def deliver(*, env=None, connection=None):
    env = os.environ if env is None else env
    if env.get(ENABLED) != "1":
        return None
    receiver = configured_receiver(env)
    if receiver is None:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection = _connect
    try:
        from tenant_zernio_direct_info import info_enabled
        return await asyncio.to_thread(batch,connection,receiver,
                                       direct_info=info_enabled(env))
    except InboxError:
        # Before activation this job intentionally does nothing.
        return None
    except Exception:
        # Provider bodies or database exceptions must never enter this log.
        log.warning("TikTok Zernio projection cycle unavailable")
        return None


def install(app, *, env=None, connection=None):
    env = os.environ if env is None else env
    if env.get(ENABLED) != "1" or configured_receiver(env) is None:
        return

    async def loop():
        while True:
            await deliver(env=env, connection=connection)
            await asyncio.sleep(5)

    async def context(_app):
        task = asyncio.create_task(loop(), name="zernio-tiktok-projection")
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app.cleanup_ctx.append(context)
