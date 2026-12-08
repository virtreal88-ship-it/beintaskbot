"""Owner-authorized import of already fetched Kommo deal notes.

Does not connect to Kommo, alter source credentials, mutate provider data,
or create client/deal records. Caller must obtain the one-time export using
the matching authenticated Kommo account. No note bodies are logged.
"""
import re
from collections import defaultdict

from tenant_crm_native_access import CRMAccessError, current_access
from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_kommo_board_provenance import digest
from tenant_kommo_local_state import audit, enabled, write
from tenant_kommo_placed_deal_notes import proven_moved_leads

_HOST = re.compile(r"[a-z0-9][a-z0-9-]{0,62}\.kommo\.com")
_MAX_BATCH = 200
_MAX_LEAD_NOTES = 1500


def _number(value, *, optional=False):
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Kommo record ID is invalid")
    val = str(value)
    if not re.fullmatch(r"[1-9][0-9]{0,18}", val) or int(val) >= 2**63:
        raise ValueError("Kommo record ID is invalid")
    return int(val)


def _stamp(value):
    if value is None:
        return None
    if type(value) is not int or not 0 <= value < 4102444800:
        raise ValueError("Kommo note timestamp is invalid")
    return value


def normalize(records):
    if not isinstance(records, list) or not 1 <= len(records) <= _MAX_BATCH:
        raise ValueError("Kommo note batch size is invalid")
    batch = defaultdict(dict)
    for row in records:
        if not isinstance(row, dict) or set(row) - {
            "lead_id","note_id","text","created_at","updated_at","author_id","note_type"
        }:
            raise ValueError("Kommo note fields are invalid")
        if row.get("note_type","common") != "common":
            raise ValueError("Only plain-text deal notes may be imported")
        lead = _number(row.get("lead_id"))
        ident = str(_number(row.get("note_id")))
        body = row.get("text")
        if not isinstance(body, str) or not body.strip() or len(body) > 10000 or chr(0) in body:
            raise ValueError("Kommo note body is invalid")
        note={"id":ident,"text":body,"created_at":_stamp(row.get("created_at")),
              "updated_at":_stamp(row.get("updated_at")),"created_by":(None if row.get("author_id")==0 else _number(row.get("author_id"),optional=True))}
        if ident in batch[lead] and batch[lead][ident] != note:
            raise ValueError("Conflicting duplicate Kommo note")
        batch[lead][ident] = note
    return batch


def import_batch(conn, tenant, actor, account, records, *, dry_run=True, expected_binding=None, expected_placed_sources=None):
    """Return aggregate counts; successes are immutable and retries idempotent."""
    if not isinstance(account,str) or not _HOST.fullmatch(account) or not enabled(tenant):
        raise CRMAccessError()
    batch=normalize(records)
    totals=dict(inserted=0,already_saved=0,skipped_unverified=0,preserved_local_override=0,conflicts=0)
    with conn.cursor() as cur:
        # Keep the separately verified provider account and exact connection fixed.
        live=current_binding(cur,tenant)
        profile=current_access(cur,tenant,actor,'deals','update')
        cur.execute("SELECT 1 FROM saas_tenants WHERE id=%s::uuid AND owner_telegram_id=%s AND status='active'",(tenant,actor))
        if not cur.fetchone() or profile.get('role')!='owner':
            raise CRMAccessError()
        if expected_binding is None:
            if kommo_connected(cur,tenant):
                raise CRMAccessError('kommo_connection_changed',409)
        elif (not isinstance(expected_binding,ProviderBinding) or live!=expected_binding
              or live.account_id!=account or str(live.tenant_id)!=str(tenant)):
            raise CRMAccessError('kommo_connection_changed',409)
        # A connected one-time import is only for the owner's proven moved
        # cohort, not every cached deal in the reconnected account.
        if expected_binding is not None:
            actual=proven_moved_leads(cur,live,actor,lead_ids=batch,lock=True)
            if actual.keys()!=batch.keys() or (expected_placed_sources is not None and any(
                    expected_placed_sources.get(lead)!=proof for lead,proof in actual.items())):
                raise CRMAccessError('moved_notes_scope_changed',409)
        for lead, incoming in sorted(batch.items()):
            cur.execute("""SELECT b.account_id,b.connection_generation,b.raw_digest,d.raw
                FROM saas_crm_board_provenance b
                JOIN saas_crm_deals d ON d.tenant_id=b.tenant_id AND d.kommo_lead_id=b.external_id
                WHERE b.tenant_id=%s::uuid AND b.resource='leads' AND b.account_id=%s AND b.external_id=%s
                  AND d.deleted_at IS NULL FOR UPDATE OF d FOR SHARE OF b""",(tenant,account,lead))
            evidence=cur.fetchone()
            raw=(evidence or {}).get("raw")
            if not isinstance(raw,dict) or raw.get("source")=="connect" or digest(raw)!=evidence["raw_digest"]:
                totals["skipped_unverified"]+=len(incoming)
                continue
            binding=ProviderBinding(str(tenant),"kommo",account,evidence["connection_generation"])
            cur.execute("""SELECT value FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid
              AND resource='leads' AND external_id=%s AND account_id=%s AND connection_generation=%s FOR UPDATE""",
              (tenant,lead,account,binding.connection_generation))
            overlay=(cur.fetchone() or {}).get("value") or {}
            overrides=overlay.get("crm_note_overrides") or {}
            saved=dict(overlay.get("crm_imported_notes") or {})
            inserts=0
            for ident,note in incoming.items():
                if ident in overrides:
                    totals["preserved_local_override"]+=1
                    continue
                if ident in saved:
                    totals["already_saved" if note==saved[ident] else "conflicts"]+=1
                    continue
                if len(saved)>=_MAX_LEAD_NOTES:
                    totals["conflicts"]+=1
                    continue
                saved[ident]=note
                inserts+=1
            if inserts and not dry_run:
                write(cur,binding,"leads",lead,{**overlay,"crm_imported_notes":saved})
                audit(cur,binding,actor,"crm_deal_import_kommo_notes","kommo_lead",lead,{"count":inserts})
            totals["inserted"]+=inserts
    return totals


def import_manifest(connect, tenant, actor, account, expected_account_id, manifest, *, dry_run=True, expected_binding=None, expected_placed_sources=None):
    if (not isinstance(manifest,dict) or set(manifest)!={'account_id','account_domain','notes'}
            or manifest.get('account_domain')!=account
            or _number(manifest.get('account_id'))!=_number(expected_account_id)
            or not isinstance(manifest.get('notes'),list) or len(manifest['notes'])>200000):
        raise ValueError('Kommo note manifest account or shape does not match')
    notes=manifest['notes']
    # Reject invalid data and duplicates across batches before writing anything.
    unique={}
    for start in range(0,len(notes),_MAX_BATCH):
        for lead, group in normalize(notes[start:start+_MAX_BATCH]).items():
            for ident,note in group.items():
                key=(lead,ident)
                if key in unique and unique[key]!=note:
                    raise ValueError('Conflicting duplicate Kommo note in manifest')
                unique[key]=note
    submitted=[{'lead_id':lead,'note_id':ident,'text':note['text'],'created_at':note['created_at'],
                'updated_at':note['updated_at'],'author_id':note['created_by']} for (lead,ident),note in unique.items()]
    tally=dict(inserted=0,already_saved=0,skipped_unverified=0,preserved_local_override=0,conflicts=0)
    def add(conn, start):
        batch=import_batch(conn,tenant,actor,account,submitted[start:start+_MAX_BATCH],
            dry_run=dry_run,expected_binding=expected_binding,expected_placed_sources=expected_placed_sources)
        for key,value in batch.items():
            tally[key]+=value

    if expected_binding is not None and submitted:
        # Connected import is one atomic operation. A change detected in a
        # later bounded batch rolls back all earlier notes for this run.
        with connect() as conn:
            for start in range(0,len(submitted),_MAX_BATCH):
                add(conn,start)
            if not dry_run:
                if tally['skipped_unverified'] or tally['conflicts']:
                    raise CRMAccessError('moved_notes_scope_or_notes_changed',409)
                conn.commit()
    else:
        for start in range(0,len(submitted),_MAX_BATCH):
            with connect() as conn:
                add(conn,start)
                if not dry_run:
                    conn.commit()
    if dry_run:
        tally['would_insert']=tally.pop('inserted')
    return tally
