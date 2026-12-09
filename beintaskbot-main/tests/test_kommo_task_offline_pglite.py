"""No real CRM or provider I/O; exercise authorization and persisted SQL overlays."""
import pytest
from test_kommo_board_provenance_postgres import A, B, board, cache, database, db, seed, source
import tenant_task_flow as flow
from tenant_kommo_local_state import migrate, write
from tenant_kommo_task_offline import normalize, update


def profile(actor=11, role="owner"):
    return {"tenant_id": A, "telegram_id": actor, "role": role, "active": True}


@pytest.fixture
def retained(board, monkeypatch):
    monkeypatch.setenv("KOMMO_LOCAL_ACTION_TENANTS", A)
    monkeypatch.setattr(flow, "_connect", lambda: board)
    raw, obs = seed(board, "tasks", {"id": 41, "updated_at": 100, "text": "Original", "created_by": 121})
    cache(board, "tasks", {"id": 42, "text": "Unverified"})
    with board.cursor() as cur:
        migrate(cur)
        write(cur, obs.binding, "tasks", 41, {"preserve": "other metadata"})
    board.execute("UPDATE saas_tenant_integrations SET status='disconnected' WHERE tenant_id=%s", (A,))
    board.commit()
    return board, raw, obs


def detail(db, supplied=None, ident="41"):
    supplied = supplied or profile()
    with db.cursor() as cur:
        current, _ = flow._profiles(cur, A, supplied["telegram_id"])
        row = next(iter(flow._rows(cur, current, "kommo", task_id=ident)), {})
    db.commit()
    return row


def body(row, **changes):
    return {"task_id": "41", "expected_revision": row.get("offline_edit_revision", "0"*64),
            "text": "CRM only", "due_at": "2031-01-02T10:15:00+04:00", "priority": "urgent", **changes}


def test_save_conflict_noop_preserves_provider_cache_and_outboxes(retained):
    db, raw, obs = retained
    beginning = detail(db)
    assert len(beginning["offline_edit_revision"]) == 64 and beginning["source_revision"] is None
    cmd = body(beginning)
    saved = update(profile(), cmd)
    row = saved["task"]
    assert saved["local_only"] and row["text"] == row["description"] == "CRM only"
    assert row["due_at"] == "2031-01-02T06:15:00+00:00"
    assert row["priority"] == "urgent" and row["source_revision"] is None
    assert detail(db) == row
    assert update(profile(), body(row))["task"] == row
    with pytest.raises(flow.TaskFlowError, match="board_conflict"):
        update(profile(), cmd)
    db.rollback()
    assert db.execute("SELECT raw FROM saas_crm_tasks WHERE kommo_task_id=41")[0]["raw"] == raw
    assert db.execute("SELECT value FROM saas_crm_kommo_local_state WHERE external_id=41")[0]["value"]["preserve"] == "other metadata"
    assert db.execute("SELECT count(*)::int AS n FROM saas_tenant_audit_events WHERE action='kommo_task_offline_edit'")[0]["n"] == 1
    for table in ("saas_crm_sync_outbox", "saas_crm_relation_outbox", "saas_crm_scalar_outbox"):
        assert db.execute(f"SELECT count(*)::int AS n FROM {table}")[0]["n"] == 0


def test_unproven_reconnect_provider_closed_and_bad_payload_fail_closed(retained):
    db, raw, obs = retained
    opening = detail(db)
    assert not detail(db, ident="42").get("offline_edit_revision")
    with pytest.raises(flow.TaskFlowError, match="task_forbidden"):
        update(profile(), body(opening, task_id="42"))
    db.rollback()
    db.execute("UPDATE saas_crm_tasks SET completed=true WHERE kommo_task_id=41")
    db.commit()
    with pytest.raises(flow.TaskFlowError, match="board_task_completed"):
        update(profile(), body(opening))
    db.rollback()
    db.execute("UPDATE saas_tenant_integrations SET status='connected' WHERE tenant_id=%s", (A,))
    db.commit()
    assert not detail(db).get("offline_edit_revision")
    with pytest.raises(flow.TaskFlowError, match="board_source_sync_required"):
        update(profile(), body(opening))
    db.rollback()
    for field in ({"task_id": 41}, {"due_at": "2031-01-02"}, {"priority": "root"}, {"responsible_id": "11"}):
        with pytest.raises(flow.TaskFlowError):
            normalize(body(opening, **field))



def test_employee_needs_both_task_update_all_and_historical_record_scope(retained, monkeypatch):
    db, _, _ = retained
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED", "1")
    db.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s::uuid,77,'operator','Editor','[]'),(%s::uuid,78,'operator','Reader','[]'),
              (%s::uuid,79,'operator','Unrelated','[]')""", (A, A, A))
    db.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value)
        VALUES(%s::uuid,'members',
          '{"77":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","update":"all"}}},
            "78":{"kommo_user_id":121,"access_scopes":{"tasks":{"view":"all","update":"none"}}},
            "79":{"kommo_user_id":999,"access_scopes":{"tasks":{"view":"all","update":"all"}}}}')
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""", (A,))
    db.commit()
    editor, reader, unrelated = (profile(actor, "operator") for actor in (77, 78, 79))
    editor_row = detail(db, editor)
    assert editor_row.get("offline_edit_revision")
    assert detail(db, reader)["id"] == "41" and not detail(db, reader).get("offline_edit_revision")
    assert detail(db, unrelated) == {}
    for actor in (reader, unrelated):
        with pytest.raises(flow.TaskFlowError, match="task_forbidden"):
            update(actor, body(editor_row))
        db.rollback()
    assert update(editor, body(editor_row))["task"]["priority"] == "urgent"
    assert detail(db, reader)["priority"] == "urgent"



def test_archived_deal_changed_snapshot_and_other_generation_do_not_allow_edits(retained):
    db, raw, obs = retained
    before = detail(db)
    db.execute("INSERT INTO saas_crm_deals(tenant_id,kommo_lead_id,deleted_at) VALUES(%s::uuid,23,now())", (A,))
    db.execute("UPDATE saas_crm_tasks SET kommo_lead_id=23 WHERE kommo_task_id=41")
    db.commit()
    assert detail(db) == {}
    with pytest.raises(flow.TaskFlowError, match="task_forbidden"):
        update(profile(), body(before))
    db.rollback()
    db.execute("UPDATE saas_crm_deals SET deleted_at=NULL WHERE kommo_lead_id=23")
    db.commit()
    update(profile(), body(before))
    cache(db, "tasks", {**raw, "updated_at": 101})
    db.commit()
    assert not detail(db).get("offline_edit_revision")
    assert detail(db)["text"] != "CRM only"
    cache(db, "tasks", raw)
    db.execute("UPDATE saas_crm_board_provenance SET connection_generation='kommo:test-other' WHERE resource='tasks' AND external_id=41")
    db.commit()
    assert not detail(db).get("offline_edit_revision")
    assert detail(db)["text"] != "CRM only"

def test_board_can_move_verified_old_task_without_changing_other_fields(retained):
    db, raw, obs = retained
    with db.cursor() as cur:
        write(cur, obs.binding, "tasks", 41, {"text": "Previously edited", "offline_task_fields": {"priority": "urgent"}, "preserve": "metadata"})
        owner, _ = flow._profiles(cur, A, 11)
        tasks = {row["id"]: row for row in flow._rows(cur, owner, "kommo", limit=25)}
    db.commit()
    task = tasks["41"]
    assert task["offline_edit_revision"] and not task["source_revision"]
    assert not tasks["42"].get("offline_edit_revision")
    command = {"task_id": "41", "expected_revision": task["offline_edit_revision"],
               "due_at": "2031-01-02T10:15:00+04:00"}
    saved = update(profile(), command)["task"]
    assert saved["due_at"] == "2031-01-02T06:15:00+00:00"
    assert saved["text"] == task["text"] == "Previously edited"
    assert saved["priority"] == task["priority"] == "urgent"
    assert saved["offline_edit_revision"] != command["expected_revision"]
    with pytest.raises(flow.TaskFlowError, match="board_conflict"):
        update(profile(), command)
    db.rollback()
    assert db.execute("SELECT raw FROM saas_crm_tasks WHERE kommo_task_id=41")[0]["raw"] == raw
    for table in ("saas_crm_sync_outbox", "saas_crm_relation_outbox", "saas_crm_scalar_outbox"):
        assert db.execute(f"SELECT count(*)::int AS n FROM {table}")[0]["n"] == 0
