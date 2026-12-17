"""Same provenance SQL contracts against disposable localhost PostgreSQL."""
from test_kommo_board_provenance_postgres import (
    db, source, board,
    test_schema_and_legitimate_observation_exact_digest_revision,
    test_connection_changed_between_read_and_record_cannot_stamp,
    test_stale_proof_binding_and_tenant_cannot_read_new_cache,
    test_unobserved_cache_change_invalidates_even_allow_latest,
    test_initial_revision_vs_latest_verified_same_source,
    test_missing_table_fails_closed_without_request_time_ddl,
    test_command_refresh_and_cache_write_rollback_atomically,
    test_schema_rejects_invalid_resource_and_nonpositive_id,
    test_same_id_observation_cannot_stamp_changed_source_payload,
    test_observation_digest_survives_mutation_of_shared_payload_object,
    test_legacy_id_only_observation_does_not_mint_board_proof,
    test_lead_contact_enrichment_allowed_but_relationship_and_stage_change_denied,
)
from test_connect_channel_multiprocess import database


def test_sync_and_local_column_changes_never_move_deals(board, monkeypatch):
    import pytest
    import tenant_board_columns as columns
    import tenant_crm_sync_store as sync
    from tenant_crm_import_provenance import observe_page
    from tenant_deal_board_preferences import preferences
    import tenant_deal_board_preferences as board_preferences
    from tenant_workflow_store import _read_tenant_workflow
    from test_kommo_board_provenance_postgres import A, B, STAMP

    for module in (columns, sync):
        monkeypatch.setattr(module, '_connect', lambda *a, **kw: board)
    def member(tenant, actor):
        return {'tenant_id':tenant, 'telegram_id':actor, 'role':'owner', 'active':True,
                'workflow':_read_tenant_workflow(board.conn.cursor(), tenant)}
    monkeypatch.setattr(board_preferences, 'member', member)
    for pipeline, provider, stages in [('20', 'kommo', ('201','202','203')), ('21', 'kommo', ('211',)),
                                        ('own', 'beintaskbot', ('new','next'))]:
        board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
            VALUES(%s,%s,%s,jsonb_build_object('provider',%s::text))""", (A, pipeline, pipeline, provider))
        for position, stage in enumerate(stages):
            board.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,sort_order)
                VALUES(%s,%s,%s,%s,%s)""", (A, pipeline, stage, stage, position))
    native_id = '00000000-0000-4000-8000-000000000001'
    board.execute("""INSERT INTO saas_crm_native_deals(id,tenant_id,title,pipeline_id,stage_id)
        VALUES(%s,%s,'Native deal','own','new')""", (native_id, A))
    board.execute("""INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,pipeline_id,status_id,name)
        VALUES(%s,55,20,202,'Kommo deal')""", (A,))
    board.commit()

    def capture_deals():
        return (board.execute('SELECT * FROM saas_crm_native_deals'), board.execute('SELECT * FROM saas_crm_deals'))
    original_deals = capture_deals()

    def provider_catalog(name, first):
        statuses = [
            {'id':201,'name':'Intake','sort':30,'color':'#123456'},
            {'id':202,'name':name,'sort':first},
            {'id':203,'name':'Done','sort':20,'color':'#ABABAB'},
        ]
        return {'_embedded': {'pipelines':[{'id':20,'name':'Provider pipeline','_embedded':{'statuses':statuses}}]}}

    def sync_catalog(name, first, domain='synthetic.kommo.com'):
        payload = observe_page(A, 'pipelines', {'provider':'kommo','account_domain':domain,'connected_at':STAMP},
                               provider_catalog(name, first))
        sync.enqueue(A,'leads')
        row = board.execute("SELECT * FROM saas_crm_sync_jobs WHERE tenant_id=%s AND resource='leads'",(A,))[0]
        sync.SyncPageStore(board,row).save_page([],done=False,
            pipeline_catalog=(payload['_embedded']['pipelines'],payload.observation))

    def pipeline():
        return next(item for item in preferences(tenant_id=A,actor_id=11)['catalog'] if item['pipeline_id']==20)

    def local(source, pipeline_id, action, **fields):
        return columns.save(A,11,{'source':source,'pipeline_id':pipeline_id,'action':action,**fields})

    sync_catalog('Review', 10)
    first = pipeline()
    assert first['name']=='Provider pipeline'
    assert [row['stage_id'] for row in first['stages']]==[202,203,201]
    assert [row['color'] for row in first['stages']]==[None,'#ababab','#123456']
    local('kommo','20','rename_pipeline',name='Workspace pipeline')
    local('kommo','20','edit_stage',stage_id='202', name='Workspace stage',color='#010203')
    local('kommo','20','move_stage',stage_id='201',anchor_id='202',position='before')
    sync_catalog('Review updated in Kommo', 40)
    saved = pipeline()
    assert [row['stage_id'] for row in saved['stages']]==[201,202,203]
    assert saved['name']=='Workspace pipeline'
    assert saved['stages'][1]=={'stage_id':202,'name':'Workspace stage','color':'#010203','has_color_override':True}
    assert saved['has_column_overrides'] is True
    reset = local('kommo','20','reset')
    assert [row['stage_id'] for row in reset['stages']]==[203,201,202]
    assert reset['stages'][2]=={'stage_id':202,'name':'Review updated in Kommo','color':None,'has_color_override':False}
    assert reset==pipeline()
    local('kommo','20','rename_pipeline',name='Only in first account')
    board.execute("UPDATE saas_tenant_integrations SET account_domain='other.kommo.com' WHERE tenant_id=%s",(A,))
    board.commit()
    sync_catalog('Changed account', 10, 'other.kommo.com')
    assert pipeline()['name']=='Provider pipeline'

    local('native','own','rename_pipeline',name='Our pipeline')
    local('native','own','edit_stage',stage_id='new',name='Our stage',color='#ffffff')
    result = local('native','own','move_stage',stage_id='next',anchor_id='new',position='before')
    assert [row['stage_id'] for row in result['stages'] if not row.get('system_final')]==['next','new']
    assert {row['outcome'] for row in result['stages'] if row.get('system_final')}=={'won','lost'}
    assert result['name']=='Our pipeline' and result['stages'][1]['color']=='#ffffff'
    with pytest.raises(columns.ColumnError,match='stage_outside_pipeline'):
        local('kommo','20','move_stage',stage_id='202',anchor_id='211',position='before')
    with pytest.raises(columns.ColumnError,match='invalid_column_change'):
        local('native','own','rename_pipeline',name='Broken',color='#ff0000')
    with pytest.raises(columns.ColumnError,match='column_owner_required'):
        columns.save(A,22,{'source':'native','pipeline_id':'own','action':'rename_pipeline','name':'Forbidden'})
    with pytest.raises(columns.ColumnError,match='pipeline_unavailable'):
        columns.save(B,22,{'source':'native','pipeline_id':'own','action':'rename_pipeline','name':'Foreign workspace'})
    assert capture_deals()==original_deals
