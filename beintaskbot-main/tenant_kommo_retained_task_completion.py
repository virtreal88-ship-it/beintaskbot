"""Exact-account proof and per-record authority for detached local completion."""
from tenant_kommo_board_provenance import digest, require
from tenant_kommo_task_offline import lookup
from tenant_kommo_task_offline_archive import _allowed


def completion_revision(profile, row, binding, proof, overlay):
    return digest(['retained-kommo-task-complete-v1', str(profile['telegram_id']),
                   vars(binding), str(row['kommo_task_id']), proof, overlay,
                   bool(row['completed']), bool((row.get('raw') or {}).get('is_completed'))])


def project_completion(cur, profile, row, info):
    binding, proof, overlay, writable = info
    if writable and _allowed(cur, profile, row, binding, action='update'):
        row['offline_completion_revision'] = completion_revision(profile, row, binding, proof, overlay)


def authority(cur, profile, task_id):
    from tenant_task_flow import TaskFlowError, _require_schema, _rows

    _require_schema(cur.connection)
    tenant = str(profile['tenant_id'])
    cur.execute("""SELECT kommo_task_id, kommo_lead_id, completed, text, raw,
      encode(sha256(convert_to(raw::text, 'UTF8')), 'hex') AS cache_sha256
      FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=%s FOR UPDATE""",
                (tenant, task_id))
    row = cur.fetchone()
    info = lookup(cur, profile, [row], known_offline=True).get(str(task_id)) if row else None
    if not info or not _allowed(cur, profile, row, info[0], action='update'):
        raise TaskFlowError('task_forbidden', 403)
    if not _rows(cur, profile, 'kommo', task_id=str(task_id)):
        raise TaskFlowError('task_forbidden', 403)
    binding, proof, _, _ = info
    require(cur, binding, 'tasks', task_id, proof)
    return row, info, row['cache_sha256']


def projection_join():
    return """ LEFT JOIN LATERAL (
      SELECT overlay.value FROM saas_crm_board_provenance proof
      JOIN saas_crm_kommo_local_state overlay
        ON (overlay.tenant_id, overlay.resource, overlay.external_id,
            overlay.account_id, overlay.connection_generation)
         = (proof.tenant_id, proof.resource, proof.external_id,
            proof.account_id, proof.connection_generation)
      WHERE proof.tenant_id=saas_crm_tasks.tenant_id
        AND proof.resource='tasks' AND proof.external_id=saas_crm_tasks.kommo_task_id
        AND overlay.value->'completed'='true'::jsonb
        AND overlay.value->>'completion_source_revision'=proof.source_revision
        AND overlay.value->>'completion_cache_sha256'=
            encode(sha256(convert_to(saas_crm_tasks.raw::text, 'UTF8')), 'hex')
    ) retained_completion ON TRUE """
