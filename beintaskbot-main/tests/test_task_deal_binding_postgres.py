"""Disposable PostgreSQL acceptance for local task/deal associations."""
import pytest

from test_task_read_save_flow_postgres import (
    A, B, DEALS, database, db, staff, task_flow, _task_local_observe,
)
import tenant_task_flow as flow
import tenant_task_deal_binding as bindings


@pytest.mark.parametrize("source", ["native", "kommo"])
def test_attach_detach_local_compare_and_swap(task_flow, monkeypatch, source):
    f=task_flow
    monkeypatch.setenv("KOMMO_LOCAL_ACTION_TENANTS", A)
    profile={"tenant_id":A,"telegram_id":11}
    ident=str(f["native"]["a"]["id"]) if source=="native" else "501"
    with f["factory"]() as conn, conn.cursor() as cur:
        bindings.migrate(cur)
    if source=="kommo":
        _task_local_observe(f,A,501,replace_fixture=True)
    prior=flow.read(profile,source=source,task_id=ident)["task"]["task_deal_binding"]
    target={"source":"native","id":str(DEALS[0])}
    next_state=bindings.change(profile,source,ident,{"deal":target,"revision":prior["revision"]})
    assert next_state["link"]["id"]==target["id"]
    assert flow.read(profile,source=source,task_id=ident)["task"]["task_deal_binding"]==next_state
    with pytest.raises(flow.TaskFlowError) as err:
        bindings.change(profile,source,ident,{"deal":None,"revision":prior["revision"]})
    assert err.value.status==409
    with pytest.raises(flow.TaskFlowError):
        bindings.change({"tenant_id":B,"telegram_id":22},source,ident,
                        {"deal":target,"revision":next_state["revision"]})
    end=bindings.change(profile,source,ident,{"deal":None,"revision":next_state["revision"]})
    assert end["linked"] is False and end["link"] is None
    assert flow.read(profile,source=source,task_id=ident)["task"]["task_deal_binding"]==end
    assert not f["provider"].calls
