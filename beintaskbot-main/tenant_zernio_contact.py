"""Manually recorded TikTok contact numbers; never verified identity evidence."""
import json
import os
import re

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_connect_phone_evidence import normalize_phone
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _id, _rev
from tenant_zernio_direct_work import _authorized, _get, enabled as work_feature
from tenant_zernio_direct_work_api import _object
from tenant_zernio_staff_access import principal, reply_claim, work_enabled
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io, with_capacity_response


FLAG = "ZERNIO_TIKTOK_CONTACT_ENABLED"
ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/contact"
TABLE = "saas_zernio_tiktok_contact_notes"
_FIELDS = {"expected_tenant_id","expected_user_id","channel_id","thread","expected_source_revision",
           "expected_work_revision","expected_contact_revision","phone"}
_KEY = "tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND incarnation=%s::uuid AND conversation_id=%s"


def enabled(env):
    return env.get(FLAG)=="1" and work_feature(env)


def migrate(cur):
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
      tenant_id uuid NOT NULL, source_id uuid NOT NULL, account_id text NOT NULL,
      incarnation uuid NOT NULL, conversation_id text NOT NULL,
      manual_phone text CHECK(manual_phone ~ '^[1-9][0-9]{{5,14}}$'),
      edited_by bigint NOT NULL CHECK(edited_by>0),
      revision bigint NOT NULL CHECK(revision>0), modified_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY(tenant_id,source_id,account_id,incarnation,conversation_id),
      FOREIGN KEY(tenant_id,source_id,account_id,conversation_id)
        REFERENCES saas_zernio_tiktok_conversations(tenant_id,source_id,account_id,conversation_id)
        ON DELETE CASCADE)""")


def ready(cur):
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready",(TABLE,))
    return cur.fetchone()["ready"] is True


def _key(scope, thread):
    return (*scope.scope[:2],scope.account_id,scope.incarnation,_id(thread))


def _public(row, can_edit):
    return {"phone":"+"+row["manual_phone"] if row and row["manual_phone"] else None,
            "revision":row["revision"] if row else 0,"can_edit":bool(can_edit),
            "origin":"staff_recorded" if row and row["manual_phone"] else None}


def view(cur,scope,thread,*,can_edit):
    """Caller must already hold the exact authorized history locks."""
    if not ready(cur):
        return None
    cur.execute(f"SELECT manual_phone,revision FROM {TABLE} WHERE {_KEY}",_key(scope,thread))
    return _public(cur.fetchone(),can_edit)


def _editable(cur,profile,scope,thread,source_revision,work_revision,env):
    if type(work_revision) is not int or not 0<work_revision<2**63:
        raise TenantLinearError("invalid_work_revision",400)
    if source_revision!=_rev((*scope.scope[:2],scope.account_id),scope.incarnation,thread):
        raise TenantLinearError("external_route_changed",409)
    if profile.get("role")=="owner":
        key,actor=_authorized(cur,profile,scope,thread)
        work=_get(cur,key,lock=True)
        if not work or work["state"]!="accepted" or work["operator_id"]!=actor:
            raise TenantLinearError("dialog_unavailable",404)
        if work["revision"]!=work_revision:
            raise TenantLinearError("work_revision_changed",409)
        return actor
    if not work_enabled(env):
        raise TenantLinearError("dialog_unavailable",404)
    subject=principal(cur,profile,scope.source_id,scope.account_id,scope.incarnation,receiver=scope)
    reply_claim(cur,subject,thread,expected_revision=source_revision,expected_work_revision=work_revision)
    return subject.actor


def update(cur,profile,scope,params,env):
    thread=_id(params["thread"])
    actor=_editable(cur,profile,scope,thread,params["expected_source_revision"],params["expected_work_revision"],env)
    expected=params["expected_contact_revision"]
    phone=params["phone"]
    if (type(expected) is not int or not 0<=expected<2**63-1 or
            (phone is not None and (not isinstance(phone,str) or not phone.startswith("+")
             or not 7<=len(phone)<=40 or not normalize_phone(phone)))):
        raise TenantLinearError("invalid_phone",400)
    phone=normalize_phone(phone) if phone is not None else None
    if not ready(cur):
        raise TenantLinearError("contact_unavailable",404)
    key=_key(scope,thread)
    cur.execute(f"SELECT manual_phone,revision FROM {TABLE} WHERE {_KEY} FOR UPDATE",key)
    current=cur.fetchone()
    if expected!=(current["revision"] if current else 0):
        raise TenantLinearError("contact_revision_changed",409)
    if current and current["manual_phone"]==phone:
        return _public(current,True)
    if not current:
        cur.execute(f"""INSERT INTO {TABLE}
        (tenant_id,source_id,account_id,incarnation,conversation_id,manual_phone,edited_by,revision)
        VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s,1) ON CONFLICT DO NOTHING RETURNING manual_phone,revision""",
        (*key,phone,actor))
    else:
        cur.execute(f"""UPDATE {TABLE} SET manual_phone=%s,edited_by=%s,revision=revision+1,
            modified_at=clock_timestamp() WHERE {_KEY} AND revision=%s RETURNING manual_phone,revision""",
            (phone,actor,*key,expected))
    row=cur.fetchone()
    if not row:
        raise TenantLinearError("contact_revision_changed",409)
    return _public(row,True)


def worker_route(*,member,canonical_origin,env=None,connection=None):
    env=os.environ if env is None else env
    scope=configured_receiver(env) if enabled(env) else None
    if not scope or not canonical_origin:
        return None
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect

    def answer(status, **d):
        return web.json_response(d,status=status,headers={"Cache-Control":"private,no-store",
            "X-Content-Type-Options":"nosniff","Cross-Origin-Resource-Policy":"same-origin"})

    @with_capacity_response
    async def handler(request):
        if request.method!="POST":
            return answer(405,error="method_not_allowed")
        if (request.headers.get("Origin","").rstrip("/")!=canonical_origin.rstrip("/")
                or request.headers.get("Sec-Fetch-Site")=="cross-site"):
            return answer(403,error="unavailable")
        if request.content_type!="application/json" or request.query_string:
            return answer(400,error="invalid_request")
        try:
            profile=await session_io.run(member,request,owner_only=False)
            if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=scope.tenant_id:
                return answer(404,error="unavailable")
            raw=bytearray()
            async for chunk in request.content.iter_chunked(1024):
                raw.extend(chunk)
                if len(raw)>4096:
                    return answer(400,error="invalid_request")
            args=json.loads(raw,object_pairs_hook=_object)
            if not isinstance(args,dict) or args.keys()!=_FIELDS:
                return answer(400,error="invalid_request")
            _expected(args,profile)
            if args["channel_id"]!=scope.source_id or not isinstance(args["expected_source_revision"],str) or not re.fullmatch(
                    "[a-f0-9]{64}",args["expected_source_revision"]):
                return answer(404,error="unavailable")
            def run():
                with connection() as conn,conn.cursor() as cur:
                    cur.execute("SET LOCAL lock_timeout='1s'")
                    cur.execute("SET LOCAL statement_timeout='5s'")
                    return update(cur,profile,scope,args,env)
            return answer(200,contact=await session_io.run(run))
        except TenantLinearError as e:
            return answer(e.status,error="contact_revision_changed" if str(e)=="contact_revision_changed" else "unavailable")
        except (ValueError,TypeError,KeyError,RecursionError):
            return answer(400,error="invalid_request")
        except PostgresError:
            return answer(503,error="unavailable")

    return "POST",ENDPOINT,handler
