"""Fresh pilot reads and DB writes exercised only with mocks/disposable PostgreSQL."""
import asyncio
import hashlib
import hmac
import json

import pytest

from test_tenant_support_inbox import database, db
from test_tenant_zernio_projection import A, B, CA, CB, SECRET, event
from tenant_zernio_client import verify_webhook
import tenant_zernio_pilot_provision as provision

ACCOUNT="a1"*12


def env(pilot,epoch=None):
    cfg={"ZERNIO_TIKTOK_TENANT_ID":pilot.tenant,"ZERNIO_TIKTOK_SOURCE_ID":pilot.source,
          "ZERNIO_TIKTOK_ACCOUNT_ID":pilot.account,"TIKTOK_PILOT_TENANT_ID":pilot.tenant,
          "TIKTOK_PILOT_ACCOUNT_ID":pilot.source,"TIKTOK_PILOT_ENABLED":"0"}
    if epoch is not None:
        cfg.update(ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID="a"*64,ZERNIO_TIKTOK_WEBHOOK_SECRET="b"*64,
                   ZERNIO_TIKTOK_INCARNATION=epoch,ZERNIO_TIKTOK_WEBHOOK_ENABLED="1",
                   ZERNIO_TIKTOK_PROJECTION_ENABLED="1",ZERNIO_TIKTOK_COMMENTS_READ_ENABLED="1")
    return cfg


def test_provider_verification_exact_read_only_and_fail_closed():
    pilot=provision.Pilot(A,CA,ACCOUNT,11)

    class Exact:
        calls=[]
        info={"_id":ACCOUNT,"username":"beinclo","platform":"tiktok","isActive":True}
        health={"accountId":ACCOUNT,"username":"@beinclo","platform":"tiktok","status":"healthy",
                "tokenStatus":{"valid":True,"needsRefresh":False}}
        extras={}
        async def _request(self,method,path,**kw):
            self.calls.append((method,path,kw))
            if path=="/accounts":
                return {"accounts":[self.info],**self.extras}
            return self.health

    valid=Exact()
    assert asyncio.run(provision.verify_provider(pilot,valid))
    assert valid.calls==[
        ("GET","/accounts",{"params":{"platform":"tiktok","status":"connected","search":ACCOUNT,"limit":2}}),
        ("GET",f"/accounts/{ACCOUNT}/health",{})]
    for bad in ({"username":"beinclo-test"},{"_id":"b2"*12},{"isActive":"true"},{"needsReconnection":True}):
        mock=Exact()
        mock.info={**mock.info,**bad}
        with pytest.raises(provision.ProvisionError,match="provider_account_unverified"):
            asyncio.run(provision.verify_provider(pilot,mock))
    for bad in ({"status":"warning"},{"tokenStatus":{"valid":False}},{"accountId":"b2"*12}):
        mock=Exact()
        mock.health={**mock.health,**bad}
        with pytest.raises(provision.ProvisionError,match="provider_health_unverified"):
            asyncio.run(provision.verify_provider(pilot,mock))


def test_offline_plan_and_mismatched_runtime_refuse_write(monkeypatch,capsys):
    pilot=provision.Pilot(A,CA,ACCOUNT,11)
    argv=["--tenant",A,"--source",CA,"--account",ACCOUNT,"--owner","11"]
    async def not_called(*_):
        raise AssertionError("unexpected HTTP")
    monkeypatch.setattr(provision,"live_provider_check",not_called)
    assert provision.main(["plan",*argv])==0
    assert provision.main(["stage",*argv])==1
    assert "offline" in capsys.readouterr().out
    for extra, reason in (({"TIKTOK_PILOT_ENABLED":"1"},"legacy_sender_not_fenced"),
                          ({"TIKTOK_PILOT_ACCOUNT_ID":CB},"known_crm_source_mismatch"),
                          ({"ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1"},"stage_requires_dark_flags"),
                          ({"ZERNIO_TIKTOK_OUTBOX_ENABLED":"1"},"sending_not_allowed"),
                          ({"ZERNIO_TIKTOK_SOURCE_ID":CB},"deployment_scope_mismatch")):
        with pytest.raises(provision.ProvisionError,match=reason):
            provision.validate_environment(pilot,{**env(pilot),**extra},stage="stage")


def test_staging_generates_stable_epoch_activation_needs_exact_signed_arrival(db,tmp_path):
    pilot=provision.Pilot(A,CA,ACCOUNT,11)
    conn=lambda:db
    with pytest.raises(provision.ProvisionError,match="provider_account_unverified"):
        provision.stage_binding(conn,pilot,confirmed=False)
    with pytest.raises(provision.ProvisionError,match="crm_owner_unverified"):
        provision.stage_binding(conn, provision.Pilot(A,CA,ACCOUNT,22),confirmed=True)
    ep=provision.stage_binding(conn,pilot,confirmed=True)
    assert provision.uuid_value(ep)==ep
    assert provision.stage_binding(conn,pilot,confirmed=True)==ep
    cfg=env(pilot,ep)
    with pytest.raises(provision.ProvisionError,match="read_only_rollout_unverified"):
        provision.activate_binding(conn,pilot,ep,{**cfg,"ZERNIO_TIKTOK_INCARNATION":B},confirmed=True)
    with pytest.raises(provision.ProvisionError,match="signed_inbound_not_observed"):
        provision.activate_binding(conn,pilot,ep,cfg,confirmed=True)
    out=tmp_path/"receipt.json"
    tmp_path.chmod(0o700)
    provision.write_receipt(out,pilot,ep)
    assert provision.read_receipt(out,pilot)==ep
    assert out.stat().st_mode&0o777==0o600
    with pytest.raises(FileExistsError):
        provision.write_receipt(out,pilot,ep)
    with pytest.raises(provision.ProvisionError,match="receipt_scope_mismatch"):
        provision.read_receipt(out,provision.Pilot(B,CB,ACCOUNT,22))

    value=event("comment.received")
    value["account"]["accountId"]=ACCOUNT
    raw=json.dumps(value).encode()
    signature=hmac.new(SECRET,raw,hashlib.sha256).hexdigest()

    def verify(body,sig):
        observed=verify_webhook(body,secret=SECRET,signature=sig,
            header_id=value["id"],header_event=value["event"],account_id=ACCOUNT)
        return provision.inbox.Delivery(observed.event_id,observed.account_id,"tiktok",observed.kind)

    with db.cursor() as cur:
        assert provision.inbox.receive(cur,A,CA,ep,raw,signature,verify=verify)=="accepted"
        cur.execute("SELECT to_regclass('saas_zernio_tiktok_outbox')::text AS sender")
        assert cur.fetchone()["sender"] is None
    db.commit()
    assert provision.activate_binding(conn,pilot,ep,cfg,confirmed=True)=="active"
    assert provision.activate_binding(conn,pilot,ep,cfg,confirmed=True)=="already_active"
    with pytest.raises(provision.ProvisionError,match="fresh_binding_conflict"):
        provision.stage_binding(conn,pilot,confirmed=True)
    with db.cursor() as cur:
        cur.execute("SELECT count(*) AS count FROM saas_zernio_tiktok_bindings")
        assert cur.fetchone()["count"]==1
