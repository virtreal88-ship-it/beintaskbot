"""Synthetic PostgreSQL coverage for later native links on retained CRM cards."""
from dataclasses import replace
from uuid import uuid4

import pytest

import tenant_task_flow as flow
from tenant_kommo_local_state import write
from test_kommo_native_placement_postgres import A, B, board, cache, database, db, offline, seed, source


@pytest.mark.parametrize('connected', [False, True])
def test_search_live_link_before_paging_and_respects_visibility(offline, monkeypatch, connected):
    db, observation, _, repo = offline
    monkeypatch.setattr(flow, '_connect', lambda: db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    local, replacement, foreign = map(str, (uuid4(), uuid4(), uuid4()))
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone)
        VALUES (%s::uuid,%s::uuid,'Needle A','+994 (50) 123-45-67'),
               (%s::uuid,%s::uuid,'Replacement B','+994 (55) 765-43-21'),
               (%s::uuid,%s::uuid,'Foreign C','+994 (70) 324-56-78')""",
        (local,A,replacement,A,foreign,B))
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
        VALUES(%s::uuid,'20','Original','{"provider":"kommo"}')""",(A,))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s::uuid,'20','201','Original stage')""",(A,))
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Without contacts','["deals:view","tasks:view"]'),
              (%s::uuid,78,'operator','Contacts reader','["deals:view","tasks:view","customers:view"]'),
              (%s::uuid,79,'operator','Other pipeline','["deals:view","tasks:view","customers:view"]')""",(A,A,A))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members','{"77":{"pipeline_ids":["20"],"access_scopes":{"tasks":{"view":"all"},"customers":{"view":"none"}}},
        "78":{"pipeline_ids":["20"],"access_scopes":{"tasks":{"view":"all"},"customers":{"view":"all"}}},
        "79":{"pipeline_ids":["21"],"access_scopes":{"tasks":{"view":"all"},"customers":{"view":"all"}}}}')""",(A,))
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    _, task_obs = seed(db,'tasks',{'id':41,'updated_at':100,'text':'Earlier task','entity_type':'leads','entity_id':12})
    _, _ = seed(db,'tasks',{'id':42,'updated_at':100,'text':'Other task','entity_type':'leads','entity_id':12})
    db.execute("UPDATE saas_crm_tasks SET kommo_lead_id=12, text=raw->>'text' WHERE tenant_id=%s AND kommo_task_id IN (41,42)",(A,))
    db.execute("UPDATE saas_crm_deals SET name='Previous snapshot' WHERE tenant_id=%s AND kommo_lead_id=12",(A,))
    db.execute("""UPDATE saas_crm_deals SET last_message_at=now() WHERE tenant_id=%s AND kommo_lead_id=13""",(A,))
    if not connected:
        db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))

    def deal_link(target, binding=observation.binding):
        with db.cursor() as cur:
            write(cur,binding,'leads',12,{'deal_fields':{'contact_id':target}})
        db.commit()

    def task_link(target, binding=task_obs.binding):
        db.execute("""INSERT INTO saas_crm_task_customer_overrides
            (tenant_id,source,task_ref,account_id,connection_generation,edit_revision,contact_selected,linked_contact_id)
            VALUES(%s::uuid,'kommo','41',%s,%s,%s::uuid,true,%s::uuid)
            ON CONFLICT (tenant_id,source,task_ref,account_id,connection_generation)
              DO UPDATE SET linked_contact_id=EXCLUDED.linked_contact_id""",
            (A,binding.account_id,binding.connection_generation,str(uuid4()),target))
        db.commit()

    def deals(search, actor=11, offset=0):
        rows,total=repo.list_deals(tenant_id=A,search_actor_id=actor,search=search,limit=1,offset=offset)
        db.commit()
        return [row['kommo_lead_id'] for row in rows],total

    def tasks(search, actor=11, offset=0):
        result=flow.read({'tenant_id':A,'active':True,'telegram_id':actor},
                         source='kommo',search=search,offset=offset)
        return [row['id'] for row in result['tasks']]

    deal_link(local)
    task_link(local)
    for query in ('Needle A','050 123 45 67'):
        assert deals(query)==([12],1)
        assert deals(query,offset=1)==([],1)
        assert deals(query,actor=77)==([],0)
        assert deals(query,actor=78)==([12],1)
        assert deals(query,actor=79)==([],0)
        expect = ['41'] if connected else ['41','42']
        assert sorted(tasks(query))==expect
        first, *rest = tasks(query)
        assert tasks(query,offset=1)==rest
        assert tasks(query,actor=77)==[]
        assert sorted(tasks(query,actor=78))==expect
        assert tasks(query,actor=79)==[]
    for actor, expected in [(11, [12]), (77, []), (78, [12]), (79, [])]:
        rows, total = repo.list_deals(tenant_id=A, search_actor_id=actor, search='Needle A', lead_id=12, limit=1)
        assert [row['kommo_lead_id'] for row in rows] == expected
        assert total == len(expected)
        db.commit()
    assert repo.list_deals(tenant_id=A, search='Needle A', search_actor_id=11, lead_id=13, limit=1) == ([], 0)
    db.commit()
    assert deals('Previous snapshot')==([12],1)
    assert '41' in tasks('Earlier task')

    deal_link(replacement)
    task_link(replacement)
    assert deals('Needle A')==([],0)
    assert tasks('Needle A')==[]
    assert deals('Replacement B')==([12],1)
    assert '41' in tasks('Replacement B')
    deal_link(None)
    task_link(None)
    assert deals('Replacement B')==([],0)
    assert tasks('Replacement B')==[]

    deal_link(foreign)
    task_link(foreign)
    assert deals('Foreign C')==([],0)
    assert tasks('Foreign C')==[]
    deal_link(local,replace(observation.binding,connection_generation='wrong'))
    task_link(local,replace(task_obs.binding,connection_generation='wrong'))
    assert deals('Needle A')==([],0)
    assert tasks('Needle A')==[]
    deal_link(local)
    task_link(local)
    db.execute('UPDATE saas_crm_native_contacts SET archived_at=now() WHERE id=%s::uuid',(local,))
    db.commit()
    assert deals('Needle A')==([],0)
    assert tasks('Needle A')==[]
