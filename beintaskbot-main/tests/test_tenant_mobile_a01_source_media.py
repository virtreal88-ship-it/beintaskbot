"""Native Instagram content follows the exact scoped gateway; fixtures never access a provider."""
import asyncio
from aiohttp.test_utils import TestClient, TestServer

import tenant_mobile_a01_source_actions as actions
import tenant_mobile_a01_sources as sources
import tenant_instagram_work as instagram
from tenant_mobile_a01_login import Denied, PREFIX
from test_tenant_mobile_a01_sources import _register, BEARER, SCOPE
from test_instagram_work import database, db, workspace, STAFF, OTHER, THREAD, SOURCE, PEER, GENERATION

PNG=b'\x89PNG\r\n\x1a\nsynthetic'
ATT='a'*32


def test_instagram_native_media_live_acl_and_no_provider_urls(db,workspace,monkeypatch):
    import tenant_instagram_inbox as inbox
    import tenant_instagram_attachments as gateway
    rev=instagram.source_revision(SOURCE,GENERATION,PEER)
    calls=[]
    live=True
    workspace['messages']=[{'id':'mid','direction':'incoming','body':'Invoice','kind':'image',
        'attachments':[{'key':ATT,'available':True,'kind':'image','url':'https://never-return.invalid',
                        'size':len(PNG),'name':'mock/photo.png'},
                       {'key':'b'*32,'available':False,'kind':'video'},
                       {'key':'c'*32,'available':True,'kind':'unsupported'}]}]
    def lock(cur,scope,token):
        if not live or token not in {BEARER,'D'*43}:
            raise Denied(401)
        return STAFF if token==BEARER else OTHER
    async def page(*a):
        return workspace
    async def proof(*a):
        return {**workspace['dialog'],'thread':THREAD}
    def resource(url,headers,params,*,upload=None):
        assert url=='http://local.invalid/v1/attachment'
        assert params['thread']==THREAD and params['message']=='mid' and params['key']==ATT
        assert params['generation']==GENERATION and params['peer']==PEER
        calls.append('head' if params.get('verify') else 'body')
        if params.get('verify'):
            return {'thread':THREAD,'message':'mid','key':ATT,'kind':'image'}
        assert upload is None
        return 'image/png',PNG
    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(actions,'lock_session',lock)
    monkeypatch.setattr(sources,'_instagram_request',page)
    monkeypatch.setattr(inbox,'_fetch',proof)
    monkeypatch.setattr('tenant_instagram_api.target',lambda *a:('http://local.invalid/v1/dialogs',{}))
    monkeypatch.setattr(gateway,'_resource',resource)
    key=[SOURCE,THREAD,rev]
    dlg=sources._seal(SCOPE,BEARER,'instagram','dialog',key)
    prefix=f'{PREFIX}/sources/instagram/dialogs/{dlg}'
    async def exercise():
        nonlocal live
        async with TestClient(TestServer(_register(connect=lambda:db))) as http:
            headers={'Authorization':'Bearer '+BEARER}
            result=await http.get(prefix+'/history',headers=headers)
            assert result.status==200,await result.text()
            page=await result.json()
            assert 'never-return.invalid' not in repr(page)
            assert len(page['messages'][0]['attachments'])==1 and not calls
            value=page['messages'][0]['attachments'][0]
            assert value['filename']=='mockphoto.png' and value['kind']=='image'
            endpoint=prefix+'/media/'+value['id']
            assert (await http.head(endpoint)).status==401
            alt=sources._seal(SCOPE,BEARER,'instagram','dialog',[SOURCE,'other-thread',rev])
            foreign=endpoint.replace(dlg,alt)
            assert (await http.get(foreign,headers=headers)).status==404
            assert calls==[]
            check=await http.head(endpoint,headers=headers)
            assert check.status==204,await check.text()
            assert calls==['head']
            got=await http.get(endpoint,headers=headers)
            assert got.status==200 and await got.read()==PNG
            assert got.content_type=='image/png' and got.headers['Cache-Control']=='no-store'
            assert got.headers['Content-Disposition']=='inline'
            def revoke(*a,**kw):
                nonlocal live
                content=resource(*a,**kw)
                live=False
                return content
            monkeypatch.setattr(gateway,'_resource',revoke)
            refused=await http.get(endpoint,headers=headers)
            assert refused.status==401 and PNG not in await refused.read()
    asyncio.run(exercise())
    assert db.execute('SELECT count(*) AS count FROM saas_instagram_dialog_work')[0]['count']==0


def test_instagram_native_upload_checks_mime_exact_assignment_and_receipt(db,workspace,monkeypatch):
    import json
    from uuid import uuid4
    from aiohttp import FormData
    import tenant_instagram_inbox as inbox
    import tenant_instagram_attachments as gateway
    from tenant_mobile_a01_work import WRITE_FLAG
    from test_instagram_work import change
    monkeypatch.setenv(WRITE_FLAG,'true')
    workspace['dialog']['capabilities']=['media','actions']
    sent=[]
    submitted={}
    rev=instagram.source_revision(SOURCE,GENERATION,PEER)
    def lock(cur,scope,token):
        if token not in {BEARER,'D'*43}:
            raise Denied(401)
        return STAFF if token==BEARER else OTHER
    async def history(*_):
        return workspace
    async def proof(*_):
        return {**workspace['dialog'],'thread':THREAD}
    def resource(url,headers,params,*,upload=None):
        assert url=='http://local.invalid/v1/attachment' and upload==('image/png',PNG)
        assert params['thread']==THREAD and params['peer']==PEER and params['generation']==GENERATION
        assert params['name']=='mock.png'
        if params['request'] not in submitted:
            submitted[params['request']]=upload
            sent.append(upload)
        return {'state':'accepted','provider_message_id':'provider-id-hidden'}
    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(actions,'lock_session',lock)
    monkeypatch.setattr(sources,'_instagram_request',history)
    monkeypatch.setattr(inbox,'_fetch',proof)
    monkeypatch.setattr('tenant_instagram_api.target',lambda *a:('http://local.invalid/v1/dialogs',{}))
    monkeypatch.setattr(gateway,'_resource',resource)
    change(STAFF,workspace,'accept',0)
    key=[SOURCE,THREAD,rev]
    dlg=sources._seal(SCOPE,BEARER,'instagram','dialog',key)
    base=f'{PREFIX}/sources/instagram/dialogs/{dlg}'
    async def exercise():
        async with TestClient(TestServer(_register(connect=lambda:db))) as http:
            headers={'Authorization':'Bearer '+BEARER}
            state=await http.get(base+'/history',headers=headers)
            assert state.status==200,await state.text()
            work=(await state.json())['work']
            assert work['can_attach'] and 'audio/mp4' in work['attachment_types']
            ident=str(uuid4())
            def upload(content=PNG,mime='image/png'):
                f=FormData()
                f.add_field('intent',json.dumps({'request_id':ident,'revision':work['revision']}))
                f.add_field('file',content,filename='mock.png',content_type=mime)
                return f
            bad=await http.post(base+'/media',headers=headers,data=upload(b'not png'))
            assert bad.status==415,await bad.text()
            swapped=await http.post(base+'/media',headers={'Authorization':'Bearer '+'D'*43},data=upload())
            assert swapped.status==404 and not sent
            for _ in range(2):
                result=await http.post(base+'/media',headers=headers,data=upload())
                assert result.status==200,await result.text()
                assert await result.json()=={'status':'sent','request_id':ident}
            assert sent==[('image/png',PNG)]
            workspace['dialog']['capabilities']=['actions']
            result=await http.post(base+'/media',headers=headers,data=upload())
            assert result.status==404 and sent==[('image/png',PNG)]
    asyncio.run(exercise())
