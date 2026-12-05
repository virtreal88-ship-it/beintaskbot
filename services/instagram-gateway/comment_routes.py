import asyncio
from contextlib import closing,suppress
from http.client import HTTPException

from aiohttp import web
import direct_comments as comments
from graph import GraphError


def register(app,direct):
    with closing(direct.provider.source.connect()) as db,db:
        comments.install(db)

    async def poll(app):
        async def refresh():
            while True:
                await asyncio.sleep(45)
                if direct.lock.locked() or direct.provider.status()['state']!='connected':continue
                try:await asyncio.to_thread(comments.sync,direct)
                except (ValueError,OSError,HTTPException,web.HTTPException):continue
        health=asyncio.create_task(refresh())
        yield
        health.cancel()
        with suppress(asyncio.CancelledError):await health

    async def serve(request):
        actor=request.headers.get('X-Operator-Id','')
        if not actor.isascii() or not actor.isdecimal() or len(actor)>20:raise web.HTTPForbidden()
        if direct.provider.status()['state']!='connected':raise web.HTTPConflict()
        try:
            if request.method=='GET':
                if list(request.query.items())==[('ai_capability','1')]:
                    result=await asyncio.to_thread(comments.ai_capability,direct)
                    return web.json_response(result,headers={'Cache-Control':'no-store'})
                if set(request.query)=={'ai_events','generation','after','activated'} and len(request.query)==4:
                    q=request.query
                    if q['ai_events']!='1' or any(not q[key].isascii() or not q[key].isdecimal()
                                                  or len(q[key])>19 for key in ('after','activated')):
                        raise ValueError('invalid_cursor')
                    result=await asyncio.to_thread(comments.ai_feed,direct,q['generation'],int(q['after']),int(q['activated']))
                    return web.json_response(result,headers={'Cache-Control':'no-store'})
                if set(request.query)=={'ai_candidate','publication'} and len(request.query)==2:
                    result=await asyncio.to_thread(comments.ai_candidate,direct,
                                                  request.query['publication'],request.query['ai_candidate'])
                    return web.json_response(result,headers={'Cache-Control':'no-store'})
                if set(request.query)=={'known'}:
                    if not comments.ident(request.query['known']):raise ValueError
                    data=await asyncio.to_thread(comments.private_route,direct,request.query['known'])
                    return web.json_response(data,headers={'Cache-Control':'no-store'})
                if 'parent' in request.query:
                    if set(request.query)-{'parent','after'} or not comments.ident(request.query['parent']):raise ValueError
                    after=request.query.get('after')
                    if after is not None and (not after or len(after)>4096):raise ValueError
                    data=await asyncio.to_thread(comments.replies,direct,request.query['parent'],after)
                    return web.json_response(data,headers={'Cache-Control':'no-store'})
                if set(request.query)-{'before'}:raise ValueError
                before=request.query.get('before')
                if before and not comments.ident(before):raise ValueError
                data=await asyncio.to_thread(comments.listing,direct,before,actor=actor)
            else:
                if request.content_type!='application/json':raise web.HTTPUnsupportedMediaType()
                command=await request.json()
                if not isinstance(command,dict):raise ValueError
                if command.get('action')=='mark_read':
                    data=await asyncio.to_thread(comments.mark_read,direct,actor,command)
                    return web.json_response(data,headers={'Cache-Control':'no-store'})
                if command.get('action')=='reconcile':
                    data=await asyncio.to_thread(comments.reconcile,direct,actor,command)
                    return web.json_response(data,headers={'Cache-Control':'no-store'})
                if direct.lock.locked():raise web.HTTPTooManyRequests()
                async with direct.lock:data=await asyncio.to_thread(comments.command,direct,actor,command)
            return web.json_response(data,headers={'Cache-Control':'no-store'})
        except LookupError:raise web.HTTPNotFound() from None
        except GraphError as error:
            return web.json_response({'error':error.state},status=429 if error.state=='restricted' else 503)
        except (TypeError,ValueError):raise web.HTTPBadRequest() from None
    app.cleanup_ctx.append(poll)
    app.router.add_get('/v1/comments',serve)
    app.router.add_post('/v1/comments',serve)
