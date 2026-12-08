"""Synthetic only: choose an existing CRM customer and follow the single contact record."""
import pytest
from retained_task_contact_fixture import linked, board, database, db, source, retained, detail, command, profile
from test_kommo_board_provenance_postgres import A,B
from tenant_kommo_task_unlink import unlink
from tenant_task_customer import search_contacts, set_retained_contact
from tenant_task_flow import TaskFlowError

ONE="00000000-0000-0000-0000-000000000541"
TWO="00000000-0000-0000-0000-000000000542"
FOREIGN="00000000-0000-0000-0000-000000000543"


@pytest.fixture
def contacts(linked):
    db,raw,obs=linked
    db.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone) VALUES
       (%s,%s,'Alpha Existing','+994501111111'),(%s,%s,'Beta Existing','+994502222222'),
       (%s,%s,'Secret Existing','+994503333333')""",(ONE,A,TWO,A,FOREIGN,B))
    db.commit()
    return db,raw,obs


def select(row, contact):
    return dict(action="set_retained_contact",source="kommo",task_id=row["id"],contact_id=contact,
                expected_customer_revision=row["offline_customer_revision"])


def test_detach_choose_replace_and_live_contact_name_phone(contacts):
    db,raw,_=contacts
    start=detail(db)
    unlinked=unlink(profile(),command(start,"contact"))["task"]
    assert unlinked["customer_name"]=="" and not unlinked["source_revision"]
    assert [item["id"] for item in search_contacts(profile(),"41","Existing",unlinked["offline_customer_revision"])]==[ONE,TWO]
    assert [item["id"] for item in search_contacts(profile(),"41","050 222 22 22",unlinked["offline_customer_revision"])]==[TWO]
    with pytest.raises(TaskFlowError,match="task_contact_unavailable"):
        set_retained_contact(profile(),select(unlinked,FOREIGN))
    linked_one=set_retained_contact(profile(),select(unlinked,ONE))
    assert linked_one["customer_name"]=="Alpha Existing" and linked_one["related_contact"]["id"]==ONE
    with pytest.raises(TaskFlowError,match="task_customer_changed"):
        set_retained_contact(profile(),select(unlinked,TWO))
    db.rollback()
    linked_two=set_retained_contact(profile(),select(linked_one,TWO))
    assert linked_two["customer_name"]=="Beta Existing" and linked_two["related_contact"]["id"]==TWO
    assert linked_two["source_revision"] is None and linked_two["kommo_lead_id"]=="50"
    db.execute("UPDATE saas_crm_native_contacts SET display_name='Beta Renamed',phone='+994509999999' WHERE id=%s",(TWO,))
    db.commit()
    refreshed=detail(db)
    assert (refreshed["customer_name"],refreshed["customer_phone"])==("Beta Renamed","+994509999999")
    assert refreshed["offline_customer_revision"]==linked_two["offline_customer_revision"]
    assert refreshed["offline_unlink"]["contact"]==linked_two["offline_unlink"]["contact"]
    assert db.execute("SELECT raw,kommo_lead_id FROM saas_crm_tasks WHERE kommo_task_id=41")[0]=={"raw":raw,"kommo_lead_id":50}
    assert db.execute("""SELECT customer_name,customer_phone,linked_contact_id::text
        FROM saas_crm_task_customer_overrides WHERE task_ref='41'""")[0]=={
            "customer_name":None,"customer_phone":None,"linked_contact_id":TWO}


def test_task_update_grant_without_customers_grant_cannot_search_or_write(contacts, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED","1")
    db,_,_=contacts
    start=detail(db)
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
      VALUES(%s,77,'operator','Task editor','[]')""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s,'members','{"77":{"kommo_user_id":121,"access_scopes":{
        "tasks":{"view":"all","update":"all"},"customers":{"view":"none"}}}}')""",(A,))
    db.commit()
    staff=profile(77,"operator")
    seen=detail(db,staff)
    assert seen["offline_edit_revision"] and not seen.get("offline_customer_revision")
    with pytest.raises(TaskFlowError,match="task_customer_changed"):
        search_contacts(staff,"41","Existing",start["offline_customer_revision"])
    with pytest.raises(TaskFlowError,match="task_customer_changed"):
        set_retained_contact(staff,select(start,TWO))
