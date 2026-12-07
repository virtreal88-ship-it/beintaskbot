"""Live TikTok route gets one contact; manual phone is not identity evidence."""
import pytest

from tenant_linear_policy import TenantLinearError
from tenant_zernio_contact import _linked, _route_key, migrate, update, view
from tenant_zernio_staff_access import apply_work
from test_tenant_zernio_staff_access import _actor, _auth, db, database, setup
from test_tenant_zernio_projection import deliver, event
from tenant_zernio_projection_worker import batch
import json
from uuid import uuid4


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
        with pytest.raises(TenantLinearError, match="contact_permission_denied"):
            update(cur,_auth(31),scope,payload,env)
        assert view(cur,scope,"new",can_edit=True,actor=31)["can_edit"] is False
        enable_customer_access(cur,scope)
        first=update(cur,_auth(31),scope,payload,env)
        assert first=={"phone":"+12025550149","can_edit":True,"revision":1,"origin":"staff_recorded"}
        assert view(cur,scope,"assigned",can_edit=False)=={"phone":None,"can_edit":False,"revision":0,"origin":None}
        with pytest.raises(TenantLinearError):
            update(cur,_auth(31),scope,payload,env)
        assert update(cur,_auth(31),scope,{**payload,"expected_contact_revision":1,"phone":None},env)=={
            "phone":None,"can_edit":True,"revision":2,"origin":None}
        local=update(cur,_auth(31),scope,{**payload,"expected_contact_revision":2,"phone":"050 123 45 67"},env)
        assert local["phone"]=="+994501234567" and local["revision"]==3
        apply_work(cur,staff,"new",expected_revision=source_rev,action="close",expected_work_revision=2)
        with pytest.raises(TenantLinearError):
            update(cur,_auth(31),scope,{**payload,"expected_contact_revision":2},env)



def enable_customer_access(cur,scope):
    cur.execute("UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,%s,%s::jsonb) "
        "WHERE tenant_id=%s::uuid AND policy_key='members'",
        (["31","access_scopes","customers"],json.dumps({"view":"all","create":"all","update":"all"}),scope.tenant_id))


def test_live_work_projection_creates_one_phone_less_contact_and_save_uses_it(setup):
    db, scope, _ = setup
    env={"ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1"}
    with db.cursor() as cur:
        migrate(cur)
        enable_customer_access(cur,scope)
        other=str(uuid4())
        cur.execute("INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone) "
                    "VALUES(%s::uuid,%s::uuid,'Same manual number, unrelated','+994501234567')",
                    (other,scope.tenant_id))
        payload=event(seq=12,thread="contact-live",native="native-live",external="external-live")
        assert deliver(cur,scope.incarnation,payload)=="accepted"
    db.commit()
    assert batch(lambda:db,scope,direct_work=True,direct_contact=True)["projected"]==1
    with db.cursor() as cur:
        route=_route_key(scope,"contact-live")
        record=_linked(cur,route)
        assert record and record["phone"]=="" and record["id"]!=other
        assert _linked(cur,_route_key(scope,"historical")) is None
        assert deliver(cur,scope.incarnation,payload)=="duplicate"
        actor=_actor(cur,scope,31)
        revision=actor.revision("contact-live")
        apply_work(cur,actor,"contact-live",expected_revision=revision,action="accept",expected_work_revision=1)
        assert view(cur,scope,"contact-live",can_edit=True,actor=31)["can_edit"] is True
        command={"thread":"contact-live","expected_source_revision":revision,"expected_work_revision":2,
                 "expected_contact_revision":0,"phone":"050 123 45 67"}
        assert update(cur,_auth(31),scope,command,env)["phone"]=="+994501234567"
        assert _linked(cur,route)=={**record,"phone":"+994501234567"}
        assert update(cur,_auth(31),scope,{**command,"expected_contact_revision":1,"phone":"994501234567"},env)["revision"]==1
        with pytest.raises(TenantLinearError,match="contact_revision_changed"):
            update(cur,_auth(31),scope,command,env)
        cur.execute("SELECT count(*) AS n FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND phone=%s",
                    (scope.tenant_id,"+994501234567"))
        assert cur.fetchone()["n"]==2  # no merge by unverified phone
