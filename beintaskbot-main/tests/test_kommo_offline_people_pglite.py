
import pytest
from test_kommo_native_placement_postgres import A, B, db, database, board, offline, placement, source
from tenant_task_flow import TaskFlowError
import tenant_platform_core
import tenant_platform
from tenant_kommo_deal_customer import update_offline_people
from tenant_kommo_local_deal import deal_projection
from tenant_kommo_local_state import read

def test_edit_people_on_transferred_deal_offline(offline, monkeypatch):
    db,obs,raw,repo=offline
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    user={'tenant_id':A,'telegram_id':11,'active':True,'role':'owner'}
    local='10000000-0000-4000-8000-000000000888'
    foreign='10000000-0000-4000-8000-000000000889'
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone)
      VALUES(%s::uuid,%s::uuid,'Local fixture','+994501000000'),(%s::uuid,%s::uuid,'Foreign fixture','+994501000001')""",(local,A,foreign,B))
    db.commit()
    def card():
        row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
        db.commit()
        return deal_projection(user,row,include_events=True)
    def cmd(rev,field,value,user=user,lead='12'):
        return update_offline_people(user,{'lead_id':lead,'expected_people_revision':rev,'offline_person':{'field':field,'id':value}})
    assert not card().get('offline_people')
    rev=repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_revision']
    placement.move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':rev})
    first=card()['offline_people']
    for value in (foreign,):
        with pytest.raises(TaskFlowError,match='deal_related_record_unavailable'):
            cmd(first['revision'],'contact_id',value)
        db.rollback()
    with pytest.raises(TaskFlowError,match='deal_related_record_unavailable'):
        cmd(first['revision'],'responsible_id','999')
    db.rollback()
    saved=cmd(first['revision'],'contact_id',local)
    assert saved['contact']['id']==local
    assert card()['offline_people']==saved
    with pytest.raises(TaskFlowError,match='deal_customer_changed'):
        cmd(first['revision'],'responsible_id','11')
    db.rollback()
    assigned=cmd(saved['revision'],'responsible_id','11')
    assert assigned['responsible_id']=='11'
    assert card()['offline_people']==assigned
    cleared=cmd(assigned['revision'],'contact_id',None)
    assert cleared['contact'] is None and cleared['responsible_id']=='11'
    with db.cursor() as cur:
        data=read(cur,obs.binding,'leads',12)
        assert data['deal_fields']['title']=='Preserve me'
        assert data['native_placement']['stage_id']=='one'
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['raw']==raw
    with pytest.raises(TaskFlowError):
        cmd(cleared['revision'],'responsible_id','11',user={**user,'role':'operator'})
    db.rollback()
    with pytest.raises(TaskFlowError):
        cmd(cleared['revision'],'responsible_id','11',lead='13')
    db.rollback()
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    with pytest.raises(TaskFlowError,match='kommo_deal_unavailable'):
        cmd(cleared['revision'],'responsible_id',None)



def test_staff_editor_and_placement_require_current_pipeline_and_update(offline, monkeypatch):
    import json
    import tenant_platform_core
    from tenant_crm_native_access import CRMAccessError
    from tenant_scoped_access_store import read_access_profile
    from tenant_kommo_deal_customer import update_offline_people
    from tenant_kommo_local_deal import deal_projection
    from tenant_kommo_local_state import write

    db,obs,raw,repo=offline
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    import tenant_platform
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    # This is the saved Kommo pipeline and stage, not the internal destination.
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
        VALUES(%s::uuid,'20','Imported sales','{"provider":"kommo"}'),
              (%s::uuid,'21','Private sales','{"provider":"kommo"}')""",(A,A))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
        VALUES(%s::uuid,'20','201','Assigned'),(%s::uuid,'21','211','Private')""",(A,A))
    for actor, permissions in ((77,['deals:view','deals:update','customers:view']),
                               (78,['deals:view']), (79,['deals:view','deals:update'])):
        db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
            VALUES(%s::uuid,%s,'operator','Staff',%s::jsonb)""",(A,actor,json.dumps(permissions)))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',%s::jsonb)""", (A,json.dumps({
          '77':{'pipeline_ids':['20','local']},'78':{'pipeline_ids':['20']},'79':{'pipeline_ids':['21']},
        })))
    db.commit()
    profiles={}
    with db.cursor() as cur:
        for actor in (77,78,79):
            profiles[actor]=read_access_profile(cur,A,actor)
    db.commit()
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    revision=row['native_placement_revision']
    assert placement.for_profile(profiles[77],row)['native_placement_revision']==revision
    assert all('native_placement_revision' not in placement.for_profile(profiles[actor],row)
               for actor in (78,79))
    command={'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':revision}
    for actor in (78,79):
        with pytest.raises(CRMAccessError):
            placement.move(A,actor,command)
        db.rollback()
    from tenant_crm_native_deals import deal_options
    import tenant_crm_native_deals as native
    monkeypatch.setattr(native,'_connect',lambda:db)
    db.execute("UPDATE saas_tenant_pipeline_stages SET settings='{\"visible\":false}'::jsonb WHERE pipeline_id='local' AND stage_id='two'")
    db.execute("INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES(%s::uuid,'other-local','Restricted','{\"provider\":\"beintaskbot\"}')",(A,))
    db.execute("INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES(%s::uuid,'other-local','one','Restricted stage')",(A,))
    db.commit()
    for changed in ({'pipeline_id':'other-local'}, {'stage_id':'two'}):
        with pytest.raises(CRMAccessError,match='native_placement_stage_unavailable'):
            placement.move(A,77,{**command,**changed})
        db.rollback()
    options=deal_options(A,actor_id=77)['workflows']
    assert {(item['pipeline_id'],item['stage_id']) for item in options if item['can_place_kommo']}=={('local','one')}
    assert not any(item['can_manage_columns'] for item in options)
    first=placement.move(A,77,command)
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    db.commit()
    card=deal_projection(profiles[77],row,include_events=True)
    assert 'offline_people' in card
    assert 'feed_saved_notes' not in card and 'feed_tasks' not in card and 'feed_events' not in card
    assert 'kommo_archive_revision' not in placement.for_profile(profiles[77],card)
    for actor in (78,79):
        db.commit()
        assert 'offline_people' not in deal_projection(profiles[actor],row,include_events=True)
    db.commit()
    change={'lead_id':'12','expected_people_revision':card['offline_people']['revision'],
            'offline_person':{'field':'responsible_id','id':'77'}}
    with pytest.raises(TaskFlowError):
        update_offline_people(profiles[78],change)
    db.rollback()
    assert update_offline_people(profiles[77],change)['responsible_id']=='77'
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['raw']==raw

    # A legacy local override can place the effective Kommo deal outside of
    # the employee's scope even though the immutable original is in scope.
    with db.cursor() as cur:
        from tenant_kommo_local_state import read
        value=read(cur,obs.binding,'leads',12)
        write(cur,obs.binding,'leads',12,{**value,'pipeline_id':21,'status_id':211,
                                        'stage_name':'Private','revision':'local-override'})
    db.commit()
    current=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    assert 'native_placement_revision' not in placement.for_profile(profiles[77],current)
    assert '_native_placement_kommo_stage' not in placement.for_profile(profiles[77],current)
    with pytest.raises(CRMAccessError):
        placement.move(A,77,{**command,'stage_id':'two','revision':first['native_placement_revision']})
