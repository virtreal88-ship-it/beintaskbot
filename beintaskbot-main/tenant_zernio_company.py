"""Reuse the CRM company picker for the exact, current Zernio conversation."""
import hashlib
import json
import os

from aiohttp import web
from psycopg import Error as PostgresError
from psycopg.errors import LockNotAvailable

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _id, _rev
from tenant_zernio_direct_work import _authorized, _get, enabled as work_feature
from tenant_zernio_direct_work_api import _object
from tenant_zernio_staff_access import _writable, principal, route_work, work_enabled
from tenant_zernio_webhook import configured_receiver
from worker_crm_capacity import session_io, with_capacity_response


FLAG = "ZERNIO_TIKTOK_COMPANY_ENABLED"
ENDPOINT = "/api/platform/integrations/tiktok/zernio/dialogs/company"
_BASE = {"expected_tenant_id","expected_user_id","provider","lead_id","channel_id","conversation_id","company_set"}
_ACTIONS = {"select_company":{"company_id"},"remove_company":{"company_id","revision"},
            "search_companies":{"search"},"add_crm_company":{"company_id"}}


def enabled(env):
    return env.get(FLAG)=="1" and work_feature(env)


def scoped_route(scope, thread):
    thread=_id(thread)
    fingerprint=hashlib.sha256(thread.encode("ascii")).hexdigest()
    return "tiktok",0,scope.source_id,"zernio:"+scope.incarnation+":"+fingerprint


def checker(scope,thread,env):
    """Return an internal proof reader, not a claim made by the browser."""
    exact=scoped_route(scope,thread)
    rev=_rev((*scope.scope[:2],scope.account_id),scope.incarnation,thread)
    def check(cur,profile,route,*,write):
        if (route!=exact or str(profile.get("tenant_id"))!=scope.tenant_id or not enabled(env)
                or configured_receiver(env)!=scope):
            return False
        try:
            if profile.get("role")=="owner":
                key,actor=_authorized(cur,profile,scope,thread)
                if write:
                    current=_get(cur,key,lock=False)
                    return bool(current and current["state"]=="accepted" and current["operator_id"]==actor)
                return True
            subject=principal(cur,profile,scope.source_id,scope.account_id,scope.incarnation,receiver=scope)
            current=route_work(cur,subject,thread,expected_revision=rev)
            if write:
                return bool(work_enabled(env) and _writable(subject)
                            and current["state"]=="accepted" and current["operator_id"]==subject.actor)
            return True
        except TenantLinearError:
            return False
    return check


def worker_routes(*,member,canonical_origin,env=None):
    env=os.environ if env is None else env
    scope=configured_receiver(env) if enabled(env) else None
    if scope is None or not canonical_origin:
        return []
    from tenant_beinsystems_operator import OperatorError
    from tenant_dialog_company_set import endpoint
    from tenant_dialog_company_operator import chooser

    def result(status, **payload):
        return web.json_response(payload,status=status,headers={"Cache-Control":"private,no-store",
                                 "X-Content-Type-Options":"nosniff","Cross-Origin-Resource-Policy":"same-origin"})

    @with_capacity_response
    async def handler(request):
        origin=request.headers.get("Origin")
        if ((origin and origin.rstrip("/")!=canonical_origin.rstrip("/"))
                or request.headers.get("Sec-Fetch-Site")=="cross-site"
                or (request.method=="POST" and not origin)):
            return result(403,success=False,error="unavailable")
        try:
            profile=await session_io.run(member,request,owner_only=False)
            if not isinstance(profile,dict) or str(profile.get("tenant_id"))!=scope.tenant_id:
                return result(404,success=False,error="unavailable")
            if request.method=="GET":
                if len(request.query)!=len(set(request.query)):
                    return result(400,success=False,error="invalid_request")
                args=dict(request.query)
                if args.keys()!=_BASE or args["company_set"]!="1":
                    return result(400,success=False,error="invalid_request")
            else:
                if request.query_string or request.content_type!="application/json":
                    return result(400,success=False,error="invalid_request")
                body=bytearray()
                async for part in request.content.iter_chunked(1024):
                    body.extend(part)
                    if len(body)>4096:
                        return result(400,success=False,error="invalid_request")
                args=json.loads(body,object_pairs_hook=_object)
                if type(args) is not dict or not _BASE<=args.keys() or args["company_set"] is not True:
                    return result(400,success=False,error="invalid_request")
            _expected(args,profile)
            if (args["provider"],str(args["lead_id"]),args["channel_id"])!=("tiktok","0",scope.source_id):
                return result(404,success=False,error="unavailable")
            thread=_id(args["conversation_id"])
            route=dict(zip(("provider","lead_id","channel_id","conversation_id"),scoped_route(scope,thread)))
            proof=checker(scope,thread,env)
            if request.method=="GET":
                data=await session_io.run(lambda:endpoint(profile,**route,zernio_access=proof))
            else:
                extra=set(args)-_BASE
                action=args.get("action")
                if isinstance(action,str) and action in _ACTIONS and extra==_ACTIONS[action]|{"action"}:
                    changes={k:args[k] for k in extra}
                    data=await session_io.run(lambda:endpoint(profile,**route,**changes,zernio_access=proof))
                elif extra in ({"operator_search"},{"operator_account"},{"operator_account","selection_search"}):
                    select="operator_account" in args
                    term=args["operator_account" if select else "operator_search"]
                    # Existing chooser re-authorizes the exact route both before
                    # using Operator and under the final SQL transaction.
                    data=await session_io.run(lambda:chooser(profile,**route,term=term,choice=select,
                        selection_search=args.get("selection_search"),company_set=True,zernio_access=proof))
                else:
                    return result(400,success=False,error="invalid_request")
            return result(200,success=True,**data)
        except (TenantLinearError,OperatorError) as exc:
            return result(exc.status,success=False,error="unavailable")
        except LockNotAvailable:
            return result(409,success=False,error="conflict")
        except (ValueError,TypeError,KeyError,RecursionError):
            return result(400,success=False,error="invalid_request")
        except PostgresError:
            return result(503,success=False,error="unavailable")

    return [("GET",ENDPOINT,handler),("POST",ENDPOINT,handler)]
