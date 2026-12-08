"""Minimal, account-scoped, content-free blocks for physically removed tasks."""
from hashlib import sha256
import os


def purge_enabled(tenant):
    return bool(tenant and str(tenant) == os.environ.get("CRM_COMPLETED_TASK_PURGE_TENANT", "").strip())


def _hash(*parts):
    encoded = b"".join(len(part).to_bytes(4, "big") + part for part in (str(item).encode() for item in parts))
    return sha256(encoded).hexdigest()


def marker(tenant, account, ident):
    ident = int(ident)
    if ident <= 0 or not account:
        raise ValueError("invalid task purge identity")
    return _hash("crm-task-purge-id-v1", tenant, ident), _hash("crm-task-purge-account-v1", tenant, account, ident)


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_task_purge_markers (
       tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
       task_digest TEXT NOT NULL CHECK(length(task_digest)=64),
       account_task_digest TEXT NOT NULL CHECK(length(account_task_digest)=64),
       PRIMARY KEY(tenant_id,task_digest,account_task_digest))""")


def ready(cur):
    cur.execute("SELECT to_regclass('saas_crm_task_purge_markers') IS NOT NULL AS ready")
    return cur.fetchone()["ready"] is True


def lock_tenant(cur, tenant):
    cur.execute("SELECT id FROM saas_tenants WHERE id=%s::uuid FOR UPDATE", (tenant,))
    if not cur.fetchone():
        raise ValueError("task purge tenant unavailable")


def skip_ids(cur, tenant, ids, observation_binding=None):
    """Use under a tenant write fence. Unbound writers cannot prove an exception."""
    ids = {int(ident) for ident in ids}
    if not ids or not ready(cur):
        return set()
    if observation_binding is None:
        key = {marker(tenant, "unbound", ident)[0]: ident for ident in ids}
        column = "task_digest"
    else:
        if str(observation_binding.tenant_id) != str(tenant) or observation_binding.provider != "kommo":
            raise ValueError("invalid task purge observation")
        key = {marker(tenant, observation_binding.account_id, ident)[1]: ident for ident in ids}
        column = "account_task_digest"
    cur.execute(f"SELECT {column} AS key FROM saas_crm_task_purge_markers WHERE tenant_id=%s::uuid AND {column}=ANY(%s::text[])",
                (tenant, list(key)))
    return {key[row["key"]] for row in cur.fetchall()}
