"""Task-card stage changes for an exact, already-linked internal CRM deal."""
import re
from uuid import UUID

from tenant_crm_native_access import CRMAccessError, scoped_sql
from tenant_crm_native_deals import move_deal_stage
from tenant_crm_native_tasks import task_capabilities
from tenant_crm_scalar_store import lock_admission
from tenant_crm_writer_fence import lock_card
from tenant_kommo_native_placement import NATIVE_PIPELINE
from tenant_native_task_links import task_for_read
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy


def _deal(cur, profile, deal_id):
    readable, params = scoped_sql(profile, 'deals', 'view', 'd')
    writable, write_params = scoped_sql(profile, 'deals', 'update', 'd')
    cur.execute(f"""SELECT d.id::text AS deal_id,d.pipeline_id,d.stage_id,d.updated_at,
          s.name AS stage_name,({writable}) AS can_move
        FROM saas_crm_native_deals d
        JOIN saas_tenant_pipelines p USING(tenant_id,pipeline_id)
        JOIN saas_tenant_pipeline_stages s USING(tenant_id,pipeline_id,stage_id)
        WHERE d.tenant_id=%s::uuid AND d.id=%s::uuid AND d.archived_at IS NULL
          AND p.active AND {NATIVE_PIPELINE} AND ({readable})""",
        [*write_params,profile['tenant_id'],deal_id,*params])
    row=cur.fetchone()
    return {**row,'deal_source':'native'} if row else None


def _read_task(cur, profile, task_id):
    try:
        return task_for_read(cur,profile,task_id)
    except TenantLinearError:
        raise CRMAccessError('task_unavailable',404) from None


def _linked_native_task(cur,current,task):
    from tenant_task_deal_binding import _saved
    cur.execute("SELECT to_regclass('saas_crm_task_deal_bindings') IS NOT NULL AS ready")
    if cur.fetchone()['ready']:
        saved=_saved(cur,current['tenant_id'],'native',str(task['id']),('',''))
        if saved:
            return (saved['deal_source'],saved['deal_ref'],
                    (saved['deal_account'],saved['deal_generation'])) if saved['deal_ref'] else None
    if task.get('deal_id'):
        return ('native',str(task['deal_id']),None)
    origin=task.get('origin') or {}
    if origin.get('kind')=='kommo_deal' and origin.get('id') and origin.get('account_id') and origin.get('connection_generation'):
        return ('kommo',str(origin['id']),(origin['account_id'],origin['connection_generation']))
    return None


def _linked_retained_task(cur,current,task_id,binding,raw):
    from tenant_task_deal_binding import _saved, _scope
    cur.execute("SELECT to_regclass('saas_crm_task_deal_bindings') IS NOT NULL AS ready")
    if cur.fetchone()['ready']:
        saved=_saved(cur,current['tenant_id'],'kommo',str(task_id),_scope(binding))
        if saved:
            return (saved['deal_source'],saved['deal_ref'],
                    (saved['deal_account'],saved['deal_generation'])) if saved['deal_ref'] else None
    if isinstance(raw,dict) and raw.get('entity_type') in ('leads',2,'2'):
        lead=str(raw.get('entity_id') or '')
        if re.fullmatch(r'[1-9][0-9]{0,18}',lead) and int(lead)<2**63:
            return ('kommo',lead,_scope(binding))
    return None


def _linked_deal(cur,current,relation):
    if not relation:
        return None
    mode,ident,scope=relation
    if mode=='native':
        return _deal(cur,current,ident)
    if mode!='kommo' or not scope:
        return None
    from tenant_kommo_offline_deal_feed import offline_target
    from tenant_kommo_local_deal import locked_snapshot
    from tenant_kommo_deal_customer import can_edit_offline
    from tenant_kommo_native_placement import native_placement, revision, can_target_internal_pipeline
    try:
        binding,effective,_=offline_target(cur,current,ident)
        if (binding.account_id,binding.connection_generation)!=scope:
            return None
        row,proof,overlay=locked_snapshot(cur,binding,int(ident))
    except (CRMAccessError,ValueError):
        return None
    placed=native_placement(overlay)
    pipeline=str(placed['pipeline_id'] if placed else effective['pipeline_id'])
    stage=str(placed['stage_id'] if placed else effective['status_id'])
    cur.execute("SELECT name FROM saas_tenant_pipeline_stages WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s",
                (current['tenant_id'],pipeline,stage))
    meta=cur.fetchone() or {}
    title=meta.get('name') or (effective.get('stage_name') if not placed else None)
    if not title:
        return None
    return {'deal_id':ident,'deal_source':'kommo','pipeline_id':pipeline,'stage_id':stage,'stage_name':title,
            'updated_at':revision(proof,placed),'can_move':bool(placed and
            can_target_internal_pipeline(current,pipeline) and can_edit_offline(current,row,effective))}


def _choices(cur,current,relation,task_writable):
    deal=_linked_deal(cur,current,relation)
    if not deal:
        return None
    can_move=bool(deal['can_move'] and task_writable)
    stages=[]
    if can_move:
        cur.execute("""SELECT stage_id,name FROM saas_tenant_pipeline_stages
          WHERE tenant_id=%s::uuid AND pipeline_id=%s
            AND system_final_outcome IS NULL AND settings->'visible' IS DISTINCT FROM 'false'::jsonb
            AND LOWER(TRIM(name)) NOT IN ('неразобранное','unsorted')
          ORDER BY sort_order,stage_id""",(current['tenant_id'],deal['pipeline_id']))
        stages=cur.fetchall()
    return {**deal,'can_move':can_move,'stages':stages}


def choices(profile, task_id):
    with _connect() as conn,conn.cursor() as cur:
        current,task=_read_task(cur,profile,task_id)
        caps=task_capabilities(TenantPolicy(current),task,current['telegram_id'])
        return _choices(cur,current,_linked_native_task(cur,current,task),
                        caps.get('update') or caps.get('complete'))


def retained_choices(profile, task_id):
    from tenant_task_flow import _attempt, _rows
    from tenant_kommo_task_offline import lookup
    from tenant_crm_relation_identity import current_binding, kommo_connected
    def read(cur,current,_):
        tenant=current['tenant_id']
        if current_binding(cur,tenant,lock=False) or kommo_connected(cur,tenant):
            return None
        rows=_rows(cur,current,'kommo',task_id=task_id)
        if not rows:
            return None
        cur.execute("SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=%s",
                    (tenant,int(task_id)))
        raw=(cur.fetchone() or {}).get('raw')
        if not isinstance(raw,dict):
            return None
        task=rows[0]
        saved=lookup(cur,current,[{**task,'raw':raw}],known_offline=True,detail=True).get(str(task_id))
        if not saved:
            return None
        return _choices(cur,current,_linked_retained_task(cur,current,task_id,saved[0],raw),
                        bool(task.get('offline_edit_revision') or task.get('offline_completion_revision')))
    return _attempt(profile,read)


def normalize(value):
    fields={'deal_id','pipeline_id','stage_id','expected_updated_at'}
    if not isinstance(value,dict) or set(value) not in (fields,fields|{'deal_source'}):
        raise ValueError('invalid linked deal stage')
    if any(not isinstance(value[k],str) or not value[k] or len(value[k])>120
           or not value[k].isprintable() or value[k].strip()!=value[k] for k in fields):
        raise ValueError('invalid linked deal stage')
    mode=value.get('deal_source','native')
    ident=value['deal_id']
    if mode=='native':
        ident=str(UUID(ident))
    elif mode!='kommo' or not re.fullmatch(r'[1-9][0-9]{0,18}',ident) or int(ident)>=2**63:
        raise ValueError('invalid linked deal stage')
    return {**value,'deal_id':ident,'deal_source':mode}


def _check(cur,current,relation,value):
    if not relation or relation[:2] != (value['deal_source'],value['deal_id']):
        raise CRMAccessError('task_deal_changed',409)
    deal=_linked_deal(cur,current,relation)
    if not deal or not deal['can_move']:
        raise CRMAccessError('deal_unavailable',404)
    if deal['pipeline_id']!=value['pipeline_id']:
        raise CRMAccessError('task_deal_changed',409)
    time=deal['updated_at']
    if (time.isoformat() if hasattr(time,'isoformat') else time)!=value['expected_updated_at']:
        raise CRMAccessError('deal_conflict',409)
    cur.execute("""SELECT 1 FROM saas_tenant_pipeline_stages WHERE tenant_id=%s::uuid
      AND pipeline_id=%s AND stage_id=%s AND system_final_outcome IS NULL AND settings->'visible' IS DISTINCT FROM 'false'::jsonb
      AND LOWER(TRIM(name)) NOT IN ('неразобранное','unsorted') FOR SHARE""",
      (current['tenant_id'],deal['pipeline_id'],value['stage_id']))
    if not cur.fetchone():
        raise CRMAccessError('task_deal_stage_unavailable',409)


def _move(cur,conn,current,relation,value):
    tenant,actor=str(current['tenant_id']),int(current['telegram_id'])
    if value['deal_source']=='native':
        moved=move_deal_stage(tenant,value['deal_id'],value['stage_id'],actor_id=actor,
            expected_updated_at=value['expected_updated_at'],connection=conn,
            pipeline_id=value['pipeline_id'],native_only=True,local_only=True)
    else:
        from tenant_kommo_native_placement import move
        result=move(tenant,actor,{**{k:value[k] for k in ('pipeline_id','stage_id')},
                    'lead_id':value['deal_id'],'revision':value['expected_updated_at']},connection=conn,
                    expected_binding=relation[2],same_pipeline=True)
        moved=result and result.get('native_placement')
    if not moved:
        raise CRMAccessError('deal_unavailable',404)
    return {'deal_id':value['deal_id'],'pipeline_id':moved['pipeline_id'],'stage_id':moved['stage_id']}


def apply(profile, task_id, selection, write_task):
    value=normalize(selection)
    tenant,actor=str(profile['tenant_id']),int(profile['telegram_id'])
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout = '1500ms'")
        if value['deal_source']=='native':
            lock_card(cur,tenant,'deal',value['deal_id'])
        else:
            from tenant_crm_relation_identity import current_binding
            current_binding(cur,tenant)
        lock_admission(cur,tenant,actor)
        current,task=_read_task(cur,profile,task_id)
        relation=_linked_native_task(cur,current,task)
        _check(cur,current,relation,value)
        row=write_task(connection=conn)
        if not row:
            raise CRMAccessError('task_deal_changed',409)
        # The ordinary write took the task lock and verified its original revision.
        if _linked_native_task(cur,current,row)!=relation:
            raise CRMAccessError('task_deal_changed',409)
        receipt=_move(cur,conn,current,relation,value)
        row={**row,'deal_stage_change':receipt}
        if value['deal_source']=='native':
            row['stage_id']=receipt['stage_id']
        conn.commit()
        return row


def apply_retained(cur,current,task_id,binding,raw,value):
    from tenant_task_flow import TaskFlowError
    try:
        cur.execute("SET LOCAL lock_timeout = '1500ms'")
        relation=_linked_retained_task(cur,current,task_id,binding,raw)
        _check(cur,current,relation,value)
        return _move(cur,cur.connection,current,relation,value)
    except CRMAccessError as exc:
        raise TaskFlowError(exc.code,exc.status) from None
