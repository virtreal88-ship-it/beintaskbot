from uuid import UUID

import pytest

from test_kommo_board_provenance_postgres import board, db, seed, source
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
    assert [row['stage_id'] for row in result['stages'] if not row.get('system_final')]==['first']
    assert {row['outcome'] for row in result['stages'] if row.get('system_final')}=={'won','lost'}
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


def preview(stage='empty', **change):
    return columns.save(A, 11, command(stage, action='preview_delete_stage', **change))['deletion_preview']


def confirm(plan, **change):
    return columns.save(A, 11, command(plan['stage_id'], confirmation_token=plan['confirmation_token'],
                                       confirm_move=bool(plan['deal_count']), **change))


def create_native_deal(stages, n=1, stage='empty', tenant=A):
    ident=str(UUID(int=n))
    stages.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id,description)
        VALUES(%s,%s,'Native deal','own',%s,'Keep description')""", (ident,tenant,stage))
    stages.commit()
    return ident


def native_rows(stages, tenant=A):
    return stages.execute("""SELECT id::text,stage_id,description
        FROM saas_crm_native_deals WHERE tenant_id=%s AND pipeline_id='own' ORDER BY id""",(tenant,))


def test_preview_is_read_only_and_confirmation_moves_to_first_remaining_stage(stages):
    n1=create_native_deal(stages,1)
    n2=create_native_deal(stages,2)
    other=create_native_deal(stages,3,tenant=B)
    stages.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,sort_order)
        VALUES(%s,'own','later','Alphabetically first',10)""",(A,))
    stages.commit()

    plan=preview()
    assert plan == {'stage_id':'empty','target_stage_id':'first','target_stage_name':'first',
                    'native_count':2,'kommo_count':0,'deal_count':2,'confirmation_token':plan['confirmation_token']}
    assert len(plan['confirmation_token'])==64
    assert [row['stage_id'] for row in native_rows(stages)]==['empty','empty']
    assert not stages.execute("SELECT action FROM saas_tenant_audit_events WHERE action='native_deal_stage_deleted'")
    stages.commit()
    rejected('empty', 'stage_in_use')
    rejected('empty', 'stage_delete_preview_changed', confirmation_token=plan['confirmation_token'], confirm_move=False)

    moved=confirm(plan)
    assert [row['stage_id'] for row in moved['stages'] if not row.get('system_final')]==['first','later']
    assert {row['outcome'] for row in moved['stages'] if row.get('system_final')}=={'won','lost'}
    assert native_rows(stages)==[{'id':ident,'stage_id':'first','description':'Keep description'} for ident in (n1,n2)]
    assert native_rows(stages,B)==[{'id':other,'stage_id':'empty','description':'Keep description'}]
    assert len(stages.execute("""SELECT 1 FROM saas_tenant_audit_events
        WHERE action='deal_lifecycle_recorded' AND payload->>'stage'='first' """))==2
    assert stages.execute("""SELECT payload FROM saas_tenant_audit_events WHERE action='native_deal_stage_deleted'""")==[
        {'payload':{'pipeline_id':'own','name':'empty','target_stage_id':'first','native_count':2,'kommo_count':0}}]
    stages.commit()
    rejected('empty', 'stage_delete_preview_changed', confirmation_token=plan['confirmation_token'], confirm_move=True)


def test_equal_count_changed_cohort_and_changed_target_both_require_new_preview(stages):
    one=create_native_deal(stages,1)
    create_native_deal(stages,2,stage='first')
    stages.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,sort_order)
        VALUES(%s,'own','later','Later stage',10)""",(A,))
    stages.commit()
    old=preview()
    stages.execute("""UPDATE saas_crm_native_deals SET stage_id=CASE
        WHEN id=%s::uuid THEN 'first' ELSE 'empty' END WHERE tenant_id=%s AND pipeline_id='own'""",(one,A))
    stages.commit()
    rejected('empty', 'stage_delete_preview_changed', confirmation_token=old['confirmation_token'], confirm_move=True)
    again=preview()
    assert old['deal_count']==again['deal_count']==1
    assert old['confirmation_token']!=again['confirmation_token']

    columns.save(A,11,{'source':'native','action':'move_stage','pipeline_id':'own',
                       'stage_id':'later','anchor_id':'first','position':'before'})
    rejected('empty', 'stage_delete_preview_changed', confirmation_token=again['confirmation_token'], confirm_move=True)
    current=preview()
    assert current['target_stage_id']=='later'
    assert [row['stage_id'] for row in native_rows(stages)]==['first','empty']
    stages.commit()
    confirm(current)
    assert [row['stage_id'] for row in native_rows(stages)]==['first','later']


def test_preview_detects_same_deal_modified_and_archived_reference(stages):
    ident=create_native_deal(stages)
    previous=preview()
    stages.execute("""UPDATE saas_crm_native_deals SET updated_at=updated_at+interval '1 second'
        WHERE tenant_id=%s AND id=%s""",(A,ident))
    stages.commit()
    rejected('empty', 'stage_delete_preview_changed', confirmation_token=previous['confirmation_token'], confirm_move=True)
    recent=preview()
    stages.execute("UPDATE saas_crm_native_deals SET archived_at=now() WHERE tenant_id=%s AND id=%s",(A,ident))
    stages.commit()
    rejected('empty', 'stage_delete_preview_changed', confirmation_token=recent['confirmation_token'], confirm_move=True)
    with pytest.raises(columns.ColumnError,match='stage_in_use'):
        preview()
    assert native_rows(stages)[0]['stage_id']=='empty'


def test_moves_confirmed_mixed_cohort_without_changing_original_kommo_or_other_overlays(stages,monkeypatch):
    from tenant_kommo_local_state import migrate,read,write
    from tenant_kommo_native_placement import revision
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    _, observation=seed(stages,'leads',{'id':12,'name':'Synthetic','updated_at':100})
    binding=observation.binding
    stages.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    original={'native_placement':{'pipeline_id':'own','stage_id':'empty','revision':'before'},
              'deal_fields':{'title':'Keep local field'}}
    with stages.cursor() as cur:
        migrate(cur)
        write(cur,binding,'leads',12,original)
    stages.commit()
    ident=create_native_deal(stages)
    query="SELECT raw,pipeline_id,status_id,deleted_at FROM saas_crm_deals WHERE tenant_id=%s AND kommo_lead_id=12"
    cached=stages.execute(query,(A,))
    stages.commit()
    plan=preview()
    assert (plan['native_count'],plan['kommo_count'],plan['deal_count'])==(1,1,2)
    confirm(plan)
    assert native_rows(stages)==[{'id':ident,'stage_id':'first','description':'Keep description'}]
    assert stages.execute(query,(A,))==cached
    with stages.cursor() as cur:
        updated=read(cur,binding,'leads',12)
    assert updated['native_placement']['stage_id']=='first'
    assert updated['native_placement']['pipeline_id']=='own'
    assert revision('original-source',updated['native_placement'])!=revision('original-source',original['native_placement'])
    assert updated['deal_fields']==original['deal_fields']
    assert len(stages.execute("""SELECT 1 FROM saas_tenant_audit_events WHERE action='kommo_deal_native_placement'
        AND entity_id='12' AND payload->'to'->>'stage_id'='first'"""))==1
    stages.rollback()
    stages.execute("DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s AND external_id=12",(A,))
    stages.commit()


def test_reconnection_refuses_confirm_without_moving_native_or_kommo_references(stages,monkeypatch):
    from tenant_kommo_local_state import migrate,read,write
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    _, observation=seed(stages,'leads',{'id':12,'name':'Synthetic','updated_at':100})
    binding=observation.binding
    stages.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    original={'native_placement':{'pipeline_id':'own','stage_id':'empty','revision':'before'}}
    with stages.cursor() as cur:
        migrate(cur)
        write(cur,binding,'leads',12,original)
    stages.commit()
    create_native_deal(stages)
    plan=preview()
    stages.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    stages.commit()
    try:
        rejected('empty','stage_delete_preview_changed',confirmation_token=plan['confirmation_token'],confirm_move=True)
        assert native_rows(stages)[0]['stage_id']=='empty'
        with stages.cursor() as cur:
            assert read(cur,binding,'leads',12)==original
    finally:
        stages.execute("DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s AND external_id=12",(A,))
        stages.commit()


def test_failure_after_writes_rolls_back_stage_moves_and_audit(stages,monkeypatch):
    import tenant_kommo_local_state as local
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS', A)
    _, observation=seed(stages,'leads',{'id':12,'name':'Synthetic','updated_at':100})
    binding=observation.binding
    stages.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    original={'native_placement':{'pipeline_id':'own','stage_id':'empty','revision':'before'}}
    with stages.cursor() as cur:
        local.migrate(cur)
        local.write(cur,binding,'leads',12,original)
    stages.commit()
    ident=create_native_deal(stages)
    plan=preview()
    def fail_after_both_moves(*args,**kwargs):
        # Both rows have already been updated in the same transaction when
        # the audit writer fails. All updates must still be rolled back.
        assert native_rows(stages)==[{'id':ident,'stage_id':'first','description':'Keep description'}]
        with stages.cursor() as cur:
            assert local.read(cur,binding,'leads',12)['native_placement']['stage_id']=='first'
        raise RuntimeError('synthetic audit failure')
    monkeypatch.setattr(local,'audit',fail_after_both_moves)
    try:
        with pytest.raises(RuntimeError,match='synthetic audit failure'):
            confirm(plan)
        assert native_rows(stages)==[{'id':ident,'stage_id':'empty','description':'Keep description'}]
        with stages.cursor() as cur:
            assert local.read(cur,binding,'leads',12)==original
        assert not stages.execute("""SELECT id FROM saas_tenant_audit_events
            WHERE action IN ('native_deal_stage_deleted','deal_lifecycle_recorded')""")
        stages.commit()
        assert preview()==plan
    finally:
        stages.execute("DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s AND external_id=12",(A,))
        stages.commit()



def test_skip_hidden_destination_and_invalidate_preview_if_visibility_changes(stages):
    create_native_deal(stages)
    stages.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,sort_order,settings)
        VALUES(%s::uuid,'own','visible','Visible destination',9,'{"visible":true}')""",(A,))
    stages.execute("""UPDATE saas_tenant_pipeline_stages SET settings='{"visible":false}'
        WHERE tenant_id=%s::uuid AND pipeline_id='own' AND stage_id='first'""",(A,))
    stages.commit()
    first_plan=preview()
    assert first_plan['target_stage_id']=='visible'
    stages.execute("""UPDATE saas_tenant_pipeline_stages SET settings='{"visible":true}'
        WHERE tenant_id=%s::uuid AND pipeline_id='own' AND stage_id='first'""",(A,))
    stages.commit()
    with pytest.raises(columns.ColumnError,match='stage_delete_preview_changed'):
        confirm(first_plan)
    assert native_rows(stages)[0]['stage_id']=='empty'


def test_no_visible_target_for_occupied_stage_and_staff_cannot_preview(stages):
    create_native_deal(stages)
    stages.execute("""UPDATE saas_tenant_pipeline_stages SET settings='{"visible":false}'
        WHERE tenant_id=%s::uuid AND pipeline_id='own' AND stage_id='first'""",(A,))
    stages.commit()
    with pytest.raises(columns.ColumnError,match='stage_no_transfer_target'):
        preview()
    with pytest.raises(columns.ColumnError,match='column_owner_required'):
        columns.save(A,22,command(action='preview_delete_stage'))
    assert native_rows(stages)[0]['stage_id']=='empty'
