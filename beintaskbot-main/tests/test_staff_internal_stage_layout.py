import json

import pytest

from test_native_deal_stage_delete import stages, board, db, source, database, A, B
import tenant_board_columns as columns


def setup_staff(stages, monkeypatch):
    monkeypatch.setenv('CRM_STAFF_STAGE_LAYOUT_TENANTS', A)
    for actor, grants in ((77, ['deals:view']), (78, ['deals:view']), (79, [])):
        stages.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
            VALUES(%s::uuid,%s,'operator','Staff',%s::jsonb)""", (A, actor, json.dumps(grants)))
    stages.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',%s::jsonb)""", (A, json.dumps({
        '77': {'pipeline_ids': ['own']}, '78': {'pipeline_ids': ['other']}, '79': {'pipeline_ids': ['own']},
    })))
    stages.commit()


def action(cmd, **data):
    return {'source': 'native', 'action': cmd, 'pipeline_id': 'own', **data}


def test_staff_renames_and_reorders_only_visible_internal_stages(stages, monkeypatch):
    setup_staff(stages, monkeypatch)
    rows = columns.save(A, 77, action('edit_stage', stage_id='empty', name='Renamed'))
    assert rows['can_manage_columns'] is False
    assert all(row['can_edit_stage_layout'] for row in rows['stages'])
    moved = columns.save(A, 77, action('move_stage', stage_id='empty', anchor_id='first', position='after'))
    assert [row['stage_id'] for row in moved['stages']] == ['first', 'empty']
    counts = stages.execute("""SELECT count(*) AS n FROM saas_tenant_audit_events WHERE tenant_id=%s::uuid
        AND action IN ('native_deal_stage_renamed','native_deal_stage_reordered') AND actor_telegram_id=77""",(A,))
    assert counts[0]['n'] == 2
    stages.commit()


def test_staff_cannot_change_colors_pipeline_or_hidden_target(stages, monkeypatch):
    setup_staff(stages, monkeypatch)
    for actor, cmd in (
        (77, action('edit_stage', stage_id='empty', name='Wrong', color='#123456')),
        (77, action('delete_stage', stage_id='empty')),
        (77, action('rename_pipeline', name='Wrong')),
        (77, {**action('edit_stage', stage_id='empty', name='Wrong'), 'source':'kommo', 'pipeline_id':'20'}),
        (78, action('edit_stage', stage_id='empty', name='Wrong')),
        (79, action('edit_stage', stage_id='empty', name='Wrong')),
    ):
        with pytest.raises(columns.ColumnError, match='column_owner_required'):
            columns.save(A, actor, cmd)
    stages.execute("""UPDATE saas_tenant_pipeline_stages SET settings='{"visible":false}'::jsonb
        WHERE tenant_id=%s::uuid AND pipeline_id='own' AND stage_id='first'""", (A,))
    stages.commit()
    with pytest.raises(columns.ColumnError, match='stage_outside_pipeline'):
        columns.save(A, 77, action('move_stage', stage_id='empty', anchor_id='first', position='before'))
    with pytest.raises(columns.ColumnError, match='column_owner_required'):
        columns.save(B, 77, action('edit_stage', stage_id='empty', name='Wrong'))
    monkeypatch.delenv('CRM_STAFF_STAGE_LAYOUT_TENANTS')
    with pytest.raises(columns.ColumnError, match='column_owner_required'):
        columns.save(A, 77, action('edit_stage', stage_id='empty', name='Wrong'))



def test_http_only_dispatches_narrow_staff_commands(monkeypatch):
    import asyncio
    from unittest.mock import Mock

    import tenant_board_columns_api as api
    from test_tenant_deal_board_preferences import Request

    profile = {'tenant_id': A, 'telegram_id': 77, 'role': 'worker', 'active': True}
    save = Mock(return_value={'pipeline_id': 'own', 'stages': []})
    monkeypatch.setattr(api, 'save', save)
    handler = api.handler(lambda _: profile, 'https://crm.test', Mock())

    def send(command):
        request = Request('POST', command)
        request.content_type = 'application/json'
        request.query = {'expected_tenant_id': A, 'expected_user_id': '77'}
        return asyncio.run(handler(request)).status

    rename = action('edit_stage', stage_id='empty', name='Name')
    reorder = action('move_stage', stage_id='empty', anchor_id='first', position='after')
    for denied in (
        {**rename, 'color': None}, {**rename, 'source': 'kommo'},
        action('edit_stage', stage_id='empty', color='#112233'),
        action('rename_pipeline', name='Name'),
        action('delete_stage', stage_id='empty'),
        {**reorder, 'name': 'Name'},
    ):
        assert send(denied) == 403
    save.assert_not_called()
    assert send(rename) == send(reorder) == 200
    assert [call.args for call in save.call_args_list] == [(A, 77, rename), (A, 77, reorder)]

def test_opted_in_staff_creates_independent_native_access_and_edits_only_authorized_pipeline(stages, monkeypatch):
    import tenant_crm_native_deals as deals

    setup_staff(stages, monkeypatch)
    monkeypatch.setenv('CRM_STAFF_PIPELINE_EDITOR_TENANTS', A)
    monkeypatch.setattr(deals, '_connect', lambda: stages)
    created_id = 'native-11111111-1111-4111-8111-111111111111'
    sid = 'stage-22222222-2222-4222-8222-222222222222'
    request = action('create_pipeline', name='Local funnel', initial_stage='New')
    request['pipeline_id'] = created_id
    result = columns.save(A, 77, request)
    assert columns.save(A, 77, request) == result
    assert stages.execute("""SELECT count(*) AS n FROM saas_tenant_audit_events
        WHERE tenant_id=%s::uuid AND entity_id=%s AND action='native_pipeline_create_pipeline'""",
        (A, created_id))[0]['n'] == 1
    stages.commit()
    assert result['can_edit_native_pipeline'] and not result['can_manage_columns']
    assert result['stages'] == [{'stage_id': 'first', 'name': 'New', 'color': None, 'can_edit_stage_layout': True}]
    assert deals.deal_options(A, actor_id=77)['can_create_native_pipeline']
    assert created_id in {r['pipeline_id'] for r in deals.deal_options(A, actor_id=77)['workflows']
                          if r['can_edit_native_pipeline']}
    assert created_id not in {r['pipeline_id'] for r in deals.deal_options(A, actor_id=78)['workflows']}
    assert created_id in {r['pipeline_id'] for r in deals.deal_options(A, actor_id=11)['workflows']
                          if r['can_manage_columns']}
    assert stages.execute("""SELECT value FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s::uuid AND policy_key='members'""", (A,))[0]['value']['77'] == {'pipeline_ids': ['own']}
    stages.commit()

    def created(cmd, **fields):
        return {**action(cmd, **fields), 'pipeline_id': created_id}

    denied = (
        (A, 78, request, 'pipeline_already_exists'),
        (A, 78, created('rename_pipeline', name='Wrong'), 'column_owner_required'),
        (A, 78, created('edit_stage', stage_id='first', name='Wrong'), 'column_owner_required'),
        (A, 79, request, 'column_owner_required'),
        (B, 77, request, 'column_owner_required'),
        (A, 77, created('delete_stage', stage_id='first'), 'column_owner_required'),
        (A, 77, created('preview_delete_stage', stage_id='first'), 'column_owner_required'),
        (A, 77, {**action('rename_pipeline', name='Wrong'), 'pipeline_id': '20'}, 'column_owner_required'),
        (A, 77, {**action('edit_stage', stage_id='first', name='Wrong'), 'source': 'kommo'}, 'column_owner_required'),
    )
    for tenant, actor, command, error in denied:
        with pytest.raises(columns.ColumnError, match=error):
            columns.save(tenant, actor, command)

    assert columns.save(A, 77, created('rename_pipeline', name='Renamed'))['name'] == 'Renamed'
    columns.save(A, 77, created('create_stage', stage_id=sid, name='Second'))
    result = columns.save(A, 77, created('edit_stage', stage_id=sid, name='Third', color='#112233'))
    assert result['stages'][1]['name'] == 'Third'
    assert result['stages'][1]['color'] == '#112233'
    result = columns.save(A, 77, created('move_stage', stage_id=sid, anchor_id='first', position='before'))
    assert [row['stage_id'] for row in result['stages']] == [sid, 'first']
    assert columns.save(A, 77, action('rename_pipeline', name='Existing shared'))['name'] == 'Existing shared'

    stages.execute("""UPDATE saas_tenant_pipeline_stages SET settings='{"visible":false}'::jsonb
        WHERE tenant_id=%s::uuid AND pipeline_id=%s AND stage_id=%s""", (A, created_id, sid))
    stages.commit()
    with pytest.raises(columns.ColumnError, match='stage_outside_pipeline'):
        columns.save(A, 77, created('edit_stage', stage_id=sid, color='#221122'))
    with pytest.raises(columns.ColumnError, match='stage_outside_pipeline'):
        columns.save(A, 77, created('create_stage', stage_id=sid, name='Third'))
    monkeypatch.delenv('CRM_STAFF_PIPELINE_EDITOR_TENANTS')
    with pytest.raises(columns.ColumnError, match='column_owner_required'):
        columns.save(A, 77, created('rename_pipeline', name='Wrong'))
