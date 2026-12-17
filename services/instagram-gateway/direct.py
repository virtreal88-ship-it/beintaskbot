"""Bounded polling of inbox and requests, with durable message and send identities."""
import asyncio
import hashlib
import json
import os
from contextlib import suppress
import time
from contextlib import closing
from aiohttp import ClientError
import direct_media
import direct_events
import direct_comments
import retained_voice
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
        self.media_slots = asyncio.Semaphore(3)

    async def events(self,request):
        if request.content_type!='application/json' or not request.content_length or request.content_length>512*1024:
            raise web.HTTPBadRequest()
        try:
            payload=json.loads(await request.content.readexactly(request.content_length))
            groups=payload if isinstance(payload,list) else [payload]
            if not groups or len(groups)>100 or any(not isinstance(g,dict) or g.get('object')!='instagram'
                    or not isinstance(g.get('entry'),list) for g in groups):
                raise ValueError('invalid_event')
            saved=self.provider.source.restore()
            if not self.provider.enabled or not saved:raise web.HTTPConflict()
            owner,settings=saved
            owners={str(v) for v in (owner,settings.get('scoped_id')) if v}
            with closing(self.provider.source.connect()) as db,db:
                db.execute("BEGIN IMMEDIATE")
                self.inbox.account_identity(db)
                for group in groups:
                    direct_events.ingest(db,group['entry'],owners,on_comments=direct_comments.ingest_changes,canonical_owner=owner)
        except (ValueError,TypeError,LookupError,AttributeError):
            raise web.HTTPBadRequest() from None
        return web.json_response({'received':True})

    async def attachment(self, request):
        if not self.provider.enabled:
            raise web.HTTPNotFound()
        if self.media_slots.locked():
            raise web.HTTPTooManyRequests()
        params = request.query
        actor = request.headers.get('X-Operator-Id','')
        if not actor.isascii() or not actor.isdecimal() or len(actor)>20:
            raise web.HTTPForbidden()
        try:
            thread = params['thread']
            proof = {field:params[field] for field in ('peer','generation')}
            if request.method=='POST':
                mime = request.content_type
                kind = next((k for k,types in direct_media.FORMATS.items() if mime in types),None)
                if not kind:
                    raise web.HTTPUnsupportedMediaType()
                limit = direct_media.media_limits(kind)
                if not request.content_length or request.content_length>limit:
                    raise web.HTTPRequestEntityTooLarge(max_size=limit,actual_size=request.content_length or 0)
                name = params['name']
                if not 1<=len(name)<=255 or any(ord(c)<32 or c in '/\\' for c in name):
                    raise ValueError('invalid_name')
                if self.lock.locked():
                    raise web.HTTPTooManyRequests()
                async with self.media_slots:
                    blob = await asyncio.wait_for(request.content.readexactly(request.content_length),30)
                    if self.lock.locked():
                        raise web.HTTPTooManyRequests()
                    async with self.lock:
                        result = await asyncio.to_thread(self.send,params['request'],actor,thread,proof=proof,
                                            reply_to=params.get('reply_to'),file=(name,mime,blob))
                return web.json_response(result,headers={'Cache-Control':'no-store'})
            if 'receipt' in params:
                result=self.inbox.receipt(params['receipt'],actor,thread,proof)
                return web.json_response(result,headers={'Cache-Control':'no-store'})
            message,key=params['message'],params['key']
            with closing(self.provider.source.connect()) as db:
                self.inbox.check_route(db,thread,proof)
                record = db.execute("""SELECT url,kind FROM direct_attachments WHERE thread=? AND message=? AND key=?""",
                                    (thread,message,key)).fetchone()
                local = (not record or record['kind']=='audio') and retained_voice.available(db,thread,message,key,proof)
            if not local and (not record or not record['url'] or record['kind'] not in direct_media.FORMATS):
                raise LookupError()
            if params.get('verify')=='1':
                return web.json_response({'thread':thread,'message':message,'key':key,'kind':'audio' if local else record['kind']},
                                         headers={'Cache-Control':'no-store'})
            async with self.media_slots:
                if local:
                    data, mime = await asyncio.to_thread(retained_voice.get,self.inbox,thread,message,key,proof)
                else:
                    data, mime = await direct_media.fetch_cdn(record['url'],record['kind'])
            with closing(self.provider.source.connect()) as db:
                self.inbox.check_route(db,thread,proof)
                if local and not retained_voice.available(db,thread,message,key,proof):
                    raise LookupError()
            return web.Response(body=data,content_type=mime,headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})
        except (LookupError,ValueError,TimeoutError,ClientError):
            raise web.HTTPNotFound() from None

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
        if self.backfill:
            self.supplement(client,{x for x in (owner,settings.get('scoped_id')) if x})

    def supplement(self,client,owners):
        # One bounded supplemental call. The regular inbox always runs first.
        now=int(time.time())
        with closing(self.provider.source.connect()) as db,db:
            pending=db.execute('SELECT peer FROM direct_pending_messages WHERE due<=? ORDER BY stamp LIMIT 1',(now,)).fetchone()
            if pending:
                peer=pending['peer']
                rows=db.execute('SELECT item FROM direct_pending_messages WHERE peer=? ORDER BY stamp LIMIT 50',(peer,)).fetchall()
                db.execute('UPDATE direct_pending_messages SET due=? WHERE peer=?',(now+90,peer))
            else:
                older=db.execute("""SELECT p.thread,p.cursor,t.peer,t.updated,t.username,t.title FROM direct_history_pages p
                        JOIN threads t ON t.id=p.thread AND t.peer IS NOT NULL
                        WHERE p.done=0 AND p.due<=? AND NOT EXISTS (SELECT 1 FROM conflicting_threads c WHERE c.id=t.id)
                        ORDER BY p.due,p.rowid LIMIT 1""",(now,)).fetchone()
                if not older:return
                db.execute('UPDATE direct_history_pages SET due=? WHERE thread=? AND cursor=?',
                           (now+1800,older['thread'],older['cursor']))
        try:
            if pending:
                route=client.for_peer(peer)
                if not route:return
                participants={str(p.get('id') or '') for p in (route.get('participants') or {}).get('data',[])}
                if not participants.intersection(owners) or participants-owners!={peer}:return
                self.inbox.save_page(None,[{**route,'messages':{'data':[json.loads(r['item']) for r in rows]}}],None,owners)
            else:
                result=client.earlier(older['thread'],older['cursor'])
                if not isinstance(result.get('data'),list):return
                with closing(self.provider.source.connect()) as db:
                    proof={'generation':self.inbox.account_identity(db)['generation'],'peer':older['peer']}
                    self.inbox.check_route(db,older['thread'],proof)
                actors=[{'id':next(iter(owners))},{'id':older['peer'],'username':older['username'],'name':older['title']}]
                self.inbox.save_page(None,[{'id':older['thread'],'updated_time':older['updated']/1000000,
                        'participants':{'data':actors},'messages':result}],None,owners)
                with closing(self.provider.source.connect()) as db,db:
                    db.execute('UPDATE direct_history_pages SET done=1 WHERE thread=? AND cursor=?',(older['thread'],older['cursor']))
        except GraphError as exc:
            if exc.state in ('restricted','login_required'):raise
            # An unavailable historical page must not take down the live text inbox.
            if not pending and exc.code==100:
                with closing(self.provider.source.connect()) as db,db:
                    db.execute('UPDATE direct_history_pages SET done=1 WHERE thread=? AND cursor=?',(older['thread'],older['cursor']))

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

    def send(self, request, actor, thread, text=None, proof=None, *, reply_to=None, file=None, action=None,
             template=None,automatic_trigger=None):
        request = str(UUID(request))
        target = reply_to
        if file is not None:
            name,mime,blob = file
            kind = direct_media.verify_bytes(blob,mime)
            fingerprint = ['file',name,mime,hashlib.sha256(blob).hexdigest(),reply_to]
        elif action is not None:
            verb = action.get('action')
            fields = {'action'} | ({'message'} if verb in ('react','unreact') else set()) | ({'reaction'} if verb=='react' else set())
            if verb not in ('react','unreact','typing_on','typing_off','mark_seen') or set(action)!=fields:
                raise ValueError('invalid_action')
            if verb=='react' and action['reaction'] not in ('❤️','👍','😂','😮','😢','🙏'):
                raise ValueError('invalid_reaction')
            target = action.get('message')
            fingerprint = ['action',verb,target,action.get('reaction')]
        elif template is not None:
            from direct_templates import graph_message
            if reply_to is not None:raise ValueError('invalid_template_quote')
            formatted=graph_message(text,template)
            fingerprint=['template',formatted]
        else:
            if not isinstance(text,str) or not text.strip() or len(text.encode())>1000:
                raise ValueError('invalid_text')
            fingerprint = text if reply_to is None else ['text',text,reply_to]
        if automatic_trigger is not None:
            if actor!='0' or proof is None or any(value is not None for value in (reply_to,file,action,template)):
                raise ValueError('invalid_automatic_send')
            fingerprint=['automatic',text,automatic_trigger]
        owner, _, client = self.session()
        fresh, receipt = self.inbox.reserve_send(request,actor,thread,fingerprint,proof,
                                                 target=target,incoming_only=action is not None,
                                                 automatic_trigger=automatic_trigger)
        if not fresh:
            return receipt
        try:
            peer = receipt['recipient']
            if action is not None:
                client.sender_action(peer,verb,target,action.get('reaction'))
                self.inbox.action_accepted(request)
                return {'state':'accepted'}
            media = None
            if file is not None:
                attachment_id = client.upload(owner,kind,mime,blob)
                message_id = client.send_message(peer,{'attachment':{'type':kind,
                                    'payload':{'attachment_id':attachment_id}}},reply_to)
                media = {'id':attachment_id,'name':name,'mime_type':mime,'size':len(blob)}
            elif template is not None:
                message_id=client.send_message(peer,formatted)
            elif reply_to is not None:
                message_id = client.reply(peer,text,reply_to)
            else:
                message_id = client.reply(peer,text)
            self.inbox.accepted(request,thread,message_id,owner,text or '',media=media,reply_to=reply_to)
            if media and kind=='audio':
                # A successful provider receipt is final even if a local copy cannot be kept.
                try:
                    retained_voice.remember(self.inbox,request,actor,thread,message_id,proof,media,blob)
                except Exception:
                    pass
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

    async def _locked_send(self, *args, **kwargs):
        if self.lock.locked():
            raise web.HTTPTooManyRequests()
        async with self.lock:
            effect=asyncio.create_task(asyncio.to_thread(self.send,*args,**kwargs))
            try:
                return await asyncio.shield(effect)
            except asyncio.CancelledError:
                # A disconnected request cannot release the gateway lock
                # while the provider effect might still be running.
                with suppress(Exception):
                    await effect
                raise

    async def serve(self, request):
        if self.provider.status()['state'] != 'connected':
            raise web.HTTPConflict()
        actor = request.headers.get('X-Operator-Id', '')
        if not actor.isascii() or not actor.isdecimal() or len(actor) > 20:
            raise web.HTTPForbidden()
        try:
            if request.method=='POST' and 'automatic' in request.query:
                if (list(request.query.items()) != [('automatic','2')] or actor!='0'
                        or os.getenv('STAGING_MODE','').strip().casefold() in {'1','true','yes','on'}):
                    raise web.HTTPNotFound()
                if request.content_type!='application/json':
                    raise web.HTTPUnsupportedMediaType()
                if not request.content_length or request.content_length>12288:
                    raise ValueError('request_size_invalid')
                data=json.loads(await request.content.readexactly(request.content_length))
                if (not isinstance(data,dict) or set(data)!={'request','thread','text','proof','incoming'}
                        or not isinstance(data['proof'],dict) or set(data['proof'])!={'generation','peer'}
                        or not isinstance(data['incoming'],dict) or set(data['incoming'])!={'mid','ts','seen','digest','after'}):
                    raise ValueError('invalid_automatic_send')
                result=await self._locked_send(data['request'],actor,data['thread'],data['text'],
                                               data['proof'],automatic_trigger=data['incoming'])
                return web.json_response(result,headers={'Cache-Control':'no-store'})
            if request.method=='GET' and set(request.query)=={'notice_thread','notice_message','notice_generation','notice_peer'}:
                if actor=='0' or len(request.query)!=4:
                    raise web.HTTPForbidden()
                result=await asyncio.to_thread(self.inbox.notice_preview,actor,request.query['notice_thread'],
                    request.query['notice_message'],request.query['notice_generation'],request.query['notice_peer'])
                return web.json_response(result,headers={'Cache-Control':'no-store'})
            if request.method=='GET' and set(request.query)=={'notice_generation','notice_after','notice_since'}:
                if actor!='0':raise web.HTTPForbidden()
                generation=request.query['notice_generation']
                after,since=int(request.query['notice_after']),int(request.query['notice_since'])
                if len(generation)>32 or not 0<=after<2**63 or not 0<=since<2**63:raise ValueError
                page=await asyncio.to_thread(self.inbox.notification_page,generation,after,since)
                if os.getenv('STAGING_MODE','').strip().casefold() not in {'1','true','yes','on'}:
                    page['automatic_protocol']=2
                return web.json_response(page,headers={'Cache-Control':'no-store'})
            if (request.method=='GET' and set(request.query)=={'thread','phone_evidence'}
                    and request.query['phone_evidence']=='1'):
                from phone_evidence import evidence
                found=await asyncio.to_thread(evidence,self.provider.source,request.query['thread'])
                return web.json_response(found,headers={'Cache-Control':'no-store'})
            if request.method == 'POST':
                if request.content_type != 'application/json':
                    raise web.HTTPUnsupportedMediaType()
                if not request.content_length or request.content_length>12288:raise ValueError('request_size_invalid')
                data = json.loads(await request.content.readexactly(request.content_length))
                if not isinstance(data,dict):
                    raise ValueError('invalid_direct_request')
                proof = data.pop('proof', None)
                if proof is not None and (not isinstance(proof,dict) or set(proof)!={'generation','peer'}):
                    raise ValueError('invalid_route_proof')
                if set(data)=={'thread','read_through'}:
                    self.inbox.read(actor,data['thread'],data['read_through'],proof)
                    return web.json_response({'state':'read'},headers={'Cache-Control':'no-store'})
                action = {k:data[k] for k in ('action','message','reaction') if k in data}
                fields = {'request','thread'} | (set(action) if action else {'text'})
                if not action and 'reply_to' in data:
                    fields.add('reply_to')
                if not action and 'template' in data:
                    if not isinstance(data['template'],dict) or proof is None:raise ValueError('invalid_template')
                    fields.add('template')
                if set(data)!=fields or (action and proof is None):
                    raise ValueError('invalid_send')
                result=await self._locked_send(data['request'],actor,data['thread'],data.get('text'),
                                               proof,reply_to=data.get('reply_to'),action=action or None,template=data.get('template'))
            else:
                limit = max(1,min(100,int(request.query.get('limit',50))))
                thread = request.query.get('thread')
                if set(request.query)=={'read_scope'}:
                    result=await asyncio.to_thread(self.inbox.read_scope,request.query['read_scope'])
                    return web.json_response(result,headers={'Cache-Control':'no-store'})
                known = request.query.get('known')
                if known is not None:
                    if not known or request.query.get('proof')!='1' or thread is not None:
                        raise ValueError('invalid_proof_request')
                    identity = self.inbox.page_identity()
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
                    result = await asyncio.to_thread(self.inbox.history_page,thread,actor,limit,before)
                else:
                    identity = self.inbox.page_identity()
                    offset = max(0,int(request.query.get('offset',0)))
                    result = {**identity, 'dialogs':self.inbox.dialogs(offset,limit,actor)}
                    if offset==0:
                        from direct_comments import inbox_summary
                        result['comments_summary']=inbox_summary(self,identity['account_id'],actor)
            return web.json_response(result,headers={'Cache-Control':'no-store'})
        except LookupError:
            raise web.HTTPNotFound() from None
        except (ValueError,TypeError,AttributeError):
            raise web.HTTPBadRequest() from None
