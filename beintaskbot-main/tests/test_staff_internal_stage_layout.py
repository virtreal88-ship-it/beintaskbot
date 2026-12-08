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
