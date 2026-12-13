"""Owner recovery presentation on a disposable PostgreSQL engine."""
from dataclasses import replace
from hashlib import sha256
import hmac
import json
from unittest.mock import patch

import pytest

from tenant_linear_policy import TenantLinearError
from tenant_zernio_client import verify_webhook
import tenant_zernio_comment_recovery_store as store
import tenant_zernio_comment_recovery_view as view
import tenant_zernio_comments as signed_view
import tenant_zernio_inbox as inbox
import tenant_zernio_projection as projection
from test_tenant_support_inbox import database,db
from test_tenant_zernio_comment_read import ACCOUNT,VIDEO,post,post_page,branch_page,entry
from test_tenant_zernio_comment_recovery_store import A,CA,OWNER,STAFF,bound,apply,fetch,count
from test_tenant_zernio_projection import SECRET,event

OTHER_VIDEO="7490000000000000019"


def read(db,scope,video=None,profile=OWNER,**options):
    with db,db.cursor() as cur:
        reader=view.posts if video is None else view.comments
        if video is not None:
            options["post"]=video
        options.setdefault("allow_history",True)
        return reader(cur,profile,scope.source_id,scope.account_id,scope.incarnation,fresh_scope=scope,**options)


def plan(db,scope,collection,**fields):
    with db,db.cursor() as cur:
        return store.load(cur,OWNER,scope,collection=collection,**fields)


def discover(db,scope,collection,*videos):
    rows=[post(account=ACCOUNT,video=value) for value in videos]
    data=post_page(1,*rows,more=False) if collection=="external" else {"posts":rows,"pagination":{"nextCursor":None}}
    apply(db,scope,fetch(db,plan(db,scope,collection),data))


def roots(db,scope,collection,*rows,cursor=None,video=VIDEO):
    data=branch_page(*rows,cursor=cursor,accountId=ACCOUNT,postId=video)
    apply(db,scope,fetch(db,plan(db,scope,collection,video=video),data))


def signed(db,scope,video,comment,*,parent=None,seq=1):
    value=event("comment.received",seq=seq,native=comment,own=False)
    value["account"]["accountId"]=ACCOUNT
    value["post"]["platformPostId"]=video
    value["comment"].update(text="signed body",platformPostId=video,
                       isReply=parent is not None,parentCommentId=parent)
    raw=json.dumps(value).encode()
    sig=hmac.new(SECRET,raw,sha256).hexdigest()
    def verify(msg,signature):
        proof=verify_webhook(msg,secret=SECRET,signature=signature,header_id=value["id"],
                             header_event=value["event"],account_id=ACCOUNT)
        return inbox.Delivery(proof.event_id,proof.account_id,"tiktok",proof.kind)
    with db,db.cursor() as cur:
        assert inbox.receive(cur,A,CA,scope.incarnation,raw,sig,verify=verify)=="accepted"
        [job]=inbox.claim(cur,A,CA,scope.incarnation)
        projection.project_lease(cur,A,CA,scope.incarnation,job["event_id"],job["lease_token"])


def test_owner_opt_in_posts_deduplicate_and_keep_backward_keysets(bound):
    db,scope=bound
    assert not view.enabled({}) and view.enabled({view.FLAG:"1"})
    discover(db,scope,"external",VIDEO,OTHER_VIDEO)
    discover(db,scope,"zernio",VIDEO)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        read(db,scope,allow_history=False)
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        read(db,scope,profile={**STAFF,"role":"owner"})
    first=read(db,scope,limit=1)
    second=read(db,scope,before=first["next_before"],limit=1)
    assert {first["posts"][0]["video"],second["posts"][0]["video"]}=={VIDEO,OTHER_VIDEO}
    assert not second["next_before"] and not first["sync_complete"] and second["read_only"]
    assert first["posts"][0]["historical_only"] and second["posts"][0]["historical_only"]
    signed(db,scope,VIDEO,"signed")
    after=read(db,scope)
    assert len(after["posts"])==2
    assert not next(row for row in after["posts"] if row["video"]==VIDEO)["historical_only"]


def test_signed_overlap_wins_and_historical_rows_are_not_moderation_proof(bound):
    db,scope=bound
    discover(db,scope,"external",VIDEO)
    discover(db,scope,"zernio",VIDEO)
    roots(db,scope,"external",entry("overlap",message="older body"),entry("history-only",message="local-only"))
    roots(db,scope,"zernio",entry("overlap",message="other snapshot"))
    signed(db,scope,VIDEO,"overlap")
    local_post=read(db,scope)["posts"][0]
    first=read(db,scope,VIDEO,limit=1,expected_revision=local_post["source_revision"])
    second=read(db,scope,VIDEO,limit=1,after=first["next_after"],expected_revision=local_post["source_revision"])
    rows={row["comment"]:row for row in first["comments"]+second["comments"]}
    assert rows["overlap"]["text"]=="signed body" and rows["overlap"]["own"] is False
    assert set(rows)=={"history-only","overlap"}
    assert rows["history-only"]["text"]=="local-only" and rows["history-only"]["historical_only"]
    assert rows["history-only"]["can_reply"] is False
    assert not rows["overlap"]["can_reply"] and not rows["overlap"]["historical_only"]
    assert count(db,"saas_zernio_tiktok_comments")==1
    with db,db.cursor() as cur:
        signed_rows=signed_view.comments(cur,OWNER,CA,ACCOUNT,scope.incarnation,VIDEO,fresh_scope=scope)
        assert [row["comment"] for row in signed_rows["comments"]]==["overlap"]
        assert signed_rows["comments"][0]["source_revision"]!=rows["overlap"]["source_revision"]


def test_scoped_branch_and_disagreement_on_parent_never_duplicates_signed_comment(bound):
    db,scope=bound
    discover(db,scope,"external",VIDEO,OTHER_VIDEO)
    roots(db,scope,"external",entry("root"),entry("moved"),entry("stays"))
    roots(db,scope,"external",entry("foreign"),video=OTHER_VIDEO)
    p=plan(db,scope,"external",video=VIDEO,parent="root")
    apply(db,scope,fetch(db,p,branch_page(entry("reply-only"),commentId="root",accountId=ACCOUNT)))
    signed(db,scope,VIDEO,"moved",parent="root")
    assert {row["comment"] for row in read(db,scope,VIDEO)["comments"]}=={"root","stays"}
    replies=read(db,scope,VIDEO,parent="root",limit=1)
    tail=read(db,scope,VIDEO,parent="root",after=replies["next_after"])
    assert {row["comment"] for row in replies["comments"]+tail["comments"]}=={"moved","reply-only"}
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        read(db,scope,VIDEO,parent="foreign")
    with pytest.raises(TenantLinearError,match="external_route_changed"):
        read(db,scope,VIDEO,after=replies["next_after"])


def test_empty_continuation_is_not_deletion_and_old_history_is_never_shown_under_new_epoch(bound):
    db,old=bound
    discover(db,old,"external",VIDEO)
    roots(db,old,"external",entry("first"),cursor="page2")
    roots(db,old,"external")
    assert [row["comment"] for row in read(db,old,VIDEO)["comments"]]==["first"]
    old_src=read(db,old)["posts"][0]["source_revision"]
    with db,db.cursor() as cur:
        epoch=inbox.prepare_binding(cur,A,CA,ACCOUNT,expected_incarnation=old.incarnation)
        inbox.set_active(cur,A,CA,epoch,active=True)
    new=replace(old,incarnation=epoch)
    assert not read(db,new)["posts"]
    with pytest.raises(TenantLinearError,match="dialog_unavailable"):
        read(db,old,VIDEO)
    with pytest.raises(TenantLinearError,match="external_route_changed"):
        read(db,new,VIDEO,expected_revision=old_src)
    with patch("tenant_scoped_access_store.read_access_profile",return_value={**OWNER,"active":False}):
        with pytest.raises(TenantLinearError,match="dialog_unavailable"):
            read(db,new)


def test_only_titles_from_bound_post_discovery_are_displayed(bound):
    db,scope=bound
    caption = "Spring collection\n" + "x" * 280 + " Final sentence."
    link = f"https://www.tiktok.com/@creator/video/{VIDEO}"
    discovered=post(account=ACCOUNT,video=VIDEO,title="Short title",content=caption)
    discovered["platforms"][0]["platformPostUrl"] = link + "?source=fixture"
    other=post(account=ACCOUNT,video=OTHER_VIDEO,content="Do not keep",contentNotRetained=True)
    data=post_page(1,discovered,other,more=False)
    apply(db,scope,fetch(db,plan(db,scope,"external"),data))
    signed(db,scope,VIDEO,"signed-title")
    by_video={row["video"]:row for row in read(db,scope)["posts"]}
    assert by_video[VIDEO]["title"]==caption
    assert by_video[VIDEO]["permalink"]==link
    assert not by_video[VIDEO]["historical_only"]
    assert "title" not in by_video[OTHER_VIDEO]
