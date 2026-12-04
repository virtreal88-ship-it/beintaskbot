import asyncio
import json
import uuid

import pytest
from aiohttp.test_utils import TestClient,TestServer
from direct_media import approved_url,verify_bytes
from gateway import create_app
from test_direct import direct,page

PNG=b'\x89PNG\r\n\x1a\n' + b'fixture'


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
    for mime,blob in [('image/png',b'html'),('application/pdf',PNG),('image/png',PNG+b'0'*(8*1024*1024))]:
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
