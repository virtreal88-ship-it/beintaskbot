"""Kommo archive only changes the authorized local deal and its audit trail."""
import pytest
from test_kommo_native_placement_postgres import A,B,offline,board,source,db,database
from tenant_crm_native_access import CRMAccessError
from tenant_kommo_local_state import read
import tenant_kommo_deal_archive as service


def test_archive_hides_one_deal_and_retains_linked_rows(offline,monkeypatch):
    db,obs,raw,repo=offline
    monkeypatch.setattr(service,'_connect',lambda:db)
    db.execute("INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,text) VALUES(%s::uuid,851,12,'Synthetic task')",(A,))
    db.commit()
    revision=repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_revision']
    payload={'lead_id':'12','revision':revision}
    with pytest.raises(CRMAccessError,match='archive_deal_changed'):
        service.archive(A,11,{**payload,'revision':'a'*64})
    db.rollback()
    with pytest.raises(CRMAccessError,match='archive_source_unverified'):
        service.archive(A,11,{**payload,'lead_id':'13'})
    db.rollback()
    assert service.archive(A,11,payload)=={'lead_id':'12','archived':True}
    assert service.archive(A,11,payload)=={'lead_id':'12','archived':True}
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12) is None
    assert [x['kommo_lead_id'] for x in repo.list_deals(tenant_id=A)[0]]==[13]
    assert db.execute("SELECT text FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND kommo_task_id=851",(A,))==[{'text':'Synthetic task'}]
    with db.cursor() as cur:
        assert read(cur,obs.binding,'leads',12)['deal_fields']=={'title':'Preserve me'}
    assert db.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE action='kommo_deal_archived_in_crm'")==[{'n':1}]


def test_no_archive_for_other_owner_or_connected_account(offline,monkeypatch):
    db,obs,raw,repo=offline
    monkeypatch.setattr(service,'_connect',lambda:db)
    revision=repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_revision']
    payload={'lead_id':'12','revision':revision}
    with pytest.raises(CRMAccessError):
        service.archive(A,22,payload)
    db.rollback()
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    with pytest.raises(CRMAccessError,match='archive_requires_disconnected_kommo'):
        service.archive(A,11,payload)
    db.rollback()
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12) is not None



def test_staff_archive_uses_existing_explicit_delete_and_current_record_scope(offline,monkeypatch):
    import json
    from tenant_kommo_native_placement import for_profile
    from tenant_kommo_local_state import write
    from tenant_scoped_access_store import read_access_profile
    monkeypatch.setenv('TENANT_SCOPED_ACCESS_ENABLED','1')
    db,obs,_,repo=offline
    monkeypatch.setattr(service,'_connect',lambda:db)
    db.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings)
        VALUES(%s::uuid,'20','Imported stage','{"provider":"kommo"}')""",(A,))
    for actor in (71,72,73,74,75):
        db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
            VALUES(%s::uuid,%s,'manager','Staff','["deals"]')""",(A,actor))
    settings={
        '71':{'pipeline_ids':['20'],'access_scopes':{'deals':{'view':'all','delete':'self'}}},
        '72':{'pipeline_ids':['20'],'access_scopes':{'deals':{'view':'all','delete':'self'}}},
        '73':{'pipeline_ids':['20'],'access_scopes':{'deals':{'view':'all','delete':'none'}}},
        '74':{'pipeline_ids':[],'access_scopes':{'deals':{'view':'all','delete':'all'}}},
        '75':{'pipeline_ids':['20']},
    }
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',%s::jsonb)""",(A,json.dumps(settings)))
    with db.cursor() as cur:
        write(cur,obs.binding,'leads',12,{'deal_fields':{'responsible_id':71}})
    db.commit()
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    payload={'lead_id':'12','revision':row['native_placement_revision']}
    for actor in (71,72,73,74,75):
        with db.cursor() as cur:
            profile=read_access_profile(cur,A,actor)
        projected=for_profile(profile,row)
        assert '_native_placement_archive_responsibility' not in projected
        assert ('kommo_archive_revision' in projected)==(actor==71)
        if actor!=71:
            with pytest.raises(CRMAccessError):
                service.archive(A,actor,payload)
            db.rollback()
    with db.cursor() as cur:
        write(cur,obs.binding,'leads',12,{'deal_fields':{'responsible_id':72}})
    db.commit()
    with pytest.raises(CRMAccessError):
        service.archive(A,71,payload)
    db.rollback()
    assert service.archive(A,72,payload)=={'lead_id':'12','archived':True}
