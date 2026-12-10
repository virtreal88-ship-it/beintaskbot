"""Native deal case creation uses the real synthetic PostgreSQL schema."""
import json
from uuid import uuid4
import pytest
from test_tenant_support_inbox import db, database, A, B, PROFILE
from tenant_linear_policy import TenantLinearError
from tenant_support_inbox_store import create, detail, listing
from tenant_support_deal_cases import listing as deal_cases


def test_create_from_native_deal_without_chat(db):
    deal,contact,ident=[str(uuid4()) for _ in range(3)]
    db.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone) VALUES(%s::uuid,%s::uuid,'Synthetic contact','+994501234567')",(A,contact))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,'p','s')",(A,))
    db.execute("""INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id,contact_id)
      VALUES(%s::uuid,%s::uuid,'Synthetic sale','p','s',%s::uuid)""",(A,deal,contact))
    db.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
      VALUES(gen_random_uuid(),%s::uuid,11,'deal_lifecycle_recorded','native_deal',%s,%s::jsonb)""",(A,deal,json.dumps({'kind':'created'})))
    db.commit()
    ref={'source':'native','id':deal}
    request={'from_deal':ref,'description':'Synthetic description','request_id':ident}
    receipt=create(PROFILE,request)
    ticket=receipt['ticket']['id']
    assert create(PROFILE,request)['ticket']['id']==ticket
    with pytest.raises(TenantLinearError):
        create(PROFILE,{**request,'description':'A different description'})
    with pytest.raises(TenantLinearError):
        create({'tenant_id':B,'telegram_id':22},request)
    actual=detail(PROFILE,ticket)
    assert actual['messages']==[]
    assert actual['ticket']['related_deal']==ref
    assert actual['ticket']['deal_author_name']=='Owner'
    assert actual['ticket']['contact_name']=='Synthetic contact'
    assert any(row['id']==ticket for row in listing(PROFILE)['tickets'])
    other=str(uuid4())
    db.execute("INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id,contact_id) VALUES(%s::uuid,%s::uuid,'Other sale','p','s',%s::uuid)",(A,other,contact))
    db.commit()
    second=create(PROFILE,{'from_deal':{'source':'native','id':other},'description':'Other deal case','request_id':str(uuid4())})['ticket']
    result=deal_cases(PROFILE,ref)
    assert [row['id'] for row in result['tickets']]==[ticket] and second['id']!=ticket
    assert result['deal_scope']=={'deal_source':'native','deal_id':deal,'tenant_id':A,'actor_id':'11'}
    assert result['tickets'][0]['description']=='Synthetic description'
    assert result['tickets'][0]['creator_name']=='Owner'
    assert result['tickets'][0]['can_delete'] is True


def test_local_task_deal_change_persists_in_isolated_sql(db,monkeypatch):
    import tenant_task_flow as flow
    import tenant_task_deal_binding as binding
    monkeypatch.setattr(flow,'_connect',lambda:db)
    deal,task=[str(uuid4()) for _ in range(2)]
    with db.cursor() as cur:
        binding.migrate(cur)
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,'p','s')",(A,))
    db.execute("INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id) VALUES(%s::uuid,%s::uuid,'Linked sale','p','s')",(A,deal))
    db.execute("INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,created_by,due_at) VALUES(%s::uuid,%s::uuid,'Task',11,11,now())",(A,task))
    db.commit()
    card=flow.read(PROFILE,source='native',task_id=task)['task']['task_deal_binding']
    assert card['linked'] is False and card['editable'] is True
    result=binding.change(PROFILE,'native',task,{'deal':{'source':'native','id':deal},'revision':card['revision']})
    assert result['link']['id']==deal
    assert flow.read(PROFILE,source='native',task_id=task)['task']['task_deal_binding']==result
    removal=binding.change(PROFILE,'native',task,{'deal':None,'revision':result['revision']})
    assert removal['linked'] is False
    assert db.query('SELECT deal_id::text FROM saas_crm_native_tasks WHERE id=%s::uuid',(task,))==[{'deal_id':None}]

def test_kommo_task_link_uses_current_cached_proof_and_keeps_provider_row(db,monkeypatch):
    import tenant_task_flow as flow
    import tenant_task_deal_binding as binding
    from tenant_crm_relation_identity import current_binding
    from tenant_kommo_board_provenance import digest
    monkeypatch.setattr(flow,'_connect',lambda:db)
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',A)
    deal=str(uuid4())
    task='501'
    raw={'id':501,'entity_id':101,'entity_type':'leads'}
    db.execute("INSERT INTO saas_tenant_integrations(tenant_id,provider,status,account_domain,connected_at) VALUES(%s::uuid,'kommo','connected','fixture.invalid',now())",(A,))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,'p','s')",(A,))
    db.execute("INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id) VALUES(%s::uuid,%s::uuid,'Linked sale','p','s')",(A,deal))
    db.execute("""INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,text,raw)
       VALUES(%s::uuid,%s,101,'Synthetic Kommo task',%s::jsonb)""",(A,task,json.dumps(raw)))
    with db.cursor() as cur:
        binding.migrate(cur)
        active=current_binding(cur,A,lock=False)
        cur.execute("""INSERT INTO saas_crm_board_provenance
            (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
            VALUES(%s::uuid,'tasks',%s,%s,%s,%s,%s)""",(A,task,active.account_id,active.connection_generation,digest(raw),'a'*64))
    db.commit()
    task_before=flow.read(PROFILE,source='kommo',task_id=task)['task']
    assert task_before['can_link_customer'] is True
    card=task_before['task_deal_binding']
    assert card['linked'] is True and card['editable'] is True
    changed=binding.change(PROFILE,'kommo',task,{'deal':{'source':'native','id':deal},'revision':card['revision']})
    assert changed['link']['id']==deal
    assert flow.read(PROFILE,source='kommo',task_id=task)['task']['task_deal_binding']==changed
    detached=binding.change(PROFILE,'kommo',task,{'deal':None,'revision':changed['revision']})
    assert detached['linked'] is False
    assert db.query('SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=501',(A,))==[{'raw':raw}]
    import tenant_task_commands as commands
    from tenant_kommo_task_update import normalize, update_locally
    monkeypatch.setattr(commands,'_connect',lambda:db)
    msg=normalize({'request_id':str(uuid4()),'task_id':task,'source_revision':task_before['source_revision'],
                   'expected_text':'Synthetic Kommo task','text':'Updated only in CRM'})
    receipt=update_locally(PROFILE,msg)
    assert receipt['local_only'] and receipt==update_locally(PROFILE,msg,verify_only=True)
    db.commit()  # PGlite reuses a single session unlike production's separate connections.
    assert flow.read(PROFILE,source='kommo',task_id=task)['task']['text']=='Updated only in CRM'
    assert db.query('SELECT text,raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=501',(A,))==[{'text':'Synthetic Kommo task','raw':raw}]



def test_native_deal_budget_and_note_feed(db,monkeypatch):
    import tenant_crm_native_deals as deals
    import tenant_sales_deal_events as notes
    monkeypatch.setattr(deals,'_connect',lambda:db)
    monkeypatch.setattr(notes,'_connect',lambda:db)
    deal,note_id=[str(uuid4()) for _ in range(2)]
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,'p','s')",(A,))
    db.execute("INSERT INTO saas_crm_native_deals(tenant_id,id,title,pipeline_id,stage_id) VALUES(%s::uuid,%s::uuid,'Budget test','p','s')",(A,deal))
    db.commit()
    saved=deals.update_deal(A,deal,'Budget test','p','s',actor_id=11,budget='1200,25')
    assert saved['budget']=='1200.25'
    assert deals.get_deal(A,deal,actor_id=11)['budget']=='1200.25'
    with pytest.raises(ValueError):
        deals.update_deal(A,deal,'Budget test','p','s',actor_id=11,budget='-1')
    notes.notes(A,11,deal,request_id=note_id,text='Internal note')
    content=notes.notes(A,11,deal)
    event=next(e for e in content['events'] if e['kind']=='note_created')
    assert event['note_id']==content['notes'][0]['id']==note_id and event['actor']=='Owner'


@pytest.mark.parametrize('select_contact',[True,False])
def test_task_create_deal_commits_one_exact_link_and_replay_is_idempotent(db,monkeypatch,select_contact):
    import tenant_task_flow as flow
    import tenant_task_deal_binding as binding
    from tenant_task_flow import TaskFlowError
    monkeypatch.setattr(flow,'_connect',lambda:db)
    task,ident,new_id,contact,other_contact=(str(uuid4()) for _ in range(5))
    db.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name) VALUES(%s::uuid,%s::uuid,'Chosen client'),(%s::uuid,%s::uuid,'Another client')",(A,contact,A,other_contact))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,'p','s')",(A,))
    db.execute("INSERT INTO saas_crm_native_tasks(tenant_id,id,text,responsible_id,created_by,due_at) VALUES(%s::uuid,%s::uuid,'Task',11,11,now())",(A,task))
    with db.cursor() as cur:
        binding.migrate(cur)
    db.commit()
    model=flow.read(PROFILE,source='native',task_id=task)['task']['task_deal_binding']
    payload={'new_deal':dict(id=ident,title='From task',pipeline_id='p',stage_id='s',description='',responsible_id=11,contact_id=contact if select_contact else None),'revision':model['revision']}
    first=binding.create_linked(PROFILE,'native',task,payload)
    assert str(first['deal']['id'])==ident
    assert first['deal']['contact_id']==(contact if select_contact else None)
    with pytest.raises(TaskFlowError):
        binding.create_linked(PROFILE,'native',task,{**payload,'new_deal':{**payload['new_deal'],'contact_id':other_contact}})
    assert first['binding']['link']['id']==ident
    assert binding.create_linked(PROFILE,'native',task,payload)['binding']==first['binding']
    with pytest.raises(TaskFlowError):
        binding.create_linked(PROFILE,'native',task,{**payload,'new_deal':{**payload['new_deal'],'title':'Changed after response loss'}})
    with pytest.raises(TaskFlowError) as err:
        binding.create_linked(PROFILE,'native',task,{**payload,'new_deal':{**payload['new_deal'],'id':new_id}})
    assert err.value.status==409
    assert db.query("SELECT id::text FROM saas_crm_native_deals WHERE tenant_id=%s::uuid",(A,))==[{'id':ident}]


def test_deal_with_selected_client_stays_local_when_kommo_sync_is_configured(db,monkeypatch):
    import tenant_crm_native_deals as deals
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','true')
    monkeypatch.setattr(deals,'_connect',lambda:db)
    contact=str(uuid4())
    db.execute("UPDATE saas_tenants SET modules=%s::jsonb WHERE id=%s::uuid",(json.dumps({'customers':True,'deals':True}),A))
    db.execute("INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value) VALUES(%s::uuid,'members',%s::jsonb)",(A,json.dumps({'11':{'access_scopes':{'deals':{'create':'self'},'customers':{'view':'self'}}}})))
    db.execute("INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,access_responsible_id) VALUES(%s::uuid,%s::uuid,'Local customer',11)",(A,contact))
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id) VALUES(%s::uuid,'p')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id) VALUES(%s::uuid,'p','s')",(A,))
    db.execute("INSERT INTO saas_crm_provider_settings(tenant_id,entity_type,provider,mode,primary_provider,sync_direction,allowed_fields) VALUES(%s::uuid,'deal','kommo','selective','kommo','bidirectional','[\"title\"]'::jsonb)",(A,))
    db.commit()
    deal=deals.create_deal(A,'','p','s',contact_id=contact,actor_id=11,standard_form=True)
    assert str(deal['contact_id'])==contact
    assert deal['sync']['state']=='local_only'
    for table in ('saas_crm_scalar_outbox','saas_crm_sync_outbox'):
        assert db.query(f'SELECT 1 FROM {table} WHERE tenant_id=%s::uuid AND internal_id=%s::uuid',(A,deal['id']))==[]
    assert db.query('SELECT 1 FROM saas_crm_scalar_heads WHERE tenant_id=%s::uuid AND internal_id=%s::uuid',(A,deal['id']))


def test_existing_database_repairs_missing_deal_origin_without_full_bootstrap(database, monkeypatch):
    import tenant_ai_agents_schema as schema

    # Approximate the production state left by the pre-deal release.
    database.execute('ALTER TABLE saas_support_tickets DROP CONSTRAINT support_origin_with_deal_check')
    database.execute('ALTER TABLE saas_support_tickets DROP COLUMN deal_origin')
    database.execute('''ALTER TABLE saas_support_tickets ADD CONSTRAINT support_origin_check CHECK(
      (external_route_id IS NULL AND channel_id IS NOT NULL AND conversation_id IS NOT NULL)
      OR (external_route_id IS NOT NULL AND channel_id IS NULL AND conversation_id IS NULL))''')
    database.commit()

    def unexpected_bootstrap(_):
        raise AssertionError('Unrelated schema bootstrap ran')

    monkeypatch.setattr(schema, '_ensure_platform_schema', unexpected_bootstrap)
    assert schema._schema_current(database, include_support_deal_origin=False)
    assert not schema._schema_current(database)
    schema.ensure_schema(database)
    assert schema._schema_current(database)
    assert not database.execute("""SELECT conname FROM pg_constraint
      WHERE conrelid='saas_support_tickets'::regclass AND conname='support_origin_check'""")
    database.commit()
