"""Private pilot API over the durable journal. It never accepts transport acknowledgements from CRM."""
import asyncio
import hmac
import time
from uuid import UUID

from aiohttp import web
from playwright.async_api import Error as BrowserError

from journal import Conflict, Journal, TransportUnavailable, identifier
from scheduler import Scheduler
from transport_api import transport_endpoint


def application(journal, tenant, account, token, *, test_thread=None, transport=None, send_enabled=False, runtime=None):
    scope = str(UUID(tenant)), str(UUID(account))
    if len(token) < 32 or not token.isascii():
        raise ValueError("A private gateway token is required")
    if test_thread is not None:
        identifier(test_thread)

    account_lock = asyncio.Lock()
    next_training_refresh = 0.0

    def allowed(thread, operator=None):
        if runtime and operator:
            return bool(journal.peer(*scope, thread))
        if runtime:
            return journal.peer(*scope, thread) == runtime.peer
        return test_thread is not None and thread == test_thread

    def send_block_reason():
        if runtime and runtime.state == "login_required":
            return "login_required"
        if (not send_enabled or runner is None or runner.done()
                or runtime and runtime.state not in ("connected", "sync_error")):
            return "transport_unavailable"
        return None

    async def request_handler(request):
        nonlocal next_training_refresh
        def reply(data, status=200):
            return web.json_response(data, status=status, headers={"Cache-Control": "no-store"})

        auth = request.headers.get("Authorization", "").encode()
        if not hmac.compare_digest(auth, ("Bearer " + token).encode()):
            return reply({"error": "forbidden"}, 403)
        if (request.headers.get("X-Tenant-Id"), request.headers.get("X-Account-Id")) != scope:
            return reply({"error": "scope_unavailable"}, 404)
        operator = request.headers.get("X-TikTok-Operator")
        if operator is not None and (not operator.isascii() or not operator.isdecimal() or not 0 < len(operator) <= 19):
            return reply({"error":"invalid_operator"},403)
        try:
            if operator and "comments" in request.query:
                from comments import inbox,seen,queue_reply,command_status
                q=dict(request.query)
                if request.method=="GET" and q.get("comments")=="1" and set(q)<={"comments","before"}:
                    page=await asyncio.to_thread(inbox,journal,scope,operator,q.get("before"))
                    page["sync_state"]=getattr(runtime,"comment_state","pending")
                    return reply(page)
                if request.method=="GET" and q.get("comments")=="1" and set(q)=={"comments","request"}:
                    return reply(await asyncio.to_thread(command_status,journal,scope,operator,q["request"]))
                if request.method=="POST" and request.content_type=="application/json":
                    data=await request.json()
                    if q=={"comments":"refresh"} and set(data)=={"video"} and runtime:
                        video=identifier(data["video"])
                        if not video.isascii() or not video.isdigit() or len(video)>30:raise ValueError()
                        now=time.monotonic()
                        if now<getattr(runtime,"next_video_request",0):raise Conflict("Refresh pending")
                        runtime.requested_video=video
                        runtime.next_video_request=now+20
                        runtime.comments_due=0
                        return reply({"status":"queued"},202)
                    if q=={"comments":"seen"} and set(data)=={"generation","through"}:
                        await asyncio.to_thread(seen,journal,scope,operator,data["generation"],data["through"])
                        return reply({"ok":True})
                    if q=={"comments":"reply"} and set(data)=={"generation","video","comment","text","request"}:
                        if not send_enabled or not runner or runner.done() or not runtime or runtime.state not in ("connected","sync_error"):
                            raise TransportUnavailable()
                        status=await asyncio.to_thread(queue_reply,journal,scope,operator,data)
                        if status=="queued":scheduler.prioritize_send(scope)
                        return reply({"status":status},202)
                raise ValueError()
            if operator and request.query.get("account") is not None:
                return reply({"error":"forbidden"},403)
            if operator and request.method=="GET" and len(request.query)==1 and set(request.query)=={"training_assignment"}:
                from training_window import accepted_route
                return reply(await asyncio.to_thread(accepted_route,journal,*scope,
                    identifier(request.query["training_assignment"]),operator))
            if operator and request.method=="GET" and set(request.query)=={"training_window","cutoff_us"}:
                from training_window import TrainingHistoryPending, read as read_training
                cutoff=request.query["cutoff_us"]
                if len(request.query)!=2 or not cutoff.isascii() or not cutoff.isdecimal() or len(cutoff)>17:
                    raise ValueError("Invalid training cutoff")
                thread=identifier(request.query["training_window"])
                try:
                    result=await asyncio.to_thread(read_training,journal,*scope,thread,operator,int(cutoff))
                except TrainingHistoryPending:
                    # The private reader already confirmed current staff acceptance.
                    # Consume at most the account's normal single latest-head slot.
                    # Never scrape older pages or interrupt an unrelated send/read.
                    monotonic=time.monotonic()
                    if (runtime and getattr(runtime,"state",None) in ("connected","sync_error","resuming")
                            and getattr(runtime,"requested_history",None) in (None,thread)
                            and 0<=time.time_ns()//1000-int(cutoff)<=300_000_000
                            and monotonic>=next_training_refresh):
                        runtime.requested_history=thread
                        next_training_refresh=monotonic+20
                    return reply({"error":"training_waiting_for_history"},409)
                return reply(result)
            if operator and request.method=="GET" and dict(request.query)=={"workspace":"1"}:
                return reply({"state":runtime.state if runtime else "disabled"})
            if operator and request.method=="GET" and set(request.query) in ({"known"},{"known","proof"}):
                thread = identifier(request.query["known"])
                if request.query.get("proof","1")!="1" or len(request.query)!=len(set(request.query)) or not await asyncio.to_thread(journal.knows_thread,*scope,thread):
                    raise LookupError("Unknown conversation")
                if "proof" not in request.query:
                    return reply({"thread":thread})
                return reply(await asyncio.to_thread(journal.thread_proof,*scope,thread))
            if operator and request.method=="POST" and dict(request.query)=={"read":"1"}:
                body = await request.json()
                if not isinstance(body,dict) or set(body)!={"thread","message"}:
                    raise ValueError()
                return reply(await asyncio.to_thread(journal.mark_read,*scope,body["thread"],operator,body["message"]))
            if operator and request.method=="GET" and set(request.query)=={"avatar"}:
                data=await asyncio.to_thread(journal.avatar,*scope,request.query["avatar"])
                return web.Response(body=data,content_type="image/png",headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
            if operator and request.method=="GET" and set(request.query)=={"thread","media"}:
                mime, data=await asyncio.to_thread(journal.media,*scope,request.query["thread"],request.query["media"])
                return web.Response(body=data,content_type=mime,headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
            if operator and request.method=="POST" and dict(request.query)=={"manual_phone":"1"}:
                body=await request.json()
                if not isinstance(body,dict) or set(body)!={"thread","phone","previous"}:
                    raise ValueError()
                return reply(await asyncio.to_thread(journal.set_manual_phone,*scope,body["thread"],operator,body["phone"],body["previous"]))
            if operator and request.method=="POST" and dict(request.query)=={"phone":"1"}:
                body = await request.json()
                if not isinstance(body,dict) or set(body)!={"thread"} or not runtime:
                    raise ValueError()
                known = await asyncio.to_thread(journal.dialogue_phone, *scope, body["thread"])
                if known["available"] and known["phone_origin"] != "tiktok_contact_card":
                    return reply(known)
                try:
                    card = await runtime.phone(body["thread"])
                    if card["available"]:
                        return reply({**card, "phone_origin": "tiktok_contact_card"})
                    return reply(known if known.get("reason") else card)
                except (TimeoutError, RuntimeError, BrowserError):
                    if known["available"]:
                        return reply(known)
                    return reply({"error":"contact_temporarily_unavailable"},503)
            if operator and request.method=="POST" and dict(request.query)=={"work":"1"}:
                body = await request.json()
                fields={"thread","action","revision"}
                if isinstance(body,dict) and body.get("action")=="transfer":
                    fields.add("target")
                if not isinstance(body,dict) or set(body)!=fields:
                    raise ValueError()
                return reply(await asyncio.to_thread(journal.transition,*scope,body["thread"],operator,body["action"],body["revision"],target=body.get("target")))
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
                if not isinstance(body,dict) or set(body) not in ({"thread","request","text"},{"thread","request","text","attachment"}) or ("attachment" in body and not operator):
                    raise ValueError()
                target = identifier(body["thread"])
                if not allowed(target, operator):
                    return reply({"error": "test_recipient_required"}, 403)
                blocked = send_block_reason()
                try:
                    # An already admitted UUID remains queryable during an outage. Never queue a new send offline.
                    status = await asyncio.to_thread(journal.queue, *scope, body["request"], target, body["text"],
                                                     allow_new=not blocked, operator=operator,attachment=body.get("attachment"))
                except TransportUnavailable:
                    return reply({"error": blocked or "transport_unavailable"}, 503)
                if not blocked and status == "queued":
                    scheduler.prioritize_send(scope)
                return reply({"status": status}, 202)
            query = request.query
            if len(query) != len(set(query)):
                raise ValueError()
            if set(query) == {"request"}:
                try:
                    command=await asyncio.to_thread(journal.command, *scope, query["request"], operator=operator)
                except LookupError:
                    return reply({"error":"command_not_found"},404)
                return reply(command)
            if operator and set(query) <= {"snapshot","after"} and query.get("snapshot")=="1":
                rows=await asyncio.to_thread(journal.threads,*scope,query.get("after",""),500,operator=operator,snapshot=True)
                rank=getattr(runtime,"inbox_order",{})
                blocked=send_block_reason()
                for row in rows:
                    if row["thread"] in rank:row["inbox_rank"]=rank[row["thread"]]
                    if blocked:row["can_reply"]=False
                from comments import summary
                extra={} if query.get("after") else {"comments_summary":await asyncio.to_thread(summary,journal,scope,operator),
                    "supports_upload":send_enabled and runtime is not None}
                return reply({"state":runtime.state if runtime else "disabled","send_unavailable_reason":blocked,"dialogs":rows,**extra,
                              "next":rows[-1]["thread"] if len(rows)==500 else None})
            limit = int(query.get("limit", "50"))
            if not 1 <= limit <= 100:
                raise ValueError()
            if "thread" in query and set(query) <= {"thread", "limit", "before", "after", "check_earlier", "read_scope"}:
                # By default open the latest page for a chat.
                if not await asyncio.to_thread(journal.checkpoint, *scope, query["thread"]):
                    if (runtime and runtime.state in ("connected","sync_error","resuming")
                            and await asyncio.to_thread(journal.knows_thread, *scope, query["thread"])):
                        runtime.requested_history = query["thread"]
                    return reply({"error": "history_unavailable"}, 503)
                def position(value):
                    return float(value) if "." in str(value) else int(value)
                before = position(query.get("before", 2**63 - 1)) if "after" not in query or "before" in query else None
                after = position(query["after"]) if "after" in query else None
                include_scope = bool(operator and (query.get("read_scope") == "1"
                    or request.headers.get("X-CRM-Activity-Proof")=="1"))
                if "read_scope" in query and not include_scope:
                    raise ValueError()
                rows = await asyncio.to_thread(journal.history, *scope, query["thread"], after, limit,
                                               before=before, include_scope=include_scope)
                if include_scope:
                    rows, read_proof = rows
                result = {"messages":rows}
                if include_scope:
                    result["read_proof"] = read_proof
                if operator and "before" not in query and "after" not in query:
                    result["commands"] = await asyncio.to_thread(journal.unresolved_commands, *scope, query["thread"], operator)
                if runtime and hasattr(runtime,"older_requests"):
                    target=query["thread"]
                    result["earlier_available"]=target not in runtime.older_complete
                    if "before" in query and not rows and result["earlier_available"]:
                        if "check_earlier" not in query and len(runtime.older_requests)<20:
                            runtime.older_requests.setdefault(target,None)
                        result["earlier_pending"]=target in runtime.older_requests
                if operator:
                    result["read_through"] = await asyncio.to_thread(journal.read_position,*scope,query["thread"],operator)
                    result["work"] = await asyncio.to_thread(journal.work_state, *scope, query["thread"])
                    if "before" not in query:
                        result["operator_events"] = await asyncio.to_thread(journal.work_events, *scope, query["thread"])
                    blocked=send_block_reason()
                    result["send_unavailable_reason"]=blocked
                    result["can_reply"] = bool(not blocked and journal.peer(*scope,query["thread"]) and result["work"]["state"]=="accepted"
                                               and result["work"]["operator"]==operator)
                return reply(result)
            if set(query) <= {"limit", "after"}:
                peer = (runtime.peer if runtime.state in ("connected","sync_error") else "") if runtime else None
                rows = await asyncio.to_thread(journal.threads, *scope, query.get("after", ""), limit, reply_peer=peer, operator=operator)
                order = getattr(runtime, "inbox_order", {})
                blocked=send_block_reason()
                for row in rows:
                    if operator and blocked:row["can_reply"]=False
                    if row["thread"] in order:
                        row["inbox_rank"] = order[row["thread"]]
                if not rows and not query.get("after") and not (runtime and runtime.state=="connected"):
                    return reply({"error": "list_unavailable"}, 503)
                return reply({"dialogs": rows, "worker_running": runner is not None and not runner.done()})
            raise ValueError()
        except PermissionError:
            return reply({"error":"forbidden"},403)
        except Conflict:
            return reply({"error": "command_conflict"}, 409)
        except TransportUnavailable:
            return reply({"error": "transport_unavailable"}, 503)
        except LookupError:
            return reply({"error": "unavailable"}, 404)
        except (ValueError, TypeError, AttributeError):
            return reply({"error": "invalid_request"}, 400)

    app = web.Application(client_max_size=12 * 1024 * 1024)
    runner = scheduler = None
    if transport is not None:
        async def scoped_transport(job):
            if (job["tenant"], job["account"]) != scope or (job["kind"] == "send" and not allowed(job["thread"],job.get("operator") or job.get("agent_id"))):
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
                if runtime:
                    await runtime.stop()

        app.cleanup_ctx.append(worker_lifespan)
    internal = transport_endpoint(journal,scope,token,runtime,scheduler,send_enabled)
    app.router.add_get("/v1/transport",internal)
    app.router.add_post("/v1/transport",internal)
    app.router.add_get("/v1/dialogs", request_handler)
    app.router.add_post("/v1/dialogs", request_handler)
    return app
