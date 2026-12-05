"""Opt-in, fixed-account TikTok ingress; no API key or provider network use."""
import asyncio
import hmac
import os
import re
from dataclasses import dataclass,field
from uuid import UUID

from tenant_zernio_inbox import Delivery, InboxError, webhook_handler


RECEIVER_PATH = '/api/platform/integrations/tiktok/zernio/webhook/{receiver:[0-9a-f]{64}}'
ENABLED = 'ZERNIO_TIKTOK_WEBHOOK_ENABLED'
PREFIX = 'ZERNIO_TIKTOK_'


@dataclass(frozen=True)
class Receiver:
    receiver_id: str = field(repr=False)
    secret: bytes = field(repr=False)
    tenant_id: str
    source_id: str
    incarnation: str
    account_id: str

    @property
    def scope(self):
        return (self.tenant_id,self.source_id,self.incarnation)


def configured_receiver(env=None):
    """Read only startup config. Never derive tenant, account or key from JSON."""
    env=os.environ if env is None else env
    if env.get(ENABLED)!='1':
        return None
    receiver=env.get(PREFIX+'WEBHOOK_RECEIVER_ID','')
    secret=env.get(PREFIX+'WEBHOOK_SECRET','')
    account=env.get(PREFIX+'ACCOUNT_ID','')
    if (not re.fullmatch(r'[0-9a-f]{64}',receiver) or not re.fullmatch(r'[\x21-\x7e]{32,256}',secret)
            or not re.fullmatch(r'[\x21-\x7e]{1,256}',account) or hmac.compare_digest(receiver,secret)):
        return None
    scope=[]
    for name in ('TENANT_ID','SOURCE_ID','INCARNATION'):
        value=env.get(PREFIX+name,'')
        try:
            parsed=UUID(value)
        except (ValueError,TypeError,AttributeError):
            return None
        if str(parsed)!=value or not parsed.int:
            return None
        scope.append(value)
    return Receiver(receiver,secret.encode('ascii'),*scope,account)


def worker_route(*,env=None,connection=None):
    config=configured_receiver(env)
    if config is None:
        return None
    from tenant_zernio_client import ProtocolError,verify_webhook
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect

    def callback_scope(request):
        if request.query_string or not hmac.compare_digest(request.match_info.get('receiver',''),config.receiver_id):
            return None
        return config.scope

    def verify(scope,raw,signature,header_id,header_event):
        if scope!=config.scope:
            raise InboxError('binding_changed')
        try:
            event=verify_webhook(raw,secret=config.secret,signature=signature,
                                 header_id=header_id,header_event=header_event,account_id=config.account_id)
        except ProtocolError as error:
            # Never echo provider text, raw payload, request headers or IDs.
            code=error.args[0] if error.args else ''
            if code=='invalid_signature':
                raise InboxError('unverified_event') from None
            if code=='account_mismatch':
                raise InboxError('foreign_account') from None
            raise InboxError('unsupported_event') from None
        if event.test:
            return Delivery(event.event_id,None,'tiktok','webhook.test',test=True)
        return Delivery(event.event_id,event.account_id,'tiktok',event.kind)

    from aiohttp import web
    handle=webhook_handler(connection=connection,callback_scope=callback_scope,verify=verify,enabled=True)
    capacity=asyncio.Semaphore(8)

    async def bounded(request):
        if capacity.locked():
            return web.Response(status=503,headers={'Cache-Control':'no-store','Retry-After':'1'})
        async with capacity:
            return await handle(request)

    return ('POST',RECEIVER_PATH,bounded)
