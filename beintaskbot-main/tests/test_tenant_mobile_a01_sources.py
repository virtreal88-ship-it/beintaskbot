"""Use isolated A01 bearer routes; provider content is wholly synthetic."""
import asyncio
from functools import wraps

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

import tenant_mobile_a01_sources as source
from tenant_mobile_a01_login import Denied, PREFIX, Scope
from tenant_linear_policy import TenantLinearError

SCOPE = Scope('00000000-0000-4000-8000-000000000001')
BEARER = 'B'*43
TENANT = '00000000-0000-4000-8000-000000000002'
SESSION = {'tenant_id':TENANT,'telegram_id':20}
SITE_ID = '00000000-0000-4000-8000-000000000003'
TT_BINDING = ['00000000-0000-4000-8000-000000000004','00000000-0000-4000-8000-000000000005']
IG_SOURCE = '00000000-0000-4000-8000-000000000006'
SECRET = 'synthetic-provider-marker-hidden'


def _register(connect=None):
    app=web.Application()
    def gate(fn):
        @wraps(fn)
        async def handle(request):
            try:
                return await fn(request,SCOPE)
            except (Denied,TenantLinearError) as exc:
                return web.json_response({'error':'unavailable'},status=exc.status)
        return handle
    source.register_sources(app,gate=gate,connect=connect)
    return app


def test_source_handle_and_cursor_cannot_rebind():
    handle=source._seal(SCOPE,BEARER,'tiktok','dialog',[SECRET])
    assert source.OPAQUE.fullmatch(handle)
    assert SECRET not in handle
    assert source._open(SCOPE,BEARER,'tiktok','dialog',handle)==[SECRET]
    for scope,token,provider,purpose,opaque in [
        (SCOPE,'D'*43,'tiktok','dialog',handle),(SCOPE,BEARER,'instagram','dialog',handle),
        (SCOPE,BEARER,'tiktok','history',handle),(SCOPE,BEARER,'tiktok','dialog',('B' if handle[0]=='A' else 'A')+handle[1:]),
        (Scope('00000000-0000-4000-8000-000000000007'),BEARER,'tiktok','dialog',handle),
    ]:
        with pytest.raises(Denied):
            source._open(scope,token,provider,purpose,opaque)


def test_three_read_only_sources_receive_exact_routes_and_scrub_payload(monkeypatch):
    bindings={'site':SITE_ID,'tiktok':TT_BINDING,'instagram':IG_SOURCE}
    authorized=set(bindings)
    history_calls=[]
    state={'token_invalid':False,'rebind_on_fetch':False}
    def member(connect,scope,token):
        if token!=BEARER or state['token_invalid']:
            raise Denied(401)
        return SESSION
    def context(connect,scope,token,name):
        session=member(connect,scope,token)
        if name not in authorized:
            raise Denied(404)
        return session,bindings[name]
    def local(connect,name,session,before,key):
        assert session==SESSION
        if key:
            history_calls.append((name,key,before))
            if name=='tiktok':
                return {'title':'TikTok dialogue','messages':[{'message':'internal-id','sender':SECRET,'body':'hello',
                    'outgoing':0,'sent_at':'2026-12-01T10:00:00+00:00'}],
                    'next_before':{'revision':'a'*64,'at':'2026-12-01T10:00:00+00:00','id':'before-id'}},TT_BINDING
            return {'dialog':{'customer_name':'Site contact'},'messages':[{'id':'129','body':'answer',
                'direction':'outgoing','happened_at':'2026-12-01T10:00:00+00:00'}],
                'next_before':'128','internal_comments':[SECRET]},SITE_ID
        if name=='site':
            return {'dialogs':[{'lead_id':5,'conversation_id':SECRET,'customer_name':'Site contact',
                'last_message_at':'2026-12-01T10:00:00+00:00','unread_count':2}],'next_offset':20},SITE_ID
        return {'dialogs':[{'thread':SECRET,'journal_source_revision':'a'*64,'title':'TikTok dialogue',
            'preview':'new','last_message_at':'2026-12-01T10:00:00+00:00','unread':1}],
            'next_before':{'revision':'d'*64,'at':'2026-12-01T10:00:00+00:00','id':SECRET}},TT_BINDING
    async def remote(session,params):
        assert session==SESSION and params['limit']=='20'
        if 'thread' in params:
            assert params['thread']==SECRET
            if state['rebind_on_fetch']:
                bindings['instagram']='changed-source'
        return {'sensitive':SECRET}
    def instagram(connect,session,page,key,boundary):
        assert session==SESSION
        if key:
            history_calls.append(('instagram',key,boundary))
            return {'dialog':{'title':'Instagram dialogue','peer':SECRET},'messages':[
                {'id':'ig-private-message','body':'picture','direction':'incoming','ts':1796119200000000,'kind':'image',
                 'attachments':[{'url':SECRET}]}],'more':True},IG_SOURCE
        return {'dialogs':[{'id':SECRET,'native_revision':'b'*64,'title':'Instagram dialogue','updated':1796119200000000}],
            'next_offset':20},IG_SOURCE
    monkeypatch.setattr(source,'_validated_member',member)
    monkeypatch.setattr(source,'_context',context)
    monkeypatch.setattr(source,'_local_page',local)
    monkeypatch.setattr(source,'_instagram_request',remote)
    monkeypatch.setattr(source,'_instagram_page',instagram)

    async def exercise():
        async with TestClient(TestServer(_register())) as client:
            p=PREFIX+'/sources'
            headers={'Authorization':'Bearer '+BEARER}
            assert (await client.get(p+'/capabilities')).status==401
            assert await (await client.get(p+'/capabilities',headers=headers)).json()=={'sources':['site','tiktok','instagram']}
            assert (await client.get(p+'/unified-dialogs',headers=headers)).status==404
            assert (await client.post(p+'/site/dialogs',headers=headers)).status==405
            handles={}
            for name in bindings:
                response=await client.get(f'{p}/{name}/dialogs',headers=headers)
                payload=await response.json()
                assert response.status==200,payload
                assert payload['read_only'] is True and SECRET not in repr(payload)
                row=payload['dialogs'][0];handles[name]=row['id']
                assert row['source']==name and row['row_key'] and row['title']
                history=await client.get(f'{p}/{name}/dialogs/{row["id"]}/history',headers=headers)
                detail=await history.json()
                assert history.status==200,detail
                assert detail['dialog']['id']==row['id'] and detail['read_only'] is True
                assert detail['messages'][0]['at'] and SECRET not in repr(detail)
                before=detail['next_before']
                response=await client.get(f'{p}/{name}/dialogs/{row["id"]}/history',params={'before':before},headers=headers)
                assert response.status==200, await response.text()
            assert history_calls[1]==('site',[SITE_ID,5,SECRET],128)
            assert history_calls[3][2]['id']=='before-id'
            assert history_calls[5][2]=='ig-private-message'
            assert (await client.get(f'{p}/site/dialogs/{handles["tiktok"]}/history',headers=headers)).status==404
            authorized.remove('tiktok')
            assert (await client.get(f'{p}/tiktok/dialogs/{handles["tiktok"]}/history',headers=headers)).status==404
            assert await (await client.get(p+'/capabilities',headers=headers)).json()=={'sources':['site','instagram']}
            state['rebind_on_fetch']=True
            assert (await client.get(f'{p}/instagram/dialogs/{handles["instagram"]}/history',headers=headers)).status==404
            state['token_invalid']=True
            assert (await client.get(p+'/capabilities',headers=headers)).status==401

    asyncio.run(exercise())

# Exercise the existing Instagram SQL authority rather than mocking its decisions.
from test_instagram_work import database, db, workspace, STAFF, OTHER, SOURCE, THREAD, PEER, GENERATION, change
import tenant_instagram_work as instagram_work


def test_instagram_native_history_reuses_real_assignee_checks_without_observing_work(db,workspace):
    revision=instagram_work.source_revision(SOURCE,GENERATION,PEER)
    identity=[SOURCE,THREAD,revision]
    assert source._instagram_page(lambda:db,STAFF,workspace,identity,None)==(workspace,SOURCE)
    assert db.execute('SELECT count(*) AS count FROM saas_instagram_dialog_work')[0]['count']==0
    change(OTHER,workspace,'accept',0)
    with pytest.raises(TenantLinearError) as forbidden:
        source._instagram_page(lambda:db,STAFF,workspace,identity,None)
    assert forbidden.value.status==404
    assert source._instagram_page(lambda:db,OTHER,workspace,identity,None)==(workspace,SOURCE)
    changed={**workspace,'dialog':{**workspace['dialog'],'generation':'b'*32}}
    with pytest.raises(Denied) as drift:
        source._instagram_page(lambda:db,OTHER,changed,identity,None)
    assert drift.value.status==404


def test_explicitly_hidden_dialog_page_does_not_open_native_source(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    monkeypatch.setattr(source,'_validated_member',lambda *a:SESSION)
    row={**SESSION,'role':'manager','active':True,
        'workflow':{'policies':{'members':{'20':{'hidden_module_pages':['dialogs']}}}}}
    monkeypatch.setattr(source,'_profile',lambda *a:row)
    cur=SimpleNamespace(execute=lambda *a:None)
    connect=lambda:nullcontext(SimpleNamespace(cursor=lambda:nullcontext(cur)))
    with pytest.raises(Denied) as hidden:
        source._context(connect,SCOPE,BEARER,'site')
    assert hidden.value.status==404


def test_real_a01_router_composes_additional_reads_with_native_wa_write_gate(monkeypatch):
    import asyncio
    from uuid import uuid4
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from tenant_mobile_a01_login import PREFIX, ORIGIN, register
    from tenant_mobile_a01_work import WRITE_FLAG

    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_LOGIN_GENERATION',str(uuid4()))
    monkeypatch.delenv(WRITE_FLAG,raising=False)

    def forbidden(*_args,**_kwargs):
        raise AssertionError('Invalid or disabled requests must never need database or browser identity.')

    app=web.Application()
    register(app,origin=ORIGIN,connect=forbidden,browser_source=forbidden)
    registered={(route.method,route.resource.canonical) for route in app.router.routes()}
    assert {(method,path) for method,path in registered if path.startswith(PREFIX+'/sources/')}=={
        ('GET',PREFIX+'/sources/capabilities'),
        ('GET',PREFIX+'/sources/{source}/dialogs'),
        ('GET',PREFIX+'/sources/{source}/dialogs/{handle}/history'),
        ('GET',PREFIX+'/sources/{source}/dialogs/{handle}/crm'),
        ('POST',PREFIX+'/sources/{source}/dialogs/{handle}/work'),
        ('POST',PREFIX+'/sources/{source}/dialogs/{handle}/reply'),
        ('POST',PREFIX+'/sources/{source}/dialogs/{handle}/read'),
        ('POST',PREFIX+'/sources/{source}/dialogs/{handle}/transfer-targets'),
        ('POST',PREFIX+'/sources/{source}/dialogs/{handle}/ai-draft'),
        ('POST',PREFIX+'/sources/tiktok/dialogs/{handle}/ai-state'),
        ('GET',PREFIX+'/sources/instagram/dialogs/{handle}/media/{attachment}'),
        ('HEAD',PREFIX+'/sources/instagram/dialogs/{handle}/media/{attachment}'),
        ('POST',PREFIX+'/sources/{source}/dialogs/{handle}/media')}
    assert ('POST',PREFIX+'/dialogs/{lead}/work') in registered
    assert ('POST',PREFIX+'/dialogs/{lead}/reply') in registered

    async def exercise():
        async with TestClient(TestServer(app)) as client:
            for path in ('/sources/capabilities','/sources/site/dialogs','/sources/tiktok/dialogs/'+'A'*64+'/history'):
                response=await client.get(PREFIX+path,headers={'Cookie':'untrusted-browser-only=ignored'})
                assert response.status==401
                assert response.headers['Cache-Control']=='no-store'
                assert (await client.post(PREFIX+path,json={})).status==405
            assert (await client.post(PREFIX+'/dialogs/1/reply',headers={'Authorization':'Bearer '+'B'*43},json={})).status==404
            monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','false')
            assert (await client.get(PREFIX+'/sources/capabilities')).status==404
    asyncio.run(exercise())
