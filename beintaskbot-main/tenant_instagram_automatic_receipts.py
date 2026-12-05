"""Read-only lookup of an exact, existing Instagram automatic send receipt."""
import json
from uuid import NAMESPACE_URL, uuid5

from aiohttp import ClientError, ClientSession, ClientTimeout

from tenant_instagram_api import target
from tenant_instagram_source import source_for
from tenant_instagram_work import source_revision
from tenant_linear_policy import TenantLinearError


def request_id(thread,generation,peer,mid):
    return str(uuid5(NAMESPACE_URL,json.dumps(
        ['instagram-direct-automatic',generation,peer,thread,mid],separators=(',',':'))))


async def lookup(tenant,query):
    """One private GET; a missing receipt cannot identify the cause of a skip."""
    try:
        source,revision=query['source_id'],query['source_revision']
        thread,generation,peer,mid=(query[k] for k in ('thread','generation','peer','message_id'))
        if source_for(tenant)!=source or source_revision(source,generation,peer)!=revision:
            return 'unavailable'
        url,headers=target({'tenant_id':tenant,'telegram_id':0},'attachment')
        if headers.get('X-Source-Id')!=source:
            return 'unavailable'
        params={'thread':thread,'generation':generation,'peer':peer,
                'receipt':request_id(thread,generation,peer,mid)}
        async with ClientSession(timeout=ClientTimeout(total=3),trust_env=False) as client:
            async with client.get(url,params=params,headers={**headers,'X-Operator-Id':'0'},
                                  allow_redirects=False) as response:
                if response.status==404:return 'not_found_or_route_changed'
                if response.status!=200:return 'unavailable'
                # Gateway returns a small receipt only. Do not retain provider id.
                data=await response.content.readexactly(response.content_length) if response.content_length is not None and 0<response.content_length<=2048 else None
                body=json.loads(data) if data is not None else {}
                state=body.get('state') if isinstance(body,dict) else None
                return {'rejected':'provider_rejected','accepted':'receipt_accepted',
                        'unknown':'receipt_unknown'}.get(state,'unavailable') if isinstance(state,str) else 'unavailable'
    except (ClientError,TimeoutError,OSError,ValueError,KeyError,TypeError,TenantLinearError,EOFError):
        return 'unavailable'
