"""Opt-in, employee-initiated draft. No transport or automatic actions."""
import asyncio
import json
import os

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_tiktok_ai_draft import DraftDailyLimit, _context, agent_status, generate_for_route
from tenant_zernio_direct_fresh_guard import direct_client
from tenant_zernio_reply_context import combine, local_history, provider_page
from tenant_zernio_staff_send_pilot import ScopedSession
from tenant_zernio_direct_send_api import FIELDS, HEADERS
from tenant_zernio_direct_work_api import _object
from tenant_zernio_outbox import _id, _positive, _uuid
from tenant_zernio_staff_reply import OWNER_FLAG, _available, _claim, configured_scope
from worker_crm_capacity import session_io, with_capacity_response

FLAG = "ZERNIO_TIKTOK_STAFF_DRAFT_ENABLED"
ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/draft"


class StaffDraftLimit(Exception):
    """Only limits raised by the authenticated, route-bound generation path."""


def enabled(env):
    return configured_scope(env) if env.get(FLAG)=="1" else None


def _selection(cur, profile, scope, thread, revision, work_revision, *, allow_owner=False):
    if (profile.get("role")=="owner" and not allow_owner) or str(profile.get("tenant_id"))!=scope.tenant_id:
        raise TenantLinearError("dialog_unavailable",404)
    subject, latest, _ = _claim(cur,profile,scope,thread,revision,work_revision,allow_owner=allow_owner)
    return subject.actor,latest["platform_message_id"]


def _agent(cur, profile, scope, thread, revision, work_revision, actor, *, allow_owner=False):
    def authority(check, tenant, current_actor, source):
        return (str(tenant),str(current_actor),source)==(scope.tenant_id,str(actor),scope.source_id) and (
            _selection(check,profile,scope,thread,revision,work_revision,allow_owner=allow_owner)[0]==actor)
    return _context(cur,profile,scope.source_id,respect_schedule=False,dialog_authority=authority)


def offer(cur, profile, scope, page, env):
    manual = page.get("manual_reply")
    if not manual or enabled(env)!=scope:
        return False
    thread, revision, work_revision = page["thread"], page["journal_source_revision"],manual["work_revision"]
    try:
        actor,_ = _selection(cur,profile,scope,thread,revision,work_revision,allow_owner=env.get(OWNER_FLAG)=="1")
        tenant,_,config,agent = _agent(cur,profile,scope,thread,revision,work_revision,actor,allow_owner=env.get(OWNER_FLAG)=="1")
        return agent_status(cur,tenant,"tiktok",config,agent)["available"] is True
    except TenantLinearError:
        return False


def route(*,member,canonical_origin,connection,env=None):
    env = os.environ if env is None else env
    scope = enabled(env)
    if scope is None or not canonical_origin:
        return None

    def respond(status, **body):
        return web.json_response(body,status=status,headers=HEADERS)

    def run(profile, thread, revision, work_revision, request_id):
        def current(cur):
            if not _available(cur,scope,env):
                raise TenantLinearError("dialog_unavailable",404)
            return _selection(cur,profile,scope,thread,revision,work_revision,allow_owner=env.get(OWNER_FLAG)=="1")

        with connection() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='5s'")
            actor,latest = current(cur)
            local = local_history(cur,scope,thread)

        if local is None:
            raise TenantLinearError("history_unavailable",503)
        client = direct_client(ScopedSession(),scope,env=env)
        page = asyncio.run(provider_page(client,scope.account_id,thread))
        evidence = combine(local,page,scope.account_id,thread,latest,automatic=False)
        if evidence is None:
            raise TenantLinearError("dialog_changed" if page is not None else "history_unavailable",
                                    409 if page is not None else 503)

        def context(cur):
            if current(cur)!=(actor,latest) or local_history(cur,scope,thread)!=local:
                raise TenantLinearError("dialog_changed",409)
            return _agent(cur,profile,scope,thread,revision,work_revision,actor,allow_owner=env.get(OWNER_FLAG)=="1")

        try:
            result = generate_for_route(profile,"tiktok",scope.source_id,thread,request_id,evidence,context,
                                        zernio_continuity=True,staff_web_shared_budget=True)
        except DraftDailyLimit as error:
            if error.status == 429 and error.quota in {"requests", "tokens"}:
                raise StaffDraftLimit("ai_daily_" + error.quota + "_limit") from None
            raise
        except TenantLinearError as error:
            if error.status == 429 and str(error) == "ai_spend_budget_exhausted":
                raise StaffDraftLimit("ai_spend_budget_exhausted") from None
            raise
        return result["text"]

    @with_capacity_response
    async def handler(request):
        if request.method!="POST":
            return respond(405,error="method_not_allowed")
        if (request.headers.get("Origin","").rstrip("/")!=canonical_origin.rstrip("/")
                or request.headers.get("Sec-Fetch-Site")=="cross-site"):
            return respond(403,error="unavailable")
        if request.content_type!="application/json" or request.query_string:
            return respond(400,error="invalid_request")
        try:
            profile = await session_io.run(member,request,owner_only=False)
            if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=scope.tenant_id:
                return respond(404,error="unavailable")
            payload = bytearray()
            async for chunk in request.content.iter_chunked(1024):
                payload.extend(chunk)
                if len(payload)>4096:
                    return respond(400,error="invalid_request")
            data = json.loads(payload,object_pairs_hook=_object)
            if type(data) is not dict or data.keys()!=FIELDS-{"text"}:
                return respond(400,error="invalid_request")
            _expected(data,profile)
            if data["channel_id"]!=scope.source_id:
                return respond(404,error="unavailable")
            request_id = _uuid(data["request_id"])
            text = await session_io.run(run,profile,_id(data["thread"]),data["expected_source_revision"],
                                        _positive(data["expected_work_revision"]),request_id)
            return respond(200,request_id=request_id,text=text)
        except StaffDraftLimit as error:
            return respond(429,error=str(error))
        except TenantLinearError as error:
            return respond(error.status,error="dialog_changed" if str(error)=="dialog_changed" else "unavailable")
        except (ValueError,TypeError,KeyError,RecursionError):
            return respond(400,error="invalid_request")
        except PostgresError:
            return respond(503,error="unavailable")
    return "POST",ENDPOINT,handler
