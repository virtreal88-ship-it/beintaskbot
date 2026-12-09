"""Additional read-only authority for a task following its deal into the internal CRM."""
from dataclasses import asdict

from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import kommo_connected
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import enabled
from tenant_kommo_native_placement import NATIVE_PIPELINE, native_placement, ready

MAX_CANDIDATES = 4000


def _proved(row, binding, resource, prefix, identity):
    raw = row[prefix + "_raw"]
    if (not isinstance(raw, dict) or raw.get("source") == "connect"
            or str(raw.get("id")) != str(identity)):
        return False
    raw_digest = digest(raw)
    return (row[prefix + "_digest"] == raw_digest
            and row[prefix + "_revision"] == digest({
                "binding": asdict(binding), "resource": resource, "id": str(identity), "raw": raw_digest,
            }))


def visible_ids(cur, policy, legacy_where, legacy_args, *, task_id=None, deal_id=None):
    """Use the caller's repeatable-read snapshot, before filtering and paginating."""
    tenant = str(policy.profile["tenant_id"])
    configured = policy.member_settings.get("pipeline_ids")
    if (policy.privileged or not isinstance(configured, list) or not configured
            or not policy.kommo_task_access()
            or any(policy.action_scope(m, "view") not in (None, "all")
                   or not policy.allows_action(m, "view") for m in ("deals", "tasks"))
            or not enabled(tenant) or kommo_connected(cur, tenant) or not ready(cur)):
        return []
    from tenant_kommo_task_offline_archive import visible_sql

    pipelines = list({str(v) for v in configured if type(v) in (str, int) and str(v)})
    if not pipelines:
        return []
    extra, extra_args = "", []
    if task_id is not None:
        extra, extra_args = "AND saas_crm_tasks.kommo_task_id=%s", [int(task_id)]
    elif deal_id is not None:
        extra, extra_args = "AND d.kommo_lead_id=%s", [int(deal_id)]
    cur.execute(f"""SELECT saas_crm_tasks.kommo_task_id AS task_id,d.kommo_lead_id AS deal_id,
          saas_crm_tasks.raw AS task_raw,d.raw AS deal_raw,
          tp.raw_digest AS task_digest,tp.source_revision AS task_revision,
          dp.raw_digest AS deal_digest,dp.source_revision AS deal_revision,
          dp.account_id,dp.connection_generation,
          jsonb_build_object('native_placement',l.value->'native_placement') AS overlay
        FROM saas_crm_tasks
        JOIN saas_crm_deals d ON d.tenant_id=saas_crm_tasks.tenant_id
          AND d.kommo_lead_id=saas_crm_tasks.kommo_lead_id AND d.deleted_at IS NULL
        JOIN saas_crm_board_provenance dp ON (dp.tenant_id,dp.resource,dp.external_id)
          =(d.tenant_id,'leads',d.kommo_lead_id)
        JOIN saas_crm_board_provenance tp ON (tp.tenant_id,tp.resource,tp.external_id)
          =(saas_crm_tasks.tenant_id,'tasks',saas_crm_tasks.kommo_task_id)
          AND (tp.account_id,tp.connection_generation)=(dp.account_id,dp.connection_generation)
        JOIN saas_crm_kommo_local_state l ON (l.tenant_id,l.resource,l.external_id,l.account_id,l.connection_generation)
          =(dp.tenant_id,dp.resource,dp.external_id,dp.account_id,dp.connection_generation)
        JOIN saas_tenant_pipelines p ON p.tenant_id=l.tenant_id AND p.active AND {NATIVE_PIPELINE}
          AND p.pipeline_id=l.value->'native_placement'->>'pipeline_id'
        JOIN saas_tenant_pipeline_stages s ON s.tenant_id=p.tenant_id AND s.pipeline_id=p.pipeline_id
          AND s.stage_id=l.value->'native_placement'->>'stage_id'
        WHERE saas_crm_tasks.tenant_id=%s::uuid AND p.pipeline_id=ANY(%s::text[])
          AND s.settings->'visible' IS DISTINCT FROM 'false'::jsonb
          AND lower(trim(s.name)) NOT IN ('неразобранное','unsorted')
          AND saas_crm_tasks.raw->>'entity_type' IN ('leads','2')
          AND saas_crm_tasks.raw->>'entity_id'=d.kommo_lead_id::text
          AND {visible_sql()} AND ({legacy_where}) IS NOT TRUE {extra}
        LIMIT %s""", [tenant,pipelines,*legacy_args,*extra_args,MAX_CANDIDATES+1])
    rows = cur.fetchall()
    # Unavailable evidence must never widen the original scope.
    if len(rows) > MAX_CANDIDATES:
        return []
    result = []
    for row in rows:
        try:
            binding = ProviderBinding(tenant, "kommo", row["account_id"], row["connection_generation"])
        except ValueError:
            continue
        if (native_placement(row["overlay"]) and _proved(row,binding,"leads","deal",row["deal_id"])
                and _proved(row,binding,"tasks","task",row["task_id"])):
            result.append(int(row["task_id"]))
    return result
