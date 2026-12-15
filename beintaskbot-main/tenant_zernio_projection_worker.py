"""Drain signed TikTok events into the read model, without sending or touching legacy."""
import asyncio
import logging
import os

from tenant_zernio_inbox import InboxError, _binding, claim, finish
from tenant_zernio_projection import ProjectionError, project_lease
from tenant_zernio_webhook import configured_receiver

log = logging.getLogger(__name__)
ENABLED = "ZERNIO_TIKTOK_PROJECTION_ENABLED"


def batch(connection, receiver, *, direct_info=False, direct_work=False, direct_contact=False, automatic=None):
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
                hooks=[]
                from tenant_new_company_activity_store import enabled as focused_bell
                if focused_bell(receiver.tenant_id):
                    from tenant_new_company_bell import add_tiktok_incoming
                    hooks.append(lambda c,e,r:add_tiktok_incoming(c,receiver,e,r))
                if direct_info:
                    from tenant_zernio_direct_info import apply_projection,ready
                    if ready(cur):
                        hooks.append(lambda c,e,r:apply_projection(c,receiver,e,r))
                if direct_work:
                    from tenant_zernio_direct_work import observe,ready as work_ready
                    if work_ready(cur):
                        def observe_live(c,e,r):
                            if r.live_observation and e.kind == "message.received":
                                observed=observe(c,receiver,e.item.conversation_id,e.item.platform_message_id)
                                if observed and automatic:
                                    from tenant_zernio_automatic_queue import admit,ready as automatic_ready
                                    from tenant_zernio_automatic_worker import clock
                                    if automatic_ready(c):
                                        admit(c,receiver,e,r,enabled_since=automatic,now=clock())
                                if observed and direct_contact:
                                    from tenant_zernio_contact import materialize_observed
                                    item=e.item
                                    label=item.participant_name or ("@"+item.participant_username if item.participant_username else None)
                                    materialize_observed(c,receiver,item.conversation_id,label)
                        hooks.append(observe_live)
                def after_projection(c,e,r):
                    for hook in hooks:
                        hook(c,e,r)
                project_lease(cur,*key,on_projected=after_projection if hooks else None)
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
        from tenant_zernio_direct_work import enabled as work_enabled
        from tenant_zernio_contact import enabled as contact_enabled
        from tenant_zernio_automatic_worker import runtime as auto_runtime
        configured=auto_runtime(env)
        automatic=configured[1] if configured and configured[0]==receiver else None
        result = await asyncio.to_thread(batch,connection,receiver,
                                       direct_info=info_enabled(env),direct_work=work_enabled(env),
                                       direct_contact=contact_enabled(env),automatic=automatic)
        if result["failed"]:
            # Webhook 204 proves durable receipt, not projection. Warn once
            # per batch after committed terminal failures, with no payload,
            # route identifiers, or exception text. Quiet on normal retries.
            log.warning("TikTok Zernio projection terminal failures: %d", result["failed"])
        return result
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

    wake=asyncio.Event()
    from tenant_zernio_automatic_worker import install as install_automatic
    install_automatic(app,wake,env=env,connection=connection)

    async def loop():
        while True:
            projected=await deliver(env=env, connection=connection)
            if projected and projected["projected"]:
                wake.set()
            await asyncio.sleep(5)

    async def context(_app):
        task = asyncio.create_task(loop(), name="zernio-tiktok-projection")
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app.cleanup_ctx.append(context)
