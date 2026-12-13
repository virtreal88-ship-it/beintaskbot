"""Staged GET-only TikTok comment recovery. No routes, writes or authority.

The caller must verify its active tenant/source/account binding before calling,
then verify it again before applying results. An exhausted provider walk is
only a bounded cached observation, never a deletion or sending permission.
"""
import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime
from hashlib import sha256
import json
import re
from typing import Generic, TypeVar

from tenant_zernio_client import APIError, ProtocolError, ZernioClient, _date, _id, _object, _text

_PAGE_SIZE = 25
MAX_PUBLICATION_CAPTION = 16000
_MAX_PAGES = 4
_SCAN_SECONDS = 8
_CHECKPOINT_VERSION = 1
_MAX_RESUME_PAGES = 128
_Row = TypeVar("_Row")


@dataclass(frozen=True)
class ObservedPost:
    account_id: str
    video_id: str
    published_at: datetime
    title: str = field(default='', repr=False, compare=False)
    permalink: str = field(default='', repr=False, compare=False)


@dataclass(frozen=True)
class ObservedComment:
    comment_id: str
    parent_id: str | None
    created_at: datetime
    body: str = field(repr=False)
    has_inline_replies: bool
    image_observed: bool


@dataclass(frozen=True)
class ObservedBranch:
    account_id: str
    video_id: str
    parent_id: str | None
    comments: tuple[ObservedComment, ...]


@dataclass(frozen=True)
class ReadCheckpoint:
    """Server-owned resume data; not a client token or access grant."""
    version: int
    source_context: str | None
    account_id: str
    collection: str
    video_id: str | None
    parent_id: str | None
    page: int = 1
    cursor: str | None = field(default=None, repr=False)
    seen: tuple[str, ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class ObservedPage(Generic[_Row]):
    rows: tuple[_Row, ...]
    next_checkpoint: ReadCheckpoint | None

    # A missing continuation only ends this provider scan. A live feed may
    # move between pages and a cached result cannot prove deletion/completeness.


def _numeric(value, name):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,24}", value):
        raise ProtocolError(name)
    return value


def _rows(payload, key, *, limit=_PAGE_SIZE):
    rows = payload.get(key)
    if not isinstance(rows, list) or len(rows) > limit:
        raise ProtocolError("invalid_page_rows")
    return rows


def publication_permalink(value, video_id):
    if not isinstance(value, str):
        return ""
    pattern = rf"https://(?:www\.)?tiktok\.com/@[\w.-]+/(?:video|photo)/{re.escape(video_id)}/?"
    match = re.fullmatch(pattern, value.split("?", 1)[0].split("#", 1)[0], re.ASCII)
    return match.group(0) if match else ""


def _post(raw, account):
    platforms = _rows(_object(raw), "platforms", limit=25)
    matches = [item for value in platforms if (item := _object(value)).get("platform") == "tiktok"
               and item.get("accountId") == account]
    if len(matches) != 1:
        raise ProtocolError("post_account_mismatch")
    item = matches[0]
    if raw.get("isAd") not in (None, False) or raw.get("adId") is not None or item.get("adId") is not None:
        raise ProtocolError("ad_post_not_supported")
    if item.get("status") != "published":
        # Pending destinations can have an opaque publish ID, not a video ID.
        return None
    title = ""
    if raw.get("contentNotRetained") is not True:
        for candidate in (item.get("customContent"), raw.get("content"), raw.get("title")):
            if isinstance(candidate,str) and not any(ch=="\x00" or 0xD800<=ord(ch)<=0xDFFF for ch in candidate):
                title=candidate.strip()[:MAX_PUBLICATION_CAPTION]
                if title:
                    break
    video_id = _numeric(item.get("platformPostId"), "invalid_video_id")
    return ObservedPost(account, video_id, _date(item.get("publishedAt")), title,
                        publication_permalink(item.get("platformPostUrl"), video_id))


def _comment(raw, parent):
    row = _object(raw)
    if (row.get("platform") != "tiktok" or row.get("parentId") not in (None, parent)
            or row.get("isAd") not in (None, False) or row.get("adId") is not None):
        raise ProtocolError("comment_scope_mismatch")
    comment = _id(row.get("id"))
    if comment == parent:
        raise ProtocolError("comment_parent_cycle")
    inline = _rows(row, "replies", limit=3) if "replies" in row else []
    attachment = row.get("attachment")
    image_observed = isinstance(attachment, dict) and attachment.get("type") == "image"
    return ObservedComment(comment, parent, _date(row.get("createdTime")), _text(row.get("message")),
                           bool(inline), image_observed)


def _dedupe(rows, records, key):
    for row in rows:
        if row is None:
            continue
        id_ = getattr(row, key)
        previous = records.setdefault(id_, row)
        if previous != row:
            raise ProtocolError("conflicting_duplicate")


def _has_more(pagination, error):
    more = pagination.get("hasMore")
    if "hasMore" in pagination and type(more) is not bool:
        raise ProtocolError(error)
    return more


def _cursor(value, error):
    if (not isinstance(value, str) or not 0 < len(value) <= 8192
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ProtocolError(error)
    try:
        value.encode()
    except UnicodeEncodeError:
        raise ProtocolError(error) from None
    return value


class TikTokCommentReader:
    def __init__(self, client: ZernioClient, *, account_id: str, source_context: str | None = None):
        if (not isinstance(account_id, str) or not re.fullmatch(r"[0-9a-f]{24}", account_id)
                or client.account_id != account_id):
            raise ProtocolError("read_account_mismatch")
        self._client = client
        self._account_id = account_id
        # Derive this opaque value from the current internal
        # tenant/source/generation binding; never take it from the frontend.
        self._source_context = _id(source_context, optional=True)

    def _checkpoint(self, collection, video, parent, mark):
        if collection not in ("external", "zernio"):
            raise ProtocolError("invalid_post_collection")
        if self._client.account_id != self._account_id:
            raise ProtocolError("read_account_mismatch")
        fields = (_CHECKPOINT_VERSION, self._source_context, self._account_id, collection, video, parent)
        if mark is None:
            return ReadCheckpoint(*fields)
        if (type(mark) is not ReadCheckpoint or type(mark.version) is not int
                or (mark.version, mark.source_context, mark.account_id, mark.collection,
                    mark.video_id, mark.parent_id) != fields):
            raise ProtocolError("checkpoint_scope_mismatch")
        if type(mark.page) is not int or not 1 <= mark.page <= _MAX_RESUME_PAGES:
            raise ProtocolError("checkpoint_page_limit")
        cursor_required = mark.page > 1 and (video is not None or collection == "zernio")
        if cursor_required:
            _cursor(mark.cursor, "invalid_checkpoint_cursor")
        elif mark.cursor is not None:
            raise ProtocolError("invalid_checkpoint_cursor")
        if (type(mark.seen) is not tuple or len(mark.seen) != mark.page - 1
                or not all(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest) for digest in mark.seen)
                or len(set(mark.seen)) != len(mark.seen)
                or cursor_required and mark.seen[-1] != sha256(mark.cursor.encode()).hexdigest()):
            raise ProtocolError("invalid_checkpoint_history")
        return mark

    @staticmethod
    def _advance(mark, token, error, *, cursor=None):
        digest = sha256(token.encode()).hexdigest()
        if digest in mark.seen:
            raise ProtocolError(error)
        return replace(mark,page=mark.page+1,cursor=cursor,seen=(*mark.seen,digest))

    async def _posts_page(self, collection, checkpoint):
        mark = self._checkpoint(collection, None, None, checkpoint)
        params = {"accountId":self._account_id, "platform":"tiktok", "source":collection,
                  "view":"summary", "limit":str(_PAGE_SIZE)}
        if collection == "external":
            params["page"] = str(mark.page)
        else:
            # This stable sort is required on every page sharing a cursor.
            params["sortBy"] = "created-asc"
            if mark.cursor is not None:
                params["cursor"] = mark.cursor
        data = await self._client._request("GET", "/posts", params=params)
        rows = _rows(data, "posts")
        records = {}
        _dedupe((_post(row,self._account_id) for row in rows),records,"video_id")
        pagination = _object(data.get("pagination"))
        more = _has_more(pagination,"invalid_post_pagination")
        if collection == "external":
            if type(pagination.get("page")) is not int or pagination["page"] != mark.page:
                raise ProtocolError("post_page_mismatch")
            if more is True and not rows:
                raise ProtocolError("post_pagination_stalled")
            if rows:
                # Same native IDs on another numbered page indicate a
                # stalled window. Ignore raw content and ordering in the hash.
                token = json.dumps(sorted(records),separators=(",",":"))
                advanced = self._advance(mark,token,"post_pagination_stalled")
            else:
                advanced = None
            next_mark = None if more is False else advanced
        else:
            following = pagination.get("nextCursor")
            if (more is True and following is None or more is False and following is not None
                    or more is None and "nextCursor" not in pagination):
                raise ProtocolError("invalid_post_pagination")
            if following is not None:
                cursor = _cursor(following,"invalid_post_cursor")
                next_mark = self._advance(mark,cursor,"invalid_post_cursor",cursor=cursor)
            else:
                next_mark = None
        return ObservedPage(tuple(records.values()),next_mark)

    async def posts_page(self, *, collection: str, checkpoint: ReadCheckpoint | None = None
                         ) -> ObservedPage[ObservedPost]:
        """Read one native ('external') or Zernio-authored ('zernio') page."""
        if self._source_context is None:
            raise ProtocolError("checkpoint_binding_required")
        try:
            async with asyncio.timeout(_SCAN_SECONDS):
                return await self._posts_page(collection, checkpoint)
        except TimeoutError:
            raise APIError(None,"comment_read_deadline") from None

    async def _walk_posts(self, collection):
        records, mark = {}, None
        try:
            async with asyncio.timeout(_SCAN_SECONDS):
                for _ in range(_MAX_PAGES):
                    result = await self._posts_page(collection,mark)
                    _dedupe(result.rows,records,"video_id")
                    mark = result.next_checkpoint
                    if mark is None:
                        return tuple(records.values())
        except TimeoutError:
            raise APIError(None,"comment_read_deadline") from None
        raise ProtocolError("post_page_limit")

    async def native_posts(self) -> tuple[ObservedPost, ...]:
        """Discover posts already synced by Zernio, not all TikTok history."""
        return await self._walk_posts("external")

    async def authored_posts(self) -> tuple[ObservedPost, ...]:
        """Discover published TikTok posts authored through Zernio."""
        return await self._walk_posts("zernio")

    async def _branch_page(self, post, collection, parent_id, checkpoint):
        if type(post) is not ObservedPost or post.account_id != self._account_id:
            raise ProtocolError("post_account_mismatch")
        video = _numeric(post.video_id,"invalid_video_id")
        parent = _id(parent_id,optional=True)
        mark = self._checkpoint(collection,video,parent,checkpoint)
        data = await self._client.list_comments(video,parent_id=parent,limit=_PAGE_SIZE,cursor=mark.cursor)
        meta = _object(data.get("meta"))
        if ((meta.get("accountId"),meta.get("platform"),meta.get("postId")) !=
                (self._account_id,"tiktok",video) or meta.get("adComments") is not None
                or meta.get("commentId",parent) != parent):
            raise ProtocolError("branch_scope_mismatch")
        records = {}
        _dedupe((_comment(item,parent) for item in _rows(data,"comments")),records,"comment_id")
        pagination = _object(data.get("pagination"))
        more, following = pagination.get("hasMore"),pagination.get("cursor")
        if type(more) is not bool or (not more and following is not None):
            raise ProtocolError("invalid_comment_pagination")
        if more:
            cursor = _cursor(following,"invalid_comment_cursor")
            next_mark = self._advance(mark,cursor,"invalid_comment_cursor",cursor=cursor)
        else:
            next_mark = None
        return ObservedPage(tuple(records.values()),next_mark)

    async def branch_page(self, post: ObservedPost, *, collection: str,
                          parent_id: str | None = None, checkpoint: ReadCheckpoint | None = None
                          ) -> ObservedPage[ObservedComment]:
        """Read one page of exact post roots or exact parent replies."""
        if self._source_context is None:
            raise ProtocolError("checkpoint_binding_required")
        try:
            async with asyncio.timeout(_SCAN_SECONDS):
                return await self._branch_page(post,collection,parent_id,checkpoint)
        except TimeoutError:
            raise APIError(None,"comment_read_deadline") from None

    async def branch(self, post: ObservedPost, *, parent_id: str | None = None) -> ObservedBranch:
        """Walk roots or one root's full direct replies, never just previews."""
        records, mark = {}, None
        try:
            async with asyncio.timeout(_SCAN_SECONDS):
                for _ in range(_MAX_PAGES):
                    result = await self._branch_page(post,"external",parent_id,mark)
                    _dedupe(result.rows,records,"comment_id")
                    mark = result.next_checkpoint
                    if mark is None:
                        return ObservedBranch(self._account_id,post.video_id,parent_id,tuple(records.values()))
        except TimeoutError:
            raise APIError(None,"comment_read_deadline") from None
        raise ProtocolError("comment_page_limit")
