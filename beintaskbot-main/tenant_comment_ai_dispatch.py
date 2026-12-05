"""Private one-shot verification for a pending public reply, not a send API."""
import hmac
from hashlib import sha256
import json
import re
import time
from uuid import UUID

from tenant_comment_ai_policy import target_fields
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import _connect


def seal(secret, payload):
    raw=json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
    return raw,hmac.new(secret.encode(),b'comment-ai-dispatch-v1:'+raw,sha256).hexdigest()


def verify_envelope(secret,raw,proof,provider,now):
    if (not isinstance(secret,str) or len(secret)<32 or not isinstance(raw,bytes)
            or not 0<len(raw)<=4096 or not isinstance(proof,str) or not re.fullmatch(r'[a-f0-9]{64}',proof)):
        raise ValueError('Invalid dispatch proof')
    expected=hmac.new(secret.encode(),b'comment-ai-dispatch-v1:'+raw,sha256).hexdigest()
    if not hmac.compare_digest(expected,proof):
        raise ValueError('Invalid dispatch proof')
    value=json.loads(raw)
    fields={'tenant','source_id','provider','generation','publication','comment','proof_revision','agent_id',
            'agent_version','request_id','actor','reply_digest','time','provider_clear'}
    if (not isinstance(value,dict) or set(value)!=fields or value['provider']!=provider
            or value['provider_clear'] is not True or type(value['time']) is not int or abs(now-value['time'])>10
            or any(type(value[k]) is not int or not 0<value[k]<2**63 for k in ('actor','agent_version'))
            or any(not isinstance(value[k],str) or not re.fullmatch(r'[a-f0-9]{64}',value[k])
                    for k in ('proof_revision','reply_digest'))):
        raise ValueError('Invalid dispatch proof')
    for key in ('tenant','source_id','agent_id','request_id'):
        if not isinstance(value[key],str) or str(UUID(value[key]))!=value[key]:
            raise ValueError('Invalid dispatch proof')
    target_fields(provider,value['generation'],value['publication'],value['comment'])
    return value


def consume(cur,profile,proof):
    """Use a locked current binding and compare-and-set. Network is never used under lock."""
    from tenant_ai_agent_runtime_flags import enabled
    from tenant_comment_ai_staff import _context
    from tenant_comment_ai_work import _KEY

    if not enabled('AI_AGENTS_ENABLED') or profile.get('role')!='owner':
        return False
    tenant,actor,_,agent=_context(cur,profile,proof,respect_schedule=True)
    if (str(tenant)!=proof['tenant'] or actor!=proof['actor'] or agent['id']!=proof['agent_id']
            or agent['version']!=proof['agent_version'] or agent['mode']!='automatic'):
        return False
    key=tuple(proof[k] for k in ('tenant','provider','source_id','generation','publication','comment'))
    cur.execute(f"""UPDATE saas_ai_comment_work SET dispatched_at=clock_timestamp(),revision=revision+1
      WHERE {_KEY} AND state='publishing' AND accepted_by IS NULL AND execution_mode='automatic'
        AND dispatched_at IS NULL AND dispatch_deadline>=clock_timestamp() AND request_id=%s::uuid
        AND proof_revision=%s AND reply_digest=%s AND execution_actor=%s
        AND agent_id=%s::uuid AND agent_version=%s RETURNING 1""",
       (*key,proof['request_id'],proof['proof_revision'],proof['reply_digest'],actor,agent['id'],agent['version']))
    return cur.fetchone() is not None


def authorize(secret,raw,signature,provider):
    from tenant_member_store import member
    try:
        proof=verify_envelope(secret,raw,signature,provider,int(time.time()))
        profile=member(proof['tenant'],proof['actor'])
        if not profile or profile.get('active') is not True:
            return False
        with _connect() as conn,conn.cursor() as cur:
            return consume(cur,profile,proof)
    except (ValueError,TypeError,TenantLinearError):
        return False


def handler(provider, get_secret):
    """Private transport handler. Do not register on the staff API router."""
    import asyncio
    from aiohttp import web
    from tenant_browser_calls_api import body

    async def handle(request):
        headers={'Cache-Control':'no-store'}
        if (provider not in ('instagram','tiktok') or request.method!='POST' or request.query
                or request.content_type!='application/json'):
            return web.Response(status=403,headers=headers)
        try:
            raw=await body(request,4096)
            allowed=await asyncio.to_thread(authorize,get_secret(),raw,
                          request.headers.get('X-Comment-AI-Proof',''),provider)
        except (TenantLinearError,TypeError,ValueError):
            allowed=False
        return web.Response(status=204 if allowed else 403,headers=headers)
    return handle
