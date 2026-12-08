"""Resolve an old task's proven customer to one live CRM contact (read only)."""
from collections import defaultdict
from uuid import UUID

from tenant_kommo_board_provenance import revisions
from tenant_kommo_local_state import join
from tenant_policy import TenantPolicy, positive_id


def _identity(value):
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value))
    except ValueError:
        return None


def _main_contact(lead):
    embedded = lead.get("_embedded")
    items = embedded.get("contacts") if isinstance(embedded, dict) else None
    if not isinstance(items, list):
        return 0
    candidates = [item for item in items if isinstance(item, dict) and positive_id(item.get("id"))]
    primary = [item for item in candidates if item.get("is_main") is True]
    if len(primary) == 1:
        return positive_id(primary[0]["id"])
    return positive_id(candidates[0]["id"]) if len(items) == len(candidates) == 1 else 0


def source_domains(cur, tenant):
    cur.execute("""SELECT account_domain AS domain FROM saas_tenant_integrations
       WHERE tenant_id=%s::uuid AND provider IN ('kommo','kommo_manual')
         AND coalesce(account_domain,'') <> ''""", (tenant,))
    return {item["domain"] for item in cur.fetchall()}


def origins(cur, profile, rows, retained, raw_tasks, overrides):
    """Return task ID => proven CRM contact UUID or explicit blank; no heuristics."""
    groups = defaultdict(list)
    for row in rows:
        ident = row["id"]
        if (ident in retained
                and not overrides.get(ident, {}).get("contact_selected")):
            groups[retained[ident][0]].append(row)
    if not groups:
        return {}
    from tenant_kommo_local_deal import project
    policy = TenantPolicy(profile)
    domains = source_domains(cur,profile["tenant_id"])
    cur.execute("SELECT to_regclass('saas_crm_relation_identities') IS NOT NULL AS ready")
    has_mapping = cur.fetchone()["ready"]
    result = {}
    for binding, tasks in groups.items():
        if domains and domains != {binding.account_id}:
            continue
        lead_tasks, direct = {}, {}
        for task in tasks:
            task_id = task["id"]
            raw = raw_tasks.get(task_id)
            if not isinstance(raw, dict) or str(raw.get("id")) != task_id or raw.get("source") == "connect":
                continue
            ident = positive_id(raw.get("entity_id"))
            if not 0 < ident < 2**63:
                continue
            if raw.get("entity_type") in ("leads",2,"2"):
                if (task.get("deal_readable") and str(ident)==str(task.get("kommo_lead_id"))
                        and policy.kommo_access() and policy.action_scope("deals","view") in (None,"all")):
                    lead_tasks[task_id] = ident
            elif raw.get("entity_type") in ("contacts",1,"1") and not task.get("kommo_lead_id"):
                direct[task_id] = ident
        if lead_tasks:
            overlay, args = join("leads",binding,"d")
            cur.execute(f"""SELECT d.tenant_id,d.kommo_lead_id,d.pipeline_id,d.status_id,d.raw,
                  local_kommo.value AS overlay FROM saas_crm_deals d {overlay}
                  WHERE d.tenant_id=%s::uuid AND d.kommo_lead_id=ANY(%s::bigint[]) AND d.deleted_at IS NULL""",
                (*args,binding.tenant_id,list(set(lead_tasks.values()))))
            deals = {row["kommo_lead_id"]: row for row in cur.fetchall()
                     if isinstance(row["raw"],dict) and row["raw"].get("source")!="connect"}
            proof = revisions(cur,binding.tenant_id,"leads",list(deals),binding,
                              {str(ident):row["raw"] for ident,row in deals.items()}) if deals else {}
            for task_id, ident in lead_tasks.items():
                proven = proof.get(str(ident))
                if not proven:
                    continue
                deal = deals[ident]
                value = deal["overlay"] or {}
                if not isinstance(value, dict):
                    continue
                if not (policy.can_read_kommo_chat(deal) and policy.can_read_kommo_chat(project(deal,value,proven))):
                    continue
                fields = value.get("deal_fields")
                if isinstance(fields,dict) and "contact_id" in fields:
                    result[task_id] = _identity(fields["contact_id"])
                elif contact := _main_contact(deal["raw"]):
                    if contact < 2**63:
                        direct[task_id] = contact
        if direct and has_mapping and policy.allows_action("customers","view"):
            cur.execute("""SELECT external_id,internal_id::text AS contact_id
                FROM saas_crm_relation_identities WHERE tenant_id=%s::uuid AND provider='kommo'
                AND account_id=%s AND connection_generation=%s AND entity_type='contact'
                AND external_id=ANY(%s::text[])""",
                (binding.tenant_id,binding.account_id,binding.connection_generation,
                 [str(ident) for ident in set(direct.values())]))
            mapped = {r["external_id"]: r["contact_id"] for r in cur.fetchall()}
            result.update({task_id:mapped[str(ident)] for task_id,ident in direct.items() if str(ident) in mapped})
    return result
