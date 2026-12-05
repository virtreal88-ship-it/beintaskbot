"""Prepare a verified Instagram training range, without creating or publishing a case."""
import asyncio
from datetime import datetime, timezone
import hashlib
import json

import aiohttp

from tenant_external_dialog_route import attest, route_key, verify
from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect

WINDOW_BYTES = 64 * 1024
MAX_MESSAGES = 80


def _micros(timestamp):
    if isinstance(timestamp, str):
        timestamp = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
    delta = timestamp - datetime(1970,1,1,tzinfo=timezone.utc)
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def now():
    # Server receipt time, not a browser-supplied past/future boundary.
    return datetime.now(timezone.utc)


def _anchor(profile, route, proof, cutoff):
    from tenant_dialog_access import require_independent_ai
    from tenant_ai_source_scope import matching_scope
    from tenant_instagram_work import principal, require_route
    from tenant_instagram_ai import binding
    from tenant_operator_case_submission import scoped
    from tenant_policy import TenantPolicy
    from tenant_support_access import require_create
    import tenant_knowledge_candidates_store as store

    with _connect() as conn, conn.cursor() as cur:
        tenant,actor,current=principal(cur,profile,'update')
        require_create(cur,profile)
        require_independent_ai(TenantPolicy(current))
        store.authorize(cur,scoped(profile))
        thread,revision=route['conversation_id'],proof['source_revision']
        work=require_route(cur,current,thread,proof['peer_id'],proof['generation'])
        if work.get('operator_id')!=actor or work.get('state') not in ('accepted','closed'):
            raise TenantLinearError('Сначала примите этот диалог.',409)
        cur.execute("""SELECT e.id::text,e.created_at,
              e.created_at<%s::timestamptz AND current.created_at<%s::timestamptz AS before_cutoff
            FROM saas_instagram_dialog_events e JOIN saas_instagram_dialog_events current
              ON (e.tenant_id,e.source_id,e.thread,e.source_revision)=
                 (current.tenant_id,current.source_id,current.thread,current.source_revision)
            WHERE e.tenant_id=%s::uuid AND e.source_id=%s::uuid AND e.thread=%s AND e.source_revision=%s
              AND current.revision=%s AND e.action IN ('accept','start') ORDER BY e.revision DESC LIMIT 1""",
                    (cutoff,cutoff,tenant,route['channel_id'],thread,revision,work['revision']))
        accepted=cur.fetchone()
        if not accepted:
            raise TenantLinearError('Сначала примите этот диалог.',409)
        if not accepted['before_cutoff']:
            raise TenantLinearError('training_window_changed',409)
        selected=binding(cur,tenant,{**route,'source_revision':revision})
        if not selected.get('agent_id') or not selected.get('agent_assignment_id'):
            raise TenantLinearError('Сначала назначьте агента этому диалогу.',409)
        cur.execute("""SELECT id::text,name,version,scopes FROM saas_ai_agents WHERE tenant_id=%s::uuid
            AND id=%s::uuid AND archived_at IS NULL AND enabled AND role='primary' FOR SHARE""",(tenant,selected['agent_id']))
        agent=cur.fetchone()
        if not agent or not matching_scope(agent['scopes'],'instagram',route['channel_id']):
            raise TenantLinearError('Назначенный агент недоступен для этого источника.',409)
        return {'tenant':tenant,'actor':actor,'provider':'instagram','channel_id':route['channel_id'],
                'conversation_id':thread,'source_revision':revision,'acceptance_id':accepted['id'],
                'accepted_us':_micros(accepted['created_at']),'work_revision':work['revision'],
                'agent_id':agent['id'],'agent_name':agent['name'],'agent_version':agent['version'],
                'assignment_id':selected['agent_assignment_id'],'assignment_revision':selected['revision'],
                'cutoff_us':_micros(cutoff)}


def validate_window(route, proof, data, accepted_us, cutoff_us):
    observed=attest(route,data)
    if (observed['source_revision']!=proof['source_revision'] or observed['remote_account']!=proof['remote_account']
            or data.get('accepted_us')!=accepted_us or data.get('cutoff_us')!=cutoff_us):
        raise TenantLinearError('training_window_changed',409)
    rows=data.get('messages')
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_MESSAGES:
        raise TenantLinearError('training_window_unavailable',409)
    exact=set()
    previous=None
    size=0
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'id','direction','ts','first_seen_us','body','role'}:
            raise TenantLinearError('training_window_unavailable',409)
        mid,direction,stamp,seen,body=(row[key] for key in ('id','direction','ts','first_seen_us','body'))
        if (not isinstance(mid,str) or not 1<=len(mid)<=1024 or '\x00' in mid or mid in exact
                or direction not in ('incoming','outgoing')
                or (direction=='incoming' and row['role']!='customer')
                or (direction=='outgoing' and row['role'] not in ('operator','ai','unverified'))
                or type(stamp) is not int or type(seen) is not int
                or not accepted_us<stamp<=seen<=cutoff_us or (previous is not None and (stamp,mid)<=previous)
                or not isinstance(body,str) or not body.strip()):
            raise TenantLinearError('training_window_unavailable',409)
        exact.add(mid)
        previous=(stamp,mid)
        size+=len(body.encode())
    if size>WINDOW_BYTES:
        raise TenantLinearError('training_window_unavailable',409)
    return rows


async def _fetch(profile, route, proof, anchor):
    from tenant_instagram_api import target
    url,headers=target(profile,'training-window')
    headers={**headers,'X-Operator-Id':'0'}
    params={'thread':route['conversation_id'],'peer':proof['peer_id'],'generation':proof['generation'],
            'accepted_us':str(anchor['accepted_us']),'cutoff_us':str(anchor['cutoff_us'])}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8),trust_env=False) as client:
            async with client.get(url,params=params,headers=headers,allow_redirects=False) as response:
                if response.status!=200 or response.content_type!='application/json':
                    raise TenantLinearError('training_window_unavailable',409 if response.status in (400,404,409) else 503)
                raw=bytearray()
                async for piece in response.content.iter_chunked(8192):
                    raw.extend(piece)
                    if len(raw)>400_000:
                        raise TenantLinearError('training_window_unavailable',409)
                return json.loads(raw)
    except (aiohttp.ClientError, TimeoutError, ValueError, UnicodeError):
        raise TenantLinearError('training_window_unavailable',503) from None


async def capture(profile, data, *, cutoff=None):
    cutoff=cutoff or now()
    route=route_key({**{k:data[k] for k in ('provider','channel_id','conversation_id')},'lead_id':0})
    if route['provider']!='instagram':
        raise TenantLinearError('training_source_not_attested',409)
    proof=await verify(profile,route)
    if proof['source_revision']!=data.get('source_revision'):
        raise TenantLinearError('training_window_changed',409)
    anchor=await asyncio.to_thread(_anchor,profile,route,proof,cutoff)
    raw=await _fetch(profile,route,proof,anchor)
    messages=validate_window(route,proof,raw,anchor['accepted_us'],anchor['cutoff_us'])
    if await asyncio.to_thread(_anchor,profile,route,proof,cutoff)!=anchor:
        raise TenantLinearError('training_window_changed',409)
    # Keep capture private to the extractor; never project raw gateway body in a browser response.
    fingerprint=hashlib.sha256(json.dumps(messages,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
    return {'anchor':anchor,'messages':messages,'digest':fingerprint}
