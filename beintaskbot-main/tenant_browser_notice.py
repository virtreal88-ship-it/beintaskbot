"""Resolve a browser notification against the current tenant, employee and device."""
import hmac
import re
import uuid
from urllib.parse import urlencode

from tenant_account_store import lock_browser_session
from tenant_crm_notice_store import connection_id, hydrate, incoming_route, source_eligible
from tenant_platform import _connect
from tenant_push_binding import audience_key
from tenant_linear_policy import TenantLinearError
from tenant_scoped_access_store import read_access_profile

_HEX = re.compile("[a-f0-9]{64}")
_EMPTY = {"notice": None}


def resolve(profile, *, device_id=None, audience=None, message_id=None, scope=None,
            click=False, browser_session=..., binding=None):
    if binding:
        tenant, actor = binding["tenant_id"], binding["actor_id"]
        if click or not audience or (browser_session not in (..., None) and
                (browser_session["tenant_id"], browser_session["actor_id"]) != (tenant, actor)):
            return _EMPTY
    elif profile and profile.get("active") is True and profile.get("tenant_status") == "active":
        tenant, actor = str(profile["tenant_id"]), int(profile["telegram_id"])
    else:
        return _EMPTY
    current_scope = f"{tenant}:{actor}"
    if actor <= 0 or (scope is not None and scope != current_scope):
        return _EMPTY
    if audience is not None:
        if (not isinstance(device_id, str) or not _HEX.fullmatch(device_id)
                or not isinstance(audience, str) or not _HEX.fullmatch(audience)
                or not hmac.compare_digest(audience, audience_key(tenant, actor, device_id))):
            return _EMPTY
    elif scope is None or message_id is None:
        return _EMPTY
    message = uuid.UUID(message_id) if message_id is not None else None
    with _connect() as conn, conn.cursor() as cur:
        if binding:
            # A grant can outlive the login timeout, but password/account recovery
            # and any explicit session revocation still invalidate it.
            cur.execute("""SELECT 1 FROM saas_tenant_browser_sessions s
                WHERE s.id=%s::uuid AND s.tenant_id=%s::uuid AND s.actor_id=%s AND s.revoked_at IS NULL
                  AND NOT EXISTS (SELECT 1 FROM saas_auth_users a WHERE a.actor_id=s.actor_id
                    AND (a.disabled_at IS NOT NULL OR a.status<>'active'))
                FOR SHARE OF s""", (binding["session_id"], tenant, actor))
            if not cur.fetchone():
                return _EMPTY
            profile = read_access_profile(cur, tenant, actor)
            if not profile or profile["tenant_status"] != "active":
                return _EMPTY
        elif browser_session is not ... and not lock_browser_session(cur, browser_session, tenant, actor):
            return _EMPTY
        if audience is not None:
            cur.execute("""SELECT 1 FROM saas_member_push_devices b JOIN saas_push_devices p USING(endpoint_hash)
                WHERE b.tenant_id=%s::uuid AND b.telegram_id=%s AND b.endpoint_hash=%s
                  AND b.active AND p.owner_telegram_id=b.telegram_id""", (tenant, actor, device_id))
            if not cur.fetchone():
                return _EMPTY
        if message is None:
            return {"notice": {"scope": current_scope}}
        cur.execute("""SELECT m.id,m.kommo_lead_id,m.channel,m.direction,
                jsonb_build_object('channelId',m.raw->>'channelId','conversationId',m.raw->>'conversationId') AS raw,
                e.payload
            FROM saas_crm_messages m JOIN LATERAL (
                SELECT payload FROM saas_crm_notice_events e
                WHERE e.tenant_id=m.tenant_id AND e.kind='message' AND e.event='incoming_message'
                  AND e.source_key=m.external_id AND e.created_at>=now()-(%s*interval '1 minute')
                ORDER BY e.created_at DESC LIMIT 1
            ) e ON TRUE
            WHERE m.tenant_id=%s::uuid AND m.id=%s AND m.direction='incoming'""",
            (1440 if click else 10, tenant, message))
        row = cur.fetchone()
        if not row:
            return _EMPTY
        if str(row.get("channel") or "").startswith("connect:"):
            row = {**row, "tenant_id": tenant}
        else:
            row = hydrate(cur, tenant, "message", row)
            if row["payload"].get("connection") != connection_id(cur, tenant):
                return _EMPTY
        try:
            route = incoming_route(cur, row)
            recorded_route = row["payload"].get("connect_dialog")
            if (not route or (recorded_route and recorded_route != route)
                    or not source_eligible(cur, profile, "incoming_message", row, "push")):
                return _EMPTY
        except TenantLinearError:
            return _EMPTY
        notice = {"scope": current_scope}
        if click:
            notice["url"] = "/app?" + urlencode({"view": "dialogs", "open_dialog": "1", **route})
        return {"notice": notice}
