"""Workspace-wide pipeline and stage management. Never writes to external providers."""
from hashlib import sha256
from hmac import compare_digest
import os
import re
import uuid

from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_platform_core import _connect, _ensure_schema, _json
from tenant_policy import TenantPolicy
from tenant_workflow_store import _read_tenant_workflow


class ColumnError(ValueError):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.status = status


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_crm_kommo_board_catalog (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        account_id TEXT NOT NULL,
        original_catalog JSONB NOT NULL DEFAULT '{}'::jsonb,
        overrides JSONB NOT NULL DEFAULT '{}'::jsonb,
        PRIMARY KEY (tenant_id,account_id)
    )""")


def staff_stage_layout_allowed(profile, pipeline_id):
    """Tenant opt-in. Only users who can see this internal pipeline qualify."""
    if not profile or profile.get('active') is not True or profile.get('tenant_status') != 'active':
        return False
    tenants = {item.strip() for item in os.getenv('CRM_STAFF_STAGE_LAYOUT_TENANTS', '').split(',') if item.strip()}
    if str(profile.get('tenant_id')) not in tenants:
        return False
    policy = TenantPolicy(profile)
    if not policy.allows_action('deals', 'view'):
        return False
    view_scope = policy.action_scope('deals', 'view')
    if view_scope == 'all':
        return True
    assigned = policy.member_settings.get('pipeline_ids')
    if isinstance(assigned, list) and assigned:
        return str(pipeline_id) in {str(item) for item in assigned}
    return view_scope is None


def is_staff_layout_command(command):
    if not isinstance(command, dict) or command.get('source') != 'native':
        return False
    base = {'source', 'action', 'pipeline_id', 'stage_id'}
    return ((command.get('action') == 'edit_stage' and command.keys() == (base | {'name'}))
            or (command.get('action') == 'move_stage' and command.keys() == (base | {'anchor_id', 'position'})))


def staff_pipeline_editor_enabled(tenant_id):
    enabled = {x.strip() for x in os.getenv('CRM_STAFF_PIPELINE_EDITOR_TENANTS', '').split(',') if x.strip()}
    return str(tenant_id) in enabled


def staff_pipeline_create_allowed(profile):
    return bool(profile and profile.get('active') is True and profile.get('tenant_status') == 'active'
                and staff_pipeline_editor_enabled(profile.get('tenant_id'))
                and TenantPolicy(profile).allows_action('deals', 'view'))


def can_see_staff_created_pipeline(profile, pipeline_id, creator):
    if creator is None or profile is None or profile.get('role') == 'owner':
        return True
    assigned = TenantPolicy(profile).member_settings.get('pipeline_ids')
    return (str(profile.get('telegram_id')) == creator
            or (isinstance(assigned, list) and str(pipeline_id) in {str(item) for item in assigned}))


def staff_pipeline_edit_allowed(profile, pipeline_id, creator=None):
    if not staff_pipeline_create_allowed(profile) or not can_see_staff_created_pipeline(profile, pipeline_id, creator):
        return False
    if creator is not None:
        return True
    policy = TenantPolicy(profile)
    assigned = policy.member_settings.get('pipeline_ids')
    if assigned is not None and not isinstance(assigned, list):
        return False
    if assigned:
        return str(pipeline_id) in {str(item) for item in assigned}
    return policy.action_scope('deals', 'view') in (None, 'all')


def is_staff_editor_command(command):
    if is_staff_layout_command(command):
        return True
    if not isinstance(command, dict) or command.get('source') != 'native' or 'pipeline_id' not in command:
        return False
    action = command.get('action')
    fields = set(command) - {'source', 'action', 'pipeline_id'}
    return ((action == 'create_pipeline' and fields == {'name', 'initial_stage'})
            or (action == 'rename_pipeline' and fields == {'name'})
            or (action == 'create_stage' and fields == {'stage_id', 'name'})
            or (action == 'edit_stage' and fields in ({'stage_id', 'color'}, {'stage_id', 'color', 'name'})))


def _staff_pipeline_save(cur, tenant, actor, command, profile):
    action, pid = command['action'], command['pipeline_id']
    created = True
    if action == 'create_pipeline':
        result = _save_native(cur, tenant, command, actor=actor, staff_create=True)
        created = result.pop('_staff_created')
    else:
        if not staff_pipeline_edit_allowed(profile, pid, _native_pipeline_creator(cur, tenant, pid)):
            raise ColumnError('column_owner_required', 403)
        pipeline = _native_pipeline(cur, tenant, pid, include_stage_visibility=True)
        visible = {str(row['stage_id']) for row in pipeline['stages']
                   if row['visible'] and row['name'].strip().casefold() not in ('неразобранное', 'unsorted')}
        stage = command.get('stage_id')
        existing = {row['stage_id'] for row in pipeline['stages']}
        if ((action in ('edit_stage', 'move_stage') and stage not in visible)
                or (action == 'move_stage' and command['anchor_id'] not in visible)
                or (action == 'create_stage' and stage in existing and stage not in visible)):
            raise ColumnError('stage_outside_pipeline', 409)
        if action == 'edit_stage' and command.get('name', '').casefold() in ('неразобранное', 'unsorted'):
            raise ColumnError('invalid_column_name')
        result = _save_native(cur, tenant, command, actor=actor, final_color_grant=True)
    rows = _native_pipeline(cur, tenant, pid, include_stage_visibility=True)['stages']
    result['stages'] = [{**_public_native_stage(row), 'can_edit_stage_layout': not row.get('system_final_outcome'),
                             **({'can_rename_stage': True, 'can_color_stage': True} if row.get('system_final_outcome') else {})}
                        for row in rows if row['visible']
                        and row['name'].strip().casefold() not in ('неразобранное', 'unsorted')]
    result.update(can_manage_columns=False, can_edit_native_pipeline=True)
    if created:
        cur.execute("""INSERT INTO saas_tenant_audit_events
            (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
            VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s::jsonb)""",
            (str(uuid.uuid4()), tenant, actor, 'native_pipeline_' + action,
             'pipeline_stage' if command.get('stage_id') else 'pipeline',
             command.get('stage_id', pid), _json({'pipeline_id': pid})))
    return result


def _native_pipeline_creator(cur, tenant, pid):
    cur.execute("""SELECT settings->>'staff_editor_telegram_id' AS creator FROM saas_tenant_pipelines
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND active FOR UPDATE""", (tenant, pid))
    row = cur.fetchone()
    return row['creator'] if row else None


def _staff_layout_save(cur, tenant, actor, command):
    from tenant_scoped_access_store import read_access_profile
    action, pid = command['action'], command['pipeline_id']
    rename = action == 'edit_stage'
    if not is_staff_editor_command(command):
        raise ColumnError('column_owner_required', 403)
    profile = read_access_profile(cur, tenant, actor, lock=True)
    if staff_pipeline_create_allowed(profile):
        return _staff_pipeline_save(cur, tenant, actor, command, profile)
    if not is_staff_layout_command(command):
        raise ColumnError('column_owner_required', 403)
    if (not staff_stage_layout_allowed(profile, pid)
            or not can_see_staff_created_pipeline(profile, pid, _native_pipeline_creator(cur, tenant, pid))):
        raise ColumnError('column_owner_required', 403)
    pipeline = _native_pipeline(cur, tenant, pid)
    cur.execute("""SELECT stage_id FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s
          AND settings->'visible' IS DISTINCT FROM 'false'::jsonb
          AND LOWER(TRIM(name)) NOT IN ('неразобранное','unsorted')""", (tenant, pid))
    visible = {str(row['stage_id']) for row in cur.fetchall()}
    if command['stage_id'] not in visible or (action == 'move_stage' and command['anchor_id'] not in visible):
        raise ColumnError('stage_outside_pipeline', 409)
    if rename and command['name'].casefold() in ('неразобранное', 'unsorted'):
        raise ColumnError('invalid_column_name')
    result = _save_native(cur, tenant, command, actor=actor)
    result['can_manage_columns'] = False
    for item in result['stages']:
        permitted = str(item['stage_id']) in visible
        item['can_edit_stage_layout'] = permitted and not item.get('system_final')
        if item.get('system_final'):
            item['can_rename_stage'] = permitted
            item['can_color_stage'] = False
    audit_value = {'pipeline_id': pid, **({ 'name': command['name'] } if rename else
                                         {'anchor_id': command['anchor_id'], 'position': command['position']})}
    cur.execute("""INSERT INTO saas_tenant_audit_events
        (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
        VALUES(%s::uuid,%s::uuid,%s,%s,'pipeline_stage',%s,%s::jsonb)""",
        (str(uuid.uuid4()), tenant, actor,
         'native_deal_stage_renamed' if rename else 'native_deal_stage_reordered',
         command['stage_id'], _json(audit_value)))
    return result


def color(value):
    return value.lower() if isinstance(value, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', value) else None


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 180 or '\x00' in value:
        raise ColumnError('invalid_column_name')
    return value.strip()


def normalize(command):
    if not isinstance(command, dict) or command.get('source') not in ('native', 'kommo'):
        raise ColumnError('invalid_column_change')
    fields = {
        'create_pipeline': {'name', 'initial_stage'}, 'create_stage': {'stage_id', 'name'}, 'rename_pipeline': {'name'}, 'edit_stage': {'stage_id', 'name', 'color'},
        'move_stage': {'stage_id', 'anchor_id', 'position'}, 'delete_stage': {'stage_id'},
        'preview_delete_stage': {'stage_id'}, 'reset': set(),
    }
    action = command.get('action')
    if not isinstance(action, str) or action not in fields:
        raise ColumnError('invalid_column_change')
    provided = set(command) - {'source', 'pipeline_id', 'action'}
    valid_fields = provided == fields[action] or (
        action == 'edit_stage' and {'stage_id'} < provided < fields[action]) or (
        action == 'delete_stage' and provided == {'stage_id', 'confirmation_token', 'confirm_move'})
    if 'pipeline_id' not in command or not valid_fields:
        raise ColumnError('invalid_column_change')
    result = dict(command)
    for key in result.keys() & {'pipeline_id', 'stage_id', 'anchor_id'}:
        if not isinstance(result[key], str) or not result[key].strip() or len(result[key]) > 120 or '\x00' in result[key]:
            raise ColumnError('invalid_column_id')
    if 'name' in result:
        result['name'] = _name(result['name'])
    if action == 'create_pipeline':
        if result['source'] != 'native' or not re.fullmatch(r'native-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', result['pipeline_id']):
            raise ColumnError('invalid_column_change')
        result['initial_stage'] = _name(result['initial_stage'])
        if result['initial_stage'].casefold() in ('неразобранное', 'unsorted'):
            raise ColumnError('invalid_column_name')
    if action == 'create_stage':
        if result['source'] != 'native' or not re.fullmatch(r'stage-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', result['stage_id']):
            raise ColumnError('invalid_column_change')
        if result['name'].casefold() in ('неразобранное', 'unsorted'):
            raise ColumnError('invalid_column_name')
    if result.get('color') is not None:
        result['color'] = color(result['color'])
        if not result['color']:
            raise ColumnError('invalid_column_color')
    if action == 'move_stage' and result['position'] not in ('before', 'after'):
        raise ColumnError('invalid_column_position')
    if action in ('delete_stage', 'preview_delete_stage') and result['source'] != 'native':
        raise ColumnError('invalid_column_change')
    if 'confirmation_token' in result and (not isinstance(result['confirmation_token'], str)
            or not re.fullmatch(r'[a-f0-9]{64}', result['confirmation_token'])
            or type(result['confirm_move']) is not bool):
        raise ColumnError('invalid_column_change')
    if action == 'reset' and result['source'] != 'kommo':
        raise ColumnError('invalid_column_change')
    return result


def store_original(cur, binding, pipelines):
    catalog = {}
    for item in pipelines:
        pid = str(item['id'])
        embedded = item.get('_embedded')
        stages = embedded.get('statuses') if isinstance(embedded, dict) else None
        if not isinstance(stages, list) or len(stages) > 250:
            return
        ordered = []
        for stage in stages:
            if not isinstance(stage, dict) or not re.fullmatch(r'[1-9][0-9]{0,18}', str(stage.get('id', ''))):
                return
            value = stage.get('sort')
            ordered.append((value if type(value) is int else len(ordered), {
                'stage_id': str(stage['id']), 'name': str(stage.get('name') or '')[:180],
                'color': color(stage.get('color')),
            }))
        if len({stage['stage_id'] for _, stage in ordered}) != len(ordered):
            return
        catalog[pid] = {'name': str(item.get('name') or '')[:180],
                        'stages': [stage for _, stage in sorted(ordered, key=lambda pair: pair[0])]}
    cur.execute("""INSERT INTO saas_crm_kommo_board_catalog(tenant_id,account_id,original_catalog)
        VALUES(%s::uuid,%s,%s::jsonb) ON CONFLICT(tenant_id,account_id) DO UPDATE
        SET original_catalog=EXCLUDED.original_catalog
        WHERE saas_crm_kommo_board_catalog.original_catalog IS DISTINCT FROM EXCLUDED.original_catalog""",
        (binding.tenant_id, binding.account_id, _json(catalog)))


def _project(pipeline, original, override, *, editable):
    ids = {str(stage['stage_id']) for stage in pipeline['stages']}
    defaults = {stage['stage_id']: stage for stage in original.get('stages', []) if stage['stage_id'] in ids}
    settings = override.get('stages', {})
    stages = {}
    for stage in pipeline['stages']:
        sid = str(stage['stage_id'])
        remote, local = defaults.get(sid, {}), settings.get(sid, {})
        stages[sid] = {**stage, 'name': local.get('name') or remote.get('name') or stage['name'],
                       'color': local.get('color', remote.get('color'))}
        if editable:
            stages[sid]['has_color_override'] = 'color' in local
    order = list(dict.fromkeys([*override.get('order', []), *defaults, *stages]))
    return {**pipeline, 'name': override.get('name') or original.get('name') or pipeline['name'],
            'stages': [stages[sid] for sid in order if sid in stages],
            'can_manage_columns': editable, 'has_column_overrides': bool(override)}


def _project_all(catalog, row, editable):
    original = row.get('original_catalog', {})
    overrides = row.get('overrides', {})
    return [_project(pipeline, original.get(str(pipeline['pipeline_id']), {}),
                     overrides.get(str(pipeline['pipeline_id']), {}), editable=editable) for pipeline in catalog]


def kommo_presentation(tenant_id, catalog, *, owner):
    if not catalog:
        return catalog
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            binding = current_binding(cur, tenant_id, lock=False)
            if not binding:
                return catalog
            cur.execute("""SELECT original_catalog,overrides FROM saas_crm_kommo_board_catalog
                WHERE tenant_id=%s::uuid AND account_id=%s""", (tenant_id, binding.account_id))
            return _project_all(catalog, cur.fetchone() or {}, owner)


def _new_order(stages, command):
    original = [str(s['stage_id']) for s in stages]
    sid, anchor = command['stage_id'], command['anchor_id']
    if sid == anchor or sid not in original or anchor not in original:
        raise ColumnError('stage_outside_pipeline', 409)
    order = original.copy()
    order.remove(sid)
    order.insert(order.index(anchor) + (command['position'] == 'after'), sid)
    return order if order != original else None


def _native_pipeline(cur, tenant, pid, *, include_stage_visibility=False):
    cur.execute("""SELECT pipeline_id,name FROM saas_tenant_pipelines
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND active
          AND (settings->>'provider'='beintaskbot'
               OR (COALESCE(settings->>'provider','')='' AND pipeline_id !~ '^[1-9][0-9]*$'))
        FOR UPDATE""", (tenant, pid))
    pipeline = cur.fetchone()
    if not pipeline:
        raise ColumnError('pipeline_unavailable', 404)
    cur.execute("""SELECT stage_id,name,settings->>'color' AS color,system_final_outcome,
          settings->'visible' IS DISTINCT FROM 'false'::jsonb AS visible FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s ORDER BY (system_final_outcome IS NOT NULL),
            CASE system_final_outcome WHEN 'won' THEN 0 WHEN 'lost' THEN 1 END NULLS LAST, sort_order,name,stage_id FOR UPDATE""", (tenant, pid))
    stages = cur.fetchall()
    if not include_stage_visibility:
        stages = [_public_native_stage(stage) for stage in stages]
    return {**pipeline, 'stages': stages, 'can_manage_columns': True}


def _public_native_stage(stage):
    from tenant_native_final_stages import stage_metadata
    return {**{key:stage[key] for key in ('stage_id','name','color')},
            **stage_metadata(stage.get('system_final_outcome'), stage['name'])}


def _check_stage_configuration(cur, tenant, pid, sid):
    scope = (tenant, pid, sid)
    cur.execute("""SELECT settings FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s""", scope)
    settings = cur.fetchone()['settings']
    if not isinstance(settings, dict) or set(settings) - {'color', 'visible'}:
        raise ColumnError('stage_has_configuration', 409)
    cur.execute("SELECT to_regclass('saas_ai_agents') IS NOT NULL AS present")
    if cur.fetchone()['present']:
        # Serialize against save_agent's stage validation and configuration write.
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                    ('ai-agent-config:'+str(tenant),))
        cur.execute("""SELECT EXISTS(
            SELECT 1 FROM saas_ai_agents WHERE tenant_id=%s::uuid AND archived_at IS NULL
              AND scopes @> jsonb_build_array(jsonb_build_object('pipeline_id',%s::text,'stage_id',%s::text))
            ) AS used""", scope)
        if cur.fetchone()['used']:
            raise ColumnError('stage_has_configuration', 409)


def _stage_delete_plan(cur, tenant, actor, pipeline, sid):
    """Return a version of the exact, locked cohort, without fetching contact details."""
    from tenant_crm_native_access import CRMAccessError, current_access
    from tenant_kommo_native_placement import native_placement, ready
    from tenant_kommo_local_state import enabled
    from tenant_kommo_board_provenance import digest

    pid = pipeline['pipeline_id']
    stages = pipeline['stages']
    source = next((item for item in stages if item['stage_id'] == sid), None)
    if not source:
        raise ColumnError('stage_outside_pipeline', 409)
    if source.get('system_final_outcome'):
        raise ColumnError('system_final_stage',409)
    survivors = [item for item in stages if item['stage_id'] != sid and not item.get('system_final_outcome')
                 and item['name'].strip().casefold() not in {'неразобранное', 'unsorted'}]
    if not survivors:
        raise ColumnError('last_pipeline_stage', 409)
    _check_stage_configuration(cur, tenant, pid, sid)

    # The tenant and both stages are already locked. Native moves into the
    # source are fenced by its FK; local Kommo placement writers lock tenant
    # first and share-lock the target stage before writing a new reference.
    scope = (tenant, pid, sid)
    cur.execute("""SELECT id::text AS id,updated_at,archived_at FROM saas_crm_native_deals
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s ORDER BY id FOR UPDATE""", scope)
    native = cur.fetchall()
    if any(row['archived_at'] is not None for row in native):
        raise ColumnError('stage_in_use', 409)

    cur.execute("SELECT to_regclass('saas_crm_kommo_local_state') IS NOT NULL AS present")
    overlays = []
    if cur.fetchone()['present']:
        cur.execute("""SELECT external_id,account_id,connection_generation,value,updated_at
            FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid AND resource='leads'
              AND value->'native_placement'->>'pipeline_id'=%s AND value->'native_placement'->>'stage_id'=%s
            ORDER BY external_id,account_id,connection_generation FOR UPDATE""", scope)
        overlays = cur.fetchall()

    # Empty legacy deletion remains available with a hidden remaining stage,
    # but an occupied stage can only move cards to a visible real destination.
    target = next((stage for stage in survivors if stage['visible']), None)
    if (native or overlays) and target is None:
        raise ColumnError('stage_no_transfer_target', 409)
    target = target or survivors[0]
    if native or overlays:
        try:
            profile = current_access(cur, tenant, actor, 'deals', 'update')
        except CRMAccessError as exc:
            raise ColumnError(exc.code, exc.status) from exc
        if profile.get('role') != 'owner':
            raise ColumnError('column_owner_required', 403)

    proofs = {}
    if overlays:
        # Do not reinterpret archived, historical or unverified placements:
        # they block deletion instead of being discarded or rebound.
        current_binding(cur, tenant)
        policy = TenantPolicy(profile)
        if not enabled(tenant) or kommo_connected(cur, tenant) or not ready(cur) or not policy.kommo_access():
            raise ColumnError('stage_in_use', 409)
        cur.execute("""SELECT d.tenant_id,d.kommo_lead_id,d.pipeline_id,d.status_id,d.raw,
                b.account_id,b.connection_generation,b.source_revision,b.raw_digest
            FROM saas_crm_deals d JOIN saas_crm_board_provenance b ON b.tenant_id=d.tenant_id
                AND b.resource='leads' AND b.external_id=d.kommo_lead_id
            WHERE d.tenant_id=%s::uuid AND d.kommo_lead_id=ANY(%s::bigint[]) AND d.deleted_at IS NULL
            ORDER BY d.kommo_lead_id FOR SHARE OF d,b""",
            (tenant, list(dict.fromkeys(row['external_id'] for row in overlays))))
        proofs = {(row['kommo_lead_id'], row['account_id'], row['connection_generation']): row
                  for row in cur.fetchall()}
        for item in overlays:
            key = (item['external_id'], item['account_id'], item['connection_generation'])
            proof = proofs.get(key)
            raw = (proof or {}).get('raw')
            if (not native_placement(item['value']) or not isinstance(raw, dict)
                    or raw.get('source') == 'connect' or not policy.can_access_kommo_deal(proof)
                    or proof['raw_digest'] != digest(raw)):
                raise ColumnError('stage_in_use', 409)

    # Same count with different IDs, changed row revisions, and reordering or
    # renaming any stage all invalidate the exact receipt without persisting it.
    fingerprint = [
        str(tenant), str(actor), pid, pipeline['name'], sid, target['stage_id'],
        [(stage['stage_id'], stage['name'], stage['visible']) for stage in stages],
        [(row['id'], str(row['updated_at'])) for row in native],
        [(item['external_id'], item['account_id'], item['connection_generation'],
          str(item['updated_at']), item['value']['native_placement']['revision'],
          proofs[(item['external_id'], item['account_id'], item['connection_generation'])]['source_revision'])
         for item in overlays],
    ]
    plan = {'stage_id': sid, 'target_stage_id': target['stage_id'], 'target_stage_name': target['name'],
            'native_count': len(native), 'kommo_count': len(overlays), 'deal_count': len(native) + len(overlays),
            'confirmation_token': sha256(_json(fingerprint).encode('utf-8')).hexdigest()}
    return plan, native, overlays


def _delete_native_stage(cur, tenant, actor, pipeline, command):
    from tenant_crm_relation_contract import ProviderBinding
    from tenant_kommo_local_state import audit, write
    from tenant_sales_deal_events import record

    pid, sid = pipeline['pipeline_id'], command['stage_id']
    supplied = command.get('confirmation_token')
    try:
        plan, native, overlays = _stage_delete_plan(cur, tenant, actor, pipeline, sid)
    except ColumnError as exc:
        if supplied and exc.status == 409:
            raise ColumnError('stage_delete_preview_changed', 409) from exc
        raise
    if not supplied:
        if plan['deal_count']:
            raise ColumnError('stage_in_use', 409)
    elif (not compare_digest(supplied, plan['confirmation_token'])
          or command['confirm_move'] != bool(plan['deal_count'])):
        raise ColumnError('stage_delete_preview_changed', 409)
    target = plan['target_stage_id']

    # Only local placement changes, not stage-entry automation or any provider
    # queue. Originals, assignments, notes, tasks and relationships remain intact.
    if native:
        cur.execute("""UPDATE saas_crm_native_deals SET stage_id=%s,updated_at=clock_timestamp()
            WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s AND id=ANY(%s::uuid[])
            RETURNING id,pipeline_id,stage_id""", (target, tenant, pid, sid, [row['id'] for row in native]))
        moved = cur.fetchall()
        if len(moved) != len(native):
            raise ColumnError('stage_delete_preview_changed', 409)
        for row in moved:
            record(cur, tenant, actor, row, {'pipeline_id': pid, 'stage_id': sid})
    for row in overlays:
        binding = ProviderBinding(str(tenant), 'kommo', row['account_id'], row['connection_generation'])
        item = {**row['value'], 'native_placement': {**row['value']['native_placement'],
            'pipeline_id': pid, 'stage_id': target, 'revision': str(uuid.uuid4())}}
        write(cur, binding, 'leads', row['external_id'], item)
        audit(cur, binding, actor, 'kommo_deal_native_placement', 'kommo_lead', row['external_id'], {
            'from': {'pipeline_id': pid, 'stage_id': sid},
            'to': {'pipeline_id': pid, 'stage_id': target},
            'account_id': binding.account_id, 'connection_generation': binding.connection_generation})

    cur.execute("""DELETE FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s RETURNING name""", (tenant, pid, sid))
    payload = {'pipeline_id': pid, 'name': cur.fetchone()['name']}
    if plan['deal_count']:
        payload.update(target_stage_id=target, native_count=len(native), kommo_count=len(overlays))
    cur.execute("""INSERT INTO saas_tenant_audit_events
        (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
        VALUES(%s::uuid,%s::uuid,%s,'native_deal_stage_deleted','pipeline_stage',%s,%s::jsonb)""",
        (str(uuid.uuid4()), tenant, actor, sid, _json(payload)))


def _save_native(cur, tenant, command, *, actor=None, staff_create=False, final_color_grant=False):
    pid, action = command['pipeline_id'], command['action']
    if action == 'create_pipeline':
        cur.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
            VALUES(%s::uuid,%s,%s,%s::jsonb)
            ON CONFLICT(tenant_id,pipeline_id) DO NOTHING RETURNING pipeline_id""",
            (tenant, pid, command['name'], _json({'provider': 'beintaskbot', **(
                {'staff_editor_telegram_id': str(actor)} if staff_create else {})})))
        created = cur.fetchone()
        if not created and staff_create and _native_pipeline_creator(cur, tenant, pid) != str(actor):
            raise ColumnError('pipeline_already_exists', 409)
        if created:
            cur.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,stage_type,settings)
                VALUES(%s::uuid,%s,'first',%s,'open','{"visible":true}'::jsonb)""",
                (tenant, pid, command['initial_stage']))
        pipeline = _native_pipeline(cur, tenant, pid)
        if pipeline['name'] != command['name'] or not any(
                stage['stage_id'] == 'first' and stage['name'] == command['initial_stage'] for stage in pipeline['stages']):
            raise ColumnError('pipeline_already_exists', 409)
        if staff_create:
            pipeline['_staff_created'] = bool(created)
        return pipeline
    pipeline = _native_pipeline(cur, tenant, pid,
                                include_stage_visibility=action in ('preview_delete_stage', 'delete_stage'))
    protected={row['stage_id'] for row in pipeline['stages'] if row.get('system_final') or row.get('system_final_outcome')}
    final_rename = (action == 'edit_stage' and command.get('stage_id') in protected
                    and set(command) == {'source', 'action', 'pipeline_id', 'stage_id', 'name'})
    final_color = (final_color_grant and action == 'edit_stage' and command.get('stage_id') in protected
                   and set(command) == {'source', 'action', 'pipeline_id', 'stage_id', 'color'})
    if (command.get('stage_id') in protected or command.get('anchor_id') in protected) and not (final_rename or final_color):
        raise ColumnError('system_final_stage',409)
    if final_rename and command['name'].casefold() in ('неразобранное', 'unsorted'):
        raise ColumnError('invalid_column_name')
    if action == 'preview_delete_stage':
        preview, _, _ = _stage_delete_plan(cur, tenant, actor, pipeline, command['stage_id'])
        return {**pipeline, 'stages': [_public_native_stage(stage) for stage in pipeline['stages']],
                'deletion_preview': preview}
    if action == 'delete_stage':
        _delete_native_stage(cur, tenant, actor, pipeline, command)
    elif action == 'rename_pipeline':
        cur.execute("""UPDATE saas_tenant_pipelines SET name=%s,updated_at=now()
            WHERE tenant_id=%s::uuid AND pipeline_id=%s""", (command['name'], tenant, pid))
    elif action == 'create_stage':
        existing = next((row for row in pipeline['stages'] if row['stage_id'] == command['stage_id']), None)
        if existing:
            if existing['name'] != command['name']:
                raise ColumnError('stage_already_exists', 409)
        else:
            cur.execute("""INSERT INTO saas_tenant_pipeline_stages
                (tenant_id,pipeline_id,stage_id,name,stage_type,sort_order,settings)
                SELECT %s::uuid,%s,%s,%s,'open',COALESCE(MAX(sort_order),0)+1,'{"visible":true}'::jsonb
                FROM saas_tenant_pipeline_stages WHERE tenant_id=%s::uuid AND pipeline_id=%s AND system_final_outcome IS NULL""",
                (tenant, pid, command['stage_id'], command['name'], tenant, pid))
    elif action == 'edit_stage':
        if not any(str(row['stage_id']) == command['stage_id'] for row in pipeline['stages']):
            raise ColumnError('stage_outside_pipeline', 409)
        if final_rename:
            from tenant_native_final_stages import authorize_rename
            authorize_rename(cur, tenant, pid, command['stage_id'], command['name'])
        elif final_color:
            from tenant_native_final_stages import authorize_color
            authorize_color(cur, tenant, pid, command['stage_id'], command['color'])
        cur.execute("""UPDATE saas_tenant_pipeline_stages
            SET name=COALESCE(%s,name),settings=CASE WHEN %s THEN (settings-'color')||%s::jsonb ELSE settings END,updated_at=now()
            WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s""",
            (command.get('name'), 'color' in command, _json({'color': command['color']} if command.get('color') else {}),
             tenant, pid, command['stage_id']))
    elif action == 'move_stage':
        order = _new_order([row for row in pipeline['stages'] if row['stage_id'] not in protected], command)
        if order is not None:
            cur.execute("""UPDATE saas_tenant_pipeline_stages s SET sort_order=ordered.position,updated_at=now()
                FROM unnest(%s::text[]) WITH ORDINALITY AS ordered(id,position)
                WHERE s.tenant_id=%s::uuid AND s.pipeline_id=%s AND s.stage_id=ordered.id
                  AND s.sort_order<>ordered.position""", (order, tenant, pid))
    return _native_pipeline(cur, tenant, pid)


def _save_kommo(cur, binding, profile, command):
    pid, action = command['pipeline_id'], command['action']
    base = next((p for p in TenantPolicy(profile).deal_board() if str(p['pipeline_id']) == pid), None)
    if not base:
        raise ColumnError('pipeline_unavailable', 404)
    cur.execute("""INSERT INTO saas_crm_kommo_board_catalog(tenant_id,account_id)
        VALUES(%s::uuid,%s) ON CONFLICT DO NOTHING""", (binding.tenant_id, binding.account_id))
    cur.execute("""SELECT original_catalog,overrides FROM saas_crm_kommo_board_catalog
        WHERE tenant_id=%s::uuid AND account_id=%s FOR UPDATE""", (binding.tenant_id, binding.account_id))
    row = cur.fetchone()
    defaults, overrides = row['original_catalog'].get(pid, {}), row['overrides']
    local = overrides.get(pid, {})
    if action == 'reset':
        overrides.pop(pid, None)
    else:
        if action == 'rename_pipeline':
            local['name'] = command['name']
        elif action == 'edit_stage':
            sid = command['stage_id']
            if not any(str(stage['stage_id']) == sid for stage in base['stages']):
                raise ColumnError('stage_outside_pipeline', 409)
            stages = local.setdefault('stages', {})
            fields = stages.get(sid, {})
            if 'name' in command:
                fields['name'] = command['name']
            if 'color' in command:
                if command['color']:
                    fields['color'] = command['color']
                else:
                    fields.pop('color', None)
            if fields:
                stages[sid] = fields
            else:
                stages.pop(sid, None)
            if not stages:
                local.pop('stages', None)
        elif action == 'move_stage':
            stages = _project(base, defaults, local, editable=True)['stages']
            order = _new_order(stages, command)
            if order is not None:
                local['order'] = order
        if local:
            overrides[pid] = local
        else:
            overrides.pop(pid, None)
    cur.execute("""UPDATE saas_crm_kommo_board_catalog SET overrides=%s::jsonb
        WHERE tenant_id=%s::uuid AND account_id=%s""", (_json(overrides), binding.tenant_id, binding.account_id))
    return _project(base, defaults, overrides.get(pid, {}), editable=True)


def save(tenant, actor, command):
    command = normalize(command)
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            if command['action'] in ('delete_stage', 'preview_delete_stage'):
                # Same first lock as Kommo placement. Prevent a new reference
                # between the occupancy check and deletion.
                cur.execute('SELECT id FROM saas_tenants WHERE id=%s::uuid FOR UPDATE', (tenant,))
            binding = current_binding(cur, tenant) if command['source'] == 'kommo' else None
            cur.execute("""SELECT t.modules,t.onboarding,t.status,m.permissions,m.role,m.active
                FROM saas_tenants t JOIN saas_tenant_members m ON m.tenant_id=t.id
                WHERE t.id=%s::uuid AND t.owner_telegram_id=%s AND m.telegram_id=%s
                FOR SHARE OF t,m""", (tenant, actor, actor))
            current = cur.fetchone()
            if not current or current['status'] != 'active' or current['role'] != 'owner' or current['active'] is not True:
                result = _staff_layout_save(cur, tenant, actor, command)
            elif command['source'] == 'native':
                result = _save_native(cur, tenant, command, actor=actor, final_color_grant=True)
                for item in result['stages']:
                    if item.get('system_final'):
                        item.update(can_rename_stage=True, can_color_stage=True, can_edit_stage_layout=False)
            else:
                if not binding:
                    raise ColumnError('pipeline_unavailable', 409)
                profile = {**current, 'tenant_id': tenant, 'telegram_id': actor, 'workflow': _read_tenant_workflow(cur, tenant)}
                result = _save_kommo(cur, binding, profile, command)
        conn.commit()
    return result
