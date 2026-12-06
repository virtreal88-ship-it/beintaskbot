from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from test_tenant_support_inbox import database,db
from test_tenant_zernio_projection import A,B,CA,ACCOUNT,fixture
from test_tenant_zernio_comments import observe
from tenant_linear_policy import TenantLinearError
import tenant_zernio_comments as facade
import tenant_zernio_inbox as inbox
from tenant_zernio_webhook import Receiver
import tenant_zernio_public_reply as queue

OWNER = {"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
STAFF = {**OWNER,"telegram_id":12,"role":"employee"}
ALLOW = lambda *_:True


@pytest.fixture
def fresh(db):
    with db.cursor() as c:
        generation=fixture(c)
        inbox.set_active(c,A,CA,generation,active=True)
        observe(c,generation,1,"video-a",own=False)
        observe(c,generation,2,"video-b",own=None)
        observe(c,generation,3,"video-b",own=True)
        observe(c,generation,4,"video-b",own=False,ad=True)
        queue.migrate(c)
    db.commit()
    def current(c,t,who,**kw):
        return {(A,11):OWNER,(A,12):STAFF}.get((t,who))
    with patch("tenant_scoped_access_store.read_access_profile",side_effect=current):
        yield db,Receiver("a"*64,b"secret",A,CA,generation,ACCOUNT)


def command(scope,post="video-a",comment="comment-1"):
    k=(A,CA,ACCOUNT)
    return {"request_id":str(uuid4()),"post":post,"comment":comment,"text":"Own public reply",
            "expected_revision":facade._revision(k,scope.incarnation,"comment",post,comment)}


def test_config_off_exact_fence_and_no_legacy_dependency():
    env={"ZERNIO_TIKTOK_WEBHOOK_ENABLED":"1","ZERNIO_TIKTOK_WEBHOOK_RECEIVER_ID":"ab"*32,
         "ZERNIO_TIKTOK_WEBHOOK_SECRET":"s"*40,"ZERNIO_TIKTOK_TENANT_ID":A,
         "ZERNIO_TIKTOK_SOURCE_ID":CA,"ZERNIO_TIKTOK_ACCOUNT_ID":ACCOUNT,
         "ZERNIO_TIKTOK_INCARNATION":str(uuid4())}
    assert queue.runtime(env) is None
    env[queue.ENABLED]="1"
    assert queue.runtime(env).scope[:2]==(A,CA)
    env.update(TIKTOK_PILOT_ENABLED="1",TIKTOK_PILOT_TENANT_ID=A)
    assert queue.runtime(env) is None
    env["TIKTOK_PILOT_TENANT_ID"]=B
    assert queue.runtime(env).scope[:2]==(A,CA)


def test_confirmed_replays_once_and_reuse_changed_body_rejects(fresh):
    db,scope=fresh
    cmd=command(scope)
    verifier=lambda c,p,t,s,a,i,v,k,author,e: (
        (p,t,s,a,i,v,k,author,e)==(OWNER,A,CA,ACCOUNT,scope.incarnation,"video-a","comment-1","native-author","e1"))
    with db.cursor() as c:
        assert queue.enqueue(c,scope,OWNER,**cmd,capability=verifier)=="queued"
        assert queue.enqueue(c,scope,OWNER,**cmd,capability=verifier)=="queued"
        with pytest.raises(TenantLinearError,match="public_reply_request_conflict"):
            queue.enqueue(c,scope,OWNER,**{**cmd,"text":"Changed"},capability=verifier)
    db.commit()
    permit=queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=verifier)
    assert permit and permit.idempotency_key==queue._key((A,CA,ACCOUNT),cmd["request_id"])
    assert queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=verifier) is None
    proof=queue.ReplyProof(ACCOUNT,"video-a","comment-1","external-reply")
    with db.cursor() as c:
        assert queue.settle(c,scope,permit,proof)=="confirmed"
        assert queue.settle(c,scope,permit,proof) is None
        assert queue.enqueue(c,scope,OWNER,**cmd,capability=verifier)=="confirmed"
    db.commit()
    assert queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=verifier) is None


def test_revocation_and_stale_binding_prevent_final_permit(fresh):
    db,scope=fresh
    cmd=command(scope)
    with db.cursor() as c:
        assert queue.enqueue(c,scope,OWNER,**cmd,capability=ALLOW)=="queued"
    db.commit()
    with patch("tenant_scoped_access_store.read_access_profile",return_value={**OWNER,"active":False}), \
         pytest.raises(TenantLinearError,match="dialog_unavailable"):
        queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=ALLOW)
    with pytest.raises(TenantLinearError,match="public_reply_capability_unverified"):
        queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=lambda *_:False)
    assert queue.authorize_and_submit(lambda:db,replace(scope,incarnation=str(uuid4())),cmd["request_id"],capability=ALLOW) is None
    with db.cursor() as c:
        inbox.set_active(c,A,CA,scope.incarnation,active=False)
    db.commit()
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=ALLOW)


def test_unknown_and_unsettled_never_repeat_even_with_new_id(fresh):
    db,scope=fresh
    cmd=command(scope)
    with db.cursor() as c:
        queue.enqueue(c,scope,OWNER,**cmd,capability=ALLOW)
    db.commit()
    permit=queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=ALLOW)
    assert permit is not None
    with db.cursor() as c:
        with pytest.raises(TenantLinearError,match="public_reply_already_in_progress"):
            queue.enqueue(c,scope,OWNER,**command(scope),capability=ALLOW)
        foreign=queue.ReplyProof("other","video-a","comment-1","reply")
        assert queue.settle(c,scope,permit,foreign)=="unknown"
        with pytest.raises(TenantLinearError,match="public_reply_already_in_progress"):
            queue.enqueue(c,scope,OWNER,**command(scope),capability=ALLOW)
    db.commit()
    assert queue.authorize_and_submit(lambda:db,scope,cmd["request_id"],capability=ALLOW) is None


def test_fail_closed_for_own_unknown_ads_cross_post_and_forged_member(fresh):
    db,scope=fresh
    with db.cursor() as c:
        for post,comment in (("video-b","comment-1"),("video-b","comment-2"),
                             ("video-b","comment-3"),("video-b","comment-4")):
            with pytest.raises(TenantLinearError,match="public_reply_target_unverified"):
                queue.enqueue(c,scope,OWNER,**command(scope,post,comment),capability=ALLOW)
        for wrong in (STAFF,{**OWNER,"tenant_id":B}):
            with pytest.raises(TenantLinearError,match="dialog_unavailable"):
                queue.enqueue(c,scope,wrong,**command(scope),capability=ALLOW)
        with pytest.raises(TenantLinearError,match="public_reply_unavailable"):
            queue.enqueue(c,None,OWNER,**command(scope),capability=ALLOW)
