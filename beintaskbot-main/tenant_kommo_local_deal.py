"""CRM-only Kommo stage commands; provider snapshots remain authoritative for ACL."""
import hashlib
import json
import uuid
from dataclasses import asdict

from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import digest, require
from tenant_kommo_deal_move import destination, stage_choices
from tenant_kommo_local_state import audit, read, write
from tenant_task_commands import TaskCommandStore
from tenant_task_flow import TaskFlowError, _profiles
from tenant_policy import TenantPolicy


def revision(proof, overlay):
    return digest([proof, overlay['revision']]) if overlay else proof


def project(row, overlay, proof):
    if overlay:
        row = {**row, **{k: overlay[k] for k in ('status_id','pipeline_id','stage_name')}, 'local_only': True}
    return {**row, 'source_revision': revision(proof, overlay) if proof else None}


def stage_value(profile, pipeline, stage):
    board = TenantPolicy(profile).deal_board()
    name = next((s.get('name', '') for p in board if int(p['pipeline_id']) == pipeline
                 for s in p.get('stages', []) if int(s['stage_id']) == stage), '')
    return dict(pipeline_id=pipeline, status_id=stage, stage_name=name, revision=str(uuid.uuid4()))


def locked_snapshot(cur, binding, ident):
    proof = require(cur, binding, 'leads', ident, None, allow_latest=True)
    cur.execute("""SELECT tenant_id,pipeline_id,status_id,raw,deleted_at FROM saas_crm_deals
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s""",(binding.tenant_id,ident))
    row = cur.fetchone()
    if not row or row['deleted_at'] or not isinstance(row['raw'],dict) or row['raw'].get('source')=='connect':
        raise TaskFlowError('kommo_deal_unavailable',404)
    return row, proof, read(cur,binding,'leads',ident)


def move(profile, payload, *, verify_only=False):
    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    ident = payload['lead_id']
    fingerprint = hashlib.sha256(json.dumps({'operation':'deal_stage_local',**payload},sort_keys=True).encode()).hexdigest()
    store = TaskCommandStore(tenant, actor, payload['request_id'], fingerprint)
    try:
        store.lock_deal(ident)
        with store.conn.cursor() as cur:
            binding = current_binding(cur,tenant)
            if not binding:
                raise TaskFlowError('board_connection_unavailable',409)
            current, _ = _profiles(cur,tenant,actor)
            source, proof, overlay = locked_snapshot(cur,binding,ident)
            actual = project(source,overlay,proof)
            original = dict(pipeline_id=source['pipeline_id'],stage_id=source['status_id'])
            visible = dict(pipeline_id=actual['pipeline_id'],stage_id=actual['status_id'])
            target = dict(pipeline_id=destination(payload),stage_id=payload['stage_id'])
            allowed_source = stage_choices(current,target=False)
            if original not in allowed_source or visible not in allowed_source or target not in stage_choices(current):
                raise TaskFlowError('kommo_stage_forbidden',403)
            if store.state.get('step')=='done':
                if store.state.get('board_binding') != asdict(binding) or visible!=target:
                    raise TaskFlowError('board_changed_since_confirmation',409)
                return receipt(ident,actual,payload)
            if verify_only:
                raise TaskFlowError('board_not_found',404)
            if (visible != dict(pipeline_id=payload['expected_pipeline_id'],stage_id=payload['expected_status_id'])
                or actual['source_revision'] != payload['source_revision']
                or source['raw'].get('updated_at') != payload['expected_updated_at']
                or (destination(payload)!=payload['expected_pipeline_id'] and payload['stage_id']==142)):
                raise TaskFlowError('kommo_deal_changed',409)
            if visible != target:
                overlay = stage_value(current,destination(payload),payload['stage_id'])
                write(cur,binding,'leads',ident,overlay)
                audit(cur,binding,actor,'kommo_deal_stage_local','kommo_lead',ident,
                      {'from':visible,'to':target,'request_id':payload['request_id']})
                actual = project(source,overlay,proof)
            result = receipt(ident,actual,payload)
        store.save({'step':'done','board_binding':asdict(binding),'board_operation':'deal_stage_local',
                    'board_payload':payload,'result':result})
        return result
    finally:
        store.close()


def receipt(ident,row,payload):
    return dict(lead_id=str(ident), pipeline_id=row['pipeline_id'], status_id=row['status_id'],
                stage_name=row.get('stage_name',''), updated_at=row['raw']['updated_at'],
                source_revision=row['source_revision'], state='confirmed', request_id=payload['request_id'],
                local_only=True)



def deal_projection(profile, row):
    from tenant_platform import _connect
    # The base row has already passed the provider ACL. Do not grant visibility
    # solely because an overlay stage happens to be assigned to this actor.
    with _connect() as conn, conn.cursor() as cur:
        binding = current_binding(cur,profile['tenant_id'],lock=False)
        if not binding:
            return row
        overlay = read(cur,binding,'leads',row['kommo_lead_id'])
        candidate = project(row,overlay,row.get('source_revision'))
        return candidate if TenantPolicy(profile).can_access_kommo_deal(candidate) else row
