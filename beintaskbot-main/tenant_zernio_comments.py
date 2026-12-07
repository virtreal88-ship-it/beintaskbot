"""Scoped local TikTok comment views and one-shot preparation; no HTTP or sending."""
from dataclasses import dataclass
import hashlib
import json
from uuid import UUID

from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _context, _cursor, _deny, _id, _key, _limit, _time

_SCOPE="tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s"
_ACTIONS=frozenset({"reply","like","unlike","hide","unhide","pin","unpin","delete"})


def _revision(scope,inc,area,*path):
    return hashlib.sha256(json.dumps(["zernio-tiktok-comments-v1",*scope,inc,area,*path],
                                     separators=(",",":")).encode()).hexdigest()


def _acl(cur,current,scope,inc,post,action,authorize):
    """Employees need exact current source and publication permission."""
    if current.get("role")=="owner":
        return
    if not callable(authorize) or authorize(cur,current,*scope,inc,post,action) is not True:
        return _deny()


def _post(cur,scope,post):
    cur.execute(f"""SELECT platform_post_id,zernio_post_id,first_seen_at
        FROM saas_zernio_tiktok_posts WHERE {_SCOPE} AND platform_post_id=%s""",(*scope,post))
    return cur.fetchone() or _deny()


def _comment(cur,scope,post,comment):
    cur.execute(f"""SELECT platform_comment_id,parent_comment_id,author_id,own,ad,first_event_id
        FROM saas_zernio_tiktok_comments WHERE {_SCOPE}
        AND platform_post_id=%s AND platform_comment_id=%s""",(*scope,post,comment))
    return cur.fetchone() or _deny()


def posts(cur,profile,source,account,incarnation,*,before=None,limit=30,authorize=None,fresh_scope=None,context=_context):
    scope,inc,current=context(cur,profile,source,account,incarnation,fresh_scope=fresh_scope)
    # List authorization must explicitly affirm visibility of ALL publications
    # in this exact account. No filtering after pagination and no inferred ACL.
    _acl(cur,current,scope,inc,None,"list_all",authorize)
    limit=_limit(limit)
    revision=_revision(scope,inc,"posts")
    params=() if before is None else _cursor(before,revision)
    clause="" if before is None else "AND (first_seen_at,platform_post_id)<(%s,%s)"
    cur.execute(f"""SELECT platform_post_id,first_seen_at
        FROM saas_zernio_tiktok_posts WHERE {_SCOPE} {clause}
        ORDER BY first_seen_at DESC,platform_post_id DESC LIMIT %s""",(*scope,*params,limit+1))
    seen=cur.fetchall()
    last=seen[limit-1] if len(seen)>limit else None
    return {"posts":[{"video":r["platform_post_id"],"observed_at":_time(r["first_seen_at"]),
                       "source_revision":_revision(scope,inc,"post",r["platform_post_id"])}
                      for r in seen[:limit]],
            "next_before":_key(revision,last["first_seen_at"],last["platform_post_id"]) if last else None,
            "coverage":"observed_only","sync_complete":False}


def comments(cur,profile,source,account,incarnation,post,*,parent=None,after=None,limit=40,authorize=None,
             fresh_scope=None,expected_revision=None,context=_context):
    scope,inc,current=context(cur,profile,source,account,incarnation,fresh_scope=fresh_scope)
    post=_id(post)
    parent=_id(parent) if parent is not None else None
    _acl(cur,current,scope,inc,post,"view",authorize)
    _post(cur,scope,post)
    post_revision=_revision(scope,inc,"post",post)
    if expected_revision is not None and expected_revision!=post_revision:
        raise TenantLinearError("external_route_changed",409)
    if parent is not None:
        _comment(cur,scope,post,parent)
    revision=_revision(scope,inc,"page",post,parent)
    params=() if after is None else _cursor(after,revision)
    clause="" if after is None else "AND (created_at,platform_comment_id)>(%s,%s)"
    limit=_limit(limit)
    cur.execute(f"""SELECT platform_comment_id,parent_comment_id,body,created_at,own,ad
        FROM saas_zernio_tiktok_comments WHERE {_SCOPE} AND platform_post_id=%s
        AND parent_comment_id IS NOT DISTINCT FROM %s::text {clause}
        ORDER BY created_at,platform_comment_id LIMIT %s""",(*scope,post,parent,*params,limit+1))
    seen=cur.fetchall()
    last=seen[limit-1] if len(seen)>limit else None
    return {"video":post,"parent":parent,"source_revision":post_revision,
            "comments":[{"comment":r["platform_comment_id"],"parent":r["parent_comment_id"],
                         "text":r["body"],"created_at":_time(r["created_at"]),
                         "own":r["own"],"ad":r["ad"],
                         "source_revision":_revision(scope,inc,"comment",post,r["platform_comment_id"])}
                        for r in seen[:limit]],
            "next_after":_key(revision,last["created_at"],last["platform_comment_id"]) if last else None,
            "coverage":"observed_only","sync_complete":False}


@dataclass(frozen=True)
class PreparedComment:
    tenant: str
    source: str
    account: str
    incarnation: str
    actor: int
    post: str
    comment: str
    action: str
    request_id: str
    revision: str
    text: str | None


def prepare(cur,profile,source,account,incarnation,post,comment,action,request_id,*,expected_revision,
            text=None,authorize=None,capability=None,verify_own_author=None):
    """Validate a proposed operation; never modifies provider or local state.

    Trusted capability callback args: (cur, tenant, source, account, incarnation,
    is_ad, action); no generic Ads API assumption. Ownership callback additionally
    binds exact stored author/event to the connected native account, not request data.
    A durable command processor must enforce deduplication and rerun these checks
    at dispatch; this object is not send permission or a delivery status.
    """
    from tenant_tiktok_source import source_access

    scope,inc,current=_context(cur,profile,source,account,incarnation)
    post,comment=_id(post),_id(comment)
    if not isinstance(action,str) or action not in _ACTIONS:
        raise TenantLinearError("unsupported_comment_action",400)
    if not source_access({**current,"telegram_id":int(profile["telegram_id"])},"update"):
        return _deny()
    _acl(cur,current,scope,inc,post,action,authorize)
    _post(cur,scope,post)
    item=_comment(cur,scope,post,comment)
    rev=_revision(scope,inc,"comment",post,comment)
    if rev!=expected_revision:
        raise TenantLinearError("external_route_changed",409)
    if action=="reply":
        if not isinstance(text,str) or not text.strip() or len(text)>1000 or "\x00" in text:
            raise TenantLinearError("invalid_comment_reply",400)
    elif text is not None:
        raise TenantLinearError("invalid_comment_action",400)
    try:
        request=str(UUID(str(request_id)))
    except (TypeError,ValueError):
        raise TenantLinearError("invalid_comment_request",400) from None
    if not callable(capability) or capability(cur,*scope,inc,item["ad"],action) is not True:
        raise TenantLinearError("comment_capability_unverified",409)
    if action=="delete" and (
        item["own"] is not True or not callable(verify_own_author)
        or verify_own_author(cur,*scope,inc,post,comment,item["author_id"],item["first_event_id"]) is not True
    ):
        raise TenantLinearError("comment_ownership_unproven",403)
    return PreparedComment(*scope,inc,int(current["telegram_id"]),post,comment,action,request,rev,text)
