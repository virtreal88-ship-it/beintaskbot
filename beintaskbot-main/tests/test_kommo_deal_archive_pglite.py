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
