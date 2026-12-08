"""Content-free replay fence for exactly purged Kommo leads."""
from tenant_task_purge_marker import _hash, lock_tenant


def marker(tenant, account, ident):
    ident=int(ident)
    if not 1<=ident<2**63 or not account:
        raise ValueError('invalid_lead_purge_identity')
    return (_hash('crm-lead-purge-id-v1',tenant,ident),
            _hash('crm-lead-purge-account-v1',tenant,account,ident))


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_lead_purge_markers (
       tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
       lead_digest TEXT NOT NULL CHECK(length(lead_digest)=64),
       account_lead_digest TEXT NOT NULL CHECK(length(account_lead_digest)=64),
       PRIMARY KEY(tenant_id,lead_digest,account_lead_digest))""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_crm_lead_purge_account_digest_idx
       ON saas_crm_lead_purge_markers(tenant_id,account_lead_digest)""")


def ready(cur):
    cur.execute("SELECT to_regclass('saas_crm_lead_purge_markers') IS NOT NULL AS lead_marker_ready")
    return (cur.fetchone() or {}).get('lead_marker_ready') is True


def skip_ids(cur,tenant,ids,binding=None,*,lock=True):
    """Use with the same tenant lock taken by the purge transaction."""
    ids={int(i) for i in ids}
    if not ids or not ready(cur):
        return set()
    if lock:
        lock_tenant(cur,tenant)
    if binding is None:
        keys={marker(tenant,'unbound',i)[0]:i for i in ids}
        field='lead_digest'
    else:
        if str(binding.tenant_id)!=str(tenant) or binding.provider!='kommo':
            raise ValueError('invalid_lead_purge_binding')
        keys={marker(tenant,binding.account_id,i)[1]:i for i in ids}
        field='account_lead_digest'
    cur.execute(f"""SELECT {field} AS key FROM saas_crm_lead_purge_markers
        WHERE tenant_id=%s::uuid AND {field}=ANY(%s::text[])""",(tenant,list(keys)))
    return {keys[row['key']] for row in cur.fetchall()}
