import json
from uuid import uuid4
from test_tenant_support_inbox import db, database, A, B, PROFILE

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
    assert task_before['task_deal_binding']['editable'] is True
    card=task_before['task_deal_binding']
    assert card['linked'] is True and card['editable'] is True
    changed=binding.change(PROFILE,'kommo',task,{'deal':{'source':'native','id':deal},'revision':card['revision']})
    assert changed['link']['id']==deal
    assert flow.read(PROFILE,source='kommo',task_id=task)['task']['task_deal_binding']==changed
    detached=binding.change(PROFILE,'kommo',task,{'deal':None,'revision':changed['revision']})
    assert detached['linked'] is False
    assert db.query('SELECT raw FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=501',(A,))==[{'raw':raw}]
