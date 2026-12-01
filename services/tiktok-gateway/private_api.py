"""Private pilot API over the durable journal. It never accepts transport acknowledgements from CRM."""
import asyncio
import hmac
import os
from pathlib import Path
from uuid import UUID

from aiohttp import web

from journal import Conflict, Journal, TransportUnavailable, identifier
from scheduler import Scheduler
from manual import ManualInbox


def application(journal, tenant, account, token, *, test_thread=None, transport=None, send_enabled=False, expected_handle=None):
    scope = str(UUID(tenant)), str(UUID(account))
    if len(token) < 32 or not token.isascii():
        raise ValueError("A private gateway token is required")
    if test_thread is not None:
        identifier(test_thread)
    manual = ManualInbox(journal, scope, expected_handle)

    async def request_handler(request):
        def reply(data, status=200):
            return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})

        auth = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(auth, ("Bearer " + token).encode()):
            return reply({"error": "forbidden"}, 403)
        if (request.headers.get("X-Tenant-Id"), request.headers.get("X-Account-Id")) != scope:
            return reply({"error": "scope_unavailable"}, 404)
        try:
            if request.query.get("manual") == "1":
                if len(request.query) != len(set(request.query)):
                    raise ValueError()
                if request.method == "POST":
                    if request.content_type != "application/json" or set(request.query)!={"manual"}:
                        raise ValueError()
                    return reply(await asyncio.to_thread(manual.write, await request.json(), request.headers.get("X-Owner-Id")))
                return reply(await asyncio.to_thread(manual.read, request.query))
            if request.method == "POST":
                if request.content_type != "application/json" or request.query:
                    raise ValueError()
                body = await request.json()
                if not isinstance(body, dict) or set(body) != {"thread", "request", "text"}:
                    raise ValueError()
                if not test_thread or body["thread"] != test_thread:
                    return reply({"error": "test_recipient_required"}, 403)
                ready = send_enabled and runner is not None and not runner.done()
                status = await asyncio.to_thread(journal.queue, *scope, body["request"], test_thread, body["text"],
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
                    return reply({"error": "history_unavailable"}, 503)
                before = int(query.get("before", 2**63 - 1)) if "after" not in query or "before" in query else None
                after = int(query["after"]) if "after" in query else None
                rows = await asyncio.to_thread(journal.history, *scope, query["thread"], after, limit, before=before)
                return reply({"messages": rows})
            if set(query) <= {"limit", "after"}:
                rows = await asyncio.to_thread(journal.threads, *scope, query.get("after", ""), limit)
                if not rows and not query.get("after"):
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
            if (job["tenant"], job["account"]) != scope or (job["kind"] == "send" and job["thread"] != test_thread):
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
                runner.cancel()
                await asyncio.gather(runner, return_exceptions=True)

        app.cleanup_ctx.append(worker_lifespan)
    app.router.add_get("/v1/dialogs", request_handler)
    app.router.add_post("/v1/dialogs", request_handler)
    return app


if __name__ == "__main__":
    # The owner starts with an empty journal. Launching this service never starts Chromium.
    path = Path(os.environ["TIKTOK_GATEWAY_JOURNAL"])
    journal = Journal(path)
    tenant, account = os.environ["TIKTOK_PILOT_TENANT_ID"], os.environ["TIKTOK_PILOT_ACCOUNT_ID"]
    journal.configure(tenant, account, 300)
    app = application(journal, tenant, account, os.environ["TIKTOK_GATEWAY_TOKEN"],
                      expected_handle=os.getenv("TIKTOK_PILOT_HANDLE"))
    web.run_app(app, host=os.getenv("TIKTOK_GATEWAY_HOST", "127.0.0.1"), port=int(os.getenv("PORT", "8080")),
                access_log=None)
