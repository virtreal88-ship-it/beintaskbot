"""Isolated SQL verification of offline placement. No production/provider requests."""
from contextlib import nullcontext
import json

import pytest
from test_kommo_board_provenance_postgres import A,B,board,cache,database,db,seed,source
from tenant_crm_native_access import CRMAccessError
from tenant_crm_repository import CRMRepository
from tenant_kommo_local_state import migrate,read,write
import tenant_kommo_native_placement as placement


@pytest.fixture
def offline(board,monkeypatch):
    monkeypatch.setenv('KOMMO_LOCAL_ACTION_TENANTS',f'{A},{B}')
    monkeypatch.setattr(placement,'_connect',lambda:board)
    raw,observation=seed(board,'leads',{'id':12,'name':'Synthetic','pipeline_id':20,'status_id':201,'updated_at':100})
    cache(board,'leads',{'id':13,'name':'Unproven','updated_at':100})
    board.execute("UPDATE saas_crm_deals SET pipeline_id=20,status_id=201 WHERE tenant_id=%s",(A,))
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,name,settings) VALUES
        (%s::uuid,'local','Sales','{"provider":"beintaskbot"}'),
        (%s::uuid,'legacy','External','{"provider":"kommo"}'),
        (%s::uuid,'foreign','Foreign','{"provider":"beintaskbot"}')""",(A,A,B))
    board.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name) VALUES
        (%s::uuid,'local','one','Incoming'),(%s::uuid,'local','two','Negotiating'),
        (%s::uuid,'legacy','one','Imported'),(%s::uuid,'foreign','one','Private')""",(A,A,A,B))
    with board.cursor() as cur:
        migrate(cur)
        write(cur,observation.binding,'leads',12,{'deal_fields':{'title':'Preserve me'}})
    board.commit()
    return board,observation,raw,CRMRepository(lambda:nullcontext(board),lambda c:None)


def test_offline_move_keeps_single_original_card_and_preserves_bindings(offline):
    db,obs,raw,repo=offline
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    args={'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':row['native_placement_revision']}
    first=placement.move(A,11,args)
    assert first['lead_id']=='12' and first['native_placement']['stage_name']=='Incoming'
    assert first['native_placement_revision']!=args['revision']
    rows,total=repo.list_deals(tenant_id=A)
    assert len(rows)==total==2
    picked=next(row for row in rows if row['kommo_lead_id']==12)
    assert picked['raw']==raw and picked['pipeline_id']==20 and picked['status_id']==201
    assert picked['native_placement']==first['native_placement']
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement']==first['native_placement']
    assert next(row for row in rows if row['kommo_lead_id']==13)['native_placement_unverified']
    with db.cursor() as cur:
        assert read(cur,obs.binding,'leads',12)['deal_fields']=={'title':'Preserve me'}
    assert repo.list_deals(tenant_id=A,scope=[{'pipeline_id':99,'status_ids':[101]}])==([],0)
    assert db.execute("SELECT count(*)::int AS n FROM saas_crm_native_deals")==[{'n':0}]
    with pytest.raises(CRMAccessError,match='native_placement_changed'):
        placement.move(A,11,{**args,'stage_id':'two'})
    second=placement.move(A,11,{**args,'stage_id':'two','revision':first['native_placement_revision']})
    assert second['native_placement']['stage_name']=='Negotiating'
    again=placement.move(A,11,{**args,'stage_id':'two','revision':second['native_placement_revision']})
    assert again==second
    assert db.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE action='kommo_deal_native_placement'")==[{'n':2}]


def test_destinations_permissions_and_source_provenance_fail_closed(offline):
    db,obs,raw,repo=offline
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    args={'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':row['native_placement_revision']}
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Staff','["deals"]')""",(A,))
    db.commit()
    with pytest.raises(CRMAccessError,match='forbidden'):
        placement.move(A,77,args)
    for destination in ('legacy','foreign'):
        with pytest.raises(CRMAccessError,match='native_placement_stage_unavailable'):
            placement.move(A,11,{**args,'pipeline_id':destination})
    with pytest.raises(CRMAccessError,match='native_placement_source_unverified'):
        placement.move(A,11,{**args,'lead_id':'13'})
    cache(db,'leads',{**raw,'updated_at':101});db.commit()
    assert repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_unverified']
    with pytest.raises(CRMAccessError,match='native_placement_source_unverified'):
        placement.move(A,11,args)
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    with pytest.raises(CRMAccessError,match='native_placement_kommo_connected'):
        placement.move(A,11,args)


def test_old_overlay_never_follows_new_account_generation(offline):
    db,obs,raw,repo=offline
    rev=repo.get_deal(tenant_id=A,kommo_lead_id=12)['native_placement_revision']
    placement.move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':rev})
    db.execute("""UPDATE saas_crm_board_provenance SET account_id='other.kommo.com',
        connection_generation='kommo:new-observation',source_revision=%s
        WHERE tenant_id=%s AND external_id=12""",('a'*64,A));db.commit()
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    assert 'native_placement' not in row
    assert row['native_placement_revision']!=rev
