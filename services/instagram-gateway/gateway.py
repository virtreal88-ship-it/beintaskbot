"""Private owner connection endpoint for a single Instagram source."""
import asyncio
import hmac
import logging
import os
import re
import time
from uuid import UUID

from aiohttp import web
from instagrapi import Client, exceptions as ig

from account import Source
from direct import Direct


class Provider:
    def __init__(self, source, enabled):
        self.source = source
        self.enabled = enabled

    def status(self):
        if not self.enabled:
            return {"state": "disabled"}
        return self.source.status()

    @staticmethod
    def client(settings=None):
        return Client(settings=settings, with_challenge_flow=False, session_retry_total=0, public_request_retries_count=0)

    def pause(self, exc):
        if isinstance(exc, (ig.ChallengeError, ig.AccountSuspended, ig.CaptchaChallengeRequired, ig.SentryBlock)):
            self.source.transition('verify_in_app', 300)
        elif isinstance(exc, (ig.RateLimitError, ig.PleaseWaitFewMinutes, ig.ClientThrottledError, ig.FeedbackRequired)):
            headers = getattr(getattr(exc, 'response', None), 'headers', {})
            retry = str(headers.get('Retry-After', ''))
            delay = int(retry) if retry.isascii() and retry.isdecimal() and len(retry) <= 9 else 3600
            self.source.transition('restricted', max(3600, delay))
        elif isinstance(exc, (ig.BadPassword, ig.BadCredentials, ig.LoginRequired, ig.ClientLoginRequired)):
            self.source.transition('login_required', 60)
        else:
            self.source.transition('unavailable', 60)

    def authenticate(self, data):
        if not self.enabled:
            return {"state": "disabled"}
        current = self.status()
        if current['retry_at'] > time.time() or current['state'] == 'connected':
            return current
        username, password, code = (data.get(field, '') for field in ('username','password','code'))
        if (not all(isinstance(s, str) for s in (username, password, code))
                or not re.fullmatch(r'[a-zA-Z0-9._]{1,30}', username)
                or not 1 <= len(password) <= 512 or code and not re.fullmatch(r'[0-9]{6,8}', code)):
            raise web.HTTPBadRequest()
        self.source.transition('login_required', 15)
        try:
            client = self.client()
            if not client.login(username, password, verification_code=code):
                return self.status()
            info = client.account_info()
            if str(info.pk) != str(client.user_id) or info.username.casefold() != username.casefold():
                self.source.transition('different_account')
                return self.status()
            self.source.save(info.pk, info.username, client.get_settings())
        except ValueError as exc:
            self.source.transition('different_account' if str(exc) == 'different_account' else 'unavailable', 30)
        except ig.TwoFactorRequired:
            self.source.transition('code_required')
        except ig.ClientError as exc:
            self.pause(exc)
        except Exception:
            # Provider exceptions can contain passwords, cookies and verification details.
            self.source.transition('unavailable', 60)
        return self.status()


def create_app(provider, token, tenant, source):
    if len(token) < 32:
        raise RuntimeError("missing_gateway_credential")
    lock = asyncio.Lock()
    direct = Direct(provider, lock)

    async def health(request):
        return web.json_response({"ok": True})

    @web.middleware
    async def private_route(request, handler):
        if request.path == '/health':
            return await handler(request)
        if (not hmac.compare_digest(request.headers.get('Authorization','').encode(), ('Bearer '+token).encode())
                or request.headers.get('X-Tenant-Id') != tenant or request.headers.get('X-Source-Id') != source):
            raise web.HTTPForbidden()
        return await handler(request)

    async def account(request):
        def result(payload):
            return web.json_response(payload, headers={'Cache-Control':'no-store'})
        if request.method == 'GET':
            return result(provider.status())
        if request.content_type != 'application/json':
            raise web.HTTPUnsupportedMediaType()
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest() from None
        if not isinstance(data, dict) or lock.locked():
            raise web.HTTPConflict()
        async with lock:
            if data == {'action':'disconnect'}:
                provider.source.disconnect()
                return result(provider.status())
            if data.get('action') == 'login' and set(data) <= {'action','username','password','code'}:
                return result(await asyncio.to_thread(provider.authenticate, data))
            raise web.HTTPBadRequest()

    app = web.Application(client_max_size=4096, middlewares=[private_route])
    app.cleanup_ctx.append(direct.poll)
    app.router.add_get('/health', health)
    app.router.add_get('/v1/account', account)
    app.router.add_post('/v1/account', account)
    app.router.add_get('/v1/dialogs', direct.serve)
    app.router.add_post('/v1/dialogs', direct.serve)
    return app


if __name__ == '__main__':
    # Third-party diagnostic loggers may include provider payloads.
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    tenant = str(UUID(os.environ['INSTAGRAM_TENANT_ID']))
    source = str(UUID(os.environ['INSTAGRAM_SOURCE_ID']))
    store = Source('/data/instagram.sqlite', os.environ['INSTAGRAM_SESSION_KEY'], tenant, source)
    store.restore()  # Refuse readiness if the saved session cannot be decrypted for this source.
    runtime = Provider(store, os.getenv('INSTAGRAM_ACCESS_ENABLED') == '1')
    web.run_app(create_app(runtime, os.environ['INSTAGRAM_GATEWAY_TOKEN'], tenant, source),
                host=['0.0.0.0', '::'], port=int(os.getenv('PORT', '8080')), access_log=None)
