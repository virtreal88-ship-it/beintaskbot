"""Owner pilot: scoped Zernio Direct reads, independent of the legacy Gateway."""
from functools import partial
import json
import os
import re

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import history,list_dialogs
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io,with_capacity_response

ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs"
STAFF_ENDPOINT = ENDPOINT + "/staff"
STAFF_ENABLED = "ZERNIO_TIKTOK_STAFF_READ_ENABLED"
ENABLED = "ZERNIO_TIKTOK_FRESH_READ_ENABLED"
HEADERS = {"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff",
           "Cross-Origin-Resource-Policy":"same-origin"}
BASE = {"expected_tenant_id","expected_user_id","channel_id"}


def _arguments(query):
    if len(query)!=len(set(query)) or not BASE<=set(query):
        raise TenantLinearError("invalid_request",400)
    fields=set(query)-BASE
    detail="thread" in fields
    allow={"limit","before"} | ({"thread","after","expected_revision"} if detail else set())
    if not detail:
        allow.update(("queue","company_age","unread_only"))
    if not fields<=allow or {"before","after"}<=fields:
        raise TenantLinearError("invalid_request",400)
    revision=query.get("expected_revision")
    if revision is not None and not re.fullmatch(r"[a-f0-9]{64}",revision):
        raise TenantLinearError("invalid_request",400)
    limit=query.get("limit","50" if detail else "30")
    if not re.fullmatch(r"[1-9][0-9]{0,2}",limit) or int(limit)>100:
        raise TenantLinearError("invalid_request",400)
    args={"limit":int(limit)}
    if "unread_only" in fields:
        if query["unread_only"]!="1":
            raise TenantLinearError("invalid_request",400)
        args["unread_only"]=True
    if "queue" in fields:
        if query["queue"] not in ("new","active","completed"):
            raise TenantLinearError("invalid_request",400)
        args["queue"]=query["queue"]
    if "company_age" in fields:
        from tenant_dialog_company_status import validate_company_age
        args["company_age"]=validate_company_age(query["company_age"])
    for key in ("before","after"):
        if key in fields:
            if len(query[key])>1024:
                raise TenantLinearError("invalid_request",400)
            args[key]=json.loads(query[key])
    if detail:
        args.update(thread=query["thread"],expected_revision=revision)
    return detail,args


def _add_company_priority(cur, profile, cfg, data, detail):
    from tenant_zernio_company_priority import enrich_authorized_result
    enrich_authorized_result(cur,profile,cfg,data,detail=detail)


def _read(connection,profile,cfg,detail,args,info_enabled,work_enabled=False,contact_enabled=False,company_enabled=False,
          owner_reply_env=None):
    reader=history if detail else list_dialogs
    with connection() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout='5s'")
        data=reader(cur,profile,cfg.source_id,cfg.account_id,cfg.incarnation,fresh_scope=cfg,**args)
        if info_enabled:
            from tenant_zernio_direct_info import enrich_authorized_result
            data = enrich_authorized_result(cur,cfg,data,detail=detail)
        if work_enabled:
            from tenant_zernio_direct_work import TABLE, _get, _key, _public, allowed_actions, ready
            if ready(cur):
                # Both readers above locked the current owner and exact binding.
                if detail:
                    row = _get(cur,_key(cfg,data["thread"]),lock=False)
                    if row:
                        data["work"] = _public(row)
                        data["work_actions"] = allowed_actions(data["work"],profile["telegram_id"])
                        if owner_reply_env is not None:
                            from tenant_zernio_staff_access import principal, work_payload
                            from tenant_zernio_staff_reply import can_reopen, offer
                            if (manual:=offer(cur,profile,cfg,data,owner_reply_env)) is not None:
                                data.update(manual_reply=manual,can_reply=True)
                                if owner_reply_env.get('ZERNIO_TIKTOK_STAFF_DRAFT_ENABLED')=='1':
                                    from tenant_zernio_staff_draft import offer as draft_offer
                                    data['manual_reply']['draft']=draft_offer(cur,profile,cfg,data,owner_reply_env)

                            elif row["state"]=="closed":
                                subject=principal(cur,profile,cfg.source_id,cfg.account_id,cfg.incarnation,receiver=cfg)
                                if can_reopen(cur,subject,cfg,data["thread"],row,owner_reply_env):
                                    data.update(work_payload(subject,row,reopen=True))

                elif rows := data["dialogs"]:
                    # Only enrich the authorized page, never read other incarnations
                    # or expose operator identities/actions in the roster.
                    cur.execute(f"""SELECT conversation_id,state FROM {TABLE}
                        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s
                        AND incarnation=%s::uuid AND conversation_id=ANY(%s::text[])""",
                        (*cfg.scope[:2],cfg.account_id,cfg.incarnation,[row["thread"] for row in rows]))
                    states = {row["conversation_id"]:row["state"] for row in cur.fetchall()}
                    for row in rows:
                        if row["thread"] in states:
                            row["work_state"] = states[row["thread"]]
        if company_enabled:
            _add_company_priority(cur, profile, cfg, data, detail)
            if detail:
                data["zernio_company"]=True
        if detail and contact_enabled:
            from tenant_zernio_contact import view as contact_view
            if (contact:=contact_view(cur,cfg,data["thread"],can_edit="close" in data.get("work_actions",[]),actor=profile["telegram_id"])) is not None:
                data["contact"]=contact
        return data


def worker_route(*,member,canonical_origin,env=None,connection=None):
    env=os.environ if env is None else env
    if env.get(ENABLED)!="1":
        return None
    from tenant_zernio_direct_info import info_enabled
    from tenant_zernio_direct_work import enabled as work_enabled
    from tenant_zernio_contact import enabled as contact_enabled
    from tenant_zernio_company import enabled as company_enabled
    wants_info,wants_work=info_enabled(env),work_enabled(env)
    from tenant_zernio_staff_reply import OWNER_FLAG
    owner_reply_env=env if env.get(OWNER_FLAG)=="1" else None
    cfg=configured_receiver(env)
    if cfg is None:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect

    def error(code,status):
        return web.json_response({"error":code},status=status,headers=HEADERS)

    @with_capacity_response
    async def handler(request):
        if request.method!="GET":
            return error("method_not_allowed",405)
        origin=request.headers.get("Origin")
        if ((origin and origin.rstrip("/")!=canonical_origin.rstrip("/"))
                or request.headers.get("Sec-Fetch-Site")=="cross-site"):
            return error("unavailable",403)
        try:
            profile=await session_io.run(member,request,owner_only=True)
            detail,args=_arguments(request.query)
            _expected(request.query,profile)
            if cfg.tenant_id!=str(profile.get("tenant_id")) or request.query["channel_id"]!=cfg.source_id:
                return error("unavailable",404)
            data=await session_io.run(partial(_read,connection,profile,cfg,detail,args,wants_info,wants_work,contact_enabled(env),company_enabled(env),owner_reply_env))
            body=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
            if len(body)>4*1024*1024:
                return error("response_too_large",413)
            return web.Response(body=body,content_type="application/json",headers=HEADERS)
        except TenantLinearError as exc:
            status=exc.status
            code={400:"invalid_request",409:"external_route_changed"}.get(status,"unavailable")
            return error(code,status)
        except (ValueError,TypeError,KeyError):
            return error("invalid_request",400)
        except PostgresError:
            return error("unavailable",503)

    return ("GET",ENDPOINT,handler)


def staff_receiver(env):
    from tenant_zernio_direct_work import enabled as work_enabled
    if env.get(STAFF_ENABLED)=="1" and work_enabled(env):
        return configured_receiver(env)
    return None


def staff_worker_route(*,member,canonical_origin,env=None,connection=None):
    """Separately opted-in GET-only staff route."""
    env = os.environ if env is None else env
    from tenant_zernio_dialog_read import staff_history, staff_list_dialogs
    from tenant_zernio_staff_access import work_enabled
    cfg = staff_receiver(env)
    if cfg is None:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection = _connect

    def read(profile,detail,args):
        reader = staff_history if detail else staff_list_dialogs
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1s'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            data=reader(cur,profile,cfg,**args,**({"offer_work":work_enabled(env)} if detail else {}))
            from tenant_zernio_direct_info import enrich_authorized_result, info_enabled
            if info_enabled(env):
                # The staff reader already emitted its signed preview. The
                # enrichment here must not read wider fallback message data.
                data=enrich_authorized_result(cur,cfg,data,detail=detail,include_preview=False)
            if detail and env.get("ZERNIO_TIKTOK_STAFF_SEND_PILOT")=="1":
                from tenant_zernio_staff_send_pilot import browser_offer
                if (offer := browser_offer(cur,profile,cfg,data,env)) is not None:
                    data["staff_send_test"]=offer
            if detail and env.get("ZERNIO_TIKTOK_STAFF_REPLY_ENABLED")=="1":
                from tenant_zernio_staff_reply import can_reopen, offer as staff_reply_offer
                if (manual := staff_reply_offer(cur,profile,cfg,data,env)) is not None:
                    data["manual_reply"]=manual
                    data["can_reply"]=True
                    if env.get("ZERNIO_TIKTOK_STAFF_DRAFT_ENABLED")=="1":
                        from tenant_zernio_staff_draft import offer as draft_offer
                        data["manual_reply"]["draft"]=draft_offer(cur,profile,cfg,data,env)
                    if env.get("ZERNIO_TIKTOK_REVIEW_DRAFTS_ENABLED")=="1":
                        from tenant_zernio_review_api import offer as review_offer
                        if (review := review_offer(cur,profile,cfg,data,env)) is not None:
                            data["manual_reply"]["review"]=review
                elif data.get("work_state")=="closed":
                    from tenant_zernio_staff_access import principal, route_work, work_payload
                    subject=principal(cur,profile,cfg.source_id,cfg.account_id,cfg.incarnation,receiver=cfg)
                    row=route_work(cur,subject,data["thread"],expected_revision=data["journal_source_revision"])
                    if can_reopen(cur,subject,cfg,data["thread"],row,env):
                        data.update(work_payload(subject,row,reopen=True))
            from tenant_zernio_company import enabled as company_enabled
            if company_enabled(env):
                _add_company_priority(cur, profile, cfg, data, detail)
                if detail:
                    data["zernio_company"]=True
            if detail:
                from tenant_zernio_contact import enabled as contact_enabled, view as contact_view
                if contact_enabled(env):
                    contact=contact_view(cur,cfg,data["thread"],can_edit="close" in data.get("work_actions",[]),actor=profile["telegram_id"])
                    if contact is not None:
                        data["contact"]=contact
            return data

    def error(code,status):
        return web.json_response({"error":code},status=status,headers=HEADERS)

    @with_capacity_response
    async def handler(request):
        if request.method!="GET":
            return error("method_not_allowed",405)
        origin=request.headers.get("Origin")
        if ((origin and origin.rstrip("/")!=canonical_origin.rstrip("/"))
                or request.headers.get("Sec-Fetch-Site")=="cross-site"):
            return error("unavailable",403)
        try:
            profile=await session_io.run(member,request,owner_only=False)
            if not isinstance(profile,dict) or not profile or cfg.tenant_id!=str(profile.get("tenant_id")):
                return error("unavailable",404)
            detail,args=_arguments(request.query)
            _expected(request.query,profile)
            if request.query["channel_id"]!=cfg.source_id:
                return error("unavailable",404)
            data=await session_io.run(partial(read,profile,detail,args))
            body=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
            if len(body)>4*1024*1024:
                return error("response_too_large",413)
            return web.Response(body=body,content_type="application/json",headers=HEADERS)
        except TenantLinearError as exc:
            status=exc.status
            code={400:"invalid_request",409:"external_route_changed"}.get(status,"unavailable")
            return error(code,status)
        except (ValueError,TypeError,KeyError,RecursionError):
            return error("invalid_request",400)
        except PostgresError:
            return error("unavailable",503)

    return ("GET",STAFF_ENDPOINT,handler)
