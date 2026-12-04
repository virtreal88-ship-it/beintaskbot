"""Provider adapters attest exact remote routes before local DB transactions."""
import hashlib
import json
import re
import uuid
import aiohttp
from tenant_linear_policy import TenantLinearError


def route_key(data):
    if not isinstance(data,dict) or set(data)!={'provider','channel_id','conversation_id','lead_id'}:
        raise TenantLinearError('invalid_external_route',400)
    provider=data['provider']
    if provider not in ('tiktok','instagram') or str(data['lead_id'])!='0':
        raise TenantLinearError('unsupported_external_provider',400)
    try: account=str(uuid.UUID(str(data['channel_id'])))
    except (ValueError,TypeError):raise TenantLinearError('invalid_external_account',400) from None
    thread=data['conversation_id']
    if not isinstance(thread,str) or not 1<=len(thread)<=(512 if provider=='instagram' else 200) or any(ord(c)<33 for c in thread):
        raise TenantLinearError('invalid_external_thread',400)
    return {'provider':provider,'channel_id':account,'conversation_id':thread,'lead_id':0}


def attest(route, response):
    if (not isinstance(response,dict) or response.get('thread')!=route['conversation_id']
            or not isinstance(response.get('peer'),str) or not 1<=len(response['peer'])<=256
            or any(ord(c)<33 for c in response['peer'])):
        raise TenantLinearError('external_route_unproven',409)
    phone=response.get('confirmed_phone') or ''
    if response.get('phone_origin')!='tiktok_contact_card' or not isinstance(phone,str) or not re.fullmatch(r'\+[1-9][0-9]{6,14}',phone):phone=''
    generation=response.get('generation')
    if not isinstance(generation,str) or not re.fullmatch(r'[a-f0-9]{32}',generation):
        raise TenantLinearError('external_source_unproven',409)
    if route['provider']=='instagram':
        from tenant_instagram_work import source_revision
        if (response.get('provider')!='instagram' or not re.fullmatch(r'[1-9][0-9]{0,31}',response['peer'])
                or not re.fullmatch(r'[1-9][0-9]{0,31}',str(response.get('account_id') or ''))
                or response['peer']==str(response['account_id'])):
            raise TenantLinearError('external_route_unproven',409)
        return {**route,'peer_id':response['peer'],'source_revision':source_revision(route['channel_id'],generation,response['peer']),
                'remote_account':str(response['account_id']),
                'generation':generation,'confirmed_phone':''}
    revision=hashlib.sha256(json.dumps([route['provider'],route['channel_id'],str(generation),response['peer']],separators=(',',':')).encode()).hexdigest()
    return {**route,'peer_id':response['peer'],'source_revision':revision,'confirmed_phone':phone}


def require_source(profile, route):
    if route.get('provider')=='instagram':
        from tenant_instagram_source import allowed,source_for
        if not allowed(profile) or route['channel_id']!=source_for(profile['tenant_id']):
            raise TenantLinearError('external_source_forbidden',403)
        return
    from tenant_tiktok_source import source_access,source_for
    if route.get('provider')!='tiktok' or not source_access(profile) or route['channel_id']!=source_for(profile['tenant_id']):
        raise TenantLinearError('external_source_forbidden',403)


async def verify(profile, data, *, timeout=5, phone_evidence=False):
    route=route_key(data);require_source(profile,route)
    if route['provider']=='instagram':
        from tenant_instagram_api import target
        url,headers=target(profile,'dialogs')
    else:
        from tenant_tiktok_api import gateway_target
        url,headers=gateway_target(profile['tenant_id'],profile['telegram_id'])
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout),trust_env=False) as client:
            async with client.get(url,params={'known':route['conversation_id'],'proof':'1'},headers=headers,allow_redirects=False) as response:
                if response.status!=200:raise TenantLinearError('external_route_unavailable',404 if response.status==404 else 503)
                raw=await response.content.read(8193)
                if len(raw)>8192:raise TenantLinearError('external_proof_too_large',503)
                proof=attest(route,json.loads(raw))
            if phone_evidence and route['provider']=='instagram':
                params={'thread':route['conversation_id'],'phone_evidence':'1'}
                async with client.get(url,params=params,
                                      headers=headers,allow_redirects=False) as response:
                    if response.status!=200:raise TenantLinearError('phone_evidence_unavailable',503)
                    raw=await response.content.read(32769)
                    if len(raw)>32768:raise TenantLinearError('phone_evidence_unavailable',503)
                    result=json.loads(raw)
                    if ((result.get('thread'),result.get('peer'),result.get('account_id'))!=
                        (route['conversation_id'],proof['peer_id'],proof['remote_account'])):
                        raise TenantLinearError('external_route_unproven',409)
                    if (type(result.get('truncated')) is not bool or not isinstance(result.get('phones'),list)
                        or len(result['phones'])>25):
                        raise TenantLinearError('external_route_unproven',409)
                    for item in result['phones']:
                        if (not isinstance(item,dict) or not re.fullmatch(r'\+[1-9][0-9]{6,14}',str(item.get('phone','')))
                                or not isinstance(item.get('message_id'),str) or not 0<len(item['message_id'])<=2048):
                            raise TenantLinearError('phone_evidence_unavailable',503)
                    proof.update(phone_candidates=result['phones'],phones_truncated=result['truncated'])
            return proof
    except (aiohttp.ClientError,TimeoutError,ValueError) as error:
        raise TenantLinearError('external_gateway_unavailable',503) from error
