"""Private server consumer for TikTok message events and correlated replies."""
import asyncio
import hashlib
import hmac
import json
from contextlib import closing
from uuid import UUID

from aiohttp import ClientError, web

from journal import Conflict, TransportUnavailable, identifier


def transport_endpoint(journal, scope, token, runtime, scheduler, send_enabled):
    def response(data, status=200):
        return web.json_response(data, status=status, headers={"Cache-Control":"no-store"})

    def signature(generation, seq):
        value = json.dumps(["transport-v1", *scope, generation, seq], separators=(",", ":")).encode()
        return hmac.new(token.encode(), value, hashlib.sha256).hexdigest()

    def changes(cursor):
        with journal.transaction() as db:
            journal.active(db,*scope)
            generation = db.execute("SELECT generation FROM account_generations WHERE tenant=? AND account=?",scope).fetchone()[0]
            key = (*scope,generation)
            if cursor is None:
                db.execute("""INSERT OR IGNORE INTO transport_start SELECT ?,?,?,coalesce(max(seq),0)
                        FROM transport_events WHERE tenant=? AND account=? AND generation=?""",(*key,*key))
                seq = db.execute("SELECT seq FROM transport_start WHERE tenant=? AND account=? AND generation=?",key).fetchone()[0]
            else:
                number, sep, proof = cursor.partition(".")
                if not sep or not number.isascii() or not number.isdecimal() or len(number)>18:
                    raise Conflict("resync")
                seq = int(number)
                if not hmac.compare_digest(signature(generation,seq),proof):
                    raise Conflict("resync")
            rows = [dict(r) for r in db.execute("""SELECT seq,thread,kind,reference,state,receipt FROM transport_events
                    WHERE tenant=? AND account=? AND generation=? AND seq>? ORDER BY seq LIMIT 100""",(*key,seq))]
            end = rows[-1]["seq"] if rows else seq
            return {"generation":generation,"events":rows,"next_cursor":str(end)+"."+signature(generation,end)}

    async def handle(request):
        if (not hmac.compare_digest(request.headers.get("Authorization","").encode(),("Bearer "+token).encode())
                or (request.headers.get("X-Tenant-Id"),request.headers.get("X-Account-Id")) != scope
                or "X-TikTok-Operator" in request.headers):
            return response({"error":"forbidden"},403)
        q=request.query
        try:
            if len(q)!=len(set(q)):
                raise ValueError()
            if request.method=="GET":
                if q.get("changes")=="1" and set(q)<={"changes","cursor"}:
                    try:
                        return response(await asyncio.to_thread(changes,q.get("cursor")))
                    except Conflict:
                        return response({"error":"resync_required"},409)
                if set(q)=={"video","comment","generation"}:
                    with closing(journal.connection()) as db:
                        db.execute("BEGIN")
                        journal.active(db,*scope)
                        row=db.execute("""SELECT c.video,c.comment,c.author,c.author_id,c.posted,c.body FROM video_comments c
                            JOIN account_generations g USING(tenant,account,generation) WHERE tenant=? AND account=?
                            AND generation=? AND video=? AND comment=?""",(*scope,q["generation"],q["video"],q["comment"])).fetchone()
                        if not row:raise LookupError()
                        return response({"comment":dict(row)})
                if set(q)=={"request"}:
                    return response(await asyncio.to_thread(journal.command,*scope,q["request"]))
                if set(q) in ({"thread","generation"},{"thread","generation","before"}):
                    def history():
                        # Read proof, history and generation under one database snapshot.
                        with closing(journal.connection()) as db:
                            db.execute("BEGIN")
                            journal.active(db,*scope)
                            if not db.execute("""SELECT 1 FROM thread_peers JOIN account_generations USING(tenant,account)
                                WHERE tenant=? AND account=? AND thread=? AND generation=?""",
                                (*scope,identifier(q["thread"]),q["generation"])).fetchone():
                                raise LookupError()
                            before=float(q.get("before",2**63-1))
                            rows=db.execute("""SELECT m.position AS sequence,m.message,m.sender,m.outgoing,m.body,m.sent_at,
                                       x.kind AS media_kind,x.content IS NOT NULL AS media_ready
                                FROM messages m LEFT JOIN message_media x USING(tenant,account,thread,message)
                                WHERE m.tenant=? AND m.account=? AND m.thread=? AND m.position<?
                                ORDER BY position DESC LIMIT 100""",(*scope,q["thread"],before)).fetchall()
                            return {"generation":q["generation"],"messages":[dict(r) for r in reversed(rows)]}
                    return response(await asyncio.to_thread(history))
                raise ValueError()
            if q or request.content_type!="application/json":
                raise ValueError()
            data=await request.json()
            fields={"thread","request","text","generation","incoming_message_id","agent_id","policy_revision"}
            if not isinstance(data,dict) or set(data)!=fields:
                raise ValueError()
            req=str(UUID(data["request"]))
            ai={field:identifier(data[field]) for field in ("agent_id","policy_revision","generation","incoming_message_id")}
            thread=identifier(data["thread"])
            if not runtime or not send_enabled or not scheduler or runtime.state not in ("connected","sync_error"):
                raise TransportUnavailable()
            if not journal.peer(*scope,thread):
                raise LookupError()
            job=dict(tenant=scope[0],account=scope[1],request=req,thread=thread,**ai)
            if not runtime.dispatch_access or not await runtime.dispatch_access(job,phase="enqueue"):
                return response({"error":"ai_policy_unavailable"},403)
            result=await asyncio.to_thread(journal.queue,*scope,req,thread,data["text"],ai=ai)
            if result=="queued":
                scheduler.prioritize_send(scope)
            return response({"request":req,"status":result},202)
        except Conflict:
            return response({"error":"command_conflict"},409)
        except LookupError:
            return response({"error":"unavailable"},404)
        except (TransportUnavailable,ClientError,TimeoutError):
            return response({"error":"transport_unavailable"},503)
        except (ValueError,TypeError,OverflowError,AttributeError):
            return response({"error":"invalid_request"},400)
    return handle
