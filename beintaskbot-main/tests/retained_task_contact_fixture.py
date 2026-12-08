"""Exact retained Kommo unlink, exercised in an isolated synthetic DB."""
import json
import pytest

from test_kommo_task_offline_pglite import board, database, db, source, retained, detail, profile, seed
import tenant_task_flow as flow
from tenant_kommo_task_unlink import unlink
from tenant_task_customer import migrate as migrate_customer
from test_kommo_board_provenance_postgres import A


@pytest.fixture
def linked(retained):
    db, raw, obs = retained
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s", (A,))
    db.commit()
    seed(db,"leads",{"id":50,"updated_at":100,"name":"Original deal","pipeline_id":7,"status_id":8})
    raw, obs = seed(db,"tasks",{**raw,"entity_type":"leads","entity_id":50})
    db.execute("UPDATE saas_crm_tasks SET kommo_lead_id=50 WHERE tenant_id=%s AND kommo_task_id=41",(A,))
    db.execute("""UPDATE saas_crm_deals SET name='Original deal',contact_name='Original client',
        phone='+994000000',pipeline_id=7,status_id=8 WHERE tenant_id=%s AND kommo_lead_id=50""",(A,))
    with db.cursor() as cur:
        migrate_customer(cur)
    db.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s", (A,))
    db.commit()
    return db, raw, obs


def command(row, relation):
    return {"task_id":row["id"],"relation":relation,
            "expected_revision":row.get("offline_unlink",{}).get(relation,"0"*64)}
