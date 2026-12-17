"""Existing Worker loop for native FCM; no provider I/O without a queued delivery."""
import asyncio
import json
import logging
import os

from aiohttp import web

from tenant_mobile_a01_login import configured
from tenant_mobile_a01_push_binding import settings

PROJECT='beinone-android-pilot'
PROJECT_KEY='BEINONE_NATIVE_FCM_PROJECT_ID'
JSON_KEY='BEINONE_NATIVE_FCM_CREDENTIAL_JSON'
FILE_KEY='BEINONE_NATIVE_FCM_CREDENTIAL_FILE'
TOKEN_URI='https://oauth2.googleapis.com/token'
FCM_SCOPE='https://www.googleapis.com/auth/firebase.messaging'
logger=logging.getLogger(__name__)
READY=web.AppKey('beinone_a01_push_ready',bool)


def ready(app):
    return app.get(READY,False)


def provider_config():
    if os.environ.get(PROJECT_KEY)!=PROJECT:
        return None
    raw=os.environ.get(JSON_KEY)
    name=os.environ.get(FILE_KEY)
    if bool(raw)==bool(name):
        return None
    try:
        if name:
            with open(name,'r',encoding='utf-8') as stream:
                raw=stream.read(16000)
        if not raw or len(raw)>16000:
            return None
        info=json.loads(raw)
        if (not isinstance(info,dict) or info.get('type')!='service_account'
                or info.get('project_id')!=PROJECT or info.get('token_uri')!=TOKEN_URI
                or not str(info.get('client_email','')).endswith('@'+PROJECT+'.iam.gserviceaccount.com')
                or not isinstance(info.get('private_key'),str)):
            return None
        return info
    except (OSError,ValueError,UnicodeError):
        return None


def usable():
    return bool(configured() and settings() and provider_config())


def _credentials(info):
    from google.oauth2 import service_account
    return service_account.Credentials.from_service_account_info(info,scopes=[FCM_SCOPE])


class FcmTransport:
    def __init__(self,info):
        self.credentials=_credentials(info)

    def __call__(self,token,payload):
        from google.auth.transport.requests import Request
        from requests import Session
        with Session() as session:
            session.trust_env=False
            if not self.credentials.valid:
                class BoundedNoRedirectRefresh(Request):
                    def __call__(self,url,method='GET',body=None,headers=None,timeout=120,**kwargs):
                        if url!=TOKEN_URI:
                            raise ValueError('Unexpected FCM credentials endpoint')
                        kwargs.pop("allow_redirects",None)
                        return super().__call__(url,method=method,body=body,headers=headers,
                                              timeout=(3,4),allow_redirects=False)
                self.credentials.refresh(BoundedNoRedirectRefresh(session=session))
            with session.post('https://fcm.googleapis.com/v1/projects/'+PROJECT+'/messages:send',
                  headers={'Authorization':'Bearer '+self.credentials.token},
                  json={'message':{**payload,'token':token}},timeout=(3,5),allow_redirects=False) as response:
                if response.status_code==200:
                    return 'accepted'
                if response.status_code in (400,404):
                    results=(response.json().get('error') or {}).get('details') or []
                    if any(isinstance(row,dict) and row.get('@type')=='type.googleapis.com/google.firebase.fcm.v1.FcmError'
                           and row.get('errorCode')=='UNREGISTERED' for row in results):
                        return 'unregistered'
                return 'unknown'


def prepare(connect):
    from tenant_crm_notice_schema import ensure_schema
    from tenant_mobile_a01_push_binding import migrate as bindings
    from tenant_mobile_a01_push_instagram import migrate as instagram
    from tenant_mobile_a01_push_notices import migrate as whatsapp
    with connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended('beinone-a01-push-schema',0))")
            bindings(cur)
            whatsapp(cur)
            instagram(cur)


def install(app,connect):
    """Existing aiohttp Worker cleanup context; dormant by configuration."""
    async def context(_app):
        if not usable():
            yield
            return
        # Validate local credentials before mounting the loop; construction does
        # not obtain a Google token or issue a network request.
        try:
            transport=FcmTransport(provider_config())
            await asyncio.to_thread(prepare,connect)
        except Exception:
            logger.error('Native notification startup unavailable')
            yield
            return
        from tenant_mobile_a01_push_instagram import send_once as deliver_ig
        from tenant_mobile_a01_push_notices import send_once as deliver_wa

        async def run():
            while (scope:=configured()) is not None and usable():
                try:
                    for _ in range(4):
                        a=await asyncio.to_thread(deliver_wa,connect,scope,transport)
                        b=await deliver_ig(connect,scope,transport)
                        if not a and not b:
                            break
                except Exception:
                    # Provider, database, message or credential details are private.
                    logger.warning('Native notification cycle unavailable')
                await asyncio.sleep(3)
        app[READY]=True
        task=asyncio.create_task(run(),name='beinone-a01-push')
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    app.cleanup_ctx.append(context)
