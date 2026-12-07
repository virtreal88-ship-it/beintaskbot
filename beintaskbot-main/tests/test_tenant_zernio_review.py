
"""Synthetic DB proofs and mocked model calls. Never sends a message."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

import pytest

import tenant_zernio_review_api as api
import tenant_zernio_review_state as state
from tenant_linear_policy import TenantLinearError
from tenant_zernio_direct_work import observe
from tenant_zernio_staff_reply import _claim
from test_tenant_zernio_projection import A, CA, consume, deliver, event
from test_tenant_zernio_staff_access import database, db, setup

AGENT = {"id": str(UUID(int=314)), "version": 1, "mode": "review"}
MEMBER = {"tenant_id": A, "telegram_id": 31}
DDL = Path(__file__).resolve().parents[1] / "migrations/zernio_tiktok_review_state.sql"


def test_review_scope_pin_fails_closed_across_connection_changes(monkeypatch):
    from dataclasses import replace
    from tenant_zernio_webhook import Receiver

    first = Receiver("fixture", b"fixture", A, CA, str(UUID(int=12)), "test-account")
    monkeypatch.setattr(api, "ai_enabled", lambda _: True)
    monkeypatch.setattr(api, "configured_scope", lambda _: first)
    env = {state.FLAG: "1"}
    assert api.scope_for(env) is None
    env[api.SCOPE_PIN] = api.scope_sha256(first)
    assert api.scope_for(env) is first
    for changed in (replace(first, account_id="other-account"),
                    replace(first, source_id=str(UUID(int=13))),
                    replace(first, incarnation=str(UUID(int=14))),
                    replace(first, tenant_id=str(UUID(int=15)))):
        monkeypatch.setattr(api, "configured_scope", lambda _, changed=changed: changed)
        assert api.scope_for(env) is None
    assert api.scope_for({**env, state.FLAG:"0"}) is None


def test_native_review_does_not_change_shared_agent_or_enable_manual():
    shared = {**AGENT, "mode": "automatic"}
    assert api._review_agent(shared) == AGENT
    assert shared["mode"] == "automatic"
    assert api._review_agent(AGENT) == AGENT
    with pytest.raises(TenantLinearError, match="review_unavailable"):
        api._review_agent({**AGENT, "mode": "manual"})


def _request(scope, action, revision=0, inbound=None, work=2):
    from tenant_zernio_dialog_read import _rev
    return {"thread":"assigned", "expected_work_revision":work,
            "expected_source_revision":_rev((A,CA,scope.account_id),scope.incarnation,"assigned"),
            "expected_review_revision":revision, "action":action, "inbound_id":inbound}


def test_on_view_review_never_replays_and_rechecks_pause(setup, monkeypatch):
    db, scope, _ = setup
    env = {state.FLAG:"1"}
    monkeypatch.setattr(api,"scope_for",lambda env: scope if env.get(state.FLAG)=="1" else None)
    monkeypatch.setattr(api,"_available",lambda *_: True)
    calls = []

    def authority(cur, profile, bound, thread, revision, work_revision, env):
        subject,latest,when=_claim(cur,profile,bound,thread,revision,work_revision)
        return (A,subject.actor,{"manual_text_only":True},AGENT),latest["platform_message_id"],when

    def generate(profile, provider, source, thread, _request_id, evidence, context, **options):
        assert provider=="tiktok" and options["review"] is True and "tool_route" not in options
        assert options["native_text_review"](None)==[scope.account_id,scope.incarnation,1]
        with db.cursor() as cur:
            context(cur)
        calls.append(evidence[-1]["message"])
        # A human pauses while the model is working. A stale suggestion can't publish.
        assert api.run(lambda:db,MEMBER,scope,_request(scope,"pause",1,work=3),env)["active"] is False
        with db.cursor() as cur:
            context(cur)
        pytest.fail("Paused result published")

    monkeypatch.setattr(api,"_authority",authority)
    monkeypatch.setattr(api,"generate_for_route",generate)
    with pytest.raises(TenantLinearError,match="review_unavailable"):
        api.run(lambda:db,MEMBER,scope,_request(scope,"enable"),env)
    with db.cursor() as cur:
        cur.execute(DDL.read_text())
    db.commit()
    with pytest.raises(TenantLinearError,match="review_unavailable"):
        api.run(lambda:db,MEMBER,scope,_request(scope,"enable"),{})
    assert api.run(lambda:db,MEMBER,scope,_request(scope,"enable"),env)=={"revision":1,"active":True}
    with pytest.raises(TenantLinearError,match="review_state_changed"):
        api.run(lambda:db,MEMBER,scope,_request(scope,"draft",1,"native-2"),env)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        api.run(lambda:db,{**MEMBER,"telegram_id":32},scope,_request(scope,"pause",1),env)
    assert not calls
    with db.cursor() as cur:
        # Keep the real watermark test above. Move it back artificially only
        # to make a genuine synthetic inbound after it, without sleeping.
        cur.execute(f"UPDATE {state.TABLE} SET resume_after=now()-interval '3 seconds'")
        fresh=event(seq=50,thread="assigned",native="fresh-50",external="external-50")
        fresh["message"]["attachments"]=[]
        assert deliver(cur,scope.incarnation,fresh)=="accepted"
        assert consume(cur,scope.incarnation)[0].live_observation
        assert observe(cur,scope,"assigned","fresh-50")["revision"]==3
    db.commit()
    with pytest.raises(TenantLinearError,match="review_state_changed"):
        api.run(lambda:db,MEMBER,scope,_request(scope,"draft",1,"fresh-50",work=3),env)
    assert calls==["fresh-50"]
    assert api.run(lambda:db,MEMBER,scope,_request(scope,"resume",2,work=3),env)=={"revision":3,"active":True}
    with pytest.raises(TenantLinearError,match="review_state_changed"):
        api.run(lambda:db,MEMBER,scope,_request(scope,"draft",3,"fresh-50",work=3),env)
    with db.cursor() as cur:
        cur.execute("SELECT to_regclass('saas_zernio_tiktok_outbox') IS NULL AS no_transport")
        assert cur.fetchone()["no_transport"] is True


def test_offer_denies_old_inbound_and_changed_agent_or_actor():
    now=datetime.now(timezone.utc)
    row={"actor":31, "agent_id":AGENT["id"], "agent_version":1, "revision":9,
         "active":True,"resume_after":now}
    assert not state.current_offer(row,31,AGENT,now)["eligible"]
    assert state.current_offer(row,31,AGENT,now+timedelta(seconds=1))["eligible"]
    assert state.current_offer(row,32,AGENT,now)["action"]=="enable"
    assert state.current_offer(row,31,{**AGENT,"version":2},now)["action"]=="enable"


def test_native_review_requires_budget_and_never_runs_tools(db, monkeypatch):
    from unittest.mock import Mock
    import tenant_tiktok_ai_draft as draft
    import tenant_ai_spend_budget as budget

    monkeypatch.setenv("AI_AGENTS_ENABLED","1")
    monkeypatch.setattr(draft,"_connect",lambda:db)
    monkeypatch.setattr("tenant_ai_agent_models.company_ready",lambda _settings:False)
    monkeypatch.setattr("tenant_ai_agent_key_policy.choose_api_credential",lambda *_:("mock-key","platform"))
    monkeypatch.setattr("tenant_ai_agent_key_policy.platform_model_allowed",lambda _:True)
    model=Mock(return_value=("Draft only",{"input_tokens":5,"output_tokens":3,"total_tokens":8}))
    tools=Mock(side_effect=AssertionError("review must not use CRM tools"))
    monkeypatch.setattr("tenant_chat_ai_provider.generate",model)
    monkeypatch.setattr("tenant_ai_crm_tool_runtime.prepare",tools)
    monkeypatch.setattr("tenant_ai_crm_tool_runtime.automatic_documents",tools)
    reserve=Mock(return_value=None)
    settle=Mock()
    monkeypatch.setattr(budget,"reserve",reserve)
    monkeypatch.setattr(budget,"settle",settle)
    agent={**AGENT,"model":"gpt-6-luna","name":"Fixture agent","instructions":"","language":"ru"}
    ctx=lambda _cur:(A,11,{"manual_text_only":True,"updated_at":None},agent)
    messages=[{"message":"fresh-budget","body":"Synthetic question","outgoing":0}]
    call=lambda: draft.generate_for_route({"tenant_id":A,"telegram_id":11},"tiktok",CA,"exact-thread",None,messages,ctx,
                                          review=True,native_text_review=lambda cur:["account","incarnation",1])
    with pytest.raises(TenantLinearError,match="ai_budget_required"):
        call()
    model.assert_not_called()
    reserve.return_value=True
    result=call()
    assert result["source_message_id"]=="fresh-budget" and result["text"]=="Draft only"
    assert call()==result
    model.assert_called_once()
    settle.assert_called_once()
    tools.assert_not_called()
