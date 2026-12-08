"""Workspace-wide pipeline and stage presentation. No deal or provider writes."""
import os
import re
import uuid

from tenant_crm_relation_identity import current_binding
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


def _staff_layout_save(cur, tenant, actor, command):
    from tenant_scoped_access_store import read_access_profile
    action, pid = command['action'], command['pipeline_id']
    rename = action == 'edit_stage'
    if not is_staff_layout_command(command):
        raise ColumnError('column_owner_required', 403)
    profile = read_access_profile(cur, tenant, actor, lock=True)
    if not staff_stage_layout_allowed(profile, pid):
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
        item['can_edit_stage_layout'] = str(item['stage_id']) in visible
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
        'move_stage': {'stage_id', 'anchor_id', 'position'}, 'delete_stage': {'stage_id'}, 'reset': set(),
    }
    action = command.get('action')
    if not isinstance(action, str) or action not in fields:
        raise ColumnError('invalid_column_change')
    provided = set(command) - {'source', 'pipeline_id', 'action'}
    valid_fields = provided == fields[action] or (
        action == 'edit_stage' and {'stage_id'} < provided < fields[action])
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
    if action == 'delete_stage' and result['source'] != 'native':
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


def _native_pipeline(cur, tenant, pid):
    cur.execute("""SELECT pipeline_id,name FROM saas_tenant_pipelines
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND active
          AND (settings->>'provider'='beintaskbot'
               OR (COALESCE(settings->>'provider','')='' AND pipeline_id !~ '^[1-9][0-9]*$'))
        FOR UPDATE""", (tenant, pid))
    pipeline = cur.fetchone()
    if not pipeline:
        raise ColumnError('pipeline_unavailable', 404)
    cur.execute("""SELECT stage_id,name,settings->>'color' AS color FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s ORDER BY sort_order,name,stage_id FOR UPDATE""", (tenant, pid))
    return {**pipeline, 'stages': cur.fetchall(), 'can_manage_columns': True}


def _delete_native_stage(cur, tenant, actor, pipeline, sid):
    pid = pipeline['pipeline_id']
    if not any(stage['stage_id'] == sid for stage in pipeline['stages']):
        raise ColumnError('stage_outside_pipeline', 409)
    if len(pipeline['stages']) <= 1:
        raise ColumnError('last_pipeline_stage', 409)

    # Pipeline/stage rows are already locked. The native-deal FK serializes
    # inserts and moves, and imported placements use a tenant write lock plus
    # FOR SHARE on the destination stage. Check after obtaining these locks.
    scope = (tenant, pid, sid)
    cur.execute('''SELECT EXISTS(
        SELECT 1 FROM saas_crm_native_deals
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s
        ) AS used''', scope)
    if cur.fetchone()['used']:
        raise ColumnError('stage_in_use', 409)
    cur.execute("SELECT to_regclass('saas_crm_kommo_local_state') IS NOT NULL AS present")
    if cur.fetchone()['present']:
        # Include historical/archived overlays and all connection generations.
        cur.execute('''SELECT EXISTS(
            SELECT 1 FROM saas_crm_kommo_local_state
            WHERE tenant_id=%s::uuid AND resource='leads'
              AND value->'native_placement'->>'pipeline_id'=%s
              AND value->'native_placement'->>'stage_id'=%s
            ) AS used''', scope)
        if cur.fetchone()['used']:
            raise ColumnError('stage_in_use', 409)
    cur.execute('''SELECT settings FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s''', scope)
    settings = cur.fetchone()['settings']
    if set(settings) - {'color', 'visible'}:
        raise ColumnError('stage_has_configuration', 409)
    cur.execute("SELECT to_regclass('saas_ai_agents') IS NOT NULL AS present")
    if cur.fetchone()['present']:
        cur.execute('''SELECT EXISTS(
            SELECT 1 FROM saas_ai_agents WHERE tenant_id=%s::uuid AND archived_at IS NULL
              AND scopes @> jsonb_build_array(jsonb_build_object('pipeline_id',%s::text,'stage_id',%s::text))
            ) AS used''', scope)
        if cur.fetchone()['used']:
            raise ColumnError('stage_has_configuration', 409)
    cur.execute('''DELETE FROM saas_tenant_pipeline_stages
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s RETURNING name''', scope)
    name = cur.fetchone()['name']
    cur.execute('''INSERT INTO saas_tenant_audit_events
        (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
        VALUES(%s::uuid,%s::uuid,%s,'native_deal_stage_deleted','pipeline_stage',%s,%s::jsonb)''',
        (str(uuid.uuid4()), tenant, actor, sid, _json({'pipeline_id': pid, 'name': name})))


def _save_native(cur, tenant, command, *, actor=None):
    pid, action = command['pipeline_id'], command['action']
    if action == 'create_pipeline':
        cur.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
            VALUES(%s::uuid,%s,%s,'{"provider":"beintaskbot"}'::jsonb)
            ON CONFLICT(tenant_id,pipeline_id) DO NOTHING RETURNING pipeline_id""",
            (tenant, pid, command['name']))
        if cur.fetchone():
            cur.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,stage_type,settings)
                VALUES(%s::uuid,%s,'first',%s,'open','{"visible":true}'::jsonb)""",
                (tenant, pid, command['initial_stage']))
        pipeline = _native_pipeline(cur, tenant, pid)
        if pipeline['name'] != command['name'] or not any(
                stage['stage_id'] == 'first' and stage['name'] == command['initial_stage'] for stage in pipeline['stages']):
            raise ColumnError('pipeline_already_exists', 409)
        return pipeline
    pipeline = _native_pipeline(cur, tenant, pid)
    if action == 'delete_stage':
        _delete_native_stage(cur, tenant, actor, pipeline, command['stage_id'])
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
                FROM saas_tenant_pipeline_stages WHERE tenant_id=%s::uuid AND pipeline_id=%s""",
                (tenant, pid, command['stage_id'], command['name'], tenant, pid))
    elif action == 'edit_stage':
        if not any(str(row['stage_id']) == command['stage_id'] for row in pipeline['stages']):
            raise ColumnError('stage_outside_pipeline', 409)
        cur.execute("""UPDATE saas_tenant_pipeline_stages
            SET name=COALESCE(%s,name),settings=CASE WHEN %s THEN (settings-'color')||%s::jsonb ELSE settings END,updated_at=now()
            WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s""",
            (command.get('name'), 'color' in command, _json({'color': command['color']} if command.get('color') else {}),
             tenant, pid, command['stage_id']))
    elif action == 'move_stage':
        order = _new_order(pipeline['stages'], command)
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
            if command['action'] == 'delete_stage':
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
                result = _save_native(cur, tenant, command, actor=actor)
            else:
                if not binding:
                    raise ColumnError('pipeline_unavailable', 409)
                profile = {**current, 'tenant_id': tenant, 'telegram_id': actor, 'workflow': _read_tenant_workflow(cur, tenant)}
                result = _save_kommo(cur, binding, profile, command)
        conn.commit()
    return result
