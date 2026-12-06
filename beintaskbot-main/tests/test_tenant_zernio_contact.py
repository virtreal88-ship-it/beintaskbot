"""An employee-recorded contact note is not provider data or a CRM identity link."""
import pytest

from tenant_linear_policy import TenantLinearError
from tenant_zernio_contact import migrate, update, view
from tenant_zernio_staff_access import apply_work
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup


def test_contact_note_is_bound_to_claim_source_incarnation_and_revision(setup):
    db, scope, _=setup
    env={"ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1"}
    with db.cursor() as cur:
        migrate(cur)
        with pytest.raises(TenantLinearError):
            update(cur,_auth(31),scope,{"thread":"new","expected_source_revision":"bad",
                                       "expected_work_revision":1},env)
        staff=_actor(cur,scope,31)
        source_rev=staff.revision("new")
        apply_work(cur,staff,"new",expected_revision=source_rev,action="accept",expected_work_revision=1)
        payload={"thread":"new","expected_source_revision":source_rev,"expected_work_revision":2,
                 "expected_contact_revision":0,"phone":"+1 (202) 555-0149"}
        with pytest.raises(TenantLinearError):
            update(cur,_auth(32),scope,payload,env)
        with pytest.raises(TenantLinearError):
            update(cur,_auth(31),scope,{**payload,"phone":"2025550149"},env)
        first=update(cur,_auth(31),scope,payload,env)
        assert first=={"phone":"+12025550149","can_edit":True,"revision":1,"origin":"staff_recorded"}
        assert view(cur,scope,"assigned",can_edit=False)=={"phone":None,"can_edit":False,"revision":0,"origin":None}
        with pytest.raises(TenantLinearError):
            update(cur,_auth(31),scope,payload,env)
        assert update(cur,_auth(31),scope,{**payload,"expected_contact_revision":1,"phone":None},env)=={
            "phone":None,"can_edit":True,"revision":2,"origin":None}
        apply_work(cur,staff,"new",expected_revision=source_rev,action="close",expected_work_revision=2)
        with pytest.raises(TenantLinearError):
            update(cur,_auth(31),scope,{**payload,"expected_contact_revision":2},env)
