import asyncio
import json
import uuid
from contextlib import closing

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestClient,TestServer
from direct_media import approved_url,attachment,fetch_cdn,verify_bytes
from gateway import create_app
from test_direct import direct,page

PNG=b'\x89PNG\r\n\x1a\n' + b'fixture'


def single_page_pdf():
    content = bytearray(b'%PDF-1.4\n')
    offsets = []
    for i, obj in enumerate((b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                             b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 480 180] >>'),1):
        offsets.append(len(content))
        content.extend(f'{i} 0 obj\n'.encode()+obj+b'\nendobj\n')
    xref = len(content)
    content.extend(b'xref\n0 4\n0000000000 65535 f \n')
    for offset in offsets:
        content.extend(f'{offset:010d} 00000 n \n'.encode())
    content.extend(f'trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(content)


@pytest.mark.parametrize('declared,content,status,expected',[
    ('image/jpeg', PNG, 200, 'image/png'),
    ('image/png', PNG, 200, 'image/png'),
    ('image/png', b'\xff\xd8\xff\xe0fixture', 200, 'image/jpeg'),
    ('image/jpeg', b'<html>error</html>', 200, None),
    ('image/jpeg', b'%PDF-fixture', 200, None),
    ('text/html', PNG, 200, None),
    ('application/octet-stream', PNG, 200, None),
    ('image/jpeg', PNG, 302, None),
])
def test_cdn_image_uses_verified_type_within_approved_headers(monkeypatch, declared, content, status, expected):
    signed_url = 'https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=fixture'

    async def serve_image(request):
        assert request.headers['Accept-Encoding'] == 'identity'
        return web.Response(body=content, content_type=declared, status=status,
                            headers={'Location':'/unexpected'} if status == 302 else {})

    async def run():
        app = web.Application()
        app.router.add_get('/image', serve_image)
        async with TestServer(app) as cdn:
            real_get = ClientSession.get

            def local_get(session, url, **options):
                assert url == signed_url and options['allow_redirects'] is False
                return real_get(session, cdn.make_url('/image'), **options)

            monkeypatch.setattr(ClientSession, 'get', local_get)
            if expected:
                assert await fetch_cdn(signed_url, 'image') == (content, expected)
            else:
                with pytest.raises(ValueError):
                    await fetch_cdn(signed_url, 'image')

    asyncio.run(run())


@pytest.mark.parametrize('direction',['incoming','outgoing'])
def test_official_file_url_recovers_on_history_sync_and_downloads_in_exact_dialog(direct,monkeypatch,direction):
    signed = 'https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id=fixture'
    row = page()
    record = row['messages']['data'][0]
    if direction=='outgoing':
        record.update({'from':{'id':'42'},'to':{'data':[{'id':'7'}]}})
    record.update({'message':'','attachments':{'data':[{'file_url':signed}]}})
    inbox,thread = direct.inbox,row['id']
    def refresh():
        inbox.save_page(None,[row],None,{'42'})
        return inbox.history(thread,10)[0]['attachments'][0]
    refresh()
    # Older releases persisted the URL with an opaque unsupported key.
    with closing(direct.provider.source.connect()) as db, db:
        db.execute("UPDATE direct_attachments SET kind='unsupported',key='old' WHERE thread=?",(thread,))
    assert inbox.history(thread,10)[0]['attachments'][0]['available'] is False
    file = refresh()
    assert file['kind']=='file' and file['available'] and signed not in json.dumps(file)
    assert file==refresh() and len(inbox.history(thread,10))==1
    assert attachment({'file_url':signed,'mime_type':'text/html','name':'x.pdf'},0)[1]=='unsupported'
    assert attachment({'file_url':'https://elsewhere.example/x.pdf'},0)[1]=='unsupported'
    assert attachment({'type':'share','file_url':signed},0)[1]=='unsupported'

    async def run():
        pdf = single_page_pdf()
        reply = {'mime':'application/pdf','data':pdf}
        async def serve(request):
            return web.Response(body=reply['data'],content_type=reply['mime'])
        cdn_app = web.Application()
        cdn_app.router.add_get('/download',serve)
        async with TestServer(cdn_app) as cdn, TestClient(TestServer(create_app(direct.provider,'t'*48,'tenant','source'))) as client:
            original = ClientSession.get
            def local_get(session,url,**options):
                if url==signed:
                    assert options['allow_redirects'] is False
                    return original(session,cdn.make_url('/download'),**options)
                return original(session,url,**options)
            monkeypatch.setattr(ClientSession,'get',local_get)
            headers = {'Authorization':'Bearer '+'t'*48,'X-Tenant-Id':'tenant','X-Source-Id':'source','X-Operator-Id':'14'}
            params={'thread':thread,'peer':'7','generation':inbox.page_identity()['generation'],
                    'message':record['id'],'key':file['key']}
            async def get(**change):
                return await client.get('/v1/attachment',headers=headers,params={**params,**change})
            response=await get()
            assert response.status==200 and response.content_type=='application/pdf' and await response.read()==pdf
            for change in ({'peer':'9'},{'thread':'other'},{'message':'other'}):
                assert (await get(**change)).status==404
            for mime,data in [('text/html',pdf),('application/octet-stream',pdf),('application/pdf',b'<html></html>'),
                              ('application/pdf',b'%PDF-1.7\n<html></html>\nstartxref\n8\n%%EOF\n')]:
                reply.update(mime=mime,data=data)
                assert (await get()).status==404
            reply.update(mime='application/pdf',data=pdf)
            monkeypatch.setattr('direct_media.media_limits',lambda kind:len(pdf)-1)
            assert (await get()).status==404
    asyncio.run(run())


def test_media_and_quote_remain_in_verified_thread(direct):
    row=page()
    item=row['messages']['data'][0]
    item['attachments']={'data':[{'id':'71','mime_type':'image/png','name':'canary',
            'image_data':{'url':'https://scontent.example.cdninstagram.com/image?sig=private'}}]}
    direct.inbox.save_page(None,[row],None,{'42'})
    thread=row['id']
    proof={'generation':direct.inbox.page_identity()['generation'],'peer':'7'}
    history=direct.inbox.history(thread,10)
    assert history[0]['attachments'][0]['available']
    assert 'sig' not in json.dumps(history)
    client=direct.provider.client.return_value
    client.upload.return_value='92'
    client.send_message.return_value='media.out'
    req=str(uuid.uuid4())
    file=('test.png','image/png',PNG)
    with pytest.raises(LookupError):
        direct.send(req,'13',thread,file=file,proof=proof,reply_to='other')
    for _ in range(2):
        assert direct.send(req,'13',thread,file=file,proof=proof,reply_to=item['id'])['provider_id']=='media.out'
    client.upload.assert_called_once_with('42','image','image/png',PNG)
    client.send_message.assert_called_once_with('7',{'attachment':{'type':'image','payload':{'attachment_id':'92'}}},item['id'])
    assert direct.inbox.receipt(req,'13',thread,proof)['state']=='accepted'
    with pytest.raises(LookupError): direct.inbox.receipt(req,'14',thread,proof)
    with pytest.raises(ValueError): direct.send(req,'13',thread,'text',proof)
    assert next(m for m in direct.inbox.history(thread,10) if m['id']=='media.out')['reply_to']=='m_01'


def test_scoped_reactions_keep_history_and_read_status_accurate(direct):
    row=page()
    direct.inbox.save_page(None,[row],None,{'42'})
    proof={'generation':direct.inbox.page_identity()['generation'],'peer':'7'}
    req=str(uuid.uuid4())
    verb={'action':'react','reaction':'👍','message':'m_01'}
    with pytest.raises(LookupError):direct.send(req,'13',row['id'],proof=proof,action={**verb,'message':'other'})
    for _ in range(2):
        assert direct.send(req,'13',row['id'],proof=proof,action=verb)['state']=='accepted'
    direct.provider.client.return_value.sender_action.assert_called_once_with('7','react','m_01','👍')
    assert len(direct.inbox.history(row['id'],10))==1
    assert 'seen_at' not in direct.inbox.history(row['id'],10)[0]


def test_binary_limits_urls_and_receipt_endpoint(direct):
    row=page()
    direct.inbox.save_page(None,[row],None,{'42'})
    assert not any(approved_url(url) for url in ['http://s.cdninstagram.com/image',
        'https://cdninstagram.com.example/test','https://name:secret@a.fbcdn.net/test','https://a.fbcdn.net:555/test'])
    for mime,blob in [('image/png',b'html'),('image/jpeg',PNG),('application/pdf',PNG),('image/png',PNG+b'0'*(8*1024*1024))]:
        with pytest.raises(ValueError):verify_bytes(blob,mime)
    direct.provider.client.return_value.upload.return_value='55'
    direct.provider.client.return_value.send_message.side_effect=TimeoutError()
    headers={'Authorization':'Bearer '+'t'*48,'X-Tenant-Id':'tenant','X-Source-Id':'source','X-Operator-Id':'14'}
    route={'peer':'7','generation':direct.inbox.page_identity()['generation'],'thread':row['id']}
    req=str(uuid.uuid4())
    async def run():
        async with TestClient(TestServer(create_app(direct.provider,'t'*48,'tenant','source'))) as client:
            for _ in range(2):
                response=await client.post('/v1/attachment',headers={**headers,'Content-Type':'image/png'},data=PNG,
                                           params={**route,'request':req,'name':'file.png'})
                assert response.status==200 and (await response.json())['state']=='unknown'
            response=await client.get('/v1/attachment',headers=headers,params={**route,'receipt':req})
            assert (await response.json())['state']=='unknown'
            for override in [{'X-Operator-Id':'15'},{'X-Source-Id':'different'}]:
                response=await client.get('/v1/attachment',headers={**headers,**override},params={**route,'receipt':req})
                assert response.status in (403,404)
    asyncio.run(run())
    direct.provider.client.return_value.upload.assert_called_once()
    direct.provider.client.return_value.send_message.assert_called_once()
