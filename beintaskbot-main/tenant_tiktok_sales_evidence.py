"""Bounded private TikTok evidence for a staff-initiated sales Follow-up."""
import json
import re
import aiohttp

from tenant_external_dialog_route import attest, require_source, route_key
from tenant_linear_policy import TenantLinearError


_FIELDS = {'thread','peer','generation','operator','revision','incoming_id','incoming_us','first_seen_us','digest'}


def validate(profile, route, data):
    actor=int(profile['telegram_id'])
    if (not isinstance(data,dict) or set(data)!=_FIELDS or actor<=0
            or data['operator']!=str(actor) or type(data['revision']) is not int or data['revision']<1
            or not isinstance(data['incoming_id'],str) or not 1<=len(data['incoming_id'])<=200
            or any(ord(c)<33 for c in data['incoming_id'])
            or not isinstance(data['digest'],str) or not re.fullmatch(r'[a-f0-9]{64}',data['digest'])
            or type(data['incoming_us']) is not int or type(data['first_seen_us']) is not int
            or not 0<data['incoming_us']<=data['first_seen_us']<2**63):
        raise TenantLinearError('sales_follow_up_source_unavailable',409)
    proof=attest(route,data)
    return {'proof':proof,'actor':actor,'state':'accepted','work_revision':data['revision'],
            'revision':proof['source_revision']+':'+str(data['revision']),
            'message':{'id':data['incoming_id'],'external':data['incoming_id'],
                       'direction':'incoming','digest':data['digest']},
            'incoming_at':data['incoming_us'],'incoming_first_seen_us':data['first_seen_us']}


async def read(profile, data):
    from tenant_tiktok_api import gateway_target
    route=route_key({'provider':data['provider'],'channel_id':data['channel_id'],
                     'conversation_id':data['conversation_id'],'lead_id':0})
    if route['provider']!='tiktok':
        raise TenantLinearError('sales_follow_up_source_unavailable',409)
    require_source(profile,route)
    url,headers=gateway_target(profile['tenant_id'],profile['telegram_id'])
    if route['channel_id']!=headers.get('X-Account-Id'):
        raise TenantLinearError('sales_follow_up_source_unavailable',404)
    params={'thread':route['conversation_id'],'sales_follow_up_proof':'1'}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5),trust_env=False) as client:
            async with client.get(url,params=params,headers=headers,allow_redirects=False) as response:
                if response.status in (403,404,409):
                    raise TenantLinearError('sales_follow_up_source_unavailable',response.status)
                if response.status!=200 or response.content_type!='application/json':
                    raise TenantLinearError('sales_follow_up_source_unavailable',503)
                raw=bytearray()
                async for block in response.content.iter_chunked(4096):
                    raw.extend(block)
                    if len(raw)>8192:
                        raise TenantLinearError('sales_follow_up_source_unavailable',503)
                return validate(profile,route,json.loads(raw))
    except (aiohttp.ClientError,TimeoutError,ValueError,UnicodeError):
        raise TenantLinearError('sales_follow_up_source_unavailable',503) from None
