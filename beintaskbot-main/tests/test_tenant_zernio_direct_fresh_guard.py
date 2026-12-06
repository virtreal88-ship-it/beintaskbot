"""Synthetic local SQL and proof readers; never call a provider."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from test_tenant_support_inbox import db, database
from test_tenant_zernio_projection import fixture, deliver, event
from test_tenant_zernio_direct_actions import config, USER
import tenant_zernio_direct_fresh_guard as guard
import tenant_zernio_direct_work as work
import tenant_zernio_inbox as inbox
import tenant_zernio_outbox as outbox
from tenant_zernio_projection_worker import batch
from tenant_zernio_webhook import configured_receiver


BODY={"text":"Synthetic approved reply"}


@pytest.fixture
def pilot(db):
    with db.cursor() as cur:
        epoch=fixture(cur)
        work.migrate(cur)
        outbox.migrate(cur)
        inbox.set_active(cur,USER["tenant_id"],config(epoch)["ZERNIO_TIKTOK_SOURCE_ID"],epoch,active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        assert deliver(cur,epoch,event())=="accepted"
    db.commit()
    env={**config(epoch),"TIKTOK_PILOT_ENABLED":"0","RAILWAY_DEPLOYMENT_ID":str(uuid4())}
    scope=configured_receiver(env)
    assert batch(lambda:db,scope,direct_info=False,direct_work=True)["projected"]==1
    with db.cursor() as cur:
        assert work.transition(cur,USER,scope,"one","accept",1)["revision"]==2
        row=work._get(cur,work._key(scope,"one"),lock=False)
    db.commit()
    route=(*scope.scope,scope.account_id,"one")
    cmd=outbox.Command(*route,"one",str(uuid4()),11,2,None,None)
    now=datetime.now(timezone.utc)
    approval=guard.PilotApproval(route,cmd.request_id,11,2,row["last_inbound_id"],
                                 guard._body_digest(BODY),now+timedelta(minutes=10))
    retired=guard.LegacyRetirement(route[:4],env["RAILWAY_DEPLOYMENT_ID"],now,True,True,True)
    window=guard.CompleteProviderWindow(route,approval.inbound_id,work._at(row["last_inbound_at"]),
                                       now,(),True,True)
    return db,scope,env,cmd,approval,retired,window


def result(pilot, *, opts=None, body=BODY, cmd=None):
    connection,scope,env,command,approval,retired,window=pilot
    defaults={"env":env,"approved":approval,
              "read_retirement":lambda _cur,route:retired if route==retired.route_scope else None,
              "read_window":lambda _cur,route:window if route==window.route else None}
    reader=guard.load_current(scope,**(defaults|(opts or {})))
    with connection.cursor() as cur:
        return reader(cur,cmd or command,body)


def test_exact_synthetic_authority_reads_but_never_enables_or_queues(pilot):
    assert result(pilot).outbound_since_inbound==0
    connection,scope,*_=pilot
    with connection.cursor() as cur:
        with pytest.raises(outbox.OutboxError,match="sender_disabled"):
            outbox.claim(cur,*scope.scope)
        cur.execute("SELECT count(*) AS n FROM saas_zernio_tiktok_outbox")
        assert cur.fetchone()["n"]==0


@pytest.mark.parametrize("case",[
    "no_retirement_reader","no_provider_reader","flag_missing","legacy_started","deployment",
    "retirement_stale","not_drained","not_revoked","unknown_window","limited_window","stale_window",
    "provider_new_inbound","provider_foreign_scope","foreign_generation","foreign_actor","other_route",
    "other_request","other_text","non_text","auto","quota","ambiguous_count","expired_approval",
])
def test_missing_or_changed_proof_fails_closed(pilot,case):
    _,_,env,cmd,approved,retired,window=pilot
    cases={
        "no_retirement_reader":{"opts":{"read_retirement":None}},
        "no_provider_reader":{"opts":{"read_window":None}},
        "flag_missing":{"opts":{"env":{k:v for k,v in env.items() if k!="TIKTOK_PILOT_ENABLED"}}},
        "legacy_started":{"opts":{"env":{**env,"TIKTOK_PILOT_ENABLED":"1"}}},
        "deployment":{"opts":{"env":{**env,"RAILWAY_DEPLOYMENT_ID":str(uuid4())}}},
        "retirement_stale":{"opts":{"read_retirement":lambda *_:replace(retired,checked_at=retired.checked_at-timedelta(seconds=121))}},
        "not_drained":{"opts":{"read_retirement":lambda *_:replace(retired,drained=False)}},
        "not_revoked":{"opts":{"read_retirement":lambda *_:replace(retired,revoked=False)}},
        "unknown_window":{"opts":{"read_window":lambda *_:replace(window,complete=False)}},
        "limited_window":{"opts":{"read_window":lambda *_:replace(window,direct_available=False)}},
        "stale_window":{"opts":{"read_window":lambda *_:replace(window,checked_at=window.checked_at-timedelta(seconds=31))}},
        "provider_new_inbound":{"opts":{"read_window":lambda *_:replace(window,inbound_id="new")}},
        "provider_foreign_scope":{"opts":{"read_window":lambda *_:replace(window,route=(*window.route[:4],"another"))}},
        "foreign_generation":{"cmd":replace(cmd,incarnation=str(uuid4()))},
        "foreign_actor":{"cmd":replace(cmd,actor=22)},
        "other_route":{"cmd":replace(cmd,provider_conversation="other")},
        "other_request":{"cmd":replace(cmd,request_id=str(uuid4()))},
        "other_text":{"body":{"text":"A changed message"}},
        "non_text":{"body":{"image":{"id":"example"}}},
        "auto":{"cmd":replace(cmd,agent_ref=str(uuid4()),agent_version=1)},
        "quota":{"opts":{"read_window":lambda *_:replace(window,outbound_ids=tuple(f"sent-{i}" for i in range(10)))}},
        "ambiguous_count":{"opts":{"read_window":lambda *_:replace(window,outbound_ids=("duplicate","duplicate"))}},
        "expired_approval":{"opts":{"approved":replace(approved,expires_at=datetime.now(timezone.utc))}},
    }
    assert result(pilot,**cases[case]) is None


@pytest.mark.parametrize("change",["owner_revoked","closed","not_genuine","new_inbound"])
def test_current_db_authority_rechecked(pilot,change):
    connection,scope,*_=pilot
    with connection.cursor() as cur:
        if change=="owner_revoked":
            cur.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s::uuid AND telegram_id=11",
                        (scope.tenant_id,))
        elif change=="closed":
            work.transition(cur,USER,scope,"one","close",2)
        elif change=="not_genuine":
            cur.execute("UPDATE saas_zernio_tiktok_inbox SET live_arrival=false")
        else:
            item=event(seq=2,native="new-native",external="new-external")
            future=datetime.now(timezone.utc)-timedelta(milliseconds=2)
            item["timestamp"]=item["message"]["sentAt"]=future.isoformat()
            assert deliver(cur,scope.incarnation,item)=="accepted"
    connection.commit()
    if change=="new_inbound":
        assert batch(lambda:connection,scope,direct_info=False,direct_work=False)["projected"]==1
    assert result(pilot) is None

def test_unknown_attempt_blocks_even_a_different_request_and_empty_provider(pilot):
    connection,scope,*_=pilot
    with connection.cursor() as cur:
        # Synthetic archival fixture is only for seeding one previous ledger state.
        # The fresh guard does not call this or conflate the two rollouts.
        outbox.enable_after_cutover(cur,*scope.scope,legacy_fence_receipt=uuid4(),archive_manifest_digest="a"*64,
                                   verify_legacy_fence=lambda *_:True)
        outbox.bind_verified_route(cur,*scope.scope,"one","one",identity_receipt=uuid4(),
                                   verify_identity=lambda *_:True)
        pending=outbox.enqueue(cur,*scope.scope,"one",uuid4(),11,2,authorize=lambda *_:True,text="Earlier")
        lease=outbox.claim(cur,*scope.scope)
        assert outbox.authorize_dispatch(cur,*scope.scope,pending["request_id"],lease["lease_token"],
                                         authorize=lambda *_:True)
        assert outbox.record_result(cur,*scope.scope,pending["request_id"],lease["lease_token"])=="unknown"
    connection.commit()
    assert result(pilot) is None


@pytest.mark.parametrize(("age","expected"),[
    (timedelta(hours=23,minutes=59),"available"),
    (timedelta(hours=24,minutes=1),"available"),
    (timedelta(hours=47,minutes=59),"available"),
    (timedelta(hours=48),"expired"),
])
def test_tiktok_window_does_not_reset_on_crm_reopen_or_end_at_24_hours(age,expected):
    now=datetime(2026,12,6,12,tzinfo=timezone.utc)
    inbound=now-age
    route=("tenant","source","generation","provider-account","opaque-thread")
    proof=guard.CompleteProviderWindow(route,"incoming",inbound,now,(),True,True)
    assert guard.reply_window(route,"incoming",inbound,proof,set(),now)[0]==expected


def test_tiktok_window_does_not_guess_from_incomplete_or_stale_history():
    now=datetime(2026,12,6,12,tzinfo=timezone.utc)
    inbound=now-timedelta(hours=1)
    route=("tenant","source","generation","provider-account","opaque-thread")
    proof=guard.CompleteProviderWindow(route,"incoming",inbound,now,tuple(
        f"syn-{i}" for i in range(9)),True,True)
    status=lambda proof,local:guard.reply_window(route,"incoming",inbound,proof,local,now)
    assert status(proof,{"syn-0"})==("available",9)
    assert status(proof,{"local-10"})==("quota_reached",10)
    for p in (None, replace(proof,checked_at=now-timedelta(seconds=31)),
              replace(proof,complete=False),replace(proof,route=(*route[:4],"other")),
              replace(proof,outbound_ids=("syn-0","syn-0"))):
        assert status(p,set())==("unknown",None)
    assert status(proof,None)==("unknown",None)
    assert status(replace(proof,direct_available=False),set())==("unavailable",None)
    assert guard.reply_window(route,"new-inbound",now,proof,set(),now)==("unknown",None)
    new=replace(proof,inbound_id="new-inbound",inbound_at=now,outbound_ids=())
    assert guard.reply_window(route,"new-inbound",now,new,set(),now)==("available",0)


def test_rostered_manual_claim_required_in_staff_permit(pilot, monkeypatch):
    from test_tenant_zernio_staff_access import _auth, _save_scopes
    from tenant_scoped_access_schema import migrate_scoped_access_schema
    from tenant_tiktok_source import policy_key, save_external_source_members
    from tenant_zernio_staff_access import principal, apply_work

    connection, scope, env, command, approval, retired, window = pilot
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED", "1")
    with connection.cursor() as cur:
        migrate_scoped_access_schema(cur)
        cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions)
                       VALUES(%s::uuid,31,'operator','[]'::jsonb),(%s::uuid,32,'operator','[]'::jsonb)""",
                    (scope.tenant_id, scope.tenant_id))
        _save_scopes(cur, {31:{"view":"self","update":"self"},32:{"view":"all","update":"all"}})
        save_external_source_members(cur,scope.tenant_id,11,policy_key(scope.source_id),[31,32],0)
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='waiting',operator_id=NULL,revision=3
                       WHERE conversation_id='one' AND tenant_id=%s::uuid""",(scope.tenant_id,))
        staff=principal(cur,_auth(31),scope.source_id,scope.account_id,scope.incarnation,receiver=scope)
        assert apply_work(cur,staff,"one",expected_revision=staff.revision("one"),action="accept",
                          expected_work_revision=3)["work"]["revision"]==4
    connection.commit()
    enabled={**env,"ZERNIO_TIKTOK_STAFF_SEND_PILOT":"1","ZERNIO_TIKTOK_STAFF_WORK_ENABLED":"1",
             "ZERNIO_TIKTOK_STAFF_READ_ENABLED":"1"}
    cmd=replace(command,actor=31,work_revision=4)
    allowed=replace(approval,actor=31,work_revision=4,actor_scope="staff")
    assert result(pilot,opts={"approved":allowed},cmd=cmd) is None
    assert result(pilot,opts={"approved":allowed,"env":enabled},cmd=cmd).may_reply is True
    assert result(pilot,opts={"approved":replace(allowed,actor=32),"env":enabled},cmd=replace(cmd,actor=32)) is None
    assert result(pilot,opts={"approved":replace(allowed,work_revision=3),"env":enabled},
                  cmd=replace(cmd,work_revision=3)) is None
    with connection.cursor() as cur:
        save_external_source_members(cur,scope.tenant_id,11,policy_key(scope.source_id),[32],1)
    connection.commit()
    assert result(pilot,opts={"approved":allowed,"env":enabled},cmd=cmd) is None


def test_direct_uses_only_its_own_credential_on_exact_active_binding(pilot):
    import asyncio
    import json
    from test_tenant_zernio_client import Response, Session
    from tenant_zernio_client import ProtocolError

    _, scope, env, *_ = pilot
    other = {**env,"ZERNIO_API_KEY":"fixture-general-key-not-for-direct",
             "ZERNIO_TIKTOK_COMMENT_READ_API_KEY":"fixture-comments-key-not-for-direct"}
    assert guard.direct_client(Session(), scope, env=other) is None
    enabled = {**other,"ZERNIO_TIKTOK_DIRECT_API_KEY":"fixture-dedicated-key-for-direct"}
    assert guard.direct_client(Session(), replace(scope,account_id="wrong"),env=enabled) is None
    def result(account):
        return Response(body=json.dumps({"data":{"id":"one","accountId":account,
                           "platform":"tiktok","participantId":"synthetic-person"}}).encode())
    session = Session(result(scope.account_id))
    client = guard.direct_client(session,scope,env=enabled)
    assert session.calls == []
    assert asyncio.run(client.get_conversation("one"))["participantId"] == "synthetic-person"
    (method,url), kwargs = session.calls[0]
    assert method == "GET" and url.endswith("/inbox/conversations/one")
    assert kwargs["params"] == {"accountId":scope.account_id}
    assert kwargs["headers"]["Authorization"] == "Bearer fixture-dedicated-key-for-direct"
    foreign = guard.direct_client(Session(result("wrong")), scope, env=enabled)
    with pytest.raises(ProtocolError, match="conversation_identity_mismatch"):
        asyncio.run(foreign.get_conversation("one"))
