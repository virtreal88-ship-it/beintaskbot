"""Read-only authority for exact legacy Kommo threads after their deal is purged."""
import os
import re
from tenant_crm_relation_identity import connection_binding
from tenant_kommo_board_provenance import digest


def enabled(tenant):
    return bool(tenant and str(tenant)==os.environ.get('CRM_RETAINED_KOMMO_CHAT_TENANT','').strip())


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_retained_kommo_chat_scope (
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      lead_id BIGINT NOT NULL CHECK(lead_id>0), account_domain TEXT NOT NULL,
      source_revision TEXT NOT NULL CHECK(length(source_revision)=64),
      read_generation TEXT NULL,
      pipeline_id BIGINT NOT NULL CHECK(pipeline_id>0),
      status_id BIGINT NOT NULL CHECK(status_id>0),
      creator_id BIGINT NOT NULL CHECK(creator_id>=0),
      PRIMARY KEY (tenant_id,lead_id))""")


def _connections(cur, tenant):
    # Callers hold fresh tenant membership/tenant row locks. Lock both extant
    # bindings so a concurrent reconnect cannot switch their authorized source.
    cur.execute("""SELECT provider,status,account_domain,connected_at
      FROM saas_tenant_integrations WHERE tenant_id=%s::uuid
       AND provider IN ('kommo','kommo_manual') ORDER BY provider FOR SHARE""",(tenant,))
    return cur.fetchall()


def _binding(cur, tenant, account):
    rows=_connections(cur,tenant)
    live=[r for r in rows if r['status']=='connected']
    if live:
        if any(r['account_domain']!=account for r in live):
            raise ValueError('retained_chat_account_changed')
        selected=connection_binding(tenant,live[0])
        if not selected:
            raise ValueError('retained_chat_account_unproved')
        return selected
    # Retained signed proof may support a disconnected history read. Any
    # contradictory retained identity denies; don't reuse it on reconnect.
    if any(r['account_domain'] and r['account_domain']!=account for r in rows):
        raise ValueError('retained_chat_account_changed')
    return None


def _readable_channel(cur, tenant, lead, *, require_messages):
    cur.execute("""SELECT NOT EXISTS(SELECT 1 FROM saas_connect_conversations
       WHERE tenant_id=%s::uuid AND lead_id=%s) AS legacy_only,
       EXISTS(SELECT 1 FROM saas_crm_messages WHERE tenant_id=%s::uuid
          AND kommo_lead_id=%s AND channel NOT LIKE 'connect:%%') AS retained""",
          (tenant,lead,tenant,lead))
    row=cur.fetchone()
    return row['legacy_only'] and (row['retained'] or not require_messages)


def capture(cur, tenant, actor, *, lead, account, revision):
    """Called by a future verified purge, in the same DB transaction as deletion.

    No API, own commit, or credential/provider access. Source must still exist.
    """
    if (not enabled(tenant) or type(actor) is not int or actor<=0
            or type(lead) is not int or not 1<=lead<2**63
            or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.kommo\.com',account)
            or not re.fullmatch(r'[0-9a-f]{64}',revision)):
        raise ValueError('retained_chat_scope_invalid')
    cur.execute("""SELECT 1 FROM saas_tenants t JOIN saas_tenant_members m
       ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
       WHERE t.id=%s::uuid AND t.status='active' AND t.owner_telegram_id=%s
       AND m.role='owner' AND m.active FOR UPDATE OF t FOR SHARE OF m""",(tenant,actor))
    if not cur.fetchone():
        raise ValueError('retained_chat_owner_unproved')
    binding=_binding(cur,tenant,account)
    cur.execute("""SELECT d.pipeline_id,d.status_id,d.raw,b.account_id,b.raw_digest,b.source_revision
       FROM saas_crm_deals d JOIN saas_crm_board_provenance b ON b.tenant_id=d.tenant_id
        AND b.resource='leads' AND b.external_id=d.kommo_lead_id
       WHERE d.tenant_id=%s::uuid AND d.kommo_lead_id=%s AND d.deleted_at IS NULL
       FOR UPDATE OF d FOR SHARE OF b""",(tenant,lead))
    r=cur.fetchone()
    if (not r or r['account_id']!=account or r['source_revision']!=revision
            or not isinstance(r['raw'],dict) or r['raw'].get('source')=='connect'
            or digest(r['raw'])!=r['raw_digest'] or r['pipeline_id']<=0 or r['status_id']<=0
            or not _readable_channel(cur,tenant,lead,require_messages=True)):
        raise ValueError('retained_chat_source_unproved')
    from tenant_policy import positive_id
    creator=positive_id(r['raw'].get('created_by_id') or r['raw'].get('created_by'))
    if creator>=2**63:
        raise ValueError('retained_chat_source_unproved')
    cur.execute("""INSERT INTO saas_crm_retained_kommo_chat_scope
       (tenant_id,lead_id,account_domain,source_revision,read_generation,pipeline_id,status_id,creator_id)
       VALUES (%s::uuid,%s,%s,%s,%s,%s,%s,%s)""",
       (tenant,lead,account,revision,binding.connection_generation if binding else None,
        r['pipeline_id'],r['status_id'],creator))


def authorize_read(cur, tenant, policy, lead, *, attachment=False):
    """Return the authorized host only for read routes; never a deal object."""
    if not enabled(tenant) or str(policy.profile.get('tenant_id'))!=tenant:
        return None
    cur.execute("""SELECT to_regclass('saas_crm_retained_kommo_chat_scope') IS NOT NULL AS ready""")
    if not cur.fetchone()['ready']:
        return None
    cur.execute("""SELECT * FROM saas_crm_retained_kommo_chat_scope s
        WHERE tenant_id=%s::uuid AND lead_id=%s AND NOT EXISTS (
          SELECT 1 FROM saas_crm_deals d WHERE d.tenant_id=s.tenant_id AND d.kommo_lead_id=s.lead_id)
        FOR SHARE OF s""",(tenant,lead))
    row=cur.fetchone()
    if not row or not _readable_channel(cur,tenant,lead,require_messages=False):
        return None
    try:
        binding=_binding(cur,tenant,row['account_domain'])
    except ValueError:
        return None
    if binding and binding.connection_generation!=row['read_generation']:
        return None
    if attachment and not binding:
        return None
    descriptor={'tenant_id':tenant,'pipeline_id':row['pipeline_id'],'status_id':row['status_id'],
                'raw':{'created_by_id':row['creator_id']}}
    return row['account_domain'] if policy.can_read_kommo_chat(descriptor) else None
