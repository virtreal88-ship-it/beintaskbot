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
