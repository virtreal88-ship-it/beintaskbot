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
