"""Synthetic Zernio transport; never uses a live key or network."""
import asyncio
from datetime import datetime, timezone

import pytest

from tenant_zernio_client import APIError, ProtocolError, ZernioClient
from tenant_zernio_comment_read import ObservedPost, TikTokCommentReader

ACCOUNT = "a" * 24
OTHER = "b" * 24
VIDEO = "7490000000000000001"
STAMP = "2026-12-05T03:04:05Z"
POST = ObservedPost(ACCOUNT, VIDEO, datetime.fromisoformat(STAMP).astimezone(timezone.utc))


class Fixture(ZernioClient):
    def __init__(self, *responses, account=ACCOUNT):
        self.account_id = account
        self.calls = []
        self.responses = iter(responses)

    async def _request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs["params"]))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return response


def run(client, *, parent=None, branch=True):
    reader = TikTokCommentReader(client, account_id=ACCOUNT)
    return asyncio.run(reader.branch(POST, parent_id=parent) if branch else reader.native_posts())


def post(*, account=ACCOUNT, video=VIDEO, **extra):
    return {"platforms":[{"platform":"tiktok","accountId":account,"status":"published",
                         "publishedAt":STAMP,"platformPostId":video}], **extra}


def post_page(number, *posts, more=None):
    p = {"page":number}
    if more is not None:
        p["hasMore"] = more
    return {"pagination":p,"posts":list(posts)}


def entry(comment_id, **extra):
    return {"id":comment_id,"platform":"tiktok","message":"synthetic","createdTime":STAMP,**extra}


def branch_page(*comments, cursor=None, **scope):
    return {"comments":list(comments),"pagination":{"hasMore":cursor is not None,"cursor":cursor},
            "meta":{"accountId":ACCOUNT,"postId":VIDEO,"platform":"tiktok",**scope}}


def test_native_published_discovery_keeps_exact_account_and_numbered_pages():
    second="7490000000000000002"
    fixture=Fixture(post_page(1,post()),post_page(2,post(video=second)),post_page(3))
    assert [x.video_id for x in run(fixture,branch=False)] == [VIDEO,second]
    assert fixture.calls == [("GET","/posts",{"accountId":ACCOUNT,"platform":"tiktok",
           "source":"external","view":"summary","page":str(n),"limit":"25"}) for n in (1,2,3)]


@pytest.mark.parametrize("bad", [post(account=OTHER), post(video="draft-id"), post(isAd=True),
                                  post(adId="foreign")])
def test_bad_native_posts_fail_closed(bad):
    with pytest.raises(ProtocolError):
        run(Fixture(post_page(1,bad,more=False)),branch=False)


def test_wrong_account_rejected_before_dispatch():
    fixture=Fixture(account=OTHER)
    with pytest.raises(ProtocolError,match="read_account_mismatch"):
        run(fixture)
    assert not fixture.calls


def test_roots_and_full_reply_branch_walk_distinct_cursors_and_ignore_inline_preview():
    inline=entry("preview-only")
    image=entry("reply-2",attachment={"type":"image","imageUrl":"https://internal.invalid/token"})
    fixture=Fixture(branch_page(entry("root-1",replies=[inline]),cursor="root+cursor"),
                    branch_page(entry("root-2")), branch_page(entry("reply-1"),cursor="reply+cursor"),
                    branch_page(entry("reply-1"),image))
    reader=TikTokCommentReader(fixture,account_id=ACCOUNT)
    async def scan():
        return await reader.branch(POST), await reader.branch(POST,parent_id="root-1")
    roots,replies=asyncio.run(scan())
    assert [x.comment_id for x in roots.comments] == ["root-1","root-2"]
    assert roots.comments[0].has_inline_replies
    assert [x.comment_id for x in replies.comments] == ["reply-1","reply-2"]
    assert all(x.parent_id=="root-1" for x in replies.comments)
    assert replies.comments[1].image_observed
    assert "internal.invalid" not in repr(replies)
    base={"accountId":ACCOUNT,"limit":"25"}
    assert fixture.calls == [("GET","/inbox/comments/"+VIDEO,p) for p in
        (base,{**base,"cursor":"root+cursor"},{**base,"commentId":"root-1"},
         {**base,"cursor":"reply+cursor","commentId":"root-1"})]


@pytest.mark.parametrize("scope", [{"accountId":OTHER},{"postId":"17"},{"platform":"instagram"},
                                    {"adComments":{}},{"commentId":"other-parent"}])
def test_branch_scope_checked_before_returning_rows(scope):
    with pytest.raises(ProtocolError,match="branch_scope_mismatch"):
        run(Fixture(branch_page(entry("safe-id"),**scope)),parent="the-parent")


def test_wrong_parent_and_conflicting_duplicate_fail_closed():
    with pytest.raises(ProtocolError,match="comment_scope_mismatch"):
        run(Fixture(branch_page(entry("id",parentId="wrong"))),parent="correct")
    with pytest.raises(ProtocolError,match="conflicting_duplicate"):
        run(Fixture(branch_page(entry("id"),cursor="next"),branch_page(entry("id",message="changed"))))


def test_cursor_cycle_page_limit_and_malformed_continuation_fail_closed():
    with pytest.raises(ProtocolError,match="invalid_comment_cursor"):
        run(Fixture(branch_page(cursor="again"),branch_page(cursor="again")))
    with pytest.raises(ProtocolError,match="comment_page_limit"):
        run(Fixture(*(branch_page(cursor=str(n)) for n in range(4))))
    with pytest.raises(ProtocolError,match="invalid_comment_pagination"):
        run(Fixture({**branch_page(),"pagination":{"hasMore":"true","cursor":"x"}}))


def test_native_page_identity_and_limit_fail_closed():
    with pytest.raises(ProtocolError,match="post_page_mismatch"):
        run(Fixture(post_page(2,post(),more=False)),branch=False)
    with pytest.raises(ProtocolError,match="post_page_limit"):
        run(Fixture(*(post_page(n,post(video=str(100+n)),more=True) for n in range(1,5))),branch=False)


def test_permission_denial_not_empty_success():
    with pytest.raises(APIError) as e:
        run(Fixture(APIError(403,"insufficient_permissions")))
    assert e.value.status == 403


def test_authored_posts_use_only_documented_cursor_with_same_sort_and_scope():
    next_video="7490000000000000022"
    fixture=Fixture({"posts":[post()],"pagination":{"nextCursor":"opaque+cursor/=="}},
                    {"posts":[post(video=next_video)],"pagination":{"nextCursor":None}})
    reader=TikTokCommentReader(fixture,account_id=ACCOUNT)
    assert [row.video_id for row in asyncio.run(reader.authored_posts())]==[VIDEO,next_video]
    base={"accountId":ACCOUNT,"platform":"tiktok","source":"zernio","view":"summary",
          "limit":"25","sortBy":"created-asc"}
    assert fixture.calls==[("GET","/posts",base),("GET","/posts",{**base,"cursor":"opaque+cursor/=="})]


def test_native_resume_persists_past_convenience_scan_limit():
    from dataclasses import asdict
    import json

    from tenant_zernio_comment_read import ReadCheckpoint

    mark=None
    seen=[]
    for n in range(1,7):
        fixture=Fixture(post_page(n,post(video=str(100+n)),more=n<6))
        reader=TikTokCommentReader(fixture,account_id=ACCOUNT,source_context="tenant:source:gen")
        page=asyncio.run(reader.posts_page(collection="external",checkpoint=mark))
        seen.extend(row.video_id for row in page.rows)
        mark=page.next_checkpoint
        if mark is not None:
            data=json.loads(json.dumps(asdict(mark)))
            data["seen"]=tuple(data["seen"])
            mark=ReadCheckpoint(**data)
        assert fixture.calls[0][2]["page"]==str(n)
    assert seen==[str(100+n) for n in range(1,7)]
    assert mark is None


def test_reply_checkpoint_binds_collection_source_generation_and_exact_parent():
    from dataclasses import replace

    fixture=Fixture(branch_page(entry("first"),cursor="cursor"))
    source="tenant:source:gen"
    reader=TikTokCommentReader(fixture,account_id=ACCOUNT,source_context=source)
    page=asyncio.run(reader.branch_page(POST,collection="external",parent_id="parent"))
    mark=page.next_checkpoint
    assert mark and (mark.video_id,mark.parent_id,mark.page)==(VIDEO,"parent",2)
    fixture=Fixture(branch_page(entry("second")))
    reader=TikTokCommentReader(fixture,account_id=ACCOUNT,source_context=source)
    for changes in ({"version":2},{"parent_id":"other"},{"video_id":"333"},{"account_id":OTHER},
                    {"source_context":"tenant:source:changed"},{"collection":"zernio"}):
        with pytest.raises(ProtocolError,match="checkpoint_scope_mismatch"):
            asyncio.run(reader.branch_page(POST,collection="external",parent_id="parent",
                                           checkpoint=replace(mark,**changes)))
    with pytest.raises(ProtocolError,match="invalid_checkpoint_history"):
        asyncio.run(reader.branch_page(POST,collection="external",parent_id="parent",
                                       checkpoint=replace(mark,cursor="wrong")))
    with pytest.raises(ProtocolError,match="checkpoint_page_limit"):
        asyncio.run(reader.branch_page(POST,collection="external",parent_id="parent",
                                       checkpoint=replace(mark,page=129)))
    assert not fixture.calls
    page=asyncio.run(reader.branch_page(POST,collection="external",parent_id="parent",checkpoint=mark))
    assert [row.comment_id for row in page.rows]==["second"]
    assert page.next_checkpoint is None
    assert fixture.calls[0][2]["cursor"]=="cursor"


def test_authored_resumable_next_cursor_cycle_and_branch_requires_internal_binding():
    fixture=Fixture(*({"posts":[post()],"pagination":{"nextCursor":cursor}}
                      for cursor in ("a","b","a")))
    reader=TikTokCommentReader(fixture,account_id=ACCOUNT,source_context="tenant:source:gen")
    p1=asyncio.run(reader.posts_page(collection="zernio"))
    p2=asyncio.run(reader.posts_page(collection="zernio",checkpoint=p1.next_checkpoint))
    with pytest.raises(ProtocolError,match="invalid_post_cursor"):
        asyncio.run(reader.posts_page(collection="zernio",checkpoint=p2.next_checkpoint))
    reader=TikTokCommentReader(Fixture(),account_id=ACCOUNT)
    with pytest.raises(ProtocolError,match="checkpoint_binding_required"):
        asyncio.run(reader.branch_page(POST,collection="external"))


@pytest.mark.parametrize("pagination",[{},{"hasMore":True},{"hasMore":False,"nextCursor":"unexpected"},
                                        {"nextCursor":"\ud800"}])
def test_authored_ambiguous_retention_or_invalid_cursor_is_not_exhausted(pagination):
    fixture=Fixture({"posts":[post()],"pagination":pagination})
    reader=TikTokCommentReader(fixture,account_id=ACCOUNT)
    with pytest.raises(ProtocolError):
        asyncio.run(reader.authored_posts())
