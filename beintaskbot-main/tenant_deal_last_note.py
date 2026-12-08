"""Bounded latest-note previews for already authorized deal-list rows."""
from dataclasses import asdict
from datetime import datetime, timezone

from tenant_crm_relation_contract import ProviderBinding
from tenant_kommo_board_provenance import digest
from tenant_policy import TenantPolicy


PREVIEW_LIMIT = 240


def _time(value):
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, datetime):
            stamp = value
        elif isinstance(value, (int, float)):
            stamp = datetime.fromtimestamp(value, tz=timezone.utc)
        elif isinstance(value, str):
            stamp = datetime.fromisoformat(value)
        else:
            return None
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (OverflowError, ValueError, OSError):
        return None


def _preview(text, created_at):
    if not isinstance(text, str) or not (text := text.strip()) or not (stamp := _time(created_at)):
        return None
    return {'text':text[:PREVIEW_LIMIT], 'created_at':stamp.isoformat()}


def native_previews(cur, tenant, rows):
    """Canonical saved notes for the rows already allowed by native deal view."""
    if not rows:
        return rows
    cur.execute("""SELECT DISTINCT ON (entity_id) entity_id,
       left(btrim(payload->>'text'),%s) AS text
      FROM saas_tenant_audit_events
      WHERE tenant_id=%s::uuid AND entity_type='native_deal' AND action='crm_deal_note'
        AND entity_id=ANY(%s::text[]) AND NOT (payload ? 'deleted')
        AND jsonb_typeof(payload->'text')='string' AND payload->>'text' ~ '[^[:space:]]'
      ORDER BY entity_id,created_at DESC,id DESC""",
      (PREVIEW_LIMIT,tenant,[str(row['id']) for row in rows]))
    latest={row['entity_id']:{'text':row['text'].strip()} for row in cur.fetchall()}
    return [{**row,'last_note':latest.get(str(row['id']))} for row in rows]


def _note_family(state, key):
    notes=state.get(key) if isinstance(state,dict) else None
    return notes if isinstance(notes,dict) else {}


def _latest_kommo(state, *, offline):
    overrides=_note_family(state,'crm_note_overrides')
    families=[_note_family(state,'crm_notes')]
    if offline:
        # Match visible retained feed: a local override supersedes the
        # imported version, including its deletion tombstone.
        families += [overrides,{k:v for k,v in _note_family(state,'crm_imported_notes').items() if k not in overrides}]
    best=None
    for family in families:
        for note in family.values():
            if not isinstance(note,dict) or note.get('deleted') or not note.get('id'):
                continue
            result=_preview(note.get('text'),note.get('created_at'))
            if result:
                # The timestamp is already canonical UTC, so ISO strings
                # provide a deterministic ordering without another parse.
                candidate=(result['created_at'],str(note['id']),result)
                if best is None or candidate[:2]>best[:2]:
                    best=candidate
    return {'text':best[2]['text']} if best else None


def kommo_previews(profile, rows):
    """One bounded batch of cached note overlays, each scoped to the feed proof."""
    from tenant_crm_relation_identity import current_binding, kommo_connected, lock_read_binding
    from tenant_kommo_local_deal import project
    from tenant_kommo_local_state import enabled
    from tenant_kommo_native_placement import ready
    from tenant_member_access import page_capabilities
    from tenant_platform_core import _connect
    from tenant_task_flow import TaskFlowError, _profiles
    tenant, actor=str(profile['tenant_id']),int(profile['telegram_id'])
    public=[{**row,'last_note':None} for row in rows]
    if not rows or len(rows)>200 or not enabled(tenant):
        return public
    expected={row['kommo_lead_id']:digest(row['raw']) for row in rows
              if (str(row.get('tenant_id'))==tenant and type(row.get('kommo_lead_id')) is int
                  and isinstance(row.get('raw'),dict))}
    if not expected:
        return public
    with _connect() as conn,conn.cursor() as cur:
        if not ready(cur):
            return public
        try:
            profile,_=_profiles(cur,tenant,actor)
        except TaskFlowError as error:
            if error.status in (403,404):
                return public
            raise
        policy=TenantPolicy(profile)
        if (not policy.allows_action('deals','view') or not policy.kommo_access()
                or not page_capabilities(profile).get('deals')
                or policy.action_scope('deals','view') not in (None,'all')):
            return public
        binding=lock_read_binding(cur,tenant)
        if not binding and kommo_connected(cur,tenant):
            return public
        cur.execute("""SELECT d.tenant_id,d.kommo_lead_id,d.pipeline_id,d.status_id,d.raw,
            p.account_id,p.connection_generation,p.raw_digest,p.source_revision,s.value
          FROM saas_crm_deals d JOIN saas_crm_board_provenance p
            ON p.tenant_id=d.tenant_id AND p.resource='leads' AND p.external_id=d.kommo_lead_id
          JOIN saas_crm_kommo_local_state s ON s.tenant_id=p.tenant_id AND s.resource=p.resource
            AND s.external_id=p.external_id AND s.account_id=p.account_id AND s.connection_generation=p.connection_generation
          WHERE d.tenant_id=%s::uuid AND d.kommo_lead_id=ANY(%s::bigint[]) AND d.deleted_at IS NULL""",
          (tenant,list(expected)))
        latest={}
        for row in cur.fetchall():
            ident=row['kommo_lead_id']
            if (not row['source_revision'] or not isinstance(row.get('raw'),dict)
                    or row['raw_digest']!=expected[ident] or row['raw_digest']!=digest(row['raw'])):
                continue
            try:
                proven=ProviderBinding(tenant,'kommo',row['account_id'],row['connection_generation'])
            except ValueError:
                continue
            revision=digest({'binding':asdict(proven),'resource':'leads','id':str(ident),
                             'raw':row['raw_digest']})
            if revision!=row['source_revision'] or (binding and proven!=binding):
                continue
            state=row['value']
            if not isinstance(state,dict) or not policy.can_read_kommo_chat(row):
                continue
            if state.get('revision') and not {'pipeline_id','status_id','stage_name'}<=state.keys():
                continue
            if not policy.can_read_kommo_chat(project(row,state,row['source_revision'])):
                continue
            latest[ident]=_latest_kommo(state,offline=not binding)
        if current_binding(cur,tenant,lock=False)!=binding or not binding and kommo_connected(cur,tenant):
            return public
    return [{**row,'last_note':latest.get(row.get('kommo_lead_id'))} if str(row.get('tenant_id'))==tenant else row
            for row in public]
