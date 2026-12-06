"""The store writes only synthetic history to an isolated PostgreSQL engine."""
import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_zernio_comment_read import TikTokCommentReader
import tenant_zernio_comment_recovery_store as recovery
import tenant_zernio_inbox as inbox
import tenant_zernio_projection as projection
from tenant_zernio_webhook import Receiver
from test_tenant_support_inbox import database, db
from test_tenant_zernio_comment_read import ACCOUNT, Fixture, VIDEO, branch_page, entry, post, post_page
from test_tenant_zernio_projection import A, CA

OWNER = {"tenant_id":A,"telegram_id":11,"role":"owner","active":True,"tenant_status":"active"}
STAFF = {**OWNER,"role":"employee","telegram_id":12}
ROOT = "a-root"


@pytest.fixture
def bound(db):
    with db.cursor() as cur:
        inbox.migrate(cur)
        projection.migrate(cur)
        generation=inbox.prepare_binding(cur,A,CA,ACCOUNT)
        inbox.set_active(cur,A,CA,generation,active=True)
        recovery.migrate(cur)
    db.commit()
    def profile(_cur,t,person,**_):
        return {(A,11):OWNER,(A,12):STAFF}.get((t,person))
    with patch("tenant_scoped_access_store.read_access_profile",side_effect=profile):
        yield db,Receiver("a"*64,b"synthetic",A,CA,generation,ACCOUNT)


def load(db,scope,profile=OWNER,**fields):
    with db,db.cursor() as cur:
        return recovery.load(cur,profile,scope,collection="external",**fields)


def apply(db,scope,checked,profile=OWNER):
    with db,db.cursor() as cur:
        return recovery.apply(cur,profile,scope,checked)


def fetch(db,plan,response):
    assert not db.transaction
    client=Fixture(response,account=ACCOUNT)
    reader=TikTokCommentReader(client,account_id=ACCOUNT,source_context=plan.source_context)
    return asyncio.run(recovery.read_page(reader,plan))


def count(db,table):
    with db,db.cursor() as cur:
        cur.execute(f"SELECT count(*) AS n FROM {table}")
        return cur.fetchone()["n"]


def test_crash_rolls_back_observations_and_checkpoint_idempotently(bound):
    db,scope=bound
    plan=load(db,scope)
    reply=post_page(1,post(account=ACCOUNT),more=True)
    checked=fetch(db,plan,reply)
    # Simulate process loss before commit, even after the INSERT returned.
    with pytest.raises(RuntimeError),db,db.cursor() as cur:
        assert recovery.apply(cur,OWNER,scope,checked)=="applied"
        raise RuntimeError("simulated crash")
    assert count(db,recovery.TABLE)==0
    assert load(db,scope)==plan
    assert apply(db,scope,checked)=="applied"
    assert apply(db,scope,checked)=="replayed"
    next_plan=load(db,scope)
    assert next_plan.page==2 and next_plan.checkpoint.page==2
    changed=fetch(db,plan,post_page(1,post(video="999",account=ACCOUNT),more=True))
    with pytest.raises(TenantLinearError,match="comment_recovery_page_conflict"):
        apply(db,scope,changed)
    # Resume from fresh DB load, first page replay still cannot regress state.
    last=fetch(db,next_plan,post_page(2,more=False))
    assert apply(db,scope,last)=="applied"
    assert apply(db,scope,checked)=="replayed"
    assert load(db,scope) is None
    assert count(db,recovery.TABLE)==2
    assert count(db,"saas_zernio_tiktok_inbox")==0


def test_exact_read_only_post_and_parent_links_and_no_signed_observations(bound):
    db,scope=bound
    with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
        load(db,scope,video=VIDEO)
    apply(db,scope,fetch(db,load(db,scope),post_page(1,post(account=ACCOUNT),more=False)))
    with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
        load(db,scope,video=VIDEO,parent=ROOT)
    roots=load(db,scope,video=VIDEO)
    checked=fetch(db,roots,branch_page(entry(ROOT),accountId=ACCOUNT))
    assert apply(db,scope,checked)=="applied"
    branch=load(db,scope,video=VIDEO,parent=ROOT)
    assert branch.parent==ROOT
    apply(db,scope,fetch(db,branch,branch_page(entry("reply"),accountId=ACCOUNT,commentId=ROOT)))
    assert count(db,recovery.TABLE)==3
    with db,db.cursor() as cur:
        cur.execute(f"SELECT observations FROM {recovery.TABLE} WHERE parent_key=%s",(ROOT,))
        assert cur.fetchone()["observations"][0]["comment_id"]=="reply"
        assert recovery.load(cur,OWNER,scope,collection="zernio").page==1
        with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
            recovery.load(cur,OWNER,scope,collection="zernio",video=VIDEO)
    for signed in ("saas_zernio_tiktok_inbox","saas_zernio_tiktok_posts","saas_zernio_tiktok_comments"):
        assert count(db,signed)==0


def test_rotation_during_provider_io_rejects_old_page_and_observations(bound):
    db,old=bound
    plan=load(db,old)
    checked=fetch(db,plan,post_page(1,post(account=ACCOUNT),more=True))
    apply(db,old,checked)
    next_plan=load(db,old)
    inflight=fetch(db,next_plan,post_page(2,more=False))
    with db,db.cursor() as cur:
        epoch=inbox.prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=old.incarnation)
        inbox.set_active(cur,A,CA,epoch,active=True)
    new=replace(old,incarnation=epoch)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        apply(db,old,inflight)
    with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
        apply(db,new,inflight)
    with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
        load(db,new,video=VIDEO)
    assert count(db,recovery.TABLE)==1
    start=load(db,new)
    assert start.page==1 and start.checkpoint is None and start.source_context!=plan.source_context
    assert apply(db,new,fetch(db,start,post_page(1,post(account=ACCOUNT),more=False)))=="applied"
    assert count(db,recovery.TABLE)==2


def test_current_db_role_is_required_on_both_load_and_apply(bound):
    db,scope=bound
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        load(db,scope,profile={**STAFF,"role":"owner"})
    plan=load(db,scope)
    checked=fetch(db,plan,post_page(1,post(account=ACCOUNT),more=False))
    with patch("tenant_scoped_access_store.read_access_profile",return_value={**OWNER,"active":False}):
        with pytest.raises(TenantLinearError,match="dialog_unavailable"):
            apply(db,scope,checked)
    assert count(db,recovery.TABLE)==0
    with db,db.cursor() as cur:
        cur.execute("CREATE ROLE synthetic_history_reader")
        cur.execute("SELECT has_table_privilege('synthetic_history_reader',%s,'SELECT') AS can_read", (recovery.TABLE,))
        assert cur.fetchone()["can_read"] is False


def test_reader_binding_checked_before_get_and_invalid_continuation_not_saved(bound):
    db,scope=bound
    plan=load(db,scope)
    fixture_client=Fixture(account=ACCOUNT)
    wrong=TikTokCommentReader(fixture_client,account_id=ACCOUNT,source_context="different")
    with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
        asyncio.run(recovery.read_page(wrong,plan))
    assert not fixture_client.calls
    checked=fetch(db,plan,post_page(1,post(account=ACCOUNT),more=True))
    forged=replace(checked,result=replace(checked.result,next_checkpoint=replace(
               checked.result.next_checkpoint,source_context="different")))
    with pytest.raises(TenantLinearError,match="comment_recovery_unavailable"):
        apply(db,scope,forged)
    assert count(db,recovery.TABLE)==0
