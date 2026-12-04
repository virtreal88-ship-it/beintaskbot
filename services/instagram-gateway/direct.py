"""Bounded polling of inbox and requests, with durable message and send identities."""
import asyncio
from contextlib import suppress
from time import monotonic
from uuid import UUID

from aiohttp import web
from instagrapi import exceptions as ig
from direct_store import Inbox


class Direct:
    def __init__(self, provider, lock):
        self.provider = provider
        self.lock = lock
        self.inbox = Inbox(provider.source)
        self.folder = 0
        self.business_account = None
        self.account_checked_at = 0

    def session(self):
        if self.provider.status()['state'] != 'connected':
            raise web.HTTPConflict()
        restored = self.provider.source.restore()
        if not restored:
            raise web.HTTPConflict()
        owner, settings = restored
        client = self.provider.client(settings)
        if str(client.user_id) != owner:
            raise ValueError('account_mismatch')
        return owner, client

    def sync(self):
        owner, client = self.session()
        # Alternate top pages (new leads) and continuation pages (older requests and history).
        folders = ('inbox', 'requests', 'general')
        slot = self.folder
        self.folder = (slot + 1) % (2 * len(folders) + 1)
        if slot == 2 * len(folders):
            gap = self.inbox.gap()
            if gap:
                thread = client.direct_thread(int(gap['thread']), amount=gap['depth'])
                if str(thread.id) != gap['thread']:
                    raise ValueError('thread_mismatch')
                self.inbox.save_page(None,[thread],None,owner)
                self.inbox.advance_gap(gap,thread.messages)
            return
        folder = folders[slot % len(folders)]
        continuation = slot >= len(folders)
        cursor = self.inbox.cursor(folder)
        if continuation and not cursor:
            return
        page_cursor = cursor if continuation else None
        if folder == 'requests':
            threads, after = client.direct_pending_chunk(cursor=page_cursor)
        elif folder == 'general':
            if self.business_account is None or monotonic() - self.account_checked_at >= 86400:
                account = client.account_info()
                if str(account.pk) != owner:
                    raise ValueError('account_mismatch')
                self.business_account = account.is_business
                self.account_checked_at = monotonic()
            if not self.business_account:
                return
            threads, after = client.direct_threads_chunk(box='general', cursor=page_cursor)
        else:
            threads, after = client.direct_threads_chunk(cursor=page_cursor)
        # A head refresh must never overwrite a still-outstanding backfill cursor.
        advance = continuation or not cursor
        self.inbox.save_page(folder if advance else None, threads, after, owner)

    async def poll(self, app):
        async def run():
            delay = 30
            while True:
                await asyncio.sleep(delay)
                if self.lock.locked() or self.provider.status()['state'] != 'connected':
                    delay = 30
                    continue
                async with self.lock:
                    try:
                        await asyncio.to_thread(self.sync)
                        delay = 30
                    except (ig.ClientConnectionError, ig.ClientRequestTimeout, ig.ClientIncompleteReadError):
                        delay = min(delay*2,900)
                    except ig.ClientError as exc:
                        self.provider.pause(exc)
                    except Exception:
                        self.provider.source.transition('unavailable', 60)
        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    def send(self, request, actor, thread, text):
        request = str(UUID(request))
        if not isinstance(text,str) or not text.strip() or len(text.encode()) > 1000:
            raise ValueError('invalid_text')
        owner, client = self.session()
        fresh, receipt = self.inbox.reserve_send(request,actor,thread,text)
        if not fresh:
            return receipt
        # The library retries private requests after ambiguous timeouts. Guard the
        # actual HTTP call as well as the durable CRM request. Block redirects on POST.
        network_request = client.private.request
        started = False
        def once(method, url, **kwargs):
            nonlocal started
            if method.upper() == 'POST':
                if started:
                    raise RuntimeError('send_outcome_unknown')
                started = True
                kwargs['allow_redirects'] = False
            return network_request(method,url,**kwargs)
        client.private.request = once
        try:
            message = client.direct_send(text, thread_ids=[int(thread)])
            self.inbox.accepted(request,thread,message,owner)
        except ig.ClientError as exc:
            self.provider.pause(exc)
            return receipt
        except Exception:
            return receipt
        return {'state':'accepted', 'provider_id':str(message.id)}

    def extend_history(self, thread, limit):
        owner, client = self.session()
        amount = self.inbox.history_size(thread) + limit
        fetched = client.direct_thread(int(thread),amount=amount)
        if str(fetched.id) != thread:
            raise LookupError('unknown_thread')
        self.inbox.save_page(None,[fetched],None,owner)
        return len(fetched.messages) >= amount

    async def serve(self, request):
        if self.provider.status()['state'] != 'connected':
            raise web.HTTPConflict()
        actor = request.headers.get('X-Operator-Id', '')
        if not actor.isascii() or not actor.isdecimal() or len(actor) > 20:
            raise web.HTTPForbidden()
        try:
            if request.method == 'POST':
                if request.content_type != 'application/json':
                    raise web.HTTPUnsupportedMediaType()
                data = await request.json()
                if isinstance(data,dict) and set(data)=={'thread','read_through'}:
                    self.inbox.read(actor,data['thread'],data['read_through'])
                    return web.json_response({'state':'read'},headers={'Cache-Control':'no-store'})
                if not isinstance(data,dict) or set(data) != {'request','thread','text'}:
                    raise ValueError('invalid_send')
                if self.lock.locked():
                    raise web.HTTPTooManyRequests()
                async with self.lock:
                    result = await asyncio.to_thread(self.send, data['request'], actor, data['thread'], data['text'])
            else:
                limit = max(1,min(100,int(request.query.get('limit',50))))
                thread = request.query.get('thread')
                if thread:
                    before = request.query.get('before')
                    messages = self.inbox.history(thread,limit,before)
                    more = True
                    if before and len(messages)<limit:
                        if self.lock.locked():
                            raise web.HTTPTooManyRequests()
                        async with self.lock:
                            try:
                                more = await asyncio.to_thread(self.extend_history,thread,limit)
                            except ig.ClientError as exc:
                                self.provider.pause(exc)
                                raise web.HTTPServiceUnavailable() from None
                        messages = self.inbox.history(thread,limit,before)
                    result = {'messages':messages,'more':more or len(messages)==limit}
                else:
                    offset = max(0,int(request.query.get('offset',0)))
                    result = {'dialogs':self.inbox.dialogs(offset,limit,actor)}
            return web.json_response(result,headers={'Cache-Control':'no-store'})
        except LookupError:
            raise web.HTTPNotFound() from None
        except (ValueError,TypeError,AttributeError):
            raise web.HTTPBadRequest() from None
