"""Private gateway reader for one authorized public comment. No sends or DM reads."""
from aiohttp import ClientError, ClientSession, ClientTimeout
from tenant_comment_ai_policy import observation, target_fields
from tenant_linear_policy import TenantLinearError


def _target(profile,provider,source,publication=None,comment=None):
    if provider=='instagram':
        from tenant_instagram_api import target
        from tenant_instagram_source import allowed,source_for
        if not source or source!=source_for(profile['tenant_id']) or not allowed(profile,'update'):
            raise TenantLinearError('comment_source_unavailable',404)
        url,headers=target(profile,'comments')
        params={'publication':publication,'ai_candidate':comment} if comment is not None else {'ai_capability':'1'}
    elif provider=='tiktok':
        from tenant_tiktok_api import gateway_target
        from tenant_tiktok_source import source_access,source_for
        if not source or source!=source_for(profile['tenant_id']) or not source_access(profile,'update'):
            raise TenantLinearError('comment_source_unavailable',404)
        url,headers=gateway_target(profile['tenant_id'],profile['telegram_id'])
        params=({'comments':'ai_candidate','video':publication,'comment':comment} if comment is not None
                else {'comments':'ai_capability'})
    else:
        raise TenantLinearError('comment_source_unavailable',404)
    return url,headers,params


async def _get(url, headers, params):
    import json
    try:
        async with ClientSession(timeout=ClientTimeout(total=6),trust_env=False) as client:
            async with client.get(url,params=params,headers=headers,allow_redirects=False) as remote:
                if remote.status in (403,404,409):
                    raise TenantLinearError('comment_source_unavailable',remote.status)
                if remote.status!=200 or remote.content_type!='application/json':
                    raise ValueError()
                payload=bytearray()
                async for part in remote.content.iter_chunked(4096):
                    payload.extend(part)
                    if len(payload)>32768:
                        raise ValueError()
                return json.loads(payload)
    except (ClientError,TimeoutError,ValueError) as error:
        raise TenantLinearError('comment_source_unavailable',503) from error


async def read(profile, provider, source, generation, publication, comment):
    """Caller must also hold a fresh company/agent admission before invoking."""
    target_fields(provider,generation,publication,comment)
    url,headers,params=_target(profile,provider,source,publication,comment)
    data=await _get(url,headers,params)
    return observation(provider,generation,publication,comment,data)


async def capability(profile,provider,source):
    """Only private current-generation attestations may build the editor catalog."""
    url,headers,params=_target(profile,provider,source)
    data=await _get(url,headers,params)
    if (not isinstance(data,dict) or set(data)!={'provider','generation','connected','comments_read','comments_reply','schema'}
            or type(data['schema']) is not int or data['schema']!=1 or data['provider']!=provider
            or any(type(data[k]) is not bool for k in ('connected','comments_read','comments_reply'))):
        raise TenantLinearError('comment_source_unavailable',503)
    target_fields(provider,data['generation'],'1','1')
    # The identifier comes from the signed private route, never its response.
    return {**data,'source_id':source}


def generate_draft(profile, source, current, request_id, context, recheck):
    """Reuse the metered draft path without opening a Direct chat or CRM tools."""
    from tenant_comment_ai_policy import Comment
    from tenant_tiktok_ai_draft import generate_for_route
    from tenant_knowledge_candidates_policy import redact

    if type(current) is not Comment or current.pending_or_done or not callable(recheck):
        raise TenantLinearError('comment_route_changed',409)
    action_key='public-comment:'+current.revision
    text=redact(current.body,(),max_chars=1500)
    return generate_for_route(profile,current.provider,source,action_key,request_id,
        [{'external_id':current.comment,'direction':'incoming','body':text}],
        context,recheck=recheck,public_comment=True)


def event_page(provider,generation,after,activated,now,data):
    if (not isinstance(data,dict) or set(data)!={'provider','generation','events','through','more'}
            or (data['provider'],data['generation'])!=(provider,generation)
            or not isinstance(data['events'],list) or len(data['events'])>25
            or type(data['more']) is not bool or data['more'] and len(data['events'])!=25
            or type(data['through']) is not int):
        raise TenantLinearError('comment_source_unavailable',503)
    prior=after
    seen=set()
    for item in data['events']:
        if (not isinstance(item,dict) or set(item)!={'seq','publication','comment','posted'}
                or type(item['seq']) is not int or not prior<item['seq']<2**63
                or type(item['posted']) is not int or not max(activated,now-3600)<=item['posted']<=now+5):
            raise TenantLinearError('comment_source_unavailable',503)
        target_fields(provider,generation,item['publication'],item['comment'])
        key=(item['publication'],item['comment'])
        if key in seen:
            raise TenantLinearError('comment_source_unavailable',503)
        seen.add(key)
        prior=item['seq']
    if data['through']!=prior:
        raise TenantLinearError('comment_source_unavailable',503)
    return data


async def events(profile,provider,source,generation,*,after,activated):
    import time
    target_fields(provider,generation,'1','1')
    now=int(time.time())
    if (profile.get('role')!='owner' or type(after) is not int or not 0<=after<2**63
            or type(activated) is not int or not 0<activated<=now):
        raise TenantLinearError('comment_source_unavailable',403)
    url,headers,_=_target(profile,provider,source)
    params={'generation':generation,'after':str(after),'activated':str(activated),
            **({'ai_events':'1'} if provider=='instagram' else {'comments':'ai_events'})}
    return event_page(provider,generation,after,activated,now,await _get(url,headers,params))
