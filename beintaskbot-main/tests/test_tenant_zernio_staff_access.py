"""Run against the disposable repository PostgreSQL fixture, never production."""
import json
from dataclasses import replace
from uuid import UUID

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_scoped_access_schema import migrate_scoped_access_schema
from tenant_tiktok_source import policy_key, save_external_source_members
from tenant_zernio_direct_work import migrate as migrate_work, observe
from tenant_zernio_inbox import prepare_binding, set_active
from tenant_zernio_staff_access import principal, route_work
from tenant_zernio_webhook import Receiver
from test_tenant_support_inbox import database, db
from test_tenant_zernio_projection import A, B, CA, CB, ACCOUNT, consume, deliver, event, fixture


def _auth(actor, tenant=A, **untrusted):
    return {"tenant_id": tenant, "telegram_id": actor, **untrusted}


def _save_scopes(cur, mapping):
    values = {str(actor): {"access_scopes": {"dialogs": policy}} for actor, policy in mapping.items()}
    cur.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
        VALUES(%s::uuid,'members',%s::jsonb,11)
        ON CONFLICT (tenant_id,policy_key) DO UPDATE SET value=EXCLUDED.value""",(A,json.dumps(values)))


def _actor(cur, receiver, actor, **extras):
    return principal(cur, _auth(actor, **extras), CA, ACCOUNT, receiver.incarnation, receiver=receiver)


def _work(cur, subject, thread, action=None, **route):
    return route_work(cur, subject, thread, action=action,
                      expected_revision=route.get("revision", subject.revision(thread)),
                      expected_work_revision=route.get("work_revision", 2 if action == "close" else 1))


def _deny(call):
    with pytest.raises(TenantLinearError, match="dialog_unavailable") as error:
        call()
    assert error.value.status == 404


@pytest.fixture
def setup(db, monkeypatch):
    monkeypatch.setenv("TENANT_SCOPED_ACCESS_ENABLED", "1")
    monkeypatch.delenv("TIKTOK_PILOT_ENABLED", raising=False)
    sales, tech = (str(UUID(int=i)) for i in (12101, 12102))
    with db.cursor() as cur:
        migrate_scoped_access_schema(cur)
        epoch = fixture(cur)
        migrate_work(cur)
        set_active(cur, A, CA, epoch, active=True)
        cur.execute("UPDATE saas_zernio_tiktok_bindings SET activated_at=now()-interval '10 seconds'")
        for dep, name in [(sales, "Sales"), (tech, "Technical")]:
            cur.execute("INSERT INTO saas_tenant_departments(tenant_id,id,name) VALUES(%s::uuid,%s::uuid,%s)",(A,dep,name))
        for who, role, dep in [(31,"operator",sales),(32,"operator",sales),(33,"operator",tech),
                               (34,"admin",sales),(35,"operator",sales),(36,"operator",sales),(37,"operator",None)]:
            cur.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,department_id,permissions)
                VALUES(%s::uuid,%s,%s,%s::uuid,'[]'::jsonb)""",(A,who,role,dep))
        _save_scopes(cur, {31:{"view":"self","update":"self"},32:{"view":"department","update":"department"},
            33:{"view":"department","update":"department"},34:{"view":"all","update":"all"},
            36:{"view":"self","update":"none"},37:{"view":"department","update":"department"}})
        save_external_source_members(cur, A, 11, policy_key(CA), [31,32,33,34,35,36,37], 0)
        for seq, name in enumerate(("new","assigned","closed","historical"),1):
            assert deliver(cur,epoch,event(seq=seq,thread=name,native=f"native-{seq}",external=f"outside-{seq}"))=="accepted"
        assert len(consume(cur,epoch)) == 4
        receiver = Receiver("a"*64,b"b"*64,A,CA,epoch,ACCOUNT)
        for seq, name in enumerate(("new","assigned","closed"),1):
            assert observe(cur,receiver,name,f"native-{seq}")["state"]=="waiting"
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='accepted',operator_id=31,revision=2
            WHERE conversation_id='assigned'""")
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET state='closed',operator_id=31,
            ended_at=now(),revision=3 WHERE conversation_id='closed'""")
    db.commit()
    return db, receiver, tech


def test_scoped_queue_and_accepted_claim(setup):
    db, receiver, _ = setup
    with db.cursor() as cur:
        me, colleague, another, admin, read_only = [_actor(cur, receiver, i) for i in (31,32,33,34,36)]
        for subject in (me,colleague,another,admin,read_only):
            assert _work(cur,subject,"new")["state"]=="waiting"
            _deny(lambda:_work(cur,subject,"historical"))
        assert _work(cur, me, "new", "accept")["state"]=="waiting"
        _deny(lambda:_work(cur,read_only,"new","accept"))
        for thread in ("assigned","closed"):
            for subject in (me,colleague,admin):
                assert _work(cur,subject,thread)["operator_id"]==31
            for subject in (another,read_only):
                _deny(lambda:_work(cur,subject,thread))
            for subject in (colleague,admin):
                _deny(lambda:_work(cur,subject,thread,"close"))
        assert _work(cur,me,"assigned","close")["revision"]==2
        with pytest.raises(TenantLinearError, match="work_revision_changed") as stale:
            _work(cur,me,"assigned","close",work_revision=1)
        assert stale.value.status==409
        _deny(lambda:_work(cur,me,"closed","close"))
        _deny(lambda:_work(cur,me,"assigned","send"))
        _deny(lambda:_work(cur,me,"assigned","close",revision=me.revision("new")))


def test_same_account_source_tenant_and_generation(setup):
    db, receiver, _ = setup
    with db.cursor() as cur:
        for user, source, account, epoch in (
            (_auth(22,B),CA,ACCOUNT,receiver.incarnation),
            (_auth(31),CB,ACCOUNT,receiver.incarnation),
            (_auth(31),CA,"wrong-account",receiver.incarnation),
            (_auth(31),CA,ACCOUNT,A),
            (_auth(True),CA,ACCOUNT,receiver.incarnation),
        ):
            _deny(lambda:principal(cur,user,source,account,epoch,receiver=receiver))
        next_epoch=prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=receiver.incarnation)
        set_active(cur,A,CA,next_epoch,active=True)
        _deny(lambda:_actor(cur,receiver,31))
        next_subject=_actor(cur,replace(receiver,incarnation=next_epoch),31)
        _deny(lambda:_work(cur,next_subject,"assigned"))
        _deny(lambda:_work(cur,next_subject,"new","accept"))


def test_owner_compatibility_no_grants_from_session_and_revocation(setup):
    db, receiver, tech = setup
    with db.cursor() as cur:
        owner=_actor(cur,receiver,11,role="operator")
        assert owner.owner and _work(cur,owner,"historical") is None
        assert _work(cur,owner,"assigned")["state"]=="accepted"
        _deny(lambda:_work(cur,owner,"assigned","close"))
        _deny(lambda:_actor(cur,receiver,35,role="owner",permissions=["dialogs"]))
        _deny(lambda:_actor(cur,receiver,37))
        cur.execute("UPDATE saas_tenant_members SET department_id=%s::uuid WHERE tenant_id=%s::uuid AND telegram_id=31",(tech,A))
        _deny(lambda:_work(cur,_actor(cur,receiver,32),"assigned"))
        assert _work(cur,_actor(cur,receiver,33),"assigned")["state"]=="accepted"
        keep=[32,33,34,35,36,37]
        save_external_source_members(cur, A, 11, policy_key(CA), keep, 1)
        _deny(lambda:_actor(cur,receiver,31))
        _deny(lambda:_work(cur,_actor(cur,receiver,33),"assigned"))
        cur.execute("UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s::uuid AND telegram_id=34",(A,))
        _deny(lambda:_actor(cur,receiver,34))


def test_replaced_claim_and_permission_revocation(setup):
    db, receiver, _ = setup
    with db.cursor() as cur:
        cur.execute("""UPDATE saas_zernio_tiktok_direct_work SET operator_id=36,revision=3
            WHERE conversation_id='assigned'""")
        prior, current = [_actor(cur, receiver, actor) for actor in (31, 36)]
        _deny(lambda:_work(cur,prior,"assigned"))
        _deny(lambda:_work(cur,prior,"assigned","close",work_revision=3))
        assert _work(cur,current,"assigned")["operator_id"]==36
        _deny(lambda:_work(cur,current,"assigned","close",work_revision=3))
        _save_scopes(cur,{36:{"view":"self","update":"self"}})
        assert _work(cur,_actor(cur,receiver,36),"assigned","close",work_revision=3)["revision"]==3
        _save_scopes(cur,{36:{"view":"none","update":"all"}})
        _deny(lambda:_actor(cur,receiver,36))
