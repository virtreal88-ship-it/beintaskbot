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


def transfer_targets(profile):
    """Only current members with write access to this very TikTok source."""
    from tenant_platform_core import _connect
    from tenant_dialog_presence import is_transfer_online
    from tenant_scoped_access_store import read_access_profile
    if not source_access(profile,"update"):
        raise TenantLinearError("unavailable",404)
    tenant=profile["tenant_id"]
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""SELECT m.telegram_id,m.display_name
                   FROM saas_tenant_members m WHERE m.tenant_id=%s::uuid AND m.active AND m.telegram_id<>%s
                   ORDER BY m.display_name,m.telegram_id""",(tenant,profile["telegram_id"]))
        result=[]
        for row in cur.fetchall():
            target=read_access_profile(cur,tenant,row["telegram_id"],lock=False)
            if not target:continue
            target={**target,"tenant_id":tenant}
            if source_access(target,"update") and (profile["role"]=="owner" or
                    is_transfer_online(cur,tenant,row["telegram_id"],source_channel=None,lock=False,online_only=True)):
                result.append({"id":str(row["telegram_id"]),"name":row["display_name"] or str(row["telegram_id"])})
        return result


def contact_choices(tenant, actor, phone, name):
    """An explicit lookup in the current member's native contact scope."""
    import re
    from tenant_platform_core import _connect
    from tenant_crm_native_access import current_access, scoped_sql, CRMAccessError
    if (not isinstance(phone,str) or not re.fullmatch(r'\+[1-9][0-9]{6,14}',phone)
            or not isinstance(name,str) or len(name)>120):
        raise TenantLinearError('invalid_request',400)
    digits = phone[1:]
    variants = [digits,'00'+digits]
    if digits.startswith('994') and len(digits)==12:
        variants.extend((digits[3:],'0'+digits[3:]))
    try:
        with _connect() as conn, conn.cursor() as cur:
            profile = current_access(cur,tenant,actor,'customers','view')
            if not source_access(profile):
                raise TenantLinearError('unavailable',404)
            visible, args = scoped_sql(profile,'customers','view','c')
            editable, edit_args = scoped_sql(profile,'customers','update','c')
            # A name is used only when the operator searches for a contact with
            # a blank phone. Its name never establishes a match on its own.
            cur.execute(f"""SELECT c.id::text AS id,c.display_name AS name,
                    (btrim(c.phone)<>'') AS existing
                FROM saas_crm_native_contacts c WHERE c.tenant_id=%s::uuid
                AND c.archived_at IS NULL AND ({visible})
                AND (regexp_replace(c.phone,'[^0-9]','','g')=ANY(%s::text[])
                  OR (%s<>'' AND coalesce(btrim(c.phone),'')='' AND ({editable})
                      AND strpos(lower(c.display_name),lower(%s))>0))
                ORDER BY existing DESC,c.display_name,c.id LIMIT 50""",
                [tenant,*args,variants,name.strip(),*edit_args,name.strip()])
            return {'contacts':cur.fetchall(), 'can_create':TenantPolicy(profile).allows_action('customers','create')}
    except CRMAccessError as exc:
        raise TenantLinearError('contacts_unavailable',403) from exc


def set_members(cur, tenant, actor, source, ids, expected):
    if source != source_for(tenant):
        raise TenantLinearError("Источник TikTok недоступен.", 404)
    return save_external_source_members(cur, tenant, actor, policy_key(source), ids, expected)


def save_external_source_members(cur, tenant, actor, key, ids, expected, *, boolean_options=None):
    cur.execute("""INSERT INTO saas_tenant_workflow_policies (tenant_id,policy_key,value,updated_by)
        VALUES (%s::uuid,%s,'{}'::jsonb,%s) ON CONFLICT (tenant_id,policy_key) DO NOTHING""", (tenant,key,actor))
    cur.execute("""SELECT value FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s::uuid AND policy_key=%s FOR UPDATE""",(tenant,key))
    old = cur.fetchone()["value"] or {}
    if old.get("revision",0) != expected:
        raise TenantLinearError("Привязки источника уже изменились. Обновите список.",409)
    cur.execute("""SELECT telegram_id FROM saas_tenant_members WHERE tenant_id=%s::uuid
        AND telegram_id=ANY(%s::bigint[]) AND active ORDER BY telegram_id FOR SHARE""",(tenant,ids))
    if {r["telegram_id"] for r in cur.fetchall()} != set(ids):
        raise TenantLinearError("Сотрудник недоступен в этой компании.",403)
    value = {"employee_ids":ids,"revision":expected+1}
    for name,setting in (boolean_options or {}).items():
        value[name]=old.get(name) is True if setting is None else setting
    cur.execute("""UPDATE saas_tenant_workflow_policies SET value=%s::jsonb,updated_by=%s,updated_at=now()
        WHERE tenant_id=%s::uuid AND policy_key=%s""",(json.dumps(value),actor,tenant,key))
    return value

