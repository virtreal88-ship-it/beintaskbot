"""Bounded polling of inbox and requests, with durable message and send identities."""
import asyncio
from contextlib import suppress
import time
from http.client import HTTPException
from uuid import UUID

from aiohttp import web
from graph import GraphError
from direct_store import Inbox


class Direct:
    def __init__(self, provider, lock):
        self.provider = provider
        self.lock = lock
        self.inbox = Inbox(provider.source)
        self.backfill = False

    def session(self):
        state = self.provider.status()
        if state['state'] != 'connected':
            raise web.HTTPConflict()
        if state['retry_at'] > time.time():
            raise web.HTTPTooManyRequests()
        restored = self.provider.source.restore()
        if not restored or not restored[1].get('graph_token'):
            raise web.HTTPConflict()
        owner, settings = restored
        return owner, settings, self.provider.client(settings['graph_token'])

    def sync(self):
        owner, settings, client = self.session()
        if time.time() - settings['refreshed_at'] >= 30 * 86400:
            refreshed = client.refresh()
            new_client = self.provider.client(refreshed)
            identity = new_client.identity()
            if str(identity['user_id']) != owner:
                self.provider.source.transition('different_account')
                return
            settings = {'graph_token': refreshed, 'refreshed_at': int(time.time()),
                        'scoped_id': str(identity.get('id') or '')}
            self.provider.source.save(owner, identity['username'], settings)
            client = new_client
        cursor = self.inbox.cursor('graph_conversations')
        after = cursor if self.backfill else None
        self.backfill = not self.backfill
        try:
            threads, next_cursor = client.conversations(after)
        except GraphError as exc:
            if after and exc.code == 100:
                self.inbox.save_page('graph_conversations', [], None, {owner})
                return
            raise
        # Fresh pages never replace a pending continuation; commit messages and cursor together.
        self.inbox.save_page('graph_conversations' if after or not cursor else None, threads,
                             next_cursor, {x for x in (owner, settings.get('scoped_id')) if x})

    async def poll(self, app):
        async def run():
            delay = 2
            while True:
                await asyncio.sleep(delay)
                state = self.provider.status()
                if self.lock.locked() or state['state'] != 'connected':
                    delay = 5
                    continue
                if state['retry_at'] > time.time():
                    delay = min(60, max(1, state['retry_at']-time.time()))
                    continue
                async with self.lock:
                    try:
                        await asyncio.to_thread(self.sync)
                        self.provider.source.sync_result('ok')
                        delay = 35
                    except GraphError as exc:
                        self.provider.source.sync_result(exc.state)
                        if exc.state == 'restricted':
                            self.provider.source.transition('connected', max(60, exc.retry))
                        if exc.state in ('permission_required', 'login_required'):
                            self.provider.source.transition(exc.state)
                        delay = max(exc.retry, min(900, max(delay * 2, 60)))
                    except (OSError, HTTPException, ValueError, KeyError, TypeError):
                        self.provider.source.sync_result('unavailable')
                        delay = min(900, max(delay * 2, 60))
        task = asyncio.create_task(run())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    def send(self, request, actor, thread, text, proof=None):
        request = str(UUID(request))
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > 1000:
            raise ValueError('invalid_text')
        owner, _, client = self.session()
        fresh, receipt = self.inbox.reserve_send(request, actor, thread, text, proof)
        if not fresh:
            return receipt
        try:
            message_id = client.reply(receipt['recipient'], text)
            self.inbox.accepted(request, thread, message_id, owner, text)
        except GraphError as exc:
            if 400 <= exc.status < 500:
                if exc.state == 'restricted':
                    self.provider.source.sync_result(exc.state)
                    self.provider.source.transition('connected', max(60, exc.retry))
                if exc.state == 'login_required':
                    self.provider.source.transition(exc.state)
                self.inbox.rejected(request)
                return {'state':'rejected'}
            return {'state':'unknown'}
        except (OSError, HTTPException, ValueError):
            return {'state':'unknown'}
        return {'state':'accepted', 'provider_id':message_id}

    async def serve(self, request):
        if self.provider.status()['state'] != 'connected':
            raise web.HTTPConflict()
        actor = request.headers.get('X-Operator-Id', '')
        if not actor.isascii() or not actor.isdecimal() or len(actor) > 20:
            raise web.HTTPForbidden()
        try:
            if (request.method=='GET' and set(request.query)=={'thread','phone_evidence'}
                    and request.query['phone_evidence']=='1'):
                from phone_evidence import evidence
                found=await asyncio.to_thread(evidence,self.provider.source,request.query['thread'])
                return web.json_response(found,headers={'Cache-Control':'no-store'})
            if request.method == 'POST':
                if request.content_type != 'application/json':
                    raise web.HTTPUnsupportedMediaType()
                data = await request.json()
                if not isinstance(data,dict):
                    raise ValueError('invalid_direct_request')
                proof = data.pop('proof', None)
                if proof is not None and (not isinstance(proof,dict) or set(proof)!={'generation','peer'}):
                    raise ValueError('invalid_route_proof')
                if set(data)=={'thread','read_through'}:
                    self.inbox.read(actor,data['thread'],data['read_through'],proof)
                    return web.json_response({'state':'read'},headers={'Cache-Control':'no-store'})
                if set(data) != {'request','thread','text'}:
                    raise ValueError('invalid_send')
                if self.lock.locked():
                    raise web.HTTPTooManyRequests()
                async with self.lock:
                    result = await asyncio.to_thread(self.send, data['request'], actor, data['thread'], data['text'], proof)
            else:
                limit = max(1,min(100,int(request.query.get('limit',50))))
                thread = request.query.get('thread')
                identity = self.inbox.page_identity()
                known = request.query.get('known')
                if known is not None:
                    if not known or request.query.get('proof')!='1' or thread is not None:
                        raise ValueError('invalid_proof_request')
                    rows = self.inbox.dialogs(0,1,actor,thread=known)
                    if not rows or not rows[0]['peer']:
                        raise LookupError('unproven_thread')
                    dialog = rows[0]
                    return web.json_response({**identity, 'thread':dialog['id'], 'peer':dialog['peer'],
                                              'username':dialog['username'], 'last_incoming':dialog['last_incoming'],
                                              'incoming_at':dialog['incoming_at'],
                                              'incoming_first_seen_us':dialog['incoming_first_seen_us']},
                                             headers={'Cache-Control':'no-store'})
                if thread:
                    before = request.query.get('before')
                    rows = self.inbox.dialogs(0,1,actor,thread=thread)
                    if not rows:
                        raise LookupError('unknown_thread')
                    messages = self.inbox.history(thread, limit+1, before)
                    result = {'dialog':{**rows[0],**identity}, 'messages':messages[-limit:], 'more':len(messages)>limit}
                else:
                    offset = max(0,int(request.query.get('offset',0)))
                    result = {**identity, 'dialogs':self.inbox.dialogs(offset,limit,actor)}
            return web.json_response(result,headers={'Cache-Control':'no-store'})
        except LookupError:
            raise web.HTTPNotFound() from None
        except (ValueError,TypeError,AttributeError):
            raise web.HTTPBadRequest() from None
