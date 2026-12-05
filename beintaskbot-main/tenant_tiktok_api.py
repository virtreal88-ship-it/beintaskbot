"""Owner-only pilot access to the selected company's private TikTok gateway."""
import hashlib
import hmac
from importlib.util import find_spec
import json
import time
import os
from urllib.parse import urlsplit
from uuid import UUID

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected, _origin
from tenant_browser_calls_api import HEADERS, body
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import TenantPlatformError
from tenant_tiktok_source import source_access
from worker_crm_capacity import CapacityUnavailable, WorkPool, session_io


# The contextual document endpoint is shipped independently with CRM relationships.
HAS_DIALOG_DOCUMENTS = find_spec("tenant_external_dialog_documents_api") is not None
activity_io = WorkPool("crm-ai-dialog-activity",2,4,.40,150)


def pilot_owner(profile):
    return bool(os.getenv("TIKTOK_PILOT_ENABLED") == "1" and profile and profile.get("role") == "owner"
                and os.getenv("TIKTOK_PILOT_TENANT_ID") == str(profile.get("tenant_id")))


def gateway_target(tenant, actor=None):
    base = urlsplit(os.getenv("TIKTOK_GATEWAY_URL", ""))
    token = os.getenv("TIKTOK_GATEWAY_TOKEN", "")
    account = os.getenv("TIKTOK_PILOT_ACCOUNT_ID", "")
    if (not base.hostname or base.username or base.password or base.path not in ("", "/")
            or base.fragment or base.query or not (base.scheme == "https" or
            base.scheme == "http" and (base.hostname in {"127.0.0.1", "::1", "localhost"}
                                       or base.hostname.endswith(".railway.internal")))
            or len(token) < 32 or not account):
        raise TenantLinearError("gateway_unavailable", 503)
    headers = {"Authorization": "Bearer " + token, "X-Tenant-Id": str(tenant), "X-Account-Id": str(UUID(account))}
    if actor is not None:
        headers["X-TikTok-Operator"] = str(int(actor))
    return f"{base.scheme}://{base.netloc}/v1/dialogs", headers


async def verify_company_thread(profile, route):
    from tenant_dialog_company_binding import _key
    from tenant_tiktok_source import source_for

    _, _, account, thread = _key(**route)
    if not source_access(profile) or account != source_for(profile["tenant_id"]):
        raise TenantLinearError("Источник TikTok недоступен.", 404)
    url, headers = gateway_target(profile["tenant_id"], profile["telegram_id"])
    try:
        async with ClientSession(timeout=ClientTimeout(total=5)) as client:
            async with client.get(url, params={"known":thread}, headers=headers, allow_redirects=False) as response:
                if response.status == 200 and await response.json() == {"thread":thread}:
                    return
                missing = response.status == 404
    except (ClientError, TimeoutError, ValueError):
        missing = False
    if missing:
        raise TenantLinearError("Диалог TikTok недоступен.", 404)
    raise TenantLinearError("TikTok временно недоступен.", 503)


async def fetch_training_assignment(profile, source, thread, *, owner_only=True):
    """Call the authenticated gateway outside the database transaction."""
    from tenant_tiktok_source import source_for

    tenant,actor=profile.get("tenant_id"),profile.get("telegram_id")
    if not tenant or not actor or owner_only and profile.get("role")!="owner" or not source_access(profile,"update") or source!=source_for(tenant):
        raise TenantLinearError("ai_permission_required",403)
    url,headers=gateway_target(tenant,actor)
    try:
        async with ClientSession(timeout=ClientTimeout(total=5)) as client:
            async with client.get(url,params={"training_assignment":thread},headers=headers,allow_redirects=False) as response:
                if response.status==404:
                    raise TenantLinearError("ai_dialog_assignment_required",409)
                if response.status!=200:
                    raise TenantLinearError("gateway_unavailable",503)
                row=await response.json()
    except (ClientError,TimeoutError,ValueError):
        raise TenantLinearError("gateway_unavailable",503) from None
    from tenant_tiktok_training_assignment import normalize
    return normalize(tenant,source,thread,actor,row)


async def dispatch_access(request):
    # Private gateway proof. The response contains no member or conversation data.
    from tenant_member_store import member as load_member
    from tenant_tiktok_source import source_for
    token=os.getenv("TIKTOK_GATEWAY_TOKEN","")
    if len(token)<32 or request.method!="POST" or request.content_type!="application/json":
        return web.Response(status=403)
    try:
        raw=await body(request,2048)
        proof=hmac.digest(token.encode(), b"tiktok-dispatch-v1:"+raw, "sha256").hex()
        if not hmac.compare_digest(proof,request.headers.get("X-TikTok-Proof","")):
            return web.Response(status=403)
        data=json.loads(raw)
        if (set(data)!={"tenant","account","actor","request","time"} or source_for(data["tenant"])!=data["account"]
                or type(data["time"]) is not int or abs(time.time()-data["time"])>30):
            return web.Response(status=403)
        UUID(data["request"])
        profile=await session_io.run(load_member,data["tenant"],int(data["actor"]))
        return web.Response(status=204 if source_access(profile,"update") else 403)
    except (KeyError,TypeError,ValueError,TenantLinearError):
        return web.Response(status=403)


def _company_labels(profile, rows):
    """Only project labels for the exact routes returned by the authorized gateway snapshot."""
    from tenant_dialog_company_binding import feature_for, _key
    from tenant_dialog_company_set import _access, active_list_companies, budget, dialogue_chooser_enabled
    from tenant_beinsystems_operator import OperatorError
    from tenant_platform import _connect
    from tenant_tiktok_source import source_for
    from psycopg import OperationalError
    from psycopg.errors import UndefinedTable
    if not rows or not feature_for(profile):
        return {}
    tenant=profile['tenant_id']
    try:
        routes={_key('tiktok',0,source_for(tenant),row['thread']) for row in rows}
        with _connect() as conn, conn.cursor() as cur:
            budget(cur)
            _,_,policy=_access(cur,profile,next(iter(routes)),tiktok_verified=True)
            companies=active_list_companies(cur,tenant,routes,chooser=dialogue_chooser_enabled(tenant),policy=policy)
            return {route[3]:company[1] for route,company in companies.items()}
    except (OperatorError,TenantLinearError,OperationalError,UndefinedTable):
        return {}


def _employee_names(tenant, actors):
    from tenant_platform import _connect
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT telegram_id,display_name FROM saas_tenant_members
            WHERE tenant_id=%s::uuid AND telegram_id=ANY(%s::bigint[])""",(tenant,sorted(actors)))
        return {int(row['telegram_id']):row['display_name'] for row in cur.fetchall()}


async def _label_employees(profile, rows):
    def actor(row):
        value=str(row.get('crm_operator') or row.get('operator') or '')
        return int(value) if value.isascii() and value.isdigit() and len(value)<=18 else None
    actors={actor(row) for row in rows}-{None}
    own=int(profile['telegram_id'])
    names={own:profile.get('display_name') or ''}
    if actors-{own}:
        names.update(await session_io.run(_employee_names,profile['tenant_id'],actors-{own}))
    for row in rows:
        if name:=names.get(actor(row)):
            row['employee_name']=name


def _activity_timeline(profile,route,revision):
    from tenant_platform import _connect
    from tenant_scoped_access_store import read_access_profile
    from tenant_external_dialog_route import require_source
    from tenant_ai_dialog_activity import page
    tenant=profile['tenant_id']
    with _connect() as conn,conn.cursor() as cur:
        current=read_access_profile(cur,tenant,profile['telegram_id'],lock=True)
        if not current or current.get('active') is not True or current.get('tenant_status')!='active':
            raise TenantLinearError('external_source_forbidden',403)
        require_source(current,route)
        return page(cur,tenant,'tiktok',route['channel_id'],route['conversation_id'],revision=revision)


def handler(member, origin, logger):
    async def handle(request):
        def error(code, status):
            return web.json_response({"error": code}, status=status, headers=HEADERS)

        if os.getenv("TIKTOK_PILOT_ENABLED") != "1":
            return error("unavailable", 404)
        if "ai_dispatch_access" in request.query:
            # Sol owns company and agent policy. Until its callback is installed, deny at both boundaries.
            return web.Response(status=403)
        if "dispatch_access" in request.query:
            return await dispatch_access(request)
        workspace = request.query.get("inbox") == "1"
        profile = await session_io.run(member, request, owner_only=not workspace)
        tenant = os.getenv("TIKTOK_PILOT_TENANT_ID")
        phone = workspace and request.query.get("phone")=="1" and request.method=="POST"
        lookup = workspace and request.query.get("contacts")=="1" and request.method=="POST"
        read = workspace and request.query.get("read")=="1" and request.method=="POST"
        draft = workspace and request.query.get("ai")=="1" and request.method=="POST"
        seen_comments=workspace and request.query.get("comments")=="seen"
        action = "update" if request.method == "POST" and not (phone or lookup or read or seen_comments) else "view"
        if (workspace and not source_access(profile, action)) or (not workspace and not pilot_owner(profile)):
            return error("unavailable", 404)
        try:
            _expected(request.query, profile)
            data = None
            if request.method == "POST":
                _origin(request, origin)
                if request.content_type != "application/json":
                    return error("invalid_request", 400)
                media_upload=workspace and request.query.get("upload")=="1"
                data = json.loads(await body(request,12*1024*1024 if media_upload else 32*1024))
                fields = {"action"} if request.query.get("account") == "1" else {"thread", "request", "text"}
                if media_upload:
                    fields={"thread","request","text","attachment"}
                if workspace and request.query.get("comments")=="refresh":
                    fields={"video"}
                if seen_comments:
                    fields={"generation","through"}
                if workspace and request.query.get("comments")=="reply":
                    fields={"generation","video","comment","text","request"}
                if phone:
                    fields = {"thread"}
                if workspace and request.query.get("manual_phone")=="1":
                    fields={"thread","phone","previous"}
                if lookup:
                    fields = {"phone","search"}
                if read:
                    fields = {"thread","message"}
                if draft:
                    fields = {"thread","review"} if isinstance(data,dict) and data.get("review") is True else {"thread","request"}
                if workspace and request.query.get("work") == "1":
                    fields = {"thread","action","revision"}
                    if isinstance(data,dict) and data.get("action")=="transfer":fields.add("target")
                if not isinstance(data, dict) or set(data) != fields:
                    return error("invalid_request", 400)
            if len(request.query) != len(set(request.query)):
                return error("invalid_request", 400)
            params = {k: v for k, v in request.query.items() if k not in {"expected_tenant_id", "expected_user_id"}}
            if {"training_window","cutoff_us","training_assignment"} & params.keys():
                return error("invalid_request",400)  # Private Worker-only transcript endpoint.
            if workspace:
                params.pop("inbox")
                if request.method=="POST" and params=={"upload":"1"}:
                    params={}
                if params == {"ai":"1"}:
                    import asyncio
                    from tenant_tiktok_ai_draft import availability, generate_draft
                    from tenant_tiktok_source import source_for
                    source = source_for(tenant)
                    if request.method == "GET":
                        return web.json_response(await session_io.run(availability,profile,source),headers=HEADERS)
                    available = await session_io.run(availability,profile,source)
                    if not available["available"]:
                        return error(available["reason"],403)
                    review=data.get("review") is True
                    if review and not available.get("review"):
                        return web.json_response({"available":False},headers=HEADERS)
                    history = await read_exact_thread(tenant, source, data["thread"], actor=profile["telegram_id"], limit=16)
                    evidence=None
                    if available.get('crm_tools'):
                        from tenant_ai_tool_source import make_route,read_remote_source
                        try:
                            evidence=await read_remote_source(profile,make_route('tiktok',source,data['thread']),history)
                        except TenantLinearError:
                            # The ordinary editable answer remains available if only tool authority is stale.
                            pass
                    result = await asyncio.to_thread(generate_draft,profile,source,data["thread"],data.get("request"),
                                                     history,review=review,**({'evidence':evidence} if evidence else {}))
                    return web.json_response(result,headers=HEADERS)
                if params=={"transfer_targets":"1"} and request.method=="GET":
                    from tenant_tiktok_source import transfer_targets
                    return web.json_response({"targets":await session_io.run(transfer_targets,profile)},headers=HEADERS)
                if params=={"work":"1"} and data and data.get("action")=="transfer":
                    from tenant_tiktok_source import transfer_targets
                    if data.get("target") not in {row["id"] for row in await session_io.run(transfer_targets,profile)}:
                        return error("unavailable",403)
                if lookup and params=={"contacts":"1"}:
                    from tenant_tiktok_source import contact_choices
                    result = await session_io.run(contact_choices, tenant, profile["telegram_id"], data["phone"], data["search"])
                    return web.json_response(result, headers=HEADERS)
                if ("account" in params or "card" in params or
                        request.method=="POST" and "work" not in params and not phone and not read and params and params not in ({"manual_phone":"1"},{"comments":"seen"},{"comments":"reply"},{"comments":"refresh"})):
                    return error("invalid_request",400)
            elif "workspace" in params or "work" in params:
                return error("unavailable",404)
            scoped_history = params.pop("read_scope", None)
            if scoped_history is not None:
                from tenant_dialog_read_access import enabled_providers
                if (scoped_history!="1" or not workspace or request.method!="GET" or "thread" not in params
                        or "tiktok" not in enabled_providers(profile)):
                    return error("read_access_disabled",409)
                params["read_scope"]="1"
            url, headers = gateway_target(tenant, profile["telegram_id"] if workspace else None)
            activity_proof=bool(workspace and request.method=="GET" and "thread" in params and
                set(params)<={"thread","limit","after","read_scope"})
            if activity_proof:
                headers={**headers,"X-CRM-Activity-Proof":"1"}
            async with ClientSession(timeout=ClientTimeout(total=85 if phone else 6)) as client:
                async with client.request(request.method, url,
                                          params=params, json=data, headers=headers, allow_redirects=False) as result:
                    if workspace and request.method=="GET" and set(params) in ({"thread","media"},{"avatar"}) and result.status==200:
                        if result.content_type not in {"audio/mpeg","audio/mp4","audio/ogg","audio/webm","audio/wav","video/mp4","video/webm","image/jpeg","image/png","image/webp","image/gif"}:
                            return error("invalid_media",502)
                        if not result.content_length or result.content_length>12*1024*1024:
                            return error("invalid_media",502)
                        media=bytearray()
                        async for part in result.content.iter_chunked(65536):
                            media.extend(part)
                            if len(media)>12*1024*1024:
                                return error("invalid_media",502)
                        return web.Response(body=media,content_type=result.content_type,
                                            headers={"Cache-Control":"private,no-store","X-Content-Type-Options":"nosniff"})
                    if result.status not in {200, 202, 400, 403, 404, 409, 503} or result.content_type != "application/json":
                        return error("gateway_unavailable", 503)
                    payload = bytearray()
                    async for part in result.content.iter_chunked(64 * 1024):
                        payload.extend(part)
                        if len(payload) > 4 * 1024 * 1024:
                            return error("gateway_unavailable", 503)
                    try:
                        response = json.loads(payload)
                    except (UnicodeDecodeError, ValueError):
                        return error("gateway_unavailable", 503)
                    if not isinstance(response, dict):
                        return error("gateway_unavailable", 503)
                    proof=response.pop("read_proof",None)
                    if (scoped_history or activity_proof and proof) and result.status==200:
                        from tenant_external_dialog_route import attest, route_key
                        from tenant_dialog_read_access import scope_key
                        route=route_key(dict(provider="tiktok",channel_id=headers["X-Account-Id"],
                                             conversation_id=params["thread"],lead_id=0))
                        try:
                            exact=attest(route,proof)
                        except TenantLinearError:
                            if scoped_history:
                                return error("read_scope_unavailable",503)
                        else:
                            if scoped_history:
                                response["independent_read_scope"]=scope_key(tenant,route,exact["source_revision"])
                            if activity_proof and 'messages' in response:
                                try:
                                    response.update(await activity_io.run(_activity_timeline,profile,route,exact['source_revision']))
                                except (CapacityUnavailable, TenantPlatformError, PostgresError):
                                    # Keep ordinary history available if the optional event store is down.
                                    # A confirmed ACL denial is a TenantLinearError and still reaches the caller.
                                    pass
                    if phone:
                        current=await session_io.run(member,request,owner_only=False)
                        if (not source_access(current) or current["tenant_id"]!=profile["tenant_id"]
                                or current["telegram_id"]!=profile["telegram_id"]):
                            return error("unavailable",404)
                        from tenant_policy import TenantPolicy
                        response["can_save_contact"] = TenantPolicy(current).allows_action("customers","view") and any(
                            TenantPolicy(current).allows_action("customers", permission) for permission in ("create","update"))
                    if workspace and result.status==200:
                        from datetime import datetime, timezone
                        events = response.get('operator_events', [])
                        targets = [{'operator':event.get('target')} for event in events]
                        work = response.get('work')
                        await _label_employees(profile, response.get('dialogs', []) + response.get('messages', [])
                                               + ([work] if work else []) + events + targets)
                        for event, target in zip(events, targets):
                            event['at'] = datetime.fromtimestamp(event['at'], timezone.utc).isoformat()
                            if target.get('employee_name'):
                                event['target_name'] = target['employee_name']
                            event.pop('operator', None)
                            event.pop('target', None)
                    if workspace and "dialogs" in response:
                        names=await session_io.run(_company_labels,profile,response["dialogs"])
                        for row in response["dialogs"]:
                            row["dialog_company_name"]=names.get(row["thread"],"")
                        response["related_documents_available"]=HAS_DIALOG_DOCUMENTS
                    if workspace and not source_access(profile,"update"):
                        if "can_reply" in response:
                            response["can_reply"] = False
                        for row in response.get("dialogs",[]):
                            row["can_reply"] = False
                        response["read_only"] = True
                    if workspace and request.method=="GET" and result.status==200 and (
                            request.query.get("snapshot")=="1" or request.query.get("comments")=="1" and "comments" in response
                            or "messages" in response and not request.query.get("after")):
                        # Validate the entire current, permission-filtered projection before allowing reuse.
                        encoded=json.dumps(response,ensure_ascii=False,separators=(",",":")).encode()
                        tag='"'+hashlib.sha256(encoded).hexdigest()+'"'
                        headers={**HEADERS,"ETag":tag}
                        if request.headers.get("If-None-Match")==tag:
                            return web.Response(status=304,headers=headers)
                        return web.Response(body=encoded,content_type="application/json",headers=headers)
                    return web.json_response(response, status=result.status, headers=HEADERS)
        except TenantLinearError as exc:
            return error(str(exc), exc.status)
        except (ValueError, TypeError):
            return error("invalid_request", 400)
        except (ClientError, TimeoutError):
            logger.warning("tiktok_pilot_gateway_unavailable")
            return error("gateway_unavailable", 503)

    return handle


async def read_exact_thread(tenant, account, thread, *, actor=None, before=None, limit=50):
    if tenant != os.getenv("TIKTOK_PILOT_TENANT_ID"):
        raise TenantLinearError("linked_document_unavailable", 404)
    address, headers = gateway_target(tenant, actor)
    if account != headers["X-Account-Id"]:
        raise TenantLinearError("linked_document_unavailable", 404)
    params={"thread":thread,"limit":str(limit)}
    if before:
        params["before"]=before
    try:
        async with ClientSession(timeout=ClientTimeout(total=6)) as client:
            async with client.get(address,params=params,headers=headers,allow_redirects=False) as response:
                if response.status in (403,404):
                    raise TenantLinearError("linked_document_unavailable",404)
                if response.status!=200 or response.content_type!="application/json":
                    raise TenantLinearError("gateway_unavailable",503)
                payload=bytearray()
                async for block in response.content.iter_chunked(65536):
                    payload.extend(block)
                    if len(payload)>4*1024*1024:
                        raise TenantLinearError("gateway_unavailable",503)
                data=json.loads(payload)
    except (ClientError,TimeoutError,ValueError) as error:
        raise TenantLinearError("gateway_unavailable",503) from error
    if not isinstance(data,dict) or not isinstance(data.get("messages"),list):
        raise TenantLinearError("linked_document_unavailable",404)
    return data


async def prove_thread(profile,ref):
    from tenant_native_task_context import normalize_origin
    from tenant_tiktok_source import source_for
    ref=normalize_origin(ref,None)
    tenant=str(profile["tenant_id"])
    account=ref["channel_id"]
    if not source_access(profile) or source_for(tenant)!=account:
        raise TenantLinearError("linked_document_unavailable",404)
    await read_exact_thread(tenant,account,ref["conversation_id"],actor=profile["telegram_id"],limit=1)
    return account,ref["conversation_id"]


async def read_linked_task_thread(profile,task_id,before=None):
    from tenant_native_task_links import tiktok_target
    from worker_crm_capacity import record_read_io
    account,thread=await record_read_io.run(tiktok_target,profile,task_id)
    raw=await read_exact_thread(str(profile["tenant_id"]),account,thread,before=before)
    if await record_read_io.run(tiktok_target,profile,task_id)!=(account,thread):
        raise TenantLinearError("linked_document_unavailable",404)
    return {"kind":"dialog","messages":[{"id":m.get("message"),"body":m.get("body"),
             "direction":"outgoing" if m.get("outgoing") else "incoming",
             "author_name":m.get("sender"),"at":m.get("at")} for m in raw["messages"][:50]
             if isinstance(m,dict)],"next_before":str(raw["messages"][0]["sequence"]) if len(raw["messages"])==50
             and isinstance(raw["messages"][0],dict) and "sequence" in raw["messages"][0] else None}
