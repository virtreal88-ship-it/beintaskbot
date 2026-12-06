"""Staged exact-source owner roster control for the Zernio Direct staff reader.

The explicit flag is independent of staff read so the owner can prepare
the roster before enabling access for staff.
"""
from functools import partial
import hmac
import json
import os
import re
from uuid import uuid4

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_policy import ROLE_PERMISSIONS, TenantPolicy
from tenant_scoped_access import scoped_access_enabled
from tenant_tiktok_source import policy_key, save_external_source_members
from tenant_zernio_dialog_api import HEADERS
from tenant_zernio_dialog_read import _context, _rev
from tenant_zernio_direct_work import enabled as work_enabled
from tenant_zernio_staff_access import _member_id, _scope
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io, with_capacity_response


ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/roster"
ENABLED = "ZERNIO_TIKTOK_STAFF_ROSTER_ENABLED"
READ_FIELDS = {"expected_tenant_id", "expected_user_id", "source_id"}
UPDATE_FIELDS = READ_FIELDS | {"expected_binding_revision", "expected_revision", "employee_ids"}
MAX_EMPLOYEES = 200
MAX_BODY = 8192
MAX_SAFE_JSON_INT = 2**53-1


def roster_receiver(env):
    if env.get(ENABLED)=="1" and work_enabled(env):
        return configured_receiver(env)
    return None


def _deny():
    raise TenantLinearError("unavailable",404)


def _invalid():
    raise TenantLinearError("invalid_request",400)


def _object(pairs):
    obj=dict(pairs)
    if len(obj)!=len(pairs):
        _invalid()
    return obj


def _revision(value):
    return type(value) is int and 0<=value<=MAX_SAFE_JSON_INT


def _valid_ids(ids):
    return (isinstance(ids,list) and len(ids)<=MAX_EMPLOYEES
            and all(type(value) is int and 0<value<=MAX_SAFE_JSON_INT for value in ids)
            and len(ids)==len(set(ids)))


def _roster_value(row):
    value=row["value"] if row else {"revision":0,"employee_ids":[]}
    if (not isinstance(value,dict) or value.keys()!={"revision","employee_ids"}
            or not _revision(value.get("revision")) or not _valid_ids(value.get("employee_ids"))):
        # Never silently replace a malformed policy with an empty list.
        raise TenantLinearError("roster_unavailable",409)
    return value


def _binding_revision(cfg):
    return _rev(cfg.scope[:2]+(cfg.account_id,),cfg.incarnation,"staff-roster")


def _eligible_actors(cur,current,tenant,ids):
    """Lock only requested rows. Use the existing independent Dialogs view grant."""
    if not ids:
        return
    cur.execute("""SELECT tenant_id,telegram_id,role,permissions,department_id,active
        FROM saas_tenant_members WHERE tenant_id=%s::uuid AND telegram_id=ANY(%s::bigint[]) AND active
        ORDER BY telegram_id FOR SHARE""",(tenant,ids))
    allowed=set()
    for row in cur.fetchall():
        if row["role"] in ROLE_PERMISSIONS and row["role"] not in {"owner","master"}:
            view=_scope(TenantPolicy({**row,"workflow":current["workflow"],"modules":current["modules"],
                                      "tenant_status":current["tenant_status"]}),"view")
            if view!="none" and (view!="department" or row.get("department_id")):
                allowed.add(row["telegram_id"])
    if allowed!=set(ids):
        raise TenantLinearError("employee_unavailable",403)


def _operate(connection,profile,cfg,payload,*,write):
    tenant,source=cfg.scope[:2]
    if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=tenant or payload.get("source_id")!=source:
        _deny()
    _expected(payload,profile)
    binding=_binding_revision(cfg)
    if write:
        promised=payload["expected_binding_revision"]
        if (not _revision(payload["expected_revision"]) or payload["expected_revision"]==MAX_SAFE_JSON_INT
                or not _valid_ids(payload["employee_ids"])
                or not isinstance(promised,str) or not re.fullmatch(r"[a-f0-9]{64}",promised)):
            _invalid()
        if not hmac.compare_digest(promised,binding):
            raise TenantLinearError("external_route_changed",409)
        if not scoped_access_enabled():
            raise TenantLinearError("roster_unavailable",409)
    with connection() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        key=policy_key(source)
        # Source policy before member locks, as in the staff reader and writer.
        cur.execute("""SELECT value FROM saas_tenant_workflow_policies
            WHERE tenant_id=%s::uuid AND policy_key=%s"""+(" FOR UPDATE" if write else " FOR SHARE"),
            (tenant,key))
        row=cur.fetchone()
        _,_,current=_context(cur,profile,source,cfg.account_id,cfg.incarnation,fresh_scope=cfg)
        actor=_member_id(profile.get("telegram_id"))
        if current.get("role")!="owner" or actor is None or _member_id(current.get("company_owner_id"))!=actor:
            _deny()
        value=_roster_value(row)
        if write:
            expected=payload["expected_revision"]
            if expected!=value["revision"]:
                raise TenantLinearError("roster_revision_changed",409)
            ids=sorted(payload["employee_ids"])
            _eligible_actors(cur,current,tenant,ids)
            if ids!=sorted(value["employee_ids"]):
                try:
                    value=save_external_source_members(cur,tenant,actor,key,ids,expected)
                except TenantLinearError as exc:
                    if exc.status==409:
                        raise TenantLinearError("roster_revision_changed",409) from None
                    raise
                cur.execute("""INSERT INTO saas_tenant_audit_events
                    (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                    VALUES(%s::uuid,%s::uuid,%s,'dialog_source_members_updated','dialog_source',%s,%s::jsonb)""",
                    (str(uuid4()),tenant,actor,source,json.dumps({"provider":"tiktok","employee_ids":ids,"revision":value["revision"]})))
        return {"source":{"provider":"tiktok","name":"TikTok","source_id":source,"active":True,
                          "employee_ids":sorted(value["employee_ids"]),"revision":value["revision"],
                          "binding_revision":binding}}


def configured_capability(profile, *, env=None, connection=None):
    """Advertise the roster editor only for the current exact active owner."""
    if (not isinstance(profile,dict) or profile.get("role")!="owner"
            or profile.get("active") is not True or not scoped_access_enabled()):
        return None
    cfg=roster_receiver(os.environ if env is None else env)
    if cfg is None or str(profile.get("tenant_id"))!=cfg.tenant_id:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect
    args={"source_id":cfg.source_id,"expected_tenant_id":cfg.tenant_id,
          "expected_user_id":str(profile.get("telegram_id"))}
    try:
        _operate(connection,profile,cfg,args,write=False)
    except (TenantLinearError,PostgresError):
        return None
    return {"source_id":cfg.source_id}


def worker_routes(*,member,canonical_origin,env=None,connection=None):
    """Return an opt-in, owner-only GET and POST on a dedicated exact source."""
    cfg=roster_receiver(os.environ if env is None else env)
    if cfg is None:
        return ()
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect

    def reply(data,status=200):
        return web.json_response(data,status=status,headers=HEADERS)

    @with_capacity_response
    async def handler(request):
        if request.method not in ("GET","POST"):
            return reply({"error":"method_not_allowed"},405)
        write=request.method=="POST"
        origin=request.headers.get("Origin")
        if ((write or origin) and (origin or "").rstrip("/")!=canonical_origin.rstrip("/")
                or request.headers.get("Sec-Fetch-Site")=="cross-site"):
            return reply({"error":"unavailable"},403)
        try:
            profile=await session_io.run(member,request,owner_only=True)
            if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=cfg.tenant_id:
                _deny()
            if write:
                if request.content_type!="application/json" or request.query_string:
                    _invalid()
                body=bytearray()
                async for chunk in request.content.iter_chunked(1024):
                    body.extend(chunk)
                    if len(body)>MAX_BODY:
                        _invalid()
                args=json.loads(body,object_pairs_hook=_object)
                if type(args) is not dict or args.keys()!=UPDATE_FIELDS:
                    _invalid()
            else:
                if len(request.query)!=len(READ_FIELDS) or set(request.query)!=READ_FIELDS:
                    _invalid()
                args=dict(request.query)
            data=await session_io.run(partial(_operate,connection,profile,cfg,args,write=write))
            return reply(data)
        except TenantLinearError as exc:
            known={"employee_unavailable","external_route_changed","roster_revision_changed","roster_unavailable","invalid_request"}
            message=str(exc)
            return reply({"error":message if message in known else "unavailable"},exc.status)
        except (ValueError,TypeError,KeyError,RecursionError):
            return reply({"error":"invalid_request"},400)
        except PostgresError:
            return reply({"error":"unavailable"},503)

    return (("GET",ENDPOINT,handler),("POST",ENDPOINT,handler))
