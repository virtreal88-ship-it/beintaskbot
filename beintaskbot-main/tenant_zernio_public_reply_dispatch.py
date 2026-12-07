"""Single-attempt dispatcher for authorized public replies.

An allowed account, actor and target are independently checked by the queue's
server-side capability. A provider key is checked again before the network
call. Signed webhook evidence alone must not be used as a write credential.
"""
import asyncio
import hashlib
import hmac
import os
import re
from time import monotonic

from tenant_zernio_comment_access import can_reply
from tenant_zernio_staff_access import Principal
from tenant_zernio_client import APIError, ProtocolError, ZernioClient
from tenant_zernio_public_reply import Permit, ReplyProof, authorize_and_submit, runtime, settle
from worker_crm_capacity import session_io

WRITE_KEY = "ZERNIO_TIKTOK_COMMENT_WRITE_API_KEY"
OPS_FLAG = "ZERNIO_TIKTOK_PUBLIC_REPLY_DISPATCH_ENABLED"


def _config(scope, env):
    if env.get(OPS_FLAG)!="1" or env.get("TIKTOK_PILOT_ENABLED") not in (None,"0") or runtime(env)!=scope:
        return None
    key=env.get(WRITE_KEY)
    if not isinstance(key,str) or not re.fullmatch(r"[\x21-\x7e]{16,2048}",key):
        return None
    for name in ("ZERNIO_API_KEY","ZERNIO_TIKTOK_COMMENT_READ_API_KEY","ZERNIO_TIKTOK_DIRECT_API_KEY"):
        other=env.get(name)
        if isinstance(other,str) and other.isascii() and hmac.compare_digest(key,other):
            return None
    return key


APPROVAL = "ZERNIO_TIKTOK_PUBLIC_REPLY_SCOPE_SHA256"


def approval_fingerprint(scope, key):
    return hashlib.sha256((":".join((*scope.scope,scope.account_id))+":"+key).encode("ascii")).hexdigest()


def approved_scope(env):
    scope=runtime(env)
    if scope is None or (key:=_config(scope,env)) is None:
        return None
    recorded=env.get(APPROVAL,"")
    if not isinstance(recorded,str) or not re.fullmatch(r"[a-f0-9]{64}",recorded):
        return None
    return scope if hmac.compare_digest(recorded,approval_fingerprint(scope,key)) else None


def capability_for(scope,env):
    from tenant_zernio_permanent_retirement import is_permanently_retired

    def capable(cur,current,tenant,source,account,incarnation,post,comment,author,event):
        # Approval is provisioned out of band only after establishing account,
        # key scope and provider write access. Rebinding/rotation invalidates it.
        return (type(current) is Principal and can_reply(current)
                and current.route==(tenant,source,account,incarnation) and approved_scope(env)==scope
                and (tenant,source,incarnation,account)==(*scope.scope,scope.account_id)
                and bool(re.fullmatch(r"[1-9][0-9]{0,24}",post))
                and bool(re.fullmatch(r"[1-9][0-9]{0,24}",comment))
                and is_permanently_retired(cur,(*scope.scope,scope.account_id)))
    return capable


def _receipt(permit, response):
    """Do not infer a native reply ID from text, timing, or an error."""
    if type(response) is not dict or response.get("success") is not True:
        return None
    data=response.get("data")
    if type(data) is not dict or data.get("partialFailure"):
        return None
    # The documented 200 only contains commentId and isReply. The response
    # is bound to the one exact POST; optional scope echoes must agree.
    if data.get("isReply") is not True:
        return None
    for name, expected in (("accountId", permit.account), ("postId", permit.post),
                           ("parentCommentId", permit.comment)):
        if name in data and data[name] != expected:
            return None
    reply=data.get("commentId")
    if not isinstance(reply,str) or not re.fullmatch(r"[1-9][0-9]{0,24}",reply) or reply==permit.comment:
        return None
    return ReplyProof(permit.account,permit.post,permit.comment,reply)


async def dispatch(scope, request_id, *, connection, capability, session, env=None, ownership=None):
    """Consume one queue permit, perform at most one public provider POST.

    Its authority callback is deployment-owned, with no request-side override,
    and must verify the exact scoped key/permissions, approved account and
    organic reply target.
    """
    env=os.environ if env is None else env
    if scope is None or not callable(capability) or (secret:=_config(scope,env)) is None:
        return "disabled"

    def current(cur,*args):
        if (key:=_config(scope,env)) is None or not hmac.compare_digest(key,secret):
            return False
        return capability(cur,*args) is True

    anchor=monotonic()
    permit=await session_io.run(lambda: authorize_and_submit(connection,scope,request_id,capability=current,ownership=ownership))
    if type(permit) is not Permit:
        return "not_approved"
    proof=None
    if (permit.account==scope.account_id and permit.incarnation==scope.incarnation
            and (key:=_config(scope,env)) is not None and hmac.compare_digest(secret,key)
            and monotonic()-anchor<=5):
        try:
            client=ZernioClient(session,secret,scope.account_id)
            async with asyncio.timeout(12):
                response=await client.reply_comment(permit.post,permit.comment,text=permit.text,key=permit.idempotency_key)
            proof=_receipt(permit,response)
        except (TimeoutError,APIError,ProtocolError):
            # A missing or uncertain response never permits a new submission.
            pass

    def finish():
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1s'")
            cur.execute("SET LOCAL statement_timeout='5s'")
            return settle(cur,scope,permit,proof)

    return await session_io.run(finish) or "unknown"


async def verify_target(scope, *, post, comment, target, env, session):
    """Check the exact signed author/parent against the account's current API view."""
    if approved_scope(env)!=scope or (secret:=_config(scope,env)) is None:
        return False
    if not all(re.fullmatch(r"[1-9][0-9]{0,24}", x) for x in (post,comment)):
        return False
    parent=target["parent_comment_id"]
    client=ZernioClient(session,secret,scope.account_id)
    cursor=None
    visited=set()
    try:
        async with asyncio.timeout(8):
            for _ in range(4):
                result=await client.list_comments(post,parent_id=parent,limit=25,cursor=cursor)
                meta=result.get("meta")
                if (type(meta) is not dict or meta.get("platform")!="tiktok"
                        or meta.get("accountId")!=scope.account_id or meta.get("postId")!=post
                        or not isinstance(result.get("comments"),list)):
                    return False
                matches=[item for item in result["comments"] if type(item) is dict and item.get("id")==comment]
                if matches:
                    item=matches[0]
                    author=item.get("from")
                    return (len(matches)==1 and item.get("platform")=="tiktok"
                            and item.get("parentId") in (None,parent)
                            and item.get("canReply") is True
                            and not item.get("isHidden") and item.get("isAd") in (None,False)
                            and item.get("adId") is None and item.get("canDelete") is False
                            and type(author) is dict and author.get("isOwner") is False
                            and author.get("id")==target["author_id"])
                pagination=result.get("pagination") or {}
                cursor=pagination.get("cursor") if isinstance(pagination,dict) and pagination.get("hasMore") is True else None
                if not isinstance(cursor,str) or not cursor or cursor in visited:
                    return False
                visited.add(cursor)
    except (TimeoutError,APIError,ProtocolError):
        pass
    return False
