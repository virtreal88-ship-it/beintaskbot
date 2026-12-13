"""One scoped TikTok Direct turn. No runtime mount until explicit opt-in."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
import os

from tenant_ai_agent_runtime_flags import enabled as ai_enabled
from tenant_zernio_automatic_authority import authorize
import tenant_zernio_automatic_queue as queue
from tenant_zernio_automatic_send import send_turn
from tenant_zernio_direct_work import _at
from tenant_zernio_permanent_retirement import is_permanently_retired
from tenant_zernio_staff_reply import configured_scope as staffed_scope

FLAG = "ZERNIO_TIKTOK_DIRECT_AUTOMATIC_ENABLED"
SINCE = "ZERNIO_TIKTOK_DIRECT_AUTOMATIC_AFTER"
CANARY = "ZERNIO_TIKTOK_DIRECT_AUTOMATIC_CANARY_THREAD"
ROLLOUT = "ZERNIO_TIKTOK_DIRECT_AUTOMATIC_ROLLOUT"


def clock():
    return datetime.now(timezone.utc)


def runtime(env=None):
    env=os.environ if env is None else env
    if (env.get(FLAG)!="1" or not ai_enabled("AI_AGENTS_ENABLED")
            or not ai_enabled("AI_AGENTS_AUTO_SEND_ENABLED")):
        return None
    if env.get(ROLLOUT) not in {"canary","company"}:
        return None
    if env.get(ROLLOUT)=="canary" and not env.get(CANARY):
        return None
    scope=staffed_scope(env)
    if not scope:
        return None
    try:
        since=datetime.fromisoformat(env.get(SINCE,""))
        if since.utcoffset() is None:
            return None
    except (TypeError,ValueError):
        return None
    return scope,since


def _lease(cur, scope, job, now):
    cur.execute(f"""SELECT state FROM {queue.TABLE}
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid AND account_id=%s
          AND request_id=%s::uuid AND lease_token=%s::uuid AND state='processing' AND lease_until>%s FOR UPDATE""",
        (*scope.scope,scope.account_id,job["request_id"],job["lease_token"],now))
    return cur.fetchone() is not None


def current(cur, scope, since, job, now, env):
    if runtime(env)!=(scope,since) or not _lease(cur,scope,job,now):
        return None,"scope_or_lease_changed"
    if env.get(ROLLOUT)=="canary" and job.get("conversation_id")!=env.get(CANARY):
        return None,"outside_controlled_thread"
    if not is_permanently_retired(cur,(*scope.scope,scope.account_id)):
        return None,"sender_cutover_unverified"
    return authorize(cur,scope,job,now=now,enabled_since=since)


def _human_after_reply(cur,scope,job,snapshot,reason):
    agent=snapshot["agent"]
    cur.execute("""INSERT INTO saas_ai_conversation_state AS s
          (tenant_id,provider,channel_id,conversation_id,agent_id,state,reason)
          VALUES(%s::uuid,'tiktok',%s,%s,%s::uuid,'human',%s)
          ON CONFLICT (tenant_id,provider,channel_id,conversation_id) DO UPDATE
          SET state='human',reason=excluded.reason,revision=s.revision+1,updated_at=clock_timestamp()
          WHERE s.state='active' AND (s.agent_id IS NULL OR s.agent_id=excluded.agent_id) RETURNING state""",
        (scope.tenant_id,scope.source_id,job["conversation_id"],agent["id"],
         reason))
    if not cur.fetchone():
        return None
    return {"trigger_name":snapshot.get("trigger_name"),"reason":reason}


async def process_one(*, env, transaction, model, client, now=clock):
    config=runtime(env)
    if config is None:
        return None
    scope,since=config

    def take(cur):
        if not queue.ready(cur):
            return None
        return queue.claim(cur,scope,now=now(),enabled_since=since)

    job=await transaction(take)
    if job is None:
        return None

    def finish(cur,state,reason,event=None):
        kwargs={"state":state,"reason":reason}
        if event is not None:
            kwargs["timeline_event"] = {**event,"at":now().isoformat()}
        committed=queue.finish(cur,scope,job["request_id"],job["lease_token"],**kwargs)
        if committed and state=="skipped":
            logging.getLogger(__name__).info("TikTok automatic reply skipped: %s (request %s)",reason,job["request_id"])
        return committed

    def recheck(cur,item,instant):
        return current(cur,scope,since,item,instant,env)

    try:
        snapshot,reason=await transaction(lambda cur:recheck(cur,job,now()))
        if not snapshot:
            if reason=="not_due":
                await transaction(lambda cur:queue.defer(cur,scope,job["request_id"],job["lease_token"],now()+timedelta(seconds=3)))
                return "deferred"
            await transaction(lambda cur:finish(cur,"skipped",reason))
            return "skipped"

        if snapshot.get("handoff_immediate"):
            def transfer(cur):
                active,_=recheck(cur,job,now())
                if not active or active["fingerprint"]!=snapshot["fingerprint"]:
                    return finish(cur,"skipped","conversation_changed")
                event=_human_after_reply(cur,scope,job,active,"trigger_handoff")
                return finish(cur,"skipped","trigger_handoff",event)
            await transaction(transfer)
            return "skipped"

        def admit_model(cur):
            there,_=recheck(cur,job,now())
            return there if there and there["fingerprint"]==snapshot["fingerprint"] else None

        from tenant_zernio_automatic_model import ReplyDeclined
        try:
            text=await model(scope,job,snapshot,transaction=transaction,admit_model=admit_model)
        except ReplyDeclined as exc:
            def decline(cur):
                event=None
                if snapshot.get("handoff") and str(exc) in {"model_explicit_no_reply","model_empty_reply","model_reply_rejected"}:
                    active,_=recheck(cur,job,now())
                    if active and active["fingerprint"]==snapshot["fingerprint"]:
                        event=_human_after_reply(cur,scope,job,active,"trigger_handoff_without_reply")
                return finish(cur,"skipped",str(exc),event)
            await transaction(decline)
            return "skipped"
        if not text:
            await transaction(lambda cur:finish(cur,"skipped","model_declined"))
            return "skipped"
        state,reason=await send_turn(scope,job,snapshot,text,transaction=transaction,current=recheck,client=client)
        def record(cur):
            event=None
            if snapshot["handoff"] and state in {"sent","unknown"}:
                handoff_reason="trigger_reply_sent_then_handoff" if state=="sent" else "tiktok_automatic_send_unknown"
                event=_human_after_reply(cur,scope,job,snapshot,handoff_reason)
            return finish(cur,state,reason,event)
        committed=await transaction(record)
        if committed and state=="sent" and not snapshot["handoff"]:
            from tenant_ai_repeat_contact_live import enabled as repeat_enabled
            if repeat_enabled(scope.tenant_id,env):
                from tenant_zernio_repeat_contact import enroll
                try:
                    await transaction(lambda cur:enroll(cur,scope,job,snapshot,now()))
                except Exception:
                    import logging
                    logging.getLogger(__name__).warning("TikTok repeat-contact admission unavailable")
        return state
    except Exception:
        # A model or provider may already have accepted the request. Never
        # replay on an exception even when no local receipt was committed.
        await transaction(lambda cur:finish(cur,"unknown","run_unconfirmed"))
        return "unknown"


def install(app, wake, *, env=None, connection=None):
    import logging
    from tenant_zernio_direct_fresh_guard import direct_client
    from tenant_zernio_staff_send_pilot import ScopedSession
    from tenant_zernio_automatic_model import model_turn
    from worker_crm_capacity import session_io

    env=os.environ if env is None else env
    config=runtime(env)
    if config is None:
        return
    scope,_=config
    client=direct_client(ScopedSession(),scope,env=env)
    if not client:
        return
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect
    log=logging.getLogger(__name__)

    async def transaction(callback):
        def run():
            with connection() as conn,conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='1s'")
                cur.execute("SET LOCAL statement_timeout='5s'")
                return callback(cur)
        return await session_io.run(run)

    async def model_with_context(scope,job,snapshot,**kwargs):
        return await model_turn(scope,job,snapshot,client=client,**kwargs)

    async def loop():
        while True:
            wake.clear()
            try:
                # Cap each batch, leaving time for the web/other workers.
                for _ in range(4):
                    state=await process_one(env=env,transaction=transaction,model=model_with_context,client=client)
                    if state is None:
                        break
                    if state not in {"sent","deferred"}:
                        log.info("TikTok Direct automatic turn: %s",state)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("TikTok Direct automatic cycle unavailable")
            try:
                await asyncio.wait_for(wake.wait(),4)
            except TimeoutError:
                pass

    async def history_loop():
        from tenant_zernio_automatic_history import reconcile
        while True:
            try:
                await reconcile(scope,client,transaction)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("TikTok Direct automatic history unavailable")
            await asyncio.sleep(30)

    async def repeat_loop():
        from tenant_zernio_repeat_contact import process_one as repeat
        while True:
            try:
                await repeat(env=env,scope=scope,transaction=transaction,client=client)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("TikTok repeat-contact cycle unavailable")
            await asyncio.sleep(15)

    async def context(_app):
        from tenant_ai_repeat_contact_live import enabled as repeat_enabled
        tasks=[
            asyncio.create_task(loop(),name="zernio-tiktok-direct-automatic"),
            asyncio.create_task(history_loop(),name="zernio-tiktok-automatic-history"),
        ]
        if repeat_enabled(scope.tenant_id,env):
            tasks.append(asyncio.create_task(repeat_loop(),name="zernio-tiktok-repeat-contact"))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
    app.cleanup_ctx.append(context)
