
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
