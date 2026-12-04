"""Short-lived read confirmation, independent of a history projection."""
import hashlib
import json
import os
from uuid import UUID

from aiohttp import web

from tenant_ai_agents_api import _expected, _origin
from tenant_browser_calls_api import body
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import CapacityUnavailable, dialog_access_io

WINDOW_MS = 15000
HEADERS = {"Cache-Control": "private, no-store", "Vary": "Cookie", "X-Content-Type-Options": "nosniff"}
PROVIDERS = {"connect", "tiktok", "instagram"}


def enabled_providers(profile):
    """Explicit tenant and provider opt-in; no deploy enables a tenant implicitly."""
    tenant = str((profile or {}).get("tenant_id") or "")
    if not tenant:
        return []
    enabled = set()
    if tenant in os.getenv("DIALOG_READ_ACCESS_TENANTS", "").split(","):
        enabled.update(PROVIDERS.intersection(os.getenv("DIALOG_READ_ACCESS_PROVIDERS", "").split(",")))
    for provider in ("instagram", "tiktok"):
        if tenant in os.getenv(f"DIALOG_READ_ACCESS_{provider.upper()}_TENANTS", "").split(","):
            enabled.add(provider)
    return sorted(enabled)


def groups_enabled(profile):
    """Group history contains multiple sources and has a separate tenant rollout."""
    return (bool(profile) and 'connect' in enabled_providers(profile)
            and str(profile.get('tenant_id')) in set(os.getenv('DIALOG_READ_ACCESS_GROUP_TENANTS', '').split(',')))


def normalize(route):
    if not isinstance(route, dict) or set(route) != {"provider", "channel_id", "conversation_id", "lead_id"}:
        raise ValueError("route")
    provider, thread, lead = route["provider"], route["conversation_id"], route["lead_id"]
    if (provider not in PROVIDERS or not isinstance(thread, str) or not 1 <= len(thread) <= (512 if provider == "instagram" else 200)
            or any(ord(char) < 33 for char in thread)
            or type(lead) is not int or not 0 <= lead < 2**63 or (lead == 0) != (provider in {"tiktok", "instagram"})):
        raise ValueError("route")
    return dict(provider=provider, channel_id=str(UUID(route["channel_id"])), conversation_id=thread, lead_id=lead)


def scope_key(tenant, route, generation=""):
    return hashlib.sha256(json.dumps([str(tenant),route["provider"],route["channel_id"],
        route["conversation_id"],route["lead_id"],generation],separators=(",",":")).encode()).hexdigest()


def group_scope_key(tenant, route, channels):
    # Bind a cached group transcript to *all* sources used to build it.
    # None is the legacy unrestricted case, distinct from an empty list.
    return scope_key(tenant, route, json.dumps(['group-v1', None if channels is None else sorted(channels)], separators=(',', ':')))


def connect_confirmation(profile, route):
    from tenant_platform_core import _connect
    from tenant_operator_access import access
    from tenant_dialog_access import sql_filter, allowed_channels
    from tenant_dialog_lifecycle import require_access, visibility_sql

    with _connect() as conn, conn.cursor() as cur:
        # No advisory route lock or member/source row locks that can queue
        # behind history. All checks see one snapshot; the client charges the
        # entire request time against the same 15-second validity.
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tenant, actor, policy = access(cur, profile, snapshot_view=True)
        predicate = sql_filter(policy, "'connect'", "c.connect_channel_id::text")
        visible = visibility_sql(cur, policy, "'connect'", "c.connect_channel_id::text", "c.conversation_id")
        cur.execute("""SELECT c.conversation_kind,
          EXISTS(SELECT 1 FROM saas_connect_dialog_links l
            WHERE l.tenant_id=c.tenant_id AND l.channel_id=c.connect_channel_id AND l.active
              AND (l.canonical_id=c.conversation_id OR l.source_id=c.conversation_id)) AS linked
          FROM saas_connect_conversations c JOIN saas_connect_channels ch
            ON ch.tenant_id=c.tenant_id AND ch.connect_channel_id=c.connect_channel_id
          WHERE c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid
            AND c.conversation_id=%s AND c.lead_id=%s AND (""" + predicate + """) AND (""" + visible + ")",
            (tenant, route["channel_id"], route["conversation_id"], route["lead_id"]))
        row=cur.fetchone()
        if not row:
            raise TenantLinearError("dialog_unavailable", 404)
        from tenant_ai_group_coordination import group_jid
        is_group=bool(group_jid(route['conversation_id']))
        if (row['linked'] or (not is_group and route['conversation_id'].endswith('@g.us'))
                or (is_group and (not groups_enabled(profile) or row['conversation_kind'] != 'group'))
                or (not is_group and row['conversation_kind'] not in ('', 'contact'))):
            raise TenantLinearError("legacy_route", 409)
        require_access(cur,tenant,actor,"connect",route["channel_id"],route["conversation_id"],
                       owner=policy.profile.get("role")=="owner",snapshot_view=True)
        if is_group:
            channels=allowed_channels(cur,tenant,policy,conversation=route['conversation_id'],snapshot_view=True)
            if channels is None:
                raise TenantLinearError('legacy_route', 409)
            return group_scope_key(tenant, route, channels)
        return scope_key(tenant, route)


async def tiktok_confirmation(profile, route, *, include_revision=False):
    # The private proof route reads only the gateway journal; it does not
    # start Chromium, contact TikTok, read messages or trust a client-supplied generation.
    from tenant_external_dialog_route import verify
    try:
        proof = await verify(profile, route, timeout=1.5)
    except TenantLinearError as error:
        if str(error) in ("external_route_unproven", "external_source_unproven"):
            raise TenantLinearError("legacy_route", 409) from error
        raise
    revision=proof["source_revision"]
    scope=scope_key(profile["tenant_id"],route,revision)
    return (scope,revision) if include_revision else scope


def instagram_work_confirmation(profile, route, proof):
    from tenant_instagram_source import allowed, source_for
    from tenant_instagram_work import MATCH, route_key, _visible
    from tenant_platform_core import _connect
    from tenant_scoped_access_store import read_access_profile

    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tenant,actor=profile["tenant_id"],profile["telegram_id"]
        current=read_access_profile(cur,tenant,actor)
        if not allowed(current) or source_for(tenant)!=route["channel_id"]:
            raise TenantLinearError("dialog_unavailable",404)
        key=route_key(current,route["conversation_id"],proof.get("peer"),proof.get("generation"))
        cur.execute("SELECT state,operator_id FROM saas_instagram_dialog_work w WHERE "+MATCH,key)
        if not _visible(current,cur.fetchone() or {}):
            raise TenantLinearError("dialog_unavailable",404)
        return scope_key(tenant,route,key[-1])


async def instagram_confirmation(profile, route):
    from aiohttp import ClientSession, ClientTimeout
    from tenant_instagram_api import target
    from tenant_instagram_source import allowed, source_for

    if not allowed(profile) or source_for(profile["tenant_id"])!=route["channel_id"]:
        raise TenantLinearError("dialog_unavailable",404)
    url,headers=target(profile,"dialogs")
    async with ClientSession(timeout=ClientTimeout(total=1.5),trust_env=False) as client:
        async with client.get(url,params={"read_scope":route["conversation_id"]},headers=headers,allow_redirects=False) as remote:
            if remote.status==404:
                raise TenantLinearError("dialog_unavailable",404)
            if remote.status!=200:
                raise TenantLinearError("access_unavailable",503)
            proof=await remote.json()
    if not isinstance(proof,dict) or proof.get("provider")!="instagram" or proof.get("thread")!=route["conversation_id"]:
        raise TenantLinearError("legacy_route",409)
    if not proof.get("peer"):
        raise TenantLinearError("legacy_route",409)
    return await dialog_access_io.run(instagram_work_confirmation,profile,route,proof)


def handler(member, origin, logger):
    def answer(code, status, **fields):
        return web.json_response({"error": code, **fields} if code else fields, status=status, headers=HEADERS)

    async def handle(request):
        try:
            _origin(request, origin)
            if request.content_type != "application/json":
                return answer("invalid_request", 400)
            data=json.loads(await body(request, 2048))
            if not isinstance(data,dict) or set(data)!={"route","expected_tenant_id","expected_user_id"}:
                return answer("invalid_request",400)
            route=normalize(data["route"])
            profile=await dialog_access_io.run(member, request)
            if not profile or profile.get("active") is not True:
                return answer("authentication_required",401)
            _expected(data,profile)
            if route["provider"] not in enabled_providers(profile):
                return answer("disabled",409)
            extras={}
            if route["provider"]=="connect":
                scope=await dialog_access_io.run(connect_confirmation,profile,route)
            elif route["provider"]=="instagram":
                scope=await instagram_confirmation(profile,route)
            else:
                scope,revision=await tiktok_confirmation(profile,route,include_revision=True)
                extras["route_revision"]=revision
                # Do not deliver a journal result after a membership/source change.
                from tenant_tiktok_source import source_access, source_for
                current=await dialog_access_io.run(member,request)
                if (not current or current.get("active") is not True
                        or not source_access(current) or source_for(current["tenant_id"])!=route["channel_id"]):
                    return answer("dialog_unavailable",404)
                _expected(data,current)
            return answer(None,200,scope=scope,read_window_ms=WINDOW_MS,**extras)
        except TenantLinearError as error:
            if error.status in (403,404):return answer("dialog_unavailable",error.status)
            if error.status==409 and str(error)=="legacy_route":return answer("legacy_route",409)
            if error.status==409:return answer("scope_changed",409)
            return answer("access_unavailable",503 if error.status>=500 else error.status)
        except CapacityUnavailable:
            return answer("access_unavailable",503)
        except (ValueError, TypeError, AttributeError):
            return answer("invalid_request",400)
        except Exception:
            if logger:
                logger.warning("Dedicated dialog access check unavailable", exc_info=True)
            return answer("access_unavailable",503)
    return handle
