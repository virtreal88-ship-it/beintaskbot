"""Isolated PostgreSQL-compatible checks for task reads through current deal placement."""
import json

import pytest

from test_kommo_board_provenance_postgres import A, B, board, database, db, seed, source
from tenant_kommo_local_state import migrate, write
from tenant_task_flow import TaskFlowError, _attempt, _rows, read

ACTOR = {"tenant_id": A, "telegram_id": 77}


@pytest.fixture
def placed(board, monkeypatch):
    monkeypatch.setenv("KOMMO_LOCAL_ACTION_TENANTS", A)
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED", "1")
    monkeypatch.setattr("tenant_task_flow._connect", lambda: board)
    board.execute("""UPDATE saas_tenants SET modules='{"tasks":true,"deals":true}' WHERE id=%s::uuid""", (A,))
    board.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES (%s::uuid,77,'manager','Synthetic member','["tasks","deals"]')""", (A,))
    config={"77":{"pipeline_ids":["10","assigned"], "access_scopes":{
        "tasks":{"view":"all","update":"all","delete":"all"},"deals":{"view":"all"}}}}
    board.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES (%s::uuid,'members',%s::jsonb) ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",
        (A,json.dumps(config)))
    with board.cursor() as cur:
        migrate(cur)
    for pipeline,stage,hidden in (("10","101",False),("assigned","one",False),
                                   ("assigned","hidden",True),("other","one",False)):
        board.execute("""INSERT INTO saas_tenant_pipelines(tenant_id,pipeline_id,owner_telegram_id)
            VALUES (%s::uuid,%s,11) ON CONFLICT DO NOTHING""", (A,pipeline))
        board.execute("""INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,settings)
            VALUES (%s::uuid,%s,%s,'Stage',%s::jsonb) ON CONFLICT DO NOTHING""",
            (A,pipeline,stage,json.dumps({"visible":not hidden})))
    for i, current, stage, original in ((1,"assigned","one",20),(2,"other","one",20),(3,"assigned","hidden",20),
                                        (4,None,None,10),(5,None,None,20),(6,"assigned","one",20)):
        did, tid = 100+i, 500+i
        deal, obs = seed(board,"leads",{"id":did,"pipeline_id":original,"status_id":original*10+1,"updated_at":100})
        board.execute("""UPDATE saas_crm_deals SET pipeline_id=%s,status_id=%s
                          WHERE tenant_id=%s::uuid AND kommo_lead_id=%s""",(original,original*10+1,A,did))
        seed(board,"tasks",{"id":tid,"entity_id":did,"entity_type":"leads","updated_at":100,"text":"Synthetic task"})
        board.execute("""UPDATE saas_crm_tasks SET kommo_lead_id=%s, text='Synthetic task',
                          due_at=now()-make_interval(days=>%s) WHERE tenant_id=%s::uuid AND kommo_task_id=%s""",
                      (did,i,A,tid))
        if current:
            with board.cursor() as cur:
                write(cur,obs.binding,"leads",did,{"native_placement":{"pipeline_id":current,"stage_id":stage,"revision":"placement"}})
    board.execute("UPDATE saas_crm_tasks SET completed=true WHERE tenant_id=%s::uuid AND kommo_task_id=506",(A,))
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s::uuid",(A,))
    board.commit()
    return board


def ids(result):
    return {row["id"] for row in result["tasks"]}


def test_list_detail_status_and_pagination(placed):
    placed.execute(
        "INSERT INTO saas_crm_tasks(tenant_id,kommo_task_id,kommo_lead_id,text) VALUES (%s::uuid,501,101,'Another tenant')",
        (B,),
    )
    placed.commit()
    assert ids(read(ACTOR,source="kommo",status="open")) == {"501","504"}
    assert ids(read(ACTOR,source="kommo",status="completed")) == {"506"}
    assert ids(read(ACTOR,source="kommo",search="Synthetic task")) == {"501","504","506"}
    task=read(ACTOR,source="kommo",task_id="501")["task"]
    assert task["id"]=="501" and task["kommo_lead_id"]=="101"
    assert task["description"]=="Synthetic task"
    assert not any(task.get(k) for k in ("offline_edit_revision","offline_completion_revision","offline_archive_revision"))
    for task_id in ("502","503","505"):
        with pytest.raises(TaskFlowError,match="task_not_found"):
            read(ACTOR,source="kommo",task_id=task_id)
    def second(cur, profile, _):
        assert [r["id"] for r in _rows(cur,profile,"kommo",status="open",limit=1,offset=1,
                                       follow_current_deal=True)] == ["501"]
        assert not _rows(cur,profile,"kommo",task_id="501")  # existing write admission is unchanged
    _attempt(ACTOR,second)


@pytest.mark.parametrize("update", [
    "UPDATE saas_crm_board_provenance SET account_id='other.kommo.com' WHERE resource='tasks' AND external_id=501",
    "UPDATE saas_crm_board_provenance SET connection_generation='other' WHERE resource='tasks' AND external_id=501",
    "UPDATE saas_crm_board_provenance SET source_revision='invalid' WHERE resource='tasks' AND external_id=501",
    "UPDATE saas_crm_tasks SET raw=jsonb_set(raw,'{entity_id}','102') WHERE kommo_task_id=501",
    "UPDATE saas_crm_tasks SET raw=jsonb_set(raw,'{text}','\"unverified\"') WHERE kommo_task_id=501",
    "UPDATE saas_crm_deals SET raw=jsonb_set(raw,'{updated_at}','999') WHERE kommo_lead_id=101",
    "UPDATE saas_crm_deals SET deleted_at=now() WHERE kommo_lead_id=101",
    "UPDATE saas_tenant_pipelines SET active=false WHERE pipeline_id='assigned'",
    "UPDATE saas_tenant_integrations SET status='connected' WHERE provider='kommo'",
    """UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,'{77,access_scopes,deals,view}','"none"') WHERE policy_key='members'""",
    """UPDATE saas_tenant_workflow_policies SET value=jsonb_set(value,'{77,access_scopes,tasks,view}','"self"') WHERE policy_key='members'""",
    """UPDATE saas_crm_kommo_local_state SET value=jsonb_set(value, '{native_placement,pipeline_id}', '"other"') WHERE external_id=101""",
])
def test_no_access_by_old_id_or_unavailable_scope(placed,update):
    placed.execute(update)
    placed.commit()
    assert "501" not in ids(read(ACTOR,source="kommo",status="open"))
    with pytest.raises(TaskFlowError,match="task_not_found"):
        read(ACTOR,source="kommo",task_id="501")

def test_archived_task_unavailable_through_placement(placed):
    placed.execute('''INSERT INTO saas_crm_kommo_task_archives
        (tenant_id,account_id,external_id,connection_generation,source_revision,request_revision,archived_by)
        SELECT tenant_id,account_id,external_id,connection_generation,source_revision,'archive',11
        FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid AND resource='tasks' AND external_id=501''',(A,))
    placed.commit()
    assert ids(read(ACTOR,source="kommo",status="open"))=={"504"}
    with pytest.raises(TaskFlowError,match="task_not_found"):
        read(ACTOR,source="kommo",task_id="501")
