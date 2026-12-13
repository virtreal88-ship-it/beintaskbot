"""Unmounted transaction helper for historical GET observations only.

Use load() and apply() in separate short transactions around read_page(); the
caller must commit apply() and never keep a DB transaction over provider I/O.
Storage is not the signed journal and cannot authorize sends or emit events.
"""
from dataclasses import asdict, dataclass, field
from datetime import datetime
from hashlib import sha256
import json
import re

from tenant_linear_policy import TenantLinearError
from tenant_zernio_comment_read import (
    ObservedComment, ObservedPage, ObservedPost, ReadCheckpoint,
    TikTokCommentReader, MAX_PUBLICATION_CAPTION, publication_permalink,
    _CHECKPOINT_VERSION, _MAX_RESUME_PAGES, _PAGE_SIZE,
)
from tenant_zernio_dialog_read import _context
from tenant_zernio_webhook import Receiver

TABLE = "saas_zernio_tiktok_comment_recovery_pages"
_KEY = "tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND incarnation=%s::uuid"
_STREAM = _KEY + " AND collection=%s AND video_key=%s AND parent_key=%s"


def migrate(cur):
    """Explicit additive migration; no production caller registered."""
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        tenant_id uuid NOT NULL,source_id uuid NOT NULL,account_id text NOT NULL,incarnation uuid NOT NULL,
        collection text NOT NULL CHECK (collection IN ('external','zernio')),
        video_key text NOT NULL CHECK (video_key='' OR video_key ~ '^[1-9][0-9]{{0,24}}$'),
        parent_key text NOT NULL CHECK (octet_length(parent_key)<=1024 AND (video_key<>'' OR parent_key='')),
        page smallint NOT NULL CHECK (page BETWEEN 1 AND {_MAX_RESUME_PAGES}),
        next_checkpoint jsonb CHECK (next_checkpoint IS NULL OR jsonb_typeof(next_checkpoint)='object'),
        observations jsonb NOT NULL CHECK (
            jsonb_typeof(observations)='array' AND jsonb_array_length(observations)<={_PAGE_SIZE}
        ),
        digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{{64}}$'),
        observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(tenant_id,source_id,account_id,incarnation,collection,video_key,parent_key,page),
        FOREIGN KEY(tenant_id,source_id,account_id)
          REFERENCES saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE
    )""")
    cur.execute(f"REVOKE ALL ON TABLE {TABLE} FROM PUBLIC")


def _reject():
    raise TenantLinearError("comment_recovery_unavailable",404)


def _conflict():
    raise TenantLinearError("comment_recovery_page_conflict",409)


def _json(data):
    return json.dumps(data,ensure_ascii=True,sort_keys=True,separators=(",",":"))


def _digest(data):
    return sha256(_json(data).encode()).hexdigest()


def _key(cur, profile, fresh_scope):
    # A safe dedicated transaction only; application auth also locks the exact
    # binding and reads the actor's current owner role from the DB.
    if (type(fresh_scope) is not Receiver or not isinstance(fresh_scope.account_id,str)
            or not re.fullmatch(r"[0-9a-f]{24}",fresh_scope.account_id)):
        return _reject()
    cur.execute("SET LOCAL lock_timeout='1s'")
    cur.execute("SET LOCAL statement_timeout='3s'")
    scope,epoch,current=_context(cur,profile,fresh_scope.source_id,fresh_scope.account_id,
                                 fresh_scope.incarnation,fresh_scope=fresh_scope)
    if current.get("role")!="owner":
        return _reject()
    return (*scope,epoch)


def _video(value):
    if not isinstance(value,str) or not re.fullmatch(r"[1-9][0-9]{0,24}",value):
        return _reject()
    return value


def _identifier(value):
    if (not isinstance(value,str) or not 0<len(value)<=1024
            or any(c.isspace() or ord(c)==127 or ord(c)<=31 or 0xD800<=ord(c)<=0xDFFF for c in value)
            or len(value.encode())>1024):
        return _reject()
    return value


def _stamp(value):
    if type(value) is not datetime or value.utcoffset() is None or not 2<=value.year<=9998:
        return _reject()
    return value.isoformat()


def _decode(mark):
    if mark is None:
        return None
    if (not isinstance(mark,dict) or mark.keys()!=ReadCheckpoint.__dataclass_fields__.keys()
            or type(mark.get("seen")) is not list):
        return _reject()
    return ReadCheckpoint(**{**mark,"seen":tuple(mark["seen"])})


def _conn_context(key):
    return _digest(["zernio-tiktok-comment-recovery-v1",*key])


@dataclass(frozen=True)
class ReadPlan:
    key: tuple[str,str,str,str]
    collection: str
    post: ObservedPost | None
    parent: str | None
    page: int
    checkpoint: ReadCheckpoint | None = field(repr=False)

    @property
    def source_context(self):
        return _conn_context(self.key)

    @property
    def _stream(self):
        return (*self.key,self.collection,self.post.video_id if self.post else "",self.parent or "")


@dataclass(frozen=True)
class CheckedPage:
    plan: ReadPlan
    result: ObservedPage = field(repr=False)


def _route(cur,key,collection,video,parent):
    if collection not in ("external","zernio") or video is None and parent is not None:
        return _reject()
    if video is None:
        return None
    video=_video(video)
    # A historic read can prove this ID for another GET only. It is scoped
    # to this collection and generation and is never published to the event journal.
    cur.execute(f"""SELECT p.observations FROM {TABLE} p WHERE {_STREAM}
            AND observations @> %s::jsonb ORDER BY page DESC LIMIT 1""",
        (*key,collection,"","",_json([{"video_id":video}])))
    record=cur.fetchone()
    if not record:
        return _reject()
    matches=[row for row in record["observations"] if row.get("video_id")==video]
    try:
        stamp=datetime.fromisoformat(matches[0]["published_at"])
    except (IndexError,KeyError,TypeError,ValueError):
        return _reject()
    _stamp(stamp)
    if parent is not None:
        parent=_identifier(parent)
        cur.execute(f"""SELECT 1 FROM {TABLE} WHERE {_STREAM}
            AND observations @> %s::jsonb LIMIT 1""",
            (*key,collection,video,"",_json([{"comment_id":parent}])))
        if not cur.fetchone():
            return _reject()
    return ObservedPost(key[2],video,stamp)


def load(cur, profile, fresh_scope, *, collection, video=None, parent=None):
    """Load one exact stream's current persisted next page, or None if exhausted."""
    key=_key(cur,profile,fresh_scope)
    post=_route(cur,key,collection,video,parent)
    cur.execute(f"""SELECT page,next_checkpoint FROM {TABLE} WHERE {_STREAM}
                    ORDER BY page DESC LIMIT 1""",(*key,collection,video or "",parent or ""))
    last=cur.fetchone()
    if not last:
        return ReadPlan(key,collection,post,parent,1,None)
    mark=_decode(last["next_checkpoint"])
    if mark is None:
        return None
    plan=ReadPlan(key,collection,post,parent,last["page"]+1,mark)
    _validate(plan,mark,plan.page)
    return plan


def _validate(plan,mark,page,*,allow_boundary=False):
    limit=_MAX_RESUME_PAGES+int(allow_boundary)
    if (type(mark) is not ReadCheckpoint or type(mark.version) is not int or type(mark.page) is not int
            or mark.page!=page or not 2<=mark.page<=limit
            or (mark.version,mark.account_id,mark.source_context,mark.collection,mark.video_id,mark.parent_id)!=
               (_CHECKPOINT_VERSION,plan.key[2],plan.source_context,plan.collection,
                plan.post.video_id if plan.post else None,plan.parent)
            or type(mark.seen) is not tuple or len(mark.seen)!=page-1
            or any(not isinstance(v,str) or not re.fullmatch(r"[0-9a-f]{64}",v) for v in mark.seen)
            or len(set(mark.seen))!=len(mark.seen)):
        return _reject()
    uses_cursor=plan.post is not None or plan.collection=="zernio"
    if uses_cursor:
        token=mark.cursor
        if (not isinstance(token,str) or not 0<len(token)<=8192
                or any(ord(c)<32 or ord(c)==127 or 0xD800<=ord(c)<=0xDFFF for c in token)
                or sha256(token.encode()).hexdigest()!=mark.seen[-1]):
            return _reject()
    elif mark.cursor is not None:
        return _reject()


async def read_page(reader,plan):
    """Only the matching scoped reader builds checked observations; no auto retries."""
    if (type(reader) is not TikTokCommentReader or type(plan) is not ReadPlan
            or (reader._account_id,reader._source_context)!=(plan.key[2],plan.source_context)):
        return _reject()
    if plan.post is None:
        result=await reader.posts_page(collection=plan.collection,checkpoint=plan.checkpoint)
    else:
        result=await reader.branch_page(plan.post,collection=plan.collection,parent_id=plan.parent,
                                        checkpoint=plan.checkpoint)
    return CheckedPage(plan,result)


def _payload(plan,result):
    if type(result) is not ObservedPage or type(result.rows) is not tuple or len(result.rows)>_PAGE_SIZE:
        return _reject()
    ids=set()
    fields=[]
    for row in result.rows:
        if plan.post is None:
            if type(row) is not ObservedPost or row.account_id!=plan.key[2]:
                return _reject()
            ident=_video(row.video_id)
            row_data={"video_id":ident,"published_at":_stamp(row.published_at)}
            if row.title:
                if (not isinstance(row.title,str) or len(row.title)>MAX_PUBLICATION_CAPTION or
                        any(ch=="\x00" or 0xD800<=ord(ch)<=0xDFFF for ch in row.title)):
                    return _reject()
                row_data["title"]=row.title
            if row.permalink:
                if not publication_permalink(row.permalink, ident):
                    return _reject()
                row_data["permalink"]=row.permalink
        else:
            if (type(row) is not ObservedComment or row.parent_id!=plan.parent
                    or type(row.image_observed) is not bool or type(row.has_inline_replies) is not bool
                    or not isinstance(row.body,str) or len(row.body)>24000 or "\x00" in row.body
                    or any(0xD800<=ord(c)<=0xDFFF for c in row.body)):
                return _reject()
            ident=_identifier(row.comment_id)
            if ident==plan.parent:
                return _reject()
            row_data={"comment_id":ident,"created_at":_stamp(row.created_at),"body":row.body,
                      "image_observed":row.image_observed,"has_inline_replies":row.has_inline_replies}
        if ident in ids:
            return _reject()
        ids.add(ident)
        fields.append(row_data)
    mark=result.next_checkpoint
    if mark is not None:
        _validate(plan,mark,plan.page+1,allow_boundary=True)
        previous=plan.checkpoint.seen if plan.checkpoint else ()
        if mark.seen[:-1]!=previous:
            return _reject()
    return fields,asdict(mark) if mark is not None else None


def apply(cur, profile, fresh_scope, checked):
    """Commit the checked page and continuation together; no journal/CRM writes."""
    key=_key(cur,profile,fresh_scope)
    if type(checked) is not CheckedPage or type(checked.plan) is not ReadPlan:
        return _reject()
    plan=checked.plan
    if (plan.key!=key or type(plan.page) is not int or not 1<=plan.page<=_MAX_RESUME_PAGES
            or _route(cur,key,plan.collection,plan.post.video_id if plan.post else None,plan.parent)!=plan.post):
        return _reject()
    if plan.page==1:
        if plan.checkpoint is not None:
            return _reject()
    else:
        _validate(plan,plan.checkpoint,plan.page)
        cur.execute(f"""SELECT next_checkpoint FROM {TABLE} WHERE {_STREAM} AND page=%s""",
                    (*plan._stream,plan.page-1))
        prior=cur.fetchone()
        if not prior or _decode(prior["next_checkpoint"])!=plan.checkpoint:
            return _conflict()
    rows,mark=_payload(plan,checked.result)
    encoded=_json(rows)
    if len(encoded)>2*1024*1024:
        return _reject()
    digest=_digest([rows,mark])
    cur.execute(f"""INSERT INTO {TABLE} (
        tenant_id,source_id,account_id,incarnation,collection,video_key,parent_key,page,
        next_checkpoint,observations,digest)
        VALUES (%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s)
        ON CONFLICT DO NOTHING RETURNING digest""",(*plan._stream,plan.page,
                    _json(mark) if mark is not None else None,encoded,digest))
    if cur.fetchone():
        return "applied"
    cur.execute(f"SELECT digest FROM {TABLE} WHERE {_STREAM} AND page=%s",(*plan._stream,plan.page))
    saved=cur.fetchone()
    if saved and saved["digest"]==digest:
        return "replayed"
    return _conflict()
