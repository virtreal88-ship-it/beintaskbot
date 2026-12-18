"""CRM-only board placement for authenticated, offline, proven Kommo snapshots.

Does not change provider or native deal lifecycle; no stage-entry rules fire.
Imported tasks, explicit task links/detaches, notes, and exports stay untouched.
"""
import asyncio
import logging
import re
import uuid

from psycopg.errors import DeadlockDetected, LockNotAvailable, SerializationFailure

from tenant_crm_native_access import CRMAccessError, current_access
from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_kommo_board_provenance import digest, ready as proof_ready
from tenant_kommo_local_state import audit, enabled, write
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy


NATIVE_PIPELINE = """(p.settings->>'provider'='beintaskbot'
              OR (COALESCE(p.settings->>'provider','')='' AND p.pipeline_id !~ '^[1-9][0-9]*$'))"""


def can_archive_offline(profile, source, effective, responsibility=None):
    # A legacy coarse "deals" grant never unlocks this employee action.
    # A configured Delete scope or explicit granular grant is required.
    policy=TenantPolicy(profile or {})
    if (not policy.kommo_access() or not policy.allows_action('deals','view')
            or not policy.allows_action('deals','delete')
            or not policy.can_read_kommo_chat(source) or not policy.can_read_kommo_chat(effective)):
        return False
    if profile.get('role')=='owner':
        return True
    delete_scope=policy.action_scope('deals','delete')
    if delete_scope is None:
        settings=policy.member_settings.get('native_crm_actions') or {}
        actions=settings.get('deals') if isinstance(settings,dict) else None
        explicit=(isinstance(actions,dict) and actions.get('delete') is True)
        if not explicit and not {'deals:delete','deals:manage'}.intersection(profile.get('permissions') or []):
            return False
    resource={**(responsibility or {}),'tenant_id':source['tenant_id']}
    return (policy.allows_resource('deals','view',resource)
            and policy.allows_resource('deals','delete',resource))


def can_target_internal_pipeline(profile, pipeline_id):
    policy = TenantPolicy(profile or {})
    assigned = policy.member_settings.get('pipeline_ids')
    return bool(profile and policy.allows_action('deals','view') and policy.allows_action('deals','update')
                and (profile.get('role') == 'owner' or isinstance(assigned,list)
                     and str(pipeline_id) in {str(item) for item in assigned}))


def internal_stage_history_scope(profile):
    if profile.get('role') == 'owner':
        return None
    assigned = TenantPolicy(profile).member_settings.get('pipeline_ids')
    return {str(item) for item in assigned} if isinstance(assigned,list) else set()


def ready(cur):
    if not proof_ready(cur):
        return False
    cur.execute("SELECT to_regclass('saas_crm_kommo_local_state') IS NOT NULL AS ready")
    return (cur.fetchone() or {}).get('ready') is True


def native_placement(row):
    if not isinstance(row, dict):
        return None
    item = row.get('native_placement')
    keys = ('pipeline_id', 'stage_id', 'revision')
    if isinstance(item, dict) and all(isinstance(item.get(key), str) and item[key] for key in keys):
        return {key:item[key] for key in keys}
    return None


def revision(proof, placement):
    return digest([proof, (placement or {}).get('revision')])


def normalize(data):
    if not isinstance(data, dict) or set(data) != {'lead_id','pipeline_id','stage_id','revision'}:
        raise ValueError('invalid_move')
    if not isinstance(data['lead_id'], str) or not re.fullmatch(r'[1-9][0-9]{0,18}',data['lead_id']):
        raise ValueError('invalid_move')
    for key in ('pipeline_id','stage_id'):
        val=data[key]
        if not isinstance(val,str) or not 1<=len(val)<=120 or val!=val.strip() or any(ord(c)<32 or ord(c)==127 for c in val):
            raise ValueError('invalid_move')
    if not isinstance(data['revision'],str) or not re.fullmatch(r'[0-9a-f]{64}',data['revision']):
        raise ValueError('invalid_move')
    ident=int(data['lead_id'])
    if ident>2**63-1:
        raise ValueError('invalid_move')
    return ident,data['pipeline_id'],data['stage_id'],data['revision']


def project_rows(cur, tenant, rows):
    """Annotate already authorized snapshots without changing their provider identity."""
    if not rows or not enabled(tenant) or kommo_connected(cur,tenant) or not ready(cur):
        return rows
    ids=[row['kommo_lead_id'] for row in rows if row.get('kommo_lead_id')]
    if not ids:
        return rows
    cur.execute(f"""SELECT b.external_id,b.raw_digest,b.source_revision,l.value,
            p.name AS pipeline_name,s.name AS stage_name,s.settings->>'color' AS stage_color,
        assignee.telegram_id AS responsible_member_id,assignee.department_id AS responsible_department_id
        FROM saas_crm_board_provenance b
        LEFT JOIN saas_crm_kommo_local_state l ON l.tenant_id=b.tenant_id AND l.resource=b.resource
            AND l.external_id=b.external_id AND l.account_id=b.account_id AND l.connection_generation=b.connection_generation
        LEFT JOIN saas_tenant_members assignee ON assignee.tenant_id=b.tenant_id
            AND assignee.telegram_id::text=l.value->'deal_fields'->>'responsible_id'
        LEFT JOIN saas_tenant_pipelines p ON p.tenant_id=b.tenant_id AND p.active AND {NATIVE_PIPELINE}
            AND p.pipeline_id=l.value->'native_placement'->>'pipeline_id'
        LEFT JOIN saas_tenant_pipeline_stages s ON s.tenant_id=p.tenant_id AND s.pipeline_id=p.pipeline_id
            AND s.stage_id=l.value->'native_placement'->>'stage_id'
        WHERE b.tenant_id=%s::uuid AND b.resource='leads' AND b.external_id=ANY(%s::bigint[])""",
        (tenant,ids))
    proofs={str(item['external_id']):item for item in cur.fetchall()}
    result=[]
    for row in rows:
        raw=row.get('raw')
        proof=proofs.get(str(row.get('kommo_lead_id')))
        if not proof or not isinstance(raw,dict) or raw.get('source')=='connect' or proof['raw_digest']!=digest(raw):
            result.append({**row,'native_placement_unverified':True})
            continue
        placement=native_placement(proof.get('value'))
        item={**row,'native_placement_revision':revision(proof['source_revision'],placement)}
        item['_native_placement_archive_responsibility']={
            key:proof.get(key) for key in ('responsible_member_id','responsible_department_id')}
        # The exact effective Kommo coordinates are used only for action authorization.
        if (proof.get('value') or {}).get('revision'):
            item['_native_placement_kommo_stage'] = {key:proof['value'].get(key) for key in ('pipeline_id','status_id')}
        if placement and proof['stage_name'] is not None:
            item['native_placement']={key:placement[key] for key in ('pipeline_id','stage_id')}
            item['native_placement'].update({key:proof[key] for key in ('pipeline_name','stage_name','stage_color')})
        result.append(item)
    return result


def for_profile(profile, row):
    """Do not reveal internal stage names via otherwise permitted legacy reads."""
    keys={'native_placement','native_placement_revision','native_placement_unverified'}
    effective_stage = row.get('_native_placement_kommo_stage') or {}
    responsibility=row.get('_native_placement_archive_responsibility')
    if '_native_placement_kommo_stage' in row or '_native_placement_archive_responsibility' in row:
        row = {key:value for key,value in row.items()
               if key not in {'_native_placement_kommo_stage','_native_placement_archive_responsibility'}}
    if not keys.intersection(row):
        return row
    from tenant_kommo_deal_customer import can_edit_offline
    policy=TenantPolicy(profile)
    if not policy.allows_action('deals','view'):
        return {key:value for key,value in row.items() if key not in keys}
    if row.get('native_placement_revision') and can_archive_offline(profile,row,{**row,**effective_stage},responsibility):
        row={**row,'kommo_archive_revision':row['native_placement_revision']}
    if not can_edit_offline(profile,row,{**row,**effective_stage}):
        return {key:value for key,value in row.items() if key not in keys-{'native_placement'}}
    return row


def move(tenant, actor, data, *, connection=None, expected_binding=None, same_pipeline=False):
    ident,pipeline,stage,expected=normalize(data)
    if not enabled(tenant):
        raise CRMAccessError()
    from tenant_crm_transaction import transaction_connection
    with transaction_connection(_connect,connection) as conn, conn.cursor() as cur:
        # Locks tenant and existing integrations, fencing concurrent reconnect.
        current_binding(cur,tenant)
        if kommo_connected(cur,tenant):
            raise CRMAccessError('native_placement_kommo_connected',409)
        profile=current_access(cur,tenant,actor,'deals','update')
        if not TenantPolicy(profile).kommo_access() or not TenantPolicy(profile).allows_action('deals','view'):
            raise CRMAccessError()
        if not ready(cur):
            raise CRMAccessError('native_placement_temporarily_unavailable',503)
        cur.execute("""SELECT tenant_id,kommo_lead_id,pipeline_id,status_id,raw FROM saas_crm_deals
            WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL FOR UPDATE""",(tenant,ident))
        source=cur.fetchone()
        if not source or not isinstance(source['raw'],dict) or source['raw'].get('source')=='connect' or not TenantPolicy(profile).can_access_kommo_deal(source):
            raise CRMAccessError('native_placement_deal_unavailable',404)
        cur.execute("""SELECT account_id,connection_generation,source_revision,raw_digest
            FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid AND resource='leads'
                AND external_id=%s FOR SHARE""",(tenant,ident))
        proof=cur.fetchone()
        if not proof or proof['raw_digest']!=digest(source['raw']):
            raise CRMAccessError('native_placement_source_unverified',409)
        binding=ProviderBinding(str(tenant),'kommo',proof['account_id'],proof['connection_generation'])
        if expected_binding is not None and (binding.account_id,binding.connection_generation)!=expected_binding:
            raise CRMAccessError('native_placement_changed',409)
        cur.execute("""SELECT value FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid
            AND resource='leads' AND external_id=%s AND account_id=%s AND connection_generation=%s FOR UPDATE""",
            (tenant,ident,binding.account_id,binding.connection_generation))
        overlay=(cur.fetchone() or {}).get('value') or {}
        from tenant_kommo_deal_customer import can_edit_offline
        from tenant_kommo_local_deal import project
        if not can_edit_offline(profile,source,project(source,overlay,proof['source_revision'])):
            raise CRMAccessError()
        previous=native_placement(overlay)
        if same_pipeline and (not previous or previous['pipeline_id']!=pipeline):
            raise CRMAccessError('native_placement_changed',409)
        actual=revision(proof['source_revision'],previous)
        if actual!=expected:
            raise CRMAccessError('native_placement_changed',409)
        if not can_target_internal_pipeline(profile,pipeline):
            raise CRMAccessError('native_placement_stage_unavailable',404)
        cur.execute(f"""SELECT p.name AS pipeline_name,s.name AS stage_name,s.settings->>'color' AS stage_color
            FROM saas_tenant_pipelines p JOIN saas_tenant_pipeline_stages s USING(tenant_id,pipeline_id)
            WHERE p.tenant_id=%s::uuid AND p.pipeline_id=%s AND s.stage_id=%s AND p.active AND {NATIVE_PIPELINE}
            AND s.system_final_outcome IS NULL
            AND LOWER(TRIM(s.name)) NOT IN ('неразобранное','unsorted')
            AND (%s OR s.settings->'visible' IS DISTINCT FROM 'false'::jsonb) FOR SHARE OF p,s""",
            (tenant,pipeline,stage,profile.get('role')=='owner'))
        target=cur.fetchone()
        if not target:
            raise CRMAccessError('native_placement_stage_unavailable',404)
        receipt={}
        if not previous or (pipeline,stage)!=(previous['pipeline_id'],previous['stage_id']):
            placement={'pipeline_id':pipeline,'stage_id':stage,'revision':str(uuid.uuid4())}
            write(cur,binding,'leads',ident,{**overlay,'native_placement':placement})
            from tenant_sales_deal_events import PLACEMENT_ACTION, feed_events
            event_id=audit(cur,binding,actor,PLACEMENT_ACTION,'kommo_lead',ident,
                  {'from':{k:previous[k] for k in ('pipeline_id','stage_id')} if previous else None,
                   'to':{'pipeline_id':pipeline,'stage_id':stage},
                   'account_id':binding.account_id,'connection_generation':binding.connection_generation})
            actual=revision(proof['source_revision'],placement)
            if previous:
                events=feed_events(cur,tenant,'kommo_lead',ident,binding,event_id=event_id,
                                   placement_pipeline_ids=internal_stage_history_scope(profile))
                if events:
                    receipt['feed_event']=events[0]
        conn.commit()
    return {**receipt,'lead_id':str(ident),'native_placement_revision':actual,
            'native_placement':{'pipeline_id':pipeline,'stage_id':stage,**target}}


class _StageMoveAborted(Exception):
    pass


def _single_stage_move(tenant, actor, data):
    try:
        return move(tenant, actor, data)
    except (LockNotAvailable, DeadlockDetected, SerializationFailure) as exc:
        raise _StageMoveAborted(exc.sqlstate) from exc


async def _run_stage_move(pool, operation, tenant, actor, data):
    """Retry only a transaction PostgreSQL has definitively aborted."""
    if operation is not move:
        return await pool.run(operation, tenant, actor, data)
    for attempt in range(2):
        try:
            return await pool.run(_single_stage_move, tenant, actor, data)
        except _StageMoveAborted as exc:
            # The connection context already rolled back. Repeat all authorization
            # and provenance checks with the original compare-and-set revision.
            logging.getLogger(__name__).info(
                'retained_stage_move_transaction_aborted sqlstate=%s retry=%s',
                exc.args[0], attempt == 0)
            if attempt:
                raise
            await asyncio.sleep(.20)


def handler(member, origin, *, operation=move):
    from aiohttp import web
    from worker_crm_capacity import legacy_deal_io, session_io, with_capacity_response
    from tenant_crm_request_context import CRMContextError, require_expected_context

    @with_capacity_response
    async def handle(request):
        headers={'Cache-Control':'no-store','Vary':'Cookie'}
        try:
            if request.content_type!='application/json' or request.headers.get('Origin','').rstrip('/')!=origin.rstrip('/'):
                raise CRMAccessError('invalid_origin')
            profile=await session_io.run(member,request)
            if not profile or profile.get('active') is not True or not TenantPolicy(profile).allows_action('deals','update'):
                raise CRMAccessError()
            if set(request.query)!={'expected_tenant_id','expected_user_id'}:
                raise ValueError('invalid_context')
            require_expected_context(request,profile)
            if request.content_length is not None and request.content_length>4096:
                raise ValueError('invalid_body')
            data=await request.json()
            result=await _run_stage_move(legacy_deal_io,operation,str(profile['tenant_id']),int(profile['telegram_id']),data)
            return web.json_response({'success':True,**result},headers=headers)
        except _StageMoveAborted:
            from worker_crm_capacity import unavailable_response
            return unavailable_response()
        except (CRMAccessError,CRMContextError) as exc:
            return web.json_response({'success':False,'error':exc.code},status=exc.status,headers=headers)
        except (ValueError,TypeError,KeyError):
            return web.json_response({'success':False,'error':'invalid_native_placement'},status=400,headers=headers)
    return handle

