"""Content-free tombstones for exact previously deleted Kommo message records."""
import hashlib
import json
from tenant_crm_native_access import CRMAccessError


def _digest(parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def identity(lead, external, raw):
    chat=raw.get('chat_id') if isinstance(raw,dict) else None
    provider_id=raw.get('id') if isinstance(raw,dict) else None
    if (type(lead) is not int or not 0<lead<2**63 or not isinstance(external,str)
            or not 0<len(external)<=500 or external!=external.strip()
            or not isinstance(chat,(str,int)) or isinstance(chat,bool)
            or not 0<len(str(chat))<=240 or str(chat)!=str(chat).strip()
            or not isinstance(provider_id,(str,int)) or isinstance(provider_id,bool) or str(provider_id)!=external
            or any(ord(c)<32 or ord(c)==127 for c in external+str(chat))):
        return None
    return lead,external,str(chat)


def marker(tenant,account,ref):
    lead,external,chat=ref
    return (_digest([tenant,'kommo',account,external]),
            _digest([tenant,'kommo',account,lead,external,chat]))


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_kommo_message_purge_markers(
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      account_external_digest TEXT NOT NULL CHECK(length(account_external_digest)=64),
      account_route_digest TEXT NOT NULL CHECK(length(account_route_digest)=64),
      PRIMARY KEY(tenant_id,account_external_digest,account_route_digest))""")


def connection_snapshot(tenant):
    """Get the existing credential-selection identity without reading credentials."""
    from tenant_platform_core import _connect
    from tenant_crm_sync_store import connection_id
    with _connect() as conn,conn.cursor() as cur:
        expected=connection_id(cur,tenant)
    if not expected:
        raise CRMAccessError('kommo_message_binding_unavailable',409)
    return expected


def filter_batch(cur, tenant, expected, rows):
    from tenant_crm_relation_identity import current_binding
    from tenant_crm_sync_store import connection_id
    if not isinstance(expected,str) or not expected:
        raise CRMAccessError('kommo_message_binding_unavailable',409)
    # Serialize with purge and provider connection changes before any message
    # writes. The proof comes from before the async provider read, not the UI.
    binding=current_binding(cur,tenant)
    if not binding or connection_id(cur,tenant,lock=True)!=expected:
        raise CRMAccessError('kommo_message_binding_changed',409)
    if any(str(row[5]).startswith('connect:') for row in rows):
        raise CRMAccessError('kommo_message_provider_conflict',409)
    from tenant_lead_purge_marker import skip_ids
    purged_leads=skip_ids(cur,tenant,[row[2] for row in rows],binding,lock=False)
    externals=[_digest([tenant,'kommo',binding.account_id,row[3]]) for row in rows]
    cur.execute("""SELECT account_external_digest,account_route_digest
      FROM saas_crm_kommo_message_purge_markers WHERE tenant_id=%s::uuid
      AND account_external_digest=ANY(%s::text[])""",(tenant,externals))
    seen={}
    for r in cur.fetchall():
        seen.setdefault(r['account_external_digest'],set()).add(r['account_route_digest'])
    accepted=[]
    for scope,row in zip(externals,rows):
        if scope not in seen:
            if row[2] not in purged_leads:
                accepted.append(row)
            continue
        ref=identity(row[2],row[3],json.loads(row[-1]))
        if not ref:
            raise CRMAccessError('kommo_message_tombstone_identity_ambiguous',409)
        if marker(tenant,binding.account_id,ref)[1] not in seen[scope]:
            # The cache's uniqueness key is tenant/external ID. A changed route
            # cannot prove a distinct provider message for the same account.
            raise CRMAccessError('kommo_message_tombstone_identity_ambiguous',409)
    return accepted
