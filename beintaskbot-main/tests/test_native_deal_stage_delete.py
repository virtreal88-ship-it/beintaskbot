import pytest

from test_kommo_board_provenance_postgres import board, db, source
from test_tenant_support_inbox import A, B, database
import tenant_board_columns as columns


def command(stage='empty', **replace):
    return {'source': 'native', 'action': 'delete_stage', 'pipeline_id': 'own',
            'stage_id': stage, **replace}


@pytest.fixture
def stages(board, monkeypatch):
    monkeypatch.setattr(columns, '_connect', lambda: board)
    for tenant, pid, provider in ((A, 'own', 'beintaskbot'), (B, 'own', 'beintaskbot'), (A, '20', 'kommo')):
        board.execute('''INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
            VALUES(%s,%s,%s,jsonb_build_object('provider',%s::text))''', (tenant, pid, pid, provider))
        for sid in ('first', 'empty'):
            board.execute('''INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
                VALUES(%s,%s,%s,%s)''', (tenant, pid, sid, sid))
    board.commit()
    return board


def rejected(stage, code, **replace):
    with pytest.raises(columns.ColumnError, match=code) as error:
        columns.save(A, 11, command(stage, **replace))
    assert error.value.status == 409


def test_delete_empty_stage_is_scoped_audited_and_preserves_last(stages):
    result = columns.save(A, 11, command())
    assert [row['stage_id'] for row in result['stages']] == ['first']
    assert len(stages.execute("SELECT tenant_id FROM saas_tenant_pipeline_stages WHERE stage_id='empty'")) == 2
    assert stages.execute('''SELECT actor_telegram_id,entity_id,payload FROM saas_tenant_audit_events
        WHERE action='native_deal_stage_deleted' ''') == [
        {'actor_telegram_id': 11, 'entity_id': 'empty', 'payload': {'pipeline_id': 'own', 'name': 'empty'}}]
    stages.commit()
    rejected('first', 'last_pipeline_stage')
    rejected('empty', 'stage_outside_pipeline')


@pytest.mark.parametrize('archived', [False, True])
def test_preserve_native_deal_even_when_archived(stages, archived):
    stages.execute('''INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,archived_at)
        VALUES('00000000-0000-4000-8000-000000000001',%s,'Native deal','own','empty',
          CASE WHEN %s::boolean THEN now() END)''', (A, archived))
    stages.commit()
    rejected('empty', 'stage_in_use')
    assert len(stages.execute("SELECT id FROM saas_crm_native_deals WHERE tenant_id=%s AND stage_id='empty'",(A,)))==1


def test_preserve_kommo_placement_from_an_old_connection(stages):
    from tenant_kommo_local_state import migrate
    with stages.cursor() as cur:
        migrate(cur)
    stages.execute('''INSERT INTO saas_crm_kommo_local_state
        (tenant_id,resource,external_id,account_id,connection_generation,value)
        VALUES (%s,'leads',123,'another.kommo.com','old-generation',
          '{"native_placement":{"pipeline_id":"own","stage_id":"empty","revision":"old"}}')''',(A,))
    stages.commit()
    try:
        rejected('empty', 'stage_in_use')
    finally:
        stages.execute("DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s AND external_id=123", (A,))
        stages.commit()


def test_preserve_automation_and_deny_provider_or_other_employee(stages):
    stages.execute('''UPDATE saas_tenant_pipeline_stages SET settings='{"native_task":{"enabled":true}}'
        WHERE tenant_id=%s AND pipeline_id='own' AND stage_id='empty' ''', (A,))
    stages.commit()
    rejected('empty', 'stage_has_configuration')
    with pytest.raises(columns.ColumnError, match='column_owner_required'):
        columns.save(A, 22, command())
    with pytest.raises(columns.ColumnError, match='invalid_column_change'):
        columns.save(A, 11, command(source='kommo', pipeline_id='20'))
    with pytest.raises(columns.ColumnError, match='pipeline_unavailable'):
        columns.save(A, 11, command(pipeline_id='20'))


def test_preserve_configured_agent_scope(stages):
    from test_tenant_support_inbox import AGENT
    stages.execute('''INSERT INTO saas_ai_agents(id,tenant_id,name,created_by,scopes)
        VALUES (%s,%s,'Assigned agent',11,'[{"pipeline_id":"own","stage_id":"empty"}]')''', (AGENT,A))
    stages.commit()
    rejected('empty', 'stage_has_configuration')
