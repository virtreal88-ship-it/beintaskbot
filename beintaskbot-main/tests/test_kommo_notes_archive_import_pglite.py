"""No provider requests: isolate dry run, proofs, overrides and idempotence."""
import pytest
from test_kommo_native_placement_postgres import A,offline,board,source,db,database
from tenant_kommo_local_state import read,write
from tenant_kommo_notes_archive_import import import_batch,import_manifest
from tenant_crm_native_access import CRMAccessError

def note(lead=12,note_id=55,text='Synthetic saved note'):
    return dict(lead_id=lead,note_id=note_id,text=text,created_at=100,updated_at=None,author_id=124)

def test_import_dry_run_then_safe_copy_once(offline):
    db,obs,raw,_=offline
    account=obs.binding.account_id
    with db.cursor() as cur:
        write(cur,obs.binding,'leads',12,{'deal_fields':{'title':'Preserve'},'crm_note_overrides':{'56':{'deleted':True}}})
    db.commit()
    data=[note(),note(lead=13),note(note_id=56)]
    expected=dict(inserted=1,already_saved=0,skipped_unverified=1,preserved_local_override=1,conflicts=0)
    assert import_batch(db,A,11,account,data)==expected
    with db.cursor() as cur:
        assert 'crm_imported_notes' not in read(cur,obs.binding,'leads',12)
    assert import_batch(db,A,11,account,data,dry_run=False)==expected
    db.commit()
    assert import_batch(db,A,11,account,data,dry_run=False)=={**expected,'already_saved':1,'inserted':0}
    assert import_batch(db,A,11,account,[note(text='Edited export')],dry_run=False)['conflicts']==1
    with db.cursor() as cur:
        stored=read(cur,obs.binding,'leads',12)
        assert stored['deal_fields']=={'title':'Preserve'}
        assert stored['crm_imported_notes']['55']['created_by']==124
        assert stored['crm_imported_notes']['55']['text']=='Synthetic saved note'
        assert stored['crm_note_overrides']['56']['deleted'] is True

def test_validates_owner_account_and_note_shape_before_write(offline):
    db,obs,raw,_=offline
    account=obs.binding.account_id
    with pytest.raises(CRMAccessError):
        import_batch(db,A,22,account,[note()],dry_run=False)
    db.rollback()
    with pytest.raises(ValueError,match='account'):
        import_manifest(lambda:db,A,11,account,123,{'account_id':456,'account_domain':account,'notes':[note()]})
    with pytest.raises(ValueError,match='duplicate'):
        import_manifest(lambda:db,A,11,account,123,{'account_id':123,'account_domain':account,'notes':[note(),note(text='Duplicate')]})


@pytest.fixture
def connected_placed(offline):
    from tenant_crm_relation_identity import current_binding
    from tenant_kommo_native_placement import move
    db,obs,raw,repo=offline
    row=repo.get_deal(tenant_id=A,kommo_lead_id=12)
    move(A,11,{'lead_id':'12','pipeline_id':'local','stage_id':'one','revision':row['native_placement_revision']})
    db.execute("""UPDATE saas_tenant_integrations SET status='connected',connected_at=connected_at+interval '1 second'
        WHERE tenant_id=%s""",(A,))
    db.commit()
    with db.cursor() as cur:
        live=current_binding(cur,A,lock=False)
    assert live is not None and live!=obs.binding
    db.commit()
    return db,obs,raw,live


def test_connected_import_requires_exact_live_binding(connected_placed):
    from dataclasses import replace
    db,obs,raw,active=connected_placed
    account=obs.binding.account_id
    with pytest.raises(CRMAccessError,match='kommo_connection_changed'):
        import_batch(db,A,11,account,[note()])
    db.rollback()
    with pytest.raises(CRMAccessError,match='kommo_connection_changed'):
        import_batch(db,A,11,account,[note()],expected_binding=replace(active,connection_generation='old'))
    db.rollback()
    assert import_batch(db,A,11,account,[note()],expected_binding=active,dry_run=False)['inserted']==1
    db.commit()
    with db.cursor() as cur:
        assert read(cur,active,'leads',12) is None
        assert read(cur,obs.binding,'leads',12)['crm_imported_notes']['55']['text']=='Synthetic saved note'
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    assert import_batch(db,A,11,account,[note()])['already_saved']==1


@pytest.mark.parametrize('break_proof',[
    "UPDATE saas_tenant_audit_events SET actor_telegram_id=22 WHERE tenant_id=%s AND action='kommo_deal_native_placement'",
    "UPDATE saas_crm_board_provenance SET connection_generation='unproven-generation' WHERE tenant_id=%s AND resource='leads'",
    "UPDATE saas_crm_board_provenance SET account_id='wrong.kommo.com' WHERE tenant_id=%s AND resource='leads'",
    "UPDATE saas_tenant_pipelines SET settings='{\"provider\":\"kommo\"}' WHERE tenant_id=%s AND pipeline_id='local'",
    "UPDATE saas_crm_deals SET deleted_at=now() WHERE tenant_id=%s AND kommo_lead_id=12",
    "UPDATE saas_crm_deals SET raw='{}' WHERE tenant_id=%s AND kommo_lead_id=12",
])
def test_connected_import_rejects_unproven_actor_source_or_destination(connected_placed,break_proof):
    from tenant_kommo_placed_deal_notes import proven_moved_leads
    db,obs,raw,live=connected_placed
    db.execute(break_proof,(A,))
    db.commit()
    with db.cursor() as cur:
        assert proven_moved_leads(cur,live,11)=={}
    db.commit()
    with pytest.raises(CRMAccessError,match='moved_notes_scope_changed'):
        import_batch(db,A,11,live.account_id,[note()],expected_binding=live,dry_run=False)
    db.rollback()
    with db.cursor() as cur:
        assert 'crm_imported_notes' not in read(cur,obs.binding,'leads',12)


def test_connected_import_rechecks_preflight_placement_revision(connected_placed):
    from tenant_kommo_placed_deal_notes import proven_moved_leads
    db,obs,raw,live=connected_placed
    with db.cursor() as cur:
        assert proven_moved_leads(cur,live,22)=={}
        before=proven_moved_leads(cur,live,11)
        assert set(before)=={12}
        overlay=read(cur,obs.binding,'leads',12)
        placement={**overlay['native_placement'],'revision':'new-placement-revision'}
        write(cur,obs.binding,'leads',12,{**overlay,'native_placement':placement})
    db.commit()
    with pytest.raises(CRMAccessError,match='moved_notes_scope_changed'):
        import_batch(db,A,11,live.account_id,[note()],expected_binding=live,
                     expected_placed_sources=before,dry_run=False)
    db.rollback()
    with db.cursor() as cur:
        assert 'crm_imported_notes' not in read(cur,obs.binding,'leads',12)


def test_connected_import_rolls_back_bounded_first_batch_if_later_deal_outside_cohort(connected_placed):
    db,obs,raw,live=connected_placed
    data=[note(note_id=i+1) for i in range(200)]+[note(lead=13)]
    manifest={'account_id':123,'account_domain':live.account_id,'notes':data}
    with pytest.raises(CRMAccessError,match='moved_notes_scope_changed'):
        import_manifest(lambda:db,A,11,live.account_id,123,manifest,
                        expected_binding=live,dry_run=False)
    db.rollback()
    with db.cursor() as cur:
        assert 'crm_imported_notes' not in read(cur,obs.binding,'leads',12)
    assert not db.execute("SELECT 1 FROM saas_tenant_audit_events WHERE action='crm_deal_import_kommo_notes'")


def test_imported_only_visible_offline_to_existing_note_policy_with_overrides(connected_placed):
    from tenant_scoped_access_store import read_access_profile
    from tenant_kommo_local_deal import _offline_feed
    db,obs,raw,live=connected_placed
    data=[note(),note(note_id=56),note(note_id=57)]
    assert import_batch(db,A,11,live.account_id,data,expected_binding=live,dry_run=False)['inserted']==3
    db.commit()
    with db.cursor() as cur:
        overlay=read(cur,obs.binding,'leads',12)
        write(cur,obs.binding,'leads',12,{**overlay,'crm_note_overrides':{
            '56':{'id':'56','text':'Local edit','created_at':100},
            '57':{'deleted':True}}})
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    with db.cursor() as cur:
        owner=read_access_profile(cur,A,11)
        base={'tenant_id':A,'kommo_lead_id':12,'pipeline_id':20,'status_id':201,'raw':raw}
        visible=_offline_feed(cur,owner,base)
        assert {item['id']:item['text'] for item in visible['feed_saved_notes']}=={
            '55':'Synthetic saved note','56':'Local edit'}
        assert [item['imported_from'] for item in visible['feed_saved_notes'] if item['id']=='55']==['kommo']
        staff={**owner,'role':'admin','telegram_id':22,'permissions':['deals:view']}
        notes=_offline_feed(cur,staff,base)['feed_saved_notes']
        assert notes==visible['feed_saved_notes']
        assert all(item['editable'] is False for item in notes)
