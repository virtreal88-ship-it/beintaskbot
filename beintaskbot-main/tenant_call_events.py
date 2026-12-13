"""One PostgreSQL LISTEN connection per serving worker. Browser events carry no call data."""
import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager, suppress

import psycopg
from aiohttp import web
from tenant_platform_core import _database_url
from tenant_linear_policy import TenantLinearError

class CallWakeBus:
    def __init__(self):
        self.subscribers = defaultdict(set)
        self.task = None

    async def listen(self, ready):
        try:
            async with await psycopg.AsyncConnection.connect(_database_url(), autocommit=True, connect_timeout=4) as conn:
                await conn.execute('LISTEN bein_browser_call_incoming')
                ready.set_result(True)
                async for notice in conn.notifies():
                    for queue in self.subscribers.get(notice.payload, ()):
                        if queue.empty():
                            queue.put_nowait(True)
        except Exception:
            if not ready.done():
                ready.set_result(False)
        finally:
            for queues in self.subscribers.values():
                for queue in queues:
                    if not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(False)

    @asynccontextmanager
    async def subscribe(self, tenant):
        queue = asyncio.Queue(maxsize=1)
        if self.task is None or self.task.done():
            self.ready = asyncio.get_running_loop().create_future()
            self.task = asyncio.create_task(self.listen(self.ready))
        queues = self.subscribers[tenant]
        queues.add(queue)
        try:
            if not await asyncio.shield(self.ready):
                raise TenantLinearError('call_events_unavailable', 503)
            yield queue
        finally:
            queues.discard(queue)
            if not queues:
                self.subscribers.pop(tenant, None)
            if not self.subscribers and self.task:
                task, self.task = self.task, None
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


async def stream(request, tenant, bus, authorized_status):
    async with bus.subscribe(tenant) as queue:
        response = web.StreamResponse(headers={'Content-Type':'text/event-stream', 'Cache-Control':'no-store',
                                               'X-Accel-Buffering':'no', 'X-Content-Type-Options':'nosniff'})
        await response.prepare(request)
        next_check = asyncio.get_running_loop().time() + 60
        try:
            await response.write(b': ready\n\n')
            while True:
                try:
                    if not await asyncio.wait_for(queue.get(), 10):
                        break
                except asyncio.TimeoutError:
                    if asyncio.get_running_loop().time() >= next_check:
                        if not (await authorized_status()).get('enabled'):
                            break
                        next_check = asyncio.get_running_loop().time() + 60
                    await response.write(b'event: pulse\ndata: 1\n\n')
                    continue
                status = await authorized_status()
                if not status.get('enabled'):
                    break
                if any(call.get('state') == 'incoming' for call in status.get('calls', ())):
                    await response.write(b'data: wake\n\n')
        except (ConnectionError, TenantLinearError):
            pass
        return response
