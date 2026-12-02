"""Private pilot API over the durable journal. It never accepts transport acknowledgements from CRM."""
import asyncio
import hmac
from uuid import UUID

from aiohttp import web

from journal import Conflict, Journal, TransportUnavailable, identifier
from scheduler import Scheduler


def application(journal, tenant, account, token, *, test_thread=None, transport=None, send_enabled=False, runtime=None):
    scope = str(UUID(tenant)), str(UUID(account))
    if len(token) < 32 or not token.isascii():
        raise ValueError("A private gateway token is required")
    if test_thread is not None:
        identifier(test_thread)

    account_lock = asyncio.Lock()

    def allowed(thread):
        if runtime:
            return journal.peer(*scope, thread) == runtime.peer
        return test_thread is not None and thread == test_thread

    async def request_handler(request):
        def reply(data, status=200):
            return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})

        auth = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(auth, ("Bearer " + token).encode()):
            return reply({"error": "forbidden"}, 403)
        if (request.headers.get("X-Tenant-Id"), request.headers.get("X-Account-Id")) != scope:
            return reply({"error": "scope_unavailable"}, 404)
        try:
            if (request.query.getall("account", []) == ["1"] and set(request.query) <= {"account","card"}
                    and len(request.query.getall("card", [])) <= 1):
                card = str(UUID(request.query["card"])) if "card" in request.query else None
                if request.method == "GET":
                    return reply(runtime.touch(card) if runtime else {"state":"disabled"})
                action = await request.json() if request.content_type == "application/json" else None
                if action not in ({"action":"connect"}, {"action":"disconnect"}, {"action":"close"}, {"action":"window"}):
                    raise ValueError()
                if not runtime:
                    return reply({"error":"transport_disabled"}, 503)
                async with account_lock:
                    if action["action"] == "window":
                        return reply(runtime.window_access(card))
                    if action["action"] in ("close", "connect") and not card:
                        raise ValueError("Card ID required")
                    if action["action"] == "close":
                        return reply(await runtime.close_card(card))
                    if action["action"] == "connect":
                        return reply(runtime.connect(card))
                    if runtime.card:
                        raise Conflict("Close the pairing card first")
                    if runtime.state != "disconnected":
                        # Stop new sends before cancelling a claimed command.
                        runtime.state = "disconnected"
                        try:
                            await scheduler.disconnect(*scope)
                        except LookupError:
                            pass
                        await runtime.disconnect()
                    return reply(runtime.status())
            if request.method == "POST":
                if request.content_type != "application/json" or request.query:
                    raise ValueError()
                body = await request.json()
                if not isinstance(body, dict) or set(body) != {"thread", "request", "text"}:
                    raise ValueError()
                target = identifier(body["thread"])
                if runtime and runtime.state not in ("connected","sync_error"):
                    return reply({"error":"transport_unavailable"}, 503)
                if not allowed(target):
                    return reply({"error": "test_recipient_required"}, 403)
                ready = send_enabled and runner is not None and not runner.done()
                status = await asyncio.to_thread(journal.queue, *scope, body["request"], target, body["text"],
                                                 allow_new=ready)
                if ready:
                    scheduler.wake.set()
                return reply({"status": status}, 202)
            query = request.query
            if len(query) != len(set(query)):
                raise ValueError()
            if set(query) == {"request"}:
                return reply(await asyncio.to_thread(journal.command, *scope, query["request"]))
            limit = int(query.get("limit", "50"))
            if not 1 <= limit <= 100:
                raise ValueError()
            if "thread" in query and set(query) <= {"thread", "limit", "before", "after"}:
                # By default open the latest page for a chat.
                if not await asyncio.to_thread(journal.checkpoint, *scope, query["thread"]):
                    if (runtime and runtime.state in ("connected","sync_error","resuming")
                            and await asyncio.to_thread(journal.knows_thread, *scope, query["thread"])):
                        runtime.requested_history = query["thread"]
                    return reply({"error": "history_unavailable"}, 503)
                before = int(query.get("before", 2**63 - 1)) if "after" not in query or "before" in query else None
                after = int(query["after"]) if "after" in query else None
                rows = await asyncio.to_thread(journal.history, *scope, query["thread"], after, limit, before=before)
                return reply({"messages": rows})
            if set(query) <= {"limit", "after"}:
                peer = (runtime.peer if runtime.state in ("connected","sync_error") else "") if runtime else None
                rows = await asyncio.to_thread(journal.threads, *scope, query.get("after", ""), limit, reply_peer=peer)
                order = getattr(runtime, "inbox_order", {})
                for row in rows:
                    if row["thread"] in order:
                        row["inbox_rank"] = order[row["thread"]]
                if not rows and not query.get("after") and not (runtime and runtime.state=="connected"):
                    return reply({"error": "list_unavailable"}, 503)
                return reply({"dialogs": rows, "worker_running": runner is not None and not runner.done()})
            raise ValueError()
        except Conflict:
            return reply({"error": "command_conflict"}, 409)
        except TransportUnavailable:
            return reply({"error": "transport_unavailable"}, 503)
        except LookupError:
            return reply({"error": "unavailable"}, 404)
        except (ValueError, TypeError, AttributeError):
            return reply({"error": "invalid_request"}, 400)

    app = web.Application(client_max_size=32 * 1024)
    runner = None
    if transport is not None:
        async def scoped_transport(job):
            if (job["tenant"], job["account"]) != scope or (job["kind"] == "send" and not allowed(job["thread"])):
                raise LookupError("Outside the pilot scope")
            return await transport(job)

        scheduler = Scheduler(journal, scoped_transport, scope=scope)

        async def worker_lifespan(app):
            nonlocal runner
            runner = asyncio.create_task(scheduler.run())
            try:
                await asyncio.sleep(0)
                if runner.done():
                    runner.result()
                yield
            finally:
                if runtime:
                    await runtime.stop()
                runner.cancel()
                await asyncio.gather(runner, return_exceptions=True)

        app.cleanup_ctx.append(worker_lifespan)
    app.router.add_get("/v1/dialogs", request_handler)
    app.router.add_post("/v1/dialogs", request_handler)
    return app
