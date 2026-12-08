"""Verified imported task relation uses a live, independently scoped CRM contact."""
import pytest
from test_retained_kommo_task_contact_pglite import contacts, linked, board, database, db, source, retained, detail, profile, ONE, TWO, select
from test_kommo_board_provenance_postgres import A,seed
from tenant_crm_relation_contract import BoundIdentity, RecordRef
from tenant_crm_relation_identity import bind_identity
from tenant_kommo_task_unlink import unlink
from tenant_kommo_local_state import write
from tenant_task_customer import set_retained_contact
import tenant_task_flow as flow


@pytest.mark.parametrize("origin",["lead-local","lead-imported","task-contact"])
def test_ordinary_staff_inherits_exact_contact_and_can_edit_detach_replace(contacts,monkeypatch,origin):
    db,raw,obs=contacts
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED","1")
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
         VALUES(%s,77,'operator','Operator','[]')""",(A,))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
      VALUES(%s,'members','{"77":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","update":"all"},
        "deals":{"view":"all"},"customers":{"view":"self","update":"self"}}}}')""",(A,))
    db.execute("UPDATE saas_crm_native_contacts SET access_responsible_id=77 WHERE id IN (%s,%s)",(ONE,TWO))
    db.execute("DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s AND resource='leads' AND external_id=50",(A,))
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    seed(db,"leads",{"id":50,"created_by":121,"updated_at":100,"name":"Original deal",
        "pipeline_id":7,"status_id":8,"_embedded":{"contacts":[{"id":598},{"id":599,"is_main":True}]}})
    if origin=="task-contact":
        raw,obs=seed(db,"tasks",{**raw,"entity_type":"contacts","entity_id":599})
        db.execute("UPDATE saas_crm_tasks SET kommo_lead_id=0 WHERE kommo_task_id=41")
    with db.cursor() as cur:
        if origin=="lead-local":
            write(cur,obs.binding,"leads",50,{"deal_fields":{"contact_id":ONE}})
        else:
            bind_identity(cur,BoundIdentity(RecordRef("contact",ONE),"599",obs.binding),
                          provenance="imported",evidence_id="synthetic-contact-import")
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    staff=profile(77,"operator")
    old=flow.read(staff,source="kommo",task_id="41")["task"]
    assert not old.get("crm_assignment_only")
    assert old["related_contact"]["id"]==ONE and old["customer_name"]=="Alpha Existing"
    assert old["source_revision"] is None
    assert old["offline_customer_revision"] and old["offline_unlink"]["contact"]
    db.execute("""UPDATE saas_crm_native_contacts SET display_name='Edited same client',phone='+994509998877'
        WHERE id=%s""",(ONE,))
    db.commit()
    fresh=flow.read(staff,source="kommo",task_id="41")["task"]
    assert fresh["related_contact"]["id"]==ONE and fresh["customer_name"]=="Edited same client"
    assert fresh["customer_phone"]==fresh["contact_card_phone"]=="+994509998877"
    assert old["offline_customer_revision"]==fresh["offline_customer_revision"]
    assert old["offline_unlink"]["contact"]==fresh["offline_unlink"]["contact"]
    assert any(row["id"]=="41" and row["customer_name"]=="Edited same client"
               for row in flow.read(staff,source="kommo")["tasks"])
    detached=unlink(staff,{"task_id":"41","relation":"contact","expected_revision":fresh["offline_unlink"]["contact"]})["task"]
    assert not detached.get("related_contact") and detached["customer_name"]==""
    with pytest.raises(flow.TaskFlowError,match="task_customer_changed"):
        set_retained_contact(staff,select(fresh,TWO))
    next_task=set_retained_contact(staff,select(detached,TWO))
    assert next_task["customer_name"]=="Beta Existing" and next_task["related_contact"]["id"]==TWO
    assert db.execute("SELECT raw FROM saas_crm_tasks WHERE kommo_task_id=41")[0]["raw"]==raw


def test_unverified_identity_and_revoked_contact_are_not_inferred(contacts):
    db,_,obs=contacts
    db.execute("DELETE FROM saas_crm_kommo_local_state WHERE tenant_id=%s AND resource='leads' AND external_id=50",(A,))
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s",(A,))
    db.commit()
    seed(db,"leads",{"id":50,"updated_at":100,"_embedded":{"contacts":[{"id":599},{"id":598}]}})
    with db.cursor() as cur:
        bind_identity(cur,BoundIdentity(RecordRef("contact",ONE),"599",obs.binding),
                      provenance="imported",evidence_id="synthetic-not-unique")
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s",(A,))
    db.commit()
    no_guess=detail(db)
    assert not no_guess.get("contact_card_id") and no_guess["customer_name"]=="Original client"
    with db.cursor() as cur:
        write(cur,obs.binding,"leads",50,{"deal_fields":{"contact_id":ONE}})
    db.execute("UPDATE saas_crm_native_contacts SET archived_at=now() WHERE id=%s",(ONE,))
    db.commit()
    hidden=detail(db)
    assert hidden["customer_name"]=="" and not hidden.get("related_contact")
    assert not hidden.get("offline_customer_revision") and not hidden.get("offline_unlink",{}).get("contact")
