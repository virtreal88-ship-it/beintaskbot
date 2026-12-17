"""Exact, manual TikTok text replies for the opted-in source.

Separate from the one-shot canary. Disabled until the production canary and
the source's durable single-sender fence have been validated.
"""
import asyncio
from hashlib import sha256
from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_client import APIError, ProtocolError
from tenant_zernio_direct_fresh_guard import _latest, direct_client, read_pilot_identity
from tenant_zernio_direct_send_api import FIELDS, HEADERS, submit
from tenant_zernio_direct_work import _at, enabled as work_feature
from tenant_zernio_direct_work_api import _object
from tenant_zernio_dispatch import CurrentSendAccess, _send_arguments
from tenant_zernio_staff_access import principal, reply_claim, work_enabled
from tenant_zernio_staff_send_pilot import ScopedSession, read_retirement
from tenant_zernio_permanent_retirement import is_permanently_retired
from tenant_zernio_webhook import configured_receiver
import tenant_zernio_outbox as outbox
from worker_crm_capacity import session_io, with_capacity_response


FLAG = "ZERNIO_TIKTOK_STAFF_REPLY_ENABLED"
OWNER_FLAG = "ZERNIO_TIKTOK_OWNER_REPLY_ENABLED"
IMAGE_FLAG = "ZERNIO_TIKTOK_STAFF_REPLY_IMAGE_ENABLED"
MAX_IMAGE = 3_000_000
_IMAGE_TYPES = {"image/jpeg":b"\xff\xd8\xff","image/png":b"\x89PNG\r\n\x1a\n"}
ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/reply"


class _StaleBeforeAdmission(Exception):
    """An authorized browser used an older work revision; nothing was queued."""


def configured_scope(env):
    if (env.get(FLAG)!="1" or env.get("TIKTOK_PILOT_ENABLED") not in (None,"0")
            or not work_enabled(env) or not work_feature(env)):
        return None
    return configured_receiver(env)


def _available(cur, scope, env):
    # Legacy must never be enabled alongside either Zernio cutover path.
    legacy_setting=env.get("TIKTOK_PILOT_ENABLED")
    if legacy_setting not in (None,"0"):
        return False
    exact=(*scope.scope, scope.account_id)
    if is_permanently_retired(cur,exact):
        return True
    # Without durable proof, only the previous explicit-off, time-limited
    # operational receipt may authorize the rollout; unset is not proof.
    if legacy_setting!="0":
        return False
    # Probe existence only on this opt-in path; no migration from a request.
    cur.execute("""SELECT to_regclass('saas_zernio_tiktok_staff_retirement') IS NOT NULL
                 AND to_regclass('saas_zernio_tiktok_send_fences') IS NOT NULL AS ready""")
    if not cur.fetchone()["ready"]:
        return False
    proof=read_retirement(cur,exact)
    now=datetime.now(timezone.utc)
    # Temporary rollout: after a change of Worker deployment, or after a
    # day without verifying the separate retired sandbox, deny new messages.
    try:
        deployment=outbox._uuid(env.get("RAILWAY_DEPLOYMENT_ID"))
    except ValueError:
        return False
    return bool(proof and proof.deployment_id==deployment
                and now-timedelta(days=1)<=proof.checked_at<=now
                and proof.retired is True and proof.drained is True and proof.revoked is True)


def _claim(cur, profile, scope, thread, source_revision, work_revision, *, allow_owner=False):
    subject=principal(cur,profile,scope.source_id,scope.account_id,scope.incarnation,receiver=scope)
    if subject.owner and not allow_owner:
        raise TenantLinearError("dialog_unavailable",404)
    work=reply_claim(cur,subject,thread,expected_revision=source_revision,expected_work_revision=work_revision)
    observed=_latest(cur,scope,thread)
    if not observed or observed["platform_message_id"]!=work["last_inbound_id"]:
        raise TenantLinearError("dialog_unavailable",404)
    inbound=_at(observed["sent_at"])
    now=datetime.now(timezone.utc)
    if inbound!=_at(work["last_inbound_at"]) or not now-timedelta(hours=48)+timedelta(seconds=13)<inbound<=now:
        raise TenantLinearError("reply_window_unavailable",409)
    return subject,observed,inbound


def _remaining_local(cur, scope, cmd, inbound):
    # Unknown or in-flight previous network result cannot be ignored by even
    # a new browser session or a different client request UUID.
    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_outbox WHERE tenant_id=%s::uuid AND source_id=%s::uuid
        AND incarnation=%s::uuid AND account_id=%s AND conversation_id=%s
        AND request_id<>%s::uuid AND state IN ('queued','leased','dispatching','unknown') LIMIT 1""",
        (*scope.scope,scope.account_id,cmd.conversation,cmd.request_id))
    if cur.fetchone():
        return False
    cur.execute("""SELECT DISTINCT provider_id FROM (
        SELECT platform_message_id AS provider_id FROM saas_zernio_tiktok_messages
          WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND conversation_id=%s
            AND direction='outgoing' AND sent_at>=%s
        UNION ALL
        SELECT provider_message_id FROM saas_zernio_tiktok_outbox
          WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
            AND account_id=%s AND conversation_id=%s AND provider_message_id IS NOT NULL
            AND state='accepted' AND created_at>=%s
        ) known LIMIT 10""",
        (*scope.scope[:2],scope.account_id,cmd.conversation,inbound,
         *scope.scope,scope.account_id,cmd.conversation,inbound))
    return len(cur.fetchall())<10


def can_reopen(cur,subject,scope,thread,row,env):
    if (configured_scope(env)!=scope or subject.owner and env.get(OWNER_FLAG)!="1" or row["state"]!="closed"
            or row["operator_id"]!=subject.actor or not _available(cur,scope,env)):
        return False
    observed=_latest(cur,scope,thread)
    now=datetime.now(timezone.utc)
    return bool(observed and observed["platform_message_id"]==row["last_inbound_id"]
                and now-timedelta(hours=48)+timedelta(seconds=13)<_at(observed["sent_at"])<=now)


def offer(cur, profile, scope, page, env):
    work=page.get("work")
    if (configured_scope(env)!=scope or not work or work.get("state")!="accepted"
            or profile.get("role")=="owner" and env.get(OWNER_FLAG)!="1" or not direct_client(None,scope,env=env)
            or not _available(cur,scope,env)):
        return None
    try:
        _claim(cur,profile,scope,page["thread"],page["journal_source_revision"],work["revision"],
               allow_owner=env.get(OWNER_FLAG)=="1")
    except TenantLinearError:
        return None
    return {"version":1,"work_revision":work["revision"], **({"image":True} if env.get(IMAGE_FLAG)=="1" else {})}


def route(*,member,canonical_origin,connection,env=None,session=None,native_command=None,native_media_reader=None):
    # Only the dedicated bearer adapter supplies an already validated command.
    # The PWA mount never passes this argument; Origin + browser checks stay unchanged.
    env=os.environ if env is None else env
    scope=configured_scope(env)
    if not canonical_origin or scope is None:
        return None
    client=direct_client(ScopedSession() if session is None else session,scope,env=env)
    if not client:
        return None

    uploads=asyncio.Semaphore(4)

    def response(status,**body):
        return web.json_response(body,status=status,headers=HEADERS)

    async def transaction(fn):
        def run():
            with connection() as conn, conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='1s'")
                cur.execute("SET LOCAL statement_timeout='5s'")
                return fn(cur)
        return await session_io.run(run)

    @with_capacity_response
    async def handler(request):
        if request.method!="POST":
            return response(405,error="method_not_allowed")
        if native_command is None:
            if (request.headers.get("Origin","").rstrip("/")!=canonical_origin.rstrip("/")
                    or request.headers.get("Sec-Fetch-Site")=="cross-site"):
                return response(403,error="unavailable")
            multipart=request.content_type=="multipart/form-data" and env.get(IMAGE_FLAG)=="1"
            if not (multipart or request.content_type=="application/json") or request.query_string:
                return response(400,error="invalid_request")
        else:
            multipart=native_media_reader is not None
            if multipart and env.get(IMAGE_FLAG)!="1":
                return response(404,error="unavailable")
        try:
            if native_command is None:
                profile=await session_io.run(member,request,owner_only=False)
                if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=scope.tenant_id:
                    return response(404,error="unavailable")
                reader=None
                if multipart:
                    if request.content_length is not None and request.content_length>MAX_IMAGE+8192:
                        return response(413,error="invalid_request")
                    if uploads.locked():
                        return response(503,error="unavailable")
                    async with asyncio.timeout(8):
                        reader=await request.multipart()
                        data=await reader.next()
                        if data is None or getattr(data,"name",None)!="intent" or data.filename is not None:
                            return response(400,error="invalid_request")
                        buf=await data.read_chunk(4096)
                        if len(buf)>2048 or not data.at_eof():
                            return response(400,error="invalid_request")
                else:
                    buf=bytearray()
                    async for chunk in request.content.iter_chunked(1024):
                        buf.extend(chunk)
                        if len(buf)>32768:
                            return response(400,error="invalid_request")
                body=json.loads(buf,object_pairs_hook=_object)
                native_guard=None
            else:
                profile,body,native_guard=native_command
                reader=native_media_reader
                if str(profile.get("tenant_id"))!=scope.tenant_id:
                    return response(404,error="unavailable")
            if type(body) is not dict or body.keys()!=(FIELDS-{"text"} if multipart else FIELDS):
                return response(400,error="invalid_request")
            _expected(body,profile)
            if body["channel_id"]!=scope.source_id:
                return response(404,error="unavailable")
            thread=outbox._id(body["thread"])
            rev=outbox._positive(body["expected_work_revision"])
            request_id=outbox._uuid(body["request_id"])
            text=None if multipart else outbox._body(body["text"],None)["text"]
            source_revision=body["expected_source_revision"]
            def check(cur):
                if native_guard is not None:
                    native_guard(cur,scope)
                if not _available(cur,scope,env):
                    raise TenantLinearError("dialog_unavailable",404)
                return _claim(cur,profile,scope,thread,source_revision,rev,allow_owner=env.get(OWNER_FLAG)=="1")
            def before_admission(cur):
                try:
                    claimed=check(cur)
                    from tenant_zernio_review_state import freeze
                    freeze(cur,scope,thread,env)
                    return claimed
                except TenantLinearError as error:
                    if error.status!=409 or str(error)!="work_revision_changed":
                        raise
                    # The authorized work row is already locked by reply_claim.
                    # A future revision or any reuse of a durable UUID stays
                    # unconfirmed; only an older, never-admitted request is safe.
                    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_direct_work w
                      WHERE w.tenant_id=%s AND w.source_id=%s AND w.account_id=%s
                        AND w.incarnation=%s AND w.conversation_id=%s AND w.revision>%s
                        AND NOT EXISTS(SELECT 1 FROM saas_zernio_tiktok_outbox o
                          WHERE o.tenant_id=w.tenant_id AND o.source_id=w.source_id AND o.request_id=%s::uuid)""",
                      (*scope.scope[:2],scope.account_id,scope.incarnation,thread,rev,request_id))
                    if cur.fetchone():
                        raise _StaleBeforeAdmission() from error
                    raise
            subject,_,_=await transaction(before_admission)
            actor=subject.actor
            raw_image=image_meta=None
            if multipart:
                if uploads.locked():
                    return response(200,state="not_sent",request_id=request_id)
                async with uploads,asyncio.timeout(15):
                    file=await reader.next()
                    if file is None or getattr(file,"name",None)!="file" or not file.filename:
                        return response(400,error="invalid_request")
                    mime=file.headers.get("Content-Type")
                    if mime not in _IMAGE_TYPES or file.headers.get("Content-Transfer-Encoding"):
                        return response(400,error="invalid_request")
                    binary=bytearray()
                    while block:=await file.read_chunk(65536):
                        binary.extend(block)
                        if len(binary)>MAX_IMAGE:
                            return response(413,error="invalid_request")
                    if not binary.startswith(_IMAGE_TYPES[mime]) or await reader.next() is not None:
                        return response(400,error="invalid_request")
                    raw_image=bytes(binary)
                    # Raw image lives in the authorized request only. Persist
                    # a deterministic digest and keep one provider call.
                    image_meta={"attachment_id":request_id,"mime":mime,"size":len(raw_image),
                                "digest":sha256(raw_image).hexdigest()}
            try:
                identity=await read_pilot_identity(client,(*scope.scope,scope.account_id,thread))
            except (APIError,ProtocolError):
                # This is a GET before admitting any outbound command.
                return response(200,state="not_sent",request_id=request_id)
            if identity is None:
                return response(200,state="not_sent",request_id=request_id)

            def current(cur,cmd,data):
                try:
                    matched,observed,inbound=check(cur)
                    now=datetime.now(timezone.utc)
                    if (matched.actor!=cmd.actor or cmd.actor!=actor or cmd.conversation!=thread
                            or cmd.provider_conversation!=thread or observed["participant_id"]!=identity.participant
                            or not now-timedelta(seconds=30)<=identity.checked_at<=now
                            or not _remaining_local(cur,scope,cmd,inbound)):
                        return None
                    proof=CurrentSendAccess(cmd,True,True,inbound,None,image=raw_image,provider_owns_quota=True,
                                            provider_owns_image_quota=multipart)
                    return proof if _send_arguments(proof,cmd,data,now) is not None else None
                except (TenantLinearError,ValueError):
                    return None

            def prepare(cur):
                _subject,observed,_inbound=before_admission(cur)
                if observed["participant_id"]!=identity.participant:
                    raise TenantLinearError("dialog_unavailable",404)
                outbox.bind_verified_route(cur,*scope.scope,thread,thread,identity_receipt=uuid4(),
                    verify_identity=lambda _cur,s,a,i,p,_r:(s,a,i,p)==(scope.scope,scope.account_id,thread,thread))
                # Serialize command admission across currently authorized tabs.
                outbox._route(cur,scope.scope,thread,lock="UPDATE")

            async def admission(fn):
                def run(cur):
                    prepare(cur)
                    return fn(cur)
                return await transaction(run)
            calls=0
            async def staged(fn):
                nonlocal calls
                calls+=1
                return await (admission(fn) if calls==1 else transaction(fn))
            result=await submit(scope,(thread,request_id,actor,rev,text),client=client,transaction=staged,
                                current=current,image=image_meta,return_receipt=True)
            if result["state"]=="cancelled":
                result["state"]="not_sent"
            return response(200,request_id=request_id,**result)
        except _StaleBeforeAdmission:
            return response(200,state="not_sent",request_id=request_id)
        except TenantLinearError as error:
            return response(error.status,error="unavailable")
        except outbox.OutboxError as error:
            if str(error)=="request_conflict":
                return response(409,error="request_conflict")
            if str(error)=="send_not_authorized":
                return response(409,error="outstanding_or_stale")
            return response(409,error="outcome_not_confirmed")
        except (ValueError,TypeError,KeyError,RecursionError,TimeoutError):
            return response(400,error="invalid_request")
        except (PostgresError,APIError,ProtocolError):
            return response(503,error="outcome_not_confirmed")

    return "POST",ENDPOINT,handler
