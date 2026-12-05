"""Synthetic PostgreSQL tests, never HTTP or provider operations."""
from unittest.mock import patch
from uuid import uuid4

import pytest
from test_tenant_support_inbox import database,db
from test_tenant_zernio_projection import A,CA,ACCOUNT,consume,deliver,event,fixture
from tenant_linear_policy import TenantLinearError
import tenant_zernio_comments as facade
import tenant_zernio_inbox as inbox

OWNER={"tenant_id":A,"telegram_id":11,"role":"owner","active":True}
STAFF={"tenant_id":A,"telegram_id":12,"role":"employee","active":True}


def observe(c,epoch,n,post,*,parent=None,own=None,ad=False):
    value=event("comment.received",seq=n,native=f"comment-{n}",own=own)
    comment=value["comment"]
    comment.update(platformPostId=post,parentCommentId=parent,isReply=bool(parent),
                   createdAt="2026-12-05T12:10:00+00:00")
    if ad:
        comment["ad"]={}
    value["post"]["platformPostId"]=post
    deliver(c,epoch,value)
    consume(c,epoch)


@pytest.fixture
def pilot(db,monkeypatch):
    monkeypatch.setenv("TIKTOK_PILOT_ENABLED","1")
    monkeypatch.setenv("TIKTOK_STAFF_ENABLED","1")
    monkeypatch.setenv("TIKTOK_PILOT_TENANT_ID",A)
    monkeypatch.setenv("TIKTOK_PILOT_ACCOUNT_ID",CA)
    with db.cursor() as cur:
        ep=fixture(cur)
        inbox.set_active(cur,A,CA,ep,active=True)
        observe(cur,ep,1,"video-a",own=True)
        observe(cur,ep,2,"video-a",parent="comment-1",own=False)
        observe(cur,ep,3,"video-a",ad=True)
        observe(cur,ep,4,"video-b")
    with patch("tenant_scoped_access_store.read_access_profile",
               side_effect=lambda _c,_t,actor,**_kw: OWNER if actor==11 else STAFF):
        yield db,ep


def view(c,ep,post="video-a",**kw):
    return facade.comments(c,OWNER,CA,ACCOUNT,ep,post,**kw)


def test_scoped_keyset_posts_comments_replies_and_cross_post(pilot):
    db,ep=pilot
    with db.cursor() as c:
        posts=facade.posts(c,OWNER,CA,ACCOUNT,ep,limit=1)
        assert len(posts["posts"])==1 and posts["next_before"]
        assert len(facade.posts(c,OWNER,CA,ACCOUNT,ep,before=posts["next_before"])["posts"])==1
        one=view(c,ep,limit=1)
        assert [r["comment"] for r in one["comments"]]==["comment-1"]
        two=view(c,ep,after=one["next_after"])
        assert [r["comment"] for r in two["comments"]]==["comment-3"]
        assert two["comments"][0]["own"] is None and two["comments"][0]["ad"]
        assert not two["sync_complete"]
        assert [r["comment"] for r in view(c,ep,parent="comment-1")["comments"]]==["comment-2"]
        with pytest.raises(TenantLinearError,match="dialog_unavailable"):
            view(c,ep,"video-b",parent="comment-1")
        with pytest.raises(TenantLinearError,match="external_route_changed"):
            view(c,ep,"video-b",after=one["next_after"])


def test_prepare_documented_operations_and_exact_delete_ownership(pilot):
    db,ep=pilot
    with db.cursor() as c:
        own,ad=view(c,ep)["comments"]
        reply=view(c,ep,parent="comment-1")["comments"][0]
        def prepare(target,op,**kw):
            return facade.prepare(c,OWNER,CA,ACCOUNT,ep,"video-a",target["comment"],op,uuid4(),
              expected_revision=target["source_revision"],
              capability=lambda _,t,s,a,e,is_ad,_op:(t,s,a,e)==(A,CA,ACCOUNT,ep) and not is_ad,**kw)
        for op in ("like","unlike","hide","unhide","pin","unpin"):
            assert prepare(own,op).action==op
        assert prepare(own,"reply",text="Synthetic").text=="Synthetic"
        with pytest.raises(TenantLinearError,match="comment_capability_unverified"):
            prepare(ad,"like")
        with pytest.raises(TenantLinearError,match="comment_ownership_unproven"):
            prepare(own,"delete")
        with pytest.raises(TenantLinearError,match="comment_ownership_unproven"):
            prepare(reply,"delete",verify_own_author=lambda *_:True)
        assert prepare(own,"delete",verify_own_author=lambda _,t,s,a,e,p,cm,author,event:
          (t,s,a,e,p,cm,author,event)==(A,CA,ACCOUNT,ep,"video-a","comment-1","native-author","e1")).action=="delete"


def test_staff_requires_current_source_and_publication_permissions(pilot):
    db,ep=pilot
    with db.cursor() as c, patch("tenant_tiktok_source.source_access",side_effect=lambda p,act:act=="view"):
        with pytest.raises(TenantLinearError):
            facade.posts(c,STAFF,CA,ACCOUNT,ep)
        with pytest.raises(TenantLinearError):
            facade.comments(c,STAFF,CA,ACCOUNT,ep,"video-a")
        result=facade.comments(c,STAFF,CA,ACCOUNT,ep,"video-a",
            authorize=lambda c,p,t,s,a,e,pi,act: (p,t,s,a,e,pi,act)==(STAFF,A,CA,ACCOUNT,ep,"video-a","view"))
        assert len(result["comments"])==2
        post=result["comments"][0]
        with pytest.raises(TenantLinearError):
            facade.prepare(c,STAFF,CA,ACCOUNT,ep,"video-a",post["comment"],"like",uuid4(),
                           expected_revision=post["source_revision"],authorize=lambda *_:True,
                           capability=lambda *_:True)
        inbox.set_active(c,A,CA,ep,active=False)
        with pytest.raises(TenantLinearError):
            facade.comments(c,OWNER,CA,ACCOUNT,ep,"video-a")
