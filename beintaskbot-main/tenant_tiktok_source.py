"""Explicit account-to-employee assignment for the native TikTok inbox."""
import json
import os
from uuid import UUID

from tenant_linear_policy import TenantLinearError
from tenant_policy import TenantPolicy
from tenant_scoped_access import ACTIVE_TENANT_STATUSES


def source_for(tenant):
    if (os.getenv("TIKTOK_PILOT_ENABLED") != "1" or os.getenv("TIKTOK_STAFF_ENABLED","1") != "1"
            or not tenant or str(tenant) != os.getenv("TIKTOK_PILOT_TENANT_ID")):
        return None
    try:
        return str(UUID(os.environ["TIKTOK_PILOT_ACCOUNT_ID"]))
    except (KeyError, ValueError):
        return None


def policy_key(source):
    return "tiktok_dialog_source_" + source


def source_access(profile, action="view"):
    source = source_for(profile.get("tenant_id") if profile else None)
    if not source or profile.get("active") is False or profile.get("tenant_status","active") not in ACTIVE_TENANT_STATUSES:
        return False
    if profile.get("role") == "owner":
        return True
    policy = TenantPolicy(profile)
    config = policy.policies.get(policy_key(source)) or {}
    return (isinstance(config,dict) and isinstance(config.get("employee_ids"),list)
            and int(profile["telegram_id"]) in config["employee_ids"]
            and policy.allows_action("dialogs", "view") and policy.allows_action("dialogs", action))


def card_source(profile):
    source = source_for(profile["tenant_id"])
    if not source:
        return None
    config = TenantPolicy(profile).policies.get(policy_key(source)) or {}
    return {"provider":"tiktok", "source_id":source, "name":"TikTok", "active":True,
            "employee_ids":config.get("employee_ids", []), "revision":config.get("revision", 0)}


def set_members(cur, tenant, actor, source, ids, expected):
    if source != source_for(tenant):
        raise TenantLinearError("Источник TikTok недоступен.", 404)
    key = policy_key(source)
    cur.execute("""INSERT INTO saas_tenant_workflow_policies (tenant_id,policy_key,value,updated_by)
        VALUES (%s::uuid,%s,'{}'::jsonb,%s) ON CONFLICT (tenant_id,policy_key) DO NOTHING""", (tenant,key,actor))
    cur.execute("""SELECT value FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s::uuid AND policy_key=%s FOR UPDATE""",(tenant,key))
    old = cur.fetchone()["value"] or {}
    if old.get("revision",0) != expected:
        raise TenantLinearError("Привязки TikTok уже изменились. Обновите список.",409)
    cur.execute("""SELECT telegram_id FROM saas_tenant_members WHERE tenant_id=%s::uuid
        AND telegram_id=ANY(%s::bigint[]) AND active ORDER BY telegram_id FOR SHARE""",(tenant,ids))
    if {r["telegram_id"] for r in cur.fetchall()} != set(ids):
        raise TenantLinearError("Сотрудник недоступен в этой компании.",403)
    value = {"employee_ids":ids,"revision":expected+1}
    cur.execute("""UPDATE saas_tenant_workflow_policies SET value=%s::jsonb,updated_by=%s,updated_at=now()
        WHERE tenant_id=%s::uuid AND policy_key=%s""",(json.dumps(value),actor,tenant,key))
    return value

