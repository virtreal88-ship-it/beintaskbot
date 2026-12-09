
import pytest
from test_kommo_native_placement_postgres import A, B, db, database, board, offline, placement, source
from tenant_task_flow import TaskFlowError
import tenant_platform_core
import tenant_platform
from tenant_kommo_deal_customer import update_offline_people
from tenant_kommo_local_deal import deal_projection, project_linked_contacts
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
    assert card()['offline_people']['can_link_contact']
    assert not card()['offline_people']['can_assign_responsible']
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
    board_row = repo.get_deal(tenant_id=A, kommo_lead_id=12)
    db.commit()
    shown = project_linked_contacts(user, [board_row])[0]
    assert shown['phone'] == shown['contact_phone'] == saved['contact']['phone']
    stale = {**board_row, 'raw': {**board_row['raw'], 'updated_at': -1}}
    assert project_linked_contacts(user, [stale]) == [stale]
    assert project_linked_contacts({**user, 'telegram_id': 99999}, [board_row]) == [board_row]
    with pytest.raises(TaskFlowError,match='deal_customer_changed'):
        cmd(first['revision'],'responsible_id','11')
    db.rollback()
    assigned=cmd(saved['revision'],'responsible_id','11')
    assert assigned['responsible_id']=='11'
    assert card()['offline_people']==assigned
    cleared=cmd(assigned['revision'],'contact_id',None)
    assert cleared['contact'] is None and cleared['responsible_id']=='11'
    assert project_linked_contacts(user, [board_row])[0]['phone'] == ''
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
    from tenant_kommo_local_deal import deal_projection, project_linked_contacts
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
    assert {'feed_saved_notes','feed_tasks','feed_events'}.issubset(card)
    assert 'kommo_archive_revision' not in placement.for_profile(profiles[77],card)
    db.commit()
    reader=deal_projection(profiles[78],row,include_events=True)
    assert 'offline_people' not in reader
    assert {'feed_saved_notes','feed_tasks','feed_events'}.issubset(reader)
    db.commit()
    hidden=deal_projection(profiles[79],row,include_events=True)
    assert not {'offline_people','feed_saved_notes','feed_tasks','feed_events'}.intersection(hidden)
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



def test_manager_contact_only_on_unplaced_proved_deal(offline,monkeypatch):
    import json
    from tenant_scoped_access_store import read_access_profile
    db,obs,raw,repo=offline
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
      VALUES(%s,'20','Assigned','{"provider":"kommo"}'),(%s,'21','Restricted','{"provider":"kommo"}')""",(A,A))
    db.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name)
      VALUES(%s,'20','201','Assigned'),(%s,'21','211','Restricted')""",(A,A))
    settings={str(actor):{'pipeline_ids':[pipeline],'access_scopes':{'deals':{'view':'all','update':update},'customers':{'view':contacts}}}
              for actor,pipeline,update,contacts in ((71,'20','all','all'),(72,'20','none','all'),
                                                       (73,'21','all','all'),(74,'20','all','self'))}
    for actor in settings:
        db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
          VALUES(%s,%s,'manager','Synthetic manager','[]')""",(A,int(actor)))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s,'members',%s::jsonb) ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
      (A,json.dumps(settings)))
    first,second,foreign=(f'30000000-0000-4000-8000-00000000000{i}' for i in (1,2,3))
    db.execute("""INSERT INTO saas_crm_native_contacts(tenant_id,id,display_name,phone,access_responsible_id)
      VALUES(%s,%s,'Fixture first','+994501000001',71),(%s,%s,'Fixture replacement','+994501000002',71),
      (%s,%s,'Unrelated tenant','+994501000003',NULL)""",(A,first,A,second,B,foreign))
    db.execute("UPDATE saas_tenant_integrations SET status='not_connected',account_domain='',connected_at=NULL WHERE tenant_id=%s",(A,))
    db.commit()
    def profile(actor):
        with db.cursor() as cur:
            current=read_access_profile(cur,A,actor)
        db.commit()
        return current
    def card(actor,lead=12):
        row=repo.get_deal(tenant_id=A,kommo_lead_id=lead)
        db.commit()
        return deal_projection(profile(actor),row,include_events=True)
    def change(actor,rev,value,field='contact_id'):
        return update_offline_people(profile(actor),{'lead_id':'12','expected_people_revision':rev,
            'offline_person':{'field':field,'id':value}})

    state=card(71)['offline_people']
    assert state['can_link_contact'] and not state['can_assign_responsible']
    assert not card(72).get('offline_people') and not card(73).get('offline_people')
    assert not card(71,13).get('offline_people')
    for actor,value,field in ((72,first,'contact_id'),(73,first,'contact_id'),(71,foreign,'contact_id'),(71,'71','responsible_id')):
        with pytest.raises(TaskFlowError):
            change(actor,state['revision'],value,field)
        db.rollback()
    limited=card(74)['offline_people']
    with pytest.raises(TaskFlowError,match='deal_related_record_unavailable'):
        change(74,limited['revision'],first)
    db.rollback()
    saved=change(71,state['revision'],first)
    assert saved['contact']['id']==first and card(71)['offline_people']==saved
    assert not card(74).get('offline_people')
    with pytest.raises(TaskFlowError,match='deal_customer_changed'):
        change(71,state['revision'],second)
    db.rollback()
    replaced=change(71,saved['revision'],second)
    assert replaced['contact']['id']==second and card(11)['offline_people']['contact']['id']==second
    assert change(71,replaced['revision'],None)['contact'] is None
    assert card(71)['offline_people']['contact'] is None
    with db.cursor() as cur:
        overlay=read(cur,obs.binding,'leads',12)
    assert 'native_placement' not in overlay and overlay['deal_fields']['title']=='Preserve me'
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['raw']==raw
    db.commit()
    db.execute("""INSERT INTO saas_crm_board_provenance
      (tenant_id,resource,external_id,account_id,connection_generation,raw_digest,source_revision)
      VALUES(%s,'leads',13,'other.kommo.com','kommo:historical','fixture','fixture')""",(A,))
    db.commit()
    assert not card(71).get('offline_people')


@pytest.mark.parametrize(('failure','status','attempts'),[
    ('lock_once',200,2), ('deadlock_once',200,2), ('serialization_once',200,2),
    ('lock_twice',503,2), ('unknown_outcome',503,1), ('concurrent_update',409,1),
    ('stale',409,0), ('forbidden_target',404,0),
])
def test_offline_assignment_retries_only_rolled_back_work(offline,monkeypatch,failure,status,attempts):
    import asyncio
    import logging
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from psycopg import OperationalError
    from psycopg.errors import DeadlockDetected, LockNotAvailable, SerializationFailure
    from tenant_scoped_access_store import read_access_profile
    import tenant_kommo_deal_customer as people_module

    db,obs,raw,repo=offline
    monkeypatch.setattr(tenant_platform_core,'_connect',lambda:db)
    monkeypatch.setattr(tenant_platform,'_connect',lambda:db)
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    placement.move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one',
                         'revision':row['native_placement_revision']})
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    with db.cursor() as cur:
        profile=read_access_profile(cur,A,11)
    db.commit()
    current=deal_projection(profile,row,include_events=True)['offline_people']
    tried=[]
    actual_audit=people_module.audit
    def audit(*args):
        tried.append(True)
        event=actual_audit(*args)
        if failure=='lock_twice' or failure in ('lock_once','concurrent_update') and len(tried)==1:
            raise LockNotAvailable('synthetic lock timeout after audit write')
        if failure=='deadlock_once' and len(tried)==1:
            raise DeadlockDetected('synthetic deadlock after audit write')
        if failure=='serialization_once' and len(tried)==1:
            raise SerializationFailure('synthetic serialization failure after audit write')
        if failure=='unknown_outcome':
            raise OperationalError('synthetic lost connection')
        return event
    monkeypatch.setattr(people_module,'audit',audit)
    if failure=='concurrent_update':
        original_attempt=people_module._assign_offline_once
        def attempt(profile,data):
            try:
                return original_attempt(profile,data)
            except people_module._OfflineAssignmentAborted:
                # The failed work has rolled back. Another editor now commits a
                # newer revision before the retry re-enters the transaction.
                from tenant_kommo_local_state import write
                with db.cursor() as cur:
                    overlay=read(cur,obs.binding,'leads',12)
                    updated={**overlay['deal_fields'],'people_revision':'newer'}
                    write(cur,obs.binding,'leads',12,{**overlay,'deal_fields':updated})
                db.commit()
                raise
        monkeypatch.setattr(people_module,'_assign_offline_once',attempt)

    async def scenario():
        origin='https://synthetic.example'
        path='/api/platform/crm/deals/customer'
        app=web.Application()
        app.router.add_put(path,people_module.handler(member=lambda req:profile,
                            origin=origin,logger=logging.getLogger(__name__)))
        async with TestClient(TestServer(app)) as client:
            async with client.put(path,headers={'Origin':origin},
                 params={'expected_tenant_id':A,'expected_user_id':'11'},
                 json={'lead_id':'12','expected_people_revision':'0'*64 if failure=='stale' else current['revision'],
                       'offline_person':{'field':'responsible_id','id':'999' if failure=='forbidden_target' else '11'}}) as response:
                assert response.status==status
                data=await response.json()
                assert data['success']==(status==200)
                if status==200:
                    assert data['offline_people']['responsible_id']=='11'
                    assert data['offline_people']['revision']!=current['revision']
                elif status==409:
                    assert data['error']=='deal_customer_changed'

    asyncio.run(scenario())
    assert len(tried)==attempts
    assert db.execute("""SELECT count(*)::int AS n FROM saas_tenant_audit_events
      WHERE action='kommo_deal_customer_local'""")==[{'n':int(status==200)}]
    with db.cursor() as cur:
        overlay=read(cur,obs.binding,'leads',12)
    assert overlay['deal_fields'].get('responsible_id')==('11' if status==200 else None)
    assert overlay['native_placement']['stage_id']=='one'
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['raw']==raw
