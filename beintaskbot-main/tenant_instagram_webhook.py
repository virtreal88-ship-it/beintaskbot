"""Verify Meta's signature on the original request before handing events to the pinned gateway."""
import asyncio
import hashlib
import hmac
import os
import re
from aiohttp import ClientError,ClientSession,ClientTimeout,web
from tenant_browser_calls_api import HEADERS,body
from tenant_instagram_api import target
from tenant_linear_policy import TenantLinearError

_slots=asyncio.Semaphore(4)


async def webhook(request):
    if os.getenv('INSTAGRAM_INBOX_ENABLED')!='1':
        return web.Response(status=404,headers=HEADERS)
    if request.method in ('GET','HEAD'):
        secret=os.getenv('INSTAGRAM_WEBHOOK_VERIFY_TOKEN','')
        challenge=request.query.get('hub.challenge','')
        provided=request.query.get('hub.verify_token','')
        if (len(secret)<32 or request.query.get('hub.mode')!='subscribe' or not re.fullmatch('[0-9]{1,128}',challenge)
                or not hmac.compare_digest(secret.encode(),provided.encode())):
            return web.Response(status=403,headers=HEADERS)
        return web.Response(text=challenge,headers=HEADERS)
    secret=os.getenv('INSTAGRAM_APP_SECRET','')
    sig=request.headers.get('X-Hub-Signature-256','')
    if len(secret)<24 or not re.fullmatch('sha256=[0-9a-f]{64}',sig):
        return web.Response(status=403,headers=HEADERS)
    if request.content_type!='application/json':return web.Response(status=415,headers=HEADERS)
    if _slots.locked():return web.Response(status=429,headers=HEADERS)
    try:
        async with _slots:
            raw=await asyncio.wait_for(body(request,512*1024),10)
            digest=hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig[7:],digest):return web.Response(status=403,headers=HEADERS)
            url,headers=target({'tenant_id':os.environ['INSTAGRAM_TENANT_ID']},'events')
            async with ClientSession(timeout=ClientTimeout(total=8),trust_env=False) as client:
                async with client.post(url,data=raw,headers={**headers,'Content-Type':'application/json'},
                                       allow_redirects=False) as response:
                    if response.status!=200:return web.Response(status=503,headers=HEADERS)
            return web.Response(text='EVENT_RECEIVED',headers=HEADERS)
    except TenantLinearError as exc:
        return web.Response(status=exc.status,headers=HEADERS)
    except (TimeoutError,ClientError,KeyError):
        return web.Response(status=503,headers=HEADERS)
