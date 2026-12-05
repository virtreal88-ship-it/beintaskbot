"""Private owner connection endpoint for a single Instagram source."""
import asyncio
import hmac
import logging
from http.client import HTTPException
import os
import re
import time
from uuid import UUID

from aiohttp import web
from graph import Graph, GraphError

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

    client = staticmethod(Graph)

    def authenticate(self, data):
        if not self.enabled:
            return self.status()
        token = data.get('access_token')
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9._~-]{20,3000}', token):
            raise web.HTTPBadRequest()
        username = data.get('username')
        if not isinstance(username, str) or not re.fullmatch(r'@?[A-Za-z0-9._]{1,30}', username):
            raise web.HTTPBadRequest()
        current = self.status()
        if current['retry_at'] > time.time() or current['state'] == 'connected':
            return current
        try:
            client = self.client(token)
            identity = client.identity()
            if identity['username'].casefold() != username.lstrip('@').casefold():
                raise ValueError('different_account')
            client.conversations(probe=True)
            self.source.save(identity['user_id'], identity['username'], {
                'graph_token': token, 'scoped_id': str(identity.get('id') or ''),
                'refreshed_at': int(time.time()),
            })
        except GraphError as exc:
            self.source.transition(exc.state, max(60, exc.retry) if exc.state == 'restricted' else 0)
        except ValueError as exc:
            self.source.transition('different_account' if str(exc) == 'different_account' else 'unavailable', 10)
        except (OSError, HTTPException):
            self.source.transition('unavailable', 20)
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
            if data.get('action') == 'connect' and set(data) == {'action','username','access_token'}:
                return result(await asyncio.to_thread(provider.authenticate, data))
            raise web.HTTPBadRequest()

    app = web.Application(client_max_size=4096, middlewares=[private_route])
    app.cleanup_ctx.append(direct.poll)
    from retained_voice import cleanup
    app.cleanup_ctx.append(cleanup(provider))
    app.router.add_get('/health', health)
    app.router.add_get('/v1/account', account)
    app.router.add_post('/v1/account', account)
    from training_window import handler as training_window_handler
    app.router.add_get('/v1/training-window', training_window_handler(direct))
    app.router.add_get('/v1/dialogs', direct.serve)
    app.router.add_post('/v1/dialogs', direct.serve)
    app.router.add_get('/v1/attachment', direct.attachment)
    app.router.add_post('/v1/attachment', direct.attachment)
    app.router.add_post('/v1/events',direct.events)
    from comment_routes import register
    register(app,direct)
    return app


if __name__ == '__main__':
    # Third-party diagnostic loggers may include provider payloads.
    logging.disable(logging.CRITICAL)
    os.umask(0o077)
    tenant = str(UUID(os.environ['INSTAGRAM_TENANT_ID']))
    source = str(UUID(os.environ['INSTAGRAM_SOURCE_ID']))
    store = Source('/data/instagram.sqlite', os.environ['INSTAGRAM_SESSION_KEY'], tenant, source)
    saved = store.restore()
    if saved and not saved[1].get('graph_token'):
        store.disconnect()  # Legacy credentials cannot authenticate to Graph.
    runtime = Provider(store, os.getenv('INSTAGRAM_GRAPH_ENABLED') == '1')
    web.run_app(create_app(runtime, os.environ['INSTAGRAM_GATEWAY_TOKEN'], tenant, source),
                host=['0.0.0.0', '::'], port=int(os.getenv('PORT', '8080')), access_log=None)
